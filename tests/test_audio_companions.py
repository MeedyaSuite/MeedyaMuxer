# Exercise automatic AAC and ALAC companion planning for realistic source groups.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for automatic audio companion source selection."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker


def audio(index, codec, channels=6, layout='5.1(side)', language='eng', title='', **flags):
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec,
            'channels': channels, 'channel_layout': layout, 'disposition': flags,
            'tags': {'language': language, 'title': title}}


# Regression coverage for source grouping and audio companion selection.
class CompanionTests(unittest.TestCase):
    def plan(self, *streams, layouts=('5.1', '7.1', 'stereo')):
        def parameters(stream, codec, supported):
            layout = stream['channel_layout']
            target = '5.1' if layout == '5.1(side)' or layout not in supported else layout
            return {'channels': min(stream['channels'], 6) if target == '5.1' else stream['channels'],
                    'layout': target, 'changes': ()}, None

        with patch.object(worker, 'companion_parameters', side_effect=parameters):
            return worker.queued_aac_companions({'streams': streams}, layouts, True, lambda _: None)

    def test_prefers_lossless_at_equal_channels_and_separates_roles(self):
        dts = dict(audio(1, 'dts'), profile='DTS-HD MA')
        self.assertEqual(set(self.plan(audio(0, 'ac3'), dts, audio(2, 'ac3', comment=1),
                                       audio(3, 'ac3', language='spa'),
                                       audio(4, 'ac3', title='Headphone mix'))), {1, 2, 3, 4})

    def test_highest_supported_channels_and_no_automatic_downmix(self):
        stereo = audio(0, 'flac', 2, 'stereo')
        surround = audio(1, 'ac3')
        wide = audio(2, 'eac3', 8, '7.1')
        self.assertEqual(set(self.plan(stereo, surround, wide)), {2})
        self.assertEqual(set(self.plan(stereo, surround, wide, layouts=('5.1', 'stereo'))), {1})
        self.assertFalse(self.plan(wide, layouts=('5.1', 'stereo')))

    def test_existing_aac_only_satisfies_same_role_and_target_layout(self):
        original = audio(0, 'flac')
        self.assertFalse(self.plan(original, audio(1, 'aac', layout='5.1')))
        self.assertEqual(set(self.plan(original, audio(1, 'aac', layout='5.1', title='Binaural'))), {0})
        self.assertEqual(set(self.plan(original, audio(1, 'aac', 2, 'stereo'))), {0})
        self.assertEqual(set(self.plan(audio(0, 'ac3', language='und'), audio(1, 'flac', language='und'))), {0, 1})

    def test_alac_prioritizes_channel_count_and_supports_override(self):
        movie = {'streams': [audio(0, 'truehd'), audio(1, 'flac', 8, '7.1'),
                             audio(2, 'flac', comment=1)]}
        self.assertEqual(worker.choose_queued_alac_sources(movie, {0, 1, 2}, {}, lambda _: None), {1, 2})
        self.assertEqual(worker.choose_queued_alac_sources(movie, {0, 1, 2}, {'0': 0}, lambda _: None), {0, 2})

    def test_cross_source_fallback_requires_same_mix_confirmation(self):
        first = dict(audio(0, 'dts'), profile='DTS-HD MA')
        second = audio(1, 'ac3')
        before = {'streams': [first, second], 'format': {'format_name': 'matroska,webm'}}
        planned = [(first, None, False), (second, None, False), (first, 'aac', False)]
        outputs = [first, second, audio(2, 'aac', layout='5.1')]
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, None)[0], {0: 2})
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, lambda *_: False)[0], {0: 2})
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, lambda *_: True)[0], {0: 2, 1: 2})
