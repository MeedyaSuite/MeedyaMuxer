# Tests for D-612: the second review of D-603 (names with PCM in them, track order, unreadable edit lists, hidden sound, plain failure words).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: run_native_job, sort_planned_audio, trimmed_sound, store_joined_deep_pcm and peak_above_full_scale are run on small generated
# clips with the FFmpeg on PATH. A missing encoder FAILS the test: nothing is skipped (D-499).
# Test framework: https://docs.python.org/3/library/unittest.html
"""Deep PCM after the second review: PCM in track names, track order, unreadable edit lists, hidden sound, plain failure words."""
import contextlib
import errno
import io
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import remux_helper as worker  # noqa: E402
from test_deep_pcm_storage import make_movie, audio_tracks  # noqa: E402
from test_deep_pcm_review611 import run_job, kinds  # noqa: E402

NAMES = ('LPCM 2.0 Main', 'PCM', 'LPCM 2.0 / 48 kHz / 2304 kbps / 24-bit', 'Director', '24-bit stereo')
TRIM = {'start': '1', 'end': '3', 'acceptedLosses': ['device software version']}


# Give a copy of `source` a sound track title. Inputs: source, new path, title. Runs ffmpeg (a stream copy).
def titled(source, path, title):
    """`source` copied to `path` with the first sound track titled `title`."""
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(source), '-map', '0', '-c', 'copy', '-metadata:s:a:0', f'title={title}',
                    str(path)], check=True, capture_output=True)
    return Path(path)


# Run a join job with the Run Log out of the way. Inputs: folder, job dict, optional patcher. Output: (exit code, printed text).
def run_join(base, job, patcher=None):
    """The real join runner; the exit code is 0 for a saved file."""
    text, code = io.StringIO(), 0
    with mock.patch.object(worker, 'start_run_log', return_value=(base / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
            (patcher or contextlib.nullcontext()), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        try:
            worker.run_join_job(job)
        except SystemExit as error:
            code = error.code or 0
    return code, text.getvalue()


# The overall peak level of an audio track, in dB. Inputs: path, track number among the audio tracks.
def peak_db(path, number):
    """Peak level of the `number`-th sound track, from FFmpeg's astats."""
    text = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-i', str(path), '-map', f'0:a:{number}', '-c:a', 'pcm_f32le',
                           '-af', 'astats=measure_perchannel=none:measure_overall=Peak_level', '-f', 'null', '-'],
                          capture_output=True, text=True).stderr
    return float(text.split('Peak level dB:')[-1].split()[0])


class NamesWithPcmTests(unittest.TestCase):
    """S1: a name with PCM or LPCM in it saves to MKV, whole or trimmed, with either setting, and in the other directions too."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='deep612-names-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.plain = make_movie(cls.base / 'plain.mov', 'pcm_s24le', seconds=4, kind='sine')

    def save(self, source, name, **more):
        """Run the job to `name`; the exit code, log and path are returned."""
        destination = self.base / name
        if destination.exists():
            destination.unlink()
        code, log = run_job(source, destination, **more)
        return code, log, destination

    def test_mp4_and_mov_names_save_to_mkv(self):
        for extension in ('.mov', '.mp4'):
            for number, title in enumerate(NAMES):
                source = titled(self.plain, self.base / f'n{number}{extension}', title)
                for setting in ('compress', 'keep'):
                    for more in ({}, {'trim': TRIM, 'accept_metadata_loss': ['device software version']}):
                        code, log, destination = self.save(source, 'out.mkv', deep_pcm=setting, **more)
                        self.assertEqual(code, 0, (extension, title, setting, bool(more), log[-900:]))
                        self.assertEqual(kinds(destination)[0][0], 'flac' if setting == 'compress' else 'pcm_s24le')

    def test_mkv_title_to_mp4_keep_and_back(self):
        source = titled(make_movie(self.base / 'src.mkv', 'pcm_s24le', seconds=2, kind='sine'), self.base / 'titled.mkv', 'LPCM 2.0 Main')
        code, log, middle = self.save(source, 'mid.mp4', deep_pcm='keep')
        self.assertEqual(code, 0, log[-900:])
        code, log, back = self.save(middle, 'back.mkv')
        self.assertEqual(code, 0, log[-900:])
        self.assertEqual(kinds(back)[0][0], 'flac')

    def test_mkv_to_mkv_renames_the_names_it_expects(self):
        source = titled(make_movie(self.base / 'm.mkv', 'pcm_s24le', seconds=2, kind='sine'), self.base / 'mt.mkv', 'LPCM 2.0 Main')
        code, log, destination = self.save(source, 'mm.mkv')
        self.assertEqual(code, 0, log[-900:])
        self.assertEqual(kinds(destination)[0][0], 'flac')

    def test_mov_clips_with_such_names_join_to_mkv_as_flac(self):
        first = titled(self.plain, self.base / 'j1.mov', 'LPCM 2.0 Main')
        second = titled(make_movie(self.base / 'p2.mov', 'pcm_s24le', seconds=2, kind='sine'), self.base / 'j2.mov', 'LPCM 2.0 Main')
        destination = self.base / 'joined.mkv'
        code, text = run_join(self.base, {'sources': [str(first), str(second)], 'destination': str(destination), 'trims': [{}, {}],
                                          'acceptDetailLoss': True})
        self.assertEqual(code, 0, text[-900:])
        self.assertEqual(kinds(destination)[0][0], 'flac', text[-900:])
        self.assertNotIn('lost or changed its', text)


class TrackOrderTests(unittest.TestCase):
    """Items 1 and 2: stored deep PCM is the original's own sound, not an added copy, so it keeps its place."""

    def test_stored_deep_pcm_keeps_its_place_in_the_plan(self):
        pcm = {'index': 1, 'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 2, 'tags': {}}
        flac = {'index': 2, 'codec_type': 'audio', 'codec_name': 'flac', 'channels': 2, 'tags': {}}
        again, _ = worker.sort_planned_audio([(pcm, 'flac', True), (flac, '', True)], {0: {'channels': 2, 'deep_pcm': True}})
        self.assertEqual([entry[0]['index'] for entry in again], [1, 2])

    def test_ordinary_saves_keep_the_source_order(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-order-'))
        self.addCleanup(shutil.rmtree, base, True)
        # Track one is the louder one, so the order can be read from the peaks.
        for first, second in (('pcm_s24le', 'flac'), ('pcm_f32le', 'pcm_s24le')):
            source = base / f'{first}.mkv'
            subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=4',
                            '-f', 'lavfi', '-i', 'aevalsrc=exprs=0.5*sin(2*PI*300*t)|0.5*sin(2*PI*437*t):s=48000:d=4:c=stereo',
                            '-f', 'lavfi', '-i', 'aevalsrc=exprs=0.1*sin(2*PI*500*t)|0.1*sin(2*PI*637*t):s=48000:d=4:c=stereo',
                            '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a:0', first, '-c:a:1', second,
                            '-strict', '-2', str(source)], check=True, capture_output=True)
            for extension in ('.mkv', '.mp4'):
                for more in ({}, {'trim': {'start': '1', 'end': '3'}}):
                    destination = base / f'o{extension}'
                    if destination.exists():
                        destination.unlink()
                    code, log = run_job(source, destination, **more)
                    self.assertEqual(code, 0, (first, second, extension, more, log[-1200:]))
                    self.assertEqual(len(audio_tracks(destination)), 2)
                    self.assertGreater(peak_db(destination, 0), peak_db(destination, 1) + 6, (first, second, extension, more))


class UnreadableEditListTests(unittest.TestCase):
    """Item 4: when the edit lists cannot be read, nobody knows whether sound is hidden, so the sound stays as it is."""

    def test_unreadable_lists_give_none(self):
        with mock.patch.object(worker.mp4_edits, 'trimmed_sound_tracks', side_effect=ValueError('damaged')):
            self.assertIsNone(worker.trimmed_sound(Path('x.mov')))

    def test_unreadable_lists_keep_the_sound_with_a_reason(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-unreadable-'))
        self.addCleanup(shutil.rmtree, base, True)
        source = make_movie(base / 's.mov', 'pcm_s24le', seconds=2, kind='sine')
        with mock.patch.object(worker.mp4_edits, 'trimmed_sound_tracks', side_effect=ValueError('damaged')):
            code, log = run_job(source, base / 'o.mp4', deep_pcm='compress')
        self.assertEqual(code, 0, log[-900:])
        self.assertEqual(kinds(base / 'o.mp4')[0][0], 'pcm_s24le')
        self.assertIn('could not be read', log)


class HiddenSoundWordsTests(unittest.TestCase):
    """Item 3: the Run Log says plainly that a trim hides sound that the new file does not keep."""

    def test_a_trimmed_sound_track_is_named_in_the_run_log(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-hidden-'))
        self.addCleanup(shutil.rmtree, base, True)
        data = bytearray(make_movie(base / 's.mov', 'pcm_s24le', seconds=8, kind='sine').read_bytes())
        at = data.rindex(b'elst') + 8
        data[at + 4:at + 8] = struct.pack('>I', struct.unpack_from('>I', data, at + 4)[0] // 2)
        (base / 'trimmed.mov').write_bytes(bytes(data))
        code, log = run_job(base / 'trimmed.mov', base / 'o.mov')
        self.assertEqual(code, 0, log[-900:])
        self.assertIn('hidden part is not kept', log)

    def test_an_untrimmed_file_has_no_such_line(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-whole-'))
        self.addCleanup(shutil.rmtree, base, True)
        code, log = run_job(make_movie(base / 's.mov', 'pcm_s24le', seconds=2, kind='sine'), base / 'o.mov')
        self.assertEqual(code, 0, log[-900:])
        self.assertNotIn('hidden part is not kept', log)

    def test_a_trimmed_remux_does_not_say_copied_exactly_for_stored_sound(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-words-'))
        self.addCleanup(shutil.rmtree, base, True)
        source = make_movie(base / 's.mkv', 'pcm_f32le', seconds=6, kind='sine')
        code, log = run_job(source, base / 'o.mkv', trim={'start': '1', 'end': '4'}, deep_pcm='compress')
        self.assertEqual(code, 0, log[-900:])
        lines = [line for line in log.splitlines() if line.startswith('Sound track') and 'pcm_f32le' in line]
        self.assertTrue(lines, log[-1500:])
        self.assertFalse(any('copied exactly' in line for line in lines), lines)
        self.assertTrue(any('stored as FLAC' in line for line in lines), lines)


class PlainFailureWordsTests(unittest.TestCase):
    """The last joining step never shows a command line or an error code."""

    def test_words(self):
        self.assertIn('free space', worker.stored_failure_words(OSError(errno.ENOSPC, 'No space left on device')))
        self.assertIn('free space', worker.stored_failure_words(worker.NoRoom('x')))
        self.assertNotIn('ffmpeg', worker.stored_failure_words(subprocess.CalledProcessError(1, ['ffmpeg', '-i', 'secret.mov'])))
        self.assertNotIn('Errno', worker.stored_failure_words(OSError(5, 'Input/output error')))
        self.assertEqual(worker.stored_failure_words(RuntimeError('It went wrong.')), 'It went wrong')

    def test_a_key_error_keeps_the_join(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-keyerror-'))
        self.addCleanup(shutil.rmtree, base, True)
        a = make_movie(base / 'a.mov', 'pcm_s24le', seconds=2, kind='sine')
        b = make_movie(base / 'b.mov', 'pcm_s24le', seconds=2, kind='sine')
        real = worker.remux

        def broken(*args, **more):
            if more.get('deep_pcm') == 'compress':
                raise KeyError('bits_per_raw_sample')
            return real(*args, **more)
        code, text = run_join(base, {'sources': [str(a), str(b)], 'destination': str(base / 'j.mov'), 'trims': [{}, {}]},
                              mock.patch.object(worker, 'remux', broken))
        self.assertEqual(code, 0, text[-900:])
        self.assertTrue(kinds(base / 'j.mov')[0][0].startswith('pcm'))
        self.assertIn('kept uncompressed', text)


class FullScalePeakTests(unittest.TestCase):
    """A float peak of exactly +1.0 is one 24-bit step too high for ALAC and FLAC, so the sound stays as it is."""

    def test_peak_of_exactly_full_scale_stays_pcm(self):
        base = Path(tempfile.mkdtemp(prefix='deep612-peak-'))
        self.addCleanup(shutil.rmtree, base, True)
        path = base / 'one.mov'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2', '-f', 'lavfi', '-i',
                        "aevalsrc=exprs='if(lt(mod(t,0.01),0.005),1.0,-0.5)':s=48000:d=2:c=mono", '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-c:a', 'pcm_f32le', str(path)], check=True, capture_output=True)
        self.assertTrue(worker.peak_above_full_scale(path, 1))
        self.assertFalse(worker.peak_above_full_scale(make_movie(base / 'q.mov', 'pcm_f32le', seconds=1, kind='sine'), 1))


if __name__ == '__main__':
    unittest.main()
