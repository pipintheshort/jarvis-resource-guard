import ctypes
import unittest
from jarvis_resource_guard import Disk, ValidationError
from jarvis_resource_guard.backends.windows import (PERFORMANCE_INFORMATION, FILETIME,
    pages_to_bytes, memory_values, cpu_delta, WindowsBackend, WinApi)

class FakeApi:
    def __init__(self, fail=False):
        self.fail = fail
        self.samples = iter([(10, 50, 100), (20, 70, 130)])

    def memory(self):
        if self.fail:
            raise OSError("synthetic failure")
        return 300, 500, 400, 800, 400

    def cpu_times(self):
        return next(self.samples)

    def disk(self, label):
        if self.fail:
            raise OSError("synthetic failure")
        return Disk(label, 900, 2000)

class WinLayouts(unittest.TestCase):
    def test_native_abi(self):
        self.assertEqual(ctypes.sizeof(PERFORMANCE_INFORMATION), 104)
        self.assertEqual(PERFORMANCE_INFORMATION.CommitTotal.offset, 8)
        self.assertEqual(PERFORMANCE_INFORMATION.PageSize.offset, 80)
        self.assertEqual(PERFORMANCE_INFORMATION.HandleCount.offset, 88)
        self.assertEqual(ctypes.sizeof(FILETIME), 8)
        x = FILETIME(1, 2)
        self.assertEqual(x.ticks(), (2 << 32)+1)

    def test_page_conversion(self):
        self.assertEqual(pages_to_bytes(4096, 4096), 16777216)
        for pages, page_size in [(1, 0), (-1,4096), (1,4095), (1,2**17), (2**63-1,4096),
                                 (True,4096),(2,"4096")]:
            with self.subTest(pages=pages, page_size=page_size):
                with self.assertRaises(ValidationError):
                    pages_to_bytes(pages, page_size)
        p = PERFORMANCE_INFORMATION()
        p.PageSize = 4096
        p.PhysicalTotal = 7
        p.PhysicalAvailable = 3
        p.CommitTotal = 9
        p.CommitLimit = 12
        self.assertEqual(memory_values(p), (12288,28672,36864,49152,12288))
        p.CommitTotal = 13
        with self.assertRaises(ValidationError):
            memory_values(p)

    def test_cpu_times(self):
        self.assertIsNone(cpu_delta(None,(10,50,100)))
        self.assertEqual(cpu_delta((10,50,100),(20,70,130)),8000)
        self.assertIsNone(cpu_delta((10,50,100),(10,50,100)))
        self.assertIsNone(cpu_delta((10,50,100),(0,70,130)))
        self.assertIsNone(cpu_delta((10,50,100),(40,70,130)))
        with self.assertRaises(ValidationError):
            cpu_delta((True,1,1),(2,3,4))

    def test_capture_cpu_only_does_not_call_gpu(self):
        def forbidden():
            self.fail("GPU telemetry called in CPU-only mode")
        backend = WindowsBackend(FakeApi(), forbidden)
        one = backend.capture(("X",), False)
        two = backend.capture(("X",), False)
        self.assertIsNone(one.cpu_utilization_basis_points)
        self.assertEqual(two.cpu_utilization_basis_points, 8000)
        self.assertEqual(two.disks[0].label, "X")
        self.assertEqual(two.commit_headroom_bytes, 400)
        self.assertEqual(two.errors, ("nvidia_not_requested",))

    def test_memory_and_disk_failure(self):
        backend = WindowsBackend(FakeApi(True), lambda: ())
        s = backend.capture(("X", "Y"), True)
        self.assertIsNone(s.ram_available_bytes)
        self.assertIsNone(s.disks[0].free_bytes)
        self.assertIsNone(s.disks[1].total_bytes)
        self.assertIn("windows_memory_unavailable", s.errors)
        self.assertIn("disk_unavailable", s.errors)
        self.assertIn("nvidia_no_devices", s.errors)

    def test_disk_labels_validated(self):
        backend = WindowsBackend(FakeApi(), lambda: ())
        for labels in [(), ("X", "X"), ("X:","Y"), ("x",), ("\\\\remote",), ("X\\path",)]:
            with self.subTest(labels=labels):
                with self.assertRaises(ValidationError):
                    backend.capture(labels, False)

    def test_drive_type_rejects_nonfixed_before_space_call(self):
        api = object.__new__(WinApi)
        api.drive_type=lambda root:4
        def forbidden(*args):
            self.fail("network/removable disk queried")
        api.disk_space=forbidden
        with self.assertRaises(OSError):
            api.disk("X")
