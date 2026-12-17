"""Apple Silicon 硬件与统一内存监控（零额外依赖，直接读取 macOS sysctl / vm_stat）。"""
from __future__ import annotations

import os
import platform
import re
import subprocess
from typing import Any


def _run_cmd(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=1.5)
        return out.decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def get_system_metrics() -> dict[str, Any]:
    chip = _run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor() or "Apple Silicon"
    total_bytes_str = _run_cmd(["sysctl", "-n", "hw.memsize"])
    total_gb = round(int(total_bytes_str) / (1024**3), 1) if total_bytes_str.isdigit() else 0.0

    # 解析 vm_stat 计算活跃 + 联动 + 压缩内存
    vm_out = _run_cmd(["vm_stat"])
    page_size = 16384
    m_ps = re.search(r"page size of (\d+) bytes", vm_out)
    if m_ps:
        page_size = int(m_ps.group(1))

    def _pages(label: str) -> int:
        m = re.search(rf"{re.escape(label)}:\s+(\d+)\.", vm_out)
        return int(m.group(1)) if m else 0

    active = _pages("Pages active")
    wired = _pages("Pages wired down")
    compressed = _pages("Pages occupied by compressor")
    used_gb = round(((active + wired + compressed) * page_size) / (1024**3), 1)
    used_pct = round((used_gb / total_gb) * 100, 1) if total_gb > 0 else 0.0

    try:
        load1, load5, load15 = os.getloadavg()
    except Exception:
        load1 = load5 = load15 = 0.0

    cpu_cores = os.cpu_count() or 1
    cpu_pct_est = min(100.0, round((load1 / cpu_cores) * 100, 1))

    return {
        "chip": chip,
        "os": f"macOS {platform.mac_ver()[0]}" if platform.mac_ver()[0] else platform.system(),
        "cpu_cores": cpu_cores,
        "load_1m": round(load1, 2),
        "cpu_pct": cpu_pct_est,
        "mem_total_gb": total_gb,
        "mem_used_gb": used_gb,
        "mem_free_gb": max(0.0, round(total_gb - used_gb, 1)),
        "mem_pct": used_pct,
    }
