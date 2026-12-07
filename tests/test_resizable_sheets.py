# Every sheet of the app can be resized, or is on a list that says why not (D-136).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is Swift and is not launched here, so no window was dragged. What is checked: the sizing rules run
(tests/sheet_size_check.swift, built with src/ResizableSheet.swift, no window), and a source-level inventory. Every
`.sheet(` in src/*.swift must show a view that uses `.resizableSheet(`, and every other kind of secondary window
(`.popover(`, `NSAlert`, `Settings`, `Window(`) must be on the exceptions list below with its reason, so a new sheet
cannot silently stay a fixed size. The human click-through is the checklist in docs/plans/run-plan.md and its tracker issue.

HOME and TMPDIR must be scratch folders when this runs. The sizing check needs swiftc."""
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

# Sheets: the view each one shows, and the autosave name it must use.
SHEETS = {
    'ChapterEditorView': 'chapterEditor',
    'BlackBarsSheet': 'blackBars',
    'ChapterBulkSheet': 'chapterBulk',
    'EditionFilterSheet': 'editionFilter',
    'TrimPlayerView': 'trimPlayer',
    'QueueFileEditor': 'queueFileOptions',
}

# A sheet's view that only wraps another view: the wrapped view carries the modifier.
CARRIED_BY = {'ChapterEditorView': 'ChapterEditorBody'}

# Windows that stay fixed or are not ours to resize: (file, token) -> reason. The count of each token in the file is checked.
EXCEPTIONS = {
    ('ChapterEditor.swift', '.popover('): ('the language tag picker is a popover; macOS popovers cannot be resized', 1),
    ('PropertiesView.swift', '.popover('): ('the small Properties popover (every source of a fact) sizes itself to its text; macOS popovers cannot be resized', 1),
    ('LossNotice.swift', 'NSAlert()'): ('the detail list is the accessory of a system alert, which cannot be resized', 1),
    ('MacRemuxHelperApp.swift', 'Settings {'): ('the Settings scene is resizable and remembers its size through SettingsShell (.resizableSheet, D-180, tests/test_settings_layout.py)', 1),
}
# Scenes that are already resizable windows of their own (their frames have flexible minimum sizes).
RESIZABLE_WINDOWS = {'Window(appTitle, id: "main")': 'MacRemuxHelperApp.swift',
                     'Window("MeedyaMuxer Guide", id: GuideSelection.window)': 'MacRemuxHelperApp.swift'}


def source(name):
    return (SRC / name).read_text(encoding='utf-8')


def all_sources():
    return {path.name: path.read_text(encoding='utf-8') for path in SRC.glob('*.swift')}


def balanced(text, start):
    """The text from the opening brace at `start` to its closing brace."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == '{':
            depth += 1
        elif text[index] == '}':
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    raise AssertionError('unbalanced braces')


def struct_text(name):
    for text in all_sources().values():
        found = re.search(rf'\bstruct {name}\b[^{{]*\{{', text)
        if found:
            return balanced(text, found.end() - 1)
    raise AssertionError(f'struct {name} not found')


def find_sheet_views(text, where='source'):
    """The name of the view each `.sheet(` call shows. Any layout of the call is read: split over lines, a binding with
    brackets, the `content:` label, no space after `isPresented:`, a trailing closure with or without `x in`."""
    views = []
    for found in re.finditer(r'\.sheet\(', text):
        # Skip to the closing bracket of the call, counting brackets, so a binding such as $a[0] does not end it early.
        depth, index = 1, found.end()
        while index < len(text) and depth:
            depth += {'(': 1, ')': -1}.get(text[index], 0)
            index += 1
        rest = text[index:]
        content_label = re.match(r'\s*\{', rest) is None
        if content_label:
            # `.sheet(isPresented: $x, content: { ... })`: the closure is inside the brackets.
            block_start = text.find('{', found.end(), index)
            if block_start < 0:
                raise AssertionError(f'{where}: a sheet has no content closure')
            block = balanced(text, block_start)
        else:
            block = balanced(text, index + rest.index('{'))
        shown = re.search(r'\b([A-Z][A-Za-z]+(?:View|Sheet|Editor))\(', block)
        if shown is None:
            raise AssertionError(f'{where}: a sheet shows a view this test cannot name')
        views.append(shown.group(1))
    return views


class Inventory(unittest.TestCase):
    def sheet_views(self):
        views = {}
        matched = 0
        total = sum(text.count('.sheet(') for text in all_sources().values())
        for file, text in all_sources().items():
            for view in find_sheet_views(text, file):
                matched += 1
                views[view] = file
        self.assertEqual(matched, total, 'a .sheet( call was not matched by this test: it is written in a way the matcher misses')
        return views

    def test_every_sheet_is_in_the_inventory_and_uses_the_shared_modifier(self):
        found = self.sheet_views()
        self.assertEqual(set(found), set(SHEETS), 'a sheet was added or removed: put it in SHEETS (and make it resizable) '
                         'or add an exception with a reason')
        for view, autosave in SHEETS.items():
            body = struct_text(CARRIED_BY.get(view, view))
            self.assertIn('.resizableSheet(', body, f'{view} does not use .resizableSheet(')
            self.assertIn(f'autosaveName: "{autosave}"', body, f'{view} must remember its size as "{autosave}"')

    def test_the_sheet_matcher_reads_every_way_of_writing_a_sheet(self):
        cases = {
            'split over lines': '.sheet(\n    item: $a.b\n) { target in\n    AlphaView(x: 1)\n}',
            'brackets in the binding': '.sheet(item: $things[0].open) { t in BetaSheet(t: t) }',
            'content label': '.sheet(isPresented: $on, content: { GammaEditor(x: 1) })',
            'no space after the label': '.sheet(isPresented:$on) { DeltaView() }',
            'trailing closure, no parameter': '.sheet(isPresented: $on) {\n    EpsilonView()\n}',
        }
        for label, text in cases.items():
            self.assertEqual(len(find_sheet_views(text)), 1, label)
            self.assertEqual(text.count('.sheet('), 1)
        self.assertEqual(find_sheet_views(cases['content label']), ['GammaEditor'])
        self.assertEqual(find_sheet_views(cases['brackets in the binding']), ['BetaSheet'])
        self.assertEqual(find_sheet_views(cases['split over lines']), ['AlphaView'])
        self.assertEqual(find_sheet_views(cases['no space after the label']), ['DeltaView'])
        two = cases['content label'] + '\n' + cases['split over lines']
        self.assertEqual(len(find_sheet_views(two)), two.count('.sheet('))

    def test_the_content_never_decides_the_opening_size(self):
        text = source('ResizableSheet.swift')
        self.assertNotIn('start?.width', text)
        self.assertIn('idealWidth: sizes.start.width', text)
        self.assertIn('contentMaxSize', text)
        self.assertIn('didChangeScreenNotification', text)
        self.assertIn('SheetSizing.place(', text)
        pictures = source('ChapterPictures.swift')
        self.assertIn('Color.clear', pictures)
        self.assertIn('.overlay(Image(nsImage: image).resizable().scaledToFit()', pictures)

    def test_autosave_names_are_all_different(self):
        self.assertEqual(len(set(SHEETS.values())), len(SHEETS))

    def test_a_sheet_does_not_also_fix_its_size(self):
        for view in SHEETS:
            body = struct_text(CARRIED_BY.get(view, view))
            self.assertNotRegex(body, r'\.frame\(width: \d+, height: \d+\)', f'{view} has a fixed width and height')
            self.assertNotRegex(body, r'\.frame\(width: (?:440|560|780)\)', f'{view} still has its old fixed width')

    def test_every_other_secondary_window_is_on_the_exceptions_list(self):
        sources = all_sources()
        for (file, token), (reason, count) in EXCEPTIONS.items():
            self.assertTrue(reason)
            self.assertEqual(sources[file].count(token), count, f'{file} has a different number of {token}; update EXCEPTIONS')
        popovers = sum(text.count('.popover(') for text in sources.values())
        # Two are in EXCEPTIONS (chapter editor, Properties); the third is the information popover of a Settings note (SettingsLayout.swift); a popover cannot be resized.
        self.assertEqual(popovers, 3, 'a new popover: add it to EXCEPTIONS with its reason')
        alerts = sum(len(re.findall(r'\bNSAlert\(\)', text)) for text in sources.values())
        self.assertGreater(alerts, 0)  # alerts and open panels are system windows and are never resizable by us
        for token, file in RESIZABLE_WINDOWS.items():
            self.assertIn(token, source(file))
        scenes = [(file, found) for file, text in sources.items() for found in re.findall(r'^\s+(?:Window|WindowGroup)\(', text, re.M)]
        self.assertEqual(len(scenes), len(RESIZABLE_WINDOWS), 'a new window scene: list it in RESIZABLE_WINDOWS or EXCEPTIONS')

    def test_the_modifier_is_built_with_the_app_and_does_what_the_commit_says(self):
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        self.assertIn('"$sources/ResizableSheet.swift"', line)
        text = source('ResizableSheet.swift')
        for needed in ('styleMask.insert(.resizable)', 'didEndLiveResizeNotification', 'maxWidth: .infinity', 'maxHeight: .infinity',
                       'visibleFrame', 'contentMinSize', 'StateObject'):
            self.assertIn(needed, text)

    def test_the_chapter_editor_layout_is_split_and_keeps_its_old_minimum_sizes(self):
        text = source('ChapterEditor.swift')
        for needed in ('ChapterEditorPanes(', 'PaneSplit(.sideBySide', 'PaneSplit(.stacked', 'minimum = CGSize(width: 1000, height: 760)',
                       'screenShare: CGFloat = 0.8', 'largest = CGSize(width: 2800, height: 1700)', 'ViewThatFits'):
            self.assertIn(needed, text)
        # SwiftUI's own split views divide the window evenly and cannot be saved (D-139).
        self.assertNotRegex(text, r'\b[HV]SplitView\b')
        for rule in ('sideMinimum: 480, mainMinimum: 480', 'sideMinimum: 200, mainMinimum: 160', 'sideMinimum: 120, mainMinimum: 280'):
            self.assertIn(rule, source('PaneSplit.swift'))
        self.assertNotIn('.frame(width: 360)', text)
        self.assertNotIn('.frame(height: 280)', text)

    def test_the_layout_can_be_changed_from_the_menu_and_the_checks_can_be_hidden(self):
        text = source('ChapterEditor.swift')
        for needed in ('"Hide Chapter List"', '"Show Chapter List"', 'modifiers: [.control, .command]', '"Reset Layout"',
                       '"Hide Checks"', '"Show Checks"', 'PaneLayout.revealsChecks(', 'PaneLayout.resetAll('):
            self.assertIn(needed, text)
        for label in ('Divider between the chapter list and the player', 'Divider between the player and the checks',
                      'Divider between the chapter list and the details'):
            self.assertIn(label, text)

    def test_the_guide_describes_resizing(self):
        guide = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
        self.assertRegex(guide, r'(?i)resiz')


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class SizingRules(unittest.TestCase):
    def test_the_rules_hold(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'sheet-size-check')
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'ResizableSheet.swift'), str(SRC / 'SettingsStore.swift'), str(ROOT / 'tests' / 'memory_settings.swift'),
                 str(ROOT / 'tests' / 'sheet_size_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = preference_guard.run(self, [program], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
