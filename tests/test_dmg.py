# The release DMG (D-135): packaging steps run on a generated stand-in app, and source-level checks of the Apple steps.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real Apple submission of a DMG cannot be tested here. These tests run tools/make_dmg.zsh on a tiny generated
stand-in app with the TEST-ONLY switch MEEDYA_DMG_TEST_SKIP_NOTARISATION (no signing, no Apple, no credentials), and read
the script's source to check the Apple steps, their order and their flags. The DMG is mounted only read-only, in a
scratch folder."""
import hashlib
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools' / 'make_dmg.zsh'
SOURCE = SCRIPT.read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
SWITCH = 'MEEDYA_DMG_TEST_SKIP_NOTARISATION'
READ_WINDOW = '''import sys; sys.path.insert(0, sys.argv[2])
from ds_store import DSStore
with DSStore.open(sys.argv[1], 'r') as found:
    print(*found['MeedyaMuxer.app']['Iloc'], *found['Applications']['Iloc'], found['.']['icvp']['backgroundType'])
'''
VENDOR = ROOT / 'third_party' / 'dmgbuild'
# The wheels the vendored files came from (D-145).
WHEELS = ('e19ab8c5e8238e6455d9ccb9175817be7fd62b9cdd1eef20f63dd88e0ec469ab',
          'fbacbb0bd5193ab3e66e5a47fff63619f15e374ffbec8ae29744251a6c8f05b5',
          '504ab8ac546f35bbd75ad014d6ad977c426660aa721f2cd3acf3dc2f664141bd')


class VendoredTests(unittest.TestCase):
    def test_the_vendored_files_are_exactly_those_listed(self):
        listed = dict(reversed(line.split()) for line in (VENDOR / 'SHA256SUMS').read_text().splitlines())
        present = {path.relative_to(VENDOR).as_posix() for path in VENDOR.rglob('*')
                   if not path.is_dir() and path.name != 'SHA256SUMS'}
        self.assertEqual(present, set(listed))
        for name, digest in listed.items():
            self.assertEqual(hashlib.sha256((VENDOR / name).read_bytes()).hexdigest(), digest, name)
        versions = (VENDOR / 'VERSIONS').read_text()
        for wheel in WHEELS:
            self.assertIn(wheel, versions)

    def test_they_are_not_put_in_the_app_and_use_no_network(self):
        self.assertNotIn('dmgbuild', BUILD)
        for path in VENDOR.rglob('*.py'):
            self.assertNotRegex(path.read_text(encoding='utf-8'), r'(?m)^\s*(import|from) (socket|http|urllib\.request)\b',
                                path.name)

    def test_a_changed_or_added_file_stops_the_build(self):
        self.assertIn('do not match SHA256SUMS', SOURCE)
        self.assertLess(SOURCE.index('tools/check_vendored.py'), SOURCE.index('tools/run_dmgbuild.py'))
        self.assertIn('-I -S -B "$repo/tools/run_dmgbuild.py"', SOURCE)
        runner = (ROOT / 'tools' / 'run_dmgbuild.py').read_text(encoding='utf-8')
        self.assertIn('sys.path.append(', runner)
        self.assertNotIn('sys.path.insert(', runner)

    def test_the_check_refuses_anything_that_is_not_pinned(self):
        checker = str(ROOT / 'tools' / 'check_vendored.py')

        def run(folder):
            return subprocess.run(['/usr/bin/python3', '-I', '-S', '-B', checker, str(folder)], capture_output=True, text=True)

        with tempfile.TemporaryDirectory() as held:
            copy = Path(held, 'dmgbuild')
            shutil.copytree(VENDOR, copy)
            self.assertEqual(run(copy).returncode, 0)
            (copy / 'plistlib.py').write_text('print("this would run first")\n')
            stray = run(copy)
            self.assertEqual(stray.returncode, 1)
            self.assertIn('plistlib.py is not in the pinned list', stray.stderr)
            (copy / 'plistlib.py').unlink()
            (copy / 'NOTICE.txt').write_text('changed')
            self.assertIn('NOTICE.txt has changed', run(copy).stderr)
            shutil.copy(VENDOR / 'NOTICE.txt', copy / 'NOTICE.txt')
            (copy / 'dmgbuild' / '__pycache__').mkdir()
            (copy / 'dmgbuild' / '__pycache__' / 'core.cpython-39.pyc').write_bytes(b'x')
            self.assertEqual(run(copy).returncode, 1)
            shutil.rmtree(copy / 'dmgbuild' / '__pycache__')
            (copy / 'dmgbuild' / 'linked.py').symlink_to(copy / 'dmgbuild' / 'core.py')
            self.assertIn('is a link', run(copy).stderr)


class StandInDmgTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='MeedyaMuxer-dmg-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.app = self.folder / 'in' / 'MeedyaMuxer.app'
        (self.app / 'Contents' / 'MacOS').mkdir(parents=True)
        (self.app / 'Contents' / 'Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>9.9.9</string>'
            '<key>CFBundleVersion</key><string>99</string><key>MacRemuxBuildID</key><string>20260101-000000</string>'
            '</dict></plist>')
        helper = self.app / 'Contents' / 'MacOS' / 'ImagePrepare'
        helper.write_text('#!/bin/sh\nexit 0\n')
        helper.chmod(0o755)
        self.out = self.folder / 'out'

    def run_script(self, *args, **extra):
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder)}
        env.update(extra)
        return subprocess.run([str(SCRIPT), str(self.app), str(self.out), *args], capture_output=True, text=True, env=env)

    def test_the_packaging_steps_build_a_checked_dmg_with_a_checksum_and_a_record(self):
        result = self.run_script(**{SWITCH: '1'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        arch = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
        dmg = self.out / f'MeedyaMuxer-9.9.9-build99-macOS-{arch}.dmg'
        self.assertTrue(dmg.is_file())
        digest = hashlib.sha256(dmg.read_bytes()).hexdigest()
        self.assertEqual((self.out / (dmg.name + '.sha256')).read_text(), f'{digest}  {dmg.name}\n')
        record = (self.out / f'MeedyaMuxer-macOS-{arch}-notarisation.txt').read_text()
        self.assertIn(dmg.name, record)
        self.assertIn('NOT NOTARISED (test switch', record)
        self.assertIn(digest, record)
        self.assertIn('TEST MODE', result.stderr)
        # Read-only mount in a scratch folder: volume name, app, link, and a read-only image.
        mount = self.folder / 'mount'
        mount.mkdir()
        subprocess.run(['/usr/bin/hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', str(mount),
                        str(dmg)], check=True, capture_output=True)
        try:
            self.assertTrue((mount / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'ImagePrepare').exists())
            self.assertEqual(os.readlink(mount / 'Applications'), '/Applications')
            # The window (D-145): the picture, the icon places, and nothing else showing.
            self.assertTrue((mount / '.background.tiff').is_file())
            self.assertEqual(sorted(name for name in os.listdir(mount) if not name.startswith('.')),
                             ['Applications', 'MeedyaMuxer.app'])
            read = subprocess.run(['/usr/bin/python3', '-I', '-B', '-c', READ_WINDOW, str(mount / '.DS_Store'),
                                   str(ROOT / 'third_party' / 'dmgbuild')], capture_output=True, text=True)
            self.assertEqual(read.stdout.split(), ['170', '150', '490', '150', '2'], read.stderr)
            details = subprocess.run(['/usr/sbin/diskutil', 'info', str(mount)], capture_output=True, text=True).stdout
            self.assertRegex(details, r'Volume Name:\s+MeedyaMuxer 9\.9\.9')
            self.assertRegex(details, r'Volume Read-Only:\s+Yes')
        finally:
            subprocess.run(['/usr/bin/hdiutil', 'detach', str(mount)], capture_output=True)

    def test_an_app_that_is_not_stapled_is_refused_and_nothing_is_written(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn('not stapled', result.stderr)
        self.assertEqual(list(self.out.glob('*.dmg')), [])

    def test_the_test_switch_is_refused_for_a_release(self):
        result = self.run_script('--release', **{SWITCH: '1'})
        self.assertEqual(result.returncode, 1)
        self.assertIn('for tests only', result.stderr)
        self.assertFalse(self.out.exists() and list(self.out.glob('*.dmg')))

    def test_an_existing_dmg_is_never_overwritten(self):
        self.assertEqual(self.run_script(**{SWITCH: '1'}).returncode, 0)
        again = self.run_script(**{SWITCH: '1'})
        self.assertEqual(again.returncode, 1)
        self.assertIn('already exists', again.stderr)

    def test_applications_is_never_written_to(self):
        self.out = Path('/Applications/MeedyaMuxer-dmg-test-never-created')
        result = self.run_script(**{SWITCH: '1'})
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.out.exists())


class DmgSourceTests(unittest.TestCase):
    def test_the_syntax_is_valid(self):
        subprocess.run(['/bin/zsh', '-n', str(SCRIPT)], check=True)

    def test_the_apple_steps_run_in_order_with_the_right_flags(self):
        steps = ['xcrun stapler validate "$app"', 'tools/run_dmgbuild.py', 'codesign --force --sign "$identity" --timestamp "$dmg"',
                 'notarytool history --keychain-profile "$profile"', 'notarytool submit "$dmg" --keychain-profile "$profile" --wait',
                 'stapler staple "$dmg"', 'stapler validate "$dmg"',
                 'spctl --assess --type open --context context:primary-signature -vv "$dmg"',
                 'hdiutil attach -readonly -nobrowse', 'codesign --verify --deep --strict "$inside"',
                 'spctl --assess --type execute -vv "$inside"', 'cd "$outdir" && /usr/bin/shasum -a 256']
        places = [SOURCE.index(step) for step in steps]
        self.assertEqual(places, sorted(places))
        self.assertIn('MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary', SOURCE)
        self.assertIn('"MeedyaMuxer $version" "$work/image.dmg"', SOURCE)
        settings = (ROOT / 'tools' / 'dmg_settings.py').read_text(encoding='utf-8')
        self.assertIn("symlinks = {'Applications': '/Applications'}", settings)
        self.assertIn("format = 'UDZO'", settings)
        self.assertIn('MeedyaMuxer-$version-build$build-macOS-$arch.dmg', SOURCE)

    def test_the_instruction_text_fits_inside_the_visible_window(self):
        """D-170: the window frame includes the title bar, so the old text (306 to 380 down a 400 frame) was cut off."""
        settings = (ROOT / 'tools' / 'dmg_settings.py').read_text(encoding='utf-8')
        art = (ROOT / 'tools' / 'dmg_background.swift').read_text(encoding='utf-8')
        frame_height = int(re.search(r'window_rect = \(\(\d+, \d+\), \(660, (\d+)\)\)', settings).group(1))
        icon_row = int(re.search(r"'Applications': \(\d+, (\d+)\)", settings).group(1))
        text_top = int(re.search(r'let textTop: CGFloat = (\d+)', art).group(1))
        text_height = int(re.search(r'let textHeight: CGFloat = (\d+)', art).group(1))
        self.assertEqual(int(re.search(r'let iconRow: CGFloat = (\d+)', art).group(1)), icon_row)
        title_bar = 28
        # The text must end inside the visible area even if the chrome were twice the title bar (old geometry: 380 > 344).
        self.assertLessEqual(text_top + text_height, frame_height - 2 * title_bar)
        self.assertGreater(text_top, icon_row + 64 + 20)  # below the icons and their names
        self.assertIn('show_status_bar = False', settings)
        self.assertIn('show_pathbar = False', settings)
        self.assertIn('show_toolbar = False', settings)

    def test_no_password_is_read_or_asked_for_and_no_admin_rights_are_used(self):
        for word in ('find-generic-password', 'APPLE_PASSWORD', '--password', 'read -s', 'sudo', 'osascript'):
            self.assertNotIn(word, SOURCE)

    def test_the_build_calls_it_after_the_zip_and_only_for_a_notarised_app(self):
        self.assertLess(BUILD.index('tools/notarize_release.zsh'), BUILD.index('"$repo/tools/make_dmg.zsh"'))
        self.assertLess(BUILD.index('--keepParent "$destination"'), BUILD.index('"$repo/tools/make_dmg.zsh"'))
        self.assertIn("'^Notarisation status: Accepted'", BUILD)
        self.assertIn('--release', BUILD[BUILD.index('"$repo/tools/make_dmg.zsh"'):][:200])

    def test_a_release_build_refuses_the_test_switch_before_building_anything(self):
        guard = f'if [[ -n "${{{SWITCH}:-}}" ]]; then'
        self.assertIn(guard, BUILD)
        self.assertLess(BUILD.index('if [[ "${1:-}" == --release ]]; then'), BUILD.index(guard))
        self.assertLess(BUILD.index(guard), BUILD.index('    release_build=true\n'))
        self.assertIn('exit 1', BUILD[BUILD.index(guard):BUILD.index('    release_build=true\n')])


if __name__ == '__main__':
    unittest.main()
