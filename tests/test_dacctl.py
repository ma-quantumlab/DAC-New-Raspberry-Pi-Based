"""Hardware-free tests for dacctl.py using a temporary fake IIO sysfs tree.

Run from the repo root:
    python -m unittest discover -s tests -t . -v
"""
import argparse
import contextlib
import io
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import dacctl

DACCTL_PY = REPO_ROOT / "dacctl.py"
MODES = "6kohm_to_gnd three_state"
RAW_ATTR = "out_voltage0_raw"


class HelperTest(unittest.TestCase):
    def test_raw_voltage_20bit_fallback_mapping(self):
        cal = dacctl.default_calibration(20)
        self.assertEqual(dacctl.max_raw(20), 1048575)
        self.assertEqual(dacctl.compute_raw(-10.0, cal), 0)
        self.assertEqual(dacctl.compute_raw(10.0, cal), 1048575)
        self.assertEqual(dacctl.compute_raw(0.0, cal), 524288)
        self.assertAlmostEqual(dacctl.raw_to_voltage(0, cal), -10.0, places=12)
        self.assertAlmostEqual(dacctl.raw_to_voltage(1048575, cal), 10.0, places=12)
        self.assertAlmostEqual(dacctl.raw_to_voltage(524288, cal), 0.0, delta=cal.scale_mv / 2000.0)
        for raw in (0, 1, 262144, 524287, 524288, 786432, 1048574, 1048575):
            self.assertEqual(dacctl.compute_raw(dacctl.raw_to_voltage(raw, cal), cal), raw)
        self.assertAlmostEqual(
            dacctl.raw_to_voltage(dacctl.compute_raw(1.234, cal), cal), 1.234, delta=cal.scale_mv / 2000.0
        )

    def test_raw_voltage_18bit_fallback_mapping(self):
        cal = dacctl.default_calibration(18)
        self.assertEqual(dacctl.max_raw(18), 262143)
        self.assertEqual(dacctl.compute_raw(-10.0, cal), 0)
        self.assertEqual(dacctl.compute_raw(10.0, cal), 262143)
        self.assertEqual(dacctl.compute_raw(0.0, cal), 131072)
        self.assertAlmostEqual(dacctl.raw_to_voltage(0, cal), -10.0, places=12)
        self.assertAlmostEqual(dacctl.raw_to_voltage(262143, cal), 10.0, places=12)
        for raw in (0, 1, 65536, 131071, 131072, 196608, 262142, 262143):
            self.assertEqual(dacctl.compute_raw(dacctl.raw_to_voltage(raw, cal), cal), raw)
        self.assertAlmostEqual(
            dacctl.raw_to_voltage(dacctl.compute_raw(-5.0, cal), cal), -5.0, delta=cal.scale_mv / 2000.0
        )

    def test_kernel_scale_offset_mapping(self):
        # AD5791 with +/-10 V supplies: scale "20000 1048575" mV/LSB, offset -524288.
        cal = dacctl.Calibration(20000.0 / 1048575.0, -524288.0, 20)
        self.assertEqual(dacctl.raw_to_voltage(524288, cal), 0.0)
        self.assertEqual(dacctl.compute_raw(0.0, cal), 524288)
        lo, hi = dacctl.voltage_range(cal)
        self.assertAlmostEqual(lo, -10.0000095367, places=6)
        self.assertAlmostEqual(hi, 9.9999904632, places=6)
        self.assertEqual(dacctl.compute_raw(hi, cal), 1048575)
        self.assertEqual(dacctl.compute_raw(lo, cal), 0)
        self.assertEqual(dacctl.compute_raw(2.0, cal), 629146)
        self.assertAlmostEqual(dacctl.raw_to_voltage(629146, cal), 2.0, delta=cal.scale_mv / 2000.0)
        # 2.5 V supplies: half the span, so 2.0 V is high on the range and 3.0 V is unsafe.
        cal25 = dacctl.Calibration(5000.0 / 1048575.0, -524288.0, 20)
        lo, hi = dacctl.voltage_range(cal25)
        self.assertAlmostEqual(lo, -2.5000023842, places=6)
        self.assertAlmostEqual(hi, 2.4999976158, places=6)
        self.assertEqual(dacctl.compute_raw(2.0, cal25), 943718)
        self.assertAlmostEqual(dacctl.raw_to_voltage(943718, cal25), 2.0, places=12)
        dacctl.check_volts(2.0, cal25, "target voltage")
        with self.assertRaises(dacctl.UsageError) as ctx:
            dacctl.check_volts(3.0, cal25, "target voltage")
        self.assertIn("out of range", str(ctx.exception))
        # One LSB of slack accepts the nominal rails and clamps to the end codes.
        dacctl.check_volts(10.0, cal, "target voltage")
        dacctl.check_volts(-10.0, cal, "target voltage")
        self.assertEqual(dacctl.compute_raw(10.0, cal), 1048575)
        self.assertEqual(dacctl.compute_raw(-10.0, cal), 0)
        dacctl.check_volts(2.5, cal25, "target voltage")
        dacctl.check_volts(-2.5, cal25, "target voltage")
        self.assertEqual(dacctl.compute_raw(2.5, cal25), 1048575)
        self.assertEqual(dacctl.compute_raw(-2.5, cal25), 0)
        for bad in (10.1, -10.1, 10.00002):
            with self.assertRaises(dacctl.UsageError):
                dacctl.check_volts(bad, cal, "target voltage")
        with self.assertRaises(dacctl.UsageError):
            dacctl.check_volts(2.6, cal25, "target voltage")

    def test_pi_decimal_scale_values(self):
        # Observed kernel sysfs values: the kernel prints the scale as a decimal
        # string (not "20000 1048575").
        self.assertEqual(dacctl.parse_scale("0.019073504"), 0.019073504)
        self.assertEqual(dacctl.parse_scale("0.076294236"), 0.076294236)
        self.assertEqual(dacctl.parse_offset("-524288"), -524288)
        self.assertEqual(dacctl.parse_offset("-131072"), -131072)

        cal20 = dacctl.Calibration(0.019073504, -524288.0, 20)
        self.assertEqual(dacctl.raw_to_voltage(524288, cal20), 0.0)
        lo, hi = dacctl.voltage_range(cal20)
        self.assertAlmostEqual(lo, -10.000009265152, places=9)
        self.assertAlmostEqual(hi, 9.999990191648, places=9)
        self.assertEqual(f"[{lo:.6f}, {hi:.6f}]", "[-10.000009, 9.999990]")
        self.assertEqual(dacctl.compute_raw(lo, cal20), 0)
        self.assertEqual(dacctl.compute_raw(hi, cal20), 1048575)
        self.assertEqual(dacctl.compute_raw(10.0, cal20), 1048575)
        self.assertEqual(dacctl.compute_raw(-10.0, cal20), 0)
        self.assertEqual(dacctl.compute_raw(2.0, cal20), 629146)
        self.assertAlmostEqual(dacctl.raw_to_voltage(629146, cal20), 2.0, delta=0.019073504 / 2000.0)
        dacctl.check_volts(10.0, cal20, "target voltage")
        dacctl.check_volts(-10.0, cal20, "target voltage")
        with self.assertRaises(dacctl.UsageError):
            dacctl.check_volts(10.1, cal20, "target voltage")

        cal18 = dacctl.Calibration(0.076294236, -131072.0, 18)
        self.assertEqual(dacctl.raw_to_voltage(131072, cal18), 0.0)
        lo, hi = dacctl.voltage_range(cal18)
        self.assertAlmostEqual(lo, -10.000038100992, places=9)
        self.assertAlmostEqual(hi, 9.999961806756, places=9)
        self.assertEqual(f"[{lo:.6f}, {hi:.6f}]", "[-10.000038, 9.999962]")
        self.assertEqual(dacctl.compute_raw(lo, cal18), 0)
        self.assertEqual(dacctl.compute_raw(hi, cal18), 262143)
        self.assertEqual(dacctl.compute_raw(10.0, cal18), 262143)
        self.assertEqual(dacctl.compute_raw(-10.0, cal18), 0)
        self.assertEqual(dacctl.compute_raw(-5.0, cal18), 65536)
        self.assertAlmostEqual(dacctl.raw_to_voltage(65536, cal18), -5.0, delta=0.076294236 / 2000.0)
        dacctl.check_volts(10.0, cal18, "target voltage")
        dacctl.check_volts(-10.0, cal18, "target voltage")
        with self.assertRaises(dacctl.UsageError):
            dacctl.check_volts(10.1, cal18, "target voltage")

    def test_parse_scale_and_offset(self):
        self.assertAlmostEqual(dacctl.parse_scale("20000 1048575"), 20000.0 / 1048575.0, places=15)
        self.assertAlmostEqual(dacctl.parse_scale("5000 1048575"), 5000.0 / 1048575.0, places=15)
        self.assertAlmostEqual(dacctl.parse_scale("0.019073486"), 0.019073486)
        for bad in ("", "   ", "garbage", "20000 0", "-20000 1048575", "0 1", "nan", "inf", "1 2 3"):
            with self.subTest(bad=bad):
                self.assertIsNone(dacctl.parse_scale(bad))
        self.assertEqual(dacctl.parse_offset("-524288"), -524288)
        self.assertEqual(dacctl.parse_offset("0"), 0)
        for bad in ("", "garbage", "nan", "inf"):
            with self.subTest(bad=bad):
                self.assertIsNone(dacctl.parse_offset(bad))

    def test_plan_ramp_slow_single_lsb(self):
        cal = dacctl.default_calibration(20)
        lsb = cal.scale_mv / 1000.0
        speed = lsb  # 1 LSB per second
        step, dt, num_steps = dacctl.plan_ramp(1000, 1100, speed, cal, 100000)
        self.assertEqual((step, num_steps), (1, 100))
        self.assertAlmostEqual(dt, 1.0)
        self.assertAlmostEqual(step * lsb / dt, speed)

    def test_plan_ramp_slow_uses_variable_dt(self):
        # 500 LSB/s is below the measured write rate: still 1 LSB/step, dt = 2 ms
        cal = dacctl.default_calibration(20)
        lsb = cal.scale_mv / 1000.0
        step, dt, num_steps = dacctl.plan_ramp(0, 1000, 500 * lsb, cal, 100000)
        self.assertEqual((step, num_steps), (1, 1000))
        self.assertAlmostEqual(dt, 0.002)
        self.assertLessEqual(1.0 / dt, 100000)

    def test_plan_ramp_fast_batches_multiple_lsb(self):
        cal = dacctl.default_calibration(20)
        lsb = cal.scale_mv / 1000.0
        speed = 10.0
        write_rate = 1000.0
        step, dt, num_steps = dacctl.plan_ramp(0, 1048575, speed, cal, write_rate)
        self.assertEqual(step, 525)
        self.assertEqual(num_steps, math.ceil(1048575 / 525))
        self.assertLessEqual(1.0 / dt, write_rate)  # never asks for more writes/s than measured
        lsb_per_sec = speed / lsb
        self.assertAlmostEqual(step / dt, lsb_per_sec, places=6)
        self.assertAlmostEqual(step / dt * lsb, speed, places=9)
        self.assertGreater(1.0 / dt, write_rate * 0.99)  # and uses nearly all of it

    def test_plan_ramp_fast_18bit(self):
        cal = dacctl.default_calibration(18)
        lsb = cal.scale_mv / 1000.0
        speed = 20.0
        write_rate = 5000.0
        step, dt, num_steps = dacctl.plan_ramp(0, 262143, speed, cal, write_rate)
        lsb_per_sec = speed / lsb
        self.assertEqual(step, math.ceil(lsb_per_sec / write_rate))
        self.assertGreater(step, 1)
        self.assertEqual(num_steps, math.ceil(262143 / step))
        self.assertAlmostEqual(step / dt, lsb_per_sec, places=6)
        self.assertLessEqual(1.0 / dt, write_rate)

    def test_plan_ramp_edges(self):
        cal = dacctl.default_calibration(20)
        self.assertEqual(dacctl.plan_ramp(5, 5, 1.0, cal, 1000), (0, 0.0, 0))
        # Downward ramp is symmetric.
        up = dacctl.plan_ramp(1000, 1100, 1.0, cal, 1000)
        down = dacctl.plan_ramp(1100, 1000, 1.0, cal, 1000)
        self.assertEqual(up[0], down[0])
        self.assertEqual(up[2], down[2])
        self.assertAlmostEqual(up[1], down[1])
        # Absurdly high speed must not raise OverflowError; one write of the whole span.
        step, dt, num_steps = dacctl.plan_ramp(0, 1000, 1e308, cal, 1000)
        self.assertEqual((step, num_steps), (1000, 1))
        self.assertEqual(dt, 0.0)
        # A step never exceeds the whole span.
        step, dt, num_steps = dacctl.plan_ramp(0, 10, 1000.0, cal, 1000)
        self.assertEqual((step, num_steps), (10, 1))

    def test_docstring_notes_ramp_powerdown_exception(self):
        doc = " ".join(dacctl.__doc__.split())
        self.assertIn("returns early", doc)
        self.assertIn("powered-down", doc)

    def test_label_parsing_and_unknown_model(self):
        self.assertEqual(dacctl.parse_label("ad5780_0"), ("ad5780", 0))
        self.assertEqual(dacctl.parse_label("ad5791_12"), ("ad5791", 12))
        self.assertEqual(dacctl.bits_for_label("ad5780_0"), 18)
        self.assertEqual(dacctl.bits_for_label("ad5791_12"), 20)
        for bad in ("ad5792_0", "ads1115_0", "ad5791", "ad5791_", "ad5791_x", "ad5791_0_1", "xad5791_0", ""):
            with self.subTest(bad=bad):
                self.assertIsNone(dacctl.parse_label(bad))
                with self.assertRaises(ValueError):
                    dacctl.bits_for_label(bad)

    def test_checks_reject_bad_values(self):
        cal = dacctl.default_calibration(20)
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(dacctl.UsageError):
                dacctl.check_volts(bad, cal, "target voltage")
            with self.assertRaises(dacctl.UsageError):
                dacctl.check_speed(bad)
        for bad in (-10.0001, 10.0001):
            with self.assertRaises(dacctl.UsageError):
                dacctl.check_volts(bad, cal, "target voltage")
        for bad in (0.0, -1.0):
            with self.assertRaises(dacctl.UsageError):
                dacctl.check_speed(bad)
        dacctl.check_volts(-10.0, cal, "target voltage")
        dacctl.check_volts(10.0, cal, "target voltage")
        dacctl.check_speed(0.001)


class FakeSysfsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="dacctl-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._next = 0
        self.dev0 = self.add_device("ad5791_0", raw=524288)
        self.dev1 = self.add_device("ad5780_1", raw=131072)

    def add_device(self, label, raw=0, powerdown="0", mode="three_state", modes=MODES, scale="auto", offset="auto"):
        path = self.root / f"iio_device{self._next}"  # ":" is illegal in Windows paths
        self._next += 1
        path.mkdir()
        (path / "label").write_text(label + "\n")
        (path / RAW_ATTR).write_text(str(raw) + "\n")
        (path / "out_voltage_powerdown").write_text(str(powerdown) + "\n")
        (path / "out_voltage_powerdown_mode").write_text(mode + "\n")
        (path / "out_voltage_powerdown_mode_available").write_text(modes + "\n")
        bits = dacctl.BITS_BY_MODEL.get(label.split("_")[0])
        if scale == "auto":
            scale = f"20000 {(1 << bits) - 1}" if bits else "1 1"
        if offset == "auto":
            offset = str(-(1 << (bits - 1))) if bits else "0"
        if scale is not None:
            (path / "out_voltage_scale").write_text(str(scale) + "\n")
        if offset is not None:
            (path / "out_voltage_offset").write_text(str(offset) + "\n")
        return path

    def attr(self, dev_path, name):
        return (dev_path / name).read_text().strip()

    def set_attr(self, dev_path, name, text):
        (dev_path / name).write_text(str(text))

    def run_cli(self, *args, root=None):
        argv = ([] if root is None else ["--sysfs-root", str(root)]) + [str(a) for a in args]
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = dacctl.main(argv)
        except SystemExit as e:  # argparse usage errors
            code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def run_proc(self, *args, env=None):
        cmd = [sys.executable, str(DACCTL_PY)] + [str(a) for a in args]
        return subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60
        )


class DiscoveryTest(FakeSysfsTest):
    def test_find_device_by_channel(self):
        dev = dacctl.find_device(str(self.root), 0)
        self.assertEqual((dev.label, dev.bits, Path(dev.path).name), ("ad5791_0", 20, "iio_device0"))
        self.assertAlmostEqual(dev.cal.scale_mv, 20000.0 / 1048575.0, places=15)
        self.assertEqual(dev.cal.offset, -524288.0)
        dev = dacctl.find_device(str(self.root), 1)
        self.assertEqual((dev.label, dev.bits, Path(dev.path).name), ("ad5780_1", 18, "iio_device1"))
        self.assertAlmostEqual(dev.cal.scale_mv, 20000.0 / 262143.0, places=12)
        self.assertEqual(dev.cal.offset, -131072.0)

    def test_find_device_accepts_real_iio_colon_names(self):
        # Real sysfs uses iio:deviceN; ":" cannot appear in Windows dir names, so skip there.
        if os.name == "nt":
            self.skipTest("colon is not allowed in Windows directory names")
        path = self.root / "iio:device7"
        path.mkdir()
        (path / "label").write_text("ad5791_7\n")
        dev = dacctl.find_device(str(self.root), 7)
        self.assertEqual(dev.label, "ad5791_7")
        self.assertEqual(dev.bits, 20)

    def test_find_device_ignores_non_dac_entries(self):
        self.add_device("ads1115_2")  # unknown model prefix
        (self.root / "iio_device99").mkdir()  # no label file
        (self.root / "not-a-device").mkdir()
        (self.root / "iio_device98").write_text("not a directory\n")
        (self.root / "ad5791_4").mkdir()  # a directory with no label file (e.g. a stray config dir)
        self.assertEqual(dacctl.find_device(str(self.root), 0).label, "ad5791_0")
        self.assertEqual(dacctl.find_device(str(self.root), 1).label, "ad5780_1")
        with self.assertRaises(dacctl.DeviceError) as ctx:
            dacctl.find_device(str(self.root), 2)  # ads1115_2 is not an AD5780/AD5791
        msg = str(ctx.exception)
        self.assertIn("no AD5780/AD5791 DAC with channel 2", msg)
        self.assertIn("ads1115_2", msg)  # tells the user what labels were seen
        code, out, err = self.run_cli("-c", "2", "read", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("channel 2", err)
        self.assertNotIn("Traceback", err)

    def test_find_device_not_found_and_missing_root(self):
        with self.assertRaises(dacctl.DeviceError) as ctx:
            dacctl.find_device(str(self.root), 7)
        msg = str(ctx.exception)
        self.assertIn("no AD5780/AD5791 DAC with channel 7", msg)
        self.assertIn("ad5791_0", msg)
        with self.assertRaises(dacctl.DeviceError) as ctx:
            dacctl.find_device(str(self.root / "missing"), 0)
        self.assertIn("cannot list", str(ctx.exception))
        code, out, err = self.run_cli("-c", "7", "read", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("channel 7", err)
        self.assertNotIn("Traceback", err)

    def test_find_device_ambiguous(self):
        self.add_device("ad5780_0", raw=0)
        with self.assertRaises(dacctl.DeviceError) as ctx:
            dacctl.find_device(str(self.root), 0)
        msg = str(ctx.exception)
        self.assertIn("ambiguous", msg)
        self.assertIn("ad5791_0", msg)
        self.assertIn("ad5780_0", msg)
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("ambiguous", err)
        self.assertNotIn("Traceback", err)


class CommandTest(FakeSysfsTest):
    def test_set_writes_raw_and_prints_device(self):
        code, out, err = self.run_cli("-c", "1", "set", "1.234", root=self.root)
        self.assertEqual((code, err), (0, ""))
        cal = dacctl.find_device(str(self.root), 1).cal
        expected = dacctl.compute_raw(1.234, cal)
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), str(expected))
        self.assertIn("1.234000 V", out)
        self.assertIn(f"raw={expected}", out)
        self.assertIn("ad5780_1", out)
        self.assertIn(str(self.dev1), out)
        self.assertNotIn("powered down", out)

        code, out, err = self.run_cli("-c", "0", "set", "-10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "0")
        code, out, err = self.run_cli("-c", "0", "set", "9.99999", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1048575")

    def test_set_rejects_out_of_range_and_non_finite(self):
        before = self.attr(self.dev0, RAW_ATTR)
        for bad in ("10.1", "-10.1", "nan", "inf", "1e309"):
            with self.subTest(bad=bad):
                code, out, err = self.run_cli("-c", "0", "set", bad, root=self.root)
                self.assertEqual(code, 2)
                self.assertIn("Error:", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(out, "")
                self.assertEqual(self.attr(self.dev0, RAW_ATTR), before)
        # "-inf" looks like an option to argparse unless passed after "--"
        code, out, err = self.run_cli("-c", "0", "set", "--", "-inf", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("finite", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), before)
        # argparse rejects non-numbers before any device access
        code, out, err = self.run_cli("-c", "0", "set", "abc", root=self.root)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), before)

    def test_out_of_range_message_shows_precise_value(self):
        code, out, err = self.run_cli("-c", "0", "set", "10.00002", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("target voltage 10.00002 V is out of range", err)
        code, out, err = self.run_cli("-c", "0", "set", "10.1", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("target voltage 10.1 V is out of range", err)
        code, out, err = self.run_cli("-c", "0", "ramp", "10.00002", "1000", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("target voltage 10.00002 V is out of range", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "524288")

    def test_setraw_valid_and_range(self):
        cal0 = dacctl.find_device(str(self.root), 0).cal
        code, out, err = self.run_cli("-c", "0", "setraw", "0", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "0")
        self.assertIn(f"{dacctl.raw_to_voltage(0, cal0):.6f} V", out)
        code, out, err = self.run_cli("-c", "0", "setraw", "1048575", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1048575")
        self.assertIn(f"{dacctl.raw_to_voltage(1048575, cal0):.6f} V", out)
        code, out, err = self.run_cli("-c", "0", "setraw", "0", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "0")  # no stale trailing digits

        before = self.attr(self.dev1, RAW_ATTR)
        for bad in ("262144", "-1", "1048575"):
            with self.subTest(bad=bad):
                code, out, err = self.run_cli("-c", "1", "setraw", bad, root=self.root)
                self.assertEqual(code, 2)
                self.assertIn("out of range", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.attr(self.dev1, RAW_ATTR), before)
        code, out, err = self.run_cli("-c", "1", "setraw", "262143", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), "262143")
        code, out, err = self.run_cli("-c", "1", "setraw", "abc", root=self.root)
        self.assertEqual(code, 2)
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), "262143")

    def test_read(self):
        cal1 = dacctl.find_device(str(self.root), 1).cal
        self.set_attr(self.dev1, RAW_ATTR, 262143)
        code, out, err = self.run_cli("-c", "1", "read", root=self.root)
        self.assertEqual((code, err), (0, ""))
        expected = dacctl.raw_to_voltage(262143, cal1)
        self.assertIn(f"{expected:.6f} V (raw=262143)", out)
        self.assertIn("ad5780_1", out)
        self.assertIn(str(self.dev1), out)

        cal0 = dacctl.find_device(str(self.root), 0).cal
        self.set_attr(self.dev0, RAW_ATTR, 524288)
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        expected = dacctl.raw_to_voltage(524288, cal0)
        self.assertIn(f"{expected:.6f} V (raw=524288)", out)
        self.assertIn("ad5791_0", out)

    def test_read_invalid_device_value_is_clean_error(self):
        self.set_attr(self.dev0, RAW_ATTR, "not-a-number")
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("invalid out_voltage0_raw", err)
        self.assertNotIn("Traceback", err)

    def test_missing_or_unwritable_attribute_is_clean_error(self):
        (self.dev0 / RAW_ATTR).unlink()
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("cannot read out_voltage0_raw", err)
        self.assertNotIn("Traceback", err)
        (self.dev0 / RAW_ATTR).mkdir()  # opening a directory for writing fails
        code, out, err = self.run_cli("-c", "0", "set", "1", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("cannot write out_voltage0_raw", err)
        self.assertNotIn("Traceback", err)

    def test_verbose_prints_device_selection(self):
        code, out, err = self.run_cli("-v", "-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Using", out)
        self.assertIn("label=ad5791_0", out)
        self.assertIn("bits=20", out)
        self.assertIn("scale_mv=", out)
        self.assertIn("offset=-524288", out)
        self.assertNotIn("falling back", out)

    def test_power_get_set_invalid(self):
        code, out, err = self.run_cli("-c", "0", "power", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Current power status: UP", out)
        self.assertIn("Available modes: UP, DOWN", out)

        code, out, err = self.run_cli("-c", "0", "power", "down", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "1")
        self.assertIn("DOWN", out)

        code, out, err = self.run_cli("-c", "0", "power", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Current power status: DOWN", out)

        code, out, err = self.run_cli("-c", "0", "power", "UP", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "0")

        code, out, err = self.run_cli("-c", "0", "power", "sideways", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("not in available", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "0")

        self.set_attr(self.dev0, "out_voltage_powerdown", 7)
        code, out, err = self.run_cli("-c", "0", "power", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("unexpected out_voltage_powerdown", err)

    def test_mode_get_set_invalid(self):
        code, out, err = self.run_cli("-c", "0", "mode", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Current powerdown mode: three_state", out)
        self.assertIn(f"Available modes: {MODES}", out)

        code, out, err = self.run_cli("-c", "0", "mode", "6kohm_to_gnd", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown_mode"), "6kohm_to_gnd")

        code, out, err = self.run_cli("-c", "0", "mode", "bogus", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("not in available", err)
        self.assertIn("6kohm_to_gnd", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown_mode"), "6kohm_to_gnd")

    def test_reset_powers_down_writes_zero_volts_and_powers_up(self):
        dev = dacctl.find_device(str(self.root), 0)
        zero_raw = dacctl.compute_raw(0.0, dev.cal)
        with mock.patch.object(dacctl, "write_attr") as write_attr, \
                mock.patch.object(dacctl.time, "sleep") as sleep, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = dacctl.cmd_reset(None, dev)
        self.assertEqual(code, 0)
        self.assertEqual(write_attr.call_args_list, [
            mock.call(dev, "out_voltage_powerdown", 1),
            mock.call(dev, "out_voltage0_raw", zero_raw),
            mock.call(dev, "out_voltage_powerdown", 0),
        ])
        sleep.assert_called_once_with(0.1)
        text = out.getvalue()
        self.assertIn("0 V", text)
        self.assertIn(f"raw={zero_raw}", text)
        self.assertIn("powered up", text)

    def test_reset_cli_sets_zero_volts_and_power_up(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        zero_raw = dacctl.compute_raw(0.0, cal)
        self.set_attr(self.dev0, "out_voltage_powerdown", "1")
        self.set_attr(self.dev0, RAW_ATTR, 588985)
        with mock.patch.object(dacctl.time, "sleep"):
            code, out, err = self.run_cli("-c", "0", "reset", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(zero_raw))
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "0")
        self.assertIn("0 V", out)
        self.assertIn(f"raw={zero_raw}", out)
        self.assertIn("ad5791_0", out)


class PowerdownEnableTest(FakeSysfsTest):
    def test_set_enables_powerdown_output(self):
        self.set_attr(self.dev0, "out_voltage_powerdown", "1")
        self.set_attr(self.dev0, RAW_ATTR, "0")
        cal = dacctl.find_device(str(self.root), 0).cal
        code, out, err = self.run_cli("-c", "0", "set", "1.0", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "0")
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(dacctl.compute_raw(1.0, cal)))
        self.assertIn("powered down", out)
        self.assertIn("enabled", out)
        code, out, err = self.run_cli("-c", "0", "power", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Current power status: UP", out)

    def test_setraw_enables_powerdown_output(self):
        self.set_attr(self.dev1, "out_voltage_powerdown", "1")
        code, out, err = self.run_cli("-c", "1", "setraw", "100", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev1, "out_voltage_powerdown"), "0")
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), "100")
        self.assertIn("powered down", out)
        self.assertIn("enabled", out)

    def test_ramp_enables_powerdown_output_before_writing(self):
        cal = dacctl.find_device(str(self.root), 1).cal
        lsb = cal.scale_mv / 1000.0
        self.set_attr(self.dev1, "out_voltage_powerdown", "1")
        self.set_attr(self.dev1, RAW_ATTR, "0")
        target = dacctl.raw_to_voltage(300, cal)
        code, out, err = self.run_cli("-c", "1", "ramp", repr(target), repr(1000 * lsb), root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev1, "out_voltage_powerdown"), "0")
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), "300")
        self.assertIn("powered down", out)
        self.assertIn("enabled", out)
        self.assertIn("RAMP STATISTICS", out)

    def test_already_at_target_does_not_enable_output(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        self.set_attr(self.dev0, "out_voltage_powerdown", "1")
        self.set_attr(self.dev0, RAW_ATTR, str(dacctl.compute_raw(0.0, cal)))
        code, out, err = self.run_cli("-c", "0", "ramp", "0", "1", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "1")
        self.assertIn("RAMP not executed", out)

    def test_read_power_mode_leave_powerdown_alone(self):
        self.set_attr(self.dev0, "out_voltage_powerdown", "1")
        self.set_attr(self.dev0, RAW_ATTR, "524288")
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("(raw=524288)", out)
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "1")
        code, out, err = self.run_cli("-c", "0", "power", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Current power status: DOWN", out)
        code, out, err = self.run_cli("-c", "0", "mode", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("Current powerdown mode: three_state", out)
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "1")

    def test_invalid_powerdown_value_fails_cleanly(self):
        self.set_attr(self.dev0, "out_voltage_powerdown", "abc")
        self.set_attr(self.dev0, RAW_ATTR, "1234")
        code, out, err = self.run_cli("-c", "0", "set", "1.0", root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("unexpected out_voltage_powerdown", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1234")
        self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "abc")
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("(raw=1234)", out)


class CalibrationTest(FakeSysfsTest):
    def test_10v_supply_attrs_drive_range_and_conversion(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        lo, hi = dacctl.voltage_range(cal)
        self.assertLess(hi, 10.0)
        self.assertGreater(hi, 9.9999)
        self.assertLess(lo, -10.0)
        self.assertGreater(lo, -10.0001)

        code, out, err = self.run_cli("-c", "0", "set", "2.0", root=self.root)
        self.assertEqual((code, err), (0, ""))
        raw = dacctl.compute_raw(2.0, cal)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(raw))
        self.assertAlmostEqual(dacctl.raw_to_voltage(raw, cal), 2.0, delta=cal.scale_mv / 2000.0)
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn(f"{dacctl.raw_to_voltage(raw, cal):.6f} V", out)

        # Nominal rails (+/-10 V) are within one LSB of the kernel range and clamp to the end codes.
        code, out, err = self.run_cli("-c", "0", "set", "10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1048575")
        code, out, err = self.run_cli("-c", "0", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn(f"{dacctl.raw_to_voltage(1048575, cal):.6f} V (raw=1048575)", out)
        code, out, err = self.run_cli("-c", "0", "set", "-10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "0")

        before = self.attr(self.dev0, RAW_ATTR)
        for bad in ("10.1", "-10.1", "10.00002"):
            with self.subTest(bad=bad):
                code, out, err = self.run_cli("-c", "0", "set", bad, root=self.root)
                self.assertEqual(code, 2)
                self.assertIn("out of range", err)
                self.assertEqual(self.attr(self.dev0, RAW_ATTR), before)

    def test_2_5v_supplies_restrict_range(self):
        dev2 = self.add_device("ad5791_2", raw=524288, scale="5000 1048575", offset="-524288")
        cal = dacctl.find_device(str(self.root), 2).cal
        lo, hi = dacctl.voltage_range(cal)
        self.assertAlmostEqual(lo, -2.5000023842, places=6)
        self.assertAlmostEqual(hi, 2.4999976158, places=6)

        code, out, err = self.run_cli("-c", "2", "set", "2.0", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(dev2, RAW_ATTR), "943718")
        code, out, err = self.run_cli("-c", "2", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("2.000000 V", out)

        code, out, err = self.run_cli("-c", "2", "set", "-2.4", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "20972")

        # 3.0 V would be wrong/dangerous with 2.5 V supplies: rejected before writing.
        self.set_attr(dev2, RAW_ATTR, "943718")
        code, out, err = self.run_cli("-c", "2", "set", "3.0", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range", err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "943718")

        # The nominal +/-2.5 V rails are accepted (one LSB slack) and clamp to the end codes.
        code, out, err = self.run_cli("-c", "2", "set", "2.5", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "1048575")
        code, out, err = self.run_cli("-c", "2", "set", "-2.5", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "0")
        self.set_attr(dev2, RAW_ATTR, "943718")
        code, out, err = self.run_cli("-c", "2", "set", "2.6", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range", err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "943718")

        # Raw writes are unaffected and report the real voltage span.
        code, out, err = self.run_cli("-c", "2", "setraw", "1048575", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "1048575")
        self.assertIn("2.499998 V", out)

    def test_pi_decimal_scale_attrs_end_to_end(self):
        # Observed kernel sysfs values: decimal scale strings, not "val den".
        dev2 = self.add_device("ad5791_2", raw=524288, scale="0.019073504", offset="-524288")
        dev3 = self.add_device("ad5780_3", raw=131072, scale="0.076294236", offset="-131072")
        cal20 = dacctl.find_device(str(self.root), 2).cal
        cal18 = dacctl.find_device(str(self.root), 3).cal
        self.assertEqual(cal20.scale_mv, 0.019073504)
        self.assertEqual(cal20.offset, -524288.0)
        self.assertEqual(cal18.scale_mv, 0.076294236)
        self.assertEqual(cal18.offset, -131072.0)

        # AD5791: -v prints the parsed values; read at midscale is 0 V.
        code, out, err = self.run_cli("-v", "-c", "2", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("scale_mv=0.019073504, offset=-524288", out)
        self.assertNotIn("falling back", out)
        self.assertIn("0.000000 V (raw=524288)", out)

        # AD5791 rails clamp to the end codes; beyond one LSB is rejected with the kernel range.
        code, out, err = self.run_cli("-c", "2", "set", "10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "1048575")
        code, out, err = self.run_cli("-c", "2", "read", root=self.root)
        self.assertIn("9.999990 V (raw=1048575)", out)
        code, out, err = self.run_cli("-c", "2", "set", "-10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "0")
        code, out, err = self.run_cli("-c", "2", "read", root=self.root)
        self.assertIn("-10.000009 V (raw=0)", out)
        for bad in ("10.1", "-10.1"):
            with self.subTest(bad=bad):
                code, out, err = self.run_cli("-c", "2", "set", bad, root=self.root)
                self.assertEqual(code, 2)
                self.assertIn("out of range [-10.000009, 9.999990] V", err)

        # AD5791 set/read mapping at 2.0 V: raw 629146, read-back 2.000009 V (within half an LSB).
        code, out, err = self.run_cli("-c", "2", "set", "2.0", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev2, RAW_ATTR), "629146")
        code, out, err = self.run_cli("-c", "2", "read", root=self.root)
        self.assertEqual(code, 0, err)
        expected = f"{dacctl.raw_to_voltage(629146, cal20):.6f} V (raw=629146)"
        self.assertIn(expected, out)
        self.assertIn("2.000009 V (raw=629146)", out)
        self.assertAlmostEqual(dacctl.raw_to_voltage(629146, cal20), 2.0, delta=cal20.scale_mv / 2000.0)

        # AD5780: range endpoints, rails clamp to 0 / 262143, and a set/read mapping at -5.0 V.
        code, out, err = self.run_cli("-c", "3", "set", "10.1", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range [-10.000038, 9.999962] V", err)
        code, out, err = self.run_cli("-c", "3", "set", "10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev3, RAW_ATTR), "262143")
        code, out, err = self.run_cli("-c", "3", "read", root=self.root)
        self.assertIn("9.999962 V (raw=262143)", out)
        code, out, err = self.run_cli("-c", "3", "set", "-10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev3, RAW_ATTR), "0")
        code, out, err = self.run_cli("-c", "3", "read", root=self.root)
        self.assertIn("-10.000038 V (raw=0)", out)
        code, out, err = self.run_cli("-c", "3", "set", "-5.0", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev3, RAW_ATTR), "65536")
        code, out, err = self.run_cli("-c", "3", "read", root=self.root)
        self.assertIn("raw=65536", out)
        self.assertAlmostEqual(dacctl.raw_to_voltage(65536, cal18), -5.0, delta=cal18.scale_mv / 2000.0)

    def test_missing_attrs_fall_back_to_10v_mapping(self):
        dev3 = self.add_device("ad5780_3", raw=131072, scale=None, offset=None)
        cal = dacctl.find_device(str(self.root), 3).cal
        fallback = dacctl.default_calibration(18)
        self.assertEqual(cal.scale_mv, fallback.scale_mv)
        self.assertEqual(cal.offset, fallback.offset)
        lo, hi = dacctl.voltage_range(cal)
        self.assertAlmostEqual(lo, -10.0, places=12)
        self.assertAlmostEqual(hi, 10.0, places=12)

        code, out, err = self.run_cli("-v", "-c", "3", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("falling back", out)
        self.assertIn("0.000038 V", out)
        code, out, err = self.run_cli("-c", "3", "read", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertNotIn("falling back", out)

        code, out, err = self.run_cli("-c", "3", "set", "10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev3, RAW_ATTR), "262143")
        code, out, err = self.run_cli("-c", "3", "set", "-10", root=self.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.attr(dev3, RAW_ATTR), "0")
        code, out, err = self.run_cli("-c", "3", "set", "10.0001", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range", err)

    def test_unparseable_attrs_fall_back_to_10v_mapping(self):
        fallback = dacctl.default_calibration(20)
        bad_attrs = [("20000 0", "-524288"), ("garbage", "nope"), ("-20000 1048575", "-524288")]
        for i, (scale, offset) in enumerate(bad_attrs):
            with self.subTest(scale=scale, offset=offset):
                label = f"ad5791_{4 + i}"
                self.add_device(label, raw=524288, scale=scale, offset=offset)
                cal = dacctl.find_device(str(self.root), 4 + i).cal
                self.assertEqual(cal.scale_mv, fallback.scale_mv)
                self.assertEqual(cal.offset, fallback.offset)
                code, out, err = self.run_cli("-v", "-c", str(4 + i), "read", root=self.root)
                self.assertEqual(code, 0, err)
                self.assertIn("falling back", out)

    def test_fallback_attribute_names_are_used(self):
        dev6 = self.add_device("ad5791_6", raw=524288, scale=None, offset=None)
        (dev6 / "out_voltage0_scale").write_text("5000 1048575\n")
        (dev6 / "out_voltage0_offset").write_text("-524288\n")
        cal = dacctl.find_device(str(self.root), 6).cal
        self.assertAlmostEqual(cal.scale_mv, 5000.0 / 1048575.0, places=15)
        self.assertEqual(cal.offset, -524288.0)
        code, out, err = self.run_cli("-c", "6", "set", "3.0", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range", err)

        # Shared-by-type names win when both exist.
        dev7 = self.add_device("ad5791_7", raw=524288, scale=None, offset=None)
        (dev7 / "out_voltage_scale").write_text("20000 1048575\n")
        (dev7 / "out_voltage_offset").write_text("-524288\n")
        (dev7 / "out_voltage0_scale").write_text("5000 1048575\n")
        (dev7 / "out_voltage0_offset").write_text("-262144\n")
        cal = dacctl.find_device(str(self.root), 7).cal
        self.assertAlmostEqual(cal.scale_mv, 20000.0 / 1048575.0, places=15)
        self.assertEqual(cal.offset, -524288.0)


class RampTest(FakeSysfsTest):
    def test_ramp_rejects_bad_speed_and_target(self):
        self.set_attr(self.dev0, RAW_ATTR, "524288")
        cases = [
            ("1", "0"),
            ("1", "-0.5"),
            ("1", "nan"),
            ("1", "inf"),
            ("-1", "0"),
            ("nan", "1"),
            ("10.5", "1"),
            ("-10.5", "1"),
        ]
        for voltage, speed in cases:
            with self.subTest(voltage=voltage, speed=speed):
                code, out, err = self.run_cli("-c", "0", "ramp", voltage, speed, root=self.root)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("Error:"), err)
                self.assertNotIn("Traceback", err)
                # rejected before any sysfs write, including the calibration writes
                self.assertEqual(self.attr(self.dev0, RAW_ATTR), "524288")
        # "-inf" needs "--" so argparse hands it to the speed check
        code, out, err = self.run_cli("-c", "0", "ramp", "--", "1", "-inf", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("finite", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "524288")

    def test_ramp_rejects_absurdly_slow_speed(self):
        self.set_attr(self.dev0, RAW_ATTR, "524288")
        self.set_attr(self.dev0, "out_voltage_powerdown", "1")  # must stay untouched
        for speed in ("1e-16", "5e-324", "1e-12"):
            with self.subTest(speed=speed):
                code, out, err = self.run_cli("-c", "0", "ramp", "0.0001", speed, root=self.root)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("Error:"), err)
                self.assertIn("ramp too slow", err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(out, "")
                # rejected before enabling the output or writing/calibrating anything
                self.assertEqual(self.attr(self.dev0, RAW_ATTR), "524288")
                self.assertEqual(self.attr(self.dev0, "out_voltage_powerdown"), "1")

    def test_ramp_same_raw_does_nothing(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        current = dacctl.compute_raw(0.0, cal)
        self.set_attr(self.dev0, RAW_ATTR, str(current))
        for target in ("0", "0.000001"):  # the second rounds to the same raw code
            with self.subTest(target=target):
                code, out, err = self.run_cli("-c", "0", "ramp", target, "1", root=self.root)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Already at", out)
                self.assertIn("RAMP not executed", out)
                self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(current))

    def test_ramp_short_single_lsb_steps(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        lsb = cal.scale_mv / 1000.0
        start_raw = 524288
        target_raw = start_raw + 3
        self.set_attr(self.dev0, RAW_ATTR, str(start_raw))
        speed = 1000 * lsb  # 1000 LSB/s: three 1 ms steps, well below the fake write rate
        target = dacctl.raw_to_voltage(target_raw, cal)
        code, out, err = self.run_cli("-v", "-c", "0", "ramp", repr(target), repr(speed), root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(target_raw))
        self.assertIn("step=1 LSB, 3 steps", out)
        self.assertIn("Total steps:       3", out)
        self.assertIn(f"raw={target_raw}", out)
        self.assertIn("Final output:", out)
        self.assertIn("Calibration on", out)
        self.assertIn("Plan:", out)
        self.assertNotIn("Interrupted", out)

    def test_ramp_many_steps_output_stays_small(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        target = dacctl.raw_to_voltage(1048575, cal)
        self.set_attr(self.dev0, RAW_ATTR, "0")
        code, out, err = self.run_cli("-c", "0", "ramp", repr(target), "1000", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1048575")
        lines = out.splitlines()
        self.assertLessEqual(len(lines), 25, out)
        progress = [line for line in lines if line.startswith("  ")]
        self.assertLessEqual(len(progress), dacctl.PROGRESS_LINES)
        self.assertFalse(any(re.match(r"\s*step\s+\d+:", line) for line in lines), out)
        self.assertIn("=== RAMP STATISTICS ===", lines)
        steps = int(next(line for line in lines if line.startswith(" Total steps:")).split(":")[1])
        self.assertGreater(steps, 1, out)
        self.assertNotIn("\u2192", out)
        self.assertIn(f"Final output:      {dacctl.raw_to_voltage(1048575, cal):.6f} V (raw=1048575)", out)
        self.assertIn("Sysfs writes/sec:", out)
        self.assertIn("Achieved rate:", out)
        self.assertIn("ad5791_0", out)

    def test_ramp_to_nominal_rails_clamps_to_endpoints(self):
        cal = dacctl.find_device(str(self.root), 0).cal
        self.set_attr(self.dev0, RAW_ATTR, "524288")
        code, out, err = self.run_cli("-c", "0", "ramp", "10", "1000", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "1048575")
        self.assertIn(f"Final output:      {dacctl.raw_to_voltage(1048575, cal):.6f} V (raw=1048575)", out)
        code, out, err = self.run_cli("-c", "0", "ramp", "-10", "1000", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "0")
        self.assertIn(f"Final output:      {dacctl.raw_to_voltage(0, cal):.6f} V (raw=0)", out)
        # Beyond the one-LSB slack is still rejected before writing.
        self.set_attr(self.dev0, RAW_ATTR, "524288")
        code, out, err = self.run_cli("-c", "0", "ramp", "10.1", "1000", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("out of range", err)
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), "524288")

    def test_ramp_down_ends_exactly_on_target_raw(self):
        cal = dacctl.find_device(str(self.root), 1).cal
        self.set_attr(self.dev1, RAW_ATTR, "262143")
        code, out, err = self.run_cli("-c", "1", "ramp", "-10", "1000", root=self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.attr(self.dev1, RAW_ATTR), "0")
        self.assertIn(f"Final output:      {dacctl.raw_to_voltage(0, cal):.6f} V (raw=0)", out)
        self.assertIn("ad5780_1", out)

    def test_ramp_keyboard_interrupt_reports_last_written_raw(self):
        start_raw = 524288
        target_raw = start_raw + 3
        self.set_attr(self.dev0, RAW_ATTR, str(start_raw))
        dev = dacctl.find_device(str(self.root), 0)
        cal = dev.cal
        args = argparse.Namespace(
            voltage=dacctl.raw_to_voltage(target_raw, cal),
            speed=1000 * cal.scale_mv / 1000.0,
            verbose=False,
        )
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(dacctl.time, "sleep", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = dacctl.cmd_ramp(args, dev)
        self.assertEqual(code, 130)
        self.assertIn("Interrupted at raw=524288", err.getvalue())
        self.assertIn("0/3 steps done", err.getvalue())
        self.assertEqual(self.attr(self.dev0, RAW_ATTR), str(start_raw))
        self.assertNotIn("RAMP STATISTICS", out.getvalue())


class CliProcessTest(FakeSysfsTest):
    def test_help_lists_commands_and_options(self):
        res = self.run_proc("-h")
        self.assertEqual(res.returncode, 0)
        for word in ("set", "setraw", "read", "power", "mode", "reset", "ramp",
                     "-c", "--channel", "--sysfs-root", "-v", "--verbose"):
            self.assertIn(word, res.stdout)
        self.assertIn("power-cycle and set output to 0 V", res.stdout)
        self.assertNotIn("--dac", res.stdout)

    def test_sysfs_root_env_and_flag_precedence(self):
        env = dict(os.environ, DACCTL_SYSFS_ROOT=str(self.root))
        res = self.run_proc("-c", "0", "read", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("raw=524288", res.stdout)

        env_bad = dict(os.environ, DACCTL_SYSFS_ROOT=str(self.root / "missing"))
        res = self.run_proc("--sysfs-root", str(self.root), "-c", "0", "read", env=env_bad)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("raw=524288", res.stdout)

        res = self.run_proc("-c", "0", "read", env=env_bad)
        self.assertEqual(res.returncode, 1)
        self.assertIn("cannot list", res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_channel_is_required(self):
        res = self.run_proc("--sysfs-root", str(self.root), "read")
        self.assertEqual(res.returncode, 2)
        self.assertIn("-c/--channel", res.stderr)

    def test_process_exit_codes(self):
        res = self.run_proc("--sysfs-root", str(self.root), "-c", "0", "set", "nan")
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)
        res = self.run_proc("--sysfs-root", str(self.root), "-c", "0", "ramp", "1", "0")
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("Traceback", res.stderr)
        res = self.run_proc("--sysfs-root", str(self.root), "-c", "7", "read")
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("Traceback", res.stderr)


if __name__ == "__main__":
    unittest.main()
