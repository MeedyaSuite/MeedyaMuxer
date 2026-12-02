# Check the input types added in P36 (metadata-and-formats D, E.1 step 13 first half).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files, each copied to MKV, MP4 and MOV by the plain copy.

The expected table is what was measured on 2 December 2026 (FFmpeg 9.0.2). A refusal is a plain message at planning,
before anything is saved. `.nut` to MP4 is not a refusal: it stops at the check and is the fault F12 (P38).
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import plain_copy
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
VIDEO = ('-f', 'lavfi', '-i', 'testsrc=s=640x360:r=25:d=3')
SOUND = ('-f', 'lavfi', '-i', 'sine=f=440:d=3:r=48000')
OK, NO = 'ok', 'refused'


def encoders():
    text = subprocess.run(('ffmpeg', '-hide_banner', '-encoders'), capture_output=True, text=True).stdout
    return {line.split()[1] for line in text.splitlines() if line.startswith(' ') and len(line.split()) > 1}


def make(command, path):
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *command, str(path)), check=True)


class NewInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        have = encoders() if FFMPEG else set()
        fixtures.make_transport(cls.folder / 'a.ts')
        for name in ('a.m2t', 'a.tp', 'a.trp'):
            shutil.copy(cls.folder / 'a.ts', cls.folder / name)
        fixtures.make_program(cls.folder / 'p.vob')
        for name in ('p.evob', 'p.mod', 'p.tod', 'p.vro'):
            shutil.copy(cls.folder / 'p.vob', cls.folder / name)
        make((*VIDEO, *SOUND, '-c:v', 'libx264', '-c:a', 'aac', '-f', 'f4v'), cls.folder / 'x.f4v')
        make((*VIDEO, *SOUND, '-c:v', 'mpeg4', '-c:a', 'libmp3lame', '-f', 'avi'), cls.folder / 'x.divx')
        make(('-f', 'lavfi', '-i', 'testsrc=s=720x480:r=30000/1001:d=3', *SOUND, '-c:v', 'dvvideo', '-pix_fmt',
              'yuv411p', '-c:a', 'pcm_s16le', '-ac', '2', '-f', 'dv'), cls.folder / 'x.dv')
        make((*VIDEO, *SOUND, '-c:v', 'libx264', '-c:a', 'flac', '-f', 'nut'), cls.folder / 'x.nut')
        for ext, fmt in (('w64', 'w64'), ('rf64', 'wav'), ('bwf', 'wav')):
            make((*SOUND, '-c:a', 'pcm_s16le', '-f', fmt, *(('-rf64', 'always') if ext == 'rf64' else ())),
                 cls.folder / f'x.{ext}')
        if 'libvpx-vp9' in have:
            make((*VIDEO, '-c:v', 'libvpx-vp9', '-b:v', '500k', '-f', 'ivf'), cls.folder / 'vp9.ivf')
        if 'libsvtav1' in have:
            make((*VIDEO, '-c:v', 'libsvtav1', '-f', 'ivf'), cls.folder / 'av1.ivf')
            make((*VIDEO, '-c:v', 'libsvtav1', '-f', 'obu'), cls.folder / 'x.obu')
            shutil.copy(cls.folder / 'x.obu', cls.folder / 'x.av1')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{name}{extension}'
        return worker.copy_plain(self.folder / name, out, lambda line: None), out

    def check(self, table):
        for name, expected in table.items():
            if not (self.folder / name).exists():
                continue
            for extension, result in zip(('.mkv', '.mp4', '.mov'), expected):
                with self.subTest(name=name, extension=extension):
                    if result == OK:
                        message, out = self.copy(name, extension)
                        self.assertTrue(out.exists())
                        self.assertIn('Saved and verified', message)
                    else:
                        with self.assertRaises(RuntimeError) as caught:
                            self.copy(name, extension)
                        self.assertIn('without re-encoding', str(caught.exception))

    def test_names_of_transport_and_program_streams_copy_to_every_output(self):
        self.check({name: (OK, OK, OK) for name in
                    ('a.m2t', 'a.tp', 'a.trp', 'p.evob', 'p.mod', 'p.tod', 'p.vro')})

    def test_f4v_and_divx_copy_to_every_output(self):
        self.check({'x.f4v': (OK, OK, OK), 'x.divx': (OK, OK, OK)})

    def test_dv_and_vp9_and_av1_in_the_outputs_that_can_hold_them(self):
        self.check({'x.dv': (OK, NO, NO), 'vp9.ivf': (OK, OK, NO), 'av1.ivf': (OK, OK, NO),
                    'x.obu': (OK, OK, NO), 'x.av1': (OK, OK, NO)})

    def test_wave_family_audio_copies_to_mkv_and_mov_and_is_refused_for_mp4(self):
        self.check({name: (OK, NO, OK) for name in ('x.w64', 'x.rf64', 'x.bwf')})

    def test_nut_with_flac_copies_to_mkv_and_mp4_with_every_byte_of_sound(self):
        """F12 (#86): writing MP4 straight from NUT dropped the last piece of sound and failed the check."""
        def sound_bytes(path):
            text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'packet=size',
                                   '-of', 'csv=p=0', str(path)), capture_output=True, text=True).stdout
            return sum(int(line) for line in text.split())

        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                message, out = self.copy('x.nut', extension)
                self.assertIn('Saved and verified', message)
                self.assertEqual(sound_bytes(out), sound_bytes(self.folder / 'x.nut'))
        with self.assertRaises(RuntimeError) as caught:
            self.copy('x.nut', '.mov')
        self.assertIn('without re-encoding', str(caught.exception))

    def test_every_new_name_is_accepted_and_listed_for_the_app(self):
        added = {'.m2t', '.tp', '.trp', '.evo', '.evob', '.mod', '.tod', '.vro', '.wtv', '.f4v', '.divx', '.dv',
                 '.nut', '.ivf', '.obu', '.av1', '.w64', '.rf64', '.bwf'}
        self.assertLessEqual(added, plain_copy.OTHER_INPUTS)
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        plist = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()
        for extension in added:
            self.assertIn(f'"{extension[1:]}"', swift, extension)
            self.assertIn(f'<string>{extension[1:]}</string>', plist, extension)

    def test_the_app_offers_outputs_for_a_new_name(self):
        info = worker.queue_inspection(worker.probe(self.folder / 'a.m2t'), str(self.folder / 'a.m2t'))
        self.assertTrue(info, info)


if __name__ == '__main__':
    unittest.main()
