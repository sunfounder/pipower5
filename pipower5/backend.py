"""Kernel sysfs backend for PiPower5.

Two kernel drivers are supported:

* legacy vendor driver: /sys/class/pipower5/pipower5/* (all vendor extras)
* upstream standards-only driver: power_supply "pipower5", hwmon
  "pipower5_rails", and MODULE_VERSION under /sys/module/pipower5

The legacy path wins when both are present, so existing out-of-tree driver
users keep their full feature set.  Methods here translate the old vendor
attribute names to the standard kernel interfaces used by the in-tree driver.
"""

import glob
import os

from .device import DEVICE_PATH, MODULE_PATH, POWER_SUPPLY_PATH

HWMON_ROOT = os.environ.get("PIPOWER5_HWMON_ROOT", "/sys/class/hwmon")
HWMON_RAILS_NAME = "pipower5_rails"


class FeatureUnavailable(NotImplementedError):
    """The standards-only kernel driver does not expose this vendor feature."""


def _read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def legacy_available():
    return os.path.isdir(DEVICE_PATH) and os.path.isfile(os.path.join(DEVICE_PATH, "driver_version"))


def standard_available():
    return os.path.isdir(POWER_SUPPLY_PATH) and os.path.isfile(os.path.join(POWER_SUPPLY_PATH, "capacity"))


def mode():
    if legacy_available():
        return "legacy"
    if standard_available():
        return "standard"
    return "none"


def _ps(name):
    return _read(os.path.join(POWER_SUPPLY_PATH, name))


def _module_param(name):
    return _read(os.path.join(MODULE_PATH, "parameters", name))


def _hwmon_rails():
    for entry in glob.glob(os.path.join(HWMON_ROOT, "hwmon*")):
        try:
            if _read(os.path.join(entry, "name")) == HWMON_RAILS_NAME:
                return entry
        except OSError:
            continue
    raise FileNotFoundError(f"hwmon device {HWMON_RAILS_NAME!r} not found")


def _hw(name):
    return _read(os.path.join(_hwmon_rails(), name))


def _plugged_in():
    # The standards-only driver reports DISCHARGING only while the MCU really
    # runs from battery; the legacy driver exposed the raw register bit.
    return _ps("status") != "Discharging"


def _read_standard(name):
    hwmon = {
        "input_voltage": "in0_input",
        "input_current": "curr1_input",
        "input_power": "power1_input",
        "output_voltage": "in1_input",
        "output_current": "curr2_input",
        "output_power": "power2_input",
        "battery_voltage": "in2_input",
        "battery_current": "curr3_input",
        "battery_power": "power3_input",
    }
    if name in hwmon:
        return _hw(hwmon[name])
    if name == "battery_percentage":
        return _ps("capacity")
    if name == "battery_full_capacity":
        return str(int(_ps("charge_full_design")) // 1000)
    if name == "battery_capacity":
        return str(int(_ps("charge_now")) // 1000)
    if name == "is_charging":
        return "1" if _ps("status") == "Charging" else "0"
    if name == "is_input_plugged_in":
        return "1" if _plugged_in() else "0"
    if name == "power_source":
        return "0" if _plugged_in() else "1"
    if name == "driver_version":
        return _read(os.path.join(MODULE_PATH, "version"))
    if name == "shutdown_percentage":
        return _module_param("shutdown_percentage")
    if name == "estimated_runtime":
        try:
            current = int(_ps("current_now"))
            charge = int(_ps("charge_now"))
        except (OSError, ValueError):
            raise FeatureUnavailable(name)
        if current >= 0:
            return "0"
        return str(charge * 3600 // -current)
    if name in ("firmware_version",):
        return "unknown"
    if name in ("default_on", "charge_current_max", "buzzer_volume", "buzz_on",
                "shutdown_request", "power_button_state", "power_failure_test",
                "events", "buzz_seq", "board_id", "battery_internal_resistor"):
        raise FeatureUnavailable(name)
    raise FileNotFoundError(name)


def read_sysfs(name):
    legacy_path = os.path.join(DEVICE_PATH, name)
    if os.path.exists(legacy_path):
        return _read(legacy_path)
    if not standard_available():
        raise FileNotFoundError(legacy_path)
    return _read_standard(name)


def write_sysfs(name, value):
    legacy_path = os.path.join(DEVICE_PATH, name)
    if os.path.exists(legacy_path):
        with open(legacy_path, "w", encoding="utf-8") as handle:
            handle.write(str(value))
        return
    if not standard_available():
        raise FileNotFoundError(legacy_path)
    if name == "shutdown_percentage":
        param = os.path.join(MODULE_PATH, "parameters", "shutdown_percentage")
        with open(param, "w", encoding="utf-8") as handle:
            handle.write(str(value))
        return
    raise FeatureUnavailable(name)
