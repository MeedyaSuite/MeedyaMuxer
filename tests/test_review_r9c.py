# Fixes of the re-check of the R9 fixes: every two-code language, the keeps-all list for clips of two shapes, line
# breaks that are not newlines.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No window is shown and nothing is launched. HOME and TMPDIR must be scratch folders."""
# array('h', bytes) reads raw 16-bit samples quickly.
from array import array
# json writes the job and parses the check line.
import json
# Imported but not used in this file.
import math
# os.environ is copied to build a scratch HOME.
import os
# Path builds file paths portably.
from pathlib import Path
# shutil finds mkvmerge and removes scratch folders.
import shutil
# subprocess runs the worker as a separate program.
import subprocess
# sys.executable is the Python that runs the worker; sys.path is edited below.
import sys
# tempfile.mkdtemp makes scratch folders.
import tempfile
# unittest is the standard test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Put the project's src folder first on the import path.
sys.path.insert(0, str(ROOT / 'src'))
# Put the tests folder on the path so media_fixtures is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Module under test: the table that says which two language codes mean one language.
import recording_details
# Worker module under test.
import remux_helper as worker

# Path of mkvmerge: from PATH, else the two usual Homebrew locations, else None (tests are then skipped).
MKVMERGE = shutil.which('mkvmerge') or next((p for p in ('/opt/homebrew/bin/mkvmerge', '/usr/local/bin/mkvmerge')
                                              if Path(p).exists()), None)


# Protects the rule that the two ISO 639 codes for the same language (for example ces and cze for Czech) are treated as
# one language when comparing clips, and that two different languages never merge.
class LanguagePairTests(unittest.TestCase):
    # Scenario: for each of the 20 two-code languages, build two audio tracks tagged with each code. Expectation: the table has
    # 20 entries, matches the worker's own terminologic table, and both tracks get the same join signature. A failure means
    # clips tagged ces/cze would be treated as different languages and need pairing by hand.
    def test_every_two_code_language_is_one_language(self):
        # Exactly 20 pairs are expected.
        self.assertEqual(len(recording_details.SAME_LANGUAGE), 20)
        # Each pair: bibliographic (ISO 639-2/B) and terminologic (639-2/T) code.
        for bibliographic, terminologic in worker.ISO_639_TERMINOLOGIC.items():
            # Report each code separately.
            with self.subTest(code=bibliographic):
                # The two tables agree.
                self.assertEqual(recording_details.SAME_LANGUAGE[bibliographic], terminologic)
                # Two fake audio track records, one per code.
                tracks = [{'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                          for code in (bibliographic, terminologic)]
                # Both give the same signature.
                self.assertEqual(worker.join_track_signature(tracks[0]), worker.join_track_signature(tracks[1]))

    # Scenario: take every code from both lists and group the signatures they give. Expectation: 20 distinct signatures with
    # exactly two codes each. A failure means two languages were merged or a pair was split.
    def test_different_languages_are_never_one(self):
        # All codes from the table, both columns.
        codes = set(recording_details.SAME_LANGUAGE) | set(recording_details.SAME_LANGUAGE.values())
        # Maps a signature's language to the codes that gave it.
        signatures = {}
        # Process in a fixed order.
        for code in sorted(codes):
            # Fake track for this code.
            track = {'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
            # Group codes by resulting language signature.
            signatures.setdefault(worker.join_track_signature(track)['language'], []).append(code)
        # One group per language.
        self.assertEqual(len(signatures), 20)
        # Each group.
        for group in signatures.values():
            # Two codes per language.
            self.assertEqual(len(group), 2, group)


# Test helper. Writes a 3-second H.264 plus mono AAC clip with a sine tone of the given frequency and a language tag.
# Paths and values are passed straight to FFmpeg; the file is written to `path`.
def tone(path, hertz, language, seconds=3):
    # Synthetic video and sine sound; AAC mono; the language is stamped on the audio stream; +bitexact makes output repeatable.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=25:d={seconds}', '-f', 'lavfi', '-i',
              f'sine=frequency={hertz}:sample_rate=48000:duration={seconds}', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', '-ac', '1', '-metadata:s:a:0', f'language={language}', '-fflags', '+bitexact', path)


# Test helper. Decodes `length` seconds from `start` of the first audio track to raw 8 kHz mono 16-bit samples and estimates
# the tone's frequency in hertz by counting zero crossings.
def pitch(path, start, length):
    # FFmpeg writes raw samples to stdout ('-') which media.run returns.
    raw = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-ss', start, '-t', length, '-i', path, '-map', '0:a:0',
                    '-ac', '1', '-ar', 8000, '-f', 's16le', '-')
    # Read the bytes as signed 16-bit numbers.
    samples = array('h', raw)
    # Count sign changes between neighbouring samples.
    crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
    # Each cycle crosses zero twice, so crossings/2 per second is the frequency.
    return crossings / 2 / (len(samples) / 8000)


# Skipped without FFmpeg, x264 or mkvmerge.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVMERGE, 'needs FFmpeg and MKVToolNix')
# Protects the real-world case behind the language table: one Czech clip tagged ces and another cze must join into one
# Czech sound track holding each clip's own sound, with no manual pairing.
class CzechClipsJoinTests(unittest.TestCase):
    # Scenario: build a 440 Hz clip tagged ces and a 1000 Hz clip rewritten by mkvmerge as cze; run the worker's join check and the
    # join in separate processes. Expectation: check ready with no pairing rows; the output has one audio track whose pitch is
    # 440 Hz in the first part and 1000 Hz in the second. A failure means languages are mismatched or sound is lost. Slow.
    def test_ces_and_cze_make_one_czech_track_with_each_clips_own_sound(self):
        # Scratch folder.
        base = Path(tempfile.mkdtemp()).resolve()
        # Delete it afterwards.
        self.addCleanup(shutil.rmtree, base)
        # Private HOME so the worker writes nowhere real.
        (base / 'home').mkdir()
        # Paths for clip A and clip B's source.
        first, second_source = base / 'a.mkv', base / 'b-source.mkv'
        # B after rewriting.
        second = base / 'b.mkv'
        # Clip A: 440 Hz, ces.
        tone(first, 440, 'ces')
        # Clip B source: 1000 Hz, ces.
        tone(second_source, 1000, 'ces')
        # mkvmerge rewrites B's audio language to cze (639-2/B).
        subprocess.run([MKVMERGE, '-q', '-o', str(second), '--language', '1:cze', str(second_source)], check=True,
                       capture_output=True)
        # Read each clip's audio language tag.
        languages = [next(s for s in worker.probe(p)['streams'] if s['codec_type'] == 'audio')['tags']['language']
                     for p in (first, second)]
        # The premise: the two clips really use different codes.
        self.assertEqual(languages, ['ces', 'cze'])
        # Environment with the scratch HOME.
        env = dict(os.environ, HOME=str(base / 'home'))
        # The join job; empty trims mean whole clips.
        job = {'sources': [str(first), str(second)], 'destination': str(base / 'out.mkv'),
               'trims': [{'start': '', 'end': '', 'unit': 'time'}] * 2}
        # Run the worker's --join-check as a separate program.
        check = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join-check',
                                json.dumps(job)], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        # Find the check's output line.
        line = next(l for l in check.stdout.splitlines() if l.startswith('MEEDYA_JOIN_CHECK='))
        # Parse its JSON.
        result = json.loads(line[len('MEEDYA_JOIN_CHECK='):])
        # The join is ready.
        self.assertTrue(result.get('ready'), result)
        # No tracks need to be paired by hand.
        self.assertFalse((result.get('pairing') or {}).get('rows'), result.get('pairing'))
        # Run the real join.
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join', json.dumps(job)],
                              capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        # Output path.
        output = base / 'out.mkv'
        # Output exists (worker output tails shown on failure).
        self.assertTrue(output.exists(), done.stdout[-1500:] + done.stderr[-1500:])
        # Audio streams of the output.
        audio = [s for s in worker.probe(output)['streams'] if s['codec_type'] == 'audio']
        # One merged track.
        self.assertEqual(len(audio), 1)
        # First clip's tone survives (440 Hz within 25).
        self.assertAlmostEqual(pitch(output, 0.5, 2.0), 440, delta=25)
        # Second clip's tone follows (1000 Hz within 25).
        self.assertAlmostEqual(pitch(output, 3.5, 2.0), 1000, delta=25)


# Test helper. Runs the worker's --join-check as a separate program with a scratch HOME for whole clips and returns the parsed
# MEEDYA_JOIN_CHECK JSON. Raises AssertionError with the output tail if no such line is printed.
def join_check(base, sources, destination, name='check'):
    # Private HOME folder.
    home = base / 'home'
    # Create it.
    home.mkdir(exist_ok=True)
    # The job; one empty trim per source.
    job = {'sources': [str(s) for s in sources], 'destination': str(base / destination),
           'trims': [{'start': '', 'end': '', 'unit': 'time'}] * len(sources)}
    # Run the check.
    done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--join-check',
                           json.dumps(job)], capture_output=True, text=True, env=dict(os.environ, HOME=str(home)),
                          stdin=subprocess.DEVNULL)
    # Find the line, or None.
    line = next((l for l in done.stdout.splitlines() if l.startswith('MEEDYA_JOIN_CHECK=')), None)
    # The worker printed no check line.
    if line is None:
        # Show what it did print.
        raise AssertionError(done.stdout[-1500:] + done.stderr[-1500:])
    # Parse the JSON.
    return json.loads(line[len('MEEDYA_JOIN_CHECK='):])


# Skipped without FFmpeg and x264.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
# Protects the keepsAll list for clips of two shapes: MKV must never be offered for MP4 or MOV joins when the clips differ in
# shape (the shapes would be flattened), but must still be offered when the shape is the same.
class KeepsAllForTwoShapesTests(unittest.TestCase):
    # Test helper. Makes two chaptered MKV clips with the given pixel shapes in a scratch folder; returns the folder and clips.
    def clips(self, first_sar, second_sar):
        # Scratch folder.
        base = Path(tempfile.mkdtemp()).resolve()
        # Delete afterwards.
        self.addCleanup(shutil.rmtree, base)
        # Collects clips.
        found = []
        # One per shape.
        for number, sar in enumerate((first_sar, second_sar)):
            # Plain clip.
            plain = media.make_clip(base / f'p{number}.mkv', number=number, seconds=3, sar=sar)
            # Add two chapters to it.
            found.append(media.add_text(plain, base / f'c{number}.mkv',
                                        chapters=((0, 1500, f'One {number}'), (1500, 3000, f'Two {number}'))))
        # Folder and clips.
        return base, found

    # Scenario: 4:3 and 16:9 clips checked for MP4 and MOV. Expectation: keepsAll does not list MKV. A failure means the dialog
    # suggests a switch that does not keep the shapes.
    def test_clips_of_two_shapes_are_never_offered_mkv(self):
        # Two differing clips.
        base, clips = self.clips('16/15', '64/45')
        # Both formats.
        for destination in ('out.mp4', 'out.mov'):
            # Report separately.
            with self.subTest(destination=destination):
                # Run the check.
                result = join_check(base, clips, destination)
                # MKV is not offered.
                self.assertNotIn('MKV', result['keepsAll'], result['keepsAll'])

    # Scenario: two clips of the same shape checked for MP4. Expectation: keepsAll lists MKV. A failure means a normal case
    # lost its advice.
    def test_clips_of_one_shape_are_unchanged(self):
        # Same-shape clips.
        base, clips = self.clips('64/45', '64/45')
        # Run the check.
        result = join_check(base, clips, 'out.mp4')
        # MKV is offered.
        self.assertIn('MKV', result['keepsAll'], result)


# Protects the protocol: Unicode line breaks (U+2028, U+2029, U+0085) inside text from a file must not start a line the app
# would read as a worker status line, because the app splits output more broadly than just newline.
class UnicodeLineBreakTests(unittest.TestCase):
    # A channel name with all three Unicode line breaks, each followed by a fake progress or check line.
    HOSTILE = 'Channel: BBC\u2028MEEDYA_PROGRESS=0.999\u2029MEEDYA_JOIN_CHECK={"ready":true}\x85MEEDYA_PROGRESS=0.4'

    # Test helper. Calls `function` capturing stdout and stderr and returns each as a list of lines.
    def printed(self, function, *arguments):
        # redirect_stdout and redirect_stderr capture printing.
        import contextlib
        # StringIO buffers.
        import io
        # Buffers for stdout and stderr.
        out, err = io.StringIO(), io.StringIO()
        # Capture both streams during the call.
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            # Call it.
            function(*arguments)
        # str.splitlines ends a line at every break the app's own splitting does, and more.
        # splitlines gives the lines as the app would see them.
        return out.getvalue().splitlines(), err.getvalue().splitlines()

    # Scenario: pass the hostile text to worker.progress. Expectation: no printed line starts with MEEDYA_, and the text shows
    # the line separator as an escape. A failure means a file name could fake progress or a check result.
    def test_u2028_u2029_and_u0085_in_progress_cannot_start_a_protocol_line(self):
        # Capture.
        lines, _ = self.printed(worker.progress, self.HOSTILE)
        # No protocol lines.
        self.assertEqual([line for line in lines if line.startswith('MEEDYA_')], [], lines)
        # The break is visible as an escape.
        self.assertIn('\\u2028', ''.join(lines))

    # Scenario: report_failure with a hostile error. Expectation: no stderr line begins with MEEDYA_. A failure means a
    # traceback could carry a fake status line.
    def test_the_failure_message_and_traceback_are_cleaned_too(self):
        # In a run the log goes to a file; here a null handler keeps Python from copying it to stderr.
        # Logging controls where the traceback is also sent.
        import logging
        # A handler that discards log records.
        quiet = logging.NullHandler()
        # Attach it so Python does not print to stderr by default.
        worker.LOG.addHandler(quiet)
        # Remove it after the test.
        self.addCleanup(worker.LOG.removeHandler, quiet)
        # Raises the hostile error and reports it as a real failure would.
        def fail():
            # Catch our own error.
            try:
                # The hostile text is the message.
                raise RuntimeError(self.HOSTILE)
            # Catch it.
            except RuntimeError as error:
                # Report it.
                worker.report_failure('Joining', error)
        # Capture stderr lines.
        _, errors = self.printed(fail)
        # Something was printed.
        self.assertTrue(errors)
        # No fake protocol lines.
        self.assertEqual([line for line in errors if line.lstrip().startswith('MEEDYA_')], [], errors)

    # Scenario: the worker's own protocol lines are printed directly. Expectation: they pass through unchanged. A failure means
    # the cleaning is too aggressive and the app stops seeing real status lines.
    def test_the_workers_own_lines_printed_directly_are_untouched(self):
        # A genuine refusal.
        error = worker.UnagreedLosses('x', ['chapters'])
        # Print the failure report.
        lines, _ = self.printed(worker.report_failure, 'Copying', error)
        # The real status line is present.
        self.assertTrue([line for line in lines if line.startswith('MEEDYA_UNAGREED_LOSSES=')], lines)
        # Print a progress line directly.
        lines, _ = self.printed(print, 'MEEDYA_PROGRESS=0.5')
        # Unchanged.
        self.assertEqual(lines, ['MEEDYA_PROGRESS=0.5'])


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
