"""Output-health watchdog: level math and rebuild decision logic."""
import unittest

from vetmic.health import (
    HealthAction, HealthState, HealthTracker, Levels, PairSample, compute_levels,
)


def levels(rms_dbfs, zero_fraction=0.0):
    return Levels(rms_dbfs=rms_dbfs, peak_dbfs=rms_dbfs + 10,
                  zero_fraction=zero_fraction, samples=48000)


LOUD_IN = levels(-10.0)          # speech at the physical mic
QUIET_IN = levels(-35.0)         # room noise only
PASSING_OUT = levels(-12.0)      # speech through VetMic
SILENT_OUT = levels(-120.0, zero_fraction=1.0)  # the 2026-12-06 failure


class ComputeLevelsTests(unittest.TestCase):
    def test_pure_zeros(self):
        measured = compute_levels(b"\x00\x00" * 4800)
        self.assertEqual(measured.rms_dbfs, -120.0)
        self.assertEqual(measured.zero_fraction, 1.0)
        self.assertEqual(measured.samples, 4800)

    def test_full_scale_square_wave(self):
        data = (b"\xff\x7f" + b"\x00\x80") * 2400  # +32767 / -32768
        measured = compute_levels(data)
        self.assertAlmostEqual(measured.peak_dbfs, 0.0, places=2)
        self.assertGreater(measured.rms_dbfs, -0.01)
        self.assertEqual(measured.zero_fraction, 0.0)

    def test_empty_input(self):
        self.assertEqual(compute_levels(b"").samples, 0)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tracker = HealthTracker()
        self.tracker.started(now=0.0)

    def after_grace(self, pair, at=10.0):
        return self.tracker.observe(pair, at)

    def test_grace_period_judges_nothing(self):
        action = self.tracker.observe(PairSample(LOUD_IN, SILENT_OUT), now=1.0)
        self.assertIs(action, HealthAction.NONE)
        self.assertEqual(self.tracker.bad_windows, 0)

    def test_first_good_window_verifies_passing(self):
        action = self.after_grace(PairSample(LOUD_IN, PASSING_OUT))
        self.assertIs(action, HealthAction.PASSING)
        self.assertIs(self.tracker.state, HealthState.PASSING)
        # Steady state: no repeated action.
        self.assertIs(self.after_grace(PairSample(LOUD_IN, PASSING_OUT)),
                      HealthAction.NONE)

    def test_silent_user_never_rebuilds(self):
        for _ in range(20):  # quiet input, silent output: unjudgeable
            action = self.after_grace(PairSample(QUIET_IN, SILENT_OUT))
            self.assertIs(action, HealthAction.NONE)
        self.assertIs(self.tracker.state, HealthState.VERIFYING)

    def test_quiet_window_keeps_bad_streak_but_it_expires(self):
        # Speech pauses between bad windows must not erase the streak.
        self.after_grace(PairSample(LOUD_IN, SILENT_OUT), at=10.0)
        self.after_grace(PairSample(QUIET_IN, SILENT_OUT), at=12.0)
        self.assertEqual(self.tracker.bad_windows, 1)
        # A bad window long after the streak starts a new one.
        self.after_grace(PairSample(LOUD_IN, SILENT_OUT), at=100.0)
        self.assertEqual(self.tracker.bad_windows, 1)

    def test_suppressed_noise_is_not_a_failure(self):
        # Loud noise in, well-suppressed but not ~zero out (30 dB drop).
        action = self.after_grace(PairSample(levels(-20.0), levels(-50.0)))
        self.assertIs(action, HealthAction.PASSING)

    def test_sustained_silence_triggers_rebuild_then_recovers(self):
        self.after_grace(PairSample(LOUD_IN, PASSING_OUT))  # passing first
        actions = [self.after_grace(PairSample(LOUD_IN, SILENT_OUT), at=20 + i)
                   for i in range(3)]
        self.assertEqual(actions[:2], [HealthAction.NONE] * 2)
        self.assertIs(actions[2], HealthAction.REBUILD)
        self.assertIs(self.tracker.state, HealthState.REBUILDING)
        self.tracker.started(now=30.0)  # controller restarts the chain
        self.assertEqual(self.tracker.rebuilds_done, 1)  # budget kept
        action = self.tracker.observe(PairSample(LOUD_IN, PASSING_OUT), now=40.0)
        self.assertIs(action, HealthAction.PASSING)
        self.assertEqual(self.tracker.rebuilds_done, 0)  # fresh budget

    def test_persistent_failure_caps_at_three_rebuilds(self):
        now = 100.0
        actions = []
        for _ in range(4):  # 3 rebuilds, then the cap
            for _ in range(3):
                actions.append(self.tracker.observe(
                    PairSample(LOUD_IN, SILENT_OUT), now))
                now += 3.0
            if actions[-1] is HealthAction.REBUILD:
                self.tracker.started(now)  # controller restarts the chain
            now += 10.0  # past grace
        self.assertEqual(actions.count(HealthAction.REBUILD), 3)
        self.assertIs(actions[-1], HealthAction.FAIL_FINAL)
        self.assertIs(self.tracker.state, HealthState.FAILED)
        # Terminal: no further actions, ever.
        self.assertIs(self.tracker.observe(
            PairSample(LOUD_IN, SILENT_OUT), now + 100), HealthAction.NONE)


if __name__ == "__main__":
    unittest.main()
