"""Synthetic provider for deterministic tests and examples (never real admission)."""
from dataclasses import replace
from datetime import datetime, timezone
import time
from ..types import Snapshot, Disk, Gpu, MIB

def synthetic_snapshot(labels=("X",), gpu_requested=False):
    started = time.monotonic_ns()
    return Snapshot(datetime.now(timezone.utc), started, started, "synthetic",
                    8192*MIB, 16384*MIB, 4096*MIB, 24576*MIB, 20480*MIB,
                    tuple(Disk(label, 8192*MIB, 16384*MIB) for label in labels),
                    gpu_requested,
                    (Gpu(0, 4096*MIB, 8192*MIB, 3072*MIB, 40, 5),) if gpu_requested else (),
                    None, ())

class FakeBackend:
    def capture(self, labels, gpu_requested):
        return synthetic_snapshot(labels, gpu_requested)
