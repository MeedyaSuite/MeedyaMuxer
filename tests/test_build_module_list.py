# Check that BuildApp.command copies every worker module the app needs.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: a source-text guard (it reads src/*.py and BuildApp.command, it
# does not run the build). It fits the project as the cheap early warning that
# a new Python module was added to src/ but not to the app bundle's copy list.

"""Every worker module that remux_helper.py imports, directly or through another module, is copied by BuildApp.command.

A module missing from the list stops an app built from the commit at start-up for every job.
"""
# re does the pattern matching over source text.
import re
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# Standard-library test runner.
import unittest
# Path for file access independent of the working directory.
from pathlib import Path

# Repository root: tests/x.py -> parents[1].
ROOT = Path(__file__).resolve().parents[1]
# Folder holding the worker and app sources.
SRC = ROOT / 'src'


# Walk imports starting at one module and return the set of src/ module names
# reachable from it, both through import statements and importlib's
# import_module('name') calls. Reads files only; raises FileNotFoundError if a
# module in the set has no .py file (cannot happen for names taken from glob).
def needed(start='remux_helper'):
    # Names of every Python module that exists in src/ (so standard-library imports are ignored).
    modules = {path.stem for path in (SRC / 'engine').glob('*.py')}
    # 'seen' is the answer; 'todo' is the work stack of modules still to read.
    seen, todo = set(), [start]
    # Depth-first walk until nothing new is found.
    while todo:
        # Take the next module name.
        name = todo.pop()
        # Skip modules already read, which also stops import cycles looping forever.
        if name in seen:
            # Already read: go back to the loop and take the next name.
            continue
        # Mark as visited before reading.
        seen.add(name)
        # Read the module's source as text.
        text = (SRC / 'engine' / f'{name}.py').read_text(encoding='utf-8')
        # Regex finds 'import x' and 'from x import' at line starts (indented too); re.M makes ^ match each line.
        for found in re.findall(r'^\s*(?:from|import)\s+([A-Za-z_]\w*)', text, re.M):
            # Only our own modules matter.
            if found in modules:
                # Queue the module so its own imports are read too.
                todo.append(found)
        # Modules loaded lazily by name are also needed at run time.
        for found in re.findall(r"import_module\(['\"](\w+)", text):
            # Same filter: only modules that exist in src/.
            if found in modules:
                # Queue the lazily loaded module as well.
                todo.append(found)
    # Every module the worker can reach.
    return seen


# Protects app start-up: if the worker imports a module that BuildApp.command
# does not copy into the app, the built app crashes at launch for every job.
# A failure names the missing files, so the fix is to add them to the cp list.
class BuildListTests(unittest.TestCase):
    # Scenario: read the brace list in the 'cp "$engine_src"/{a.py,b.py,...}' line
    # of BuildApp.command and compare it with the modules remux_helper.py needs.
    # A failure means the next built app would not start.
    def test_every_imported_worker_module_is_copied_into_the_app(self):
        # Whole build script as text.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The comma-separated names inside the shell brace expansion {...}; AttributeError here means the line changed shape.
        listed = set(re.search(r'cp "\$engine_src"/\{([^}]*)\}', build).group(1).split(','))
        # Needed modules whose file name is not in the list, sorted for a readable message.
        missing = sorted(name for name in needed() if f'{name}.py' not in listed)
        # Fails with the list of missing module files.
        self.assertEqual(missing, [], f'not copied by BuildApp.command: {missing}')

    # Scenario: find the swiftc line that builds MacRemuxHelperApp, and check
    # EditionFilterSheet.swift is compiled in, every listed Swift file exists,
    # and the Python helpers the sheet calls are copied too. A failure means the
    # edition-filter sheet would be missing from, or broken in, the built app.
    def test_the_generate_edition_sheet_is_in_the_app_compile_list(self):
        # Whole build script as text.
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        # The compile command is the line naming the app's main file together with -o (output).
        line = next(line for line in build.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
        # Swift file names from the quoted "$apple_src/Name.swift" arguments.
        listed = re.findall(r'"\$apple_src/([A-Za-z_]+\.swift)"', line)
        # The sheet is compiled with the app, and every file named there exists.
        self.assertIn('EditionFilterSheet.swift', listed)
        # The Suggest Chapters sheet is compiled with the app too.
        self.assertIn('SuggestChaptersSheet.swift', listed)
        # The Time Machine drive rules are compiled with the app too (#537).
        self.assertIn('TimeMachineDrive.swift', listed)
        # Every Swift file named in the compile line must exist in src/.
        self.assertEqual([name for name in listed if not (SRC / src_folder(name) / name).is_file()], [])
        # The worker side of the sheet is copied too (the sheet calls --generate-edition).
        copied = set(re.search(r'cp "\$engine_src"/\{([^}]*)\}', build).group(1).split(','))
        # The three Python helpers must be in the cp list of the build script.
        self.assertLessEqual({'edition_filter.py', 'ordered_editions.py', 'chapter_files.py'}, copied)
        # The Suggest Chapters worker modules are copied (the sheet calls --chapter-analyse and --chapter-suggest).
        self.assertLessEqual({'chapter_signals.py', 'chapter_suggest.py'}, copied)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the class above.
    unittest.main()
