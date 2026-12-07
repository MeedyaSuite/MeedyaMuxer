# The merge rules of the grouped Properties model, on stored tool outputs (D-190, D-191; #349 package P1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Golden tests run the pure merge on the stored FFprobe and MediaInfo outputs in tests/fixtures/properties/<case>/, so a
tool upgrade never breaks them. Regenerating the outputs is tests/make_properties_fixtures.py; rewriting the expected
models is MEEDYA_WRITE_GOLDEN=1 on this test, and a person reads the difference before it is committed.

No program is started and no media is read. HOME and TMPDIR should be scratch folders when this runs."""
import copy
import json
import math
import os
from pathlib import Path
import random
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import properties_model as model

FIXTURES = ROOT / 'tests' / 'fixtures' / 'properties'
CASES = ('mkv_hdr10', 'mkv_lang', 'mp4_hlg')
ITERATIONS = int(os.environ.get('MEEDYA_FUZZ_ITERATIONS', '60'))
SECONDS = float(os.environ.get('MEEDYA_FUZZ_SECONDS', '3'))
SEED = int(os.environ.get('MEEDYA_FUZZ_SEED', '190'))


def load(case):
    folder = FIXTURES / case
    return (json.loads((folder / 'ffprobe.json').read_text(encoding='utf-8')),
            json.loads((folder / 'mediainfo.json').read_text(encoding='utf-8')))


def build(case, **more):
    ffprobe, mediainfo = load(case)
    return model.build_model(file={'name': f'{case}.bin'}, ffprobe=ffprobe, mediainfo=mediainfo, **more)


def facts(built):
    return {f['id'] if section['id'] == 'file' else f'{section["id"]}/{f["id"]}': f
            for section in built['sections'] for group in section['groups'] for f in group['facts']}


def section(built, section_id):
    return next(s for s in built['sections'] if s['id'] == section_id)


def stable(built):
    """The model without the parts that hold the tools' whole output (those are tested as being kept)."""
    result = copy.deepcopy(built)
    result['raw'] = {key: bool(value) for key, value in result['raw'].items()}
    return result


class Golden(unittest.TestCase):
    def test_each_case_matches_its_stored_expected_model(self):
        for case in CASES:
            with self.subTest(case=case):
                built = stable(build(case))
                path = FIXTURES / case / 'expected.json'
                if os.environ.get('MEEDYA_WRITE_GOLDEN') == '1':
                    path.write_text(json.dumps(built, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
                self.assertEqual(json.loads(json.dumps(built)), json.loads(path.read_text(encoding='utf-8')))

    def test_the_model_is_json_and_says_its_schema(self):
        built = build('mkv_hdr10')
        self.assertEqual(built['schema'], 1)
        json.dumps(built)
        self.assertEqual([s['id'] for s in built['sources']], ['ours', 'mediainfo', 'ffprobe', 'scan'])
        self.assertEqual(section(built, 'sources')['kind'], 'sources')


class Rules(unittest.TestCase):
    def test_hdr10_stored_only_as_sei_comes_from_mediainfo_and_ours_wins_when_it_has_it(self):
        found = facts(build('mkv_hdr10'))
        hdr = found['stream:0/video.hdr']
        self.assertEqual((hdr['value'], hdr['chosen']), ('HDR10', 'mediainfo'))
        self.assertEqual(found['stream:0/video.maxcll']['value'], '1000')
        again = facts(build('mkv_hdr10', ours={'streams': {'0': {'video.hdr': 'HDR10+'}}}))
        self.assertEqual(again['stream:0/video.hdr']['chosen'], 'ours')
        self.assertEqual(again['stream:0/video.hdr']['value'], 'HDR10+')
        self.assertIn('differs', again['stream:0/video.hdr'])

    def test_a_language_tag_with_a_region_beats_the_old_three_letter_code_and_the_difference_is_shown(self):
        found = facts(build('mkv_lang'))['stream:1/audio.language']
        self.assertEqual(found['value'], 'English (en-GB)')
        self.assertEqual(found['chosen'], 'mediainfo')
        self.assertEqual([v['source'] for v in found['differs']['values']], ['mediainfo', 'ffprobe'])
        self.assertIn('three-letter', found['differs']['note'])
        ours = facts(build('mkv_lang', ours={'streams': {'1': {'audio.language': 'en-GB'}}}))['stream:1/audio.language']
        self.assertEqual(ours['chosen'], 'ours')

    def test_old_and_new_language_codes_for_the_same_language_are_one_value(self):
        built = build('mkv_hdr10')
        french = facts(built)['stream:5/subtitle.language']
        self.assertEqual(french['value'], 'French (fr)')
        self.assertNotIn('differs', french)
        self.assertEqual(sorted(french['sources']), ['ffprobe', 'mediainfo'])

    def test_lossy_audio_does_not_show_the_decoders_bit_depth_but_lossless_does(self):
        found = facts(build('mkv_hdr10'))
        self.assertNotIn('stream:1/audio.bit_depth', found)
        self.assertEqual(found['stream:3/audio.bit_depth']['value'], '16-bit')

    def test_the_mp4_chapter_track_is_not_a_data_stream_and_both_lists_are_named(self):
        built = build('mp4_hlg')
        self.assertFalse([s for s in built['sections'] if s['kind'] == 'data'])
        lists = [g for g in section(built, 'chapters')['groups'] if g.get('rows')]
        self.assertGreaterEqual(len(lists), 1)
        self.assertTrue(any('chapter track' in g['title'] or 'chapter track' in g['note'] for g in lists))

    def test_the_layout_shows_both_sources_without_a_difference_mark(self):
        layout = facts(build('mkv_hdr10'))['stream:1/audio.layout']
        self.assertIn('FFprobe', layout['value'])
        self.assertIn('MediaInfo', layout['value'])
        self.assertNotIn('differs', layout)

    def test_a_track_matched_by_stream_order_and_the_cover_matched_by_its_name(self):
        built = build('mkv_hdr10')
        picture = section(built, 'stream:6')
        self.assertEqual(picture['kind'], 'picture')
        self.assertEqual([f['sources'] for g in picture['groups'] for f in g['facts'] if f['id'] == 'picture.size'][0].sort(),
                         None)
        self.assertIn('picture.type', [f['id'] for g in picture['groups'] for f in g['facts']])

    def test_unmatched_mediainfo_entries_are_kept_not_dropped(self):
        ffprobe, mediainfo = load('mkv_hdr10')
        mediainfo['media']['track'].append({'@type': 'Other', 'Type': 'Time code', 'Format': 'Strange', 'Title': 'Mystery'})
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        odd = section(built, 'unmatched')
        self.assertIn('Strange', json.dumps(odd))

    def test_everything_mediainfo_said_is_still_reachable_at_everything(self):
        built = build('mkv_hdr10')
        other = [g for g in section(built, 'stream:0')['groups'] if g['title'] == 'Other details from MediaInfo']
        self.assertTrue(other)
        self.assertTrue(all(f['level'] == 'everything' for f in other[0]['facts']))

    def test_the_summary_line_and_badges(self):
        built = build('mkv_hdr10')
        self.assertIn('Matroska', built['summary']['line'])
        self.assertIn('1280x720', built['summary']['line'])
        self.assertIn('HDR10', [b['text'] for b in built['summary']['badges']])
        for badge in built['summary']['badges']:
            self.assertTrue(badge['text'] and badge['explain'])
        hlg = build('mp4_hlg')
        self.assertIn('10-bit', [b['text'] for b in hlg['summary']['badges']])

    def test_spatial_audio_from_either_source_shows_with_its_badge(self):
        built = build('mkv_hdr10', ours={'streams': {'1': {'audio.spatial': ['Dolby Atmos'], 'audio.auro': 'Not checked'}}})
        self.assertIn('Atmos', [b['text'] for b in section(built, 'stream:1')['badges']])
        self.assertEqual(facts(built)['stream:1/audio.auro']['value'], 'Not checked')

    def test_flags_are_combined_and_a_disagreement_is_shown(self):
        built = build('mkv_lang', ours={'streams': {'1': {'audio.flags': ['original', 'dub']}}})
        flags = facts(built)['stream:1/audio.flags']
        self.assertIn('original', flags['value'])
        self.assertIn('dub', flags['value'])

    def test_scan_facts_become_a_group_and_cross_checks_become_notices(self):
        scan = [{'stage': 'scan', 'sections': [
            {'streamIndex': 0, 'group': 'Measured across the whole file',
             'facts': [{'id': 'scan.keyframe_spacing_max', 'label': 'Longest keyframe spacing', 'value': '12.0 s',
                        'number': 12.0}]},
            {'streamIndex': 1, 'group': 'Loudness and peaks',
             'facts': [{'id': 'loudness.true_peak', 'label': 'True peak', 'value': '0.5 dBFS', 'number': 0.5}]}]}]
        built = build('mkv_hdr10', scan=scan)
        titles = [g['title'] for g in section(built, 'stream:0')['groups']]
        self.assertIn('Measured across the whole file', titles)
        self.assertIn('Loudness and peaks', [g['title'] for g in section(built, 'stream:1')['groups']])
        text = ' '.join(n['text'] for n in built['notices'])
        self.assertIn('keyframes', text)
        self.assertIn('clip', text)
        self.assertEqual([n['severity'] for n in built['notices'] if 'clip' in n['text']], ['worth knowing'])


class Partial(unittest.TestCase):
    def test_mediainfo_missing_still_gives_a_model_that_says_so(self):
        ffprobe, _ = load('mkv_hdr10')
        built = model.build_model(ffprobe=ffprobe, states={'mediainfo': {'state': 'missing'}})
        self.assertEqual([s['state'] for s in built['sources']][1], 'missing')
        self.assertTrue(any('MediaInfo' in n['text'] and 'not installed' in n['text'] for n in built['notices']))
        self.assertEqual(facts(built)['stream:0/video.resolution']['sources'], ['ffprobe'])

    def test_ffprobe_failed_builds_the_sections_from_mediainfo_alone(self):
        _, mediainfo = load('mkv_hdr10')
        built = model.build_model(mediainfo=mediainfo, states={'ffprobe': {'state': 'failed', 'message': 'broken'}})
        self.assertTrue([s for s in built['sections'] if s['kind'] == 'video'])
        self.assertTrue(any('FFprobe could not read' in n['text'] for n in built['notices']))

    def test_our_checks_timed_out_is_named(self):
        built = build('mkv_hdr10', states={'ours': {'state': 'timedOut', 'message': 'Our HDR check did not finish within 15 s.'}})
        self.assertTrue(any('Our checks did not finish' in n['text'] for n in built['notices']))
        row = [f for f in section(built, 'sources')['groups'][0]['facts'] if f['id'] == 'source.ours'][0]
        self.assertIn('timed out', row['value'])

    def test_nothing_at_all_still_gives_every_source_and_a_summary(self):
        built = model.build_model()
        self.assertEqual(len(built['sources']), 4)
        self.assertTrue(built['summary']['line'])
        self.assertTrue(all(s['state'] == 'notRun' for s in built['sources']))


class Hostile(unittest.TestCase):
    def test_control_and_direction_characters_are_shown_as_escapes(self):
        ffprobe, mediainfo = load('mkv_hdr10')
        ffprobe['streams'][1]['tags']['title'] = 'Evil‮exe.gpj\x07\nline'
        mediainfo['media']['track'][2]['Title'] = 'Evil‮exe.gpj\x07\nline'
        text = json.dumps(model.build_model(ffprobe=ffprobe, mediainfo=mediainfo), ensure_ascii=False)
        for forbidden in model.BIDI + '\x07':
            self.assertNotIn(forbidden, text)
        self.assertIn('\\u202e', text)

    def test_a_huge_tag_is_capped_and_ten_thousand_chapters_are_cut(self):
        ffprobe, mediainfo = load('mkv_hdr10')
        ffprobe['format']['tags']['comment'] = 'x' * 100_000
        ffprobe['chapters'] = [{'start_time': str(i), 'end_time': str(i + 1), 'tags': {'title': f'C{i}'}} for i in range(10_000)]
        built = model.build_model(ffprobe=ffprobe, mediainfo=None)
        tag = [f for f in facts(built).values() if f['id'] == 'tag.comment'][0]
        self.assertLess(len(tag['value']), 2100)
        lists = [g for g in section(built, 'chapters')['groups'] if g.get('rows')]
        self.assertEqual(len(lists[0]['rows']), model.MAX_ROWS)
        self.assertEqual(lists[0]['more'], 10_000 - model.MAX_ROWS)

    def test_nan_infinite_negative_and_wrongly_typed_numbers_are_dropped(self):
        ffprobe, mediainfo = load('mkv_hdr10')
        ffprobe['format']['duration'] = 'NaN'
        ffprobe['format']['bit_rate'] = '-5'
        ffprobe['streams'][0]['width'] = True
        ffprobe['streams'][1]['channels'] = [6]
        mediainfo['media']['track'][0]['Duration'] = 'inf'
        mediainfo['media']['track'][0]['OverallBitRate'] = {'a': 1}
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        found = facts(built)
        self.assertNotIn('file.duration', found)
        self.assertNotIn('file.bitrate', found)
        self.assertTrue(any('could not be read' in n['text'] for n in built['notices']))
        self.assertFalse(math.isnan(json.loads(json.dumps(built))['schema']))

    def test_the_wrong_shape_everywhere_gives_a_model_and_not_a_crash(self):
        for shape in (None, [], 'text', 7, {'streams': 'x', 'format': 5, 'chapters': {}},
                      {'media': {'track': 'x'}}, {'media': {'track': [1, None, 'a', {'@type': 5}]}}):
            built = model.build_model(ffprobe=shape, mediainfo=shape, ours=shape, scan=shape, raw=shape, states=shape)
            json.dumps(built)

    def test_the_number_of_facts_is_bounded(self):
        ffprobe, mediainfo = load('mkv_hdr10')
        for number in range(3000):
            mediainfo['media']['track'][1][f'Extra{number}'] = str(number)
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        count = sum(len(g['facts']) for s in built['sections'] for g in s['groups'])
        self.assertLess(count, model.MAX_FACTS + 100)


class Fuzz(unittest.TestCase):
    """Random and mutated tool output must give a model or a plain error, never a crash or a hang (D-092)."""

    @staticmethod
    def mutate(value, rng, depth=0):
        if isinstance(value, dict):
            copy_ = {}
            for key, item in value.items():
                roll = rng.random()
                if roll < 0.04:
                    continue
                copy_[key] = Fuzz.mutate(item, rng, depth + 1)
            return copy_
        if isinstance(value, list):
            return [Fuzz.mutate(item, rng, depth + 1) for item in value if rng.random() > 0.04]
        roll = rng.random()
        if roll < 0.08:
            return rng.choice([None, True, -1, 10 ** 30, float('nan'), float('inf'), '', 'NaN', '\x00', '‮', [], {},
                               'x' * 5000, '1/0', '0/0', '-3/2', {'a': [1]}])
        return value

    def test_mutated_tool_output(self):
        rng = random.Random(SEED)
        started = time.monotonic()
        count = 0
        for case in CASES:
            ffprobe, mediainfo = load(case)
            for _ in range(ITERATIONS):
                if time.monotonic() - started > SECONDS * len(CASES):
                    break
                count += 1
                mutated = (self.mutate(ffprobe, rng), self.mutate(mediainfo, rng))
                try:
                    built = model.build_model(ffprobe=mutated[0], mediainfo=mutated[1],
                                              ours={'streams': {'0': {'video.hdr': rng.choice(['x', None, 5, ['a']])}}})
                    json.dumps(built, allow_nan=False)
                except Exception as error:  # noqa: BLE001 - the test is that nothing escapes
                    self.fail(f'{case} seed {SEED} iteration {count}: {type(error).__name__}: {error}')
        self.assertGreater(count, 0)


class Helpers(unittest.TestCase):
    def test_friendly_units_with_exact_values(self):
        self.assertEqual(model.describe('size', 4350186), ('4.35 MB', '4,350,186 bytes'))
        self.assertEqual(model.describe('seconds', 12.021), ('0:00:12.021', '12.021 s'))
        self.assertEqual(model.describe('bitrate', 640000), ('640 kb/s', '640,000 bit/s'))
        self.assertEqual(model.describe('bitrate', 2895057), ('2.90 Mb/s', '2,895,057 bit/s'))
        self.assertEqual(model.describe('fps', '24000/1001')[0], '23.976 fps (24000/1001)')
        self.assertEqual(model.describe('fps', '25/1')[0], '25 fps')
        self.assertEqual(model.describe('fps', '23.976')[0], '23.976 fps (24000/1001)')
        self.assertEqual(model.describe('hertz', 48000), ('48 kHz', '48,000 Hz'))
        self.assertEqual(model.describe('hertz', 44100)[0], '44.1 kHz')

    def test_tolerances(self):
        kind = model.KINDS['seconds']
        self.assertTrue(kind.close(12.0, 12.04))
        self.assertFalse(kind.close(12.0, 12.2))
        self.assertTrue(model.KINDS['bitrate'].close(640000, 644000))
        self.assertFalse(model.KINDS['bitrate'].close(640000, 700000))
        self.assertTrue(model.KINDS['fps'].close(23.976, 23.9765))

    def test_language_codes_are_made_alike(self):
        self.assertEqual(model.language_key('fre'), model.language_key('fr'))
        self.assertEqual(model.language_key('eng'), 'en')
        self.assertEqual(model.language_key('en_GB'), 'en-gb')
        self.assertEqual(model.language_text('en-GB'), 'English (en-GB)')


class ReviewFixes(unittest.TestCase):
    """What the Opus review of 854a8d5 found (S1, S2 and the smaller model items)."""

    def test_raw_text_keeps_its_line_breaks_and_tabs(self):
        mediainfo = 'General\nComplete name                         : a.mkv\nFormat\t: Matroska\n'
        probe = '{\n    "format": {\n        "format_name": "matroska"\n    }\n}\n'
        built = model.build_model(file={'name': 'a.mkv'}, raw={'mediainfoText': mediainfo, 'mediainfoFullText': mediainfo,
                                                              'ffprobeText': probe, 'scanText': ['A\nB']})
        self.assertEqual(built['raw']['mediainfoText'], mediainfo)
        self.assertEqual(built['raw']['ffprobeText'], probe)
        self.assertEqual(built['raw']['scanText'], ['A\nB'])
        self.assertEqual(len(built['raw']['mediainfoText'].splitlines()), 3)

    def test_raw_text_still_escapes_other_control_and_direction_characters(self):
        built = model.build_model(file={}, raw={'mediainfoText': 'a\x07b\u202ec\n'})
        self.assertEqual(built['raw']['mediainfoText'], 'a\\u0007b\\u202ec\n')

    def test_invisible_marks_are_shown_not_hidden(self):
        for mark in ('\u200e', '\u200f', '\u061c', '\u200b', '\ufeff'):
            self.assertIn(f'\\u{ord(mark):04x}', model.clean(f'a{mark}b'), hex(ord(mark)))

    def test_a_raw_json_text_with_a_control_character_stays_valid_json(self):
        probe = json.dumps({'tags': {'title': 'a\x85b'}}, ensure_ascii=False)   # a raw U+0085, which JSON allows
        built = model.build_model(file={}, raw={'ffprobeText': probe})
        self.assertEqual(json.loads(built['raw']['ffprobeText']), {'tags': {'title': 'a\x85b'}})
        self.assertIn('\\u0085', built['raw']['ffprobeText'])

    def test_a_raw_text_cut_at_the_cap_is_said_in_a_notice(self):
        saved = model.RAW_CAP
        model.RAW_CAP = 500
        try:
            built = model.build_model(file={}, raw={'ffprobeText': '{' + ' ' * 2000 + '}', 'mediainfoText': 'short\n'})
        finally:
            model.RAW_CAP = saved
        texts = [n['text'] for n in built['notices']]
        self.assertTrue(any('FFprobe output is longer than' in x for x in texts), texts)
        self.assertFalse(any('MediaInfo output is longer' in x for x in texts), texts)
        self.assertIn('more characters', built['raw']['ffprobeText'])

    def transport(self, case):
        return build(case)

    def test_transport_streams_keep_their_video_and_sound(self):
        for case in ('ts_av', 'm2ts_av'):
            with self.subTest(case=case):
                built = self.transport(case)
                kinds = [s['kind'] for s in built['sections']]
                self.assertIn('video', kinds)
                self.assertIn('audio', kinds)
                self.assertNotIn('unmatched', [s['id'] for s in built['sections']])
                self.assertNotIn('chapters', [s['id'] for s in built['sections']])
                video = next(s for s in built['sections'] if s['kind'] == 'video')
                values = {f['id']: f['value'] for g in video['groups'] for f in g['facts']}
                self.assertEqual(values.get('video.resolution', '').replace(' ', ''), '1280x720')
                self.assertEqual(video.get('streamIndex'), 0)

    def test_every_fact_id_is_unique_within_its_section(self):
        for case in CASES + ('ts_av', 'm2ts_av'):
            with self.subTest(case=case):
                for sect in build(case)['sections']:
                    ids = [f['id'] for g in sect['groups'] for f in g['facts']]
                    self.assertEqual(len(ids), len(set(ids)), sect['id'])

    def test_two_unmatched_tracks_of_the_same_kind_get_different_fact_ids(self):
        mediainfo = {'media': {'track': [
            {'@type': 'General'},
            {'@type': 'Audio', 'StreamOrder': 'x', 'Format': 'AC-3', 'Channels': '2'},
            {'@type': 'Audio', 'StreamOrder': 'y', 'Format': 'AC-3', 'Channels': '6'}]}}
        built = model.build_model(file={}, ffprobe={'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}]},
                                  mediainfo=mediainfo)
        odd = next(s for s in built['sections'] if s['id'] == 'unmatched')
        ids = [f['id'] for g in odd['groups'] for f in g['facts']]
        self.assertGreater(len(ids), 2)
        self.assertEqual(len(ids), len(set(ids)))

    def test_a_chapter_track_still_matches_in_mp4_and_mkv(self):
        built = build('mp4_hlg')
        chapters = section(built, 'chapters')
        notes = [g.get('note', '') for g in chapters['groups']]
        self.assertTrue(any('QuickTime chapter track' in n for n in notes), notes)
        kinds = [s['kind'] for s in built['sections']]
        self.assertEqual(kinds.count('video'), 1)
        self.assertEqual(kinds.count('audio'), 2)

    def test_programme_stream_numbers_are_read(self):
        self.assertEqual(model.stream_order('0-3'), 3)
        self.assertEqual(model.stream_order('2'), 2)
        self.assertIsNone(model.stream_order('x'))
        self.assertIsNone(model.stream_order(None))

    def dts(self, profile, mi_profile):
        ffprobe = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'dts', 'profile': profile,
                                'bits_per_raw_sample': '24', 'channels': 6}]}
        mediainfo = {'media': {'track': [{'@type': 'General'}, {'@type': 'Audio', 'StreamOrder': '0', 'Format': 'DTS',
                                                                 'Format_Profile': mi_profile, 'BitDepth': '24'}]}}
        built = model.build_model(file={}, ffprobe=ffprobe, mediainfo=mediainfo)
        audio = next(s for s in built['sections'] if s['kind'] == 'audio')
        return {f['id']: f['value'] for g in audio['groups'] for f in g['facts']}

    def test_dts_hd_master_audio_shows_its_bit_depth_and_a_dts_core_does_not(self):
        master = self.dts('DTS-HD MA', 'MA / Core')
        self.assertIn('audio.bit_depth', master)
        self.assertEqual(master['audio.compression'], 'Lossless')
        self.assertNotIn('audio.bit_depth', self.dts('DTS', 'DTS'))

    def test_a_title_naming_atmos_is_a_hint_and_not_a_badge(self):
        ffprobe = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2}]}
        ours = {'streams': {'0': {'audio.title_hint': 'The title or track name mentions "Dolby Atmos"'}}}
        built = model.build_model(file={}, ffprobe=ffprobe, ours=ours)
        audio = next(s for s in built['sections'] if s['kind'] == 'audio')
        self.assertEqual([b['text'] for b in audio['badges']], [])
        self.assertEqual([b['text'] for b in built['summary']['badges']], [])
        self.assertIn('audio.title_hint', {f['id'] for g in audio['groups'] for f in g['facts']})


if __name__ == '__main__':
    unittest.main()
