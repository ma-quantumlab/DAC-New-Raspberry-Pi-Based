#!/usr/bin/env python3
"""Control AD5780/AD5791 DACs through Linux IIO sysfs.

The raw<->volt mapping comes from the kernel's out_voltage_scale and
out_voltage_offset attributes; when they are missing or unparseable the legacy
-10..10 V mapping is used (mentioned with -v). set, setraw and ramp power the
output up first when out_voltage_powerdown is nonzero, except that a ramp whose
target rounds to the current raw code returns early and leaves a powered-down
output off. reset power-cycles the output and sets it to 0 V.

Examples:
    dacctl -c 1 set 1.234        set channel 1 to 1.234 V
    dacctl -c 2 setraw 131072    set channel 2 by raw code
    dacctl -c 0 read             read back channel 0
    dacctl -c 0 power down       power down channel 0
    dacctl -c 0 mode             show powerdown mode
    dacctl -c 0 reset            power-cycle channel 0 and set output to 0 V
    dacctl -c 0 ramp -5 0.5      ramp channel 0 to -5 V at 0.5 V/s
"""
import argparse
import math
import os
import re
import stat
import sys
import time
from collections import namedtuple

# Fallback range, used only when the kernel scale/offset attributes are unusable.
VMIN = -10.0
VMAX = 10.0
BITS_BY_MODEL = {"ad5780": 18, "ad5791": 20}
LABEL_RE = re.compile(r"(ad5780|ad5791)_([0-9]+)")
RAW_ATTR = "out_voltage0_raw"
POWERDOWN_ATTR = "out_voltage_powerdown"
SCALE_ATTRS = ("out_voltage_scale", "out_voltage0_scale")
OFFSET_ATTRS = ("out_voltage_offset", "out_voltage0_offset")
# Real sysfs dirs are iio:deviceN; ":" is illegal in Windows paths, so simulated
# trees may use iio_deviceN (and the tests do).
DEVICE_PREFIXES = ("iio:device", "iio_device")

# Sysfs writes used to measure the write rate before a ramp.
CALIB_N = 100
# Upper bound on progress lines printed during a ramp.
PROGRESS_LINES = 10
# Reject ramps planned to take longer than this (~11.6 days). Every sleep during
# a ramp is at most the planned duration, and this stays below Windows'
# time.sleep() limit (~4.3e6 s) so absurdly slow ramps fail cleanly instead of
# raising OverflowError mid-ramp.
MAX_RAMP_SECONDS = 1e6

DEFAULT_SYSFS_ROOT = "/sys/bus/iio/devices"
POWERDOWN = {"UP": 0, "DOWN": 1}

# scale_mv is millivolts per LSB (kernel "val num/den" in mV), offset is the
# kernel's raw-code offset: volts = (raw + offset) * scale_mv / 1000.
Calibration = namedtuple("Calibration", "scale_mv offset bits")
Device = namedtuple("Device", "path label bits cal")


class CliError(Exception):
    """Error reported to the user as 'Error: ...', with exit status .exit_code."""
    exit_code = 1


class UsageError(CliError):
    """Bad usage or out-of-range argument: exit 2."""
    exit_code = 2


class DeviceError(CliError):
    """sysfs/device failure: exit 1."""


# ---------------------------------------------------------------- pure helpers

def max_raw(bits):
    return (1 << bits) - 1


def default_calibration(bits):
    """Legacy -10..10 V mapping, used when the kernel scale/offset attrs are unusable."""
    return Calibration((VMAX - VMIN) * 1000.0 / max_raw(bits), -max_raw(bits) / 2.0, bits)


def raw_to_voltage(raw, cal):
    """Volts for a raw code: (raw + offset) * scale_mv / 1000."""
    return (raw + cal.offset) * cal.scale_mv / 1000.0


def compute_raw(volts, cal):
    """Nearest raw code for a voltage, clamped to [0, max_raw(bits)]."""
    raw = int(round(volts * 1000.0 / cal.scale_mv - cal.offset))
    return min(max(raw, 0), max_raw(cal.bits))


def voltage_range(cal):
    """Allowed output range in volts, derived from raw codes 0..max_raw."""
    lo, hi = raw_to_voltage(0, cal), raw_to_voltage(max_raw(cal.bits), cal)
    return (lo, hi) if lo <= hi else (hi, lo)


def parse_scale(text):
    """mV per LSB from IIO scale text ("20000 1048575" or one number), else None."""
    try:
        parts = [float(p) for p in text.split()]
    except (AttributeError, ValueError):
        return None
    if len(parts) == 1:
        value = parts[0]
    elif len(parts) == 2 and parts[1] != 0:
        value = parts[0] / parts[1]
    else:
        return None
    return value if math.isfinite(value) and value > 0 else None


def parse_offset(text):
    """Signed raw offset from IIO offset text, else None."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def plan_ramp(start_raw, target_raw, speed, cal, writes_per_sec):
    """Return (step, dt, num_steps) to move at about speed V/s.

    step is in LSB and dt is the time per full step in seconds. When the
    requested LSB/s exceeds the measured sysfs write rate, several LSBs are
    batched into one write and dt stays >= 1 / writes_per_sec.
    """
    total_raw = abs(target_raw - start_raw)
    if total_raw == 0:
        return 0, 0.0, 0
    lsb_per_sec = speed / (cal.scale_mv / 1000.0)
    step = 1
    if lsb_per_sec > writes_per_sec:
        if math.isinf(lsb_per_sec):
            step = total_raw
        else:
            step = min(int(math.ceil(lsb_per_sec / writes_per_sec)), total_raw)
    return step, step / lsb_per_sec, int(math.ceil(total_raw / step))


def parse_label(label):
    """Return (model, channel) for 'ad5780_<n>' / 'ad5791_<n>', else None."""
    m = LABEL_RE.fullmatch(label)
    return (m.group(1), int(m.group(2))) if m else None


def bits_for_label(label):
    """Bit width for a supported DAC label; ValueError for anything else."""
    parsed = parse_label(label)
    if parsed is None:
        raise ValueError(f"unsupported DAC label {label!r}: expected ad5780_<n> or ad5791_<n>")
    return BITS_BY_MODEL[parsed[0]]


def check_volts(volts, cal, what="voltage"):
    if not math.isfinite(volts):
        raise UsageError(f"{what} must be finite, got {volts}")
    lo, hi = voltage_range(cal)
    lsb = cal.scale_mv / 1000.0
    # One LSB of slack keeps the nominal rails (+/-10 V, +/-2.5 V, ...) usable;
    # compute_raw() clamps accepted requests to raw 0 / max_raw.
    if not lo - lsb <= volts <= hi + lsb:
        raise UsageError(f"{what} {volts:.12g} V is out of range [{lo:.6f}, {hi:.6f}] V")


def check_speed(speed):
    if not math.isfinite(speed) or speed <= 0:
        raise UsageError(f"ramp speed must be finite and > 0 V/s, got {speed}")


# ------------------------------------------------------------- device discovery

def try_read_attr(dev, names):
    """Text of the first readable attribute in names, else None."""
    for name in names:
        try:
            with open(os.path.join(dev.path, name)) as f:
                return f.read().strip()
        except OSError:
            continue
    return None


def load_calibration(dev, verbose=False):
    """Build the raw<->volt mapping from the kernel scale/offset attrs, with fallback."""
    scale_mv = parse_scale(try_read_attr(dev, SCALE_ATTRS) or "")
    offset = parse_offset(try_read_attr(dev, OFFSET_ATTRS) or "")
    if scale_mv is not None and offset is not None:
        return Calibration(scale_mv, offset, dev.bits)
    if verbose:
        print(f"Note: {dev.label} has no usable out_voltage_scale/out_voltage_offset; "
              f"falling back to the {VMIN:g}..{VMAX:g} V mapping")
    return default_calibration(dev.bits)


def find_device(root, channel, verbose=False):
    """Return the Device labelled ad5780_<channel> or ad5791_<channel> under root."""
    try:
        entries = sorted(os.listdir(root))
    except OSError as e:
        raise DeviceError(f"cannot list IIO devices under {root}: {e.strerror or e}")
    matches, seen = [], []
    for entry in entries:
        if not entry.startswith(DEVICE_PREFIXES):
            continue
        path = os.path.join(root, entry)
        try:
            with open(os.path.join(path, "label")) as f:
                label = f.read().strip()
        except OSError:
            continue
        seen.append(label or entry)
        parsed = parse_label(label)
        if parsed and parsed[1] == channel:
            matches.append((path, label, BITS_BY_MODEL[parsed[0]]))
    if not matches:
        hint = f" (labels seen: {', '.join(sorted(seen))})" if seen else ""
        raise DeviceError(f"no AD5780/AD5791 DAC with channel {channel} found under {root}{hint}")
    if len(matches) > 1:
        found = ", ".join(f"{label} ({path})" for path, label, _ in matches)
        raise DeviceError(f"ambiguous channel {channel}: {found}")
    path, label, bits = matches[0]
    dev = Device(path, label, bits, None)
    return dev._replace(cal=load_calibration(dev, verbose))


# --------------------------------------------------------------------- sysfs I/O

def read_attr(dev, name):
    path = os.path.join(dev.path, name)
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError as e:
        raise DeviceError(f"cannot read {name} on {dev.label} ({path}): {e.strerror or e}")


def write_attr(dev, name, value):
    path = os.path.join(dev.path, name)
    try:
        with open(path, "w") as f:
            f.write(str(value))
    except OSError as e:
        raise DeviceError(f"cannot write {name} on {dev.label} ({path}): {e.strerror or e}")


def get_current_raw(dev):
    text = read_attr(dev, RAW_ATTR)
    try:
        return int(text)
    except ValueError:
        raise DeviceError(f"invalid {RAW_ATTR} value {text!r} on {dev.label} ({dev.path})")


def get_powerdown(dev):
    """Integer out_voltage_powerdown value."""
    text = read_attr(dev, POWERDOWN_ATTR)
    try:
        return int(text)
    except ValueError:
        raise DeviceError(f"unexpected {POWERDOWN_ATTR} value {text!r} on {dev.label} ({dev.path})")


def enable_output(dev):
    """Power the output up when it is down; return True when it had to be enabled."""
    if get_powerdown(dev) == 0:
        return False
    write_attr(dev, POWERDOWN_ATTR, 0)
    print(f"Output was powered down on {dev.label}; enabled it ({POWERDOWN_ATTR}=0)")
    return True


def write_raw_fd(fd, raw, regular=False):
    """Write raw to an open fd at offset 0.

    sysfs ignores the file offset, but fake sysfs trees in tests are regular
    files, so keep those truncated to the last value written.
    """
    data = str(raw).encode()
    if hasattr(os, "pwrite"):
        os.pwrite(fd, data, 0)
    else:
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, data)
    if regular:
        os.ftruncate(fd, len(data))


def calibrate(fd, raw, regular=False):
    """Return sysfs writes/sec measured by rewriting the current raw code."""
    t0 = time.perf_counter()
    for _ in range(CALIB_N):
        write_raw_fd(fd, raw, regular)
    return CALIB_N / max(time.perf_counter() - t0, 1e-9)


# --------------------------------------------------------------------- commands

def cmd_set(args, dev):
    volts = args.voltage
    check_volts(volts, dev.cal, "target voltage")
    raw = compute_raw(volts, dev.cal)
    enable_output(dev)
    write_attr(dev, RAW_ATTR, raw)
    print(f"Set {volts:.6f} V (raw={raw}) on {dev.label} at {dev.path}")
    return 0


def cmd_setraw(args, dev):
    raw = args.raw
    limit = max_raw(dev.bits)
    if not 0 <= raw <= limit:
        raise UsageError(f"raw value {raw} is out of range [0, {limit}] for {dev.label}")
    enable_output(dev)
    write_attr(dev, RAW_ATTR, raw)
    print(f"Set {raw_to_voltage(raw, dev.cal):.6f} V (raw={raw}) on {dev.label} at {dev.path}")
    return 0


def cmd_read(args, dev):
    raw = get_current_raw(dev)
    print(f"Current output: {raw_to_voltage(raw, dev.cal):.6f} V (raw={raw}) on {dev.label} at {dev.path}")
    return 0


def cmd_power(args, dev):
    if args.power is None:
        current = get_powerdown(dev)
        if current == POWERDOWN["UP"]:
            print(f"Current power status: UP on {dev.label}")
        elif current == POWERDOWN["DOWN"]:
            print(f"Current power status: DOWN on {dev.label}")
        else:
            raise DeviceError(f"unexpected {POWERDOWN_ATTR} value {current!r} on {dev.label} ({dev.path})")
        print("Available modes: UP, DOWN")
        return 0
    mode = args.power.upper()
    if mode not in POWERDOWN:
        raise UsageError(f"power mode {args.power!r} not in available: UP, DOWN")
    write_attr(dev, POWERDOWN_ATTR, POWERDOWN[mode])
    print(f"Set powerdown status to {mode} on {dev.label} at {dev.path}")
    return 0


def cmd_mode(args, dev):
    avail = read_attr(dev, "out_voltage_powerdown_mode_available")
    if args.mode is None:
        current = read_attr(dev, "out_voltage_powerdown_mode")
        print(f"Current powerdown mode: {current} on {dev.label}")
        print(f"Available modes: {avail}")
        return 0
    if args.mode not in avail.split():
        raise UsageError(f"mode {args.mode!r} not in available: {avail}")
    write_attr(dev, "out_voltage_powerdown_mode", args.mode)
    print(f"Set powerdown mode to {args.mode} on {dev.label} at {dev.path}")
    return 0


def cmd_reset(args, dev):
    zero_raw = compute_raw(0.0, dev.cal)
    write_attr(dev, POWERDOWN_ATTR, 1)
    time.sleep(0.1)
    write_attr(dev, RAW_ATTR, zero_raw)
    write_attr(dev, POWERDOWN_ATTR, 0)
    print(f"Reset {dev.label}: powered down, set output to 0 V (raw={zero_raw}), powered up at {dev.path}")
    return 0


def cmd_ramp(args, dev):
    target, speed = args.voltage, args.speed
    cal = dev.cal
    lsb = cal.scale_mv / 1000.0
    check_volts(target, cal, "target voltage")
    check_speed(speed)

    start_raw = get_current_raw(dev)
    start_volts = raw_to_voltage(start_raw, cal)
    target_raw = compute_raw(target, cal)
    if target_raw == start_raw:
        print(f"Already at {start_volts:.6f} V (raw={start_raw}) on {dev.label} ({dev.path})")
        print("WARN: Input ramp value (dV) smaller than maximum DAC resolution. RAMP not executed.")
        return 0

    total_raw = abs(target_raw - start_raw)
    planned = total_raw * lsb / speed
    if not math.isfinite(planned) or planned > MAX_RAMP_SECONDS:
        raise UsageError(f"ramp too slow: planned {planned:.6g} s exceeds {MAX_RAMP_SECONDS:g} s at {speed:g} V/s")

    enable_output(dev)

    raw_path = os.path.join(dev.path, RAW_ATTR)
    try:
        fd = os.open(raw_path, os.O_WRONLY)
    except OSError as e:
        raise DeviceError(f"cannot open {raw_path}: {e.strerror or e}")
    try:
        regular = stat.S_ISREG(os.fstat(fd).st_mode)
        write_raw_fd(fd, start_raw, regular)  # re-assert the code we read before timing writes
        calib_start = time.perf_counter()
        writes_per_sec = calibrate(fd, start_raw, regular)
        calib_elapsed = time.perf_counter() - calib_start

        step, dt, num_steps = plan_ramp(start_raw, target_raw, speed, cal, writes_per_sec)
        progress_every = max(1.0, planned / PROGRESS_LINES)

        if args.verbose:
            print(f"Calibration on {raw_path}: {CALIB_N} writes in {calib_elapsed:.6f} s = {writes_per_sec:.0f} writes/s")
            print(f"Plan: {speed:g} V/s = {speed / lsb:.1f} LSB/s -> step={step} LSB, dt={dt:.6f} s/step, {num_steps} steps")

        print(f"Ramping {start_volts:.6f} -> {target:.6f} V ({start_raw} -> {target_raw} raw) at {speed:g} V/s on "
              f"{dev.label} ({dev.path}): step={step} LSB, {num_steps} steps, planned {planned:.3f} s", flush=True)

        direction = 1 if target_raw > start_raw else -1
        cur_raw = start_raw
        actual_steps = 0
        step_time_min, step_time_max, step_time_sum = float("inf"), 0.0, 0.0
        raw_delta_min, raw_delta_max, raw_delta_sum = step + 1, 0, 0
        last_progress = next_time = start_time = time.monotonic()

        try:
            while cur_raw != target_raw:
                next_raw = min(cur_raw + step, target_raw) if direction > 0 else max(cur_raw - step, target_raw)
                delta_raw = abs(next_raw - cur_raw)
                # A shorter final step only gets its share of the step time.
                next_time += dt * delta_raw / step
                wait = next_time - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                write_start = time.perf_counter()
                write_raw_fd(fd, next_raw, regular)
                write_time = time.perf_counter() - write_start
                cur_raw = next_raw

                actual_steps += 1
                step_time_min = min(step_time_min, write_time)
                step_time_max = max(step_time_max, write_time)
                step_time_sum += write_time
                raw_delta_min = min(raw_delta_min, delta_raw)
                raw_delta_max = max(raw_delta_max, delta_raw)
                raw_delta_sum += delta_raw

                now = time.monotonic()
                if cur_raw != target_raw and now - last_progress >= progress_every:
                    last_progress = now
                    print(f"  {cur_raw}/{target_raw} raw ({raw_to_voltage(cur_raw, cal):.4f} V), "
                          f"{actual_steps}/{num_steps} steps", flush=True)
        except KeyboardInterrupt:
            print(f"\nInterrupted at raw={cur_raw} ({raw_to_voltage(cur_raw, cal):.6f} V), "
                  f"{actual_steps}/{num_steps} steps done; output left at raw={cur_raw} "
                  f"(target raw={target_raw}).", file=sys.stderr)
            return 130
        end_time = time.monotonic()
    except OSError as e:
        raise DeviceError(f"ramp write to {raw_path} failed: {e.strerror or e}")
    finally:
        os.close(fd)

    elapsed = end_time - start_time
    moved = abs(raw_to_voltage(cur_raw, cal) - start_volts)
    achieved = moved / elapsed if elapsed > 0 else float("inf")
    avg_rate = actual_steps / elapsed if elapsed > 0 else float("inf")
    print("=== RAMP STATISTICS ===")
    print(f" Total steps:       {actual_steps}")
    print(f" Elapsed time:      {elapsed:.6f} s")
    print(f" Achieved rate:     {achieved:.6f} V/s")
    print(f" Avg step rate:     {avg_rate:.0f} steps/s")
    print(f" Sysfs writes/sec:  {writes_per_sec:.0f}")
    print(f" Write time (s):    min={step_time_min:.6f}, avg={step_time_sum / actual_steps:.6f}, max={step_time_max:.6f}")
    print(f" Raw step (LSB):    min={raw_delta_min}, avg={raw_delta_sum / actual_steps:.2f}, max={raw_delta_max}")
    print(f" Volt step (V):     min={raw_delta_min * lsb:.6f}, "
          f"avg={raw_delta_sum / actual_steps * lsb:.6f}, max={raw_delta_max * lsb:.6f}")
    print(f" Final output:      {raw_to_voltage(cur_raw, cal):.6f} V (raw={cur_raw}) on {dev.label}")
    return 0


# ------------------------------------------------------------------------- CLI

def build_parser():
    parser = argparse.ArgumentParser(
        prog="dacctl",
        description="Control AD5780/AD5791 DACs through Linux IIO sysfs.",
        epilog="Examples:\n"
               "  dacctl -c 1 set 1.234\n"
               "  dacctl -c 0 reset\n"
               "  dacctl -c 0 ramp -5 0.5\n"
               "  dacctl --sysfs-root /tmp/fake-iio -c 0 read",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--sysfs-root",
        default=os.environ.get("DACCTL_SYSFS_ROOT") or DEFAULT_SYSFS_ROOT,
        help="IIO devices directory, given before the command (default: $DACCTL_SYSFS_ROOT or %(default)s)",
    )
    parser.add_argument(
        "-c", "--channel",
        type=int,
        required=True,
        help='DAC channel: the number after "_" in the label (e.g. 0 for ad5791_0)',
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="print device selection, calibration fallback and ramp calibration/plan details",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("set", help="set the output voltage")
    p.add_argument("voltage", type=float, help="voltage in volts, within the DAC's calibrated range")
    p.set_defaults(func=cmd_set)

    p = sub.add_parser("setraw", help="set the raw DAC code")
    p.add_argument("raw", type=int, help="raw code (0..262143 AD5780, 0..1048575 AD5791)")
    p.set_defaults(func=cmd_setraw)

    p = sub.add_parser("read", help="read back the current output")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("power", help="get or set powerdown status")
    p.add_argument("power", nargs="?", help="up or down (omit to show current status)")
    p.set_defaults(func=cmd_power)

    p = sub.add_parser("mode", help="get or set powerdown mode")
    p.add_argument("mode", nargs="?", help="mode from the driver's available list (omit to show current mode)")
    p.set_defaults(func=cmd_mode)

    p = sub.add_parser("reset", help="power-cycle and set output to 0 V")
    p.set_defaults(func=cmd_reset)

    p = sub.add_parser("ramp", help="ramp to target voltage at a given speed (V/s)")
    p.add_argument("voltage", type=float, help="target voltage in volts, within the DAC's calibrated range")
    p.add_argument("speed", type=float, help="ramp speed in volts per second (> 0)")
    p.set_defaults(func=cmd_ramp)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        dev = find_device(args.sysfs_root, args.channel, args.verbose)
        if args.verbose:
            print(f"Using {dev.path} (label={dev.label}, bits={dev.bits}, "
                  f"scale_mv={dev.cal.scale_mv:.9g}, offset={dev.cal.offset:g})")
        return args.func(args, dev) or 0
    except CliError as e:
        print(f"Error: {e}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except OSError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
