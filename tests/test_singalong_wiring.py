# The sing-along settings, build and worker wiring are in place and keep their safe defaults (D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words: the Brighten setting is ON by default and the MKV setting is OFF by default, and both reach
the worker under the names it reads; the build copies the new worker files and the subtitle_writer package; the guide names the
settings; and the worker handles an ordinary picture-subtitle track exactly as before (the sing-along step returns nothing for it,
including for a track whose three colours are found, so the reader's second pass does run)."""
import subprocess
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import singalong_fixtures as fx
import singalong_step
import test_singalong_fallback as fallback

BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
PICTURES = (ROOT / 'src' / 'apple' / 'ChapterPictures.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


class SingAlongWiring(unittest.TestCase):
    # Brighten defaults to on, the MKV text setting to off, and both use the names the worker reads.
    def test_settings_defaults_and_names(self):
        for enum, key, env, default in (('SingAlongBrightenSetting', 'singAlongBrighten', 'MEEDYA_SINGALONG_BRIGHTEN', 'true'),
                                        ('SingAlongTextSetting', 'singAlongText', 'MEEDYA_SINGALONG_TEXT', 'false')):
            block = PICTURES.split('enum ' + enum)[1].split('\n}')[0]
            self.assertIn('as? Bool ?? ' + default, block)
            self.assertIn(f'"{key}"', block)
            self.assertIn(f'"{env}"', block)
            self.assertIn(f'@AppStorage({enum}.key)', APP)
            self.assertIn(f'environment[{enum}.environmentKey]', APP)
        self.assertEqual(singalong_step.BRIGHTEN_ENV, 'MEEDYA_SINGALONG_BRIGHTEN')
        self.assertEqual(singalong_step.MKV_ENV, 'MEEDYA_SINGALONG_TEXT')
        self.assertIn('Toggle("Brighten sing-along colours"', APP)
        self.assertIn('Toggle("Make sing-along text for MKV files"', APP)

    # The build copies the new worker files and the subtitle_writer package, and needs no Apple writer.
    def test_build_copies_the_worker_files_and_the_package(self):
        for name in ('pgs_states.c', 'singalong.py', 'singalong_step.py'):
            self.assertIn(name + ',', BUILD)
        self.assertNotIn('Tx3gWriter', BUILD)
        self.assertIn('subtitle_writer', BUILD)

    # The guide names both settings.
    def test_guide_names_the_settings(self):
        self.assertIn('**Brighten sing-along colours**', GUIDE)
        self.assertIn('**Make sing-along text for MKV files**', GUIDE)

    # An ordinary picture-subtitle track is not changed: the step returns None, writes nothing and never starts the text reader.
    def test_ordinary_track_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            sup = folder / '01.eng.sup'
            sup.write_bytes(fx.ordinary_three_colour_track())
            before = sorted(p.name for p in folder.iterdir())
            said = []
            result = singalong_step.analyse(sup, folder, None, 'eng', '.mp4', said.append, ROOT / 'src' / 'engine', {})
            self.assertIsNone(result)
            self.assertEqual(said, [])
            # Only the compiled pixel reader was added to the folder.
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(before + ['pgs-states']))


# Real jobs: the sing-along files end up beside the film, under its name (#768). Needs a Mac with clang, swiftc and ffmpeg.
@unittest.skipUnless(fallback.READY, 'needs macOS with xcrun, clang and ffmpeg')
class SingAlongFilesBesideTheFilm(unittest.TestCase):
    ENDINGS = ('und.singalong.ass', 'und.singalong.vtt', 'und.singalong.ttml', 'und.singalong.json', 'und.singalong-notes.md')

    @classmethod
    def setUpClass(cls):
        import remux_helper
        cls.worker = remux_helper
        cls.folder = tempfile.TemporaryDirectory()
        cls.source = fallback.make_source(Path(cls.folder.name))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # A new empty output folder for one job.
    def out_folder(self, name):
        path = Path(self.folder.name) / name
        path.mkdir()
        return path

    def test_a_plain_mp4_job_saves_every_file(self):
        out = self.out_folder('mp4')
        status, text = fallback.run_job(self.worker, self.source, out / 'Film.mp4', [])
        self.assertEqual(status, 0, text[-1500:])
        names = sorted(p.name for p in out.iterdir())
        for ending in self.ENDINGS:
            self.assertIn('Film.' + ending, names, text[-1500:])
        self.assertTrue((out / 'Film.und.sup').is_file())
        self.assertFalse(any('03.' in name or 'ocr' in name for name in names))

    def test_an_mkv_job_saves_the_text_files_and_no_picture_copy(self):
        out = self.out_folder('mkv')
        status, text = fallback.run_job(self.worker, self.source, out / 'Film.mkv', [])
        self.assertEqual(status, 0, text[-1500:])
        names = sorted(p.name for p in out.iterdir())
        self.assertEqual(names, sorted(['Film.mkv'] + ['Film.' + ending for ending in self.ENDINGS]), text[-1500:])

    # A library package (the job that tags and adds sidecars) carries the files through to their final names too.
    def test_a_package_job_saves_the_text_files(self):
        out = self.out_folder('package')
        status, text = fallback.run_job(self.worker, self.source, out / 'Film.mkv', [], package=True)
        self.assertEqual(status, 0, text[-1500:])
        names = [p.name for p in out.iterdir()]
        for ending in self.ENDINGS:
            self.assertIn('Film.' + ending, names, text[-1500:])

    # If the text files cannot be placed after the film is made, the film is kept and the Run Log names them.
    def test_a_failure_to_place_the_files_keeps_the_film(self):
        out = self.out_folder('failed')

        def refuse(*args, **kwargs):
            raise OSError('no room')
        status, text = fallback.run_job(self.worker, self.source, out / 'Film.mkv', [(self.worker.subtitle_files, 'publish', {'side_effect': refuse})])
        self.assertEqual(status, 0, text[-1500:])
        self.assertEqual([p.name for p in out.iterdir()], ['Film.mkv'])
        self.assertIn('these sing-along text files were not', text)
        self.assertIn('Film.und.singalong.ass', text)

    # A failure while the files are being gathered (not only while they are placed) keeps the film and reports it once (D-619).
    def test_a_failure_to_gather_the_files_keeps_the_film(self):
        out = self.out_folder('gather')
        real = self.worker.shutil.copy2

        def refuse(source, target, *args, **kwargs):
            if 'singalong-text' in str(target):
                raise OSError('no room. Nothing was saved.')
            return real(source, target, *args, **kwargs)
        status, text = fallback.run_job(self.worker, self.source, out / 'Film.mkv', [(self.worker.shutil, 'copy2', {'side_effect': refuse})])
        self.assertEqual(status, 0, text[-1500:])
        self.assertEqual([p.name for p in out.iterdir()], ['Film.mkv'])
        line = next(line for line in text.splitlines() if 'these sing-along text files were not' in line)
        self.assertNotIn('Nothing was saved', line)

    # A person's different file under one of our names stops the job before the main remux, so no film is made.
    def test_a_taken_name_stops_the_job_before_the_remux(self):
        for kind in ('mp4', 'mkv'):
            out = self.out_folder('taken-' + kind)
            (out / 'Film.und.singalong.ass').write_bytes(b'person')
            reached = []

            def remux(*args, **kwargs):
                reached.append(True)
                raise AssertionError('the main remux was reached')
            status, text = fallback.run_job(self.worker, self.source, out / ('Film.' + kind), [(self.worker, 'remux', {'side_effect': remux})])
            self.assertEqual(reached, [], text[-1500:])
            self.assertNotEqual(status, 0)
            self.assertIn('Film.und.singalong.ass already exists', text)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ['Film.und.singalong.ass'])
            self.assertEqual((out / 'Film.und.singalong.ass').read_bytes(), b'person')


if __name__ == '__main__':
    unittest.main()
