# Saving chapters in sound files, and carrying edited chapters into a new output (package C5, D-119 to D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_save
import chapter_saving as saving
import chapters
import job_control
import media_fixtures as media
import remux_helper as worker

NS = chapters.NS


def name(text, language='en'):
    return {'name': text, 'language': language}


def ffprobe_chapters(path):
    data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                     capture_output=True, text=True).stdout)
    return [(c['tags'].get('title'), float(c['start_time']), float(c['end_time'])) for c in data.get('chapters', [])]


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SoundSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    def setUp(self):
        SoundSaveTests.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def sound(self, extension, comments=True):
        path = self.folder / f'sound.{extension}'
        codec = {'mp3': 'libmp3lame', 'flac': 'flac', 'opus': 'libopus'}[extension]
        tags = ['-metadata', 'artist=Test Artist', '-metadata', 'album=Test Album']
        if comments and extension != 'mp3':
            for number, (start, _, title) in enumerate(fx.FLAT, 1):
                tags += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                         '-metadata', f'CHAPTER{number:03d}NAME={title}']
        extra = ['-map_chapters', '-1']
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-vn', '-c:a', codec, *tags, *extra, path)
        if extension == 'mp3' and comments:
            listing = self.folder / 'seed.ffmeta'
            listing.write_text(';FFMETADATA1\n' + ''.join(
                f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in fx.FLAT))
            seeded = self.folder / 'seeded.mp3'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', path, '-i', listing, '-map', '0',
                      '-map_metadata', '0', '-map_chapters', '1', '-c', 'copy', seeded)
            return seeded
        return path

    def tops(self, path):
        editions = self.saver.read(path)[0]['editions']
        return editions[0]['chapters'] if editions else []

    def test_each_format_is_rewritten_with_the_new_chapters_and_keeps_its_tags_and_sound(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                path = self.sound(extension)
                self.assertEqual([c['names'][0]['name'] for c in self.tops(path)], ['Intro', 'Main'])
                before = chapter_save.sound_description(path, fx.TOOLS)
                digest = chapter_save.packet_digest(path, fx.TOOLS)
                original = saving.sha(path)

                def change(document):
                    rows = document['editions'][0]['chapters']
                    rows[0]['names'][0]['name'] = 'New opening'
                    rows.append(chapters.new_chapter(3_250_000_000, [name('Third, with = and ; in it')]))
                self.saver.save(path, change)
                self.assertEqual([c['names'][0]['name'] for c in self.tops(path)],
                                 ['New opening', 'Main', 'Third, with = and ; in it'])
                self.assertEqual(self.tops(path)[2]['start'], 3_250_000_000)
                self.assertEqual(chapter_save.sound_description(path, fx.TOOLS), before)
                self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)
                self.assertEqual(saving.sha(self.saver.trash / f'{self.saver.count}-{path.name}'), original)
                self.assertEqual(self.saver.leftovers(path), [])
                if extension != 'mp3':
                    comments = [line for line in chapter_files.vorbis_comments(path) if line.upper().startswith('CHAPTER')]
                    self.assertEqual(len(comments), 6)  # three chapters, a time and a name each; none left over
                    self.assertIn('artist=Test Artist', [line.replace('ARTIST', 'artist') for line in
                                                         chapter_files.vorbis_comments(path)])

    def test_mp3_keeps_ends_gaps_and_a_late_first_chapter(self):
        path = self.sound('mp3')

        def change(document):
            rows = document['editions'][0]['chapters']
            rows[0].update(start=500_000_000, end=1_200_000_000)   # starts late, ends before the next one starts
        self.saver.save(path, change)
        found = ffprobe_chapters(path)
        self.assertEqual(found[0], ('Intro', 0.5, 1.2))
        self.assertAlmostEqual(found[1][1], 1.5, delta=0.001)

    def test_removing_all_chapters_from_each_sound_format(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                path = self.sound(extension)
                self.saver.save(path, lambda d: d['editions'].clear())
                self.assertEqual(self.tops(path), [])

    def test_sets_nesting_languages_and_hidden_chapters_are_left_out_and_listed(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                path = self.sound(extension, comments=False)
                rich = chapters.from_matroska_xml(fx.RICH)
                chapters.fill_uids(rich)
                job = {'source': str(path), 'document': json.loads(json.dumps(rich)),
                       'output': 'mp3' if extension == 'mp3' else 'flac' if extension == 'flac' else 'ogg'}
                result = chapter_files.check_job(job, fx.TOOLS)
                kinds = [item['kind'] for item in result['losses']]
                for kind in ('chapter-sets', 'chapter-nesting', 'chapter-hidden', 'chapter-languages', 'chapter-ids',
                             'chapter-language-detail'):
                    self.assertIn(kind, kinds)
                self.saver.save(path, lambda d: d['editions'].extend(rich['editions']))
                rows = self.tops(path)
                self.assertEqual([c['names'][0]['name'] for c in rows], ['One'])
                self.assertEqual(len(self.saver.read(path)[0]['editions']), 1)

    def test_an_ffmpeg_failure_or_a_wrong_result_changes_nothing(self):
        path = self.sound('opus')   # Ogg still goes through FFmpeg; MP3 and FLAC are written by chapter_sound
        before = saving.sha(path)
        real = chapter_save.sound_command

        def broken(*arguments):
            command = real(*arguments)
            return command[:-1] + [str(self.folder / 'missing-folder' / 'x.flac')]
        with patch.object(chapter_save, 'sound_command', side_effect=broken):
            with self.assertRaisesRegex(ValueError, 'could not write'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_no_room_is_refused_before_writing_and_a_stop_leaves_nothing(self):
        path = self.sound('opus')
        before = saving.sha(path)
        with patch.object(chapter_save.shutil, 'disk_usage', return_value=type('U', (), {'free': 10})()):
            with self.assertRaisesRegex(ValueError, 'not enough room'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        for module, function in ((chapter_save, 'stage_sound'), (chapter_save, 'packet_digest'),
                                 (worker, 'trash_original_and_publish')):
            with patch.object(module, function, side_effect=job_control.Cancelled()):
                with self.assertRaises(job_control.Cancelled):
                    self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class IntoOutputsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.source = fx.with_xml(cls.folder, fx.RICH, 'rich.mkv', source=fx.clip(cls.folder, 'b.mp4', seconds=6))
        cls.count = 0
        # No window may ever open from a test: any dialog the worker tries to show is a failure.
        patcher = patch.object(worker, 'dialog', side_effect=AssertionError('the worker tried to open a dialog'))
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    def edited(self):
        document = chapters.from_matroska_xml(fx.RICH)
        document['editions'][0]['chapters'][0]['names'][0]['name'] = 'Edited opening'
        document['editions'][0]['chapters'].append(chapters.new_chapter(3_500_000_000, [name('Added chapter')]))
        chapters.fill_uids(document)
        return document

    def remux(self, extension, document):
        IntoOutputsTests.count += 1
        output = self.folder / f'out{self.count}{extension}'
        said = []
        worker.remux(self.source, output, said.append, edited_chapters=document)
        return output, said

    def test_an_edited_list_goes_into_each_output_format_and_the_source_is_untouched(self):
        before = saving.sha(self.source)
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, said = self.remux(extension, self.edited())
                read = chapter_files.read_document(output, fx.TOOLS)[0]
                names = [c['names'][0]['name'] for c in read['editions'][0]['chapters']]
                if extension == '.mkv':
                    self.assertEqual(len(read['editions']), 2)           # everything is kept in MKV
                    self.assertEqual(names, ['Edited opening', 'Two hidden', 'Three disabled', 'Added chapter'])
                else:
                    self.assertEqual(len(read['editions']), 1)
                    self.assertEqual(names, ['Edited opening', 'Added chapter'])   # hidden and disabled left out
                    self.assertEqual(read['editions'][0]['chapters'][0]['start'], 0)
                self.assertTrue(any('edited chapters' in line for line in said))
        self.assertEqual(saving.sha(self.source), before)

    def test_a_remux_without_edited_chapters_is_as_before(self):
        flat = media.add_text(fx.clip(self.folder, 'flat-src.mp4', seconds=6), self.folder / 'flat.mkv', chapters=fx.FLAT)
        output = self.folder / 'plain.mp4'
        worker.remux(flat, output, lambda _: None)
        names = [c['names'][0]['name'] for c in chapter_files.read_document(output, fx.TOOLS)[0]['editions'][0]['chapters']]
        self.assertEqual(names, ['Intro', 'Main'])

    def test_an_edited_list_with_an_error_stops_the_remux_with_nothing_published(self):
        document = self.edited()
        document['editions'][0]['chapters'][0]['end'] = 99 * NS   # beyond its own start and the next chapter's
        document['editions'][0]['chapters'][1]['start'] = document['editions'][0]['chapters'][0]['start']
        output = self.folder / 'never.mp4'
        with self.assertRaises(ValueError):
            worker.remux(self.source, output, lambda _: None, edited_chapters=document)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
