# Keep the in-app guide readable by the app and in step with its screens.
# Copyright © 2026 MWBM Partners. All rights reserved.
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
TOPICS = re.findall(r'^## (.+)$', GUIDE, re.M)


class UserGuideTests(unittest.TestCase):
    def test_every_tab_has_a_topic(self):
        # The question-mark button opens the topic named after the tab in view.
        cases = re.search(r'enum WorkflowTab: String \{\s*case ([^\n}]+)', APP).group(1)
        for case in cases.split(','):
            self.assertIn(case.strip().capitalize(), TOPICS)

    def test_topic_names_are_unique(self):
        self.assertEqual(len(TOPICS), len(set(TOPICS)))

    def test_only_formatting_the_app_can_show(self):
        for line in GUIDE.splitlines():
            self.assertFalse(line.startswith(('|', '```', '>', '    ', '  - ', '####')), line)
            self.assertNotRegex(line, r'\]\(')

    def test_joining_explains_starts_and_sound(self):
        joining = GUIDE.split('\n## Joining\n', 1)[1].split('\n## ', 1)[0]
        for heading in ('Starting a section on any frame', 'Sound at join points'):
            self.assertIn(f'\n### {heading}\n', joining)

    def test_files_that_hide_pictures_are_explained(self):
        for topic, heading in (('Remuxing', 'Files that hide pictures'),
                               ('Joining', 'Files that hide pictures in a join')):
            text = GUIDE.split(f'\n## {topic}\n', 1)[1].split('\n## ', 1)[0]
            self.assertIn(f'\n### {heading}\n', text)

    def test_every_guide_button_opens_a_topic_that_exists(self):
        found = set(re.findall(r'GuideButton\(topic: "([^"]+)"\)', APP))
        self.assertTrue({'Trim player', 'Chapter editor', 'Settings', 'Remuxing'} <= found, found)
        for topic in found:
            self.assertIn(topic, TOPICS)

    def test_every_topic_has_a_body_and_can_be_reached_by_the_list_and_the_search(self):
        sections = re.split(r'^## ', GUIDE, flags=re.M)[1:]
        self.assertEqual(len(sections), len(TOPICS))
        for section in sections:
            title, _, body = section.partition('\n')
            # The app shows each topic's non-empty lines, and finds a topic by any word of its title or text.
            self.assertTrue(any(line.strip() for line in body.splitlines()), f'{title} is empty')
        # The Settings topic names every Settings tab, and the new tabs have words of their own.
        layout = (ROOT / 'src' / 'SettingsLayout.swift').read_text(encoding='utf-8')
        tabs = re.findall(r'return "([^"]+)"', layout[layout.index('var title'):layout.index('var symbol')])
        self.assertEqual(len(tabs), 11, tabs)
        settings = GUIDE.split('\n## Settings\n', 1)[1].split('\n## ', 1)[0]
        for tab in tabs:
            self.assertIn(f'**{tab}**', settings, tab)

    def test_nothing_the_new_behaviour_made_untrue_is_left(self):
        for stale in ('save dialog', 'Joined Clips', ' - remux copy', 'choose an unused filename', 'and give the new file a name',
                      'asks once'):
            self.assertNotIn(stale, GUIDE, stale)
        for needed in ('File name', 'Stop and Quit', 'Open Automation Settings', 'Leftover working folders',
                       'Keeping the Mac awake', 'Progress and time left', 'BCP 47', 'Reset Layout'):
            self.assertIn(needed, GUIDE, needed)

    def test_build_copies_the_guide(self):
        self.assertIn('docs/USER_GUIDE.md', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
