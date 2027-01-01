# A join's staging space: intermediate files are released once checked (#188, D-141), and the need is estimated stage
# by stage (#308, D-142).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on generated clips. Nothing here reads a recording of the owner's.
HOME and TMPDIR must be scratch folders when this runs."""
# Standard library imports: hashlib makes file checksums, io.StringIO captures printed text, json parses the check result, os for links and folder walks,
# Path for file paths, shutil for disk usage and clean-up, subprocess (unused here), sys for stderr and the import path, tempfile for scratch folders,
# threading and time to sample folder size in the background, unittest as the framework and patch to replace functions during a join.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import hashlib
# io.StringIO captures what the worker prints.
import io
# json.loads parses the MEEDYA_JOIN_CHECK line.
import json
# os.link makes a hard link, os.walk lists a folder tree and os.lstat reads file sizes without following links.
import os
# Path is the object-style file path.
from pathlib import Path
# shutil.disk_usage reports free space and shutil.rmtree deletes folders.
import shutil
# sys.path is edited next and sys.stderr shows the measured sizes.
import sys
# tempfile makes scratch folders.
import tempfile
# threading runs the folder-size sampler beside the join.
import threading
# time.sleep paces the sampler.
import time
# unittest supplies TestCase and the skip decorator.
import unittest
# patch swaps a function for a fake during one with-block.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path as well.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# exact_sections cuts and re-compresses the start of a section; its verify_section is wrapped to watch staging.
import exact_sections
# free_space answers whether a step may start (D-633).
import free_space
# join_space estimates the staging space a join needs and releases checked intermediate files (#188, D-141; #308, D-142).
import join_space
# media_fixtures holds the ffmpeg location shared by the tests.
import media_fixtures as media
# remux_helper is the worker program that runs joins.
import remux_helper as worker
# Helpers reused from the exact-sections tests: READY (tools installed), copy, make, run and sections_joined (a join of trimmed sections).
from test_exact_sections import READY, copy, make, run, sections_joined


# Tests for join_space.release_staged. They protect the rule that only a file inside the staging folder that is not a source may be deleted;
# a failure means a source file (the only good copy) could be removed.
class Guard(unittest.TestCase):
    # Runs before each test: a scratch folder with a staging folder and a source file.
    def setUp(self):
        # Create the scratch folder object.
        held = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(held.cleanup)
        # Keep its fully resolved path.
        self.folder = Path(held.name).resolve()
        # The staging folder, named like a real join's.
        self.staging = self.folder / '.meedya-join-x'
        # Create it with a cut-0 sub-folder.
        (self.staging / 'cut-0').mkdir(parents=True)
        # Path of the source clip.
        self.source = self.folder / 'source.mkv'
        # Give the source recognisable content to check it survives.
        self.source.write_bytes(b'the only good copy')

    # Scenario: an ordinary staged file is removed and reported as released. A failure means staging space is never given back.
    def test_a_staging_file_is_released(self):
        # A staged part file.
        part = self.staging / 'cut-0' / 'part.mkv'
        # Give it content.
        part.write_bytes(b'part')
        # The call reports that it removed the file.
        self.assertTrue(join_space.release_staged(part, self.staging, [self.source]))
        # The file is gone.
        self.assertFalse(part.exists())

    # Scenario: a source is never removed, whether named directly, by a symbolic link, a hard link, a path that climbs out, or when it lies inside the staging folder. A failure means data loss.
    def test_a_source_is_never_removed(self):
        # A whole clip used from its start is staged as the source itself.
        # The source itself is refused (a whole clip used from its start is staged as the source itself).
        self.assertFalse(join_space.release_staged(self.source, self.staging, [self.source]))
        # A file outside the staging folder is refused even without a source list.
        self.assertFalse(join_space.release_staged(self.source, self.staging))
        # Not through a link, another name for it inside the staging folder, or a path that climbs out.
        # A symbolic link inside the staging folder.
        link = self.staging / 'link.mkv'
        # Point it at the source.
        link.symlink_to(self.source)
        # A second name for the same file.
        hard = self.staging / 'hard.mkv'
        # Create a hard link, so both names are one file on disk.
        os.link(self.source, hard)
        # A path that starts inside staging but climbs back out to the source.
        climbing = self.staging / 'cut-0' / '..' / '..' / 'source.mkv'
        # Try each disguised name.
        for path in (link, hard, climbing):
            # Each must be refused, with the path shown if not.
            self.assertFalse(join_space.release_staged(path, self.staging, [self.source]), path)
        # A source that happens to lie inside the staging folder is kept as well.
        # A source that happens to lie inside the staging folder.
        inside = self.staging / 'inside.mkv'
        # Give it content.
        inside.write_bytes(b'kept')
        # It is kept because it is listed as a source.
        self.assertFalse(join_space.release_staged(inside, self.staging, [inside]))
        # The original source still holds its content.
        self.assertEqual(self.source.read_bytes(), b'the only good copy')
        # The hard link, the symbolic link and the inside source are all still there.
        self.assertTrue(hard.exists() and link.is_symlink() and inside.exists())

    # Scenario: folders and missing paths are not removed. A failure means a whole folder could be deleted.
    def test_nothing_but_a_file_is_removed(self):
        # A folder is refused.
        self.assertFalse(join_space.release_staged(self.staging / 'cut-0', self.staging))
        # A path that does not exist is refused.
        self.assertFalse(join_space.release_staged(self.staging / 'missing', self.staging))
        # The folder is still there.
        self.assertTrue((self.staging / 'cut-0').is_dir())


# Helper: the SHA-256 checksum of a file's bytes as hex text, used to prove a source was not changed.
def digest(path):
    # Read the file, hash it and return the hex digits.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Helper: copy a clip into an MKV that has two chapters, 'First' (0 to 2 s) and 'Second' (2 s to 4 s), and return the path.
def with_chapters(clip, path):
    # Path of the FFmpeg metadata file that describes the chapters.
    listing = path.with_suffix('.ffmeta')
    # Write the metadata header and two chapters with a millisecond timebase (1/1000).
    listing.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={start + 2000}\ntitle={name}\n'
        for start, name in ((0, 'First'), (2000, 'Second'))), encoding='utf-8')
    # Copy the streams and take the chapters from the second input (-map_chapters 1); -fflags +bitexact keeps the file reproducible.
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-f', 'ffmetadata', '-i', listing, '-map', '0',
        '-map_chapters', '1', '-c', 'copy', '-fflags', '+bitexact', path)
    # Hand back the new file.
    return path


# Tests that run real joins and watch what happens to the staging files. Skipped without FFmpeg with x265 and MKVToolNix.
# They protect that intermediates are released once checked and sources stay; a failure means wasted disk space or damaged sources.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Releases(unittest.TestCase):
    # Scenario: join three sections of two chaptered clips and record what exists at each stage: sections are written and checked without the joined video, no section is rewritten for chapters, copies are gone before the append, chapters are right and sources are unchanged. A failure means staging space is not released or sources change.
    def test_intermediates_go_once_checked_and_sources_stay(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Its resolved path.
            folder = Path(held).resolve()
            # Two clips, each remuxed into an MKV with two chapters.
            first, second = (with_chapters(make(folder / f'{n}.mp4', n), folder / f'{n}.mkv') for n in (0, 1))
            # Checksums of both sources, to prove they are unchanged at the end.
            before = {path: digest(path) for path in (first, second)}
            # Events recorded while the join runs.
            seen = []
            # Keep the real functions so the wrappers can call them.
            real_run, real_verify = worker.run, exact_sections.verify_section

            # Wrapper for the worker's run function: records what exists when a section is being written, when chapters are rewritten and when a concat starts, then runs the real command.
            def noted(*args):
                # The last argument of a command is its output file.
                last = Path(str(args[-1]))
                # A command that reads a section's video part and writes into a cut folder is a section being written.
                if any(str(a).endswith('parts/video.mkv') for a in args[:-1]) and last.parent.name.startswith('cut-'):
                    # The section's parts folder.
                    parts = last.parent / 'parts'
                    # Record whether the tail copies exist beside it (they should not).
                    seen.append(('writing', (parts / 'tail.mkv').exists(), (parts / 'tail-setup' / 'tail.mkv').exists()))
                # A command writing a with-chapters file is a rewrite to add chapters.
                if str(args[-1]).endswith('with-chapters.mkv'):
                    # Record which folder it happened in.
                    seen.append(('rewrite', Path(str(args[-1])).parent.name))
                # A concat command appends sections.
                if '-f' in args and 'concat' in args:
                    # Record it.
                    seen.append(('concat',))
                # Run the real command.
                return real_run(*args)

            # Wrapper for the section check: records which part files exist when the check runs, then runs the real check.
            def verified(host, source, movie, packets, planned, made):
                # The section's parts folder.
                parts = made['parts']
                # Record whether the video, tail and tail-setup files exist.
                seen.append(('check', (parts / 'video.mkv').exists(), (parts / 'tail.mkv').exists(),
                             (parts / 'tail-setup' / 'tail.mkv').exists()))
                # Run the real check.
                return real_verify(host, source, movie, packets, planned, made)

            # Lists of the section files present when the append starts.
            appended = []
            # Keep the real append function.
            real_append = worker.append_join_clips

            # Wrapper for the append: records which cut-*/ MKV files exist at that moment, then runs the real append.
            def appending(sources, output, *args, **kwargs):
                # The attempt folder holding the sections.
                attempt = Path(output).parent
                # Record the section files, relative to the attempt folder.
                appended.append(sorted(str(p.relative_to(attempt)) for p in attempt.glob('cut-*/*.mkv')))
                # Run the real append.
                return real_append(sources, output, *args, **kwargs)

            # Install all three wrappers for the join.
            with patch.object(worker, 'run', noted), patch.object(exact_sections, 'verify_section', verified), \
                    patch.object(worker, 'append_join_clips', appending):
                # Join three sections: the whole first clip, the second from frame 33 and the first from frame 1 to 60; text is the worker's output.
                text = sections_joined([(first, None, None), (second, 33, None), (first, 1, 60)],
                                       folder / 'joined.mkv')
            # The re-compressed starts were checked and matched.
            self.assertIn('re-compressed pictures match', text)
            # The section was written with neither tail beside it, and checked without the joined video.
            # A section was written with neither tail beside it.
            self.assertIn(('writing', False, False), seen)
            # And checked without the joined video, tail or setup copy.
            self.assertIn(('check', False, False, False), seen)
            # No section was written a second time to give it its chapters.
            self.assertEqual([entry for entry in seen if entry[0] == 'rewrite' and entry[1].startswith('cut-')], [])
            # A cut section that was copied for MKVToolNix was gone before the append; the re-compressed one is there.
            # At the append only the re-compressed section remains; the copied one was already released.
            self.assertEqual(appended[0], ['cut-1/1.mkv'])
            # The chapter titles of the joined file.
            names = [chapter['tags']['title'] for chapter in worker.probe(folder / 'joined.mkv')['chapters']]
            # Three sections, each with its two chapters in order.
            self.assertEqual(names, ['First', 'Second'] * 3)
            # The sources are byte for byte unchanged.
            self.assertEqual({path: digest(path) for path in before}, before)
            # No staging folder is left behind.
            self.assertEqual(sorted(p.name for p in folder.glob('.meedya-*')), [])

    # Scenario: force the MKVToolNix append to fail so FFmpeg's append is used; at verification only the section and the joined file remain. A failure means copies stay on disk.
    def test_ffmpeg_append_releases_its_own_copies_and_the_setup_copies(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Its resolved path.
            folder = Path(held).resolve()
            # Two plain clips.
            first, second = (make(folder / f'{n}.mp4', n) for n in (0, 1))
            # Checksums of the sources.
            before = {path: digest(path) for path in (first, second)}
            # Keep the real functions.
            real_append, real_verify = worker.append_join_clips, worker.verify_join_output
            # The MKV files present when verification starts.
            held_files = []

            # Wrapper for the append: fail the MKVToolNix attempt, allow FFmpeg's.
            def append(sources, output, mkvmerge, *args, **kwargs):
                # The MKVToolNix attempt.
                if mkvmerge:
                    # Force it to fail so the join falls back to FFmpeg.
                    raise RuntimeError('forced')
                # Run the real FFmpeg append.
                return real_append(sources, output, mkvmerge, *args, **kwargs)

            # Wrapper for the final verification: record which MKV files exist, then run the real check.
            def verify(sources, output, *args, **kwargs):
                # The attempt folder.
                attempt = Path(output).parent
                # Record every MKV under it, relative to the attempt folder.
                held_files.append(sorted(str(p.relative_to(attempt)) for p in attempt.rglob('*.mkv')))
                # Run the real check.
                return real_verify(sources, output, *args, **kwargs)

            # Install both wrappers.
            with patch.object(worker, 'append_join_clips', append), patch.object(worker, 'verify_join_output', verify):
                # Join the first clip whole and the second from frame 26.
                sections_joined([(first, None, None), (second, 26, None)], folder / 'joined.mkv')
            # Verification compares the joined file with the sections; no other copy is left beside them.
            # At verification only the cut section and the joined file exist.
            self.assertEqual(held_files[0], ['cut-1/1.mkv', 'joined.mkv'])
            # The sources are unchanged.
            self.assertEqual({path: digest(path) for path in before}, before)

# GB is one decimal gigabyte, the unit of the sizes in the estimator tests.
GB = 1000 ** 3


# Helper: describe one join section of the given size in GB, how its start is cut, whether a setup-data copy is needed and any extra fields.
def section(size, method='keyframe', cut=True, needs_copy=True, **more):
    # Build the Section record the estimator takes.
    return join_space.Section(size=size * GB, cut=cut, method=method, needs_copy=needs_copy, **more)


# Helper: run the estimator for one attempt and return (busiest-stage need in GB without the safety pad, the stage's name, the finished file size in GB).
def busiest(sections, quicktime=False, mkvtoolnix=True, opus=False):
    # Ask the estimator; quicktime means an MP4 or MOV output, mkvtoolnix means that tool is available and opus means Opus sound.
    needed, stage, finished = join_space.estimate([sections], quicktime, mkvtoolnix, opus)
    # Remove the fixed pad and convert to GB rounded to one decimal.
    return round((needed - join_space.PAD) / GB, 1), stage, round(finished / GB, 1)


# Tests of the staging space estimator (#308, D-142). They protect that the need is estimated stage by stage and is neither too small (a join runs out of space)
# nor huge (a join is refused for no reason); a failure means a wrong estimate.
class Estimator(unittest.TestCase):
    """Sizes in GB. Copies and the joined file are counted two per cent larger."""

    # Helper: the value must be at least the wanted size and at most 2.5 percent above it (copies and the joined file count 2 percent more).
    def near(self, value, wanted):
        # Chained comparison; the values are shown if it fails.
        self.assertTrue(wanted <= value <= wanted * 1.025, (value, wanted))

    # Scenario: three whole 10 GB clips to MKV need about 60 GB and a 30 GB result. A failure means whole-clip joins are mis-estimated.
    def test_a_whole_clip_mkv_join(self):
        # With setup data to add: the copies and the joined file; FFmpeg's append needs the same.
        # With setup data to add: the copies and the joined file are held together.
        size, stage, finished = busiest([section(10, 'copy', cut=False)] * 3)
        # About 60 GB.
        self.near(size, 60)
        # The finished file is 30 GB.
        self.assertEqual(finished, 30)
        # Nothing to add: FFmpeg's append (its clip copies and the joined file) is the larger stage.
        size, stage, _ = busiest([section(10, 'copy', cut=False, needs_copy=False)] * 3)
        # Still about 60 GB.
        self.near(size, 60)
        # The busiest stage is FFmpeg's append.
        self.assertIn('FFmpeg', stage)

    # Scenario: keyframe cuts keep their sections while FFmpeg's fallback may still be needed, so the need is about 90 GB. A failure means the estimate ignores the fallback.
    def test_keyframe_cuts_keep_the_sections_while_ffmpeg_can_still_be_needed(self):
        # Three 10 GB keyframe-cut sections.
        size, stage, _ = busiest([section(10)] * 3)
        # About 90 GB.
        self.near(size, 90)

    # Scenario: re-compressed starts cannot fall back to FFmpeg, so cuts are released and the need falls to about 60 GB; a single huge section dominates the stage. A failure means over- or under-estimating.
    def test_recompressed_starts_release_the_cuts_and_cannot_fall_back(self):
        # One keyframe section and two re-compressed ones with 1 GB of extra work each.
        parts = [section(10, 'keyframe'), section(10, 'recompress', extra=GB), section(10, 'recompress', extra=GB)]
        # Estimate.
        size, stage, _ = busiest(parts)
        # About 60 GB.
        self.near(size, 60)
        # The busiest stage is the append.
        self.assertEqual(stage, 'appending the sections')
        # One section is much the largest: building it is the busiest stage, not four times every one of them.
        # One section is much the largest (40 GB between two 1 GB ones).
        size, stage, _ = busiest([section(1, 'recompress'), section(40, 'recompress'), section(1, 'recompress')])
        # Building the big section is the busiest stage (about 84 GB), not four times every section.
        self.near(size, 84)
        # A single 40 GB section with extra work needs exactly 81 GB at its cutting stage.
        self.assertEqual(busiest([section(40, 'recompress', extra=GB)])[:2], (81.0, 'cutting section 1 of 1'))

    # Scenario: without MKVToolNix the sections must be kept for FFmpeg's append, so about 90 GB. A failure means the fallback space is forgotten.
    def test_without_mkvtoolnix_or_with_reordered_tracks(self):
        # Three keyframe sections with MKVToolNix unavailable.
        size, stage, _ = busiest([section(10, needs_copy=False)] * 3, mkvtoolnix=False)
        # About 90 GB.
        self.near(size, 90)

    # Scenario: for Opus sound FFmpeg's append is not a fallback, so the need is about 60 GB. A failure means Opus joins are over-estimated.
    def test_opus_cuts_do_not_count_ffmpegs_append(self):
        # Three rewritten sections with Opus sound.
        size, stage, _ = busiest([section(10, needs_copy=False, rewrite=True)] * 3, opus=True)
        # About 60 GB.
        self.near(size, 60)

    # Scenario: converted sound and paired tracks (layers of 10 and 12 GB) add their copies, so the finished file is 24 GB and the need exceeds 88 GB. A failure means those copies are not counted.
    def test_converted_sound_and_paired_tracks_add_their_copies(self):
        # Two sections with extra layers.
        size, _, finished = busiest([section(10, needs_copy=False, layers=(10 * GB, 12 * GB))] * 2)
        # Two sections of 12 GB make a 24 GB result.
        self.assertEqual(finished, 24)
        # The need exceeds the sum of both sections' sizes twice and the result twice.
        self.assertGreater(size, 20 + 20 + 24 + 24)

    # Scenario: an MP4 or MOV output needs about 120 GB for three 10 GB lead-in sections and names MP4 as the stage. A failure means QuickTime joins are mis-estimated.
    def test_mp4(self):
        # Three lead-in sections with a QuickTime output.
        size, stage, _ = busiest([section(10, 'lead_in')] * 3, quicktime=True)
        # The kept sections, the joined file and the export: the export is not rewritten for web use (#808).
        self.near(size, 91.8)
        # The stage is named for MP4.
        self.assertIn('MP4', stage)

    # Scenario: when a join may be made again (a second attempt), the need is the largest single stage of any attempt, never their sum. A failure means space is double counted and joins are refused.
    def test_the_need_is_the_largest_stage_of_any_attempt_never_their_sum(self):
        # First attempt: two re-compressed sections.
        first = [section(10, 'recompress')] * 2
        # Second attempt: two keyframe sections.
        second = [section(10)] * 2
        # Estimate with both attempts.
        needed, stage, finished = join_space.estimate([first, second], False, True, False)
        # The need of each attempt on its own.
        alone = [join_space.estimate([attempt], False, True, False)[0] for attempt in (first, second)]
        # The combined need equals the larger one.
        self.assertEqual(needed, max(alone))
        # The stage is described as the join being made again.
        self.assertIn('made again', stage)

    # Scenario: the real job that was wrongly refused as needing 322 GB (#308), a total of about 36 GB in three sections with two re-compressed starts, now needs between 100 and 130 GB. A failure means the old over-estimate is back.
    def test_the_job_that_was_refused(self):
        """About 36 GB kept, three sections, two re-compressed starts, MKV: refused as needing 322 GB (#308)."""
        # The first attempt: re-compressed starts.
        recompressed = [section(14, 'keyframe'), section(12, 'recompress', extra=GB), section(10, 'recompress', extra=GB)]
        # The second attempt: keyframe cuts.
        keyframes = [section(14), section(12), section(10)]
        # Estimate both attempts for an MKV output.
        needed = join_space.estimate([recompressed, keyframes], False, True, False)[0]
        # The need is between 100 and 130 GB (the figure in GB is shown if not).
        self.assertTrue(100 * GB < needed < 130 * GB, needed / GB)

    # Scenario: the message shown before a join says what space is needed and, when space is short, what helps. A failure means unclear or missing advice.
    def test_the_words_before_a_join(self):
        # A report with plenty of space free.
        enough = join_space.report(100 * GB, 'appending the sections', 36 * GB, 500 * GB, '/')
        # It states the need.
        self.assertIn('Space for this join: about 100 GB', enough)
        # It names the drive for the root path.
        self.assertIn("this Mac's own drive", enough)
        # It states the finished size.
        self.assertIn('The finished file will be about 36 GB', enough)
        # A report with only 50 GB free and an 80 GB keyframe-only alternative.
        short = join_space.report(100 * GB, 'appending the sections', 36 * GB, 50 * GB, '/', 80 * GB)
        # Phrases a shortage message must contain.
        for words in ('Not enough free space', '50 GB is free', 'while appending the sections', 'Save to',
                      'keyframe', 'about 80 GB'):
            # Each must be present.
            self.assertIn(words, short)
        # D-633: short of room now, but macOS expects to clear enough: it goes ahead and says so.
        relies = join_space.report(115 * GB, 'x', GB, 92 * GB, '/', expected=81 * GB)
        for words in ('Space for this join', '92 GB is free now', 'about 81 GB more', 'iCloud', 'stops'):
            self.assertIn(words, relies)
        # Still not enough with it: both figures and what is kept back are named.
        refused = join_space.report(200 * GB, 'x', GB, 92 * GB, '/', expected=81 * GB)
        for words in ('Not enough free space', '92 GB is free now', 'about 81 GB more', '15 GB is kept free'):
            self.assertIn(words, refused)
        # The keyframe suggestion is not offered when it would not save space.
        self.assertNotIn('keyframe', join_space.report(100 * GB, 'x', GB, GB, '/', 100 * GB))


# Helper: the disk space actually used by every file under a folder, counting each file once even if it has several names (in bytes).
def allocated(folder):
    # A running total and the set of file numbers (inodes) already counted.
    total, seen = 0, set()
    # Walk every sub-folder.
    for where, _, files in os.walk(folder):
        # Look at each file.
        for name in files:
            # A file can vanish while the walk runs.
            try:
                # Read its details without following a symbolic link.
                found = os.lstat(os.path.join(where, name))
            # It vanished or cannot be read.
            except OSError:
                # Skip it.
                continue
            # Count a hard-linked file only once.
            if found.st_ino not in seen:
                # Remember its inode number.
                seen.add(found.st_ino)
                # st_blocks counts 512-byte blocks actually allocated on disk.
                total += found.st_blocks * 512
    # Return the sum.
    return total


# Tests that compare the estimate with the real peak staging use of joins of generated clips (about 40 MB each). Skipped without FFmpeg with x265 and MKVToolNix.
# They protect that the estimate is never below the real peak and not wildly above it; a failure means a join could run out of space or be refused unnecessarily.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Measured(unittest.TestCase):
    """The estimate against the peak of real joins of generated clips (about 40 MB each)."""

    # Make the sample clips once for the whole class because making them is slow.
    @classmethod
    def setUpClass(cls):
        # A scratch folder object.
        held = tempfile.TemporaryDirectory()
        # Delete it when the class has finished.
        cls.addClassCleanup(held.cleanup)
        # Keep its resolved path.
        cls.folder = Path(held.name).resolve()
        # The two ordinary clips.
        clips = []
        # Make two clips that differ by their noise seed.
        for seed in (0, 1):
            # Path of this clip.
            path = cls.folder / f'{seed}.mkv'
            # A 20 second noisy 640x360 x265 video at about 16 Mbit a second (so it is large) with a key frame every 50 frames, plus AC-3 noise audio.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=20',
                '-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={seed + 3}:d=20', '-vf',
                'noise=alls=40:allf=t,format=yuv420p', '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast',
                '-b:v', '16M', '-x265-params', 'log-level=none:keyint=50:min-keyint=50:scenecut=0:bframes=3:open-gop=1:'
                'vbv-maxrate=20000:vbv-bufsize=20000', '-c:a', 'ac3', path)
            # Remember the clip.
            clips.append(path)
        # A clip whose first half is nearly still and whose second half is busy, so that its average bit rate is far
        # below what a section cut from the busy half needs (review A of 4 December 2026).
        # Path of the clip whose second half is busy.
        busy = cls.folder / 'busy.mkv'
        # Build a clip whose first 20 seconds are plain grey and whose next 20 are noisy, joined with a concat filter, with 40 seconds of audio.
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=640x360:r=25:d=20',
            '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=20', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:seed=9:d=40',
            '-filter_complex', '[1:v]noise=alls=60:allf=t,format=yuv420p[n];[0:v]format=yuv420p[g];[g][n]concat=n=2:v=1:a=0[v]',
            '-map', '[v]', '-map', '2:a', '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast', '-b:v', '16M',
            '-x265-params', 'log-level=none:keyint=50:min-keyint=50:scenecut=0:bframes=3:open-gop=1:vbv-maxrate=20000:vbv-bufsize=20000',
            '-c:a', 'ac3', busy)
        # Keep the busy clip's path.
        cls.busy = busy
        # Keep the ordinary MKV clips.
        cls.mkv = clips
        # Copy each MKV into an MP4 (hvc1 tag so QuickTime accepts the HEVC).
        cls.mp4 = [copy(path, path.with_suffix('.mp4'), '-tag:v', 'hvc1') for path in clips]

    # Helper: join the clips with the given trims while sampling the staging folder size; return (peak bytes, attempts, estimate arguments, first need, printed text).
    def join(self, name, clips, trims, extension='.mkv', patches=()):
        """Run a join, measuring the most the staging folder held. Returns (peak, attempts, needed, printed)."""
        # A folder for this join.
        out = self.folder / name
        # Create it.
        out.mkdir()
        # Delete it after the test.
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        # The peak size (in a list so inner functions can change it), a flag to stop the sampler, and the first estimate call.
        peak, done, seen = [0], threading.Event(), {}

        # Record the larger of the old peak and the folder's current allocated size.
        def sample():
            # Take the measurement.
            peak[0] = max(peak[0], allocated(out))

        # Sampler loop run in a thread: measure about every 10 milliseconds until told to stop.
        def poll():
            # Until the join has ended.
            while not done.is_set():
                # Take a measurement.
                sample()
                # Pause a hundredth of a second.
                time.sleep(0.01)

        # Keep the real functions the wrappers call.
        real_run, real_release, real_estimate = worker.run, join_space.release_staged, join_space.estimate

        # Wrapper for running a tool: measure the folder right after each tool finishes.
        def measured_run(*args):
            # try/finally so the measurement happens even if the tool fails.
            try:
                # Run the tool.
                return real_run(*args)
            # Always measure.
            finally:
                # Take a measurement.
                sample()

        # Wrapper for releasing staged files: measure just before the release.
        def measured_release(*args, **kwargs):
            # Take a measurement.
            sample()
            # Release the file.
            return real_release(*args, **kwargs)

        # Wrapper for the estimator: remember its first inputs and result.
        def noted(attempts, *args, **named):
            # Run the real estimator.
            result = real_estimate(attempts, *args, **named)
            # Keep only the first call's attempts, arguments and need.
            seen.setdefault('first', (attempts, args, result[0]))
            # Return the estimate unchanged.
            return result

        # These clips' FFmpeg AC-3 cannot be appended by MKVToolNix. The earlier way, with prepared copies, is a
        # fallback that the figure shown does not cover and that is taken only when there is room for it (D-638), so
        # here the drive is taken to have the figure's room and no more: the join must still be made within it.
        real_room = worker.require_room

        def as_shown(folder, more, doing):
            if doing == 'joining from prepared copies':
                raise worker.NoRoom('No room beyond the figure shown.')
            return real_room(folder, more, doing)

        # A background thread that runs the sampler.
        thread = threading.Thread(target=poll)
        # Start it.
        thread.start()
        # try/finally so the sampler is always stopped.
        try:
            # Install the three wrappers.
            with patch.object(worker, 'run', measured_run), patch.object(join_space, 'release_staged', measured_release), \
                    patch.object(join_space, 'estimate', noted), patch.object(worker, 'require_room', as_shown):
                # Start any extra patches the test asked for.
                for item in patches:
                    # Activate it.
                    item.start()
                # try/finally so the extra patches are always undone.
                try:
                    # Run the join of the trimmed sections to out/joined.<ext>.
                    text = sections_joined([(clip, *trim) for clip, trim in zip(clips, trims)],
                                           out / ('joined' + extension))
                # Always undo the extra patches.
                finally:
                    # Go through them again.
                    for item in patches:
                        # Deactivate it.
                        item.stop()
        # Always stop the sampler.
        finally:
            # Tell the sampler to stop.
            done.set()
            # Wait for the sampler to end.
            thread.join()
        # Return the peak, the first estimate's three parts and the printed text.
        return (peak[0], *seen['first'], text)

    # Helper: the estimate must be at least the measured peak and at most 1.3 times it plus the pad and 16 MB.
    def bounded(self, peak, estimate):
        # A line saying both figures in megabytes.
        said = f'measured {peak / 1e6:.0f} MB, estimated {estimate / 1e6:.0f} MB'
        # Show it in the test log.
        print(said, file=sys.stderr)
        # The estimate must not be below the real peak (a join could run out of space).
        self.assertLessEqual(peak, estimate, said)
        # And must not be far above it (a join would be refused for no reason).
        self.assertLessEqual(estimate, 1.3 * peak + join_space.PAD + 16e6, said)

    # Helper: three clips from two, first-second-first, so a join has three sections.
    def clips_for(self, pair):
        # Pick them in that order.
        return [pair[0], pair[1], pair[0]]

    # Start and end frames for three sections that begin on key frames (every 50th frame).
    KEYFRAMES = ((1, 250), (51, 450), (251, None))
    # Start and end frames for sections that begin between key frames, so the starts must be re-compressed.
    BETWEEN = ((1, 250), (73, 450), (262, None))
    # Three whole clips with no trimming.
    WHOLE = ((None, None),) * 3

    # Scenario: join three whole MKV clips and compare the estimate with the real peak. A failure means a wrong estimate for whole-clip joins.
    def test_mkv_whole_clips(self):
        # Run the join and measure.
        peak, _, _, needed, _ = self.join('whole', self.clips_for(self.mkv), self.WHOLE)
        # The estimate must bound the peak.
        self.bounded(peak, needed)

    # Scenario: the same comparison for sections cut at key frames. A failure means a wrong estimate for keyframe cuts.
    def test_mkv_keyframe_cuts(self):
        # Run the join and measure.
        peak, _, _, needed, _ = self.join('keys', self.clips_for(self.mkv), self.KEYFRAMES)
        # The estimate must bound the peak.
        self.bounded(peak, needed)

    # Scenario: sections that start between key frames are re-compressed; the first attempt's own stages are compared with the peak. A failure means a wrong estimate for exact starts.
    def test_mkv_recompressed_starts(self):
        # Run the join and measure.
        peak, attempts, args, needed, text = self.join('exact', self.clips_for(self.mkv), self.BETWEEN)
        # Two re-compressed starts were checked.
        self.assertEqual(text.count('re-compressed pictures match'), 2)
        # The join succeeded the first time; its own stages are compared, and the whole need covers them.
        # The join succeeded the first time, so its own attempt's estimate must bound the peak.
        self.bounded(peak, join_space.estimate(attempts[:1], *args)[0])
        # And the whole need, which also covers a second attempt, bounds it too.
        self.assertLessEqual(peak, needed)

    # Scenario: force the MKVToolNix append to fail so the join is made again with FFmpeg; the estimate must still bound the peak. A failure means fallback runs outgrow the estimate.
    def test_mkv_made_again_with_ffmpeg(self):
        # Keep the real append function.
        real_append = worker.append_join_clips

        # Wrapper: fail the MKVToolNix attempt and allow FFmpeg's.
        def append(sources, output, mkvmerge, *args, **kwargs):
            # The MKVToolNix attempt.
            if mkvmerge:
                # Force it to fail.
                raise RuntimeError('forced')
            # Run the real FFmpeg append.
            return real_append(sources, output, mkvmerge, *args, **kwargs)

        # Run the join with the wrapper installed. The estimate is for the worst case, in which FFmpeg's append copies
        # every section first (a part it cannot read as it is, or a join made again from copies); since #519 item 6
        # parts that qualify are read as they are, so the copies are forced here.
        peak, _, _, needed, text = self.join('again', self.clips_for(self.mkv), self.BETWEEN,
                                             patches=[patch.object(worker, 'append_join_clips', append),
                                                      patch.object(worker, 'concat_can_read', lambda *a: False)])
        # The worker said it joined again.
        self.assertIn('Joining again', text)
        # And that it used FFmpeg's stream copy.
        self.assertIn('FFmpeg stream copy', text)
        # The estimate must bound the peak.
        self.bounded(peak, needed)

    # Scenario: three whole MP4 clips to an MP4 output. A failure means a wrong estimate for MP4 whole-clip joins.
    def test_mp4_whole_clips(self):
        # Run the join and measure.
        peak, _, _, needed, _ = self.join('mp4-whole', self.clips_for(self.mp4), self.WHOLE, '.mp4')
        # The estimate must bound the peak.
        self.bounded(peak, needed)

    # Scenario: three MP4 clips with starts between key frames to an MP4 output. A failure means a wrong estimate for MP4 cuts.
    def test_mp4_cuts(self):
        # Run the join and measure.
        peak, _, _, needed, _ = self.join('mp4-cuts', self.clips_for(self.mp4), self.BETWEEN, '.mp4')
        # The estimate must bound the peak.
        self.bounded(peak, needed)

    # Start and end frames that take the busy second half of the busy clip.
    BUSY = ((501, 900), (601, 950), (551, None))

    # Scenario: sections cut from a busy stretch of a clip whose average bit rate is low are not under-estimated (review A, 4 December 2026). A failure means such joins can run out of space.
    def test_sections_from_a_busy_stretch_are_not_under_estimated(self):
        """Review A: the average bit rate of this clip is far below that of its second half, which the sections come from."""
        # Only the MKV case is tried (a one-item loop).
        for extension, clips in (('.mkv', [self.busy, self.mkv[0], self.busy]),):
            # Two cutting styles: starts on key frames and starts between key frames.
            for name, trims in (('keyframes', ((501, 900), (51, 450), (751, None))), ('exact', ((513, 900), (73, 450), (762, None)))):
                # Report each separately.
                with self.subTest(extension=extension, trims=name):
                    # Run the join and measure.
                    peak, attempts, args, needed, _ = self.join(f'busy-{name}', clips, trims, extension)
                    # The first attempt's estimate bounds the peak.
                    self.bounded(peak, join_space.estimate(attempts[:1], *args)[0])
                    # The whole need bounds it too.
                    self.assertLessEqual(peak, needed)

    # Scenario: with free space of only four times the clips plus the pad the join still runs, because the new estimate is far smaller than the old check. A failure means joins are refused with plenty of room.
    def test_a_join_that_fits_is_not_refused(self):
        """Free space of four times the clips, all told, is plenty for this job; the old check asked far more."""
        # The combined size of both source clips.
        final = sum(path.stat().st_size for path in self.mkv)
        # The real disk usage figures, used as a template.
        usage = shutil.disk_usage(self.folder)

        # Fake disk-usage function reporting only four clips' worth of free space plus the pad, less what the join has already used.
        def limited(folder):
            # Copy the template with a smaller free-space figure, never below zero.
            return usage._replace(free=max(4 * final + join_space.PAD - allocated(self.folder / 'fits'), 0))

        # Run the join with the limited disk; if it was refused the job would exit and the test fail.
        self.join('fits', self.clips_for(self.mkv), self.BETWEEN,
                  patches=[patch.object(worker.shutil, 'disk_usage', limited)])


# Tests of joins that run short of disk space. Skipped without FFmpeg with x265 and MKVToolNix.
# They protect that a shortage is said before anything is written, or stops the job cleanly with the sources unchanged and no leftovers; a failure means half-written output or damaged sources.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class LowSpace(unittest.TestCase):
    # Runs before each test: two small clips and the output path.
    def setUp(self):
        # Create the scratch folder object.
        held = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(held.cleanup)
        # Keep its resolved path.
        self.folder = Path(held.name).resolve()
        # Make two small clips.
        self.clips = [make(self.folder / f'{n}.mp4', n) for n in (0, 1)]
        # Checksums of the clips, to prove they are unchanged.
        self.before = [digest(path) for path in self.clips]
        # Where the joined file would go.
        self.output = self.folder / 'joined.mkv'

    # Helper: run a join that must stop, with plenty of space until a tool matching free_after has run (or none at all if free_after is None); checks the clean-up and returns the printed text.
    def stopped(self, free_after, trims, patches=()):
        """Run a join whose drive has room until free_after(command) is true of a tool that was run."""
        # Real disk figures as a template, and a list that becomes non-empty once space 'runs out'.
        usage, full = shutil.disk_usage(self.folder), []
        # Keep the real run function.
        real = worker.run

        # Wrapper for running a tool: run it, then, if it matches free_after, mark the disk as full.
        def watching(*args):
            # Run the tool.
            result = real(*args)
            # If this tool is the trigger.
            if free_after is not None and free_after(list(map(str, args))):
                # Mark the disk as full.
                full.append(True)
            # Return the tool's result.
            return result

        # Fake disk-usage function: 1000 bytes free once full (or from the start when free_after is None), otherwise a huge amount.
        def disk(folder):
            # Copy the template with the chosen free figure.
            return usage._replace(free=1000 if full or free_after is None else 10 ** 12)

        # Buffer for printed text.
        printed = io.StringIO()
        # The job with the given trims.
        job = {'sources': list(map(str, self.clips)), 'destination': str(self.output), 'trims': trims}
        # Patches: the run wrapper, the fake disk, no real run log, no failure screen, failures printed as text, output captured, plus the caller's patches.
        started = [patch.object(worker, 'run', watching), patch.object(worker.shutil, 'disk_usage', disk),
                   patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'),
                   patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')),
                   patch('sys.stdout', printed), *patches]
        # Start every patch.
        for item in started:
            # Activate it.
            item.start()
        # try/finally so the patches are undone even if the join raises.
        try:
            # The job must stop with SystemExit.
            with self.assertRaises(SystemExit):
                # Run the join.
                worker.run_join_job(job)
        # Always undo the patches.
        finally:
            # Undo in reverse order.
            for item in reversed(started):
                # Deactivate it.
                item.stop()
        # No output file may be left.
        self.assertFalse(self.output.exists())
        # No hidden staging folder may be left.
        self.assertEqual(sorted(p.name for p in self.folder.iterdir() if p.name.startswith('.')), [])
        # The sources are unchanged.
        self.assertEqual([digest(path) for path in self.clips], self.before)
        # Return what was printed.
        return printed.getvalue()

    # Scenario: with too little space from the start the job says so before writing anything, with the busiest point, the finished size and what helps. A failure means a late or unclear failure.
    def test_it_is_said_before_anything_is_written(self):
        # Run with no space at all and the second clip starting at frame 33.
        text = self.stopped(None, [{}, {'start': '33', 'unit': 'frames'}])
        # Phrases the message must contain.
        for words in ('Not enough free space beside the destination', 'busiest point', 'The finished file', 'What helps',
                      'keyframe', 'Save to'):
            # Each must be present.
            self.assertIn(words, text)
        # No empty 'using' figure may appear.
        self.assertNotIn('using 0:', text)

    # Scenario: space that runs out while a section is cut stops the job before the append, says files are unchanged and does not try again. A failure means a half-built join or a pointless retry.
    def test_space_that_goes_while_cutting_stops_before_the_append(self):
        # Space runs out right after cut-1/1.mkv is written; the second clip starts at frame 26.
        text = self.stopped(lambda args: args[-1].endswith('cut-1/1.mkv'), [{}, {'start': '26', 'unit': 'frames'}])
        # The message says space ran out.
        self.assertIn('Not enough free space left', text)
        # It reassures the user.
        self.assertIn('Your files are unchanged', text)
        # The append never started.
        self.assertNotIn('Appending with', text)
        # No second attempt was made.
        self.assertNotIn('Joining again', text)

    # Scenario: running out of space during a re-compressed start is not retried. A failure means a retry loop on a full disk.
    def test_space_that_goes_during_an_exact_start_is_not_tried_again(self):
        # Space runs out right after the re-compressed section is written (starts at frame 33, between key frames).
        text = self.stopped(lambda args: args[-1].endswith('cut-1/1.mkv'), [{}, {'start': '33', 'unit': 'frames'}])
        # The message says space ran out.
        self.assertIn('Not enough free space left', text)
        # No second attempt was made.
        self.assertNotIn('Joining again', text)

    # Scenario: force the MKVToolNix append to fail and let space run out; FFmpeg's append must not be started without room, and the message says so. A failure means FFmpeg fills the disk.
    def test_space_that_goes_before_ffmpegs_append(self):
        # Becomes non-empty once the MKVToolNix attempt has failed.
        full = []

        # Wrapper for the append.
        def append(sources, output, mkvmerge, *args, **kwargs):
            # The MKVToolNix attempt.
            if mkvmerge:
                # Mark the disk as full.
                full.append(True)
                # Fail the attempt.
                raise RuntimeError('forced')
            # Reaching here would mean FFmpeg's append started with no room.
            self.fail('FFmpeg\'s append was started without room')

        # Real disk figures as a template.
        usage = shutil.disk_usage(self.folder)
        # Run with no tool as a trigger, the failing append, and a disk that reports almost no space once the failure has happened.
        text = self.stopped(lambda args: False, [{}, {'start': '26', 'unit': 'frames'}], patches=[
            patch.object(worker, 'append_join_clips', append),
            patch.object(worker.shutil, 'disk_usage', lambda folder: usage._replace(free=1000 if full else 10 ** 12))])
        # The drive is full, so the job stops there and says so (D-633).
        self.assertIn('The drive filled up', text)

    # Scenario (D-633): a tool that runs out of room stops the join at once; FFmpeg is not tried on a full drive.
    def test_a_tool_that_runs_out_of_room_is_not_tried_another_way(self):
        # The append fails the way a full drive makes it fail.
        def append(sources, output, mkvmerge, *args, **kwargs):
            if not mkvmerge:
                self.fail('FFmpeg was tried on a full drive')
            raise RuntimeError('Error writing: No space left on device')

        text = self.stopped(lambda args: False, [{}, {'start': '26', 'unit': 'frames'}],
                            patches=[patch.object(worker, 'append_join_clips', append)])
        self.assertIn('The drive filled up', text)
        self.assertNotIn('Trying FFmpeg', text)
        self.assertNotIn('Joining again', text)


# A test of the join check, which the app runs before a join. Skipped without FFmpeg with x265 and MKVToolNix.
# It protects that the check reports the space needed in a form the app can read; a failure means the pre-join space message is lost.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Check(unittest.TestCase):
    # Scenario: run the join check on two small clips and read its MEEDYA_JOIN_CHECK result: enough space, a need larger than the finished size, and a message naming the stage. A failure means the check result is wrong, or it wrote files.
    def test_the_join_check_says_what_is_needed(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as held:
            # Its resolved path.
            folder = Path(held).resolve()
            # Two small clips.
            clips = [make(folder / f'{n}.mp4', n) for n in (0, 1)]
            # The job, with the second clip starting at frame 33.
            job = {'sources': list(map(str, clips)), 'destination': str(folder / 'joined.mkv'),
                   'trims': [{}, {'start': '33', 'unit': 'frames'}]}
            # Replace the run log, silence the close and capture printed text.
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                # Run the check, which prints a MEEDYA_JOIN_CHECK=<json> line and writes nothing.
                worker.run_join_check(job)
            # Find the result line.
            line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
            # Parse the JSON after the first '=' and take its 'space' part.
            space = json.loads(line.split('=', 1)[1])['space']
            # There is enough space.
            self.assertTrue(space['enough'])
            # The need exceeds the finished size.
            self.assertGreater(space['needed'], space['finished'])
            # The finished size is positive.
            self.assertGreater(space['finished'], 0)
            # The message starts with the standard words.
            self.assertIn('Space for this join', space['message'])
            # It names the busiest stage.
            self.assertIn(space['stage'], space['message'])
            # The check must have written nothing: only the two clips are in the folder.
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ['0.mp4', '1.mp4'])


# Run the tests when the file is executed directly.
# Helper: a small HEVC MKV with the given sound tracks (codec names), as a television clip or the film would be.
def sound_clip(path, codecs, seconds=2, noise=False, video='libx265'):
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=640x360:r=25:d={seconds}' + (',noise=alls=40:allf=t' if noise else '')]
    for number, _ in enumerate(codecs):
        command += ['-f', 'lavfi', '-i', f'sine=frequency={300 + 100 * number}:sample_rate=48000:duration={seconds}']
    command += ['-map', '0:v']
    for number, codec in enumerate(codecs):
        command += ['-map', f'{number + 1}:a', f'-c:a:{number}', codec, f'-b:a:{number}', '192k', f'-ac:a:{number}', '2']
    # HEVC as FFmpeg writes it (setup data in the header only), which MKVToolNix needs a prepared copy of, as in the real job.
    command += ['-c:v', video, '-preset', 'ultrafast', '-crf', '20', '-pix_fmt', 'yuv420p']
    command += (['-x265-params', 'level-idc=41:keyint=25:bframes=0:log-level=error'] if video == 'libx265'
                else ['-g', '25', '-bf', '0', '-level', '41'])
    command += [path]
    run(*command)
    return path


# Pairs the two small clips' one sound track with each of the film's two tracks.
PAIRED = [{'type': 'audio', 'template': [2, 1], 'cells': [1, 1, 1]},
          {'type': 'audio', 'template': [2, 2], 'cells': [1, 1, 2]}]
# Both output tracks match the film (clip 3).
FILM = {'2': 2, '3': 2}


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Converted(unittest.TestCase):
    """Only the clips whose sound is converted are counted a second time (#803)."""

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name).resolve()
        cls.small = [sound_clip(cls.folder / f'small{n}.mkv', ['aac']) for n in (1, 2)]
        cls.film = sound_clip(cls.folder / 'film.mkv', ['ac3', 'ac3'], seconds=12, noise=True)
        cls.clips = [*cls.small, cls.film]
        cls.movies = [worker.join_probe(path) for path in cls.clips]

    def converting(self, whole=None, tracks=None, layout=PAIRED, movies=None):
        return worker.join_converting_clips(movies or self.movies, layout, whole, tracks)

    def test_which_clips_get_a_converted_copy(self):
        # The film is the format matched: it is never converted.
        self.assertEqual(self.converting(tracks={2: 2, 3: 2}), {0, 1})
        self.assertEqual(self.converting(whole=2), {0, 1})
        # A clip already in the chosen format is left alone.
        self.assertEqual(self.converting(whole=0), {2})
        # Two tracks matched to different clips.
        self.assertEqual(self.converting(tracks={2: 2, 3: 0}), {0, 1, 2})
        # Uncompressed sound is still counted for every clip, and so is anything that cannot be worked out.
        self.assertEqual(self.converting(whole=worker.LOSSLESS_AUDIO), {0, 1, 2})
        self.assertEqual(self.converting(tracks={2: worker.LOSSLESS_AUDIO, 3: 2}), {0, 1, 2})
        self.assertEqual(self.converting(whole=7), {0, 1, 2})

    def test_the_owners_job_fits(self):
        # Empty files that only report the sizes of the real job; they take no space.
        with tempfile.TemporaryDirectory() as held:
            sources = []
            for number, size in enumerate((37_434_745, 11_131_383, 27_944_293_315)):
                sources.append(Path(held) / f'{number}.mkv')
                with sources[-1].open('wb') as file:
                    file.truncate(size)
            with patch.object(worker, 'keyframes_lack_setup', lambda *a: True):
                needed = worker.join_space_estimate(
                    sources, self.movies, [(None, None)] * 3, ['keyframe'] * 3, [None] * 3, '.mkv', PAIRED, 2,
                    converting=self.converting(tracks={2: 2, 3: 2}))[0]
        # The film is read as it is: the clips, the two small converted copies and the joined file (#808).
        self.assertLess(needed, 60 * GB, needed / GB)
        self.assertGreater(needed, 55 * GB, needed / GB)

    def job(self, out, **more):
        return {'sources': [str(path) for path in self.clips], 'destination': str(out), 'layout': PAIRED, **more}

    def joined(self, out, *patches, **more):
        for item in patches:
            item.start()
        try:
            with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
                return sections_joined([(path, None, None) for path in self.clips], out, self.job(out, **more))
        finally:
            for item in patches:
                item.stop()

    def test_the_estimate_covers_the_real_peak(self):
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            peak, needed, done = [0], [], threading.Event()
            real_run, real_estimate = worker.run, join_space.estimate

            def sample():
                peak[0] = max(peak[0], allocated(out))

            def poll():
                while not done.is_set():
                    sample()
                    time.sleep(0.01)

            def measured(*args):
                try:
                    return real_run(*args)
                finally:
                    sample()

            def noted(*args, **named):
                result = real_estimate(*args, **named)
                needed.append(result[0])
                return result

            thread = threading.Thread(target=poll)
            thread.start()
            try:
                self.joined(out / 'joined.mkv', patch.object(worker, 'run', measured),
                            patch.object(join_space, 'estimate', noted), convertAudioTracks=FILM)
            finally:
                done.set()
                thread.join()
        print(f'measured {peak[0] / 1e6:.0f} MB, estimated {needed[0] / 1e6:.0f} MB', file=sys.stderr)
        self.assertLessEqual(peak[0], needed[0])
        self.assertLessEqual(needed[0], 1.3 * peak[0] + join_space.PAD + 16e6)

    # The space goes after the start: the join stops before the copy that will not fit.
    def refused(self, job_more, doing, name, layout=PAIRED):
        real, calls, made = free_space.check, [], []

        def check(folder, needed, *a, **k):
            calls.append(needed)
            if len(calls) == 1:
                return real(folder, needed, *a, **k)
            return False, free_space.Room(0, 0, 0, 1)

        real_made = getattr(worker, name)

        def copy_made(*a, **k):
            made.append(1)
            return real_made(*a, **k)

        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            before = [digest(path) for path in self.clips]
            with self.assertRaises(AssertionError) as caught:
                self.joined(out / 'joined.mkv', patch.object(free_space, 'check', check),
                            patch.object(worker, name, copy_made), layout=layout, **job_more)
            self.assertEqual(list(out.glob('.meedya-*')), [])
            self.assertFalse((out / 'joined.mkv').exists())
        self.assertIn(f'Not enough free space left on', str(caught.exception))
        self.assertIn(doing, str(caught.exception))
        self.assertEqual(made, [])
        self.assertEqual([digest(path) for path in self.clips], before)

    def test_no_room_to_arrange_the_tracks(self):
        self.refused({'convertAudioTracks': FILM}, 'for arranging the paired tracks', 'arrange_join_clip')

    def test_no_room_to_convert_the_sound(self):
        self.clips = [self.small[0], sound_clip(self.folder / 'other.mkv', ['ac3'])]
        self.refused({'convertAudioTo': 0}, 'for converting the sound', 'convert_join_audio', layout=None)

    # The figure shown before Join is the figure the join then uses.
    def test_the_check_and_the_join_agree(self):
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve() / 'joined.mkv'
            with patch.object(worker, 'start_run_log', return_value=(out.with_suffix('.log'), None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                worker.run_join_check(self.job(out))
            line = next(x for x in printed.getvalue().splitlines() if x.startswith('MEEDYA_JOIN_CHECK='))
            checked = json.loads(line.split('=', 1)[1])['space']['needed']
            real, asked = free_space.check, []

            def check(folder, needed, *a, **k):
                asked.append(needed)
                return real(folder, needed, *a, **k)

            self.joined(out, patch.object(free_space, 'check', check), convertAudioTracks=FILM)
        self.assertEqual(checked, asked[0])

    def test_clearing_too_little_is_not_mentioned(self):
        words = join_space.report(100 * GB, 'x', GB, 50 * GB, '/', expected=GB // 5)
        self.assertIn('50 GB is free.', words)
        self.assertNotIn('15 GB', words)
        self.assertNotIn('15 GB', free_space.said(free_space.Room(111 * GB, GB // 5, 111 * GB, 2000 * GB)))


# The join starts when the usual way of joining fits, even where the other ways would not (D-635, #803).
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Usual(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name).resolve()
        # Two H.264 clips, which need no prepared copy for MKVToolNix, with sound FFmpeg's append does not read as it
        # is, so the usual way needs clearly less than FFmpeg's.
        cls.clips = [sound_clip(cls.folder / f'{n}.mkv', ['mp2'], seconds=12, noise=True, video='libx264') for n in (1, 2)]
        movies = [worker.join_probe(path) for path in cls.clips]
        # The two figures, with no fixed padding so that small clips show the difference.
        with patch.object(join_space, 'PAD', 0):
            cls.usual, cls.full = (worker.join_space_estimate(
                cls.clips, movies, [(None, None)] * 2, ['keyframe'] * 2, [None] * 2, '.mkv', usual=usual)[0]
                for usual in (True, False))

    def test_the_estimator_leaves_out_the_other_ways(self):
        parts = [section(10, 'copy', cut=False, needs_copy=False)] * 3
        full = join_space.estimate([parts], False, True, False)[0]
        usual = join_space.estimate([parts], False, True, False, fallback=False)[0]
        self.assertAlmostEqual((usual - join_space.PAD) / GB, 30.6, 1)
        self.assertAlmostEqual((full - join_space.PAD) / GB, 61.2, 1)

    # A stand-in drive of this many bytes: what is free is what the join has not yet written.
    def drive(self, out, capacity):
        def check(folder, needed, *a, **k):
            free = capacity - allocated(out)
            return needed <= free, free_space.Room(free, 0, free, capacity)

        def room(folder):
            free = capacity - allocated(out)
            return free_space.Room(free, 0, free, capacity)

        return (patch.object(free_space, 'check', check), patch.object(free_space, 'room', room),
                patch.object(join_space, 'PAD', 0))

    def capacity(self):
        self.assertGreater(self.full, self.usual * 1.3)
        return (self.usual + self.full) // 2

    def joined(self, out, *patches):
        for item in patches:
            item.start()
        try:
            return sections_joined([(path, None, None) for path in self.clips], out / 'joined.mkv')
        finally:
            for item in reversed(patches):
                item.stop()

    def test_it_starts_and_says_what_the_other_ways_need(self):
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            text = self.joined(out, *self.drive(out, self.capacity()))
            self.assertTrue((out / 'joined.mkv').exists())
        self.assertIn('for the usual way of joining', text)
        self.assertIn('the other ways of joining need up to about', text)

    def test_the_second_way_without_room_stops_and_publishes_nothing(self):
        real, made = worker.append_join_clips, []

        def append(sources, output, mkvmerge, *a, **k):
            if mkvmerge:
                raise RuntimeError('MKVToolNix is made to fail by this test.')
            made.append(1)
            return real(sources, output, mkvmerge, *a, **k)

        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            before = [digest(path) for path in self.clips]
            with self.assertRaises(AssertionError) as caught:
                self.joined(out, *self.drive(out, self.capacity()), patch.object(worker, 'append_join_clips', append))
            self.assertFalse((out / 'joined.mkv').exists())
            self.assertEqual(list(out.glob('.meedya-*')), [])
        self.assertIn('for appending the sections with FFmpeg', str(caught.exception))
        self.assertEqual(made, [])
        self.assertEqual([digest(path) for path in self.clips], before)

    def test_the_check_before_join_says_the_same(self):
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            patches = self.drive(out, self.capacity())
            for item in patches:
                item.start()
            try:
                job = {'sources': [str(path) for path in self.clips], 'destination': str(out / 'joined.mkv')}
                space = worker.join_check_space(job, self.clips, [worker.join_probe(p) for p in self.clips],
                                                [(None, None)] * 2, [None] * 2)
            finally:
                for item in reversed(patches):
                    item.stop()
        self.assertTrue(space['enough'], space['message'])
        self.assertIn('for the usual way of joining', space['message'])

    def test_too_little_even_for_the_usual_way_is_refused(self):
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            with self.assertRaises(AssertionError) as caught:
                self.joined(out, *self.drive(out, self.usual // 2))
        self.assertIn('Not enough free space beside the destination', str(caught.exception))
        self.assertIn(join_space.gigabytes(self.usual), str(caught.exception))


# A join's need is rounded up to the next 5 GB as a buffer (D-636, #803).
@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class Savings(unittest.TestCase):
    """One long clip and two tiny ones, paired, only the tiny sound converted: what the join writes and asks for (#808)."""

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name).resolve()
        cls.small = [sound_clip(cls.folder / f'small{n}.mkv', ['aac']) for n in (1, 2)]
        cls.film = sound_clip(cls.folder / 'film.mkv', ['ac3', 'ac3'], seconds=120, noise=True)
        cls.clips = [*cls.small, cls.film]
        # MKVToolNix cannot append FFmpeg's AC-3 without changing its priming, so its own route uses AAC.
        cls.aac_film = sound_clip(cls.folder / 'aacfilm.mkv', ['aac', 'aac'], seconds=120, noise=True)

    def test_a_clip_pairing_does_not_change_is_not_written_again(self):
        movies = [worker.mark_slots(worker.join_probe(path)) for path in self.clips]
        rows = worker.read_layout(PAIRED, movies)
        self.assertTrue(worker.pairing_keeps(movies[2], worker.planned_clip(movies, rows, 2)))
        self.assertFalse(worker.pairing_keeps(movies[0], worker.planned_clip(movies, rows, 0)))
        swapped = [dict(PAIRED[0], cells=[1, 1, 2]), dict(PAIRED[1], cells=[1, 1, 1])]
        rows = worker.read_layout(swapped, movies)
        self.assertFalse(worker.pairing_keeps(movies[2], worker.planned_clip(movies, rows, 2)))
        with tempfile.TemporaryDirectory() as held:
            made, movie = worker.arrange_join_clip(2, self.clips, list(self.clips), movies,
                                                   worker.read_layout(PAIRED, movies), Path(held) / 'tracks-2')
            self.assertEqual(made, self.clips[2])
            self.assertFalse((Path(held) / 'tracks-2').exists())

    # Runs the join, sampling its working folder. Gives (the peak, what was asked, the finished size, the words).
    def measured(self, extension, route):
        real_run, real_report, real_append = worker.run, join_space.report, worker.append_join_clips
        real_release = join_space.release_staged
        clips = [*self.small, self.aac_film] if route == 'mkvtoolnix' else self.clips
        with tempfile.TemporaryDirectory() as held:
            out = Path(held).resolve()
            peak, asked, done = [0], [], threading.Event()

            def sample():
                peak[0] = max(peak[0], allocated(out))

            def poll():
                while not done.is_set():
                    sample()
                    time.sleep(0.005)

            def run_measured(*args):
                try:
                    return real_run(*args)
                finally:
                    sample()

            def released(*args, **named):
                sample()
                return real_release(*args, **named)

            def report(needed, *a, **k):
                asked.append(needed)
                return real_report(needed, *a, **k)

            def append(sources, output, mkvmerge, *a, **k):
                if mkvmerge and route == 'ffmpeg':
                    raise RuntimeError('MKVToolNix is made to fail by this test.')
                return real_append(sources, output, mkvmerge, *a, **k)

            final = out / ('joined' + extension)
            thread = threading.Thread(target=poll)
            thread.start()
            try:
                with patch.object(worker, 'run', run_measured), patch.object(join_space, 'release_staged', released), \
                        patch.object(join_space, 'report', report), patch.object(worker, 'append_join_clips', append), \
                        patch.object(join_space, 'ROUND_NEED_TO', 10 ** 15), \
                        patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
                    text = sections_joined([(path, None, None) for path in clips], final,
                                           {'sources': [str(path) for path in clips], 'destination': str(final),
                                            'layout': PAIRED,
                                            **({'convertAudioTracks': FILM} if route == 'ffmpeg' else {})})
            finally:
                done.set()
                thread.join()
            size = final.stat().st_size
        # The route named is the one that made the file.
        self.assertEqual('Appending with FFmpeg' in text, route == 'ffmpeg', text)
        print(f'{extension} {route}: measured {peak[0] / 1e6:.1f} MB, asked {asked[0] / 1e6:.1f} MB, '
              f'finished {size / 1e6:.1f} MB', file=sys.stderr)
        return peak[0], asked[0], size

    def test_the_peak_is_within_what_is_asked(self):
        clips = sum(path.stat().st_size for path in self.clips)
        tiny = sum(path.stat().st_size for path in self.small)
        for extension in ('.mkv', '.mp4', '.mov'):
            for route in ('mkvtoolnix', 'ffmpeg'):
                with self.subTest(extension=extension, route=route):
                    peak, asked, finished = self.measured(extension, route)
                    self.assertLessEqual(peak, asked)
                    # One figure covers both ways of joining, so it is held against the larger, MKVToolNix's.
                    if route == 'mkvtoolnix':
                        self.assertLessEqual(asked, 1.3 * peak + join_space.PAD + 16e6)
                    if extension == '.mkv':
                        # The finished file and the small converted copies: the film is never copied.
                        self.assertLessEqual(peak, 1.1 * finished + 3 * tiny)
                    if extension != '.mkv':
                        # The joined MKV and the file made from it, never a third copy.
                        self.assertLessEqual(peak, 2.2 * clips + 3 * tiny)


class LaterStages(unittest.TestCase):
    """Steps after the append that write the joined file a second time are counted (#808)."""

    def test_each_is_named_and_counted(self):
        parts = [join_space.Section(size=10 * GB, cut=False, method='keyframe', direct=True)] * 3
        plain = join_space.estimate([parts], False, False, False)[0]
        self.assertAlmostEqual((plain - join_space.PAD) / GB, 30.6, 1)
        for extra, words in (('chapters', 'appending'), ('shapes', 'picture shape'), ('deep', 'ALAC or FLAC')):
            needed, stage, _ = join_space.estimate([parts], False, False, False, extras=(extra,))
            self.assertAlmostEqual((needed - join_space.PAD) / GB, 61.2, 1, extra)
            self.assertIn(words, stage)

    def test_a_part_ffmpeg_cannot_read_is_counted_again(self):
        direct = join_space.Section(size=10 * GB, cut=False, method='keyframe', direct=True)
        copied = join_space.Section(size=10 * GB, cut=False, method='keyframe')
        needed = join_space.estimate([[direct, copied]], False, False, False)[0]
        self.assertAlmostEqual((needed - join_space.PAD) / GB, 30.6, 1)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class PackedSound(unittest.TestCase):
    """MKVToolNix's check refuses PCM that FFmpeg wrote, so FFmpeg's room is part of the need."""

    def test_the_second_way_is_counted(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            clips = [sound_clip(folder / '1.mkv', ['pcm_s24le'], seconds=6, video='libx264'),
                     sound_clip(folder / '2.mkv', ['aac'], seconds=6, video='libx264')]
            movies = [worker.join_probe(path) for path in clips]
            usual, full = (worker.join_space_estimate(clips, movies, [(None, None)] * 2, ['keyframe'] * 2, [None] * 2,
                                                      '.mkv', reference=worker.LOSSLESS_AUDIO, usual=usual)[0]
                           for usual in (True, False))
            self.assertEqual(usual, full)
            # And that it is the way such a join really goes.
            out = folder / 'joined.mkv'
            with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
                text = sections_joined([(path, None, None) for path in clips], out,
                                       {'sources': [str(path) for path in clips], 'destination': str(out),
                                        'convertAudioTo': worker.LOSSLESS_AUDIO})
            self.assertIn('MKVToolNix join could not be verified', text)


class Words(unittest.TestCase):
    def test_no_room_for_catalog_tags_does_not_say_the_join_stopped(self):
        def add(record, *a, **k):
            record['title'] = 'Found'

        def full(*a, **k):
            raise worker.NoRoom('The join stopped, and its unfinished files were removed.')

        with tempfile.TemporaryDirectory() as held, patch.object(worker, 'lookup_for_job', add), \
                patch.object(worker, 'require_room', full), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            output = Path(held) / 'joined.mkv'
            output.write_bytes(b'x' * 100)
            found = worker.tag_joined_file(output, output, output, Path(held), '.mkv')
        self.assertEqual(found, output)
        self.assertIn('published without them', printed.getvalue())
        self.assertNotIn('join stopped', printed.getvalue())


class Rounded(unittest.TestCase):
    def test_a_need_is_rounded_up_to_the_next_five_gb(self):
        for need, wanted in ((56 * GB, 60 * GB), (60 * GB, 60 * GB), (60 * GB + 1, 65 * GB), (5 * GB, 5 * GB),
                             (5 * GB + 1, 10 * GB), (5 * GB - 1, 5 * GB - 1), (GB // 5, GB // 5), (0, 0)):
            self.assertEqual(join_space.rounded_need(need), wanted, need)

    # The figure asked before the start is rounded; a recheck part-way is exact, or a join let in with just enough
    # room could be refused hours later.
    def test_a_recheck_before_a_join_step_is_exact(self):
        asked = []

        def check(folder, needed, *a, **k):
            asked.append(needed)
            return True, free_space.Room(needed, 0, needed, needed)

        with patch.object(free_space, 'check', check):
            worker.require_room(Path('/'), 55 * GB, 'x')
        self.assertLess(asked[0], 57 * GB)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class ExactStart(unittest.TestCase):
    """A join started with exactly the room it asked for is never refused part-way."""

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.folder = Path(held.name).resolve()
        cls.clips = [sound_clip(cls.folder / f'{n}.mkv', ['ac3'], seconds=12, noise=True) for n in (1, 2)]

    def start(self, extension, trims, route):
        real, made = worker.append_join_clips, free_space.room

        def append(sources, output, mkvmerge, *a, **k):
            if mkvmerge and route == 'ffmpeg':
                raise RuntimeError('MKVToolNix is made to fail by this test.')
            return real(sources, output, mkvmerge, *a, **k)

        with tempfile.TemporaryDirectory() as held:
            out, capacity, asked, rechecks = Path(held).resolve(), [10 ** 12], [], []

            def room(folder):
                free = capacity[0] - allocated(out)
                return free_space.Room(free, 0, free, capacity[0])

            def check(folder, needed, *a, **k):
                free = capacity[0] - allocated(out)
                if asked:
                    rechecks.append(needed)
                return needed <= free, free_space.Room(free, 0, free, capacity[0])

            real_report = join_space.report

            def report(needed, *a, **k):
                asked.append(needed)
                capacity[0] = needed
                return real_report(needed, *a, **k)

            # A step of 1 MB stands for the 5 GB of a real drive.
            with patch.object(free_space, 'room', room), patch.object(free_space, 'check', check), \
                    patch.object(join_space, 'ROUND_NEED_TO', 1_000_000), \
                    patch.object(join_space, 'report', report), patch.object(worker, 'append_join_clips', append):
                sections_joined([(path, *trim) for path, trim in zip(self.clips, trims)],
                                out / ('joined' + extension))
            self.assertTrue((out / ('joined' + extension)).exists())
            self.assertTrue(asked and rechecks)
            # No recheck part-way is rounded up.
            self.assertEqual([size for size in rechecks if size % 1_000_000 == 0], [])

    def test_every_join_shape(self):
        for extension in ('.mkv', '.mp4'):
            for trims in (((None, None), (None, None)), ((25, None), (25, None))):
                for route in ('mkvtoolnix', 'ffmpeg'):
                    with self.subTest(extension=extension, trims=trims, route=route):
                        self.start(extension, trims, route)


if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
