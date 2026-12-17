"""I2C IAP firmware update for PiPower 5.

Ported from sunfounder/pipower5_update_tools so the CLI can update the MCU
firmware from a GitHub release without a separate tool checkout.
"""
import time

GLOBALS = {
    "NAME": "PiPower5",
    "APP_I2C_ADDR": 0x5C,
    "BOOT_I2C_ADDR": 0x5D,
    "APP_VERSION_REG_ADDR": 128,
    "BOOT_VERSION_REG_ADDR": 173,
    "FACTORY_VERSION_REG_ADDR": 176,
    "BOOT_VERSION_REG_ADDR_BOOT": 0,
    "FACTORY_VERSION_REG_ADDR_BOOT": 3,
    "APP_VERSION_REG_ADDR_BOOT": 6,
    "NEW_APP_START": 0x08007800,
    "FIRMWARE_MAX_BYTES": 24 * 1024,
}


class _ConsoleUI:
    """Burn routine draws progress through a tiny UI shim; CLI does not."""

    _height = 0

    def clear_xline(self, *args, **kwargs):
        pass

    def draw(self, *args, **kwargs):
        pass


def _iap():
    try:
        from .iap import Iap
    except ImportError as e:  # smbus2 missing
        raise RuntimeError(
            "firmware update needs python3-smbus2 (sudo apt install python3-smbus2)"
        ) from e
    return Iap(GLOBALS)


def restore_factory(log=print, reset=True):
    """Ask the bootloader to boot the untouched Factory APP again.

    reset=False stops before the MCU reset: firmware below 2.0.13 cuts the
    5V rail when the MCU restarts, so the user power-cycles the board instead.
    """
    iap = _iap()
    if not iap.check_boot_mode():
        try:
            iap.enter_boot_mode()
        except OSError:
            pass
        if not iap.check_boot_mode():
            raise RuntimeError("bootloader is not answering (0x5D); pull BOOT1 low and power-cycle")
    log("board firmware (before): %s" % iap.get_app_verion())
    if not iap.restore_factory_firmware():
        raise RuntimeError("restore factory command was rejected")
    if not reset:
        return True
    # RST_FACTORY only records the boot mode; the MCU still has to be reset,
    # otherwise the board stays in the bootloader.
    time.sleep(0.2)
    iap.boot_reset_device()
    for _ in range(12):
        time.sleep(1)
        ver = iap.get_app_verion()
        if ver and ver != "0.0.0":
            log("board firmware (after): %s (factory APP)" % ver)
            return True
    log("board firmware (after): no answer yet")
    return True


def reset_board(log=print):
    """Reset the MCU through the app command (fast power-hold test)."""
    iap = _iap()
    log("board firmware (before reset): %s" % iap.get_app_verion())
    if not iap.app_reset_device():
        raise RuntimeError("reset command was rejected (0x5C did not answer)")
    return True


def boot_mode_ready():
    """True when the bootloader answers on 0x5D (recovery is possible)."""
    try:
        iap = _iap()
        return bool(iap.check_boot_mode())
    except Exception:
        return False


def app_version():
    from .iap import Iap, IAP_DATA_LEN  # noqa: F401  (proves smbus2 present)
    return Iap(GLOBALS).get_app_verion()


def boot_version():
    from .iap import Iap
    return Iap(GLOBALS).get_boot_verion()


def flash_file(path, log=print, progress=None, erase_progress=None, reset=True):
    """Erase + write + verify the New APP partition, then reset the device.

    reset=False stops after the verify: the MCU stays in the bootloader and the
    new image starts when the user power-cycles the board.
    """
    from .iap import IAP_OK, IAP_DATA_LEN

    with open(path, "rb") as f:
        data = list(f.read())

    if not data:
        raise RuntimeError("empty firmware file")
    if len(data) > GLOBALS["FIRMWARE_MAX_BYTES"]:
        raise RuntimeError(
            "firmware is %d bytes, New APP partition is %d"
            % (len(data), GLOBALS["FIRMWARE_MAX_BYTES"])
        )

    while len(data) % 4:
        data.append(0xFF)

    iap = _iap()
    before = iap.get_app_verion()

    # The board may already sit in upgrade mode after an interrupted run; only
    # ask the app to jump when the bootloader does not answer on 0x5D.
    boot_ready = iap.check_boot_mode()
    if not boot_ready:
        try:
            iap.enter_boot_mode()
        except OSError:
            pass
        boot_ready = iap.check_boot_mode()
    if not boot_ready:
        raise RuntimeError("could not enter IAP boot mode (0x5D did not answer)")

    if not iap.earse_flash(len(data), progress=erase_progress):
        raise RuntimeError("erase failed")

    total = len(data)
    for offset in range(0, total, IAP_DATA_LEN):
        chunk = data[offset:offset + IAP_DATA_LEN]
        status = iap.burn_data(_ConsoleUI(), chunk, offset)
        if status != IAP_OK:
            raise RuntimeError("write failed at offset %d (status 0x%02X)" % (offset, status))
        if progress:
            progress(offset + len(chunk), total)

    if not iap.verify_data(data):
        raise RuntimeError("verify failed")

    if not reset:
        return None

    iap.boot_reset_device()
    # Wait until the reset has taken effect and the new app answers. A reset
    # from boot mode can take several seconds, so poll for up to 30 s.
    version = None
    for _ in range(30):
        time.sleep(1)
        version = iap.get_app_verion()
        if version and version != "0.0.0" and (before is None or version != before):
            break
    return version
