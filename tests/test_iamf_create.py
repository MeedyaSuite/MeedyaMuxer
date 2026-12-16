# Tests for src/engine/iamf_create.py: the layout rules, refusals, sound coding, command and checks of the IAMF copy (D-309).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The rules are tested on made-up probe dictionaries. The writing and checking are tested on generated files with real
FFmpeg: every offered layout, three codings, odd lengths, 44.1 and 96 kHz, and a file written in the WRONG stream order,
which the check has to reject. Nothing here plays a file on an IAMF player, and the reference decoder (libiamf) is used only
when the MEEDYA_IAMFDEC environment variable names one; otherwise that test is skipped."""
# copy makes the deliberately wrong plans.
import copy
# json reads FFprobe's answer for the generated sources.
import json
# os checks the environment variable and file sizes.
import os
# Path for locating src/ and tests/.
from pathlib import Path
# subprocess runs FFmpeg to make the sources and the files.
import subprocess
# sys edits the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test runner.
import unittest
import unittest.mock

# src/ first on the import path so the module under test loads.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test.
import iamf_create as ic
# Shared test tools (the FFmpeg path).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media

# FFmpeg and FFprobe paths, or None when absent.
FFMPEG = media.shutil.which('ffmpeg')
FFPROBE = media.shutil.which('ffprobe')


# True when this FFmpeg has the IAMF writer and libopus (the generated-file tests need both).
def ffmpeg_can_write_iamf():
    if not FFMPEG or not FFPROBE:
        return False
    muxers = subprocess.run([FFMPEG, '-hide_banner', '-muxers'], capture_output=True, text=True).stdout
    encoders = subprocess.run([FFMPEG, '-hide_banner', '-encoders'], capture_output=True, text=True).stdout
    return ' iamf ' in muxers and 'libopus' in encoders


READY = ffmpeg_can_write_iamf()


# A probe stream dictionary as FFprobe would give it for a sound track.
def stream(codec='flac', layout='5.1(side)', channels=6, rate=48000, bits=24, index=1, profile=None, **extra):
    return dict({'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channel_layout': layout, 'channels': channels,
                 'sample_rate': str(rate), 'bits_per_raw_sample': str(bits), 'profile': profile}, **extra)


# Facts the worker would supply, with changes.
def facts(**changes):
    return dict({'lossless': True, 'setting': 'follow', 'lossy_codec': 'opus', 'aac_ok': False}, **changes)


# The layout and source rules, on dictionaries only.
class RuleTests(unittest.TestCase):
    # Scenario: every stored layout lists its pairs first and the single channels last, with no channel twice. A failure
    # means FFmpeg would be given an order IAMF does not use.
    def test_layout_order_is_pairs_then_singles(self):
        for name, spec in ic.LAYOUTS.items():
            channels = ic.layout_channels(name)
            self.assertEqual(len(channels), len(set(channels)), name)
            self.assertEqual(channels[-2:], ['FC', 'LFE'], name)
            self.assertEqual(ic.layer_text(name), '+'.join(channels))
            parts = ic.substreams(name)
            self.assertEqual([len(p['channels']) for p in parts], [2] * len(spec['pairs']) + [1, 1], name)

    # Scenario: a 5.1 source whose rear pair is called back is read through the pan filter as the surround pair.
    def test_back_pair_becomes_surround_pair(self):
        result = ic.classify_track(stream(layout='5.1'), facts())
        self.assertTrue(result['ok'])
        self.assertEqual(result['substreams'][1]['pan'], 'pan=stereo|c0=BL|c1=BR')
        self.assertTrue(result['renamed'])
        side = ic.classify_track(stream(layout='5.1(side)'), facts())
        self.assertEqual(side['substreams'][1]['pan'], 'pan=stereo|c0=SL|c1=SR')

    # Scenario: each refusal gives its own plain reason, and nothing is accepted that should not be.
    def test_refusals(self):
        cases = [
            (stream(codec='iamf'), facts(), 'already IAMF'),
            (stream(codec='mpegh_3d_audio'), facts(), 'MPEG-H'),
            (stream(codec='ac4'), facts(), 'AC-4'),
            (stream(codec='dts', profile='DTS-UHD', codec_tag_string='dtsx'), facts(), 'DTS-UHD'),
            (stream(), facts(auro='holds'), 'Auro-3D'),
            (stream(), facts(auro='unchecked'), 'D-069'),
            (stream(), facts(matrix='Dolby Surround (Pro Logic)'), 'Pro Logic'),
            (stream(layout='stereo', channels=2), facts(), 'stereo'),
            (stream(layout='mono', channels=1), facts(), 'mono'),
            (stream(layout='quad', channels=4), facts(), 'quad'),
            (stream(layout='6.1', channels=7), facts(), '6.1'),
            (stream(layout='7.1(wide)', channels=8), facts(), 'wide'),
            (stream(layout='', channels=6), facts(), 'D-109'),
            (stream(layout='9.1.6', channels=16), facts(), '9.1.6'),
            (stream(rate=88200), facts(), '88200'),
            (stream(bits=32), facts(), '32-bit'),
            (stream(layout='ambisonic 4', channels=25), facts(ambisonic=True), 'order 4'),
            (stream(layout='ambisonic 1+stereo', channels=6), facts(ambisonic=True), 'mixes an ambisonic'),
            (stream(codec='truehd', profile='Dolby TrueHD + Dolby Atmos', layout='7.1', channels=8), facts(), 'Atmos'),
        ]
        for item, given, words in cases:
            result = ic.classify_track(item, given)
            self.assertFalse(result['ok'], words)
            self.assertIn(words, result['refusal'])
            self.assertTrue(result['refusal'].startswith('sound track 2 cannot be converted'))

    # Scenario: Atmos and DTS:X are accepted only as a labelled speaker mix, and only when that is switched on.
    def test_speaker_mix_only(self):
        atmos = stream(codec='truehd', profile='Dolby TrueHD + Dolby Atmos', layout='7.1', channels=8)
        result = ic.classify_track(atmos, facts(approximate=True))
        self.assertTrue(result['ok'])
        self.assertEqual(result['kind'], 'approximate')
        self.assertEqual(result['label'], '7.1 speaker mix from Dolby Atmos (approximate)')
        self.assertIn('no height sound', result['statement'])
        dtsx = stream(codec='dts', profile='DTS-HD MA + DTS:X', layout='7.1', channels=8)
        self.assertEqual(ic.classify_track(dtsx, facts(approximate=True))['kind'], 'approximate')
        self.assertFalse(ic.classify_track(dtsx, facts())['ok'])

    # Scenario: the sound coding follows the source by default, can be forced either way, and AAC is never offered.
    def test_coding_choice(self):
        pick = lambda lossless, bits, setting, **more: ic.choose_coding(lossless, bits, 48000, setting, **more)
        self.assertEqual(pick(True, 16, 'follow')['encoder'], 'flac')
        self.assertEqual(pick(True, 24, 'follow')['encoder'], 'pcm_s24le')
        self.assertEqual(pick(False, 24, 'follow')['encoder'], 'libopus')
        self.assertEqual(pick(False, 24, 'lossless')['encoder'], 'pcm_s24le')
        self.assertEqual(pick(True, 24, 'lossy')['encoder'], 'libopus')
        self.assertEqual(pick(True, 24, 'nonsense')['encoder'], 'pcm_s24le')
        # 24-bit FLAC is never chosen: the reference decoder crashes on it.
        self.assertNotEqual(pick(True, 24, 'follow')['encoder'], 'flac')
        # AAC asked for is refused with the reason, even when FFmpeg claims it works (D-312).
        for works in (False, True):
            refusal = pick(True, 24, 'lossy', lossy_codec='aac', aac_ok=works)
            self.assertIn('refusal', refusal)
            self.assertIn('D-312', refusal['refusal'])

    # Scenario: a lossy 5.1 track follows to Opus (small loss), a lossless one stays exact; the track with most channels wins.
    def test_choose_track_and_kinds(self):
        lossy = (stream(codec='ac3', index=1, bits=0), facts(lossless=False))
        lossless = (stream(codec='flac', index=2, layout='7.1', channels=8), facts())
        result = ic.choose_track([lossy, lossless])
        self.assertEqual(result['chosen']['track'], 2)
        self.assertEqual(result['chosen']['kind'], 'exact')
        only = ic.choose_track([lossy])
        self.assertEqual(only['chosen']['kind'], 'small loss')
        self.assertIn('Opus compression at 104 kbit/s', only['chosen']['statement'])
        none = ic.choose_track([(stream(layout='stereo', channels=2), facts())])
        self.assertFalse(none['available'])
        self.assertEqual(len(none['refusals']), 1)

    # Scenario: label text with characters FFmpeg's option syntax would split on is cleaned.
    def test_safe_label(self):
        self.assertEqual(ic.safe_label('a,b:c|d=e\'f"g\\h'), 'a b c d e f g h')
        self.assertEqual(ic.safe_label('7.1 speaker mix (approximate) [x]'), '7.1 speaker mix (approximate) x')
        self.assertEqual(ic.safe_label(',,,'), 'IAMF')

    # Scenario: the output file is named beside the source with the IAMF suffix.
    def test_output_path(self):
        self.assertEqual(ic.output_path('/a/b/Film.mkv'), '/a/b/Film_IAMF.mp4')

    # Scenario: loudness text from FFmpeg is read, and silence and missing values do not break the limits.
    def test_loudness_parsing_and_limits(self):
        text = ('  Integrated loudness:\n    I:         -10.3 LUFS\n  Sample peak:\n    Peak:      -18.1 dBFS\n'
                '  True peak:\n    Peak:      -17.9 dBFS\n')
        self.assertEqual(ic.parse_loudness(text), {'integrated': -10.3, 'sample_peak': -18.1, 'true_peak': -17.9})
        self.assertIsNone(ic.parse_loudness('    I:         -inf LUFS\n')['integrated'])
        self.assertEqual(ic.clamp_loudness(None), -128.0)
        self.assertEqual(ic.clamp_loudness(float('-inf')), -128.0)
        self.assertEqual(ic.clamp_loudness(500), 127.0)

    # Scenario: the check plan names the checker used, with and without the reference decoder.
    def test_check_plan_names_the_checker(self):
        plan = ic.classify_track(stream(), facts())
        without = ic.check_plan(plan)
        self.assertFalse(without['reference'])
        self.assertIn('reference IAMF decoder was not available', without['method'])
        self.assertEqual(without['steps'][0], 'structure')
        with_decoder = ic.check_plan(plan, '/x/iamfdec')
        self.assertTrue(with_decoder['reference'])
        self.assertEqual(with_decoder['steps'][-1], 'reference decoder')
        self.assertIn('reference IAMF decoder', with_decoder['method'])

    # Scenario: the reference decoder is found only when the variable names a runnable file.
    def test_reference_decoder_lookup(self):
        self.assertIsNone(ic.reference_decoder({}))
        self.assertIsNone(ic.reference_decoder({ic.REFERENCE_ENVIRONMENT: '/no/such/file'}))
        self.assertEqual(ic.reference_decoder({ic.REFERENCE_ENVIRONMENT: '/bin/ls'}), '/bin/ls')

    # Scenario: a file that cannot be measured has the structure rules tested on a made-up probe.
    def test_structure_problems_on_made_up_probe(self):
        plan = ic.classify_track(stream(), facts())
        good = {'stream_groups': [
            {'type': 'IAMF Audio Element', 'components': [{'layer': ic.layer_text('5.1')}],
             'streams': [{'channels': 2}, {'channels': 2}, {'channels': 1}, {'channels': 1}]},
            {'type': 'IAMF Mix Presentation'}]}
        self.assertEqual(ic.structure_problems(good, plan), [])
        wrong_order = copy.deepcopy(good)
        wrong_order['stream_groups'][0]['streams'][0]['channels'] = 1
        self.assertTrue(ic.structure_problems(wrong_order, plan))
        self.assertTrue(ic.structure_problems({'stream_groups': []}, plan))


# The command builder, without running anything.
class CommandTests(unittest.TestCase):
    # Scenario: the command lists the sound streams in the stored order and names the layer layout.
    def test_command_shape(self):
        plan = ic.classify_track(stream(layout='7.1.4', channels=12), facts())
        loud = {'stereo': {'integrated': -23, 'sample_peak': -3, 'true_peak': -2},
                'native': {'integrated': -22, 'sample_peak': -4, 'true_peak': -3}}
        command = ic.build_command('ffmpeg', 'in.mka', plan, 'out.mp4', loud)
        graph = command[command.index('-filter_complex') + 1]
        order = [part.split(']')[1].split('[')[0] for part in graph.split(';')]
        self.assertEqual(order[0], 'pan=stereo|c0=FL|c1=FR')
        self.assertEqual(order[-2:], ['pan=mono|c0=FC', 'pan=mono|c0=LFE'])
        self.assertEqual(command.count('-map'), 7)
        joined = ' '.join(command)
        self.assertIn('layer=ch_layout=7.1.4', joined)
        self.assertIn('sound_system=7.1.4', joined)
        self.assertIn('integrated_loudness=-22.00', joined)

    # Scenario: Opus gets its own bit rate for pairs and single channels.
    def test_opus_bit_rates(self):
        plan = ic.classify_track(stream(codec='ac3', bits=0), facts(lossless=False))
        loud = {'stereo': {'integrated': -23, 'sample_peak': -3, 'true_peak': -2}, 'native': {'integrated': -22, 'sample_peak': -4, 'true_peak': -3}}
        command = ic.build_command('ffmpeg', 'in.ac3', plan, 'out.mp4', loud)
        self.assertEqual(command[command.index('-b:a:0') + 1], '104k')
        self.assertEqual(command[command.index('-b:a:3') + 1], '52k')
        # True variable bit rate, not constant or constrained (D-385).
        self.assertEqual(command[command.index('-vbr') + 1], 'on')

    # Scenario: the Opus level (1 to 5) sets the rates; a bad value reads as the default 3 (D-385).
    def test_opus_level_rates(self):
        self.assertEqual({level: ic.opus_rates(level) for level in '12345'},
                         {'1': (52, 26), '2': (72, 36), '3': (104, 52), '4': (136, 68), '5': (208, 104)})
        self.assertEqual(ic.opus_level({}), '3')
        self.assertEqual(ic.opus_level({'MEEDYA_OPUS_LEVEL': '9'}), '3')
        self.assertEqual(ic.opus_level({'MEEDYA_OPUS_LEVEL': '5'}), '5')
        # The environment reaches the command.
        plan = ic.classify_track(stream(codec='ac3', bits=0), facts(lossless=False))
        loud = {'stereo': {'integrated': -23, 'sample_peak': -3, 'true_peak': -2}, 'native': {'integrated': -22, 'sample_peak': -4, 'true_peak': -3}}
        with unittest.mock.patch.dict(os.environ, {'MEEDYA_OPUS_LEVEL': '1'}):
            command = ic.build_command('ffmpeg', 'in.ac3', plan, 'out.mp4', loud)
        self.assertEqual(command[command.index('-b:a:0') + 1], '52k')
        self.assertEqual(command[command.index('-b:a:3') + 1], '26k')


    # Scenario: a real dialogue level is passed as the dialogue-anchored loudness on every layout entry; none is passed
    # when there is no value (#561).
    def test_dialogue_level_only_when_present(self):
        plan = ic.classify_track(stream(layout='5.1', channels=6), facts())
        loud = {'stereo': {'integrated': -23, 'sample_peak': -3, 'true_peak': -2},
                'native': {'integrated': -22, 'sample_peak': -4, 'true_peak': -3}}
        self.assertNotIn('dialog_anchored_loudness', ' '.join(ic.build_command('ffmpeg', 'in.mka', plan, 'out.mp4', loud)))
        loud['dialogue'] = None
        self.assertNotIn('dialog_anchored_loudness', ' '.join(ic.build_command('ffmpeg', 'in.mka', plan, 'out.mp4', loud)))
        loud['dialogue'] = -27.0
        joined = ' '.join(ic.build_command('ffmpeg', 'in.mka', plan, 'out.mp4', loud))
        self.assertEqual(joined.count('dialog_anchored_loudness=-27.00'), 2)
        # The in-movie form carries it too.
        pieces = ic.iamf_arguments(plan, loud, first=2)
        self.assertEqual(' '.join(pieces['groups']).count('dialog_anchored_loudness=-27.00'), 2)

    # Scenario: reading the dialogue level out of MediaInfo's JSON copies a real steady value, and never -31, a missing value,
    # a changing value or a track that is not listed.
    def test_parse_dialnorm_rules(self):
        def info(**extra):
            return {'media': {'track': [{'@type': 'General'}, {'@type': 'Audio', 'extra': extra}]}}
        self.assertEqual(ic.parse_dialnorm(info(dialnorm='-27', dialnorm_Average='-27', dialnorm_Minimum='-27'), 0)[0], -27.0)
        self.assertEqual(ic.parse_dialnorm(info(dialnorm='-1'), 0)[0], -1.0)
        for case in (info(dialnorm='-31', dialnorm_Average='-31', dialnorm_Minimum='-31'), info(), info(dialnorm='0'),
                     info(dialnorm='-27', dialnorm_Average='-25.5', dialnorm_Minimum='-27'), info(dialnorm='x')):
            with self.subTest(case=case):
                self.assertIsNone(ic.parse_dialnorm(case, 0)[0])
        self.assertIsNone(ic.parse_dialnorm(info(dialnorm='-27'), 1)[0])

    # Scenario (D-398): the dialogue level is taken from the track with the same track ID (or, with no ID, the same place in the
    # file), never from the track that merely comes at the same position among the sound tracks.
    def test_parse_dialnorm_matches_by_track_id_not_by_order(self):
        def audio(track_id, order, level):
            return {'@type': 'Audio', 'ID': str(track_id), 'StreamOrder': str(order),
                    'extra': {'dialnorm': str(level), 'dialnorm_Average': str(level), 'dialnorm_Minimum': str(level)}}
        # MediaInfo lists the track with ID 3 FIRST, although FFprobe lists ID 2 first.
        info = {'media': {'track': [{'@type': 'General'}, audio(3, 2, -24), audio(2, 1, -27)]}}
        # An MP4 stream: FFprobe's id is text such as '0x2'.
        self.assertEqual(ic.parse_dialnorm(info, 0, stream(index=1, id='0x2'))[0], -27.0)
        self.assertEqual(ic.parse_dialnorm(info, 1, stream(index=2, id='0x3'))[0], -24.0)
        # Matroska gives no ID: the place in the whole file (MediaInfo's StreamOrder) decides.
        self.assertEqual(ic.parse_dialnorm(info, 0, stream(index=1, id='N/A'))[0], -27.0)
        self.assertEqual(ic.parse_dialnorm(info, 0, stream(index=2))[0], -24.0)
        # A track MediaInfo does not list is not guessed from the order.
        value, reason = ic.parse_dialnorm(info, 0, stream(index=9, id='0x9'))
        self.assertIsNone(value)
        self.assertIn('did not list', reason)
        # A MediaInfo ID such as '2-1' still means track 2.
        info['media']['track'][2]['ID'] = '2-1'
        self.assertEqual(ic.parse_dialnorm(info, 0, stream(index=1, id='0x2'))[0], -27.0)

    # Scenario (D-398): with no MediaInfo program the dialogue level is simply not copied, and the line says why.
    def test_missing_mediainfo_only_means_no_dialogue_level(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'video'}, stream(index=1)]}
        loudness = {'stereo': {'integrated': -20.0}}
        line = ic.add_dialogue_level(loudness, None, 'x.mkv', movie, {'track': 1})
        self.assertIsNone(loudness['dialogue'])
        self.assertIn('no dialogue level was copied (MediaInfo is not available)', line)

    # Scenario (D-398): messages count sound tracks the way people do (the picture track is not counted), for a refused track and for
    # a track that is not a main sound track.
    def test_messages_count_sound_tracks(self):
        refused = ic.classify_track(stream(layout='quad', channels=4, index=2), facts(sound_number=1))
        self.assertTrue(refused['refusal'].startswith('sound track 1 cannot be converted'))
        commentary = stream(index=3, disposition={'comment': 1})
        result = ic.choose_track([(stream(index=2), facts(sound_number=1)), (commentary, facts(sound_number=2))])
        self.assertIn('sound track 2 is not a main sound track', ' '.join(result['refusals']))
        self.assertEqual(result['chosen']['soundTrack'], 1)


# Generated files made with real FFmpeg.
@unittest.skipUnless(READY, 'FFmpeg with the IAMF writer and libopus is needed')
class GeneratedFileTests(unittest.TestCase):
    # One scratch folder for the class.
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    # A source file with one distinct tone per channel. Returns its path.
    def source(self, layout, count, name, rate=48000, seconds=1.0, codec='pcm_s24le', extra=()):
        inputs, labels = [], ''
        for number in range(count):
            inputs += ['-f', 'lavfi', '-i', f'sine=f={200 + number * 100}:d={seconds}:r={rate}']
            labels += f'[{number}]'
        path = self.folder / name
        subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex',
                        f'{labels}join=inputs={count}:channel_layout={layout}[a]', '-map', '[a]', '-c:a', codec, *extra,
                        str(path)], check=True)
        return path

    # The first sound stream of a file as FFprobe describes it.
    def describe(self, path):
        text = subprocess.run([FFPROBE, '-v', 'error', '-show_streams', '-of', 'json', str(path)], capture_output=True,
                              text=True, check=True).stdout
        return json.loads(text)['streams'][0]

    # Writes an IAMF file from a plan; returns its path and the process result.
    def write(self, source, plan, name):
        loudness = ic.measure_loudness(FFMPEG, source, plan)
        target = self.folder / name
        done = subprocess.run(ic.build_command(FFMPEG, source, plan, target, loudness), capture_output=True, text=True)
        return target, done

    # Checks a finished file.
    def check(self, source, target, plan):
        return ic.verify_file(FFMPEG, FFPROBE, source, target, plan)

    # Scenario: every offered layout, as lossless sound and as Opus, writes and reads back correctly. A failure means a
    # layout is written in the wrong order or loses sound.
    def test_every_layout_in_both_codings(self):
        counts = {'5.1': 6, '5.1(side)': 6, '7.1': 8, '3.1.2': 6, '5.1.2': 8, '5.1.4': 10, '7.1.2': 10, '7.1.4': 12}
        for layout, count in counts.items():
            source = self.source(layout, count, f'src_{layout}.wav')
            for setting in ('follow', 'lossy'):
                with self.subTest(layout=layout, setting=setting):
                    plan = ic.classify_track(self.describe(source), facts(setting=setting))
                    self.assertTrue(plan['ok'], plan)
                    target, done = self.write(source, plan, f'o_{layout}_{setting}.mp4')
                    self.assertEqual(done.returncode, 0, done.stderr)
                    result = self.check(source, target, plan)
                    self.assertEqual(result['problems'], [])
                    self.assertTrue(result['ok'])

    # Scenario: a dialogue level goes through a real FFmpeg write, is read back by FFprobe (as a fraction of 1/256 dB), and the
    # checks still pass (#561). The measured value, not FFmpeg's default of zero, is what the integrated field holds.
    def test_dialogue_level_is_written_and_read_back(self):
        source = self.source('5.1', 6, 'dial.wav')
        plan = ic.classify_track(self.describe(source), facts())
        loudness = ic.measure_loudness(FFMPEG, source, plan)
        loudness['dialogue'] = -27.0
        target = self.folder / 'dial.mp4'
        done = subprocess.run(ic.build_command(FFMPEG, source, plan, target, loudness), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.check(source, target, plan)['problems'], [])
        text = json.dumps(ic.read_file(FFPROBE, target)['stream_groups'])
        # -27 dB in 1/256 steps.
        self.assertIn('-6912/256', text)
        self.assertNotIn('"integrated_loudness": "0/1"', text)

    # Scenario: the written file's layer text is exactly the table's order (the order IAMF stores).
    def test_written_order_matches_the_table(self):
        source = self.source('7.1.4', 12, 'order.wav')
        plan = ic.classify_track(self.describe(source), facts())
        target, done = self.write(source, plan, 'order.mp4')
        self.assertEqual(done.returncode, 0, done.stderr)
        text = json.dumps(ic.read_file(FFPROBE, target)['stream_groups'][0])
        self.assertIn(ic.layer_text('7.1.4'), text)

    # Scenario: a file written with the sound streams in the WRONG order is rejected, for lossless and for Opus. FFmpeg
    # itself exits 0 for such a file, so a failure here means the check would let a scrambled file through.
    def test_misordered_file_must_fail(self):
        source = self.source('5.1', 6, 'mis.wav')
        for setting in ('follow', 'lossy'):
            with self.subTest(setting=setting):
                right = ic.classify_track(self.describe(source), facts(setting=setting))
                swapped = copy.deepcopy(right)
                swapped['substreams'][0], swapped['substreams'][1] = swapped['substreams'][1], swapped['substreams'][0]
                target, done = self.write(source, swapped, f'mis_{setting}.mp4')
                self.assertEqual(done.returncode, 0, 'FFmpeg is expected to accept the wrong order silently')
                result = self.check(source, target, right)
                self.assertFalse(result['ok'])
                self.assertTrue(result['problems'])
        # A single channel placed before the pairs.
        right = ic.classify_track(self.describe(source), facts())
        shifted = copy.deepcopy(right)
        shifted['substreams'] = [shifted['substreams'][2]] + shifted['substreams'][:2] + shifted['substreams'][3:]
        target, done = self.write(source, shifted, 'mis_single.mp4')
        if done.returncode == 0:
            self.assertFalse(self.check(source, target, right)['ok'])

    # Scenario: a silent output channel (all sound lost from one speaker) is caught in an Opus file.
    def test_lost_channel_is_caught(self):
        source = self.source('5.1', 6, 'lost.wav')
        plan = ic.classify_track(self.describe(source), facts(setting='lossy'))
        broken = copy.deepcopy(plan)
        # The centre stream is cut from the LFE-free silence of a channel that does not carry its tone: use LFE twice.
        broken['substreams'][2] = dict(broken['substreams'][3])
        target, done = self.write(source, broken, 'lost.mp4')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.check(source, target, plan)['ok'])

    # Scenario: odd lengths and the 44.1 and 96 kHz rates keep their length and sound. Lossless keeps the rate; Opus is 48 kHz.
    def test_odd_lengths_and_rates(self):
        for rate in (44100, 96000):
            source = self.source('7.1.4', 12, f'rate{rate}.wav', rate=rate, seconds=1.0007)
            for setting in ('follow', 'lossy'):
                with self.subTest(rate=rate, setting=setting):
                    plan = ic.classify_track(self.describe(source), facts(setting=setting))
                    target, done = self.write(source, plan, f'rate{rate}_{setting}.mp4')
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(self.check(source, target, plan)['problems'], [])
                    stored = int(self.describe(target)['sample_rate'])
                    self.assertEqual(stored, rate if setting == 'follow' else 48000)

    # Scenario: 16-bit FLAC in, FLAC substreams out, exact.
    def test_flac_16_bit(self):
        source = self.source('5.1', 6, 'f16.flac', codec='flac', extra=('-sample_fmt', 's16'))
        plan = ic.classify_track(self.describe(source), facts())
        self.assertEqual(plan['coding']['encoder'], 'flac')
        target, done = self.write(source, plan, 'f16.mp4')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.describe(target)['codec_name'], 'flac')
        self.assertTrue(self.check(source, target, plan)['ok'])

    # Scenario: TrueHD, DTS, AC-3 and E-AC-3 made by FFmpeg convert (lossless ones exact, the others as chosen).
    def test_compressed_sources(self):
        cases = [('truehd', 'thd', True, ('-strict', '-2')), ('dca', 'dts', False, ('-strict', '-2')),
                 ('ac3', 'ac3', False, ()), ('eac3', 'eac3', False, ())]
        for codec, extension, lossless, extra in cases:
            with self.subTest(codec=codec):
                source = self.source('5.1', 6, f'src_{codec}.{extension}', codec=codec, extra=extra, seconds=1.3)
                for setting in ('follow', 'lossless'):
                    plan = ic.classify_track(self.describe(source), facts(lossless=lossless, setting=setting))
                    self.assertTrue(plan['ok'], plan)
                    self.assertEqual(plan['kind'], 'exact' if lossless or setting == 'lossless' else 'small loss')
                    target, done = self.write(source, plan, f'{codec}_{setting}.mp4')
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(self.check(source, target, plan)['problems'], [])

    # Scenario: ambisonics (first and third order, read from an Opus family 2 file) become a scene and read back.
    def test_ambisonics(self):
        for order in (1, 3):
            count = (order + 1) ** 2
            inputs, labels = [], ''
            for number in range(count):
                inputs += ['-f', 'lavfi', '-i', f'sine=f={200 + number * 60}:d=1:r=48000']
                labels += f'[{number}]'
            source = self.folder / f'amb{order}.opus'
            subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex',
                            f'{labels}join=inputs={count}:channel_layout=ambisonic {order}[a]', '-map', '[a]', '-c:a',
                            'libopus', '-mapping_family', '2', str(source)], check=True)
            for setting in ('follow', 'lossless'):
                with self.subTest(order=order, setting=setting):
                    plan = ic.classify_track(self.describe(source), facts(lossless=False, ambisonic=True, setting=setting))
                    self.assertTrue(plan['ok'], plan)
                    self.assertTrue(plan['scene'])
                    target, done = self.write(source, plan, f'amb{order}_{setting}.mp4')
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(self.check(source, target, plan)['problems'], [])

    # Scenario: AAC is tried for real. This documents the measured result (FFmpeg 9.1 refuses it); if a later FFmpeg
    # accepts it, the test still passes, because AAC stays switched off by AAC_OFFERED (D-312).
    def test_aac_result_is_measured_and_not_offered(self):
        works = ic.aac_works(FFMPEG)
        self.assertIsInstance(works, bool)
        self.assertFalse(ic.AAC_OFFERED)
        refusal = ic.choose_coding(True, 24, 48000, 'lossy', 'aac', works)
        self.assertIn('refusal', refusal)

    # Scenario: with the reference decoder named by MEEDYA_IAMFDEC, a finished file also passes through it. Skipped when
    # no decoder is named, which is the normal case on a machine that has not built one.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_reads_the_file(self):
        source = self.source('5.1', 6, 'ref.wav')
        plan = ic.classify_track(self.describe(source), facts())
        target, done = self.write(source, plan, 'ref.mp4')
        self.assertEqual(done.returncode, 0, done.stderr)
        result = ic.verify_file(FFMPEG, FFPROBE, source, target, plan, ic.reference_decoder())
        self.assertIn('reference IAMF decoder', result['method'])
        self.assertEqual(result['problems'], [])


    # --- The real reference decoder (D-312). All skipped unless MEEDYA_IAMFDEC names a built iamfdec. ---

    # The finished file for one layout, the plan, and the result of the reference check. Returns (plan, problems, target).
    def reference_run(self, layout, count, rate=48000, setting='follow', codec='pcm_s24le', extra=(), name=None, seconds=1.0,
                      suffix='.wav'):
        source = self.source(layout, count, f'r_{name or layout}_{rate}_{setting}{suffix}', rate=rate, codec=codec, extra=extra,
                             seconds=seconds)
        plan = ic.classify_track(self.describe(source), facts(setting=setting, lossless=codec != 'libopus'))
        self.assertTrue(plan['ok'], plan)
        target, done = self.write(source, plan, f'r_{name or layout}_{rate}_{setting}.mp4')
        self.assertEqual(done.returncode, 0, done.stderr)
        return plan, source, target

    # Scenario: every offered layout at 44.1, 48 and 96 kHz, as 24-bit uncompressed sound, decodes bit for bit.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_lossless_every_layout_and_rate(self):
        counts = {'5.1': 6, '5.1(side)': 6, '7.1': 8, '3.1.2': 6, '5.1.2': 8, '5.1.4': 10, '7.1.2': 10, '7.1.4': 12}
        for rate in (44100, 48000, 96000):
            for layout, count in counts.items():
                with self.subTest(layout=layout, rate=rate):
                    plan, source, target = self.reference_run(layout, count, rate)
                    self.assertEqual(plan['coding']['codec'], 'pcm')
                    problems = ic.reference_problems(ic.reference_decoder(), target, plan, FFMPEG, source, 1.0)
                    self.assertEqual(problems, [])

    # Scenario: 16-bit FLAC (the other lossless coding) also decodes bit for bit.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_flac_16_bit(self):
        # A FLAC file holds at most 8 channels, so the 5.1 and 7.1 layouts are the ones a FLAC source can have.
        for rate in (44100, 48000, 96000):
            for layout, count in (('5.1', 6), ('7.1', 8)):
                with self.subTest(layout=layout, rate=rate):
                    plan, source, target = self.reference_run(layout, count, rate, codec='flac',
                                                              extra=('-sample_fmt', 's16'), name='flac', suffix='.flac')
                    self.assertEqual(plan['coding']['codec'], 'flac')
                    self.assertEqual(ic.reference_problems(ic.reference_decoder(), target, plan, FFMPEG, source, 1.0), [])

    # Scenario: every layout as Opus keeps its level and length through the reference decoder (Opus is stored at 48 kHz, so a
    # 44.1 kHz source is resampled and checked at 48 kHz).
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_opus_every_layout(self):
        counts = {'5.1': 6, '7.1': 8, '3.1.2': 6, '5.1.2': 8, '5.1.4': 10, '7.1.2': 10, '7.1.4': 12}
        for rate in (44100, 48000, 96000):
            for layout, count in counts.items():
                with self.subTest(layout=layout, rate=rate):
                    plan, source, target = self.reference_run(layout, count, rate, setting='lossy')
                    self.assertEqual(plan['coding']['codec'], 'opus')
                    problems = ic.reference_problems(ic.reference_decoder(), target, plan, FFMPEG, source, 1.0)
                    self.assertEqual(problems, [])

    # Scenario: an ambisonic scene (orders 1 to 3, uncompressed and Opus) plays with the right length and is not silent.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_ambisonics(self):
        for order in (1, 2, 3):
            count = (order + 1) ** 2
            inputs, labels = [], ''
            for number in range(count):
                inputs += ['-f', 'lavfi', '-i', f'sine=f={200 + number * 60}:d=1:r=48000']
                labels += f'[{number}]'
            source = self.folder / f'refamb{order}.opus'
            subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex',
                            f'{labels}join=inputs={count}:channel_layout=ambisonic {order}[a]', '-map', '[a]', '-c:a',
                            'libopus', '-mapping_family', '2', str(source)], check=True)
            for setting in ('follow', 'lossless'):
                with self.subTest(order=order, setting=setting):
                    plan = ic.classify_track(self.describe(source), facts(lossless=False, ambisonic=True, setting=setting))
                    self.assertTrue(plan['ok'], plan)
                    target, done = self.write(source, plan, f'refamb{order}_{setting}.mp4')
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(ic.reference_problems(ic.reference_decoder(), target, plan, FFMPEG, source, 1.0), [])

    # Scenario: a file written with its streams in the WRONG order must fail the reference check by itself, for lossless and
    # for Opus. FFmpeg accepts the wrong order silently; the decoder then plays the channels in the wrong places.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_reference_decoder_rejects_a_misordered_file(self):
        source = self.source('7.1', 8, 'refmis.wav')
        for setting in ('follow', 'lossy'):
            with self.subTest(setting=setting):
                right = ic.classify_track(self.describe(source), facts(setting=setting))
                swapped = copy.deepcopy(right)
                swapped['substreams'][0], swapped['substreams'][1] = swapped['substreams'][1], swapped['substreams'][0]
                target, done = self.write(source, swapped, f'refmis_{setting}.mp4')
                self.assertEqual(done.returncode, 0, done.stderr)
                problems = ic.reference_problems(ic.reference_decoder(), target, right, FFMPEG, source, 1.0)
                self.assertTrue(problems)

    # Scenario: the whole of `verify_file` with the real decoder catches a misordered file and passes a right one.
    @unittest.skipUnless(ic.reference_decoder(), 'MEEDYA_IAMFDEC does not name a reference IAMF decoder')
    def test_verify_file_uses_the_decoder_result(self):
        plan, source, target = self.reference_run('5.1', 6, name='vf')
        good = ic.verify_file(FFMPEG, FFPROBE, source, target, plan, ic.reference_decoder())
        self.assertTrue(good['ok'], good)
        bad = ic.verify_file(FFMPEG, FFPROBE, source, target, plan, ic.reference_decoder(),
                             reference_check=lambda *arguments: ['stand-in problem'])
        self.assertEqual(bad['problems'], ['stand-in problem'])


# A stand-in for the reference decoder: a small Python program that behaves the way the measured decoder does in one chosen
# way. `mode` is one of: 'zero' (exit 0, "Get 0 samples"), 'crash' (killed by a signal), 'slow' (never finishes in time),
# 'short-path' (acts like the real decoder: writes sound only when the output name is short and has no folder part, and
# its WAV header disagrees with what it reported, so a run that gets that far is recognisable), 'exit1' (exits 1).
STAND_IN = """#!/usr/bin/env python3
import os, signal, sys, time
mode = {mode!r}
arguments = sys.argv[1:]
if '-i' in arguments or '-o1' in arguments:
    print('codec capability: iamf.005.005.ipcm;iamf.005.005.Opus;iamf.005.005.fLaC' + {extra!r})
    if '-o1' in arguments:
        sys.exit(0)
output = arguments[arguments.index('-o3') + 1]
if mode == 'crash':
    os.kill(os.getpid(), signal.SIGKILL)  # a signal death without a macOS crash report (SIGSEGV pops "Python quit unexpectedly")
if mode == 'slow':
    time.sleep(60)
if mode == 'exit1':
    sys.exit(1)
if mode == 'zero' or len(output.encode()) >= 128 or '/' in output:
    sys.stderr.write('===================== Get 0 frames\\n===================== Get 0 samples\\n')
    sys.exit(0)
with open(output, 'wb') as handle:
    handle.write(b'RIFF' + (36).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little') + (1).to_bytes(2, 'little')
                 + (6).to_bytes(2, 'little') + (48000).to_bytes(4, 'little') + (864000).to_bytes(4, 'little')
                 + (18).to_bytes(2, 'little') + (24).to_bytes(2, 'little') + b'data' + (100).to_bytes(4, 'little') + bytes(100))
sys.stderr.write('===================== Get 50 samples\\n')
sys.exit(0)
"""

# The smallest plan `reference_problems` reads before it reaches FFmpeg.
STAND_IN_PLAN = {'scene': False, 'layout': '5.1', 'track': 0, 'sourceRate': 48000,
                 'coding': {'rate': 48000, 'lossless': True, 'codec': 'pcm'},
                 'substreams': [{'channels': ['FL', 'FR'], 'source': ['FL', 'FR']}]}


# The reference check's handling of a decoder that fails in the ways the real one does (D-312), with stand-in programs.
class ReferenceStandInTests(unittest.TestCase):
    # One scratch folder per test.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    # A stand-in decoder file in the given mode; returns its path.
    def stand_in(self, mode, extra=''):
        path = self.folder / f'iamfdec_{mode}'
        path.write_text(STAND_IN.format(mode=mode, extra=extra))
        path.chmod(0o755)
        return str(path)

    # Scenario: the real decoder exits 0 and prints "Get 0 samples" when it cannot play a file; that is a failure.
    def test_exit_zero_with_no_samples_fails(self):
        problems = ic.reference_problems(self.stand_in('zero'), '/x/in.mp4', STAND_IN_PLAN, 'ffmpeg', '/x/s.wav')
        self.assertEqual(len(problems), 1)
        self.assertIn('wrote no sound', problems[0])

    # Scenario: a decoder that crashes means the check could not run, which also fails the job.
    def test_crash_fails_as_could_not_run(self):
        problems = ic.reference_problems(self.stand_in('crash'), '/x/in.mp4', STAND_IN_PLAN, 'ffmpeg', '/x/s.wav')
        self.assertEqual(len(problems), 1)
        self.assertIn('could not run', problems[0])

    # Scenario: an error exit code fails; a decoder that cannot be started fails; one that never ends is stopped.
    def test_error_exit_missing_program_and_timeout_fail(self):
        for decoder, wording in ((self.stand_in('exit1'), 'could not run'), (str(self.folder / 'nothing'), 'could not be started')):
            with self.subTest(wording=wording):
                problems = ic.reference_problems(decoder, '/x/in.mp4', STAND_IN_PLAN, 'ffmpeg', '/x/s.wav')
                self.assertEqual(len(problems), 1)
                self.assertIn(wording, problems[0])
        problems = ic.reference_problems(self.stand_in('slow'), '/x/in.mp4', STAND_IN_PLAN, 'ffmpeg', '/x/s.wav', timeout=1)
        self.assertEqual(len(problems), 1)
        self.assertIn('took too long', problems[0])

    # Scenario: the real decoder cuts output paths at 128 bytes. The check must give it a short, folder-free output name
    # whatever the length of the finished file's path, and a sound file whose header disagrees with what the decoder
    # reported is refused.
    def test_output_path_stays_short_and_a_mismatched_wav_fails(self):
        long_input = '/very/long/' + 'folder_name_' * 20 + '/in.mp4'
        problems = ic.reference_problems(self.stand_in('short-path'), long_input, STAND_IN_PLAN, 'ffmpeg', '/x/s.wav')
        self.assertEqual(len(problems), 1)
        # Reaching this message means the decoder was handed a short name (a long one makes the stand-in report no samples).
        self.assertIn('does not match what it reported', problems[0])
        command = ic.reference_command('/d/iamfdec', long_input, ic.CHECK_WAV_NAME, 1, 48000)
        self.assertLess(len(command[command.index('-o3') + 1].encode()), 128)

    # Scenario: the decoder's own odd spellings are kept: -s attached to its number, -d as a separate argument.
    def test_command_spellings(self):
        command = ic.reference_command('/d/iamfdec', '/x/in.mp4', 'c.wav', 9, 96000)
        self.assertIn('-s9', command)
        self.assertEqual(command[command.index('-d') + 1], '24')
        self.assertIn('-disable_limiter', command)
        self.assertEqual(command[-1], '/x/in.mp4')

    # Scenario: not enough free space for the decoded sound stops the check before it starts, and says so.
    def test_not_enough_space_fails_before_running(self):
        decoder = self.stand_in('short-path')
        problems = ic.reference_problems(decoder, '/x/in.mp4', STAND_IN_PLAN, 'ffmpeg', '/x/s.wav', seconds=1e9)
        self.assertEqual(len(problems), 1)
        self.assertIn('free space', problems[0])

    # Scenario: every layout the app offers has a decoder setting and a channel order of the right length.
    def test_decoder_tables_cover_every_layout(self):
        for layout in ic.LAYOUTS:
            with self.subTest(layout=layout):
                self.assertIn(layout, ic.DECODER_LAYOUT_IDS)
                self.assertEqual(sorted(ic.DECODER_CHANNEL_ORDER[layout]), sorted(ic.layout_channels(layout)))

    # Scenario: the capability word needs the program AND a self-report with Opus, FLAC and PCM and no AAC (mp4a).
    def test_self_report_decides_the_check_capability(self):
        good = self.stand_in('zero')
        with_aac = self.stand_in('exit1', extra=';iamf.005.005.mp4a.40.2')
        self.assertTrue(ic.decoder_self_report_ok(good))
        self.assertFalse(ic.decoder_self_report_ok(with_aac))
        self.assertFalse(ic.decoder_self_report_ok(str(self.folder / 'nothing')))
        self.assertEqual(ic.checked_decoder({ic.REFERENCE_ENVIRONMENT: good}, ()), good)
        self.assertIsNone(ic.checked_decoder({ic.REFERENCE_ENVIRONMENT: with_aac}, ()))
        self.assertIsNone(ic.checked_decoder({}, ()))


# The decoder's WAV header holds the sound length in 32 bits, which wraps at 4 GiB (a long film). Nothing here makes a big file.
class WavSizeTests(unittest.TestCase):
    # Writes a small 24-bit WAV whose header states `declared` bytes of sound but which holds `actual` bytes.
    def wav(self, folder, declared, actual, channels=2, rate=48000):
        head = (b'RIFF' + (36 + declared).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little')
                + (1).to_bytes(2, 'little') + channels.to_bytes(2, 'little') + rate.to_bytes(4, 'little')
                + (rate * channels * 3).to_bytes(4, 'little') + (channels * 3).to_bytes(2, 'little') + (24).to_bytes(2, 'little')
                + b'data' + declared.to_bytes(4, 'little'))
        path = os.path.join(folder, 'c.wav')
        with open(path, 'wb') as handle:
            handle.write(head + bytes(range(256)) * (actual // 256) + bytes(actual % 256))
        return path

    # Scenario: a header that wrapped at 4 GiB gives the file's own length; an honest or a damaged header is left alone.
    def test_true_data_size(self):
        big = 5 * 2 ** 30
        wrapped = big % 2 ** 32
        self.assertEqual(ic.true_data_size(wrapped, 44, 44 + big), big)
        self.assertEqual(ic.true_data_size(1000, 44, 44 + 1000), 1000)
        # A header that is not a wrapped copy of the real length is never trusted over the file, and never inflated.
        self.assertEqual(ic.true_data_size(1000, 44, 44 + 999), 1000)
        self.assertEqual(ic.true_data_size(1000, 44, 44 + 2000), 1000)
        # Exactly 4 GiB wraps to 0.
        self.assertEqual(ic.true_data_size(0, 44, 44 + 2 ** 32), 2 ** 32)

    # Scenario: wav_info reports the wrapped size from the file length (file size faked, no big file is made).
    def test_wav_info_uses_the_file_length(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.wav(folder, 600, 600)
            self.assertEqual(ic.wav_info(path)['data'], 600)
            with unittest.mock.patch.object(os.path, 'getsize', return_value=44 + 600 + 2 ** 32):
                self.assertEqual(ic.wav_info(path)['data'], 600 + 2 ** 32)

    # Scenario: FFmpeg is given the WAV as plain 24-bit sound with the header skipped, with explicit rate and channels.
    def test_wav_input_arguments_skip_the_header(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.wav(folder, 600, 600, channels=6, rate=96000)
            args = ic.wav_input_args(path)
            self.assertEqual(args, ['-f', 's24le', '-ar', '96000', '-ac', '6', '-skip_initial_bytes', '44', '-i', path])
            with open(path, 'wb') as handle:
                handle.write(b'not a wav')
            with self.assertRaises(RuntimeError):
                ic.wav_input_args(path)

    # Scenario: with a header that states a wrong length, FFmpeg still hashes every sample, because it ignores the header.
    @unittest.skipUnless(FFMPEG, 'FFmpeg is needed')
    def test_wrong_header_length_does_not_change_the_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            clean = self.wav(folder, 6 * 3 * 1000, 6 * 3 * 1000, channels=6)
            first = ic.channel_hashes(FFMPEG, clean, 0, ['pan=mono|c0=c0', 'pan=mono|c0=c5'], ic.wav_input_args(clean))
            os.rename(clean, os.path.join(folder, 'clean.wav'))
            broken = self.wav(folder, 8, 6 * 3 * 1000, channels=6)
            second = ic.channel_hashes(FFMPEG, broken, 0, ['pan=mono|c0=c0', 'pan=mono|c0=c5'], ic.wav_input_args(broken))
            self.assertEqual(first, second)
            self.assertEqual(len(first), 2)


# The one-track choice from the main or original language, lossless before lossy (D-392), on made-up probe data.
class ChoiceTests(unittest.TestCase):
    # A sound track in a language, with optional disposition flags and tags.
    def track(self, index, language, codec='truehd', layout='5.1(side)', channels=6, lossless=True, flags=None, tags=None):
        extra = {'tags': dict({'language': language}, **(tags or {})), 'disposition': flags or {}}
        return (stream(codec=codec, index=index, layout=layout, channels=channels, **extra), facts(lossless=lossless))

    # Scenario: the track marked original wins over a higher-speaker track in another language, and the line says why.
    def test_original_mark_wins(self):
        english = self.track(0, 'eng', flags={'original': 1})
        french = self.track(1, 'fra', layout='7.1', channels=8, flags={'default': 1})
        result = ic.choose_track([french, english])
        self.assertEqual(result['chosen']['track'], 0)
        self.assertEqual(result['why'], 'IAMF track: ENG 5.1 TrueHD (original language, lossless)')
        # The MeedyaMeta track mark as a tag counts the same.
        tagged = self.track(0, 'eng', tags={'MeedyaMeta:isOriginal': 'yes'})
        self.assertEqual(ic.choose_track([french, tagged])['chosen']['track'], 0)

    # Scenario: with no mark, the default sound track's language is used; with no default, the first track's.
    def test_default_track_language(self):
        english = self.track(0, 'eng', layout='7.1', channels=8)
        french = self.track(1, 'fra', flags={'default': 1})
        result = ic.choose_track([english, french])
        self.assertEqual(result['chosen']['track'], 1)
        self.assertIn('main language', result['why'])
        self.assertEqual(ic.choose_track([english, self.track(1, 'fra')])['chosen']['track'], 0)

    # Scenario: lossless beats lossy inside a language even with fewer speakers; lossy is chosen only when no lossless exists.
    def test_lossless_before_lossy(self):
        lossy = self.track(0, 'eng', codec='ac3', layout='7.1', channels=8, lossless=False)
        lossless = self.track(1, 'eng', layout='5.1(side)', channels=6)
        self.assertEqual(ic.choose_track([lossy, lossless])['chosen']['track'], 1)
        result = ic.choose_track([lossy])
        self.assertEqual(result['chosen']['track'], 0)
        self.assertIn('lossy)', result['why'])

    # Scenario: ties go to the most speakers, then the first in file order.
    def test_ties(self):
        six = self.track(0, 'eng')
        eight = self.track(1, 'eng', layout='7.1', channels=8)
        self.assertEqual(ic.choose_track([six, eight])['chosen']['track'], 1)
        self.assertEqual(ic.choose_track([six, self.track(1, 'eng')])['chosen']['track'], 0)

    # Scenario: a main language with no usable track falls back to another language, and the line says so.
    def test_fallback_other_language(self):
        english = self.track(0, 'eng', layout='stereo', channels=2, flags={'original': 1})
        french = self.track(1, 'fra')
        result = ic.choose_track([english, french])
        self.assertEqual(result['chosen']['track'], 1)
        self.assertIn('another language was used', result['why'])
        self.assertEqual(len(result['refusals']), 1)

    # Scenario: only one track is ever chosen, and a file with only stereo gets none.
    def test_one_track_and_stereo_only(self):
        result = ic.choose_track([self.track(0, 'eng'), self.track(1, 'fra'), self.track(2, 'deu')])
        self.assertEqual(result['chosen']['track'], 0)
        none = ic.choose_track([self.track(0, 'eng', layout='stereo', channels=2)])
        self.assertFalse(none['available'])
        self.assertIsNone(none['why'])

    # Scenario (D-393): spatial sound beats a higher plain count when the speaker-mix copy is allowed.
    def test_spatial_beats_plain(self):
        plain = self.track(0, 'eng', layout='7.1', channels=8)
        atmos = (stream(codec='truehd', index=1, layout='5.1(side)', channels=6, profile='Dolby TrueHD + Dolby Atmos',
                        tags={'language': 'eng'}, disposition={}), facts(approximate=True))
        self.assertEqual(ic.choose_track([plain, atmos])['chosen']['track'], 1)

    # Scenario (D-393): among lossy tracks with the same channel count the higher source bit rate wins.
    def test_bit_rate_breaks_lossy_tie(self):
        low = (stream(codec='ac3', index=0, bits=0, tags={'language': 'eng'}, disposition={}, bit_rate='384000'),
               facts(lossless=False))
        high = (stream(codec='eac3', index=1, bits=0, tags={'language': 'eng'}, disposition={}, bit_rate='640000'),
                facts(lossless=False))
        self.assertEqual(ic.choose_track([low, high])['chosen']['track'], 1)

    # Scenario (D-393): a commentary track is never chosen, even when it is lossless 7.1 and the main track is smaller.
    def test_commentary_never_chosen(self):
        commentary = self.track(0, 'eng', layout='7.1', channels=8, flags={'comment': 1})
        main = self.track(1, 'eng', codec='ac3', lossless=False)
        result = ic.choose_track([commentary, main])
        self.assertEqual(result['chosen']['track'], 1)
        self.assertEqual(len(result['refusals']), 1)
        self.assertFalse(ic.choose_track([commentary])['available'])

    # Scenario: a language-name function turns the code into a name.
    def test_language_name(self):
        result = ic.choose_track([self.track(0, 'eng', flags={'original': 1})], lambda code: 'English')
        self.assertEqual(result['why'], 'IAMF track: English 5.1 TrueHD (original language, lossless)')


# One test for DTS-UHD across the app (D-310): the creation code asks the same question as the rest.
class DtsUhdAgreementTests(unittest.TestCase):
    def test_same_answer_as_dts_variant(self):
        import dts_variant
        for item in ({'codec_tag_string': 'dtsx', 'codec_name': 'dts'}, {'codec_tag_string': 'dtsy'}, {'codec_name': 'dts', 'profile': 'DTS-HD MA'},
                     {'codec_name': 'dts', 'profile': 'DTS-HD MA + DTS:X'}, {'codec_name': 'dtsuhd'}):
            with self.subTest(item=item):
                self.assertEqual(ic.is_dts_uhd(item), dts_variant.is_dts_uhd(item))
        self.assertTrue(ic.is_dts_uhd({'codec_tag_string': 'dtsx'}))
        self.assertFalse(ic.is_dts_uhd({'codec_name': 'dts', 'profile': 'DTS-HD MA'}))


if __name__ == '__main__':
    unittest.main()
