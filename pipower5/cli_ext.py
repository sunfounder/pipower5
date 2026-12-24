"""PiPower 5 command surface: hardware readings, hardware settings and firmware.

The implementation lives here once. A host CLI (pironman5) imports this module
and registers it into its own parser, so one command controls everything on the
machine:

    pipower5 -bp      # standalone PiPower 5 install
    pironman5 -bp     # the same code, called from the Pironman 5 CLI

Nothing is forwarded to a subprocess: both the parser entries and the handlers
are imported by the host.
"""

import argparse
import json
import os
import sys
import time

from .version import __version__

USER_CONFIG = os.path.join(os.path.expanduser("~"), ".config", "pipower5", "config.json")


def _pm_config_path():
    """Config file of the host app (pipower5 in a standalone install, pironman5
    when PiPower 5 runs as a plugin of a Pironman 5 chassis)."""
    home = os.environ.get('SF_APP_HOME')
    if home:
        return os.path.join(home, 'config.json')
    for h in ('/opt/pipower5', '/opt/pironman5'):
        candidate = os.path.join(h, 'config.json')
        if os.path.exists(candidate):
            return candidate
    return '/opt/pironman5/config.json'


def _check_update_conditions(allow_boot=False):
    """USB-C input and DEFAULT_ON must both hold, otherwise the reset cuts power."""
    from .iap import boot_mode_ready
    if boot_mode_ready():
        if allow_boot:
            print("board is in boot mode: USB-C and DEFAULT_ON cannot be read here")
            return
        raise SystemExit(
            "board is in boot mode, so USB-C and DEFAULT_ON cannot be read. "
            "Power-cycle the board without BOOT1 to boot the app, then run the "
            "update again.")
    try:
        from .pipower5 import PiPower5
        board = PiPower5()
    except Exception as e:
        print("cannot read board state (%s), skipping the checks" % e)
        return
    try:
        if not board.read_is_input_plugged_in():
            raise SystemExit("Please connect USB-C to power the PiPower 5 before updating.")
    except SystemExit:
        raise
    except Exception:
        pass
    try:
        if not board.read_default_on():
            raise SystemExit(
                "Set the DEFAULT_ON jumper on J7 to 2-3 (DEFAULT_ON - 3V3) so the "
                "Pi keeps its power while the MCU resets.")
    except SystemExit:
        raise
    except Exception:
        pass


def _log_clear(msg):
    """Clear an in-place progress bar before printing a normal line."""
    sys.stdout.write("\r" + " " * 64 + "\r")
    print(msg)
    sys.stdout.flush()


# Firmware below 2.0.13 pulls the 5V rail down while the MCU boots after a reset,
# which shuts the Pi down. Anything that resets the MCU must stay away from it.
MCU_RESET_SAFE_VERSION = (2, 0, 13)


def _fw_version_tuple(version):
    """'2.0.13' -> (2, 0, 13); None when the text is not a version."""
    try:
        text = str(version).strip().split()[0].lstrip("vV").split("-")[0]
        nums = [int(x) for x in text.split(".") if x != ""]
    except (IndexError, ValueError):
        return None
    if len(nums) < 2:
        return None
    return tuple((nums + [0, 0, 0])[:3])


def _fw_reset_is_safe(version):
    """True when the firmware keeps the Pi powered across an MCU reset."""
    v = _fw_version_tuple(version)
    return v is not None and v >= MCU_RESET_SAFE_VERSION


def _fw_too_old(cmd, version):
    shown = version.strip() if version else "unknown"
    return SystemExit(
        "pipower5 firmware %s is not supported on firmware below 2.0.13 "
        "(current: %s): resetting the MCU cuts the Pi's 5V rail. Power-cycle the "
        "whole device instead (unplug the USB-C input, then plug it in again)."
        % (cmd, shown))


def firmware_cli(argv):
    """pipower5 firmware version|list|update [version] [--file path]|recover|reset|factory"""
    import argparse as _argparse
    import os

    parser = _argparse.ArgumentParser(prog="pipower5 firmware")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", help="read the MCU firmware version over I2C")
    sub.add_parser("list", help="list firmware releases")
    upd = sub.add_parser("update", help="download and flash firmware")
    upd.add_argument("version", nargs="?", default="", help="release version, default latest")
    upd.add_argument("--version", dest="version_flag", default="",
                     help="release version, default latest (same as the positional)")
    upd.add_argument("--file", default="", help="flash a local .bin instead of downloading")
    upd.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")
    rec = sub.add_parser("recover", help="flash when the board is stuck in boot mode")
    rec.add_argument("--file", default="", help="local .bin to write")
    rec.add_argument("--version", dest="version_flag", default="", help="release version")
    rec.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")
    sub.add_parser("reset", help="reset the MCU (power-hold / reboot test)")
    fac = sub.add_parser("factory", help="boot the untouched Factory APP again")
    fac.add_argument("-y", "--yes", action="store_true", help="skip the confirmation")

    args = parser.parse_args(argv)

    if args.cmd in ("version", "update", "recover", "factory", "reset") and os.geteuid() != 0:
        raise SystemExit("'pipower5 firmware %s' needs root: run it with sudo" % args.cmd)

    from . import firmware as fw
    from .iap import app_version, boot_version, flash_file

    # Firmware the board reports right now; decides which behaviour is safe.
    running = ""
    try:
        from .pipower5 import PiPower5
        running = (PiPower5._read_sysfs("firmware_version") or "").strip()
    except Exception:
        pass
    # 0.0.0 / empty is not a real running version: the board either still
    # sits in boot mode or the I2C link is not answering.
    if not running or _fw_version_tuple(running) == (0, 0, 0):
        running = ""
    reset_safe = _fw_reset_is_safe(running)

    if args.cmd == "version":
        from .iap import boot_mode_ready
        _i2c_release()
        try:
            if boot_mode_ready():
                print("board is in boot mode (app firmware is not running)")
                print("bootloader:   %s" % boot_version())
                return
            ver = app_version()
            if not ver or str(ver).strip() in ("0.0.0", "0"):
                raise SystemExit(
                    "cannot communicate with PiPower5 over I2C (connection failed)")
            print("app firmware: %s" % ver)
            print("bootloader:   %s" % boot_version())
        finally:
            _i2c_reload()
        return

    if args.cmd == "list":
        versions = fw.list_versions()
        if not versions:
            print("no firmware releases")
        for ver, _tag, _assets, date in versions:
            print("%-14s %s" % (ver, date))
        return

    if args.cmd == "reset":
        if not reset_safe:
            raise _fw_too_old("reset", running)
        from .iap import reset_board
        _i2c_release()
        try:
            reset_board(log=_log_clear)
        finally:
            _i2c_reload()
        version = _wait_for_mcu_reset()
        if version:
            print("MCU restarted, firmware %s" % version)
        else:
            print("warning: the MCU did not answer again in time")
        # The add-ons keep the state they had before the reset (the OLED can
        # stay in its power-off state after a shutdown event), so restart the
        # running service to make it pick up the fresh MCU state.
        service = _firmware_service("restart")
        if service:
            print("Restarted %s" % service)
        else:
            print("No running pironman5/pipower5 service to restart.")
        return

    if args.cmd == "factory":
        from .iap import restore_factory
        print("This will switch the board back to the Factory APP (the New APP "
              "partition is left untouched).")
        if not args.yes:
            answer = input("Continue? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                raise SystemExit("aborted")
        _check_update_conditions(allow_boot=True)
        service = _firmware_service("stop")
        _i2c_release()
        try:
            # Never reset here: the Factory APP may be older than 2.0.13 and its
            # boot would cut the Pi's 5V rail.
            restore_factory(log=print, reset=False)
        except Exception as e:
            print("restore factory failed: %s" % e)
            _i2c_reload()
            _start_service(service)
            raise SystemExit(1)
        print("")
        print("Done. Power off and on the whole device to start the Factory APP.")
        return

    if args.cmd == "recover":
        from .iap import boot_mode_ready, flash_file
        if not args.file or not os.path.exists(args.file):
            raise SystemExit("pass --file <bin> for recovery")
        # Recovery is for a board already in boot mode: the running firmware is
        # unknown, so judge only the target. A target >= 2.0.13 keeps the rails
        # up across the reset, so the MCU can reset itself into it.
        if not _fw_reset_is_safe(args.version_flag):
            raise SystemExit(
                "recover needs --version <target firmware version, 2.0.13 or newer> "
                "with --file; the target must be able to keep the 5V rail up across "
                "the reset")
        if not boot_mode_ready():
            raise SystemExit(
                "bootloader is not answering: pull BOOT1 (PA9) low, power-cycle "
                "the board, then run this again")
        print("Recovering from boot mode with %s" % args.file)
        service = _firmware_service("stop")
        _i2c_release()
        try:
            flash_file(args.file, log=_log_clear, progress=None)
        finally:
            _i2c_reload()
            _start_service(service)
        return

    version = args.version_flag or args.version

    current = running or "unknown"

    if args.file:
        if not os.path.exists(args.file):
            raise SystemExit("file not found: %s" % args.file)
        path, target, size = args.file, "(local file)", os.path.getsize(args.file)
        if version:
            target = "%s (local file)" % version
    else:
        target = version or "latest"
        size = 0
        try:
            for ver, _tag, assets, _date in fw.list_versions():
                if not version or ver == version:
                    asset = fw._pick_asset(assets)
                    if asset:
                        target = ver
                        size = int(asset.get("size") or 0)
                    break
            if target == "latest":
                target = fw.latest_version()
        except Exception:
            pass

    from .iap import boot_mode_ready
    in_boot = boot_mode_ready()
    if in_boot:
        current = "board is in boot mode (app not running)"
    elif not running:
        raise SystemExit(
            "cannot communicate with PiPower5 over I2C (connection failed). "
            "Check the board is powered and the pipower5 driver is loaded, then try again.")

    # The reset is safe only when the firmware that boots next keeps the rails
    # up (2.0.13 and newer), so update looks at the target, not at the running
    # version. A local file has no version to check and stays on the safe side.
    reset_safe = _fw_reset_is_safe(version if args.file else target)

    print("")
    print("Current firmware : %s" % current)
    print("Target firmware  : %s%s" % (target, " (%d bytes)" % size if size else ""))
    print("")
    print("This will:")
    print("  1. %s" % ("use the local firmware file" if args.file else "download the firmware"))
    print("  2. stop pipower5.service (dashboard and monitoring pause)")
    print("  3. erase/write the New APP partition over I2C, then verify (about 30 s)")
    if reset_safe:
        print("  4. reset the MCU into the new firmware and restart the service")
    else:
        print("  4. the new firmware starts after you power-cycle the board")
    print("Keep the USB-C input connected during the whole update.")
    if not args.yes:
        answer = input("Continue? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise SystemExit("aborted")

    from .iap import boot_mode_ready
    # A board sitting in boot mode has no running app to read USB-C/DEFAULT_ON
    # from, but its bootloader can still be flashed; the post-flash MCU reset
    # starts the new firmware by itself.
    _check_update_conditions(allow_boot=in_boot)

    def bar(label):
        last = {"pct": -1}
        def cb(done, total):
            if total <= 0:
                return
            pct = int(done * 100 / total)
            if pct == last["pct"]:
                return
            last["pct"] = pct
            filled = int(pct / 4)
            sys.stdout.write("\r  %-10s [%s%s] %3d%%" % (
                label, "#" * filled, "-" * (25 - filled), pct))
            sys.stdout.flush()
        return cb

    if not args.file:
        print("")
        try:
            path, target = fw.download(version or None, progress=bar("download"))
        except Exception as e:
            sys.stdout.write("\n")
            print("download failed: %s" % e)
            print("Check the network connection and that the release has a "
                  "pipower5-firmware-iap-*.bin asset.")
            raise SystemExit(1)
        sys.stdout.write("\n")
        sys.stdout.flush()
        reset_safe = _fw_reset_is_safe(target)

    from .iap import boot_mode_ready
    enabled = [n for n in ("pipower5.service", "pironman5.service")
               if _service_enabled(n)]
    service = _firmware_service("stop")
    _i2c_release()
    ok = False
    try:
        for attempt in range(2):
            try:
                version = flash_file(path, log=_log_clear, progress=bar("install"),
                                     reset=reset_safe)
                sys.stdout.write("\n")
                sys.stdout.flush()
                if reset_safe:
                    if version:
                        print("firmware updated: %s -> %s" % (current, version))
                    else:
                        print("firmware written, but the new version was not read back; "
                              "run 'sudo pipower5 firmware version' in a few seconds")
                else:
                    print("firmware written: %s -> %s" % (current, target))
                ok = True
                break
            except Exception as e:
                print("\nupdate failed: %s" % e)
                if attempt == 0 and boot_mode_ready():
                    print("bootloader still answers, retrying ...")
                    continue
                if boot_mode_ready():
                    print("the board is still in boot mode; the image was not "
                          "written completely")
                else:
                    print("the MCU stopped answering: check the USB-C input and "
                          "the I2C wiring")
                break
    except KeyboardInterrupt:
        sys.stdout.write("\n")
        print("Aborted by user.")
        print("The New APP image may be incomplete; the board is probably in boot mode.")
        if reset_safe:
            print("Recovery: sudo pipower5 firmware factory  (or run the update again)")
        else:
            print("Recovery: sudo pipower5 firmware factory  (then power-cycle the board)")
        raise
    finally:
        if reset_safe:
            _i2c_reload()
            if service:
                _start_service(service)
            else:
                for name in enabled:
                    _start_service(name)

    if not ok:
        print("")
        print("Recovery:")
        if reset_safe:
            if boot_mode_ready():
                print("  run on the Pi: sudo pipower5 firmware factory")
            else:
                print("  1. pull BOOT1 (PA9) low and power-cycle the board")
                print("  2. run on the Pi: sudo pipower5 firmware factory")
        else:
            print("  run on the Pi: sudo pipower5 firmware factory")
            print("  then switch the whole device off and on again")
        raise SystemExit(1)

    if not reset_safe:
        print("")
        if _fw_version_tuple(target) is not None:
            print("Note: firmware %s is below 2.0.13: booting it will cut the Pi's 5V"
                  % target)
            print("rail, so the Pi will power off until a 2.0.13 or newer image runs.")
        print("The new firmware starts after a power cycle of the whole device.")
        print("Unplug the USB-C input (or switch the power off), power it on again")
        print("and run 'sudo pipower5 firmware version' to confirm the new version.")


def _wait_for_mcu_reset(timeout=20):
    """Wait for the MCU to answer again after `firmware reset`.

    The firmware defers the reset by about 2 s, so first wait for it to go
    down and come back before asking for the version.
    """
    import time
    try:
        from .iap import app_version
        time.sleep(5)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                ver = app_version()
            except Exception:
                ver = None
            if ver and ver != "0.0.0":
                return ver
            time.sleep(0.5)
    except Exception:
        pass
    return None


def _service_enabled(name):
    import subprocess
    return subprocess.call(["systemctl", "is-enabled", "--quiet", name]) == 0


def _firmware_service(action):
    """Stop the one service that is running; returns its name (or None)."""
    import subprocess
    for name in ("pipower5.service", "pironman5.service"):
        if subprocess.call(["systemctl", "is-active", "--quiet", name]) == 0:
            rc = subprocess.call(["systemctl", action, name])
            if rc != 0:
                print("warning: could not %s %s (rc=%d)" % (action, name, rc))
            return name
    return None


def _start_service(name):
    """Start a service by name whether or not it is active right now."""
    import subprocess
    if not name:
        return
    rc = subprocess.call(["systemctl", "start", name])
    if rc != 0:
        print("warning: could not start %s (rc=%d)" % (name, rc))


def _modprobe(args):
    import shutil
    import subprocess
    exe = shutil.which("modprobe") or "/sbin/modprobe"
    return subprocess.call([exe] + args)


def _i2c_release():
    """The kernel driver owns 0x5C, so I2C IAP needs it unloaded."""
    _modprobe(["-r", "pipower5"])


def _i2c_reload():
    _modprobe(["pipower5"])


def update_config_file(config, config_path):
    import json
    current = None
    with open(config_path, 'r') as f:
        current = json.load(f)
    for key in config:
        if key in current:
            current[key].update(config[key])
        else:
            current[key] = config[key]
    with open(config_path, 'w') as f:
        json.dump(current, f, indent=4)

# ---------------------------------------------------------------------------
# Parser entries
# ---------------------------------------------------------------------------

_OPTIONS = (
    (('-sp', '--shutdown-percentage'), dict(nargs='?', default='', help='Set shutdown percentage, leave empty to read')),
    (('-bfc', '--battery-full-capacity'), dict(nargs='?', default='', help='Set battery full (design) capacity in mAh, leave empty to read')),
    (('-iv', '--input-voltage'), dict(action='store_true', help='Read input voltage')),
    (('-ic', '--input-current'), dict(action='store_true', help='Read input current')),
    (('-ov', '--output-voltage'), dict(action='store_true', help='Read output voltage')),
    (('-oc', '--output-current'), dict(action='store_true', help='Read output current')),
    (('-bv', '--battery-voltage'), dict(action='store_true', help='Read battery voltage')),
    (('-bc', '--battery-current'), dict(action='store_true', help='Read battery current (positive for both charging and discharging - use -ichg for charging state)')),
    (('-bp', '--battery-percentage'), dict(action='store_true', help='Read battery percentage')),
    (('-bs', '--battery-source'), dict(action='store_true', help='Read battery source')),
    (('-ii', '--is-input-plugged_in'), dict(action='store_true', help='Read is input plugged in')),
    (('-ichg', '--is-charging'), dict(action='store_true', help='Read is charging')),
    (('-do', '--default-on'), dict(action='store_true', help='Read default on')),
    (('-pb', '--power-btn'), dict(action='store_true', help='Read power button')),
    (('-cc', '--charging-current'), dict(action='store_true', help='Max charging current')),
    (('-a', '--all'), dict(action='store_true', help='Show all status')),
    (('-fv', '--firmware'), dict(action='store_true', help='PiPower5 MCU firmware version')),
    (('-dv', '--driver-version'), dict(action='store_true', help='PiPower5 kernel driver version')),
    (('-pfs', '--power-failure-simulation'), dict(nargs='?', default='', help='Power failure simulation (seconds)')),
    (('-seo', '--send-email-on'), dict(nargs='*', default=None, help='Send email on events (space or comma separated; leave empty to read)')),
    (('-set', '--send-email-to'), dict(nargs='?', default='', help='Email recipient address')),
    (('-ss', '--smtp-server'), dict(nargs='?', default='', help='SMTP server')),
    (('-smp', '--smtp-port'), dict(nargs='?', default='', help='SMTP port')),
    (('-se', '--smtp-email'), dict(nargs='?', default='', help='SMTP email')),
    (('-spw', '--smtp-password'), dict(nargs='?', default='', help='SMTP password')),
    (('-ssc', '--smtp-security'), dict(nargs='?', default='', help='SMTP security: none, ssl, tls')),
    (('-bzo', '--buzz-on'), dict(nargs='*', default=None, help='Buzzer event bitmask (e.g. 0x7F), leave empty to read')),
    (('-bzv', '--buzzer-volume'), dict(nargs='?', default='', help='Buzzer volume (0-10), leave empty to read')),
    (('-bzt', '--buzzer-test'), dict(nargs='?', default='', help='Test buzzer: event name or frequency')),
)

_STRING_OPTS = ('shutdown_percentage', 'battery_full_capacity', 'power_failure_simulation',
                'send_email_to', 'smtp_server', 'smtp_port', 'smtp_email',
                'smtp_password', 'smtp_security', 'buzzer_volume', 'buzzer_test')
_NONE_OPTS = ('send_email_on', 'buzz_on')
_FLAG_OPTS = ('input_voltage', 'input_current', 'output_voltage', 'output_current',
              'battery_voltage', 'battery_current', 'battery_percentage',
              'battery_source', 'is_input_plugged_in', 'is_charging', 'default_on',
              'power_btn', 'charging_current', 'all', 'firmware', 'driver_version')


def register(parser):
    """Add the PiPower 5 hardware options to an argparse parser.

    Options the host already defines are left alone, so a host can own its own
    spelling of a shared switch without a conflict.
    """
    for flags, kwargs in _OPTIONS:
        try:
            parser.add_argument(*flags, **kwargs)
        except argparse.ArgumentError:
            pass
    return parser


def foreign_commands():
    """Command names contributed by other installed SunFounder packages."""
    try:
        from pironman5.cli_ext import COMMANDS
    except Exception:
        return []
    return list(COMMANDS)


def run_foreign(command, argv):
    """Run a command owned by another installed package; returns its exit code."""
    from pironman5 import cli_ext as pironman5_cli
    return pironman5_cli.run(command, argv)


def requested(args):
    """True when the command line asked for at least one PiPower 5 option."""
    for name in _STRING_OPTS:
        if getattr(args, name, '') != '':
            return True
    for name in _NONE_OPTS:
        if getattr(args, name, None) is not None:
            return True
    return any(getattr(args, name, False) for name in _FLAG_OPTS)


# ---------------------------------------------------------------------------
# Saving settings
# ---------------------------------------------------------------------------

def sync_to_pironman5_config(patches):
    """If a pironman5 config exists, apply the same patches to it."""
    path = _pm_config_path()
    if not os.path.exists(path):
        return
    try:
        with open(path, 'r') as f:
            pm5 = json.load(f)
        if 'system' not in pm5:
            pm5['system'] = {}
        for k, v in patches.items():
            pm5['system'][k] = v
        with open(path, 'w') as f:
            json.dump(pm5, f, indent=4)
    except Exception as e:
        print(f"  [notice] Could not sync to pironman5 config: {e}")


def save(settings, config_path=None):
    """Write the settings to the PiPower 5 config and mirror them into pironman5's."""
    if not settings:
        return
    path = config_path or USER_CONFIG
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    update_config_file({'system': settings}, path)
    sync_to_pironman5_config(settings)


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def handle(args, board=None, current_config=None, config_path=None):
    """Run the PiPower 5 options that were passed; returns the settings to save.

    Called by the pipower5 CLI itself and by any host CLI that registered us.
    """
    current_config = current_config or {}
    config_path = config_path or USER_CONFIG
    sysconf = current_config.get('system', {}) or {}

    def opt(name, default=''):
        return getattr(args, name, default)

    if not requested(args):
        return {}

    from .pipower5 import PowerSource

    if board is None:
        from .pipower5 import PiPower5
        board = PiPower5()

    new_sys_config = {}

    if opt('shutdown_percentage') != '':
        if opt('shutdown_percentage', None) is None:
            print(f"Shutdown battery percentage: {board.read_shutdown_percentage()}%")
        else:
            if int(opt('shutdown_percentage')) < 10:
                print("Failed, shutdown battery percentage minimal is 10%")
            elif int(opt('shutdown_percentage')) > 100:
                print("Failed, shutdown battery percentage maximal is 100%")
            else:
                board.write_shutdown_percentage(int(opt('shutdown_percentage')))
                new_sys_config['shutdown_percentage'] = int(opt('shutdown_percentage'))
                time.sleep(0.5)
                if board.read_shutdown_percentage() == int(opt('shutdown_percentage')):
                    print(f"Success, shutdown battery percentage: {board.read_shutdown_percentage()}%")

    if opt('battery_full_capacity') != '':
        if opt('battery_full_capacity', None) is None:
            print(f"Battery full capacity: {board.read_battery_full_capacity()} mAh")
        else:
            try:
                capacity = int(opt('battery_full_capacity'))
            except ValueError:
                print("Failed, battery full capacity should be a number (mAh)")
                return new_sys_config
            ok, message = board.write_battery_full_capacity(capacity)
            print(("Success, battery full capacity: " if ok else "Failed, ") + message)

    if opt('input_voltage'):
        print(f"Input voltage: {board.read_input_voltage()} mV")
    if opt('input_current'):
        print(f"Input current: {board.read_input_current()} mA")
    if opt('output_voltage'):
        print(f"Output voltage: {board.read_output_voltage()} mV")
    if opt('output_current'):
        print(f"Output current: {board.read_output_current()} mA")
    if opt('battery_voltage'):
        print(f"Battery voltage: {board.read_battery_voltage()} mV")
    if opt('battery_current'):
        print(f"Battery current: {board.read_battery_current()} mA")
    if opt('battery_percentage'):
        print(f"Battery percentage: {board.read_battery_percentage()} %")
    if opt('battery_source'):
        power_source = board.read_power_source()
        print(f"Power source: {power_source} ({'Battery' if power_source == PowerSource.BATTERY else 'External'})")
    if opt('is_input_plugged_in'):
        print(f"Input plugged in: {board.read_is_input_plugged_in()}")
    if opt('is_charging'):
        print(f"Charging: {board.read_is_charging()}")
    if opt('default_on'):
        print(f"Default on: {'on' if board.read_default_on() else 'off'}")
    if opt('power_btn'):
        button_state = board.read_power_btn()
        print(f"Power button: {int(button_state)} - {button_state.name}")
    if opt('charging_current'):
        print(f"Max charging current: {board.get_max_charge_current()} mA")
    if opt('all'):
        print_all(board)
    if opt('firmware'):
        print(f"PiPower5 MCU firmware version: {board.read_firmware_version()}")
    if opt('driver_version'):
        print(f"PiPower5 kernel driver version: {board.read_driver_version()}")

    if opt('power_failure_simulation') != '':
        test_time = 60
        if opt('power_failure_simulation', None) is not None:
            try:
                test_time = int(opt('power_failure_simulation'))
                test_time = max(10, min(test_time, 600))
            except ValueError:
                pass
        board.power_failure_simulation(test_time)

    if opt('send_email_on', None) is not None:
        if not opt('send_email_on'):
            print(f"Send email on: {sysconf.get('send_email_on')}")
        else:
            _events = [e.strip() for v in opt('send_email_on') for e in str(v).split(',') if e.strip()]
            new_sys_config['send_email_on'] = _events
            print(f"Set Send email on: {_events}")
    if opt('send_email_to') != '':
        if opt('send_email_to', None) is None:
            print(f"Send email to: {sysconf.get('send_email_to')}")
        else:
            new_sys_config['send_email_to'] = opt('send_email_to')
            print(f"Set Send email to: {opt('send_email_to')}")
    if opt('smtp_server') != '':
        if opt('smtp_server', None) is None:
            print(f"SMTP server: {sysconf.get('smtp_server')}")
        else:
            new_sys_config['smtp_server'] = opt('smtp_server')
    if opt('smtp_port') != '':
        if opt('smtp_port', None) is None:
            print(f"SMTP port: {sysconf.get('smtp_port')}")
        else:
            new_sys_config['smtp_port'] = opt('smtp_port')
    if opt('smtp_email') != '':
        if opt('smtp_email', None) is None:
            print(f"SMTP email: {sysconf.get('smtp_email')}")
        else:
            new_sys_config['smtp_email'] = opt('smtp_email')
    if opt('smtp_password') != '':
        if opt('smtp_password', None) is None:
            print("SMTP password: ***")
        else:
            new_sys_config['smtp_password'] = opt('smtp_password')
    if opt('smtp_security') != '':
        if opt('smtp_security', None) is None:
            print(f"SMTP security: {sysconf.get('smtp_security')}")
        else:
            sec = opt('smtp_security').lower()
            if sec not in ['none', 'tls', 'ssl']:
                print("Invalid SMTP security, use: none, tls, ssl")
                return new_sys_config
            new_sys_config['smtp_security'] = sec

    if opt('buzz_on', None) is not None:
        if not opt('buzz_on'):
            mask = board.get_buzz_on()
            events = board._bitmask_to_events(mask)
            print(f"Buzz on: 0x{mask:02X} => {events}")
        else:
            events = [e.strip() for v in opt('buzz_on') for e in str(v).split(',') if e.strip()]
            if len(events) == 1 and (events[0].startswith("0x") or events[0].startswith("0X")):
                mask = events[0]
            else:
                mask = f"0x{board._events_to_bitmask(events):02X}"
            board._write_sysfs("buzz_on", mask)
            new_sys_config['pipower5_buzz_on'] = events
            print(f"Set buzz_on: {mask} => {events}")
    if opt('buzzer_volume') != '':
        if opt('buzzer_volume', None) is None:
            print(f"Buzzer volume: {board.read_buzzer_volume()}")
        else:
            vol = int(opt('buzzer_volume'))
            board.set_buzzer_volume(vol)
            new_sys_config['pipower5_buzzer_volume'] = vol
            print(f"Set buzzer volume: {vol}")
    if opt('buzzer_test') != '':
        if opt('buzzer_test', None) is None:
            try:
                _seq = board._read_sysfs("buzz_seq")
                _names = [ln.split("=")[0].strip() for ln in str(_seq).splitlines() if "=" in ln]
                print("Available events: " + ", ".join(_names))
            except Exception:
                pass
            print("Usage: --buzzer-test <frequency> (e.g. 440) or --buzzer-test <event_name>")
        else:
            val = opt('buzzer_test')
            try:
                freq = int(val)
                board._write_sysfs("buzzer_play", str(freq))
                print(f"Playing {freq}Hz for 5s...")
            except ValueError:
                board._write_sysfs("buzzer_play", val)
                print(f"Playing buzz sequence for event '{val}'...")

    return new_sys_config

def print_all(board):
    """Print the full PiPower 5 status block."""
    from .pipower5 import PowerSource

    data_buffer = board.read_all()
    button_state = board.read_power_btn()
    print(f'''
Input:
    voltage: {data_buffer['input_voltage']} mV
    current: {data_buffer['input_current']} mA
    power: {data_buffer['input_voltage'] * data_buffer['input_current'] * 0.000001:.3f} W
    plugged in: {data_buffer['is_input_plugged_in']}
Output: 
    voltage: {data_buffer['output_voltage']} mV
    current: {data_buffer['output_current']} mA
    power: {data_buffer['output_voltage'] * data_buffer['output_current'] * 0.000001:.3f} W
Battery:
    voltage: {data_buffer['battery_voltage']} mV
    current: {data_buffer['battery_current']} mA
    power: {data_buffer['battery_voltage'] * data_buffer['battery_current'] * 0.000001:.3f} W
    percentage: {data_buffer['battery_percentage']} %
    source: {data_buffer['power_source']} - {'Battery' if data_buffer['power_source'] == PowerSource.BATTERY else 'External'}
    charging: {data_buffer['is_charging']}

Internal:
    power button: {int(button_state)} - {button_state.name}
    max charging current: {board.get_max_charge_current()} mA
    default on: {'on' if board.read_default_on() else 'off'}
    shutdown percentage: {board.read_shutdown_percentage()} %
    battery full capacity: {board.read_battery_full_capacity()} mAh

Versions:
    python:   {__version__}
    driver:   {board.read_driver_version()}
    firmware: {board.read_firmware_version()}
''')

def send_email(event, current_config=None, config_path=None):
    """Send the notification email for one event (udev and the service call this)."""
    current_config = current_config or {}
    config_path = config_path or USER_CONFIG

    cfg = {}
    pm_config = _pm_config_path()
    if os.path.exists(pm_config):
        with open(pm_config, 'r') as f:
            cfg = json.load(f).get('system', {})
        # The CLI config is the fallback for values pironman5 leaves empty
        cli_cfg = current_config.get('system', {})
        for k in ('send_email_to', 'smtp_server', 'smtp_email', 'smtp_password',
                  'smtp_port', 'smtp_security'):
            if not cfg.get(k) and cli_cfg.get(k):
                cfg[k] = cli_cfg[k]
    elif os.path.exists(config_path):
        cfg = current_config.get('system', {})
    else:
        cfg = current_config.get('system', {})

    from .email_sender import EmailSender
    from .pipower5 import PiPower5

    send_email_on = cfg.get('send_email_on', [])
    if send_email_on and event not in send_email_on:
        print(f"Email for '{event}' is disabled in send_email_on config")
        return

    board = PiPower5()
    sender = EmailSender(cfg)
    bat_pct = board.read_battery_percentage()
    bat_cur = board.read_battery_current()
    is_plugged = board.read_is_input_plugged_in()
    is_charging = board.read_is_charging()
    data = {
        'device_name': 'PiPower5',
        'battery_percentage': bat_pct,
        'battery_voltage': f"{board.read_battery_voltage() / 1000:.1f}V",
        'shutdown_percentage': board.read_shutdown_percentage(),
        'battery_current_output': bat_cur,
        'estimated_time': 'N/A',
        'switch_time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'input_status': 'Plugged In' if is_plugged else 'Unplugged',
        'charging_status': 'Charging' if is_charging else ('Not Charging' if is_plugged else 'N/A (on battery)'),
    }
    result = sender.send_preset_email(event, data)
    if result is True:
        print(f"Email sent for: {event}")
    else:
        print(f"Failed to send email: {result}")


EVENTS_USAGE = """Usage: pipower5 send-email <event>
Events: battery_activated low_battery power_disconnected power_restored power_insufficient
        battery_critical_shutdown battery_voltage_critical_shutdown"""


def add_subcommands(subparsers):
    """Register the pipower5-only commands on a host parser that uses subcommands."""
    subparsers.add_parser("info", help="Show all PiPower 5 status")
    subparsers.add_parser("status", help="Show all PiPower 5 status")
    mail = subparsers.add_parser("send-email", help="Send the notification email for one event")
    mail.add_argument("event", nargs="?")
    return subparsers


def run_command(name, argv, current_config=None, config_path=None):
    """Run a pipower5-only command; returns True when it handled the name."""
    if name in ("info", "status"):
        from .pipower5 import PiPower5
        print_all(PiPower5())
        return True
    if name == "send-email":
        if not argv:
            print(EVENTS_USAGE)
            return True
        send_email(argv[0], current_config, config_path)
        return True
    return False