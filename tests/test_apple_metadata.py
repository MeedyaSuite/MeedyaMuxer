# Check that Apple software still reads a recording's named camera tags after a copy.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Files tagged by AVFoundation, as iPhone recordings are, copied by the worker and read back (#104).

Skipped without FFmpeg or swiftc. Nothing here uses real recordings or plays anything.
"""
# Why this test exists: iPhone-style recordings keep camera details (make, model, software, creation date, GPS location,
# title) in a "named" metadata box (QuickTime "keys" and "ilst" boxes with the names com.apple.quicktime.*). Apple software
# reads them only from the movie's own metadata box. When the worker copies, exports, joins or has macOS copy such a file, the
# box must stay where Apple reads it and nothing may be written twice (#104, #119). The worker's own checker (details.lost)
# must also name a real loss. Imports: datetime and struct for values and box bytes, io for captured output, the rest for files and processes.
from datetime import datetime
# io.StringIO captures printed output.
import io
# os reads and sets environment variables.
import os
# Path builds file paths.
from pathlib import Path
# shutil copies files and finds programs.
import shutil
# struct packs numbers into bytes for hand-made boxes.
import struct
# subprocess runs the compiler.
import subprocess
# sys changes the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces things for one test.
from unittest.mock import patch

# Put the worker's source folder on the import path (it is not a package)...
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# ...and the tests folder, for the shared helpers apple_check (reads tags with Apple's own code) and media_fixtures (makes clips).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Reads tags with Apple's own code (built from Swift).
import apple_check
# Makes generated clips.
import media_fixtures as media
# The worker.
import remux_helper as worker

# Short names for the worker's MP4 box library and its recording-details module.
library = worker.library
# The worker's module that checks recording details for loss.
details = worker.recording_details
# The worker's source folder.
SOURCE = Path(__file__).resolve().parents[1] / 'src'
# The expected camera tags: key name in Apple's reading to a one-item list of text. The values are made up (an "iPhone 99").
NAMED = {f'mdta/com.apple.quicktime.{name}': [value] for name, value in (
    ('make', 'Apple'), ('model', 'iPhone 99'), ('software', '17.0'),
    ('creationdate', '2024-05-06T07:08:09+0100'), ('location.ISO6709', '+51.5074-000.1278+010.000/'),
    ('title', 'Holiday'))}
# The creation date as a Unix timestamp string; it is what Apple reports as creationDate (the +01:00 offset must be honoured).
RECORDED = str(int(datetime.fromisoformat('2024-05-06T07:08:09+01:00').timestamp()))


# Reads the top-level boxes inside the movie (moov) box of an MP4/MOV file and returns them as (type, bytes) pairs; mp4_movie_index returns (offset, at_end, boxes) and element 2 is the box list.
def movie(path):
    # Open the file for reading as bytes.
    with Path(path).open('rb') as file:
        # Element 2 of the index is the list of boxes inside the movie box.
        return library.mp4_movie_index(file)[2]


@unittest.skipUnless(media.FFMPEG and apple_check.SWIFTC, 'FFmpeg or swiftc is not installed')
# Protects: copying a camera file by remux, audio export, plain copy, a copy made by macOS and a join keeps the named box
# readable by Apple and identical to the source's, with no second copy in the user data. A failure means camera details would
# vanish or show twice in Apple apps after a copy.
class NamedCameraTagTests(unittest.TestCase):
    @classmethod
    # Runs once: makes a clip with FFmpeg, then tags a MOV copy with Apple's own AVFoundation so the box is written exactly as an iPhone writes it.
    def setUpClass(cls):
        # A scratch folder that is removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path for the tests.
        cls.shared = Path(folder.name)
        # A two-second H.264 clip.
        clip = media.make_clip(cls.shared / 'plain.mp4', media.H264, seconds=2)
        # AVFoundation writes the named box into MOV, which is what iPhones record.
        cls.source = apple_check.tag(clip, cls.shared / 'camera.mov')

    # A fresh scratch folder for every test, removed afterwards.
    def setUp(self):
        # A fresh scratch folder for this test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep its path.
        self.folder = Path(folder.name)

    # Shared assertions for one output: Apple reads all six named tags, the creation date, the movie-level meta box byte-identical to the source's, no keyed box inside user data, and no loss reported by details.lost. output.name in each message says which file failed.
    def check(self, source, output):
        # What Apple reads from the output.
        held = apple_check.tags(output)
        # All six camera tags must be there with the expected values.
        self.assertEqual({key: held.get(key) for key in NAMED}, NAMED, output.name)
        # The creation date must be the recorded moment.
        self.assertEqual(held.get('creationDate'), [RECORDED], output.name)
        # The box is the source's own, in the movie, with no second keyed box in the user data.
        self.assertEqual(dict(movie(output))[b'meta'], dict(movie(source))[b'meta'], output.name)
        # There must be no keyed box in the user data.
        self.assertEqual(details._user_keyed(movie(output)), [])
        # The worker's loss check must report nothing lost.
        self.assertEqual(details.lost(source, output), [])

    # Sanity check of the fixture: the source has a movie-level meta box and Apple reads its creation date. If this fails the other tests mean nothing.
    def test_the_fixture_holds_the_box_where_apple_writes_it(self):
        # The movie must hold a metadata box.
        self.assertIn(b'meta', dict(movie(self.source)))
        # Apple must read the creation date from the fixture.
        self.assertEqual(apple_check.tags(self.source).get('creationDate'), [RECORDED])

    # Scenario: remux to MOV and MP4 and export audio to M4A, then copy each result again into MOV and MP4. A failure means the box was lost or moved on the first or second copy.
    def test_remux_and_audio_export_keep_the_tags_readable(self):
        # Three outputs: a MOV, an MP4 and an M4A.
        for extension in ('.mov', '.mp4', '.m4a'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'copy{extension}'
                # Export audio for M4A, remux otherwise; both functions share the same call shape.
                (worker.export_audio if extension == '.m4a' else worker.remux)(self.source, output, lambda _: None)
                # Check the copy against the source.
                self.check(self.source, output)
                # The copy made from a copy keeps them too, from either container.
                for second in ('.mov', '.mp4'):
                    # An audio-only file cannot be remuxed to a video file again, so skip it.
                    if extension != '.m4a':
                        # Name of the second-generation copy.
                        again = self.folder / f'again-{extension[1:]}{second}'
                        # Remux the copy again.
                        worker.remux(output, again, lambda _: None)
                        # Check it against the original source.
                        self.check(self.source, again)

    # Scenario: a file whose extension (.qta) makes the worker copy it as it is. A failure means the plain-copy path reads or moves the box differently.
    def test_a_plain_copy_keeps_the_tags_readable(self):
        # A file of another type is copied as it is. Its box is read the same way.
        source = self.folder / 'camera.qta'
        # Copy the file under a name the worker treats as another type.
        shutil.copyfile(self.source, source)
        # To MOV and MP4.
        for extension in ('.mov', '.mp4'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'plain{extension}'
                # The plain copy path.
                worker.copy_plain(source, output, lambda _: None)
                # Check against that source.
                self.check(source, output)

    # Scenario: the Swift copier (AppleAudioCopy) copies the whole file, as used for spatial audio. A failure means macOS's own copy path drops or duplicates the box.
    def test_a_whole_copy_by_macos_keeps_the_tags_readable(self):
        # Where the copier will be built.
        helper = self.folder / 'AppleAudioCopy'
        # Build the copier into the scratch folder with its own module cache; failure raises (CalledProcessError) and fails the test.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-O', '-module-cache-path',
                        str(self.folder / 'cache'), str(SOURCE / 'apple' / 'AppleAudioCopy.swift'), '-o', str(helper)),
                       check=True, capture_output=True)
        # Remember any existing value of the variable.
        previous = os.environ.get('MEEDYA_APPLE_COPY')
        # Point the worker at the new copier.
        os.environ['MEEDYA_APPLE_COPY'] = str(helper)
        # Restore the environment variable afterwards: remove it if it was not set before, otherwise put the old value back.
        self.addCleanup(lambda: os.environ.pop('MEEDYA_APPLE_COPY') if previous is None
                        else os.environ.update(MEEDYA_APPLE_COPY=previous))
        # To MOV and MP4.
        for extension in ('.mov', '.mp4'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'whole{extension}'
                # The whole-file copy by the Swift copier.
                worker.copy_spatial_movie(self.source, output, lambda _: None)
                # Check against the source.
                self.check(self.source, output)

    # Skip when MKVToolNix is not installed.
    @unittest.skipUnless(all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))),
                         'MKVToolNix is not installed')
    # Scenario: join two tagged clips into MOV and MP4 with the real join job (needs MKVToolNix). A failure means the join drops or duplicates the named box; the SystemExit handler prints the job's last output so the cause is visible.
    def test_a_join_keeps_the_tags_readable(self):
        # A second tagged clip to join onto the first.
        other = apple_check.tag(media.make_clip(self.folder / 'other.mov', media.H264, 1, seconds=2),
                                self.folder / 'second.mov')
        # The first clip is the tagged source.
        first = self.source
        # To MOV and MP4.
        for extension in ('.mov', '.mp4'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'joined{extension}'
                # Patch out the run log (no log file is written), and capture printed output into a string so a failure can show it.
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                    try:
                        # Join the two clips with the real job.
                        worker.run_join_job({'sources': [str(first), str(other)], 'destination': str(output)})
                    # The job exits with SystemExit on failure; turn that into a test failure with the tail of its output.
                    except SystemExit:
                        # Show the tail of the job's output so the cause is visible.
                        self.fail(printed.getvalue()[-3000:])
                # Check the joined file against the first clip.
                self.check(first, output)

    # Scenario: the file holds both the named box and an ordinary iTunes-style list (title and artist) in its user data. A failure means one kind of tag overwrites or hides the other after a copy.
    def test_an_ordinary_list_stays_readable_beside_the_named_box(self):
        # Two ordinary tags (title and artist) in the iTunes list format.
        library_list = [(b'\xa9nam', library.data('Listed')), (b'\xa9ART', library.data('An artist'))]
        # A file that will hold both kinds of tag.
        source = self.folder / 'both.mov'
        # Start from the camera-tagged file.
        shutil.copyfile(self.source, source)
        # Open for update ("r+b": read and write, binary) to rewrite the movie box in place.
        with source.open('r+b') as file:
            # Find the movie box; "at_end" says whether it is last in the file.
            offset, at_end, boxes = library.mp4_movie_index(file)
            # The movie box must be the last in the file, so it can be rewritten without moving the media.
            self.assertTrue(at_end)
            # A metadata box with handler "mdir"/"appl" and the ordinary tag list (ilst).
            meta = [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', library.encode_boxes(library_list))]
            # Drop the existing user data.
            boxes = [entry for entry in boxes if entry[0] != b'udta']
            # Add user data with the ordinary list.
            boxes.append((b'udta', library.box(b'meta', bytes(4) + library.encode_boxes(meta))))
            # Go back to where the movie box started.
            file.seek(offset)
            # Write the new movie box over it.
            file.write(library.box(b'moov', library.encode_boxes(boxes)))
            # Cut any leftover bytes.
            file.truncate()
        # Three outputs: a MOV, an MP4 and an M4A.
        for extension in ('.mov', '.mp4', '.m4a'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'both-copy{extension}'
                # Export audio or remux, as above.
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                # The named box still passes the shared checks.
                self.check(source, output)
                # What Apple reads from the output.
                held = apple_check.tags(output)
                # %A9 is the URL-escaped copyright sign that begins the QuickTime names of title (nam) and artist (ART).
                self.assertEqual((held.get('itsk/%A9nam'), held.get('itsk/%A9ART')), (['Listed'], ['An artist']))

    # Scenario: an ordinary file with only title and artist tags (no named box). A failure means normal tag copying broke while the camera-tag code was added.
    def test_ordinary_tags_alone_are_still_read_by_apple(self):
        # A file with only ordinary tags.
        source = self.folder / 'ordinary.mp4'
        # Make it with FFmpeg by copying the clip and setting title and artist.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', self.shared / 'plain.mp4', '-c', 'copy',
                  '-metadata', 'title=Ordinary', '-metadata', 'artist=An artist', source)
        # Three outputs: a MOV, an MP4 and an M4A.
        for extension in ('.mov', '.mp4', '.m4a'):
            # Report failures by extension.
            with self.subTest(extension=extension):
                # Output name.
                output = self.folder / f'ordinary-copy{extension}'
                # Export audio or remux.
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                # What Apple reads from the output.
                held = apple_check.tags(output)
                # The ordinary title and artist must survive.
                self.assertEqual((held.get('itsk/%A9nam'), held.get('itsk/%A9ART')), (['Ordinary'], ['An artist']))


# Builds the bytes of a metadata box holding an iTunes-style list: 4 bytes of version and flags, a handler box, then the list (ilst). items are (name, data box) pairs.
def list_box(items):
    """An iTunes-style list of tags, as a metadata box."""
    # The box body: version and flags, a handler box, then the list of tags.
    return bytes(4) + library.encode_boxes([(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)),
                                            (b'ilst', library.encode_boxes(items))])


# Copies a generated clip to output and rewrites its movie box so the tag list sits in the movie's metadata box (movie=...), in its user data (user=...), or both. Returns output. Requires the movie box at the end of the file (asserted).
def with_lists(clip, output, movie=None, user=None):
    """A copy of a generated clip with lists of tags in the movie, in its user data, or in both."""
    # Start from a copy of the clip.
    shutil.copyfile(clip, output)
    # Open it for update.
    with output.open('r+b') as file:
        # Find the movie box.
        offset, at_end, boxes = library.mp4_movie_index(file)
        # The movie box must be last, so it can grow.
        assert at_end
        # Drop any existing user-data and metadata boxes so only the requested ones exist.
        boxes = [entry for entry in boxes if entry[0] not in (b'udta', b'meta')]
        # Add user data only when asked.
        if user:
            # User data holds a metadata box holding the list.
            boxes.append((b'udta', library.box(b'meta', list_box(user))))
        # Add movie-level metadata only when asked.
        if movie:
            # The movie-level metadata box holds the list.
            boxes.append((b'meta', list_box(movie)))
        # Go back to the start of the movie box.
        file.seek(offset)
        # Write the new movie box.
        file.write(library.box(b'moov', library.encode_boxes(boxes)))
        # Cut any leftover bytes.
        file.truncate()
    # Return the new file.
    return output


@unittest.skipUnless(media.FFMPEG and apple_check.SWIFTC, 'FFmpeg or swiftc is not installed')
# Protects #119: an ordinary tag list in the movie's own metadata box must be written once in every output (remux, audio export, plain copy, join), never twice. A failure means players would see doubled or conflicting tags.
class MovieLevelListTests(unittest.TestCase):
    """An ordinary list of tags kept in the movie's own metadata box is never written twice (#119)."""

    @classmethod
    # Runs once: makes two short clips (the second is for joins).
    def setUpClass(cls):
        # A scratch folder that is removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.shared = Path(folder.name)
        # The clip that gets the lists.
        cls.clip = media.make_clip(cls.shared / 'plain.mp4', media.H264, seconds=2)
        # A second clip for joins.
        cls.other = media.make_clip(cls.shared / 'other.mp4', media.H264, 1, seconds=2)

    # Before each test: a fresh scratch folder, removed afterwards.
    def setUp(self):
        # A fresh scratch folder for this test.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        self.addCleanup(folder.cleanup)
        # Keep its path.
        self.folder = Path(folder.name)

    # The tags FFprobe reports for the file's format, without the tags the tool itself adds for packaging.
    def tags(self, path):
        # Read the format's tag dictionary with FFprobe.
        found = worker.probe(path)['format'].get('tags', {})
        # Leave out the tags the packaging itself adds.
        return {key: value for key, value in found.items() if key not in details.PACKAGING_TAGS}

    # Runs the real join of source and another clip into output with the run log patched out; a SystemExit fails the test with the output's tail.
    def join(self, source, output):
        # Patch out the run log and capture printed text.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                # Run the real join job.
                worker.run_join_job({'sources': [str(source), str(self.other)], 'destination': str(output)})
            # A failed job exits.
            except SystemExit:
                # Fail the test with the end of its output.
                self.fail(printed.getvalue()[-3000:])

    # Generator that makes every kind of copy of source (MOV, MP4, M4A, a plain copy of a .qta variant, and joins into MOV and MP4) and yields each output path so one test can check them all.
    def outputs(self, source):
        # Three outputs from the source.
        for extension in ('.mov', '.mp4', '.m4a'):
            # Output name.
            output = self.folder / f'{source.stem}-copy{extension}'
            # Export audio or remux.
            (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
            # Hand it to the caller.
            yield output
        # A video file with a variant ending is copied by the plain copy.
        variant = self.folder / f'{source.stem}.qta'
        # Copy it under another extension.
        shutil.copyfile(source, variant)
        # Output name.
        output = self.folder / f'{source.stem}-plain.mp4'
        # The plain copy path.
        worker.copy_plain(variant, output, lambda _: None)
        # Hand it to the caller.
        yield output
        # Joins into MOV and MP4.
        for extension in ('.mov', '.mp4'):
            # Output name.
            output = self.folder / f'{source.stem}-joined{extension}'
            # Join the source with another clip.
            self.join(source, output)
            # Hand it to the caller.
            yield output

    # Scenario: two sources, one with the list only in the movie box and one with title also in the user data with a different value. Each output must hold exactly the same tags as the source reports (the doubled title is merged as "Listed;MovieLevel"), Apple must read the same tags, none may have more than one value, and nothing may be reported lost. A failure means a tag is written twice or a value is lost.
    def test_no_output_states_a_tag_twice(self):
        # The two list items for the movie box.
        title, artist = (b'\xa9nam', library.data('MovieLevel')), (b'\xa9ART', library.data('Artist'))
        # Two cases: the movie-box list alone, and the same plus a different title in user data.
        cases = {'movie': ({'title': 'MovieLevel', 'artist': 'Artist'}, [title, artist], None),
                 'both': ({'title': 'Listed;MovieLevel', 'artist': 'Artist', 'album': 'Album'}, [title, artist],
                          [(b'\xa9nam', library.data('Listed')), (b'\xa9alb', library.data('Album'))])}
        # Run each case.
        for name, (expected, movie_list, user_list) in cases.items():
            # Build the source with the lists.
            source = with_lists(self.clip, self.folder / f'{name}.mp4', movie_list, user_list)
            # A source stating a name in both places states two values. Each copy states the same.
            self.assertEqual(self.tags(source), expected)
            # What Apple reads from the source.
            read = apple_check.tags(source)
            # Every kind of output.
            for output in self.outputs(source):
                # Report failures by case and output.
                with self.subTest(name=name, output=output.name):
                    # The tags must equal the expected ones.
                    self.assertEqual(self.tags(output), expected)
                    # What Apple reads from the output.
                    held = apple_check.tags(output)
                    # Apple must read at least what it read from the source.
                    self.assertEqual({key: held.get(key) for key in read}, read)
                    # No tag may hold more than one value in Apple's reading.
                    self.assertEqual({key: value for key, value in held.items() if len(value) > 1}, {})
                    # The movie-level box must be identical to the source's.
                    self.assertEqual(dict(movie(output))[b'meta'], dict(movie(source))[b'meta'])
                    # No loss is reported.
                    self.assertEqual(details.lost(source, output), [])

    # Scenario: an output that states the title in both the movie box and the user data while the source states it once. The checker must name it (details.REPEATED followed by "title") and keep_recording_details must refuse even when the user agreed to the loss. A failure means a duplicate tag could be accepted.
    def test_a_tag_written_twice_is_caught_and_cannot_be_agreed_to(self):
        # The title as one list item.
        items = [(b'\xa9nam', library.data('MovieLevel'))]
        # A source with the title once.
        source = with_lists(self.clip, self.folder / 'source.mp4', items)
        # An output with the title twice.
        output = with_lists(self.clip, self.folder / 'twice.mp4', items, items)
        # The checker names the repetition.
        expected = [details.REPEATED + 'title']
        # It must report exactly that.
        self.assertEqual(details.lost(source, output), expected)
        # Patch restore (no repair runs) and pre-approve the reported item with a confirmation that always says yes.
        with patch.object(details, 'restore'), \
                patch.dict(worker.detail_approval, {'accepted': set(expected), 'confirm': lambda _: True}), \
                self.assertRaisesRegex(RuntimeError, 'would hold a second copy of title'):
            # This must raise because a doubled tag is refused.
            worker.keep_recording_details(source, output, lambda _: None)


# Protects the position rule of the loss checker: a named box found inside the user data (where Apple does not read it) counts as a lost "device model" when the source had it at movie level, but not the other way round. Failure means a wrongly placed box would pass the check or a legitimate one be flagged.
class NamedBoxPlaceTests(unittest.TestCase):
    # Builds two tiny hand-made MOV files from raw boxes: the source with the named box in the movie box; the output with the same box in user data.
    def test_the_same_box_inside_the_user_data_is_reported_as_lost(self):
        # Short name for the box builder.
        box = library.box
        # The "keys" box lists the key names (one entry: com.apple.quicktime.model).
        keys = box(b'keys', bytes(4) + struct.pack('>I', 1) + box(b'mdta', b'com.apple.quicktime.model'))
        # The list entry numbered 1 holds a data box with type 1 (text) and the value "Phone".
        entry = box(struct.pack('>I', 1), box(b'data', struct.pack('>II', 1, 0) + b'Phone'))
        # The metadata box: handler, keys and the entry list.
        meta = box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', entry)
        # A movie header box of zeros: only its presence matters here.
        header = box(b'mvhd', bytes(100))
        # A scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Two file paths in it.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # The source has the box in the movie box.
            source.write_bytes(box(b'ftyp', b'qt  ' + bytes(4)) + box(b'moov', header + box(b'meta', meta)))
            # The output has the box inside the user data.
            output.write_bytes(box(b'ftyp', b'qt  ' + bytes(4))
                               + box(b'moov', header + box(b'udta', box(b'meta', bytes(4) + meta))))
            # The checker names it as lost.
            self.assertEqual(details.lost(source, output), ['device model'])
            # A box the source itself held inside the user data may move to where Apple reads it.
            self.assertEqual(details.lost(output, source), [])


# Run when started directly.
if __name__ == '__main__':
    # unittest's command line.
    unittest.main()
