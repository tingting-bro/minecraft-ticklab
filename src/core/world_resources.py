"""Functions, scheduled jobs, structures and resource-backed local commands."""
from copy import deepcopy
from dataclasses import replace
import math

from .command_types import CommandError, Unsupported, Work, integer, namespaced, number, plain
from .world_spatial import look_at


class ResourceMixin:
    def run_lines(self, lines, context, work, depth):
        if isinstance(lines, str): lines = lines.splitlines()
        if not isinstance(lines, list) or any(not isinstance(v, str) for v in lines): raise CommandError("函数资源需要指令字符串列表")
        successes = 0; count = 0
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"): continue
            count += 1
            try: success, _ = self.run(line, context, work, depth + 1)
            except CommandError: success = False
            successes += int(success)
            if self.stopped: break
        return successes > 0 or count == 0, f"函数执行 {count} 条，成功 {successes} 条"

    def run_resource(self, name, args, p, context, work, depth):
        if name == "function":
            function = plain(args[0])
            if function not in self.functions: return False, "工程中没有函数：" + function
            return self.run_lines(self.functions[function], context, work, depth)
        if name == "schedule":
            function = p.get("function")
            clear = args[0] == "clear" or "clear" in args[:2]
            if clear:
                before = len(self.scheduled)
                self.scheduled = [job for job in self.scheduled if not ((function is None or job["function"] == function) and ("name" not in p or job.get("area") == p["name"]))]
                count = before - len(self.scheduled); work.writes += count
                return bool(count), f"清除 {count} 个计划任务"
            if function not in self.functions: return False, "工程中没有函数：" + str(function)
            if len(self.scheduled) >= 5000: raise Unsupported("计划任务达到 5000 个上限")
            area = None
            if args[0] == "delay":
                token = args[3]; unit = token[-1:].lower(); multiplier = {"d": 24000, "s": 20, "t": 1}.get(unit, 1)
                duration = integer(token[:-1] if unit in "dst" else token) * multiplier
                if duration < 0: raise CommandError("调度延迟不能为负数")
                due = self.game_time + max(1, duration)
                if len(args) < 5 or args[4] == "replace": self.scheduled = [j for j in self.scheduled if j["function"] != function or j.get("area") is not None]
            else:
                due = self.game_time + 1
                if args[2] == "tickingarea":
                    area = plain(args[3])
                    if area not in self.tickingareas: return False, "常加载区域不存在"
                elif args[2] == "circle":
                    self.coordinates(args[3:6], context)
                    if integer(args[6]) < 0: raise CommandError("区域半径不能为负数")
                else: self.region(args[2:5], args[5:8], context)
            self.scheduled.append({"due": due, "function": function, "context": replace(context), "area": area})
            work.writes += 1; return True, f"函数 {function} 将在世界 Tick {due} 执行"
        if name == "tickingarea": return self.run_tickingarea(args, p, context, work)
        if name == "agent": return self.run_agent(args, p, context, work)
        if name == "loot": return self.run_loot(args, p, context, work)
        if name == "place":
            kind, identifier = args[:2]; identifier = plain(identifier)
            mapping = self.structures if kind == "structure" else self.resources.get("features" if kind == "feature" else "feature_rules" if kind == "featurerule" else "jigsaw_pools", {})
            if identifier not in mapping: return False, f"工程中没有 {kind} 资源：{identifier}"
            entry = mapping[identifier]
            structure = identifier if kind == "structure" else entry.get("structure")
            if structure not in self.structures: raise Unsupported("该生成资源没有可用的本地结构模板；原版地形生成算法尚未移植")
            coords = p.get("position", p.get("pos", ["~", "~", "~"]))
            return self.run_structure(["load", structure, *coords], {"includeEntities": p.get("includeEntities", True)}, context, work)
        if name == "locate":
            category = args[0] if args[0] in ("structure", "biome") else "structure"
            identifier = plain(args[1] if args[0] in ("structure", "biome") else args[0])
            records = self.resources.get("locations", {}).get(category, {}).get(identifier, [])
            records = [r for r in records if r.get("dimension", "overworld") == context.dimension and (not p.get("useNewChunksOnly", False) or not r.get("generated", False))]
            if not records: return False, f"当前稀疏世界中没有 {identifier} 的位置记录"
            found = min(records, key=lambda r: math.dist(context.pos, r["position"]))
            work.reads += len(records); return True, self.json(found)
        if name in ("itemswithtag", "tagsfromitem"):
            tags = self.resources.get("item_tags", {})
            values = tags.get(plain(args[0]), []) if name == "itemswithtag" else [tag for tag, items in tags.items() if namespaced(args[0]) in map(namespaced, items)]
            return bool(values), self.json(values)
        if name == "recipesfor":
            item = namespaced(args[0]); recipes = self.resources.get("recipes", {})
            def output_matches(recipe):
                outputs = recipe.get("result", recipe.get("output", []))
                if not isinstance(outputs, list): outputs = [outputs]
                return any(namespaced(output.get("item", "air") if isinstance(output, dict) else str(output)) == item for output in outputs)
            results = {key: recipe for key, recipe in recipes.items() if output_matches(recipe)}
            return bool(results), self.json(results)
        raise CommandError("未知资源指令")

    def run_tickingarea(self, args, p, context, work):
        action = args[0]
        if action == "list": return True, self.json(self.tickingareas)
        if action == "remove_all":
            count = len(self.tickingareas); self.tickingareas.clear(); work.writes += count; return bool(count), f"移除 {count} 个区域"
        if action == "add":
            if len(self.tickingareas) >= 10: return False, "最多 10 个常加载区域"
            if args[1] == "circle":
                center = self.block_key(self.coordinates(args[2:5], context)); radius = integer(args[5])
                if not 0 <= radius <= 4: raise CommandError("圆形区域半径必须为 0…4 个区块")
                bounds = [center[0] // 16 - radius, center[2] // 16 - radius, center[0] // 16 + radius, center[2] // 16 + radius]
                data = {"shape": "circle", "center": center, "radius": radius}
            else:
                a, b = self.block_key(self.coordinates(args[1:4], context)), self.block_key(self.coordinates(args[4:7], context))
                bounds = [min(a[0], b[0]) // 16, min(a[2], b[2]) // 16, max(a[0], b[0]) // 16, max(a[2], b[2]) // 16]
                if (bounds[2] - bounds[0] + 1) * (bounds[3] - bounds[1] + 1) > 100: raise CommandError("区域超过 100 个区块")
                data = {"shape": "box", "from": a, "to": b}
            name = p.get("name", f"area{len(self.tickingareas) + 1}")
            if name in self.tickingareas: return False, "区域名称已存在"
            self.tickingareas[name] = {**data, "bounds": bounds, "dimension": context.dimension, "preload": p.get("preload", False)}
            work.writes += 1; return True, "已添加常加载区域 " + name
        if "name" in p: keys = [p["name"]] if p["name"] in self.tickingareas else []
        else:
            pos = self.block_key(self.coordinates(p["position"], context)); x, z = pos[0] // 16, pos[2] // 16
            keys = [key for key, area in self.tickingareas.items() if area["dimension"] == context.dimension and area["bounds"][0] <= x <= area["bounds"][2] and area["bounds"][1] <= z <= area["bounds"][3]]
        if action == "remove":
            for key in keys: self.tickingareas.pop(key)
            work.writes += len(keys); return bool(keys), f"移除 {len(keys)} 个区域"
        if "preload" not in p: return bool(keys), self.json({key: self.tickingareas[key]["preload"] for key in keys})
        for key in keys: self.tickingareas[key]["preload"] = p["preload"]
        work.writes += len(keys); return bool(keys), f"更新 {len(keys)} 个区域的 preload"

    def loot_conditions(self, conditions, context):
        entity = context.get("entity")
        nbt = entity.nbt if entity else {}
        looting = context.get("looting", 0)
        for condition in conditions:
            name = condition["condition"].removeprefix("minecraft:")
            if name == "random_chance": matched = self.rng.random() < condition["chance"]
            elif name == "random_chance_with_looting": matched = self.rng.random() < condition["chance"] + looting * condition.get("looting_multiplier", 0)
            elif name in ("killed_by_player", "killed_by_player_or_pets"): matched = bool(context.get("player_killer"))
            elif name == "killed_by_entity": matched = context.get("killer_type") == namespaced(condition["entity_type"])
            elif name == "has_mark_variant": matched = nbt.get("mark_variant", 0) == condition.get("value", 0)
            elif name == "entity_properties": matched = all(nbt.get(key, False) == value for key, value in condition.get("properties", {}).items())
            elif name == "random_difficulty_chance":
                difficulty = self.settings["difficulty"]
                chance = condition.get(difficulty, condition.get("default_chance", 0))
                matched = self.rng.random() < chance
            else: raise Unsupported("战利品条件尚未移植：" + name)
            if not matched: return False
        return True

    def draw_loot(self, table, depth=0, context=None):
        if depth > 12: raise Unsupported("战利品表嵌套超过 12 层")
        context = context or {}
        tables = self.resources.get("loot_tables", {})
        data = tables.get(table, tables.get("loot_tables/" + table.removesuffix(".json") + ".json"))
        if data is None: raise CommandError("工程中没有战利品表：" + table)
        if isinstance(data, list): return deepcopy(data)
        result = []
        def amount(value):
            return self.rng.randint(int(value.get("min", 1)), int(value.get("max", 1))) if isinstance(value, dict) else int(value)
        for pool in data.get("pools", []):
            if not self.loot_conditions(pool.get("conditions", []), context): continue
            entries = pool.get("entries", []); rolls = amount(pool.get("rolls", 1))
            if not 0 <= rolls <= 1000: raise CommandError("战利品抽取次数超出预算")
            for _ in range(rolls):
                self.spend(1)
                if not entries: continue
                eligible = [e for e in entries if self.loot_conditions(e.get("conditions", []), context)]
                weights = [max(0, e.get("weight", 1)) for e in eligible]
                if not sum(weights): continue
                entry = self.rng.choices(eligible, weights, k=1)[0]
                if entry.get("type") == "empty": continue
                if entry.get("type") == "loot_table": result.extend(self.draw_loot(entry["name"], depth + 1, context)); continue
                item = {"id": namespaced(entry["name"]), "count": 1, "damage": 0, "data": {}}
                for function in entry.get("functions", []):
                    if not self.loot_conditions(function.get("conditions", []), context): continue
                    op = function["function"].removeprefix("minecraft:")
                    if op == "set_count": item["count"] = amount(function["count"])
                    elif op == "set_data": item["damage"] = amount(function["data"])
                    elif op == "set_name": item["data"]["name"] = function["name"]
                    elif op == "set_lore": item["data"]["lore"] = function["lore"]
                    elif op == "looting_enchant": item["count"] += context.get("looting", 0) * amount(function.get("count", 1))
                    elif op == "set_data_from_color_index": item["damage"] = context.get("entity").nbt.get("color", 0) if context.get("entity") else 0
                    elif op == "set_banner_details": item["data"]["banner"] = deepcopy(function)
                    elif op == "furnace_smelt":
                        for recipe in self.resources.get("recipes", {}).values():
                            source, output = recipe.get("input"), recipe.get("output")
                            if isinstance(source, str) and namespaced(source) == item["id"] and isinstance(output, str): item["id"] = namespaced(output); break
                    else: raise Unsupported("战利品函数尚未移植：" + op)
                if item["count"] > 0: result.append(item)
        return result

    def run_loot(self, args, p, context, work):
        # Locate the source after the destination, avoiding user identifiers
        # named 'kill', 'mine', or 'loot'. The overload parameters identify it.
        source_at = 2 if args[0] == "give" else 4 if args[0] in ("insert", "spawn") else 7 if args[1] == "block" else 5
        if args[0] == "replace" and "count" in p: source_at += 1
        source = args[source_at]
        executor = self.entities.get(context.executor)
        loot_context = {"player_killer": bool(executor and executor.player), "killer_type": executor.type if executor else None}
        if executor: loot_context["looting"] = executor.equipment.get("mainhand", {}).get("data", {}).get("enchants", {}).get("looting", 0)
        if source == "loot": items = self.draw_loot(plain(args[source_at + 1]), context=loot_context)
        elif source == "kill":
            entities = self.select(args[source_at + 1], context, work)
            if len(entities) != 1: return False, "loot kill 需要一个实体"
            entity = entities[0]
            table = entity.nbt.get("loot_table") or self.resources.get("entity_loot", {}).get(entity.type)
            if table is None: raise Unsupported("该实体没有已恢复的战利品表")
            items = self.draw_loot(table, context={**loot_context, "entity": entity})
        else:
            pos = self.coordinates(args[source_at + 1:source_at + 4], context)
            block = self.block_at(pos)
            table = self.resources.get("block_loot", {}).get(block)
            if table is None: raise Unsupported("该方块没有已恢复的战利品表")
            items = self.draw_loot(table, context=loot_context)
        count = sum(item.get("count", 1) for item in items)
        if count > 32767: raise CommandError("战利品数量超出预算")
        if args[0] == "give":
            targets = self.players(args[1], context, work)
            for target in targets:
                for item in items: self.give_item(target, item)
            work.writes += len(targets) * len(items); return bool(targets), f"发放 {count} 个战利品"
        if args[0] == "spawn":
            pos = self.coordinates(args[1:4], context)
            if len(self.entities) + len(items) > self.MAX_ENTITIES: raise CommandError("战利品实体超出上限")
            for item in items: self.add_entity("minecraft:item", pos, dimension=context.dimension, nbt={"item": item})
            work.writes += len(items); return True, f"生成 {len(items)} 组战利品"
        if args[0] == "insert" or args[1] == "block":
            start = 1 if args[0] == "insert" else 2
            pos = self.block_key(self.coordinates(args[start:start + 3], context))
            if not self.is_container(pos): return False, "目标没有容器"
            inventory = self.containers.setdefault((context.dimension, pos), {})
            if args[0] == "insert":
                inserted = 0
                for source_item in items:
                    remaining = source_item.get("count", 1)
                    for slot in range(27):
                        key = str(slot); current = inventory.get(key)
                        if current and {k: v for k, v in current.items() if k != "count"} == {k: v for k, v in source_item.items() if k != "count"}:
                            moved = min(max(0, 64 - current["count"]), remaining); current["count"] += moved
                        elif current is None:
                            moved = min(64, remaining); inventory[key] = {**deepcopy(source_item), "count": moved}
                        else: continue
                        remaining -= moved; inserted += moved
                        if not remaining: break
                work.writes += inserted
                return bool(inserted), f"向容器插入 {inserted} 个战利品"
            first = p.get("slotId", 0); capacity = p.get("count", len(items))
            if first < 0 or capacity < 0 or first + capacity > 256: raise CommandError("槽位范围无效")
            for index in range(capacity): inventory.pop(str(first + index), None)
            for index, item in enumerate(items[:capacity]): inventory[str(first + index)] = deepcopy(item)
            work.writes += min(len(items), capacity); return True, f"写入 {min(len(items), capacity)} 个容器槽位"
        targets = self.select(args[2], context, work)
        location, first = p["slotType"], p["slotId"]
        from .world_entities import SLOTS
        capacity = p.get("count", len(items))
        if first < 0 or capacity < 0 or first + capacity > 256 or location in SLOTS and (first != 0 or capacity > 1): raise CommandError("装备槽位范围无效")
        for target in targets:
            for index in range(capacity):
                if location in SLOTS: target.equipment.pop(SLOTS[location], None)
                else: target.nbt.setdefault("inventory", {}).pop(f"{location}:{first + index}", None)
            for index, item in enumerate(items[:capacity]):
                if location in SLOTS: target.equipment[SLOTS[location]] = deepcopy(item)
                else: target.nbt.setdefault("inventory", {})[f"{location}:{first + index}"] = deepcopy(item)
        work.writes += len(targets) * len(items); return bool(targets), f"为 {len(targets)} 个实体替换战利品"

    def run_agent(self, args, p, context, work):
        owner = context.executor
        agents = [e for e in self.entities.values() if e.type == "minecraft:agent" and e.nbt.get("owner") == owner]
        op = args[0]
        if "slotNum" in p and not 1 <= p["slotNum"] <= 27:
            raise CommandError("Agent 槽位为 1…27")
        if op == "create":
            if agents: return False, "Agent 已存在"
            agent = self.add_entity("minecraft:agent", context.pos, dimension=context.dimension, nbt={"owner": owner, "agent_inventory": {}})
            work.writes += 1; return True, agent.id
        if not agents: return False, "没有该执行者的 Agent"
        agent = agents[0]
        with self.dimension_scope(agent.dimension):
            return self.run_agent_action(agent, args, p, context, work)

    def run_agent_action(self, agent, args, p, context, work):
        op = args[0]
        inventory = agent.nbt.setdefault("agent_inventory", {})
        if not isinstance(inventory, dict): raise CommandError("Agent 物品栏需要槽位对象")
        if op == "getposition": return True, self.json(agent.pos)
        if op == "turn": agent.yaw = (agent.yaw + (-90 if args[1] == "left" else 90)) % 360
        elif op == "tp":
            agent.pos = self.coordinates(p["destination"], context) if "destination" in p else context.pos; agent.dimension = context.dimension
            if "lookAtPosition" in p: agent.yaw, agent.pitch = look_at(agent.pos, self.coordinates(p["lookAtPosition"], context))
            else: agent.yaw = p.get("y-rot", agent.yaw)
        elif op in ("getitemcount", "getitemspace", "getitemdetail", "setitem", "transfer", "drop", "place"):
            slot = p["slotNum"]
            if not 1 <= slot <= 27: raise CommandError("Agent 槽位为 1…27")
            key = str(slot); item = inventory.get(key)
            if op == "getitemcount": return True, str(item["count"] if item else 0)
            if op == "getitemspace": return True, str(64 - item["count"] if item else 64)
            if op == "getitemdetail": return bool(item), self.json(item)
            if op == "setitem":
                if not 0 <= p["count"] <= 64: raise CommandError("Agent 物品数为 0…64")
                if p["count"] == 0: inventory.pop(key, None)
                else: inventory[key] = {"id": namespaced(p["item"]), "count": p["count"], "damage": p["aux"], "data": {}}
            elif not item: return False, "槽位为空"
            elif op == "transfer":
                dest, count = str(p["dstSlotNum"]), p["quantity"]
                if not 1 <= p["dstSlotNum"] <= 27 or count <= 0: raise CommandError("无效目标槽位或数量")
                if dest == key: return False, "源和目标槽位相同"
                other = inventory.get(dest)
                if other and {k: v for k, v in other.items() if k != "count"} != {k: v for k, v in item.items() if k != "count"}: return False, "目标物品数据不同"
                moved = min(count, item["count"], 64 - (other["count"] if other else 0))
                if moved <= 0: return False, "目标槽位已满"
                inventory[dest] = {**deepcopy(item), "count": (other["count"] if other else 0) + moved}; item["count"] -= moved
                if not item["count"]: inventory.pop(key)
            else:
                pos = self.agent_neighbor(agent, p["direction"])
                if op == "place":
                    if self.block_at(pos) != "minecraft:air": return False, "目标位置不是空气"
                    self.apply_blocks({pos: (item["id"], {})}, work); amount = 1
                else:
                    amount = min(item["count"], p["quantity"])
                    if amount <= 0: raise CommandError("丢弃数量必须为正数")
                    self.add_entity("minecraft:item", pos, dimension=agent.dimension, nbt={"item": {**deepcopy(item), "count": amount}})
                item["count"] -= amount
                if not item["count"]: inventory.pop(key)
        elif op == "collect":
            kind = p.get("item", "all"); collected = 0
            for e in list(self.entities.values()):
                if e.type != "minecraft:item" or e.dimension != agent.dimension or math.dist(e.pos, agent.pos) > 2: continue
                item = e.nbt.get("item")
                if item is None or kind != "all" and namespaced(kind) != item["id"]: continue
                slot = next((str(i) for i in range(1, 28) if str(i) not in inventory), None)
                if slot is None: break
                inventory[slot] = deepcopy(item); self.entities.pop(e.id); collected += 1
            work.writes += collected; return bool(collected), f"收集 {collected} 组物品"
        else:
            pos = self.agent_neighbor(agent, args[1]); block = self.block_at(pos)
            if op == "detect": return block != "minecraft:air", block
            if op == "detectredstone": return block == "minecraft:redstone_block", block
            if op == "inspect": return block != "minecraft:air", block
            if op == "inspectdata": return True, self.json(self.block_states[agent.dimension].get(self.block_key(pos), {}))
            if op == "move":
                if block != "minecraft:air": return False, "Agent 移动受阻"
                agent.pos = pos
            elif op == "destroy": return bool(self.apply_blocks({pos: ("minecraft:air", {})}, work)), "Agent 已破坏目标方块"
            elif op == "till":
                if block not in ("minecraft:dirt", "minecraft:grass_block", "minecraft:grass"): return False, "不能耕作此方块"
                self.apply_blocks({pos: ("minecraft:farmland", {})}, work)
            elif op == "attack":
                victims = [e for e in self.entities.values() if e.id != agent.id and e.dimension == agent.dimension and math.dist(e.pos, pos) < 1]
                for e in victims:
                    e.nbt["health"] = max(0, e.nbt.get("health", 20) - 1)
                    if not e.nbt["health"]: self.entities.pop(e.id)
                work.writes += len(victims); return bool(victims), f"Agent 攻击 {len(victims)} 个实体"
            elif op == "dropall":
                if len(self.entities) + len(inventory) > self.MAX_ENTITIES: raise CommandError("物品实体超出上限")
                for item in inventory.values(): self.add_entity("minecraft:item", pos, dimension=agent.dimension, nbt={"item": deepcopy(item)})
                inventory.clear()
            elif op == "interact":
                key = self.block_key(pos)
                kind = block.removeprefix("minecraft:")
                # Local switch/door state is observable by testforblock. Full
                # component dispatch and redstone neighbor updates are separate.
                if kind == "lever" or (kind.endswith("door") and not kind.startswith("iron_")):
                    states = deepcopy(self.block_states[agent.dimension].get(key, {}))
                    states["open_bit"] = not states.get("open_bit", False)
                    updates = {key: (block, states)}
                    if kind.endswith("door") and not kind.endswith("trapdoor"):
                        other = (key[0], key[1] + (-1 if states.get("upper_block_bit") else 1), key[2])
                        if self.block_at(other) == block:
                            other_states = deepcopy(self.block_states[agent.dimension].get(other, {}))
                            other_states["open_bit"] = states["open_bit"]
                            updates[other] = (block, other_states)
                    return bool(self.apply_blocks(updates, work)), "Agent 已切换目标方块状态"
                if block == "minecraft:air": return False, "目标位置没有可交互方块"
                raise Unsupported("Agent interact 尚未移植此目标的交互组件：" + block)
            else: raise CommandError("未知 Agent 操作")
        work.writes += 1; return True, "Agent " + op

    def agent_neighbor(self, agent, direction):
        yaw = round(agent.yaw / 90) % 4
        dx, dz = [(0, 1), (-1, 0), (0, -1), (1, 0)][yaw]
        delta = {"forward": (dx, 0, dz), "back": (-dx, 0, -dz), "left": (dz, 0, -dx), "right": (-dz, 0, dx), "up": (0, 1, 0), "down": (0, -1, 0)}[direction]
        return tuple(a + b for a, b in zip(agent.pos, delta))
