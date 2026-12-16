# Checks for batch b81-a: the name-search box (#491), the two-view wording (#484 item 3), the version line at the top of every
# Run Log, and the picture-cache lock (#486 item 3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small checks for batch b81-a."""
# inspect reads a function's source text.
import inspect
# Path builds file paths without string joining.
from pathlib import Path
# sys is used to extend the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# threading runs the cache from several threads at once.
import threading
# unittest is the test framework.
import unittest
# patch swaps real functions for fakes during one test.
from unittest.mock import patch

# The worker's source folder is not a package, so put it on the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import catalog_lookup
import chapter_files
import remux_helper


# The name-search box (#491).
class NameBoxTests(unittest.TestCase):
    # A link or a bare number is an id; an ordinary name is not.
    def test_looks_like_id(self):
        self.assertTrue(catalog_lookup.looks_like_id('https://thetvdb.com/dereferrer/episode/123'))
        self.assertTrue(catalog_lookup.looks_like_id(' 12345 '))
        self.assertFalse(catalog_lookup.looks_like_id('Blade Runner 2049'))
        self.assertFalse(catalog_lookup.looks_like_id(''))

    # The box is pre-filled only with a plain name.
    def test_default_is_plain_name(self):
        self.assertEqual(catalog_lookup.plain_name_default(['https://thetvdb.com/x', 'Heroes']), 'Heroes')
        self.assertEqual(catalog_lookup.plain_name_default(['Heroes', 'https://x']), 'Heroes')
        self.assertEqual(catalog_lookup.plain_name_default([None, '123']), '')

    # Text typed into the name box that is a link or number becomes an id lookup; a name stays a name search.
    def test_name_box_link_becomes_id(self):
        seen = []

        class Provider:
            name = 'fake'

            def find(self, text):
                seen.append(('find', text))
                return []

            def find_id(self, text):
                seen.append(('id', text))
                return []

        for typed, expected in (('https://thetvdb.com/dereferrer/episode/9', 'id'), ('777', 'id'), ('Heroes', 'find')):
            seen.clear()
            replies = iter([{'action': 'name', 'text': typed}])
            catalog_lookup.resolve('movie', {'title': 'Old'}, [Provider()], 'ask',
                                   lambda options, reason, tried, levels: next(replies, {'action': 'skip'}),
                                   lambda *args: None, lambda *args: None, searches=2)
            self.assertIn((expected, typed), seen)


# The two-view refusal wording (#484 item 3).
class WordingTests(unittest.TestCase):
    # The two-view refusal no longer claims the file shows one eye only.
    def test_two_view_refusal_wording(self):
        stream = {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'view_ids_available': '0,1'}
        movie = {'format': {'filename': 'a.mkv'}, 'streams': [stream]}
        with patch.object(remux_helper, 'same_container', return_value=True), \
                patch.object(remux_helper, 'is_motion_video', return_value=True), \
                patch.object(remux_helper.stereo_video, 'stereo_mode', return_value='left_right'):
            text = remux_helper.stereo_layout_reason(movie, '.mp4')
        self.assertTrue(text)
        self.assertNotIn('one eye only', text)


# The version line at the top of every Run Log.
class RunLogTests(unittest.TestCase):
    # start_run_log writes the version line once.
    def test_log_starts_with_version(self):
        home = Path(tempfile.mkdtemp())
        with patch.object(remux_helper, 'app_version_line', return_value='MeedyaMuxer v9.9.9 build 99'), \
                patch.object(remux_helper.Path, 'home', return_value=home):
            path, handler = remux_helper.start_run_log()
            try:
                handler.flush()
                text = path.read_text()
            finally:
                remux_helper.LOG.removeHandler(handler)
                handler.stream.close()
        self.assertEqual(text.count('MeedyaMuxer v9.9.9 build 99'), 1)

    # run_native_job no longer logs the line a second time.
    def test_no_second_log_line(self):
        self.assertNotIn('progress(app_version_line())', inspect.getsource(remux_helper.run_native_job))


# The picture cache lock (#486 item 3).
class PictureCacheTests(unittest.TestCase):
    # Many threads reading different files keep the cache at two entries or fewer and never fail.
    def test_cache_threadsafe(self):
        folder = Path(tempfile.mkdtemp())
        files = []
        for number in range(6):
            file = folder / f'f{number}'
            file.write_text('x' * (number + 1))
            files.append(file)
        errors = []

        def work(file):
            try:
                for _ in range(50):
                    chapter_files.cached_picture_grid(file, None, 0, 10)
            except Exception as error:
                errors.append(error)

        with patch.object(chapter_files, 'frame_times', return_value=[0.0, 1.0]):
            threads = [threading.Thread(target=work, args=(file,)) for file in files]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])
        self.assertLessEqual(len(chapter_files._PICTURE_CACHE), 2)
        self.assertTrue(hasattr(chapter_files, '_PICTURE_LOCK'))


if __name__ == '__main__':
    unittest.main()
