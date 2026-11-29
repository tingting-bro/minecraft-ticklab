"""Sparse block state operations with bounded, preflighted region mutations."""
from copy import deepcopy
from itertools import product
import math
import random

from .command_types import CommandError, Unsupported, integer, namespaced, plain
from .command_syntax import block_states
from .world_bounds import WORLD_COORDINATE_LIMIT, build_height


class BlockMixin:
    def validate_block_position(self, pos, dimension=None):
        pos = self.block_key(pos)
        dimension = dimension or self.active_dimension
        low, high = build_height(dimension)
        if not low <= pos[1] < high or any(abs(pos[i]) > WORLD_COORDINATE_LIMIT for i in (0, 2)):
            raise CommandError(f"方块位置超出 {dimension} 建造边界（Y 为 {low}…{high - 1}）；实体与执行坐标不受建造高度限制")
        return pos

    def block_key(self, pos):
        return tuple(math.floor(v) for v in pos)

    def matches_block(self, pos, block, states=None, dimension=None):
        dimension = dimension or self.active_dimension
        key = self.validate_block_position(pos, dimension)
        value = self.dimension_blocks.setdefault(dimension, {}).get(key, "minecraft:air")
        actual = self.block_states.setdefault(dimension, {}).get(key, {})
        return value == block and (states is None or all(actual.get(k, 0 if k == "__data__" else None) == v for k, v in states.items()))

    def region(self, start, end, context):
        a, b = self.block_key(self.coordinates(start, context)), self.block_key(self.coordinates(end, context))
        self.validate_block_position(a, context.dimension)
        self.validate_block_position(b, context.dimension)
        ranges = [range(min(x, y), max(x, y) + 1) for x, y in zip(a, b)]
        volume = math.prod(map(len, ranges))
        if volume > 32768:
            raise CommandError(f"区域体积 {volume} 超过 32768 上限；未执行")
        if volume * 3 > self.work_remaining:
            self.budget_exhausted = True
            raise Unsupported("区域操作超出剩余世界操作预算；未执行")
        return list(product(*ranges)), tuple(r.start for r in ranges), tuple(r.stop - 1 for r in ranges)

    def block_spec(self, args, index):
        kind, states = namespaced(args[index]), {}
        index += 1
        if index < len(args) and args[index].startswith("["):
            states = block_states(args[index]); index += 1
        elif index < len(args) and args[index].lstrip("-").isdigit():
            states = {"__data__": integer(args[index])}; index += 1
        return kind, states, index

    def apply_blocks(self, updates, work):
        states = self.block_states[self.active_dimension]
        updates = {self.block_key(p): (kind, data) for p, (kind, data) in updates.items()}
        for pos in updates: self.validate_block_position(pos)
        changes = {p: (kind, data) for p, (kind, data) in updates.items() if self.block_at(p) != kind or states.get(p, {}) != data}
        if len(self.changed | set(changes)) > self.MAX_BLOCKS:
            raise Unsupported("本轮变化方块超出 150000 上限；未执行")
        if len(changes) > self.work_remaining:
            self.budget_exhausted = True
            raise Unsupported("方块写入超出剩余预算；未执行")
        for pos, (kind, data) in changes.items():
            changed_kind = self.write_block(pos, kind)
            if changed_kind:
                self.containers.pop((self.active_dimension, pos), None)
            if not changed_kind: self.spend(1); self.changed.add(pos)
            if data and kind != "minecraft:air": states[pos] = deepcopy(data)
            else: states.pop(pos, None)
            if kind == "minecraft:air": self.containers.pop((self.active_dimension, pos), None)
        work.writes += len(changes)
        return len(changes)

    def run_blocks(self, name, args, parsed, context, work):
        if name == "countblock":
            # execute VA 0x82d9530: 16x16 X/Z loop, dimension height loop,
            # compares BlockLegacy pointers at 0x82d9841 (not player targets).
            kind = namespaced(args[0])
            x, _, z = self.block_key(context.pos)
            x0, z0 = (x // 16) * 16, (z // 16) * 16
            low, high = build_height(context.dimension)
            volume = 16 * 16 * (high - low)
            self.spend(volume); work.reads += volume
            occupied = [v for (bx, by, bz), v in self.blocks.items() if x0 <= bx < x0 + 16 and z0 <= bz < z0 + 16 and low <= by < high]
            count = volume - len(occupied) if kind == "minecraft:air" else sum(v == kind for v in occupied)
            return True, f"Count found: {count}"
        if name in ("setblock", "fill"):
            if name == "setblock":
                positions = [self.block_key(self.coordinates(args[:3], context))]
                self.validate_block_position(positions[0], context.dimension)
                lower = upper = positions[0]; at = 3
            else:
                positions, lower, upper = self.region(args[:3], args[3:6], context); at = 6
            kind, states, at = self.block_spec(args, at)
            mode = args[at] if at < len(args) else "replace"; at += 1
            wanted, wanted_states = None, None
            if at < len(args): wanted, wanted_states, at = self.block_spec(args, at)
            allowed = {"replace", "destroy", "keep", "delete"} if name == "setblock" else {"replace", "destroy", "keep", "outline", "hollow"}
            if mode not in allowed or at < len(args): raise CommandError("无效方块处理模式")
            self.spend(len(positions)); work.reads += len(positions)
            updates = {}
            for pos in positions:
                if mode == "keep" and self.block_at(pos) != "minecraft:air": continue
                if wanted is not None and not self.matches_block(pos, wanted, wanted_states or None): continue
                boundary = any(p == a or p == b for p, a, b in zip(pos, lower, upper))
                if mode == "outline" and not boundary: continue
                updates[pos] = ("minecraft:air", {}) if mode == "hollow" and not boundary else (kind, states)
            changes = self.apply_blocks(updates, work)
            return changes > 0, f"检查 {len(positions)} 个方块，改变 {changes} 个"
        if name == "testforblock":
            pos = self.coordinates(args[:3], context)
            self.validate_block_position(pos, context.dimension)
            kind, states, _ = self.block_spec(args, 3)
            work.reads += 1; self.spend(1)
            result = self.matches_block(pos, kind, states or None)
            return result, "方块匹配" if result else "方块不匹配"
        if name == "testforblocks": return self.compare_blocks(args, context, work)
        if name == "clone":
            positions, lower, upper = self.region(args[:3], args[3:6], context)
            dest = self.block_key(self.coordinates(args[6:9], context))
            mask = args[9] if len(args) > 9 else "replace"
            mode = args[10] if len(args) > 10 else "normal"
            kind, states = None, None
            if mask == "filtered": kind, states, _ = self.block_spec(args, 11)
            delta = tuple(b - a for a, b in zip(lower, dest))
            destinations = [tuple(p[i] + delta[i] for i in range(3)) for p in positions]
            for pos in destinations: self.validate_block_position(pos, context.dimension)
            if mode == "normal" and set(destinations) & set(positions): raise CommandError("源区域与目标区域重叠，需要 force/move")
            selected = [p for p in positions if not (mask == "masked" and self.block_at(p) == "minecraft:air") and (kind is None or self.matches_block(p, kind, states or None))]
            snapshot = {p: (self.block_at(p), deepcopy(self.block_states[self.active_dimension].get(p, {}))) for p in selected}
            inventories = {p: deepcopy(self.containers.get((self.active_dimension, p))) for p in selected}
            self.spend(len(positions)); work.reads += len(positions)
            updates = {p: ("minecraft:air", {}) for p in selected} if mode == "move" else {}
            for pos, data in snapshot.items(): updates[tuple(pos[i] + delta[i] for i in range(3))] = data
            self.apply_blocks(updates, work)
            if mode == "move":
                for pos in selected: self.containers.pop((self.active_dimension, pos), None)
            for pos, inventory in inventories.items():
                target = tuple(pos[i] + delta[i] for i in range(3))
                if inventory is not None: self.containers[self.active_dimension, target] = inventory
                else: self.containers.pop((self.active_dimension, target), None)
            return bool(selected), f"克隆 {len(selected)} 个方块"
        if name == "structure": return self.run_structure(args, parsed, context, work)
        if name == "gettopsolidblock":
            x, _, z = self.block_key(self.coordinates(args[:3], context))
            heights = [y for (bx, y, bz), kind in self.blocks.items() if bx == x and bz == z and kind not in ("minecraft:air", "minecraft:water", "minecraft:lava")]
            work.reads += len(self.blocks); self.spend(len(self.blocks))
            return bool(heights), str(max(heights) if heights else -65)
        if name in ("getchunks", "getchunkdata"):
            dim = args[0]; blocks = self.dimension_blocks.get(dim, {})
            self.spend(len(blocks)); work.reads += len(blocks)
            chunks = sorted({(x // 16, z // 16) for x, y, z in blocks})
            if name == "getchunks": return True, self.json(chunks)
            cx, cz, height = map(integer, args[1:4])
            return True, self.json([{ "pos": p, "block": kind} for p, kind in blocks.items() if p[0] // 16 == cx and p[2] // 16 == cz and p[1] <= height])
        raise CommandError("未知方块指令")

    def compare_blocks(self, args, context, work):
        positions, lower, _ = self.region(args[:3], args[3:6], context)
        dest = self.block_key(self.coordinates(args[6:9], context))
        self.validate_block_position(dest, context.dimension)
        end = tuple(dest[i] + max(pos[i] for pos in positions) - lower[i] for i in range(3))
        self.validate_block_position(end, context.dimension)
        mode = args[9] if len(args) > 9 else "all"
        blocks = self.dimension_blocks[context.dimension]
        states = self.block_states[context.dimension]
        self.spend(len(positions) * 2); work.reads += len(positions) * 2
        count = 0
        for p in positions:
            kind = blocks.get(p, "minecraft:air")
            if mode == "masked" and kind == "minecraft:air": continue
            q = tuple(p[i] - lower[i] + dest[i] for i in range(3))
            if kind != blocks.get(q, "minecraft:air") or states.get(p, {}) != states.get(q, {}): return False, f"区域在 {p} 不匹配"
            count += 1
        return True, f"匹配 {count} 个方块"

    def run_structure(self, args, p, context, work):
        op, name = args[0], plain(args[1])
        if op == "delete":
            found = self.structures.pop(name, None) is not None
            work.writes += int(found); return found, "已删除结构" if found else "结构不存在"
        if op == "save":
            positions, lower, upper = self.region(args[2:5], args[5:8], context)
            include_blocks, include_entities = p.get("includeBlocks", True), p.get("includeEntities", True)
            data = {"size": tuple(b - a + 1 for a, b in zip(lower, upper)), "blocks": [], "entities": []}
            if include_blocks:
                for pos in positions:
                    data["blocks"].append({"pos": tuple(pos[i] - lower[i] for i in range(3)), "block": self.block_at(pos), "states": deepcopy(self.block_states[context.dimension].get(pos, {})), "inventory": deepcopy(self.containers.get((context.dimension, pos)))})
            if include_entities:
                for entity in self.entities.values():
                    if not entity.player and entity.dimension == context.dimension and all(a <= x < b + 1 for a, b, x in zip(lower, upper, entity.pos)):
                        record = deepcopy(entity.__dict__); record["pos"] = tuple(entity.pos[i] - lower[i] for i in range(3)); record["tags"] = sorted(record["tags"]); data["entities"].append(record)
            self.spend(len(positions)); work.reads += len(positions); work.writes += 1
            self.structures[name] = data
            return True, f"已保存内存结构 {name}"
        if name not in self.structures: return False, "结构不存在：" + name
        data = self.structures[name]
        origin = self.block_key(self.coordinates(args[2:5], context))
        angle = str(p.get("rotation", "0_degrees")); mirror = p.get("mirror", "none")
        integrity = p.get("integrity", 100)
        if not 0 <= integrity <= 100: raise CommandError("integrity 必须为 0…100")
        rng = random.Random(str(p["seed"])) if "seed" in p else self.rng
        def transform(pos):
            x, y, z = pos
            if "x" in mirror: x = -x
            if "z" in mirror: z = -z
            x, z = {"0_degrees": (x, z), "90_degrees": (-z, x), "180_degrees": (-x, -z), "270_degrees": (z, -x)}.get(angle, (x, z))
            return (origin[0] + x, origin[1] + y, origin[2] + z)
        updates, inventories = {}, {}
        if p.get("includeBlocks", True):
            for entry in data["blocks"]:
                if rng.random() * 100 >= integrity: continue
                pos = transform(entry["pos"])
                self.validate_block_position(pos, context.dimension)
                updates[pos] = (entry["block"], entry.get("states", {}))
                inventories[pos] = deepcopy(entry.get("inventory"))
        entities = data.get("entities", []) if p.get("includeEntities", True) else []
        if len(self.entities) + len(entities) > self.MAX_ENTITIES: raise CommandError("结构实体超过数量上限")
        count = self.apply_blocks(updates, work)
        for pos, inventory in inventories.items():
            if inventory is not None: self.containers[context.dimension, pos] = inventory
            else: self.containers.pop((context.dimension, pos), None)
        for record in entities:
            record = deepcopy(record)
            kind, pos, label = record.pop("type"), transform(record.pop("pos")), record.pop("name", "")
            for key in ("id", "group_id", "instance", "dimension", "player"): record.pop(key, None)
            record["tags"] = set(record.get("tags", []))
            self.add_entity(kind, pos, label, dimension=context.dimension, **record)
        work.writes += len(entities)
        return True, f"已载入内存结构 {name}，改变 {count} 个方块、生成 {len(entities)} 个实体"
