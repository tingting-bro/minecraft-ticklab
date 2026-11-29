"""Command definitions recovered from the supplied, hash-bound server build.

Registration in the native binary and implementation in the Python world are
separate facts. Keep both in the API so completion never hides registered
commands or presents an unimplemented native operation as a successful one.
"""
from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path


DATA_FILE = Path(__file__).with_name("data") / "core_commands.json"
IDENTIFIER_FILE = DATA_FILE.with_name("command_identifiers.json")
TRANSLATION_FILE = DATA_FILE.with_name("message_translations.json")
PERMISSIONS = {0: "Any", 1: "GameDirectors", 2: "Admin", 3: "Host", 4: "Owner", 5: "Internal"}


@lru_cache(maxsize=1)
def core_registry() -> dict:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if not data.get("source", {}).get("sha256") or not isinstance(data.get("commands"), list):
        raise ValueError("核心命令目录缺少来源或注册记录")
    return data


@lru_cache(maxsize=1)
def command_index() -> dict[str, dict]:
    result = {}
    for entry in core_registry()["commands"]:
        name = entry["name"]
        if not name:
            continue
        if name not in result:
            result[name] = deepcopy(entry)
            result[name]["registrations"] = [deepcopy(entry.get("evidence", {}))]
        else:
            existing = result[name]
            existing["registrations"].append(deepcopy(entry.get("evidence", {})))
            for overload in entry.get("overloads", []):
                if overload not in existing.setdefault("overloads", []):
                    existing["overloads"].append(deepcopy(overload))
            for alias in entry.get("aliases", []):
                if alias not in existing.setdefault("aliases", []):
                    existing["aliases"].append(alias)
    for name, entry in list(result.items()):
        for alias in entry.get("aliases", []):
            if alias not in result:
                result[alias] = {**entry, "name": alias, "canonical_name": name}
    return result


def command_definition(name: str) -> dict | None:
    return command_index().get(name)


@lru_cache(maxsize=1)
def identifier_catalog() -> dict:
    return json.loads(IDENTIFIER_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def command_descriptions() -> dict[str, str]:
    data = json.loads(TRANSLATION_FILE.read_text(encoding="utf-8"))
    return data.get("locales", {}).get("zh_CN", {})


@lru_cache(maxsize=1)
def python_resources() -> dict:
    path = DATA_FILE.with_name("python_resources.json")
    return json.loads(path.read_text(encoding="utf-8"))["resources"] if path.exists() else {}


def catalog_with_implementation(implementations: list[dict]) -> dict:
    implemented = {}
    for item in implementations:
        definition = command_definition(item["name"]) or {}
        implemented[definition.get("canonical_name", item["name"])] = item
    commands = []
    for name, definition in sorted(command_index().items()):
        implementation = implemented.get(definition.get("canonical_name", name))
        entry = deepcopy(definition)
        entry.update({
            "registered": True,
            "permission_name": PERMISSIONS.get(entry["permission"], str(entry["permission"])),
            "support": "registered",
            "syntax": name,
            "description": command_descriptions().get(entry.get("description_key"), entry.get("description_key", "")),
        })
        syntaxes = [overload["syntax"] for overload in entry.get("overloads", []) if overload.get("syntax")]
        if syntaxes:
            entry["syntax"] = "\n".join(syntaxes)
        if implementation:
            entry["support"] = implementation["support"]
            entry["implementation_description"] = implementation["description"]
            entry["implemented_syntax"] = implementation["syntax"]
            if not syntaxes:
                entry["syntax"] = implementation["syntax"]
        commands.append(entry)
    data = core_registry()
    return {
        "commands": commands,
        "enums": deepcopy(data.get("enums", {})),
        "identifiers": deepcopy(identifier_catalog().get("identifiers", {})),
        "identifier_source": deepcopy(identifier_catalog().get("source", {})),
        "source": deepcopy(data["source"]),
        "registration_call_count": data.get("registration_call_count"),
        "registered_commands": sum("canonical_name" not in item for item in commands),
        "alias_count": sum("canonical_name" in item for item in commands),
        "native_registered_commands": sum("canonical_name" not in item and bool(item.get("runtime_registered")) for item in commands),
        "static_only_commands": [item["name"] for item in commands if "canonical_name" not in item and not item.get("runtime_registered")],
        "permission_4_commands": [item["name"] for item in commands if item["permission"] == 4],
        "registration_errors": deepcopy(data.get("errors", [])),
        **{key: deepcopy(data[key]) for key in ("coverage", "completeness", "unresolved", "runtime") if key in data},
    }
