"""Pure Python command world; native catalogs supply grammar, not execution."""
from __future__ import annotations

import json
import math
import random
import re
from copy import deepcopy

from src.models.project import Project
from .command_types import CommandError, Context, Entity, Unsupported, Work, integer, match_range, namespaced, number, plain, split_tokens
from .messages import MESSAGE_COMMANDS, MessageMixin
from .registry import command_definition
from .world_spatial import SpatialMixin
from .world_blocks import BlockMixin
from .world_entities import EntityMixin
from .world_runtime import RuntimeMixin
from .command_syntax import parse_command_args, validate_execute


class World(SpatialMixin, BlockMixin, EntityMixin, RuntimeMixin, MessageMixin):
    MAX_ENTITIES = 12000
    MAX_BLOCKS = 150000
    MAX_COMMAND_DEPTH = 12
    MAX_DISPATCHES = 5000

    def __init__(self, project: Project):
        self.env = project.environment
        self.init_runtime(project)
        self.rng = random.Random(project.environment.seed)
        self.entities: dict[str, Entity] = {}
        self.blocks: dict[tuple[int, int, int], str] = {}
        self.changed: set[tuple[int, int, int]] = set()
        self.objectives: dict[str, dict[str, int]] = {}
        self.objective_labels: dict[str, str] = {}
        self.score_record_count = 0
        self.time = 0
        self.game_time = 0
        self.weather = "clear"
        self.serial = 0
        self.work_remaining = 2000000
        self.budget_exhausted = False
        for group in project.entities:
            for index in range(group.count):
                self.add_entity(group.entity_type, (group.x, group.y, group.z), group.name, group.kind == "player", entity_id=f"{group.id}:{index}", group_id=group.id, instance=index, tags=set(group.tags), yaw=group.yaw, pitch=group.pitch, head_yaw=group.head_yaw, head_pitch=group.head_pitch, equipment=group.equipment.model_dump(), nbt=group.nbt)
        for board in project.scoreboards:
            self.objectives[board.name] = {}
            self.objective_labels[board.name] = board.display_name
            for entry in board.entries:
                identity = f"@entity:{entry.actor_id}:{entry.instance}" if entry.holder_type == "entity" else entry.holder
                self.objectives[board.name][identity] = entry.value
                self.score_record_count += 1

    def spend(self, units):
        if units > self.work_remaining:
            self.budget_exhausted = True
            raise Unsupported("达到当前 Tick 的 2000000 个世界操作预算，当前命令未完整执行，后续结果可能不完整")
        self.work_remaining -= units

    def advance_ticks(self, ticks):
        self.advance_runtime(ticks)

    def add_entity(self, kind, pos, name="", player=False, entity_id=None, **metadata):
        if len(self.entities) >= self.MAX_ENTITIES:
            raise CommandError("达到仿真实体上限 12000")
        self.serial += 1
        entity = Entity(entity_id or f"spawned:{self.serial}", kind, name, tuple(pos), player, **deepcopy(metadata))
        profile = self.resources.get("entity_profiles", {}).get(kind, {})
        entity.nbt.setdefault("families", deepcopy(profile.get("families", [])))
        entity.nbt.setdefault("health", profile.get("health", 20))
        self.entities[entity.id] = entity
        return entity



    def block_at(self, pos):
        return self.blocks.get(tuple(math.floor(v) for v in pos), "minecraft:air")

    def write_block(self, pos, block):
        self.spend(1)
        pos = tuple(math.floor(v) for v in pos)
        if self.block_at(pos) == block:
            return False
        if pos not in self.changed and len(self.changed) >= self.MAX_BLOCKS:
            raise CommandError("达到本轮 150000 个变化方块的仿真上限")
        self.changed.add(pos)
        if block == "minecraft:air":
            self.blocks.pop(pos, None)
        else:
            self.blocks[pos] = block
        return True

    def _run(self, command: str, context: Context, work: Work | None = None, depth=0):
        work = work or Work()
        self.spend(1 + len(command) // 8)
        work.dispatches += 1
        if depth > self.MAX_COMMAND_DEPTH or work.dispatches > self.MAX_DISPATCHES:
            raise Unsupported("嵌套执行超过仿真预算（12 层 / 5000 次派发）")
        raw = command.lstrip()
        if raw.startswith("/"):
            raw = raw[1:]
        match = re.match(r"([^\s]+)(?:\s+(.*))?$", raw, re.DOTALL)
        if not match:
            raise CommandError("命令为空")
        name = match[1].lower()
        definition = command_definition(name)
        if definition and context.permission_level < definition["permission"]:
            raise CommandError(f"/{name} 需要 {definition['permission']} 级权限，当前为 {context.permission_level} 级")
        if name in MESSAGE_COMMANDS:
            return self.run_message(name, match[2] or "", context, work)
        tokens = split_tokens(raw)
        name, args = tokens[0].lower(), tokens[1:]
        if definition:
            name = definition.get("canonical_name", name)
        if name == "execute":
            args = validate_execute(args)
            return self.execute(args, context, work, depth)
        if definition:
            parsed, args = parse_command_args(name, args)
            result = self.run_extended(name, args, parsed, context, work, depth)
            if result is not None:
                return result
        if name == "testfor":
            if len(args) != 1:
                raise Unsupported("testfor 当前支持一个选择器参数")
            selected = self.select(args[0], context, work)
            return bool(selected), f"找到 {len(selected)} 个匹配实体"
        if name == "kill":
            if len(args) > 1:
                raise CommandError("语法：kill [目标]")
            selected = self.select(args[0] if args else "@s", context, work)
            for entity in selected:
                self.entities.pop(entity.id, None)
            work.writes += len(selected)
            return bool(selected), f"已移除 {len(selected)} 个实体（玩家重生未模拟）"
        if name == "tag":
            if len(args) < 2:
                raise CommandError("语法：tag <目标> <add|remove|list> [标签]")
            operation = args[1]
            if operation not in ("add", "remove", "list") or len(args) != (2 if operation == "list" else 3):
                raise CommandError("语法：tag <目标> <add|remove|list> [标签]")
            selected = self.select(args[0], context, work)
            changes = 0
            for entity in selected:
                if operation == "add" and plain(args[2]) not in entity.tags:
                    entity.tags.add(plain(args[2])); changes += 1
                elif operation == "remove" and plain(args[2]) in entity.tags:
                    entity.tags.remove(plain(args[2])); changes += 1
            work.writes += changes
            if operation == "list":
                tags = sorted(set().union(*(e.tags for e in selected)))
                return bool(selected), "标签：" + (", ".join(tags) or "无")
            return changes > 0, f"匹配 {len(selected)} 个实体，修改 {changes} 个标签集合"
        if name == "scoreboard":
            return self.scoreboard(args, context, work)
        if name == "time":
            if len(args) != 2 or args[0] not in ("set", "add", "query"):
                raise Unsupported("time 支持 set/add 数值及 query daytime/gametime/day")
            op, value = args
            if op == "query":
                if value not in ("daytime", "gametime", "day"):
                    raise CommandError("未知 time query 参数")
                result = self.time // 24000 if value == "day" else self.time % 24000 if value == "daytime" else self.game_time
                return True, f"{value} = {result}"
            mapping = {"day": 1000, "night": 13000, "noon": 6000, "midnight": 18000, "sunrise": 23000, "sunset": 12000}
            amount = mapping[value] if op == "set" and value in mapping else integer(value)
            if amount < 0:
                raise CommandError("时间必须非负")
            self.time = amount if op == "set" else self.time + amount
            work.writes += 1
            return True, f"世界时间 = {self.time}"
        if definition:
            raise Unsupported(f"命令 /{name} 已由核心注册（{definition['permission']} 级权限），Python 世界尚未实现其执行行为；该次估算耗时为 0")
        raise CommandError(f"未知命令：/{name}；所提供核心中未恢复到该名称的注册记录")

    @staticmethod
    def score_key(entity):
        return "@entity:" + entity.id

    def holders(self, value, context, work):
        if plain(value) == "*":
            # Wildcards expand tracked score holders; never create a fake '*'
            # entry when nothing is tracked yet.
            holders = sorted({holder for scores in self.objectives.values() for holder in scores})
            self.spend(len(holders))
            work.targets += len(holders)
            return holders
        if value.startswith("@"):
            return [self.score_key(e) for e in self.select(value, context, work)]
        name = plain(value)
        if not name or len(name) > 100 or name.startswith("@"):
            raise CommandError("虚拟计分对象名称需要 1…100 字符，不能使用选择器格式")
        players = self.select(name, context, work)
        return [self.score_key(e) for e in players] if players else [name]

    def reserve_scores(self, scores, holders):
        additions = len(set(holders) - scores.keys())
        if self.score_record_count + additions > 50000:
            raise CommandError("达到本轮 50000 条计分记录上限，未修改分数")
        self.score_record_count += additions

    def scoreboard(self, args, context, work):
        result = self.scoreboard_extra(args, context, work)
        if result is not None:
            return result
        if len(args) < 2:
            raise CommandError("scoreboard 缺少子命令")
        if args[0] == "objectives":
            op = args[1]
            if op == "add" and len(args) in (4, 5):
                objective = plain(args[2])
                display_name = plain(args[4]) if len(args) == 5 else ""
                if not 1 <= len(objective) <= 64 or any(char.isspace() for char in objective):
                    raise CommandError("计分目标名称需要 1…64 字符且不能包含空白字符")
                if len(display_name) > 100:
                    raise CommandError("计分目标显示名称不能超过 100 字符")
                if args[3] != "dummy":
                    raise Unsupported("当前只支持 dummy 计分板目标")
                if objective in self.objectives:
                    return False, f"目标 {objective} 已存在"
                if len(self.objectives) >= 512:
                    raise CommandError("达到 512 个计分目标上限")
                self.objectives[objective] = {}
                self.objective_labels[objective] = display_name
                work.writes += 1
                return True, f"已创建目标 {objective}"
            if op == "remove" and len(args) == 3:
                if args[2] not in self.objectives:
                    return False, "目标不存在"
                self.score_record_count -= len(self.objectives[args[2]])
                del self.objectives[args[2]]
                self.objective_labels.pop(args[2], None)
                self.score_displays = {slot: value for slot, value in self.score_displays.items() if value["objective"] != args[2]}
                work.writes += 1
                return True, "已移除目标"
            if op == "list" and len(args) == 2:
                return True, "计分板目标：" + (", ".join(self.objectives) or "无")
            raise Unsupported("尚未实现该 scoreboard objectives 语法")
        if args[0] != "players":
            raise Unsupported("尚未实现该 scoreboard 子命令")
        op = args[1]
        if op in ("set", "add", "remove") and len(args) == 5:
            names = self.holders(args[2], context, work)
            if args[3] not in self.objectives:
                return False, f"计分板目标 {args[3]} 不存在"
            value = integer(args[4])
            if op != "set" and value < 0:
                raise CommandError("add/remove 数值必须非负")
            scores = self.objectives[args[3]]
            self.reserve_scores(scores, names)
            for holder in names:
                scores[holder] = value if op == "set" else scores.get(holder, 0) + (value if op == "add" else -value)
                scores[holder] = max(-2147483648, min(2147483647, scores[holder]))
            work.writes += len(names)
            return bool(names), f"已更新 {len(names)} 个分数"
        if op == "test" and len(args) in (5, 6):
            names = self.holders(args[2], context, work)
            scores = self.objectives.get(args[3], {})
            lower = -2147483648 if args[4] == "*" else integer(args[4])
            upper = 2147483647 if len(args) == 5 or args[5] == "*" else integer(args[5])
            result = bool(names) and all(name in scores and lower <= scores[name] <= upper for name in names)
            return result, f"分数测试{'通过' if result else '未通过'}"
        if op == "reset" and len(args) in (3, 4):
            names = self.holders(args[2], context, work)
            if len(args) == 4 and args[3] not in self.objectives:
                return False, "计分板目标不存在"
            scoremaps = [self.objectives[args[3]]] if len(args) == 4 else self.objectives.values()
            count = 0
            for scores in scoremaps:
                for holder in names:
                    if holder in scores:
                        del scores[holder]; count += 1
                        self.score_record_count -= 1
            work.writes += count
            return count > 0, f"已重置 {count} 个分数"
        if op == "list" and len(args) in (2, 3):
            if len(args) == 2:
                holders = sorted({holder for scores in self.objectives.values() for holder in scores})
                return True, "计分对象：" + (", ".join(holders) or "无")
            names = self.holders(args[2], context, work)
            records = {name: {objective: scores[name] for objective, scores in self.objectives.items() if name in scores} for name in names}
            records = {name: scores for name, scores in records.items() if scores}
            return bool(records), json.dumps(records, ensure_ascii=False) if records else "指定计分对象没有计分记录"
        raise Unsupported("尚未实现该 scoreboard players 语法（含 operation）")

