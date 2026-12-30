"""Userspace PiPower5 battery discharge test.

The board MCU can cut VBUS on request while the Pi runs from the battery.
The original driver ran the whole test in a delayed work; this module owns
the same state machine in userspace on top of the standard power_supply,
hwmon and the single vbus_enable device-specific control.

The test always restores VBUS in a finally block.  Delete the lock file
(blackout_simulation.lock) to cancel a running test early.
"""

import json
import os
import time


MIN_TEST_SECONDS = 10
MAX_TEST_SECONDS = 600
DEFAULT_OUT_DIR = "/opt/pipower5"


class PowerFailureCancelled(Exception):
    pass


class PowerFailureTest:
    """Run one simulated power failure and return the legacy result fields."""

    def __init__(self, board, out_dir=None, sleep=time.sleep, clock=time.monotonic):
        self.board = board
        self.out_dir = out_dir or os.environ.get("PIPOWER5_PFT_DIR", DEFAULT_OUT_DIR)
        self.sleep = sleep
        self.clock = clock
        os.makedirs(self.out_dir, exist_ok=True)
        self.lock_path = os.path.join(self.out_dir, "blackout_simulation.lock")
        self.json_path = os.path.join(self.out_dir, "blackout_simulation.json")

    def _restore_vbus(self):
        self.board._write_sysfs("vbus_enable", "1")

    def _cancel_requested(self):
        return not os.path.exists(self.lock_path)

    def _estimated_runtime(self, pct, current_ma, shutdown_pct, design_mah):
        if pct <= shutdown_pct:
            return 0
        if current_ma >= 0:
            return 999999
        remaining = pct - shutdown_pct
        avg_ma = abs(current_ma) or 1
        return remaining * design_mah * 9 * 3600 // (avg_ma * 1000)

    def run(self, test_time=60):
        test_time = max(MIN_TEST_SECONDS, min(int(test_time), MAX_TEST_SECONDS))
        vbus_was_enabled = str(self.board._read_sysfs("vbus_enable")).strip() == "1"
        if not self.board.read_is_input_plugged_in():
            raise ValueError("Power failure test requires external power")
        previous_lock = os.path.exists(self.lock_path)
        if previous_lock:
            raise RuntimeError("Power failure test already running")

        # A lock file is both the dashboard progress marker and cancel request
        # (deleting it stops before the next one-second sample).
        with open(self.lock_path, "w", encoding="utf-8") as lock:
            lock.write(str(test_time))

        started = False
        result = None
        try:
            start_pct = int(self.board.read_battery_percentage())
            shutdown_pct = int(self.board.read_shutdown_percentage())
            design_mah = int(self.board.read_battery_full_capacity())
            self.board._write_sysfs("vbus_enable", "0")
            started = True

            t0 = self.clock()
            last_t = t0
            start_locked = t0
            samples = 0
            elapsed = 0
            sums = [0, 0, 0, 0]  # bat V/mA, out V/mA
            maxs = [0, 0, 0, 0]
            mins = [None, None, None, None]
            used_uah = 0.0
            last_cur = 0
            end_pct = start_pct
            last_progress = -1

            for tick in range(1, test_time + 1):
                wake = t0 + tick
                delay = wake - self.clock()
                if delay > 0:
                    self.sleep(delay)
                if self._cancel_requested():
                    print("\nPower failure test cancelled.")
                    return None

                now = self.clock()
                dt = max(0.0, now - last_t)
                last_t = now
                bv = int(self.board.read_battery_voltage())
                bc = abs(int(self.board.read_battery_current()))
                ov = int(self.board.read_output_voltage())
                oc = int(self.board.read_output_current())
                last_cur = int(self.board.read_battery_current())
                end_pct = int(self.board.read_battery_percentage())
                used_uah += abs(last_cur) * dt * 1000.0 / 3600.0

                values = (bv, bc, ov, oc)
                samples += 1
                for idx, value in enumerate(values):
                    sums[idx] += value
                    maxs[idx] = max(maxs[idx], value)
                    mins[idx] = value if mins[idx] is None else min(mins[idx], value)
                elapsed = tick
                if elapsed != last_progress:
                    bar = int(elapsed / test_time * 20)
                    print(f"\r[{elapsed}s] {'#' * bar}{'.' * (20 - bar)} "
                          f"bat:{end_pct}%", end="", flush=True)
                    last_progress = elapsed

            # Restore external power before publishing the result.
            self._restore_vbus()
            started = False
            if self._cancel_requested():
                return None
            n = samples
            avail_pct = end_pct - shutdown_pct
            avail_cap = (avail_pct * design_mah * 9 // 1000) if avail_pct > 0 else 0
            result = {
                "elapsed_s": elapsed,
                "samples": n,
                "bat_voltage_avg": sums[0] // n if n else 0,
                "bat_current_avg": sums[1] // n if n else 0,
                "bat_voltage_max": maxs[0],
                "bat_current_max": maxs[1],
                "bat_voltage_min": mins[0] or 0,
                "bat_current_min": mins[1] or 0,
                "out_voltage_avg": sums[2] // n if n else 0,
                "out_current_avg": sums[3] // n if n else 0,
                "out_voltage_max": maxs[2],
                "out_current_max": maxs[3],
                "out_voltage_min": mins[2] or 0,
                "out_current_min": mins[3] or 0,
                "delta_mah": int(used_uah),
                "estimated_runtime_s": self._estimated_runtime(
                    end_pct, last_cur, shutdown_pct, design_mah),
                "bat_percent_used": max(start_pct - end_pct, 0),
                "available_bat_capacity": avail_cap,
            }
            print()
            return self._publish(result)
        except KeyboardInterrupt:
            print("\nPower failure test interrupted.")
            return None
        finally:
            if started or not vbus_was_enabled:
                try:
                    self._restore_vbus()
                except Exception:
                    if result is None:
                        pass
                    raise
            try:
                os.remove(self.lock_path)
            except FileNotFoundError:
                pass

    def _publish(self, result):
        bat_v_avg = result["bat_voltage_avg"] / 1000.0
        bat_c_avg = result["bat_current_avg"] / 1000.0
        delta_mah = result["delta_mah"] / 1000.0
        est_runtime = result["estimated_runtime_s"]
        est_h = est_runtime // 3600
        est_m = (est_runtime % 3600) // 60
        print(f"\nResults: {delta_mah:.1f}mAh used, "
              f"avg {bat_v_avg:.2f}V {bat_c_avg:.2f}A, "
              f"~{est_h}h{est_m}m runtime")
        shutdown_percentage = int(self.board.read_shutdown_percentage())
        output = {
            "bat_mah_used": round(delta_mah, 3),
            "bat_percent_used": result.get("bat_percent_used", 0),
            "bat_voltage_avg": round(bat_v_avg, 3),
            "bat_current_avg": round(bat_c_avg, 3),
            "bat_power_avg": round(bat_v_avg * bat_c_avg, 3),
            "bat_voltage_max": result["bat_voltage_max"] / 1000.0,
            "bat_current_max": result["bat_current_max"] / 1000.0,
            "bat_power_max": round(result["bat_voltage_max"] * result["bat_current_max"] / 1e6, 3),
            "output_voltage_avg": round(result["out_voltage_avg"] / 1000.0, 3),
            "output_current_avg": round(result["out_current_avg"] / 1000.0, 3),
            "output_power_avg": round(result["out_voltage_avg"] * result["out_current_avg"] / 1e6, 3),
            "output_voltage_max": result["out_voltage_max"] / 1000.0,
            "output_current_max": result["out_current_max"] / 1000.0,
            "output_power_max": round(result["out_voltage_max"] * result["out_current_max"] / 1e6, 3),
            "battery_percentage": int(self.board.read_battery_percentage()),
            "shutdown_percentage": shutdown_percentage,
            "available_time": est_runtime,
            "available_time_str": f"{est_h}h {est_m}m",
            "available_bat_capacity": result.get("available_bat_capacity", 0),
        }
        with open(self.json_path, "w", encoding="utf-8") as handle:
            json.dump(output, handle, indent=2)
        return output
