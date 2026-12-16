# Tests of the cases where moving the MP4 index to the front would be unsafe, so make_fast_start refuses and the
# web_optimised step keeps the file exactly as it was: encrypted files, files with sample-information offsets (saio),
# item locations (iloc), data references to other files, and damaged indexes. Also checks that the new file and its
# folder are flushed to disk around the swap.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""make_fast_start refuses files with offsets it does not rewrite, and optimise keeps them as they are (S2, #225)."""
import shutil  # shutil copies files and removes folders.
# struct packs numbers into the big-endian bytes MP4 uses.
import struct
# sys gives access to the import path.
import sys
# tempfile makes the private working folder.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces a function for one block.
from unittest.mock import patch
# Path builds file paths.
from pathlib import Path

# Project root is one folder above tests/; src/ and tests/ go on the import path (noqa marks late imports as intended).
ROOT = Path(__file__).resolve().parent.parent
# Put src/ on the import path so the worker modules can be imported.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests/ on the import path for the fixture helpers.
sys.path.insert(0, str(ROOT / 'tests'))
import library_metadata as library  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import web_optimised  # noqa: E402

# Short name for the MP4 box builder: box(kind, payload) returns size + kind + payload bytes.
box = library.box


# Builds the payload of an MP4 "full box": a 4 byte field holding version (1 byte) and flags (3 bytes), then the body.
def full(version_flags=0, body=b''):
    # Pack the 4 byte version and flags field big-endian (">I"), then add the body.
    return struct.pack('>I', version_flags) + body


# Test helper: makes a changed copy of a tail-index MP4 so a refusal rule can be tested. Inputs: source, target, and one of
# add_to_stbl (a (kind, payload) box added to the first track's sample table), top_level (raw bytes appended to the file)
# or dref_entry (a replacement payload for the first data reference). Output: the file at target. Because the movie index
# is last in the file, changing its size moves no other offsets.
def with_extra_box(source, target, add_to_stbl=None, top_level=None, dref_entry=None):
    """Copy a tail-index MP4 with one extra box appended to the first track's sample table (the movie index is last,
    so no offsets move), or a top-level box, or the first data reference replaced."""
    # Whole file as bytes, and its top-level boxes as (kind, start, size, header length).
    data = Path(source).read_bytes()
    # Open in binary mode so box sizes are exact.
    with open(source, 'rb') as file:
        # List the top-level boxes as (kind, start, size, header length).
        boxes = mp4_edits._top_boxes(file)
    # next() takes the first matching box: the movie index (moov).
    kind, start, size, header = next(item for item in boxes if item[0] == b'moov')
    # The index's child boxes as (kind, payload) pairs.
    movie = list(library.atoms(data[start + header:start + size]))

    # Callback applied to the list of child boxes at the end of the chain: append the new box, or swap the dref entry.
    def changed(inner):
        # When a box is to be added, the child list gets it appended.
        if add_to_stbl:
            # Return a new list so the original is not changed.
            return inner + [add_to_stbl]
        # Otherwise replace the payload of the dref (data reference) box and keep every other child.
        return [(k, dref_entry if k == b'dref' else v) for k, v in inner]

    # Path of nested boxes down to the box that changes: the sample table (stbl) or the data information (dinf).
    chain = [b'trak', b'mdia', b'minf', b'stbl'] if add_to_stbl else [b'trak', b'mdia', b'minf', b'dinf']
    # Rebuilt children of the movie index, and a flag so only the first track is changed.
    done = []
    # Only the first track is edited.
    first = True
    # Go through the movie index's child boxes in order.
    for key, value in movie:
        # Change only the first track, and only when an edit was asked for inside a track.
        if key == b'trak' and first and (add_to_stbl or dref_entry):
            # Switch the flag off so later tracks are left alone.
            first = False
            # Rebuild this track with the changed box at the end of its chain.
            value = nest(value, chain[1:], changed)
        # Keep the (possibly changed) child.
        done.append((key, value))
    # Re-encode the movie index, splice it in place of the old one, and keep whatever followed it.
    moov = box(b'moov', library.encode_boxes(done))
    # Splice the new index in place of the old one, keeping the bytes before and after it.
    out = data[:start] + moov + data[start + size:]
    # A top-level box (for example meta with iloc) is simply appended to the end of the file.
    if top_level:
        # Append the raw top-level box after everything else.
        out += top_level
    # Write the changed file to the target path.
    Path(target).write_bytes(out)


# Test helper: walks down the box path in `chain` and applies `change` to the child list of the last box, rebuilding
# the byte string on the way back up. Returns the new payload bytes.
def nest(payload, chain, change):
    # Rebuilt (kind, payload) pairs at this level.
    result = []
    # Go through the boxes at this level.
    for key, value in library.atoms(payload):
        # At the end of the chain apply the change; otherwise go one level deeper.
        if chain and key == chain[0]:
            # At the last step apply the change to the child list; otherwise go one level deeper.
            value = library.encode_boxes(list(change(list(library.atoms(value))))) if len(chain) == 1 else nest(value, chain[1:], change)
        # Keep the (possibly changed) child.
        result.append((key, value))
    # Re-encode the boxes into bytes.
    return library.encode_boxes(result)


# Protects S2 (#225): make_fast_start must refuse any file whose offsets it cannot safely rewrite (encrypted media, saio,
# iloc, data in another file), leave no output, and the web_optimised step must keep the original unchanged and say why.
# A failure means such a file could be silently corrupted, because players would then read samples from the wrong place.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class RefusalTests(unittest.TestCase):
    # Builds the shared sources once: a plain tail-index MP4 and a CENC (common encryption) encrypted copy.
    @classmethod
    def setUpClass(cls):
        # Temporary folder, removed after the class.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup so it runs after the class.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path on the class.
        cls.folder = Path(folder.name)
        # A short H.264 clip as the base.
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        # Path of the plain tail-index copy.
        cls.tail = cls.folder / 'tail.mp4'
        # Copy the streams without +faststart, so the index stays at the end.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)
        # Encrypt with a made-up key and key id (test values only), which adds sample information offset boxes (saio).
        cls.cenc = cls.folder / 'cenc.mp4'
        # Same copy, but encrypted (CENC, AES counter mode) with the test key and key id below.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy',
                  '-encryption_scheme', 'cenc-aes-ctr', '-encryption_key', '00112233445566778899aabbccddeeff',
                  '-encryption_kid', '112233445566778899aabbccddeeff00', cls.cenc)

    # Test helper: the shared check for a refused file. make_fast_start must raise ValueError matching `words` and leave
    # no target; then optimise() must return 'kept', leave the file byte-for-byte unchanged and say "Not web-optimised".
    def refuses(self, path, words):
        # Where a rewritten file would be written.
        target = self.folder / 'target.mp4'
        # Start from nothing.
        target.unlink(missing_ok=True)
        # The refusal must be a ValueError whose message matches the words given.
        with self.assertRaisesRegex(ValueError, words):
            # Ask for the rewrite with the video reserve.
            mp4_edits.make_fast_start(path, target, mp4_edits.RESERVE_VIDEO)
        # And no output file may have been created.
        self.assertFalse(target.exists())
        # Keep the bytes, run the app-level step, and compare.
        before = Path(path).read_bytes()
        # Collects the messages the step gives.
        said = []
        # The app-level step must report 'kept' (file left as it is).
        self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        # The file's bytes must not have changed.
        self.assertEqual(Path(path).read_bytes(), before)
        # And a message starting "Not web-optimised:" must have been given.
        self.assertTrue(said and said[0].startswith('Not web-optimised: '), said)

    # Scenario: the untouched plain clip. Failure means the refusal rules are so broad that normal files are refused too.
    def test_the_plain_clip_is_still_made_fast_start(self):
        # Output path.
        target = self.folder / 'plain.mp4'
        # A normal clip is accepted: make_fast_start returns True when it writes a file.
        self.assertTrue(mp4_edits.make_fast_start(self.tail, target, mp4_edits.RESERVE_VIDEO))

    # Scenario: the CENC encrypted file. Failure means encrypted files are rewritten with stale sample information offsets.
    def test_an_encrypted_file_is_kept(self):
        # Encrypted media has sample information offsets (saio) that this code does not rewrite.
        self.refuses(self.cenc, 'sample information offsets')

    # Scenario: a plain file with a hand-made saio box (sample auxiliary information offsets) added. Failure means the
    # refusal depends on encryption rather than on the offsets themselves.
    def test_a_saio_box_is_refused(self):
        # Output path.
        path = self.folder / 'saio.mp4'
        # saio payload: version/flags 0, entry count 1, one offset 0 (8 bytes after the full-box header).
        with_extra_box(self.tail, path, add_to_stbl=(b'saio', full(0, struct.pack('>II', 1, 0))))
        # Refused for the same reason as encryption.
        self.refuses(path, 'sample information offsets')

    # Scenario: a top-level meta box whose iloc (item locations, used for pictures and other items) holds offsets.
    # Failure means item offsets are left pointing at old positions after the move.
    def test_an_iloc_box_in_a_top_level_meta_is_refused(self):
        # Output path.
        path = self.folder / 'iloc.mp4'
        # meta contains a handler box declaring "pict" items and a tiny iloc box (6 bytes of zeroed fields).
        meta = box(b'meta', full(0, box(b'hdlr', full(0, b'\0' * 4 + b'pict' + b'\0' * 13))
                                 + box(b'iloc', full(0, b'\x44\x00\x00\x00\x00\x00'))))
        # Append the meta box at the end of the file.
        with_extra_box(self.tail, path, top_level=meta)
        # The refusal must mention item locations.
        self.refuses(path, 'item locations')

    # Scenario: the first data reference points at another file (url "other.mov"). Failure means media stored outside the
    # file would be treated as if it were inside it.
    def test_a_data_reference_that_is_not_self_contained_is_refused(self):
        # Output path.
        path = self.folder / 'dref.mp4'
        # A url box with an external file name.
        entry = box(b'url ', full(0, b'other.mov\0'))
        # dref payload: entry count 1, then the entry.
        with_extra_box(self.tail, path, dref_entry=full(0, struct.pack('>I', 1) + entry))
        # The refusal must say the data is in another file.
        self.refuses(path, 'another file')


    # Scenario: the first track loses its mdia (media) box. Failure means a damaged index raises an error out of the app
    # instead of the file being kept with a reason containing "damaged".
    def test_a_damaged_index_is_kept_with_a_reason_instead_of_raising(self):
        # Output path.
        path = self.folder / 'damaged.mp4'
        # Open the plain clip to find its index.
        with open(self.tail, 'rb') as file:
            # Top-level boxes with their positions.
            boxes = mp4_edits._top_boxes(file)
        # The underscore ignores the box kind; the rest give the index's position in the file.
        _, start, size, header = next(item for item in boxes if item[0] == b'moov')
        # The whole plain clip as bytes.
        data = self.tail.read_bytes()
        # The index's children as (kind, payload) pairs.
        movie = [(k, v) for k, v in library.atoms(data[start + header:start + size])]
        # The first track loses its media box: looking it up fails with a KeyError.
        movie = [(k, library.encode_boxes([(a, b) for a, b in library.atoms(v) if a != b'mdia']) if k == b'trak' else v)
                 for k, v in movie]
        # Write the file with the broken index in place of the original one.
        path.write_bytes(data[:start] + box(b'moov', library.encode_boxes(movie)) + data[start + size:])
        # Keep the bytes of this damaged file for the later comparison.
        before, said = path.read_bytes(), []
        # The step must keep the file and not raise.
        self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        # The bytes must be unchanged.
        self.assertEqual(path.read_bytes(), before)
        # The message must say the file is damaged.
        self.assertIn('damaged', said[0])

    # Scenario: a normal rewrite with os.fsync wrapped to count calls. Failure means the new file or its folder is not
    # forced to disk before and after the swap, so a power cut could lose the file. Exactly two full flushes are expected.
    def test_the_new_file_and_its_folder_are_flushed_to_disk_before_and_after_the_swap(self):
        # Output path.
        path = self.folder / 'flush.mp4'
        # Start from a copy of the tail-index clip.
        shutil.copyfile(self.tail, path)
        # Records each real full flush request (F_FULLFSYNC asks the drive itself; fsync is only its fallback, #239).
        calls = []
        # Keep the real fcntl so the test still flushes; the wrapper records one entry per full-sync request.
        real = web_optimised.fcntl.fcntl

        # Wrap fcntl: each call still really runs, and F_FULLFSYNC requests are recorded.
        def counting(descriptor, request, *rest):
            # Only the full-sync request counts.
            if request == web_optimised.fcntl.F_FULLFSYNC:
                # One entry per request.
                calls.append(request)
            # The real call.
            return real(descriptor, request, *rest)
        # Wrap it.
        with patch.object(web_optimised.fcntl, 'fcntl', side_effect=counting):
            # The rewrite must complete.
            self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        # Exactly two flushes: the new file's data, and its folder entry after the swap.
        self.assertEqual(len(calls), 2)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
