# Whole-job tests for the build-105 review problems S2 (library packages lose the subtitles) and S5 (MP4 then MOV into one folder), D-555.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -m unittest test_b104_publish_jobs

The film is made at test time from our own tiny test DVD (needs FFmpeg, ffprobe and MKVToolNix; skipped without them). Every file is
written in a temporary folder this test makes and removes. The Trash is replaced by a folder inside it."""
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import remux_helper as worker
import subtitle_files


# Run one Remuxing job. Inputs: folder (temporary), source, destination, extra job values. Output: (failures, printed text, trash folder).
def run_job(folder, source, destination, **more):
    job = dict({"source": source, "destination": destination, "subtitles": True, "aac": False, "titles": "", "package": False,
                "overwrite": False, "audio_changes": True, "lookup": False, "trickplay": False, "catalog_artwork": False,
                "cea_formats": [], "hdr_streams": []}, **more)
    printed, failures = io.StringIO(), []
    trash = Path(folder) / 'TRASH'
    trash.mkdir(exist_ok=True)

    # A stand-in for the system Trash: moves the file into the trash folder of this test.
    def move_to_trash(path, revision=None):
        target = trash / Path(path).name
        shutil.move(str(path), str(target))
        return target
    try:
        with mock.patch('sys.stdout', printed), mock.patch.object(worker, 'start_run_log', return_value=(os.path.join(folder, 'log'), None)), \
                mock.patch.object(worker, 'close_run_log'), mock.patch.object(worker, 'trash_original', move_to_trash), \
                mock.patch.object(worker, 'trash_path', move_to_trash), \
                mock.patch.object(worker, 'report_failure', lambda step, error: failures.append(f'{step}: {error}')):
            worker.run_native_job(job, batch=True)
    except SystemExit:
        pass
    return failures, printed.getvalue(), trash


# Names of the files in a folder (not sub-folders).
def listing(folder):
    return sorted(name for name in os.listdir(folder) if os.path.isfile(os.path.join(folder, name)))


# The job tests.
class JobTests(unittest.TestCase):
    # Make the DVD film once.
    @classmethod
    def setUpClass(cls):
        import test_dvd_picture_formats as formats
        cls.formats = formats.RemuxingTabTests
        cls.formats.setUpClass()
        cls.source = cls.formats.source

    # Remove the film's folder.
    @classmethod
    def tearDownClass(cls):
        cls.formats.tearDownClass()

    # A fresh temporary folder with a copy of the film as Film.mkv, removed afterwards.
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix='b104-job-')
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.film = os.path.join(self.folder, 'Film.mkv')
        shutil.copy(self.source, self.film)

    # S2: a library package keeps the original subtitles, saved beside the video under their plain names, and lists them in the manifest.
    def test_package_job_saves_the_original_subtitles(self):
        failures, _, _ = run_job(self.folder, self.film, os.path.join(self.folder, 'Out.mp4'), package=True)
        self.assertEqual(failures, [])
        names = listing(self.folder)
        self.assertIn('Out.fr.mks', names)
        self.assertIn('Out.fr.idx', names)
        self.assertIn('Out.fr.sub', names)
        self.assertNotIn('Out.mp4.subtitles', os.listdir(self.folder))

    # S2: with "move the original to the Trash after export" the subtitles are saved first; the original goes to the Trash only then.
    def test_package_job_with_trash_source_keeps_the_subtitles(self):
        failures, _, trash = run_job(self.folder, self.film, os.path.join(self.folder, 'Out.mp4'), package=True, trash_source_after_export=True)
        self.assertEqual(failures, [])
        self.assertTrue((Path(self.folder) / 'Out.fr.mks').is_file())
        self.assertEqual(os.listdir(trash), ['Film.mkv'])

    # S2: a taken subtitle name stops a package job and the original is NOT trashed.
    def test_package_job_with_a_different_subtitle_in_the_way_keeps_the_source(self):
        (Path(self.folder) / 'Out.fr.mks').write_bytes(b'someone elses file')
        failures, _, trash = run_job(self.folder, self.film, os.path.join(self.folder, 'Out.mp4'), package=True, trash_source_after_export=True)
        self.assertTrue(failures)
        self.assertTrue(os.path.isfile(self.film))
        self.assertEqual(os.listdir(trash), [])

    # S2: the working folder kept for a replacing, trimming or packaging job is published under the DESTINATION's name, whatever the working
    # file was called ("Film_remux.mp4" while replacing "Film.mp4").
    def test_working_folder_is_published_under_the_destination_name(self):
        work = Path(self.folder) / 'work'
        work.mkdir()
        sidecars = work / 'subtitles'
        sidecars.mkdir()
        (sidecars / '03.fr.mks').write_bytes(b'x')
        (sidecars / 'manifest.json').write_text('[{"file": "03.fr.mks", "source_stream_index": 2, "language": "fr"}]')
        media = work / 'media.mp4'
        media.write_bytes(b'm')
        working_target = work / 'Film_remux.mp4'
        worker.publish_pgs_export(media, working_target, sidecars, keep_folder=True)
        kept = work / 'Film_remux.mp4.subtitles'
        self.assertTrue((kept / '03.fr.mks').is_file())
        names = [final for _, final in subtitle_files.plan(kept, 'Film.mp4')]
        self.assertEqual(names, ['Film.fr.mks'])

    # S5: MP4 and then MOV of the same film in one folder both work; the subtitle files are shared, not duplicated.
    def test_mp4_then_mov_into_one_folder(self):
        for name in ('Out.mp4', 'Out.mov'):
            failures, _, _ = run_job(self.folder, self.film, os.path.join(self.folder, name))
            self.assertEqual(failures, [], name)
        names = listing(self.folder)
        self.assertIn('Out.mp4', names)
        self.assertIn('Out.mov', names)
        self.assertEqual([n for n in names if n.endswith('.mks')], ['Out.fr.mks'])

    # S5 + M1: a DIFFERENT file of that name stops the job at the start, before any video is written.
    def test_a_different_subtitle_file_stops_the_job_early(self):
        (Path(self.folder) / 'Out.fr.mks').write_bytes(b'other')
        failures, printed, _ = run_job(self.folder, self.film, os.path.join(self.folder, 'Out.mp4'))
        self.assertTrue(failures)
        self.assertIn('already exists', failures[0])
        # The long copy of tracks never started.
        self.assertNotIn('Copying tracks', printed)
        self.assertNotIn('Out.mp4', os.listdir(self.folder))
        self.assertEqual((Path(self.folder) / 'Out.fr.mks').read_bytes(), b'other')

    # S5: an older export of the same track (different bytes, same cues) counts as the same subtitle.
    def test_two_exports_of_one_track_with_different_bytes_are_the_same_subtitle(self):
        import subprocess
        ffmpeg = shutil.which('ffmpeg')
        first, second = os.path.join(self.folder, 'one.mks'), os.path.join(self.folder, 'two.mks')
        for path in (first, second):
            subprocess.run([ffmpeg, '-v', 'error', '-nostdin', '-copyts', '-i', self.film, '-map', '0:s:0', '-c', 'copy', '-f', 'matroska', path], check=True)
        self.assertTrue(worker.same_subtitle_file(Path(first), Path(second)))
        (Path(self.folder) / 'three.mks').write_bytes(b'not a subtitle')
        self.assertFalse(worker.same_subtitle_file(Path(first), Path(self.folder) / 'three.mks'))


if __name__ == '__main__':
    unittest.main()
