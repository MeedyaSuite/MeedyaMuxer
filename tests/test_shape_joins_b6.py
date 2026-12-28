# Joins across picture shapes through the ordinary join (B6, #191, D-101): trims, chapters, subtitles, PCM, HEVC, sound
# placement. Generated clips, real FFmpeg and MKVToolNix, Apple's reader where swiftc is there.
# Copyright © 2026 MWBM Partners. All rights reserved.
# io.StringIO captures what the join job prints.
import io  # StringIO captures what the join job prints
# json decodes the MEEDYA_JOIN_CHECK result line.
import json
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds the media tools on the search path.
import shutil
# struct.unpack reads the big-endian numbers inside an MP4 pasp box.
import struct
# subprocess runs ffprobe and the Apple checker.
import subprocess
# sys: edits the import search path and replaces standard output.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Provides SWIFTC, the path of the Swift compiler (or None).
import apple_check
# Library code with the MP4 atom reader used to examine the output.
import library_metadata as library
# Test fixtures: tool paths and generators of small clips.
import media_fixtures as media
# The module that decides and writes picture shape (aspect ratio) data.
import picture_shapes
# The main worker module containing the join job functions.
import remux_helper as worker
# The ordinary join's sound-position tests, whose methods are reused below.
from test_joining import SoundPositionTests
# Helper that reads an MP4's video sample table.
from test_picture_shapes import video_table

# True only when every tool the Apple-backed class needs is present: FFmpeg, x265, x264, mkvmerge, Apple AAC, swiftc.
READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and media.has_encoder('aac_at') and apple_check.SWIFTC)
# Pixel (sample) aspect ratios of the three clips: 4:3, 16:9, 4:3 on a 720x576 picture.
SARS = ('16/15', '64/45', '16/15')


# Return the SHA-256 hash of every packet of the streams ffprobe selects, in file order, so two files can be compared
# for identical stored data. Inputs: file path and an ffprobe stream selector ('v' video, 'a' audio).
def data_hashes(path, selector):
    # Run ffprobe listing each packet's data hash as CSV lines like "packet,<hash>".
    text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', selector, '-show_entries', 'packet=data_hash',
                           '-show_data_hash', 'sha256', '-of', 'csv', str(path)], capture_output=True, text=True).stdout
    # Take the hash after the comma on each non-empty line.
    return [line.split(',')[1] for line in text.splitlines() if line]


def decoded_shapes(tool, path):
    """The runs of decoded pictures that Apple's reader gives, as the pixel shape each carries (tools/shapecheck.swift)."""
    # Run the compiled checker and capture its report.
    text = subprocess.run([str(tool), str(path)], capture_output=True, text=True).stdout
    # Everything after the "decoded:" heading is the decode report.
    block = text.split('decoded:', 1)[1]
    # Each line containing "samples:" describes one run; keep what follows it (the shape).
    return [line.split('samples:', 1)[1].strip() for line in block.splitlines() if 'samples:' in line]


# Protects the rule that a shape join never re-compresses the start of an HEVC (H.265) clip, because Apple's players
# do not follow the shape change inside re-encoded HEVC (R18 S2). A failure means such a start is left re-compressed
# and the join could play wrongly on Apple software.
class NoRecompressedHevcStartTests(unittest.TestCase):
    # Scenario: three clips, the first HEVC and the others H.264/HEVC, with start methods recompress, recompress, copy.
    # Failure: the first clip keeps a re-compressed HEVC start, or the person is not told about the change.
    def test_a_recompressed_hevc_start_gives_way_in_a_shape_join(self):  # R18 S2
        # Minimal probe results: an HEVC video stream...
        movie = {'streams': [{'codec_type': 'video', 'codec_name': 'hevc', 'disposition': {}}]}
        # ...and an H.264 one.
        other = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'disposition': {}}]}
        # Start method planned for each clip (a list the function edits in place).
        methods = ['recompress', 'recompress', 'copy']
        # Matching choice records: clip 1 offers a hidden lead-in as an alternative, clip 2 has none.
        choices = [{'method': 'recompress', 'alternative': {'method': 'lead-in'}},
                   {'method': 'recompress', 'alternative': None}, {'method': 'copy'}]
        # Apply the rule to clips a, b, c (clips 1 and 3 are HEVC, clip 2 is H.264); it returns messages for the person.
        said = worker.no_recompressed_hevc_start_across_shapes(
            [Path('a.mov'), Path('b.mov'), Path('c.mov')], [movie, other, movie], methods, choices)
        # Clip 1 switches to the lead-in; the H.264 clip 2 keeps recompress; clip 3 still copies.
        self.assertEqual(methods, ['lead-in', 'recompress', 'copy'])
        # Clip 1's choice record is replaced by its alternative.
        self.assertEqual(choices[0], {'method': 'lead-in'})
        # One message only, for the one clip that changed.
        self.assertEqual(len(said), 1)
        # It names the clip by number and file name.
        self.assertIn('Clip 1 (a.mov)', said[0])
        # And says what was done instead.
        self.assertIn('hidden lead-in', said[0])


# Protects the sound-position promise for shape joins: with clips of three shapes, sound stays on its own pictures to
# within a millisecond (Apple: two pictures), every section keeps its own shape, and Apple's reader follows. A
# failure means sound drifts at the joins or a section is shown in the wrong shape. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264, x265 and Apple AAC, MKVToolNix and swiftc are needed')
class ShapeSoundTests(unittest.TestCase):
    # The sound-position checks of the ordinary join (tests/test_joining.py, SoundPositionTests), run on clips of
    # three picture shapes: 4:3, 16:9, 4:3.
    # Borrow the three helper methods as they are, so both join kinds are held to one standard.
    join = SoundPositionTests.join
    # Second borrowed helper: the readings of the sound positions.
    readings = SoundPositionTests.readings
    # Third borrowed helper: the check that compares them.
    check = SoundPositionTests.check

    # Make the scratch folder and compile the Apple shape checker once for the class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Cache of generated clips, keyed by (picture kind, sound codec).
        cls.made = {}
        # Where the compiled checker goes.
        cls.tool = cls.folder / 'shapecheck'
        # Compile tools/shapecheck.swift with optimisation and a scratch module cache.
        built = subprocess.run([apple_check.SWIFTC, '-O', '-module-cache-path', str(cls.folder / 'cache'),
                                str(Path(__file__).resolve().parents[1] / 'tools' / 'shapecheck.swift'), '-o',
                                str(cls.tool)], capture_output=True, text=True)
        # If the build failed, the Apple part of the test is skipped (tool = None).
        if built.returncode:
            # No Apple reader was built, so the Apple part of the test is skipped.
            cls.tool = None

    # Return three clips (shapes 4:3, 16:9, 4:3) of the given picture kind and sound codec, making them on first use.
    def clips(self, kind, codec):
        # Only generate once per combination.
        if (kind, codec) not in self.made:
            # PCM sound needs a MOV wrapper; AAC goes in MP4.
            extension = 'mov' if codec == 'pcm' else 'mp4'
            # One clip per entry of SARS, numbered 0, 1, 2, with sound bursts so sync can be measured.
            self.made[kind, codec] = [
                media.make_clip(self.folder / f'{kind}-{codec}-{n}.{extension}', kind, n, codec=codec, bursts=True,
                                sar=sar) for n, sar in enumerate(SARS)]
        # Return the stored list.
        return self.made[kind, codec]

    # Read an output's video table and return (picture sizes, which description each picture uses, the pasp shape
    # pairs of each description).
    def descriptions(self, output):
        # Sizes and description numbers come from the sample table; entries are the sample descriptions.
        _, sizes, described, entries = video_table(output)
        # In each description skip its fixed header, find the pasp box and decode its two big-endian 32-bit numbers.
        pasp = [struct.unpack('>II', dict(library.atoms(payload[picture_shapes.PAYLOAD_HEAD:]))[b'pasp'])
                for _, payload in entries]
        # Hand all three back.
        return sizes, described, pasp

    # The matrix tried: (picture codec, sound codec, trimmed or not, output extensions allowed for that codec).
    # HEVC and PCM are MOV only here, since MP4 does not carry them with this join.
    CASES = ((media.H264, 'aac', False, ('.mp4', '.mov')), (media.H264, 'aac', True, ('.mp4', '.mov')),
             (media.HEVC, 'aac', False, ('.mov',)), (media.HEVC, 'aac', True, ('.mov',)),
             (media.H264, 'pcm', False, ('.mov',)), (media.H264, 'pcm', True, ('.mov',)))

    # Scenario: join the three-shape clips for every case in the matrix. Failure: sound is out of step at a join,
    # a section is stored in the wrong shape description, or Apple's reader shows a section in the wrong shape.
    def test_every_section_is_in_its_own_shape_and_in_step(self):
        # Every row of the matrix.
        for kind, codec, trim, outputs in self.CASES:
            # Make (or fetch) the three input clips.
            clips = self.clips(kind, codec)
            # Every allowed container.
            for extension in outputs:
                # Report each combination separately.
                with self.subTest(video=kind, sound=codec, trim=trim, output=extension):
                    # Join them; returns the output path, the plan and the printed text.
                    output, planned, text = self.join(clips, f'{kind}-{codec}-{trim}{extension}', trim)
                    # The job must say it noticed the shape difference.
                    self.assertIn('differ in picture shape', text)
                    # Sound at each join sits on its own pictures within a millisecond (Apple: two pictures), so
                    # the 5.3 ms a join used to add to each later clip is gone.
                    worst = self.check(clips, clips, output, planned, media.KINDS[kind][1], trim)
                    # The check must have produced all three readings (the check itself asserts the limits).
                    self.assertEqual(set(worst), {'Apple', 'by time', 'one run'})
                    # Get the picture sizes, description numbers and shape pairs.
                    sizes, described, pasp = self.descriptions(output)
                    # Two shapes in all: 16:15 (4:3) and 64:45 (16:9).
                    self.assertEqual(pasp, [(16, 15), (64, 45)])
                    # Descriptions 1 and 2 are both in use.
                    self.assertEqual(sorted(set(described)), [1, 2])
                    # 4:3, 16:9, 4:3: the third section uses the first description again.
                    self.assertEqual(described[0], 1)
                    # The last section uses the first description again.
                    self.assertEqual(described[-1], 1)
                    # Count where the description number changes: twice (1 to 2, then 2 to 1).
                    self.assertEqual(len([1 for a, b in zip(described, described[1:]) if a != b]), 2)
                    # Every picture has a description number.
                    self.assertEqual(len(sizes), len(described))
                    # Only when the Apple checker was built.
                    if self.tool:
                        # Apple's reader decodes each section in its own shape: 4:3, 16:9, 4:3 (R18 S2).
                        runs = decoded_shapes(self.tool, output)
                        # Three runs of decoded pictures.
                        self.assertEqual(len(runs), 3, runs)
                        # First and third runs share a shape...
                        self.assertEqual(runs[0], runs[2])
                        # ...which differs from the middle one.
                        self.assertNotEqual(runs[0], runs[1])

    # Scenario: join whole clips and compare every stored video and audio packet. Failure: the join re-encodes or
    # drops data, so the output is not an exact copy of the inputs; or hidden work files remain.
    def test_whole_clips_keep_every_video_and_sound_packet(self):
        # The H.264 plus AAC set.
        clips = self.clips(media.H264, 'aac')
        # Join without trims.
        output, planned, text = self.join(clips, 'identical.mp4', False)
        # Check video then audio.
        for selector in ('v', 'a'):
            # Hashes of all the inputs' packets of this kind, in order.
            wanted = [h for clip in clips for h in data_hashes(clip, selector)]
            # The output must hold exactly those, unchanged.
            self.assertEqual(data_hashes(output, selector), wanted, selector)
        # No hidden working files (names starting .meedya) may remain.
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.meedya')], [])


# Protects other shape-join behaviours: chapters and subtitles from MKV clips, different frame rates, encoder-setting
# mismatches, shapes stated only by the file wrapper, damaged files, MKV and size refusals, and the dry-run check.
# A failure means a join that should work is refused, or a bad one is saved. Skipped without x264 and mkvmerge.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264 and MKVToolNix are needed')
# Test class: joins that must be refused or saved for other shapes of clip.
class ShapeJoinOtherTests(unittest.TestCase):
    # Make the shared clips once.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Two 3 second H.264 MP4 clips: 4:3 then 16:9 (SARS[:2] drops the third entry).
        cls.mp4 = [media.make_clip(cls.folder / f'p{n}.mp4', media.H264, n, seconds=3, sar=sar)
                   for n, sar in enumerate(SARS[:2])]
        # MKV sources with chapters and a subtitle track.
        cls.mkv = [media.add_text(clip, cls.folder / f'{clip.stem}.mkv', cues=[(100, 900, f'cue {n}')],
                                  chapters=[(0, 1500, f'one {n}'), (1500, 3000, f'two {n}')])
                   for n, clip in enumerate(cls.mp4)]

    # Run one worker job function on clips with logging and failure reporting stubbed out (same idea as in
    # test_shape_joins.py). Returns (text printed, failure message or None).
    def job(self, function, clips, name, trims=None):
        # Job description: full source paths and the destination inside the scratch folder.
        job = {'sources': [str(c) for c in clips], 'destination': str(self.folder / name)}
        # Add trims only when given.
        if trims:
            # Add the trims.
            job['trims'] = trims
        # Capture buffer for printed text; failed stays None unless the job exits through report_failure.
        out, failed = io.StringIO(), None
        # Stub the run log, its closer, standard output and the failure reporter.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # A failing job reports then raises SystemExit.
            try:
                # Run the join job.
                function(job)
            # The failure is read from the mocked reporter below.
            except SystemExit:
                # The failure text is the second argument of the reporter call.
                failed = str(report.call_args.args[1])
        # Hand back printed text and failure.
        return out.getvalue(), failed

    # Scenario: join two MKV clips that carry chapters and a subtitle into MP4. Failure: chapters or the text track
    # are lost, or the second shape is not stored.
    def test_chapters_and_subtitles_from_mkv_clips_are_kept(self):
        # Join them.
        text, failed = self.job(worker.run_join_job, self.mkv, 'text.mp4')
        # No failure.
        self.assertIsNone(failed, text)
        # Probe the result.
        movie = worker.probe(self.folder / 'text.mp4')
        # MP4 may also list its chapter text track as a data track.
        self.assertEqual([t['codec_type'] for t in movie['streams']][:3], ['video', 'audio', 'subtitle'])
        # Two clips with two chapters each give four chapters.
        self.assertEqual(len(movie['chapters']), 4)
        # Two picture descriptions remain.
        _, _, described, entries = video_table(self.folder / 'text.mp4')
        # Two picture descriptions are still present.
        self.assertEqual(sorted(set(described)), [1, 2])

    # Scenario: clips at 25 and 29.97 pictures a second and in different shapes. Failure: the join refuses or loses
    # pictures when the frame rate differs as well.
    def test_clips_that_differ_in_frame_rate_as_well_as_shape_join_with_every_picture(self):
        # Measured on 2 December 2026: 25 and 29.97 a second, 4:3 then 16:9, join into MP4 with every check passing.
        # List of generated clip paths.
        clips = []
        # Two rows: (frame rate, shape). 30000/1001 is exactly 29.97.
        for number, (rate, sar) in enumerate((('25', '16/15'), ('30000/1001', '64/45'))):
            # Output path for this clip.
            path = self.folder / f'rate{number}.mp4'
            # Generate 3 seconds of picture and tone, with a keyframe every 25 pictures.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                      f'testsrc=s=720x576:r={rate}:d=3', '-f', 'lavfi', '-i', 'sine=f=440:d=3:r=48000', '-c:v',
                      'libx264', '-g', '25', '-vf', f'setsar={sar}', '-c:a', 'aac', path)
            # Keep it.
            clips.append(path)
        # Join them.
        text, failed = self.job(worker.run_join_job, clips, 'rates.mp4')
        # No failure.
        self.assertIsNone(failed, text)
        # The joined file.
        output = self.folder / 'rates.mp4'
        # Read its video table.
        _, sizes, described, entries = video_table(output)
        # Both shapes present.
        self.assertEqual(sorted(set(described)), [1, 2])
        # Picture count equals the total in the inputs.
        self.assertEqual(len(sizes), sum(len(data_hashes(clip, 'v')) for clip in clips))
        # And the stored video data is identical, packet for packet.
        self.assertEqual(data_hashes(output, 'v'), [h for clip in clips for h in data_hashes(clip, 'v')])

    # Scenario: a third clip has the first clip's shape but different x264 settings (cabac off), so its decoder setup
    # data differs. Failure: the join goes ahead and the output would not decode, or the pre-check disagrees.
    def test_clips_of_one_shape_with_different_encoder_settings_are_refused(self):
        # R18 S1: the third clip shares the first one's shape but not its setup data, so it would not decode.
        odd = self.folder / 'odd.mp4'
        # Re-encode clip 0 with CABAC (an entropy coding mode) disabled; sound is copied.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mp4[0], '-c:v', 'libx264', '-x264-params',
                  'cabac=0', '-c:a', 'copy', odd)
        # Order: 4:3, 16:9, then the odd one (4:3 again).
        clips = [self.mp4[0], self.mp4[1], odd]
        # Both the real join and the dry-run check must refuse.
        for function in (worker.run_join_job, worker.run_join_check):
            # Report each separately by function name.
            with self.subTest(function=function.__name__):
                # Run it.
                text, failed = self.job(function, clips, 'setup.mp4')
                # The reason must be named ("or ''" guards against failed being None).
                self.assertIn('different encoder settings', failed or '')
        # Nothing was saved.
        self.assertFalse((self.folder / 'setup.mp4').exists())

    # Scenario: a clip whose shape was changed only in the MP4 wrapper (not in the video). Failure: the join starts and
    # fails late, or the message does not explain the mismatch.
    def test_a_shape_stated_only_by_the_file_wrapper_is_refused_early(self):
        # R18 minor 1: copying with -aspect changes only the wrapper, so there is no picture of the new shape to lift.
        wrapped = self.folder / 'wrapped.mp4'
        # Copy all streams unchanged but declare 16:9 in the wrapper.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mp4[0], '-c', 'copy', '-aspect', '16:9', wrapped)
        # Both the real join and the dry-run check.
        for function in (worker.run_join_job, worker.run_join_check):
            # Report each separately.
            with self.subTest(function=function.__name__):
                # Join the plain clip and the wrapper-only clip.
                text, failed = self.job(function, [self.mp4[0], wrapped], 'wrapped-out.mp4')
                # The video states 16:15 itself and the wrapper says another shape: both are named (R19-A M3).
                self.assertIn('Clip 2 (wrapped.mp4) states one picture shape in its file wrapper', failed or '')
                # The video's own shape is named too.
                self.assertIn('a different one inside the video (16:15)', failed or '')
        # Nothing was saved.
        self.assertFalse((self.folder / 'wrapped-out.mp4').exists())

    # Scenario: an output called shapes.mp4. Failure: the shape step's own work file used that name and clashed with
    # it (R18 minor 2).
    def test_an_output_named_shapes_joins(self):
        # R18 minor 2: the work file of the shape step no longer takes the name an output may have.
        text, failed = self.job(worker.run_join_job, self.mp4, 'shapes.mp4')
        # No failure.
        self.assertIsNone(failed, text)
        # The output exists.
        self.assertTrue((self.folder / 'shapes.mp4').exists())

    # Scenario: flip bytes in the middle of a clip, then check it. Failure: a damaged file passes as good, so a join
    # would silently contain broken pictures; or the undamaged file is wrongly refused.
    def test_a_file_that_does_not_decode_cleanly_stops_the_join(self):
        # Path of the damaged copy.
        broken = self.folder / 'broken.mp4'
        # Editable bytes of the good clip.
        data = bytearray(self.mp4[0].read_bytes())
        # Starting a third into the file, damage every 7th byte over a 4000 byte stretch.
        for at in range(len(data) // 3, len(data) // 3 + 4000, 7):
            # XOR with 0xFF inverts all bits of the byte.
            data[at] ^= 0xFF
        # Save the damaged copy.
        broken.write_bytes(bytes(data))
        # The check must refuse it with a message that also says nothing was joined.
        with self.assertRaisesRegex(ValueError, '(cannot be decoded|may be damaged).*Nothing was joined'):
            # Run the decode check on the damaged clip; it must raise.
            worker.verify_every_picture_decodes(broken)
        # The undamaged clip must pass without raising.
        worker.verify_every_picture_decodes(self.mp4[0])

    # Scenario: MKV output for clips of two shapes. Failure: MKV, which can declare only one shape, is accepted.
    def test_a_join_across_shapes_into_mkv_is_still_refused(self):
        # Try the join to MKV.
        text, failed = self.job(worker.run_join_job, self.mp4, 'refused.mkv')
        # The reason must be given.
        self.assertIn('MKV can declare only one picture shape', failed)
        # And nothing saved.
        self.assertFalse((self.folder / 'refused.mkv').exists())

    # Scenario: a second clip at 640x360 where the first is 720x576. Failure: clips of different picture sizes are
    # joined, which a shape-only join must not allow.
    def test_clips_that_also_differ_in_size_are_refused(self):
        # Path of the smaller clip.
        big = self.folder / 'big.mp4'
        # Generate 2 seconds of 640x360 picture at 30 a second.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=2',
                  '-c:v', 'libx264', '-vf', 'setsar=64/45', big)
        # Try the join.
        text, failed = self.job(worker.run_join_job, [self.mp4[0], big], 'size.mp4')
        # It must fail.
        self.assertTrue(failed)
        # And nothing may be saved.
        self.assertFalse((self.folder / 'size.mp4').exists())

    # Scenario: dry-run check with a start trim on the first clip (start 1 s, second clip untrimmed). Failure: the
    # Join window would wrongly show the join as not ready.
    def test_a_join_check_says_ready_for_trims_across_shapes(self):
        # Run the check; the empty dict means no trim for clip 2.
        text, failed = self.job(worker.run_join_check, self.mp4, 'x.mp4', [{'start': '1'}, {}])
        # No failure.
        self.assertIsNone(failed, text)
        # Find the result line the app reads.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Its JSON must say ready.
        self.assertTrue(json.loads(line.split('=', 1)[1])['ready'])


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
