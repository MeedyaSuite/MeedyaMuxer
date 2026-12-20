# Checks that the in-app guide (docs/USER_GUIDE.md) covers the screens, the chapter editor topics and the
# build 83 and 84 settings that the app really has. Run with:
#   PYTHONPATH=src:tests python3 -m unittest tests.test_guide_coverage
# Copyright © 2026 MWBM Partners. All rights reserved.
# Regular expressions pull screen titles and labels out of the Swift source.
import re
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# The in-app user guide (Markdown), read as text.
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
# Every Swift source file, joined, so a label can be found wherever it is defined.
SWIFT = '\n'.join(p.read_text(encoding='utf-8') for p in sorted((ROOT / 'src' / 'apple').glob('*.swift')))
# The app's main window source, which holds the workflow tab enum.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# The Settings sections (SettingsSection) and their titles.
LAYOUT = (ROOT / 'src' / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8')
# The guide's "## " topics, and the body of the Chapter editor topic (up to the next "## " topic).
TOPICS = re.findall(r'^## (.+)$', GUIDE, re.M)
CHAPTER_EDITOR = GUIDE.split('\n## Chapter editor\n', 1)[1].split('\n## ', 1)[0]


def guide_has_heading_or_passage(text):
    """True when the guide has a '### ' heading with this text, or the text appears in a passage."""
    return ('### ' + text) in GUIDE or text in GUIDE


# Protects: the guide names every tab, Settings page, chapter editor topic and new setting the app shows,
# so a person can find the help for each. A failure names the missing screen, topic or label.
class GuideCoverageTests(unittest.TestCase):
    # Scenario: every Settings page (SettingsSection) has a title the guide uses.
    def test_every_settings_page_is_named_in_the_guide(self):
        # The titles are the return values of the 'var title' property of SettingsSection.
        titles = re.findall(r'return "([^"]+)"', LAYOUT[LAYOUT.index('var title'):LAYOUT.index('var symbol')])
        # There are 11 pages; a new page must get guide text on purpose.
        self.assertEqual(len(titles), 11, titles)
        # Each page title appears in the guide.
        for title in titles:
            self.assertIn(title, GUIDE, title)
        # The Settings topic names each page in bold (the list in the guide).
        settings = GUIDE.split('\n## Settings\n', 1)[1].split('\n## ', 1)[0]
        for title in titles:
            self.assertIn('**' + title + '**', settings, title)

    # Scenario: every workflow tab (Remuxing, Joining, Queue, Properties, Metadata) has its own topic.
    def test_every_tab_has_a_topic(self):
        # The enum WorkflowTab in the main window source lists the tabs as lower-case names.
        cases = re.search(r'enum WorkflowTab: String \{\s*case ([^\n}]+)', APP).group(1)
        names = [case.strip().capitalize() for case in cases.split(',')]
        self.assertEqual(set(names), {'Remuxing', 'Joining', 'Queue', 'Properties', 'Metadata'}, names)
        for name in names:
            self.assertIn('\n## ' + name + '\n', GUIDE, name)

    # Scenario: the sheets and windows a person meets each have a passage in the guide.
    def test_every_sheet_is_named_in_the_guide(self):
        # Sheet and window titles as the source writes them, each checked to exist in the source first.
        sheets = [
            'Suggest Chapters',        # the Suggest Chapters sheet (chapter editor)
            'Remove Black Bars',       # the black-bar sheet on a chapter picture
            'Black Bars in This Video',  # the sheet that finds black-bar stretches of a whole video (#618)
            'Time Machine backs up to the drive this job saves to',  # the Time Machine dialog (D-342)
            'Some chapter details would not be kept',                # the chapter details box (D-347)
            'Trim',                    # the trim player (Command-T)
            'Save from a Disc',        # the disc sheet (D-484)
            'Choose Scenes',           # the scene list inside the disc sheet (D-484)
        ]
        for sheet in sheets:
            self.assertIn(sheet, SWIFT, 'source has no sheet called ' + sheet)
            self.assertIn(sheet, GUIDE, 'guide does not name ' + sheet)

    # Scenario: every word of the disc sheet and its menu item is in the source and in the guide (D-484).
    def test_disc_sheet_words_are_in_source_and_guide(self):
        words = ['Open Disc or Disc Image…', 'Choose Disc Image or Folder…', 'May choose scenes', 'Choose Scenes…',
                 'Start From', "Back to the Disc's Order", 'A chapter at every scene', 'Use Again at End of List']
        for word in words:
            self.assertIn(word, SWIFT, 'source has no ' + word)
            self.assertIn(word, GUIDE, 'guide does not name ' + word)
        self.assertIn('Discs', TOPICS)

    # Scenario: every topic of the chapter editor is a heading (or a clearly findable passage) in its section.
    def test_every_chapter_editor_topic_has_a_heading(self):
        # Fixed list: each topic the chapter editor offers, as the guide names it.
        topics = [
            'Opening the editor',
            'The window\'s layout',
            'Adding and moving chapters',
            'Deleting a chapter',
            'Suggesting chapters',
            'Chapter pictures for new chapters',
            'Picking times with the player',
            'Chapter time precision',
            'Names in several languages',
            'Chapter pictures',
            'Chapter sets and sub-chapters',
            'What each format keeps',
            'Saving without remuxing',
            'Using chapters for a remux',
            'Importing and exporting',
            'Checks before saving',
        ]
        for topic in topics:
            self.assertIn('\n### ' + topic + '\n', CHAPTER_EDITOR, topic)

    # Scenario: the chapter editor passages for the build 84 chapter rules name the rules, not only the headings.
    def test_chapter_rules_are_described(self):
        # Each phrase is a fact the app does (D-345, D-346, D-347, D-344, S8, S9, S10).
        phrases = [
            'Shortest first and last chapter',   # D-345 setting label
            'How many chapters',                 # S8 picker label
            'Fewer', 'Normal', 'More', 'Custom',  # the three steps and the custom state
            'Add a picture to each new chapter', # D-344 tick box label
            'renumbered',                        # D-346 renumbering rule
            'Some chapter details would not be kept',  # D-347 box title
            'cancels the whole Add',             # S9
            'Colours approximate',               # D-368 note beside HDR pictures
            'Not kept in MKV files',             # D-367 note beside pictures an MKV cannot keep
            'no gap and no overlap',             # D-369 missing chapter ends filled in the remux editor
        ]
        for phrase in phrases:
            self.assertIn(phrase, CHAPTER_EDITOR, phrase)

    # Scenario: each setting label that build 83 or 84 added is in the source and in the guide.
    def test_every_new_setting_label_is_in_the_guide(self):
        # Labels exactly as the Swift source writes them (checked against the source below).
        labels = [
            # Time Machine (D-342, Settings, General): TimeMachineText.settingTitle.
            'Stop a running Time Machine backup when a job saves to the Time Machine drive',
            # Suggest Chapters (D-344, D-343, D-345): the sheet and Settings, Chapters.
            'Add a picture to each new chapter',
            'Shortest first and last chapter',
            'How many chapters',
            # IAMF sound inside the movie (D-309, #345): the Metadata and Remux tick box.
            'Put the Eclipsa Audio (IAMF) sound inside the movie as an extra track',
            # Dolby Vision on more than one video track (D-362): Settings, Remuxing picker and its second choice.
            'Add Dolby Vision to',
            'Every video track that can take it',
            # Credits, bundled tools section (D-339).
            'Bundled tools',
        ]
        for label in labels:
            self.assertIn(label, SWIFT, 'the source no longer has the label: ' + label)
            self.assertIn(label, GUIDE, 'the guide does not name the label: ' + label)

    # Scenario: the build 84 topics that are not a single label are still findable in the guide.
    def test_build_84_topics_are_findable(self):
        for topic in ['Time Machine drive', 'Stop after a save', 'Sound labels', 'Credits', 'Shortest first and last chapter']:
            self.assertTrue(guide_has_heading_or_passage(topic), topic)

    # Scenario: the sidecar picture rules (D-375) are described in the guide.
    def test_sidecar_picture_rules_are_described(self):
        for phrase in ['Pictures saved beside a file', 'season39-poster.jpg', 'so no picture was used from this source', 'no longer used']:
            self.assertIn(phrase, GUIDE, phrase)

    # Scenario: the Credits page's FDK line in a Plus build is described (D-333, D-339), and the guide
    # quotes the same words the app shows.
    def test_plus_build_line_is_quoted_from_the_source(self):
        line = 'This copy contains Fraunhofer FDK AAC for internal testing. It must not be distributed.'
        self.assertIn(line, SWIFT)
        self.assertIn(line, GUIDE)

    # Scenario: the guide does not carry the app's internal variable names (the tag names that the app
    # writes, such as isBinaural, are real file tags and may stay).
    def test_no_internal_names_in_the_guide(self):
        for raw in ['iamfInMovie', 'timeMachineAnswer', 'stopTimeMachine']:
            self.assertNotIn(raw, GUIDE, raw)


    # Scenario: the guide names the automatic chapter pictures setting, the per-file switch and the Generate button as the app words them.
    def test_automatic_chapter_pictures_are_described(self):
        # Each label is in the Swift source as written, and in the guide.
        for label in ('Make chapter pictures automatically', 'Generate Chapter Pictures',
                      'Make pictures for chapters without one (this file)'):
            self.assertIn(label, SWIFT, label)
            self.assertIn(label, GUIDE, label)
        # The old wording is gone from both.
        self.assertNotIn('Give chapters without a picture the first frame of the chapter', GUIDE)
        self.assertNotIn('Give chapters without a picture the first frame of the chapter', SWIFT)

    # Scenario: the smarter automatic chapter picture (D-374) and its setting are described, with the fix's new name.
    def test_smarter_chapter_picture_is_described(self):
        # The setting's words are in the source and the guide.
        for phrase in ('Look up to', 'into each chapter', 'Add Pictures for the Others'):
            self.assertIn(phrase, SWIFT, phrase)
            self.assertIn(phrase, GUIDE, phrase)
        # The guide says what the choice does.
        for phrase in ('first clear picture without text', 'the chapter\'s first frame', 'never taken from the next chapter'):
            self.assertIn(phrase, GUIDE, phrase)
        # The old name is gone.
        self.assertNotIn('Use First Frame for the Others', GUIDE)
        self.assertNotIn('Use First Frame for the Others', SWIFT)

    # Scenario: the raised picture ceilings, the grab size and the format-limit rule (D-377) are described in the guide.
    def test_picture_ceilings_are_described(self):
        for phrase in ('up to 10000 pixels for cover art and 4320 (8K) for chapter pictures', 'follow the chapter picture number',
                       'only as far as that file needs and no further', 'raised to 10000 and 4320'):
            self.assertIn(phrase, GUIDE, phrase)
        # The old statements are gone.
        for old in ('it cannot be raised', 'at most 1280 pixels wide', 'can only be made smaller'):
            self.assertNotIn(old, GUIDE, old)
        # The Settings text says the same.
        self.assertIn('You can raise them to', SWIFT)


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
