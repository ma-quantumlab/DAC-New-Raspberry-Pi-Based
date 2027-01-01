# DAC (Linux) Install Guide

This guide walks through a clean install on a Raspberry Pi with Raspberry Pi OS Lite: flash the
OS, enable SPI, clone the repository, edit `channels.conf`, run the installer, reboot and check
the DAC.

For the full reference (`channels.conf` format, installer options, `dacctl` commands, license,
troubleshooting) see the [repository README](../../README.md).

The repository's automated tests use simulated sysfs only. They do not test the kernel driver,
the device-tree overlay, or a real DAC, so verify the result on the Pi as described in Step 7.

> **Note on the screenshots:** they were taken during the older manual install flow and show an
> older demo username. The commands in the text below are the current ones. The old manual steps
> (Dropbox copy, hand-editing the ADI overlay in vim) are obsolete and are collected at the end
> under [Obsolete old flow](#obsolete-old-flow).

## Before you start

- A Raspberry Pi (the demo uses a Raspberry Pi 5) with Raspberry Pi OS Lite flashed on a
  microSD card. A fast card (UHS-3, 16 GB or more) is preferable; the old guide required it.
- The DAC board(s) wired to the Pi's SPI0 bus and to the power rails, with each DAC's SYNC/CS
  line connected to a GPIO. Write down the BCM GPIO number for every SYNC/CS line before you
  start; you will put them in `channels.conf`.
- The Pi connected to the network, and SSH enabled.
- Do not reuse the old demo credentials shown in the screenshots. Choose your own username and a
  strong password; SSH key authentication is preferred over password login.
- The examples use a four-channel setup (two AD5791 and two AD5780), but the same steps apply
  to any number and order of AD5791/AD5780 channels.

## Step 1 — Flash Raspberry Pi OS Lite

Download and install Raspberry Pi Imager from <https://www.raspberrypi.com/software/>.

![Raspberry Pi Imager download](c1df390c-9524-49b2-b1d6-b2bf8c7262b1.png)

Choose your Raspberry Pi model. The demo uses a Raspberry Pi 5.

![Choose the device](c514f27b-b15e-407b-b6d2-2969e9b3f045.png)

Then choose the OS.

![Choose the OS](a7e12eef-5df0-41d8-b1cc-f207db77ea7d.png)

Choose **Raspberry Pi OS Lite** and the right bit width for your board: **64-bit** for Pi 4/5
(recommended), or 32-bit only if your hardware does not support 64-bit. Other Debian-based
distributions should also work, but Raspberry Pi OS Lite is what this guide covers.

![Raspberry Pi OS Lite](b3a661bb-7b94-461a-aa79-0d5323f3e809.png)

Click Next. When asked to customize the settings, choose **Edit Settings** and set:

- a username and a strong password (the screenshots show the old demo credentials; do not reuse
  them; any username works and the installer no longer assumes a specific home directory),
- your timezone.

![Customize settings](84514670-40a5-44af-bcd6-2a865653e495.png)

On the Services tab, enable SSH. The screenshots show password authentication; SSH key
authentication is preferred, and the old demo password must not be reused.

![Enable SSH](17875a69-0177-4edd-a8f9-fce8f562c1c7.png)

Confirm the settings and apply them.

![Apply settings](d823458b-0afa-4aa7-8584-ffcbf851ac46.png)

Confirm that there is no valuable data on the card before it is erased.

![Confirm erase](0dc06269-7a05-409f-9301-713a94f72b8c.png)

Wait for the write to finish, then remove the card and put it into the Raspberry Pi.

## Step 2 — First boot and SSH

Power up the Raspberry Pi.

![Power up the Pi](fd00c47e-1e36-41ce-bad4-1042400793e5.jpg)

The first boot takes longer than later boots; about 5 minutes is a reasonable estimate. To find
the Pi's IP address, check your router's admin page.

![Router client list](c1e4546f-761e-4260-8022-2ecd2cbddd10.png)

Connect over SSH with PuTTY or Windows Terminal (`ssh <user>@<pi-ip>`; the screenshot shows an
older demo username).

![SSH login](7df98a3a-3d90-4683-be73-c40da5f9688f.png)

## Step 3 — Enable SPI

Run:

```bash
sudo raspi-config
```

Go to **Interface Options → SPI**, enable the SPI interface, then use Tab to reach Finish and
exit.

![raspi-config](dc96e109-4a6b-40a4-8f0d-84b6914a870d.png)
![Enable SPI](582cbb2d-8168-401a-bef9-7d4137df2a0b.png)

Reboot and reconnect:

```bash
sudo reboot
```

![Reboot](46cb6d05-ca81-4646-b4a8-ac8d08af0dbb.png)

Then check that SPI devices exist:

```bash
ls /dev/spi*
```

![SPI devices](f21c9210-a33c-4d90-8c78-3b84f69bc80e.png)

You should see one or more spidev devices such as `/dev/spidev0.0` and `/dev/spidev0.1` (on some
current images these two appear). The exact names depend on the hardware; if none exist,
re-check the previous steps.

**Warning:** if `/dev/spidev10.0` exists on a Raspberry Pi 5, it is used for southbridge
communication. Do not touch it. It is not present on every image (current Trixie images may have
`dtoverlay=nospi10` under `[pi5]` in `config.txt`).

Once the DAC overlay is active, the generic `/dev/spidev0.x` devices are disabled by the overlay
(the DACs are used through IIO, not spidev). Their disappearance after installation is expected;
after the overlay there may be no `/dev/spi*` devices at all.

## Step 4 — Get the repository

Install git if it is not already present, clone the public repository and enter it:

```bash
sudo apt update && sudo apt install -y git
cd ~
git clone https://github.com/ma-quantumlab/DAC-New-Raspberry-Pi-Based.git
cd DAC-New-Raspberry-Pi-Based
```

The repository is public: no GitHub token or account is needed. The old Dropbox copy and
"copy the script to the boot partition" steps are obsolete (see the appendix).

## Step 5 — Edit channels.conf

`channels.conf` is the only file you normally edit. It lists the DAC channels in order, one per
line:

```
# model  cs_gpio  [spi_hz]
ad5791   8
ad5791   7
ad5780   23
ad5780   24
```

Open it and set it to match your wiring:

```bash
nano channels.conf
```

- `model` — `ad5791` (20-bit) or `ad5780` (18-bit).
- `cs_gpio` — BCM GPIO number of the channel's SYNC/CS line (BCM numbering, not physical pin
  numbers), in the range 0–27. Each GPIO may be used only once, and 1 to 8 channels are
  supported.
- `spi_hz` — optional SPI clock in Hz (1000–125000000); omit it for the default 10 MHz
  (`10000000`). 125 MHz is the Raspberry Pi SPI ceiling, not a recommendation: the DAC's SCLK
  limit (see its datasheet) and signal integrity may require a lower clock; the 10 MHz default
  is conservative.
- `#` starts a comment, on its own line or after the fields; blank lines are ignored.
- The **first channel line is channel 0**, the next is channel 1, and so on. This order is the
  channel index used by `dacctl -c N` and by the generated labels (`ad5791_0`, `ad5780_1`, ...).

For a single AD5791 on GPIO 8, the file is just:

```
ad5791   8
```

Leave the channel lines in the order you want to address them. Save the file (Ctrl+O, Enter,
then Ctrl+X in nano).

## Step 6 — Run the installer

```bash
sudo ./AD57xx-Install-Script.sh
```

If the script is not executable, run `sudo bash AD57xx-Install-Script.sh` instead.

Options:

- `-c FILE`, `--channels FILE` — use a different channel file instead of the `channels.conf`
  next to the script.
- `--no-apt` — do not run `apt-get` at all; fail with a clear message if a required tool or
  package is missing (for offline use once the prerequisites are installed).
- `-h`, `--help` — show usage and exit; works without root.

The installer is idempotent and non-interactive. It:

1. installs only the missing prerequisites with `apt-get` (no upgrade): `build-essential`,
   `dkms`, `device-tree-compiler`, `python3`, and `linux-headers-$(uname -r)` when
   `/lib/modules/$(uname -r)/build` is missing,
2. generates the overlay from `channels.conf` with `tools/gen_overlay.py`, compiles it with
   `dtc` and installs `rpi-ad5791-overlay.dtbo` next to `config.txt` (`/boot/firmware/overlays`,
   or `/boot/overlays` on older images),
3. stages the driver and a generated `dkms.conf` in `/usr/src/ad5791-1.0`, then builds and
   installs the `ad5791` module with DKMS for the running kernel,
4. writes `/etc/modules-load.d/ad5791.conf` so the module also loads at boot,
5. backs up `config.txt` once to `config.txt.pre-ad57xx.bak` and adds
   `dtoverlay=rpi-ad5791-overlay` under an `[all]` section (if no active matching line exists),
6. installs `dacctl` to `/usr/local/bin/dacctl`.

You no longer edit a DTS file by hand. The installer does not open an editor and does not fetch
the ADI `rpi-5.4.y` overlay; the overlay is generated from your `channels.conf`. When the script
finishes it prints the installed paths, an undo command for `config.txt`, and the next steps
(reboot, check the IIO devices, `sudo dacctl --help`). It does not reboot for you.

## Step 7 — Reboot and verify

```bash
sudo reboot
```

Reconnect after a minute or two, then check that the IIO devices exist:

```bash
ls /sys/bus/iio/devices/
```

![IIO devices](fbdf16be-16c8-4514-84d4-2f34d605918e.png)

In the demo there are four DAC channels, so four DAC IIO devices appear (the Pi may also have
other IIO devices). The kernel's `iio:deviceX` number is **not** the channel number you set in
`channels.conf`; the channel number is the suffix of the `label` file:

```bash
cat /sys/bus/iio/devices/iio:device*/label
```

![IIO label](49f34d8f-bd16-497b-9123-755049b263bb.png)

In the screenshot `iio:device0` has the label `ad5780_3`: that is channel 3 of the configuration,
not channel 0. `dacctl -c N` looks for the device labelled `ad5791_<N>` or `ad5780_<N>`, so you do
not need to know the `iio:deviceX` number.

Now test the DAC:

```bash
dacctl -c 0 read
sudo dacctl -c 0 set 1.234
```

`read` reports the current output voltage and raw code and works as a regular user. `set` writes
a real voltage to the DAC output; check your load and allowed input range before running it. On
real hardware the commands that write (`set`, `setraw`, `ramp`, `power`, `mode`, `reset`) need
`sudo`. `-c N` is required; the full command reference is in the
[README](../../README.md#dacctl).

The allowed range comes from the DAC's calibration attributes. The kernel reports
`out_voltage_scale` as a decimal mV/LSB value (about `0.019073504` for an AD5791 with the default
10 V overlay, with offset `-524288`), so the computed range is about -10.000009..+9.999990 V.
`dacctl` accepts the nominal -10..+10 V rails and clamps them to raw 0 / 1048575: `set 10` writes
raw 1048575 (a following `read` reports 9.999990 V), and `set -10` writes raw 0. Values beyond
the accepted range (for example `set 10.1`) are rejected. `set`, `setraw` and `ramp` power the
output up first if it was powered down; `reset` power-cycles the output and leaves it at 0 V.

`sudo dacctl -h` prints the current help:

```
usage: dacctl [-h] [--sysfs-root SYSFS_ROOT] -c CHANNEL [-v]
              {set,setraw,read,power,mode,reset,ramp} ...

Control AD5780/AD5791 DACs through Linux IIO sysfs.

positional arguments:
  {set,setraw,read,power,mode,reset,ramp}
    set                 set the output voltage
    setraw              set the raw DAC code
    read                read back the current output
    power               get or set powerdown status
    mode                get or set powerdown mode
    reset               power-cycle and set output to 0 V
    ramp                ramp to target voltage at a given speed (V/s)

options:
  -h, --help            show this help message and exit
  --sysfs-root SYSFS_ROOT
                        IIO devices directory, given before the command
                        (default: $DACCTL_SYSFS_ROOT or /sys/bus/iio/devices)
  -c CHANNEL, --channel CHANNEL
                        DAC channel: the number after "_" in the label (e.g. 0
                        for ad5791_0)
  -v, --verbose         print device selection, calibration fallback and ramp
                        calibration/plan details

Examples:
  dacctl -c 1 set 1.234
  dacctl -c 0 reset
  dacctl -c 0 ramp -5 0.5
  dacctl --sysfs-root /tmp/fake-iio -c 0 read
```

The exact option formatting in `--help` varies slightly with the Python version: on the Pi's
Python 3.13 it prints `-c, --channel CHANNEL`, while Python 3.14 prints
`-c CHANNEL, --channel CHANNEL`. The options and commands are the same.

## Everyday use

- Change an output: `sudo dacctl -c N set <volts>`. The range comes from the DAC's calibration
  attributes; with the default 10 V overlay the nominal range is -10..+10 V, and the rails are
  clamped to raw 0 / 1048575 (read-back shows the true endpoint, e.g. 9.999990 V for `set 10`).
  Values beyond the accepted range (e.g. `set 10.1`) are rejected. Use `setraw 1048575` for an
  exact full-scale code.
- Read it back: `dacctl -c N read` (works without `sudo`).
- Ramp it: `sudo dacctl -c N ramp <volts> <V/s>` (same range, nominal rails included).
  `SPEED` must be finite and > 0, and the planned duration
  (`abs(target_raw - current_raw) * LSB / SPEED`) must be finite and at most `1e6` s (~11.6
  days); a slower ramp is rejected with `ramp too slow: ...` (exit 2) before anything is
  written. If the requested rate is above what the sysfs write path can sustain, the achieved
  rate may come out somewhat below the requested value (the final code is still exact); the
  statistics print the achieved rate.
- Reset it: `sudo dacctl -c N reset` power-cycles the output and leaves it at 0 V.
- Power-down: `sudo dacctl -c N power down` / `power up`; `dacctl -c N mode` shows the current
  and available modes, and `sudo dacctl -c N mode <MODE>` selects one. A mode change while the
  output is already powered down is stored by the driver and applied on the next power-down write
  (power up, then down again, to apply it).
- Writing a voltage or ramping powers the DAC up first if it was powered down; use
  `power down` / `power up` to change the power state explicitly.
- Change the channel setup: edit `channels.conf`, re-run `sudo ./AD57xx-Install-Script.sh`,
  reboot.
- The installer and the `dacctl` commands that write (`set`, `setraw`, `ramp`, `power`, `mode`,
  `reset`) need `sudo` on real hardware; `read` works without it.

## Troubleshooting

The [README troubleshooting section](../../README.md#troubleshooting) covers the common
failures: no IIO device, wrong or missing label, module not loading, overlay compile/apply
errors, and permission denied. The quick checks:

```bash
grep -n rpi-ad5791-overlay /boot/firmware/config.txt   # or /boot/config.txt
ls /boot/firmware/overlays/rpi-ad5791-overlay.dtbo
sudo dmesg | grep -i -E 'ad5791|overlay|spi'
sudo dkms status
sudo find /var/lib/dkms/ad5791/1.0 -name make.log   # DKMS build log, if the module failed to build
cat /sys/bus/iio/devices/iio:device*/label
```

On current Raspberry Pi OS images (Trixie), `dkms` is in `/usr/sbin` (not on a regular user's
`PATH`) and needs root, so plain `dkms status` fails with `dkms: command not found`; use
`sudo dkms status`.

## Obsolete old flow

These steps are no longer used. They are kept only so the old screenshots still make sense; do
not follow them.

### Dropbox copy to the boot partition

The old guide copied `AD57xx-Install-Script.sh` and `dacctl.py` from a Dropbox folder onto the
TF card root, then moved them from `/boot/firmware` to the home directory after booting.

![Old Dropbox folder](385c9432-dc17-428d-bee9-bce86d27d0ee.png)
![Old move from /boot/firmware](0c2af086-7210-478f-b1dd-296407529420.png)

Now: `git clone` the public repository (Step 4).

### Manual chmod and `sudo bash`

The old guide copied the two files to the home directory and made them executable by hand.

![Old chmod step](83d28763-8aed-467c-90db-fd5dc51541b2.png)

Now: run `sudo ./AD57xx-Install-Script.sh` from the repository directory (or
`sudo bash AD57xx-Install-Script.sh` if the executable bit is not set).

### Old installer and manual overlay editing

The old installer ran `apt upgrade`, fetched the ADI overlay from the `rpi-5.4.y` branch, and
stopped in an editor so the overlay could be edited by hand. The screenshots show that flow.

![Old installer run](430b3c37-99ed-4017-af73-77e75a8c0392.png)

The old guide then asked for these manual edits:

- adding Raspberry Pi 5 compatibility to the overlay,
- changing the `vdd`/`vss` regulator ranges to ±10 V,
- writing `cs-gpios`, `reg`, `label` and `spi-max-frequency` for each channel by hand.

![Old step: add Pi 5 compatible](42304628-fe13-4d34-8f9e-ecd3bc2cf61b.png)
![Old step: edit vdd/vss ranges](5ea3e286-16bc-45ad-b6ad-7a96da6e431c.png)
![Old step: hand-edit the channels](0873f8ea-1f79-4b2e-8728-352153f0795d.png)

Now: the overlay is generated from `channels.conf` by `tools/gen_overlay.py` (Step 5 and Step 6).

### Old installer output

![Old installer finish](75caa6db-351b-4ffb-9333-35bb5dd715ee.png)

The old script ended with the same `dtoverlay=rpi-ad5791-overlay` line and a reboot prompt. The
current installer still tells you to reboot, but it does not prompt for an editor and does not
run `apt upgrade`.
