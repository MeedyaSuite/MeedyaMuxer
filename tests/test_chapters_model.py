# The chapter model, reading, checks and exact frame times (package C1, D-119, D-120, D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: the main unit and integration test of the chapter feature. src/chapters.py is the chapter model
# (editions, chapters, names, languages, times), the Matroska XML reader and writer, the checker that finds problems,
# the loss reporter and the bulk modifications. src/chapter_files.py reads real files (MKV, MP4, MOV, M4A, MP3, FLAC,
# Opus), runs the checks and the modify and frame-time jobs, and src/remux_helper.py exposes them on the command line as
# --read-chapters, --check-chapters and --modify-chapters. This file tests all three layers. Tests that need real media
# use generated clips and are skipped when FFmpeg or MKVToolNix is missing.
"""Generated clips only; real FFmpeg and MKVToolNix. Nothing is played and no app is launched."""
# Fraction gives exact rational numbers, used for stretch factors and frame rates (no rounding drift).
from fractions import Fraction
# copy is imported but not used in this module.
import copy
# json parses the worker's JSON output and builds jobs.
import json
# Path builds file paths.
from pathlib import Path
# subprocess runs the worker as the app does.
import subprocess
# sys gives the import path and the Python interpreter path.
import sys
# tempfile makes throwaway folders.
import tempfile
# unittest is the test framework.
import unittest

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Job level chapter functions: read, check, modify, frame times.
import chapter_files
# Shared fixtures: sample chapter XML (RICH, LINKED, ORDERED...), tool paths, clip makers.
import chapter_fixtures as fx
# The chapter model under test.
import chapters
# Turns loss phrases into structured loss items.
import loss_items
# Detects FFmpeg and encoders.
import media_fixtures as media

# One second in nanoseconds, the time unit the chapter model uses.
NS = chapters.NS


# Protects the pure chapter model (no media files): XML round trips, edition flags, ordered and linked editions,
# time parsing, language tables, UID handling. A failure here means a saved chapter file would differ from what the
# person edited.
class ModelTests(unittest.TestCase):
    # Scenario: parse the RICH sample XML and write it back. A failure means a field (uid, default flag, names,
    # languages, times, nesting, hidden or disabled flags) is lost or changed by the round trip.
    def test_matroska_xml_round_trips_every_field(self):
        # Parse the XML bytes into a document.
        document = chapters.from_matroska_xml(fx.RICH)
        # The first edition (chapter set).
        first = document['editions'][0]
        # The two edition UIDs from the sample.
        self.assertEqual([e['uid'] for e in document['editions']], [1111, 2222])
        # Only the first is the default.
        self.assertTrue(first['default'] and not document['editions'][1]['default'])
        # The edition's own name and language.
        self.assertEqual(first['names'], [{'name': 'Main cut', 'language': 'en'}])
        # The first chapter.
        one = first['chapters'][0]
        # Start 1 s, end 2 s.
        self.assertEqual((one['start'], one['end']), (NS, 2 * NS))
        # Names in English and French.
        self.assertEqual([n['language'] for n in one['names']], ['en', 'fr'])
        # Its child starts at 1.2 s.
        self.assertEqual(one['children'][0]['start'], 1_200_000_000)
        self.assertEqual(one['children'][0]['names'][0]['language'], 'en')  # from the three-letter code
        # Second chapter is hidden.
        self.assertTrue(first['chapters'][1]['hidden'])
        # Third chapter is disabled.
        self.assertFalse(first['chapters'][2]['enabled'])
        # Write the document to XML and parse it again.
        again = chapters.from_matroska_xml(chapters.matroska_xml_text(document))
        # The second parse equals the first: nothing lost.
        self.assertEqual(again, document)

    # Scenario: every edition claims to be default, then none do. A failure means the XML marks zero or several
    # editions default; Matroska expects exactly one (the first).
    def test_exactly_one_set_is_written_as_default(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.RICH)
        # Mark every edition default.
        for edition in document['editions']:
            # Set the flag.
            edition['default'] = True
        # Build the XML tree.
        written = chapters.to_matroska_xml(document)
        # Only the first is written as default ('1', then '0').
        self.assertEqual([e.findtext('EditionFlagDefault') for e in written.findall('EditionEntry')], ['1', '0'])
        # Now clear every flag.
        for edition in document['editions']:
            # Clear the flag.
            edition['default'] = False
        # Build the XML tree again.
        written = chapters.to_matroska_xml(document)
        # Still exactly one default: the first.
        self.assertEqual([e.findtext('EditionFlagDefault') for e in written.findall('EditionEntry')], ['1', '0'])

    # Scenario: an ordered edition whose chapters link to other files (segment UIDs). A failure means the app lets it
    # be edited (it cannot rewrite links safely) or writes it back changed.
    def test_an_ordered_set_with_a_segment_link_is_read_only_and_written_back_unchanged(self):
        # Parse the linked sample.
        document = chapters.from_matroska_xml(fx.LINKED)
        # Unpack: the linked ordered set and a plain set.
        ordered, plain = document['editions']
        # The linked set is both read-only and ordered.
        self.assertTrue(ordered['readOnly'] and ordered['ordered'])
        # The reason is shown to the person in plain words.
        self.assertIn('links to other files', ordered['readOnlyReason'])
        # The plain set stays editable.
        self.assertFalse(plain['readOnly'])
        # Edit a name in the plain set.
        plain['chapters'][0]['names'][0]['name'] = 'Changed'
        # Write the XML tree.
        written = chapters.to_matroska_xml(document)
        # The first edition entry (the linked one).
        first = written.findall('EditionEntry')[0]
        # Still flagged ordered.
        self.assertEqual(first.findtext('EditionFlagOrdered'), '1')
        # Its first chapter name is unchanged.
        self.assertEqual(first.findtext('ChapterAtom/ChapterDisplay/ChapterString'), 'Part A')
        # The plain set carries the edit.
        self.assertEqual(written.findall('EditionEntry')[1].findtext('ChapterAtom/ChapterDisplay/ChapterString'),
                         'Changed')

    # Scenario: an ordered edition whose parts are all in the same file, stored out of time order. A failure means
    # the app marks it read-only, loses the flag or re-sorts it.
    def test_a_same_file_ordered_set_is_editable_keeps_its_order_and_its_flag(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        # Unpack: the ordered set and a plain set.
        ordered, plain = document['editions']
        # It is ordered...
        self.assertTrue(ordered['ordered'])
        # ...and editable.
        self.assertFalse(ordered['readOnly'])
        # No raw XML is kept because the app can rewrite it.
        self.assertIsNone(ordered['raw'])
        # Stored order is B then A.
        self.assertEqual([c['names'][0]['name'] for c in ordered['chapters']], ['Part B', 'Part A'])
        # Edit the first stored chapter.
        ordered['chapters'][0]['names'][0]['name'] = 'Changed'
        # Write and take the first edition entry.
        written = chapters.to_matroska_xml(document).findall('EditionEntry')[0]
        # Still ordered.
        self.assertEqual(written.findtext('EditionFlagOrdered'), '1')
        # Order kept, edit applied.
        self.assertEqual([a.findtext('ChapterDisplay/ChapterString') for a in written.findall('ChapterAtom')],
                         ['Changed', 'Part A'])

    # Scenario: run the checker on an ordered edition. A failure means the plain list rules (overlap, same start) are
    # wrongly applied to a play list, or a broken ordered chapter (no end) is not flagged.
    def test_the_checks_use_the_ordered_rules_for_an_ordered_set(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        # Problem codes for a 10 second file.
        codes = [p['code'] for p in chapters.check(document, 'mkv', duration=10 * 10 ** 9)]
        # The same start and overlap rules of a simple set do not apply; a play list in out-of-time order is fine.
        self.assertNotIn('overlap', codes)
        # Same-start rule also does not apply.
        self.assertNotIn('same-start', codes)
        # Remove the end of the first ordered chapter (ordered chapters need one).
        document['editions'][0]['chapters'][0]['end'] = None
        # Check again.
        problems = chapters.check(document, 'mkv', duration=10 * 10 ** 9)
        # An ordered-* problem or some error must appear.
        self.assertTrue(any(p['code'].startswith('ordered-') or p['level'] == 'error' for p in problems))
        # An error must name edition 0.
        self.assertTrue(any(p.get('edition') == 0 and p['level'] == 'error' for p in problems))

    # Scenario: save an ordered set as MP4 or MP3, which have only plain lists. A failure means an ordered set is
    # written as a plain list (wrong playback) or the loss is not reported.
    def test_an_ordered_set_is_never_the_plain_list_and_is_named_as_lost(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.ORDERED_SWAPPED)
        # The plain rows for MP4 (the ordered set must be skipped).
        rows, _ = chapters.plain_list(document, 'mp4')
        # Only the plain set's chapter remains; pick its English name or its first name.
        self.assertEqual([names['eng'] if 'eng' in names else list(names.values())[0] for _, _, names in rows], ['Plain'])
        # Loss phrases for an MP4 output.
        phrases, _ = chapters.losses_for(document, 'mp4')
        # One names the ordered set.
        self.assertTrue(any(p.startswith('chapter ordered:') for p in phrases))
        # The phrase is classified as the 'chapter-ordered' kind.
        self.assertEqual(loss_items.classify(next(p for p in phrases if p.startswith('chapter ordered:')))[0],
                         'chapter-ordered')
        # Only ordered sets: nothing can be written as plain marks.
        document['editions'].pop()
        # No plain rows remain.
        self.assertEqual(chapters.plain_list(document, 'mp4')[0], [])
        # MP3 reports it exactly once.
        self.assertEqual(sum(p.startswith('chapter ordered:') for p in chapters.losses_for(document, 'mp3')[0]), 1)
        # A Matroska output keeps it.
        self.assertEqual(chapters.losses_for(document, 'mkv')[0], [])

    # Scenario: a chapter with a segment UID (a link to another file). A failure means the set stays editable although
    # rewriting would drop the link.
    def test_segment_links_make_a_set_read_only(self):
        # Insert a ChapterSegmentUID after the first chapter UID of the second edition.
        xml = fx.RICH.replace('<ChapterUID>201</ChapterUID>',
                              '<ChapterUID>201</ChapterUID><ChapterSegmentUID>00112233445566778899aabbccddeeff'
                              '</ChapterSegmentUID>')
        # Parse and take the second edition.
        edition = chapters.from_matroska_xml(xml)['editions'][1]
        # It must be read-only.
        self.assertTrue(edition['readOnly'])
        # The link's hex id is kept on the chapter.
        self.assertEqual(edition['chapters'][0]['segmentUid'], '00112233445566778899aabbccddeeff')

    # Scenario: an element the app does not know (ChapterSkipType). A failure means unknown data is dropped by an
    # edit, which would lose information another program wrote.
    def test_unknown_elements_survive(self):
        # Insert the unknown element after the first chapter UID.
        xml = fx.RICH.replace('<ChapterUID>101</ChapterUID>', '<ChapterUID>101</ChapterUID><ChapterSkipType>1'
                              '</ChapterSkipType>')
        # Parse it.
        document = chapters.from_matroska_xml(xml)
        # It is kept in the chapter's 'extra' list.
        self.assertEqual(len(document['editions'][0]['chapters'][0]['extra']), 1)
        # Write it back.
        written = chapters.to_matroska_xml(document)
        # The element is still there with its value.
        self.assertEqual(written.find('EditionEntry/ChapterAtom/ChapterSkipType').text, '1')

    # Scenario: six malformed inputs (cut off, wrong root, not XML, a DOCTYPE entity, a chapter without times, a bad
    # time). A failure means a raw parser error escapes, or the DOCTYPE one is accepted (an XML entity attack
    # vector), or an empty input is not an empty document.
    def test_bad_xml_is_a_plain_value_error(self):
        # The bad inputs; adjacent bytes literals are joined by Python.
        for bad in (b'<Chapters><EditionEntry>', b'<Other/>', b'not xml at all',
                    b'<!DOCTYPE x [<!ENTITY a "b">]><Chapters/>',
                    b'<Chapters><EditionEntry><ChapterAtom/></EditionEntry></Chapters>',
                    b'<Chapters><EditionEntry><ChapterAtom><ChapterTimeStart>soon</ChapterTimeStart></ChapterAtom>'
                    b'</EditionEntry></Chapters>'):
            # Each must raise ValueError; msg shows which input failed.
            with self.assertRaises(ValueError, msg=bad):
                chapters.from_matroska_xml(bad)
        # Empty input is a valid empty document.
        self.assertEqual(chapters.from_matroska_xml(b'')['editions'], [])

    # Scenario: time text conversion. A failure means chapter times are read or shown wrongly, down to the
    # nanosecond.
    def test_times(self):
        # 1 h 2 min 3.5 s in nanoseconds.
        self.assertEqual(chapters.parse_time('1:02:03.5'), (3723 * NS) + 500_000_000)
        # Nine decimals are kept exactly.
        self.assertEqual(chapters.parse_time('00:00:01.000000001'), NS + 1)
        # Display form has three decimals.
        self.assertEqual(chapters.format_time(3_723_500_000_000), '1:02:03.500')
        # Matroska form has nine decimals.
        self.assertEqual(chapters.matroska_time(NS + 5), '00:00:01.000000005')
        # Five unusable inputs.
        for bad in ('', '5', '1:99', '1:2:3:4', 'x'):
            # Each must raise ValueError.
            with self.assertRaises(ValueError):
                chapters.parse_time(bad)

    # Scenario: language table lookups. A failure means a valid tag is refused, an invalid one accepted, or the
    # bibliographic (fre) and terminologic (fra) three-letter codes are mixed up.
    def test_languages_from_the_apps_list(self):
        # A regional tag is valid.
        self.assertTrue(chapters.valid_language('en-GB'))
        # und (undetermined) is valid.
        self.assertTrue(chapters.valid_language('und'))
        # Nonsense is not.
        self.assertFalse(chapters.valid_language('xx-nonsense'))
        # French, bibliographic code.
        self.assertEqual(chapters.iso_639_2('fr'), 'fre')
        # French, terminologic code.
        self.assertEqual(chapters.iso_639_2('fr', terminologic=True), 'fra')
        # A regional tag gives its language's code.
        self.assertEqual(chapters.iso_639_2('en-GB'), 'eng')
        # A language with no ISO 639-2 code gives und.
        self.assertEqual(chapters.iso_639_2('agq'), 'und')
        # Back from the bibliographic code.
        self.assertEqual(chapters.tag_from_iso('fre'), 'fr')
        # Back from the terminologic code.
        self.assertEqual(chapters.tag_from_iso('fra'), 'fr')

    # Scenario: fill missing UIDs twice. A failure means existing UIDs change, a new one clashes with another, or a
    # zero UID (invalid in Matroska) is produced.
    def test_uids_are_kept_and_new_ones_do_not_clash(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.RICH)
        # Fill missing UIDs (none are missing yet).
        chapters.fill_uids(document)
        # The first edition kept its UID.
        self.assertEqual(document['editions'][0]['uid'], 1111)
        # Add a chapter that has no UID assigned by the caller.
        document['editions'][1]['chapters'].append(chapters.new_chapter(NS, [{'name': 'x', 'language': 'en'}]))
        # Fill again; the new chapter gets one.
        chapters.fill_uids(document)
        # All UIDs in use (list comprehension copies the iterable).
        uids = [u for u in chapters.used_uids(document)]
        # 2 editions + 6 chapters: no UID was shared.
        self.assertEqual(len(uids), 2 + 6)
        # Zero is never used.
        self.assertNotIn(0, uids)


# Protects the chapter checker: every problem code (errors, warnings), the automatic fixes, and the loss lists per
# output format. A failure means a person could save chapters that break a player, or not be told what a format
# cannot keep.
class CheckTests(unittest.TestCase):
    # Helper (not a test): a one-edition document from the given chapters.
    def doc(self, *chapters_):
        # A default edition with uid 1.
        edition = chapters.new_edition(list(chapters_), default=True, uid=1)
        # Wrap with origin 'mkv'.
        return {'origin': 'mkv', 'editions': [edition]}

    # Helper (not a test): one chapter. Times are in tenths of a second (start * NS // 10), so ch(5) is 0.5 s;
    # end=None means no end; name='' means no names; extra keyword flags (hidden, enabled...) are set on it.
    def ch(self, start, end=None, name='A', uid=None, children=(), **flags):
        # new_chapter(start ns, names, uid, end ns); uid defaults to start + 10 so chapters differ.
        chapter = chapters.new_chapter(start * NS // 10, [{'name': name, 'language': 'en'}] if name else [],
                                       uid if uid is not None else start + 10,
                                       None if end is None else end * NS // 10)
        # Attach children.
        chapter['children'] = list(children)
        # Apply flags.
        chapter.update(flags)
        # The chapter dict.
        return chapter

    # Helper (not a test): the sorted set of problem codes the checker reports.
    def codes(self, document, **keywords):
        # Set comprehension removes duplicates; sorted makes the list stable.
        return sorted({p['code'] for p in chapters.check(document, **keywords)})

    # Scenario: two clean chapters. A failure means the checker invents problems for a good list.
    def test_a_clean_list_has_no_problems(self):
        # 30 tenths of a second = 3 s duration; chapters 0-1 s and 1-2 s.
        self.assertEqual(self.codes(self.doc(self.ch(0, 10), self.ch(10, 20, 'B')), duration=30 * NS // 10), [])

    # Scenario: one document per error code. A failure means that error is no longer detected.
    def test_each_error(self):
        # End equal to start.
        self.assertIn('end-not-after-start', self.codes(self.doc(self.ch(5, 5))))
        # Negative start.
        self.assertIn('start-before-zero', self.codes(self.doc(self.ch(-5))))
        # Start after the file's end (5 s in a 1 s file).
        self.assertIn('start-after-end', self.codes(self.doc(self.ch(50)), duration=10 * NS // 10))
        # NOTE: the `... if False else ...` makes the first branch dead code; only the second document (end 1 ms, less
        # than one 33 ms frame) is ever used.
        self.assertIn('too-short', self.codes(self.doc(self.ch(0, 0.0001 * 10)) if False else
                                              self.doc({**self.ch(0), 'end': 1_000_000}), frame_ns=33_000_000))
        # Two chapters at the same time.
        self.assertIn('same-start', self.codes(self.doc(self.ch(5, uid=1), self.ch(5, uid=2))))
        # A chapter with no names.
        self.assertIn('no-name', self.codes(self.doc(self.ch(0, name=''))))
        # UID 0 is invalid in Matroska.
        self.assertIn('zero-uid', self.codes(self.doc(self.ch(0, uid=0))))
        # Two chapters sharing UID 7.
        self.assertIn('duplicate-uid', self.codes(self.doc(self.ch(0, uid=7), self.ch(10, uid=7))))
        # An edition with no chapters.
        self.assertIn('empty-edition', self.codes(self.doc()))
        # A chapter with a language that does not exist.
        bad_language = self.ch(0)
        # Poison its language.
        bad_language['names'][0]['language'] = 'zz-nope'
        # The checker reports it.
        self.assertIn('bad-language', self.codes(self.doc(bad_language)))
        # A chapter with two names in the same language.
        twice = self.ch(0)
        # Add the second English name.
        twice['names'].append({'name': 'B', 'language': 'en'})
        # The checker reports it.
        self.assertIn('duplicate-language', self.codes(self.doc(twice)))

    # Scenario: overlapping chapters. Matroska can hold them (warning) but MP4 cannot (error). A failure means the
    # severity is wrong, the offered fix does nothing, or the fix does not clear the problem.
    def test_overlap_is_an_error_for_mp4_and_a_warning_for_mkv(self):
        # 0-3 s then 2-4 s: they overlap.
        document = self.doc(self.ch(0, 30), self.ch(20, 40, 'B'))
        # The overlap problems for each output.
        mkv = [p for p in chapters.check(document, 'mkv') if p['code'] == 'overlaps-next']
        # Same for MP4.
        mp4 = [p for p in chapters.check(document, 'mp4') if p['code'] == 'overlaps-next']
        # Warning for MKV, error for MP4.
        self.assertEqual((mkv[0]['level'], mp4[0]['level']), ('warning', 'error'))
        # The suggested fix is to end the first chapter where the next one starts.
        self.assertEqual(mp4[0]['fix'], 'end-at-next-start')
        # Apply the fix.
        chapters.apply_fix(document, mp4[0])
        # The first chapter now ends at 2 s.
        self.assertEqual(document['editions'][0]['chapters'][0]['end'], 20 * NS // 10)
        # No problems remain for MP4.
        self.assertEqual(self.codes(document, output='mp4'), [])

    # Scenario: a child chapter that extends past its parent. A failure means a malformed tree is allowed, or the
    # fit-to-parent fix does not work.
    def test_a_nested_time_outside_its_parent_blocks_and_can_be_fitted(self):
        # A child inside the parent (0.5-1.5 s).
        inside = self.ch(5, 15, 'in')
        # A child that ends at 4 s, past the parent's 2 s.
        outside = self.ch(15, 40, 'out', uid=77)
        # Parent 0-2 s with both children, followed by another chapter.
        document = self.doc(self.ch(0, 20, 'parent', children=[inside, outside]), self.ch(20, 30, 'next'))
        # Run the checker.
        problems = chapters.check(document, 'mkv')
        # Only the outside child is reported.
        found = [p for p in problems if p['code'] == 'outside-parent']
        # Exactly one.
        self.assertEqual(len(found), 1)
        # It is an error (blocks saving).
        self.assertEqual(found[0]['level'], 'error')
        # Path: chapter 0, child 1.
        self.assertEqual(found[0]['path'], [0, 1])
        # Apply the fix.
        chapters.apply_fix(document, found[0])
        # No problems remain.
        self.assertEqual(self.codes(document, output='mkv'), [])
        # The fixed child.
        child = document['editions'][0]['chapters'][0]['children'][1]
        # Its end is no later than its parent's end (2 s).
        self.assertLessEqual(child['end'], 20 * NS // 10)

    # Scenario: a child that starts before its parent. A failure means that case is not flagged.
    def test_siblings_inside_a_parent_must_not_start_before_it(self):
        # Parent 1-3 s with a child at 0.5 s.
        document = self.doc(self.ch(10, 30, children=[self.ch(5, 12, 'early')]))
        # The checker reports outside-parent.
        self.assertIn('outside-parent', self.codes(document))

    # Scenario: the RICH sample saved as MP4. A failure means the person is not warned that sets, nesting and hidden
    # flags are left out, or MKV output is wrongly warned.
    def test_unwritable_things_in_mp4_are_warnings_that_name_the_loss(self):
        # Parse the sample.
        rich = chapters.from_matroska_xml(fx.RICH)
        # Problem codes for an MP4 output.
        found = {p['code'] for p in chapters.check(rich, 'mp4')}
        # The three loss warnings must all be present (<= is the subset test).
        self.assertTrue({'edition-left-out', 'nesting-left-out', 'hidden-left-out'} <= found)
        # An MKV output must not report the first two.
        self.assertEqual({p['code'] for p in chapters.check(rich, 'mkv')} & {'edition-left-out', 'nesting-left-out'}, set())

    # Scenario: apply the 'name it' fix and the 'remove edition' fix. A failure means the fix does not change the
    # document as promised (default name 'Chapter 01', empty edition removed).
    def test_the_name_it_fix_and_remove_edition(self):
        # First chapter has no name.
        document = self.doc(self.ch(0, name=''), self.ch(10, name='B'))
        # The no-name problem.
        problem = [p for p in chapters.check(document) if p['code'] == 'no-name'][0]
        # Apply its fix.
        chapters.apply_fix(document, problem)
        # The chapter now has the numbered default name.
        self.assertEqual(document['editions'][0]['chapters'][0]['names'][0]['name'], 'Chapter 01')
        # Add an empty edition.
        document['editions'].append(chapters.new_edition([], uid=9))
        # The empty-edition problem.
        problem = [p for p in chapters.check(document) if p['code'] == 'empty-edition'][0]
        # Apply its fix.
        chapters.apply_fix(document, problem)
        # The empty edition is gone.
        self.assertEqual(len(document['editions']), 1)

    # Scenario: the new-UID fix and the snap-to-frame fix. A failure means duplicates stay or a time is not moved to
    # the nearest frame.
    def test_new_uid_fix_and_snap_to_frame(self):
        # Two chapters sharing UID 7.
        document = self.doc(self.ch(0, uid=7), self.ch(10, uid=7))
        # The duplicate-uid problem.
        problem = [p for p in chapters.check(document) if p['code'] == 'duplicate-uid'][0]
        # Apply its fix.
        chapters.apply_fix(document, problem)
        # Nothing is reported afterwards.
        self.assertEqual(self.codes(document), [])
        # One chapter starting at 50 ms, between frames.
        document = self.doc({**self.ch(0), 'start': 50_000_000})
        # Three frame times at about 30 fps.
        frames = [0, 33_333_333, 66_666_667]
        # The not-on-a-frame problem.
        problem = [p for p in chapters.check(document, frame_times=frames) if p['code'] == 'not-on-a-frame'][0]
        # Apply its fix with the frame list.
        chapters.apply_fix(document, problem, frames)
        # The start moved to the nearest frame, 33.3 ms (50 ms is closer to 33.3 than to 66.7).
        self.assertEqual(document['editions'][0]['chapters'][0]['start'], 33_333_333)

    # Scenario: 300 chapters. The older Nero style list holds at most 255. A failure means the warning appears for
    # MKV or is missing for MP4.
    def test_more_than_255_chapters_warns_for_mp4_only(self):
        # 300 chapters one second apart with distinct UIDs.
        many = [self.ch(number * 10, uid=number + 1) for number in range(300)]
        # MP4 warns.
        self.assertIn('too-many-for-nero', self.codes(self.doc(*many), output='mp4'))
        # MKV does not.
        self.assertNotIn('too-many-for-nero', self.codes(self.doc(*many), output='mkv'))

    # Scenario: the loss phrases for MP4, MP3 and MKV from the RICH sample. A failure means a loss is missing,
    # doubled, or reported for a format that keeps the thing.
    def test_loss_phrases_for_each_output(self):
        # Parse the sample.
        rich = chapters.from_matroska_xml(fx.RICH)
        # Phrases and notes for MP4.
        phrases, notes = chapters.losses_for(rich, 'mp4')
        # One phrase about extra chapter sets.
        self.assertEqual(sum(p.startswith('chapter set ') for p in phrases), 1)
        # One about nesting.
        self.assertEqual(sum(p.startswith('chapter nesting:') for p in phrases), 1)
        # At least one about hidden chapters.
        self.assertTrue(any(p.startswith('chapter hidden:') for p in phrases))
        # IDs are not kept.
        self.assertIn('chapter IDs not kept', phrases)
        self.assertFalse(any(p.startswith('chapter languages:') for p in phrases))  # French is held (D-121)
        # A note says the first chapter started somewhere other than 0.
        self.assertTrue(any('first chapter started' in n for n in notes))
        # Phrases for MP3, which has no language field.
        phrases, _ = chapters.losses_for(rich, 'mp3')
        # MP3 does lose the languages.
        self.assertTrue(any(p.startswith('chapter languages:') for p in phrases))
        # MKV loses nothing.
        self.assertEqual(chapters.losses_for(rich, 'mkv'), ([], []))

    # Scenario: a chapter with English and en-US names, saved as MP4. A failure means the regional variant is
    # reported as lost, or a case-only duplicate (en-us) is not refused.
    def test_regional_variants_are_kept_in_mp4_and_only_true_duplicates_are_left_out(self):
        # D-124: the elng box tells en and en-US apart, so both are kept; the same tag in another case is a duplicate.
        document = self.doc(self.ch(0))
        # The document came from an MP4.
        document['origin'] = 'mp4'
        # Two names: plain and US.
        document['editions'][0]['chapters'][0]['names'] = [
            {'name': 'Colour', 'language': 'en'}, {'name': 'Color', 'language': 'en-US'}]
        # Loss phrases for MP4.
        phrases, _ = chapters.losses_for(document, 'mp4')
        self.assertEqual(phrases, [])   # both are kept: the plain track is found by its own locale (D-125)
        # The plain rows and the language list.
        rows, languages = chapters.plain_list(document, 'mp4')
        # Both languages kept.
        self.assertEqual(languages, ['en', 'en-US'])
        # The first row holds both names by language.
        self.assertEqual(rows[0][2], {'en': 'Colour', 'en-US': 'Color'})
        # the same tag in another case is the same language: the document check refuses two of them in one chapter
        document['editions'][0]['chapters'][0]['names'].append({'name': 'Again', 'language': 'en-us'})
        # Problem codes.
        codes = [problem['code'] for problem in chapters.check(document, output='mp4')]
        # The duplicate is reported.
        self.assertIn('duplicate-language', codes)

    # Helper (not a test): the 'chapter language detail:' loss phrases for an output.
    def detail(self, document, output):
        # losses_for returns (phrases, notes); filter the phrases.
        return [p for p in chapters.losses_for(document, output)[0] if p.startswith('chapter language detail:')]

    # Scenario: en-ZA names saved to WebM, MP3, FLAC, Ogg and MP4, then und and plain en. A failure means the
    # person is told the wrong thing about how much of a language tag survives in a format.
    def test_language_detail_loss_items_for_webm_and_sound_formats(self):
        # Two chapters at 0 and 0.5 s.
        document = self.doc(self.ch(0), self.ch(5))
        # Name the first in en-ZA.
        document['editions'][0]['chapters'][0]['names'] = [{'name': 'One', 'language': 'en-ZA'}]
        # Name the second in en-ZA.
        document['editions'][0]['chapters'][1]['names'] = [{'name': 'Two', 'language': 'en-ZA'}]
        # WebM keeps only the code and the country.
        phrases = self.detail(document, 'webm')
        # The exact wording is shown to the person.
        self.assertEqual(phrases, ['chapter language detail: the tag en-ZA is kept only as the code eng and the country ZA'])
        # MKV loses nothing.
        self.assertEqual(chapters.losses_for(document, 'mkv'), ([], []))
        # Formats with no language field at all.
        for output in ('mp3', 'flac', 'ogg'):
            # Their detail phrases.
            phrases = self.detail(document, output)
            # The language of both names is not kept.
            self.assertEqual(phrases, ['chapter language detail: the language en-ZA of 2 chapter name(s) is not kept'],
                             output)
        # MP4 keeps the full tag in the elng box.
        phrases = self.detail(document, 'mp4')
        # So there is no detail loss.
        self.assertEqual(phrases, [])
        # und loses nothing anywhere; a plain en still loses its language in a format with no language field
        for chapter in document['editions'][0]['chapters']:
            # Set the language to undetermined.
            chapter['names'][0]['language'] = 'und'
        # Every output checked.
        for output in ('webm', 'mp3', 'flac', 'ogg', 'mp4'):
            # No detail phrase for und.
            self.assertEqual(self.detail(document, output), [], output)
        # Make the first name plain English.
        document['editions'][0]['chapters'][0]['names'][0]['language'] = 'en'
        self.assertEqual(self.detail(document, 'webm'), [])   # en is fully kept as eng
        # FLAC still loses it.
        self.assertEqual(len(self.detail(document, 'flac')), 1)

    # Scenario: classify tags by whether they say more than their three-letter code. A failure means a tag that
    # needs an 'elng' box (region, script, private use, no ISO code) is stored as a plain code, or a plain one gets
    # a needless box.
    def test_says_more_than_its_code(self):
        # Tags that carry extra information.
        for tag in ('en-ZA', 'zh-Hant-TW', 'yue', 'sh', 'hbs', 'es-419', 'x-private', 'en-Latn'):
            # Each says more.
            self.assertTrue(chapters.says_more(tag), tag)
        # Tags that are fully described by their code.
        for tag in ('en', 'fr', 'und', 'fil', 'haw', 'he', 'zh', 'sr'):
            # None says more.
            self.assertFalse(chapters.says_more(tag), tag)

    # Scenario: shift, stretch, generate sub-chapters, renumber, duplicate. A failure means a bulk edit gives wrong
    # times, names or UIDs.
    def test_modifications(self):
        # Parse the sample.
        document = chapters.from_matroska_xml(fx.RICH)
        # The first edition.
        edition = document['editions'][0]
        # Shift everything 0.5 s later.
        chapters.shift_times(edition['chapters'], 500_000_000)
        # 1 s becomes 1.5 s.
        self.assertEqual(edition['chapters'][0]['start'], 1_500_000_000)
        # Children shift too (1.2 s becomes 1.7 s).
        self.assertEqual(edition['chapters'][0]['children'][0]['start'], 1_700_000_000)
        # Double all times.
        chapters.stretch_times(edition['chapters'], Fraction(2))
        # 1.5 s becomes 3 s.
        self.assertEqual(edition['chapters'][0]['start'], 3_000_000_000)
        # A 10 second parent chapter.
        parent = chapters.new_chapter(0, [{'name': 'P', 'language': 'en'}], 5, 10 * NS)
        # Split it into four equal parts; used={5} tells the generator which UIDs are taken.
        chapters.generate_sub_chapters(parent, parts=4, pattern='Part {n}', language='en', used={5})
        # Parts start every 2.5 s.
        self.assertEqual([c['start'] for c in parent['children']], [0, 2_500_000_000, 5 * NS, 7_500_000_000])
        # The last part ends where the parent ends.
        self.assertEqual(parent['children'][-1]['end'], 10 * NS)
        # Rename the parts by number, two digits.
        chapters.renumber(parent['children'], 'Chapter {nn}')
        # The second part is "Chapter 02".
        self.assertEqual(parent['children'][1]['names'][0]['name'], 'Chapter 02')
        # A chapter with no end cannot be split.
        with self.assertRaises(ValueError):
            chapters.generate_sub_chapters(chapters.new_chapter(0), parts=2)
        # Duplicate the edition with fresh UIDs.
        clone = chapters.duplicate(edition, chapters.used_uids(document))
        # The edition UID differs.
        self.assertNotEqual(clone['uid'], edition['uid'])
        # All UIDs of the clone differ from the original's.
        self.assertTrue(chapters.used_uids({'editions': [clone]}).isdisjoint(chapters.used_uids({'editions': [edition]})))

    # Scenario: times given as {'ms':..} or {'frame':..} are turned into nanoseconds. A failure means a time typed
    # in milliseconds or frames is misread, or a frame number without a frame table, or text, is accepted.
    def test_resolving_times(self):
        # A one chapter document.
        document = self.doc(self.ch(0))
        # Start given as 1500 ms.
        document['editions'][0]['chapters'][0]['start'] = {'ms': 1500}
        # End given as frame 3.
        document['editions'][0]['chapters'][0]['end'] = {'frame': 3}
        # Resolve with a toy frame table: frame n is at n * 100 ns.
        chapters.resolve_times(document, lambda number: number * 100)
        # 1500 ms became nanoseconds.
        self.assertEqual(document['editions'][0]['chapters'][0]['start'], 1_500_000_000)
        # Frame 3 became 300 ns.
        self.assertEqual(document['editions'][0]['chapters'][0]['end'], 300)
        # A frame number with no frame table (None).
        document['editions'][0]['chapters'][0]['start'] = {'frame': 1}
        # Must be refused.
        with self.assertRaises(ValueError):
            chapters.resolve_times(document, None)
        # A text value.
        document['editions'][0]['chapters'][0]['start'] = 'later'
        # Must be refused.
        with self.assertRaises(ValueError):
            chapters.resolve_times(document, None)


# Protects reading chapters from real files in every supported container. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class ReadingTests(unittest.TestCase):
    # Once per class: a temp folder and one MKV carrying the RICH chapter XML.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # The sample MKV.
        cls.rich = fx.with_xml(cls.folder, fx.RICH)

    # Scenario: read the RICH MKV. A failure means the reader loses container info, edition structure, languages,
    # nesting or flags.
    def test_reading_an_mkv_with_sets_nesting_languages_and_flags(self):
        # Read the file.
        document, info = chapter_files.read_document(self.rich, fx.TOOLS)
        # Container detected as MKV.
        self.assertEqual(info['format'], 'mkv')
        # It has a video track.
        self.assertTrue(info['hasVideo'])
        # Duration about 4 s (within 0.1 s).
        self.assertAlmostEqual(info['duration'] / NS, 4.0, delta=0.1)
        # Two editions.
        self.assertEqual(len(document['editions']), 2)
        # The first.
        first = document['editions'][0]
        # Its UID.
        self.assertEqual(first['uid'], 1111)
        # Its name.
        self.assertEqual(first['names'][0]['name'], 'Main cut')
        # Chapter one's names in English and French.
        self.assertEqual([n['name'] for n in first['chapters'][0]['names']], ['One', 'Un'])
        # Its child chapter.
        self.assertEqual(first['chapters'][0]['children'][0]['names'][0]['name'], 'One-sub')
        # Hidden flag.
        self.assertTrue(first['chapters'][1]['hidden'])
        # Disabled flag.
        self.assertFalse(first['chapters'][2]['enabled'])
        # Origin recorded.
        self.assertEqual(document['origin'], 'mkv')

    # Scenario: a linked ordered set and a same-file ordered set. A failure means the linked one is editable, the
    # same-file one is not, or sorting an ordered set (which would change playback) is allowed.
    def test_reading_a_linked_ordered_set_keeps_it_read_only_and_a_same_file_one_editable(self):
        # MKV with the linked XML.
        mkv = fx.with_xml(self.folder, fx.LINKED, 'linked.mkv')
        # Read it.
        document, info = chapter_files.read_document(mkv, fx.TOOLS)
        # First edition is read-only.
        self.assertTrue(document['editions'][0]['readOnly'])
        # The inspect result tells the app the file has read-only parts.
        self.assertTrue(chapter_files.inspect_job(mkv, fx.TOOLS)['info']['readOnly'])
        # MKV with a same-file ordered set.
        same = fx.with_xml(self.folder, fx.ORDERED, 'ordered.mkv')
        # Read it.
        document, info = chapter_files.read_document(same, fx.TOOLS)
        # It is ordered...
        self.assertTrue(document['editions'][0]['ordered'])
        # ...and editable.
        self.assertFalse(document['editions'][0]['readOnly'])
        # The file-level read-only flag is off.
        self.assertFalse(chapter_files.inspect_job(same, fx.TOOLS)['info']['readOnly'])
        # A sort request on the ordered set.
        job = {'document': document, 'action': 'sort', 'edition': 0, 'path': []}
        # It is refused with this wording.
        with self.assertRaisesRegex(ValueError, 'not sorted by time'):
            chapter_files.modify_job(job)

    # Scenario: an MKV with no chapters. A failure means the reader invents or crashes on an empty file.
    def test_an_mkv_without_chapters_is_an_empty_document(self):
        # A plain clip as MKV.
        plain = fx.clip(self.folder, 'plain.mkv')
        # Read it.
        document, _ = chapter_files.read_document(plain, fx.TOOLS)
        # No editions.
        self.assertEqual(document['editions'], [])

    # Scenario: three QuickTime-family files made by FFmpeg with a text track and a Nero list. A failure means a
    # container's chapters are not read, or the format or video flag is wrong.
    def test_reading_mp4_mov_and_m4a_text_track_and_nero_list(self):
        # One sub-test per file name.
        for name in ('flat.mp4', 'flat.mov', 'flat.m4a'):
            with self.subTest(name=name):
                # Make the sample.
                path = fx.flat_mp4(self.folder, name)
                # Read it.
                document, info = chapter_files.read_document(path, fx.TOOLS)
                # The first edition's chapters.
                rows = document['editions'][0]['chapters']
                # Titles from the sample data.
                self.assertEqual([c['names'][0]['name'] for c in rows], ['Intro', 'Main'])
                # Start times 0 and 1.5 s.
                self.assertEqual([c['start'] for c in rows], [0, 1_500_000_000])
                # The format is the file extension.
                self.assertEqual(info['format'], name.split('.')[1])
                # Only M4A has no video.
                self.assertEqual(info['hasVideo'], name != 'flat.m4a')

    # Scenario: break the 'chap' track reference so only the Nero 'chpl' list is left. A failure means files that
    # only carry the older list lose their chapters.
    def test_mp4_with_only_a_nero_list_is_read(self):
        # Make the sample.
        path = fx.flat_mp4(self.folder, 'nero.mp4')
        # All bytes.
        data = path.read_bytes()
        # Break the chapter track reference so that only the list remains: rename 'chap' to 'xhap'.
        patched = self.folder / 'nero-only.mp4'
        # Write the patched copy (same length, so no offsets move).
        patched.write_bytes(data.replace(b'chap', b'xhap'))
        # Read it.
        document, _ = chapter_files.read_document(patched, fx.TOOLS)
        # The chapters come from the list.
        self.assertEqual([c['names'][0]['name'] for c in document['editions'][0]['chapters']], ['Intro', 'Main'])

    # Scenario: chapters in MP3 (ID3), FLAC and Opus (Vorbis comments). A failure means a sound format's chapters are
    # not read, or its video flag is wrong.
    def test_reading_mp3_flac_and_opus(self):
        # (file extension, FFmpeg audio encoder) pairs.
        for extension, codec in (('mp3', 'libmp3lame'), ('flac', 'flac'), ('opus', 'libopus')):
            with self.subTest(extension=extension):
                # The target file.
                target = self.folder / f'sound.{extension}'
                # FFmpeg arguments that write CHAPTERnnn and CHAPTERnnnNAME comments (the Vorbis comment convention).
                comments = []
                # Number the sample chapters from 1.
                for number, (start, _, title) in enumerate(fx.FLAT, 1):
                    # Time (ms to ns) and name comments; += on a list extends it.
                    comments += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                                 '-metadata', f'CHAPTER{number:03d}NAME={title}']
                if extension == 'mp3':
                    # NOTE: the `... 'for-mp3.mkv' if False else 'for-mp3.mp4'` always picks the .mp4 name (dead branch).
                    # MP3 takes its chapters from an MP4 source via -map_chapters 0.
                    fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', fx.flat_mp4(self.folder, 'for-mp3.mkv'
                           if False else 'for-mp3.mp4'), '-vn', '-map_chapters', '0', '-c:a', codec, target)
                else:
                    # FLAC and Opus take the metadata comments; chapters from the clip are dropped (-map_chapters -1).
                    fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', fx.clip(self.folder, f'{extension}.mp4'),
                           '-vn', '-map_chapters', '-1', '-c:a', codec, *comments, target)
                # Read the file.
                document, info = chapter_files.read_document(target, fx.TOOLS)
                # The first edition's chapters.
                rows = document['editions'][0]['chapters']
                # Titles.
                self.assertEqual([c['names'][0]['name'] for c in rows], ['Intro', 'Main'])
                # Second chapter starts at 1.5 s.
                self.assertEqual(rows[1]['start'], 1_500_000_000)
                # No video.
                self.assertFalse(info['hasVideo'])

    # Scenario: an MP4 with junk content, a FLAC that is really RIFF, and a .txt name. A failure means a raw parser
    # error escapes or an unsupported file is accepted.
    def test_files_that_are_not_what_they_say_are_refused_plainly(self):
        # Not a movie.
        bad = self.folder / 'bad.mp4'
        # Junk bytes.
        bad.write_bytes(b'not a movie at all')
        # Refused.
        with self.assertRaises(ValueError):
            chapter_files.read_document(bad, fx.TOOLS)
        # A WAV header in a .flac name.
        notflac = self.folder / 'bad.flac'
        # RIFF is the WAV container marker, not FLAC's 'fLaC'.
        notflac.write_bytes(b'RIFFxxxx')
        # Refused.
        with self.assertRaises(ValueError):
            chapter_files.read_document(notflac, fx.TOOLS)
        # A file type the feature does not support.
        with self.assertRaises(ValueError):
            chapter_files.family('notes.txt')

    # Scenario: the inspect result goes through JSON. A failure means it holds something JSON cannot carry, or a key
    # the Swift app expects is missing or extra.
    def test_the_read_command_output_is_json_with_the_expected_keys(self):
        # dumps then loads proves it is JSON clean.
        result = json.loads(json.dumps(chapter_files.inspect_job(self.rich, fx.TOOLS)))
        # Exactly these four keys.
        self.assertEqual(set(result), {'document', 'info', 'problems', 'losses'})
        # Container recognised.
        self.assertEqual(result['info']['format'], 'mkv')

    # Scenario: a check job with a time given as a frame number. A failure means the frame is not resolved against
    # the file's real frame times, the losses are wrong, or bad jobs are not refused.
    def test_check_job_resolves_frames_and_lists_losses(self):
        # The job: check the RICH document for an MP4 output.
        job = {'source': str(self.rich), 'output': 'mp4',
               'document': chapters.from_matroska_xml(fx.RICH)}
        # Express the second set's first start as frame 15.
        job['document']['editions'][1]['chapters'][0]['start'] = {'frame': 15}
        # Run the check.
        result = chapter_files.check_job(job, fx.TOOLS)
        # The real frame times of the file.
        times = chapter_files.frame_times(self.rich, fx.TOOLS)
        # Frame 15 was turned into its exact time in nanoseconds.
        self.assertEqual(result['document']['editions'][1]['chapters'][0]['start'], chapters.seconds_to_ns(times[15]))
        # Kinds of loss reported.
        kinds = {item['kind'] for item in result['losses']}
        # These four must be present.
        self.assertTrue({'chapter-sets', 'chapter-nesting', 'chapter-hidden', 'chapter-ids'} <= kinds)
        # MP4 holds languages, so none reported.
        self.assertNotIn('chapter-languages', kinds)
        # Kind to severity map.
        severities = {item['kind']: item['severity'] for item in result['losses']}
        # Dropping a set changes playback.
        self.assertEqual(severities['chapter-sets'], 'playback')
        # Dropping ids is cosmetic.
        self.assertEqual(severities['chapter-ids'], 'cosmetic')
        # An unsupported output.
        with self.assertRaises(ValueError):
            chapter_files.check_job({**job, 'output': 'avi'}, fx.TOOLS)
        # A document whose editions is text.
        with self.assertRaises(ValueError):
            chapter_files.check_job({'source': str(self.rich), 'document': {'editions': 'x'}}, fx.TOOLS)


# Protects the exact picture (frame) times the chapter snap and frame-number features rely on. Skipped without FFmpeg.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class FrameTimeTests(unittest.TestCase):
    # Once per class: a temp folder.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)

    # Helper (not a test): the exact frame times (as Fractions of a second) of a file's video.
    def times(self, path):
        # Delegates to the app's reader.
        return chapter_files.frame_times(path, fx.TOOLS)

    # Scenario: H.264 with B-frames (frames stored out of display order) in MP4 and MKV. A failure means frame times
    # are taken in storage order or rounded wrongly.
    def test_h264_with_b_frames_in_mp4_and_mkv(self):
        # Make the clip.
        mp4 = fx.clip(self.folder, 'h264.mp4')
        # Its frame times.
        times = self.times(mp4)
        # 4 s at 30 fps = 120 frames.
        self.assertEqual(len(times), 120)
        # Frame 0 is at time 0.
        self.assertEqual(chapters.frame_time(times, 0), 0)
        # Frame 1 is 1/30 s in nanoseconds.
        self.assertEqual(chapters.frame_time(times, 1), round(NS / 30))
        # Frame 90 is exactly 3 s.
        self.assertEqual(chapters.frame_time(times, 90), 3 * NS)
        # The same clip as MKV.
        mkv = self.folder / 'h264.mkv'
        # Stream copy keeps the frames.
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mp4, '-c', 'copy', mkv)
        self.assertEqual(self.times(mkv)[1], Fraction(33, 1000))  # Matroska's own clock is whole milliseconds

    # Scenario: HEVC at 23.976 fps (1001/24000 s per frame). A failure means NTSC style rates are rounded to 24 fps.
    # Skipped without the x265 encoder.
    @unittest.skipUnless(media.has_encoder('libx265'), 'x265 is needed')
    def test_hevc_at_23_976(self):
        # Make and read the clip.
        times = self.times(fx.clip(self.folder, 'hevc.mp4', media.HEVC))
        # Frame 1 is 1001/24000 s.
        self.assertEqual(chapters.frame_time(times, 1), round(Fraction(1001, 24000) * NS))
        # Frame 24 is 24 * 1001/24000 s (not exactly 1 s).
        self.assertEqual(chapters.frame_time(times, 24), round(Fraction(24 * 1001, 24000) * NS))

    # Scenario: a clip whose frame spacing changes (variable frame rate). A failure means the reader assumes a fixed
    # rate.
    def test_a_variable_frame_rate_clip(self):
        # The target file.
        out = self.folder / 'vfr.mp4'
        # Test pattern, 2 s at 30 fps; after frame 30 the setpts filter adds 0.1 s so spacing changes.
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=2',
               '-vf', 'setpts=if(gt(N\\,30)\\,PTS+0.1/TB\\,PTS)', '-fps_mode', 'vfr', '-c:v', 'libx264', '-g', '30', out)
        # Read the frame times.
        times = self.times(out)
        # Distinct gaps between neighbouring frames.
        gaps = sorted({times[i + 1] - times[i] for i in range(len(times) - 1)})
        self.assertGreater(len(gaps), 1)  # the rate really varies
        # The gap between frames 30 and 31 is reproduced exactly.
        self.assertEqual(chapters.frame_time(times, 31) - chapters.frame_time(times, 30),
                         round((times[31] - times[30]) * NS))

    # Scenario: ask for a frame past the end and a negative one. A failure means the lookup returns a time for a
    # picture that does not exist.
    def test_a_picture_that_does_not_exist_is_refused(self):
        # A 1 second clip.
        times = self.times(fx.clip(self.folder, 'few.mp4', seconds=1))
        # One past the last index.
        with self.assertRaises(ValueError):
            chapters.frame_time(times, len(times))
        # Negative index (Python would silently count from the end, so the app must refuse).
        with self.assertRaises(ValueError):
            chapters.frame_time(times, -1)

    # Scenario: an audio-only file. A failure means invented frame times are returned.
    def test_a_file_without_pictures_has_no_frame_times(self):
        # The target file.
        sound = self.folder / 'only.m4a'
        # One second of sine wave as AAC.
        fx.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', sound)
        # No frames.
        self.assertEqual(self.times(sound), [])


# Protects the worker's command line contract as the app calls it: output line format, exit status, error wording.
# Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class CommandTests(unittest.TestCase):
    """The worker's own command line, as the app calls it."""
    # Once per class: a temp folder and the sample MKV.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # The sample MKV.
        cls.rich = fx.with_xml(cls.folder, fx.RICH)

    # Helper (not a test): run the worker script as a child process with a minimal environment and return the
    # finished process (stdout, stderr and return code are captured as text).
    def call(self, *arguments):
        # Path of the worker script.
        script = Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py'
        # map(str, ...) turns Path arguments into text.
        return subprocess.run([sys.executable, str(script), *map(str, arguments)], capture_output=True, text=True,
                              env={'PATH': '/opt/homebrew/bin:/usr/bin:/bin', 'HOME': str(self.folder),
                                   'TMPDIR': str(self.folder)})

    # Helper (not a test): check the run succeeded and return the JSON after the MEEDYA_CHAPTERS= marker line.
    def payload(self, result):
        # Exit status 0; stderr is the failure message if not.
        self.assertEqual(result.returncode, 0, result.stderr)
        # The first stdout line that starts with the marker (IndexError if the worker printed none).
        line = [l for l in result.stdout.splitlines() if l.startswith('MEEDYA_CHAPTERS=')][0]
        # Remove the marker and parse the rest.
        return json.loads(line.removeprefix('MEEDYA_CHAPTERS='))

    # Scenario: read, check, shift and two failures through the real command line. A failure means the app's
    # command contract changed (marker line, keys, exit status 1, plain error text).
    def test_read_check_modify_and_a_failure(self):
        # --read-chapters on the sample.
        read = self.payload(self.call('--read-chapters', self.rich))
        # Two editions.
        self.assertEqual(len(read['document']['editions']), 2)
        # A check job for MOV output.
        job = {'source': str(self.rich), 'document': read['document'], 'output': 'mov'}
        # --check-chapters takes the job as JSON text.
        checked = self.payload(self.call('--check-chapters', json.dumps(job)))
        # The extra-sets loss is reported.
        self.assertIn('chapter-sets', {item['kind'] for item in checked['losses']})
        # --modify-chapters shifting edition 0 by 250 ms.
        shifted = self.payload(self.call('--modify-chapters', json.dumps(
            {'document': read['document'], 'action': 'shift', 'edition': 0, 'offsetMs': 250})))
        # 1 s + 250 ms.
        self.assertEqual(shifted['document']['editions'][0]['chapters'][0]['start'], 1_250_000_000)
        # A file that does not exist.
        failed = self.call('--read-chapters', self.folder / 'missing.mkv')
        # Exit status 1.
        self.assertEqual(failed.returncode, 1)
        # The message says so in plain words.
        self.assertIn('does not exist', failed.stderr)
        # A job with the wrong type for source.
        bad = self.call('--check-chapters', '{"source": 5}')
        # Exit status 1.
        self.assertEqual(bad.returncode, 1)
        # The message starts with the plain prefix, not a traceback.
        self.assertTrue(bad.stderr.startswith('Chapters:'))


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
