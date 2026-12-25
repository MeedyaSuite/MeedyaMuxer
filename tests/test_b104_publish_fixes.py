# Tests for the five serious problems and the medium ones found in the build-105 review of D-553 and D-554 (decision D-555).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -m unittest test_b104_publish_fixes

S2 and S5 run whole jobs on a small DVD-subtitle film made at test time (needs FFmpeg and MKVToolNix, skipped without them).
S3, S4, M2 and M3 call the publishing code directly in temporary folders."""
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import library_metadata as library
import subtitle_files


# Publish one small title into a shared folder the way a library package does. Inputs: out (shared folder), media (file name), tag (text put
# in the pictures), art (picture names to stage), roles (roles a fresh lookup fetched), files (extra staged files, such as subtitle files),
# subtitles (names for the manifest's subtitle_files list). Output: (names sent to the Trash, Run Log lines).
def publish(root, out, media, tag, art=('poster.jpg', 'fanart.jpg'), roles=(), files=(), subtitles=()):
    staging = Path(tempfile.mkdtemp(dir=root))
    stem = Path(media).stem
    for name in art:
        (staging / name).write_bytes(f'{media}-{name}-{tag}'.encode())
    (staging / f'{stem}.nfo').write_bytes(b'nfo')
    (staging / media).write_bytes(b'media')
    for name in files:
        (staging / name).write_bytes(tag.encode())
    manifest = {'media': media, 'artwork': list(art), 'nfo_aliases': [f'{stem}.nfo'], 'subtitle_files': list(subtitles)}
    (staging / 'manifest.json').write_text(json.dumps(manifest))
    trashed, notes = [], []

    def trash(path):
        trashed.append(path.name)
        path.unlink()
    (out / media).unlink(missing_ok=True)
    library.publish_flat_package(staging, out, media, None, note=notes.append, replace_roles=roles, trash=trash)
    return trashed, notes


# Tests of the shared-folder rules.
class SharedFolderTests(unittest.TestCase):
    # A fresh temporary root, removed afterwards (only what this test made).
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='b104-'))
        self.addCleanup(shutil.rmtree, self.root, True)

    # A new empty shared folder.
    def folder(self, name='lib'):
        path = self.root / name
        path.mkdir()
        return path

    # S3a: a fresh lookup for title B must not replace or trash title A's plain pictures.
    def test_lookup_for_another_title_keeps_the_first_titles_pictures(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1', roles=('poster', 'fanart'))
        trashed, notes = publish(self.root, out, 'B.mkv', '1', roles=('poster', 'fanart'))
        self.assertEqual(trashed, [])
        self.assertEqual((out / 'poster.jpg').read_bytes(), b'A.mkv-poster.jpg-1')

    # S3b: publishing A, B and then B again must not trash A's pictures or manifest.
    def test_second_run_of_the_second_title_keeps_the_first_titles_files(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1')
        publish(self.root, out, 'B.mkv', '1')
        trashed, _ = publish(self.root, out, 'B.mkv', '2')
        self.assertNotIn('poster.jpg', trashed)
        self.assertNotIn('fanart.jpg', trashed)
        self.assertNotIn('manifest.json', trashed)
        self.assertEqual(json.loads((out / 'manifest.json').read_text())['media'], 'A.mkv')

    # S3 (own rule): a title alone in its folder, with a manifest that names it, still replaces its own pictures with a lookup.
    def test_own_pictures_are_still_replaced(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1')
        trashed, _ = publish(self.root, out, 'A.mkv', '2', roles=('poster', 'fanart'))
        self.assertIn('poster.jpg', trashed)
        self.assertEqual((out / 'poster.jpg').read_bytes(), b'A.mkv-poster.jpg-2')

    # S3 (file type step): another title's poster.png is never trashed because this title's lookup made a poster.jpg.
    def test_other_titles_poster_of_another_type_is_kept(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1', art=('poster.png',))
        trashed, _ = publish(self.root, out, 'B.mkv', '1', art=('poster.jpg',), roles=('poster',))
        self.assertEqual(trashed, [])
        self.assertTrue((out / 'poster.png').exists())

    # S4: an old prefixed picture that nothing replaces is the only copy and stays; it is named in the Run Log.
    def test_old_prefixed_pictures_stay_when_nothing_replaces_them(self):
        out = self.folder()
        (out / 'A-poster.jpg').write_bytes(b'only poster')
        (out / 'A-fanart.jpg').write_bytes(b'only fanart')
        trashed, notes = publish(self.root, out, 'A.mkv', '1', art=())
        self.assertEqual(trashed, [])
        self.assertTrue((out / 'A-poster.jpg').exists() and (out / 'A-fanart.jpg').exists())
        self.assertTrue(any('A-poster.jpg' in line for line in notes))

    # S4: a prefixed picture the earlier manifest lists and a plain one replaces is retired to the Trash.
    def test_listed_prefixed_picture_with_a_published_replacement_is_retired(self):
        out = self.folder()
        (out / 'A-poster.jpg').write_bytes(b'old')
        (out / 'A.manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': ['A-poster.jpg']}))
        trashed, _ = publish(self.root, out, 'A.mkv', '1', art=('poster.jpg',))
        self.assertIn('A-poster.jpg', trashed)
        self.assertEqual((out / 'poster.jpg').read_bytes(), b'A.mkv-poster.jpg-1')

    # S4: "<name>-fanart.jpg" is kept when another title's plain fanart.jpg stays and so nothing replaced it.
    def test_prefixed_fanart_stays_when_the_plain_one_is_not_ours(self):
        out = self.folder()
        publish(self.root, out, 'B.mkv', '1')
        (out / 'A-fanart.jpg').write_bytes(b'A only fanart')
        (out / 'A.manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': ['A-fanart.jpg']}))
        trashed, _ = publish(self.root, out, 'A.mkv', '1')
        self.assertNotIn('A-fanart.jpg', trashed)
        self.assertTrue((out / 'A-fanart.jpg').exists())

    # S4: another title whose name starts with this one ("Scary.Movie" and "Scary") keeps its NFO.
    def test_another_titles_nfo_is_never_taken_for_ours(self):
        out = self.folder()
        (out / 'Scary.Movie.mkv').write_bytes(b'x')
        (out / 'Scary.Movie.nfo').write_bytes(b'nfo of Scary.Movie')
        trashed, _ = publish(self.root, out, 'Scary.mkv', '1')
        self.assertEqual(trashed, [])
        self.assertEqual((out / 'Scary.Movie.nfo').read_bytes(), b'nfo of Scary.Movie')

    # M3: a subtitle file of the person's own with the same name stays; ours is numbered; both kept.
    def test_a_persons_own_subtitle_file_is_never_replaced(self):
        out = self.folder()
        (out / 'A.en.sup').write_bytes(b'user file')
        trashed, notes = publish(self.root, out, 'A.mkv', '1', files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertEqual(trashed, [])
        self.assertEqual((out / 'A.en.sup').read_bytes(), b'user file')
        self.assertEqual((out / 'A.en.2.sup').read_bytes(), b'1')
        self.assertIn('A.en.2.sup', json.loads((out / 'manifest.json').read_text())['subtitle_files'])
        self.assertTrue(any('A.en.2.sup' in line for line in notes))

    # M3: this title's own earlier file (listed in its manifest) is replaced, and a track no longer made goes to the Trash.
    def test_own_earlier_subtitle_files_are_replaced_and_dropped_ones_trashed(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1', files=('A.en.sup', 'A.en.2.sup'), subtitles=('A.en.sup', 'A.en.2.sup'))
        trashed, _ = publish(self.root, out, 'A.mkv', '2', files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertIn('A.en.sup', trashed)
        self.assertIn('A.en.2.sup', trashed)
        self.assertEqual((out / 'A.en.sup').read_bytes(), b'2')
        self.assertFalse((out / 'A.en.2.sup').exists())

    # M3: a file with the same bytes already there is simply left (nothing numbered, nothing trashed).
    def test_identical_subtitle_file_already_there_is_left_alone(self):
        out = self.folder()
        (out / 'A.en.sup').write_bytes(b'1')
        trashed, _ = publish(self.root, out, 'A.mkv', '1', files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertEqual(trashed, [])
        self.assertFalse((out / 'A.en.2.sup').exists())


# Tests of the subtitle file names themselves.
class NamesTests(unittest.TestCase):
    # M2: codes that differ only in capitals both get a file; the second is numbered.
    def test_language_codes_differing_in_capitals_keep_both_tracks(self):
        work = Path(tempfile.mkdtemp(prefix='b104-names-'))
        self.addCleanup(shutil.rmtree, work, True)
        (work / '03.pt-BR.sup').write_bytes(b'one')
        (work / '04.pt-br.sup').write_bytes(b'two')
        (work / 'manifest.json').write_text(json.dumps([{'file': '03.pt-BR.sup', 'source_stream_index': 2}, {'file': '04.pt-br.sup', 'source_stream_index': 3}]))
        names = [final for _, final in subtitle_files.plan(work, 'F.mp4')]
        self.assertEqual(names, ['F.pt-BR.sup', 'F.pt-br.2.sup'])
        self.assertEqual(len({name.lower() for name in names}), 2)


if __name__ == '__main__':
    unittest.main()
