# DAC (Linux) — AD5780 / AD5791 on Raspberry Pi

Linux driver, device-tree overlay and command-line tool for one or more AD5791 (20-bit) or
AD5780 (18-bit) DACs on a Raspberry Pi. The DACs are driven through the Linux IIO subsystem;
`dacctl` reads and writes the standard IIO sysfs attributes.

The install is two commands after cloning: edit `channels.conf` to match your wiring, then run
`sudo ./AD57xx-Install-Script.sh`. The installer builds the vendored driver with DKMS, generates
and installs the device-tree overlay from `channels.conf`, enables it in `config.txt`, and
installs `/usr/local/bin/dacctl`. A reboot activates the overlay.

This is the third-generation "DAC(Linux)" software line (replacing the Arduino-based DAC boxes).
It supports AD5791 and AD5780 boards in any number and order.

> **Verification status:** CI and local tests use simulated sysfs only. They do not exercise
> the kernel driver, the device-tree overlay, or a real DAC; verify on hardware.

## Requirements

### Hardware

- Raspberry Pi 5 is the primary target (the install guide uses a Pi 5). Other Raspberry Pi
  models with SPI0 work if the OS kernel supports the overlay; they are not covered by automated
  tests.
- One or more AD5791 (20-bit) or AD5780 (18-bit) DACs wired to the Pi's SPI0 bus, with each
  DAC's SYNC/CS line on a free BCM GPIO. The generated overlay selects the DACs through
  `cs-gpios` and declares fixed 10 V `vdd`/`vss` supplies for the ±10 V output span.
- A microSD card, a stable power supply, and the DAC hardware itself.
- On a Raspberry Pi 5, if `/dev/spidev10.0` exists it is used for southbridge communication. Do
  not touch it; current Trixie images may disable it with `dtoverlay=nospi10`.

### Software

- Raspberry Pi OS Lite (Bookworm or Trixie), 64-bit recommended for Pi 4/5.
- Do not reuse the old demo credentials shown in the screenshots of the install guide. Choose
  your own username and a strong password; SSH key authentication is preferred over a password.
- SPI enabled with `sudo raspi-config` before running the installer.
- `git` to clone the repository; network access on the Pi for `apt` during the install. The
  driver source is vendored in `driver/`; the installer does not download it.
- Root: the installer must run with `sudo`. On real hardware the IIO attributes are readable by
  any user, so `dacctl ... read` works without `sudo`; the commands that write (`set`, `setraw`,
  `ramp`, `power`, `mode`, `reset`) need `sudo` and otherwise fail with a permission error.
- Python 3.9+ (preinstalled on Raspberry Pi OS) and bash. The installer installs any missing
  prerequisites: `build-essential`, `dkms`, `device-tree-compiler`, `python3`, and
  `linux-headers-$(uname -r)`.

## Quick start

On the Raspberry Pi, after flashing the OS, enabling SSH and enabling SPI (see the
[install guide](<Guides/DAC(Linux) install guide/README.md>)) and rebooting:

```bash
git clone https://github.com/ma-quantumlab/DAC-New-Raspberry-Pi-Based.git
cd DAC-New-Raspberry-Pi-Based

# Edit channels.conf to match your wiring: model and BCM GPIO for each SYNC/CS pin,
# in channel order (first line = channel 0).
nano channels.conf

sudo ./AD57xx-Install-Script.sh
sudo reboot
```

After the reboot:

```bash
ls /sys/bus/iio/devices/
cat /sys/bus/iio/devices/iio:device*/label

dacctl -c 0 read                 # works without sudo
sudo dacctl -c 0 set 1.234       # changes the real DAC output; write commands need sudo
```

The repository is public; cloning needs no GitHub token or account.

## channels.conf

`channels.conf` describes the installed DAC channels. It is a plain text file with one channel
per line:

```
# model  cs_gpio  [spi_hz]
ad5791   8
ad5791   7
ad5780   23
ad5780   24
```

- `model` — `ad5791` or `ad5780` (both use the same kernel driver; the model sets 20-bit vs
  18-bit raw range).
- `cs_gpio` — BCM GPIO number of that channel's SYNC/CS pin. This is a BCM GPIO number, not a
  physical header pin number.
- `cs_gpio` range is 0–27 and each GPIO may be used only once; 1 to 8 channels are supported.
- `spi_hz` — optional SPI clock in Hz for that channel, 1000–125000000; default `10000000`
  (10 MHz). 125 MHz is the Raspberry Pi SPI ceiling, not a recommendation: the DAC's SCLK
  limit (see its datasheet) and the signal integrity of your wiring may require a lower clock.
  The 10 MHz default is conservative.
- Blank lines are ignored. `#` starts a comment, either on its own line or after the fields.
- **Line order is the channel index (0..N-1).** The first channel line is channel 0, the next
  is channel 1, and so on. The generator writes `reg = <index>`, `label = "<model>_<index>"`
  and the matching `cs-gpios` entry, and `dacctl -c N` looks for the label `<model>_<N>`.

To change the channel setup, edit `channels.conf`, re-run the installer, and reboot. To try a
different configuration without editing the repository file, pass `--channels FILE` to the
installer. `python3 tools/gen_overlay.py FILE` prints the overlay DTS that a file would
generate, without installing anything; invalid lines are rejected with an error.

## Installer

```bash
sudo ./AD57xx-Install-Script.sh [options]
```

The script finds its own directory; `channels.conf`, `tools/gen_overlay.py`, `driver/` and
`dacctl.py` are read from next to the script. It is idempotent and non-interactive: re-running
it rebuilds and reinstalls the module and overlay, but never duplicates the `config.txt` entry.
It does not run `apt upgrade`, does not open an editor, and does not reboot. It must run as root.

What it does:

1. Installs only the missing prerequisites with `apt-get` (no upgrade, no recommends):
   `build-essential`, `dkms`, `device-tree-compiler`, `python3`, and
   `linux-headers-$(uname -r)` when `/lib/modules/$(uname -r)/build` is missing.
2. Generates the overlay DTS from the channel table with `tools/gen_overlay.py`, compiles it
   with `dtc`, and installs `rpi-ad5791-overlay.dtbo` next to `config.txt`
   (`/boot/firmware/overlays`, or `/boot/overlays` on older images).
3. Stages the driver sources plus a generated `dkms.conf` in `/usr/src/ad5791-1.0`, removes any
   previous `ad5791/1.0` DKMS registration, then runs `dkms add`, `dkms build -k` and
   `dkms install -k` for the running kernel.
4. Writes `/etc/modules-load.d/ad5791.conf` so the module also loads at boot.
5. Backs up `config.txt` once to `config.txt.pre-ad57xx.bak` and adds `dtoverlay=rpi-ad5791-overlay`
   under an `[all]` section. If an active `dtoverlay=rpi-ad5791-overlay` line already exists,
   `config.txt` is left unchanged.
6. Installs `dacctl.py` to `/usr/local/bin/dacctl` when it sits next to the script.
7. Prints the installed paths, the backup/undo command, and the next steps (reboot, check IIO,
   `sudo dacctl --help`).

Options:

| Option | Meaning |
| --- | --- |
| `-c FILE`, `--channels FILE` | Use `FILE` instead of the `channels.conf` next to the script (`--channels=FILE` also works). |
| `--no-apt` | Do not run `apt-get` at all. Fails with a clear message if a required tool or package is missing (for offline use once dependencies are installed). |
| `-h`, `--help` | Show usage and exit; works without root. |

Exit status: `0` success, `1` installation error, `2` usage error.

To undo the boot change, restore the backup the installer printed and reboot, for example
`sudo cp /boot/firmware/config.txt.pre-ad57xx.bak /boot/firmware/config.txt && sudo reboot`.
To remove the driver as well, run `sudo dkms remove -m ad5791 -v 1.0 --all` and delete the
installed overlay `.dtbo` before rebooting.

`rpi-ad5791-overlay_template.dts` is kept for reference only; the installed overlay is always
generated from `channels.conf`.

## dacctl

`dacctl` is installed to `/usr/local/bin/dacctl`. You can also run it from the repository with
`python3 dacctl.py`. On real hardware `read` works as a regular user; run the commands that write
(`set`, `setraw`, `ramp`, `power`, `mode`, `reset`) with `sudo`.

```
sudo dacctl -c CHANNEL [--sysfs-root PATH] [-v] {set VOLT | setraw RAW | read | power [up|down] | mode [MODE] | reset | ramp VOLT SPEED}
```

The exact `--help` option formatting varies slightly with the Python version (for example Python
3.13 prints `-c, --channel CHANNEL` while Python 3.14 prints `-c CHANNEL, --channel CHANNEL`);
the options and commands are the same.

These options go before the command:

| Option | Meaning |
| --- | --- |
| `-c N`, `--channel N` | **Required.** Channel index: the number after `_` in the IIO label (`ad5791_0` → 0). |
| `--sysfs-root PATH` | IIO sysfs root to use. Default is `$DACCTL_SYSFS_ROOT` if set, otherwise `/sys/bus/iio/devices`. For simulation and tests. |
| `-v`, `--verbose` | Print the resolved IIO path, label, bit width and calibration (`scale_mv`, `offset`), a note when the calibration attributes are unusable, and ramp calibration/plan details. |

Commands:

| Command | Meaning |
| --- | --- |
| `set VOLT` | Set the output to `VOLT` volts. The range comes from the DAC's calibration attributes (see below); the nominal rails are accepted and clamped to the end code (with the default 10 V overlay: -10..+10 V). |
| `setraw RAW` | Write a raw code directly: `0..1048575` for AD5791 (20-bit), `0..262143` for AD5780 (18-bit). The reported voltage uses the calibrated mapping. |
| `read` | Read the current raw code back from the DAC over SPI and report the corresponding voltage (works without `sudo`). |
| `power` | Report the current power-down status (`UP`/`DOWN`) and the available settings. |
| `power up` / `power down` | Take the DAC out of / put it into power-down. The power-down mode is applied when the output is powered down (see `mode MODE`). |
| `mode` | Show the current power-down mode and the available modes. |
| `mode MODE` | Set the power-down mode to one reported by `mode`. With the vendored driver the choices are `6kohm_to_gnd` and `three_state`. The driver only stores the selected mode; it is applied on the next power-down write, so changing `mode` while the output is already powered down takes effect the next time the output is powered down. |
| `reset` | Power-cycle the output and set it to 0 V: power down, write the raw code for 0 V, power up. The output ends at 0 V, not at its previous value. |
| `ramp VOLT SPEED` | Ramp from the current output to `VOLT` at `SPEED` V/s. `SPEED` must be finite and `> 0`; `VOLT` must be within one LSB of the calibrated range (the nominal rails work and are clamped to the end code); and the planned duration (`abs(target_raw - current_raw) * LSB / SPEED`) must be finite and at most `1e6` s (~11.6 days), otherwise the ramp is rejected with `ramp too slow: ...` (exit 2) before anything is written. Progress is throttled to about ten lines; final timing/step statistics and the final output are printed. If the target rounds to the current raw code, the ramp is skipped, the output is not enabled, and a warning is printed. |

### Voltage range and calibration

`dacctl` does not hard-code the voltage range. It reads `out_voltage_scale` and
`out_voltage_offset` from the IIO device (the `out_voltage0_scale` / `out_voltage0_offset` names
are also accepted) and maps `volts = (raw + offset) * scale_mv / 1000`. The kernel-computed
range is whatever raw codes `0..max_raw` correspond to.

On Raspberry Pi OS the kernel prints `out_voltage_scale` as a decimal mV-per-LSB value. With the
overlay's fixed 10 V supplies it reports `0.019073504` with offset `-524288` for an AD5791, and
`0.076294236` with offset `-131072` for an AD5780. `dacctl` accepts both that decimal form and a
`val val2` fraction (for example `20000 1048575`). The kernel-computed range is therefore about
-10.000009 V to +9.999990 V for an AD5791 (an out-of-range error prints
`out of range [-10.000009, 9.999990] V`) and about -10.000038 to +9.999962 V for an AD5780.

`dacctl` accepts the **nominal rails** with one LSB of slack beyond that range and clamps the
request to raw 0 or `max_raw`: with 10 V supplies, `set 10`, `set -10`, `ramp 10 ...` and
`ramp -10 ...` all work and end at raw 1048575 / 0. Read-back reports the true endpoint, so
`set 10` followed by `read` shows `9.999990 V (raw=1048575)`. Values further out (for example
`set 10.1`, or `set 10.00002` on an AD5791) are rejected with exit code 2 and the kernel-computed
range in the error.

The nominal range follows the supplies: with 2.5 V supplies (a scale of `0.004768376` mV/LSB,
i.e. the fraction `5000 1048575`) the range is -2.5..+2.5 V, so `set 2.5` and `set -2.5` work
(clamped to raw 1048575 / 0) while `set 2.6` and `set 3.0` are rejected. If the two attributes
are missing or unparseable (for example in a minimal simulated tree), `dacctl` falls back to the
exact -10..+10 V mapping and prints a note with `-v`.

Use `setraw` when you need an exact code: `setraw 1048575` (AD5791) / `setraw 262143` (AD5780)
for the top code, `setraw 0` for the bottom code.

### Power-down and writes

`set`, `setraw` and `ramp` read `out_voltage_powerdown` before writing. If the output is powered
down, they power it up first (write `0`) and print `Output was powered down on <label>; enabled
it (out_voltage_powerdown=0)`. `read`, `power` and `mode` do not change the power state, and
`power up`/`power down` remain the explicit controls. A `set` or `setraw` with an out-of-range
argument fails before anything is written. A `ramp` whose target already equals the current
raw code writes nothing and does not enable the output. `mode MODE` only stores the selected
power-down mode in the driver; it is applied on the next power-down write, so changing the mode
while the output is already powered down does not change the current state until the output is
powered down again (`power down` again, or `power up` then `power down`). `reset` also uses the
stored mode for its power-down step.

### Ramp speed and duration

`SPEED` is in volts per second and must be finite and greater than zero. Before the output is
enabled or any raw code is written, `dacctl` computes the planned duration
`abs(target_raw - current_raw) * LSB / SPEED`; if that value is not finite or exceeds `1e6` s
(about 11.6 days), the ramp is rejected with exit code 2 and a `ramp too slow: ...` error. A ramp
whose target already equals the current raw code is a no-op (exit 0, "RAMP not executed") and is
not rejected for duration.

`dacctl` measures the sysfs write rate before ramping. If the requested rate needs more writes
per second than the sysfs path can sustain, it batches several LSBs into each write; the achieved
rate can then come out somewhat below the requested `SPEED`, although the final raw code is
still exact. Progress lines and the final statistics block report the achieved rate
(`Achieved rate: ... V/s`); use `-v` to see the measured write rate and the step plan.

How the channel is found: `dacctl` scans the IIO devices under the sysfs root for a `label` of
the form `ad5780_<n>` or `ad5791_<n>` whose number equals `CHANNEL`. The model prefix selects
the bit width: `ad5780` is 18-bit, `ad5791` is 20-bit. Labels of any other form are ignored;
if no DAC matches, or more than one device matches the same channel, `dacctl` exits with an
error. The mapping from channel index to GPIO/SPI is whatever you put in `channels.conf`.

Exit codes: `0` success, `1` runtime or device error (no matching DAC, ambiguous channel,
read/write error, permission denied, missing sysfs root), `2` usage or validation error
(voltage beyond the accepted range or non-finite, out-of-range raw code, non-positive or
non-finite ramp speed, a ramp planned to take longer than `1e6` s, unknown power-down mode, bad
arguments). Interrupting a ramp with Ctrl+C leaves the output at the last code written and exits
`130`.

### Examples

```bash
dacctl -c 0 read                 # read works without sudo
sudo dacctl -c 0 set 1.234
sudo dacctl -c 2 set -5.0
sudo dacctl -c 0 set 10            # nominal +10 V rail: clamped to raw 1048575 (reads back 9.999990 V)
sudo dacctl -c 0 set -10           # nominal -10 V rail: raw 0
sudo dacctl -c 0 setraw 1048575    # exact full-scale code, AD5791
sudo dacctl -c 1 setraw 524288
sudo dacctl -c 0 power
sudo dacctl -c 0 power down
sudo dacctl -c 0 power up
sudo dacctl -c 0 mode
sudo dacctl -c 0 mode 6kohm_to_gnd  # set the power-down mode
sudo dacctl -c 0 reset
sudo dacctl -c 0 ramp -5 0.5      # to -5 V at 0.5 V/s
dacctl -c 0 -v read               # read works without sudo
```

`set`, `setraw`, `ramp`, `power`, `mode` and `reset` change the real output or state of the DAC.
Check the load and the allowed input range before running them. On real hardware the write
commands need `sudo`; `read` works without it.

### Simulation

`--sysfs-root PATH` (or the `DACCTL_SYSFS_ROOT` environment variable) points `dacctl` at a
directory that mimics `/sys/bus/iio/devices`: each `iio:deviceN` needs a `label`,
`out_voltage0_raw` and `out_voltage_powerdown`; `out_voltage_powerdown_mode` and
`out_voltage_powerdown_mode_available` are needed for `mode`, and `out_voltage_scale` /
`out_voltage_offset` provide the calibrated range (without them `dacctl` falls back to the
-10..+10 V mapping, as noted with `-v`). On Windows, where `:` is not allowed in a directory
name, simulated trees may use `iio_deviceN` instead of `iio:deviceN` (the tests do). This is
how the unit tests run without hardware:

```bash
python3 dacctl.py --sysfs-root /tmp/fake-sysfs -c 0 read
```

Simulation only exercises host-side logic. It does not validate the driver or the DAC.

## Development and testing

Tests run from the repository root. They need no hardware, no root, and no third-party Python
packages, and they work on Windows and Linux:

```bash
python3 -m unittest discover -s tests -t . -v
```

The installer tests run the script under bash. On Windows they need Git Bash; if `bash` on
`PATH` is the WSL launcher, set `BASH` to your Git Bash `bash` executable for the test run:

```bash
python3 -m unittest discover -s tests -t . -v
```

Other checks:

```bash
python3 -m py_compile dacctl.py tools/gen_overlay.py
bash -n AD57xx-Install-Script.sh
shellcheck AD57xx-Install-Script.sh      # if installed
python3 dacctl.py -h
python3 tools/gen_overlay.py --help
```

`tests/` contains:

- `test_dacctl.py` — CLI behavior against simulated sysfs (parsing, ranges, ramps, errors).
- `test_overlay.py` — overlay generator output for different `channels.conf` files.
- `test_install_script.py` — installer static/smoke checks that do not touch hardware.

CI (`.github/workflows/ci.yml`) runs the unit tests on `ubuntu-latest` with Python 3.9 and
3.12, byte-compiles the Python sources, runs `bash -n` on the installer, and runs `shellcheck`.

**Hardware is not tested in CI or by these commands.** The tests use simulated sysfs only. A
real Raspberry Pi with a real DAC still has to be verified by hand after changes to the driver,
overlay, installer, or `dacctl`.

## Troubleshooting

### No IIO device appears after reboot

- Re-check the overlay: `grep -n rpi-ad5791-overlay /boot/firmware/config.txt` (or
  `/boot/config.txt` on older images). The `dtoverlay=rpi-ad5791-overlay` line must be
  uncommented and the file must exist: `ls /boot/firmware/overlays/rpi-ad5791-overlay.dtbo`.
- Check that a new device appears: `ls /sys/bus/iio/devices/`. The kernel device number
  (`iio:deviceX`) is not the channel number; the channel number is in the `label` file.
- Look at the kernel log: `sudo dmesg | grep -i -E 'ad5791|overlay|spi'`.
- Make sure SPI is enabled (`sudo raspi-config` → Interface Options → SPI) and that the
  installed kernel headers match the running kernel (`uname -r`).
- Re-run `sudo ./AD57xx-Install-Script.sh` and reboot after changing `channels.conf` or the
  kernel.

### Device is present but `dacctl` cannot find the channel

- Read the labels: `cat /sys/bus/iio/devices/iio:device*/label`.
- Labels come from `channels.conf` in order: `ad5791_0`, `ad5780_1`, ... `dacctl -c N` looks
  for the label `ad5791_<N>` or `ad5780_<N>`; a missing channel usually means `channels.conf`
  was edited but the installer was not re-run, or the overlay was not activated by a reboot.
- Only labels of the form `ad5791_<n>` or `ad5780_<n>` are recognized; any other label is
  ignored when searching for the channel.

### A voltage is rejected as out of range

`dacctl` derives the allowed range from the device's `out_voltage_scale` and
`out_voltage_offset` attributes; the kernel-computed range is not always exactly -10..+10 V.
On Raspberry Pi OS the kernel prints `out_voltage_scale` as a decimal mV/LSB (for example
`0.019073504` for an AD5791 with the 10 V overlay, with offset `-524288`), so the kernel-computed
range is about -10.000009 to +9.999990 V and an out-of-range error prints
`out of range [-10.000009, 9.999990] V`. `dacctl` accepts the nominal rails with one LSB of
slack beyond that range and clamps them to raw 0 / `max_raw`, so with the default 10 V overlay
`set 10`, `set -10`, `ramp 10 ...` and `ramp -10 ...` work (`set 10` then `read` reports
9.999990 V, raw=1048575). Requests further out, such as `set 10.1` or `set 10.00002` on an
AD5791, exit with code 2. With 2.5 V supplies the nominal range is -2.5..+2.5 V, so `set 2.6`
and `set 3.0` are rejected. Use `setraw 1048575` (AD5791) / `setraw 262143` (AD5780) for an exact
top code, or run with `-v` to see the calibration in use. If `-v` says the calibration attributes
are unusable, `dacctl` is using the exact -10..+10 V fallback mapping.

### `ramp too slow` error

`ramp` rejects a request whose planned duration is not finite or exceeds `1e6` s (about
11.6 days), for example a very small `SPEED` over a large voltage change. The error is printed
before the output is enabled or any write happens; use a larger speed or split the move. A ramp
whose target already equals the current raw code is a no-op (exit 0) and is not rejected for
duration.

### Driver module does not load

- `sudo dkms status` should list `ad5791/1.0` as installed for the running kernel; `sudo modinfo ad5791`
  and `sudo lsmod | grep ad5791` should find the module. The installer also writes
  `/etc/modules-load.d/ad5791.conf` so it loads at boot. On Raspberry Pi OS Trixie, `dkms` and
  `modinfo` live in `/usr/sbin` (not on a regular user's `PATH`) and need root, so plain
  `dkms status` fails with `dkms: command not found`; always use `sudo dkms status` and
  `sudo modinfo ad5791`.
- If the module is missing, re-run the installer. For a DKMS build failure, DKMS 3.2.2 writes
  its make log under `/var/lib/dkms/ad5791/1.0/<kernel>/<arch>/log/make.log` (there is no
  `build/make.log`); find it with
  `sudo find /var/lib/dkms/ad5791/1.0 -name make.log`.
- `sudo dmesg | grep -i ad5791` shows the driver's errors. A missing or mismatched
  `/lib/modules/$(uname -r)/build` means the `linux-headers-$(uname -r)` package did not
  install; install it and re-run the installer.
- After a kernel upgrade, reboot into the new kernel and check `sudo dkms status`; DKMS normally
  rebuilds the module automatically. If not, re-run the installer.
- If the installer warned about an old manually-installed module copy at
  `/lib/modules/$(uname -r)/kernel/drivers/iio/dac/ad5791.ko`, remove it
  (`sudo rm -f` that file, then `sudo depmod -a`) so the DKMS module in `updates/dkms/` is used.

### Overlay fails to compile or apply

- Run the installer again and read the `dtc` error: it names the line in the generated DTS.
  Invalid `channels.conf` lines (unknown model, non-numeric GPIO, duplicate GPIO, bad `spi_hz`)
  are rejected by the generator before compiling.
- Check for a conflicting overlay or an old hand-edited copy; the installer generates the
  overlay from `channels.conf`, so do not edit the installed `.dtbo`.
- `sudo dmesg | grep -i -E 'overlay|ad5791'` shows why the firmware refused it.

### Permission denied

- On real hardware the IIO attributes are `-rw-r--r-- root:root`: any user can read them, but
  only root can write them. `dacctl ... read` works without `sudo`; `set`, `setraw`, `ramp`,
  `power`, `mode` and `reset` fail with `Error: cannot write ... Permission denied` (exit 1)
  unless run with `sudo`.
- The installer must run as root (`sudo ./AD57xx-Install-Script.sh`).
- If `./AD57xx-Install-Script.sh` is not executable, run `sudo bash AD57xx-Install-Script.sh`.

### A spidev device disappeared

- The DAC overlay claims SPI0 chip selects and disables the generic `spidev0`/`spidev1`
  devices. `/dev/spidev0.x` disappearing after the overlay is active is expected; on some
  current images there are no `/dev/spi*` devices at all after the overlay. The DACs are used
  through IIO, not through spidev.
- If `/dev/spidev10.0` exists on a Raspberry Pi 5, it is used for southbridge communication;
  never touch it. It is not present on every image (current Trixie images may disable it with
  `dtoverlay=nospi10` under `[pi5]` in `config.txt`).

### `read` shows 0 or garbage after a successful `set`

`read` does not return the value last written by `set`; it asks the DAC chip for its current
value over SPI. With no DAC board attached to the read-back line (SDO to MISO), or with a wiring
or level problem on that line, it returns 0 or garbage even though `set` succeeded. Check the
board and the read-back wiring before suspecting `dacctl`.

## Changes from the old flow and compatibility

The repository was modernized for current Raspberry Pi OS (Bookworm/Trixie). What changed
compared with the old guide and scripts:

| Old flow | Current flow |
| --- | --- |
| Installer ran `apt upgrade` and installed `raspberrypi-kernel-headers` (obsolete on current Raspberry Pi OS), `libiio`, `vim`, `python3-pip` and other unrelated packages. | The installer runs no upgrade and installs only the missing `build-essential`, `dkms`, `device-tree-compiler`, `python3` and `linux-headers-$(uname -r)`. |
| Driver downloaded from kernel.org per kernel version, copied as a `.ko` by hand, then registered with DKMS; `--fetch-driver` fetched it again. | The vendored driver in `driver/` is built and installed through DKMS only. `--fetch-driver` was removed: on kernel 6.18 the mainline download failed to build (`spi_offload_trigger_*` undefined on the Raspberry Pi kernel), while the vendored driver works. |
| ADI `rpi-5.4.y` overlay downloaded from the network and hand-edited in vim (Pi 5 compatible list, ±10 V supplies, `cs-gpios`/`reg`/`label` per channel). | Edit `channels.conf`; `tools/gen_overlay.py` generates the overlay and the installer compiles and installs it. |
| Scripts copied from Dropbox or the boot partition; the old guide claimed a GitHub token was needed. | Public `git clone`; no token or account. |
| `dacctl` hard-coded ±10 V, did not power the output up before writes, printed every ramp step, and `reset` only toggled power-down. | `dacctl` uses the kernel's decimal `out_voltage_scale`/`out_voltage_offset` (with the legacy ±10 V mapping only as a fallback), powers the output up before `set`/`setraw`/`ramp`, ramps with throttled progress and final statistics, `reset` power-cycles and leaves 0 V, and `--sysfs-root` (or `DACCTL_SYSFS_ROOT`) allows simulated sysfs. |
| Old guide shipped fixed demo credentials (visible in the screenshots). | Do not reuse them; choose your own username and a strong password (SSH keys are preferred). |

What stayed compatible:

- File names: `dacctl.py`, `AD57xx-Install-Script.sh`, `channels.conf` (the overlay template is kept for reference only).
- `dacctl` command names and arguments: `set`, `setraw`, `read`, `power`, `mode`, `reset`, `ramp`, `-c/--channel`, `-v`.
- `sudo ./AD57xx-Install-Script.sh` from the repository directory still installs the driver, overlay and `dacctl`.
- The overlay name `dtoverlay=rpi-ad5791-overlay` and the channel label format `ad5791_<N>` / `ad5780_<N>`; line order in `channels.conf` is still the channel index.
- `channels.conf` lines are still `model cs_gpio [spi_hz]`. The format is now validated: 1–8 channels, model `ad5791`/`ad5780`, unique BCM GPIOs 0–27, optional `spi_hz` 1000–125000000 (default 10 MHz).
- Existing installs: the installer warns when an old manually installed module copy is found at `/lib/modules/$(uname -r)/kernel/drivers/iio/dac/ad5791.ko` alongside the DKMS module; remove the stale copy (`sudo rm -f` that file, then `sudo depmod -a`). `config.txt` is backed up once to `config.txt.pre-ad57xx.bak` before the overlay line is added.

## License

The repository is MIT-licensed (see `LICENSE`). The vendored ADI driver in `driver/`
(`ad5791.c`, `ad5791.h`) is GPL-2.0-only; the kernel module built from it is therefore
GPL-2.0. Keep both license notices intact when redistributing.

## Project layout

| Path | Purpose |
| --- | --- |
| `dacctl.py` | Single-file, standard-library-only CLI to control the DACs via IIO sysfs. |
| `AD57xx-Install-Script.sh` | Idempotent installer: dependencies, DKMS module, overlay, `config.txt`, `dacctl`. |
| `channels.conf` | Channel table: `model cs_gpio [spi_hz]` per line, in channel order. |
| `tools/gen_overlay.py` | Generates the device-tree overlay from `channels.conf`. |
| `driver/` | Vendored GPL-2.0-only ADI AD5791/AD5780 driver, Makefile and notes. |
| `tests/` | Simulated-sysfs CLI tests, overlay generator tests, installer smoke tests. |
| `rpi-ad5791-overlay_template.dts` | Legacy/reference overlay; the installer generates the real one. |
| `Guides/` | Install guide with screenshots. |
| `.github/workflows/ci.yml` | CI: unit tests, `py_compile`, `bash -n`, `shellcheck`. |
| `AGENTS.md` | Notes for coding agents (safety, compatibility, verification). |
| `LICENSE` | MIT license for the repository. |

## Guides

- [DAC(Linux) install guide](<Guides/DAC(Linux) install guide/README.md>) — flash the OS,
  enable SPI, configure `channels.conf`, install, verify.
- [Guides index](Guides/README.md)
