"""Tests for tools/gen_overlay.py (device-tree overlay generator)."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GENERATOR = REPO_ROOT / "tools" / "gen_overlay.py"
DEFAULT_CHANNELS = REPO_ROOT / "channels.conf"


def expected_node(index, model, spi_hz):
    """Return the exact node block the generator should emit for one channel."""
    return (
        "\t\t\t{model}_{i}: {model}@{i} {{\n"
        '\t\t\t\tcompatible = "adi,{model}";\n'
        "\t\t\t\treg = <{i}>;\n"
        '\t\t\t\tlabel = "{model}_{i}";\n'
        "\t\t\t\tspi-max-frequency = <{hz}>;\n"
        "\t\t\t\tspi-cpha;\n"
        "\t\t\t\tvdd-supply = <&vdd>;\n"
        "\t\t\t\tvss-supply = <&vss>;\n"
        "\t\t\t}};"
    ).format(model=model, i=index, hz=spi_hz)


class OverlayGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ad57xx-overlay-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)

    def write_config(self, text, name="channels.conf"):
        path = self.tmp / name
        path.write_bytes(text.encode("utf-8"))
        return path

    def run_generator(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, str(GENERATOR)] + [str(a) for a in args],
            cwd=str(cwd or self.tmp),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def generate(self, text):
        path = self.write_config(text)
        proc = self.run_generator(path)
        self.assertEqual(proc.returncode, 0, "generator failed: %s" % proc.stderr)
        self.assertEqual(proc.stderr, "")
        return proc.stdout

    def assert_channels(self, dts, channels):
        """Check cs-gpios order and one complete node per expected channel."""
        cs_line = "\t\t\tcs-gpios = " + ", ".join("<&gpio %d 0>" % gpio for _m, gpio, _hz in channels) + ";"
        self.assertIn(cs_line + "\n", dts)
        self.assertEqual(dts.count("cs-gpios = "), 1)
        positions = []
        for index, (model, _gpio, spi_hz) in enumerate(channels):
            block = expected_node(index, model, spi_hz)
            self.assertIn(block, dts, "missing node block for channel %d (%s)" % (index, model))
            positions.append(dts.index(block))
        self.assertEqual(positions, sorted(positions), "channel nodes are not in config order")
        self.assertEqual(dts.count('compatible = "adi,'), len(channels))
        self.assertEqual(dts.count("spi-cpha;"), len(channels))
        self.assertEqual(dts.count("spi-max-frequency = <"), len(channels))
        self.assertEqual(len(re.findall(r'label = "[a-z0-9]+_[0-9]+";', dts)), len(channels))

    def test_generator_help(self):
        for flag in ("-h", "--help"):
            with self.subTest(flag=flag):
                proc = self.run_generator(flag)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stderr, "")
                self.assertIn("usage:", proc.stdout.lower())
                self.assertIn("channels_file", proc.stdout)

    def test_generator_is_executable_script(self):
        data = GENERATOR.read_bytes()
        self.assertEqual(data.split(b"\n", 1)[0], b"#!/usr/bin/env python3")
        self.assertNotIn(b"\r", data, "gen_overlay.py must use LF line endings")
        if os.name != "nt":
            self.assertTrue(os.access(str(GENERATOR), os.X_OK), "tools/gen_overlay.py must be executable")

    def test_default_channels_conf(self):
        proc = self.run_generator(DEFAULT_CHANNELS)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        dts = proc.stdout
        self.assertTrue(dts.startswith("/dts-v1/;\n/plugin/;\n\n/ {\n"))
        self.assertTrue(dts.endswith("};\n"))
        self.assertIn(
            'compatible = "brcm,bcm2835", "brcm,bcm2708", "brcm,bcm2709", "brcm,bcm2710", "brcm,bcm2711", "brcm,bcm2712";',
            dts,
        )
        self.assertIn('vdd: fixedregulator@0 {', dts)
        self.assertIn('vss: fixedregulator@1 {', dts)
        self.assertEqual(dts.count('compatible = "regulator-fixed";'), 2)
        self.assertEqual(dts.count("regulator-min-microvolt = <10000000>;"), 2)
        self.assertEqual(dts.count("regulator-max-microvolt = <10000000>;"), 2)
        self.assertEqual(dts.count('target-path = "/";'), 2)
        self.assertEqual(dts.count('vdd-supply = <&vdd>;'), 4)
        self.assertEqual(dts.count('vss-supply = <&vss>;'), 4)
        self.assert_channels(
            dts,
            [
                ("ad5791", 8, 10000000),
                ("ad5791", 7, 10000000),
                ("ad5780", 23, 10000000),
                ("ad5780", 24, 10000000),
            ],
        )
        self.assertRegex(
            dts,
            r'fragment@2 \{\n\t\ttarget = <&spi0>;\n\t\t__overlay__ \{\n'
            r'\t\t\t#address-cells = <1>;\n\t\t\t#size-cells = <0>;\n'
            r'\t\t\tstatus = "okay";'
            '\n\n\t\t\tcs-gpios = <&gpio 8 0>, <&gpio 7 0>, <&gpio 23 0>, <&gpio 24 0>;',
        )
        self.assertRegex(
            dts,
            r'fragment@3 \{\n\t\ttarget = <&spidev0>;\n\t\t__overlay__ \{\n\t\t\tstatus = "disabled";\n\t\t\};\n\t\};',
        )
        self.assertRegex(
            dts,
            r'fragment@4 \{\n\t\ttarget = <&spidev1>;\n\t\t__overlay__ \{\n\t\t\tstatus = "disabled";\n\t\t\};\n\t\};',
        )

    def test_default_channels_file_is_used_without_argument(self):
        explicit = self.run_generator(DEFAULT_CHANNELS)
        implicit = self.run_generator(cwd=tempfile.gettempdir())
        self.assertEqual(implicit.returncode, 0, implicit.stderr)
        self.assertEqual(implicit.stderr, "")
        self.assertEqual(implicit.stdout, explicit.stdout)
        self.assertIn("ad5791_0: ad5791@0 {", implicit.stdout)
        self.assertIn("ad5780_3: ad5780@3 {", implicit.stdout)

    def test_custom_channels_and_frequencies(self):
        path = self.write_config('ad5780 17 5000000\nad5791 27 1000\nad5791 5 125000000\n')
        before = set(os.listdir(str(self.tmp)))
        proc = self.run_generator(path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, '')
        dts = proc.stdout
        self.assert_channels(
            dts,
            [
                ("ad5780", 17, 5000000),
                ("ad5791", 27, 1000),
                ("ad5791", 5, 125000000),
            ],
        )
        self.assertIn("cs-gpios = <&gpio 17 0>, <&gpio 27 0>, <&gpio 5 0>;", dts)
        # The generator prints to stdout only and must not create files.
        self.assertEqual(set(os.listdir(str(self.tmp))), before)

    def test_single_channel(self):
        dts = self.generate('ad5791 0\n')
        self.assert_channels(dts, [("ad5791", 0, 10000000)])

    def test_comments_and_blank_lines(self):
        text = (
            '# leading comment\n'
            '   # indented comment\n'
            '\n'
            'ad5780 5    # channel 0\n'
            '\tad5791\t6\t20000000\t# channel 1 with a custom clock\n'
            '   \n'
            'ad5791 13\n'
            '# trailing comment without a newline'
        )
        dts = self.generate(text)
        self.assert_channels(
            dts,
            [
                ("ad5780", 5, 10000000),
                ("ad5791", 6, 20000000),
                ("ad5791", 13, 10000000),
            ],
        )
        self.assertNotIn('leading comment', dts)
        self.assertNotIn('custom clock', dts)
        self.assertNotIn('indented comment', dts)

    def test_maximum_of_eight_channels(self):
        models = ['ad5791' if i % 2 == 0 else 'ad5780' for i in range(8)]
        lines = ['%s %d %d' % (models[i], i, 1000000 + i) for i in range(8)]
        dts = self.generate('\n'.join(lines) + '\n')
        self.assert_channels(dts, [(models[i], i, 1000000 + i) for i in range(8)])
        self.assertEqual(len(re.findall(r'<&gpio [0-9]+ 0>', dts)), 8)

    def test_invalid_inputs_fail_cleanly(self):
        cases = [
            ('empty', '', 'no channels'),
            ('only comments', '# nothing here\n\n   # and here\n', 'no channels'),
            ('bad model', 'ad5792 8\n', 'model'),
            ('uppercase model', 'AD5791 8\n', 'model'),
            ('gpio too high', 'ad5791 28\n', 'cs_gpio'),
            ('gpio negative', 'ad5791 -1\n', 'cs_gpio'),
            ('gpio non-integer', 'ad5791 eight\n', 'cs_gpio'),
            ('gpio float', 'ad5791 8.0\n', 'cs_gpio'),
            ('duplicate gpio', 'ad5791 8\nad5780 8\n', 'already used'),
            ('frequency too low', 'ad5791 8 999\n', 'spi_hz'),
            ('frequency too high', 'ad5791 8 125000001\n', 'spi_hz'),
            ('frequency non-integer', 'ad5791 8 10k\n', 'spi_hz'),
            ('too few fields', 'ad5791\n', '2 or 3 fields'),
            ('too many fields', 'ad5791 8 1000000 extra\n', '2 or 3 fields'),
            ('too many channels', '\n'.join('ad5791 %d' % i for i in range(9)) + '\n', 'too many channels'),
        ]
        for name, text, needle in cases:
            with self.subTest(case=name):
                path = self.write_config(text, name='bad-%s.conf' % name.replace(' ', '-'))
                proc = self.run_generator(path)
                self.assertNotEqual(proc.returncode, 0, 'expected failure for: %s' % name)
                self.assertEqual(proc.stdout, '', 'stdout must stay empty on error: %s' % name)
                self.assertIn('gen_overlay.py: error:', proc.stderr)
                self.assertIn(needle, proc.stderr)

    def test_missing_channels_file_fails_cleanly(self):
        proc = self.run_generator(self.tmp / 'does-not-exist.conf')
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, '')
        self.assertIn('cannot read channels file', proc.stderr)


if __name__ == "__main__":
    unittest.main()
