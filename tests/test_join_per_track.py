# Tests for the per-track "Convert this track to..." engine side of the join audio match (#661, D-487, D-492, D-494): the `tracks`
# menus in the join check, the `convertAudioTracks` job field and its refusals, the lossless ALAC, FLAC, PCM order, old saved jobs, and
# real joins in which two tracks of one join become different formats. Check-level tests use made-up probe dicts; the end-to-end tests
# make real clips with FFmpeg, join them, decode the result and line the sound up against the originals.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Per-track audio conversion in a join: menus, job field, refusals, old-job compatibility and real joins."""
import array
import io
import json
import math
import shutil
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
from test_joining import audio
from test_join_dts_target import file_start, probe_times

# The ordinary downmix levels (-3 dB), so only the formats and the labels under test are in question.
PLAIN = {'acmod': 7, 'dialnorm': -31, 'center_mixlev': '0.707106', 'surround_mixlev': '0.707106'}
VIDEO = {'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'width': 720, 'disposition': {}}


def track(codec, number, language, layout='5.1(side)', channels=6, **extra):
    """A made-up audio track: its stream number (video is 0), language and format."""
    return audio(codec, layout, channels, index=number, tags={'language': language}, **extra)


def movie(*sounds, seconds=10):
    """A made-up clip: one picture track and the given sound tracks."""
    return {'streams': [dict(VIDEO), *sounds], 'format': {'duration': str(seconds)}}


AC3 = dict(bit_rate='448000')
DTS = dict(profile='DTS', bit_rate='768000')
AAC = dict(profile='LC', bit_rate='448000')


def check(first, second, lengths=(5000, 35), container='.mkv', settings=PLAIN, speakers='keep'):
    """check_join_clips on two made-up clips whose frame settings (what the reader finds) are `settings`."""
    with patch.object(worker, 'join_track_settings', return_value=settings):
        return worker.check_join_clips([Path('a.mkv'), Path('b.mkv')], [first, second], [Fraction(v) for v in lengths],
                                       speakers, container)


def two_track_pair():
    """Clip 1: Dolby Digital in English and French. Clip 2: DTS in English, AAC in French."""
    return (movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3)),
            movie(track('dts', 1, 'eng', **DTS), track('aac', 2, 'fra', channel_layout='5.1', **AAC)))


def menu_for(result, key):
    """The menu of output track `key` in a check result."""
    return next(menu for menu in result['tracks'] if menu['output'] == key)


def references(menu):
    """The answers a menu offers, in order."""
    return [option['reference'] for option in menu['options']]


class JobFieldTests(unittest.TestCase):
    """join_audio_request: the two fields of a saved join and what is refused."""

    def test_an_old_job_with_only_convert_audio_to_is_read_as_before(self):
        self.assertEqual(worker.join_audio_request({'convertAudioTo': 1}), (1, None))
        self.assertEqual(worker.join_audio_request({'convertAudioTo': worker.LOSSLESS_FLAC}), (worker.LOSSLESS_FLAC, None))
        self.assertEqual(worker.join_audio_request({}), (None, None))

    def test_per_track_answers_are_read_with_text_keys(self):
        self.assertEqual(worker.join_audio_request({'convertAudioTracks': {'2': 1, '3': -2}}), (None, {2: 1, 3: -2}))
        self.assertEqual(worker.join_audio_request({'convertAudioTracks': {2: 0}}), (None, {2: 0}))

    def test_both_fields_are_refused_plainly(self):
        with self.assertRaisesRegex(ValueError, 'The saved join names two different audio answers. Check it again.'):
            worker.join_audio_request({'convertAudioTo': 0, 'convertAudioTracks': {'2': 1}})

    def test_unreadable_per_track_answers_are_refused(self):
        for bad in ({}, [], {'x': 1}, {'0': 1}, {'2': True}, {'2': 'DTS'}, {'2': 1.5}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                worker.join_audio_request({'convertAudioTracks': bad})

    def test_what_the_older_steps_see_when_tracks_are_converted(self):
        self.assertIsNone(worker.join_audio_sizing(None, None))
        self.assertEqual(worker.join_audio_sizing(1, None), 1)
        # Any lossless track sizes the join as lossless; clip answers alone say only that sound is converted.
        self.assertEqual(worker.join_audio_sizing(None, {2: 1, 3: worker.LOSSLESS_ALAC}), worker.LOSSLESS_AUDIO)
        self.assertEqual(worker.join_audio_sizing(None, {2: 1, 3: 0}), 1)
        for answer in (worker.LOSSLESS_AUDIO, worker.LOSSLESS_FLAC, worker.LOSSLESS_ALAC):
            self.assertIn(answer, worker.LOSSLESS_CHOICES)


class MenuTests(unittest.TestCase):
    """The `tracks` list of the join check."""

    def test_each_differing_track_has_a_menu_named_by_its_place_in_clip_1(self):
        result = check(*two_track_pair())
        self.assertEqual([menu['output'] for menu in result['tracks']], [2, 3])
        self.assertEqual(menu_for(result, 2)['label'], 'Audio track 2 · eng · 5.1(side)')
        self.assertEqual([c['track'] for c in menu_for(result, 3)['clips']], [3, 3])

    def test_a_track_that_is_the_same_in_every_clip_has_no_menu(self):
        first = movie(track('ac3', 1, 'eng', **AC3), track('ac3', 2, 'fra', **AC3))
        second = movie(track('dts', 1, 'eng', **DTS), track('ac3', 2, 'fra', **AC3))
        self.assertEqual([menu['output'] for menu in check(first, second)['tracks']], [2])

    def test_the_clips_own_formats_come_first_then_lossless_alac_flac_pcm(self):
        menu = menu_for(check(*two_track_pair()), 2)
        self.assertEqual(sorted(references(menu)[:2]), [0, 1])
        self.assertEqual(references(menu)[2:], [worker.LOSSLESS_ALAC, worker.LOSSLESS_FLAC, worker.LOSSLESS_AUDIO])
        self.assertEqual([o['title'] for o in menu['options'] if o['reference'] < 0],
                         ['Lossless ALAC', 'Lossless FLAC', 'Lossless PCM'])

    def test_each_track_recommends_the_format_of_the_single_longest_clip_whatever_the_lengths(self):
        for lengths, longest in (((5000, 35), 0), ((35, 5000), 1)):
            result = check(*two_track_pair(), lengths=lengths)
            for key in (2, 3):
                recommended = [o['reference'] for o in menu_for(result, key)['options'] if o['recommended']]
                self.assertEqual(recommended, [longest], (lengths, key))

    def test_the_titles_name_the_format_and_the_clip_it_comes_from(self):
        menu = menu_for(check(*two_track_pair(), lengths=(35, 5000)), 2)
        titles = {o['reference']: o['title'] for o in menu['options']}
        self.assertEqual(titles[1], 'DTS 5.1(side) 768 kbit/s, as in clip 2 (the longest)')
        self.assertEqual(titles[0], 'Dolby Digital 5.1(side) 448 kbit/s, as in clip 1')

    def test_the_menus_are_independent_of_each_other(self):
        # Track 2 can become DTS (clip 2's format), track 3 can become AAC (clip 2's format) or Dolby: each is judged alone.
        result = check(*two_track_pair(), lengths=(35, 5000))
        self.assertIn(1, references(menu_for(result, 2)))
        self.assertIn(1, references(menu_for(result, 3)))

    def test_losses_are_per_clip_and_per_track(self):
        menu = menu_for(check(*two_track_pair(), lengths=(35, 5000)), 2)
        dts = next(o for o in menu['options'] if o['reference'] == 1)
        ids = [item['id'] for item in dts['losses']]
        # Clip 1's Dolby track 1 becomes DTS: its night-mode values are listed for clip 1 and for that track only.
        self.assertIn('audio track 2: night-mode values (dynamic range) in clip 1', ids)
        self.assertFalse([i for i in ids if i.startswith('audio track 3')], ids)

    def test_every_per_track_loss_names_its_clip_so_one_clips_agreement_never_covers_another(self):
        result = check(*two_track_pair(), lengths=(35, 5000))
        ids = {item['id'] for menu in result['tracks'] for option in menu['options'] for item in option['losses']}
        self.assertTrue(ids)
        self.assertTrue(all(' in clip ' in found for found in ids if 'night-mode' in found), ids)

    def test_the_whole_join_options_are_unchanged_and_list_alac_first_of_the_lossless_ones(self):
        result = check(*two_track_pair(), lengths=(35, 5000))
        self.assertEqual([o['reference'] for o in result['options'] if o['reference'] < 0],
                         [worker.LOSSLESS_ALAC, worker.LOSSLESS_FLAC, worker.LOSSLESS_AUDIO])

    def test_alac_and_flac_are_not_offered_in_mp4_and_the_reasons_are_given_per_track(self):
        menu = menu_for(check(*two_track_pair(), container='.mp4'), 2)
        self.assertNotIn(worker.LOSSLESS_ALAC, references(menu))
        self.assertNotIn(worker.LOSSLESS_FLAC, references(menu))
        self.assertIn(worker.LOSSLESS_AUDIO, references(menu))
        self.assertTrue(any('ALAC' in line for line in menu['notOffered']), menu['notOffered'])
        self.assertTrue(any('FLAC' in line for line in menu['notOffered']), menu['notOffered'])
        self.assertTrue(all(line.startswith('Not offered: ') for line in menu['notOffered']))

    def test_a_format_a_track_cannot_have_is_left_out_of_that_track_only(self):
        # Clip 2's DTS in track 1 is a DTS-HD (never made); track 2 still offers clip 2's AAC.
        first, second = two_track_pair()
        second['streams'][1] = track('dts', 1, 'eng', profile='DTS-HD MA', bit_rate='768000')
        result = check(first, second)
        self.assertNotIn(1, references(menu_for(result, 2)))
        self.assertIn(1, references(menu_for(result, 3)))
        self.assertTrue(any('only plain DTS' in line for line in menu_for(result, 2)['notOffered']))

    def test_ready_clips_have_no_menus(self):
        same = movie(track('ac3', 1, 'eng', **AC3))
        self.assertTrue(check(same, movie(track('ac3', 1, 'eng', **AC3)))['ready'])

    def test_the_menus_are_json(self):
        json.dumps(check(*two_track_pair()))


class PlanTests(unittest.TestCase):
    """plan_join_tracks: every differing track needs an answer, every answer a differing track."""

    def plan(self, answers):
        first, second = two_track_pair()
        with patch.object(worker, 'join_track_settings', return_value=PLAIN):
            return worker.plan_join_tracks([Path('a.mkv'), Path('b.mkv')], [first, second], [Path('a.mkv'), Path('b.mkv')],
                                           answers, 'keep', '.mkv')

    def test_a_differing_track_without_an_answer_is_refused_by_name(self):
        plans, blocked = self.plan({2: 1})
        self.assertEqual(plans, [[], []])
        self.assertEqual(len(blocked), 1)
        self.assertIn('Audio track 3 differs between the clips', blocked[0])

    def test_an_answer_for_a_track_that_does_not_differ_is_refused_by_name(self):
        _, blocked = self.plan({2: 1, 3: 1, 7: 0})
        self.assertEqual(len(blocked), 1)
        self.assertIn('audio track 7', blocked[0])

    def test_an_answer_that_is_not_a_clip_or_lossless_choice_is_refused(self):
        _, blocked = self.plan({2: 1, 3: 9})
        self.assertTrue(any('audio track 3 that is not in the list' in line for line in blocked), blocked)

    def test_each_track_is_planned_with_its_own_reference_file(self):
        plans, blocked = self.plan({2: 1, 3: worker.LOSSLESS_FLAC})
        self.assertEqual(blocked, [])
        # Clip 1: track 1 becomes DTS (as in clip 2), track 2 becomes FLAC; clip 2: track 2 (AAC) becomes FLAC.
        self.assertEqual([(t['index'], target['codec_name']) for t, target in plans[0]], [(1, 'dts'), (2, 'flac')])
        self.assertEqual([(t['index'], target['codec_name']) for t, target in plans[1]], [(2, 'flac')])
        self.assertEqual(plans[0][0][1]['reference_path'], Path('b.mkv'))

    def test_the_target_of_a_clip_choice_keeps_the_chosen_clips_file(self):
        plans, blocked = self.plan({2: 0, 3: 0})
        self.assertEqual(blocked, [])
        # Everything becomes clip 1's Dolby Digital, copying the Dolby settings of clip 1's file.
        self.assertEqual(plans[0], [])
        self.assertEqual([target['codec_name'] for _, target in plans[1]], ['ac3', 'ac3'])
        self.assertTrue(all(target['reference_path'] == Path('a.mkv') for _, target in plans[1]))

    def test_a_pairing_gives_the_numbers_of_clip_1s_order(self):
        first, second = two_track_pair()
        # After a pairing every clip's tracks are numbered by their place in the output, and each carries that place as its slot.
        for clip in (first, second):
            for number, stream in enumerate(clip['streams']):
                stream['index'] = stream['slot'] = number
        # Clip 2 held French first in its own file; paired, its English sits in slot 1 and its French in slot 2 as clip 1's do.
        self.assertEqual([(slot['key'], [t['tags']['language'] for t in slot['peers']]) for slot in worker.join_differing_tracks([first, second])],
                         [(2, ['eng', 'eng']), (3, ['fra', 'fra'])])


READY = bool(media.FFMPEG and shutil.which('mkvmerge') and media.has_encoder('libx264') and media.has_encoder('dca')
             and media.has_encoder('alac') and media.has_encoder('flac'))
AC3_OPTIONS = ['-c:a', 'ac3', '-b:a', '448k', '-center_mixlev', '0.707106', '-surround_mixlev', '0.707106']
DTS_OPTIONS = ['-c:a', 'dca', '-strict', '-2', '-b:a', '768k']
AAC_OPTIONS = ['-c:a', 'aac', '-b:a', '448k']
# The speakers carry different levels so a wrong channel order is heard in the numbers.
FIVE_ONE = 'pan=5.1(side)|c0=c0|c1=0.5*c0|c2=0.3*c0|c3=0.2*c0|c4=0.7*c0|c5=0.4*c0'


def streams_of(options, number):
    """Encoder options for audio output stream `number`: each option name gets the stream's selector."""
    found = []
    for position in range(0, len(options), 2):
        name = options[position]
        found.extend((f'{name}:{number}' if name.endswith(':a') else f'{name}:a:{number}', options[position + 1]))
    return found


def three_track_clip(path, seconds, seed, first, second, third=None):
    """A small H.264 clip with three sound tracks: English and French 5.1(side) noise in the given encoder options, and a German
    stereo track (Dolby Digital) that is the same in every clip."""
    inputs = ['-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds}']
    for number in range(3):
        inputs += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={seed * 10 + number}:d={seconds}'
                   + (f',{FIVE_ONE}' if number < 2 else ',pan=stereo|c0=c0|c1=0.5*c0')]
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', *inputs, '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:a',
               '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', '-flags', '+cgop',
               *streams_of(first, 0), *streams_of(second, 1), *streams_of(third or ['-c:a', 'ac3', '-b:a', '192k'], 2),
               '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fra', '-metadata:s:a:2', 'language=deu', str(path)]
    subprocess.run(command, check=True, capture_output=True)
    return path


def decoded_track(path, number, channels=None):
    """Audio track `number` (from 0) as 16-bit samples, interleaved when `channels` is given, else folded to mono."""
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:a:{number}']
    command += ['-c:a', 'pcm_s16le', '-f', 's16le', '-'] if channels else ['-ac', '1', '-c:a', 'pcm_s16le', '-f', 's16le', '-']
    samples = array.array('h')
    samples.frombytes(subprocess.run(command, check=True, capture_output=True).stdout)
    return samples


def codecs_of(path):
    """The codec name of each sound track of a file, in order."""
    text = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=codec_name',
                           '-of', 'csv=p=0', str(path)], check=True, capture_output=True).stdout.decode()
    return text.split()


def channel_levels(samples, channels, start=0, count=48000):
    """The loudness (RMS) of each channel over `count` sample frames from `start` of interleaved samples."""
    window = samples[start * channels:(start + count) * channels]
    return [math.sqrt(sum(window[c::channels][i] ** 2 for i in range(len(window[c::channels]))) / max(len(window[c::channels]), 1))
            for c in range(channels)]


@unittest.skipUnless(READY, 'FFmpeg with x264, the DTS, ALAC and FLAC encoders, and MKVToolNix, are needed')
class RealJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clips(self, name, extension, seconds=(2, 3), third=None):
        """Clip 1: Dolby Digital English and French (and German stereo). Clip 2 (longer): DTS English, AAC French, and German stereo
        in the given encoder options (the same Dolby Digital as clip 1's when none)."""
        return [three_track_clip(self.folder / f'{name}-a{extension}', seconds[0], 1, AC3_OPTIONS, AC3_OPTIONS),
                three_track_clip(self.folder / f'{name}-b{extension}', seconds[1], 2, DTS_OPTIONS, AAC_OPTIONS, third)]

    def run_job(self, name, clips, extra, extension='.mkv', agree=True):
        """Run a join with job fields `extra`; returns (output path, printed text). The losses the check lists for the chosen answers
        are agreed to when `agree`."""
        output = self.folder / f'{name}{extension}'
        job = {'sources': [str(path) for path in clips], 'destination': str(output), 'trims': [{} for _ in clips], **extra}
        if agree:
            movies = [worker.join_probe(path) for path in clips]
            result = worker.check_join_clips(clips, movies, [Fraction(m['format']['duration']) for m in movies], 'keep', extension)
            job['acceptedLosses'] = sorted({item['id'] for option in result['options'] for item in option['losses']}
                                           | {item['id'] for menu in result['tracks'] for option in menu['options'] for item in option['losses']})
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                return output, printed.getvalue()
        return output, printed.getvalue()

    def assert_in_step(self, joined, number, first, second, rate=48000):
        """Audio track `number` (from 0) plays with each clip's own pictures to within 2 ms: where the joined file plays the pictures
        of a clip, its sound is the clip's own sound at that moment, lined up sample against sample (not against the neighbour)."""
        pictures = probe_times(joined, 'v:0', 'packet=pts_time')
        before = 0
        for clip in (first, second):
            clip_start = pictures[before]
            # Where this clip's own sound sits against its own first picture.
            own = probe_times(clip, f'a:{number}', 'stream=start_time')[0] - probe_times(clip, 'v:0', 'packet=pts_time')[0]
            heard = array.array('h')
            heard.frombytes(subprocess.run(
                [media.FFMPEG, '-v', 'error', '-nostdin', '-ss', f'{clip_start + 0.1 - file_start(joined):.6f}', '-i', str(joined), '-map',
                 f'0:a:{number}', '-ac', '1', '-t', '0.2', '-c:a', 'pcm_s16le', '-f', 's16le', '-'], check=True, capture_output=True).stdout)
            wanted = decoded_track(clip, number)
            where = round((0.1 - own) * rate)
            piece = heard[:1500]
            best = max((sum(a * b for a, b in zip(piece, wanted[where + lag:where + lag + 1500])), lag) for lag in range(-300, 300))[1]
            self.assertLessEqual(abs(best * 1000 / rate), 2.0, f'track {number} of {clip.name} is {-best * 1000 / rate:+.2f} ms out')
            before += len(probe_times(clip, 'v:0', 'packet=pts_time'))

    def test_two_tracks_become_different_formats_in_mkv_and_the_rest_is_copied(self):
        clips = self.clips('mixed', '.mkv')
        # Track 2 (English) becomes DTS as in clip 2; track 3 (French) becomes lossless FLAC; track 4 (German) is not chosen.
        output, printed = self.run_job('mixed', clips, {'convertAudioTracks': {'2': 1, '3': worker.LOSSLESS_FLAC}})
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(codecs_of(output), ['dts', 'flac', 'ac3'])
        self.assert_in_step(output, 0, *clips)
        self.assert_in_step(output, 1, *clips)
        # The track that was not chosen is the original sound, byte for byte as decoded.
        German = decoded_track(clips[0], 2) + decoded_track(clips[1], 2)
        self.assertEqual(decoded_track(output, 2)[:len(decoded_track(clips[0], 2))], German[:len(decoded_track(clips[0], 2))])
        # Clip 2's English DTS is copied: its stretch is the original, sample for sample.
        first_length = len(decoded_track(clips[0], 0))
        self.assertEqual(decoded_track(output, 0)[-len(decoded_track(clips[1], 0)) + 400:], decoded_track(clips[1], 0)[400:])
        # FLAC is exact: clip 1's French stretch (decoded Dolby) equals what clip 1's own French decodes to.
        made, original = decoded_track(output, 1)[:first_length // 2], decoded_track(clips[0], 1)[:first_length // 2]
        self.assertLessEqual(max(abs(a - b) for a, b in zip(made, original)), 2, 'FLAC changed the decoded sound')

    def test_the_converted_tracks_keep_their_speaker_order(self):
        clips = self.clips('order', '.mkv')
        output, printed = self.run_job('order', clips, {'convertAudioTracks': {'2': 1, '3': worker.LOSSLESS_FLAC}})
        self.assertTrue(output.exists(), printed[-3000:])
        for number in (0, 1):
            made = channel_levels(decoded_track(output, number, 6), 6, 4800)
            original = channel_levels(decoded_track(clips[0], number, 6), 6, 4800)
            for position, (got, wanted) in enumerate(zip(made, original)):
                # The bass channel is skipped for DTS (its encoder filters it); every other speaker keeps its own level.
                if number == 0 and position == 3:
                    continue
                self.assertAlmostEqual(got / wanted, 1.0, delta=0.25, msg=f'track {number}: {made} vs {original}')

    def test_the_same_in_mp4_with_a_different_target_for_each_track(self):
        clips = self.clips('four', '.mp4')
        # Track 2 becomes Dolby Digital (clip 1's: clip 2's DTS is converted, copying clip 1's Dolby settings); track 3 becomes AAC
        # (clip 2's: clip 1's French Dolby is converted). Two different targets in one MP4 join; the German track is copied.
        output, printed = self.run_job('four', clips, {'convertAudioTracks': {'2': 0, '3': 1}}, '.mp4')
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(codecs_of(output), ['ac3', 'aac', 'ac3'])
        self.assert_in_step(output, 0, *clips)
        self.assert_in_step(output, 1, *clips)
        self.assert_in_step(output, 2, *clips)

    def test_one_clip_can_have_a_dolby_target_and_a_dts_target_with_different_reference_files(self):
        first = three_track_clip(self.folder / 'refs-a.mkv', 2, 1, AC3_OPTIONS, AC3_OPTIONS)
        second = three_track_clip(self.folder / 'refs-b.mkv', 3, 2, DTS_OPTIONS, DTS_OPTIONS)
        third = three_track_clip(self.folder / 'refs-c.mkv', 2, 3, AC3_OPTIONS, AAC_OPTIONS)
        clips = [first, second, third]
        # English becomes DTS as in clip 2, French becomes Dolby Digital as in clip 1: clip 3 has one of each.
        output, printed = self.run_job('refs', clips, {'convertAudioTracks': {'2': 1, '3': 0}})
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(codecs_of(output), ['dts', 'ac3', 'ac3'])
        self.assertIn('converting track 2 from Dolby Digital', printed)
        self.assertIn('converting track 3 from AAC', printed)

    def test_lossless_alac_flac_and_pcm_for_three_tracks(self):
        # The German stereo track differs too here (AAC in clip 2), so all three tracks are chosen, each a different lossless format.
        clips = self.clips('lossless', '.mkv', third=['-c:a', 'aac', '-b:a', '128k'])
        output, printed = self.run_job('lossless', clips, {'convertAudioTracks': {
            '2': worker.LOSSLESS_ALAC, '3': worker.LOSSLESS_FLAC, '4': worker.LOSSLESS_AUDIO}})
        self.assertTrue(output.exists(), printed[-3000:])
        # The PCM answer is the working form: the finished 24-bit track is stored as FLAC in an MKV (D-603).
        self.assertEqual(codecs_of(output), ['alac', 'flac', 'flac'])
        for number in range(3):
            self.assert_in_step(output, number, *clips)

    def test_a_job_with_both_fields_is_refused_and_nothing_is_saved(self):
        clips = self.clips('both', '.mkv')
        output, printed = self.run_job('both', clips, {'convertAudioTo': 0, 'convertAudioTracks': {'2': 1, '3': 0}}, agree=False)
        self.assertFalse(output.exists())
        self.assertIn('The saved join names two different audio answers. Check it again.', printed)

    def test_a_job_that_leaves_a_differing_track_unanswered_is_refused_and_nothing_is_saved(self):
        clips = self.clips('missing', '.mkv')
        output, printed = self.run_job('missing', clips, {'convertAudioTracks': {'2': 1}})
        self.assertFalse(output.exists())
        self.assertIn('Audio track 3 differs between the clips', printed)

    def test_an_old_saved_job_with_convert_audio_to_still_joins_as_before(self):
        clips = self.clips('old', '.mkv')
        output, printed = self.run_job('old', clips, {'convertAudioTo': worker.LOSSLESS_FLAC})
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(codecs_of(output)[:2], ['flac', 'flac'])

    def test_the_whole_join_alac_choice_makes_every_differing_track_alac(self):
        clips = self.clips('whole-alac', '.mkv')
        output, printed = self.run_job('whole-alac', clips, {'convertAudioTo': worker.LOSSLESS_ALAC})
        self.assertTrue(output.exists(), printed[-3000:])
        self.assertEqual(codecs_of(output)[:2], ['alac', 'alac'])
        self.assert_in_step(output, 0, *clips)

    def test_the_saved_job_survives_a_json_round_trip(self):
        job = {'convertAudioTracks': {'2': 1, '3': -2}}
        self.assertEqual(worker.join_audio_request(json.loads(json.dumps(job))), (None, {2: 1, 3: -2}))


if __name__ == '__main__':
    unittest.main()
