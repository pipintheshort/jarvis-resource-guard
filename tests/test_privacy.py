import ast
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from jarvis_resource_guard.backends.fake import synthetic_snapshot
from jarvis_resource_guard.backends import nvidia_smi

ROOT = Path(__file__).resolve().parents[1]

class PrivacyTests(unittest.TestCase):
    def test_snapshot_excludes_identifiers(self):
        result = synthetic_snapshot(("X",),True).as_dict()
        keys=set(result)|set(result["gpus"][0])|set(result["disks"][0])
        self.assertTrue(keys.isdisjoint({"hostname","username","serial","uuid","path","address","ip"}))

    def test_runtime_no_network_or_generic_command_imports(self):
        blocked={"urllib","requests","http","socket","ftplib","smtplib","win32com","paramiko"}
        for path in (ROOT/"src/jarvis_resource_guard").rglob("*.py"):
            tree=ast.parse(path.read_text(encoding="utf8"))
            imports=set()
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    imports.update(alias.name.split(".")[0] for alias in node.names)
                if isinstance(node,ast.ImportFrom) and node.level==0 and node.module:
                    imports.add(node.module.split(".")[0])
            with self.subTest(file=path.name):
                self.assertTrue(imports.isdisjoint(blocked))

    def test_nvidia_query_only(self):
        self.assertEqual(nvidia_smi.QUERY,
          ("--query-gpu=index,memory.total,memory.free,memory.used,temperature.gpu,utilization.gpu",
           "--format=csv,noheader,nounits"))
        for arg in nvidia_smi.QUERY:
            self.assertNotRegex(arg, r"serial|uuid|pci|reset|power-limit")
