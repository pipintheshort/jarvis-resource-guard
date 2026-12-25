"""Immutable telemetry data, explicit unavailable values, strict validation."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from typing import Optional

MAX_COUNT = (1 << 63) - 1
MAX_TEMP_C = 150
MIB = 1 << 20
MAX_GPUS = 128
MAX_DISKS = 26

class ValidationError(ValueError):
    """A value does not satisfy the public schema."""

def integer(value, label, lower=0, upper=MAX_COUNT, optional=False):
    if optional and value is None:
        return
    if type(value) is not int or not lower <= value <= upper:
        raise ValidationError(label + ": expected bounded integer")

def disk_label(value):
    if type(value) is not str or re.fullmatch(r"[A-Z]", value) is None:
        raise ValidationError("disk label: expected one uppercase drive letter")
    return value

def utc_time(value):
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("created_utc: expected aware date/time")
    if value.utcoffset().total_seconds() != 0:
        raise ValidationError("created_utc: expected UTC")
    return value

def exact_keys(obj, expected, name):
    if type(obj) is not dict or set(obj) != set(expected):
        raise ValidationError(name + ": wrong keys")
    return obj

@dataclass(frozen=True)
class Disk:
    label: str
    free_bytes: Optional[int]
    total_bytes: Optional[int]

    def validate(self):
        disk_label(self.label)
        integer(self.free_bytes, "disk.free_bytes", optional=True)
        integer(self.total_bytes, "disk.total_bytes", lower=1, optional=True)
        if self.free_bytes is not None and self.total_bytes is not None:
            if self.free_bytes > self.total_bytes:
                raise ValidationError("disk: free exceeds total")

    def as_dict(self):
        return {"label": self.label, "free_bytes": self.free_bytes,
                "total_bytes": self.total_bytes}

@dataclass(frozen=True)
class Gpu:
    index: int
    free_bytes: Optional[int]
    total_bytes: Optional[int]
    used_bytes: Optional[int]
    temperature_c: Optional[int]
    utilization_percent: Optional[int]

    def validate(self):
        integer(self.index, "gpu.index", upper=MAX_GPUS-1)
        integer(self.free_bytes, "gpu.free_bytes", optional=True)
        integer(self.total_bytes, "gpu.total_bytes", lower=1, optional=True)
        integer(self.used_bytes, "gpu.used_bytes", optional=True)
        integer(self.temperature_c, "gpu.temperature_c", upper=MAX_TEMP_C, optional=True)
        integer(self.utilization_percent, "gpu.utilization_percent", upper=100, optional=True)
        if self.total_bytes is not None:
            for component in (self.free_bytes, self.used_bytes):
                if component is not None and component > self.total_bytes:
                    raise ValidationError("gpu: component exceeds total")
            # NVIDIA reserves frame-buffer memory on some drivers; do not
            # assume that free + used equals total, but it must not exceed it.
            if self.free_bytes is not None and self.used_bytes is not None:
                # Individual MiB CSV columns can have independent rounding.
                # Permit at most one MiB quantization error.
                if self.free_bytes + self.used_bytes > self.total_bytes + MIB:
                    raise ValidationError("gpu: free + used exceeds total within rounding")

    def as_dict(self):
        return {"index": self.index, "free_bytes": self.free_bytes,
                "total_bytes": self.total_bytes, "used_bytes": self.used_bytes,
                "temperature_c": self.temperature_c,
                "utilization_percent": self.utilization_percent}

ERROR_CODES = frozenset({
    "windows_memory_unavailable", "windows_cpu_unavailable", "unsupported_platform",
    "disk_unavailable", "nvidia_unavailable", "nvidia_timeout", "nvidia_failed",
    "nvidia_output_invalid", "nvidia_output_limit", "nvidia_not_requested",
    "nvidia_no_devices", "source_invalid", "source_missing",
})

@dataclass(frozen=True)
class Snapshot:
    created_utc: datetime
    started_monotonic_ns: int
    finished_monotonic_ns: int
    provider: str
    ram_available_bytes: Optional[int]
    ram_total_bytes: Optional[int]
    commit_committed_bytes: Optional[int]
    commit_limit_bytes: Optional[int]
    commit_headroom_bytes: Optional[int]
    disks: tuple[Disk, ...]
    gpu_requested: bool
    gpus: tuple[Gpu, ...]
    cpu_utilization_basis_points: Optional[int] = None
    errors: tuple[str, ...] = ()

    def validate(self):
        utc_time(self.created_utc)
        integer(self.started_monotonic_ns, "started_monotonic_ns")
        integer(self.finished_monotonic_ns, "finished_monotonic_ns")
        if self.finished_monotonic_ns < self.started_monotonic_ns:
            raise ValidationError("sample clock reversed")
        if self.provider not in ("windows", "synthetic") or type(self.provider) is not str:
            raise ValidationError("unsupported provider")
        integer(self.ram_available_bytes, "ram_available_bytes", optional=True)
        integer(self.ram_total_bytes, "ram_total_bytes", lower=1, optional=True)
        integer(self.commit_committed_bytes, "commit_committed_bytes", optional=True)
        integer(self.commit_limit_bytes, "commit_limit_bytes", lower=1, optional=True)
        integer(self.commit_headroom_bytes, "commit_headroom_bytes", optional=True)
        if self.ram_available_bytes is not None and self.ram_total_bytes is not None:
            if self.ram_available_bytes > self.ram_total_bytes:
                raise ValidationError("RAM available exceeds total")
        if self.commit_committed_bytes is not None and self.commit_limit_bytes is not None:
            if self.commit_committed_bytes > self.commit_limit_bytes:
                raise ValidationError("committed memory exceeds commit limit")
            if self.commit_headroom_bytes is not None:
                if self.commit_headroom_bytes != self.commit_limit_bytes - self.commit_committed_bytes:
                    raise ValidationError("inconsistent commit headroom")
        if type(self.disks) is not tuple or len(self.disks) > MAX_DISKS:
            raise ValidationError("invalid disk collection")
        if any(type(item) is not Disk for item in self.disks):
            raise ValidationError("invalid disk member")
        for item in self.disks:
            item.validate()
        if len({item.label for item in self.disks}) != len(self.disks):
            raise ValidationError("duplicate disk labels")
        if type(self.gpu_requested) is not bool:
            raise ValidationError("gpu_requested must be boolean")
        if type(self.gpus) is not tuple or len(self.gpus) > MAX_GPUS:
            raise ValidationError("invalid GPU collection")
        if not self.gpu_requested and self.gpus:
            raise ValidationError("GPU observations without request")
        if any(type(item) is not Gpu for item in self.gpus):
            raise ValidationError("invalid GPU member")
        for item in self.gpus:
            item.validate()
        if len({item.index for item in self.gpus}) != len(self.gpus):
            raise ValidationError("duplicate GPU index")
        integer(self.cpu_utilization_basis_points, "cpu_utilization_basis_points",
                upper=10000, optional=True)
        if type(self.errors) is not tuple or any(type(code) is not str or code not in ERROR_CODES for code in self.errors):
            raise ValidationError("invalid source error codes")
        if len(set(self.errors)) != len(self.errors):
            raise ValidationError("duplicate source error codes")

    def as_dict(self):
        self.validate()
        return {
            "schema_version": 1, "created_utc": self.created_utc.isoformat(),
            "started_monotonic_ns": self.started_monotonic_ns,
            "finished_monotonic_ns": self.finished_monotonic_ns,
            "provider": self.provider,
            "ram_available_bytes": self.ram_available_bytes,
            "ram_total_bytes": self.ram_total_bytes,
            "commit_committed_bytes": self.commit_committed_bytes,
            "commit_limit_bytes": self.commit_limit_bytes,
            "commit_headroom_bytes": self.commit_headroom_bytes,
            "disks": [item.as_dict() for item in self.disks],
            "gpu_requested": self.gpu_requested,
            "gpus": [item.as_dict() for item in self.gpus],
            "cpu_utilization_basis_points": self.cpu_utilization_basis_points,
            "errors": list(self.errors),
        }

    @classmethod
    def from_dict(cls, obj):
        fields = ("created_utc", "started_monotonic_ns", "finished_monotonic_ns",
                  "provider", "ram_available_bytes", "ram_total_bytes",
                  "commit_committed_bytes", "commit_limit_bytes",
                  "commit_headroom_bytes", "disks", "gpu_requested", "gpus",
                  "cpu_utilization_basis_points", "errors")
        exact_keys(obj, ("schema_version", *fields), "snapshot")
        integer(obj["schema_version"], "schema_version", lower=1, upper=1)
        if type(obj["created_utc"]) is not str:
            raise ValidationError("created_utc must be ISO text")
        try:
            created = datetime.fromisoformat(obj["created_utc"])
        except ValueError as exc:
            raise ValidationError("invalid created_utc") from exc
        if any(type(obj[key]) is not list for key in ("disks", "gpus", "errors")):
            raise ValidationError("expected list collection")
        if len(obj["disks"]) > MAX_DISKS or len(obj["gpus"]) > MAX_GPUS:
            raise ValidationError("collection too large")
        disks = tuple(Disk(**exact_keys(item, ("label", "free_bytes", "total_bytes"), "disk"))
                      for item in obj["disks"])
        gpus = tuple(Gpu(**exact_keys(item, ("index", "free_bytes", "total_bytes",
                                            "used_bytes", "temperature_c", "utilization_percent"), "gpu"))
                     for item in obj["gpus"])
        fields_dict = {key: obj[key] for key in fields}
        fields_dict.update(created_utc=created, disks=disks, gpus=gpus, errors=tuple(obj["errors"]))
        result = cls(**fields_dict)
        result.validate()
        return result
