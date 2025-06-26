#!/usr/bin/env bash
# install-ad57xx.sh — one-key installer for AD5791/AD5780 DAC driver + DT overlay on Raspberry Pi

set -euo pipefail

# Must run as root
if [[ $EUID -ne 0 ]]; then
  echo "ERROR: This script must be run as root: sudo $0"
  exit 1
fi

# ---------- 1) Basic updates & prerequisites ----------
echo ">> Updating system and installing build tools..."
apt update && apt upgrade -y
apt install -y git bc bison flex dkms raspberrypi-kernel-headers \
               libiio-dev libiio-utils vim python3-pip device-tree-compiler

# ---------- 2) Variables ----------
KVER="$(uname -r)"                           # full kernel version, e.g. 6.12.24-v8+
KVER_SHORT="${KVER%%-*}"                     # short tag for raw.githubusercontent.com
MODULE_NAME="ad5791"
DKMS_VER="1.0"
BUILD_DIR="/usr/src/${MODULE_NAME}-${DKMS_VER}"
TMPDIR="/home/ad5791/ad5791-drivers"
OVERLAY_REPO="https://raw.githubusercontent.com/analogdevicesinc/linux/refs/heads/rpi-5.4.y/arch/arm/boot/dts/overlays"
OVERLAY_NAME="rpi-ad5791-overlay"
CFG_TXT="/boot/firmware/config.txt"
DEST_DIR="/lib/modules/${KVER}/kernel/drivers/iio/dac"
OVERLAYS_DIR="$(dirname "${CFG_TXT}")/overlays"

echo ">> Ensuring ${TMPDIR} exists..."
if [[ ! -d "${TMPDIR}" ]]; then
  mkdir -p "${TMPDIR}"
  echo "   ↳ Created ${TMPDIR}"
fi

# ---------- 3) Fetch & compile standalone kernel module ----------
KVER_TAG="$(echo "$KVER" | sed -E 's/^([0-9]+\.[0-9]+).*/\1/')"

# Then, in section “3) Fetch & compile standalone kernel module”:
pushd "${TMPDIR}" >/dev/null

echo ">> Downloading driver sources from kernel.org (v${KVER_TAG})…"
wget -q "https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/plain/drivers/iio/dac/${MODULE_NAME}.c?h=v${KVER_TAG}" -O "${MODULE_NAME}.c"

wget -q "https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/plain/include/linux/iio/dac/${MODULE_NAME}.h?h=v${KVER_TAG}" -O "${MODULE_NAME}.h"

# Makefile stub
cat > Makefile <<EOF
obj-m += ${MODULE_NAME}.o

all:
        make -C /lib/modules/${KVER}/build M=\$(PWD) modules

clean:
        make -C /lib/modules/${KVER}/build M=\$(PWD) clean
EOF

# build
make all

# ensure destination directory exists
echo ">> Ensuring ${DEST_DIR} exists..."
if [[ ! -d "${DEST_DIR}" ]]; then
  mkdir -p "${DEST_DIR}"
  echo "   ↳ Created ${DEST_DIR}"
fi

# install module
echo ">> Installing ${MODULE_NAME}.ko to ${DEST_DIR}..."
cp -v ${MODULE_NAME}.ko "${DEST_DIR}/"
depmod -a
modprobe ${MODULE_NAME}

popd > /dev/null

# ---------- 4) Register with DKMS ----------
echo ">> Installing via DKMS..."
# prepare DKMS source tree
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}"
cp -a "${TMPDIR}/." "${BUILD_DIR}/"

# create dkms.conf
cat > "${BUILD_DIR}/dkms.conf" <<-EOF
        PACKAGE_NAME="${MODULE_NAME}"
        PACKAGE_VERSION="${DKMS_VER}"
        BUILT_MODULE_NAME[0]="${MODULE_NAME}"
        DEST_MODULE_LOCATION[0]="/kernel/drivers/iio/dac"
        AUTOINSTALL="yes"
EOF

# (also guard DKMS target path)
echo ">> Ensuring DKMS target path exists..."
mkdir -p "${DEST_DIR}"

# add, build, install
dkms remove -m "${MODULE_NAME}" -v "${DKMS_VER}" --all 2>/dev/null || true
dkms add    -m "${MODULE_NAME}" -v "${DKMS_VER}"
dkms build  -m "${MODULE_NAME}" -v "${DKMS_VER}"
dkms install -m "${MODULE_NAME}" -v "${DKMS_VER}"

# ensure auto-load on boot
echo "${MODULE_NAME}" > /etc/modules-load.d/${MODULE_NAME}.conf

# ---------- 5) Device-tree overlay (with interactive edit) ----------
echo ">> Deploying device-tree overlay…"
pushd "${TMPDIR}" > /dev/null

# 5.1) Fetch the .dts
echo "   ↳ Downloading ${OVERLAY_NAME}.dts"
wget -q "${OVERLAY_REPO}/${OVERLAY_NAME}.dts"

# 5.2) Let user edit + compile in a loop
while true; do
  echo
  echo ">>> Opening ${OVERLAY_NAME}.dts for editing (EDITOR=${EDITOR:-vim})"
  ${EDITOR:-vim} "${OVERLAY_NAME}.dts"

  echo ">>> Compiling ${OVERLAY_NAME}.dts → ${OVERLAY_NAME}.dtbo"
  if dtc -@ -I dts -O dtb -o "${OVERLAY_NAME}.dtbo" "${OVERLAY_NAME}.dts"; then
    echo "   ✔ Compilation successful"
    break
  else
    echo "   ✖ Compilation FAILED"
    read -p "Would you like to edit again? [Y/n] " yn
    yn=${yn:-Y}
    if [[ ! "$yn" =~ ^[Yy] ]]; then
      echo "Aborting overlay installation."
      exit 1
    fi
  fi
done

# 5.3) Install the compiled .dtbo
echo "   ↳ Installing ${OVERLAY_NAME}.dtbo to ${OVERLAYS_DIR}"
mkdir -p "${OVERLAYS_DIR}"
cp -v "${OVERLAY_NAME}.dtbo" "${OVERLAYS_DIR}/"

# 5.4) Enable in config.txt if not already present
if ! grep -qE '^[[:space:]]*[^#]+dtoverlay='"${OVERLAY_NAME}" "${CFG_TXT}"; then
  {
    echo ""
    echo "# enable AD57xx DAC overlay"
    echo "dtoverlay=${OVERLAY_NAME}"
  } >> "${CFG_TXT}"
  echo "   ↳ Added dtoverlay=${OVERLAY_NAME} to ${CFG_TXT}"
else
  echo "   ↳ dtoverlay ${OVERLAY_NAME} already enabled in ${CFG_TXT}"
fi

popd > /dev/null

# ---------- 6) Clean up & finish ----------
echo "✅ AD57xx driver & overlay installed."
echo "→ Reboot now to activate:  sudo reboot"