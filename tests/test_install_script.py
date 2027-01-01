"""Smoke tests for AD57xx-Install-Script.sh and the files it installs.

These tests never install anything and need no root or hardware. They check
the script syntax and --help, the vendored driver and generator artifacts,
and exercise the pure helper functions (dkms.conf template, config.txt
detection/editing) by sourcing the script in bash.
"""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "AD57xx-Install-Script.sh"
GENERATOR = REPO_ROOT / "tools" / "gen_overlay.py"
CHANNELS = REPO_ROOT / "channels.conf"
DRIVER_DIR = REPO_ROOT / "driver"


def find_bash():
    """Locate a usable bash.

    $BASH wins. On Windows, Git for Windows' bash is preferred over
    shutil.which('bash'), because on Windows PATH may resolve 'bash' to the
    WSL launcher, which cannot read Windows-style script paths and would fail
    with 'No such file or directory'. On POSIX, shutil.which('bash') is used.
    """
    candidates = []
    env_bash = os.environ.get("BASH")
    if env_bash:
        candidates.append(env_bash)
    if os.name == "nt":
        for var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(var)
            if base:
                candidates.append(os.path.join(base, "Git", "bin", "bash.exe"))
                candidates.append(os.path.join(base, "Git", "usr", "bin", "bash.exe"))
        git = shutil.which("git")
        if git:
            git_root = os.path.dirname(os.path.dirname(git))
            candidates.append(os.path.join(git_root, "bin", "bash.exe"))
            candidates.append(os.path.join(git_root, "usr", "bin", "bash.exe"))
    which = shutil.which("bash")
    if which:
        candidates.append(which)
    for candidate in candidates:
        if not candidate or not os.path.isfile(candidate):
            continue
        if os.name == "nt" and os.path.basename(os.path.dirname(candidate)).lower() == "system32":
            continue
        return candidate
    return None


def find_shellcheck():
    return shutil.which("shellcheck") or shutil.which("shellcheck.exe")


def bash_path(path):
    """Return a forward-slash path that both MSYS bash and Python accept."""
    return str(path).replace("\\", "/")


class InstallScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bash = find_bash()
        if cls.bash is None:
            raise unittest.SkipTest("bash not found (set BASH or install Git Bash)")
        cls.script_arg = bash_path(SCRIPT)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ad57xx-install-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)

    def run_bash(self, *args, cwd=None):
        return subprocess.run(
            [self.bash] + [str(a) for a in args],
            cwd=str(cwd or self.tmp),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def source_bash(self, snippet, *args):
        """Source the installer (without running main), then run snippet with $2.. as args."""
        return self.run_bash(
            "-c",
            'source "$1" || exit 99; ' + snippet,
            "_",
            self.script_arg,
            *[bash_path(a) for a in args],
        )

    # --- syntax and static checks -------------------------------------------------

    def test_bash_syntax_check(self):
        proc = self.run_bash("-n", self.script_arg)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")

    def test_script_is_lf_and_strict(self):
        data = SCRIPT.read_bytes()
        self.assertNotIn(b"\r", data, "AD57xx-Install-Script.sh must use LF line endings")
        text = data.decode("utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("set -euo pipefail", text)

    def test_script_avoids_legacy_installer_hazards(self):
        text = SCRIPT.read_text(encoding="utf-8")
        for forbidden in (
            'raspberrypi-kernel-headers',
            '/home/',
            'analogdevicesinc/linux',
            'libiio',
            'python3-pip',
            'apt-get upgrade',
            'apt upgrade',
            'apt-get dist-upgrade',
            # --fetch-driver was removed: upstream driver sources do not match
            # the Raspberry Pi kernel (undefined spi_offload_trigger_* symbols).
            '--fetch-driver',
            'FETCH_DRIVER',
            'fetch_driver_sources',
            'download_file',
            'kernel.org',
        ):
            self.assertNotIn(forbidden, text, 'legacy installer hazard still present: %s' % forbidden)
        # The overlay must come from the generator, not from a downloaded DTS.
        self.assertIn('${SCRIPT_DIR}/tools/gen_overlay.py', text)
        self.assertIn('dtc -@ -I dts -O dtb', text)
        self.assertIn('dtoverlay=%s', text)

    def test_generator_and_driver_artifacts_are_present(self):
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(GENERATOR.is_file())
        self.assertTrue(CHANNELS.is_file())
        generator_bytes = GENERATOR.read_bytes()
        self.assertTrue(generator_bytes.startswith(b"#!/usr/bin/env python3\n"))
        self.assertNotIn(b"\r", generator_bytes)
        lines = [ln.split("#", 1)[0].strip() for ln in CHANNELS.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([ln for ln in lines if ln], ["ad5791 8", "ad5791 7", "ad5780 23", "ad5780 24"])
        for name in ('ad5791.c', 'ad5791.h', 'Makefile', 'README.md'):
            path = DRIVER_DIR / name
            self.assertTrue(path.is_file(), 'missing driver/%s' % name)
            self.assertGreater(path.stat().st_size, 0, 'empty driver/%s' % name)

    def test_vendored_driver_uses_local_header_and_portable_makefile(self):
        source = (DRIVER_DIR / "ad5791.c").read_text(encoding="utf-8")
        header = (DRIVER_DIR / "ad5791.h").read_text(encoding="utf-8")
        makefile = (DRIVER_DIR / "Makefile").read_text(encoding="utf-8")
        self.assertNotIn('<linux/iio/dac/ad5791.h>', source)
        self.assertIn('#include "ad5791.h"', source)
        self.assertIn('SPDX-License-Identifier: GPL-2.0-only', source)
        self.assertIn('SPDX-License-Identifier: GPL-2.0-only', header)
        self.assertIn('struct ad5791_platform_data', header)
        for field in ('vref_pos_mv', 'vref_neg_mv', 'use_rbuf_gain2'):
            self.assertIn(field, header)
            self.assertIn(field, source)
        self.assertIn('obj-m += ad5791.o', makefile)
        self.assertIn('KERNELRELEASE ?= $(shell uname -r)', makefile)
        self.assertIn('/lib/modules/$(KERNELRELEASE)/build', makefile)
        self.assertNotRegex(makefile, r'\b[0-9]+\.[0-9]+\.[0-9]+', 'driver/Makefile must not hardcode a kernel version')

    @unittest.skipUnless(find_shellcheck(), 'shellcheck is not installed')
    def test_shellcheck_is_clean(self):
        proc = subprocess.run(
            [find_shellcheck(), str(SCRIPT)],
            cwd=str(REPO_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    # --- CLI behaviour (no root, no installation) --------------------------------

    def test_help_exits_zero_without_root_and_lists_options(self):
        for flag in ('-h', '--help'):
            with self.subTest(flag=flag):
                proc = self.run_bash(self.script_arg, flag, cwd=tempfile.gettempdir())
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stderr, "")
                for needle in ('--channels', '-c,', '--no-apt', '--help', 'Usage:', 'ad5791', 'ad5780'):
                    self.assertIn(needle, proc.stdout, 'help is missing %r' % needle)
                self.assertNotIn('--fetch-driver', proc.stdout)
                self.assertNotIn('fetch', proc.stdout.lower())
                self.assertNotIn('kernel.org', proc.stdout)

    def test_help_does_not_validate_install_inputs(self):
        proc = self.run_bash(
            self.script_arg,
            '-c', '/nonexistent/channels.conf',
            '--no-apt',
            '--help',
            cwd=tempfile.gettempdir(),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('Usage:', proc.stdout)

    def test_unknown_option_is_a_usage_error(self):
        proc = self.run_bash(self.script_arg, '--definitely-not-an-option')
        self.assertEqual(proc.returncode, 2)
        self.assertIn('unknown option', proc.stderr)
        self.assertEqual(proc.stdout, '')

    def test_removed_fetch_driver_option_is_rejected(self):
        proc = self.run_bash(self.script_arg, '--fetch-driver')
        self.assertEqual(proc.returncode, 2)
        self.assertIn('unknown option', proc.stderr)
        self.assertEqual(proc.stdout, '')

    def test_missing_channels_argument_is_a_usage_error(self):
        proc = self.run_bash(self.script_arg, '--channels')
        self.assertEqual(proc.returncode, 2)
        self.assertIn('requires a file argument', proc.stderr)

    # --- dkms.conf template ------------------------------------------------------

    def test_write_dkms_conf_template(self):
        proc = self.source_bash('write_dkms_conf "$2"', self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        conf_path = self.tmp / 'dkms.conf'
        self.assertTrue(conf_path.is_file())
        text = conf_path.read_text(encoding='utf-8')
        lines = text.splitlines()
        self.assertIn('PACKAGE_NAME="ad5791"', lines)
        self.assertIn('PACKAGE_VERSION="1.0"', lines)
        self.assertIn('BUILT_MODULE_NAME[0]="ad5791"', lines)
        self.assertIn('AUTOINSTALL="yes"', lines)
        make_lines = [ln for ln in lines if ln.startswith('MAKE[0]=')]
        clean_lines = [ln for ln in lines if ln.startswith('CLEAN=')]
        self.assertEqual(len(make_lines), 1)
        self.assertEqual(len(clean_lines), 1)
        make_line, clean_line = make_lines[0], clean_lines[0]
        # DKMS variables must survive literally in the file: DKMS, not the
        # installer's shell, expands them at build time.
        for variable in ('kernelver', 'dkms_tree', 'PACKAGE_NAME', 'PACKAGE_VERSION'):
            self.assertIn('${%s}' % variable, make_line)
            self.assertIn('${%s}' % variable, clean_line)
        self.assertIn('KERNELRELEASE=${kernelver}', make_line)
        self.assertIn('KERNELRELEASE=${kernelver}', clean_line)
        self.assertIn('/lib/modules/${kernelver}/build', make_line)
        self.assertTrue(make_line.endswith(' modules"'), make_line)
        self.assertTrue(clean_line.endswith(' clean"'), clean_line)
        self.assertNotIn('uname -r', text)
        self.assertNotRegex(text, r'\b[0-9]+\.[0-9]+\.[0-9]+', 'dkms.conf must not hardcode a kernel version')
        dest_lines = [ln for ln in lines if ln.startswith('DEST_MODULE_LOCATION[0]=')]
        self.assertEqual(len(dest_lines), 1)
        self.assertRegex(dest_lines[0], r'^DEST_MODULE_LOCATION\[0\]="/kernel/')

    def test_dkms_conf_expands_the_way_dkms_sources_it(self):
        proc = self.source_bash('write_dkms_conf "$2"', self.tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        conf_path = self.tmp / 'dkms.conf'
        # Simulate DKMS: kernelver and dkms_tree are shell variables when
        # DKMS sources dkms.conf, and PACKAGE_NAME/PACKAGE_VERSION come from
        # the file itself.
        proc = self.run_bash(
            '-c',
            'kernelver="$2"; dkms_tree="$3"; source "$1" || exit 99; '
            'printf "%s\\n%s\\n%s\\n" "${MAKE[0]}" "${CLEAN}" "${DEST_MODULE_LOCATION[0]}"',
            '_',
            bash_path(conf_path),
            '6.12.34+rpt-rpi-2712',
            '/var/lib/dkms',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout.splitlines()
        self.assertEqual(len(out), 3, proc.stdout)
        expected_make = (
            'make -C /lib/modules/6.12.34+rpt-rpi-2712/build '
            'M=/var/lib/dkms/ad5791/1.0/build '
            'KERNELRELEASE=6.12.34+rpt-rpi-2712 modules'
        )
        self.assertEqual(out[0], expected_make)
        self.assertEqual(out[1], expected_make.replace(' modules', ' clean'))
        self.assertEqual(out[2], '/kernel/drivers/iio/dac')
        # A different kernel given by DKMS must flow through to the build.
        proc = self.run_bash(
            '-c',
            'kernelver="$2"; dkms_tree="$3"; source "$1" || exit 99; printf "%s\\n" "${MAKE[0]}"',
            '_',
            bash_path(conf_path),
            '6.18.5+rpt-rpi-2712',
            '/var/lib/dkms',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('/lib/modules/6.18.5+rpt-rpi-2712/build', proc.stdout)
        self.assertIn('KERNELRELEASE=6.18.5+rpt-rpi-2712', proc.stdout)

    # --- config.txt overlay detection and idempotent editing ---------------------

    def assert_overlay_detected(self, content, expected, name):
        cfg = self.tmp / name
        cfg.write_bytes(content.encode('utf-8'))
        proc = self.source_bash('config_has_overlay "$2"', cfg)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        self.assertEqual(proc.returncode == 0, expected, 'unexpected detection for %r' % content)

    def test_config_has_overlay_detection(self):
        cases = [
            ('dtoverlay=rpi-ad5791-overlay\n', True),
            ('dtoverlay=rpi-ad5791-overlay', True),
            ('  dtoverlay = rpi-ad5791-overlay  \n', True),
            ('\tdtoverlay=rpi-ad5791-overlay\n', True),
            ('dtoverlay=rpi-ad5791-overlay,foo=1\n', True),
            ('dtoverlay=rpi-ad5791-overlay,foo=1,bar=2\n', True),
            ('dtoverlay=rpi-ad5791-overlay,foo=1 # trailing comment\n', True),
            ('dtoverlay=rpi-ad5791-overlay # trailing comment\n', True),
            ('dtoverlay=rpi-ad5791-overlay.dtbo\n', True),
            ('#dtoverlay=rpi-ad5791-overlay\n', False),
            ('# dtoverlay=rpi-ad5791-overlay\n', False),
            ('   # dtoverlay=rpi-ad5791-overlay\n', False),
            ('dtoverlay=other\n', False),
            ('dtoverlay=rpi-ad5791-overlay-extra\n', False),
            ('dtoverlay=foo,rpi-ad5791-overlay\n', False),
            ('dtparam=audio=on\n[pi4]\ndtoverlay=vc4-kms-v3d\n', False),
            ('', False),
        ]
        for index, (content, expected) in enumerate(cases):
            with self.subTest(content=content):
                self.assert_overlay_detected(content, expected, 'detect-%02d.txt' % index)

    def test_enable_overlay_is_idempotent_and_backs_up_once(self):
        cfg = self.tmp / 'config.txt'
        backup = self.tmp / 'config.txt.pre-ad57xx.bak'
        original = b'# original config\ndtparam=audio=on\n[pi4]\ndtoverlay=vc4-kms-v3d\n'
        cfg.write_bytes(original)

        first = self.source_bash('enable_overlay_in_config "$2"', cfg)
        self.assertEqual(first.returncode, 0, first.stderr)
        after_first = cfg.read_bytes()
        self.assertTrue(after_first.startswith(original))
        added = after_first[len(original):].decode('utf-8')
        self.assertEqual(
            added,
            '\n# AD57xx DAC overlay (added by AD57xx-Install-Script.sh)\n'
            '[all]\ndtoverlay=rpi-ad5791-overlay\n',
        )
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(self.source_bash('config_has_overlay "$2"', cfg).returncode, 0)

        # Second run: nothing changes and the backup keeps the original content.
        second = self.source_bash('enable_overlay_in_config "$2"', cfg)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(cfg.read_bytes(), after_first)
        self.assertEqual(backup.read_bytes(), original)

        # A later manual edit plus another run must not overwrite the backup.
        with cfg.open('ab') as handle:
            handle.write(b'# later manual change\n')
        after_edit = cfg.read_bytes()
        third = self.source_bash('enable_overlay_in_config "$2"', cfg)
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertEqual(cfg.read_bytes(), after_edit)
        self.assertEqual(backup.read_bytes(), original)

    def test_enable_overlay_leaves_existing_params_line_untouched(self):
        cfg = self.tmp / 'config.txt'
        backup = self.tmp / 'config.txt.pre-ad57xx.bak'
        original = b'dtoverlay=rpi-ad5791-overlay,foo=1 # keep me\n'
        cfg.write_bytes(original)
        proc = self.source_bash('enable_overlay_in_config "$2"', cfg)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(cfg.read_bytes(), original)
        self.assertFalse(backup.exists())

    def test_enable_overlay_ignores_commented_line_and_creates_backup(self):
        cfg = self.tmp / 'config.txt'
        backup = self.tmp / 'config.txt.pre-ad57xx.bak'
        original = b'#dtoverlay=rpi-ad5791-overlay\ndtparam=audio=on\n'
        cfg.write_bytes(original)
        proc = self.source_bash('enable_overlay_in_config "$2"', cfg)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text = cfg.read_text(encoding='utf-8')
        self.assertIn('#dtoverlay=rpi-ad5791-overlay\n', text)
        self.assertTrue(text.endswith('[all]\ndtoverlay=rpi-ad5791-overlay\n'))
        self.assertEqual(text.count('\ndtoverlay=rpi-ad5791-overlay\n'), 1)
        self.assertEqual(backup.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
