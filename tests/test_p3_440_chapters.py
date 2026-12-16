# Tests for two small behaviour changes made in the #440 clean-up (package P3): chapter_suggest.add_to_document and chapter_save.stage_sound.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: protects (1) the chapter-count limit in add_to_document, which now counts the chapters that remain after a
# 'replace', and (2) stage_sound, which now removes the staged copy when its tag/track check or packet check fails, as its
# other failure paths already did. No media tools are needed: the file writers and checkers are replaced by small stand-ins.

"""Chapter limit after a replace, and clean-up of the staged copy after a late failure."""
# Path gives object-style file paths.
from pathlib import Path
# sys extends the import path.
import sys
# tempfile gives throw-away folders.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces functions.
from unittest.mock import patch

# Put src/ first so the repository's modules import without installing them.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The modules under test and the chapter model they use.
import chapter_files
import chapter_save
import chapter_sound
import chapter_suggest
import chapters


# Helper: a document with one set holding `count` chapters at one-second steps.
def document_with(count):
    # new_chapter(start, names, uid): a distinct UID for each so the document is valid.
    return {'editions': [chapters.new_edition([chapters.new_chapter(number * 1_000_000_000, [{'name': f'c{number}', 'language': 'en'}], number + 1)
                                               for number in range(count)], uid=99)]}


# Class: protects the chapter limit rule of add_to_document. A failure means a replace is refused although the result would fit,
# or a 'keep' is allowed past the limit.
class LimitAfterReplace(unittest.TestCase):
    # Scenario: the limit is 3 and the set already holds 3 chapters. Replacing them with 2 new ones leaves 2, so it must work.
    def test_replace_counts_what_remains(self):
        # Lower the limit for this test only.
        with patch.object(chapters, 'MAX_CHAPTERS', 3):
            # A full set.
            document = document_with(3)
            # Replace with two suggested chapters; this used to be refused although only two would remain.
            replaced = chapter_suggest.add_to_document(document, 0, [{'ns': 0, 'name': 'a'}, {'ns': 5, 'name': 'b'}], mode='replace')
            # Three were replaced and two remain.
            self.assertEqual(replaced, 3)
            self.assertEqual(len(document['editions'][0]['chapters']), 2)

    # Scenario: the same full set with 'keep' would reach 5, so it is still refused, and nothing changes.
    def test_keep_still_refused_over_the_limit(self):
        # Lower the limit for this test only.
        with patch.object(chapters, 'MAX_CHAPTERS', 3):
            # A full set.
            document = document_with(3)
            # Keeping the old chapters and adding two would pass the limit.
            with self.assertRaises(ValueError):
                chapter_suggest.add_to_document(document, 0, [{'ns': 7, 'name': 'a'}, {'ns': 8, 'name': 'b'}], mode='keep')
            # The set is unchanged.
            self.assertEqual(len(document['editions'][0]['chapters']), 3)

    # Scenario: a replace whose new rows alone pass the limit is refused.
    def test_replace_over_the_limit_is_refused(self):
        # Lower the limit for this test only.
        with patch.object(chapters, 'MAX_CHAPTERS', 3):
            # A set with one chapter.
            document = document_with(1)
            # Four new rows cannot fit in a limit of three.
            with self.assertRaises(ValueError):
                chapter_suggest.add_to_document(document, 0, [{'ns': n, 'name': 'x'} for n in range(4)], mode='replace')


# Class: protects the clean-up in stage_sound. A failure means a failed check leaves a staged copy behind (harmless, as the
# staging folder is removed, but it differs from the other failure paths).
class StagedCopyRemoved(unittest.TestCase):
    # Helper: runs stage_sound for FLAC with stand-ins, so only the two late checks decide the result. `tags_equal` and
    # `packets_equal` choose which check fails. Returns (the error, whether the staged copy still exists).
    def run_stage(self, tags_equal, packets_equal):
        # Scratch folders for the source and the staging area.
        with tempfile.TemporaryDirectory() as root:
            # The source file and the staging folder.
            source, folder = Path(root, 'a.flac'), Path(root, 'staging')
            # Make both.
            source.write_bytes(b'fLaC')
            folder.mkdir()

            # Stand-in writer: makes the staged copy.
            def write_flac(src, target, rows):
                Path(target).write_bytes(b'fLaC')

            # Stand-in for the description of tags and tracks: the same for both files, or different for the copy.
            def description(path, tools):
                return {'streams': ['s'], 'tags': 'same' if tags_equal or Path(path) == source else 'other'}

            # Stand-in packet digest: the same for both, or different for the copy.
            def digest(path, tools):
                return 'd' if packets_equal or Path(path) == source else 'e'

            # Replace everything that needs real media tools.
            with patch.object(chapter_sound, 'flac_inventory', lambda path: 'inventory'), \
                    patch.object(chapter_sound, 'write_flac', write_flac), \
                    patch.object(chapter_files, 'read_document', lambda path, tools: ({'editions': []}, None)), \
                    patch.object(chapter_save, 'sound_description', description), \
                    patch.object(chapter_save, 'packet_digest', digest):
                # Run it and catch the refusal.
                with self.assertRaises(ValueError) as caught:
                    chapter_save.stage_sound(source, folder, {'editions': []}, 'flac', {}, free_bytes=10 ** 9)
            # The staged copy is where stage_sound put it.
            return str(caught.exception), (folder / source.name).exists()

    # Scenario: the tags or tracks of the copy differ. The copy must be removed.
    def test_tag_or_track_difference_removes_copy(self):
        message, left = self.run_stage(tags_equal=False, packets_equal=True)
        # The refusal is the usual one.
        self.assertIn('The tags or tracks of the copy differ', message)
        # Nothing is left behind.
        self.assertFalse(left)

    # Scenario: the packets of the copy differ. The copy must be removed.
    def test_packet_difference_removes_copy(self):
        message, left = self.run_stage(tags_equal=True, packets_equal=False)
        # The refusal is the usual one.
        self.assertIn('The sound of the copy differs', message)
        # Nothing is left behind.
        self.assertFalse(left)


# Run the tests when this file is started directly.
if __name__ == '__main__':
    unittest.main()
