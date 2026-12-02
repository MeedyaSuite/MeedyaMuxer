# Check the inventory check for remux and plain copy (run plan P24: #96 F22, #70, #3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Plain unit tests of `src/inventory.py`, then real FFmpeg and MKVToolNix on small generated files in a temporary
folder: a remux that would lose a container-only chroma location, a plain copy that would lose the SEI messages of
the video, and a file with two programmes. Each case that must be refused is also shown to pass with the loss
agreed. Nothing is played."""
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import inventory
import remux_helper as worker

FFMPEG = worker.shutil.which('ffmpeg')
READY = bool(FFMPEG and worker.shutil.which('ffprobe') and worker.shutil.which('mkvmerge')
             and worker.shutil.which('mkvpropedit'))


def run(*arguments):
    return subprocess.run([str(a) for a in arguments], check=True, capture_output=True).stdout


def encoders(*names):
    listing = run(FFMPEG, '-hide_banner', '-encoders').decode() if FFMPEG else ''
    return all(f' {name} ' in listing for name in names)


class InventoryRules(unittest.TestCase):
    def test_field_order_compares_families_not_letters(self):
        self.assertIsNone(inventory.field_order_loss({'field_order': 'tb'}, {'field_order': 'tt'}))
        self.assertIsNone(inventory.field_order_loss({'field_order': 'progressive'}, {'field_order': 'unknown'}))
        self.assertIsNone(inventory.field_order_loss({'field_order': 'unknown'}, {'field_order': 'progressive'}))
        self.assertIn('top first', inventory.field_order_loss({'field_order': 'tt'}, {'field_order': 'progressive'}))
        self.assertIn('bottom first', inventory.field_order_loss({'field_order': 'bb'}, {'field_order': 'tt'}))
        self.assertIn('unknown', inventory.field_order_loss({'field_order': 'tt'}, {}))

    def test_chroma_location_only_counts_when_the_source_gave_one(self):
        self.assertIsNone(inventory.chroma_location_loss({}, {'chroma_location': 'left'}))
        self.assertIsNone(inventory.chroma_location_loss({'chroma_location': 'unspecified'}, {}))
        self.assertIn('topleft became left', inventory.chroma_location_loss({'chroma_location': 'topleft'},
                                                                           {'chroma_location': 'left'}))

    def test_a_start_delay_within_a_millisecond_is_the_same(self):
        sound = {'sample_rate': '44100', 'initial_padding': 256}
        self.assertIsNone(inventory.delay_loss(sound, dict(sound, initial_padding=265)))
        self.assertIsNone(inventory.delay_loss({'sample_rate': '44100'}, {'initial_padding': 5}))
        self.assertIn('1024 samples became 0', inventory.delay_loss(dict(sound, initial_padding=1024), {}))
        self.assertIn('became 2112', inventory.delay_loss(dict(sound, initial_padding=1024),
                                                         {'initial_padding': 2112}))

    def test_names_ignore_an_unset_language_and_accept_a_handler_name_for_a_title(self):
        tags = lambda item: item.get('tags', {})
        self.assertEqual(inventory.name_losses({'tags': {'language': 'und'}}, {'tags': {}}, tags), [])
        self.assertEqual(inventory.name_losses({'tags': {'title': 'Commentary'}},
                                               {'tags': {'handler_name': 'Commentary'}}, tags), [])
        self.assertEqual(inventory.name_losses({'tags': {'language': 'fra', 'title': 'Doublage'}}, {'tags': {}}, tags),
                         ['language (fra)', 'title (Doublage)'])

    def test_several_programmes_are_named_but_one_is_not(self):
        self.assertEqual(inventory.file_losses({'format': {'nb_programs': 1}}, {}), [])
        self.assertEqual(inventory.file_losses({'format': {'nb_programs': 2}}, {}),
                         ['2 programmes, which are mixed into one file'])

    def test_units_report_lost_messages_and_lost_sets_but_not_extra_sets(self):
        empty = 'MD5=d41d8cd98f00b204e9800998ecf8427e'
        self.assertEqual(inventory.unit_losses((empty, {'a'}), (empty, {'a', 'b'})), [])
        self.assertEqual(len(inventory.unit_losses(('MD5=1', {'a'}), (empty, {'a'}))), 1)
        self.assertEqual(inventory.unit_losses(('MD5=1', {'a', 'b'}), ('MD5=1', {'a'})),
                         ['1 parameter set(s) inside the video'])
        # A source with no messages has none to lose.
        self.assertEqual(inventory.unit_losses((empty, set()), ('MD5=2', set())), [])

    def test_units_are_split_at_start_codes(self):
        data = b'\x00\x00\x00\x01\x67abc\x00\x00\x01\x68de'
        self.assertEqual(inventory.split_units(data), [b'\x67abc', b'\x68de'])


@unittest.skipUnless(READY and encoders('libx264', 'ac3'), 'FFmpeg with x264 and AC-3, and MKVToolNix, are needed')
class InventoryOnFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
                '-f', 'lavfi', '-i', 'sine=d=2']
        # An H.264 stream with its own SEI message (x264 writes one), as a transport stream and as an MKV.
        cls.ts = cls.folder / 'sei.ts'
        run(*base, '-vf', 'setfield=tff,format=yuv420p', '-c:v', 'libx264', '-flags', '+ildct+ilme',
            '-x264opts', 'tff=1', '-c:a', 'ac3', '-f', 'mpegts', cls.ts)
        cls.mkv = cls.folder / 'rich.mkv'
        run(*base, '-vf', 'setfield=tff,format=yuv420p', '-c:v', 'libx264', '-flags', '+ildct+ilme',
            '-x264opts', 'tff=1', '-c:a', 'ac3', '-metadata:s:a:0', 'language=eng', '-fflags', '+bitexact', cls.mkv)
        # A container-only chroma location (top left): the stream itself says nothing about it.
        plain = cls.folder / 'plain.mp4'
        run(*base, '-vf', 'format=yuv420p', '-c:v', 'libx264', '-c:a', 'aac', plain)
        cls.sited = cls.folder / 'sited.mkv'
        run('mkvmerge', '-o', cls.sited, plain)
        run('mkvpropedit', cls.sited, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
            '--set', 'chroma-siting-vertical=1')
        cls.multi = cls.folder / 'multi.ts'
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
            '-f', 'lavfi', '-i', 'sine=d=2', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2', '-f', 'lavfi',
            '-i', 'sine=f=660:d=2', '-map', '0:v', '-map', '1:a', '-map', '2:v', '-map', '3:a', '-c:v', 'libx264',
            '-c:a', 'ac3', '-program', 'title=One:st=0:st=1', '-program', 'title=Two:st=2:st=3', '-f', 'mpegts',
            cls.multi)

    def setUp(self):
        worker.detail_approval.update(accepted=set(), confirm=None)

    def remux(self, source, extension, accepted=()):
        output = self.folder / f'out-{source.stem}-{len(list(self.folder.iterdir()))}.{extension}'
        worker.detail_approval.update(accepted=set(accepted), confirm=None)
        worker.remux(source, output, lambda _: None)
        return output

    def copy(self, source, extension, accepted=()):
        output = self.folder / f'copy-{source.stem}-{len(list(self.folder.iterdir()))}.{extension}'
        worker.detail_approval.update(accepted=set(accepted), confirm=None)
        worker.copy_plain(source, output, lambda _: None)
        return output

    def test_a_container_only_chroma_location_is_named_in_mp4_and_mov_but_not_in_mkv(self):
        self.remux(self.sited, 'mkv')
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                with self.assertRaisesRegex(RuntimeError, r'video track 1: chroma location \(topleft became left\)'):
                    self.remux(self.sited, extension)
                self.remux(self.sited, extension, accepted=['video track 1: chroma location (topleft became left)'])

    def test_a_richly_marked_file_remuxes_to_every_output_without_a_false_notice(self):
        # Interlaced, tagged, with AC-3: its field order is read as tt and tb in different containers, and its
        # AC-3 start delay as 256 and 265 samples (0.2 ms), none of which is a loss.
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                self.assertTrue(self.remux(self.mkv, extension).exists())

    def test_a_plain_copy_of_h264_keeps_its_messages_and_sets_to_every_output(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.copy(self.ts, extension)
                source = worker.video_units(self.ts, {'index': 0, 'codec_name': 'h264'})
                written = worker.video_units(output, {'index': 0, 'codec_name': 'h264'})
                self.assertNotEqual(source[0], 'MD5=d41d8cd98f00b204e9800998ecf8427e')
                self.assertEqual(inventory.unit_losses(source, written), [])

    def test_a_plain_copy_that_drops_the_sei_messages_is_refused_even_if_agreed(self):
        # The copy's own check hashes video without SEI and setup data, so it passed this (F22).
        original = worker.plain_copy.command

        def without_messages(*arguments):
            command = original(*arguments)
            at = command.index('-f')
            return command[:at] + ['-bsf:v', 'filter_units=remove_types=6'] + command[at:]

        with patch.object(worker.plain_copy, 'command', without_messages):
            with self.assertRaisesRegex(RuntimeError, r'video track 1: the SEI messages inside the video'):
                self.copy(self.ts, 'mp4')
            # D-113: a loss of the video's own messages is never approved, by its full phrase or by its id (#220 S1).
            for accepted in ('video track 1: the SEI messages inside the video (such as captions, HDR details and markers)',
                             'video track 1: the SEI messages inside the video'):
                with self.assertRaisesRegex(RuntimeError, r'video track 1: the SEI messages inside the video'):
                    self.copy(self.ts, 'mp4', accepted=[accepted])

    def test_a_plain_copy_of_two_programmes_saves_each_one_on_its_own(self):
        # P31: the programmes are no longer mixed into one file, so there is no loss to name.
        output = self.copy(self.multi, 'mkv')
        self.assertTrue(output.exists())
        self.assertEqual(len(list(output.parent.glob(f'{output.stem} - *.mkv'))), 1)

    def join(self, sources, extension, approve):
        output = self.folder / f'joined-{len(list(self.folder.iterdir()))}.{extension}'
        job = {'sources': [str(source) for source in sources], 'destination': str(output),
               'acceptDetailLoss': approve}
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                return None, str(failed.call_args)
        return output, ''

    def test_a_join_names_what_the_first_clip_held_and_the_output_does_not(self):
        second = self.folder / 'sited2.mkv'
        second.write_bytes(self.sited.read_bytes())
        output, reason = self.join([self.sited, second], 'mkv', False)
        self.assertTrue(output and output.exists(), reason)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output, reason = self.join([self.sited, second], extension, False)
                self.assertIsNone(output)
                self.assertIn('chroma location (topleft became left)', reason)
                output, reason = self.join([self.sited, second], extension, True)
                self.assertTrue(output and output.exists(), reason)

    def test_an_approval_covers_only_the_predicted_losses_so_a_surprise_stops_the_join(self):
        # #195 item 9: approving the chroma location the first clip was predicted to lose must not approve a loss
        # that was not predicted.
        second = self.folder / 'sited3.mkv'
        second.write_bytes(self.sited.read_bytes())
        real = worker.join_inventory_check
        surprise = 'video track 1: the colour primaries (bt709 became unknown)'
        with patch.object(worker, 'join_inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            output, reason = self.join([self.sited, second], 'mp4', True)
        self.assertIsNone(output)
        self.assertIn('colour primaries', reason)
        self.assertIn('not among the details you agreed to leave out', reason)
        self.assertNotIn('chroma location', reason.split('colour primaries')[0].split('not keep:')[-1])

    def test_the_prediction_is_matched_without_its_bracket_and_never_approves_other_names(self):
        worker.detail_approval.update(accepted=set(), confirm=None, predicted={'video track 1: chroma location'})
        try:
            worker.agree_to_losses(['video track 1: chroma location (topleft became left)'], lambda line: None,
                                   'advice', inventory=True)
            with self.assertRaisesRegex(RuntimeError, 'audio track 2: title'):
                worker.agree_to_losses(['audio track 2: title (x)'], lambda line: None, 'advice', inventory=True)
        finally:
            worker.detail_approval['predicted'] = None

    def test_a_join_of_ordinary_clips_gives_no_false_notice(self):
        second = self.folder / 'rich2.mkv'
        second.write_bytes(self.mkv.read_bytes())
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                output, reason = self.join([self.mkv, second], extension, False)
                self.assertTrue(output and output.exists(), reason)

    def test_audio_outputs_are_checked_too(self):
        # AAC to M4A and MP3 to MP3 are copies of the same sound: the start delay that FFmpeg reads as 1105 samples
        # for MP3 is the decoder's own constant, and is not reported as lost.
        for codec, extension, encoder in (('aac', 'm4a', 'aac'), ('mp3', 'mp3', 'libmp3lame')):
            if not encoders(encoder):
                continue
            with self.subTest(codec=codec):
                source = self.folder / f'sound-{codec}.mkv'
                run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=2', '-c:a', encoder, source)
                output = self.folder / f'sound-{codec}.{extension}'
                worker.detail_approval.update(accepted=set(), confirm=None)
                worker.export_audio(source, output, lambda _: None)
                self.assertTrue(output.exists())


if __name__ == '__main__':
    unittest.main()
