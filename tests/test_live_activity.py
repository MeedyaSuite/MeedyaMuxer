# The Live Activity (progress in the menu bar, D-440, D-441): the pure rules, and the build, plist, entitlement and settings promises.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Half of this module compiles and runs tests/live_activity_state_check.swift against the real rules file; the other half reads the
# sources as text. Nothing here shows a Live Activity: that needs macOS 27.3 on real hardware and is NOT tested (see D-441).

"""The rules file is built with the Swift check and run; the sources are read to pin the build steps, keys and guards. HOME and
TMPDIR must be scratch folders. The Swift part is skipped without swiftc."""
# Path for file names, re for text patterns, shutil.which to find swiftc, subprocess to run it, tempfile for a scratch folder.
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest

# Repository root: tests/x.py -> parents[1].
ROOT = Path(__file__).resolve().parents[1]
# The Swift compiler, or None.
SWIFTC = shutil.which('swiftc')
# The sources under test, read once.
APPLE = ROOT / 'src' / 'apple'
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
BRIDGE = (APPLE / 'LiveActivityBridge.swift').read_text(encoding='utf-8')
RULES = (APPLE / 'LiveActivityState.swift').read_text(encoding='utf-8')
ATTRIBUTES = (APPLE / 'LiveActivityAttributes.swift').read_text(encoding='utf-8')
WIDGET = (APPLE / 'LiveActivityWidget.swift').read_text(encoding='utf-8')
APP = (APPLE / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


# Runs the real rules through the Swift check program. A failure names the case that gave a different answer.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class LiveActivityRulesProgram(unittest.TestCase):
    # Scenario: build LiveActivityState.swift with the check and run it. It must print OK.
    def test_the_fixed_cases_pass(self):
        # A scratch folder holds the program and the module cache.
        with tempfile.TemporaryDirectory() as holder:
            # The resolved scratch folder.
            folder = Path(holder).resolve()
            # Where the program is written.
            program = folder / 'live-activity-check'
            # Compile the rules and the check.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-module-cache-path', str(folder / 'cache'), str(APPLE / 'LiveActivityState.swift'),
                 str(ROOT / 'tests' / 'live_activity_state_check.swift'), '-o', str(program)],
                capture_output=True, text=True, timeout=600)
            # Check one promise.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Run the check program.
            done = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
            # Check one promise.
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            # Check one promise.
            self.assertTrue(done.stdout.strip().endswith('OK'), done.stdout[-1000:])


# Text-level promises about the build, the add-on's files and the app's wiring.
class LiveActivitySource(unittest.TestCase):
    # Scenario: the rules file stays free of UI, ActivityKit and storage code, so it can be tested without a window.
    def test_the_rules_stay_pure(self):
        # Go through each item.
        for word in ('import SwiftUI', 'import AppKit', 'import ActivityKit', 'NSAlert', 'AppStorage'):
            # Check one promise.
            self.assertNotIn(word, RULES, word)

    # Scenario: the app's build list has the three shared files, and links ActivityKit weakly so the app starts on macOS 13.
    def test_the_app_build_has_the_files_and_a_weak_link(self):
        # Go through each item.
        for name in ('LiveActivityState', 'LiveActivityAttributes', 'LiveActivityBridge'):
            # Check one promise.
            self.assertIn('"$apple_src/%s.swift"' % name, BUILD, name)
        # The widget file is for the add-on only, never the app.
        app_line = [line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift"' in line and 'CatalogSettings' in line][0]
        # Check one promise.
        self.assertNotIn('LiveActivityWidget', app_line)
        # Check one promise.
        self.assertIn('"${live_app_flags[@]}"', app_line)
        # The flag and the weak link are in the gated list, not on the always-on line (D-443).
        self.assertNotIn('-weak_framework', app_line)
        # The app minimum stays as before.
        self.assertIn('<key>LSMinimumSystemVersion</key><string>13.0</string>', BUILD)

    # Scenario: the build makes the add-on, signs it with the hardened-runtime options, and does so BEFORE signing the app.
    def test_the_add_on_is_built_and_signed_before_the_app(self):
        # Where the add-on compile starts.
        build_at = BUILD.index('-application-extension')
        # Where the add-on is signed.
        sign_at = BUILD.index('"${sign[@]}" --force --entitlements "$apple_src/MeedyaMuxerLiveActivity.entitlements" "$live_appex"')
        # Where the app is signed.
        app_sign_at = BUILD.index('"${sign[@]}" --entitlements "$apple_src/MeedyaMuxer.entitlements" "$bundle"')
        # Check one promise.
        self.assertLess(build_at, sign_at)
        # Check one promise.
        self.assertLess(sign_at, app_sign_at)
        # The three add-on files are compiled together.
        for name in ('LiveActivityState', 'LiveActivityAttributes', 'LiveActivityWidget'):
            # Check one promise.
            self.assertIn('"$apple_src/%s.swift"' % name, BUILD[build_at:sign_at], name)
        # Check one promise.
        self.assertIn('Contents/PlugIns/MeedyaMuxerLiveActivity.appex', BUILD)

    # Scenario: the SDK gate comes BEFORE the app compile and the app plist, and only the gate adds the -D flag, the weak link and the plist key (D-443).
    def test_the_gate_comes_first_and_alone_adds_the_flag_the_weak_link_and_the_plist_key(self):
        # The gate's first line, the app plist, and the app compile.
        gate_at = BUILD.index('live_sdk=$(')
        # Where the app's Info.plist is written.
        plist_at = BUILD.index('cat > "$bundle/Contents/Info.plist"')
        # Where the app compile starts.
        compile_at = BUILD.index('-parse-as-library -swift-version 5 -O \\\n    -target "$(/usr/bin/uname -m)-apple-macos13.0" \\\n    -module-cache-path "$scratch/cache" \\\n    "$apple_src/MacRemuxHelperApp.swift"')
        # Check one promise.
        self.assertLess(gate_at, plist_at)
        # Check one promise.
        self.assertLess(plist_at, compile_at)
        # The flag, the weak link and the plist key each appear once, inside the gated if block.
        gated = BUILD[BUILD.index('if [[ "$live_activity_included" == true ]]; then\n    # The flag'):plist_at]
        # Check one promise.
        self.assertIn('live_app_flags=(-D MEEDYA_LIVE_ACTIVITY -Xlinker -weak_framework -Xlinker ActivityKit)', gated)
        # Check one promise.
        self.assertIn('live_plist_key="<key>NSSupportsLiveActivities</key><true/>"', gated)
        # Check one promise.
        self.assertEqual(BUILD.count('-weak_framework'), 1)
        # Check one promise.
        self.assertEqual(BUILD.count('NSSupportsLiveActivities'), 1)
        # A failed lookup must not stop the script under set -eu.
        self.assertIn('xcrun --show-sdk-version 2>/dev/null || true)', BUILD)
        # The add-on compile gets the same flag.
        self.assertIn('-D MEEDYA_LIVE_ACTIVITY -Xlinker -e', BUILD)
        # The extension's text says it plainly when it is left out.
        self.assertIn('Live Activity not included', BUILD)

    # Runs the build script's own gate text with a stand-in for xcrun that answers `answer` (or fails when it is None), and returns the
    # three values the gate sets, one per line.
    def run_gate(self, answer):
        # Cut the gate out of the real script.
        gate = BUILD[BUILD.index('live_sdk=$('):BUILD.index('# Write Info.plist from a here-document.')]
        # A scratch folder for the stand-in.
        with tempfile.TemporaryDirectory() as holder:
            # The stand-in tool.
            stub = Path(holder) / 'xcrun'
            # It prints the answer, or fails.
            stub.write_text('#!/bin/sh\n' + ('echo %s\n' % answer if answer else 'exit 1\n'))
            # Make it runnable.
            stub.chmod(0o755)
            # The gate text with the stand-in in place of the real xcrun, then the values printed. set -eu as in the script.
            script = 'set -eu\n' + gate.replace('/usr/bin/xcrun', str(stub)) + 'print -r -- "$live_activity_included"; print -r -- "${live_app_flags[*]}"; print -r -- "$live_plist_key"\n'
            # Run it in zsh.
            done = subprocess.run(['/bin/zsh', '-c', script], capture_output=True, text=True, timeout=60)
            # It must not fail.
            self.assertEqual(done.returncode, 0, done.stderr)
            # The three lines.
            return done.stdout.splitlines()

    # Scenario: forced SDK versions. 27.3 and 28.0 include the add-on; 26.5, 27.2 and a failing xcrun do not, and add no flag or plist key.
    def test_the_gate_chooses_correctly_for_forced_sdk_versions(self):
        # Go through each version.
        for version in ('27.3', '28.0'):
            # The gate's three lines.
            lines = self.run_gate(version)
            # Check one promise.
            self.assertEqual(lines[0], 'true', version)
            # Check one promise.
            self.assertIn('-D MEEDYA_LIVE_ACTIVITY', lines[1], version)
            # Check one promise.
            self.assertIn('NSSupportsLiveActivities', lines[2], version)
        # Go through each version that must leave it out; None is a failing xcrun.
        for version in ('26.5', '27.2', None):
            # The gate's three lines (the last two may be empty, so they are padded).
            lines = self.run_gate(version) + ['', '']
            # Check one promise.
            self.assertEqual(lines[0], 'false', version)
            # Check one promise.
            self.assertEqual(lines[1], '', version)
            # Check one promise.
            self.assertEqual(lines[2], '', version)

    # Typechecks the app's whole Swift file list with swiftc against the given SDK folder. Returns the finished process.
    def typecheck_app(self, sdk, flag):
        # The files, read from the real build line.
        line = [x for x in BUILD.splitlines() if 'MacRemuxHelperApp.swift"' in x and 'CatalogSettings' in x][0]
        # Each file name between the quotes.
        files = [str(APPLE / name) for name in re.findall(r'"\$apple_src/([^"]+\.swift)"', line)]
        # A scratch module cache.
        with tempfile.TemporaryDirectory() as holder:
            # The command: typecheck only, same options as the build.
            command = ['/usr/bin/xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                       '-sdk', str(sdk), '-target', 'arm64-apple-macos13.0', '-module-cache-path', holder]
            # The flag only when the gate would pass it.
            if flag:
                command += ['-D', 'MEEDYA_LIVE_ACTIVITY']
            # Run it.
            return subprocess.run(command + files, capture_output=True, text=True, timeout=900)

    # Scenario: with the older macOS 26.5 SDK and no flag, the app's whole file list compiles (this was the S1 fault). Skipped without that SDK.
    def test_the_whole_app_typechecks_against_an_older_sdk_without_the_flag(self):
        # The older SDK that Command Line Tools ships.
        sdk = Path('/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk')
        # Without it there is nothing to test.
        if not (SWIFTC and sdk.exists()):
            self.skipTest('the macOS 26.5 SDK is not installed here')
        # Typecheck without the flag.
        done = self.typecheck_app(sdk, False)
        # Check one promise.
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])

    # Scenario: with the installed SDK (27.3 or newer) and the flag, the app's whole file list compiles. Skipped on an older SDK.
    def test_the_whole_app_typechecks_against_the_installed_sdk_with_the_flag(self):
        # The installed SDK's version.
        version = subprocess.run(['/usr/bin/xcrun', '--show-sdk-version'], capture_output=True, text=True).stdout.strip()
        # Only a 27.3 or newer SDK has ActivityKit for the Mac.
        if not (SWIFTC and version and tuple(int(x) for x in version.split('.')[:2]) >= (27, 3)):
            self.skipTest('the installed SDK is older than 27.3')
        # The installed SDK folder.
        sdk = subprocess.run(['/usr/bin/xcrun', '--show-sdk-path'], capture_output=True, text=True).stdout.strip()
        # Typecheck with the flag.
        done = self.typecheck_app(sdk, True)
        # Check one promise.
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])

    # Scenario: the re-sign script used by tools/make_test_build.zsh keeps the add-on's sandbox entitlement (D-443). A scratch app holds a
    # real program and a real add-on program, signed ad hoc as BuildApp.command does; the script re-signs it; the sandbox must survive.
    # A control shows the old way (signing the add-on's program on its own, no entitlements) loses it.
    def test_the_resign_script_keeps_the_add_on_sandbox(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as holder:
            # Its resolved path.
            folder = Path(holder).resolve()
            # The scratch app and its add-on.
            app = folder / 'MeedyaMuxer.app'
            # The add-on bundle.
            appex = app / 'Contents' / 'PlugIns' / 'MeedyaMuxerLiveActivity.appex'
            # Make the program folders.
            (app / 'Contents' / 'MacOS').mkdir(parents=True)
            # The add-on's program folder.
            (appex / 'Contents' / 'MacOS').mkdir(parents=True)
            # Real Mach-O programs (copies of /usr/bin/true).
            shutil.copy('/usr/bin/true', app / 'Contents' / 'MacOS' / 'MeedyaMuxer')
            # The add-on's program.
            shutil.copy('/usr/bin/true', appex / 'Contents' / 'MacOS' / 'MeedyaMuxerLiveActivity')
            # The plists codesign needs.
            (app / 'Contents' / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'com.example.app', 'CFBundleExecutable': 'MeedyaMuxer', 'CFBundlePackageType': 'APPL'}))
            # The add-on's plist.
            (appex / 'Contents' / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'com.MeedyaSuite.MeedyaMuxer.LiveActivity', 'CFBundleExecutable': 'MeedyaMuxerLiveActivity', 'CFBundlePackageType': 'XPC!'}))
            # The app's entitlements file (empty on purpose: the add-on's must come from its own file).
            app_ent = folder / 'app.entitlements'
            # An empty set.
            app_ent.write_bytes(plistlib.dumps({}))
            # The add-on's real entitlements file.
            addon_ent = APPLE / 'MeedyaMuxerLiveActivity.entitlements'
            # Sign the add-on as BuildApp.command does, then the app.
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', '--entitlements', str(addon_ent), str(appex)], check=True, capture_output=True)
            # The app.
            subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', '--entitlements', str(app_ent), str(app)], check=True, capture_output=True)

            # Reads the add-on's entitlements text.
            def entitlements():
                # codesign prints them as XML on standard output.
                return subprocess.run(['/usr/bin/codesign', '-d', '--entitlements', ':-', str(appex)], capture_output=True, text=True).stdout

            # Before: sandboxed.
            self.assertIn('com.apple.security.app-sandbox', entitlements())
            # Run the real script (no secure timestamp, ad hoc identity).
            done = subprocess.run([str(ROOT / 'tools' / 'resign_scratch_app.zsh'), '--app', str(app), '--identity', '-', '--no-timestamp',
                                   '--app-entitlements', str(app_ent), '--addon-entitlements', str(addon_ent)], capture_output=True, text=True, timeout=120)
            # It must succeed and have signed one add-on.
            self.assertEqual(done.returncode, 0, done.stderr)
            # The count line.
            self.assertIn('Signed 1 add-on(s)', done.stdout)
            # After: still sandboxed, and the whole app verifies.
            self.assertIn('com.apple.security.app-sandbox', entitlements())
            # Check one promise.
            subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(app)], check=True, capture_output=True)
            # Control: the old loop signed the add-on's program alone with no entitlements; that strips the sandbox.
            subprocess.run(['/usr/bin/codesign', '--force', '--options', 'runtime', '--sign', '-', str(appex / 'Contents' / 'MacOS' / 'MeedyaMuxerLiveActivity')], check=True, capture_output=True)
            # Check one promise.
            self.assertNotIn('com.apple.security.app-sandbox', subprocess.run(['/usr/bin/codesign', '-d', '--entitlements', ':-', str(appex / 'Contents' / 'MacOS' / 'MeedyaMuxerLiveActivity')], capture_output=True, text=True).stdout)

    # Scenario: the test-build script uses that re-sign script and checks the sandbox in both apps.
    def test_the_test_build_script_resigns_through_the_script_and_checks_the_sandbox(self):
        # The script's text.
        text = (ROOT / 'tools' / 'make_test_build.zsh').read_text(encoding='utf-8')
        # Check one promise.
        self.assertIn('tools/resign_scratch_app.zsh', text)
        # Check one promise.
        self.assertIn('MeedyaMuxerLiveActivity.entitlements', text)
        # Check one promise.
        self.assertIn('com.apple.security.app-sandbox', text)
        # The re-sign script leaves add-on programs out of the program loop and signs bundles with the add-on entitlements.
        resign = (ROOT / 'tools' / 'resign_scratch_app.zsh').read_text(encoding='utf-8')
        # Check one promise.
        self.assertIn("-not -path '*.appex/*'", resign)
        # Check one promise.
        self.assertIn('--entitlements "$addon_ent" "$appex"', resign)
        # The add-on is signed before the app.
        self.assertLess(resign.index('"$addon_ent" "$appex"'), resign.index('--entitlements "$app_ent" "$app"'))

    # Scenario: the add-on's Info.plist keys, written inside BuildApp.command, are the ones the system needs.
    def test_the_add_on_plist_keys(self):
        # The add-on's plist is the second heredoc in the script.
        start = BUILD.index('Contents/Info.plist" <<PLIST', BUILD.index('live_appex="$bundle'))
        # The add-on plist text.
        text = BUILD[BUILD.index('<?xml', start):BUILD.index('</plist>', start) + len('</plist>')]
        # Fill the two shell variables, then read it as a real property list.
        info = plistlib.loads(text.replace('$app_build', '89').replace('$app_version', '0.37.0').encode())
        # Check one promise.
        self.assertEqual(info['CFBundleIdentifier'], 'com.MeedyaSuite.MeedyaMuxer.LiveActivity')
        # Check one promise.
        self.assertEqual(info['NSExtension']['NSExtensionPointIdentifier'], 'com.apple.widgetkit-extension')
        # Check one promise.
        self.assertEqual(info['LSMinimumSystemVersion'], '27.3')
        # Same version and build as the app, from the same two variables (A18).
        self.assertIn('<key>CFBundleVersion</key><string>$app_build</string>', BUILD)
        # Check one promise.
        self.assertEqual(BUILD.count('<key>CFBundleVersion</key><string>$app_build</string>'), 2)
        # Check one promise.
        self.assertEqual(BUILD.count('<key>CFBundleShortVersionString</key><string>$app_version</string>'), 2)
        # No App Group.
        self.assertNotIn('application-groups', BUILD)
        # The three keys every bundle is expected to carry (#599).
        self.assertEqual(info['CFBundleInfoDictionaryVersion'], '6.0')
        self.assertEqual(info['CFBundleSupportedPlatforms'], ['MacOSX'])
        self.assertEqual(info['CFBundleDevelopmentRegion'], 'en')

    # Scenario: the add-on is sandboxed and asks for nothing else.
    def test_the_add_on_entitlements_hold_only_the_sandbox(self):
        # Read the entitlements.
        data = plistlib.loads((APPLE / 'MeedyaMuxerLiveActivity.entitlements').read_bytes())
        # Check one promise.
        self.assertEqual(data, {'com.apple.security.app-sandbox': True})

    # Scenario: the app's own plist says it supports Live Activities only when the add-on is included (D-443).
    def test_the_app_plist_supports_live_activities(self):
        # Check one promise.
        self.assertIn('live_plist_key="<key>NSSupportsLiveActivities</key><true/>"', BUILD)
        # The app plist writes the gated value, not a fixed key.
        self.assertIn('    $live_plist_key\n', BUILD)

    # Scenario: every ActivityKit call in the bridge is behind both guards, so nothing runs on an older system or SDK.
    def test_the_bridge_guards_every_activitykit_call(self):
        # Every line that names ActivityKit types or methods.
        calls = ('Activity<', 'ActivityAuthorizationInfo', 'ActivityContent(')
        # The bridge, line by line.
        lines = BRIDGE.splitlines()
        # Go through each item.
        for number, line in enumerate(lines):
            if any(name in line for name in calls) and not line.strip().startswith('//'):
                # The nearest guard above, within the same method, must be the availability check.
                before = '\n'.join(lines[:number])
                # Check one promise.
                self.assertIn('if #available(macOS 27.3, *)', before[before.rindex('func '):], line)
                # Check one promise.
                self.assertIn('#if MEEDYA_LIVE_ACTIVITY', before[before.rindex('func '):], line)
        # The attributes are guarded the same way.
        self.assertIn('#if MEEDYA_LIVE_ACTIVITY', ATTRIBUTES)
        # The old test, which is true on older SDKs where every type is unavailable, is gone (D-443).
        self.assertNotIn('canImport(ActivityKit)', ATTRIBUTES + BRIDGE)
        # Check one promise.
        self.assertIn('@available(macOS 27.3, *)', ATTRIBUTES)
        # The bridge never shows an alert.
        self.assertNotIn('NSAlert', BRIDGE)

    # Scenario: the app calls the bridge from the progress refresh, at the end of a run, at launch and on quit.
    def test_the_app_is_wired_to_the_bridge(self):
        # Go through each item.
        for call in ('LiveActivityBridge.shared.update(', 'LiveActivityBridge.shared.finish(',
                     'LiveActivityBridge.shared.endLeftovers()', 'LiveActivityBridge.shared.endAllNow()'):
            # Check one promise.
            self.assertEqual(APP.count(call), 1, call)

    # Scenario: the last card is told how the run ended, from the same QueueOutcome the finish action uses, and it is sent after
    # that outcome has been worked out (#599). Before, finish() took nothing and always said Done at 100 percent.
    def test_the_end_of_a_run_passes_the_real_outcome(self):
        # Where the outcome is made and where the last card is asked for.
        made_at = APP.index('let finished = QueueOutcome(processed: count')
        call_at = APP.index('LiveActivityBridge.shared.finish(')
        # The call comes after the outcome, and before the stop flags are cleared.
        self.assertLess(made_at, call_at)
        self.assertLess(call_at, APP.index('clearStop()', made_at))
        # It hands over the outcome's own counts.
        call = APP[call_at:call_at + 300]
        for part in ('succeeded: finished.succeeded', 'failures: finished.failures', 'reviews: finished.reviews',
                     'stopped: includesWaiting ? finished.stopped : stopped'):
            self.assertIn(part, call, part)
        # The bridge builds the last card with the pure rule, and no longer forces a full bar.
        self.assertIn('LiveActivityRules.finalCard(', BRIDGE)
        self.assertNotIn('fraction: 1', BRIDGE)

    # Scenario: no card is sent between jobs, when the bar already counts a failed job as done and there is no job name.
    def test_no_card_is_sent_between_jobs(self):
        self.assertIn('if let job = activeJob { LiveActivityBridge.shared.update(name: job.name', APP)

    # Scenario: a change inside the one-second gap is kept and sent by a timer, and the timer is cancelled when the run ends or the app quits.
    def test_a_held_back_change_is_sent_later(self):
        self.assertIn('case .wait(let seconds):', BRIDGE)
        self.assertIn('self.sendLatest()', BRIDGE)
        # Once in finish, once on quit.
        self.assertEqual(BRIDGE.count('pending?.cancel()'), 2)

    # Scenario: quitting with no activity on the system does not wait for anything.
    def test_quit_does_not_wait_without_an_activity(self):
        body = BRIDGE[BRIDGE.index('func endAllNow()'):]
        check = 'if current == nil && Activity<MeedyaMuxerActivityAttributes>.activities.isEmpty { return }'
        self.assertLess(body.index(check), body.index('DispatchSemaphore'))

    # Scenario: the add-on never assumes a finished run was a successful one: the only "Done" words are fallbacks for a missing endText.
    def test_the_widget_draws_how_the_run_ended(self):
        self.assertNotIn('card.finished ? "Done"', WIDGET)
        self.assertIn('card.finished ? (card.endText ?? "Done")', WIDGET)

    # Scenario: the guide's General list names the settings in the order the Settings window shows them.
    def test_the_guide_lists_the_general_settings_in_window_order(self):
        guide = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
        line = [x for x in guide.splitlines() if x.startswith('- **General**:')][0]
        names = ['Keep the Mac awake while processing', 'Stop a running Time Machine backup', 'When all queued jobs finish',
                 'Also if some jobs failed', 'Allow more than one copy', 'Show progress in the menu bar (Live Activity)',
                 'Show format badges', 'Long lines in the Properties text views', 'where the app is kept']
        places = [line.index(name) for name in names]
        self.assertEqual(places, sorted(places))

    # Scenario: the Settings switch exists, is off by default, is greyed out on an older system, and says why.
    def test_the_settings_switch(self):
        # Check one promise.
        self.assertIn('@AppStorage(LiveActivityRules.settingKey) private var showLiveActivity = false', APP)
        # Check one promise.
        self.assertIn('Toggle("Show progress in the menu bar (Live Activity)", isOn: $showLiveActivity)', APP)
        # Check one promise.
        self.assertIn('.disabled(!LiveActivityRules.systemSupportsIt)', APP)
        # Check one promise.
        self.assertIn('LiveActivityRules.needsNewerSystemText', APP)
        # Check one promise.
        self.assertIn('static let needsNewerSystemText = "Needs macOS 27.3 or later"', RULES)
        # The bridge reads the same stored value, and treats a missing value as off (bool(forKey:) is false when unset).
        self.assertIn('UserDefaults.standard.bool(forKey: LiveActivityRules.settingKey)', BRIDGE)

    # Scenario: the widget file is the add-on's only entry point and is not part of the app's file list.
    def test_the_widget_file_is_the_add_on_entry(self):
        # Check one promise.
        self.assertEqual(len(re.findall(r'^@main', WIDGET, re.M)), 1)
        # Check one promise.
        self.assertIn('ActivityConfiguration(for: MeedyaMuxerActivityAttributes.self)', WIDGET)


if __name__ == '__main__':
    unittest.main()
