# Smaller findings of the chapter worker review: control characters, relative paths, two default sets, nameless
# chapters, and staging folders that cannot be deleted.
# Copyright © 2026 MWBM Partners. All rights reserved.
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapters
import job_control
import media_fixtures as media


def doc(name='One', **chapter):
    item = chapters.new_chapter(0, [{'name': name, 'language': 'und'}] if name is not None else [], uid=5)
    item.update(chapter)
    return {'origin': 'mkv', 'editions': [chapters.new_edition([item], True, 9)]}


class SmallFindings(unittest.TestCase):
    def codes(self, document, output='mkv'):
        return {(p['level'], p['code']) for p in chapters.check(document, output)}

    def test_any_control_character_in_a_name_is_an_error(self):
        for bad in ('a\x01b', 'a\x1bb', 'a\x7fb', 'a\x85b', 'a\nb', 'a\x00b'):
            self.assertIn(('error', 'bad-name'), self.codes(doc(bad)), repr(bad))
        self.assertNotIn(('error', 'bad-name'), self.codes(doc('Tab\there')))

    def test_a_nameless_chapter_does_not_block_a_matroska_save_but_does_block_mp4(self):
        self.assertIn(('warning', 'no-name'), self.codes(doc(None), 'mkv'))
        self.assertNotIn(('error', 'no-name'), self.codes(doc(None), 'mkv'))
        self.assertIn(('error', 'no-name'), self.codes(doc(None), 'mp4'))

    def test_a_read_only_default_set_leaves_no_second_default(self):
        text = fx.ORDERED.replace('<EditionFlagDefault>0</EditionFlagDefault>', '<EditionFlagDefault>1</EditionFlagDefault>')
        document = chapters.from_matroska_xml(text)
        self.assertTrue(any(e['readOnly'] and e['default'] for e in document['editions']))
        self.assertTrue(any(not e['readOnly'] and e['default'] for e in document['editions']))
        written = chapters.matroska_xml_text(document)
        self.assertEqual(written.count('<EditionFlagDefault>1<'), 1)

    def test_a_path_that_starts_with_a_dash_is_read_as_a_file(self):
        if not media.FFMPEG:
            self.skipTest('FFmpeg is needed')
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            fx.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'libmp3lame', folder / '-dash.mp3')
            old = os.getcwd()
            os.chdir(folder)
            try:
                result = chapter_files.inspect_job('-dash.mp3', fx.TOOLS)
            finally:
                os.chdir(old)
            self.assertEqual(result['info']['format'], 'mp3')


class StagingFolders(unittest.TestCase):
    def test_a_folder_with_a_deny_delete_rule_is_removed_and_the_real_error_is_not_hidden(self):
        with tempfile.TemporaryDirectory() as parent:
            with self.assertRaisesRegex(RuntimeError, 'the real error'):
                with job_control.staging('.meedya-chapters-', parent) as folder:
                    locked = Path(folder) / 'x'
                    locked.write_text('x')
                    subprocess.run(['/bin/chmod', '+a', 'everyone deny delete', str(locked)], check=True)
                    raise RuntimeError('the real error')
            self.assertEqual(list(Path(parent).iterdir()), [])

    def test_old_unmarked_staging_folders_are_left_and_offered_not_swept(self):
        with tempfile.TemporaryDirectory() as parent:
            parent = Path(parent)
            old, fresh, other = parent / '.meedya-chapters-old', parent / '.meedya-chapters-new', parent / 'keep'
            for folder in (old, fresh, other):
                folder.mkdir()
                (folder / 'f').write_text('x')
            then = time.time() - 3 * 86400
            os.utime(old, (then, then))
            os.utime(other, (then, then))
            # Never by age alone (D-147): an old folder without the app's marker is left for the person to be offered.
            self.assertEqual(job_control.sweep_staging('.meedya-chapters-', parent), 0)
            self.assertTrue(old.exists() and fresh.exists() and other.exists())


if __name__ == '__main__':
    unittest.main()
