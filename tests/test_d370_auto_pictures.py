# Automatic chapter pictures for an input file's chapters, in remux (D-370, D-373, #551).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; the real FFmpeg and FFprobe. Nothing is played, and no real film is read."""
# io captures what the worker prints; sys extends the import path; tempfile makes scratch folders.
import io
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
# Path for file names; patch and mock to spy on frame taking and to fake colour facts.
from pathlib import Path
from unittest import mock
from unittest.mock import patch

# src/ holds the product modules; tests/ holds the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The product modules under test.
import chapter_files
import chapter_pictures as pictures
import chapters
import job_control
import remux_helper as worker
# The shared fixtures: generated clips with chapters, and the job helpers of the trim tests.
import chapter_fixtures as fx
import media_fixtures as media
try:
    import apple_check
except ImportError:
    apple_check = None
from test_remux_trim import remux_job, run_job

# The three chapters every source here has, as (start ms, end ms, title).
CHAPTERS = [(0, 3000, 'A'), (3000, 6500, 'B'), (6500, 10000, 'C')]
# Whether FFmpeg and its libx265 encoder exist (the HDR case needs it).
HAVE = bool(media.FFMPEG)
# The colour facts `_video_facts` returns, for the tests that fake them.
def colour(transfer='', profiles=()):
    # The dict the code reads.
    return {'transfer': transfer, 'profiles': list(profiles), 'matrix': 'bt2020nc', 'range': 'tv', 'primaries': 'bt2020',
            'peak': 1000.0}


# Makes a clip in which every picture differs, so no two chapters can get the same picture by accident.
def make_clip(path, seconds=10, extra=()):
    # H.264 with B-frames and a keyframe each second, 25 pictures a second, and a tone for sound.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f"color=c=black:s=320x180:r=25:d={seconds},geq=lum='mod(N*13,200)+20':cb=128:cr=128",
              '-f', 'lavfi', '-i', f'sine=d={seconds}', '-c:v', 'libx264', '-g', '25', '-bf', '2', '-pix_fmt', 'yuv420p',
              *extra, '-c:a', 'aac', '-shortest', path)
    # The path.
    return Path(path)


# The chapters of a finished MP4, with their pictures, read back the way the app reads them.
def read_back(path, folder):
    # The document, read from the file.
    document, _ = chapter_files.read_mp4(path, str(folder))
    # The top-level chapters.
    return chapters.plain_chapters(document)


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class AutomaticPicturesInRemux(unittest.TestCase):
    # One source with three chapters (an MKV), a scratch folder, and a spy that records every frame taken.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        # (#567) Another test module (test_b84_better_frame and others) sets MEEDYA_IMAGE_PREPARE and never puts it back, which
        # changes which frame is chosen (2.0 s instead of 1.5 s). These tests were written without the helper, so run them
        # without it, whatever ran before; the setting comes back when this class finishes.
        # (Python 3.9 has no enterClassContext, so the patch is started by hand and stopped at class cleanup.)
        patcher = mock.patch.dict(os.environ)
        # Start it: it keeps a copy of the environment.
        patcher.start()
        # Put the environment back when the class finishes.
        cls.addClassCleanup(patcher.stop)
        # Remove the leaked setting.
        os.environ.pop('MEEDYA_IMAGE_PREPARE', None)
        # The plain clip and the MKV with chapters.
        base = make_clip(cls.root / 'base.mp4')
        cls.source = media.add_text(base, cls.root / 'source.mkv', chapters=CHAPTERS)
        # A counter that gives each test its own folder.
        cls.count = 0

    # A fresh folder for each test.
    def place(self):
        # Count up.
        type(self).count += 1
        # Make it.
        folder = self.root / f'case{self.count}'
        folder.mkdir()
        # Hand it back.
        return folder

    # Runs one remux job with a spy on frame taking. Returns (text printed, failed, [(file name, picture time)]).
    def remux_with_spy(self, job, fake=None):
        # The frames taken.
        taken = []
        # The real function, called through the spy.
        real = pictures._grab_at

        # Records the call, then does the real work (or the fake one).
        def spy(path, frame, at, *rest, **more):
            # Remember the file and the time.
            taken.append((Path(path).name, round(at, 3)))
            # A fake may raise or return.
            if fake:
                return fake(len(taken), real, path, frame, at, *rest, **more)
            # The real grab.
            return real(path, frame, at, *rest, **more)
        # Run the job with the spy in place.
        with patch.object(pictures, '_grab_at', spy):
            printed, failed = run_job(job)
        # The three results.
        return printed, failed, taken

    # Scenario: a plain remux of an MKV with three chapters to MP4. Expects a picture for each chapter, taken from the
    # SOURCE at the picture at or before each start, one Run Log line for each, and the stage name. A failure means
    # the setting does nothing, or takes frames from the new file.
    def test_plain_remux_makes_a_picture_for_each_chapter(self):
        # The output.
        folder = self.place()
        out = folder / 'out.mp4'
        # Run.
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out))
        # It worked.
        self.assertFalse(failed, printed[-2000:])
        # The frames came from the source, at 0 s, 3 s and the picture at or before 6.5 s.
        self.assertEqual(taken, [('source.mkv', 0.0), ('source.mkv', 3.0), ('source.mkv', 6.48)])
        # One line for each, and the stage.
        for number in (1, 2, 3):
            # The line.
            self.assertIn(f'Chapter picture {number} of 3', printed)
        # The stage name the app shows.
        self.assertIn('Making chapter pictures', printed)
        # Every chapter of the output holds a picture.
        self.assertEqual([bool(c.get('picture')) for c in read_back(out, folder / 'read')], [True, True, True])

    # Scenario: the job turns the setting off. Expects no frame taken and no pictures. A failure means the per-file or
    # global choice is ignored.
    def test_off_makes_none(self):
        # The output.
        folder = self.place()
        out = folder / 'out.mp4'
        # Run with the choice off.
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out, chapterPictures=False))
        # It worked and took nothing.
        self.assertFalse(failed, printed[-2000:])
        self.assertEqual(taken, [])
        # No chapter has a picture.
        self.assertEqual([bool(c.get('picture')) for c in read_back(out, folder / 'read')], [False, False, False])

    # Scenario: chapters with gaps, remuxed to MP4 and MOV with automatic pictures ON and OFF. Expects the same chapter
    # starts and ends (gaps closed, last end unchanged) from ffprobe and from Apple's reader (D-056, D-057). A failure
    # means adding the pictures rewrote the chapters and stretched the last one to the movie's length (4.000167 s).
    def test_pictures_on_write_the_same_chapter_times_as_off(self):
        # A source whose chapters have gaps.
        folder = self.place()
        gaps = media.add_text(make_clip(folder / 'gapbase.mp4', seconds=5), folder / 'gaps.mkv',
                              chapters=[(0, 1000, 'a'), (2000, 2500, 'b'), (3000, 4000, 'c')])
        # Both containers that cannot hold gaps.
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                times, pictured, apple = {}, {}, {}
                # Pictures on, then off.
                for label, flag in (('on', True), ('off', False)):
                    out = folder / f'{label}{extension}'
                    printed, failed = run_job(remux_job(gaps, out, chapterPictures=flag))
                    self.assertFalse(failed, printed[-2000:])
                    # Chapters as ffprobe reads them.
                    times[label] = [(float(c['start_time']), float(c['end_time']), c['tags']['title'])
                                    for c in worker.probe(out)['chapters']]
                    # Whether the chapters hold pictures.
                    pictured[label] = [bool(c.get('picture')) for c in read_back(out, folder / f'read{label}{extension}')]
                    # Apple's reader, where the repository has it.
                    if apple_check is not None:
                        apple[label] = apple_check.chapters(out)
                # The pictures were really made in one case only, and the times are the same and closed.
                self.assertEqual(pictured['on'], [True, True, True])
                self.assertEqual(pictured['off'], [False, False, False])
                self.assertEqual(times['on'], times['off'])
                # Apple's reader gives the closed chapters for the rewritten file, and reads it exactly as it reads the
                # untouched FFmpeg file. Apple takes the last chapter's end from the movie's length (5 s) in both. An
                # earlier expectation of 4 s held only while the rewrite doubled each track's reference box, which made
                # Apple drop the picture, sound and subtitle tracks, so the movie looked 4 s long.
                if apple:
                    self.assertEqual(apple['on'], apple['off'])
                    self.assertEqual(apple['on'], [(0, 2, 'a'), (2, 3, 'b'), (3, 5, 'c')])
                self.assertEqual(times['on'], [(0, 2, 'a'), (2, 3, 'b'), (3, 4, 'c')])

    # Scenario: the output is MKV, which cannot keep chapter pictures. Expects none taken and no loss line. A failure
    # means work is wasted or a false loss is reported.
    def test_mkv_output_makes_none(self):
        # The output.
        folder = self.place()
        out = folder / 'out.mkv'
        # Run.
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out))
        # No frame, no failure.
        self.assertFalse(failed, printed[-2000:])
        self.assertEqual(taken, [])
        # No loss is claimed.
        self.assertNotIn('not kept', printed)

    # Scenario: the output is made again from a file that already holds the pictures (so every chapter has one), and
    # then again. Expects the pictures to stay exactly as they were and no frame to be taken: a second run adds nothing.
    # A failure means pictures are replaced or piled up.
    def test_existing_pictures_are_kept_and_a_second_run_adds_nothing(self):
        # First run from the MKV.
        folder = self.place()
        first = folder / 'first.mp4'
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, first))
        self.assertFalse(failed, printed[-2000:])
        # The pictures of the first output.
        before = [c['picture']['sha256'] for c in read_back(first, folder / 'r1')]
        # Remux that file to a new MP4: it carries the pictures and makes none.
        second = folder / 'second.mp4'
        printed, failed, taken = self.remux_with_spy(remux_job(first, second))
        self.assertFalse(failed, printed[-2000:])
        # Nothing was taken from the file.
        self.assertEqual(taken, [])
        # The pictures are the same ones.
        self.assertEqual([c['picture']['sha256'] for c in read_back(second, folder / 'r2')], before)

    # Scenario: the source MP4 holds a picture for chapter 1 only (made by hand), and the setting is on. Expects chapter 1
    # to keep its picture and the other two to get frames. A failure means an existing picture is changed.
    def test_a_picture_that_exists_is_never_changed(self):
        # Chapters of the source MP4: write all three, then give only the first a picture through the document.
        folder = self.place()
        document = {'editions': [chapters.new_edition(
            [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}], 'children': [], 'extra': [],
              'enabled': True, 'hidden': False, 'uid': 0, 'end': None} for ms, _, title in CHAPTERS], True, 1)],
            'pictureFolder': str(folder / 'p')}
        # A real picture file in the folder.
        (folder / 'p').mkdir()
        grey = folder / 'grey.jpg'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=64x36', '-frames:v', '1', grey)
        picture = pictures.store(str(folder / 'p'), grey.read_bytes(), 'file', 'grey', 'jpeg')
        # Chapter 1 holds it.
        chapters.plain_chapters(document)[0]['picture'] = picture
        # Run the step on a copy of the source made by FFmpeg; the document is the person's edited chapters.
        out = folder / 'out.mp4'
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out, chapters=document))
        self.assertFalse(failed, printed[-2000:])
        # Only the two without a picture were taken.
        self.assertEqual([time for _, time in taken], [3.0, 6.48])
        # The first chapter still holds the grey picture.
        held = read_back(out, folder / 'read')
        self.assertEqual(held[0]['picture']['sha256'], picture['sha256'])
        self.assertTrue(all(c.get('picture') for c in held))

    # A document of the three chapters where only the first holds a picture the person chose.
    def mixed_document(self, folder):
        document = {'editions': [chapters.new_edition(
            [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}], 'children': [], 'extra': [],
              'enabled': True, 'hidden': False, 'uid': 0, 'end': None} for ms, _, title in CHAPTERS], True, 1)],
            'pictureFolder': str(folder / 'p')}
        (folder / 'p').mkdir()
        grey = folder / 'grey.jpg'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=64x36', '-frames:v', '1', grey)
        chapters.plain_chapters(document)[0]['picture'] = pictures.store(str(folder / 'p'), grey.read_bytes(), 'file', 'grey', 'jpeg')
        return document

    # Scenario A: edited chapters where only chapter 1 has a picture, the job says no automatic pictures, the output is MP4.
    # Expects an immediate plain refusal before any remux work (no output, no frame taken), and success with it on.
    # A failure means the person waits for a whole remux that is refused at the very end.
    def test_mixed_pictures_with_automatic_off_are_refused_at_the_start(self):
        folder = self.place()
        document = self.mixed_document(folder)
        out = folder / 'off.mp4'
        with patch.object(worker, 'remux', side_effect=AssertionError('the remux must not start')):
            printed, failed, taken = self.remux_with_spy(remux_job(self.source, out, chapters=document, chapterPictures=False))
        self.assertTrue(failed)
        self.assertIn('Make chapter pictures automatically', printed)
        self.assertIn('Nothing was changed', printed)
        self.assertEqual(taken, [])
        self.assertFalse(out.exists())
        # The same list is fine when pictures will be made.
        out = folder / 'on.mp4'
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out, chapters=document, chapterPictures=True))
        self.assertFalse(failed, printed[-2000:])
        self.assertTrue(all(c.get('picture') for c in read_back(out, folder / 'read')))

    # Scenario B1: the frame chosen for a chapter cannot be taken exactly, but the picture at or before its start can. Expects
    # one retry, every chapter pictured and the job to succeed.
    def test_a_failed_frame_is_tried_once_more_at_the_start_picture(self):
        folder = self.place()
        out = folder / 'retry.mp4'

        # Fails the second call (the chapter at 3 s) only.
        def fake(count, real, path, frame, at, *rest, **more):
            if count == 2:
                raise ValueError('FFmpeg gave the picture at another time')
            return real(path, frame, at, *rest, **more)
        # The second chapter's choice is a picture 10 later than its start picture (as a clear-picture choice may be).
        real_choice, calls = pictures.choose_frame, []

        def later(source, start_s, limit_s=None):
            number, why = real_choice(source, start_s, limit_s)
            calls.append(number)
            return (number + 10, 'later') if len(calls) == 2 else (number, why)
        with patch.object(pictures, 'choose_frame', later):
            printed, failed, taken = self.remux_with_spy(remux_job(self.source, out), fake)
        self.assertFalse(failed, printed[-2000:])
        self.assertEqual(len(taken), 4)
        self.assertAlmostEqual(taken[2][1], 3.0, delta=0.01)
        self.assertTrue(all(c.get('picture') for c in read_back(out, folder / 'read')))

    # Scenario B2: one frame cannot be taken at all, chapter 1 holds the person's picture. Expects the chapter step to fail
    # with the chapter named and "Nothing was changed", not the generic 'edited chapters have a problem'.
    def test_a_frame_that_cannot_be_taken_names_the_chapter_for_a_mixed_list(self):
        folder = self.place()
        document = self.mixed_document(folder)
        out = folder / 'fail.mp4'

        # Every frame at 3 s fails, also on the retry.
        def fake(count, real, path, frame, at, *rest, **more):
            if abs(at - 3.0) < 0.01:
                raise ValueError('no frame')
            return real(path, frame, at, *rest, **more)
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out, chapters=document), fake)
        self.assertTrue(failed)
        self.assertIn('Nothing was changed', printed)
        self.assertIn('B', printed)
        self.assertNotIn('edited chapters have a problem', printed)

    # Scenario: a trim from 1 s to 3 s of a 4 s clip with chapters at 0, 1.5 and 3 s. Expects the chapter in force at the
    # cut (the first) to get the frame at the cut start (1 s), the second the frame at its own start (1.5 s) in the
    # ORIGINAL, and the third, which starts at the cut end, to be dropped. A failure means pictures are taken from the cut
    # copy, at wrong times, or the first chapter has none.
    def test_a_trim_takes_the_first_chapter_from_the_cut_start(self):
        # A generated 4 s clip (a keyframe each second) with three chapters, as an MKV.
        folder = self.place()
        short = fx.flat_mp4(folder, 'short.mp4', [(0, 1500, 'A'), (1500, 3000, 'B'), (3000, 4000, 'C')],
                            media.make_clip(folder / 'plain.mp4', media.H264, 0))
        out = folder / 'cut.mp4'
        # The edited document: the three chapters as the person saw them, on the original's timeline.
        document = {'editions': [chapters.new_edition(
            [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}], 'children': [], 'extra': [],
              'enabled': True, 'hidden': False, 'uid': 0, 'end': None} for ms, _, title in [(0, 0, 'A'), (1500, 0, 'B'), (3000, 0, 'C')]],
            True, 1)], 'pictureFolder': ''}
        # Run with a trim.
        printed, failed, taken = self.remux_with_spy(remux_job(short, out, trim={'start': '1', 'end': '3'}, chapters=document))
        self.assertFalse(failed, printed[-2500:])
        # Every frame came from the original file; two chapters remain.
        self.assertEqual([name for name, _ in taken], ['short.mp4', 'short.mp4'])
        # The first at the cut start, the second at its own start.
        self.assertAlmostEqual(taken[0][1], 1.0, delta=0.05)
        self.assertAlmostEqual(taken[1][1], 1.5, delta=0.05)
        # Both chapters of the output hold a picture.
        held = read_back(out, folder / 'read')
        self.assertEqual((len(held), all(c.get('picture') for c in held)), (2, True))

    # Scenario: HDR (PQ) video from libx265. Expects the pictures to be made, flagged approximate when this FFmpeg has no
    # zscale, and the approximate sentence in the Run Log once. A failure means HDR is refused or the note is missing.
    @unittest.skipUnless(HAVE and 'libx265' in media.run(media.FFMPEG, '-hide_banner', '-encoders').decode(), 'libx265 is needed')
    def test_hdr_pictures_are_made_and_said_to_be_approximate(self):
        # A PQ clip.
        folder = self.place()
        hdr = make_clip(folder / 'hdr.mp4', 6, ('-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-x265-params',
                                                'colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:log-level=none'))
        # Give it chapters in an MKV, then remux to MP4.
        mkv = media.add_text(hdr, folder / 'hdr.mkv', chapters=[(0, 3000, 'A'), (3000, 6000, 'B')])
        out = folder / 'hdr-out.mp4'
        # Without the exact filter the colours are approximate; with it they are exact.
        approximate = not pictures.tonemapping_available(fx.TOOLS)
        # Run.
        printed, failed, taken = self.remux_with_spy(remux_job(mkv, out))
        self.assertFalse(failed, printed[-2000:])
        # Two pictures taken.
        self.assertEqual(len(taken), 2)
        # The sentence appears once when approximate, never otherwise.
        self.assertEqual(printed.count(pictures.APPROXIMATE_NOTE), 1 if approximate else 0)

    # Scenario: Dolby Vision profile 5 (faked, as the other tests do). Expects no pictures and ONE Run Log line giving
    # the reason, and the remux itself to succeed. A failure means pictures with wrong colours or a failed remux.
    def test_dolby_vision_profile_5_is_refused_with_one_line(self):
        # Fake the colour facts.
        folder = self.place()
        out = folder / 'dv.mp4'
        # Run with the fake.
        with patch.object(pictures, '_video_facts', return_value=colour('', [5])):
            printed, failed, taken = self.remux_with_spy(remux_job(self.source, out))
        # The remux worked, took no frame, and said so once.
        self.assertFalse(failed, printed[-2000:])
        self.assertEqual(taken, [])
        self.assertEqual(printed.count('No chapter pictures were added to the new file'), 1)
        # No chapter holds a picture.
        self.assertFalse(any(c.get('picture') for c in read_back(out, folder / 'read')))

    # Scenario: the frame for the second chapter cannot be taken. Expects NONE of the new pictures to be added (MP4 keeps
    # pictures for every chapter or none) and one Run Log line that names the chapter. A failure means a half-pictured file.
    def test_one_failed_frame_adds_none_and_names_the_chapter(self):
        # Make the second grab fail.
        def fake(number, real, *arguments, **more):
            # The second frame fails.
            if number == 2:
                raise ValueError('no such picture')
            # The others work.
            return real(*arguments, **more)
        folder = self.place()
        out = folder / 'out.mp4'
        # Run.
        printed, failed, taken = self.remux_with_spy(remux_job(self.source, out), fake)
        # The remux still worked.
        self.assertFalse(failed, printed[-2000:])
        # One line, naming chapter B and the reason.
        self.assertEqual(printed.count('No chapter pictures were added to the new file'), 1)
        self.assertIn('B (no such picture)', printed)
        # No chapter holds a picture.
        self.assertFalse(any(c.get('picture') for c in read_back(out, folder / 'read')))

    # Scenario: the person presses Stop while the second picture is being taken. Expects the stop to reach the job and no
    # output file to be published. A failure means a stopped job leaves a half-made file.
    def test_stop_during_the_pictures_publishes_nothing(self):
        # The second grab is the stop.
        def fake(number, real, *arguments, **more):
            # Stop on the second.
            if number == 2:
                raise job_control.Cancelled()
            # The first works.
            return real(*arguments, **more)
        folder = self.place()
        out = folder / 'out.mp4'
        # The job stops with Cancelled, which is not an ordinary error.
        with self.assertRaises(job_control.Cancelled):
            self.remux_with_spy(remux_job(self.source, out), fake)
        # Nothing was published.
        self.assertFalse(out.exists())


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class FillMissingAndCheck(unittest.TestCase):
    # One clip, a scratch folder.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name)
        # The clip.
        cls.clip = make_clip(cls.root / 'clip.mp4')

    # Three chapter dicts (starts in nanoseconds) as the model holds them.
    def three(self):
        # Chapters at 0, 3 and 6.5 seconds.
        return [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}]} for ms, _, title in CHAPTERS]

    # Scenario: three chapters, one file. Expects one probe of the file for the whole batch (not one for each chapter), and
    # a second call to add nothing. A failure means a long film would be probed again for every chapter.
    def test_the_source_is_probed_once_and_a_second_call_adds_nothing(self):
        # A folder for the pictures.
        folder = self.root / 'pictures'
        folder.mkdir()
        # The chapters.
        chapter_list = self.three()
        # Count the probes of the clip.
        real = chapter_files.probe_summary
        probes = []

        # Records the call.
        def counted(path, *rest, **more):
            # Only the clip is counted.
            if Path(path).name == 'clip.mp4':
                probes.append(path)
            # The real probe.
            return real(path, *rest, **more)
        # Run.
        with patch.object(chapter_files, 'probe_summary', counted):
            added = pictures.fill_missing(chapter_list, [(0, None, self.clip, 0)], str(folder), fx.TOOLS, lambda line: None)
        # Three pictures and one probe.
        self.assertEqual((added, len(probes)), (3, 1))
        # Every chapter holds one.
        self.assertTrue(all(c.get('picture') for c in chapter_list))
        # A second call adds nothing and takes no frame.
        with patch.object(pictures, '_grab_at', side_effect=AssertionError('frame taken')):
            self.assertEqual(pictures.fill_missing(chapter_list, [(0, None, self.clip, 0)], str(folder), fx.TOOLS, lambda line: None), 0)

    # Scenario: two clips joined, the second starting at 10 s of the join with a shift of 10. Expects a chapter at 12 s of
    # the join to get the frame at 2 s of the second clip, and one at 3 s the frame at 3 s of the first. A failure means
    # joined chapters take their frames from the wrong clip.
    def test_each_chapter_takes_its_frame_from_the_clip_it_falls_in(self):
        # Two files (the same clip twice, under two names).
        other = self.root / 'other.mp4'
        other.write_bytes(self.clip.read_bytes())
        # The places: first clip 0 to 10 s, second 10 to 20 s.
        places = [(0.0, 10.0, self.clip, 0.0), (10.0, 20.0, other, 10.0)]
        # Chapters at 3 s, 12 s and a made-up one at 10 s.
        chapter_list = [{'start': 3_000_000_000, 'names': []}, {'start': 12_000_000_000, 'names': []},
                        {'start': 10_000_000_000, 'names': []}]
        # A folder.
        folder = self.root / 'joined'
        folder.mkdir()
        # The frames taken.
        taken = []
        real = pictures._grab_at

        # Record, then really take it.
        def spy(path, frame, at, *rest, **more):
            # Remember the file and the time.
            taken.append((Path(path).name, round(at, 3)))
            # Take it.
            return real(path, frame, at, *rest, **more)
        # Run.
        with patch.object(pictures, '_grab_at', spy):
            added = pictures.fill_missing(chapter_list, places, str(folder), fx.TOOLS, lambda line: None)
        # All three were made, each from its own clip (the one at 10 s is the start of the second clip).
        self.assertEqual(added, 3)
        self.assertEqual(sorted(taken), [('clip.mp4', 3.0), ('other.mp4', 0.0), ('other.mp4', 2.0)])

    # Scenario: a join of two generated clips with chapters, made to MP4. Expects a picture for every chapter of the
    # joined file, taken from the clips (never the new file). A failure means joined chapters get no pictures.
    def test_a_join_to_mp4_makes_pictures_from_the_clips(self):
        # Two clips with chapters.
        folder = self.root / 'join'
        folder.mkdir()
        # Chapters of 2 s each.
        first = fx.flat_mp4(folder, 'one.mp4', [(0, 2000, 'One'), (2000, 4000, 'Two')])
        second = fx.flat_mp4(folder, 'two.mp4', [(0, 2000, 'Three'), (2000, 4000, 'Four')])
        out = folder / 'joined.mp4'
        # The frames taken.
        taken = []
        real = pictures._grab_at

        # Record, then really take it.
        def spy(path, frame, at, *rest, **more):
            # Remember the file and the time.
            taken.append((Path(path).name, round(at, 3)))
            # Take it.
            return real(path, frame, at, *rest, **more)
        # Stub the run log and capture the output, as the other join tests do.
        with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), patch.object(worker, 'close_run_log'), \
                patch('sys.stdout', new_callable=io.StringIO), patch.object(pictures, '_grab_at', spy):
            worker.run_join_job({'sources': [str(first), str(second)], 'destination': str(out)})
        # Four chapters, four pictures, none taken from the joined file.
        held = read_back(out, folder / 'read')
        self.assertEqual(len(held), 4)
        self.assertTrue(all(c.get('picture') for c in held))
        self.assertEqual(len(taken), 4)
        self.assertNotIn('joined.mp4', [name for name, _ in taken])

    # Scenario: the check before a save, with a clip whose frames would all fail. Expects the check to take no frame at all
    # (it only promises the count and size). A failure means every edit decodes frames again.
    def test_the_check_never_decodes_a_frame(self):
        # Chapters written into a copy of the clip.
        target = self.root / 'checked.mp4'
        target.write_bytes(self.clip.read_bytes())
        # A document of three chapters, read after writing them.
        rows = [(0, 3_000_000_000, {'und': 'A'}), (3_000_000_000, 6_500_000_000, {'und': 'B'}),
                (6_500_000_000, 10_000_000_000, {'und': 'C'})]
        # The chapter writer of MP4 files.
        import chapter_mp4
        chapter_mp4.write_chapters(target, rows, ['und'])
        # Read it back as the app does.
        document, _ = chapter_files.read_document(target, fx.TOOLS)
        # Any frame taken fails the test.
        with patch.object(pictures, '_grab_at', side_effect=AssertionError('frame taken')), \
                patch.object(pictures, 'grab_frame', side_effect=AssertionError('frame taken')), \
                patch.object(pictures, 'grab_frames', side_effect=AssertionError('frames taken')):
            check = chapter_files.check_job({'source': str(target), 'document': document, 'pictureFolder': str(self.root),
                                             'automaticPictures': True}, fx.TOOLS)
        # The count and the size are promised.
        self.assertTrue(any('3 chapter picture(s) will be made' in note and '0.9 MB' in note for note in check['notes']), check['notes'])


# The app files the editor depends on; compiled with the check program, no window is opened (same list as test_b84_suggest_pictures.py).
SWIFT_FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift',
               'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift',
               'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')
# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# The Swift compiler, or None (then the build test is skipped).
SWIFTC = shutil.which('swiftc')


# Builds and runs the Swift check of the setting and the Generate Chapter Pictures button. A failure means the setting does not
# default on, a stored off is lost, the button's reasons are wrong, or Undo needs more than one step.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class SettingAndButton(unittest.TestCase):
    # Scenario: compile the real editor code with the check program (MemorySettings only) and run it; it prints DONE only when every check passes.
    def test_the_setting_defaults_on_and_the_button_follows_its_rules(self):
        # A scratch folder for the build, removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Resolve symlinks so the compiler sees one stable path.
            root = Path(folder).resolve()
            # swiftc treats a file called main.swift as the program's top-level code.
            (root / 'main.swift').write_text((ROOT / 'tests' / 'd370_pictures_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            # Where the compiled program will be.
            program = root / 'd370-check'
            # The CPU type for the target triple.
            arch = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
            # Compile the app files, the in-memory settings and main.swift into one program.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{arch}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), *[str(ROOT / 'src' / src_folder(name) / name) for name in SWIFT_FILES],
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(root / 'main.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # A failed build shows the end of the compiler's message.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program with scratch HOME and TMPDIR, so nothing real is touched.
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120,
                                 env={'HOME': str(root), 'TMPDIR': str(root), 'PATH': '/usr/bin:/bin'})
            # The output names the failed checks.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # DONE is printed only after every check ran.
            self.assertIn('DONE', ran.stdout)


# The worker's Generate Chapter Pictures action, through the same function the app calls (`--modify-chapters`).
@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class GenerateAction(unittest.TestCase):
    # Scenario: three chapters, no pictures; then a frame that fails. Expects pictures and progress lines for the first, and for the second an
    # unchanged document and a sentence naming the chapter. A failure means the button adds some pictures only, or says nothing.
    def test_the_action_adds_all_or_none_and_prints_progress(self):
        # A scratch folder and a clip.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clip = make_clip(root / 'clip.mp4')
            (root / 'p').mkdir()
            # A document of three chapters with no picture, as the app sends it.
            document = {'editions': [chapters.new_edition(
                [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}], 'children': [], 'extra': [],
                  'enabled': True, 'hidden': False, 'uid': 0, 'end': None} for ms, _, title in CHAPTERS], True, 1)]}
            job = {'document': document, 'action': 'generate-pictures', 'edition': 0, 'path': [], 'source': str(clip),
                   'pictureFolder': str(root / 'p'), 'tools': fx.TOOLS}
            # Run it and read the lines it prints.
            printed = io.StringIO()
            with patch('sys.stdout', printed):
                reply = chapter_files.modify_job(job)
            # Three pictures, a step line for each, and no sentence.
            self.assertEqual(reply['pictures'], 3)
            self.assertEqual(printed.getvalue().count('MEEDYA_STEP=Making the picture for chapter'), 3)
            self.assertIn('MEEDYA_PROGRESS=1.000', printed.getvalue())
            self.assertTrue(all(c.get('picture') for c in chapters.plain_chapters(reply['document'])))
            # Now a frame that fails: none are added and the sentence names the chapter.
            fresh = {'editions': [chapters.new_edition(
                [{'start': ms * 1_000_000, 'names': [{'name': title, 'language': 'und'}], 'children': [], 'extra': [],
                  'enabled': True, 'hidden': False, 'uid': 0, 'end': None} for ms, _, title in CHAPTERS], True, 1)]}
            real = pictures._grab_at
            calls = []

            # The second frame fails.
            def failing(*arguments, **more):
                calls.append(1)
                if len(calls) == 2:
                    raise ValueError('no such picture')
                return real(*arguments, **more)
            with patch.object(pictures, '_grab_at', failing), patch('sys.stdout', io.StringIO()):
                reply = chapter_files.modify_job(dict(job, document=fresh))
            self.assertEqual(reply['pictures'], 0)
            self.assertFalse(any(c.get('picture') for c in chapters.plain_chapters(reply['document'])))
            self.assertIn('B (no such picture)', ' '.join(reply['pictureMessages']))


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the TestCase classes above.
    unittest.main()
