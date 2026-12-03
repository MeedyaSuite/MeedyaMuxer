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

    def test_build_copies_the_guide(self):
        self.assertIn('docs/USER_GUIDE.md', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
