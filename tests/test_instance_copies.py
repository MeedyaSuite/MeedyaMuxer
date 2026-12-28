# Check the app's side of separate copies: copy numbers, the step-aside rule and claims shared with the worker (D-326).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: builds tests/instance_check.swift with src/apple/InstanceSlots.swift, src/apple/FileClaims.swift and src/apple/OutputName.swift,
# runs it as real processes against scratch folders, and compares its claim keys with src/engine/file_claims.py. It starts no
# app. Skipped without swiftc.
"""Two processes get different copy numbers; the app and the worker see each other's claims."""
import os
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import file_claims  # noqa: E402


@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is needed')
class InstanceCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.program = Path(scratch.name, 'instance_check')
        arch = subprocess.check_output(['/usr/bin/uname', '-m'], text=True).strip()
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                        '-target', f'{arch}-apple-macos13.0', '-module-cache-path', str(Path(scratch.name, 'cache')),
                        *(str(ROOT / 'src' / src_folder(name) / name) for name in ('InstanceSlots.swift', 'FileClaims.swift', 'OutputName.swift', 'SettingsStore.swift')),
                        str(ROOT / 'tests' / 'instance_check.swift'), '-o', str(cls.program)], check=True)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        patched = patch.dict(os.environ, {'HOME': str(self.base / 'home')})
        patched.start()
        self.addCleanup(patched.stop)
        for name in ('MEEDYA_INSTANCE', 'MEEDYA_COPY'):
            os.environ.pop(name, None)

    def start(self, *arguments):
        process = subprocess.Popen([str(self.program), *map(str, arguments)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True)

        def end():
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()
        self.addCleanup(end)
        return process

    def line(self, process):
        return process.stdout.readline().rstrip('\n')

    def run_once(self, *arguments):
        return subprocess.run([str(self.program), *map(str, arguments)], capture_output=True, text=True,
                              check=True).stdout.splitlines()

    def test_new_instance_empties_every_install_marker(self):
        place = (ROOT / 'src' / 'apple' / 'InstallPlace.swift').read_text(encoding='utf-8')
        slots = (ROOT / 'src' / 'apple' / 'InstanceSlots.swift').read_text(encoding='utf-8')
        for variable in ('MEEDYA_INSTALLED_TO', 'MEEDYA_INSTALLED_BY', 'MEEDYA_EJECT'):
            self.assertIn(f'= "{variable}"', place)
            self.assertIn(f'"{variable}": ""', slots)
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('configuration.environment = InstanceSlots.newInstanceEnvironment', app)

    def test_the_rules(self):
        self.assertEqual(self.run_once('rules'), ['ok'])
        self.assertEqual(self.run_once('settings', self.base / 'instances'), ['ok'])

    def test_two_processes_take_two_numbers_and_the_switch_decides_whether_the_second_stays(self):
        folder = self.base / 'instances'
        first = self.start('slot', folder, 0)
        self.assertEqual(self.line(first), '1 false 0')
        self.assertEqual(self.line(self.start('slot', folder, 0)), '2 true 1')
        # Nine in all; the tenth has no number and always gives way.
        taken = [self.line(self.start('slot', folder, 1)).split()[0] for _ in range(7)]
        self.assertEqual(len(set(taken)), 7)

    def test_a_number_is_free_again_after_its_copy_is_killed(self):
        folder = self.base / 'instances'
        first = self.start('slot', folder, 1)
        self.assertEqual(self.line(first), '1 false 0')
        second = self.start('slot', folder, 1)
        self.assertEqual(self.line(second), '2 false 1')
        first.kill()
        first.wait(timeout=10)
        # With the setting off, a new launch takes number 1 but still gives way to copy 2, which was open first.
        self.assertEqual(self.line(self.start('slot', folder, 0)), '1 true 1')

    def test_a_copy_opened_by_a_quitting_installer_stays_and_is_copy_1(self):
        folder = self.base / 'instances'
        installer = self.start('installer', folder)
        pid = self.line(installer)
        # Even before the installer lets its number go, it is not given way to.
        self.assertEqual(self.run_once('replaced', folder, pid), ['2 false 0'])
        installer.stdin.write('release\n')
        installer.stdin.flush()
        self.assertEqual(self.line(installer), 'released')
        self.assertEqual(self.run_once('replaced', folder, pid), ['1 false 0'])

    def test_unusable_folders_do_not_stop_the_app(self):
        blocked = self.base / 'file'
        blocked.touch()
        self.assertEqual(self.run_once('unusable', blocked / 'instances'), ['ok'])

    def test_the_app_sees_a_worker_whose_app_has_died(self):
        source = self.base / 'film.mkv'
        source.touch()
        claims = file_claims.folder()
        with patch.dict(os.environ, {'MEEDYA_INSTANCE': 'dead-app', 'MEEDYA_COPY': '2'}):
            # The worker's claim alone, as when its app has gone.
            app = self.start('hold', claims, 'dead-app', 2, source, 'source')
            self.assertEqual(self.line(app), 'held')
            with file_claims.claim([source], 'source', 'a join'):
                app.kill()
                app.wait(timeout=10)
                other = self.start('hold', claims, 'new-app', 1, source, 'source')
                self.assertIn('MeedyaMuxer copy 2 (a join)', self.line(other))
        self.assertEqual(self.line(self.start('hold', claims, 'new-app', 1, source, 'source')), 'held')

    def test_the_app_and_the_worker_give_the_same_keys(self):
        (self.base / 'Folder').mkdir()
        (self.base / 'Folder' / 'real.mkv').touch()
        (self.base / 'link').symlink_to(self.base / 'Folder')
        (self.base / 'alias.mkv').symlink_to(self.base / 'Folder' / 'real.mkv')
        names = ['Film.mkv', 'FILM.MKV', unicodedata.normalize('NFC', 'Café.mkv'), unicodedata.normalize('NFD', 'Café.mkv'),
                 'Straße.mkv', 'İstanbul.mkv', 'ﬁlm.mkv', 'real.mkv', 'a "quote" [1].mkv']
        paths = [str(self.base / 'Folder' / name) for name in names]
        paths += [str(self.base / 'link' / 'Film.mkv'), str(self.base / 'alias.mkv'), str(self.base / 'missing' / 'x.mkv')]
        self.assertEqual(self.run_once('keys', *paths), [file_claims.key(path) for path in paths])

    def test_a_claim_held_by_the_app_stops_the_worker_and_the_other_way_round(self):
        source = self.base / 'film.mkv'
        source.touch()
        claims = file_claims.folder()
        app = self.start('hold', claims, 'app-launch', 2, source, 'source')
        self.assertEqual(self.line(app), 'held')
        with self.assertRaises(file_claims.ClaimedElsewhere) as refused:
            with file_claims.claim([source], 'source', 'a remux'):
                pass
        self.assertEqual(str(refused.exception), 'This file (film.mkv) is being used by MeedyaMuxer copy 2 (a join). '
                         'Nothing was changed. Try again when that job has finished.')
        # The same copy's own worker carries on.
        with patch.dict(os.environ, {'MEEDYA_INSTANCE': 'app-launch'}):
            with file_claims.claim([source], 'source', 'a remux'):
                pass
        app.stdin.write('release\n')
        app.stdin.flush()
        self.assertEqual(self.line(app), 'released')
        with file_claims.claim([source], 'output', 'a remux'):
            other = self.start('hold', claims, 'other-launch', 3, source, 'source')
            self.assertEqual(self.line(other), 'The name film.mkv is being used by another MeedyaMuxer job. '
                             'Nothing was changed. Choose another name.')


if __name__ == '__main__':
    unittest.main()
