# Moving into Applications/MeedyaSuite (D-140), run only on a made-up Applications folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/install_place_check.swift is built with src/InstallPlace.swift and run on folders inside this test's own scratch
folder. This test refuses to run it anywhere else, and source checks hold that the check never names the app's real
Applications folder or the live system (which would use the real Trash). The app is never launched. HOME and TMPDIR must
be scratch folders when this runs. Skipped without swiftc."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preference_guard

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
PLACE = (SRC / 'InstallPlace.swift').read_text(encoding='utf-8')
CHECK = (ROOT / 'tests' / 'install_place_check.swift').read_text(encoding='utf-8')


def refuse_unless_scratch(folder, scratch):
    """The fake Applications folder must resolve to somewhere inside this test's own scratch folder."""
    resolved, base = Path(folder).resolve(), Path(scratch).resolve()
    if base not in resolved.parents or resolved == Path('/Applications') or Path('/Applications') in resolved.parents:
        raise RuntimeError(f'refusing to run: {resolved} is not inside the scratch folder {base}')
    return resolved


class Source(unittest.TestCase):
    def test_only_this_runs_own_unfinished_copy_is_ever_removed(self):
        self.assertEqual(PLACE.count('removeItem'), 1)
        clean = PLACE[PLACE.index('private static func removeOwnCopy'):PLACE.index('/// Install by copying')]
        self.assertIn('there.st_dev == made.st_dev, there.st_ino == made.st_ino', clean)
        self.assertIn('removeItem(at: copy)', clean)
        self.assertNotIn('rm ', PLACE)
        self.assertNotIn('unlink', PLACE)
        self.assertNotIn('replaceItem', PLACE)
        # Otherwise only empty folders this run made a moment before.
        self.assertIn('if made { _ = rmdir(path(suite)) }', PLACE)
        self.assertIn('if madeSuite { _ = rmdir(path(suite)) }', PLACE)

    def test_the_real_applications_folder_is_written_in_one_place(self):
        self.assertEqual(PLACE.count('/Applications'), 1)
        self.assertIn('static let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)', PLACE)

    def test_the_move_never_overwrites_and_never_asks_for_a_password(self):
        self.assertIn('RENAME_EXCL', PLACE)
        self.assertIn('RENAME_SWAP', PLACE)
        for forbidden in ('osascript', 'NSAppleScript', 'AuthorizationExecute', 'copyItem', '.moveItem(', 'xattr -',
                          '/usr/bin/xattr', '--noqtn'):
            self.assertNotIn(forbidden, PLACE)
        # The only program run is Apple's copy tool, and quarantine is changed in one way only (D-145).
        self.assertEqual(PLACE.count('Process()'), 1)
        self.assertIn('URL(fileURLWithPath: "/usr/bin/ditto")', PLACE)
        self.assertEqual(PLACE.count('quarantineProperties = nil'), 1)
        self.assertNotIn('removexattr', PLACE)
        install = PLACE[PLACE.index('static func install(bundle'):PLACE.index('/// The disk image to offer')]
        self.assertLess(install.index('whyNot(copy'), install.index('releaseQuarantine(copy)'))
        self.assertIn('hasPrefix("/Volumes/")', PLACE)
        self.assertIn('contains("/AppTranslocation/")', PLACE)

    def test_the_check_never_uses_the_real_folder_or_the_live_system(self):
        code = '\n'.join(line.split('//')[0] for line in CHECK.splitlines())
        for forbidden in ('InstallPlace.applications', 'InstallSystem.live', '.live', 'trashItem'):
            self.assertNotIn(forbidden, code)
        # The only mentions of the real folder are the refusals.
        for line in code.splitlines():
            if '"/Applications' in line:
                self.assertIn('resolved', line)

    def test_the_refusal_refuses(self):
        with tempfile.TemporaryDirectory() as scratch:
            self.assertTrue(refuse_unless_scratch(Path(scratch, 'root'), scratch))
            for bad in ('/Applications', '/Applications/MeedyaSuite', scratch, str(Path(scratch).parent)):
                with self.assertRaises(RuntimeError):
                    refuse_unless_scratch(bad, scratch)
            Path(scratch, 'link').symlink_to('/Applications')
            with self.assertRaises(RuntimeError):
                refuse_unless_scratch(Path(scratch, 'link'), scratch)

    def test_the_app_offers_at_launch_and_from_settings_and_never_while_busy(self):
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        launch = app[app.index('func applicationDidFinishLaunching'):]
        self.assertIn('InstallAlerts.atLaunch()', launch[:400])
        for needed in ('"Install"', '"Not Now"', '"Eject the MeedyaMuxer disk afterwards"', 'pendingInstallOffer',
                       'NSApp.activate', 'Button("Install into Applications/MeedyaSuite…")', 'Button("Look for Other Copies…")',
                       'unmountAndEjectDevice', 'configuration.environment = environment'):
            self.assertIn(needed, app)
        for needed in ('installMoveBlocker', 'ChapterEditorModel.unsavedWork.dirty', 'func mayMoveNow() -> Bool',
                       'createsNewApplicationInstance = true', '"Don\'t ask again"', '"Keep Here"', '"Move to Trash"', '"Keep It"',
                       '"Replace the Older Copy"', '"Open That Copy"', '"Open the Newer Copy"', '"Show in Finder"',
                       'Button("Move into Applications/MeedyaSuite…")', 'InstallAlerts.offerMove(asked: true)'):
            self.assertIn(needed, app)
        self.assertEqual(app.count('InstallPlace.move('), 0, 'the move is made only through InstallFlow')

    def test_the_mover_is_built_into_the_app(self):
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        self.assertIn('"$sources/InstallPlace.swift"', line)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Moves(unittest.TestCase):
    def test_the_rules_the_move_and_the_questions(self):
        with tempfile.TemporaryDirectory() as holder:
            scratch = Path(holder).resolve()
            program = scratch / 'install-place-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(scratch / 'cache'),
                 str(SRC / 'AppIdentity.swift'), str(SRC / 'SettingsStore.swift'), str(SRC / 'InstallPlace.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'install_place_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            root = scratch / 'root'
            root.mkdir()
            ran = preference_guard.run(self, [program, refuse_unless_scratch(root, scratch)], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)

    def test_the_check_itself_refuses_the_real_folder(self):
        with tempfile.TemporaryDirectory() as holder:
            scratch = Path(holder).resolve()
            program = scratch / 'install-place-check'
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(scratch / 'cache'), str(SRC / 'AppIdentity.swift'), str(SRC / 'SettingsStore.swift'),
                 str(SRC / 'InstallPlace.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 str(ROOT / 'tests' / 'install_place_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            (scratch / 'link').symlink_to('/Applications')
            for bad in ('/Applications', '/', str(scratch / 'link')):
                ran = subprocess.run([str(program), bad], capture_output=True, text=True, timeout=60)
                self.assertEqual(ran.returncode, 2, bad)
                self.assertIn('refused', ran.stdout)


if __name__ == '__main__':
    unittest.main()
