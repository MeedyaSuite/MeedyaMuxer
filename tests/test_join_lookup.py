# Checks that a join can be looked up in the catalogs and tagged inside the joined file only (D-218).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small real MKV and MP4 files made with FFmpeg; the catalog lookup itself is replaced (its rules are tested in
test_catalog_auto.py), so there is no network and no dialog. HOME and TMPDIR must be scratch folders."""
# Standard library imports: shutil.which finds programs, subprocess runs ffmpeg, sys sets the import path, tempfile makes scratch folders,
# unittest is the framework, Path is the file path type and patch replaces functions during a test.
import shutil
# subprocess runs ffmpeg to make the test clips.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest supplies TestCase, SkipTest and the skip decorator.
import unittest
# Path is the object-style file path.
from pathlib import Path
# patch swaps a function for a fake during one test.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# remux_helper is the worker program that joins and tags files.
import remux_helper as worker

# FFMPEG is the ffmpeg found on the PATH, or the usual Homebrew location as a fallback.
FFMPEG = shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'


# Helper: make a 1 second 128x96 H.264 and AAC clip with the given name in the folder; skips the test if ffmpeg cannot.
def make(folder, name):
    # Path of the clip to create.
    path = Path(folder, name)
    # Run ffmpeg with a test-pattern video and a sine tone, stopping at the shorter input, and keep its messages.
    done = subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=128x96:rate=10:duration=1',
                           '-f', 'lavfi', '-i', 'sine=duration=1', '-c:v', 'libx264', '-c:a', 'aac', '-shortest',
                           str(path)], capture_output=True, text=True)
    # A non-zero exit means ffmpeg failed.
    if done.returncode:
        # Skip the test, with the start of ffmpeg's message, rather than fail it.
        raise unittest.SkipTest('FFmpeg could not make a test clip: ' + done.stderr[:200])
    # Hand back the clip path.
    return path


# Helper: build a fake catalog lookup that always finds the same episode (Example Show, season 1, episode 2, 'Pilot'). The arguments are unused.
def found(record, kind='episode'):
    # The fake has the same arguments as the real lookup so it can replace it.
    def lookup(record_, source, hint, destination, batch):
        lookup.seen.append(batch)
        # Fill the record with the found details.
        record_.update(show='Example Show', season=1, episode=2, title='Pilot', type='episode')
        # Add a catalog id (an invented TMDB number).
        record_.setdefault('ids', {})['tmdb'] = '5100'
        # Report that the lookup changed the record.
        return 'applied'
    lookup.seen = []
    # Hand back the fake function.
    return lookup


# A queued join is run with --batch, so it never stops at the "which catalogs" question (D-216), as a queued remux.
class QueuedJoinLookupTests(unittest.TestCase):
    def test_dispatch_hands_batch_to_the_join(self):
        for arguments, batch in ((['--batch', '--join', '{}'], True), (['--join', '{}'], False)):
            with patch.object(sys, 'argv', ['remux_helper.py', *arguments]), \
                    patch.object(worker.job_control, 'enable'), patch.object(worker, 'run_join_job') as join:
                worker.dispatch()
            join.assert_called_once_with({}, batch=batch)

    def test_the_provider_question_is_not_shown_for_a_queued_join(self):
        with patch.dict(worker.catalog_settings, mode='ask'), \
                patch.object(worker, 'lookup_library_metadata') as ask, \
                patch.object(worker, 'lookup_automatic') as automatic:
            worker.lookup_for_job({'type': 'episode'}, Path('a.mkv'), None, None, True)
        ask.assert_not_called()
        automatic.assert_called_once()


# Tests for tagging a joined file from a catalog lookup (D-218). They protect that tags go into the joined file only, the media is untouched,
# a lookup that adds nothing or fails never fails the join, and a stop is never swallowed. A failure means damaged joins, lost joins or ignored stops.
@unittest.skipUnless(Path(FFMPEG).exists(), 'FFmpeg is needed')
class JoinLookupTests(unittest.TestCase):
    # Runs before each test: a scratch folder, a counter and a place to collect the worker's progress lines.
    def setUp(self):
        # Create the scratch folder object.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(folder.cleanup)
        # Keep its path.
        self.folder = Path(folder.name)
        # Count of tag runs so each gets its own sub-folder.
        self.runs = 0
        # Collect progress lines here.
        self.lines = []
        # Make the worker's progress function append to the list.
        patcher = patch.object(worker, 'progress', self.lines.append)
        # Activate the replacement.
        patcher.start()
        # Undo it after the test.
        self.addCleanup(patcher.stop)

    # Helper: make a joined file of the given type, run the tagging step with the given fake lookup, and return (joined file, result, bytes before).
    def tag(self, extension, lookup):
        # MKV tagging needs MKVToolNix (mkvpropedit).
        if extension == '.mkv' and not shutil.which('mkvpropedit') and not Path('/opt/homebrew/bin/mkvpropedit').exists():
            # Skip with the reason rather than fail.
            self.skipTest('MKVToolNix is needed')
        # A new run number.
        self.runs += 1
        # A folder for this run.
        work = self.folder / f'run{self.runs}'
        # Create it.
        work.mkdir()
        # The staging folder the tagger may use.
        self.scratch = work / 'scratch'
        # Create it.
        self.scratch.mkdir()
        # Make the file that stands for the joined result.
        joined = make(work, 'joined' + extension)
        # A named first clip, whose name hints at the show and episode.
        clip = self.folder / 'Example Show S01E02.mkv'
        # Create it empty; the fake lookup does not read it.
        clip.touch()
        # Keep the joined file's bytes to prove later that it was left alone.
        before = joined.read_bytes()
        # Replace the real catalog lookup (network and dialog) with the fake.
        with patch.object(worker, 'lookup_for_job', side_effect=lookup):
            # Tag the joined file; it returns the path of the tagged file, or the same path when nothing was written.
            result = worker.tag_joined_file(joined, clip, self.folder / 'out' / ('Joined' + extension), self.scratch,
                                            extension, batch=True)
        # The join's batch flag reaches the lookup.
        if hasattr(lookup, 'seen'):
            self.assertEqual(lookup.seen, [True])
        # Return all three for the test to examine.
        return joined, result, before

    # Helper: read the file-level title tag with ffprobe, ignoring the capital letters of the tag name.
    def read_title(self, path):
        # Probe the file.
        info = worker.probe(path)
        # Lower-case every tag name (dict comprehension) and return the title or None.
        return {key.lower(): value for key, value in info['format'].get('tags', {}).items()}.get('title')

    # Scenario: the tags go into a new copy of the joined file; the original joined file, the video and audio streams stay as they were and no extra files appear. A failure means damaged media or stray sidecar files.
    def test_tags_are_written_into_the_joined_file_only_and_the_media_is_unchanged(self):
        # Both output types.
        for extension in ('.mkv', '.mp4'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Tag the joined file with the fake lookup.
                joined, result, before = self.tag(extension, found(None))
                # A new tagged file was made (the progress lines are shown if not).
                self.assertNotEqual(result, joined, self.lines)
                # It has the same file name, in the staging place.
                self.assertEqual(result.name, joined.name)
                # Its title tag is the catalog's title.
                self.assertEqual(self.read_title(result), 'Pilot')
                # The checked, untagged file is byte for byte as it was.
                self.assertEqual(joined.read_bytes(), before)          # the checked, untagged file is left as it was
                # The folder holds only that one file, so no sidecars were left.
                self.assertEqual(sorted(path.name for path in result.parent.iterdir()), [joined.name])  # no sidecars
                # Probe both files.
                original, tagged = worker.probe(joined), worker.probe(result)
                # Compare the video streams and then the audio streams.
                for kind in ('video', 'audio'):
                    # For each stream of this kind, take the codec and a size measure (frames read, else duration in time-base ticks).
                    pick = lambda movie: [(s['codec_name'], s.get('nb_read_frames') or s.get('duration_ts'))  # noqa: E731
                                          for s in movie['streams'] if s['codec_type'] == kind]
                    # The streams must be identical before and after tagging.
                    self.assertEqual(pick(original), pick(tagged))
                # MKV has a package hash helper.
                if extension == '.mkv':
                    # Get the function that hashes the media inside an MKV.
                    hashes = worker.matroska_package_tools()[2]
                    # The media hashes must match, proving only tags changed.
                    self.assertEqual(hashes(joined), hashes(result))
                # The worker must have said that it wrote the tags.
                self.assertTrue(any('Wrote the catalog tags' in line for line in self.lines))

    # Scenario: when the lookup finds nothing ('skipped') the joined file is published as it is. A failure means a pointless rewrite or a lost file.
    def test_a_lookup_that_adds_nothing_publishes_the_file_as_it_is(self):
        # Tag with a lookup that only says skipped.
        joined, result, _ = self.tag('.mkv', lambda *args: 'skipped')
        # The result is the very same file.
        self.assertEqual(result, joined)

    # Scenario: a lookup that raises (network down) or a tag writer that fails verification must not fail the join; the untagged file is published and the user is told. A failure means a join is lost because of tagging.
    def test_a_failing_lookup_or_writer_never_fails_the_join(self):
        # A lookup that always fails.
        def broken(*args):
            # Simulate a network error.
            raise ValueError('network down')
        # Run the tagging with the broken lookup.
        joined, result, _ = self.tag('.mkv', broken)
        # The untagged file is still the result.
        self.assertEqual(result, joined)
        # The user is told the file was published without the tags.
        self.assertTrue(any('published without them' in line for line in self.lines))
        # Make the tag writer fail its verification.
        with patch.object(worker.library, 'package', side_effect=ValueError('verification failed')):
            # Run the tagging with a lookup that works.
            joined, result, _ = self.tag('.mp4', found(None))
        # The untagged file is still the result.
        self.assertEqual(result, joined)

    # Scenario: a user's stop (Cancelled) raised during the lookup must pass through, not be hidden as a lookup failure. A failure means Stop is ignored at that step.
    def test_a_stop_is_not_swallowed(self):
        # A lookup that reports a stop.
        def stopped(*args):
            # Raise the stop signal.
            raise worker.job_control.Cancelled()
        # The stop must come out of the tagging step.
        with self.assertRaises(worker.job_control.Cancelled):
            # Run the tagging with the stopping lookup.
            self.tag('.mkv', stopped)


# Tests that read source text to prove the lookup is connected: the worker only looks up when the job asks, and the app reads the Keychain only when it needs to.
class WiredIn(unittest.TestCase):
    # The repository folder.
    ROOT = Path(__file__).resolve().parents[1]

    # Scenario: the worker source tests the 'lookup' job flag and skips nested joins. A failure means silent lookups or lookups inside nested joins.
    def test_a_join_looks_up_only_when_the_job_asks_and_is_not_a_nested_one(self):
        # The worker source as text; this test pins source text, so keep comments out of that statement.
        source = (self.ROOT / 'src' / 'engine' / 'remux_helper.py').read_text()
        # The pinned condition must be present.
        self.assertIn("if job.get('lookup') is True and not nested:", source)

    # Scenario: the app source reads the Keychain (the password store) for a join only when lookup is switched on. A failure means a needless password prompt.
    def test_the_keychain_is_read_for_a_join_only_when_lookup_is_on(self):
        # The app source as text; this test pins source text.
        app = (self.ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        # Cut out the CatalogNeed enum, which decides which jobs need catalog access.
        need = app[app.index('private enum CatalogNeed'):app.index('Free space where the joined file')]
        # It has a case for joins.
        self.assertIn('case "--join":', need)
        # The case checks that lookup is true.
        self.assertIn('job["lookup"] as? Bool == true', need)
        # The job is built with the lookup flag from the user's setting.
        self.assertIn('"lookup": JoinLookup.isOn(in: UserDefaults.standard)', app)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
