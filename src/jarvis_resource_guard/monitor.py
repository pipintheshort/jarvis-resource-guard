"""Bounded monitoring. Decisions only; no process supervision or termination."""
from __future__ import annotations
from datetime import datetime, timezone
import math
import time
from .types import ValidationError, Snapshot, Disk
from .policy import Phase, evaluate

def missing_snapshot(policy):
    ns = time.monotonic_ns()
    return Snapshot(datetime.now(timezone.utc), ns, ns, "windows",
                    None, None, None, None, None,
                    tuple(Disk(label, None, None) for label in policy.disk_labels),
                    policy.gpu_mode == "nvidia", (), None, ("source_missing",))

def get_snapshot(provider, policy):
    try:
        return provider.capture(policy.disk_labels, policy.gpu_mode == "nvidia")
    except (OSError, ValidationError, ValueError, TypeError, TimeoutError):
        return missing_snapshot(policy)

def watch(provider, policy, interval_s=1.0, count=60, *, sleep=time.sleep, now_utc=None, now_ns=None):
    """Yield floor evaluations until denial, interruption or the bounded count.

    The consumer reports every observation; the first denial is terminal,
    so loss of telemetry cannot recover into a false ALLOW. START admission
    is a separate check before launching any workload.
    """
    policy.validate()
    if (type(interval_s) not in (int, float) or not math.isfinite(interval_s) or
            not 0.25 <= interval_s <= 60 or type(count) is not int or not 1 <= count <= 10000):
        raise ValidationError("watch interval/count out of bounds")
    for i in range(count):
        snapshot = get_snapshot(provider, policy)
        decision = evaluate(snapshot, policy, Phase.FLOOR,
                            now_utc=now_utc() if now_utc else None,
                            now_ns=now_ns() if now_ns else None)
        yield snapshot, decision
        if decision.exit_code != 0:
            return
        if i + 1 < count:
            sleep(interval_s)
