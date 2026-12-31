# D-616: library files take the video's name in front, except the names the apps fix themselves (season posters, folder.jpg, .plexmatch).
# Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_library_names
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: no network and no real Trash are used."""
# JSON for the staged manifest.
import json
# os and mock set the environment for one test.
import os
from unittest import mock
# Path handles file locations.
from pathlib import Path
# shutil removes scratch folders.
import shutil
# struct builds picture headers.
import struct
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# Make the application source and the test helpers importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The library code under test.
import library_metadata as library
# Real-media helpers (skipped when the tools are missing).
import picture_fixtures as pf
import test_container_faults as base
import remux_helper as worker

# The media file used throughout, and its name without the ending.
NAME = 'Film (2020).mp4'
STEM = 'Film (2020)'


# The start of a PNG of a given size: enough for the size to be read.
def png(width, height, tag=b''):
    return b'\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR' + struct.pack('>II', width, height) + tag


# What a finished package would stage for a title: the pictures made from `art`, the NFO, the media and a manifest.
def stage(root, tag, media=NAME, art=None, record=None, video_named=True, extra=()):
    record = record or {'type': 'movie', 'title': 'Film'}
    art = art if art is not None else {'poster.jpg': f'poster-{tag}'.encode(), 'fanart.jpg': f'fanart-{tag}'.encode()}
    pictures = library.pictures_to_write(library.artwork_aliases(art), record, video_named)
    folder = Path(tempfile.mkdtemp(dir=root))
    for name, data in pictures.items():
        (folder / name).write_bytes(data)
    stem = Path(media).stem
    (folder / f'{stem}.nfo').write_bytes(f'nfo-{tag}'.encode())
    (folder / media).write_bytes(f'media-{tag}'.encode())
    for name, data in extra:
        (folder / name).write_bytes(data)
    (folder / 'manifest.json').write_text(json.dumps({'media': media, 'metadata': record, 'artwork': sorted(pictures),
                                                      'nfo_aliases': [f'{stem}.nfo']}))
    return folder


# A temporary root, a fake Trash and a publish helper.
class Folders(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.out = self.folder('library')
        self.trashed = []
        self.notes = []

    def folder(self, name):
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def trash(self, path):
        self.trashed.append(path.name)
        path.unlink()

    # Publish one staged title into a folder (the media name is removed first, as a real re-run does through the Trash).
    def publish(self, tag, media=NAME, out=None, roles=(), **kwargs):
        out = out or self.out
        (out / media).unlink(missing_ok=True)
        library.publish_flat_package(stage(self.root, tag, media, **kwargs), out, media, None, note=self.notes.append,
                                     replace_roles=roles, trash=self.trash)

    def names(self, out=None):
        return sorted(path.name for path in (out or self.out).iterdir())

    def manifest(self, stem=STEM, out=None):
        return json.loads(((out or self.out) / f'{stem}.manifest.json').read_text())


class NameRuleTests(unittest.TestCase):
    def test_final_names(self):
        for staged, final in (('poster.jpg', f'{STEM}-poster.jpg'), ('thumb.png', f'{STEM}-thumb.png'), ('videonamed.jpg', f'{STEM}.jpg'),
                              ('clearlogo.png', f'{STEM}-clearlogo.png'), ('folder.jpg', 'folder.jpg'),
                              ('season01-poster.jpg', 'season01-poster.jpg'), ('season-specials-poster.png', 'season-specials-poster.png'),
                              (f'{STEM}-fanart.jpg', f'{STEM}-fanart.jpg')):
            self.assertEqual(library.final_picture_name(staged, STEM), final)

    def test_no_landscape_copy_of_the_fanart(self):
        art = library.artwork_aliases({'poster.jpg': b'p', 'fanart.jpg': b'f'})
        self.assertEqual(sorted(art), ['fanart.jpg', 'folder.jpg', 'poster.jpg'])
        self.assertIn('landscape.jpg', library.artwork_aliases({'landscape.jpg': b'l'}))

    def test_backdrop_and_logo_become_fanart_and_clearlogo(self):
        self.assertEqual(sorted(library.artwork_aliases({'backdrop.jpg': b'b', 'logo.png': b'l'})), ['clearlogo.png', 'fanart.jpg'])
        self.assertEqual(sorted(library.artwork_aliases({'backdrop.jpg': b'b', 'fanart.jpg': b'f'})), ['fanart.jpg'])

    def test_episode_picture_shape(self):
        record = {'type': 'episode', 'season': 1, 'episode': 2}
        wide = library.pictures_to_write(library.artwork_aliases({'poster.png': png(1920, 1080)}), record, True)
        self.assertEqual(sorted(wide), ['thumb.png', 'videonamed.png'])
        for size in ((1000, 1500), (900, 900)):
            tall = library.pictures_to_write(library.artwork_aliases({'poster.png': png(*size)}), record, True)
            self.assertEqual(sorted(tall), ['folder.png', 'season01-poster.png'])
        both = library.pictures_to_write(library.artwork_aliases({'poster.png': png(1920, 1080), 'season01-poster.jpg': b's'}), record, True)
        self.assertEqual(both['folder.jpg'], b's')
        self.assertEqual(sorted(both), ['folder.jpg', 'season01-poster.jpg', 'thumb.png', 'videonamed.png'])

    def test_switch_off_leaves_out_the_copy_named_after_the_video(self):
        art = library.artwork_aliases({'poster.jpg': b'p'})
        self.assertNotIn('videonamed.jpg', library.pictures_to_write(art, {'type': 'movie'}, False))


class FlatPublishTests(Folders):
    def test_one_film(self):
        self.publish('a')
        self.assertEqual(self.names(), sorted([NAME, f'{STEM}.jpg', f'{STEM}-poster.jpg', f'{STEM}-fanart.jpg', 'folder.jpg',
                                               f'{STEM}.nfo', f'{STEM}.manifest.json']))
        self.assertEqual((self.out / f'{STEM}.jpg').read_bytes(), (self.out / f'{STEM}-poster.jpg').read_bytes())

    def test_switch_off(self):
        self.publish('a', video_named=False)
        self.assertNotIn(f'{STEM}.jpg', self.names())

    def test_two_versions_in_one_folder_have_two_full_sets(self):
        out = self.folder('Film (2020)')
        self.publish('a', 'Film (2020) - 1080p.mp4', out)
        self.publish('b', 'Film (2020) - 2160p.mp4', out)
        for version in ('1080p', '2160p'):
            for end in ('-poster.jpg', '.jpg', '-fanart.jpg', '.manifest.json', '.nfo'):
                self.assertIn(f'Film (2020) - {version}{end}', self.names(out))
        self.assertIn('folder.jpg', self.names(out))
        self.assertEqual(self.trashed, [])

    def test_a_shared_folder_gets_no_folder_jpg(self):
        (self.out / 'Other.mkv').write_bytes(b'x')
        self.publish('a')
        self.assertNotIn('folder.jpg', self.names())
        self.assertNotIn('folder.jpg', self.manifest()['artwork'])

    def test_a_season_folder_gets_the_season_poster_as_folder_jpg(self):
        out = self.folder('Season 1')
        (out / 'Show S01E01.mp4').write_bytes(b'x')
        record = {'type': 'episode', 'season': 1, 'episode': 2, 'show': 'Show'}
        self.publish('a', 'Show S01E02.mp4', out, record=record, art={'poster.png': png(1920, 1080), 'season01-poster.jpg': b'season'})
        self.assertEqual((out / 'folder.jpg').read_bytes(), b'season')

    def test_a_second_run_replaces_our_own_files(self):
        self.publish('a', roles=('poster', 'fanart', 'clearlogo'))
        self.publish('b', roles=('poster', 'fanart', 'clearlogo'))
        self.assertEqual((self.out / f'{STEM}-poster.jpg').read_bytes(), b'poster-b')
        self.assertIn(f'{STEM}-poster.jpg', self.trashed)
        self.assertEqual(self.manifest()['media'], NAME)

    def test_an_unlisted_picture_is_kept_without_a_lookup_and_not_listed(self):
        (self.out / f'{STEM}-poster.jpg').write_bytes(b'theirs')
        self.publish('a')
        self.assertEqual((self.out / f'{STEM}-poster.jpg').read_bytes(), b'theirs')
        self.assertNotIn(f'{STEM}-poster.jpg', self.manifest()['artwork'])
        self.assertTrue(any('already in the folder' in line and f'{STEM}-poster.jpg' in line for line in self.notes), self.notes)
        # A later run still treats it as theirs.
        self.publish('b')
        self.assertEqual((self.out / f'{STEM}-poster.jpg').read_bytes(), b'theirs')

    def test_the_same_bytes_already_there_are_left_and_not_claimed(self):
        (self.out / f'{STEM}-poster.jpg').write_bytes(b'poster-a')
        self.publish('a')
        self.assertEqual(self.trashed, [])
        self.assertNotIn(f'{STEM}-poster.jpg', self.manifest()['artwork'])

    def test_a_lookup_replaces_their_picture_only_when_not_smaller(self):
        for theirs, ours, replaced in ((png(100, 100, b't'), png(200, 200), True), (png(300, 300, b't'), png(200, 200), False),
                                       (b'unreadable', png(200, 200), False)):
            self.trashed = []
            out = self.folder(f'case-{len(theirs)}-{theirs[-1]}-{replaced}-{ours[-1]}-{theirs[16:20].hex()}')
            (out / f'{STEM}-poster.png').write_bytes(theirs)
            self.publish('a', out=out, roles=('poster',), art={'poster.png': ours})
            self.assertEqual((out / f'{STEM}-poster.png').read_bytes(), ours if replaced else theirs)
            self.assertEqual(f'{STEM}-poster.png' in self.trashed, replaced)

    def test_their_folder_jpg_is_never_replaced_even_by_a_lookup(self):
        (self.out / 'folder.png').write_bytes(png(10, 10, b'theirs'))
        self.publish('a', roles=('poster',), art={'poster.png': png(2000, 3000)})
        self.assertEqual((self.out / 'folder.png').read_bytes(), png(10, 10, b'theirs'))
        self.assertNotIn('folder.png', self.trashed)

    # The "Lion King" case: pictures other software made, which no manifest of ours lists, are never touched.
    def test_unlisted_pictures_of_other_software_are_byte_for_byte_unchanged(self):
        theirs = {f'{STEM}-{role}.{kind}': f'other {role}'.encode()
                  for role, kind in (('backdrop', 'jpg'), ('landscape', 'jpg'), ('logo', 'png'), ('poster', 'jpg'))}
        for name, data in theirs.items():
            (self.out / name).write_bytes(data)
        self.publish('a')
        self.publish('b')
        for name, data in theirs.items():
            self.assertEqual((self.out / name).read_bytes(), data, name)
            self.assertNotIn(name, self.trashed)

    # The files builds 105 to 115 made, listed by the plain manifest, alone in the folder and replaced: to the Trash.
    def test_old_plain_files_go_to_the_trash_when_ours_replaced_and_alone(self):
        old = ['poster.jpg', 'fanart.jpg', 'backdrop.jpg', 'clearlogo.png', 'logo.png', 'landscape.jpg']
        for name in old:
            (self.out / name).write_bytes(b'old')
        # The listing alone is not proof (D-619): the earlier run also says it replaced them.
        (self.out / 'manifest.json').write_text(json.dumps({'media': NAME, 'artwork': old, 'replaced_artwork': old}))
        self.publish('a', art={'poster.jpg': b'p', 'fanart.jpg': b'f', 'clearlogo.png': b'c'}, roles=('poster', 'fanart', 'clearlogo'))
        self.assertEqual(sorted(self.trashed), sorted(['poster.jpg', 'fanart.jpg', 'backdrop.jpg', 'clearlogo.png', 'logo.png', 'manifest.json']))
        # No landscape was supplied, so there is no replacement for it: kept and named.
        self.assertIn('landscape.jpg', self.names())
        self.assertTrue(any('Kept these older files' in line and 'landscape.jpg' in line for line in self.notes), self.notes)

    def test_old_plain_files_stay_when_another_video_is_in_the_folder(self):
        for name in ('poster.jpg', 'fanart.jpg'):
            (self.out / name).write_bytes(b'old')
        (self.out / 'manifest.json').write_text(json.dumps({'media': NAME, 'artwork': ['poster.jpg', 'fanart.jpg']}))
        (self.out / 'Other.mkv').write_bytes(b'x')
        self.publish('a', roles=('poster', 'fanart', 'clearlogo'))
        self.assertEqual(self.trashed, [])
        self.assertTrue(any('Kept these older files' in line and 'poster.jpg' in line for line in self.notes), self.notes)

    def test_another_titles_plain_files_are_never_touched(self):
        (self.out / 'poster.jpg').write_bytes(b'other')
        (self.out / 'manifest.json').write_text(json.dumps({'media': 'Other.mp4', 'artwork': ['poster.jpg']}))
        self.publish('a')
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), b'other')
        self.assertEqual(json.loads((self.out / 'manifest.json').read_text())['media'], 'Other.mp4')
        self.assertEqual(self.trashed, [])

    def test_old_named_copies_go_only_when_listed_and_replaced(self):
        old = [f'{STEM}-backdrop.jpg', f'{STEM}-logo.png', f'{STEM}-folder.jpg', f'{STEM}.plexmatch']
        for name in old:
            (self.out / name).write_bytes(b'old')
        (self.out / f'{STEM}.manifest.json').write_text(json.dumps({'media': NAME, 'artwork': old[:3], 'replaced_artwork': old[:3],
                                                                   'plexmatch': old[3]}))
        self.publish('a', art={'poster.jpg': b'p', 'fanart.jpg': b'f', 'clearlogo.png': b'c'}, roles=('poster', 'fanart', 'clearlogo'))
        self.assertEqual(sorted(name for name in self.trashed if name in old), sorted(old))

    def test_the_copy_named_after_the_video_is_retired_only_when_listed_and_switched_off(self):
        self.publish('a', roles=('poster', 'fanart', 'clearlogo'))
        self.publish('b', video_named=False, roles=('poster', 'fanart', 'clearlogo'))
        self.assertIn(f'{STEM}.jpg', self.trashed)
        (self.out / f'{STEM}.jpg').write_bytes(b'mine')
        self.trashed = []
        self.publish('c', video_named=False, roles=('poster', 'fanart', 'clearlogo'))
        self.assertEqual((self.out / f'{STEM}.jpg').read_bytes(), b'mine')

    def test_without_a_trash_old_files_are_named_and_kept(self):
        (self.out / f'{STEM}-backdrop.jpg').write_bytes(b'old')
        (self.out / f'{STEM}.manifest.json').write_text(json.dumps({'media': NAME, 'artwork': [f'{STEM}-backdrop.jpg']}))
        notes = []
        library.publish_flat_package(stage(self.root, 'a'), self.out, NAME, None, note=notes.append, replace_roles=('fanart',))
        self.assertTrue((self.out / f'{STEM}-backdrop.jpg').is_file())
        self.assertTrue(any(f'{STEM}-backdrop.jpg' in line for line in notes), notes)

    def test_a_prefixed_plexmatch_is_never_created_and_a_conflicting_one_keeps_its_bytes(self):
        (self.out / '.plexmatch').write_bytes(b'title: Another Show\nseason: 2\n')
        record = {'type': 'episode', 'season': 1, 'episode': 2, 'show': 'Show'}
        self.publish('a', 'Show S01E02.mp4', record=record, extra=(('.plexmatch', b'title: Show\nseason: 1\nep: 2: Show S01E02.mp4\n'),))
        self.assertEqual((self.out / '.plexmatch').read_bytes(), b'title: Another Show\nseason: 2\n')
        self.assertFalse([name for name in self.names() if name.endswith('.plexmatch') and name != '.plexmatch'])
        self.assertNotIn('plexmatch', self.manifest('Show S01E02'))
        self.assertTrue(any(".plexmatch belongs to another show or season" in line for line in self.notes), self.notes)

    def test_another_titles_kept_picture_is_never_in_our_manifest(self):
        (self.out / f'{STEM}-poster.jpg').write_bytes(b'theirs')
        (self.out / 'folder.jpg').write_bytes(b'theirs too')
        self.publish('a')
        self.assertNotIn(f'{STEM}-poster.jpg', self.manifest()['artwork'])
        self.assertNotIn('folder.jpg', self.manifest()['artwork'])


# Faults found in review (D-619): a listing is not proof, a changed picture is the person's, and an unreadable or clashing file never
# fails the save.
class OwnershipTests(Folders):
    def plain_manifest(self, out, **lists):
        (out / 'manifest.json').write_text(json.dumps({'media': NAME, **lists}))

    # One save the way a job without a lookup does it: the pictures beside the video are read and published again.
    def save_again(self, tag):
        (self.out / NAME).write_bytes(b'video')
        self.publish(tag, art=library.local_artwork(self.out / NAME))

    def test_older_pictures_beside_the_video_do_not_beat_the_fetched_ones(self):
        (self.out / f'{STEM}-backdrop.jpg').write_bytes(png(1280, 720, b'OLDBACK'))
        (self.out / f'{STEM}-logo.png').write_bytes(png(400, 100, b'OLDLOGO'))
        fanart, logo = png(3840, 2160, b'FETCHED'), png(800, 310, b'FLOGO')
        self.publish('a', art={'poster.jpg': png(1000, 1500, b'P'), 'fanart.jpg': fanart, 'clearlogo.png': logo},
                     roles=('poster', 'fanart', 'clearlogo'))
        self.save_again('b')
        self.assertEqual((self.out / f'{STEM}-fanart.jpg').read_bytes(), fanart)
        self.assertEqual((self.out / f'{STEM}-clearlogo.png').read_bytes(), logo)

    def test_an_older_small_poster_of_another_type_is_not_used(self):
        for old, fetched in (('png', 'jpg'), ('jpg', 'png')):
            with self.subTest(old=old):
                self.out = self.folder('small-' + old)
                (self.out / f'{STEM}-poster.{old}').write_bytes(png(500, 750, b'OLD'))
                big = png(2000, 3000, b'FETCHED')
                self.publish('a', art={f'poster.{fetched}': big}, roles=('poster',))
                (self.out / NAME).write_bytes(b'video')
                self.assertEqual(library.local_artwork(self.out / NAME), {f'poster.{fetched}': big})
                before = self.names()
                self.save_again('b')
                self.assertEqual(self.names(), before)

    def test_without_a_lookup_a_smaller_picture_never_replaces_ours(self):
        big = png(4000, 6000, b'BIG')
        self.publish('a', art={'poster.jpg': big}, roles=('poster',))
        self.publish('b', art={'poster.jpg': png(300, 450, b'tiny')})
        for name in (f'{STEM}-poster.jpg', f'{STEM}.jpg', 'folder.jpg'):
            self.assertEqual((self.out / name).read_bytes(), big, name)
        self.assertTrue(any('only replaced after you look the title up' in line for line in self.notes), self.notes)

    def test_no_kept_notes_message_when_there_is_no_such_file(self):
        (self.out / f'{STEM}.en.singalong.ass').write_bytes(b'PERSON')
        files = {f'{STEM}.en.singalong.ass': b'A', f'{STEM}.en.singalong-notes.md': b'N1'}

        def save(files):
            staged = stage(self.root, 'a', extra=tuple(files.items()))
            data = json.loads((staged / 'manifest.json').read_text())
            data['subtitle_files'] = list(files)
            (staged / 'manifest.json').write_text(json.dumps(data))
            (self.out / NAME).unlink(missing_ok=True)
            library.publish_flat_package(staged, self.out, NAME, None, note=self.notes.append, trash=self.trash)
        save(files)
        (self.out / f'{STEM}.manifest.json').unlink()
        self.notes.clear()
        save(files)
        self.assertFalse(any('notes file was already there' in line for line in self.notes), self.notes)

    # D-621, the owner's decision: without a lookup, pictures already there are never replaced, renamed or moved to the Trash.
    def adopt_then_save_from_elsewhere(self, cover_name, cover):
        self.publish('a', art={'poster.jpg': png(1000, 1500, b'APP')}, roles=('poster',))
        (self.out / f'{STEM}-poster.jpg').write_bytes(png(1200, 1800, b'PERSON'))
        self.save_again('b')
        before = self.pictures()
        self.trashed.clear()
        self.publish('c', art={cover_name: cover})
        self.assertEqual(self.pictures(), before)
        self.assertFalse([name for name in self.trashed if name.endswith(('.jpg', '.png'))], self.trashed)

    def pictures(self, out=None):
        return {path.name: path.read_bytes() for path in (out or self.out).iterdir() if path.suffix in ('.jpg', '.png')}

    def test_a_taken_up_poster_survives_a_save_from_another_source(self):
        self.adopt_then_save_from_elsewhere('poster.jpg', png(1400, 2100, b'EMBEDDED'))

    def test_a_taken_up_poster_survives_a_png_cover_from_another_source(self):
        self.adopt_then_save_from_elsewhere('poster.png', png(1200, 1800, b'EMBEDDED'))

    def test_a_save_without_a_lookup_changes_and_bins_nothing(self):
        # The app's own pictures, one the person changed, older names of earlier builds and pictures of other software.
        self.publish('a', art={'poster.jpg': png(100, 150, b'APP'), 'fanart.jpg': png(16, 9, b'F'), 'clearlogo.png': png(8, 3, b'L')})
        (self.out / f'{STEM}-fanart.jpg').write_bytes(png(32, 18, b'MINE'))
        old = [f'{STEM}-backdrop.jpg', f'{STEM}-logo.png', f'{STEM}-folder.jpg', f'{STEM}-poster.png', 'poster.jpg', 'fanart.jpg', 'logo.png']
        for name in old:
            (self.out / name).write_bytes(png(1, 1, name.encode()))
        (self.out / 'manifest.json').write_text(json.dumps({'media': NAME, 'artwork': old[4:], 'replaced_artwork': old[4:]}))
        data = self.manifest()
        data['artwork'] += old[:3]
        data['replaced_artwork'] = old[:3]
        data.pop('artwork_sha256')
        (self.out / f'{STEM}.manifest.json').write_text(json.dumps(data))
        for switch in (True, False):
            before = self.pictures()
            self.trashed.clear()
            self.publish('b', art={'poster.png': png(900, 900, b'NEW'), 'fanart.png': png(900, 900, b'NEWF'),
                                   'clearlogo.jpg': png(900, 900, b'NEWL')}, video_named=switch)
            self.assertEqual(self.pictures(), before)
            self.assertFalse([name for name in self.trashed if name.endswith(('.jpg', '.png'))], self.trashed)
        self.assertTrue((self.out / 'manifest.json').is_file())

    # A damaged earlier manifest (checksums that are not a name-to-checksum list) must not stop a save.
    def test_a_damaged_checksum_list_does_not_stop_the_save(self):
        self.publish('a')
        data = self.manifest()
        data['artwork_sha256'] = ['not', 'a', 'table']
        (self.out / f'{STEM}.manifest.json').write_text(json.dumps(data))
        self.publish('b')
        self.assertIsInstance(self.manifest()['artwork_sha256'], dict)

    def test_a_missing_name_is_filled_from_the_persons_picture_on_a_later_save_too(self):
        self.publish('a', art={'poster.jpg': png(1000, 1500, b'APP')})
        chosen = png(1200, 1800, b'PERSON')
        (self.out / f'{STEM}-poster.jpg').write_bytes(chosen)
        self.save_again('b')
        (self.out / 'folder.jpg').unlink()
        self.save_again('c')
        self.assertEqual((self.out / 'folder.jpg').read_bytes(), chosen)

    def test_a_listed_but_unproven_plain_picture_is_kept(self):
        theirs = {'poster.jpg': png(2000, 3000, b'USER'), 'folder.jpg': png(2000, 3000, b'USERF')}
        for name, data in theirs.items():
            (self.out / name).write_bytes(data)
        self.plain_manifest(self.out, artwork=sorted(theirs))
        self.publish('a', art={'poster.jpg': png(1000, 1500, b'APP')}, roles=('poster', 'fanart', 'clearlogo'))
        for name, data in theirs.items():
            self.assertEqual((self.out / name).read_bytes(), data, name)
            self.assertNotIn(name, self.trashed)
        self.assertTrue(any('poster.jpg' in line and 'Kept' in line for line in self.notes), self.notes)

    def test_a_larger_old_plain_picture_is_not_binned_for_a_smaller_one(self):
        old = png(4000, 6000, b'BIG')
        (self.out / 'poster.jpg').write_bytes(old)
        self.plain_manifest(self.out, artwork=['poster.jpg'], replaced_artwork=['poster.jpg'])
        self.publish('a', art={'poster.jpg': png(1000, 1500, b'small')}, roles=('poster',))
        self.assertEqual((self.out / 'poster.jpg').read_bytes(), old)
        self.assertTrue(any('poster.jpg' in line for line in self.notes), self.notes)

    # A picture swapped in by hand stays; the other copy keeps the old picture until the next lookup, and a missing name is filled
    # from the person's one (D-621).
    def rerun_after_a_hand_swap(self, swapped, other):
        old = png(1000, 1500, b'APP')
        self.publish('a', art={'poster.jpg': old})
        chosen = png(800, 1200, b'CHOICE')
        (self.out / swapped).write_bytes(chosen)
        (self.out / 'folder.jpg').unlink()
        self.trashed.clear()
        for tag in ('b', 'c'):
            self.save_again(tag)
            self.assertEqual((self.out / swapped).read_bytes(), chosen)
            self.assertEqual((self.out / other).read_bytes(), old)
            self.assertEqual((self.out / 'folder.jpg').read_bytes(), chosen)
        self.assertFalse([name for name in self.trashed if name.endswith('.jpg')], self.trashed)

    def test_a_hand_swapped_poster_stays(self):
        self.rerun_after_a_hand_swap(f'{STEM}-poster.jpg', f'{STEM}.jpg')

    def test_a_hand_swapped_video_named_picture_stays(self):
        self.rerun_after_a_hand_swap(f'{STEM}.jpg', f'{STEM}-poster.jpg')

    def test_a_changed_picture_is_not_replaced_without_a_lookup(self):
        self.publish('a')
        (self.out / f'{STEM}-fanart.jpg').write_bytes(b'mine now')
        self.publish('b')
        self.assertEqual((self.out / f'{STEM}-fanart.jpg').read_bytes(), b'mine now')
        self.assertNotIn(f'{STEM}-fanart.jpg', self.manifest()['artwork'])

    def test_a_type_change_without_a_lookup_adds_and_bins_nothing(self):
        self.publish('a', art={'poster.jpg': png(10, 15, b'A')})
        before = self.pictures()
        self.trashed.clear()
        self.publish('b', art={'poster.png': png(20, 30, b'B')})
        self.assertEqual(self.pictures(), before)
        self.assertFalse([name for name in self.trashed if name.endswith(('.jpg', '.png'))], self.trashed)

    def test_an_unreadable_picture_does_not_fail_the_save(self):
        season = self.folder('Show/Season 1')
        series = season.parent / 'season01-poster.jpg'
        series.write_bytes(png(10, 15, b'X'))
        for path in (series, self.out / f'{STEM}-poster.jpg'):
            path.write_bytes(png(10, 15, b'X'))
            path.chmod(0)
            self.addCleanup(path.chmod, 0o644)
        self.publish('a', art={'poster.jpg': png(10, 15, b'Y')}, roles=('poster',))
        record = {'type': 'episode', 'season': 1, 'episode': 1, 'show': 'Show'}
        self.publish('b', 'Show S01E01.mkv', out=season, record=record,
                     art={'poster.jpg': png(16, 9, b'A'), 'season01-poster.jpg': png(10, 15, b'S')})
        self.assertIn('Show S01E01.mkv', self.names(season))

    def test_a_video_named_like_a_fixed_name_still_saves(self):
        self.publish('a', 'Folder.mkv', out=self.folder('one'), art={'poster.jpg': png(10, 15, b'A')})
        season = self.folder('Show/Season 1')
        record = {'type': 'episode', 'season': 1, 'episode': 1, 'show': 'Show'}
        self.publish('b', 'Season01.mkv', out=season, record=record,
                     art={'poster.jpg': png(16, 9, b'A'), 'season01-poster.jpg': png(10, 15, b'S')})
        self.assertIn('Folder.mkv', self.names(self.root / 'one'))
        self.assertIn('Season01.mkv', self.names(season))

    def test_a_different_notes_file_is_kept_and_does_not_number_the_track(self):
        (self.out / 'Film (2020).en.singalong-notes.md').write_bytes(b'earlier notes')
        staged = stage(self.root, 'a', extra=((f'{STEM}.en.sup', b'PG'), (f'{STEM}.en.singalong-notes.md', b'ours')))
        data = json.loads((staged / 'manifest.json').read_text())
        data['subtitle_files'] = [f'{STEM}.en.sup', f'{STEM}.en.singalong-notes.md']
        (staged / 'manifest.json').write_text(json.dumps(data))
        library.publish_flat_package(staged, self.out, NAME, None, note=self.notes.append, trash=self.trash)
        self.assertEqual((self.out / f'{STEM}.en.singalong-notes.md').read_bytes(), b'earlier notes')
        self.assertIn(f'{STEM}.en.sup', self.names())
        self.assertFalse([name for name in self.names() if '.en.2.' in name])
        self.assertTrue(any('singalong-notes.md' in line and 'kept' in line.lower() for line in self.notes), self.notes)


# Season posters (D-616): in a season folder inside a folder named after the show, each player's name, once per season.
class SeasonPosterTests(Folders):
    def setUp(self):
        super().setUp()
        self.series = self.folder('Show (2020)')
        self.season = self.folder('Show (2020)/Season 1')

    def episode(self, tag, number=2, season=1, out=None, poster=b'season', video_named=True, roles=(), show='Show', fail=False):
        out = out or self.season
        media = f'Show S{season:02d}E{number:02d}.mp4'
        record = {'type': 'episode', 'season': season, 'episode': number, 'show': show}
        role = f'season{season:02d}-poster' if season else 'season-specials-poster'
        staged = stage(self.root, tag, media, {'poster.png': png(1920, 1080), role + '.jpg': poster}, record, video_named)
        def place(path):
            if fail:
                raise RuntimeError('boom')
            library.publish_file(path, out / media)
        (out / media).unlink(missing_ok=True)
        library.publish_flat_package(staged, out, media, place, note=self.notes.append, replace_roles=roles, trash=self.trash,
                                     video_named=video_named)
        return json.loads((out / f'Show S{season:02d}E{number:02d}.manifest.json').read_text()) if not fail else None

    def test_every_players_name_once(self):
        manifest = self.episode('a')
        self.assertEqual((self.season / 'Season01.jpg').read_bytes(), b'season')
        self.assertEqual((self.series / 'season01-poster.jpg').read_bytes(), b'season')
        self.assertEqual((self.series / 'Season 1-poster.jpg').read_bytes(), b'season')
        self.assertFalse((self.season / 'season01-poster.jpg').exists())
        self.assertEqual(sorted(manifest['season_artwork']), ['../Season 1-poster.jpg', '../season01-poster.jpg', 'Season01.jpg'])
        self.assertNotIn('Season01.jpg', manifest['artwork'])
        before = sorted(self.series.rglob('*'))
        self.episode('b', number=3)
        added = {path.name for path in sorted(self.series.rglob('*'))} - {path.name for path in before}
        self.assertEqual([name for name in added if 'poster' in name.lower() and 'E03' not in name], [])
        self.assertEqual(self.trashed, [])

    def test_switch_off_writes_only_the_series_folder_name(self):
        self.episode('a', video_named=False)
        self.assertTrue((self.series / 'season01-poster.jpg').is_file())
        self.assertFalse((self.series / 'Season 1-poster.jpg').exists())
        self.assertFalse((self.season / 'Season01.jpg').exists())

    def test_an_unrelated_parent_folder_gets_nothing(self):
        season = self.folder('Television/Season 1')
        self.episode('a', out=season)
        self.assertEqual(sorted(p.name for p in season.parent.iterdir()), ['Season 1'])
        self.assertTrue((season / 'season01-poster.jpg').is_file())
        self.assertFalse((season / 'Season01.jpg').exists())

    def test_an_existing_series_folder_poster_is_never_changed(self):
        (self.series / 'season01-poster.jpg').write_bytes(b'theirs')
        self.episode('a', roles=('season01-poster',), poster=png(3000, 4000))
        self.assertEqual((self.series / 'season01-poster.jpg').read_bytes(), b'theirs')
        self.assertNotIn('../season01-poster.jpg', self.manifest('Show S01E02', self.season)['season_artwork'])
        self.assertTrue(any('show\'s folder' in line and 'season01-poster.jpg' in line for line in self.notes), self.notes)
        self.assertEqual(self.trashed, [])

    def test_a_lookup_may_replace_the_season_folder_poster(self):
        (self.season / 'Season01.jpg').write_bytes(png(10, 10, b'old'))
        self.episode('a', poster=png(100, 100, b'new'))
        self.assertEqual((self.season / 'Season01.jpg').read_bytes(), png(10, 10, b'old'))
        self.episode('b', roles=('season01-poster',), poster=png(100, 100, b'new'))
        self.assertEqual((self.season / 'Season01.jpg').read_bytes(), png(100, 100, b'new'))
        self.assertIn('Season01.jpg', self.trashed)

    def test_a_read_only_series_folder_does_not_fail_the_job(self):
        self.series.chmod(0o555)
        self.addCleanup(self.series.chmod, 0o755)
        self.episode('a')
        self.assertTrue((self.season / 'Show S01E02.mp4').is_file())
        self.assertFalse((self.series / 'season01-poster.jpg').exists())
        self.assertTrue(any('Could not save' in line and 'season01-poster.jpg' in line for line in self.notes), self.notes)
        self.assertEqual(self.manifest('Show S01E02', self.season)['season_artwork'], ['Season01.jpg'])

    def test_an_undo_removes_what_was_added(self):
        with self.assertRaises(RuntimeError):
            self.episode('a', fail=True)
        self.assertEqual(sorted(p.name for p in self.series.rglob('*')), ['Season 1'])

    def test_specials(self):
        specials = self.folder('Show (2020)/Specials')
        self.episode('a', season=0, out=specials)
        self.assertTrue((specials / 'season-specials-poster.jpg').is_file())
        self.assertTrue((self.series / 'season-specials-poster.jpg').is_file())
        self.assertFalse((self.series / 'Specials-poster.jpg').exists())

    def test_a_folder_called_season01_gets_one_copy_of_the_same_name(self):
        season = self.folder('Show (2020)/season01')
        self.episode('a', out=season)
        self.assertEqual(sorted(p.name for p in self.series.iterdir() if p.is_file()), ['season01-poster.jpg'])

    def test_show_names_are_compared_without_punctuation_or_year(self):
        self.assertTrue(library.season_poster_targets(self.season, {'show': 'Show!', 'season': 1}, '.jpg', True)[0][0] == self.series)
        self.assertEqual(len(library.season_poster_targets(self.season, {'show': 'Other', 'season': 1}, '.jpg', True)), 1)


# The real package folder.
@unittest.skipUnless(base.FFMPEG and pf.MAGICK and pf.SWIFTC, 'FFmpeg, ImageMagick and the Swift compiler are needed')
# Reading pictures back, the episode date and the picture-name setting (D-616).
class ReadBackAndSettingTests(Folders):
    # A folder holding the given files; returns the video's path.
    def video(self, name, *files):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        (folder / name).write_bytes(b'video')
        for other, data in files:
            (folder / other).write_bytes(data)
        return folder / name

    def test_a_poster_saved_under_the_poster_name_is_read_again(self):
        source = self.video(NAME, (f'{STEM}-poster.jpg', b'p'))
        self.assertEqual(library.local_artwork(source), {'poster.jpg': b'p'})

    def test_an_episode_picture_saved_as_thumb_is_read_again(self):
        source = self.video('Show S01E02.mp4', ('Show S01E02-thumb.jpg', b't'))
        self.assertEqual(library.local_artwork(source), {'poster.jpg': b't'})

    def test_a_films_thumb_is_not_taken_as_its_poster(self):
        source = self.video(NAME, (f'{STEM}-thumb.jpg', b't'))
        self.assertEqual(library.local_artwork(source), {})

    def test_episode_nfo_has_aired_and_premiered(self):
        data = library.nfo({'type': 'episode', 'title': 'E', 'date': '2020-01-02'}).decode()
        self.assertIn('<aired>2020-01-02</aired>', data)
        self.assertIn('<premiered>2020-01-02</premiered>', data)
        self.assertNotIn('<aired>', library.nfo({'type': 'movie', 'title': 'F', 'date': '2020-01-02'}).decode())

    def test_the_jobs_own_choice_beats_the_setting_which_beats_the_default(self):
        with mock.patch.dict(os.environ, {'MEEDYA_VIDEO_NAMED_PICTURE': '0'}):
            self.assertTrue(library.video_named_choice(True))
            self.assertFalse(library.video_named_choice(None))
        with mock.patch.dict(os.environ, {'MEEDYA_VIDEO_NAMED_PICTURE': '1'}):
            self.assertFalse(library.video_named_choice(False))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(library.video_named_choice(None))


class NfoSwitchTests(Folders):
    def test_the_jobs_own_choice_beats_the_setting_which_beats_the_default(self):
        with mock.patch.dict(os.environ, {'MEEDYA_SAVE_NFO': '0'}):
            self.assertTrue(library.save_nfo_choice(True))
            self.assertFalse(library.save_nfo_choice(None))
        with mock.patch.dict(os.environ, {'MEEDYA_SAVE_NFO': '1'}):
            self.assertFalse(library.save_nfo_choice(False))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertTrue(library.save_nfo_choice(None))


class PackageFolderTests(base.GeneratedFileTests):
    source = base.CoverPackageTests.source

    @classmethod
    def setUpClass(cls):
        pf.helper()

    # A package in its own folder holds the video-named files, and the original subtitles beside the video.
    def test_package_has_video_named_files(self):
        source, _ = self.source(1)
        target = source.parent / 'pkg' / 'The Film.mp4'
        target.parent.mkdir()
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        record = worker.library.from_embedded(target, worker.probe, None)
        record.update(type='movie', title='The Film')
        jpg = pf.make('big.jpg', '1200x800', 'rgb(200,60,20)', folder=self.folder).read_bytes()
        work = target.with_name(target.name + '.subtitles')
        work.mkdir()
        (work / '03.en.sup').write_bytes(b'PGS en')
        (work / 'manifest.json').write_text(json.dumps([{'file': '03.en.sup', 'source_stream_index': 2, 'language': 'en'}]))
        folder = source.parent / 'out'
        worker.library.package(target, folder, record, worker.probe, {'poster.jpg': jpg, 'fanart.jpg': jpg},
                               faststart=worker.layout_step(True), subtitle_sidecars=work)
        names = sorted(path.name for path in folder.iterdir())
        for name in ('The Film-poster.jpg', 'The Film.jpg', 'The Film-fanart.jpg', 'folder.jpg', 'The Film.manifest.json', 'The Film.nfo',
                     'The Film.en.sup', 'The Film.mp4.vsmeta'):
            self.assertIn(name, names)
        for name in ('movie.nfo', 'manifest.json', 'poster.jpg', 'fanart.jpg', 'backdrop.jpg', 'landscape.jpg', 'The Film-backdrop.jpg'):
            self.assertNotIn(name, names)
        listed = json.loads((folder / 'The Film.manifest.json').read_text())['artwork']
        self.assertEqual(sorted(listed), ['The Film-fanart.jpg', 'The Film-poster.jpg', 'The Film.jpg', 'folder.jpg'])


    # With the switch off the package has no .nfo, and publishing it leaves an .nfo already there untouched (D-622).
    def test_switch_off_writes_no_nfo_and_keeps_the_one_there(self):
        source, _ = self.source(1)
        record = worker.library.from_embedded(source, worker.probe, None)
        record.update(type='movie', title='The Film')
        out = source.parent / 'shared'
        out.mkdir()
        (out / 'The Film.nfo').write_bytes(b'mine')
        folder = source.parent / 'staged'
        media = source.parent / 'The Film.mp4'
        shutil.copy(source, media)
        worker.library.package(media, folder, record, worker.probe, None, flat=True, save_nfo=False)
        self.assertNotIn('The Film.nfo', [path.name for path in folder.iterdir()])
        trashed = []
        worker.library.publish_flat_package(folder, out, 'The Film.mp4', trash=lambda path: trashed.append(path.name))
        self.assertEqual((out / 'The Film.nfo').read_bytes(), b'mine')
        self.assertEqual(trashed, [])
        self.assertEqual(json.loads((out / 'The Film.manifest.json').read_text())['nfo_aliases'], [])

if __name__ == '__main__':
    unittest.main()
