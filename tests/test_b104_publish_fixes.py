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


# The subtitle file names (not pictures, nfo or manifest) among the names sent to the Trash.
def subtitles_only(names):
    return [name for name in names if name.endswith(('.sup', '.mks', '.idx', '.sub'))]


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
        self.assertEqual((out / 'A-poster.jpg').read_bytes(), b'A.mkv-poster.jpg-1')

    # S3b: publishing A, B and then B again must not trash A's pictures or manifest.
    def test_second_run_of_the_second_title_keeps_the_first_titles_files(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1')
        publish(self.root, out, 'B.mkv', '1')
        trashed, _ = publish(self.root, out, 'B.mkv', '2')
        self.assertEqual([name for name in trashed if name.startswith('A')], [])
        self.assertEqual(json.loads((out / 'A.manifest.json').read_text())['media'], 'A.mkv')

    # S3 (own rule): a title alone in its folder, with a manifest that names it, still replaces its own pictures with a lookup.
    def test_own_pictures_are_still_replaced(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1')
        trashed, _ = publish(self.root, out, 'A.mkv', '2', roles=('poster', 'fanart'))
        self.assertIn('A-poster.jpg', trashed)
        self.assertEqual((out / 'A-poster.jpg').read_bytes(), b'A.mkv-poster.jpg-2')

    # S3 (file type step): a poster of another type that no manifest of this title lists is never trashed because a lookup made a jpg.
    def test_other_titles_poster_of_another_type_is_kept(self):
        out = self.folder()
        (out / 'B-poster.png').write_bytes(b'someone else')
        trashed, _ = publish(self.root, out, 'B.mkv', '1', art=('poster.jpg',), roles=('poster',))
        self.assertEqual(trashed, [])
        self.assertTrue((out / 'B-poster.png').exists())

    # S4: an old prefixed picture that nothing replaces is the only copy and stays; it is named in the Run Log.
    def test_old_prefixed_pictures_stay_when_nothing_replaces_them(self):
        out = self.folder()
        (out / 'A-backdrop.jpg').write_bytes(b'only backdrop')
        (out / 'A-logo.png').write_bytes(b'only logo')
        trashed, notes = publish(self.root, out, 'A.mkv', '1', art=(), roles=('poster',))
        self.assertEqual(trashed, [])
        self.assertTrue((out / 'A-backdrop.jpg').exists() and (out / 'A-logo.png').exists())
        self.assertTrue(any('A-backdrop.jpg' in line for line in notes))

    # S4: an old name the earlier manifest lists, and whose replacement is saved, is retired to the Trash.
    def test_listed_prefixed_picture_with_a_published_replacement_is_retired(self):
        out = self.folder()
        (out / 'A-backdrop.jpg').write_bytes(b'old')
        (out / 'A.manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': ['A-backdrop.jpg'], 'replaced_artwork': ['A-backdrop.jpg']}))
        trashed, _ = publish(self.root, out, 'A.mkv', '1', art=('fanart.jpg',), roles=('fanart',))
        self.assertIn('A-backdrop.jpg', trashed)
        self.assertEqual((out / 'A-fanart.jpg').read_bytes(), b'A.mkv-fanart.jpg-1')

    # S4: "<name>-backdrop.jpg" is kept when its replacement is someone else's file, so nothing of ours replaced it.
    def test_prefixed_fanart_stays_when_the_plain_one_is_not_ours(self):
        out = self.folder()
        (out / 'A-fanart.jpg').write_bytes(b'theirs')
        (out / 'A-backdrop.jpg').write_bytes(b'A only backdrop')
        (out / 'A.manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': ['A-backdrop.jpg']}))
        trashed, _ = publish(self.root, out, 'A.mkv', '1')
        self.assertNotIn('A-backdrop.jpg', trashed)
        self.assertTrue((out / 'A-backdrop.jpg').exists())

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
        self.assertIn('A.en.2.sup', json.loads((out / 'A.manifest.json').read_text())['subtitle_files'])
        self.assertTrue(any('A.en.2.sup' in line for line in notes))

    # M3 (changed by D-556): this title's own earlier file (listed in its manifest) is replaced; a track this run merely does not make is NOT
    # sent to the Trash any more (it may be the only copy): it stays and is listed again.
    def test_own_earlier_subtitle_files_are_replaced_and_unmade_ones_kept(self):
        out = self.folder()
        publish(self.root, out, 'A.mkv', '1', files=('A.en.sup', 'A.en.2.sup'), subtitles=('A.en.sup', 'A.en.2.sup'))
        trashed, _ = publish(self.root, out, 'A.mkv', '2', files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertIn('A.en.sup', trashed)
        self.assertNotIn('A.en.2.sup', trashed)
        self.assertEqual((out / 'A.en.sup').read_bytes(), b'2')
        self.assertTrue((out / 'A.en.2.sup').exists())
        self.assertIn('A.en.2.sup', json.loads((out / 'A.manifest.json').read_text())['subtitle_files'])

    # M3: a file with the same bytes already there is simply left (nothing numbered, nothing trashed).
    def test_identical_subtitle_file_already_there_is_left_alone(self):
        out = self.folder()
        (out / 'A.en.sup').write_bytes(b'1')
        trashed, _ = publish(self.root, out, 'A.mkv', '1', files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertEqual(trashed, [])
        self.assertFalse((out / 'A.en.2.sup').exists())


# Tests for the second re-check of build 105 (decision D-556).
class RecheckTests(unittest.TestCase):
    # A fresh temporary root, removed afterwards.
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='b104-recheck-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.out = self.root / 'lib'
        self.out.mkdir()

    # A, B: a run that makes no subtitle file (the source is the finished MP4) keeps the earlier ones, lists them again, trashes nothing.
    def test_a_run_that_makes_no_subtitle_file_keeps_the_earlier_ones(self):
        publish(self.root, self.out, 'Out.mp4', '1', art=(), files=('Out.und.sup',), subtitles=('Out.und.sup',))
        for media in ('Out.mp4', 'Out.mov'):
            trashed, notes = publish(self.root, self.out, media, '2', art=())
            self.assertEqual(subtitles_only(trashed), [])
            self.assertTrue((self.out / 'Out.und.sup').is_file())
            self.assertIn('Out.und.sup', json.loads((self.out / 'Out.manifest.json').read_text())['subtitle_files'])
            self.assertTrue(any('Out.und.sup' in line for line in notes))

    # A track replaced under another ending is still sent to the Trash (the replacement is published).
    def test_a_replacement_for_the_same_track_trashes_the_old_file(self):
        publish(self.root, self.out, 'A.mkv', '1', art=(), files=('A.en.mks',), subtitles=('A.en.mks',))
        trashed, _ = publish(self.root, self.out, 'A.mkv', '2', art=(), files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertEqual(subtitles_only(trashed), ['A.en.mks'])
        self.assertTrue((self.out / 'A.en.sup').is_file())

    # f: a person's own file with the same bytes as ours is left and NOT listed, so a later run without subtitles never trashes it.
    def test_identical_persons_file_is_not_listed_as_ours(self):
        (self.out / 'A.en.sup').write_bytes(b'1')
        publish(self.root, self.out, 'A.mkv', '1', art=(), files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertNotIn('A.en.sup', json.loads((self.out / 'A.manifest.json').read_text()).get('subtitle_files', []))
        trashed, _ = publish(self.root, self.out, 'A.mkv', '2', art=())
        self.assertEqual(subtitles_only(trashed), [])
        self.assertTrue((self.out / 'A.en.sup').is_file())

    # When a person's file is in the way, each run reuses OUR listed number instead of renumbering and trashing the earlier one.
    def test_our_listed_number_is_reused(self):
        (self.out / 'A.en.sup').write_bytes(b'person')
        for tag in ('1', '2', '3'):
            trashed, _ = publish(self.root, self.out, 'A.mkv', tag, art=(), files=('A.en.sup',), subtitles=('A.en.sup',))
            self.assertEqual((self.out / 'A.en.sup').read_bytes(), b'person')
            self.assertEqual((self.out / 'A.en.2.sup').read_bytes(), tag.encode())
            self.assertFalse((self.out / 'A.en.3.sup').exists())
            self.assertNotIn('A.en.3.sup', subtitles_only(trashed))

    # The extra video endings count: with no manifest, another title's .vob (or .3gp ...) means the poster is not this title's.
    def test_more_video_endings_make_a_folder_shared(self):
        for ending in ('vob', '3gp', 'mk3d', 'divx', 'rmvb', 'm2v', 'mxf', 'asf'):
            folder = self.root / f'f-{ending}'
            folder.mkdir()
            (folder / f'B.{ending}').write_bytes(b'x')
            self.assertTrue(library.holds_other_titles(folder, 'A', 'A.mkv'), ending)

    # A library root with films in subfolders: its own poster.jpg is not this title's and is never sent to the Trash.
    def test_videos_in_subfolders_make_a_folder_shared(self):
        (self.out / 'Film B').mkdir()
        (self.out / 'Film B' / 'B.mkv').write_bytes(b'x')
        (self.out / 'poster.jpg').write_bytes(b'collection')
        trashed, _ = publish(self.root, self.out, 'A.mkv', '1', art=('poster.jpg',), roles=('poster',))
        self.assertEqual(trashed, [])
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'collection')

    # Matroska subtitle files that differ only in bytes but are the same subtitle (the worker's comparison) get no numbered duplicate.
    def test_same_content_comparison_is_used_for_the_plan(self):
        (self.out / 'A.en.mks').write_bytes(b'bytes one')
        staging = Path(tempfile.mkdtemp(dir=self.root))
        (staging / 'A.en.mks').write_bytes(b'bytes two')
        (staging / 'manifest.json').write_text(json.dumps({'media': 'A.mkv', 'subtitle_files': ['A.en.mks']}))
        with mock.patch.object(subtitle_files, 'same_content', lambda one, two: True):
            final, skip, numbered = library.plan_subtitle_names(staging, self.out, 'A', set())
        self.assertEqual(skip, {'A.en.mks'})
        self.assertEqual(numbered, [])


# The sing-along files of an earlier run (#768).
class SingAlongPublishTests(unittest.TestCase):
    # A fresh temporary root, removed afterwards.
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='b104-singalong-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.out = self.root / 'lib'
        self.out.mkdir()

    # Packaging again with only the picture original keeps the earlier sing-along files: a ".sup" is not their replacement.
    def test_a_sup_alone_keeps_the_earlier_sing_along_files(self):
        first = ('A.en.sup', 'A.en.singalong.ass', 'A.en.singalong-notes.md')
        publish(self.root, self.out, 'A.mkv', '1', art=(), files=first, subtitles=first)
        trashed, _ = publish(self.root, self.out, 'A.mkv', '2', art=(), files=('A.en.sup',), subtitles=('A.en.sup',))
        self.assertEqual([name for name in trashed if 'singalong' in name], [])
        for name in first[1:]:
            self.assertEqual((self.out / name).read_bytes(), b'1')
            self.assertIn(name, json.loads((self.out / 'A.manifest.json').read_text())['subtitle_files'])

    # An identical ".sup" already there does not push the sing-along files to a second number.
    def test_identical_sup_present_adds_the_sing_along_files_without_a_number(self):
        (self.out / 'A.en.sup').write_bytes(b'1')
        files = ('A.en.sup', 'A.en.singalong.ass', 'A.en.singalong.json')
        publish(self.root, self.out, 'A.mkv', '1', art=(), files=files, subtitles=files)
        self.assertEqual(sorted(p.name for p in self.out.iterdir() if p.name.startswith('A.en')), sorted(files))

    # A person's own different file is never replaced; our whole track takes the next number.
    def test_a_persons_different_sing_along_file_is_never_replaced(self):
        (self.out / 'A.en.singalong.ass').write_bytes(b'person')
        files = ('A.en.sup', 'A.en.singalong.ass')
        publish(self.root, self.out, 'A.mkv', '1', art=(), files=files, subtitles=files)
        self.assertEqual((self.out / 'A.en.singalong.ass').read_bytes(), b'person')
        self.assertEqual((self.out / 'A.en.2.singalong.ass').read_bytes(), b'1')
        self.assertEqual((self.out / 'A.en.2.sup').read_bytes(), b'1')


# Tests for the two small fixes after the third review (decision D-557).
class ThirdReviewTests(unittest.TestCase):
    # A fresh temporary root, removed afterwards.
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='b104-third-'))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.out = self.root / 'lib'
        self.out.mkdir()

    # Names in the folder that belong to one subtitle stem, sorted.
    def names(self, prefix):
        return sorted(p.name for p in self.out.iterdir() if p.name.startswith(prefix))

    # In a shared folder (manifest.json belongs to film A) with a person's different BOut.und.sup, packaging B again and again stops at .2.
    def test_shared_folder_repackage_stops_growing_at_number_two(self):
        (self.out / 'A.mkv').write_bytes(b'a')
        (self.out / 'manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': [], 'nfo_aliases': [], 'subtitle_files': []}))
        (self.out / 'BOut.und.sup').write_bytes(b'person')
        for _ in range(5):
            publish(self.root, self.out, 'BOut.mp4', 'x', art=(), files=('BOut.und.sup',), subtitles=('BOut.und.sup',))
            (self.out / 'manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': [], 'nfo_aliases': [], 'subtitle_files': []}))
        self.assertEqual(self.names('BOut.und'), ['BOut.und.2.sup', 'BOut.und.sup'])
        self.assertEqual((self.out / 'BOut.und.sup').read_bytes(), b'person')

    # Publish film A with its own subtitle files, each with its own bytes (files: name -> bytes). Output: names sent to the Trash.
    def package(self, files):
        staging = Path(tempfile.mkdtemp(dir=self.root))
        (staging / 'A.mkv').write_bytes(b'media')
        for name, data in files.items():
            (staging / name).write_bytes(data)
        (staging / 'manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': [], 'nfo_aliases': [], 'subtitle_files': list(files)}))
        trashed = []
        (self.out / 'A.mkv').unlink(missing_ok=True)
        library.publish_flat_package(staging, self.out, 'A.mkv', None, note=lambda line: None, trash=lambda path: (trashed.append(path.name), path.unlink()))
        return trashed

    # Own folder with a person's A.en.sup and two different tracks of ours: a later run with track 1 only keeps track 2's file.
    def test_second_track_is_kept_when_a_later_run_has_only_the_first(self):
        (self.out / 'A.en.sup').write_bytes(b'person')
        both = {'A.en.sup': b'track one', 'A.en.2.sup': b'track two'}
        for _ in range(2):
            self.package(both)
        trashed = self.package({'A.en.sup': b'track one'})
        # Track 2's file is never sent to the Trash (track 1's identical file may be swapped in place), and all three files are still there.
        self.assertNotIn('A.en.2.sup', trashed)
        self.assertEqual(sorted((self.out / n).read_bytes() for n in self.names('A.en')), [b'person', b'track one', b'track two'])

    # The job's own hidden working folder inside the destination folder is not another title: a lone film is still own.
    def test_hidden_working_folder_does_not_make_a_folder_shared(self):
        (self.out / 'A.mkv').write_bytes(b'x')
        work = self.out / '.meedya-job-1234' / 'package'
        work.mkdir(parents=True)
        (work / 'A.mkv').write_bytes(b'x')
        (self.out / 'poster.jpg').write_bytes(b'old')
        (self.out / 'manifest.json').write_text(json.dumps({'media': 'A.mkv', 'artwork': ['poster.jpg'], 'replaced_artwork': ['poster.jpg']}))
        self.assertFalse(library.holds_other_titles(self.out, 'A', 'A.mkv'))
        trashed, _ = publish(self.root, self.out, 'A.mkv', 'new', art=('poster.jpg',), roles=('poster',))
        self.assertIn('poster.jpg', trashed)
        self.assertEqual((self.out / 'A-poster.jpg').read_bytes(), b'A.mkv-poster.jpg-new')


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
