# The chapter model, reading, checks and exact frame times (package C1, D-119, D-120, D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix. Nothing is played and no app is launched."""
from fractions import Fraction
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapters
import loss_items
import media_fixtures as media

NS = chapters.NS


class ModelTests(unittest.TestCase):
    def test_matroska_xml_round_trips_every_field(self):
        document = chapters.from_matroska_xml(fx.RICH)
        first = document['editions'][0]
        self.assertEqual([e['uid'] for e in document['editions']], [1111, 2222])
        self.assertTrue(first['default'] and not document['editions'][1]['default'])
        self.assertEqual(first['names'], [{'name': 'Main cut', 'language': 'en'}])
        one = first['chapters'][0]
        self.assertEqual((one['start'], one['end']), (NS, 2 * NS))
        self.assertEqual([n['language'] for n in one['names']], ['en', 'fr'])
        self.assertEqual(one['children'][0]['start'], 1_200_000_000)
        self.assertEqual(one['children'][0]['names'][0]['language'], 'en')  # from the three-letter code
        self.assertTrue(first['chapters'][1]['hidden'])
        self.assertFalse(first['chapters'][2]['enabled'])
        again = chapters.from_matroska_xml(chapters.matroska_xml_text(document))
        self.assertEqual(again, document)

    def test_exactly_one_set_is_written_as_default(self):
        document = chapters.from_matroska_xml(fx.RICH)
        for edition in document['editions']:
            edition['default'] = True
        written = chapters.to_matroska_xml(document)
        self.assertEqual([e.findtext('EditionFlagDefault') for e in written.findall('EditionEntry')], ['1', '0'])
        for edition in document['editions']:
            edition['default'] = False
        written = chapters.to_matroska_xml(document)
        self.assertEqual([e.findtext('EditionFlagDefault') for e in written.findall('EditionEntry')], ['1', '0'])

    def test_an_ordered_set_with_a_segment_link_is_read_only_and_written_back_unchanged(self):
        document = chapters.from_matroska_xml(fx.LINKED)
        ordered, plain = document['editions']
        self.assertTrue(ordered['readOnly'] and ordered['ordered'])
        self.assertIn('links to other files', ordered['readOnlyReason'])
        self.assertFalse(plain['readOnly'])
        plain['chapters'][0]['names'][0]['name'] = 'Changed'
        written = chapters.to_matroska_xml(document)
        first = written.findall('EditionEntry')[0]
        self.assertEqual(first.findtext('EditionFlagOrdered'), '1')
        self.assertEqual(first.findtext('ChapterAtom/ChapterDisplay/ChapterString'), 'Part A')
        self.assertEqual(written.findall('EditionEntry')[1].findtext('ChapterAtom/ChapterDisplay/ChapterString'),
                         'Changed')

    def test_a_same_file_ordered_set_is_editable_keeps_its_order_and_its_flag(self):
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        ordered, plain = document['editions']
        self.assertTrue(ordered['ordered'])
        self.assertFalse(ordered['readOnly'])
        self.assertIsNone(ordered['raw'])
        self.assertEqual([c['names'][0]['name'] for c in ordered['chapters']], ['Part B', 'Part A'])
        ordered['chapters'][0]['names'][0]['name'] = 'Changed'
        written = chapters.to_matroska_xml(document).findall('EditionEntry')[0]
        self.assertEqual(written.findtext('EditionFlagOrdered'), '1')
        self.assertEqual([a.findtext('ChapterDisplay/ChapterString') for a in written.findall('ChapterAtom')],
                         ['Changed', 'Part A'])

    def test_the_checks_use_the_ordered_rules_for_an_ordered_set(self):
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        codes = [p['code'] for p in chapters.check(document, 'mkv', duration=10 * 10 ** 9)]
        # The same start and overlap rules of a simple set do not apply; a play list in out-of-time order is fine.
        self.assertNotIn('overlap', codes)
        self.assertNotIn('same-start', codes)
        document['editions'][0]['chapters'][0]['end'] = None
        problems = chapters.check(document, 'mkv', duration=10 * 10 ** 9)
        self.assertTrue(any(p['code'].startswith('ordered-') or p['level'] == 'error' for p in problems))
        self.assertTrue(any(p.get('edition') == 0 and p['level'] == 'error' for p in problems))

    def test_an_ordered_set_is_never_the_plain_list_and_is_named_as_lost(self):
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        rows, _ = chapters.plain_list(document, 'mp4')
        self.assertEqual([names['eng'] if 'eng' in names else list(names.values())[0] for _, _, names in rows], ['Plain'])
        phrases, _ = chapters.losses_for(document, 'mp4')
        self.assertTrue(any(p.startswith('chapter ordered:') for p in phrases))
        self.assertEqual(loss_items.classify(next(p for p in phrases if p.startswith('chapter ordered:')))[0],
                         'chapter-ordered')
        # Only ordered sets: nothing can be written as plain marks.
        document['editions'].pop()
        self.assertEqual(chapters.plain_list(document, 'mp4')[0], [])
        self.assertEqual(sum(p.startswith('chapter ordered:') for p in chapters.losses_for(document, 'mp3')[0]), 1)
        # A Matroska output keeps it.
        self.assertEqual(chapters.losses_for(document, 'mkv')[0], [])

    def test_segment_links_make_a_set_read_only(self):
        xml = fx.RICH.replace('<ChapterUID>201</ChapterUID>',
                              '<ChapterUID>201</ChapterUID><ChapterSegmentUID>00112233445566778899aabbccddeeff'
                              '</ChapterSegmentUID>')
        edition = chapters.from_matroska_xml(xml)['editions'][1]
        self.assertTrue(edition['readOnly'])
        self.assertEqual(edition['chapters'][0]['segmentUid'], '00112233445566778899aabbccddeeff')

    def test_unknown_elements_survive(self):
        xml = fx.RICH.replace('<ChapterUID>101</ChapterUID>', '<ChapterUID>101</ChapterUID><ChapterSkipType>1'
                              '</ChapterSkipType>')
        document = chapters.from_matroska_xml(xml)
        self.assertEqual(len(document['editions'][0]['chapters'][0]['extra']), 1)
        written = chapters.to_matroska_xml(document)
        self.assertEqual(written.find('EditionEntry/ChapterAtom/ChapterSkipType').text, '1')

    def test_bad_xml_is_a_plain_value_error(self):
        for bad in (b'<Chapters><EditionEntry>', b'<Other/>', b'not xml at all',
                    b'<!DOCTYPE x [<!ENTITY a "b">]><Chapters/>',
                    b'<Chapters><EditionEntry><ChapterAtom/></EditionEntry></Chapters>',
                    b'<Chapters><EditionEntry><ChapterAtom><ChapterTimeStart>soon</ChapterTimeStart></ChapterAtom>'
                    b'</EditionEntry></Chapters>'):
            with self.assertRaises(ValueError, msg=bad):
                chapters.from_matroska_xml(bad)
        self.assertEqual(chapters.from_matroska_xml(b'')['editions'], [])

    def test_times(self):
        self.assertEqual(chapters.parse_time('1:02:03.5'), (3723 * NS) + 500_000_000)
        self.assertEqual(chapters.parse_time('00:00:01.000000001'), NS + 1)
        self.assertEqual(chapters.format_time(3_723_500_000_000), '1:02:03.500')
        self.assertEqual(chapters.matroska_time(NS + 5), '00:00:01.000000005')
        for bad in ('', '5', '1:99', '1:2:3:4', 'x'):
            with self.assertRaises(ValueError):
                chapters.parse_time(bad)

    def test_languages_from_the_apps_list(self):
        self.assertTrue(chapters.valid_language('en-GB'))
        self.assertTrue(chapters.valid_language('und'))
        self.assertFalse(chapters.valid_language('xx-nonsense'))
        self.assertEqual(chapters.iso_639_2('fr'), 'fre')
        self.assertEqual(chapters.iso_639_2('fr', terminologic=True), 'fra')
        self.assertEqual(chapters.iso_639_2('en-GB'), 'eng')
        self.assertEqual(chapters.iso_639_2('agq'), 'und')
        self.assertEqual(chapters.tag_from_iso('fre'), 'fr')
        self.assertEqual(chapters.tag_from_iso('fra'), 'fr')

    def test_uids_are_kept_and_new_ones_do_not_clash(self):
        document = chapters.from_matroska_xml(fx.RICH)
        chapters.fill_uids(document)
        self.assertEqual(document['editions'][0]['uid'], 1111)
        document['editions'][1]['chapters'].append(chapters.new_chapter(NS, [{'name': 'x', 'language': 'en'}]))
        chapters.fill_uids(document)
        uids = [u for u in chapters.used_uids(document)]
        self.assertEqual(len(uids), 2 + 6)
        self.assertNotIn(0, uids)


class CheckTests(unittest.TestCase):
    def doc(self, *chapters_):
        edition = chapters.new_edition(list(chapters_), default=True, uid=1)
        return {'origin': 'mkv', 'editions': [edition]}

    def ch(self, start, end=None, name='A', uid=None, children=(), **flags):
        chapter = chapters.new_chapter(start * NS // 10, [{'name': name, 'language': 'en'}] if name else [],
                                       uid if uid is not None else start + 10,
                                       None if end is None else end * NS // 10)
        chapter['children'] = list(children)
        chapter.update(flags)
        return chapter

    def codes(self, document, **keywords):
        return sorted({p['code'] for p in chapters.check(document, **keywords)})

    def test_a_clean_list_has_no_problems(self):
        self.assertEqual(self.codes(self.doc(self.ch(0, 10), self.ch(10, 20, 'B')), duration=30 * NS // 10), [])

    def test_each_error(self):
        self.assertIn('end-not-after-start', self.codes(self.doc(self.ch(5, 5))))
        self.assertIn('start-before-zero', self.codes(self.doc(self.ch(-5))))
        self.assertIn('start-after-end', self.codes(self.doc(self.ch(50)), duration=10 * NS // 10))
        self.assertIn('too-short', self.codes(self.doc(self.ch(0, 0.0001 * 10)) if False else
                                              self.doc({**self.ch(0), 'end': 1_000_000}), frame_ns=33_000_000))
        self.assertIn('same-start', self.codes(self.doc(self.ch(5, uid=1), self.ch(5, uid=2))))
        self.assertIn('no-name', self.codes(self.doc(self.ch(0, name=''))))
        self.assertIn('zero-uid', self.codes(self.doc(self.ch(0, uid=0))))
        self.assertIn('duplicate-uid', self.codes(self.doc(self.ch(0, uid=7), self.ch(10, uid=7))))
        self.assertIn('empty-edition', self.codes(self.doc()))
        bad_language = self.ch(0)
        bad_language['names'][0]['language'] = 'zz-nope'
        self.assertIn('bad-language', self.codes(self.doc(bad_language)))
        twice = self.ch(0)
        twice['names'].append({'name': 'B', 'language': 'en'})
        self.assertIn('duplicate-language', self.codes(self.doc(twice)))

    def test_overlap_is_an_error_for_mp4_and_a_warning_for_mkv(self):
        document = self.doc(self.ch(0, 30), self.ch(20, 40, 'B'))
        mkv = [p for p in chapters.check(document, 'mkv') if p['code'] == 'overlaps-next']
        mp4 = [p for p in chapters.check(document, 'mp4') if p['code'] == 'overlaps-next']
        self.assertEqual((mkv[0]['level'], mp4[0]['level']), ('warning', 'error'))
        self.assertEqual(mp4[0]['fix'], 'end-at-next-start')
        chapters.apply_fix(document, mp4[0])
        self.assertEqual(document['editions'][0]['chapters'][0]['end'], 20 * NS // 10)
        self.assertEqual(self.codes(document, output='mp4'), [])

    def test_a_nested_time_outside_its_parent_blocks_and_can_be_fitted(self):
        inside = self.ch(5, 15, 'in')
        outside = self.ch(15, 40, 'out', uid=77)
        document = self.doc(self.ch(0, 20, 'parent', children=[inside, outside]), self.ch(20, 30, 'next'))
        problems = chapters.check(document, 'mkv')
        found = [p for p in problems if p['code'] == 'outside-parent']
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['level'], 'error')
        self.assertEqual(found[0]['path'], [0, 1])
        chapters.apply_fix(document, found[0])
        self.assertEqual(self.codes(document, output='mkv'), [])
        child = document['editions'][0]['chapters'][0]['children'][1]
        self.assertLessEqual(child['end'], 20 * NS // 10)

    def test_siblings_inside_a_parent_must_not_start_before_it(self):
        document = self.doc(self.ch(10, 30, children=[self.ch(5, 12, 'early')]))
        self.assertIn('outside-parent', self.codes(document))

    def test_unwritable_things_in_mp4_are_warnings_that_name_the_loss(self):
        rich = chapters.from_matroska_xml(fx.RICH)
        found = {p['code'] for p in chapters.check(rich, 'mp4')}
        self.assertTrue({'edition-left-out', 'nesting-left-out', 'hidden-left-out'} <= found)
        self.assertEqual({p['code'] for p in chapters.check(rich, 'mkv')} & {'edition-left-out', 'nesting-left-out'}, set())

    def test_the_name_it_fix_and_remove_edition(self):
        document = self.doc(self.ch(0, name=''), self.ch(10, name='B'))
        problem = [p for p in chapters.check(document) if p['code'] == 'no-name'][0]
        chapters.apply_fix(document, problem)
        self.assertEqual(document['editions'][0]['chapters'][0]['names'][0]['name'], 'Chapter 01')
        document['editions'].append(chapters.new_edition([], uid=9))
        problem = [p for p in chapters.check(document) if p['code'] == 'empty-edition'][0]
        chapters.apply_fix(document, problem)
        self.assertEqual(len(document['editions']), 1)

    def test_new_uid_fix_and_snap_to_frame(self):
        document = self.doc(self.ch(0, uid=7), self.ch(10, uid=7))
        problem = [p for p in chapters.check(document) if p['code'] == 'duplicate-uid'][0]
        chapters.apply_fix(document, problem)
        self.assertEqual(self.codes(document), [])
        document = self.doc({**self.ch(0), 'start': 50_000_000})
        frames = [0, 33_333_333, 66_666_667]
        problem = [p for p in chapters.check(document, frame_times=frames) if p['code'] == 'not-on-a-frame'][0]
        chapters.apply_fix(document, problem, frames)
        self.assertEqual(document['editions'][0]['chapters'][0]['start'], 33_333_333)

    def test_more_than_255_chapters_warns_for_mp4_only(self):
        many = [self.ch(number * 10, uid=number + 1) for number in range(300)]
        self.assertIn('too-many-for-nero', self.codes(self.doc(*many), output='mp4'))
        self.assertNotIn('too-many-for-nero', self.codes(self.doc(*many), output='mkv'))

    def test_loss_phrases_for_each_output(self):
        rich = chapters.from_matroska_xml(fx.RICH)
        phrases, notes = chapters.losses_for(rich, 'mp4')
        self.assertEqual(sum(p.startswith('chapter set ') for p in phrases), 1)
        self.assertEqual(sum(p.startswith('chapter nesting:') for p in phrases), 1)
        self.assertTrue(any(p.startswith('chapter hidden:') for p in phrases))
        self.assertIn('chapter IDs not kept', phrases)
        self.assertFalse(any(p.startswith('chapter languages:') for p in phrases))  # French is held (D-121)
        self.assertTrue(any('first chapter started' in n for n in notes))
        phrases, _ = chapters.losses_for(rich, 'mp3')
        self.assertTrue(any(p.startswith('chapter languages:') for p in phrases))
        self.assertEqual(chapters.losses_for(rich, 'mkv'), ([], []))

    def test_regional_variants_are_kept_in_mp4_and_only_true_duplicates_are_left_out(self):
        # D-124: the elng box tells en and en-US apart, so both are kept; the same tag in another case is a duplicate.
        document = self.doc(self.ch(0))
        document['origin'] = 'mp4'
        document['editions'][0]['chapters'][0]['names'] = [
            {'name': 'Colour', 'language': 'en'}, {'name': 'Color', 'language': 'en-US'}]
        phrases, _ = chapters.losses_for(document, 'mp4')
        self.assertEqual(phrases, [])   # both are kept: the plain track is found by its own locale (D-125)
        rows, languages = chapters.plain_list(document, 'mp4')
        self.assertEqual(languages, ['en', 'en-US'])
        self.assertEqual(rows[0][2], {'en': 'Colour', 'en-US': 'Color'})
        # the same tag in another case is the same language: the document check refuses two of them in one chapter
        document['editions'][0]['chapters'][0]['names'].append({'name': 'Again', 'language': 'en-us'})
        codes = [problem['code'] for problem in chapters.check(document, output='mp4')]
        self.assertIn('duplicate-language', codes)

    def detail(self, document, output):
        return [p for p in chapters.losses_for(document, output)[0] if p.startswith('chapter language detail:')]

    def test_language_detail_loss_items_for_webm_and_sound_formats(self):
        document = self.doc(self.ch(0), self.ch(5))
        document['editions'][0]['chapters'][0]['names'] = [{'name': 'One', 'language': 'en-ZA'}]
        document['editions'][0]['chapters'][1]['names'] = [{'name': 'Two', 'language': 'en-ZA'}]
        phrases = self.detail(document, 'webm')
        self.assertEqual(phrases, ['chapter language detail: the tag en-ZA is kept only as the code eng and the country ZA'])
        self.assertEqual(chapters.losses_for(document, 'mkv'), ([], []))
        for output in ('mp3', 'flac', 'ogg'):
            phrases = self.detail(document, output)
            self.assertEqual(phrases, ['chapter language detail: the language en-ZA of 2 chapter name(s) is not kept'],
                             output)
        phrases = self.detail(document, 'mp4')
        self.assertEqual(phrases, [])
        # und loses nothing anywhere; a plain en still loses its language in a format with no language field
        for chapter in document['editions'][0]['chapters']:
            chapter['names'][0]['language'] = 'und'
        for output in ('webm', 'mp3', 'flac', 'ogg', 'mp4'):
            self.assertEqual(self.detail(document, output), [], output)
        document['editions'][0]['chapters'][0]['names'][0]['language'] = 'en'
        self.assertEqual(self.detail(document, 'webm'), [])   # en is fully kept as eng
        self.assertEqual(len(self.detail(document, 'flac')), 1)

    def test_says_more_than_its_code(self):
        for tag in ('en-ZA', 'zh-Hant-TW', 'yue', 'sh', 'hbs', 'es-419', 'x-private', 'en-Latn'):
            self.assertTrue(chapters.says_more(tag), tag)
        for tag in ('en', 'fr', 'und', 'fil', 'haw', 'he', 'zh', 'sr'):
            self.assertFalse(chapters.says_more(tag), tag)

    def test_modifications(self):
        document = chapters.from_matroska_xml(fx.RICH)
        edition = document['editions'][0]
        chapters.shift_times(edition['chapters'], 500_000_000)
        self.assertEqual(edition['chapters'][0]['start'], 1_500_000_000)
        self.assertEqual(edition['chapters'][0]['children'][0]['start'], 1_700_000_000)
        chapters.stretch_times(edition['chapters'], Fraction(2))
        self.assertEqual(edition['chapters'][0]['start'], 3_000_000_000)
        parent = chapters.new_chapter(0, [{'name': 'P', 'language': 'en'}], 5, 10 * NS)
        chapters.generate_sub_chapters(parent, parts=4, pattern='Part {n}', language='en', used={5})
        self.assertEqual([c['start'] for c in parent['children']], [0, 2_500_000_000, 5 * NS, 7_500_000_000])
        self.assertEqual(parent['children'][-1]['end'], 10 * NS)
        chapters.renumber(parent['children'], 'Chapter {nn}')
        self.assertEqual(parent['children'][1]['names'][0]['name'], 'Chapter 02')
        with self.assertRaises(ValueError):
            chapters.generate_sub_chapters(chapters.new_chapter(0), parts=2)
        clone = chapters.duplicate(edition, chapters.used_uids(document))
        self.assertNotEqual(clone['uid'], edition['uid'])
        self.assertTrue(chapters.used_uids({'editions': [clone]}).isdisjoint(chapters.used_uids({'editions': [edition]})))

    def test_resolving_times(self):
        document = self.doc(self.ch(0))
        document['editions'][0]['chapters'][0]['start'] = {'ms': 1500}
        document['editions'][0]['chapters'][0]['end'] = {'frame': 3}
        chapters.resolve_times(document, lambda number: number * 100)
        self.assertEqual(document['editions'][0]['chapters'][0]['start'], 1_500_000_000)
        self.assertEqual(document['editions'][0]['chapters'][0]['end'], 300)
        document['editions'][0]['chapters'][0]['start'] = {'frame': 1}
        with self.assertRaises(ValueError):
            chapters.resolve_times(document, None)
        document['editions'][0]['chapters'][0]['start'] = 'later'
        with self.assertRaises(ValueError):
            chapters.resolve_times(document, None)


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.rich = fx.with_xml(cls.folder, fx.RICH)

    def test_reading_an_mkv_with_sets_nesting_languages_and_flags(self):
        document, info = chapter_files.read_document(self.rich, fx.TOOLS)
        self.assertEqual(info['format'], 'mkv')
        self.assertTrue(info['hasVideo'])
        self.assertAlmostEqual(info['duration'] / NS, 4.0, delta=0.1)
        self.assertEqual(len(document['editions']), 2)
        first = document['editions'][0]
        self.assertEqual(first['uid'], 1111)
        self.assertEqual(first['names'][0]['name'], 'Main cut')
        self.assertEqual([n['name'] for n in first['chapters'][0]['names']], ['One', 'Un'])
        self.assertEqual(first['chapters'][0]['children'][0]['names'][0]['name'], 'One-sub')
        self.assertTrue(first['chapters'][1]['hidden'])
        self.assertFalse(first['chapters'][2]['enabled'])
        self.assertEqual(document['origin'], 'mkv')

    def test_reading_a_linked_ordered_set_keeps_it_read_only_and_a_same_file_one_editable(self):
        mkv = fx.with_xml(self.folder, fx.LINKED, 'linked.mkv')
        document, info = chapter_files.read_document(mkv, fx.TOOLS)
        self.assertTrue(document['editions'][0]['readOnly'])
        self.assertTrue(chapter_files.inspect_job(mkv, fx.TOOLS)['info']['readOnly'])
        same = fx.with_xml(self.folder, fx.ORDERED, 'ordered.mkv')
        document, info = chapter_files.read_document(same, fx.TOOLS)
        self.assertTrue(document['editions'][0]['ordered'])
        self.assertFalse(document['editions'][0]['readOnly'])
        self.assertFalse(chapter_files.inspect_job(same, fx.TOOLS)['info']['readOnly'])
        job = {'document': document, 'action': 'sort', 'edition': 0, 'path': []}
        with self.assertRaisesRegex(ValueError, 'not sorted by time'):
            chapter_files.modify_job(job)

    def test_an_mkv_without_chapters_is_an_empty_document(self):
        plain = fx.clip(self.folder, 'plain.mkv')
        document, _ = chapter_files.read_document(plain, fx.TOOLS)
        self.assertEqual(document['editions'], [])

    def test_reading_mp4_mov_and_m4a_text_track_and_nero_list(self):
        for name in ('flat.mp4', 'flat.mov', 'flat.m4a'):
            with self.subTest(name=name):
                path = fx.flat_mp4(self.folder, name)
                document, info = chapter_files.read_document(path, fx.TOOLS)
                rows = document['editions'][0]['chapters']
                self.assertEqual([c['names'][0]['name'] for c in rows], ['Intro', 'Main'])
                self.assertEqual([c['start'] for c in rows], [0, 1_500_000_000])
                self.assertEqual(info['format'], name.split('.')[1])
                self.assertEqual(info['hasVideo'], name != 'flat.m4a')

    def test_mp4_with_only_a_nero_list_is_read(self):
        path = fx.flat_mp4(self.folder, 'nero.mp4')
        data = path.read_bytes()
        # Break the chapter track reference so that only the list remains: rename 'chap' to 'xhap'.
        patched = self.folder / 'nero-only.mp4'
        patched.write_bytes(data.replace(b'chap', b'xhap'))
        document, _ = chapter_files.read_document(patched, fx.TOOLS)
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['Intro', 'Main'])

    def test_reading_mp3_flac_and_opus(self):
        for extension, codec in (('mp3', 'libmp3lame'), ('flac', 'flac'), ('opus', 'libopus')):
            with self.subTest(extension=extension):
                target = self.folder / f'sound.{extension}'
                comments = []
                for number, (start, _, title) in enumerate(fx.FLAT, 1):
                    comments += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                                 '-metadata', f'CHAPTER{number:03d}NAME={title}']
                if extension == 'mp3':
                    fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', fx.flat_mp4(self.folder, 'for-mp3.mkv'
                           if False else 'for-mp3.mp4'), '-vn', '-map_chapters', '0', '-c:a', codec, target)
                else:
                    fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', fx.clip(self.folder, f'{extension}.mp4'),
                           '-vn', '-map_chapters', '-1', '-c:a', codec, *comments, target)
                document, info = chapter_files.read_document(target, fx.TOOLS)
                rows = document['editions'][0]['chapters']
                self.assertEqual([c['names'][0]['name'] for c in rows], ['Intro', 'Main'])
                self.assertEqual(rows[1]['start'], 1_500_000_000)
                self.assertFalse(info['hasVideo'])

    def test_files_that_are_not_what_they_say_are_refused_plainly(self):
        bad = self.folder / 'bad.mp4'
        bad.write_bytes(b'not a movie at all')
        with self.assertRaises(ValueError):
            chapter_files.read_document(bad, fx.TOOLS)
        notflac = self.folder / 'bad.flac'
        notflac.write_bytes(b'RIFFxxxx')
        with self.assertRaises(ValueError):
            chapter_files.read_document(notflac, fx.TOOLS)
        with self.assertRaises(ValueError):
            chapter_files.family('notes.txt')

    def test_the_read_command_output_is_json_with_the_expected_keys(self):
        result = json.loads(json.dumps(chapter_files.inspect_job(self.rich, fx.TOOLS)))
        self.assertEqual(set(result), {'document', 'info', 'problems', 'losses'})
        self.assertEqual(result['info']['format'], 'mkv')

    def test_check_job_resolves_frames_and_lists_losses(self):
        job = {'source': str(self.rich), 'output': 'mp4',
               'document': chapters.from_matroska_xml(fx.RICH)}
        job['document']['editions'][1]['chapters'][0]['start'] = {'frame': 15}
        result = chapter_files.check_job(job, fx.TOOLS)
        times = chapter_files.frame_times(self.rich, fx.TOOLS)
        self.assertEqual(result['document']['editions'][1]['chapters'][0]['start'], chapters.seconds_to_ns(times[15]))
        kinds = {item['kind'] for item in result['losses']}
        self.assertTrue({'chapter-sets', 'chapter-nesting', 'chapter-hidden', 'chapter-ids'} <= kinds)
        self.assertNotIn('chapter-languages', kinds)
        severities = {item['kind']: item['severity'] for item in result['losses']}
        self.assertEqual(severities['chapter-sets'], 'playback')
        self.assertEqual(severities['chapter-ids'], 'cosmetic')
        with self.assertRaises(ValueError):
            chapter_files.check_job({**job, 'output': 'avi'}, fx.TOOLS)
        with self.assertRaises(ValueError):
            chapter_files.check_job({'source': str(self.rich), 'document': {'editions': 'x'}}, fx.TOOLS)


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class FrameTimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def times(self, path):
        return chapter_files.frame_times(path, fx.TOOLS)

    def test_h264_with_b_frames_in_mp4_and_mkv(self):
        mp4 = fx.clip(self.folder, 'h264.mp4')
        times = self.times(mp4)
        self.assertEqual(len(times), 120)
        self.assertEqual(chapters.frame_time(times, 0), 0)
        self.assertEqual(chapters.frame_time(times, 1), round(NS / 30))
        self.assertEqual(chapters.frame_time(times, 90), 3 * NS)
        mkv = self.folder / 'h264.mkv'
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mp4, '-c', 'copy', mkv)
        self.assertEqual(self.times(mkv)[1], Fraction(33, 1000))  # Matroska's own clock is whole milliseconds

    @unittest.skipUnless(media.has_encoder('libx265'), 'x265 is needed')
    def test_hevc_at_23_976(self):
        times = self.times(fx.clip(self.folder, 'hevc.mp4', media.HEVC))
        self.assertEqual(chapters.frame_time(times, 1), round(Fraction(1001, 24000) * NS))
        self.assertEqual(chapters.frame_time(times, 24), round(Fraction(24 * 1001, 24000) * NS))

    def test_a_variable_frame_rate_clip(self):
        out = self.folder / 'vfr.mp4'
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
               '-vf', 'setpts=if(gt(N\\,30)\\,PTS+0.1/TB\\,PTS)', '-fps_mode', 'vfr', '-c:v', 'libx264', '-g', '30', out)
        times = self.times(out)
        gaps = sorted({times[i + 1] - times[i] for i in range(len(times) - 1)})
        self.assertGreater(len(gaps), 1)  # the rate really varies
        self.assertEqual(chapters.frame_time(times, 31) - chapters.frame_time(times, 30),
                         round((times[31] - times[30]) * NS))

    def test_a_picture_that_does_not_exist_is_refused(self):
        times = self.times(fx.clip(self.folder, 'few.mp4', seconds=1))
        with self.assertRaises(ValueError):
            chapters.frame_time(times, len(times))
        with self.assertRaises(ValueError):
            chapters.frame_time(times, -1)

    def test_a_file_without_pictures_has_no_frame_times(self):
        sound = self.folder / 'only.m4a'
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', sound)
        self.assertEqual(self.times(sound), [])


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class CommandTests(unittest.TestCase):
    """The worker's own command line, as the app calls it."""
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.rich = fx.with_xml(cls.folder, fx.RICH)

    def call(self, *arguments):
        script = Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py'
        return subprocess.run([sys.executable, str(script), *map(str, arguments)], capture_output=True, text=True,
                              env={'PATH': '/opt/homebrew/bin:/usr/bin:/bin', 'HOME': str(self.folder),
                                   'TMPDIR': str(self.folder)})

    def payload(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        line = [l for l in result.stdout.splitlines() if l.startswith('MEEDYA_CHAPTERS=')][0]
        return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))

    def test_read_check_modify_and_a_failure(self):
        read = self.payload(self.call('--read-chapters', self.rich))
        self.assertEqual(len(read['document']['editions']), 2)
        job = {'source': str(self.rich), 'document': read['document'], 'output': 'mov'}
        checked = self.payload(self.call('--check-chapters', json.dumps(job)))
        self.assertIn('chapter-sets', {item['kind'] for item in checked['losses']})
        shifted = self.payload(self.call('--modify-chapters', json.dumps(
            {'document': read['document'], 'action': 'shift', 'edition': 0, 'offsetMs': 250})))
        self.assertEqual(shifted['document']['editions'][0]['chapters'][0]['start'], 1_250_000_000)
        failed = self.call('--read-chapters', self.folder / 'missing.mkv')
        self.assertEqual(failed.returncode, 1)
        self.assertIn('does not exist', failed.stderr)
        bad = self.call('--check-chapters', '{"source": 5}')
        self.assertEqual(bad.returncode, 1)
        self.assertTrue(bad.stderr.startswith('Chapters:'))


if __name__ == '__main__':
    unittest.main()
