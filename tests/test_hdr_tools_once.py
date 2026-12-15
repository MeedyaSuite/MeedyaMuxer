"""Missing HDR tools are offered once per queue, and a decline is remembered (D-431)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import remux_helper as rh


class OfferOncePerQueue(unittest.TestCase):
    def setUp(self):
        self.marker = Path(tempfile.gettempdir()) / f'meedya-hdr-tools-declined-{os.getppid()}'
        if self.marker.exists():
            self.marker.unlink()
        self.addCleanup(lambda: self.marker.exists() and self.marker.unlink())

    def test_queue_asks_once_after_a_decline(self):
        # Scenario: two queued jobs need dovi_tool, it is missing, and the owner says no the first time.
        with mock.patch.object(rh, 'find_hdr_tools', return_value={}), \
                mock.patch.object(rh, 'dialogs_allowed', return_value=True), \
                mock.patch.object(rh, 'ensure_hdr_tools', return_value={}) as ask:
            first = rh.ensure_hdr_tools_once({'dovi_tool'}, True)
            second = rh.ensure_hdr_tools_once({'dovi_tool'}, True)
        self.assertEqual((first, second), ({}, {}))
        self.assertEqual(ask.call_count, 1)

    def test_single_job_always_asks(self):
        # Scenario: a single job asks every time.
        with mock.patch.object(rh, 'find_hdr_tools', return_value={}), \
                mock.patch.object(rh, 'ensure_hdr_tools', return_value={}) as ask:
            rh.ensure_hdr_tools_once({'dovi_tool'}, False)
            rh.ensure_hdr_tools_once({'dovi_tool'}, False)
        self.assertEqual(ask.call_count, 2)

    def test_queue_without_a_screen_does_not_ask(self):
        # Scenario: a queue the app did not start cannot show a question, so nothing is asked or installed.
        with mock.patch.object(rh, 'find_hdr_tools', return_value={}), \
                mock.patch.object(rh, 'dialogs_allowed', return_value=False), \
                mock.patch.object(rh, 'ensure_hdr_tools') as ask:
            self.assertEqual(rh.ensure_hdr_tools_once({'dovi_tool'}, True), {})
        ask.assert_not_called()

    def test_installed_tool_is_not_asked_about(self):
        with mock.patch.object(rh, 'find_hdr_tools', return_value={'dovi_tool': '/x'}), \
                mock.patch.object(rh, 'ensure_hdr_tools') as ask:
            self.assertEqual(rh.ensure_hdr_tools_once({'dovi_tool'}, True), {'dovi_tool': '/x'})
        ask.assert_not_called()


if __name__ == '__main__':
    unittest.main()
