# Tests for src/iamf_create.py: the layout rules, refusals, sound coding, command and checks of the IAMF copy (D-309).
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

# src/ first on the import path so the module under test loads.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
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
            (stream(codec='dts', profile='DTS-UHD'), facts(), 'DTS-UHD'),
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
            self.assertTrue(result['refusal'].startswith('track 2 cannot be converted'))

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
        self.assertIn('Opus compression at 128 kbit/s', only['chosen']['statement'])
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
        self.assertEqual(command[command.index('-b:a:0') + 1], '128k')
        self.assertEqual(command[command.index('-b:a:3') + 1], '64k')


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


if __name__ == '__main__':
    unittest.main()
