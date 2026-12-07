# Moving into Applications/MeedyaSuite (D-140), run only on a made-up Applications folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/install_place_check.swift is built with src/InstallPlace.swift and run on folders inside this test's own scratch
folder. This test refuses to run it anywhere else, and source checks hold that the check never names the app's real
Applications folder or the live system (which would use the real Trash). The app is never launched. HOME and TMPDIR must
be scratch folders when this runs. Skipped without swiftc."""
# Standard library imports: Path for file paths, re (unused here), shutil to find swiftc, subprocess to build and run the Swift check,
# sys for the import path, tempfile for scratch folders, unittest as the framework.
from pathlib import Path
# NOTE: re is imported but never used in this file (dead import); left alone because only comments may change.
import re
# shutil.which finds the swiftc compiler on the PATH.
import shutil
# subprocess runs uname, the Swift compiler and the compiled check program.
import subprocess
# sys.path is edited next so preference_guard can be imported.
import sys
# tempfile makes the scratch folders the move check is allowed to touch.
import tempfile
# unittest supplies TestCase and the skip decorator.
import unittest

# Put the tests folder on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard runs a program with a scratch HOME and checks it did not touch the real preferences.
import preference_guard

# ROOT is the repository folder (two levels up from this file).
ROOT = Path(__file__).resolve().parents[1]
# SRC is the folder with the app's Swift and Python sources.
SRC = ROOT / 'src'
# Path of the Swift compiler, or None; the building tests are skipped when it is missing.
SWIFTC = shutil.which('swiftc')
# The build script's text, read so a test can check which files the app is built from.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# The machine type (arm64 or x86_64), used to pick the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# The text of the Swift file that moves the app into Applications/MeedyaSuite; the source tests search it.
PLACE = (SRC / 'InstallPlace.swift').read_text(encoding='utf-8')
# The text of the Swift check program that is built and run against a fake Applications folder.
CHECK = (ROOT / 'tests' / 'install_place_check.swift').read_text(encoding='utf-8')


# Safety guard: return the resolved folder only if it lies inside the scratch folder, otherwise raise RuntimeError.
def refuse_unless_scratch(folder, scratch):
    """The fake Applications folder must resolve to somewhere inside this test's own scratch folder."""
    # Resolve both paths (follow symbolic links) so a link to /Applications cannot hide.
    resolved, base = Path(folder).resolve(), Path(scratch).resolve()
    # Refuse if the folder is not below the scratch folder, or is /Applications itself or anything below it.
    if base not in resolved.parents or resolved == Path('/Applications') or Path('/Applications') in resolved.parents:
        # Stop the test with a message naming both folders.
        raise RuntimeError(f'refusing to run: {resolved} is not inside the scratch folder {base}')
    # Safe: hand back the resolved path.
    return resolved


# Tests that read InstallPlace.swift and the app source as text. They protect the safety rules of the mover (D-140):
# it removes only its own unfinished copy, writes the real Applications path in one place, never overwrites, and never asks for a password.
class Source(unittest.TestCase):
    # Scenario: the only file removal in the mover is of the copy this run just made, checked by device and inode numbers. A failure means the mover could delete somebody else's files.
    def test_only_this_runs_own_unfinished_copy_is_ever_removed(self):
        # There is exactly one removal call in the whole file.
        self.assertEqual(PLACE.count('removeItem'), 1)
        # Cut out the removeOwnCopy function text (up to the next documented function).
        clean = PLACE[PLACE.index('private static func removeOwnCopy'):PLACE.index('/// Install by copying')]
        # The function removes only if the item still has the same device and inode as the copy it made.
        self.assertIn('there.st_dev == made.st_dev, there.st_ino == made.st_ino', clean)
        # The removal is of that copy path.
        self.assertIn('removeItem(at: copy)', clean)
        # No shell 'rm' command is used.
        self.assertNotIn('rm ', PLACE)
        # No unlink call is used.
        self.assertNotIn('unlink', PLACE)
        # No replaceItem call (which can delete the old item) is used.
        self.assertNotIn('replaceItem', PLACE)
        # Otherwise only empty folders this run made a moment before.
        # Only empty folders this run just made are removed, with rmdir (which fails on a non-empty folder).
        self.assertIn('if made { _ = rmdir(path(suite)) }', PLACE)
        # The same rule on the second place that tidies up the suite folder.
        self.assertIn('if madeSuite { _ = rmdir(path(suite)) }', PLACE)

    # Scenario: the text '/Applications' appears once, in one constant. A failure means the real folder is named in a second place, which makes a test mistake easier.
    def test_the_real_applications_folder_is_written_in_one_place(self):
        # Exactly one mention.
        self.assertEqual(PLACE.count('/Applications'), 1)
        # It is the named constant.
        self.assertIn('static let applications = URL(fileURLWithPath: "/Applications", isDirectory: true)', PLACE)

    # Scenario: the move uses the atomic exclusive-rename flags, runs only Apple's ditto copy tool, and never uses scripting or password prompts. A failure means the mover could overwrite an app or prompt for a password.
    def test_the_move_never_overwrites_and_never_asks_for_a_password(self):
        # RENAME_EXCL makes the rename fail if the target already exists.
        self.assertIn('RENAME_EXCL', PLACE)
        # RENAME_SWAP exchanges two items in one step, used when replacing an older copy.
        self.assertIn('RENAME_SWAP', PLACE)
        # Things that would ask for a password or bypass checks must not appear.
        for forbidden in ('osascript', 'NSAppleScript', 'AuthorizationExecute', 'copyItem', '.moveItem(', 'xattr -',
                          '/usr/bin/xattr', '--noqtn'):
            # Each forbidden text is absent.
            self.assertNotIn(forbidden, PLACE)
        # The only program run is Apple's copy tool, and quarantine is changed in one way only (D-145).
        # Exactly one external process is started (D-145: quarantine is changed in one way only).
        self.assertEqual(PLACE.count('Process()'), 1)
        # And it is Apple's ditto copy tool.
        self.assertIn('URL(fileURLWithPath: "/usr/bin/ditto")', PLACE)
        # The quarantine flag is cleared in one place only.
        self.assertEqual(PLACE.count('quarantineProperties = nil'), 1)
        # No other way of removing extended attributes is used.
        self.assertNotIn('removexattr', PLACE)
        # Cut out the install function text.
        install = PLACE[PLACE.index('static func install(bundle'):PLACE.index('/// The disk image to offer')]
        # The copy must be checked (whyNot) before its quarantine flag is released.
        self.assertLess(install.index('whyNot(copy'), install.index('releaseQuarantine(copy)'))
        # The mover recognises an app still on a mounted disk image.
        self.assertIn('hasPrefix("/Volumes/")', PLACE)
        # And an app that macOS has run from a read-only translocation copy.
        self.assertIn('contains("/AppTranslocation/")', PLACE)

    # Scenario: the Swift check program never names the real folder or the live system. A failure means a check run could move or trash real files.
    def test_the_check_never_uses_the_real_folder_or_the_live_system(self):
        # Strip Swift line comments so only code is searched.
        code = '\n'.join(line.split('//')[0] for line in CHECK.splitlines())
        # Names that would reach the real Applications folder, the live system or the real Trash.
        for forbidden in ('InstallPlace.applications', 'InstallSystem.live', '.live', 'trashItem'):
            # None may appear in the code.
            self.assertNotIn(forbidden, code)
        # The only mentions of the real folder are the refusals.
        # Look at every code line.
        for line in code.splitlines():
            # A line that mentions the real folder.
            if '"/Applications' in line:
                # It must be one of the refusals, which compare the resolved path.
                self.assertIn('resolved', line)

    # Scenario: the guard accepts a folder inside the scratch folder and rejects /Applications, its children, the scratch folder itself, its parent and a symlink to /Applications. A failure means the safety net has a hole.
    def test_the_refusal_refuses(self):
        # A scratch folder that is deleted at the end of the with-block.
        with tempfile.TemporaryDirectory() as scratch:
            # A folder below the scratch folder is accepted (returns a non-empty path).
            self.assertTrue(refuse_unless_scratch(Path(scratch, 'root'), scratch))
            # Four places that must be rejected.
            for bad in ('/Applications', '/Applications/MeedyaSuite', scratch, str(Path(scratch).parent)):
                # Each must raise.
                with self.assertRaises(RuntimeError):
                    # Run the guard.
                    refuse_unless_scratch(bad, scratch)
            # Make a symbolic link inside the scratch folder that points at the real folder.
            Path(scratch, 'link').symlink_to('/Applications')
            # Resolving the link must expose the real target and be rejected.
            with self.assertRaises(RuntimeError):
                # Run the guard on the link.
                refuse_unless_scratch(Path(scratch, 'link'), scratch)

    # Scenario: the app source offers the install at launch and from Settings, and never while work is unsaved or a job is busy. A failure means a move could happen at a bad moment or the offer is lost.
    def test_the_app_offers_at_launch_and_from_settings_and_never_while_busy(self):
        # The whole app source as text.
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # Everything from the launch handler onwards.
        launch = app[app.index('func applicationDidFinishLaunching'):]
        # The launch offer is made near the start of the launch handler.
        self.assertIn('InstallAlerts.atLaunch()', launch[:400])
        # Button titles and calls the install offer needs.
        for needed in ('"Install"', '"Not Now"', '"Eject the MeedyaMuxer disk afterwards"', 'pendingInstallOffer',
                       'NSApp.activate', 'Button("Install into Applications/MeedyaSuite…")', 'Button("Look for Other Copies…")',
                       'unmountAndEjectDevice', 'configuration.environment = environment'):
            # Each must be present in the app source.
            self.assertIn(needed, app)
        # Guards and button titles for the move, the busy blocker and the older-copy questions.
        for needed in ('installMoveBlocker', 'ChapterEditorModel.unsavedWork.dirty', 'func mayMoveNow() -> Bool',
                       'createsNewApplicationInstance = true', '"Don\'t ask again"', '"Keep Here"', '"Move to Trash"', '"Keep It"',
                       '"Replace the Older Copy"', '"Open That Copy"', '"Open the Newer Copy"', '"Show in Finder"',
                       'Button("Move into Applications/MeedyaSuite…")', 'InstallAlerts.offerMove(asked: true)'):
            # Each must be present.
            self.assertIn(needed, app)
        # The app never calls the mover directly; the move goes through InstallFlow only.
        self.assertEqual(app.count('InstallPlace.move('), 0, 'the move is made only through InstallFlow')

    # Scenario: the app compile line in BuildApp.command includes InstallPlace.swift. A failure means the mover is not part of the built app.
    def test_the_mover_is_built_into_the_app(self):
        # Find the compile line that builds the app (it mentions the main file and -o).
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # InstallPlace.swift must be on that line.
        self.assertIn('"$sources/InstallPlace.swift"', line)


# Tests that build and run the real Swift check on a fake Applications folder. Skipped without swiftc.
# They protect the move rules end to end; a failure means the mover or its questions misbehave.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Moves(unittest.TestCase):
    # Scenario: compile the mover with its check program and run it against a scratch folder; it must print DONE and exit 0. A failure means a move rule is broken (see the check's own output).
    def test_the_rules_the_move_and_the_questions(self):
        # Scratch folder holding the compiled program and the fake Applications folder.
        with tempfile.TemporaryDirectory() as holder:
            # Resolve it so comparisons with the guard are exact.
            scratch = Path(holder).resolve()
            # Where the compiled check will be written.
            program = scratch / 'install-place-check'
            # Compile with swiftc through xcrun: the app files the mover needs plus the check program, for this machine's architecture, with a private module cache.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(scratch / 'cache'),
                 str(SRC / 'AppIdentity.swift'), str(SRC / 'SettingsStore.swift'), str(SRC / 'InstallPlace.swift'),
                 str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'install_place_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # Compilation must succeed; the last 3000 characters of the error are shown if not.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # The made-up Applications folder.
            root = scratch / 'root'
            # Create it.
            root.mkdir()
            # Run the check with the guarded folder and a scratch HOME; the guard refuses a folder outside the scratch area first.
            ran = preference_guard.run(self, [program, refuse_unless_scratch(root, scratch)], timeout=120)
            # The check must exit 0; its output is shown if not.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # It prints DONE only when every case ran.
            self.assertIn('DONE', ran.stdout)

    # Scenario: the compiled check program itself refuses /Applications, /, and a symlink to /Applications (exit code 2, 'refused'). A failure means the check could be pointed at real files.
    def test_the_check_itself_refuses_the_real_folder(self):
        # Scratch folder for the build.
        with tempfile.TemporaryDirectory() as holder:
            # Resolve it.
            scratch = Path(holder).resolve()
            # Where the compiled check is written.
            program = scratch / 'install-place-check'
            # Compile the same program (without an explicit target).
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(scratch / 'cache'), str(SRC / 'AppIdentity.swift'), str(SRC / 'SettingsStore.swift'),
                 str(SRC / 'InstallPlace.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 str(ROOT / 'tests' / 'install_place_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # Compilation must succeed.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # A symbolic link to the real Applications folder, to check the check resolves links.
            (scratch / 'link').symlink_to('/Applications')
            # Three unsafe arguments.
            for bad in ('/Applications', '/', str(scratch / 'link')):
                # Run the program directly with the unsafe folder; a 60 second cap stops a hang.
                ran = subprocess.run([str(program), bad], capture_output=True, text=True, timeout=60)
                # Exit code 2 means refused.
                self.assertEqual(ran.returncode, 2, bad)
                # And it says so.
                self.assertIn('refused', ran.stdout)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
