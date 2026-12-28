# SVG cleaner bypasses found by the Opus security re-check: dotted capital I, broken strings, URL(#x), style-sheet masks, DOCTYPE.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated SVGs only; nothing is drawn and no app is launched. Each test below failed on the cleaner as it was at 2bcb0f8
(measured against a scratch copy of the old source); the last two guard behaviour that must not change."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path.
import sys
# threading runs one cleaning call on a second thread.
import threading
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The picture rules module; PictureRefused is the error the cleaner raises.
import image_rules as rules
# The module under test: the SVG cleaner.
import svg_clean

# The two XML namespace declarations every generated SVG carries (SVG itself, and xlink for href links).
NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'


# Build a small SVG document as bytes. Inputs: the inner markup and the attributes of the svg element (default
# 100 by 100). The namespace declarations are added so the file is a valid SVG.
def svg(body, attributes='width="100" height="100"'):
    return f'<svg {NS} {attributes}>{body}</svg>'.encode()


# Protects svg_clean against five tricks a security re-check found: hiding an address behind a Unicode look-alike,
# breaking a string with a newline, writing URL in capitals, applying a mask through a style sheet class, and a fake
# DOCTYPE; plus the per-thread time limit. A failure means a known bypass works again.
class Bypasses(unittest.TestCase):
    # Assert that the cleaner refuses the document by raising PictureRefused.
    def refused(self, data):
        with self.assertRaises(rules.PictureRefused):
            svg_clean.clean_bytes(data)

    # Scenario: a class name made of eleven dotted capital I characters, then a web url(). The dotted I changes
    # length or case when lower-cased, which once threw the checker's text positions out so the url was missed.
    # Failure: the outside address is not seen in the style sheet or in an inline style.
    def test_a_dotted_capital_i_does_not_hide_an_outside_address(self):
        # A style sheet whose first selector uses the tricky letters, then loads an outside address.
        sheet = '.' + 'İ' * 11 + '{fill:blue} rect{fill:url(http://e.x/#b)}'
        # In a style element.
        self.refused(svg(f'<style>{sheet}</style><rect width="9" height="9"/>'))
        # And in an inline style attribute, where the property name is the tricky letters.
        self.refused(svg('<rect width="9" height="9" style="' + 'İ' * 11 + ':1;fill:url(http://e.x/#b)"/>'))

    # Scenario: a CSS string that a newline (or a carriage return or form feed) ends early, so a checker that thinks
    # the string continues skips a file: address after it. Failure: the file:///etc/passwd address goes unseen.
    def test_a_string_broken_by_a_new_line_does_not_hide_a_file_address(self):
        # An unterminated string, then a url() to a system file, then a closing string to look balanced.
        sheet = "x{b:url('#a\n);} rect{fill:url(file:///etc/passwd)} x{c:')}"
        # In a style element.
        self.refused(svg(f'<style>{sheet}</style><rect width="9" height="9"/>'))
        # In an inline style, with the newline written as the character reference &#10;.
        self.refused(svg('<rect width="9" height="9" style="' + sheet.replace('\n', '&#10;') + '"/>'))
        # Carriage return (&#13;) and form feed (&#12;) also end a CSS string.
        for stop in ('&#13;', '&#12;'):
            # Same test with each.
            self.refused(svg('<rect width="9" height="9" style="' + sheet.replace('\n', stop) + '"/>'))

    # Scenario: a copy-bomb of masks referenced as URL(#m7) in capitals. Failure: the work counter ignores uppercase
    # URL, so the 10 to the 7th mask expansion is not noticed.
    def test_url_in_capitals_counts_towards_the_work_budget(self):
        # The innermost mask.
        masks = ['<mask id="m0"><rect width="100" height="100" fill="white"/></mask>']
        # Seven more, each applying the previous mask to ten rectangles.
        for i in range(1, 8):
            # Written with URL in capitals.
            masks.append(f'<mask id="m{i}">' + f'<rect width="100" height="100" mask="URL(#m{i - 1})"/>' * 10 + '</mask>')
        # Draw one rectangle through the last mask; the cleaner must refuse the whole.
        self.refused(svg('<defs>' + ''.join(masks) + '</defs><rect width="100" height="100" mask="URL(#m7)"/>'))

    # Scenario: the same copy-bomb, but the mask is applied by CSS class rules rather than attributes. Failure: the
    # budget only counts attributes and misses style sheet rules.
    def test_a_style_sheet_that_applies_a_mask_by_class_is_refused(self):
        # The innermost mask.
        masks = ['<mask id="m0"><rect width="100" height="100" fill="white"/></mask>']
        # Seven more masks, each holding ten rectangles of class k<i>.
        for i in range(1, 8):
            masks.append(f'<mask id="m{i}">' + f'<rect class="k{i}" width="100" height="100"/>' * 10 + '</mask>')
        # One style rule per class, giving class k<i> the previous mask.
        sheet = '<style>' + ''.join(f'.k{i}{{mask:url(#m{i - 1})}}' for i in range(1, 9)) + '</style>'
        # Draw one rectangle of the last class; the cleaner must refuse the whole.
        self.refused(svg(sheet + '<defs>' + ''.join(masks) + '</defs><rect class="k8" width="100" height="100"/>'))

    # Scenario: DOCTYPE public identifiers that only start like the standard one. Failure: a prefix match lets a
    # modified identifier (and so possibly an attacker's declarations) through.
    def test_a_doctype_only_starting_like_the_standard_one_is_refused(self):
        # Template with %s where the public identifier goes; the system address is an outside one.
        head = b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "%s" "http://x.example/a.dtd"><svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>'
        # Three near misses: extra word, trailing text after EN, and a truncated identifier.
        for name in (b'-//W3C//DTD SVG evil', b'-//W3C//DTD SVG 1.1//EN extra', b'-//W3C//DTD SVG '):
            # Report each separately.
            with self.subTest(name):
                # bytes % formats the identifier into the template; must be refused.
                self.refused(head % name)

    # Scenario: set an already-expired time limit on this thread, then clean a document on another thread. Failure:
    # the limit is shared between threads, so one thread's expired clock stops another thread's work (or the second
    # thread clears the first thread's limit).
    def test_the_time_limit_of_one_thread_is_not_cleared_by_another(self):
        # Collects the second thread's result.
        seen = []
        svg_clean._clock.deadline = 1.0   # this thread's limit, long past
        # The second thread cleans a trivial document and stores the result.
        worker = threading.Thread(target=lambda: seen.append(svg_clean.clean_bytes(svg('<rect width="1" height="1"/>'))))
        # Start it...
        worker.start()
        # ...and wait for it to finish.
        worker.join()
        self.assertEqual(len(seen), 1)    # the other thread ran under its own limit
        self.assertEqual(svg_clean._clock.deadline, 1.0)   # and did not touch this one
        # Put this thread's limit back to "none" so later tests are unaffected.
        svg_clean._clock.deadline = None


# Protects behaviour the fixes above must not change: the two standard DOCTYPEs are still accepted and dropped, and
# normal local references stay. A failure means the bypass fixes were too strict and break ordinary files.
class Unchanged(unittest.TestCase):
    # Scenario: SVG 1.0 and 1.1 public identifiers with the standard W3C address. Failure: either genuine standard
    # header is refused or kept.
    def test_both_standard_doctypes_are_still_cleaned_and_dropped(self):
        # The two accepted identifiers.
        for name in (b'-//W3C//DTD SVG 1.0//EN', b'-//W3C//DTD SVG 1.1//EN'):
            # Build the standard header around the identifier.
            data = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "' + name + b'" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
                    b'<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>')
            # Clean it.
            cleaned, _ = svg_clean.clean_bytes(data)
            # The DOCTYPE is dropped from the output.
            self.assertNotIn(b'DOCTYPE', cleaned)

    # Scenario: a style sheet with local url(#g) references, a quoted font name and url('#g') in capitals. Failure:
    # the fixes over-refuse ordinary gradient use, or strip it.
    def test_ordinary_local_references_strings_and_gradient_classes_are_kept(self):
        # A sheet using a gradient by class, a quoted font name with a space, and a quoted local url in capitals.
        body = ('<style>.c{fill:url(#g)} .t{font-family:"A B"; stroke:URL(\'#g\')}</style><defs><linearGradient id="g">'
                '<stop offset="0" stop-color="red"/></linearGradient></defs><rect class="c t" width="9" height="9"/>')
        # Clean it; no refusal expected.
        cleaned, _ = svg_clean.clean_bytes(svg(body))
        # The local gradient reference is still in the output.
        self.assertIn(b'url(#g)', cleaned)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
