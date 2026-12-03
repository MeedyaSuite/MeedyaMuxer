# Smaller faults from the review of f06bdbe, each with a test that fails on the old code.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only: bulk changes with infinite, enormous or zero-divided numbers, UIDs the app cannot hold, line and
paragraph separators in names, the folder an edited remux output is staged in, a staging cleanup that must not touch the
published file's mode, and a FLAC file that starts with an ID3 tag."""
import hashlib
import os
from pathlib import Path
import stat
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_save
import chapters
import job_control
import media_fixtures as media


def document(*starts):
    rows = [chapters.new_chapter(start, [{'name': f'C{number}', 'language': 'und'}], uid=number + 1)
            for number, start in enumerate(starts)]
    return {'origin': 'mkv', 'editions': [chapters.new_edition(rows, True, uid=77)]}


class BulkChangesRefuseBadNumbers(unittest.TestCase):
    def modify(self, **job):
        return chapter_files.modify_job({'document': document(0, 1_000_000_000), 'edition': 0, 'path': [], **job})

    def test_a_shift_or_factor_that_is_not_a_usable_number_is_refused_in_plain_words(self):
        bad = [dict(action='shift', offsetMs=float('inf')), dict(action='shift', offsetMs=float('nan')),
               dict(action='shift', offsetMs=1e300), dict(action='shift', offsetMs='abc'), dict(action='shift'),
               dict(action='stretch', factor='1/0'), dict(action='stretch', factor=float('inf')),
               dict(action='stretch', factor='1e999999'), dict(action='stretch', factor=10 ** 15),
               dict(action='stretch', factor=0)]
        for job in bad:
            with self.subTest(job=job):
                with self.assertRaises(ValueError) as caught:
                    self.modify(**job)
                text = str(caught.exception)
                self.assertNotIn('Fraction(', text)
                self.assertNotIn('inf', text.lower().replace('information', ''))
                self.assertTrue(text.endswith(('.', ')')) or 'more than zero' in text, text)

    def test_a_result_past_the_largest_time_is_refused_and_ordinary_changes_still_work(self):
        with self.assertRaises(ValueError):
            self.modify(action='stretch', factor=10 ** 12)   # a start of a second becomes 30 000 years
        result = self.modify(action='shift', offsetMs=500)['document']['editions'][0]['chapters']
        self.assertEqual([c['start'] for c in result], [500_000_000, 1_500_000_000])
        result = self.modify(action='stretch', factor='25/24')['document']['editions'][0]['chapters']
        self.assertEqual(result[1]['start'], 1_041_666_667)


class DocumentShape(unittest.TestCase):
    def test_uids_the_app_cannot_hold_are_refused(self):
        for uid in (-1, 2 ** 64, True, 'x', 1.5):
            with self.subTest(uid=uid):
                doc = document(0)
                doc['editions'][0]['chapters'][0]['uid'] = uid
                with self.assertRaises(ValueError):
                    chapter_files.validate_shape(doc)
                doc = document(0)
                doc['editions'][0]['uid'] = uid
                with self.assertRaises(ValueError):
                    chapter_files.validate_shape(doc)
        doc = document(0)
        doc['editions'][0]['chapters'][0]['uid'] = 2 ** 64 - 1
        chapter_files.validate_shape(doc)

    def test_line_and_paragraph_separators_in_a_name_are_an_error(self):
        for separator in (' ', ' ', '\n', '\x85'):
            with self.subTest(separator=repr(separator)):
                doc = document(0)
                doc['editions'][0]['chapters'][0]['names'][0]['name'] = f'one{separator}two'
                problems = chapters.check(doc, 'mkv', 4_000_000_000, None)
                self.assertTrue(any(p['code'] == 'bad-name' and p['level'] == 'error' for p in problems), problems)


class StagingCleanup(unittest.TestCase):
    def test_cleanup_never_changes_the_mode_of_a_file_that_has_another_name_outside(self):
        with tempfile.TemporaryDirectory() as holder:
            root = Path(holder)
            published = root / 'published.mp3'
            published.write_bytes(b'sound')
            os.chmod(published, 0o444)
            folder = root / '.meedya-chapters-x'
            folder.mkdir()
            os.link(published, folder / 'staged.mp3')
            (folder / 'other.tmp').write_bytes(b'x')
            os.chmod(folder, 0o500)   # cannot be emptied until its permissions are put right
            self.assertTrue(job_control.remove_folder(str(folder)))
            self.assertFalse(folder.exists())
            self.assertEqual(stat.S_IMODE(published.stat().st_mode), 0o444)
            self.assertEqual(published.read_bytes(), b'sound')


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class OutputFolder(unittest.TestCase):
    def test_an_edited_remux_output_is_staged_in_a_swept_folder_that_survives_deny_delete_cleanup(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder)
            partial = fx.clip(folder, 'out.mp4')
            doc = document(0, 2_000_000_000)
            calls = []
            real_staging, real_sweep = job_control.staging, job_control.sweep_staging

            def spy_staging(prefix, parent):
                calls.append(('staging', prefix))
                return real_staging(prefix, parent)

            def spy_sweep(prefix, parent, *rest):
                calls.append(('sweep', prefix))
                return real_sweep(prefix, parent, *rest)
            with patch.object(job_control, 'staging', spy_staging), patch.object(job_control, 'sweep_staging', spy_sweep):
                written = chapter_save.apply_to_output(partial, doc, dict(fx.TOOLS))
            self.assertEqual(written, 2)
            self.assertEqual(calls, [('sweep', '.chap-'), ('staging', '.chap-')])
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.chap-')], [])


class FlacWithLeadingTag(unittest.TestCase):
    def test_chapter_comments_are_read_from_a_flac_that_starts_with_an_id3_tag(self):
        def comments(entries):
            vendor = b'test'
            body = struct.pack('<I', len(vendor)) + vendor + struct.pack('<I', len(entries))
            return body + b''.join(struct.pack('<I', len(e)) + e for e in entries)
        streaminfo = b'\0' * 34
        block = comments([b'CHAPTER001=00:00:00.000', b'CHAPTER001NAME=Start'])
        flac = (b'fLaC' + bytes([0]) + len(streaminfo).to_bytes(3, 'big') + streaminfo
                + bytes([0x84]) + len(block).to_bytes(3, 'big') + block)
        id3 = b'ID3' + bytes([3, 0, 0]) + bytes([0, 0, 0, 20]) + b'\0' * 20
        with tempfile.TemporaryDirectory() as holder:
            path = Path(holder) / 'tagged.flac'
            path.write_bytes(id3 + flac)
            self.assertEqual(chapter_files.vorbis_comments(path), ['CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Start'])
            plain = Path(holder) / 'plain.flac'
            plain.write_bytes(flac)
            self.assertEqual(chapter_files.vorbis_comments(plain), ['CHAPTER001=00:00:00.000', 'CHAPTER001NAME=Start'])


if __name__ == '__main__':
    unittest.main()
