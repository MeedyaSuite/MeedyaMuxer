"""Every worker module that remux_helper.py imports, directly or through another module, is copied by BuildApp.command.

A module missing from the list stops an app built from the commit at start-up for every job.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'


def needed(start='remux_helper'):
    modules = {path.stem for path in SRC.glob('*.py')}
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        text = (SRC / f'{name}.py').read_text(encoding='utf-8')
        for found in re.findall(r'^\s*(?:from|import)\s+([A-Za-z_]\w*)', text, re.M):
            if found in modules:
                todo.append(found)
        for found in re.findall(r"import_module\(['\"](\w+)", text):
            if found in modules:
                todo.append(found)
    return seen


class BuildListTests(unittest.TestCase):
    def test_every_imported_worker_module_is_copied_into_the_app(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        listed = set(re.search(r'cp "\$sources"/\{([^}]*)\}', build).group(1).split(','))
        missing = sorted(name for name in needed() if f'{name}.py' not in listed)
        self.assertEqual(missing, [], f'not copied by BuildApp.command: {missing}')


    def test_the_generate_edition_sheet_is_in_the_app_compile_list(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        line = next(line for line in build.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        listed = re.findall(r'"\$sources/([A-Za-z_]+\.swift)"', line)
        # The sheet is compiled with the app, and every file named there exists.
        self.assertIn('EditionFilterSheet.swift', listed)
        self.assertEqual([name for name in listed if not (SRC / name).is_file()], [])
        # The worker side of the sheet is copied too (the sheet calls --generate-edition).
        copied = set(re.search(r'cp "\$sources"/\{([^}]*)\}', build).group(1).split(','))
        self.assertLessEqual({'edition_filter.py', 'ordered_editions.py', 'chapter_files.py'}, copied)


if __name__ == '__main__':
    unittest.main()
