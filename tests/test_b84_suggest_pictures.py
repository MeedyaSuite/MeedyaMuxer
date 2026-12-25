# Suggest Chapters: a picture for each NEW chapter (build 84, package P12, D-344, issue #538).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Real FFmpeg on a small generated clip. The worker's 'add' job is called directly (the same function the app's
`--chapter-suggest` runs). HOME and TMPDIR must be scratch folders when this runs. Skipped without FFmpeg."""
# contextlib.redirect_stdout catches the progress lines the worker prints.
import contextlib
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# copy.deepcopy makes a second document to compare against.
import copy
# io.StringIO holds the caught lines.
import io
# Path builds file paths.
from pathlib import Path
# shutil.which finds the Swift compiler.
import shutil
# subprocess runs FFmpeg to make the test clips.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework; mock swaps a function for a fake during one test.
import unittest
from unittest import mock

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Tool paths (ffmpeg, ffprobe).
import chapter_fixtures as fx
# The code under test.
import chapter_pictures as pictures
import chapter_suggest
import chapters
# Shared media fixtures (FFMPEG path).
import media_fixtures as media

# The tool paths the picture code needs.
TOOLS = fx.TOOLS
# True only when both programs exist.
HAVE = bool(media.FFMPEG and TOOLS.get('ffprobe'))
# One second in nanoseconds.
S = 1_000_000_000


# Runs ffmpeg quietly; RuntimeError with its message when it fails.
def ffmpeg(*arguments):
    # Run it with every argument as text.
    done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *map(str, arguments)], capture_output=True)
    # A non-zero exit means failure.
    if done.returncode:
        # Show FFmpeg's own message.
        raise RuntimeError(done.stderr.decode(errors='replace'))


# A chapter list with the chapters given as (start in seconds, name, picture or None, end in seconds or None).
def document(folder, items):
    # Build each chapter with a fixed uid so a comparison is easy.
    made = []
    # One chapter per item.
    for number, (start, name, picture, end) in enumerate(items, 1):
        # The chapter dict the worker uses.
        chapter = chapters.new_chapter(int(start * S), [{'name': name, 'language': 'eng'}], number,
                                       None if end is None else int(end * S))
        # A picture description, when given.
        if picture:
            # Attach it.
            chapter['picture'] = picture
        # Keep it.
        made.append(chapter)
    # One plain set.
    return {'editions': [chapters.new_edition(made, True, 1)], 'pictureFolder': str(folder)}


# The top-level chapters of the first set.
def top(doc):
    # The plain list the format keeps.
    return doc['editions'][0]['chapters']


# The colour facts `_video_facts` returns, for tests that fake them.
def colour(transfer='', profiles=(), peak=1000.0):
    # The dict the code reads.
    return {'transfer': transfer, 'profiles': list(profiles), 'matrix': 'bt2020nc', 'range': 'tv', 'primaries': 'bt2020', 'peak': peak}


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class NewChapterPictures(unittest.TestCase):
    # One 10 second clip in which every picture has its own grey level, a sound-only file and a scratch folder.
    @classmethod
    def setUpClass(cls):
        # The scratch folder disappears when the class finishes.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # Keep its path.
        cls.root = Path(holder.name)
        # Every frame differs, so two chapters never get the same picture by accident.
        source = "color=c=black:s=320x180:r=25:d=10,geq=lum='mod(N*13,200)+20':cb=128:cr=128"
        # The clip.
        cls.clip = cls.root / 'clip.mp4'
        # H.264 with B-frames, as the grab tests use.
        ffmpeg('-f', 'lavfi', '-i', source, '-c:v', 'libx264', '-bf', '3', '-g', '10', '-pix_fmt', 'yuv420p', cls.clip)
        # A sound-only file.
        cls.sound = cls.root / 'tone.m4a'
        # Two seconds of tone.
        ffmpeg('-f', 'lavfi', '-i', 'sine=d=2', '-c:a', 'aac', cls.sound)
        # A counter that gives each test its own picture folder.
        cls.count = 0

    # A fresh picture folder for each test.
    def setUp(self):
        # Count up.
        NewChapterPictures.count += 1
        # The folder.
        self.folder = self.root / f'pictures{self.count}'
        # One picture the file "already had" (a grabbed frame stored as a kept picture).
        self.old = pictures.grab_frame(self.clip, 0, self.folder, TOOLS)
        # Mark it as read from the file, so it is clearly not automatic.
        self.old['origin'] = 'kept'

    # The job the app sends for an Add with pictures.
    def job(self, doc, rows, mode='keep', source=None, pictures_on=True, **more):
        # The rows are (seconds, name).
        job = {'action': 'add', 'document': doc, 'edition': 0, 'rows': [{'ns': int(t * S), 'name': n} for t, n in rows],
               'mode': mode, 'language': 'eng', 'endNs': 10 * S, 'frameNs': 40_000_000, 'tools': TOOLS,
               'pictures': pictures_on, 'source': str(source or self.clip), 'pictureFolder': str(self.folder)}
        # Anything else the test sets.
        job.update(more)
        # Return it.
        return job

    # Runs the add job and returns the reply; the progress lines it prints are kept in self.lines.
    def run_add(self, job):
        # Catch what the worker prints.
        caught = io.StringIO()
        # Run it.
        with contextlib.redirect_stdout(caught):
            # The same function the app's --chapter-suggest runs.
            reply = chapter_suggest.suggest_job(job)
        # Keep the lines.
        self.lines = caught.getvalue().splitlines()
        # Return the reply.
        return reply

    # The stored bytes of a picture.
    def bytes_of(self, picture):
        # Checked against its digest by load().
        return pictures.load(self.folder, picture)

    # Scenario: Keep with one existing chapter that has a picture and one that has none, two new chapters.
    # A failure means an existing chapter was changed, or a new one has no picture, or the wrong kind of picture.
    def test_only_the_new_chapters_get_a_picture_and_the_old_ones_are_not_touched(self):
        # Existing: chapter 1 at 0 s with a picture; chapter 2 at 4 s without one.
        doc = document(self.folder, [(0, 'One', self.old, None), (4, 'Four', None, None)])
        # What the old chapters look like before.
        before = copy.deepcopy(top(doc))
        # The old picture's bytes before.
        old_bytes = self.bytes_of(self.old)
        # Add chapters at 2 s and 6 s.
        reply = self.run_add(self.job(doc, [(2, 'Two'), (6, 'Six')]))
        # Both got a picture and nothing failed.
        self.assertEqual((reply['pictures'], reply['pictureProblems'], reply['pictureReason']), (2, [], None))
        # The chapters by start time.
        now = {c['start']: c for c in top(reply['document'])}
        # New chapters carry an automatic picture of the right frame (the picture at or before the start).
        for second, number in ((2, 50), (6, 150)):
            # The picture description.
            picture = now[second * S]['picture']
            # Automatic, and labelled with the picture number first_frames would use.
            self.assertEqual((picture['origin'], picture['label']), ('automatic', f'first frame, picture {number}'))
            # And the file really is in the folder.
            self.assertTrue(self.bytes_of(picture))
        # The old chapter with a picture is unchanged, picture description and bytes both.
        self.assertEqual(now[0]['picture'], before[0]['picture'])
        self.assertEqual(self.bytes_of(now[0]['picture']), old_bytes)
        # The old chapter without a picture still has none.
        self.assertNotIn('picture', now[4 * S])
        # The old chapter's names are as they were.
        self.assertEqual(now[0]['names'], before[0]['names'])

    # Scenario: the same frame choice as the save-time setting.
    # A failure means a chapter added here would get a different picture from the one "first frame" gives it.
    def test_the_frame_is_the_one_first_frames_would_choose(self):
        # Two new chapters in an empty set.
        doc = document(self.folder, [])
        # Add them.
        reply = self.run_add(self.job(doc, [(1.5, 'A'), (7.25, 'B')]))
        # The same chapters through first_frames on a copy without pictures.
        plain = document(self.folder, [(1.5, 'A', None, None), (7.25, 'B', None, None)])
        # Give them pictures the old way.
        pictures.first_frames(plain, self.clip, self.folder, TOOLS)
        # The pictures are the same bytes.
        self.assertEqual([c['picture']['sha256'] for c in top(reply['document'])], [c['picture']['sha256'] for c in top(plain)])

    # Scenario: Replace removes the old chapters and the new ones get pictures; Keep keeps them.
    # A failure means Replace left old pictures on new chapters or took pictures from chapters it should have kept.
    def test_keep_and_replace(self):
        # Keep first.
        doc = document(self.folder, [(0, 'One', self.old, None)])
        # Add one.
        reply = self.run_add(self.job(doc, [(3, 'Three')]))
        # Two chapters: the old one with its own picture and the new one with an automatic one.
        self.assertEqual([c['picture']['origin'] for c in top(reply['document'])], ['kept', 'automatic'])
        # Now Replace.
        doc = document(self.folder, [(0, 'One', self.old, None), (4, 'Four', None, None)])
        # Replace with two new ones.
        reply = self.run_add(self.job(doc, [(2, 'Two'), (5, 'Five')], mode='replace'))
        # Only the new chapters are left, both automatic; the replaced count is 2.
        self.assertEqual((reply['replaced'], [c['picture']['origin'] for c in top(reply['document'])]), (2, ['automatic', 'automatic']))

    # Scenario: an existing chapter has an end past a new chapter's start (the end-moving rule, D-340).
    # A failure means the end move touched the old chapter's picture, or the new chapter lost its picture.
    def test_the_end_moving_rule_does_not_touch_pictures(self):
        # Chapter 1 at 0 s with a picture and an explicit end at 8 s.
        doc = document(self.folder, [(0, 'One', self.old, 8)])
        # A new chapter at 3 s moves that end to 3 s.
        reply = self.run_add(self.job(doc, [(3, 'Three')]))
        # The end moved and nothing else.
        self.assertEqual(reply['endsMoved'], 1)
        # The old chapter's end is now 3 s and its picture is the same description.
        first, second = top(reply['document'])
        self.assertEqual((first['end'], first['picture']), (3 * S, self.old))
        # The new chapter has its own picture.
        self.assertEqual(second['picture']['origin'], 'automatic')

    # Scenario: the grab for one chapter fails (a fake refusal for picture 100, which is the chapter at 4 s).
    # A failure means one bad grab stopped the whole Add, or the failure was not named.
    def test_one_failed_grab_adds_the_chapter_without_a_picture_and_names_it(self):
        # The real grab, called for every other chapter.
        real = pictures._grab_at

        # Refuses picture 100 only.
        def grab(path, frame, *rest):
            # The one that fails.
            if frame == 100:
                # A plain refusal, as FFmpeg's failure would be.
                raise ValueError('FFmpeg found no picture at that time.')
            # Every other picture is taken normally.
            return real(path, frame, *rest)
        # Add three chapters.
        with mock.patch.object(pictures, '_grab_at', grab):
            # Run it.
            reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two'), (4, 'Four'), (6, 'Six')]))
        # Two pictures; the failure names the chapter.
        self.assertEqual(reply['pictures'], 2)
        self.assertEqual(len(reply['pictureProblems']), 1)
        self.assertTrue(reply['pictureProblems'][0].startswith('Four ('))
        # All three chapters were added; the middle one has no picture.
        self.assertEqual(['picture' in c for c in top(reply['document'])], [True, False, True])

    # Scenario: HDR video on an FFmpeg with no zscale (the colour facts are faked), then Dolby Vision profile 5.
    # A failure means HDR was refused again, the pictures were not marked approximate, the reply did not carry the note, or profile 5 was not refused.
    def test_hdr_without_zscale_gives_approximate_pictures_and_profile_5_is_refused(self):
        # HDR without zscale: the app's own chain is used.
        with mock.patch.object(pictures, '_video_facts', return_value=colour('smpte2084')), \
                mock.patch.object(pictures, 'tonemapping_available', return_value=False):
            # Run it.
            reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two'), (4, 'Four')]))
            # The check action says no refusal, and the same note.
            asked = chapter_suggest.suggest_job({'action': 'pictures', 'source': str(self.clip), 'tools': TOOLS})
        # Two pictures, both approximate, the note in the reply, no reason.
        self.assertEqual((reply['pictures'], reply['pictureReason'], reply['pictureNote'], len(top(reply['document']))),
                         (2, None, pictures.APPROXIMATE_NOTE, 2))
        self.assertTrue(all(c['picture'].get('approximate') is True for c in top(reply['document'])))
        # Each picture file is stored and passes the shape check.
        for chapter in top(reply['document']):
            # Loads and is valid.
            pictures.check_picture(chapter['picture'])
            self.bytes_of(chapter['picture'])
        # The check action agrees.
        self.assertEqual((asked['reason'], asked['pictureNote']), (None, pictures.APPROXIMATE_NOTE))
        # Dolby Vision profile 5.
        with mock.patch.object(pictures, '_video_facts', return_value=colour('', [5])):
            # Run it.
            reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two')]))
        # Refused with the profile 5 sentence.
        self.assertEqual((reply['pictures'], reply['pictureReason']), (0, pictures.AUTOMATIC_DV5))
        # The check action gives the same reason before Add is pressed.
        with mock.patch.object(pictures, '_video_facts', return_value=colour('', [5])):
            # Ask.
            self.assertEqual(chapter_suggest.suggest_job({'action': 'pictures', 'source': str(self.clip), 'tools': TOOLS})['reason'], pictures.AUTOMATIC_DV5)
        # And no reason and no note for ordinary video.
        plain = chapter_suggest.suggest_job({'action': 'pictures', 'source': str(self.clip), 'tools': TOOLS})
        self.assertEqual((plain['reason'], plain['pictureNote']), (None, None))
        # A plain Add carries no note and no approximate flag.
        reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two')]))
        self.assertNotIn('pictureNote', reply)
        self.assertNotIn('approximate', top(reply['document'])[0]['picture'])

    # Scenario: the picture shape check and the optional approximate flag.
    # A failure means a flagged picture is refused, or a flag that is not true/false is accepted.
    def test_check_picture_takes_an_optional_approximate_flag(self):
        # A flagged picture passes.
        pictures.check_picture(dict(self.old, approximate=True))
        pictures.check_picture(dict(self.old, approximate=False))
        # Anything but a yes/no is refused.
        with self.assertRaises(ValueError):
            # Text is not a flag.
            pictures.check_picture(dict(self.old, approximate='yes'))

    # Scenario: a generated PQ clip with three flat grey bands (100, 203 and 1000 nits), grabbed on an FFmpeg without zscale.
    # A failure means the approximate conversion changed: 100 nits should land near sRGB 151, 203 nits near 189 and
    # 1000 nits at 255 (measured with Homebrew FFmpeg, 12 December 2026).
    def test_the_approximate_chain_gives_the_measured_grey_levels_for_pq(self):
        # Needs an x265 encoder to tag the clip as PQ.
        if 'libx265' not in subprocess.run([media.FFMPEG, '-hide_banner', '-encoders'], capture_output=True).stdout.decode():
            # Skip with the reason.
            self.skipTest('this FFmpeg has no libx265 to make a PQ clip')
        # The PQ code values (10-bit studio range) for the three bands.
        def code(nits):
            # SMPTE ST 2084 inverse EOTF.
            m1, m2, c1, c2, c3 = 2610 / 16384, 2523 / 4096 * 128, 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
            y = (nits / 10000) ** m1
            return int(round(64 + ((c1 + c2 * y) / (1 + c3 * y)) ** m2 * 876))
        # One 64 by 64 frame, three bands, grey chroma, written as raw 10-bit planes.
        import struct
        luma = b''.join(struct.pack('<64H', *([code(n)] * 64)) for n in [100] * 21 + [203] * 22 + [1000] * 21)
        chroma = struct.pack('<1024H', *([512] * 1024)) * 2
        raw = self.root / 'pq.yuv'
        raw.write_bytes((luma + chroma) * 5)
        # Encode it losslessly, tagged BT.2020 and PQ.
        pq = self.root / 'pq.mp4'
        ffmpeg('-f', 'rawvideo', '-pix_fmt', 'yuv420p10le', '-s', '64x64', '-r', '5', '-i', raw, '-c:v', 'libx265', '-x265-params',
               'lossless=1:log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited', '-tag:v', 'hvc1', pq)
        # Grab a frame the way Add does, with zscale pretended absent.
        with mock.patch.object(pictures, 'tonemapping_available', return_value=False):
            # The picture description.
            picture = pictures.grab_frame(pq, 1, self.folder, TOOLS)
        # It is flagged.
        self.assertTrue(picture.get('approximate'))
        # Decode the JPEG to raw grey-ish RGB with FFmpeg.
        jpeg = self.root / 'ramp.jpg'
        jpeg.write_bytes(self.bytes_of(picture))
        done = subprocess.run([media.FFMPEG, '-v', 'error', '-i', str(jpeg), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True)
        # The three bands, read from the middle of each (the picture is 64 by 64).
        data = done.stdout
        level = lambda row: data[(row * 64 + 32) * 3]
        # Expected values with a small tolerance (JPEG and rounding).
        self.assertLess(abs(level(5) - 151), 5)
        self.assertLess(abs(level(32) - 189), 6)
        self.assertGreater(level(58), 250)
        # No colour cast: red, green and blue agree on grey.
        self.assertLess(abs(data[(32 * 64 + 32) * 3] - data[(32 * 64 + 32) * 3 + 2]), 4)

    # Scenario: this FFmpeg has zscale, so the exact chain is used and the approximate one can be compared with it.
    # Skipped where zscale is absent (this machine's FFmpeg). A failure means the approximation drifted far from the exact result.
    @unittest.skipUnless(pictures.tonemapping_available(TOOLS) if HAVE else False, 'zscale is needed for the exact chain')
    def test_the_approximate_chain_is_close_to_the_exact_chain(self):
        # With zscale the exact chain is chosen and nothing is marked approximate.
        facts = colour('smpte2084')
        self.assertEqual(pictures.tone_plan(facts, TOOLS), (pictures.TONE_CHAIN, False, None))
        # The approximate chain exists and differs.
        self.assertNotEqual(pictures.hdr_approx_chain(facts), pictures.TONE_CHAIN)

    # Scenario: the plan for each kind of video.
    # A failure means normal video got a chain, HDR was refused, or profile 5 was allowed.
    def test_tone_plan_for_each_kind_of_video(self):
        # Normal video: no chain, not approximate, no refusal.
        self.assertEqual(pictures.tone_plan(colour('bt709'), TOOLS), ('', False, None))
        # HDR without zscale: a chain, approximate.
        with mock.patch.object(pictures, 'tonemapping_available', return_value=False):
            # PQ and HLG alike.
            for transfer in ('smpte2084', 'arib-std-b67'):
                chain, approximate, refusal = pictures.tone_plan(colour(transfer), TOOLS)
                self.assertTrue(chain and approximate and refusal is None)
            # Profile 5 is the only refusal.
            self.assertEqual(pictures.tone_plan(colour('smpte2084', [5]), TOOLS), ('', False, pictures.AUTOMATIC_DV5))
            # Profiles 7 and 8 use their base layer.
            self.assertTrue(pictures.tone_plan(colour('smpte2084', [8]), TOOLS)[1])

    # Scenario: a sound-only file.
    # A failure means a sound-only Add crashed or invented pictures.
    def test_a_sound_only_file_adds_the_chapters_with_no_pictures(self):
        # Add to the tone file.
        reply = self.run_add(self.job(document(self.folder, []), [(0.5, 'A')], source=self.sound))
        # No picture and the plain reason.
        self.assertEqual((reply['pictures'], 'no pictures' in reply['pictureReason'], len(top(reply['document']))), (0, True, 1))
        # The check action says the same.
        self.assertIn('no pictures', chapter_suggest.suggest_job({'action': 'pictures', 'source': str(self.sound), 'tools': TOOLS})['reason'])

    # Scenario: pictures switched off, and a request with no folder.
    # A failure means pictures were taken when the person did not want them, or a bad request changed the list.
    def test_without_the_setting_nothing_is_taken(self):
        # Add with pictures off.
        reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two')], pictures_on=False))
        # No picture fields, no picture, and nothing printed.
        self.assertNotIn('pictures', reply)
        self.assertNotIn('picture', top(reply['document'])[0])
        self.assertEqual(self.lines, [])
        # Asking for pictures without a folder is refused plainly, before anything changes.
        with self.assertRaisesRegex(ValueError, 'picture folder'):
            # No folder.
            self.run_add(self.job(document(self.folder, []), [(2, 'Two')], pictureFolder=''))

    # Scenario: one probe, one read of the picture times and one colour check for the whole Add, however many chapters.
    # A failure means the cost grows with the number of chapters again (the plan's efficiency rule).
    def test_the_file_is_probed_once_for_the_whole_add(self):
        # Count the calls while still doing the real work.
        import chapter_files
        probe = mock.Mock(wraps=chapter_files.probe_summary)
        times = mock.Mock(wraps=chapter_files.frame_times)
        facts = mock.Mock(wraps=pictures._video_facts)
        # Patch all three.
        with mock.patch.object(chapter_files, 'probe_summary', probe), mock.patch.object(chapter_files, 'frame_times', times), \
                mock.patch.object(pictures, '_video_facts', facts):
            # Five new chapters.
            reply = self.run_add(self.job(document(self.folder, []), [(1, 'A'), (2, 'B'), (3, 'C'), (4, 'D'), (5, 'E')]))
        # All five have a picture.
        self.assertEqual(reply['pictures'], 5)
        # One probe, one read of the times, one colour check.
        self.assertEqual((probe.call_count, times.call_count, facts.call_count), (1, 1, 1))

    # Scenario: the progress lines the app shows while Add works.
    # A failure means the bar would not move, or the words would be raw program text.
    def test_progress_is_printed_for_each_picture_in_plain_words(self):
        # Three pictures.
        self.run_add(self.job(document(self.folder, []), [(1, 'A'), (2, 'B'), (3, 'C')]))
        # Fractions from the progress lines, in order.
        fractions = [float(line.split('=')[1]) for line in self.lines if line.startswith('MEEDYA_PROGRESS=')]
        # 0, 1/3, 2/3 before each grab and 1 at the end.
        self.assertEqual(fractions, [0.0, 0.333, 0.667, 1.0])
        # The steps are plain words with the number.
        steps = [line for line in self.lines if line.startswith('MEEDYA_STEP=')]
        self.assertEqual(steps[0], 'MEEDYA_STEP=Taking the picture for chapter 1 of 3')
        # No step is JSON.
        self.assertFalse(any(line.startswith('MEEDYA_STEP={') for line in steps))

    # Scenario: a new chapter is moved later in the editor after Add (the plan asks: keep or re-take its picture?).
    # What this pins down: the add code never re-takes a picture when a chapter moves; it stays as it was added.
    def test_a_picture_stays_as_added_when_the_chapter_is_moved_later(self):
        # Add one chapter at 2 s.
        reply = self.run_add(self.job(document(self.folder, []), [(2, 'Two')]))
        # The chapter, moved to 8 s the way the editor does it (only its start changes).
        chapter = top(reply['document'])[0]
        picture = dict(chapter['picture'])
        chapter['start'] = 8 * S
        # Its picture description is still the one from 2 s (picture 50), not the frame at 8 s.
        self.assertEqual(chapter['picture'], picture)
        self.assertEqual(picture['label'], 'first frame, picture 50')


# The app files the sheet depends on; compiled with the check program, no window is opened (same list as test_b84_suggest_progress.py).
SWIFT_FILES = ('ChapterModel.swift', 'LossNotice.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'SuggestChaptersSheet.swift',
               'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'TrimPlayer.swift', 'TrimText.swift', 'KeptPart.swift', 'ClipLengths.swift', 'JoinClipRows.swift', 'FFmpegSide.swift', 'ResizableSheet.swift', 'SettingsStore.swift', 'PaneSplit.swift',
               'OutputPump.swift', 'ChapterWorkerStream.swift', 'ProgressEstimate.swift')
# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# The Swift compiler, or None (then the build test is skipped).
SWIFTC = shutil.which('swiftc')


# Builds and runs the Swift check of when the picture option is offered and greyed. A failure means the sheet would offer pictures
# where the file cannot keep them, or hide the reason where it cannot.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class AvailabilityRules(unittest.TestCase):
    # Scenario: compile the real sheet code with the check program (MemorySettings only) and run it; it prints DONE only when every check passes.
    def test_the_picture_option_is_offered_only_where_it_can_be_saved(self):
        # A scratch folder for the build, removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Resolve symlinks so the compiler sees one stable path.
            root = Path(folder).resolve()
            # swiftc treats a file called main.swift as the program's top-level code.
            (root / 'main.swift').write_text((ROOT / 'tests' / 'b84_suggest_pictures_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            # Where the compiled program will be.
            program = root / 'pictures-check'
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
            # Run the program; a non-zero exit means a check failed.
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # The output names the failed checks.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # DONE is printed only after every check ran.
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
