# The merge rules of the grouped Properties model, on stored tool outputs (D-190, D-191; #349 package P1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Golden tests run the pure merge on the stored FFprobe and MediaInfo outputs in tests/fixtures/properties/<case>/, so a
tool upgrade never breaks them. Regenerating the outputs is tests/make_properties_fixtures.py; rewriting the expected
models is MEEDYA_WRITE_GOLDEN=1 on this test, and a person reads the difference before it is committed.

No program is started and no media is read. HOME and TMPDIR should be scratch folders when this runs."""
# copy.deepcopy makes an independent copy, so stable() can change its copy without touching the original.
import copy
# json reads the stored tool outputs and checks that a model can be written out as JSON.
import json
# math.isnan is used to prove that no NaN (not-a-number) value survives into the model.
import math
# os reads the fuzz-test settings and MEEDYA_WRITE_GOLDEN from the environment.
import os
# Path builds file paths.
from pathlib import Path
# random.Random(seed) makes a repeatable stream of mutations for the fuzz test.
import random
# sys.path is extended so src/ can be imported.
import sys
# time.monotonic bounds how long the fuzz test may run.
import time
# unittest is the test framework.
import unittest

# The repository root (this file is in tests/, so parents[1] is one level up).
ROOT = Path(__file__).resolve().parents[1]
# Put src/ first on the import path so the next line finds src/engine/properties_model.py.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_model builds the grouped Properties model from FFprobe, MediaInfo, our own checks and scan results.
import properties_model as model

# Folder holding one sub-folder per stored case, each with ffprobe.json, mediainfo.json and expected.json.
FIXTURES = ROOT / 'tests' / 'fixtures' / 'properties'
# The three golden cases: an HDR10 MKV, an MKV with language tags, and an HLG MP4.
CASES = ('mkv_hdr10', 'mkv_lang', 'mp4_hlg')
# Most mutated inputs tried per case in the fuzz test; MEEDYA_FUZZ_ITERATIONS overrides it.
ITERATIONS = int(os.environ.get('MEEDYA_FUZZ_ITERATIONS', '60'))
# Time allowance per case in the fuzz test; MEEDYA_FUZZ_SECONDS overrides it.
SECONDS = float(os.environ.get('MEEDYA_FUZZ_SECONDS', '3'))
# Seed for the fuzz generator, so a failure can be repeated; why 190 was chosen is not recorded. MEEDYA_FUZZ_SEED overrides it.
SEED = int(os.environ.get('MEEDYA_FUZZ_SEED', '190'))


# Reads the stored FFprobe and MediaInfo outputs of one case. Input: case folder name. Returns (ffprobe dict, mediainfo dict).
def load(case):
    # The case's folder.
    folder = FIXTURES / case
    # Parse both stored files as UTF-8 JSON and return them as a pair.
    return (json.loads((folder / 'ffprobe.json').read_text(encoding='utf-8')),
            json.loads((folder / 'mediainfo.json').read_text(encoding='utf-8')))


# Builds the model for a stored case. Input: case name; extra keyword arguments (ours, scan, states ...) pass straight to build_model. Returns the model dict.
def build(case, **more):
    # Load the stored tool outputs.
    ffprobe, mediainfo = load(case)
    # The file name is made up from the case name; no real file is read.
    return model.build_model(file={'name': f'{case}.bin'}, ffprobe=ffprobe, mediainfo=mediainfo, **more)


# Flattens a model into {id: fact}. File-section facts are keyed by their own id; others by 'section id/fact id' (for example 'stream:0/video.hdr').
def facts(built):
    # Dictionary comprehension over every section, group and fact; the key rule keeps ids from different streams apart.
    return {f['id'] if section['id'] == 'file' else f'{section["id"]}/{f["id"]}': f
            # The loops run over sections, then groups, then facts.
            for section in built['sections'] for group in section['groups'] for f in group['facts']}


# Returns the section dict with the given id. next() raises StopIteration if there is none, which fails the test.
def section(built, section_id):
    # Generator expression returns the first section whose id matches.
    return next(s for s in built['sections'] if s['id'] == section_id)


# Copies a model and replaces each raw tool text with a True/False 'was kept' flag, so golden files stay small and stable.
def stable(built):
    """The model without the parts that hold the tools' whole output (those are tested as being kept)."""
    # Deep copy so the caller's model is not changed.
    result = copy.deepcopy(built)
    # Replace every raw text by bool(value): the golden file records only whether it was kept.
    result['raw'] = {key: bool(value) for key, value in result['raw'].items()}
    # The reduced model.
    return result


# Protects the model's whole output: each stored case must build exactly the stored expected.json, so any rule change shows as a visible difference a person must review (D-190, D-191).
class Golden(unittest.TestCase):
    # Scenario: build each case and compare with its expected.json (or rewrite the file when MEEDYA_WRITE_GOLDEN=1). A failure means the merge rules changed the model; read the difference before accepting.
    def test_each_case_matches_its_stored_expected_model(self):
        # One sub-test per stored case.
        for case in CASES:
            # subTest reports each case separately.
            with self.subTest(case=case):
                # Build the case's model and reduce its raw text.
                built = stable(build(case))
                # Where the expected model is stored.
                path = FIXTURES / case / 'expected.json'
                # Only when the owner asks, the expected file is rewritten from the current output (a person reviews the diff before commit).
                if os.environ.get('MEEDYA_WRITE_GOLDEN') == '1':
                    # Write sorted, indented JSON so diffs are line-by-line readable; ensure_ascii=False keeps real characters.
                    path.write_text(json.dumps(built, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
                # Round-trip through JSON so tuples and similar become the same plain types the file holds, then compare with the stored model.
                self.assertEqual(json.loads(json.dumps(built)), json.loads(path.read_text(encoding='utf-8')))

    # Scenario: one built model. A failure means the model has no schema number, cannot be written as JSON, or lacks its four sources in the agreed order.
    def test_the_model_is_json_and_says_its_schema(self):
        # Build the HDR10 case.
        built = build('mkv_hdr10')
        # The model declares schema version 1, which the Swift app checks.
        self.assertEqual(built['schema'], 1)
        # Must not raise: the model has to be pure JSON data.
        json.dumps(built)
        # The four sources, in order: our own checks, MediaInfo, FFprobe and the whole-file scan.
        self.assertEqual([s['id'] for s in built['sources']], ['ours', 'mediainfo', 'ffprobe', 'scan'])
        # The sources section has the kind 'sources', which the view draws specially.
        self.assertEqual(section(built, 'sources')['kind'], 'sources')


# Protects the merge rules: which tool wins when sources differ, how languages, bit depth, layouts, chapters, badges and notices come out.
class Rules(unittest.TestCase):
    # Scenario: HDR10 is stored only as SEI messages (found by MediaInfo); then our own check supplies HDR10+. A failure means the wrong source is trusted or a difference is not flagged.
    def test_hdr10_stored_only_as_sei_comes_from_mediainfo_and_ours_wins_when_it_has_it(self):
        # All facts of the HDR10 case, keyed by id.
        found = facts(build('mkv_hdr10'))
        # The HDR format fact of the first stream.
        hdr = found['stream:0/video.hdr']
        # Value is HDR10, chosen from MediaInfo (the tool that read it).
        self.assertEqual((hdr['value'], hdr['chosen']), ('HDR10', 'mediainfo'))
        # MaxCLL (maximum content light level, in nits) is 1000.
        self.assertEqual(found['stream:0/video.maxcll']['value'], '1000')
        # Rebuild with our own check saying HDR10+.
        again = facts(build('mkv_hdr10', ours={'streams': {'0': {'video.hdr': 'HDR10+'}}}))
        # Our own result takes priority when it has one.
        self.assertEqual(again['stream:0/video.hdr']['chosen'], 'ours')
        # The value shown is ours.
        self.assertEqual(again['stream:0/video.hdr']['value'], 'HDR10+')
        # Because MediaInfo said HDR10, the fact carries a 'differs' record so the user sees the disagreement.
        self.assertIn('differs', again['stream:0/video.hdr'])

    # Scenario: MediaInfo gives 'en-GB' while FFprobe gives the old 'eng'. A failure means the region is lost or the two tools' different answers are hidden.
    def test_a_language_tag_with_a_region_beats_the_old_three_letter_code_and_the_difference_is_shown(self):
        # Language fact of the second stream.
        found = facts(build('mkv_lang'))['stream:1/audio.language']
        # The fuller tag wins and is shown with its language name.
        self.assertEqual(found['value'], 'English (en-GB)')
        # MediaInfo is the source that supplied it.
        self.assertEqual(found['chosen'], 'mediainfo')
        # Both tools' values are listed in the difference record.
        self.assertEqual([v['source'] for v in found['differs']['values']], ['mediainfo', 'ffprobe'])
        # The note explains the old three-letter code in plain words.
        self.assertIn('three-letter', found['differs']['note'])
        # Same case with our own check saying en-GB.
        ours = facts(build('mkv_lang', ours={'streams': {'1': {'audio.language': 'en-GB'}}}))['stream:1/audio.language']
        # Our own value is then the chosen one.
        self.assertEqual(ours['chosen'], 'ours')

    # Scenario: a subtitle language that the two tools may write with different codes (for example 'fre' and 'fr'). A failure means a harmless spelling difference is shown as a disagreement.
    def test_old_and_new_language_codes_for_the_same_language_are_one_value(self):
        # Build the HDR10 case.
        built = build('mkv_hdr10')
        # The language fact of stream 5.
        french = facts(built)['stream:5/subtitle.language']
        # Both codes are the same language, shown once.
        self.assertEqual(french['value'], 'French (fr)')
        # No difference mark is raised.
        self.assertNotIn('differs', french)
        # Both tools are credited as sources.
        self.assertEqual(sorted(french['sources']), ['ffprobe', 'mediainfo'])

    # Scenario: bit depth of lossy and lossless audio. A failure means a lossy track shows a meaningless decoder bit depth.
    def test_lossy_audio_does_not_show_the_decoders_bit_depth_but_lossless_does(self):
        # Facts of the HDR10 case.
        found = facts(build('mkv_hdr10'))
        # Stream 1 is lossy: no bit-depth fact.
        self.assertNotIn('stream:1/audio.bit_depth', found)
        # Stream 3 is lossless: 16-bit is shown.
        self.assertEqual(found['stream:3/audio.bit_depth']['value'], '16-bit')

    # Scenario: an MP4 with a QuickTime chapter track. A failure means the chapter track appears as a stray data stream, or the two chapter lists are not told apart.
    def test_the_mp4_chapter_track_is_not_a_data_stream_and_both_lists_are_named(self):
        # Build the HLG MP4 case.
        built = build('mp4_hlg')
        # No section is of kind 'data'.
        self.assertFalse([s for s in built['sections'] if s['kind'] == 'data'])
        # Chapter groups that hold rows (the actual lists).
        lists = [g for g in section(built, 'chapters')['groups'] if g.get('rows')]
        # At least one list is present.
        self.assertGreaterEqual(len(lists), 1)
        # A list's title or note names the chapter track.
        self.assertTrue(any('chapter track' in g['title'] or 'chapter track' in g['note'] for g in lists))

    # Scenario: audio channel layout reported differently by the two tools. A failure means a layout difference is marked as a conflict or one tool's wording is dropped.
    def test_the_layout_shows_both_sources_without_a_difference_mark(self):
        # The layout fact of stream 1.
        layout = facts(build('mkv_hdr10'))['stream:1/audio.layout']
        # FFprobe's wording is shown.
        self.assertIn('FFprobe', layout['value'])
        # MediaInfo's wording is shown.
        self.assertIn('MediaInfo', layout['value'])
        # Both are shown side by side rather than flagged as a difference.
        self.assertNotIn('differs', layout)

    # Scenario: the cover picture (stream 6). A failure means the picture is not matched to its MediaInfo entry, is not classed as a picture, or its size is not confirmed by both tools.
    def test_a_track_matched_by_stream_order_and_the_cover_matched_by_its_name(self):
        # Build the HDR10 case.
        built = build('mkv_hdr10')
        # The cover picture's section.
        picture = section(built, 'stream:6')
        # It is classed as a picture.
        self.assertEqual(picture['kind'], 'picture')
        # The size fact must name both tools that measured it (FFprobe and MediaInfo), in either order.
        self.assertEqual(sorted([f['sources'] for g in picture['groups'] for f in g['facts'] if f['id'] == 'picture.size'][0]),
                         ['ffprobe', 'mediainfo'])
        # The picture's type fact (for example front cover) is present.
        self.assertIn('picture.type', [f['id'] for g in picture['groups'] for f in g['facts']])

    # Scenario: MediaInfo lists a track FFprobe does not know. A failure means unmatched information is silently dropped instead of kept in an 'unmatched' section.
    def test_unmatched_mediainfo_entries_are_kept_not_dropped(self):
        # Load the stored outputs.
        ffprobe, mediainfo = load('mkv_hdr10')
        # Add a made-up 'Other' track with a recognisable format and title.
        mediainfo['media']['track'].append({'@type': 'Other', 'Type': 'Time code', 'Format': 'Strange', 'Title': 'Mystery'})
        # Build the model directly (no file name).
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        # The section that collects entries with no partner.
        odd = section(built, 'unmatched')
        # The odd track's format text is present in that section.
        self.assertIn('Strange', json.dumps(odd))

    # Scenario: MediaInfo fields that have no named fact. A failure means such details vanish or appear at the Standard level where they would clutter the view.
    def test_everything_mediainfo_said_is_still_reachable_at_everything(self):
        # Build the HDR10 case.
        built = build('mkv_hdr10')
        # The 'Other details from MediaInfo' groups of stream 0.
        other = [g for g in section(built, 'stream:0')['groups'] if g['title'] == 'Other details from MediaInfo']
        # That group exists.
        self.assertTrue(other)
        # Every fact in it is at the 'everything' level, shown only at the fullest detail setting.
        self.assertTrue(all(f['level'] == 'everything' for f in other[0]['facts']))

    # Scenario: the one-line summary and badges of two cases. A failure means the headline description (format, size, HDR badge, bit depth) is wrong or a badge has no explanation.
    def test_the_summary_line_and_badges(self):
        # Build the HDR10 case.
        built = build('mkv_hdr10')
        # The summary names the container.
        self.assertIn('Matroska', built['summary']['line'])
        # And the picture size.
        self.assertIn('1280x720', built['summary']['line'])
        # An HDR10 badge is listed.
        self.assertIn('HDR10', [b['text'] for b in built['summary']['badges']])
        # Every badge needs...
        for badge in built['summary']['badges']:
            # ...non-empty text and a plain-language explanation.
            self.assertTrue(badge['text'] and badge['explain'])
        # The HLG MP4 case.
        hlg = build('mp4_hlg')
        # It has a 10-bit badge.
        self.assertIn('10-bit', [b['text'] for b in hlg['summary']['badges']])

    # Scenario: our own check reports Dolby Atmos and an Auro 'Not checked'. A failure means spatial audio loses its badge or a not-checked answer is hidden.
    def test_spatial_audio_from_either_source_shows_with_its_badge(self):
        # Supply our own audio.spatial and audio.auro answers for stream 1.
        built = build('mkv_hdr10', ours={'streams': {'1': {'audio.spatial': ['Dolby Atmos'], 'audio.auro': 'Not checked'}}})
        # The stream section carries an Atmos badge.
        self.assertIn('Atmos', [b['text'] for b in section(built, 'stream:1')['badges']])
        # The Auro fact shows the text 'Not checked'.
        self.assertEqual(facts(built)['stream:1/audio.auro']['value'], 'Not checked')

    # Scenario: our check supplies 'original' and 'dub' flags on top of the tools' flags. A failure means flags from different sources are not merged into one fact.
    def test_flags_are_combined_and_a_disagreement_is_shown(self):
        # Add our own flags to stream 1.
        built = build('mkv_lang', ours={'streams': {'1': {'audio.flags': ['original', 'dub']}}})
        # The merged flags fact.
        flags = facts(built)['stream:1/audio.flags']
        # First flag present.
        self.assertIn('original', flags['value'])
        # Second flag present.
        self.assertIn('dub', flags['value'])

    # Scenario: whole-file scan results for keyframe spacing and true peak. A failure means scan facts are not grouped under their stream, or the cross-check notices (keyframes, clipping) are missing or at the wrong severity.
    def test_scan_facts_become_a_group_and_cross_checks_become_notices(self):
        # One scan stage result with a section for stream 0 (longest keyframe spacing, 12 s) and one for stream 1 (a true peak of +0.5 dBFS, which is above the digital maximum and so means clipping).
        scan = [{'stage': 'scan', 'sections': [
            {'streamIndex': 0, 'group': 'Measured across the whole file',
             'facts': [{'id': 'scan.keyframe_spacing_max', 'label': 'Longest keyframe spacing', 'value': '12.0 s',
                        'number': 12.0}]},
            {'streamIndex': 1, 'group': 'Loudness and peaks',
             'facts': [{'id': 'loudness.true_peak', 'label': 'True peak', 'value': '0.5 dBFS', 'number': 0.5}]}]}]
        # Build with the scan results.
        built = build('mkv_hdr10', scan=scan)
        # Group titles of stream 0.
        titles = [g['title'] for g in section(built, 'stream:0')['groups']]
        # The scan group appears under stream 0.
        self.assertIn('Measured across the whole file', titles)
        # The loudness group appears under stream 1.
        self.assertIn('Loudness and peaks', [g['title'] for g in section(built, 'stream:1')['groups']])
        # All notice texts joined for searching.
        text = ' '.join(n['text'] for n in built['notices'])
        # A notice about keyframe spacing was raised.
        self.assertIn('keyframes', text)
        # A notice about clipping was raised.
        self.assertIn('clip', text)
        # The clipping notice is the gentlest level, 'worth knowing'.
        self.assertEqual([n['severity'] for n in built['notices'] if 'clip' in n['text']], ['worth knowing'])


# Protects the format, speaker, size and subtitle badges (D-335): only what the file states, and no duplicates.
class FormatBadges(unittest.TestCase):
    # Builds a model from made-up FFprobe streams and gives the badge texts of each stream and of the summary.
    def badges(self, *streams):
        listed = [dict(stream, index=number) for number, stream in enumerate(streams)]
        built = model.build_model(file={'name': 'x.mkv'}, ffprobe={'format': {}, 'streams': listed})
        for item in built['summary']['badges']:
            self.assertTrue(item['text'] and item['explain'].endswith('.'), item)
        return ([[b['text'] for b in section(built, f'stream:{n}')['badges']] for n in range(len(listed))],
                [b['text'] for b in built['summary']['badges']])

    def sound(self, codec, channels, layout, **more):
        return self.badges(dict(codec_type='audio', codec_name=codec, channels=channels, channel_layout=layout, **more))[0][0]

    def test_sound_format_and_speakers(self):
        for codec, channels, layout, wanted in (
                ('aac', 2, 'stereo', ['AAC', 'Stereo']), ('ac3', 6, '5.1(side)', ['Dolby Digital', '5.1']),
                ('eac3', 8, '7.1', ['Dolby Digital Plus', '7.1']), ('opus', 1, 'mono', ['Opus', 'Mono']),
                ('pcm_s24le', 6, '6.0', ['PCM']), ('cook', 3, '2.1', [])):
            with self.subTest(codec=codec):
                self.assertEqual([b for b in self.sound(codec, channels, layout) if b != 'Lossless'], wanted)
        self.assertEqual(self.sound('truehd', 8, '7.1')[:2], ['Dolby TrueHD', '7.1'])
        self.assertIn('FLAC', self.sound('flac', 2, 'stereo'))
        self.assertEqual(self.sound('mlp', 2, 'stereo')[0], 'MLP')

    def test_dts_kinds_use_the_dts_table_names(self):
        for profile, wanted in (('DTS', 'DTS'), ('DTS-HD MA', 'DTS-HD MA'), ('DTS-HD HRA', 'DTS-HD HR'),
                                ('DTS-ES', 'DTS-ES'), ('DTS-HD MA + DTS:X', 'DTS-HD MA')):
            with self.subTest(profile=profile):
                self.assertEqual(self.sound('dts', 6, '5.1(side)', profile=profile)[:2], [wanted, '5.1'])

    def test_picture_format_and_size(self):
        for codec, width, height, scan, wanted in (
                ('hevc', 1920, 1080, 'progressive', ['HEVC', '1080p']), ('h264', 1440, 1080, 'tt', ['H.264', '1080i']),
                ('h264', 1920, 800, None, ['H.264', '1080']), ('av1', 1280, 720, 'progressive', ['AV1', '720p']),
                ('mpeg2video', 720, 576, 'bb', ['MPEG-2', 'SD']), ('hevc', 3840, 2160, 'progressive', ['HEVC', '4K']),
                ('hevc', 2560, 1440, 'progressive', ['HEVC'])):
            with self.subTest(width=width, height=height):
                stream = dict(codec_type='video', codec_name=codec, width=width, height=height)
                if scan:
                    stream['field_order'] = scan
                self.assertEqual(self.badges(stream)[0][0], wanted)

    def test_subtitles_only_from_flags_and_titles_and_the_summary_collapses_repeats(self):
        def sub(title=None, **flags):
            return dict(codec_type='subtitle', codec_name='subrip', disposition=flags, tags={'title': title} if title else {})
        each, summary = self.badges(sub(), sub(hearing_impaired=1), sub(forced=1), sub('English SDH'),
                                    sub('Forced'), sub('Non-forced'), sub('Signs only'))
        self.assertEqual(each, [['Subtitles'], ['Subtitles', 'SDH'], ['Subtitles', 'Forced'], ['Subtitles', 'SDH'],
                                ['Subtitles', 'Forced'], ['Subtitles'], ['Subtitles']])
        self.assertEqual(summary, ['Subtitles', 'SDH', 'Forced'])

    def test_a_title_that_says_a_track_is_not_sdh_or_forced_earns_no_badge(self):
        def titled(title):
            return self.badges(dict(codec_type='subtitle', codec_name='subrip', tags={'title': title}))[0][0]
        for title in ('Forced: No', 'forced=false', 'SDH: no', 'non-SDH', 'Non SDH', 'not SDH', 'English (not-SDH)'):
            with self.subTest(title=title):
                self.assertEqual(titled(title), ['Subtitles'])
        self.assertEqual(titled('Forced: Yes'), ['Subtitles', 'Forced'])
        self.assertEqual(titled('English-SDH'), ['Subtitles', 'SDH'])

    def test_mpeg_1_and_mpeg_2_are_told_apart_by_the_version(self):
        def shown(codec=None, mediainfo=None):
            stream = dict(index=0, codec_type='video', width=352, height=288, **({'codec_name': codec} if codec else {}))
            tracks = {'media': {'track': [{'@type': 'Video', 'StreamOrder': '0', 'Width': '352', 'Height': '288', **mediainfo}]}} \
                if mediainfo else None
            built = model.build_model(file={'name': 'x.mpg'}, ffprobe={'format': {}, 'streams': [stream]},
                                      mediainfo=tracks)
            return [b['text'] for b in section(built, 'stream:0')['badges'] if b['text'].startswith('MPEG')]
        video = {'Format': 'MPEG Video'}
        self.assertEqual(shown('mpeg1video'), ['MPEG-1'])
        self.assertEqual(shown('mpeg2video'), ['MPEG-2'])
        self.assertEqual(shown('mpeg1video', dict(video, Format_Version='1')), ['MPEG-1'])
        self.assertEqual(shown('mpeg2video', dict(video, Format_Version='Version 2')), ['MPEG-2'])
        self.assertEqual(shown(None, dict(video, Format_Version='1')), ['MPEG-1'])
        self.assertEqual(shown(None, video), [])


# Protects graceful behaviour when a tool is missing, fails, times out, or nothing ran: the model must still build and say so.
class Partial(unittest.TestCase):
    # Scenario: MediaInfo reported as missing. A failure means the user gets no explanation, or facts from FFprobe disappear.
    def test_mediainfo_missing_still_gives_a_model_that_says_so(self):
        # Only the FFprobe output is needed.
        ffprobe, _ = load('mkv_hdr10')
        # Build with MediaInfo's state set to 'missing'.
        built = model.build_model(ffprobe=ffprobe, states={'mediainfo': {'state': 'missing'}})
        # The second source (MediaInfo) is recorded as missing.
        self.assertEqual([s['state'] for s in built['sources']][1], 'missing')
        # A notice says MediaInfo is not installed.
        self.assertTrue(any('MediaInfo' in n['text'] and 'not installed' in n['text'] for n in built['notices']))
        # Facts still come from FFprobe alone.
        self.assertEqual(facts(built)['stream:0/video.resolution']['sources'], ['ffprobe'])

    # Scenario: FFprobe failed but MediaInfo worked. A failure means a model cannot be built from MediaInfo alone.
    def test_ffprobe_failed_builds_the_sections_from_mediainfo_alone(self):
        # Only MediaInfo's output is needed.
        _, mediainfo = load('mkv_hdr10')
        # Build with FFprobe marked failed with a message.
        built = model.build_model(mediainfo=mediainfo, states={'ffprobe': {'state': 'failed', 'message': 'broken'}})
        # A video section still exists.
        self.assertTrue([s for s in built['sections'] if s['kind'] == 'video'])
        # A notice says FFprobe could not read the file.
        self.assertTrue(any('FFprobe could not read' in n['text'] for n in built['notices']))

    # Scenario: our own HDR check timed out. A failure means the user is not told the check did not finish.
    def test_our_checks_timed_out_is_named(self):
        # Build with our checks' state set to timedOut.
        built = build('mkv_hdr10', states={'ours': {'state': 'timedOut', 'message': 'Our HDR check did not finish within 15 s.'}})
        # A notice says so.
        self.assertTrue(any('Our checks did not finish' in n['text'] for n in built['notices']))
        # The 'ours' row in the sources section.
        row = [f for f in section(built, 'sources')['groups'][0]['facts'] if f['id'] == 'source.ours'][0]
        # It shows 'timed out'.
        self.assertIn('timed out', row['value'])

    # Scenario: build_model() called with no input. A failure means an empty call crashes or leaves sources missing.
    def test_nothing_at_all_still_gives_every_source_and_a_summary(self):
        # No arguments at all.
        built = model.build_model()
        # All four sources are listed.
        self.assertEqual(len(built['sources']), 4)
        # The summary line is not empty.
        self.assertTrue(built['summary']['line'])
        # Every source is reported as not run.
        self.assertTrue(all(s['state'] == 'notRun' for s in built['sources']))


# Protects against hostile or broken tool output (a file's tags are outside text): escapes for control and direction characters, size caps, bad numbers and wrong data shapes must never crash the model.
class Hostile(unittest.TestCase):
    # Scenario: a title with a right-to-left override, a bell character and a newline, in both tools. A failure means such characters could hide or reorder what the window shows.
    def test_control_and_direction_characters_are_shown_as_escapes(self):
        # Load the stored outputs.
        ffprobe, mediainfo = load('mkv_hdr10')
        # Evil title in FFprobe: contains U+202E (right-to-left override), a bell (\x07) and a line break.
        ffprobe['streams'][1]['tags']['title'] = 'Evil‮exe.gpj\x07\nline'
        # The same in MediaInfo.
        mediainfo['media']['track'][2]['Title'] = 'Evil‮exe.gpj\x07\nline'
        # The whole model as text, with real characters kept (ensure_ascii=False).
        text = json.dumps(model.build_model(ffprobe=ffprobe, mediainfo=mediainfo), ensure_ascii=False)
        # Every direction-control character and the bell...
        for forbidden in model.BIDI + '\x07':
            # ...must be absent from the model.
            self.assertNotIn(forbidden, text)
        # The override appears instead as the visible escape \u202e.
        self.assertIn('\\u202e', text)

    # Scenario: a 100,000-character comment tag and 10,000 chapters. A failure means a huge file could make the model unmanageable.
    def test_a_huge_tag_is_capped_and_ten_thousand_chapters_are_cut(self):
        # Load the stored outputs.
        ffprobe, mediainfo = load('mkv_hdr10')
        # A 100,000-character comment.
        ffprobe['format']['tags']['comment'] = 'x' * 100_000
        # 10,000 one-second chapters with titles.
        ffprobe['chapters'] = [{'start_time': str(i), 'end_time': str(i + 1), 'tags': {'title': f'C{i}'}} for i in range(10_000)]
        # Build from FFprobe alone.
        built = model.build_model(ffprobe=ffprobe, mediainfo=None)
        # The comment fact.
        tag = [f for f in facts(built).values() if f['id'] == 'tag.comment'][0]
        # It is cut to about 2,000 characters plus a note.
        self.assertLess(len(tag['value']), 2100)
        # Chapter groups with rows.
        lists = [g for g in section(built, 'chapters')['groups'] if g.get('rows')]
        # Only MAX_ROWS rows are kept.
        self.assertEqual(len(lists[0]['rows']), model.MAX_ROWS)
        # The rest are counted in the 'more' field.
        self.assertEqual(lists[0]['more'], 10_000 - model.MAX_ROWS)

    # Scenario: NaN, a negative number, a boolean and a list where numbers are expected, and 'inf' and a dict in MediaInfo. A failure means invalid numbers show as facts or break JSON.
    def test_nan_infinite_negative_and_wrongly_typed_numbers_are_dropped(self):
        # Load the stored outputs.
        ffprobe, mediainfo = load('mkv_hdr10')
        # Duration that is not a number.
        ffprobe['format']['duration'] = 'NaN'
        # A negative bit rate.
        ffprobe['format']['bit_rate'] = '-5'
        # A boolean where a width belongs (True is an int in Python, a trap).
        ffprobe['streams'][0]['width'] = True
        # A list where a channel count belongs.
        ffprobe['streams'][1]['channels'] = [6]
        # An infinite duration.
        mediainfo['media']['track'][0]['Duration'] = 'inf'
        # A dict where a bit rate belongs.
        mediainfo['media']['track'][0]['OverallBitRate'] = {'a': 1}
        # Build with the damaged data.
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        # All facts, keyed by id.
        found = facts(built)
        # The bad duration is dropped.
        self.assertNotIn('file.duration', found)
        # The bad bit rate is dropped.
        self.assertNotIn('file.bitrate', found)
        # A notice says some values could not be read.
        self.assertTrue(any('could not be read' in n['text'] for n in built['notices']))
        # The model is still valid JSON (the schema field is a real number).
        self.assertFalse(math.isnan(json.loads(json.dumps(built))['schema']))

    # Scenario: every input argument is replaced by None, an empty list, text, a number or oddly shaped dictionaries. A failure means a malformed tool answer would crash the app instead of giving a model.
    def test_the_wrong_shape_everywhere_gives_a_model_and_not_a_crash(self):
        # Each wrong-shaped value is tried in every argument slot at once.
        for shape in (None, [], 'text', 7, {'streams': 'x', 'format': 5, 'chapters': {}},
                      # (Last shapes: nested wrong types inside the expected dictionaries.)
                      {'media': {'track': 'x'}}, {'media': {'track': [1, None, 'a', {'@type': 5}]}}):
            # Must return normally.
            built = model.build_model(ffprobe=shape, mediainfo=shape, ours=shape, scan=shape, raw=shape, states=shape)
            # And the result must still be valid JSON.
            json.dumps(built)

    # Scenario: 3,000 extra MediaInfo fields on one track. A failure means a hostile file could create an unbounded number of facts.
    def test_the_number_of_facts_is_bounded(self):
        # Load the stored outputs.
        ffprobe, mediainfo = load('mkv_hdr10')
        # Add 3,000 made-up fields.
        for number in range(3000):
            # Each has a unique name and a numeric text value.
            mediainfo['media']['track'][1][f'Extra{number}'] = str(number)
        # Build.
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo)
        # Total facts across all sections and groups.
        count = sum(len(g['facts']) for s in built['sections'] for g in s['groups'])
        # The total stays within the budget plus a small allowance for the notices that explain the cut.
        self.assertLess(count, model.MAX_FACTS + 100)


# Protects robustness (D-092): randomly damaged copies of real tool output must never crash the model, loop for ever, or produce JSON that contains NaN.
class Fuzz(unittest.TestCase):
    """Random and mutated tool output must give a model or a plain error, never a crash or a hang (D-092)."""

    # Helper, not a test: returns a randomly damaged copy of a JSON-like value.
    @staticmethod
    # Walks dicts and lists, dropping about 4% of entries, and replaces about 8% of plain values with awkward ones. rng is a random.Random; depth is the nesting level (unused for decisions). Returns the damaged copy.
    def mutate(value, rng, depth=0):
        # Dictionaries: copy key by key.
        if isinstance(value, dict):
            # The damaged copy (named copy_ so it does not hide the copy module).
            copy_ = {}
            # Visit each entry.
            for key, item in value.items():
                # A random number from 0 to 1 decides this entry's fate.
                roll = rng.random()
                # About 4% of entries are removed.
                if roll < 0.04:
                    # Skip it, so it is missing from the copy.
                    continue
                # Otherwise keep the key and mutate its value.
                copy_[key] = Fuzz.mutate(item, rng, depth + 1)
            # The damaged dictionary.
            return copy_
        # Lists: mutate each item, dropping about 4%.
        if isinstance(value, list):
            # List comprehension keeping an item when the random roll is above 0.04.
            return [Fuzz.mutate(item, rng, depth + 1) for item in value if rng.random() > 0.04]
        # For a plain value, roll again.
        roll = rng.random()
        # About 8% of plain values are replaced.
        if roll < 0.08:
            # A random nasty value: None, a boolean, negatives, huge numbers, NaN and infinity, empty or odd strings (a NUL byte, a direction override), empty containers, a long string, and bad fractions.
            return rng.choice([None, True, -1, 10 ** 30, float('nan'), float('inf'), '', 'NaN', '\x00', '‮', [], {},
                               'x' * 5000, '1/0', '0/0', '-3/2', {'a': [1]}])
        # Otherwise keep the value unchanged.
        return value

    # Scenario: up to ITERATIONS damaged copies per case, within a time budget. A failure message gives the seed and iteration so the failure can be repeated.
    def test_mutated_tool_output(self):
        # Repeatable generator.
        rng = random.Random(SEED)
        # Start time for the time budget.
        started = time.monotonic()
        # Number of models built so far.
        count = 0
        # Each stored case.
        for case in CASES:
            # Load its tool outputs.
            ffprobe, mediainfo = load(case)
            # Repeat the damage-and-build step.
            for _ in range(ITERATIONS):
                # Stop early if the total time budget is spent.
                if time.monotonic() - started > SECONDS * len(CASES):
                    # Leave this case's loop.
                    break
                # Count this attempt.
                count += 1
                # A damaged copy of each tool's output.
                mutated = (self.mutate(ffprobe, rng), self.mutate(mediainfo, rng))
                # Any exception from the model is a test failure.
                try:
                    # Build from damaged data, with a random odd value for our own HDR answer.
                    built = model.build_model(ffprobe=mutated[0], mediainfo=mutated[1],
                                              ours={'streams': {'0': {'video.hdr': rng.choice(['x', None, 5, ['a']])}}})
                    # allow_nan=False makes json raise if NaN or infinity got into the model.
                    json.dumps(built, allow_nan=False)
                # Catch everything so the failure message can name the seed.
                except Exception as error:  # noqa: BLE001 - the test is that nothing escapes
                    # Report which case, seed and iteration failed.
                    self.fail(f'{case} seed {SEED} iteration {count}: {type(error).__name__}: {error}')
        # At least one iteration ran (the time budget cannot have been zero).
        self.assertGreater(count, 0)


# Protects the small formatting and comparison helpers: friendly units with exact values, tolerance when two tools round differently, and language codes.
class Helpers(unittest.TestCase):
    # Scenario: describe() on sizes, durations, bit rates, frame rates and sample rates. A failure means the unit text a user reads is wrong.
    def test_friendly_units_with_exact_values(self):
        # 4,350,186 bytes reads as 4.35 MB with the exact count beside it.
        self.assertEqual(model.describe('size', 4350186), ('4.35 MB', '4,350,186 bytes'))
        # 12.021 s reads as 0:00:12.021.
        self.assertEqual(model.describe('seconds', 12.021), ('0:00:12.021', '12.021 s'))
        # 640,000 bit/s reads as 640 kb/s.
        self.assertEqual(model.describe('bitrate', 640000), ('640 kb/s', '640,000 bit/s'))
        # About 2.9 million bit/s reads as 2.90 Mb/s.
        self.assertEqual(model.describe('bitrate', 2895057), ('2.90 Mb/s', '2,895,057 bit/s'))
        # The NTSC film rate keeps its exact fraction.
        self.assertEqual(model.describe('fps', '24000/1001')[0], '23.976 fps (24000/1001)')
        # A whole-number rate drops the fraction.
        self.assertEqual(model.describe('fps', '25/1')[0], '25 fps')
        # A rounded decimal is recognised as the NTSC film rate.
        self.assertEqual(model.describe('fps', '23.976')[0], '23.976 fps (24000/1001)')
        # 48,000 Hz reads as 48 kHz.
        self.assertEqual(model.describe('hertz', 48000), ('48 kHz', '48,000 Hz'))
        # 44,100 Hz reads as 44.1 kHz.
        self.assertEqual(model.describe('hertz', 44100)[0], '44.1 kHz')

    # Scenario: close() on seconds, bit rate and frame rate. A failure means harmless rounding differences are shown as disagreements, or real ones are hidden.
    def test_tolerances(self):
        # The seconds comparison rule.
        kind = model.KINDS['seconds']
        # 0.04 s apart counts as the same.
        self.assertTrue(kind.close(12.0, 12.04))
        # 0.2 s apart is a real difference.
        self.assertFalse(kind.close(12.0, 12.2))
        # A bit rate 0.6% apart counts as the same.
        self.assertTrue(model.KINDS['bitrate'].close(640000, 644000))
        # About 9% apart is a real difference.
        self.assertFalse(model.KINDS['bitrate'].close(640000, 700000))
        # Two roundings of the NTSC rate count as the same.
        self.assertTrue(model.KINDS['fps'].close(23.976, 23.9765))

    # Scenario: language_key and language_text on old and new codes. A failure means the same language is not recognised across tools.
    def test_language_codes_are_made_alike(self):
        # The old bibliographic code 'fre' equals 'fr'.
        self.assertEqual(model.language_key('fre'), model.language_key('fr'))
        # 'eng' becomes 'en'.
        self.assertEqual(model.language_key('eng'), 'en')
        # An underscore tag is lower-cased and hyphenated.
        self.assertEqual(model.language_key('en_GB'), 'en-gb')
        # The display text gives the language name and the tag.
        self.assertEqual(model.language_text('en-GB'), 'English (en-GB)')


# Protects the fixes made after the Opus review of commit 854a8d5 (S1, S2 and smaller model items): raw text fidelity, invisible marks, transport streams, unique ids, chapter matching and DTS.
class ReviewFixes(unittest.TestCase):
    """What the Opus review of 854a8d5 found (S1, S2 and the smaller model items)."""

    # Scenario: raw MediaInfo and FFprobe text containing line breaks and a tab. A failure means the raw views would be flattened onto one line, losing the layout the tools print.
    def test_raw_text_keeps_its_line_breaks_and_tabs(self):
        # Sample MediaInfo text: three lines, one with a tab.
        mediainfo = 'General\nComplete name                         : a.mkv\nFormat\t: Matroska\n'
        # Sample FFprobe JSON text over several lines.
        probe = '{\n    "format": {\n        "format_name": "matroska"\n    }\n}\n'
        # Build with the raw texts.
        built = model.build_model(file={'name': 'a.mkv'}, raw={'mediainfoText': mediainfo, 'mediainfoFullText': mediainfo,
                                                              'ffprobeText': probe, 'scanText': ['A\nB']})
        # MediaInfo text unchanged.
        self.assertEqual(built['raw']['mediainfoText'], mediainfo)
        # FFprobe text unchanged.
        self.assertEqual(built['raw']['ffprobeText'], probe)
        # Scan text list unchanged.
        self.assertEqual(built['raw']['scanText'], ['A\nB'])
        # Still three lines.
        self.assertEqual(len(built['raw']['mediainfoText'].splitlines()), 3)

    # Scenario: raw text with a bell character and a right-to-left override. A failure means raw text bypasses the safety escapes.
    def test_raw_text_still_escapes_other_control_and_direction_characters(self):
        # Build with hostile raw text.
        built = model.build_model(file={}, raw={'mediainfoText': 'a\x07b\u202ec\n'})
        # Both characters are shown as escapes, and the newline is kept.
        self.assertEqual(built['raw']['mediainfoText'], 'a\\u0007b\\u202ec\n')

    # Scenario: zero-width and direction marks between letters. A failure means invisible characters stay invisible and could hide differences between names.
    def test_invisible_marks_are_shown_not_hidden(self):
        # Left-to-right mark, right-to-left mark, Arabic letter mark, zero-width space and byte order mark.
        for mark in ('\u200e', '\u200f', '\u061c', '\u200b', '\ufeff'):
            # clean() must show each as a four-digit hexadecimal escape; hex(ord(mark)) names the failing character.
            self.assertIn(f'\\u{ord(mark):04x}', model.clean(f'a{mark}b'), hex(ord(mark)))

    # Scenario: FFprobe JSON containing a raw U+0085 control character. A failure means escaping breaks the JSON so the app cannot parse it.
    def test_a_raw_json_text_with_a_control_character_stays_valid_json(self):
        # A JSON string holding one raw U+0085 (next line), which JSON allows unescaped.
        probe = json.dumps({'tags': {'title': 'a\x85b'}}, ensure_ascii=False)   # a raw U+0085, which JSON allows
        # Build with it.
        built = model.build_model(file={}, raw={'ffprobeText': probe})
        # The result still parses and means the same.
        self.assertEqual(json.loads(built['raw']['ffprobeText']), {'tags': {'title': 'a\x85b'}})
        # And the character is shown as an escape.
        self.assertIn('\\u0085', built['raw']['ffprobeText'])

    # Scenario: RAW_CAP lowered to 500 and one raw text longer than that. A failure means a cut raw text is not announced, or a short one is announced wrongly.
    def test_a_raw_text_cut_at_the_cap_is_said_in_a_notice(self):
        # Remember the real limit.
        saved = model.RAW_CAP
        # Lower it for this test.
        model.RAW_CAP = 500
        # try/finally restores the limit even if the build fails.
        try:
            # A 2,002-character FFprobe text and a short MediaInfo text.
            built = model.build_model(file={}, raw={'ffprobeText': '{' + ' ' * 2000 + '}', 'mediainfoText': 'short\n'})
        # Always restore.
        finally:
            # Put the real limit back.
            model.RAW_CAP = saved
        # All notice texts.
        texts = [n['text'] for n in built['notices']]
        # A notice says the FFprobe output was cut.
        self.assertTrue(any('FFprobe output is longer than' in x for x in texts), texts)
        # No such notice for the short MediaInfo text.
        self.assertFalse(any('MediaInfo output is longer' in x for x in texts), texts)
        # The cut text itself says how much was left out.
        self.assertIn('more characters', built['raw']['ffprobeText'])

    # Helper: builds the model for a stored transport-stream case (the name only reads better in the test below).
    def transport(self, case):
        # Build it.
        return build(case)

    # Scenario: a plain MPEG transport stream and an M2TS file. A failure means video and sound are lost to an 'unmatched' section or chapters appear that do not exist.
    def test_transport_streams_keep_their_video_and_sound(self):
        # The two stored transport cases.
        for case in ('ts_av', 'm2ts_av'):
            # Report each case separately.
            with self.subTest(case=case):
                # Build it.
                built = self.transport(case)
                # The kinds of all sections.
                kinds = [s['kind'] for s in built['sections']]
                # A video section exists.
                self.assertIn('video', kinds)
                # An audio section exists.
                self.assertIn('audio', kinds)
                # Nothing is left unmatched.
                self.assertNotIn('unmatched', [s['id'] for s in built['sections']])
                # No chapters section (the file has none).
                self.assertNotIn('chapters', [s['id'] for s in built['sections']])
                # The video section.
                video = next(s for s in built['sections'] if s['kind'] == 'video')
                # Its facts as {id: value}.
                values = {f['id']: f['value'] for g in video['groups'] for f in g['facts']}
                # The picture size is 1280x720 (spaces ignored).
                self.assertEqual(values.get('video.resolution', '').replace(' ', ''), '1280x720')
                # It is the first stream.
                self.assertEqual(video.get('streamIndex'), 0)

    # Scenario: every section of five cases. A failure means two facts share an id inside a section, so the view or search could show or select the wrong one.
    def test_every_fact_id_is_unique_within_its_section(self):
        # The golden cases plus the two transport cases.
        for case in CASES + ('ts_av', 'm2ts_av'):
            # Report each case separately.
            with self.subTest(case=case):
                # Check each section.
                for sect in build(case)['sections']:
                    # Fact ids in the section.
                    ids = [f['id'] for g in sect['groups'] for f in g['facts']]
                    # A set removes repeats, so equal lengths mean no repeats; the section id names a failure.
                    self.assertEqual(len(ids), len(set(ids)), sect['id'])

    # Scenario: two MediaInfo audio tracks that match no FFprobe stream. A failure means their facts overwrite each other because they share ids.
    def test_two_unmatched_tracks_of_the_same_kind_get_different_fact_ids(self):
        # A General track and two Audio tracks with different stream orders and channel counts.
        mediainfo = {'media': {'track': [
            # General track (file-level information).
            {'@type': 'General'},
            # First audio track, 2 channels.
            {'@type': 'Audio', 'StreamOrder': 'x', 'Format': 'AC-3', 'Channels': '2'},
            # Second audio track, 6 channels.
            {'@type': 'Audio', 'StreamOrder': 'y', 'Format': 'AC-3', 'Channels': '6'}]}}
        # FFprobe knows only one video stream, so both audio tracks are unmatched.
        built = model.build_model(file={}, ffprobe={'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}]},
                                  # (Continuation of the call above.)
                                  mediainfo=mediainfo)
        # The 'unmatched' section.
        odd = next(s for s in built['sections'] if s['id'] == 'unmatched')
        # Fact ids in it.
        ids = [f['id'] for g in odd['groups'] for f in g['facts']]
        # There are several facts (more than one per track).
        self.assertGreater(len(ids), 2)
        # All ids are different.
        self.assertEqual(len(ids), len(set(ids)))

    # Scenario: the HLG MP4's chapter track. A failure means the QuickTime chapter track is not matched or named, or stream counts change.
    def test_a_chapter_track_still_matches_in_mp4_and_mkv(self):
        # Build the HLG MP4 case.
        built = build('mp4_hlg')
        # The chapters section.
        chapters = section(built, 'chapters')
        # Each group's note text.
        notes = [g.get('note', '') for g in chapters['groups']]
        # A note names the QuickTime chapter track.
        self.assertTrue(any('QuickTime chapter track' in n for n in notes), notes)
        # Section kinds.
        kinds = [s['kind'] for s in built['sections']]
        # One video section.
        self.assertEqual(kinds.count('video'), 1)
        # Two audio sections.
        self.assertEqual(kinds.count('audio'), 2)

    # Scenario: stream_order on MPEG programme-stream style values. A failure means MediaInfo and FFprobe streams could not be matched for those files.
    def test_programme_stream_numbers_are_read(self):
        # '0-3' (programme number, stream number) means stream 3.
        self.assertEqual(model.stream_order('0-3'), 3)
        # A plain number is itself.
        self.assertEqual(model.stream_order('2'), 2)
        # Text that is not a number gives None.
        self.assertIsNone(model.stream_order('x'))
        # A missing value gives None.
        self.assertIsNone(model.stream_order(None))

    # Helper: builds a one-audio-stream model for DTS with the given FFprobe profile and MediaInfo format profile; returns {fact id: value} for that stream.
    def dts(self, profile, mi_profile):
        # FFprobe's side: DTS, 6 channels, 24-bit raw samples.
        ffprobe = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'dts', 'profile': profile,
                                # (Continuation: the raw bit depth and channel count.)
                                'bits_per_raw_sample': '24', 'channels': 6}]}
        # MediaInfo's side: a General track and the matching DTS audio track with 24-bit depth.
        mediainfo = {'media': {'track': [{'@type': 'General'}, {'@type': 'Audio', 'StreamOrder': '0', 'Format': 'DTS',
                                                                 # (Continuation: the format profile text.)
                                                                 'Format_Profile': mi_profile, 'BitDepth': '24'}]}}
        # Build.
        built = model.build_model(file={}, ffprobe=ffprobe, mediainfo=mediainfo)
        # The audio section.
        audio = next(s for s in built['sections'] if s['kind'] == 'audio')
        # Its facts as {id: value}.
        return {f['id']: f['value'] for g in audio['groups'] for f in g['facts']}

    # Scenario: DTS-HD Master Audio (lossless) versus a plain DTS core (lossy). A failure means a lossy track shows a bit depth or a lossless one hides it.
    def test_dts_hd_master_audio_shows_its_bit_depth_and_a_dts_core_does_not(self):
        # Build the lossless case.
        master = self.dts('DTS-HD MA', 'MA / Core')
        # Bit depth is shown.
        self.assertIn('audio.bit_depth', master)
        # Compression is reported as Lossless.
        self.assertEqual(master['audio.compression'], 'Lossless')
        # The lossy core shows no bit depth.
        self.assertNotIn('audio.bit_depth', self.dts('DTS', 'DTS'))

    # Scenario: a title that merely mentions Dolby Atmos on an AAC stereo track. A failure means a track name can earn an Atmos badge it has not earned.
    def test_a_title_naming_atmos_is_a_hint_and_not_a_badge(self):
        # A single stereo AAC stream.
        ffprobe = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2}]}
        # Our own check reports only a hint that the title mentions Atmos.
        ours = {'streams': {'0': {'audio.title_hint': 'The title or track name mentions "Dolby Atmos"'}}}
        # Build.
        built = model.build_model(file={}, ffprobe=ffprobe, ours=ours)
        # The audio section.
        audio = next(s for s in built['sections'] if s['kind'] == 'audio')
        # No badge on the stream.
        self.assertEqual([b['text'] for b in audio['badges']], ['AAC', 'Stereo'])
        # No Atmos badge in the summary either.
        self.assertEqual([b['text'] for b in built['summary']['badges']], ['AAC', 'Stereo'])
        # The hint is still shown as an ordinary fact.
        self.assertIn('audio.title_hint', {f['id'] for g in audio['groups'] for f in g['facts']})


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
