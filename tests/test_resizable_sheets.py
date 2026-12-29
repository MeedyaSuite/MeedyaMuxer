# Every sheet of the app can be resized, or is on a list that says why not (D-136).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is Swift and is not launched here, so no window was dragged. What is checked: the sizing rules run
(tests/sheet_size_check.swift, built with src/apple/ResizableSheet.swift, no window), and a source-level inventory. Every
`.sheet(` in src/*.swift must show a view that uses `.resizableSheet(`, and every other kind of secondary window
(`.popover(`, `NSAlert`, `Settings`, `Window(`) must be on the exceptions list below with its reason, so a new sheet
cannot silently stay a fixed size. The human click-through is the checklist in docs/plans/run-plan.md and its tracker issue.

HOME and TMPDIR must be scratch folders when this runs. The sizing check needs swiftc."""
# Path gives object-style file paths.
from pathlib import Path
# re does the pattern matching over the Swift source text.
import re
# shutil.which finds the swiftc compiler.
import shutil
# subprocess runs uname and the Swift compiler.
import subprocess
# sys is used to extend the import path.
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# tempfile gives a throw-away folder for the compiled check program.
import tempfile
# unittest is the standard test framework.
import unittest

# Put tests/ on the import path so preference_guard imports by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard runs a program and proves it left no preference files behind.
import preference_guard

# Repository root: this file is tests/<name>.py, so parents[1] is the folder above tests/.
ROOT = Path(__file__).resolve().parents[1]
# The Swift source folder, searched as text.
SRC = ROOT / 'src'
# Location of the Swift compiler, or None; the sizing check is skipped without it.
SWIFTC = shutil.which('swiftc')
# Text of the build script, searched to prove the modifier file is compiled into the app.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# The machine's CPU type (for example arm64), used to pick the compile target.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()

# Sheets: the view each one shows, and the autosave name it must use. The autosave name is the key under which the
# sheet's size is remembered between launches.
SHEETS = {
    'ChapterEditorView': 'chapterEditor',
    'DiscSheet': 'discSheet',
    'BlackBarsSheet': 'blackBars',
    'BlackBarsInVideoSheet': 'blackBarsInVideo',
    'ChapterBulkSheet': 'chapterBulk',
    'EditionFilterSheet': 'editionFilter',
    'SuggestChaptersSheet': 'suggestChapters',
    'TrimPlayerView': 'trimPlayer',
    'QueueFileEditor': 'queueFileOptions',
    'UseForOtherFilesSheet': 'useForOtherFiles',
    'CatalogQuestionSheet': 'catalogQuestion',
    'JoinReviewSheet': 'joinReview',
    'LayoutFixSheet': 'layoutFix',
    'DiscSheet': 'discSheet',
}

# A sheet's view that only wraps another view: the wrapped view carries the modifier. Here ChapterEditorView is only a shell and
# ChapterEditorBody holds the .resizableSheet( call, so the checks look inside the body.
CARRIED_BY = {'ChapterEditorView': 'ChapterEditorBody'}

# Windows that stay fixed or are not ours to resize: (file, token) -> reason. The count of each token in the file is checked.
EXCEPTIONS = {
    # Each entry: the source file, the token to count, and (why it stays fixed, how many times the token must appear).
    ('ChapterEditor.swift', '.popover('): ('the language tag picker is a popover; macOS popovers cannot be resized', 1),
    ('PropertiesView.swift', '.popover('): ('the small Properties popover (every source of a fact) sizes itself to its text; macOS popovers cannot be resized', 1),
    ('LossNotice.swift', 'NSAlert()'): ('the detail list is the accessory of a system alert, which cannot be resized', 2),
    ('MacRemuxHelperApp.swift', 'Settings {'): ('the Settings scene is resizable and remembers its size through SettingsShell (.resizableSheet, D-180, tests/test_settings_layout.py); the second match is the word inside getNotificationSettings (join alerts, D-538)', 2),
}
# Scenes that are already resizable windows of their own (their frames have flexible minimum sizes); the value is the file that declares each.
RESIZABLE_WINDOWS = {'Window(InstanceSlots.windowTitle(appTitle, number: ThisCopy.number), id: "main")': 'MacRemuxHelperApp.swift',
                     'Window("MeedyaMuxer Guide", id: GuideSelection.window)': 'MacRemuxHelperApp.swift',
                     # The Run Log window (b110, D-560): a minimum size only, so it grows and shrinks freely.
                     'Window("Run Log", id: RunLogDockRules.windowID)': 'MacRemuxHelperApp.swift'}


# Reads one Swift source file from src/ as text. Input: the file name. Raises FileNotFoundError if it is missing.
def source(name):
    # read_text with UTF-8 so non-ASCII characters in Swift strings read correctly.
    return (SRC / src_folder(name) / name).read_text(encoding='utf-8')


# Reads every .swift file in src/. Output: {file name: text}.
def all_sources():
    # Dictionary comprehension over the glob of Swift files.
    return {path.name: path.read_text(encoding='utf-8') for path in (SRC / 'apple').glob('*.swift')}


# Finds the matching closing brace for the opening brace at index start by counting nesting depth. Raises AssertionError
# when the braces never balance. It does not understand braces inside strings or comments, which is fine for this source.
def balanced(text, start):
    """The text from the opening brace at `start` to its closing brace."""
    # How many braces are currently open.
    depth = 0
    # Walk the characters from the opening brace.
    for index in range(start, len(text)):
        # An opening brace goes one level deeper.
        if text[index] == '{':
            depth += 1
        # A closing brace comes back out one level.
        elif text[index] == '}':
            depth -= 1
            # Back at zero means this is the matching brace.
            if depth == 0:
                # Include both braces.
                return text[start:index + 1]
    # Ran out of text with braces still open.
    raise AssertionError('unbalanced braces')


# Finds the body text of `struct <name> ... { ... }` in any Swift source file. Raises AssertionError if no such struct exists.
def struct_text(name):
    # Try each Swift file in turn.
    for text in all_sources().values():
        # Regex: the word struct, the name, anything that is not an opening brace (conformances), then the brace.
        found = re.search(rf'\bstruct {name}\b[^{{]*\{{', text)
        # The match ends just after the opening brace.
        if found:
            # Return from that brace to its partner.
            return balanced(text, found.end() - 1)
    # No file declares it.
    raise AssertionError(f'struct {name} not found')


# Reads which view each `.sheet(` call in a piece of Swift text shows. Inputs: text, and where (a file name for messages).
# Output: list of view names in order. Raises AssertionError when a sheet has no content closure or shows a view whose name
# does not end in View, Sheet or Editor. Handles the different ways Swift lets a sheet call be written (see the docstring).
def find_sheet_views(text, where='source'):
    """The name of the view each `.sheet(` call shows. Any layout of the call is read: split over lines, a binding with
    brackets, the `content:` label, no space after `isPresented:`, a trailing closure with or without `x in`."""
    # The names found, in the order the sheets appear.
    views = []
    # Every place the text calls .sheet( (the dot and bracket are escaped in the regex).
    for found in re.finditer(r'(?<![A-Za-z0-9_])\.sheet\(', text):  # not a method such as LayoutFix.sheet(scan)
        # Skip to the closing bracket of the call, counting brackets, so a binding such as $a[0] does not end it early.
        depth, index = 1, found.end()
        # Walk forward until the bracket count returns to zero.
        while index < len(text) and depth:
            # dict.get gives +1 for '(' , -1 for ')' and 0 for every other character.
            depth += {'(': 1, ')': -1}.get(text[index], 0)
            # Next character.
            index += 1
        # What follows the call: a trailing closure starts with an opening brace.
        rest = text[index:]
        # No brace right after the call means the closure was passed inside the brackets with a content: label.
        content_label = re.match(r'\s*\{', rest) is None
        # The two layouts need different ways to find the closure.
        if content_label:
            # `.sheet(isPresented: $x, content: { ... })`: the closure is inside the brackets.
            block_start = text.find('{', found.end(), index)
            # No brace anywhere inside the call.
            if block_start < 0:
                raise AssertionError(f'{where}: a sheet has no content closure')
            # The closure's text.
            block = balanced(text, block_start)
        # Trailing closure form.
        else:
            # The first brace after the call opens the closure.
            block = balanced(text, index + rest.index('{'))
        # The first capitalised name ending in View, Sheet or Editor followed by a bracket is the view shown.
        shown = re.search(r'\b([A-Z][A-Za-z]+(?:View|Sheet|Editor))\(', block)
        # A sheet showing something this pattern cannot name would escape the inventory, so fail loudly.
        if shown is None:
            raise AssertionError(f'{where}: a sheet shows a view this test cannot name')
        # Keep the name.
        views.append(shown.group(1))
    # All sheets of this text.
    return views


# Class: the source-level inventory of secondary windows (D-136). It protects the rule that no sheet silently stays a
# fixed size: every sheet uses the shared resizable modifier and remembers its size, and every other kind of secondary
# window is on an exceptions list with a reason.
class Inventory(unittest.TestCase):
    # Helper: finds every sheet in every source file and returns {view name: file}. Fails if the matcher missed any
    # `.sheet(` call (so the later checks cannot pass by ignoring a sheet written in an unusual way).
    def sheet_views(self):
        # View name to file name.
        views = {}
        # How many sheets the matcher recognised.
        matched = 0
        # How many `.sheet(` calls there are in total.
        total = sum(len(re.findall(r'(?<![A-Za-z0-9_])\.sheet\(', text)) for text in all_sources().values())
        # Each file in turn.
        for file, text in all_sources().items():
            # Each sheet in that file.
            for view in find_sheet_views(text, file):
                # Count it.
                matched += 1
                # Remember where it lives.
                views[view] = file
        # Every call must be matched.
        self.assertEqual(matched, total, 'a .sheet( call was not matched by this test: it is written in a way the matcher misses')
        # Hand the table back.
        return views

    # Scenario: compare the sheets found in the source with SHEETS, then check each uses .resizableSheet( with its own
    # autosave name. A failure means a sheet was added or removed without updating the list, or a sheet lost its resizing.
    def test_every_sheet_is_in_the_inventory_and_uses_the_shared_modifier(self):
        # The sheets in the source.
        found = self.sheet_views()
        # The sets of names must be equal.
        self.assertEqual(set(found), set(SHEETS), 'a sheet was added or removed: put it in SHEETS (and make it resizable) '
                         'or add an exception with a reason')
        # Check each sheet's view body.
        for view, autosave in SHEETS.items():
            # The struct that really holds the modifier (a wrapper's body for ChapterEditorView).
            body = struct_text(CARRIED_BY.get(view, view))
            # The shared modifier is used.
            self.assertIn('.resizableSheet(', body, f'{view} does not use .resizableSheet(')
            # And the size is remembered under the expected name.
            self.assertIn(f'autosaveName: "{autosave}"', body, f'{view} must remember its size as "{autosave}"')

    # Scenario: feed find_sheet_views small snippets in five different layouts. Expects exactly one sheet each and the
    # right view name. A failure means the matcher misses a way of writing a sheet, which would let an unresizable sheet through.
    def test_the_sheet_matcher_reads_every_way_of_writing_a_sheet(self):
        # Label to snippet; each is a different Swift layout of one .sheet call.
        cases = {
            'split over lines': '.sheet(\n    item: $a.b\n) { target in\n    AlphaView(x: 1)\n}',
            'brackets in the binding': '.sheet(item: $things[0].open) { t in BetaSheet(t: t) }',
            'content label': '.sheet(isPresented: $on, content: { GammaEditor(x: 1) })',
            'no space after the label': '.sheet(isPresented:$on) { DeltaView() }',
            'trailing closure, no parameter': '.sheet(isPresented: $on) {\n    EpsilonView()\n}',
        }
        # Check each snippet on its own.
        for label, text in cases.items():
            # Exactly one sheet found; the label names the layout on failure.
            self.assertEqual(len(find_sheet_views(text)), 1, label)
            # And the snippet really contains one call, so the matcher is not under-counting.
            self.assertEqual(text.count('.sheet('), 1)
        # The view name read from each layout.
        self.assertEqual(find_sheet_views(cases['content label']), ['GammaEditor'])
        # A binding with square brackets must not end the call early.
        self.assertEqual(find_sheet_views(cases['brackets in the binding']), ['BetaSheet'])
        # A call split over lines.
        self.assertEqual(find_sheet_views(cases['split over lines']), ['AlphaView'])
        # No space after the label.
        self.assertEqual(find_sheet_views(cases['no space after the label']), ['DeltaView'])
        # Two sheets in one text must both be found.
        two = cases['content label'] + '\n' + cases['split over lines']
        # The count of views equals the count of calls.
        self.assertEqual(len(find_sheet_views(two)), two.count('.sheet('))

    # Scenario: look at the modifier's source and the picture view for the markers of the rule "content never decides the
    # opening size" (D-136). A failure means a sheet could open at a size taken from its content, hiding controls or
    # making the sheet larger than the screen.
    def test_the_content_never_decides_the_opening_size(self):
        # The modifier's source text.
        text = source('ResizableSheet.swift')
        # The old content-based start width is gone.
        self.assertNotIn('start?.width', text)
        # The ideal width comes from the saved or chosen start size.
        self.assertIn('idealWidth: sizes.start.width', text)
        # The window's content maximum is set.
        self.assertIn('contentMaxSize', text)
        # The size is re-placed when the window moves to another screen.
        self.assertIn('didChangeScreenNotification', text)
        # Placement goes through the pure, tested sizing rules.
        self.assertIn('SheetSizing.place(', text)
        # The chapter pictures source.
        pictures = source('ChapterPictures.swift')
        # A clear colour holds the layout so the picture cannot push the sheet's size.
        self.assertIn('Color.clear', pictures)
        # The picture is drawn as a scaled-to-fit overlay.
        self.assertIn('.overlay(Image(nsImage: image).resizable().scaledToFit()', pictures)

    # Scenario: compare the number of distinct autosave names with the number of sheets. A failure means two sheets
    # would share one remembered size and overwrite each other's.
    def test_autosave_names_are_all_different(self):
        # A set drops duplicates, so equal lengths mean no duplicates.
        self.assertEqual(len(set(SHEETS.values())), len(SHEETS))

    # Scenario: look at each sheet's body for a fixed .frame(width:height:) or the old fixed widths. A failure means a
    # sheet was given a fixed size again and can no longer be resized.
    def test_a_sheet_does_not_also_fix_its_size(self):
        # Each sheet in the inventory.
        for view in SHEETS:
            # The body that carries the modifier.
            body = struct_text(CARRIED_BY.get(view, view))
            # No fixed width and height together.
            self.assertNotRegex(body, r'\.frame\(width: \d+, height: \d+\)', f'{view} has a fixed width and height')
            # None of the three old fixed widths.
            self.assertNotRegex(body, r'\.frame\(width: (?:440|560|780)\)', f'{view} still has its old fixed width')

    # Scenario: count popovers, alerts and window scenes in the source and compare with the exceptions lists. A
    # failure means a new secondary window type was added without a recorded reason that it is not resizable.
    def test_every_other_secondary_window_is_on_the_exceptions_list(self):
        # All Swift sources.
        sources = all_sources()
        # Each listed exception: (file, token) with its reason and expected count.
        for (file, token), (reason, count) in EXCEPTIONS.items():
            # A reason must be written.
            self.assertTrue(reason)
            # The number of times the token appears must match the recorded count.
            self.assertEqual(sources[file].count(token), count, f'{file} has a different number of {token}; update EXCEPTIONS')
        # All popovers across the source.
        popovers = sum(text.count('.popover(') for text in sources.values())
        # Two are in EXCEPTIONS (chapter editor, Properties); the third is the information popover of a Settings note (SettingsLayout.swift);
        # the fourth is the information popover of an option's explanation (OptionControls.swift, the "More about this option" note); the fifth is the list of details not kept (LossNotice.swift, AgreedDetailsLine, b110); a popover cannot be resized.
        self.assertEqual(popovers, 5, 'a new popover: add it to EXCEPTIONS with its reason')
        # All system alert constructions.
        alerts = sum(len(re.findall(r'\bNSAlert\(\)', text)) for text in sources.values())
        # At least one exists (the test only notes them; their count is not pinned).
        self.assertGreater(alerts, 0)  # alerts and open panels are system windows and are never resizable by us
        # The two scenes that are already resizable windows must still be declared.
        for token, file in RESIZABLE_WINDOWS.items():
            # Each token must appear in its file.
            self.assertIn(token, source(file))
        # Every Window( or WindowGroup( scene line in the source (re.M lets ^ match at each line start).
        scenes = [(file, found) for file, text in sources.items() for found in re.findall(r'^\s+(?:Window|WindowGroup)\(', text, re.M)]
        # The count must equal the list, so a new scene must be added to the list.
        self.assertEqual(len(scenes), len(RESIZABLE_WINDOWS), 'a new window scene: list it in RESIZABLE_WINDOWS or EXCEPTIONS')

    # Scenario: look at the build script line that compiles the app and at the modifier's source for the window and
    # screen behaviours it promises. A failure means the file is not compiled into the app or lost one of its behaviours.
    def test_the_modifier_is_built_with_the_app_and_does_what_the_commit_says(self):
        # The compile command line of the build script: the one naming the main file and an output (-o).
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # The modifier's file is on that line.
        self.assertIn('"$apple_src/ResizableSheet.swift"', line)
        # The modifier's source text.
        text = source('ResizableSheet.swift')
        # Markers of each promised behaviour: resizable window style, live-resize save, flexible frame, visible screen area, minimum size, shared state.
        for needed in ('styleMask.insert(.resizable)', 'didEndLiveResizeNotification', 'maxWidth: .infinity', 'maxHeight: .infinity',
                       'visibleFrame', 'contentMinSize', 'StateObject'):
            # Each marker must be present in the modifier's source.
            self.assertIn(needed, text)

    # Scenario: look at the chapter editor source for the pane layout, its minimum and largest sizes and the pane
    # split rules. A failure means the editor layout was changed so that panes could become unusably small or SwiftUI's
    # fixed even split came back (D-139).
    def test_the_chapter_editor_layout_is_split_and_keeps_its_old_minimum_sizes(self):
        # The chapter editor source.
        text = source('ChapterEditor.swift')
        # Markers: the pane view, the two split modes, the minimum size, the screen share, the largest size and the fitting rule.
        for needed in ('ChapterEditorPanes(', 'PaneSplit(.sideBySide', 'PaneSplit(.stacked', 'minimum = CGSize(width: 1000, height: 760)',
                       'screenShare: CGFloat = 0.8', 'largest = CGSize(width: 2800, height: 1700)', 'ViewThatFits'):
            # Each marker must be present.
            self.assertIn(needed, text)
        # SwiftUI's own split views divide the window evenly and cannot be saved (D-139).
        self.assertNotRegex(text, r'\b[HV]SplitView\b')
        # The minimum widths and heights of the two panes for each split mode, in PaneSplit.swift.
        for rule in ('sideMinimum: 480, mainMinimum: 480', 'sideMinimum: 200, mainMinimum: 160', 'sideMinimum: 120, mainMinimum: 280'):
            # Each rule must appear in the split source.
            self.assertIn(rule, source('PaneSplit.swift'))
        # The old fixed pane sizes must not return.
        self.assertNotIn('.frame(width: 360)', text)
        # Nor the old fixed pane height.
        self.assertNotIn('.frame(height: 280)', text)

    # Scenario: look for the menu commands (hide or show the chapter list and checks, reset layout) and the accessibility
    # labels of the three dividers. A failure means the user lost a way to change the layout or a divider has no
    # spoken name for VoiceOver.
    def test_the_layout_can_be_changed_from_the_menu_and_the_checks_can_be_hidden(self):
        # The chapter editor source.
        text = source('ChapterEditor.swift')
        # Markers for the menu items, the shortcut, and the layout helper calls.
        for needed in ('"Hide Chapter List"', '"Show Chapter List"', 'modifiers: [.control, .command]', '"Reset Layout"',
                       '"Hide Checks"', '"Show Checks"', 'PaneLayout.revealsChecks(', 'PaneLayout.resetAll('):
            # Each marker must be present.
            self.assertIn(needed, text)
        # The accessibility labels of the three dividers.
        for label in ('Divider between the chapter list and the player', 'Divider between the player and the checks',
                      'Divider between the chapter list and the details'):
            # Each label must be present.
            self.assertIn(label, text)

    # Scenario: read the user guide and look for the word "resize" (any case). A failure means the documentation no
    # longer mentions resizing, although the feature is visible to users.
    def test_the_guide_describes_resizing(self):
        # The guide text.
        guide = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
        # (?i) makes the pattern case-insensitive; 'resiz' matches resize, resizing and resizable.
        self.assertRegex(guide, r'(?i)resiz')


# Class: compiles the sheet sizing rules with a small Swift program and runs it (no window opens). It protects the
# arithmetic that decides a sheet's opening size and position on a given screen. Skipped without swiftc.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class SizingRules(unittest.TestCase):
    # Scenario: build ResizableSheet.swift with the check program and run it. Expects exit 0 and the word DONE. A
    # failure means the rules no longer compile on their own, or one of the check program's cases gives a different answer.
    def test_the_rules_hold(self):
        # A scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled program goes.
            program = Path(folder, 'sheet-size-check')
            # Compile the modifier, the settings store, an in-memory settings stand-in and the check program.
            built = subprocess.run(
                # -parse-as-library allows top-level types; -suppress-warnings keeps the output short.
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 # Target this machine's CPU at macOS 13.0, as the app does; a private module cache keeps the user's untouched.
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 # The four source files: modifier, settings store, memory-backed settings and the check main file.
                 str(SRC / 'apple' / 'ResizableSheet.swift'), str(SRC / 'apple' / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 # The check program and the output path; the timeout allows a slow first compile.
                 str(ROOT / 'tests' / 'sheet_size_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            # A non-zero exit means the compile failed; show the compiler's last words.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the program through the guard that also proves it left no preference files behind.
            ran = preference_guard.run(self, [program], timeout=120)
            # Exit 0 means every case passed.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            # The program prints DONE when it reaches its end.
            self.assertIn('DONE', ran.stdout)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
