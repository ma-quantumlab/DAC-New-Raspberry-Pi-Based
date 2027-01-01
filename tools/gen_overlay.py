#!/usr/bin/env python3
"""Generate the rpi-ad5791-overlay device-tree source from a channel table.

Usage:
    python3 tools/gen_overlay.py [CHANNELS_FILE]

CHANNELS_FILE has one channel per line:

    <model> <cs_gpio> [spi_hz]

  model    ad5791 (20-bit) or ad5780 (18-bit)
  cs_gpio  BCM GPIO number 0-27 used as chip select
  spi_hz   optional SPI clock in Hz, 1000-125000000 (default 10000000)

Blank lines and everything from '#' to the end of a line are ignored. The
line order is the channel index (0..N-1); 1 to 8 channels are supported.
The complete overlay DTS is printed to stdout; errors go to stderr with a
non-zero exit status. Without an argument, channels.conf next to the tools/
directory is used.

Standard library only; compatible with Python 3.9+.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

PROG = "gen_overlay.py"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CHANNELS_FILE = os.path.join(REPO_ROOT, "channels.conf")

MODELS = ("ad5791", "ad5780")
MIN_CHANNELS = 1
MAX_CHANNELS = 8
GPIO_MIN = 0
GPIO_MAX = 27
SPI_HZ_MIN = 1000
SPI_HZ_MAX = 125000000
DEFAULT_SPI_HZ = 10000000

_UINT_RE = re.compile(r"^[0-9]+$")


class ChannelsError(ValueError):
    """Raised when a channel table is invalid; the message is user-facing."""


def parse_channels(text):
    """Parse channel-table text into a list of (model, cs_gpio, spi_hz) tuples."""
    channels = []
    gpio_lines = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        fields = line.split()
        location = "line %d" % lineno
        if len(fields) not in (2, 3):
            raise ChannelsError(
                "%s: expected '<model> <cs_gpio> [spi_hz]' (2 or 3 fields), got %d: %r"
                % (location, len(fields), " ".join(fields))
            )
        model = fields[0]
        if model not in MODELS:
            raise ChannelsError(
                "%s: model %r is not supported (expected 'ad5791' or 'ad5780')"
                % (location, model)
            )
        gpio_token = fields[1]
        if not _UINT_RE.match(gpio_token):
            raise ChannelsError("%s: cs_gpio %r is not an integer" % (location, gpio_token))
        gpio = int(gpio_token, 10)
        if gpio < GPIO_MIN or gpio > GPIO_MAX:
            raise ChannelsError(
                "%s: cs_gpio %d is out of range (expected %d..%d)"
                % (location, gpio, GPIO_MIN, GPIO_MAX)
            )
        if gpio in gpio_lines:
            raise ChannelsError(
                "%s: cs_gpio %d is already used by the channel on line %d"
                % (location, gpio, gpio_lines[gpio])
            )
        gpio_lines[gpio] = lineno
        spi_hz = DEFAULT_SPI_HZ
        # The range below is the Raspberry Pi SPI controller ceiling; the DAC's own
        # SCLK/datasheet limit may be lower (default 10 MHz, within AD5791/AD5780 specs).
        if len(fields) == 3:
            hz_token = fields[2]
            if not _UINT_RE.match(hz_token):
                raise ChannelsError("%s: spi_hz %r is not an integer" % (location, hz_token))
            spi_hz = int(hz_token, 10)
            if spi_hz < SPI_HZ_MIN or spi_hz > SPI_HZ_MAX:
                raise ChannelsError(
                    "%s: spi_hz %d is out of range (expected %d..%d)"
                    % (location, spi_hz, SPI_HZ_MIN, SPI_HZ_MAX)
                )
        channels.append((model, gpio, spi_hz))
    if not channels:
        raise ChannelsError(
            "no channels defined (expected %d to %d lines of '<model> <cs_gpio> [spi_hz]')"
            % (MIN_CHANNELS, MAX_CHANNELS)
        )
    if len(channels) > MAX_CHANNELS:
        raise ChannelsError(
            "too many channels: %d (maximum is %d)" % (len(channels), MAX_CHANNELS)
        )
    return channels


def render_dts(channels):
    """Return the complete rpi-ad5791-overlay DTS for the parsed channel list."""
    lines = []
    add = lines.append
    add("/dts-v1/;")
    add("/plugin/;")
    add("")
    add("/ {")
    add(
        '\tcompatible = "brcm,bcm2835", "brcm,bcm2708", "brcm,bcm2709", "brcm,bcm2710", "brcm,bcm2711", "brcm,bcm2712";'
    )
    add("")
    for frag, regname, label in ((0, "fixedregulator@0", "vdd"), (1, "fixedregulator@1", "vss")):
        add("\tfragment@%d {" % frag)
        add('\t\ttarget-path = "/";')
        add("\t\t__overlay__ {")
        add("\t\t\t%s: %s {" % (label, regname))
        add('\t\t\t\tcompatible = "regulator-fixed";')
        add('\t\t\t\tregulator-name = "fixed-supply";')
        add("\t\t\t\tregulator-min-microvolt = <10000000>;")
        add("\t\t\t\tregulator-max-microvolt = <10000000>;")
        add("\t\t\t\tregulator-boot-on;")
        add("\t\t\t};")
        add("\t\t};")
        add("\t};")
        add("")
    add("\tfragment@2 {")
    add("\t\ttarget = <&spi0>;")
    add("\t\t__overlay__ {")
    add("\t\t\t#address-cells = <1>;")
    add("\t\t\t#size-cells = <0>;")
    add('\t\t\tstatus = "okay";')
    add("")
    cs_gpios = ", ".join("<&gpio %d 0>" % gpio for _model, gpio, _hz in channels)
    add("\t\t\tcs-gpios = %s;" % cs_gpios)
    add("")
    for index, (model, _gpio, spi_hz) in enumerate(channels):
        add("\t\t\t%s_%d: %s@%d {" % (model, index, model, index))
        add('\t\t\t\tcompatible = "adi,%s";' % model)
        add("\t\t\t\treg = <%d>;" % index)
        add('\t\t\t\tlabel = "%s_%d";' % (model, index))
        add("\t\t\t\tspi-max-frequency = <%d>;" % spi_hz)
        add("\t\t\t\tspi-cpha;")
        add("\t\t\t\tvdd-supply = <&vdd>;")
        add("\t\t\t\tvss-supply = <&vss>;")
        add("\t\t\t};")
    add("\t\t};")
    add("\t};")
    add("")
    for frag, spidev in ((3, "spidev0"), (4, "spidev1")):
        add("\tfragment@%d {" % frag)
        add("\t\ttarget = <&%s>;" % spidev)
        add("\t\t__overlay__ {")
        add('\t\t\tstatus = "disabled";')
        add("\t\t};")
        add("\t};")
        if frag == 3:
            add("")
    add("};")
    add("")
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Generate the rpi-ad5791-overlay device-tree source from a channel table and print it to stdout.",
        epilog=(
            "Channel table lines: '<model> <cs_gpio> [spi_hz]' with model ad5791 or ad5780, "
            "cs_gpio 0-27 (unique), spi_hz 1000-125000000 (default 10000000). "
            "Blank lines and '#' comments are ignored; line order is the channel index; "
            "1 to 8 channels are supported."
        ),
    )
    parser.add_argument(
        "channels_file",
        nargs="?",
        default=DEFAULT_CHANNELS_FILE,
        help="channel table to read (default: %(default)s)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        with open(args.channels_file, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        print(
            "%s: error: cannot read channels file %r: %s" % (PROG, args.channels_file, exc.strerror or exc),
            file=sys.stderr,
        )
        return 1
    except UnicodeDecodeError as exc:
        print(
            "%s: error: channels file %r is not valid UTF-8 text: %s" % (PROG, args.channels_file, exc),
            file=sys.stderr,
        )
        return 1
    try:
        channels = parse_channels(text)
    except ChannelsError as exc:
        print("%s: error: %s: %s" % (PROG, args.channels_file, exc), file=sys.stderr)
        return 1
    payload = render_dts(channels).encode("utf-8")
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None:
        stream.write(payload)
        stream.flush()
    else:
        sys.stdout.write(payload.decode("utf-8"))
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
