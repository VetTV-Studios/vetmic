"""Engine tests: template integrity, rendering, clamping, source filtering."""
import hashlib
import json
import unittest
from pathlib import Path

from vetmic import VIRTUAL_SOURCE_DESCRIPTION, VIRTUAL_SOURCE_NAME
from vetmic.filterchain import TEMPLATE_PATH, render_config
from vetmic.plugin import FALLBACK_RANGE_DB, attenuation_range_db, find_plugin
from vetmic.sources import select_capture_sources

# Rikorose/DeepFilterNet v0.5.6 ladspa/filter-chain-configs/deepfilter-mono-source.conf
UPSTREAM_TEMPLATE_SHA256 = "af141e1ef5a5c5762bc440b1dcfe77039480b150a24a391a43e8c109f8167ed2"
FAKE_PLUGIN = Path("/home/test/.ladspa/libdeep_filter_ladspa.so")
MIC = "alsa_input.pci-0000_00_1f.3.HiFi__Mic1__source"


class TemplateTests(unittest.TestCase):
    def test_vendored_template_is_upstream_verbatim(self):
        digest = hashlib.sha256(TEMPLATE_PATH.read_bytes()).hexdigest()
        self.assertEqual(digest, UPSTREAM_TEMPLATE_SHA256)

    def test_render_substitutes_plugin_attenuation_target_and_name(self):
        rendered = render_config(FAKE_PLUGIN, 24, MIC)
        self.assertIn(f"plugin = {FAKE_PLUGIN}", rendered)
        self.assertIn('"Attenuation Limit (dB)" 24', rendered)
        self.assertIn(f'target.object = "{MIC}"', rendered)
        self.assertIn(f'node.name = "{VIRTUAL_SOURCE_NAME}"', rendered)
        self.assertIn(VIRTUAL_SOURCE_DESCRIPTION, rendered)
        self.assertIn("label  = deep_filter_mono", rendered)
        # single merged modules array carrying the base protocol module
        self.assertEqual(rendered.count("context.modules ="), 1)
        self.assertIn("libpipewire-module-protocol-native", rendered)

    def test_render_without_mic_omits_target(self):
        self.assertNotIn("target.object", render_config(FAKE_PLUGIN, 24, ""))

    def test_render_clamps_to_ui_range(self):
        self.assertIn('"Attenuation Limit (dB)" 100', render_config(FAKE_PLUGIN, 150, MIC))
        self.assertIn('"Attenuation Limit (dB)" 0', render_config(FAKE_PLUGIN, -5, MIC))

    def test_render_escapes_source_name(self):
        rendered = render_config(FAKE_PLUGIN, 24, 'bad"name\\x')
        self.assertIn('target.object = "bad\\"name\\\\x"', rendered)

    def test_render_fails_loudly_on_template_drift(self):
        with self.assertRaises(ValueError):
            render_config(FAKE_PLUGIN, 24, MIC, template="context.modules = []")


class PluginTests(unittest.TestCase):
    def test_descriptor_range_on_this_machine(self):
        plugin = find_plugin()
        if plugin is None:
            self.skipTest("plugin not installed (run scripts/install-plugin.sh --user)")
        # The flag-don't-guess fact: the real range is 0-100 dB.
        self.assertEqual(attenuation_range_db(plugin), (0.0, 100.0))

    def test_missing_plugin_falls_back(self):
        self.assertEqual(attenuation_range_db(Path("/nonexistent.so")), FALLBACK_RANGE_DB)


class SourceFilterTests(unittest.TestCase):
    FIXTURE = json.loads("""
    [
      {"name": "alsa_input.usb-mic", "description": "USB Mic",
       "properties": {"device.class": "sound"}},
      {"name": "alsa_output.usb-mic.analog-stereo.monitor", "description": "Monitor",
       "properties": {"device.class": "monitor"}},
      {"name": "vetmic_source", "description": "VetMic",
       "properties": {"device.class": "filter"}},
      {"name": "some_virtual", "description": "Virtual", "properties": {}},
      {"name": "alsa_input.pci-mic", "description": "PCI Mic",
       "monitor_of_sink_name": "alsa_output.x", "properties": {"device.class": "sound"}}
    ]""")

    def test_only_real_capture_sources_survive(self):
        kept = select_capture_sources(self.FIXTURE, {"vetmic_source"})
        self.assertEqual([s.name for s in kept], ["alsa_input.usb-mic"])
        self.assertEqual(kept[0].description, "USB Mic")


if __name__ == "__main__":
    unittest.main()
