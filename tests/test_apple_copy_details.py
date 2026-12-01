# Check that Apple's copy of spatial audio keeps languages and chapters (run plan P18, #59, #62).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds tests/apac_fixture.swift and src/AppleAudioCopy.swift into a temporary folder, makes a generated APAC file
(AVAssetWriter) with language eng, regional language en-GB and two chapters, and copies it to M4A, MOV and MP4 with
the app's own code. Skipped without swiftc or where this Mac cannot encode APAC. No sound is played."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

SWIFTC = shutil.which('swiftc')
ROOT = Path(__file__).resolve().parents[1]


def build(source, binary, library):
    command = [SWIFTC, '-O', *(('-parse-as-library',) if library else ()), str(source), '-o', str(binary)]
    result = subprocess.run(command, capture_output=True, text=True, cwd=binary.parent)
    if result.returncode:
        raise unittest.SkipTest(f'{source.name} did not build: {result.stderr[-300:]}')


@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
class AppleCopyDetailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        # The generator is built from a folder of its own, so that its file is its main program.
        generator = cls.folder / 'generator'
        generator.mkdir()
        shutil.copy(ROOT / 'tests' / 'apac_fixture.swift', generator / 'main.swift')
        build(generator / 'main.swift', generator / 'make', False)
        cls.helper = cls.folder / 'AppleAudioCopy'
        build(ROOT / 'src' / 'AppleAudioCopy.swift', cls.helper, True)
        cls.sources = {}
        for extension in ('mov', 'mp4'):
            path = cls.folder / f'apac.{extension}'
            result = subprocess.run([str(generator / 'make'), str(path)], capture_output=True, text=True)
            if result.returncode or not path.exists() or 'apac' not in str(worker.probe(path)['streams'][0].get(
                    'codec_tag_string')):
                raise unittest.SkipTest(f'This Mac could not make an APAC file: {result.stdout} {result.stderr}')
            cls.sources[extension] = path

    def setUp(self):
        patcher = patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.helper)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, path):
        movie = worker.probe(path)
        audio = [s for s in movie['streams'] if s['codec_type'] == 'audio']
        self.assertEqual([s.get('codec_tag_string') for s in audio], ['apac'], path.name)
        self.assertEqual(worker.user_tags(audio[0]).get('language'), 'eng', path.name)
        self.assertEqual(worker.source_title_languages(path, movie), {audio[0]['index']: 'en-GB'}, path.name)
        self.assertEqual([(round(float(c['start_time']), 2), worker.user_tags(c).get('title'))
                          for c in movie['chapters']], [(0.0, 'One'), (1.0, 'Two')], path.name)

    def test_the_generated_files_have_a_language_and_chapters(self):
        for path in self.sources.values():
            self.check(path)

    def test_the_sound_only_copy_to_m4a_keeps_the_language_and_chapters(self):
        for extension, source in self.sources.items():
            with self.subTest(source=extension):
                output = self.folder / f'sound-{extension}.m4a'
                worker.export_audio(source, output, lambda _: None)
                self.check(output)

    def test_the_whole_copy_to_mov_and_mp4_keeps_the_language_and_chapters(self):
        for extension, source in self.sources.items():
            for destination in ('mov', 'mp4'):
                with self.subTest(source=extension, output=destination):
                    output = self.folder / f'whole-{extension}.{destination}'
                    worker.copy_spatial_movie(source, output, lambda _: None)
                    self.check(output)

    def test_a_missing_language_or_chapter_is_named(self):
        source = self.sources['mov']
        before = worker.probe(source)
        bare = worker.probe(self.sources['mp4'])
        bare['chapters'] = []
        self.assertEqual(worker.apple_copy_losses(source, before, source, before), [])
        self.assertEqual(worker.apple_copy_losses(source, before, source, bare), ['the chapters'])


if __name__ == '__main__':
    unittest.main()
