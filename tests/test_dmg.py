# The release DMG (D-135): packaging steps run on a generated stand-in app, and source-level checks of the Apple steps.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real Apple submission of a DMG cannot be tested here. These tests run tools/make_dmg.zsh on a tiny generated
stand-in app with the TEST-ONLY switch MEEDYA_DMG_TEST_SKIP_NOTARISATION (no signing, no Apple, no credentials), and read
the script's source to check the Apple steps, their order and their flags. The DMG is mounted only read-only, in a
scratch folder."""
# hashlib computes SHA-256 checksums of the DMG and of the vendored files.
import hashlib
# os reads the link and lists files inside the mounted image.
import os
# re matches numbers and text in the source files.
import re
# Path handles file locations portably.
from pathlib import Path
# shutil copies and deletes folders in the scratch area.
import shutil
# subprocess runs the packaging script, hdiutil, diskutil and the checkers.
import subprocess
# tempfile makes the throwaway folders.
import tempfile
# unittest is the standard test framework.
import unittest

# Project root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# The DMG packaging script under test.
SCRIPT = ROOT / 'tools' / 'make_dmg.zsh'
# Its source text, searched by the source-level tests.
SOURCE = SCRIPT.read_text(encoding='utf-8')
# The app build script, searched for how it calls the DMG script.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# Environment variable that lets the script skip signing and Apple submission. For tests only; a release build must refuse it.
SWITCH = 'MEEDYA_DMG_TEST_SKIP_NOTARISATION'
# A small Python program run in a separate process to read the Finder window settings (icon places and background type) from the image's .DS_Store file.
# It is a string constant, so it is run, not imported.
READ_WINDOW = '''import sys; sys.path.insert(0, sys.argv[2])
from ds_store import DSStore
with DSStore.open(sys.argv[1], 'r') as found:
    print(*found['MeedyaMuxer.app']['Iloc'], *found['Applications']['Iloc'], found['.']['icvp']['backgroundType'])
'''
# Folder of the vendored dmgbuild library (third-party code kept in the repository, D-145).
VENDOR = ROOT / 'third_party' / 'dmgbuild'
# The wheels the vendored files came from (D-145).
# SHA-256 hashes of the three wheel (packaged Python library) files the vendored code came from.
WHEELS = ('e19ab8c5e8238e6455d9ccb9175817be7fd62b9cdd1eef20f63dd88e0ec469ab',
          'fbacbb0bd5193ab3e66e5a47fff63619f15e374ffbec8ae29744251a6c8f05b5',
          '504ab8ac546f35bbd75ad014d6ad977c426660aa721f2cd3acf3dc2f664141bd')


# Protects the vendored copy of dmgbuild: exactly the files listed in SHA256SUMS are present and unchanged, they stay out of the app, and use no network.
# Failure means unreviewed or tampered code could be run while building a release (D-145).
class VendoredTests(unittest.TestCase):
    # Scenario: files on disk equal the list and their hashes. Failure means a file was added, removed or edited without updating the list.
    def test_the_vendored_files_are_exactly_those_listed(self):
        # Read SHA256SUMS into {file name: hash}; each line is 'hash  name' so reversing gives (name, hash).
        listed = dict(reversed(line.split()) for line in (VENDOR / 'SHA256SUMS').read_text().splitlines())
        # Set of every vendored file path (relative, forward slashes), except the list itself.
        present = {path.relative_to(VENDOR).as_posix() for path in VENDOR.rglob('*')
                   if not path.is_dir() and path.name != 'SHA256SUMS'}
        # The sets of files must be identical.
        self.assertEqual(present, set(listed))
        # Check every listed file.
        for name, digest in listed.items():
            # The file's real SHA-256 must equal the listed one; the name is shown on failure.
            self.assertEqual(hashlib.sha256((VENDOR / name).read_bytes()).hexdigest(), digest, name)
        # Read the record of where the files came from.
        versions = (VENDOR / 'VERSIONS').read_text()
        # Each wheel hash must be recorded there.
        for wheel in WHEELS:
            # Fails if a hash is missing from VERSIONS.
            self.assertIn(wheel, versions)

    # Scenario: the vendored code stays out of the app build and imports no network modules. Failure means build-time code could ship in the app or reach the internet.
    def test_they_are_not_put_in_the_app_and_use_no_network(self):
        # The app build script never mentions dmgbuild.
        self.assertNotIn('dmgbuild', BUILD)
        # Look at every vendored Python file.
        for path in VENDOR.rglob('*.py'):
            # None may import socket, http or urllib.request at the start of a line; the file name is shown on failure.
            self.assertNotRegex(path.read_text(encoding='utf-8'), r'(?m)^\s*(import|from) (socket|http|urllib\.request)\b',
                                path.name)

    # Scenario: the packaging script verifies the vendored files before running them and runs the tool in a locked-down way. Failure means a changed file could run first.
    def test_a_changed_or_added_file_stops_the_build(self):
        # The script reports a mismatch with the list.
        self.assertIn('do not match SHA256SUMS', SOURCE)
        # Order check: the verification step comes before the runner.
        self.assertLess(SOURCE.index('tools/check_vendored.py'), SOURCE.index('tools/run_dmgbuild.py'))
        # The runner starts Python with -I (isolated), -S (no site folders) and -B (no bytecode files).
        self.assertIn('-I -S -B "$repo/tools/run_dmgbuild.py"', SOURCE)
        # Read the runner's source.
        runner = (ROOT / 'tools' / 'run_dmgbuild.py').read_text(encoding='utf-8')
        # It appends to the import path (so it cannot shadow standard modules).
        self.assertIn('sys.path.append(', runner)
        # And never inserts at the front.
        self.assertNotIn('sys.path.insert(', runner)

    # Scenario: the checker script is run on a copy of the vendored folder after each kind of tampering. Failure means a stray, changed, cached or linked file would go undetected.
    def test_the_check_refuses_anything_that_is_not_pinned(self):
        # Path of the checker script.
        checker = str(ROOT / 'tools' / 'check_vendored.py')

        # Runs the checker on a folder in isolated mode and returns the finished process.
        def run(folder):
            # Capture the output for inspection.
            return subprocess.run(['/usr/bin/python3', '-I', '-S', '-B', checker, str(folder)], capture_output=True, text=True)

        # A scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as held:
            # Where the copy will live.
            copy = Path(held, 'dmgbuild')
            # Copy the pristine vendored folder.
            shutil.copytree(VENDOR, copy)
            # An untouched copy passes (exit status 0).
            self.assertEqual(run(copy).returncode, 0)
            # Add an unlisted file named like a standard library module that would run first if imported.
            (copy / 'plistlib.py').write_text('print("this would run first")\n')
            # Run the checker.
            stray = run(copy)
            # It must fail with status 1.
            self.assertEqual(stray.returncode, 1)
            # And name the stray file.
            self.assertIn('plistlib.py is not in the pinned list', stray.stderr)
            # Remove the stray file.
            (copy / 'plistlib.py').unlink()
            # Change a listed file's contents.
            (copy / 'NOTICE.txt').write_text('changed')
            # The checker names the changed file.
            self.assertIn('NOTICE.txt has changed', run(copy).stderr)
            # Restore the original file.
            shutil.copy(VENDOR / 'NOTICE.txt', copy / 'NOTICE.txt')
            # Create a cache folder, which must not exist.
            (copy / 'dmgbuild' / '__pycache__').mkdir()
            # Put a compiled Python file in it.
            (copy / 'dmgbuild' / '__pycache__' / 'core.cpython-39.pyc').write_bytes(b'x')
            # The checker fails.
            self.assertEqual(run(copy).returncode, 1)
            # Remove the cache folder.
            shutil.rmtree(copy / 'dmgbuild' / '__pycache__')
            # Add a symbolic link to a real file.
            (copy / 'dmgbuild' / 'linked.py').symlink_to(copy / 'dmgbuild' / 'core.py')
            # The checker says it is a link.
            self.assertIn('is a link', run(copy).stderr)


# Protects the real packaging script, run end to end on a tiny fake app with the test switch (no signing, no Apple).
# Failure means the DMG name, checksum, record, volume layout or refusals are wrong.
class StandInDmgTests(unittest.TestCase):
    # Runs before each test: builds the fake app in a new scratch folder.
    def setUp(self):
        # The scratch folder.
        self.folder = Path(tempfile.mkdtemp(prefix='MeedyaMuxer-dmg-test-'))
        # Delete it when the test ends, even on failure.
        self.addCleanup(shutil.rmtree, self.folder, True)
        # The fake app bundle path.
        self.app = self.folder / 'in' / 'MeedyaMuxer.app'
        # Create Contents/MacOS (and parents).
        (self.app / 'Contents' / 'MacOS').mkdir(parents=True)
        # Write a minimal Info.plist with version 9.9.9, build 99 and a build ID.
        (self.app / 'Contents' / 'Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>9.9.9</string>'
            '<key>CFBundleVersion</key><string>99</string><key>MacRemuxBuildID</key><string>20260101-000000</string>'
            '</dict></plist>')
        # A tiny executable helper so the app is not empty.
        helper = self.app / 'Contents' / 'MacOS' / 'ImagePrepare'
        # It is a shell script that does nothing.
        helper.write_text('#!/bin/sh\nexit 0\n')
        # Make it executable (rwxr-xr-x).
        helper.chmod(0o755)
        # Where the script will write its results.
        self.out = self.folder / 'out'

    # Runs the packaging script with the fake app and output folder. Extra arguments are passed on; extra keywords become environment variables.
    def run_script(self, *args, **extra):
        # A minimal environment: no real home folder, nothing from the user's shell.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder)}
        # Add the caller's variables (such as the test switch).
        env.update(extra)
        # Run the script, capturing output; returns the finished process.
        return subprocess.run([str(SCRIPT), str(self.app), str(self.out), *args], capture_output=True, text=True, env=env)

    # Scenario: a full run with the test switch. Expect a DMG named with version, build and architecture, a checksum file, a record, and a read-only mount that has the right contents and window. Failure means any release artifact is wrong.
    def test_the_packaging_steps_build_a_checked_dmg_with_a_checksum_and_a_record(self):
        # Run with the test switch set to 1.
        result = self.run_script(**{SWITCH: '1'})
        # It must succeed; its output is shown otherwise.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Find this Mac's architecture (arm64 or x86_64), which is part of the file name.
        arch = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()
        # Expected DMG name: <App>-<version>-build<N>-macOS-<arch>.dmg (A17).
        dmg = self.out / f'MeedyaMuxer-9.9.9-build99-macOS-{arch}.dmg'
        # The DMG exists.
        self.assertTrue(dmg.is_file())
        # Compute its SHA-256.
        digest = hashlib.sha256(dmg.read_bytes()).hexdigest()
        # The .sha256 file contains the hash, two spaces and the name, as shasum prints.
        self.assertEqual((self.out / (dmg.name + '.sha256')).read_text(), f'{digest}  {dmg.name}\n')
        # The notarisation record file for this architecture.
        record = (self.out / f'MeedyaMuxer-macOS-{arch}-notarisation.txt').read_text()
        # The record names the DMG.
        self.assertIn(dmg.name, record)
        # The record says this was NOT NOTARISED because of the test switch.
        self.assertIn('NOT NOTARISED (test switch', record)
        # The record holds the checksum.
        self.assertIn(digest, record)
        # The script warned that it ran in test mode.
        self.assertIn('TEST MODE', result.stderr)
        # Read-only mount in a scratch folder: volume name, app, link, and a read-only image.
        # A mount point inside the scratch folder.
        mount = self.folder / 'mount'
        # Create it.
        mount.mkdir()
        # Mount the image read-only, hidden from Finder and without opening a window.
        subprocess.run(['/usr/bin/hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', str(mount),
                        str(dmg)], check=True, capture_output=True)
        # try/finally makes sure the image is detached even if a check fails.
        try:
            # The app is inside the image.
            self.assertTrue((mount / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'ImagePrepare').exists())
            # The Applications entry is a link to /Applications (the drag target).
            self.assertEqual(os.readlink(mount / 'Applications'), '/Applications')
            # The window (D-145): the picture, the icon places, and nothing else showing.
            # The background picture exists.
            self.assertTrue((mount / '.background.tiff').is_file())
            # Only the app and the Applications link are visible (hidden files start with a dot).
            self.assertEqual(sorted(name for name in os.listdir(mount) if not name.startswith('.')),
                             ['Applications', 'MeedyaMuxer.app'])
            # Read the Finder icon places and background type from .DS_Store, using the vendored library.
            read = subprocess.run(['/usr/bin/python3', '-I', '-B', '-c', READ_WINDOW, str(mount / '.DS_Store'),
                                   str(ROOT / 'third_party' / 'dmgbuild')], capture_output=True, text=True)
            # The values are the app icon position, the Applications position and the background type.
            self.assertEqual(read.stdout.split(), ['170', '150', '490', '150', '2'], read.stderr)
            # Ask diskutil for details of the mounted volume.
            details = subprocess.run(['/usr/sbin/diskutil', 'info', str(mount)], capture_output=True, text=True).stdout
            # The volume is named with the version.
            self.assertRegex(details, r'Volume Name:\s+MeedyaMuxer 9\.9\.9')
            # The volume is read-only.
            self.assertRegex(details, r'Volume Read-Only:\s+Yes')
        finally:
            # Always unmount.
            subprocess.run(['/usr/bin/hdiutil', 'detach', str(mount)], capture_output=True)

    # Scenario: the app has not been stapled (no notarisation ticket) and no test switch. Failure means an unnotarised app could be packaged.
    def test_an_app_that_is_not_stapled_is_refused_and_nothing_is_written(self):
        # Run without the test switch.
        result = self.run_script()
        # Must fail with status 1.
        self.assertEqual(result.returncode, 1)
        # The message says it is not stapled.
        self.assertIn('not stapled', result.stderr)
        # No DMG was written.
        self.assertEqual(list(self.out.glob('*.dmg')), [])

    # Scenario: an app holding the private FDK programs (ffmpeg-fdk or ffprobe-fdk) is never packaged (D-333, D-436).
    def test_an_app_with_either_private_fdk_program_is_refused(self):
        # Try each program name in turn.
        for name in ('ffmpeg-fdk', 'ffprobe-fdk'):
            # Report each name separately.
            with self.subTest(program=name):
                # A stand-in program of that name inside the app.
                (self.app / 'Contents' / 'MacOS' / name).write_text('x')
                # Run with the test switch, which would otherwise succeed.
                result = self.run_script(**{SWITCH: '1'})
                # It must refuse.
                self.assertEqual(result.returncode, 1)
                # The message names the FDK encoder.
                self.assertIn('FDK AAC', result.stderr)
                # No DMG was written.
                self.assertEqual(list(self.out.glob('*.dmg')), [])
                # Remove it again for the next name.
                (self.app / 'Contents' / 'MacOS' / name).unlink()

    # Scenario: an app holding libdvdcss, as a file named after it or as code inside a program, is never packaged (D-508).
    # Failure means the DVD decryption library could reach a DMG.
    def test_an_app_with_libdvdcss_is_refused(self):
        # A file named after the library, then a program that holds its function name.
        for kind in ('file', 'code'):
            # Report each separately.
            with self.subTest(kind=kind):
                # The path of the stand-in.
                path = self.app / 'Contents' / ('Resources' if kind == 'file' else 'MacOS') / ('libdvdcss.2.dylib' if kind == 'file' else 'tool')
                # The folder may not exist in the stand-in app.
                path.parent.mkdir(parents=True, exist_ok=True)
                # Write something that holds the marker.
                path.write_text('x dvdcss_open x')
                # Run with the test switch, which would otherwise succeed.
                result = self.run_script(**{SWITCH: '1'})
                # It must refuse.
                self.assertEqual(result.returncode, 1)
                # The message names libdvdcss.
                self.assertIn('libdvdcss', result.stderr)
                # No DMG was written.
                self.assertEqual(list(self.out.glob('*.dmg')), [])
                # Remove it for the next kind.
                path.unlink()

    # Scenario: --release together with the test switch. Failure means a test-only skip could reach a published release.
    def test_the_test_switch_is_refused_for_a_release(self):
        # Run with both.
        result = self.run_script('--release', **{SWITCH: '1'})
        # Must fail with status 1.
        self.assertEqual(result.returncode, 1)
        # The message says the switch is for tests only.
        self.assertIn('for tests only', result.stderr)
        # No DMG exists (the output folder may not even exist).
        self.assertFalse(self.out.exists() and list(self.out.glob('*.dmg')))

    # Scenario: run twice with the same output folder. Failure means an earlier DMG could be silently overwritten.
    def test_an_existing_dmg_is_never_overwritten(self):
        # The first run succeeds.
        self.assertEqual(self.run_script(**{SWITCH: '1'}).returncode, 0)
        # The second run is refused.
        again = self.run_script(**{SWITCH: '1'})
        # With status 1.
        self.assertEqual(again.returncode, 1)
        # The message says the file already exists.
        self.assertIn('already exists', again.stderr)

    # Writes a Live Activity add-on into the fake app with the given version and build number: a real program (a copy of /usr/bin/true),
    # an Info.plist with the given bundle id, signed ad hoc with the sandbox entitlement unless sandbox is False.
    def add_live_activity(self, version, build, identifier='com.MeedyaSuite.MeedyaMuxer.LiveActivity', sandbox=True):
        # The add-on bundle, as BuildApp.command makes it.
        bundle = self.app / 'Contents' / 'PlugIns' / 'MeedyaMuxerLiveActivity.appex'
        # Its program folder.
        (bundle / 'Contents' / 'MacOS').mkdir(parents=True)
        # A real Mach-O program so that it can be signed.
        shutil.copy('/usr/bin/true', bundle / 'Contents' / 'MacOS' / 'MeedyaMuxerLiveActivity')
        # The keys the checks read, plus the ones codesign needs.
        (bundle / 'Contents' / 'Info.plist').write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>' + version +
            '</string><key>CFBundleVersion</key><string>' + build + '</string><key>CFBundleIdentifier</key><string>' + identifier +
            '</string><key>CFBundleExecutable</key><string>MeedyaMuxerLiveActivity</string><key>CFBundlePackageType</key><string>XPC!</string></dict></plist>')
        # The entitlements file to sign with: the real one, or an empty one.
        entitlements = self.folder / 'addon.entitlements'
        # Write the chosen content.
        entitlements.write_text('<?xml version="1.0"?><plist version="1.0"><dict>' +
                                ('<key>com.apple.security.app-sandbox</key><true/>' if sandbox else '') + '</dict></plist>')
        # Sign it ad hoc (no certificate, no network).
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', '--entitlements', str(entitlements), str(bundle)],
                       check=True, capture_output=True)

    # Scenario: the app has a Live Activity add-on whose version matches (D-441). Expect the DMG to be made. Failure means a good add-on is refused.
    def test_a_matching_live_activity_addon_is_accepted(self):
        # Add the add-on with the app's own version and build.
        self.add_live_activity('9.9.9', '99')
        # Run with the test switch.
        result = self.run_script(**{SWITCH: '1'})
        # It must succeed.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    # Scenario: the add-on has another build number than the app. Expect a refusal that names the add-on and no kept DMG record of success. Failure means a mismatched add-on could be published.
    def test_a_live_activity_addon_with_another_version_is_refused(self):
        # An add-on one build behind the app.
        self.add_live_activity('9.9.9', '98')
        # Run with the test switch.
        result = self.run_script(**{SWITCH: '1'})
        # It must fail and say why.
        self.assertNotEqual(result.returncode, 0)
        # The reason is named.
        self.assertIn("Live Activity add-on's version differs", result.stderr)

    # Scenario: the add-on has lost its sandbox entitlement. Expect a refusal naming the sandbox. Failure means an add-on macOS would not load could be published.
    def test_a_live_activity_addon_without_the_sandbox_is_refused(self):
        # A matching add-on signed without the sandbox.
        self.add_live_activity('9.9.9', '99', sandbox=False)
        # Run with the test switch.
        result = self.run_script(**{SWITCH: '1'})
        # It must fail and say why.
        self.assertNotEqual(result.returncode, 0)
        # The reason is named.
        self.assertIn('not sandboxed', result.stderr)

    # Scenario: the add-on has another bundle id. Expect a refusal naming the id. Failure means a wrong add-on could be published.
    def test_a_live_activity_addon_with_the_wrong_bundle_id_is_refused(self):
        # A sandboxed add-on with the wrong id.
        self.add_live_activity('9.9.9', '99', identifier='com.example.other')
        # Run with the test switch.
        result = self.run_script(**{SWITCH: '1'})
        # It must fail and say why.
        self.assertNotEqual(result.returncode, 0)
        # The reason is named.
        self.assertIn('wrong bundle id', result.stderr)

    # Scenario: the script's text checks the add-on's signature in a real run. Failure means an unsigned add-on could be published.
    def test_the_script_checks_the_addon_signature_outside_test_mode(self):
        # The check is in the source.
        self.assertIn('codesign --verify --strict "$inside/$live_appex"', SOURCE)

    # Scenario: the output folder is inside /Applications. Failure means the script could write into the installed apps folder.
    def test_applications_is_never_written_to(self):
        # Point the output at an impossible place inside /Applications.
        self.out = Path('/Applications/MeedyaMuxer-dmg-test-never-created')
        # Run with the test switch.
        result = self.run_script(**{SWITCH: '1'})
        # Must fail with status 1.
        self.assertEqual(result.returncode, 1)
        # Nothing was created there.
        self.assertFalse(self.out.exists())


# Protects the script's own text: syntax, the Apple steps and their order, the window geometry, and the no-password rules (A16, A17).
class DmgSourceTests(unittest.TestCase):
    # Scenario: zsh can parse the script. Failure means the script has a syntax error.
    def test_the_syntax_is_valid(self):
        # zsh -n parses without running; check=True raises on error.
        subprocess.run(['/bin/zsh', '-n', str(SCRIPT)], check=True)

    # Scenario: stapler validation, signing, history check, submission, staple, assessments, mounted-app checks and checksum happen in that order with these flags. Failure means a step is missing, out of order or lacks its flag.
    def test_the_apple_steps_run_in_order_with_the_right_flags(self):
        # The expected command fragments, in the required order.
        steps = ['xcrun stapler validate "$app"', 'tools/run_dmgbuild.py', 'codesign --force --sign "$identity" --timestamp "$dmg"',
                 'notarytool history --keychain-profile "$profile"', 'notarytool submit "$dmg" --keychain-profile "$profile" --wait',
                 'stapler staple "$dmg"', 'stapler validate "$dmg"',
                 'spctl --assess --type open --context context:primary-signature -vv "$dmg"',
                 'hdiutil attach -readonly -nobrowse', 'codesign --verify --deep --strict "$inside"',
                 'spctl --assess --type execute -vv "$inside"', 'cd "$outdir" && /usr/bin/shasum -a 256']
        # Position of each fragment in the script.
        places = [SOURCE.index(step) for step in steps]
        # The positions must already be in ascending order.
        self.assertEqual(places, sorted(places))
        # The notary profile defaults to MWBMPartners-Notary but can be overridden by MEEDYA_NOTARY_PROFILE (A16).
        self.assertIn('MEEDYA_NOTARY_PROFILE:-MWBMPartners-Notary', SOURCE)
        # The volume name and temporary image path.
        self.assertIn('"MeedyaMuxer $version" "$work/image.dmg"', SOURCE)
        # Read the dmgbuild settings file.
        settings = (ROOT / 'tools' / 'dmg_settings.py').read_text(encoding='utf-8')
        # The image holds a link to /Applications.
        self.assertIn("symlinks = {'Applications': '/Applications'}", settings)
        # Format UDZO, a compressed read-only disk image.
        self.assertIn("format = 'UDZO'", settings)
        # The output name follows the A17 pattern.
        self.assertIn('MeedyaMuxer-$version-build$build-macOS-$arch.dmg', SOURCE)

    # Scenario: the instruction text sits inside the visible window (D-170). Failure means it is cut off again.
    def test_the_instruction_text_fits_inside_the_visible_window(self):
        """D-170: the window frame includes the title bar, so the old text (306 to 380 down a 400 frame) was cut off."""
        # Read the window settings.
        settings = (ROOT / 'tools' / 'dmg_settings.py').read_text(encoding='utf-8')
        # Read the Swift source that draws the background.
        art = (ROOT / 'tools' / 'dmg_background.swift').read_text(encoding='utf-8')
        # Window height from the settings (width 660).
        frame_height = int(re.search(r'window_rect = \(\(\d+, \d+\), \(660, (\d+)\)\)', settings).group(1))
        # Row of the Applications icon.
        icon_row = int(re.search(r"'Applications': \(\d+, (\d+)\)", settings).group(1))
        # Where the instruction text starts in the drawing.
        text_top = int(re.search(r'let textTop: CGFloat = (\d+)', art).group(1))
        # The text's height.
        text_height = int(re.search(r'let textHeight: CGFloat = (\d+)', art).group(1))
        # The drawing uses the same icon row as the settings.
        self.assertEqual(int(re.search(r'let iconRow: CGFloat = (\d+)', art).group(1)), icon_row)
        # Height of the title bar, 28 points.
        title_bar = 28
        # The text must end inside the visible area even if the chrome were twice the title bar (old geometry: 380 > 344).
        # The text bottom is within the frame minus twice the title bar.
        self.assertLessEqual(text_top + text_height, frame_height - 2 * title_bar)
        # The text starts below the icons and their names (64 plus 20 points).
        self.assertGreater(text_top, icon_row + 64 + 20)  # below the icons and their names
        # The status bar is hidden.
        self.assertIn('show_status_bar = False', settings)
        # The path bar is hidden.
        self.assertIn('show_pathbar = False', settings)
        # The toolbar is hidden.
        self.assertIn('show_toolbar = False', settings)

    # Scenario: the script never reads, asks for or stores a password and never uses admin rights or AppleScript (A16.2). Failure means a credential risk.
    def test_no_password_is_read_or_asked_for_and_no_admin_rights_are_used(self):
        # Words that would indicate password handling or elevation.
        for word in ('find-generic-password', 'APPLE_PASSWORD', '--password', 'read -s', 'sudo', 'osascript'):
            # None may appear in the script.
            self.assertNotIn(word, SOURCE)

    # Scenario: the build script calls the DMG script after notarisation and the ZIP, and only for an accepted notarisation with --release. Failure means a DMG could be made from an unnotarised app.
    def test_the_build_calls_it_after_the_zip_and_only_for_a_notarised_app(self):
        # Order check: notarisation comes before the DMG call.
        self.assertLess(BUILD.index('tools/notarize_release.zsh'), BUILD.index('"$repo/tools/make_dmg.zsh"'))
        # Order check: the ZIP step comes before the DMG call.
        self.assertLess(BUILD.index('--keepParent "$destination"'), BUILD.index('"$repo/tools/make_dmg.zsh"'))
        # The build only proceeds when the status line says Accepted.
        self.assertIn("'^Notarisation status: Accepted'", BUILD)
        # The DMG call passes --release (looked for within 200 characters after it).
        self.assertIn('--release', BUILD[BUILD.index('"$repo/tools/make_dmg.zsh"'):][:200])

    # Scenario: a release build with the test switch set stops before building. Failure means a test-only skip could slip into a release.
    def test_a_release_build_refuses_the_test_switch_before_building_anything(self):
        # The guard line as it appears in the build script (an f-string, so the doubled braces print as single ones).
        guard = f'if [[ -n "${{{SWITCH}:-}}" ]]; then'
        # The guard exists.
        self.assertIn(guard, BUILD)
        # Order check: the guard comes after the --release option is read.
        self.assertLess(BUILD.index('if [[ "${1:-}" == --release ]]; then'), BUILD.index(guard))
        # Order check: and before release_build=true takes effect.
        self.assertLess(BUILD.index(guard), BUILD.index('    release_build=true\n'))
        # The guard exits with status 1.
        self.assertIn('exit 1', BUILD[BUILD.index(guard):BUILD.index('    release_build=true\n')])


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
