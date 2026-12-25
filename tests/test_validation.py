import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from jarvis_resource_guard import parse_policy, Snapshot, Gpu, Disk, ValidationError, Phase, evaluate
from jarvis_resource_guard.backends.fake import synthetic_snapshot
from jarvis_resource_guard.policy import strict_json

ROOT = Path(__file__).resolve().parents[1]
def raw():
    return json.loads((ROOT/"examples/policy.nvidia.json").read_text(encoding="utf8"))

class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.s = synthetic_snapshot(("X",), True)
        self.p = parse_policy(json.dumps(raw()))

    def assert_policy_invalid(self, change):
        obj = raw()
        change(obj)
        with self.assertRaises(ValidationError):
            parse_policy(json.dumps(obj))

    def test_policy_schema_negatives(self):
        cases = [
            lambda d: d.update(unknown=0), lambda d: d.pop("floor"),
            lambda d: d.update(schema_version=True), lambda d: d.update(schema_version=2),
            lambda d: d.update(policy_id="a/b"), lambda d: d.update(policy_id=""),
            lambda d: d.update(gpu_mode="automatic"), lambda d: d.update(gpu_index=-1),
            lambda d: d.update(max_age_s=0), lambda d: d.update(max_age_s=61),
            lambda d: d["start"].update(unknown=0), lambda d: d["start"].pop("ram_available_min_bytes"),
            lambda d: d["start"].update(ram_available_min_bytes=-1),
            lambda d: d["start"].update(ram_available_min_bytes=1.5),
            lambda d: d["start"].update(ram_available_min_bytes=True),
            lambda d: d["start"].update(ram_available_min_bytes="123"),
            lambda d: d["start"].update(ram_available_min_bytes=float("nan")),
            lambda d: d["start"].update(ram_available_min_bytes=float("inf")),
            lambda d: d["start"].update(ram_available_min_bytes=2**64),
            lambda d: d["start"].update(disk_free_min_bytes={"X:": 1}),
            lambda d: d["start"].update(disk_free_min_bytes={"x": 1}),
            lambda d: d["start"].update(disk_free_min_bytes={"X": True}),
            lambda d: d["start"].update(disk_free_min_bytes={}),
            lambda d: d["start"].update(disk_free_min_bytes={"Y": 1}),
            lambda d: d["start"].update(commit_headroom_min_bytes=0),
            lambda d: d["start"].update(vram_free_min_bytes=0),
            lambda d: d["start"].update(temperature_max_exclusive_c=-1),
            lambda d: d["start"].update(temperature_max_exclusive_c=95),
            lambda d: d["start"].update(temperature_max_exclusive_c=151),
            lambda d: d["start"].update(vram_free_min_bytes=None),
            lambda d: d.update(gpu_mode="cpu_only"),
        ]
        for i, case in enumerate(cases):
            with self.subTest(case=i):
                self.assert_policy_invalid(case)

    def test_json_invalid(self):
        for data in ('{"x":1,"x":2}', '{"x":{"y":1,"y":2}}', '{"x":NaN}', '{"x":Infinity}',
                     '{"x":-Infinity}', b'\xff', b' '*65537, "{"*1000, "[]"):
            with self.subTest(data=str(data)[:30]):
                if data == "[]":
                    with self.assertRaises(ValidationError):
                        parse_policy(data)
                else:
                    with self.assertRaises(ValidationError):
                        strict_json(data)

    def test_snapshot_negatives(self):
        s = self.s
        variants = [
            replace(s, ram_total_bytes=0), replace(s, ram_available_bytes=-1),
            replace(s, ram_available_bytes=True), replace(s, ram_available_bytes=float("inf")),
            replace(s, ram_available_bytes=float("nan")), replace(s, ram_available_bytes="1"),
            replace(s, ram_available_bytes=s.ram_total_bytes+1),
            replace(s, ram_available_bytes=2**63),
            replace(s, commit_limit_bytes=0), replace(s, commit_committed_bytes=s.commit_limit_bytes+1),
            replace(s, commit_headroom_bytes=s.commit_headroom_bytes+1),
            replace(s, disks=(Disk("X", 2, 1),)), replace(s, disks=(*s.disks, *s.disks)),
            replace(s, disks=(Disk("X:", 1, 2),)), replace(s, provider="unknown"),
            replace(s, gpu_requested=1), replace(s, gpus=(*s.gpus, *s.gpus)),
            replace(s, gpus=(replace(s.gpus[0], temperature_c=-50),)),
            replace(s, gpus=(replace(s.gpus[0], temperature_c=151),)),
            replace(s, gpus=(replace(s.gpus[0], temperature_c=float("nan")),)),
            replace(s, gpus=(replace(s.gpus[0], free_bytes=s.gpus[0].total_bytes+1),)),
            replace(s, gpus=(replace(s.gpus[0], used_bytes=s.gpus[0].total_bytes),)),
            replace(s, gpus=(replace(s.gpus[0], utilization_percent=101),)),
            replace(s, started_monotonic_ns=-1),
            replace(s, finished_monotonic_ns=s.started_monotonic_ns-1),
            replace(s, created_utc=datetime.now()), replace(s, errors=("arbitrary private text",)),
            replace(s, cpu_utilization_basis_points=10001),
        ]
        for i, variant in enumerate(variants):
            with self.subTest(case=i):
                with self.assertRaises(ValidationError):
                    variant.validate()
                d = evaluate(variant, self.p, Phase.START, now_utc=s.created_utc, now_ns=s.finished_monotonic_ns)
                self.assertNotEqual(d.status, "ALLOW")
                self.assertEqual(d.exit_code, 11)

    def test_freshness_boundaries(self):
        s = self.s
        age = self.p.max_age_s
        d = evaluate(s, self.p, Phase.START, now_utc=s.created_utc+timedelta(seconds=age),
                     now_ns=s.started_monotonic_ns+age*10**9)
        self.assertEqual(d.exit_code, 0)
        for utc, ns in [(s.created_utc+timedelta(seconds=age+1), s.finished_monotonic_ns),
                        (s.created_utc, s.started_monotonic_ns+(age+1)*10**9),
                        (s.created_utc-timedelta(milliseconds=1), s.finished_monotonic_ns),
                        (s.created_utc, s.started_monotonic_ns-1),
                        (s.created_utc, False)]:
            with self.subTest(utc=utc, ns=ns):
                self.assertEqual(evaluate(s, self.p, Phase.START, now_utc=utc, now_ns=ns).exit_code, 11)

    def test_snapshot_roundtrip_and_strict_schema(self):
        data = self.s.as_dict()
        self.assertEqual(Snapshot.from_dict(data), self.s)
        for change in (lambda d:d.update(unknown=1), lambda d:d.pop("disks"),
                       lambda d:d["gpus"][0].update(extra=1), lambda d:d["disks"][0].pop("label"),
                       lambda d:d.update(schema_version=True), lambda d:d.update(created_utc=1)):
            data = self.s.as_dict()
            change(data)
            with self.assertRaises(ValidationError):
                Snapshot.from_dict(data)
