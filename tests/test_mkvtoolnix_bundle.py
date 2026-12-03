"""MKVToolNix in the app (D-059, #131): which copy the worker picks, and that the build script carries what it needs.

The choice is tested with small stand-in programs that only print a version, in a temporary folder. The real
bundling was measured by running BuildApp.command into a scratch folder (see the run plan); it is not repeated here
because a build takes minutes.
"""
import hashlib
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
import remux_helper as worker  # noqa: E402


def stand_in(folder, name, version):
    path = Path(folder, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho \"{name} v{version} ('Test') 64-bit\"\n")
    path.chmod(0o755)
    worker.mkv_tool_version.cache_clear()
    return path


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='mkv-bundle-'))
        self.bundled = self.folder / 'bundled'
        self.installed = self.folder / 'installed'
        self.installed.mkdir()
        self.bundled.mkdir()

    def choose(self, name='mkvmerge'):
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            return worker.choose_mkv_tool(name)

    def test_the_bundled_copy_is_used_when_nothing_is_installed(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        path, source, version = self.choose()
        self.assertEqual((source, version), ('bundled', (103, 0)))
        self.assertEqual(Path(path), self.bundled / 'mkvmerge')

    def test_a_newer_installed_copy_wins(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        stand_in(self.installed, 'mkvmerge', '104.0')
        self.assertEqual(self.choose()[1:], ('installed', (104, 0)))

    def test_a_version_compares_by_number_not_by_text(self):
        stand_in(self.bundled, 'mkvmerge', '99.0')
        stand_in(self.installed, 'mkvmerge', '103.0')
        self.assertEqual(self.choose()[1], 'installed')

    def test_an_older_or_equal_installed_copy_is_ignored(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        for version in ('102.0', '103.0'):
            stand_in(self.installed, 'mkvmerge', version)
            self.assertEqual(self.choose()[1], 'bundled', version)

    def test_an_installed_copy_that_cannot_state_a_version_is_not_preferred(self):
        stand_in(self.bundled, 'mkvmerge', '103.0')
        path = self.installed / 'mkvmerge'
        path.write_text('#!/bin/sh\necho nonsense\n')
        path.chmod(0o755)
        worker.mkv_tool_version.cache_clear()
        self.assertEqual(self.choose()[1], 'bundled')

    def test_the_installed_copy_is_used_when_none_is_bundled_and_the_user_files_are_untouched(self):
        made = stand_in(self.installed, 'mkvpropedit', '103.0')
        before = (made.stat().st_mtime_ns, made.read_bytes())
        self.assertEqual(self.choose('mkvpropedit')[1], 'installed')
        self.assertEqual(before, (made.stat().st_mtime_ns, made.read_bytes()))

    def test_nothing_found_is_none_and_the_required_form_raises(self):
        self.assertIsNone(self.choose())
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            self.assertIsNone(worker.mkv_tool_path('mkvextract'))
            with self.assertRaises(RuntimeError):
                worker.tool('mkvextract')

    def test_tool_returns_the_chosen_copy_for_every_mkv_program(self):
        for name in ('mkvmerge', 'mkvpropedit', 'mkvextract'):
            stand_in(self.bundled, name, '103.0')
        with patch.object(worker, 'bundled_mkv_directory', return_value=self.bundled), \
                patch.object(worker, 'MKV_INSTALLED_DIRECTORIES', (str(self.installed),)):
            for name in ('mkvmerge', 'mkvpropedit', 'mkvextract'):
                self.assertEqual(Path(worker.tool(name)), self.bundled / name)


class BuildScriptTests(unittest.TestCase):
    def test_every_module_the_worker_imports_is_copied_into_the_app(self):
        """The copy list in BuildApp.command once missed picture_shapes, ts_segments and broadcast_guide."""
        script = (ROOT / 'BuildApp.command').read_text()
        listed = set(re.findall(r'([\w-]+\.py)', re.search(r'cp "\$sources"/\{(.*?)\}', script, re.S).group(1)))
        modules = {p.stem for p in (ROOT / 'src').glob('*.py')}
        needed = set()
        for source in (ROOT / 'src').glob('*.py'):
            for line in source.read_text().splitlines():
                found = re.match(r'\s*(?:import|from)\s+(\w+)', line)
                if found and found.group(1) in modules and found.group(1) != 'build_app_icon':
                    needed.add(found.group(1) + '.py')
        needed.add('remux_helper.py')
        self.assertEqual(sorted(needed - listed), [])

    def test_the_pin_files_agree_with_each_other(self):
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        version = (notes / 'VERSION').read_text().strip()
        self.assertRegex(version, r'^\d+\.\d+$')
        sums = (notes / 'SHA256SUMS').read_text().split('\n')
        self.assertEqual(sorted(line.split()[1] for line in sums if line),
                         sorted(['mkvmerge', 'mkvpropedit', 'mkvextract', 'libs/libQt6Core.6.11.2.dylib']))
        self.assertIn(f'version {version}', (notes / 'NOTICE.txt').read_text())
        self.assertIn('GNU GENERAL PUBLIC LICENSE', (notes / 'COPYING').read_text())

    def test_the_pinned_checksums_match_the_official_app_when_it_is_installed(self):
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS')
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        if not (official / 'mkvmerge').exists():
            self.skipTest('the official MKVToolNix app is not installed')
        pinned = dict(reversed(line.split()) for line in (notes / 'SHA256SUMS').read_text().split('\n') if line)
        installed_version = worker.mkv_tool_version(str(official / 'mkvmerge'))
        if '.'.join(map(str, installed_version)) != (notes / 'VERSION').read_text().strip():
            self.skipTest('the installed official app is another version than the pin')
        for name, digest in pinned.items():
            self.assertEqual(hashlib.sha256((official / name).read_bytes()).hexdigest(), digest, name)

    def test_the_team_identifier_is_recorded_and_the_official_app_meets_it_when_installed(self):
        import subprocess
        notes = ROOT / 'third_party' / 'mkvtoolnix'
        team = (notes / 'TEAM_ID').read_text().strip()
        self.assertRegex(team, r'^[A-Z0-9]{10}$')
        self.assertIn(team, (notes / 'NOTICE.txt').read_text())
        self.assertIn('-R="$mkv_requirement"', (ROOT / 'BuildApp.command').read_text())
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS/mkvmerge')
        if not official.exists():
            self.skipTest('the official MKVToolNix app is not installed')
        rule = f'anchor apple generic and certificate leaf[subject.OU] = "{team}"'
        self.assertEqual(subprocess.run(('/usr/bin/codesign', '--verify', '--strict', f'-R={rule}', str(official)),
                                        capture_output=True).returncode, 0)
        wrong = rule.replace(team, 'AAAAAAAAAA')
        self.assertNotEqual(subprocess.run(('/usr/bin/codesign', '--verify', '--strict', f'-R={wrong}', str(official)),
                                           capture_output=True).returncode, 0)

    def test_the_build_script_is_valid_zsh(self):
        import subprocess
        self.assertEqual(subprocess.run(('/bin/zsh', '-n', str(ROOT / 'BuildApp.command'))).returncode, 0)


class QtImportCheckTests(unittest.TestCase):
    """The build refuses programs that import Qt's JSON, CBOR, XML or DOM readers (D-118)."""
    CHECK = ROOT / 'tools' / 'audit-checks' / 'check_mkvtoolnix_qt_imports.py'

    def object_file(self, symbols):
        import shutil
        import subprocess
        clang = shutil.which('clang')
        if clang is None:
            self.skipTest('no C compiler')
        folder = Path(tempfile.mkdtemp(prefix='qt-imports-'))
        source = folder / 'stand_in.c'
        source.write_text(''.join(f'extern void {name}(void);\n' for name in symbols)
                          + 'void f(void) {' + ''.join(f'{name}();' for name in symbols) + '}\n')
        out = folder / 'stand_in.o'
        subprocess.run((clang, '-c', str(source), '-o', str(out)), check=True, capture_output=True)
        return out

    def run_check(self, *paths):
        import subprocess
        return subprocess.run((sys.executable, '-I', str(self.CHECK), *map(str, paths)), capture_output=True, text=True)

    def test_a_program_that_imports_only_other_qt_code_passes(self):
        made = self.object_file(['_ZN7QString8fromUtf8E', '_ZNK10QByteArray4sizeEv'])
        self.assertEqual(self.run_check(made).returncode, 0)

    def test_each_forbidden_family_stops_the_build(self):
        for symbol in ('_ZN13QJsonDocument8fromJsonERK10QByteArrayP15QJsonParseError',
                       '_ZN10QCborValue8fromCborERK10QByteArrayP16QCborParserError',
                       '_ZN16QXmlStreamReader15readElementTextENS_15ReadElementTextE',
                       '_ZN11QDomDocument10setContentERK10QByteArray'):
            made = self.object_file(['_ZN7QString8fromUtf8E', symbol])
            result = self.run_check(made)
            self.assertEqual(result.returncode, 1, symbol)
            self.assertIn('FAIL', result.stderr)

    def test_an_unreadable_file_fails_instead_of_passing(self):
        self.assertEqual(self.run_check('/nonexistent/program').returncode, 1)
        self.assertEqual(self.run_check().returncode, 2)

    def test_the_build_script_runs_the_check_before_copying(self):
        script = (ROOT / 'BuildApp.command').read_text()
        self.assertLess(script.index('check_mkvtoolnix_qt_imports.py'), script.index('cp -L "$mkv_stage/$mkv_file"'))

    def test_the_official_app_passes_when_it_is_installed(self):
        official = Path('/Applications/MKVToolNix.app/Contents/MacOS')
        if not (official / 'mkvmerge').exists():
            self.skipTest('the official MKVToolNix app is not installed')
        result = self.run_check(*(official / name for name in ('mkvmerge', 'mkvpropedit', 'mkvextract')))
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
