# Fixes of the re-check of the R9 fixes: every two-code language, the keeps-all list for clips of two shapes, line
# breaks that are not newlines.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No window is shown and nothing is launched. HOME and TMPDIR must be scratch folders."""
from array import array
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import recording_details
import remux_helper as worker

MKVMERGE = shutil.which('mkvmerge') or next((p for p in ('/opt/homebrew/bin/mkvmerge', '/usr/local/bin/mkvmerge')
                                              if Path(p).exists()), None)


class LanguagePairTests(unittest.TestCase):
    def test_every_two_code_language_is_one_language(self):
        self.assertEqual(len(recording_details.SAME_LANGUAGE), 20)
        for bibliographic, terminologic in worker.ISO_639_TERMINOLOGIC.items():
            with self.subTest(code=bibliographic):
                self.assertEqual(recording_details.SAME_LANGUAGE[bibliographic], terminologic)
                tracks = [{'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                          for code in (bibliographic, terminologic)]
                self.assertEqual(worker.join_track_signature(tracks[0]), worker.join_track_signature(tracks[1]))

    def test_different_languages_are_never_one(self):
        codes = set(recording_details.SAME_LANGUAGE) | set(recording_details.SAME_LANGUAGE.values())
        signatures = {}
        for code in sorted(codes):
            track = {'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
            signatures.setdefault(worker.join_track_signature(track)['language'], []).append(code)
        self.assertEqual(len(signatures), 20)
        for group in signatures.values():
            self.assertEqual(len(group), 2, group)


def tone(path, hertz, language, seconds=3):
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=25:d={seconds}', '-f', 'lavfi', '-i',
              f'sine=frequency={hertz}:sample_rate=48000:duration={seconds}', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', '-ac', '1', '-metadata:s:a:0', f'language={language}', '-fflags', '+bitexact', path)


def pitch(path, start, length):
    raw = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-ss', start, '-t', length, '-i', path, '-map', '0:a:0',
                    '-ac', '1', '-ar', 8000, '-f', 's16le', '-')
    samples = array('h', raw)
    crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
    return crossings / 2 / (len(samples) / 8000)


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVMERGE, 'needs FFmpeg and MKVToolNix')
class CzechClipsJoinTests(unittest.TestCase):
    def test_ces_and_cze_make_one_czech_track_with_each_clips_own_sound(self):
        base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, base)
        (base / 'home').mkdir()
        first, second_source = base / 'a.mkv', base / 'b-source.mkv'
        second = base / 'b.mkv'
        tone(first, 440, 'ces')
        tone(second_source, 1000, 'ces')
        subprocess.run([MKVMERGE, '-q', '-o', str(second), '--language', '1:cze', str(second_source)], check=True,
                       capture_output=True)
        languages = [next(s for s in worker.probe(p)['streams'] if s['codec_type'] == 'audio')['tags']['language']
                     for p in (first, second)]
        self.assertEqual(languages, ['ces', 'cze'])
        env = dict(os.environ, HOME=str(base / 'home'))
        job = {'sources': [str(first), str(second)], 'destination': str(base / 'out.mkv'),
               'trims': [{'start': '', 'end': '', 'unit': 'time'}] * 2}
        check = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join-check',
                                json.dumps(job)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        line = next(l for l in check.stdout.splitlines() if l.startswith('MEEDYA_JOIN_CHECK='))
        result = json.loads(line[len('MEEDYA_JOIN_CHECK='):])
        self.assertTrue(result.get('ready'), result)
        self.assertFalse((result.get('pairing') or {}).get('rows'), result.get('pairing'))
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join', json.dumps(job)],
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        output = base / 'out.mkv'
        self.assertTrue(output.exists(), done.stdout[-1500:] + done.stderr[-1500:])
        audio = [s for s in worker.probe(output)['streams'] if s['codec_type'] == 'audio']
        self.assertEqual(len(audio), 1)
        self.assertAlmostEqual(pitch(output, 0.5, 2.0), 440, delta=25)
        self.assertAlmostEqual(pitch(output, 3.5, 2.0), 1000, delta=25)


def join_check(base, sources, destination, name='check'):
    home = base / 'home'
    home.mkdir(exist_ok=True)
    job = {'sources': [str(s) for s in sources], 'destination': str(base / destination),
           'trims': [{'start': '', 'end': '', 'unit': 'time'}] * len(sources)}
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join-check',
                           json.dumps(job)], capture_output=True, text=True, env=dict(os.environ, HOME=str(home)),
                          stdin=subprocess.DEVNULL)
    line = next((l for l in done.stdout.splitlines() if l.startswith('MEEDYA_JOIN_CHECK=')), None)
    if line is None:
        raise AssertionError(done.stdout[-1500:] + done.stderr[-1500:])
    return json.loads(line[len('MEEDYA_JOIN_CHECK='):])


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
class KeepsAllForTwoShapesTests(unittest.TestCase):
    def clips(self, first_sar, second_sar):
        base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, base)
        found = []
        for number, sar in enumerate((first_sar, second_sar)):
            plain = media.make_clip(base / f'p{number}.mkv', number=number, seconds=3, sar=sar)
            found.append(media.add_text(plain, base / f'c{number}.mkv',
                                        chapters=((0, 1500, f'One {number}'), (1500, 3000, f'Two {number}'))))
        return base, found

    def test_clips_of_two_shapes_are_never_offered_mkv(self):
        base, clips = self.clips('16/15', '64/45')
        for destination in ('out.mp4', 'out.mov'):
            with self.subTest(destination=destination):
                result = join_check(base, clips, destination)
                self.assertNotIn('MKV', result['keepsAll'], result['keepsAll'])

    def test_clips_of_one_shape_are_unchanged(self):
        base, clips = self.clips('64/45', '64/45')
        result = join_check(base, clips, 'out.mp4')
        self.assertIn('MKV', result['keepsAll'], result)


class UnicodeLineBreakTests(unittest.TestCase):
    HOSTILE = 'Channel: BBC\u2028MEEDYA_PROGRESS=0.999\u2029MEEDYA_JOIN_CHECK={"ready":true}\x85MEEDYA_PROGRESS=0.4'

    def printed(self, function, *arguments):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            function(*arguments)
        # str.splitlines ends a line at every break the app's own splitting does, and more.
        return out.getvalue().splitlines(), err.getvalue().splitlines()

    def test_u2028_u2029_and_u0085_in_progress_cannot_start_a_protocol_line(self):
        lines, _ = self.printed(worker.progress, self.HOSTILE)
        self.assertEqual([line for line in lines if line.startswith('MEEDYA_')], [], lines)
        self.assertIn('\\u2028', ''.join(lines))

    def test_the_failure_message_and_traceback_are_cleaned_too(self):
        # In a run the log goes to a file; here a null handler keeps Python from copying it to stderr.
        import logging
        quiet = logging.NullHandler()
        worker.LOG.addHandler(quiet)
        self.addCleanup(worker.LOG.removeHandler, quiet)
        def fail():
            try:
                raise RuntimeError(self.HOSTILE)
            except RuntimeError as error:
                worker.report_failure('Joining', error)
        _, errors = self.printed(fail)
        self.assertTrue(errors)
        self.assertEqual([line for line in errors if line.lstrip().startswith('MEEDYA_')], [], errors)

    def test_the_workers_own_lines_printed_directly_are_untouched(self):
        error = worker.UnagreedLosses('x', ['chapters'])
        lines, _ = self.printed(worker.report_failure, 'Copying', error)
        self.assertTrue([line for line in lines if line.startswith('MEEDYA_UNAGREED_LOSSES=')], lines)
        lines, _ = self.printed(print, 'MEEDYA_PROGRESS=0.5')
        self.assertEqual(lines, ['MEEDYA_PROGRESS=0.5'])


if __name__ == '__main__':
    unittest.main()
