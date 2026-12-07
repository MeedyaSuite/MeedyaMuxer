# The chapter editor's app side against the worker's real output (package C6, C7).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The app is Swift and is not launched here, so nothing in the window was clicked. What is checked is the part that
can be: every Swift file of the app type-checks as BuildApp.command lists them, and the editor's data model
(src/ChapterModel.swift, built with tests/chapter_editor_check.swift and no window) reads what `--read-chapters`,
`--check-chapters` and `--save-chapters` really produce, writes it back without losing a field, and sends a job the
worker accepts. Generated files only; the Trash is a folder.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc, FFmpeg and MKVToolNix."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_saving as saving
import chapters
import edition_filter as ef
import media_fixtures as media
import test_edition_filter as tef
import remux_helper as worker

SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
NEW_FILES = ('ChapterModel.swift', 'ChapterPlayer.swift', 'ChapterEditor.swift', 'EditionFilterSheet.swift', 'LanguageSuggestionField.swift', 'ChapterPictures.swift', 'ChapterWorkerStream.swift')
MODEL_FILES = ('ChapterModel.swift', 'LossNotice.swift', 'SettingsStore.swift')
ARCH = subprocess.run(['/usr/bin/uname', '-m'], capture_output=True, text=True).stdout.strip()


def app_sources():
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    return re.findall(r'"\$sources/([A-Za-z]+\.swift)"', line)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class AppBuild(unittest.TestCase):
    def test_the_chapter_files_are_in_the_build_list_and_every_app_file_type_checks(self):
        listed = app_sources()
        for name in NEW_FILES:
            self.assertIn(name, listed, f'{name} is not in the BuildApp.command source list')
        with tempfile.TemporaryDirectory() as folder:
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-typecheck', '-parse-as-library', '-swift-version', '5',
                 '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 *[str(ROOT / 'src' / name) for name in listed]], capture_output=True, text=True, timeout=900)
        self.assertEqual(built.returncode, 0, built.stderr[-3000:])

    def test_the_worker_files_the_chapter_commands_need_are_copied_into_the_app(self):
        for name in ('chapters.py', 'chapter_files.py', 'chapter_signals.py', 'chapter_suggest.py', 'chapter_save.py', 'chapter_sound.py', 'chapter_mp4.py',
                     'language-names.txt', 'language_tags.py', 'language-subtag-registry.txt', 'iso-639-2.txt'):
            self.assertIn(name, BUILD)


class LanguageCommands(unittest.TestCase):
    """`--language-tags` and `--check-language` (D-123): the app holds no language rules of its own."""

    def run_worker(self, *arguments):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), *arguments],
                              capture_output=True, text=True, timeout=120)
        line = next(line for line in done.stdout.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
        return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))

    def test_the_lists_for_the_picker(self):
        reply = self.run_worker('--language-tags', '-')
        self.assertRegex(reply['fileDate'], r'^\d{4}-\d{2}-\d{2}$')
        for key in ('languages', 'scripts', 'regions', 'variants'):
            self.assertTrue(reply[key], key)
        english = next(item for item in reply['languages'] if item['subtag'] == 'en')
        self.assertEqual(english['name'], 'English')
        self.assertIn('ZA', english['regions'])
        self.assertEqual(set(reply['scripts'][0]), {'subtag', 'name'})
        self.assertEqual(set(reply['variants'][0]), {'subtag', 'name', 'prefixes'})

    def test_one_tag_checked(self):
        good = self.run_worker('--check-language', 'zh-hant-tw')
        self.assertEqual(good, {'valid': True, 'tag': 'zh-Hant-TW', 'name': good['name'], 'legacyCode': 'chi',
                                'mp4Code': 'zho', 'script': 'Hant', 'region': 'TW', 'variants': []})
        self.assertIn('Taiwan', good['name'])
        bad = self.run_worker('--check-language', 'en-WW')
        self.assertEqual(bad['valid'], False)
        self.assertIn('"WW" is not a registered region', bad['reason'])
        self.assertFalse(self.run_worker('--check-language', '')['valid'])


@unittest.skipUnless(SWIFTC and media.FFMPEG and fx.HAVE_MKV, 'swiftc, FFmpeg and MKVToolNix are needed')
class FromTheWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = Path(holder.name).resolve()
        cls.program = cls.root / 'chapter-editor-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-target', f'{ARCH}-apple-macos13.0', '-module-cache-path', str(cls.root / 'cache'),
             *[str(ROOT / 'src' / name) for name in MODEL_FILES], str(ROOT / 'tests' / 'chapter_editor_check.swift'),
             '-o', str(cls.program)], capture_output=True, text=True, timeout=900)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.number = 0

    def setUp(self):
        FromTheWorker.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def swift(self, *arguments):
        done = subprocess.run([str(self.program), *map(str, arguments)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.strip().splitlines()
        self.assertEqual(lines[-1], 'PASSED', done.stdout)
        return '\n'.join(lines[:-1])

    def test_the_fixed_rules_of_the_model(self):
        self.swift('rules')

    def test_the_shared_chapter_time_cases_give_the_same_answers_in_swift_as_in_the_worker(self):
        # #390 (D-235): one case file read by the worker's test and by the app's ChapterClock, so they cannot drift apart.
        self.swift('times', ROOT / 'tests' / 'chapter_time_cases.json')

    def test_the_generate_edition_rules_run_in_swift(self):
        # Rule tree round trip, the Songs preset, and the clock of an ordered set (#392).
        self.swift('editionrules')

    def test_the_songs_preset_is_the_same_json_in_the_app_and_the_worker(self):
        presets = ef.builtin_presets()
        file = self.folder / 'presets.json'
        file.write_text(json.dumps(presets), encoding='utf-8')
        both = json.loads(self.swift('presets', file))
        self.assertEqual(both['app'], presets['songs'])
        self.assertEqual(both['worker'], presets)

    def generate_with_the_apps_job(self, change=None):
        """The job the sheet sends for the Songs preset on the plan's concert, run through the worker's own job function."""
        document = tef.concert()
        if change:
            change(document)
        document_file = self.folder / 'concert.json'
        document_file.write_text(json.dumps(document), encoding='utf-8')
        job = json.loads(self.swift('filterjob', document_file))
        return job, chapter_files.generate_job(json.loads(json.dumps(job)))

    def test_the_job_the_sheet_sends_is_accepted_by_the_worker(self):
        job, result = self.generate_with_the_apps_job()
        # `source` (the media file) is left out when nil; the worker then uses the duration the job carries.
        self.assertEqual(set(job), {'document', 'request', 'duration'})
        self.assertEqual(set(job['request']), {'rules', 'source', 'strategy', 'cutInner', 'overrides', 'workedOutEnds',
                                                'names', 'default'})
        self.assertEqual(job['request']['rules'], ef.builtin_presets()['songs']['rules'])
        self.assertEqual(job['request']['overrides'], {'103': 'include'})
        self.assertIs(job['request']['default'], False)
        # The hand override added the "Welcome and Prayer" chapter to the four songs.
        self.assertEqual(result['preview']['totals']['count'], 5)
        self.assertIn('Welcome and Prayer', [row['name'] for row in result['preview']['rows']])
        self.assertEqual(result['problems'], [])

    def test_the_app_reads_the_workers_preview_back_unchanged(self):
        _job, result = self.generate_with_the_apps_job()
        file = self.folder / 'generate.reply.json'
        file.write_text(json.dumps(result), encoding='utf-8')
        seen = json.loads(self.swift('filterreply', file))
        # Every key and exact nanosecond of every row, the not-added and left-out lists, the merges and the totals.
        self.assertEqual(seen['preview'], result['preview'])
        self.assertEqual(seen['chapters'], 5)
        self.assertTrue(seen['ordered'])
        self.assertFalse(seen['isDefault'])
        self.assertEqual(seen['firstUID'], result['edition']['chapters'][0]['uid'])
        self.assertEqual(seen['problems'], [])

    def test_a_refusal_has_no_set_but_still_a_preview_the_app_can_read(self):
        def no_end(document):
            document['editions'][0]['chapters'][5]['end'] = None
        _job, result = self.generate_with_the_apps_job(no_end)
        self.assertIsNone(result['edition'])
        file = self.folder / 'refused.reply.json'
        file.write_text(json.dumps(result), encoding='utf-8')
        seen = json.loads(self.swift('filterreply', file))
        self.assertEqual(seen['chapters'], -1)
        self.assertEqual(seen['problems'], ['generate-missing-end'])
        self.assertEqual(seen['preview'], result['preview'])

    def test_the_chapter_picture_rules(self):
        self.swift('pictures')

    def test_a_chapter_picture_survives_the_worker_to_app_to_worker_round_trip(self):
        # The worker describes a kept picture; the app decodes it as a typed field and sends it back unchanged.
        import chapter_pictures as pictures
        import chapters
        jpeg = (b'\xff\xd8\xff\xc0\x00\x11\x08\x00\x10\x00\x20\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9')
        document = chapters.from_matroska_xml(fx.RICH)
        document['editions'][0]['chapters'][0]['picture'] = pictures.store(self.folder / 'pics', jpeg, 'kept', 'from the file')
        reply = {'document': document, 'info': {'format': 'mp4', 'hasVideo': True, 'notes': [], 'revision': [1, 2], 'readOnly': False},
                 'problems': [], 'losses': []}
        file = self.folder / 'pic.read.json'
        file.write_text(json.dumps(reply), encoding='utf-8')
        echoed = json.loads(self.swift('echo', file))
        first = echoed['editions'][0]['chapters'][0]
        self.assertEqual(first['picture'], document['editions'][0]['chapters'][0]['picture'])

    def test_the_language_picker_rules_against_the_workers_lists(self):
        reply = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / 'remux_helper.py'), '--language-tags', '-'],
                               capture_output=True, text=True, timeout=120).stdout
        line = next(line for line in reply.splitlines() if line.startswith('MEEDYA_CHAPTERS='))
        file = self.folder / 'lists.json'
        file.write_text(line.removeprefix('MEEDYA_CHAPTERS='), encoding='utf-8')
        self.swift('languages', file)

    def read_reply(self, path):
        """What `--read-chapters` prints, through the worker's own command function."""
        reply = chapter_files.inspect_job(str(path), self.saver.tools)
        file = self.folder / f'{Path(path).name}.read.json'
        file.write_text(json.dumps(reply), encoding='utf-8')
        return reply, file

    def test_every_field_of_a_read_reply_survives_the_app_unchanged(self):
        cases = [fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base),
                 fx.with_xml(self.folder, fx.LINKED, 'ordered.mkv', source=self.base),
                 fx.flat_mp4(self.folder, 'flat.mp4')]
        for path in cases:
            with self.subTest(path.name):
                reply, file = self.read_reply(path)
                echoed = json.loads(self.swift('echo', file))
                self.assertEqual(echoed, reply['document'])
                summary = json.loads(self.swift('summary', file))
                self.assertEqual(summary['chapters'], chapters.count_chapters(reply['document']))
                self.assertEqual(summary['editions'], len(reply['document']['editions']))
                self.assertEqual(summary['revision'], reply['info']['revision'])
                self.assertEqual(summary['problems'], [p['code'] for p in reply['problems']])
                self.assertEqual(summary['losses'], [item['kind'] for item in reply['losses']])
        ordered = json.loads(self.swift('summary', self.folder / 'ordered.mkv.read.json'))
        self.assertGreaterEqual(ordered['readOnlySets'], 1)

    def edited_job(self, path, output):
        reply, file = self.read_reply(path)
        job_file = self.folder / 'job.json'
        job_file.write_text(self.swift('edit', file, output), encoding='utf-8')
        job = json.loads(job_file.read_text(encoding='utf-8'))
        job['source'] = str(path)
        job['checkFrames'] = True
        return reply, file, job

    def test_the_jobs_the_app_makes_are_accepted_checked_and_saved_by_the_worker_in_mkv(self):
        path = fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base)
        reply, read_file, job = self.edited_job(path, 'mkv')
        self.assertTrue(any(isinstance(c['start'], dict) and 'frame' in c['start']
                            for e in job['document']['editions'] for c in e['chapters']), 'the job sends a picture number')
        self.assertTrue(any(isinstance(c['start'], dict) and 'ms' in c['start']
                            for e in job['document']['editions'] for c in e['chapters']), 'the job sends milliseconds')
        checked = chapter_files.check_job(json.loads(json.dumps(job)), self.saver.tools)
        check_file = self.folder / 'checked.json'
        check_file.write_text(json.dumps(checked), encoding='utf-8')
        seen = json.loads(self.swift('checked', check_file))
        self.assertEqual(seen['chapters'], checked['hasErrors'] * 0 + chapters.count_chapters(checked['document']))
        self.assertIn(3_250_000_000, seen['times'])   # {"ms": 3250} became exactly this
        before = saving.sha(path)
        save_file = self.folder / 'save.json'
        save_file.write_text(self.swift('savejob', check_file, path, read_file), encoding='utf-8')
        save = json.loads(save_file.read_text(encoding='utf-8'))
        self.assertEqual(save['revision'], reply['info']['revision'])
        self.assertTrue(save['replaceOriginal'])
        with patch.object(worker, 'trash_original', side_effect=self.saver.fake_trash), patch('builtins.print'):
            worker.save_chapters(save, self.saver.tools)
        saved = self.saver.read(path)[0]
        names = [c['names'][0]['name'] for c in saved['editions'][0]['chapters']]
        self.assertIn('Renamed in the app', names)
        self.assertIn('Added at 3.25 s', names)
        self.assertIn('Added at picture 3', names)
        self.assertEqual(len(saved['editions']), len(reply['document']['editions']) + 1)
        sub = saved['editions'][0]['chapters'][0]['children']
        self.assertEqual([c['names'][0]['name'] for c in sub][:1], ['Sub-chapter from the app'])
        self.assertEqual(saving.sha(self.saver.trash / f'1-{path.name}'), before)   # the old file, untouched, in the Trash

    def test_the_same_edit_for_an_mp4_is_checked_with_its_losses_listed(self):
        path = fx.flat_mp4(self.folder, 'flat.mp4')
        reply, read_file, job = self.edited_job(path, 'mp4')
        checked = chapter_files.check_job(json.loads(json.dumps(job)), self.saver.tools)
        check_file = self.folder / 'checked.json'
        check_file.write_text(json.dumps(checked), encoding='utf-8')
        seen = json.loads(self.swift('checked', check_file))
        self.assertIn('chapter-nesting', seen['losses'])   # the sub-chapter and the new set are not kept in MP4
        self.assertIn('chapter-sets', seen['losses'])


if __name__ == '__main__':
    unittest.main()
