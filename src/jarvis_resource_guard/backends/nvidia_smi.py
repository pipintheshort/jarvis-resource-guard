"""Bounded read-only NVIDIA CLI adapter; no PATH lookup or executable override."""
from __future__ import annotations
import csv
import ctypes
import io
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from ..types import Gpu, ValidationError, MIB, MAX_COUNT, MAX_GPUS

QUERY = ("--query-gpu=index,memory.total,memory.free,memory.used,temperature.gpu,utilization.gpu",
         "--format=csv,noheader,nounits")
OUTPUT_LIMIT = 65536
TIMEOUT_S = 5
UNKNOWN = frozenset(("N/A", "[Not Supported]", "Not Supported"))

class NvidiaError(RuntimeError):
    """An unavailable NVIDIA source, identified only by a safe error code."""

def _number(value, *, missing=True):
    value = value.strip()
    if missing and value in UNKNOWN:
        return None
    if re.fullmatch(r"[0-9]{1,19}", value) is None:
        raise ValidationError("invalid NVIDIA number")
    number = int(value)
    if number > MAX_COUNT:
        raise ValidationError("NVIDIA number overflow")
    return number

def _memory(value):
    number = _number(value)
    if number is not None and number > MAX_COUNT // MIB:
        raise ValidationError("NVIDIA memory overflow")
    return None if number is None else number * MIB

def parse_gpu_csv(data: bytes):
    """Parse the exact six-column, unitless CSV format into GPU measurements."""
    if type(data) is not bytes or len(data) > OUTPUT_LIMIT:
        raise ValidationError("NVIDIA output size invalid")
    try:
        string = data.decode("ascii", "strict")
    except UnicodeDecodeError as exc:
        raise ValidationError("NVIDIA output is not ASCII") from exc
    if not string.strip() or string.strip() == "No devices were found":
        return ()
    rows = []
    try:
        for record in csv.reader(io.StringIO(string), strict=True):
            if len(record) != 6 or len(rows) >= MAX_GPUS:
                raise ValidationError("NVIDIA output shape invalid")
            index, total, free, used, temperature, utilization = record
            gpu = Gpu(_number(index, missing=False), _memory(free), _memory(total), _memory(used),
                      _number(temperature), _number(utilization))
            gpu.validate()
            rows.append(gpu)
    except csv.Error as exc:
        raise ValidationError("malformed NVIDIA CSV") from exc
    if len({item.index for item in rows}) != len(rows):
        raise ValidationError("duplicate NVIDIA indices")
    return tuple(rows)

def trusted_system_dir():
    dll = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
    function = dll.GetSystemDirectoryW
    function.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
    function.restype = ctypes.c_uint32
    buffer = ctypes.create_unicode_buffer(32768)
    n = function(buffer, len(buffer))
    if not 0 < n < len(buffer):
        raise NvidiaError("nvidia_unavailable")
    return Path(buffer.value)

def trusted_program_files():
    """The installed driver may require ProgramFiles to initialize NVML."""
    import stat
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\\Microsoft\\Windows\\CurrentVersion",
                            0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value, _ = winreg.QueryValueEx(key, "ProgramFilesDir")
        path = Path(value)
        dll = ctypes.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
        drive_type = dll.GetDriveTypeW
        drive_type.argtypes = [ctypes.c_wchar_p]
        drive_type.restype = ctypes.c_uint32
        if (not path.is_absolute() or len(path.drive) != 2 or path.drive[1] != ":" or
                drive_type(path.anchor) != 3 or not path.is_dir()):
            raise OSError("invalid ProgramFiles")
        for hop in (*reversed(path.parents), path):
            if hop.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError("reparse component")
        return path
    except (OSError, TypeError, AttributeError, ValueError) as exc:
        raise NvidiaError("nvidia_unavailable") from exc

def discover():
    """Accept only installed vendor locations; never consult the user's PATH."""
    if os.name != "nt":
        raise NvidiaError("nvidia_unavailable")
    try:
        import stat
        import winreg
        system = trusted_system_dir()
        dll = ctypes.WinDLL('kernel32.dll', use_last_error=True, winmode=0x800)
        drive_type = dll.GetDriveTypeW
        drive_type.argtypes = [ctypes.c_wchar_p]
        drive_type.restype = ctypes.c_uint32
        candidates = [(system, system / "nvidia-smi.exe")]
        try:
            vendor = trusted_program_files() / "NVIDIA Corporation" / "NVSMI"
            candidates.append((vendor, vendor / "nvidia-smi.exe"))
        except NvidiaError:
            pass
        for parent, candidate in candidates:
            # Only fixed local drive paths, with no reparse-point ancestors.
            if (not candidate.is_absolute() or len(candidate.drive) != 2 or
                    candidate.drive[1] != ":" or drive_type(candidate.anchor) != 3):
                continue
            try:
                for hop in (*reversed(candidate.parents), candidate):
                    if hop.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        raise OSError("reparse component")
                if candidate.name.lower() == "nvidia-smi.exe" and candidate.is_file():
                    return candidate, system
            except OSError:
                continue
    except (OSError, ImportError, AttributeError, ValueError):
        pass
    raise NvidiaError("nvidia_unavailable")

def run_query(executable, system_dir):
    """Read bounded output; timeout/overflow stops only the child started here."""
    system_root = system_dir.parent
    env = {"SystemRoot": str(system_root), "WINDIR": str(system_root),
           "PATH": str(system_dir), "ProgramFiles": str(trusted_program_files())}
    try:
        with subprocess.Popen([str(executable), *QUERY], shell=False, cwd=str(system_dir),
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, bufsize=0,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            result = bytearray()
            overflow = threading.Event()
            finished = threading.Event()
            io_error = threading.Event()

            def reader():
                try:
                    while True:
                        chunk = process.stdout.read(4096)
                        if not chunk:
                            break
                        if len(result) + len(chunk) > OUTPUT_LIMIT:
                            overflow.set()
                            break
                        result.extend(chunk)
                except OSError:
                    io_error.set()
                finally:
                    finished.set()

            thread = threading.Thread(target=reader, daemon=True)
            thread.start()
            deadline = time.monotonic() + TIMEOUT_S
            error = None
            try:
                while True:
                    if overflow.is_set():
                        error = "nvidia_output_limit"
                        break
                    if io_error.is_set():
                        error = "nvidia_failed"
                        break
                    if finished.is_set() and process.poll() is not None:
                        break
                    if time.monotonic() >= deadline:
                        error = "nvidia_timeout"
                        break
                    time.sleep(0.02)
                if error is not None:
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=2)
                    thread.join(timeout=0.25)
                    raise NvidiaError(error)
                if process.returncode != 0:
                    raise NvidiaError("nvidia_failed")
                return bytes(result)
            finally:
                # Also clean up our own child on KeyboardInterrupt.
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=2)
    except NvidiaError:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        raise NvidiaError("nvidia_unavailable") from exc

def read_gpus():
    executable, system = discover()
    try:
        return parse_gpu_csv(run_query(executable, system))
    except ValidationError as exc:
        raise NvidiaError("nvidia_output_invalid") from exc
