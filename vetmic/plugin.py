"""Locate the DeepFilterNet LADSPA plugin and read its control-port range.

The range is read from the plugin's LADSPA descriptor on this machine
(never hardcoded from docs), so the UI can clamp the slider to reality.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

PLUGIN_FILENAME = "libdeep_filter_ladspa.so"
PLUGIN_LABEL = "deep_filter_mono"
ATTENUATION_PORT = "Attenuation Limit (dB)"
MIN_THRESH_PORT = "Min processing threshold (dB)"
MIN_BUFFER_PORT = "Min Processing Buffer (frames)"
POST_FILTER_PORT = "Post Filter Beta"

# Fallbacks only used if the descriptor cannot be read; match what the
# official v0.5.6 plugin reports (verified on the build machine).
FALLBACK_RANGE_DB = (0.0, 100.0)
FALLBACK_MIN_THRESH_DB = (-15.0, 35.0)
FALLBACK_MIN_BUFFER_FRAMES = (0.0, 10.0)
FALLBACK_POST_FILTER_BETA = (0.0, 0.05)


def find_plugin() -> Path | None:
    """Return the installed plugin path (system first, then per-user)."""
    candidates = [Path("/usr/lib/ladspa") / PLUGIN_FILENAME,
                  Path.home() / ".ladspa" / PLUGIN_FILENAME]
    for directory in os.environ.get("LADSPA_PATH", "").split(":"):
        if directory:
            candidates.append(Path(directory) / PLUGIN_FILENAME)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


class _PortRangeHint(ctypes.Structure):
    _fields_ = [("HintDescriptor", ctypes.c_int),
                ("LowerBound", ctypes.c_float),
                ("UpperBound", ctypes.c_float)]


class _Descriptor(ctypes.Structure):
    _fields_ = [("UniqueID", ctypes.c_ulong), ("Label", ctypes.c_char_p),
                ("Properties", ctypes.c_int), ("Name", ctypes.c_char_p),
                ("Maker", ctypes.c_char_p), ("Copyright", ctypes.c_char_p),
                ("PortCount", ctypes.c_ulong),
                ("PortDescriptors", ctypes.POINTER(ctypes.c_int)),
                ("PortNames", ctypes.POINTER(ctypes.c_char_p)),
                ("PortRangeHints", ctypes.POINTER(_PortRangeHint)),
                ("ImplementationData", ctypes.c_void_p)]


def control_range(plugin_path: Path, port_name: str,
                  fallback: tuple[float, float]) -> tuple[float, float]:
    """Read (min, max) for a named control port from the LADSPA descriptor."""
    bounded_below, bounded_above = 0x1, 0x2
    try:
        lib = ctypes.CDLL(str(plugin_path))
        descriptor_fn = lib.ladspa_descriptor
        descriptor_fn.restype = ctypes.POINTER(_Descriptor)
        descriptor_fn.argtypes = [ctypes.c_ulong]
        index = 0
        while True:
            descriptor = descriptor_fn(index)
            if not descriptor:
                break
            index += 1
            contents = descriptor.contents
            if contents.Label.decode() != PLUGIN_LABEL:
                continue
            for port in range(contents.PortCount):
                if contents.PortNames[port].decode() != port_name:
                    continue
                hint = contents.PortRangeHints[port]
                low = hint.LowerBound if hint.HintDescriptor & bounded_below else fallback[0]
                high = hint.UpperBound if hint.HintDescriptor & bounded_above else fallback[1]
                return (float(low), float(high))
    except (OSError, AttributeError, ValueError):
        pass
    return fallback


def attenuation_range_db(plugin_path: Path) -> tuple[float, float]:
    """Read (min, max) for 'Attenuation Limit (dB)' from the LADSPA descriptor."""
    return control_range(plugin_path, ATTENUATION_PORT, FALLBACK_RANGE_DB)


def min_threshold_range_db(plugin_path: Path) -> tuple[float, float]:
    """Read (min, max) for 'Min processing threshold (dB)'."""
    return control_range(plugin_path, MIN_THRESH_PORT, FALLBACK_MIN_THRESH_DB)


def min_buffer_range_frames(plugin_path: Path) -> tuple[float, float]:
    """Read (min, max) for 'Min Processing Buffer (frames)'."""
    return control_range(plugin_path, MIN_BUFFER_PORT, FALLBACK_MIN_BUFFER_FRAMES)


def post_filter_beta_range(plugin_path: Path) -> tuple[float, float]:
    """Read (min, max) for 'Post Filter Beta'."""
    return control_range(plugin_path, POST_FILTER_PORT, FALLBACK_POST_FILTER_BETA)
