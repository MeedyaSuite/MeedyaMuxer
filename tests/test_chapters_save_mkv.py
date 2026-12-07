# Saving chapters in MKV and WebM without a remux (package C3, D-119, D-120).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played."""
import copy
from pathlib import Path
import shutil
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


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SaveMkvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    def setUp(self):
        SaveMkvTests.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)

    def rich(self, name='rich.mkv', xml=fx.RICH):
        return fx.with_xml(self.folder, xml, name, source=self.base)

    def tops(self, document, edition=0):
        return document['editions'][edition]['chapters']

    def saved(self, path, change):
        self.saver.save(path, change)
        return self.saver.read(path)[0]

    # Region, script, Cantonese and Serbo-Croatian tags (LT0, measured refusals of 3 December 2026) ----------------
    def test_language_tags_with_region_script_yue_and_sh_save_and_read_back(self):
        # The new tag 'sr-Latn-RS' and 'es-419' and 'de-CH-1996' are checked in LT1 against the registry; here the
        # tags the app listed already, in the case the picker stored (lower case) and the proper case.
        wanted = {'en-ZA': 'en-ZA', 'en-za': 'en-ZA', 'zh-Hant-TW': 'zh-Hant-TW', 'zh-hant-tw': 'zh-Hant-TW',
                  'sr-latn': 'sr-Latn', 'es-419': 'es-419', 'yue': 'yue', 'sh': 'sh', 'hbs': 'sh'}
        for tag, expected in wanted.items():
            with self.subTest(tag=tag):
                path = self.rich(f'tag-{tag}.mkv')

                def change(document, tag=tag):
                    self.tops(document, 1)[0]['names'].append(name('Tagged', tag))
                document = self.saved(path, change)
                languages = [n['language'] for n in self.tops(document, 1)[0]['names']]
                self.assertIn(expected, languages)
                self.assertEqual(self.saver.leftovers(path), [])

    def test_a_webm_with_a_regional_tag_saves_and_keeps_only_the_code_and_country(self):
        # Measured with MKVToolNix 103.0 and 104.0: WebM keeps no ChapLanguageIETF, but mkvpropedit adds ChapterCountry.
        webm = self.folder / 'regional.webm'
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        def change(document):
            document['editions'].append(chapters.new_edition([chapters.new_chapter(0, [name('Tagged', 'en-ZA')])], True))
        document = self.saved(webm, change)
        entry = self.tops(document)[0]['names'][0]
        self.assertEqual(entry['language'], 'en')   # the region is kept only as a country; the script would go
        self.assertEqual(entry.get('country'), 'za')

    def test_the_legacy_code_follows_own_code_then_parent_then_und(self):
        self.assertEqual(chapters.iso_639_2('yue'), 'chi')
        self.assertEqual(chapters.iso_639_2('yue', terminologic=True), 'zho')
        self.assertEqual(chapters.iso_639_2('sh'), 'und')
        self.assertEqual(chapters.iso_639_2('hbs'), 'und')
        self.assertEqual(chapters.iso_639_2('en-ZA'), 'eng')
        self.assertEqual(chapters.case_tag('zh-hant-tw'), 'zh-Hant-TW')
        self.assertEqual(chapters.case_tag('hbs'), 'sh')
        self.assertEqual(chapters.case_tag('es-419'), 'es-419')

    # Adding and editing --------------------------------------------------------------------------------------
    def test_add_before_after_at_the_start_and_at_the_end(self):
        path = self.rich()
        before = saving.sha(path)

        def change(document):
            rows = self.tops(document, 1)
            rows.insert(0, chapters.new_chapter(0, [name('At start')]))
            rows.append(chapters.new_chapter(5 * NS, [name('At end')]))
            rows.insert(2, chapters.new_chapter(2 * NS, [name('After')]))
        document = self.saved(path, change)
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document, 1)],
                         ['At start', 'Second set', 'After', 'At end'])
        self.assertEqual(len(self.tops(document)), 3)   # the first set is as it was
        self.assertNotEqual(saving.sha(path), before)
        self.assertEqual(saving.sha(self.saver.trash / f'1-{path.name}'), before)  # the original, untouched, in the Trash
        self.assertEqual(self.saver.leftovers(path), [])

    def test_edit_a_time_a_name_and_add_a_second_language(self):
        path = self.rich()

        def change(document):
            chapter = self.tops(document, 1)[0]
            chapter['start'] = 700_000_000
            chapter['names'][0]['name'] = 'Renamed'
            chapter['names'].append(name('Deuxième', 'fr'))
            chapter['names'].append(name('Zweiter', 'de'))
        document = self.saved(path, change)
        chapter = self.tops(document, 1)[0]
        self.assertEqual(chapter['start'], 700_000_000)
        self.assertEqual([(n['name'], n['language']) for n in chapter['names']],
                         [('Renamed', 'en'), ('Deuxième', 'fr'), ('Zweiter', 'de')])

    def test_add_a_sub_chapter_and_an_edition_and_they_round_trip_exactly(self):
        path = self.rich()
        intended = {}

        def change(document):
            self.tops(document)[0]['children'].append(chapters.new_chapter(1_500_000_000, [name('Deeper')],
                                                                         end=1_700_000_000))
            deep = self.tops(document)[0]['children'][0]
            deep['children'].append(chapters.new_chapter(1_250_000_000, [name('Deepest')], end=1_300_000_000))
            chapters.sort_chapters(self.tops(document))
            new = chapters.new_edition([chapters.new_chapter(0, [name('Third set')])])
            new['names'] = [name('Director', 'en')]
            document['editions'].append(new)
            chapters.fill_uids(document)
            intended['document'] = copy.deepcopy(document)
        document = self.saved(path, change)
        self.assertEqual(len(document['editions']), 3)
        self.assertEqual(document, self.normalised(intended['document']))
        self.assertEqual(sum(e['default'] for e in document['editions']), 1)
        self.assertEqual(document['editions'][2]['names'], [name('Director', 'en')])
        again = subprocess.run([fx.MKVEXTRACT, str(path), 'chapters', '-'], capture_output=True, text=True).stdout
        self.assertEqual(again.count('<EditionEntry>'), 3)

    def normalised(self, document):
        """What reading the intended document back should give: the document through the XML it is written as."""
        return chapters.from_matroska_xml(chapters.export_xml(document).encode())

    def test_duplicate_an_edition_and_a_chapter_generate_renumber_shift_stretch(self):
        path = self.rich()

        def change(document):
            run = worker_modify
            document = run(document, action='duplicate-edition', edition=0)
            document = run(document, action='duplicate-chapter', edition=1, path=[0])
            document['editions'][1]['chapters'][1]['start'] += 50_000_000  # a copy needs its own time
            document = run(document, action='generate', edition=0, path=[0], parts=2, pattern='Part {n}', language='en')
            document = run(document, action='renumber', edition=0, path=[0])
            document = run(document, action='shift', edition=2, offsetMs=100)
            document = run(document, action='stretch', edition=2, factor='1/2')
            self.document = document

        def worker_modify(document, **job):
            return chapter_files.modify_job({'document': document, **job})['document']

        saved = self.saver.read(path)[0]
        change(saved)
        job = {'source': str(path), 'document': self.document, 'revision': chapter_files.revision(path),
               'replaceOriginal': True}
        with patch.object(worker, 'trash_original', side_effect=self.saver.fake_trash), patch('builtins.print'):
            worker.save_chapters(job, self.saver.tools)
        document = self.saver.read(path)[0]
        self.assertEqual(len(document['editions']), 3)
        self.assertEqual(len({e['uid'] for e in document['editions']}), 3)
        self.assertEqual(self.tops(document, 1)[0]['names'], self.tops(document, 1)[1]['names'])
        self.assertNotEqual(self.tops(document, 1)[0]['uid'], self.tops(document, 1)[1]['uid'])
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document)[0]['children']][:2], ['Chapter 1', 'Chapter 2'])
        self.assertEqual(self.tops(document, 2)[0]['start'], round((500_000_000 + 100_000_000) / 2))  # the second set, 0.5 s, after the copy

    def test_delete_all_chapters(self):
        path = self.rich()
        document = self.saved(path, lambda d: d['editions'].clear())
        self.assertEqual(document['editions'], [])
        self.assertEqual(subprocess.run([fx.MKVEXTRACT, str(path), 'chapters', '-'], capture_output=True).stdout.strip(),
                         b'')

    def test_a_webm_is_saved_the_same_way(self):
        webm = self.folder / 'clip.webm'
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        def change(document):
            document['editions'].append(chapters.new_edition([chapters.new_chapter(0, [name('Only')]),
                                                              chapters.new_chapter(NS, [name('Nested parent')])], True))
            self.tops(document)[1]['children'].append(chapters.new_chapter(NS + 1, [name('Nested', 'fr')]))
        document = self.saved(webm, change)
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document)], ['Only', 'Nested parent'])
        self.assertEqual(self.tops(document)[1]['children'][0]['names'][0], name('Nested', 'fr'))
        self.assertEqual(self.tops(document)[0]['names'][0]['language'], 'en')  # English is WebM's default language
        self.assertEqual(self.saver.read(webm)[1]['format'], 'webm')

    def test_a_webm_refuses_hidden_chapters_because_it_cannot_hold_the_flag(self):
        webm = self.folder / 'flags.webm'
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        def change(document):
            chapter = chapters.new_chapter(0, [name('Hid')])
            chapter['hidden'] = True
            document['editions'].append(chapters.new_edition([chapter], True))
        with self.assertRaisesRegex(ValueError, 'WebM file cannot hold'):
            self.saver.save(webm, change)

    # Safety -------------------------------------------------------------------------------------------------
    def test_everything_else_in_the_file_is_unchanged(self):
        path = self.rich()
        tags = self.folder / 'tags.xml'
        tags.write_text('<?xml version="1.0"?><Tags><Tag><Targets/><Simple><Name>TITLE</Name><String>Kept</String>'
                        '</Simple></Tag></Tags>')
        picture = self.folder / 'cover.jpg'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=16x16', '-frames:v', '1', picture)
        subprocess.run([fx.MKVPROPEDIT, str(path), '--tags', f'global:{tags}', '--add-attachment', str(picture)],
                       check=True, capture_output=True)
        before = chapter_save.identification(path, fx.TOOLS)
        digest = chapter_save.packet_digest(path, fx.TOOLS)
        self.saved(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Changed')))
        self.assertEqual(chapter_save.identification(path, fx.TOOLS), before)
        self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)
        self.assertEqual(len(before['attachments']), 1)

    def test_a_same_file_ordered_set_is_saved_in_its_stored_order(self):
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        before = self.saver.read(path)[0]['editions'][0]
        self.assertFalse(before['readOnly'])
        document = self.saved(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        saved = document['editions'][0]
        self.assertTrue(saved['ordered'])
        self.assertEqual([c['names'][0]['name'] for c in saved['chapters']], ['Part B2', 'Part A'])
        self.assertEqual([c['start'] for c in saved['chapters']], [2 * NS, 0])

    def test_a_linked_ordered_set_stays_byte_identical_while_another_set_is_edited(self):
        path = self.rich('ordered.mkv', fx.LINKED)
        original = self.saver.read(path)[0]['editions'][0]
        self.assertTrue(original['readOnly'])
        document = self.saved(path, lambda d: d['editions'][1]['chapters'][0]['names'][0].update(name='Edited'))
        self.assertEqual(document['editions'][0]['raw'], original['raw'])
        self.assertEqual(document['editions'][1]['chapters'][0]['names'][0]['name'], 'Edited')

    def test_a_sub_chapter_outside_its_parent_blocks_the_save_and_changes_nothing(self):
        path = self.rich()
        before = saving.sha(path)

        def change(document):
            self.tops(document)[0]['children'][0]['end'] = 9 * NS
        with self.assertRaisesRegex(ValueError, 'inside its parent'):
            self.saver.save(path, change)
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])
        self.assertEqual(list(self.saver.trash.iterdir()), [])

    # WP-5 of #392: the saved editions are read back and compared with what was meant to be written ----------------
    def test_a_tampered_ordered_edition_is_refused_and_the_original_is_kept(self):
        # The writer is fed chapter XML whose second range starts 1 nanosecond late; the read-back must catch it.
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        before = saving.sha(path)
        real = chapters.export_xml

        def tampered(document):
            return real(document).replace('00:00:00.000000000', '00:00:00.000000001', 1)
        with patch.object(chapters, 'export_xml', tampered):
            with self.assertRaisesRegex(ValueError, 'start time.*Nothing was changed'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])
        self.assertEqual(list(self.saver.trash.iterdir()), [])

    def test_a_good_ordered_save_reads_back_with_the_same_ids_flags_and_exact_times(self):
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        document = self.saved(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        edition = document['editions'][0]
        self.assertTrue(edition['ordered'])
        self.assertEqual(edition['uid'], 9001)
        self.assertEqual([(c['uid'], c['start'], c['end']) for c in edition['chapters']],
                         [(9101, 2 * NS, 4 * NS), (9102, 0, 2 * NS)])
        self.assertTrue(document['editions'][1]['default'])

    def test_verify_editions_names_each_kind_of_difference(self):
        from xml.etree import ElementTree
        base = fx.ORDERED_SWAPPED
        root = lambda text: ElementTree.fromstring(text)
        chapter_save.verify_editions(root(base), root(base))
        cases = {
            'different ID': base.replace('<EditionUID>9001', '<EditionUID>9005'),
            'ordered setting': base.replace('<EditionFlagOrdered>1', '<EditionFlagOrdered>0'),
            'default setting': base.replace('<EditionFlagDefault>0', '<EditionFlagDefault>1', 1),
            'hidden setting': base.replace('<EditionFlagHidden>0', '<EditionFlagHidden>1', 1),
            'end time': base.replace('00:00:04.000000000', '00:00:03.999999999'),
            'different names': base.replace('Part A', 'Part Z'),
            'links to a different': base.replace('<ChapterUID>9102</ChapterUID>', '<ChapterUID>9102</ChapterUID>'
                                                 '<ChapterSegmentUID>00112233445566778899aabbccddeeff</ChapterSegmentUID>'),
            'holds 1 chapters': base.replace(base[base.index('<ChapterAtom>', base.index('Part B') ):
                                                   base.index('</ChapterAtom>', base.index('Part A')) + 14], ''),
        }
        for expected, changed in cases.items():
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected + '.*Nothing was changed'):
                    chapter_save.verify_editions(root(base), root(changed))
        with self.assertRaisesRegex(ValueError, '1 chapter sets but 2'):
            chapter_save.verify_editions(root(base), root(base[:base.index('<EditionEntry>', 60) ] + '</Chapters>'))

    def test_refused_without_the_agreement_or_after_the_file_changed(self):
        path = self.rich()
        with self.assertRaisesRegex(ValueError, 'replaces the file'):
            self.saver.save(path, lambda d: None, replace=False)
        document, info = self.saver.read(path)
        with open(path, 'ab') as file:
            file.write(b'\0')
        job = {'source': str(path), 'document': document, 'revision': info['revision'], 'replaceOriginal': True}
        with self.assertRaisesRegex(ValueError, 'changed while'):
            worker.save_chapters(job, self.saver.tools)

    def test_a_full_copy_without_room_is_refused_before_writing(self):
        path = self.rich()
        before = saving.sha(path)
        with patch.object(chapter_save, 'clone', return_value=False), \
                patch.object(chapter_save.shutil, 'disk_usage', return_value=type('U', (), {'free': 1000})()):
            with self.assertRaisesRegex(ValueError, 'not enough room'):
                self.saver.save(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('X')))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_a_full_copy_is_made_when_the_drive_cannot_clone(self):
        path = self.rich()
        with patch.object(chapter_save, 'clone', return_value=False):
            document = self.saved(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Copied')))
        self.assertEqual(self.tops(document)[0]['names'][0]['name'], 'Copied')

    def test_stopping_at_every_stage_leaves_the_original_untouched_and_nothing_behind(self):
        path = self.rich()
        before = saving.sha(path)
        stages = ((chapter_save, 'staged_copy'), (chapter_save, 'run_tool'), (chapter_save, 'packet_digest'),
                  (worker, 'trash_original_and_publish'))
        for module, function in stages:
            with self.subTest(stage=function):
                with patch.object(module, function, side_effect=job_control.Cancelled()):
                    with self.assertRaises(job_control.Cancelled):
                        self.saver.save(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Stop')))
                self.assertEqual(saving.sha(path), before)
                self.assertEqual(self.saver.leftovers(path), [])

    def test_the_command_line_saves_and_reports(self):
        path = self.rich()
        document, info = self.saver.read(path)
        self.tops(document)[0]['names'][0]['name'] = 'Via the command'
        job = {'source': str(path), 'document': document, 'revision': info['revision']}
        import json
        script = Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py'
        env = {'PATH': '/opt/homebrew/bin:/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder)}
        refused = subprocess.run([sys.executable, str(script), '--save-chapters', json.dumps(job)], capture_output=True,
                                 text=True, env=env)
        self.assertEqual(refused.returncode, 1)
        self.assertIn('replaces the file', refused.stderr)
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][0]['names'][0]['name'], 'One')


if __name__ == '__main__':
    unittest.main()
