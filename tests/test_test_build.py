# The notarised internal test build script (D-383, #563), tested with stand-ins for Apple's tools and for the build.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A real build and a real Apple submission cannot be tested here. These tests copy tools/make_test_build.zsh and
tools/notarize_release.zsh into a small throw-away git checkout (whose folder name has a space and an ampersand), give it a
stand-in BuildApp.command and stand-ins for xcrun, codesign, spctl, security, ditto, hdiutil and file, and check which
commands run, in which order and with which flags, what is placed in build/test/, and that every failure leaves the apps
already there untouched."""
# os builds the environment, Path handles files, shutil copies and removes folders, subprocess runs the script.
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

# The real repository, where the script under test and the files it needs are read from.
ROOT = Path(__file__).resolve().parents[1]
# The script under test.
SCRIPT = ROOT / 'tools' / 'make_test_build.zsh'
# Its source, for the checks that read the text.
SOURCE = SCRIPT.read_text(encoding='utf-8')

# Stand-in for BuildApp.command: logs the tool-folder variables, then makes the normal app, the DMG and the Plus app.
BUILD_APP = r'''#!/bin/zsh
print -r -- "BuildApp $* MEDIAINFO=${MEEDYA_MEDIAINFO_BUILD:-} IAMFDEC=${MEEDYA_IAMFDEC_BUILD:-} FDK=${MEEDYA_FDK_BUILD:-} MKV=${MEEDYA_MKVTOOLNIX_BUILD:-unset} HELPER=${MEEDYA_ANALYSIS_HELPER_BUILD:-unset}" >> "$SHIM_LOG"
[[ "${SHIM_BUILD:-ok}" == fail ]] && exit 1
repo=${0:A:h}
plist='<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>9.9.9</string><key>CFBundleVersion</key><string>99</string><key>MacRemuxBuildID</key><string>20260101-000000</string></dict></plist>'
mkdir -p "$repo/build/release/MeedyaMuxerPlus" "$repo/build/release/MeedyaMuxer.app/Contents/MacOS" "$repo/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/MacOS/deeper/deepest"
print -r -- "$plist" > "$repo/build/release/MeedyaMuxer.app/Contents/Info.plist"
print -r -- "$plist" > "$repo/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/Info.plist"
print x > "$repo/build/release/MeedyaMuxer.app/Contents/MacOS/MeedyaMuxer.macho"
[[ "${SHIM_NORMAL_FDK:-no}" == yes ]] && print x > "$repo/build/release/MeedyaMuxer.app/Contents/MacOS/${SHIM_NORMAL_FDK_NAME:-ffmpeg-fdk}"
plus="$repo/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/MacOS"
print x > "$plus/MeedyaMuxer.macho"; print x > "$plus/deeper/mid.macho"; print x > "$plus/deeper/deepest/low.macho"; print text > "$plus/readme.txt"
if [[ "${SHIM_PLUS_FDK:-yes}" == yes ]]; then print x > "$plus/ffmpeg-fdk"; chmod 755 "$plus/ffmpeg-fdk"; fi
if [[ "${SHIM_PLUS_PROBE:-yes}" == yes && "${SHIM_PLUS_FDK:-yes}" == yes ]]; then print x > "$plus/ffprobe-fdk"; chmod 755 "$plus/ffprobe-fdk"; fi
[[ "${SHIM_PLUS_STALE:-no}" == yes ]] && /usr/bin/touch -t 200001010000 "$repo/build/release/MeedyaMuxerPlus/MeedyaMuxer.app/Contents/Info.plist"
if [[ -n "${MEEDYA_ANALYSIS_HELPER_BUILD:-}" && "${SHIM_HELPER:-yes}" == yes ]]; then print x > "$repo/build/release/MeedyaMuxer.app/Contents/MacOS/meedya-analysis-block"; print x > "$plus/meedya-analysis-block"; fi
[[ "${SHIM_DMG:-yes}" == yes ]] && : > "$repo/build/release/MeedyaMuxer-9.9.9-build99-macOS-$(/usr/bin/uname -m).dmg"
exit 0
'''
# Stand-in for xcrun: the profile check, submit, log and stapler, as in tests/test_notarisation.py.
XCRUN = r'''#!/bin/zsh
print -r -- "xcrun $*" >> "$SHIM_LOG"
case "$1 $2" in
  "notarytool history")
    case "${SHIM_PROFILE:-yes}" in
      yes) exit 0 ;;
      no) print -u2 "Error: No Keychain password item found for profile: ${4}"; print -u2 "SECRET-LOOKING-ERROR-TEXT"; exit 1 ;;
      *) print -u2 "Error: offline. SECRET-LOOKING-ERROR-TEXT"; exit 1 ;;
    esac ;;
  "notarytool submit") print -r -- '{"id": "11111111-2222-3333-4444-555555555555", "status": "'"${SHIM_STATUS:-Accepted}"'"}'; exit 0 ;;
  "notarytool log") print -r -- '{"issues": []}'; exit 0 ;;
  "stapler staple") exit 0 ;;
  "stapler validate") exit 0 ;;
esac
exit 3
'''
# Stand-in for ditto: a zip request writes an empty file; a copy copies the folder.
DITTO = '#!/bin/zsh\nprint -r -- "ditto $*" >> "$SHIM_LOG"\nif [[ "$1" == -c ]]; then : > "${@[-1]}"; else /bin/cp -R "$1" "$2"; fi\n'
# Stand-in for spctl: accepted as notarised.
SPCTL = '#!/bin/zsh\nprint -r -- "spctl $*" >> "$SHIM_LOG"\nprint -u2 -r -- "$4: accepted"; print -u2 -r -- "source=Notarized Developer ID"\n'
# Stand-in for codesign: logs the call and succeeds.
CODESIGN = '#!/bin/zsh\nprint -r -- "codesign $*" >> "$SHIM_LOG"\n'
# Stand-in for security: lists one Developer ID Application identity.
SECURITY = '#!/bin/zsh\nprint -r -- "  1) ABCDEF0123456789ABCDEF0123456789ABCDEF01 \\"Developer ID Application: Test (TEAM)\\""\n'
# Stand-in for file: Mach-O for names ending in .macho.
FILE = '#!/bin/zsh\nif [[ "${@[-1]}" == *.macho ]]; then print "Mach-O 64-bit executable arm64"; else print "ASCII text"; fi\n'
# Stand-in for hdiutil: attach copies the normal app to the mount point (and logs whether -readonly was given); detach logs.
HDIUTIL = r'''#!/bin/zsh
print -r -- "hdiutil $*" >> "$SHIM_LOG"
if [[ "$1" == attach ]]; then
  mp=${@[(i)-mountpoint]}; mp=${@[$((mp+1))]}
  /bin/cp -R "$SHIM_NORMAL_APP" "$mp/MeedyaMuxer.app"
fi
exit 0
'''
# Stand-in for python3, which notarize_release.zsh uses to read Apple's answer.
PYTHON = '#!/bin/zsh\nexec /usr/bin/python3 "$@"\n'


# Runs the script against the throw-away checkout and reads back what the stand-ins logged.
class TestBuildScriptTests(unittest.TestCase):
    # Make the checkout, the stand-ins and a log file for each test.
    def setUp(self):
        # Scratch folder, removed when the test ends.
        self.folder = Path(tempfile.mkdtemp(prefix='MWBMPartners-TestBuild-test-'))
        # Remove it even on failure.
        self.addCleanup(shutil.rmtree, self.folder, True)
        # The fake main checkout: a space and an ampersand in its name must be handled by the quoting.
        self.repo = self.folder.resolve() / 'Test & Repo'
        # Its tools and source folders.
        (self.repo / 'tools').mkdir(parents=True)
        (self.repo / 'src' / 'apple').mkdir(parents=True)
        # The real script and the notarisation script are copied in, and run as the real code would.
        for name in ('make_test_build.zsh', 'notarize_release.zsh', 'resign_scratch_app.zsh', 'fdk_folder_check.zsh'):
            shutil.copy(ROOT / 'tools' / name, self.repo / 'tools' / name)
            (self.repo / 'tools' / name).chmod(0o755)
        # The entitlements file the script passes to codesign.
        (self.repo / 'src' / 'apple' / 'MeedyaMuxer.entitlements').write_text('<plist/>')
        (self.repo / 'src' / 'apple' / 'MeedyaMuxerLiveActivity.entitlements').write_text('<plist/>')
        # A complete private Plus FFmpeg folder (outside the checkout, which has no build/ folder at the start): both programs (the first holding the libdvdcss marker) and the licences.
        full = self.folder / 'plus-ffmpeg-full'
        self.fdk = full
        (full / 'bin').mkdir(parents=True)
        (full / 'FDK Licenses').mkdir()
        (full / 'bin' / 'ffmpeg-fdk').write_text('dvdcss_open')
        (full / 'bin' / 'ffprobe-fdk').write_text('x')
        (full / 'bin' / 'ffmpeg-fdk').chmod(0o755)
        (full / 'bin' / 'ffprobe-fdk').chmod(0o755)
        (full / 'FDK Licenses' / 'libdvdcss-COPYING-GPLv2.txt').write_text('x')
        # The stand-in build.
        (self.repo / 'BuildApp.command').write_text(BUILD_APP)
        (self.repo / 'BuildApp.command').chmod(0o755)
        # build/ is ignored, as in the real repository.
        (self.repo / '.gitignore').write_text('/build/\n')
        # Make it a git checkout with one commit, so it is clean.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder)}
        subprocess.run(['/usr/bin/git', 'init', '-q'], cwd=self.repo, env=env, check=True)
        subprocess.run(['/usr/bin/git', 'add', '.'], cwd=self.repo, env=env, check=True)
        subprocess.run(['/usr/bin/git', '-c', 'user.email=t@example.com', '-c', 'user.name=t', 'commit', '-q', '-m', 'x'],
                       cwd=self.repo, env=env, check=True)
        # The stand-in tools.
        self.tools = self.folder / 'tools'
        self.tools.mkdir()
        for name, text in (('xcrun', XCRUN), ('ditto', DITTO), ('spctl', SPCTL), ('codesign', CODESIGN),
                           ('security', SECURITY), ('file', FILE), ('hdiutil', HDIUTIL), ('python3', PYTHON)):
            (self.tools / name).write_text(text)
            (self.tools / name).chmod(0o755)
        # Where the stand-ins log, and where the stand-in DMG finds the normal app.
        self.log = self.folder / 'log.txt'
        self.normal_app = self.repo / 'build' / 'release' / 'MeedyaMuxer.app'
        # The result folder.
        self.test_dir = self.repo / 'build' / 'test'

    # Run the script; keywords become environment variables for the stand-ins.
    def run_script(self, *args, **settings):
        # A minimal environment, with no real home folder and nothing from the user's shell.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder),
               'MEEDYA_TOOL_DIR': str(self.tools), 'SHIM_LOG': str(self.log), 'SHIM_NORMAL_APP': str(self.normal_app), 'MEEDYA_FDK_BUILD': str(self.fdk)}
        env.update(settings)
        return subprocess.run([str(self.repo / 'tools' / 'make_test_build.zsh'), *args], capture_output=True,
                              text=True, env=env, cwd=self.repo)

    # The logged commands, one per line.
    def commands(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    # Put two old apps and an unrelated file in build/test/, to see what a run leaves alone or replaces.
    def old_results(self):
        # Make the folder.
        self.test_dir.mkdir(parents=True)
        # The two apps from an earlier run.
        for name in ('MeedyaMuxer.app', 'MeedyaMuxerPlus.app'):
            (self.test_dir / name).mkdir()
            (self.test_dir / name / 'OLD').write_text('old')
            # Each carries its build number (101), which names the folder it is kept in.
            (self.test_dir / name / 'Contents').mkdir()
            (self.test_dir / name / 'Contents' / 'Info.plist').write_text(
                '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleVersion</key><string>101</string></dict></plist>')
        # Something that is not one of the two apps.
        (self.test_dir / 'keep-me.txt').write_text('keep')

    # Scenario (b111, S4): an MEEDYA_FDK_BUILD already in the environment is used as it is, not replaced by the default.
    def test_an_fdk_folder_from_the_environment_is_kept(self):
        # A complete folder of its own, with the programs directly inside it.
        own = self.folder / 'own fdk'
        (own / 'FDK Licenses').mkdir(parents=True)
        for name in ('ffmpeg-fdk', 'ffprobe-fdk'):
            (own / name).write_text('dvdcss_open')
            (own / name).chmod(0o755)
        (own / 'FDK Licenses' / 'libdvdcss-COPYING-GPLv2.txt').write_text('x')
        result = self.run_script('--dry-run', MEEDYA_FDK_BUILD=str(own))
        self.assertIn(f'MEEDYA_FDK_BUILD={own}', result.stdout)
        self.assertIn(f'The private Plus FFmpeg folder is complete: {own}', result.stdout)

    # Scenario (b111, S4): an incomplete FDK folder stops a real run before anything is built, with a plain message.
    def test_an_incomplete_fdk_folder_stops_before_building(self):
        # A folder with only the encoder: no ffprobe-fdk, no licences.
        thin = self.folder / 'thin fdk'
        thin.mkdir()
        (thin / 'ffmpeg-fdk').write_text('x')
        (thin / 'ffmpeg-fdk').chmod(0o755)
        result = self.run_script(MEEDYA_FDK_BUILD=str(thin))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ffprobe-fdk is missing', result.stderr)
        self.assertIn('MEEDYA_FDK_BUILD', result.stderr)
        self.assertFalse([line for line in self.commands() if line.startswith('BuildApp')], 'nothing was built')

    # Scenario: --dry-run. Nothing runs, but every step and the exact commands are printed, with spaces and ampersands quoted.
    def test_a_dry_run_prints_every_step_and_runs_nothing(self):
        # Run in dry mode, with a tool folder named with a space and an ampersand.
        result = self.run_script('--dry-run', MEEDYA_MEDIAINFO_BUILD='/a b/c&d/mi')
        # It succeeds.
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # No stand-in was called and nothing was built or made.
        self.assertEqual(self.commands(), [])
        self.assertFalse((self.repo / 'build').exists())
        # Every step heading is there.
        for heading in ('0. Checks before building', '1. Release build', '2. Re-sign', '3. Notarise', '4. Check both apps',
                        '5. Place the apps'):
            self.assertIn(heading, result.stdout)
        # The build command names its variables and quotes the path with a space and an ampersand.
        self.assertIn("'MEEDYA_MEDIAINFO_BUILD=/a b/c&d/mi'", result.stdout)
        self.assertIn('BuildApp.command', result.stdout)
        self.assertIn('--release', result.stdout)
        # The notarisation call, the DMG mount and the signing flags are printed.
        self.assertIn('notarize_release.zsh', result.stdout)
        self.assertIn('--bundle', result.stdout)
        self.assertIn('hdiutil attach -readonly', result.stdout)
        self.assertIn('--options runtime --timestamp --sign', result.stdout)
        self.assertIn('--entitlements', result.stdout)
        self.assertIn('notarytool history --keychain-profile MWBMPartners-Notary', result.stdout)

    # Scenario: a real run on stand-ins. The profile is tested first, the build runs with the tool folders, the Plus copy is
    # re-signed deepest first then the app, the copy is notarised, both apps are checked, and only then are the two apps
    # placed in build/test/. Nothing else in build/test/ is touched.
    def test_a_full_run_builds_signs_notarises_checks_and_places_the_two_apps(self):
        # An earlier result and an unrelated file are already in the result folder.
        self.old_results()
        # Run for real on the stand-ins.
        result = self.run_script(MEEDYA_MKVTOOLNIX_BUILD='/mkv folder')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = self.commands()
        # The profile check comes before the build.
        self.assertTrue(log[0].startswith('xcrun notarytool history --keychain-profile MWBMPartners-Notary'), log[0])
        build = next(line for line in log if line.startswith('BuildApp'))
        self.assertLess(log.index(build), next(i for i, line in enumerate(log) if line.startswith('codesign')))
        # The default tool folders are under the main checkout's build/tool-builds/, and MKVToolNix is passed on.
        self.assertIn('--release', build)
        self.assertIn(f'MEDIAINFO={self.repo}/build/tool-builds/mi79', build)
        self.assertIn(f'IAMFDEC={self.repo}/build/tool-builds/iamfdec-out', build)
        self.assertIn(f'FDK={self.fdk}', build)
        self.assertIn('MKV=/mkv folder', build)
        # Signing: every Mach-O file deepest first, the app last with the entitlements, never in the build's own copy.
        signs = [line for line in log if line.startswith('codesign --force')]
        self.assertEqual(len(signs), 4, signs)
        for line in signs:
            self.assertIn('--options runtime --timestamp --sign ABCDEF0123456789ABCDEF0123456789ABCDEF01', line)
            self.assertNotIn('build/release/MeedyaMuxerPlus', line)
        self.assertTrue(signs[0].endswith('deeper/deepest/low.macho'), signs[0])
        self.assertTrue(signs[1].endswith('deeper/mid.macho'), signs[1])
        self.assertTrue(signs[2].endswith('MacOS/MeedyaMuxer.macho'), signs[2])
        self.assertIn('--entitlements', signs[3])
        self.assertTrue(signs[3].endswith('plus/MeedyaMuxer.app'), signs[3])
        # Notarisation of the copy: submit with the profile and wait; then the DMG is mounted read-only and detached.
        submit = next(line for line in log if 'notarytool submit' in line)
        self.assertIn('--keychain-profile MWBMPartners-Notary', submit)
        self.assertIn('--wait', submit)
        attach = next(line for line in log if line.startswith('hdiutil attach'))
        self.assertIn('-readonly', attach)
        self.assertTrue(any(line.startswith('hdiutil detach') for line in log))
        self.assertLess(log.index(attach), log.index(next(line for line in log if line.startswith('hdiutil detach'))))
        # Both apps were checked (Gatekeeper at least twice for each place) and nothing touched /Applications.
        self.assertGreaterEqual(len([line for line in log if line.startswith('spctl --assess --type execute -vv')]), 4)
        self.assertFalse(any('/Applications' in line for line in log))
        # The result: the two apps replaced, the other file kept, no staging leftovers.
        self.assertFalse((self.test_dir / 'MeedyaMuxer.app' / 'OLD').exists())
        self.assertFalse((self.test_dir / 'MeedyaMuxerPlus.app' / 'OLD').exists())
        # The previous apps were moved, never deleted: both are in build101/ with their contents.
        self.assertTrue((self.test_dir / 'build101' / 'MeedyaMuxer.app' / 'OLD').exists())
        self.assertTrue((self.test_dir / 'build101' / 'MeedyaMuxerPlus.app' / 'OLD').exists())
        self.assertFalse((self.test_dir / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'ffmpeg-fdk').exists())
        self.assertTrue((self.test_dir / 'MeedyaMuxerPlus.app' / 'Contents' / 'MacOS' / 'ffmpeg-fdk').exists())
        self.assertTrue((self.test_dir / 'MeedyaMuxerPlus.app' / 'Contents' / 'MacOS' / 'ffprobe-fdk').exists())
        self.assertEqual((self.test_dir / 'keep-me.txt').read_text(), 'keep')
        self.assertEqual(sorted(path.name for path in self.test_dir.iterdir()),
                         ['MeedyaMuxer.app', 'MeedyaMuxerPlus.app', 'build101', 'keep-me.txt'])
        # The scratch folder is gone, and the report says what happened.
        self.assertEqual([path for path in self.folder.glob('MWBMPartners-TestBuild.*')], [])
        self.assertIn('9.9.9 build 99', result.stdout)
        self.assertIn('Nothing was published', result.stdout)

    # Scenario: an archive folder for that build number already exists, so the new archive gets a number added and nothing is overwritten.
    def test_an_existing_archive_folder_is_never_overwritten(self):
        self.old_results()
        (self.test_dir / 'build101').mkdir()
        (self.test_dir / 'build101' / 'EARLIER').write_text('earlier')
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.test_dir / 'build101' / 'EARLIER').read_text(), 'earlier')
        self.assertFalse((self.test_dir / 'build101' / 'MeedyaMuxer.app').exists())
        self.assertTrue((self.test_dir / 'build101-2' / 'MeedyaMuxer.app' / 'OLD').exists())
        self.assertTrue((self.test_dir / 'build101-2' / 'MeedyaMuxerPlus.app' / 'OLD').exists())

    # Scenario: the script never deletes the previous apps (a source pin).
    def test_the_script_does_not_remove_the_previous_apps(self):
        self.assertNotIn('rm -rf -- "$test_dir/MeedyaMuxer', SOURCE)

    # Scenario (#566): a leftover staged folder from an earlier stopped run is removed, so no old file survives into the new app.
    def test_a_stale_staged_folder_is_removed_before_copying(self):
        self.old_results()
        stale = self.test_dir / '.MeedyaMuxer.app.new'
        stale.mkdir()
        (stale / 'STALE').write_text('old')
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.test_dir / 'MeedyaMuxer.app' / 'STALE').exists())
        self.assertFalse(stale.exists())

    # Scenario (#566): the analysis helper folder is passed to the build and both apps are checked for the helper program.
    def test_the_analysis_helper_is_passed_on_and_checked_in_both_apps(self):
        result = self.run_script(MEEDYA_ANALYSIS_HELPER_BUILD='/helper dir/meedya-analysis-block')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        build = next(line for line in self.commands() if line.startswith('BuildApp'))
        self.assertIn('HELPER=/helper dir/meedya-analysis-block', build)
        # Without the variable the build says plainly that it has no helper, and the build is not given one.
        self.log.unlink()
        shutil.rmtree(self.repo / 'build')
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('no analysis-summary helper', result.stdout)
        self.assertIn('HELPER=unset', next(line for line in self.commands() if line.startswith('BuildApp')))

    # Scenario (#566): a helper was named but an app does not contain it. The run stops with a plain message.
    def test_a_missing_helper_in_an_app_stops_the_run(self):
        self.old_results()
        result = self.run_script(MEEDYA_ANALYSIS_HELPER_BUILD='/h/meedya-analysis-block', SHIM_HELPER='no')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('meedya-analysis-block', result.stderr)
        self.assertTrue((self.test_dir / 'MeedyaMuxer.app' / 'OLD').exists())

    # Scenario: the profile is missing. The script stops before building, with the exact advice, and shows nothing Apple said.
    def test_a_missing_profile_stops_before_building_with_the_exact_message(self):
        # Run with no profile.
        result = self.run_script(SHIM_PROFILE='no')
        # It fails and says what the owner should run.
        self.assertEqual(result.returncode, 1)
        self.assertIn('xcrun notarytool store-credentials MWBMPartners-Notary --apple-id <your Apple ID> --team-id Y5XK559SV9',
                      result.stderr)
        self.assertIn('Please run this yourself', result.stderr)
        # No password is mentioned beyond who types it, and Apple's own text is hidden.
        self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
        # Only the profile check ran: no build, no signing.
        self.assertEqual(self.commands(), ['xcrun notarytool history --keychain-profile MWBMPartners-Notary'])

    # Scenario: any other failure of the profile check also stops, and does not claim the profile is missing.
    def test_another_profile_check_failure_stops_without_the_missing_profile_advice(self):
        # Run with an offline stand-in.
        result = self.run_script(SHIM_PROFILE='offline')
        self.assertEqual(result.returncode, 1)
        self.assertIn('for a reason other than a missing profile', result.stderr)
        self.assertNotIn('store-credentials', result.stderr)
        self.assertNotIn('SECRET-LOOKING-ERROR-TEXT', result.stdout + result.stderr)
        self.assertEqual(len(self.commands()), 1)

    # Scenario: each fault must stop the run and leave the apps already in build/test/ exactly as they were.
    def test_every_failure_leaves_the_existing_results_untouched(self):
        # Each case is a name and the stand-in settings that cause it, with the text the error must contain.
        cases = (('apple refuses', {'SHIM_STATUS': 'Invalid'}, 'did not accept'),
                 ('plus lacks the fdk encoder', {'SHIM_PLUS_FDK': 'no'}, 'ffmpeg-fdk is missing'),
                 ('plus lacks ffprobe-fdk', {'SHIM_PLUS_PROBE': 'no'}, 'ffprobe-fdk is missing'),
                 ('normal app has the fdk encoder', {'SHIM_NORMAL_FDK': 'yes'}, 'must never be in it'),
                 ('normal app has ffprobe-fdk', {'SHIM_NORMAL_FDK': 'yes', 'SHIM_NORMAL_FDK_NAME': 'ffprobe-fdk'}, 'must never be in it'),
                 ('plus copy is stale', {'SHIM_PLUS_STALE': 'yes'}, 'older than this build'),
                 ('no dmg', {'SHIM_DMG': 'no'}, 'no DMG'),
                 ('build fails', {'SHIM_BUILD': 'fail'}, ''))
        # Run each case in turn.
        for name, settings, message in cases:
            # Report each case separately.
            with self.subTest(case=name):
                # Fresh state for each case.
                shutil.rmtree(self.repo / 'build', True)
                self.log.unlink(missing_ok=True)
                self.old_results()
                # Run it.
                result = self.run_script(**settings)
                # It fails with the expected words, and the old results are untouched.
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(message.lower(), (result.stdout + result.stderr).lower())
                self.assertTrue((self.test_dir / 'MeedyaMuxer.app' / 'OLD').exists())
                self.assertTrue((self.test_dir / 'MeedyaMuxerPlus.app' / 'OLD').exists())
                self.assertEqual(sorted(path.name for path in self.test_dir.iterdir()),
                                 ['MeedyaMuxer.app', 'MeedyaMuxerPlus.app', 'keep-me.txt'])

    # Scenario: a checkout with uncommitted changes is refused before anything runs.
    def test_a_dirty_checkout_is_refused(self):
        # Add an untracked file.
        (self.repo / 'new-file.txt').write_text('x')
        # Run.
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn('not clean', result.stderr)
        self.assertEqual(self.commands(), [])

    # Scenario: an unknown option is a usage error.
    def test_an_unknown_option_is_a_usage_error(self):
        # Run with a made-up option.
        result = self.run_script('--publish')
        self.assertEqual(result.returncode, 2)
        self.assertIn('Usage', result.stderr)

    # Scenario: source-level promises that the stand-in run cannot show. Failure means the script could publish, or could read
    # a password, or could touch /Applications.
    def test_the_script_never_publishes_uploads_tags_merges_or_reads_a_password(self):
        # Only the lines that are code (not comments) are looked at.
        code = '\n'.join(line for line in SOURCE.splitlines() if not line.lstrip().startswith('#'))
        # No publishing, upload, tag, merge or push commands.
        for word in ('gh release', 'gh pr', 'git push', 'git tag', 'git merge', 'publish_release', 'curl', 'gh api'):
            self.assertNotIn(word, code)
        # No password handling: no read of input, no password option.
        for word in ('--password', 'read -s', 'read -r pass', 'keychain-profile "$password'):
            self.assertNotIn(word, code)
        # /Applications appears only in the refusal.
        self.assertEqual(code.count('/Applications'), 2)  # the refusal's pattern and its message
        # The profile is tested before the build, and the build before signing, signing before notarising.
        self.assertLess(code.index('notarytool history'), code.index('BuildApp.command'))
        self.assertLess(code.index('BuildApp.command'), code.index('--entitlements'))
        self.assertLess(code.index('--entitlements'), code.index('notarize_release.zsh'))
        # The mount is read-only.
        self.assertIn('attach -readonly', code)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    unittest.main()
