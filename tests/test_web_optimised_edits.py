# Tests that edits to an existing MP4 or MOV (chapter saves, Metadata Save Changes and title
# edits) follow the web-optimised setting: a file whose index is at the end is rewritten with
# the index at the front when the setting is on, and left alone when it is off, with the
# pictures and sound bytes unchanged and Finder tags kept (D-122, #265). Part of the project
# test suite; uses real FFmpeg and MKVToolNix clips.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Edits of an existing MP4 or MOV follow the web-optimised setting (D-122, #265): chapter saves, Metadata Save
Changes and title edits. Generated clips only; nothing is played and no app is launched."""
# hashlib.sha256 fingerprints file contents to prove the original is untouched.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import hashlib
# io.StringIO swallows printed output.
import io
# os.environ is patched to turn the web-optimised setting on or off.
import os
# shutil.copyfile and rmtree copy and remove test files.
import shutil
# Runs FFmpeg and the xattr tool.
import subprocess
# Used to extend sys.path.
import sys
# Throwaway folder.
import tempfile
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path
# patch temporarily replaces functions, environment and attributes.
from unittest.mock import patch

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# Make src importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make the shared fixtures importable.
sys.path.insert(0, str(ROOT / 'tests'))
# Helpers that build MP4 files with chapters (noqa E402: import after the path change).
import chapter_fixtures as fx  # noqa: E402
# The chapter saver under test.
import chapter_saving as saving  # noqa: E402
# Chapter data helpers (new_chapter).
import chapters  # noqa: E402
# Clip generator and FFmpeg path.
import media_fixtures as media  # noqa: E402
# MP4 editing code: fast-start rewrite and index reserve.
import mp4_edits  # noqa: E402
# The remux worker, which holds the metadata and title save code.
import remux_helper as worker  # noqa: E402
# The web-optimising module whose behaviour follows the setting.
import web_optimised  # noqa: E402

# Short name for the metadata library.
library = worker.library
# True only with FFmpeg, the x264 encoder and MKVToolNix present; gates the class.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and fx.HAVE_MKV
# The extended attribute that stores Finder tags.
TAGS = 'com.apple.metadata:_kMDItemUserTags'


# Helper: True if the MP4/MOV index (moov) sits before the media data, i.e. the file is 'fast start'.
def fast(path):
    # Ask the library to read the box layout.
    return library.movie_layout(path)['fast_start']


# Helper: the per-packet MD5 hashes (framemd5) of every video and audio stream when copied,
# returned as a list of hex strings. Equal lists mean identical packets. Runs FFmpeg.
def frames(path):
    """FFmpeg's framemd5 of every stream, copied (packets, not decoded pictures)."""
    # Copy the video and audio streams (no decoding) to the framemd5 muxer, which prints one hash line per packet; check=True raises on failure.
    result = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v', '-map', '0:a',
                             '-c', 'copy', '-f', 'framemd5', '-'], capture_output=True, text=True, check=True)
    # Keep the last comma-separated column (the hash) of each non-empty, non-comment line.
    return [line.rsplit(',', 1)[-1] for line in result.stdout.splitlines() if line and not line.startswith('#')]


# Helper: a context manager that makes the optimiser think the disk has only 5 bytes free, to
# force its 'not enough room' path without filling a disk.
def no_room():
    # Replace shutil.disk_usage inside web_optimised with a stand-in whose free field is 5 (an object made on the spot with type()).
    return patch.object(web_optimised.shutil, 'disk_usage', return_value=type('U', (), {'free': 5})())


# Protects (D-122, #265): saving chapters, metadata or titles into an existing MP4 or MOV
# follows the web-optimised setting, without damaging the picture and sound or the Finder
# tags, and says plainly when there is not enough disk room. A failure means edits quietly
# change a file's layout against the setting or damage the only copy. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class EditFollowsSettingTests(unittest.TestCase):
    @classmethod
    # Builds five shared source files once: index-at-end with chapters, index-at-end plain, the
    # same with index-at-front, and a fragmented one.
    def setUpClass(cls):
        # Self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path as the root of all cases.
        cls.root = Path(folder.name)
        # Counter that gives each test its own sub-folder.
        cls.count = 0
        # Generate a 3-second H.264 clip.
        base = media.make_clip(cls.root / 'base.mp4', media.H264, 0, seconds=3)
        # An MP4 with two chapters whose index is at the end.
        cls.chaptered = fx.flat_mp4(cls.root, 'chaptered-tail.mp4', source=base)   # index at the end
        # Path of a plain MP4 with the index at the end.
        cls.plain = cls.root / 'plain-tail.mp4'
        # Stream-copy the clip; FFmpeg's MP4 muxer puts the index last.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.plain)
        # Path of the same file with its index moved to the front.
        cls.front = cls.root / 'plain-front.mp4'
        # Rewrite it with the index first and a reserve of spare room after the index for later edits.
        mp4_edits.make_fast_start(cls.plain, cls.front, mp4_edits.RESERVE_VIDEO)
        # Path of a fragmented MP4 (media in many small moof pieces), which these edits refuse.
        cls.fragmented = cls.root / 'fragmented.mp4'
        # Stream-copy with fragmentation turned on: frag_keyframe starts a fragment at each keyframe and empty_moov writes an empty index first.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy',
                  # The movflags option and the output path.
                  '-movflags', 'frag_keyframe+empty_moov', cls.fragmented)

    # Runs before each test: gives it a fresh folder case1, case2 ... so tests never share files.
    def setUp(self):
        # Bump the class-level counter.
        EditFollowsSettingTests.count += 1
        # This test's own folder.
        self.folder = self.root / f'case{self.count}'
        # Create it.
        self.folder.mkdir()

    # Helper: copies a shared source into this test's folder and returns the copy.
    def copy(self, source):
        # Same file name in the test folder.
        target = self.folder / source.name
        # Copy the bytes.
        shutil.copyfile(source, target)
        # Return the copy.
        return target

    # Helper: context manager that sets MEEDYA_WEB_OPTIMISED to '1' (on) or '0' (off) for a block.
    def setting(self, value):
        # patch.dict restores the environment afterwards.
        return patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': value})

    # Chapters ----------------------------------------------------------------------------------------------------
    # Helper: saves one added chapter into a file through the real chapter saver.
    # Returns (progress lines, the Saver). The added chapter starts at 2 s or later.
    def save_chapters(self, path):
        # Collects progress messages.
        log = []
        # The saver for this folder.
        saver = saving.Saver(self.folder)

        # Editing function given to the saver: appends one chapter named Added (language en).
        def add(document):
            # The chapter list of the first edition (a chapter group).
            held = document['editions'][0]['chapters']
            # Append a chapter starting at 2.0 s plus 0.1 s per existing chapter; the value is in nanoseconds (milliseconds times 1,000,000).
            held.append(chapters.new_chapter((2000 + 100 * len(held)) * 1_000_000,
                                             [{'name': 'Added', 'language': 'en'}]))
        # Route the worker's progress messages into the list.
        with patch.object(worker, 'progress', side_effect=log.append):
            # Save the file with the edit applied.
            saver.save(path, add)
        # Return the messages and the saver.
        return log, saver

    # Scenario: setting on, file with index at the end. After a chapter save the file must be
    # fast start, with room reserved after the index, the same packets, and three chapters
    # (two plus the added one). A failure means the setting is ignored or media is changed.
    def test_a_chapter_save_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        # A fresh copy of the chaptered file.
        path = self.copy(self.chaptered)
        # Packet hashes before the save.
        before = frames(path)
        # It starts with the index at the end.
        self.assertFalse(fast(path))
        # Setting on.
        with self.setting('1'):
            # Save with an extra chapter.
            self.save_chapters(path)
        # Now the index is at the front.
        self.assertTrue(fast(path))
        # Spare room after the index is at least the standard reserve, so later edits fit without another rewrite.
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), mp4_edits.RESERVE_VIDEO)
        # Every packet is byte-identical to before.
        self.assertEqual(frames(path), before)
        # Reading the file back shows three chapters.
        self.assertEqual(len(saving.Saver(self.folder).read(path)[0]['editions'][0]['chapters']), 3)

    # Scenario: setting off; the chapter save must leave the index at the end.
    def test_a_chapter_save_keeps_the_tail_layout_when_the_setting_is_off(self):
        # A fresh copy.
        path = self.copy(self.chaptered)
        # Setting off.
        with self.setting('0'):
            # Save with an extra chapter.
            self.save_chapters(path)
        # The index is still at the end.
        self.assertFalse(fast(path))

    # Scenario: setting on; first save converts the file, the second save must not rewrite the
    # file again because the reserved room is enough. A failure means every chapter save
    # rewrites the whole file.
    def test_a_chapter_save_keeps_a_fast_start_file_fast_start_without_a_second_rewrite(self):
        # A fresh copy.
        path = self.copy(self.chaptered)
        # Setting on.
        with self.setting('1'):
            # First save: converts to fast start.
            self.save_chapters(path)
            # Spy on the fast-start rewrite function for the second save.
            with patch.object(mp4_edits, 'make_fast_start') as rewrite:
                # Second save.
                self.save_chapters(path)
        # The rewrite function was never called by the second save.
        rewrite.assert_not_called()
        # The file is still fast start.
        self.assertTrue(fast(path))

    # Scenario: setting on but the disk looks full. The save must still succeed (three chapters),
    # leave the layout alone and log a 'Not web-optimised: needs ...' line.
    def test_a_chapter_save_with_no_room_keeps_the_layout_and_says_why(self):
        # A fresh copy.
        path = self.copy(self.chaptered)
        # Setting on and the disk-space check rigged to fail.
        # Setting on.
        with self.setting('1'), no_room():
            # Save, keeping the progress lines.
            log, _ = self.save_chapters(path)
        # The index is still at the end.
        self.assertFalse(fast(path))
        # The user is told why it was not optimised; the lines are the failure message.
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)
        # The chapters were still saved.
        self.assertEqual(len(saving.Saver(self.folder).read(path)[0]['editions'][0]['chapters']), 3)

    # Scenario: a fragmented MP4 is refused by the chapter saver whatever the setting, and the
    # file must be byte-identical afterwards.
    def test_a_chapter_save_of_a_fragmented_file_is_still_refused_and_changes_nothing(self):
        # A fresh copy of the fragmented file.
        path = self.copy(self.fragmented)
        # Keep its bytes.
        before = path.read_bytes()
        # Setting on; any exception is expected (the exact type is not pinned).
        # Setting on.
        with self.setting('1'), self.assertRaises(Exception):
            # Attempt the save.
            self.save_chapters(path)
        # The file is unchanged.
        self.assertEqual(path.read_bytes(), before)

    # Scenario: Finder tags on the file survive a save that rewrites it to fast start.
    def test_a_chapter_save_keeps_the_finder_tags(self):
        # A fresh copy.
        path = self.copy(self.chaptered)
        # Put a (fake) Finder tag on the file.
        subprocess.run(['xattr', '-w', TAGS, 'bplist-tags', str(path)], check=True)
        # Setting on.
        with self.setting('1'):
            # Save, which rewrites the file.
            self.save_chapters(path)
        # It was optimised.
        self.assertTrue(fast(path))
        # Read the tag back.
        value = subprocess.run(['xattr', '-p', TAGS, str(path)], capture_output=True, text=True, check=True)
        # It is unchanged.
        self.assertEqual(value.stdout.strip(), 'bplist-tags')

    # Metadata Save Changes ---------------------------------------------------------------------------------------
    # Helper: saves a new title through the metadata editor's real save path into a 'saved'
    # sub-folder and returns the saved file. Asserts the title is in the output.
    def metadata_save(self, source):
        # Probe the source.
        movie = worker.probe(source)
        # Read its metadata, reusing the probe.
        record = library.from_embedded(source, lambda _: movie)
        # Build the editor document.
        document = worker.metadata_editor_document(source, movie, record)
        # Per-track state needed to save.
        state = worker.track_editor_state(source, movie, document['tracks'])
        # Destination folder.
        folder = self.folder / 'saved'
        # Create it (fails if it exists, so callers remove it between runs).
        folder.mkdir()
        # The edit request: document revision, destination...
        edits = {'revision': document['revision'], 'destination': str(folder),
                 # ...a new title and no track changes.
                 'fields': {'title': 'Edited title'}, 'tracks': {}}
        # Silence the completion dialog and printed output.
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            # Run the real save (no extra tools needed for MP4).
            worker.save_metadata_editor(source, record, document, edits, None, None, state)
        # Find the single saved file one folder down.
        output, = folder.glob(f'*/{source.name}')
        # The new title is in the saved file.
        self.assertEqual(worker.probe(output)['format']['tags']['title'], 'Edited title')
        # Return the saved file.
        return output

    # Scenario: setting on; a metadata save of an index-at-end file gives a fast start file with
    # identical packets.
    def test_metadata_save_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        # A fresh copy.
        source = self.copy(self.plain)
        # Setting on.
        with self.setting('1'):
            # Save a new title.
            output = self.metadata_save(source)
        # The saved file is fast start.
        self.assertTrue(fast(output))
        # Packets are identical to the source's.
        self.assertEqual(frames(output), frames(source))

    # Scenario: setting off; the saved file keeps the index at the end.
    def test_metadata_save_keeps_the_tail_layout_when_the_setting_is_off(self):
        # A fresh copy.
        source = self.copy(self.plain)
        # Setting off.
        with self.setting('0'):
            # Save and check in one step: not fast start.
            self.assertFalse(fast(self.metadata_save(source)))

    # Scenario: a file that is already fast start stays so, whether the setting is on or off.
    # A failure means an edit pushes the index back to the end.
    def test_metadata_save_keeps_a_fast_start_file_fast_start(self):
        # Both settings.
        for value in ('1', '0'):
            # Report each separately and apply the setting.
            with self.subTest(setting=value), self.setting(value):
                # A fresh copy of the fast start file.
                source = self.copy(self.front)
                # The saved file is still fast start.
                self.assertTrue(fast(self.metadata_save(source)))
                # Remove the 'saved' folder so the next round's mkdir does not fail.
                shutil.rmtree(self.folder / 'saved')

    # Scenario: setting on, disk looks full: the save works, layout unchanged, and a reason is logged.
    def test_metadata_save_with_no_room_keeps_the_layout_and_says_why(self):
        # A fresh copy.
        source = self.copy(self.plain)
        # Collects progress lines.
        log = []
        # Setting on, disk-space check rigged to fail and progress lines captured.
        with self.setting('1'), no_room(), patch.object(worker, 'progress', side_effect=log.append):
            # Save a new title.
            output = self.metadata_save(source)
        # Not fast start.
        self.assertFalse(fast(output))
        # The reason was logged.
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)

    # Title edits -------------------------------------------------------------------------------------------------
    # Helper: edits the titles of an MP4 in place through worker.edit_mp4_titles; returns its
    # result message.
    def titles(self, path):
        # Pass the probe and the file's revision stamp so the worker can detect outside changes.
        return worker.edit_mp4_titles(path, worker.probe(path), worker.file_revision(path))

    # Scenario: setting on; a title edit of an index-at-end file gives a fast start file, same
    # packets, Finder tag kept, and no hidden temporary file left. A failure means title edits
    # ignore the setting, damage media, drop tags or litter.
    def test_a_title_edit_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        # A fresh copy.
        path = self.copy(self.plain)
        # Packet hashes before.
        before = frames(path)
        # Put a Finder tag on the file.
        subprocess.run(['xattr', '-w', TAGS, 'bplist-tags', str(path)], check=True)
        with self.setting('1'):
            # The edit reports an update.
            self.assertTrue(self.titles(path).startswith('Updated'))
        # Now fast start.
        self.assertTrue(fast(path))
        # Packets unchanged.
        self.assertEqual(frames(path), before)
        # Read the Finder tag.
        value = subprocess.run(['xattr', '-p', TAGS, str(path)], capture_output=True, text=True, check=True)
        # Unchanged.
        self.assertEqual(value.stdout.strip(), 'bplist-tags')
        # No hidden temporary files left in the folder.
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    # Scenario: setting off; the title edit leaves the index at the end.
    def test_a_title_edit_keeps_the_tail_layout_when_the_setting_is_off(self):
        # A fresh copy.
        path = self.copy(self.plain)
        # Setting off.
        with self.setting('0'):
            # The edit still succeeds.
            self.assertTrue(self.titles(path).startswith('Updated'))
        # Layout unchanged.
        self.assertFalse(fast(path))

    # Scenario: setting on, disk looks full: the edit succeeds, layout unchanged, reason logged.
    def test_a_title_edit_with_no_room_keeps_the_layout_and_the_original_is_not_damaged(self):
        # A fresh copy.
        path = self.copy(self.plain)
        # Collects progress lines.
        log = []
        # Setting on, disk-space check rigged to fail and progress lines captured.
        with self.setting('1'), no_room(), patch.object(worker, 'progress', side_effect=log.append):
            # The edit still succeeds.
            self.assertTrue(self.titles(path).startswith('Updated'))
        # Layout unchanged.
        self.assertFalse(fast(path))
        # The reason was logged.
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)

    # Scenario: a file that is already fast start stays so. A ValueError (not enough room in the
    # index) is allowed, because the app then falls back to a full remux and the file is untouched.
    def test_a_title_edit_of_a_fast_start_file_leaves_it_fast_start(self):
        # A fresh copy of the fast start file.
        path = self.copy(self.front)
        with self.setting('1'):
            # Allow the documented ValueError.
            try:
                # Edit the titles.
                self.titles(path)
            # No room in the index.
            except ValueError:
                pass   # no room in the index: the app does a full remux instead, the file is untouched
        # Fast start either way.
        self.assertTrue(fast(path))

    # Scenario: spy on optimise() during a title edit. It must be called once, on a staged copy
    # (not the original path), and the original's bytes must be unchanged at that moment. A failure
    # means the only copy could be damaged by a crash mid-rewrite.
    def test_the_media_of_a_title_edit_is_never_rewritten_in_the_only_copy(self):
        """The rewrite runs on the staged copy: the original is untouched until the swap."""
        # A fresh copy.
        path = self.copy(self.plain)
        # Fingerprint of the original.
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        # Records each call to optimise.
        seen = []
        # Keep the real function.
        original = web_optimised.optimise

        # Stand-in that records the target path and the original file's fingerprint, then calls the real one.
        def spy(target, *arguments, **keywords):
            # Remember which file is being optimised and what the original looked like then.
            seen.append((Path(target), hashlib.sha256(path.read_bytes()).hexdigest()))
            # Run the real function with the same arguments.
            return original(target, *arguments, **keywords)
        # Setting on, with optimise replaced by the spy.
        with self.setting('1'), patch.object(worker.web_optimised, 'optimise', side_effect=spy):
            # Edit the titles.
            self.titles(path)
        # optimise was called once.
        self.assertEqual(len(seen), 1)
        # It worked on a different (staged) file.
        self.assertNotEqual(seen[0][0], path)
        # The original was unchanged at that time.
        self.assertEqual(seen[0][1], before)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
