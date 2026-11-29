"""Bedrock message arguments and rawtext rendering for the in-memory world.

Language strings are extracted from the supplied server's resource packs. This
module models text rendering; it does not send packets or claim engine parity.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path


MESSAGE_COMMANDS = frozenset({"say", "me", "tell", "msg", "w", "tellraw"})
MAX_MESSAGE_CHARS = 2_000_000
MAX_RAWTEXT_DEPTH = 32
MAX_RAWTEXT_COMPONENTS = 4096


@lru_cache(maxsize=1)
def language_strings():
    return json.loads((Path(__file__).parent / "data" / "message_translations.json").read_text(encoding="utf-8"))["locales"]


def _errors():
    # Deferred import keeps this mixin independent of World during import.
    from .commands import CommandError, Unsupported
    return CommandError, Unsupported


def _bounded(text):
    _, Unsupported = _errors()
    if len(text) > MAX_MESSAGE_CHARS:
        raise Unsupported("消息展开超过 2000000 字符预算")
    return text


def _argument_and_tail(text):
    """Read one target, keeping the rest as a raw message, not command tokens."""
    CommandError, _ = _errors()
    text = text.lstrip()
    depth, quote, escaped = 0, None, False
    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char == '"':
            quote = char
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise CommandError("目标选择器括号不匹配")
        elif not depth and char.isspace():
            return text[:index], text[index:].lstrip()
    if quote or depth:
        raise CommandError("目标选择器引号或括号未闭合")
    return text, ""


def _format_translation(template, arguments):
    """Expand language printf arguments and Bedrock rawtext %%s/%%1 slots."""
    cursor = 0

    def replace(match):
        nonlocal cursor
        positional = match.group("bedrock_index") or match.group("printf_index")
        if positional:
            index = int(positional) - 1
        elif match.group("sequential"):
            index = cursor
            cursor += 1
        else:
            return "%"
        return arguments[index] if 0 <= index < len(arguments) else match.group(0)

    return _bounded(re.sub(r"%%(?P<bedrock_index>[1-9]\d*)|%(?P<printf_index>[1-9]\d*)\$[sd]|%%?(?P<sequential>[sd])|%%", replace, template))


class MessageMixin:
    """Requires World's entities/select/holders/objectives/spend interfaces."""

    def message_locale(self):
        return getattr(self, "locale", "zh_CN")

    def translate_message(self, key, arguments=()):
        locales = language_strings()
        locale = self.message_locale()
        template = locales.get(locale, {}).get(key, locales["en_US"].get(key, key))
        return _format_translation(template, arguments)

    def entity_display_name(self, entity):
        if entity.name:
            return entity.name
        if entity.player:
            return "Player"
        namespace, _, kind = entity.type.partition(":")
        if not kind:
            kind, namespace = namespace, "minecraft"
        key = f"entity.{kind}.name" if namespace == "minecraft" else f"entity.{namespace}:{kind}.name"
        result = self.translate_message(key)
        return result if result != key else entity.type

    def message_sender(self, context):
        entity = self.entities.get(context.executor)
        return self.entity_display_name(entity) if entity else "服务器"

    def expand_message_selectors(self, text, context, work, *, allow_empty=False):
        """Message roots expand selectors; rawtext `text` deliberately does not."""
        CommandError, Unsupported = _errors()
        output, cursor, index, length = [], 0, 0, 0
        while index < len(text):
            if text[index] != "@" or index + 1 == len(text) or text[index + 1] not in "eaprs":
                index += 1
                continue
            end = index + 2
            # Words such as @example are text rather than a partial @e.
            if end < len(text) and (text[end].isalnum() or text[end] == "_"):
                index = end
                continue
            if end < len(text) and text[end] == "[":
                depth, quote, escaped = 1, None, False
                end += 1
                while end < len(text) and depth:
                    char = text[end]
                    if quote:
                        if escaped:
                            escaped = False
                        elif char == "\\":
                            escaped = True
                        elif char == quote:
                            quote = None
                    elif char == '"':
                        quote = char
                    elif char == "[":
                        depth += 1
                    elif char == "]":
                        depth -= 1
                    end += 1
                if depth or quote:
                    raise CommandError("消息中的选择器引号或括号未闭合")
            selected = self.select(text[index:end], context, work)
            if not selected and not allow_empty:
                raise CommandError(self.translate_message("commands.generic.noTargetMatch"))
            names = ", ".join(self.entity_display_name(entity) for entity in selected)
            chunk = text[cursor:index] + names
            length += len(chunk)
            if length > MAX_MESSAGE_CHARS:
                raise Unsupported("消息展开超过 2000000 字符预算")
            output.append(chunk)
            cursor = index = end
        output.append(text[cursor:])
        rendered = _bounded("".join(output))
        self.spend(1 + len(rendered) // 16)
        return rendered

    def render_rawtext(self, payload, context, work, recipient=None):
        CommandError, Unsupported = _errors()
        components = 0

        def visit(value, depth=0):
            nonlocal components
            components += 1
            if depth > MAX_RAWTEXT_DEPTH or components > MAX_RAWTEXT_COMPONENTS:
                raise Unsupported("rawtext 超出 32 层 / 4096 个组件预算")
            self.spend(1)
            work.reads += 1
            if not isinstance(value, dict):
                raise CommandError("rawtext 每个组件必须是对象")
            if "rawtext" in value:
                if set(value) != {"rawtext"} or not isinstance(value["rawtext"], list):
                    raise CommandError("rawtext 必须是组件数组")
                parts, total = [], 0
                for item in value["rawtext"]:
                    part = visit(item, depth + 1)
                    total += len(part)
                    if total > MAX_MESSAGE_CHARS:
                        raise Unsupported("消息展开超过 2000000 字符预算")
                    parts.append(part)
                return "".join(parts)
            kinds = set(value) & {"text", "selector", "score", "translate"}
            if len(kinds) != 1:
                raise CommandError("rawtext 组件需要 text、selector、score 或 translate")
            kind = next(iter(kinds))
            if set(value) - {kind, "with" if kind == "translate" else kind}:
                raise Unsupported("rawtext 组件含尚未实现的字段")
            content = value[kind]
            if kind in ("text", "selector", "translate") and not isinstance(content, str):
                raise CommandError(f"rawtext {kind} 必须是字符串")
            if kind == "text":
                return _bounded(content)
            if kind == "selector":
                return _bounded(", ".join(self.entity_display_name(entity) for entity in self.select(content, context, work)))
            if kind == "score":
                if not isinstance(content, dict):
                    raise CommandError("rawtext score 必须是对象")
                if not isinstance(content.get("name"), str) or not isinstance(content.get("objective"), str):
                    raise CommandError("rawtext score 的 name 和 objective 必须是字符串")
                holder = content["name"]
                if holder == "*":
                    names = [self.score_key(recipient)] if recipient is not None else []
                else:
                    names = self.holders(holder, context, work)
                if len(names) > 1:
                    raise CommandError("rawtext score 选择器需要单一计分对象")
                score = self.objectives.get(content["objective"], {}).get(names[0]) if names else None
                return "" if score is None else str(score)
            supplied = value.get("with", [])
            if isinstance(supplied, list):
                if not all(isinstance(argument, str) for argument in supplied):
                    raise CommandError("rawtext with 数组需要字符串参数")
                arguments = supplied
            elif isinstance(supplied, dict) and isinstance(supplied.get("rawtext"), list):
                # Each nested component supplies one placeholder independently.
                if set(supplied) != {"rawtext"}:
                    raise CommandError("rawtext with 对象需要 rawtext 数组")
                arguments = [visit(item, depth + 1) for item in supplied["rawtext"]]
            else:
                raise CommandError("rawtext with 必须是字符串数组或 rawtext 对象")
            return self.translate_message(content, arguments)

        if not isinstance(payload, dict) or "rawtext" not in payload:
            raise CommandError("基岩版 tellraw 需要 rawtext 对象")
        rendered = _bounded(visit(payload))
        self.spend(1 + len(rendered) // 16)
        return rendered

    def run_message(self, name, raw_tail, context, work):
        CommandError, _ = _errors()
        if name not in MESSAGE_COMMANDS:
            raise ValueError("run_message 只接收消息命令")
        if not raw_tail or not raw_tail.strip():
            raise CommandError(f"{name} 需要消息内容")
        if name in ("say", "me"):
            # Pinned-core tracing observes an empty resolved message and
            # successCount=1 for say selectors that match no entities.
            message = self.expand_message_selectors(raw_tail, context, work, allow_empty=name == "say")
            sender = self.message_sender(context)
            key = "chat.type.announcement" if name == "say" else "chat.type.emote"
            return True, self.translate_message(key, [sender, message])
        target, message = _argument_and_tail(raw_tail)
        if not target or not message:
            raise CommandError(f"语法：{name} <目标> <{'JSON' if name == 'tellraw' else '消息'}>")
        if name == "tellraw":
            try:
                payload = json.loads(message)
            except (json.JSONDecodeError, RecursionError) as error:
                raise CommandError("tellraw JSON 无效：" + str(error)) from None
            # Validate before selection, including when no players match.
            rendered = self.render_rawtext(payload, context, work)
            selected = [entity for entity in self.select(target, context, work) if entity.player]
            messages = [(entity.id, self.render_rawtext(payload, context, work, entity)) for entity in selected]
            self._record_messages(name, messages)
            if selected:
                rendered = " / ".join(dict.fromkeys(text for _, text in messages))
            return bool(selected), f"已向 {len(selected)} 个玩家输出文本：{_bounded(rendered)}"
        selected = [entity for entity in self.select(target, context, work) if entity.player]
        if selected and all(entity.id == context.executor for entity in selected):
            raise CommandError(self.translate_message("commands.message.sameTarget"))
        selected = [entity for entity in selected if entity.id != context.executor]
        if not selected:
            raise CommandError(self.translate_message("commands.generic.noTargetMatch"))
        rendered = self.expand_message_selectors(message, context, work)
        sender = self.message_sender(context)
        self._record_messages(name, [(entity.id, self.translate_message("commands.message.display.incoming", [sender, rendered])) for entity in selected])
        return True, self.translate_message("commands.message.display.outgoing", [", ".join(self.entity_display_name(entity) for entity in selected), rendered])

    def _record_messages(self, name, messages):
        # Keep an inspectable bounded delivery log without charging network cost.
        if not hasattr(self, "messages"):
            self.messages = []
        self.messages.extend({"command": name, "recipient": recipient, "text": text} for recipient, text in messages)
        del self.messages[:-3000]
