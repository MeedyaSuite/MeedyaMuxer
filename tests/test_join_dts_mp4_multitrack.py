# Tests for DTS in MP4 and MOV joins that have other sound tracks. The DTS is made exactly as long as a kept Dolby or DTS track of the
# clip, so it lines up at the end of the join; DTS is only refused where another sound track would still end a few ms apart from it
# (converted to a format other than DTS or AAC, or kept as PCM, MP2, MP3 or similar). Made-up probe dicts for the offer and the plan,
# plus real clips joined into MP4 and MOV and measured. A refused job is shown to stop before any conversion and write nothing.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""DTS in an MP4/MOV join with several sound tracks: offered beside kept Dolby/DTS/AAC, refused early otherwise, in step when made."""
import array
import io
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker
import test_join_per_track as per_track
from test_join_dts_target import file_start, probe_times
from test_join_per_track import AC3, DTS, PLAIN, check, movie, track

REASON = 'In an MP4 or MOV join, DTS can only sit beside Dolby Digital, Dolby Digital Plus, DTS or AAC tracks kept as they are.'
# The same sentence as it reads after 'audio differs, and' in a line.
REASON_MID = REASON[0].lower() + REASON[1:]


def references(result):
    """The whole-join answers offered."""
    return [option['reference'] for option in result['options']]


def german(codec, **extra):
    """A third, stereo German track in the given format (the same in both clips, so it is kept)."""
    return track(codec, 3, 'deu', layout='stereo', channels=2, **extra)


def pair(third=None):
    """Clip 1 holds Dolby Digital English and French sound; clip 2 holds DTS (so DTS is the answer that would convert clip 1).
    `third` is an optional kept sound track (a track dict builder result) added to both clips."""
    first = [track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3)]
    second = [track('dts', 1, 'eng', **DTS), track('dts', 2, 'fra', **DTS)]
    if third is not None:
        first.append(third)
        second.append(dict(third))
    return movie(*first), movie(*second)


class OfferTests(unittest.TestCase):
    """The check stage."""

    def test_all_converted_is_offered_in_mp4_and_mov(self):
        for container in ('.mp4', '.mov'):
            first, second = pair()
            result = check(first, second, container=container)
            self.assertIn(1, references(result), container)
            self.assertFalse(any(REASON_MID in line for line in result['differences']), result['differences'])

    def test_dts_beside_a_kept_dolby_track_is_offered_whole_and_per_track(self):
        for container in ('.mp4', '.mov'):
            first, second = pair(german('ac3', **AC3))
            result = check(first, second, container=container)
            self.assertIn(1, references(result), container)
            for menu in result['tracks']:
                self.assertIn(1, [option['reference'] for option in menu['options']], (container, menu['output']))

    def test_dts_beside_kept_enhanced_dolby_aac_and_dts_is_offered(self):
        for third in (german('eac3', bit_rate='384000'), german('aac', profile='LC', bit_rate='128000', channel_layout='stereo'),
                      german('dts', **DTS)):
            first, second = pair(third)
            self.assertIn(1, references(check(first, second, container='.mp4')), third['codec_name'])

    def test_dts_beside_a_kept_pcm_track_is_not_offered_and_says_why(self):
        for container in ('.mp4', '.mov'):
            first, second = pair(german('pcm_s16le', bits_per_sample=16))
            result = check(first, second, container=container)
            self.assertNotIn(1, references(result), container)
            self.assertTrue(any(REASON_MID in line and line.startswith('Not offered:') for line in result['differences']), result['differences'])
            for menu in result['tracks']:
                self.assertNotIn(1, [option['reference'] for option in menu['options']])
                self.assertTrue(any(REASON_MID in line for line in menu['notOffered']), menu['notOffered'])

    def test_mkv_with_a_kept_pcm_track_still_offers_dts(self):
        first, second = pair(german('pcm_s16le', bits_per_sample=16))
        self.assertIn(1, references(check(first, second, container='.mkv')))

    def test_mp4_with_one_sound_track_still_offers_dts(self):
        first = movie(track('ac3', 1, 'eng', **AC3))
        second = movie(track('dts', 1, 'eng', **DTS))
        for container in ('.mp4', '.mov'):
            self.assertIn(1, references(check(first, second, container=container)), container)

    def test_the_reason_function(self):
        self.assertIsNone(worker.join_dts_mp4_reason([('pcm_s16le', False)], '.mkv'))
        self.assertIsNone(worker.join_dts_mp4_reason([], '.mp4'))
        for codec in ('ac3', 'eac3', 'dts', 'aac'):
            self.assertIsNone(worker.join_dts_mp4_reason([(codec, False)], '.mov'), codec)
        for codec in ('dts', 'aac'):
            self.assertIsNone(worker.join_dts_mp4_reason([(codec, True)], '.mp4'), codec)
        for others in ([('pcm_s16le', False)], [('mp3', False)], [('ac3', True)], [('flac', True)], [('aac', False), ('mp2', False)]):
            self.assertEqual(worker.join_dts_mp4_reason(others, '.mp4'), REASON, others)
        self.assertEqual(worker.join_dts_mp4_reason([('pcm_s16le', False)], '.m4v'), REASON)


class PlanTests(unittest.TestCase):
    """The run stage's planning."""

    def test_the_per_track_plan_accepts_dts_in_mp4_beside_a_kept_dolby_track(self):
        first, second = pair(german('ac3', **AC3))
        paths = [Path('a.mp4'), Path('b.mp4')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            plans, blocked = worker.plan_join_tracks(paths, [first, second], paths, {2: 1, 3: 1}, 'keep', '.mp4')
        self.assertEqual(blocked, [])
        self.assertEqual([[t['index'] for t, _ in plan] for plan in plans], [[1, 2], []])

    def test_the_per_track_plan_refuses_dts_in_mp4_beside_a_kept_pcm_track(self):
        first, second = pair(german('pcm_s16le', bits_per_sample=16))
        paths = [Path('a.mp4'), Path('b.mp4')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            for answers in ({2: 1, 3: 1}, {2: 1, 3: 0}):
                _, blocked = worker.plan_join_tracks(paths, [first, second], paths, answers, 'keep', '.mp4')
                self.assertTrue(any(REASON_MID in line for line in blocked), (answers, blocked))

    def test_dts_and_a_dolby_conversion_in_the_same_clip_are_refused_by_the_combined_plan(self):
        # English becomes DTS (clip 2) and French becomes Dolby Digital (clip 1) in clip 3, with only AAC kept: the two
        # conversions end 22 ms apart (measured), and each answer alone looks fine, so only the combined plan can refuse.
        eng_french = lambda a, b: movie(track(a, 1, 'eng', **(DTS if a == 'dts' else AC3)), track(b, 2, 'fra', **(DTS if b == 'dts' else AC3)),
                                        german('aac', profile='LC', bit_rate='128000', channel_layout='stereo'))
        clips = [eng_french('ac3', 'ac3'), eng_french('dts', 'dts'), eng_french('aac', 'aac')]
        clips[2] = movie(track('aac', 1, 'eng', channel_layout='5.1', profile='LC', bit_rate='448000'),
                         track('aac', 2, 'fra', channel_layout='5.1', profile='LC', bit_rate='448000'),
                         german('aac', profile='LC', bit_rate='128000', channel_layout='stereo'))
        paths = [Path(f'{n}.mp4') for n in 'abc']
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            _, blocked = worker.plan_join_tracks(paths, clips, paths, {2: 1, 3: 0}, 'keep', '.mp4')
        self.assertTrue(any(REASON_MID in line and line.startswith('c.mp4') for line in blocked), blocked)

    def test_the_whole_join_plan_refuses_dts_in_mp4_beside_a_kept_pcm_track(self):
        first, second = pair(german('pcm_s16le', bits_per_sample=16))
        paths = [Path('a.mp4'), Path('b.mp4')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            _, lines = worker.compare_join_clip(paths[0], first, second, 'keep', paths[1], '.mp4')
        self.assertTrue(any(REASON_MID in line for line in lines), lines)

    def test_mkv_plan_is_not_refused_for_this_reason(self):
        first, second = pair(german('pcm_s16le', bits_per_sample=16))
        paths = [Path('a.mkv'), Path('b.mkv')]
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            _, lines = worker.compare_join_clip(paths[0], first, second, 'keep', paths[1], '.mkv')
        self.assertFalse(any(REASON_MID in line for line in lines), lines)


class OrderTests(unittest.TestCase):
    """The per-track menus judge only what they know, so the order of the tracks does not decide what is offered, and what Return
    approves is always a combination the run accepts."""

    def plan(self, clips, answers, extension):
        """The run's combined plan: its blocking lines."""
        paths = [Path(f'{n}{extension}') for n in 'ab']
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            return worker.plan_join_tracks(paths, clips, paths, answers, 'keep', extension)[1]

    def test_recommended_answers_are_a_combination_the_run_accepts(self):
        # Clip 1: AC-3 English and French. Clip 2 (the longest): E-AC-3 English and DTS French. Each menu alone recommends clip 2's
        # format; together E-AC-3 conversion beside the DTS is refused, so the DTS recommendation is moved.
        first = movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3))
        second = movie(track('eac3', 1, 'eng', bit_rate='640000'), track('dts', 2, 'fra', **DTS))
        result = check(first, second, container='.mp4')
        recommended = {menu['output']: next(o['reference'] for o in menu['options'] if o['recommended']) for menu in result['tracks']}
        # Every menu still has one recommendation, and the first option is the recommended one.
        for menu in result['tracks']:
            self.assertEqual(sum(o['recommended'] for o in menu['options']), 1, menu['output'])
            self.assertTrue(menu['options'][0]['recommended'], menu['output'])
        self.assertEqual(self.plan([first, second], recommended, '.mp4'), [])

    def test_pcm_to_dts_in_mov_is_offered_for_every_track(self):
        # Clip 1 is PCM English and French, clip 2 (the longest) DTS English and French: converting both is accepted, so both
        # menus offer DTS (the earlier track's menu used to count the later one as kept PCM).
        first = movie(track('pcm_s16le', 1, 'eng', bits_per_sample=16), track('pcm_s16le', 2, 'fra', bits_per_sample=16))
        second = movie(track('dts', 1, 'eng', **DTS), track('dts', 2, 'fra', **DTS))
        result = check(first, second, container='.mov')
        for menu in result['tracks']:
            self.assertIn(1, [o['reference'] for o in menu['options']], (menu['output'], menu['notOffered']))
        self.assertEqual(self.plan([first, second], {2: 1, 3: 1}, '.mov'), [])

    def test_join_dts_peers_leaves_out_tracks_claimed_without_being_judged(self):
        tracks = [{'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'}, {'index': 2, 'codec_type': 'audio', 'codec_name': 'ac3'}]
        # Track 2 was claimed by the menu without being judged: not counted as kept.
        self.assertEqual(worker.join_dts_peers(tracks, tracks[0], {1, 2}, [], [], {1}, {2}), [])
        # Claimed and matched exactly: kept as it is.
        self.assertEqual(worker.join_dts_peers(tracks, tracks[0], {1, 2}, [], [], {1}), [('ac3', False)])


class WordingTests(unittest.TestCase):
    """Small wording rules."""

    def test_the_reason_after_and_starts_in_lower_case_but_keeps_abbreviations(self):
        self.assertEqual(worker.join_lower_first('In an MP4 join.'), 'in an MP4 join.')
        self.assertEqual(worker.join_lower_first('DTS cannot be made.'), 'DTS cannot be made.')

    def test_the_dolby_settings_refusal_is_worded_for_each_direction(self):
        # Only the clip states a dialogue level: it would be lost.
        lost = worker.join_refusal_text('dialnorm', {'dialnorm': -27}, {}, 'ac3')
        self.assertIn('This track\'s dialogue level would be lost', lost)
        # Only the matched file states it: the converted track would be given one it never had.
        given = worker.join_refusal_text('dialnorm', {}, {'dialnorm': -27}, 'ac3')
        self.assertIn('The file being matched states its own dialogue level, which this track does not state', given)
        self.assertNotIn('would be lost', given)
        # Both state it, differently.
        both = worker.join_refusal_text('dialnorm', {'dialnorm': -24}, {'dialnorm': -27}, 'ac3')
        self.assertIn('state different dialogue level', both)

    def test_the_frame_length_refusal_names_the_clip(self):
        tracks = [{'index': 0, 'codec_type': 'video'}, {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'}]
        with patch.object(worker, 'ac3_frame_length', side_effect=ValueError('its AC-3 sound packets do not each hold 1536 samples')):
            with self.assertRaises(ValueError) as caught:
                worker.join_dts_whole_length(Path('clip.mp4'), tracks, {2: {}}, {1: [0] * 3}, '.mp4')
        self.assertTrue(str(caught.exception).startswith('clip.mp4: its AC-3 sound packets'), str(caught.exception))


class WholeLengthTests(unittest.TestCase):
    """join_dts_whole_length: made-up packet tables."""

    def setUp(self):
        self.tracks = [{'index': 0, 'codec_type': 'video'}, {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'},
                       {'index': 2, 'codec_type': 'audio', 'codec_name': 'aac'}]

    def test_the_length_is_the_kept_tracks_packets_times_its_frame(self):
        with patch.object(worker, 'ac3_frame_length', return_value=1536):
            self.assertEqual(worker.join_dts_whole_length(Path('a.mp4'), self.tracks, {2: {}}, {1: [0] * 63}, '.mp4'), 63 * 1536)

    def test_mkv_and_only_aac_kept_change_nothing(self):
        self.assertIsNone(worker.join_dts_whole_length(Path('a.mkv'), self.tracks, {2: {}}, {1: [0] * 63}, '.mkv'))
        self.assertIsNone(worker.join_dts_whole_length(Path('a.mp4'), self.tracks, {1: {}}, {2: [0] * 63}, '.mp4'))

    def test_a_length_that_is_not_whole_dts_frames_is_refused_plainly(self):
        with patch.object(worker, 'ac3_frame_length', return_value=1536):
            # 1 frame of 1536 is 3 DTS frames, fine; use a frame length that is not a multiple of 512.
            self.assertEqual(worker.join_dts_whole_length(Path('a.mp4'), self.tracks, {2: {}}, {1: [0] * 2}, '.mp4'), 3072)
        with patch.object(worker, 'ac3_frame_length', return_value=1000):
            with self.assertRaises(ValueError) as caught:
                worker.join_dts_whole_length(Path('a.mp4'), self.tracks, {2: {}}, {1: [0] * 3}, '.mp4')
        self.assertIn('cannot be made to end with its AC-3 sound', str(caught.exception))


@unittest.skipUnless(per_track.READY, 'FFmpeg with the needed encoders and mkvmerge are required')
class RealTests(unittest.TestCase):
    """Real clips: refused jobs write nothing; accepted jobs are made, in step, with a DTS as long as the kept sound."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clip(self, name, extension, seconds, seed, kind, third=None):
        """A three-sound-track clip: `kind` is 'ac3' or 'dts' for the English and French tracks; German is Dolby Digital unless `third`."""
        options = per_track.AC3_OPTIONS if kind == 'ac3' else per_track.DTS_OPTIONS
        return per_track.three_track_clip(self.folder / f'{name}{extension}', seconds, seed, options, options, third)

    def run_job(self, name, clips, extra, extension, trims=None):
        """Run a join; returns (output path, printed text, list of (DTS packets, kept AC-3 packets) per converted clip)."""
        output = self.folder / f'{name}-out{extension}'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': trims or [{} for _ in clips], **extra}
        movies = [worker.join_probe(path) for path in clips]
        result = worker.check_join_clips(clips, movies, [Fraction(m['format']['duration']) for m in movies], 'keep', extension)
        job['acceptedLosses'] = sorted({item['id'] for option in result.get('options', []) for item in option['losses']}
                                       | {item['id'] for menu in result.get('tracks', []) for option in menu['options'] for item in option['losses']})
        counts, real = [], worker.convert_join_audio

        def spy(*args, **kwargs):
            """Run the real conversion, then count the DTS and kept AC-3 packets it made."""
            made, probed = real(*args, **kwargs)
            packets = worker.read_clip_packets(made)
            dts = next(t['index'] for t in probed['streams'] if t.get('codec_name') == 'dts')
            ac3 = next(t['index'] for t in probed['streams'] if t.get('codec_name') == 'ac3')
            counts.append((len(packets[dts]), len(packets[ac3])))
            return made, probed

        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'convert_join_audio', spy), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        return output, printed.getvalue(), counts

    def assert_in_step(self, joined, number, clips, pictures_each, starts, rate=48000):
        """Audio track `number` plays with each clip's own pictures to within 2 ms, near the start and near the end of each clip's
        stretch. `pictures_each` is how many pictures each clip contributes, `starts` the seconds trimmed off each clip's start."""
        pictures = probe_times(joined, 'v:0', 'packet=pts_time')
        before = 0
        for clip, count, start in zip(clips, pictures_each, starts):
            clip_start = pictures[before]
            own = probe_times(clip, f'a:{number}', 'stream=start_time')[0] - probe_times(clip, 'v:0', 'packet=pts_time')[0]
            wanted = per_track.decoded_track(clip, number)
            for at in (0.1, count / 25 - 0.35):
                heard = array.array('h')
                heard.frombytes(subprocess.run(
                    [media.FFMPEG, '-v', 'error', '-nostdin', '-ss', f'{clip_start + at - file_start(joined):.6f}', '-i', str(joined), '-map',
                     f'0:a:{number}', '-ac', '1', '-t', '0.2', '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True).stdout)
                where = round((at + start - own) * rate)
                piece = heard[:1500]
                best = max((sum(a * b for a, b in zip(piece, wanted[where + lag:where + lag + 1500])), lag) for lag in range(-300, 300))[1]
                self.assertLessEqual(abs(best * 1000 / rate), 2.0, f'track {number} of {clip.name} at {at:.2f} s is {-best * 1000 / rate:+.2f} ms out')
            before += count

    def assert_joined(self, name, specs, extra, extension, trims=None, codecs=('dts', 'dts', 'ac3')):
        """Join clips described by (seconds, kind) in `extension`, and check the codecs, the sync of every track and the DTS length."""
        clips = [self.clip(f'{name}-{n}', extension, seconds, n + 1, kind) for n, (seconds, kind) in enumerate(specs)]
        output, printed, counts = self.run_job(name, clips, extra, extension, trims)
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(per_track.codecs_of(output), list(codecs))
        trims = trims or [{} for _ in clips]
        starts = [float(t.get('start', 0)) for t in trims]
        each = [round((float(t['end']) - float(t.get('start', 0))) * 25) if 'end' in t else
                len(probe_times(clip, 'v:0', 'packet=pts_time')) - round(float(t.get('start', 0)) * 25) for clip, t in zip(clips, trims)]
        for number in range(3):
            self.assert_in_step(output, number, clips, each, starts)
        # Each converted clip's DTS holds exactly as many samples as its kept Dolby Digital sound.
        self.assertTrue(counts, printed[-2000:])
        for dts, ac3 in counts:
            self.assertEqual(dts * 512, ac3 * 1536)
        return output

    # 3 s DTS clips are used: a 2 s DTS clip beside its Dolby Digital original already fails to line up in MP4 without any conversion
    # (the frame counts differ), so it would test that limit and not this change.
    def test_the_converted_clip_first(self):
        for extension in ('.mp4', '.mov'):
            self.assert_joined(f'first{extension[1:]}', [(3, 'ac3'), (3, 'dts')], {'convertAudioTracks': {'2': 1, '3': 1}}, extension)

    def test_the_converted_clip_last(self):
        for extension in ('.mp4', '.mov'):
            self.assert_joined(f'last{extension[1:]}', [(3, 'dts'), (3, 'ac3')], {'convertAudioTracks': {'2': 0, '3': 0}}, extension)

    def test_the_converted_clip_in_the_middle(self):
        for extension in ('.mp4', '.mov'):
            self.assert_joined(f'mid{extension[1:]}', [(3, 'dts'), (2, 'ac3'), (3, 'dts')], {'convertAudioTracks': {'2': 0, '3': 0}}, extension)

    def test_an_end_trim_on_the_converted_clip(self):
        self.assert_joined('endtrim', [(3, 'ac3'), (3, 'dts')], {'convertAudioTracks': {'2': 1, '3': 1}}, '.mp4',
                           trims=[{'end': '2'}, {}])

    def test_a_start_and_end_trim_on_a_keyframe(self):
        self.assert_joined('bothtrim', [(3, 'ac3'), (3, 'dts')], {'convertAudioTracks': {'2': 1, '3': 1}}, '.mp4',
                           trims=[{'start': '1', 'end': '2'}, {}])

    def test_dts_and_dolby_conversions_in_one_clip_with_only_aac_kept_are_refused_before_converting(self):
        # Clip 3 holds AAC in all three tracks: English becomes DTS and French becomes Dolby Digital there, German AAC is kept.
        aac = per_track.AAC_OPTIONS
        clips = [self.clip('both-a', '.mp4', 3, 1, 'ac3', third=aac), self.clip('both-b', '.mp4', 3, 2, 'dts', third=aac),
                 per_track.three_track_clip(self.folder / 'both-c.mp4', 3, 3, aac, aac, aac)]
        output = self.folder / 'both-out.mp4'
        job = {'sources': [str(p) for p in clips], 'destination': str(output), 'trims': [{} for _ in clips],
               'convertAudioTracks': {'2': 1, '3': 0}}
        movies = [worker.join_probe(path) for path in clips]
        result = worker.check_join_clips(clips, movies, [Fraction(m['format']['duration']) for m in movies], 'keep', '.mp4')
        job['acceptedLosses'] = sorted({item['id'] for menu in result['tracks'] for option in menu['options'] for item in option['losses']})
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch.object(worker, 'convert_join_audio', side_effect=AssertionError('converted for nothing')) as converter, \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        self.assertFalse(output.exists())
        converter.assert_not_called()
        self.assertIn(REASON_MID, printed.getvalue())

    def test_a_job_with_a_kept_pcm_track_is_refused_early_and_nothing_is_written(self):
        pcm = ['-c:a', 'pcm_s16le']
        clips = [per_track.three_track_clip(self.folder / 'pcm-a.mov', 3, 1, per_track.AC3_OPTIONS, per_track.AC3_OPTIONS, pcm),
                 per_track.three_track_clip(self.folder / 'pcm-b.mov', 3, 2, per_track.DTS_OPTIONS, per_track.DTS_OPTIONS, pcm)]
        for extra in ({'convertAudioTracks': {'2': 1, '3': 1}}, {'convertAudioTo': 1}):
            output = self.folder / 'pcm-out.mov'
            job = {'sources': [str(p) for p in clips], 'destination': str(output), 'trims': [{} for _ in clips], **extra}
            with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                    patch.object(worker, 'close_run_log'), \
                    patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                    patch.object(worker, 'convert_join_audio', side_effect=AssertionError('converted for nothing')) as converter, \
                    patch('sys.stdout', new_callable=io.StringIO) as printed:
                try:
                    worker.run_join_job(job)
                except SystemExit:
                    pass
            self.assertFalse(output.exists(), extra)
            converter.assert_not_called()
            self.assertIn(REASON_MID, printed.getvalue(), extra)


if __name__ == '__main__':
    unittest.main()
