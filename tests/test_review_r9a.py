# Fixes of the final review R9 part A: option injection into osascript, the shared .plexmatch, quotes in the FFmpeg
# concat list, '@' in mkvpropedit values, the qpfile path, old staging folders, backslashes in caption paths.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No window is shown and nothing is launched. HOME and TMPDIR must be scratch folders."""
# Fraction holds exact times such as 7/10 without rounding.
from fractions import Fraction
# json reads and writes the small files used by the tests.
import json
# Path builds file paths portably.
from pathlib import Path
# shutil copies files, removes scratch folders and finds tools on PATH.
import shutil
# subprocess runs mkvpropedit and mkvmerge directly.
import subprocess
# sys.path is edited below so project modules can be imported.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the standard test framework.
import unittest
# mock.patch swaps real objects for stand-ins.
from unittest import mock

# The repository root (parent of tests/).
ROOT = Path(__file__).resolve().parents[1]
# Put the project's src folder first on the import path.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test: converts caption files into tracks.
import caption_tracks
# Module under test: embedded broadcast captions.
import embedded_captions
# Module under test: library publishing, .plexmatch and metadata.
import library_metadata as library
# Worker module under test.
import remux_helper as worker


# Skipped when macOS's osascript is missing.
@unittest.skipUnless(Path('/usr/bin/osascript').exists(), 'needs osascript')
# Protects review R9 part A: values passed to osascript (the AppleScript runner) as arguments must arrive exactly as given,
# so a file name starting with '-e' or '@' can never be taken as an option or run as code.
class OsascriptValuesTests(unittest.TestCase):
    # Scenario: send six hostile strings (an -e option that would touch a marker file, '-', '-x', '@file', quotes, a newline)
    # through worker.dialog to a script that just returns its first argument. Expectation: the answer equals the input and the
    # marker file never appears. A failure means option or command injection is possible.
    def test_values_that_look_like_options_arrive_unchanged(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as home:
            # A file the hostile text would create if it ran as a command.
            marker = Path(home, 'pwned-r9a')
            # The hostile values.
            hostile = [f'-eproperty p : (do shell script "touch {marker}") --x.mkv', '-', '-x', '@file',
                       "it's \"quoted\"", 'line one\nline two']
            # Try each.
            for value in hostile:
                # Report each separately.
                with self.subTest(value=value):
                    # No window: the script only returns the first value it was given.
                    # The #433 guard refuses dialogs under unittest; the explicit test-only switch lets this no-window script run,
                    # and a run token stands in for the app starting the run.
                    # Switch on the test-only allowance and a run token (see the notes above); backslash-continued with-line.
                    with mock.patch.object(worker, 'ALLOW_TEST_OSASCRIPT', True), \
                            mock.patch.object(worker, 'RUN_TOKEN', 'test-token'):
                        # Run the script that returns argument 1.
                        answer = worker.dialog('return item 1 of argv', value, 'second')
                    # Unchanged.
                    self.assertEqual(answer, value)
            # Nothing ran.
            self.assertFalse(marker.exists())


# Protects review R9 part A: several episodes of one show share one .plexmatch file (Plex's hints file). The file must stay
# readable (no backslashes), keep hand-written lines and CRLF line endings, and must not be overwritten when it belongs to
# another show.
class SharedPlexMatchTests(unittest.TestCase):
    # Test helper. Stages one episode with a .plexmatch hint and an empty manifest and publishes it into `out` with
    # library.publish_flat_package. Returns the path of the shared .plexmatch.
    def publish(self, out, episode, existing=None, show='Show'):
        # Working folder beside the output.
        work = Path(tempfile.mkdtemp(dir=out.parent))
        # Staging folder.
        stage = work / 'stage'
        # Create it.
        stage.mkdir()
        # Episode file name like 'Show S01E01.mkv'.
        name = f'{show} S01E{episode:02d}.mkv'
        # A tiny stand-in file.
        (stage / name).write_bytes(b'x')
        # The episode description.
        record = {'type': 'episode', 'show': show, 'season': 1, 'episode': episode}
        # Plex hint text for this episode.
        (stage / '.plexmatch').write_text(library.plex_hint(record, name))
        # Empty manifest: no artwork, no NFO aliases.
        (stage / 'manifest.json').write_text(json.dumps({'artwork': [], 'nfo_aliases': []}))
        # Publish the staged package into the output folder.
        library.publish_flat_package(stage, out, name)
        # Remove the working folder.
        shutil.rmtree(work)
        # Where the shared file lives.
        return out / '.plexmatch'

    # Runs before each test: makes an empty show folder.
    def setUp(self):
        # Scratch folder.
        self.base = Path(tempfile.mkdtemp())
        # Delete it afterwards.
        self.addCleanup(shutil.rmtree, self.base)
        # Show folder.
        self.out = self.base / 'show'
        # Create it.
        self.out.mkdir()

    # Scenario: publish episode 1 then episode 2. Expectation: one file with title, season and both ep lines, with no
    # backslash bytes. A failure means the second episode overwrites the first or paths leak in.
    def test_first_then_second_episode_share_one_readable_file(self):
        # First episode.
        self.publish(self.out, 1)
        # Second episode, whose result is checked.
        match = self.publish(self.out, 2)
        # Exact expected content.
        self.assertEqual(match.read_text().splitlines(),
                         ['title: Show', 'season: 1', 'ep: 1: Show S01E01.mkv', 'ep: 2: Show S01E02.mkv'])
        # No backslashes.
        self.assertNotIn(b'\\', match.read_bytes())

    # Scenario: a hand-made .plexmatch with CRLF endings, a comment and a year, then publish episode 2. Expectation: every
    # original byte is kept and the new ep line (CRLF) is added after it. A failure means the user's own notes are lost.
    def test_hand_written_file_keeps_every_line_and_gains_the_episode(self):
        # The hand-written file bytes.
        original = b'title: Show\r\nseason: 1\r\n# my own note\r\nyear: 1999\r\nep: 1: Show S01E01.mkv\r\n'
        # Put it in the folder.
        (self.out / '.plexmatch').write_bytes(original)
        # Publish episode 2.
        match = self.publish(self.out, 2)
        # The resulting bytes.
        data = match.read_bytes()
        # Nothing of the original changed.
        self.assertTrue(data.startswith(original))
        # The new episode line was appended.
        self.assertIn(b'ep: 2: Show S01E02.mkv\r\n', data)

    # Scenario: an existing .plexmatch is for a different show. Expectation: it is left unchanged, and no prefixed hint file is made,
    # because Plex reads only the exact name (D-616). A failure means another show's hints are damaged.
    def test_mismatched_header_leaves_existing_file_alone(self):
        # Another show's file.
        original = b'title: Other Show\nseason: 4\nep: 1: Other.mkv\n'
        # Put it in place.
        (self.out / '.plexmatch').write_bytes(original)
        # Publish an episode of 'Show'.
        self.publish(self.out, 2)
        # The old file is untouched.
        self.assertEqual((self.out / '.plexmatch').read_bytes(), original)
        # No hint under another name.
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.endswith('.plexmatch')], ['.plexmatch'])


# Helper that finds FFmpeg and builds generated clips (imported here because later classes need it).
import media_fixtures as media
# patch, the short form of mock.patch.
from unittest.mock import patch


# Skipped without FFmpeg and x264.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
# Protects review R9 part A: a source file name with a quote and a backslash (the FFmpeg concat list uses quoting) must
# still join, so the list entries are written safely.
class SplicedPartNamesTests(unittest.TestCase):
    # Scenario: two generated parts named after a source like "Gardeners' World \\ Special.ts" are spliced with
    # copy_spliced_shapes while copy_plain is replaced by a recorder. Expectation: the staged file has packets and its name
    # ends '-continuous.ts'. A failure means such file names break the FFmpeg join list.
    def test_quote_and_backslash_in_the_source_name_still_join(self):
        # Scratch folder.
        base = Path(tempfile.mkdtemp())
        # Delete afterwards.
        self.addCleanup(shutil.rmtree, base)
        # Work folder.
        folder = base / 'work'
        # Create it.
        folder.mkdir()
        # Source path with the awkward name.
        source = base / "Gardeners' World \\ Special.ts"
        # Collects the parts.
        parts = []
        # Two parts.
        for number in (1, 2):
            # A 1-second picture-only part named like the source.
            clip = media.make_clip(folder / f'{source.stem}-part{number:02d}.ts', number=number, seconds=1, sound=False)
            # Keep it.
            parts.append(clip)
        # Records what the stand-in saw.
        seen = {}

        # Stand-in for copy_plain: records the packet counts and name of the staged file instead of copying.
        def keep(staged, destination, *args, **kwargs):
            # Count packets in the staged file.
            seen['packets'] = worker.packet_counts(staged)
            # Remember its name.
            seen['staged'] = staged.name

        # Use the stand-in and skip the data sidecar.
        with patch.object(worker, 'copy_plain', keep), patch.object(worker, 'publish_data_sidecar', lambda side: ''):
            # Run the splice.
            worker.copy_spliced_shapes(source, base / 'out.mkv', lambda text: None, parts, folder, None)
        # The staged file contained packets.
        self.assertTrue(seen['packets'])
        # The staged file has the expected name.
        self.assertTrue(seen['staged'].endswith('-continuous.ts'))


# Module under test: puts attachments back after an edit.
import matroska_keep
# Path of mkvpropedit or None.
MKVPROPEDIT = shutil.which('mkvpropedit')
# Path of mkvmerge or None.
MKVMERGE = shutil.which('mkvmerge')


# Skipped without the tools.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVPROPEDIT and MKVMERGE, 'needs MKVToolNix')
# Protects review R9 part A: values for mkvpropedit that start with '@' or '-' (options and response files for the tool)
# must be kept literally when attachments are restored.
class AttachmentValuesTests(unittest.TestCase):
    # Scenario: add an attachment named '@evil.txt' with description '-@note' to an MKV, then restore attachments onto a copy.
    # Expectation: the copy has exactly that name, description and type. A failure means a name starting with @ is read as
    # a file of options.
    def test_attachment_values_starting_with_at_or_dash_are_kept_literally(self):
        # Scratch folder.
        base = Path(tempfile.mkdtemp())
        # Delete afterwards.
        self.addCleanup(shutil.rmtree, base)
        # Source and target MKV paths.
        source, written = base / 'source.mkv', base / 'written.mkv'
        # Make a 1-second silent clip.
        media.make_clip(source, seconds=1, sound=False)
        # The target starts as a copy.
        shutil.copy(source, written)
        # The attachment data file.
        data = base / 'data.bin'
        # Five bytes.
        data.write_bytes(b'hello')
        # A JSON options file for mkvpropedit (its @file form avoids shell quoting).
        options = base / 'o.json'
        # Attachment name, type, description and file.
        options.write_text(json.dumps(['--attachment-name', '@evil.txt', '--attachment-mime-type', 'text/plain',
                                       '--attachment-description', '-@note', '--add-attachment', str(data)]))
        # Apply the options to the source, adding the attachment.
        subprocess.run([MKVPROPEDIT, str(source), f'@{options}'], check=True, capture_output=True)
        # Scratch folder.
        scratch = base / 'scratch'
        # Create it.
        scratch.mkdir()
        # Call the private restore function with a command runner that returns stdout.
        matroska_keep._restore_attachments(
            source, written, MKVPROPEDIT, scratch,
            lambda *command: subprocess.run(command, check=True, capture_output=True, text=True).stdout)
        # Read the written file's attachments through mkvmerge -J (JSON).
        found = json.loads(subprocess.run([MKVMERGE, '-J', str(written)], check=True, capture_output=True,
                                          text=True).stdout)['attachments']
        # Name, description and type survive literally.
        self.assertEqual([(a['file_name'], a['description'], a['content_type']) for a in found],
                         [('@evil.txt', '-@note', 'text/plain')])


# Reuse the lossless-run helpers.
import test_lossless


# Skipped without FFmpeg with x265.
@unittest.skipUnless(test_lossless.X265 and test_lossless.FFPROBE, 'needs FFmpeg with x265')
# Protects review R9 part A: a working-folder or file name with a colon, quote and backslash must still encode without loss,
# because the encoder's qpfile path (a list of forced frame types) is written into an option string.
class QpfilePathTests(unittest.TestCase):
    # Borrows the lossless run helpers; only the name of the working folder differs.
    # Borrow three helpers from the lossless tests: make a source, run an encode, read frames.
    source, encode, frames = (test_lossless.RunTests.source, test_lossless.RunTests.encode,
                              test_lossless.RunTests.frames)

    # Scenario: encode from frame 33 of a clip named "it's: a \\ clip.mkv". Expectation: the recompressed frames equal the
    # source's, and are not empty. A failure means such names break the encoder options.
    def test_a_folder_with_a_colon_quote_and_backslash_still_encodes_without_loss(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Make the awkward-named source.
            source = self.source(folder, "it's: a \\ clip.mkv")
            # Plan and run the encode.
            plan, run = self.encode(folder, source, 33)
            # The frames that should be reproduced.
            expected = self.frames(source)[32:32 + len(plan['recompress'])]
            # They match.
            self.assertEqual(self.frames(run), expected)
            # The comparison was not empty.
            self.assertGreater(len(expected), 0)


# Protects review R9 part A: old working folders (.meedya-job-*) from interrupted jobs are reported by name but never deleted,
# because they may hold the only verified copy.
class OldJobFolderTests(unittest.TestCase):
    # Scenario: three folders each holding a verified.mkv: an old .meedya-job one (25 hours), a new one and an old unrelated
    # .keepme. Expectation: only the old job folder is reported with the exact message and every folder keeps its file.
    # A failure means data is deleted or unrelated folders are reported.
    def test_old_working_folders_are_named_and_never_deleted(self):
        # os.utime sets the folder times.
        import os
        # time.time gives now.
        import time
        # Scratch parent folder.
        with tempfile.TemporaryDirectory() as parent:
            # Three folder paths.
            old, new, other = (Path(parent, name) for name in ('.meedya-job-old1', '.meedya-job-new1', '.keepme'))
            # Create each.
            for folder in (old, new, other):
                # Make the folder.
                folder.mkdir()
                # Put a file in it.
                Path(folder, 'verified.mkv').write_bytes(b'x')
            # 25 hours ago, in seconds.
            then = time.time() - 25 * 3600
            # Make the old job folder look old.
            os.utime(old, (then, then))
            # Make the unrelated folder old too.
            os.utime(other, (then, then))
            # Collects messages.
            lines = []
            # Ask the worker to report old job folders.
            found = worker.report_old_job_folders(parent, lines.append)
            # Only the old job folder.
            self.assertEqual(found, [str(old)])
            # The exact message.
            self.assertEqual(lines, [f'Found an old working folder from an interrupted job: {old}. It may hold a '
                                     'verified copy; delete it yourself when you are sure.'])
            # Nothing was deleted.
            self.assertTrue(all(Path(folder, 'verified.mkv').exists() for folder in (old, new, other)))

    # Scenario: read remux_helper.py as text. Expectation: the old-folder report call comes before the job makes its own
    # staging folder. A failure means a code move put the report after the new folder is created. Pins source text.
    def test_the_job_checks_before_it_makes_its_own_folder(self):
        # The worker's source.
        text = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        # Position of the report call is earlier than the staging call.
        self.assertLess(text.index('report_old_job_folders(destination.parent, progress)'),
                        text.index("job_control.staging('.meedya-job-', destination.parent)"))


# Protects review R9 part A: a caption file name with a backslash gets a plain message before any tool is started.
class CaptionBackslashTests(unittest.TestCase):
    # The exact message shown to the user.
    MESSAGE = 'A file name with a backslash cannot be used for caption conversion.'

    # Scenario: call both caption encoders with a backslash in the file name while subprocess.run is rigged to fail the test if
    # it is called. Expectation: ValueError with the plain message, no tool run. A failure means a tool is run on a name it
    # cannot handle.
    def test_a_backslash_in_a_caption_path_gets_the_plain_message_before_any_tool_runs(self):
        # Local import for the frame rate.
        from fractions import Fraction
        # Local import of patch.
        from unittest.mock import patch
        # Any subprocess call fails the test.
        with patch('subprocess.run', side_effect=AssertionError('no tool may run')):
            # First encoder must refuse.
            with self.assertRaises(ValueError) as error:
                # SubRip caption encoding with a bad name.
                caption_tracks.encode_srt('/nonexistent', Path('a\\b.srt'), Path('/tmp'), Fraction(25))
            # Exact message.
            self.assertEqual(str(error.exception), self.MESSAGE)
            # Second encoder must refuse.
            with self.assertRaises(ValueError) as error:
                # Embedded caption encoding with a bad name.
                embedded_captions.encode('/nonexistent', Path('v.mkv'), [Path('c\\d.srt')], Path('o.mkv'),
                                         Path('r.bin'), 'h264', Fraction(25), (708,), b'')
            # Exact message.
            self.assertEqual(str(error.exception), self.MESSAGE)


# Protects review R9 part A: both spellings of one language (for example fra and fre) give the same join signature, but
# different languages do not.
class JoinLanguageTests(unittest.TestCase):
    # Scenario: pairs fra/fre, deu/ger, nld/dut, zho/chi, then eng against fre. Expectation: pairs equal, eng and fre differ.
    # A failure means joins mis-match tracks or merge different languages.
    def test_both_spellings_of_one_language_make_the_same_signature(self):
        # Each pair.
        for first, second in (('fra', 'fre'), ('deu', 'ger'), ('nld', 'dut'), ('zho', 'chi')):
            # Two fake audio tracks tagged with the two codes.
            tracks = [{'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                      for code in (first, second)]
            # Report each separately.
            with self.subTest(first=first):
                # Equal signatures.
                self.assertEqual(worker.join_track_signature(tracks[0]), worker.join_track_signature(tracks[1]))
        # Two tracks of different languages.
        english, french = ({'codec_type': 'audio', 'codec_name': 'aac', 'channels': 2, 'tags': {'language': code}}
                           for code in ('eng', 'fre'))
        # Different signatures.
        self.assertNotEqual(worker.join_track_signature(english), worker.join_track_signature(french))


# Skipped without the tools.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264') and MKVMERGE, 'needs FFmpeg and MKVToolNix')
# Protects review R9 part A: FLAC sound repacked by mkvmerge (larger blocks, different timestamps) must still be seen as
# continuous, while a real hole is still refused.
class FlacContinuityTests(unittest.TestCase):
    # Makes a scratch folder.
    def setUp(self):
        # Folder.
        self.base = Path(tempfile.mkdtemp())
        # Delete afterwards.
        self.addCleanup(shutil.rmtree, self.base)

    # Test helper. Returns the first audio stream of a file from ffprobe.
    def audio_stream(self, path):
        return next(s for s in worker.probe(path)['streams'] if s['codec_type'] == 'audio')

    # Scenario: make a 4-second MKV with FLAC from FFmpeg, then repack with mkvmerge; check both. Expectation: both report more
    # than 3.9 seconds contiguous. A failure means good files are refused as having holes.
    def test_flac_blocks_packed_by_mkvtoolnix_are_continuous(self):
        # FFmpeg-made file.
        written = self.base / 'ff.mkv'
        # mkvmerge-made file.
        packed = self.base / 'mm.mkv'
        # Generate video and a stereo 440 Hz tone, with FLAC sound.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4', '-f', 'lavfi',
                  '-i', 'aevalsrc=0.3*sin(2*PI*440*t):s=48000:d=4:c=stereo', '-c:v', 'libx264', '-c:a', 'flac', written)
        # Repack with mkvmerge.
        subprocess.run([MKVMERGE, '-q', '-o', str(packed), str(written)], check=True, capture_output=True)
        # Both files.
        for path in (written, packed):
            # Report each separately.
            with self.subTest(path=path.name):
                # Duration covered must be at least 3.9 s.
                self.assertGreater(worker.verify_contiguous_audio(path, self.audio_stream(path)), 3.9)

    # Scenario: FLAC sound whose timestamps jump by 4800 ticks after sample 100000. Expectation: ValueError. A failure means
    # a real gap passes unnoticed.
    def test_a_real_hole_in_the_audio_is_still_refused(self):
        # Output path.
        gap = self.base / 'gap.mka'
        # Generate a tone and use asetpts to add the jump (the backslash-commas are FFmpeg escapes).
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                  'aevalsrc=0.3*sin(2*PI*440*t):s=48000:d=4:c=stereo', '-af',
                  'asetpts=if(gte(N\\,100000)\\,PTS+4800\\,PTS)', '-c:a', 'flac', gap)
        # Refusal expected.
        with self.assertRaises(ValueError):
            # Check the file.
            worker.verify_contiguous_audio(gap, self.audio_stream(gap))


# x265 options for an HDR10 test clip: open GOP, 24-frame key spacing, 4 B-frames, BT.2020 colour with PQ transfer
# (smpte2084), mastering-display values and light levels.
X265_HDR = ('open-gop=1:keyint=24:min-keyint=24:bframes=4:hdr10=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:'
            'colormatrix=bt2020nc:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):'
            'max-cll=1000,400:log-level=error')


# Skipped without x265.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx265'), 'needs FFmpeg with x265')
# Protects review R9 part A: an MKV whose wrapper does not state its colour transfer must still save to MP4 with the
# correct transfer (smpte2084), and verify_metadata must still catch a wrong value.
class UnstatedColourTests(unittest.TestCase):
    # Scenario: encode HDR10 video, copy it to MP4 and compare probes. Expectation: source transfer is unstated (or, on
    # FFmpeg 9.1, read from picture data), output says smpte2084, verification passes after equalising unrelated tags, and
    # changing the value to bt709 fails with 'color transfer'. A failure means colour is lost or wrong silently.
    def test_an_mkv_that_does_not_state_its_colour_saves_as_mp4(self):
        # Scratch folder.
        base = Path(tempfile.mkdtemp())
        # Delete afterwards.
        self.addCleanup(shutil.rmtree, base)
        # Source MKV and output MP4.
        source, output = base / 'hdr.mkv', base / 'hdr.mp4'
        # Encode a 2-second 10-bit HDR test clip.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=25:duration=2',
                  '-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-x265-params', X265_HDR, '-color_primaries', 'bt2020',
                  '-color_trc', 'smpte2084', '-colorspace', 'bt2020nc', source)
        # Stream-copy it into MP4.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', source, '-c', 'copy', output)
        # Probe both.
        before, after = worker.probe(source), worker.probe(output)
        # FFmpeg 9.0.x reports the transfer of this MKV as unknown. 9.1 reads it from the picture data instead
        # (7c2853dfc1, #362 group F): the file is the same, and the true value is the same one the MP4 then shows.
        # The source's transfer is unstated or, on FFmpeg 9.1 or later, the true value.
        self.assertIn(before['streams'][0].get('color_transfer'),
                      (None, 'unknown') + (('smpte2084',) if (media.ffmpeg_version() or (9, 0)) >= (9, 1) else ()))
        # The MP4 states smpte2084.
        self.assertEqual(after['streams'][0].get('color_transfer'), 'smpte2084')
        # Only the colour fields are under test, so the unrelated flags and tags of this plain copy are made equal.
        # Make unrelated flags equal.
        after['streams'][0]['disposition'] = before['streams'][0]['disposition']
        # Make unrelated tags equal.
        after['streams'][0]['tags'] = before['streams'][0].get('tags', {})
        # Verification must pass.
        worker.verify_metadata(before, after)
        # A value that is not the video's own still fails.
        # A deep copy (via JSON) of the output probe.
        changed = json.loads(json.dumps(after))
        # Set a wrong transfer.
        changed['streams'][0]['color_transfer'] = 'bt709'
        # Verification must now fail.
        with self.assertRaisesRegex(RuntimeError, 'color transfer'):
            # Run it.
            worker.verify_metadata(before, changed)


# Protects review R9 part A: the list of join formats that keep everything must leave out formats that refuse the job, such as
# MP4 for a shape change or MP4/MOV for picture subtitles.
class KeepsAllRefusalsTests(unittest.TestCase):
    # Test helper. Builds two identical Matroska probe results from the given streams.
    def movies(self, *streams):
        return [{'streams': list(streams), 'format': {'format_name': 'matroska,webm'}} for _ in range(2)]

    # Test helper. Asks join_formats_keeping_all for the formats that keep everything, with loss listing stubbed to empty and
    # shape_only_differences forced to `shape`.
    def keeps(self, movies, shape=False, destination='/x/out.mp4'):
        # Local import of patch.
        from unittest.mock import patch
        # Two fake source paths.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # Stub the loss list and the shape check; backslash-continued with-line.
        with patch.object(worker, 'join_loss_items', return_value=[]), \
                patch.object(worker, 'shape_only_differences', return_value=shape):
            # Return the formats.
            return worker.join_formats_keeping_all({'destination': destination}, sources, movies, [])

    # Scenario: H.264 clips, shape change true or false. Expectation: with a shape change only MOV; without, MKV and MOV.
    # A failure means the dialog offers a format that would refuse.
    def test_a_format_that_refuses_a_shape_change_is_not_offered(self):
        # H.264 video stream.
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}
        # Shape change: only MOV.
        self.assertEqual(self.keeps(self.movies(video), shape=True), ['MOV'])
        # No shape change: MKV and MOV.
        self.assertEqual(self.keeps(self.movies(video), shape=False), ['MKV', 'MOV'])

    # Scenario: clips with PGS (disc picture) subtitles joined to MKV and MP4. Expectation: to MKV nothing else keeps all; to MP4
    # only MKV does. A failure means MP4 or MOV is offered though it cannot hold picture subtitles.
    def test_picture_subtitles_are_not_kept_by_mp4_or_mov(self):
        # H.264 video stream.
        video = {'index': 0, 'codec_type': 'video', 'codec_name': 'h264'}
        # A PGS subtitle stream.
        pgs = {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle'}
        # Destination MKV: no other format keeps all.
        self.assertEqual(self.keeps(self.movies(video, pgs), destination='/x/out.mkv'), [])
        # Destination MP4: only MKV.
        self.assertEqual(self.keeps(self.movies(video, pgs)), ['MKV'])


# Protects review R9 part A: text from a file can never produce a line the app would take as the worker's status, and the
# stopped-job line carries the app's run token when one is set.
class ForgedLineTests(unittest.TestCase):
    # A forged unagreed-losses status line.
    FAKE = 'MEEDYA_UNAGREED_LOSSES=[{"id":"chapters","kind":"chapters"}]'

    # Test helper. Calls `function` with stdout captured and returns its lines.
    def printed(self, function, *arguments):
        # redirect_stdout captures printing.
        import contextlib
        # StringIO buffer.
        import io
        # Buffer.
        output = io.StringIO()
        # Capture.
        with contextlib.redirect_stdout(output):
            # Call it.
            function(*arguments)
        # Lines printed.
        return output.getvalue().splitlines()

    # Scenario: a programme name with a newline, a forged line, a progress line, a right-to-left override and a NUL. Expectation:
    # no printed line starts with MEEDYA_, the NUL appears as \\x00, and the override is gone. A failure means a file could
    # forge status lines.
    def test_hostile_text_in_a_progress_line_cannot_start_a_protocol_line(self):
        # The hostile name.
        name = f'Channel\n{self.FAKE}\nMEEDYA_PROGRESS=1.0‮\x00end'
        # Print it through progress.
        lines = self.printed(worker.progress, f'Programme name: {name}')
        # No protocol lines.
        self.assertFalse([line for line in lines if line.startswith('MEEDYA_')], lines)
        # The NUL is shown escaped.
        self.assertTrue(any('\\x00' in line for line in lines))
        # The override character is gone.
        self.assertNotIn('‮', ''.join(lines))

    # Scenario: report a failure with a token and without one. Expectation: the status line is 'MEEDYA_UNAGREED_LOSSES=tok-123:[' with a
    # token and 'MEEDYA_UNAGREED_LOSSES=[' without. A failure means the app cannot trust the line or the old format broke.
    def test_the_stopped_job_line_carries_the_apps_token_when_one_was_given(self):
        # A refusal.
        error = worker.UnagreedLosses('x', ['chapters'])
        # The old token.
        previous = worker.RUN_TOKEN
        # Restore it after the test.
        self.addCleanup(setattr, worker, 'RUN_TOKEN', previous)
        # Both cases.
        for token, prefix in (('tok-123', 'MEEDYA_UNAGREED_LOSSES=tok-123:['), (None, 'MEEDYA_UNAGREED_LOSSES=[')):
            # Set the token.
            worker.RUN_TOKEN = token
            # Capture helpers.
            import contextlib
            # StringIO buffer.
            import io
            # Capture both streams.
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                # Report it.
                worker.report_failure('Copying', error)
            # A line with the expected prefix exists.
            self.assertTrue([line for line in out.getvalue().splitlines() if line.startswith(prefix)], token)

    # Scenario: read the Swift source. Expectation: the token is put into settings and parseUnagreed takes it. A failure means
    # the app stops checking the token. Pins source text.
    def test_the_app_side_wires_the_token_through(self):
        # App source.
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # LossNotice source.
        notice = (ROOT / 'src' / 'apple' / 'LossNotice.swift').read_text(encoding='utf-8')
        # Token is passed to the worker.
        self.assertIn('workerSettings["runToken"] = runToken', app)
        # The parser is given the token.
        self.assertIn('LossNotice.parseUnagreed(line, token: runToken)', app)
        # The parser accepts a token.
        self.assertIn('static func parseUnagreed(_ line: String, token: String? = nil)', notice)


# Protects review R9 part A: the refusal for a subtitle on screen across a cut names the clip.
class SubtitleAcrossCutNamesTheClipTests(unittest.TestCase):
    # Scenario: 60 video packets (2.4 s at 25 fps), a subtitle at 0.7 s lasting 0.2 s, cut at 1 s. Expectation: ValueError beginning
    # 'Holiday clip.mkv: A subtitle is on screen across the cut'. A failure means the user does not know which clip.
    def test_the_refusal_names_the_clip(self):
        # Fabricated video packets: time, duration, key flag every 10 frames, size.
        video = [{'pts': Fraction(n, 25), 'dts': Fraction(n, 25), 'duration': Fraction(1, 25), 'key': n % 10 == 0,
                  'size': 100} for n in range(60)]
        # One fabricated subtitle packet.
        subtitle = [{'pts': Fraction(7, 10), 'duration': Fraction(1, 5), 'key': True, 'size': 20}]
        # Fabricated probe result.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264', 'avg_frame_rate': '25/1'},
                             {'index': 1, 'codec_type': 'subtitle', 'codec_name': 'subrip'}], 'format': {}}
        # Expect the refusal.
        with self.assertRaisesRegex(ValueError, r'^Holiday clip\.mkv: A subtitle is on screen across the cut'):
            # Trim the clip at 1 s with the fabricated packets.
            worker.trim_join_clip(Path('Holiday clip.mkv'), movie, Fraction(1), None, Path('/nonexistent'),
                                  packets={0: video, 1: subtitle})


# Protects review R9 part A: a clip with attached files (a font) is refused plainly for joins.
class AttachedFilesRefusalTests(unittest.TestCase):
    # Scenario: a fabricated probe result with a font attachment goes through read_join_inputs with several steps stubbed.
    # Expectation: ValueError 'Clips with attached files ... cannot be joined yet'. A failure means attachments are dropped
    # silently.
    def test_a_clip_with_a_font_gets_a_plain_refusal(self):
        # Local import of patch.
        from unittest.mock import patch
        # Fabricated probe result with an attachment stream.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'h264'},
                             {'index': 1, 'codec_type': 'attachment', 'codec_name': 'ttf'}], 'format': {}}
        # Stub probing and the other steps; backslash-continued with-line.
        with patch.object(worker, 'join_probe', return_value=movie), patch.object(worker, 'picture_edits',
                                                                                  return_value=None), \
                patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
                patch.object(worker, 'progress'):
            # Refusal expected.
            with self.assertRaisesRegex(ValueError, 'Clips with attached files .* cannot be joined yet; remove the '
                                                    'attachments or use one clip'):
                # Read the inputs.
                worker.read_join_inputs([Path('Show.mkv')])


# Protects the quality note about PCM: 32-bit sound reduced to 24-bit must not be called lossless.
class PcmQualityNoteTests(unittest.TestCase):
    # Scenario: ask pcm_quality_note for 32-bit to 24-bit, 24 to 24 and unstated to 24. Expectation: first begins 'Reduces',
    # the others say 'Loses no further quality.' A failure means a reduction is described as lossless.
    def test_32_bit_sound_to_24_bit_pcm_is_not_called_lossless(self):
        # A 32-bit source stream.
        wide = {'bits_per_raw_sample': '32'}
        # A 24-bit target stream.
        target = {'codec_name': 'pcm_s24le'}
        # 32 to 24 begins with 'Reduces'.
        self.assertEqual(worker.pcm_quality_note([[(wide, target)]]).split(' ')[0], 'Reduces')
        # 24 to 24 loses nothing.
        self.assertEqual(worker.pcm_quality_note([[({'bits_per_raw_sample': '24'}, target)]]), 'Loses no further quality.')
        # Unstated depth: no further loss.
        self.assertEqual(worker.pcm_quality_note([[({}, target)]]), 'Loses no further quality.')
