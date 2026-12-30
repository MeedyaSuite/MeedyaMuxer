# D-554: original subtitle files are saved beside the video as <video name>.<language>.<ending>; drafts and review files are never published.
# Run with: PYTHONPATH=src/engine:tests python3 -m unittest test_subtitle_files
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: no network, no real disc, no real drive."""
# JSON for the working manifest.
import json
from unittest import mock
# Path handles file locations.
from pathlib import Path
# shutil removes scratch folders.
import shutil
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The code under test.
import subtitle_files
# The library (publish_file never replaces a file).
import library_metadata as library


# Builds a working folder like the one a job makes: originals, drafts, review files and a manifest.
def working_folder(root, tracks):
    # The folder.
    folder = root / 'Film.mp4.subtitles'
    # Make it.
    folder.mkdir()
    # One manifest entry per track.
    manifest = []
    # Each (stream index, language, kind).
    for index, language, kind in tracks:
        # The numbered base name, as the exporter writes it.
        base = f'{index + 1:02d}.{language}'
        # The entry.
        entry = {'file': base + ('.mks' if kind == 'dvd' else '.sup'), 'source_stream_index': index, 'language': language,
                 'codec': 'dvd_subtitle' if kind == 'dvd' else 'hdmv_pgs_subtitle', 'disposition': {}}
        # The original.
        (folder / entry['file']).write_bytes(b'ORIGINAL ' + base.encode())
        # A DVD track also has the VobSub pair.
        if kind == 'dvd':
            # The two files.
            (folder / (base + '.idx')).write_bytes(b'idx ' + base.encode())
            (folder / (base + '.sub')).write_bytes(b'sub ' + base.encode())
            # Named in the entry.
            entry.update(vobsub_idx=base + '.idx', vobsub_sub=base + '.sub')
        # Working files: drafts and review.
        for ending in ('.ocr-draft.srt', '.ocr-draft.ttml', '.ocr-review.json'):
            (folder / (base + ending)).write_bytes(b'work')
        # The entry is listed.
        manifest.append(entry)
    # The working manifest.
    (folder / 'manifest.json').write_text(json.dumps(manifest))
    # Its path.
    return folder


# Tests of the names and of publishing.
class SubtitleFileTests(unittest.TestCase):
    # A scratch folder for each test.
    def setUp(self):
        # Make it.
        self.root = Path(tempfile.mkdtemp())
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # Where the film goes.
        self.out = self.root / 'out'
        # Make it.
        self.out.mkdir()

    # The owner's real case: English and Latin American Spanish PGS tracks.
    def test_two_pgs_tracks_are_named_beside_the_video(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs'), (3, 'es-419', 'pgs')])
        placed = subtitle_files.publish(folder, self.out / 'Film.mp4', library.publish_file)
        self.assertEqual(sorted(path.name for path in placed), ['Film.en.sup', 'Film.es-419.sup'])
        # Nothing else is beside the video: no folder, no drafts, no review files, no manifest.
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['Film.en.sup', 'Film.es-419.sup'])
        # The bytes are the original's.
        self.assertEqual((self.out / 'Film.en.sup').read_bytes(), b'ORIGINAL 03.en')

    # A VobSub pair keeps one stem, and the Matroska copy stays too.
    def test_vobsub_pair_shares_one_stem(self):
        folder = working_folder(self.root, [(0, 'fr', 'dvd')])
        names = [final for _, final in subtitle_files.plan(folder, 'Film.mp4')]
        self.assertEqual(names, ['Film.fr.mks', 'Film.fr.idx', 'Film.fr.sub'])

    # Two tracks of one language get a number; the pair of the second shares it.
    def test_same_language_gets_a_number(self):
        folder = working_folder(self.root, [(0, 'en', 'dvd'), (1, 'en', 'dvd')])
        names = [final for _, final in subtitle_files.plan(folder, 'Film.mp4')]
        self.assertEqual(names, ['Film.en.mks', 'Film.en.idx', 'Film.en.sub', 'Film.en.2.mks', 'Film.en.2.idx', 'Film.en.2.sub'])

    # A name that is taken is never replaced, and nothing is placed.
    def test_taken_name_refuses_and_places_nothing(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs'), (3, 'es-419', 'pgs')])
        (self.out / 'Film.es-419.sup').write_bytes(b'someone elses')
        with self.assertRaises(RuntimeError):
            subtitle_files.publish(folder, self.out / 'Film.mp4', library.publish_file)
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['Film.es-419.sup'])
        self.assertEqual((self.out / 'Film.es-419.sup').read_bytes(), b'someone elses')

    # A failure part-way removes what was placed.
    def test_failure_removes_placed_files(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs'), (3, 'es-419', 'pgs')])
        calls = []
        # Fails on the second file.
        def publisher(staged, target):
            calls.append(target.name)
            if len(calls) == 2:
                raise OSError('disk full')
            library.publish_file(staged, target)
        with self.assertRaises(OSError):
            subtitle_files.publish(folder, self.out / 'Film.mp4', publisher)
        self.assertEqual(list(self.out.iterdir()), [])

    # Without a readable manifest the numbered files themselves are used.
    def test_no_manifest_falls_back_to_the_file_names(self):
        folder = working_folder(self.root, [(0, 'de', 'pgs')])
        (folder / 'manifest.json').unlink()
        names = [final for _, final in subtitle_files.plan(folder, 'Film.mp4')]
        self.assertEqual(names, ['Film.de.sup'])

    # The same film saved under two endings shares one subtitle file: the same bytes are not a clash, different bytes are.
    def test_same_bytes_are_not_a_clash(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs')])
        subtitle_files.publish(folder, self.out / 'Film.mp4', library.publish_file)
        # Saving the same film as MOV: the same file is already there.
        placed = subtitle_files.publish(folder, self.out / 'Film.mov', library.publish_file)
        self.assertEqual(placed, [])
        self.assertEqual(sorted(path.name for path in self.out.iterdir()), ['Film.en.sup'])
        # Different bytes under that name stop it.
        (self.out / 'Film.en.sup').unlink()
        (self.out / 'Film.en.sup').write_bytes(b'different')
        with self.assertRaises(RuntimeError):
            subtitle_files.publish(folder, self.out / 'Film.mov', library.publish_file)

    # Every sing-along file is saved beside the film under the film's name and its language (#768). The notes end in ".md", because Kodi and
    # Infuse treat a ".txt" named after the video as a subtitle. A second track of the same language is numbered.
    def test_every_sing_along_file_gets_its_final_name(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs'), (3, 'en', 'pgs')])
        manifest = json.loads((folder / 'manifest.json').read_text())
        endings = ('.singalong.ass', '.singalong.vtt', '.singalong.ttml', '.singalong.srt', '.singalong.json', '.singalong-notes.txt')
        for entry in manifest:
            stem = entry['file'][:-4]
            entry['singalong_files'] = [stem + ending for ending in endings]
            for name in entry['singalong_files']:
                (folder / name).write_bytes(name.encode())
        (folder / 'manifest.json').write_text(json.dumps(manifest))
        finals = [final for _, final in subtitle_files.plan(folder, 'Film.mp4')]
        for number in ('', '.2'):
            for ending in ('.singalong.ass', '.singalong.vtt', '.singalong.ttml', '.singalong.srt', '.singalong.json', '.singalong-notes.md'):
                self.assertIn(f'Film.en{number}{ending}', finals)
        self.assertNotIn('Film.en.singalong-notes.txt', finals)

    # A different notes file never blocks the save: it is kept, ours is skipped, and the caller is told (D-619).
    def test_a_different_notes_file_never_blocks(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs')])
        (folder / '03.en.singalong-notes.txt').write_bytes(b'ours')
        manifest = json.loads((folder / 'manifest.json').read_text())
        manifest[0]['singalong_files'] = ['03.en.singalong-notes.txt']
        (folder / 'manifest.json').write_text(json.dumps(manifest))
        (self.out / 'Film.en.singalong-notes.md').write_bytes(b'earlier')
        said = []
        with mock.patch.object(subtitle_files, 'say', said.append):
            subtitle_files.publish(folder, self.out / 'Film.mp4', library.publish_file)
        self.assertEqual((self.out / 'Film.en.singalong-notes.md').read_bytes(), b'earlier')
        self.assertTrue((self.out / 'Film.en.sup').is_file())
        self.assertTrue(any('Film.en.singalong-notes.md' in line for line in said), said)
        self.assertEqual(subtitle_files.taken(subtitle_files.plan(folder, 'Film.mp4'), self.out), [])

    # A name the working folder did not make (a path, a hidden name, another kind, a link) is never published.
    def test_odd_sing_along_names_are_ignored(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs')])
        (folder / '03.en.singalong.exe').write_bytes(b'x')
        (folder / '.hidden.singalong.ass').write_bytes(b'x')
        (folder / 'link.singalong.ass').symlink_to(folder / '03.en.sup')
        manifest = json.loads((folder / 'manifest.json').read_text())
        manifest[0]['singalong_files'] = ['03.en.singalong.exe', '.hidden.singalong.ass', 'link.singalong.ass', '../03.en.sup', 7]
        (folder / 'manifest.json').write_text(json.dumps(manifest))
        self.assertEqual([final for _, final in subtitle_files.plan(folder, 'Film.mp4')], ['Film.en.sup'])

    # The list of entries can be given instead of read from the folder (the early name check of a job without a package).
    def test_plan_takes_entries_given_by_the_caller(self):
        folder = working_folder(self.root, [(2, 'en', 'pgs')])
        (folder / '03.en.singalong.ass').write_bytes(b'x')
        entries = [{'file': '03.en.sup', 'singalong_files': ['03.en.singalong.ass']}]
        self.assertIn('Film.en.singalong.ass', [final for _, final in subtitle_files.plan(folder, 'Film.mp4', entries=entries)])

    # A sing-along file beside the video counts; a person's own ordinary text subtitle does not.
    def test_exists_beside_counts_sing_along_files_only_with_the_marker(self):
        (self.out / 'Film.en.srt').write_bytes(b'x')
        (self.out / 'Film.en.json').write_bytes(b'x')
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        (self.out / 'Film.en.singalong.ass').write_bytes(b'x')
        self.assertTrue(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        (self.out / 'Film.en.singalong.ass').unlink()
        (self.out / 'Film.en.2.singalong-notes.md').write_bytes(b'x')
        # Notes alone never stop a job (D-619).
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Film.mp4'))

    # The quick check a disc save makes before its long work.
    def test_exists_beside(self):
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        (self.out / 'Film.en.2.sup').write_bytes(b'x')
        self.assertTrue(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Other.mp4'))


if __name__ == '__main__':
    unittest.main()
