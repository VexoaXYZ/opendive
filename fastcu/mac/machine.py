"""Facts about the machine a benchmark ran on. No macOS Python package needed.

Deliberately leaves out the host name, user name and serial number: the results file
is meant to be copied off the machine.
"""
from __future__ import annotations

import os
import platform
import re
try:
    import resource
except ImportError:                   # Windows has no POSIX resource module
    resource = None
import subprocess
import sys


def _run(cmd: list[str], timeout: float = 3.0) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""       # sysctl exits non-zero when one key is unknown; keep the rest
    except (OSError, subprocess.SubprocessError):
        return ""


def parse_sysctl(text: str) -> dict[str, str]:
    """"hw.memsize: 25769803776" lines -> {"hw.memsize": "25769803776"}."""
    out = {}
    for line in (text or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def parse_pmset_batt(text: str) -> dict:
    """`pmset -g batt` -> {"power_source": "AC Power", "battery_percent": 87}."""
    out: dict = {}
    m = re.search(r"Now drawing from '([^']+)'", text or "")
    if m:
        out["power_source"] = m.group(1)
    m = re.search(r"(\d+)%", text or "")
    if m:
        out["battery_percent"] = int(m.group(1))
    return out


def parse_low_power(text: str) -> bool | None:
    """`pmset -g` -> True / False for Low Power Mode, None when not reported."""
    m = re.search(r"^\s*(?:lowpowermode|powermode)\s+(\d+)", text or "", re.MULTILINE)
    return (m.group(1) == "1") if m else None


def peak_rss_mb() -> float:
    """Peak resident memory of this process. ru_maxrss is bytes on macOS, kilobytes on Linux."""
    if resource is not None:
        v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(v / (1024 * 1024) if sys.platform == "darwin" else v / 1024, 1)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]
            pmc = PROCESS_MEMORY_COUNTERS(cb=ctypes.sizeof(PROCESS_MEMORY_COUNTERS))
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            h = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / (1024 * 1024), 1)
        except Exception:
            pass
    return 0.0


def _to_int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def torch_facts() -> dict:
    out: dict = {"torch": None, "mps_available": False, "mps_built": False}
    try:
        import torch
    except Exception as e:
        out["torch_error"] = f"{type(e).__name__}: {e}"
        return out
    out["torch"] = torch.__version__
    try:
        out["mps_built"] = bool(torch.backends.mps.is_built())
        out["mps_available"] = bool(torch.backends.mps.is_available())
    except Exception:
        pass
    try:
        out["cuda_available"] = bool(torch.cuda.is_available())
        out["torch_threads"] = int(torch.get_num_threads())
    except Exception:
        pass
    return out


def _version(dist: str) -> str | None:
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:
        return None


def machine_facts(with_torch: bool = True) -> dict:
    facts: dict = {
        "system": platform.system(), "platform": platform.platform(), "arch": platform.machine(),
        "python": platform.python_version(), "logical_cores": os.cpu_count(),
        "packages": {d: _version(d) for d in ("rapidfuzz", "sentence-transformers", "transformers",
                                              "pyobjc-core", "pyobjc-framework-ApplicationServices")},
    }
    if sys.platform == "darwin":
        s = parse_sysctl(_run(["/usr/sbin/sysctl", "machdep.cpu.brand_string", "hw.model",
                               "hw.memsize", "hw.physicalcpu", "hw.logicalcpu",
                               "hw.perflevel0.physicalcpu", "hw.perflevel1.physicalcpu"]))
        mem = _to_int(s.get("hw.memsize"))
        facts.update({
            "macos": platform.mac_ver()[0], "chip": s.get("machdep.cpu.brand_string"),
            "model": s.get("hw.model"), "memory_gb": round(mem / 2**30, 1) if mem else None,
            "physical_cores": _to_int(s.get("hw.physicalcpu")),
            "performance_cores": _to_int(s.get("hw.perflevel0.physicalcpu")),
            "efficiency_cores": _to_int(s.get("hw.perflevel1.physicalcpu")),
        })
        facts.update(parse_pmset_batt(_run(["/usr/bin/pmset", "-g", "batt"])))
        facts["low_power_mode"] = parse_low_power(_run(["/usr/bin/pmset", "-g"]))
    elif sys.platform == "win32":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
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
            ms = MEMORYSTATUSEX(dwLength=ctypes.sizeof(MEMORYSTATUSEX))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                facts["memory_gb"] = round(ms.ullTotalPhys / 2**30, 1)
            else:
                facts["memory_gb"] = None
        except Exception:
            facts["memory_gb"] = None
        facts["chip"] = platform.processor() or None
    else:
        try:
            with open("/proc/meminfo") as f:
                m = re.search(r"MemTotal:\s+(\d+) kB", f.read())
            facts["memory_gb"] = round(int(m.group(1)) / 2**20, 1) if m else None
        except OSError:
            facts["memory_gb"] = None
        facts["chip"] = platform.processor() or None
    if with_torch:
        facts.update(torch_facts())
    return facts
