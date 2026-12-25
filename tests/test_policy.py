import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from jarvis_resource_guard import parse_policy, evaluate, Phase, Gpu, Disk
from jarvis_resource_guard.backends.fake import synthetic_snapshot

ROOT = Path(__file__).resolve().parents[1]

def policy(gpu=True):
    return parse_policy((ROOT / "examples" / ("policy.nvidia.json" if gpu else "policy.cpu-only.json")).read_bytes())

def decide(s, p, phase):
    return evaluate(s, p, phase, now_utc=s.created_utc, now_ns=s.finished_monotonic_ns)

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.p = policy()
        self.s = synthetic_snapshot(("X",), True)

    def variant(self, metric, value):
        s = self.s
        if metric == "ram":
            return replace(s, ram_available_bytes=value)
        if metric == "commit":
            return replace(s, commit_committed_bytes=s.commit_limit_bytes-value, commit_headroom_bytes=value)
        if metric == "disk":
            return replace(s, disks=(replace(s.disks[0], free_bytes=value),))
        if metric == "vram":
            return replace(s, gpus=(replace(s.gpus[0], free_bytes=value),))
        return replace(s, gpus=(replace(s.gpus[0], temperature_c=value),))

    def test_start_floor_boundary_matrix(self):
        for phase in Phase:
            limits = self.p.start if phase is Phase.START else self.p.floor
            pairs = (("ram", limits.ram_available_min_bytes),
                     ("commit", limits.commit_headroom_min_bytes),
                     ("disk", limits.disk_free_min_bytes[0][1]),
                     ("vram", limits.vram_free_min_bytes),
                     ("temperature", limits.temperature_max_exclusive_c))
            denied = "BLOCK" if phase is Phase.START else "STOP_REQUIRED"
            for metric, limit in pairs:
                for delta in (-1, 0, 1):
                    with self.subTest(phase=phase, metric=metric, delta=delta):
                        d = decide(self.variant(metric, limit+delta), self.p, phase)
                        allow = delta < 0 if metric == "temperature" else delta >= 0
                        self.assertEqual(d.status, "ALLOW" if allow else denied)
                        self.assertEqual(d.exit_code, 0 if allow else 10)

    def test_absence_is_not_zero(self):
        s = self.s
        unknown_variants = [
            replace(s, ram_available_bytes=None), replace(s, ram_total_bytes=None),
            replace(s, commit_committed_bytes=None), replace(s, commit_limit_bytes=None),
            replace(s, commit_headroom_bytes=None), replace(s, disks=()),
            replace(s, disks=(Disk("X", None, s.disks[0].total_bytes),)),
            replace(s, disks=(Disk("X", s.disks[0].free_bytes, None),)),
            replace(s, gpus=()), replace(s, gpu_requested=False, gpus=()),
        ]
        for field in ("free_bytes", "total_bytes", "used_bytes", "temperature_c"):
            unknown_variants.append(replace(s, gpus=(replace(s.gpus[0], **{field: None}),)))
        for index, variant in enumerate(unknown_variants):
            for phase in Phase:
                with self.subTest(index=index, phase=phase):
                    d = decide(variant, self.p, phase)
                    self.assertEqual(d.exit_code, 11)
                    self.assertNotEqual(d.status, "ALLOW")

    def test_missing_overrides_violation_but_retains_checks(self):
        s = replace(self.s, ram_available_bytes=0, commit_headroom_bytes=None)
        d = decide(s, self.p, Phase.FLOOR)
        self.assertEqual(d.exit_code, 11)
        self.assertEqual({check.status for check in d.checks}, {"VIOLATED", "UNAVAILABLE", "PASS"})

    def test_cpu_only(self):
        p = policy(False)
        s = synthetic_snapshot(("X",), False)
        self.assertEqual(decide(s, p, Phase.START).status, "ALLOW")
        self.assertTrue(all(not check.metric.startswith("gpu") for check in decide(s, p, Phase.START).checks))

    def test_multiple_gpu_requires_selection(self):
        s = replace(self.s, gpus=(self.s.gpus[0], replace(self.s.gpus[0], index=1)))
        self.assertEqual(decide(s, self.p, Phase.START).exit_code, 11)
        self.assertEqual(decide(s, replace(self.p, gpu_index=1), Phase.START).exit_code, 0)
        self.assertEqual(decide(s, replace(self.p, gpu_index=2), Phase.START).exit_code, 11)

    def test_both_disk_labels_required(self):
        p = replace(self.p, start=replace(self.p.start, disk_free_min_bytes=(("X", 1), ("Y", 1))),
                    floor=replace(self.p.floor, disk_free_min_bytes=(("X", 0), ("Y", 0))))
        self.assertEqual(decide(self.s, p, Phase.START).exit_code, 11)
        s = replace(self.s, disks=(*self.s.disks, Disk("Y", 1, 5)))
        self.assertEqual(decide(s, p, Phase.START).status, "ALLOW")

    def test_explicit_source_failure_cannot_pass_with_present_values(self):
        for error in ("source_invalid", "source_missing", "unsupported_platform",
                      "windows_memory_unavailable", "nvidia_timeout", "nvidia_failed"):
            with self.subTest(error=error):
                self.assertEqual(decide(replace(self.s, errors=(error,)), self.p, Phase.START).exit_code, 11)
