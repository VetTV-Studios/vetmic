"""Output health monitoring: prove the virtual source passes signal.

Why this exists (2026-12-06): the filter chain was alive and processing
while the virtual source delivered pure zeros and the tray showed "on".
A process watchdog cannot see that, so health here is measured on the
audio itself: sample the capture side (physical mic) and the VetMic
source at the same time, and judge each window.

Failure = capture side has signal while the output stays ~zero:
  input RMS  >= INPUT_MIN_DBFS     (-28 dBFS: speech, not room noise)
  output RMS <= OUTPUT_ZERO_DBFS   (-60 dBFS: ~digital silence)
  input - output >= MIN_DROP_DB    (40 dB: not mere noise suppression)
for BAD_WINDOWS_TO_FAIL (3) consecutive windows. Windows are 1.0 s,
sampled every ~2.5 s by the controller, so a failure is judged over
roughly 3-8 s of sustained speech-level input. Quiet input is never
judged (a silent user cannot trigger a rebuild), and nothing is judged
during GRACE_SECONDS after a (re)start while WirePlumber re-links.

Thresholds were set from levels measured on the target machine
(2026-12-08, 48 kHz mono): loud speaking raw mic RMS -8.45 dBFS,
speaking VetMic -9.41 dBFS, room noise raw -30.0 dBFS, room noise
VetMic -38.4 dBFS — but conversational speech in 1 s windows measured
-21.6..-30.2 dBFS, so the input floor sits at -28 dBFS (2 dB above
the loudest room noise seen) and a bad streak survives interleaved
quiet windows for 30 s, because natural speech pauses; only a
judged-good window clears it. Caveat, recorded not guessed around: at very high
Attenuation Limit settings DeepFilterNet may suppress loud non-speech
noise below -60 dBFS, which is exactly the signature above; the 40 dB
drop and input floor keep that out of speech cases, but a false rebuild
there costs only a sub-second dropout and then re-verifies.

Sampling uses `pw-record --target <node.name> -a -n <samples> -` (raw
s16 on stdout, self-terminating). Measured quirk (PipeWire 1.6.11):
pw-record exits 1 even on success with nothing on stderr, so success
is judged by bytes received, never by exit code.
"""
from __future__ import annotations

import array
import logging
import math
import subprocess
import threading
from dataclasses import dataclass
from enum import Enum

from . import APP_SLUG
from .state import state_dir

SAMPLE_SECONDS = 1.0
SAMPLE_RATE = 48000
INPUT_MIN_DBFS = -28.0
OUTPUT_ZERO_DBFS = -60.0
MIN_DROP_DB = 40.0
BAD_WINDOWS_TO_FAIL = 3
BAD_STREAK_EXPIRY_SECONDS = 30.0
GRACE_SECONDS = 4.0
MAX_REBUILDS = 3
SILENCE_DBFS = -120.0


def _watchdog_logger() -> logging.Logger:
    """Timestamped watchdog events -> ~/.local/state/vetmic/filter-chain.log."""
    logger = logging.getLogger(f"{APP_SLUG}.watchdog")
    if not logger.handlers:
        directory = state_dir()
        directory.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(directory / "filter-chain.log",
                                      mode="a", encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s watchdog: %(message)s"))
        logger.handlers = [handler]
        logger.setLevel(logging.INFO)
        logger.propagate = True  # mirror into app.log via the vetmic logger
    return logger


watchdog_log = _watchdog_logger()


@dataclass(frozen=True)
class Levels:
    rms_dbfs: float
    peak_dbfs: float
    zero_fraction: float
    samples: int


def compute_levels(data: bytes) -> Levels:
    """RMS/peak/zero-fraction of little-endian s16 mono samples."""
    samples = array.array("h")
    samples.frombytes(data[: len(data) - len(data) % 2])
    if not samples:
        return Levels(SILENCE_DBFS, SILENCE_DBFS, 1.0, 0)
    squares = 0.0
    peak = 0
    zeros = 0
    for value in samples:
        squares += value * value
        magnitude = abs(value)
        peak = max(peak, magnitude)
        zeros += value == 0
    rms = math.sqrt(squares / len(samples)) / 32768.0

    def to_dbfs(v: float) -> float:
        return 20.0 * math.log10(v) if v > 0 else SILENCE_DBFS

    return Levels(to_dbfs(rms), to_dbfs(peak / 32768.0),
                  zeros / len(samples), len(samples))


SILENT = Levels(SILENCE_DBFS, SILENCE_DBFS, 1.0, 0)


def sample_source(node_name: str, seconds: float = SAMPLE_SECONDS) -> Levels | None:
    """Sample one source by node.name; None if sampling itself failed."""
    count = int(SAMPLE_RATE * seconds)
    try:
        result = subprocess.run(
            ["pw-record", "--target", node_name, "--rate", str(SAMPLE_RATE),
             "--channels", "1", "--format", "s16", "-a", "-n", str(count), "-"],
            capture_output=True, timeout=seconds + 15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if len(result.stdout) < count:  # fewer than half the expected samples
        return None
    return compute_levels(result.stdout[: count * 2])


@dataclass(frozen=True)
class PairSample:
    input: Levels
    output: Levels


def sample_pair(input_name: str, output_name: str | None,
                seconds: float = SAMPLE_SECONDS) -> PairSample | None:
    """Sample capture and output concurrently; output_name None = missing.

    A missing virtual source is reported as measured silence (that is
    the failure this watchdog exists for), while a failed *sampler*
    returns None so the caller treats the window as inconclusive.
    """
    results: dict[str, Levels | None] = {}

    def run(key: str, name: str) -> None:
        results[key] = sample_source(name, seconds)

    threads = [threading.Thread(target=run, args=("input", input_name))]
    if output_name is not None:
        threads.append(threading.Thread(target=run, args=("output", output_name)))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if results.get("input") is None:
        return None
    if output_name is None:
        return PairSample(results["input"], SILENT)
    if results.get("output") is None:
        return None
    return PairSample(results["input"], results["output"])


class HealthState(str, Enum):
    VERIFYING = "verifying"
    PASSING = "passing"
    REBUILDING = "rebuilding"
    FAILED = "failed"


class HealthAction(str, Enum):
    NONE = "none"
    PASSING = "passing"        # just became (re-)verified healthy
    REBUILD = "rebuild"        # failure confirmed, attempt a rebuild
    FAIL_FINAL = "fail_final"  # rebuild cap reached, escalate


@dataclass
class HealthTracker:
    """Pure decision logic over sampled windows (unit-tested, no I/O)."""

    input_min_dbfs: float = INPUT_MIN_DBFS
    output_zero_dbfs: float = OUTPUT_ZERO_DBFS
    min_drop_db: float = MIN_DROP_DB
    bad_windows_to_fail: int = BAD_WINDOWS_TO_FAIL
    bad_streak_expiry_seconds: float = BAD_STREAK_EXPIRY_SECONDS
    grace_seconds: float = GRACE_SECONDS
    max_rebuilds: int = MAX_REBUILDS

    def __post_init__(self) -> None:
        self.state = HealthState.VERIFYING
        self.bad_windows = 0
        self.rebuilds_done = 0
        self._grace_until = 0.0
        self._last_bad_at = float("-inf")

    def started(self, now: float) -> None:
        """Chain (re)started. A watchdog rebuild keeps its budget/state;
        any other start (enable, settings apply) resets both."""
        self._grace_until = now + self.grace_seconds
        self.bad_windows = 0
        if self.state is HealthState.REBUILDING:
            return
        self.state = HealthState.VERIFYING
        self.rebuilds_done = 0

    def _is_bad(self, pair: PairSample) -> bool:
        return (pair.input.rms_dbfs >= self.input_min_dbfs
                and pair.output.rms_dbfs <= self.output_zero_dbfs
                and pair.input.rms_dbfs - pair.output.rms_dbfs >= self.min_drop_db)

    def observe(self, pair: PairSample, now: float) -> HealthAction:
        if self.state is HealthState.FAILED or now < self._grace_until:
            return HealthAction.NONE
        if pair.input.rms_dbfs < self.input_min_dbfs:
            # Quiet input: nothing can be judged. The bad streak is
            # kept (speech pauses), subject to expiry in the bad path.
            return HealthAction.NONE
        if self._is_bad(pair):
            if now - self._last_bad_at > self.bad_streak_expiry_seconds:
                self.bad_windows = 0
            self._last_bad_at = now
            self.bad_windows += 1
            if self.bad_windows < self.bad_windows_to_fail:
                return HealthAction.NONE
            self.bad_windows = 0
            if self.rebuilds_done < self.max_rebuilds:
                self.rebuilds_done += 1
                self.state = HealthState.REBUILDING
                self._grace_until = now + self.grace_seconds
                return HealthAction.REBUILD
            self.state = HealthState.FAILED
            return HealthAction.FAIL_FINAL
        # Judged-good window: input loud, output carries signal.
        self.bad_windows = 0
        if self.state is not HealthState.PASSING:
            self.state = HealthState.PASSING
            self.rebuilds_done = 0  # verified healthy earns a fresh budget
            return HealthAction.PASSING
        return HealthAction.NONE
