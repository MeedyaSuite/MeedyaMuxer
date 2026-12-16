# The DTS kind table, the DTS-UHD refusal, the udts after-check and the Properties rows (D-310, issue #337).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for src/engine/dts_variant.py and the places that use it.

HONEST LIMITS: no real DTS-UHD or IMAX Enhanced file exists on this machine (issue #342). The files here are SYNTHETIC: an AAC clip
whose sound entry is rewritten to dtsx or dtsy with a hand-built udts box (tests/media_fixtures.dts_uhd_mp4). They prove that the
container-level reading and the refusals work. The MediaInfo IMAX rule (commercial name or T1-CC) is taken from MediaInfo's source
text, so the tests that use it are marked SYNTHETIC and prove only that this app follows that rule, not that the rule is right."""
# json is used to check a model can be written out.
import json
# Path builds paths; sys.path is extended so src/ and tests/ can be imported.
from pathlib import Path
import sys
# tempfile gives each test its own scratch folder.
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import audio_flags
import dts_variant
import library_metadata
import media_fixtures
import mp4_audio_boxes
import properties_model
import properties_ours
import remux_trim


# A DTS stream as FFprobe 9.1 shows a DTS-UHD track: no codec_name, only the tag.
def uhd_stream(tag='dtsx', index=1):
    return {'index': index, 'codec_type': 'audio', 'codec_tag_string': tag, 'channels': 1, 'sample_rate': '48000'}


# A classic DTS stream the way FFprobe shows it (profile strings copied from libavcodec/profiles.c).
def classic_stream(profile, index=1):
    return {'index': index, 'codec_type': 'audio', 'codec_name': 'dts', 'codec_tag_string': '[0][0][0][0]', 'profile': profile}


# MediaInfo track measured on the synthetic dtsx file (see the module comment).
MI_P2 = {'@type': 'Audio', 'Format': 'DTS-UHD', 'Format_Commercial_IfAny': 'DTS:X P2', 'Format_Profile': '2', 'CodecID': 'dtsx'}


class ClassifyTests(unittest.TestCase):
    # Each FFprobe profile string maps to its own key. A failure means a classic DTS kind is named wrongly.
    def test_ffprobe_profile_strings(self):
        for profile, key in (('DTS', 'dts_core'), ('DTS-ES', 'dts_es'), ('DTS 96/24', 'dts_96_24'), ('DTS Express', 'dts_express'),
                             ('DTS-HD HRA', 'dts_hd_hra'), ('DTS-HD MA', 'dts_hd_ma'), ('DTS-HD MA + DTS:X', 'dts_hd_ma_x'),
                             ('DTS-HD MA + DTS:X IMAX', 'dts_hd_ma_x_imax')):
            with self.subTest(profile=profile):
                self.assertEqual(dts_variant.classify(classic_stream(profile))['key'], key)

    # A DTS stream with no profile is the safe default, not lossy core DTS. A failure means unknown DTS is guessed.
    def test_unknown_is_the_safe_default(self):
        result = dts_variant.classify({'codec_name': 'dts'})
        self.assertEqual(result['key'], 'dts_unknown')
        self.assertIsNone(result['lossless'])

    # Not DTS at all gives None.
    def test_other_codec_is_none(self):
        self.assertIsNone(dts_variant.classify({'codec_name': 'aac', 'profile': 'LC'}))

    # MediaInfo-only shapes for classic DTS (tokens split on ' / '). SYNTHETIC: built from MediaInfo's documented wording.
    def test_mediainfo_tokens(self):
        for track, key in (({'Format': 'DTS', 'Format_Profile': 'MA / Core'}, 'dts_hd_ma'),
                           ({'Format': 'DTS', 'Format_Profile': 'X / MA / Core'}, 'dts_hd_ma_x'),
                           ({'Format': 'DTS', 'Format_Profile': 'IMAX / MA / Core'}, 'dts_hd_ma_x_imax'),
                           ({'Format': 'DTS', 'Format_Profile': 'HRA / Core'}, 'dts_hd_hra'),
                           ({'Format': 'DTS', 'Format_Profile': 'Express'}, 'dts_express'),
                           ({'Format': 'DTS', 'Format_Profile': 'Core'}, 'dts_core'),
                           ({'Format': 'DTS', 'Format_Commercial_IfAny': 'DTS-HD MA + IMAX Enhanced'}, 'dts_hd_ma_x_imax')):
            with self.subTest(track=track):
                self.assertEqual(dts_variant.classify(None, track)['key'], key)

    # When the two tools see different parts, their features are combined.
    def test_tools_are_combined(self):
        result = dts_variant.classify(classic_stream('DTS-HD MA'), {'Format': 'DTS', 'Format_Profile': 'X / MA / Core'})
        self.assertEqual(result['key'], 'dts_hd_ma_x')

    # DTS:X Profile 2 from the tag alone: inferred, copy-only, never object audio. A failure means the key safety rule is lost.
    def test_uhd_p2_from_tag(self):
        result = dts_variant.classify(uhd_stream('dtsx'))
        self.assertEqual((result['key'], result['profile'], result['copy_only'], result['objects'], result['family']),
                         ('dts_uhd_p2', 2, True, False, 'uhd'))
        self.assertIsNone(result['imax'])
        self.assertEqual(result['confidence'], 'inferred')
        self.assertNotIn('object audio', result['name'].lower())

    # dtsy is Profile 3 or higher.
    def test_uhd_p3_from_tag(self):
        self.assertEqual(dts_variant.classify(uhd_stream('dtsy'))['key'], 'dts_uhd_p3')

    # The udts box decides the profile before MediaInfo and the tag. Profile code 1 means Profile 3.
    def test_box_wins(self):
        udts = dts_variant.parse_udts(media_fixtures.udts_box(profile_code=1, mask=0x3F, representation=6)[8:])
        result = dts_variant.classify(uhd_stream('dtsx'), MI_P2, udts)
        self.assertEqual((result['key'], result['profile']), ('dts_uhd_p3', 3))
        # Representation 6 is three-dimensional objects, so Profile 3 may say objects and immersive.
        self.assertTrue(result['objects'])
        self.assertTrue(result['immersive'])
        self.assertEqual(result['confidence'], 'reported')

    # MediaInfo alone (no FFprobe stream) still gives Profile 2.
    def test_uhd_from_mediainfo(self):
        self.assertEqual(dts_variant.classify(None, MI_P2)['key'], 'dts_uhd_p2')

    # Any DTS-UHD sign wins over the classic family, even when FFprobe also says dts.
    def test_uhd_beats_classic(self):
        result = dts_variant.classify({'codec_name': 'dts', 'profile': 'DTS-HD MA', 'codec_tag_string': 'dtsx'})
        self.assertEqual(result['family'], 'uhd')

    # SYNTHETIC: IMAX only when MediaInfo's commercial name or T1-CC setting says so. A failure means IMAX is assumed.
    def test_imax_only_when_reported(self):
        self.assertIsNone(dts_variant.classify(None, MI_P2)['imax'])
        named = dict(MI_P2, Format_Commercial_IfAny='DTS:X P2 with IMAX Enhanced')
        self.assertEqual(dts_variant.classify(None, named)['key'], 'dts_uhd_p2_imax')
        self.assertTrue(dts_variant.classify(None, named)['imax'])
        settings = dict(MI_P2, Format_Settings='Channel Mask Based Representation / T1-CC')
        self.assertEqual(dts_variant.classify(None, settings)['key'], 'dts_uhd_p2_imax')

    # A raw blob is not classified by sniffing here (no sync-word reading yet): is_dts_uhd looks at tags only.
    def test_is_dts_uhd(self):
        self.assertTrue(dts_variant.is_dts_uhd({'codec_tag_string': 'dtsy'}))
        self.assertTrue(dts_variant.is_dts_uhd({'codec_name': 'dts-uhd'}))
        self.assertFalse(dts_variant.is_dts_uhd({'codec_name': 'dts', 'codec_tag_string': 'dtsc'}))
        self.assertFalse(dts_variant.is_dts_uhd(None))

    # parse_udts reads the fields the hand-built box holds, and refuses short data.
    def test_parse_udts(self):
        parsed = dts_variant.parse_udts(media_fixtures.udts_box(profile_code=0, mask=0xDEADBEEF, representation=5)[8:])
        self.assertEqual((parsed['decoder_profile'], parsed['channel_mask'], parsed['representation'], parsed['presentations']),
                         (2, 0xDEADBEEF, 5, 1))
        self.assertIsNone(dts_variant.parse_udts(b'\x00\x01'))
        self.assertIsNone(dts_variant.parse_udts(None))

    # Every variant has the same fields, so a row added later (such as DTS Headphone:X) cannot break a reader.
    def test_table_shape(self):
        fields = {'name', 'badge', 'family', 'lossless', 'objects', 'immersive', 'copy_only'}
        for key, entry in dts_variant.VARIANTS.items():
            with self.subTest(key=key):
                self.assertEqual(set(entry), fields)
        # Every DTS-UHD kind is copy-only.
        self.assertTrue(all(e['copy_only'] for e in dts_variant.VARIANTS.values() if e['family'] == 'uhd'))


class ProtectionTests(unittest.TestCase):
    # refuse_dts_uhd names the track and says nothing was changed; classic DTS passes.
    def test_refusal_message(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}, uhd_stream('dtsx', 1)]}
        with self.assertRaises(RuntimeError) as caught:
            library_metadata.refuse_dts_uhd(movie)
        self.assertIn('Track 2', str(caught.exception))
        self.assertIn('DTS:X Profile 2 (DTS-UHD)', str(caught.exception))
        self.assertIn('nothing was changed', str(caught.exception))
        # Classic DTS is not refused.
        self.assertIsNone(library_metadata.refuse_dts_uhd({'streams': [classic_stream('DTS-HD MA')]}))

    # Every place that calls refuse_apac also calls refuse_dts_uhd. A failure means a rewrite path was left open.
    def test_every_apac_call_site_has_the_dts_uhd_call(self):
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text()
        lines = source.splitlines()
        for number, line in enumerate(lines):
            if line.strip().startswith('library.refuse_apac('):
                nearby = '\n'.join(lines[number + 1:number + 4])
                self.assertIn('library.refuse_dts_uhd(', nearby, f'remux_helper.py line {number + 1}')

    # A trim names the track by its kind, not "unknown".
    def test_trim_reason(self):
        lines = remux_trim.audio_refusals({'streams': [uhd_stream('dtsx', 1)]})
        self.assertEqual(len(lines), 1)
        self.assertIn('DTS:X Profile 2 (DTS-UHD)', lines[0])
        self.assertNotIn('unknown', lines[0])


@unittest.skipUnless(media_fixtures.FFMPEG, 'ffmpeg and ffprobe are needed')
class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'uhd.mp4'
        media_fixtures.dts_uhd_mp4(self.path, 'dtsx', 0, 0x3F, 0)

    # The synthetic file carries the box and the box reader finds it.
    def test_box_is_read(self):
        entries = mp4_audio_boxes.audio_entries(self.path)
        self.assertEqual(entries[0]['codec'], 'dtsx')
        self.assertEqual(dts_variant.parse_udts(entries[0]['udts'])['channel_mask'], 0x3F)

    # FFprobe really shows no codec name and the tag dtsx for it, and the classifier says Profile 2.
    def test_ffprobe_shape_and_classification(self):
        import subprocess
        out = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(self.path)],
                             capture_output=True, text=True).stdout
        movie = json.loads(out)
        audio = [s for s in movie['streams'] if s['codec_type'] == 'audio'][0]
        self.assertEqual(audio['codec_tag_string'], 'dtsx')
        self.assertEqual(dts_variant.classify(audio)['key'], 'dts_uhd_p2')
        with self.assertRaises(RuntimeError):
            library_metadata.refuse_dts_uhd(movie)

    # The after-check: a copy that lost the box is reported (the FFmpeg MOV copy case, simulated by an entry without udts).
    def test_after_check_flags_a_lost_box(self):
        before = mp4_audio_boxes.audio_entries(self.path)
        after = [dict(before[0], udts=None)]
        sentences = mp4_audio_boxes.problems(before, after)
        self.assertEqual(len(sentences), 1)
        self.assertIn('DTS:X Profile 2 (DTS-UHD)', sentences[0])
        # An identical copy is fine.
        self.assertEqual(mp4_audio_boxes.problems(before, before), [])
        # A source without the box asks nothing of the copy.
        self.assertEqual(mp4_audio_boxes.problems([{'sa3d': None, 'dec3': None}], [{'sa3d': None, 'dec3': None}]), [])

    # Our own Properties reader finds the box and labels the track Profile 2 (never object audio).
    def test_ours_reads_the_box(self):
        movie = {'format': {'filename': str(self.path)}, 'streams': [uhd_stream('dtsx', 1)]}
        found = properties_ours.audio_facts(mock.Mock(iamf_track_indices=lambda m: [], is_lossless_source=lambda s: False), movie)
        facts = found['streams']['1']
        self.assertEqual(facts['audio.spatial'], ['DTS:X Profile 2'])
        self.assertEqual(facts['_dts_udts']['channel_mask'], 0x3F)


class PropertiesTests(unittest.TestCase):
    # Builds a model for one audio stream and returns {fact id: fact} and the badge texts.
    def build(self, ffstream, mi_track, ours=None):
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'width': 320, 'height': 180}, ffstream],
                 'format': {'filename': 'x.mp4', 'format_name': 'mov,mp4'}}
        mediainfo = {'media': {'track': [{'@type': 'General'}, dict(mi_track, StreamOrder='1')] if mi_track else [{'@type': 'General'}]}}
        built = properties_model.build_model(ffprobe=movie, mediainfo=mediainfo, ours={'streams': {'1': ours}} if ours else None)
        json.dumps(built)
        section = [s for s in built['sections'] if s['kind'] == 'audio'][0]
        facts = {f['id']: f for g in section['groups'] for f in g['facts']}
        return facts, [b['text'] for b in section['badges']]

    # DTS:X Profile 2 shows its own name and badge, "Profile 2", and no DTS:X object-audio badge.
    def test_profile_2_rows_and_badges(self):
        udts = dts_variant.parse_udts(media_fixtures.udts_box(0, 0x3F, 0)[8:])
        facts, badges = self.build(uhd_stream('dtsx'), dict(MI_P2, Channels='1'), {'audio.spatial': ['DTS:X Profile 2'], '_dts_udts': udts})
        self.assertEqual(facts['audio.dts_kind']['value'], 'DTS:X Profile 2 (DTS-UHD)')
        self.assertEqual(facts['audio.profile']['value'], 'Profile 2')
        self.assertEqual(facts['audio.dts_decoder_profile']['value'], 'Profile 2')
        self.assertEqual(facts['audio.dts_channel_mask']['value'], '0x0000003F')
        self.assertIn('DTS:X P2', badges)
        self.assertNotIn('DTS:X', badges)
        self.assertNotIn('IMAX Enhanced', badges)
        # The wording never says object audio for Profile 2.
        self.assertNotIn('object audio', json.dumps(facts).lower())
        # No IMAX row at all when no tool reported it.
        self.assertNotIn('audio.dts_imax', facts)

    # SYNTHETIC: IMAX Enhanced shows only when MediaInfo's commercial name says so.
    def test_imax_badge_only_when_reported(self):
        named = dict(MI_P2, Format_Commercial_IfAny='DTS:X P2 with IMAX Enhanced')
        facts, badges = self.build(uhd_stream('dtsx'), named)
        self.assertIn('IMAX Enhanced', badges)
        self.assertEqual(facts['audio.dts_kind']['value'], 'DTS:X Profile 2 with IMAX Enhanced (DTS-UHD)')

    # Classic DTS:X keeps its own DTS:X badge and the DTS kind row.
    def test_classic_dts_x(self):
        facts, badges = self.build(classic_stream('DTS-HD MA + DTS:X'), {'Format': 'DTS', 'Format_Profile': 'X / MA / Core'},
                                   {'audio.spatial': ['DTS:X']})
        self.assertEqual(facts['audio.dts_kind']['value'], 'DTS:X (in DTS-HD Master Audio)')
        self.assertIn('DTS:X', badges)
        self.assertNotIn('DTS:X P2', badges)

    # Classic IMAX from FFprobe's profile gives the IMAX badge too (reported by the tools).
    def test_classic_imax(self):
        facts, badges = self.build(classic_stream('DTS-HD MA + DTS:X IMAX'), None, {'audio.spatial': ['DTS:X']})
        self.assertIn('IMAX Enhanced', badges)

    # A non-DTS track gets no DTS rows.
    def test_no_dts_rows_for_aac(self):
        facts, badges = self.build({'index': 1, 'codec_type': 'audio', 'codec_name': 'aac', 'profile': 'LC', 'channels': 2}, None)
        self.assertFalse([k for k in facts if k.startswith('audio.dts_')])

    # The codec comparison keeps dts and dts-uhd apart.
    def test_codec_comparison(self):
        close = properties_model.KINDS['codec'].close
        self.assertFalse(close('dts', 'dtsuhd'))
        self.assertTrue(close('dts', 'dtshd'))


# Builds the start of a DTS-HD extension substream from numbers, following the bit path audio_flags.exss_representation reads. SYNTHETIC: made
# from the ETSI TS 102 114 tables as described in the research, so it proves the reader follows that path, not that real files do (issue #342).
def exss_bytes(representation=3, one_to_one=False, static=True, mix=False, timestamp=False, info_text=False, index=0):
    bits = ''

    def put(value, width):
        nonlocal bits
        bits += format(value, f'0{width}b')
    put(0x64582025, 32)
    put(0, 8)
    put(index, 2)
    put(0, 1)
    put(0, 8)
    put(0, 16)
    put(1 if static else 0, 1)
    if static:
        put(0, 2)
        put(0, 3)
        put(1 if timestamp else 0, 1)
        if timestamp:
            put(0, 36)
        # One presentation and one asset; the presentation uses substream 0 and its active asset mask is 8 bits.
        put(0, 3)
        put(0, 3)
        put(1, index + 1)
        put(0, 8)
        put(1 if mix else 0, 1)
        if mix:
            # Adjustment level, 8-bit masks, one configuration, its mask.
            put(0, 2)
            put(1, 2)
            put(0, 2)
            put(0xAB, 8)
        # Asset size, then the asset descriptor: size, index, no type, no language, optional info text.
        put(0, 16)
        put(0, 9)
        put(0, 3)
        put(0, 1)
        put(0, 1)
        put(1 if info_text else 0, 1)
        if info_text:
            put(1, 10)
            put(0, 16)
        put(0, 5)
        put(0, 4)
        put(2, 8)
        put(1 if one_to_one else 0, 1)
        if not one_to_one:
            put(representation, 3)
    bits += '0' * (-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits) // 8, 'big') + b'\x00' * 8


class HeadphoneTests(unittest.TestCase):
    # SYNTHETIC: the reader gives the stated value, whatever optional parts the header holds.
    def test_representation_read(self):
        for kwargs, expected in (({'representation': 3}, 3), ({'representation': 2}, 2), ({'representation': 0}, 0),
                                 ({'representation': 3, 'mix': True}, 3), ({'representation': 3, 'timestamp': True}, 3),
                                 ({'representation': 3, 'info_text': True}, 3), ({'representation': 3, 'index': 1}, 3),
                                 ({'one_to_one': True}, 'speakers'), ({'static': False}, None), ({'representation': 1}, None)):
            with self.subTest(kwargs=kwargs):
                self.assertEqual(audio_flags.exss_representation(exss_bytes(**kwargs)), expected)
        # A cut-off header is "not stated", never "no".
        self.assertIsNone(audio_flags.exss_representation(exss_bytes()[:12]))

    # SYNTHETIC: a lossless-only frame and a core frame followed by a substream both give the flag, and a plain frame adds no key.
    def test_dts_flags_frames(self):
        self.assertEqual(audio_flags.dts_flags(exss_bytes(3))['representation'], 3)
        core = audio_flags.DTS_CORE_SYNC + b'\x00' * 20 + exss_bytes(3)
        self.assertEqual(audio_flags.dts_flags(core)['representation'], 3)
        plain = audio_flags.dts_flags(audio_flags.DTS_CORE_SYNC + b'\x00' * 40)
        self.assertNotIn('representation', plain)
        # The words in the Run Log, and the comparison stops a copy that lost the flag.
        key = tuple(sorted(audio_flags.dts_flags(core).items()))
        self.assertIn('DTS headphone mix', audio_flags.describe(key))
        lost = tuple(sorted(dict(audio_flags.dts_flags(core), representation=None).items()))
        self.assertTrue(audio_flags.compare({key: 5}, {lost: 5}))
        self.assertEqual(audio_flags.compare({key: 5}, {key: 5}), [])

    # The stream flag gives "mixed for headphones", the box is used only when the packets state nothing, and the packets win when they disagree.
    def test_classify_headphone_ways(self):
        ma = classic_stream('DTS-HD MA')
        self.assertEqual(dts_variant.classify(ma, None, None, 3)['name'], 'DTS-HD Master Audio, mixed for headphones')
        self.assertEqual(dts_variant.classify(ma, None, None, 3)['headphone'], 'stream')
        self.assertEqual(dts_variant.classify(ma, None, None, None, 3)['headphone'], 'container')
        self.assertIsNone(dts_variant.classify(ma, None, None, 0, 3)['headphone'])
        self.assertEqual(dts_variant.classify(ma, None, None, 3, 0)['headphone'], 'stream')
        self.assertIsNone(dts_variant.classify(ma)['headphone'])
        self.assertTrue(dts_variant.classify(ma, None, None, 2)['lt_rt'])

    # The title can name Headphone:X, which is a name only; "Lh Rh" and "2.0" never count.
    def test_title_rules(self):
        def with_title(text):
            return dict(classic_stream('DTS-HD MA'), tags={'title': text})
        self.assertEqual(dts_variant.classify(with_title('DTS Headphone:X'))['headphone'], 'title')
        self.assertEqual(dts_variant.classify(with_title('headphone x mix'))['headphone'], 'title')
        for text in ('Stereo 2.0', 'Lh Rh height mix', 'Headphones', '2.0 Headphone'):
            with self.subTest(text=text):
                self.assertIsNone(dts_variant.classify(with_title(text))['headphone'])
        # A name alone keeps the base name and gives no "mixed for headphones".
        self.assertEqual(dts_variant.classify(with_title('DTS Headphone:X'))['name'], 'DTS-HD Master Audio')

    # DTS-UHD binaural: from the box, or MediaInfo's own words.
    def test_uhd_binaural(self):
        udts = dts_variant.parse_udts(media_fixtures.udts_box(0, 0x3, 3)[8:])
        self.assertEqual(dts_variant.classify(uhd_stream('dtsx'), None, udts)['name'], 'DTS:X Profile 2 (DTS-UHD), binaural for headphones')
        settings = dict(MI_P2, Format_Settings='Binaurally Processed Audio Representation')
        self.assertEqual(dts_variant.classify(None, settings)['headphone'], 'binaural')

    # The facts: exact wording, "Not stated" by default, "No" only for a one-to-one speaker stream, and the 2.0 text only with a headphone sign.
    def test_facts(self):
        ma = classic_stream('DTS-HD MA')
        facts = dts_variant.property_facts(ma, None, None, 3)
        self.assertEqual(facts['audio.dts_headphone'], 'Yes: the DTS stream says it was processed for headphone playback '
                                                       '(read by MeedyaMuxer; FFmpeg and MediaInfo do not show this).')
        self.assertIn('cannot be detected from a file', facts['audio.dts_headphone_x2'])
        self.assertEqual(dts_variant.property_facts(ma)['audio.dts_headphone'], 'Not stated.')
        self.assertNotIn('audio.dts_headphone_x2', dts_variant.property_facts(ma))
        self.assertTrue(dts_variant.property_facts(ma, None, None, 'speakers')['audio.dts_headphone'].startswith('No'))
        titled = dts_variant.property_facts(dict(ma, tags={'title': 'DTS Headphone:X'}))
        self.assertEqual(titled['audio.dts_headphone'], 'Named in the track title only.')

    # The ddts reader: value only when the channel layout field is 0 and the box is long enough.
    def test_ddts_reader(self):
        self.assertEqual(mp4_audio_boxes.ddts_representation(bytes(16) + bytes([3]) + b'\x00\x00'), 3)
        self.assertIsNone(mp4_audio_boxes.ddts_representation(bytes(16) + bytes([3]) + b'\x00\x01'))
        self.assertIsNone(mp4_audio_boxes.ddts_representation(bytes(10)))

    # The Properties model shows the row, the "Headphones" badge only for a stated flag, and never for a name alone.
    def test_properties_rows_and_badge(self):
        helper = PropertiesTests()
        facts, badges = helper.build(classic_stream('DTS-HD MA'), None, {'_dts_representation': 3})
        self.assertIn('Headphones', badges)
        self.assertTrue(facts['audio.dts_headphone']['value'].startswith('Yes'))
        facts, badges = helper.build(dict(classic_stream('DTS-HD MA'), tags={'title': 'DTS Headphone:X'}), None)
        self.assertNotIn('Headphones', badges)
        self.assertEqual(facts['audio.dts_headphone']['value'], 'Named in the track title only.')

    # Run Log wording, and the companion grouping treats Headphone:X names and flagged tracks as their own mix.
    def test_run_log_and_companion_group(self):
        self.assertIn('keeps the sound but not the marking', dts_variant.conversion_loss_line(2))
        self.assertIn('ddts', dts_variant.ddts_loss_line(3))
        import remux_helper
        plain = {'index': 1, 'codec_type': 'audio', 'codec_name': 'dts', 'tags': {'title': 'Main', 'language': 'eng'}}
        named = dict(plain, tags={'title': 'DTS Headphone:X', 'language': 'eng'})
        self.assertIsNone(remux_helper.companion_source_group(plain)[2])
        self.assertEqual(remux_helper.companion_source_group(named)[2], 1)
        # A flagged mix with a plain title: the flag is read from the file (D-311, D-316).
        with mock.patch.object(remux_helper, 'stereo_findings', return_value=[('dts_headphone', 'sound')]):
            self.assertEqual(remux_helper.companion_source_group(plain)[2], 1)


if __name__ == '__main__':
    unittest.main()
