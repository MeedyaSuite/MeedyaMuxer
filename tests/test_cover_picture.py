# The Metadata tab's cover picture: read it for display, replace it, remove it (D-544, issue #705, J17), on real small files.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only (FFmpeg makes a 1-second clip and the pictures; nothing is downloaded). Every save is checked for what must NOT change:
the decoded picture and sound of the file, and the other pictures."""
# contextlib captures what the worker prints.
import contextlib
# io holds the captured output.
import io
# json reads the lines the worker prints.
import json
# shutil finds FFmpeg and removes preview folders.
import shutil
# struct and zlib build a PNG that claims a huge size.
import struct
import zlib
# subprocess runs FFmpeg.
import subprocess
# sys puts the engine on the import path.
import sys
# tempfile makes a folder per test.
import tempfile
# unittest is the test framework.
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))

import library_metadata as library  # noqa: E402
import remux_helper as worker  # noqa: E402

# The Plus FFmpeg of this Mac, used when the normal one is missing.
PLUS = Path('/private/tmp/claude-501/s/905453578315/scratchpad/fdkenv/ffmpeg-fdk')
# FFmpeg: the one the worker uses, else the Plus one.
try:
    FFMPEG = worker.tool('ffmpeg')
except RuntimeError:
    FFMPEG = str(PLUS) if PLUS.is_file() else None
# The MKV tools the MKV tests need.
try:
    MKV_TOOLS = bool(worker.tool('mkvpropedit') and worker.tool('mkvextract') and worker.tool('mkvmerge'))
except RuntimeError:
    MKV_TOOLS = False


# Runs FFmpeg quietly; raises when it fails.
def ffmpeg(*arguments):
    subprocess.run([FFMPEG, '-v', 'error', '-y', *arguments], check=True, capture_output=True)


# The MD5 of every decoded frame or sample of one kind ('v' or 'a') of a file: the proof that the picture and sound are unchanged.
def decoded(path, kind):
    result = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', f'0:{kind}:0', '-f', 'framemd5', '-'],
                            check=True, capture_output=True, text=True)
    # Drop the comment lines at the top (they hold the file's own name).
    return [line for line in result.stdout.splitlines() if not line.startswith('#')]


@unittest.skipUnless(FFMPEG, 'FFmpeg is needed')
class CoverCase(unittest.TestCase):
    # A folder, a front picture (JPEG, red), a replacement (PNG, blue) and a second picture for the multi-picture test.
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name).resolve()
        self.out = self.base / 'out'
        self.out.mkdir()
        self.old = self.base / 'old.jpg'
        self.new = self.base / 'new.png'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=red:s=64x64', '-frames:v', '1', str(self.old))
        ffmpeg('-f', 'lavfi', '-i', 'color=c=blue:s=48x48', '-frames:v', '1', str(self.new))
        for item in (patch.object(worker, 'start_run_log', return_value=(self.base / 'log.txt', None)),
                     patch.object(worker, 'close_run_log'), patch.object(worker, 'progress', lambda text: None)):
            item.start()
            self.addCleanup(item.stop)

    # A 1-second clip with sound and the given cover picture, in the container the suffix names ('' for no cover).
    def clip(self, suffix, cover=True):
        path = self.base / f'clip{suffix}'
        # FFmpeg's MOV writer has no cover tag, so a MOV with a cover is made cover-less and given one by the app's own save.
        if suffix == '.mov' and cover:
            plain = self.base / 'plain'
            plain.mkdir(exist_ok=True)
            bare = plain / 'clip.mov'
            if not bare.exists():
                self.base, kept = plain, self.base
                try:
                    bare = self.clip('.mov', cover=False)
                finally:
                    self.base = kept
            saved = self.save(bare, {'action': 'replace', 'path': str(self.old)})
            shutil.copy(saved, path)
            return path
        common = ['-f', 'lavfi', '-i', 'testsrc=s=160x96:d=1:r=10', '-f', 'lavfi', '-i', 'sine=d=1']
        if suffix == '.mkv':
            extra = ['-attach', str(self.old), '-metadata:s:t:0', 'mimetype=image/jpeg', '-metadata:s:t:0', 'filename=cover.jpg'] if cover else []
            ffmpeg(*common, *extra, '-c:v', 'libx264', '-c:a', 'aac', str(path))
        elif cover:
            ffmpeg(*common, '-i', str(self.old), '-map', '0:v', '-map', '1:a', '-map', '2', '-c:v:0', 'libx264', '-c:a', 'aac',
                   '-c:v:1', 'copy', '-disposition:v:1', 'attached_pic', str(path))
        else:
            ffmpeg(*common, '-c:v', 'libx264', '-c:a', 'aac', str(path))
        return path

    # The editor document's revision of a file (what the app sends back with its edits).
    def revision(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            worker.run_metadata_job(str(path), '--metadata-inspect')
        return json.loads(out.getvalue().split('MEEDYA_METADATA=', 1)[1])['revision']

    # Saves with a cover request and returns the saved media file. in_place saves over the original (the Trash step is replaced by a plain move).
    def save(self, path, cover, in_place=False, **more):
        self.count = getattr(self, 'count', 0) + 1
        self.last_dest = self.out / f'd{self.count}'
        self.last_dest.mkdir()
        edits = {'revision': self.revision(path), 'destination': str(self.last_dest), 'fields': {}, 'tracks': {}, 'cover': cover, **more}
        if in_place:
            edits['replaceOriginal'] = True

        # The original goes to the Trash in the app; here the staged file just takes its place.
        def publish(staged, source, revision):
            staged.replace(source)

        with patch.object(worker, 'trash_original_and_publish', side_effect=publish), contextlib.redirect_stdout(io.StringIO()):
            worker.run_metadata_job(str(path), '--metadata-edit', edits, batch=True)
        return path if in_place else self.last_dest / f'{path.stem} - library package' / path.name

    # The cover pictures a saved file holds: MP4 and MOV in their cover tag, an MKV as attached files named cover.*.
    def pictures(self, path):
        if path.suffix == '.mkv':
            import matroska_details
            import matroska_keep
            names = [str(matroska_keep.mkv.get(entry, 'FileName', '')).lower()
                     for _, entry in matroska_keep.mkv.read(path)[matroska_keep.mkv.ATTACHMENTS]]
            return [data for name, data in zip(names, matroska_details.attachment_data(path)) if name.startswith(('cover', 'small_cover'))]
        return library.file_pictures(path)

    # The saved file must hold the same decoded picture and sound as the original.
    def assert_media_unchanged(self, original, saved):
        self.assertEqual(decoded(original, 'v'), decoded(saved, 'v'))
        self.assertEqual(decoded(original, 'a'), decoded(saved, 'a'))


class Replace(CoverCase):
    # Scenario: replacing the cover of an MP4 or MOV copy puts the new picture in front, takes the old front picture out, and leaves
    # the decoded picture and sound alone. A failure means the Metadata tab's Replace changes more than the cover.
    def test_mp4_and_mov_copy(self):
        for suffix in ('.mp4', '.mov'):
            with self.subTest(suffix):
                source = self.clip(suffix)
                saved = self.save(source, {'action': 'replace', 'path': str(self.new)})
                self.assertEqual(self.pictures(saved), [self.new.read_bytes()])
                self.assert_media_unchanged(source, saved)
                # The original is untouched and still holds its own cover.
                self.assertEqual(self.pictures(source), [self.old.read_bytes()])

    # Scenario: the same for an MKV copy (its attached cover is swapped).
    @unittest.skipUnless(MKV_TOOLS, 'MKVToolNix is needed')
    def test_mkv_copy(self):
        source = self.clip('.mkv')
        saved = self.save(source, {'action': 'replace', 'path': str(self.new)})
        self.assertEqual(self.pictures(saved), [self.new.read_bytes()])
        self.assert_media_unchanged(source, saved)
        self.assertEqual(self.pictures(source), [self.old.read_bytes()])

    # Scenario: replacing in place gives the same result in the file at the original path.
    def test_in_place(self):
        suffixes = ['.mp4', '.mov'] + (['.mkv'] if MKV_TOOLS else [])
        for suffix in suffixes:
            with self.subTest(suffix):
                path = self.base / f'place{suffix}'
                shutil.copy(self.clip(suffix), path)
                original = self.base / f'kept{suffix}'
                shutil.copy(path, original)
                saved = self.save(path, {'action': 'replace', 'path': str(self.new)}, in_place=True)
                self.assertEqual(self.pictures(saved), [self.new.read_bytes()])
                self.assert_media_unchanged(original, saved)

    # Scenario: a file with no cover gets one.
    def test_a_file_without_a_cover_gets_one(self):
        source = self.clip('.mp4', cover=False)
        saved = self.save(source, {'action': 'replace', 'path': str(self.new)})
        self.assertEqual(self.pictures(saved), [self.new.read_bytes()])
        self.assert_media_unchanged(source, saved)

    # Scenario: only the front picture goes; a second picture of the file stays behind the new one.
    def test_other_pictures_are_kept(self):
        source = self.clip('.mp4')
        extra = self.base / 'extra.png'
        ffmpeg('-f', 'lavfi', '-i', 'color=c=green:s=32x32', '-frames:v', '1', str(extra))
        # A second cover is added to the file by the library's own writer.
        library.write_mp4_covers(source, [self.old.read_bytes(), extra.read_bytes()], [{}, {}])
        self.assertEqual(len(self.pictures(source)), 2)
        saved = self.save(source, {'action': 'replace', 'path': str(self.new)})
        self.assertEqual(self.pictures(saved), [self.new.read_bytes(), extra.read_bytes()])
        # Removing takes only the front picture too.
        removed = self.save(source, 'remove')
        self.assertEqual(self.pictures(removed), [extra.read_bytes()])


class Remove(CoverCase):
    # Scenario: removing the cover leaves none, and the decoded picture and sound alone.
    def test_remove(self):
        suffixes = ['.mp4', '.mov'] + (['.mkv'] if MKV_TOOLS else [])
        for suffix in suffixes:
            for in_place in (False, True):
                with self.subTest(suffix=suffix, in_place=in_place):
                    source = self.clip(suffix)
                    path = self.base / f'r{int(in_place)}{suffix}' if in_place else source
                    if in_place:
                        shutil.copy(source, path)
                    saved = self.save(path, 'remove', in_place=in_place)
                    self.assertEqual(self.pictures(saved), [])
                    self.assert_media_unchanged(source, saved)


class Counted(CoverCase):
    # Scenario: a cover-only change is a change (Save is offered); keep alone is not.
    def test_a_cover_only_change_counts_and_keep_does_not(self):
        source = self.clip('.mp4')
        self.save(source, 'remove')
        with self.assertRaisesRegex(SystemExit, '1'):
            with contextlib.redirect_stderr(io.StringIO()):
                self.save(source, 'keep')


class Refused(CoverCase):
    # A PNG whose header claims a size far over the limit (no pixel data: the header alone is enough to refuse it).
    def huge(self):
        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
        path = self.base / 'huge.png'
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 30000, 30000, 8, 2, 0, 0, 0))
                         + chunk(b'IDAT', zlib.compress(b'\x00')) + chunk(b'IEND', b''))
        return path

    # Scenario: a picture that is too large, not a picture at all, or an unsafe type is refused before anything is written, for a
    # copy and in place. A failure means a bad picture could reach the file.
    def test_too_large_and_unsafe_pictures_are_refused(self):
        text = self.base / 'fake.png'
        text.write_bytes(b'<html>not a picture</html>')
        script = self.base / 'script.svg'
        script.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        missing = self.base / 'missing.png'
        for name, picture in (('too large', self.huge()), ('not a picture', text), ('svg with a script', script), ('missing', missing)):
            for in_place in (False, True):
                with self.subTest(name=name, in_place=in_place):
                    source = self.clip('.mp4')
                    before = source.read_bytes()
                    with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                        self.save(source, {'action': 'replace', 'path': str(picture)}, in_place=in_place)
                    self.assertIn(' failed: ', err.getvalue())
                    self.assertEqual(source.read_bytes(), before)
                    self.assertEqual(list(self.last_dest.iterdir()), [])

    # Scenario: the request itself is checked: unknown actions, keys or a path with a keep are refused.
    def test_bad_requests_are_refused(self):
        for request in ({'action': 'swap'}, {'action': 'replace'}, {'action': 'keep', 'path': 'x'}, {'action': 'remove', 'extra': 1}, 5, ['remove']):
            with self.subTest(request=request), self.assertRaises(ValueError):
                worker.metadata_cover_change(request)
        self.assertIsNone(worker.metadata_cover_change(None))
        self.assertIsNone(worker.metadata_cover_change('keep'))
        self.assertEqual(worker.metadata_cover_change('remove'), ('remove', None))


class Read(CoverCase):
    # Runs --cover-read on a file and returns its payload.
    def read(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(worker, 'RUN_TOKEN', 'TOKEN'):
            worker.run_cover_read(str(path))
        line = out.getvalue().strip().splitlines()[-1]
        self.assertTrue(line.startswith('MEEDYA_COVER_READ=TOKEN:'))
        return json.loads(line.split(':', 1)[1])

    # Scenario: the cover is returned as a small preview file with its facts; a file with no cover says so.
    def test_read_gives_a_preview_and_facts(self):
        suffixes = ['.mp4', '.mov'] + (['.mkv'] if MKV_TOOLS else [])
        for suffix in suffixes:
            with self.subTest(suffix):
                data = self.read(self.clip(suffix))
                self.addCleanup(lambda folder=data['folder']: shutil.rmtree(folder, ignore_errors=True))
                self.assertTrue(data['present'])
                self.assertEqual((data['width'], data['height'], data['type'], data['count']), (64, 64, 'jpeg', 1))
                self.assertTrue(Path(data['path']).is_file())
                self.assertIsNone(data['refused'])
        none = self.read(self.clip('.mp4', cover=False))
        self.assertFalse(none['present'])
        self.assertIsNone(none['path'])


if __name__ == '__main__':
    unittest.main()
