# Fixes found by the triage of the open fault issues (docs/plans/triage-fixes.md). One test group per issue.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
# Fraction does exact ratio arithmetic (no rounding), used to convert between time scales.
from fractions import Fraction
# Imported for completeness of the file's helpers; not used by any test here.
import os
# Path builds file names.
from pathlib import Path
# shutil.copyfile copies the base clip before it is edited.
import shutil
# Used only to extend sys.path.
import sys
# Makes the throwaway folder for generated clips.
import tempfile
# The test framework.
import unittest

# Make the project's src folder importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the tests folder importable for the shared helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Low-level MP4 box reading and writing helpers.
import library_metadata as library
# Shared test helpers that generate clips and run tools.
import media_fixtures as media
# MP4 edit-list (edts) reading and writing code, used to build the split-sound test file.
import mp4_edits
# The remux worker under test.
import remux_helper as worker
# Reuses another test module's helper that runs a join and returns its log text.
from test_exact_sections import sections_joined

# True only when FFmpeg with the x264 encoder and mkvmerge are all present; gates the class.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


# Protects: five fixes found when triaging open fault issues (#127, #164, #118, #175, #165;
# see docs/plans/triage-fixes.md). Each test is named after its issue. A failure means that
# fault has come back. Skipped when FFmpeg, x264 or mkvmerge is missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TriageTests(unittest.TestCase):
    @classmethod
    # Builds one shared 4-second H.264 clip, since every test starts from it.
    def setUpClass(cls):
        # A self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path on the class.
        cls.folder = Path(folder.name)
        # Generate base.mp4: H.264 video plus sound, 4 seconds, picture number 0.
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=4)

    # Scenario (#127): an MKV whose first chapter starts 1.5 s in. MP4 and MOV chapter tracks
    # must start at 0, so the first chapter is moved to the start and the log says so.
    # A failure means chapters are shifted silently or the file is rejected.
    def test_127_a_first_chapter_a_second_or_more_in_is_moved_to_the_start_and_said(self):
        # Make an MKV from the base clip with two chapters: One at 1.5 s to 3 s, Two at 3 s to 4 s (milliseconds).
        source = media.add_text(self.base, self.folder / 'late.mkv',
                                # The chapter list: start ms, end ms, title.
                                chapters=[(1500, 3000, 'One'), (3000, 4000, 'Two')])
        # Both container families must behave the same.
        for extension in ('mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # The output path, and a list that collects the worker's progress lines.
                output, log = self.folder / f'late.{extension}', []
                # Run the remux; every progress message is appended to the list.
                worker.remux(source, output, log.append)
                # Read the chapters of the result with ffprobe.
                chapters = worker.probe(output)['chapters']
                # Both chapters survived with their titles.
                self.assertEqual([worker.user_tags(c).get('title') for c in chapters], ['One', 'Two'])
                # The first now starts at exactly 0 seconds.
                self.assertEqual(float(chapters[0]['start_time']), 0.0)
                # A progress line must mention the first chapter and its old start (1.500 s); the log is the failure message.
                self.assertTrue(any('first chapter' in line and '1.500' in line for line in log), log)

    # Helper: copies an MP4 and rewrites its audio edit list so the sound plays as two
    # back-to-back edits instead of one (the file issue #160 describes).
    # Returns the new path. Side effect: rewrites the moov box of the copy in place.
    def split_sound(self, source, name):
        """A copy whose sound plays as two edits that carry straight on (the file #160 describes)."""
        # Path of the copy.
        output = self.folder / name
        # Copy the file bytes; the original stays untouched.
        shutil.copyfile(source, output)
        # Open the copy for in-place binary read and write.
        with open(output, 'r+b') as file:
            # Read the moov box: where it starts, whether it is the last box, and its parsed contents.
            offset, at_end, movie = library.mp4_movie_index(file)
            # The rewrite below only works if moov is the last box, because the file is then shortened or grown at the end.
            self.assertTrue(at_end)
            # The movie time scale (ticks per second) from the mvhd box.
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            # Find the first sound track ('soun' handler): its index in the moov and its child boxes.
            position, _, boxes = next(entry for entry in mp4_edits._tracks(movie) if entry[1] == b'soun')
            # The sound track's own time scale from its mdhd box.
            media_scale = mp4_edits._timed(mp4_edits._children(boxes[b'mdia'])[b'mdhd'])[0]
            # Take the last edit-list entry: its length (movie ticks), start in the media and playback rate.
            duration, start, rate = mp4_edits.edit_entries(boxes)[-1]
            # Split the length into two near-equal halves (integer division).
            first = duration // 2
            # Two entries: the first half, then the rest starting where the first ends, converting movie ticks to media ticks exactly with Fraction.
            entries = [(first, start, rate), (duration - first, start + int(first * Fraction(media_scale, scale)), rate)]
            # Replace the sound track in the movie with a rebuilt trak box assembled from its children...
            movie[position] = b'trak', b''.join(
                # ...swapping in the new edit list (edts) and re-boxing every other child unchanged...
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                # ...by walking the old track's child boxes.
                for kind, value in library.atoms(movie[position][1]))
            # Go back to where moov started.
            file.seek(offset)
            # Write the rebuilt moov box over the old one.
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            # Cut the file at this point in case the new moov is shorter.
            file.truncate()
        # Return the edited copy.
        return output

    # Scenario (#164): exporting audio from a file whose sound is in two edits must fail with
    # a plain-English reason, not a raw 'ffmpeg exited' message, and leave no output file.
    # A failure means the user sees a confusing error or a half-made file.
    def test_164_audio_export_of_sound_in_several_stretches_gives_a_plain_reason(self):
        # Make the two-edit copy.
        source = self.split_sound(self.base, 'stretches.mp4')
        # Where the audio export would go.
        output = self.folder / 'stretches.m4a'
        # The export must raise RuntimeError.
        with self.assertRaises(RuntimeError) as caught:
            # Attempt the audio export (progress ignored).
            worker.export_audio(source, output, lambda _: None)
        # The message gives the plain reason.
        self.assertIn('several separate stretches', str(caught.exception))
        # It must not be the raw tool failure text.
        self.assertNotIn('ffmpeg exited', str(caught.exception))
        # No output file is left behind.
        self.assertFalse(output.exists())

    # Helper: decodes a file's first audio track to raw 16-bit little-endian samples and returns the bytes.
    def decoded_sound(self, path):
        # Run FFmpeg: first audio stream (0:a:0) as s16le raw PCM to standard output ('-').
        return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 's16le', '-')

    # Scenario (#118): two 3-second PCM clips whose sound is 2.996 s (slightly shorter than the
    # picture) are joined into MOV and MP4. Every sample must be present, in order, with nothing
    # added or lost. A failure means joins drop or pad sound at the seams.
    def test_118_whole_pcm_clips_whose_sound_stops_a_few_milliseconds_early_join_into_mov_and_mp4(self):
        # Make two PCM-audio MOV clips, numbered 0 and 1 so their pictures differ;...
        clips = [media.make_clip(self.folder / f'pcm{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                 # ...the sound is cut 4 ms short of the picture.
                                 sound_seconds=2.996) for n in range(2)]
        # Join into both container types.
        for extension in ('mov', 'mp4'):
            # Report mov and mp4 joins separately.
            with self.subTest(extension=extension):
                # Output path of the join.
                output = self.folder / f'pcm-joined.{extension}'
                # Join the whole clips (no trim start or end) and capture the log text.
                log = sections_joined([(clip, None, None) for clip in clips], output)
                # The job reports that both clips were joined and checked.
                self.assertIn('Joined and verified 2 clip(s)', log)
                # Compare the raw samples of the result against the samples of the two clips joined end to end.
                # Every sample of both clips is there, in order, with nothing added or lost.
                # Byte-for-byte equality of the decoded sound.
                self.assertEqual(self.decoded_sound(output), b''.join(self.decoded_sound(clip) for clip in clips))

    # Scenario (#175): an MKV with a title on each track remuxes to MP4 and MOV, and the
    # titles come out as track names, in track order. A failure means such an MKV is rejected
    # or loses its track names.
    def test_175_an_mkv_with_track_titles_and_handler_names_remuxes_to_mp4_and_mov(self):
        # Why this matters: the handler name MP4 stores is carried over, so a title and a handler name both exist.
        # An MKV made from an MP4 keeps each track's handler name beside its title.
        # Path of the titled MKV.
        source = self.folder / 'titled.mkv'
        # Copy every stream of the base clip into an MKV without re-encoding...
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  # ...setting the first audio title to 'Track Name' and the first video title to 'Picture Name'.
                  '-metadata:s:a:0', 'title=Track Name', '-metadata:s:v:0', 'title=Picture Name', source)
        # Both containers again.
        for extension in ('mp4', 'mov'):
            # Report each container separately.
            with self.subTest(extension=extension):
                # Output path for this container.
                output = self.folder / f'titled.{extension}'
                # Run the real remux.
                worker.remux(source, output, lambda _: None)
                # Collect each stream's name tag, falling back to its title tag (MP4 and MOV use name)...
                names = [worker.user_tags(s).get('name') or worker.user_tags(s).get('title')
                         # ...for every stream in the result.
                         for s in worker.probe(output)['streams']]
                # Video first then audio, each with the right name.
                self.assertEqual(names, ['Picture Name', 'Track Name'])

    # Scenario (#165): a mono PCM-sound MOV, whole and trimmed from 1 s, remuxes to MP4 and
    # still has one audio channel. A failure means mono PCM is mangled (for example turned
    # into stereo or rejected) by the trim or the container change.
    def test_165_trimmed_and_whole_mono_pcm_in_mov_remuxes_to_mp4(self):
        # A 4-second MOV with PCM sound.
        whole = media.make_clip(self.folder / 'pcm.mov', media.H264, 0, seconds=4, codec='pcm')
        # Path of the trimmed copy.
        trimmed = self.folder / 'pcm-trimmed.mov'
        # Cut off the first second by stream copy (-ss before -i seeks the input), so the sound starts part-way in.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', '1.0', '-i', whole, '-c', 'copy', trimmed)
        # Test both the original and the trimmed file.
        for source in (whole, trimmed):
            # Report each separately by file name.
            with self.subTest(source=source.name):
                # Output MP4 named after the source.
                output = self.folder / f'{source.stem}-out.mp4'
                # Remux to MP4.
                worker.remux(source, output, lambda _: None)
                # The audio stream (index 1) still has exactly one channel.
                self.assertEqual(worker.probe(output)['streams'][1]['channels'], 1)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
