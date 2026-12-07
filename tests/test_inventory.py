# Check the inventory check for remux and plain copy (run plan P24: #96 F22, #70, #3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Plain unit tests of `src/inventory.py`, then real FFmpeg and MKVToolNix on small generated files in a temporary
folder: a remux that would lose a container-only chroma location, a plain copy that would lose the SEI messages of
the video, and a file with two programmes. Each case that must be refused is also shown to pass with the loss
agreed. Nothing is played."""
# Standard library imports: io.StringIO captures printed text, Path for file paths, subprocess runs ffmpeg and MKVToolNix,
# sys sets the import path, tempfile makes scratch folders, unittest is the framework and patch replaces functions during a test.
import io
# Path is the object-style file path.
from pathlib import Path
# subprocess runs the real tools that make the test files.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes the scratch folder for generated media.
import tempfile
# unittest supplies TestCase and the skip decorator.
import unittest
# patch swaps a function for a fake during one with-block.
from unittest.mock import patch

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# inventory compares a source file's details with the output's and lists what was lost.
import inventory
# remux_helper is the worker program that remuxes, copies and joins files.
import remux_helper as worker

# Path of ffmpeg (found with the worker's own shutil), or None.
FFMPEG = worker.shutil.which('ffmpeg')
# READY is true only when ffmpeg, ffprobe, mkvmerge and mkvpropedit are all installed; the file-based tests need all four.
READY = bool(FFMPEG and worker.shutil.which('ffprobe') and worker.shutil.which('mkvmerge')
             and worker.shutil.which('mkvpropedit'))


# Helper: run a program with the given arguments (paths allowed) and return its standard output as bytes; raises if it fails.
def run(*arguments):
    # Convert every argument to text, check=True raises on a non-zero exit, capture_output keeps the output.
    return subprocess.run([str(a) for a in arguments], check=True, capture_output=True).stdout


# Helper: true when this ffmpeg lists every named encoder (for example libx264, ac3).
def encoders(*names):
    # Ask ffmpeg to list its encoders, or use an empty text when ffmpeg is missing.
    listing = run(FFMPEG, '-hide_banner', '-encoders').decode() if FFMPEG else ''
    # Each name is searched with spaces around it so 'ac3' does not match a longer name.
    return all(f' {name} ' in listing for name in names)


# Plain unit tests of the comparison rules in inventory.py. They protect what counts as a real loss (a change a viewer or player could notice)
# and what is only a different spelling of the same thing; a failure means false alarms or missed losses.
class InventoryRules(unittest.TestCase):
    # Scenario: field order (how an interlaced picture is stored) is compared by family: top-first and bottom-first differ, but tb and tt count as the same family and unknown never counts. A failure means false or missed interlacing warnings.
    def test_field_order_compares_families_not_letters(self):
        # tb to tt is the same family, so no loss (None).
        self.assertIsNone(inventory.field_order_loss({'field_order': 'tb'}, {'field_order': 'tt'}))
        # Progressive to unknown is no loss.
        self.assertIsNone(inventory.field_order_loss({'field_order': 'progressive'}, {'field_order': 'unknown'}))
        # Unknown to progressive is no loss either.
        self.assertIsNone(inventory.field_order_loss({'field_order': 'unknown'}, {'field_order': 'progressive'}))
        # Top-first to progressive is a loss and the message says 'top first'.
        self.assertIn('top first', inventory.field_order_loss({'field_order': 'tt'}, {'field_order': 'progressive'}))
        # Bottom-first to top-first is a loss; the message names the source order.
        self.assertIn('bottom first', inventory.field_order_loss({'field_order': 'bb'}, {'field_order': 'tt'}))
        # Top-first to nothing recorded is a loss reported as unknown.
        self.assertIn('unknown', inventory.field_order_loss({'field_order': 'tt'}, {}))

    # Scenario: a chroma location (where colour samples sit relative to brightness samples) is a loss only when the source stated one. A failure means false warnings for files that never said.
    def test_chroma_location_only_counts_when_the_source_gave_one(self):
        # A source with none is no loss.
        self.assertIsNone(inventory.chroma_location_loss({}, {'chroma_location': 'left'}))
        # A source that said 'unspecified' is no loss.
        self.assertIsNone(inventory.chroma_location_loss({'chroma_location': 'unspecified'}, {}))
        # A stated location that changed is a loss and the message names both values.
        self.assertIn('topleft became left', inventory.chroma_location_loss({'chroma_location': 'topleft'},
                                                                           {'chroma_location': 'left'}))

    # Scenario: an audio start delay that differs by less than a millisecond is the same, but a real change or a missing value is named. A failure means false audio delay warnings.
    def test_a_start_delay_within_a_millisecond_is_the_same(self):
        # A sound with a 256 sample start delay at 44100 samples a second.
        sound = {'sample_rate': '44100', 'initial_padding': 256}
        # 256 against 265 samples is about 0.2 ms, so no loss.
        self.assertIsNone(inventory.delay_loss(sound, dict(sound, initial_padding=265)))
        # A source with no stated delay has none to lose.
        self.assertIsNone(inventory.delay_loss({'sample_rate': '44100'}, {'initial_padding': 5}))
        # Losing a 1024 sample delay is reported with the numbers.
        self.assertIn('1024 samples became 0', inventory.delay_loss(dict(sound, initial_padding=1024), {}))
        # A delay changing from 1024 to 2112 is reported.
        self.assertIn('became 2112', inventory.delay_loss(dict(sound, initial_padding=1024),
                                                         {'initial_padding': 2112}))

    # Scenario: an unset language ('und') is not a loss, and a handler name counts as keeping a title. A failure means false name warnings or hidden real ones.
    def test_names_ignore_an_unset_language_and_accept_a_handler_name_for_a_title(self):
        # Small function that reads a stream's tag dictionary.
        tags = lambda item: item.get('tags', {})
        # Undetermined language is not a loss.
        self.assertEqual(inventory.name_losses({'tags': {'language': 'und'}}, {'tags': {}}, tags), [])
        # A title that now lives in the handler name is kept.
        self.assertEqual(inventory.name_losses({'tags': {'title': 'Commentary'}},
                                               {'tags': {'handler_name': 'Commentary'}}, tags), [])
        # A real language and title that vanish are both listed.
        self.assertEqual(inventory.name_losses({'tags': {'language': 'fra', 'title': 'Doublage'}}, {'tags': {}}, tags),
                         ['language (fra)', 'title (Doublage)'])

    # Scenario: a file with two programmes is named as a loss and a file with one is not. A failure means multi-programme files are mixed silently or single ones flagged.
    def test_several_programmes_are_named_but_one_is_not(self):
        # One programme: no loss.
        self.assertEqual(inventory.file_losses({'format': {'nb_programs': 1}}, {}), [])
        # Two programmes: a loss that says they are mixed into one file.
        self.assertEqual(inventory.file_losses({'format': {'nb_programs': 2}}, {}),
                         ['2 programmes, which are mixed into one file'])

    # Scenario: the video-unit comparison reports lost messages (SEI, extra data inside H.264) and lost parameter sets, but not extra sets in the output. A failure means lost HDR or caption data goes unnoticed.
    def test_units_report_lost_messages_and_lost_sets_but_not_extra_sets(self):
        # The MD5 hash of no data at all, meaning 'no messages'.
        empty = 'MD5=d41d8cd98f00b204e9800998ecf8427e'
        # Extra parameter sets in the output are not a loss.
        self.assertEqual(inventory.unit_losses((empty, {'a'}), (empty, {'a', 'b'})), [])
        # Messages present in the source but empty in the output are one loss.
        self.assertEqual(len(inventory.unit_losses(('MD5=1', {'a'}), (empty, {'a'}))), 1)
        # A missing parameter set is reported with its count.
        self.assertEqual(inventory.unit_losses(('MD5=1', {'a', 'b'}), ('MD5=1', {'a'})),
                         ['1 parameter set(s) inside the video'])
        # A source with no messages has none to lose.
        # A source with no messages has none to lose.
        self.assertEqual(inventory.unit_losses((empty, set()), ('MD5=2', set())), [])

    # Scenario: raw H.264 data is split at the 00 00 01 start codes (the first unit follows a four byte code). A failure means units are cut in the wrong places.
    def test_units_are_split_at_start_codes(self):
        # Two units: a type-7 unit (0x67, a parameter set) 'abc' and a type-8 unit (0x68) 'de'.
        data = b'\x00\x00\x00\x01\x67abc\x00\x00\x01\x68de'
        # Both units come back without their start codes.
        self.assertEqual(inventory.split_units(data), [b'\x67abc', b'\x68de'])


# Tests that run the real check on small generated files. Skipped without FFmpeg with x264 and AC-3, and MKVToolNix.
# They protect that real remuxes, copies and joins neither raise false notices nor hide real losses; a failure means users are refused or left unwarned.
@unittest.skipUnless(READY and encoders('libx264', 'ac3'), 'FFmpeg with x264 and AC-3, and MKVToolNix, are needed')
class InventoryOnFiles(unittest.TestCase):
    # Make the shared sample files once for the whole class because making media is slow.
    @classmethod
    def setUpClass(cls):
        # A scratch folder object.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class has finished.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path.
        cls.folder = Path(folder.name)
        # The common ffmpeg start: quiet, no input prompts, overwrite, a 2 second test-pattern video and a 2 second sine tone.
        base = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
                '-f', 'lavfi', '-i', 'sine=d=2']
        # An H.264 stream with its own SEI message (x264 writes one), as a transport stream and as an MKV.
        # Path of the transport stream carrying H.264 with its own SEI messages (x264 writes one).
        cls.ts = cls.folder / 'sei.ts'
        # Write interlaced top-field-first H.264 with AC-3 audio as an MPEG transport stream.
        run(*base, '-vf', 'setfield=tff,format=yuv420p', '-c:v', 'libx264', '-flags', '+ildct+ilme',
            '-x264opts', 'tff=1', '-c:a', 'ac3', '-f', 'mpegts', cls.ts)
        # Path of the same kind of file as a Matroska file, with an English audio tag.
        cls.mkv = cls.folder / 'rich.mkv'
        # Write it; -fflags +bitexact leaves out the encoder version tag so the file is reproducible.
        run(*base, '-vf', 'setfield=tff,format=yuv420p', '-c:v', 'libx264', '-flags', '+ildct+ilme',
            '-x264opts', 'tff=1', '-c:a', 'ac3', '-metadata:s:a:0', 'language=eng', '-fflags', '+bitexact', cls.mkv)
        # A container-only chroma location (top left): the stream itself says nothing about it.
        # A plain MP4 that will be turned into a file with a container-only chroma location.
        plain = cls.folder / 'plain.mp4'
        # Write progressive H.264 with AAC audio.
        run(*base, '-vf', 'format=yuv420p', '-c:v', 'libx264', '-c:a', 'aac', plain)
        # Path of the MKV that will carry the chroma location.
        cls.sited = cls.folder / 'sited.mkv'
        # Remux the MP4 into MKV with mkvmerge.
        run('mkvmerge', '-o', cls.sited, plain)
        # Set chroma siting 1 and 1 (top left) in the MKV track header; the video stream itself says nothing about it.
        run('mkvpropedit', cls.sited, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
            '--set', 'chroma-siting-vertical=1')
        # Path of a transport stream with two programmes.
        cls.multi = cls.folder / 'multi.ts'
        # Build a file with four streams (two videos, two audios) mapped into two named programmes.
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
            '-f', 'lavfi', '-i', 'sine=d=2', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2', '-f', 'lavfi',
            '-i', 'sine=f=660:d=2', '-map', '0:v', '-map', '1:a', '-map', '2:v', '-map', '3:a', '-c:v', 'libx264',
            '-c:a', 'ac3', '-program', 'title=One:st=0:st=1', '-program', 'title=Two:st=2:st=3', '-f', 'mpegts',
            cls.multi)

    # Runs before each test: nothing approved and no way to ask.
    def setUp(self):
        # Reset the shared approval state.
        worker.detail_approval.update(accepted=set(), confirm=None)

    # Helper: remux the source to a new file of that type with the given items approved; return the output path.
    def remux(self, source, extension, accepted=()):
        # A unique name: the number of files already in the folder is part of it.
        output = self.folder / f'out-{source.stem}-{len(list(self.folder.iterdir()))}.{extension}'
        # Approve only the listed items.
        worker.detail_approval.update(accepted=set(accepted), confirm=None)
        # Run the remux and ignore its messages.
        worker.remux(source, output, lambda _: None)
        # Return the output path.
        return output

    # Helper: plain-copy the source (no conversion) with the given items approved; return the output path.
    def copy(self, source, extension, accepted=()):
        # A unique output name.
        output = self.folder / f'copy-{source.stem}-{len(list(self.folder.iterdir()))}.{extension}'
        # Approve only the listed items.
        worker.detail_approval.update(accepted=set(accepted), confirm=None)
        # Run the copy and ignore its messages.
        worker.copy_plain(source, output, lambda _: None)
        # Return the output path.
        return output

    # Scenario: the chroma location stored only in the MKV header is lost on MP4 and MOV, so it must be named and need approval, but MKV keeps it. A failure means a silent loss or a false refusal.
    def test_a_container_only_chroma_location_is_named_in_mp4_and_mov_but_not_in_mkv(self):
        # MKV to MKV keeps it, so this must not raise.
        self.remux(self.sited, 'mkv')
        # Both Apple containers lose it.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Without approval the remux must stop with the named loss.
                with self.assertRaisesRegex(RuntimeError, r'video track 1: chroma location \(topleft became left\)'):
                    # Run the unapproved remux.
                    self.remux(self.sited, extension)
                # With that item approved the remux must succeed.
                self.remux(self.sited, extension, accepted=['video track 1: chroma location (topleft became left)'])

    # Scenario: an interlaced, tagged AC-3 file remuxes to every container without a false notice, although field order and delay are read differently per container. A failure means false refusals of good files.
    def test_a_richly_marked_file_remuxes_to_every_output_without_a_false_notice(self):
        # Interlaced, tagged, with AC-3: its field order is read as tt and tb in different containers, and its
        # AC-3 start delay as 256 and 265 samples (0.2 ms), none of which is a loss.
        # All three outputs.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # The remux must succeed with nothing approved and the file must exist.
                self.assertTrue(self.remux(self.mkv, extension).exists())

    # Scenario: a plain copy of H.264 keeps its SEI messages and parameter sets in every container. A failure means the copy silently drops video data.
    def test_a_plain_copy_of_h264_keeps_its_messages_and_sets_to_every_output(self):
        # All three outputs.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Copy the transport stream into the container.
                output = self.copy(self.ts, extension)
                # Read the source video's message hash and parameter sets.
                source = worker.video_units(self.ts, {'index': 0, 'codec_name': 'h264'})
                # Read the same from the output.
                written = worker.video_units(output, {'index': 0, 'codec_name': 'h264'})
                # Sanity check: the source really has messages (its hash is not the hash of nothing).
                self.assertNotEqual(source[0], 'MD5=d41d8cd98f00b204e9800998ecf8427e')
                # Nothing may be lost.
                self.assertEqual(inventory.unit_losses(source, written), [])

    # Scenario: if a copy drops the SEI messages it must be refused even if the user agreed, because the video's own messages are never approvable (D-113). A failure means silent loss of captions or HDR details.
    def test_a_plain_copy_that_drops_the_sei_messages_is_refused_even_if_agreed(self):
        # The copy's own check hashes video without SEI and setup data, so it passed this (F22).
        # Keep the real function that builds the copy command.
        original = worker.plain_copy.command

        # A replacement that adds a bitstream filter removing H.264 unit type 6 (SEI).
        def without_messages(*arguments):
            # Build the normal command first.
            command = original(*arguments)
            # Find the output-format option so the filter is placed before it.
            at = command.index('-f')
            # Return the command with the filter inserted.
            return command[:at] + ['-bsf:v', 'filter_units=remove_types=6'] + command[at:]

        # Use the damaging command for the rest of the test.
        with patch.object(worker.plain_copy, 'command', without_messages):
            # Without approval the copy must stop with the SEI loss.
            with self.assertRaisesRegex(RuntimeError, r'video track 1: the SEI messages inside the video'):
                # Run the damaging copy.
                self.copy(self.ts, 'mp4')
            # D-113: a loss of the video's own messages is never approved, by its full phrase or by its id (#220 S1).
            # Two ways a user's approval could be written: the full phrase and the id.
            for accepted in ('video track 1: the SEI messages inside the video (such as captions, HDR details and markers)',
                             'video track 1: the SEI messages inside the video'):
                # Even with that approval it must still stop.
                with self.assertRaisesRegex(RuntimeError, r'video track 1: the SEI messages inside the video'):
                    # Run the copy with the approval.
                    self.copy(self.ts, 'mp4', accepted=[accepted])

    # Scenario: a two-programme file is saved as one file per programme, so there is no loss to name (P31). A failure means programmes are mixed again or the copy is refused.
    def test_a_plain_copy_of_two_programmes_saves_each_one_on_its_own(self):
        # P31: the programmes are no longer mixed into one file, so there is no loss to name.
        # Copy to MKV with nothing approved.
        output = self.copy(self.multi, 'mkv')
        # The first output exists.
        self.assertTrue(output.exists())
        # One extra per-programme file is named after the output; exactly one is found.
        self.assertEqual(len(list(output.parent.glob(f'{output.stem} - *.mkv'))), 1)

    # Helper: run a join job over the sources into a new file of that type; return (output, reason), where output is None when the job stopped and reason holds the failure report.
    def join(self, sources, extension, approve):
        # A unique name for the joined file.
        output = self.folder / f'joined-{len(list(self.folder.iterdir()))}.{extension}'
        # The job as the app would send it, with the approval switch for detail loss.
        job = {'sources': [str(source) for source in sources], 'destination': str(output),
               'acceptDetailLoss': approve}
        # Replace the run log and failure reporter with fakes and capture printed text, so the job can run without side effects.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            try:
                # Run the real join job.
                worker.run_join_job(job)
            # The job ends with SystemExit when it fails.
            except SystemExit:
                # Report no output and the arguments given to the failure reporter.
                return None, str(failed.call_args)
        # Success: the output path and no reason.
        return output, ''

    # Scenario: a join names what the first clip held that the output does not, and needs approval; MKV loses nothing. A failure means joins lose details silently or are refused wrongly.
    def test_a_join_names_what_the_first_clip_held_and_the_output_does_not(self):
        # A second clip identical to the first.
        second = self.folder / 'sited2.mkv'
        # Copy the first clip's bytes into it.
        second.write_bytes(self.sited.read_bytes())
        # Join to MKV without approval.
        output, reason = self.join([self.sited, second], 'mkv', False)
        # It must succeed, with the failure reason shown if not.
        self.assertTrue(output and output.exists(), reason)
        # Both Apple containers lose the chroma location.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Join without approval.
                output, reason = self.join([self.sited, second], extension, False)
                # The job must stop.
                self.assertIsNone(output)
                # The reason names the loss.
                self.assertIn('chroma location (topleft became left)', reason)
                # Join with approval.
                output, reason = self.join([self.sited, second], extension, True)
                # It must now succeed.
                self.assertTrue(output and output.exists(), reason)

    # Scenario: approving the predicted chroma loss must not approve a surprise loss found later (#195 item 9). A failure means an unexpected loss slips through under an old approval.
    def test_an_approval_covers_only_the_predicted_losses_so_a_surprise_stops_the_join(self):
        # #195 item 9: approving the chroma location the first clip was predicted to lose must not approve a loss
        # that was not predicted.
        # A second clip identical to the first.
        second = self.folder / 'sited3.mkv'
        # Copy the bytes.
        second.write_bytes(self.sited.read_bytes())
        # Keep the real check so the fake can add to its result.
        real = worker.join_inventory_check
        # An invented extra loss, never predicted.
        surprise = 'video track 1: the colour primaries (bt709 became unknown)'
        # Make the check return the real findings plus the surprise.
        with patch.object(worker, 'join_inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            # Join to MP4 with approval.
            output, reason = self.join([self.sited, second], 'mp4', True)
        # The job must stop because of the surprise.
        self.assertIsNone(output)
        # The reason names the surprise.
        self.assertIn('colour primaries', reason)
        # And says it was not agreed.
        self.assertIn('not among the details you agreed to leave out', reason)
        # The already approved chroma location must not be listed among the things not kept.
        self.assertNotIn('chroma location', reason.split('colour primaries')[0].split('not keep:')[-1])

    # Scenario: an approval written without the bracketed value still covers the predicted item, but never covers other items. A failure means approvals are too loose or too strict.
    def test_the_prediction_is_matched_without_its_bracket_and_never_approves_other_names(self):
        # Set the predicted list to the chroma location item without its bracketed part.
        worker.detail_approval.update(accepted=set(), confirm=None, predicted={'video track 1: chroma location'})
        # try/finally makes sure the shared state is reset even if an assertion fails.
        try:
            # The predicted item with its value must be accepted (no exception).
            worker.agree_to_losses(['video track 1: chroma location (topleft became left)'], lambda line: None,
                                   'advice', inventory=True)
            # A different item must still be refused.
            with self.assertRaisesRegex(RuntimeError, 'audio track 2: title'):
                # Ask to agree to the audio title loss.
                worker.agree_to_losses(['audio track 2: title (x)'], lambda line: None, 'advice', inventory=True)
        finally:
            # Clear the prediction so other tests are not affected.
            worker.detail_approval['predicted'] = None

    # Scenario: two ordinary clips join to every container with no approval. A failure means a false notice stops an ordinary join.
    def test_a_join_of_ordinary_clips_gives_no_false_notice(self):
        # A second clip identical to the first.
        second = self.folder / 'rich2.mkv'
        # Copy the bytes.
        second.write_bytes(self.mkv.read_bytes())
        # All three outputs.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Join without approval.
                output, reason = self.join([self.mkv, second], extension, False)
                # It must succeed.
                self.assertTrue(output and output.exists(), reason)

    # Scenario: AAC to M4A and MP3 to MP3 are copies of the same sound, so the decoder's own start delay is not reported as lost. A failure means false audio notices.
    def test_audio_outputs_are_checked_too(self):
        # AAC to M4A and MP3 to MP3 are copies of the same sound: the start delay that FFmpeg reads as 1105 samples
        # for MP3 is the decoder's own constant, and is not reported as lost.
        # Pairs of codec, output type and encoder name.
        for codec, extension, encoder in (('aac', 'm4a', 'aac'), ('mp3', 'mp3', 'libmp3lame')):
            # Skip a pair when this ffmpeg lacks the encoder (the loop moves on rather than failing).
            if not encoders(encoder):
                # Go to the next pair.
                continue
            # Report each pair separately.
            with self.subTest(codec=codec):
                # Path of the 2 second sine source.
                source = self.folder / f'sound-{codec}.mkv'
                # Create the source with that encoder.
                run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=d=2', '-c:a', encoder, source)
                # Path of the audio export.
                output = self.folder / f'sound-{codec}.{extension}'
                # Nothing approved.
                worker.detail_approval.update(accepted=set(), confirm=None)
                # Export the audio; a false loss notice would raise.
                worker.export_audio(source, output, lambda _: None)
                # The export must exist.
                self.assertTrue(output.exists())


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
