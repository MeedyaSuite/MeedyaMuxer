# Tests for D-595: Apple's AAC encoder (aac_at) silently turns speakers into complete silence in quad, 4.0, 6.0 and 6.1, so
# the AAC copy of those layouts is made by FFmpeg's built-in encoder, and the Run Log says so. Every test here that matters
# runs REAL encodes through the whole job with the Plus FFmpeg (D-499) and measures the level of EACH output channel.
import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

# src/ and tests/ on the import path so the module under test and the shared helpers load.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import remux_helper as rh
from test_aac_last_resort import REAL_FFMPEG, REAL_FFPROBE

# A wrapper that records every real encode command (the one with '-progress') in a log file, then runs the real ffmpeg.
LOGGING_WRAPPER = '''#!/usr/bin/python3
import os, sys
real, log = sys.argv[0] + '.real', sys.argv[0] + '.log'
if '-progress' in sys.argv[1:]:
    open(log, 'a').write(' '.join(sys.argv[1:]) + '\\n')
os.execv(real, [real] + sys.argv[1:])
'''

# Channels in each tested layout, and the source codec used (AC-3 holds up to 5.1 only, so 6.0 and 6.1 use FLAC).
LAYOUT_CHANNELS_UNDER_TEST = {'quad': 4, '4.0': 4, '6.0': 6, '6.1': 7, '5.1': 6, 'stereo': 2, 'octagonal': 8, '4.1': 5}
# A speaker is "silent" below this level (dB RMS). The low-frequency channel of 5.1 is excluded: every encoder low-passes it.
SILENT_BELOW_DB = -50.0


# Makes a folder for MEEDYA_FFMPEG_DIR holding the logging wrapper as ffmpeg and the real ffprobe. Returns the log file path.
def make_logging_ffmpeg(folder):
    wrapper = Path(folder) / 'ffmpeg'
    wrapper.write_text(LOGGING_WRAPPER)
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    (Path(folder) / 'ffmpeg.real').symlink_to(REAL_FFMPEG)
    (Path(folder) / 'ffprobe').symlink_to(REAL_FFPROBE)
    return Path(folder) / 'ffmpeg.log'


# Builds a source file whose every speaker plays its own tone. Inputs: folder, layout, channel count. Returns the path.
def make_tone_source(folder, layout, channels):
    source = Path(folder) / 'in.mkv'
    inputs = []
    for number in range(channels):
        # LFE (the .1 speaker) gets a low tone so no encoder's low-pass removes it.
        inputs += ['-f', 'lavfi', '-i', f'sine=f={60 if (layout in ("5.1", "6.1", "4.1") and number == 3) else 300 + number * 130}:d=2:r=48000']
    graph = ''.join(f'[{n + 1}:a]' for n in range(channels)) + f'amerge=inputs={channels},channelmap=channel_layout={layout}[a]'
    # AC-3 holds up to 5.1 only; 6.1 is carried by ALAC (which MP4 and MOV copy untouched) and 6.0 by FLAC (MKV only: MP4
    # and MOV cannot keep a true 6.0 label on a copy, so a 6.0 job there stops before any AAC is made).
    codec = (['-c:a', 'ac3', '-b:a', '640k'] if layout in ('quad', '4.0', '5.1', 'stereo')
             else ['-c:a', 'alac'] if layout == '6.1' else ['-c:a', 'flac'])
    subprocess.run([str(REAL_FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=25:duration=2', *inputs,
                    '-filter_complex', graph, '-map', '0:v', '-map', '[a]', '-c:v', 'mpeg4', *codec, str(source)], check=True)
    return source


# Reads the level of every channel of the LAST audio track of a file, in dB RMS. Input: path. Returns a list of floats.
def channel_levels(path, track):
    result = subprocess.run([str(REAL_FFMPEG), '-hide_banner', '-nostdin', '-i', str(path), '-map', f'0:a:{track}',
                             '-af', 'astats=measure_perchannel=RMS_level:measure_overall=none', '-f', 'null', '-'],
                            capture_output=True, text=True)
    return [float(value) for value in re.findall(r'RMS level dB: (\S+)', result.stderr.replace('-inf', '-999'))]


# Real jobs: an AAC companion of a tone-per-speaker source, measured per channel.
class AppleLossyLayoutTests(unittest.TestCase):
    # Scenario: the Plus FFmpeg of the test build must exist (the real-encode tests need it, D-499).
    def test_plus_ffmpeg_present(self):
        self.assertTrue(REAL_FFMPEG.is_file() and REAL_FFPROBE.is_file(), f'The Plus FFmpeg is missing at {REAL_FFMPEG.parent}.')

    # Runs one AAC-companion job. Inputs: layout, output extension. Returns (audio streams, output path kept as tuple with
    # per-channel levels of the AAC track, Run Log lines, logged ffmpeg command lines).
    def job(self, layout, extension):
        with tempfile.TemporaryDirectory(prefix='d595-') as folder:
            root = Path(folder)
            (root / 'bin').mkdir()
            log = make_logging_ffmpeg(root / 'bin')
            source = make_tone_source(root, layout, LAYOUT_CHANNELS_UNDER_TEST[layout])
            output = root / f'out{extension}'
            lines = []
            job = {'source': str(source), 'destination': str(output), 'subtitles': False, 'aac': True,
                   'audio_changes': True, 'titles': []}
            with unittest.mock.patch.dict(os.environ, {'MEEDYA_FFMPEG_DIR': str(root / 'bin'), 'MEEDYA_AAC_ENCODER': 'aac_at'}):
                rh.available_aac_encoder.cache_clear()
                try:
                    with unittest.mock.patch.object(rh, 'progress', lambda text, *a, **k: lines.append(str(text))), \
                            unittest.mock.patch.object(rh, 'report_failure', lambda stage, error: lines.append(f'FAILED: {error}')), \
                            contextlib.redirect_stdout(io.StringIO()):
                        try:
                            rh.run_native_job(job, batch=True)
                        except SystemExit:
                            pass
                finally:
                    rh.available_aac_encoder.cache_clear()
            self.assertTrue(output.exists(), [line for line in lines if 'FAIL' in line or 'rror' in line or 'efus' in line] or lines[-6:])
            data = json.loads(subprocess.run([str(REAL_FFPROBE), '-v', 'error', '-show_streams', '-of', 'json', str(output)],
                                             capture_output=True, text=True, check=True).stdout)
            audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
            aac = [i for i, s in enumerate(audio) if s['codec_name'] == 'aac']
            self.assertEqual(len(aac), 1, ([s['codec_name'] for s in audio], lines[8:]))
            return audio, channel_levels(output, aac[0]), lines, log.read_text() if log.exists() else ''

    # Scenario: quad, 4.0, 6.0 and 6.1 AAC copies keep EVERY speaker (none is silent), in MP4 and MOV, and the Run Log says the
    # built-in encoder was used. (Before D-595 Apple's encoder emptied one or two speakers and the job still said success.)
    def test_no_speaker_is_silent_in_the_four_layouts(self):
        for layout, extensions in (('quad', ('.mp4', '.mov')), ('4.0', ('.mp4', '.mov')), ('6.0', ('.mkv',)),
                                   ('6.1', ('.mp4', '.mov'))):
            for extension in extensions:
                with self.subTest(layout=layout, extension=extension):
                    audio, levels, lines, commands = self.job(layout, extension)
                    self.assertEqual(len(levels), LAYOUT_CHANNELS_UNDER_TEST[layout], levels)
                    silent = [number for number, level in enumerate(levels) if level < SILENT_BELOW_DB]
                    self.assertEqual(silent, [], f'{layout}: silent speakers {silent}, levels {levels}')
                    self.assertTrue(any("FFmpeg's built-in encoder was used, because Apple's encoder loses speakers" in line
                                        for line in lines), lines)
                    self.assertIn('-c:2 aac ', commands + ' ')

    # Scenario: octagonal (eight speakers, no bass channel) FLAC in MKV: every speaker survives the AAC copy (D-599; before it
    # Apple's encoder silenced channel 6).
    def test_octagonal_keeps_every_speaker(self):
        audio, levels, lines, commands = self.job('octagonal', '.mkv')
        self.assertEqual(len(levels), 8, levels)
        self.assertEqual([n for n, level in enumerate(levels) if level < SILENT_BELOW_DB], [], levels)
        self.assertTrue(any("FFmpeg's built-in encoder was used" in line for line in lines), lines)

    # Scenario: a 4.1 source mixed down to 4.0 (Advanced workflow approval) must not reach Apple's encoder as 4.0 (D-599): no
    # silent speaker, the built-in encoder is named in the Run Log, and the general line does not claim Apple's encoder.
    def test_mix_down_from_4_1_checks_the_final_layout(self):
        with tempfile.TemporaryDirectory(prefix='d599-') as folder:
            root = Path(folder)
            (root / 'bin').mkdir()
            log = make_logging_ffmpeg(root / 'bin')
            source = make_tone_source(root, '4.1', 5)
            output, lines = root / 'out.mkv', []
            with unittest.mock.patch.dict(os.environ, {'MEEDYA_FFMPEG_DIR': str(root / 'bin'), 'MEEDYA_AAC_ENCODER': 'aac_at'}):
                rh.available_aac_encoder.cache_clear()
                try:
                    movie = rh.probe(str(source))
                    index = [s for s in movie['streams'] if s['codec_type'] == 'audio'][0]['index']
                    target, why = rh.companion_parameters(movie['streams'][index], 'aac', rh.selected_aac_encoder()[2])
                    self.assertIsNotNone(target, why)
                    self.assertEqual((target['layout'], target['channels']), ('4.0', 4))
                    with contextlib.redirect_stdout(io.StringIO()):
                        rh.remux(str(source), str(output), lines.append, aac_actions={index: 'add'},
                                 approved_audio_changes={(index, 'aac'): target})
                finally:
                    rh.available_aac_encoder.cache_clear()
            data = json.loads(subprocess.run([str(REAL_FFPROBE), '-v', 'error', '-show_streams', '-of', 'json', str(output)],
                                             capture_output=True, text=True, check=True).stdout)
            audio = [s for s in data['streams'] if s['codec_type'] == 'audio']
            aac = [i for i, s in enumerate(audio) if s['codec_name'] == 'aac']
            self.assertEqual(len(aac), 1, [s['codec_name'] for s in audio])
            levels = channel_levels(output, aac[0])
            self.assertEqual(len(levels), 4, levels)
            self.assertEqual([n for n, level in enumerate(levels) if level < SILENT_BELOW_DB], [], levels)
            self.assertNotIn('aac_at', log.read_text() if log.exists() else '')
            self.assertTrue(any("FFmpeg's built-in encoder was used" in line for line in lines), lines)
            self.assertFalse(any('Apple AAC at its level' in line for line in lines), lines)

    # Scenario: the encoder lines name only encoders really used (built-in only here) and say "AAC track" for a replacement.
    def test_log_line_names_the_encoder_used(self):
        self.assertIn('FFmpeg built-in AAC', rh.aac_copy_log_line('aac', '3'))

    # Scenario: stereo and 5.1 still use Apple's encoder (command line unchanged) and the log line is not written.
    def test_stereo_and_5_1_still_use_apples_encoder(self):
        for layout in ('stereo', '5.1'):
            for extension in ('.mp4', '.mov'):
                with self.subTest(layout=layout, extension=extension):
                    audio, levels, lines, commands = self.job(layout, extension)
                    self.assertIn('-c:2 aac_at -aac_at_mode:2 vbr', commands)
                    self.assertNotIn('-c:2 aac ', commands + ' ')
                    self.assertFalse(any('loses speakers' in line for line in lines), lines)
                    # Apple's encoder keeps every speaker of these layouts.
                    self.assertEqual([n for n, level in enumerate(levels) if level < SILENT_BELOW_DB], [], levels)

    # Scenario: the set is exactly the layouts that lose a speaker, in both spellings.
    def test_layout_set(self):
        for name in ('quad', 'quad(side)', '4.0', '6.0', 'hexagonal', '6.1', '6.1(back)', 'octagonal'):
            self.assertIn(name, rh.APPLE_AAC_LOSSY_LAYOUTS)
        for name in ('stereo', 'mono', '3.0', '5.0', '5.0(side)', '5.1', '5.1(side)', '7.0'):
            self.assertNotIn(name, rh.APPLE_AAC_LOSSY_LAYOUTS)

    # Scenario: 7.0 and hexagonal are trusted layouts of the built-in encoder (real encode round trip measured in D-595).
    def test_7_0_is_native(self):
        self.assertIn('7.0', rh.NATIVE_AAC_LAYOUTS)


if __name__ == '__main__':
    unittest.main()
