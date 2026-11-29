"""Local hardware discovery for editable project suggestions."""

from __future__ import annotations

import os
import platform
from functools import lru_cache

import psutil


@lru_cache(maxsize=1)
def detect_environment() -> dict:
    cpu_name = platform.processor() or "未识别的处理器"
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu_name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except (OSError, ImportError):
            pass
    cpu_cores = psutil.cpu_count(logical=False) or os.cpu_count() or 1
    logical_cores = psutil.cpu_count(logical=True) or cpu_cores
    notes = ["本机信息仅用于填写工程参数，不代表核心已实测或已校准。", "CPU L3（三级）缓存容量无法可靠自动读取，请按处理器规格填写；默认值为 16 MB。"]
    try:
        frequency = psutil.cpu_freq()
        mhz = (frequency.max or frequency.current) if frequency else 0
    except (NotImplementedError, OSError):
        mhz = 0
    if not mhz:
        notes.append("无法读取 CPU 频率，使用 3.6 GHz 默认值，请手动确认。")
    ghz = round(mhz / 1000, 2) if mhz else 3.6
    memory_gb = round(psutil.virtual_memory().total / (1024**3), 1)
    suggested = {
        "edition": "bedrock",
        "version": "1.21.130",
        "cpu_name": cpu_name,
        "cpu_ghz": min(10, max(0.1, ghz)),
        "cpu_cores": min(256, cpu_cores),
        "memory_gb": min(64, max(1, round(memory_gb / 2))),
        "cache_mb": 16,
        "simulation_distance": 4,
        "loaded_chunks": 64,
        "baseline_mspt": 0,
        "world_y": 64,
        "seed": 42,
        "calibration_factor": 1,
    }
    return {
        "cpu_name": cpu_name,
        "cpu_ghz": ghz,
        "cpu_cores": cpu_cores,
        "cpu_logical_cores": logical_cores,
        "memory_gb": memory_gb,
        "cache_mb": None,
        "platform": platform.platform(),
        "notes": notes,
        "suggested": suggested,
    }
