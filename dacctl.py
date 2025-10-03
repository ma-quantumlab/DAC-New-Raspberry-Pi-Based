#!/usr/bin/env python3
"""
Comprehensive DAC control CLI for AD5780/AD5791 on Raspberry Pi

Examples:
    dacctl --channel 1 --dac ad5780 set 1.234     Set channel 1 output to 1.234 V using AD5780
    OR
    dacctl -c 1 -d ad5780 set 1.234

    dacctl --channel 0 --dac ad5791 ramp -5 0.5   Ramp channel 0 to -5 V at 0.5 V/s using AD5791
    OR
    dacctl -c 0 -d ad5791 ramp -5 0.5 
"""
import argparse
import sys
import os
import time
import math

# DAC range constants
VMIN = -10.0  # Minimum output voltage
VMAX = 10.0   # Maximum output voltage

# Write-rate calibration iterations
CALIB_N = 100
# Tolerance for rail warnings
WARNING_TOLERANCE = 0.01

# These will be set in main() based on chosen DAC model
MAX_RAW = None
SCALE = None
IIO_PATH = None


def read_attr(name):
    path = os.path.join(IIO_PATH, name)
    try:
        with open(path) as f:
            return f.read().strip()
    except Exception as e:
        print(f"Error reading {name}: {e}", file=sys.stderr)
        sys.exit(1)


def write_attr(name, val):
    path = os.path.join(IIO_PATH, name)
    try:
        with open(path, 'w') as f:
            f.write(str(val))
    except Exception as e:
        print(f"Error writing {name}: {e}", file=sys.stderr)
        sys.exit(1)


def get_current_raw():
    return int(read_attr('out_voltage0_raw'))


def compute_raw(volts):
    """
    Map volts in [VMIN, VMAX] to raw integer [0, MAX_RAW]
    """
    return int(round((volts - VMIN) / SCALE))


def raw_to_voltage(raw):
    """
    Map raw integer [0, MAX_RAW] to volts in [VMIN, VMAX]
    """
    return raw * SCALE + VMIN


class MyArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_help(sys.stderr)
        print(f"\nError: {message}", file=sys.stderr)
        sys.exit(2)


def cmd_set(args):
    volts = args.voltage
    raw = compute_raw(volts)

    if volts < VMIN or volts > VMAX:
        print(f"Error: target voltage {volts} V is out of range.", file=sys.stderr)
        print(f"Allowed range: [{VMIN:.6f}, {VMAX:.6f}] V", file=sys.stderr)
        sys.exit(2)

    write_attr('out_voltage0_raw', raw)
    print(f"Set {volts:.6f} V (raw={raw}) on {args.dac} channel at {IIO_PATH}")

def cmd_setraw(args):
    raw = int(args.raw)

    if not (0 <= raw <= MAX_RAW):
        print(f"Warning: raw value {raw} is outside of allowed range [0, {MAX_RAW}]", file=sys.stderr)
        sys.exit(2)
    write_attr('out_voltage0_raw', raw)
    volts = raw_to_voltage(raw)
    print(f"Set {volts:.6f} V (raw={raw}) on {args.dac} channel at {IIO_PATH}")

def cmd_read(args):
    raw = get_current_raw()
    volts = raw_to_voltage(raw)
    print(f"Current output: {volts:.6f} V (raw={raw}) on {args.dac} channel at {IIO_PATH}")

def cmd_power(args):
    avail = {'DOWN': 1, 'UP': 0}
    if args.power is None:
        try:
            current = int(read_attr('out_voltage_powerdown'))
        except (TypeError, ValueError):
            print("Error: Failed to read current powerdown status", file=sys.stderr)
            sys.exit(2)
        if current == avail['DOWN']:
            print("Current power status: DOWN")
            print(f"Available modes: UP, DOWN")
        elif current == avail['UP']:
            print("Current power status: UP")
            print(f"Available modes: UP, DOWN")
        else:
            print("Error: Unexpected status value from hardware", file=sys.stderr)
            sys.exit(2)
    else:
        mode = args.power.upper()
        if mode not in avail:
            print(f"Error: mode '{args.power}' not in available: {', '.join(avail)}", file=sys.stderr)
            sys.exit(2)
        write_attr('out_voltage_powerdown', str(avail[mode]))
        print(f"Set powerdown status to {mode.upper()}")

def cmd_mode(args):
    avail = read_attr('out_voltage_powerdown_mode_available')
    if args.mode is None:
        current = read_attr('out_voltage_powerdown_mode')
        print(f"Current powerdown mode: {current}")
        print(f"Available modes: {avail}")
    else:
        if args.mode not in avail.split():
            print(f"Error: mode '{args.mode}' not in available: {avail}")
            sys.exit(2)
        write_attr('out_voltage_powerdown_mode', args.mode)
        print(f"Set powerdown mode to {args.mode}")


def cmd_reset(args):
    write_attr('out_voltage_powerdown', 1)
    time.sleep(0.1)
    write_attr('out_voltage_powerdown', 0)
    print("DAC reset (power cycled)")


def cmd_ramp(args):
    target_volts = args.voltage
    speed = abs(args.speed)

    start_raw = get_current_raw()
    start_volts = raw_to_voltage(start_raw)

    if not (VMIN <= target_volts <= VMAX):
        print(f"Error: target voltage {target_volts} V is out of range.", file=sys.stderr)
        sys.exit(2)

    target_raw = compute_raw(target_volts)
    if target_raw == start_raw:
        print(f"Already at {start_volts:.6f} V (raw={start_raw})")
        print(f"WARN: Input ramp value (dV) smaller than maximum DAC resolution. RAMP not executed.")
        return

    total_raw = abs(target_raw - start_raw)
    total_time = abs(target_volts - start_volts) / speed

    ramp_path = os.path.join(IIO_PATH, 'out_voltage0_raw')
    fd = os.open(ramp_path, os.O_WRONLY)
    os.write(fd, f"{start_raw}".encode())
    t0 = time.perf_counter()
    for _ in range(CALIB_N):
        os.write(fd, f"{start_raw}".encode())
    t1 = time.perf_counter()
    writes_per_sec = CALIB_N / (t1 - t0)

    req_steps_s = speed / SCALE
    if req_steps_s <= writes_per_sec:
        step = 1
        dt = SCALE / speed
        method = "1 LSB/step, variable dt"
    else:
        step = int(math.ceil(req_steps_s / writes_per_sec))
        dt = 1.0 / writes_per_sec
        method = f"{step} LSB/step, fixed dt={dt:.6f}s"

    num_steps = math.ceil(total_raw / step)
    print(f"Ramping {start_volts:.6f}→{target_volts:.6f} V "
          f"({start_raw}→{target_raw} raw) at {speed:.3f} V/s using {method}, "
          f"{num_steps} steps, sysfs ≈{writes_per_sec:.0f} w/s")

    start_time = time.monotonic()
    next_time = start_time
    actual_steps = 0
    step_times = []
    raw_deltas = []
    volt_deltas = []
    cur_raw = start_raw
    prev_raw = start_raw

    for _ in range(num_steps):
        next_time += dt
        if target_raw > start_raw:
            cur_raw = min(cur_raw + step, target_raw)
        else:
            cur_raw = max(cur_raw - step, target_raw)

        d_raw = abs(cur_raw - prev_raw)
        raw_deltas.append(d_raw)
        volt_deltas.append(d_raw * SCALE)

        t0_ns = time.perf_counter_ns()
        os.write(fd, f"{cur_raw}".encode())
        t1_ns = time.perf_counter_ns()
        step_times.append((t1_ns - t0_ns) * 1e-9)

        actual_steps += 1
        now_v = raw_to_voltage(cur_raw)
        print(f"  step {actual_steps:>5}: raw={cur_raw:<7} ({now_v:.6f} V)")

        delta = next_time - time.monotonic()
        if delta > 0:
            time.sleep(delta)

        prev_raw = cur_raw
        if cur_raw == target_raw:
            break

    os.close(fd)
    end_time = time.monotonic()

    elapsed = end_time - start_time
    volt_done = abs(raw_to_voltage(cur_raw) - start_volts)
    actual_v_s = volt_done / elapsed if elapsed else float('inf')
    avg_rate = actual_steps / elapsed if elapsed else float('inf')

    print("\n=== RAMP STATISTICS ===")
    print(f" Total steps:       {actual_steps}")
    print(f" Elapsed time:      {elapsed:.6f}s")
    print(f" Achieved ΔV/s:     {actual_v_s:.6f} V/s")
    print(f" Avg step rate:     {avg_rate:.0f} steps/s")
    print(f" Sysfs writes/sec:  {writes_per_sec:.0f}")
    print(f" Step time (s):     min={min(step_times):.6f}, avg={sum(step_times)/len(step_times):.6f}, max={max(step_times):.6f}")
    print(f" Raw Δ (LSB):       min={min(raw_deltas)}, avg={sum(raw_deltas)/len(raw_deltas):.2f}, max={max(raw_deltas)}")
    print(f" Volt Δ (V):        min={min(volt_deltas):.6f}, avg={sum(volt_deltas)/len(volt_deltas):.6f}, max={max(volt_deltas):.6f}")

def find_iio_device_by_label(target):
    """Return full /sys/bus/iio/devices/iio:deviceX path whose label == target."""
    base = "/sys/bus/iio/devices"
    for entry in os.listdir(base):
        if not entry.startswith("iio:device"):
            continue
        label_path = os.path.join(base, entry, "label")
        try:
            with open(label_path) as f:
                if f.read().strip() == target:
                    return os.path.join(base, entry)
        except FileNotFoundError:
            pass
    raise FileNotFoundError(f"IIO device with label '{target}' not found")

def find_device_by_suffix(idx):
    """
    Look through /sys/bus/iio/devices/iio:device*
    and return the path+label of the entry whose
    /label ends with _<idx>. Exits with error if none found.
    """
    base = "/sys/bus/iio/devices"
    for dev in os.listdir(base):
        if not dev.startswith("iio:device"):
            continue
        path = os.path.join(base, dev)
        lbl_file = os.path.join(path, "label")
        try:
            with open(lbl_file, "r") as f:
                label = f.read().strip()
        except OSError:
            continue
        if label.endswith(f"_{idx}"):
            return path, label

    print(f"Error: no IIO device with label suffix '_{idx}' found", file=sys.stderr)
    sys.exit(1)

def main():
    parser = argparse.ArgumentParser(
        prog='dacctl',
        description='Control AD5780/AD5791 DAC via IIO sysfs',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        '-c', '--channel',
        type=int,
        required=True,
        help='DAC index (the number after "_" in the label, e.g. 0 for ad5791_0)'
    )
    parser.add_argument(
        '-v', '--verbose',
        action='store_true',
        help='Verbose output'
    )

    sub = parser.add_subparsers(dest='command', required=True)

    # set
    p = sub.add_parser('set', help='Set the output voltage')
    p.add_argument('voltage', type=float, help='Voltage in volts (±10 V)')
    p.set_defaults(func=cmd_set)

    # setraw
    p = sub.add_parser('setraw', help='Set the raw output voltage via bit code')
    p.add_argument('raw', type=float, help='direct binary (±10 V). WARN: WILL NOT CHECK OVERBOUND')
    p.set_defaults(func=cmd_setraw)

    # read
    p = sub.add_parser('read', help='Read back current voltage')
    p.set_defaults(func=cmd_read)

    # power
    p = sub.add_parser('power', help='Get or set powerdown status')
    p.add_argument('power', nargs='?', help='Mode to set (down or up)')
    p.set_defaults(func=cmd_power)

    # mode
    p = sub.add_parser('mode', help='Get or set powerdown mode')
    p.add_argument('mode', nargs='?', help='Mode to set (if omitted, shows current)')
    p.set_defaults(func=cmd_mode)

    # reset
    p = sub.add_parser('reset', help='Reset DAC via power cycle')
    p.set_defaults(func=cmd_reset)

    # ramp
    p = sub.add_parser('ramp', help='Ramp voltage to target at specified speed (V/s)')
    p.add_argument('voltage', type=float, help='Target voltage in volts (±10 V)')
    p.add_argument('speed', type=float, help='Ramp speed in volts per second')
    p.set_defaults(func=cmd_ramp)

    args = parser.parse_args()

    # Find the correct IIO directory by label suffix
    global IIO_PATH, MAX_RAW, SCALE
    IIO_PATH, label = find_device_by_suffix(args.channel)

    # Infer DAC model and bit-width from label prefix
    prefix = label.split('_', 1)[0]
    if prefix == 'ad5780':
        bits = 18
    elif prefix == 'ad5791':
        bits = 20
    else:
        print(f"Error: unsupported DAC model '{prefix}' in label '{label}'", file=sys.stderr)
        sys.exit(1)

    args.dac = prefix

    # Compute raw maximum and scale factor
    MAX_RAW = (1 << bits) - 1
    SCALE = (VMAX - VMIN) / MAX_RAW

    if args.verbose:
        print(f"Using {IIO_PATH} → label='{label}', dac='{args.dac}', bits={bits}")

    # Call the requested command
    args.func(args)

if __name__ == '__main__':
    main()