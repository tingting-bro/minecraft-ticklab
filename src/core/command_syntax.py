"""Match the recovered native overloads without loading the native executable."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from .command_types import CommandError, integer, number, plain, split_tokens
from .registry import command_definition

POSITIONS = {"CommandPosition", "CommandPositionFloat"}
IDENTIFIERS = {"Block", "Item", "EntityType"}


def block_states(token):
    if not token.startswith("[") or not token.endswith("]"):
        raise CommandError("方块状态需要 [key=value,...]")
    result = {}
    for pair in split_tokens(token[1:-1], ","):
        match = re.fullmatch(r'\s*("[^"\n]+"|[\w:.-]+)\s*(?:=|:)\s*(.*?)\s*', pair)
        if not match:
            raise CommandError("无效方块状态：" + pair)
        key, value = plain(match[1]), match[2]
        if key in result:
            raise CommandError("重复方块状态：" + key)
        if value in ("true", "false"):
            value = value == "true"
        elif value.startswith('"') and value.endswith('"'):
            value = json.loads(value)
        else:
            value = integer(value)
        result[key] = value
    return result


def coordinate(token):
    if token.startswith(("~", "^")):
        if token[1:]:
            number(token[1:])
    else:
        number(token)
    return token


def expand_coordinates(tokens, offset, count):
    """Split adjacent coordinate components only in coordinate argument slots."""
    for index in range(offset, offset + count):
        if index >= len(tokens):
            break
        parts = [part for part in re.split(r"(?=[~^])", tokens[index]) if part]
        if len(parts) > 1:
            for part in parts:
                coordinate(part)
            tokens = tokens[:index] + parts + tokens[index + 1:]
    return tokens


def parse_value(parameter, tokens, offset):
    kind = parameter.get("type", "String")
    if offset >= len(tokens):
        raise CommandError("缺少参数")
    token = tokens[offset]
    if kind in POSITIONS:
        if offset + 3 > len(tokens):
            raise CommandError("坐标需要三个分量")
        value = [coordinate(t) for t in tokens[offset:offset + 3]]
        if any(t.startswith("^") for t in value) and not all(t.startswith("^") for t in value):
            raise CommandError("局部坐标不能混用绝对或相对坐标")
        return value, offset + 3
    if kind in ("MessageRoot", "command", "Command") or kind.startswith("ExecuteChainedOption"):
        return " ".join(tokens[offset:]), len(tokens)
    if parameter.get("suffix"):
        suffix = parameter["suffix"]
        if not token.lower().endswith(suffix.lower()):
            raise CommandError("需要后缀 " + suffix)
        token = token[:-len(suffix)]
    if kind in ("Int", "int", "wildcard int"):
        value = token if kind == "wildcard int" and token == "*" else integer(token)
    elif kind in ("Float", "float"):
        value = number(token)
    elif kind == "RelativeFloat":
        value = coordinate(token)
    elif kind in ("Bool", "Boolean"):
        if token not in ("true", "false"):
            raise CommandError("布尔值需要 true 或 false")
        value = token == "true"
    elif kind == "JSON":
        value = json.loads(token)
    elif kind == "BlockStates":
        value = block_states(token)
    elif kind in ("operator", "compare operator"):
        choices = ("=", "+=", "-=", "*=", "/=", "%=", "<", ">", "><") if kind == "operator" else ("=", "<", ">", "<=", ">=")
        if token not in choices:
            raise CommandError("未知运算符")
        value = token
    else:
        value = plain(token)
        values = parameter.get("enum_values", [])
        if parameter.get("literal"):
            values = parameter["literal"].split("|")
        if values and kind not in IDENTIFIERS and value not in values:
            raise CommandError("枚举值不匹配")
        if kind in ("ActorSelector", "PlayerSelector") and not value:
            raise CommandError("目标不能为空")
        if kind in IDENTIFIERS and not re.fullmatch(r"[a-z0-9_.-]+(?::[a-z0-9_./-]+)?", value):
            raise CommandError("无效资源标识符")
    return value, offset + 1


@lru_cache(maxsize=256)
def overloads(name):
    return tuple((command_definition(name) or {}).get("overloads", []))


def parse_command_args(name, args):
    """Match optional slots and return values plus tokens for the dispatcher."""
    matches = []
    for overload in overloads(name):
        params = overload["parameters"]

        def match(index, offset, values, tokens, specificity=0):
            if index == len(params):
                return (values, specificity, tokens) if offset == len(tokens) else None
            parameter = params[index]
            result = None
            try:
                kind = parameter.get("type", "String")
                expanded = tokens
                if kind in POSITIONS or kind == "RelativeFloat":
                    expanded = expand_coordinates(tokens, offset, 3 if kind in POSITIONS else 1)
                value, end = parse_value(parameter, expanded, offset)
                weight = 0 if kind in ("String", "string", "filepath", "MessageRoot") else 3 if parameter.get("enum_values") else 2
                if kind in POSITIONS:
                    # A position consumes three numeric components. Prefer it
                    # over shorter rotation or entity-name/string alternatives.
                    weight = 6 + sum(t.startswith(("~", "^")) for t in value)
                result = match(index + 1, end, values + [(parameter["name"], value)], expanded, specificity + weight)
            except (CommandError, ValueError, TypeError):
                pass
            if parameter.get("optional"):
                skipped = match(index + 1, offset, values, tokens, specificity)
                if skipped is not None and (result is None or (skipped[1], len(skipped[2])) > (result[1], len(result[2]))):
                    return skipped
            return result

        result = match(0, 0, [], args)
        if result is not None:
            matches.append(result)
    if matches:
        values, _, tokens = max(matches, key=lambda result: (result[1], len(result[2])))
        return dict(values), tokens
    raise CommandError(f"/{name} 参数不符合核心注册语法；请查看该指令的参数提示")


def parse_command(name, args):
    return parse_command_args(name, args)[0]


def validate_execute(args, depth=0):
    """Validate nested grammar and expand coordinates across execute clauses."""
    if depth > 128:
        raise CommandError("execute 语法嵌套过深")
    parsed, args = parse_command_args("execute", args)
    chained = parsed.get("chainedCommand")
    if chained:
        tail = split_tokens(chained)
        args = args[:-len(tail)] + validate_execute(tail, depth + 1)
    elif "command" in parsed:
        tokens = split_tokens(parsed["command"])
        if not tokens:
            raise CommandError("execute 缺少子命令")
        name = tokens[0].lstrip("/").lower()
        definition = command_definition(name)
        if definition is None:
            raise CommandError("未知命令：/" + name)
        name = definition.get("canonical_name", name)
        if name == "execute": validate_execute(tokens[1:], depth + 1)
        else: parse_command(name, tokens[1:])
    return args
