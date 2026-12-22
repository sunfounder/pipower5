# PiPower5 Development Guide

## Architecture

```
Kernel Driver (pipower5.ko)
  └── /sys/class/pipower5/pipower5/   sysfs interface
      ├── battery_voltage, battery_current, ...
      ├── battery_full_capacity (RW, mAh — set for larger packs)
      ├── buzz_on, buzzer_volume, buzzer_play
      ├── power_failure_test, estimated_runtime
      └── shutdown_percentage, shutdown_request

Python Library (pipower5/)
  ├── pipower5.py      PiPower5 class — sysfs read/write
  ├── cli_ext.py       shared CLI option surface (imported by pironman5 CLI too)
  ├── device.py        Driver detection, doctor, uninstall
  ├── email_sender.py  SMTP email sending
  └── __init__.py      CLI entry point (pipower5 command)

pm_auto Addon (PiPower5Addon, lives in the pm_auto repo)
  └── bridges driver sysfs to the pironman5/pm_auto event bus
```

## Branches / version

- `v2` — active line (2.1.x). Fixes go there. `main` is the legacy line (1.x).
- Version: `pipower5/version.py`.
- `pipower5` CLI is split: `pipower5/__init__.py` (standalone CLI + config) and
  `pipower5/cli_ext.py` (option definitions + handle/save, also imported by pironman5 CLI).

## Install — PiPower 5 users see PiPower 5 (one shared codebase)

- **The PiPower 5 installer is in this repo: `install.sh`** (merged to v2, PR #20 / 44e5f78).

```bash
curl -sSL https://raw.githubusercontent.com/sunfounder/pipower5/v2/install.sh | sudo bash
```

- The wrapper forwards to the pironman5 installer with `--variant pipower5` and the requested
  branches (`--pironman5-branch`, default v1; `--pipower5-branch`, default v2; `--cn` passes
  through). It produces the **PiPower 5 persona**: `APP_NAME=pipower5` → `/opt/pipower5`,
  `pipower5.service`, the `pipower5` command, PiPower 5 dashboard.
- There is ONLY ONE software stack (the pironman5 repo); PiPower 5 is the hidden `pipower5`
  variant of it, not a fork. Keep it that way — do not copy code into this repo to "hide"
  Pironman 5; use the persona (`SF_APP_NAME` / `SF_APP_HOME`, `pironman5/_constants.py`).
- Do not tell PiPower 5 users to run `pironman5/install.sh --pipower5` — that is the plugin
  path on an existing Pironman 5 chassis (/opt/pironman5). Never use `--variant ultra` for
  a PiPower 5 install.
- Host-app aware config path: `_pm_config_path()` in `cli_ext.py` → SF_APP_HOME/config.json,
  else /opt/pipower5/config.json (standalone persona), else /opt/pironman5/config.json (plugin).

## Config sync contract (pipower5 CLI ↔ pironman5 dashboard)

Spec: pironman5 `docs/superpowers/specs/2026-12-22-config-sync-design.md`.

- `/opt/pironman5/config.json` is the single source of truth whenever pironman5 is installed.
- `pipower5/__init__.py` main(): when `/opt/pironman5/config.json` exists, its `system` values
  override the CLI's own `~/.config/pipower5/config.json` unconditionally (previously only when
  the local value was missing or default → a stale CLI value shadowed the dashboard).
- CLI writes: `cli_ext.save()` writes the pipower5 config and mirrors the patch into
  `/opt/pironman5/config.json` (`sync_to_pironman5_config`).
- pironman5 watches the mtime of `/opt/pironman5/config.json` every second in its start loop and
  reloads it (`Pironman5.reload_config_if_changed()` → update_config). Do not remove this
  watcher; without it CLI changes never reach the dashboard, and a later web write can revert
  what the CLI just set.
- Standalone PiPower 5 (no pironman5 config): CLI keeps using its own file only.

## Testing

On test devices after deploy:
```bash
pipower5 doctor          # Verify driver loaded
pipower5 -a              # Check all sensors
pipower5 send-email test # Test email
cat /sys/class/pipower5/pipower5/buzz_on  # Check buzzer config
sudo pipower5 -sp 30     # change setting; dashboard must show 30% after ~1 s without restart
```
