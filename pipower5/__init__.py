import sys

from .version import __version__
from .cli_ext import firmware_cli as _firmware_cli
from .cli_ext import foreign_commands
from .cli_ext import run_command
from .cli_ext import run_foreign
from .cli_ext import handle as handle_hardware
from .cli_ext import register as register_hardware_options
from .cli_ext import save as save_hardware_settings
from .cli_ext import sync_to_pironman5_config
from .cli_ext import update_config_file
from .cli_ext import _pm_config_path


def main():
    import sys as _sys
    if len(_sys.argv) >= 2 and _sys.argv[1] == "firmware":
        try:
            return _firmware_cli(_sys.argv[2:] or ["-h"])
        except KeyboardInterrupt:
            return 130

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
    # Own commands, the service pair, and whatever other installed packages add
    OWN_COMMANDS = ["doctor", "uninstall", "info", "status", "send-email", "firmware"]
    SERVICE_COMMANDS = ["start", "stop"]
    FOREIGN_COMMANDS = [c for c in foreign_commands() if c not in OWN_COMMANDS]
    COMMANDS = (OWN_COMMANDS
                + [c for c in SERVICE_COMMANDS if c not in FOREIGN_COMMANDS]
                + FOREIGN_COMMANDS)

    parser = argparse.ArgumentParser(prog='pipower5', description='PiPower 5')
    parser.add_argument("command",
                        choices=COMMANDS,
                        nargs="?",
                        help="Command")
    parser.add_argument("--fix", action="store_true", help="Attempt auto-repair (with doctor)")
    parser.add_argument("-v", "--version", action="store_true", help="Show Python package version")
    parser.add_argument("-c", "--config", action="store_true", help="Show config")
    parser.add_argument("-drd", "--database-retention-days", nargs='?', default='', help="Database retention days")
    parser.add_argument("-dl", "--debug-level", nargs='?', default='', choices=['debug', 'info', 'warning', 'error', 'critical'], help="Debug level")
    parser.add_argument("-rd", "--remove-dashboard", action="store_true", help="Remove dashboard")
    parser.add_argument("-cp", "--config-path", nargs='?', default='', help="Config path")
    parser.add_argument("-u", "--temperature-unit", choices=["C", "F"], nargs='?', default='', help="Temperature unit")

    register_hardware_options(parser)


    args, extra = parser.parse_known_args()

    if not len(sys.argv) > 1:
        parser.print_help()
        quit()

    # ── Commands owned by another installed package ──
    if args.command in FOREIGN_COMMANDS:
        try:
            return run_foreign(args.command, sys.argv[2:])
        except ImportError as e:
            print("The Pironman 5 commands are not usable here (%s)." % e)
            print("Reinstall the web service: sudo /opt/pipower5/venv/bin/pip "
                  "install --upgrade pironman5")
            return 1

    if args.command in SERVICE_COMMANDS:
        print("PiPower 5 has no background service of its own.")
        print("The dashboard and monitoring run in the Pironman 5 web service; "
              "install it to use 'pipower5 %s':" % args.command)
        print("  sudo /opt/pipower5/venv/bin/pip install pironman5")
        return 0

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
    pironman5_config = _pm_config_path()
    if os.path.exists(pironman5_config):
        try:
            with open(pironman5_config, 'r') as f:
                pm5 = json.load(f)
            pm5_sys = pm5.get('system', pm5)
            # When pironman5 is installed it owns the settings: always take its
            # values so changes made on the dashboard are visible here too.
            for k, v in pm5_sys.items():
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

    if args.command in ("info", "status"):
        args.all = True  # alias for -a

    if args.command == "send-email":
        run_command("send-email", extra, current_config, config_path)
        quit()

    pipower5 = PiPower5()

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
    new_sys_config.update(handle_hardware(args, pipower5, current_config, config_path))
    save_hardware_settings(new_sys_config, config_path)

