"""Unit tests for the PiPower5 driver behavioural contract.

Runs without hardware: compares the captured original v2.1.7 sysfs snapshot
with the single-file upstream-refactor snapshot and validates field formats.
"""

import unittest

from pipower5_contract import (
    DYNAMIC_FIELDS, READONLY_ATTRS, WRITABLE_ATTRS, assert_telemetry_contract,
    load_fixture, missing_or_extra, without_dynamic,
)


class TestDriverSnapshotParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = load_fixture("original_v2.1.7_sysfs.json")
        cls.refactor = load_fixture("singlefile_refactor_sysfs.json")

    def test_no_attribute_added_or_removed(self):
        missing, extra = missing_or_extra(self.refactor, self.original)
        self.assertFalse(missing, f"missing sysfs attributes: {sorted(missing)}")
        self.assertFalse(extra, f"unexpected sysfs attributes: {sorted(extra)}")

    def test_contract_attribute_sets_cover_snapshot(self):
        self.assertEqual(set(self.original), READONLY_ATTRS | WRITABLE_ATTRS | {"uevent"})
        self.assertEqual(set(self.original), set(self.refactor))

    def test_dynamic_whitelist_only_diffs(self):
        self.assertEqual(without_dynamic(self.original), without_dynamic(self.refactor))

    def test_dynamic_field_whitelist_is_real(self):
        changed = {k for k in self.original if self.original[k] != self.refactor.get(k)}
        self.assertTrue(changed)
        self.assertTrue(changed <= DYNAMIC_FIELDS, sorted(changed - DYNAMIC_FIELDS))

    def test_original_telemetry_ranges(self):
        assert_telemetry_contract(self, self.original)

    def test_refactor_telemetry_ranges(self):
        assert_telemetry_contract(self, self.refactor)

    def test_driver_version_preserved(self):
        self.assertEqual(self.original["driver_version"], "2.1.7\n")
        self.assertEqual(self.refactor["driver_version"], "2.1.7\n")

    def test_series_help_and_default_state_preserved(self):
        for key in ("battery_capacity", "battery_full_capacity", "battery_internal_resistor",
                    "battery_percentage", "board_id", "buzz_on", "buzzer_volume",
                    "charge_current_max", "default_on", "firmware_version",
                    "is_charging", "is_input_plugged_in", "power_button_state",
                    "power_failure_test", "power_source", "shutdown_percentage",
                    "shutdown_request", "vbus_enable", "buzz_seq"):
            self.assertEqual(self.original[key].strip(), self.refactor[key].strip(), key)


if __name__ == "__main__":
    unittest.main()
