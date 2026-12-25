import unittest
from dataclasses import replace
from pathlib import Path
from jarvis_resource_guard import parse_policy, Phase, evaluate, ValidationError
from jarvis_resource_guard.backends.fake import synthetic_snapshot
from jarvis_resource_guard.monitor import watch

ROOT = Path(__file__).resolve().parents[1]

class Sequence:
    def __init__(self, observations):
        self.observations = iter(observations)
        self.calls = 0
    def capture(self, labels, gpu_requested):
        self.calls += 1
        item = next(self.observations)
        if isinstance(item, Exception):
            raise item
        return item

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.policy = parse_policy((ROOT/"examples/policy.cpu-only.json").read_bytes())
        self.good = synthetic_snapshot(("X",), False)
        self.waits = []

    def run_watch(self, source, count=4):
        return list(watch(source, self.policy, 0.25, count, sleep=self.waits.append))

    def test_floor_breach_stops(self):
        source = Sequence([self.good, replace(self.good, ram_available_bytes=0), self.good])
        cases = self.run_watch(source)
        self.assertEqual([d.status for s,d in cases], ["ALLOW","STOP_REQUIRED"])
        self.assertEqual([d.exit_code for s,d in cases], [0,10])
        self.assertEqual(source.calls,2)
        self.assertEqual(self.waits,[0.25])

    def test_unknown_cannot_recover(self):
        source = Sequence([replace(self.good, commit_headroom_bytes=None), self.good])
        cases = self.run_watch(source)
        self.assertEqual(len(cases),1)
        self.assertEqual(cases[0][1].exit_code,11)
        self.assertEqual(source.calls,1)
        self.assertFalse(self.waits)

    def test_capture_timeout_is_not_pass(self):
        source = Sequence([TimeoutError(),self.good])
        cases = self.run_watch(source)
        self.assertEqual(cases[0][1].status,"STOP_REQUIRED")
        self.assertEqual(cases[0][1].exit_code,11)

    def test_bounded_observation(self):
        source = Sequence([self.good,self.good,self.good])
        cases = self.run_watch(source,3)
        self.assertEqual(len(cases),3)
        self.assertEqual(self.waits,[0.25,0.25])
        self.assertTrue(all(d.status == "ALLOW" for s,d in cases))

    def test_invalid_interval_count(self):
        for i,n in [(0,1),(0.249,1),(60.01,1),(float("nan"),1),(float("inf"),1),
                    (True,1),(1,0),(1,10001),(1,True),(1,1.5)]:
            with self.subTest(interval=i,count=n):
                with self.assertRaises(ValidationError):
                    list(watch(Sequence([self.good]),self.policy,i,n))

    def test_start_distinct_from_runtime_floor(self):
        value = self.policy.floor.ram_available_min_bytes
        s = replace(self.good,ram_available_bytes=value)
        self.assertEqual(evaluate(s,self.policy,Phase.START).status,"BLOCK")
        self.assertEqual(evaluate(s,self.policy,Phase.FLOOR).status,"ALLOW")
