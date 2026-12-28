"""Deterministic two-phase admission policy and strict JSON parser."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import json
import math
import re
import time
from typing import Optional

from .types import (Snapshot, ValidationError, disk_label, exact_keys, integer,
                    utc_time, MAX_TEMP_C, MAX_GPUS)

class Phase(str, Enum):
    START = "start"
    FLOOR = "floor"

@dataclass(frozen=True)
class Limits:
    ram_available_min_bytes: int
    commit_headroom_min_bytes: int
    disk_free_min_bytes: tuple[tuple[str, int], ...]
    vram_free_min_bytes: Optional[int]
    temperature_max_exclusive_c: Optional[int]

    def validate(self, gpu_required):
        integer(self.ram_available_min_bytes, "ram_available_min_bytes")
        integer(self.commit_headroom_min_bytes, "commit_headroom_min_bytes")
        if type(self.disk_free_min_bytes) is not tuple:
            raise ValidationError("expected tuple of disk thresholds")
        labels = []
        for entry in self.disk_free_min_bytes:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValidationError("invalid disk threshold")
            label, value = entry
            disk_label(label)
            integer(value, "disk_free_min_bytes")
            labels.append(label)
        if not 1 <= len(labels) <= 26 or len(set(labels)) != len(labels):
            raise ValidationError("disk threshold set must be nonempty and unique")
        if gpu_required:
            integer(self.vram_free_min_bytes, "vram_free_min_bytes")
            integer(self.temperature_max_exclusive_c, "temperature_max_exclusive_c",
                    lower=1, upper=MAX_TEMP_C)
        elif self.vram_free_min_bytes is not None or self.temperature_max_exclusive_c is not None:
            raise ValidationError("CPU-only policy must not define GPU limits")

@dataclass(frozen=True)
class Policy:
    policy_id: str
    gpu_mode: str
    gpu_index: Optional[int]
    max_age_s: int
    start: Limits
    floor: Limits

    @property
    def disk_labels(self):
        return tuple(label for label, _ in self.start.disk_free_min_bytes)

    def validate(self):
        if type(self.policy_id) is not str or re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", self.policy_id) is None:
            raise ValidationError("invalid policy_id")
        if type(self.gpu_mode) is not str or self.gpu_mode not in ("cpu_only", "nvidia"):
            raise ValidationError("gpu_mode must be cpu_only or nvidia")
        integer(self.gpu_index, "gpu_index", upper=MAX_GPUS-1, optional=True)
        gpu_required = self.gpu_mode == "nvidia"
        if not gpu_required and self.gpu_index is not None:
            raise ValidationError("CPU-only policy cannot select a GPU")
        integer(self.max_age_s, "max_age_s", lower=1, upper=60)
        if type(self.start) is not Limits or type(self.floor) is not Limits:
            raise ValidationError("expected START/FLOOR limits")
        self.start.validate(gpu_required)
        self.floor.validate(gpu_required)
        for name in ("ram_available_min_bytes", "commit_headroom_min_bytes"):
            if getattr(self.start, name) < getattr(self.floor, name):
                raise ValidationError("START minimum cannot be below FLOOR")
        start_disks = dict(self.start.disk_free_min_bytes)
        floor_disks = dict(self.floor.disk_free_min_bytes)
        if start_disks.keys() != floor_disks.keys() or any(start_disks[key] < floor_disks[key] for key in start_disks):
            raise ValidationError("START/FLOOR disk threshold mismatch")
        if gpu_required:
            if self.start.vram_free_min_bytes < self.floor.vram_free_min_bytes:
                raise ValidationError("START VRAM minimum cannot be below FLOOR")
            if self.start.temperature_max_exclusive_c > self.floor.temperature_max_exclusive_c:
                raise ValidationError("START temperature maximum cannot exceed FLOOR")

@dataclass(frozen=True)
class Check:
    metric: str
    observed: Optional[int]
    limit: Optional[int]
    comparator: str
    status: str

    def as_dict(self):
        return {"metric": self.metric, "observed": self.observed, "limit": self.limit,
                "comparator": self.comparator, "status": self.status}

@dataclass(frozen=True)
class Decision:
    policy_id: str
    phase: Phase
    status: str
    exit_code: int
    checks: tuple[Check, ...]

    def as_dict(self):
        return {"schema_version": 1, "policy_id": self.policy_id, "phase": self.phase.value,
                "decision": self.status, "exit_code": self.exit_code,
                "checks": [check.as_dict() for check in self.checks]}

def strict_json(data):
    """JSON with bounded input, duplicates and non-finite literals rejected."""
    if type(data) not in (str, bytes) or len(data) > 65536:
        raise ValidationError("JSON must be at most 65536 characters/bytes")
    if type(data) is bytes:
        try:
            data = data.decode("utf-8", "strict")
        except UnicodeDecodeError as exc:
            raise ValidationError("JSON requires UTF-8") from exc
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValidationError("duplicate JSON key")
            result[key] = value
        return result
    def reject_constant(_):
        raise ValidationError("non-finite JSON value")
    try:
        return json.loads(data, object_pairs_hook=pairs, parse_constant=reject_constant)
    except (ValueError, RecursionError, OverflowError) as exc:
        raise ValidationError("invalid JSON") from exc

def _limits(obj):
    exact_keys(obj, ("ram_available_min_bytes", "commit_headroom_min_bytes",
                     "disk_free_min_bytes", "vram_free_min_bytes",
                     "temperature_max_exclusive_c"), "limits")
    if type(obj["disk_free_min_bytes"]) is not dict:
        raise ValidationError("disk_free_min_bytes must be an object")
    return Limits(obj["ram_available_min_bytes"], obj["commit_headroom_min_bytes"],
                  tuple(obj["disk_free_min_bytes"].items()), obj["vram_free_min_bytes"],
                  obj["temperature_max_exclusive_c"])

def parse_policy(data):
    obj = strict_json(data)
    exact_keys(obj, ("schema_version", "policy_id", "gpu_mode", "gpu_index", "max_age_s",
                     "start", "floor"), "policy")
    integer(obj["schema_version"], "schema_version", lower=1, upper=1)
    result = Policy(obj["policy_id"], obj["gpu_mode"], obj["gpu_index"], obj["max_age_s"],
                    _limits(obj["start"]), _limits(obj["floor"]))
    result.validate()
    return result

def evaluate(snapshot: Snapshot, policy: Policy, phase: Phase, *, now_utc=None, now_ns=None):
    """Fail closed. Wall time and same-process monotonic time must be fresh."""
    policy.validate()
    if type(phase) is not Phase:
        raise ValidationError("phase must be Phase.START or Phase.FLOOR")
    status_if_denied = "BLOCK" if phase is Phase.START else "STOP_REQUIRED"
    checks = []

    def unavailable(metric):
        checks.append(Check(metric, None, None, "required", "UNAVAILABLE"))

    def finish():
        # UNKNOWN takes precedence, while every threshold violation is retained.
        if any(check.status == "UNAVAILABLE" for check in checks):
            return Decision(policy.policy_id, phase, status_if_denied, 11, tuple(checks))
        if any(check.status == "VIOLATED" for check in checks):
            return Decision(policy.policy_id, phase, status_if_denied, 10, tuple(checks))
        return Decision(policy.policy_id, phase, "ALLOW", 0, tuple(checks))

    try:
        if type(snapshot) is not Snapshot:
            raise ValidationError("expected Snapshot")
        snapshot.validate()
        if any(error in snapshot.errors for error in ('source_invalid', 'source_missing', 'unsupported_platform')):
            unavailable('source_status')
            return finish()
        utc = now_utc if now_utc is not None else datetime.now(timezone.utc)
        ns = now_ns if now_ns is not None else time.monotonic_ns()
        utc_time(utc)
        integer(ns, "clock")
        elapsed_utc_s = (utc - snapshot.created_utc).total_seconds()
        elapsed_ns = ns - snapshot.started_monotonic_ns
        if (not math.isfinite(elapsed_utc_s) or not 0 <= elapsed_utc_s <= policy.max_age_s
                or not 0 <= elapsed_ns <= policy.max_age_s * 10**9
                or snapshot.finished_monotonic_ns > ns):
            unavailable("snapshot_freshness")
            return finish()
    except (ValidationError, TypeError, OverflowError, ValueError):
        unavailable("snapshot_validation")
        return finish()

    limit = policy.start if phase is Phase.START else policy.floor

    def compare(metric, observed, threshold, maximum=False):
        if observed is None:
            checks.append(Check(metric, None, threshold, "<" if maximum else ">=", "UNAVAILABLE"))
        else:
            passed = observed < threshold if maximum else observed >= threshold
            checks.append(Check(metric, observed, threshold, "<" if maximum else ">=",
                                "PASS" if passed else "VIOLATED"))

    memory_valid = 'windows_memory_unavailable' not in snapshot.errors
    ram = snapshot.ram_available_bytes if memory_valid and snapshot.ram_total_bytes is not None else None
    commit = snapshot.commit_headroom_bytes if (memory_valid and snapshot.commit_committed_bytes is not None and
                                                 snapshot.commit_limit_bytes is not None) else None
    compare("ram_available_bytes", ram, limit.ram_available_min_bytes)
    compare("commit_headroom_bytes", commit, limit.commit_headroom_min_bytes)
    disks = {item.label: item for item in snapshot.disks}
    for label, threshold in limit.disk_free_min_bytes:
        disk = disks.get(label) if "disk_unavailable" not in snapshot.errors else None
        observed = disk.free_bytes if disk is not None and disk.total_bytes is not None else None
        compare("disk." + label + ".free_bytes", observed, threshold)
    if policy.gpu_mode == "nvidia":
        selected = None
        if snapshot.gpu_requested and not any(code.startswith('nvidia_') for code in snapshot.errors):
            if policy.gpu_index is None and len(snapshot.gpus) == 1:
                selected = snapshot.gpus[0]
            elif policy.gpu_index is not None:
                selected = next((gpu for gpu in snapshot.gpus if gpu.index == policy.gpu_index), None)
        if selected is None:
            unavailable("gpu_selection")
        else:
            free = selected.free_bytes if selected.total_bytes is not None and selected.used_bytes is not None else None
            compare("gpu.free_bytes", free, limit.vram_free_min_bytes)
            compare("gpu.temperature_c", selected.temperature_c,
                    limit.temperature_max_exclusive_c, maximum=True)
    return finish()
