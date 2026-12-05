#!/bin/sh
# Install the pinned DeepFilterNet LADSPA plugin for VetMic.
#
#   scripts/install-plugin.sh --user     install to ~/.ladspa/ (default, no sudo)
#   scripts/install-plugin.sh --system   install to /usr/lib/ladspa/ (sudo)
#
# The DeepFilterNet release and checksum below are pinned on purpose:
# VetMic never downloads an unpinned "latest" at install time.
#
# Pinned release: Rikorose/DeepFilterNet v0.5.6 (newest stable, 2023-08-31)
#   https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6
# SHA-256 recorded 2026-12-04 from the asset downloaded from that release.
# (The release publishes no checksum file or API digest, so this value was
# computed from the downloaded asset and is verified on every install.)
set -eu

DEEPFILTERNET_VERSION="0.5.6"
ASSET="libdeep_filter_ladspa-${DEEPFILTERNET_VERSION}-x86_64-unknown-linux-gnu.so"
URL="https://github.com/Rikorose/DeepFilterNet/releases/download/v${DEEPFILTERNET_VERSION}/${ASSET}"
SHA256="2ca3205c2911d389604a826a240e745597d50252b5cab81c8248252b335e2236"
DEST_NAME="libdeep_filter_ladspa.so"

mode="user"
case "${1:---user}" in
    --user)   mode="user" ;;
    --system) mode="system" ;;
    *) echo "usage: $0 [--user|--system]" >&2; exit 2 ;;
esac

if [ "$(uname -m)" != "x86_64" ]; then
    echo "error: this pinned asset is x86_64-only; this machine is $(uname -m)" >&2
    exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Downloading $URL"
curl -fSL -o "$tmp/$ASSET" "$URL"

echo "Verifying SHA-256"
printf '%s  %s\n' "$SHA256" "$tmp/$ASSET" | sha256sum -c -

if [ "$mode" = "user" ]; then
    dest_dir="$HOME/.ladspa"
    mkdir -p "$dest_dir"
    install -m 0755 "$tmp/$ASSET" "$dest_dir/$DEST_NAME"
    echo "Installed $dest_dir/$DEST_NAME (DeepFilterNet $DEEPFILTERNET_VERSION)"
else
    dest_dir="/usr/lib/ladspa"
    if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi
    $SUDO install -Dm 0755 "$tmp/$ASSET" "$dest_dir/$DEST_NAME"
    echo "Installed $dest_dir/$DEST_NAME (DeepFilterNet $DEEPFILTERNET_VERSION)"
fi
