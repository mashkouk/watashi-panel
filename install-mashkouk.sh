#!/bin/bash
# mashkouk one-liner installer — same flow as the official installer
# (unpack the tree into /opt/watashi-manager, then run install.sh),
# but the source is this repository's `main` branch, so the panel
# (watashi-panel/src, with the mashkouk telegram bot) comes from here
# instead of mn-hacker/Watashi-Manager.
#
#   bash <(curl -sL https://raw.githubusercontent.com/mashkouk/watashi-panel/main/install-mashkouk.sh)
#
# Optional first argument: another branch of this repository.
# Any further arguments are passed through to install.sh.

set -e
export DEBIAN_FRONTEND=noninteractive

if [ "$(id -u)" -ne 0 ]; then
    echo "This script must be run by root" >&2
    exit 1
fi

BRANCH="${1:-main}"
[ $# -gt 0 ] && shift || true

REPO="mashkouk/watashi-panel"
ZIP_URL="https://github.com/${REPO}/archive/refs/heads/${BRANCH}.zip"

TMP="$(mktemp -d /tmp/watashi-mashkouk.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

echo "Downloading ${ZIP_URL} ..."
curl -fsSL --retry 3 -o "$TMP/src.zip" "$ZIP_URL"

if ! command -v unzip >/dev/null 2>&1; then
    apt-get update -qq && apt-get install -y -qq unzip
fi

mkdir -p "$TMP/tree"
unzip -q -o "$TMP/src.zip" -d "$TMP/tree"

SRC="$(find "$TMP/tree" -mindepth 1 -maxdepth 1 -type d | head -1)"
if [ ! -f "$SRC/install.sh" ] || [ ! -f "$SRC/watashi-panel/src/pyproject.toml" ]; then
    echo "Unexpected archive layout in ${ZIP_URL}; nothing was changed." >&2
    exit 1
fi

mkdir -p /opt/watashi-manager
cp -a "$SRC"/. /opt/watashi-manager/
cd /opt/watashi-manager

# stale generated configs from a previous version (same cleanup the
# official installer does after unpacking a release zip)
rm -f xray/configs/*.json singbox/configs/*.json
rm -f /opt/watashi-manager/xray/configs/05_inbounds_10*.json*
rm -f /opt/watashi-manager/xray/configs/05_inbounds_h2*.json*
rm -f /opt/watashi-manager/xray/configs/05_inbounds_02_realitygrpc*.json*
rm -f /opt/watashi-manager/xray/configs/05_inbounds_02_realityh2*.json*
rm -f /opt/watashi-manager/singbox/configs/05_inbounds_2071_realitygrpc_main.json*
rm -f /opt/watashi-manager/singbox/configs/05_inbounds_20[123][1234]*.json*

bash install.sh --no-gui --no-log "$@"
bash install.sh --no-gui --no-log "$@"
