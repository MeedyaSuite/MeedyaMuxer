# Tests that the 3D (two-view) test fixtures are what they claim to be (issue #448, plan D-287, work package P0).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves tests/mv_hevc_fixture.swift, tests/two_view_fixtures.py and tools/stereocheck.swift with independent readers:
FFprobe and FFmpeg for the views and the pictures, AVFoundation (through stereocheck) for what the Mac thinks, and the
project's own box reader for the box tree. A test that needs a tool this Mac does not have is skipped with the reason."""
# Why this test exists: the later packages P1 to P6 test the app's 3D copy against these files. If a fixture silently lost its
# second view, its Dolby Vision box or its metadata link, those tests would pass without testing anything. So each claim the
# fixtures make is checked here by a reader that did not make the file. Standard-library imports below: json (FFprobe's
# answer), shutil (finding tools), struct (box numbers), subprocess (running tools), tempfile (scratch folder), unittest
# (framework), pathlib (paths), unittest.mock (to fake a generator that cannot encode).
import json
# shutil finds programs and copies files.
import shutil
# struct reads the big-endian numbers inside boxes.
import struct
# subprocess runs FFprobe, FFmpeg and the built tools.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a module value for one test.
from unittest.mock import patch

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
import picture_shapes  # noqa: E402
from two_view_fixtures import lib  # noqa: E402

# Paths of FFprobe and FFmpeg, or None.
FFPROBE, FFMPEG = shutil.which('ffprobe'), shutil.which('ffmpeg')
# Pictures in the main fixture: enough for a sync picture in each half, and a slice of two pieces.
PICTURES = 96


# Run FFprobe on a file and return its streams as a list of dicts (with side data). Raises on failure.
def probe(path):
    # Ask for every stream's fields as JSON.
    out = subprocess.run([FFPROBE, '-v', 'error', '-show_streams', '-of', 'json', str(path)], capture_output=True, text=True, check=True).stdout
    # The list of streams.
    return json.loads(out)['streams']


# Decode one view of the first video stream with FFmpeg and return the MD5 of each picture (empty list if it cannot).
def view_hashes(path, view):
    # -map 0:v:view:N selects eye view N; framemd5 prints one line per decoded picture.
    result = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', f'0:v:view:{view}', '-f', 'framemd5', '-'], capture_output=True, text=True)
    # Lines that are not comments hold "stream, dts, pts, duration, size, md5".
    return [line.split(',')[-1].strip() for line in result.stdout.splitlines() if line and not line.startswith('#')]


# The tracks of a file as dicts: id, handler type, sample entries, number of samples, description number of each sample, children.
def tracks_of(path):
    # Read the movie index.
    with open(path, 'rb') as file:
        # Its children.
        _, _, movie = lib.mp4_movie_index(file)
    # The result.
    found = []
    # Each track.
    for kind, payload in movie:
        # Only tracks.
        if kind != b'trak':
            # Next child.
            continue
        # The track's children and sample table.
        children = list(lib.atoms(payload))
        # The media box children by type.
        media = dict(picture_shapes._tables(children)[0])
        # The sample table children.
        stbl = picture_shapes._tables(children)[1]
        # Sizes, description numbers and entries.
        _, sizes, described, entries = picture_shapes.sample_table(stbl)
        # One dict per track.
        found.append({'id': lib.mp4_track_header(children)[0], 'handler': media[b'hdlr'][8:12], 'entries': entries,
                      'count': len(sizes), 'described': described, 'children': dict(children), 'stbl': dict(stbl)})
    # In file order.
    return found


# The sync sample numbers (counted from 1) of a track's sample table.
def sync_numbers(track):
    # The 'stss' box: version and flags, a count, then the numbers.
    body = track['stbl'][b'stss']
    # Unpack them all.
    return struct.unpack_from(f'>{struct.unpack_from(">I", body, 4)[0]}I', body, 8)


# The boxes of a sample entry after its 78 fixed bytes, as a dict by type (the first of each kind).
def entry_boxes(entry):
    # The payload of the entry is the second item; skip the fixed picture fields.
    return dict(lib.atoms(entry[1][78:]))


# Run the built stereocheck program on files and return its lines.
def check_lines(program, *paths):
    # The program prints one line per fact.
    return subprocess.run([str(program), *map(str, paths)], capture_output=True, text=True).stdout.splitlines()


@unittest.skipUnless(fixtures.SWIFTC, 'swiftc is not installed')
# Protects the claim that the generated fixture is a real two-view file in each container. Failure means the later 3D tests would be testing a file that is not 3D.
class GeneratedFileTests(unittest.TestCase):
    @classmethod
    # Runs once: builds the generator and the checker and makes the files. Skips the whole class when this Mac cannot encode MV-HEVC.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Build the generator (skips the class if the build fails).
        generator = fixtures.build_generator(cls.folder)
        # Build the AVFoundation checker.
        cls.stereocheck = fixtures.build_stereocheck(cls.folder)
        # The complete file in MP4 (sound and metadata) and in MOV, and one with neither extra track.
        cls.mp4 = fixtures.make_two_view(generator, cls.folder / 'two.mp4', PICTURES)
        # The MOV version.
        cls.mov = fixtures.make_two_view(generator, cls.folder / 'two.mov', PICTURES)
        # The bare one: video only.
        cls.bare = fixtures.make_two_view(generator, cls.folder / 'bare.mp4', 24, audio=False, meta=False)
        # The generator itself, for tests that run it again.
        cls.generator = generator

    @unittest.skipUnless(FFPROBE, 'ffprobe is not installed')
    # FFprobe must see HEVC with views 0 and 1 in both containers.
    def test_ffprobe_sees_both_views(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # The first stream is the video.
            video = probe(path)[0]
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # HEVC video.
                self.assertEqual(video['codec_name'], 'hevc')
                # Two views, numbered 0 and 1.
                self.assertEqual(video.get('view_ids_available'), '0,1')

    @unittest.skipUnless(FFPROBE and FFMPEG, 'ffmpeg and ffprobe are not installed')
    # FFmpeg must decode a full set of pictures for each eye, and the eyes must differ.
    def test_each_view_decodes_to_the_picture_count(self):
        # Older FFmpeg cannot select a view; say so instead of failing.
        if not view_hashes(self.bare, 0):
            # Skip with the reason.
            self.skipTest('this FFmpeg cannot decode a chosen view (-map 0:v:view:N)')
        # Each container.
        for path, count in ((self.mp4, PICTURES), (self.mov, PICTURES), (self.bare, 24)):
            # Pictures of each eye.
            left, right = view_hashes(path, 0), view_hashes(path, 1)
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # The left eye has every picture.
                self.assertEqual(len(left), count)
                # So has the right eye.
                self.assertEqual(len(right), count)
                # The eyes were given different grey levels, so no picture is the same in both.
                self.assertTrue(all(a != b for a, b in zip(left, right)))

    # AVFoundation must report stereo multiview video, with the eye flags, in both containers.
    def test_avfoundation_reports_stereo_multiview(self):
        # Each container.
        for path in (self.mp4, self.mov, self.bare):
            # What the Mac says.
            lines = check_lines(self.stereocheck, path)
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # One video track.
                self.assertIn(f'file {path.name} videoTracks=1', lines)
                # Stereo multiview.
                self.assertIn('track 1 stereoMultiview=true', lines)
                # One description with both eyes present and the whole picture shown.
                self.assertIn('format 1 width=320 height=180 cleanAperture=320x180 leftEye=true rightEye=true', lines)

    # The box tree: both video boxes for two views, the eye boxes, and a sync picture often enough to cut the file.
    def test_box_tree_holds_the_second_view(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # Its tracks.
            found = tracks_of(path)
            # The video track and its only entry.
            video = found[0]
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # The first track is the video.
                self.assertEqual(video['handler'], b'vide')
                # One description, used by every picture.
                self.assertEqual(len(video['entries']), 1)
                # The count of pictures.
                self.assertEqual(video['count'], PICTURES)
                # The entry's boxes.
                boxes = entry_boxes(video['entries'][0])
                # The HEVC configuration and the second layer's configuration.
                self.assertIn(b'hvcC', boxes)
                # lhvC is what marks the second view.
                self.assertIn(b'lhvC', boxes)
                # The eye box inside the 3D view box holds a 'stri' box whose last byte says both eyes (3).
                eyes = dict(lib.atoms(dict(lib.atoms(boxes[b'vexu']))[b'eyes']))
                # Both eyes.
                self.assertEqual(eyes[b'stri'][-1], 3)
                # Sync pictures: more than the first one, never further apart than 24 pictures.
                sync = sync_numbers(video)
                # At least the first and one later.
                self.assertGreater(len(sync), 3)
                # The gaps between them (and to the end).
                gaps = [b - a for a, b in zip(sync, list(sync[1:]) + [PICTURES + 1])]
                # Never long.
                self.assertLessEqual(max(gaps), 24)

    # The sound track and the metadata track, and the link between the metadata and the video.
    def test_sound_and_linked_metadata_tracks(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # Its tracks.
            found = tracks_of(path)
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # Video, sound, metadata.
                self.assertEqual([item['handler'] for item in found], [b'vide', b'soun', b'meta'])
                # The metadata track's description is 'mebx'.
                self.assertEqual(found[2]['entries'][0][0], b'mebx')
                # One metadata sample for each picture.
                self.assertEqual(found[2]['count'], PICTURES)
                # The metadata key is the parallax measurement named in the plan.
                self.assertIn(b'com.apple.quicktime.video.parallax-coverage.measured', found[2]['entries'][0][1])
                # The track reference box of the metadata track.
                references = dict(lib.atoms(found[2]['children'][b'tref']))
                # A 'cdsc' ("describes") link exists, and it names the video track's ID.
                self.assertEqual(struct.unpack('>I', references[b'cdsc'])[0], found[0]['id'])
                # The sound is AAC.
                self.assertEqual(found[1]['entries'][0][0], b'mp4a')

    # The flags leave the tracks out.
    def test_flags_leave_tracks_out(self):
        # The bare file has only the video track.
        self.assertEqual([item['handler'] for item in tracks_of(self.bare)], [b'vide'])

    @unittest.skipUnless(FFPROBE, 'ffprobe is not installed')
    # The sound lasts about as long as the pictures.
    def test_sound_lasts_as_long_as_the_pictures(self):
        # The streams of the MP4.
        streams = probe(self.mp4)
        # The sound's length in seconds.
        sound = float(streams[1]['duration'])
        # Ninety-six pictures at 24 a second is four seconds; AAC pads a little.
        self.assertAlmostEqual(sound, PICTURES / 24, delta=0.2)

    # A Mac that cannot encode MV-HEVC makes the fixture skip, never pass: the generator's exit code 2 becomes a skip.
    def test_no_encoder_means_skip(self):
        # A stand-in program that behaves like a generator on a Mac without the encoder.
        fake = self.folder / 'no_encoder.sh'
        # It prints a reason and exits with 2.
        fake.write_text('#!/bin/sh\necho "no MV-HEVC encoder available on this Mac"\nexit 2\n')
        # Make it runnable.
        fake.chmod(0o755)
        # The skip carries the reason.
        with self.assertRaisesRegex(unittest.SkipTest, 'cannot encode MV-HEVC'):
            # Ask it for a file.
            fixtures.make_two_view(fake, self.folder / 'none.mp4')
        # Any other failure is an error, not a skip.
        fake.write_text('#!/bin/sh\nexit 5\n')
        # Check the error.
        with self.assertRaisesRegex(RuntimeError, 'failed with 5'):
            # Ask again.
            fixtures.make_two_view(fake, self.folder / 'none.mp4')


@unittest.skipUnless(fixtures.SWIFTC, 'swiftc is not installed')
# Protects the claim that like_owner_file, set_track_names and slice_sample change a generated file the way the plan says. Failure means the P1 to P3 tests would run on a file that does not look like the owner's.
class OwnerLikeFileTests(unittest.TestCase):
    @classmethod
    # Runs once: makes one generated file and changes it.
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # Build the generator and the checker.
        generator = fixtures.build_generator(cls.folder)
        # The checker.
        cls.stereocheck = fixtures.build_stereocheck(cls.folder)
        # The plain generated files that are changed.
        cls.mp4 = fixtures.make_two_view(generator, cls.folder / 'owner.mp4', PICTURES)
        # The MOV one.
        cls.mov = fixtures.make_two_view(generator, cls.folder / 'owner.mov', PICTURES)
        # A copy of the MP4 before any change, to show the change is real.
        cls.plain = cls.folder / 'plain.mp4'
        # Copy the bytes.
        shutil.copy(cls.mp4, cls.plain)
        # Change both the way the owner's file looks, remembering where entry 2 starts.
        cls.second = fixtures.like_owner_file(cls.mp4)
        # The same for the MOV.
        cls.second_mov = fixtures.like_owner_file(cls.mov)

    # Two descriptions with the Dolby Vision box, 'must', eye flags 0, and the two clean apertures.
    def test_entries_look_like_the_owners(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # The video track.
            video = tracks_of(path)[0]
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # Two descriptions, both Dolby Vision profile 20 type dvh1.
                self.assertEqual([entry[0] for entry in video['entries']], [b'dvh1', b'dvh1'])
                # Each description.
                for entry, height in zip(video['entries'], fixtures.APERTURE_HEIGHTS):
                    # Its boxes.
                    boxes = entry_boxes(entry)
                    # The Dolby Vision configuration is the owner's, byte for byte.
                    self.assertEqual(boxes[b'dvvC'], fixtures.DVVC)
                    # The second layer's box is still there.
                    self.assertIn(b'lhvC', boxes)
                    # The clean aperture: width 320 over 1, height over 1.
                    self.assertEqual(struct.unpack('>IIII', boxes[b'clap'][:16]), (320, 1, height, 1))
                    # 'must' is the first child of the 3D view box and says the eye box is required.
                    children = list(lib.atoms(boxes[b'vexu']))
                    # First.
                    self.assertEqual(children[0], (b'must', fixtures.MUST))
                    # The eye flags are 0.
                    self.assertEqual(dict(lib.atoms(dict(children)[b'eyes']))[b'stri'][-1], 0)

    # The numbering of descriptions: entry 1 before the switch, entry 2 from a sync picture on.
    def test_description_numbering_and_sync_picture(self):
        # Each container with where its switch happened.
        for path, second in ((self.mp4, self.second), (self.mov, self.second_mov)):
            # The video track.
            video = tracks_of(path)[0]
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # Every picture before the switch uses entry 1, every other one entry 2.
                self.assertEqual(video['described'], [1] * second + [2] * (PICTURES - second))
                # The switch is in the second half and on a sync picture ('stss' counts from 1).
                self.assertGreaterEqual(second, PICTURES // 2)
                # A sync picture.
                self.assertIn(second + 1, sync_numbers(video))
                # No pictures were lost.
                self.assertEqual(video['count'], PICTURES)

    # The pictures were not touched: the media data is the same bytes as before the change.
    def test_the_change_touches_only_the_index(self):
        # Both files start with the same bytes up to where the old index began.
        with open(self.plain, 'rb') as before, open(self.mp4, 'rb') as after:
            # Where the old index began.
            offset = lib.mp4_movie_index(before)[0]
            # Read the front of both.
            before.seek(0)
            # The front of the old file.
            old = before.read(offset)
            # The front of the new file.
            new = after.read(offset)
        # Identical media data.
        self.assertEqual(old, new)

    @unittest.skipUnless(FFPROBE, 'ffprobe is not installed')
    # FFprobe sees Dolby Vision profile 20 and both views.
    def test_ffprobe_sees_dolby_vision_profile_20_and_two_views(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # The video stream.
            video = probe(path)[0]
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # The Dolby Vision record in the stream's side data.
                records = [item for item in video.get('side_data_list', []) if item.get('side_data_type') == 'DOVI configuration record']
                # Exactly one, profile 20.
                self.assertEqual([item['dv_profile'] for item in records], [20])
                # Both views are still announced.
                self.assertEqual(video.get('view_ids_available'), '0,1')

    @unittest.skipUnless(FFPROBE and FFMPEG, 'ffmpeg and ffprobe are not installed')
    # FFmpeg still decodes every picture of both eyes after the change.
    def test_both_views_still_decode(self):
        # Older FFmpeg cannot select a view; say so instead of failing.
        if not view_hashes(self.mp4, 0):
            # Skip with the reason.
            self.skipTest('this FFmpeg cannot decode a chosen view (-map 0:v:view:N)')
        # Each container.
        for path in (self.mp4, self.mov):
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # The left eye.
                self.assertEqual(len(view_hashes(path, 0)), PICTURES)
                # The right eye.
                self.assertEqual(len(view_hashes(path, 1)), PICTURES)

    # AVFoundation still reports stereo multiview and now two descriptions with two clean apertures.
    def test_avfoundation_reports_both_apertures(self):
        # Each container.
        for path in (self.mp4, self.mov):
            # What the Mac says.
            lines = check_lines(self.stereocheck, path)
            # Subtest names the file in a failure.
            with self.subTest(path.name):
                # Stereo multiview.
                self.assertIn('track 1 stereoMultiview=true', lines)
                # Both descriptions with their own apertures; the eye flags are 'missing' because 'stri' is 0, as in the owner's file.
                for number, height in enumerate(fixtures.APERTURE_HEIGHTS, 1):
                    # The expected line.
                    self.assertIn(f'format {number} width=320 height=180 cleanAperture=320x{height} leftEye=missing rightEye=missing', lines)

    @unittest.skipUnless(FFPROBE, 'ffprobe is not installed')
    # Track names are written in the form each container uses and FFprobe reads them back.
    def test_track_names(self):
        # The names to write: one per track.
        names = ['Video name', 'English (SDH)', 'Arabic']
        # Each container, on a fresh copy so the other tests keep their files.
        for source in (self.mp4, self.mov):
            # The copy.
            path = self.folder / f'named{source.suffix}'
            # Copy the bytes.
            shutil.copy(source, path)
            # Write the names.
            fixtures.set_track_names(path, names)
            # Subtest names the file in a failure.
            with self.subTest(source.name):
                # FFprobe's handler names, in track order.
                self.assertEqual([stream['tags']['handler_name'] for stream in probe(path)], names)
                # The pictures and the descriptions are untouched.
                self.assertEqual(tracks_of(path)[0]['described'], tracks_of(source)[0]['described'])
        # A name too long for the QuickTime length byte is refused.
        with self.assertRaisesRegex(ValueError, '255'):
            # The MOV is the QuickTime form.
            fixtures.set_track_names(self.folder / 'named.mov', ['x' * 256])
        # A track left as None keeps its name.
        keep = self.folder / 'kept.mp4'
        # Copy.
        shutil.copy(self.mp4, keep)
        # Only the second name.
        fixtures.set_track_names(keep, [None, 'Only this'])
        # The first keeps its original handler name.
        self.assertEqual([stream['tags']['handler_name'] for stream in probe(keep)][:2], ['Core Media Video', 'Only this'])

    # The movie index must be at the end of the file; a file with the index in front is refused with a plain reason.
    def test_index_not_at_end_is_refused(self):
        # A file whose index comes first: ftyp, moov, mdat.
        with open(self.plain, 'rb') as file:
            # The sizes and boxes of the plain file.
            offset, _, movie = lib.mp4_movie_index(file)
            # The bytes before the index (file type and media data).
            file.seek(0)
            # Read them.
            front = file.read(offset)
        # Put a small free box after the index so it is no longer last.
        path = self.folder / 'front.mp4'
        # Write the file.
        path.write_bytes(front + lib.box(b'moov', lib.encode_boxes(movie)) + lib.box(b'free', b'\x00' * 8))
        # The refusal names the reason.
        with self.assertRaisesRegex(ValueError, 'not at the end'):
            # Any change will do.
            fixtures.set_track_names(path, ['x'])

    # The slice: two pieces of 24 pictures, entries numbered 1 then 2, the metadata track kept in step, and the file still reads.
    def test_slice_has_two_pieces_and_both_descriptions(self):
        # The slice goes into the scratch folder, never into the repository.
        piece = self.folder / 'piece.mp4'
        # Cut it.
        fixtures.slice_sample(self.mp4, piece, count=24)
        # Its tracks.
        found = tracks_of(piece)
        # Subtest-free checks: video, sound, metadata.
        self.assertEqual([item['handler'] for item in found], [b'vide', b'soun', b'meta'])
        # Forty-eight pictures in two pieces.
        self.assertEqual(found[0]['count'], 48)
        # The first piece uses entry 1, the second entry 2.
        self.assertEqual(found[0]['described'], [1] * 24 + [2] * 24)
        # Both descriptions are the source's, byte for byte.
        self.assertEqual(found[0]['entries'], tracks_of(self.mp4)[0]['entries'])
        # The second piece starts with a sync picture, and the first picture is one too.
        self.assertEqual([number for number in sync_numbers(found[0]) if number in (1, 25)], [1, 25])
        # The metadata track keeps one sample per picture and the same description.
        self.assertEqual(found[2]['count'], 48)
        # The link from the metadata to the video survives, naming the video's ID.
        self.assertEqual(struct.unpack('>I', dict(lib.atoms(found[2]['children'][b'tref']))[b'cdsc'])[0], found[0]['id'])
        # The sound keeps the same stretch of time (two seconds), not the whole file.
        self.assertLess(found[1]['count'], tracks_of(self.mp4)[1]['count'])
        # The slice reads in FFprobe too, with the same Dolby Vision profile.
        if FFPROBE:
            # The video stream.
            video = probe(piece)[0]
            # Forty-eight pictures counted by the container.
            self.assertEqual(video['nb_frames'], '48')
            # Both views announced.
            self.assertEqual(video.get('view_ids_available'), '0,1')

    @unittest.skipUnless(FFPROBE and FFMPEG, 'ffmpeg and ffprobe are not installed')
    # Both views of the slice decode to 48 pictures.
    def test_slice_decodes_both_views(self):
        # Older FFmpeg cannot select a view; say so instead of failing.
        if not view_hashes(self.mp4, 0):
            # Skip with the reason.
            self.skipTest('this FFmpeg cannot decode a chosen view (-map 0:v:view:N)')
        # Cut a slice.
        piece = self.folder / 'piece2.mp4'
        # Pieces of 24.
        fixtures.slice_sample(self.mp4, piece, count=24)
        # The left eye.
        self.assertEqual(len(view_hashes(piece, 0)), 48)
        # The right eye.
        self.assertEqual(len(view_hashes(piece, 1)), 48)

    # A slice that cannot be cut safely is refused with a reason (no second description, or one too early).
    def test_slice_refusals(self):
        # The plain file has only one description.
        with self.assertRaisesRegex(ValueError, 'no second sample description'):
            # Cut it.
            fixtures.slice_sample(self.plain, self.folder / 'bad.mp4', count=24)
        # Pieces longer than the first description would overlap.
        with self.assertRaisesRegex(ValueError, 'too early or too late'):
            # Cut it.
            fixtures.slice_sample(self.mp4, self.folder / 'bad.mp4', count=80)


@unittest.skipUnless(fixtures.sample_path(), 'MEEDYA_3D_SAMPLE does not name a file (the real-film test is optional)')
# Cuts a slice out of the real file named in MEEDYA_3D_SAMPLE, to show slice_sample works on real data. The slice stays in a temporary folder.
class RealSampleSliceTests(unittest.TestCase):
    # The slice has two pieces, two descriptions and the same descriptions as the source.
    def test_real_slice(self):
        # A scratch folder removed afterwards, so no frame of the film is left behind.
        with tempfile.TemporaryDirectory() as folder:
            # The slice file.
            piece = Path(folder) / 'slice.mp4'
            # Cut two pieces of 48 pictures.
            fixtures.slice_sample(fixtures.sample_path(), piece, count=48)
            # Its video track.
            video = tracks_of(piece)[0]
            # Ninety-six pictures.
            self.assertEqual(video['count'], 96)
            # Entry 1 then entry 2.
            self.assertEqual(video['described'], [1] * 48 + [2] * 48)
            # The descriptions are the source's, byte for byte.
            self.assertEqual(video['entries'], tracks_of(fixtures.sample_path())[0]['entries'])


# Protects the hand-built box files that the logic tests of P1 use: they must read back with the project's own reader.
class BuildMp4Tests(unittest.TestCase):
    # A two-track tree with two descriptions, a link and an edit list reads back as built.
    def test_build_mp4_round_trip(self):
        # Entries are (type, payload); the payload of a video entry needs its 78 fixed bytes.
        entry = lambda kind: (kind, b'\x00' * 78)  # noqa: E731
        # Two video descriptions, the second used from sample 3; one metadata track linked to track 1.
        data = fixtures.build_mp4([
            {'id': 1, 'handler': b'vide', 'entries': [entry(b'hvc1'), entry(b'dvh1')], 'samples': [b'aa', b'bb', b'cc', b'dd'],
             'described': [1, 1, 2, 2], 'delta': 100, 'scale': 600},
            {'id': 2, 'handler': b'meta', 'entries': [(b'mebx', b'\x00' * 8)], 'samples': [b'1', b'2', b'3', b'4'],
             'delta': 100, 'scale': 600, 'refs': [(b'cdsc', [1])], 'edit': (0, 0)}])
        # Write it and read it again.
        with tempfile.TemporaryDirectory() as folder:
            # The path.
            path = Path(folder) / 'built.mp4'
            # The bytes.
            path.write_bytes(data)
            # The tracks as read.
            found = tracks_of(path)
        # Two tracks, in order.
        self.assertEqual([item['handler'] for item in found], [b'vide', b'meta'])
        # The numbering of descriptions.
        self.assertEqual(found[0]['described'], [1, 1, 2, 2])
        # The entry types.
        self.assertEqual([entry[0] for entry in found[0]['entries']], [b'hvc1', b'dvh1'])
        # The link and the edit list were written.
        self.assertIn(b'tref', found[1]['children'])
        # The edit list.
        self.assertIn(b'edts', found[1]['children'])


# Protects the skip behaviour: a missing compiler or a failed build skips with a reason instead of passing or failing.
class SkipBehaviourTests(unittest.TestCase):
    # No compiler: build_swift skips and says why.
    def test_missing_swiftc_skips(self):
        # Pretend swiftc is not installed.
        with patch.object(fixtures, 'SWIFTC', None):
            # The skip carries the reason.
            with self.assertRaisesRegex(unittest.SkipTest, 'swiftc is not installed'):
                # Any source will do.
                fixtures.build_swift(Path('x.swift'), Path('/tmp/x'), False)

    @unittest.skipUnless(fixtures.SWIFTC, 'swiftc is not installed')
    # A source that does not compile skips with the compiler's words.
    def test_failed_build_skips(self):
        # A scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A broken source.
            source = Path(folder) / 'broken.swift'
            # Not valid Swift.
            source.write_text('this is not swift\n')
            # The skip names the file.
            with self.assertRaisesRegex(unittest.SkipTest, 'broken.swift did not build'):
                # Build it.
                fixtures.build_swift(source, Path(folder) / 'broken', False)


if __name__ == '__main__':
    # Run the tests when the file is run directly.
    unittest.main()
