# MKV attached files go into the .meedyameta file when the output is MP4, M4V or MOV (#552, D-371, D-256, D-250).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only; real FFmpeg and MKVToolNix, through the real job runner and the sidecar's own prepare and finish."""
# hashlib checks the stored bytes against their keys.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
import hashlib
# io captures what the worker prints.
import io
# Path builds paths.
from pathlib import Path
# shutil finds the tools.
import shutil
# sys.path lets the test import the worker modules.
import sys
# unittest is the framework.
import unittest
# patch silences the worker's output and its dependency check.
from unittest.mock import patch

# The worker modules and the test helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import loss_items
import meedyameta as reader
import meedyameta_sidecar as sidecar
import remux_helper as worker
import test_container_faults as base

# The tests need FFmpeg and MKVToolNix (bundled or on the path).
NEEDED = unittest.skipUnless(base.FFMPEG and worker.mkv_tool_path('mkvextract') and worker.mkv_tool_path('mkvmerge'),
                             'FFmpeg and MKVToolNix are needed')

# A small Kodi style note.
NOTE = b'<?xml version="1.0"?><movie><title>Generated</title></movie>'
# The start of a TrueType font (the sniffed signature), padded so the file is not tiny.
FONT = b'\x00\x01\x00\x00' + bytes(range(256)) * 4
# Some bytes that are not text and not a known type.
BLOB = b'\xff\xfe\x00\x01binary-attachment\x80\x81' * 8


# Protects the rule that an MKV's attached files, which MP4, M4V and MOV cannot hold, are written into the .meedyameta entry (roles,
# names, bytes, digests, sizes, losses), left out of it when over a limit or when the setting says no, never duplicated on a second
# run, and not copied for an MKV output. A failure means an attached file is lost without a copy, or the entry is wrong or unsafe.
@NEEDED
class AttachedFilesInTheSidecar(base.GeneratedFileTests):
    # Builds an MKV with a picture, a sound track and the given attached files: [(bytes, mime, name)].
    def mkv(self, files, name='source.mkv'):
        # The arguments that attach each file and name it.
        arguments = []
        # Each file.
        for number, (data, mime, filename) in enumerate(files):
            # Its bytes on disk.
            path = self.folder / f'attached-{number}.bin'
            path.write_bytes(data)
            # Attach it and give it its type and name.
            arguments += ['-attach', str(path), f'-metadata:s:t:{number}', f'mimetype={mime}', f'-metadata:s:t:{number}', f'filename={filename}']
        # The source.
        return self.make(name, *base.VIDEO, *base.SOUND, '-c:a', 'aac', *arguments)

    # Runs a real job: agrees to every predicted loss and returns (output, printed text, exit status). `more` overrides job fields.
    def run_job(self, source, extension, **more):
        # Where the output goes.
        destination = self.folder / f'out{extension}'
        # The ids the person agrees to, taken from the prediction the app would show.
        phrases = worker.predicted_inventory_loss(source, {extension[1:].upper(): None}).get(extension[1:].upper(), [])
        # A minimal job.
        job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': False,
               'titles': [], 'accept_metadata_loss': [loss_items.predicted_name(p) for p in phrases], **more}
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

    # Reads the single entry of out's manifest strictly and returns (entry, {name: bytes}) with the bytes decoded and checked.
    def read_back(self, media_name='out.mp4'):
        # The manifest beside the media file.
        path = self.folder / reader.manifest_name(media_name)
        # Open it strictly.
        with reader.open_manifest(path) as manifest:
            # Every item passes the reader's checks (schema, digest, sizes, type).
            self.assertEqual(manifest.item_report(), [])
            # The entry.
            entry = next(e for e in manifest.entries if e['media']['fileName'] == media_name)
            # Each attachment's bytes, checked against its key and its stated size.
            held = {}
            # Walk them.
            for item in entry.get('attachments', []):
                # Decoded by the reader (it checks digest, size and type).
                data = manifest.read_asset(item['asset'])
                # The key is the SHA-256 of the bytes.
                self.assertEqual(item['asset'], 'sha256:' + hashlib.sha256(data).hexdigest())
                # The stored size equals the decoded length.
                self.assertEqual(manifest.doc['assets'][item['asset']]['bytes'], len(data))
                # By name.
                held[item['name']] = data
            # The entry and the bytes.
            return entry, held

    # Scenario: MKV with a note, a font, a binary file and a copy of the note under another name, saved as MP4 and as MOV.
    def test_attached_files_are_kept_in_the_entry_for_mp4_and_mov(self):
        # The source.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata'), (FONT, 'application/x-truetype-font', 'Face.ttf'),
                           (BLOB, 'application/octet-stream', 'data.bin'), (NOTE, 'text/xml', 'copy-of-note.xml')])
        # Each output without an attached-file place.
        for extension in ('.mp4', '.mov'):
            # Report which one failed.
            with self.subTest(extension=extension):
                # Clean slate.
                for stale in self.folder.glob('out.*'):
                    stale.unlink()
                # The job works.
                out, printed, status = self.run_job(source, extension)
                self.assertEqual(status, 0, printed)
                # The plain sentence says where they are.
                self.assertIn('4 attached file(s) that', printed)
                # The media file itself holds none.
                self.assertNotIn('attachment', [s['codec_type'] for s in worker.probe(out)['streams']])
                # The entry.
                entry, held = self.read_back(out.name)
                # Every name and its exact bytes.
                self.assertEqual(held, {'kodi-metadata': NOTE, 'Face.ttf': FONT, 'data.bin': BLOB, 'copy-of-note.xml': NOTE})
                # Roles and kinds.
                roles = {a['name']: (a['role'], a.get('kind')) for a in entry['attachments']}
                self.assertEqual(roles, {'kodi-metadata': ('nfo', 'nfo-xml'), 'Face.ttf': ('font', None), 'data.bin': ('other', None),
                                         'copy-of-note.xml': ('nfo', 'nfo-xml')})
                # Origin and that the media file lacks them.
                self.assertTrue(all(a['origin'] == 'source' and a['inMedia'] is False for a in entry['attachments']))
                # Identical bytes under two names are one asset.
                with reader.open_manifest(self.folder / reader.manifest_name(out.name)) as manifest:
                    # Three assets for four records.
                    self.assertEqual(len({a['asset'] for a in entry['attachments']}), 3)
                    # And the file stores three.
                    self.assertEqual(len(manifest.doc['assets']), 3)
                # The entry records what the media file lacks, so no app drops it (D-256).
                self.assertEqual(sorted(l['detail'] for l in entry['losses']),
                                 sorted(f'Attached file "{n}"' for n in held))
                self.assertTrue(all(l['kind'] == 'attachment-left-out' for l in entry['losses']))
                # Nothing is listed as omitted, and no folder or user name is in the file.
                self.assertNotIn('omitted', entry)
                text = (self.folder / reader.manifest_name(out.name)).read_text(encoding='utf-8')
                self.assertNotIn(str(self.folder), text)
                # The source is untouched: it still has all four.
                self.assertEqual(sum(1 for s in worker.probe(source)['streams'] if s['codec_type'] == 'attachment'), 4)

    # Scenario: the same job twice must leave one entry and the same attachments, and another file's entry must stay exactly as it was.
    def test_a_second_run_does_not_duplicate_and_other_entries_stay(self):
        # The source.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata'), (NOTE, 'text/xml', 'kodi-metadata')])
        # First run.
        out, printed, status = self.run_job(source, '.mp4')
        self.assertEqual(status, 0, printed)
        # Another media file's entry in the same manifest (same base name, other ending).
        sidecar.writer.write_entry(self.folder, 'out.mkv', sidecar.writer.make_identity('out.mkv', 'matroska', 99, None, '%064x' % 7),
                                   {'tags': [{'scope': {'kind': 'file'}, 'name': 'TITLE', 'values': [{'text': 'Other'}], 'inMedia': True}]})
        # Remember that entry.
        with reader.open_manifest(self.folder / 'out.meedyameta') as manifest:
            # The other entry as it is now.
            before = next(e for e in manifest.entries if e['media']['fileName'] == 'out.mkv')
        # The output is replaced by a second run.
        out.unlink()
        out, printed, status = self.run_job(source, '.mp4')
        self.assertEqual(status, 0, printed)
        # One entry for the MP4 and the other one unchanged.
        with reader.open_manifest(self.folder / 'out.meedyameta') as manifest:
            # Two entries in all.
            self.assertEqual(sorted(e['media']['fileName'] for e in manifest.entries), ['out.mkv', 'out.mp4'])
            # The MP4's entry has the one attachment once (same name, role and bytes).
            mp4 = next(e for e in manifest.entries if e['media']['fileName'] == 'out.mp4')
            self.assertEqual(len(mp4['attachments']), 1)
            # The other entry is exactly as it was.
            self.assertEqual(next(e for e in manifest.entries if e['media']['fileName'] == 'out.mkv'), before)

    # Scenario: an MKV output holds the attached files itself, so the entry has none and no text says they are kept beside it.
    def test_mkv_output_keeps_attachments_inside_and_the_entry_has_none(self):
        # The source.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata')])
        # Always write an entry.
        out, printed, status = self.run_job(source, '.mkv', sidecar='always')
        self.assertEqual(status, 0, printed)
        # The MKV keeps it.
        self.assertEqual(sum(1 for s in worker.probe(out)['streams'] if s['codec_type'] == 'attachment'), 1)
        # The entry has no attachments and no attachment loss.
        entry, _ = self.read_back('out.mkv')
        self.assertNotIn('attachments', entry)
        self.assertEqual([l for l in entry.get('losses', []) if l['kind'] == 'attachment-left-out'], [])
        # And the loss list has no attached-file item for MKV.
        self.assertEqual(worker.loss_fields(source, {'MKV': {}})['lossItems'].get('MKV', []), [])

    # Scenario: the setting says 'ask' (never automatically): no file, and the loss text is the one that says only the original keeps it.
    def test_setting_off_writes_nothing_and_the_text_says_not_kept(self):
        # The source.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata')])
        # Setting off.
        out, printed, status = self.run_job(source, '.mp4', sidecar='ask')
        self.assertEqual(status, 0, printed)
        # No manifest.
        self.assertFalse((self.folder / 'out.meedyameta').exists())
        # The item without the sidecar reads as before.
        item = worker.loss_fields(source, {'MP4': {}}, sidecar=False)['lossItems']['MP4'][0]
        self.assertIn('only the original keeps it', item['effect'])
        self.assertNotIn('.meedyameta', item['effect'])
        # With the sidecar on it says where it is kept, and it is still listed and rated 'playback'.
        item = worker.loss_fields(source, {'MP4': {}}, sidecar=True)['lossItems']['MP4'][0]
        self.assertIn('Kept in the .meedyameta file beside the saved file, not inside it.', item['effect'])
        self.assertEqual((item['kind'], item['severity']), ('attachment-left-out', 'playback'))
        # The agreed id is the same either way.
        self.assertEqual(item['id'], 'attached file not kept: kodi-metadata')

    # Scenario: a file over its size limit goes to `omitted`, is not in the attachments or the losses, and the others are kept.
    def test_an_attachment_over_its_limit_is_omitted_and_not_kept(self):
        # A 100,000 byte text file and a small one.
        big = b'x' * 100_000
        source = self.mkv([(big, 'text/plain', 'big.txt'), (NOTE, 'text/xml', 'kodi-metadata')])
        # The output without a sidecar.
        out, printed, status = self.run_job(source, '.mp4', sidecar='ask')
        self.assertEqual(status, 0, printed)
        # Prepare as the job does, then finish with the lowest 'other' limit a setting allows (64 KiB).
        plan = sidecar.prepare(source, '.mp4', None, 'always', worker.chapter_tools())
        self.addCleanup(plan.close)
        # Write.
        sentence = plan.finish(out, worker.probe, worker.chapter_tools(), limits=reader.clamp_limits({'other': 65536}))
        # The sentence names both outcomes.
        self.assertIn('1 attached file(s) that', sentence)
        self.assertIn('1 attached file(s) were not kept', sentence)
        # The entry.
        entry, held = self.read_back('out.mp4')
        # Only the small one is kept.
        self.assertEqual(held, {'kodi-metadata': NOTE})
        # The big one is listed as omitted, with its size, and has no loss.
        self.assertEqual([(o['reason'], o['bytes']) for o in entry['omitted'] if o['role'] != 'tag'], [('item-too-large', 100_000)])
        self.assertEqual([l['detail'] for l in entry['losses']], ['Attached file "kodi-metadata"'])
        # The prediction also reads 'not kept' for an item over the default limit.
        phrase = 'attached file not kept: huge.bin (application/octet-stream, 70,000,000 bytes)'
        self.assertIn('only the original keeps it', loss_items.make_item(phrase, sidecar=True)['effect'])
        self.assertIn('Kept in the .meedyameta file', loss_items.make_item(phrase.replace('70,000,000', '60,000,000'), sidecar=True)['effect'])

    # Scenario (#558 item 1): there is not enough free space to pull the attached files out. Nothing is extracted, each file is named as
    # not read, and the original is untouched. A failure means a full disk is filled further or the files vanish from the report unseen.
    def test_attachments_are_not_pulled_out_without_free_space(self):
        # An MKV with two attached files.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata'), (BLOB, 'application/octet-stream', 'blob.bin')])
        # A scratch folder for the extraction.
        folder = self.folder / 'pulled'
        # Make it.
        folder.mkdir()
        # The disk reports almost nothing free.
        with patch.object(sidecar.shutil, 'disk_usage', return_value=type('Usage', (), {'free': 1000})()):
            # Read them.
            items, skipped = sidecar.read_attachments(source, worker.chapter_tools(), str(folder))
        # Nothing was extracted.
        self.assertEqual(items, [])
        # Nothing was written into the folder.
        self.assertEqual(list(folder.iterdir()), [])
        # Both are named as not read, with the reason in plain words.
        self.assertEqual(len(skipped), 2)
        self.assertTrue(all('not enough free space' in item['detail'] for item in skipped), skipped)

    # Scenario (#558 item 1): more attached files than the limit. Only the first ones are pulled out, the rest are named. A failure means an MKV with a
    # huge number of attachments is pulled out whole.
    def test_only_the_first_attachments_are_pulled_out_when_there_are_too_many(self):
        # An MKV with three attached files.
        source = self.mkv([(NOTE, 'text/xml', 'one'), (BLOB, 'application/octet-stream', 'two.bin'), (FONT, 'font/ttf', 'three.ttf')])
        # A scratch folder.
        folder = self.folder / 'pulled'
        # Make it.
        folder.mkdir()
        # The limit is lowered to two for this test.
        with patch.object(sidecar, 'MAX_EXTRACTED_ATTACHMENTS', 2):
            # Read them.
            items, skipped = sidecar.read_attachments(source, worker.chapter_tools(), str(folder))
        # Two were pulled out.
        self.assertEqual(len(items), 2)
        # One is named as not read, because of the count.
        self.assertEqual([item['reason'] for item in skipped], ['file-limit'])
        self.assertIn('more than 2 attached files', skipped[0]['detail'])

    # Scenario: awkward stored names become bare names the format accepts.
    def test_names_are_made_bare(self):
        # Table of stored name and what is written.
        for given, expected in (('a/b/c.xml', 'c.xml'), ('..\\..\\evil.xml', 'evil.xml'), ('..', 'fallback'), ('', 'fallback'),
                                ('~tilde.nfo', '_~tilde.nfo'), ('C:x.txt', '_C:x.txt'), ('line\nbreak.txt', 'linebreak.txt'),
                                ('x' * 400, 'x' * 255)):
            # Report which one failed.
            with self.subTest(given=given):
                # The cleaned name.
                self.assertEqual(sidecar.bare_name(given, 'fallback'), expected)

    # Scenario: a preflight protects the original when the entry cannot be written, so a replace never leaves attachments nowhere.
    def test_preflight_covers_attachments(self):
        # The source.
        source = self.mkv([(NOTE, 'text/xml', 'kodi-metadata')])
        # A plan with an attached file.
        plan = sidecar.prepare(source, '.mp4', None, 'needed', worker.chapter_tools())
        self.addCleanup(plan.close)
        # 'needed' makes a plan because the output cannot hold the file.
        self.assertIsNotNone(plan)
        # An unreadable manifest at the output's name blocks the replace with a sentence.
        (self.folder / 'out.meedyameta').write_bytes(b'\xef\xbb\xbfnot a manifest')
        staged = self.folder / 'staged.mp4'
        staged.write_bytes(b'x' * 100)
        # The answer is a sentence (None would mean 'go ahead').
        self.assertIsInstance(plan.preflight(staged, self.folder / 'out.mp4', lambda _: {'format': {'duration': '1.0'}}), str)
        # An MKV output of the same source needs no plan under 'needed'.
        self.assertIsNone(sidecar.prepare(source, '.mkv', None, 'needed', worker.chapter_tools()))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
