# The sing-along settings, build and worker wiring are in place and keep their safe defaults (D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words: both settings are off by default and reach the worker under the names it reads; the
build copies the new worker files and builds and signs the timed-text writer; the guide names the settings; and the worker
handles an ordinary picture-subtitle track exactly as before (the sing-along step returns nothing for it)."""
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

BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
PICTURES = (ROOT / 'src' / 'apple' / 'ChapterPictures.swift').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


class SingAlongWiring(unittest.TestCase):
    # Both settings default to off and use the names the worker reads.
    def test_settings_default_off_and_names(self):
        for enum, key, env in (('SingAlongBrightenSetting', 'singAlongBrighten', 'MEEDYA_SINGALONG_BRIGHTEN'),
                               ('SingAlongTextSetting', 'singAlongText', 'MEEDYA_SINGALONG_TEXT')):
            block = PICTURES.split('enum ' + enum)[1].split('\n}')[0]
            self.assertIn('as? Bool ?? false', block)
            self.assertIn(f'"{key}"', block)
            self.assertIn(f'"{env}"', block)
            self.assertIn(f'@AppStorage({enum}.key)', APP)
            self.assertIn(f'environment[{enum}.environmentKey]', APP)
        self.assertEqual(singalong_step.BRIGHTEN_ENV, 'MEEDYA_SINGALONG_BRIGHTEN')
        self.assertEqual(singalong_step.MKV_ENV, 'MEEDYA_SINGALONG_TEXT')
        self.assertIn('Toggle("Brighten sing-along colours"', APP)
        self.assertIn('Toggle("Make sing-along text for MKV files"', APP)

    # The build copies the new worker files, builds the writer and signs it with the other helpers.
    def test_build_copies_builds_and_signs(self):
        for name in ('pgs_states.c', 'singalong.py', 'singalong_step.py'):
            self.assertIn(name + ',', BUILD)
        self.assertIn('"$apple_src/Tx3gWriter.swift" -o "$bundle/Contents/MacOS/Tx3gWriter"', BUILD)
        self.assertIn('"${sign[@]}" --force "$bundle/Contents/MacOS/Tx3gWriter"', BUILD)

    # The guide names both settings.
    def test_guide_names_the_settings(self):
        self.assertIn('**Brighten sing-along colours**', GUIDE)
        self.assertIn('**Make sing-along text for MKV files**', GUIDE)

    # An ordinary picture-subtitle track is not changed: the step returns None, writes nothing and never starts the text reader.
    def test_ordinary_track_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            sup = folder / '01.eng.sup'
            sup.write_bytes(fx.ordinary_track(speakers=True))
            before = sorted(p.name for p in folder.iterdir())
            said = []
            result = singalong_step.analyse(sup, folder, None, 'eng', '.mp4', said.append, ROOT / 'src' / 'engine', {})
            self.assertIsNone(result)
            self.assertEqual(said, [])
            # Only the compiled pixel reader was added to the folder.
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted(before + ['pgs-states']))


if __name__ == '__main__':
    unittest.main()
