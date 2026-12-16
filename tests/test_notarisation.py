# The release build's notarisation steps (D-095), tested with stand-ins for Apple's tools: no credentials, no network.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real Apple submission cannot be tested here. These tests run tools/notarize_release.zsh with small stand-in
programs for xcrun, ditto and spctl, and check which commands run, in which order and with which flags, what is
printed and recorded, and that a missing profile skips notarisation without failing the build."""
# Path builds the repo, script and scratch-folder locations.
from pathlib import Path
# re matches the order of logged commands and pulls names out of the build script text.
import re
# shutil.rmtree removes the scratch folder after each test.
import shutil
# subprocess runs the notarisation script and the zsh syntax check.
import subprocess
# tempfile.mkdtemp makes the scratch folder for each test.
import tempfile
# unittest is the test framework.
import unittest

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# The release script under test: tools/notarize_release.zsh, which submits the app to Apple and staples the result.
SCRIPT = ROOT / 'tools' / 'notarize_release.zsh'
# Text of BuildApp.command, read (never run) to pin how the build signs and calls the notarisation script.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')

# Stand-in for Apple's xcrun: a zsh script written into a scratch folder and put first on the script's tool path. It logs
# each call to $SHIM_LOG and answers by case: profile check (history) succeeds, reports a missing profile, or reports an
# offline fault with secret-looking text that must never be shown; submit returns JSON with a fixed id and the status in
# $SHIM_STATUS (default Accepted); log returns an error list; staple and validate succeed; anything else exits 3.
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
# Stand-in for ditto (the zip tool): logs the call and creates an empty file at the last argument, so the script finds the archive it asked for.
DITTO = '#!/bin/zsh\nprint -r -- "ditto $*" >> "$SHIM_LOG"\n: > "${@[-1]}"\n'
# Stand-in for spctl (Gatekeeper's check): logs the call and prints either 'source=Notarized Developer ID' (the default) or
# 'source=Developer ID' when $SHIM_SPCTL is anything else, to test the build refusing an app that is signed but not notarised.
SPCTL = r'''#!/bin/zsh
print -r -- "spctl $*" >> "$SHIM_LOG"
if [[ "${SHIM_SPCTL:-notarized}" == notarized ]]; then
  print -u2 -r -- "$4: accepted"; print -u2 -r -- "source=Notarized Developer ID"
else
  print -u2 -r -- "$4: accepted"; print -u2 -r -- "source=Developer ID"
fi
'''
# Stand-in for python3 that runs the system Python 3, because the script's restricted PATH holds only the shim folder and system folders.
PYTHON = '#!/bin/zsh\nexec /usr/bin/python3 "$@"\n'


# Tests the notarisation script against the stand-in tools: the commands run, their order and flags, what is printed and
# recorded, and that a missing profile skips without failing while any other failure stops the build (D-095). They
# protect the release from publishing an unnotarised app by accident and the credentials from being echoed.
class NotariseScriptTests(unittest.TestCase):
    # Before each test build a scratch folder with the stand-in tools and a fake app bundle holding only an Info.plist.
    def setUp(self):
        # A unique scratch folder; the prefix makes it easy to find if a test leaves it behind.
        self.folder = Path(tempfile.mkdtemp(prefix='MWBMPartners-Notary-test-'))
        # addCleanup deletes the folder after the test even on failure (True means ignore errors).
        self.addCleanup(shutil.rmtree, self.folder, True)
        # Sub-folder that will hold the stand-in tools.
        tools = self.folder / 'tools'
        # Create it.
        tools.mkdir()
        # Write each stand-in as an executable file named after the real tool.
        for name, text in (('xcrun', XCRUN), ('ditto', DITTO), ('spctl', SPCTL), ('python3', PYTHON)):
            # Write the script text.
            (tools / name).write_text(text)
            # chmod 755 so it can be run.
            (tools / name).chmod(0o755)
        # Remember the tools folder and the log file the stand-ins append to.
        self.tools, self.log = tools, self.folder / 'log.txt'
        # The fake app bundle the script will be pointed at.
        self.bundle = self.folder / 'MeedyaMuxer.app'
        # Create Contents/ inside it (parents=True makes the bundle folder too).
        (self.bundle / 'Contents').mkdir(parents=True)
        # Info.plist carries the version 9.9.9 and build 99, which the script reads for its record.
        (self.bundle / 'Contents' / 'Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>9.9.9</string>'
            '<key>CFBundleVersion</key><string>99</string></dict></plist>')
        # Where the script writes its notarisation record.
        self.record = self.folder / 'record.txt'

    # Helper: run the script with the stand-ins and extra settings; return the finished process (returncode, stdout, stderr).
    def run_script(self, **settings):
        # A near-empty environment: only system tools on PATH, scratch HOME and TMPDIR, the stand-in folder and log, so the real Keychain and tools are never touched.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder),
               'MEEDYA_TOOL_DIR': str(self.tools), 'SHIM_LOG': str(self.log)}
        # Test-specific switches (for example SHIM_PROFILE or SHIM_STATUS) are added on top.
        env.update(settings)
        # Run the script with the bundle and record paths; capture both output streams as text.
        return subprocess.run([str(SCRIPT), '--bundle', str(self.bundle), '--record', str(self.record)],
                              capture_output=True, text=True, env=env)

    # Helper: the lines the stand-ins logged, or an empty list if no tool was called.
    def commands(self):
        # Conditional expression: read the log only if it exists.
        return self.log.read_text().splitlines() if self.log.exists() else []

    # Scenario: the keychain profile does not exist. The build must still succeed (exit 0), print how to create the profile,
    # show nothing of Apple's error text, submit nothing and record NOT NOTARISED. A failure means a developer without
    # credentials could not build, or secret text leaked, or an upload was attempted.
    def test_a_missing_profile_skips_notarisation_and_says_how_to_set_it_up(self):
        # Simulate a missing profile under a made-up profile name.
        result = self.run_script(SHIM_PROFILE='no', MEEDYA_NOTARY_PROFILE='bogus-profile-name')
        # Exit 0: the build goes on.
        self.assertEqual(result.returncode, 0, result.stderr)
        # The output says the profile was not found.
        self.assertIn('profile not found', result.stdout)
        # The output gives the exact command to run once, with the profile name that was used.
        self.assertIn('NOT NOTARISED: run once: xcrun notarytool store-credentials bogus-profile-name --apple-id',
                      result.stdout)
        # It names the team ID.
        self.assertIn('--team-id Y5XK559SV9', result.stdout)
        # It warns that notarytool will ask for the app-specific password, which the script never reads (A16).
        self.assertIn('prompts for the app-specific password', result.stdout)
        # What notarytool said is never shown, and nothing was submitted.
        # The secret-looking error text from the stand-in must appear nowhere.
        self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
        # The only tool call was the profile check, so nothing was submitted.
        self.assertEqual(self.commands(), ['xcrun notarytool history --keychain-profile bogus-profile-name'])
        # Read the record file.
        record = self.record.read_text()
        # The record must say NOT NOTARISED.
        self.assertIn('NOT NOTARISED', record)
        # It must hold the version and build read from the plist.
        self.assertIn('9.9.9 build 99', record)

    # Scenario: the profile check fails for any other reason (offline, agreement not accepted, revoked): the build must stop
    # with exit 1, not claim the profile is missing, show nothing of Apple's text, submit nothing and record NOT CHECKED. A
    # failure means a real fault could be hidden as a skipped notarisation.
    def test_any_other_failure_of_the_profile_check_stops_the_build_and_shows_nothing_of_it(self):
        # Three kinds of failure; each uses the stand-in's fallback branch.
        for reason in ('offline', 'agreement', 'revoked'):
            # Report each reason separately.
            with self.subTest(reason=reason):
                # Run the script with this failure.
                result = self.run_script(SHIM_PROFILE=reason)
                # The build must fail.
                self.assertEqual(result.returncode, 1)
                # The message says the cause is something other than a missing profile.
                self.assertIn('for a reason other than a missing profile', result.stderr)
                # It must not print the how-to-create-a-profile advice, which would mislead.
                self.assertNotIn('NOT NOTARISED: run once', result.stdout + result.stderr)
                # No secret text from Apple's error may leak.
                self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
                # The last tool call was the profile check, so it stopped there.
                self.assertEqual(self.commands()[-1].split()[:3], ['xcrun', 'notarytool', 'history'])
                # No submit call at all.
                self.assertFalse(any('submit' in line for line in self.commands()))
                # The record says the state was NOT CHECKED.
                self.assertIn('NOT CHECKED', self.record.read_text())
                # Delete the log so the next reason starts with a clean record of calls.
                self.log.unlink()

    # Scenario: with no profile name set, the script uses MWBMPartners-Notary (A16). A failure means the machine-wide
    # profile name changed or is no longer the default.
    def test_the_default_profile_name(self):
        # Run with a missing profile so the script prints the command naming the profile it chose.
        result = self.run_script(SHIM_PROFILE='no')
        # The default name must appear in the printed store-credentials command.
        self.assertIn('xcrun notarytool store-credentials MWBMPartners-Notary ', result.stdout)

    # Scenario: an accepted submission. The commands must run in order: profile check, zip with ditto, submit, staple,
    # validate, Gatekeeper check; submit uses the profile, --wait, a 30 minute timeout and JSON output; the record holds
    # Accepted, the submission id and the Notarized Developer ID source. A failure means a step is missing, out of order or
    # not recorded.
    def test_an_accepted_app_is_submitted_stapled_checked_and_recorded_in_order(self):
        # Run with the default accepting stand-ins.
        result = self.run_script()
        # Must exit 0; on failure both streams are shown.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # The commands the stand-ins saw.
        log = self.commands()
        # Reduce each logged line to its tool and sub-command with a regular expression inside a list comprehension.
        kinds = [re.match(r'(xcrun \w+ \w+|ditto|spctl)', line).group(1) for line in log]
        # Exact order of the steps.
        self.assertEqual(kinds, ['xcrun notarytool history', 'ditto', 'xcrun notarytool submit', 'xcrun stapler staple',
                                 'xcrun stapler validate', 'spctl'])
        # The submit line.
        submit = next(line for line in log if 'submit' in line)
        # Flags every submit must carry: profile, wait for the result, 1800 second timeout, JSON so the id can be read.
        for part in ('--keychain-profile MWBMPartners-Notary', '--wait', '--timeout 1800', '--output-format json'):
            # Each flag must be present.
            self.assertIn(part, submit)
        # The last call must be the Gatekeeper assessment of the app as an executable.
        self.assertIn('--assess --type execute -vv', log[-1])
        # Read the record file.
        record = self.record.read_text()
        # The record states Accepted.
        self.assertIn('Accepted', record)
        # It holds the submission id from the stand-in.
        self.assertIn('11111111-2222-3333-4444-555555555555', record)
        # It holds Gatekeeper's source line proving the app is notarised.
        self.assertIn('source=Notarized Developer ID', record)

    # Scenario: Apple rejects the app (status Invalid). The build must fail with exit 1, print Apple's reasons so the
    # problem can be found, fetch the log, not staple and record NOT NOTARISED. A failure means a rejection could go
    # unnoticed or be unexplained.
    def test_an_invalid_app_prints_apples_reasons_and_fails(self):
        # Make the stand-in report Invalid.
        result = self.run_script(SHIM_STATUS='Invalid')
        # The build must fail.
        self.assertEqual(result.returncode, 1)
        # Apple's error message from the log call is printed.
        self.assertIn('not signed with a valid Developer ID certificate', result.stderr)
        # It names the file at fault.
        self.assertIn('mkvtoolnix/mkvmerge', result.stderr)
        # The script asked for the log of this submission id.
        self.assertTrue(any('notarytool log 11111111-2222-3333-4444-555555555555' in line for line in self.commands()))
        # Nothing was stapled: stapling a rejected app would be pointless and misleading.
        self.assertFalse(any('stapler' in line for line in self.commands()))
        # The record says NOT NOTARISED.
        self.assertIn('NOT NOTARISED', self.record.read_text())

    # Scenario: Apple accepted the app but Gatekeeper reports plain Developer ID, not Notarized. The build must fail and
    # record NOT VERIFIED. A failure means an app that Gatekeeper does not accept as notarised could be released.
    def test_an_app_that_gatekeeper_does_not_call_notarised_fails_the_build(self):
        # Make the spctl stand-in report plain Developer ID.
        result = self.run_script(SHIM_SPCTL='other')
        # The build must fail.
        self.assertEqual(result.returncode, 1)
        # The message names the missing 'Notarized Developer ID' status.
        self.assertIn('Notarized Developer ID', result.stderr)
        # The record says NOT VERIFIED.
        self.assertIn('NOT VERIFIED', self.record.read_text())

    # Scenario: an extra --note line (the bundled Qt Core version) is written to the record whatever the outcome (run plan section 7 step 4). A failure means a missing profile or a refused submission would leave the record without it.
    def test_a_note_line_reaches_the_record_in_every_outcome(self):
        # The line the build passes.
        note = 'Qt Core (bundled with MKVToolNix): 6.11.2'
        # Two outcomes: no profile (nothing submitted) and a normal accepted run.
        for settings in ({'SHIM_PROFILE': 'no'}, {}):
            # Same near-empty environment as run_script, plus this outcome's switch.
            env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder),
                   'MEEDYA_TOOL_DIR': str(self.tools), 'SHIM_LOG': str(self.log), **settings}
            # Run the script with the note added after the usual arguments.
            result = subprocess.run([str(SCRIPT), '--bundle', str(self.bundle), '--record', str(self.record), '--note', note],
                                    capture_output=True, text=True, env=env)
            # Exit 0 in both outcomes.
            self.assertEqual(result.returncode, 0, result.stderr)
            # The note is in the record.
            self.assertIn(note + '\n', self.record.read_text())

    # Scenario: the script never reads, asks for or stores the password (A16). A failure means a command that handles
    # credentials was added to the script.
    def test_no_password_is_read_or_asked_for(self):
        # Read the script as text.
        text = SCRIPT.read_text()
        # Forbidden patterns: Keychain lookups, a password variable, a --password flag, and silent read.
        for word in ('security find', 'find-generic-password', 'APPLE_PASSWORD', '--password', 'read -s'):
            # None may appear anywhere in the script.
            self.assertNotIn(word, text)


# Tests on BuildApp.command as text: syntax, signing flags and order, the notarisation call position, and the module list. The build is not run (a release build is never run in a test).
class BuildScriptTests(unittest.TestCase):
    # Scenario: both the build script and the notarisation script parse as valid zsh. A failure means a syntax error that
    # would only show during a release.
    def test_the_syntax_of_both_scripts_is_valid(self):
        # Both scripts.
        for path in (ROOT / 'BuildApp.command', SCRIPT):
            # zsh -n parses without running; check=True raises if the syntax is wrong.
            subprocess.run(['/bin/zsh', '-n', str(path)], check=True)

    # Scenario: signing uses the hardened runtime always and a secure timestamp for releases (A16). A failure means a
    # release could be signed in a way Apple would reject.
    def test_signing_uses_the_hardened_runtime_and_a_timestamp_for_releases(self):
        # The hardened runtime option is added to the signing options.
        self.assertIn('sign+=(--options runtime)', BUILD)
        # In the release branch (else) the secure timestamp flag is added.
        self.assertRegex(BUILD, r'else\n\s+sign\+=\(--timestamp\)')
        # For non-release builds the timestamp is switched off so local builds work offline.
        self.assertIn('sign+=(--timestamp=none)', BUILD)

    # Scenario: in BuildApp.command, signing goes inside out (nested tools, helpers, the bundle), then verify, runtime check, notarisation, install, zip. A failure means the order changed, for example notarising before the bundle is signed or zipping before stapling.
    def test_signing_order_is_inside_out_and_notarisation_comes_after_checks_and_before_publication(self):
        # Map each step name to where its text first appears in the build script; a dict comprehension.
        places = {name: BUILD.index(text) for name, text in (
            # Signing the nested mkvtoolnix tools comes first.
            ('nested', '"${sign[@]}" --force "$mkv_file"'),
            # Then the helper programs.
            ('helpers', '"${sign[@]}" --force "$bundle/Contents/MacOS/AppleDecodeCheck"'),
            # Then the bundle itself, with its entitlements.
            ('bundle', '"${sign[@]}" --entitlements "$apple_src/MeedyaMuxer.entitlements" "$bundle"\n'),
            # Then the signature verification.
            ('verify', '/usr/bin/codesign --verify --deep --strict "$bundle"\nif'),
            # Then the hardened-runtime confirmation message.
            ('runtime', 'Hardened runtime confirmed'),
            # Then the call to the notarisation script.
            ('notarise', 'tools/notarize_release.zsh'),
            # Then installing the app.
            ('install', '"$scratch/install-app" "$bundle"'),
            # Last, making the zip archive from the stapled app.
            ('zip', '/usr/bin/ditto -c -k --keepParent "$destination"'))}
        # Sort the step names by their position in the file.
        order = sorted(places, key=places.get)
        # The order must match the signing-and-notarising sequence.
        self.assertEqual(order, ['nested', 'helpers', 'bundle', 'verify', 'runtime', 'notarise', 'install', 'zip'])

    # Scenario: mkvtoolnix's checksum and signature are verified before it is re-signed with our identity. A failure means a tampered download could be re-signed and shipped.
    def test_the_checksum_and_signature_checks_of_mkvtoolnix_come_before_re_signing_it(self):
        # The checksum check must come first in the script.
        self.assertLess(BUILD.index('shasum -a 256 mkvmerge'), BUILD.index('"${sign[@]}" --force "$mkv_file"'))
        # The signature check must come before re-signing as well.
        self.assertLess(BUILD.index('codesign --verify --strict "$mkv_stage/$mkv_file"'),
                        BUILD.index('"${sign[@]}" --force "$mkv_file"'))
# Scenario: a release build refuses to run when MEEDYA_TOOL_DIR (the stand-in tool folder) is set (#206). A failure means a release could be built with fake tools and not really be notarised.

    # Test method: a release build refuses stand-in tools.
    def test_a_release_build_refuses_to_run_with_stand_in_tools_set_206(self):
        # Read from the script, not run: running a release build is never done in a test.
        # The guard line as it is written in the script.
        guard = 'if [[ -n "${MEEDYA_TOOL_DIR:-}" ]]; then'
        # It must exist.
        self.assertIn(guard, BUILD)
        # The guard must come before the release flag is set.
        self.assertLess(BUILD.index(guard), BUILD.index('    release_build=true\n'))
        # It must sit after the --release argument test, so only release runs are guarded.
        self.assertLess(BUILD.index('if [[ "${1:-}" == --release ]]; then'), BUILD.index(guard))
        # The text between the guard and the release flag.
        after = BUILD[BUILD.index(guard):BUILD.index('    release_build=true\n')]
        # That text must contain an exit 1, so the guard stops the build.
        self.assertIn('exit 1', after)

    # Scenario: the fdk (non-free AAC encoder) build is skipped in release builds, since it cannot be redistributed. A failure means it could be shipped.
    def test_the_fdk_exclusion_is_kept(self):
        # The fdk build step is wrapped in a test that release_build is false.
        self.assertIn('if [[ "$release_build" == false ]]; then\n    fdk_build', BUILD)

    # Scenario: the only entitlement is the Apple-events one used by the finish action (D-149). A failure means a broader permission was added.
    def test_the_only_entitlement_is_the_one_the_finish_action_needs(self):
        # Changed by D-149: the hardened app sends one Apple event, to System Events, and needs this to be allowed to ask.
        # The word --entitlements appears twice in the build script: once for the app and once for the sandboxed Live Activity add-on (D-441).
        self.assertEqual(BUILD.count('--entitlements'), 2)
        # The app itself is signed with the one file named below.
        self.assertIn('--entitlements "$apple_src/MeedyaMuxer.entitlements" "$bundle"', BUILD)
        # List every key in the entitlements file.
        keys = re.findall(r'<key>([^<]+)</key>', (ROOT / 'src' / 'apple' / 'MeedyaMuxer.entitlements').read_text())
        # The only key is permission to send Apple events.
        self.assertEqual(keys, ['com.apple.security.automation.apple-events'])

    # Scenario: the notarisation record file name is in the build, and the zip is made after notarisation so it holds the stapled app. A failure means the archive could ship without the ticket.
    def test_the_record_is_kept_beside_the_archive_and_the_zip_is_made_from_the_stapled_app(self):
        # The record is saved as a -notarisation.txt file.
        self.assertIn('-notarisation.txt', BUILD)
        # Notarisation must come before the zip command.
        self.assertLess(BUILD.index('tools/notarize_release.zsh'), BUILD.index('--keepParent "$destination"'))

    # Scenario: the release record carries the bundled Qt Core version (run plan section 7 step 4), in the notarised and the ad hoc case. A failure means the record loses the line again.
    def test_the_record_carries_the_qt_core_version_in_both_cases(self):
        # The line is built once, from the library file name.
        self.assertIn('qt_line="Qt Core (bundled with MKVToolNix): ', BUILD)
        # It is built before the notary call.
        self.assertLess(BUILD.index('qt_line='), BUILD.index('tools/notarize_release.zsh'))
        # Notarised case: passed to the script with --note, which writes it for every outcome.
        self.assertIn('--record "$notary_record" --note "$qt_line"', BUILD)
        # Ad hoc case: appended to the record by the build itself.
        self.assertIn('print -r -- "$qt_line" >> "$notary_record"', BUILD)

    # Scenario: run the version-extraction lines of the build alone on a stand-in file (never the build). A failure means 6.X.Y is no longer read from libQt6Core.6.X.Y.dylib, or a disagreement with the library's own number is no longer shown.
    def test_the_qt_version_lines_read_the_file_name(self):
        # Cut the block out of the build text: from its first comment to the line before the signature check.
        block = BUILD[BUILD.index('# Qt Core version for the release record'):BUILD.index('# Same signature check for the Qt Core library.')]
        # A scratch folder holding a stand-in that is not a real library (otool finds nothing in it).
        folder = Path(tempfile.mkdtemp(prefix='MWBMPartners-Qt-test-'))
        # Delete it afterwards.
        self.addCleanup(shutil.rmtree, folder, True)
        # The stand-in file, named as the official build names it.
        fake = folder / 'libQt6Core.6.9.9.dylib'
        # Any text will do.
        fake.write_text('not a library')
        # Helper: run the block with the build's shell options on one file and return the process.
        def run(path):
            # zsh -c with the file as $1; the block then prints the line it built.
            return subprocess.run(['/bin/zsh', '-c', 'set -eu; mkv_core="$1"; ' + block + ' print -r -- "$qt_line"', 'zsh', str(path)],
                                  capture_output=True, text=True, env={'PATH': '/usr/bin:/bin', 'HOME': str(folder)})
        # It ran cleanly and gave the version from the name.
        result = run(fake)
        # Check status and text together.
        self.assertEqual((result.returncode, result.stdout.strip()), (0, 'Qt Core (bundled with MKVToolNix): 6.9.9'), result.stderr)
        # The real official library, when this Mac has it: its own number agrees with its name, so no disagreement is shown.
        real = sorted(Path('/Applications/MKVToolNix.app/Contents/MacOS/libs').glob('libQt6Core.6.*.*.dylib'))
        # Only when present.
        if real:
            # Same block on the real file.
            result = run(real[0])
            # Exactly the name's version.
            self.assertEqual(result.stdout.strip(), 'Qt Core (bundled with MKVToolNix): ' + real[0].name[len('libQt6Core.'):-len('.dylib')], result.stderr)

    # Scenario: every module the worker imports is copied by the build. A failure means the packaged app would crash on a missing import.
    def test_the_build_copies_every_worker_module(self):
        # Names imported at top level by remux_helper.py.
        modules = set(re.findall(r'^import (\w+)$', (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(), re.M))
        # The same for library_metadata.py (set union update).
        modules |= set(re.findall(r'^import (\w+)$', (ROOT / 'src' / 'engine' / 'library_metadata.py').read_text(), re.M))
        # Names of all Python files in src, the ones that are shipped.
        shipped = {path.stem for path in (ROOT / 'src' / 'engine').glob('*.py')}
        # Names of Python files mentioned in the build script, meaning those it copies.
        copied = set(re.findall(r'(\w+)\.py', BUILD))
        # Only modules that are both imported and shipped need to be copied.
        for module in modules & shipped:
            # Each must be named in the build script.
            self.assertIn(module, copied, f'{module}.py is imported by the worker but BuildApp.command does not copy it')
        # damaged_input is also checked by name in addition to the generated list. Reason not recorded (remux_helper.py has no top-level import of it, so the list above would not include it).
        for imported in ('damaged_input',):
            # Must also be copied.
            self.assertIn(imported, copied)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
