# Tests for the b81-c items: #433 job position, #484/#486 second-eye status line, #451 3D name word, #379 caps.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Python parts of the four small items; the Swift parts are checked by tests/stereo_choice_check.swift and
tests/output_name_check.swift."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import chapter_files
import properties_model
import properties_ours
import remux_helper


# The Swift side sends the job's place as JSON text; the worker keeps it only when it is two whole numbers.
class JobPosition(unittest.TestCase):
    def test_the_app_sends_the_key_the_worker_reads(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('workerSettings["jobPosition"]', app)
        self.assertIn("settings.get('jobPosition')", (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text())

    def test_the_worker_accepts_json_text_and_only_two_whole_numbers(self):
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text()
        self.assertIn('json.loads(position)', source)
        self.assertIn('isinstance(n, int)', source)


# The status line while the second eye is checked.
class SecondEyeStatus(unittest.TestCase):
    def test_words_are_plain_and_name_the_wait(self):
        self.assertIn('second eye', properties_ours.SECOND_EYE_STATUS_REMOTE)
        self.assertIn('5 minutes', properties_ours.SECOND_EYE_STATUS_REMOTE)
        self.assertIn('1 minute', properties_ours.SECOND_EYE_STATUS_LOCAL)

    def test_the_check_carries_its_status_and_the_reader_says_it(self):
        self.assertIn("'status': SECOND_EYE_STATUS_REMOTE if remote else SECOND_EYE_STATUS_LOCAL",
                      (ROOT / 'src' / 'engine' / 'properties_ours.py').read_text())
        self.assertIn("say(options['status'])", (ROOT / 'src' / 'engine' / 'properties_read.py').read_text())

    def test_the_queue_says_which_file_is_being_read(self):
        self.assertIn('SecondEyeNotice.queueStatus', (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text())


# The 3D word for output names.
class NameWord(unittest.TestCase):
    @staticmethod
    def movie(width, height):
        return {'streams': [{'index': 0, 'codec_type': 'video', 'width': width, 'height': height}]}

    def word(self, kind, layout, width=1920, height=1080):
        return remux_helper.three_d_name_word(self.movie(width, height), {'kind': kind, 'layout': layout, 'leftFirst': True})

    def test_side_by_side(self):
        self.assertEqual(self.word('frame-packed', 'left_right', 1920, 1080), 'HSBS')
        self.assertEqual(self.word('frame-packed', 'left_right', 3840, 1080), 'FSBS')
        # An unclear shape gets no word.
        self.assertEqual(self.word('frame-packed', 'left_right', 2560, 1080), '')

    def test_top_and_bottom(self):
        self.assertEqual(self.word('frame-packed', 'top_bottom', 1920, 1080), 'HTAB')
        self.assertEqual(self.word('frame-packed', 'top_bottom', 1920, 2160), 'FTAB')

    def test_two_views_are_mvc(self):
        self.assertEqual(self.word('two-view', None), 'MVC')

    def test_right_eye_first_flat_and_unknown_get_no_word(self):
        self.assertEqual(self.word('frame-packed', 'right_left'), '')
        self.assertEqual(self.word('none', None), '')
        self.assertEqual(self.word('header-only', 'block_lr'), '')
        self.assertEqual(remux_helper.three_d_name_word({'streams': []}, {'kind': 'frame-packed', 'layout': 'left_right'}), '')

    def test_the_inspection_carries_the_word_and_the_setting_is_off_by_default(self):
        self.assertIn('nameWord=three_d_name_word(movie, state)', (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text())
        swift = (ROOT / 'src' / 'apple' / 'StereoChoice.swift').read_text()
        self.assertIn('?? false', swift.split('enum ThreeDNameWordSetting')[1].split('static func word')[0])


# #379: the 'N more characters' count and the chapter reader's error output.
class Caps(unittest.TestCase):
    def test_count_is_right_when_the_text_is_more_than_twice_the_cap(self):
        self.assertEqual(properties_model.clean('a' * 100, cap=4), 'aaaa… (96 more characters)')
        self.assertEqual(properties_model.clean('a' * 10, cap=4), 'aaaa… (6 more characters)')
        self.assertEqual(properties_model.clean('a' * 4, cap=4), 'aaaa')

    def test_escapes_do_not_throw_the_count_off(self):
        self.assertEqual(properties_model.clean('\n' * 3, cap=4), '\\n\\n… (1 more characters)')

    def test_a_run_that_prints_endless_error_text_is_stopped_and_says_so(self):
        script = 'import sys\nwhile True:\n    sys.stderr.write("x" * 65536)\n    sys.stderr.flush()\n'
        saved = chapter_files.ERROR_TEXT_CAP
        chapter_files.ERROR_TEXT_CAP = 1024 * 1024
        try:
            with chapter_files.bounded(30, 1024 * 1024):
                with self.assertRaises(ValueError) as caught:
                    chapter_files._run([sys.executable, '-c', script])
        finally:
            chapter_files.ERROR_TEXT_CAP = saved
        self.assertIn('MB of error text', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
