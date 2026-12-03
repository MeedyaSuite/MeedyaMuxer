# The release DMG (D-135): packaging steps run on a generated stand-in app, and source-level checks of the Apple steps.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real Apple submission of a DMG cannot be tested here. These tests run tools/make_dmg.zsh on a tiny generated
stand-in app with the TEST-ONLY switch MEEDYA_DMG_TEST_SKIP_NOTARISATION (no signing, no Apple, no credentials), and read
the script's source to check the Apple steps, their order and their flags. The DMG is mounted only read-only, in a
scratch folder."""
import hashlib
import os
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
        steps = ['xcrun stapler validate "$app"', 'hdiutil create', '-format UDZO', 'codesign --force --sign "$identity" --timestamp "$dmg"',
                 'notarytool history --keychain-profile "$profile"', 'notarytool submit "$dmg" --keychain-profile "$profile" --wait',
                 'stapler staple "$dmg"', 'stapler validate "$dmg"',
                 'spctl --assess --type open --context context:primary-signature -vv "$dmg"',
                 'hdiutil attach -readonly -nobrowse', 'codesign --verify --deep --strict "$inside"',
                 'spctl --assess --type execute -vv "$inside"', 'shasum -a 256']
        places = [SOURCE.index(step) for step in steps]
        self.assertEqual(places, sorted(places))
        self.assertIn('MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary', SOURCE)
        self.assertIn('-volname "MeedyaMuxer $version"', SOURCE)
        self.assertIn('ln -s /Applications', SOURCE)
        self.assertIn('MeedyaMuxer-$version-build$build-macOS-$arch.dmg', SOURCE)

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
