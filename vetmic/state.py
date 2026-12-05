"""Persistent app state in ~/.config/<slug>/config.json and log paths."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from . import APP_SLUG

# Slider range/default. The plugin's real port range is 0-100 dB (read
# from its LADSPA descriptor); v1 shipped capped at the brief's 0-40 dB
# and was widened to the full range by Aaron's decision (2026-12-04).
# Values are clamped to the intersection of this UI range and the
# plugin range before rendering.
SLIDER_MIN_DB = 0
SLIDER_MAX_DB = 100
SLIDER_DEFAULT_DB = 24


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_SLUG


def state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / APP_SLUG


def autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / f"{APP_SLUG}.desktop"


@dataclass
class State:
    enabled: bool = False
    attenuation_db: int = SLIDER_DEFAULT_DB
    source_name: str = ""
    set_default: bool = True
    autostart: bool = False
    previous_default_source: str = ""

    @property
    def path(self) -> Path:
        return config_dir() / "config.json"

    @classmethod
    def load(cls) -> "State":
        path = config_dir() / "config.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        state = cls(**{k: v for k, v in data.items() if k in known})
        state.attenuation_db = max(SLIDER_MIN_DB, min(SLIDER_MAX_DB, int(state.attenuation_db)))
        return state

    def save(self) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)


def setup_logging() -> logging.Logger:
    """Log to ~/.local/state/<slug>/app.log, truncated on launch."""
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    log_path = directory / "app.log"
    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger(APP_SLUG)
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger
