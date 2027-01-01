# Vendored AD5791 / AD5780 IIO DAC driver

This directory carries the out-of-tree Linux kernel driver used by the
installer, so installation does not depend on downloading sources from the
network or on the running kernel shipping an AD5791 header.

## Origin and license

- `ad5791.c` and `ad5791.h` are the upstream Linux kernel driver
  (`drivers/iio/dac/ad5791.c`, `include/linux/iio/dac/ad5791.h`),
  Copyright 2011 Analog Devices Inc., authored by Michael Hennerich
  `<michael.hennerich@analog.com>`.
- The vendored copies were taken from Raspberry Pi kernel build artifacts for
  the 6.12 series, which match mainline Linux v6.12.
- License: **GPL-2.0-only** (SPDX identifiers and copyright notices are kept
  in both files). The rest of this repository is MIT; these driver files
  remain GPL-2.0.

## Changes relative to upstream

1. `ad5791.c`: `#include <linux/iio/dac/ad5791.h>` is now
   `#include "ad5791.h"` so the build uses the vendored header and does not
   require the kernel headers package to ship that file.
2. `Makefile`: rewritten. It uses `KERNELRELEASE ?= $(shell uname -r)` and
   builds against `/lib/modules/$(KERNELRELEASE)/build`, instead of
   hardcoding the install-time kernel release. This is what lets DKMS rebuild
   the module for a different kernel.
3. `README.md`: this file.

No driver logic was changed. `ad5791.c` still reads the legacy platform data
(`struct ad5791_platform_data`: `use_rbuf_gain2`, `vref_pos_mv`,
`vref_neg_mv`) from `spi->dev.platform_data`; the vendored `ad5791.h`
declares exactly those fields, so the `.c`/`.h` pair matches. Device-tree
configurations leave `platform_data` empty and use the `vdd`/`vss` regulators
and the optional `adi,rbuf-gain2-en` property instead.

## Building

Normal installation goes through `AD57xx-Install-Script.sh`, which copies
these files plus a generated `dkms.conf` to `/usr/src/ad5791-1.0` and runs
`dkms add` / `dkms build` / `dkms install`. DKMS builds with
`KERNELRELEASE=${kernelver}` for each kernel it installs into.

Manual build against the running kernel (requires `linux-headers-$(uname -r)`
and `build-essential`):

```bash
make -C driver
make -C driver clean
```

To build for another kernel release, pass it explicitly:

```bash
make -C driver KERNELRELEASE=6.12.34+rpt-rpi-2712
```
