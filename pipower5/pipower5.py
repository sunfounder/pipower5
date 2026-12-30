import os
from enum import IntEnum, StrEnum
from .device import check_pipower5_connected
from .backend import FeatureUnavailable, mode as backend_mode, read_sysfs, vendor_extras_available, write_sysfs

BAT_MAX_CAPACITY = 2000  # mAh - fallback if the driver lacks battery_full_capacity


class PowerSource(IntEnum):
    EXTERNAL = 0
    BATTERY = 1


class ButtonState(IntEnum):
    RELEASED = 0
    CLICK = 1
    DOUBLE_CLICK = 2
    LONG_PRESS_2S = 3
    LONG_PRESS_2S_RELEASED = 4
    LONG_PRESS_5S = 5
    LONG_PRESS_5S_RELEASED = 6


class ShutdownRequest(IntEnum):
    NONE = 0
    LOW_BATTERY = 1
    BUTTON = 2
    LOW_VOLTAGE = 3


class Event(StrEnum):
    BATTERY_ACTIVATED = "battery_activated"
    LOW_BATTERY = "low_battery"
    POWER_DISCONNECTED = "power_disconnected"
    POWER_RESTORED = "power_restored"
    POWER_INSUFFICIENT = "power_insufficient"
    BATTERY_CRITICAL_SHUTDOWN = "battery_critical_shutdown"
    BATTERY_VOLTAGE_CRITICAL_SHUTDOWN = "battery_voltage_critical_shutdown"


class PiPower5:
    """PiPower5 hardware interface -  reads sensors via sysfs, writes via sysfs."""

    BAT_MAX_CAPACITY = BAT_MAX_CAPACITY

    @classmethod
    def read_battery_full_capacity(cls):
        """Design capacity in mAh, as configured in the driver
        (sysfs battery_full_capacity; set it when using a larger pack)."""
        try:
            return cls._read_sysfs_int("battery_full_capacity")
        except (OSError, ValueError):
            return BAT_MAX_CAPACITY

    def __init__(self):
        check_pipower5_connected()
        self.is_standard_driver = backend_mode() == "standard"
        self.has_legacy_extras = (not self.is_standard_driver) or vendor_extras_available()
        # Keep the attribute in sync with the driver config for callers that
        # still read PiPower5.BAT_MAX_CAPACITY directly.
        try:
            self.BAT_MAX_CAPACITY = self.read_battery_full_capacity()
        except Exception:
            pass

    # ---- SysFS helpers ----

    @staticmethod
    def _read_sysfs(name):
        return read_sysfs(name)

    @classmethod
    def _read_sysfs_int(cls, name):
        return int(cls._read_sysfs(name))

    @staticmethod
    def _write_sysfs(name, value):
        return write_sysfs(name, value)

    # ---- Sensor reads ----

    def read_input_voltage(self):
        return self._read_sysfs_int("input_voltage")

    def read_input_current(self):
        return self._read_sysfs_int("input_current")

    def read_input_power(self):
        return self._read_sysfs_int("input_power")

    def read_output_voltage(self):
        return self._read_sysfs_int("output_voltage")

    def read_output_current(self):
        return self._read_sysfs_int("output_current")

    def read_output_power(self):
        return self._read_sysfs_int("output_power")

    def read_battery_voltage(self):
        return self._read_sysfs_int("battery_voltage")

    def read_battery_current(self):
        return self._read_sysfs_int("battery_current")

    def read_battery_percentage(self):
        return self._read_sysfs_int("battery_percentage")

    def read_battery_capacity(self):
        return self._read_sysfs_int("battery_capacity")

    def read_is_input_plugged_in(self):
        return bool(self._read_sysfs_int("is_input_plugged_in"))

    def read_is_charging(self):
        return bool(self._read_sysfs_int("is_charging"))

    def read_power_source(self):
        return PowerSource(self._read_sysfs_int("power_source"))

    def read_shutdown_percentage(self):
        return self._read_sysfs_int("shutdown_percentage")

    def read_firmware_version(self):
        return self._read_sysfs("firmware_version")

    def read_driver_version(self):
        return self._read_sysfs("driver_version")

    def read_default_on(self):
        try:
            return bool(self._read_sysfs_int("default_on"))
        except FeatureUnavailable:
            return None

    def get_max_charge_current(self):
        try:
            return self._read_sysfs_int("charge_current_max") * 100
        except FeatureUnavailable:
            return None

    def read_estimated_runtime(self):
        return self._read_sysfs_int("estimated_runtime")

    def read_buzzer_volume(self):
        return self._read_sysfs_int("buzzer_volume")

    def read_power_btn(self):
        try:
            return ButtonState(self._read_sysfs_int("power_button_state"))
        except FeatureUnavailable:
            return ButtonState.RELEASED

    @classmethod
    def _try_read_sysfs_int(cls, name, default=0):
        try:
            return int(cls._read_sysfs(name))
        except (FileNotFoundError, ValueError, FeatureUnavailable):
            return default

    def read_shutdown_request(self):
        # The upstream driver consumes shutdown requests in-kernel.
        return ShutdownRequest(self._try_read_sysfs_int("shutdown_request", 0))

    # ---- Write operations ----

    def write_shutdown_percentage(self, v):
        return self._write_sysfs("shutdown_percentage", v)

    def set_buzzer_volume(self, v):
        try:
            return self._write_sysfs("buzzer_volume", v)
        except FeatureUnavailable:
            return False

    BAT_CAPACITY_MIN_MAH = 500
    BAT_CAPACITY_MAX_MAH = 20000
    MODPROBE_CONF = "/etc/modprobe.d/pipower5.conf"

    def write_battery_full_capacity(self, mah, persist=True):
        """Set the battery design capacity (mAh).

        Applies immediately through sysfs and, when running as root, writes
        /etc/modprobe.d/pipower5.conf so it survives a reboot/module reload.
        Returns (ok, message).
        """
        mah = int(mah)
        if not (self.BAT_CAPACITY_MIN_MAH <= mah <= self.BAT_CAPACITY_MAX_MAH):
            return False, (f"{mah} mAh out of range "
                           f"({self.BAT_CAPACITY_MIN_MAH}-{self.BAT_CAPACITY_MAX_MAH} mAh)")

        try:
            self._write_sysfs("battery_full_capacity", mah)
        except FeatureUnavailable:
            return False, ("the standards-only kernel driver does not expose "
                           "battery_full_capacity; use the legacy driver package")
        except (OSError, ValueError) as e:
            return False, f"failed to write sysfs: {e}"

        effective = self.read_battery_full_capacity()
        if effective != mah:
            return False, f"sysfs kept the old value ({effective} mAh)"

        if not persist:
            return True, f"{mah} mAh (runtime only)"

        if os.geteuid() != 0:
            return True, (f"{mah} mAh (runtime only - run with sudo to make it persist)")

        line = f"options pipower5 capacity_mah={mah}\n"
        try:
            os.makedirs(os.path.dirname(self.MODPROBE_CONF), exist_ok=True)
            existing = ""
            if os.path.exists(self.MODPROBE_CONF):
                with open(self.MODPROBE_CONF, "r") as f:
                    existing = f.read()
            kept = [l for l in existing.splitlines()
                    if l.strip() and not l.strip().startswith("options pipower5 capacity_mah=")]
            with open(self.MODPROBE_CONF, "w") as f:
                if kept:
                    f.write("\n".join(kept) + "\n")
                f.write(line)
        except OSError as e:
            return True, f"{mah} mAh (runtime only - cannot write {self.MODPROBE_CONF}: {e})"

        return True, f"{mah} mAh (saved to {self.MODPROBE_CONF})"

    BUZZ_EVENT_BIT = {
        "battery_activated":                 0x01,
        "low_battery":                       0x02,
        "power_disconnected":                0x04,
        "power_restored":                    0x08,
        "power_insufficient":                0x10,
        "battery_critical_shutdown":         0x20,
        "battery_voltage_critical_shutdown": 0x40,
    }

    @classmethod
    def _events_to_bitmask(cls, events):
        mask = 0
        for e in events:
            mask |= cls.BUZZ_EVENT_BIT.get(e, 0)
        return mask

    @classmethod
    def _bitmask_to_events(cls, mask):
        return [e for e, b in cls.BUZZ_EVENT_BIT.items() if mask & b]

    def set_buzz_on(self, events):
        """Write buzz_on bitmask to kernel driver. events is a list of event name strings.
        Kernel filters per-event by bit position."""
        mask = self._events_to_bitmask(events)
        try:
            self._write_sysfs("buzz_on", f"0x{mask:02X}")
        except FeatureUnavailable:
            return False
        return mask

    def get_buzz_on(self):
        """Read current buzz_on bitmask from kernel. Returns int."""
        try:
            raw = self._read_sysfs("buzz_on")
        except FeatureUnavailable:
            return None
        return int(raw, 16) if raw.startswith("0x") else int(raw)

    def test_smtp(self, config):
        """Test SMTP connection and send a test email. Returns (bool, message)."""
        try:
            from .email_sender import EmailSender
            sender = EmailSender(config)
            if not sender.is_ready():
                return False, "SMTP settings incomplete"
            sender.connect()
            # Send a test email with real hardware data
            import time
            bat_pct = self.read_battery_percentage()
            bat_cur = self.read_battery_current()
            is_plugged = self.read_is_input_plugged_in()
            is_charging = self.read_is_charging()
            test_data = {
                'device_name': 'PiPower5',
                'battery_percentage': f'{bat_pct}%',
                'battery_voltage': f'{self.read_battery_voltage() / 1000:.1f}V',
                'shutdown_percentage': f'{self.read_shutdown_percentage()}%',
                'battery_current_output': f'{bat_cur}mA',
                'estimated_time': 'N/A',
                'switch_time': time.strftime('%Y-%m-%d %H:%M:%S'),
                'input_status': 'Plugged In' if is_plugged else 'Unplugged',
                'charging_status': 'Charging' if is_charging else ('Not Charging' if is_plugged else 'N/A (on battery)'),
            }
            result = sender.send_preset_email('test', test_data)
            if result is not True:
                return False, f"Connection OK but send failed: {result}"
            return True, "Test email sent"
        except Exception as e:
            return False, str(e)

    # ---- Buzzer playback ----
    def buzz_sequence(self, sequence):
        """Play buzzer by event name via kernel driver sysfs.
        The kernel driver has built-in sequences for each event.
        """
        if not isinstance(sequence, str):
            raise TypeError(f"Expected str (event name), got {type(sequence)}")
        try:
            self._write_sysfs("buzzer_play", sequence)
        except FeatureUnavailable:
            return False
        return True

    def power_failure_simulation(self, test_time=60):
        """Run the userspace VBUS-off discharge test and return its result.

        The heavy lifting is in pipower5.power_failure.PowerFailureTest; VBUS
        is always restored, including cancellation and exceptions.
        """
        from .power_failure import PowerFailureTest

        return PowerFailureTest(self).run(test_time)

    # ---- Aggregate read ----

    def read_all(self):
        return {
            "input_voltage": self.read_input_voltage(),
            "input_current": self.read_input_current(),
            "output_voltage": self.read_output_voltage(),
            "output_current": self.read_output_current(),
            "battery_voltage": self.read_battery_voltage(),
            "battery_current": self.read_battery_current(),
            "battery_percentage": self.read_battery_percentage(),
            "power_source": self.read_power_source(),
            "is_input_plugged_in": self.read_is_input_plugged_in(),
            "is_charging": self.read_is_charging(),
        }
