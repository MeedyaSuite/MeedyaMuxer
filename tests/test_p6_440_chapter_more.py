# Issue #440 A15: chapters beyond the row cap are reported as 'more'. Copyright © 2026 MWBM Partners. All rights reserved.

"""An edition with 5001 chapters: 5000 rows are kept and the list says one more was left out, through to the section."""
# Path builds file paths.
from pathlib import Path
# sys.path is extended so src/ can be imported.
import sys
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_model supplies MAX_ROWS and chapters_section.
import properties_model as model
# properties_ours holds chapter_lists, the code under test.
import properties_ours as ours


# Chapter tests.
class ChapterMore(unittest.TestCase):
    # A document with one edition of MAX_ROWS + 1 chapters.
    def document(self):
        # Each chapter has a start in nanoseconds and one name.
        chapters = [{'start': i * 10 ** 9, 'names': [{'name': f'c{i}'}]} for i in range(model.MAX_ROWS + 1)]
        # One edition.
        return {'editions': [{'chapters': chapters}]}

    # The list says how many were left out.
    def test_list_has_more(self):
        # The display lists.
        lists = ours.chapter_lists(self.document(), {})
        # One list, capped, with the overflow counted.
        self.assertEqual(len(lists[0]['rows']), model.MAX_ROWS)
        self.assertEqual(lists[0].get('more'), 1)

    # The section built from it carries the overflow, so the viewer can say so.
    def test_section_has_more(self):
        # Our facts as the model receives them.
        section = model.chapters_section({}, [], {}, {'chapters': ours.chapter_lists(self.document(), {})})
        # The first group.
        group = next(g for g in section['groups'] if g.get('rows') is not None)
        # One chapter left out.
        self.assertEqual(group['more'], 1)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
