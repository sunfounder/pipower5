import sys
from .version import __version__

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
            "update again. (Use 'firmware recover' for emergency flashing.)")
    from .pipower5 import PiPower5
    board = PiPower5()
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


def _firmware_cli(argv):
    """pipower5 firmware version|list|update [version] [--file path]"""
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

    if args.cmd == "version":
        _i2c_release()
        try:
            print("app firmware: %s" % app_version())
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
        from .iap import reset_board
        _i2c_release()
        try:
            reset_board(log=_log_clear)
        finally:
            _i2c_reload()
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
            restore_factory(log=print)
        except Exception as e:
            print("restore factory failed: %s" % e)
            raise SystemExit(1)
        finally:
            _i2c_reload()
            if service:
                _firmware_service("start")
        return

    if args.cmd == "recover":
        from .iap import boot_mode_ready, flash_file
        if not args.file or not os.path.exists(args.file):
            raise SystemExit("pass --file <bin> for recovery")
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
            if service:
                _firmware_service("start")
        return

    version = args.version_flag or args.version

    from .pipower5 import PiPower5
    current = "unknown"
    try:
        current = PiPower5._read_sysfs("firmware_version")
    except Exception:
        pass

    if args.file:
        if not os.path.exists(args.file):
            raise SystemExit("file not found: %s" % args.file)
        path, target, size = args.file, "(local file)", os.path.getsize(args.file)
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
        current = "unknown (board is in boot mode)"

    print("")
    print("Current firmware : %s" % current)
    print("Target firmware  : %s%s" % (target, " (%d bytes)" % size if size else ""))
    print("")
    print("This will:")
    print("  1. %s" % ("use the local firmware file" if args.file else "download the firmware"))
    print("  2. stop pipower5.service (dashboard and monitoring pause)")
    print("  3. erase/write the New APP partition over I2C, then verify (about 30 s)")
    print("  4. reset the MCU and restart the service")
    print("Keep the USB-C input connected during the whole update.")
    if not args.yes:
        answer = input("Continue? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            raise SystemExit("aborted")

    from .iap import boot_mode_ready
    _check_update_conditions()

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

    from .iap import boot_mode_ready
    enabled = [n for n in ("pipower5.service", "pironman5.service")
               if _service_enabled(n)]
    service = _firmware_service("stop")
    _i2c_release()
    ok = False
    try:
        for attempt in range(2):
            try:
                version = flash_file(path, log=_log_clear, progress=bar("install"))
                sys.stdout.write("\n")
                sys.stdout.flush()
                if version:
                    print("firmware updated: %s -> %s" % (current, version))
                else:
                    print("firmware written, but the new version was not read back; "
                          "run 'sudo pipower5 firmware version' in a few seconds")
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
                          "the I2C wiring before recovering")
                break
    finally:
        _i2c_reload()
        if service:
            _firmware_service("start")
        elif enabled:
            for name in enabled:
                _firmware_service("start")

    if not ok:
        print("")
        print("Recovery:")
        if boot_mode_ready():
            print("  run on the Pi: sudo pipower5 firmware factory")
        else:
            print("  1. pull BOOT1 (PA9) low and power-cycle the board")
            print("  2. run on the Pi: sudo pipower5 firmware factory")
        raise SystemExit(1)


def _service_enabled(name):
    import subprocess
    return subprocess.call(["systemctl", "is-enabled", "--quiet", name]) == 0


def _firmware_service(action):
    import subprocess
    for name in ("pipower5.service", "pironman5.service"):
        if subprocess.call(["systemctl", "is-active", "--quiet", name]) == 0:
            rc = subprocess.call(["systemctl", action, name])
            if rc != 0:
                print("warning: could not %s %s (rc=%d)" % (action, name, rc))
            return name
    return None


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

def main():
    import sys as _sys
    if len(_sys.argv) >= 2 and _sys.argv[1] == "firmware":
        return _firmware_cli(_sys.argv[2:] or ["-h"])

    import time
    import argparse

    from .version import __version__
    from .pipower5 import PiPower5, Event, PowerSource

    from importlib.resources import files as resource_files
    import json
    import sys
    import os

    SYSTEM_DEFAULT_CONFIG = {
        "enable_history": True,
        "debug_level": "INFO",
        "data_interval": 1,
        "database_retention_days": 30,
        "temperature_unit": "C",
        "power-failure-simulation": True,
        "shutdown_percentage": 10,
        "send_email_on": [
            "battery_activated",
            "low_battery",
            "power_disconnected",
            "power_restored",
            "power_insufficient",
            "battery_critical_shutdown",
            "battery_voltage_critical_shutdown",
        ],
        "pipower5_buzzer_volume": 5,
        "pipower5_buzz_on": [
            "battery_activated",
            "low_battery",
            "power_disconnected",
            "power_restored",
            "power_insufficient",
            "battery_critical_shutdown",
            "battery_voltage_critical_shutdown",
        ],
        "pipower5_buzz_sequence": {
            "battery_activated": "A4,50:p,100:B4,50",
            "low_battery": "A4,50:p,100:A4,50",
            "power_disconnected": "D5,50:p,100:G4,50",
            "power_restored": "G4,50:p,100:D5,50",
            "power_insufficient": "B4,50:p,100:B4,50:p,100:B4,100",
            "battery_critical_shutdown": "C6,50:p,60:C6,50:p,60:C6,100",
            "battery_voltage_critical_shutdown": "C6,50:p,60:C6,50:p,60:C6,100:p,60:C6,100",
        },
        "send_email_to": "",
        "smtp_email": "",
        "smtp_password": "",
        "smtp_server": "",
        "smtp_port": 465,
        "smtp_security": "ssl",
    }

    TRUE_LIST = ['true', 'True', 'TRUE', '1', 'on', 'On', 'ON']
    FALSE_LIST = ['false', 'False', 'FALSE', '0', 'off', 'Off', 'OFF']
    AVAILABLE_EVENTS = [i.value for i in Event]

    __package_name__ = __name__.split('.')[0]
    _TEMPLATE_CONFIG = str(resource_files(__package_name__).joinpath('config.json'))
    _USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "pipower5")
    _USER_CONFIG = os.path.join(_USER_CONFIG_DIR, "config.json")
    PIP_PATH = "/opt/pipower5/venv/bin/pip"

    current_config = None
    debug_level = 'INFO'
    new_sys_config = {}
    new_peripheral_config = {}

    parser = argparse.ArgumentParser(prog='pipower5', description='PiPower 5')
    parser.add_argument("command",
                        choices=["doctor", "uninstall", "info", "status", "send-email", "firmware"],
                        nargs="?",
                        help="Command")
    parser.add_argument("--fix", action="store_true", help="Attempt auto-repair (with doctor)")
    parser.add_argument("-v", "--version", action="store_true", help="Show Python package version")
    parser.add_argument("-c", "--config", action="store_true", help="Show config")
    parser.add_argument("-drd", "--database-retention-days", nargs='?', default='', help="Database retention days")
    parser.add_argument("-dl", "--debug-level", nargs='?', default='', choices=['debug', 'info', 'warning', 'error', 'critical'], help="Debug level")
    parser.add_argument("-rd", "--remove-dashboard", action="store_true", help="Remove dashboard")
    parser.add_argument("-cp", "--config-path", nargs='?', default='', help="Config path")

    parser.add_argument('-sp', '--shutdown-percentage', nargs='?', default='', help='Set shutdown percentage, leave empty to read')
    parser.add_argument('-bfc', '--battery-full-capacity', nargs='?', default='', help='Set battery full (design) capacity in mAh, leave empty to read')
    parser.add_argument('-iv', '--input-voltage', action='store_true', help='Read input voltage')
    parser.add_argument('-ic', '--input-current', action='store_true', help='Read input current')
    parser.add_argument('-ov', '--output-voltage', action='store_true', help='Read output voltage')
    parser.add_argument('-oc', '--output-current', action='store_true', help='Read output current')
    parser.add_argument('-bv', '--battery-voltage', action='store_true', help='Read battery voltage')
    parser.add_argument('-bc', '--battery-current', action='store_true', help='Read battery current (positive for both charging and discharging - use -ichg for charging state)')
    parser.add_argument('-bp', '--battery-percentage', action='store_true', help='Read battery percentage')
    parser.add_argument('-bs', '--battery-source', action='store_true', help='Read battery source')
    parser.add_argument('-ii', '--is-input-plugged_in', action='store_true', help='Read is input plugged in')
    parser.add_argument('-ichg', '--is-charging', action='store_true', help='Read is charging')
    parser.add_argument('-do', '--default-on', action='store_true', help='Read default on')
    parser.add_argument('-pb', '--power-btn', action='store_true', help='Read power button')
    parser.add_argument('-cc', '--charging-current', action='store_true', help='Max charging current')
    parser.add_argument('-a', '--all', action='store_true', help='Show all status')
    parser.add_argument('-fv', '--firmware', action='store_true', help='PiPower5 MCU firmware version')
    parser.add_argument('-dv', '--driver-version', action='store_true', help='PiPower5 kernel driver version')
    parser.add_argument('-pfs', '--power-failure-simulation', nargs='?', default='', help='Power failure simulation (seconds)')
    parser.add_argument("-seo", '--send-email-on', nargs='*', default=None, help="Send email on events (space or comma separated; leave empty to read)")
    parser.add_argument("-set", '--send-email-to', nargs='?', default='', help="Email recipient address")
    parser.add_argument("-ss", '--smtp-server', nargs='?', default='', help="SMTP server")
    parser.add_argument("-smp", '--smtp-port', nargs='?', default='', help="SMTP port")
    parser.add_argument("-se", '--smtp-email', nargs='?', default='', help="SMTP email")
    parser.add_argument("-spw", '--smtp-password', nargs='?', default='', help="SMTP password")
    parser.add_argument("-ssc", '--smtp-security', nargs='?', default='', help="SMTP security: none, ssl, tls")
    parser.add_argument("-bzo", '--buzz-on', nargs='*', default=None, help='Buzzer event bitmask (e.g. 0x7F), leave empty to read')
    parser.add_argument("-bzv", '--buzzer-volume', nargs='?', default='', help='Buzzer volume (0-10), leave empty to read')
    parser.add_argument("-bzt", '--buzzer-test', nargs='?', default='', help='Test buzzer: event name or frequency')

    parser.add_argument("-u", "--temperature-unit", choices=["C", "F"], nargs='?', default='', help="Temperature unit")

    args, extra = parser.parse_known_args()

    if not len(sys.argv) > 1:
        parser.print_help()
        quit()

    # ── Commands that don't need hardware ──
    if args.command == "doctor":
        from .device import doctor
        doctor(fix=args.fix)
        quit()

    if args.command == "uninstall":
        from .device import uninstall
        uninstall()
        quit()

    if args.version:
        print(__version__)
        quit()

    current_config = {
        "system": SYSTEM_DEFAULT_CONFIG,
    }

    # Determine config path: --config-path override > ~/.config/pipower5/config.json
    config_path = _USER_CONFIG
    if args.config_path != '':
        if args.config_path == None:
            print(f"Config path: {config_path}")
        else:
            config_path = args.config_path

    # Ensure config directory exists
    config_dir = os.path.dirname(config_path)
    if config_dir and not os.path.isdir(config_dir):
        os.makedirs(config_dir, exist_ok=True)

    # Read config: user config > template (migrate from old location if needed)
    if os.path.exists(config_path):
        with open(config_path, 'r') as f:
            current_config = json.load(f)
    elif os.path.exists(_TEMPLATE_CONFIG) and _TEMPLATE_CONFIG != config_path:
        # Copy from package template
        import shutil
        shutil.copy(_TEMPLATE_CONFIG, config_path)
        with open(config_path, 'r') as f:
            current_config = json.load(f)
    else:
        current_config = {'system': SYSTEM_DEFAULT_CONFIG,}
        with open(config_path, 'w') as f:
            json.dump(current_config, f, indent=4)
        

    # Merge pironman5 config if running under pironman5
    pironman5_config = "/opt/pironman5/config.json"
    if os.path.exists(pironman5_config):
        try:
            with open(pironman5_config, 'r') as f:
                pm5 = json.load(f)
            pm5_sys = pm5.get('system', pm5)
            for k, v in pm5_sys.items():
                if k not in current_config['system'] or current_config['system'][k] == SYSTEM_DEFAULT_CONFIG.get(k):
                    current_config['system'][k] = v
        except Exception:
            pass

    if args.config:
        print(json.dumps(current_config, indent=4))
        quit()

    # get or set debug level
    # ----------------------------------------
    if args.debug_level != '':
        if args.debug_level == None:
            print(f"Debug level: {current_config['system']['debug_level']}")
        else:
            if args.debug_level.lower() not in ['debug', 'info', 'warning', 'error', 'critical']:
                print(f"Invalid debug level, it should be one of: debug, info, warning, error, critical")
                quit()
            else:
                debug_level = args.debug_level.upper()
                new_sys_config['debug_level'] = debug_level
                print(f"Set debug level: {debug_level}")

    # Set database retention days
    # ----------------------------------------
    if args.database_retention_days != '':
        if args.database_retention_days == None:
            print(f"Database retention days: {current_config['system']['database_retention_days']}")
        else:
            try:
                database_retention_days = int(args.database_retention_days)
                new_sys_config['database_retention_days'] = database_retention_days
                print(f"Set database retention days: {database_retention_days}")
            except ValueError:
                print(f"Invalid value for database retention days, it should be a number")
                quit()

    pipower5 = PiPower5()

    if args.command in ("info", "status"):
        args.all = True  # alias for -a

    if args.command == "send-email":
        if len(extra) < 1:
            print("Usage: pipower5 send-email <event>")
            print("Events: battery_activated low_battery power_disconnected power_restored power_insufficient")
            print("        battery_critical_shutdown battery_voltage_critical_shutdown")
            quit()
        event = extra[0]

        # Load config: merge pironman5 + pipower5 CLI (pironman5 takes priority for non-empty values)
        pironman5_config = "/opt/pironman5/config.json"
        if os.path.exists(pironman5_config):
            with open(pironman5_config, 'r') as f:
                cfg = json.load(f).get('system', {})
            # Merge CLI config as fallback for empty/missing values
            if os.path.exists(config_path):
                cli_cfg = current_config.get('system', {})
                for k in ('send_email_to', 'smtp_server', 'smtp_email', 'smtp_password', 'smtp_port', 'smtp_security'):
                    if not cfg.get(k) and cli_cfg.get(k):
                        cfg[k] = cli_cfg[k]
        elif os.path.exists(config_path):
            cfg = current_config.get('system', {})
        else:
            cfg = SYSTEM_DEFAULT_CONFIG

        from .email_sender import EmailSender

        # Check if this event is enabled in send_email_on
        send_email_on = cfg.get('send_email_on', [])
        if send_email_on and event not in send_email_on:
            print(f"Email for '{event}' is disabled in send_email_on config")
            quit()

        sender = EmailSender(cfg)
        bat_pct = pipower5.read_battery_percentage()
        bat_cur = pipower5.read_battery_current()
        is_plugged = pipower5.read_is_input_plugged_in()
        is_charging = pipower5.read_is_charging()
        data = {
            'device_name': 'PiPower5',
            'battery_percentage': bat_pct,
            'battery_voltage': f"{pipower5.read_battery_voltage() / 1000:.1f}V",
            'shutdown_percentage': pipower5.read_shutdown_percentage(),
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
        quit()

    if args.remove_dashboard:
        import os
        print("Remove Dashboard")
        os.system(f'{PIP_PATH} uninstall pm_dashboard -y')
        while True:
            yesno = input("Do you want to uninstall influxdb? (y/n) ")
            if yesno.lower() == 'y':
                os.system(f'apt-get purge influxdb -y')
                break
            elif yesno.lower() == 'n':
                break
            else:
                print("Invalid input, please enter y or n")
        print("Dashboard removed, restart pipower5 to apply changes: sudo systemctl restart pipower5.service")
        quit()

    if args.temperature_unit != '':
        if args.temperature_unit == None:
            print(f"Temperature unit: {current_config['system']['temperature_unit']}")
        else:
            if args.temperature_unit not in ['C', 'F']:
                print(f"Invalid value for Temperature unit, it should be C or F")
                quit()
            new_sys_config['temperature_unit'] = args.temperature_unit
            print(f"Set Temperature unit: {args.temperature_unit}")

    if args.shutdown_percentage != '':
        if args.shutdown_percentage == None:
            print(f"Shutdown battery percentage: {pipower5.read_shutdown_percentage()}%")
        else:
            if int(args.shutdown_percentage) < 10:
                print("Failed, shutdown battery percentage minimal is 10%")
            elif int(args.shutdown_percentage) > 100:
                print("Failed, shutdown battery percentage maximal is 100%")
            else:
                pipower5.write_shutdown_percentage(int(args.shutdown_percentage))
                new_sys_config['shutdown_percentage'] = int(args.shutdown_percentage)
                time.sleep(0.5)
                if pipower5.read_shutdown_percentage() == int(args.shutdown_percentage):
                    print(f"Success, shutdown battery percentage: {pipower5.read_shutdown_percentage()}%")
    
    if args.battery_full_capacity != '':
        if args.battery_full_capacity == None:
            print(f"Battery full capacity: {pipower5.read_battery_full_capacity()} mAh")
        else:
            try:
                capacity = int(args.battery_full_capacity)
            except ValueError:
                print("Failed, battery full capacity should be a number (mAh)")
                quit()
            ok, message = pipower5.write_battery_full_capacity(capacity)
            print(("Success, battery full capacity: " if ok else "Failed, ") + message)

    if args.input_voltage:
        print(f"Input voltage: {pipower5.read_input_voltage()} mV")
    if args.input_current:
        print(f"Input current: {pipower5.read_input_current()} mA")
    if args.output_voltage:
        print(f"Output voltage: {pipower5.read_output_voltage()} mV")
    if args.output_current:
        print(f"Output current: {pipower5.read_output_current()} mA")
    if args.battery_voltage:
        print(f"Battery voltage: {pipower5.read_battery_voltage()} mV")
    if args.battery_current:
        print(f"Battery current: {pipower5.read_battery_current()} mA")
    if args.battery_percentage:
        print(f"Battery percentage: {pipower5.read_battery_percentage()} %")
    if args.battery_source:
        power_source = pipower5.read_power_source()
        print(f"Power source: {power_source} ({'Battery' if power_source == PowerSource.BATTERY else 'External'})")
    if args.is_input_plugged_in:
        print(f"Input plugged in: {pipower5.read_is_input_plugged_in()}")
    if args.is_charging:
        print(f"Charging: {pipower5.read_is_charging()}")
    if args.default_on:
        print(f"Default on: {'on' if pipower5.read_default_on() else 'off'}")
    if args.power_btn:
        button_state = pipower5.read_power_btn()
        print(f"Power button: {int(button_state)} - {button_state.name}")
    if args.charging_current:
        print(f"Max charging current: {pipower5.get_max_charge_current()} mA")
    if args.all:
        data_buffer = pipower5.read_all()
        #
        button_state = pipower5.read_power_btn()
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
    max charging current: {pipower5.get_max_charge_current()} mA
    default on: {'on' if pipower5.read_default_on() else 'off'}
    shutdown percentage: {pipower5.read_shutdown_percentage()} %
    battery full capacity: {pipower5.read_battery_full_capacity()} mAh

Versions:
    python:   {__version__}
    driver:   {pipower5.read_driver_version()}
    firmware: {pipower5.read_firmware_version()}
''')
    if args.firmware:
        print(f"PiPower5 MCU firmware version: {pipower5.read_firmware_version()}")
    if args.driver_version:
        print(f"PiPower5 kernel driver version: {pipower5.read_driver_version()}")

    # power failure simulation
    if args.power_failure_simulation != '':
        test_time = 60
        if args.power_failure_simulation != None:
            try:
                test_time = int(args.power_failure_simulation)
                test_time = max(10, min(test_time, 600))
            except ValueError:
                pass
        pipower5.power_failure_simulation(test_time)
    # send email config
    if args.send_email_on is not None:
        if not args.send_email_on:
            print(f"Send email on: {current_config['system']['send_email_on']}")
        else:
            import json as _json
            _events = [e.strip() for v in args.send_email_on for e in str(v).split(',') if e.strip()]
            email_cfg = _json.loads(_json.dumps(current_config['system']))
            email_cfg['send_email_on'] = _events
            new_sys_config['send_email_on'] = _events
            print(f"Set Send email on: {_events}")
    if args.send_email_to != '':
        if args.send_email_to == None:
            print(f"Send email to: {current_config['system']['send_email_to']}")
        else:
            new_sys_config['send_email_to'] = args.send_email_to
            print(f"Set Send email to: {args.send_email_to}")
    if args.smtp_server != '':
        if args.smtp_server == None:
            print(f"SMTP server: {current_config['system']['smtp_server']}")
        else:
            new_sys_config['smtp_server'] = args.smtp_server
    if args.smtp_port != '':
        if args.smtp_port == None:
            print(f"SMTP port: {current_config['system']['smtp_port']}")
        else:
            new_sys_config['smtp_port'] = args.smtp_port
    if args.smtp_email != '':
        if args.smtp_email == None:
            print(f"SMTP email: {current_config['system']['smtp_email']}")
        else:
            new_sys_config['smtp_email'] = args.smtp_email
    if args.smtp_password != '':
        if args.smtp_password == None:
            print("SMTP password: ***")
        else:
            new_sys_config['smtp_password'] = args.smtp_password
    if args.smtp_security != '':
        if args.smtp_security == None:
            print(f"SMTP security: {current_config['system']['smtp_security']}")
        else:
            sec = args.smtp_security.lower()
            if sec not in ['none', 'tls', 'ssl']:
                print("Invalid SMTP security, use: none, tls, ssl")
                quit()
            new_sys_config['smtp_security'] = sec
    # buzzer
    if args.buzz_on is not None:
        if not args.buzz_on:
            mask = pipower5.get_buzz_on()
            events = pipower5._bitmask_to_events(mask)
            print(f"Buzz on: 0x{mask:02X} => {events}")
        else:
            # Accept space/comma separated event names or a hex bitmask
            events = [e.strip() for v in args.buzz_on for e in str(v).split(',') if e.strip()]
            if len(events) == 1 and (events[0].startswith("0x") or events[0].startswith("0X")):
                mask = events[0]
            else:
                mask = f"0x{pipower5._events_to_bitmask(events):02X}"
            pipower5._write_sysfs("buzz_on", mask)
            new_sys_config['pipower5_buzz_on'] = events
            print(f"Set buzz_on: {mask} => {events}")
    if args.buzzer_volume != '':
        if args.buzzer_volume == None:
            print(f"Buzzer volume: {pipower5.read_buzzer_volume()}")
        else:
            vol = int(args.buzzer_volume)
            pipower5.set_buzzer_volume(vol)
            new_sys_config['pipower5_buzzer_volume'] = vol
            print(f"Set buzzer volume: {vol}")
    if args.buzzer_test != '':
        if args.buzzer_test == None:
            try:
                _seq = pipower5._read_sysfs("buzz_seq")
                _names = [ln.split("=")[0].strip() for ln in str(_seq).splitlines() if "=" in ln]
                print("Available events: " + ", ".join(_names))
            except Exception:
                pass
            print("Usage: --buzzer-test <frequency> (e.g. 440) or --buzzer-test <event_name>")
        else:
            from .device import DEVICE_PATH as _DP
            val = args.buzzer_test
            try:
                freq = int(val)
                pipower5._write_sysfs("buzzer_play", str(freq))
                print(f"Playing {freq}Hz for 5s...")
            except ValueError:
                # The kernel driver also accepts an event name on buzzer_play (see the
                # buzz_seq sysfs); pass it straight through so the sequence plays.
                pipower5._write_sysfs("buzzer_play", val)
                print(f"Playing buzz sequence for event '{val}'...")

    # ── Also sync to pironman5 config if running under pironman5 ──────
    def _sync_to_pironman5_config(patches):
        """If pironman5 config exists, apply the same patches to it."""
        pironman5_config = "/opt/pironman5/config.json"
        if not os.path.exists(pironman5_config):
            return
        try:
            with open(pironman5_config, 'r') as f:
                pm5 = json.load(f)
            if 'system' not in pm5:
                pm5['system'] = {}
            for k, v in patches.items():
                pm5['system'][k] = v
            with open(pironman5_config, 'w') as f:
                json.dump(pm5, f, indent=4)
        except Exception as e:
            print(f"  [notice] Could not sync to pironman5 config: {e}")

    if len(new_sys_config) > 0 or len(new_peripheral_config) > 0:
        new_config = {
            'system': new_sys_config,
            'peripherals': new_peripheral_config
        }

        update_config_file(new_config, config_path)
        _sync_to_pironman5_config(new_sys_config)
