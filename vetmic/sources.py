"""Enumerate capture sources and read/set the default source via pactl.

Verified on the target machine (PipeWire 1.6.12 + WirePlumber):
`pactl get-default-source` / `pactl set-default-source <name>` reliably
reads and sets the default microphone and restores it afterwards, so
pactl (libpulse) is used; wpctl set-default needs volatile numeric ids.
The default sink/output is never touched here.
"""
from __future__ import annotations

import json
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
