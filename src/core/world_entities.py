"""Entity state, inventory and scoreboard operations implemented in Python."""
from copy import deepcopy
from dataclasses import replace
import math

from .command_types import CommandError, Context, integer, namespaced, number, plain
from .world_spatial import look_at, rotation
from .world_bounds import build_height

SLOTS = {"slot.weapon.mainhand": "mainhand", "slot.weapon.offhand": "offhand", "slot.armor.head": "head", "slot.armor.chest": "chest", "slot.armor.legs": "legs", "slot.armor.feet": "feet"}


class EntityMixin:
    def inventory_items(self, entity):
        for location, key in SLOTS.items():
            if entity.equipment.get(key): yield location, 0, entity.equipment[key]
        inventory = entity.nbt.get("inventory", {})
        if not isinstance(inventory, dict): raise CommandError("实体 inventory 元数据需要槽位对象")
        for key, item in inventory.items():
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or ":" not in key: raise CommandError("无效物品栏槽位数据")
            location, slot = key.rsplit(":", 1)
            yield location, integer(slot), item

    def players(self, selector, context, work):
        return [e for e in self.select(selector, context, work) if e.player]

    def give_item(self, entity, item):
        inventory = entity.nbt.setdefault("inventory", {})
        if not isinstance(inventory, dict): raise CommandError("实体 inventory 元数据需要槽位对象")
        item = deepcopy(item); remaining = item["count"]
        for slot in range(36):
            key = "slot.inventory:" + str(slot)
            current = inventory.get(key)
            if current and {k: v for k, v in current.items() if k != "count"} == {k: v for k, v in item.items() if k != "count"}:
                added = min(max(0, 64 - current["count"]), remaining)
                current["count"] += added; remaining -= added
            elif current is None:
                added = min(64, remaining); inventory[key] = {**deepcopy(item), "count": added}; remaining -= added
            if not remaining: return
        # A full inventory drops the remainder into the local world.
        if remaining:
            self.add_entity("minecraft:item", entity.pos, dimension=entity.dimension, nbt={"item": {**item, "count": remaining}})

    def run_inventory(self, name, args, p, context, work):
        if name == "give":
            amount = p.get("amount", 1)
            if not 1 <= amount <= 32767: raise CommandError("物品数量需要 1…32767")
            item = {"id": namespaced(p["itemName"]), "count": amount, "damage": p.get("data", 0), "data": p.get("components", {})}
            targets = self.players(args[0], context, work)
            for e in targets: self.give_item(e, item)
            work.writes += len(targets)
            return bool(targets), f"向 {len(targets)} 个玩家发放 {amount} 个 {item['id']}"
        if name == "clear":
            targets = self.players(p.get("player", "@s"), context, work)
            kind = namespaced(p["itemName"]) if "itemName" in p else None
            data, maximum = p.get("data", -1), p.get("maxCount", -1)
            if maximum < -1: raise CommandError("maxCount 不能小于 -1")
            count = 0
            for e in targets:
                taken = 0
                for location, slot, item in list(self.inventory_items(e)):
                    if kind is not None and namespaced(item["id"]) != kind or data != -1 and item.get("damage", 0) != data: continue
                    amount = item.get("count", 1) if maximum <= 0 else min(item.get("count", 1), maximum - taken)
                    taken += amount
                    if maximum != 0:
                        item["count"] -= amount
                        if item["count"] == 0:
                            if location in SLOTS: e.equipment.pop(SLOTS[location], None)
                            else: e.nbt["inventory"].pop(f"{location}:{slot}", None)
                    if maximum > 0 and taken >= maximum: break
                count += taken
            work.reads += len(targets); work.writes += count if maximum else 0
            return count > 0, f"{'找到' if maximum == 0 else '清除'} {count} 个物品"
        if name in ("replaceitem", "equip"):
            if name == "equip":
                targets = self.select(args[0], context, work)
                item = {"id": namespaced(args[1]), "count": 1, "damage": 0, "data": {}}
                for e in targets: e.equipment["mainhand"] = deepcopy(item)
                work.writes += len(targets); return bool(targets), f"已装备 {len(targets)} 个实体"
            amount = p.get("amount", 1); slot = p["slotId"]
            if not 0 <= slot < 256 or not 1 <= amount <= 255: raise CommandError("无效槽位或物品数量")
            item = {"id": namespaced(p["itemName"]), "count": amount, "damage": p.get("data", 0), "data": p.get("components", {})}
            keep = p.get("oldItemHandling") == "keep"
            stores = []
            if args[0] == "block":
                pos = self.block_key(self.coordinates(args[1:4], context))
                if not self.is_container(pos): return False, "目标方块没有容器"
                stores.append((self.containers.setdefault((context.dimension, pos), {}), str(slot)))
            else:
                location = p["slotType"]
                for e in self.select(args[1], context, work):
                    if location in SLOTS:
                        if slot != 0: raise CommandError("装备槽位索引必须为 0")
                        stores.append((e.equipment, SLOTS[location]))
                    else: stores.append((e.nbt.setdefault("inventory", {}), f"{location}:{slot}"))
            count = 0
            for store, key in stores:
                if keep and key in store: continue
                if item["id"] == "minecraft:air": store.pop(key, None)
                else: store[key] = deepcopy(item)
                count += 1
            work.writes += count; return count > 0, f"替换 {count} 个槽位"
        if name == "enchant":
            targets = self.players(args[0], context, work); level = p.get("level", 1)
            if level < 1: raise CommandError("附魔等级必须大于 0")
            enchant = str(p.get("enchantmentName", p.get("enchantmentId")))
            count = 0
            for e in targets:
                if e.equipment.get("mainhand"):
                    e.equipment["mainhand"].setdefault("data", {}).setdefault("enchants", {})[enchant] = level; count += 1
            work.writes += count; return bool(count), f"为 {count} 个主手物品设置附魔"
        raise CommandError("未知物品操作")

    def is_container(self, pos):
        return self.block_at(pos).split(":")[-1] in {"chest", "trapped_chest", "barrel", "hopper", "dispenser", "dropper", "furnace", "blast_furnace", "smoker", "brewing_stand"} or "shulker_box" in self.block_at(pos)

    def run_actor(self, name, args, p, context, work):
        if name == "summon":
            kind = namespaced(args[0])
            if kind == "minecraft:player": raise CommandError("不能 summon 玩家")
            coords = p.get("spawnPos", p.get("spawnPosition", p.get("position")))
            # Actual parameter spellings are read from the hash-bound registry.
            if coords is None:
                coords = next((v for v in p.values() if isinstance(v, list) and len(v) == 3), None)
            pos = self.coordinates(coords, context) if coords else context.pos
            entity = self.add_entity(kind, pos, p.get("nameTag", ""), dimension=context.dimension)
            entity.yaw = rotation(str(p.get("yRot", p.get("y-rot", 0))), context.yaw)
            entity.pitch = rotation(str(p.get("xRot", p.get("x-rot", 0))), context.pitch)
            if "lookAtPosition" in p: entity.yaw, entity.pitch = look_at(pos, self.coordinates(p["lookAtPosition"], context))
            if "lookAtEntity" in p:
                targets = self.select(p["lookAtEntity"], context, work)
                if len(targets) != 1:
                    self.entities.pop(entity.id); raise CommandError("facing 需要一个目标")
                entity.yaw, entity.pitch = look_at(pos, targets[0].pos)
            if "spawnEvent" in p: entity.nbt["last_event"] = p["spawnEvent"]
            work.writes += 1; return True, f"已生成 {kind} @ {tuple(round(v, 2) for v in pos)}"
        if name == "teleport":
            targets = self.select(p.get("victim", "@s"), context, work)
            coords = p.get("destination")
            if isinstance(coords, list): pos = self.coordinates(coords, context)
            else:
                destination = self.select(str(coords), context, work)
                if len(destination) != 1: return False, "传送目的地必须匹配一个实体"
                pos = destination[0].pos
            if p.get("checkForBlocks", False) and (self.block_at(pos) != "minecraft:air" or self.block_at((pos[0], pos[1] + 1, pos[2])) != "minecraft:air"): return False, "目的地被方块阻挡"
            facing = None
            if "lookAtPosition" in p: facing = self.coordinates(p["lookAtPosition"], context)
            if "lookAtEntity" in p:
                selected = self.select(p["lookAtEntity"], context, work)
                if len(selected) != 1: return False, "facing 需要一个实体"
                facing = selected[0].pos
            for e in targets:
                e.pos = pos; e.dimension = context.dimension if isinstance(coords, list) else destination[0].dimension
                if facing is not None: e.yaw, e.pitch = look_at(pos, facing)
                else:
                    if "yRot" in p: e.yaw = rotation(str(p["yRot"]), e.yaw)
                    if "xRot" in p: e.pitch = max(-90, min(90, rotation(str(p["xRot"]), e.pitch)))
            work.writes += len(targets); return bool(targets), f"已传送 {len(targets)} 个实体"
        if name in ("gamemode", "xp", "effect", "damage", "event", "spawnpoint", "clearspawnpoint", "getspawnpoint", "op", "deop", "ability", "inputpermission", "recipe", "kick"):
            selector = p.get("player", p.get("target", p.get("targets", p.get("name", "@s"))))
            if name == "event": selector = args[1]
            if name == "inputpermission": selector = args[1]
            targets = self.select(selector, context, work)
            if name not in ("damage", "effect", "event"): targets = [e for e in targets if e.player]
            if not targets: return False, "未找到匹配目标"
            records = []; writes = 0
            if name == "damage" and p.get("amount", 0) < 0: raise CommandError("伤害不能为负数")
            if name == "effect":
                seconds, amplifier = p.get("seconds", 30), p.get("amplifier", 0)
                if not 0 <= seconds <= 1000000 or not 0 <= amplifier <= 255: raise CommandError("药效时间或等级越界")
            for e in targets:
                if name == "gamemode":
                    value = str(p["gameMode"])
                    value = {"0": "survival", "s": "survival", "1": "creative", "c": "creative", "2": "adventure", "a": "adventure", "6": "spectator", "d": self.settings.get("gamemode", "survival"), "default": self.settings.get("gamemode", "survival")}.get(value, value)
                    if value not in ("survival", "creative", "adventure", "spectator"): raise CommandError("未知游戏模式")
                    e.nbt["gamemode"] = value
                elif name == "xp":
                    raw = args[0]; levels = raw[-1:].lower() == "l"; value = integer(raw[:-1] if levels else raw)
                    if not levels and value < 0: raise CommandError("经验点不能为负数")
                    key = "xp_level" if levels else "xp_points"; e.nbt[key] = max(0, e.nbt.get(key, 0) + value)
                elif name == "effect":
                    effects = e.nbt.setdefault("effects", {})
                    if args[1] == "clear":
                        if "effect" in p: effects.pop(p["effect"], None)
                        else: effects.clear()
                    elif p.get("seconds", 30) == 0: effects.pop(p["effect"], None)
                    else: effects[p["effect"]] = {"expires": None if "infinite" in args else self.game_time + p.get("seconds", 30) * 20, "amplifier": p.get("amplifier", 0), "hideParticles": p.get("hideParticles", False)}
                elif name == "damage":
                    e.nbt["health"] = max(0, e.nbt.get("health", 20) - p["amount"])
                    e.nbt["last_damage_cause"] = p.get("cause", "none")
                    if e.nbt["health"] == 0: self.entities.pop(e.id, None)
                elif name == "event":
                    event = p["eventName"]; e.nbt["last_event"] = event
                    event_data = self.resources.get("entity_events", {}).get(event)
                    if event_data is not None: e.nbt.update(deepcopy(event_data))
                elif name == "spawnpoint": e.nbt["spawnpoint"] = {"position": self.coordinates(p["spawnPos"], context) if "spawnPos" in p else context.pos, "dimension": context.dimension}
                elif name == "clearspawnpoint": e.nbt.pop("spawnpoint", None)
                elif name == "getspawnpoint": records.append({"id": e.id, "spawnpoint": e.nbt.get("spawnpoint", self.settings["worldspawn"])}); continue
                elif name in ("op", "deop"): e.nbt["permission_level"] = 1 if name == "op" else 0
                elif name == "ability":
                    abilities = e.nbt.setdefault("abilities", {})
                    if "value" not in p: records.append({"id": e.id, "abilities": abilities if "ability" not in p else {p["ability"]: abilities.get(p["ability"], False)}}); continue
                    abilities[p["ability"]] = p["value"]
                elif name == "inputpermission":
                    permissions = e.nbt.setdefault("inputpermission", {})
                    if args[0] == "query":
                        state = permissions.get(p["permission"], "enabled")
                        if "state" not in p or p["state"] == state: records.append({"id": e.id, "state": state})
                        continue
                    permissions[p["permission"]] = p["state"]
                elif name == "recipe":
                    recipes = set(e.nbt.get("recipes", [])); recipe = p["recipe"]
                    if args[0] == "give": recipes.update(self.resources.get("recipes", {}).keys() if recipe == "*" else [recipe])
                    elif recipe == "*": recipes.clear()
                    else: recipes.discard(recipe)
                    e.nbt["recipes"] = sorted(recipes)
                elif name == "kick": self.entities.pop(e.id, None)
                writes += 1
            work.writes += writes
            return bool(writes or records), self.json(records) if records else f"/{name} 更新 {writes} 个实体"
        if name == "querytarget":
            targets = self.select(args[0], context, work)
            return bool(targets), self.json([{"uniqueId": e.id, "position": dict(zip("xyz", e.pos)), "dimension": {"overworld": 0, "nether": 1, "the_end": 2}.get(e.dimension, 0), "yRot": e.yaw} for e in targets])
        if name == "ride":
            selected = self.select(args[0], context, work); action = args[1]; count = 0
            if action == "start_riding":
                vehicles = self.select(args[2], context, work)
                if len(vehicles) != 1: return False, "需要一个坐骑"
                vehicle = vehicles[0]
                for rider in selected:
                    if rider.id == vehicle.id: continue
                    cursor, visited = vehicle, {rider.id}
                    while cursor:
                        if cursor.id in visited: raise CommandError("骑乘关系不能形成环路")
                        visited.add(cursor.id); cursor = self.entities.get(cursor.nbt.get("vehicle"))
                    rider.nbt["vehicle"] = vehicle.id
                    if p.get("teleportRules", "teleport_rider") == "teleport_ride": vehicle.pos = rider.pos; vehicle.dimension = rider.dimension
                    else: rider.pos = vehicle.pos; rider.dimension = vehicle.dimension
                    count += 1
            elif action == "stop_riding":
                for e in selected: count += int(e.nbt.pop("vehicle", None) is not None)
            elif action == "evict_riders":
                ids = {e.id for e in selected}
                for e in self.entities.values():
                    if e.nbt.get("vehicle") in ids: e.nbt.pop("vehicle"); count += 1
            else:
                if len(self.entities) + len(selected) > self.MAX_ENTITIES: raise CommandError("生成骑乘实体超出数量上限")
                for e in selected:
                    created = self.add_entity(namespaced(p["entityType"]), e.pos, p.get("nameTag", ""), dimension=e.dimension)
                    rider, vehicle = (e, created) if action == "summon_ride" else (created, e)
                    rider.nbt["vehicle"] = vehicle.id; count += 1
            work.writes += count; return bool(count), f"更新 {count} 个骑乘关系"
        if name == "spreadplayers":
            x, z = rotation(args[0], context.pos[0]), rotation(args[1], context.pos[2])
            spacing, radius = number(args[2]), number(args[3])
            if spacing < 0 or radius < 1 or radius < spacing: raise CommandError("无效扩散距离")
            targets = self.select(args[4], context, work); positions = []
            maximum = rotation(args[5], context.pos[1]) if len(args) > 5 else build_height(context.dimension)[1] - 1
            for e in targets:
                for attempt in range(1000):
                    self.spend(1)
                    px, pz = self.rng.uniform(x - radius, x + radius), self.rng.uniform(z - radius, z + radius)
                    if all(math.hypot(px - a, pz - c) >= spacing for a, b, c in positions):
                        heights = [by for (bx, by, bz), kind in self.blocks.items() if bx == math.floor(px) and bz == math.floor(pz) and by < maximum and kind not in ("minecraft:air", "minecraft:water", "minecraft:lava")]
                        if heights: positions.append((math.floor(px) + .5, max(heights) + 1, math.floor(pz) + .5)); break
                else: return False, "找不到符合间距与高度要求的地面；未移动实体"
            for e, pos in zip(targets, positions): e.pos = pos; e.dimension = context.dimension
            work.writes += len(targets); return bool(targets), f"分散 {len(targets)} 个实体"
        raise CommandError("未知实体指令")

    def scoreboard_extra(self, args, context, work):
        if args[:2] == ["objectives", "setdisplay"]:
            if len(args) not in (3, 4, 5): raise CommandError("无效 setdisplay 参数")
            slot = args[2]
            if slot not in ("list", "sidebar", "belowname"): raise CommandError("未知显示槽位")
            if len(args) == 3: self.score_displays.pop(slot, None)
            else:
                if args[3] not in self.objectives: return False, "计分目标不存在"
                order = args[4] if len(args) == 5 else "ascending"
                if order not in ("ascending", "descending") or slot == "belowname" and len(args) == 5: raise CommandError("无效排序方式")
                self.score_displays[slot] = {"objective": args[3], "order": order}
            work.writes += 1; return True, "已更新计分板显示"
        if args[:2] == ["players", "random"]:
            if len(args) != 6: raise CommandError("random 需要目标、计分项和最小/最大值")
            low, high = integer(args[4]), integer(args[5])
            if low > high: raise CommandError("最小值不能超过最大值")
            if args[3] not in self.objectives: return False, "计分目标不存在"
            holders = self.holders(args[2], context, work); scores = self.objectives[args[3]]
            self.reserve_scores(scores, holders)
            for holder in holders: scores[holder] = self.rng.randint(low, high)
            work.writes += len(holders); return bool(holders), f"随机设置 {len(holders)} 个分数"
        if args[:2] == ["players", "operation"]:
            if len(args) != 7: raise CommandError("operation 参数不完整")
            if args[3] not in self.objectives or args[6] not in self.objectives: return False, "计分目标不存在"
            op = args[4]
            if op not in ("=", "+=", "-=", "*=", "/=", "%=", "<", ">", "><"): raise CommandError("未知计分运算符")
            targets, sources = self.holders(args[2], context, work), self.holders(args[5], context, work)
            left, right = self.objectives[args[3]], self.objectives[args[6]]
            if not targets or not sources or any(s not in right for s in sources): return False, "源分数或目标不存在"
            if op in ("/=", "%=") and any(right[s] == 0 for s in sources): return False, "除数不能为 0"
            self.spend(len(targets) * len(sources))
            self.reserve_scores(left, targets)
            for target in targets:
                for source in sources:
                    a, b = left.get(target, 0), right[source]
                    if op == "><": left[target], right[source] = b, a
                    else:
                        value = {"=": lambda: b, "+=": lambda: a + b, "-=": lambda: a - b, "*=": lambda: a * b, "/=": lambda: math.trunc(a / b), "%=": lambda: a - math.trunc(a / b) * b, "<": lambda: min(a, b), ">": lambda: max(a, b)}[op]()
                        left[target] = max(-2147483648, min(2147483647, value))
            work.writes += len(targets) * len(sources) * (2 if op == "><" else 1)
            return True, f"完成 {len(targets) * len(sources)} 次计分运算"
        return None
