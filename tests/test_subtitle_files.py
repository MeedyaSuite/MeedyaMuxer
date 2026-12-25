# D-554: original subtitle files are saved beside the video as <video name>.<language>.<ending>; drafts and review files are never published.
# Run with: PYTHONPATH=src/engine:tests python3 -m unittest test_subtitle_files
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: no network, no real disc, no real drive."""
# JSON for the working manifest.
import json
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

    # The quick check a disc save makes before its long work.
    def test_exists_beside(self):
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        (self.out / 'Film.en.2.sup').write_bytes(b'x')
        self.assertTrue(subtitle_files.exists_beside(self.out / 'Film.mp4'))
        self.assertFalse(subtitle_files.exists_beside(self.out / 'Other.mp4'))


if __name__ == '__main__':
    unittest.main()
