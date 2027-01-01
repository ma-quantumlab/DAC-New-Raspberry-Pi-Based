# Changelog

## Modernization

See [Changes from the old flow and compatibility](README.md#changes-from-the-old-flow-and-compatibility)
in the README for the full old-to-new mapping. In short:

- Installer: no `apt upgrade`; installs only the missing `build-essential`, `dkms`,
  `device-tree-compiler`, `python3` and `linux-headers-$(uname -r)`. `--fetch-driver` was removed
  (the kernel.org download failed to build on kernel 6.18); the vendored `driver/` is built
  through DKMS only.
- Overlay: generated from `channels.conf` by `tools/gen_overlay.py`; no network download and no
  vim editing.
- Distribution: public `git clone`; no Dropbox/boot-partition copy and no token.
- `dacctl`: calibrated decimal `out_voltage_scale`/`out_voltage_offset` (legacy ±10 V fallback
  only), output powered up before `set`/`setraw`/`ramp`, `reset` leaves 0 V, throttled ramp
  progress plus statistics, `--sysfs-root` simulation, `-c/--channel` required.
- Docs: do not reuse the old demo credentials shown in the screenshots; corrections for
  `spi_hz`, `sudo dkms status`, file permissions, the conditional `/dev/spidev10.0`, and the
  `read` read-back caveat.
- Unchanged: file names, `dacctl` commands, `dtoverlay=rpi-ad5791-overlay`, label format
  `ad5791_<N>`/`ad5780_<N>`, and `sudo ./AD57xx-Install-Script.sh`; existing installs get a
  warning about a legacy manual `.ko` copy.
