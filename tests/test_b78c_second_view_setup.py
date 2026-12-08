# Tests for classifying an MKV's second eye and refusing it into MP4 and MOV (issue #480, build 78 package C).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Proves that the program can tell, from an MKV's first seconds, whether it holds one eye only, both eyes' pictures without the
settings needed to show the second eye, or both with them; that the Queue says so; and that saving such an MKV as MP4 or MOV is
refused with the exact reason and leaves no file. Data: hand-made bytes for the classifier; real generated clips for the rest (a
genuine MV-HEVC clip from tests/mv_hevc_fixture.swift, skipped when this Mac cannot make one; copied to MKV by FFmpeg and by
mkvmerge). No real film is read."""
# Why this test exists: FFmpeg 9.1 and mkvmerge 104 cannot keep an MV-HEVC second eye, and saving their MKVs as MP4 or MOV gave a
# file that looks 3D to every checker but shows the left eye to both eyes on macOS (#480).
# Standard library: shutil (find tools), subprocess (run tools), sys (import path), tempfile (scratch folder), unittest, pathlib, mock.
import shutil
# subprocess runs FFmpeg and mkvmerge.
import subprocess
# sys changes the import path.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the framework.
import unittest
# Path builds file paths.
from pathlib import Path
# patch replaces a function for one test.
from unittest.mock import patch

# The tests folder holds the fixtures module; make it importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import two_view_fixtures as fixtures  # noqa: E402
# The worker and the classifier come from the source folder (put on the path by the fixtures).
import remux_helper as worker  # noqa: E402
import video_preservation as preservation  # noqa: E402

# Paths of the tools, or None.
FFMPEG, FFPROBE, MKVMERGE = shutil.which('ffmpeg'), shutil.which('ffprobe'), shutil.which('mkvmerge')
# The exact reasons the save route must give.
NO_SETUP = ("This MKV holds both eyes' pictures but not the settings needed to show the second eye; the program that made it left "
            'them out and they cannot be rebuilt without guessing. An MP4 or MOV made from it would show the left eye to both eyes. '
            'Make the MP4 or MOV from the original 3D MP4 or MOV instead. Nothing was saved.')


# One length-prefixed unit as an MKV stores it (four-byte length), with the header bytes for the given type and layer.
def unit(kind, layer, size=4):
    # Two header bytes then a payload byte.
    body = bytes([(kind << 1) | (layer >> 5), ((layer & 31) << 3) | 1]) + b'\x55'
    # Length then body.
    return len(body).to_bytes(size, 'big') + body


# An hvcC record with the given arrays: a list of (type, [(layer, kind)...]) pairs holding units of the stated layer.
def hvcc(arrays):
    # 22-byte fixed part: version 1, length size field 3 (four bytes) at byte 21, then the array count.
    head = bytearray(22)
    # Version.
    head[0] = 1
    # Length size minus one in the low two bits.
    head[21] = 3
    # Array count.
    out = bytes(head) + bytes([len(arrays)])
    # Each array.
    for kind, units in arrays:
        # Type byte and unit count.
        out += bytes([0x80 | kind]) + len(units).to_bytes(2, 'big')
        # Each unit.
        for layer, unit_kind in units:
            # Its header and one payload byte.
            body = bytes([(unit_kind << 1) | (layer >> 5), ((layer & 31) << 3) | 1]) + b'\x55'
            # Length then body.
            out += len(body).to_bytes(2, 'big') + body
    # Done.
    return out


# Tests of the classifier on made-up bytes.
class ClassifierTests(unittest.TestCase):
    # The base setup: a layer-0 VPS, SPS and PPS only.
    BASE = hvcc([(32, [(0, 32)]), (33, [(0, 33)]), (34, [(0, 34)])])

    # Scenario: only layer-0 pictures. Failure means one eye is called two.
    def test_one_view(self):
        # Pictures of layer 0 and a layer-0 SEI.
        samples = unit(19, 0) + unit(39, 0) + unit(1, 0)
        # One view.
        self.assertEqual(preservation.classify_second_view(self.BASE, samples, 4), 'one-view')

    # Scenario: a layer-1 picture but no layer-1 SPS or PPS anywhere. Failure means an undecodable second eye is called usable.
    def test_second_view_without_setup(self):
        # Pictures in both layers.
        samples = unit(19, 0) + unit(19, 1) + unit(1, 0) + unit(1, 1)
        # No setup.
        self.assertEqual(preservation.classify_second_view(self.BASE, samples, 4), 'second-view-without-setup')

    # Scenario: layer-1 SPS and PPS in the setup data (hvcC arrays). Failure means a usable second eye is refused as lacking setup.
    def test_setup_in_the_configuration(self):
        # The base setup with layer-1 SPS and PPS added.
        setup = hvcc([(32, [(0, 32)]), (33, [(0, 33), (1, 33)]), (34, [(0, 34), (1, 34)])])
        # Pictures in both layers.
        samples = unit(19, 0) + unit(19, 1)
        # Setup found.
        self.assertEqual(preservation.classify_second_view(setup, samples, 4), 'second-view-with-setup')

    # Scenario: layer-1 SPS and PPS inside the stream instead. Failure means in-stream setup is ignored.
    def test_setup_in_the_stream(self):
        # In-stream parameter sets, then the pictures.
        samples = unit(33, 1) + unit(34, 1) + unit(19, 0) + unit(19, 1)
        # Setup found.
        self.assertEqual(preservation.classify_second_view(self.BASE, samples, 4), 'second-view-with-setup')
        # Only an SPS is not enough.
        self.assertEqual(preservation.classify_second_view(self.BASE, unit(33, 1) + unit(19, 1), 4), 'second-view-without-setup')

    # Scenario: other length sizes and broken data. Failure means a cut-off sample is trusted.
    def test_length_sizes_and_bad_data(self):
        # Two-byte lengths.
        self.assertEqual(preservation.classify_second_view(self.BASE, unit(19, 1, 2), 2), 'second-view-without-setup')
        # A unit cut short.
        with self.assertRaises(ValueError):
            # Drop the last byte.
            preservation.classify_second_view(self.BASE, unit(19, 0)[:-1], 4)
        # A broken setup record does not crash and counts as no setup.
        self.assertEqual(preservation.classify_second_view(b'\x01' * 30, unit(19, 1), 4), 'second-view-without-setup')


# Tests on real generated clips.
@unittest.skipUnless(FFMPEG and FFPROBE, 'ffmpeg and ffprobe are needed')
class RealClipTests(unittest.TestCase):
    # Build the genuine clip, then the two MKVs.
    @classmethod
    def setUpClass(cls):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Remove it afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Its path.
        cls.folder = Path(folder.name)
        # The generator program (skips the class when swiftc is missing).
        helper = fixtures.build_generator(cls.folder)
        # A genuine MV-HEVC file (skips the class when this Mac cannot encode it).
        cls.movie = fixtures.make_two_view(helper, cls.folder / 'two.mov', 48, audio=False, meta=False)
        # FFmpeg's copy to MKV.
        cls.ffmpeg_mkv = cls.folder / 'ffmpeg.mkv'
        # Copy.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(cls.movie), '-map', '0:v:0', '-c', 'copy', str(cls.ffmpeg_mkv)], check=True)
        # mkvmerge's copy, when it is installed (it drops the second eye).
        cls.merge_mkv = None
        # Only with the tool.
        if MKVMERGE:
            # Its output.
            cls.merge_mkv = cls.folder / 'merge.mkv'
            # mkvmerge may warn (exit 1); only 2 is an error.
            result = subprocess.run([MKVMERGE, '-q', '-o', str(cls.merge_mkv), str(cls.movie)], capture_output=True)
            # Failure.
            if result.returncode > 1:
                # No such file.
                cls.merge_mkv = None

    # Forget saved answers.
    def setUp(self):
        # Both caches.
        preservation._SAMPLE_ANSWERS.clear()
        # The classification cache.
        preservation._CLASSIFY_ANSWERS.clear()

    # The track number of the video in a file.
    @staticmethod
    def video_index(path):
        # Probe it.
        return worker.probe(path)['streams'][0]['index']

    # Try saving a file as the given extension; return the refusal text and whether any output file exists.
    def save(self, source, extension):
        # A destination folder.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # The destination.
        destination = folder / f'out{extension}'
        # The checks the save route runs.
        movie = worker.probe(source)
        # The reason.
        try:
            # Both routes' checks.
            worker.check_mux_compatibility(movie, extension)
            # The native check.
            worker.check_native_video_compatibility(str(source), movie, extension)
            # No refusal.
            text = None
        # The refusal.
        except RuntimeError as error:
            # Its words.
            text = str(error)
        # The text and whether a file was made.
        return text, destination.exists() or any(folder.iterdir())

    # Scenario: FFmpeg's copy keeps both eyes' pictures but not the second eye's settings. Failure means it is not classified so.
    def test_ffmpeg_copy_lacks_setup(self):
        # The class.
        self.assertEqual(worker.mkv_second_view(self.ffmpeg_mkv, self.video_index(self.ffmpeg_mkv)), 'second-view-without-setup')
        # The Queue says it.
        self.assertEqual(worker.stereo_state(worker.probe(self.ffmpeg_mkv), str(self.ffmpeg_mkv))['kind'], 'second-view-no-setup')
        # The Queue's answer carries the kind and refuses every choice.
        inspection = worker.stereo_inspection(worker.probe(self.ffmpeg_mkv), str(self.ffmpeg_mkv))
        # Kind, and the Off cell for MKV is a refusal.
        self.assertEqual((inspection['kind'], 'second eye' in inspection['choiceErrors']['off']['MKV']), ('second-view-no-setup', True))

    # Scenario: saving it as MP4 and as MOV. Failure means the wrong words, or a file left behind.
    def test_ffmpeg_copy_refused_into_mp4_and_mov(self):
        # Both formats.
        for extension in ('.mp4', '.mov'):
            # Name it in a failure.
            with self.subTest(extension=extension):
                # Try.
                text, left = self.save(self.ffmpeg_mkv, extension)
                # The exact reason and no output.
                self.assertEqual((text, left), (NO_SETUP, False))

    # Scenario: mkvmerge's copy holds one eye. Failure means it is not called one-view, or the words differ.
    def test_mkvmerge_copy_is_one_view(self):
        # Skipped without the file.
        if self.merge_mkv is None:
            # Skip.
            self.skipTest('mkvmerge is missing or failed')
        # Only a file whose header still lists two views is in scope.
        if worker.multi_view_hevc_stream(worker.probe(self.merge_mkv)) is None:
            # Skip.
            self.skipTest('this mkvmerge wrote no two-view header')
        # The class.
        self.assertEqual(worker.mkv_second_view(self.merge_mkv, self.video_index(self.merge_mkv)), 'one-view')
        # Queue state.
        self.assertEqual(worker.stereo_state(worker.probe(self.merge_mkv), str(self.merge_mkv))['kind'], 'header-only')
        # Both formats.
        for extension in ('.mp4', '.mov'):
            # Name it in a failure.
            with self.subTest(extension=extension):
                # Try.
                text, left = self.save(self.merge_mkv, extension)
                # The words start as agreed and nothing was written.
                self.assertTrue(text.startswith("This MKV says it is 3D but holds one eye's pictures only, so an MP4 or MOV made from it "
                                                'would show the same picture to both eyes.') and text.endswith('Nothing was saved.'))
                # No file.
                self.assertFalse(left)

    # Scenario: an unreadable file (cloud or network). Failure means a guess is made instead of failing closed.
    def test_unreadable_is_unknown(self):
        # Pretend the file is not on a local disk and the Settings switch for such files is off (D-298).
        with patch('output_names.filesystem_type', return_value='smbfs'), patch.dict(
                preservation.os.environ, {preservation.REMOTE_CHECK_KEY: '0'}):
            # The class.
            self.assertEqual(worker.mkv_second_view(self.ffmpeg_mkv, self.video_index(self.ffmpeg_mkv)), 'unknown')
            # Clear it so the refusal is worked out fresh.
            preservation._CLASSIFY_ANSWERS.clear()
            # The refusal says it could not be checked.
            text, left = self.save(self.ffmpeg_mkv, '.mp4')
            # Words.
            self.assertTrue('could not be checked' in text and text.endswith('Nothing was saved.'))


if __name__ == '__main__':
    # Run the tests.
    unittest.main()
