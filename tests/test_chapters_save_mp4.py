# Saving chapters in MP4, M4A and MOV by rewriting only the movie index (package C4, D-119, D-120, D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: an end-to-end test of the QuickTime-family chapter save (MP4, M4A, MOV). Chapters there live in
# a text track inside the movie index (the 'moov' box) and optionally in a 'chpl' list. The writer in src/engine/chapter_mp4.py
# and src/engine/chapter_save.py changes only that index and leaves every media byte alone, using helpers from
# src/engine/mp4_edits.py and src/engine/library_metadata.py. This test builds small clips with FFmpeg, saves through the real worker,
# and checks the layout (index in front with or without reserved room, or at the end), the languages (several text
# tracks, an 'elng' extended language box), the contents, and the safety rules (cancel at any stage, damaged result,
# fragmented files). The Trash is a folder. Apple's own reader is used, read only, where swiftc exists.
"""Generated clips only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists. The Trash is a folder.
Nothing is played and no app is launched."""
# hashlib fingerprints byte ranges to prove media bytes did not move.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import hashlib
# json reads FFprobe's JSON output.
import json
# Path builds file paths and reads bytes.
from pathlib import Path
# struct packs and unpacks the big-endian numbers inside MP4 boxes.
import struct
# subprocess runs FFprobe.
import subprocess
# sys gives the import path.
import sys
# tempfile makes the throwaway root folder.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps functions for fakes or failure injectors during one test.
from unittest.mock import patch

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Apple's chapter reader (a small Swift program), used read only.
import chapter_apple
# Job level chapter functions: read, check, modify.
import chapter_files
# Shared fixtures: sample chapter data, tool paths, clip makers.
import chapter_fixtures as fx
# The MP4 chapter writer under test.
import chapter_mp4
# The save engine (staging, verification, digest).
import chapter_save
# The Saver test double that calls the worker's save step.
import chapter_saving as saving
# The chapter model.
import chapters
# Cancellation error.
import job_control
# MP4 box reader helpers (find_boxes, atoms, box, movie_layout).
import library_metadata as library
# Detects FFmpeg and runs commands.
import media_fixtures as media
# Low level MP4 index editing helpers.
import mp4_edits
# The worker whose save_chapters function is under test.
import remux_helper as worker
# Moves the movie index to the front of a file (fast start) with reserved room.
import web_optimised

# One second in nanoseconds, the time unit the chapter model uses.
NS = chapters.NS


# Build one chapter display name entry. Inputs: text and a language tag (default English). Output: the dict form.
def name(text, language='en'):
    # The model stores a display name as {'name': ..., 'language': ...}.
    return {'name': text, 'language': language}


# List the top level boxes of an MP4 file as (type, start, ...) tuples from library.find_boxes.
# Input: path. Output: list. Reads the file once.
def boxes_of(path):
    # Open read-only binary.
    with open(path, 'rb') as file:
        # seek(0, 2) moves to the end and returns the file size, which is the end of the area to scan.
        return list(library.find_boxes(file, 0, file.seek(0, 2)))


def media_digest(path, end=None):
    """A digest of the bytes from the first media data box to `end` (default the end of the file)."""
    # All top level boxes.
    entries = boxes_of(path)
    # The first 'mdat' (media data) box; StopIteration if the file has none.
    first = next(item for item in entries if item[0] == b'mdat')
    # The whole file.
    data = Path(path).read_bytes()
    # SHA-256 of the slice from that box's offset (item[1]) to end.
    return hashlib.sha256(data[first[1]:end]).hexdigest()


# Protects the QuickTime-family chapter save: the right layout method for each file shape, exact languages, no change
# to media bytes or other tracks, and no original harmed by a stop or a damaged result. Skipped without FFmpeg and
# MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SaveQuickTimeTests(unittest.TestCase):
    # Once per class: a temp root and two 6 second source clips.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.root = Path(folder.name)
        # Counter that gives each test its own sub folder.
        cls.number = 0
        # The shared source clip.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # A second clip named for cover tests (not used in this file's tests).
        cls.cover = fx.clip(cls.root, 'cover-base.mp4', seconds=6)

    # Before each test: a fresh numbered folder, a Saver and an empty report dict.
    def setUp(self):
        # Next case number (stored on the class so it keeps counting).
        SaveQuickTimeTests.number += 1
        # This test's own folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The save helper (fake Trash folder, tool paths).
        self.saver = saving.Saver(self.folder)
        # Filled by save() with the method the writer reports ('in place', 'rewrite', 'index at the end').
        self.report = {}

    # Helper (not a test): make an MP4 with chapters from a list of (start ms, end ms, title) rows.
    # front=True moves the index to the front; reserve=True also reserves room after it (via web_optimised), reserve=False
    # uses FFmpeg's +faststart, which leaves no spare room. Output: the path.
    def flat(self, filename='flat.mp4', chapters_=fx.FLAT, front=False, reserve=True):
        # Build the flat MP4 (index at the end) with the chapters.
        path = fx.flat_mp4(self.folder, filename, chapters_, source=self.base)
        # Only move the index when asked.
        if front:
            # With a reserve: use the app's own optimiser, which reports 'done'.
            if reserve:
                # The call is inside the assertion; it must return 'done'.
                self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
            else:
                # Without a reserve: let FFmpeg rewrite the file with faststart into a new name.
                tail = path.with_name('fs-' + path.name)
                # Copy every stream and the chapters, only moving the index.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', path, '-map', '0', '-c', 'copy',
                          '-map_chapters', '0', '-movflags', '+faststart', tail)
                # Use the new file from now on.
                path = tail
        # Give the path to the test.
        return path

    # Helper (not a test): the top level chapters of one edition as the app reads them from the file ([] if none).
    def rows(self, path, edition=0):
        # read_document returns (document, info); take the editions list.
        editions = chapter_files.read_document(path, fx.TOOLS)[0]['editions']
        # An MP4 without chapters has no editions at all.
        return editions[edition]['chapters'] if editions else []

    # Helper (not a test): save through the worker and record which method the writer used into self.report.
    def save(self, path, change):
        """Save through the worker, returning the method the writer used."""
        # The dict to fill in.
        report = self.report
        # The real staging function, so the spy can call through.
        original = chapter_save.stage

        # Spy: adds report= to every call so the writer reports its method.
        def stage(*arguments, **keywords):
            # Inject the report dict.
            keywords['report'] = report
            # Behave exactly like the real function.
            return original(*arguments, **keywords)
        # Install the spy for the duration of the save.
        with patch.object(chapter_save, 'stage', side_effect=stage):
            # Run the save and return its result.
            return self.saver.save(path, change)

    # Helper (not a test): an edit that adds 60 chapters, enough to outgrow the old index space.
    def add_many(self, document):
        """Enough new chapters that the index no longer fits where the old one was."""
        # Sixty chapters 20 ms apart starting at 2 s, each with a long name so the text samples are large.
        document['editions'][0]['chapters'].extend(
            chapters.new_chapter(2_000_000_000 + number * 20_000_000, [name(f'Extra chapter number {number}')])
            for number in range(60))

    # Helper (not a test): an edit that adds one small chapter at 3 s.
    def add_chapter(self, document):
        # One chapter named "Added at three".
        document['editions'][0]['chapters'].append(chapters.new_chapter(3 * NS, [name('Added at three')]))

    # The three layouts ---------------------------------------------------------------------------------------
    # Scenario: index already in front with reserved room, add one chapter. A failure means media bytes moved,
    # the method is not 'in place', fast start was lost, or the file grew by more than a small sample box.
    def test_index_in_front_with_a_reserve_moves_no_media_byte(self):
        # Make the sample: index in front, reserve present.
        path = self.flat('front.mp4', front=True)
        # Layout facts (offsets, fast start flag).
        layout = library.movie_layout(path)
        # File size before the save.
        size = path.stat().st_size
        # A mutable copy of the file, for the digest taken below.
        blanked = bytearray(path.read_bytes())
        # Parse the movie index.
        movie = mp4_edits.read_movie(path)
        # Which tracks are chapter text tracks.
        text, _, tracks = chapter_mp4.chapter_plan(movie)
        for number in text:   # the old names are overwritten with zeros by design, wherever they lie
            # Each text sample: offset and length within the file.
            for _, _, offset, length, _ in mp4_edits.text_samples(tracks[number]):
                # Zero the old chapter text, as the writer will, so the digest is comparable.
                blanked[offset:offset + length] = bytes(length)
        # Offset of the first 'mdat' box.
        first = next(item for item in boxes_of(path) if item[0] == b'mdat')[1]
        # Digest of the media area (with old names zeroed) up to the old end of file.
        before = hashlib.sha256(bytes(blanked[first:size])).hexdigest()
        # Bytes of spare room after the index.
        reserve = mp4_edits.reserve_after_index(path)
        # The sample must really have a generous reserve.
        self.assertGreater(reserve, 100_000)
        # Save with one added chapter.
        self.save(path, self.add_chapter)
        # The writer reports it only touched the index in place.
        self.assertEqual(self.report['method'], 'in place')
        # Still fast start.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # The index did not move.
        self.assertEqual(library.movie_layout(path)['movie_index_offset_bytes'], layout['movie_index_offset_bytes'])
        # The bytes of the media data (everything from the first media box up to the old end) are the same ones.
        saved = path.read_bytes()
        # The original, moved to the fake Trash.
        trashed = (self.saver.trash / f'1-{path.name}').read_bytes()
        # Media area identical to the zero-blanked original.
        self.assertEqual(hashlib.sha256(saved[first:size]).hexdigest(), before)
        # The trashed original has its old size.
        self.assertEqual(len(trashed), size)
        self.assertGreater(len(saved), size)  # only the small new sample box was added
        # And the growth is small (under 200 bytes).
        self.assertLess(len(saved) - size, 200)
        # The chapters read back as intended.
        self.assertEqual([c['names'][0]['name'] for c in self.rows(path)], ['Intro', 'Main', 'Added at three'])
        # The spare room after the index is still generous for the next save (the writer measured 262,153 bytes after, against 262,144 before).
        self.assertGreater(mp4_edits.reserve_after_index(path), 100_000)

    # Scenario: index in front but no spare room, add 60 chapters. A failure means the file is not rewritten once,
    # loses fast start, or does not leave a fresh reserve for next time.
    def test_index_in_front_without_a_reserve_is_rewritten_once_and_stays_fast_start(self):
        # Make the sample: index in front, almost no reserve.
        path = self.flat('noreserve.mp4', front=True, reserve=False)
        # Under 8 bytes cannot even hold a free box.
        self.assertLessEqual(mp4_edits.reserve_after_index(path), 8)
        # Precondition: fast start.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # Save with many chapters.
        self.save(path, self.add_many)
        # The writer had to rewrite the file.
        self.assertEqual(self.report['method'], 'rewrite')
        # Fast start is kept.
        self.assertTrue(library.movie_layout(path)['fast_start'])
        # A new reserve for video was left after the index.
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), mp4_edits.RESERVE_VIDEO)
        # Two original chapters plus 60.
        self.assertEqual(len(self.rows(path)), 62)

    # Scenario: index at the end of the file, setting off. A failure means the layout was changed against the
    # person's setting (D-116, D-122) or the chapter was not added.
    def test_index_at_the_end(self):
        # Make the sample (index at the end).
        path = self.flat('tail.mp4')
        # Precondition: not fast start.
        self.assertFalse(library.movie_layout(path)['fast_start'])
        # Switch the web-optimised setting off through its environment variable.
        with patch.dict('os.environ', {'MEEDYA_WEB_OPTIMISED': '0'}):
            # Save with one added chapter.
            self.save(path, self.add_chapter)
        # The writer appended a new index at the end.
        self.assertEqual(self.report['method'], 'index at the end')
        self.assertFalse(library.movie_layout(path)['fast_start'])  # setting off: the layout is kept (D-116, D-122)
        # Two original chapters plus the new one.
        self.assertEqual(len(self.rows(path)), 3)

    # Scenario: a rewrite is needed but free disk space is faked as 5 bytes. A failure means the writer begins a
    # rewrite it cannot finish, instead of refusing first.
    def test_the_rewrite_is_refused_before_writing_when_there_is_no_room(self):
        # Make the sample that needs a rewrite.
        path = self.flat('noroom.mp4', front=True, reserve=False)
        # Fingerprint before.
        before = saving.sha(path)
        # Fake the free-space query with a tiny stand-in object.
        with patch.object(chapter_mp4.shutil, 'disk_usage', return_value=type('U', (), {'free': 5})()):
            # The refusal states the space needed.
            with self.assertRaisesRegex(ValueError, 'needs .* GB free'):
                self.save(path, self.add_many)
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: the fits() rule. A leftover gap of 1 to 7 bytes cannot hold a box header (8 bytes), so a new index
    # must fit exactly or leave at least 8 bytes. A failure means such a gap would be left, corrupting the box list.
    def test_a_remainder_of_one_to_seven_bytes_cannot_be_a_free_box(self):
        # Exact fit.
        self.assertTrue(chapter_mp4.fits(1000, 1000))
        # Leaves 8 bytes: a valid free box.
        self.assertTrue(chapter_mp4.fits(1000, 992))
        # Leaves 7: too small.
        self.assertFalse(chapter_mp4.fits(1000, 993))
        # Leaves 1: too small.
        self.assertFalse(chapter_mp4.fits(1000, 999))
        # Larger than the space: does not fit.
        self.assertFalse(chapter_mp4.fits(1000, 1001))

    # Contents -----------------------------------------------------------------------------------------------
    # Scenario: MP4, MOV and M4A files with no chapters get two. A failure means the chapter text track, its
    # reference from a media track (sound for M4A, video otherwise) or FFprobe's reading is wrong.
    def test_a_file_with_no_chapters_gets_a_track_and_a_reference_and_m4a_a_sound_reference(self):
        # One sub-test per container extension.
        for extension in ('mp4', 'mov', 'm4a'):
            with self.subTest(extension=extension):
                # The target file.
                target = self.folder / f'none.{extension}'
                # M4A is audio only, so drop the video with -vn.
                extra = ['-vn'] if extension == 'm4a' else []
                # Copy the base clip's streams without chapters.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', *extra, '-c', 'copy',
                          target)
                # No chapters yet.
                self.assertEqual(self.rows(target), [])
                # Fresh private copy of the tool paths.
                self.saver.tools = dict(fx.TOOLS)
                # Save an edition with chapters One (0 s) and Two (2 s).
                self.save(target, lambda d: d['editions'].append(chapters.new_edition(
                    [chapters.new_chapter(0, [name('One')]), chapters.new_chapter(2 * NS, [name('Two')])], True)))
                # Read back the names.
                self.assertEqual([c['names'][0]['name'] for c in self.rows(target)], ['One', 'Two'])
                # Parse the new index.
                movie = mp4_edits.read_movie(target)
                # Which tracks are chapter text tracks and which refer to them.
                text, referring, tracks = chapter_mp4.chapter_plan(movie)
                # One text track.
                self.assertEqual(len(text), 1)
                # One track refers to it.
                self.assertEqual(len(referring), 1)
                # The referring track is the sound track for M4A and the video track otherwise.
                wanted = b'soun' if extension == 'm4a' else b'vide'
                # _handler reads the track's handler type ('soun' or 'vide').
                self.assertEqual(chapter_mp4._handler(tracks[referring[0]]), wanted)
                # Ask FFprobe (independent of the app) for the chapters as JSON.
                probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json',
                                                    str(target)], capture_output=True, text=True).stdout)
                # FFprobe sees both titles.
                self.assertEqual([c['tags']['title'] for c in probed['chapters']], ['One', 'Two'])

    # Scenario: remove all chapters. A failure means a text track, a chpl box or the old names remain.
    def test_removing_all_chapters(self):
        # Make the sample.
        path = self.flat('remove.mp4')
        # Empty the editions and save.
        self.save(path, lambda d: d['editions'].clear())
        # No chapters read back.
        self.assertEqual(self.rows(path), [])
        # Parse the index.
        movie = mp4_edits.read_movie(path)
        # No chapter text tracks.
        self.assertEqual(chapter_mp4.chapter_plan(movie)[0], [])
        # No 'chpl' (Nero style chapter list) box.
        self.assertNotIn(b'chpl', path.read_bytes())
        # The old title text is gone from the file.
        self.assertNotIn(b'Intro', path.read_bytes())

    # Scenario: rename chapters and look for the old names in the raw bytes. A failure means old text lingers in the
    # file, which could leak a deleted or private chapter title.
    def test_old_chapter_bytes_are_zeroed(self):
        # Make the sample with distinctive names.
        path = self.flat('zero.mp4', chapters_=[(0, 2000, 'Secret opening'), (2000, 4000, 'Secret ending')])
        # Precondition: the name is in the file.
        self.assertIn(b'Secret opening', path.read_bytes())
        # Rename each chapter to "Fresh " plus the last six letters of its old name.
        self.save(path, lambda d: [c['names'][0].update(name='Fresh ' + c['names'][0]['name'][-6:])
                                   for c in d['editions'][0]['chapters']])
        # Read the saved file's bytes.
        data = path.read_bytes()
        # Old names are gone.
        self.assertNotIn(b'Secret opening', data)
        # Both of them.
        self.assertNotIn(b'Secret ending', data)
        # New name is present.
        self.assertIn(b'Fresh ending', data)

    # Scenario: 300 chapters. The old 'chpl' list can only hold 255, so it must be left out entirely and the text
    # track must carry all 300. A failure means chapters are cut off or a partial list is written.
    def test_more_than_255_chapters_keep_the_text_track_and_leave_out_the_older_list(self):
        # Make the sample.
        path = self.flat('many.mp4')

        # The edit: replace all chapters with 300 at 15 ms steps.
        def change(document):
            # Slice assignment replaces the list contents in place.
            document['editions'][0]['chapters'][:] = [chapters.new_chapter(number * 15_000_000, [name(f'C{number}')])
                                                      for number in range(300)]
        # Save.
        self.save(path, change)
        # No chpl box.
        self.assertNotIn(b'chpl', path.read_bytes())
        # All 300 chapters read back.
        self.assertEqual(len(self.rows(path)), 300)
        # FFprobe also sees 300.
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        # Count of chapters FFprobe found.
        self.assertEqual(len(probed['chapters']), 300)
        # A second file with few chapters.
        few = self.flat('few.mp4')
        # Add one chapter.
        self.save(few, self.add_chapter)
        # A short list still gets the chpl box.
        self.assertIn(b'chpl', few.read_bytes())

    # Scenario: rewrite a file's index so it uses 64-bit chunk offsets (co64 instead of stco), then save. A failure
    # means files over 4 GiB (which need co64) cannot be edited.
    def test_a_file_with_64_bit_chunk_offsets_is_edited(self):
        # Make the sample.
        path = self.flat('wide.mp4')
        # All bytes.
        data = path.read_bytes()
        # The last top level box.
        index = boxes_of(path)[-1]
        # It must be the movie index.
        self.assertEqual(index[0], b'moov')
        # The index body, after its 8 byte box header.
        body = data[index[1] + 8:]
        # Remapping every offset by zero (identity) must give the body back unchanged.
        wide = mp4_edits._remap_offsets(body, lambda entry: entry, widen=False)
        # Identity check.
        self.assertEqual(wide, body)

        # Recursively rewrite a box payload so every 'stco' (32-bit offsets) becomes 'co64' (64-bit offsets).
        def widen(payload):
            # Accumulated output bytes.
            result = b''
            # Each child box: (type, payload).
            for kind, value in library.atoms(payload):
                # Container boxes hold other boxes: recurse.
                if kind in mp4_edits.CONTAINERS:
                    # Widen the inside.
                    value = widen(value)
                # The chunk offset table itself.
                elif kind == b'stco':
                    # Entry count is a big-endian uint32 after the 4 byte version/flags.
                    count = struct.unpack_from('>I', value, 4)[0]
                    # Keep version/flags and count; repack each entry as an unsigned 64-bit number.
                    value = value[:8] + struct.pack(f'>{count}Q', *struct.unpack_from(f'>{count}I', value, 8))
                    # Rename the box.
                    kind = b'co64'
                # Rebuild the box with its (possibly changed) type and payload.
                result += library.box(kind, value)
            # The widened payload.
            return result
        # Write the file back with the widened index.
        path.write_bytes(data[:index[1]] + library.box(b'moov', widen(body)))
        # Precondition: it now has co64.
        self.assertIn(b'co64', path.read_bytes())
        # Save with one added chapter.
        self.save(path, self.add_chapter)
        # Two original chapters plus the new one.
        self.assertEqual(len(self.rows(path)), 3)

    # Scenario: build a chapter track whose media data starts beyond 4 GiB. A failure means large files get 32-bit
    # offsets that wrap around and point at the wrong bytes.
    def test_the_chapter_track_uses_64_bit_offsets_past_4_gib(self):
        # Data offset of 5 GiB (5 * 2**30) needs 64 bits.
        trak, _ = chapter_mp4.chapter_track(7, 'en', ['A', 'B'], [0, 90_000], 180_000, 6000, 5 * 2 ** 30)
        # co64 present.
        self.assertIn(b'co64', trak)
        # stco absent.
        self.assertNotIn(b'stco', trak)
        # A small offset (1000) fits in 32 bits.
        trak, _ = chapter_mp4.chapter_track(7, 'en', ['A', 'B'], [0, 90_000], 180_000, 6000, 1000)
        # stco is used.
        self.assertIn(b'stco', trak)

    # Scenario: compare our written chapter track with the one FFmpeg writes for the same chapters. A failure means
    # a box differs (sample bytes, handler, gmhd, dinf, sample description, box order, track header), which could make
    # some players reject our chapters.
    def test_the_layout_is_the_one_ffmpeg_writes(self):
        # Reference: FFmpeg made the chapters directly.
        reference = self.flat('reference.mp4', chapters_=[(0, 1500, 'Intro'), (1500, 6000, 'Main')])
        # Ours: start with other values, then rename and move through the app's save.
        ours = self.flat('ours.mp4', chapters_=[(0, 1000, 'x'), (1000, 6000, 'y')])
        # The lambda renames both chapters, then (list is truthy) updates the second chapter's start to 1.5 s.
        self.save(ours, lambda d: [c['names'][0].update(name=n) for c, n in
                                   zip(d['editions'][0]['chapters'], ('Intro', 'Main'))] and
                  d['editions'][0]['chapters'][1].update(start=1_500_000_000))

        # Describe the chapter text track of a file as a tuple of comparable parts.
        def description(path):
            # Parse the index.
            movie = mp4_edits.read_movie(path)
            # The text tracks.
            text, _, tracks = chapter_mp4.chapter_plan(movie)
            # The last one (the newest).
            track = tracks[text[-1]]
            # Its samples: (.., .., offset, length, ..).
            samples = mp4_edits.text_samples(track)
            # File bytes, to cut the samples out.
            data = path.read_bytes()
            # Media box children.
            mdia = dict(library.atoms(track[b'mdia']))
            # Media information children.
            minf = dict(library.atoms(mdia[b'minf']))
            # Sample table children.
            stbl = dict(library.atoms(minf[b'stbl']))
            # Sample bytes, handler, generic media header, data info, sample description, sample table order,
            # media box order, and the track header with the changing fields (ids, times, flags) cut out.
            return ([data[o:o + n] for _, _, o, n, _ in samples], mdia[b'hdlr'], minf[b'gmhd'], minf[b'dinf'],
                    stbl[b'stsd'], list(stbl), [k for k, _ in library.atoms(track[b'mdia'])],
                    track[b'tkhd'][:12] + track[b'tkhd'][24:28] + track[b'tkhd'][32:])
        # Describe both files.
        a, b = description(reference), description(ours)
        # Compare part by part, labelling a failure.
        for number, label in enumerate(('samples', 'hdlr', 'gmhd', 'dinf', 'stsd', 'stbl order', 'mdia order', 'tkhd')):
            # Equal parts only.
            self.assertEqual(a[number], b[number], label)

    # Languages ----------------------------------------------------------------------------------------------
    # Helper (not a test): add French names to both chapters and a German name to the first.
    def languages(self, document):
        # Pair each chapter with its French name.
        for chapter, other in zip(document['editions'][0]['chapters'], ('Intro FR', 'Principal')):
            # Append the French name.
            chapter['names'].append(name(other, 'fr'))
        # Only the first chapter gets a German name; the second must fall back to its main name.
        document['editions'][0]['chapters'][0]['names'].append(name('Intro DE', 'de'))

    # Scenario: names in three languages. A failure means a language is missing as its own text track, the main
    # language is not first or what FFmpeg shows, or the German fallback (D-121 point 3) is not applied.
    def test_several_languages_become_several_chapter_tracks_and_ffmpeg_reads_the_main_one(self):
        # Make the sample.
        path = self.flat('langs.mp4', chapters_=fx.FLAT)
        # Read its document.
        document, _ = chapter_files.read_document(path, fx.TOOLS)
        # Set each existing name's language to English (this local document is not saved; it has no effect below).
        for chapter in document['editions'][0]['chapters']:
            # Assignment on the local copy.
            chapter['names'][0]['language'] = 'en'
        # Save: set the English names and add the French and German ones. The tuple in the lambda runs three calls.
        self.save(path, lambda d: (d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en')),
                                   d['editions'][0]['chapters'][1]['names'].__setitem__(0, name('Main', 'en')),
                                   self.languages(d)))
        # Parse the index.
        movie = mp4_edits.read_movie(path)
        # Chapter text tracks.
        text, referring, tracks = chapter_mp4.chapter_plan(movie)
        self.assertEqual(len(text), 3)  # English, French and German
        # (track, language, ...) entries as the reader finds them.
        found = chapter_files.mp4_chapter_tracks(open(path, 'rb'), movie)
        self.assertEqual([entry[1] for entry in found][0], 'en')  # the main language comes first in the model
        # All three languages are present.
        self.assertEqual(sorted(entry[1] for entry in found), ['de', 'en', 'fr'])
        # FFprobe's own view.
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        self.assertEqual([c['tags']['title'] for c in probed['chapters']], ['Intro', 'Main'])  # the main language
        # The app's own reading (rows, not a document despite the name).
        document = self.rows(path)
        # First chapter has three names in this order.
        self.assertEqual([n['name'] for n in document[0]['names']], ['Intro', 'Intro FR', 'Intro DE'])
        # A chapter with no German name carries its main-language name in the German track (D-121 point 3).
        self.assertEqual({n['language']: n['name'] for n in document[1]['names']}['de'], 'Main')

    # Scenario: the same three languages, read by Apple's own chapter reader (a Swift program). A failure means
    # macOS apps would not see a language track. Skipped when swiftc is missing.
    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_reads_each_language(self):
        # Make the sample.
        path = self.flat('apple.mp4', chapters_=fx.FLAT)
        # Same save as the previous test.
        self.save(path, lambda d: (d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en')),
                                   d['editions'][0]['chapters'][1]['names'].__setitem__(0, name('Main', 'en')),
                                   self.languages(d)))
        # {language: [(seconds, title), ...]} from Apple's reader.
        found = chapter_apple.chapters(path)
        # Three languages.
        self.assertEqual(sorted(found), ['de', 'en', 'fr'])
        # French titles.
        self.assertEqual([title for _, title in found['fr']], ['Intro FR', 'Principal'])
        # English titles.
        self.assertEqual([title for _, title in found['en']], ['Intro', 'Main'])
        # The second English chapter starts at 1.5 s (within a millisecond).
        self.assertAlmostEqual(found['en'][1][0], 1.5, delta=0.001)

    # Scenario: a plain one-language save in MOV and M4A, read by Apple's reader. A failure means Apple's reader
    # cannot find the chapters in those containers. Skipped when swiftc is missing.
    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_reads_a_plain_save_in_mov_and_m4a_too(self):
        # One sub-test per container.
        for extension in ('mov', 'm4a'):
            with self.subTest(extension=extension):
                # Make the sample.
                path = self.flat(f'plain.{extension}')
                # Save with one added chapter.
                self.save(path, self.add_chapter)
                # Apple's reading.
                found = chapter_apple.chapters(path)
                # Titles of the first (only) language group.
                titles = [title for _, title in next(iter(found.values()))]
                # All three chapters.
                self.assertEqual(titles, ['Intro', 'Main', 'Added at three'])

    # Helper (not a test): for every chapter text track return {track number: (language letters from the 'mdhd' box,
    # extended language tag from the 'elng' box or None)}.
    def elng_of(self, path):
        """{track number: (mdhd letters, elng tag or None)} of every chapter text track."""
        # Parse the index and find the chapter text tracks.
        movie = mp4_edits.read_movie(path)
        # Only the list of text track numbers is needed.
        text, _, _ = chapter_mp4.chapter_plan(movie)
        # Result map.
        result = {}
        # Each top level entry of the index.
        for kind, payload in movie:
            # Only 'trak' (track) boxes matter.
            if kind != b'trak':
                continue
            # The track's child boxes by type.
            boxes = chapter_files._children(payload)
            # The track id.
            number = mp4_edits._track_number(boxes)
            # Skip tracks that are not chapter text tracks.
            if number not in text:
                continue
            # The media box's children.
            media_boxes = chapter_files._children(boxes[b'mdia'])
            # The 16 bit packed language from the media header box (three 5-bit letters).
            packed = struct.unpack('>H', chapter_files._mdhd(boxes)[2])[0]
            # Unpack the three letters (add 0x60 to get 'a'..'z').
            letters = ''.join(chr(((packed >> shift) & 31) + 0x60) for shift in (10, 5, 0))
            # The extended language box, if present.
            extended = media_boxes.get(b'elng')
            # Skip 4 bytes of version/flags, trim trailing NULs, decode the tag text.
            result[number] = (letters, extended[4:].rstrip(b'\0').decode() if extended else None)
        # The map.
        return result

    # Scenario: regional English names (en-GB, en-ZA) plus plain French. A failure means regional tags lose their
    # region (no 'elng' box), plain tags get a needless 'elng' box, or the check reports false losses.
    def test_regional_names_are_kept_with_an_elng_box_and_a_plain_tag_gets_none(self):
        # Q-B1 (a), D-124: elng only when the tag says more than its three-letter code.
        path = self.flat('regional.mp4')

        # The edit: first chapter in three languages, second in en-GB only.
        def change(document):
            # Three names for the first chapter.
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA'),
                                                                name('Couleur', 'fr')]
            # One name for the second chapter.
            document['editions'][0]['chapters'][1]['names'] = [name('Main', 'en-GB')]
        # Save.
        self.save(path, change)
        # Three tracks; the two English ones carry an elng tag, French does not.
        self.assertEqual(sorted(self.elng_of(path).values()), [('eng', 'en-GB'), ('eng', 'en-ZA'), ('fra', None)])
        # The names of the first chapter as read back.
        names = self.rows(path)[0]['names']
        # Language to name map.
        self.assertEqual({n['language']: n['name'] for n in names}, {'en-GB': 'Colour', 'en-ZA': 'Color', 'fr': 'Couleur'})
        # A document with regional names, parsed from the RICH sample XML.
        document = chapters.from_matroska_xml(fx.RICH)
        # Replace the first chapter's names with the regional pair.
        document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA')]
        # Ask the checker what an MP4 save would lose.
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp4'}, fx.TOOLS)
        # No language losses may be reported (regional tags are kept).
        self.assertEqual([i for i in result['losses'] if i['kind'] in ('chapter-languages', 'chapter-language-detail')], [])
        # FFprobe's own view.
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        self.assertEqual(probed['chapters'][0]['tags']['title'], 'Colour')   # FFmpeg reads the main language

    # Scenario: Traditional Chinese for Taiwan, Cantonese and Serbo-Croatian. A failure means the three-letter code
    # (most compatible: zho, zho, und) or the full tag in 'elng' is wrong, or the names do not round trip.
    def test_zh_hant_tw_yue_and_sh_get_the_most_compatible_code_and_the_full_tag(self):
        # Make the sample.
        path = self.flat('scripts.mp4')

        # The edit: four names on the first chapter.
        def change(document):
            # The chapter list (named "first" but it is the whole list).
            first = document['editions'][0]['chapters']
            # English, Traditional Chinese (Taiwan), Cantonese, Serbo-Croatian.
            first[0]['names'] = [name('One', 'en'), name('Eins', 'zh-Hant-TW'), name('Yi', 'yue'), name('Jedan', 'sh')]
        # Save.
        self.save(path, change)
        # Sorted by text so the comparison is order independent.
        found = sorted(self.elng_of(path).values(), key=str)
        # English needs no elng; sh has no code so uses 'und'; yue and zh-Hant-TW use the Chinese macrolanguage code.
        self.assertEqual(found, [('eng', None), ('und', 'sh'), ('zho', 'yue'), ('zho', 'zh-Hant-TW')])
        # The names read back by language tag.
        read = {n['language']: n['name'] for n in self.rows(path)[0]['names']}
        # All four round trip.
        self.assertEqual(read, {'en': 'One', 'zh-Hant-TW': 'Eins', 'yue': 'Yi', 'sh': 'Jedan'})

    # Scenario: regional tracks read by Apple's reader. A failure means a regional language does not reach macOS
    # apps. Skipped when swiftc is missing.
    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_lists_each_regional_track_as_measured(self):
        # Plan section 1.7: with elng, en-GB and en-ZA both reach Apple's reader, each with its own names.
        path = self.flat('apple-regional.mp4')

        # The edit: two regional names per chapter.
        def change(document):
            # First chapter.
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA')]
            # Second chapter.
            document['editions'][0]['chapters'][1]['names'] = [name('Main GB', 'en-GB'), name('Main ZA', 'en-ZA')]
        # Save.
        self.save(path, change)
        # Apple's reading.
        found = chapter_apple.chapters(path)
        # British titles.
        self.assertEqual([t for _, t in found['en-GB']], ['Colour', 'Main GB'])
        # South African titles.
        self.assertEqual([t for _, t in found['en-ZA']], ['Color', 'Main ZA'])
        self.assertIn('en', found)   # the one extra, bare-language entry the owner accepted (Q-B1)

    # Scenario: a plain English track beside an en-US track. A failure means Apple's reader mixes the two or the
    # checker reports a false loss. Skipped when swiftc is missing.
    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_finds_a_plain_track_beside_a_regional_one(self):
        # Make the sample.
        path = self.flat('apple-mixed.mp4')

        # The edit: plain and US names.
        def change(document):
            # First chapter.
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en'), name('Color', 'en-US')]
            # Second chapter.
            document['editions'][0]['chapters'][1]['names'] = [name('Main', 'en'), name('Main US', 'en-US')]
        # Save.
        self.save(path, change)
        # Apple's reading.
        found = chapter_apple.chapters(path)
        # US titles.
        self.assertEqual([t for _, t in found['en-US']], ['Color', 'Main US'])
        # A group for the bare language holds the title of each track; the one with its own locale is the plain
        # track's (measured 3 December 2026; the first test of this kind wrongly took the first item, see D-125).
        self.assertEqual([t for _, t in found['en']], ['Colour', 'Main'])
        # A document with the same pair of names.
        document = chapters.from_matroska_xml(fx.RICH)
        # Put them on the first chapter.
        document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en'), name('Color', 'en-US')]
        # Ask the checker what an MP4 save would lose.
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp4'}, fx.TOOLS)
        # No language losses.
        self.assertEqual([i for i in result['losses'] if i['kind'] in ('chapter-languages', 'chapter-language-detail')], [])

    # Scenario: a file whose 'elng' box was written by another tool for en-ZA. A failure means the app reads only
    # the three-letter code and shows 'en' instead of the full tag.
    def test_a_file_with_elng_written_elsewhere_is_read_with_its_full_tag(self):
        # Make the sample.
        path = self.flat('elsewhere.mp4')
        # Save a rename with the en-ZA language (the save writes the elng box).
        self.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en-ZA')))
        # Read it back with the app's reader.
        document, _ = chapter_files.read_document(path, fx.TOOLS)
        # The full tag survives.
        self.assertEqual(document['editions'][0]['chapters'][0]['names'][0]['language'], 'en-ZA')

    # D-120: first set, top level only --------------------------------------------------------------------
    # Scenario: an MKV with two sets, nested, hidden and disabled chapters is converted to MP4 and MOV and saved.
    # A failure means the check does not list what MP4 cannot hold (sets, nesting, hidden, ids) or the save keeps
    # chapters it should have left out.
    def test_a_file_with_two_sets_and_nested_chapters_keeps_only_the_first_sets_top_level(self):
        # Make an MKV with the rich chapter set.
        rich = fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base)
        # One sub-test per output container.
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                # The target file.
                target = self.folder / f'from-rich.{extension}'
                # Copy streams but drop the chapters (-map_chapters -1).
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', rich, '-map', '0', '-map_chapters', '-1',
                          '-c', 'copy', target)
                # The rich document.
                document = chapters.from_matroska_xml(fx.RICH)
                # Give everything a UID.
                chapters.fill_uids(document)
                # Run the checker; the JSON round trip makes a plain copy of the document.
                result = chapter_files.check_job({'source': str(target), 'document': json.loads(json.dumps(document)),
                                                  'output': extension}, fx.TOOLS)
                # Kinds of loss reported.
                kinds = [item['kind'] for item in result['losses']]
                # One note about extra sets.
                self.assertEqual(kinds.count('chapter-sets'), 1)
                # One about nesting.
                self.assertEqual(kinds.count('chapter-nesting'), 1)
                # One about hidden chapters.
                self.assertEqual(kinds.count('chapter-hidden'), 1)
                # And ids are mentioned.
                self.assertIn('chapter-ids', kinds)
                # The nesting item.
                nesting = [item for item in result['losses'] if item['kind'] == 'chapter-nesting'][0]
                # It says how many sub-chapters are dropped.
                self.assertIn('1 sub-chapter(s) of chapter 1', nesting['id'])
                # Fresh private copy of the tool paths.
                self.saver.tools = dict(fx.TOOLS)
                # Save: add the document's editions to the file's (or-expression makes the lambda return d.update's value).
                self.save(target, lambda d: (d['editions'].extend(document['editions']) or
                                             d.update(origin='mkv')))
                # The rows now in the file.
                rows = self.rows(target)
                self.assertEqual([c['names'][0]['name'] for c in rows], ['One'])   # hidden and disabled left out
                # Only one set was stored.
                self.assertEqual(len(chapter_files.read_document(target, fx.TOOLS)[0]['editions']), 1)
                self.assertEqual(rows[0]['start'], 0)  # moved to 0 (D-090)
                # FFprobe's view.
                probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json',
                                                    str(target)], capture_output=True, text=True).stdout)
                # One chapter.
                self.assertEqual(len(probed['chapters']), 1)
                # The nested chapter's name is not in the file.
                self.assertNotIn(b'One-sub', target.read_bytes())

    # Safety -------------------------------------------------------------------------------------------------
    # Scenario: a fragmented MP4 (movie pieces, as streaming files use). A failure means the app edits a file whose
    # layout it does not understand, which could corrupt it.
    def test_a_fragmented_file_is_refused(self):
        # The target file.
        path = self.folder / 'fragmented.mp4'
        # Make a fragmented MP4 (an empty movie index plus fragments).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c', 'copy', '-movflags',
                  'frag_keyframe+empty_moov', path)
        # Fingerprint before.
        before = saving.sha(path)
        # The save must be refused with this wording.
        with self.assertRaisesRegex(ValueError, 'stored in pieces'):
            self.save(path, lambda d: d['editions'].append(chapters.new_edition(
                [chapters.new_chapter(0, [name('A')])], True)))
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: cancel at each of five stages. A failure means a cancel changes the original or leaves temporary
    # files, including the writer's '.mm-' files.
    def test_stopping_at_every_stage_leaves_the_original_untouched_and_nothing_behind(self):
        # Make the sample.
        path = self.flat('stop.mp4', front=True)
        # Fingerprint before.
        before = saving.sha(path)
        # (module, function name) pairs, in the order the save runs them.
        stages = ((chapter_save, 'staged_copy'), (chapter_mp4, 'write_chapters'), (chapter_save, 'verify_quicktime'),
                  (chapter_save, 'packet_digest'), (worker, 'trash_original_and_publish'))
        # One sub-test per stage.
        for module, function in stages:
            with self.subTest(stage=function):
                # Make that stage raise the cancellation error.
                with patch.object(module, function, side_effect=job_control.Cancelled()):
                    # The save must end with Cancelled.
                    with self.assertRaises(job_control.Cancelled):
                        self.saver.save(path, self.add_chapter)
                # File unchanged.
                self.assertEqual(saving.sha(path), before)
                # No temporary files.
                self.assertEqual(self.saver.leftovers(path), [])
                # No '.mm-' working files either.
                self.assertEqual([p.name for p in path.parent.iterdir() if p.name.startswith('.mm-')], [])

    # Scenario: cancel inside the full rewrite (make_fast_start). A failure means the half-made rewrite is left on disk.
    def test_a_stop_inside_the_rewrite_leaves_nothing_behind(self):
        # Make a sample that needs a rewrite.
        path = self.flat('stoprewrite.mp4', front=True, reserve=False)
        # Fingerprint before.
        before = saving.sha(path)
        # Make the rewrite step raise the cancellation error.
        with patch.object(chapter_mp4.mp4_edits, 'make_fast_start', side_effect=job_control.Cancelled()):
            # The save must end with Cancelled.
            with self.assertRaises(job_control.Cancelled):
                self.saver.save(path, self.add_many)
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: the writer produces a file with damaged media bytes. A failure means the post-write checks miss the
    # damage and the broken file replaces the good one.
    def test_a_broken_result_is_caught_by_the_checks_and_never_published(self):
        # Make the sample.
        path = self.flat('broken.mp4')
        # Fingerprint before.
        before = saving.sha(path)
        # Keep the real writer to call through.
        real = chapter_mp4.write_chapters

        # The saboteur: run the real writer, then corrupt four bytes of its output.
        def damage(staged, *arguments, **keywords):
            # The real result (path of the staged file).
            result = real(staged, *arguments, **keywords)
            # Mutable copy of the staged bytes.
            data = bytearray(Path(result).read_bytes())
            data[100:104] = b'\xff\xff\xff\xff'   # inside the media data
            # Write the damaged bytes back.
            Path(result).write_bytes(bytes(data))
            # Return the same path.
            return result
        # Install the saboteur.
        with patch.object(chapter_mp4, 'write_chapters', side_effect=damage):
            # The save must raise ValueError (the checks refuse the result).
            with self.assertRaises(ValueError):
                self.saver.save(path, self.add_chapter)
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: a file whose chapter reference points at the video track (chapters kept as pictures). A failure
    # means the writer edits a file whose chapters it cannot represent.
    def test_a_file_that_keeps_its_chapters_as_pictures_is_refused(self):
        # Make the sample.
        path = self.flat('pictures.mp4')
        # Parse the index.
        movie = mp4_edits.read_movie(path)
        # Chapter text tracks.
        text, referring, tracks = chapter_mp4.chapter_plan(movie)
        # The number of the first video track.
        number = next(n for n, boxes in tracks.items() if chapter_mp4._handler(boxes) == b'vide')
        # Point the chapter reference at the picture track instead of the text track.
        data = bytearray(path.read_bytes())
        # Find the 'chap' track reference box type.
        at = data.find(b'chap')
        # The four bytes after the type hold the referenced track id.
        data[at + 4:at + 8] = struct.pack('>I', number)
        # Write the altered file.
        path.write_bytes(bytes(data))
        # Fingerprint of the altered file.
        before = saving.sha(path)
        # The save must be refused with this wording.
        with self.assertRaisesRegex(ValueError, 'as pictures'):
            self.save(path, self.add_chapter)
        # File unchanged.
        self.assertEqual(saving.sha(path), before)

    # Scenario: add a chapter and compare the other tracks and all media packets before and after. A failure means
    # the save altered a non-chapter track or any audio or video packet.
    def test_the_other_tracks_and_every_packet_are_unchanged(self):
        # Make the sample.
        path = self.flat('same.mp4', front=True)
        # Summary of the non-chapter tracks.
        tracks = chapter_mp4.other_tracks(path)
        # Hash of every media packet.
        digest = chapter_save.packet_digest(path, fx.TOOLS)
        # Save with one added chapter.
        self.save(path, self.add_chapter)
        # Other tracks identical.
        self.assertEqual(chapter_mp4.other_tracks(path), tracks)
        # Packets identical.
        self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
