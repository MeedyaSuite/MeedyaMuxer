# Smaller faults from the review of f06bdbe, each with a test that fails on the old code.
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: a regression test for the second round of chapter worker review findings. It covers the bulk
# change functions in src/chapter_files.py (shift and stretch of chapter times), the document shape validator, the
# chapter checker in src/chapters.py, staging folder cleanup in src/job_control.py, saving chapters into a remux
# output (src/chapter_save.py) and reading Vorbis comments from FLAC files. Fixtures come from tests/chapter_fixtures.py.
"""Generated files only: bulk changes with infinite, enormous or zero-divided numbers, UIDs the app cannot hold, line and
paragraph separators in names, the folder an edited remux output is staged in, a staging cleanup that must not touch the
published file's mode, and a FLAC file that starts with an ID3 tag."""
# NOTE: hashlib is imported but never used in this module (an unused import).
import hashlib
# os provides chmod and hard links for the cleanup test.
import os
# Path builds file paths.
from pathlib import Path
# stat reads a file's permission bits.
import stat
# struct packs the little-endian lengths of a FLAC Vorbis comment block.
import struct
# sys gives the import path.
import sys
# tempfile makes throwaway folders.
import tempfile
# unittest is the test framework.
import unittest
# patch swaps functions for spies during one test.
from unittest.mock import patch

# Make src importable without installing.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Make the sibling fixture modules importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Job level chapter functions: modify, validate, read tags.
import chapter_files
# Shared chapter fixtures (tool paths, a small clip maker).
import chapter_fixtures as fx
# Saving chapters into an output file.
import chapter_save
# The chapter model and checker.
import chapters
# Staging folder helpers.
import job_control
# Detects FFmpeg and builds media samples.
import media_fixtures as media


# Build a document with one chapter per given start time (nanoseconds). Names are C0, C1 ...; uids are 1, 2 ...;
# the single edition has uid 77. Returns the document dict.
def document(*starts):
    # One chapter row per start time; the name and uid come from its position.
    rows = [chapters.new_chapter(start, [{'name': f'C{number}', 'language': 'und'}], uid=number + 1)
            for number, start in enumerate(starts)]
    # Wrap the rows in a default edition.
    return {'origin': 'mkv', 'editions': [chapters.new_edition(rows, True, uid=77)]}


# Protects the shift and stretch bulk changes against numbers that cannot be used (infinite, NaN, huge, text, zero):
# they must be refused in plain words, never crash or produce an absurd time.
class BulkChangesRefuseBadNumbers(unittest.TestCase):
    # Helper (not a test): run a modify job on a two chapter document (0 s and 1 s); extra keys select the action.
    def modify(self, **job):
        # The job needs the document, the edition index and an empty path (top level chapters).
        return chapter_files.modify_job({'document': document(0, 1_000_000_000), 'edition': 0, 'path': [], **job})

    # Scenario: ten unusable shift or stretch inputs. A failure means one is accepted, or the message leaks
    # Python detail (Fraction(...), inf) instead of plain words.
    def test_a_shift_or_factor_that_is_not_a_usable_number_is_refused_in_plain_words(self):
        # Infinite, NaN, enormous, text and missing shifts; then bad stretch factors (zero division, inf, huge, zero).
        bad = [dict(action='shift', offsetMs=float('inf')), dict(action='shift', offsetMs=float('nan')),
               dict(action='shift', offsetMs=1e300), dict(action='shift', offsetMs='abc'), dict(action='shift'),
               dict(action='stretch', factor='1/0'), dict(action='stretch', factor=float('inf')),
               dict(action='stretch', factor='1e999999'), dict(action='stretch', factor=10 ** 15),
               dict(action='stretch', factor=0)]
        # Each job is a separate sub-test so one failure does not hide the others.
        for job in bad:
            with self.subTest(job=job):
                # Each must raise ValueError.
                with self.assertRaises(ValueError) as caught:
                    self.modify(**job)
                # The message text to inspect.
                text = str(caught.exception)
                # No leaked Fraction repr.
                self.assertNotIn('Fraction(', text)
                # No bare "inf" (the word "information" is removed first so it is not a false hit).
                self.assertNotIn('inf', text.lower().replace('information', ''))
                # The message must read as a sentence (ends with . or )) or say "more than zero".
                self.assertTrue(text.endswith(('.', ')')) or 'more than zero' in text, text)

    # Scenario: one change that overflows the largest representable time and two ordinary changes. A failure means
    # the limit is not enforced or normal shifts and stretches broke.
    def test_a_result_past_the_largest_time_is_refused_and_ordinary_changes_still_work(self):
        # Stretching by 10^12 must be refused.
        with self.assertRaises(ValueError):
            self.modify(action='stretch', factor=10 ** 12)   # a start of a second becomes 30 000 years
        # A 500 ms shift gives the chapters of the first edition.
        result = self.modify(action='shift', offsetMs=500)['document']['editions'][0]['chapters']
        # 0 s and 1 s become 0.5 s and 1.5 s, in nanoseconds.
        self.assertEqual([c['start'] for c in result], [500_000_000, 1_500_000_000])
        # A 25/24 stretch (PAL to film speed style) as an exact fraction.
        result = self.modify(action='stretch', factor='25/24')['document']['editions'][0]['chapters']
        # 1 s times 25/24 is 1.041666667 s, rounded to the nearest nanosecond.
        self.assertEqual(result[1]['start'], 1_041_666_667)


# Protects the document shape validator: identifiers and names the app cannot store must be refused up front.
class DocumentShape(unittest.TestCase):
    # Scenario: unsuitable UIDs on a chapter and then on an edition. A failure means a bad UID is saved, and later
    # fails inside a tool. The largest allowed value (2**64 - 1) must still pass.
    def test_uids_the_app_cannot_hold_are_refused(self):
        # Negative, too big, a boolean (True is an int in Python), text, and a fraction.
        for uid in (-1, 2 ** 64, True, 'x', 1.5):
            with self.subTest(uid=uid):
                # Fresh document with the bad UID on the chapter.
                doc = document(0)
                # Poison the chapter UID.
                doc['editions'][0]['chapters'][0]['uid'] = uid
                # The validator must refuse it.
                with self.assertRaises(ValueError):
                    chapter_files.validate_shape(doc)
                # Fresh document again, this time with the bad UID on the edition.
                doc = document(0)
                # Poison the edition UID.
                doc['editions'][0]['uid'] = uid
                # Also refused.
                with self.assertRaises(ValueError):
                    chapter_files.validate_shape(doc)
        # Boundary case: the largest unsigned 64-bit value is legal.
        doc = document(0)
        # Set it on the chapter.
        doc['editions'][0]['chapters'][0]['uid'] = 2 ** 64 - 1
        # Must not raise.
        chapter_files.validate_shape(doc)

    # Scenario: names containing line or paragraph separators (U+2028, U+2029), newline and NEL. A failure means a
    # name that can break lines in a player or a file is accepted.
    def test_line_and_paragraph_separators_in_a_name_are_an_error(self):
        # NOTE: the first two separators are invisible Unicode characters (U+2028 and U+2029) in the source.
        for separator in (' ', ' ', '\n', '\x85'):
            with self.subTest(separator=repr(separator)):
                # A one chapter document.
                doc = document(0)
                # Put the separator in the middle of the name.
                doc['editions'][0]['chapters'][0]['names'][0]['name'] = f'one{separator}two'
                # Run the full checker for a Matroska output (the numbers are the duration in ns and no file).
                problems = chapters.check(doc, 'mkv', 4_000_000_000, None)
                # An error with code bad-name must be among the problems.
                self.assertTrue(any(p['code'] == 'bad-name' and p['level'] == 'error' for p in problems), problems)


# Protects the cleanup of staging folders: removing a folder must never alter the permissions of a file that
# also exists under another name outside it (a hard link to the published output).
class StagingCleanup(unittest.TestCase):
    # Scenario: a published read-only file hard linked into an unwritable staging folder. A failure means the
    # cleanup made the published file writable (or deleted it).
    def test_cleanup_never_changes_the_mode_of_a_file_that_has_another_name_outside(self):
        # Temporary holder for the whole scenario.
        with tempfile.TemporaryDirectory() as holder:
            # Path form of the holder.
            root = Path(holder)
            # The "published" file outside the staging folder.
            published = root / 'published.mp3'
            # Give it content.
            published.write_bytes(b'sound')
            # Make it read-only (0o444).
            os.chmod(published, 0o444)
            # The staging folder, named with the app's marker prefix.
            folder = root / '.meedya-chapters-x'
            # Create it.
            folder.mkdir()
            # A second name (hard link) for the same file inside the staging folder.
            os.link(published, folder / 'staged.mp3')
            # An ordinary leftover file too.
            (folder / 'other.tmp').write_bytes(b'x')
            os.chmod(folder, 0o500)   # cannot be emptied until its permissions are put right
            # remove_folder must repair the folder permissions and report success.
            self.assertTrue(job_control.remove_folder(str(folder)))
            # The folder is gone.
            self.assertFalse(folder.exists())
            # The published file kept its read-only mode.
            self.assertEqual(stat.S_IMODE(published.stat().st_mode), 0o444)
            # And its content.
            self.assertEqual(published.read_bytes(), b'sound')


# Protects where an edited remux output is staged: in a marked staging folder that is swept first and removed
# afterwards. Skipped unless FFmpeg and MKVToolNix are installed (they are used to make the sample).
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class OutputFolder(unittest.TestCase):
    # Scenario: apply a chapter document to a real small MP4, with spies on the staging helpers. A failure means
    # the staging folder is not swept before use, uses a different prefix, or is left behind.
    def test_an_edited_remux_output_is_staged_in_a_swept_folder_that_survives_deny_delete_cleanup(self):
        # Folder for the sample.
        with tempfile.TemporaryDirectory() as holder:
            # Path form.
            folder = Path(holder)
            # A short clip standing in for a remux output.
            partial = fx.clip(folder, 'out.mp4')
            # Two chapters, at 0 s and 2 s.
            doc = document(0, 2_000_000_000)
            # Record of helper calls, in order.
            calls = []
            # Keep the real functions so the spies can call through.
            real_staging, real_sweep = job_control.staging, job_control.sweep_staging

            # Spy: notes the prefix then calls the real staging context manager.
            def spy_staging(prefix, parent):
                # Log the call.
                calls.append(('staging', prefix))
                # Behave exactly like the real one.
                return real_staging(prefix, parent)

            # Spy: notes the prefix then calls the real sweep.
            def spy_sweep(prefix, parent, *rest):
                # Log the call.
                calls.append(('sweep', prefix))
                # Behave exactly like the real one.
                return real_sweep(prefix, parent, *rest)
            # Install both spies for the duration of the call.
            with patch.object(job_control, 'staging', spy_staging), patch.object(job_control, 'sweep_staging', spy_sweep):
                # Apply the chapters to the clip; the return value is the number of chapters written.
                written = chapter_save.apply_to_output(partial, doc, dict(fx.TOOLS))
            # Both chapters were written.
            self.assertEqual(written, 2)
            # Sweep happened first, then staging, both with the ".chap-" prefix.
            self.assertEqual(calls, [('sweep', '.chap-'), ('staging', '.chap-')])
            # No ".chap-" staging folder is left next to the output.
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.chap-')], [])


# Protects reading chapter data from FLAC files that begin with an ID3 tag (some taggers prepend one), which
# the FLAC reader used to refuse.
class FlacWithLeadingTag(unittest.TestCase):
    # Scenario: build a tiny FLAC by hand, once with an ID3v2 tag in front and once without. A failure means the
    # reader fails to skip the ID3 tag, so the chapters of such files are lost.
    def test_chapter_comments_are_read_from_a_flac_that_starts_with_an_id3_tag(self):
        # Pack a Vorbis comment block body from a list of byte strings (all lengths are little-endian 32-bit).
        def comments(entries):
            # Vendor string required by the Vorbis comment format.
            vendor = b'test'
            # Vendor length, vendor, then the number of comments.
            body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries))
            # Each comment is its length followed by its bytes.
            return body + b''.join(struct.pack('<I', len(e)) + e for e in entries)
        # A STREAMINFO block body: 34 zero bytes is the required size (content is irrelevant here).
        streaminfo = b'\0' * 34
        # The comment block with one chapter (time and name).
        block = comments([b'CHAPTER001=00:00:00.000', b'CHAPTER001NAME=Start'])
        # FLAC: marker "fLaC", STREAMINFO header (type 0, 24-bit length), body, then a last-block (0x84 = last flag
        # plus type 4 VORBIS_COMMENT) header and the comment block.
        flac = (b'fLaC' + bytes([0]) + len(streaminfo).to_bytes(3, 'big') + streaminfo
                + bytes([0x84]) + len(block).to_bytes(3, 'big') + block)
        # ID3v2.3 header: "ID3", version 3.0, no flags, 4 bytes of size (20) and 20 bytes of padding.
        id3 = b'ID3' + bytes([3, 0, 0]) + bytes([0, 0, 0, 20]) + b'\0' * 20
        # Folder for the sample files.
        with tempfile.TemporaryDirectory() as holder:
            # FLAC with the ID3 tag in front.
            path = Path(holder) / 'tagged.flac'
            # Write tag then FLAC data.
            path.write_bytes(id3 + flac)
            # The reader must still find both chapter comments.
            self.assertEqual(chapter_files.vorbis_comments(path), ['CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Start'])
            # Control sample: the same FLAC with no ID3 tag.
            plain = Path(holder) / 'plain.flac'
            # Write just the FLAC data.
            plain.write_bytes(flac)
            # The result must be identical.
            self.assertEqual(chapter_files.vorbis_comments(plain), ['CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Start'])


# Allow running this file directly with python3.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
