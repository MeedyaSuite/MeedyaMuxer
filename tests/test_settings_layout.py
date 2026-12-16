# The Settings window is one size for every section and its pages fit it (D-180).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""tests/settings_layout_check.swift is built with src/apple/SettingsLayout.swift as main.swift. It hosts the real Settings shell
(the sidebar and the page frame) in windows that are never ordered front, once per section, with a short page and with a
page far taller than the window, and checks that the window asks for the same size every time. It also asks a page of the
hardest controls (long toggle and picker labels, a long note) how much width it needs at the opening width and at the
smallest width, and fails if it needs more than the page has. The pages of the app itself are private views in the app's
file and cannot be hosted here, so the source checks below hold them to the same pattern: every section is built on
SettingsPage, none sets its own width, and the window is never given a different size per tab.

Set MEEDYA_LAYOUT_PICTURES to an existing folder to also save a picture of each window. Nothing was dragged or clicked.
HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# os reads the MEEDYA_LAYOUT_PICTURES environment variable.
import os
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# re searches the Swift source text with regular expressions.
import re
# shutil.which finds swiftc on the search path.
import shutil
# subprocess runs the Swift compiler and the program it builds.
import subprocess
# sys: edits the import search path and writes progress to standard error.
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# tempfile: scratch folder for the build.
import tempfile
# unittest: the standard test framework.
import unittest

# The repository root (one level above tests/).
ROOT = Path(__file__).resolve().parents[1]
# Put tests/ on the path so the shared helper below can be imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that runs a program while keeping the real user preferences untouched.
import preference_guard

# Folder of the app's Swift sources.
SRC = ROOT / 'src'
# Path of swiftc, or None when the Swift compiler is missing (the second class is then skipped).
SWIFTC = shutil.which('swiftc')
# Machine architecture name (arm64 or x86_64) taken from uname -m, used in the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
# Text of the app file that holds the Settings scene and most pages.
APP = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Text of the shared Settings layout file (sections, page frame, window size).
LAYOUT = (SRC / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8')
# Text of the build script, to confirm the layout file is compiled into the app.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# Protects the Settings layout rules (D-180) by reading the Swift source as text: every section uses the shared page,
# no page sets its own width, and the window has a single size. A failure means someone broke the pattern that keeps
# the Settings window the same size on every tab.
class SourceRules(unittest.TestCase):
    # Scenario: scan the layout check program for calls that would raise or activate a window. Failure: running the
    # check would steal focus from whatever the person is doing, or block on a modal dialog.
    def test_the_check_never_brings_a_window_forward(self):
        # Read the Swift test program's source.
        text = (ROOT / 'tests' / 'settings_layout_check.swift').read_text(encoding='utf-8')
        # Each of these AppKit calls would bring a window to the front or block waiting for the user.
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            # None may appear anywhere in the program.
            self.assertNotIn(forbidden, text)
        # The program must also tell macOS it is a background-only app, so no Dock icon appears.
        self.assertIn('setActivationPolicy(.prohibited)', text)

    # Scenario: take the section names from the SettingsSection enum and look each one up in the app. Failure: a
    # section is added without a page, or its page has no title built from the shared pattern (or two pages claim
    # the same section).
    def test_every_section_has_a_page_built_on_the_shared_page(self):
        # Names between "case general" and "var id" in the enum; the first word match is the keyword "case", so [1:] drops it.
        names = re.findall(r'\b(\w+)\b', LAYOUT[LAYOUT.index('case general'):LAYOUT.index('var id')])[1:]
        # There must be exactly 11 sections; the second argument prints the names if the count is wrong.
        self.assertEqual(len(names), 11, names)
        # The Settings scene body, from its opening line to the end of the file.
        scene = APP[APP.index('        Settings {'):]
        # Check every section in turn.
        for name in names:
            # The scene must have a switch branch for the section.
            self.assertIn(f'case .{name}:', scene, name)
            # Its title must be used by exactly one page, searching the app file and the two other files that hold pages.
            self.assertEqual(len(re.findall(rf'SettingsSection\.{name}\.title', APP + (SRC / 'apple' / 'OutputNameViews.swift').read_text(encoding='utf-8')
                                            + (SRC / 'apple' / 'CatalogSettings.swift').read_text(encoding='utf-8'))), 1, name)

    # Scenario: look for fixed widths, extra padding and tab controls in the Settings code. Failure: a page sets its
    # own size, so the window would resize between sections, which D-180 forbids.
    def test_no_page_sets_its_own_width_or_uses_a_tab_bar(self):
        # The Settings pages in the app file: from the first page's doc comment to the app title constant.
        settings = APP[APP.index('/// Lets the user set the starting subtitle'):APP.index('private let appTitle')]
        # Fixed width, hand-made padding and tab bars are all banned.
        for forbidden in ('.frame(width:', '.padding(20)', '.tabItem', 'TabView'):
            # Not in the page code...
            self.assertNotIn(forbidden, settings)
            # ...and not anywhere in the Settings scene either.
            self.assertNotIn(forbidden, APP[APP.index('        Settings {'):])
        # The two other files that hold Settings pages.
        for name in ('OutputNameViews.swift', 'CatalogSettings.swift'):
            # Read the file.
            text = (SRC / src_folder(name) / name).read_text(encoding='utf-8')
            # These two widths were used by the old fixed-size pages.
            self.assertNotIn('.frame(width: 420', text)
            self.assertNotIn('.frame(width: 520', text)

    # Scenario: pin the lines that give the window one ideal size and a minimum, and that the build compiles the file.
    # Failure: window sizing is changed per tab, or the layout file is left out of the build so the app does not link.
    def test_the_window_has_one_size_and_the_new_file_is_built(self):
        # The ideal width and height come from one shared constant each.
        self.assertIn('idealWidth: SettingsLayout.width', LAYOUT)
        self.assertIn('idealHeight: SettingsLayout.height', LAYOUT)
        # The sheet may be resized but not below the shared minimum.
        self.assertIn('.resizableSheet(minWidth: SettingsLayout.minimumWidth', LAYOUT)
        # The window may only grow from its content's minimum size...
        self.assertIn('.windowResizability(.contentMinSize)', APP)
        # ...and must not be locked to the content size, which would make it change per tab.
        self.assertNotIn('.windowResizability(.contentSize)', APP)
        # BuildApp.command must list the layout file among the sources it compiles.
        self.assertIn('"$apple_src/SettingsLayout.swift"', BUILD)
        # The Settings window carries the Guide button that opens the "Settings" help topic.
        self.assertIn('GuideButton(topic: "Settings")', APP)

    # Scenario: pin the information-button popover and one long explanation text. Failure: long notes are put back
    # inline, which widens pages beyond the fixed window.
    def test_long_explanations_are_kept_behind_an_information_button(self):
        # The text of one long explanation is passed as a "detail" argument, not shown inline.
        self.assertIn('detail: "While a join, remux, export, save', APP)
        # The layout file shows details in a popover that is controlled by a "showing" state variable.
        self.assertIn('.popover(isPresented: $showing', LAYOUT)
        # And labels the button with the help text "More about this setting".
        self.assertIn('More about this setting', LAYOUT)


# Protects the real, measured behaviour: a compiled Swift program hosts the actual Settings shell and reports that every
# section asks for the same window size and that the hardest page fits. Skipped without swiftc. A failure means the
# window size changes between sections or a page needs more width than the window gives it.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealShell(unittest.TestCase):
    # Scenario: compile settings_layout_check.swift together with the layout sources, run it, and require its last
    # line to be PASSED. Failure: the build breaks (the compiler output tail is shown) or the program reports a size
    # or width problem (its output is shown).
    def test_the_window_is_the_same_size_for_every_section_and_pages_fit(self):
        # Scratch folder for the build, removed at the end.
        with tempfile.TemporaryDirectory() as holder:
            # Resolved so symbolic links in the temporary path do not confuse the compiler.
            root = Path(holder).resolve()
            # Swift treats a file named main.swift as the program entry point, so the check is copied under that name.
            (root / 'main.swift').write_text((ROOT / 'tests' / 'settings_layout_check.swift').read_text(encoding='utf-8'),
                                             encoding='utf-8')
            # Where the compiled program will be written.
            program = root / 'settings-layout-check'
            # Compile with Swift 5 language mode, warnings hidden, a scratch module cache, the three source files
            # the check needs plus main.swift. Allow 15 minutes for a cold build.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-suppress-warnings', '-target', f'{ARCH}-apple-macos13.0',
                 '-module-cache-path', str(root / 'cache'), str(SRC / 'apple' / 'SettingsLayout.swift'), str(SRC / 'apple' / 'ResizableSheet.swift'),
                 str(SRC / 'apple' / 'SettingsStore.swift'), str(root / 'main.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # Exit code 0 means it compiled; otherwise show the last 3000 characters of the compiler messages.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # The command to run: just the program.
            command = [str(program)]
            # Optional folder where the program saves a picture of each window.
            pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
            # Only pass it when it is set.
            if pictures:
                # The program takes the folder as its single argument.
                command.append(pictures)
            # Run it under the preference guard, with a 400 second limit.
            done = preference_guard.run(self, command, timeout=400)
            # Echo the MEASURED lines (the sizes it saw) to the test log so they can be read afterwards.
            sys.stderr.write(''.join(line + '\n' for line in done.stdout.splitlines() if line.startswith('MEASURED')))
            # The program must exit 0; on failure show its whole output and the tail of its error text.
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
            # Its final output line must be exactly PASSED.
            self.assertEqual(done.stdout.strip().splitlines()[-1], 'PASSED', done.stdout)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
