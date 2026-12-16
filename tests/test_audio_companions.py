# Exercise automatic AAC and ALAC companion planning for realistic source groups.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: pins the rules that decide which source audio tracks get an
# automatic AAC (or ALAC) companion track added when a movie is remuxed to MP4.
# It fits the project as the unit-level guard for remux_helper.py's
# queued_aac_companions, choose_queued_alac_sources and plan_mp4_fallbacks.
# Everything here is pure planning on dict-shaped ffprobe data: no media tools
# are run. The longer scenario tests are in test_audio_companions_219.py.

"""Regression tests for automatic audio companion source selection."""
# Path gives an OS-independent way to locate the repository's src folder.
from pathlib import Path
# sys.path is edited below so the worker module can be imported from src/.
import sys
# unittest is the standard-library test runner used by every test here.
import unittest
# patch.object swaps a function on a module for the length of a with-block.
from unittest.mock import patch

# Put <repo>/src first on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker under test; imported after the path edit above on purpose.
import remux_helper as worker


# Build one fake ffprobe audio stream dict. 'flags' become the disposition
# flags (for example comment=1), so tests can mark commentary tracks without
# repeating the whole dict. Returns the stream; has no side effects.
def audio(index, codec, channels=6, layout='5.1(side)', language='eng', title='', **flags):
    # Same keys ffprobe -show_streams reports, limited to what the planner reads.
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec,
            'channels': channels, 'channel_layout': layout, 'disposition': flags,
            'tags': {'language': language, 'title': title}}


# Regression coverage for source grouping and audio companion selection.
# It protects the rule that a companion is added only for the best source of
# each role/language group, never downmixed automatically, and never when an
# equivalent AAC already exists: a regression here would add duplicate tracks
# or silently drop surround audio from a user's output file.
class CompanionTests(unittest.TestCase):
    # Helper (not a test): runs queued_aac_companions on the given streams with
    # the real encoder-parameter lookup replaced by a simple fake, so the test
    # needs no ffmpeg. Returns the planner's mapping keyed by source index.
    def plan(self, *streams, layouts=('5.1', '7.1', 'stereo')):
        # Fake companion_parameters: 5.1(side) and unsupported layouts map to
        # plain 5.1 (capped at 6 channels); supported layouts are kept as they are.
        def parameters(stream, codec, supported):
            # The source layout name drives the target layout choice.
            layout = stream['channel_layout']
            # '5.1(side)' is normalised to '5.1'; a layout the encoder lacks falls back to 5.1.
            target = '5.1' if layout == '5.1(side)' or layout not in supported else layout
            # Returns (parameters, error); error None means the track can be encoded.
            return {'channels': min(stream['channels'], 6) if target == '5.1' else stream['channels'],
                    'layout': target, 'changes': ()}, None

        # Swap in the fake only while planning, then restore the real function.
        with patch.object(worker, 'companion_parameters', side_effect=parameters):
            # True = automatic mode on; the lambda is a log sink that ignores messages.
            return worker.queued_aac_companions({'streams': streams}, layouts, True, lambda _: None)

    # Scenario: five AC-3/DTS tracks across roles. Expect the lossless DTS-HD MA
    # track to beat AC-3 at equal channels, while the commentary, the Spanish
    # track and the 'Headphone mix' title each get their own companion. (Build 84 P4, D-318: that title is now
    # "headphone processed", not "binaural"; the expected set is unchanged because either label keeps it separate.)
    # A failure means roles/languages are merged (lost companions) or lossy wins over lossless.
    def test_prefers_lossless_at_equal_channels_and_separates_roles(self):
        # Same stream as audio() but with the profile ffprobe gives for DTS-HD Master Audio.
        dts = dict(audio(1, 'dts'), profile='DTS-HD MA')
        # Index 0 (plain AC-3) loses to DTS at 1; 2, 3 and 4 are separate roles/languages.
        self.assertEqual(set(self.plan(audio(0, 'ac3'), dts, audio(2, 'ac3', comment=1),
                                       audio(3, 'ac3', language='spa'),
                                       audio(4, 'ac3', title='Headphone mix'))), {1, 2, 3, 4})

    # Scenario: stereo FLAC, 5.1 AC-3 and 7.1 E-AC-3 in one group. Expect the
    # widest layout the encoder supports to win, and no automatic downmix when
    # nothing supported fits (7.1 with only 5.1/stereo allowed gives no companion).
    # A failure means audio could be silently downmixed or the wrong track chosen.
    def test_highest_supported_channels_and_no_automatic_downmix(self):
        # Stereo lossless source.
        stereo = audio(0, 'flac', 2, 'stereo')
        # Default 5.1 lossy source.
        surround = audio(1, 'ac3')
        # 8-channel 7.1 source.
        wide = audio(2, 'eac3', 8, '7.1')
        # 7.1 is allowed, so the widest track (index 2) is chosen.
        self.assertEqual(set(self.plan(stereo, surround, wide)), {2})
        # 7.1 not allowed: next best is the 5.1 track (index 1).
        self.assertEqual(set(self.plan(stereo, surround, wide, layouts=('5.1', 'stereo'))), {1})
        # Only a 7.1 source and no 7.1 target: nothing is planned (no downmix).
        self.assertFalse(self.plan(wide, layouts=('5.1', 'stereo')))

    # Scenario: a FLAC 5.1 original with an AAC already present. A plain 5.1 AAC
    # of the same role already satisfies the need; a 'Binaural' titled AAC (a
    # different role) or a stereo AAC (different layout) does not.
    # A failure means duplicate AAC tracks get added, or needed ones are skipped.
    def test_existing_aac_only_satisfies_same_role_and_target_layout(self):
        # The lossless 5.1 source that wants a companion.
        original = audio(0, 'flac')
        # Same role and layout AAC exists: nothing to add.
        self.assertFalse(self.plan(original, audio(1, 'aac', layout='5.1')))
        # The AAC is titled Binaural, a different role: companion still needed for 0.
        self.assertEqual(set(self.plan(original, audio(1, 'aac', layout='5.1', title='Binaural'))), {0})
        # The AAC is stereo, not the 5.1 target layout: companion still needed for 0.
        self.assertEqual(set(self.plan(original, audio(1, 'aac', 2, 'stereo'))), {0})
        # Two 'und' (undetermined language) lossy/lossless sources are both planned.
        self.assertEqual(set(self.plan(audio(0, 'ac3', language='und'), audio(1, 'flac', language='und'))), {0, 1})

    # Scenario: ALAC companions for TrueHD 5.1, FLAC 7.1 and a FLAC commentary.
    # Channel count outranks codec, and an override map ({'0': 0}) can force a
    # different source to be chosen for the group.
    # A failure means ALAC picks the wrong source or ignores the user override.
    def test_alac_prioritizes_channel_count_and_supports_override(self):
        # Three candidate sources: 5.1 TrueHD, 7.1 FLAC, 5.1 FLAC commentary.
        movie = {'streams': [audio(0, 'truehd'), audio(1, 'flac', 8, '7.1'),
                             audio(2, 'flac', comment=1)]}
        # Default: the 7.1 track (1) wins its group; commentary (2) is its own role.
        self.assertEqual(worker.choose_queued_alac_sources(movie, {0, 1, 2}, {}, lambda _: None), {1, 2})
        # Override for key '0' picks stream 0 instead of the widest, so the result is {0, 2}.
        self.assertEqual(worker.choose_queued_alac_sources(movie, {0, 1, 2}, {'0': 0}, lambda _: None), {0, 2})

    # Scenario: MP4 cannot hold DTS, so plan_mp4_fallbacks maps lost tracks to a
    # replacement. Track 1 (AC-3) may only fall back to another source's AAC
    # (output 2) when the user confirms it is the same mix.
    # A failure means a different mix is silently substituted, or the confirm
    # callback is ignored.
    def test_cross_source_fallback_requires_same_mix_confirmation(self):
        # DTS-HD MA first source; second source is plain AC-3.
        first = dict(audio(0, 'dts'), profile='DTS-HD MA')
        second = audio(1, 'ac3')
        # Probe result of the original file: an MKV (Matroska) container.
        before = {'streams': [first, second], 'format': {'format_name': 'matroska,webm'}}
        # Planned outputs: (stream, encode-codec, flag); the third entry is the new AAC made from 'first'.
        planned = [(first, None, False), (second, None, False), (first, 'aac', False)]
        # What the output file would contain, in output order.
        outputs = [first, second, audio(2, 'aac', layout='5.1')]
        # No confirm callback: only the same-source fallback (0 -> output 2).
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, None)[0], {0: 2})
        # Confirm callback says no: same result, 1 is not mapped.
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, lambda *_: False)[0], {0: 2})
        # Confirm says yes: 1 also falls back to output 2.
        self.assertEqual(worker.plan_mp4_fallbacks(None, before, planned, outputs, lambda *_: True)[0], {0: 2, 1: 2})
