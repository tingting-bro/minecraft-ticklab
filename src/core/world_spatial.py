"""Coordinates, selector filters and execute contexts for the Python world."""
from dataclasses import replace
import math
import re

from .command_types import CommandError, Context, Unsupported, integer, match_range, namespaced, number, plain, split_tokens
from .command_syntax import block_states, parse_command
from .world_bounds import WORLD_COORDINATE_LIMIT


def rotation(value, base):
    return base + (number(value[1:]) if value[1:] else 0) if value.startswith("~") else number(value)


def look_at(origin, target):
    x, y, z = (b - a for a, b in zip(origin, target))
    return math.degrees(math.atan2(-x, z)), -math.degrees(math.atan2(y, math.hypot(x, z)))


class SpatialMixin:
    def coordinates(self, tokens, context):
        if len(tokens) != 3:
            raise CommandError("坐标需要 x y z 三个值")
        if any(t.startswith("^") for t in tokens):
            if not all(t.startswith("^") for t in tokens):
                raise CommandError("局部坐标不能混用其他坐标")
            left, up, forward = [number(t[1:]) if t[1:] else 0 for t in tokens]
            yaw, pitch = math.radians(context.yaw), math.radians(context.pitch)
            origin = list(context.pos)
            if context.anchor == "eyes" and context.executor in self.entities:
                origin[1] += self.eye_height(self.entities[context.executor])
            values = (origin[0] + left * math.cos(yaw) - up * math.sin(yaw) * math.sin(pitch) - forward * math.sin(yaw) * math.cos(pitch),
                      origin[1] + up * math.cos(pitch) - forward * math.sin(pitch),
                      origin[2] + left * math.sin(yaw) + up * math.cos(yaw) * math.sin(pitch) + forward * math.cos(yaw) * math.cos(pitch))
        else:
            values = tuple(rotation(t, base) for t, base in zip(tokens, context.pos))
        if not all(math.isfinite(value) for value in values):
            raise CommandError("坐标运算结果必须为有限数值")
        return tuple(max(-WORLD_COORDINATE_LIMIT, min(WORLD_COORDINATE_LIMIT, value)) for value in values)

    @staticmethod
    def eye_height(entity):
        return float(entity.nbt.get("eye_height", 1.62 if entity.player else 1.0))

    def select(self, selector, context, work):
        selector = plain(selector)
        if not selector.startswith("@"):
            candidates = list(self.entities.values())
            self.spend(len(candidates)); work.scans += len(candidates)
            found = [e for e in candidates if e.player and e.name == selector]
            work.targets += len(found)
            return found
        match = re.fullmatch(r"@(initiator|[eaprs])(?:\[(.*)\])?", selector)
        if not match:
            raise CommandError("无效目标选择器：" + selector)
        kind, body = match.groups()
        options = []
        keys = {"type", "name", "tag", "family", "r", "rm", "c", "x", "y", "z", "dx", "dy", "dz", "scores", "m", "l", "lm", "rx", "rxm", "ry", "rym", "hasitem", "haspermission", "has_property"}
        for part in split_tokens(body or "", ","):
            if "=" not in part:
                raise CommandError("选择器需要 key=value")
            key, value = (s.strip() for s in part.split("=", 1))
            if key not in keys:
                raise CommandError("未知选择器参数：" + key)
            options.append((key, value))
        opts = dict(options)
        executor = context.initiator if kind == "initiator" else context.executor
        candidates = ([self.entities[executor]] if executor in self.entities else []) if kind in ("s", "initiator") else list(self.entities.values())
        spatial = any(k in opts for k in ("x", "y", "z", "r", "rm", "dx", "dy", "dz")) or kind == "p"
        if spatial:
            candidates = [e for e in candidates if e.dimension == context.dimension]
        if kind in ("a", "p") or (kind == "r" and "type" not in opts):
            candidates = [e for e in candidates if e.player]
        self.spend(len(candidates)); work.scans += len(candidates)
        origin = tuple(number(opts[k]) if k in opts else context.pos[i] for i, k in enumerate(("x", "y", "z")))
        for key, value in options:
            inverted = value.startswith("!")
            raw = plain(value[1:] if inverted else value)
            if key in ("type", "name", "tag", "family", "m"):
                if key == "type":
                    raw = namespaced(raw)
                if key == "m":
                    raw = {"0": "survival", "s": "survival", "1": "creative", "c": "creative", "2": "adventure", "a": "adventure", "6": "spectator"}.get(raw, raw)
                def predicate(e):
                    return (e.type == raw if key == "type" else e.name == raw if key == "name" else (raw in e.tags if raw else not e.tags) if key == "tag" else raw in e.nbt.get("families", []) if key == "family" else e.player and e.nbt.get("gamemode", "survival") == raw)
                candidates = [e for e in candidates if predicate(e) != inverted]
            elif key in ("r", "rm"):
                radius = number(value)
                if radius < 0:
                    raise CommandError("选择器半径必须非负")
                candidates = [e for e in candidates if (math.dist(e.pos, origin) <= radius if key == "r" else math.dist(e.pos, origin) >= radius)]
            elif key in ("l", "lm", "rx", "rxm", "ry", "rym"):
                bound = number(value)
                def attribute(e):
                    return e.nbt.get("xp_level", 0) if key.startswith("l") else ((e.pitch if key.startswith("rx") else e.yaw) + 180) % 360 - 180
                candidates = [e for e in candidates if (not key.startswith("l") or e.player) and (attribute(e) >= bound if key.endswith("m") else attribute(e) <= bound)]
            elif key in ("scores", "haspermission", "has_property"):
                if not value.startswith("{") or not value.endswith("}"):
                    raise CommandError(key + " 需要 {key=value}")
                for pair in split_tokens(value[1:-1], ","):
                    if "=" not in pair:
                        raise CommandError("筛选项需要 key=value")
                    field, spec = [p.strip() for p in pair.split("=", 1)]
                    negate = spec.startswith("!"); spec = spec[1:] if negate else spec
                    if key == "scores":
                        match_range(0, spec)
                        candidates = [e for e in candidates if self.score_key(e) in self.objectives.get(field, {}) and match_range(self.objectives[field][self.score_key(e)], spec) != negate]
                    elif key == "haspermission":
                        if spec not in ("enabled", "disabled"):
                            raise CommandError("权限状态需要 enabled/disabled")
                        candidates = [e for e in candidates if (e.nbt.get("inputpermission", {}).get(field, "enabled") == spec) != negate]
                    else:
                        def prop(e):
                            properties = e.nbt.get("properties", {})
                            if field == "property":
                                return plain(spec) in properties
                            if field not in properties:
                                return False
                            item = properties[field]
                            if isinstance(item, (int, float)) and not isinstance(item, bool):
                                return match_range(item, spec)
                            return str(item).lower() == plain(spec).lower()
                        candidates = [e for e in candidates if prop(e) != negate]
            elif key == "hasitem":
                groups = split_tokens(value[1:-1], ",") if value.startswith("[") and value.endswith("]") else [value]
                for group in groups:
                    if not group.startswith("{") or not group.endswith("}"):
                        raise CommandError("hasitem 需要物品条件对象")
                    fields = {}
                    for pair in split_tokens(group[1:-1], ","):
                        if "=" not in pair:
                            raise CommandError("hasitem 条件需要 key=value")
                        k, v = pair.split("=", 1); fields[k.strip()] = plain(v.strip())
                    if "item" not in fields or set(fields) - {"item", "quantity", "data", "location", "slot"}:
                        raise CommandError("hasitem 缺少 item 或包含未知条件")
                    quantity = fields.get("quantity", "1.."); negate = quantity.startswith("!")
                    quantity = quantity[1:] if negate else quantity; match_range(0, quantity)
                    def item_matches(e):
                        total = 0
                        for location, slot, item in self.inventory_items(e):
                            if namespaced(item["id"]) != namespaced(fields["item"]): continue
                            if "location" in fields and fields["location"] != location: continue
                            if "slot" in fields and not match_range(slot, fields["slot"]): continue
                            if "data" in fields and item.get("damage", 0) != integer(fields["data"]): continue
                            total += item.get("count", 1)
                        return match_range(total, quantity) != negate
                    candidates = [e for e in candidates if item_matches(e)]
        if any(k in opts for k in ("dx", "dy", "dz")):
            extents = tuple(number(opts.get(k, "0")) for k in ("dx", "dy", "dz"))
            candidates = [e for e in candidates if all(min(o, o + d) <= p < max(o, o + d) + 1 for p, o, d in zip(e.pos, origin, extents))]
        count = integer(opts["c"]) if "c" in opts else 1 if kind in ("p", "r") else None
        if count == 0: raise CommandError("选择器 c 不能为 0")
        if kind == "r": self.rng.shuffle(candidates)
        elif count is not None: candidates.sort(key=lambda e: math.dist(e.pos, origin), reverse=count < 0)
        if count is not None: candidates = candidates[:abs(count)]
        work.targets += len(candidates)
        return candidates

    def execute(self, args, context, work, depth):
        if not args: raise CommandError("execute 缺少子命令")
        # The legacy origin/position/detect overloads remain registered in this build.
        grammar = parse_command("execute", args)
        if "position" in grammar and "command" in grammar:
            if len(args) < 5: raise CommandError("旧 execute 需要目标、坐标和命令")
            tail = args[4:]
            command = ["as", args[0], "at", "@s", "positioned", *args[1:4]]
            if tail[0] == "detect":
                if len(tail) < 7: raise CommandError("detect 参数不完整")
                command += ["if", "block", *tail[1:6]]; tail = tail[6:]
            return self.execute(command + ["run", *tail], context, work, depth)
        contexts, i = [context], 0
        while i < len(args):
            part = args[i]
            if part == "run":
                if i + 1 == len(args): raise CommandError("run 后需要命令")
                child = " ".join(args[i + 1:]); successes, outputs = 0, []
                for ctx in contexts:
                    success, output = self.run(child, ctx, work, depth + 1)
                    successes += int(success)
                    if len(outputs) < 2: outputs.append(output)
                return successes > 0, f"execute 派发 {len(contexts)} 次，成功 {successes} 次；" + " / ".join(outputs)
            if part in ("as", "at") or (part in ("positioned", "rotated") and args[i + 1:i + 2] == ["as"]):
                offset = 2 if part in ("positioned", "rotated") else 1
                if i + offset >= len(args): raise CommandError(part + " 缺少目标")
                expanded = []
                for ctx in contexts:
                    for entity in self.select(args[i + offset], ctx, work):
                        changes = {"executor": entity.id} if part == "as" else {"pos": entity.pos, "dimension": entity.dimension, "yaw": entity.yaw, "pitch": entity.pitch} if part == "at" else {"pos": entity.pos, "anchor": "feet"} if part == "positioned" else {"yaw": entity.yaw, "pitch": entity.pitch}
                        expanded.append(replace(ctx, **changes))
                        if len(expanded) > self.MAX_DISPATCHES: raise Unsupported("execute 超过 5000 次派发预算")
                contexts = expanded; i += offset + 1; continue
            if part == "positioned":
                coords = args[i + 1:i + 4]
                contexts = [replace(c, pos=self.coordinates(coords, c), anchor="feet") for c in contexts]; i += 4; continue
            if part == "rotated":
                if i + 2 >= len(args): raise CommandError("rotated 缺少角度")
                rotation(args[i + 1], 0); rotation(args[i + 2], 0)
                contexts = [replace(c, yaw=rotation(args[i + 1], c.yaw), pitch=max(-90, min(90, rotation(args[i + 2], c.pitch)))) for c in contexts]; i += 3; continue
            if part in ("align", "anchored", "in"):
                if i + 1 >= len(args): raise CommandError(part + " 缺少参数")
                value = args[i + 1]
                if part == "align":
                    if not value or set(value) - set("xyz") or len(value) != len(set(value)): raise CommandError("align 需要不重复的 xyz 轴")
                    contexts = [replace(c, pos=tuple(math.floor(p) if axis in value else p for axis, p in zip("xyz", c.pos))) for c in contexts]
                elif part == "anchored":
                    if value not in ("eyes", "feet"): raise CommandError("anchored 需要 eyes/feet")
                    contexts = [replace(c, anchor=value) for c in contexts]
                else:
                    dimension = {"the_end": "the_end", "end": "the_end", "nether": "nether", "overworld": "overworld"}.get(value)
                    if dimension is None: raise CommandError("未知维度")
                    converted = []
                    for c in contexts:
                        scale = (8 if c.dimension == "nether" else 1) / (8 if dimension == "nether" else 1)
                        converted.append(replace(c, dimension=dimension, pos=(c.pos[0] * scale, c.pos[1], c.pos[2] * scale)))
                    contexts = converted
                i += 2; continue
            if part == "facing":
                expanded = []
                if args[i + 1:i + 2] == ["entity"]:
                    if i + 3 >= len(args) or args[i + 3] not in ("eyes", "feet"): raise CommandError("facing entity 需要目标及 eyes/feet")
                    for c in contexts:
                        for e in self.select(args[i + 2], c, work):
                            target = (e.pos[0], e.pos[1] + (self.eye_height(e) if args[i + 3] == "eyes" else 0), e.pos[2])
                            origin = self.coordinates(["^", "^", "^"], c)
                            yaw, pitch = look_at(origin, target); expanded.append(replace(c, yaw=yaw, pitch=pitch))
                else:
                    for c in contexts:
                        yaw, pitch = look_at(self.coordinates(["^", "^", "^"], c), self.coordinates(args[i + 1:i + 4], c)); expanded.append(replace(c, yaw=yaw, pitch=pitch))
                if len(expanded) > self.MAX_DISPATCHES: raise Unsupported("execute 上下文超出预算")
                contexts = expanded; i += 4; continue
            if part in ("if", "unless"):
                if i + 1 >= len(args): raise CommandError("条件不完整")
                condition, start = args[i + 1], i
                if condition == "entity":
                    if i + 2 >= len(args): raise CommandError("entity 缺少目标")
                    predicate = lambda c: bool(self.select(args[start + 2], c, work)); i += 3
                elif condition == "block":
                    if i + 5 >= len(args): raise CommandError("block 缺少参数")
                    target, states = namespaced(args[i + 5]), None; i += 6
                    if i < len(args) and (args[i].startswith("[") or re.fullmatch(r"-?\d+", args[i])):
                        states = block_states(args[i]) if args[i].startswith("[") else {"__data__": integer(args[i])}; i += 1
                    def predicate(c):
                        pos = self.coordinates(args[start + 2:start + 5], c)
                        work.reads += 1; self.spend(1)
                        return self.matches_block(pos, target, states, c.dimension)
                elif condition == "blocks":
                    if i + 11 >= len(args) or args[i + 11] not in ("all", "masked"): raise CommandError("blocks 需要三个坐标及 all/masked")
                    predicate = lambda c: self.compare_blocks(args[start + 2:start + 12], c, work)[0]; i += 12
                elif condition == "score":
                    if i + 5 >= len(args): raise CommandError("score 缺少参数")
                    target, objective, op = args[i + 2:i + 5]
                    if op == "matches":
                        spec = args[i + 5]; match_range(0, spec); i += 6
                        def predicate(c):
                            holders = self.holders(target, c, work)
                            if len(holders) != 1: return False
                            value = self.objectives.get(objective, {}).get(holders[0])
                            return value is not None and match_range(value, spec)
                    else:
                        if op not in ("=", "<", ">", "<=", ">=") or i + 6 >= len(args): raise CommandError("无效 score 比较")
                        other, board = args[i + 5:i + 7]; i += 7
                        def predicate(c):
                            left, right = self.holders(target, c, work), self.holders(other, c, work)
                            if len(left) != 1 or len(right) != 1: return False
                            a, b = self.objectives.get(objective, {}).get(left[0]), self.objectives.get(board, {}).get(right[0])
                            return a is not None and b is not None and {"=": a == b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
                else: raise CommandError("未知 execute 条件：" + condition)
                contexts = [c for c in contexts if predicate(c) != (part == "unless")]
                if i == len(args): return bool(contexts), f"条件匹配 {len(contexts)} 个上下文"
                continue
            raise CommandError("未知 execute 子句：" + part)
        raise CommandError("execute 缺少后续子命令")
