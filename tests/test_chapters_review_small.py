# Smaller findings of the chapter worker review: control characters, relative paths, two default sets, nameless
# chapters, and staging folders that cannot be deleted.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: a regression test for the smaller review findings of the chapter worker. It exercises the chapter
# checker and the Matroska XML round trip in src/engine/chapters.py, file inspection in src/engine/chapter_files.py and the temporary
# staging folders in src/engine/job_control.py. Its helpers come from tests/chapter_fixtures.py and tests/media_fixtures.py.
# os gives the current folder, chdir and utime (file times).
import os
# Path builds file paths.
from pathlib import Path
# subprocess runs /bin/chmod to set a macOS access rule.
import subprocess
# sys gives the import path.
import sys
# tempfile makes throwaway folders that are removed afterwards.
import tempfile
# time gives the current time for ageing a folder.
import time
# unittest is the test framework.
import unittest

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Inspecting files (probe) is what the dash-path test calls.
import chapter_files
# Shared chapter test data (sample XML, tool paths, a run helper).
import chapter_fixtures as fx
# The chapter model and checker under test.
import chapters
# Staging folder helpers under test.
import job_control
# Detects FFmpeg for tests that need to make a real media file.
import media_fixtures as media


# Build a one-chapter document. name=None gives a chapter with no names at all; extra keyword arguments overwrite
# fields of the chapter (for example flags). Returns the document dict.
def doc(name='One', **chapter):
    # A chapter at time 0 with one display name, or an empty names list when name is None; uid 5 is fixed.
    item = chapters.new_chapter(0, [{'name': name, 'language': 'und'}] if name is not None else [], uid=5)
    # Apply any caller overrides.
    item.update(chapter)
    # Wrap it in a default edition (uid 9), origin Matroska.
    return {'origin': 'mkv', 'editions': [chapters.new_edition([item], True, 9)]}


# Protects the chapter checker and XML writer against five small review findings (control characters, nameless
# chapters, two defaults, a path that begins with a dash).
class SmallFindings(unittest.TestCase):
    # Helper (not a test): run the checker and return the set of (level, code) pairs it reported.
    def codes(self, document, output='mkv'):
        # Set comprehension: only the severity and the code matter to these tests.
        return {(p['level'], p['code']) for p in chapters.check(document, output)}

    # Scenario: names with control characters (and one with a tab). A failure means invisible characters could be
    # written into a file; or a harmless tab is wrongly refused.
    def test_any_control_character_in_a_name_is_an_error(self):
        # Escape, DEL, C1 control, newline and NUL cases.
        for bad in ('a\x01b', 'a\x1bb', 'a\x7fb', 'a\x85b', 'a\nb', 'a\x00b'):
            # Each must raise the bad-name error; repr(bad) shows which one failed.
            self.assertIn(('error', 'bad-name'), self.codes(doc(bad)), repr(bad))
        # A tab is allowed in a name.
        self.assertNotIn(('error', 'bad-name'), self.codes(doc('Tab\there')))

    # Scenario: a chapter with no name. Matroska may store it (only a warning); MP4 needs a title (an error). A
    # failure means a nameless chapter blocks the wrong format or is not reported.
    def test_a_nameless_chapter_does_not_block_a_matroska_save_but_does_block_mp4(self):
        # Matroska output: warning present.
        self.assertIn(('warning', 'no-name'), self.codes(doc(None), 'mkv'))
        # Matroska output: no error.
        self.assertNotIn(('error', 'no-name'), self.codes(doc(None), 'mkv'))
        # MP4 output: error present.
        self.assertIn(('error', 'no-name'), self.codes(doc(None), 'mp4'))

    # Scenario: an XML with a read-only linked edition flagged default plus an editable default. A failure means
    # saving would write two default editions, which Matroska players handle inconsistently.
    def test_a_read_only_default_set_leaves_no_second_default(self):
        # Flip the sample's default flag from 0 to 1 in the XML text.
        text = fx.LINKED.replace('<EditionFlagDefault>0</EditionFlagDefault>', '<EditionFlagDefault>1</EditionFlagDefault>')
        # Parse the XML into a document.
        document = chapters.from_matroska_xml(text)
        # Precondition: a read-only edition is default.
        self.assertTrue(any(e['readOnly'] and e['default'] for e in document['editions']))
        # Precondition: an editable edition is default too (the clash).
        self.assertTrue(any(not e['readOnly'] and e['default'] for e in document['editions']))
        # Write it back to XML text.
        written = chapters.matroska_xml_text(document)
        # Only one default flag may survive in the output.
        self.assertEqual(written.count('<EditionFlagDefault>1<'), 1)

    # Scenario: a real file named "-dash.mp3" opened by a relative name. A failure means the name would be taken
    # as a command line option by the tool that reads it. Skipped when FFmpeg is missing.
    def test_a_path_that_starts_with_a_dash_is_read_as_a_file(self):
        # Without FFmpeg we cannot make the sample file.
        if not media.FFMPEG:
            self.skipTest('FFmpeg is needed')
        # Temporary folder removed at the end of the with-block.
        with tempfile.TemporaryDirectory() as folder:
            # Work with Path objects from here on.
            folder = Path(folder)
            # Make a one second sine tone MP3 whose name starts with a dash.
            fx.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'libmp3lame', folder / '-dash.mp3')
            # Remember the current folder so it can be restored.
            old = os.getcwd()
            # Move into the sample folder so the bare relative name resolves.
            os.chdir(folder)
            # try/finally restores the folder even when the call fails.
            try:
                # Inspect by the relative name.
                result = chapter_files.inspect_job('-dash.mp3', fx.TOOLS)
            finally:
                # Go back to the original folder.
                os.chdir(old)
            # The tool must have read the file as an MP3.
            self.assertEqual(result['info']['format'], 'mp3')


# Protects the temporary staging folders the chapter worker works in: they must be removed even when locked, and
# old ones the app did not mark must never be swept away on age alone.
class StagingFolders(unittest.TestCase):
    # Scenario: a file under a macOS "deny delete" access rule inside the staging folder, then an error. A failure
    # means either the folder is left behind or the cleanup problem hides the real error.
    def test_a_folder_with_a_deny_delete_rule_is_removed_and_the_real_error_is_not_hidden(self):
        # Parent folder for the staging folder.
        with tempfile.TemporaryDirectory() as parent:
            # The RuntimeError raised inside must come out unchanged.
            with self.assertRaisesRegex(RuntimeError, 'the real error'):
                # Open a staging folder named with the app's marker prefix.
                with job_control.staging('.meedya-chapters-', parent) as folder:
                    # A file inside it.
                    locked = Path(folder) / 'x'
                    # Create it with content.
                    locked.write_text('x')
                    # macOS access control entry that forbids deleting the file (needs the rule removed on cleanup).
                    subprocess.run(['/bin/chmod', '+a', 'everyone deny delete', str(locked)], check=True)
                    # Simulate the job failing.
                    raise RuntimeError('the real error')
            # After cleanup the parent must be empty.
            self.assertEqual(list(Path(parent).iterdir()), [])

    # Scenario: three folders, two of them three days old, only one marked as the app's. A failure means the sweep
    # deleted something by age alone, which could destroy a person's files.
    def test_old_unmarked_staging_folders_are_left_and_offered_not_swept(self):
        # Parent folder for the scenario.
        with tempfile.TemporaryDirectory() as parent:
            # Path object for convenience.
            parent = Path(parent)
            # old: marker prefix but old; fresh: marker prefix and new; other: no marker.
            old, fresh, other = parent / '.meedya-chapters-old', parent / '.meedya-chapters-new', parent / 'keep'
            # Create all three with a file inside each.
            for folder in (old, fresh, other):
                # Make the folder.
                folder.mkdir()
                # Put content in it so a deletion would be a loss.
                (folder / 'f').write_text('x')
            # Three days ago, in seconds since the epoch.
            then = time.time() - 3 * 86400
            # Age the old folder (access and modified time).
            os.utime(old, (then, then))
            # Age the unrelated folder too.
            os.utime(other, (then, then))
            # Never by age alone (D-147): an old folder without the app's marker is left for the person to be offered.
            self.assertEqual(job_control.sweep_staging('.meedya-chapters-', parent), 0)
            # Nothing may have been removed.
            self.assertTrue(old.exists() and fresh.exists() and other.exists())


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
