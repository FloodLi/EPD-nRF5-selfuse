#!/usr/bin/env bash
# =============================================================================
# ci_package.sh — reproduce tools/make-ota-nrf52.bat on Linux / CI
# -----------------------------------------------------------------------------
# Produces, from the compiled application hex:
#   <out>/<base>-ota.zip       DFU/OTA package (for the phone/web updater)
#   <out>/<base>-settings.hex  bootloader settings page (with CRC + versions)
#   <out>/<base>-full.hex      SoftDevice + Bootloader + App + Settings merged
#
# Requires: legacy nrfutil (6.x) on PATH, and python3 (for tools/merge_hex.py
# as a mergehex replacement). Run from the repo root.
#
# Usage:
#   tools/ci_package.sh <app.hex> [out_dir]
#
# Environment overrides:
#   FW_VER   application version (default 0x1a, matches make-ota-nrf52.bat)
#   KEY_FILE private signing key (default tools/priv.pem)
# =============================================================================
set -euo pipefail

APP_HEX="${1:?usage: ci_package.sh <app.hex> [out_dir]}"
OUT_DIR="${2:-dist}"

FW_VER="${FW_VER:-0x1a}"
KEY_FILE="${KEY_FILE:-tools/priv.pem}"
BL_HEX="tools/bootloader/bl_nrf52811_xxaa_s112.hex"
SD_HEX="SDK/17.1.0_ddde560/components/softdevice/s112/hex/s112_nrf52_7.3.0_softdevice.hex"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

for f in "$APP_HEX" "$KEY_FILE" "$BL_HEX" "$SD_HEX"; do
  [ -f "$f" ] || { echo "ERROR: missing required file: $f" >&2; exit 1; }
done

mkdir -p "$OUT_DIR"
BASE="$(basename "$APP_HEX" .hex)"
OTA_ZIP="$OUT_DIR/$BASE-ota.zip"
SETTINGS_HEX="$OUT_DIR/$BASE-settings.hex"
FULL_HEX="$OUT_DIR/$BASE-full.hex"

echo ">> Generating DFU/OTA package: $OTA_ZIP"
nrfutil pkg generate \
  --application "$APP_HEX" \
  --key-file "$KEY_FILE" \
  --hw-version 52 \
  --sd-req 0x126 \
  --sd-id 0x126 \
  --application-version "$FW_VER" \
  "$OTA_ZIP"

echo ">> Generating bootloader settings: $SETTINGS_HEX"
nrfutil settings generate \
  --family NRF52810 \
  --application "$APP_HEX" \
  --softdevice "$SD_HEX" \
  --application-version "$FW_VER" \
  --bootloader-version 1 \
  --bl-settings-version 1 \
  --key-file "$KEY_FILE" \
  --no-backup \
  "$SETTINGS_HEX"

echo ">> Merging full image: $FULL_HEX"
# Guard: the app must not run into the bootloader at 0x29000. The linker script
# allows FLASH up to 0x30000, but the S112 bootloader lives at 0x29000..; an app
# larger than 0x10000 bytes would collide and merge_hex would abort. Warn early.
APP_END=$(python3 -I tools/merge_hex.py --print-range "$APP_HEX" 2>/dev/null | awk '{print $2}')
if [ -n "$APP_END" ] && [ $((APP_END)) -gt $((0x29000)) ]; then
  echo "WARNING: application ends at 0x$APP_END, which overlaps the bootloader" \
       "region starting at 0x29000; the full-image merge will fail." >&2
fi
python3 tools/merge_hex.py -o "$FULL_HEX" "$SD_HEX" "$BL_HEX" "$APP_HEX" "$SETTINGS_HEX"

echo ">> Done. Artifacts in $OUT_DIR:"
ls -la "$OUT_DIR"
