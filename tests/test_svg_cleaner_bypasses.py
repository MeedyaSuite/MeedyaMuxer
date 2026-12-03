# SVG cleaner bypasses found by the Opus security re-check: dotted capital I, broken strings, URL(#x), style-sheet masks, DOCTYPE.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only; nothing is drawn and no app is launched. Each test below failed on the cleaner as it was at 2bcb0f8
(measured against a scratch copy of the old source); the last two guard behaviour that must not change."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import image_rules as rules
import svg_clean

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


def svg(body, attributes='width="100" height="100"'):
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


class Bypasses(unittest.TestCase):
    def refused(self, data):
        with self.assertRaises(rules.PictureRefused):
            svg_clean.clean_bytes(data)

    def test_a_dotted_capital_i_does_not_hide_an_outside_address(self):
        sheet = '.' + 'İ' * 11 + '{fill:blue} rect{fill:url(http://e.x/#b)}'
        self.refused(svg(f'<style>{sheet}</style><rect width="9" height="9"/>'))
        self.refused(svg('<rect width="9" height="9" style="' + 'İ' * 11 + ':1;fill:url(http://e.x/#b)"/>'))

    def test_a_string_broken_by_a_new_line_does_not_hide_a_file_address(self):
        sheet = "x{b:url('#a\n);} rect{fill:url(file:///etc/passwd)} x{c:')}"
        self.refused(svg(f'<style>{sheet}</style><rect width="9" height="9"/>'))
        self.refused(svg('<rect width="9" height="9" style="' + sheet.replace('\n', '&#10;') + '"/>'))
        for stop in ('&#13;', '&#12;'):
            self.refused(svg('<rect width="9" height="9" style="' + sheet.replace('\n', stop) + '"/>'))

    def test_url_in_capitals_counts_towards_the_work_budget(self):
        masks = ['<mask id="m0"><rect width="100" height="100" fill="white"/></mask>']
        for i in range(1, 8):
            masks.append(f'<mask id="m{i}">' + f'<rect width="100" height="100" mask="URL(#m{i - 1})"/>' * 10 + '</mask>')
        self.refused(svg('<defs>' + ''.join(masks) + '</defs><rect width="100" height="100" mask="URL(#m7)"/>'))

    def test_a_style_sheet_that_applies_a_mask_by_class_is_refused(self):
        masks = ['<mask id="m0"><rect width="100" height="100" fill="white"/></mask>']
        for i in range(1, 8):
            masks.append(f'<mask id="m{i}">' + f'<rect class="k{i}" width="100" height="100"/>' * 10 + '</mask>')
        sheet = '<style>' + ''.join(f'.k{i}{{mask:url(#m{i - 1})}}' for i in range(1, 9)) + '</style>'
        self.refused(svg(sheet + '<defs>' + ''.join(masks) + '</defs><rect class="k8" width="100" height="100"/>'))

    def test_a_doctype_only_starting_like_the_standard_one_is_refused(self):
        head = b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "%s" "http://x.example/a.dtd"><svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>'
        for name in (b'-//W3C//DTD SVG evil', b'-//W3C//DTD SVG 1.1//EN extra', b'-//W3C//DTD SVG '):
            with self.subTest(name):
                self.refused(head % name)

    def test_the_time_limit_of_one_thread_is_not_cleared_by_another(self):
        seen = []
        svg_clean._clock.deadline = 1.0   # this thread's limit, long past
        worker = threading.Thread(target=lambda: seen.append(svg_clean.clean_bytes(svg('<rect width="1" height="1"/>'))))
        worker.start()
        worker.join()
        self.assertEqual(len(seen), 1)    # the other thread ran under its own limit
        self.assertEqual(svg_clean._clock.deadline, 1.0)   # and did not touch this one
        svg_clean._clock.deadline = None


class Unchanged(unittest.TestCase):
    def test_both_standard_doctypes_are_still_cleaned_and_dropped(self):
        for name in (b'-//W3C//DTD SVG 1.0//EN', b'-//W3C//DTD SVG 1.1//EN'):
            data = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "' + name + b'" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
                    b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
            cleaned, _ = svg_clean.clean_bytes(data)
            self.assertNotIn(b'DOCTYPE', cleaned)

    def test_ordinary_local_references_strings_and_gradient_classes_are_kept(self):
        body = ('<style>.c{fill:url(#g)} .t{font-family:"A B"; stroke:URL(\'#g\')}</style><defs><linearGradient id="g">'
                '<stop offset="0" stop-color="red"/></linearGradient></defs><rect class="c t" width="9" height="9"/>')
        cleaned, _ = svg_clean.clean_bytes(svg(body))
        self.assertIn(b'url(#g)', cleaned)


if __name__ == '__main__':
    unittest.main()
