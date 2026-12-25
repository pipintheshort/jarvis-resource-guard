"""Native Windows x64 counters using the installed OS; no external packages."""
from __future__ import annotations
import ctypes
import os
from datetime import datetime, timezone
import time

from ..types import Snapshot, Disk, integer, disk_label, ValidationError, MAX_COUNT, MAX_DISKS
from . import nvidia_smi

DWORD = ctypes.c_uint32
SIZE_T = ctypes.c_uint64
ULONG64 = ctypes.c_uint64

class PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("cb", DWORD), ("CommitTotal", SIZE_T), ("CommitLimit", SIZE_T),
        ("CommitPeak", SIZE_T), ("PhysicalTotal", SIZE_T), ("PhysicalAvailable", SIZE_T),
        ("SystemCache", SIZE_T), ("KernelTotal", SIZE_T), ("KernelPaged", SIZE_T),
        ("KernelNonpaged", SIZE_T), ("PageSize", SIZE_T),
        ("HandleCount", DWORD), ("ProcessCount", DWORD), ("ThreadCount", DWORD),
    ]

class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", DWORD), ("dwHighDateTime", DWORD)]
    def ticks(self):
        return int(self.dwLowDateTime) + (int(self.dwHighDateTime) << 32)

def pages_to_bytes(pages, page_size):
    integer(pages, "pages")
    integer(page_size, "page size", lower=1)
    if page_size > 65536 or page_size & (page_size - 1):
        raise ValidationError("invalid page size")
    if pages > MAX_COUNT // page_size:
        raise ValidationError("native memory counter overflow")
    return pages * page_size

def memory_values(perf):
    """Convert page counts to byte counters, with consistency checks."""
    page = int(perf.PageSize)
    ram_total = pages_to_bytes(int(perf.PhysicalTotal), page)
    ram_available = pages_to_bytes(int(perf.PhysicalAvailable), page)
    committed = pages_to_bytes(int(perf.CommitTotal), page)
    limit = pages_to_bytes(int(perf.CommitLimit), page)
    if not ram_total or not limit or ram_available > ram_total or committed > limit:
        raise ValidationError("inconsistent Windows memory counters")
    return ram_available, ram_total, committed, limit, limit - committed

def cpu_delta(first, second):
    """Kernel time includes idle time; return whole basis points or unavailable."""
    if first is None:
        return None
    if (type(first) is not tuple or type(second) is not tuple or
            len(first) != 3 or len(second) != 3):
        raise ValidationError("invalid CPU times")
    for value in first + second:
        integer(value, "CPU ticks", upper=(1 << 64)-1)
    idle, kern, user = tuple(b - a for a, b in zip(first, second))
    total = kern + user
    if min(idle, kern, user) < 0 or not total or idle > kern:
        return None
    return (total - idle) * 10000 // total

class WinApi:
    """Only Microsoft system DLLs, read-only calls."""
    def __init__(self):
        if os.name != "nt" or ctypes.sizeof(ctypes.c_void_p) != 8:
            raise OSError("unsupported Windows ABI")
        if ctypes.sizeof(PERFORMANCE_INFORMATION) != 104 or PERFORMANCE_INFORMATION.CommitTotal.offset != 8:
            raise OSError("unexpected Windows ABI layout")
        self.dll = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
        self.performance = self.dll.K32GetPerformanceInfo
        self.performance.argtypes = [ctypes.POINTER(PERFORMANCE_INFORMATION), DWORD]
        self.performance.restype = ctypes.c_int
        self.times = self.dll.GetSystemTimes
        self.times.argtypes = [ctypes.POINTER(FILETIME)] * 3
        self.times.restype = ctypes.c_int
        self.drive_type = self.dll.GetDriveTypeW
        self.drive_type.argtypes = [ctypes.c_wchar_p]
        self.drive_type.restype = ctypes.c_uint32
        self.disk_space = self.dll.GetDiskFreeSpaceExW
        self.disk_space.argtypes = [ctypes.c_wchar_p] + [ctypes.POINTER(ULONG64)] * 3
        self.disk_space.restype = ctypes.c_int

    def memory(self):
        perf = PERFORMANCE_INFORMATION()
        perf.cb = ctypes.sizeof(perf)
        if not self.performance(ctypes.byref(perf), perf.cb):
            raise OSError("Windows memory query failed")
        return memory_values(perf)

    def cpu_times(self):
        values = [FILETIME(), FILETIME(), FILETIME()]
        if not self.times(*(ctypes.byref(value) for value in values)):
            raise OSError("Windows CPU query failed")
        return tuple(value.ticks() for value in values)

    def is_local_fixed_disk(self, label):
        disk_label(label)
        return self.drive_type(label + ":\\") == 3  # DRIVE_FIXED

    def disk(self, label):
        disk_label(label)
        if not self.is_local_fixed_disk(label):
            raise OSError("not a fixed local disk")
        available, total, free_total = ULONG64(), ULONG64(), ULONG64()
        if not self.disk_space(label + ":\\", ctypes.byref(available), ctypes.byref(total),
                               ctypes.byref(free_total)):
            raise OSError("Windows disk space unavailable")
        result = Disk(label, int(available.value), int(total.value))
        result.validate()
        return result

def default_disk_label():
    if os.name != "nt":
        return "C"
    try:
        # Obtain the OS directory directly, not an inherited environment override.
        dll = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
        func = dll.GetSystemWindowsDirectoryW
        func.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        func.restype = ctypes.c_uint32
        buf = ctypes.create_unicode_buffer(32768)
        n = func(buf, len(buf))
        if 0 < n < len(buf):
            result = buf.value[0].upper()
            disk_label(result)
            return result
    except (OSError, AttributeError, ValidationError):
        pass
    return "C"

class WindowsBackend:
    def __init__(self, api=None, gpu_reader=None):
        self.api = api
        self.available = True
        if api is None:
            try:
                self.api = WinApi()
            except (OSError, AttributeError):
                self.available = False
        self.gpu_reader = gpu_reader if gpu_reader is not None else nvidia_smi.read_gpus
        self.previous_cpu = None

    def capture(self, labels, gpu_requested):
        if (type(labels) not in (list, tuple) or not 1 <= len(labels) <= MAX_DISKS or
                type(gpu_requested) is not bool):
            raise ValidationError("invalid capture request")
        for label in labels:
            disk_label(label)
        if len(set(labels)) != len(labels):
            raise ValidationError("duplicate disk label")
        stamp = datetime.now(timezone.utc)
        start = time.monotonic_ns()
        errors = []
        values = (None,) * 5
        cpu = None
        disks = []
        gpus = ()
        if not self.available:
            errors.append("unsupported_platform")
        else:
            try:
                values = self.api.memory()
            except (OSError, ValidationError, ValueError, OverflowError):
                errors.append("windows_memory_unavailable")
            try:
                current = self.api.cpu_times()
                cpu = cpu_delta(self.previous_cpu, current)
                self.previous_cpu = current
            except (OSError, ValidationError, ValueError):
                errors.append("windows_cpu_unavailable")
                self.previous_cpu = None
        for label in labels:
            try:
                if not self.available:
                    raise OSError()
                item = self.api.disk(label)
                item.validate()
                disks.append(item)
            except (OSError, ValidationError, ValueError):
                disks.append(Disk(label, None, None))
                if "disk_unavailable" not in errors:
                    errors.append("disk_unavailable")
        if gpu_requested:
            try:
                if not self.available:
                    raise nvidia_smi.NvidiaError("nvidia_unavailable")
                gpus = self.gpu_reader()
                if not gpus:
                    errors.append("nvidia_no_devices")
            except nvidia_smi.NvidiaError as exc:
                errors.append(str(exc))
        else:
            errors.append("nvidia_not_requested")
        result = Snapshot(stamp, start, time.monotonic_ns(), "windows",
                          *values, tuple(disks), gpu_requested, gpus, cpu, tuple(errors))
        try:
            result.validate()
            return result
        except (ValidationError, TypeError):
            # A malformed provider result must not turn into a successful snapshot.
            return Snapshot(stamp, start, time.monotonic_ns(), "windows",
                            None, None, None, None, None,
                            tuple(Disk(label, None, None) for label in labels),
                            gpu_requested, (), None, ("source_invalid",))
