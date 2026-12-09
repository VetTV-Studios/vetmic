"""Virtual-source volume fix: pactl parsing and settle logic.

Background (2026-12-08): WirePlumber restores a stored low volume
(channelVolumes 0.00296 = 14%) onto the recreated vetmic_source node
about a second after every filter-chain restart. The app therefore
sets 100% when the node appears and must keep watching until the
restore window has passed, not stop at its first successful set.
"""
import unittest

from vetmic.sources import PendingVolumeFix, parse_volume_percent


class ParseVolumeTests(unittest.TestCase):
    def test_mono_source(self):
        self.assertEqual(
            parse_volume_percent("Volume: front-left: 65536 / 100% / 0.00 dB\n"),
            100)

    def test_low_restored_volume(self):
        self.assertEqual(
            parse_volume_percent("Volume: front-left: 9410 /  14% / -50.57 dB\n"),
            14)

    def test_stereo_takes_first_channel(self):
        text = ("Volume: front-left: 49152 /  75% / -7.50 dB,   "
                "front-right: 49152 /  75% / -7.50 dB\n")
        self.assertEqual(parse_volume_percent(text), 75)

    def test_missing_or_garbage_returns_none(self):
        self.assertIsNone(parse_volume_percent(""))
        self.assertIsNone(parse_volume_percent("no volume here"))


class PendingVolumeFixTests(unittest.TestCase):
    def test_unknown_volume_waits(self):
        self.assertEqual(PendingVolumeFix().observe(None, now=0.0), "wait")

    def test_low_volume_is_set(self):
        fix = PendingVolumeFix()
        self.assertEqual(fix.observe(14, now=0.0), "set")

    def test_not_done_during_restore_window(self):
        fix = PendingVolumeFix(settle_seconds=2.0)
        # First read at 100% can precede WirePlumber's restore write;
        # finishing here is exactly the bug this class exists to avoid.
        self.assertEqual(fix.observe(100, now=10.0), "wait")
        self.assertEqual(fix.observe(100, now=11.9), "wait")
        self.assertEqual(fix.observe(100, now=12.0), "done")

    def test_restore_write_after_first_seen_is_corrected(self):
        fix = PendingVolumeFix(settle_seconds=2.0)
        self.assertEqual(fix.observe(100, now=0.0), "wait")   # node appears
        self.assertEqual(fix.observe(14, now=1.0), "set")     # WP restore
        self.assertEqual(fix.observe(100, now=2.0), "done")   # settled at 100


if __name__ == "__main__":
    unittest.main()
