# Join generated clips whose sections start by lossless re-compression, and compare the results with the sources.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for MKV exact starts (docs/plans/exact-starts.md 4.3 and section 5), made with the worker's own join.

Every joined file is compared with its sources: the number of pictures, the hash of every picture, the time of
every picture against its section's start, and every sound packet and its time. Nothing is played. The media
tests need FFmpeg with x265 and MKVToolNix and are skipped without them.
"""
# Fraction gives exact rational times, so picture and packet times are compared without floating-point rounding.
from fractions import Fraction
# io.StringIO captures the worker's printed output.
import io
# json encodes the job for the child worker process.
import json
# os gives environment and process-signal calls.
import os
# Path builds file paths.
from pathlib import Path
# shutil finds tools and removes folders.
import shutil
# signal names the stop signals sent to the worker.
import signal
# subprocess runs FFmpeg and the child worker.
import subprocess
# sys gives access to the import path and the Python executable.
import sys
# tempfile makes private working folders.
import tempfile
# time gives clocks and short sleeps.
import time
# unittest is the test framework.
import unittest
# patch replaces worker functions for one block.
from unittest.mock import patch

# Make src/ (the worker modules) and tests/ (media_fixtures) importable; the later insert ends up first on the path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path (it ends up first).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# exact_sections and lossless hold the exact-start logic under test; media_fixtures makes clips; remux_helper is the worker.
import exact_sections
# The lossless re-compression helpers.
import lossless
# The clip-making fixtures.
import media_fixtures as media
# The worker whose join is tested.
import remux_helper as worker

# Path of ffprobe if installed (None when missing); used to list stored packets.
FFPROBE = shutil.which('ffprobe')
# The media tests run only when x265, MKVToolNix's mkvmerge and ffprobe are all present.
READY = media.has_encoder('libx265') and bool(shutil.which('mkvmerge')) and bool(FFPROBE)
# A decode that takes longer than this has stalled.
LIMIT = 120


# Runs one external command and returns its standard output as bytes. Arguments are converted with str so Paths work.
# check=True raises CalledProcessError on a non-zero exit, and the timeout stops a stalled tool from hanging the test run.
def run(*arguments):
    # Run the command, raising on a non-zero exit, capturing output, and giving up after LIMIT seconds.
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True, timeout=LIMIT).stdout


# Builds one synthetic HEVC clip for a test (see the docstring for its layout). Inputs: output path, a seed that changes
# the colours and the noise (so two clips differ), pixel format, length, frame size, extra x265 settings, whether to add
# sound, and whether to space the pictures unevenly. Returns the path. Side effect: writes the file with FFmpeg.
def make(path, seed=0, pixels='yuv420p', seconds=4, size='320x180', extra='', sound=True, uneven=False):
    """An open-GOP HEVC clip at 25 pictures a second with B-frames, a keyframe every second and noise as sound.

    uneven spaces the pictures irregularly (a variable frame rate).
    """
    # Start of the FFmpeg command: a synthetic test picture (testsrc2) whose hue shifts with the seed.
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s={size}:r=25:d={seconds},hue=h={seed * 67 % 360}']
    # With sound, add a second synthetic input: seeded noise at 48 kHz, so each clip has distinct audio packets.
    if sound:
        # Add the second input: seeded noise as the sound.
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={seed + 3}:d={seconds}']
    # setpts moves every third picture 0.4 of a frame later, which makes the frame spacing uneven (variable frame rate).
    timing = ",setpts='(N+0.4*mod(N,3))/25/TB'" if uneven else ''
    # Video options: the pixel format and optional timing filter; for uneven clips keep the odd times (vfr, 1 ms time base, 90 kHz track timescale).
    command += ['-vf', f'format={pixels}{timing}', *(('-fps_mode', 'vfr', '-enc_time_base:v', '1/1000',
                                                     '-video_track_timescale', '90000') if uneven else ()),
                # x265 with hvc1 tag; keyint=25 gives a keyframe each second, scenecut=0 stops extra keyframes,
                # bframes=3 and open-gop=1 make the leading pictures that exact starts have to handle.
                '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                f'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1{extra}']
    # Encode the sound as mono AAC with perceptual noise substitution off, so the packets are predictable.
    if sound:
        # Encode the sound as mono AAC with noise substitution off.
        command += ['-c:a', 'aac', '-aac_pns', '0', '-ac', '1']
    # +bitexact keeps the encoder version out of the file, so output is the same from run to run.
    run(*command, '-fflags', '+bitexact', path)
    # Return a Path so callers can use / and .stem.
    return Path(path)


# Copies every stream of a clip into another container without re-encoding (the container follows the file extension).
# Inputs: source, destination path, extra output options, and options placed before the input (for example a display
# rotation). Returns the destination path. Side effect: writes the file with FFmpeg.
def copy(source, path, *options, before=()):
    # -map 0 takes every stream; -c copy leaves the compressed data untouched; +bitexact keeps output reproducible.
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *before, '-i', source, '-map', '0', '-c', 'copy', *options,
        '-fflags', '+bitexact', path)
    # Give back the new path.
    return Path(path)


# Decodes the first video stream and returns one (time, hash) pair per shown picture, so tests compare what a viewer sees.
# Inputs: file path and the pixel format to decode into. Output: list in display order.
def pictures(path, pixels):
    """[(time, hash)] of every picture FFmpeg decodes, in the order shown."""
    # framemd5 prints one line per frame with its time and an MD5; passthrough keeps every frame, no dropping or duplicating.
    listing = run(media.FFMPEG, '-v', 'error', '-nostdin', '-noautorotate', '-i', path, '-map', '0:V:0',
                  '-fps_mode', 'passthrough', '-pix_fmt', pixels, '-enc_time_base:v', 'demux', '-f', 'framemd5',
                  '-').decode()
    # The worker's lossless module parses that listing into (time, hash) pairs.
    return lossless.picture_hashes(listing)


# Returns FFmpeg's decode warnings for a file (empty text means a clean decode), minus one harmless FFmpeg 9.1 remark.
def decoding_complaints(path):
    """Everything FFmpeg warns about while decoding the file, except one remark that is not about the file: FFmpeg 9.1
    says "Discarding stream metadata 'X' because the stream is being re-encoded" for each tag of the INPUT that the null
    output does not keep (statistics such as DURATION, iTunes tags). It is about this decode command, not the file, and
    9.0.x does not print it (#362, group C). Every other line is still a complaint."""
    # Decode the whole file to the null muxer at warning level and keep what FFmpeg prints on standard error.
    text = subprocess.run([media.FFMPEG, '-v', 'warning', '-nostdin', '-i', str(path), '-fps_mode', 'passthrough',
                           '-enc_time_base:v', 'demux', '-f', 'null', '-'],
                          capture_output=True, text=True, timeout=LIMIT, check=True).stderr
    # Keep every line except the one known remark (both of its phrases must match to be dropped), then trim the ends.
    return '\n'.join(line for line in text.splitlines()
                     if "Discarding stream metadata '" not in line or 'because the stream is being re-encoded' not in line
                     ).strip()


# Runs the worker's join job in-process for the given clips and returns everything it printed. Each clip is a tuple
# (source, start, end); start and end are frame numbers (or seconds when times is true) or None. The job dict can be
# extended with extra keys. A SystemExit (the worker's way to fail) is turned into an AssertionError with the output tail.
def sections_joined(clips, output, job=None, times=False):
    """Run the worker's join. clips are (source, start frame or None, end frame or None). Returns its messages."""
    # Build one trim dict per clip, leaving out start or end when it is None or 0 (falsy values are skipped).
    trims = [{key: str(value) for key, value in (('start', start), ('end', end)) if value} for _, start, end in clips]
    # The job as the app would send it; the optional job argument is merged last so tests can override or add keys.
    job = {'sources': [str(clip[0]) for clip in clips], 'destination': str(output),
           'trims': [dict(trim, unit='seconds' if times else 'frames') for trim in trims], **(job or {})}
    # Silence the run log (no log file written), make failures print their stage and error, and capture stdout.
    with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
            patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure',
                                                               lambda stage, error: print(f'{stage}: {error}')), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        # run_join_job exits the process on failure, so catch SystemExit.
        try:
            # Run the join; it signals failure by exiting.
            worker.run_join_job(job)
        # Turn the exit into a test failure that shows the output.
        except SystemExit:
            # Show the last 3000 characters of output as the failure message; "from None" hides the SystemExit chain.
            raise AssertionError(printed.getvalue()[-3000:]) from None
    # Everything the join printed, for the tests to search.
    return printed.getvalue()


# Protects the main promise of exact starts in MKV (docs/plans/exact-starts.md): a joined section that starts on a
# non-keyframe is re-compressed losslessly, so every picture matches the source, times line up, and the sound packets
# are the source's own. A failure means a joined file shows wrong pictures, shifts sound against picture, or hides
# pictures. It needs FFmpeg with x265 and MKVToolNix, otherwise the whole class is skipped.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class JoinTests(unittest.TestCase):
    # Makes one temporary folder shared by every test in the class; addClassCleanup removes it when the class finishes.
    @classmethod
    def setUpClass(cls):
        # Create the folder object.
        folder = tempfile.TemporaryDirectory()
        # Register its cleanup so it runs even if a test fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep its path on the class.
        cls.folder = Path(folder.name)

    # Test helper: makes a subfolder holding two different clips and returns three clips (first, second, first again),
    # each in the container named in containers; the first is copied into that container when it is not MP4.
    def clips(self, name, containers=('.mp4', '.mov', '.mkv'), **options):
        """Two different pictures and sounds, the first also copied into each container."""
        # Subfolder for this test's files.
        base = self.folder / name
        # Create the clip folder.
        base.mkdir()
        # Two MP4 clips with seeds 0 and 1, so their pictures and sound differ.
        first, second = (make(base / f'{n}.mp4', n, **options) for n in range(2))
        # Return clip 1, 2 and 1 again, each converted to its container unless it is already .mp4.
        return [clip if extension == '.mp4' else copy(clip, base / f'{clip.stem}{extension}')
                for clip, extension in ((first, containers[0]), (second, containers[1]), (first, containers[2]))]

    # Test helper that does the full comparison: for each section, the joined pictures must equal the source's chosen
    # pictures (hashes), their times must follow the section's start, and the joined sound packets must be the source's own
    # packets at the right times. Then no picture may be hidden, no edit list may remain, and decoding must be clean.
    def check(self, output, clips, text, pixels='yuv420p', exact=True):
        """Compare the joined file with the chosen part of each source."""
        # Pictures of the joined file and its packet table (video and audio packets with times and hashes).
        found = pictures(output, pixels)
        # The joined file's packet table, as (video, sound) lists with times and hashes.
        joined = worker.read_clip_packets(output)
        # Running positions: how many pictures and sound packets of the joined file earlier sections used up.
        position, sound_position = 0, 0
        # FFmpeg shows the pictures of a file with the file's own start time taken off. The packet times of the sound are
        # raw, so the same start time is taken off them (#362, group G). On FFmpeg 9.0.x the joined file starts at zero,
        # on the FFmpeg route of 9.1 it starts 21 ms later, with the sound and the pictures moved together.
        start_time = Fraction(worker.probe(output)['format'].get('start_time') or 0)
        # One loop pass per joined section.
        for number, (source, start, end) in enumerate(clips):
            # Packet table of this section's source, and which stream index is video or audio.
            table = worker.read_clip_packets(source)
            # Stream index to type (video, audio, subtitle) for the source.
            kinds = {track['index']: track['codec_type'] for track in worker.probe(source)['streams']}
            # Index of the video stream (next() takes the first match).
            video = next(index for index, kind in kinds.items() if kind == 'video')
            # Shown pictures of the source, and its picture times in order.
            shown = pictures(source, pixels)
            # The source's picture times in order.
            times = sorted(packet['pts'] for packet in table[video])
            # Zero-based number of the first wanted picture (start frames are one-based; None means the first picture).
            first = (start or 1) - 1
            # Without an exact start the section begins at the keyframe at or before the chosen picture: find it.
            if not exact:
                # Without an exact start: find the keyframe at or before the chosen picture.
                first = max(i for i, t in enumerate(times) if i <= first
                            and next(p for p in table[video] if p['pts'] == t)['key'])
            # By default the section runs to the last picture of the source.
            last = len(shown)
            # With an end, ask the worker which packets are kept and take the picture after the last kept one.
            if end:
                # Ask the worker for the time the end picture falls at.
                _, until = worker.frame_range_times(table[video], None, worker.FrameNumber(end))
                # Ask which packets the plan keeps for that range.
                kept, _, _ = worker.plan_clip_trim(table, video, None, until)
                # The last kept picture's position, plus one, is the end of the section.
                last = max(i for i, t in enumerate(times) if t <= max(table[video][n]['pts'] for n in kept[video])) + 1
            # The source pictures expected, and the same number taken from the joined file at the running position.
            wanted = shown[first:last]
            # The joined pictures that belong to this section.
            got = found[position:position + len(wanted)]
            # Hash for hash, the joined pictures must equal the source pictures.
            self.assertEqual([digest for _, digest in got], [digest for _, digest in wanted],
                             f'pictures of section {number + 1}')
            # Times relative to the section's first picture must agree within 3 ms.
            for (at, _), (source_at, _) in zip(got, wanted):
                # Times relative to each section's first picture must agree within 3 ms.
                self.assertLess(abs((at - got[0][0]) - (source_at - wanted[0][0])), Fraction(3, 1000),
                                f'picture times of section {number + 1}')
            # The packet at the section's first picture places the sound.
            origin = got[0][0]
            # Check every audio track of the source.
            for index, kind in kinds.items():
                # Only audio tracks are checked here.
                if kind != 'audio':
                    # Skip other tracks.
                    continue
                # Source packets of this audio track, one AAC frame (1024 samples at 48 kHz) as a time length.
                track = table[index]
                # One AAC frame as a time length.
                frame = Fraction(1024, 48000)
                # Time of the first wanted picture, and of the first picture after the section (None at the end).
                zero = times[first]
                # The first picture after the section, or None when the section runs to the end.
                after = times[last] if last < len(times) else None
                # A section from the clip's first picture keeps all the sound before it.
                within = [i for i, p in enumerate(track) if (not first or p['pts'] >= zero)
                          and (after is None or p['pts'] + p['duration'] / 2 < after)]
                # A section that starts later also keeps the one packet before the start, which overlaps it.
                if first and within[0]:
                    # Add the packet before the start, which overlaps it.
                    within.insert(0, within[0] - 1)
                # The joined file's sound packets for this section, taken from the running position.
                written = joined[1][sound_position:sound_position + len(within)]
                # The packet data must be the source's own, byte for byte (hash compare).
                self.assertEqual([p['hash'] for p in written], [track[i]['hash'] for i in within],
                                 f'sound packets of section {number + 1}')
                # Each packet's time, shifted to the section's origin, must match within 4 ms.
                for packet, i in zip(written, within):
                    # Each sound packet's time, taken from the section origin, must match within 4 ms.
                    self.assertLess(abs((packet['pts'] - start_time - origin) - (track[i]['pts'] - zero)), Fraction(4, 1000),
                                    f'sound timing of section {number + 1}')
                # The first kept packet may begin at most one frame before the first picture.
                self.assertGreaterEqual(zero + frame, track[within[0]]['pts'])
                # Advance the running sound position.
                sound_position += len(within)
            # Advance the running picture position.
            position += len(wanted)
        # No leftover pictures: the joined file holds exactly the chosen sections.
        self.assertEqual(len(found), position, 'number of pictures')
        # Likewise for sound, when the output has any audio.
        if any(track['codec_type'] == 'audio' for track in worker.probe(output)['streams']):
            # The same number of sound packets as expected.
            self.assertEqual(len(joined[1]), sound_position, 'number of sound packets')
        # Nothing is hidden: every stored picture is decoded and shown.
        # List the flags of every stored video packet; a D flag means "discard" (decoded but not shown).
        stored = run(FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=flags', '-of',
                     'csv=p=0', output).decode().split()
        # Stored packet count equals shown picture count.
        self.assertEqual(len(stored), len(found))
        # No packet carries the discard flag.
        self.assertFalse([flags for flags in stored if 'D' in flags])
        # No edit list hides pictures either.
        self.assertFalse(worker.picture_edits(output))
        # And FFmpeg decodes the file without complaint.
        self.assertEqual(decoding_complaints(output), '')

    # Test helper: asserts the worker said "exact" for exactly `count` sections and never reported a failed check.
    def exact(self, text, count):
        # The success sentence appears once per exactly started section.
        self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), count,
                         text[-3000:])
        # Neither wording of a failed check may appear.
        self.assertNotIn('the exact start was checked and FAILED', text)
        # Neither failure wording may appear.
        self.assertNotIn('was checked and FAILED', text)

    # Scenario: 8-bit and 10-bit clips from MP4, MOV and MKV, three sections with exact starts. Failure means exact starts
    # break for a pixel depth or for a source container.
    def test_8_bit_and_10_bit_from_mp4_mov_and_mkv(self):
        # Run the whole scenario once per pixel format.
        for pixels in ('yuv420p', 'yuv420p10le'):
            # subTest labels the failure with the pixel format.
            with self.subTest(pixels=pixels):
                # Three clips in three containers (the folder name is the pixel format).
                first, second, third = self.clips(pixels, pixels=pixels)
                # Sections: from picture 13, 40 to 83, and 62 to 90 (none starts on a keyframe).
                chosen = [(first, 13, None), (second, 40, 83), (third, 62, 90)]
                # Output path for this pixel format.
                output = self.folder / pixels / 'joined.mkv'
                # Join, then require three exact starts and a full comparison.
                text = sections_joined(chosen, output)
                # Expect three exact starts.
                self.exact(text, 3)
                # Compare the joined file with its sources.
                self.check(output, chosen, text, pixels)

    # Scenario: a joined file is itself used as a source, whole and cut inside and after its re-compressed pictures.
    # Failure means a re-compressed file cannot be a clean input to a later join.
    def test_a_joined_file_can_be_joined_again(self):
        # Clips in MKV, MP4 and MKV form.
        first, second, _ = self.clips('again', containers=('.mkv', '.mp4', '.mkv'))
        # Output path of the first join.
        output = self.folder / 'again' / 'joined.mkv'
        # First join: two exact starts.
        self.exact(sections_joined([(first, 13, 70), (second, 38, None)], output), 2)
        # The new file's own track description still matches its sources.
        self.assertEqual(worker.join_track_signature(worker.join_probe(output)['streams'][0]),
                         worker.join_track_signature(worker.join_probe(first)['streams'][0]))
        # Whole, with an original; and cut inside the pictures that were re-compressed, and after them.
        again = self.folder / 'again' / 'twice.mkv'
        # Five sections: the joined file whole, an original, the joined file cut early, another clip, the joined file cut later.
        chosen = [(output, None, None), (first, None, None), (output, 5, 60), (second, 3, None), (output, 20, None)]
        # Join the joined file with other clips, expect three exact starts, and compare everything.
        text = sections_joined(chosen, again)
        # Expect three exact starts (the whole sections need none).
        self.exact(text, 3)
        # Compare the joined file with its sources.
        self.check(again, chosen, text)

    # Scenario: clips whose picture times are uneven (variable frame rate). Failure means exact starts assume a constant
    # frame rate and mis-time or mis-pick pictures.
    def test_a_variable_frame_rate(self):
        # Own folder.
        base = self.folder / 'vfr'
        # Create the folder.
        base.mkdir()
        # One uneven MP4 clip and one uneven clip copied into MKV.
        first = make(base / '0.mp4', 0, uneven=True)
        # The second clip is copied into Matroska.
        second = copy(make(base / '1.mp4', 1, uneven=True), base / '1.mkv')
        # Sanity check of the fixture: more than one distinct gap between pictures proves the rate really varies.
        times = [at for at, _ in pictures(first, 'yuv420p')]
        # More than one distinct gap between pictures.
        self.assertGreater(len({later - earlier for earlier, later in zip(times, times[1:])}), 1)
        # Two sections, both starting off a keyframe.
        chosen = [(first, 14, 70), (second, 33, None)]
        # Output path.
        output = base / 'joined.mkv'
        # Join.
        text = sections_joined(chosen, output)
        # Both exact, and every picture, time and packet matches.
        self.exact(text, 2)
        # Compare the joined file with its sources.
        self.check(output, chosen, text)

    # Scenario: sources carrying a 90 degree display rotation, with and without a mirror flip, from MP4 and MKV. Failure
    # means the join loses how the picture is meant to be turned, so it plays sideways or the wrong way round.
    def test_a_turned_and_mirrored_copy_keeps_its_orientation(self):
        # Own folder and one upright source.
        base = self.folder / 'turned'
        # Create the folder.
        base.mkdir()
        # One upright source clip.
        upright = make(base / '0.mp4', 0)
        # Two variants: turned only, and turned plus mirrored (-display_rotation and -display_hflip set before the input).
        for name, options in (('turned', ('-display_rotation', '90')),
                              ('mirrored', ('-display_rotation', '90', '-display_hflip'))):
            # Each variant is tried as an MP4 and as an MKV source.
            for extension in ('.mp4', '.mkv'):
                # Name the case in a failure.
                with self.subTest(name=name, source=extension):
                    # Copy the upright clip with the orientation written into the container.
                    source = copy(upright, base / f'{name}{extension}.mp4', before=options)
                    # For the MKV variant, copy that into Matroska as well.
                    if extension == '.mkv':
                        # Convert the MP4 into Matroska.
                        source = copy(source, base / f'{name}-from.mkv')
                    # The worker's own reading of the orientation; it must not be plain "upright", or the test proves nothing.
                    wanted = worker.video_orientation(worker.probe(source)['streams'][0])
                    # The orientation must be a real turn.
                    self.assertNotEqual(wanted, 'upright')
                    # Three sections of the same source.
                    chosen = [(source, 13, None), (source, 5, 40), (source, 60, None)]
                    # Output path.
                    output = base / f'{name}{extension}-joined.mkv'
                    # One file may not be next to itself.
                    chosen = [chosen[0], (copy(source, base / f'{name}{extension}-b{source.suffix}'), 5, 40),
                              chosen[2]]
                    # Join, expect three exact starts, compare, then require the same orientation in the output.
                    text = sections_joined(chosen, output)
                    # Expect three exact starts.
                    self.exact(text, 3)
                    # Compare the joined file with its sources.
                    self.check(output, chosen, text)
                    # The output must keep the same orientation.
                    self.assertEqual(worker.video_orientation(worker.probe(output)['streams'][0]), wanted)

    # Scenario: keyframes that already repeat their parameter sets (repeat-headers=1). Failure means the worker assumes
    # the setup data is stored only once and mishandles in-band headers.
    def test_keyframes_that_already_carry_their_setup_data(self):
        # Three MKV clips made with repeat-headers and no encoder info text.
        first, second, _ = self.clips('inband', containers=('.mkv', '.mkv', '.mkv'),
                                      extra=':repeat-headers=1:info=0')
        # Two sections.
        chosen = [(first, 40, None), (second, 13, 60)]
        # Output path.
        output = self.folder / 'inband' / 'joined.mkv'
        # Join.
        text = sections_joined(chosen, output)
        # Two exact starts, and a full comparison.
        self.exact(text, 2)
        # Compare the joined file with its sources.
        self.check(output, chosen, text)

    # Scenario: a clip with no sound track, and a join of only one section. Failure means the sound code assumes audio
    # exists, or a single-section join behaves differently.
    def test_without_sound_and_a_single_section(self):
        # Folder for this case.
        base = self.folder / 'silent'
        # Create it.
        base.mkdir()
        # A video-only source.
        source = make(base / '0.mp4', 0, sound=False)
        # One section from picture 40.
        chosen = [(source, 40, None)]
        # Output path.
        output = base / 'one.mkv'
        # Join.
        text = sections_joined(chosen, output)
        # One exact start and a full comparison.
        self.exact(text, 1)
        # Compare the joined file with its sources.
        self.check(output, chosen, text)

    # Scenario: sources with a subtitle cue and two chapters each; the sections start part way in. Failure means the
    # chapters or subtitles stay at their old times instead of following the chosen first picture of each section.
    def test_chapters_and_subtitles_follow_the_chosen_picture(self):
        # Folder for this case.
        base = self.folder / 'text'
        # Create it.
        base.mkdir()
        # Two MKV sources made from the clips with one cue and two chapters added by the fixture helper (times in ms).
        sources = [media.add_text(make(base / f'{n}.mp4', n), base / f'{n}.mkv', cues=((2200, 2600, f'cue {n}'),),
                                  chapters=((0, 2000, f'first {n}'), (2000, 4000, f'second {n}')))
                   for n in range(2)]
        # Output path.
        output = base / 'joined.mkv'
        # Start the first source at picture 38 and the second at picture 13.
        text = sections_joined([(sources[0], 38, None), (sources[1], 13, None)], output)
        # Two exact starts.
        self.exact(text, 2)
        # Probe the joined file for its streams and chapters.
        movie = worker.probe(output)
        # Track order must be video, sound, subtitles.
        self.assertEqual([track['codec_type'] for track in movie['streams']], ['video', 'audio', 'subtitle'])
        # Subtitle packets of the joined file (stream index 2).
        subtitles = worker.read_clip_packets(output)[2]
        # The first section starts at 1.48 s of its clip; the second at 0.48 s, after a first of 2.52 s.
        # Real cues last longer than 0.1 s; shorter packets are empty gap markers and are ignored.
        shown = [packet for packet in subtitles if packet['duration'] > Fraction(1, 10)]
        # Exactly two real cues.
        self.assertEqual(len(shown), 2)
        # First cue: 2.2 s in the clip minus the 1.48 s start gives 0.72 s, within 5 ms.
        self.assertLess(abs(shown[0]['pts'] - Fraction('0.72')), Fraction(5, 1000))
        # Time at which the second section's first picture is shown in the joined file.
        second = pictures(output, 'yuv420p')[63][0]
        # Second cue: 2.2 s minus 0.48 s is 1.72 s after that point.
        self.assertLess(abs(shown[1]['pts'] - (second + Fraction('1.72'))), Fraction(5, 1000))
        # Chapter titles and start times of the joined file.
        titles = [(chapter['tags']['title'], float(chapter['start_time'])) for chapter in movie['chapters']]
        # The chapter titles are in order.
        self.assertEqual([title for title, _ in titles], ['first 0', 'second 0', 'first 1', 'second 1'])
        # Expected starts: 0, the second chapter 0.52 s later, then the second section's chapters (within 50 ms).
        for (_, at), wanted in zip(titles, (0, 0.52, float(second), float(second) + 1.52)):
            # Each chapter starts where expected, within 50 ms.
            self.assertAlmostEqual(at, wanted, delta=0.05)

    # Scenario: the first clip's sound is AC-3 and the join converts sound (convertAudioTo=0). Failure means a picture
    # in the joined file differs from the source, whichever route (exact, or joined again from keyframes) was taken.
    def test_converted_sound_never_leaves_a_wrong_picture(self):
        # MKVToolNix does not append every join with converted sound packet for packet. Where it cannot, the join is
        # made again from the keyframes and says so; either way each picture is the source's.
        base = self.folder / 'converted'
        # Create the folder.
        base.mkdir()
        # The second clip, in MP4 form.
        other = make(base / '1.mp4', 1)
        # The first clip's path in Matroska form.
        first = base / '0.mkv'
        # Copy the video of clip 0 and re-encode its sound to AC-3 into an MKV.
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', make(base / '0.mp4', 0), '-c:v', 'copy', '-c:a',
            'ac3', first)
        # Output path.
        output = base / 'joined.mkv'
        # Join with sound converted (convertAudioTo is 0).
        text = sections_joined([(first, 13, None), (other, 13, None)], output, {'convertAudioTo': 0})
        # Did the worker fall back to joining again from the keyframes?
        again = 'The join with exact starts was checked and FAILED' in text
        # After a fall-back the sections start at their keyframes (picture 0); otherwise exactly at picture 13 (index 12).
        start = 0 if again else 12
        # Expected pictures: from the keyframe or from picture 13, for both sections.
        wanted = pictures(first, 'yuv420p')[start:] + pictures(other, 'yuv420p')[start:]
        # Picture hashes must match whichever way the join went.
        self.assertEqual([digest for _, digest in pictures(output, 'yuv420p')], [digest for _, digest in wanted])
        # Decoding must be clean.
        self.assertEqual(decoding_complaints(output), '')

    # Scenario: PCM sound cannot be appended by MKVToolNix, so exact starts are unavailable. Failure means the worker
    # tries re-compressing anyway and wastes time or fails, or does not tell the person why the start is early.
    def test_sound_that_cannot_be_appended_starts_at_the_keyframe_at_once(self):
        # Folder for this case.
        base = self.folder / 'pcm'
        # Create it.
        base.mkdir()
        # Collects the two Matroska clips.
        clips = []
        # Make two MKV clips with the video copied and the sound converted to 16-bit PCM.
        for number in range(2):
            # Path of this clip.
            clips.append(base / f'{number}.mkv')
            # Copy the video and make the sound 16-bit PCM.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', make(base / f'{number}.mp4', number), '-c:v',
                'copy', '-c:a', 'pcm_s16le', clips[-1])
        # Output path.
        output = base / 'joined.mkv'
        # Join, the second from picture 13.
        text = sections_joined([(clips[0], None, None), (clips[1], 13, None)], output)
        # The explanatory message: the start is 12 frames early, at the keyframe.
        self.assertIn('An exact start in MKV is not available because MKVToolNix cannot append the PCM sound in this '
                      'join, so it starts 12 frame(s) early, at keyframe 1.', text)
        # It must decide at once: no re-compression and no second join.
        self.assertNotIn('re-compressing', text)
        # It must not say it is joining again.
        self.assertNotIn('Joining again', text)
        # 200 pictures: two whole clips (4 s at 25 per second each), because the second starts at its keyframe.
        self.assertEqual(len(pictures(output, 'yuv420p')), 200)
        # The same where the join converts to PCM, which is only known once that is chosen.
        other = base / 'ac3.mkv'
        # Make an AC-3 variant of the second clip.
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base / '1.mp4', '-c:v', 'copy', '-c:a', 'ac3', other)
        # Output path for the converting join.
        output = base / 'converted.mkv'
        # convertAudioTo=-1 asks the join to convert sound to PCM.
        text = sections_joined([(base / '0.mp4', None, None), (other, 13, None)], output,
                               {'convertAudioTo': -1, 'acceptedLosses': ['audio track 2: night-mode values (dynamic range) in clip 2']})
        # The reason for the PCM conversion is stated.
        self.assertIn('cannot append the PCM sound this join converts to', text)
        # And no re-compression is tried.
        self.assertNotIn('re-compressing', text)

    # Test helper: joins two clips where the second, asked to start at frame 13, must fall back to its keyframe because
    # of the given patches. Returns the worker's text. Failure inside means a leftover temporary file or a wrong result.
    def fallback(self, name, clips, patches=(), reason=None):
        """A join in which the second clip, started at frame 13, must start at its keyframe instead."""
        # Output path.
        output = clips[0].parent / f'{name}.mkv'
        # The second clip starts at picture 13.
        chosen = [(clips[0], None, None), (clips[1], 13, None)]
        # Switch the patches on by hand so they can be undone in the finally block, in reverse order.
        for each in patches:
            # Switch the patch on.
            each.start()
        try:
            # Join with the patches active.
            text = sections_joined(chosen, output)
        finally:
            # Undo the patches in reverse order.
            for each in reversed(patches):
                # Stop each patch.
                each.stop()
        # Unless a reason is given, the text must not claim an exact match.
        if reason is None:
            # No claim of an exact match when the start fell back to the keyframe.
            self.assertNotIn('match the original pictures exactly', text)
        else:
            # With a reason given, the text must carry that reason, so the person is told why the exact start was given up.
            self.assertIn(reason, text)
        # With exact=False the check expects the section to start at the keyframe.
        self.check(output, chosen, text, exact=False)
        # No temporary join working files may remain next to the clips.
        self.assertEqual(list(clips[0].parent.glob('.meedya-join-*')), [])
        # Return the worker's text.
        return text

    # Scenario: HDR10 clips and clips with timing hints and picture hashes. Failure means data carried on pictures is
    # lost by the re-compression, or hints that describe only the old pictures wrongly block an exact start.
    def test_pictures_that_carry_data_keep_it_and_start_exactly(self):
        # Folder for this case.
        base = self.folder / 'carried'
        # Create it.
        base.mkdir()
        # Timing hints and a picture hash on every picture.
        marked = []
        # Make two clips with hrd=1 (timing hints), a VBV (buffer) limit and hash=1 (an MD5 inside each picture).
        for number in range(2):
            # Remember the path.
            marked.append(base / f'marked-{number}.mp4')
            # Make a clip with timing hints (HRD) and picture hashes in each picture.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                f'testsrc2=s=320x180:r=25:d=4,hue=h={number * 67}', '-vf', 'format=yuv420p', '-c:v', 'libx265',
                '-x265-params',
                'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1:hrd=1:vbv-maxrate=2000:'
                'vbv-bufsize=2000:hash=1', '-tag:v', 'hvc1', marked[-1])
        # HDR10: the mastering display and light levels sit on each keyframe.
        hdr = [make(base / f'hdr-{n}.mp4', n, 'yuv420p10le', extra=(
            ':colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:repeat-headers=1:max-cll=1000,400:'
            'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')) for n in range(2)]
        # The mastering display and light levels are copied onto the new pictures (P12), so the start is exact.
        text = sections_joined([(hdr[0], None, None), (hdr[1], 13, None)], base / 'hdr.mkv')
        # One exact start.
        self.exact(text, 1)
        # Compare the joined file with its sources, at 10 bits.
        self.check(base / 'hdr.mkv', [(hdr[0], None, None), (hdr[1], 13, None)], text, 'yuv420p10le')
        # The forecast (what the app shows before running) must also predict re-compression of 13 frames.
        forecast = worker.forecast_start(hdr[1], worker.join_probe(hdr[1]), Fraction('0.48'), None, '.mkv', False)
        # Re-compression of 13 frames is forecast.
        self.assertEqual((forecast['method'], forecast['frames']), ('recompress', 13))
        # Timing hints and picture hashes describe only the old compressed pictures, so they do not stand in the way.
        output = base / 'hints.mkv'
        # Two clips, the second from picture 13.
        chosen = [(marked[0], None, None), (marked[1], 13, None)]
        # One exact start.
        self.exact(sections_joined(chosen, output), 1)
        # Compare the joined file with its sources.
        self.check(output, chosen, '')

    # Scenario: the reference hash of the first re-compressed picture is replaced by zeros. Failure means a mismatching
    # re-compression is accepted as exact instead of falling back to the keyframe.
    def test_a_picture_that_is_not_identical_starts_at_the_keyframe(self):
        # Two clips from the shared helper.
        clips = self.clips('changed')[:2]
        # Keep the real function.
        real = lossless.reference_hashes

        # Wrapper that returns the real hashes with the first one replaced by 32 zeros (an impossible MD5).
        def changed(*arguments):
            # The first hash is zeroed; the rest are real.
            return ['0' * 32, *real(*arguments)[1:]]

        # Join with the patch active.
        text = self.fallback('changed', clips, [patch.object(lossless, 'reference_hashes', changed)])
        # The worker reports the failed check and the 12-frame early start.
        self.assertIn('was checked and FAILED (The re-compressed pictures are not identical to the source), so it starts '
                      '12 frame(s) early', text)

    # Scenario: the worker's picture check is made to raise ValueError. Failure means an unexpected error in the check
    # aborts the join instead of falling back to the keyframe.
    def test_a_section_that_fails_its_check_starts_at_the_keyframe(self):
        # Two clips.
        clips = self.clips('checked')[:2]
        # The picture check is made to raise.
        text = self.fallback('checked', clips, [patch.object(exact_sections, '_check_pictures',
                                                             side_effect=ValueError('injected'))])
        # The error text is carried into the message.
        self.assertIn('was checked and FAILED (injected)', text)

    # Scenario: no x265 encoder, an end before the next keyframe, and H.264 sources. Failure means the person gets no
    # reason, or the worker tries something it cannot do.
    def test_missing_tools_h264_and_an_early_end(self):
        # Two clips.
        clips = self.clips('tools')[:2]
        # Pretend x265 is missing.
        text = self.fallback('encoder', clips, [patch.object(worker, 'has_libx265', return_value=False)])
        # The reason is the missing tool.
        self.assertIn('needs FFmpeg with the x265 encoder and MKVToolNix', text)
        # Output path.
        output = clips[0].parent / 'early.mkv'
        # A section whose end (20) comes before its next keyframe (picture 26): nothing to re-compress into.
        text = sections_joined([(clips[0], None, None), (clips[1], 13, 20)], output)
        # The reason is the early end.
        self.assertIn('ends before its next keyframe', text)
        # Two H.264 clips from the shared fixture helper.
        h264 = [media.make_clip(clips[0].parent / f'h264-{n}.mp4', media.H264, n) for n in range(2)]
        # Join the H.264 clips.
        text = sections_joined([(h264[0], None, None), (h264[1], 13, None)], clips[0].parent / 'h264.mkv')
        # The reason is the wrongly decoded kind of H.264.
        self.assertIn('a kind of H.264 that common players decode wrongly', text)
        # No re-compression is tried.
        self.assertNotIn('re-compressing', text)

    # Scenario: one of three later steps fails once (append, verify, timing correction). Failure means the worker leaves a
    # bad file or gives up instead of joining again from the keyframes.
    def test_a_failure_after_the_cut_makes_the_join_again(self):
        # Two clips.
        clips = self.clips('again-fails')[:2]
        # Each worker function to break, with the error it raises the first time.
        for name, error in (('append_join_clips', RuntimeError('injected')), ('verify_join_output', OSError('injected')),
                            ('correct_join_timing', subprocess.CalledProcessError(2, 'mkvmerge'))):
            # Name the failing step in the result.
            with self.subTest(failing=name):
                # Keep the real function and a list of calls.
                real, calls = getattr(worker, name), []

                # Wrapper: fail on the first call only, so the second (repeat) join works normally.
                def failing(*arguments, **named):
                    # Record the call.
                    calls.append(arguments)
                    # Fail on the first call only.
                    if len(calls) == 1:
                        # Raise the prepared error.
                        raise error
                    # Later calls run the real function.
                    return real(*arguments, **named)

                # Join with the failing wrapper active.
                text = self.fallback(name, clips, [patch.object(worker, name, failing)], reason=str(error))
                # The worker names the failed check and says it joins again from the keyframes.
                self.assertIn('The join with exact starts was checked and FAILED', text)
                # It joins again from the keyframes.
                self.assertIn('Joining again with those sections starting at their keyframes', text)

    # Scenario: MKVToolNix is made to place the second clip's pictures 40 ms late. Failure means the worker does not
    # notice the shift, or corrects it more than once, or leaves pictures out of step with the sound.
    def test_misplaced_pictures_are_corrected_in_one_more_append(self):
        # Three clips.
        first, second, third = self.clips('shifted')
        # Keep the real measuring function, and a list of results.
        real, asked = exact_sections.measure_join_offsets, []

        # Wrapper that records every offset list the worker measures, then returns it unchanged.
        def measured(host, parts, output, movies):
            # Call the real measuring function.
            offsets = real(host, parts, output, movies)
            # Record its result.
            asked.append(offsets)
            # Pass it on unchanged.
            return offsets

        # MKVToolNix is made to place the second clip's pictures a picture late, as it was seen to do.
        real_append, appended = worker.append_join_clips, []

        # Wrapper around the real append: adds a 40 ms picture shift to the second clip on each call, and records the sync passed in.
        def append(sources, output, mkvmerge, movies, recorded=None, video_sync=None):
            # Record the sync value passed in.
            appended.append(video_sync)
            # First call: shift the second clip's pictures by 40 ms.
            sync = video_sync if video_sync else [0, 40, 0][:len(sources)]
            # On a repeat, add the same shift to the given values.
            if video_sync:
                # Add 40 ms to the second clip's value.
                sync = [value + extra for value, extra in zip(video_sync, [0, 40, 0])]
            # Call the real append with the shifted values.
            return real_append(sources, output, mkvmerge, movies, recorded, sync)

        # Three sections.
        chosen = [(first, 13, None), (second, 40, None), (third, 62, None)]
        # Output path.
        output = self.folder / 'shifted' / 'joined.mkv'
        # Apply both wrappers for the duration of the join.
        with patch.object(exact_sections, 'measure_join_offsets', measured), \
                patch.object(worker, 'append_join_clips', append):
            # Join with both wrappers active.
            text = sections_joined(chosen, output)
        # A millisecond is Matroska's rounding, and is left alone.
        # Only the second clip is over 2 ms off, and only one measurement is made.
        self.assertEqual([[value > 2 for value in offsets] for offsets in asked], [[False, True, False]])
        # First append with no sync, second with the measured shift taken off the second clip.
        self.assertEqual(appended, [None, [0, -asked[0][1], 0]])
        # The correction is announced.
        self.assertIn('Correcting where the pictures sit against the sound', text)
        # Three exact starts.
        self.exact(text, 3)
        # Compare the joined file with its sources.
        self.check(output, chosen, text)

    # Scenario: an AVI source. Failure means an unsupported format is accepted or fails without the clear message.
    def test_other_formats_are_not_joined(self):
        # Transport streams are joined since P37 (they are copied into a temporary MKV first); an AVI is not.
        base = self.folder / 'ts'
        # Create the folder.
        base.mkdir()
        # An AVI copy of the clip.
        source = copy(make(base / '0.mp4', 0), base / '0.avi')
        # The worker exits with the list of supported formats; sections_joined turns that into AssertionError.
        with self.assertRaisesRegex(AssertionError, 'Choose one or more MKV, MP4, M4V or MOV clips'):
            # The worker refuses an AVI with the list of formats.
            sections_joined([(source, 13, None)], base / 'joined.mkv')


# Protects Stop (plan section 4.8): when the person stops a join while x265 is encoding, the encoder process must end,
# the worker must exit with status 130 and say nothing was saved, and no file or process may be left behind. A failure
# means a stopped job keeps burning CPU or leaves half-written files.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class StopTests(unittest.TestCase):
    """Stop while x265 is encoding: the encoder must end and nothing may be left (4.8)."""

    # Scenario: a 12 s Full HD clip with one 290-frame group, joined from picture 2 in a separate worker process, which
    # is sent SIGTERM once its x265 child is running. A failure means the stop does not reach the encoder.
    def test_stop_during_encoding_ends_the_encoder_and_leaves_nothing(self):
        # Temporary folder (resolved, since macOS /var is a link).
        with tempfile.TemporaryDirectory() as held:
            # The resolved path of the temporary folder.
            folder = Path(held).resolve()
            # The long source.
            source = folder / 'long.mp4'
            # One group of pictures, so that nearly all of it has to be encoded again.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=25:d=12',
                '-vf', 'format=yuv420p', '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params',
                'log-level=none:keyint=290:min-keyint=290:scenecut=0', '-tag:v', 'hvc1', source)
            # Private HOME for the worker and an empty output folder.
            home = folder / 'home'
            # The output folder.
            out = folder / 'out'
            # Create the private home folder.
            home.mkdir()
            # Create the output folder.
            out.mkdir()
            # The job: start at picture 2, so most of the group is re-encoded.
            job = {'sources': [str(source)], 'destination': str(out / 'joined.mkv'),
                   'trims': [{'start': '2', 'unit': 'frames'}]}
            # The worker script run as a real child process, with its output sent to a file.
            script = Path(worker.__file__)
            # File that receives the worker's printed text.
            printed = folder / 'printed.txt'
            # Open it for writing.
            with printed.open('w') as log:
                # start_new_session puts it in its own process group so the test can find and kill every child.
                process = subprocess.Popen([sys.executable, '-B', str(script), '--join', json.dumps(job)],
                                           stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, HOME=str(home)),
                                           start_new_session=True)
            try:
                # Wait (up to LIMIT seconds) until an x265 FFmpeg child appears in the worker's process group.
                encoder, deadline = None, time.monotonic() + LIMIT
                # Loop until the encoder is found, time runs out, or the worker ends.
                while encoder is None and time.monotonic() < deadline and process.poll() is None:
                    # Look for an FFmpeg x265 process in the worker's process group.
                    found = subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid), '-f', 'c:v libx265'],
                                           capture_output=True, text=True).stdout.split()
                    # The first process id found, or None.
                    encoder = int(found[0]) if found else None
                    # Poll every 50 ms.
                    time.sleep(0.05)
                # The encoder must have been seen; otherwise show what the worker printed.
                self.assertIsNotNone(encoder, printed.read_text()[-2000:])
                # Give it half a second of real encoding, then send the polite stop signal.
                time.sleep(0.5)
                # Send SIGTERM, the stop signal the app uses.
                os.kill(process.pid, signal.SIGTERM)
                # Wait up to 60 seconds for the worker to end and take its exit status.
                status = process.wait(timeout=60)
            finally:
                # Safety net: never leave the worker running after the test, even on a failure.
                if process.poll() is None:
                    # Kill the whole group.
                    os.killpg(process.pid, signal.SIGKILL)
                    # Collect the exit status.
                    process.wait()
            # 130 is the worker's exit status for "stopped by the person".
            self.assertEqual(status, 130, printed.read_text()[-2000:])
            # The worker says nothing was saved.
            self.assertIn('Stopped at your request. Nothing was saved.', printed.read_text())
            # Signal 0 only tests existence: the encoder process must be gone (ProcessLookupError).
            with self.assertRaises(ProcessLookupError):
                # Signal 0 only checks that the process exists; it must be gone.
                os.kill(encoder, 0)
            # No process at all remains in the worker's process group.
            self.assertEqual(subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid)],
                                            capture_output=True).stdout, b'')
            # And the output folder is empty: no half-written file.
            self.assertEqual(list(out.iterdir()), [])


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
