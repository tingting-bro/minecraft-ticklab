"""Vanilla Bedrock little-endian NBT structures and command-chain projection."""
from __future__ import annotations

import struct
import sys
import math
from array import array
from uuid import uuid4

from src.models.project import CommandBlock

MAX_STRUCTURE_BYTES = 64 * 1024 * 1024


class StructureError(ValueError):
    pass


class NBTReader:
    def __init__(self, data: bytes):
        self.data = memoryview(data)
        self.offset = 0
        self.tags = 0

    def take(self, length):
        if length < 0 or self.offset + length > len(self.data):
            raise StructureError("结构 NBT 数据不完整或长度无效")
        result = self.data[self.offset:self.offset + length]
        self.offset += length
        return result

    def number(self, fmt):
        return struct.unpack("<" + fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self):
        try:
            return bytes(self.take(self.number("H"))).decode("utf-8")
        except UnicodeError:
            raise StructureError("结构 NBT 字符串编码无效") from None

    def payload(self, tag, depth=0):
        self.tags += 1
        if depth > 64 or self.tags > 1000000:
            raise StructureError("结构 NBT 嵌套或标签数量过多")
        if tag in (1, 2, 3, 4, 5, 6):
            return self.number({1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}[tag])
        if tag == 8:
            return self.string()
        if tag in (7, 11, 12):
            count = self.number("i")
            raw = self.take(count * {7: 1, 11: 4, 12: 8}[tag])
            if tag == 7:
                return bytes(raw)
            result = array("i" if tag == 11 else "q")
            result.frombytes(raw)
            if sys.byteorder != "little":
                result.byteswap()
            return result
        if tag == 9:
            item_tag, count = self.number("B"), self.number("i")
            if count < 0 or count > len(self.data) - self.offset or (item_tag == 0 and count):
                raise StructureError("结构 NBT 列表长度无效")
            if item_tag == 3:
                values = array("i")
                values.frombytes(self.take(count * 4))
                if sys.byteorder != "little":
                    values.byteswap()
                return values
            return [self.payload(item_tag, depth + 1) for _ in range(count)]
        if tag == 10:
            result = {}
            while (child := self.number("B")) != 0:
                name = self.string()
                if name in result:
                    raise StructureError("结构 NBT 存在重复标签")
                result[name] = self.payload(child, depth + 1)
            return result
        raise StructureError(f"结构 NBT 标签类型无效：{tag}")


def read_structure(data: bytes):
    if not data or len(data) > MAX_STRUCTURE_BYTES:
        raise StructureError("结构文件需为 1 字节至 64 MiB")
    reader = NBTReader(data)
    if reader.number("B") != 10:
        raise StructureError("请选择原版 .mcstructure 文件（小端 NBT）")
    reader.string()
    result = reader.payload(10)
    if reader.offset != len(data):
        raise StructureError("结构文件尾部存在无法识别的数据")
    return result


FACINGS = {0: ("down", (0, -1, 0)), 1: ("up", (0, 1, 0)), 2: ("north", (0, 0, -1)),
           3: ("south", (0, 0, 1)), 4: ("west", (-1, 0, 0)), 5: ("east", (1, 0, 0))}
BLOCK_TYPES = {"minecraft:command_block": "impulse", "minecraft:chain_command_block": "chain",
               "minecraft:repeating_command_block": "repeat"}


def _int(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise StructureError(f"结构中的 {name} 无效")
    return value


def _vector(value, name, minimum, maximum):
    if not isinstance(value, (list, array)) or len(value) != 3:
        raise StructureError(f"结构缺少有效的 {name}")
    return tuple(_int(v, name, minimum, maximum) for v in value)


def import_structure(data: bytes, filename="structure.mcstructure"):
    root = read_structure(data)
    if root.get("format_version") != 1:
        raise StructureError("仅支持原版 mcstructure 的 format_version=1 结构")
    size = _vector(root.get("size"), "size", 1, 30000000)
    origin = _vector(root.get("structure_world_origin"), "structure_world_origin", -30000000, 30000000)
    volume = math.prod(size)
    try:
        structure = root["structure"]
        layers = structure["block_indices"]
        palette = structure["palette"]["default"]
        entries, positions = palette["block_palette"], palette.get("block_position_data", {})
    except (KeyError, TypeError):
        raise StructureError("结构缺少原版方块索引或调色板") from None
    if not isinstance(layers, list) or not layers or not isinstance(entries, list) or not isinstance(positions, dict):
        raise StructureError("结构的方块索引或调色板格式无效")
    if any(not isinstance(layer, (list, array)) or len(layer) != volume for layer in layers):
        raise StructureError("结构尺寸与方块索引数量不一致")
    if any(not isinstance(entry, dict) or not isinstance(entry.get("name"), str) for entry in entries):
        raise StructureError("结构调色板条目无效")
    blocks, cells, vertical = [], {}, 0
    # The first layer contains blocks; secondary layers contain fluids.
    for index, palette_id in enumerate(layers[0]):
        _int(palette_id, "block_indices", -1, len(entries) - 1)
        if palette_id < 0 or entries[palette_id]["name"] not in BLOCK_TYPES:
            continue
        entry = entries[palette_id]
        states = entry.get("states", {})
        if not isinstance(states, dict):
            raise StructureError("命令方块 states 格式无效")
        facing = _int(states.get("facing_direction"), "facing_direction", 0, 5)
        direction, vector = FACINGS[facing]
        local = (index // (size[1] * size[2]), index // size[2] % size[1], index % size[2])
        pos = tuple(origin[i] + local[i] for i in range(3))
        try:
            entity = positions.get(str(index), {}).get("block_entity_data", {})
        except AttributeError:
            raise StructureError("命令方块实体数据格式无效") from None
        if not isinstance(entity, dict):
            raise StructureError("命令方块实体数据格式无效")
        command, label = entity.get("Command", ""), entity.get("CustomName", "")
        if not isinstance(command, str) or len(command) > 10000 or not isinstance(label, str) or len(label) > 200:
            raise StructureError("命令方块指令或名称超出长度限制")
        delay = _int(entity.get("TickDelay", 0), "TickDelay", 0, 72000)
        item = {"id": str(uuid4()), "type": BLOCK_TYPES[entry["name"]], "x": 0, "z": 0,
                "facing": direction if direction not in ("up", "down") else "east",
                "command": command, "label": label, "conditional": bool(states.get("conditional_bit", entity.get("conditionalMode", 0))),
                "always_active": bool(entity.get("auto", 0)), "powered": bool(entity.get("powered", 0)),
                "delay_ticks": delay, "execute_first_tick": bool(entity.get("ExecuteOnFirstTick", 1)),
                "structure_source": {"position": list(pos), "facing": direction, "next_id": None, "condition_id": None}}
        blocks.append(item)
        cells[local] = (item, vector)
        vertical += int(direction in ("up", "down"))
    if not blocks:
        raise StructureError("结构中没有命令方块")
    links, vertical_links = 0, 0
    for pos, (item, vector) in cells.items():
        ahead = cells.get(tuple(pos[i] + vector[i] for i in range(3)))
        behind = cells.get(tuple(pos[i] - vector[i] for i in range(3)))
        if ahead and ahead[0]["type"] == "chain":
            item["structure_source"]["next_id"] = ahead[0]["id"]
            links += 1
            vertical_links += int(vector[1] != 0)
        if behind:
            item["structure_source"]["condition_id"] = behind[0]["id"]
    components = _layout(blocks)
    try:
        validated = [CommandBlock.model_validate(item).model_dump() for item in blocks]
    except ValueError:
        raise StructureError("结构中的命令方块参数超出工程支持范围") from None
    return {"blocks": validated, "summary": {"filename": filename, "size": list(size), "origin": list(origin),
            "blocks": len(blocks), "connections": links, "vertical_connections": vertical_links,
            "vertical_blocks": vertical, "components": components,
            "roots": sum(item["type"] != "chain" for item in blocks)}}


def _layout(blocks):
    """Walk each directed chain once, folding long paths into compact rows.

    Edges stay attached to IDs, so merges, cycles and conditional dependencies
    survive every fold; nearby canvas cells never create extra imported edges.
    """
    by_id = {item["id"]: item for item in blocks}
    incoming = {item["structure_source"]["next_id"] for item in blocks}
    ordered = sorted(blocks, key=lambda item: (item["type"] == "chain", item["id"] in incoming,
                                               tuple(item["structure_source"]["position"])))
    visited, paths = set(), []
    for start in ordered:
        path, current = [], start
        while current and current["id"] not in visited:
            visited.add(current["id"])
            path.append(current)
            current = by_id.get(current["structure_source"]["next_id"])
        if path:
            paths.append(path)
    # Pack short chains side by side; a long chain spans a whole shelf.
    shelf_x, shelf_z, shelf_height = 0, 0, 0
    for path in paths:
        columns = min(32, max(8, math.ceil(math.sqrt(len(path) * 1.6))))
        width = min(columns, len(path))
        height = math.ceil(len(path) / columns)
        if shelf_x and shelf_x + width > 36:
            shelf_z += shelf_height + 3
            shelf_x, shelf_height = 0, 0
        for index, item in enumerate(path):
            row, col = divmod(index, columns)
            item["x"] = shelf_x + (columns - 1 - col if row % 2 else col)
            item["z"] = shelf_z + row
        shelf_x += width + 3
        shelf_height = max(shelf_height, height)
    for item in blocks:
        target = by_id.get(item["structure_source"]["next_id"])
        if target:
            dx, dz = target["x"] - item["x"], target["z"] - item["z"]
            item["facing"] = ("east" if dx > 0 else "west") if abs(dx) > abs(dz) else ("south" if dz > 0 else "north")
    return len(paths)
