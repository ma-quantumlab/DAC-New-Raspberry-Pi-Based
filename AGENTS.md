# AGENTS.md

Instructions for coding agents working in this repository.

## What this repo is

Linux software for AD5791 (20-bit) and AD5780 (18-bit) DACs on a Raspberry Pi: a
vendored kernel driver built with DKMS, a device-tree overlay generated from
`channels.conf`, and a Python CLI (`dacctl`) that controls the DACs through IIO sysfs.
There is no DAC or Raspberry Pi hardware in CI or on typical development machines.

## Repo map

- `dacctl.py` — single-file, standard-library-only CLI for the DACs via IIO sysfs.
- `AD57xx-Install-Script.sh` — idempotent installer: dependencies, DKMS module, overlay,
  `config.txt`, `/usr/local/bin/dacctl`.
- `channels.conf` — user-edited channel table, one line per channel: `model cs_gpio [spi_hz]`.
  Line order is the channel index (0..N-1).
- `tools/gen_overlay.py` — generates the overlay DTS from `channels.conf` (`python3 tools/gen_overlay.py [CHANNELS_FILE]`, prints DTS to stdout).
- `driver/` — vendored ADI AD5791/AD5780 driver (`ad5791.c`, `ad5791.h`, Makefile, README), GPL-2.0-only.
- `tests/` — simulated-sysfs tests for `dacctl`, overlay generator tests, installer smoke tests.
- `rpi-ad5791-overlay_template.dts` — legacy reference only. The installer generates the overlay;
  do not treat this file as the installed configuration.
- `Guides/` — install guide (with screenshots) and guide index.
- `.github/workflows/ci.yml` — CI: unit tests, `py_compile`, `bash -n`, `shellcheck`.

## Development commands

Run everything from the repository root. Tests need no hardware, no root, and no
third-party Python packages; they must pass on Windows and Linux.

```bash
# Unit tests (simulated sysfs only; installer tests need bash — on Windows use Git Bash,
# and if `bash` on PATH is the WSL launcher set BASH to Git Bash's bash.exe)
python3 -m unittest discover -s tests -t . -v

# Syntax / compile checks
python3 -m py_compile dacctl.py tools/gen_overlay.py
bash -n AD57xx-Install-Script.sh
shellcheck AD57xx-Install-Script.sh        # if installed

# CLI help (never touches hardware)
python3 dacctl.py -h
python3 tools/gen_overlay.py --help
```

CI (`.github/workflows/ci.yml`) runs the same checks on `ubuntu-latest` with Python 3.9 and 3.12.

## Hardware safety rules

- Never run `dacctl set`, `setraw`, `ramp`, `power`, `mode`, or `reset` against real hardware
  (`/sys/bus/iio/devices`) without explicit user approval. Those commands change the output of a
  real DAC, which can damage a connected load or circuit.
- Never run the installer on anything but a Raspberry Pi the user has designated for installation.
- Default to simulated sysfs: create a temporary directory with `iio:deviceN` subdirectories
  (`label`, `out_voltage0_raw`, ...) and pass `--sysfs-root` or set `DACCTL_SYSFS_ROOT`. On
  Windows use `iio_deviceN` (a `:` is not allowed in path names); `dacctl` accepts both.
- CI must never require hardware, root, or network access to a DAC. Do not add hardware tests.
- Do not claim hardware was tested unless the user ran it on a Raspberry Pi with a DAC.
  Simulated-sysfs tests and CI checks only prove host-side logic; hardware verification is still
  required.
- If `/dev/spidev10.0` exists on a Raspberry Pi 5, it is used for southbridge communication.
  Never write to or reconfigure it. It is not present on every image (current Trixie images may
  use `dtoverlay=nospi10`); after the DAC overlay there may be no `/dev/spi*` devices at all.

## Compatibility constraints

- Keep the public filenames: `dacctl.py`, `AD57xx-Install-Script.sh`, `channels.conf`, `tools/gen_overlay.py`.
- Keep the CLI compatible: `dacctl -c CHANNEL {set VOLT | setraw RAW | read | power [up|down] | mode [MODE] | reset | ramp VOLT SPEED}`
  (`-c/--channel` is currently required), plus global `--sysfs-root PATH` (before the command),
  `$DACCTL_SYSFS_ROOT`, `-v/--verbose`. Exit codes: 0 success, 1 device/runtime error, 2 usage/validation error, 130 interrupted ramp.
- `dacctl.py` and `tools/gen_overlay.py` must use the Python standard library only and stay
  compatible with Python 3.9+.
- `dacctl` voltage limits are derived from the IIO `out_voltage_scale` / `out_voltage_offset`
  attributes (also accepting the `out_voltage0_*` names), with the legacy -10..+10 V mapping only
  as a fallback when they are missing or unparseable. Do not hard-code -10..+10 V again. Nominal
  rails within one LSB of the kernel-computed range are accepted and clamped to raw 0 / `max_raw`
  (`set 10` on 10 V supplies writes 1048575 and read-back shows 9.999990 V); requests further out
  exit 2. `set`/`setraw`/`ramp` power the output up first if `out_voltage_powerdown` is nonzero,
  with one exception: a `ramp` whose target already equals the current raw code returns early
  (exit 0, "RAMP not executed") without powering a powered-down output up. `reset` power-cycles
  and leaves the output at 0 V. Current Raspberry Pi OS behavior: the kernel prints
  `out_voltage_scale` as a decimal mV/LSB (`0.019073504` AD5791 / `0.076294236` AD5780 at 10 V,
  offsets `-524288` / `-131072`; the out-of-range error prints `[-10.000009, 9.999990] V` for
  AD5791); `parse_scale` must keep accepting both the decimal and `val val2` fraction forms.
  The IIO attributes are world-readable but root-writable: `dacctl read` works unprivileged,
  while `set`/`setraw`/`ramp`/`power`/`mode`/`reset` need `sudo` (unprivileged write fails with
  `Permission denied`, exit 1). On current Raspberry Pi OS images (Trixie), `dkms` is root-only
  and in `/usr/sbin`, so docs must say `sudo dkms status`.
- `dacctl ramp` rejects non-finite or non-positive speeds and planned durations
  (`abs(target_raw - current_raw) * LSB / speed`) that are non-finite or exceed `MAX_RAMP_SECONDS`
  (`1e6` s, ~11.6 days) with exit 2 and a `ramp too slow: ...` error, before enabling the output
  or writing anything. A target equal to the current raw code is a no-op and skips that check.
  When the requested rate exceeds the measured sysfs write rate, writes are batched and the
  achieved rate can be somewhat below the request while the final code is exact (progress and
  statistics print the achieved rate).
- The installer must stay idempotent, non-interactive, and work on Raspberry Pi OS Lite
  (Bookworm/Trixie) with config.txt under `/boot/firmware` or `/boot`.
- Do not change the `channels.conf` format (`model cs_gpio [spi_hz]`, `#` comments including
  trailing comments); the order of lines is the channel index and must match the IIO labels
  `model_N`. Current validation: models `ad5791`/`ad5780`, `cs_gpio` 0–27 unique, `spi_hz`
  1000–125000000 (default 10000000), 1–8 channels.
- Do not relicense or remove license notices. The repo is MIT; `driver/` is GPL-2.0-only.
- Do not edit `LICENSE`. Do not commit, push, or touch git config unless the user asks.

## Verification checklist

Before reporting a change as done:

1. `python3 -m unittest discover -s tests -t . -v` passes.
2. `python3 -m py_compile dacctl.py tools/gen_overlay.py` passes.
3. `bash -n AD57xx-Install-Script.sh` passes; `shellcheck AD57xx-Install-Script.sh` is clean if available.
4. `python3 dacctl.py --sysfs-root <tmp-sim> ...` works for the commands you changed.
5. Docs that describe changed behavior are updated in the same change.
6. The report says explicitly what was NOT verified (anything requiring a Pi or a DAC).

## Where docs live

- `README.md` — overview, requirements, install and `dacctl` reference, development, troubleshooting, license.
- `Guides/README.md` — guide index.
- `Guides/DAC(Linux) install guide/README.md` — step-by-step install with screenshots.
- `driver/README.md` — driver provenance/build notes.
- `AGENTS.md` — this file.
