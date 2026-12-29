# Tests for D-613: no hidden-sound message, a stored PCM track keeps its place whatever sits beside it, every ordinary failure keeps the join.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: run_native_job, sort_planned_audio, store_joined_deep_pcm and stored_failure_words are run on small generated clips with the
# FFmpeg on PATH. A missing encoder FAILS the test: nothing is skipped (D-499).
# Test framework: https://docs.python.org/3/library/unittest.html
"""D-613: the removed hidden-sound line, track order beside kept float PCM, and every ordinary failure of the last join step."""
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
from test_deep_pcm_review612 import run_join, peak_db  # noqa: E402

# Words the removed line used, and any like it.
HIDDEN_WORDS = ('hidden part is not kept', 'never plays', 'trimmed in the original', 'not kept')


# Make a short picture-and-sound file. Inputs: path, sound codec (an ffmpeg encoder name), extra ffmpeg arguments. Runs ffmpeg.
def make_coded(path, codec, *extra):
    """`path` with a picture and a tone stored as `codec` (AAC, AC-3 or Opus)."""
    subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=3',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                    '-c:a', codec, '-ac', '2', *extra, '-strict', '-2', str(path)], check=True, capture_output=True)
    return Path(path)


class NoHiddenSoundMessageTests(unittest.TestCase):
    """The app says nothing about hidden sound: the old line was false for ordinary files and for files trimmed in both."""

    def test_untrimmed_aac_ac3_opus_say_nothing(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-coded-'))
        self.addCleanup(shutil.rmtree, base, True)
        for name, codec, container in (('a.mp4', 'aac', 'mp4'), ('a.mov', 'aac', 'mov'), ('a.m4v', 'aac', 'm4v'), ('c.mp4', 'ac3', 'mp4'),
                                       ('e.mp4', 'eac3', 'mp4'), ('o.mp4', 'libopus', 'mp4')):
            source = make_coded(base / name, codec)
            # MOV cannot hold Opus.
            for extension in (('.mp4', '.mkv') if codec == 'libopus' else ('.mp4', '.mov', '.mkv')):
                destination = base / f'out-{name}{extension}'
                code, log = run_job(source, destination)
                self.assertEqual(code, 0, (name, extension, log[-900:]))
                for word in HIDDEN_WORDS:
                    self.assertNotIn(word, log, (name, extension, word))

    def test_a_mov_trimmed_in_picture_and_sound_says_nothing_and_saves(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-both-'))
        self.addCleanup(shutil.rmtree, base, True)
        data = bytearray(make_movie(base / 's.mov', 'pcm_s24le', seconds=8, kind='sine').read_bytes())
        # Halve the length in every edit list (picture and sound).
        at = data.find(b'elst')
        found = 0
        while at != -1:
            body = at + 4 + 4
            data[body + 0:body + 4] = struct.pack('>I', struct.unpack_from('>I', data, body)[0] // 2)
            found += 1
            at = data.find(b'elst', at + 4)
        (base / 'both.mov').write_bytes(bytes(data))
        code, log = run_job(base / 'both.mov', base / 'o.mov')
        self.assertEqual(code, 0, log[-900:])
        for word in HIDDEN_WORDS:
            self.assertNotIn(word, log, word)

    def test_a_sound_only_trim_says_nothing_but_keeps_pcm(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-sound-'))
        self.addCleanup(shutil.rmtree, base, True)
        data = bytearray(make_movie(base / 's.mov', 'pcm_s24le', seconds=8, kind='sine').read_bytes())
        at = data.rindex(b'elst') + 8
        data[at + 4:at + 8] = struct.pack('>I', struct.unpack_from('>I', data, at + 4)[0] // 2)
        (base / 'trimmed.mov').write_bytes(bytes(data))
        code, log = run_job(base / 'trimmed.mov', base / 'o.mov')
        self.assertEqual(code, 0, log[-900:])
        for word in HIDDEN_WORDS:
            self.assertNotIn(word, log, word)
        self.assertTrue(kinds(base / 'o.mov')[0][0].startswith('pcm'))

    def test_the_true_lines_remain(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-true-'))
        self.addCleanup(shutil.rmtree, base, True)
        source = make_movie(base / 's.mkv', 'pcm_f32le', seconds=6, kind='sine')
        code, log = run_job(source, base / 'o.mkv', trim={'start': '1', 'end': '4'}, deep_pcm='compress')
        self.assertEqual(code, 0, log[-900:])
        self.assertTrue(any('stored as FLAC' in line for line in log.splitlines()), log[-1500:])
        self.assertIn('compared', log)
        for word in HIDDEN_WORDS:
            self.assertNotIn(word, log, word)


class OrderBesideKeptFloatTests(unittest.TestCase):
    """A stored deep PCM track and a kept one rank alike, so neither moves past the other."""

    def test_plan_keeps_the_order_for_a_stored_and_a_kept_float_track(self):
        first = {'index': 1, 'codec_type': 'audio', 'codec_name': 'pcm_f32le', 'channels': 2, 'tags': {}}
        second = {'index': 2, 'codec_type': 'audio', 'codec_name': 'pcm_f32le', 'channels': 2, 'tags': {}}
        # First is kept as it is; second is stored as FLAC.
        again, _ = worker.sort_planned_audio([(first, '', False), (second, 'flac', True)], {1: {'channels': 2, 'deep_pcm': True}})
        self.assertEqual([entry[0]['index'] for entry in again], [1, 2])
        # And the other way round.
        again, _ = worker.sort_planned_audio([(first, 'flac', True), (second, '', False)], {0: {'channels': 2, 'deep_pcm': True}})
        self.assertEqual([entry[0]['index'] for entry in again], [1, 2])

    def test_saves_keep_the_order_with_a_loud_float_and_a_quiet_float(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-order-'))
        self.addCleanup(shutil.rmtree, base, True)
        source = base / 'two.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=4',
                        '-f', 'lavfi', '-i', 'aevalsrc=exprs=1.8*sin(2*PI*300*t)|1.8*sin(2*PI*437*t):s=48000:d=4:c=stereo',
                        '-f', 'lavfi', '-i', 'aevalsrc=exprs=0.1*sin(2*PI*500*t)|0.1*sin(2*PI*637*t):s=48000:d=4:c=stereo',
                        '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_f32le',
                        '-strict', '-2', str(source)], check=True, capture_output=True)
        for extension in ('.mkv', '.mp4'):
            for choice in ('compress', 'keep'):
                destination = base / f'o{extension}'
                if destination.exists():
                    destination.unlink()
                code, log = run_job(source, destination, deep_pcm=choice)
                self.assertEqual(code, 0, (extension, choice, log[-1200:]))
                self.assertEqual(len(audio_tracks(destination)), 2)
                self.assertGreater(peak_db(destination, 0), peak_db(destination, 1) + 6, (extension, choice))


class EveryOrdinaryFailureKeepsTheJoinTests(unittest.TestCase):
    """The last step of a join keeps the finished PCM join on any ordinary failure and speaks in plain words."""

    FAULTS = (TypeError('unsupported operand'), AttributeError("'NoneType' object has no attribute 'get'"), ZeroDivisionError('division by zero'),
              AssertionError('x'), StopIteration(), EOFError('x'), MemoryError(), ValueError("invalid literal for int() with base 10: 'N/A'"),
              ValueError('Expecting value: line 1 column 1 (char 0)'),
              RuntimeError("Command failed: ffmpeg -i /Users/someone/secret.mov -c:a flac out.mov"))

    def test_each_fault_keeps_the_join_in_plain_words(self):
        base = Path(tempfile.mkdtemp(prefix='deep613-faults-'))
        self.addCleanup(shutil.rmtree, base, True)
        a = make_movie(base / 'a.mov', 'pcm_s24le', seconds=2, kind='sine')
        b = make_movie(base / 'b.mov', 'pcm_s24le', seconds=2, kind='sine')
        real = worker.remux
        for number, fault in enumerate(self.FAULTS):
            def broken(*args, _fault=fault, **more):
                if more.get('deep_pcm') == 'compress':
                    raise _fault
                return real(*args, **more)
            destination = base / f'j{number}.mov'
            code, text = run_join(base, {'sources': [str(a), str(b)], 'destination': str(destination), 'trims': [{}, {}]},
                                  mock.patch.object(worker, 'remux', broken))
            self.assertEqual(code, 0, (repr(fault), text[-900:]))
            self.assertTrue(kinds(destination)[0][0].startswith('pcm'), repr(fault))
            self.assertIn('kept uncompressed', text, repr(fault))
            # The line the person reads (the technical details go to the log).
            shown = [line for line in text.splitlines() if line.startswith('The joined sound is kept uncompressed')]
            self.assertEqual(len(shown), 1, repr(fault))
            for raw in ('invalid literal', 'Expecting', 'ffmpeg', 'secret.mov', 'Traceback', 'unsupported operand'):
                self.assertNotIn(raw, shown[0], (repr(fault), raw))

    def test_exit_requests_are_not_swallowed(self):
        for fault in (KeyboardInterrupt(), SystemExit(3)):
            def broken(*args, _fault=fault, **more):
                raise _fault
            with self.assertRaises(type(fault)):
                with mock.patch.object(worker, 'remux', broken), mock.patch.object(worker, 'probe', return_value={'streams': [
                        {'codec_type': 'audio', 'codec_name': 'pcm_s24le', 'channels': 2, 'channel_layout': 'stereo', 'index': 0, 'sample_fmt': 's32', 'bits_per_raw_sample': '24', 'sample_rate': '48000'}]}), \
                        mock.patch.object(worker, 'file_bytes', return_value=1), mock.patch.object(worker, 'require_room', broken):
                    worker.store_joined_deep_pcm(Path('/tmp/x.mkv'), Path('/tmp'), Path('x.mkv'), '.mkv', 'compress', False, [], lambda text: None,
                                                 lambda step: None)

    def test_words(self):
        for fault in self.FAULTS:
            words = worker.stored_failure_words(fault)
            for raw in ('invalid literal', 'Expecting', 'ffmpeg', 'secret.mov'):
                self.assertNotIn(raw, words, repr(fault))
        self.assertEqual(worker.stored_failure_words(RuntimeError('It went wrong.')), 'It went wrong')


if __name__ == '__main__':
    unittest.main()
