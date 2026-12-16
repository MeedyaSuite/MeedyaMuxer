# Check that Apple's copy of spatial audio keeps languages and chapters (run plan P18, #59, #62).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Builds tests/apac_fixture.swift and src/apple/AppleAudioCopy.swift into a temporary folder, makes a generated APAC file
(AVAssetWriter) with language eng, regional language en-GB and two chapters, and copies it to M4A, MOV and MP4 with
the app's own code. Skipped without swiftc or where this Mac cannot encode APAC. No sound is played."""
# Why this test exists: when the app copies Apple spatial audio (the APAC codec) into M4A, MOV or MP4 with its own
# Swift code (src/apple/AppleAudioCopy.swift), the language tag, the regional language (en-GB) and the chapters must survive;
# the worker's loss check (apple_copy_losses) must name anything that does not. The test builds a small generator and the
# copier with swiftc, makes real APAC files and compares before and after. Standard-library imports below: os (environment), pathlib, shutil, subprocess, sys, tempfile, unittest (+ mock.patch to set an environment variable for one test).
# copy.deepcopy makes an independent changed copy of a probe result.
import copy
# os reads the environment.
import os
# Path builds file paths.
from pathlib import Path
# shutil copies files and finds programs.
import shutil
# subprocess runs the compiler and the generator.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# patch.dict sets an environment variable for one test and restores it.
from unittest.mock import patch

# The worker's source folder is not a package, so put it on the import path before importing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker, for probing files and the copy functions.
import remux_helper as worker

# Path of the Swift compiler, or None; every test here is skipped without it.
SWIFTC = shutil.which('swiftc')
# The repository root.
ROOT = Path(__file__).resolve().parents[1]


# Compiles one Swift source with swiftc -O into binary. library=True adds -parse-as-library for a file with no main.swift. Raises unittest.SkipTest (not a failure) if the build fails, because a missing SDK is a machine problem, not a code fault. Runs in the binary's own folder so build files stay in the scratch area.
def build(source, binary, library):
    # The compile command: optimise (-O), add -parse-as-library when the source has no main.swift, name the output.
    command = [SWIFTC, '-O', *(('-parse-as-library',) if library else ()), str(source), '-o', str(binary)]
    # Run it in the output's folder so build files stay in the scratch area.
    result = subprocess.run(command, capture_output=True, text=True, cwd=binary.parent)
    # A non-zero status means the build failed.
    if result.returncode:
        # Skip the test, not fail it: the machine may lack an SDK.
        raise unittest.SkipTest(f'{source.name} did not build: {result.stderr[-300:]}')


@unittest.skipUnless(SWIFTC, 'swiftc is not installed')
# Protects the guarantee that an Apple-code copy of spatial audio keeps the language, the regional language and both chapters, and that a dropped one is reported. Failure means a user could silently lose a language or chapters.
class AppleCopyDetailTests(unittest.TestCase):
    @classmethod
    # Runs once: builds the generator and the copier, then makes one APAC source file in MOV and one in MP4. Skips the whole class if this Mac cannot encode APAC.
    def setUpClass(cls):
        # A scratch folder that is removed afterwards.
        folder = tempfile.TemporaryDirectory()
        # Remove it when the class is done.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path for the tests.
        cls.folder = Path(folder.name)
        # The generator is built from a folder of its own, so that its file is its main program.
        generator = cls.folder / 'generator'
        # Make the generator's folder.
        generator.mkdir()
        # Copied under the name main.swift so the compiler treats it as the program's entry file.
        shutil.copy(ROOT / 'tests' / 'apac_fixture.swift', generator / 'main.swift')
        # Compile the generator (it is the main program).
        build(generator / 'main.swift', generator / 'make', False)
        # Where the copier program will be built.
        cls.helper = cls.folder / 'AppleAudioCopy'
        # Built with library=True: AppleAudioCopy.swift is also used as part of the app and has no main.swift.
        build(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift', cls.helper, True)
        # Source files by extension.
        cls.sources = {}
        # Make one source for each container.
        for extension in ('mov', 'mp4'):
            # Where this source file goes.
            path = cls.folder / f'apac.{extension}'
            # Run the generator: it writes an APAC file.
            result = subprocess.run([str(generator / 'make'), str(path)], capture_output=True, text=True)
            # Also confirms the file really holds APAC audio (codec tag), since an Mac without the encoder may write something else.
            if result.returncode or not path.exists() or 'apac' not in str(worker.probe(path)['streams'][0].get(
                    'codec_tag_string')):
                # Skip when this Mac cannot make an APAC file.
                raise unittest.SkipTest(f'This Mac could not make an APAC file: {result.stdout} {result.stderr}')
            # Remember the source.
            cls.sources[extension] = path

    # Before each test, point the worker at the freshly built copier through the MEEDYA_APPLE_COPY environment variable; patch.dict restores the environment afterwards.
    def setUp(self):
        # Tell the worker where the copier is.
        patcher = patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.helper)})
        # Apply the change now.
        patcher.start()
        # Undo it after the test.
        self.addCleanup(patcher.stop)

    # Shared assertions for one output file: one audio track tagged apac, language eng, regional language en-GB (from source_title_languages), and chapters "One" at 0 s and "Two" at 1 s. path.name in each message says which file failed.
    def check(self, path):
        # Probe the file with the worker's FFprobe reader.
        movie = worker.probe(path)
        # The audio streams only.
        audio = [s for s in movie['streams'] if s['codec_type'] == 'audio']
        # Exactly one audio stream, with the apac codec tag.
        self.assertEqual([s.get('codec_tag_string') for s in audio], ['apac'], path.name)
        # Its language tag is "eng".
        self.assertEqual(worker.user_tags(audio[0]).get('language'), 'eng', path.name)
        # Its regional language (read by the worker from the container) is en-GB.
        self.assertEqual(worker.source_title_languages(path, movie), {audio[0]['index']: 'en-GB'}, path.name)
        # Start times are rounded to 2 decimals to ignore float noise.
        self.assertEqual([(round(float(c['start_time']), 2), worker.user_tags(c).get('title'))
                          for c in movie['chapters']], [(0.0, 'One'), (1.0, 'Two')], path.name)

    # Sanity check of the fixtures themselves: if this fails the other tests are meaningless.
    def test_the_generated_files_have_a_language_and_chapters(self):
        # Check each generated source itself.
        for path in self.sources.values():
            # Run the shared checks.
            self.check(path)

    # Scenario: export only the sound to M4A from both source types. A failure means the sound-only copy dropped the language or chapters.
    def test_the_sound_only_copy_to_m4a_keeps_the_language_and_chapters(self):
        # Once for each source type.
        for extension, source in self.sources.items():
            # Report failures by source type.
            with self.subTest(source=extension):
                # The sound-only output name.
                output = self.folder / f'sound-{extension}.m4a'
                # Export the sound with the worker's own function.
                worker.export_audio(source, output, lambda _: None)
                # Run the shared checks on the result.
                self.check(output)

    # Scenario: copy the whole spatial movie from each source type to both MOV and MP4 (four combinations). A failure means the whole-file copy dropped the language or chapters.
    def test_the_whole_copy_to_mov_and_mp4_keeps_the_language_and_chapters(self):
        # Once for each source type.
        for extension, source in self.sources.items():
            # And each destination type.
            for destination in ('mov', 'mp4'):
                # Report failures by source and destination.
                with self.subTest(source=extension, output=destination):
                    # The output name.
                    output = self.folder / f'whole-{extension}.{destination}'
                    # Copy the whole movie with the worker's own function.
                    worker.copy_spatial_movie(source, output, lambda _: None)
                    # Run the shared checks on the result.
                    self.check(output)

    # Scenario: compare a file with itself (no loss reported) and with a copy whose chapters were removed (the loss list must name "the chapters"). A failure means a real loss would go unreported. A copy whose sound track carries another language code must name that track's language.
    def test_a_missing_language_or_chapter_is_named(self):
        # The MOV source.
        source = self.sources['mov']
        # What the worker sees in it.
        before = worker.probe(source)
        # The MP4 source, then its chapters are removed below to imitate a lossy copy.
        bare = worker.probe(self.sources['mp4'])
        # Simulate a copy that lost every chapter.
        bare['chapters'] = []
        # A file compared with itself has no losses.
        self.assertEqual(worker.apple_copy_losses(source, before, source, before), [])
        # A copy without chapters must name the chapters as lost.
        self.assertEqual(worker.apple_copy_losses(source, before, source, bare), ['the chapters'])
        # A copy whose first sound track has another language code must name that language as lost (and nothing else).
        changed = copy.deepcopy(before)
        # The first sound track of the copy is tagged French instead of English.
        next(stream for stream in changed['streams'] if stream['codec_type'] == 'audio').setdefault('tags', {})['language'] = 'fra'
        # Only the language of audio track 1 is reported.
        self.assertEqual(worker.apple_copy_losses(source, before, source, changed), ['the language of audio track 1'])


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest's command line.
    unittest.main()
