# The release build's notarisation steps (D-095), tested with stand-ins for Apple's tools: no credentials, no network.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real Apple submission cannot be tested here. These tests run tools/notarize_release.zsh with small stand-in
programs for xcrun, ditto and spctl, and check which commands run, in which order and with which flags, what is
printed and recorded, and that a missing profile skips notarisation without failing the build."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools' / 'notarize_release.zsh'
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')

XCRUN = r'''#!/bin/zsh
print -r -- "xcrun $*" >> "$SHIM_LOG"
case "$1 $2" in
  "notarytool history")
    case "${SHIM_PROFILE:-yes}" in
      yes) exit 0 ;;
      no) print -u2 "Error: No Keychain password item found for profile: ${4}"; print -u2 "SECRET-LOOKING-ERROR-TEXT"; exit 1 ;;
      *) print -u2 "Error: The Internet connection appears to be offline. SECRET-LOOKING-ERROR-TEXT"; exit 1 ;;
    esac ;;
  "notarytool submit") print -r -- '{"id": "11111111-2222-3333-4444-555555555555", "status": "'"${SHIM_STATUS:-Accepted}"'"}'; exit 0 ;;
  "notarytool log") print -r -- '{"issues": [{"severity": "error", "message": "The binary is not signed with a valid Developer ID certificate.", "path": "MeedyaMuxer.app/Contents/MacOS/mkvtoolnix/mkvmerge"}]}'; exit 0 ;;
  "stapler staple") exit 0 ;;
  "stapler validate") exit 0 ;;
esac
exit 3
'''
DITTO = '#!/bin/zsh\nprint -r -- "ditto $*" >> "$SHIM_LOG"\n: > "${@[-1]}"\n'
SPCTL = r'''#!/bin/zsh
print -r -- "spctl $*" >> "$SHIM_LOG"
if [[ "${SHIM_SPCTL:-notarized}" == notarized ]]; then
  print -u2 -r -- "$4: accepted"; print -u2 -r -- "source=Notarized Developer ID"
else
  print -u2 -r -- "$4: accepted"; print -u2 -r -- "source=Developer ID"
fi
'''
PYTHON = '#!/bin/zsh\nexec /usr/bin/python3 "$@"\n'


class NotariseScriptTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='MWBMPartners-Notary-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        tools = self.folder / 'tools'
        tools.mkdir()
        for name, text in (('xcrun', XCRUN), ('ditto', DITTO), ('spctl', SPCTL), ('python3', PYTHON)):
            (tools / name).write_text(text)
            (tools / name).chmod(0o755)
        self.tools, self.log = tools, self.folder / 'log.txt'
        self.bundle = self.folder / 'MeedyaMuxer.app'
        (self.bundle / 'Contents').mkdir(parents=True)
        (self.bundle / 'Contents' / 'Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>9.9.9</string>'
            '<key>CFBundleVersion</key><string>99</string></dict></plist>')
        self.record = self.folder / 'record.txt'

    def run_script(self, **settings):
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder),
               'MEEDYA_TOOL_DIR': str(self.tools), 'SHIM_LOG': str(self.log)}
        env.update(settings)
        return subprocess.run([str(SCRIPT), '--bundle', str(self.bundle), '--record', str(self.record)],
                              capture_output=True, text=True, env=env)

    def commands(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_a_missing_profile_skips_notarisation_and_says_how_to_set_it_up(self):
        result = self.run_script(SHIM_PROFILE='no', MEEDYA_NOTARY_PROFILE='bogus-profile-name')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('profile not found', result.stdout)
        self.assertIn('NOT NOTARISED: run once: xcrun notarytool store-credentials bogus-profile-name --apple-id',
                      result.stdout)
        self.assertIn('--team-id Y5XK559SV9', result.stdout)
        self.assertIn('prompts for the app-specific password', result.stdout)
        # What notarytool said is never shown, and nothing was submitted.
        self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
        self.assertEqual(self.commands(), ['xcrun notarytool history --keychain-profile bogus-profile-name'])
        record = self.record.read_text()
        self.assertIn('NOT NOTARISED', record)
        self.assertIn('9.9.9 build 99', record)

    def test_any_other_failure_of_the_profile_check_stops_the_build_and_shows_nothing_of_it(self):
        for reason in ('offline', 'agreement', 'revoked'):
            with self.subTest(reason=reason):
                result = self.run_script(SHIM_PROFILE=reason)
                self.assertEqual(result.returncode, 1)
                self.assertIn('for a reason other than a missing profile', result.stderr)
                self.assertNotIn('NOT NOTARISED: run once', result.stdout + result.stderr)
                self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
                self.assertEqual(self.commands()[-1].split()[:3], ['xcrun', 'notarytool', 'history'])
                self.assertFalse(any('submit' in line for line in self.commands()))
                self.assertIn('NOT CHECKED', self.record.read_text())
                self.log.unlink()

    def test_the_default_profile_name(self):
        result = self.run_script(SHIM_PROFILE='no')
        self.assertIn('xcrun notarytool store-credentials MWBMPartners-Notary ', result.stdout)

    def test_an_accepted_app_is_submitted_stapled_checked_and_recorded_in_order(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = self.commands()
        kinds = [re.match(r'(xcrun \w+ \w+|ditto|spctl)', line).group(1) for line in log]
        self.assertEqual(kinds, ['xcrun notarytool history', 'ditto', 'xcrun notarytool submit', 'xcrun stapler staple',
                                 'xcrun stapler validate', 'spctl'])
        submit = next(line for line in log if 'submit' in line)
        for part in ('--keychain-profile MWBMPartners-Notary', '--wait', '--timeout 1800', '--output-format json'):
            self.assertIn(part, submit)
        self.assertIn('--assess --type execute -vv', log[-1])
        record = self.record.read_text()
        self.assertIn('Accepted', record)
        self.assertIn('11111111-2222-3333-4444-555555555555', record)
        self.assertIn('source=Notarized Developer ID', record)

    def test_an_invalid_app_prints_apples_reasons_and_fails(self):
        result = self.run_script(SHIM_STATUS='Invalid')
        self.assertEqual(result.returncode, 1)
        self.assertIn('not signed with a valid Developer ID certificate', result.stderr)
        self.assertIn('mkvtoolnix/mkvmerge', result.stderr)
        self.assertTrue(any('notarytool log 11111111-2222-3333-4444-555555555555' in line for line in self.commands()))
        self.assertFalse(any('stapler' in line for line in self.commands()))
        self.assertIn('NOT NOTARISED', self.record.read_text())

    def test_an_app_that_gatekeeper_does_not_call_notarised_fails_the_build(self):
        result = self.run_script(SHIM_SPCTL='other')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Notarized Developer ID', result.stderr)
        self.assertIn('NOT VERIFIED', self.record.read_text())

    def test_no_password_is_read_or_asked_for(self):
        text = SCRIPT.read_text()
        for word in ('security find', 'find-generic-password', 'APPLE_PASSWORD', '--password', 'read -s'):
            self.assertNotIn(word, text)


class BuildScriptTests(unittest.TestCase):
    def test_the_syntax_of_both_scripts_is_valid(self):
        for path in (ROOT / 'BuildApp.command', SCRIPT):
            subprocess.run(['/bin/zsh', '-n', str(path)], check=True)

    def test_signing_uses_the_hardened_runtime_and_a_timestamp_for_releases(self):
        self.assertIn('sign+=(--options runtime)', BUILD)
        self.assertRegex(BUILD, r'else\n\s+sign\+=\(--timestamp\)')
        self.assertIn('sign+=(--timestamp=none)', BUILD)

    def test_signing_order_is_inside_out_and_notarisation_comes_after_checks_and_before_publication(self):
        places = {name: BUILD.index(text) for name, text in (
            ('nested', '"${sign[@]}" --force "$mkv_file"'),
            ('helpers', '"${sign[@]}" --force "$bundle/Contents/MacOS/AppleDecodeCheck"'),
            ('bundle', '"${sign[@]}" --entitlements "$sources/MeedyaMuxer.entitlements" "$bundle"\n'),
            ('verify', '/usr/bin/codesign --verify --deep --strict "$bundle"\nif'),
            ('runtime', 'Hardened runtime confirmed'),
            ('notarise', 'tools/notarize_release.zsh'),
            ('install', '"$scratch/install-app" "$bundle"'),
            ('zip', '/usr/bin/ditto -c -k --keepParent "$destination"'))}
        order = sorted(places, key=places.get)
        self.assertEqual(order, ['nested', 'helpers', 'bundle', 'verify', 'runtime', 'notarise', 'install', 'zip'])

    def test_the_checksum_and_signature_checks_of_mkvtoolnix_come_before_re_signing_it(self):
        self.assertLess(BUILD.index('shasum -a 256 mkvmerge'), BUILD.index('"${sign[@]}" --force "$mkv_file"'))
        self.assertLess(BUILD.index('codesign --verify --strict "$mkv_stage/$mkv_file"'),
                        BUILD.index('"${sign[@]}" --force "$mkv_file"'))

    def test_a_release_build_refuses_to_run_with_stand_in_tools_set_206(self):
        # Read from the script, not run: running a release build is never done in a test.
        guard = 'if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then'
        self.assertIn(guard, BUILD)
        self.assertLess(BUILD.index(guard), BUILD.index('    release_build=true\n'))
        self.assertLess(BUILD.index('if [[ "${1:-}" == --release ]]; then'), BUILD.index(guard))
        after = BUILD[BUILD.index(guard):BUILD.index('    release_build=true\n')]
        self.assertIn('exit 1', after)

    def test_the_fdk_exclusion_is_kept(self):
        self.assertIn('if [[ "$release_build" == false ]]; then\n    fdk_build', BUILD)

    def test_the_only_entitlement_is_the_one_the_finish_action_needs(self):
        # Changed by D-149: the hardened app sends one Apple event, to System Events, and needs this to be allowed to ask.
        self.assertEqual(BUILD.count('--entitlements'), 1)
        keys = re.findall(r'<key>([^<]+)</key>', (ROOT / 'src' / 'MeedyaMuxer.entitlements').read_text())
        self.assertEqual(keys, ['com.apple.security.automation.apple-events'])

    def test_the_record_is_kept_beside_the_archive_and_the_zip_is_made_from_the_stapled_app(self):
        self.assertIn('-notarisation.txt', BUILD)
        self.assertLess(BUILD.index('tools/notarize_release.zsh'), BUILD.index('--keepParent "$destination"'))

    def test_the_build_copies_every_worker_module(self):
        modules = set(re.findall(r'^import (\w+)$', (ROOT / 'src' / 'remux_helper.py').read_text(), re.M))
        modules |= set(re.findall(r'^import (\w+)$', (ROOT / 'src' / 'library_metadata.py').read_text(), re.M))
        shipped = {path.stem for path in (ROOT / 'src').glob('*.py')}
        copied = set(re.findall(r'(\w+)\.py', BUILD))
        for module in modules & shipped:
            self.assertIn(module, copied, f'{module}.py is imported by the worker but BuildApp.command does not copy it')
        for imported in ('damaged_input',):
            self.assertIn(imported, copied)


if __name__ == '__main__':
    unittest.main()
