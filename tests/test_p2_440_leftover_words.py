# The notice for a copies-only working folder that could not be removed tells the truth (#440, A7).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A folder marked as holding only copies, whose removal failed, used to be described as 'not known' and 'Nothing was
removed'. The marker does say what it holds, and part of it may have been removed."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import job_control
import leftovers


# A stand-in describe() item for a folder that is not in use.
def item(marked, holds):
    return {'inUse': False, 'marked': marked, 'holds': holds, 'path': '/scratch/x/.meedya-join-abc', 'job': 'Join', 'bytes': 10, 'name': '.meedya-join-abc', 'modified': 0}


class Words(unittest.TestCase):
    # Scenario: a copies-only folder whose removal fails. Expectation: it says it holds only copies, that part may be gone,
    # and does not say "not known" or "Nothing was removed"; the folder is still offered.
    def test_a_failed_removal_of_copies_is_described_truthfully(self):
        said = []
        with patch.object(job_control, 'remove_folder', return_value=False):
            offers = leftovers.sweep([item(True, job_control.COPIES)], said.append)
        self.assertEqual(len(offers), 1)
        self.assertIn('only copies', said[0])
        self.assertIn('part of it may already be gone', said[0])
        self.assertNotIn('not known', said[0])
        self.assertNotIn('Nothing was removed', said[0])

    # Scenario: an unmarked folder. Expectation: the old wording stays, because there nothing was tried.
    def test_an_unmarked_folder_keeps_its_wording(self):
        said = []
        leftovers.sweep([item(False, None)], said.append)
        self.assertIn('What it holds is not known.', said[0])
        self.assertIn('Nothing was removed', said[0])


if __name__ == '__main__':
    unittest.main()
