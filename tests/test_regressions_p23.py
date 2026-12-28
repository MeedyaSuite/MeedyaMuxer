# Media regression tests for old fixed faults (run plan P23: #17, #32, #36, #46), and the colour range of #17.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: each test here re-creates, with tiny generated media, a fault that was once found and fixed, so the fault
# cannot return unnoticed. The test names start with the issue number they guard.
"""Real FFmpeg and MKVToolNix on generated files, in a temporary folder. Each test names the issue it guards. They
were also run against 2eef008, the commit the issues were found at, to see which fail there (said in the run plan).
Nothing is played."""
# io.StringIO captures what the worker prints.
import io
# Path gives object-style file paths.
from pathlib import Path
# subprocess runs FFmpeg and ffprobe.
import subprocess
# sys is used to extend the import path.
import sys
# tempfile gives a throw-away folder for generated media.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces worker functions (run log, failure report, stdout).
from unittest.mock import patch

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker module under test.
import remux_helper as worker

# Path of the ffmpeg program, or None when it is not installed.
FFMPEG = worker.shutil.which('ffmpeg')
# True only when ffmpeg, ffprobe and mkvmerge are all available; the media tests are skipped otherwise.
READY = bool(FFMPEG and worker.shutil.which('ffprobe') and worker.shutil.which('mkvmerge'))


# Runs one external command and returns its standard output as bytes. Arguments are converted to text so Paths work.
# check=True raises CalledProcessError if the command fails, so a broken fixture stops the test at once.
def run(*arguments):
    # Run with output captured; there is no timeout, so a hung tool would hang the test.
    return subprocess.run([str(a) for a in arguments], check=True, capture_output=True).stdout


# True when FFmpeg lists every named encoder. Used to skip tests that need an encoder this FFmpeg build lacks.
def encoders(*names):
    # Ask FFmpeg for its encoder list; an empty listing when FFmpeg is missing.
    listing = run(FFMPEG, '-hide_banner', '-encoders').decode() if FFMPEG else ''
    # Each encoder appears as " name " in the list, so the spaces avoid matching part of a longer name.
    return all(f' {name} ' in listing for name in names)


# Class: the regression tests. They protect four old fixes: untagged colour range (#17), chapter timing when the
# first clip's sound starts early (#32), a long clip joined before a short one with converted sound (#36), and a
# commentary track going from MKV to MOV (#46). Skipped when the tools or the x264 and AC-3 encoders are missing.
@unittest.skipUnless(READY and encoders('libx264', 'ac3'), 'FFmpeg with x264 and AC-3, and MKVToolNix, are needed')
class RegressionTests(unittest.TestCase):
    # Runs once: makes the shared scratch folder for all generated clips, deleted when the class finishes.
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path for the tests.
        cls.folder = Path(folder.name)

    # Helper: generates a small test clip with FFmpeg and returns its path. seconds is the length, audio the audio
    # codec, extra extra output options, size the picture size, tagged whether colour information is written, and
    # sounds how many sine-wave audio tracks to add (each at a different pitch).
    def clip(self, name, seconds=3, audio='ac3', extra=(), size='160x90', tagged=True, sounds=1):
        # Where the clip is written.
        path = self.folder / name
        # Start with the synthetic video input (testsrc2 pattern at 25 pictures a second).
        command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25:d={seconds}']
        # One synthetic sine tone input per requested audio track; the pitch rises 110 Hz per track.
        for number in range(sounds):
            # Add the tone as the next input.
            command += ['-f', 'lavfi', '-i', f'sine=frequency={440 + 110 * number}:d={seconds}']
        # Mapping: the video, then each audio input; inputs 1.. are the tones. Then video and audio encoders.
        command += ['-map', '0:v', *[item for number in range(sounds) for item in ('-map', f'{number + 1}:a')],
                    # x264 with a keyframe every 25 pictures; when tagged, state limited (tv) range and BT.709 colour; stereo audio.
                    '-c:v', 'libx264', '-g', '25', *(('-color_range', 'tv', '-colorspace', 'bt709',
                                                       '-color_primaries', 'bt709', '-color_trc', 'bt709')
                                                      if tagged else ()), '-c:a', audio, '-ac', '2', *extra, path]
        # Run FFmpeg; raises if it fails.
        run(*command)
        # Hand back the path.
        return path

    # Helper: runs the worker's join for the given sources into a destination. Extra keyword arguments extend the
    # job. A worker failure (SystemExit) becomes a test failure showing the last output.
    def join(self, sources, destination, **job):
        # Job as the app would send it; dict(base, **job) lets keyword arguments add or override keys.
        job = dict({'sources': [str(s) for s in sources], 'destination': str(destination),
                    'acceptDetailLoss': True}, **job)
        # No run log file, captured stdout, and failures printed with their stage. The backslash line below needs the comment above.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as shown, \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')):
            # run_join_job exits the process on failure.
            try:
                # Do the join.
                worker.run_join_job(job)
            # Convert the exit into a test failure with the tail of the worker's output.
            except SystemExit:
                self.fail(shown.getvalue()[-1500:])

    # Helper: returns [(start seconds rounded to 3 places, title)] for each chapter of a file, via ffprobe.
    def chapters(self, path):
        # Probe the file; the worker's probe returns ffprobe's JSON as a dictionary.
        movie = worker.probe(path)
        # One pair per chapter; a chapter with no tags gives a title of None.
        return [(round(float(c['start_time']), 3), c.get('tags', {}).get('title')) for c in movie.get('chapters', [])]

    # Scenario (#17): an MKV with no colour range tag is remuxed to MP4 and MOV, and a made-up before/after pair
    # shows a full-range source losing its range. Expects the untagged remux to work and the full-range loss to
    # raise 'changed its color range'. A failure means either untagged files are refused again or a real colour
    # change is no longer caught.
    def test_17_untagged_colour_range_remuxes_to_mp4_and_mov_but_full_range_is_still_a_change(self):
        # Source path.
        source = self.folder / 'untagged.mkv'
        # Make a one-second H.264 and AAC MKV with no colour tags (FFmpeg writes none by default).
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=size=64x64:rate=5', '-f', 'lavfi', '-i',
            'sine=frequency=440', '-t', '1', '-c:v', 'libx264', '-c:a', 'aac', source)
        # Try both Apple-family containers.
        for extension in ('mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Output next to the source.
                output = self.folder / f'untagged.{extension}'
                # Remux with a do-nothing progress callback.
                worker.remux(source, output, lambda _: None)
                # The file was made.
                self.assertTrue(output.is_file())
        # A full-range source whose output states no range is a real change and still stops the copy.
        # Hand-made probe result for the source: video marked full range ('pc').
        before = {'streams': [{'index': 0, 'codec_type': 'video', 'color_range': 'pc'}], 'format': {}}
        # Probe result for the output: range missing, in an MP4 container.
        after = {'streams': [{'index': 0, 'codec_type': 'video', 'color_range': None}],
                 'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}}
        # The metadata check must raise because pc range was lost.
        with self.assertRaisesRegex(RuntimeError, 'changed its color range'):
            worker.verify_metadata(before, after)

    # Scenario (#17): join two clips with no colour tags into an MP4. A failure means untagged clips cannot be
    # joined (the worker refuses or errors).
    def test_17_two_untagged_clips_join_into_mp4(self):
        # Two AAC clips without colour tags.
        sources = [self.clip(f'plain{n}.mkv', audio='aac', tagged=False) for n in range(2)]
        # Output path.
        output = self.folder / 'plain-joined.mp4'
        # Join them.
        self.join(sources, output)
        # The joined file exists.
        self.assertTrue(output.is_file())

    # Scenario (#32): join a clip with no chapters in front of a clip with two chapters. Expects the joined file to
    # hold an "Opening" chapter plus the two, with the second clip's chapters starting exactly where its pictures do.
    # A failure means chapters drift away from the video (the AC-3 sound starts slightly early, so audio-based
    # timing would be wrong).
    def test_32_chapters_stay_on_time_when_the_first_clip_has_sound_that_starts_early(self):
        # Two plain clips.
        first = self.clip('first.mkv')
        # The second will get chapters.
        second = self.clip('second.mkv')
        # FFmpeg metadata text file listing two chapters of 1.5 s each, with times in milliseconds.
        listed = self.folder / 'chapters.ffmeta'
        # The text is written in one call; the string halves are joined by adjacent-literal concatenation.
        listed.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=One\n'
                          '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=Two\n', encoding='utf-8')
        # Name for the second clip once it has chapters.
        with_chapters = self.folder / 'second-chapters.mkv'
        # Copy the streams and take chapters and metadata from the second input (the text file).
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', second, '-i', listed, '-map', '0', '-map_metadata', '1',
            '-map_chapters', '1', '-c', 'copy', with_chapters)
        # Joined output.
        output = self.folder / 'chapters-joined.mkv'
        # Join the chapterless clip followed by the chaptered one.
        self.join([first, with_chapters], output)
        # Read back the chapters.
        found = self.chapters(output)
        # The join names the chapterless first clip's stretch "Opening"; the second clip's two follow, 3 s in.
        self.assertEqual([title for _, title in found], ['Opening', 'One', 'Two'])
        # Chapters count from where the joined video starts; the second clip's first picture is the 76th.
        # Read every video packet time, as numbers, sorted so display order is used.
        pictures = sorted(float(t) for t in run('ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                'packet=pts_time', '-of', 'csv=p=0', output).decode().split())
        # Expected chapter starts: first picture, the 76th picture (index 75; 3 s at 25 per second), and 1.5 s later.
        for (start, _), wanted in zip(found, (pictures[0], pictures[75], pictures[75] + 1.5)):
            # Within 2 ms.
            self.assertAlmostEqual(start, wanted, delta=0.002)

    # Scenario (#36): a 12 s clip then a 3 s clip, with all sound converted to AC-3. Expects every audio stream
    # to be AC-3 and a total near 15 s. A failure means the conversion cuts or stretches the sound of the short
    # clip after a long one.
    def test_36_a_long_clip_first_then_a_short_one_with_the_sound_converted(self):
        # Long clip; E-AC-3 when this FFmpeg can encode it, so the conversion has real work to do, otherwise AC-3.
        long = self.clip('long.mkv', seconds=12, audio='eac3' if encoders('eac3') else 'ac3')
        # Short clip with AC-3.
        short = self.clip('short.mkv', seconds=3)
        # Output.
        output = self.folder / 'long-short.mkv'
        # convertAudioTo=1 asks the worker to convert all sound to one reference format; the value is the worker's own code for it, and the assertion below shows the result is AC-3.
        # Night-mode values cannot be written by any encoder, so the loss must be agreed to first (D-486).
        loss = 'audio track 2: night-mode values (dynamic range) in clip 1'
        # Without that agreement the join is refused and nothing is saved.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as shown, \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')):
            with self.assertRaises(SystemExit):
                worker.run_join_job({'sources': [str(long), str(short)], 'destination': str(output),
                                     'acceptDetailLoss': True, 'convertAudioTo': 1})
        self.assertIn('night-mode values', shown.getvalue())
        self.assertIn('Nothing was saved', shown.getvalue())
        self.assertFalse(output.exists())
        # With the loss agreed to, the join goes ahead.
        self.join([long, short], output, convertAudioTo=1, acceptedLosses=[loss])
        # Set of audio codec names in the output must be exactly {'ac3'}.
        self.assertEqual({t['codec_name'] for t in worker.probe(output)['streams'] if t['codec_type'] == 'audio'}, {'ac3'})
        # Total duration about 12 + 3 = 15 seconds, within 0.2 s.
        self.assertAlmostEqual(float(worker.probe(output)['format']['duration']), 15.0, delta=0.2)

    # Scenario (#46): an MKV with a second audio track marked as a commentary, remuxed to MOV. Expects both
    # audio tracks to survive. A failure means the commentary disposition makes the remux drop or refuse a track.
    def test_46_a_commentary_track_remuxes_from_mkv_to_mov(self):
        # Two audio tracks; the second gets the comment disposition and a title.
        source = self.clip('commentary.mkv', audio='aac', sounds=2,
                           extra=('-disposition:a:1', 'comment', '-metadata:s:a:1', 'title=Commentary'))
        # Output.
        output = self.folder / 'commentary.mov'
        # Remux with a do-nothing progress callback.
        worker.remux(source, output, lambda _: None)
        # Sum of booleans counts the audio streams: must be 2.
        self.assertEqual(sum(t['codec_type'] == 'audio' for t in worker.probe(output)['streams']), 2)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
