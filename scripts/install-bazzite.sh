#!/bin/sh
# VetMic user-space install for Bazzite (Fedora Atomic, immutable root).
#
# Everything lands in user space — no system install, no rpm-ostree layering:
#   plugin   ~/.ladspa/libdeep_filter_ladspa.so          (pinned, SHA-checked)
#   venv     ~/.local/share/vetmic/venv                  (PySide6)
#   launcher ~/.local/bin/vetmic                         (runs this repo clone)
#   desktop  ~/.local/share/applications/vetmic.desktop
#   icon     ~/.local/share/icons/hicolor/scalable/apps/vetmic.svg
#
# Autostart stays the app's own toggle (~/.config/autostart/vetmic.desktop).
# Re-run after moving the clone: the launcher embeds the clone's path.
set -eu

REPO_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
VENV="$HOME/.local/share/vetmic/venv"
LAUNCHER="$HOME/.local/bin/vetmic"

echo "== 1/4 DeepFilterNet LADSPA plugin (pinned v0.5.6) -> ~/.ladspa/"
sh "$REPO_DIR/scripts/install-plugin.sh" --user

echo "== 2/4 Python venv -> $VENV (system Python untouched)"
if [ ! -x "$VENV/bin/python" ]; then
    mkdir -p "$(dirname "$VENV")"
    python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install PySide6

echo "== 3/4 Launcher -> $LAUNCHER"
mkdir -p "$HOME/.local/bin"
cat > "$LAUNCHER" <<EOF
#!/bin/sh
# VetMic on Bazzite: run the repo clone with its own venv (see README).
exec env PYTHONPATH="$REPO_DIR\${PYTHONPATH:+:\$PYTHONPATH}" "$VENV/bin/python" -m vetmic "\$@"
EOF
chmod 0755 "$LAUNCHER"

echo "== 4/4 Desktop entry + icon"
mkdir -p "$HOME/.local/share/applications" \
         "$HOME/.local/share/icons/hicolor/scalable/apps"
sed "s|^Exec=vetmic\$|Exec=$LAUNCHER|" "$REPO_DIR/packaging/vetmic.desktop" \
    > "$HOME/.local/share/applications/vetmic.desktop"
install -m 0644 "$REPO_DIR/vetmic/assets/vetmic.svg" \
    "$HOME/.local/share/icons/hicolor/scalable/apps/vetmic.svg"
command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database "$HOME/.local/share/applications" || true

echo "Installed. Launch with: vetmic   (or the VetMic app-menu entry)"
