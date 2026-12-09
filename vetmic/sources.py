"""Enumerate capture sources and read/set the default source via pactl.

Verified on the target machine (PipeWire 1.6.12 + WirePlumber):
`pactl get-default-source` / `pactl set-default-source <name>` reliably
reads and sets the default microphone and restores it afterwards, so
pactl (libpulse) is used; wpctl set-default needs volatile numeric ids.
The default sink/output is never touched here.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    name: str
    description: str


def _run_pactl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=10)


def select_capture_sources(pactl_json: list[dict], exclude_names: set[str]) -> list[Source]:
    """Filter `pactl -f json list sources` output to real capture devices.

    Keeps physical sound sources only; drops sink monitors and virtual
    sources (they do not report device.class == "sound"), plus anything
    the caller excludes by name (our own virtual source).
    """
    sources = []
    for entry in pactl_json:
        name = entry.get("name") or ""
        props = entry.get("properties") or {}
        if name in exclude_names or name.endswith(".monitor"):
            continue
        if entry.get("monitor_of_sink") is not None or entry.get("monitor_of_sink_name"):
            continue
        if props.get("device.class") != "sound":
            continue
        sources.append(Source(name=name, description=entry.get("description") or name))
    return sources


def list_capture_sources(exclude_names: set[str] | None = None) -> list[Source]:
    result = _run_pactl("-f", "json", "list", "sources")
    if result.returncode != 0:
        return []
    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    return select_capture_sources(parsed, exclude_names or set())


def source_exists(name: str) -> bool:
    result = _run_pactl("list", "short", "sources")
    if result.returncode != 0:
        return False
    return any(line.split("\t")[1:2] == [name] for line in result.stdout.splitlines())


def get_default_source() -> str:
    result = _run_pactl("get-default-source")
    return result.stdout.strip() if result.returncode == 0 else ""


def set_default_source(name: str) -> bool:
    if not name:
        return False
    return _run_pactl("set-default-source", name).returncode == 0


# --- virtual-source volume -------------------------------------------------
# Measured 2026-12-08: WirePlumber restores a stored volume onto the
# recreated node ~1 s after every filter-chain restart
# (~/.local/state/wireplumber/stream-properties then held
# channelVolumes [0.00296] = 14% / -50.57 dB for our source). Discord
# AGC (on/off, join, and speaking runs at 1 s sampling) was tested and
# cleared; the restart-restore is the mechanism. The app therefore
# sets the node to 100% when it appears; setting it while the node
# lives also makes WirePlumber store 1.0, so later recreations restore
# 100% unassisted. pactl by stable node name, same as the default
# source handling above (wpctl would need a volatile numeric id).

_VOLUME_PERCENT_RE = re.compile(r"\d+ / +(\d+)%")
VIRTUAL_SOURCE_VOLUME_PERCENT = 100


def parse_volume_percent(pactl_output: str) -> int | None:
    """First channel's percent from `pactl get-source-volume` output."""
    match = _VOLUME_PERCENT_RE.search(pactl_output)
    return int(match.group(1)) if match else None


def get_source_volume_percent(name: str) -> int | None:
    result = _run_pactl("get-source-volume", name)
    return parse_volume_percent(result.stdout) if result.returncode == 0 else None


def set_source_volume(name: str, percent: int = VIRTUAL_SOURCE_VOLUME_PERCENT) -> bool:
    if not name:
        return False
    return _run_pactl("set-source-volume", name, f"{percent}%").returncode == 0


class PendingVolumeFix:
    """Decides when the post-restart volume fix may stop watching.

    A first read of 100% is not enough: the node is created at 100%
    and WirePlumber's restore lands about a second later. The fix is
    only done once the volume has read 100% settle_seconds after the
    node was first seen. Pure logic; `now` is monotonic seconds.
    """

    def __init__(self, settle_seconds: float = 1.5,
                 target_percent: int = VIRTUAL_SOURCE_VOLUME_PERCENT) -> None:
        self.settle_seconds = settle_seconds
        self.target_percent = target_percent
        self._first_seen: float | None = None

    def observe(self, percent: int | None, now: float) -> str:
        """Return 'set' (write 100% now), 'wait', or 'done'."""
        if percent is None:
            return "wait"
        if self._first_seen is None:
            self._first_seen = now
        if percent < self.target_percent:
            return "set"
        if now - self._first_seen >= self.settle_seconds:
            return "done"
        return "wait"
