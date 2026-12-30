"""Live contract tests for the standards-only upstream PiPower5 driver.

Run on the DUT after loading the upstream refactor module.  It validates the
standard power_supply, hwmon and input interfaces and verifies that the vendor
private sysfs API is no longer part of the in-tree driver.
"""

import glob
import os
import unittest

PS = os.environ.get("PIPOWER5_POWER_SUPPLY", "/sys/class/power_supply/pipower5")
HWMON = "/sys/class/hwmon"
INPUT = "/sys/class/input"
MODULE = "/sys/module/pipower5"


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def is_int(value):
    try:
        int(value)
        return True
    except (TypeError, ValueError):
        return False


class TestStandardPowerSupply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(PS):
            raise unittest.SkipTest(f"no standard power_supply at {PS}")
        cls.ps = PS

    def p(self, name):
        return read(os.path.join(self.ps, name))

    def test_identity_and_units(self):
        self.assertEqual(self.p("type"), "Battery")
        self.assertEqual(self.p("manufacturer"), "SunFounder")
        self.assertEqual(self.p("model_name"), "PiPower 5")
        self.assertEqual(self.p("technology"), "Li-ion")
        self.assertEqual(self.p("scope"), "System")
        self.assertEqual(self.p("present"), "1")
        self.assertEqual(self.p("online"), "1")

    def test_capacity_range_and_level(self):
        capacity = int(self.p("capacity"))
        level = self.p("capacity_level")
        self.assertTrue(0 <= capacity <= 100)
        self.assertIn(level, {"Unknown", "Critical", "Low", "Normal", "High", "Full"})
        if capacity >= 90:
            self.assertEqual(level, "Full")
        elif capacity >= 70:
            self.assertEqual(level, "High")
        elif capacity >= 30:
            self.assertEqual(level, "Normal")
        elif capacity >= 10:
            self.assertEqual(level, "Low")
        else:
            self.assertEqual(level, "Critical")

    def test_voltage_now_standard_microvolts(self):
        uv = int(self.p("voltage_now"))
        self.assertTrue(3_000_000 <= uv <= 9_600_000, uv)
        self.assertEqual(uv % 1000, 0)

    def test_current_now_standard_microamps(self):
        ua = int(self.p("current_now"))
        self.assertEqual(ua % 1000, 0)
        self.assertLessEqual(abs(ua), 20_000_000)

    def test_power_now_matches_voltage_times_current_abs(self):
        for _ in range(3):
            uv = int(self.p("voltage_now"))
            ua = int(self.p("current_now"))
            uw = int(self.p("power_now"))
            if uw == abs(uv * ua) // 1_000_000:
                break
        else:
            self.fail(f"power_now={uw} != voltage_now*abs(current_now)/1e6")

    def test_charge_units_and_relation(self):
        design = int(self.p("charge_full_design"))
        full = int(self.p("charge_full"))
        now = int(self.p("charge_now"))
        capacity = int(self.p("capacity"))
        self.assertGreaterEqual(design, 500_000)
        self.assertEqual(design % 1000, 0)
        self.assertEqual(full, design)
        self.assertAlmostEqual(now, design * capacity / 100, delta=design / 100 + 1000)

    def test_status_is_standard_enum(self):
        self.assertIn(self.p("status"), {"Unknown", "Charging", "Discharging", "Not charging", "Full"})

    def test_standard_battery_hwmon_from_power_supply_exists(self):
        found = False
        for h in glob.glob(f"{HWMON}/hwmon*"):
            try:
                if read(os.path.join(h, "name")) == "pipower5":
                    found = True
            except OSError:
                pass
        self.assertTrue(found, "power_supply hwmon (name=pipower5) missing")


class TestStandardRailsHwmon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(PS):
            raise unittest.SkipTest(f"no standard power_supply at {PS}")
        matches = []
        for h in glob.glob(f"{HWMON}/hwmon*"):
            try:
                if read(os.path.join(h, "name")) == "pipower5_rails":
                    matches.append(h)
            except OSError:
                pass
        if not matches:
            raise unittest.SkipTest("pipower5_rails hwmon missing")
        cls.h = matches[0]

    def v(self, name):
        return int(read(os.path.join(self.h, name)))

    def test_all_expected_channels_exist(self):
        for name in ("in0_input", "in1_input", "in2_input",
                     "curr1_input", "curr2_input", "curr3_input",
                     "power1_input", "power2_input", "power3_input"):
            self.assertTrue(is_int(read(os.path.join(self.h, name))), name)

    def test_rail_ranges(self):
        self.assertTrue(3_000 <= self.v("in0_input") <= 25_000)
        self.assertTrue(3_000 <= self.v("in1_input") <= 10_000)
        self.assertTrue(3_000 <= self.v("in2_input") <= 9_600)
        self.assertTrue(0 <= self.v("curr1_input") <= 10_000)
        self.assertTrue(0 <= self.v("curr2_input") <= 10_000)

    def test_power_channels_match_rail_values(self):
        for n in (1, 2, 3):
            v = self.v(f"in{n-1}_input")
            i = abs(self.v(f"curr{n}_input"))
            p = self.v(f"power{n}_input")
            self.assertEqual(p, v * i, f"power{n}_input")

    def test_rails_match_power_supply_battery_values(self):
        for _ in range(3):
            uv = int(read(os.path.join(PS, "voltage_now")))
            ua = int(read(os.path.join(PS, "current_now")))
            uw = int(read(os.path.join(PS, "power_now")))
            if (self.v("in2_input") == uv // 1000 and
                    self.v("curr3_input") == ua // 1000 and
                    self.v("power3_input") == uw):
                break
        else:
            self.fail("hwmon battery rails do not match power_supply values")


class TestStandardInterfaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(PS):
            raise unittest.SkipTest(f"no standard power_supply at {PS}")

    def test_module_version(self):
        self.assertEqual(read(os.path.join(MODULE, "version")), "2.1.7")

    def test_input_power_button_exists(self):
        names = []
        for path in glob.glob(f"{INPUT}/input*/name"):
            try:
                names.append(read(path))
            except OSError:
                pass
        self.assertIn("SunFounder PiPower5 Power Button", names)

    def test_vendor_private_class_not_registered(self):
        self.assertFalse(os.path.exists("/sys/class/pipower5"))


if __name__ == "__main__":
    unittest.main()
