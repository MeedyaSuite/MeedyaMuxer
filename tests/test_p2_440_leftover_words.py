# The notice for a copies-only working folder that could not be removed tells the truth (#440, A7).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""A folder marked as holding only copies, whose removal failed, used to be described as 'not known' and 'Nothing was
removed'. The marker does say what it holds, and part of it may have been removed."""
# sys puts the repository's src folder on the import path.
import sys
# unittest is the standard test framework.
import unittest
# Path builds the file location of src/.
from pathlib import Path
# patch replaces remove_folder with a fake that fails.
from unittest.mock import patch

# Make src/ importable: the worker modules are not an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# job_control holds the COPIES marker and remove_folder.
import job_control
# leftovers.sweep is the code under test: it describes and removes old working folders.
import leftovers


# A stand-in describe() item for a folder that is not in use.
def item(marked, holds):
    # Only the keys sweep reads are filled in; the path and name are made up and nothing on disk is touched.
    return {'inUse': False, 'marked': marked, 'holds': holds, 'path': '/scratch/x/.meedya-join-abc', 'job': 'Join', 'bytes': 10, 'name': '.meedya-join-abc', 'modified': 0}


# Test class: the wording of the notice for a folder whose removal failed.
class Words(unittest.TestCase):
    # Scenario: a copies-only folder whose removal fails. Expectation: it says it holds only copies, that part may be gone,
    # and does not say "not known" or "Nothing was removed"; the folder is still offered.
    def test_a_failed_removal_of_copies_is_described_truthfully(self):
        # Collects every notice sweep says, in order.
        said = []
        # Make remove_folder report failure, as if the folder could not be deleted.
        with patch.object(job_control, 'remove_folder', return_value=False):
            # Sweep one marked copies-only folder; its notices go into the list and the offers are returned.
            offers = leftovers.sweep([item(True, job_control.COPIES)], said.append)
        # The failed folder is still offered to the user.
        self.assertEqual(len(offers), 1)
        # It says what the marker says it holds.
        self.assertIn('only copies', said[0])
        # It admits that part of it may have been removed already.
        self.assertIn('part of it may already be gone', said[0])
        # The old, wrong wording is gone.
        self.assertNotIn('not known', said[0])
        # The old, wrong 'Nothing was removed' claim is gone.
        self.assertNotIn('Nothing was removed', said[0])

    # Scenario: an unmarked folder. Expectation: the old wording stays, because there nothing was tried.
    def test_an_unmarked_folder_keeps_its_wording(self):
        # Collects the notices.
        said = []
        # Sweep an unmarked folder: no marker means no removal was tried.
        leftovers.sweep([item(False, None)], said.append)
        # The old wording stays: what it holds is genuinely unknown.
        self.assertIn('What it holds is not known.', said[0])
        # Nothing was tried, so 'Nothing was removed' is true here.
        self.assertIn('Nothing was removed', said[0])


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
