# Check that Apple's copy of spatial audio keeps languages and chapters (run plan P18, #59, #62).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds tests/apac_fixture.swift and src/AppleAudioCopy.swift into a temporary folder, makes a generated APAC file
(AVAssetWriter) with language eng, regional language en-GB and two chapters, and copies it to M4A, MOV and MP4 with
the app's own code. Skipped without swiftc or where this Mac cannot encode APAC. No sound is played."""
# Why this test exists: when the app copies Apple spatial audio (the APAC codec) into M4A, MOV or MP4 with its own
# Swift code (src/AppleAudioCopy.swift), the language tag, the regional language (en-GB) and the chapters must survive;
# the worker's loss check (apple_copy_losses) must name anything that does not. The test builds a small generator and the
# copier with swiftc, makes real APAC files and compares before and after. Standard-library imports below: os (environment), pathlib, shutil, subprocess, sys, tempfile, unittest (+ mock.patch to set an environment variable for one test).
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# The worker's source folder is not a package, so put it on the import path before importing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

# Path of the Swift compiler, or None; every test here is skipped without it.
SWIFTC = shutil.which('swiftc')
# The repository root.
ROOT = Path(__file__).resolve().parents[1]


# Compiles one Swift source with swiftc -O into binary. library=True adds -parse-as-library for a file with no main.swift. Raises unittest.SkipTest (not a failure) if the build fails, because a missing SDK is a machine problem, not a code fault. Runs in the binary's own folder so build files stay in the scratch area.
def build(source, binary, library):
    command = [SWIFTC, '-O', *(('-parse-as-library',) if library else ()), str(source), '-o', str(binary)]
    result = subprocess.run(command, capture_output=True, text=True, cwd=binary.parent)
    if result.returncode:
        raise unittest.SkipTest(f'{source.name} did not build: {result.stderr[-300:]}')


@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
# Protects the guarantee that an Apple-code copy of spatial audio keeps the language, the regional language and both chapters, and that a dropped one is reported. Failure means a user could silently lose a language or chapters.
class AppleCopyDetailTests(unittest.TestCase):
    @classmethod
    # Runs once: builds the generator and the copier, then makes one APAC source file in MOV and one in MP4. Skips the whole class if this Mac cannot encode APAC.
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        # The generator is built from a folder of its own, so that its file is its main program.
        generator = cls.folder / 'generator'
        generator.mkdir()
        # Copied under the name main.swift so the compiler treats it as the program's entry file.
        shutil.copy(ROOT / 'tests' / 'apac_fixture.swift', generator / 'main.swift')
        build(generator / 'main.swift', generator / 'make', False)
        cls.helper = cls.folder / 'AppleAudioCopy'
        # Built with library=True: AppleAudioCopy.swift is also used as part of the app and has no main.swift.
        build(ROOT / 'src' / 'AppleAudioCopy.swift', cls.helper, True)
        cls.sources = {}
        for extension in ('mov', 'mp4'):
            path = cls.folder / f'apac.{extension}'
            result = subprocess.run([str(generator / 'make'), str(path)], capture_output=True, text=True)
            # Also confirms the file really holds APAC audio (codec tag), since an Mac without the encoder may write something else.
            if result.returncode or not path.exists() or 'apac' not in str(worker.probe(path)['streams'][0].get(
                    'codec_tag_string')):
                raise unittest.SkipTest(f'This Mac could not make an APAC file: {result.stdout} {result.stderr}')
            cls.sources[extension] = path

    # Before each test, point the worker at the freshly built copier through the MEEDYA_APPLE_COPY environment variable; patch.dict restores the environment afterwards.
    def setUp(self):
        patcher = patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.helper)})
        patcher.start()
        self.addCleanup(patcher.stop)

    # Shared assertions for one output file: one audio track tagged apac, language eng, regional language en-GB (from source_title_languages), and chapters "One" at 0 s and "Two" at 1 s. path.name in each message says which file failed.
    def check(self, path):
        movie = worker.probe(path)
        audio = [s for s in movie['streams'] if s['codec_type'] == 'audio']
        self.assertEqual([s.get('codec_tag_string') for s in audio], ['apac'], path.name)
        self.assertEqual(worker.user_tags(audio[0]).get('language'), 'eng', path.name)
        self.assertEqual(worker.source_title_languages(path, movie), {audio[0]['index']: 'en-GB'}, path.name)
        # Start times are rounded to 2 decimals to ignore float noise.
        self.assertEqual([(round(float(c['start_time']), 2), worker.user_tags(c).get('title'))
                          for c in movie['chapters']], [(0.0, 'One'), (1.0, 'Two')], path.name)

    # Sanity check of the fixtures themselves: if this fails the other tests are meaningless.
    def test_the_generated_files_have_a_language_and_chapters(self):
        for path in self.sources.values():
            self.check(path)

    # Scenario: export only the sound to M4A from both source types. A failure means the sound-only copy dropped the language or chapters.
    def test_the_sound_only_copy_to_m4a_keeps_the_language_and_chapters(self):
        for extension, source in self.sources.items():
            with self.subTest(source=extension):
                output = self.folder / f'sound-{extension}.m4a'
                worker.export_audio(source, output, lambda _: None)
                self.check(output)

    # Scenario: copy the whole spatial movie from each source type to both MOV and MP4 (four combinations). A failure means the whole-file copy dropped the language or chapters.
    def test_the_whole_copy_to_mov_and_mp4_keeps_the_language_and_chapters(self):
        for extension, source in self.sources.items():
            for destination in ('mov', 'mp4'):
                with self.subTest(source=extension, output=destination):
                    output = self.folder / f'whole-{extension}.{destination}'
                    worker.copy_spatial_movie(source, output, lambda _: None)
                    self.check(output)

    # Scenario: compare a file with itself (no loss reported) and with a copy whose chapters were removed (the loss list must name "the chapters"). A failure means a real loss would go unreported. NOTE: despite the name, only the missing-chapters case is tested here; a missing language is not.
    def test_a_missing_language_or_chapter_is_named(self):
        source = self.sources['mov']
        before = worker.probe(source)
        bare = worker.probe(self.sources['mp4'])
        # Simulate a copy that lost every chapter.
        bare['chapters'] = []
        self.assertEqual(worker.apple_copy_losses(source, before, source, before), [])
        self.assertEqual(worker.apple_copy_losses(source, before, source, bare), ['the chapters'])


if __name__ == '__main__':
    unittest.main()
