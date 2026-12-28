# The Swift disc model (stage 6, task A): real engine listings decoded by Swift, the same words as the engine, jobs made by Swift run by the engine.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_model

Compiles src/apple/DiscModel.swift with src/apple/OutputName.swift, src/apple/SettingsStore.swift and tests/disc_model_check.swift (no window; the app is never
launched), builds our own tiny test discs (needs FFmpeg; the jobs also need MKVToolNix; images need hdiutil), runs the engine's disc
commands on them and lets the Swift program read the answers. No real disc, no decryption."""
import copy
import hashlib
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import disc_common
import disc_custom_path
import disc_save
from disc_fixtures import bluray_maker, clips, dvd_maker, protected_looking

ROOT = Path(__file__).resolve().parents[1]
HELPER = str(ROOT / 'src' / 'engine' / 'remux_helper.py')
APPLE = ROOT / 'src' / 'apple'
HAVE_FFMPEG = bool(clips.ffmpeg_available())
HAVE_JOBS = HAVE_FFMPEG and all(shutil.which(tool) for tool in ('mkvmerge', 'ffprobe', 'ffmpeg'))
HAVE_HDIUTIL = os.path.exists('/usr/bin/hdiutil')
SOURCE = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')


def helper(*arguments, timeout=300):
    """Run one engine command; return (exit status, every output line)."""
    done = subprocess.run(['/usr/bin/python3', '-B', HELPER, *arguments], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, timeout=timeout)
    return done.returncode, done.stdout.splitlines()


def answer(prefix, lines):
    """The JSON text after the last line that starts with the prefix."""
    return [line for line in lines if line.startswith(prefix)][-1][len(prefix):]


def attached():
    """Real paths of attached disc images."""
    raw = subprocess.run(['/usr/bin/hdiutil', 'info', '-plist'], stdout=subprocess.PIPE).stdout
    return [os.path.realpath(i.get('image-path', '')) for i in plistlib.loads(raw).get('images', [])]


def tree_hash(folder):
    """A fingerprint of every file name and byte under a folder (to prove a source was not changed)."""
    digest = hashlib.sha256()
    for base, _, names in sorted(os.walk(folder)):
        for name in sorted(names):
            path = os.path.join(base, name)
            digest.update(os.path.relpath(path, folder).encode())
            with open(path, 'rb') as handle:
                digest.update(handle.read())
    return digest.hexdigest()


def pick(listing, scene_id, angle=1):
    """A pick as the sheet would make it, with `expect` taken from the pool."""
    for group in listing['scenePool']['groups']:
        for scene in group['scenes']:
            if scene['id'] == scene_id:
                return {'id': scene_id, 'angle': angle, 'expect': scene['expect']}
    raise KeyError(scene_id)


@unittest.skipUnless(HAVE_FFMPEG, 'FFmpeg is needed to make the test discs')
class DiscModelTests(unittest.TestCase):
    """The Swift model on real engine output."""

    @classmethod
    def setUpClass(cls):
        """Make the discs and the Swift program once."""
        cls.base = tempfile.mkdtemp(prefix='discmodel-')
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, 'Film DVD'), 1, rich=True)
        cls.bd = bluray_maker.build_bluray(os.path.join(cls.base, 'Film BD'), 2)
        cls.iso = dvd_maker.make_iso(cls.dvd, os.path.join(cls.base, 'Film ISO.iso')) if HAVE_HDIUTIL else None
        cls.protected_dvd = protected_looking.copy_disc(cls.dvd, os.path.join(cls.base, 'Scrambled DVD'))
        protected_looking.mark_dvd_scrambled(cls.protected_dvd)
        cls.protected_bd = protected_looking.copy_disc(cls.bd, os.path.join(cls.base, 'Marked BD'))
        protected_looking.add_aacs_marker(cls.protected_bd)
        cls.files = {}
        for name, spec in (('dvd', {'type': 'folder', 'path': cls.dvd}), ('bd', {'type': 'folder', 'path': cls.bd}),
                           ('pdvd', {'type': 'folder', 'path': cls.protected_dvd}), ('pbd', {'type': 'folder', 'path': cls.protected_bd}),
                           ('iso', {'type': 'iso', 'path': cls.iso})):
            if name == 'iso' and not cls.iso:
                continue
            status, lines = helper('--list-disc', json.dumps(spec))
            assert status == 0, (name, lines[-3:])
            path = os.path.join(cls.base, name + '.json')
            Path(path).write_text(answer('MEEDYA_DISC=', lines), encoding='utf-8')
            cls.files[name] = path
        cls.listing = {name: json.loads(Path(path).read_text(encoding='utf-8')) for name, path in cls.files.items()}
        cls.program = os.path.join(cls.base, 'disc-model-check')
        built = subprocess.run(['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                                '-module-cache-path', os.path.join(cls.base, 'cache'), str(APPLE / 'DiscModel.swift'),
                                str(APPLE / 'OutputName.swift'), str(APPLE / 'SettingsStore.swift'), str(ROOT / 'tests' / 'disc_model_check.swift'), '-o', cls.program],
                               capture_output=True, text=True, timeout=900)
        assert built.returncode == 0, built.stderr[-3000:]

    @classmethod
    def tearDownClass(cls):
        """Remove only what this class made."""
        shutil.rmtree(cls.base, ignore_errors=True)

    def swift(self, *arguments):
        """Run the Swift program; return its output text."""
        done = subprocess.run([self.program, *arguments], capture_output=True, text=True, timeout=120)
        return done.returncode, done.stdout

    def test_swift_reads_the_real_listings(self):
        # Scenario: the Swift types decode real --list-disc output of the DVD, the image, the Blu-ray and the protected-looking copies.
        needed = ['dvd', 'bd', 'iso', 'pdvd', 'pbd']
        if not all(name in self.files for name in needed):
            self.skipTest('hdiutil is needed for the image listing')
        code, text = self.swift('contract', *[self.files[name] for name in needed])
        self.assertEqual((code, text.strip().splitlines()[-1]), (0, 'OK'), text)

    def test_the_fixed_cases_of_the_pure_rules_pass(self):
        # Scenario: classify, folder problems, names, outcome, order, clock and shares lines all give the fixed answers.
        code, text = self.swift('pure')
        self.assertEqual((code, text.strip().splitlines()[-1]), (0, 'OK'), text)

    def test_swift_words_match_the_engine_word_for_word(self):
        # Scenario: every sentence Swift repeats is the engine's own constant (with the same numbers put in).
        code, text = self.swift('texts')
        self.assertEqual(code, 0, text)
        swift = json.loads(text)
        self.assertEqual(swift['protected'], disc_common.PROTECTED_TEXT)
        self.assertEqual(swift['inside'], disc_save.INSIDE_TEXT)
        self.assertEqual(swift['empty'], disc_custom_path.EMPTY_TEXT)
        self.assertEqual(swift['tooMany'], disc_custom_path.TOO_MANY_TEXT)
        self.assertEqual(swift['missing'], disc_custom_path.MISSING_TEXT % 7)
        self.assertEqual(swift['angle'], disc_custom_path.ANGLE_TEXT % (7, 3, 5))
        self.assertEqual(swift['repeated'], disc_custom_path.REPEAT_TEXT % 7)
        self.assertEqual(swift['otherSet'], disc_custom_path.OTHER_SET_TEXT % (7, 2))
        self.assertEqual(swift['tracks'], disc_custom_path.TRACKS_TEXT % 7)

    def test_the_swift_sentences_are_the_ones_in_the_swift_source(self):
        # Scenario: the source text itself holds each engine sentence, so a change on either side fails here.
        source = (APPLE / 'DiscModel.swift').read_text(encoding='utf-8')
        for text in (disc_common.PROTECTED_TEXT, disc_save.INSIDE_TEXT, disc_custom_path.EMPTY_TEXT, disc_custom_path.TOO_MANY_TEXT):
            self.assertIn(text, source)
        for text in (disc_custom_path.MISSING_TEXT, disc_custom_path.ANGLE_TEXT, disc_custom_path.REPEAT_TEXT,
                     disc_custom_path.OTHER_SET_TEXT, disc_custom_path.TRACKS_TEXT):
            self.assertIn(re.sub(r'%d', r'\\(', text).split('\\(')[0], source)

    def swift_problems(self, listing_name, version, picks):
        """The Swift local problems for some picks on a saved listing."""
        path = os.path.join(self.base, 'picks-%d.json' % time.monotonic_ns())
        Path(path).write_text(json.dumps(picks), encoding='utf-8')
        code, text = self.swift('problems', self.files[listing_name], version, path)
        self.assertEqual(code, 0, text)
        return json.loads(text)

    def engine_problems(self, spec, version, picks):
        """The engine's own problems for the same picks, from the real --check-disc-path command."""
        status, lines = helper('--check-disc-path', json.dumps({'source': spec, 'version': version, 'scenes': picks, 'chapters': 'disc'}))
        self.assertEqual(status, 0, lines[-3:])
        return json.loads(answer('MEEDYA_DISC_PATH=', lines))['problems']

    def test_local_problems_equal_the_engines_on_the_test_discs(self):
        # Scenario: for fixed paths on the DVD and the Blu-ray, Swift's problems equal --check-disc-path's, word for word.
        dvd, bd = self.listing['dvd'], self.listing['bd']
        cell = lambda name, angle=1: pick(dvd, 'vts01-vob1-' + name, angle)
        cases = [
            ('dvd', 'title01', dvd['source'], []),
            ('dvd', 'title01', dvd['source'], [cell('cell1')] * 501),
            ('dvd', 'title01', dvd['source'], [cell('cell1'), cell('cell1')]),
            ('dvd', 'title01', dvd['source'], [cell('cell2', 1), cell('cell2', 2)]),
            ('dvd', 'title01', dvd['source'], [cell('cell2', 5)]),
            ('dvd', 'title01', dvd['source'], [cell('cell1'), cell('cell2', 3), cell('cell5')]),
            ('bd', '00000', bd['source'], [pick(bd, '00000/1'), pick(bd, '00000/1')]),
            ('bd', '00000', bd['source'], [pick(bd, '00000/2', 4)]),
            ('bd', '00000', bd['source'], [pick(bd, '00000/1'), pick(bd, '00000/3', 2)]),
        ]
        for name, version, spec, picks in cases:
            with self.subTest(name=name, picks=len(picks)):
                engine = self.engine_problems(spec, version, picks)
                self.assertEqual(self.swift_problems(name, version, picks), engine)
                # The cases that must be refused really are.
        self.assertEqual(self.engine_problems(dvd['source'], 'title01', [cell('cell2', 5)]), [disc_custom_path.ANGLE_TEXT % (1, 3, 5)])

    def test_local_problems_equal_the_engines_on_hand_made_pools(self):
        # Scenario: another DVD title set and different Blu-ray tracks (the test discs have neither) on pools edited by hand;
        # the engine's own check_path (the function --check-disc-path uses) gives the same words.
        dvd = copy.deepcopy(self.listing['dvd'])
        group = dvd['scenePool']['groups'][0]
        other = copy.deepcopy(group)
        other['id'] = 'vts02'
        other['label'] = 'Title set 2'
        for scene in other['scenes']:
            scene['id'] = scene['id'].replace('vts01', 'vts02')
            scene['expect'] = scene['expect'].replace('vts01', 'vts02')
        dvd['scenePool']['groups'].append(other)
        bd = copy.deepcopy(self.listing['bd'])
        bd['scenePool']['groups'][0]['scenes'][1]['streams'] = 'video:H.264:und:1080p:25;audio:DTS:eng'
        for name, listing, version_id, picks in (
                ('dvd2', dvd, 'title01', [pick(dvd, 'vts01-vob1-cell1'), pick(dvd, 'vts02-vob1-cell1')]),
                ('bd2', bd, '00000', [pick(bd, '00000/1'), pick(bd, '00000/2')])):
            path = os.path.join(self.base, name + '.json')
            Path(path).write_text(json.dumps(listing), encoding='utf-8')
            self.files[name] = path
            version = next(v for v in listing['description']['versions'] if v['id'] == version_id)
            engine = disc_custom_path.check_path(listing['scenePool'], version, picks)['problems']
            self.assertTrue(engine, name)
            self.assertEqual(self.swift_problems(name, version_id, picks), engine)

    def test_a_listed_job_made_by_swift_has_the_keys_the_engine_reads(self):
        # Scenario: the Swift version job for the image holds the image's own path and the listing's numbers, never a mount path.
        if 'iso' not in self.files:
            self.skipTest('hdiutil is needed for the image listing')
        code, text = self.swift('versionjob', self.files['iso'], 'title01', '2', os.path.join(self.base, 'out', 'x.mkv'))
        self.assertEqual(code, 0, text)
        job = json.loads(text)
        self.assertEqual(job['source'], {'type': 'iso', 'path': self.iso})
        self.assertEqual((job['version'], job['angle'], job['destination']), ('title01', 2, os.path.join(self.base, 'out', 'x.mkv')))
        self.assertEqual(job['expect']['items'], 4)
        self.assertNotIn('/Volumes', text)


@unittest.skipUnless(HAVE_JOBS and HAVE_HDIUTIL, 'FFmpeg, MKVToolNix and hdiutil are needed')
class SwiftBuiltJobsRun(unittest.TestCase):
    """Jobs made by the Swift model are saved for real by `--save-disc`; and the measurements of stage 6 task A."""

    @classmethod
    def setUpClass(cls):
        """Reuse the disc model's program and discs."""
        DiscModelTests.setUpClass()
        cls.model = DiscModelTests

    @classmethod
    def tearDownClass(cls):
        """Remove only what the model class made."""
        DiscModelTests.tearDownClass()

    def run_job(self, arguments_json, expect_ok=True):
        """Run --save-disc on the job; return (status, lines)."""
        return helper('--save-disc', arguments_json)

    def test_a_swift_version_job_is_saved_and_leaves_nothing_behind(self):
        # Scenario: DVD title01 angle 2 as .mkv, from the image: saved, no working folder left, the disc folder unchanged.
        out = tempfile.mkdtemp(prefix='discmodel-out-', dir=self.model.base)
        before = tree_hash(self.model.dvd)
        destination = os.path.join(out, 'Film (Version 1, angle 2).mkv')
        done = subprocess.run([self.model.program, 'versionjob', self.model.files['dvd'], 'title01', '2', destination],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout)
        status, lines = self.run_job(done.stdout.strip())
        saved = [line for line in lines if line.startswith('MEEDYA_DISC_SAVED=')]
        self.assertEqual(status, 0, lines[-5:])
        self.assertEqual(len(saved), 1, lines[-5:])
        self.assertTrue(os.path.isfile(destination))
        self.assertEqual([name for name in os.listdir(out) if name.startswith('.meedya-job-')], [])
        self.assertEqual(tree_hash(self.model.dvd), before)

    def test_a_swift_path_job_is_saved_with_four_scenes(self):
        # Scenario: cells 1, 2 (angle 2), 5, 7 with a chapter at every scene, as a path job made by Swift.
        listing = self.model.listing['dvd']
        out = tempfile.mkdtemp(prefix='discmodel-out-', dir=self.model.base)
        picks = [pick(listing, 'vts01-vob1-cell1'), pick(listing, 'vts01-vob1-cell2', 2), pick(listing, 'vts01-vob1-cell5'),
                 pick(listing, 'vts01-vob1-cell7')]
        path = os.path.join(self.model.base, 'path-picks.json')
        Path(path).write_text(json.dumps(picks), encoding='utf-8')
        destination = os.path.join(out, 'Film (chosen scenes).mkv')
        before = tree_hash(self.model.dvd)
        done = subprocess.run([self.model.program, 'pathjob', self.model.files['dvd'], 'title01', path, '1', destination],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(json.loads(done.stdout)['chapters'], 'every-scene')
        status, lines = self.run_job(done.stdout.strip())
        self.assertEqual(status, 0, lines[-5:])
        result = json.loads(answer('MEEDYA_DISC_SAVED=', lines))
        self.assertEqual(result['scenes'], 4)
        self.assertTrue(os.path.isfile(destination))
        self.assertEqual([name for name in os.listdir(out) if name.startswith('.meedya-job-')], [])
        self.assertEqual(tree_hash(self.model.dvd), before)

    def test_measurement_mp4_with_dvd_picture_subtitles(self):
        # Scenario (measurement, stage 6 task A step 6, changed on 24 December 2026 by D-547): a DVD with picture subtitles saved as
        # .mp4. It used to stop at once with "cannot be kept in MP4". Now the pictures are copied in as they are and text is made from
        # them, and the originals are kept in a folder beside the film; nothing else is left in the output folder.
        listing = self.model.listing['dvd']
        out = tempfile.mkdtemp(prefix='discmodel-out-', dir=self.model.base)
        destination = os.path.join(out, 'Film.mp4')
        done = subprocess.run([self.model.program, 'versionjob', self.model.files['dvd'], 'title01', '1', destination],
                              capture_output=True, text=True, timeout=60)
        status, lines = self.run_job(done.stdout.strip())
        unagreed = [line for line in lines if line.startswith('MEEDYA_UNAGREED_LOSSES=')]
        self.assertEqual((status, bool(unagreed), os.path.exists(destination)), (0, False, True), lines[-6:])
        self.assertFalse(any('cannot be kept in MP4' in line for line in lines), lines[-6:])
        # The originals sit straight beside the film (D-554): Film.<language>.idx, .sub and .mks, no folder.
        names = sorted(os.listdir(out))
        self.assertIn('Film.mp4', names)
        self.assertNotIn('Film.mp4.subtitles', names)
        self.assertTrue([name for name in names if name.startswith('Film.') and name.endswith('.idx')], names)
        self.assertFalse([name for name in names if 'ocr' in name or name == 'manifest.json'], names)

    def test_a_stopped_listing_lets_the_image_go(self):
        # Scenario: SIGTERM during --list-disc on an image: exit 130 (or a finished answer if it was too quick) and the image is not attached.
        iso = os.path.realpath(self.model.iso)
        stopped = 0
        for _ in range(12):
            process = subprocess.Popen(['/usr/bin/python3', '-B', HELPER, '--list-disc', json.dumps({'type': 'iso', 'path': self.model.iso})],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline = time.time() + 30
            while process.poll() is None and iso not in attached() and time.time() < deadline:
                time.sleep(0.02)
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            process.communicate(timeout=60)
            self.assertNotIn(iso, attached(), 'the image is still attached after the command ended')
            if process.returncode == 130:
                stopped += 1
                break
        self.assertGreaterEqual(stopped, 1, 'could not stop the command while the image was attached')

    def test_an_image_open_in_finder_is_listed_and_stays_attached(self):
        # Scenario: attach the image as Finder would, list it, and the first attachment survives.
        iso = os.path.realpath(self.model.iso)
        first = subprocess.run(['/usr/bin/hdiutil', 'attach', '-plist', self.model.iso], stdout=subprocess.PIPE, text=True)
        self.assertEqual(first.returncode, 0)
        devices = [e.get('dev-entry') for i in plistlib.loads(first.stdout.encode()).get('system-entities', []) for e in [i] if e.get('dev-entry')]
        try:
            status, lines = helper('--list-disc', json.dumps({'type': 'iso', 'path': self.model.iso}))
            still = iso in attached()
            # Fixed on 20 December 2026 (it used to eject their mount): the listing works and their attachment survives.
            self.assertEqual(status, 0, lines[-3:])
            self.assertTrue(still, 'the person\'s own attachment was ejected')
        finally:
            for device in devices[:1]:
                subprocess.run(['/usr/bin/hdiutil', 'detach', device, '-force'], capture_output=True)
        self.assertNotIn(iso, attached(), 'the test left the image attached')


class SourceTests(unittest.TestCase):
    """What the source holds."""

    def test_both_listing_commands_can_be_stopped(self):
        # Scenario: a stop must reach the finally that lets the image go, so both commands are in STOPPABLE_COMMANDS.
        line = SOURCE[SOURCE.index('STOPPABLE_COMMANDS = ('):SOURCE.index('\n\n', SOURCE.index('STOPPABLE_COMMANDS = ('))]
        self.assertIn("['--list-disc']", line)
        self.assertIn("['--check-disc-path']", line)

    def test_the_new_files_are_on_the_app_build_line(self):
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('"$apple_src/DiscModel.swift" "$apple_src/DiscEngine.swift"', build)

    def test_the_new_files_use_no_forbidden_words(self):
        # Scenario: no tool names or hints about getting round protection in any new Swift file (D-469).
        for name in ('DiscModel.swift', 'DiscEngine.swift'):
            text = (APPLE / name).read_text(encoding='utf-8').lower()
            for word in ('makemkv', 'anydvd', 'libdvdcss', 'libaacs', 'handbrake', 'decrypt', ' rip ', 'backup tool', 'try another program'):
                self.assertNotIn(word, text, (name, word))

    def test_the_disc_files_never_mount_or_ask_to_replace_or_trash(self):
        for name in ('DiscModel.swift', 'DiscEngine.swift'):
            text = (APPLE / name).read_text(encoding='utf-8')
            for word in ('hdiutil', 'trashesSourceAfterExport', 'replacesOriginal'):
                self.assertNotIn(word, text, (name, word))

    def test_the_disc_kind_is_last_and_reaches_the_queue_rules(self):
        jobs = (APPLE / 'QueueJobs.swift').read_text(encoding='utf-8')
        self.assertLess(jobs.index('case lookupTag'), jobs.index('case discSave'))
        store = (APPLE / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertIn('QueueJobKind.discSave.rawValue', store)
        self.assertIn('"--save-disc"', (APPLE / 'LossNotice.swift').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
