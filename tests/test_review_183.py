# Reproduce and check the review findings of #183 (R13): joins across picture shapes, television recordings, the
# raw-packet sidecar. One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
# io.StringIO captures printed output.
import io
# json parses ffprobe and worker JSON.
import json
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds tools on PATH.
import shutil
# subprocess runs ffmpeg and ffprobe directly.
import subprocess
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives a scratch folder deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real objects for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that builds MPEG transport-stream (.ts) television recordings.
import broadcast_fixtures as fixtures
# Module under test: the plain-copy route and its notes.
import plain_copy
# Worker module under test.
import remux_helper as worker

# True when ffmpeg, ffprobe and mkvmerge are all on PATH; otherwise the class is skipped.
READY = bool(shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge'))


# Test helper. Runs ffmpeg quietly with the given arguments (converted to text); raises if it fails.
def ffmpeg(*arguments):
    # -v error shows errors only, -y overwrites, -nostdin stops it reading the keyboard; check=True raises on a bad exit.
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', *map(str, arguments)], check=True)


# Test helper. Makes a 2-second H.264 test clip with a 440 Hz sine tone, a given pixel shape (sar), audio options and size;
# returns the path.
def clip(path, sar, audio=('-c:a', 'aac'), size='720x576', extra=()):
    # Two synthetic inputs (test pattern at 25 fps, sine at 48 kHz); H.264 with 2 B-frames; setsar stamps the pixel shape;
    # +bitexact keeps the bytes the same from run to run.
    ffmpeg('-f', 'lavfi', '-i', f'testsrc=s={size}:r=25:d=2', '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000',
           '-c:v', 'libx264', '-bf', '2', '-vf', f'setsar={sar}', *audio, *extra, '-fflags', '+bitexact', path)
    # Give the path back.
    return path


# Protects the review findings of #183 (R13): joins across picture shapes, television recordings and the raw-packet
# sidecar. One test per finding. Skipped when the tools are missing.
@unittest.skipUnless(READY, 'FFmpeg and MKVToolNix are needed')
class ReviewTests(unittest.TestCase):
    # Runs once for the class.
    @classmethod
    # Creates the scratch folder.
    def setUpClass(cls):
        # Scratch folder owner.
        folder = tempfile.TemporaryDirectory()
        # Delete it afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Folder path.
        cls.folder = Path(folder.name)

    # Test helper. Runs a join (or another worker function) on sources into a named output, with the log and stdout stubbed.
    # Returns the printed text and the failure message (None when it succeeded).
    def job(self, sources, name, function=None, **more):
        # The job dictionary; **more adds extra options such as acceptDetailLoss.
        job = {'sources': [str(s) for s in sources], 'destination': str(self.folder / name), **more}
        # Output buffer and no failure yet.
        out, failed = io.StringIO(), None
        # Stub log, capture stdout and replace report_failure with a mock. Above the statement (backslash-continued with-line).
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            # A refused job exits with SystemExit.
            try:
                # Run the chosen function, the join by default.
                (function or worker.run_join_job)(job)
            # Refused.
            except SystemExit:
                # The reason given.
                failed = str(report.call_args.args[1])
        # Printed text and reason.
        return out.getvalue(), failed

    # Scenario: join two clips of different shapes with PCM, ALAC and FLAC sound into MP4 and MOV. Expectation: PCM joins
    # and has streams h264 + pcm_s16le; ALAC and FLAC are refused without mentioning a transport stream, leaving no output.
    # A failure means sound is mishandled or the reason is confusing. No staging folders may remain.
    def test_s1_sound_the_old_route_could_not_hold_is_joined_or_refused_in_plain_words(self):
        # B6: the ordinary join carries PCM across a change of shape; ALAC and FLAC are refused by its own sound
        # rules, with a reason that does not mention a transport stream, and nothing is saved.
        # Three sound types, with the source container each fits.
        for label, extension, audio in (('pcm', '.mov', ('-c:a', 'pcm_s16le')), ('alac', '.mov', ('-c:a', 'alac')),
                                        ('flac', '.mkv', ('-c:a', 'flac'))):
            # 4:3-shaped clip (16/15 pixels).
            first = clip(self.folder / f's1-{label}-43{extension}', '16/15', audio)
            # 16:9-shaped clip (64/45 pixels).
            second = clip(self.folder / f's1-{label}-169{extension}', '64/45', audio)
            # Both output formats.
            for output in ('.mp4', '.mov'):
                # Report each case separately.
                with self.subTest(sound=label, output=output):
                    # Output name.
                    name = f's1-{label}{output}'
                    # Run the join.
                    text, failed = self.job([first, second], name)
                    # PCM case: must succeed.
                    if label == 'pcm':
                        # No failure.
                        self.assertIsNone(failed, text)
                        # Ask ffprobe for the output's stream codecs and parse its JSON.
                        codecs = [s['codec_name'] for s in json.loads(subprocess.run(
                            ['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name', '-of', 'json',
                             str(self.folder / name)], capture_output=True, text=True).stdout)['streams']]
                        # Exactly video then PCM sound.
                        self.assertEqual(codecs, ['h264', 'pcm_s16le'])
                    # ALAC and FLAC cases: must be refused.
                    else:
                        # Refused, and the reason does not mention a transport stream.
                        self.assertTrue(failed and 'transport stream' not in failed, (failed, text))
                        # No output saved.
                        self.assertFalse((self.folder / name).exists())
        # No hidden working folders are left behind.
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.meedya')], [])

    # Scenario: join two AAC clips of different shapes into MP4. Expectation: succeeds, output has one video and one audio
    # stream. A failure means ordinary AAC joins broke.
    def test_s1_sound_a_transport_stream_holds_still_joins(self):
        # Two AAC clips, 4:3 and 16:9.
        first, second = (clip(self.folder / f's1-aac-{n}.mp4', sar) for n, sar in ((43, '16/15'), (169, '64/45')))
        # Run the join.
        text, failed = self.job([first, second], 's1-aac.mp4')
        # Success.
        self.assertIsNone(failed, text)
        # Probe the output's stream types.
        streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type',
                                             '-of', 'json', str(self.folder / 's1-aac.mp4')],
                                            capture_output=True, text=True).stdout)['streams']
        # Video then audio.
        self.assertEqual([s['codec_type'] for s in streams], ['video', 'audio'])

    # Scenario: join 1280x720 and 1920x1080 clips. Expectation: not treated as a shape-only change, no 'picture shapes kept'
    # message, and no output. A failure means different sizes are wrongly joined by the shape route.
    def test_s2_clips_of_another_size_are_not_joined_as_a_change_of_shape(self):
        # 720p clip.
        first = clip(self.folder / 's2-small.mp4', '1/1', size='1280x720')
        # 1080p clip.
        second = clip(self.folder / 's2-large.mp4', '1/1', size='1920x1080')
        # The difference is not only shape.
        self.assertIsNone(worker.shape_only_differences(worker.read_join_inputs([first, second])))
        # Run the join.
        text, failed = self.job([first, second], 's2-size.mp4')
        # The shape route was not used.
        self.assertNotIn('picture shapes kept', text)
        # No output.
        self.assertFalse((self.folder / 's2-size.mp4').exists())

    # Scenario: two clips with a 90 degree display rotation but different shapes. Expectation: not a shape-only change.
    # A failure means the turn would be dropped in the joined file.
    def test_s2_turned_clips_are_not_joined_across_shapes_with_their_turn_dropped(self):
        # Collects rotated clips.
        turned = []
        # Two shapes.
        for sar in ('16/15', '64/45'):
            # Unrotated clip.
            plain = clip(self.folder / f's2-plain-{sar[:2]}.mov', sar)
            # Rotated copy path.
            path = self.folder / f's2-turned-{sar[:2]}.mov'
            # Stream-copy with a 90 degree display-rotation flag (metadata only, no re-encoding).
            ffmpeg('-display_rotation:v:0', '90', '-i', plain, '-c', 'copy', '-fflags', '+bitexact', path)
            # Keep it.
            turned.append(path)
        # Not a shape-only difference.
        self.assertIsNone(worker.shape_only_differences(worker.read_join_inputs(turned)))
        # Run the join.
        text, failed = self.job(turned, 's2-turned.mov')
        # The shape route was not used.
        self.assertNotIn('picture shapes kept', text)

    # Scenario: two clips differing only in pixel shape. Expectation: shape_only_differences is truthy. A failure means
    # the shape route is never taken when it should be.
    def test_s2_a_change_of_aspect_alone_is_still_the_shape_route(self):
        # Two clips.
        first, second = (clip(self.folder / f's2-same-{n}.mp4', sar) for n, sar in ((43, '16/15'), (169, '64/45')))
        # Only shape differs.
        self.assertTrue(worker.shape_only_differences(worker.read_join_inputs([first, second])))

    # Scenario: two clips with different titles and shapes. Expectation: the join is refused saying recording details would not
    # be kept; with acceptDetailLoss it works; the join check gives notices. A failure means silent loss of the second
    # clip's details.
    def test_s2_details_of_a_later_clip_that_differ_need_approval_across_shapes(self):
        # The ordinary join keeps the first clip's recording details; a later clip's different ones are lost, so the
        # join asks first (as it does for clips of one shape).
        # Collects clips.
        clips = []
        # Two clips with their shape, number and title.
        for sar, number, title in (('16/15', 43, 'Holiday'), ('64/45', 169, 'Garden')):
            # Untitled clip.
            plain = clip(self.folder / f's2d-{number}-plain.mov', sar)
            # Titled copy path.
            path = self.folder / f's2d-{number}.mov'
            # Copy it adding a title, a creation time and QuickTime metadata tags.
            ffmpeg('-i', plain, '-c', 'copy', '-metadata', f'title={title}',
                   '-metadata', 'creation_time=2026-05-06T10:00:00Z', '-movflags', 'use_metadata_tags',
                   '-fflags', '+bitexact', path)
            # Keep it.
            clips.append(path)
        # Join without approval.
        text, failed = self.job(clips, 's2d-refused.mov')
        # Refused with the right words.
        self.assertTrue(failed and 'recording details would not be kept' in failed, (failed, text))
        # Nothing saved.
        self.assertFalse((self.folder / 's2d-refused.mov').exists())
        # Join with the loss approved.
        text, failed = self.job(clips, 's2d-approved.mov', acceptDetailLoss=True)
        # It works.
        self.assertIsNone(failed, text)
        # Run only the check.
        text, failed = self.job(clips, 's2d-x.mov', function=worker.run_join_check)
        # Find the check's JSON line.
        line = next(line for line in text.splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Notices are present.
        self.assertTrue(json.loads(line.split('=', 1)[1])['notices'])

    # Scenario: a transport stream whose picture shape changes mid-way is joined with a steady one into MP4 and MOV.
    # Expectation: refused with 'changes its picture shape partway'; the check alone passes for two steady files and fails
    # for the changing one. A failure means a changing recording is flattened into one shape.
    def test_s3_a_recording_that_changes_shape_is_not_joined_into_mp4_or_mov_in_one_shape(self):
        # Path for the changing recording.
        changing = self.folder / 's3-changing.ts'
        # Build a recording that changes shape.
        fixtures.make_continuous(changing, seconds=2)
        # Path for a steady recording.
        steady = self.folder / 's3-steady.ts'
        # Build a 4:3 recording.
        fixtures.make_recording(steady, seconds=2, aspect='4:3')
        # Both output formats.
        for extension in ('.mp4', '.mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Run the join.
                text, failed = self.job([changing, steady], f's3-joined{extension}')
                # Refused as expected.
                self.assertTrue(failed and 'changes its picture shape partway' in failed, (failed, text))
                # Nothing saved.
                self.assertFalse((self.folder / f's3-joined{extension}').exists())
        # A second steady recording.
        other = self.folder / 's3-other.ts'
        # Build it with a different tone.
        fixtures.make_recording(other, seconds=2, aspect='4:3', frequency=300)
        # Join check only for two steady recordings.
        text, failed = self.job([steady, other], 's3-checked.mp4', function=worker.run_join_check)
        # No refusal.
        self.assertIsNone(failed, text)
        # Join check with the changing recording.
        text, failed = self.job([changing, steady], 's3-checked-changing.mov', function=worker.run_join_check)
        # Refused.
        self.assertTrue(failed and 'changes its picture shape partway' in failed, (failed, text))

    # Test helper. Builds a 3-second recording with subtitles, optionally inserts a stray zero byte before packet `stray_at`
    # (188-byte transport packets) and/or junk bytes `lead` at the start. Returns the damaged file path.
    def damaged_recording(self, name, lead=b'', stray_at=None):
        # Build the clean file.
        fixtures.make_recording_with_subtitles(self.folder / f'{name}-clean.ts', seconds=3)
        # Read its bytes.
        data = (self.folder / f'{name}-clean.ts').read_bytes()
        # Only when asked.
        if stray_at is not None:
            # Insert one stray byte at a packet boundary, which shifts every later packet.
            data = data[:188 * stray_at] + b'\x00' + data[188 * stray_at:]
        # Write the damaged file.
        (self.folder / f'{name}.ts').write_bytes(lead + data)
        # Give the path.
        return self.folder / f'{name}.ts'

    # Scenario: a recording has one stray byte at packet 30. Expectation: the reader skips exactly 1 byte and still finds the same
    # packet ids as the clean file; the plain copy raises telling the user not to delete the original; the data sidecar
    # keeps every packet id count; the log says some data 'did not fit'. A failure means damage loses data silently.
    def test_s4_the_sidecar_finds_its_place_again_after_a_stray_byte(self):
        # Clean recording path.
        clean = self.folder / 's4-clean.ts'
        # Build it.
        fixtures.make_recording_with_subtitles(clean, seconds=3)
        # The stray-byte copy.
        broken = self.damaged_recording('s4-stray', stray_at=30)
        # A one-element list the reader updates with the count of skipped bytes.
        skipped = [0]
        # Packet ids read from the broken file.
        found = [pid for pid, _, _ in worker.raw_packets(broken, skipped)]
        # One byte skipped.
        self.assertEqual(skipped[0], 1)
        # Same ids as the clean file.
        self.assertEqual(found, [pid for pid, _, _ in worker.raw_packets(clean)])
        # The copy says so and does not let the original go to the Trash.
        # Collects log lines.
        log = []
        # The copy must stop with an error.
        with self.assertRaises(RuntimeError) as caught:
            # Run the plain copy.
            worker.copy_plain(broken, self.folder / 's4-stray.mkv', log.append)
        # The user is told to keep the original.
        self.assertIn('Do not delete the original', str(caught.exception))
        # The data sidecar file.
        side = self.folder / 's4-stray - data.ts'
        # Packet ids in the sidecar.
        kept = [pid for pid, _, _ in worker.raw_packets(side)]
        # Packet ids in the clean file.
        every = [pid for pid, _, _ in worker.raw_packets(clean)]
        # The sidecar holds some real ids besides 0.
        self.assertTrue(set(kept) - {0})
        # Check each id.
        for pid in set(kept):
            # Same count as clean (hex shown on failure).
            self.assertEqual(kept.count(pid), every.count(pid), hex(pid))
        # The log says so.
        self.assertTrue(any('did not fit' in line for line in log), log)

    # Scenario: 28 junk bytes sit before the recording. Expectation: 28 bytes skipped; the plain copy raises 'did not fit' without
    # 'not laid out', yet the output exists. A failure means leading junk is mishandled.
    def test_s4_a_recording_that_starts_with_junk_bytes_is_copied(self):
        # Junk-prefixed recording.
        junk = self.damaged_recording('s4-junk', lead=b'JUNK' * 7)
        # Skip counter.
        skipped = [0]
        # Read all packets so the counter fills.
        list(worker.raw_packets(junk, skipped))
        # 28 bytes skipped.
        self.assertEqual(skipped[0], 28)
        # Log lines.
        log = []
        # Expected error.
        with self.assertRaises(RuntimeError) as caught:
            # Run it.
            worker.copy_plain(junk, self.folder / 's4-junk.mp4', log.append)
        # Right reason.
        self.assertIn('did not fit', str(caught.exception))
        # Wrong reason absent.
        self.assertNotIn('not laid out', str(caught.exception))
        # The copy was still written.
        self.assertTrue((self.folder / 's4-junk.mp4').exists())

    # Scenario: format the note for a 5.0(side) layout. Expectation: it says five-channel, never 'six'. A failure means wrong
    # channel count shown.
    def test_minor_the_side_speaker_note_does_not_say_six_channels_for_five(self):
        # Build the note.
        note = plain_copy.LABEL_NOTE.format(number=1, layout='5.0(side)', usual=plain_copy.USUAL_LAYOUTS['5.0(side)'])
        # No 'six'.
        self.assertNotIn('six', note)
        # Right count.
        self.assertIn('five-channel', note)

    # Scenario: two fake mkvmerge scripts report v95.0 and v103.0. Expectation: choose_mkv_tool returns the 103.0 one,
    # kind 'installed', version (103, 0). A failure means a string-sorted or first-found version wins (95 sorts after 103 as text).
    def test_minor_the_newest_installed_copy_is_used_not_the_first_folder_with_one(self):
        # Collects folder paths.
        folders = []
        # Old and new.
        for name, version in (('old', '95.0'), ('new', '103.0')):
            # A tools folder.
            folder = self.folder / f'tools-{name}'
            # Create it.
            folder.mkdir()
            # Fake mkvmerge path.
            program = folder / 'mkvmerge'
            # A shell script that prints a version line.
            program.write_text(f'#!/bin/sh\necho "mkvmerge v{version} (\'fake\') 64-bit"\n')
            # Make it executable.
            program.chmod(0o755)
            # Record it.
            folders.append(str(folder))
        # Forget any cached version.
        worker.mkv_tool_version.cache_clear()
        # Point the search at the fake folders and say nothing is bundled (backslash-continued with-line).
        with patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', tuple(folders)), \
                patch.object(worker, 'bundled_mkv_directory', return_value=self.folder / 'nothing-bundled'):
            # Choose the tool.
            path, kind, version = worker.choose_mkv_tool('mkvmerge')
        # The newest one in the 'new' folder.
        self.assertEqual((Path(path).parent.name, kind, version), ('tools-new', 'installed', (103, 0)))
        # Clear the cache again for other tests.
        worker.mkv_tool_version.cache_clear()

    # Scenario: both clips have a subtitle cue after the used part. Expectation: the MKV join works; the MP4 join is refused
    # with 'has no cues in what is being saved', not a raw EBML error, and no file. A failure means a confusing error or a
    # bad file.
    def test_175_a_join_with_no_subtitle_cue_in_any_section_is_refused_clearly_for_mp4_and_works_for_mkv(self):
        # Local imports for this test only.
        import media_fixtures as media
        # Shared join helper.
        from test_exact_sections import sections_joined
        # Two clips each with one late cue.
        clips = [media.add_text(media.make_clip(self.folder / f'cue{n}.mp4', media.H264, n, seconds=3),
                                self.folder / f'cue{n}.mkv', cues=[(2500, 2900, 'late')]) for n in range(2)]
        # Use only the first 1 s of each (None start, end '1').
        trims = [(clips[0], None, '1'), (clips[1], None, '1')]
        # MKV join succeeds.
        sections_joined(trims, self.folder / 'cue-joined.mkv', times=True)
        # MP4 join must be refused.
        with self.assertRaises(AssertionError) as caught:
            # Try it.
            sections_joined(trims, self.folder / 'cue-joined.mp4', times=True)
        # Clear reason.
        self.assertIn('has no cues in what is being saved', str(caught.exception))
        # No raw parser jargon.
        self.assertNotIn('EBML', str(caught.exception))
        # No output.
        self.assertFalse((self.folder / 'cue-joined.mp4').exists())


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
