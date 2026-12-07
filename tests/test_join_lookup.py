# Checks that a join can be looked up in the catalogs and tagged inside the joined file only (D-218).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small real MKV and MP4 files made with FFmpeg; the catalog lookup itself is replaced (its rules are tested in
test_catalog_auto.py), so there is no network and no dialog. HOME and TMPDIR must be scratch folders."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'


def make(folder, name):
    path = Path(folder, name)
    done = subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=128x96:rate=10:duration=1',
                           '-f', 'lavfi', '-i', 'sine=duration=1', '-c:v', 'libx264', '-c:a', 'aac', '-shortest',
                           str(path)], capture_output=True, text=True)
    if done.returncode:
        raise unittest.SkipTest('FFmpeg could not make a test clip: ' + done.stderr[:200])
    return path


def found(record, kind='episode'):
    def lookup(record_, source, hint, destination, batch):
        record_.update(show='Example Show', season=1, episode=2, title='Pilot', type='episode')
        record_.setdefault('ids', {})['tmdb'] = '5100'
        return 'applied'
    return lookup


@unittest.skipUnless(Path(FFMPEG).exists(), 'FFmpeg is needed')
class JoinLookupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.runs = 0
        self.lines = []
        patcher = patch.object(worker, 'progress', self.lines.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tag(self, extension, lookup):
        if extension == '.mkv' and not shutil.which('mkvpropedit') and not Path('/opt/homebrew/bin/mkvpropedit').exists():
            self.skipTest('MKVToolNix is needed')
        self.runs += 1
        work = self.folder / f'run{self.runs}'
        work.mkdir()
        self.scratch = work / 'scratch'
        self.scratch.mkdir()
        joined = make(work, 'joined' + extension)
        clip = self.folder / 'Example Show S01E02.mkv'
        clip.touch()
        before = joined.read_bytes()
        with patch.object(worker, 'lookup_for_job', side_effect=lookup):
            result = worker.tag_joined_file(joined, clip, self.folder / 'out' / ('Joined' + extension), self.scratch,
                                            extension)
        return joined, result, before

    def read_title(self, path):
        info = worker.probe(path)
        return {key.lower(): value for key, value in info['format'].get('tags', {}).items()}.get('title')

    def test_tags_are_written_into_the_joined_file_only_and_the_media_is_unchanged(self):
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                joined, result, before = self.tag(extension, found(None))
                self.assertNotEqual(result, joined, self.lines)
                self.assertEqual(result.name, joined.name)
                self.assertEqual(self.read_title(result), 'Pilot')
                self.assertEqual(joined.read_bytes(), before)          # the checked, untagged file is left as it was
                self.assertEqual(sorted(path.name for path in result.parent.iterdir()), [joined.name])  # no sidecars
                original, tagged = worker.probe(joined), worker.probe(result)
                for kind in ('video', 'audio'):
                    pick = lambda movie: [(s['codec_name'], s.get('nb_read_frames') or s.get('duration_ts'))  # noqa: E731
                                          for s in movie['streams'] if s['codec_type'] == kind]
                    self.assertEqual(pick(original), pick(tagged))
                if extension == '.mkv':
                    hashes = worker.matroska_package_tools()[2]
                    self.assertEqual(hashes(joined), hashes(result))
                self.assertTrue(any('Wrote the catalog tags' in line for line in self.lines))

    def test_a_lookup_that_adds_nothing_publishes_the_file_as_it_is(self):
        joined, result, _ = self.tag('.mkv', lambda *args: 'skipped')
        self.assertEqual(result, joined)

    def test_a_failing_lookup_or_writer_never_fails_the_join(self):
        def broken(*args):
            raise ValueError('network down')
        joined, result, _ = self.tag('.mkv', broken)
        self.assertEqual(result, joined)
        self.assertTrue(any('published without them' in line for line in self.lines))
        with patch.object(worker.library, 'package', side_effect=ValueError('verification failed')):
            joined, result, _ = self.tag('.mp4', found(None))
        self.assertEqual(result, joined)

    def test_a_stop_is_not_swallowed(self):
        def stopped(*args):
            raise worker.job_control.Cancelled()
        with self.assertRaises(worker.job_control.Cancelled):
            self.tag('.mkv', stopped)


class WiredIn(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]

    def test_a_join_looks_up_only_when_the_job_asks_and_is_not_a_nested_one(self):
        source = (self.ROOT / 'src' / 'remux_helper.py').read_text()
        self.assertIn("if job.get('lookup') is True and not nested:", source)

    def test_the_keychain_is_read_for_a_join_only_when_lookup_is_on(self):
        app = (self.ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text()
        need = app[app.index('private enum CatalogNeed'):app.index('Free space where the joined file')]
        self.assertIn('case "--join":', need)
        self.assertIn('job["lookup"] as? Bool == true', need)
        self.assertIn('"lookup": JoinLookup.isOn(in: UserDefaults.standard)', app)


if __name__ == '__main__':
    unittest.main()
