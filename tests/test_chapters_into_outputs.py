# Saving chapters in sound files, and carrying edited chapters into a new output (package C5, D-119 to D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played."""
# json decodes FFprobe output; subprocess runs FFprobe; patch replaces functions during a test (failures, no disk room, cancel).
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# src/ holds the product modules under test; tests/ holds the shared fixture helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Product modules (file jobs, whole-output chapter writer, saver, chapter model, job cancel signal, remux worker) and the
# fixture builders for real clips (fx, media).
import chapter_files
import chapter_fixtures as fx
import chapter_save
import chapter_saving as saving
import chapters
import job_control
import media_fixtures as media
import remux_helper as worker

# Nanoseconds per second, taken from the module.
NS = chapters.NS


# Helper: one chapter name entry as the chapter document stores it.
def name(text, language='en'):
    return {'name': text, 'language': language}


# Helper: ask FFprobe for the chapters of a file and return (title, start seconds, end seconds) for each. Used where the
# test should judge the file with a tool other than the app's own reader.
def ffprobe_chapters(path):
    # FFprobe prints the chapters as JSON on standard output.
    data = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                     capture_output=True, text=True).stdout)
    # One tuple per chapter; times arrive as text, hence float().
    return [(c['tags'].get('title'), float(c['start_time']), float(c['end_time'])) for c in data.get('chapters', [])]


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# SoundSaveTests protects saving chapters into sound files (MP3, FLAC, Ogg Opus): the new chapters must be written, tags and
# the sound itself must be untouched, the original must go to the Trash folder, a failed or cancelled save must change
# nothing, and what the format cannot hold must be reported (D-119 to D-121). Skipped without FFmpeg and MKVToolNix.
class SoundSaveTests(unittest.TestCase):
    @classmethod
    # Once per class: scratch folder removed at the end, a per-test counter, and one 6-second base clip.
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    def setUp(self):
        # Per test: a fresh numbered sub-folder and a Saver working in it.
        SoundSaveTests.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    # Helper: make a sound file of the given type with artist and album tags and, when `comments` is true, the two chapters of
    # fx.FLAT (Intro, Main). FLAC and Opus keep chapters as CHAPTERnnn tags; MP3 needs a second FFmpeg pass that copies
    # chapters from a metadata file. Returns the path.
    def sound(self, extension, comments=True):
        path = self.folder / f'sound.{extension}'
        # Encoder FFmpeg needs for each extension.
        codec = {'mp3': 'libmp3lame', 'flac': 'flac', 'opus': 'libopus'}[extension]
        # Tags that must survive every chapter save.
        tags = ['-metadata', 'artist=Test Artist', '-metadata', 'album=Test Album']
        # Vorbis-style formats: one CHAPTERnnn time tag and one CHAPTERnnnNAME tag per chapter.
        if comments and extension != 'mp3':
            for number, (start, _, title) in enumerate(fx.FLAT, 1):
                tags += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                         '-metadata', f'CHAPTER{number:03d}NAME={title}']
        # Do not copy chapters from the source clip.
        extra = ['-map_chapters', '-1']
        # Encode the sound only (-vn drops the picture) with the tags.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-vn', '-c:a', codec, *tags, *extra, path)
        # MP3 holds chapters as ID3 chapter frames, which FFmpeg writes from an FFMETADATA file.
        if extension == 'mp3' and comments:
            # Write the metadata file: one [CHAPTER] block per fx.FLAT row, in milliseconds.
            listing = self.folder / 'seed.ffmeta'
            listing.write_text(';FFMETADATA1\n' + ''.join(
                f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={s}\nEND={e}\ntitle={t}\n' for s, e, t in fx.FLAT))
            # Second pass: copy the sound unchanged and take chapters from input 1 (the metadata file).
            seeded = self.folder / 'seeded.mp3'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', path, '-i', listing, '-map', '0',
                      '-map_metadata', '0', '-map_chapters', '1', '-c', 'copy', seeded)
            # The MP3 with chapters.
            return seeded
        # The file for the other cases.
        return path

    # Helper: the top-level chapters of the file's first set as the app reads them ([] if the file has no sets).
    def tops(self, path):
        editions = self.saver.read(path)[0]['editions']
        return editions[0]['chapters'] if editions else []

    # Scenario: for each sound type, rename chapter 1 and add a third chapter whose name contains = and ; (characters that
    # need care in tags). Then the new chapters must be read back, the tags and the packet digest of the sound must be
    # identical, the original must be in the Trash byte for byte, no temporary files may remain, and a tag-based format must
    # hold exactly six CHAPTER tags. Failure means a save damages sound, tags, the Trash copy or leaves clutter.
    def test_each_format_is_rewritten_with_the_new_chapters_and_keeps_its_tags_and_sound(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                path = self.sound(extension)
                self.assertEqual([c['names'][0]['name'] for c in self.tops(path)], ['Intro', 'Main'])
                # Fingerprints taken before the save: a description of the sound (codec, rate, tags) and a digest of its audio packets.
                before = chapter_save.sound_description(path, fx.TOOLS)
                digest = chapter_save.packet_digest(path, fx.TOOLS)
                # Hash of the whole file, to compare with the Trash copy afterwards.
                original = saving.sha(path)

                # Edit to apply: rename chapter 1 and append a third chapter at 3.25 s.
                def change(document):
                    rows = document['editions'][0]['chapters']
                    rows[0]['names'][0]['name'] = 'New opening'
                    rows.append(chapters.new_chapter(3_250_000_000, [name('Third, with = and ; in it')]))
                # Save through the app's saver (writes a new file, moves the original to the Trash).
                self.saver.save(path, change)
                self.assertEqual([c['names'][0]['name'] for c in self.tops(path)],
                                 ['New opening', 'Main', 'Third, with = and ; in it'])
                self.assertEqual(self.tops(path)[2]['start'], 3_250_000_000)
                # The sound's description is unchanged.
                self.assertEqual(chapter_save.sound_description(path, fx.TOOLS), before)
                # The audio packets are bit for bit unchanged (no re-encode).
                self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)
                # The original file is in the Trash under its counted name, byte for byte.
                self.assertEqual(saving.sha(self.saver.trash / f'{self.saver.count}-{path.name}'), original)
                # No temporary files are left beside the file.
                self.assertEqual(self.saver.leftovers(path), [])
                # Tag-based formats only: inspect the raw Vorbis comments.
                if extension != 'mp3':
                    # Only the chapter tag lines.
                    comments = [line for line in chapter_files.vorbis_comments(path) if line.upper().startswith('CHAPTER')]
                    # Three chapters, a time and a name each; nothing left over.
                    self.assertEqual(len(comments), 6)  # three chapters, a time and a name each; none left over
                    # The artist tag survived (tag names are case-insensitive, so ARTIST is lowered for comparison).
                    self.assertIn('artist=Test Artist', [line.replace('ARTIST', 'artist') for line in
                                                         chapter_files.vorbis_comments(path)])

    # Scenario: in an MP3, make chapter 1 start at 0.5 s and end at 1.2 s, before chapter 2 begins. FFprobe must report the
    # same start and end and chapter 2 must still start near 1.5 s. Failure means MP3 chapters lose their ends, close gaps
    # or are forced to start at 0.
    def test_mp3_keeps_ends_gaps_and_a_late_first_chapter(self):
        path = self.sound('mp3')

        def change(document):
            rows = document['editions'][0]['chapters']
            # Set chapter 1's start and end in nanoseconds.
            rows[0].update(start=500_000_000, end=1_200_000_000)   # starts late, ends before the next one starts
        self.saver.save(path, change)
        # Read the saved MP3 with FFprobe (an independent reader).
        found = ffprobe_chapters(path)
        # Title, start and end as set.
        self.assertEqual(found[0], ('Intro', 0.5, 1.2))
        # Chapter 2's start within a millisecond of its original 1.5 s.
        self.assertAlmostEqual(found[1][1], 1.5, delta=0.001)

    # Scenario: save with every set removed for each sound type; the file must then have no chapters. Failure means chapters
    # cannot be deleted from some sound format.
    def test_removing_all_chapters_from_each_sound_format(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                path = self.sound(extension)
                # Clear the list of sets.
                self.saver.save(path, lambda d: d['editions'].clear())
                self.assertEqual(self.tops(path), [])

    # Scenario: check and save a rich chapter document (several sets, nested chapters, hidden ones, languages, ids) into sound
    # files. The check must list each kind of loss; the save must keep only the first set's top-level visible chapter and
    # succeed. Failure means users are not told what the sound format cannot hold, or the save writes things it cannot store.
    def test_sets_nesting_languages_and_hidden_chapters_are_left_out_and_listed(self):
        for extension in ('mp3', 'flac', 'opus'):
            with self.subTest(extension=extension):
                # A sound file with no chapters.
                path = self.sound(extension, comments=False)
                # The rich sample parsed, with ids filled in as the app does.
                rich = chapters.from_matroska_xml(fx.RICH)
                chapters.fill_uids(rich)
                # Check job; 'output' is the format family the check uses (mp3, flac or ogg).
                job = {'source': str(path), 'document': json.loads(json.dumps(rich)),
                       'output': 'mp3' if extension == 'mp3' else 'flac' if extension == 'flac' else 'ogg'}
                # Run the check without saving.
                result = chapter_files.check_job(job, fx.TOOLS)
                # The kinds of loss reported.
                kinds = [item['kind'] for item in result['losses']]
                # Every one of these must appear.
                for kind in ('chapter-sets', 'chapter-nesting', 'chapter-hidden', 'chapter-languages', 'chapter-ids',
                             'chapter-language-detail'):
                    self.assertIn(kind, kinds)
                # Save the rich sets into the file.
                self.saver.save(path, lambda d: d['editions'].extend(rich['editions']))
                # What was actually stored.
                rows = self.tops(path)
                # Only the first visible top-level chapter remains.
                self.assertEqual([c['names'][0]['name'] for c in rows], ['One'])
                # And only one set.
                self.assertEqual(len(self.saver.read(path)[0]['editions']), 1)

    # Scenario: make the FFmpeg command write to a folder that does not exist, so FFmpeg fails. The save must raise ValueError
    # ('could not write'), leave the file byte for byte unchanged and leave no temporary files. Failure means a failed
    # write can damage or litter a user's file.
    def test_an_ffmpeg_failure_or_a_wrong_result_changes_nothing(self):
        path = self.sound('opus')   # Ogg still goes through FFmpeg; MP3 and FLAC are written by chapter_sound
        before = saving.sha(path)
        # Keep the real command builder so the wrapper can start from it.
        real = chapter_save.sound_command

        # Wrapper: take the real command and replace its last item (the output path) with an impossible one.
        def broken(*arguments):
            command = real(*arguments)
            return command[:-1] + [str(self.folder / 'missing-folder' / 'x.flac')]
        # Use the broken builder inside the with-block only.
        with patch.object(chapter_save, 'sound_command', side_effect=broken):
            # The save must fail with that message.
            with self.assertRaisesRegex(ValueError, 'could not write'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: pretend the disk has 10 bytes free; the save must be refused with 'not enough room' before writing. Then
    # simulate a user stop (Cancelled) at three points: staging, the audio digest and publishing. Each must raise Cancelled and
    # leave the file unchanged and no temporary files. Failure means a low disk or a cancel can leave a half-written file.
    def test_no_room_is_refused_before_writing_and_a_stop_leaves_nothing(self):
        path = self.sound('opus')
        before = saving.sha(path)
        # disk_usage is replaced by a fake whose free space is 10 bytes (type() builds a tiny object with a free attribute).
        with patch.object(chapter_save.shutil, 'disk_usage', return_value=type('U', (), {'free': 10})()):
            with self.assertRaisesRegex(ValueError, 'not enough room'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        # (module, function) points at which a cancel is injected.
        for module, function in ((chapter_save, 'stage_sound'), (chapter_save, 'packet_digest'),
                                 (worker, 'trash_original_and_publish')):
            # That function now raises the cancel signal.
            with patch.object(module, function, side_effect=job_control.Cancelled()):
                with self.assertRaises(job_control.Cancelled):
                    self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='X'))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# IntoOutputsTests protects carrying an edited chapter list into a new file during a remux (D-119 to D-121): each output
# format must get what it can hold, the source must stay untouched, and an invalid list must stop the remux with nothing
# published. Skipped without FFmpeg and MKVToolNix.
class IntoOutputsTests(unittest.TestCase):
    @classmethod
    # Once per class: scratch folder, a rich MKV source (two sets, hidden and disabled chapters) built from a 6-second clip, an
    # output counter, and a patch that turns any worker dialog into a test failure.
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.source = fx.with_xml(cls.folder, fx.RICH, 'rich.mkv', source=fx.clip(cls.folder, 'b.mp4', seconds=6))
        cls.count = 0
        # No window may ever open from a test: any dialog the worker tries to show is a failure.
        # started here, stopped by the class cleanup below.
        patcher = patch.object(worker, 'dialog', side_effect=AssertionError('the worker tried to open a dialog'))
        patcher.start()
        cls.addClassCleanup(patcher.stop)

    # Helper: the rich sample with chapter 1 renamed and one chapter added at 3.5 s, ids filled in.
    def edited(self):
        document = chapters.from_matroska_xml(fx.RICH)
        document['editions'][0]['chapters'][0]['names'][0]['name'] = 'Edited opening'
        document['editions'][0]['chapters'].append(chapters.new_chapter(3_500_000_000, [name('Added chapter')]))
        chapters.fill_uids(document)
        return document

    # Helper: remux the rich source into a new numbered output of the given type with `document` as the edited chapters.
    # Returns (output path, progress lines the worker said).
    def remux(self, extension, document):
        IntoOutputsTests.count += 1
        output = self.folder / f'out{self.count}{extension}'
        # Collects the worker's progress lines.
        said = []
        worker.remux(self.source, output, said.append, edited_chapters=document)
        return output, said

    # Scenario: remux the rich source to MKV, MP4 and MOV with an edited list. MKV keeps both sets and every chapter; MP4 and
    # MOV keep one set without hidden and disabled chapters, starting at 0; the log must mention the edited chapters; the
    # source file must not change. Failure means edits are lost, or the wrong things are kept per format, or the source is touched.
    def test_an_edited_list_goes_into_each_output_format_and_the_source_is_untouched(self):
        # Hash of the source before any remux.
        before = saving.sha(self.source)
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, said = self.remux(extension, self.edited())
                # Read the chapters back from the output with the app's reader.
                read = chapter_files.read_document(output, fx.TOOLS)[0]
                names = [c['names'][0]['name'] for c in read['editions'][0]['chapters']]
                # MKV keeps everything: both sets and all four chapter names.
                if extension == '.mkv':
                    self.assertEqual(len(read['editions']), 2)           # everything is kept in MKV
                    self.assertEqual(names, ['Edited opening', 'Two hidden', 'Three disabled', 'Added chapter'])
                else:
                    self.assertEqual(len(read['editions']), 1)
                    self.assertEqual(names, ['Edited opening', 'Added chapter'])   # hidden and disabled left out
                    self.assertEqual(read['editions'][0]['chapters'][0]['start'], 0)
                # The worker told the user it used the edited chapters.
                self.assertTrue(any('edited chapters' in line for line in said))
        # The source is byte for byte the same.
        self.assertEqual(saving.sha(self.source), before)

    # Scenario: remux a file with two plain chapters to MP4 without passing edited chapters. They must come through as they
    # were. Failure means the new edited-chapters path broke the ordinary remux.
    def test_a_remux_without_edited_chapters_is_as_before(self):
        # An MKV with the two flat chapters (Intro, Main) from fx.FLAT.
        flat = media.add_text(fx.clip(self.folder, 'flat-src.mp4', seconds=6), self.folder / 'flat.mkv', chapters=fx.FLAT)
        output = self.folder / 'plain.mp4'
        # Remux with a progress function that ignores messages.
        worker.remux(flat, output, lambda _: None)
        # Chapter names read back from the MP4.
        names = [c['names'][0]['name'] for c in chapter_files.read_document(output, fx.TOOLS)[0]['editions'][0]['chapters']]
        self.assertEqual(names, ['Intro', 'Main'])

    # Scenario: make chapter 1's end 99 seconds (past the next chapter) and give chapter 2 the same start as chapter 1. The remux
    # must raise ValueError and publish no output file. Failure means an invalid chapter list can reach a finished file.
    def test_an_edited_list_with_an_error_stops_the_remux_with_nothing_published(self):
        # The edited list.
        document = self.edited()
        document['editions'][0]['chapters'][0]['end'] = 99 * NS   # beyond its own start and the next chapter's
        # Two chapters now share a start, a second error.
        document['editions'][0]['chapters'][1]['start'] = document['editions'][0]['chapters'][0]['start']
        # Output that must never appear.
        output = self.folder / 'never.mp4'
        with self.assertRaises(ValueError):
            # The remux refuses the list.
            worker.remux(self.source, output, lambda _: None, edited_chapters=document)
        # Nothing was published.
        self.assertFalse(output.exists())


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    unittest.main()
