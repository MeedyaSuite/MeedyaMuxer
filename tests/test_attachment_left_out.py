# An MKV attached file that MP4 and MOV cannot hold is a listed loss the person agrees to, not a refusal (#543, D-113).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only. Real FFmpeg and FFprobe."""
# hashlib compares the source before and after, to prove it is not changed.
import hashlib
# Path handles file locations portably.
from pathlib import Path
# sys lets us extend the import path.
import sys
# unittest is the standard test framework.
import unittest
# patch.dict temporarily changes the worker's approval table and restores it afterwards.
from unittest.mock import patch

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The loss list and its items.
import loss_items
# The worker module under test.
import remux_helper as worker
# Shared base class that makes generated media files in a scratch folder.
import test_container_faults as base

# Skip when FFmpeg is missing.
NEEDED = unittest.skipUnless(base.FFMPEG, 'FFmpeg is needed')


# Protects the rule that an attached file MP4 and MOV have no place for is named as a loss, agreed to first, left out of the new
# file and not flagged by the check after the copy. A failure means the file is refused again, dropped silently, or the check
# stops an agreed job.
@NEEDED
class AttachmentLeftOut(base.GeneratedFileTests):
    # Builds an MKV with a sound track, a video track and one attached file.
    def mkv(self, text=b'<kodi>note</kodi>', mime='text/xml', name='kodi-metadata'):
        # The attached file's bytes.
        path = self.folder / 'attached.bin'
        path.write_bytes(text)
        # Attach it with its type and name.
        return self.make('source.mkv', *base.VIDEO, *base.SOUND, '-c:a', 'aac', '-attach', str(path),
                         '-metadata:s:t:0', f'mimetype={mime}', '-metadata:s:t:0', f'filename={name}')

    # Runs the remux with a given set of agreed ids (empty means nobody has agreed anything).
    def remux(self, source, extension, agreed=()):
        # Output path.
        output = self.folder / f'out{extension}'
        # No leftover.
        output.unlink(missing_ok=True)
        # The approval record, shown to the person, with exactly the agreed ids.
        with patch.dict(worker.detail_approval, {'accepted': set(agreed), 'confirm': None, 'predicted': None,
                                                 'shown': True, 'named': False}):
            # Run the remux.
            worker.remux(source, output, lambda _: None)
        # The output path.
        return output

    # Scenario: the file is no longer refused; the loss is listed with its name, type and size, and is not cosmetic.
    def test_the_attached_file_is_a_listed_loss_not_a_refusal(self):
        # A source with an XML attached file.
        source = self.mkv()
        # MP4 and MOV no longer refuse it.
        for extension in ('.mp4', '.mov'):
            # Does not raise.
            worker.check_mux_compatibility(worker.probe(source), extension)
        # The item is listed for MP4 and MOV but not MKV.
        fields = worker.loss_fields(source, {'MP4': {}, 'MOV': {}, 'MKV': {}})
        # One item for each of MP4 and MOV.
        self.assertEqual([len(fields['lossItems'].get(name, [])) for name in ('MP4', 'MOV', 'MKV')], [1, 1, 0])
        # Its wording and rating.
        item = fields['lossItems']['MP4'][0]
        self.assertEqual((item['kind'], item['severity']), ('attachment-left-out', 'playback'))
        self.assertIn('kodi-metadata', item['detail'])
        self.assertIn('text/xml', item['value'])
        self.assertIn('17 bytes', item['value'])
        self.assertIn('no place for attached files', item['effect'])
        self.assertIn('Your original is not changed', item['effect'])

    # Scenario: not agreed, the job stops and writes nothing; agreed, it writes a file with no attachment and the source is untouched.
    def test_agreed_attachment_is_dropped_and_the_check_after_the_copy_passes(self):
        # A source with an XML attached file.
        source = self.mkv()
        # Its fingerprint before.
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        # Predict what the person is shown.
        phrases = worker.predicted_inventory_loss(source, {'MP4': None, 'MOV': None})
        # Each container names the file.
        for extension in ('.mp4', '.mov'):
            # Report which one failed.
            with self.subTest(extension=extension):
                # Nothing agreed: the job stops with the item named.
                with self.assertRaises(worker.UnagreedLosses) as caught:
                    self.remux(source, extension)
                self.assertIn('attached file not kept: kodi-metadata (text/xml, 17 bytes)', str(caught.exception))
                self.assertFalse((self.folder / f'out{extension}').exists())
                # Agreed: it succeeds.
                output = self.remux(source, extension, [loss_items.predicted_name(p) for p in phrases[extension[1:].upper()]])
                # No attachment in the new file, and the picture and sound are there.
                kinds = [stream['codec_type'] for stream in worker.probe(output)['streams']]
                self.assertNotIn('attachment', kinds)
                self.assertEqual(sorted(kinds), ['audio', 'video'])
        # The source is exactly as it was.
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
        self.assertEqual(sum(1 for s in worker.probe(source)['streams'] if s['codec_type'] == 'attachment'), 1)

    # Scenario: agreeing to some other detail does not cover the attached file.
    def test_an_approval_of_other_details_does_not_cover_the_attached_file(self):
        # A source with an XML attached file.
        source = self.mkv()
        # Another id is approved, which must not help.
        with self.assertRaises(worker.UnagreedLosses):
            self.remux(source, '.mp4', ['audio track 2: title'])

    # Scenario: a list whose file differs from what was agreed stops the job (the file is named differently at run time).
    def test_a_changed_attachment_list_stops_the_job(self):
        # Agree to the first file's item.
        first = self.mkv()
        agreed = [loss_items.predicted_name(p) for p in worker.predicted_inventory_loss(first, {'MP4': None})['MP4']]
        # A different file with another attached name.
        second = self.mkv(name='other-notes')
        # The agreement for the first does not cover the second.
        with self.assertRaises(worker.UnagreedLosses):
            self.remux(second, '.mp4', agreed)

    # Scenario: a plain-text attachment with a name that holds round brackets still gives one clean item.
    def test_a_name_with_brackets_gives_one_item_that_matches_its_id(self):
        # Attached file whose name has brackets.
        source = self.mkv(text=b'hello', mime='text/plain', name='notes (final).txt')
        # Predict.
        phrases = worker.predicted_inventory_loss(source, {'MP4': None})['MP4']
        # The agreement is exactly the phrase without its last bracket.
        output = self.remux(source, '.mp4', [loss_items.predicted_name(p) for p in phrases])
        # The attachment is gone.
        self.assertNotIn('attachment', [s['codec_type'] for s in worker.probe(output)['streams']])

    # Scenario: a convertible picture (WebP) keeps today's behaviour: no attached-file item. MKV never has the item.
    def test_a_convertible_picture_is_not_an_attached_file_loss(self):
        # An attachment with a picture type MP4 converts.
        source = self.mkv(text=b'RIFF....WEBPVP8 ', mime='image/webp', name='cover.webp')
        # The worker does not call it a lost attached file.
        self.assertEqual(worker.attachment_losses(worker.probe(source), '.mp4'), [])
        # MKV never has the item either.
        self.assertEqual(worker.attachment_losses(worker.probe(self.mkv()), '.mkv'), [])

    # Scenario (#546 item 3): two attachments with one file name get different loss ids (the second gets a counter), so each is one row.
    def test_two_attachments_with_one_name_have_different_ids(self):
        # Two plain attachments, both named font.ttf.
        movie = {'format': {'format_name': 'matroska'}, 'streams': [
            {'index': 0, 'codec_type': 'attachment', 'codec_name': 'none', 'tags': {'filename': 'font.ttf', 'mimetype': 'font/ttf'}},
            {'index': 1, 'codec_type': 'attachment', 'codec_name': 'none', 'tags': {'filename': 'font.ttf', 'mimetype': 'font/ttf'}}]}
        found = worker.attachment_losses(movie, '.mp4')
        # The id is the phrase without its last bracket.
        ids = [item.rsplit(' (', 1)[0] for item in found]
        # Two items and two different ids.
        self.assertEqual(len(set(ids)), 2, found)
        # The first keeps its plain name.
        self.assertEqual(ids[0], 'attached file not kept: font.ttf')

    # Scenario: other refusals stay: a bitmap subtitle without sidecars still blocks MP4.
    def test_other_blockers_still_refuse(self):
        # A movie with a PGS subtitle and no sidecars.
        movie = {'format': {'format_name': 'matroska'}, 'streams': [
            {'index': 0, 'codec_type': 'subtitle', 'codec_name': 'hdmv_pgs_subtitle'},
            {'index': 1, 'codec_type': 'attachment', 'codec_name': 'none', 'tags': {'filename': 'a.xml'}}]}
        # The refusal names the subtitle track only, not the attached file.
        with self.assertRaisesRegex(RuntimeError, r'cannot be kept in MP4: 1 \(hdmv_pgs_subtitle\)\. Use MKV') as caught:
            worker.check_mux_compatibility(movie, '.mp4')
        self.assertNotIn('a.xml', str(caught.exception))


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
