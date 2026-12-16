# Check that MP4 and MOV clips with text subtitles (mov_text) can be joined (run plan P16, #48, D-079).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Joining carries MP4 text subtitles as plain text: MKV cannot hold them as they are. These tests generate small
MP4 and MOV clips with two cues each (one with italic text), join them whole and trimmed into MKV, MP4 and MOV,
and read the cues back with FFmpeg. Everything is generated in a temporary folder; nothing is played."""
# io.StringIO captures what the join job prints.
import io
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path and replaces standard output.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Test fixtures: tool paths and generators of small clips.
import media_fixtures as media
# The main worker module (join job, probe, subtitle readers).
import remux_helper as worker


# Protects joining clips that carry MP4 text subtitles (mov_text): the words, italic markup, language and timing must
# survive a whole or trimmed join into MKV, MP4 and MOV, and where styling would be lost (into MKV) the person must
# be told and approve first (run plan P16, #48, D-079). A failure means subtitles are lost, mistimed or reduced silently.
# Skipped without FFmpeg with x264 and mkvmerge.
@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'),
                     'FFmpeg with x264 and MKVToolNix are needed')
# Test class: the join of two MOV or MP4 clips that have timed-text subtitles.
class MovTextJoinTests(unittest.TestCase):
    # Make two MP4 clips and two MOV clips, each with two subtitle cues, once for the class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # Clips by container name.
        cls.clips = {}
        # Both Apple-friendly containers.
        for extension in ('mp4', 'mov'):
            # The clips for this container.
            clips = []
            # Two clips per container.
            for number in range(2):
                # A plain H.264 clip with sound but no text.
                base = media.make_clip(cls.folder / f'base-{extension}-{number}.{extension}', media.H264, number)
                # The subtitle file for it.
                cues = cls.folder / f'cues-{extension}-{number}.srt'
                # Two cues in SRT form (number, start --> end, text); the first has italic markup <i>.
                cues.write_text(f'1\n00:00:00,200 --> 00:00:00,900\nhello {number} <i>one</i>\n\n'
                                f'2\n00:00:01,100 --> 00:00:01,700\nsecond {number}\n\n', encoding='utf-8')
                # The finished clip with subtitles.
                clip = cls.folder / f'clip-{extension}-{number}.{extension}'
                # Add the subtitles as a second input, map both inputs, copy video and sound, convert the cues to
                # mov_text (the MP4 text subtitle format), and label the language English.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-i', cues, '-map', '0', '-map',
                          '1', '-c', 'copy', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', clip)
                # Keep it.
                clips.append(clip)
            # Store the pair for this container.
            cls.clips[extension] = clips

    # Build a join job description for the two clips of one container. Inputs: source container, destination
    # extension, optional trims, and whether the person has accepted loss of styling. Returns (job, output path).
    def job(self, extension, destination, trims=None, accept=True):
        # Output name includes whether trims were used, so cases do not overwrite each other.
        output = self.folder / f'joined-{extension}-{trims is not None}.{destination}'
        # The job: source paths as text and the destination.
        job = {'sources': list(map(str, self.clips[extension])), 'destination': str(output)}
        # Only when accepted does the job carry the approval flag.
        if accept:
            # Set the approval flag.
            job['acceptDetailLoss'] = True
        # Add trims only when given.
        if trims:
            # Add the trims.
            job['trims'] = trims
        # Hand back both.
        return job, output

    # Run the join job with logging stubbed out, and return the output path. A failing job fails the test with the
    # last 3000 characters of what it printed.
    def join(self, extension, destination, trims=None):
        # Build the job.
        job, output = self.job(extension, destination, trims)
        # Stub the run log and its closer, and capture standard output.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            # A failing job exits with SystemExit.
            try:
                # Run the job.
                worker.run_join_job(job)
            # A failing job ends with SystemExit.
            except SystemExit:
                # Report the failure with the end of the log.
                self.fail(printed.getvalue()[-3000:])
        # The joined file.
        return output

    # Read the subtitle cues of a joined file after checking its subtitle track. Returns a list of
    # (start milliseconds, end milliseconds, text).
    def cues(self, output):
        # Probe the file.
        movie = worker.join_probe(output)
        # Exactly one subtitle track must exist (the list unpacks to one item or raises).
        [text] = [t for t in movie['streams'] if t['codec_type'] == 'subtitle']
        # Its language tag is kept.
        self.assertEqual(text['tags']['language'], 'eng')
        # MP4 and MOV keep mov_text; MKV holds it as SubRip text (subrip).
        self.assertEqual(text['codec_name'], 'mov_text' if output.suffix != '.mkv' else 'subrip')
        # Read the cues back from that track.
        return worker.text_track_cues(output, text['index'])

    # Scenario: join the two whole clips for every source and destination container. Failure: words or italic markup
    # change, cues come out in the wrong order or at the wrong time (the second clip's cues must be shifted by the
    # 4 s length of the first), or a cue has no length.
    def test_whole_clips_join_with_their_text_in_every_output(self):
        # Each source container (mp4, mov).
        for extension in self.clips:
            # Each destination.
            for destination in ('mkv', 'mp4', 'mov'):
                # Report each combination separately.
                with self.subTest(source=extension, output=destination):
                    # Join and read the cues.
                    cues = self.cues(self.join(extension, destination))
                    # The four cues' text, in order, with italic markup intact.
                    self.assertEqual([words for _, _, words in cues],
                                     ['hello 0 <i>one</i>', 'second 0', 'hello 1 <i>one</i>', 'second 1'])
                    # Pair each cue with its expected start in seconds.
                    for (start, end, _), wanted in zip(cues, (0.2, 1.1, 4.2, 5.1)):
                        # Start within 0.1 s (cues are stored in milliseconds).
                        self.assertAlmostEqual(start / 1000, wanted, delta=0.1)
                        # And the cue must last some time.
                        self.assertGreater(end, start)

    # Scenario: trim both clips to seconds 1 to 3. Failure: cues outside the trim are kept, the kept cue is not moved
    # to its new place in the section, or the cut drops the wrong cue.
    def test_trimmed_clips_join_with_the_cues_that_remain(self):
        # Each source container.
        for extension in self.clips:
            # Each destination.
            for destination in ('mkv', 'mp4', 'mov'):
                # Report each combination separately.
                with self.subTest(source=extension, output=destination):
                    # Join with the same trim for both clips and read the cues.
                    cues = self.cues(self.join(extension, destination, [{'start': '1', 'end': '3'}] * 2))
                    # Each section is 2 s long and keeps the second cue only, 0.1 s into the section.
                    self.assertEqual([words for _, _, words in cues], ['second 0', 'second 1'])
                    # Expected starts: 0.1 s, and 2.1 s (0.1 s into the second 2 s section).
                    for (start, _, _), wanted in zip(cues, (0.1, 2.1)):
                        # Within 0.1 s.
                        self.assertAlmostEqual(start / 1000, wanted, delta=0.1)

    # Scenario: join MP4 clips into MKV without accepting loss of detail. Failure: the join goes ahead although MKV
    # cannot keep the cue styling exactly, or the refusal does not say which styling is kept.
    def test_the_styling_that_is_lost_is_named_and_needs_approval(self):
        # A job without the approval flag.
        job, output = self.job('mp4', 'mkv', accept=False)
        # Stub logging, hide output, catch the failure report, and expect the job to exit.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            # Run the join; it must exit.
            worker.run_join_job(job)
        # The failure text.
        reason = str(failed.call_args.args[1])
        # It says MP4 text is joined as plain text...
        self.assertIn('MP4 text subtitles are joined as plain text', reason)
        # ...and names what is kept.
        self.assertIn('Bold, italic and underline are kept', reason)
        # And nothing was saved.
        self.assertFalse(output.exists())

    # Scenario: a clip with no subtitles, against one with. Failure: has_mov_text reports text where there is none (so
    # the notice would appear for every join) or misses it where there is.
    def test_a_clip_without_text_subtitles_gets_no_notice(self):
        # The plain clip made before subtitles were added.
        base = self.folder / 'base-mp4-0.mp4'
        # It has no mov_text track.
        self.assertFalse(worker.has_mov_text(base))
        # The clip with subtitles has one.
        self.assertTrue(worker.has_mov_text(self.clips['mp4'][0]))


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
