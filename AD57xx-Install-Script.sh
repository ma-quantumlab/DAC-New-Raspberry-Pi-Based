#!/usr/bin/env bash
# AD57xx-Install-Script.sh - install the AD5791/AD5780 IIO DAC driver and the
# rpi-ad5791-overlay device-tree overlay on Raspberry Pi OS (Bookworm/Trixie).
#
# Idempotent and non-interactive; safe to re-run. What it does:
#   1. Installs only the missing build prerequisites (build-essential, dkms,
#      device-tree-compiler, linux-headers-$(uname -r), python3). It never
#      upgrades the system or installs unrelated packages.
#   2. Stages the vendored driver/ sources in
#      /usr/src/ad5791-1.0 with a dkms.conf whose MAKE/CLEAN commands pass
#      KERNELRELEASE=${kernelver}, so DKMS can rebuild for any kernel.
#   3. Generates the overlay DTS from a channel table with tools/gen_overlay.py,
#      compiles it with dtc and installs rpi-ad5791-overlay.dtbo next to
#      config.txt.
#   4. Backs up config.txt once (config.txt.pre-ad57xx.bak) and adds
#      dtoverlay=rpi-ad5791-overlay only if no active matching line exists.
#   5. Installs dacctl.py to /usr/local/bin/dacctl when it sits next to this
#      script.
#
# The script only runs main() when executed, so tests can source it to call
# the helper functions without installing anything.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
readonly SCRIPT_DIR
readonly MODULE_NAME="ad5791"
readonly DKMS_VERSION="1.0"
readonly DKMS_SRC_DIR="/usr/src/${MODULE_NAME}-${DKMS_VERSION}"
readonly OVERLAY_NAME="rpi-ad5791-overlay"
readonly CONFIG_BACKUP_SUFFIX=".pre-ad57xx.bak"
readonly DACCTL_SOURCE="${SCRIPT_DIR}/dacctl.py"
readonly DACCTL_DEST="/usr/local/bin/dacctl"
readonly MODULES_LOAD_FILE="/etc/modules-load.d/${MODULE_NAME}.conf"
readonly GEN_OVERLAY="${SCRIPT_DIR}/tools/gen_overlay.py"
readonly DRIVER_SRC_DIR="${SCRIPT_DIR}/driver"

CHANNELS_FILE=""
NO_APT=0
BUILD_TMP=""

log()  { printf '>> %s\n' "$*"; }
info() { printf '   %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage_error() {
  printf 'ERROR: %s\n' "$*" >&2
  printf "Try '%s --help' for more information.\n" "$(basename -- "$0")" >&2
  exit 2
}

usage() {
  cat <<EOF
Usage: sudo ./AD57xx-Install-Script.sh [OPTIONS]

Build and install the AD5791/AD5780 IIO DAC kernel driver (via DKMS) and the
rpi-ad5791-overlay device-tree overlay on Raspberry Pi OS.

The overlay is generated from a channel table, compiled with dtc, installed
next to config.txt and enabled there with dtoverlay=${OVERLAY_NAME}.
The script is idempotent and non-interactive: re-running it rebuilds and
reinstalls the driver and overlay but never duplicates the config.txt entry.

Options:
  -c, --channels FILE   Channel table used to generate the overlay
                        (default: ${SCRIPT_DIR}/channels.conf)
      --no-apt          Do not run apt-get at all; fail with a clear message if
                        a required package or tool is missing (offline use).
  -h, --help            Show this help and exit (works without root).

Channel table format (one channel per line, '#' starts a comment):
  <model> <cs_gpio> [spi_hz]
    model    ad5791 or ad5780
    cs_gpio  BCM GPIO number 0-27 used as chip select
    spi_hz   optional SPI clock in Hz, 1000-125000000 (default 10000000)
  1 to 8 channels are supported; line order is the channel index.
  Default channel table:
    ad5791 8
    ad5791 7
    ad5780 23
    ad5780 24

Installed paths:
  ${DKMS_SRC_DIR}/              driver sources + generated dkms.conf (DKMS)
  /boot/firmware/overlays/${OVERLAY_NAME}.dtbo   (or /boot/overlays/...)
  config.txt: /boot/firmware/config.txt if present, else /boot/config.txt;
              backed up once to config.txt${CONFIG_BACKUP_SUFFIX} before editing
  ${DACCTL_DEST}                if dacctl.py sits next to this script
  ${MODULES_LOAD_FILE}    loads ${MODULE_NAME} at boot

Exit status: 0 on success, 1 on installation errors, 2 on usage errors.
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      -c|--channels)
        [[ $# -ge 2 && -n "$2" ]] || usage_error "option $1 requires a file argument"
        CHANNELS_FILE="$2"
        shift 2
        ;;
      --channels=*)
        CHANNELS_FILE="${1#*=}"
        [[ -n "${CHANNELS_FILE}" ]] || usage_error "option --channels requires a file argument"
        shift
        ;;
      --no-apt)
        NO_APT=1
        shift
        ;;
      -*)
        usage_error "unknown option: $1"
        ;;
      *)
        usage_error "unexpected argument: $1"
        ;;
    esac
  done
}

pkg_installed() {
  local status
  command -v dpkg-query >/dev/null 2>&1 || return 1
  status="$(dpkg-query -W -f='${Status}' "$1" 2>/dev/null || true)"
  [[ "${status}" == "install ok installed" ]]
}

require_commands() {
  local missing=()
  local cmd
  for cmd in "$@"; do
    command -v "${cmd}" >/dev/null 2>&1 || missing+=("${cmd}")
  done
  if (( ${#missing[@]} > 0 )); then
    printf 'ERROR: required tool(s) missing: %s\n' "${missing[*]}" >&2
    return 1
  fi
}

ensure_prereqs() {
  local kver="$1"
  local -a missing_pkgs=()
  local pkg
  if (( NO_APT )); then
    log "--no-apt: skipping apt-get; checking required tools."
    require_commands make gcc dkms dtc python3 || die "--no-apt was given but required tools are missing (see the list above). Install build-essential, dkms, device-tree-compiler, linux-headers-${kver} and python3, then re-run."
  elif command -v apt-get >/dev/null 2>&1 && command -v dpkg-query >/dev/null 2>&1; then
    for pkg in build-essential dkms device-tree-compiler python3; do
      pkg_installed "${pkg}" || missing_pkgs+=("${pkg}")
    done
    if [[ ! -e "/lib/modules/${kver}/build" ]]; then
      pkg_installed "linux-headers-${kver}" || missing_pkgs+=("linux-headers-${kver}")
    fi
    if (( ${#missing_pkgs[@]} > 0 )); then
      log "Installing missing packages: ${missing_pkgs[*]}"
      if ! DEBIAN_FRONTEND=noninteractive apt-get update; then
        die "apt-get update failed. Fix networking or the apt sources and re-run, or re-run with --no-apt if the required tools are already installed."
      fi
      if ! DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing_pkgs[@]}"; then
        die "apt-get failed to install: ${missing_pkgs[*]}. If linux-headers-${kver} is unavailable, install the headers matching the running kernel (or update the system so kernel and headers agree), reboot and re-run."
      fi
    else
      log "All required packages are already installed; skipping apt."
    fi
    require_commands make gcc dkms dtc python3 || die "Required tools are still missing after package installation (see the list above)."
  else
    warn "apt-get/dpkg-query not found; skipping package installation and checking tools instead."
    require_commands make gcc dkms dtc python3 || die "Required tools are missing (see the list above) and apt-get is unavailable to install them."
  fi
  if [[ ! -e "/lib/modules/${kver}/build" ]]; then
    die "Kernel headers for ${kver} are missing (expected /lib/modules/${kver}/build). Install linux-headers-${kver} (on Raspberry Pi OS: sudo apt-get install linux-headers-\$(uname -r)) and re-run."
  fi
}

check_platform() {
  local arch model=""
  if [[ "$(uname -s)" != "Linux" ]]; then
    die "This installer only supports Linux (detected: $(uname -s))."
  fi
  arch="$(uname -m)"
  if [[ -r /proc/device-tree/model ]]; then
    model="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)"
  fi
  case "${arch}" in
    aarch64|armv7l|armv6l)
      ;;
    *)
      warn "Unexpected architecture '${arch}' (Raspberry Pi OS uses aarch64 or armv7l); continuing anyway."
      ;;
  esac
  if [[ "${model}" != *"Raspberry Pi"* ]]; then
    if [[ -n "${model}" ]]; then
      warn "Raspberry Pi hardware not detected (device-tree model: ${model}); continuing, but the overlay steps target Raspberry Pi OS."
    else
      warn "Raspberry Pi hardware not detected (/proc/device-tree/model unavailable); continuing, but the overlay steps target Raspberry Pi OS."
    fi
  fi
}

find_config_txt() {
  if [[ -f /boot/firmware/config.txt ]]; then
    printf '%s\n' /boot/firmware/config.txt
  elif [[ -f /boot/config.txt ]]; then
    printf '%s\n' /boot/config.txt
  else
    return 1
  fi
}

write_dkms_conf() { # DIR
  local dir="$1"
  cat > "${dir}/dkms.conf" <<'EOF'
PACKAGE_NAME="ad5791"
PACKAGE_VERSION="1.0"
BUILT_MODULE_NAME[0]="ad5791"
BUILT_MODULE_LOCATION[0]="."
DEST_MODULE_LOCATION[0]="/kernel/drivers/iio/dac"
AUTOINSTALL="yes"
MAKE[0]="make -C /lib/modules/${kernelver}/build M=${dkms_tree}/${PACKAGE_NAME}/${PACKAGE_VERSION}/build KERNELRELEASE=${kernelver} modules"
CLEAN="make -C /lib/modules/${kernelver}/build M=${dkms_tree}/${PACKAGE_NAME}/${PACKAGE_VERSION}/build KERNELRELEASE=${kernelver} clean"
EOF
}

stage_driver() { # no arguments: fills /usr/src/ad5791-1.0 from the vendored driver/
  local dest="${DKMS_SRC_DIR}"
  local f
  for f in ad5791.c ad5791.h Makefile; do
    [[ -s "${DRIVER_SRC_DIR}/${f}" ]] || die "Vendored driver file is missing or empty: ${DRIVER_SRC_DIR}/${f}"
  done
  rm -rf -- "${dest}"
  install -d -m 0755 "${dest}"
  install -m 0644 "${DRIVER_SRC_DIR}/ad5791.c" "${DRIVER_SRC_DIR}/ad5791.h" "${DRIVER_SRC_DIR}/Makefile" "${dest}/"
  write_dkms_conf "${dest}"
  info "Staged ${dest}/ (ad5791.c, ad5791.h, Makefile, dkms.conf)"
}

install_driver_dkms() { # KVER
  local kver="$1"
  local ko_path=""
  if dkms status -m "${MODULE_NAME}" -v "${DKMS_VERSION}" 2>/dev/null | grep -q .; then
    log "Removing previous DKMS registration for ${MODULE_NAME}/${DKMS_VERSION} ..."
    if ! dkms remove -m "${MODULE_NAME}" -v "${DKMS_VERSION}" --all; then
      die "dkms remove failed for ${MODULE_NAME}/${DKMS_VERSION}. Run 'sudo dkms remove -m ${MODULE_NAME} -v ${DKMS_VERSION} --all' manually and re-run the installer."
    fi
  fi
  log "Registering ${MODULE_NAME}/${DKMS_VERSION} with DKMS from ${DKMS_SRC_DIR} ..."
  if ! dkms add -m "${MODULE_NAME}" -v "${DKMS_VERSION}"; then
    die "dkms add failed. If a stale registration exists, run 'sudo dkms remove -m ${MODULE_NAME} -v ${DKMS_VERSION} --all' and re-run the installer."
  fi
  log "Building ${MODULE_NAME}/${DKMS_VERSION} for kernel ${kver} ..."
  if ! dkms build -m "${MODULE_NAME}" -v "${DKMS_VERSION}" -k "${kver}"; then
    die "DKMS build failed for kernel ${kver}. See the output above and the DKMS build log (sudo find /var/lib/dkms/${MODULE_NAME}/${DKMS_VERSION} -name make.log); check that linux-headers-${kver} matches the running kernel."
  fi
  log "Installing ${MODULE_NAME}/${DKMS_VERSION} for kernel ${kver} ..."
  if ! dkms install -m "${MODULE_NAME}" -v "${DKMS_VERSION}" -k "${kver}"; then
    die "DKMS install failed for kernel ${kver}. Check 'dkms status' and the output above."
  fi
  if ! dkms status -m "${MODULE_NAME}" -v "${DKMS_VERSION}" -k "${kver}" 2>/dev/null | grep -q 'installed'; then
    die "DKMS did not report ${MODULE_NAME}/${DKMS_VERSION} as installed for kernel ${kver}; check 'dkms status'."
  fi
  if command -v modinfo >/dev/null 2>&1; then
    ko_path="$(modinfo -k "${kver}" -F filename "${MODULE_NAME}" 2>/dev/null || true)"
  fi
  if [[ -n "${ko_path}" ]]; then
    info "Installed module: ${ko_path}"
  elif [[ -f "/lib/modules/${kver}/updates/dkms/${MODULE_NAME}.ko" ]]; then
    info "Installed module: /lib/modules/${kver}/updates/dkms/${MODULE_NAME}.ko"
  elif [[ -f "/lib/modules/${kver}/kernel/drivers/iio/dac/${MODULE_NAME}.ko" ]]; then
    info "Installed module: /lib/modules/${kver}/kernel/drivers/iio/dac/${MODULE_NAME}.ko"
  else
    die "DKMS reported success but no installed ${MODULE_NAME}.ko could be found under /lib/modules/${kver}/."
  fi
}

warn_legacy_module() { # KVER
  local kver="$1"
  local legacy_ko="/lib/modules/${kver}/kernel/drivers/iio/dac/${MODULE_NAME}.ko"
  local dkms_ko="/lib/modules/${kver}/updates/dkms/${MODULE_NAME}.ko"
  if [[ -e "${legacy_ko}" && -e "${dkms_ko}" ]]; then
    warn "Found an old manually-installed module copy at ${legacy_ko}. The DKMS-managed module is ${dkms_ko}; remove the stale copy to avoid confusion: sudo rm -f '${legacy_ko}' && sudo depmod -a"
  fi
}

ensure_modules_load() {
  local tmp
  install -d -m 0755 /etc/modules-load.d
  tmp="$(mktemp "${BUILD_TMP}/modules-load.XXXXXX")"
  printf '%s\n' "${MODULE_NAME}" > "${tmp}"
  if [[ -f "${MODULES_LOAD_FILE}" ]] && cmp -s "${tmp}" "${MODULES_LOAD_FILE}"; then
    info "${MODULES_LOAD_FILE} is already up to date."
  else
    install -m 0644 "${tmp}" "${MODULES_LOAD_FILE}"
    info "Wrote ${MODULES_LOAD_FILE} so ${MODULE_NAME} also loads at boot."
  fi
}

build_overlay() { # OUT_DIR
  local out_dir="$1"
  local dts="${out_dir}/${OVERLAY_NAME}.dts"
  local dtbo="${out_dir}/${OVERLAY_NAME}.dtbo"
  [[ -f "${CHANNELS_FILE}" ]] || die "Channels file not found: ${CHANNELS_FILE}"
  [[ -f "${GEN_OVERLAY}" ]] || die "Overlay generator not found: ${GEN_OVERLAY}"
  log "Generating overlay DTS from ${CHANNELS_FILE} ..."
  if ! python3 "${GEN_OVERLAY}" "${CHANNELS_FILE}" > "${dts}"; then
    die "Overlay generation failed; fix ${CHANNELS_FILE} (see the error above) and re-run."
  fi
  if ! dtc -@ -I dts -O dtb -o "${dtbo}" "${dts}" >/dev/null; then
    die "dtc failed to compile the generated overlay. Reproduce with: python3 '${GEN_OVERLAY}' '${CHANNELS_FILE}' | dtc -@ -I dts -O dtb -o /tmp/${OVERLAY_NAME}.dtbo"
  fi
  [[ -s "${dtbo}" ]] || die "dtc did not produce ${dtbo}."
  info "Compiled ${dtbo}"
}

config_has_overlay() { # CFG_TXT
  local cfg="$1"
  grep -qE '^[[:space:]]*dtoverlay[[:space:]]*=[[:space:]]*rpi-ad5791-overlay(\.dtbo)?([[:space:]]*,.*)?([[:space:]]*#.*)?[[:space:]]*$' "${cfg}"
}

enable_overlay_in_config() { # CFG_TXT
  local cfg="$1"
  local bak="${cfg}${CONFIG_BACKUP_SUFFIX}"
  if config_has_overlay "${cfg}"; then
    info "dtoverlay=${OVERLAY_NAME} is already enabled in ${cfg}; leaving it unchanged."
    return 0
  fi
  if [[ ! -e "${bak}" ]]; then
    cp -p -- "${cfg}" "${bak}" || die "Could not back up ${cfg} to ${bak}."
    info "Backed up ${cfg} to ${bak}"
  fi
  if ! printf '\n# AD57xx DAC overlay (added by AD57xx-Install-Script.sh)\n[all]\ndtoverlay=%s\n' "${OVERLAY_NAME}" >> "${cfg}"; then
    die "Could not append dtoverlay=${OVERLAY_NAME} to ${cfg}."
  fi
  info "Added dtoverlay=${OVERLAY_NAME} to ${cfg} (under [all])."
}

install_overlay() { # BUILD_DIR CFG_TXT
  local build_dir="$1" cfg="$2"
  local overlays_dir
  overlays_dir="$(dirname -- "${cfg}")/overlays"
  install -d -m 0755 "${overlays_dir}"
  install -m 0644 "${build_dir}/${OVERLAY_NAME}.dtbo" "${overlays_dir}/${OVERLAY_NAME}.dtbo"
  [[ -f "${overlays_dir}/${OVERLAY_NAME}.dtbo" ]] || die "Overlay file was not installed to ${overlays_dir}."
  info "Installed ${overlays_dir}/${OVERLAY_NAME}.dtbo"
  enable_overlay_in_config "${cfg}"
}

install_dacctl() {
  if [[ -f "${DACCTL_SOURCE}" ]]; then
    install -m 0755 "${DACCTL_SOURCE}" "${DACCTL_DEST}"
    info "Installed ${DACCTL_DEST} (from ${DACCTL_SOURCE})"
  else
    warn "dacctl.py not found at ${DACCTL_SOURCE}; skipping dacctl installation."
  fi
}

print_summary() { # CFG_TXT KVER
  local cfg="$1" kver="$2"
  local overlays_dir backup
  overlays_dir="$(dirname -- "${cfg}")/overlays"
  backup="${cfg}${CONFIG_BACKUP_SUFFIX}"
  printf '\n'
  log "AD57xx driver and overlay installation complete."
  info "Kernel:   ${kver}"
  info "Driver:   ${MODULE_NAME}/${DKMS_VERSION} via DKMS, sources in ${DKMS_SRC_DIR}"
  info "Overlay:  ${overlays_dir}/${OVERLAY_NAME}.dtbo"
  info "Boot cfg: ${cfg} (dtoverlay=${OVERLAY_NAME})"
  info "Channels: ${CHANNELS_FILE}"
  if [[ -f "${DACCTL_DEST}" ]]; then
    info "dacctl:   ${DACCTL_DEST}"
  fi
  printf '\nNext steps:\n'
  printf '  1. Reboot to load the overlay and the new module:  sudo reboot\n'
  printf '  2. After reboot, check the IIO devices:  ls /sys/bus/iio/devices/\n'
  printf '  3. Control the DACs:  sudo dacctl --help\n'
  printf 'To change the channel setup, edit %s and re-run this installer.\n' "${CHANNELS_FILE}"
  if [[ -f "${backup}" ]]; then
    printf 'To undo the config.txt change, restore the backup and reboot:\n'
    printf "  sudo cp '%s' '%s' && sudo reboot\n" "${backup}" "${cfg}"
  fi
}

cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -n "${BUILD_TMP}" && -d "${BUILD_TMP}" ]]; then
    rm -rf -- "${BUILD_TMP}" || true
  fi
  exit "${rc}"
}

main() {
  local kver cfg_txt hint
  parse_args "$@"
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    printf -v hint '%q ' "${SCRIPT_DIR}/AD57xx-Install-Script.sh" "$@"
    die "Root privileges are required to install packages, DKMS modules and the boot overlay. Re-run with: sudo ${hint% }"
  fi
  if [[ -z "${CHANNELS_FILE}" ]]; then
    CHANNELS_FILE="${SCRIPT_DIR}/channels.conf"
  fi
  [[ -f "${CHANNELS_FILE}" ]] || die "Channels file not found: ${CHANNELS_FILE}"
  CHANNELS_FILE="$(cd -- "$(dirname -- "${CHANNELS_FILE}")" && pwd -P)/$(basename -- "${CHANNELS_FILE}")"
  check_platform
  cfg_txt="$(find_config_txt)" || die "Could not find config.txt (looked for /boot/firmware/config.txt and /boot/config.txt). This installer targets Raspberry Pi OS."
  kver="$(uname -r)"
  ensure_prereqs "${kver}"
  BUILD_TMP="$(mktemp -d "${TMPDIR:-/tmp}/ad57xx-install.XXXXXX")"
  trap cleanup EXIT
  log "AD57xx installer: kernel ${kver}, config ${cfg_txt}, channels ${CHANNELS_FILE}"
  build_overlay "${BUILD_TMP}"
  log "Staging driver sources ..."
  stage_driver
  install_driver_dkms "${kver}"
  ensure_modules_load
  install_overlay "${BUILD_TMP}" "${cfg_txt}"
  install_dacctl
  warn_legacy_module "${kver}"
  print_summary "${cfg_txt}" "${kver}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
