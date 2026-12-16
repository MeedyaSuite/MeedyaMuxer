# Reproduce and check the review findings of #173 (run plan, after P18). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
# io.StringIO captures what the worker prints.
import io
# json.loads parses ffprobe's JSON output.
import json
# Path builds file paths portably.
from pathlib import Path
# subprocess runs ffprobe and mkvpropedit directly.
import subprocess
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives a scratch folder deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real functions for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Worker module under test.
import remux_helper as worker
# Shared helper that joins sections of clips and checks the result, raising AssertionError on a problem.
from test_exact_sections import sections_joined

# True only when FFmpeg, x264 and mkvmerge are all present; otherwise the whole class is skipped.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


# Protects the six findings of the #173 review (run plan, after P18): MKV titles to M4A, short subtitle cues across
# a cut, regional language codes, joins where a section has no cue, and bad regional codes. Each test is one finding.
# Skipped when the media tools are missing.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class Finding173Tests(unittest.TestCase):
    # Runs once for the class so the base clip is generated only once.
    @classmethod
    # Creates the scratch folder and one 3-second H.264 base clip every test starts from.
    def setUpClass(cls):
        # Scratch folder kept for the whole class.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember the folder path.
        cls.folder = Path(folder.name)
        # The shared base clip.
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)

    # Scenario: an MKV has a whole-file title, a recording date, and different titles on its tracks; export audio to M4A.
    # Expectation: the M4A keeps the file's title and date and has exactly one title key. A failure means the track title
    # wins over the file title, or two titles differing only in capitals appear.
    def test_1_m4a_from_an_mkv_with_titled_tracks(self):
        # The MKV to create.
        source = self.folder / 'titled.mkv'
        # Copy the base clip into MKV (-c copy, no re-encode), setting a file title, a date, and titles on the first audio and video tracks.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata', 'title=Whole File', '-metadata', 'date_recorded=2024-05-06',
                  '-metadata:s:a:0', 'title=Track Name', '-metadata:s:v:0', 'title=Picture Name', source)
        # Where the M4A goes.
        output = self.folder / 'titled.m4a'
        # Run the real audio export; the callback ignores progress.
        worker.export_audio(source, output, lambda _: None)
        # Read the output's file-level tags into a dictionary with lower-case keys so case does not matter.
        tags = {k.lower(): v for k, v in worker.probe(output)['format'].get('tags', {}).items()}
        # The title must be the file's title, not a track's.
        self.assertEqual(tags.get('title'), 'Whole File')
        # The recording date must be carried over.
        self.assertEqual(tags.get('date_recorded'), '2024-05-06')
        # No second title, whatever its capitals.
        # Ask ffprobe (found next to ffmpeg) for the raw format tags as JSON, so a duplicate-in-other-capitals would show.
        shown = subprocess.run((media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_entries',
                                'format_tags', '-of', 'json', str(output)), capture_output=True, text=True).stdout
        # Exactly one key equals 'title' in any capitalisation.
        self.assertEqual([k for k in json.loads(shown)['format']['tags'] if k.lower() == 'title'], ['title'])

    # Scenario: a two-letter SubRip cue ('OK') is on screen across a cut point in a join. Expectation: the join is refused
    # with 'on screen across the cut' and no file is written. A failure means a real short cue is mistaken for an empty gap sample and silently cut.
    def test_2_a_short_subrip_cue_across_a_cut_is_still_refused(self):
        # A cue of two letters ("OK") is a real cue, not an empty gap sample of MP4 text.
        # The first clip: base plus a text track with one cue from 1.5 s to 2.6 s.
        clip = media.add_text(self.base, self.folder / 'ok.mkv', cues=[(1500, 2600, 'OK')])
        # The second clip: a different clip with a cue from 0.1 s to 0.6 s.
        other = media.add_text(media.make_clip(self.folder / 'other.mp4', media.H264, 1, seconds=3),
                               self.folder / 'other.mkv', cues=[(100, 600, 'No')])
        # Where the join would go.
        output = self.folder / 'ok-joined.mkv'
        # The helper raises AssertionError when it cannot join; capture that.
        with self.assertRaises(AssertionError) as caught:
            # Join other whole, then clip from 2 s; the cut at 2 s falls inside the 'OK' cue.
            sections_joined([(other, None, None), (clip, 2, None)], output, times=True)
        # The refusal names the real problem.
        self.assertIn('on screen across the cut', str(caught.exception))
        # No partial file remains.
        self.assertFalse(output.exists())

    # Scenario: an MKV audio track is tagged en-GB (British English) and saved to MP4 and MOV. Expectation: the file keeps
    # an 'elng' box with en-GB and the index (moov) comes before the media (mdat), so it plays before fully loading.
    # A failure means regional language is lost or the file is not fast-start.
    def test_3_a_regional_language_keeps_the_index_at_the_front(self):
        # The MKV to create.
        mkv = self.folder / 'gb.mkv'
        # Copy the base clip, giving the audio track the plain language eng first.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', mkv)
        # mkvpropedit edits the MKV in place: set the first audio track's language to the regional code en-GB.
        subprocess.run(['mkvpropedit', str(mkv), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       capture_output=True)
        # Check both MP4 and MOV.
        for extension in ('mp4', 'mov'):
            # Report each format separately.
            with self.subTest(extension=extension):
                # Where the saved copy goes.
                output = self.folder / f'gb.{extension}'
                # Run the real remux.
                worker.remux(mkv, output, lambda _: None)
                # Collect the extended-language ('elng') box payloads from every track.
                held = [value for track in worker.library.mp4_track_properties(output).values()
                        for key, value in track['language_boxes'] if key == b'elng']
                # Drop the 4-byte version/flags header and trailing NULs; what remains must be b'en-GB'.
                self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])
                # Read the file's layout summary.
                layout = worker.library.movie_layout(output)
                # fast_start must be True: the index is ahead of the media.
                self.assertTrue(layout['fast_start'], layout)
                # The index box really comes before the media box.
                # List the top-level atom (box) names in order.
                top = [kind for kind, _ in worker.library.atoms(output.read_bytes())]
                # moov (index) must come before mdat (media data).
                self.assertLess(top.index(b'moov'), top.index(b'mdat'), top)

    # Test helper. Builds an MP4 with a mov_text subtitle track from (start ms, end ms, words) cues. Takes a name, a clip
    # number and the cue list; returns the clip path. Writes several files in the scratch folder.
    def make_text_clip(self, name, number, cues):
        # Generate the picture-and-sound part.
        base = media.make_clip(self.folder / f'{name}-base.mp4', media.H264, number)
        # Path of the SubRip (.srt) subtitle file to write.
        listing = self.folder / f'{name}.srt'
        # Write one SRT block per cue: counter, 'start --> end' timestamps (seconds below 10 only), the words and a blank line.
        listing.write_text(''.join(f'{n}\n00:00:0{a // 1000},{a % 1000:03} --> 00:00:0{b // 1000},{b % 1000:03}\n{w}\n\n'
                                   for n, (a, b, w) in enumerate(cues, 1)), encoding='utf-8')
        # Output clip path.
        clip = self.folder / f'{name}.mp4'
        # Mux base and subtitles together, copying streams and converting the text to mov_text (MP4's subtitle format) tagged English.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-i', listing, '-map', '0', '-map', '1',
                  '-c', 'copy', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', clip)
        # Give back the clip path.
        return clip

    # Scenario: join two text clips to MKV, MP4 and MOV where the second clip's chosen part (from 2 s) holds no cue.
    # Expectation: the join succeeds and the joined subtitle track keeps exactly the first clip's two cues. A failure means a
    # section without cues aborts the whole join.
    def test_4_a_section_with_no_cue_still_joins(self):
        # First clip with two cues.
        first = self.make_text_clip('cue-a', 0, [(200, 900, 'hello'), (1100, 1700, 'second')])
        # Second clip with one early cue that falls outside the part used.
        second = self.make_text_clip('cue-b', 1, [(200, 900, 'only early')])
        # Try all three output formats.
        for destination in ('mkv', 'mp4', 'mov'):
            # Report each format separately.
            with self.subTest(output=destination):
                # Where the join goes.
                output = self.folder / f'nocue.{destination}'
                # The second clip's chosen part (from 2 s) holds none of its cues.
                # The job dictionary the app would send. acceptDetailLoss=True lets it proceed past warnings; trims keep 0-2 s of the first and 2-3 s of the second.
                job = {'sources': [str(first), str(second)], 'destination': str(output), 'acceptDetailLoss': True,
                       'trims': [{'start': '0', 'end': '2'}, {'start': '2', 'end': '3'}]}
                # Stub the run log and capture stdout (as 'shown') so a failure can print what the worker said.
                # Above the statement because the with-line is backslash-continued.
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as shown:
                    # A failed job exits with SystemExit.
                    try:
                        # Run the real join.
                        worker.run_join_job(job)
                    # On failure, fail the test showing the last 1500 characters of output.
                    except SystemExit:
                        # Fail with the worker's own output for diagnosis.
                        self.fail(shown.getvalue()[-1500:])
                # Probe the joined file.
                movie = worker.join_probe(output)
                # Unpack exactly one subtitle stream; a different count raises ValueError and fails the test.
                [text] = [t for t in movie['streams'] if t['codec_type'] == 'subtitle']
                # The words of the surviving cues must be exactly the first clip's two.
                self.assertEqual([w for _, _, w in worker.text_track_cues(output, text['index'])], ['hello', 'second'])

    # Scenario: put_back_regional_languages is called when the language editor raises ValueError for the code zz-ZZ.
    # Expectation: no exception escapes and the copied file still exists. A failure means a bad language code stops a remux.
    def test_unmappable_regional_code_does_not_stop_a_remux(self):
        # Source MKV to create.
        mkv = self.folder / 'odd.mkv'
        # Copy the base clip into MKV.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy', mkv)
        # Make the language editor raise ValueError as it would for an unmappable code.
        with patch.object(worker, 'editor_language', side_effect=ValueError('Use a recognised language code.')):
            # The MP4 that will receive the language boxes.
            copy = self.folder / 'copy.mp4'
            # Make the MP4 copy.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mkv, '-map', '0', '-c', 'copy', copy)
            # Call the function with a made-up track and zz-ZZ; it must swallow the error.
            worker.put_back_regional_languages(copy, '.mp4', [({'index': 1}, None, None)], {1: 'zz-ZZ'},
                                               lambda _: None)
        # The copy is still there: the run was not aborted.
        self.assertTrue(copy.is_file())


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
