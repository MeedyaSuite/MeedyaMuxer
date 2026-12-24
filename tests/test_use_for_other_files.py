# "Use for Other Files…" and the Custom badge tooltip (D-532, issue #695).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source rules for copying one file's own option changes to other files: only the person's own sparse changes travel, choices tied to
one file's own tracks are never copied and the sheet says so, the sheet lists the other files with ticks, and the Custom badge has a
tooltip naming what differs. The pure copy rule is run by test_option_resolver.py (tests/option_resolver_check.swift)."""
import re
import unittest
from pathlib import Path
from swift_source import app_source

ROOT = Path(__file__).resolve().parents[1]
APP = app_source()
OPTIONS = (ROOT / 'src' / 'apple' / 'QueueOptions.swift').read_text(encoding='utf-8')
EDITOR = (ROOT / 'src' / 'apple' / 'FileOptionsEditor.swift').read_text(encoding='utf-8')
ROW = (ROOT / 'src' / 'apple' / 'InputFileRow.swift').read_text(encoding='utf-8')
MAIN = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


class UseForOtherFiles(unittest.TestCase):
    # Scenario: track-tied options are never copied, and the sheet says so.
    def test_track_tied_choices_are_not_copied_and_the_sheet_says_so(self):
        tied = re.search(r'tiedToOwnTracks: Set<String> = \[([^\]]*)\]', OPTIONS).group(1)
        for name in ('hdrByStream', 'reencodeByStream', 'programmes'):
            self.assertIn(f'"{name}"', tied)
        self.assertIn('hasPrefix("choose:")', OPTIONS)
        for words in ('single tracks', 'ALAC donor', 'channels', 'picture shape chosen by number'):
            self.assertIn(words, EDITOR)

    # Scenario: the copy uses the resolver's carried rule on the person's own changes, never a full copy of the options.
    def test_copy_carries_only_the_persons_changes(self):
        self.assertIn('OptionResolver.carried(from: record, onto: overrides[target]', MAIN)
        self.assertIn('func recordToCopy(from source: URL', MAIN)
        self.assertNotIn('overrides[target] = effectiveOptions', MAIN)

    # Scenario: a format the other file cannot hold is left out for that file, and said.
    def test_a_format_the_file_cannot_hold_is_left_out(self):
        self.assertIn('name == "format" && !canHoldFormat', MAIN)
        self.assertIn('Left out where the file cannot have them', MAIN)

    # Scenario: the sheet lists the other files with ticks; an unread file cannot be ticked; the button is in Edit Options and the row menu.
    def test_the_sheet_and_its_entry_points(self):
        self.assertIn('struct UseForOtherFilesSheet', EDITOR)
        self.assertIn('Button("Use for Other Files…")', EDITOR)
        self.assertIn('.disabled(!entry.ready)', EDITOR)
        self.assertIn('Button("Use Options for Other Files…")', ROW)
        self.assertIn('$workflow.copyOfferFromMenu', MAIN)

    # Scenario: the Custom badge has a tooltip naming what differs from Batch Defaults.
    def test_custom_badge_tooltip(self):
        self.assertIn('.help(workflow.customTooltip(for: source))', ROW)
        self.assertIn('Differs from Batch Defaults: ', MAIN)

    # Scenario: every option has a plain-words label, so the tooltip and the sheet never show a raw name.
    def test_every_option_has_a_label(self):
        table = OPTIONS[OPTIONS.index('static let fields'):OPTIONS.index('/// Plain words for each option')]
        names = set(re.findall(r'OptionField\("(\w+)"', table))
        labels = OPTIONS[OPTIONS.index('static let optionLabels'):OPTIONS.index('static let tiedToOwnTracks')]
        self.assertEqual(names, set(re.findall(r'"(\w+)": "', labels)))

    # Scenario: the guide explains it.
    def test_user_guide(self):
        self.assertIn('Use for Other Files', GUIDE)


if __name__ == '__main__':
    unittest.main()
