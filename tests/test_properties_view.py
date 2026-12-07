# The Swift side of the grouped Properties view: its model rules and, later, the real view in windows never shown (#349).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""tests/properties_model_check.swift is built with src/PropertiesModel.swift and run on the stored golden models in
tests/fixtures/properties. No window is opened. HOME and TMPDIR must be scratch folders when this runs; tests/preference_guard.py
checks that nothing appeared in the real ~/Library/Preferences. Skipped without swiftc."""
import os
from pathlib import Path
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


def build(testcase, folder, name, sources, extra=(), library=True):
    program = Path(folder, name)
    built = subprocess.run(
        ['/usr/bin/xcrun', 'swiftc', *(['-parse-as-library'] if library else []), '-swift-version', '5', '-suppress-warnings',
         '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
         *[str(SRC / s) for s in sources], *map(str, extra), '-o', str(program)],
        capture_output=True, text=True, timeout=900)
    testcase.assertEqual(built.returncode, 0, built.stderr[-3000:])
    return program


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class ModelRules(unittest.TestCase):
    def test_the_rules_hold_on_every_stored_model(self):
        with tempfile.TemporaryDirectory() as folder:
            program = build(self, folder, 'properties-model-check', ['PropertiesModel.swift'],
                            [ROOT / 'tests' / 'properties_model_check.swift'])
            ran = preference_guard.run(self, [program, ROOT / 'tests' / 'fixtures' / 'properties'], timeout=180)
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('DECODED')))
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RealView(unittest.TestCase):
    def test_the_real_view_lays_out_as_the_rules_say(self):
        """The sections list has the width the divider rule gives it, the facts take every other point, no label is cut off
        at Standard, a remembered width is kept, hiding the list gives the facts the whole width. Windows never shown."""
        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder, 'main.swift')
            main.write_text((ROOT / 'tests' / 'properties_layout_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            program = build(self, folder, 'properties-layout-check',
                            ['PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesTextView.swift', 'FormatBadge.swift', 'PaneSplit.swift',
                             'SettingsStore.swift'], [ROOT / 'tests' / 'memory_settings.swift', main], library=False)
            command = [program, ROOT / 'tests' / 'fixtures' / 'properties']
            pictures = os.environ.get('MEEDYA_LAYOUT_PICTURES')
            if pictures:
                command.append(pictures)
            ran = preference_guard.run(self, command, timeout=300)
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('MEASURED')))
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class WrappedText(unittest.TestCase):
    def test_long_lines_wrap_under_the_value_or_scroll_sideways(self):
        """The real text view in a window that is never shown: wrapped lines fit the width and continue under the value
        column, scrolling keeps them whole with a horizontal scroller, and the text itself is never changed."""
        with tempfile.TemporaryDirectory() as folder:
            main = Path(folder, 'main.swift')
            main.write_text((ROOT / 'tests' / 'properties_text_check.swift').read_text(encoding='utf-8'), encoding='utf-8')
            program = build(self, folder, 'properties-text-check',
                            ['PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesTextView.swift', 'FormatBadge.swift',
                             'PaneSplit.swift', 'SettingsStore.swift'], [main], library=False)
            ran = preference_guard.run(self, [program, ROOT / 'tests' / 'fixtures' / 'properties'], timeout=300)
            sys.stderr.write(''.join(line + '\n' for line in ran.stdout.splitlines() if line.startswith('MEASURED')))
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr[-3000:])
            self.assertEqual(ran.stdout.strip().splitlines()[-1], 'PASSED', ran.stdout)

    def test_the_setting_is_wired_in_settings_the_toolbar_and_the_view(self):
        app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        controls = (SRC / 'PropertiesView.swift').read_text(encoding='utf-8')
        text = (SRC / 'PropertiesTextView.swift').read_text(encoding='utf-8')
        self.assertIn('PropertiesTextView.swift', BUILD)
        self.assertIn('Long lines in the Properties text views', app)          # the Settings choice
        self.assertIn('PropertiesLongLinesPicker(choice: $longLines)', controls)  # the toolbar choice, same stored key
        self.assertEqual(app.count('@AppStorage(PropertiesLongLines.storageKey)'), 2)
        self.assertIn('case wrap = "Wrap"', text)
        self.assertIn('static var standard: PropertiesLongLines { .wrap }', text)   # wrapping is the default
        self.assertIn('wrap: PropertiesLongLines.value(of: longLines) == .wrap', app)
        self.assertNotIn('ReportView', app)

    def test_values_in_the_grouped_view_are_never_clipped(self):
        view = (SRC / 'PropertiesView.swift').read_text(encoding='utf-8')
        self.assertNotIn('Button("Show all")', view)       # D-197: no button hides the end of a value; the cap's own note stays
        self.assertNotIn('valueLimit', view)
        self.assertNotIn('.lineLimit(2).textSelection', view)
        self.assertIn('.textSelection(.enabled).fixedSize(horizontal: false, vertical: true)', view)


class NeverShown(unittest.TestCase):
    def test_the_check_never_brings_a_window_forward(self):
        text = (ROOT / 'tests' / 'properties_layout_check.swift').read_text(encoding='utf-8')
        for forbidden in ('orderFront', 'makeKeyAndOrderFront', 'orderFrontRegardless', '.activate(ignoringOtherApps', 'runModal'):
            self.assertNotIn(forbidden, text)
        self.assertIn('setActivationPolicy(.prohibited)', text)


class Source(unittest.TestCase):
    """What cannot be measured without a person: the way the code is written (D-190, #344)."""
    view = (SRC / 'PropertiesView.swift').read_text(encoding='utf-8')
    app = (SRC / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')

    def test_the_build_lists_the_new_files_for_the_app(self):
        line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        for name in ('PropertiesModel.swift', 'PropertiesView.swift', 'PropertiesReading.swift', 'FormatBadge.swift',
                     'PaneSplit.swift', 'SettingsStore.swift'):
            self.assertIn(f'"$sources/{name}"', line)

    def test_every_new_swift_file_in_the_build_exists_and_the_worker_modules_are_copied(self):
        for name in ('properties_model.py', 'properties_read.py', 'properties_ours.py'):
            self.assertIn(name, BUILD)
            self.assertTrue((SRC / name).is_file())

    def test_values_are_drawn_as_plain_text_never_as_markdown(self):
        self.assertIn('Text(verbatim: fact.label)', self.view)
        self.assertIn('Text(verbatim: fact.value)', self.view)
        for line in self.view.splitlines():
            if 'Text(' in line and 'fact.value' in line:
                self.assertIn('verbatim', line, line)

    def test_the_split_uses_pane_split_and_not_hsplitview(self):
        self.assertIn('PaneSplit(.sideBySide, rule: PaneLayout.propertiesSidebar', self.view)
        self.assertNotIn('HSplitView', self.view)
        self.assertNotIn('HSplitView', self.app.split('private var propertiesPane')[1].split('private func findInReport')[0])

    def test_each_fact_is_one_accessibility_element_and_sections_are_headers(self):
        for needed in ('.accessibilityLabel(fact.spoken)', '.accessibilityAddTraits(.isHeader)', 'accessibilityAction(named: "Show every source',
                       'accessibilityLabel("Sections")', 'accessibilityHint("Goes to this section")'):
            self.assertIn(needed, self.view)

    def test_notices_say_their_severity_in_words_and_not_by_colour(self):
        self.assertIn('notice.word', self.view)
        self.assertIn('"Worth knowing"', (SRC / 'PropertiesModel.swift').read_text(encoding='utf-8'))

    def test_badges_are_the_apps_own_plain_text_and_use_no_logo_or_image_asset(self):
        badge = (SRC / 'FormatBadge.swift').read_text(encoding='utf-8')
        self.assertNotIn('Image(', badge)
        self.assertNotIn('NSImage', badge)
        self.assertIn('Text(verbatim: text)', badge)

    def test_the_old_standard_full_switch_is_gone_and_the_three_levels_are_there(self):
        self.assertNotIn('MediaInfoDetail', self.app)
        model = (SRC / 'PropertiesModel.swift').read_text(encoding='utf-8')
        for word in ('Key facts', 'Standard', 'Everything'):
            self.assertIn(f'"{word}"', model)

    def test_search_and_show_sit_at_the_right_with_a_responsive_search_box(self):
        # D-232 (#389): a flexible space before the search box, a wider gap, a width range and room for the focus outline.
        view = (SRC / 'PropertiesView.swift').read_text(encoding='utf-8')
        controls = view.split('struct PropertiesControls')[1].split('// MARK: The body')[0]
        self.assertIn('HStack(spacing: 16)', controls)
        self.assertIn('Spacer(minLength: 16)', controls)
        self.assertIn('minWidth: 120, idealWidth: 240, maxWidth: 320', controls)
        self.assertIn('.padding(.horizontal, 3)', controls)

    def test_a_changed_level_filters_and_never_starts_the_worker_again(self):
        controls = self.app.split('private var propertiesPane')[1].split('private func findInReport')[0]
        self.assertIn('$workflow.propertiesLevel', controls)
        self.assertNotIn('inspectProperties(source, changingDetail: true)', controls)

    def test_the_keep_find_copy_save_and_measure_controls_are_still_there(self):
        pane = self.app.split('private var propertiesPane')[1].split('private func findInReport')[0]
        for needed in ('Button("Find"', 'Button("Save Report…"', 'Button("Copy Report")', 'Measure whole file:', 'Button("Stop")',
                       'Measure Again', 'PropertiesTextView(text: propertiesText'):
            self.assertIn(needed, pane)

    def test_the_ffprobe_view_shows_the_exact_text_and_the_worker_has_a_stated_locale(self):
        reading = (SRC / 'PropertiesReading.swift').read_text(encoding='utf-8')
        modelled = (SRC / 'PropertiesModel.swift').read_text(encoding='utf-8')
        self.assertIn('raw["ffprobeText"]', modelled)
        self.assertIn('environment["LC_ALL"] = "en_US.UTF-8"', reading)
        self.assertIn('environment["LANG"] = "en_US.UTF-8"', reading)

    def test_save_report_offers_text_and_json(self):
        reading = (SRC / 'PropertiesReading.swift').read_text(encoding='utf-8')
        self.assertIn('Text (grouped)', reading)
        self.assertIn('JSON (schema 1', reading)
        self.assertIn('jsonExport', reading)


if __name__ == '__main__':
    unittest.main()
