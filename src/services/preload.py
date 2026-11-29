"""Read-only application warmup, independent of the UI/render thread."""
import json
import threading


def compact_catalog(catalog):
    command_fields = {"name", "canonical_name", "aliases", "registered", "runtime_registered", "permission", "permission_name", "support", "syntax", "description", "overloads", "runtime_overloads"}
    parameter_fields = {"name", "type", "type_name", "parser_type", "enum", "enum_name", "enum_values", "completion_values", "optional", "suffix", "literal"}
    result = {key: value for key, value in catalog.items() if key != "commands"}
    result["commands"] = []
    for command in catalog["commands"]:
        entry = {key: value for key, value in command.items() if key in command_fields}
        for key in ("overloads", "runtime_overloads"):
            if key not in entry: continue
            entry[key] = [{"syntax": overload.get("syntax", ""), "parameters": [
                {k: v for k, v in parameter.items() if k in parameter_fields}
                for parameter in overload.get("parameters", [])]} for overload in entry[key]]
        result["commands"].append(entry)
    return result


class Preloader:
    def __init__(self):
        self.lock = threading.Lock()
        self.finished = threading.Event()
        self.thread = None
        self.progress = 0
        self.phase = "准备本地引擎"
        self.error = None
        self.catalog_json = None

    def start(self, retry=False):
        with self.lock:
            if self.thread is not None and (self.thread.is_alive() or not (retry and self.error)):
                return
            self.error = None; self.progress = 0; self.finished.clear()
            self.thread = threading.Thread(target=self._run, name="ticklab-preload", daemon=True)
            self.thread.start()

    def _step(self, progress, phase):
        with self.lock: self.progress, self.phase = progress, phase

    def _run(self):
        try:
            from src.core.registry import command_index, python_resources
            from src.core.command_syntax import overloads
            from src.core.simulator import command_catalog
            self._step(15, "整理指令目录")
            for name in command_index(): overloads(name)
            self._step(45, "载入世界资源")
            python_resources()
            self._step(70, "准备编辑器")
            payload = json.dumps(compact_catalog(command_catalog()), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            with self.lock: self.catalog_json = payload
            self._step(100, "本地引擎已就绪")
        except Exception as error:
            with self.lock: self.error = str(error)
        finally: self.finished.set()

    def status(self):
        with self.lock:
            return {"ready": self.progress == 100 and not self.error, "progress": self.progress, "phase": self.phase, "error": self.error}

    def commands(self):
        self.start()
        if not self.finished.wait(30): raise RuntimeError("指令预加载超时")
        if self.error: raise RuntimeError(self.error)
        return self.catalog_json


preloader = Preloader()
