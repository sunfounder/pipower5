"""Shared contract for PiPower5 sysfs snapshots.

The official out-of-tree v2.1.7 driver is the behavioural baseline.  The
single-file upstream refactor must expose the same attributes and the same
stable values/formats.  Values which track the live power path are checked
for type/range instead of byte-for-byte equality.
"""

import json
import os
import re

SYSFS = os.environ.get("PIPOWER5_SYSFS", "/sys/class/pipower5/pipower5")
FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")

# Values which naturally change between two snapshots or across a reload.
DYNAMIC_FIELDS = {
    "battery_current", "battery_power", "battery_voltage",
    "estimated_runtime", "events", "input_current", "input_power",
    "input_voltage", "output_current", "output_power", "output_voltage",
}

READONLY_ATTRS = {
    "battery_capacity", "battery_current", "battery_internal_resistor",
    "battery_percentage", "battery_power", "battery_voltage", "board_id",
    "charge_current_max", "default_on", "driver_version", "estimated_runtime",
    "events", "firmware_version", "input_current", "input_power",
    "input_voltage", "is_charging", "is_input_plugged_in", "output_current",
    "output_power", "output_voltage", "power_source", "shutdown_request",
}

WRITABLE_ATTRS = {
    "battery_full_capacity", "buzz_on", "buzz_seq", "buzzer_play",
    "buzzer_volume", "power_button_state", "power_failure_test",
    "shutdown_percentage", "vbus_enable",
}


def load_fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        return json.load(handle)


def without_dynamic(snapshot):
    return {key: value.strip() for key, value in snapshot.items()
            if key not in DYNAMIC_FIELDS}


def assert_telemetry_contract(testcase, snapshot):
    """Assert dtype/range invariants shared by original and refactored driver."""
    for name in ("battery_percentage", "battery_voltage", "battery_current",
                 "battery_power", "power_source", "is_input_plugged_in",
                 "is_charging", "input_voltage", "input_current",
                 "input_power", "output_voltage", "output_current",
                 "output_power", "estimated_runtime", "shutdown_percentage",
                 "buzzer_volume", "battery_full_capacity", "default_on",
                 "vbus_enable", "power_button_state"):
        testcase.assertRegex(snapshot[name].strip(), r"^-?\d+$", name)

    testcase.assertTrue(0 <= int(snapshot["battery_percentage"]) <= 100)
    testcase.assertTrue(0 <= int(snapshot["shutdown_percentage"]) <= 100)
    testcase.assertTrue(0 <= int(snapshot["buzzer_volume"]) <= 10)
    testcase.assertTrue(500 <= int(snapshot["battery_full_capacity"]) <= 20000)
    testcase.assertIn(int(snapshot["default_on"]), (0, 1))
    testcase.assertIn(int(snapshot["vbus_enable"]), (0, 1))
    testcase.assertIn(int(snapshot["is_input_plugged_in"]), (0, 1))
    testcase.assertIn(int(snapshot["is_charging"]), (0, 1))
    testcase.assertIn(int(snapshot["power_source"]), (0, 1))
    testcase.assertTrue(3000 <= int(snapshot["battery_voltage"]) <= 9600)
    testcase.assertRegex(snapshot["driver_version"].strip(), r"^\d+\.\d+\.\d+$")
    testcase.assertRegex(snapshot["firmware_version"].strip(), r"^\d+\.\d+\.\d+$")
    testcase.assertRegex(snapshot["board_id"].strip(), r"^0x[0-9A-Fa-f]+$")
    testcase.assertRegex(snapshot["buzz_on"].strip(), r"^0x[0-9A-Fa-f]{2}$")

    # *_power mirrors |voltage(mV) * current(mA) / 1000| (microwatts).
    for prefix in ("battery", "input", "output"):
        expected = abs(int(snapshot[f"{prefix}_voltage"]) *
                       int(snapshot[f"{prefix}_current"]))
        testcase.assertAlmostEqual(int(snapshot[f"{prefix}_power"]), expected,
                                   delta=max(2000, expected // 1000),
                                   msg=f"{prefix}_power mismatch")


def missing_or_extra(actual, expected):
    return set(expected) - set(actual), set(actual) - set(expected)
