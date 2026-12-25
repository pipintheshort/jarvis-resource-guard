import io
import json
import unittest
from dataclasses import replace
from pathlib import Path
from jarvis_resource_guard import parse_policy, ValidationError
from jarvis_resource_guard.cli import main
from jarvis_resource_guard.backends.fake import FakeBackend, synthetic_snapshot
from jarvis_resource_guard.monitor import watch

ROOT = Path(__file__).resolve().parents[1]
def policy_reader(_):
    return parse_policy((ROOT/"examples/policy.cpu-only.json").read_bytes())

class Backend:
    def __init__(self, sample):
        self.sample = sample
    def capture(self, *_):
        return self.sample

class CLITests(unittest.TestCase):
    def call(self, args, backend=FakeBackend, reader=policy_reader, **kwargs):
        out, err = io.StringIO(),io.StringIO()
        code = main(args, backend_factory=backend, policy_reader=reader,
                    stdout=out, stderr=err, **kwargs)
        return code,out.getvalue(),err.getvalue()

    def test_snapshot_json_and_human(self):
        code,text,err = self.call(["snapshot","--disk","X","--cpu-only","--json"])
        self.assertEqual(code,0)
        data=json.loads(text)
        self.assertEqual(data["schema_version"],1)
        self.assertEqual(data["disks"][0]["label"],"X")
        self.assertFalse(data["gpu_requested"])
        self.assertEqual(data["provider"],"synthetic")
        code,text,err=self.call(["snapshot","--disk","X","--cpu-only"])
        self.assertEqual(code,0)
        self.assertIn("CPU-only",text)
        self.assertIn("UNAVAILABLE",text)

    def test_check_json_exit_codes(self):
        s=synthetic_snapshot(("X",),False)
        for sample,status,code in [(s,"ALLOW",0),(replace(s,ram_available_bytes=0),"BLOCK",10),
                                   (replace(s,ram_available_bytes=None),"BLOCK",11)]:
            with self.subTest(status=status,code=code):
                rc,text,err=self.call(["check","--policy","ignored","--phase","start","--json"],
                                      backend=lambda:Backend(sample))
                self.assertEqual(rc,code)
                data=json.loads(text)
                self.assertEqual(data["decision"],status)
                self.assertEqual(data["exit_code"],code)
        rc,text,err=self.call(["check","--policy","ignored","--phase","floor","--json"],
                              backend=lambda:Backend(replace(s,ram_available_bytes=0)))
        self.assertEqual(rc,10)
        self.assertEqual(json.loads(text)["decision"],"STOP_REQUIRED")

    def test_invalid_input_does_not_echo_values(self):
        def reject(_):
            raise ValidationError("synthetic sensitive string")
        code,text,err=self.call(["check","--policy","ignored","--phase","start","--json"],reader=reject)
        self.assertEqual(code,12)
        self.assertEqual(json.loads(text)["decision"],"INVALID_INPUT")
        self.assertNotIn("synthetic sensitive string",text+err)
        code,text,err=self.call(["watch","--policy","ignored","--interval","0","--json"])
        self.assertEqual(code,12)

    def test_watch_json_lines(self):
        s=synthetic_snapshot(("X",),False)
        rc,text,err=self.call(["watch","--policy","ignored","--count","2","--json"],
                              backend=lambda:Backend(s),
                              watch_fn=lambda b,p,i,n:watch(b,p,i,n,sleep=lambda _:None))
        self.assertEqual(rc,0)
        lines=[json.loads(x) for x in text.splitlines()]
        self.assertEqual(len(lines),2)
        self.assertTrue(all(x["decision"]=="ALLOW" for x in lines))

    def test_provider_exception_fail_closed(self):
        def bad():
            raise OSError("synthetic sensitive string")
        rc,text,err=self.call(["check","--policy","ignored","--phase","start","--json"],backend=bad)
        self.assertEqual(rc,11)
        self.assertEqual(json.loads(text)["decision"],"BLOCK")
        self.assertNotIn("synthetic sensitive string",text+err)

    def test_snapshot_malformed_source_is_unavailable(self):
        s=synthetic_snapshot(("X",),False)
        rc, text, err = self.call(["snapshot","--disk","X","--cpu-only","--json"],
                                  backend=lambda:Backend(replace(s, ram_available_bytes=-1)))
        self.assertEqual(rc,11)
        self.assertEqual(json.loads(text)["error"],"UNAVAILABLE")
