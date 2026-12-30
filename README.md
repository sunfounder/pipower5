# PiPower 5

UPS HAT for Raspberry Pi 5 — I2C-based kernel driver with sysfs interface.

## Install

Three ways to use PiPower 5 — pick the one that matches what you need.

### 1. Full experience (recommended)

Installs everything under the PiPower 5 name: kernel driver, the `pipower5`
CLI, **Web dashboard (port 34001)**, email notifications and the background
service (`pipower5.service`, `/opt/pipower5`). No Pironman 5 naming anywhere.

```bash
curl -sSL https://raw.githubusercontent.com/sunfounder/pipower5/v2/install.sh | sudo bash
```

Already have a Pironman 5 chassis? The same script detects it and installs
PiPower 5 as a plugin of that installation instead of creating a second one.

### 2. Driver only

Just the UPS behaviour — charging, low-battery notification, safe shutdown,
indicator LEDs. No dashboard, no extra services.

```bash
git clone -b main https://github.com/sunfounder/pipower5.git
cd pipower5/driver && make && sudo make install && sudo reboot
```

Requires kernel headers (`sudo apt install linux-headers-$(uname -r)`).

### 3. Driver + Python library

For reading sensors or driving the board from your own code:

```bash
sudo pip3 install pipower5
pipower5 doctor          # verify the hardware
```

```python
from pipower5 import PiPower5
p = PiPower5()
print(p.read_battery_percentage(), p.read_battery_voltage())
```

### Using a larger battery pack

The default battery is 2S 2000 mAh. If you replace it with a bigger pack
(e.g. 2S2P 7000 mAh), tell the driver its capacity so the design capacity,
available capacity and estimated runtime are correct:

```bash
sudo pipower5 -bfc 7000    # persist across reboots (writes /etc/modprobe.d/pipower5.conf)
pipower5 -bfc              # read the current value
```

Battery percentage itself comes from the MCU (voltage based) and needs no change.

## CLI Usage

```bash
pipower5 -a                  # Show all status
pipower5 -bv                 # Battery voltage
pipower5 -bp                 # Battery percentage
pipower5 -sp 20              # Shutdown percentage (10-100)
pipower5 -bfc 7000           # Battery full capacity in mAh (see below)
pipower5 --power-failure-simulation 60  # Battery runtime test (60s)
pipower5 --buzz-on           # Show buzzer event settings
pipower5 --buzzer-volume 8   # Set buzzer volume (0-10)
pipower5 send-email test     # Test email configuration
pipower5 doctor              # Hardware diagnostic
pipower5 doctor --fix        # Auto-repair
```

## Firmware update

```bash
sudo pipower5 firmware list       # releases on GitHub
sudo pipower5 firmware version    # MCU firmware version
sudo pipower5 firmware update     # latest, or: firmware update 2.0.13
sudo pipower5 firmware reset      # MCU reset (firmware 2.0.13 and newer)
sudo pipower5 firmware recover --file x.bin   # flash from boot mode (2.0.13+)
sudo pipower5 firmware factory    # go back to the Factory APP
```

Firmware below 2.0.13 cuts the Pi's 5V rail when its APP starts, so the CLI
never lets the MCU boot into such an image by itself:

- reset / recover: only on a running firmware of 2.0.13 or newer (read from
  sysfs firmware_version). Below that they report that they are not
  supported.
- update: the target version decides. A target below 2.0.13, or a local
  --file whose version cannot be read, is written and verified without a
  reset: the board stays in the bootloader and the firmware starts after
  you power-cycle the whole device. A target of 2.0.13 or newer is reset
  into the new firmware and the service restarts automatically.
- factory: never resets the MCU, on any version. The Factory APP may be
  older than 2.0.13 and would cut the Pi's power when it starts; the board
  stays in the bootloader until you switch the whole device off and on.

After `firmware reset` the CLI waits about 5 s for the MCU to answer again and
restarts the running pironman5/pipower5 service, so the add-ons (OLED etc.)
pick up the fresh MCU state.

The update needs the USB-C input connected and DEFAULT_ON (J7 2-3).
firmware update refuses to run while the board is in boot mode.

## Web Dashboard

After install, open `http://<ip>:34001` for the dashboard.

## Architecture

- **Kernel driver** (`/sys/class/pipower5/pipower5/`): sysfs interface for all sensors, buzzer, power failure test
- **Python library** (`pipower5`): wraps sysfs, provides CLI + email + config management
- **pm_auto addon** (`PiPower5Addon`): bridges driver to pironman5 event bus
- **Email**: kernel uevents → udev rules → `pipower5 send-email` via `systemd-run`

## Development

Clone and build:

```bash
git clone -b feature/native-driver https://github.com/sunfounder/pipower5.git
cd pipower5/driver && make && make install && sudo reboot
cd .. && sudo pip3 install -e .
```

## Upstream standards-only kernel driver

`pipower5` automatically detects the legacy `/sys/class/pipower5/pipower5` driver or the upstream standards-only driver (`power_supply` + `pipower5_rails` hwmon). With the standard driver battery/rail telemetry, charging/input status, power button input and shutdown threshold continue to work. Vendor-only features (buzzer, power-failure simulation, raw event log, firmware/board id, default-on jumper readback, runtime full-capacity write) remain available only with the legacy out-of-tree driver; their Python accessors return a safe fallback or raise `pipower5.backend.FeatureUnavailable`.
