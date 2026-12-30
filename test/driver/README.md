# PiPower5 driver behaviour tests

The official v2.1.7 out-of-tree driver defines the expected user-visible
behaviour.  The in-tree upstream refactor must expose the same sysfs
attributes and keep the stable values/formats identical.

## Offline unit tests

No hardware needed (uses captured original and refactor snapshots):

    python3 -m unittest discover -s test/driver -p 'test_driver_snapshot_contract.py' -v

## On the DUT (Raspberry Pi OS, after driver probe)

    cd ~/pipower5-tests-v2
    PIPOWER5_LIVE_WRITE=1 python3 -m unittest discover -p 'test_*.py' -v

Without `PIPOWER5_LIVE_WRITE=1`, only read-only checks run.  With it,
`shutdown_percentage` and `buzzer_volume` are written and restored.
Capture a new snapshot with `python3 capture_sysfs.py`.

Current recorded DUT result (kernel 6.18.65+rpt-rpi-2712): 16/16 tests pass
for both the original v2.1.7 module and the single-file refactor.

## Standards-only upstream driver (current)

After loading the refactored standards-only driver, run the same discovery; the
legacy snapshot test is skipped if `/sys/class/pipower5` is absent, and the
standard API tests in `test_pipower5_standard_api.py` exercise power_supply,
hwmon (`pipower5` battery and `pipower5_rails` input/output), input and MODULE_VERSION.
