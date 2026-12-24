"""Checks of the one table of option names (src/apple/OptionText.swift, D-530): every option has an everyday title, an 'i' note and a
technical name, the panels read their names from it, and no old name is left in the source, the README or the guide.
Copyright © 2026 MWBM Partners. All rights reserved."""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from swift_source import app_source  # the app file plus the files split out of it

# The table's text.
TABLE = (ROOT / 'src' / 'apple' / 'OptionText.swift').read_text(encoding='utf-8')
# The names the options had before D-530; none may remain anywhere a person or a test reads.
OLD_NAMES = ('Add AAC Companions', 'Allow AAC Parameter Changes', 'Add ALAC Companions', 'Add FLAC Companions', 'Embed CEA-608',
             'Embed CEA-708', 'Add CEA-608 Track', 'Add CEA-708 Track', 'Save Tagged Media and Sidecars', 'Generate Jellyfin Trickplay',
             'Look Up Catalog Metadata', 'Download Catalog Artwork', 'Also make an Eclipsa', 'Put the Eclipsa',
             'Replace Same-Format Sources', 'Move Source to Trash After Export')
# The names the owner chose, which must be exactly these (D-530).
OWNER_TITLES = ('Add an AAC copy of the sound for players that need it', 'Add closed captions (CEA-608)',
                'Add closed captions (CEA-708)', 'Save tags, artwork and library files', 'Make preview pictures for Jellyfin',
                'Allow small changes in the AAC copy', 'Add a lossless copy for Apple devices (ALAC)',
                'Add a lossless copy for other players (FLAC)', 'Look up film and TV details online',
                'Download artwork for the match', 'Also save a separate Eclipsa Audio (IAMF) copy',
                'Also put Eclipsa Audio (IAMF) sound inside the MP4',
                'Replace the original when the format stays the same (original goes to the Trash)',
                'Move the original to the Trash after a new copy is saved')


# Reads each `static let x = OptionTextEntry(title:, note:, technical:)` of the table as a dict of its three strings.
def entries():
    """Return {name: {'title':…, 'note':…, 'technical':…}} for every entry in the table."""
    found = {}
    pattern = re.compile(r'static let (\w+) = OptionTextEntry\(\s*title: "((?:[^"\\]|\\.)*)",\s*note: "((?:[^"\\]|\\.)*)",\s*technical: "((?:[^"\\]|\\.)*)"\)')
    for name, title, note, technical in pattern.findall(TABLE):
        found[name] = {'title': title, 'note': note, 'technical': technical}
    return found


# The table and its use.
class OptionTextTable(unittest.TestCase):
    # Scenario: every entry has a title, a note and a technical name, none empty. A failure names the entry.
    def test_every_option_has_a_title_a_note_and_a_technical_name(self):
        table = entries()
        self.assertGreaterEqual(len(table), 24)
        for name, words in table.items():
            for part in ('title', 'note', 'technical'):
                self.assertTrue(words[part].strip(), f'{name} has no {part}')

    # Scenario: the list `all` names every entry once, so a new entry cannot be left out of the checks.
    def test_the_list_holds_every_entry(self):
        table = entries()
        listed = re.findall(r'\("(\w+)", (\w+)\)', TABLE)
        self.assertEqual(sorted(name for _, name in listed), sorted(table))
        self.assertEqual(len({key for key, _ in listed}), len(listed))

    # Scenario: the owner's exact names are in the table.
    def test_the_owners_names_are_used_exactly(self):
        titles = {words['title'] for words in entries().values()}
        for title in OWNER_TITLES:
            self.assertIn(title, titles)

    # Scenario: the panels get every title and note from the table and show the 'i' button; no old name is left.
    def test_no_old_name_is_left_and_the_panels_use_the_table(self):
        app = app_source()
        sources = '\n'.join(p.read_text(encoding='utf-8') for p in (ROOT / 'src' / 'apple').glob('*.swift'))
        for old in OLD_NAMES:
            self.assertNotIn(old, sources, old)
            self.assertNotIn(old, (ROOT / 'README.md').read_text(encoding='utf-8'), old)
            self.assertNotIn(old, (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8'), old)
        self.assertIn('OptionInfoButton(entry: entry)', app)
        self.assertIn('struct OptionInfoButton: View', app)

    # Scenario: the table is pure text, so the rules file may use it (no window, no settings).
    def test_the_table_is_pure(self):
        for word in ('import SwiftUI', 'import AppKit', 'UserDefaults'):
            self.assertNotIn(word, TABLE)
        self.assertIn('OptionText.swift', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
