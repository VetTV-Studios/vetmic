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

# Fallback only used if the descriptor cannot be read; matches what the
# official v0.5.6 plugin reports (verified on the build machine).
FALLBACK_RANGE_DB = (0.0, 100.0)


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


def attenuation_range_db(plugin_path: Path) -> tuple[float, float]:
    """Read (min, max) for 'Attenuation Limit (dB)' from the LADSPA descriptor."""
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
                if contents.PortNames[port].decode() != ATTENUATION_PORT:
                    continue
                hint = contents.PortRangeHints[port]
                low = hint.LowerBound if hint.HintDescriptor & bounded_below else FALLBACK_RANGE_DB[0]
                high = hint.UpperBound if hint.HintDescriptor & bounded_above else FALLBACK_RANGE_DB[1]
                return (float(low), float(high))
    except (OSError, AttributeError, ValueError):
        pass
    return FALLBACK_RANGE_DB
