# The release channels (D-175, D-176): tools/publish_release.zsh run on a stand-in Git repository, with no network.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Each test builds a tiny stand-in repository with a local bare 'origin', a fake DMG, its .sha256 file and a build
record, and a stand-in `gh` program that only writes down what it was asked. Nothing touches GitHub, Apple or any
credential. `stapler validate` is skipped with the test switch MEEDYA_PUBLISH_TEST_SKIP_APPLE (allowed only with a
stand-in gh or a dry run)."""
# hashlib computes the SHA-256 the stand-in checksum file must contain.
import hashlib
# os provides the environment dictionary and os.devnull.
import os
# Path builds file paths.
from pathlib import Path
# shutil.rmtree removes each test's scratch folder.
import shutil
# subprocess runs git and the release script.
import subprocess
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest

# The repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
# The release script under test.
SCRIPT = ROOT / 'tools' / 'publish_release.zsh'
# The notarisation status text the script accepts as "notarised" (the build record must contain exactly this wording).
OK = 'Accepted, stapled and checked by Gatekeeper'
# The stand-in DMG file name, in the A17 pattern <App>-<version>-build<N>-macOS-<arch>.dmg.
DMG = 'MeedyaMuxer-0.23.0-build71-macOS-arm64.dmg'
# The text of the stand-in `gh` (GitHub command line) program, written to a file in setUp. It is a zsh script, so no
# comments are placed inside the string. It logs every call to the file named by FAKE_GH_LOG. "release view" exits 0
# (the release exists) only when FAKE_GH_EXISTS is set, else 1. "release create" always succeeds. "release download"
# finds the -D (folder) and -p (file name) arguments, copies the file named by FAKE_GH_ASSET there, and appends a stray
# line to the copy when FAKE_GH_CORRUPT is set, to imitate a damaged upload. Any other call fails with exit 1.
FAKE_GH = '''#!/bin/zsh
print -r -- "$*" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "release view") [[ -n "${FAKE_GH_EXISTS:-}" ]] && exit 0; exit 1 ;;
  "release create") exit 0 ;;
  "release download")
     dest=""; name=""
     while (( $# )); do case "$1" in -D) dest=$2; shift 2 ;; -p) name=$2; shift 2 ;; *) shift ;; esac; done
     cp "$FAKE_GH_ASSET" "$dest/$name"; [[ -z "${FAKE_GH_CORRUPT:-}" ]] || print x >> "$dest/$name"; exit 0 ;;
esac
exit 1
'''


# Protects the release rules (D-175, D-176): the channel (full release on main, pre-release on the other branches), the
# tag, the files published (the DMG and its checksum only, A17) and every refusal (not notarised, dirty tree, unpushed
# commit, wrong version, bad checksum, existing tag). Nothing leaves the machine: git uses a local bare "origin" and `gh`
# is a stand-in program.
class PublishTests(unittest.TestCase):
    # Builds, for each test: a bare "origin" repository and a clone with one pushed commit that holds the version
    # (build 71, version 0.23.0), a stand-in DMG with a matching checksum file, a notarisation record, release notes
    # naming the commit, a stand-in gh, and an environment that points the script at all of it.
    def setUp(self):
        # Scratch folder; resolve() removes symlinks so paths compare equal.
        self.tmp = Path(tempfile.mkdtemp(prefix='publish-test-')).resolve()
        # Remove it after the test (True = ignore errors).
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # Three folders: the bare origin, the working clone and the output folder holding release files.
        bare, self.repo, self.out = self.tmp / 'origin.git', self.tmp / 'repo', self.tmp / 'out'
        # Create the output folder.
        self.out.mkdir()
        # A bare repository (no working files) whose first branch is main, like a GitHub remote.
        self.git(self.tmp, 'init', '-q', '--bare', '-b', 'main', str(bare))
        # Clone it to make the working repository.
        self.git(self.tmp, 'clone', '-q', str(bare), str(self.repo))
        # A committer identity (a reserved .invalid address) and no signing, so commits work with no global config.
        for key, value in (('user.name', 'T'), ('user.email', 't@example.invalid'), ('commit.gpgsign', 'false')):
            # Set it in this repository only.
            self.git(self.repo, 'config', key, value)
        # A file shaped like the lines of BuildApp.command that hold the build number and version the script reads (the real form).
        (self.repo / 'BuildApp.command').write_text(
            'app_build=71\n'
            'app_version=0.23.0\n')
        # Stage everything.
        self.git(self.repo, 'add', '.')
        # Make the one commit.
        self.git(self.repo, 'commit', '-q', '-m', 'one')
        # Publish it to the stand-in origin so "the commit is pushed" holds.
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        # The full commit id, used for --commit and for the notes.
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        # The stand-in DMG path.
        self.dmg = self.out / DMG
        # Its content is arbitrary bytes; only the checksum must match.
        self.dmg.write_bytes(b'stand-in disk image')
        # The correct SHA-256 of those bytes, kept so a test can look for it in output.
        self.digest = hashlib.sha256(b'stand-in disk image').hexdigest()
        # The checksum file in the "hash, two spaces, file name" format that shasum -c reads.
        (self.out / (DMG + '.sha256')).write_text(f'{self.digest}  {DMG}\n')
        # The build machine's notarisation record (never published, A17.2).
        self.record = self.out / 'MeedyaMuxer-macOS-arm64-notarisation.txt'
        # Fill it with passing statuses.
        self.write_record()
        # The release notes; the script requires them to name the source commit (first 7 characters).
        self.notes = self.out / 'notes.md'
        # Write notes that do.
        self.notes.write_text(f'What is new: nothing. Source commit {self.sha[:7]}.\n')
        # Where the stand-in gh program is placed.
        gh = self.tmp / 'gh'
        # Write its zsh text.
        gh.write_text(FAKE_GH)
        # 0o755 makes it executable.
        gh.chmod(0o755)
        # The file the stand-in gh appends its arguments to.
        self.log = self.tmp / 'gh.log'
        # The script's environment: scratch HOME and TMPDIR, the stand-in gh, the switch that skips Apple's stapler check,
        # the stand-in's settings, and no global git configuration (os.devnull) so the machine's settings cannot interfere.
        self.env = dict(os.environ, HOME=str(self.tmp), TMPDIR=str(self.tmp), MEEDYA_PUBLISH_GH=str(gh),
                        MEEDYA_PUBLISH_TEST_SKIP_APPLE='1', FAKE_GH_LOG=str(self.log), FAKE_GH_ASSET=str(self.dmg),
                        GIT_CONFIG_GLOBAL=os.devnull)

    # Runs git in the folder `where` with the arguments and returns its output without the trailing newline. A git
    # failure raises (check=True), so a broken set-up fails loudly.
    def git(self, where, *args):
        # -C runs git as if started in `where`.
        return subprocess.run(['/usr/bin/git', '-C', str(where), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    # Writes the notarisation record with one status line for the app and one for the DMG (default: both good).
    def write_record(self, app=OK, dmg=OK):
        # The layout the script reads: a title line, the app status, then the DMG name and its status.
        self.record.write_text(f'MeedyaMuxer 0.23.0 build 71\nNotarisation status: {app}\n\nDMG: {DMG}\n'
                               f'DMG notarisation status: {dmg}\n')

    # Creates a branch called `name` on the stand-in origin at the test commit (without checking it out locally).
    def branch(self, name):
        # Push the commit id to refs/heads/<name>, which creates that remote branch.
        self.git(self.repo, 'push', '-q', 'origin', f'{self.sha}:refs/heads/{name}')

    # Runs the release script with the standard arguments plus `extra`. dry adds --dry-run (default); checks adds
    # --checks-passed (the declaration that tests passed); env replaces the environment. Returns (exit code, all output).
    def run_it(self, *extra, dry=True, checks=True, env=None):
        # The required arguments: the DMG, the notes, the commit and the repository.
        args = ['/bin/zsh', str(SCRIPT), '--dmg', str(self.dmg), '--notes', str(self.notes), '--commit', self.sha,
                '--repo', str(self.repo)]
        # The owner's declaration that checks passed.
        if checks:
            # Add the flag.
            args.append('--checks-passed')
        # A dry run prints what it would do and publishes nothing.
        if dry:
            # Add the flag.
            args.append('--dry-run')
        # Run it, taking both output streams as text; `env or self.env` uses the default when none is given.
        done = subprocess.run(args + list(extra), capture_output=True, text=True, env=env or self.env)
        # Exit code and the combined output for the test to examine.
        return done.returncode, done.stdout + done.stderr

    # Scenario: a dry run from main. A failure means main stops being a full "latest" release, the tag is wrong, extra files
    # (the notarisation record or a ZIP) would be published (A17.2), or a dry run really creates a release.
    def test_main_is_a_full_latest_release_with_only_the_dmg_and_checksum(self):
        # Run the dry run with default arguments.
        code, out = self.run_it()
        # Exit 0 means accepted; the output is the message if not.
        self.assertEqual(code, 0, out)
        # The channel is named main.
        self.assertIn('Channel: main', out)
        # The tag is v<version>-build<N> (A18: version and build number together).
        self.assertIn('v0.23.0-build71', out)
        # A full release is marked latest.
        self.assertIn('--latest', out)
        # And is not a pre-release.
        self.assertNotIn('--prerelease', out)
        # The DMG is among the files.
        self.assertIn(DMG, out)
        # So is its checksum file.
        self.assertIn(DMG + '.sha256', out)
        # In the printed command (the text after 'Command:'), the notarisation record must not be attached.
        self.assertNotIn('notarisation.txt', out.split('Command:')[1])
        # No ZIP of the app.
        self.assertNotIn('.zip', out)
        # The output says it was a dry run.
        self.assertIn('DRY RUN', out)
        # The stand-in gh must not have been asked to create a release (the log may not exist at all).
        self.assertFalse(self.log.exists() and 'release create' in self.log.read_text())

    # Scenario: alpha, beta and release-candidate branches. A failure means a channel branch becomes a full release or
    # gets the wrong tag suffix (D-175, D-176).
    def test_each_channel_branch_is_a_prerelease_with_its_own_tag(self):
        # Branch name and the tag it must produce: -alpha, -beta, -rc.
        for name, tag in (('alpha', 'v0.23.0-build71-alpha'), ('beta', 'v0.23.0-build71-beta'),
                          ('release-candidate', 'v0.23.0-build71-rc')):
            # Create the branch on the origin at the test commit.
            self.branch(name)
            # Dry run naming the branch.
            code, out = self.run_it('--branch', name)
            # Accepted.
            self.assertEqual(code, 0, out)
            # A pre-release...
            self.assertIn('--prerelease', out)
            # ...never "latest".
            self.assertNotIn('--latest', out)
            # The tag line; the trailing space stops 'alpha' matching a longer tag.
            self.assertIn(f'Tag: {tag} ', out)

    # Scenario: a feature branch. A failure means working branches could be published as a full release or get a channel suffix.
    def test_any_other_working_branch_is_a_prerelease_with_the_plain_tag(self):
        # Create feature/x on the origin.
        self.branch('feature/x')
        # Dry run naming it.
        code, out = self.run_it('--branch', 'feature/x')
        # Accepted.
        self.assertEqual(code, 0, out)
        # A pre-release.
        self.assertIn('--prerelease', out)
        # No channel suffix on the tag.
        self.assertIn('Tag: v0.23.0-build71 ', out)

    # Scenario: switch the local checkout to alpha and give no --branch. A failure means the script ignores the
    # checked-out branch when HEAD is the commit being published.
    def test_the_checked_out_branch_decides_when_head_is_the_commit(self):
        # Create and switch to a local alpha branch (-b makes it).
        self.git(self.repo, 'checkout', '-q', '-b', 'alpha')
        # Push it so origin also has alpha at this commit.
        self.git(self.repo, 'push', '-q', 'origin', 'alpha')
        # Dry run without --branch.
        code, out = self.run_it()
        # Accepted.
        self.assertEqual(code, 0, out)
        # The channel is taken from the checked-out branch.
        self.assertIn('Channel: alpha', out)

    # Scenario: main and alpha both point at the commit and HEAD is detached (on no branch). A failure means the script
    # guesses the channel, which could publish a pre-release build as a full release.
    def test_two_branches_at_the_commit_means_ask_never_guess_a_full_release(self):
        # alpha now exists on the origin beside main.
        self.branch('alpha')
        # Detach HEAD so no checked-out branch can decide.
        self.git(self.repo, 'checkout', '-q', '--detach')
        # Dry run without --branch.
        code, out = self.run_it()
        # Refused with exit code 1.
        self.assertEqual(code, 1)
        # The message asks for an explicit --branch.
        self.assertIn('give --branch', out)

    # Scenario: the record says the app, then the DMG, is NOT NOTARISED, then is missing. A failure means an
    # un-notarised build could be published (A16/A17).
    def test_not_notarised_records_are_refused(self):
        # The app is not notarised.
        self.write_record(app='NOT NOTARISED (profile not found)')
        # [0] is the exit code; 1 means refused.
        self.assertEqual(self.run_it()[0], 1)
        # Now the app is fine but the DMG is not.
        self.write_record(dmg='NOT NOTARISED')
        # Run again.
        code, out = self.run_it()
        # Refused.
        self.assertEqual(code, 1)
        # The message names the DMG check.
        self.assertIn('DMG is notarised', out)
        # Remove the record entirely.
        self.record.unlink()
        # A missing record is also a refusal.
        self.assertEqual(self.run_it()[0], 1)

    # Scenario: an untracked file in the repository, then a local commit that was never pushed. A failure means a build
    # from changes nobody can see on origin could be published.
    def test_a_dirty_tree_and_an_unpushed_commit_are_refused(self):
        # An untracked file makes the tree "dirty".
        (self.repo / 'new.txt').write_text('x')
        # Run.
        code, out = self.run_it()
        # Refused for uncommitted changes (comparing a tuple gives one clearer failure message).
        self.assertEqual((code, 'uncommitted' in out), (1, True))
        # Clean the tree again.
        (self.repo / 'new.txt').unlink()
        # Append a comment line to BuildApp.command so there is something to commit.
        (self.repo / 'BuildApp.command').write_text((self.repo / 'BuildApp.command').read_text() + '# more\n')
        # Commit locally without pushing (-a stages tracked changes, -m the message).
        self.git(self.repo, 'commit', '-q', '-am', 'two')
        # The new commit is the one to publish.
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        # Notes must name the new commit or the script would refuse for that reason instead.
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        # Run.
        code, out = self.run_it()
        # Refused because the commit is not on origin.
        self.assertEqual((code, 'not on origin' in out), (1, True))

    # Scenario: the checksum file holds all zeros. A failure means a damaged or swapped DMG would be published.
    def test_a_checksum_that_does_not_match_the_dmg_is_refused(self):
        # 64 zero digits is a valid-looking but wrong SHA-256.
        (self.out / (DMG + '.sha256')).write_text('0' * 64 + f'  {DMG}\n')
        # Run.
        code, out = self.run_it()
        # Refused with the mismatch message.
        self.assertEqual((code, 'does not match' in out), (1, True))

    # Scenario: no --checks-passed flag, then notes that do not name the commit. A failure means a build could be
    # published without the owner's declaration or with notes for another build.
    def test_checks_must_be_declared_and_notes_must_name_the_commit(self):
        # checks=False leaves the flag out; refused.
        self.assertEqual(self.run_it(checks=False)[0], 1)
        # Notes with no commit id.
        self.notes.write_text('No commit named here.\n')
        # Refused.
        self.assertEqual(self.run_it()[0], 1)

    # Scenario: the commit says build 72 but the stand-in DMG file name says build 71. A failure means a DMG could be
    # published for a different build than the source (A18: one build number everywhere).
    def test_the_version_must_match_the_commit(self):
        # Change the build number in the committed file to 72.
        (self.repo / 'BuildApp.command').write_text(
            'app_build=72\napp_version=0.23.0\n')
        # Commit it.
        self.git(self.repo, 'commit', '-q', '-am', 'bump')
        # And push, so only the version, not the push state, is at fault.
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        # The new commit is the one to publish.
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        # Notes name it.
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        # Run.
        code, out = self.run_it()
        # Refused because the file name's build 71 is not the commit's build.
        self.assertEqual((code, 'not build 71' in out), (1, True))

    # Scenario: an older commit whose BuildApp.command wrote the numbers as literal Info.plist text. A failure means the
    # fallback for older commits was lost.
    def test_the_old_literal_plist_form_is_still_accepted(self):
        # Replace the committed file with the old form for build 71 / 0.23.0.
        (self.repo / 'BuildApp.command').write_text(
            '<key>CFBundleVersion</key><string>71</string>\n<key>CFBundleShortVersionString</key><string>0.23.0</string>\n')
        # Commit and push it.
        self.git(self.repo, 'commit', '-q', '-am', 'old form')
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        # The new commit is the one to publish; the notes name it.
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        # Accepted.
        code, out = self.run_it()
        self.assertEqual(code, 0, out)

    # Scenario: the check is run against the REAL BuildApp.command of this repository (its current build and version).
    # A failure means the script no longer understands how BuildApp.command records the numbers, so it would refuse the
    # next real release.
    def test_the_real_build_script_passes_the_version_check(self):
        # Read the real numbers from the real file.
        real = (ROOT / 'BuildApp.command').read_text()
        import re
        build = re.search(r'^app_build=(\d+)\s*$', real, re.M).group(1)
        version = re.search(r'^app_version=([0-9.]+)\s*$', real, re.M).group(1)
        # Commit the real file in the stand-in repository and push it.
        (self.repo / 'BuildApp.command').write_text(real)
        self.git(self.repo, 'commit', '-q', '-am', 'real script')
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        # Make the DMG, checksum and record carry those numbers.
        name = f'MeedyaMuxer-{version}-build{build}-macOS-arm64.dmg'
        new_dmg = self.out / name
        self.dmg.rename(new_dmg)
        (self.out / (DMG + '.sha256')).unlink()
        (self.out / (name + '.sha256')).write_text(f'{self.digest}  {name}\n')
        self.record.write_text(f'MeedyaMuxer {version} build {build}\nNotarisation status: {OK}\n\nDMG: {name}\n'
                               f'DMG notarisation status: {OK}\n')
        self.dmg = new_dmg
        self.env['FAKE_GH_ASSET'] = str(new_dmg)
        # Accepted, naming this build's tag.
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn(f'v{version}-build{build}', out)

    # Scenario: the tag already exists locally, then a release of that name already exists on GitHub (stand-in). A
    # failure means a published release could be overwritten.
    def test_an_existing_tag_or_release_is_refused(self):
        # Create the tag the script would use.
        self.git(self.repo, 'tag', 'v0.23.0-build71')
        # Refused.
        self.assertEqual(self.run_it()[0], 1)
        # Delete the tag again.
        self.git(self.repo, 'tag', '-d', 'v0.23.0-build71')
        # Tell the stand-in gh that the release exists.
        code, out = self.run_it(env=dict(self.env, FAKE_GH_EXISTS='1'))
        # Refused with "already exists".
        self.assertEqual((code, 'already exists' in out), (1, True))

    # Scenario: a real (not dry) run with the test switch set but the stand-in gh setting removed. A failure means the
    # switch that skips Apple's check could be used to publish with the real gh.
    def test_the_apple_test_switch_is_refused_for_a_real_run_with_the_real_gh(self):
        # Copy the environment without MEEDYA_PUBLISH_GH (dict comprehension).
        env = {key: value for key, value in self.env.items() if key != 'MEEDYA_PUBLISH_GH'}
        # Real run (dry=False) with that environment.
        code, out = self.run_it(dry=False, env=env)
        # Refused, saying the switch is for tests only.
        self.assertEqual((code, 'tests only' in out), (1, True))

    # Scenario: a real run against the stand-in gh. A failure means the script does not create the release, or does not
    # download the uploaded file back and compare it with the local checksum.
    def test_a_real_run_with_the_stand_in_creates_then_downloads_back_and_compares(self):
        # Real run (dry=False).
        code, out = self.run_it(dry=False)
        # Accepted.
        self.assertEqual(code, 0, out)
        # What the stand-in was asked to do.
        log = self.log.read_text()
        # It was asked to create the release with the right tag.
        self.assertIn('release create v0.23.0-build71', log)
        # And to download it back.
        self.assertIn('release download v0.23.0-build71', log)
        # The script reports that the downloaded copy matches the checksum.
        self.assertIn('matches SHA-256', out)

    # Scenario: the stand-in returns a corrupted download. A failure means a bad upload would be reported as fine.
    def test_a_downloaded_copy_that_differs_fails(self):
        # FAKE_GH_CORRUPT makes the stand-in append a stray line to the downloaded file.
        code, out = self.run_it(dry=False, env=dict(self.env, FAKE_GH_CORRUPT='1'))
        # Refused, and the message says the downloaded file is not the expected digest.
        self.assertEqual((code, 'not ' + self.digest in out), (1, True))

    # Scenario: scan the script's own text for credential-reading words. A failure means the script has started to
    # read tokens or the keychain, against the machine rule that credentials are never read by scripts.
    def test_the_script_never_mentions_credentials_to_read(self):
        # The script as text.
        source = SCRIPT.read_text()
        # Names of token variables, keychain lookups and gh's own credential files and commands.
        for word in ('GH_TOKEN', 'GITHUB_TOKEN', 'security find', 'hosts.yml', 'auth token'):
            # None may appear.
            self.assertNotIn(word, source)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    unittest.main()
