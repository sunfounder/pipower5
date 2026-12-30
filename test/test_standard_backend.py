"""Unit tests for PiPower5 standard-sysfs backend translation."""
import os
import tempfile
import unittest

from pipower5 import backend, device
from pipower5.pipower5 import ButtonState, PiPower5, PowerSource, ShutdownRequest


class StandardBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        cls.ps = os.path.join(root, "power_supply_pipower5")
        cls.hwmon_root = os.path.join(root, "hwmon")
        cls.hw = os.path.join(cls.hwmon_root, "hwmon3")
        cls.module = os.path.join(root, "module")
        cls.legacy = os.path.join(root, "legacy")
        for d in (cls.ps, cls.hw, os.path.join(cls.module, "parameters")):
            os.makedirs(d, exist_ok=True)
        ps = {"capacity": "77", "charge_full_design": "2000000", "charge_now": "1540000",
              "current_now": "-1000000", "voltage_now": "8000000", "power_now": "8000000",
              "status": "Discharging"}
        for name, value in ps.items():
            cls._put(cls.ps, name, value)
        cls._put(cls.hw, "name", "pipower5_rails")
        for name, value in {"in0_input": "5000", "in1_input": "3300", "in2_input": "8000",
                            "curr1_input": "100", "curr2_input": "200", "curr3_input": "-1000",
                            "power1_input": "500000", "power2_input": "660000", "power3_input": "8000000"}.items():
            cls._put(cls.hw, name, value)
        cls._put(cls.module, "version", "2.1.7")
        cls._put(os.path.join(cls.module, "parameters"), "shutdown_percentage", "15")
        cls.old = (backend.DEVICE_PATH, backend.POWER_SUPPLY_PATH, backend.HWMON_ROOT, backend.MODULE_PATH)
        backend.DEVICE_PATH = cls.legacy
        backend.POWER_SUPPLY_PATH = cls.ps
        backend.HWMON_ROOT = cls.hwmon_root
        backend.MODULE_PATH = cls.module
        device.MODULE_PATH = cls.module
        device.DEVICE_PATH = cls.legacy
        device.POWER_SUPPLY_PATH = cls.ps

    @classmethod
    def tearDownClass(cls):
        backend.DEVICE_PATH, backend.POWER_SUPPLY_PATH, backend.HWMON_ROOT, backend.MODULE_PATH = cls.old
        cls.tmp.cleanup()

    @staticmethod
    def _put(directory, name, value):
        with open(os.path.join(directory, name), "w", encoding="utf-8") as h:
            h.write(value + "\n")

    def _set_status(self, value):
        self._put(self.ps, "status", value)

    def tearDown(self):
        self._set_status("Discharging")

    def test_mode_is_standard_without_legacy_tree(self):
        self.assertEqual(backend.mode(), "standard")

    def test_voltage_current_power_translation(self):
        self.assertEqual(backend.read_sysfs("input_voltage"), "5000")
        self.assertEqual(backend.read_sysfs("output_current"), "200")
        self.assertEqual(backend.read_sysfs("battery_voltage"), "8000")
        self.assertEqual(backend.read_sysfs("battery_current"), "-1000")
        self.assertEqual(backend.read_sysfs("battery_power"), "8000000")

    def test_battery_power_supply_translation(self):
        self.assertEqual(backend.read_sysfs("battery_percentage"), "77")
        self.assertEqual(backend.read_sysfs("battery_full_capacity"), "2000")
        self.assertEqual(backend.read_sysfs("battery_capacity"), "1540")
        self.assertEqual(backend.read_sysfs("driver_version"), "2.1.7")
        self.assertEqual(backend.read_sysfs("shutdown_percentage"), "15")

    def test_discharging_maps_to_battery_source(self):
        self.assertEqual(backend.read_sysfs("is_input_plugged_in"), "0")
        self.assertEqual(backend.read_sysfs("power_source"), str(PowerSource.BATTERY))
        self.assertEqual(backend.read_sysfs("is_charging"), "0")

    def test_charging_maps_to_external_source(self):
        self._set_status("Charging")
        self.assertEqual(backend.read_sysfs("is_input_plugged_in"), "1")
        self.assertEqual(backend.read_sysfs("power_source"), str(PowerSource.EXTERNAL))
        self.assertEqual(backend.read_sysfs("is_charging"), "1")

    def test_estimated_runtime_from_standard_power_supply(self):
        # 1.54 Ah / 1 A = 1.54 h
        self.assertEqual(backend.read_sysfs("estimated_runtime"), str(1540000 * 3600 // 1000000))

    def test_write_shutdown_percentage_updates_module_param(self):
        backend.write_sysfs("shutdown_percentage", 22)
        self.assertEqual(backend.read_sysfs("shutdown_percentage"), "22")
        self.assertRaises(backend.FeatureUnavailable, backend.write_sysfs, "buzzer_volume", 5)
        self.assertRaises(backend.FeatureUnavailable, backend.read_sysfs, "buzzer_volume")

    def test_facade_reads_standard_driver(self):
        board = PiPower5()
        self.assertTrue(board.is_standard_driver)
        self.assertFalse(board.has_legacy_extras)
        self.assertEqual(board.read_input_voltage(), 5000)
        self.assertEqual(board.read_battery_percentage(), 77)
        self.assertIs(board.read_power_source(), PowerSource.BATTERY)
        self.assertFalse(board.read_is_input_plugged_in())
        self.assertEqual(board.read_power_btn(), ButtonState.RELEASED)
        self.assertEqual(board.read_shutdown_request(), ShutdownRequest.NONE)
        self.assertIsNone(board.read_default_on())
        self.assertIsNone(board.get_max_charge_current())
        with self.assertRaises(backend.FeatureUnavailable):
            board.read_buzzer_volume()
        self.assertEqual(board.read_all()["input_voltage"], 5000)


if __name__ == "__main__":
    unittest.main()
