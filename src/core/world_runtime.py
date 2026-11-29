"""Local server state and client-directed command records.

No shell, native library, socket, WSL, or original server is invoked here.
Commands that need engine services report their missing dependency explicitly.
"""
from collections import deque
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
import json
import math

from .command_types import CommandError, Context, Unsupported, Work, integer, namespaced, number, plain
from .command_syntax import parse_command
from .registry import command_index, core_registry, python_resources
from .world_resources import ResourceMixin

BLOCK_COMMANDS = {"setblock", "fill", "clone", "testforblock", "testforblocks", "structure", "gettopsolidblock", "getchunks", "getchunkdata", "countblock"}
INVENTORY_COMMANDS = {"give", "clear", "replaceitem", "equip", "enchant"}
ACTOR_COMMANDS = {"summon", "teleport", "gamemode", "xp", "effect", "damage", "event", "spawnpoint", "clearspawnpoint", "getspawnpoint", "op", "deop", "ability", "inputpermission", "recipe", "kick", "querytarget", "ride", "spreadplayers"}
CLIENT_COMMANDS = {"title", "titleraw", "camera", "camerashake", "aimassist", "controlscheme", "hud", "fog", "playsound", "stopsound", "playanimation", "particle", "music", "dialogue", "takepicture", "sendshowstoreoffer", "transfer", "codebuilder", "lesson"}
# These are native engine services, not just command grammar. Do not turn a
# catch-all dispatch into a fake successful engine operation.
ENGINE_DEPENDENCIES = {
    "script": "JavaScript 脚本运行时/调试器",
    "gametest": "GameTest 测试注册与脚本运行时",
    "dedicatedwsserver": "专用 WebSocket 服务",
    "rawrecord": "原生数据包录制器",
    "achquery": "成就查询服务及玩家数据",
    "statsquery": "统计查询服务及玩家数据",
    "geteduserverinfo": "教育版服务器信息服务",
}


class RuntimeMixin(ResourceMixin):
    def init_runtime(self, project):
        self.resources = {key: dict(value) for key, value in python_resources().items()}
        for key, entries in project.resources.items():
            self.resources.setdefault(key, {}).update(deepcopy(entries))
        self.functions = self.resources.get("functions", {})
        self.structures = deepcopy(self.resources.get("structures", {}))
        self.dimension_blocks = {"overworld": {}, "nether": {}, "the_end": {}}
        self.block_states = {key: {} for key in self.dimension_blocks}
        self.dimension_changed = {key: set() for key in self.dimension_blocks}
        self.active_dimension = "overworld"
        self.containers = {}
        self.score_displays = {}
        self.bossbars = {}
        self.settings = {"difficulty": "normal", "maxplayers": 20, "allow-cheats": True, "worldspawn": {"position": (0, project.environment.world_y, 0), "dimension": "overworld"}, "ownerid": "", "servertag": "", "globalpause": False, "immutableworld": False, "set_hardcore": False}
        self.gamerules = {"dodaylightcycle": True, "doweathercycle": True, "sendcommandfeedback": True, "commandblockoutput": True, "maxcommandchainlength": 65536, "randomtickspeed": 1}
        self.gamerules.update(deepcopy(self.resources.get("gamerules", {})))
        self.mobevents = {}
        self.tickingareas = {}
        self.scheduled = []
        self.scheduled_results = []
        self.client_events = deque(maxlen=3000)
        self.server_lists = {"allowlist": set(), "blocklist": set(), "voice": set()}
        self.permissions = {}
        self.resource_uris = {}
        self.weather_expires = None
        self.stopped = False

    @staticmethod
    def json(value):
        return json.dumps(value, ensure_ascii=False, default=lambda v: sorted(v) if isinstance(v, set) else str(v))

    @contextmanager
    def dimension_scope(self, dimension):
        """Temporarily select block storage, including for remote owned agents."""
        previous = self.active_dimension
        self.dimension_blocks[previous] = self.blocks
        self.dimension_changed[previous] = self.changed
        self.active_dimension = dimension
        self.blocks = self.dimension_blocks.setdefault(dimension, {})
        self.changed = self.dimension_changed.setdefault(dimension, set())
        self.block_states.setdefault(dimension, {})
        try:
            yield
        finally:
            self.active_dimension = previous
            self.blocks = self.dimension_blocks[previous]
            self.changed = self.dimension_changed[previous]

    def run(self, command, context, work=None, depth=0):
        with self.dimension_scope(context.dimension):
            return self._run(command, context, work, depth)

    def advance_runtime(self, ticks):
        if ticks < 0: raise CommandError("时间不能倒退")
        if self.gamerules.get("dodaylightcycle", True) and not self.settings["globalpause"]: self.time += ticks
        self.game_time += ticks
        for e in self.entities.values():
            effects = e.nbt.get("effects", {})
            if not isinstance(effects, dict): continue
            for key, effect in list(effects.items()):
                if isinstance(effect, dict) and isinstance(effect.get("expires"), (int, float)) and effect["expires"] <= self.game_time: effects.pop(key)
        if self.weather_expires is not None and self.game_time >= self.weather_expires:
            self.weather = "clear"; self.weather_expires = None

    def snapshot(self):
        return {"settings": deepcopy(self.settings), "gamerules": deepcopy(self.gamerules), "time": self.time, "game_time": self.game_time, "weather": self.weather,
                "actors": [{**asdict(e), "tags": sorted(e.tags)} for e in self.entities.values()],
                "score_displays": deepcopy(self.score_displays), "structures": sorted(self.structures), "tickingareas": deepcopy(self.tickingareas),
                "bossbars": deepcopy(self.bossbars),
                "scheduled": [{k: v for k, v in item.items() if k != "context"} for item in self.scheduled], "client_events": list(self.client_events),
                "block_states": {dim: [{"pos": pos, "states": data} for pos, data in states.items()] for dim, states in self.block_states.items()},
                "dimension_block_counts": {dim: len(blocks) for dim, blocks in self.dimension_blocks.items()}}

    def run_extended(self, name, args, p, context, work, depth):
        if name in BLOCK_COMMANDS: return self.run_blocks(name, args, p, context, work)
        if name in INVENTORY_COMMANDS: return self.run_inventory(name, args, p, context, work)
        if name in ACTOR_COMMANDS: return self.run_actor(name, args, p, context, work)
        if name in CLIENT_COMMANDS: return self.run_client(name, args, p, context, work)
        if name in ("function", "schedule", "loot", "place", "locate", "agent", "tickingarea", "itemswithtag", "tagsfromitem", "recipesfor"):
            return self.run_resource(name, args, p, context, work, depth)
        if name in ENGINE_DEPENDENCIES:
            # Optional recorded query datasets can satisfy read-only service queries.
            dataset = self.resources.get("service_data", {}).get(name)
            if dataset is not None and name in ("achquery", "statsquery", "geteduserverinfo"):
                key = ":".join(map(plain, args))
                value = dataset.get(key) if isinstance(dataset, dict) else dataset
                return value is not None, self.json(value)
            raise Unsupported(f"/{name} 语法已解析；尚未移植依赖：{ENGINE_DEPENDENCIES[name]}")
        if name == "bossbar":
            action = args[0]
            if action == "list": return True, self.json(self.bossbars)
            key = plain(args[1])
            if action == "add":
                if key in self.bossbars: return False, "Bossbar 已存在"
                self.bossbars[key] = {"name": p["name"], "value": 0, "max": 100, "visible": True, "color": "white", "players": []}
            elif key not in self.bossbars: return False, "Bossbar 不存在"
            elif action == "remove": self.bossbars.pop(key)
            elif action == "get": return True, self.json(self.bossbars[key][p["option"]])
            else:
                field = p["option"]
                value = [e.id for e in self.players(p["players"], context, work)] if field == "players" else p[field]
                if field in ("max", "value") and value < (1 if field == "max" else 0): raise CommandError("Bossbar 数值越界")
                self.bossbars[key][field] = value
            work.writes += 1; return True, "已更新 Bossbar"
        if name == "help":
            catalog = command_index()
            if args and not args[0].isdigit():
                definition = catalog.get(plain(args[0]).lstrip("/"))
                return bool(definition), "\n".join(o["syntax"] for o in definition["overloads"]) if definition else "未知命令"
            page = integer(args[0]) if args else 1
            names = sorted(n for n, d in catalog.items() if "canonical_name" not in d)
            if not 1 <= page <= math.ceil(len(names) / 7): return False, "帮助页超出范围"
            return True, "\n".join(names[(page - 1) * 7:page * 7])
        if name in ("list", "listd"):
            players = [e for e in self.entities.values() if e.player]
            work.reads += len(players)
            return True, self.json([{"name": e.name, "id": e.id, "permission": e.nbt.get("permission_level", 0)} for e in players]) if args else f"在线玩家 {len(players)}/{self.settings['maxplayers']}：" + ", ".join(e.name for e in players)
        if name == "gamerule":
            if not args: return True, self.json(self.gamerules)
            key = args[0].lower()
            if len(args) == 1: return True, f"{key} = {self.gamerules.get(key, False)}"
            value = p["value"]
            if isinstance(value, int) and not isinstance(value, bool) and value < 0: raise CommandError("规则数值不能为负数")
            self.gamerules[key] = value; work.writes += 1
            return True, f"{key} = {value}"
        if name in ("difficulty", "changesetting", "setmaxplayers", "set_hardcore", "globalpause", "immutableworld", "ownerid", "servertag", "enableedunpc"):
            key = args[0] if name == "changesetting" else "maxplayers" if name == "setmaxplayers" else name
            values = args[1:] if name == "changesetting" else args
            if not values: return True, str(self.settings.get(key, False))
            value = list(p.values())[-1]
            if key == "difficulty":
                value = {"0": "peaceful", "p": "peaceful", "1": "easy", "e": "easy", "2": "normal", "n": "normal", "3": "hard", "h": "hard"}.get(str(value), value)
                if value not in ("peaceful", "easy", "normal", "hard"): raise CommandError("未知难度")
            if key == "maxplayers" and not 1 <= value <= 100000: raise CommandError("maxPlayers 超出范围")
            self.settings[key] = value; work.writes += 1; return True, f"{key} = {value}"
        if name == "servercfg":
            try: value = json.loads(plain(args[0]))
            except ValueError: raise CommandError("servercfg 需要 JSON 配置") from None
            if not isinstance(value, dict): raise CommandError("servercfg 需要对象")
            self.settings["servercfg"] = value; work.writes += 1; return True, "已更新内存服务器配置"
        if name == "setworldspawn":
            self.settings["worldspawn"] = {"position": self.coordinates(args, context) if args else context.pos, "dimension": context.dimension}
            work.writes += 1; return True, self.json(self.settings["worldspawn"])
        if name == "daylock":
            locked = p.get("lock", True); self.gamerules["dodaylightcycle"] = not locked
            if locked: self.time = 5000
            work.writes += 1; return True, f"daylock = {locked}"
        if name == "weather":
            if args[0] == "query": return True, "天气 = " + self.weather
            duration = p.get("duration")
            if duration is not None and not 0 <= duration <= 1000000: raise CommandError("天气时长超出范围")
            self.weather = args[0]; self.weather_expires = self.game_time + duration * 20 if duration is not None else None
            work.writes += 1; return True, "天气 = " + self.weather
        if name == "toggledownfall":
            self.weather = "rain" if self.weather == "clear" else "clear"; work.writes += 1; return True, "天气 = " + self.weather
        if name == "mobevent":
            event = args[0]
            if len(args) > 1: self.mobevents[event] = p["value"]; work.writes += 1
            return True, f"{event} = {self.mobevents.get(event, True)}"
        if name == "worldbuilder":
            players = self.players("@s", context, work)
            for e in players: e.nbt.setdefault("abilities", {})["worldbuilder"] = not e.nbt.get("abilities", {}).get("worldbuilder", False)
            work.writes += len(players); return bool(players), "已切换 worldbuilder" if players else "需要玩家执行者"
        if name == "removeedunpc":
            ids = [e.id for e in self.entities.values() if e.type == "minecraft:npc"]
            for key in ids: self.entities.pop(key)
            work.writes += len(ids); return bool(ids), f"移除 {len(ids)} 个 NPC"
        if name in ("allowlist", "blocklist", "voice"):
            action, entries = args[0], self.server_lists[name]
            if action == "list": return True, self.json(sorted(entries))
            if action in ("on", "off"): self.settings["allowlist_enabled"] = action == "on"
            elif action in ("add", "ban", "remove", "unban", "addxuid", "removexuid"):
                if len(args) < 2: raise CommandError("该操作需要玩家标识")
                if action in ("add", "ban", "addxuid"): entries.add(plain(args[1]))
                else: entries.discard(plain(args[1]))
            elif action == "reload":
                configured = self.resources.get("server_lists", {}).get(name)
                if configured is not None: entries.clear(); entries.update(configured)
            work.writes += 1; return True, f"{name} {action}：内存列表已更新"
        if name == "permission":
            if args[0] == "list": return True, self.json(self.permissions)
            if args[0] == "reload": self.permissions = deepcopy(self.resources.get("permissions", {}))
            elif args[0] == "del" and len(args) >= 2: self.permissions.pop(plain(args[1]), None)
            elif len(args) >= 2: self.permissions[plain(args[1])] = plain(args[2]) if len(args) > 2 else args[0]
            else: raise CommandError("permission 缺少玩家标识")
            work.writes += 1; return True, "已更新内存权限表"
        if name == "resourceuri":
            if not args: return True, self.json(self.resource_uris)
            action = args[0]
            if action == "clear": self.resource_uris.clear()
            else:
                key = p.get("name", "default")
                if "uri" not in p: return True, self.resource_uris.get(key, "")
                self.resource_uris[key] = p["uri"]
            work.writes += 1; return True, self.json(self.resource_uris)
        if name in ("reload", "reloadconfig", "reloadpacketlimitconfig"):
            self.settings[name + "_count"] = self.settings.get(name + "_count", 0) + 1
            if name == "reload": self.functions = deepcopy(self.resources.get("functions", {}))
            work.writes += 1; return True, "已重新载入工程中的本地配置"
        if name == "clearrealmevents":
            self.settings["realmevents"] = []; work.writes += 1; return True, "已清空本地事件列表"
        if name in ("stop", "restart"):
            self.stopped = True; self.settings["lifecycle"] = name; work.writes += 1
            return True, "已停止本轮内存世界；" + name
        if name == "save":
            action = args[0]
            if action == "hold": self.settings["save_hold"] = True
            elif action == "resume": self.settings["save_hold"] = False
            else: return True, self.json({"ready": True, "hold": self.settings.get("save_hold", False), "storage": "memory"})
            work.writes += 1; return True, "已更新内存保存状态"
        if name == "scriptevent":
            event_id = args[0]
            if ":" not in event_id: raise CommandError("scriptevent ID 需要 namespace:id")
            handlers = self.resources.get("script_events", {}).get(event_id)
            if handlers is None: return False, "工程中未注册该脚本事件处理器"
            return self.run_lines(handlers, context, work, depth)
        if name == "codebuilder_actorinfo":
            targets = self.select(args[1], context, work)
            return bool(targets), self.json([{ "id": e.id, "inventory": list(self.inventory_items(e))} for e in targets])
        return None

    def run_client(self, name, args, p, context, work):
        """Store the observable command request; no actual client is connected."""
        if name == "particle":
            position = p.get("position")
            event = {"command": name, "parameters": p, "dimension": context.dimension, "position": self.coordinates(position, context) if position else context.pos}
            self.client_events.append(event); work.writes += 1
            return True, "已记录本地粒子事件（无客户端渲染）"
        selector = p.get("players", p.get("player", p.get("target", p.get("victim", p.get("targetPlayer", "@a")))))
        targets = self.players(selector, context, work)
        if name == "playanimation": targets = self.select(p.get("entity", args[0]), context, work)
        if not targets: return False, "未找到匹配客户端目标"
        for e in targets:
            state = e.nbt.setdefault("client", {})
            if not isinstance(state, dict): raise CommandError("实体 client 元数据需要对象")
            if name in ("title", "titleraw"):
                action = args[1]
                titles = state.setdefault("title", {"times": [10, 70, 20]})
                if action in ("clear", "reset"):
                    times = titles.get("times", [10, 70, 20]); titles.clear(); titles["times"] = [10, 70, 20] if action == "reset" else times
                elif action == "times":
                    times = list(map(integer, args[2:5]))
                    if min(times) < 0: raise CommandError("标题时间不能为负数")
                    titles["times"] = times
                else:
                    if name == "titleraw":
                        raw = json.loads(" ".join(args[2:])); titles[action] = self.render_rawtext(raw, context, work)
                    else: titles[action] = self.expand_message_selectors(" ".join(args[2:]), context, work, allow_empty=True)
            elif name == "fog":
                stack = state.setdefault("fog", []); action = args[1]; key = p["userProvidedId"]
                if action == "push": stack.append({"id": key, "fog": p["fogId"]})
                elif action == "remove": state["fog"] = [v for v in stack if v["id"] != key]
                else:
                    found = next((i for i in range(len(stack) - 1, -1, -1) if stack[i]["id"] == key), None)
                    if found is not None: stack.pop(found)
            elif name == "camera":
                action = args[1]; camera = state.setdefault("camera", {})
                if action == "clear": camera.clear()
                elif action == "remove_target": camera.pop("target_entity", None)
                elif action == "fov_clear": camera.pop("fov_set", None)
                else: camera[action] = deepcopy(p)
            elif name in ("controlscheme", "aimassist"):
                if args[1] == "clear": state.pop(name, None)
                else: state[name] = deepcopy(p)
            elif name == "camerashake":
                if args[0] == "stop": state.pop(name, None)
                else: state[name] = deepcopy(p)
            elif name == "hud": state.setdefault("hud", {})[p.get("hud_element", "all")] = p["visible"]
            elif name == "stopsound":
                sounds = state.setdefault("sounds", [])
                state["sounds"] = [s for s in sounds if s.get("sound") != p["sound"]] if "sound" in p else []
            elif name == "playsound": state.setdefault("sounds", []).append(deepcopy(p))
            elif name == "music":
                action = args[0]; music = state.setdefault("music", {"queue": []})
                if action == "stop": music.pop("current", None); music["queue"] = []
                elif action == "volume": music["volume"] = p["volume"]
                elif action == "queue": music["queue"].append(deepcopy(p))
                else: music["current"] = deepcopy(p)
            else: state[name] = deepcopy(p)
        event = {"tick": self.game_time, "command": name, "targets": [e.id for e in targets], "parameters": deepcopy(p)}
        self.client_events.append(event); work.writes += len(targets)
        return True, f"/{name} 更新 {len(targets)} 个本地客户端状态（无网络发送/渲染）"
