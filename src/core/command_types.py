"""A deliberately bounded, deterministic subset of Bedrock command semantics.

This is an in-memory world, not an emulator of the supplied ELF. Unsupported
syntax raises Unsupported instead of inventing a successful execution.
"""
from __future__ import annotations

import json
import math
import random
import re
from copy import deepcopy
from dataclasses import dataclass, field

from src.models.project import Project


class Unsupported(Exception):
    pass


class CommandError(Exception):
    pass


def split_tokens(text: str, separator: str | None = None) -> list[str]:
    """Split whitespace (or commas), preserving quoted and bracketed groups."""
    result, buf, depth, quote, escaped = [], [], 0, None, False
    for char in text:
        if quote:
            buf.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
            buf.append(char)
        elif char in "[{(":
            depth += 1
            buf.append(char)
        elif char in "]})":
            depth -= 1
            if depth < 0:
                raise CommandError("括号不匹配")
            buf.append(char)
        elif depth == 0 and ((separator is None and char.isspace()) or char == separator):
            if buf:
                result.append("".join(buf))
                buf = []
        else:
            buf.append(char)
    if quote or depth:
        raise CommandError("引号或括号未闭合")
    if buf:
        result.append("".join(buf))
    return result


def plain(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def number(text: str) -> float:
    try:
        value = float(text)
        if not math.isfinite(value) or abs(value) > 1e9:
            raise ValueError
        return value
    except ValueError:
        raise CommandError(f"无效数值：{text}") from None


def integer(text: str) -> int:
    if not re.fullmatch(r"[+-]?\d+", text):
        raise CommandError(f"需要整数：{text}")
    value = int(text)
    if not -2147483648 <= value <= 2147483647:
        raise CommandError("整数超出 32 位范围")
    return value


def namespaced(text: str) -> str:
    value = plain(text)
    return value if ":" in value else f"minecraft:{value}"


def match_range(value: int, spec: str) -> bool:
    if ".." not in spec:
        return value == integer(spec)
    left, right = spec.split("..", 1)
    if not left and not right:
        raise CommandError("分数范围至少需要一个整数边界")
    lower = integer(left) if left else -2147483648
    upper = integer(right) if right else 2147483647
    if lower > upper:
        raise CommandError("分数范围下界不能大于上界")
    return lower <= value <= upper


@dataclass
class Entity:
    id: str
    type: str
    name: str
    pos: tuple[float, float, float]
    player: bool = False
    tags: set[str] = field(default_factory=set)
    group_id: str | None = None
    instance: int = 0
    yaw: float = 0
    pitch: float = 0
    head_yaw: float = 0
    head_pitch: float = 0
    equipment: dict = field(default_factory=dict)
    nbt: dict = field(default_factory=dict)
    dimension: str = "overworld"


@dataclass
class Context:
    pos: tuple[float, float, float]
    executor: str | None = None
    permission_level: int = 4
    dimension: str = "overworld"
    yaw: float = 0
    pitch: float = 0
    anchor: str = "feet"
    initiator: str | None = None


@dataclass
class Work:
    scans: int = 0
    targets: int = 0
    reads: int = 0
    writes: int = 0
    dispatches: int = 0


