# Check that MP4 and MOV clips with chapters can be joined (run plan P15, #43).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects the join of QuickTime-family clips (MP4 and MOV) that carry chapters. Such a file stores chapter
# names in a text track, so FFmpeg lists them twice (as chapters and as a data stream). The join once refused these
# clips because of the second listing; these tests prove they now join, with the right chapter titles and times.

"""FFmpeg lists the chapters of an MP4 or MOV clip twice: as chapters, and as a text track that holds their names.
Joining used to refuse such a clip because of the second. These tests make small clips with chapters, join them
into MKV, MP4 and MOV, whole and trimmed, and read the chapters back. Everything is generated in a temporary
folder; nothing is played.
"""
# io.StringIO captures what the worker prints.
import io
# Path gives object-style file paths.
from pathlib import Path
# sys is used to extend the import path.
import sys
# tempfile gives a throw-away folder for generated media.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces worker functions with test doubles.
from unittest.mock import patch

# Put src/ first so the repository's worker imports.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path so media_fixtures imports by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Builders for small test clips and a runner for external tools.
import media_fixtures as media
# The worker module under test.
import remux_helper as worker


# Class: builds MP4 and MOV clips with two chapters each and joins them. It protects that chapters survive a join,
# whole or trimmed, into any of the three containers. Skipped when FFmpeg with x264 or MKVToolNix is missing.
@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'),
                     'FFmpeg with x264 and MKVToolNix are needed')
# Test class: joins of clips that carry QuickTime chapters.
class QuickTimeChapterJoinTests(unittest.TestCase):
    # Runs once: makes two clips per container, each with chapters a<n> (0 to 1.5 s) and b<n> (1.5 to 4 s).
    @classmethod
    def setUpClass(cls):
        # Temporary folder object.
        folder = tempfile.TemporaryDirectory()
        # Cleanup runs even if the setup fails later.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Container name mapped to its two clips.
        cls.clips = {}
        # Make both MP4 and MOV sets.
        for extension in ('mp4', 'mov'):
            # Clips of this container.
            clips = []
            # Two clips per container so there is something to join.
            for number in range(2):
                # A plain 4 s clip in this container; the number changes the picture and noise.
                base = media.make_clip(cls.folder / f'base-{extension}-{number}.{extension}', media.H264, number)
                # An MKV copy with the two chapters (times in milliseconds) written by the fixture helper.
                text = media.add_text(base, cls.folder / f'chapters-{extension}-{number}.mkv',
                                      chapters=[(0, 1500, f'a{number}'), (1500, 4000, f'b{number}')])
                # Final clip name.
                clip = cls.folder / f'clip-{extension}-{number}.{extension}'
                # Copy every stream and the chapters into MP4/MOV; there the chapter names also appear as a text track.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', text, '-map', '0', '-map_chapters', '0',
                          '-c', 'copy', clip)
                # Remember it.
                clips.append(clip)
            # Store this container's two clips.
            cls.clips[extension] = clips

    # Helper: joins the two clips of a source container into the destination container, optionally with trims.
    # Returns the output path. A worker failure (SystemExit) becomes a test failure showing the last 3000 characters.
    def join(self, extension, destination, trims=None):
        # A name that differs for trimmed and untrimmed joins so the files do not collide.
        output = self.folder / f'joined-{extension}-{trims is not None}.{destination}'
        # The job as the app would send it; acceptDetailLoss lets the join go ahead without asking.
        job = {'sources': list(map(str, self.clips[extension])), 'destination': str(output),
               'acceptDetailLoss': True}
        # Only add trims when given.
        if trims:
            # Add the trims.
            job['trims'] = trims
        # Silence the run log and capture printed text. The backslash line needs the comment above.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # The worker exits the process on failure.
            try:
                # Run the join.
                worker.run_join_job(job)
            # Turn the exit into a test failure with the output.
            except SystemExit:
                # Fail the test and show the end of what the job printed.
                self.fail(printed.getvalue()[-3000:])
        # Hand back the result path.
        return output

    # Scenario: probe the clips as made. Expects a data stream (the chapter-name text track) in the raw probe, but only
    # video and audio in the join's own probe, with two chapters. A failure means the fixture no longer has the shape
    # that used to break joins, or the join's probe no longer hides the text track.
    def test_the_clips_really_have_a_chapter_track(self):
        # Every container's clips.
        for extension, clips in self.clips.items():
            # Plain probe of the first clip.
            movie = worker.probe(clips[0])
            # Some stream must be of type 'data' (the chapter text track); extension names the case on failure.
            self.assertTrue(any(t['codec_type'] == 'data' for t in movie['streams']), extension)
            # The probe the join uses.
            joined = worker.join_probe(clips[0])
            # Only picture and sound are left after the join's filtering.
            self.assertEqual([t['codec_type'] for t in joined['streams']], ['video', 'audio'])
            # The two chapters are still listed.
            self.assertEqual(len(joined['chapters']), 2)

    # Helper: checks a joined file has picture and sound only, the expected chapter titles, and chapter start times
    # within 0.06 s of the expected ones.
    def check(self, output, titles, starts):
        # What the join probe sees in the output.
        movie = worker.join_probe(output)
        # No leftover text track.
        self.assertEqual([t['codec_type'] for t in movie['streams']], ['video', 'audio'])
        # Titles in order.
        self.assertEqual([c['tags']['title'] for c in movie['chapters']], titles)
        # Pair each chapter with its expected start time.
        for chapter, wanted in zip(movie['chapters'], starts):
            # delta is the allowed difference in seconds; msg names the file on failure.
            self.assertAlmostEqual(float(chapter['start_time']), wanted, delta=0.06, msg=output.name)

    # Scenario: join the two whole clips into each of MKV, MP4 and MOV from each source container. Expects the four
    # chapters in order, starting at 0, 1.5, 4.0 and 5.5 s (the second clip starts after the first's 4 s). A failure
    # means chapters are lost, duplicated or shifted in a whole-clip join.
    def test_whole_clips_join_with_their_chapters(self):
        # Each source container.
        for extension in self.clips:
            # Each destination container.
            for destination in ('mkv', 'mp4', 'mov'):
                # Report each pair separately.
                with self.subTest(source=extension, output=destination):
                    # Join.
                    output = self.join(extension, destination)
                    # Check titles and times.
                    self.check(output, ['a0', 'b0', 'a1', 'b1'], [0, 1.5, 4.0, 5.5])

    # Scenario: trim each clip to 1 s to 3 s before joining. Expects all four chapters still present, at 0, 0.5, 2.0
    # and 2.5 s. A failure means trimming drops or mis-times chapters.
    def test_trimmed_clips_join_with_the_chapters_that_remain(self):
        # Each source container.
        for extension in self.clips:
            # Each destination container.
            for destination in ('mkv', 'mp4', 'mov'):
                # Report each pair separately.
                with self.subTest(source=extension, output=destination):
                    # The same trim for both clips; list multiplication repeats the same dictionary.
                    output = self.join(extension, destination, [{'start': '1', 'end': '3'}] * 2)
                    # Each section is 2 s: its first chapter lasts 0.5 s and its second 1.5 s.
                    self.check(output, ['a0', 'b0', 'a1', 'b1'], [0, 0.5, 2.0, 2.5])


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
