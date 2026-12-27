"""Minimal dependency-free PEP 517 backend for this fixed pure-Python project.

Only reviewed project files are packaged; no executable or dependency is bundled.
No dynamic entry points, editable installs or network access are implemented.
"""
from pathlib import Path
import base64
import csv
import gzip
import hashlib
import io
import tarfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
DIST = "jarvis_resource_guard"
VERSION = "0.1.1"
STEM = DIST + "-" + VERSION
INFO = STEM + ".dist-info"
EPOCH = (1980, 1, 1, 0, 0, 0)

PACKAGE_FILES = (
    "__init__.py", "__main__.py", "types.py", "policy.py", "monitor.py", "cli.py",
    "backends/__init__.py", "backends/windows.py", "backends/nvidia_smi.py", "backends/fake.py",
)
ROOT_FILES = (
    "pyproject.toml", "build_backend.py", "README.md", "LICENSE", "SECURITY.md",
    "CONTRIBUTING.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.md", ".gitignore",
    ".github/workflows/ci.yml", "examples/policy.cpu-only.json", "examples/policy.nvidia.json",
    "docs/architecture.md", "docs/metrics.md", "docs/limitations.md", "docs/reproducibility.md",
    "tests/test_policy.py", "tests/test_validation.py", "tests/test_windows_layout.py",
    "tests/test_nvidia_parser.py", "tests/test_monitor.py", "tests/test_cli.py", "tests/test_privacy.py", "tests/test_oss04.py",
)

def project():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if data["name"] != "jarvis-resource-guard" or data["version"] != VERSION or data["dependencies"]:
        raise ValueError("fixed project metadata mismatch")
    if data["scripts"] != {"jarvis-resource-guard": "jarvis_resource_guard.cli:main"}:
        raise ValueError("entry point mismatch")
    return data

def _read(relative):
    path = ROOT / relative
    if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
        raise ValueError("invalid source member")
    return path.read_bytes()

def metadata():
    data = project()
    headers = [
        "Metadata-Version: 2.4", "Name: " + data["name"], "Version: " + data["version"],
        "Summary: " + data["description"], "Requires-Python: " + data["requires-python"],
        "License-Expression: MIT", "License-File: LICENSE", "License-File: THIRD_PARTY_NOTICES.md",
        "Description-Content-Type: text/markdown", "", "",
    ]
    return "\n".join(headers).encode("utf-8") + _read("README.md")

def _wheel_files():
    files = {
        DIST + "/" + rel: _read("src/" + DIST + "/" + rel)
        for rel in PACKAGE_FILES
    }
    files.update({
        INFO + "/METADATA": metadata(),
        INFO + "/WHEEL": b"Wheel-Version: 1.0\nGenerator: jarvis-resource-guard-stdlib\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        INFO + "/entry_points.txt": b"[console_scripts]\njarvis-resource-guard = jarvis_resource_guard.cli:main\n",
        INFO + "/licenses/LICENSE": _read("LICENSE"),
        INFO + "/licenses/THIRD_PARTY_NOTICES.md": _read("THIRD_PARTY_NOTICES.md"),
    })
    return files

def _wheel_record(files):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    for name, data in sorted(files.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
        writer.writerow((name, "sha256=" + digest, len(data)))
    writer.writerow((INFO + "/RECORD", "", ""))
    return stream.getvalue().encode("utf-8")

def get_requires_for_build_wheel(config_settings=None):
    return []

def get_requires_for_build_sdist(config_settings=None):
    return []

def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    dest = Path(metadata_directory) / INFO
    dest.mkdir(exist_ok=False)
    (dest / "METADATA").write_bytes(metadata())
    return INFO

def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    filename = STEM + "-py3-none-any.whl"
    files = _wheel_files()
    files[INFO + "/RECORD"] = _wheel_record(files)
    with zipfile.ZipFile(Path(wheel_directory) / filename, "x") as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return filename

def build_sdist(sdist_directory, config_settings=None):
    filename = STEM + ".tar.gz"
    relative_paths = ROOT_FILES + tuple("src/" + DIST + "/" + name for name in PACKAGE_FILES)
    files = {name: _read(name) for name in relative_paths}
    files["PKG-INFO"] = metadata()
    with (Path(sdist_directory) / filename).open("xb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
                for name, data in sorted(files.items()):
                    member = tarfile.TarInfo(STEM + "/" + name)
                    member.mode = 0o644
                    member.uid = member.gid = 0
                    member.uname = member.gname = ""
                    member.mtime = 0
                    member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
    return filename
