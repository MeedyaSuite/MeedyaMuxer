# MKV chapter pictures are kept in a .meedyameta file instead of lost, through the real job runner; the safe summary command; loss item text (#410, D-249, D-256).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix. HOME and TMPDIR should be scratch folders when this runs."""
# io captures what the worker prints.
import io
# json reads the worker's summary line.
import json
# os restricts the environment for a job.
import os
# Path builds paths.
from pathlib import Path
# subprocess makes the test pictures with FFmpeg.
import subprocess
# sys.path lets the test import the worker modules.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the framework.
import unittest
# patch silences the worker's output and its dependency check.
from unittest.mock import patch

# The worker modules and the test helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import chapter_pictures as pictures
import chapter_saving as saving
import library_metadata as library
import loss_items
import media_fixtures as media
import meedyameta as reader
import meedyameta_sidecar as sidecar
import output_names
import remux_helper as worker

# Three chapters, as the existing chapter-picture tests use.
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]
# The shared vectors.
VECTORS = Path(__file__).resolve().parents[1] / 'tests' / 'vectors' / 'meedyameta'


def make_jpeg(folder, filename, colour):
    """A 320 by 180 JPEG of one colour made with FFmpeg; returns its bytes."""
    # The file.
    path = Path(folder) / filename
    # One frame of one colour.
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    # Its bytes.
    return path.read_bytes()


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SavedFiles(unittest.TestCase):
    """A real job: an MP4 with three chapter pictures saved as MKV and as MP4."""

    @classmethod
    def setUpClass(cls):
        # One scratch folder for the class.
        folder = tempfile.TemporaryDirectory()
        # Removed afterwards.
        cls.addClassCleanup(folder.cleanup)
        # The root.
        cls.root = Path(folder.name)
        # Case counter.
        cls.number = 0
        # A short clip to build the sources from.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Three different pictures.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    def setUp(self):
        # A folder for this case.
        SavedFiles.number += 1
        # Make it.
        self.folder = self.root / f'case{self.number}'
        # Create.
        self.folder.mkdir()
        # The helper that stores pictures in chapters.
        self.saver = saving.Saver(self.folder)

    def source(self, give=True):
        # A flat MP4 with three chapters.
        path = fx.flat_mp4(self.folder, 'src.mp4', THREE, source=self.base)
        # With pictures on them.
        if give:
            def change(document):
                # One picture per chapter.
                for position, chapter in enumerate(document['editions'][0]['chapters']):
                    # Stored byte for byte as given.
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
            # Write them into the MP4.
            self.saver.save(path, change)
        # The path.
        return path

    def held(self, path):
        # The pictures an MP4 holds, as bytes.
        with open(path, 'rb') as file:
            # Read the movie index.
            _, _, movie = library.mp4_movie_index(file)
            # The pictures.
            return chapter_files.mp4_chapter_pictures(file, movie)

    def run_job(self, source, extension, **more):
        # Where the output goes.
        destination = self.folder / f'out{extension}'
        # A minimal job.
        job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': False,
               'titles': [], **more}
        # What the worker prints.
        printed = io.StringIO()
        # Run it as the app does, without the dependency check.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), patch.object(worker, 'check_dependencies', return_value=True):
            # The job ends normally or with SystemExit.
            try:
                # Run.
                worker.run_native_job(job, batch=True)
            # A failure shows as an exit status.
            except SystemExit as stopped:
                # Keep the status.
                status = stopped.code
            # Normal end.
            else:
                # Success.
                status = 0
        # The output, what was printed and the status.
        return destination, printed.getvalue(), status

    def test_chapter_pictures_an_mkv_cannot_hold_are_kept_in_the_sidecar_byte_for_byte(self):
        # The MP4 holds three pictures.
        source = self.source()
        # Remember exactly what it holds.
        originals = self.held(source)
        # The byte-for-byte comparison below needs three real pictures.
        self.assertEqual(originals, self.jpegs)
        # Save as MKV with the worker's default setting.
        out, printed, status = self.run_job(source, '.mkv')
        # The job worked.
        self.assertEqual(status, 0, printed)
        # The MKV and its sidecar are beside each other, nothing else is added.
        self.assertTrue((self.folder / 'out.meedyameta').is_file(), printed)
        # The message says where the pictures are.
        self.assertIn('3 chapter picture(s) that MKV files cannot hold are kept there', printed)
        # Read the sidecar strictly.
        with reader.open_manifest(self.folder / 'out.meedyameta') as manifest:
            # Every item is fine.
            self.assertEqual(manifest.item_report(), [])
            # One entry, for the MKV.
            entry = manifest.entries[0]
            # The identity is the MKV that was just saved.
            self.assertEqual((entry['media']['fileName'], entry['media']['container'], entry['media']['sizeBytes']),
                             ('out.mkv', 'matroska', out.stat().st_size))
            # The fingerprint matches the real file.
            self.assertEqual(entry['media']['fingerprint']['value'], reader.fingerprint_file(out))
            # Three chapters, three pictures, three losses (the MKV holds none of them).
            self.assertEqual((len(entry['editions'][0]['chapters']), len(entry['pictures']), len(entry['losses'])), (3, 3, 3))
            # Each picture is byte-identical to the one in the MP4.
            self.assertEqual([manifest.read_asset(p['asset']) for p in entry['pictures']], originals)
            # And says the MKV does not hold it.
            self.assertTrue(all(p['inMedia'] is False and p['origin'] == 'kept' for p in entry['pictures']))
            # The generator names the app and nothing personal.
            self.assertEqual(entry['generator']['app'], 'MeedyaMuxer')
        # The sidecar holds no folder or user name.
        text = (self.folder / 'out.meedyameta').read_text(encoding='utf-8')
        # Neither the scratch folder nor the home folder.
        self.assertNotIn(str(self.folder), text)
        # The home folder of the person running the test.
        self.assertNotIn(str(Path.home()), text)
        # No leftover working folder or temporary file.
        self.assertEqual([p.name for p in self.folder.glob('.out.meedyameta*')], [])
        # The MKV's chapters are the source's.
        self.assertEqual([c['names'][0]['name'] for c in entry['editions'][0]['chapters']], ['Intro', 'Main', 'End'])

    def test_nothing_is_written_when_the_setting_says_ask_or_when_nothing_is_lost(self):
        # With pictures but the setting 'ask': no sidecar.
        source = self.source()
        # Run.
        _, printed, status = self.run_job(source, '.mkv', sidecar='ask')
        # Worked, no manifest.
        self.assertEqual((status, (self.folder / 'out.meedyameta').exists()), (0, False), printed)
        # A source without pictures and the default setting: nothing is lost, so nothing is written.
        plain = self.source(give=False)
        # Another output name.
        self.folder.joinpath('out.mkv').unlink()
        # Run.
        _, printed, status = self.run_job(plain, '.mkv')
        # No manifest.
        self.assertEqual((status, (self.folder / 'out.meedyameta').exists()), (0, False), printed)

    def test_every_saved_file_setting_writes_a_full_copy_even_when_the_file_holds_everything(self):
        # An MP4 with pictures saved as MP4 holds them itself.
        source = self.source()
        # Run with 'always'.
        out, printed, status = self.run_job(source, '.mov', sidecar='always')
        # Worked.
        self.assertEqual(status, 0, printed)
        # The sidecar exists and holds the pictures as a copy of what the file holds.
        with reader.open_manifest(self.folder / 'out.meedyameta') as manifest:
            # The entry.
            entry = manifest.entries[0]
            # Three pictures, none of them a loss.
            self.assertEqual((len(entry['pictures']), 'losses' in entry), (3, False))
            # The file holds them too.
            self.assertTrue(all(p['inMedia'] is True for p in entry['pictures']))
            # Still byte-identical.
            self.assertEqual([manifest.read_asset(p['asset']) for p in entry['pictures']], self.jpegs)

    def test_a_hostile_manifest_beside_the_source_changes_nothing_and_the_job_still_works(self):
        # A hostile file named like the source's manifest.
        hostile = self.folder / 'src.meedyameta'
        # Copy a vector in.
        hostile.write_bytes((VECTORS / 'hostile' / 'h05-duplicate-key.meedyameta').read_bytes())
        # Remember it.
        before = hostile.read_bytes()
        # The source.
        source = self.source()
        # Save as MKV.
        out, printed, status = self.run_job(source, '.mkv')
        # The job worked and the hostile file is untouched.
        self.assertEqual((status, hostile.read_bytes()), (0, before), printed)

    def test_a_hostile_manifest_at_the_outputs_name_is_never_overwritten_and_the_media_is_still_saved(self):
        # A hostile file where the output's manifest would go.
        hostile = self.folder / 'out.meedyameta'
        # Not JSON at all.
        hostile.write_bytes(b'\xef\xbb\xbfnot a manifest')
        # The source.
        source = self.source()
        # Save as MKV.
        out, printed, status = self.run_job(source, '.mkv')
        # The MKV is saved, the hostile file untouched, and the message says nothing was kept.
        self.assertEqual((status, out.is_file(), hostile.read_bytes()), (0, True, b'\xef\xbb\xbfnot a manifest'), printed)
        # Said plainly.
        self.assertIn('The .meedyameta file was not written', printed)


class SummaryCommand(unittest.TestCase):
    """`--meedyameta-read`: a safe, one-line summary."""

    def summary(self, path):
        # Capture what the command prints.
        printed = io.StringIO()
        # Run it.
        with patch('sys.stdout', printed):
            # Same function the command line calls.
            worker.run_meedyameta_read(str(path))
        # Exactly one line.
        lines = printed.getvalue().splitlines()
        # One line, with the prefix.
        self.assertEqual(len(lines), 1)
        # The prefix.
        self.assertTrue(lines[0].startswith('MEEDYAMETA_SUMMARY='))
        # The JSON.
        return json.loads(lines[0].split('=', 1)[1])

    def test_a_valid_manifest_gives_counts_and_no_line_breaks_even_when_a_title_tries_to_forge_a_line(self):
        # v08 holds a title that tries to forge a worker line.
        result = self.summary(VECTORS / 'valid' / 'v08-control-characters.meedyameta')
        # Read fine.
        self.assertTrue(result['ok'])
        # One entry with counts.
        self.assertEqual(result['entries'][0]['counts']['tags'], 1)

    def test_a_refused_manifest_gives_a_reason_and_a_plain_message(self):
        # The duplicate-key vector.
        result = self.summary(VECTORS / 'hostile' / 'h05-duplicate-key.meedyameta')
        # Refused.
        self.assertEqual((result['ok'], result['reason']), (False, 'duplicate-key'))
        # In plain words, ending as the spec says.
        self.assertTrue(result['message'].endswith('Nothing was changed.'))

    def test_a_newer_major_version_shows_only_who_wrote_it_and_for_which_file(self):
        # v06.
        result = self.summary(VECTORS / 'valid' / 'v06-newer-major.meedyameta')
        # Read-only, nothing else.
        self.assertEqual((result['ok'], result['readOnly'], result['entries']), (True, 'newer-major', []))
        # The names that may be shown.
        self.assertEqual(result['files'], [['MeedyaSuite test vectors', 'Film.mkv']])

    def test_item_problems_are_listed_with_plain_messages(self):
        # The digest-mismatch vector.
        result = self.summary(VECTORS / 'hostile' / 'i01-digest-mismatch.meedyameta')
        # One problem.
        self.assertEqual([p['reason'] for p in result['itemProblems']], ['digest-mismatch'])


class LossItemText(unittest.TestCase):
    """D-256: a kept detail is still listed, and the item says where it is kept."""

    PHRASE = 'chapter picture: the picture of chapter 1 (Intro) in set 1 is left out'

    def test_the_item_says_where_the_picture_is_kept_and_keeps_its_id_and_severity(self):
        # Without the sidecar and with it.
        plain = loss_items.make_item(self.PHRASE, container='MKV')
        # With.
        kept = loss_items.make_item(self.PHRASE, container='MKV', sidecar=True)
        # The approval matches on the id, which must not change.
        self.assertEqual((plain['id'], plain['severity'], plain['kind']), (kept['id'], kept['severity'], kept['kind']))
        # The text says where.
        self.assertIn('Kept in a .meedyameta file beside the saved file, not inside it.', kept['effect'])
        # And only then.
        self.assertNotIn('.meedyameta', plain['effect'])

    def test_other_kinds_are_not_changed_by_the_sidecar_flag(self):
        # A tag that nothing keeps.
        phrase = 'file tag ENCODER'
        # Same text either way.
        self.assertEqual(loss_items.make_item(phrase, container='MP4')['effect'], loss_items.make_item(phrase, container='MP4', sidecar=True)['effect'])

    def test_the_default_setting_keeps_the_pictures_and_ask_does_not(self):
        # The worker's default.
        self.assertTrue(sidecar.keeps_chapter_pictures())
        # 'ask' never writes on its own.
        self.assertFalse(sidecar.keeps_chapter_pictures('ask'))

    def test_the_output_name_rule_sees_the_new_file(self):
        # The manifest of Clip.mkv is Clip.meedyameta.
        self.assertIn('Clip.meedyameta', output_names.derived_names('Clip.mkv', ('meedyameta',)))


if __name__ == '__main__':
    unittest.main()
