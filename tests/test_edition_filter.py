# Tests for Generate Edition from Chapter Filter (issue #392, D-239, D-240): rules, strategies, merge, UIDs, the job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Most tests are pure data (the plan's synthetic concert table). Two use a generated MKV and real MKVToolNix."""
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
import edition_filter as ef
import media_fixtures as media
import ordered_editions as oe

NOTE = '♫'


# A chapter with a name, exact nanosecond start and end, an optional nested list and an optional skip type.
def chap(uid, name, start, end, children=None, skip=None):
    # The model's own constructor, so the data has the production shape.
    item = chapters.new_chapter(start, [{'name': name, 'language': 'en'}], uid=uid, end=end)
    # Nested chapters.
    item['children'] = children or []
    # A skip type is kept as unknown XML, exactly as the reader keeps it.
    if skip is not None:
        item['extra'] = [f'<ChapterSkipType>{skip}</ChapterSkipType>', '<ChapterStringUID>keep-out</ChapterStringUID>']
    # The finished chapter.
    return item


# The plan's section 5.1 table (names are placeholders; times in whole nanoseconds, some off a frame).
def concert(closing_end=899_960_000_000, extra_top=None):
    # The nested songs of the medley.
    medley = chap(104, NOTE + ' Medley', 300_000_000_000, 540_250_000_000,
                  [chap(1041, NOTE + ' Brighter Day', 412_000_000_001, 455_999_999_999),
                   chap(1042, 'Band Introductions', 470_000_000_000, 500_000_000_000)])
    # The top level, in time order.
    tops = [chap(101, 'Opening', 0, 41_174_000_000),
            chap(102, NOTE + ' Song One', 41_174_000_000, 245_512_345_678),
            chap(103, 'Welcome and Prayer', 245_512_345_678, 300_000_000_000),
            medley,
            chap(105, 'Testimony', 540_250_000_000, 600_000_000_000),
            chap(106, NOTE + ' Song Three', 600_000_000_000, 812_345_678_901),
            chap(107, 'In Memoriam (credits)', 812_345_678_901, 845_000_000_000, skip=2),
            chap(108, NOTE + ' Closing Credits', 845_000_000_000, closing_end, skip=2)]
    # Extra top-level chapters some variants add.
    tops.extend(extra_top or [])
    # The default (not ordered) set, with a UID that no chapter uses.
    edition = chapters.new_edition(tops, default=True, uid=100)
    # A document with that one set.
    return {'origin': 'mkv', 'editions': [edition]}


SONGS = ef.builtin_presets()['songs']
SONGS_TOTAL = 711_894_024_579


# A request from the Songs preset with changes.
def request(**more):
    # The preset's rules and strategy, then the changes.
    base = {'rules': SONGS['rules'], 'strategy': SONGS['strategy'], 'cutInner': SONGS['cutInner']}
    # Apply the changes.
    base.update(more)
    # The finished request.
    return base


def rows(result):
    # (name, source start, source end, virtual start, virtual end) of each preview row.
    return [(r['name'], r['sourceStart'], r['sourceEnd'], r['virtualStart'], r['virtualEnd'])
            for r in result['preview']['rows']]


class SongsOnlyTests(unittest.TestCase):
    def test_outermost_gives_the_plans_table_and_exact_total(self):
        result = ef.generate(concert(), request())
        self.assertEqual(rows(result), [
            (NOTE + ' Song One', 41_174_000_000, 245_512_345_678, 0, 204_338_345_678),
            (NOTE + ' Medley', 300_000_000_000, 540_250_000_000, 204_338_345_678, 444_588_345_678),
            (NOTE + ' Song Three', 600_000_000_000, 812_345_678_901, 444_588_345_678, 656_934_024_579),
            (NOTE + ' Closing Credits', 845_000_000_000, 899_960_000_000, 656_934_024_579, 711_894_024_579)])
        totals = result['preview']['totals']
        self.assertEqual(totals['length'], SONGS_TOTAL)
        # The naive result would add Brighter Day's 43 999 999 998 ns a second time.
        self.assertNotEqual(totals['length'], 755_894_024_577)
        self.assertEqual(totals['count'], 4)
        # Brighter Day is listed as matched and not added; the memorial credits are simply left out.
        self.assertEqual([item['name'] for item in result['preview']['notAdded']], [NOTE + ' Brighter Day'])
        self.assertIn('inside', result['preview']['notAdded'][0]['reason'])
        self.assertIn('In Memoriam (credits)', [item['name'] for item in result['preview']['leftOut']])
        self.assertEqual(result['problems'], [])

    def test_the_edition_is_ordered_flat_with_explicit_ends_and_the_same_total_as_the_engine(self):
        result = ef.generate(concert(), request())
        edition = result['edition']
        self.assertTrue(edition['ordered'] and not edition['default'] and not edition['hidden'])
        self.assertEqual(edition['names'], [{'name': 'Songs Only', 'language': 'en'}])
        self.assertTrue(all(c['end'] is not None and c['children'] == [] and c['segmentUid'] is None
                            for c in edition['chapters']))
        line = oe.timeline(oe.playback_ranges(edition))
        self.assertEqual(oe.total_length(line), SONGS_TOTAL)
        self.assertEqual([(p.virtual_start, p.virtual_end) for p in line],
                         [(r['virtualStart'], r['virtualEnd']) for r in result['preview']['rows']])

    def test_source_document_is_not_changed_and_the_default_set_stays_default(self):
        document = concert()
        before = copy.deepcopy(document)
        ef.generate(document, request())
        self.assertEqual(document, before)

    def test_innermost_replaces_the_medley_by_brighter_day(self):
        result = ef.generate(concert(), request(strategy='innermost'))
        self.assertEqual(result['preview']['totals']['length'], 515_644_024_577)
        self.assertIn(NOTE + ' Brighter Day', [r[0] for r in rows(result)])
        self.assertNotIn(NOTE + ' Medley', [r[0] for r in rows(result)])

    def test_cut_inner_removes_only_the_unmatched_inner_part(self):
        result = ef.generate(concert(), request(cutInner=True))
        self.assertEqual(result['preview']['totals']['length'], 681_894_024_579)
        medley = [r for r in rows(result) if 'Medley' in r[0]]
        self.assertEqual([(r[0], r[1], r[2]) for r in medley],
                         [(NOTE + ' Medley (part 1)', 300_000_000_000, 470_000_000_000),
                          (NOTE + ' Medley (part 2)', 500_000_000_000, 540_250_000_000)])
        names = [entry['name'] for c in result['edition']['chapters'] for entry in c['names']]
        self.assertIn(NOTE + ' Medley (part 2)', names)

    def test_a_top_level_brighter_day_over_the_same_range_is_merged(self):
        top = chap(109, NOTE + ' Brighter Day', 412_000_000_001, 455_999_999_999)
        result = ef.generate(concert(extra_top=[top]), request())
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)
        self.assertEqual(len(result['preview']['rows']), 4)
        self.assertTrue(any('overlaps' in note for note in result['preview']['merged']))
        self.assertTrue(any('merged with' in reason for r in result['preview']['rows'] for reason in r['reasons']))

    def test_ranges_that_only_touch_stay_separate(self):
        document = {'origin': 'mkv', 'editions': [chapters.new_edition(
            [chap(1, NOTE + ' A', 0, 10), chap(2, NOTE + ' B', 10, 20)], default=True, uid=9)]}
        result = ef.generate(document, request())
        self.assertEqual(len(result['preview']['rows']), 2)
        self.assertEqual(result['preview']['merged'], [])

    def test_a_missing_end_is_refused_by_default_and_named(self):
        result = ef.generate(concert(closing_end=None), request())
        self.assertIsNone(result['edition'])
        self.assertEqual([p['code'] for p in result['problems']], ['generate-missing-end'])
        self.assertIn('Closing Credits', result['problems'][0]['message'])
        self.assertTrue(chapters.blocking(result['problems']))

    def test_a_missing_end_with_consent_uses_the_exact_end_of_the_file(self):
        file_end = 900_123_456_789
        result = ef.generate(concert(closing_end=None), request(workedOutEnds=True), duration=file_end)
        self.assertEqual(result['preview']['totals']['length'], 656_934_024_579 + (file_end - 845_000_000_000))
        self.assertTrue(any('worked out' in reason for r in result['preview']['rows'] for reason in r['reasons']))

    def test_worked_out_end_prefers_the_next_chapter_then_the_parent_then_the_file(self):
        parent = chap(1, 'Parent', 0, 100, [chap(2, NOTE + ' A', 10, None), chap(3, 'B', 40, 60)])
        document = {'origin': 'mkv', 'editions': [chapters.new_edition([parent], default=True, uid=9)]}
        found = ef.generate(document, request(workedOutEnds=True), duration=500)
        self.assertEqual(rows(found)[0][1:3], (10, 40))
        last = chap(4, NOTE + ' Last', 70, None)
        parent2 = chap(5, 'Parent2', 0, 90, [last])
        document2 = {'origin': 'mkv', 'editions': [chapters.new_edition([parent2], default=True, uid=9)]}
        self.assertEqual(rows(ef.generate(document2, request(workedOutEnds=True), duration=500))[0][1:3], (70, 90))
        top = chap(6, NOTE + ' Top', 70, None)
        document3 = {'origin': 'mkv', 'editions': [chapters.new_edition([top], default=True, uid=9)]}
        self.assertEqual(rows(ef.generate(document3, request(workedOutEnds=True), duration=500))[0][1:3], (70, 500))
        # No file length and nothing else to use: refused even with consent.
        self.assertIsNone(ef.generate(document3, request(workedOutEnds=True))['edition'])

    def test_override_always_leave_out_removes_the_chapter_and_what_is_inside_it(self):
        result = ef.generate(concert(), request(overrides={'104': 'exclude'}))
        self.assertEqual(result['preview']['totals']['length'], 471_644_024_579)

    def test_override_always_include_adds_a_chapter_the_rules_do_not_match(self):
        result = ef.generate(concert(), request(overrides={103: 'include'}))
        self.assertIn('Welcome and Prayer', [r[0] for r in rows(result)])
        self.assertIn('always included', result['preview']['rows'][1]['reasons'])

    def test_the_players_order_can_be_changed(self):
        result = ef.generate(concert(), request(order=[108, 102]))
        self.assertEqual([r[0] for r in rows(result)][:2], [NOTE + ' Closing Credits', NOTE + ' Song One'])
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)

    def test_names_default_flag_and_skip_type_are_copied_as_asked(self):
        names = [{'name': 'Songs', 'language': 'en'}, {'name': 'Chants', 'language': 'fr'}]
        result = ef.generate(concert(), request(names=names, default=True))
        self.assertEqual(result['edition']['names'], names)
        self.assertTrue(result['edition']['default'])
        closing = result['edition']['chapters'][-1]
        self.assertEqual(closing['extra'], ['<ChapterSkipType>2</ChapterSkipType>'])
        self.assertEqual(result['edition']['chapters'][0]['extra'], [])

    def test_every_name_and_language_of_the_source_chapter_is_copied(self):
        document = concert()
        document['editions'][0]['chapters'][1]['names'].append({'name': NOTE + ' Chanson Un', 'language': 'fr'})
        result = ef.generate(document, request())
        self.assertEqual(result['edition']['chapters'][0]['names'][1], {'name': NOTE + ' Chanson Un', 'language': 'fr'})


class UidTests(unittest.TestCase):
    def test_new_uids_are_fresh_nonzero_unique_and_never_a_source_uid(self):
        document = concert()
        result = ef.generate(document, request())
        uids = [result['edition']['uid']] + [c['uid'] for c in result['edition']['chapters']]
        self.assertEqual(len(set(uids)), len(uids))
        self.assertTrue(all(0 < uid < 2 ** 64 for uid in uids))
        self.assertFalse(set(uids) & chapters.used_uids(document))

    def test_new_uids_avoid_the_uids_that_tags_point_at(self):
        class Stub:
            # Offers the tag target first, then fresh numbers: the first offer must be refused.
            numbers = iter([7777, 8888, 9999, 1234, 2345, 3456, 4567])

            def getrandbits(self, count):
                return next(self.numbers)
        result = ef.generate(concert(), request(), tag_targets=[7777, 8888], rng=Stub())
        uids = [result['edition']['uid']] + [c['uid'] for c in result['edition']['chapters']]
        self.assertNotIn(7777, uids)
        self.assertNotIn(8888, uids)

    def test_used_uids_and_fill_uids_include_tag_targets(self):
        document = concert()
        self.assertEqual(chapters.used_uids(document, [5, 0, 'x', True]) - chapters.used_uids(document), {5})
        document['editions'][0]['chapters'][0]['uid'] = 0

        class Stub:
            numbers = iter([42, 43])

            def getrandbits(self, count):
                return next(self.numbers)
        chapters.fill_uids(document, Stub(), tag_targets=[42])
        self.assertEqual(document['editions'][0]['chapters'][0]['uid'], 43)

    def test_tag_target_uids_reads_chapter_and_edition_targets_only(self):
        xml = ('<Tags><Tag><Targets><ChapterUID>11</ChapterUID><EditionUID>22</EditionUID>'
               '<TrackUID>33</TrackUID><ChapterUID>0</ChapterUID><ChapterUID>x</ChapterUID>'
               '</Targets></Tag><Tag><Targets><TagChapterUID>44</TagChapterUID></Targets></Tag>'
               '<ChapterUID>55</ChapterUID></Tags>')
        self.assertEqual(chapters.tag_target_uids(xml), {11, 22, 44})
        self.assertEqual(chapters.tag_target_uids(b'\xef\xbb\xbf' + xml.encode()), {11, 22, 44})
        self.assertEqual(chapters.tag_target_uids(b''), set())
        self.assertEqual(chapters.tag_target_uids('<not xml'), set())


class RuleTests(unittest.TestCase):
    # One chapter at depth 2, with two names, an hour long, for the rules to look at.
    def setUp(self):
        self.chapter = chap(1, 'Café ♫ Show', 100, 500, skip=3)
        self.chapter['names'].append({'name': 'Concert', 'language': 'fr'})

    def hit(self, rule=None, depth=2):
        # Whether the rule matches the sample chapter.
        return ef.compile_rules(rule)(self.chapter, depth)

    def name(self, op, text, **more):
        return {'kind': 'name', 'op': op, 'text': text, **more}

    def test_every_name_operation(self):
        self.assertTrue(self.hit(self.name('contains', 'show')))
        self.assertFalse(self.hit(self.name('contains', 'show', caseSensitive=True)))
        self.assertTrue(self.hit(self.name('notContains', 'zzz')))
        self.assertFalse(self.hit(self.name('notContains', 'show')))
        self.assertTrue(self.hit(self.name('startsWith', 'CAFÉ')))
        self.assertTrue(self.hit(self.name('endsWith', 'SHOW')))
        self.assertTrue(self.hit(self.name('equals', 'concert')))
        self.assertFalse(self.hit(self.name('equals', 'concer')))
        self.assertTrue(self.hit(self.name('regex', r'^caf.*♫')))
        self.assertFalse(self.hit(self.name('regex', r'^caf', caseSensitive=True)))

    def test_languages_choose_which_names_are_read(self):
        self.assertFalse(self.hit(self.name('contains', 'concert', languages=['en'])))
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=['fr'])))
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=['FR-CA'])))
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=[])))

    def test_text_is_compared_after_nfc_normalisation(self):
        decomposed = 'Café'
        self.assertTrue(self.hit(self.name('startsWith', decomposed)))
        self.chapter['names'][0]['name'] = decomposed
        self.assertTrue(self.hit(self.name('startsWith', 'Café')))

    def test_skip_depth_length_flags_and_start_rules(self):
        skip = lambda op, value: {'kind': 'skipType', 'op': op, 'value': value}
        self.assertTrue(self.hit(skip('is', 3)) and self.hit(skip('isNot', 2)) and not self.hit(skip('is', 0)))
        depth = lambda op, value: {'kind': 'depth', 'op': op, 'value': value}
        self.assertTrue(self.hit(depth('is', 2)) and self.hit(depth('atMost', 2)) and not self.hit(depth('atMost', 1)))
        length = lambda op, value: {'kind': 'length', 'op': op, 'value': value}
        self.assertTrue(self.hit(length('atLeast', 400)) and self.hit(length('atMost', 400))
                        and not self.hit(length('atLeast', 401)))
        self.assertTrue(self.hit({'kind': 'enabled'}) and not self.hit({'kind': 'hidden'}))
        self.assertTrue(self.hit({'kind': 'hidden', 'value': False}))
        self.assertTrue(self.hit({'kind': 'start', 'from': 100, 'to': 101}))
        self.assertFalse(self.hit({'kind': 'start', 'from': 101}))
        self.assertFalse(self.hit({'kind': 'start', 'to': 100}))
        # A chapter with no end has no length, so a length rule never matches it.
        self.chapter['end'] = None
        self.assertFalse(self.hit(length('atLeast', 0)))

    def test_and_or_not(self):
        yes, no = self.name('contains', 'show'), self.name('contains', 'zzz')
        self.assertTrue(self.hit({'op': 'all', 'items': [yes, yes]}))
        self.assertFalse(self.hit({'op': 'all', 'items': [yes, no]}))
        self.assertTrue(self.hit({'op': 'any', 'items': [no, yes]}))
        self.assertFalse(self.hit({'op': 'any', 'items': [no, no]}))
        self.assertTrue(self.hit({'op': 'not', 'items': [no]}))
        self.assertFalse(self.hit({'op': 'not', 'items': [no, yes]}))
        self.assertTrue(self.hit({'op': 'all', 'items': [{'op': 'not', 'items': [no]}, {'op': 'any', 'items': [no, yes]}]}))

    def test_bad_rules_are_refused_in_plain_words(self):
        for bad in (None, [], {'kind': 'colour'}, self.name('sounds like', 'x'), self.name('regex', '(['),
                    self.name('regex', 'a' * 201), {'kind': 'depth', 'op': 'is', 'value': 1.5},
                    {'kind': 'depth', 'op': 'near', 'value': 1}, {'kind': 'start', 'from': 'x'},
                    {'op': 'any', 'items': 'x'}, {'op': 'any', 'items': [None]}, {'kind': 'name', 'op': 'contains', 'languages': 'en'}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ef.compile_rules(bad)
        self.assertTrue(ef.compile_rules(self.name('regex', 'a' * 200)))

    def test_too_many_rules_and_groups_too_deep_are_refused(self):
        with self.assertRaises(ValueError):
            ef.compile_rules({'op': 'any', 'items': [self.name('contains', 'x')] * 201})
        deep = self.name('contains', 'x')
        for _ in range(ef.MAX_RULE_DEPTH + 1):
            deep = {'op': 'any', 'items': [deep]}
        with self.assertRaises(ValueError):
            ef.compile_rules(deep)

    def test_bad_requests_are_refused(self):
        document = concert()
        for bad in ({'rules': SONGS['rules'], 'strategy': 'middle'}, {'rules': SONGS['rules'], 'source': 5},
                    {'rules': SONGS['rules'], 'overrides': {'x': 'include'}},
                    {'rules': SONGS['rules'], 'overrides': {'1': 'maybe'}},
                    {'rules': SONGS['rules'], 'names': 'Songs'}, {}, 'text'):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ef.generate(document, bad)
        with self.assertRaises(ValueError):
            ef.generate({'origin': 'mkv', 'editions': []}, request())

    def test_skip_type_rule_selects_chapters_by_the_kept_xml(self):
        rule = {'kind': 'skipType', 'op': 'is', 'value': 2}
        result = ef.generate(concert(), {'rules': rule})
        self.assertEqual([r[0] for r in rows(result)], ['In Memoriam (credits)', NOTE + ' Closing Credits'])

    def test_the_source_set_is_the_default_one_unless_named(self):
        document = concert()
        document['editions'].insert(0, chapters.new_edition([chap(1, NOTE + ' Only here', 0, 5)], uid=7))
        self.assertEqual(rows(ef.generate(document, request()))[0][0], NOTE + ' Song One')
        self.assertEqual(rows(ef.generate(document, request(source=0)))[0][0], NOTE + ' Only here')

    def test_presets_have_the_documented_json_shape(self):
        plain = ef.builtin_presets()['songs']
        self.assertEqual(json.loads(json.dumps(plain)), plain)
        self.assertEqual([item['text'] for item in plain['rules']['items']], [NOTE])
        extra = ef.builtin_presets(extra_symbols=True)['songs']
        self.assertEqual([item['text'] for item in extra['rules']['items']], [NOTE, '♪', '\U0001f3b5'])
        self.assertEqual((plain['strategy'], plain['cutInner']), ('outermost', False))


class JobTests(unittest.TestCase):
    def job(self, **more):
        base = {'document': concert(), 'request': request()}
        base.update(more)
        return base

    def test_the_job_returns_the_set_a_preview_and_problems_and_is_json(self):
        result = chapter_files.generate_job(self.job())
        self.assertEqual(sorted(result), ['edition', 'preview', 'problems'])
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_webm_is_refused_with_the_reason(self):
        document = concert()
        document['origin'] = 'webm'
        with self.assertRaisesRegex(ValueError, 'WebM'):
            chapter_files.generate_job(self.job(document=document))
        with self.assertRaisesRegex(ValueError, 'WebM'):
            chapter_files.generate_job(self.job(source='/nowhere/clip.webm'))

    def test_a_bad_document_or_length_is_refused(self):
        with self.assertRaises(ValueError):
            chapter_files.generate_job(self.job(document={'editions': 5}))
        with self.assertRaises(ValueError):
            chapter_files.generate_job(self.job(duration=1.5))

    def test_the_command_is_wired_into_the_worker(self):
        source = (Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn("'--chapter-bars', '--generate-edition')", source)
        self.assertIn("'--generate-edition': lambda: chapter_files.generate_job(job)", source)

    def test_target_list_keeps_whole_numbers_only(self):
        self.assertEqual(chapter_files._target_list({'tagTargets': [1, True, 'x', 2.5, 3]}), [1, 3])
        self.assertEqual(chapter_files._target_list({'tagTargets': 'x'}), [])
        self.assertEqual(chapter_files._target_list({}), [])


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class RealFileTests(unittest.TestCase):
    def test_exact_duration_and_tag_targets_come_from_mkvtoolnix_and_the_job_uses_them(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            path = fx.with_xml(folder, fx.RICH, 'tags.mkv', seconds=3)
            tags = folder / 'tags.xml'
            tags.write_text('<?xml version="1.0"?><Tags><Tag><Targets><ChapterUID>1111</ChapterUID>'
                            '<EditionUID>2222</EditionUID></Targets><Simple><Name>TITLE</Name>'
                            '<String>x</String></Simple></Tag></Tags>', encoding='utf-8')
            # mkvpropedit keeps tag targets as they are; mkvmerge --global-tags drops targets it cannot find.
            tagged = path
            subprocess.run([fx.MKVPROPEDIT, str(tagged), '--tags', f'global:{tags}'], check=True,
                           capture_output=True)
            tools = dict(fx.TOOLS)
            exact = chapter_files.exact_duration(tagged, tools)
            self.assertIsInstance(exact, int)
            self.assertTrue(2_500_000_000 < exact < 3_500_000_000)
            # The same value as mkvmerge -J itself reports, as a whole number.
            reported = json.loads(subprocess.run([fx.MKVMERGE, '-J', str(tagged)], capture_output=True,
                                                 check=True).stdout)['container']['properties']['duration']
            self.assertEqual(exact, reported)
            self.assertEqual(chapter_files.tag_targets_of(tagged, tools), [1111, 2222])
            self.assertEqual(chapter_files.exact_duration(tagged, {}), None)
            self.assertEqual(chapter_files.tag_targets_of(tagged, {}), [])
            document, info = chapter_files.read_document(tagged, tools)
            self.assertEqual(info['duration'], exact)
            # The job reads the file's exact length and tag targets, so a worked-out end is the exact end.
            document = {'origin': 'mkv', 'editions': [chapters.new_edition(
                [chap(1, NOTE + ' Last', 1_000_000_000, None)], default=True, uid=5)]}
            result = chapter_files.generate_job({'document': document, 'tools': tools, 'source': str(tagged),
                                                 'request': request(workedOutEnds=True)})
            self.assertEqual(result['edition']['chapters'][0]['end'], exact)
            self.assertNotIn(1111, [c['uid'] for c in result['edition']['chapters']])


if __name__ == '__main__':
    unittest.main()
