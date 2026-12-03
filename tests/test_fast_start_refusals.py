"""make_fast_start refuses files with offsets it does not rewrite, and optimise keeps them as they are (S2, #225)."""
import shutil
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import library_metadata as library  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import web_optimised  # noqa: E402

box = library.box


def full(version_flags=0, body=b''):
    return struct.pack('>I', version_flags) + body


def with_extra_box(source, target, add_to_stbl=None, top_level=None, dref_entry=None):
    """Copy a tail-index MP4 with one extra box appended to the first track's sample table (the movie index is last,
    so no offsets move), or a top-level box, or the first data reference replaced."""
    data = Path(source).read_bytes()
    with open(source, 'rb') as file:
        boxes = mp4_edits._top_boxes(file)
    kind, start, size, header = next(item for item in boxes if item[0] == b'moov')
    movie = list(library.atoms(data[start + header:start + size]))

    def changed(inner):
        if add_to_stbl:
            return inner + [add_to_stbl]
        return [(k, dref_entry if k == b'dref' else v) for k, v in inner]

    chain = [b'trak', b'mdia', b'minf', b'stbl'] if add_to_stbl else [b'trak', b'mdia', b'minf', b'dinf']
    done = []
    first = True
    for key, value in movie:
        if key == b'trak' and first and (add_to_stbl or dref_entry):
            first = False
            value = nest(value, chain[1:], changed)
        done.append((key, value))
    moov = box(b'moov', library.encode_boxes(done))
    out = data[:start] + moov + data[start + size:]
    if top_level:
        out += top_level
    Path(target).write_bytes(out)


def nest(payload, chain, change):
    result = []
    for key, value in library.atoms(payload):
        if chain and key == chain[0]:
            value = library.encode_boxes(list(change(list(library.atoms(value))))) if len(chain) == 1 else nest(value, chain[1:], change)
        result.append((key, value))
    return library.encode_boxes(result)


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class RefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        cls.tail = cls.folder / 'tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.tail)
        cls.cenc = cls.folder / 'cenc.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy',
                  '-encryption_scheme', 'cenc-aes-ctr', '-encryption_key', '00112233445566778899aabbccddeeff',
                  '-encryption_kid', '112233445566778899aabbccddeeff00', cls.cenc)

    def refuses(self, path, words):
        target = self.folder / 'target.mp4'
        target.unlink(missing_ok=True)
        with self.assertRaisesRegex(ValueError, words):
            mp4_edits.make_fast_start(path, target, mp4_edits.RESERVE_VIDEO)
        self.assertFalse(target.exists())
        before = Path(path).read_bytes()
        said = []
        self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        self.assertEqual(Path(path).read_bytes(), before)
        self.assertTrue(said and said[0].startswith('Not web-optimised: '), said)

    def test_the_plain_clip_is_still_made_fast_start(self):
        target = self.folder / 'plain.mp4'
        self.assertTrue(mp4_edits.make_fast_start(self.tail, target, mp4_edits.RESERVE_VIDEO))

    def test_an_encrypted_file_is_kept(self):
        self.refuses(self.cenc, 'sample information offsets')

    def test_a_saio_box_is_refused(self):
        path = self.folder / 'saio.mp4'
        with_extra_box(self.tail, path, add_to_stbl=(b'saio', full(0, struct.pack('>II', 1, 0))))
        self.refuses(path, 'sample information offsets')

    def test_an_iloc_box_in_a_top_level_meta_is_refused(self):
        path = self.folder / 'iloc.mp4'
        meta = box(b'meta', full(0, box(b'hdlr', full(0, b'\0' * 4 + b'pict' + b'\0' * 13))
                                 + box(b'iloc', full(0, b'\x44\x00\x00\x00\x00\x00'))))
        with_extra_box(self.tail, path, top_level=meta)
        self.refuses(path, 'item locations')

    def test_a_data_reference_that_is_not_self_contained_is_refused(self):
        path = self.folder / 'dref.mp4'
        entry = box(b'url ', full(0, b'other.mov\0'))
        with_extra_box(self.tail, path, dref_entry=full(0, struct.pack('>I', 1) + entry))
        self.refuses(path, 'another file')


    def test_a_damaged_index_is_kept_with_a_reason_instead_of_raising(self):
        path = self.folder / 'damaged.mp4'
        with open(self.tail, 'rb') as file:
            boxes = mp4_edits._top_boxes(file)
        _, start, size, header = next(item for item in boxes if item[0] == b'moov')
        data = self.tail.read_bytes()
        movie = [(k, v) for k, v in library.atoms(data[start + header:start + size])]
        # The first track loses its media box: looking it up fails with a KeyError.
        movie = [(k, library.encode_boxes([(a, b) for a, b in library.atoms(v) if a != b'mdia']) if k == b'trak' else v)
                 for k, v in movie]
        path.write_bytes(data[:start] + box(b'moov', library.encode_boxes(movie)) + data[start + size:])
        before, said = path.read_bytes(), []
        self.assertEqual(web_optimised.optimise(path, say=said.append, setting=True), 'kept')
        self.assertEqual(path.read_bytes(), before)
        self.assertIn('damaged', said[0])

    def test_the_new_file_and_its_folder_are_flushed_to_disk_before_and_after_the_swap(self):
        path = self.folder / 'flush.mp4'
        shutil.copyfile(self.tail, path)
        calls = []
        real = web_optimised.os.fsync
        with patch.object(web_optimised.os, 'fsync', side_effect=lambda fd: calls.append(real(fd))):
            self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()
