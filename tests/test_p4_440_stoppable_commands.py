# Tests for #440 item A6: every command that switches stop handling on is also wound down at the end.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
#
# Purpose: --metadata-edit was switched on in dispatch() but never finished, so tools could outlive a Stop and a late
# Stop could print "Nothing was saved" after a saved edit. Both places now read one list.

"""Checks the one STOPPABLE_COMMANDS list and that both the switch-on and the wind-down use it."""
from pathlib import Path  # Builds file paths.
import sys  # Adds the source folder to the import path.
import unittest  # The test framework.

# The worker's source folder is not a package, so it goes on the import path.
SRC = Path(__file__).resolve().parents[1] / 'src'
# Put src/ on the import path.
sys.path.insert(0, str(SRC / 'engine'))
import remux_helper as worker  # The worker.


# Test class: the list of commands that handle Stop.
class Stoppable(unittest.TestCase):
    # The list names --metadata-edit.
    def test_list_has_metadata_edit(self):
        # The list holds the argument list of --metadata-edit.
        self.assertIn(['--metadata-edit'], worker.STOPPABLE_COMMANDS)

    # Both the enable and the finish test read the list, with no private copy left.
    def test_both_places_use_the_list(self):
        # Read the worker source as text; the check is about how often the list is named.
        text = (SRC / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        # One use in dispatch and one in the end-of-program block.
        self.assertEqual(text.count('in STOPPABLE_COMMANDS'), 2)
        # No second hard-coded copy of the list.
        self.assertEqual(text.count("['--save-chapters']"), 1)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
