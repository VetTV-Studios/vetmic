# VetMic — DeepFilterNet noise-suppression tray app for Arch/CachyOS.
# In-repo PKGBUILD: run `makepkg -si` from the repo checkout.
#
# The DeepFilterNet LADSPA plugin is a pinned package source (exact
# version + SHA-256 below, same pin as scripts/install-plugin.sh), so
# makepkg downloads and verifies it and package() installs it to
# /usr/lib/ladspa/ — a fresh install needs no manual plugin step.

pkgname=vetmic
pkgver=0.1.0
pkgrel=1
pkgdesc="NVIDIA Broadcast-style AI microphone noise suppression (DeepFilterNet on PipeWire)"
arch=('x86_64')
url="https://github.com/VetTV-Studios/vetmic"
license=('MIT')
depends=('python' 'pyside6' 'pipewire' 'wireplumber' 'libpulse')

_dfver=0.5.6
_dfasset="libdeep_filter_ladspa-${_dfver}-x86_64-unknown-linux-gnu.so"
source_x86_64=("https://github.com/Rikorose/DeepFilterNet/releases/download/v${_dfver}/${_dfasset}")
sha256sums_x86_64=('2ca3205c2911d389604a826a240e745597d50252b5cab81c8248252b335e2236')
noextract=("${_dfasset}")

package() {
  cd "$startdir"

  # Pinned DeepFilterNet LADSPA plugin (downloaded + verified by makepkg).
  install -Dm755 "$srcdir/${_dfasset}" "$pkgdir/usr/lib/ladspa/libdeep_filter_ladspa.so"

  # App package + assets.
  install -dm755 "$pkgdir/usr/share/vetmic"
  cp -r vetmic "$pkgdir/usr/share/vetmic/"
  find "$pkgdir/usr/share/vetmic" -name __pycache__ -type d -prune -exec rm -rf {} +

  # Plugin install script (user-mode installs / reinstalls).
  install -Dm755 scripts/install-plugin.sh \
    "$pkgdir/usr/share/vetmic/scripts/install-plugin.sh"

  # Launcher, desktop entry, icon, license.
  install -Dm755 packaging/vetmic "$pkgdir/usr/bin/vetmic"
  install -Dm644 packaging/vetmic.desktop "$pkgdir/usr/share/applications/vetmic.desktop"
  install -Dm644 vetmic/assets/vetmic.svg \
    "$pkgdir/usr/share/icons/hicolor/scalable/apps/vetmic.svg"
  install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
}
