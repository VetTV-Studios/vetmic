# VetMic

NVIDIA Broadcast–style AI microphone noise suppression for Linux (Arch / CachyOS,
Fedora KDE, and Bazzite), using [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet)
on PipeWire.
A small Qt tray app turns DeepFilterNet's LADSPA plugin into a virtual
microphone — "VetMic — Noise-Canceling Microphone" — that Discord, OBS,
Zoom, and browsers can select. No GPU needed; DeepFilterNet runs on CPU
at 48 kHz and adds ~20 ms latency.

VetMic's own code is MIT (see `LICENSE`). DeepFilterNet is MIT/Apache-2.0.

## Install (Arch / CachyOS)

From a repo checkout:

```sh
makepkg -si
```

The PKGBUILD installs the app to `/usr/share/vetmic/` with a `/usr/bin/vetmic`
launcher, a desktop entry, the tray icon, and the pinned DeepFilterNet
LADSPA plugin to `/usr/lib/ladspa/`. Runtime dependencies: `python`,
`pyside6`, `pipewire`, `wireplumber`, `libpulse` (for `pactl`).

### Pinned plugin

| Item | Value |
|---|---|
| DeepFilterNet release | [v0.5.6](https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6) (newest stable) |
| Asset | `libdeep_filter_ladspa-0.5.6-x86_64-unknown-linux-gnu.so` |
| SHA-256 | `2ca3205c2911d389604a826a240e745597d50252b5cab81c8248252b335e2236` |

The version and checksum are recorded in the `PKGBUILD` and in
`scripts/install-plugin.sh`; installs never fetch an unpinned "latest".
(The upstream release publishes no checksum file, so the SHA-256 was
recorded from the downloaded asset and is verified on every install.)

To install just the plugin without the package (e.g. per-user, no sudo):

```sh
scripts/install-plugin.sh --user     # -> ~/.ladspa/libdeep_filter_ladspa.so
scripts/install-plugin.sh --system   # -> /usr/lib/ladspa/libdeep_filter_ladspa.so
```

## Install (Fedora / Fedora KDE)

On Fedora Workstation / KDE Plasma, VetMic installs into user space (no `sudo`
required) and uses Fedora's native `python3-pyside6` package for clean KDE
Wayland/tray integration (falling back to a local venv if `python3-pyside6` is
not installed):

```sh
sudo dnf install python3-pyside6   # optional, recommended for native Qt/KDE integration
git clone https://github.com/VetTV-Studios/vetmic.git ~/Projects/vetmic
cd ~/Projects/vetmic
scripts/install-fedora.sh
```

Runtime dependencies come from Fedora: PipeWire, WirePlumber, `pactl`
(`pulseaudio-utils`), `pw-record` (`pipewire-utils`), Python 3, and
`python3-pyside6`. Verified on Fedora 45 KDE Plasma (Wayland) with PipeWire
1.6.12, Python 3.15.2, and PySide6 6.12.1 (2026-12-14).

## Install (Bazzite / Fedora Atomic)

Bazzite's root filesystem is immutable, so there is no system install and
no `rpm-ostree` layering: everything goes in user space, and the app runs
from the repo clone. From a checkout:

```sh
git clone https://github.com/VetTV-Studios/vetmic.git ~/Projects/vetmic
cd ~/Projects/vetmic
scripts/install-bazzite.sh
```

The script does, in order:

1. **Plugin** — runs `scripts/install-plugin.sh --user`, so the pinned
   DeepFilterNet v0.5.6 plugin lands in `~/.ladspa/` with its SHA-256
   verified (same pin as above).
2. **Python env** — creates a venv at `~/.local/share/vetmic/venv` and
   installs PySide6 into it. The system Python is never touched.
3. **Launcher + desktop entry** — writes `~/.local/bin/vetmic` (runs this
   clone with that venv; re-run the script if you move the clone), a
   desktop entry in `~/.local/share/applications/`, and the tray icon
   under `~/.local/share/icons/`. Autostart uses the app's existing
   Settings toggle (`~/.config/autostart/vetmic.desktop`), which points
   at the user launcher.

Runtime dependencies come from the Bazzite image itself: PipeWire,
WirePlumber, `pactl` (libpulse), Python 3. Verified on Bazzite 45
(Kinoite) with PipeWire 1.6.11, Python 3.15.2, PySide6 6.12.1
(2026-12-08). The Arch/PKGBUILD path above is unchanged for CachyOS.

## Run

Launch **VetMic** from the app menu or run `vetmic`. The tray menu toggles
noise suppression; Settings picks the physical microphone, the suppression
strength (Attenuation Limit, 0–100 dB, default 24 dB), the built-in
DeepFilterNet SNR noise gate (Min processing threshold, −15 to +35 dB,
default −15 dB / off), Gate Buffer (0–10 frames / 0–100 ms), Post Filter
(Beta, 0.000–0.050), whether VetMic becomes the default microphone while
enabled (your previous default is restored on disable/quit; the default
*output* is never touched), and autostart on login. All slider changes apply
on release — expect a sub-second dropout.

State lives in `~/.config/vetmic/config.json`; logs in
`~/.local/state/vetmic/` (`app.log`, `filter-chain.log`).

## Output health watchdog

On 2026-12-06 VetMic failed silently: the filter chain was alive while
the virtual source delivered pure zeros, and the tray showed "on" the
whole time. So while suppression is enabled, VetMic now measures the
audio itself: every ~2.5 s it samples 1 s from the physical mic and
from the VetMic source at the same time (`pw-record` by node name,
RMS in dBFS). A window is a failure when the capture side has
speech-level signal (RMS ≥ −28 dBFS) while the output is ~zero
(RMS ≤ −60 dBFS and ≥ 40 dB below the input); 3 consecutive failure
windows confirm it. Quiet input is never judged, so a silent user
cannot trigger anything, and the 4 s after a (re)start are grace while
WirePlumber re-links.

On a confirmed failure the chain is rebuilt exactly as a manual apply
does it (re-render, restart the supervised `pipewire -c` child,
re-establish the default source), then re-verified. At most 3 rebuilds
are attempted; after that the watchdog stops, the tray shows
**FAILED — output silent**, and the tray menu offers one-click
**Restore previous microphone**. The tray only ever shows measured
state — enabled-and-passing, verifying/rebuilding, or failed — never
"on ✓" on trust. Every failure, rebuild, and outcome is logged with
timestamps to `~/.local/state/vetmic/filter-chain.log`. Thresholds and
the measurements behind them are documented in `vetmic/health.py`.

## Dev mode

Run straight from the repo (plugin in `~/.ladspa/` via the script above,
PySide6 available to your Python):

```sh
python -m vetmic
python -m unittest discover -s tests   # engine tests
```

## How it works

Three separate pieces:

1. **Tray app** (Python + PySide6) — all UI and state, no audio code.
2. **Generated filter-chain config** — on every apply the app renders
   `~/.config/vetmic/deepfilter-source.conf` from DeepFilterNet's upstream
   template (`ladspa/filter-chain-configs/deepfilter-mono-source.conf` at
   v0.5.6, vendored verbatim in `vetmic/assets/`), substituting the
   attenuation value and the capture target (`target.object`) for the
   selected microphone.
3. **Supervised child process** — enabling runs a dedicated
   `pipewire -c <generated config>`; disabling stops it. The system
   PipeWire/WirePlumber are never restarted and your own PipeWire config
   files are never edited.

## Measured on the target machine (flagged in the v1 PRs)

- **Attenuation Limit range is 0–100 dB**, read from the plugin's LADSPA
  descriptor — wider than the brief's original 0–40 dB slider. The
  slider was widened to the full 0–100 dB range by decision on
  2026-12-04 (values are still clamped to the real port range).
- The upstream template is a config *fragment*: running it directly via
  `pipewire -c` fails, so the rendered file wraps the verbatim filter
  graph with the base modules from PipeWire's own `filter-chain.conf`
  in a single `context.modules`.
- **Capture targeting** via `target.object` in `capture.props` binds the
  virtual source to the selected physical mic under WirePlumber
  (verified against a non-default microphone).
- **Default source** is read/set with `pactl` by stable node name
  (`wpctl` needs volatile numeric ids); set and restore both verified.
- CPU on an i5-12450H: ~0% idle (no consumer), roughly a third of one
  core while an app is consuming the virtual mic.
