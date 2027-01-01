# Saving chapters in MKV and WebM without a remux (package C3, D-119, D-120).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: an end-to-end test of the in-place chapter save for Matroska (MKV) and WebM files. It builds small
# clips with FFmpeg, edits their chapters with MKVToolNix (mkvpropedit and mkvextract), and checks through the real
# worker code (src/engine/remux_helper.py save_chapters, src/engine/chapter_save.py, src/engine/chapter_files.py, src/engine/chapters.py) that the edit
# lands, that nothing else in the file changes, and that a failure leaves the original and no temporary files. The
# Trash is replaced by a folder (tests/chapter_saving.py Saver), so nothing real is deleted.
"""Generated clips only; real FFmpeg and MKVToolNix; the Trash is a folder. Nothing is played."""
# copy.deepcopy takes an independent snapshot of the intended document.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import copy
# Path builds file paths.
from pathlib import Path
# subprocess runs mkvextract, mkvpropedit and the command line worker.
import subprocess
# sys gives the import path and the Python interpreter path.
import sys
# tempfile makes the throwaway root folder.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps functions for fakes or failure injectors during one test.
from unittest.mock import patch

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Job level chapter functions: read, modify, revision.
import chapter_files
# Shared fixtures: sample chapter XML, tool paths, clip makers.
import chapter_fixtures as fx
# The in-place save engine under test.
import chapter_save
# The Saver test double that calls the worker's save step.
import chapter_saving as saving
# The chapter model.
import chapters
# Cancellation error and staging helpers.
import job_control
# Detects FFmpeg and encoders; runs commands.
import media_fixtures as media
# The worker whose save_chapters function is under test.
import remux_helper as worker

# One second in nanoseconds, the time unit Matroska chapters use.
NS = chapters.NS


# Build one chapter display name entry. Inputs: text and a language tag (default English). Output: the dict form.
def name(text, language='en'):
    # The model stores a display name as {'name': ..., 'language': ...}.
    return {'name': text, 'language': language}


# Protects saving chapters into MKV and WebM in place: edits must land exactly, other content (tags, attachments,
# packets) must stay byte-for-byte, cancelled or refused saves must leave the original untouched, and the app must
# never trash a file it could not replace. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SaveMkvTests(unittest.TestCase):
    # Once per class: a temp root and a 6 second MP4 clip that tests turn into MKVs.
    @classmethod
    def setUpClass(cls):
        # Create the throwaway folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.root = Path(folder.name)
        # Counter that gives each test its own sub folder.
        cls.number = 0
        # The shared source clip.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    # Before each test: a fresh numbered folder and a Saver in it.
    def setUp(self):
        # Next case number (stored on the class so it keeps counting).
        SaveMkvTests.number += 1
        # This test's own folder.
        self.folder = self.root / f'case{self.number}'
        # Create it.
        self.folder.mkdir()
        # The save helper (fake Trash folder, tool paths).
        self.saver = saving.Saver(self.folder)

    # Helper (not a test): make an MKV from the base clip with the given chapter XML (default: the two-set RICH sample).
    def rich(self, name='rich.mkv', xml=fx.RICH):
        # fx.with_xml muxes the clip and the XML into a new MKV in this test's folder.
        return fx.with_xml(self.folder, xml, name, source=self.base)

    # Helper (not a test): the top level chapter list of one edition of a document.
    def tops(self, document, edition=0):
        # Editions hold a list of chapters; edition 0 is the first set.
        return document['editions'][edition]['chapters']

    # Helper (not a test): run a save with the given edit, then read the file back and return its document.
    def saved(self, path, change):
        # Save through the worker.
        self.saver.save(path, change)
        # Return only the document (index 0) of the (document, info) pair.
        return self.saver.read(path)[0]

    # Region, script, Cantonese and Serbo-Croatian tags (LT0, measured refusals of 3 December 2026) ----------------
    # Scenario: add a chapter name with each of several language tags and read it back. A failure means a tag is
    # refused by mkvpropedit or comes back in the wrong case (for example hbs must become sh).
    def test_language_tags_with_region_script_yue_and_sh_save_and_read_back(self):
        # The new tag 'sr-Latn-RS' and 'es-419' and 'de-CH-1996' are checked in LT1 against the registry; here the
        # tags the app listed already, in the case the picker stored (lower case) and the proper case.
        wanted = {'en-ZA': 'en-ZA', 'en-za': 'en-ZA', 'zh-Hant-TW': 'zh-Hant-TW', 'zh-hant-tw': 'zh-Hant-TW',
                  'sr-latn': 'sr-Latn', 'es-419': 'es-419', 'yue': 'yue', 'sh': 'sh', 'hbs': 'sh'}
        # One sub-test per tag so a failure names the tag.
        for tag, expected in wanted.items():
            with self.subTest(tag=tag):
                # A fresh file for this tag.
                path = self.rich(f'tag-{tag}.mkv')

                # The edit: add a second name to the first chapter of the second set, in this tag.
                # (tag=tag binds the loop variable now; a plain closure would see only the last value.)
                def change(document, tag=tag):
                    # Append the tagged name.
                    self.tops(document, 1)[0]['names'].append(name('Tagged', tag))
                # Save and read back.
                document = self.saved(path, change)
                # Collect the languages of that chapter's names.
                languages = [n['language'] for n in self.tops(document, 1)[0]['names']]
                # The expected canonical tag must be among them.
                self.assertIn(expected, languages)
                # No temporary files left.
                self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: a WebM file given an en-ZA name. A failure means the region is lost entirely or the script is kept
    # where WebM cannot hold it. Skipped when the VP9 or Opus encoder is missing.
    def test_a_webm_with_a_regional_tag_saves_and_keeps_only_the_code_and_country(self):
        # Measured with MKVToolNix 103.0 and 104.0: WebM keeps no ChapLanguageIETF, but mkvpropedit adds ChapterCountry.
        webm = self.folder / 'regional.webm'
        # WebM allows only VP8/VP9/AV1 video with Vorbis/Opus audio; skip when FFmpeg lacks the encoders.
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        # Encode the base clip to WebM (200 kbit/s video keeps it small).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        # The edit: add an edition with one chapter named in en-ZA.
        def change(document):
            # A default edition holding the chapter.
            document['editions'].append(chapters.new_edition([chapters.new_chapter(0, [name('Tagged', 'en-ZA')])], True))
        # Save and read back.
        document = self.saved(webm, change)
        # The first name of the first chapter.
        entry = self.tops(document)[0]['names'][0]
        self.assertEqual(entry['language'], 'en')   # the region is kept only as a country; the script would go
        # The region came back as the lower-case country code.
        self.assertEqual(entry.get('country'), 'za')

    # Scenario: pure conversion rules, no files. A failure means the three-letter code rule or tag capitalisation
    # changed (own code, else the parent language's, else und).
    def test_the_legacy_code_follows_own_code_then_parent_then_und(self):
        # Cantonese borrows the Chinese macrolanguage code (bibliographic).
        self.assertEqual(chapters.iso_639_2('yue'), 'chi')
        # Terminologic form of the same.
        self.assertEqual(chapters.iso_639_2('yue', terminologic=True), 'zho')
        # Serbo-Croatian has no code.
        self.assertEqual(chapters.iso_639_2('sh'), 'und')
        # Neither does its three-letter spelling.
        self.assertEqual(chapters.iso_639_2('hbs'), 'und')
        # A regional tag uses its language's code.
        self.assertEqual(chapters.iso_639_2('en-ZA'), 'eng')
        # BCP 47 case: language lower, script Title, region UPPER.
        self.assertEqual(chapters.case_tag('zh-hant-tw'), 'zh-Hant-TW')
        # hbs is folded to sh.
        self.assertEqual(chapters.case_tag('hbs'), 'sh')
        # A numeric UN M.49 region stays as is.
        self.assertEqual(chapters.case_tag('es-419'), 'es-419')

    # Adding and editing --------------------------------------------------------------------------------------
    # Scenario: insert chapters at the start, middle and end of the second set. A failure means order, count of the
    # first set, the original (moved to the fake Trash unchanged) or temp files are wrong.
    def test_add_before_after_at_the_start_and_at_the_end(self):
        # Make the sample.
        path = self.rich()
        # Fingerprint before the save.
        before = saving.sha(path)

        # The edit: three insertions.
        def change(document):
            # The second set's chapters.
            rows = self.tops(document, 1)
            # New first chapter.
            rows.insert(0, chapters.new_chapter(0, [name('At start')]))
            # New last chapter at 5 s.
            rows.append(chapters.new_chapter(5 * NS, [name('At end')]))
            # New chapter in the middle at 2 s (position 2, after the old first).
            rows.insert(2, chapters.new_chapter(2 * NS, [name('After')]))
        # Save and read back.
        document = self.saved(path, change)
        # The names must be in time order.
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document, 1)],
                         ['At start', 'Second set', 'After', 'At end'])
        self.assertEqual(len(self.tops(document)), 3)   # the first set is as it was
        # The file on disk changed.
        self.assertNotEqual(saving.sha(path), before)
        self.assertEqual(saving.sha(self.saver.trash / f'1-{path.name}'), before)  # the original, untouched, in the Trash
        # No temporary files left.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: move a chapter, rename it and give it two more language names. A failure means a field of the edit
    # was not written or the names came back in a different order.
    def test_edit_a_time_a_name_and_add_a_second_language(self):
        # Make the sample.
        path = self.rich()

        # The edit on the first chapter of the second set.
        def change(document):
            # Pick the chapter.
            chapter = self.tops(document, 1)[0]
            # New start time, 0.7 s in nanoseconds.
            chapter['start'] = 700_000_000
            # Rename the existing name.
            chapter['names'][0]['name'] = 'Renamed'
            # French name.
            chapter['names'].append(name('Deuxième', 'fr'))
            # German name.
            chapter['names'].append(name('Zweiter', 'de'))
        # Save and read back.
        document = self.saved(path, change)
        # Re-pick the chapter from the saved file.
        chapter = self.tops(document, 1)[0]
        # The new start time was stored exactly.
        self.assertEqual(chapter['start'], 700_000_000)
        # Names and languages are in the written order.
        self.assertEqual([(n['name'], n['language']) for n in chapter['names']],
                         [('Renamed', 'en'), ('Deuxième', 'fr'), ('Zweiter', 'de')])

    # Scenario: add nested chapters and a third edition, then compare the whole document with what was intended. A
    # failure means any structure (children, edition names, uids, the single default) is lost or altered.
    def test_add_a_sub_chapter_and_an_edition_and_they_round_trip_exactly(self):
        # Make the sample.
        path = self.rich()
        # Box to carry the intended document out of the nested function.
        intended = {}

        # The edit.
        def change(document):
            # A child chapter under the first chapter of the first set.
            self.tops(document)[0]['children'].append(chapters.new_chapter(1_500_000_000, [name('Deeper')],
                                                                         end=1_700_000_000))
            # The child just added.
            deep = self.tops(document)[0]['children'][0]
            # A grandchild under it.
            deep['children'].append(chapters.new_chapter(1_250_000_000, [name('Deepest')], end=1_300_000_000))
            # Put chapters in start order as the app does.
            chapters.sort_chapters(self.tops(document))
            # A third edition with one chapter.
            new = chapters.new_edition([chapters.new_chapter(0, [name('Third set')])])
            # Give the edition a name.
            new['names'] = [name('Director', 'en')]
            # Add it.
            document['editions'].append(new)
            # Assign UIDs to anything that has none yet.
            chapters.fill_uids(document)
            # Snapshot what should be written.
            intended['document'] = copy.deepcopy(document)
        # Save and read back.
        document = self.saved(path, change)
        # Three editions now.
        self.assertEqual(len(document['editions']), 3)
        # The read-back equals the intended document passed through the XML form.
        self.assertEqual(document, self.normalised(intended['document']))
        # Exactly one edition is the default.
        self.assertEqual(sum(e['default'] for e in document['editions']), 1)
        # The edition name survived.
        self.assertEqual(document['editions'][2]['names'], [name('Director', 'en')])
        # Ask mkvextract directly for the chapter XML, bypassing the app's reader.
        again = subprocess.run([fx.MKVEXTRACT, str(path), 'chapters', '-'], capture_output=True, text=True).stdout
        # Three edition entries exist in the file itself.
        self.assertEqual(again.count('<EditionEntry>'), 3)

    # Helper (not a test): the document that reading the file should produce, made by writing it to chapter XML and
    # parsing it again.
    def normalised(self, document):
        """What reading the intended document back should give: the document through the XML it is written as."""
        # export_xml gives text; from_matroska_xml wants bytes.
        return chapters.from_matroska_xml(chapters.export_xml(document).encode())

    # Scenario: chain six bulk operations (duplicate edition and chapter, generate parts, renumber, shift, stretch)
    # and save. A failure means one of the operations misbehaves or the saved file does not match the chain.
    def test_duplicate_an_edition_and_a_chapter_generate_renumber_shift_stretch(self):
        # Make the sample.
        path = self.rich()

        # Apply the operations one after another and keep the final document on self.
        def change(document):
            # Short name for the helper defined below (it exists by the time change() is called).
            run = worker_modify
            # Copy edition 0 as a new edition.
            document = run(document, action='duplicate-edition', edition=0)
            # Copy the first chapter inside edition 1.
            document = run(document, action='duplicate-chapter', edition=1, path=[0])
            document['editions'][1]['chapters'][1]['start'] += 50_000_000  # a copy needs its own time
            # Split the first chapter of edition 0 into two generated parts named "Part 1", "Part 2".
            document = run(document, action='generate', edition=0, path=[0], parts=2, pattern='Part {n}', language='en')
            # Rename the children by number ("Chapter N").
            document = run(document, action='renumber', edition=0, path=[0])
            # Move every chapter of edition 2 later by 100 ms.
            document = run(document, action='shift', edition=2, offsetMs=100)
            # Then halve the times of edition 2 (a factor of 1/2).
            document = run(document, action='stretch', edition=2, factor='1/2')
            # Hand the result out of the function.
            self.document = document

        # Apply one bulk action and return only the resulting document.
        def worker_modify(document, **job):
            # modify_job takes the document plus the action fields in one dict.
            return chapter_files.modify_job({'document': document, **job})['document']

        # Read the file's current document.
        saved = self.saver.read(path)[0]
        # Run the chain (sets self.document).
        change(saved)
        # Build the save job by hand because the edit was applied outside Saver.save.
        job = {'source': str(path), 'document': self.document, 'revision': chapter_files.revision(path),
               'replaceOriginal': True}
        # Use the fake Trash and hide the progress output while saving.
        with patch.object(worker, 'trash_original', side_effect=self.saver.fake_trash), patch('builtins.print'):
            # Run the real save.
            worker.save_chapters(job, self.saver.tools)
        # Read the result back.
        document = self.saver.read(path)[0]
        # Three editions: original, copy, and the second set.
        self.assertEqual(len(document['editions']), 3)
        # Each has its own UID.
        self.assertEqual(len({e['uid'] for e in document['editions']}), 3)
        # The duplicated chapter has the same names...
        self.assertEqual(self.tops(document, 1)[0]['names'], self.tops(document, 1)[1]['names'])
        # ...but a different UID.
        self.assertNotEqual(self.tops(document, 1)[0]['uid'], self.tops(document, 1)[1]['uid'])
        # The generated parts are named by the renumber step.
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document)[0]['children']][:2], ['Chapter 1', 'Chapter 2'])
        self.assertEqual(self.tops(document, 2)[0]['start'], round((500_000_000 + 100_000_000) / 2))  # the second set, 0.5 s, after the copy

    # Scenario: remove every edition. A failure means the file keeps stale chapters or mkvextract still prints XML.
    def test_delete_all_chapters(self):
        # Make the sample.
        path = self.rich()
        # Empty the editions list and save.
        document = self.saved(path, lambda d: d['editions'].clear())
        # The reader reports no editions.
        self.assertEqual(document['editions'], [])
        # And mkvextract prints nothing at all for chapters.
        self.assertEqual(subprocess.run([fx.MKVEXTRACT, str(path), 'chapters', '-'], capture_output=True).stdout.strip(),
                         b'')

    # Scenario: a WebM with nested chapters. A failure means WebM saving differs from MKV (names, nesting, default
    # language) or the file is no longer reported as WebM.
    def test_a_webm_is_saved_the_same_way(self):
        # The target file.
        webm = self.folder / 'clip.webm'
        # Skip when FFmpeg lacks VP9 or Opus.
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        # Encode the base clip as WebM.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        # The edit: an edition with two chapters, the second having a French child.
        def change(document):
            # Edition with "Only" at 0 and "Nested parent" at 1 s.
            document['editions'].append(chapters.new_edition([chapters.new_chapter(0, [name('Only')]),
                                                              chapters.new_chapter(NS, [name('Nested parent')])], True))
            # Child chapter just after its parent starts.
            self.tops(document)[1]['children'].append(chapters.new_chapter(NS + 1, [name('Nested', 'fr')]))
        # Save and read back.
        document = self.saved(webm, change)
        # Top level names in order.
        self.assertEqual([c['names'][0]['name'] for c in self.tops(document)], ['Only', 'Nested parent'])
        # The child kept its French name.
        self.assertEqual(self.tops(document)[1]['children'][0]['names'][0], name('Nested', 'fr'))
        self.assertEqual(self.tops(document)[0]['names'][0]['language'], 'en')  # English is WebM's default language
        # The container is still recognised as WebM.
        self.assertEqual(self.saver.read(webm)[1]['format'], 'webm')

    # Scenario: a hidden chapter in a WebM. A failure means the save goes ahead and silently drops the flag, which
    # the WebM format cannot hold.
    def test_a_webm_refuses_hidden_chapters_because_it_cannot_hold_the_flag(self):
        # The target file.
        webm = self.folder / 'flags.webm'
        # Skip when FFmpeg lacks VP9 or Opus.
        if not media.has_encoder('libvpx-vp9') or not media.has_encoder('libopus'):
            self.skipTest('VP9 and Opus are needed')
        # Encode the base clip as WebM.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c:v', 'libvpx-vp9', '-b:v', '200k',
                  '-c:a', 'libopus', webm)

        # The edit: one hidden chapter.
        def change(document):
            # A chapter named Hid.
            chapter = chapters.new_chapter(0, [name('Hid')])
            # Set the hidden flag.
            chapter['hidden'] = True
            # Add it in a default edition.
            document['editions'].append(chapters.new_edition([chapter], True))
        # The save must be refused with this wording.
        with self.assertRaisesRegex(ValueError, 'WebM file cannot hold'):
            self.saver.save(webm, change)

    # Safety -------------------------------------------------------------------------------------------------
    # Scenario: give the file a global tag and an attached picture, then rename one chapter. A failure means the
    # save altered tags, attachments, track layout or any media packet.
    def test_everything_else_in_the_file_is_unchanged(self):
        # Make the sample.
        path = self.rich()
        # A Matroska tags file with a global TITLE tag.
        tags = self.folder / 'tags.xml'
        # Write the XML text (two string literals joined by Python).
        tags.write_text('<?xml version="1.0"?><Tags><Tag><Targets/><Simple><Name>TITLE</Name><String>Kept</String>'
                        '</Simple></Tag></Tags>')
        # A tiny red picture to attach.
        picture = self.folder / 'cover.jpg'
        # FFmpeg draws one 16x16 red frame to a JPEG.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=16x16', '-frames:v', '1', picture)
        # mkvpropedit adds the tag and the attachment in place.
        subprocess.run([fx.MKVPROPEDIT, str(path), '--tags', f'global:{tags}', '--add-attachment', str(picture)],
                       check=True, capture_output=True)
        # Track and attachment summary before the save.
        before = chapter_save.identification(path, fx.TOOLS)
        # Hash of all media packets before the save.
        digest = chapter_save.packet_digest(path, fx.TOOLS)
        # Rename the first chapter (__setitem__ is a lambda friendly way to assign).
        self.saved(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Changed')))
        # The summary is identical afterwards.
        self.assertEqual(chapter_save.identification(path, fx.TOOLS), before)
        # So are the media packets.
        self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)
        # Precondition: the attachment really was there.
        self.assertEqual(len(before['attachments']), 1)

    # Scenario: an ordered edition (chapters played in stored order, not time order) whose stored order is B then A.
    # A failure means the save re-sorts it by time and changes how the file plays.
    def test_a_same_file_ordered_set_is_saved_in_its_stored_order(self):
        # Make the sample from the swapped-order XML.
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        # Read the first edition before any change.
        before = self.saver.read(path)[0]['editions'][0]
        # An ordered edition in the same file is editable.
        self.assertFalse(before['readOnly'])
        # Rename its first stored chapter.
        document = self.saved(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        # The edition after the save.
        saved = document['editions'][0]
        # Still ordered.
        self.assertTrue(saved['ordered'])
        # Stored order kept: B2 first, A second.
        self.assertEqual([c['names'][0]['name'] for c in saved['chapters']], ['Part B2', 'Part A'])
        # Start times kept as well (B at 2 s, A at 0 s).
        self.assertEqual([c['start'] for c in saved['chapters']], [2 * NS, 0])

    # Scenario: edit set 2 while set 1 is a linked ordered edition (it points at other files). A failure means the
    # read-only set's raw XML was changed by the save.
    def test_a_linked_ordered_set_stays_byte_identical_while_another_set_is_edited(self):
        # Make the sample from the linked XML.
        path = self.rich('ordered.mkv', fx.LINKED)
        # The linked set as first read.
        original = self.saver.read(path)[0]['editions'][0]
        # It is read-only.
        self.assertTrue(original['readOnly'])
        # Edit a chapter name in the second set.
        document = self.saved(path, lambda d: d['editions'][1]['chapters'][0]['names'][0].update(name='Edited'))
        # The linked set's raw text is unchanged.
        self.assertEqual(document['editions'][0]['raw'], original['raw'])
        # The edit landed in the second set.
        self.assertEqual(document['editions'][1]['chapters'][0]['names'][0]['name'], 'Edited')

    # Scenario: a child chapter that ends after its parent. A failure means a malformed tree is written, or the
    # file, temp files or Trash are touched before the refusal.
    def test_a_sub_chapter_outside_its_parent_blocks_the_save_and_changes_nothing(self):
        # Make the sample.
        path = self.rich()
        # Fingerprint before.
        before = saving.sha(path)

        # The edit: push the child's end to 9 s, past the parent's end.
        def change(document):
            # Set the child end.
            self.tops(document)[0]['children'][0]['end'] = 9 * NS
        # The save must be refused with this wording.
        with self.assertRaisesRegex(ValueError, 'inside its parent'):
            self.saver.save(path, change)
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])
        # Nothing moved to the fake Trash.
        self.assertEqual(list(self.saver.trash.iterdir()), [])

    # WP-5 of #392: the saved editions are read back and compared with what was meant to be written ----------------
    # Scenario: sabotage the XML writer so one start time is off by 1 ns. A failure means the read-back verification
    # does not catch a wrong write, so a bad file would replace the good one.
    def test_a_tampered_ordered_edition_is_refused_and_the_original_is_kept(self):
        # The writer is fed chapter XML whose second range starts 1 nanosecond late; the read-back must catch it.
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        # Fingerprint before.
        before = saving.sha(path)
        # Keep the real writer to call through.
        real = chapters.export_xml

        # The saboteur: replace the first zero time with 1 ns.
        def tampered(document):
            # str.replace with count 1 changes only the first occurrence.
            return real(document).replace('00:00:00.000000000', '00:00:00.000000001', 1)
        # Install it for the duration of the save.
        with patch.object(chapters, 'export_xml', tampered):
            # The save must be refused, saying the start time differs and nothing was changed.
            with self.assertRaisesRegex(ValueError, 'start time.*Nothing was changed'):
                self.saver.save(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])
        # Nothing moved to the fake Trash.
        self.assertEqual(list(self.saver.trash.iterdir()), [])

    # Scenario: an honest save of the ordered sample. A failure means ids, flags or exact nanosecond times drift
    # when written and read back.
    def test_a_good_ordered_save_reads_back_with_the_same_ids_flags_and_exact_times(self):
        # Make the sample.
        path = self.rich('swapped.mkv', fx.ORDERED_SWAPPED)
        # Rename a chapter and read back.
        document = self.saved(path, lambda d: d['editions'][0]['chapters'][0]['names'][0].update(name='Part B2'))
        # The first edition.
        edition = document['editions'][0]
        # Still ordered.
        self.assertTrue(edition['ordered'])
        # Edition UID from the sample XML.
        self.assertEqual(edition['uid'], 9001)
        # (uid, start, end) of each chapter, in stored order.
        self.assertEqual([(c['uid'], c['start'], c['end']) for c in edition['chapters']],
                         [(9101, 2 * NS, 4 * NS), (9102, 0, 2 * NS)])
        # The second edition keeps the default flag.
        self.assertTrue(document['editions'][1]['default'])

    # Scenario: feed verify_editions eight deliberately different XML texts. A failure means one kind of difference
    # (id, flag, time, name, link, count) is no longer detected, or its message no longer says what differs.
    def test_verify_editions_names_each_kind_of_difference(self):
        # Imported here because only this test needs it.
        from xml.etree import ElementTree
        # The reference XML.
        base = fx.ORDERED_SWAPPED
        # Parse text into an element tree.
        root = lambda text: ElementTree.fromstring(text)
        # Identical inputs must pass silently.
        chapter_save.verify_editions(root(base), root(base))
        # Expected message fragment mapped to the changed XML that should produce it.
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
        # One sub-test per kind of difference.
        for expected, changed in cases.items():
            with self.subTest(expected=expected):
                # The comparison must raise, naming the difference and saying nothing was changed.
                with self.assertRaisesRegex(ValueError, expected + '.*Nothing was changed'):
                    chapter_save.verify_editions(root(base), root(changed))
        # A different number of editions is also named.
        with self.assertRaisesRegex(ValueError, '1 chapter sets but 2'):
            chapter_save.verify_editions(root(base), root(base[:base.index('<EditionEntry>', 60) ] + '</Chapters>'))

    # Scenario: save without consent to replace, then save after the file grew by one byte. A failure means the
    # worker would replace a file the person did not agree to replace, or one changed since it was read.
    def test_refused_without_the_agreement_or_after_the_file_changed(self):
        # Make the sample.
        path = self.rich()
        # replace=False means the person did not agree to replace the file.
        with self.assertRaisesRegex(ValueError, 'replaces the file'):
            self.saver.save(path, lambda d: None, replace=False)
        # Read the document and the revision (file fingerprint) now.
        document, info = self.saver.read(path)
        # Append one byte, as if another program changed the file.
        with open(path, 'ab') as file:
            # A NUL byte is enough to change the size.
            file.write(b'\0')
        # The job with the now outdated revision.
        job = {'source': str(path), 'document': document, 'revision': info['revision'], 'replaceOriginal': True}
        # The worker must notice and refuse.
        with self.assertRaisesRegex(ValueError, 'changed while'):
            worker.save_chapters(job, self.saver.tools)

    # Scenario: the drive cannot clone files (copy on write) and free space is faked as 1000 bytes. A failure means
    # the save starts a full copy it cannot finish, and may leave a partial file.
    def test_a_full_copy_without_room_is_refused_before_writing(self):
        # Make the sample.
        path = self.rich()
        # Fingerprint before.
        before = saving.sha(path)
        # Pretend cloning fails and only 1000 bytes are free (a tiny stand-in object with a .free attribute).
        with patch.object(chapter_save, 'clone', return_value=False), \
                patch.object(chapter_save.shutil, 'disk_usage', return_value=type('U', (), {'free': 1000})()):
            # The save must be refused for lack of space.
            with self.assertRaisesRegex(ValueError, 'not enough room'):
                self.saver.save(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('X')))
        # File unchanged.
        self.assertEqual(saving.sha(path), before)
        # No temporary files.
        self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: cloning fails but there is room. A failure means the fallback full copy does not work.
    def test_a_full_copy_is_made_when_the_drive_cannot_clone(self):
        # Make the sample.
        path = self.rich()
        # Force the full copy path.
        with patch.object(chapter_save, 'clone', return_value=False):
            # Save a rename.
            document = self.saved(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Copied')))
        # The rename landed.
        self.assertEqual(self.tops(document)[0]['names'][0]['name'], 'Copied')

    # Scenario: cancel at each of four stages in turn (copy, tool run, packet check, trash and publish). A failure
    # means a cancel leaves the original altered or leaves temporary files.
    def test_stopping_at_every_stage_leaves_the_original_untouched_and_nothing_behind(self):
        # Make the sample.
        path = self.rich()
        # Fingerprint before.
        before = saving.sha(path)
        # (module, function name) pairs, in the order the save runs them.
        stages = ((chapter_save, 'staged_copy'), (chapter_save, 'run_tool'), (chapter_save, 'packet_digest'),
                  (worker, 'trash_original_and_publish'))
        # One sub-test per stage.
        for module, function in stages:
            with self.subTest(stage=function):
                # Make that stage raise the cancellation error.
                with patch.object(module, function, side_effect=job_control.Cancelled()):
                    # The save must end with Cancelled.
                    with self.assertRaises(job_control.Cancelled):
                        self.saver.save(path, lambda d: self.tops(d)[0]['names'].__setitem__(0, name('Stop')))
                # File unchanged.
                self.assertEqual(saving.sha(path), before)
                # No temporary files.
                self.assertEqual(self.saver.leftovers(path), [])

    # Scenario: run the real command line program without the replace flag. A failure means the program saves
    # without consent, exits with a wrong status, or changes the file.
    def test_the_command_line_saves_and_reports(self):
        # Make the sample.
        path = self.rich()
        # Read the document and revision.
        document, info = self.saver.read(path)
        # Rename the first chapter.
        self.tops(document)[0]['names'][0]['name'] = 'Via the command'
        # The job has no replaceOriginal key on purpose.
        job = {'source': str(path), 'document': document, 'revision': info['revision']}
        # Imported here because only this test needs it.
        import json
        # Path of the worker script.
        script = Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py'
        # A minimal environment so the program cannot touch the real home folder.
        env = {'PATH': '/opt/homebrew/bin:/usr/bin:/bin', 'HOME': str(self.folder), 'TMPDIR': str(self.folder)}
        # Run it as a child process and capture its output.
        refused = subprocess.run([sys.executable, str(script), '--save-chapters', json.dumps(job)], capture_output=True,
                                 text=True, env=env)
        # Exit status 1 means refused.
        self.assertEqual(refused.returncode, 1)
        # The refusal says why.
        self.assertIn('replaces the file', refused.stderr)
        # The first chapter is still called One.
        self.assertEqual(self.saver.read(path)[0]['editions'][0]['chapters'][0]['names'][0]['name'], 'One')


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
