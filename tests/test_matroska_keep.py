# Check that an MKV made from an MKV keeps every Matroska feature, and says so when it cannot (D-058, #130).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests with small generated files. Each is skipped when the media tools it needs are missing."""
# bz2 compresses sample data the way a Matroska header-compression track can store it.
import bz2  # compresses sample data as a Matroska header-compression track would
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil copies files.
import shutil
# sys: edits the import search path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch
# zlib compresses sample data and computes CRC-32 checksums (Matroska's CRC-32 element uses the same algorithm).
import zlib

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared Matroska fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Reader for the Matroska structure (tracks, chapters, attachments, blocks).
import matroska_details
# Test fixtures: tool paths and generators of small Matroska files.
import matroska_fixtures as fixtures
# The module under test: restores and compares Matroska features in a copy.
import matroska_keep
# The main worker module.
import remux_helper as worker

# What the generated file holds that neither FFmpeg nor MKVToolNix's header editor can write into a copy.
UNWRITABLE = ['the codec setup data of track 2', 'the file family identifier', 'the menu chapter translation']


# Return a sorted list of text lines, one per packet, holding the track, times and a SHA-256 of the content, so two
# files can be compared for identical media data regardless of where packets sit in the file.
def packets(path):
    """Every packet's track, times and content, in a form that does not depend on where it sits in the file."""
    # Run ffprobe listing packets with a content hash, as CSV (one line per packet).
    text = fixtures.run(fixtures.TOOLS['ffprobe'], '-v', 'error', '-show_packets', '-show_entries',
                        'packet=stream_index,pts,dts,duration,data_hash', '-show_data_hash', 'sha256', '-of',
                        'csv', path)
    # Sorting removes any difference in packet order between files.
    return sorted(text.splitlines())


# Protects the rule that an MKV made from an MKV keeps every Matroska feature it can (chapters, tags, attachments,
# track flags, unique ids, links to other files) and says plainly what it cannot (D-058, #130). Skipped without
# FFmpeg, MKVToolNix, VP9 and Opus. A failure means a feature is silently lost on copy, or a loss is not reported.
@unittest.skipIf(fixtures.MISSING or not fixtures.has_encoder('libvpx-vp9')
                 or not fixtures.has_encoder('libopus'), 'FFmpeg, MKVToolNix, VP9 or Opus is missing')
# Test class: copies that must keep Matroska features.
class MatroskaKeepTests(unittest.TestCase):
    # Build the feature-rich source file once for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.shared = Path(folder.name)
        # Generate the rich file (three chapter editions, five tracks, three attachments and more).
        cls.source = fixtures.rich_matroska(cls.shared / 'rich.mkv')

    # Give each test its own scratch folder, an empty list of questions asked, and a clean approval state that is
    # restored afterwards (worker.detail_approval is shared module state).
    def setUp(self):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register cleanup.
        self.addCleanup(folder.cleanup)
        # Path of the scratch folder.
        self.folder = Path(folder.name)
        # Names of details the worker asked the owner about.
        self.asked = []
        # Remember the approval state.
        saved = dict(worker.detail_approval)
        # Restore it after the test.
        self.addCleanup(worker.detail_approval.update, saved)
        # Nothing agreed in advance; the stand-in confirm records the names asked and says yes
        # (list.extend returns None, so "or True" turns that into a yes).
        worker.detail_approval.update(accepted=set(), confirm=lambda names: self.asked.extend(names) or True)

    # Remux the rich source (or another) to MKV in this test's folder. Returns the output path.
    # name: output file name; source: input file; options: extra remux options.
    def remux(self, name='out.mkv', source=None, **options):
        # Output path.
        output = self.folder / name
        # Run the real remux, ignoring progress.
        worker.remux(source or self.source, output, lambda _: None, **options)
        # Hand back the output.
        return output

    # Scenario: read the generated source. A failure means the fixture no longer holds the three chapter editions,
    # five tracks and three attachments the other tests depend on.
    def test_the_fixture_holds_the_features(self):
        # Parse the Matroska structure.
        document = matroska_details.read(self.source)
        # The chapter editions.
        editions = matroska_details.children(document[matroska_details.CHAPTERS], 'EditionEntry')
        # Three editions.
        self.assertEqual(len(editions), 3)
        # Five tracks.
        self.assertEqual(len(matroska_details.tracks(document)), 5)
        # Three attachments.
        self.assertEqual(len(document[matroska_details.ATTACHMENTS]), 3)
        # A file compared with itself has no differences.
        self.assertEqual(matroska_keep.differences(self.source, self.source), [])

    # Scenario: remux with defaults. A failure means features beyond the three unwritable ones are lost, the owner is
    # not asked about exactly those three, media packets change, or unique ids and titles change.
    def test_a_plain_remux_keeps_everything_it_can_and_asks_about_the_rest(self):
        # Remux.
        output = self.remux()
        # The owner was asked about exactly the unwritable details.
        self.assertEqual(self.asked, UNWRITABLE)
        # And the comparison finds only those differences.
        self.assertEqual(matroska_keep.differences(self.source, output), UNWRITABLE)
        # Every media packet is unchanged.
        self.assertEqual(packets(output), packets(self.source))
        # Parse both files.
        before, after = matroska_details.read(self.source), matroska_details.read(output)
        # Block structure (laces and flags) is unchanged too.
        self.assertEqual(matroska_details.blocks(self.source), matroska_details.blocks(output))
        # Chapters and attachments must be equal element for element (_flat is the comparison form).
        for section in (matroska_details.CHAPTERS, matroska_details.ATTACHMENTS):
            # Compare the flattened sections.
            self.assertEqual(matroska_keep._flat(before[section]), matroska_keep._flat(after[section]))
        # These segment-information elements must be copied exactly.
        for element in ('SegmentUUID', 'PrevUUID', 'NextUUID', 'SegmentFilename', 'PrevFilename',
                        'NextFilename', 'Title', 'DateUTC'):
            # The element's value must be the same before and after; the name identifies a failure.
            self.assertEqual(matroska_details.get(after[matroska_details.INFO], element),
                             matroska_details.get(before[matroska_details.INFO], element), element)
        # Track unique ids (which tags and chapters refer to) must be unchanged and in order.
        self.assertEqual([matroska_details.get(track, 'TrackUID') for track in matroska_details.tracks(after)],
                         list(fixtures.TRACK_UIDS))

    # Scenario: ask for the predicted losses before any copy. A failure means the prediction differs from what a copy
    # really cannot keep, so the owner would be asked the wrong question.
    def test_what_cannot_be_kept_is_known_beforehand(self):
        # The prediction contains nothing beyond the known unwritable set.
        self.assertLessEqual(set(matroska_keep.expected_losses(self.source)), set(UNWRITABLE))
        # And it contains all of them.
        self.assertEqual(sorted(matroska_keep.expected_losses(self.source)), UNWRITABLE)
        # The worker's predicted list for an MKV target is the same.
        self.assertEqual(worker.predicted_detail_loss(self.source, {'MKV': {}})['MKV'], UNWRITABLE)

    # Scenario: no agreement and no way to ask. A failure means a copy that loses details is saved without consent
    # (data loss), or leaves a partial file.
    def test_nothing_is_saved_without_agreement(self):
        # No accepted names and no confirm function.
        worker.detail_approval.update(accepted=set(), confirm=None)
        # The remux must refuse with the first unwritable detail named.
        with self.assertRaisesRegex(RuntimeError, 'would not keep: the codec setup data of track 2'):
            # Run the remux; it must raise.
            self.remux()
        # No output file may exist.
        self.assertFalse((self.folder / 'out.mkv').exists())

    # Scenario: the details were agreed in advance (as in a queued job). A failure means a queued job cannot finish
    # without a person present.
    def test_agreed_losses_let_a_queued_job_finish(self):
        # Pre-approve the three details; no confirm function.
        worker.detail_approval.update(accepted=set(UNWRITABLE), confirm=None)
        # The copy is written.
        self.assertTrue(self.remux().is_file())

    # Scenario: sabotage the restore step so it removes the link to the next file. A failure means a feature dropped
    # after restoration is not noticed by the final check, so a damaged file is saved.
    def test_a_dropped_feature_fails_the_job(self):
        # Keep the real restore function.
        restore = matroska_keep.restore

        # Stand-in: restore as normal, then delete the next-file link with mkvpropedit.
        def damaged(source, written, *arguments, **options):
            # Do the real work first.
            restore(source, written, *arguments, **options)
            # Then damage the output.
            fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', written, '--edit', 'info',
                         '--delete', 'next-uid')

        # Pre-approve the normal losses so only the new one matters.
        worker.detail_approval.update(accepted=set(UNWRITABLE), confirm=None)
        # Install the damaging stand-in and expect the job to fail naming the missing link.
        with patch.object(matroska_keep, 'restore', damaged), \
                self.assertRaisesRegex(RuntimeError, 'would not keep: the link to the next file'):
            # Run the remux.
            self.remux()
        # No output file may remain.
        self.assertFalse((self.folder / 'out.mkv').exists())

    # Scenario: damage a copy of the source five ways with mkvpropedit and compare. A failure means a kind of loss is
    # not detected, or is described in words that do not name it.
    def test_each_kind_of_loss_is_named(self):
        # Each row is (mkvpropedit arguments that damage the file, text the difference must contain).
        for change, name in (
                (('--chapters', ''), 'the chapter sets'),
                (('--tags', 'all:'), 'tag about'),
                (('--delete-attachment', '=7001'), 'font.ttf'),
                (('--edit', 'track:1', '--delete', 'display-width'), 'picture properties|display width'),
                (('--edit', 'track:3', '--set', 'flag-commentary=0'), 'commentary')):
            # One sub-result per damage.
            with self.subTest(change=change):
                # The damaged copy.
                damaged = self.folder / 'damaged.mkv'
                # Start from the source.
                shutil.copyfile(self.source, damaged)
                # Apply the damage.
                fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', damaged, *change)
                # The joined difference text must match the expected wording (assertRegex allows "a|b").
                self.assertRegex(' / '.join(matroska_keep.differences(self.source, damaged)), name)

    # Scenario: set file dates with whole, odd and negative nanosecond counts and copy by two routes. A failure means
    # a date is rounded, shifted or loses its fraction, or the checksum of the information section is stale.
    def test_a_date_with_fractions_of_a_second_is_kept_exactly(self):
        # Nanoseconds since the Matroska epoch (1 January 2001): ones ending in 000, with a fraction, and negative.
        for nanoseconds in (731_221_567_123_456_000, 731_221_567_123_456_789, -86_399_500_000_001):
            # One sub-result per date.
            with self.subTest(nanoseconds=nanoseconds):
                # A source file with this date.
                source = self.folder / 'fraction.mkv'
                # Copy the rich file.
                shutil.copyfile(self.source, source)
                # Write the date into the file.
                matroska_details.set_date(source, nanoseconds)
                # Two copy routes: the full remux and the plain copy (the plain copy needs the .mk3d name).
                for name, copy in (('remux', lambda output: worker.remux(source, output, lambda _: None)),
                                   ('plain', lambda output: worker.copy_plain(
                                       source.rename(source.with_suffix('.mk3d')), output, lambda _: None))):
                    # Output path for this route and date.
                    output = self.folder / f'{name}-{nanoseconds}.mkv'
                    # Forget earlier questions.
                    self.asked.clear()
                    # Copy.
                    copy(output)
                    # Only the usual unwritable details are asked about.
                    self.assertEqual(self.asked, UNWRITABLE)
                    # The information section of the output.
                    info = matroska_details.read(output)[matroska_details.INFO]
                    # The date must be identical to the nanosecond.
                    self.assertEqual(matroska_details.get(info, 'DateUTC'), nanoseconds)
                    # And the section's checksum must still be right.
                    self.assert_checksum_of_information(output)

    # Check that the CRC-32 element at the start of the Segment Information section matches its content. Matroska
    # stores a CRC-32 element (ID 0xBF, size 4) whose value covers the rest of the element's data, little-endian.
    def assert_checksum_of_information(self, path):
        # Whole file bytes.
        data = path.read_bytes()
        # Open the file for the element reader.
        with open(path, 'rb') as file:
            # Seek to the end to learn the length (seek returns the new position).
            length = file.seek(0, 2)
            # Where the segment's content starts and ends.
            start, end = matroska_details._segment(file, length)
            # Go to the start of the segment content.
            file.seek(start)
            # Walk through the top-level elements (walrus operator assigns and tests in one step).
            while header := matroska_details._next(file, end, length):
                # Element id, size, and where its content begins.
                identity, size, begin = header
                # For the information element that starts with a CRC-32 element (bytes BF 84)...
                if identity == matroska_details.INFO and data[begin:begin + 2] == b'\xbf\x84':
                    # ...the stored 4-byte value must equal zlib's CRC-32 of the remaining content.
                    self.assertEqual(int.from_bytes(data[begin + 2:begin + 6], 'little'),
                                     zlib.crc32(data[begin + 6:begin + size]))
                # Skip to the next element.
                file.seek(begin + (size or 0))

    # Scenario: change the file date by one nanosecond. A failure means a changed date is not reported as a loss.
    def test_a_changed_date_is_still_a_loss(self):
        # The damaged copy.
        damaged = self.folder / 'damaged.mkv'
        # Start from the source.
        shutil.copyfile(self.source, damaged)
        # The source's information section.
        info = matroska_details.read(self.source)[matroska_details.INFO]
        # Move the date one nanosecond.
        matroska_details.set_date(damaged, matroska_details.get(info, 'DateUTC') + 1)
        # The only difference is the file date.
        self.assertEqual(matroska_keep.differences(self.source, damaged), ['the file date'])

    # Scenario: update a file in place (output equals source, with the revision check). A failure means in-place
    # updates lose features or damage the file.
    def test_updating_the_same_file_keeps_everything(self):
        # The file to update.
        movie = self.folder / 'same.mkv'
        # Copy the source.
        shutil.copyfile(self.source, movie)
        # Replace the file by itself, guarded by its current revision.
        worker.remux(movie, movie, lambda _: None, replace_revision=worker.file_revision(movie))
        # Still only the three unwritable details differ from the original.
        self.assertEqual(matroska_keep.differences(self.source, movie), UNWRITABLE)

    # Scenario: tags aimed at a chapter edition and at chapters, in a file with no title tag of its own. A failure
    # means FFmpeg's reading (it treats them as the whole file's, #101, and duplicated a nested one, #102) leaks into
    # the copy.
    def test_tags_about_chapters_stay_there_when_the_file_has_no_title_tag(self):
        # FFmpeg reports such a tag as the whole file's (#101), and added a copy of a nested one (#102).
        source = self.folder / 'untitled.mkv'
        # Start from the source.
        shutil.copyfile(self.source, source)
        # File that will hold the replacement tags.
        tags = self.folder / 'tags.xml'
        # One tag aimed at edition 503 (a TITLE) and one aimed at chapters 111 and 112 with a nested sub-tag.
        tags.write_text(
            '<Tags><Tag><Targets><EditionUID>503</EditionUID></Targets><Simple><Name>TITLE</Name>'
            '<String>Edition title</String></Simple></Tag><Tag><Targets><ChapterUID>111</ChapterUID>'
            '<ChapterUID>112</ChapterUID></Targets><Simple><Name>ARTIST</Name><String>Two</String><Simple>'
            '<Name>SORT_WITH</Name><String>Chapters</String></Simple></Simple></Tag></Tags>', encoding='utf-8')
        # Replace all tags in the copy with these.
        fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', source, '--tags', f'all:{tags}')
        # Remux it.
        output = self.remux(source=source)
        # Still only the three unwritable details differ.
        self.assertEqual(matroska_keep.differences(source, output), UNWRITABLE)

    # Scenario: add lyrics (as a subtitle track) while copying a file with an attached font. A failure means adding a
    # track disturbs the source tracks or the numbering (#99).
    def test_added_subtitles_and_lyrics_leave_the_source_tracks_whole(self):
        # An attached font before an added track used to stop the job (#99).
        lyrics = self.folder / 'words.lrc'
        # Two timed lines in LRC format ([minutes:seconds.hundredths]text).
        lyrics.write_text('[00:00.50]Hello\n[00:01.50]There\n', encoding='utf-8')
        # Remux adding the lyrics as English, with subtitles written as ASS.
        output = self.remux(lyrics=(lyrics, 'eng'), mkv_subtitle_codec='ass')
        # Only the usual details are asked about.
        self.assertEqual(self.asked, UNWRITABLE)
        # The tracks of the output.
        tracks = matroska_details.tracks(matroska_details.read(output))
        # Five source tracks plus two new ones.
        self.assertEqual(len(tracks), 7)
        # The sixth track keeps its detailed language tag.
        self.assertEqual(matroska_details.get(tracks[5], 'LanguageBCP47'), 'sr-Latn')

    # Scenario: leave out the subtitles, then reorder the tracks. A failure means tags aimed at tracks follow the
    # wrong track, or unique track ids change.
    def test_reordered_and_left_out_tracks_keep_their_tags(self):
        # Remux without subtitles.
        output = self.remux(exclude_subtitles=True)
        # Only the usual details are asked about.
        self.assertEqual(self.asked, UNWRITABLE)
        # Parse the output.
        document = matroska_details.read(output)
        # The track ids that tags still point at.
        aimed = [value for _, _, targets, _ in matroska_keep._tag_entries(document)
                 for kind, value in targets if kind == 'TagTrackUID']
        # No tag may point at the removed subtitle track.
        self.assertNotIn(fixtures.TRACK_UIDS[4], aimed)
        # Tags for the first track must remain.
        self.assertIn(fixtures.TRACK_UIDS[0], aimed)
        # Remux with the first two and next two tracks swapped.
        ordered = self.remux('ordered.mkv', track_order=[1, 0, 3, 2, 4, 5, 6, 7])
        # Track unique ids in the new order.
        identifiers = [matroska_details.get(track, 'TrackUID')
                       for track in matroska_details.tracks(matroska_details.read(ordered))]
        # Ids follow their tracks.
        self.assertEqual(identifiers, [1002, 1001, 1004, 1003, 1005])

    # Scenario: add an AAC copy of a sound track with the Apple encoder. A failure means the original is replaced, or
    # the new track does not take over the original's language and tags. Skipped without the Apple AAC encoder.
    @unittest.skipUnless(fixtures.has_encoder('aac_at'), 'The Apple AAC encoder is missing')
    def test_an_added_sound_copy_keeps_the_original_and_takes_its_tags(self):
        # Force the Apple encoder for this test only.
        with patch.dict('os.environ', MEEDYA_AAC_ENCODER='aac_at'):
            # The encoder choice is cached, so clear it now and again afterwards.
            worker.available_aac_encoder.cache_clear()
            # Clear it again after the test.
            self.addCleanup(worker.available_aac_encoder.cache_clear)
            # A source variant without header compression.
            source = self.folder / 'plain.mkv'
            # Without compressed subtitles, which a reduced FFmpeg build may not read.
            fixtures.run(fixtures.TOOLS['mkvmerge'], '--quiet', '-o', source, '--compression', '4:none',
                         self.source)
            # Say yes to every question.
            worker.detail_approval.update(accepted=set(), confirm=lambda names: True)
            # Add an AAC copy of track 3.
            output = self.remux(source=source, aac_actions={3: 'add'})
        # Parse the output.
        document = matroska_details.read(output)
        # Its tracks.
        tracks = matroska_details.tracks(document)
        # Five originals plus one added.
        self.assertEqual(len(tracks), 6)
        # The unique id of the added copy (placed after its original).
        companion = matroska_details.get(tracks[4], 'TrackUID')
        # It keeps the original's detailed language tag.
        self.assertEqual(matroska_details.get(tracks[4], 'LanguageBCP47'), 'pt-BR')
        # Tag strings aimed at the added track.
        entries = [matroska_details.get(entry, 'TagString')
                   for _, _, targets, entry in matroska_keep._tag_entries(document)
                   if ('TagTrackUID', companion) in targets]
        # The original's tag is carried over.
        self.assertIn('About track 4', entries)

    # Scenario: a plain copy of a 3D Matroska file (.mk3d). A failure means the plain-copy route drops features or
    # asks different questions.
    def test_a_plain_copy_of_a_3d_matroska_file_keeps_everything(self):
        # Source with the 3D extension.
        source = self.folder / 'rich.mk3d'
        # Copy the rich file.
        shutil.copyfile(self.source, source)
        # Output path.
        output = self.folder / 'plain.mkv'
        # Plain copy without remuxing.
        worker.copy_plain(source, output, lambda _: None)
        # Only the usual details are asked about.
        self.assertEqual(self.asked, UNWRITABLE)

    # Build a library package for the rich source, with some fields marked as edited and others changed.
    # Returns (the metadata record used, the parsed Matroska structure of the packaged file).
    def package(self, fields=(), **changes):
        # The tools the packaging needs (mkvmerge, mkvpropedit and so on).
        tools = worker.matroska_package_tools()
        # Read the file's metadata record.
        record = worker.library.from_embedded(self.source, worker.probe, tools[1])
        # Apply the requested changes (for example a new title).
        record.update(changes)
        # Where the package goes.
        target = self.folder / 'package'
        # Write the package; edited_fields names the fields the owner actually changed.
        worker.library.package(self.source, target, record, worker.probe, {}, matroska_tools=tools,
                               edited_fields=set(fields))
        # Return the record and the packaged file's structure.
        return record, matroska_details.read(target / self.source.name)

    # Scenario: package without editing any field. A failure means titles nobody changed are rewritten.
    def test_a_library_package_keeps_titles_nobody_changed(self):
        # Package with no edits.
        record, document = self.package()
        # FFprobe reports the title of one chapter set as the file's own.
        self.assertEqual(record['title'], 'Tag title')
        # The segment title stays as it was.
        self.assertEqual(matroska_details.get(document[matroska_details.INFO], 'Title'), 'Segment title')

    # Scenario: edit the title. A failure means only one of the two places holding the title changes, or another
    # tag is touched.
    def test_a_new_title_changes_both_titles_and_nothing_else(self):
        # Package with a new title marked as edited.
        _, document = self.package({'title'}, title='New title')
        # The segment title is updated.
        self.assertEqual(matroska_details.get(document[matroska_details.INFO], 'Title'), 'New title')
        # Every TITLE tag with its targets and value.
        found = [(targets, matroska_details.get(entry, 'TagString'))
                 for _, _, targets, entry in matroska_keep._tag_entries(document)
                 if matroska_details.get(entry, 'TagName') == 'TITLE']
        # The whole-file TITLE tag (no targets) has the new value.
        self.assertIn(((), 'New title'), found)
        # The edition's own title is untouched.
        self.assertIn(((('TagEditionUID', 503),), 'The reordered edition'), found)

    # Scenario: sabotage the package writer so it removes a track tag. A failure means a package that lost a tag is
    # saved instead of refused.
    def test_a_package_that_drops_a_tag_is_not_saved(self):
        # Keep the real writer.
        write = worker.library.write_matroska

        # Stand-in: write as normal, then delete all tags aimed at track 1.
        def damaged(path, *arguments, **options):
            # Do the real work.
            result = write(path, *arguments, **options)
            # Then damage the output.
            fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', path, '--tags', 'track:1:')
            # Return the real result.
            return result

        # Install the stand-in and expect a refusal that names the lost tag.
        with patch.object(worker.library, 'write_matroska', damaged), \
                self.assertRaisesRegex(ValueError, 'would not keep: the COMMENT tag about a track'):
            # Package.
            self.package()
        # The loss is found from the headers, before either file's packets are read in full (#521).
        read = []
        tools = worker.matroska_package_tools()
        counted = (*tools[:2], lambda path: read.append(path) or tools[2](path))
        with patch.object(worker.library, 'write_matroska', damaged), \
                patch.object(worker, 'matroska_package_tools', lambda: counted), \
                self.assertRaisesRegex(ValueError, 'would not keep'):
            self.package()
        self.assertEqual(read, [])


# Protects the choice of default sound track in an MKV copy: the best track of the default language and role is
# marked default and no other flag changes (D-061). Skipped without FFmpeg and MKVToolNix. A failure means the wrong
# track plays by default, or an unrelated flag is altered.
class TagLanguageTests(unittest.TestCase):
    """A plain BCP 47 code that newer mkvpropedit writes next to a three-letter tag language is not a difference (#620)."""

    # Scenario: "en" next to "eng" is dropped when comparing a tag entry; "en-GB" and a lone "en" are kept; nested entries too.
    def test_derived_language_is_ignored_but_real_differences_show(self):
        ids = matroska_details.IDS
        name, lang, bcp, text = ids['TagName'], ids['TagLanguage'], ids['TagLanguageBCP47'], ids['TagString']
        plain = [(name, 'BPS'), (lang, 'eng'), (text, '1')]
        derived = plain + [(bcp, 'en')]
        self.assertEqual(matroska_keep._entry(plain), matroska_keep._entry(derived))
        self.assertNotEqual(matroska_keep._entry(plain), matroska_keep._entry(plain + [(bcp, 'en-GB')]))
        self.assertNotEqual(matroska_keep._entry([(name, 'BPS'), (text, '1')]), matroska_keep._entry([(name, 'BPS'), (text, '1'), (bcp, 'en')]))
        nested = matroska_details.IDS['SimpleTag']
        self.assertEqual(matroska_keep._entry([(nested, plain)]), matroska_keep._entry([(nested, derived)]))


@unittest.skipIf(fixtures.MISSING, 'FFmpeg or MKVToolNix is missing')
class DefaultSoundTests(unittest.TestCase):
    """An MKV copy marks the best sound track of the default language and role (D-061) and changes no other flag."""

    # Language, channels and mkvmerge flags of each sound track. The third is the best English main track.
    SOUND = (('eng', 2, ('default-track-flag',)), ('eng', 2, ('original-flag',)), ('eng', 6, ()),
             ('eng', 8, ('commentary-flag',)), ('fre', 8, ('default-track-flag',)))
    # The names of the flag elements the copy must not change (except the default flag on purpose).
    FLAGS = [element for element, _ in matroska_keep.FLAGS.values()]

    # Build one MKV holding five WAV sound tracks with the languages, channel counts and flags in SOUND.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        shared = Path(folder.name)
        # Sound alone would otherwise be timed finer than the usual thousandth of a second.
        command = [fixtures.TOOLS['mkvmerge'], '--quiet', '-o', shared / 'sound.mkv', '--timestamp-scale', '1000000']
        # One input per sound track.
        for number, (language, channels, flags) in enumerate(cls.SOUND):
            # The WAV file for this track.
            audio = shared / f'{number}.wav'
            # Generate one second of a 48 kHz sine tone with the wanted number of channels, as 16-bit PCM.
            fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=r=48000:d=1',
                         '-ac', str(channels), '-c:a', 'pcm_s16le', audio)
            # Set the language and the default flag (1 or 0) of the file's first track.
            command += ['--language', f'0:{language}', '--default-track-flag', f'0:{int("default-track-flag" in flags)}']
            # Add the other flags this track carries.
            for flag in flags:
                # The default flag was handled above.
                if flag != 'default-track-flag':
                    # Turn the flag on for the file's first track.
                    command += [f'--{flag}', '0:1']
            # The input file goes last, after its options.
            command.append(audio)
        # Build the MKV.
        fixtures.run(*command)
        # Remember it.
        cls.source = shared / 'sound.mkv'

    # Give each test its own output path and a clean approval state restored afterwards.
    def setUp(self):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register cleanup.
        self.addCleanup(folder.cleanup)
        # Output file path.
        self.output = Path(folder.name) / 'out.mkv'
        # Remember the approval state.
        saved = dict(worker.detail_approval)
        # Restore it after the test.
        self.addCleanup(worker.detail_approval.update, saved)
        # Nothing agreed and nothing can be asked: any loss would fail the job.
        worker.detail_approval.update(accepted=set(), confirm=None)

    # Read every track's flags from a file. Returns {track unique id: {flag element: value}}.
    def flags(self, path):
        """Each track's flags by identifier, with the value a missing flag stands for."""
        # A missing flag stands for its Matroska default value (matroska_keep.DEFAULTS).
        return {matroska_details.get(track, 'TrackUID'):
                {name: matroska_details.get(track, name, matroska_keep.DEFAULTS[name]) for name in self.FLAGS}
                for track in matroska_details.tracks(matroska_details.read(path))}

    # Scenario: remux and compare flags per track. A failure means a flag other than the default flag changed, or the
    # default flag is not on the best English main track (the third), or other differences appear.
    def test_the_best_track_is_marked_and_no_other_flag_changes(self):
        # Flags before the copy.
        before = self.flags(self.source)
        # Track ids in order.
        identifiers = list(before)
        # Copy.
        worker.remux(self.source, self.output, lambda _: None)
        # Flags after.
        after = self.flags(self.output)
        # Check each track.
        for number, identifier in enumerate(identifiers):
            # Same flags, except FlagDefault which is 1 only on the third track (index 2).
            self.assertEqual(after[identifier], dict(before[identifier], FlagDefault=int(number == 2)), number)
        # The only differences from the source are the default marks changed on purpose.
        self.assertEqual(matroska_keep.differences(self.source, self.output),
                         [f'the default flag of track {number}' for number in (1, 3, 5)])

    # Scenario: sabotage the restore step by changing one flag on one track, four ways. A failure means a flag change
    # other than the planned default marks is not caught by the final check.
    def test_any_other_flag_change_stops_the_job(self):
        # Keep the real restore function.
        restore = matroska_keep.restore
        # Each row is (track number from 1, mkvpropedit setting that damages it).
        for track, change in ((1, 'flag-default=1'), (3, 'flag-default=0'), (2, 'flag-original=0'),
                              (4, 'flag-commentary=0')):
            # One sub-result per damage.
            with self.subTest(track=track, change=change):
                # Stand-in: restore as normal, then change one flag on the chosen track.
                def damaged(source, written, *arguments, **options):
                    # Do the real work first.
                    restore(source, written, *arguments, **options)
                    # Find the damaged track's number in the output by its unique id (generator with next()).
                    number = next(matroska_details.get(entry, 'TrackNumber') for entry in matroska_details.tracks(
                        matroska_details.read(written)) if matroska_details.get(entry, 'TrackUID') == wanted)
                    # Apply the damage (@number selects a track by its track number).
                    fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', written, '--edit', f'track:@{number}',
                                 '--set', change)

                # The unique id of the track to damage (looked up before the closure runs).
                wanted = list(self.flags(self.source))[track - 1]
                # Install the stand-in; the job must fail.
                with patch.object(matroska_keep, 'restore', damaged), self.assertRaises(RuntimeError):
                    # Run the remux.
                    worker.remux(self.source, self.output, lambda _: None)
                # Nothing may be saved.
                self.assertFalse(self.output.exists())


# Protects the handling of header compression stored in the source (as on disc-style subtitles): a copy drops the
# compression and must lose nothing as long as every frame is the same. Skipped without FFmpeg, MKVToolNix and the
# dvdsub encoder. A failure means a copy changes subtitle frames or wrongly asks about compression.
@unittest.skipIf(fixtures.MISSING or not fixtures.has_encoder('dvdsub'), 'FFmpeg or MKVToolNix is missing')
class StoredCompressionTests(unittest.TestCase):
    """Compression stored in the source and dropped by a copy loses nothing, if every frame stays the same."""

    # Build the disc-subtitle MKV once for the whole class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Generate the file with compressed PGS and VobSub subtitle tracks.
        cls.source = fixtures.disc_subtitle_matroska(Path(folder.name) / 'disc.mkv')

    # Give each test its own scratch folder and an approval state in which nothing may be asked.
    def setUp(self):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register cleanup.
        self.addCleanup(folder.cleanup)
        # Path of the scratch folder.
        self.folder = Path(folder.name)
        # Remember the approval state.
        saved = dict(worker.detail_approval)
        # Restore it after the test.
        self.addCleanup(worker.detail_approval.update, saved)
        # Nothing may be asked about or left out.
        worker.detail_approval.update(accepted=set(), confirm=None)

    # Scenario: read the fixture. A failure means the fixture no longer has the two compressed subtitle tracks
    # (PGS and VobSub) and compressed sound the other tests rely on.
    def test_the_fixture_stores_compressed_tracks(self):
        # All tracks.
        tracks = matroska_details.tracks(matroska_details.read(self.source))
        # The last two are PGS and VobSub subtitles.
        self.assertEqual([matroska_details.get(track, 'CodecID') for track in tracks[2:]],
                         ['S_HDMV/PGS', 'S_VOBSUB'])
        # Every track except the first (video) stores compression.
        for track in tracks[1:]:
            # compression() returns the steps, or None when there are none.
            self.assertTrue(matroska_details.compression(track))

    # Collect the lacing flag byte of every block of the sound track while its frame digests are computed, by wrapping
    # the frame splitter. Returns the list of flag bytes.
    @staticmethod
    def lacing(path):
        # Flags found so far.
        found = []
        # Wrap _frames: record each block's flags byte (index 3), then call the real function. The default
        # argument "read=" captures the original function before it is replaced.
        with patch.object(matroska_details, '_frames',
                          lambda block, read=matroska_details._frames: found.append(block[3]) or read(block)):
            # Compute frame digests for the sound track (track number 2) with its compression steps.
            matroska_details.frame_digests(path, {2: matroska_details.compression(
                matroska_details.tracks(matroska_details.read(path))[1])})
        # Hand back the flags.
        return found

    # Scenario: look at the flags of the sound blocks. A failure means the fixture's sound is no longer laced
    # (several frames per block), so the tests no longer cover lacing.
    def test_the_sound_is_laced(self):
        # Bits 0x06 of the block flags are the lacing mode.
        self.assertTrue(any(flags & 0x06 for flags in self.lacing(self.source)))

    # Scenario: copy by both routes and compare. A failure means the owner is asked about compression, a track keeps
    # compression, a difference is found, or packet data changes.
    def test_nothing_is_asked_before_or_after_a_copy(self):
        # No losses are expected up front.
        self.assertEqual(matroska_keep.expected_losses(self.source), [])
        # The two routes: remux, and a plain copy (copy function None marks it).
        for name, copy in (('remux', worker.remux), ('plain', None)):
            # Output path.
            output = self.folder / f'{name}.mkv'
            # Remux route.
            if copy:
                # Copy ignoring progress.
                copy(self.source, output, lambda _: None)
            # Plain route.
            else:
                # The plain copy needs the .mk3d extension on its source.
                source = self.folder / 'disc.mk3d'
                # Copy the file under that name.
                shutil.copyfile(self.source, source)
                # Plain copy.
                worker.copy_plain(source, output, lambda _: None)
            # Check each track of the output.
            for track in matroska_details.tracks(matroska_details.read(output)):
                # The copy stores no header compression.
                self.assertIsNone(matroska_details.get(track, 'ContentEncodings'))
            # No differences from the source.
            self.assertEqual(matroska_keep.differences(self.source, output), [])
            # Media packets are identical.
            self.assertEqual(packets(output), packets(self.source))

    # Scenario: skip the frame-by-frame check. A failure means the dropped compression is not counted as a difference
    # when frames are not compared.
    def test_without_the_frame_check_the_compression_still_counts(self):
        # Output path.
        output = self.folder / 'out.mkv'
        # Copy.
        worker.remux(self.source, output, lambda _: None)
        # With check_blocks off the compression of track 3 is reported as a difference.
        self.assertIn('header compression of track 3',
                      matroska_keep.differences(self.source, output, check_blocks=False))

    # Change one byte of the first PGS picture in an uncompressed copy, so the frame comparison must notice.
    def damage(self, path):
        """Change one byte of the first PGS picture in an uncompressed copy."""
        # A mutable copy of the file bytes.
        data = bytearray(path.read_bytes())
        # Find a repeated pattern that starts the PGS data (four times, to make it unlikely elsewhere).
        at = data.find(bytes((0, 0x80 | 60, 1, 0, 0)) * 4)
        # The pattern must exist.
        self.assertGreater(at, 0)
        # Change one byte inside it.
        data[at + 2] = 2
        # Save the damaged file.
        path.write_bytes(data)

    # Scenario: damage a frame after copying. A failure means a changed frame is not reported, or the wrong track is
    # blamed.
    def test_a_changed_frame_is_named(self):
        # Output path.
        output = self.folder / 'out.mkv'
        # Copy.
        worker.remux(self.source, output, lambda _: None)
        # Damage one frame.
        self.damage(output)
        # Compare.
        lost = matroska_keep.differences(self.source, output)
        # The packet data of track 3 changed.
        self.assertIn('the packet data of track 3', lost)
        # So its compression can no longer be called lossless.
        self.assertIn('header compression of track 3', lost)
        # Track 4 is untouched.
        self.assertNotIn('header compression of track 4', lost)

    # Scenario: sabotage the restore step by damaging a frame. A failure means a damaged copy is saved.
    def test_a_changed_frame_stops_the_job(self):
        # Keep the real restore function.
        restore = matroska_keep.restore

        # Stand-in: restore as normal, then damage a frame of the written file.
        def damaged(source, written, *arguments, **options):
            # Do the real work.
            restore(source, written, *arguments, **options)
            # Then damage the output.
            self.damage(Path(written))

        # Output path.
        output = self.folder / 'out.mkv'
        # Install the stand-in; the job must fail.
        with patch.object(matroska_keep, 'restore', damaged), self.assertRaises(RuntimeError):
            # Run the remux.
            worker.remux(self.source, output, lambda _: None)
        # Nothing may be saved.
        self.assertFalse(output.exists())


# Protects the parsing of Matroska packing: lacing (several frames in one block) and header compression, with no
# media tools needed. A failure means frames are split wrongly or compressed data is not restored.
class MatroskaPackingTests(unittest.TestCase):
    # Scenario: Xiph, EBML and fixed-size lacing, and a bad fixed-size block. A failure means frames are cut at the
    # wrong places or an impossible block is accepted.
    def test_every_kind_of_lacing_is_taken_apart(self):
        # Four frames of different sizes.
        frames = [b'a' * 300, b'b' * 10, b'c' * 500, b'd' * 7]
        # Block header: track number 1 (as 0x81), a 16-bit time offset of zero.
        head = b'\x81\x00\x00'
        # All frame data joined.
        joined = b''.join(frames)
        # Xiph lacing (flag 0x02): frame count minus one, then each size except the last as a run of 0xFF bytes plus a
        # remainder byte: 300 is 255 + 45 (0xff 0x2d), 10 is 0x0a, 500 is 255 + 245 (0xff 0xf5).
        xiph = head + b'\x82\x03' + b'\xff\x2d' + b'\x0a' + b'\xff\xf5' + joined
        # 300 as a two byte number, then the differences -290 and 490.
        ebml = (head + b'\x86\x03' + (0x4000 | 300).to_bytes(2, 'big')
                + (0x4000 | -290 + 8191).to_bytes(2, 'big') + (0x4000 | 490 + 8191).to_bytes(2, 'big') + joined)
        # Both laced blocks must split into the same four frames, with track number 1.
        for block in (xiph, ebml):
            # Compare the splitter's answer.
            self.assertEqual(matroska_details._frames(block), (1, frames))
        # Fixed-size lacing (flag 0x04): two frames of equal size.
        self.assertEqual(matroska_details._frames(head + b'\x84\x01' + b'xxyy'), (1, [b'xx', b'yy']))
        # No lacing: the whole payload is one frame.
        self.assertEqual(matroska_details._frames(head + b'\x80' + b'xxyy'), (1, [b'xxyy']))
        # Fixed-size lacing whose data cannot divide evenly must be refused.
        with self.assertRaises(ValueError):
            # Fixed-size lacing with uneven data must raise.
            matroska_details._frames(head + b'\x84\x01' + b'xxy')

    # Build the element list of a track that has one content encoding with compression settings, in the form
    # matroska_details expects. parts: extra (name, value) pairs; compression: compression field values by name.
    @staticmethod
    def track(*parts, **compression):
        # Pair an element name with its value, using the element's numeric id.
        element = lambda name, value: (matroska_details.IDS[name], value)
        # The compression sub-elements.
        packing = [element(name, value) for name, value in compression.items()]
        # The encoding holds the compression block plus any extra parts.
        encoding = [element('ContentCompression', packing), *(element(*part) for part in parts)]
        # Wrap in the encodings element of a track.
        return [element('ContentEncodings', [element('ContentEncoding', encoding)])]

    # Scenario: undo zlib, bzip2 and header stripping, then try damaged data and unsupported setups. A failure means
    # compressed frames are restored wrongly, damage is not noticed, or an unsupported method is treated as readable.
    def test_each_method_is_undone_and_anything_else_still_counts(self):
        # Sample content.
        data = b'subtitle ' * 40
        # Each row is (track description, how that track would store the data). Default method is zlib (algorithm 0);
        # algorithm 1 is bzip2; algorithm 3 is header stripping (the stored settings are the removed prefix).
        for track, stored in ((self.track(), zlib.compress(data)),
                              (self.track(ContentCompAlgo=1), bz2.compress(data)),
                              (self.track(ContentCompAlgo=3, ContentCompSettings=data[:5]), data[5:])):
            # The steps this track needs.
            steps = matroska_details.compression(track)
            # Undoing them must give back the data.
            self.assertEqual(matroska_details.uncompressed(stored, steps, matroska_details.FRAMES), data)
        # Truncated, extended and uncompressed data must all be refused.
        for damaged in (zlib.compress(data)[:-3], zlib.compress(data) + b'more', b'not compressed'):
            # A ValueError is the refusal.
            with self.assertRaises(ValueError):
                # Each damaged value must be refused.
                matroska_details.uncompressed(damaged, matroska_details.compression(self.track()), 1)
        # Another method, encryption, a scope this reader cannot undo, or no compression at all.
        for track in (self.track(ContentCompAlgo=2), self.track(('ContentEncodingType', 1)),
                      self.track(('ContentEncodingScope', 4)), self.track(('ContentEncryption', [])), []):
            # None means "cannot be undone, so it still counts as a difference".
            self.assertIsNone(matroska_details.compression(track))


# Protects the reader's tolerance of damaged files. Skipped without FFmpeg and MKVToolNix. A failure means a file
# cut short is rejected (or crashes) instead of being read as far as it goes.
@unittest.skipIf(fixtures.MISSING, 'FFmpeg or MKVToolNix is missing')
class MatroskaReaderTests(unittest.TestCase):
    # Scenario: cut a file in half, in the middle of its last cluster. A failure means the reader raises for a
    # truncated file instead of reading what is there.
    def test_a_file_cut_short_in_its_last_cluster_is_still_read(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # The whole file.
            whole = Path(folder) / 'whole.mkv'
            # Two seconds of a sine tone as PCM in Matroska.
            fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=2',
                         '-c:a', 'pcm_s16le', whole)
            # The truncated file.
            short = Path(folder) / 'short.mkv'
            # All bytes of the whole file.
            data = whole.read_bytes()
            # Keep only the first half.
            short.write_bytes(data[:len(data) // 2])
            # The one track is still found.
            self.assertEqual(len(matroska_details.tracks(matroska_details.read(short))), 1)
            # Reading the blocks must not raise.
            matroska_details.blocks(short)


# The minimum cache setting of a track is dropped without asking and named in the Run Log (D-472, #621).
class MinimumCacheTests(unittest.TestCase):
    """quiet_drops and verify_matroska_details, with the file comparison stood in for by a fixed list of lost details."""

    # Scenario: the MakeMKV phrase is split off. A failure means a MakeMKV rip would stop the job again.
    def test_the_minimum_cache_is_split_off_and_named_in_plain_words(self):
        # Every other phrase stays on the list that needs approval, in order.
        needed, notes = matroska_keep.quiet_drops(['the minimum cache of track 1', 'the maximum cache of track 1', 'the file family identifier'])
        # The maximum cache and the family identifier still need approval.
        self.assertEqual(needed, ['the maximum cache of track 1', 'the file family identifier'])
        # One plain sentence for the minimum cache.
        self.assertEqual(notes, ['The minimum-cache setting (an old playback hint) of track 1 was not kept.'])

    # Scenario: the prediction before a job no longer lists the minimum cache, for any value; the maximum cache is still listed.
    def test_the_prediction_does_not_list_the_minimum_cache(self):
        # A source whose track carries minimum cache 1 (MakeMKV) or a large value, and a maximum cache.
        for value in (1, 4096):
            # The track's elements, flattened the way expected_losses reads them.
            with self.subTest(minimum_cache=value), patch.object(matroska_keep.mkv, 'read', return_value={matroska_keep.mkv.INFO: []}), \
                    patch.object(matroska_keep.mkv, 'tracks', return_value=[0]), \
                    patch.object(matroska_keep.mkv, 'compression', return_value=False), \
                    patch.object(matroska_keep.mkv, 'get', return_value=None), \
                    patch.object(matroska_keep.mkv, 'children', return_value=[]), \
                    patch.object(matroska_keep, '_paths', return_value={}), \
                    patch.object(matroska_keep, '_flat', side_effect=lambda *_: [('MinCache', value), ('MaxCache', 8)]):
                # Only the maximum cache is predicted as lost.
                self.assertEqual(matroska_keep.expected_losses('x.mkv'), ['the maximum cache of track 1'])

    # Scenario: a MakeMKV-style copy whose only difference is the minimum cache completes with no approval and says so.
    def test_a_minimum_cache_alone_does_not_stop_the_job(self):
        # Lines the job reports.
        said = []
        # No approval and no way to ask.
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': None}), \
                patch.object(matroska_keep, 'differences', return_value=['the minimum cache of track 1']):
            # Must not raise UnagreedLosses.
            worker.verify_matroska_details('a.mkv', 'b.mkv', [], (), said.append)
        # The Run Log sentence is there.
        self.assertIn('The minimum-cache setting (an old playback hint) of track 1 was not kept.', said)

    # Scenario: any other unwritable item still stops the job, even beside a minimum cache.
    def test_another_unwritable_item_still_stops_the_job(self):
        # No approval and no way to ask.
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': None}), \
                patch.object(matroska_keep, 'differences', return_value=['the minimum cache of track 1', 'the maximum cache of track 1']):
            # The maximum cache is not covered by D-472.
            with self.assertRaises(worker.UnagreedLosses) as stopped:
                # Checked after a copy.
                worker.verify_matroska_details('a.mkv', 'b.mkv', [], (), lambda _: None)
        # Only the maximum cache is named as unagreed.
        self.assertEqual(stopped.exception.names, ['the maximum cache of track 1'])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
