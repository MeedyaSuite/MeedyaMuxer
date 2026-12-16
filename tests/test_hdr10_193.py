# Check HDR10 details in joins, in H.264, and where they change during a file (#193, D-097).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: HDR10 mastering and light-level values can sit inside the video stream only. When
# MeedyaMuxer copies or joins clips it reads them from the stream and states them in the output container
# (MKV tags, MP4/MOV boxes). This file pins the harder cases from #193: H.264 sources, joins of clips with
# equal or different values, values that change part-way through a file, and the SEI payload parser.
# Apple's own reader (AVFoundation, through a small Swift helper) confirms that MP4 and MOV boxes really read
# back as written. Everything here uses small generated clips, so the tests are slow but self-contained.

"""Real FFmpeg (x264 and x265), MKVToolNix and Apple's AVFoundation on small generated 10-bit PQ clips whose HDR10
details are inside the video only (or, where a test says so, also in the MKV's own tags). Nothing is played; no
player is tried with the written boxes, only the framework that reads them."""
# Standard-library imports: in-memory text capture, JSON, paths, tool lookup, subprocesses, temp folders,
# unittest and mock.patch for swapping functions during a test.
import io
# JSON parsing of ffprobe output.
import json
# Path gives object-style file paths.
from pathlib import Path
# shutil.which finds tools; shutil.copy duplicates files.
import shutil
# Runs ffprobe and the Swift helper as child processes.
import subprocess
# sys.path and sys.stdout.
import sys
# Scratch folders deleted afterwards.
import tempfile
# Python's built-in test framework.
import unittest
# patch swaps a function or value for the length of one with-block.
from unittest.mock import patch

# Make the project's src/ folder and this tests/ folder importable without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Also make this tests/ folder importable (for media_fixtures).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# hdr = HDR metadata code; media = FFmpeg test helpers; worker = the remux/join pipeline under test.
import hdr_metadata as hdr
# Helpers that run FFmpeg to build test clips.
import media_fixtures as media
# The remux/join pipeline under test.
import remux_helper as worker

# Two x265/x264 master-display strings that differ only in luminance (L(max,min) in 0.0001 nits), so clips
# built from them state "different" HDR10 details.
ONE = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)'
# Second master-display string: max 400 nits and min 0.005 nits, so it differs from ONE.
TWO = 'G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(4000000,50)'
# True only when ffmpeg has both encoders and mkvmerge and mkvpropedit exist; otherwise the class is skipped.
READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and shutil.which('mkvpropedit'))
# Path of the Swift compiler, needed once to build Apple's box reader (None if Xcode tools are missing).
SWIFTC = shutil.which('swiftc')
# Cache holding [temp folder, built binary] so the Swift helper is compiled once per test run.
_checker = []


# Builds (once) and returns the path of the Swift helper that asks AVFoundation for a file's HDR boxes.
def checker():
    """Apple's reader of the details, built once from tests/hdr_box_check.swift."""
    # Without the Swift compiler the helper cannot be built: skip the test that asked for it, with the reason, instead of erroring.
    if not SWIFTC:
        # unittest turns SkipTest raised inside a test into a skip.
        raise unittest.SkipTest('swiftc is needed to build the HDR box reader')
    # Empty cache means not built yet.
    if not _checker:
        # Temp folder kept alive in the cache so it is not deleted while the binary is in use.
        folder = tempfile.TemporaryDirectory(prefix='hdrbox-')
        # Keep the temp folder object in the cache so it is not deleted early.
        _checker.append(folder)
        # Where the compiled program will live.
        binary = Path(folder.name, 'hdr_box_check')
        # Compile the helper; a module cache inside the temp folder avoids touching the user's caches.
        built = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'c')),
                                str(Path(__file__).resolve().parent / 'hdr_box_check.swift'), '-o', str(binary)),
                               capture_output=True, text=True)
        # A non-zero exit means compilation failed: surface the compiler's message.
        if built.returncode:
            # Show the compiler's message.
            raise RuntimeError(built.stderr)
        # Cache the binary path as the second list item.
        _checker.append(binary)
    # Index 1 is always the binary.
    return _checker[1]


# Runs Apple's reader on a file and returns what AVFoundation sees as (mastering hex, light-level hex).
def apple_reads(path):
    """(mastering bytes, light bytes) as hex strings, or 'none', from AVFoundation."""
    # Run the helper with a 120 s cap; its output is whitespace-separated words.
    out = subprocess.run((str(checker()), str(path)), capture_output=True, text=True, timeout=120).stdout.split()
    # Words 1 and 3 are the two values (words 0 and 2 are labels).
    return out[1], out[3]


# Computes what the helper SHOULD report for given HDR items, using the project's own box builder.
def expected_boxes(items):
    # Dict of box type -> payload bytes.
    boxes = dict(hdr.hdr_boxes(items))
    # Hex of each payload, or 'none' when that box is not produced.
    return (boxes[b'mdcv'].hex() if b'mdcv' in boxes else 'none', boxes[b'clli'].hex() if b'clli' in boxes else 'none')


# Encodes a raw (container-less) video stream with HDR10 messages inside it.
def make_raw(path, codec, master, light, number, seconds=2):
    """A raw stream whose HDR10 messages are inside the video; no container states them."""
    # HEVC branch uses libx265.
    if codec == 'hevc':
        # master-display and max-cll go in as SEI messages; repeat-headers repeats them at every keyframe;
        # info=0 stops x265 adding its own version-text SEI.
        parameters = ('-c:v', 'libx265', '-x265-params',
                      f'log-level=none:keyint=24:master-display={master}:max-cll={light}:hdr10=1:'
                      'repeat-headers=1:info=0')
    else:
        # x264 reads the light level first; after the mastering display it is dropped.
        # H.264 branch: cll= and mastering-display= are the x264 option names for the same two messages.
        parameters = ('-c:v', 'libx264', '-x264-params', f'cll={light}:mastering-display={master}:keyint=24')
    # Generate a synthetic test pattern; the hue shift (number * 60 degrees) makes each clip's pixels unique.
    # The video is tagged BT.2020 primaries, PQ transfer, 10-bit; -f codec writes a raw elementary stream.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=24:d={seconds},hue=h={number * 60}', '-vf',
              'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc',
              *parameters, '-f', codec, path)
    # Give back the raw stream's path.
    return path


# Makes an MKV clip from a freshly encoded raw stream.
def make_clip(folder, name, codec, master, light, number):
    # Raw stream first.
    raw = make_raw(folder / f'{name}.{codec}', codec, master, light, number)
    # Matching MKV path.
    clip = folder / f'{name}.mkv'
    # From a raw stream, so that the setup data holds no copy of the messages and two clips can be joined.
    # --default-duration 0:24fps gives a raw stream its frame timing.
    media.run('mkvmerge', '-o', clip, '--default-duration', '0:24fps', raw)
    # Give back the MKV clip's path.
    return clip


# Returns the first video stream's ffprobe record.
def video_of(path):
    # Probe the whole file.
    movie = worker.probe(path)
    # First stream whose type is video.
    return next(s for s in movie['streams'] if s['codec_type'] == 'video')


# Returns the HDR items the FILE's own tags/boxes state, keyed by item type.
def held(path):
    """What a file's own tags state: {side data type: item}."""
    # Dict comprehension limited to the two HDR10 item types (other side data is ignored).
    return {item['side_data_type']: item for item in video_of(path).get('side_data_list', [])
            if item['side_data_type'] in worker.HDR_STREAM_ITEMS}


# Counts the video packets in a file, used to prove a join kept every frame.
def frames(path):
    # ffprobe -count_packets reads every packet of the first video stream and reports nb_read_packets.
    text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets', '-show_entries',
                           'stream=nb_read_packets', '-of', 'json', str(path)), capture_output=True, text=True).stdout
    # Parse the JSON and convert the string count to int.
    return int(json.loads(text)['streams'][0]['nb_read_packets'])


# Protects the whole HDR10 handling of copies and joins (#193, D-097): reading messages from H.264 and
# H.265, writing them to MKV/MP4/MOV, refusing or skipping when clips disagree, and saying so to the user.
# A regression would put wrong HDR values on a joined file (washed-out or over-bright playback) or lose them.
@unittest.skipUnless(READY, 'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class Hdr10Tests(unittest.TestCase):
    # Encodes all the clips once: a, a2 (same details), b (different details), two H.264 clips, and a clip
    # that changes details halfway.
    @classmethod
    def setUpClass(cls):
        # Shared temp folder deleted at class end.
        holder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # Keep the folder path for the tests.
        cls.folder = Path(holder.name)
        # a and a2: HEVC, details ONE, MaxCLL 1000 / MaxFALL 400 (different pixels via the last argument).
        cls.a = make_clip(cls.folder, 'a', 'hevc', ONE, '1000,400', 0)
        # Second clip with the same details as a (different pixels).
        cls.a2 = make_clip(cls.folder, 'a2', 'hevc', ONE, '1000,400', 1)
        # b: HEVC with different luminance and light level.
        cls.b = make_clip(cls.folder, 'b', 'hevc', TWO, '500,200', 2)
        # Two H.264 clips with the same details.
        cls.h264 = make_clip(cls.folder, 'h264', 'h264', ONE, '1000,400', 3)
        # Second H.264 clip with the same details.
        cls.h264b = make_clip(cls.folder, 'h264b', 'h264', ONE, '1000,400', 4)
        # One clip whose details change halfway: two encodes with different values appended.
        cls.changing = cls.folder / 'changing.mkv'
        # mkvmerge '+' appends b after a in one track.
        media.run('mkvmerge', '-o', cls.changing, cls.a, '+', cls.b)
        # What the worker finds inside the HEVC and H.264 streams (the expected written values).
        cls.items = worker.in_stream_hdr(cls.a, video_of(cls.a))
        # Details found inside the H.264 stream: what outputs should state.
        cls.items_h264 = worker.in_stream_hdr(cls.h264, video_of(cls.h264))
        # Counter that gives each output file a unique name.
        cls.count = 0

    # Helper: runs a worker job function (a join or a join check) the way the app does, capturing printed
    # output and any failure message. Returns (printed text, failure message or None).
    def run_job(self, function, job):
        # In-memory stand-in for stdout.
        out = io.StringIO()
        # Stays None unless the job exits through SystemExit.
        failed = None
        # Patch out the run log and failure reporter so no real log file or exit happens; backslash lines
        # continue the with-statement.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                # Run the job.
                function(job)
            # The worker ends a failed job with SystemExit.
            except SystemExit:
                # The worker ends failed jobs with SystemExit; take the message given to report_failure.
                failed = str(report.call_args.args[1]) if report.call_args else 'failed'
        # Give back the printed text and the failure message (None if it worked).
        return out.getvalue(), failed

    # Helper: returns a fresh, unique output path with the wanted extension.
    def target(self, extension):
        # type(self).count += 1 updates the class counter, shared across tests.
        type(self).count += 1
        # Unique file name made from the counter and the extension.
        return self.folder / f'out{self.count}{extension}'

    # Helper: joins clips into a new file; returns (output path, printed text, failure message or None).
    def join(self, clips, extension):
        # Destination.
        output = self.target(extension)
        # Job description in the format the app gives the worker.
        text, failed = self.run_job(worker.run_join_job, {'sources': [str(c) for c in clips],
                                                          'destination': str(output)})
        # Give back the path, printed text and failure message.
        return output, text, failed

    # Helper: remuxes one source; returns (output path, the worker's messages joined by newlines).
    def remux(self, source, extension):
        # Fresh output path.
        output = self.target(extension)
        # Collects progress messages.
        lines = []
        # Run the real remux; progress messages are collected in lines.
        worker.remux(source, output, lines.append)
        # Give back the path and the messages as one text.
        return output, '\n'.join(lines)

    # Helper assertion: the file states exactly these HDR items, and (for MP4/MOV) Apple's reader agrees.
    def assert_written(self, path, items, apple=True):
        """The file's own tags state exactly these items; where it is MP4 or MOV, Apple's reader gives the boxes."""
        # What the file holds.
        got = held(path)
        # Same set of item kinds (mastering, light level).
        self.assertEqual({kind for kind in got}, {item['side_data_type'] for item in items})
        # Same values, compared through the worker's order-independent, precision-aware key.
        self.assertEqual(worker.hdr_key(got.values()), worker.hdr_key(items))
        # For MP4/MOV, AVFoundation must read back the identical bytes.
        if apple and Path(path).suffix in {'.mp4', '.mov'}:
            # Apple's reader must give exactly the bytes the project's box builder makes.
            self.assertEqual(apple_reads(path), expected_boxes(items))

    # Scenario: read the messages from the stream's own units for a plain clip, a clip whose details change,
    # and an H.264 clip. Failure means the stream reader miscounts distinct sets, so change detection breaks.
    def test_the_messages_of_a_track_are_read_from_its_units(self):
        # Plain clip: one mastering set and one light-level set.
        sets = worker.stream_hdr_sets(self.a, video_of(self.a))
        # One distinct mastering set and one distinct light-level set.
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (1, 1))
        # Changing clip: two distinct sets of each.
        sets = worker.stream_hdr_sets(self.changing, video_of(self.changing))
        # Two distinct sets of each, because the details change midway.
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (2, 2))
        # hdr_changes summarises how many different sets there are.
        self.assertEqual(worker.hdr_changes(sets), 2)
        # H.264 clip: one set of each.
        sets = worker.stream_hdr_sets(self.h264, video_of(self.h264))
        # One distinct mastering set and one distinct light-level set.
        self.assertEqual((len(sets['mastering']), len(sets['light'])), (1, 1))

    # Scenario: hand-built SEI units that need the parser's tricky rules (emulation prevention bytes, sizes
    # over 255, a size past the end). Failure means real streams with such bytes are misread or crash.
    def test_a_payload_with_emulation_prevention_and_long_sizes_is_read(self):
        # 00 00 03 01 holds the bytes 00 00 01; a size of 255 + 2 is 257 bytes long.
        # Unit: header 6, mastering type 137 (0x89) size 6 holding 00 00 03 01 5 6 7, light-level type 144 size 4,
        # then the 0x80 trailing-bits byte. The 03 is an emulation-prevention byte and must be removed.
        unit = bytes((6, 137, 6, 0, 0, 3, 1, 5, 6, 7, 144, 4, 3, 232, 1, 144, 0x80))
        # Expect the 03 removed from the mastering payload and the light-level payload intact (1000, 400).
        self.assertEqual(worker.sei_hdr_payloads(unit, 1),
                         [('mastering', bytes((0, 0, 1, 5, 6, 7))), ('light', bytes((3, 232, 1, 144)))])
        # Payload type 255+2 and size 255+2 (each coded as 0xFF then the remainder) with 257 filler bytes: an
        # unrelated message that must be skipped without error and report nothing.
        long = bytes((6, 255, 2, 255, 2)) + bytes(257) + bytes((0x80,))
        # The long unrelated message is skipped: no HDR payloads found.
        self.assertEqual(worker.sei_hdr_payloads(long, 1), [])
        # A two-byte NAL header (type 0x4e prefix SEI, H.265 style) with a mastering message of size 2.
        self.assertEqual(worker.sei_hdr_payloads(bytes((0x4e, 1, 137, 2, 9, 9, 0x80)), 2), [('mastering', bytes((9, 9)))])
        # A size that runs past the unit stops the read; it does not raise.
        self.assertEqual(worker.sei_hdr_payloads(bytes((6, 137, 200, 1, 2)), 1), [])

    # Scenario: copy an H.264 clip to each container. Failure means H.264 HDR10 details (found in a
    # different SEI layout from H.265) are lost, or the user is not told they were written.
    def test_h264_details_are_found_and_written_in_every_output(self):
        # Both HDR10 item kinds must have been found.
        self.assertEqual({item['side_data_type'] for item in self.items_h264}, set(worker.HDR_STREAM_ITEMS))
        # One pass per container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Separate report per container.
            with self.subTest(extension=extension):
                # Copy the H.264 clip to this container.
                output, text = self.remux(self.h264, extension)
                # The output states the same items (and Apple agrees for MP4/MOV).
                self.assert_written(output, self.items_h264)
                # The worker told the user.
                self.assertIn('Wrote the HDR10 details', text)

    # Scenario: join two clips with identical details. Failure means the join drops the details, loses
    # frames, or fails.
    def test_two_clips_with_the_same_details_join_to_every_output_with_them(self):
        # One pass per container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Join the two clips with equal details.
                output, text, failed = self.join([self.a, self.a2], extension)
                # No failure message allowed (text is shown if there is one).
                self.assertIsNone(failed, text)
                # Every frame of both clips is present.
                self.assertEqual(frames(output), 2 * frames(self.a))
                # The shared details are stated.
                self.assert_written(output, self.items)
                # The user must be told the details were written.
                self.assertIn('Wrote the HDR10 details', text)

    # Scenario: join two H.264 clips. Failure means H.264 joins lose their HDR10 details.
    def test_h264_clips_join_with_their_details(self):
        # MOV is not tried here, only MKV and MP4.
        for extension in ('.mkv', '.mp4'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Join the two H.264 clips.
                output, text, failed = self.join([self.h264, self.h264b], extension)
                # The join must not fail (the printed text is shown if it does).
                self.assertIsNone(failed, text)
                # The output states the H.264 clips' details.
                self.assert_written(output, self.items_h264)

    # Scenario: join two clips whose HDR10 details differ. Failure means one clip's details are stated for
    # the whole file (wrong brightness for the other clip) or the user is not told.
    def test_clips_with_different_details_write_none_and_say_so(self):
        # Before this fix an MP4 or MOV join wrote the first clip's details for the whole file.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Join clips whose details differ.
                output, text, failed = self.join([self.a, self.b], extension)
                # The join must not fail (the printed text is shown if it does).
                self.assertIsNone(failed, text)
                # All frames kept.
                self.assertEqual(frames(output), frames(self.a) + frames(self.b))
                # No HDR items stated by the container.
                self.assertEqual(held(output), {})
                # The user-facing explanation, exact wording pinned.
                self.assertIn('state different HDR10 details inside their video track 1, so none is written', text)
                # No claim that details were written.
                self.assertNotIn('Wrote the HDR10 details', text)
                # In MP4/MOV, Apple's reader must find no boxes at all.
                if extension != '.mkv':
                    # Apple's reader finds neither box.
                    self.assertEqual(apple_reads(output), ('none', 'none'))

    # Scenario: two MKVs that each state DIFFERENT details in their own tags. Failure means such a join is
    # started, though the container tags make the conflict explicit; same-tag clips must still join.
    def test_clips_whose_own_tags_differ_are_refused(self):
        # Private copies so tagging does not alter the shared clips.
        first, second = self.folder / 'tagged1.mkv', self.folder / 'tagged2.mkv'
        # Private copy of clip a, so tagging does not touch the shared clip.
        shutil.copy(self.a, first)
        # Private copy of clip b.
        shutil.copy(self.b, second)
        # Write each clip's own stream details into its container tags (mkvpropedit).
        worker.write_mkv_hdr(first, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        # Write clip b's details into its tags.
        worker.write_mkv_hdr(second, {1: worker.in_stream_hdr(self.b, video_of(self.b))}, lambda line: None)
        # One pass per container.
        for extension in ('.mkv', '.mp4'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Try to join the two clips whose tags differ.
                output, text, failed = self.join([first, second], extension)
                # The job must fail with this message.
                self.assertIn('state different HDR10 details.', failed or '')
                # And leave no output file behind.
                self.assertFalse(output.exists())
        # The same details in both tags join as before and keep them.
        # A third file identical to the first.
        twin = self.folder / 'tagged3.mkv'
        # Third file identical to the first.
        shutil.copy(first, twin)
        # Join two files with the same tagged details.
        output, text, failed = self.join([first, twin], '.mp4')
        # The join must not fail (the printed text is shown if it does).
        self.assertIsNone(failed, text)
        # The joined file carries the same details as its sources.
        self.assertEqual(worker.hdr_key(held(output).values()), worker.hdr_key(held(first).values()))

    # Scenario (#206): one clip states the details in its tags, the other only inside the video, and they
    # are equal. Failure means a harmless mix is refused or drops the details.
    def test_tagged_and_untagged_clips_with_the_same_details_join_206(self):
        # One clip states the details in its tags, the other only inside its video (what a plain copy leaves).
        tagged = self.folder / 'mixed-tagged.mkv'
        # Private copy of clip a, so tagging does not touch the shared clip.
        shutil.copy(self.a, tagged)
        # Add the tags to the copy.
        worker.write_mkv_hdr(tagged, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        # A plain remux to MP4 (which states the details in its boxes).
        remuxed = self.folder / 'mixed-remuxed.mp4'
        # Plain remux of clip a to MP4.
        worker.remux(self.a, remuxed, lambda line: None)
        # Three orderings: tagged first, tagged last, and an MP4 source.
        for clips, extension in (([tagged, self.a2], '.mkv'), ([self.a2, tagged], '.mkv'),
                                 ([remuxed, self.a2], '.mp4')):
            # names make the sub-test label readable.
            with self.subTest(clips=[clip.name for clip in clips], extension=extension):
                # Join this combination.
                output, text, failed = self.join(clips, extension)
                # The join must not fail (the printed text is shown if it does).
                self.assertIsNone(failed, text)
                # Both clips' frames are present.
                self.assertEqual(frames(output), 2 * frames(self.a))
                # Stated in the file's tags or inside its video, the details are the clips' own: whichever place holds them
                # holds exactly the clips' details (one place being right must not hide the other being wrong), and one does.
                in_tags = worker.hdr_key(held(output).values())
                # What the video itself says.
                in_video = worker.hdr_key(worker.in_stream_hdr(output, video_of(output)))
                # At least one place states them.
                self.assertTrue(in_tags or in_video)
                # Each place that states anything states the clips' own details.
                for stated in (in_tags, in_video):
                    # An empty place says nothing; a filled one must match.
                    if stated:
                        self.assertEqual(stated, worker.hdr_key(self.items))

    # Scenario (#206): a tagged clip and an untagged clip with different details. Failure means the join
    # begins (wasting time) before the conflict is noticed, or the check path misses it.
    def test_tagged_and_untagged_clips_with_different_details_are_refused_before_any_work_206(self):
        # Private copy of clip a that will carry its details in its tags.
        tagged = self.folder / 'mixed-tagged-b.mkv'
        # Private copy of clip a, so tagging does not touch the shared clip.
        shutil.copy(self.a, tagged)
        # Write clip a's details into its tags.
        worker.write_mkv_hdr(tagged, {1: worker.in_stream_hdr(self.a, video_of(self.a))}, lambda line: None)
        # Both the dry check and the real job must refuse.
        for function in (worker.run_join_check, worker.run_join_job):
            # build_join is replaced with a function that fails the test if it is ever called.
            with self.subTest(function=function.__name__), \
                    patch.object(worker, 'build_join', side_effect=AssertionError('the join was started')):
                # Output path that must stay absent.
                output = self.target('.mkv')
                # Run the check or the job.
                text, failed = self.run_job(function, {'sources': [str(tagged), str(self.b)],
                                                       'destination': str(output)})
                # Refused with the standard message.
                self.assertIn('state different HDR10 details.', failed or '', text)
                # And nothing written.
                self.assertFalse(output.exists())

    # Scenario: copy a single file whose details change halfway. Failure means one set is stated as the
    # whole file's, or the user is not told, or frames are lost.
    def test_details_that_change_during_a_file_are_not_written_as_its_own(self):
        # One pass per container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Copy the clip whose details change midway.
                output, text = self.remux(self.changing, extension)
                # No container-level details.
                self.assertEqual(held(output), {})
                # Exact explanation pinned.
                self.assertIn('inside video track 1 change during the file (2 different sets), so none is written',
                              text)
                # No frames lost.
                self.assertEqual(frames(output), frames(self.changing))

    # Scenario: join a clip whose details change with another clip. Failure means changing details are
    # stated anyway, or the message is missing.
    def test_a_join_of_a_clip_with_changing_details_says_so_and_writes_none(self):
        # One pass per container.
        for extension in ('.mkv', '.mp4'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Join the changing clip with another.
                output, text, failed = self.join([self.changing, self.a2], extension)
                # The join must not fail (the printed text is shown if it does).
                self.assertIsNone(failed, text)
                # No details are stated by the output.
                self.assertEqual(held(output), {})
                # The user is told why nothing was written.
                self.assertIn('change during the clip, so none is written', text)

    # Scenario: MKV join with mkvpropedit unavailable. Failure means the join fails or silently drops the
    # details without telling the user why.
    def test_without_mkvpropedit_an_mkv_join_says_the_details_are_not_written(self):
        # Real lookup function, kept to answer for every other tool.
        original = worker.mkv_tool_path
        # Pretend mkvpropedit is not installed (None), pass other names through.
        with patch.object(worker, 'mkv_tool_path',
                          side_effect=lambda name: None if name == 'mkvpropedit' else original(name)):
            # Join to MKV while mkvpropedit is hidden.
            output, text, failed = self.join([self.a, self.a2], '.mkv')
        # The join itself still succeeds.
        self.assertIsNone(failed, text)
        # The user is told why the details are missing.
        self.assertIn('MKVToolNix is not installed, so the HDR10 details found inside the video are not written', text)
        # And the container states nothing.
        self.assertEqual(held(output), {})

    # Scenario: join two ordinary SDR clips. Failure means the HDR10 code adds noise to files that have no HDR.
    def test_a_join_without_hdr_is_unchanged(self):
        # Two plain H.264 clips from the shared fixture helper.
        clip = media.make_clip(self.folder / 'sdr.mkv', media.H264, 0, seconds=2)
        # Second plain clip.
        other = media.make_clip(self.folder / 'sdr2.mkv', media.H264, 1, seconds=2)
        # Join the two plain clips to MP4.
        output, text, failed = self.join([clip, other], '.mp4')
        # The join must not fail (the printed text is shown if it does).
        self.assertIsNone(failed, text)
        # No HDR10 message of any kind appears in the output text.
        self.assertNotIn('HDR10', text)


# Allows running this file directly with python3.
if __name__ == '__main__':
    # Run every test in this file.
    unittest.main()
