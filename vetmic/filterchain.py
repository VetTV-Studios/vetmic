"""Render the DeepFilterNet filter-chain config and supervise `pipewire -c`.

The filter graph is upstream's, verbatim: Rikorose/DeepFilterNet v0.5.6
`ladspa/filter-chain-configs/deepfilter-mono-source.conf`, vendored at
`vetmic/assets/deepfilter-mono-source.conf` (SHA-256 checked in tests).

Two things the brief could not know, verified on the target machine:
1. The upstream file is a *fragment* (one context.modules entry). Run via
   `pipewire -c` alone it fails ("can't find protocol Native"), and a
   second `context.modules =` overrides the first. So the rendered file
   wraps the upstream entry in a single context.modules together with
   the base modules from PipeWire's own filter-chain.conf (rt,
   protocol-native, client-node, adapter). The filter graph itself is
   not re-authored, only substituted as the brief specifies.
2. Capture targeting: the template's capture side follows the default
   source. Adding `target.object = "<node.name>"` to capture.props
   binds it to a specific physical mic under WirePlumber (verified: it
   linked to the selected non-default microphone).

Applied substitutions on the extracted upstream entry:
- plugin path -> the installed plugin found on this machine
- "Attenuation Limit (dB)" 100 -> the slider value (clamped to the
  plugin's real 0-100 dB port range and the UI range in state.py)
- descriptions -> "<AppName> — Noise-Canceling Microphone"
- capture.props += target.object (selected mic, omitted if none chosen)
- playback.props += a stable node.name/description so the default
  source can be set/restored by name via pactl
"""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
from datetime import datetime
from pathlib import Path

from . import APP_NAME, VIRTUAL_SOURCE_DESCRIPTION, VIRTUAL_SOURCE_NAME
from .plugin import (
    attenuation_range_db, min_buffer_range_frames, min_threshold_range_db,
    post_filter_beta_range,
)
from .state import (
    MIN_BUFFER_DEFAULT_FRAMES, MIN_BUFFER_MAX_FRAMES, MIN_BUFFER_MIN_FRAMES,
    MIN_THRESH_DEFAULT_DB, MIN_THRESH_MAX_DB, MIN_THRESH_MIN_DB,
    POST_FILTER_DEFAULT_BETA, POST_FILTER_MAX_BETA, POST_FILTER_MIN_BETA,
    SLIDER_MAX_DB, SLIDER_MIN_DB, config_dir, state_dir,
)

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
TEMPLATE_PATH = ASSETS_DIR / "deepfilter-mono-source.conf"
GENERATED_CONFIG_NAME = "deepfilter-source.conf"

_BASE_MODULES = """    { name = libpipewire-module-rt
        args = {
        }
        flags = [ ifexists nofail ]
    }

    { name = libpipewire-module-protocol-native }
    { name = libpipewire-module-client-node }
    { name = libpipewire-module-adapter }
"""

_UPSTREAM_PLUGIN_PATH = "/usr/lib/ladspa/libdeep_filter_ladspa.so"
_UPSTREAM_DESCRIPTION = "DeepFilter Noise Canceling Source"


def _extract_filter_chain_entry(template: str) -> str:
    start = template.find("{ name = libpipewire-module-filter-chain")
    if start < 0:
        raise ValueError("upstream template: filter-chain module entry not found")
    depth = 0
    for index in range(start, len(template)):
        if template[index] == "{":
            depth += 1
        elif template[index] == "}":
            depth -= 1
            if depth == 0:
                return template[start:index + 1]
    raise ValueError("upstream template: unbalanced braces")


def _replace_once(text: str, old: str, new: str, what: str) -> str:
    if old not in text:
        raise ValueError(f"upstream template: expected {what} not found")
    return text.replace(old, new, 1)


def _quote(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def clamp_attenuation_db(value: float, plugin_path: Path) -> int:
    low, high = attenuation_range_db(plugin_path)
    low = max(low, float(SLIDER_MIN_DB))
    high = min(high, float(SLIDER_MAX_DB))
    return int(round(max(low, min(high, float(value)))))


def clamp_min_threshold_db(value: float, plugin_path: Path) -> int:
    low, high = min_threshold_range_db(plugin_path)
    low = max(low, float(MIN_THRESH_MIN_DB))
    high = min(high, float(MIN_THRESH_MAX_DB))
    return int(round(max(low, min(high, float(value)))))


def clamp_min_processing_buffer(value: float, plugin_path: Path) -> int:
    low, high = min_buffer_range_frames(plugin_path)
    low = max(low, float(MIN_BUFFER_MIN_FRAMES))
    high = min(high, float(MIN_BUFFER_MAX_FRAMES))
    return int(round(max(low, min(high, float(value)))))


def clamp_post_filter_beta(value: float, plugin_path: Path) -> float:
    low, high = post_filter_beta_range(plugin_path)
    low = max(low, float(POST_FILTER_MIN_BETA))
    high = min(high, float(POST_FILTER_MAX_BETA))
    return round(max(low, min(high, float(value))), 3)


def render_config(plugin_path: Path, attenuation_db: float, source_name: str,
                  template: str | None = None,
                  min_threshold_db: float = MIN_THRESH_DEFAULT_DB,
                  min_processing_buffer: int = MIN_BUFFER_DEFAULT_FRAMES,
                  post_filter_beta: float = POST_FILTER_DEFAULT_BETA) -> str:
    if template is None:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
    entry = _extract_filter_chain_entry(template)
    atten = clamp_attenuation_db(attenuation_db, plugin_path)
    min_thresh = clamp_min_threshold_db(min_threshold_db, plugin_path)
    min_buf = clamp_min_processing_buffer(min_processing_buffer, plugin_path)
    post_beta = clamp_post_filter_beta(post_filter_beta, plugin_path)
    entry = _replace_once(entry, _UPSTREAM_PLUGIN_PATH, str(plugin_path), "plugin path")
    controls = (
        f'"Attenuation Limit (dB)" {atten}\n'
        f'                            "Min processing threshold (dB)" {min_thresh}\n'
        f'                            "Min Processing Buffer (frames)" {min_buf}\n'
        f'                            "Post Filter Beta" {post_beta:.3f}'
    )
    entry = _replace_once(entry, '"Attenuation Limit (dB)" 100',
                          controls, "attenuation control")
    if _UPSTREAM_DESCRIPTION not in entry:
        raise ValueError("upstream template: expected description not found")
    entry = entry.replace(_UPSTREAM_DESCRIPTION, VIRTUAL_SOURCE_DESCRIPTION)
    if source_name:
        entry = _replace_once(
            entry, "node.passive = true",
            f'node.passive = true\n                target.object = "{_quote(source_name)}"',
            "capture.props")
    entry = _replace_once(
        entry, "media.class = Audio/Source",
        f'node.name = "{VIRTUAL_SOURCE_NAME}"\n'
        f'                node.description = "{VIRTUAL_SOURCE_DESCRIPTION}"\n'
        f"                media.class = Audio/Source",
        "playback.props")
    return (
        f"# Generated by {APP_NAME} from Rikorose/DeepFilterNet v0.5.6\n"
        "# ladspa/filter-chain-configs/deepfilter-mono-source.conf\n"
        "# (base modules mirror PipeWire's own filter-chain.conf).\n"
        "# Do not edit; regenerated on every apply.\n\n"
        "context.properties = {\n    log.level        = 0\n}\n\n"
        "context.spa-libs = {\n"
        "    audio.convert.* = audioconvert/libspa-audioconvert\n"
        "    support.*       = support/libspa-support\n}\n\n"
        f"context.modules = [\n{_BASE_MODULES}\n    {entry}\n]\n"
    )


def generated_config_path() -> Path:
    return config_dir() / GENERATED_CONFIG_NAME


def _set_parent_death_signal() -> None:
    """Child dies with the tray even on SIGKILL/crash (no orphans).

    Observed 2026-12-08: killing the tray left the supervised pipewire
    running, and the next launch spawned a second chain, giving two
    nodes named vetmic_source. PR_SET_PDEATHSIG prevents that class.
    """
    pr_set_pdeathsig = 1
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(
        pr_set_pdeathsig, int(signal.SIGTERM), 0, 0, 0)


class FilterChainProcess:
    """Supervises one dedicated `pipewire -c <generated config>` child."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._log_file = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self.running else None

    def start(self, config_path: Path) -> None:
        self.stop()
        log_path = state_dir() / "filter-chain.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # Append, never truncate: the output-health watchdog logs its
        # failures/rebuilds to this same file, and rebuild history must
        # survive the restarts it describes. Launches are separated by
        # a marker line instead.
        self._log_file = open(log_path, "ab")
        self._proc = subprocess.Popen(
            ["pipewire", "-c", str(config_path)],
            stdout=self._log_file, stderr=subprocess.STDOUT,
            preexec_fn=_set_parent_death_signal)
        self._log_file.write(
            f"--- {datetime.now().isoformat(timespec='seconds')} "
            f"filter chain started pid={self._proc.pid} ---\n".encode())
        self._log_file.flush()

    def stop(self, timeout: float = 3.0) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=timeout)
            self._proc = None
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None

    def cpu_seconds(self) -> float | None:
        """Total user+system CPU seconds of the child (for reporting)."""
        if not self.running:
            return None
        try:
            stat = Path(f"/proc/{self._proc.pid}/stat").read_text(encoding="utf-8")
            fields = stat.rsplit(")", 1)[1].split()
            ticks = int(fields[11]) + int(fields[12])  # utime + stime
            return ticks / os.sysconf("SC_CLK_TCK")
        except (OSError, IndexError, ValueError):
            return None
