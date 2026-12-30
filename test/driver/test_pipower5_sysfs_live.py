#!/usr/bin/env python3
"""Live sysfs contract tests for an assembled PiPower5 board.

Run on the DUT (Raspberry Pi OS) after either the original or refactored
driver has probed successfully::

    python3 -m unittest test/driver/test_pipower5_sysfs_live.py

Read-only tests always run.  Mutating round-trip tests run only when
PIPOWER5_LIVE_WRITE=1, and each one restores the previous setting.
"""

import os
import unittest

from pipower5_contract import (
    READONLY_ATTRS, SYSFS, WRITABLE_ATTRS, assert_telemetry_contract,
    load_fixture, missing_or_extra,
)


def read_attr(name):
    try:
        with open(os.path.join(SYSFS, name), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return "<binary>"


def write_attr(name, value):
    with open(os.path.join(SYSFS, name), "w", encoding="utf-8") as handle:
        handle.write(str(value))


class TestLiveSysfsContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(SYSFS):
            raise unittest.SkipTest(f"no PiPower5 driver sysfs at {SYSFS}")
        cls.base = load_fixture("original_v2.1.7_sysfs.json")
        cls.names = {name for name in os.listdir(SYSFS)
                     if os.path.isfile(os.path.join(SYSFS, name)) and
                     not os.path.islink(os.path.join(SYSFS, name))}

    def snap(self):
        return {name: read_attr(name) for name in sorted(self.names)}

    def test_expected_attribute_names(self):
        missing, extra = missing_or_extra(self.names, set(self.base))
        self.assertFalse(missing, f"missing: {sorted(missing)}")
        self.assertFalse(extra, f"unexpected: {sorted(extra)}")

    def test_read_only_attributes_not_world_writable(self):
        if os.geteuid() == 0:
            self.skipTest("root can bypass mode bits")
        for name in READONLY_ATTRS:
            self.assertFalse(os.access(os.path.join(SYSFS, name), os.W_OK), name)

    def test_current_values_match_telemetry_contract(self):
        assert_telemetry_contract(self, self.snap())

    def test_driver_and_firmware_versions(self):
        self.assertEqual(read_attr("driver_version").strip(), "2.1.7")
        self.assertRegex(read_attr("firmware_version").strip(), r"^\d+\.\d+\.\d+$")

    def test_stable_attributes_match_original_snapshot(self):
        current = {k: v.strip() for k, v in self.snap().items()}
        for key in ("battery_capacity", "battery_full_capacity", "battery_internal_resistor",
                    "board_id", "buzz_on", "buzzer_volume", "charge_current_max",
                    "default_on", "power_failure_test", "shutdown_percentage", "vbus_enable"):
            self.assertEqual(current[key], self.base[key].strip(), key)

    @unittest.skipUnless(os.environ.get("PIPOWER5_LIVE_WRITE") == "1",
                         "set PIPOWER5_LIVE_WRITE=1 to run hardware write tests")
    def test_shutdown_percentage_roundtrip(self):
        old = read_attr("shutdown_percentage").strip()
        new = "20" if old != "20" else "15"
        try:
            write_attr("shutdown_percentage", new)
            self.assertEqual(read_attr("shutdown_percentage").strip(), new)
        finally:
            write_attr("shutdown_percentage", old)
        self.assertEqual(read_attr("shutdown_percentage").strip(), old)

    @unittest.skipUnless(os.environ.get("PIPOWER5_LIVE_WRITE") == "1",
                         "set PIPOWER5_LIVE_WRITE=1 to run hardware write tests")
    def test_buzzer_volume_roundtrip(self):
        old = read_attr("buzzer_volume").strip()
        new = "5" if old != "5" else "3"
        try:
            write_attr("buzzer_volume", new)
            self.assertEqual(read_attr("buzzer_volume").strip(), new)
        finally:
            write_attr("buzzer_volume", old)
        self.assertEqual(read_attr("buzzer_volume").strip(), old)

    @unittest.skipUnless(os.environ.get("PIPOWER5_LIVE_WRITE") == "1",
                         "set PIPOWER5_LIVE_WRITE=1 to run hardware write tests")
    def test_power_failure_state_is_idle(self):
        self.assertEqual(read_attr("power_failure_test").strip(), "idle")


if __name__ == "__main__":
    unittest.main()
