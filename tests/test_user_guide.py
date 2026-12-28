# Keep the in-app guide readable by the app and in step with its screens.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Regular expressions pull headings and names out of the guide and Swift source.
import re
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# The in-app user guide text (Markdown).
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
# The app source, searched for tabs and guide buttons.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
# Every second-level heading of the guide is a topic title (re.M makes ^ and $ match per line).
TOPICS = re.findall(r'^## (.+)$', GUIDE, re.M)


# Protects: the in-app guide (docs/USER_GUIDE.md) stays in the restricted format the app can
# display, has a topic for every screen, and does not describe behaviour that has changed.
# A failure means the help is missing, unreadable in the app, or out of date. These tests
# read files as text only.
class UserGuideTests(unittest.TestCase):
    # Scenario: each workflow tab named in the Swift enum WorkflowTab must have a guide topic
    # with the same name capitalised, because the question-mark button opens it.
    def test_every_tab_has_a_topic(self):
        # Why: the guide button opens the topic named after the visible tab.
        # The question-mark button opens the topic named after the tab in view.
        # Capture the comma-separated case list from the enum's first 'case' line.
        cases = re.search(r'enum WorkflowTab: String \{\s*case ([^\n}]+)', APP).group(1)
        # Each tab name.
        for case in cases.split(','):
            # The topic list has that name with a capital letter.
            self.assertIn(case.strip().capitalize(), TOPICS)

    # Scenario: two topics with the same title would make the button and search ambiguous.
    def test_topic_names_are_unique(self):
        # Number of topics equals the number of distinct titles.
        self.assertEqual(len(TOPICS), len(set(TOPICS)))

    # Scenario: the app's guide viewer shows plain paragraphs, ## and ### headings and simple
    # lists only. No tables, code fences, quotes, deep indents, nested bullets, #### headings or
    # Markdown links may appear.
    def test_only_formatting_the_app_can_show(self):
        # Check each line.
        for line in GUIDE.splitlines():
            # No line may start with a table bar, code fence, quote, four spaces, nested bullet or fourth-level heading.
            self.assertFalse(line.startswith(('|', '```', '>', '    ', '  - ', '####')), line)
            # No '](' which would mean a link.
            self.assertNotRegex(line, r'\]\(')

    # Scenario: the Joining topic has the two sub-sections about starting a section on any frame
    # and about sound at join points.
    def test_joining_explains_starts_and_sound(self):
        # Take the text after the Joining heading up to the next topic.
        joining = GUIDE.split('\n## Joining\n', 1)[1].split('\n## ', 1)[0]
        # The two required sub-headings.
        for heading in ('Starting a section on any frame', 'Sound at join points'):
            # Each appears as a third-level heading on its own line.
            self.assertIn(f'\n### {heading}\n', joining)

    # Scenario: Remuxing and Joining each explain files that hide pictures, so users learn why some
    # files need special treatment.
    def test_files_that_hide_pictures_are_explained(self):
        # Pairs of topic and required sub-heading: Remuxing...
        for topic, heading in (('Remuxing', 'Files that hide pictures'),
                               # ...and Joining, which has its own wording.
                               ('Joining', 'Files that hide pictures in a join')):
            # Text of that topic.
            text = GUIDE.split(f'\n## {topic}\n', 1)[1].split('\n## ', 1)[0]
            # The sub-heading is present.
            self.assertIn(f'\n### {heading}\n', text)

    # Scenario: every GuideButton(topic: "...") in the app names a real topic, and the four
    # expected ones exist. A failure means a help button opens nothing.
    def test_every_guide_button_opens_a_topic_that_exists(self):
        # All topic names used by buttons.
        found = set(re.findall(r'GuideButton\(topic: "([^"]+)"\)', APP))
        # Subset check: these four buttons must exist (guards against the regex matching nothing).
        self.assertTrue({'Trim player', 'Chapter editor', 'Settings', 'Remuxing'} <= found, found)
        # Each topic named by a button...
        for topic in found:
            # ...must be a guide topic.
            self.assertIn(topic, TOPICS)

    # Scenario: every topic has some text (so the app has something to show and search), and the
    # Settings topic names all 11 Settings tabs in bold. A failure means an empty topic or a new
    # settings tab with no help.
    def test_every_topic_has_a_body_and_can_be_reached_by_the_list_and_the_search(self):
        # Split the guide at each topic heading; drop the text before the first.
        sections = re.split(r'^## ', GUIDE, flags=re.M)[1:]
        # One section per topic.
        self.assertEqual(len(sections), len(TOPICS))
        # Each topic.
        for section in sections:
            # First line is the title, the rest is the body.
            title, _, body = section.partition('\n')
            # The app shows non-empty lines, so a body of blank lines would show nothing.
            # The app shows each topic's non-empty lines, and finds a topic by any word of its title or text.
            # At least one non-blank line; the title is the failure message.
            self.assertTrue(any(line.strip() for line in body.splitlines()), f'{title} is empty')
        # Next, check the Settings topic against the Settings layout source.
        # The Settings topic names every Settings tab, and the new tabs have words of their own.
        # Read the settings layout Swift.
        layout = (ROOT / 'src' / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8')
        # Every 'return "Name"' between the title and symbol properties is a tab title.
        tabs = re.findall(r'return "([^"]+)"', layout[layout.index('var title'):layout.index('var symbol')])
        # There are 11 tabs; if one is added this number must be updated deliberately along with the guide.
        self.assertEqual(len(tabs), 11, tabs)
        # The Settings topic text.
        settings = GUIDE.split('\n## Settings\n', 1)[1].split('\n## ', 1)[0]
        # Each tab...
        for tab in tabs:
            # ...appears in bold in the Settings topic.
            self.assertIn(f'**{tab}**', settings, tab)

    # Scenario: old wording that no longer matches the app must be gone, and wording for newer
    # features must be present. A failure means the guide describes behaviour that was changed,
    # or lacks a feature that was added.
    def test_nothing_the_new_behaviour_made_untrue_is_left(self):
        # Phrases of the old behaviour (save dialogs, old names, filename prompts)...
        for stale in ('save dialog', 'Joined Clips', ' - remux copy', 'choose an unused filename', 'and give the new file a name',
                      # ...that must not appear any more.
                      'asks once'):
            # The phrase is absent; it is also the failure message.
            self.assertNotIn(stale, GUIDE, stale)
        # Phrases for current features that must be explained...
        for needed in ('File name', 'Stop and Quit', 'Open Automation Settings', 'Leftover working folders',
                       # ...including the BCP 47 language tag standard and the Reset Layout button.
                       'Keeping the Mac awake', 'Progress and time left', 'BCP 47', 'Reset Layout'):
            # The phrase is present.
            self.assertIn(needed, GUIDE, needed)

    # Scenario: the build script mentions docs/USER_GUIDE.md, so the guide is bundled into the
    # app. A failure means a built app has no help. (A weak check: it only looks for the path text.)
    def test_build_copies_the_guide(self):
        # The build script text contains the guide path.
        self.assertIn('docs/USER_GUIDE.md', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


# Allows running this file directly.
if __name__ == '__main__':
    unittest.main()
