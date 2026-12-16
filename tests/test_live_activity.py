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
        self.assertIn('-Xlinker -weak_framework -Xlinker ActivityKit', app_line)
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

    # Scenario: with an SDK older than 27.3 the build goes on without the add-on and says so in the agreed words.
    def test_an_older_sdk_skips_the_add_on_with_a_clear_line(self):
        # Check one promise.
        self.assertIn('xcrun --show-sdk-version', BUILD)
        # Check one promise.
        self.assertIn('Live Activity not included', BUILD)
        # Check one promise.
        self.assertIn('live_activity_included', BUILD)

    # Scenario: the add-on's Info.plist keys, written inside BuildApp.command, are the ones the system needs.
    def test_the_add_on_plist_keys(self):
        # The add-on's plist is the second heredoc in the script.
        start = BUILD.index('Contents/Info.plist" <<PLIST', BUILD.index('live_appex="$bundle'))
        # The add-on plist text.
        text = BUILD[BUILD.index('<?xml', start):BUILD.index('</plist>', start) + len('</plist>')]
        # Fill the two shell variables, then read it as a real property list.
        info = plistlib.loads(text.replace('$app_build', '88').replace('$app_version', '0.36.1').encode())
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

    # Scenario: the add-on is sandboxed and asks for nothing else.
    def test_the_add_on_entitlements_hold_only_the_sandbox(self):
        # Read the entitlements.
        data = plistlib.loads((APPLE / 'MeedyaMuxerLiveActivity.entitlements').read_bytes())
        # Check one promise.
        self.assertEqual(data, {'com.apple.security.app-sandbox': True})

    # Scenario: the app's own plist says it supports Live Activities.
    def test_the_app_plist_supports_live_activities(self):
        # Check one promise.
        self.assertIn('<key>NSSupportsLiveActivities</key><true/>', BUILD)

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
                self.assertIn('#if canImport(ActivityKit)', before[before.rindex('func '):], line)
        # The attributes are guarded the same way.
        self.assertIn('#if canImport(ActivityKit)', ATTRIBUTES)
        # Check one promise.
        self.assertIn('@available(macOS 27.3, *)', ATTRIBUTES)
        # The bridge never shows an alert.
        self.assertNotIn('NSAlert', BRIDGE)

    # Scenario: the app calls the bridge from the progress refresh, at the end of a run, at launch and on quit.
    def test_the_app_is_wired_to_the_bridge(self):
        # Go through each item.
        for call in ('LiveActivityBridge.shared.update(', 'LiveActivityBridge.shared.finish()',
                     'LiveActivityBridge.shared.endLeftovers()', 'LiveActivityBridge.shared.endAllNow()'):
            # Check one promise.
            self.assertEqual(APP.count(call), 1, call)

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
