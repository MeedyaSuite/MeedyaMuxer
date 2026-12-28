# Check the details that a copy used to lose and now writes back (run plan P17: #89, #92, #88).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder:
regional languages (en-GB) across MKV, MP4 and MOV, AAC start skip going from MKV to MP4 and MOV, and the tags
and the "original" mark that an M4A made from an MKV used to leave out. Nothing is played."""
# hashlib.sha256 fingerprints decoded sound.
import hashlib
# io.StringIO swallows printed output.
import io
# json parses mkvmerge's report.
import json
# Path builds file names.
from pathlib import Path
# Runs mkvpropedit and mkvmerge.
import subprocess
# Used to extend sys.path.
import sys
# Throwaway folder.
import tempfile
# The test framework.
import unittest
# patch temporarily replaces functions.
from unittest.mock import patch

# Make src importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the fixtures importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Clip generator and tool paths.
import media_fixtures as media
# The remux worker under test.
import remux_helper as worker


# Helper: the packet hashes of the first stream of a kind ('video' or 'audio') in a file.
# Equal lists mean the same packets, so the media data was not changed.
def hashes(path, kind):
    # Probe the file.
    movie = worker.probe(path)
    # Read every packet's hash, grouped by stream index.
    table = worker.read_clip_packets(path)
    # Find the first stream of the wanted kind (StopIteration if none).
    index = next(s['index'] for s in movie['streams'] if s['codec_type'] == kind)
    # Hashes of that stream's packets, in order.
    return [packet['hash'] for packet in table[index]]


# Helper: decodes the first audio track to mono 16-bit samples and returns (number of samples,
# SHA-256 of the samples). Equal results mean the same sound after decoding.
def decoded(path):
    # Run FFmpeg: first audio track, raw signed 16-bit little-endian, mixed down to one channel, to standard output.
    data = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 's16le', '-ac', '1', '-')
    # Two bytes per sample, so half the byte count is the sample count; plus the hash.
    return len(data) // 2, hashlib.sha256(data).hexdigest()


# Protects (run plan P17: #89, #92, #88): details a copy used to lose are written back:
# regional languages such as en-GB across MKV, MP4 and MOV and in joins, the AAC start skip
# when going from MKV to MP4/MOV, and the tags and 'original' mark of an M4A made from an MKV.
# A failure means one of those details is lost again. Skipped without FFmpeg x264 and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and worker.shutil.which('mkvpropedit')
                     and media.has_encoder('libx264'), 'FFmpeg with x264 and MKVToolNix are needed')
# Test class: details written back to files.
class WriteBackTests(unittest.TestCase):
    @classmethod
    # Builds the shared source: an MKV with English audio set to en-GB, tags and an 'original' mark.
    def setUpClass(cls):
        # Self-deleting temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path.
        cls.folder = Path(folder.name)
        # Generate a 3-second MP4 with H.264 and AAC.
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        # Path of the MKV made from it.
        cls.mkv = cls.folder / 'gb.mkv'
        # Stream-copy everything into an MKV, setting these tags on it...
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy',
                  # ...audio language eng, a title and an artist...
                  '-metadata:s:a:0', 'language=eng', '-metadata', 'title=Test Programme', '-metadata', 'artist=Someone',
                  # ...a recording date and a media type...
                  '-metadata', 'date_recorded=2024-05-06', '-metadata', 'original_media_type=Documentary',
                  # ...and flag the audio as default and original language.
                  '-disposition:a:0', 'default+original', cls.mkv)
        # Use mkvpropedit to set the first audio track's language to the regional tag en-GB (FFmpeg can only write the three-letter code).
        subprocess.run(['mkvpropedit', str(cls.mkv), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       # Hide its output.
                       capture_output=True)

    # Helper: remuxes a file into the class folder; the extension of name chooses the container.
    # Returns the output path.
    def remux(self, source, name):
        # Output path.
        output = self.folder / name
        # Run the real remux, ignoring progress.
        worker.remux(source, output, lambda _: None)
        # Return the path.
        return output

    # Helper: the IETF language tags (such as en-GB) of the audio tracks of an MKV, as mkvmerge
    # reports them (None when a track has none).
    def ietf(self, path):
        # Run mkvmerge -J (JSON description) and parse its tracks list...
        tracks = json.loads(subprocess.run(['mkvmerge', '-J', str(path)], capture_output=True, text=True,
                                           # ...raising if mkvmerge fails.
                                           check=True).stdout)['tracks']
        # The tag of each audio track.
        return [track['properties'].get('language_ietf') for track in tracks if track['type'] == 'audio']

    # Helper: the 'elng' (extended language) box of each track in an MP4 or MOV, or None.
    # That box holds the full language tag such as en-GB.
    def elng(self, path):
        # Read the per-track properties.
        found = worker.library.mp4_track_properties(path)
        # For each track, look up the elng box among its language boxes.
        return [dict(track['language_boxes']).get(b'elng') for track in found.values()]

    # Scenario: MKV with en-GB audio to MP4 and MOV and back to MKV. The elng box must hold en-GB,
    # packet hashes must be unchanged, and the round trip must give en-GB again. A failure means
    # regional languages are reduced to plain English.
    def test_a_regional_language_survives_mkv_to_mp4_or_mov_and_back(self):
        # Both QuickTime-family containers.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Remux the MKV.
                output = self.remux(self.mkv, f'regional.{extension}')
                # The elng boxes that exist.
                held = [value for value in self.elng(output) if value]
                # One box holds en-GB; the first 4 bytes are the box's version and flags, and trailing NUL bytes are padding.
                self.assertEqual([value[4:].rstrip(b'\0') for value in held], [b'en-GB'])
                # Next: the media itself must be untouched.
                # Nothing but the language box changed: every packet is the same.
                # Both stream kinds.
                for kind in ('video', 'audio'):
                    # Packet hashes equal the source's.
                    self.assertEqual(hashes(output, kind), hashes(self.mkv, kind))
                # Remux the result back to MKV.
                back = self.remux(output, f'back-{extension}.mkv')
                # The regional tag returns.
                self.assertEqual(self.ietf(back), ['en-GB'])

    # Scenario: join two en-GB MKVs into MKV, MP4 and MOV; the regional tag must survive.
    # A failure means joins flatten the language.
    def test_a_join_keeps_regional_languages_too(self):
        # Path of a second MKV.
        second = self.folder / 'gb2.mkv'
        # A second, different clip.
        other = media.make_clip(self.folder / 'base2.mp4', media.H264, 1, seconds=3)
        # Copy it into MKV with the same language and disposition settings as the first.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', other, '-map', '0', '-c', 'copy',
                  # Audio language eng and default+original flags.
                  '-metadata:s:a:0', 'language=eng', '-disposition:a:0', 'default+original', second)
        # Set its audio language to en-GB.
        subprocess.run(['mkvpropedit', str(second), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       # Hide its output.
                       capture_output=True)
        # Each container.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Joined output path.
                output = self.folder / f'joined.{extension}'
                # The join request; acceptDetailLoss means the user agrees to detail that the target cannot keep, so the job is not stopped.
                job = {'sources': [str(self.mkv), str(second)], 'destination': str(output), 'acceptDetailLoss': True}
                # Redirect the run log, skip closing it, hide printed output and capture failure reports
                # (one with-statement over three lines; no comment can sit between them).
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                        patch.object(worker, 'report_failure') as failed:
                    # The join reports failure by exiting.
                    try:
                        # Run the real join.
                        worker.run_join_job(job)
                    # SystemExit means failure.
                    except SystemExit:
                        # Fail the test, showing what was reported.
                        self.fail(str(failed.call_args))
                # MKV stores the tag directly; MP4 and MOV in an elng box.
                if extension == 'mkv':
                    # The joined MKV has en-GB.
                    self.assertEqual(self.ietf(output), ['en-GB'])
                else:
                    # The elng box holds en-GB (skipping its 4-byte header and NUL padding).
                    self.assertEqual([v[4:].rstrip(b'\0') for v in self.elng(output) if v], [b'en-GB'])

    # Scenario: AAC audio starts with 1024 samples of encoder priming that must be skipped.
    # Going from MKV to MP4/MOV, the skip must still be declared as 1024 and the decoded sound and
    # packets must equal the original's. A failure means sound gets a click or a shifted start.
    def test_aac_keeps_its_start_skip_and_decodes_the_same_going_into_mp4_or_mov(self):
        # Sample count and hash of the original clip's sound.
        wanted = decoded(self.base)
        # Both containers.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Remux the MKV.
                output = self.remux(self.mkv, f'padding.{extension}')
                # Read the skip the output declares for its audio stream...
                skip = worker.declared_skip(next(s for s in worker.probe(output)['streams']
                                                 # ...the first audio stream...
                                                 if s['codec_type'] == 'audio'),
                                            # ...together with that stream's first packet.
                                            worker.first_packet(output, {'index': 1}))
                # 1024 samples, the standard AAC priming.
                self.assertEqual(skip, 1024)
                # Decoded sound equals the original's.
                self.assertEqual(decoded(output), wanted)
                # Audio packets equal the original's.
                self.assertEqual(hashes(output, 'audio'), hashes(self.base, 'audio'))

    # Scenario: when writing the AAC start skips fails because the index is at the front, the
    # run log must say once that it was not checked and that the sound is as FFmpeg wrote it.
    # A failure means a silent gap in verification.
    def test_a_start_skip_that_cannot_be_checked_is_said_in_the_run_log(self):
        # Collects the log lines.
        said = []
        # The error the library would raise.
        error = ValueError('AAC edit repair requires a staged tail movie index.')
        # Make the skip writer raise it.
        with patch.object(worker.library, 'write_aac_start_skips', side_effect=error):
            # Run a remux, collecting log lines.
            worker.remux(self.mkv, self.folder / 'unchecked.mp4', said.append)
        # Lines about the AAC start-up setting.
        lines = [line for line in said if 'start-up setting of AAC track' in line]
        # Exactly one such line.
        self.assertEqual(len(lines), 1, said)
        # It says the check was not done and why.
        self.assertIn('was not checked in the written file, because the file\'s index is at the front', lines[0])
        # And says what the user can rely on.
        self.assertIn('the sound is as FFmpeg wrote it', lines[0])

    # Scenario: audio exported from the MKV to M4A keeps its title, dates, media type and the
    # 'original language' mark, and its audio packets are unchanged. A failure means an audio
    # export drops its descriptive tags.
    def test_an_m4a_from_an_mkv_keeps_its_tags_and_original_mark(self):
        # Output path.
        output = self.folder / 'rich.m4a'
        # Run the audio export.
        worker.export_audio(self.mkv, output, lambda _: None)
        # Dictionary of the format tags, with names lower-cased for comparison...
        tags = {key.lower(): value for key, value in
                # ...taken from the probe (empty if none).
                worker.probe(output)['format'].get('tags', {}).items()}
        # Title kept.
        self.assertEqual(tags.get('title'), 'Test Programme')
        # Recording date kept as 'date'.
        self.assertEqual(tags.get('date'), '2024-05-06')
        # And as 'date_recorded'.
        self.assertEqual(tags.get('date_recorded'), '2024-05-06')
        # Media type kept.
        self.assertEqual(tags.get('original_media_type'), 'Documentary')
        # Read the track characteristic ids for the 'original' mark.
        found = worker.library.mp4_characteristic_ids(output, worker.library.ORIGINAL_TRACK_TAG)
        # Exactly one track carries the mark.
        self.assertEqual(len(found[worker.library.ORIGINAL_TRACK_TAG]), 1)
        # The audio packets are unchanged.
        self.assertEqual(hashes(output, 'audio'), hashes(self.mkv, 'audio'))


# Allows running this file directly.
if __name__ == '__main__':
    # Run the tests.
    unittest.main()
