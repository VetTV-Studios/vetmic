#!/bin/sh
# VetMic user-space install for Fedora Workstation / KDE Plasma.
#
# Uses Fedora's system Python + python3-pyside6 (for native KDE/Wayland tray
# integration) when available, falling back to a local venv if python3-pyside6
# is not installed:
#   plugin   ~/.ladspa/libdeep_filter_ladspa.so          (pinned, SHA-checked)
#   launcher ~/.local/bin/vetmic                         (runs this repo clone)
#   desktop  ~/.local/share/applications/vetmic.desktop
#   icon     ~/.local/share/icons/hicolor/scalable/apps/vetmic.svg
#
# Autostart stays the app's own toggle (~/.config/autostart/vetmic.desktop).
# Re-run after moving the clone: the launcher embeds the clone's path.
set -eu

REPO_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
LAUNCHER="$HOME/.local/bin/vetmic"
VENV="$HOME/.local/share/vetmic/venv"

echo "== 1/4 DeepFilterNet LADSPA plugin (pinned v0.5.6) -> ~/.ladspa/"
sh "$REPO_DIR/scripts/install-plugin.sh" --user

echo "== 2/4 Python + PySide6 check"
if /usr/bin/python3 -c "import PySide6" >/dev/null 2>&1; then
    PYTHON_BIN="/usr/bin/python3"
    echo "Using system Python with native python3-pyside6 ($PYTHON_BIN)"
else
    echo "System python3-pyside6 not found (you can install it with: sudo dnf install python3-pyside6)"
    echo "Falling back to user venv -> $VENV"
    if [ ! -x "$VENV/bin/python" ]; then
        mkdir -p "$(dirname "$VENV")"
        python3 -m venv "$VENV"
    fi
    "$VENV/bin/pip" install PySide6
    PYTHON_BIN="$VENV/bin/python"
fi

echo "== 3/4 Launcher -> $LAUNCHER"
mkdir -p "$HOME/.local/bin"
cat > "$LAUNCHER" <<EOF
#!/bin/sh
# VetMic on Fedora: run the repo clone (see README).
exec env PYTHONPATH="$REPO_DIR\${PYTHONPATH:+:\$PYTHONPATH}" "$PYTHON_BIN" -m vetmic "\$@"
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
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 || true

echo "Installed. Launch with: vetmic   (or the VetMic app-menu entry)"
