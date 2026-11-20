"""Host inspection: OS, CPU, RAM, NVIDIA driver/GPU (via nvidia-smi).

Privacy (NFR-PRV-002): no host name, user name, or filesystem paths are collected.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import shutil
import subprocess
import sys
from typing import Any

_NVSMI_TIMEOUT_S = 20
_CUDA_VERSION_RE = re.compile(r"CUDA Version:\s*([0-9]+\.[0-9]+)")


def os_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
    }
    if sys.platform == "win32":
        # platform.release() reports "10" on Windows 11; the build number disambiguates.
        build = int(platform.version().split(".")[-1]) if platform.version() else 0
        info["windows_edition_hint"] = "Windows 11" if build >= 22000 else "Windows 10"
    return info


def total_ram_bytes() -> int | None:
    """Total physical memory in bytes, or None if it cannot be determined."""
    if sys.platform == "win32":

        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
        return None
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (ValueError, OSError, AttributeError):
        return None


def cpu_info() -> dict[str, Any]:
    return {"processor": platform.processor(), "logical_cores": os.cpu_count()}


def parse_driver_cuda_version(nvidia_smi_output: str) -> str | None:
    """Extract the maximum CUDA version supported by the driver from nvidia-smi output."""
    match = _CUDA_VERSION_RE.search(nvidia_smi_output)
    return match.group(1) if match else None


def nvidia_driver_info() -> dict[str, Any]:
    """Query nvidia-smi. Returns ``{"available": False}`` if it is missing or fails."""
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return {"available": False, "reason": "nvidia-smi not found"}
    query = subprocess.run(  # noqa: S603 - fixed args, executable from shutil.which
        [
            exe,
            "--query-gpu=name,driver_version,memory.total,compute_cap",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        timeout=_NVSMI_TIMEOUT_S,
        check=False,
    )
    summary = subprocess.run(  # noqa: S603
        [exe], capture_output=True, text=True, timeout=_NVSMI_TIMEOUT_S, check=False
    )
    if query.returncode != 0:
        return {"available": False, "reason": "nvidia-smi query failed"}
    gpus = []
    for line in query.stdout.strip().splitlines():
        name, driver, mem_mib, cc = (part.strip() for part in line.split(","))
        gpus.append(
            {
                "name": name,
                "driver_version": driver,
                "memory_total_mib": int(float(mem_mib)),
                "compute_capability": cc,
            }
        )
    return {
        "available": True,
        "driver_max_cuda": parse_driver_cuda_version(summary.stdout),
        "gpus": gpus,
    }


def version_tuple(version: str) -> tuple[int, ...]:
    """'13.0' -> (13, 0). Non-numeric suffixes are ignored."""
    parts = []
    for piece in version.split("."):
        digits = re.match(r"\d+", piece)
        if digits is None:
            break
        parts.append(int(digits.group()))
    return tuple(parts)


def cuda_runtime_supported_by_driver(runtime: str, driver_max: str) -> bool:
    """True if the CUDA runtime (major.minor) is <= the driver's maximum CUDA version."""
    return version_tuple(runtime)[:2] <= version_tuple(driver_max)[:2]


def arch_compatibility(compute_capability: str, arch_list: list[str]) -> tuple[bool, str]:
    """Decide whether a torch build has kernels usable on a GPU.

    Native if ``sm_XY`` is in the build. Otherwise compatible if the build contains
    ``sm_XZ`` with the same major version and Z <= Y (CUDA SASS binary compatibility),
    or PTX (``compute_*``) for an arch <= the device (JIT-compiled at load time).
    """
    major, minor = (int(p) for p in compute_capability.split("."))
    device_cc = major * 10 + minor
    sm = sorted(int(a[3:]) for a in arch_list if a.startswith("sm_") and a[3:].isdigit())
    ptx = sorted(int(a[8:]) for a in arch_list if a.startswith("compute_") and a[8:].isdigit())
    if device_cc in sm:
        return True, f"native sm_{device_cc}"
    same_major = [a for a in sm if a // 10 == major and a <= device_cc]
    if same_major:
        return True, f"binary-compatible via sm_{max(same_major)} (no native sm_{device_cc})"
    lower_ptx = [a for a in ptx if a <= device_cc]
    if lower_ptx:
        return True, f"PTX JIT via compute_{max(lower_ptx)}"
    return False, f"no kernels for sm_{device_cc} in {arch_list}"
