# The Swift side of the grouped Properties view: its model rules and, later, the real view in windows never shown (#349).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""tests/properties_model_check.swift is built with src/apple/PropertiesModel.swift and run on the stored golden models in
tests/fixtures/properties. No window is opened. HOME and TMPDIR must be scratch folders when this runs; tests/preference_guard.py
checks that nothing appeared in the real ~/Library/Preferences. Skipped without swiftc."""
# os reads the MEEDYA_LAYOUT_PICTURES environment variable.
import os
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# Path builds file paths.
from pathlib import Path
# shutil.which finds swiftc.
import shutil
# subprocess runs uname and the Swift compiler.
import subprocess
# sys.path is extended below; sys.stderr shows measurement lines.
import sys
# tempfile makes scratch build folders.
import tempfile
# unittest is the test framework.
import unittest

# Make the tests folder importable so preference_guard can be found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# preference_guard.run() runs a program and fails the test if a real preference file is left behind.
import preference_guard

# The repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# The app's Swift sources.
SRC = ROOT / 'src'
# Swift compiler path, or None (the tests that build Swift are then skipped).
SWIFTC = shutil.which('swiftc')
# The text of BuildApp.command, which lists the Swift and Python files the app is built from.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# This Mac's processor type (arm64 or x86_64), so the build targets it.
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


# Compiles the named app source files plus extra files into a program inside `folder` and returns its path. testcase is the
# TestCase used to fail with the compiler's message; sources are file names in src/; extra are other full paths; library=False
# drops -parse-as-library for programs that supply a main.swift with top-level code.
def build(testcase, folder, name, sources, extra=(), library=True):
    # Where the program will be written.
    program = Path(folder, name)
    # Run the compiler through xcrun, targeting macOS 13, with a module cache inside the scratch folder.
    built = subprocess.run(
        ['/usr/bin/xcrun', 'swiftc', *(['-parse-as-library'] if library else []), '-swift-version', '5', '-suppress-warnings',
         '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
         *[str(SRC / src_folder(s) / s) for s in sources], *map(str, extra), '-o', str(program)],
        # Builds can be slow; 15 minutes is the limit.
        capture_output=True, text=True, timeout=900)
    # Fail with the last 3000 characters of the compiler's errors if it did not exit 0.
    testcase.assertEqual(built.returncode, 0, built.stderr[-3000:])
    # The caller runs it.
    return program


# Protects the pure rules of the grouped Properties model (src/apple/PropertiesModel.swift) as the Swift code itself applies
# them to the stored golden models.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class ModelRules(unittest.TestCase):
    # Scenario: build the model check and run it on every stored model folder. A failure means the Swift model code
    # breaks one of its rules on a stored FFprobe/MediaInfo case.
    def test_the_rules_hold_on_every_stored_model(self):
        # Scratch folder for the build.
        with tempfile.TemporaryDirectory() as folder:
            # Compile PropertiesModel.swift together with the check program.
            program = build(self, folder, 'properties-model-check', ['PropertiesModel.swift'],
                            [ROOT / 'tests' / 'properties_model_check.swift'])
            # Run it on the fixtures folder under the preference guard.
            ran = preference_guard.run(self, [program, ROOT / 'tests' / 'fixtures' / 'properties'], timeout=180)
            # Echo the lines starting DECODED to the test log, showing which models were read.
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('DECODED')))
            # A non-zero exit code is a failed check.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            # The program prints PASSED as its last line when everything held.
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)


# Protects the real Properties view layout: built and measured in a window that is never shown.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealView(unittest.TestCase):
    # Scenario: host the real view and measure widths. A failure means the layout rules (divider width, label size,
    # remembered width, hidden list) are no longer what the view really does.
    def test_the_real_view_lays_out_as_the_rules_say(self):
        """The sections list has the width the divider rule gives it, the facts take every other point, no label is cut off
        at Standard, a remembered width is kept, hiding the list gives the facts the whole width. Windows never shown."""
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # swiftc treats main.swift as top-level code, so the check is copied under that name.
            main = Path(folder, 'main.swift')
            # Copy the check source across.
            main.write_text((ROOT / 'tests' / 'properties_layout_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            # Compile the model, view, text view, badge, split and settings files with the in-memory settings and the check.
            program = build(self, folder, 'properties-layout-check',
                            ['PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesTextView.swift', 'FormatBadge.swift', 'PaneSplit.swift',
                             'SettingsStore.swift'], [ROOT / 'tests' / 'memory_settings.swift', main], library=False)
            # Program followed by the fixtures folder.
            command = [program, ROOT / 'tests' / 'fixtures' / 'properties']
            # Optional folder in which the check saves a picture of the window.
            pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
            # Only when set.
            if pictures:
                # The pictures folder is passed as the last argument.
                command.append(pictures)
            # Run it under the preference guard.
            ran = preference_guard.run(self, command, timeout=300)
            # Show the measured sizes in the test log.
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('MEASURED')))
            # Exit code 0 required.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            # The last line is PASSED on success.
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)


# Protects the Properties text view (wrap or scroll sideways) and the wiring of that setting through the app, plus
# D-197 (values in the grouped view are never clipped).
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class WrappedText(unittest.TestCase):
    # Scenario: host the real text view in a never-shown window with long lines. A failure means wrapping breaks the
    # layout or the text is altered.
    def test_long_lines_wrap_under_the_value_or_scroll_sideways(self):
        """The real text view in a window that is never shown: wrapped lines fit the width and continue under the value
        column, scrolling keeps them whole with a horizontal scroller, and the text itself is never changed."""
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # main.swift is the program entry file name swiftc expects for top-level code.
            main = Path(folder, 'main.swift')
            # Copy the check source across.
            main.write_text((ROOT / 'tests' / 'properties_text_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            # Compile the view files with the check (no in-memory settings file is passed here).
            program = build(self, folder, 'properties-text-check',
                            ['PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesTextView.swift', 'FormatBadge.swift',
                             'PaneSplit.swift', 'SettingsStore.swift'], [main], library=False)
            # Run it on the fixtures under the preference guard.
            ran = preference_guard.run(self, [program, ROOT / 'tests' / 'fixtures' / 'properties'], timeout=300)
            # Show measurement lines in the log.
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('MEASURED')))
            # Exit code 0 required.
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            # PASSED must be the last line.
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)

    # Scenario: pin the source text that connects the "Long lines" setting. A failure means the Settings choice, the
    # toolbar choice and the view no longer share one stored setting, or wrapping is no longer the default.
    def test_the_setting_is_wired_in_settings_the_toolbar_and_the_view(self):
        # The app's main source.
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The Properties view source.
        controls = (SRC / 'apple' / 'PropertiesView.swift').read_text(encoding='utf-8')
        # The text view source.
        text = (SRC / 'apple' / 'PropertiesTextView.swift').read_text(encoding='utf-8')
        # The text view file must be in the app's build list.
        self.assertIn('PropertiesTextView.swift', BUILD)
        # The Settings label.
        self.assertIn('Long lines in the Properties text views', app)          # the Settings choice
        # The toolbar picker bound to the same value.
        self.assertIn('PropertiesLongLinesPicker(choice: $longLines)', controls)  # the toolbar choice, same stored key
        # Exactly two @AppStorage uses of the key: the Settings screen and the Properties pane.
        self.assertEqual(app.count('@AppStorage(PropertiesLongLines.storageKey)'), 2)
        # The wrap option's stored text is "Wrap".
        self.assertIn('case wrap = "Wrap"', text)
        # The default (standard) is wrap.
        self.assertIn('static var standard: PropertiesLongLines { .wrap }', text)   # wrapping is the default
        # The app passes the stored choice to the text view as a wrap flag.
        self.assertIn('wrap: PropertiesLongLines.value(of: longLines) == .wrap', app)
        # The retired ReportView must not remain in the app.
        self.assertNotIn('ReportView', app)

    # Scenario: the badges switch (D-335). A failure means Settings and the Properties tab no longer share it, badges are no
    # longer on by default, or one of the two badge rows ignores it.
    def test_the_badges_switch_is_wired_and_on_by_default(self):
        app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        view = (SRC / 'apple' / 'PropertiesView.swift').read_text(encoding='utf-8')
        self.assertIn('Toggle("Show format badges on the Properties tab", isOn: $showBadges)', app)
        self.assertEqual(app.count('@AppStorage(PropertiesSettings.badgesKey) private var showBadges = true'), 2)
        self.assertIn('showBadges: showBadges)', app)
        self.assertIn('showBadges ? model.summary.badges : []', view)
        self.assertIn('showBadges ? section.badges : []', view)
        self.assertIn('store.object(forKey: badgesKey) as? Bool ?? true', view)

    # Scenario: pin that the grouped view has no clipping controls. A failure means a value could again be hidden behind
    # a "Show all" button or a two-line limit (D-197).
    def test_values_in_the_grouped_view_are_never_clipped(self):
        # The Properties view source.
        view = (SRC / 'apple' / 'PropertiesView.swift').read_text(encoding='utf-8')
        # No Show all button.
        self.assertNotIn('Button("Show all")', view)       # D-197: no button hides the end of a value; the cap's own note stays
        # The old limit variable is gone.
        self.assertNotIn('valueLimit', view)
        # No two-line cap on selectable text.
        self.assertNotIn('.lineLimit(2).textSelection', view)
        # Values grow to their natural height and stay selectable.
        self.assertIn('.textSelection(.enabled).fixedSize(horizontal: false, vertical: true)', view)


# Protects the "never shown" promise of the layout check: reading its Swift source as text, it must not contain any call
# that brings a window forward or opens a modal dialog.
class NeverShown(unittest.TestCase):
    # Scenario: scan properties_layout_check.swift for the forbidden calls. A failure means the check could pop a
    # window up during a test run.
    def test_the_check_never_brings_a_window_forward(self):
        # The Swift source as text.
        text = (ROOT / 'tests' / 'properties_layout_check.swift').read_text(encoding='utf-8')
        # Calls that show a window, take focus, or block on a dialog.
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            # None may appear.
            self.assertNotIn(forbidden, text)
        # The program must run with no windows or Dock icon at all.
        self.assertIn('setActivationPolicy(.prohibited)', text)


# Protects design rules that cannot be measured without a person, by pinning source text: plain text values, one
# accessibility element per fact, words not colour for severity, no images in badges, the three detail levels, and
# the controls that must stay. Each test reads Swift source; none builds or runs anything.
class Source(unittest.TestCase):
    """What cannot be measured without a person: the way the code is written (D-190, #344)."""
    # Class-level text of the view source, read once when the class is defined.
    view = (SRC / 'apple' / 'PropertiesView.swift').read_text(encoding='utf-8')
    # Class-level text of the app source.
    app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')

    # Scenario: the build command that compiles the app must name the Properties files. A failure means a new file is
    # missing from the app build, so the app would not compile.
    def test_the_build_lists_the_new_files_for_the_app(self):
        # The one line of BuildApp.command that compiles the app (contains the app file name and the -o output option).
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # The files the Properties feature added.
        for name in ('PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesReading.swift', 'FormatBadge.swift',
                     'PaneSplit.swift', 'SettingsStore.swift'):
            # Each must appear in the quoted $apple_src/ form used in that line.
            self.assertIn(f'"$apple_src/{name}"', line)

    # Scenario: the worker's Properties Python modules must be copied into the app and exist. A failure means the built
    # app would lack the worker code that reads properties.
    def test_every_new_swift_file_in_the_build_exists_and_the_worker_modules_are_copied(self):
        # The three Python modules.
        for name in ('properties_model.py', 'properties_read.py', 'properties_ours.py'):
            # BuildApp.command mentions it (so it is copied).
            self.assertIn(name, BUILD)
            # And the file exists in src/.
            self.assertTrue((SRC / src_folder(name) / name).is_file())

    # Scenario: fact labels and values are drawn with Text(verbatim:). A failure means a value such as "*x*" could be
    # shown as formatted Markdown, changing what the user reads.
    def test_values_are_drawn_as_plain_text_never_as_markdown(self):
        # The label call.
        self.assertIn('Text(verbatim: fact.label)', self.view)
        # The value call.
        self.assertIn('Text(verbatim: fact.value)', self.view)
        # Every line that draws a fact value with Text(...)
        for line in self.view.splitlines():
            # picks out those lines.
            if 'Text(' in line and 'fact.value' in line:
                # They must all say verbatim.
                self.assertIn('verbatim', line, line)

    # Scenario: the Properties split uses the app's PaneSplit. A failure means the system HSplitView (whose divider rules
    # differ) was reintroduced.
    def test_the_split_uses_pane_split_and_not_hsplitview(self):
        # The view uses PaneSplit with the sidebar layout rule.
        self.assertIn('PaneSplit(.sideBySide, rule: PaneLayout.propertiesSidebar', self.view)
        # No HSplitView in the view.
        self.assertNotIn('HSplitView', self.view)
        # Nor in the app's propertiesPane section (the text between the two named declarations).
        self.assertNotIn('HSplitView', self.app.split('private var propertiesPane')[1].split('private func findInReport')[0])

    # Scenario: pin the accessibility modifiers. A failure means VoiceOver users would lose the one-element-per-fact
    # reading or the section headers.
    def test_each_fact_is_one_accessibility_element_and_sections_are_headers(self):
        # Text that must be present in the view source.
        for needed in ('.accessibilityLabel(fact.spoken)', '.accessibilityAddTraits(.isHeader)', 'accessibilityAction(named: "Show every source',
                       'accessibilityLabel("Sections")', 'accessibilityHint("Goes to this section")'):
            # Each fragment must be there.
            self.assertIn(needed, self.view)

    # Scenario: notices carry a severity word. A failure means severity would be shown by colour alone, which people who
    # cannot see colour would miss.
    def test_notices_say_their_severity_in_words_and_not_by_colour(self):
        # The view prints the notice's word.
        self.assertIn('notice.word', self.view)
        # The model defines the gentlest level's word.
        self.assertIn('"Worth knowing"', (SRC / 'apple' / 'PropertiesModel.swift').read_text(encoding='utf-8'))

    # Scenario: the format badge source. A failure means a logo or image asset (a trademark or licensing concern) was
    # added to badges.
    def test_badges_are_the_apps_own_plain_text_and_use_no_logo_or_image_asset(self):
        # The badge source.
        badge = (SRC / 'apple' / 'FormatBadge.swift').read_text(encoding='utf-8')
        # No SwiftUI Image.
        self.assertNotIn('Image(', badge)
        # No AppKit NSImage.
        self.assertNotIn('NSImage', badge)
        # The badge is drawn as plain text.
        self.assertIn('Text(verbatim: text)', badge)

    # Scenario: the detail levels. A failure means the old Standard/Full switch came back or the three levels
    # (Key facts, Standard, Everything) were renamed.
    def test_the_old_standard_full_switch_is_gone_and_the_three_levels_are_there(self):
        # The old setting type must be gone from the app.
        self.assertNotIn('MediaInfoDetail', self.app)
        # The model source.
        model = (SRC / 'apple' / 'PropertiesModel.swift').read_text(encoding='utf-8')
        # The three level names.
        for word in ('Key facts', 'Standard', 'Everything'):
            # Each appears as a quoted string.
            self.assertIn(f'"{word}"', model)

    # Scenario: the toolbar pieces of the Properties controls. A failure means the search box would no longer sit at the
    # right or shrink with the window (D-232, #389).
    def test_search_and_show_sit_at_the_right_with_a_responsive_search_box(self):
        # D-232 (#389): a flexible space before the search box, a wider gap, a width range and room for the focus outline.
        view = (SRC / 'apple' / 'PropertiesView.swift').read_text(encoding='utf-8')
        # Only the text of the PropertiesControls struct (between its declaration and the next MARK).
        controls = view.split('struct PropertiesControls')[1].split('// MARK: The body')[0]
        # 16-point gaps between controls.
        self.assertIn('HStack(spacing: 16)', controls)
        # A spacer that pushes the search box to the right.
        self.assertIn('Spacer(minLength: 16)', controls)
        # The search box width range.
        self.assertIn('minWidth: 120, idealWidth: 240, maxWidth: 320', controls)
        # A little side padding so the focus ring is not clipped.
        self.assertIn('.padding(.horizontal, 3)', controls)

    # Scenario: the app's Properties pane. A failure means changing the detail level would re-run the slow worker instead
    # of filtering what was already read.
    def test_a_changed_level_filters_and_never_starts_the_worker_again(self):
        # The text of the propertiesPane declaration up to the next declaration.
        controls = self.app.split('private var propertiesPane')[1].split('private func findInReport')[0]
        # The pane is bound to the stored level.
        self.assertIn('$workflow.propertiesLevel', controls)
        # The call that starts a fresh inspection for a changed detail level must not be there.
        self.assertNotIn('inspectProperties(source, changingDetail: true)', controls)

    # Scenario: the buttons of the pane. A failure means Find, Save, Copy, Measure or Stop was lost from the Properties
    # pane in an edit.
    def test_the_keep_find_copy_save_and_measure_controls_are_still_there(self):
        # The pane's source text.
        pane = self.app.split('private var propertiesPane')[1].split('private func findInReport')[0]
        # The labels that must remain.
        for needed in ('Button("Find"', 'Button("Save Report…"', 'Button("Copy Report")', 'Measure whole file:', 'Button("Stop")',
                       'Measure Again', 'PropertiesTextView(text: propertiesText'):
            # Each must be present.
            self.assertIn(needed, pane)

    # Scenario: the FFprobe text view and the worker start-up. A failure means the exact ffprobe text is no longer kept
    # for display, or the worker no longer runs in a fixed English UTF-8 locale (so its output could vary by region).
    def test_the_ffprobe_view_shows_the_exact_text_and_the_worker_has_a_stated_locale(self):
        # Reading code source.
        reading = (SRC / 'apple' / 'PropertiesReading.swift').read_text(encoding='utf-8')
        # Model source.
        modelled = (SRC / 'apple' / 'PropertiesModel.swift').read_text(encoding='utf-8')
        # The model keeps FFprobe's unmodified text.
        self.assertIn('raw["ffprobeText"]', modelled)
        # LC_ALL fixes all locale categories.
        self.assertIn('environment["LC_ALL"] = "en_US.UTF-8"', reading)
        # LANG fixes the language setting as well.
        self.assertIn('environment["LANG"] = "en_US.UTF-8"', reading)

    # Scenario: the Save Report panel. A failure means the report could no longer be saved as both text and JSON.
    def test_save_report_offers_text_and_json(self):
        # Reading code source.
        reading = (SRC / 'apple' / 'PropertiesReading.swift').read_text(encoding='utf-8')
        # The grouped text choice.
        self.assertIn('Text (grouped)', reading)
        # The JSON choice, with its schema version.
        self.assertIn('JSON (schema 1', reading)
        # The function that produces the JSON.
        self.assertIn('jsonExport', reading)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
