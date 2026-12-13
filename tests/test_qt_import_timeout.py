# Checks that tools/audit-checks/check_mkvtoolnix_qt_imports.py gives up on a stuck nm or c++filt (issue #542 item 7) instead of
# hanging the test run. The real tools are replaced by a stand-in that always times out; nothing is run.
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest import mock

# Load the script as a module (it is not on the import path).
SCRIPT = Path(__file__).resolve().parent.parent / 'tools' / 'audit-checks' / 'check_mkvtoolnix_qt_imports.py'


# Scenario: every tool call times out. The check must raise ValueError naming the wait, not hang or crash differently.
class QtImportTimeout(unittest.TestCase):
    def test_a_stuck_tool_becomes_a_plain_failure(self):
        # Load the script.
        spec = importlib.util.spec_from_file_location('qt_imports', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        # A stand-in for subprocess.run that always runs out of time.
        def stuck(arguments, **options):
            # A time limit must have been passed, otherwise a real call could wait for ever.
            self.assertIn('timeout', options)
            raise subprocess.TimeoutExpired(arguments, options['timeout'])
        # Use the stand-in.
        with mock.patch.object(module.subprocess, 'run', stuck):
            # The check fails with a plain message.
            with self.assertRaises(ValueError) as error:
                module.imported_qt_readers('/bin/ls')
        # The message names the wait.
        self.assertIn('took longer', str(error.exception))


if __name__ == '__main__':
    unittest.main()
