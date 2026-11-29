"""TickLab Windows desktop host (real Edge WebView2 embedded in pywebview).

Each window owns one ephemeral loopback HTTP server. No external browser is
launched. Closing is cancelled first, then the Vue prepareClose Promise is
resolved off the UI thread before the window is allowed to close.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from src.utils.paths import APP_DATA, UI_DIST
MAX_EXPORT_BYTES = 10 * 1024 * 1024
LOGGER = logging.getLogger("ticklab.desktop")


def configure_logging():
    directory = APP_DATA / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(directory / "desktop.log", encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers, force=True)


def webview2_version():
    """Check the registered Evergreen WebView2 runtime used by pywebview."""
    if sys.platform != "win32":
        raise RuntimeError("TickLab 仅支持 Windows。")
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full") as key:
            net_release = int(winreg.QueryValueEx(key, "Release")[0])
        if net_release < 394802:
            raise OSError(".NET Framework 版本过低")
    except (OSError, ValueError):
        raise RuntimeError("桌面宿主需要 .NET Framework 4.6.2 或更新版本，请安装后重新启动 TickLab。") from None

    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, prefix in ((winreg.HKEY_CURRENT_USER, "SOFTWARE\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\")):
        try:
            with winreg.OpenKey(hive, prefix + client) as key:
                version = str(winreg.QueryValueEx(key, "pv")[0])
                if version and version != "0.0.0.0":
                    return version
        except OSError:
            continue
    raise RuntimeError("未检测到 Microsoft Edge WebView2 Runtime。请安装 Microsoft 官方 WebView2 Evergreen Runtime 后重新启动 TickLab。\nhttps://developer.microsoft.com/microsoft-edge/webview2/")


class LocalServer:
    """A uvicorn instance bound to an already-owned ephemeral IPv4 socket."""

    def __init__(self, app):
        import uvicorn
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Bind once and keep ownership: no probe-port/close/rebind race.
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(128)
        self.socket.setblocking(False)
        self.port = self.socket.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_config=None, access_log=False, timeout_graceful_shutdown=8)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._run, name="ticklab-api", daemon=True)
        self.error = None
        self._stopped = False

    def _run(self):
        try:
            self.server.run(sockets=[self.socket])
        except BaseException as error:
            self.error = error
            LOGGER.exception("Local API server stopped unexpectedly")

    def start(self, timeout=15):
        self.thread.start()
        deadline = time.monotonic() + timeout
        # Ignore proxy environment variables for our owned loopback connection.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            if self.error or not self.thread.is_alive():
                self.stop()
                raise RuntimeError(f"本地服务启动失败：{self.error or '服务线程退出'}")
            try:
                with opener.open(self.url + "/api/health", timeout=0.4) as response:
                    if response.status == 200 and json.load(response).get("status") == "ok":
                        LOGGER.info("Owned local API ready: %s (pid=%s)", self.url, os.getpid())
                        return self
            except (OSError, ValueError, urllib.error.URLError):
                time.sleep(0.05)
        self.stop()
        raise RuntimeError("本地服务在 15 秒内未就绪，请检查应用日志。")

    def stop(self):
        if self._stopped:
            return
        self._stopped = True
        self.server.should_exit = True
        if self.thread.is_alive() and threading.current_thread() is not self.thread:
            self.thread.join(10)
            if self.thread.is_alive():
                self.server.force_exit = True
                self.thread.join(1)
        self.socket.close()
        if self.thread.is_alive():
            LOGGER.error("API shutdown exceeded timeout; daemon thread will exit with desktop process")
        else:
            LOGGER.info("Owned API stopped; loopback port released: %s", self.port)


def export_filename(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value))[:120].strip(" .")
    if not value:
        value = "ticklab-export.json"
    if not value.lower().endswith(".json"):
        value += ".json"
    return value


class DesktopBridge:
    def __init__(self):
        self._window = None
        self._export_lock = threading.Lock()

    def export_json(self, filename, payload_json):
        """Native Save As. The caller cannot supply a destination filesystem path."""
        if not isinstance(payload_json, str):
            return {"saved": False, "cancelled": False, "error": "导出内容必须是 JSON 字符串"}
        try:
            data = payload_json.encode("utf-8")
        except UnicodeError:
            return {"saved": False, "cancelled": False, "error": "JSON 内容含有无法编码的字符"}
        if len(data) > MAX_EXPORT_BYTES:
            return {"saved": False, "cancelled": False, "error": "导出文件超过 10 MiB，请缩减日志或工程内容"}
        try:
            decoded = json.loads(payload_json, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("非有限数值")))
            if not isinstance(decoded, (dict, list)):
                raise ValueError("导出内容需要 JSON 对象或数组")
        except (ValueError, RecursionError) as error:
            return {"saved": False, "cancelled": False, "error": f"JSON 内容无效：{error}"}
        if self._window is None:
            return {"saved": False, "cancelled": False, "error": "桌面窗口尚未就绪"}
        if not self._export_lock.acquire(blocking=False):
            return {"saved": False, "cancelled": False, "error": "已有另存为窗口等待处理"}
        temporary = None
        try:
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=export_filename(filename), file_types=("JSON 文件 (*.json)",))
            if not selected:
                return {"saved": False, "cancelled": True}
            path = Path(selected[0])
            # The destination comes solely from the OS dialog. Atomic replacement
            # avoids leaving a partially written project after an IO failure.
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ticklab-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            temporary = None
            LOGGER.info("Native JSON export saved: %s (%s bytes)", path, len(data))
            return {"saved": True, "cancelled": False, "path": str(path)}
        except (OSError, ValueError, RuntimeError) as error:
            LOGGER.exception("Native export failed")
            return {"saved": False, "cancelled": False, "error": f"导出失败：{error}"}
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    LOGGER.exception("Could not remove incomplete export temporary file")
            self._export_lock.release()


class CloseCoordinator:
    """Never wait for JavaScript or disk IO in the synchronous closing event."""

    SCRIPT = """(async () => {
      try {
        if (typeof window.ticklabDesktop?.prepareClose !== 'function')
          return {allow: true, uninitialized: true};
        const allowed = await window.ticklabDesktop.prepareClose();
        return {allow: allowed === true, error: allowed === true ? '' : '工程尚未保存，已保留窗口。请处理保存错误后重试。'};
      } catch (error) { return {allow: false, error: String(error?.message || error)}; }
    })()"""

    def __init__(self, window, timeout=30):
        self.window = window
        self.timeout = timeout
        self.allow_close = False
        self.pending = False
        self._generation = 0
        self._lock = threading.Lock()
        self._timer = None

    def on_closing(self):
        with self._lock:
            if self.allow_close:
                return True
            if self.pending:
                return False
            # No frontend has loaded, therefore no user edits exist to flush.
            if not self.window.events.loaded.is_set():
                self.allow_close = True
                return True
            self.pending = True
            self._generation += 1
            generation = self._generation
        # The .NET UI thread must immediately receive False; evaluation happens
        # on a worker so WebView2 remains able to resolve its Promise callback.
        threading.Thread(target=self._request, args=(generation,), name="ticklab-close-save", daemon=True).start()
        return False

    def _request(self, generation):
        self._timer = threading.Timer(self.timeout, self._finish, args=(generation, {"allow": False, "error": "保存确认超时，窗口仍保持打开，请检查服务状态后重试。"}))
        self._timer.daemon = True
        self._timer.start()
        try:
            self.window.evaluate_js(self.SCRIPT, callback=lambda result: self._finish(generation, result))
        except Exception as error:
            self._finish(generation, {"allow": False, "error": f"无法确认保存状态：{error}"})

    def _finish(self, generation, result):
        with self._lock:
            if generation != self._generation or not self.pending:
                return
            self.pending = False
            if self._timer:
                self._timer.cancel()
            allowed = isinstance(result, dict) and result.get("allow") is True
            self.allow_close = allowed
        if allowed:
            if result.get("uninitialized"):
                LOGGER.info("Frontend controller did not initialize; closing without an editable session")
            else:
                LOGGER.info("Frontend save handshake succeeded; closing window")
            self.window.destroy()
            return
        message = result.get("error", "工程未保存，已取消关闭。") if isinstance(result, dict) else "保存确认失败，已取消关闭。"
        LOGGER.warning("Window close cancelled: %s", message)
        try:
            self.window.run_js("window.dispatchEvent(new CustomEvent('ticklab-close-error', {detail:" + json.dumps(message, ensure_ascii=False) + "}));")
        except Exception:
            LOGGER.exception("Could not report close error to frontend")


def show_error(message):
    LOGGER.error(message)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, message, "TickLab 启动失败", 0x10)
    elif sys.stderr is not None:
        print(message, file=sys.stderr)


def run_desktop(app, debug=False, self_test=None):
    server = None
    checker = None
    if self_test:
        from .release_check import ReleaseCheck
        checker = ReleaseCheck(self_test)
    try:
        version = webview2_version()
        import webview
        if not (UI_DIST / "index.html").is_file():
            raise RuntimeError("Vue 前端尚未构建。请在 src/ui 运行 npm install 和 npm run build。")
        server = LocalServer(app).start()
        bridge = DesktopBridge()
        window = webview.create_window("TickLab · 指令仿真工作台", url=server.url, js_api=bridge, width=1480, height=960, min_size=(1024, 720), background_color="#f6f8fa", text_select=True)
        if window is None:
            raise RuntimeError("无法创建桌面窗口")
        bridge._window = window
        closer = CloseCoordinator(window)
        window.events.closing += closer.on_closing
        LOGGER.info("Starting embedded Edge WebView2 %s", version)
        profile = APP_DATA / "webview"
        profile.mkdir(parents=True, exist_ok=True)
        # Force Edge rather than silently falling back to obsolete MSHTML.
        webview.start(func=checker.run if checker else None, args=(window, server.url, closer) if checker else None,
                      gui="edgechromium", debug=debug, private_mode=False, storage_path=str(profile))
        return 0 if checker is None or checker.result["ok"] else 1
    except Exception as error:
        LOGGER.exception("Desktop startup failed")
        if checker:
            checker.fail(error)
        else:
            show_error(str(error) + "\n\n详细日志：" + str(APP_DATA / "logs" / "desktop.log"))
        return 1
    finally:
        if server is not None:
            server.stop()

