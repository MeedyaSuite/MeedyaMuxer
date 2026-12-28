# Issue #440 A13: a tool's name must appear once in its failed or timed-out notice. Copyright © 2026 MWBM Partners. All rights reserved.

"""One failed source and one timed-out source whose message already starts with the tool's name."""
from pathlib import Path  # Path builds file paths.
# sys.path is extended so src/ can be imported.
import sys
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_model holds build_notices, the code under test.
import properties_model as model


# A source record as build_notices reads it.
def source(state, message):
    # Only the fields the notice code reads.
    return {'id': 'mediainfo', 'name': 'MediaInfo', 'state': state, 'message': message, 'version': '', 'seconds': None}


# Notice wording tests.
class NoticeNames(unittest.TestCase):
    # The tool's name is said once in a failed notice.
    def test_failed_name_once(self):
        # Notices for one failed source.
        notices = model.build_notices([source('failed', 'MediaInfo could not start: boom')], [], {}, [], 0)
        # The first notice's text.
        text = notices[0]['text']
        # The name appears exactly once at the start of the sentence, and the detail is kept.
        self.assertEqual(text.count('MediaInfo'), 2, text)
        # No doubled name prefix.
        self.assertNotIn('MediaInfo: MediaInfo', text)
        # The detail after the name is kept.
        self.assertIn('could not start: boom', text)

    # The same for a timed-out notice.
    def test_timed_out_name_once(self):
        # Notices for one timed-out source.
        notices = model.build_notices([source('timedOut', 'MediaInfo did not finish within 60 s.')], [], {}, [], 0)
        # The first notice's text.
        text = notices[0]['text']
        # No doubled name prefix.
        self.assertNotIn('MediaInfo: MediaInfo', text)

    # A message that does not start with the name still gets it as a prefix.
    def test_other_message_keeps_prefix(self):
        # Notices for one failed source.
        notices = model.build_notices([source('failed', 'bad data')], [], {}, [], 0)
        # The prefix helps here.
        self.assertIn('MediaInfo: bad data', notices[0]['text'])


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
