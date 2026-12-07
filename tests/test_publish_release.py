# The release channels (D-175, D-176): tools/publish_release.zsh run on a stand-in Git repository, with no network.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Each test builds a tiny stand-in repository with a local bare 'origin', a fake DMG, its .sha256 file and a build
record, and a stand-in `gh` program that only writes down what it was asked. Nothing touches GitHub, Apple or any
credential. `stapler validate` is skipped with the test switch MEEDYA_PUBLISH_TEST_SKIP_APPLE (allowed only with a
stand-in gh or a dry run)."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools' / 'publish_release.zsh'
OK = 'Accepted, stapled and checked by Gatekeeper'
DMG = 'MeedyaMuxer-0.23.0-build71-macOS-arm64.dmg'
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


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='publish-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bare, self.repo, self.out = self.tmp / 'origin.git', self.tmp / 'repo', self.tmp / 'out'
        self.out.mkdir()
        self.git(self.tmp, 'init', '-q', '--bare', '-b', 'main', str(bare))
        self.git(self.tmp, 'clone', '-q', str(bare), str(self.repo))
        for key, value in (('user.name', 'T'), ('user.email', 't@example.invalid'), ('commit.gpgsign', 'false')):
            self.git(self.repo, 'config', key, value)
        (self.repo / 'BuildApp.command').write_text(
            '<key>CFBundleVersion</key><string>71</string>\n'
            '<key>CFBundleShortVersionString</key><string>0.23.0</string>\n')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-q', '-m', 'one')
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        self.dmg = self.out / DMG
        self.dmg.write_bytes(b'stand-in disk image')
        self.digest = hashlib.sha256(b'stand-in disk image').hexdigest()
        (self.out / (DMG + '.sha256')).write_text(f'{self.digest}  {DMG}\n')
        self.record = self.out / 'MeedyaMuxer-macOS-arm64-notarisation.txt'
        self.write_record()
        self.notes = self.out / 'notes.md'
        self.notes.write_text(f'What is new: nothing. Source commit {self.sha[:7]}.\n')
        gh = self.tmp / 'gh'
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.log = self.tmp / 'gh.log'
        self.env = dict(os.environ, HOME=str(self.tmp), TMPDIR=str(self.tmp), MEEDYA_PUBLISH_GH=str(gh),
                        MEEDYA_PUBLISH_TEST_SKIP_APPLE='1', FAKE_GH_LOG=str(self.log), FAKE_GH_ASSET=str(self.dmg),
                        GIT_CONFIG_GLOBAL=os.devnull)

    def git(self, where, *args):
        return subprocess.run(['/usr/bin/git', '-C', str(where), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def write_record(self, app=OK, dmg=OK):
        self.record.write_text(f'MeedyaMuxer 0.23.0 build 71\nNotarisation status: {app}\n\nDMG: {DMG}\n'
                               f'DMG notarisation status: {dmg}\n')

    def branch(self, name):
        self.git(self.repo, 'push', '-q', 'origin', f'{self.sha}:refs/heads/{name}')

    def run_it(self, *extra, dry=True, checks=True, env=None):
        args = ['/bin/zsh', str(SCRIPT), '--dmg', str(self.dmg), '--notes', str(self.notes), '--commit', self.sha,
                '--repo', str(self.repo)]
        if checks:
            args.append('--checks-passed')
        if dry:
            args.append('--dry-run')
        done = subprocess.run(args + list(extra), capture_output=True, text=True, env=env or self.env)
        return done.returncode, done.stdout + done.stderr

    def test_main_is_a_full_latest_release_with_only_the_dmg_and_checksum(self):
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn('Channel: main', out)
        self.assertIn('v0.23.0-build71', out)
        self.assertIn('--latest', out)
        self.assertNotIn('--prerelease', out)
        self.assertIn(DMG, out)
        self.assertIn(DMG + '.sha256', out)
        self.assertNotIn('notarisation.txt', out.split('Command:')[1])
        self.assertNotIn('.zip', out)
        self.assertIn('DRY RUN', out)
        self.assertFalse(self.log.exists() and 'release create' in self.log.read_text())

    def test_each_channel_branch_is_a_prerelease_with_its_own_tag(self):
        for name, tag in (('alpha', 'v0.23.0-build71-alpha'), ('beta', 'v0.23.0-build71-beta'),
                          ('release-candidate', 'v0.23.0-build71-rc')):
            self.branch(name)
            code, out = self.run_it('--branch', name)
            self.assertEqual(code, 0, out)
            self.assertIn('--prerelease', out)
            self.assertNotIn('--latest', out)
            self.assertIn(f'Tag: {tag} ', out)

    def test_any_other_working_branch_is_a_prerelease_with_the_plain_tag(self):
        self.branch('feature/x')
        code, out = self.run_it('--branch', 'feature/x')
        self.assertEqual(code, 0, out)
        self.assertIn('--prerelease', out)
        self.assertIn('Tag: v0.23.0-build71 ', out)

    def test_the_checked_out_branch_decides_when_head_is_the_commit(self):
        self.git(self.repo, 'checkout', '-q', '-b', 'alpha')
        self.git(self.repo, 'push', '-q', 'origin', 'alpha')
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn('Channel: alpha', out)

    def test_two_branches_at_the_commit_means_ask_never_guess_a_full_release(self):
        self.branch('alpha')
        self.git(self.repo, 'checkout', '-q', '--detach')
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn('give --branch', out)

    def test_not_notarised_records_are_refused(self):
        self.write_record(app='NOT NOTARISED (profile not found)')
        self.assertEqual(self.run_it()[0], 1)
        self.write_record(dmg='NOT NOTARISED')
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn('DMG is notarised', out)
        self.record.unlink()
        self.assertEqual(self.run_it()[0], 1)

    def test_a_dirty_tree_and_an_unpushed_commit_are_refused(self):
        (self.repo / 'new.txt').write_text('x')
        code, out = self.run_it()
        self.assertEqual((code, 'uncommitted' in out), (1, True))
        (self.repo / 'new.txt').unlink()
        (self.repo / 'BuildApp.command').write_text((self.repo / 'BuildApp.command').read_text() + '# more\n')
        self.git(self.repo, 'commit', '-q', '-am', 'two')
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        code, out = self.run_it()
        self.assertEqual((code, 'not on origin' in out), (1, True))

    def test_a_checksum_that_does_not_match_the_dmg_is_refused(self):
        (self.out / (DMG + '.sha256')).write_text('0' * 64 + f'  {DMG}\n')
        code, out = self.run_it()
        self.assertEqual((code, 'does not match' in out), (1, True))

    def test_checks_must_be_declared_and_notes_must_name_the_commit(self):
        self.assertEqual(self.run_it(checks=False)[0], 1)
        self.notes.write_text('No commit named here.\n')
        self.assertEqual(self.run_it()[0], 1)

    def test_the_version_must_match_the_commit(self):
        (self.repo / 'BuildApp.command').write_text(
            '<key>CFBundleVersion</key><string>72</string>\n<key>CFBundleShortVersionString</key><string>0.23.0</string>\n')
        self.git(self.repo, 'commit', '-q', '-am', 'bump')
        self.git(self.repo, 'push', '-q', 'origin', 'main')
        self.sha = self.git(self.repo, 'rev-parse', 'HEAD')
        self.notes.write_text(f'Source commit {self.sha[:7]}.\n')
        code, out = self.run_it()
        self.assertEqual((code, 'not build 71' in out), (1, True))

    def test_an_existing_tag_or_release_is_refused(self):
        self.git(self.repo, 'tag', 'v0.23.0-build71')
        self.assertEqual(self.run_it()[0], 1)
        self.git(self.repo, 'tag', '-d', 'v0.23.0-build71')
        code, out = self.run_it(env=dict(self.env, FAKE_GH_EXISTS='1'))
        self.assertEqual((code, 'already exists' in out), (1, True))

    def test_the_apple_test_switch_is_refused_for_a_real_run_with_the_real_gh(self):
        env = {key: value for key, value in self.env.items() if key != 'MEEDYA_PUBLISH_GH'}
        code, out = self.run_it(dry=False, env=env)
        self.assertEqual((code, 'tests only' in out), (1, True))

    def test_a_real_run_with_the_stand_in_creates_then_downloads_back_and_compares(self):
        code, out = self.run_it(dry=False)
        self.assertEqual(code, 0, out)
        log = self.log.read_text()
        self.assertIn('release create v0.23.0-build71', log)
        self.assertIn('release download v0.23.0-build71', log)
        self.assertIn('matches SHA-256', out)

    def test_a_downloaded_copy_that_differs_fails(self):
        code, out = self.run_it(dry=False, env=dict(self.env, FAKE_GH_CORRUPT='1'))
        self.assertEqual((code, 'not ' + self.digest in out), (1, True))

    def test_the_script_never_mentions_credentials_to_read(self):
        source = SCRIPT.read_text()
        for word in ('GH_TOKEN', 'GITHUB_TOKEN', 'security find', 'hosts.yml', 'auth token'):
            self.assertNotIn(word, source)


if __name__ == '__main__':
    unittest.main()
