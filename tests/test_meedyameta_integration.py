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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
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


# Protects the end-to-end behaviour of the .meedyameta sidecar (a small companion file that keeps
# details a container cannot hold, such as chapter pictures in MKV) through real jobs run by the
# worker with real FFmpeg and MKVToolNix: written when something is lost or the setting says so,
# never when it says ask, never overwriting a file it cannot read, and never replacing an original
# when the sidecar cannot be written. Skipped without the tools. Failure means pictures could be lost or
# user files overwritten. A class-level setup builds the shared source clip once.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SavedFiles(unittest.TestCase):
    """A real job: an MP4 with three chapter pictures saved as MKV and as MP4."""

    # Build, once for the whole class, a scratch folder, a 6 s base clip and three coloured JPEGs.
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

    # Give each test its own numbered case folder and a picture Saver for it, so tests do not affect each other.
    def setUp(self):
        # A folder for this case.
        SavedFiles.number += 1
        # Make it.
        self.folder = self.root / f'case{self.number}'
        # Create.
        self.folder.mkdir()
        # The helper that stores pictures in chapters.
        self.saver = saving.Saver(self.folder)

    # Helper: makes an MP4 with three chapters and, when give is True, stores one chapter picture per chapter.
    # Returns the MP4 path. Side effects: writes files in the case folder.
    def source(self, give=True):
        # A flat MP4 with three chapters.
        path = fx.flat_mp4(self.folder, 'src.mp4', THREE, source=self.base)
        # With pictures on them.
        if give:
            # Edit callback that attaches a stored picture to each chapter of the first edition.
            def change(document):
                # One picture per chapter.
                for position, chapter in enumerate(document['editions'][0]['chapters']):
                    # Stored byte for byte as given.
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
            # Write them into the MP4.
            self.saver.save(path, change)
        # The path.
        return path

    # Helper: reads back the chapter pictures stored inside an MP4 and returns their bytes.
    def held(self, path):
        # The pictures an MP4 holds, as bytes.
        with open(path, 'rb') as file:
            # Read the movie index.
            _, _, movie = library.mp4_movie_index(file)
            # The pictures.
            return chapter_files.mp4_chapter_pictures(file, movie)

    # Helper: runs a real conversion job through the worker with output captured. extra keyword
    # settings (such as sidecar='ask') override job options. Returns (output path, printed text, exit status).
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

    # Scenario: MP4 with three chapter pictures converted to MKV, which cannot hold them. Failure
    # means pictures are lost, altered, mislabelled in the manifest, or the manifest leaks local paths or leaves temporary files.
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

    # Scenario: setting 'ask', then a file with no pictures to lose. Failure means a sidecar is created
    # without permission or without need.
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

    # Scenario: setting 'always' with MOV, which holds the pictures itself. Failure means the sidecar is
    # skipped, or it fails to mark the pictures as also inside the media.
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

    # Scenario: a malformed .meedyameta sits next to the source. Failure means it is modified or the
    # conversion is blocked by it.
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

    # Scenario: an unreadable file already sits at the sidecar's name. Failure means that file is
    # overwritten, or the media is not saved, or the user is not told.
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

    # Helper: makes an MKV and a fresh folder with a copy named clip.mkv to be replaced, plus the
    # chapter document pointing at a picture folder. Returns (folder, clip path, chapter document).
    def replaceable_mkv(self):
        # An MKV with the three chapters, made from the MP4 with pictures (its own sidecar is removed again).
        made, printed, status = self.run_job(self.source(), '.mkv')
        # It worked.
        self.assertEqual(status, 0, printed)
        # A fresh folder for the replace job (one per call).
        folder = self.folder / f'replace{len(list(self.folder.glob("replace*")))}'
        # Make it.
        folder.mkdir()
        # The file to be replaced, under its own name.
        clip = folder / 'clip.mkv'
        # Copy it there.
        clip.write_bytes(made.read_bytes())
        # The first job's own output and sidecar are removed so the next call can make them again.
        made.unlink()
        # And its sidecar.
        (self.folder / 'out.meedyameta').unlink()
        # The chapter document with the three pictures, as the app would send it after the person edited the chapters.
        document, _ = chapter_files.read_mp4(self.source(), str(folder / 'pictures'))
        # The folder the pictures are in.
        document['pictureFolder'] = str(folder / 'pictures')
        # The pieces.
        return folder, clip, document

    # Helper: runs a job that replaces clip in place, with the trash step faked so originals move
    # to a recorded list (self.trashed). Returns (exit status, printed text).
    def replace_job(self, clip, document):
        # A replace-in-place job for the MKV with the edited chapters.
        job = {'source': str(clip), 'destination': str(clip), 'overwrite': True, 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'chapters': document}
        # What the worker prints.
        printed = io.StringIO()
        # The originals sent to the Trash (the test machine has no Trash helper, so a stand-in moves them aside).
        self.trashed = []
        # The stand-in.
        # Fake trash: checks the revision, then renames the original aside and records it.
        def fake_trash(source, revision):
            # Checked as the real one does.
            assert worker.file_revision(source) == revision
            # Move it aside and remember it.
            target = source.parent / f'trashed-{len(self.trashed)}-{source.name}'
            # Move.
            os.replace(source, target)
            # Remember.
            self.trashed.append(target)
            # Where it went.
            return target
        # Run it as the app does.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'trash_original', side_effect=fake_trash):
            # Ends normally or with an exit status.
            try:
                # Run.
                worker.run_native_job(job, batch=True)
            # A failure.
            except SystemExit as stopped:
                # Keep it.
                status = stopped.code
            # Normal end.
            else:
                # Success.
                status = 0
        # The status and what was printed.
        return status, printed.getvalue()

    # Scenario: replace an MKV when no sidecar exists. Failure means the pictures are not kept beside
    # the new file or the original is not trashed exactly once.
    def test_replacing_with_no_manifest_in_the_way_keeps_the_pictures_beside_the_new_file(self):
        # The file and its chapters.
        folder, clip, document = self.replaceable_mkv()
        # Replace it.
        status, printed = self.replace_job(clip, document)
        # Worked, with the original sent to the Trash and the pictures kept beside the new file.
        self.assertEqual((status, len(self.trashed)), (0, 1), printed)
        # The manifest holds the three pictures.
        with reader.open_manifest(folder / 'clip.meedyameta') as manifest:
            self.assertEqual(len(manifest.entries[0]['pictures']), 3)

    # Scenario: three kinds of blocked sidecar (unreadable, newer version, 64 entries already). Failure means
    # the original is trashed or changed although its pictures could not be saved, losing them.
    def test_a_manifest_that_cannot_be_written_stops_a_replace_before_the_original_is_trashed(self):
        # Four kinds of manifest beside the file: unreadable, newer version, 64 other entries.
        # Fill the sidecar with 64 other entries, the limit.
        def many(folder):
            # Sixty-four entries for other files.
            for number in range(64):
                # One each.
                sidecar.writer.write_entry(folder, 'clip.mkv', sidecar.writer.make_identity('Other%d.mkv' % number, 'matroska', number + 1, None, '%064x' % (number + 1)), {})
        # The cases: name and how to put the manifest in place.
        # Each case: a name and a function that sets the blocking situation up in the folder.
        cases = [('unreadable', lambda folder: (folder / 'clip.meedyameta').write_bytes(b'\xef\xbb\xbfnot a manifest')),
                 ('newer-version', lambda folder: (folder / 'clip.meedyameta').write_bytes((VECTORS / 'valid' / 'v06-newer-major.meedyameta').read_bytes())),
                 ('sixty-four', many)]
        # Each in its own folder.
        # Run each case as its own sub-test.
        for name, put in cases:
            # A fresh file for each case.
            with self.subTest(name):
                # The file and its chapters.
                folder, clip, document = self.replaceable_mkv()
                # Put the manifest in place.
                put(folder)
                # Remember both files exactly.
                original, manifest_before = clip.read_bytes(), (folder / 'clip.meedyameta').read_bytes()
                # Replace.
                status, printed = self.replace_job(clip, document)
                # The job stopped, with the reason in the log.
                self.assertNotEqual(status, 0, printed)
                # Plain words.
                self.assertIn('The original was not replaced', printed)
                # The original never went to the Trash.
                self.assertEqual(self.trashed, [])
                # Nothing was moved or changed: the original is where it was, byte for byte, and so is the manifest.
                self.assertEqual((clip.read_bytes(), (folder / 'clip.meedyameta').read_bytes()), (original, manifest_before))
                # The pictures are still in the folder the app made them in.
                self.assertTrue(any((folder / 'pictures').iterdir()))


# Protects the --meedyameta-read command, which prints one safe summary line the app reads.
# Failure means the app gets wrong, multi-line or forgeable text.
class SummaryCommand(unittest.TestCase):
    """`--meedyameta-read`: a safe, one-line summary."""

    # Helper: runs the read command on path, checks it printed exactly one MEEDYAMETA_SUMMARY= line, and returns that line's JSON.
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

    # Scenario: a vector whose title contains control characters. Failure means the summary breaks across
    # lines or the counts are wrong.
    def test_a_valid_manifest_gives_counts_and_no_line_breaks_even_when_a_title_tries_to_forge_a_line(self):
        # v08 holds a title that tries to forge a worker line.
        result = self.summary(VECTORS / 'valid' / 'v08-control-characters.meedyameta')
        # Read fine.
        self.assertTrue(result['ok'])
        # One entry with counts.
        self.assertEqual(result['entries'][0]['counts']['tags'], 1)

    # Scenario: a file with a duplicate key. Failure means no reason code or no plain message that says nothing changed.
    def test_a_refused_manifest_gives_a_reason_and_a_plain_message(self):
        # The duplicate-key vector.
        result = self.summary(VECTORS / 'hostile' / 'h05-duplicate-key.meedyameta')
        # Refused.
        self.assertEqual((result['ok'], result['reason']), (False, 'duplicate-key'))
        # In plain words, ending as the spec says.
        self.assertTrue(result['message'].endswith('Nothing was changed.'))

    # Scenario: a file from a newer major version. Failure means unknown content is shown instead of only
    # the writer and file name.
    def test_a_newer_major_version_shows_only_who_wrote_it_and_for_which_file(self):
        # v06.
        result = self.summary(VECTORS / 'valid' / 'v06-newer-major.meedyameta')
        # Read-only, nothing else.
        self.assertEqual((result['ok'], result['readOnly'], result['entries']), (True, 'newer-major', []))
        # The names that may be shown.
        self.assertEqual(result['files'], [['MeedyaSuite test vectors', 'Film.mkv']])

    # Scenario: a picture whose digest does not match. Failure means the problem is not listed.
    def test_item_problems_are_listed_with_plain_messages(self):
        # The digest-mismatch vector.
        result = self.summary(VECTORS / 'hostile' / 'i01-digest-mismatch.meedyameta')
        # One problem.
        self.assertEqual([p['reason'] for p in result['itemProblems']], ['digest-mismatch'])


# Protects the wording of 'something was lost' items (D-256): a detail kept in the sidecar is
# still listed, and says where it is kept. Failure means users are told wrongly where a picture went.
class LossItemText(unittest.TestCase):
    """D-256: a kept detail is still listed, and the item says where it is kept."""

    # The loss phrase used by the first test.
    PHRASE = 'chapter picture: the picture of chapter 1 (Intro) in set 1 is left out'

    # Scenario: same loss with and without the sidecar flag. Failure means id/severity change or the
    # kept note is missing (or appears when no sidecar is used).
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

    # Scenario: a non-picture loss. Failure means the flag alters unrelated items.
    def test_other_kinds_are_not_changed_by_the_sidecar_flag(self):
        # A tag that nothing keeps.
        phrase = 'file tag ENCODER'
        # Same text either way.
        self.assertEqual(loss_items.make_item(phrase, container='MP4')['effect'], loss_items.make_item(phrase, container='MP4', sidecar=True)['effect'])

    # Scenario: default setting versus 'ask'. Failure means the default stops keeping pictures.
    def test_the_default_setting_keeps_the_pictures_and_ask_does_not(self):
        # The worker's default.
        self.assertTrue(sidecar.keeps_chapter_pictures())
        # 'ask' never writes on its own.
        self.assertFalse(sidecar.keeps_chapter_pictures('ask'))

    # Scenario: derived output names for Clip.mkv. Failure means the .meedyameta file is not counted when
    # checking for name clashes.
    def test_the_output_name_rule_sees_the_new_file(self):
        # The manifest of Clip.mkv is Clip.meedyameta.
        self.assertIn('Clip.meedyameta', output_names.derived_names('Clip.mkv', ('meedyameta',)))


# Run the tests when executed directly.
if __name__ == '__main__':
    unittest.main()
