"""运行 python build.py，构建并验证 Windows x64 便携发布包。"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import urllib.request
import venv
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
VERSION = "0.2.2"
RELEASE_NAME = f"TickLab-{VERSION}-windows-x64"
WEBVIEW_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def run(*args, cwd=ROOT, **kwargs):
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True, **kwargs)


def sha256(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def runtime_installer(destination):
    cached = BUILD / "MicrosoftEdgeWebview2Setup.exe"
    if not cached.is_file():
        print("下载 Microsoft 官方 WebView2 安装程序…", flush=True)
        temporary = cached.with_suffix(".download")
        with urllib.request.urlopen(WEBVIEW_URL, timeout=90) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        temporary.replace(cached)
    # Only redistribute a successfully verified Microsoft installer.
    quoted_path = str(cached).replace("'", "''")
    script = ("$ErrorActionPreference='Stop'; "
              "Import-Module ($PSHOME + '\\Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1'); "
              f"$s=Get-AuthenticodeSignature -LiteralPath '{quoted_path}'; "
              "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') { exit 1 }")
    run("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
    shutil.copy2(cached, destination / cached.name)


def dependency_notices(python, destination):
    script = r'''
import importlib.metadata as metadata
import json
import pathlib
import sys

destination = pathlib.Path(sys.argv[1])
versions, notices = {}, []
for dist in sorted(metadata.distributions(), key=lambda d: d.metadata['Name'].lower()):
    name = dist.metadata['Name']
    versions[name] = dist.version
    notices.append(name + ' ' + dist.version + '\n' + str(dist.metadata.get('License-Expression') or dist.metadata.get('License') or ''))
    for item in dist.files or []:
        if item.name.lower().startswith(('license', 'copying', 'notice')):
            path = dist.locate_file(item)
            if path.is_file():
                notices.append(path.read_text(encoding='utf-8', errors='replace'))
destination.joinpath('python-dependencies.json').write_text(json.dumps(versions, indent=2), encoding='utf-8')
destination.joinpath('THIRD_PARTY_NOTICES.txt').write_text('\n\n'.join(notices), encoding='utf-8')
'''
    run(python, "-c", script, destination)
    with (destination / "THIRD_PARTY_NOTICES.txt").open("a", encoding="utf-8") as output:
        for name, license_file in (("Python", Path(sys.base_prefix) / "LICENSE.txt"),
                                   ("Vue", ROOT / "src/ui/node_modules/vue/LICENSE")):
            output.write("\n\n" + name + "\n" + license_file.read_text(encoding="utf-8"))


def verify(executable, report):
    print("运行发布包自检：桌面窗口、前端、保存和指令执行…", flush=True)
    with tempfile.TemporaryDirectory(prefix="TickLab-发布验证-") as directory:
        sandbox = Path(directory)
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
        windows = Path(os.environ["SystemRoot"])
        env["PATH"] = str(windows / "System32") + os.pathsep + str(windows)
        env["LOCALAPPDATA"] = str(sandbox / "AppData")
        env["TICKLAB_DATA_DIR"] = str(sandbox / "projects")
        try:
            run(executable, "--self-test", report, cwd=sandbox, env=env, timeout=180)
        finally:
            log = sandbox / "AppData" / "TickLab" / "logs" / "desktop.log"
            if log.is_file():
                shutil.copy2(log, BUILD / "release-desktop.log")
        result = json.loads(report.read_text(encoding="utf-8"))
        if not result.get("ok") or not result.get("frozen"):
            raise RuntimeError("发布包自检未通过：" + str(result))
        with socket.socket() as probe:
            probe.settimeout(2)
            if probe.connect_ex(("127.0.0.1", result["port"])) == 0:
                raise RuntimeError("自检结束后，本地服务未退出")
    return result


def main():
    if sys.platform != "win32" or sys.version_info < (3, 12) or struct.calcsize("P") != 8 or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("请在 Windows x64 上使用 64 位 Python 3.12 或更新版本运行 build.py。")
    npm = shutil.which("npm.cmd")
    if not npm:
        raise RuntimeError("构建需要 Node.js 和 npm，请安装 Node.js 24 后重试。")
    BUILD.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    python = BUILD / "venv" / "Scripts" / "python.exe"
    if not python.is_file():
        print("创建独立构建环境…", flush=True)
        venv.EnvBuilder(with_pip=True).create(python.parents[1])
    print("安装构建依赖…", flush=True)
    run(python, "-m", "pip", "install", "--disable-pip-version-check", "-r", ROOT / "requirements-build.txt")
    print("构建前端…", flush=True)
    run(npm, "ci", "--no-audit", "--no-fund", cwd=ROOT / "src" / "ui")
    run(npm, "run", "build", cwd=ROOT / "src" / "ui")

    version_file = BUILD / "windows-version.txt"
    version_numbers = tuple(map(int, VERSION.split("."))) + (0,)
    version_file.write_text(f'''VSVersionInfo(
  ffi=FixedFileInfo(filevers={version_numbers}, prodvers={version_numbers}, mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('080404b0', [
    StringStruct('FileDescription', 'TickLab 指令仿真工作台'),
    StringStruct('FileVersion', '{VERSION}'), StringStruct('ProductVersion', '{VERSION}'),
    StringStruct('ProductName', 'TickLab'), StringStruct('OriginalFilename', 'TickLab.exe')
  ])]), VarFileInfo([VarStruct('Translation', [2052, 1200])])]
)''', encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="release-", dir=BUILD) as temporary:
        staging = Path(temporary)
        print("打包 Windows 桌面程序…", flush=True)
        run(python, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed", "--noupx",
            "--name", "TickLab", "--distpath", staging, "--workpath", BUILD / "pyinstaller", "--specpath", BUILD,
            "--version-file", version_file,
            "--add-data", f"{ROOT / 'src/core/data'};src/core/data",
            "--add-data", f"{ROOT / 'src/ui/dist'};src/ui/dist",
            "--hidden-import", "webview.platforms.edgechromium",
            "--hidden-import", "webview.platforms.winforms", ROOT / "main.py")
        release = staging / "TickLab"
        runtime_installer(release)
        dependency_notices(python, release)
        shutil.copytree(ROOT / "examples", release / "examples")
        shutil.copy2(ROOT / "README.md", release / "README.md")
        (release / "使用说明.txt").write_text(
            f"TickLab {VERSION} · Windows x64\n\n"
            "请先完整解压，再双击 TickLab.exe。请保留 _internal 文件夹与主程序在同一目录。\n"
            "无需安装 Python、Node.js、WSL 或 Minecraft 服务端。\n"
            "系统要求：Windows 10/11 x64、.NET Framework 4.6.2+、Microsoft Edge WebView2 Runtime。\n"
            "如提示缺少 WebView2，运行随附 MicrosoftEdgeWebview2Setup.exe；安装组件时需要联网。\n"
            "程序日常使用和指令仿真在本地运行。工程与日志保存在 %LOCALAPPDATA%\\TickLab。\n"
            "examples 目录提供示例工程，可通过“导入工程”打开。\n"
            "性能数据为模型估算；尚未实现的原版行为会在结果中说明。\n",
            encoding="utf-8-sig")
        report = BUILD / "release-check.json"
        report.unlink(missing_ok=True)
        verify(release / "TickLab.exe", report)
        shutil.copy2(report, release / "release-check.json")
        manifest = {"version": VERSION, "platform": "windows-x64", "built_at": datetime.now(timezone.utc).isoformat(),
                    "files": {path.relative_to(release).as_posix(): sha256(path)
                              for path in sorted(release.rglob("*")) if path.is_file()}}
        (release / "release-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        target = (DIST / RELEASE_NAME).resolve()
        # A rebuild may replace only this script's previously generated release.
        if target.parent != DIST.resolve():
            raise RuntimeError("发布路径超出 dist 目录")
        if target.exists():
            if not (target / "release-manifest.json").is_file():
                raise RuntimeError(f"目标目录不是已生成的发布包，请移走后重试：{target}")
            shutil.rmtree(target)
        shutil.copytree(release, target)
        archive = Path(shutil.make_archive(str(DIST / RELEASE_NAME), "zip", DIST, RELEASE_NAME))
        digest = sha256(archive)
        archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        print(f"\n构建和自检通过。发布包：{archive}\n程序：{target / 'TickLab.exe'}", flush=True)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"\n构建失败：{error}\n检查 build/release-check.json 和 build/release-desktop.log。", file=sys.stderr)
        raise SystemExit(1)
