from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_serializer, model_validator
from src.core.world_bounds import WORLD_COORDINATE_LIMIT


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Environment(Model):
    edition: Literal["bedrock"] = "bedrock"
    version: str = Field(default="1.21.130", max_length=64)
    cpu_name: str = Field(default="参考处理器", max_length=200)
    cpu_ghz: float = Field(default=3.6, ge=0.1, le=20)
    cpu_cores: int = Field(default=6, ge=1, le=256)
    memory_gb: float = Field(default=8, ge=0.25, le=4096)
    cache_mb: float = Field(default=16, ge=0, le=2048, description="CPU L3（三级）缓存容量，单位 MB，用于指令耗时估算")
    simulation_distance: int = Field(default=4, ge=1, le=32)
    loaded_chunks: int = Field(default=64, ge=1, le=65536)
    baseline_mspt: float = Field(default=0, ge=0, le=5000)
    world_y: int = Field(default=64, ge=-WORLD_COORDINATE_LIMIT, le=WORLD_COORDINATE_LIMIT)
    seed: int = Field(default=42, ge=0, le=2147483647)
    calibration_factor: float = Field(default=1, ge=0.001, le=10000)

class EquipmentItem(Model):
    id: str = Field(min_length=1, max_length=100)
    count: int = Field(default=1, ge=1, le=255, strict=True)
    damage: int = Field(default=0, ge=0, le=32767, strict=True)
    data: dict[str, JsonValue] = Field(default_factory=dict)


class Equipment(Model):
    head: EquipmentItem | None = None
    chest: EquipmentItem | None = None
    legs: EquipmentItem | None = None
    feet: EquipmentItem | None = None
    mainhand: EquipmentItem | None = None
    offhand: EquipmentItem | None = None

    @model_serializer
    def omit_empty_slots(self):
        return {slot: item.model_dump() for slot in type(self).model_fields if (item := getattr(self, slot)) is not None}


class EntityGroup(Model):
    id: str = Field(default_factory=lambda: str(uuid4()), pattern=r"^[A-Za-z0-9_-]{1,100}$")
    kind: Literal["entity", "player"] = "entity"
    entity_type: str = Field(default="minecraft:armor_stand", min_length=1, max_length=100)
    name: str = Field(default="", max_length=100)
    count: int = Field(default=1, ge=1, le=12000, strict=True)
    x: float = Field(default=0, ge=-30000000, le=30000000)
    y: float = Field(default=64, ge=-WORLD_COORDINATE_LIMIT, le=WORLD_COORDINATE_LIMIT)
    z: float = Field(default=0, ge=-30000000, le=30000000)
    yaw: float = Field(default=0, ge=-360, le=360)
    pitch: float = Field(default=0, ge=-90, le=90)
    head_yaw: float = Field(default=0, ge=-360, le=360)
    head_pitch: float = Field(default=0, ge=-90, le=90)
    tags: list[str] = Field(default_factory=list, max_length=128)
    equipment: Equipment = Field(default_factory=Equipment)
    nbt: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("entity_type")
    @classmethod
    def canonical_type(cls, value):
        import re
        value = value if ":" in value else "minecraft:" + value
        if not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", value):
            raise ValueError("实体类型需要 namespace:id 格式")
        return value

    @model_validator(mode="after")
    def validate_actor(self):
        if (self.kind == "player") != (self.entity_type == "minecraft:player"):
            raise ValueError("玩家组需要 kind=player 且 entity_type=minecraft:player；普通实体组不能使用玩家类型")
        if any(not tag or len(tag) > 100 for tag in self.tags) or len(self.tags) != len(set(self.tags)):
            raise ValueError("标签需要 1…100 字符且不能重复")
        if self.metadata_bytes() > 256 * 1024:
            raise ValueError("单组装备和 NBT JSON 超过 256 KiB")
        return self

    def metadata_bytes(self):
        try:
            return len(json.dumps({"equipment": self.equipment.model_dump(exclude_none=True), "nbt": self.nbt}, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"))
        except (ValueError, TypeError, RecursionError, UnicodeError) as error:
            raise ValueError("装备 data / NBT 必须是可序列化的有限 JSON 对象") from error


class ScoreEntry(Model):
    holder_type: Literal["entity", "fake_player"] = "fake_player"
    actor_id: str = Field(default="", max_length=100)
    instance: int = Field(default=0, ge=0, le=11999, strict=True)
    holder: str = Field(default="", max_length=100)
    value: int = Field(default=0, ge=-2147483648, le=2147483647, strict=True)

    @model_validator(mode="after")
    def valid_holder(self):
        if self.holder_type == "entity":
            if not self.actor_id or self.holder:
                raise ValueError("实体分数必须指定 actor_id，holder 应为空")
        elif self.actor_id or self.instance != 0 or not self.holder.strip() or self.holder.startswith("@") or self.holder == "*":
            raise ValueError("虚拟计分对象需要非空 holder（不能为选择器或 *），actor_id 为空且 instance=0")
        return self


class Scoreboard(Model):
    name: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=100)
    entries: list[ScoreEntry] = Field(default_factory=list, max_length=50000)

    @field_validator("name")
    @classmethod
    def no_whitespace(cls, value):
        if any(char.isspace() for char in value):
            raise ValueError("计分目标名称不能包含空白字符")
        return value


class StructureSource(Model):
    position: tuple[int, int, int]
    facing: Literal["east", "south", "west", "north", "up", "down"]
    next_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,100}$")
    condition_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,100}$")

    @field_validator("position")
    @classmethod
    def valid_position(cls, value):
        if any(abs(v) > WORLD_COORDINATE_LIMIT for v in value):
            raise ValueError("结构原始坐标超出范围")
        return value


class CommandBlock(Model):
    id: str = Field(default_factory=lambda: str(uuid4()), pattern=r"^[A-Za-z0-9_-]{1,100}$")
    type: Literal["impulse", "chain", "repeat"] = "impulse"
    x: int = Field(default=0, ge=-30000000, le=30000000)
    z: int = Field(default=0, ge=-30000000, le=30000000)
    facing: Literal["east", "south", "west", "north"] = "east"
    command: str = Field(default="", max_length=10000)
    conditional: bool = False
    always_active: bool = True
    powered: bool = False
    delay_ticks: int = Field(default=0, ge=0, le=72000)
    execute_first_tick: bool = True
    label: str = Field(default="", max_length=200)
    structure_source: StructureSource | None = None


class Viewport(Model):
    x: float = 0
    y: float = 0
    zoom: float = Field(default=1, ge=0.1, le=5)


class ProjectContents(Model):
    environment: Environment = Field(default_factory=Environment)
    blocks: list[CommandBlock] = Field(default_factory=list)
    entities: list[EntityGroup] = Field(default_factory=list, max_length=2000)
    scoreboards: list[Scoreboard] = Field(default_factory=list, max_length=512)
    viewport: Viewport = Field(default_factory=Viewport)
    resources: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def unique_blocks(self):
        if len(json.dumps(self.resources, ensure_ascii=False).encode("utf-8")) > 4 * 1024 * 1024:
            raise ValueError("工程指令资源超过 4 MiB")
        for category, entries in self.resources.items():
            if not isinstance(entries, dict):
                raise ValueError(f"resources.{category} 需要名称到资源的对象映射")
        for name, body in self.resources.get("functions", {}).items():
            lines = body.splitlines() if isinstance(body, str) else body
            if not name or not isinstance(lines, list) or any(not isinstance(line, str) or len(line) > 10000 for line in lines):
                raise ValueError("函数资源需要字符串或指令字符串列表；每条不超过 10000 字符")
        for structure in self.resources.get("structures", {}).values():
            if not isinstance(structure, dict) or not isinstance(structure.get("blocks"), list):
                raise ValueError("结构资源需要 blocks 列表")
            if len(structure["blocks"]) > 32768:
                raise ValueError("单个结构最多 32768 个方块")
            for block in structure["blocks"]:
                if not isinstance(block, dict) or not isinstance(block.get("block"), str) or not isinstance(block.get("pos"), list) or len(block["pos"]) != 3 or any(not isinstance(v, (int, float)) for v in block["pos"]):
                    raise ValueError("结构方块需要 block 标识符及三个数值组成的 pos")
        if len({b.id for b in self.blocks}) != len(self.blocks):
            raise ValueError("命令方块 ID 重复")
        if len({(b.x, b.z) for b in self.blocks}) != len(self.blocks):
            raise ValueError("同一网格只能放置一个命令方块")
        block_ids = {b.id for b in self.blocks}
        for block in self.blocks:
            if block.structure_source and any(reference and reference not in block_ids for reference in
                                              (block.structure_source.next_id, block.structure_source.condition_id)):
                raise ValueError("结构连接引用了不存在的命令方块")
        groups = {group.id: group for group in self.entities}
        if len(groups) != len(self.entities):
            raise ValueError("实体组 ID 重复")
        if groups.keys() & {block.id for block in self.blocks}:
            raise ValueError("场景对象 ID 不能跨命令方块和实体重复")
        if sum(group.count for group in self.entities) > 12000:
            raise ValueError("展开后的实体总数不能超过 12000（包含玩家）")
        if sum(group.metadata_bytes() * group.count for group in self.entities) > 32 * 1024 * 1024:
            raise ValueError("按数量展开后的装备和 NBT 数据不能超过 32 MiB")
        if len({board.name for board in self.scoreboards}) != len(self.scoreboards):
            raise ValueError("计分目标名称重复")
        if sum(len(board.entries) for board in self.scoreboards) > 50000:
            raise ValueError("工程计分记录总数不能超过 50000")
        for board in self.scoreboards:
            seen = set()
            for entry in board.entries:
                identity = (entry.holder_type, entry.actor_id, entry.instance) if entry.holder_type == "entity" else (entry.holder_type, entry.holder)
                if identity in seen:
                    raise ValueError(f"计分目标 {board.name} 存在重复计分身份")
                seen.add(identity)
                if entry.holder_type == "entity" and (entry.actor_id not in groups or entry.instance >= groups[entry.actor_id].count):
                    raise ValueError(f"计分目标 {board.name} 引用了不存在的实体实例 {entry.actor_id}:{entry.instance}")
        return self


class ProjectCreate(ProjectContents):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def not_empty_name(cls, value):
        if not value.strip():
            raise ValueError("工程名称不能为空")
        return value


class Project(ProjectCreate):
    id: str = Field(default_factory=lambda: str(uuid4()), pattern=r"^[A-Za-z0-9_-]{1,100}$")
    name: str = Field(default="未命名工程", min_length=1, max_length=100)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)


class SimulationRequest(Model):
    project: Project
    backend: Literal["estimated", "native"] = "estimated"
    ticks: int = Field(default=100, ge=1)
    trigger_ids: list[str] = Field(default_factory=list)
    start_tick: int = Field(default=0, ge=0, le=1000000000)

    @model_validator(mode="after")
    def triggers_exist(self):
        ids = {b.id for b in self.project.blocks if b.type != "chain"}
        if any(i not in ids for i in self.trigger_ids):
            raise ValueError("执行入口必须是工程内的脉冲或循环命令方块")
        return self


class NativeCommandRequest(Model):
    commands: list[str] = Field(min_length=1, max_length=2000)
    command_timeout: float = Field(default=3, ge=0.1, le=30)

    @field_validator("commands")
    @classmethod
    def command_lines(cls, values):
        if any(not value.strip() or len(value) > 10000 or any(char in value for char in "\r\n\x00") for value in values):
            raise ValueError("每条核心指令需要 1…10000 字符，且必须为单行")
        return values
