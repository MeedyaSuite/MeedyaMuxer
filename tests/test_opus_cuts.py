# Opus pre-roll in cuts and joins (#187, D-094, docs/plans/issues-187-196.md B3).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg (libopus) and MKVToolNix on generated clips. Sound is compared as numbers; nothing is played."""
# array('f') holds decoded sound as compact 32-bit floats.
from array import array
# Fraction gives exact times, so no rounding hides a one-packet error.
from fractions import Fraction
# io.StringIO captures what the join job prints.
import io
# json reads ffprobe's JSON output.
import json
# math.log10 is used for decibels.
import math
# Path builds file locations.
from pathlib import Path
# shutil finds mkvmerge, copies clips and removes the scratch folder.
import shutil
# struct.unpack reads the pre-skip number out of the Opus header bytes.
import struct
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile.mkdtemp makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# patch replaces worker functions (logging, stdout, MKVToolNix lookup, progress) inside with-blocks.
from unittest.mock import patch

# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path for media_fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# media_fixtures runs tools (FFmpeg, ffprobe) and says which encoders exist.
import media_fixtures as media
# matroska_details can find where a track's codec header sits in an MKV file.
import matroska_details
# remux_helper is the worker whose cut and join code is under test.
import remux_helper as worker

# True only when FFmpeg, mkvmerge, the libopus encoder and the libx264 encoder are all present; otherwise Base skips every test.
READY = bool(media.FFMPEG) and bool(shutil.which('mkvmerge')) and media.has_encoder('libopus') \
    and media.has_encoder('libx264')
# Sample rate of every generated clip; Opus always decodes at 48000 samples a second.
RATE = 48000


# Helper: make a 25 pictures-a-second H.264 clip with Opus (or another codec) sound and return its path. A different 'number' gives different picture colour and different noise, so no two clips are alike.
def make_opus(path, number=0, seconds=6, frame_ms=20, channels=1, extra=(), codec='libopus', video_params='', sound_seconds=None):
    """H.264 at 25 pictures a second with a keyframe each second, and noisy sound that does not repeat."""
    # Sound options: the codec at 64 kbit/s, plus the Opus packet length in milliseconds (the -frame_duration option exists for libopus only).
    sound = ['-c:a', codec, '-b:a', '64k'] + (['-frame_duration', str(frame_ms)] if codec == 'libopus' else [])
    # Run ffmpeg with a test picture source, a seeded noise source, H.264 with a key picture each 25 frames (one a second), and no open GOP so every cut starts cleanly.
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
              f'testsrc2=s=320x180:r=25:d={seconds},hue=h={number * 67 % 360}', '-f', 'lavfi', '-i',
              f'anoisesrc=r={RATE}:a=0.3:seed={number + 3}:d={sound_seconds or seconds}', '-c:v', 'libx264', '-g', '25',
              '-keyint_min', '25', '-sc_threshold', '0', '-x264-params', video_params or 'open-gop=0', *sound,
              '-ac', str(channels), *extra, '-fflags', '+bitexact', path)
    # Return the path as a Path object.
    return Path(path)


# Helper: the end padding (samples the decoder must drop) on the LAST sound packet of a clip, 0 when there is none.
def last_sound_padding(path):
    # Ask ffprobe for every sound packet with its side data, as JSON, so the last packet's own side data is read.
    text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                     'packet=pts_time:packet_side_data=discard_padding', '-of', 'json', path).decode()
    # The packets in file order; a clip with no sound has none.
    packets = json.loads(text).get('packets', [])
    # No sound packets means no padding.
    if not packets:
        return 0
    # Only the discard_padding entry counts; the start-of-stream skip entry has no such key.
    return max([int(item.get('discard_padding', 0)) for item in packets[-1].get('side_data_list', [])] or [0])


# Helper: True when this MKVToolNix, told to copy packets unchanged, changes the length of the clip's last (padded) sound packet by more than 2 ms (the fault of #454 in MKVToolNix 104).
def copy_mode_changes_padded_sound(clip, folder):
    # Copy the clip through mkvmerge in copy-unchanged mode.
    copy = Path(folder) / 'copy-probe.mkv'
    media.run(shutil.which('mkvmerge'), '-q', '--engage', 'force_passthrough_packetizer', '-o', str(copy), str(clip))
    # The last sound packet's length in the clip and in the copy.
    lengths = []
    # Read both files in the same way.
    for path in (clip, copy):
        # ffprobe lists the sound packet lengths in file order.
        text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                         'packet=duration_time', '-of', 'json', str(path)).decode()
        # Keep the last one.
        lengths.append(float(json.loads(text)['packets'][-1]['duration_time']))
    # The copy probe is not needed again.
    copy.unlink(missing_ok=True)
    # A change of more than 2 ms is the fault.
    return abs(lengths[0] - lengths[1]) > 0.002


# Helper: decode one audio stream to a list of mono 32-bit float samples at 48 kHz.
def decoded(path, stream='a:0', by_time=False):
    """The sound as numbers. by_time puts every sample where its time stamp says (silence fills a gap), so that an
    index is a time; otherwise the decoder's samples are simply listed in order."""
    # Run ffmpeg to write raw float samples (f32le) to standard output: one channel, resampled to 48 kHz.
    data = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{stream}', '-ac', '1',
                     *(('-af', 'aresample=async=1:first_pts=0') if by_time else ()), '-ar', RATE, '-f', 'f32le', '-')
    # An empty float array to receive the numbers.
    samples = array('f')
    # Fill it from the raw bytes.
    samples.frombytes(data)
    # Return the samples.
    return samples


# Helper: time in seconds of the first audio frame, as ffprobe reports it.
def first_sound_time(path):
    # ffprobe lists every audio frame with its best-effort time stamp in CSV form.
    text = media.run('ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_frames', '-show_entries',
                     'frame=best_effort_timestamp_time', '-of', 'csv=p=0', path).decode()
    # The first line, before any comma, is the first sound time.
    return float(text.split()[0].split(',')[0])


# Helper: time in seconds of the first video packet.
def first_picture_time(path):
    # ffprobe prints packet times for the first video packet only (read interval '+1 packet').
    return float(media.run('ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time',
                           '-read_intervals', '%+#1', '-of', 'csv=p=0', path).decode().split()[0].split(',')[0])


# Helper: how close two sound lists are, in decibels (higher is closer; identical lists give a huge number).
def snr(wanted, found):
    """Signal to noise in decibels between two lists of samples of the same length."""
    # Signal power: sum of squares; the 1e-30 stops a division by zero for silence.
    signal = sum(a * a for a in wanted) or 1e-30
    # Noise power: sum of squared differences between the two lists.
    noise = sum((a - b) ** 2 for a, b in zip(wanted, found)) or 1e-30
    # Convert the power ratio to decibels.
    return 10 * math.log10(signal / noise)


# Base class: it creates a scratch folder and provides a join helper; every test class here uses it. It skips the whole class when the tools are missing, so the suite passes on a Mac without libopus.
class Base(unittest.TestCase):
    @classmethod
    # Create the scratch folder once for the class, or skip.
    def setUpClass(cls):
        # Skip everything when a needed tool is absent.
        if not READY:
            # Reported as a skip, not a failure.
            raise unittest.SkipTest('FFmpeg with libopus and x264, and MKVToolNix, are needed')
        # A unique folder name that starts with meedya-opus-.
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-opus-'))

    @classmethod
    # Delete the scratch folder when the class is done.
    def tearDownClass(cls):
        # ignore_errors stops a leftover file from raising.
        shutil.rmtree(cls.folder, ignore_errors=True)

    # Helper: run a join job on the clips, with optional per-clip trims, and return (output path, text the job printed).
    def join(self, clips, name, trims=None):
        # The joined file will be put in the scratch folder.
        output = self.folder / name
        # The job description the worker reads: source paths and destination.
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        # Add trims only when given.
        if trims:
            # Per-clip start and end times.
            job['trims'] = trims
        # Patch out the run log and capture stdout, so the test sees the job's messages and writes no log.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed, \
                patch('sys.stderr', new_callable=io.StringIO) as errors:
            # The job finishes with sys.exit on failure, which raises SystemExit.
            try:
                # Run the join.
                worker.run_join_job(job)
            # A refusal ends with SystemExit, which is caught here.
            except SystemExit:
                # Remember the text for debugging, and the refusal wording, which goes to stderr.
                self.last = printed.getvalue()
                self.errors = errors.getvalue()
                # Return the output path (which will not exist) and the text.
                return output, printed.getvalue()
        # A successful join returns normally; the error text is kept too.
        self.errors = errors.getvalue()
        return output, printed.getvalue()


# Tests of the pre-roll rule: how many packets before a cut must be kept so an Opus decoder warms up (80 ms, counted by time not by packet number). They need no media files (#187, D-094).
class PreRollTests(unittest.TestCase):
    # Helper: a table of 200 packets, each with a start time and a duration of the given milliseconds.
    def table(self, milliseconds):
        # Time stamps step by one packet length each; times are exact fractions of a second.
        return [{'pts': Fraction(i * milliseconds) / 1000, 'duration': Fraction(milliseconds) / 1000}
                for i in range(200)]

    # Scenario: with packet lengths from 2.5 ms to 60 ms, the kept pre-roll covers at least 80 ms and less than 80 ms plus one packet. A failure means pre-roll is counted by packet number, so short packets give too little and long ones too much.
    def test_pre_roll_is_counted_by_duration_not_by_number(self):
        # Try five packet lengths (2.5 ms is a Fraction as it is not a whole number).
        for milliseconds in (Fraction(5, 2), 10, 20, 40, 60):
            # Build the packet table.
            table = self.table(milliseconds)
            # Ask which packets to keep before packets 100 to 119 (a cut at packet 100).
            kept = worker.opus_pre_roll(table, list(range(100, 120)))
            # Total length of the extra packets kept before packet 100.
            covered = sum(table[i]['duration'] for i in kept if i < 100)
            # A cut time 3 ms before packet 100 starts.
            cut = table[100]['pts'] - Fraction(3, 1000)
            # With a cut time, take the first kept packet.
            first = worker.opus_pre_roll(table, list(range(100, 120)), cut)[0]
            # The pre-roll before the cut time is at least 80 ms.
            self.assertGreaterEqual(cut - table[first]['pts'], Fraction(80, 1000), milliseconds)
            # and less than 80 ms plus one packet.
            self.assertLess(cut - table[first]['pts'], Fraction(80, 1000) + Fraction(milliseconds) / 1000, milliseconds)
            # The kept packets add up to at least 80 ms.
            self.assertGreaterEqual(covered, Fraction(80, 1000), milliseconds)
            # and less than 80 ms plus one packet.
            self.assertLess(covered, Fraction(80, 1000) + Fraction(milliseconds) / 1000, milliseconds)

    # Scenario: a clip start ends the pre-roll early (nothing before packet 0) and an empty request gives nothing. A failure means indexes could go negative or a first packet could be given needless pre-roll.
    def test_the_clip_start_ends_the_pre_roll_and_a_first_packet_needs_none(self):
        # 20 ms packets.
        table = self.table(20)
        # Packets 2 and 3 start at 40 ms, so the pre-roll runs back to packet 0 only.
        self.assertEqual(worker.opus_pre_roll(table, [2, 3])[0], 0)
        # Packets that already start the clip keep themselves only.
        self.assertEqual(worker.opus_pre_roll(table, [0, 1]), [0, 1])
        # No packets requested gives an empty answer.
        self.assertEqual(worker.opus_pre_roll(table, []), [])


# Cut tests on real generated clips (mono and stereo): a cut section must start at the cut with its sound matching the source, with the Opus pre-skip kept in its header (#187, D-094 and #205). A failure here means the cut section starts with wrong sound or out of step with its picture.
class CutTests(Base):
    @classmethod
    # Make the shared clips once.
    def setUpClass(cls):
        # Run the Base class set-up (scratch folder, skip check).
        super().setUpClass()
        # A mono clip.
        cls.mono = make_opus(cls.folder / 'mono.mkv', 0)
        # A stereo clip, different noise.
        cls.stereo = make_opus(cls.folder / 'stereo.mkv', 1, channels=2)
        # Decode both sources once, in a dictionary keyed by path.
        cls.source_sound = {path: decoded(path) for path in (cls.mono, cls.stereo)}

    # Helper: cut a clip from 'start' to 'end' seconds into its own folder and return (section path, movie facts).
    def cut(self, source, start, end=None, name='cut'):
        # A folder for this cut.
        folder = self.folder / name
        # Remove any earlier output.
        shutil.rmtree(folder, ignore_errors=True)
        # Run the worker's cut with exact fraction times; the end is None to mean the end of the clip.
        return worker.trim_join_clip(source, worker.join_probe(source), Fraction(start),
                                     None if end is None else Fraction(end), folder)

    # Scenario: each cut section starts when its picture does, has the source's sound at the right place, and a header with pre-skip. A failure means the sound is shifted, wrong or too quiet at the start.
    def test_a_cut_section_starts_at_the_cut_and_matches_the_source(self):
        # Both mono and stereo.
        for source in (self.mono, self.stereo):
            # Report each source separately.
            with self.subTest(source=source.name):
                # Cut seconds 2 to 4 into its own folder.
                section, movie = self.cut(source, 2, 4, f'cut-{source.stem}')
                # First sound and first picture start within 1.5 ms of each other.
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
                # Decode the section.
                heard = decoded(section)
                # Decoded source sound for comparison.
                original = self.source_sound[source]
                # A 10 ms comparison window (480 samples).
                window = RATE // 100
                # Test three places: the start, 0.2 s and 0.5 s in.
                for at in (0, RATE // 5, RATE // 2):
                    # The section's sample n is the source's sample 2 s + n.
                    # Search within 48 samples (1 ms) either side for the position that matches the source best.
                    best = max(range(max(0, at - 48), at + 49),
                               key=lambda place: snr(original[2 * RATE + at:2 * RATE + at + window],
                                                     heard[place:place + window]))
                    self.assertLessEqual(abs(best - at), 48, f'{at / RATE} s into the section')
                    # The match is at least 60 dB near-identical away from the start, but 15 dB at the very start, where the decoder is still warming up.
                    self.assertGreaterEqual(snr(original[2 * RATE + at:2 * RATE + at + window],
                                                heard[best:best + window]), 60 if at else 15, f'{at / RATE} s in')
                # The movie facts must record that pre-roll was prepared.
                self.assertTrue(movie.get('opus_pre_roll'))
                # Where in the file the track's codec header sits.
                head = matroska_details.codec_private_place(section, 2)
                # Open the section for reading in bytes; the with-statement closes it.
                with open(section, 'rb') as file:
                    # Jump to the header.
                    file.seek(head[1])
                    # Read the header bytes.
                    data = file.read(head[2])
                # Bytes 10 and 11 of the Opus header are the pre-skip, a little-endian unsigned 16-bit number.
                skip = struct.unpack('<H', data[10:12])[0]
                # Pre-skip must be at least 3840 - 960 samples (80 ms less one 20 ms packet).
                self.assertGreaterEqual(skip, 3840 - 960)
                # Read the packet list of the section.
                packets = worker.read_clip_packets(section)
                # The pre-skip recorded for the first packet must match the header.
                self.assertEqual(packets[1][0]['skip'], skip)

    # Scenario: a cut that starts at the beginning of the clip is left alone: no pre-roll is added and the pre-skip is the encoder's own 312 samples. A failure means needless changes to a clean start.
    def test_a_section_from_the_start_of_the_clip_is_not_changed(self):
        # Cut seconds 0 to 3.
        section, movie = self.cut(self.mono, 0, 3, 'cut-start')
        # No pre-roll was needed.
        self.assertFalse(movie.get('opus_pre_roll'))
        # Pre-skip stays at 312 samples, the value libopus wrote.
        self.assertEqual(worker.read_clip_packets(section)[1][0]['skip'], 312)

    # Scenario: packets of 10 ms and 60 ms keep at least 80 ms of pre-roll. A failure means the pre-roll rule only works for 20 ms packets.
    def test_packets_of_ten_and_sixty_milliseconds_keep_at_least_80_ms(self):
        # Two packet lengths.
        for frame in (10, 60):
            # Report each separately.
            with self.subTest(frame=frame):
                # Make a clip with that packet length.
                source = make_opus(self.folder / f'frame{frame}.mkv', 2, frame_ms=frame)
                # Cut 2 s to 4 s.
                section, movie = self.cut(source, 2, 4, f'cut-frame{frame}')
                # The seconds of pre-roll kept for sound track 1.
                kept = movie['opus_pre_roll'][1]
                # At least 80 ms.
                self.assertGreaterEqual(kept, 0.080 - 1e-9)
                # Less than 80 ms plus one packet.
                self.assertLess(kept, 0.080 + frame / 1000 + 1e-9)
                # The sound still starts in step with the picture.
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)

    # Scenario: 2.5 ms packets (the shortest Opus allows) are cut at several start times and joined, not refused. A failure means #205 item 1 is back: a 2 ms check refused cuts because MKVToolNix re-times such packets by up to 3 ms.
    def test_packets_of_two_and_a_half_milliseconds_are_cut_and_joined_not_refused(self):
        # MKVToolNix re-times such packets by up to 3 ms, which the 2 ms check refused (#205 item 1).
        # A clip with 2.5 ms packets.
        source = make_opus(self.folder / 'frame2_5.mkv', 4, frame_ms=2.5)
        # Three starts, two on a packet edge and two not.
        for start in (2, 2.013, 3.0071):
            # Report each start separately.
            with self.subTest(start=start):
                # Cut two seconds from there.
                section, movie = self.cut(source, start, start + 2, f'cut-2-5-{start}')
                # At least 80 ms of pre-roll.
                self.assertGreaterEqual(movie['opus_pre_roll'][1], 0.080 - 1e-9)
                # Sound and picture in step.
                self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
        # A second copy of the clip so a join has two sources.
        twin = self.folder / 'frame2_5-twin.mkv'
        # Copy it.
        shutil.copy(source, twin)
        output, text = self.join([source, twin], 'two-and-a-half.mkv', [{'start': '2', 'end': '4'}, {'start': '3', 'end': '5'}])
        # The joined file must exist; the end of the job text is shown if not.
        self.assertTrue(output.exists(), text[-1500:])

    # Scenario: a file with two sound tracks gets pre-roll for both. A failure means only the first track is prepared.
    def test_two_sound_tracks_are_both_prepared(self):
        # Where to build the two-track file.
        source = self.folder / 'two.mkv'
        # Copy the video from the mono clip and the sound of both clips into one file (-c copy does not re-encode).
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mono, '-i', self.stereo, '-map', '0:v',
                  '-map', '0:a', '-map', '1:a', '-c', 'copy', source)
        # Cut 2 to 4 s.
        section, movie = self.cut(source, 2, 4, 'cut-two')
        # Pre-roll facts exist for audio tracks 1 and 2.
        self.assertEqual(sorted(movie['opus_pre_roll']), [1, 2])
        # Both sound tracks.
        for stream in ('a:0', 'a:1'):
            # Each has more than one second of sound.
            self.assertGreater(len(decoded(section, stream)), RATE)

    # Scenario: Opus sound in an MP4 file is cut too. A failure means the cut only works for MKV sources.
    def test_an_mp4_source_with_opus_is_cut(self):
        # Where to build the MP4.
        source = self.folder / 'opus.mp4'
        # Copy the mono clip into an MP4 container without re-encoding.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.mono, '-c', 'copy', source)
        # Cut 2 to 4 s.
        section, movie = self.cut(source, 2, 4, 'cut-mp4source')
        # Sound and picture start together.
        self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)


# Join tests: a cut section joined after a whole clip must play in step with the first clip's sound and the exact source sound, and the join refuses what it cannot do properly (#187, #205).
class JoinTests(Base):
    @classmethod
    # Make the two shared clips once: 4 and 6 seconds.
    def setUpClass(cls):
        # Run the Base set-up.
        super().setUpClass()
        # A 4 s clip.
        cls.first = make_opus(cls.folder / 'first.mkv', 0, 4)
        # A 6 s clip with different noise.
        cls.second = make_opus(cls.folder / 'second.mkv', 1, 6)

    # Helper: in a joined file, return the time of the second section's first picture and of its first sound packet at the boundary.
    def section_facts(self, output, boundary=4.0):
        """(time of the second section's first picture, time of its first sound packet) in the joined file."""
        # A small function that lists, sorted, every packet time of one stream: ffprobe prints them as CSV, each is cut at its first comma and made a float.
        times = lambda stream: sorted(float(t.split(',')[0]) for t in media.run(
            'ffprobe', '-v', 'error', '-select_streams', stream, '-show_entries', 'packet=pts_time', '-of', 'csv=p=0',
            output).decode().split())
        # All video packet times.
        pictures = times('v:0')
        # The 101st picture (25 a second, 4 s clip) starts the second section; the first sound packet at or after 4 s (less half a millisecond) is its sound.
        return pictures[100], next(t for t in times('a:0') if t >= boundary - 0.0005)

    # Helper: check that the joined sound is in step with the second clip's sound and equals it.
    def check_in_step(self, output, first, second):
        # Times of the boundary picture and sound packet.
        picture, packet = self.section_facts(output)
        # Decode the joined file and the second clip.
        joined, original = decoded(output), decoded(second)
        # The decoder plays the pre-roll too, so the cut sample follows the first clip's sound by its length.
        # How many samples the sound is early: the gap between sound and picture times, in samples.
        skip = round((picture - packet) * RATE)
        # It should exceed 3000 samples (about 62 ms).
        self.assertGreater(skip, 3000)
        # and be no more than 80 ms plus one packet.
        self.assertLessEqual(skip, 4800 + 960)
        # Where the cut sample should appear: after all the first clip's sound plus the skip.
        expected = len(decoded(first)) + skip
        # A 10 ms window.
        window = RATE // 100
        # The second clip's sound from its second second.
        wanted = original[2 * RATE:2 * RATE + window]
        # The sound is found by searching: it must lie within a millisecond (48 samples) of where the times say.
        # Find the best match within plus or minus 48 samples.
        found = max(range(expected - 48, expected + 49),
                    key=lambda place: snr(wanted, joined[place:place + window]))
        # It must be within 48 samples of the expected place.
        self.assertLessEqual(abs(found - expected), 48)
        # The decoder carries on from the sound before it, so the pre-roll warms it up for 80 to 100 ms only: the
        # first samples are close and the sound is the source's within a tenth of a second (a cold start is 1 dB).
        # The first 10 ms must match to 20 dB.
        self.assertGreaterEqual(snr(wanted, joined[found:found + window]), 20)
        # A point 0.2 s later in the source.
        later = 2 * RATE + RATE // 5
        # Later sound must match to 40 dB.
        self.assertGreaterEqual(snr(original[later:later + window], joined[found + RATE // 5:found + RATE // 5 + window]), 40)

    # Scenario: a whole clip followed by a cut section is joined with MKVToolNix appending, in step with the sound, and the user is told about the start-up sound. A failure means the join is out of step or silent about it.
    def test_a_cut_section_joined_after_a_whole_clip_is_in_step_and_identical(self):
        # Join the 4 s clip and the second clip from 2 s, with no trim for the first.
        output, text = self.join([self.first, self.second], 'joined.mkv', trims=[{}, {'start': '2'}])
        # The output exists.
        self.assertTrue(output.exists(), text[-1500:])
        # MKVToolNix appends it.
        self.assertIn('Appending with MKVToolNix', text)
        # The FFmpeg stream copy path was not used.
        self.assertNotIn('FFmpeg stream copy', text)
        # The in-step check above.
        self.check_in_step(output, self.first, self.second)
        # The job says how many ms of decoder start-up sound is played while the previous picture is held.
        self.assertRegex(text, r'about \d+ ms of decoder start-up sound is played while the previous picture stays')

    # Scenario: the time the previous picture is held is no more than the pre-roll kept (80 ms plus one 20 ms packet plus 1.5 ms). A failure means the picture freezes too long at the join.
    def test_the_held_time_is_no_more_than_the_pre_roll_kept(self):
        # Same join as before.
        output, text = self.join([self.first, self.second], 'held.mkv', trims=[{}, {'start': '2'}])
        # Boundary times.
        picture, packet = self.section_facts(output)
        # The second picture starts less than that after 4.0 s.
        self.assertLess(picture - 4.0, 0.080 + 0.020 + 0.0015)
        # The kept sound starts before that picture (it is the pre-roll) and by no more than the same limit.
        self.assertGreater(picture - packet, 0)
        # The pre-roll is no longer than 80 ms plus one 20 ms packet plus 1.5 ms.
        self.assertLess(picture - packet, 0.080 + 0.020 + 0.0015)

    # Scenario: an MP4 join of two sections that carry Opus stays refused with a message naming Opus. A failure means a join that MP4 cannot hold properly is attempted.
    def test_mp4_joins_of_two_sections_with_opus_stay_refused(self):
        # Try the join to an MP4 name.
        output, text = self.join([self.first, self.second], 'refused.mp4', trims=[{}, {'start': '2'}])
        # No output exists.
        self.assertFalse(output.exists())
        # The message mentions Opus.
        self.assertIn('Opus', text)

    # Scenario: one cut section saved as MP4 keeps its start, so a single clip is allowed. A failure means MP4 output of a single cut is refused or has no Opus sound.
    def test_one_cut_section_saved_as_mp4_keeps_its_start(self):
        # Join with one source, trimmed 2 to 4 s, to MP4.
        output, text = self.join([self.second], 'single.mp4', trims=[{'start': '2', 'end': '4'}])
        # Skip when this machine's FFmpeg cannot write MP4 with Opus (the output is missing).
        if not output.exists():
            # Report the skip with the end of the output.
            self.skipTest('this Mac\'s FFmpeg did not write the MP4: ' + text[-300:])
        # The file exists.
        self.assertTrue(output.exists())
        # Read its streams with ffprobe as JSON.
        movie = json.loads(media.run('ffprobe', '-v', 'error', '-show_streams', '-of', 'json', output))
        # One stream must be Opus.
        self.assertTrue(any(s.get('codec_name') == 'opus' for s in movie['streams']))


# Test for a missing tool: no MKVToolNix means a clear refusal, not a bad file.
class WithoutMkvToolNixTests(Base):
    # Scenario: with the MKVToolNix lookup returning None, cutting Opus sound is refused with a message that says it needs MKVToolNix. A failure means a damaged file could be written.
    def test_a_cut_of_opus_sound_is_refused_when_mkvtoolnix_is_missing(self):
        # A 6 s Opus clip.
        source = make_opus(self.folder / 'cutonly.mkv', 3, 6)
        # Pretend mkvmerge is not installed.
        with patch.object(worker, 'mkv_tool_path', return_value=None):
            # The cut must raise ValueError with that message.
            with self.assertRaisesRegex(ValueError, 'needs MKVToolNix'):
                # Try to cut 2 to 4 s.
                worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4), self.folder / 'no-tools')


# Tests with H.264 access-unit delimiters (aud=1), which MKVToolNix may alter: the cut must keep the video unchanged or refuse in words.
class DelimiterTests(Base):
    # Scenario: a cut of a clip with delimiters keeps video packets byte for byte and the sound correct. A failure means the video is changed by the cut or the sound is off.
    def test_a_cut_of_opus_with_h264_delimiters_keeps_the_video_unchanged(self):
        # A clip written with H.264 delimiters.
        source = make_opus(self.folder / 'aud-cut.mkv', 0, 6, video_params='aud=1')
        # Cut 2 to 4 s.
        section, movie = worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4),
                                               self.folder / 'cut-aud')
        # Sound and picture start together.
        self.assertLess(abs(first_sound_time(section) - first_picture_time(section)), 0.0015)
        # Decode both.
        heard, original = decoded(section), decoded(source)
        # Best match within 48 samples for a 10 ms window.
        best = max(range(0, 49), key=lambda place: snr(original[2 * RATE + 4800:2 * RATE + 5280],
                                                        heard[place + 4800:place + 5280]))
        # The shift is at most 48 samples.
        self.assertLessEqual(best, 48)
        # The match is at least 35 dB.
        self.assertGreaterEqual(snr(original[2 * RATE + 4800:2 * RATE + 5280], heard[best + 4800:best + 5280]), 35)
        # The video packets are the source's own, with their delimiters (trim_join_clip compares every hash).
        # The cut section still has delimiters.
        self.assertTrue(worker.non_picture_unit_bytes(section, 0, 'h264', 'delimiters'))

    # Scenario: a cut Opus join with delimiters whose first clip's sound ends on a whole packet is made by MKVToolNix told to copy packets unchanged, and verified (#454: MKVToolNix 104 only misplaces packets that carry end padding). A failure means the one route that works for this join has broken.
    def test_a_cut_opus_join_with_delimiters_is_made_by_mkvtoolnix_when_the_sound_ends_on_a_whole_packet(self):
        # First clip with delimiters and sound that ends exactly on a packet (3.9935 s is 191688 samples).
        first = make_opus(self.folder / 'aud0w.mkv', 0, 4, video_params='aud=1', sound_seconds='3.9935')
        # Second clip with delimiters.
        second = make_opus(self.folder / 'aud1w.mkv', 1, 6, video_params='aud=1')
        # Precondition: no end padding on the first clip (#454: MKVToolNix 104 copy mode changes end-padded packets).
        self.assertEqual(last_sound_padding(first), 0)
        # Join with the second clip cut from 2 s.
        output, text = self.join([first, second], 'audw.mkv', trims=[{}, {'start': '2'}])
        # The join was written.
        self.assertTrue(output.exists(), text + self.errors)
        # It was verified, by MKVToolNix run again in copy-unchanged mode.
        self.assertIn('Joined and verified 2 clip(s)', text)
        self.assertIn('run again told to copy packets unchanged', text)
        # FFmpeg's append was not used.
        self.assertNotIn('FFmpeg stream copy', text)
        # The pictures are clip 1's all, then clip 2's after the cut (25 pictures a second, 2 s is 50 pictures).
        self.assertEqual(media.picture_hashes(output), media.picture_hashes(first) + media.picture_hashes(second)[50:])

    # Scenario: a cut Opus join with delimiters whose first clip ends in padded sound cannot be made correctly by any route here, so it is refused in plain words naming the cut clip and the cause, saves nothing, and never claims FFmpeg is being tried (#454). A failure means a misplaced file is saved, or the user is told something untrue.
    def test_a_cut_opus_join_whose_clip_ends_in_padded_sound_is_refused_in_words_not_misplaced(self):
        # First clip with delimiters and the default sound, which ends partway through a packet.
        first = make_opus(self.folder / 'aud0.mkv', 0, 4, video_params='aud=1')
        # Second clip with delimiters.
        second = make_opus(self.folder / 'aud1.mkv', 1, 6, video_params='aud=1')
        # An FFmpeg that writes no end padding cannot show the fault.
        if last_sound_padding(first) == 0:
            # Reported as a skip.
            self.skipTest('this FFmpeg writes no end padding')
        # Whether the installed MKVToolNix has the fault.
        broken = copy_mode_changes_padded_sound(first, self.folder)
        # Join with the second clip cut from 2 s.
        output, text = self.join([first, second], 'aud.mkv', trims=[{}, {'start': '2'}])
        # With the fault the join stops.
        if broken:
            # Nothing written and nothing called verified.
            self.assertFalse(output.exists())
            self.assertNotIn('Joined and verified', text)
            # The refusal says nothing was joined, why, and which clip.
            self.assertIn('Nothing was joined', self.errors)
            self.assertIn('copy every packet unchanged', self.errors)
            self.assertIn('clip 2 (aud1.mkv)', self.errors)
            # The copy-unchanged run is not made: MKVToolNix appended once, not twice (#468).
            self.assertEqual(text.count('Appending with MKVToolNix'), 1)
            # The refusal says that run was not tried.
            self.assertIn('was not tried', self.errors)
            # No false line saying FFmpeg is tried.
            self.assertNotIn('Trying FFmpeg stream copy', text)
            self.assertNotIn('Appending with FFmpeg stream copy', text)
        # A fixed MKVToolNix makes the join.
        else:
            # It is verified and the pictures are in order.
            self.assertIn('Joined and verified 2 clip(s)', text)
            self.assertEqual(media.picture_hashes(output),
                             media.picture_hashes(first) + media.picture_hashes(second)[50:])


# The late-start message for non-Opus sound: the worker tells how late the sound starts after the picture, and the number must be true.
class LateStartLineTests(Base):
    # Scenario: an MP3 clip is cut and the stated delay matches the measured gap within 1 ms. A failure means the message tells the user a wrong number.
    def test_the_line_for_other_sound_matches_the_measured_gap(self):
        # Skip when no MP3 encoder exists.
        if not media.has_encoder('libmp3lame'):
            # Reported as a skip.
            self.skipTest('no MP3 encoder')
        # A 6 s MP3 clip.
        source = make_opus(self.folder / 'mp3.mkv', 4, 6, codec='libmp3lame')
        # Collect the progress lines.
        lines = []
        # Replace the progress function so its lines are gathered.
        with patch.object(worker, 'progress', lambda line, *a, **k: lines.append(line)):
            # Cut 2 to 4 s.
            section, _ = worker.trim_join_clip(source, worker.join_probe(source), Fraction(2), Fraction(4),
                                               self.folder / 'cut-mp3')
        # Keep only the lines that talk about when the sound starts.
        said = [line for line in lines if 'sound starts' in line]
        # If the job did not need such a line, skip.
        if not said:
            # Report the skip.
            self.skipTest('no late line was needed for this clip')
        # The number in milliseconds after 'sound starts '.
        stated = float(said[0].split('sound starts ')[1].split(' ms')[0])
        # The real gap in milliseconds from ffprobe.
        measured = (first_sound_time(section) - first_picture_time(section)) * 1000
        # They agree within 1 ms.
        self.assertAlmostEqual(stated, measured, delta=1.0)


# Helper: the holes in a stream of a joined file, in ms: each place where a packet starts later than the one before it ends.
def stream_holes(path, stream):
    """[(time the earlier packet ends, hole in ms)] for every hole above 1 ms."""
    # Packet start times and lengths, as exact numbers.
    rows = media.run('ffprobe', '-v', 'error', '-select_streams', stream, '-show_entries', 'packet=pts_time,duration_time',
                     '-of', 'csv=p=0', path).decode().split()
    # Sorted (start, length) pairs.
    packets = sorted((Fraction(row.split(',')[0]), Fraction(row.split(',')[1] or 0)) for row in rows)
    # A hole is a start later than the previous end by more than a millisecond.
    return [(float(packets[i - 1][0] + packets[i - 1][1]), float(packets[i][0] - packets[i - 1][0] - packets[i - 1][1]) * 1000)
            for i in range(1, len(packets)) if packets[i][0] - packets[i - 1][0] - packets[i - 1][1] > Fraction(1, 1000)]


# Scenario: a join whose FIRST clip is cut partway through its Opus sound (#467). The cut raises that track's codec delay
# to the pre-roll, and MKVToolNix appends the next clip after the latest block end, so the next clip used to land 80 to
# 190 ms late. A failure means a later clip's sound and pictures are out of step, or the join is refused.
class FirstSectionCutTests(Base):
    # Helper: join a cut first clip with whole later clips and return the output path; fails the test when nothing was written.
    def cut_join(self, frame_ms, start, lengths, name):
        # The clips: the first is 6 s, the others as given.
        clips = [make_opus(self.folder / f'{name}-{n}.mkv', n, seconds, frame_ms) for n, seconds in enumerate(lengths)]
        # Cut the first clip only.
        output, text = self.join(clips, f'{name}.mkv', trims=[{'start': start}] + [{}] * (len(clips) - 1))
        # The file must exist; the text and refusal say why not.
        self.assertTrue(output.exists(), text + self.errors)
        return output

    # Helper: no sound gap and no picture hole above 10 ms anywhere in the file.
    def assertNoBigHoles(self, output):
        # Check sound and pictures.
        for stream in ('a:0', 'v:0'):
            # Every hole must be under 10 ms.
            self.assertTrue(all(hole < 10 for _, hole in stream_holes(output, stream)), (stream, stream_holes(output, stream)))

    # 60 ms packets were refused with the wrong reason before the fix.
    def test_sixty_millisecond_packets_cut_at_three_seconds_join_without_holes(self):
        self.assertNoBigHoles(self.cut_join(60, '3', [6, 4], 'p60'))

    # 20 ms packets, cut at 2 s.
    def test_twenty_millisecond_packets_cut_at_two_seconds_join_without_holes(self):
        self.assertNoBigHoles(self.cut_join(20, '2', [6, 4], 'p20'))

    # Three clips: both joins are right, not just the first.
    def test_three_clips_with_the_first_cut_have_no_holes_at_either_join(self):
        self.assertNoBigHoles(self.cut_join(20, '2', [6, 4, 4], 'three'))

    # The second clip's sound plays with its own pictures (within 1 ms) when the file is decoded straight through.
    def test_the_second_clips_sound_is_in_step_with_its_pictures(self):
        output = self.cut_join(20, '2', [6, 4], 'step')
        # Where the second clip starts in the file: its first picture, the 101st of 4 s after the first section's 4 s.
        joined = decoded(output, by_time=True)
        second = decoded(self.folder / 'step-1.mkv')
        # The second clip's picture start: the first picture after the first section's pictures.
        pictures = sorted(float(t.split(',')[0]) for t in media.run(
            'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0',
            output).decode().split())
        # The first section has 4 s of pictures (6 s clip cut at 2 s): 100 pictures.
        start = pictures[100]
        # A 10 ms window of the second clip's sound, taken from its 2nd second.
        window = RATE // 100
        wanted = second[2 * RATE:2 * RATE + window]
        # Where that sound should be if sound and picture agree.
        # The decoded list starts at the time of the first sound the decoder gives; the second clip's own sound starts at its own first picture time less its picture start.
        sound_origin = first_sound_time(output)
        expected = round((start + 2 + first_sound_time(self.folder / 'step-1.mkv') - first_picture_time(self.folder / 'step-1.mkv') - sound_origin) * RATE)
        # Search 5 ms either side for where it really is.
        found = max(range(expected - 240, expected + 241), key=lambda place: snr(wanted, joined[place:place + window]))
        # Within 1 ms (48 samples).
        self.assertLessEqual(abs(found - expected), 48)


# Scenario: append_pull_back, the pure rule for how far a later clip is pulled back (#467). No media files are needed.
class AppendPullBackTests(unittest.TestCase):
    # Sound ends 80 ms after the other tracks and the delay was raised by 80 ms: the whole raise is taken back.
    def test_the_full_raise_is_taken_back_when_the_sound_decides_the_append_point(self):
        self.assertEqual(worker.append_pull_back(1000, 1000, 80, 80), 80)

    # Sound ends 40 ms short of the other tracks: the raise only partly decides the append point.
    def test_part_of_the_raise_is_taken_back_when_the_sound_ends_40_ms_short(self):
        self.assertEqual(worker.append_pull_back(1040, 1000, 80, 80), 40)

    # Sound ends 200 ms short: the other tracks decide, nothing is taken back.
    def test_nothing_is_taken_back_when_the_sound_ends_200_ms_short(self):
        self.assertEqual(worker.append_pull_back(1200, 1000, 80, 80), 0)

    # No Opus track: nothing to take back.
    def test_nothing_is_taken_back_without_an_opus_track(self):
        self.assertEqual(worker.append_pull_back(1000, None, 80, 80), 0)

    # No other track: the sound alone decides, so the full raise.
    def test_the_full_raise_is_taken_back_when_there_is_no_other_track(self):
        self.assertEqual(worker.append_pull_back(None, 1000, 80, 80), 80)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
