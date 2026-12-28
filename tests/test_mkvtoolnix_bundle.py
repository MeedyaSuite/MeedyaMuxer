# Tests for how MeedyaMuxer chooses and bundles MKVToolNix (mkvmerge, mkvpropedit, mkvextract).
# They cover the bundled-versus-installed choice, the build script's copy list, the pinned
# version/checksum/team-id files, and the build's check that refuses risky Qt imports.
# Run with the other tests: PYTHONPATH=src:tests /usr/bin/python3 -m unittest discover -s tests.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""MKVToolNix in the app (D-059, #131): which copy the worker picks, and that the build script carries what it needs.

The choice is tested with small stand-in programs that only print a version, in a temporary folder. The real
bundling was measured by running BuildApp.command into a scratch folder (see the run plan); it is not repeated here
because a build takes minutes.
"""
# hashlib computes SHA-256 digests to compare with the pinned checksums.
import hashlib
# re parses the build script and Python sources as text.
import re
# sys gives the import path and the running interpreter.
import sys
# shutil.rmtree removes the scratch folders; shutil.which finds clang.
import shutil
# tempfile makes throw-away folders for stand-in programs.
import tempfile
# unittest is the test framework.
import unittest
# Path for all file locations.
from pathlib import Path
# patch redirects where the worker looks for MKVToolNix programs.
from unittest.mock import patch

# Repository root, found from this file's own location.
ROOT = Path(__file__).resolve().parent.parent
# Make src importable first.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The module under test: contains choose_mkv_tool and related helpers.
import remux_helper as worker  # noqa: E402


# Test helper: creates a tiny shell script named like an MKVToolNix program that only prints a version line.
# Returns its Path. Side effects: writes into folder and clears the worker's version cache so the new file is re-read.
def stand_in(folder, name, version):
    # Where the stand-in lives.
    path = Path(folder, name)
    # Create the folder if needed.
    path.parent.mkdir(parents=True, exist_ok=True)
    # Script that echoes e.g. "mkvmerge v103.0 ('Test') 64-bit", the format the worker parses.
    path.write_text(f"#!/bin/sh\necho \"{name} v{version} ('Test') 64-bit\"\n")
    # Make it executable.
    path.chmod(0o755)
    # The version lookup is cached (lru_cache); clear it so a rewritten stand-in is not remembered.
    worker.mkv_tool_version.cache_clear()
    # Give the caller the path.
    return path


# Protects the rule for choosing between the MKVToolNix copy bundled in the app and one the
# user installed (D-059, #131): use the newer version, prefer bundled on a tie or doubt, never touch
# user files. Failure means the app could run an older tool or a broken installed one.
class ChoiceTests(unittest.TestCase):
    # Make a scratch folder with empty 'bundled' and 'installed' tool folders.
    def setUp(self):
        # Scratch root, deleted after each test.
        self.folder = Path(tempfile.mkdtemp(prefix='mkv-bundle-'))
        # Remove the folder and everything in it when the test ends (shutil is imported at the top of the file).
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        # Stands for the app's own tool folder.
        self.bundled = self.folder / 'bundled'
        # Stands for a user-installed tool folder.
        self.installed = self.folder / 'installed'
        # Create it.
        self.installed.mkdir()
        # Create it.
        self.bundled.mkdir()

    # Helper: run choose_mkv_tool with both folders redirected to the scratch ones. Returns (path, source, version) or None.
    def choose(self, name='mkvmerge'):
        # Point the bundled lookup at the scratch folder.
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            # Ask the worker which copy it would use.
            return worker.choose_mkv_tool(name)

    # Scenario: only a bundled copy exists. Failure means the app cannot find its own tool.
    def test_the_bundled_copy_is_used_when_nothing_is_installed(self):
        # Create bundled version 103.0.
        stand_in(self.bundled, 'mkvmerge', '103.0')
        # Choose.
        path, source, version = self.choose()
        # Bundled copy, version parsed to a number tuple.
        self.assertEqual((source, version), ('bundled', (103, 0)))
        # The path is the bundled file.
        self.assertEqual(Path(path), self.bundled / 'mkvmerge')

    # Scenario: installed 104.0 against bundled 103.0. Failure means users stay on the older tool.
    def test_a_newer_installed_copy_wins(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        # Create the newer installed copy.
        stand_in(self.installed, 'mkvmerge', '104.0')
        # The installed one is chosen.
        self.assertEqual(self.choose()[1:], ('installed', (104, 0)))

    # Scenario: 103.0 versus 99.0, which compare wrongly as text ('9' > '1'). Failure means a text comparison crept in.
    def test_a_version_compares_by_number_not_by_text(self):
        # Older bundled copy.
        stand_in(self.bundled, 'mkvmerge', '99.0')
        # Newer installed copy.
        stand_in(self.installed, 'mkvmerge', '103.0')
        # Installed must win.
        self.assertEqual(self.choose()[1], 'installed')

    # Scenario: installed 102.0, then 103.0, with bundled 103.0. Failure means a tie or older version overrides the tested bundled copy.
    def test_an_older_or_equal_installed_copy_is_ignored(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        # Try an older and an equal version.
        for version in ('102.0', '103.0'):
            # Write or overwrite the installed copy.
            stand_in(self.installed, 'mkvmerge', version)
            # Bundled stays chosen; version is the failure message.
            self.assertEqual(self.choose()[1], 'bundled', version)

    # Scenario: the installed program prints nonsense. Failure means an unknown or broken tool is preferred.
    def test_an_installed_copy_that_cannot_state_a_version_is_not_preferred(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        # Installed program path.
        path = self.installed / 'mkvmerge'
        # A script printing text that is no version.
        path.write_text('#!/bin/sh\necho nonsense\n')
        # Make executable.
        path.chmod(0o755)
        # Clear the version cache.
        worker.mkv_tool_version.cache_clear()
        # Bundled is used.
        self.assertEqual(self.choose()[1], 'bundled')

    # Scenario: only an installed mkvpropedit exists. Failure means the tool is not found, or the lookup modifies the user's file.
    def test_the_installed_copy_is_used_when_none_is_bundled_and_the_user_files_are_untouched(self):
        # Create the installed program.
        made = stand_in(self.installed, 'mkvpropedit', '103.0')
        # Record modified time and contents.
        before = (made.stat().st_mtime_ns, made.read_bytes())
        # Installed copy is chosen.
        self.assertEqual(self.choose('mkvpropedit')[1], 'installed')
        # The file is byte-for-byte and time-stamp unchanged.
        self.assertEqual(before, (made.stat().st_mtime_ns, made.read_bytes()))

    # Scenario: no copy anywhere. Failure means a missing tool returns a bogus path instead of None/RuntimeError.
    def test_nothing_found_is_none_and_the_required_form_raises(self):
        # The optional lookup returns None.
        self.assertIsNone(self.choose())
        # Redirect lookups to the empty scratch folders.
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            # The path lookup returns None.
            self.assertIsNone(worker.mkv_tool_path('mkvextract'))
            # The required form must raise.
            with self.assertRaises(RuntimeError):
                # Ask for the required tool.
                worker.tool('mkvextract')

    # Scenario: all three programs bundled. Failure means tool() ignores the choice for one of them.
    def test_tool_returns_the_chosen_copy_for_every_mkv_program(self):
        # Create all three bundled stand-ins.
        for name in ('mkvmerge', 'mkvpropedit', 'mkvextract'):
            # Create one.
            stand_in(self.bundled, name, '103.0')
        # Redirect lookups.
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            # Check each program.
            for name in ('mkvmerge', 'mkvpropedit', 'mkvextract'):
                # tool() returns the bundled path.
                self.assertEqual(Path(worker.tool(name)), self.bundled / name)


# Protects the build and pin files that bundle MKVToolNix: the module copy list, the checksum
# and version pins, the signing team identifier and the shell syntax of BuildApp.command.
# Failure means a build could ship without a module or with an unverified tool.
class BuildScriptTests(unittest.TestCase):
    # Scenario: compare imports in src with BuildApp.command's copy list. Failure means the built app
    # would crash on a missing module.
    def test_every_module_the_worker_imports_is_copied_into_the_app(self):
        """The copy list in BuildApp.command once missed picture_shapes, ts_segments and broadcast_guide."""
        # Read the build script as text.
        script = (ROOT / 'BuildApp.command').read_text()
        # Module file names listed inside the cp ... {a,b,c} brace list.
        listed = set(re.findall(r'([\w-]+\.py)', re.search(r'cp "\$engine_src"/\{(.*?)\}', script, re.S).group(1)))
        # Names of all modules in src.
        modules = {p.stem for p in (ROOT / 'src' / 'engine').glob('*.py')}
        # Modules some source imports.
        needed = set()
        # Scan every source file.
        for source in (ROOT / 'src' / 'engine').glob('*.py'):
            # Examine each line for import statements.
            for line in source.read_text().splitlines():
                # Matches 'import x' or 'from x import'.
                found = re.match(r'\s*(?:import|from)\s+(\w+)', line)
                # Count only project modules (not the icon builder, which is a build-time tool).
                if found and found.group(1) in modules and found.group(1) != 'build_app_icon':
                    # Record the file name.
                    needed.add(found.group(1) + '.py')
        # The main program is always needed.
        needed.add('remux_helper.py')
        # Nothing needed may be missing from the list.
        self.assertEqual(sorted(needed - listed), [])

    # Scenario: read the pinned version, checksums and notices. Failure means the pin files disagree, so verification would be unreliable.
    def test_the_pin_files_agree_with_each_other(self):
        # Folder of pin files.
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        # Pinned version text.
        version = (notes / 'VERSION').read_text().strip()
        # Must look like 103.0.
        self.assertRegex(version, r'^\d+\.\d+$')
        # One checksum entry per line.
        sums = (notes / 'SHA256SUMS').read_text().split('\n')
        # The pinned files must be exactly the three programs plus the Qt library.
        self.assertEqual(sorted(line.split()[1] for line in sums if line),
                         sorted(['mkvmerge', 'mkvpropedit', 'mkvextract', 'libs/libQt6Core.6.11.2.dylib']))
        # The notice states the same version.
        self.assertIn(f'version {version}', (notes / 'NOTICE.txt').read_text())
        # The licence text ships with the pin.
        self.assertIn('GNU GENERAL PUBLIC LICENSE', (notes / 'COPYING').read_text())

    # Scenario: compare pinned SHA-256 values with the official MKVToolNix app if present. Failure means the pin is wrong or the official build changed.
    def test_the_pinned_checksums_match_the_official_app_when_it_is_installed(self):
        # Where the official app keeps its programs.
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS')
        # Pin folder.
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        # No official app installed.
        if not (official / 'mkvmerge').exists():
            # Skip rather than fail.
            self.skipTest('the official MKVToolNix app is not installed')
        # Map file name to digest (each line is 'digest name').
        pinned = dict(reversed(line.split()) for line in (notes / 'SHA256SUMS').read_text().split('\n') if line)
        # Ask the official program for its version.
        installed_version = worker.mkv_tool_version(str(official / 'mkvmerge'))
        # Skip when the app is another version than the pin.
        if '.'.join(map(str, installed_version)) != (notes / 'VERSION').read_text().strip():
            # Not comparable.
            self.skipTest('the installed official app is another version than the pin')
        # Check every pinned file.
        for name, digest in pinned.items():
            # The computed digest must equal the pin.
            self.assertEqual(hashlib.sha256((official / name).read_bytes()).hexdigest(), digest, name)

    # Scenario: the Apple developer team id pinned for MKVToolNix is well formed, quoted by the build script, and really signs the official app (and a wrong id does not). Failure means a tampered tool could pass the signature check.
    def test_the_team_identifier_is_recorded_and_the_official_app_meets_it_when_installed(self):
        # subprocess runs codesign.
        import subprocess
        # Pin folder.
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        # Pinned team id.
        team = (notes / 'TEAM_ID').read_text().strip()
        # Apple team ids are ten capital letters or digits.
        self.assertRegex(team, r'^[A-Z0-9]{10}$')
        # The notice names it too.
        self.assertIn(team, (notes / 'NOTICE.txt').read_text())
        # The build script verifies tools against a code-signing requirement.
        self.assertIn('-R="$mkv_requirement"', (ROOT / 'BuildApp.command').read_text())
        # The official program.
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS/mkvmerge')
        # Not installed.
        if not official.exists():
            # Skip.
            self.skipTest('the official MKVToolNix app is not installed')
        # Signing requirement: Apple-anchored certificate with this team id.
        rule = f'anchor apple generic and certificate leaf[subject.OU] = "{team}"'
        # The official app satisfies the requirement.
        self.assertEqual(subprocess.run(('/usr/bin/codesign', '--verify', '--strict', f'-R={rule}', str(official)),
                                        capture_output=True).returncode, 0)
        # Same rule with a wrong team id.
        wrong = rule.replace(team, 'AAAAAAAAAA')
        # The wrong id must be rejected, proving the check can fail.
        self.assertNotEqual(subprocess.run(('/usr/bin/codesign', '--verify', '--strict', f'-R={wrong}', str(official)),
                                           capture_output=True).returncode, 0)

    # Scenario: syntax check only. Failure means BuildApp.command has a syntax error.
    def test_the_build_script_is_valid_zsh(self):
        # subprocess runs zsh.
        import subprocess
        # zsh -n parses without running; exit 0 means valid.
        self.assertEqual(subprocess.run(('/bin/zsh', '-n', str(ROOT / 'BuildApp.command'))).returncode, 0)


# Protects the build's import check (D-118) that refuses MKVToolNix programs importing Qt's
# JSON, CBOR, XML or DOM readers. Failure means a risky parser could be bundled unnoticed.
class QtImportCheckTests(unittest.TestCase):
    """The build refuses programs that import Qt's JSON, CBOR, XML or DOM readers (D-118)."""
    # Path of the check program under test.
    CHECK = ROOT / 'tools' / 'audit-checks' / 'check_mkvtoolnix_qt_imports.py'

    # Helper: compiles a tiny C object file that references the given symbol names. Returns its Path; skips the test without a C compiler.
    def object_file(self, symbols):
        # Find the compiler.
        # Run it.
        import subprocess
        # Locate clang.
        clang = shutil.which('clang')
        # No compiler.
        if clang is None:
            # Skip.
            self.skipTest('no C compiler')
        # Scratch folder, deleted when the test ends.
        folder = Path(tempfile.mkdtemp(prefix='qt-imports-'))
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        # C source file.
        source = folder / 'stand_in.c'
        # Declare each symbol as an external function and call it, so the object imports them.
        source.write_text(''.join(f'extern void {name}(void);\n' for name in symbols)
                          # Function body calling every symbol.
                          + 'void f(void) {' + ''.join(f'{name}();' for name in symbols) + '}\n')
        # Output object file.
        out = folder / 'stand_in.o'
        # Compile only (-c), no linking.
        subprocess.run((clang, '-c', str(source), '-o', str(out)), check=True, capture_output=True)
        # Return the object file.
        return out

    # Helper: run the check program in isolated mode with the given files. Returns the finished process.
    def run_check(self, *paths):
        # Run it.
        import subprocess
        # python -I ignores environment so the check runs as the build runs it.
        return subprocess.run((sys.executable, '-I', str(self.CHECK), *map(str, paths)), capture_output=True, text=True)

    # Scenario: only harmless Qt symbols. Failure means good programs are rejected.
    def test_a_program_that_imports_only_other_qt_code_passes(self):
        # QString and QByteArray are mangled C++ names; both are allowed.
        made = self.object_file(['_ZN7QString8fromUtf8E', '_ZNK10QByteArray4sizeEv'])
        # Exit status 0 means pass.
        self.assertEqual(self.run_check(made).returncode, 0)

    # Scenario: one forbidden symbol from each family (JSON, CBOR, XML, DOM). Failure means one family slips through.
    def test_each_forbidden_family_stops_the_build(self):
        # The four forbidden mangled names.
        for symbol in ('_ZN13QJsonDocument8fromJsonERK10QByteArrayP15QJsonParseError',
                       '_ZN10QCborValue8fromCborERK10QByteArrayP16QCborParserError',
                       '_ZN16QXmlStreamReader15readElementTextENS_15ReadElementTextE',
                       '_ZN11QDomDocument10setContentERK10QByteArray'):
            # Build an object that imports it.
            made = self.object_file(['_ZN7QString8fromUtf8E', symbol])
            # Run the check.
            result = self.run_check(made)
            # Exit 1 means rejected.
            self.assertEqual(result.returncode, 1, symbol)
            # The message says FAIL.
            self.assertIn('FAIL', result.stderr)

    # Scenario: missing file and no arguments. Failure means errors are treated as success.
    def test_an_unreadable_file_fails_instead_of_passing(self):
        # Unreadable file gives exit 1.
        self.assertEqual(self.run_check('/nonexistent/program').returncode, 1)
        # No arguments gives usage error 2.
        self.assertEqual(self.run_check().returncode, 2)

    # Scenario: order inside BuildApp.command. Failure means a program could be copied into the app before being checked.
    def test_the_build_script_runs_the_check_before_copying(self):
        # Read the build script.
        script = (ROOT / 'BuildApp.command').read_text()
        # The check's name appears earlier than the copy command.
        self.assertLess(script.index('check_mkvtoolnix_qt_imports.py'), script.index('cp -L "$mkv_stage/$mkv_file"'))

    # Scenario: run the check on the real official programs. Failure means the check wrongly rejects genuine MKVToolNix.
    def test_the_official_app_passes_when_it_is_installed(self):
        # Official folder.
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS')
        # Not installed.
        if not (official / 'mkvmerge').exists():
            # Skip.
            self.skipTest('the official MKVToolNix app is not installed')
        # Check all three programs.
        result = self.run_check(*(official / name for name in ('mkvmerge', 'mkvpropedit', 'mkvextract')))
        # Must pass; stderr shows why if not.
        self.assertEqual(result.returncode, 0, result.stderr)


# Run the tests when executed directly.
if __name__ == '__main__':
    unittest.main()
