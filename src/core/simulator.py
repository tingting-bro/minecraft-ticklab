from __future__ import annotations

import heapq
from collections import Counter, deque
from time import perf_counter

from .commands import CommandError, Context, Unsupported, Work, World
from .registry import catalog_with_implementation, core_registry
from .world_runtime import ENGINE_DEPENDENCIES, CLIENT_COMMANDS
from src.models.project import SimulationRequest

MODEL_VERSION = "heuristic-0.3.0"
DIRECTIONS = {"east": (1, 0), "south": (0, 1), "west": (-1, 0), "north": (0, -1)}
MAX_EXECUTIONS = 50000
MAX_EVENTS = 50000
MAX_LOGS = 3000
MAX_TIMELINE_POINTS = 4000
WORLD_WORK_PER_TICK = 2000000

COMMANDS = [
    {"name": entry["name"], "syntax": "\n".join(o["syntax"] for o in entry["overloads"]),
     "description": "Python 内存世界执行；具体模型范围见实现覆盖报告" if entry["name"] not in CLIENT_COMMANDS else "本地客户端状态与事件记录；不发送网络数据或渲染",
     "support": "partial"}
    for entry in core_registry()["commands"] if entry["name"] not in ENGINE_DEPENDENCIES
]

LIMITATIONS = [
    "结果为未校准的启发式估算，不是所提供服务端 ELF 的实测或完整反编译结果。",
    "目录来自指定核心的静态注册调用与运行帮助；目录收录不等于 Python 世界实现了全部执行行为，registered 状态仅表示已恢复核心注册信息。",
    "世界以空气方块和工程内明确放置的实体、玩家及计分记录开始；空工程为 0 实体 0 玩家。每次运行重建世界，不加载存档和行为包。",
    "支持独立维度方块与实体上下文；不模拟 AI、寻路、流体、光照、邻居更新、红石电路、区块生成、网络、插件和 GC。",
    "选择器支持物品、装备、分数、权限、家族、属性、等级、模式和角度筛选；家族与属性依赖工程实体元数据。",
    "CPU 核心数和内存容量不线性折算耗时；L3 缓存系数和频率缩放是待校准假设，无法代表不同 CPU 的 IPC。",
    "未实现命令的估算成本为 0，结果会显式标记不完整，可能低估总耗时。",
    "Tick 数无预设上限；循环链重复访问时截断，每 Tick 最多处理 50000 个事件（包括跳过），保留最近 3000 条日志。长时间线按区间展示均值和峰值，汇总覆盖全部 Tick。",
    "初始实体不执行 AI 和自动移动；summon/setblock 不校验完整 ID 注册表，方块朝向只有水平四方向。",
    "装备、药效、游戏模式、朝向、物品栏、函数、调度和结构由 Python 状态实现；任意 NBT、附魔适用性、物品堆叠上限与原版引擎行为尚未逐项等价验证。",
]


def command_catalog():
    return {**catalog_with_implementation(COMMANDS), "limitations": LIMITATIONS, "model_version": MODEL_VERSION,
            "implementation_coverage": {"backend": "pure_python", "canonical_commands": len(core_registry()["commands"]),
                "local_handler_commands": len(COMMANDS), "native_service_dependencies": ENGINE_DEPENDENCIES,
                "client_state_commands": sorted(CLIENT_COMMANDS), "native_semantic_equivalence": False}}


def estimate(work: Work, command: str, environment) -> float:
    """Reference model in milliseconds; all coefficients are explicit assumptions.

    (0.008 dispatch + 0.00018 scan + 0.00012 target + 0.00008 read
     + 0.00035 write) * (3.6 / GHz) * cache_factor * calibration_factor.
    CPU L3 cache factor ranges 1..1.15 below the 16 MB reference. Cores and
    memory are intentionally not used as a magic linear speed multiplier.
    """
    reference = 0.008 * work.dispatches + 0.00018 * work.scans + 0.00012 * work.targets + 0.00008 * work.reads + 0.00035 * work.writes
    cache_factor = 1 + 0.15 * max(0, 16 - environment.cache_mb) / 16
    return reference * (3.6 / environment.cpu_ghz) * cache_factor * environment.calibration_factor


class TickTimeline:
    """Bound chart storage while keeping exact weighted whole-run statistics."""

    def __init__(self, ticks, start_tick, baseline):
        self.ticks, self.baseline = ticks, baseline
        self.stride = max(1, (ticks + MAX_TIMELINE_POINTS - 1) // MAX_TIMELINE_POINTS)
        self.items = [{"tick": start_tick + offset, "end_tick": start_tick + min(ticks, offset + self.stride) - 1,
                       "tick_count": min(self.stride, ticks - offset), "command_ms": 0.0, "executions": 0,
                       "peak_mspt": baseline} for offset in range(0, ticks, self.stride)]
        self.histogram = Counter()
        self.active_tick, self.cost, self.count, self.active_count = None, 0.0, 0, 0
        self.command_ms = 0.0

    def add(self, tick, cost):
        if tick != self.active_tick:
            self.flush()
            self.active_tick = tick
        self.cost += cost
        self.count += 1

    def flush(self):
        if self.active_tick is None:
            return
        mspt = round(self.baseline + self.cost, 6)
        command_ms = round(self.cost, 6)
        self.histogram[mspt] += 1
        self.active_count += 1
        self.command_ms += command_ms
        item = self.items[self.active_tick // self.stride]
        item["command_ms"] += command_ms
        item["executions"] += self.count
        item["peak_mspt"] = max(item["peak_mspt"], mspt)
        self.active_tick, self.cost, self.count = None, 0.0, 0

    def finish(self):
        self.flush()
        self.histogram[round(self.baseline, 6)] += self.ticks - self.active_count
        for item in self.items:
            item["command_ms"] = round(item["command_ms"] / item["tick_count"], 6)
            item["mspt"] = round(self.baseline + item["command_ms"], 6)
            item["tps"] = round(1000 / max(50, item["mspt"]), 4)
        duration = sum(max(50, mspt) * count for mspt, count in self.histogram.items())
        target, cumulative, p95 = (self.ticks * 95 + 99) // 100, 0, 0
        for mspt, count in sorted(self.histogram.items()):
            cumulative += count
            if cumulative >= target:
                p95 = mspt
                break
        return {"avg_mspt": round(sum(mspt * count for mspt, count in self.histogram.items()) / self.ticks, 6),
                "peak_mspt": max(mspt for mspt, count in self.histogram.items() if count), "p95_mspt": p95,
                "estimated_tps": round(self.ticks * 1000 / duration, 4), "command_ms": round(self.command_ms, 6),
                "simulated_duration_ms": round(duration, 3)}


def simulate(request: SimulationRequest, *, world_factory=World):
    started = perf_counter()
    project, ticks = request.project, request.ticks
    env = project.environment
    world = world_factory(project)
    by_id = {b.id: b for b in project.blocks}
    by_cell = {(b.x, b.z): b for b in project.blocks}
    stats = {b.id: {"block_id": b.id, "executions": 0, "successful": 0, "failed": 0, "skipped": 0, "total_ms": 0.0, "avg_ms": 0.0, "last_output": "尚未执行", "last_cost_ms": None, "last_tick": None, "last_status": None, "last_command": None} for b in project.blocks}
    timeline = TickTimeline(ticks, request.start_tick, env.baseline_mspt)
    last_success = {}
    logs, warnings = deque(maxlen=MAX_LOGS), []
    events = []
    serial, executions, total_log_count = 0, 0, 0
    unsupported_seen, stopped = False, False
    world_tick = 0
    budget_tick, tick_executions, tick_events, world_operations = 0, 0, 0, 0
    triggered = set(request.trigger_ids)

    def warn(message):
        if message not in warnings and len(warnings) < 100:
            warnings.append(message)

    def schedule(tick, block_id, path=None, propagation_priority=None):
        nonlocal serial
        if tick < ticks:
            serial += 1
            priority = serial if propagation_priority is None else propagation_priority
            heapq.heappush(events, (tick, priority, serial, block_id, path))

    def enter_tick(tick):
        nonlocal budget_tick, tick_executions, tick_events, world_operations
        if tick != budget_tick:
            world_operations += WORLD_WORK_PER_TICK - world.work_remaining
            world.work_remaining = WORLD_WORK_PER_TICK
            world.budget_exhausted = False
            budget_tick, tick_executions, tick_events = tick, 0, 0

    for block in project.blocks:
        if block.type == "chain":
            continue
        # A selected manual pulse restricts execution to selected roots. Other
        # roots must not unexpectedly execute during right-click execution.
        if triggered and block.id not in triggered:
            continue
        if block.id not in triggered and not (block.always_active or block.powered):
            continue
        if block.type == "repeat":
            first = 0 if block.execute_first_tick else max(1, block.delay_ticks)
        else:
            first = block.delay_ticks
        schedule(first, block.id)

    if not events and project.blocks:
        warn("本轮没有可执行入口：连锁方块不会自行启动；需要红石且未供电的入口不会自动执行。")

    scheduled_successful = scheduled_failed = 0
    while events or any(job["due"] < ticks for job in getattr(world, "scheduled", [])):
        if getattr(world, "stopped", False):
            warn("内存世界已收到 stop/restart，本轮后续指令停止执行。")
            stopped = True
            break
        due_job = min(getattr(world, "scheduled", []), key=lambda job: job["due"], default=None)
        if due_job is not None and due_job["due"] < ticks and (not events or due_job["due"] < events[0][0]):
            enter_tick(due_job["due"])
            if tick_executions >= MAX_EXECUTIONS or tick_events >= MAX_EVENTS or world.budget_exhausted:
                stopped = True; warn("计划任务达到当前 Tick 的执行预算，后续任务已截断。")
                break
            world.scheduled.remove(due_job)
            tick = due_job["due"]
            world.advance_ticks(tick - world_tick); world_tick = tick
            work = Work(); line = "function " + due_job["function"]
            try:
                success, output = world.run(line, due_job["context"], work)
                status = "success" if success else "failed"
            except Unsupported as error:
                status, output = "unsupported", str(error); unsupported_seen = True
                warn(output)
            except (CommandError, ValueError, TypeError, KeyError, IndexError) as error:
                status, output = "failed", str(error)
            cost = estimate(work, line, env) if status != "unsupported" or work.writes or work.dispatches > 1 else 0
            scheduled_successful += int(status == "success"); scheduled_failed += int(status != "success")
            logs.append({"tick": request.start_tick + tick, "block_id": None, "source": "schedule", "command": line, "status": status, "execution_index": executions, "cost_ms": round(cost, 6), "output": output})
            executions += 1; total_log_count += 1
            tick_executions += 1; tick_events += 1
            timeline.add(tick, cost)
            continue
        if not events:
            break
        tick, priority, _, block_id, path = heapq.heappop(events)
        block = by_id[block_id]
        enter_tick(tick)
        if tick_executions >= MAX_EXECUTIONS or tick_events >= MAX_EVENTS or world.work_remaining <= 0:
            warn("达到单 Tick 命令执行或调度事件预算（最多 50000，包含跳过），后续事件已截断；该结果不完整。")
            stopped = True
            break
        world.advance_ticks(tick - world_tick)
        world_tick = tick
        if path is None:
            path = set()
        if block_id in path:
            warn("命令链形成环路：同次传播再次访问相同方块时已截断。")
            stopped = True
            continue
        path.add(block_id)
        stat = stats[block_id]
        status, output, cost = "success", "", 0.0
        execution_index = None
        dx, dz = DIRECTIONS[block.facing]
        source = block.structure_source
        behind = by_id.get(source.condition_id) if source else by_cell.get((block.x - dx, block.z - dz))
        powered = block.always_active or block.powered or (block.type != "chain" and block.id in triggered)
        condition = not block.conditional or (behind is not None and last_success.get(behind.id, False))
        if not powered:
            status, output = "skipped", "需要红石且未供电，跳过该方块"
        elif not condition:
            status, output = "skipped", "有条件执行：自身朝向后方的命令方块最近一次未成功，跳过"
        else:
            execution_index = executions
            work = Work()
            try:
                position = source.position if source else (block.x, env.world_y, block.z)
                success, output = world.run(block.command, Context(position), work)
                status = "success" if success else "failed"
                cost = estimate(work, block.command, env)
            except Unsupported as error:
                status, output = "unsupported", str(error)
                unsupported_seen = True
                # Partial execute dispatch can have altered world. Retain work
                # already performed, but never pretend full-command coverage.
                cost = estimate(work, block.command, env) if work.dispatches > 1 or work.writes else 0.0
                warn(f"/{block.command.strip().lstrip('/').split(' ', 1)[0] or '(空)'}：{output}")
            except CommandError as error:
                status, output = "failed", str(error)
                cost = estimate(work, block.command, env)
            except (ValueError, OverflowError, TypeError, KeyError, IndexError) as error:
                status, output = "failed", f"命令参数无法解析：{error}"
                cost = estimate(work, block.command, env)
            executions += 1
            tick_executions += 1
            stat["executions"] += 1
            stat["successful" if status == "success" else "failed"] += 1
            stat["total_ms"] += cost
            stat["last_cost_ms"] = round(cost, 6)
            stat["last_tick"] = request.start_tick + tick
            stat["last_status"] = status
            stat["last_command"] = block.command
            stat["last_output"] = output
            timeline.add(tick, cost)
        if status == "skipped":
            stat["skipped"] += 1
        last_success[block_id] = status == "success"
        logs.append({"tick": request.start_tick + tick, "block_id": block_id, "command": block.command, "status": status, "execution_index": execution_index, "cost_ms": round(cost, 6), "output": output})
        total_log_count += 1
        tick_events += 1
        if world.work_remaining < 100 or world.budget_exhausted:
            warn("世界操作预算接近上限，后续事件已截断；该结果不完整。")
            stopped = True
            break
        next_block = by_id.get(source.next_id) if source else by_cell.get((block.x + dx, block.z + dz))
        if next_block is not None and next_block.type == "chain":
            # Contiguous zero-delay chains finish before another independent
            # root at the same tick. Delayed continuations rejoin the due queue.
            schedule(tick + next_block.delay_ticks, next_block.id, path, priority if next_block.delay_ticks == 0 else None)
        if block.type == "repeat":
            schedule(tick + max(1, block.delay_ticks), block.id)

    if not stopped and ticks - 1 > world_tick:
        world.advance_ticks(ticks - 1 - world_tick)
    if total_log_count > MAX_LOGS:
        warn("执行日志仅保留最近 3000 条；汇总和每 Tick 成本包含全部已执行事件。")
    if unsupported_seen:
        warn("存在未实现命令或语法，本轮性能估算不完整；不能用该结果判断真实服务端可承受的负载。")
    if not project.blocks:
        warn("画布为空，本轮仅显示设定的基础 MSPT。")
    if env.version != "1.21.130":
        warn(f"工程版本为 {env.version}；本模型按基岩版命令子集实现，未逐版本校验。")
    if env.calibration_factor != 1:
        warn("使用了手动校准系数；该值未绑定核心版本和硬件实测档案。")
    for stat in stats.values():
        stat["avg_ms"] = round(stat["total_ms"] / stat["executions"], 6) if stat["executions"] else 0
        stat["total_ms"] = round(stat["total_ms"], 6)
    summary = {
        "ticks": ticks, "executions": executions,
        "successful": sum(s["successful"] for s in stats.values()) + scheduled_successful,
        "failed": sum(s["failed"] for s in stats.values()) + scheduled_failed,
        "skipped": sum(s["skipped"] for s in stats.values()),
        **timeline.finish(),
        "wall_time_ms": round((perf_counter() - started) * 1000, 3),
    }
    return {
        "mode": "estimated", "model_version": MODEL_VERSION, "summary": summary,
        "complete": not stopped and not unsupported_seen,
        "limits": {"budget_scope": "per_tick", "max_executions": MAX_EXECUTIONS, "max_events": MAX_EVENTS, "max_logs": MAX_LOGS, "world_work_budget": WORLD_WORK_PER_TICK, "world_operations": world_operations + WORLD_WORK_PER_TICK - world.work_remaining, "total_log_count": total_log_count, "logs_truncated": total_log_count > MAX_LOGS, "timeline_stride": timeline.stride},
        "timeline": timeline.items, "blocks": list(stats.values()), "logs": list(logs),
        "warnings": warnings, "world": {"entities": len(world.entities), "players": sum(e.player for e in world.entities.values()), "non_player_entities": sum(not e.player for e in world.entities.values()), "changed_blocks": sum(len(changed) for changed in getattr(world, "dimension_changed", {"overworld": world.changed}).values()), "scoreboards": world.objectives, "scoreboard_entity_entries": sum(key.startswith("@entity:") for scores in world.objectives.values() for key in scores), "scoreboard_fake_entries": sum(not key.startswith("@entity:") for scores in world.objectives.values() for key in scores)},
        "runtime_state": world.snapshot() if hasattr(world, "snapshot") else {},
        "assumptions": [
            "独立运行：每次请求从工程 entities 和 scoreboards 重建空气世界；空工程 0 玩家 0 实体，不生成随机假实体。单步只模拟新世界的 1 Tick，不连续延续上次世界。",
            "初始实体严格按每组 count 展开，实例 ID 为 groupId:index；计分键 @entity:groupId:index 标识实体身份，虚拟计分对象按 holder 名称独立存储，不生成实体。",
            "实体装备、NBT、身体和头部朝向保存在工程中；当前不解释任意核心 NBT 和装备数据，也不模拟旋转对游戏行为的影响。",
            "summon/setblock/fill 的实体和方块 ID 未对照核心注册表校验；仿真成功不能证明该 ID 能在真实核心执行。",
            "选择器采用模型语义：@r 默认只选玩家，带显式 type 参数时允许非玩家；该细节尚未在所提供核心上实测核验。",
            "世界时间从 0 开始，每个模拟 Tick 推进 1；同 Tick 命令共用时刻。time set/add 仅修改昼夜时间，gametime 独立累计；start_tick 仅为日志编号。",
            "模型成本(ms)=(0.008×命令派发+0.00018×实体扫描+0.00012×匹配目标+0.00008×方块读取+0.00035×状态写入)×(3.6/GHz)×L3缓存系数×手动系数。",
            "L3缓存系数=1+0.15×max(0,16-cache_mb)/16，cache_mb 表示 CPU L3（三级）缓存容量（MB）；以 16 MB 为参考，低于参考值时最多增加 15% 耗时，达到后不再额外加速。基础 MSPT 使用工程手动输入；上述数值均为待实测校准的参考假设。",
            "CPU 核心数、内存容量、模拟距离、loaded_chunks 仅保存为环境描述，不假设可以线性提高主线程指令吞吐，也不据此生成实体。seed 仅用于显式随机选择器。",
            "TPS 每 Tick 按 1000/max(50,MSPT) 推导，汇总 TPS 按全部 Tick 的预计经过时间计算。Python 运行耗时单独记录为 wall_time_ms。",
            "条件命令方块检查自身朝向后方方块最近一次结果；不含完整红石信号传播、激活边沿和引擎队列时序。",
            "同 Tick 独立入口按工程方块数组顺序触发；无延迟的连续命令链先传播完成，延迟链回到待执行队列。真实引擎跨区块入口顺序未还原。",
        ],
    }
