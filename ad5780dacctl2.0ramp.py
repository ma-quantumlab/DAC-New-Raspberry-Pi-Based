#!/usr/bin/env python3
"""
Comprehensive DAC control CLI for AD5780 on Raspberry Pi

Usage:
  dacctl [options] <command> [<args>]

Commands:
  set      Set output voltage
  read     Read back current voltage
  power    Power down or up output
  mode     Get or set powerdown mode
  reset    Reset DAC via power cycle
  ramp     Ramp voltage to target at specified speed

Options:
  -v, --verbose      Enable verbose output
  -d, --device N     IIO device number (overrides $DAC_IIO_PATH; default 0)

Examples:
  dacctl -d 1 set 1.234        Set device1 output to 1.234 V
  dacctl set 1.234             Set device0 output to 1.234 V
  dacctl ramp -5 0.5           Ramp device0 to -5 V at 0.5 V/s
"""
import argparse
import sys
import os
import time
import math

# IIO_PATH will be set in main() based on CLI argument or env var
IIO_PATH = None

# AD5780 is an 18-bit DAC
MAX_RAW = (1 << 18) - 1
# Bipolar output range (±10 V)
VMIN = -10.0
VMAX = 10.0
# Voltage per LSB
SCALE = (VMAX - VMIN) / MAX_RAW
# Write-rate calibration iterations
CALIB_N = 100
# Tolerance for rail warnings
WARNING_TOLERANCE = 0.01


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

    # Bounds checking
    if volts < VMIN or volts > VMAX:
        print(f"Error: target voltage {volts} V is out of range.", file=sys.stderr)
        print(f"Allowed range: [{VMIN:.6f}, {VMAX:.6f}] V", file=sys.stderr)
        sys.exit(2)

    # Warning if near rails
    fs = VMAX - VMIN
    if not args.force and (volts < VMIN + fs * WARNING_TOLERANCE or volts > VMAX - fs * WARNING_TOLERANCE):
        print(f"Warning: setting {volts:.6f} V is within {WARNING_TOLERANCE*100:.1f}% of rail.")
        print("Use --force to override.")
        sys.exit(0)

    write_attr('out_voltage0_raw', raw)
    print(f"Set {volts:.6f} V (raw={raw})")


def cmd_read(args):
    raw = get_current_raw()
    volts = raw_to_voltage(raw)
    print(f"Current output: {volts:.6f} V (raw={raw})")


def cmd_power(args):
    val = 1 if args.down else 0
    write_attr('out_voltage_powerdown', val)
    state = 'DOWN' if args.down else 'UP'
    print(f"Power {state}")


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
    # Simple reset via power cycle
    write_attr('out_voltage_powerdown', 1)
    time.sleep(0.1)
    write_attr('out_voltage_powerdown', 0)
    print("DAC reset (power cycled)")


def cmd_ramp(args):
    target_volts = args.voltage
    speed = args.speed
    if speed <= 0:
        print("Error: speed must be positive V/s", file=sys.stderr)
        sys.exit(2)

    # starting state
    start_raw = get_current_raw()
    start_volts = raw_to_voltage(start_raw)

    # validate
    if not (VMIN <= target_volts <= VMAX):
        print(f"Error: target voltage {target_volts} V is out of range.", file=sys.stderr)
        sys.exit(2)
    if abs(target_volts - start_volts) < 1e-6:
        print(f"Already at {start_volts:.6f} V (raw={start_raw})")
        return

    # targets
    target_raw = compute_raw(target_volts)
    total_raw = abs(target_raw - start_raw)
    total_time = abs(target_volts - start_volts) / speed

    # calibrate sysfs writes/sec
    ramp_path = os.path.join(IIO_PATH, 'out_voltage0_raw')
    fd = os.open(ramp_path, os.O_WRONLY)
    os.write(fd, f"{start_raw}".encode())  # warm-up
    t0 = time.perf_counter()
    for _ in range(CALIB_N):
        os.write(fd, f"{start_raw}".encode())
    t1 = time.perf_counter()
    writes_per_sec = CALIB_N / (t1 - t0)

    # pick step vs dt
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

    # execute ramp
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

        # compute next raw
        if target_raw > start_raw:
            cur_raw = min(cur_raw + step, target_raw)
        else:
            cur_raw = max(cur_raw - step, target_raw)

        # record delta
        d_raw = abs(cur_raw - prev_raw)
        raw_deltas.append(d_raw)
        volt_deltas.append(d_raw * SCALE)

        # write + time it
        t0_ns = time.perf_counter_ns()
        os.write(fd, f"{cur_raw}".encode())
        t1_ns = time.perf_counter_ns()
        step_times.append((t1_ns - t0_ns) * 1e-9)

        actual_steps += 1
        now_v = raw_to_voltage(cur_raw)
        print(f"  step {actual_steps:>5}: raw={cur_raw:<7} ({now_v:.6f} V)")

        # sleep until next_time
        delta = next_time - time.monotonic()
        if delta > 0:
            time.sleep(delta)

        prev_raw = cur_raw
        if cur_raw == target_raw:
            break

    os.close(fd)
    end_time = time.monotonic()

    # stats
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


def main():
    parser = MyArgumentParser(
        prog='dacctl',
        description='Control the AD5780 DAC via IIO sysfs',
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('-v', '--verbose', action='store_true', help='Verbose output')
    parser.add_argument('-d', '--device', type=int, default=None,
                        help='IIO device number (overrides $DAC_IIO_PATH)')
    sub = parser.add_subparsers(dest='command', required=True)

    # set
    p = sub.add_parser('set', help='Set output voltage')
    p.add_argument('voltage', type=float, help='Voltage in volts (±10 V)')
    p.add_argument('-f', '--force', action='store_true', help='Override rail warnings')
    p.set_defaults(func=cmd_set)

    # read
    p = sub.add_parser('read', help='Read back current voltage')
    p.set_defaults(func=cmd_read)

    # power
    p = sub.add_parser('power', help='Power down or up output')
    p.add_argument('--down', action='store_true', help='Power down (default is up)')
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

    # determine IIO device path
    global IIO_PATH
    env_path = os.getenv('DAC_IIO_PATH')
    if args.device is not None:
        IIO_PATH = f'/sys/bus/iio/devices/iio:device{args.device}'
    elif env_path:
        IIO_PATH = env_path
    else:
        IIO_PATH = '/sys/bus/iio/devices/iio:device0'

    args.func(args)


if __name__ == '__main__':
    main()

