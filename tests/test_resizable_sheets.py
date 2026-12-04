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
import tempfile
import unittest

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
    'TrimPlayerView': 'trimPlayer',
    'QueueFileEditor': 'queueFileOptions',
}

# A sheet's view that only wraps another view: the wrapped view carries the modifier.
CARRIED_BY = {'ChapterEditorView': 'ChapterEditorBody'}

# Windows that stay fixed or are not ours to resize: (file, token) -> reason. The count of each token in the file is checked.
EXCEPTIONS = {
    ('ChapterEditor.swift', '.popover('): ('the language tag picker is a popover; macOS popovers cannot be resized', 1),
    ('LossNotice.swift', 'NSAlert()'): ('the detail list is the accessory of a system alert, which cannot be resized', 1),
    ('MacRemuxHelperApp.swift', 'Settings {'): ('a Settings window is a fixed size by macOS convention; every tab fits its content', 1),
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


class Inventory(unittest.TestCase):
    def sheet_views(self):
        views = {}
        for file, text in all_sources().items():
            for found in re.finditer(r'\.sheet\((?:item|isPresented): [^)]*\)\s*(?:\{[^}\n]*\bin\b)?\s*\{', text):
                block = balanced(text, found.end() - 1)
                shown = re.search(r'\b([A-Z][A-Za-z]+(?:View|Sheet|Editor))\(', block)
                self.assertIsNotNone(shown, f'{file}: a sheet shows a view this test cannot name')
                views[shown.group(1)] = file
        return views

    def test_every_sheet_is_in_the_inventory_and_uses_the_shared_modifier(self):
        found = self.sheet_views()
        self.assertEqual(set(found), set(SHEETS), 'a sheet was added or removed: put it in SHEETS (and make it resizable) '
                         'or add an exception with a reason')
        for view, autosave in SHEETS.items():
            body = struct_text(CARRIED_BY.get(view, view))
            self.assertIn('.resizableSheet(', body, f'{view} does not use .resizableSheet(')
            self.assertIn(f'autosaveName: "{autosave}"', body, f'{view} must remember its size as "{autosave}"')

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
        self.assertEqual(popovers, 1, 'a new popover: add it to EXCEPTIONS with its reason')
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
                       'visibleFrame', 'contentMinSize'):
            self.assertIn(needed, text)

    def test_the_chapter_editor_layout_is_split_and_keeps_its_old_minimum_sizes(self):
        text = source('ChapterEditor.swift')
        for needed in ('VSplitView', 'HSplitView', 'minWidth: 480', 'minWidth: 360', 'minHeight: 220', 'minHeight: 280',
                       'minWidth: 1000, minHeight: 760', 'screenShare: 0.8', 'ViewThatFits'):
            self.assertIn(needed, text)
        self.assertNotIn('.frame(width: 360)', text)
        self.assertNotIn('.frame(height: 280)', text)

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
                 str(SRC / 'ResizableSheet.swift'), str(ROOT / 'tests' / 'sheet_size_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=900)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
