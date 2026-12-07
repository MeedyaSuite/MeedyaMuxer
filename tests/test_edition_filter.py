# Tests for Generate Edition from Chapter Filter (issue #392, D-239, D-240): rules, strategies, merge, UIDs, the job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Most tests are pure data (the plan's synthetic concert table). Two use a generated MKV and real MKVToolNix."""
# copy.deepcopy makes an independent copy to prove the source document is never changed.
import copy
# json checks that results survive a JSON round trip, the form the app receives.
import json
# Path handles file locations portably.
from pathlib import Path
# subprocess runs mkvpropedit and mkvmerge in the real-file test.
import subprocess
# sys lets us extend the import path.
import sys
# tempfile makes the scratch folder for the real-file test.
import tempfile
# unittest is the standard test framework.
import unittest

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the tests folder importable for the fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Chapter file jobs, including generate_job, which wraps the edition generator.
import chapter_files
# Helpers that build small MKV files with chapter XML.
import chapter_fixtures as fx
# The chapter data model (new chapters and editions, unique IDs, blocking problems).
import chapters
# The edition filter under test: rules, strategies, merging and the generate function.
import edition_filter as ef
# Helpers that know whether FFmpeg is installed.
import media_fixtures as media
# Playback timeline calculations for ordered editions, used as an independent total-length check.
import ordered_editions as oe

# A music-note symbol used in chapter names; the Songs preset matches on it.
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


# The built-in 'Songs' preset: rules, strategy and cutInner setting.
SONGS = ef.builtin_presets()['songs']
# Expected total length of the Songs-only edition in nanoseconds, worked out by hand from the concert table.
SONGS_TOTAL = 711_894_024_579


# A request from the Songs preset with changes.
# Builds a request dictionary from the Songs preset. Keyword arguments replace or add entries (strategy, cutInner, overrides...).
def request(**more):
    # The preset's rules and strategy, then the changes.
    # Start from the preset's rules, strategy and cutInner.
    base = {'rules': SONGS['rules'], 'strategy': SONGS['strategy'], 'cutInner': SONGS['cutInner']}
    # Apply the changes.
    # Apply the caller's changes.
    base.update(more)
    # The finished request.
    # Return the finished request.
    return base


# Summarises a generate() result as (name, source start, source end, virtual start, virtual end) tuples, one per preview row.
# Times are whole nanoseconds, so tests can compare exactly.
def rows(result):
    # (name, source start, source end, virtual start, virtual end) of each preview row.
    # One tuple per preview row, in preview order.
    return [(r['name'], r['sourceStart'], r['sourceEnd'], r['virtualStart'], r['virtualEnd'])
            for r in result['preview']['rows']]


# Protects the Songs-only edition: chapters matching the music note are copied into a new ordered edition with exact times,
# no double counting of nested chapters and the source left untouched. Failure means wrong cuts, wrong total length or a changed source document.
class SongsOnlyTests(unittest.TestCase):
    # Scenario: the default 'outermost' strategy on the concert table gives four rows and the exact total. Failure means songs are missed, doubled or timed wrongly.
    def test_outermost_gives_the_plans_table_and_exact_total(self):
        # Generate with the preset's rules.
        result = ef.generate(concert(), request())
        # The preview rows must match the plan's table: each song's source range and where it lands on the new timeline.
        self.assertEqual(rows(result), [
            (NOTE + ' Song One', 41_174_000_000, 245_512_345_678, 0, 204_338_345_678),
            (NOTE + ' Medley', 300_000_000_000, 540_250_000_000, 204_338_345_678, 444_588_345_678),
            (NOTE + ' Song Three', 600_000_000_000, 812_345_678_901, 444_588_345_678, 656_934_024_579),
            (NOTE + ' Closing Credits', 845_000_000_000, 899_960_000_000, 656_934_024_579, 711_894_024_579)])
        # The preview's totals.
        totals = result['preview']['totals']
        # The total length equals the hand-worked value.
        self.assertEqual(totals['length'], SONGS_TOTAL)
        # The naive result would add Brighter Day's 43 999 999 998 ns a second time.
        # Adding the inner song again would give this wrong total; it must not.
        self.assertNotEqual(totals['length'], 755_894_024_577)
        # Four rows are counted.
        self.assertEqual(totals['count'], 4)
        # Brighter Day is listed as matched and not added; the memorial credits are simply left out.
        # The song inside the medley is reported as matched but not added.
        self.assertEqual([item['name'] for item in result['preview']['notAdded']], [NOTE + ' Brighter Day'])
        # Its reason says it is inside another range.
        self.assertIn('inside', result['preview']['notAdded'][0]['reason'])
        # The memorial credits chapter does not match and is listed as left out.
        self.assertIn('In Memoriam (credits)', [item['name'] for item in result['preview']['leftOut']])
        # No problems are reported.
        self.assertEqual(result['problems'], [])

    # Scenario: the generated edition is flat, ordered and every chapter has an explicit end; its total matches the playback engine's own. Failure means players would play it wrongly or the preview would disagree with real playback.
    def test_the_edition_is_ordered_flat_with_explicit_ends_and_the_same_total_as_the_engine(self):
        # Generate with the preset's rules.
        result = ef.generate(concert(), request())
        # The new edition.
        edition = result['edition']
        # It is ordered, not the default, not hidden.
        self.assertTrue(edition['ordered'] and not edition['default'] and not edition['hidden'])
        # It is named 'Songs Only' in English.
        self.assertEqual(edition['names'], [{'name': 'Songs Only', 'language': 'en'}])
        # Every chapter has an end, no children and no linked segment.
        self.assertTrue(all(c['end'] is not None and c['children'] == [] and c['segmentUid'] is None
                            for c in edition['chapters']))
        # Work out the playback ranges and the timeline as the playback engine does.
        line = oe.timeline(oe.playback_ranges(edition))
        # The engine's total equals the expected total.
        self.assertEqual(oe.total_length(line), SONGS_TOTAL)
        # Each timeline piece starts and ends where the preview row says.
        self.assertEqual([(p.virtual_start, p.virtual_end) for p in line],
                         [(r['virtualStart'], r['virtualEnd']) for r in result['preview']['rows']])

    # Scenario: generating does not modify the document passed in. Failure means a preview would change the person's real chapters.
    def test_source_document_is_not_changed_and_the_default_set_stays_default(self):
        # A concert document.
        document = concert()
        # A deep copy to compare against.
        before = copy.deepcopy(document)
        # Generate and ignore the result.
        ef.generate(document, request())
        # The document is equal to its copy.
        self.assertEqual(document, before)

    # Scenario: the 'innermost' strategy uses the song inside the medley instead of the whole medley. Failure means the wrong chapters are used.
    def test_innermost_replaces_the_medley_by_brighter_day(self):
        # Generate with strategy innermost.
        result = ef.generate(concert(), request(strategy='innermost'))
        # The expected shorter total.
        self.assertEqual(result['preview']['totals']['length'], 515_644_024_577)
        # Brighter Day is a row.
        self.assertIn(NOTE + ' Brighter Day', [r[0] for r in rows(result)])
        # The medley is not.
        self.assertNotIn(NOTE + ' Medley', [r[0] for r in rows(result)])

    # Scenario: cutInner removes only the unmatched inner part (the band introductions) from the medley. Failure means whole medleys are kept or wrongly dropped.
    def test_cut_inner_removes_only_the_unmatched_inner_part(self):
        # Generate with cutInner on.
        result = ef.generate(concert(), request(cutInner=True))
        # The expected total, 30 seconds shorter than the default.
        self.assertEqual(result['preview']['totals']['length'], 681_894_024_579)
        # The rows made from the medley.
        medley = [r for r in rows(result) if 'Medley' in r[0]]
        # The medley is split into two parts around the removed range.
        self.assertEqual([(r[0], r[1], r[2]) for r in medley],
                         [(NOTE + ' Medley (part 1)', 300_000_000_000, 470_000_000_000),
                          (NOTE + ' Medley (part 2)', 500_000_000_000, 540_250_000_000)])
        # All names in the edition's chapters.
        names = [entry['name'] for c in result['edition']['chapters'] for entry in c['names']]
        # The second part's name is present.
        self.assertIn(NOTE + ' Medley (part 2)', names)

    # Scenario: a top-level chapter covering the same time as the inner Brighter Day is merged. Failure means the same minutes are played twice.
    def test_a_top_level_brighter_day_over_the_same_range_is_merged(self):
        # A top-level chapter with the same range as the inner one.
        top = chap(109, NOTE + ' Brighter Day', 412_000_000_001, 455_999_999_999)
        # Generate with it added.
        result = ef.generate(concert(extra_top=[top]), request())
        # The total does not change.
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)
        # Still four rows.
        self.assertEqual(len(result['preview']['rows']), 4)
        # A merged note mentions overlap.
        self.assertTrue(any('overlaps' in note for note in result['preview']['merged']))
        # A row's reasons say it was merged.
        self.assertTrue(any('merged with' in reason for r in result['preview']['rows'] for reason in r['reasons']))

    # Scenario: two chapters where one ends exactly where the next starts. Failure means they are wrongly merged.
    def test_ranges_that_only_touch_stay_separate(self):
        # A document with two touching chapters.
        document = {'origin': 'mkv', 'editions': [chapters.new_edition(
            [chap(1, NOTE + ' A', 0, 10), chap(2, NOTE + ' B', 10, 20)], default=True, uid=9)]}
        # Generate.
        result = ef.generate(document, request())
        # Two rows remain.
        self.assertEqual(len(result['preview']['rows']), 2)
        # Nothing is reported as merged.
        self.assertEqual(result['preview']['merged'], [])

    # Scenario: a matched chapter has no end time. Failure means a guessed end is used without consent.
    def test_a_missing_end_is_refused_by_default_and_named(self):
        # Generate with the closing chapter's end missing.
        result = ef.generate(concert(closing_end=None), request())
        # No edition is produced.
        self.assertIsNone(result['edition'])
        # One problem is reported, with the code generate-missing-end.
        self.assertEqual([p['code'] for p in result['problems']], ['generate-missing-end'])
        # The message names the chapter.
        self.assertIn('Closing Credits', result['problems'][0]['message'])
        # The problem blocks saving.
        self.assertTrue(chapters.blocking(result['problems']))

    # Scenario: with workedOutEnds consent, a missing end becomes the exact end of the file. Failure means the wrong end or no end.
    def test_a_missing_end_with_consent_uses_the_exact_end_of_the_file(self):
        # The file length in nanoseconds.
        file_end = 900_123_456_789
        # Generate with consent and the file duration.
        result = ef.generate(concert(closing_end=None), request(workedOutEnds=True), duration=file_end)
        # The total includes the last chapter running to the file end.
        self.assertEqual(result['preview']['totals']['length'], 656_934_024_579 + (file_end - 845_000_000_000))
        # A reason says the end was worked out.
        self.assertTrue(any('worked out' in reason for r in result['preview']['rows'] for reason in r['reasons']))

    # Scenario: a missing end is taken from the next chapter, else the parent's end, else the file's length. Failure means chapters run too long or short.
    def test_worked_out_end_prefers_the_next_chapter_then_the_parent_then_the_file(self):
        # A parent with two children; the first has no end.
        parent = chap(1, 'Parent', 0, 100, [chap(2, NOTE + ' A', 10, None), chap(3, 'B', 40, 60)])
        # Wrap in a document.
        document = {'origin': 'mkv', 'editions': [chapters.new_edition([parent], default=True, uid=9)]}
        # Generate with consent and a 500 ns file length.
        found = ef.generate(document, request(workedOutEnds=True), duration=500)
        # The first child's end is the next chapter's start (10 to 40).
        self.assertEqual(rows(found)[0][1:3], (10, 40))
        # A last child with no end.
        last = chap(4, NOTE + ' Last', 70, None)
        # Its parent ends at 90.
        parent2 = chap(5, 'Parent2', 0, 90, [last])
        # Wrap in a document.
        document2 = {'origin': 'mkv', 'editions': [chapters.new_edition([parent2], default=True, uid=9)]}
        # The end is the parent's end (70 to 90).
        self.assertEqual(rows(ef.generate(document2, request(workedOutEnds=True), duration=500))[0][1:3], (70, 90))
        # A top-level chapter with no end and no parent.
        top = chap(6, NOTE + ' Top', 70, None)
        # Wrap in a document.
        document3 = {'origin': 'mkv', 'editions': [chapters.new_edition([top], default=True, uid=9)]}
        # The end is the file's length (70 to 500).
        self.assertEqual(rows(ef.generate(document3, request(workedOutEnds=True), duration=500))[0][1:3], (70, 500))
        # No file length and nothing else to use: refused even with consent.
        # Without a file length, even with consent, there is no edition.
        self.assertIsNone(ef.generate(document3, request(workedOutEnds=True))['edition'])

    # Scenario: an always-leave-out override removes a chapter and everything inside it. Failure means an override is ignored.
    def test_override_always_leave_out_removes_the_chapter_and_what_is_inside_it(self):
        # Exclude chapter 104 (the medley); the key is given as text.
        result = ef.generate(concert(), request(overrides={'104': 'exclude'}))
        # The expected shorter total.
        self.assertEqual(result['preview']['totals']['length'], 471_644_024_579)

    # Scenario: an always-include override adds a chapter the rules do not match. Failure means overrides are ignored.
    def test_override_always_include_adds_a_chapter_the_rules_do_not_match(self):
        # Include chapter 103; the key is given as a number.
        result = ef.generate(concert(), request(overrides={103: 'include'}))
        # The included chapter is a row.
        self.assertIn('Welcome and Prayer', [r[0] for r in rows(result)])
        # Its reason says it was always included.
        self.assertIn('always included', result['preview']['rows'][1]['reasons'])

    # Scenario: the person chooses the playing order. Failure means the order is ignored or the total changes.
    def test_the_players_order_can_be_changed(self):
        # Put chapter 108 first, then 102.
        result = ef.generate(concert(), request(order=[108, 102]))
        # The first two rows follow that order.
        self.assertEqual([r[0] for r in rows(result)][:2], [NOTE + ' Closing Credits', NOTE + ' Song One'])
        # The total is unchanged.
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)

    # Scenario: names, default flag and skip type are copied as asked. Failure means settings from the request are lost.
    def test_names_default_flag_and_skip_type_are_copied_as_asked(self):
        # Two names in two languages.
        names = [{'name': 'Songs', 'language': 'en'}, {'name': 'Chants', 'language': 'fr'}]
        # Generate with those names and default on.
        result = ef.generate(concert(), request(names=names, default=True))
        # The names are used.
        self.assertEqual(result['edition']['names'], names)
        # The edition is the default one.
        self.assertTrue(result['edition']['default'])
        # The last chapter, a closing credit.
        closing = result['edition']['chapters'][-1]
        # Its skip type is kept, and the other XML (a string ID) is not copied.
        self.assertEqual(closing['extra'], ['<ChapterSkipType>2</ChapterSkipType>'])
        # A chapter without a skip type has no extra XML.
        self.assertEqual(result['edition']['chapters'][0]['extra'], [])

    # Scenario: a chapter with two names keeps both. Failure means a translated name is lost.
    def test_every_name_and_language_of_the_source_chapter_is_copied(self):
        # A concert document.
        document = concert()
        # Add a French name to Song One.
        document['editions'][0]['chapters'][1]['names'].append({'name': NOTE + ' Chanson Un', 'language': 'fr'})
        # Generate.
        result = ef.generate(document, request())
        # The French name is the second name of the first new chapter.
        self.assertEqual(result['edition']['chapters'][0]['names'][1], {'name': NOTE + ' Chanson Un', 'language': 'fr'})


# Protects the unique ID rules: new IDs must be fresh, non-zero, unique and never one already used by the source or pointed at by tags.
class UidTests(unittest.TestCase):
    # Scenario: every new edition and chapter ID is acceptable. Failure means a clash that could mislead players or tags.
    def test_new_uids_are_fresh_nonzero_unique_and_never_a_source_uid(self):
        # A concert document.
        document = concert()
        # Generate.
        result = ef.generate(document, request())
        # All new IDs: the edition's, then each chapter's.
        uids = [result['edition']['uid']] + [c['uid'] for c in result['edition']['chapters']]
        # They are all different.
        self.assertEqual(len(set(uids)), len(uids))
        # They are all between 1 and 2 to the power 64 minus 1 (64-bit and non-zero).
        self.assertTrue(all(0 < uid < 2 ** 64 for uid in uids))
        # None is used in the source.
        self.assertFalse(set(uids) & chapters.used_uids(document))

    # Scenario: IDs that tags point at are avoided. Failure means a tag could silently attach to the wrong chapter.
    def test_new_uids_avoid_the_uids_that_tags_point_at(self):
        # A stand-in random source.
        class Stub:
            # Offers the tag target first, then fresh numbers: the first offer must be refused.
            # Offers the tag target first, then fresh numbers: the first offer must be refused.
            # The numbers it will return, in order.
            numbers = iter([7777, 8888, 9999, 1234, 2345, 3456, 4567])

            # Mimics random.getrandbits by returning the next prepared number.
            def getrandbits(self, count):
                # Return the next number.
                return next(self.numbers)
        # Generate with two tag targets and the stand-in random source.
        result = ef.generate(concert(), request(), tag_targets=[7777, 8888], rng=Stub())
        # All new IDs.
        uids = [result['edition']['uid']] + [c['uid'] for c in result['edition']['chapters']]
        # The first target is not used.
        self.assertNotIn(7777, uids)
        # The second target is not used.
        self.assertNotIn(8888, uids)

    # Scenario: used_uids and fill_uids treat tag targets as taken. Failure means a zero or clashing ID is kept.
    def test_used_uids_and_fill_uids_include_tag_targets(self):
        # A concert document.
        document = concert()
        # Tag targets add only the valid whole number 5 (zero, text and True are ignored).
        self.assertEqual(chapters.used_uids(document, [5, 0, 'x', True]) - chapters.used_uids(document), {5})
        # Give the first chapter an invalid ID of zero.
        document['editions'][0]['chapters'][0]['uid'] = 0

        # Another stand-in random source.
        class Stub:
            # The numbers it will return.
            numbers = iter([42, 43])

            # Mimics random.getrandbits.
            def getrandbits(self, count):
                # Return the next number.
                return next(self.numbers)
        # Fill missing IDs while avoiding 42.
        chapters.fill_uids(document, Stub(), tag_targets=[42])
        # The first chapter received 43, because 42 is a tag target.
        self.assertEqual(document['editions'][0]['chapters'][0]['uid'], 43)

    # Scenario: only chapter and edition targets in tag XML count. Failure means unrelated IDs are avoided or real ones missed.
    def test_tag_target_uids_reads_chapter_and_edition_targets_only(self):
        # A tag file with chapter, edition and track IDs, a zero, a non-number and a tag-level chapter ID.
        xml = ('<Tags><Tag><Targets><ChapterUID>11</ChapterUID><EditionUID>22</EditionUID>'
               '<TrackUID>33</TrackUID><ChapterUID>0</ChapterUID><ChapterUID>x</ChapterUID>'
               '</Targets></Tag><Tag><Targets><TagChapterUID>44</TagChapterUID></Targets></Tag>'
               '<ChapterUID>55</ChapterUID></Tags>')
        # Chapter, edition and tag-level chapter IDs count; the track ID, zero, text and an ID outside a Targets block do not.
        self.assertEqual(chapters.tag_target_uids(xml), {11, 22, 44})
        # The same XML as bytes with a UTF-8 byte-order mark gives the same answer.
        self.assertEqual(chapters.tag_target_uids(b'\xef\xbb\xbf' + xml.encode()), {11, 22, 44})
        # Empty input gives an empty set.
        self.assertEqual(chapters.tag_target_uids(b''), set())
        # Broken XML gives an empty set.
        self.assertEqual(chapters.tag_target_uids('<not xml'), set())


# Protects the rule language: the matching of one chapter against name, language, skip type, depth, length, flag and start rules, and combinations.
class RuleTests(unittest.TestCase):
    # One chapter at depth 2, with two names, an hour long, for the rules to look at.
    # Runs before each test: one chapter at depth 2 with two names.
    def setUp(self):
        # A chapter named 'Café ♫ Show' from 100 to 500 ns with skip type 3.
        self.chapter = chap(1, 'Café ♫ Show', 100, 500, skip=3)
        # Add a French name 'Concert'.
        self.chapter['names'].append({'name': 'Concert', 'language': 'fr'})

    # Compiles a rule and tests it against the sample chapter at the given depth.
    def hit(self, rule=None, depth=2):
        # Whether the rule matches the sample chapter.
        # Compile the rule into a function and call it.
        return ef.compile_rules(rule)(self.chapter, depth)

    # Builds a name rule: op is the operation, text what to look for, extra options such as caseSensitive and languages.
    def name(self, op, text, **more):
        # Return the rule dictionary.
        return {'kind': 'name', 'op': op, 'text': text, **more}

    # Scenario: each name operation, with and without case sensitivity. Failure means a rule matches wrongly.
    def test_every_name_operation(self):
        # 'contains' ignores case by default.
        self.assertTrue(self.hit(self.name('contains', 'show')))
        # With caseSensitive it does not match.
        self.assertFalse(self.hit(self.name('contains', 'show', caseSensitive=True)))
        # notContains is true when the text is absent.
        self.assertTrue(self.hit(self.name('notContains', 'zzz')))
        # And false when it is present.
        self.assertFalse(self.hit(self.name('notContains', 'show')))
        # startsWith ignores case and accents.
        self.assertTrue(self.hit(self.name('startsWith', 'CAFÉ')))
        # endsWith.
        self.assertTrue(self.hit(self.name('endsWith', 'SHOW')))
        # equals matches a whole name (the French one).
        self.assertTrue(self.hit(self.name('equals', 'concert')))
        # A partial text does not equal.
        self.assertFalse(self.hit(self.name('equals', 'concer')))
        # A regular expression matches.
        self.assertTrue(self.hit(self.name('regex', r'^caf.*♫')))
        # A case-sensitive regular expression does not match 'Caf'.
        self.assertFalse(self.hit(self.name('regex', r'^caf', caseSensitive=True)))

    # Scenario: a language list limits which names are read. Failure means the wrong language is searched.
    def test_languages_choose_which_names_are_read(self):
        # English only: no match.
        self.assertFalse(self.hit(self.name('contains', 'concert', languages=['en'])))
        # French: match.
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=['fr'])))
        # A regional code FR-CA still matches French.
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=['FR-CA'])))
        # An empty list means any language.
        self.assertTrue(self.hit(self.name('contains', 'concert', languages=[])))

    # Scenario: text is compared after Unicode NFC normalisation, so a letter plus a separate accent equals the single accented letter. Failure means visually equal text does not match.
    def test_text_is_compared_after_nfc_normalisation(self):
        # 'Café' written as e plus a combining accent.
        decomposed = 'Café'
        # The chapter's composed form matches the decomposed text.
        self.assertTrue(self.hit(self.name('startsWith', decomposed)))
        # Change the chapter's name to the decomposed form.
        self.chapter['names'][0]['name'] = decomposed
        # The composed text still matches it.
        self.assertTrue(self.hit(self.name('startsWith', 'Café')))

    # Scenario: skip type, depth, length, enabled, hidden and start rules. Failure means those rules misbehave.
    def test_skip_depth_length_flags_and_start_rules(self):
        # A small builder for skip type rules.
        skip = lambda op, value: {'kind': 'skipType', 'op': op, 'value': value}
        # is 3 and isNot 2 match; is 0 does not.
        self.assertTrue(self.hit(skip('is', 3)) and self.hit(skip('isNot', 2)) and not self.hit(skip('is', 0)))
        # A builder for depth rules.
        depth = lambda op, value: {'kind': 'depth', 'op': op, 'value': value}
        # Depth 2 is, at most 2; not at most 1.
        self.assertTrue(self.hit(depth('is', 2)) and self.hit(depth('atMost', 2)) and not self.hit(depth('atMost', 1)))
        # A builder for length rules (the chapter is 400 long).
        length = lambda op, value: {'kind': 'length', 'op': op, 'value': value}
        # At least 400 and at most 400 match; at least 401 does not.
        self.assertTrue(self.hit(length('atLeast', 400)) and self.hit(length('atMost', 400))
                        and not self.hit(length('atLeast', 401)))
        # The sample is enabled and not hidden.
        self.assertTrue(self.hit({'kind': 'enabled'}) and not self.hit({'kind': 'hidden'}))
        # hidden with value False matches.
        self.assertTrue(self.hit({'kind': 'hidden', 'value': False}))
        # A start range containing 100.
        self.assertTrue(self.hit({'kind': 'start', 'from': 100, 'to': 101}))
        # Starting from 101 does not match.
        self.assertFalse(self.hit({'kind': 'start', 'from': 101}))
        # Starting by 100 (exclusive) does not match.
        self.assertFalse(self.hit({'kind': 'start', 'to': 100}))
        # A chapter with no end has no length, so a length rule never matches it.
        # Remove the end.
        self.chapter['end'] = None
        # A length rule never matches.
        self.assertFalse(self.hit(length('atLeast', 0)))

    # Scenario: all, any and not groups. Failure means combined rules give wrong answers.
    def test_and_or_not(self):
        # A rule that matches and one that does not.
        yes, no = self.name('contains', 'show'), self.name('contains', 'zzz')
        # all of two true rules is true.
        self.assertTrue(self.hit({'op': 'all', 'items': [yes, yes]}))
        # all with a false one is false.
        self.assertFalse(self.hit({'op': 'all', 'items': [yes, no]}))
        # any with a true one is true.
        self.assertTrue(self.hit({'op': 'any', 'items': [no, yes]}))
        # any of two false is false.
        self.assertFalse(self.hit({'op': 'any', 'items': [no, no]}))
        # not of false is true.
        self.assertTrue(self.hit({'op': 'not', 'items': [no]}))
        # not takes one item only; two is false.
        self.assertFalse(self.hit({'op': 'not', 'items': [no, yes]}))
        # Nested groups work.
        self.assertTrue(self.hit({'op': 'all', 'items': [{'op': 'not', 'items': [no]}, {'op': 'any', 'items': [no, yes]}]}))

    # Scenario: invalid rules raise ValueError. Failure means a bad rule is silently accepted.
    def test_bad_rules_are_refused_in_plain_words(self):
        # A list of invalid rules: wrong shapes, unknown kind, unknown operation, broken or too-long regex, bad numbers, bad nesting.
        for bad in (None, [], {'kind': 'colour'}, self.name('sounds like', 'x'), self.name('regex', '(['),
                    self.name('regex', 'a' * 201), {'kind': 'depth', 'op': 'is', 'value': 1.5},
                    {'kind': 'depth', 'op': 'near', 'value': 1}, {'kind': 'start', 'from': 'x'},
                    {'op': 'any', 'items': 'x'}, {'op': 'any', 'items': [None]}, {'kind': 'name', 'op': 'contains', 'languages': 'en'}):
            # Each must raise ValueError (the rule is shown on failure).
            with self.assertRaises(ValueError, msg=repr(bad)):
                # Compile the bad rule.
                ef.compile_rules(bad)
        # A 200 character regex is the allowed limit.
        self.assertTrue(ef.compile_rules(self.name('regex', 'a' * 200)))

    # Scenario: too many rules or too deep nesting. Failure means huge rules could slow or crash the app.
    def test_too_many_rules_and_groups_too_deep_are_refused(self):
        # 201 items in one group are refused.
        with self.assertRaises(ValueError):
            # Build a group of 201 identical rules.
            ef.compile_rules({'op': 'any', 'items': [self.name('contains', 'x')] * 201})
        # Start nesting from one rule.
        deep = self.name('contains', 'x')
        # Wrap it one level deeper than allowed.
        for _ in range(ef.MAX_RULE_DEPTH + 1):
            # One more group around it.
            deep = {'op': 'any', 'items': [deep]}
        # Compiling must be refused.
        with self.assertRaises(ValueError):
            # Compile the deep rule.
            ef.compile_rules(deep)

    # Scenario: invalid requests raise ValueError. Failure means bad input is accepted.
    def test_bad_requests_are_refused(self):
        # A concert document.
        document = concert()
        # Bad requests: unknown strategy, bad source, bad overrides, bad names, empty request, text instead of a request.
        for bad in ({'rules': SONGS['rules'], 'strategy': 'middle'}, {'rules': SONGS['rules'], 'source': 5},
                    {'rules': SONGS['rules'], 'overrides': {'x': 'include'}},
                    {'rules': SONGS['rules'], 'overrides': {'1': 'maybe'}},
                    {'rules': SONGS['rules'], 'names': 'Songs'}, {}, 'text'):
            # Each must raise ValueError.
            with self.assertRaises(ValueError, msg=repr(bad)):
                # Generate with the bad request.
                ef.generate(document, bad)
        # A document with no editions is refused.
        with self.assertRaises(ValueError):
            # Generate on an empty document.
            ef.generate({'origin': 'mkv', 'editions': []}, request())

    # Scenario: rules can select by the skip type kept in the XML. Failure means such chapters cannot be chosen.
    def test_skip_type_rule_selects_chapters_by_the_kept_xml(self):
        # Skip type equal to 2.
        rule = {'kind': 'skipType', 'op': 'is', 'value': 2}
        # Generate with only rules (defaults for the rest).
        result = ef.generate(concert(), {'rules': rule})
        # The two credits chapters are chosen.
        self.assertEqual([r[0] for r in rows(result)], ['In Memoriam (credits)', NOTE + ' Closing Credits'])

    # Scenario: the default edition is the source unless a source index is named. Failure means the wrong edition is read.
    def test_the_source_set_is_the_default_one_unless_named(self):
        # A concert document.
        document = concert()
        # Insert another edition first.
        document['editions'].insert(0, chapters.new_edition([chap(1, NOTE + ' Only here', 0, 5)], uid=7))
        # By default the document's default edition is used.
        self.assertEqual(rows(ef.generate(document, request()))[0][0], NOTE + ' Song One')
        # source=0 uses the new first edition.
        self.assertEqual(rows(ef.generate(document, request(source=0)))[0][0], NOTE + ' Only here')

    # Scenario: presets are plain JSON and have the documented content. Failure means presets cannot be saved or sent to the app.
    def test_presets_have_the_documented_json_shape(self):
        # The songs preset.
        plain = ef.builtin_presets()['songs']
        # It survives a JSON round trip.
        self.assertEqual(json.loads(json.dumps(plain)), plain)
        # By default only the music note is searched.
        self.assertEqual([item['text'] for item in plain['rules']['items']], [NOTE])
        # With extra symbols turned on.
        extra = ef.builtin_presets(extra_symbols=True)['songs']
        # Two more symbols are included.
        self.assertEqual([item['text'] for item in extra['rules']['items']], [NOTE, '♪', '\U0001f3b5'])
        # The default strategy is outermost, without cutInner.
        self.assertEqual((plain['strategy'], plain['cutInner']), ('outermost', False))


# Protects the job wrapper that the app calls: it takes a document and request and returns a JSON-ready result.
class JobTests(unittest.TestCase):
    # Builds a job dictionary with a concert document and a request; keywords replace entries.
    def job(self, **more):
        # The default job.
        base = {'document': concert(), 'request': request()}
        # Apply changes.
        base.update(more)
        # Return the job.
        return base

    # Scenario: a job returns the edition, preview and problems and is JSON-safe. Failure means the app could not read the result.
    def test_the_job_returns_the_set_a_preview_and_problems_and_is_json(self):
        # Run the job.
        result = chapter_files.generate_job(self.job())
        # Exactly those three keys.
        self.assertEqual(sorted(result), ['edition', 'preview', 'problems'])
        # The preview total is right.
        self.assertEqual(result['preview']['totals']['length'], SONGS_TOTAL)
        # JSON round trip equals the result.
        self.assertEqual(json.loads(json.dumps(result)), result)

    # Scenario: WebM files are refused with a reason. Failure means chapter editions would be made where WebM cannot hold them.
    def test_webm_is_refused_with_the_reason(self):
        # A concert document.
        document = concert()
        # Mark it as from WebM.
        document['origin'] = 'webm'
        # The message mentions WebM.
        with self.assertRaisesRegex(ValueError, 'WebM'):
            # Run the job.
            chapter_files.generate_job(self.job(document=document))
        # A source path ending in .webm is also refused.
        with self.assertRaisesRegex(ValueError, 'WebM'):
            # Run the job with that path.
            chapter_files.generate_job(self.job(source='/nowhere/clip.webm'))

    # Scenario: malformed documents or lengths. Failure means bad input is accepted.
    def test_a_bad_document_or_length_is_refused(self):
        # A document whose editions are a number is refused.
        with self.assertRaises(ValueError):
            # Run the job.
            chapter_files.generate_job(self.job(document={'editions': 5}))
        # A fractional duration is refused.
        with self.assertRaises(ValueError):
            # Run the job.
            chapter_files.generate_job(self.job(duration=1.5))

    # Scenario: the worker command line knows --generate-edition. Failure means the app's command would not run.
    def test_the_command_is_wired_into_the_worker(self):
        # Read the worker's source.
        source = (Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py').read_text(encoding='utf-8')
        # The option appears in the list of chapter options.
        self.assertIn("'--chapter-bars', '--generate-edition'", source)
        # It is mapped to generate_job.
        self.assertIn("'--generate-edition': lambda: chapter_files.generate_job(job)", source)

    # Scenario: only whole numbers are kept as tag targets. Failure means true/false, text or fractions slip in.
    def test_target_list_keeps_whole_numbers_only(self):
        # 1 and 3 are kept; True, 'x' and 2.5 are not.
        self.assertEqual(chapter_files._target_list({'tagTargets': [1, True, 'x', 2.5, 3]}), [1, 3])
        # A non-list gives an empty list.
        self.assertEqual(chapter_files._target_list({'tagTargets': 'x'}), [])
        # Missing key gives an empty list.
        self.assertEqual(chapter_files._target_list({}), [])


# Skip unless FFmpeg and MKVToolNix exist.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
# Protects reading the exact duration and tag targets from a real MKV through MKVToolNix, so a worked-out end is exact.
class RealFileTests(unittest.TestCase):
    # Scenario: build a real MKV with tags, then read exact duration and tag targets and run the job. Failure means durations are rounded or tag IDs are not avoided.
    def test_exact_duration_and_tag_targets_come_from_mkvtoolnix_and_the_job_uses_them(self):
        # A scratch folder removed afterwards.
        with tempfile.TemporaryDirectory() as name:
            # Its path.
            folder = Path(name)
            # Make a 3 second MKV with chapters from the shared RICH sample.
            path = fx.with_xml(folder, fx.RICH, 'tags.mkv', seconds=3)
            # Path of the tags XML file.
            tags = folder / 'tags.xml'
            # Write tags that target chapter 1111 and edition 2222.
            tags.write_text('<?xml version="1.0"?><Tags><Tag><Targets><ChapterUID>1111</ChapterUID>'
                            '<EditionUID>2222</EditionUID></Targets><Simple><Name>TITLE</Name>'
                            '<String>x</String></Simple></Tag></Tags>', encoding='utf-8')
            # mkvpropedit keeps tag targets as they are; mkvmerge --global-tags drops targets it cannot find.
            # Use the file as is.
            tagged = path
            # Write the tags into the file; check=True raises on failure.
            subprocess.run([fx.MKVPROPEDIT, str(tagged), '--tags', f'global:{tags}'], check=True,
                           capture_output=True)
            # Copy of the tools table (paths of the MKVToolNix programs).
            tools = dict(fx.TOOLS)
            # Read the exact duration in nanoseconds.
            exact = chapter_files.exact_duration(tagged, tools)
            # It is a whole number.
            self.assertIsInstance(exact, int)
            # It is about 3 seconds.
            self.assertTrue(2_500_000_000 < exact < 3_500_000_000)
            # The same value as mkvmerge -J itself reports, as a whole number.
            # Ask mkvmerge -J for its own duration.
            reported = json.loads(subprocess.run([fx.MKVMERGE, '-J', str(tagged)], capture_output=True,
                                                 check=True).stdout)['container']['properties']['duration']
            # The values are identical.
            self.assertEqual(exact, reported)
            # The tag targets are read back.
            self.assertEqual(chapter_files.tag_targets_of(tagged, tools), [1111, 2222])
            # Without tools there is no duration.
            self.assertEqual(chapter_files.exact_duration(tagged, {}), None)
            # Without tools there are no targets.
            self.assertEqual(chapter_files.tag_targets_of(tagged, {}), [])
            # Read the whole document and its info.
            document, info = chapter_files.read_document(tagged, tools)
            # The info's duration equals the exact one.
            self.assertEqual(info['duration'], exact)
            # The job reads the file's exact length and tag targets, so a worked-out end is the exact end.
            # A document with one chapter without an end.
            document = {'origin': 'mkv', 'editions': [chapters.new_edition(
                [chap(1, NOTE + ' Last', 1_000_000_000, None)], default=True, uid=5)]}
            # Run the job with the tools, the source file and consent to work out ends.
            result = chapter_files.generate_job({'document': document, 'tools': tools, 'source': str(tagged),
                                                 'request': request(workedOutEnds=True)})
            # The chapter's end is the exact file duration.
            self.assertEqual(result['edition']['chapters'][0]['end'], exact)
            # The new chapters avoid the tag target 1111.
            self.assertNotIn(1111, [c['uid'] for c in result['edition']['chapters']])


# Allow running this file directly.
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
