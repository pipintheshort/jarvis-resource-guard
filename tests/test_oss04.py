import unittest
from dataclasses import replace
from io import StringIO
from pathlib import Path
from jarvis_resource_guard.backends.fake import synthetic_snapshot
from jarvis_resource_guard.policy import parse_policy, evaluate, Phase
from jarvis_resource_guard.cli import main

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.p = parse_policy((Path(__file__).resolve().parents[1]/'examples/policy.cpu-only.json').read_bytes())
        self.s = synthetic_snapshot(('X',), False)
    def decide(self, s, phase):
        return evaluate(s,self.p,phase,now_utc=s.created_utc,now_ns=s.finished_monotonic_ns).exit_code
    def call(self,s,labels=('X',),gpu=False,human=False):
        class Backend:
            def capture(self,*args): return s
        args=['snapshot']+sum((['--disk',x] for x in labels),[])+([] if gpu else ['--cpu-only'])+([] if human else ['--json'])
        return main(args,backend_factory=Backend,stdout=StringIO(),stderr=StringIO())
    def test_disk_start(self): self.assertEqual(self.decide(replace(self.s,errors=('disk_unavailable',)),Phase.START),11)
    def test_disk_floor(self): self.assertEqual(self.decide(replace(self.s,errors=('disk_unavailable',)),Phase.FLOOR),11)
    def test_missing_disk(self): self.assertEqual(self.call(replace(self.s,disks=())),11)
    def test_wrong_disk(self): self.assertEqual(self.call(synthetic_snapshot(('Y',),False)),11)
    def test_missing_gpu(self): self.assertEqual(self.call(self.s,gpu=True),11)
    def test_unrequested_gpu(self): self.assertEqual(self.call(synthetic_snapshot(('X',),True)),11)
    def test_extra_disk(self): self.assertEqual(self.call(synthetic_snapshot(('X','Y'),False)),11)
    def test_partial_disk(self): self.assertEqual(self.call(self.s,('X','Y')),11)
    def test_order_independent(self): self.assertEqual(self.call(synthetic_snapshot(('Y','X'),False),('X','Y')),0)
    def test_matching_cpu(self): self.assertEqual(self.call(self.s),0)
    def test_matching_gpu(self): self.assertEqual(self.call(synthetic_snapshot(('X',),True),gpu=True),0)
    def test_human_mismatch(self): self.assertEqual(self.call(self.s,gpu=True,human=True),11)
    def test_human_match(self): self.assertEqual(self.call(self.s,human=True),0)
    def test_disk_error_with_violation(self): self.assertEqual(self.decide(replace(self.s,errors=('disk_unavailable',),ram_available_bytes=0),Phase.START),11)
    def test_disk_error_snapshot(self): self.assertEqual(self.call(replace(self.s,errors=('disk_unavailable',))),11)
