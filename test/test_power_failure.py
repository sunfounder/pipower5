"""Tests for the userspace power-failure test (no hardware required)."""
import os
import tempfile
import unittest

from pipower5.power_failure import PowerFailureTest


class FakeClock:
    def __init__(self):
        self.now = 100.0
    def __call__(self):
        return self.now
    def sleep(self, dt):
        self.now += max(dt, 0.001)


class FakeBoard:
    def __init__(self):
        self.vbus = "1"
        self.plugged = True
        self.pct = 80
        self.voltage = 7900
        self.current = -1000
        self.out_v = 5000
        self.out_c = 1400
        self.writes = []
        self.fail_read = False
    def _read_sysfs(self, name):
        if name == "vbus_enable":
            return self.vbus
        raise KeyError(name)
    def _write_sysfs(self, name, value):
        if name != "vbus_enable":
            raise KeyError(name)
        self.writes.append(str(value))
        self.vbus = str(value)
    def read_is_input_plugged_in(self): return self.plugged
    def read_battery_percentage(self): return self.pct
    def read_shutdown_percentage(self): return 10
    def read_battery_full_capacity(self): return 2000
    def read_battery_voltage(self):
        if self.fail_read:
            raise OSError("i2c gone")
        return self.voltage
    def read_battery_current(self): return self.current
    def read_output_voltage(self): return self.out_v
    def read_output_current(self): return self.out_c


class PowerFailureTestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.board = FakeBoard()

    def tearDown(self):
        self.tmp.cleanup()

    def test_disables_then_restores_vbus_and_reports_legacy_result_shape(self):
        clock = FakeClock()
        tester = PowerFailureTest(self.board, self.tmp.name, sleep=clock.sleep, clock=clock)
        result = tester.run(12)
        self.assertEqual(self.board.vbus, "1")
        self.assertEqual(self.board.writes, ["0", "1"])
        self.assertEqual(result["output_current_avg"], 1.4)
        self.assertEqual(result["bat_current_avg"], 1.0)
        self.assertGreater(result["bat_mah_used"], 0)
        self.assertEqual(result["bat_percent_used"], 0)
        self.assertTrue(os.path.exists(tester.json_path))
        self.assertFalse(os.path.exists(tester.lock_path))

    def test_read_error_restores_vbus(self):
        clock = FakeClock()
        tester = PowerFailureTest(self.board, self.tmp.name, sleep=clock.sleep, clock=clock)
        self.board.fail_read = True
        with self.assertRaises(OSError):
            tester.run(10)
        self.assertEqual(self.board.vbus, "1")
        self.assertEqual(self.board.writes, ["0", "1"])

    def test_cancel_by_removing_lock_restores_vbus(self):
        clock = FakeClock()
        tester = PowerFailureTest(self.board, self.tmp.name, sleep=clock.sleep, clock=clock)
        def sleep_and_cancel(dt):
            clock.sleep(dt)
            if os.path.exists(tester.lock_path) and clock.now > 102.0:
                os.remove(tester.lock_path)
        tester.sleep = sleep_and_cancel
        self.assertIsNone(tester.run(30))
        self.assertEqual(self.board.vbus, "1")

    def test_refuses_on_external_missing(self):
        self.board.plugged = False
        tester = PowerFailureTest(self.board, self.tmp.name)
        with self.assertRaises(ValueError):
            tester.run(10)
        self.assertEqual(self.board.writes, [])


if __name__ == "__main__":
    unittest.main()
