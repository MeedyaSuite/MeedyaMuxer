# Check DVD and camcorder files (program streams) in Joining (#192, D-096).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix runs on generated files in a temporary folder. No real disc or camcorder file is used."""
# hashlib gives SHA-256 fingerprints, used to prove that source files are never changed.
import hashlib
# io.StringIO captures what the worker prints.
import io
# json decodes FFprobe's JSON and the worker's join-check line.
import json
# Path builds file paths.
from pathlib import Path
# shutil.which finds tools; shutil.copy duplicates fixture files.
import shutil
# subprocess runs ffprobe.
import subprocess
# sys.path is extended below; sys.stdout is patched in run_job.
import sys
# tempfile makes the folder holding all generated clips.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces functions and sys.stdout temporarily.
from unittest.mock import patch

# Make src/ importable so remux_helper (the worker) can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make tests/ importable so broadcast_fixtures can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# broadcast_fixtures makes small DVD and television sample files with FFmpeg.
import broadcast_fixtures as fixtures
# remux_helper holds run_join_job, run_join_check and the other worker entry points under test.
import remux_helper as worker

# Truthy only when ffmpeg, ffprobe and mkvmerge are all installed (and returns the last path); otherwise None or ''.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')


# Returns how many video pictures (packets) the first video stream of a file holds, counted by ffprobe, as an int.
def frames(path):
    # -count_packets makes ffprobe read the file and fill nb_read_packets; JSON output is easy to parse.
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    # nb_read_packets arrives as a string, so convert it.
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


# Returns the SHA-256 of a file's bytes as hex text, so two files (or one file before and after) can be compared.
def digest(path):
    # Read the whole (small) file and hash it.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Makes a short MPEG-2 program stream test clip. path: output; form: FFmpeg container name ('mpeg' or 'vob');
# sound: audio codec ('mp2' or 'ac3'); seconds: length; hue: rotates the picture colours and shifts the tone pitch so two
# clips differ and a join of them can be told from one clip played twice.
def make_program_stream(path, form, sound, seconds=4, hue=0):
    # Two generated inputs (a 320x240 25 fps test picture with a colour shift, and a stereo sine tone at 48 kHz) encoded
    # as MPEG-2 video at 1 Mbit/s with a keyframe every 12 pictures, then written in the chosen program-stream form.
    fixtures.ffmpeg('-f', 'lavfi', '-i', f'testsrc2=s=320x240:r=25:d={seconds},hue=h={hue}', '-f', 'lavfi', '-i',
                    f'sine=f={440 + hue}:d={seconds}:r=48000', '-c:v', 'mpeg2video', '-b:v', '1M', '-g', '12',
                    '-c:a', sound, '-ac', '2', '-f', form, str(path))


# Lists the leftover working files in a folder: names starting with '.meedya' are the worker's temporary files, which
# must all be removed when a job ends, so this should be an empty list.
def stray_files(folder):
    # List comprehension over the folder's entries keeping only names with the worker's temporary-file prefix.
    return [path.name for path in Path(folder).iterdir() if path.name.startswith('.meedya')]


# Protects D-096 / #192: DVD (.vob), MPEG (.mpg) and camcorder .mod files are program streams (camcorder .tod is a transport stream, D-511), and Joining
# must accept them, join them frame-complete, refuse what is not valid, and never change a source or leave temp files.
@unittest.skipUnless(FFMPEG, 'FFmpeg and MKVToolNix are needed')
class ProgramStreamJoinTests(unittest.TestCase):
    # Generates every fixture once (they are slow to make) and records a fingerprint of each so tests can prove nothing was altered.
    @classmethod
    def setUpClass(cls):
        # The folder object is kept so tearDownClass can remove it.
        cls.holder = tempfile.TemporaryDirectory()
        # Path form of the folder.
        cls.folder = Path(cls.holder.name)
        # Two MPEG program-stream clips with MP2 sound (the second one colour-shifted).
        make_program_stream(cls.folder / 'a.mpg', 'mpeg', 'mp2')
        make_program_stream(cls.folder / 'b.mpg', 'mpeg', 'mp2', hue=90)
        # Two DVD VOB clips with AC-3 sound, the second colour-shifted.
        make_program_stream(cls.folder / 'a.vob', 'vob', 'ac3')
        make_program_stream(cls.folder / 'b.vob', 'vob', 'ac3', hue=90)
        # Camcorder naming: .mod is a program stream under another extension; .tod is a transport stream (D-511), so it is made as one.
        shutil.copy(cls.folder / 'a.vob', cls.folder / 'cam.mod')
        shutil.copy(cls.folder / 'b.vob', cls.folder / 'cam2.mod')
        # Two copies of one transport-stream clip under the .tod name (the same tracks, so they can be paired).
        fixtures.make_transport(cls.folder / 'cam.tod')
        shutil.copy(cls.folder / 'cam.tod', cls.folder / 'cam2.tod')
        # A DVD clip with PCM sound, and an identical second copy to join it with.
        fixtures.make_dvd_pcm(cls.folder / 'pcm.vob')
        shutil.copy(cls.folder / 'pcm.vob', cls.folder / 'pcm2.vob')
        # A television recording (transport stream), which takes a different route from a program stream.
        fixtures.make_transport(cls.folder / 'tv.ts')
        # The bytes of a.vob, to be cut in two halves below.
        data = (cls.folder / 'a.vob').read_bytes()
        # A subfolder for pieces of one DVD title.
        cls.folder.joinpath('pieces').mkdir()
        # First half of the bytes named like the first piece of video title set 1 (DVD names pieces VTS_01_1, VTS_01_2 ...).
        cls.folder.joinpath('pieces', 'VTS_01_1.VOB').write_bytes(data[:len(data) // 2])
        # Second half named as the second piece.
        cls.folder.joinpath('pieces', 'VTS_01_2.VOB').write_bytes(data[len(data) // 2:])
        # SHA-256 of every source file in the main folder, taken before any test runs (dict comprehension).
        cls.sums = {path.name: digest(path) for path in cls.folder.iterdir() if path.is_file()}

    # Removes the generated folder after the last test.
    @classmethod
    def tearDownClass(cls):
        # Deletes the temporary folder and everything in it.
        cls.holder.cleanup()

    # Runs a worker entry point (function) with the job dictionary, without writing a log or exiting the test process.
    # Returns (printed text, failure text or None). A SystemExit from the worker means the job failed.
    def run_job(self, function, job):
        # Collects what the worker prints.
        out = io.StringIO()
        # None means success.
        failed = None
        # Stub out the run log (no real log file), and capture stdout; report_failure is mocked so the failure text can be read.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # The worker ends a failed job with SystemExit, so it is caught here.
            try:
                # Run the job.
                function(job)
            # SystemExit means the worker gave up.
            except SystemExit:
                # The text given to report_failure (its second argument), or a generic word if it was never called.
                failed = str(report.call_args.args[1]) if report.call_args else 'failed'
        # Printed output and the failure text.
        return out.getvalue(), failed

    # Runs a join job of the named clips (relative to the fixture folder) into the named output; trims optionally cuts sections.
    def join(self, clips, name, trims=None):
        # The job dictionary the app would send: absolute source paths and the destination path.
        job = {'sources': [str(self.folder / clip) for clip in clips], 'destination': str(self.folder / name)}
        # Only add trims when given.
        if trims:
            # One start/end pair (in seconds, as text) per source.
            job['trims'] = trims
        # Run it through the real join entry point.
        return self.run_job(worker.run_join_job, job)

    # Asserts that no fixture file changed since setUpClass and no temporary working file remains.
    def clean(self):
        # Check each recorded fingerprint.
        for name, value in self.sums.items():
            # The message names the file that changed.
            self.assertEqual(digest(self.folder / name), value, f'{name} changed')
        # No leftover '.meedya' working files.
        self.assertEqual(stray_files(self.folder), [])

    # Scenario: join two MPG clips to MKV and MOV, and two VOB clips to MP4. A failure means a program-stream join lost
    # pictures or was refused.
    def test_two_mpg_clips_join_whole_to_every_output(self):
        # MP2 sound is held by MKV and MOV; MP4 takes the AC-3 pair.
        for extension, names in (('.mkv', ('a.mpg', 'b.mpg')), ('.mov', ('a.mpg', 'b.mpg')),
                                 ('.mp4', ('a.vob', 'b.vob'))):
            # subTest reports each output type separately.
            with self.subTest(extension=extension):
                # Join into mpg.mkv / mpg.mov / mpg.mp4.
                text, failed = self.join(list(names), f'mpg{extension}')
                # No failure; the worker's output is shown if there was one.
                self.assertIsNone(failed, text)
                # The joined file must have exactly twice the pictures of one input (both clips are the same length).
                self.assertEqual(frames(self.folder / f'mpg{extension}'), 2 * frames(self.folder / names[0]))
                # The worker names what it recognised the inputs as.
                self.assertIn('a program stream', text)
        # Sources unchanged and no temporary files left.
        self.clean()

    # Scenario: an MKV clip mixed with a VOB, then a VOB trimmed from 1 s to 3 s. A failure means mixed joins or trims of
    # program streams break.
    def test_vob_clips_join_with_an_mkv_clip_and_a_trimmed_section(self):
        # Path of an MKV made from a.vob.
        mkv = self.folder / 'first.mkv'
        # copy_plain remuxes without re-encoding; the lambda discards its progress lines.
        worker.copy_plain(self.folder / 'a.vob', mkv, lambda line: None)
        # Join the MKV and a VOB.
        text, failed = self.join(['first.mkv', 'b.vob'], 'mixed.mkv')
        # Must succeed.
        self.assertIsNone(failed, text)
        # Two clips of equal length give double the pictures.
        self.assertEqual(frames(self.folder / 'mixed.mkv'), 2 * frames(self.folder / 'a.vob'))
        # Join one VOB cut to the section between 1 and 3 seconds.
        text, failed = self.join(['a.vob'], 'trim.mp4', [{'start': '1', 'end': '3'}])
        # Must succeed.
        self.assertIsNone(failed, text)
        # Duration is about 2 s; delta 0.3 allows for cutting on keyframes (a keyframe every 12 pictures is about 0.5 s).
        self.assertAlmostEqual(float(worker.probe(self.folder / 'trim.mp4')['format']['duration']), 2.0, delta=0.3)
        # Sources unchanged.
        self.clean()

    # Scenario: join two .mod files (program streams) and two .tod files (transport streams). A failure means camcorder file names are not recognised.
    def test_camcorder_names_are_accepted(self):
        # Pairs of camcorder-named files with the output name for each.
        for first, second, out in (('cam.mod', 'cam2.mod', 'cam_mod.mkv'), ('cam.tod', 'cam2.tod', 'cam_tod.mkv')):
            # Join the pair.
            text, failed = self.join([first, second], out)
            # Must succeed.
            self.assertIsNone(failed, text)
            # The sources must have pictures, or the sum would prove nothing.
            self.assertGreater(frames(self.folder / first), 0)
            # The picture count is the sum of the two sources.
            self.assertEqual(frames(self.folder / out), frames(self.folder / first) + frames(self.folder / second))
        # Sources unchanged.
        self.clean()

    # Scenario: join two DVD files whose sound is PCM. A failure means DVD PCM (a format MKV cannot store as is) is
    # not converted to plain PCM or the join fails.
    def test_dvd_sound_is_joined_as_plain_pcm(self):
        # Join the two PCM clips.
        text, failed = self.join(['pcm.vob', 'pcm2.vob'], 'pcm.mkv')
        # Must succeed.
        self.assertIsNone(failed, text)
        # The audio streams of the result.
        audio = [s for s in worker.probe(self.folder / 'pcm.mkv')['streams'] if s['codec_type'] == 'audio']
        # Signed 16-bit little-endian PCM is the plain form.
        self.assertEqual(audio[0]['codec_name'], 'pcm_s16le')
        # Sources unchanged.
        self.clean()

    # Scenario: a transport stream and a VOB in one join. A failure means files are not identified by what they hold, or
    # a source gets changed.
    def test_a_program_stream_and_a_television_recording_each_take_their_own_route(self):
        # Join the two different kinds.
        text, failed = self.join(['tv.ts', 'a.vob'], 'tvps.mkv')
        # Different settings may refuse the join; either way each file is named for what it holds and none changes.
        self.assertIn('a television recording', text)
        # The VOB is named as a program stream.
        self.assertIn('a program stream', text)
        # Sources unchanged.
        self.clean()

    # Scenario: an MKV file with a .vob name. A failure means a file is trusted by its name instead of its content.
    def test_a_file_that_is_neither_is_refused_by_what_it_holds(self):
        # An MKV clip with a program stream's name.
        worker.copy_plain(self.folder / 'a.vob', self.folder / 'fake.mkv', lambda line: None)
        # Rename it to .vob so only the name says program stream.
        (self.folder / 'fake.mkv').rename(self.folder / 'fake.vob')
        # Try to join it, with an output named fake.mkv.
        text, failed = self.join(['fake.vob'], 'fake.mkv')
        # The refusal text says what the file really holds.
        self.assertIn('does not hold a program stream or a television recording', failed or '')
        # No output file was left behind.
        self.assertFalse((self.folder / 'fake.mkv').exists())
        # Remove the fake source so later tests see the normal folder.
        (self.folder / 'fake.vob').unlink()
        # No temporary files remain.
        self.assertEqual(stray_files(self.folder), [])

    # Scenario: the two halves of one DVD title (VTS_01_1 and VTS_01_2). A failure means the worker would start joining
    # pieces whose ends do not meet cleanly, or write output before refusing.
    def test_pieces_of_a_dvd_title_are_refused_before_anything_is_written(self):
        # The folder holding the two pieces.
        pieces = self.folder / 'pieces'
        # Join job for both pieces.
        job = {'sources': [str(pieces / 'VTS_01_1.VOB'), str(pieces / 'VTS_01_2.VOB')],
               'destination': str(self.folder / 'dvd.mkv')}
        # Run the join.
        text, failed = self.run_job(worker.run_join_job, job)
        # The message says which piece continues which.
        self.assertIn('VTS_01_2.VOB continues VTS_01_1.VOB', failed or '')
        # And that nothing was produced.
        self.assertIn('Nothing was joined', failed or '')
        # No output file.
        self.assertFalse((self.folder / 'dvd.mkv').exists())
        # No temporary files.
        self.assertEqual(stray_files(self.folder), [])
        # The check that runs before the join refuses them for the same reason.
        text, failed = self.run_job(worker.run_join_check, dict(job))
        # The check reports through failure text or normal output, so both are searched for the word.
        self.assertIn('continues', (failed or '') + text)

    # Scenario: the second piece alone. A failure means a later piece is accepted as a whole title, or the message loses
    # D-096's wording (#206).
    def test_a_later_piece_on_its_own_says_what_it_looks_like(self):
        # The folder holding the pieces.
        pieces = self.folder / 'pieces'
        # Join only the second piece.
        text, failed = self.run_job(worker.run_join_job, {
            'sources': [str(pieces / 'VTS_01_2.VOB')], 'destination': str(self.folder / 'later.mkv')})
        # No output file.
        self.assertFalse((self.folder / 'later.mkv').exists())
        # No temporary files.
        self.assertEqual(stray_files(self.folder), [])
        # It must be refused, and with D-096's words, not a count from the copy's own check (#206).
        self.assertIn('looks like a later piece of a DVD title', failed or '', text)
        # The old picture-count wording must not appear.
        self.assertNotIn('pictures instead of', failed or '')

    # Scenario: the metadata editor is given a VOB. A failure means the metadata tool would try to edit a program
    # stream, which cannot hold the tags.
    def test_metadata_does_not_take_program_streams(self):
        # Run the metadata inspection on a.vob through the same job runner.
        text, failed = self.run_job(lambda job: worker.run_metadata_job(job['path'], '--metadata-inspect'),
                                    {'path': str(self.folder / 'a.vob')})
        # It failed, and the reason says which kinds of file the metadata tool does take (a VOB is not among them).
        self.assertTrue(failed)
        self.assertIn('Choose an existing MKV, MP4, M4V or MOV file', failed)

    # Scenario: the pre-join check on two MPG clips. A failure means the app's Join screen would say a valid pair is not ready.
    def test_the_join_check_reads_program_streams(self):
        # Run the check (it reports, it does not join).
        text, failed = self.run_job(worker.run_join_check, {
            'sources': [str(self.folder / 'a.mpg'), str(self.folder / 'b.mpg')],
            'destination': str(self.folder / 'check.mkv')})
        # Must not fail.
        self.assertIsNone(failed, text)
        # The check prints one line starting MEEDYA_JOIN_CHECK= followed by JSON.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Split at the first '=' and read the JSON; "ready" must be true.
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])
        # Sources unchanged.
        self.clean()


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
