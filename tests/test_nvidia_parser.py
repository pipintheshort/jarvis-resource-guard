import io
import pathlib
import unittest
from unittest.mock import patch
from jarvis_resource_guard import ValidationError
from jarvis_resource_guard.types import MIB
from jarvis_resource_guard.backends import nvidia_smi as n

class Process:
    def __init__(self, data=b"0, 8192, 4096, 3072, 48, 7\n", code=0, forever=False):
        self.stdout = io.BytesIO(data)
        self.returncode = code
        self.killed = False
        self.forever = forever

    def poll(self):
        return None if self.forever and not self.killed else self.returncode

    def kill(self):
        self.killed = True

    def wait(self, timeout):
        return self.returncode

    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass

class NvidiaParser(unittest.TestCase):
    def test_csv_valid(self):
        g = n.parse_gpu_csv(b"0, 8192, 4096, 3072, 48, 7\r\n")
        self.assertEqual((g[0].total_bytes,g[0].free_bytes,g[0].used_bytes,g[0].temperature_c),
                         (8192*MIB,4096*MIB,3072*MIB,48))
        multiple = n.parse_gpu_csv(b"0, 100, 30, 40, 30, 0\n2, 100, 50, 50, 70, 100\n")
        self.assertEqual(tuple(x.index for x in multiple), (0,2))
        rounding = n.parse_gpu_csv(b"0, 100, 50, 51, 30, 0\n")
        self.assertEqual(rounding[0].used_bytes, 51*MIB)

    def test_unavailable_csv(self):
        g = n.parse_gpu_csv(b"0, N/A, N/A, N/A, [Not Supported], Not Supported\n")
        self.assertIsNone(g[0].temperature_c)
        self.assertIsNone(g[0].free_bytes)
        self.assertEqual(n.parse_gpu_csv(b"No devices were found\r\n"), ())
        self.assertEqual(n.parse_gpu_csv(b""), ())

    def test_bad_csv_matrix(self):
        values = [b"0, 40, 20, 20, 80", b"0, 40, 20, 20, 80, 0, extra",
                  b"0, 0, 0, 0, 20, 0", b"0, 100, 101, 0, 20, 0",
                  b"0, 100, 60, 50, 80, 0", b"0, 100, 20, 0, -1, 0",
                  b"0, 100, 20, 0, 151, 0", b"0, 100, 20, 0, 80, 101",
                  b"0, 100, 20, 0, 80, NaN", b"0, 100, 20.0, 0, 80, 0",
                  b"N/A, 100, 20, 0, 80, 0", b"128, 100, 20, 0, 80, 0",
                  b"0, 100, 20, 0, 80, 0\n0,100,20,0,80,0", b'"0,100,20',
                  b"0, 9223372036854775807, 20, 0, 80, 0", b"\xff", b"x"*65537]
        for data in values:
            with self.subTest(data=str(data)[:60]):
                with self.assertRaises(ValidationError):
                    n.parse_gpu_csv(data)

    def test_query_command_is_fixed(self):
        proc = Process()
        system = pathlib.Path("X:/Windows/System32")
        exe = system/"nvidia-smi.exe"
        with patch.object(n.subprocess, "Popen", return_value=proc) as popen, patch.object(n,"trusted_program_files",return_value=pathlib.Path("X:/Program Files")):
            result = n.run_query(exe, system)
        self.assertIn(b"8192",result)
        args, kwargs = popen.call_args
        self.assertEqual(args[0],[str(exe),*n.QUERY])
        self.assertIs(kwargs["shell"],False)
        self.assertEqual(kwargs["cwd"],str(system))
        self.assertEqual(set(kwargs["env"]),{"SystemRoot","WINDIR","PATH","ProgramFiles"})
        self.assertFalse(proc.killed)

    def test_query_failure_modes(self):
        cases = [(Process(code=1),"nvidia_failed"),
                 (Process(b"x"*65537, forever=True),"nvidia_output_limit"),
                 (Process(forever=True),"nvidia_timeout")]
        for proc, code in cases:
            with self.subTest(code=code), patch.object(n.subprocess,"Popen",return_value=proc), patch.object(n,"TIMEOUT_S",0.03), patch.object(n,"trusted_program_files",return_value=pathlib.Path("X:/Program Files")):
                with self.assertRaisesRegex(n.NvidiaError,code):
                    n.run_query(pathlib.Path("nvidia-smi.exe"),pathlib.Path("X:/Windows/System32"))
                if code != "nvidia_failed":
                    self.assertTrue(proc.killed)

    def test_missing_cli_or_malformed_source(self):
        with patch.object(n,"discover",side_effect=n.NvidiaError("nvidia_unavailable")):
            with self.assertRaisesRegex(n.NvidiaError, "nvidia_unavailable"):
                n.read_gpus()
        with patch.object(n,"discover",return_value=(pathlib.Path("nvidia-smi.exe"),pathlib.Path("."))), patch.object(n,"run_query",return_value=b"invalid"):
            with self.assertRaisesRegex(n.NvidiaError,"nvidia_output_invalid"):
                n.read_gpus()
