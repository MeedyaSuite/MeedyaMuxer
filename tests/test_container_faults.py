# Check remux, join and metadata faults that showed up between containers.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests with small generated files. Each is skipped when its media tools are missing."""
# Fraction does exact rational arithmetic (frame rates and durations) without rounding errors.
from fractions import Fraction
# io.StringIO captures what the worker prints in the join test.
import io
# Path handles file locations portably.
from pathlib import Path
# shutil.which finds FFmpeg and MKVToolNix on the PATH.
import shutil
# struct packs and unpacks binary values for the hand-built media files in later tests.
import struct
# subprocess runs ffmpeg, ffprobe and mkvmerge.
import subprocess
# sys lets us extend the import path and replace stdout.
import sys
# tempfile makes a scratch folder per test.
import tempfile
# unittest is the standard test framework.
import unittest
# patch replaces worker functions so no real logs, tools or output are involved.
from unittest.mock import patch

# Make the application source importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Make the tests folder importable for the fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Checks files the way Apple's own tools read them.
import apple_check
# Shared helpers for building small media files.
import media_fixtures as media
# The worker module under test.
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed; the generated-file tests are skipped otherwise.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Named colours, so that MP4 and MOV can record the picture's range.
# FFmpeg options that tag the picture as BT.709 and 8-bit 4:2:0 H.264, so MP4 and MOV can record the colour range.
PICTURE = ('-vf', 'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
           '-c:v', 'libx264')
# FFmpeg input: a generated 160x120, 25 frames per second, 1 second test video.
VIDEO = ('-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=1')
# FFmpeg input: a generated 1 second, 48 kHz sine tone.
SOUND = ('-f', 'lavfi', '-i', 'sine=d=1:r=48000')


# Returns True when this FFmpeg lists an encoder called name (so encoder-specific tests can be skipped).
# Runs ffmpeg -encoders once and looks for the name between spaces.
def has_encoder(name):
    # False when FFmpeg is missing; otherwise search the encoder listing.
    return bool(FFMPEG) and f' {name} ' in subprocess.run(
        ('ffmpeg', '-hide_banner', '-encoders'), capture_output=True, text=True).stdout


# Skip all tests of this class (and its subclasses) when FFmpeg is missing.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
# Base class for tests that generate real media files in a scratch folder deleted after each test.
# Protects nothing itself; it gives the container-fault tests below one place to make files.
class GeneratedFileTests(unittest.TestCase):
    # Runs before each test.
    def setUp(self):
        # A new temporary folder.
        folder = tempfile.TemporaryDirectory()
        # Arrange for it to be deleted when the test ends, even if it fails.
        self.addCleanup(folder.cleanup)
        # Its path, used by the tests.
        self.folder = Path(folder.name)

    # Runs ffmpeg with the given arguments to make a file called name in the scratch folder; returns its path.
    # raises CalledProcessError if FFmpeg fails.
    def make(self, name, *arguments):
        # Output path.
        target = self.folder / name
        # Quiet, non-interactive, overwrite; every argument is turned into text (arguments may be Paths or numbers).
        subprocess.run(('ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str, arguments), str(target)),
                       check=True, capture_output=True)
        # Return the new file.
        return target


# Protects raw AV1 (an .obu stream with no container): it must be copied into MKV and MP4.
class RawAv1Tests(GeneratedFileTests):
    # Skip when no AV1 encoder is installed.
    @unittest.skipUnless(has_encoder('libsvtav1'), 'No AV1 encoder')
    # Scenario: make a raw AV1 stream, then copy it to MKV and MP4. Failure means raw AV1 input cannot be wrapped.
    def test_raw_av1_is_copied_and_verified(self):
        # Make a one second raw AV1 file with the SVT-AV1 encoder at a fast preset.
        source = self.make('raw.obu', *VIDEO, '-c:v', 'libsvtav1', '-preset', '12', '-f', 'obu')
        # Try both containers.
        for extension in ('.mkv', '.mp4'):
            # Name the failing extension.
            with self.subTest(extension=extension):
                # Output path.
                output = self.folder / f'copy{extension}'
                # Copy without remuxing choices, ignoring progress.
                worker.copy_plain(source, output, lambda _: None)
                # The output exists.
                self.assertTrue(output.is_file())


# Protects the early refusal of Opus audio in MOV, which cannot hold it.
class OpusMovTests(unittest.TestCase):
    # Scenario: a description of an MKV with an Opus track. Failure means the job would start and fail late, or MP4 and MKV be refused wrongly.
    def test_mov_refuses_opus_before_any_work(self):
        # A fake FFprobe result: an MKV container with one Opus audio stream.
        movie = {'format': {'format_name': 'matroska,webm'},
                 'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'opus'}]}
        # MOV must raise a RuntimeError with this message.
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus'):
            # Run the compatibility check for .mov.
            worker.check_mux_compatibility(movie, '.mov')
        # MP4 and MKV are fine.
        for extension in ('.mp4', '.mkv'):
            # The check must not raise.
            worker.check_mux_compatibility(movie, extension)


# Protects the same rule on a real file: the refusal happens when planning, before any output exists.
class OpusRemuxTests(GeneratedFileTests):
    # Skip without an Opus encoder.
    @unittest.skipUnless(has_encoder('libopus'), 'No Opus encoder')
    # Scenario: remux an Opus MKV to MOV (refused, no output file) then to MP4 (works). Failure means partial output or a wrong refusal.
    def test_opus_is_refused_for_mov_at_planning(self):
        # Make a one second MKV with Opus sound.
        source = self.make('opus.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'libopus')
        # The MOV output path.
        output = self.folder / 'opus.mov'
        # The remux must raise with the exact advice.
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus with FFmpeg. Use MP4 or MKV.'):
            # Try the remux.
            worker.remux(source, output, lambda _: None)
        # No output was left behind.
        self.assertFalse(output.exists())
        # MP4 works.
        worker.remux(source, self.folder / 'opus.mp4', lambda _: None)


# Protects verification of PCM audio channel layouts: only plain mono and stereo may lose their name.
class PlainPcmLayoutTests(unittest.TestCase):
    # Builds a fake FFprobe result with one PCM track in the container, with the layout name if given.
    def movie(self, container, layout, channels):
        # The track; the disposition (flags) is empty.
        track = {'index': 0, 'codec_type': 'audio', 'codec_name': 'pcm_s16le', 'channels': channels,
                 'disposition': {}}
        # Only set a layout name when one is given.
        if layout:
            # Record it.
            track['channel_layout'] = layout
        # Return the movie description.
        return {'format': {'format_name': container}, 'streams': [track]}

    # Scenario: mono and stereo may go unnamed in MKV and MP4, but other layouts may not. Failure means a layout change is hidden or a normal file refused.
    def test_only_plain_mono_and_stereo_may_go_unnamed_in_mkv(self):
        # Mono has one channel, stereo two.
        for layout, channels in (('mono', 1), ('stereo', 2)):
            # MP4 records no name for one or two PCM channels either (#165).
            # Compare the original (an MP4) with an MKV or MP4 result that records no layout name.
            for container in ('matroska,webm', 'mov,mp4'):
                # This must not raise.
                worker.verify_metadata(self.movie('mov,mp4', layout, channels), self.movie(container, None, channels))
        # Layouts that must raise: a downmix or 5.1 in MKV, and a downmix in MP4.
        for layout, channels, container in (('downmix', 2, 'matroska,webm'), ('5.1', 6, 'matroska,webm'),
                                            ('downmix', 2, 'mov,mp4')):
            # Label each case, and expect a RuntimeError that mentions the channel layout.
            with self.subTest(layout=layout, container=container), \
                    self.assertRaisesRegex(RuntimeError, 'channel layout'):
                # Verify the same way.
                worker.verify_metadata(self.movie('mov,mp4', layout, channels),
                                       self.movie(container, None, channels))


# Protects an AC-3 track whose Matroska header names no layout (a Dutch or Hebrew track in a UHD Blu-ray remux): MP4 names it from the sound itself.
class UnnamedCodedLayoutTests(unittest.TestCase):
    # A fake FFprobe result with one coded audio track.
    def movie(self, container, codec, layout, channels):
        track = {'index': 0, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels, 'disposition': {}}
        if layout:
            track['channel_layout'] = layout
        return {'format': {'format_name': container}, 'streams': [track]}

    # Scenario: unnamed 6-channel AC-3 in MKV, named 5.1(side) in MP4, is accepted; a different channel count or an unrelated codec is not.
    def test_unnamed_ac3_may_gain_a_name_but_nothing_else_changes(self):
        # The job that failed with "Track 27 changed its channel layout".
        worker.verify_metadata(self.movie('matroska,webm', 'ac3', None, 6), self.movie('mov,mp4', 'ac3', '5.1(side)', 6))
        worker.verify_metadata(self.movie('matroska,webm', 'eac3', 'unknown', 6), self.movie('mov,mp4', 'eac3', '5.1(side)', 6))
        # A named layout that changed is still refused.
        with self.assertRaisesRegex(RuntimeError, 'channel layout'):
            worker.verify_metadata(self.movie('matroska,webm', 'ac3', '5.1(side)', 6), self.movie('mov,mp4', 'ac3', '5.1', 6))
        # A codec outside the coded surround family is still refused.
        with self.assertRaisesRegex(RuntimeError, 'channel layout'):
            worker.verify_metadata(self.movie('matroska,webm', 'flac', None, 6), self.movie('mov,mp4', 'flac', '5.1', 6))


# Protects converting PCM sound in a MOV to MKV, where mono and stereo must still work.
class PcmRemuxTests(GeneratedFileTests):
    # Scenario: make a MOV with 24-bit PCM sound and remux it to MKV. Failure means PCM sources fail.
    def test_mono_and_stereo_pcm_mov_become_mkv(self):
        # Mono and stereo.
        for channels in (1, 2):
            # Label by channel count.
            with self.subTest(channels=channels):
                # Make the MOV with 24-bit little-endian PCM sound, the given channel count and bit-exact output.
                source = self.make(f'pcm{channels}.mov', *VIDEO, *SOUND, *PICTURE, '-c:a', 'pcm_s24le',
                                   '-ac', channels, '-fflags', '+bitexact')
                # MKV output path.
                output = self.folder / f'pcm{channels}.mkv'
                # Remux, ignoring progress.
                worker.remux(source, output, lambda _: None)
                # The output exists.
                self.assertTrue(output.is_file())


# Protects how the hearing-impaired and captions flags are compared between containers.
class HearingImpairedFlagTests(unittest.TestCase):
    # Builds a fake FFprobe result with one subtitle track; flags are its disposition. brand is the MP4/MOV brand.
    def movie(self, container, brand=None, **flags):
        # One mov_text subtitle track whose flags are the given disposition.
        track = {'index': 0, 'codec_type': 'subtitle', 'codec_name': 'mov_text', 'disposition': flags}
        # The container name and its brand tag (empty when no brand).
        return {'format': {'format_name': container, 'tags': {'major_brand': brand} if brand else {}},
                'streams': [track]}

    # Scenario: MKV, MP4 and MOV describe hearing impaired differently (captions flag in QuickTime). Failure means a valid conversion is reported as a metadata loss.
    def test_captions_counts_as_hearing_impaired_only_where_the_container_says_so(self):
        # MKV: hearing impaired set.
        mkv = self.movie('matroska,webm', hearing_impaired=1, captions=0)
        # MP4: both flags set.
        mp4 = self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)
        # MOV (brand qt): hearing impaired set only.
        mov = self.movie('mov,mp4', 'qt  ', hearing_impaired=1, captions=0)
        # Compare each plausible pair.
        for before, after in ((mkv, mp4), (mp4, mkv), (mp4, mov), (mov, mp4)):
            # None may raise.
            worker.verify_metadata(before, after)

    # Scenario: real flag changes still fail. Failure means a lost or changed flag goes unnoticed.
    def test_other_flag_changes_still_fail(self):
        # Pairs of (before, after) with a different flag.
        cases = (
            (self.movie('matroska,webm', hearing_impaired=1, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=0, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=0, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=1, captions=0, forced=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1, forced=0)),
            (self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=0)),
        )
        # Check each pair.
        for before, after in cases:
            # Each must raise a RuntimeError mentioning disposition.
            with self.assertRaisesRegex(RuntimeError, 'disposition'):
                # Run the verification.
                worker.verify_metadata(before, after)


# Protects the real remux of a hearing-impaired subtitle through MP4 and MOV.
class HearingImpairedRemuxTests(GeneratedFileTests):
    # Scenario: a subtitle flagged forced and hearing impaired survives MKV to MP4 to MOV to MP4. Failure means the flags are lost.
    def test_marked_subtitle_survives_mp4_and_mov(self):
        # Path of a subtitle file.
        words = self.folder / 'words.srt'
        # Write a one-line SRT subtitle.
        words.write_text('1\n00:00:00,200 --> 00:00:00,800\n[door slams]\n', encoding='utf-8')
        # Make an MKV with video, sound and that subtitle, flagged forced and hearing impaired, language English.
        source = self.make('marked.mkv', *VIDEO, *SOUND, '-i', words, *PICTURE, '-c:a', 'aac', '-c:s', 'srt',
                           '-disposition:s:0', 'forced+hearing_impaired', '-metadata:s:s:0', 'language=eng')
        # First remux to MP4.
        first = self.folder / 'first.mp4'
        # Run it.
        worker.remux(source, first, lambda _: None)
        # Then MP4 to MOV, then MOV to MP4.
        for name, origin in (('second.mov', first), ('third.mp4', self.folder / 'second.mov')):
            # The output path.
            output = self.folder / name
            # Remux.
            worker.remux(origin, output, lambda _: None)
            # The third stream (index 2) is the subtitle; read its flags.
            flags = worker.probe(output)['streams'][2]['disposition']
            # Both flags are 1; the name shows which step failed.
            self.assertEqual((flags['hearing_impaired'], flags['forced']), (1, 1), name)


# Protects reading the recording date from the creation_time tag.
class RecordedDateTests(unittest.TestCase):
    # Scenario: only one clean date is accepted and shown in UTC. Failure means wrong or ambiguous dates are written to files.
    def test_reads_one_date_in_utc(self):
        # Builds a fake FFprobe result with that creation time.
        def movie(value):
            # Return it.
            return {'format': {'tags': {'creation_time': value}}}

        # A UTC time with fractional seconds becomes whole seconds with Z.
        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07.000000Z')), '2019-03-04T05:06:07Z')
        # An offset of +01:00 is converted to UTC (04:06:07).
        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07+01:00')),
                         '2019-03-04T04:06:07Z')
        # An empty value, text and two dates joined by a semicolon give no date.
        for value in ('', 'yesterday', '2019-03-04T05:06:07Z;2020-01-01T00:00:00Z'):
            # Each returns None.
            self.assertIsNone(worker.recorded_date(movie(value)))


# Skip without mkvmerge.
@unittest.skipUnless(shutil.which('mkvmerge'), 'MKVToolNix is not installed')
# Protects the dating of joined files: a join adds no date of its own and keeps the first clip's date.
class JoinDateTests(GeneratedFileTests):
    # Joins two clips with the given extension. dated says whether the clips carry a date; merge False hides mkvmerge to force the FFmpeg path.
    # Returns the joined file's creation_time (or None).
    def join(self, extension, dated, merge=True):
        # An MP4 join of several clips is saved only with AAC sound: drift cannot yet be measured for other sound.
        # Make a one second MKV draft, with AAC for MP4 and AC-3 otherwise.
        draft = self.make(f'draft-{extension[1:]}-{dated}-{merge}.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a',
                          'aac' if extension == '.mp4' else 'ac3')
        # Two clip names derived from the draft.
        clips = [draft.with_name(f'{name}-{draft.name}') for name in ('one', 'two')]
        # Clips written by MKVToolNix join with it again, which is the route that dated the file.
        # Make each clip with mkvmerge.
        for clip in clips:
            # Give it a fixed date or none at all.
            subprocess.run(('mkvmerge', '-q', *(('--date', '2019-03-04T05:06:07Z') if dated else ('--no-date',)),
                            '-o', str(clip), str(draft)), check=True, capture_output=True)
        # The joined output path.
        output = self.folder / f'joined-{dated}-{merge}{extension}'
        # Keep the real find_tool to call it from the stand-in.
        finder = worker.find_tool
        # Replace the log start and close with stubs, make find_tool report mkvmerge as missing when merge is False, and capture printed text.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'find_tool', side_effect=lambda name, places:
                             None if name == 'mkvmerge' and not merge else finder(name, places)), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the join job.
            worker.run_join_job({'sources': list(map(str, clips)), 'destination': str(output)})
        # The text 'FFmpeg stream copy' appears only when mkvmerge was not used.
        self.assertEqual('FFmpeg stream copy' in printed.getvalue(), not merge)
        # Return the joined file's creation time.
        return worker.probe(output)['format'].get('tags', {}).get('creation_time')

    # Scenario: undated clips give an undated join, for MKV (both ways) and MP4. Failure means a date is made up.
    def test_a_join_adds_no_date(self):
        # Cases of extension and mkvmerge availability.
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            # Label the case.
            with self.subTest(extension=extension, merge=merge):
                # The creation time must be None.
                self.assertIsNone(self.join(extension, False, merge))

    # Scenario: dated clips give a join dated like the first clip. Failure means the date is lost.
    def test_a_join_keeps_the_first_clips_date(self):
        # Cases of extension and mkvmerge availability.
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            # Label the case.
            with self.subTest(extension=extension, merge=merge):
                # The date starts with the clip date.
                self.assertTrue(self.join(extension, True, merge).startswith('2019-03-04T05:06:07'))


# Protects cover pictures: they and their names must survive every remux and not appear as extra video.
class CoverArtTests(GeneratedFileTests):
    # Makes an MKV with two attached pictures and returns (movie, [front bytes, small bytes]).
    def source(self):
        # A JPEG front cover.
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        # A PNG small cover.
        small = self.make('small.png', '-f', 'lavfi', '-i', 'testsrc2=s=60x60', '-frames:v', '1')
        # MKV with both pictures attached, each with MIME type and file name; the first also has a title.
        movie = self.make('covers.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac',
                          '-attach', front, '-metadata:s:t:0', 'mimetype=image/jpeg',
                          '-metadata:s:t:0', 'filename=cover.jpg', '-metadata:s:t:0', 'title=Front cover',
                          '-attach', small, '-metadata:s:t:1', 'mimetype=image/png',
                          '-metadata:s:t:1', 'filename=small_cover.png')
        # Return the file and the original picture bytes for comparison.
        return movie, [front.read_bytes(), small.read_bytes()]

    # Checks that output holds exactly those pictures with the same names and no extra video or details tag.
    def check(self, output, pictures):
        # The streams flagged as attached pictures.
        covers = [stream for stream in worker.probe(output)['streams'] if stream['disposition'].get('attached_pic')]
        # The picture bytes match, in order.
        self.assertEqual([worker.picture_bytes(output, stream['index']) for stream in covers], pictures)
        # The user tags (file name and title) of each.
        tags = [worker.user_tags(stream) for stream in covers]
        # The names and the title survive.
        self.assertEqual([(entry.get('filename'), entry.get('title')) for entry in tags],
                         [('cover.jpg', 'Front cover'), ('small_cover.png', None)])
        # Only one real video track remains.
        self.assertEqual(len(worker.video_track_streams(worker.probe(output))), 1)
        # No internal cover details label was written as a file tag.
        self.assertNotIn(worker.library.COVER_DETAILS_LABEL, worker.probe(output)['format'].get('tags', {}))

    # Scenario: remux to MKV, MP4 and MOV. Failure means a cover is lost, changed, renamed or turned into video.
    def test_cover_art_and_its_names_survive_every_remux(self):
        # Make the source.
        source, pictures = self.source()
        # Each output container.
        for extension in ('.mkv', '.mp4', '.mov'):
            # Label the case.
            with self.subTest(extension=extension):
                # Output path.
                output = self.folder / f'out{extension}'
                # Remux.
                worker.remux(source, output, lambda _: None)
                # Check the result.
                self.check(output, pictures)

    
    # Scenario: remux to MP4 first, then from that MP4 to MP4, MOV and MKV. Failure means covers are lost on the second hop.
    def test_cover_art_returns_from_mp4(self):
        # Make the source and keep the original picture bytes.
        source, pictures = self.source()
        # Path of the intermediate MP4.
        middle = self.folder / 'middle.mp4'
        # First hop: MKV to MP4.
        worker.remux(source, middle, lambda _: None)
        # Each second-hop container.
        for extension in ('.mp4', '.mov', '.mkv'):
            # Output path.
            output = self.folder / f'again{extension}'
            # Second hop from the MP4.
            worker.remux(middle, output, lambda _: None)
            # Check pictures and names.
            self.check(output, pictures)

    # Scenario: exporting audio only (M4A) keeps the one cover and its file name. Failure means album art loses its name.
    def test_audio_export_keeps_the_name_of_a_single_cover(self):
        # A JPEG cover.
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        # MKV with that cover attached as cover.jpg.
        source = self.make('one.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-attach', front,
                           '-metadata:s:t:0', 'mimetype=image/jpeg', '-metadata:s:t:0', 'filename=cover.jpg')
        # Paths of the MP4 and the M4A.
        middle, output = self.folder / 'one.mp4', self.folder / 'one.m4a'
        # Remux to MP4.
        worker.remux(source, middle, lambda _: None)
        # Export the audio from it.
        worker.export_audio(middle, output, lambda _: None)
        # The single video stream in the M4A is the cover; unpacking fails if there are zero or several.
        cover, = [stream for stream in worker.probe(output)['streams'] if stream['codec_type'] == 'video']
        # The file name is kept.
        self.assertEqual(worker.user_tags(cover)['filename'], 'cover.jpg')
        # The picture bytes are unchanged.
        self.assertEqual(worker.picture_bytes(output, cover['index']), front.read_bytes())

    # Scenario: a WebP cover (which MP4 cannot hold) is no longer refused at planning; it is converted after approval (D-131). Failure means such files are wrongly refused.
    def test_a_cover_mp4_cannot_hold_is_converted_not_refused(self):   # D-131: it is listed and approved instead
        # A fake FFprobe result: MKV with one video stream flagged as an attached picture, in WebP.
        movie = {'format': {'format_name': 'matroska,webm'}, 'streams': [
            {'index': 0, 'codec_type': 'video', 'codec_name': 'webp', 'disposition': {'attached_pic': 1}}]}
        # The MP4 check no longer refuses it.
        worker.check_mux_compatibility(movie, '.mp4')   # no longer refused here: remux converts it after approval
        # MKV accepts it too.
        worker.check_mux_compatibility(movie, '.mkv')
        # The worker reports it as a conversion for MP4.
        self.assertTrue(worker.converts_cover(movie['streams'][0], '.mp4'))


# Protects covers through a library package (a folder with the media, sidecar posters and a record): names, order and one-time recording of details.
class CoverPackageTests(GeneratedFileTests):
    # Makes an MP4 with count covers (1 or 2) and returns (path, their original bytes).
    def source(self, count):
        # A JPEG front cover.
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        # A PNG small cover.
        small = self.make('small.png', '-f', 'lavfi', '-i', 'testsrc2=s=60x60', '-frames:v', '1')
        # Options attaching the front cover with name and title.
        attached = ('-attach', front, '-metadata:s:t:0', 'mimetype=image/jpeg',
                    '-metadata:s:t:0', 'filename=cover.jpg', '-metadata:s:t:0', 'title=Front cover')
        # With two covers...
        if count == 2:
            # ...also attach the small one.
            attached += ('-attach', small, '-metadata:s:t:1', 'mimetype=image/png',
                         '-metadata:s:t:1', 'filename=small_cover.png')
        # Make an MKV with those attachments.
        movie = self.make(f'covers{count}.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', *attached)
        # The MP4 path.
        source = self.folder / f'covers{count}.mp4'
        # Remux the MKV to MP4.
        worker.remux(movie, source, lambda _: None)
        # Return the MP4 and the first count picture byte strings.
        return source, [front.read_bytes(), small.read_bytes()][:count]

    # The steps the queue takes for a library package.
    # Builds a package for source in the given extension and returns the packaged file. artwork maps poster names to bytes.
    def package(self, source, extension, artwork=None):
        # A working folder named after the source and extension.
        work = source.parent / f'{source.stem}-{extension[1:]}'
        # Create it.
        work.mkdir()
        # Where the remuxed file goes.
        target = work / (source.stem + extension)
        # Remux with sorted tracks.
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        # Read the record (details) embedded in the source or target.
        record = worker.library.from_embedded(source if source.suffix == extension else target, worker.probe,
                                              shutil.which('mkvextract'))
        # MKV packaging needs MKVToolNix; other types need none.
        tools = worker.matroska_package_tools() if extension == '.mkv' else None
        # The folder to package into.
        folder = work / 'package'
        # Copy the artwork dict so the caller's is not changed.
        artwork = dict(artwork or {})
        # Create the package with those tools; MP4 and MOV use a fast-start layout.
        worker.library.package(target, folder, record, worker.probe, artwork, matroska_tools=tools,
                               faststart=None if tools else worker.layout_step(True))
        # The packaged media file.
        packaged = folder / target.name
        # Write the title and cover details back into the packaged file.
        worker.keep_recording_details(source, packaged, lambda _: None, title=worker.new_title(source, record),
                                      cover=artwork.get('poster.jpg') or artwork.get('poster.png'))
        # Return the packaged file.
        return packaged

    # Returns ([picture bytes], [file names]) for every attached picture of a file.
    def covers(self, path):
        # Streams flagged as attached pictures.
        streams = [s for s in worker.probe(path)['streams'] if s['disposition'].get('attached_pic')]
        # The bytes of each.
        return ([worker.picture_bytes(path, s['index']) for s in streams],
                # The file name tag of each.
                [worker.user_tags(s).get('filename') for s in streams])

    # Asserts the cover details record is held once and not duplicated as a plain tag.
    def check_record_stays_out_of_tags(self, path):
        # MKV files...
        if path.suffix == '.mkv':
            # ...must not contain a COVER_ATTACHMENTS tag (spaces treated as underscores, upper case).
            self.assertNotIn(b'COVER_ATTACHMENTS', path.read_bytes().upper().replace(b' ', b'_'))
        else:
            # Only the movie index counts. A rewritten file may keep an old index as unused space.
            # MP4 and MOV: open the file for reading bytes.
            with path.open('rb') as file:
                # Read only the movie index and re-encode it to bytes.
                index = worker.library.encode_boxes(worker.library.mp4_movie_index(file)[2])
            # The cover details label appears exactly once.
            self.assertEqual(index.count(worker.library.COVER_DETAILS_LABEL.encode()), 1)

    # Scenario: a plain remux of a two-cover file to each container. Failure means the record is written twice or covers change.
    def test_a_later_remux_writes_the_cover_record_once(self):
        # Make the source with two covers.
        source, pictures = self.source(2)
        # Each container.
        for extension in ('.mp4', '.mov', '.mkv'):
            # Label the case.
            with self.subTest(extension=extension):
                # Output path.
                output = self.folder / f'later{extension}'
                # Remux.
                worker.remux(source, output, lambda _: None)
                # The record is not a plain tag.
                self.check_record_stays_out_of_tags(output)
                # The pictures are the same.
                self.assertEqual(self.covers(output)[0], pictures)

    # Scenario: exporting audio from a one-cover file. Failure means the cover record is written twice.
    def test_audio_export_writes_the_cover_record_once(self):
        # Make the source.
        source, _ = self.source(1)
        # Output M4A path.
        output = self.folder / 'sound.m4a'
        # Export the audio.
        worker.export_audio(source, output, lambda _: None)
        # The record is held once.
        self.check_record_stays_out_of_tags(output)

    
    # Scenario: packaging keeps names for one and two covers. Failure means cover names are lost in a library package.
    def test_named_covers_pass_through_a_library_package(self):
        # MP4 and MOV always run.
        extensions = ['.mp4', '.mov']
        # MKV only when all three MKVToolNix programs exist.
        if all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))):
            # Add MKV.
            extensions.append('.mkv')
        # One and two covers.
        for count in (1, 2):
            # Make the source.
            source, pictures = self.source(count)
            # Each container.
            for extension in extensions:
                # Label the case.
                with self.subTest(count=count, extension=extension):
                    # Package it.
                    packaged = self.package(source, extension)
                    # Pictures and names are unchanged.
                    self.assertEqual(self.covers(packaged),
                                     (pictures, ['cover.jpg', 'small_cover.png'][:count]))
                    # The record is held once.
                    self.check_record_stays_out_of_tags(packaged)

    
    # Scenario: a supplied poster goes first and every earlier picture stays, from MP4 and MKV sources. Failure means pictures are lost or reordered.
    def test_a_supplied_poster_goes_in_front_and_every_earlier_picture_stays(self):
        # Make the source with two covers.
        source, pictures = self.source(2)
        # The same recording as an MKV (the earlier file from the source helper).
        movie = source.with_suffix('.mkv')
        # Expected names of the earlier covers.
        names = ['cover.jpg', 'small_cover.png']
        # A JPEG poster named cover-2.jpg and a PNG poster named cover.png.
        for kind, name in (('jpg', 'cover-2.jpg'), ('png', 'cover.png')):
            # Make a colour-bars poster picture.
            poster = self.make(f'new.{kind}', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
            # From the MP4 source and the MKV source.
            for origin in (source, movie):
                # To MP4 and MOV.
                for extension in ('.mp4', '.mov'):
                    # Label the case.
                    with self.subTest(kind=kind, origin=origin.suffix, extension=extension):
                        # A working folder for this case.
                        work = self.folder / f'{kind}-{origin.suffix[1:]}-{extension[1:]}'
                        # Create it.
                        work.mkdir()
                        # Copy path.
                        copy = work / origin.name
                        # Copy the source so each case starts clean.
                        shutil.copy(origin, copy)
                        # Package with the poster.
                        packaged = self.package(copy, extension, {f'poster.{kind}': poster})
                        # Poster first, then the earlier pictures, with matching names.
                        self.assertEqual(self.covers(packaged), ([poster, *pictures], [name, *names]))
                        # Read the cover record.
                        record = worker.library.mp4_cover_details(packaged)
                        # The old front picture keeps its title. The new one has none.
                        # Titles are: none for the poster, 'Front cover' for the old front, none for the small one.
                        self.assertEqual([entry.get('title') for entry in record], [None, 'Front cover', None])
                        # The record is held once.
                        self.check_record_stays_out_of_tags(packaged)
                        # The kept picture also reaches a later MKV copy, with its name and title.
                        # A later MKV copy of the packaged file.
                        later = work / 'later.mkv'
                        # Remux it.
                        worker.remux(packaged, later, lambda _: None)
                        # Pictures and names reach the MKV.
                        self.assertEqual(self.covers(later), ([poster, *pictures], [name, *names]))
                        # Titles of the MKV's pictures.
                        titles = [worker.user_tags(s).get('title') for s in worker.probe(later)['streams']
                                  if s['disposition'].get('attached_pic')]
                        # Same titles.
                        self.assertEqual(titles, [None, 'Front cover', None])

    # Skip without MKVToolNix.
    @unittest.skipUnless(all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))),
                         'MKVToolNix is not installed')
    # Scenario: an MKV package swaps the earlier covers for the large poster and also writes it as a file beside (D-381). Failure means the old covers stay or the poster is not embedded.
    def test_an_mkv_package_swaps_the_covers_for_the_poster(self):
        # Make the source with two covers.
        source, pictures = self.source(2)
        # The MKV version.
        movie = source.with_suffix('.mkv')
        # A poster picture.
        poster = self.make('new.jpg', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
        # From the MP4 and the MKV.
        for origin in (source, movie):
            # Label the case.
            with self.subTest(origin=origin.suffix):
                # A working folder.
                work = self.folder / f'mkv-{origin.suffix[1:]}'
                # Create it.
                work.mkdir()
                # Copy path.
                copy = work / origin.name
                # Copy the source.
                shutil.copy(origin, copy)
                # Package as MKV with the poster.
                packaged = self.package(copy, '.mkv', {'poster.jpg': poster})
                # The large poster is the file's only cover now: it swapped the earlier covers (D-381).
                self.assertEqual(self.covers(packaged), ([poster], ['cover.jpg']))
                # The poster file beside the media has the original bytes.
                self.assertEqual((packaged.parent / f'{packaged.stem}-poster.jpg').read_bytes(), poster)

    # Scenario: a cover held second in the MP4 list moves to the front exactly once. Failure means covers duplicate or are lost.
    def test_a_poster_held_further_back_moves_to_the_front_once(self):
        # Make the source with two covers.
        source, pictures = self.source(2)
        # Read the metadata list (ilst) atoms from the MP4's movie index.
        items = list(worker.library.atoms(dict(worker.library.inspect_mp4(io.BytesIO(source.read_bytes()))[3])[b'ilst']))
        # Move the second picture to the front.
        changed = worker.library.with_front_cover(items, pictures[1])
        # Rebuild the list from the changed items.
        held = dict(worker.library.atoms(b''.join(worker.library.box(*item) for item in changed)))
        # The covers are now in reverse order.
        self.assertEqual([value[8:] for _, value in worker.library.atoms(held[b'covr'])], pictures[::-1])
        # Make a stream copy with video and sound only.
        output = self.make('moved.mp4', '-i', source, '-map', '0:v:0', '-map', '0:a', '-c', 'copy')
        # Read the cover details of the source.
        details = worker.library.mp4_cover_details(source)
        # Write the reversed covers and details to the output.
        worker.library.write_mp4_covers(output, pictures[::-1], details[::-1])
        # The checker accepts the result for that poster.
        worker.library.verify_cover_pictures(source, output, pictures[1])
        # The loss report does not list lost cover pictures.
        self.assertNotIn('cover pictures', worker.recording_details.lost(source, output, cover=pictures[1]))

    # Scenario: lost, replaced or renamed pictures are still caught. Failure means silent cover loss.
    def test_losing_an_earlier_picture_or_its_name_is_still_caught(self):
        # Make the source with two covers.
        source, pictures = self.source(2)
        # A new poster.
        poster = self.make('new.jpg', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
        # Details of the source covers.
        details = worker.library.mp4_cover_details(source)
        # Details of the new front picture.
        front = {'filename': 'cover-2.jpg', 'mimetype': 'image/jpeg'}
        # Four broken results: the second replaced, the first dropped, a name changed, a description removed.
        for name, written, kept in (
                ('replaced', [poster, pictures[1]], [front, details[1]]),
                ('dropped', [poster, pictures[0]], [front, details[0]]),
                ('renamed', [poster, *pictures], [front, details[0], {'filename': 'other.png'}]),
                ('undescribed', [poster, *pictures], [front, {'filename': 'cover.jpg'}, details[1]])):
            # Label the case.
            with self.subTest(name=name):
                # A plain copy leaves the movie index at the end, where the pictures can be rewritten.
                output = self.make(f'{name}.mp4', '-i', source, '-map', '0:v:0', '-map', '0:a', '-c', 'copy')
                # Write the broken cover list.
                worker.library.write_mp4_covers(output, written, kept)
                # Verification must raise ValueError about the cover.
                with self.assertRaisesRegex(ValueError, 'cover'):
                    # Verify.
                    worker.library.verify_cover_pictures(source, output, poster)
                # The detail loss report.
                lost = worker.recording_details.lost(source, output, cover=poster)
                # The names are reported lost.
                self.assertIn('cover picture names', lost)
                # The pictures are reported lost only in the replaced and dropped cases.
                self.assertEqual('cover pictures' in lost, name in ('replaced', 'dropped'))

    # Scenario: custom tags are compared one by one and named plainly. Failure means lost tags go unreported or extra tags are blamed.
    def test_custom_tags_are_compared_one_by_one_and_named_in_words(self):
        # Make the source with two covers.
        source, _ = self.source(2)
        # Path of the copy to write tags to.
        tagged = self.folder / 'tagged.mp4'
        # Copy the file.
        shutil.copy(source, tagged)
        # Probe the source.
        movie = worker.probe(source)
        # Read the record from the probe.
        record = worker.library.from_embedded(source, lambda _: movie)
        # Write the library record and dimensions as custom MP4 tags.
        worker.library.write_mp4(tagged, record, worker.library.dimensions(movie))
        # Shorthand for the module.
        details = worker.recording_details
        # Extra tags in the output are not losses, and the cover names are still found beside them.
        # No cover names are lost.
        self.assertNotIn('cover picture names', details.lost(source, tagged))
        # No custom tag is reported lost.
        self.assertFalse([name for name in details.lost(source, tagged) if 'custom tag' in name])
        # Reverse the roles: the tagged file is the original; the plain source lacks the tags.
        missing = details.lost(tagged, source)
        # Two custom tags.
        for label in ('Library Metadata', 'Video Resolution'):
            # Each is named in words with its namespace.
            self.assertIn(f'the custom tag “{label}” (org.meedyasuite.metadata)', missing)
        # Cover names are not reported lost.
        self.assertNotIn('cover picture names', missing)
        # A plain MP4 with no covers.
        plain = self.make('plain.mp4', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        # Losses from source to plain.
        missing = details.lost(source, plain)
        # Only the cover names and pictures are listed.
        self.assertEqual([name for name in missing if 'cover' in name], ['cover picture names', 'cover pictures'])
        # No internal separator text leaks into the names.
        self.assertNotIn('----', ' '.join(missing))

# Protects retitling of a movie: old titles go, other languages and other tags stay.
class RetitleTests(unittest.TestCase):
    # Scenario: build MP4 metadata boxes by hand with an old title in two languages, then retitle. Failure means the wrong titles are removed or other data lost.
    def test_earlier_titles_go_and_other_languages_stay(self):
        # Shorthand for the library module.
        library = worker.library
        # The box builders: one box, and many boxes joined.
        box, boxes = library.box, library.encode_boxes

        # Builds a QuickTime text list: a length, a language code and the text for each entry.
        def text(*entries):
            # struct.pack '>HH' writes two big-endian 16-bit numbers.
            return b''.join(struct.pack('>HH', len(value), language) + value for language, value in entries)

        # A 'keys' box with two named keys: title and other.
        keys = box(b'keys', bytes(4) + struct.pack('>I', 2) + box(b'mdta', b'title') + box(b'mdta', b'other'))
        # A list box with the title 'Old' and another value 'Kept'.
        listed = box(b'ilst', box(struct.pack('>I', 1), library.data('Old'))
                     + box(struct.pack('>I', 2), library.data('Kept')))
        # A handler box marking the metadata as keyed, then the keys and the list.
        keyed = box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + listed
        # A user data box with a title in two languages and a maker.
        user = boxes([(b'\xa9nam', text((0x15c7, b'Old'), (0x1a41, b'Ancien'))), (b'\xa9mak', text((0, b'Maker')))])
        # The movie holds both the keyed metadata and the user data.
        movie = [(b'meta', keyed), (b'udta', user)]
        # Retitle the movie to 'New'.
        changed = library.retitled_movie(movie, 'New')
        # Only the French title remains (the other language stays).
        self.assertEqual(library.movie_titles(changed), ['Ancien'])
        # The old title bytes are gone.
        self.assertNotIn(b'Old', boxes(changed))
        # The other languages, maker and other values stay.
        for value in (b'Ancien', b'Maker', b'Kept', b'other'):
            # Each must still be in the encoded boxes.
            self.assertIn(value, boxes(changed))


# Protects the metadata editor's title edit on real MOV and MP4 files.
class MetadataTitleTests(GeneratedFileTests):
    # Scenario: save a new title through the metadata editor. Failure means the old title remains or is duplicated.
    def test_an_edited_title_replaces_the_old_one(self):
        # MOV with plain tags, MOV and MP4 with keyed metadata tags.
        cases = (('plain.mov', ()), ('keyed.mov', ('-movflags', 'use_metadata_tags')),
                 ('keyed.mp4', ('-movflags', 'use_metadata_tags')))
        # For each case.
        for name, flags in cases:
            # Label the case.
            with self.subTest(name=name):
                # Make the source with the old title.
                source = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=Old title',
                                   *flags)
                # Probe the source.
                movie = worker.probe(source)
                # Read the record.
                record = worker.library.from_embedded(source, lambda _: movie)
                # Build the editor's document.
                document = worker.metadata_editor_document(source, movie, record)
                # Build the editor's track state.
                state = worker.track_editor_state(source, movie, document['tracks'])
                # Output folder.
                folder = self.folder / f'out-{name}'
                # Create it.
                folder.mkdir()
                # The edits: the document revision, the destination and a new title.
                edits = {'revision': document['revision'], 'destination': str(folder),
                         'fields': {'title': 'New title'}, 'tracks': {}}
                # Silence the completion prompt and printed output.
                with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
                    # Save through the editor.
                    worker.save_metadata_editor(source, record, document, edits, None, None, state)
                # Find the one saved file.
                output, = folder.glob(f'*/{name}')
                # The title tag is the new one.
                self.assertEqual(worker.probe(output)['format']['tags']['title'], 'New title')
                # The old title text is nowhere in the file.
                self.assertNotIn(b'Old title', output.read_bytes())

    # Scenario: a title looked up by the app is not put back or counted as lost. Failure means a retitled file is wrongly reverted or reported.
    def test_a_looked_up_title_is_not_put_back_or_counted_as_lost(self):
        # Plain and keyed metadata variants.
        for flags in ((), ('-movflags', 'use_metadata_tags')):
            # Label the case.
            with self.subTest(flags=flags):
                # A name that differs per variant.
                name = f'looked{len(flags)}.mov'
                # Make the source with a title and a quick-time model tag.
                source = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=Old title',
                                   '-metadata', 'com.apple.quicktime.model=Phone', *flags)
                # Output path.
                target = self.folder / f'remux-{name}'
                # Remux.
                worker.remux(source, target, lambda _: None)
                # Read the record from the source.
                record = worker.library.from_embedded(source, worker.probe)
                # Set the new title the way the app would after a lookup.
                record['title'] = 'New title'
                # Package folder.
                folder = self.folder / f'package-{name}'
                # Build the library package with fast start.
                worker.library.package(target, folder, record, worker.probe, faststart=worker.layout_step(True))
                # The packaged file.
                packaged = folder / target.name
                # Write the details back, with the title set the way the queue does.
                worker.keep_recording_details(source, packaged, lambda _: None,
                                              title=worker.new_title(source, record))
                # The title tag is the new one.
                self.assertEqual(worker.probe(packaged)['format']['tags']['title'], 'New title')
                # The old title does not remain before the library record.
                self.assertNotIn(b'Old title', packaged.read_bytes().split(b'Library Metadata')[0])


# Skip unless all three MKVToolNix programs are installed.
@unittest.skipUnless(shutil.which('mkvmerge') and shutil.which('mkvextract') and shutil.which('mkvpropedit'),
                     'MKVToolNix is not installed')
# Protects the difference between an MKV's segment title (set on the file) and its TITLE tag: a remux must keep both apart.
class SegmentTitleTests(GeneratedFileTests):
    # Makes an MKV with a tag title and (optionally) a segment title; returns its path.
    def source(self, title=True):
        # Make a draft MKV.
        draft = self.make('draft.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        # Path of the tag file.
        tags = self.folder / 'tags.xml'
        # Write a global tag, level 70 (collection), with TITLE 'Tag title'.
        tags.write_text('<Tags><Tag><Targets><TargetTypeValue>70</TargetTypeValue></Targets><Simple>'
                        '<Name>TITLE</Name><String>Tag title</String></Simple></Tag></Tags>', encoding='utf-8')
        # Output path.
        movie = self.folder / f'titled-{title}.mkv'
        # Merge with mkvmerge, with or without --title, adding the global tags.
        subprocess.run(('mkvmerge', '-q', *(('--title', 'Segment title') if title else ()), '--global-tags',
                        str(tags), '-o', str(movie), str(draft)), check=True, capture_output=True)
        # Return the file.
        return movie

    # Scenario: remux an MKV with and without a segment title. Failure means the two titles are mixed or lost.
    def test_segment_title_and_title_tag_stay_apart(self):
        # With and without a segment title.
        for title in (True, False):
            # Label the case.
            with self.subTest(title=title):
                # Make the source.
                source = self.source(title)
                # Output path.
                output = self.folder / f'out-{title}.mkv'
                # Remux.
                worker.remux(source, output, lambda _: None)
                # The segment title is kept or absent as before.
                self.assertEqual(worker.stereo_video.mkv_segment_title(output), 'Segment title' if title else None)
                # Read the tags from the output with mkvextract.
                root = worker.read_matroska_tags(output, shutil.which('mkvextract'), self.folder / 'check.xml')
                # Exactly one global title tag, unpacked into the tag and its entries.
                (tag, entries), = worker.global_title_tags(root)
                # Its level is 70 and its text 'Tag title'.
                self.assertEqual((tag.findtext('Targets/TargetTypeValue'), entries[0].findtext('String')),
                                 ('70', 'Tag title'))

    # Scenario: tags aimed at a chapter, an edition and two attachments must stay aimed after a remux. Failure means tags move to the wrong target or become whole-file tags.
    def test_tags_aimed_at_chapters_editions_and_attachments_stay(self):
        # Make a draft MKV.
        draft = self.make('draft.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        # Path of a fake font.
        font = self.folder / 'font.ttf'
        # Write four bytes as a font.
        font.write_bytes(b'font')
        # Make a small JPEG.
        picture = self.make('cover.jpg', '-f', 'lavfi', '-i', 'testsrc=s=60x60', '-frames:v', '1')
        # Path of the chapters XML.
        chapters = self.folder / 'chapters.xml'
        # Template of one chapter with UID, start, end and name.
        atom = ('<ChapterAtom><ChapterUID>{}</ChapterUID><ChapterTimeStart>00:00:00.{}</ChapterTimeStart>'
                '<ChapterTimeEnd>00:00:{}</ChapterTimeEnd><ChapterDisplay><ChapterString>{}</ChapterString>'
                '</ChapterDisplay></ChapterAtom>')
        # Write two chapters in an edition with UID 111.
        chapters.write_text('<?xml version="1.0"?><Chapters><EditionEntry><EditionUID>111</EditionUID>'
                            + atom.format(201, '000', '00.500', 'First') + atom.format(202, '500', '01.000', 'Second')
                            + '</EditionEntry></Chapters>', encoding='utf-8')
        # Output path.
        movie = self.folder / 'aimed.mkv'
        # Merge draft, title, chapters and two attachments with their MIME types.
        subprocess.run(('mkvmerge', '-q', '-o', str(movie), '--title', 'Segment title', '--chapters', str(chapters),
                        '--attachment-mime-type', 'application/x-truetype-font', '--attach-file', str(font),
                        '--attachment-mime-type', 'image/jpeg', '--attach-file', str(picture), str(draft)),
                       check=True, capture_output=True)
        # Map each attachment name to its UID text.
        identities = {name: str(identity) for identity, name, _ in worker.stereo_video.mkv_attachments(movie)}
        # The tags we expect to survive: global, chapter, edition and two attachment tags.
        wanted = [('TargetTypeValue', '70', {'TITLE': 'Tag title'}),
                  ('ChapterUID', '202', {'COMMENT': 'Chapter note', 'TITLE': 'Chapter tag title'}),
                  ('EditionUID', '111', {'COMMENT': 'Edition note'}),
                  ('AttachmentUID', identities[b'font.ttf'], {'COMMENT': 'Font note'}),
                  ('AttachmentUID', identities[b'cover.jpg'], {'COMMENT': 'Cover note'})]
        # Path of the tags file.
        tags = self.folder / 'tags.xml'
        # Write each target and its entries as XML.
        tags.write_text('<Tags>' + ''.join(
            f'<Tag><Targets><{kind}>{value}</{kind}></Targets>'
            + ''.join(f'<Simple><Name>{name}</Name><String>{text}</String></Simple>' for name, text in entries.items())
            + '</Tag>' for kind, value, entries in wanted) + '</Tags>', encoding='utf-8')
        # Add the tags with mkvpropedit.
        subprocess.run(('mkvpropedit', '-q', str(movie), '--tags', f'global:{tags}'), check=True, capture_output=True)
        # Output path.
        output = self.folder / 'aimed-out.mkv'
        # Remux.
        worker.remux(movie, output, lambda _: None)
        # Attachment UIDs in the output.
        copies = {name: str(identity) for identity, name, _ in worker.stereo_video.mkv_attachments(output)}
        # A counter of the entries we expect.
        expected = worker.Counter()
        # Everything except the global tag.
        for kind, value, entries in wanted[1:]:
            # Attachment targets get new UIDs...
            if kind == 'AttachmentUID':
                # ...so look up the copy by name.
                value = copies[next(name for name, old in identities.items() if old == value)]
            # Each entry becomes one expected item.
            for name, text in entries.items():
                # Key by (target kind and value, entry name and text).
                expected[(((kind, value),), (name, text, '', ()))] += 1
        # Read tags from the output.
        root = worker.read_matroska_tags(output, shutil.which('mkvextract'), self.folder / 'check.xml')
        # The targeted entries are exactly those expected.
        self.assertEqual(worker.targeted_entries(root), expected)
        # The only global title is the tag title.
        self.assertEqual([entry.findtext('String') for _, entries in worker.global_title_tags(root)
                          for entry in entries], ['Tag title'])
        # Names of entries that apply to the whole file.
        whole = [entry.findtext('Name') for tag in root.findall('Tag') if worker.about_whole_file(tag)
                 for entry in tag.findall('Simple')]
        # No targeted COMMENT leaked into the whole-file tags.
        self.assertNotIn('COMMENT', whole)
        # The segment title is kept.
        self.assertEqual(worker.stereo_video.mkv_segment_title(output), 'Segment title')

    # Scenario: MP4 holds both titles. Failure means one is lost.
    def test_mp4_keeps_both_titles(self):
        # Output path.
        output = self.folder / 'out.mp4'
        # Remux an MKV with both titles.
        worker.remux(self.source(), output, lambda _: None)
        # Lower-cased tag names.
        tags = {key.lower(): value for key, value in worker.probe(output)['format']['tags'].items()}
        # Both titles are present.
        self.assertEqual((tags['title'], tags['segment_title']), ('Tag title', 'Segment title'))

    # Scenario: without MKVToolNix the remux refuses and writes nothing. Failure means partial output.
    def test_without_the_tools_nothing_is_replaced(self):
        # Make the source.
        source = self.source()
        # Output path.
        output = self.folder / 'refused.mkv'
        # Pretend the tools are missing.
        with patch.object(worker, 'matroska_chapter_tools', return_value=None), \
                self.assertRaisesRegex(RuntimeError, 'MKVToolNix is needed'):
            # Remux must raise.
            worker.remux(source, output, lambda _: None)
        # Nothing was written.
        self.assertFalse(output.exists())


# Protects the rule that a chapter's end moves to the next start only when it would otherwise leave a gap.
class ChapterGapTests(unittest.TestCase):
    # Builds FFprobe-style chapters from (start, end) pairs.
    def chapters(self, *times):
        # Numbered titles T1, T2 and so on.
        return [{'start_time': str(start), 'end_time': str(end), 'tags': {'title': f'T{number}'}}
                for number, (start, end) in enumerate(times, 1)]

    # Scenario: gap, meeting ends, overlap, a small gap within allowance, and the last chapter. Failure means ends move when they should not.
    def test_only_an_end_before_the_next_start_moves(self):
        # A gap, ends that meet, an overlap, a gap within the checks' allowance, and the last chapter.
        # Make the chapters.
        chapters = self.chapters((0, 1), (2, 3), (3, 5), (4, '5.999'), (6, 7))
        # Close the gaps; returns what changed.
        changed = worker.close_chapter_gaps(chapters)
        # Only the first and fourth ends changed.
        self.assertEqual([(c['start_time'], c['end_time']) for c in chapters],
                         [('0', '2'), ('2', '3'), ('3', '5'), ('4', '6'), ('6', '7')])
        # The change list says chapter 1 'T1' had a gap of 1 second.
        self.assertEqual(changed, [(1, 'T1', Fraction(1))])


# Skip without the Swift compiler (Apple's reader is a Swift program).
@unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
# Protects the gap-closing remux and its safety net, checked with Apple's reader.
class ChapterGapRemuxTests(GeneratedFileTests):
    """MP4 and MOV end each chapter where the next starts (#81). Anything else that differs still stops the job."""

    # Chapters as (start ms, end ms, name), with gaps.
    CHAPTERS = [(0, 1000, 'a'), (2000, 2500, 'b'), (3000, 4000, 'c')]
    # Expected closed chapters in seconds.
    CLOSED = [(0, 2, 'a'), (2, 3, 'b'), (3, 4, 'c')]

    # Makes an MKV with those chapters.
    def source(self):
        # A short MP4 clip.
        base = media.make_clip(self.folder / 'base.mp4')
        # Add text and chapters to it as an MKV.
        return media.add_text(base, self.folder / 'gaps.mkv', chapters=self.CHAPTERS)

    # Remux to the extension; returns (output, log lines).
    def remux(self, source, extension):
        # Output path.
        output = self.folder / f'out{extension}'
        # Remove any earlier output.
        output.unlink(missing_ok=True)
        # Collect log lines.
        said = []
        # Capture printed output.
        with patch('sys.stdout', new_callable=io.StringIO):
            # Remux, saving the log lines.
            worker.remux(source, output, said.append)
        # Return both.
        return output, said

    # Scenario: MP4 and MOV close gaps and say so; MKV keeps them; Apple's reader agrees. Failure means gaps are changed silently or chapters differ in Apple's view.
    def test_gaps_are_closed_and_reported_and_apple_reads_the_same(self):
        # Make the source.
        source = self.source()
        # Both containers that cannot hold gaps.
        for extension in ('.mp4', '.mov'):
            # Label the case.
            with self.subTest(extension=extension):
                # Remux.
                output, said = self.remux(source, extension)
                # The exact message that explains the change.
                self.assertIn(f'{extension[1:].upper()} cannot hold a gap between chapters, so 2 chapter(s) now end '
                              'where the next one starts: chapter 1 “a” (a gap of 1.000 s closed); chapter 2 “b” '
                              '(a gap of 0.500 s closed). Chapter names and starts are kept. Choose MKV to keep the '
                              'gaps.', said)
                # Chapters as ffprobe reads them.
                found = [(float(c['start_time']), float(c['end_time']), c['tags']['title'])
                         for c in worker.probe(output)['chapters']]
                # They are the closed chapters.
                self.assertEqual(found, self.CLOSED)
                # Apple's reader sees the same.
                self.assertEqual(apple_check.chapters(output), self.CLOSED)
        # MKV keeps the gaps.
        output, said = self.remux(source, '.mkv')
        # No gap message is shown.
        self.assertFalse([line for line in said if 'gap' in line])
        # MKV chapter ends are unchanged.
        self.assertEqual([float(c['end_time']) for c in worker.probe(output)['chapters']], [1, 2.5, 4])

    # Scenario: a chapter written wrongly in the output must be caught. Failure means the verification step is not working.
    def test_a_wrong_chapter_in_the_new_file_is_caught(self):
        # Make the source.
        source = self.source()
        # The real command runner, kept to call from the wrapper.
        real = worker.run
        # Four faults: a start moved, a last start moved, a last end moved, a name changed.
        faults = {'middle start': [(0, 1000, 'a'), (2500, 2600, 'b'), (3000, 4000, 'c')],
                  'last start': [(0, 1000, 'a'), (2000, 2500, 'b'), (3100, 4000, 'c')],
                  'last end': [(0, 1000, 'a'), (2000, 2500, 'b'), (3000, 3800, 'c')],
                  'name': [(0, 1000, 'a'), (2000, 2500, 'x'), (3000, 4000, 'c')]}
        # Try each fault.
        for fault, chapters in faults.items():
            # A metadata file with the wrong chapters.
            wrong = self.folder / 'wrong.ffmeta'
            # Write it in FFmpeg's metadata format.
            wrong.write_text(';FFMETADATA1\n' + ''.join(
                f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={title}\n'
                for start, end, title in chapters), encoding='utf-8')

            # Make the export write these chapters instead of the source's.
            # Wrapper around the command runner.
            def tampered(*command):
                # Copy the command so it can be changed.
                command = list(command)
                # Only for the MP4 export that maps chapters.
                if '-map_chapters' in command and command[-1].endswith('.mp4'):
                    # Point -map_chapters at the extra input.
                    command[command.index('-map_chapters') + 1] = str(command.count('-i'))
                    # Find where the last input ends.
                    after = max(at for at, value in enumerate(command) if value == '-i') + 2
                    # Add the wrong chapters as another input.
                    command[after:after] = ['-f', 'ffmetadata', '-i', str(wrong)]
                # Run the changed command.
                return real(*command)

            # Replace the runner and expect the worker's chapter-changed error.
            with self.subTest(fault=fault), patch.object(worker, 'run', side_effect=tampered), \
                    self.assertRaisesRegex(RuntimeError, 'Chapter [123] .*(should run|came out)'):
                # Remux.
                self.remux(source, '.mp4')
            # No output was left.
            self.assertFalse((self.folder / 'out.mp4').exists())


# Protects ordinary iTunes-style tags (title, artist, comment, date) through remuxes.
class OrdinaryTagTests(GeneratedFileTests):
    """MP4 and MOV tags in an iTunes-style list, which a remux must write back and not report as lost."""
    # The tags every test writes and expects.
    TAGS = {'title': 'Ordinary title', 'artist': 'An artist', 'comment': 'A comment', 'date': '2020-03-04T05:06:07Z'}

    # Makes an MP4 or MOV with those tags.
    def tagged(self, name):
        # The FFmpeg metadata arguments.
        extra = [part for key, value in self.TAGS.items() for part in ('-metadata', f'{key}={value}')]
        # Make the file.
        return self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', *extra)

    # Makes a file with a hand-written tag list.
    def listed(self, name):
        """A file whose list also holds numbers, a QuickTime-only tag and custom tags under two domains."""
        # Shorthand for the library module.
        library = worker.library
        # Make a plain file.
        path = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        # Helpers for plain data and custom (freeform) tags.
        data, freeform = library.data, library.freeform
        # Tag items: title, media kind, HD flag, episode number, description, track number and two custom tags.
        items = [(b'\xa9nam', data('Listed')), (b'stik', data(bytes([9]), 21)), (b'hdvd', data(bytes([2]), 21)),
                 (b'tves', data(bytes([3]), 21)), (b'\xa9des', data('Described')),
                 (b'trkn', data(struct.pack('>HHHH', 0, 3, 12, 0), 0)),
                 (b'----', freeform('Own Tag', 'first value', b'x.example')),
                 (b'----', freeform('Own Tag', 'second value', b'y.example'))]
        # Open the file for reading and writing bytes.
        with path.open('r+b') as file:
            # Find where the movie index is.
            offset, _, movie = library.mp4_movie_index(file)
            # A metadata box of the Apple type and the list.
            meta = [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', library.encode_boxes(items))]
            # Drop any existing user data.
            movie = [entry for entry in movie if entry[0] != b'udta']
            # Add the new tag list.
            movie.append((b'udta', library.box(b'meta', bytes(4) + library.encode_boxes(meta))))
            # Go back to where the index starts.
            file.seek(offset)
            # Write the new index.
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            # Cut anything after it.
            file.truncate()
        # Return the file and the items.
        return path, items

    # Asserts each ordinary tag appears once, with the right value.
    def check(self, path):
        # Lower-cased tags.
        tags = {key.lower(): value for key, value in worker.probe(path)['format']['tags'].items()}
        # Each value is held once, so that no player reads it twice.
        # Each wanted tag has its exact value.
        self.assertEqual({key: tags.get(key) for key in self.TAGS}, self.TAGS, path.name)

    # Scenario: ordinary tags through every container. Failure means tags are lost.
    def test_ordinary_tags_survive_every_remux(self):
        # Each source type.
        for kind in ('mp4', 'mov'):
            # Make the tagged file.
            source = self.tagged(f'tagged.{kind}')
            # Each output.
            for extension in ('.mp4', '.mov', '.mkv'):
                # Label the case.
                with self.subTest(kind=kind, extension=extension):
                    # Output path.
                    output = self.folder / f'{kind}-copy{extension}'
                    # Remux.
                    worker.remux(source, output, lambda _: None)
                    # The result carries the same tags.
                    self.check(output)
                    # Then convert it to MKV.
                    again = self.folder / f'{kind}-again-{extension[1:]}.mkv'
                    # Remux again.
                    worker.remux(output, again, lambda _: None)
                    # The tags are still intact.
                    self.check(again)

    # Scenario: a hand-written tag list (numbers, a QuickTime-only tag, two custom tags) is written back item by item in MP4, MOV and M4A. Failure means tags are changed or dropped.
    def test_list_entries_are_written_back_exactly(self):
        # Make the file and keep the items.
        source, items = self.listed('list.mp4')
        # Each output.
        for extension in ('.mp4', '.mov', '.m4a'):
            # Label the case.
            with self.subTest(extension=extension):
                # Output path.
                output = self.folder / f'copy{extension}'
                # Audio export for M4A, otherwise a remux.
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                # Open the output.
                with output.open('rb') as file:
                    # Read its tag list items.
                    held = list(worker.library.atoms(dict(worker.library.inspect_mp4(file)[3])[b'ilst']))
                # Every original item...
                for item in items:
                    # ...is in the output.
                    self.assertIn(item, held)

    # Scenario: the same list reaches MKV as tags. Failure means tags are lost or nothing is reported.
    def test_list_entries_reach_mkv_as_tags(self):
        # Make the file.
        source, _ = self.listed('list.mp4')
        # Output path.
        output = self.folder / 'copy.mkv'
        # Remux.
        worker.remux(source, output, lambda _: None)
        # Lower-cased tags.
        tags = {key.lower(): value for key, value in worker.probe(output)['format']['tags'].items()}
        # All values in one text for simple searching.
        values = ';'.join(tags.values())
        # These values must be there.
        for value in ('Listed', 'Described', 'first value', 'second value'):
            # Check each.
            self.assertIn(value, values)
        # Media kind, HD flag, track and episode are converted to their MKV tags.
        self.assertEqual((tags['media_type'], tags['hd_video'], tags['track'], tags['quicktime_tves']),
                         ('9', '2', '3/12', '3'))
        # Nothing is reported lost.
        self.assertEqual(worker.recording_details.lost(source, output), [])

    # Scenario: a removed or changed tag is reported. Failure means a lossy copy would pass unchecked.
    def test_a_missing_or_changed_tag_is_still_caught(self):
        # Make the source.
        source = self.tagged('tagged.mp4')
        # MP4 and MKV.
        for extension in ('.mp4', '.mkv'):
            # Label the case.
            with self.subTest(extension=extension):
                # A copy with an emptied artist and a changed comment.
                output = self.make(f'poorer{extension}', '-i', source, '-c', 'copy', '-metadata', 'artist=',
                                   '-metadata', 'comment=Another')
                # The loss list.
                lost = worker.recording_details.lost(source, output)
                # Artist and comment are in it.
                self.assertTrue({'artist', 'comment'} <= set(lost), lost)
                # Title is not.
                self.assertNotIn('title', lost)

    # Scenario: keyed tags (title and artist) reach an M4A. Failure means audio exports lose tags.
    def test_keyed_tags_reach_m4a(self):
        # Make the keyed MP4.
        source = self.make('keyed.mp4', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=T',
                           '-metadata', 'artist=A', '-movflags', 'use_metadata_tags')
        # Output path.
        output = self.folder / 'sound.m4a'
        # Export.
        worker.export_audio(source, output, lambda _: None)
        # Read tags.
        tags = worker.probe(output)['format']['tags']
        # They are correct.
        self.assertEqual((tags['title'], tags['artist']), ('T', 'A'))

    # Scenario: a plain copy to MOV does not duplicate values. Failure means players would read each value twice.
    def test_a_plain_copy_to_mov_reads_each_value_once(self):
        # Output path.
        output = self.folder / 'plain.mov'
        # Copy plain.
        worker.copy_plain(self.tagged('tagged.mp4'), output, lambda _: None)
        # The tags are as expected.
        self.check(output)

    
    # Scenario: a tagged file is packaged and copied again; the library comment is applied, the file's own date kept and a lost tag still caught. Failure means packaging loses or invents data.
    def test_a_tagged_file_can_be_packaged_and_copied_again(self):
        # Make the source.
        source = self.tagged('tagged.mp4')
        # Read the record.
        record = worker.library.from_embedded(source, worker.probe)
        # MP4 and MOV.
        extensions = ['.mp4', '.mov']
        # Add MKV when all MKVToolNix programs exist.
        if all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))):
            # Add MKV.
            extensions.append('.mkv')
        # Each container.
        for extension in extensions:
            # Label the case.
            with self.subTest(extension=extension):
                # Staging path.
                target = self.folder / f'staged-{extension[1:]}{extension}'
                # Remux.
                worker.remux(source, target, lambda _: None)
                # Choose a looked-up comment.
                chosen = dict(record, comment='A looked-up comment')
                # MKV needs tools.
                tools = worker.matroska_package_tools() if extension == '.mkv' else None
                # Package folder.
                folder = self.folder / f'package-{extension[1:]}'
                # Build the package.
                resolution = worker.library.package(
                    target, folder, chosen, worker.probe, matroska_tools=tools,
                    faststart=None if tools else worker.layout_step(True))
                # The packaged file.
                packaged = folder / target.name
                # Write the details back.
                worker.keep_recording_details(source, packaged, lambda _: None,
                                              title=worker.new_title(source, chosen), packaged=(chosen, resolution))
                # Lower-cased tags without a 'movie/' prefix.
                tags = {key.lower().removeprefix('movie/'): value
                        for key, value in worker.probe(packaged)['format']['tags'].items()}
                # The looked-up comment is in place.
                self.assertEqual(tags['comment'], 'A looked-up comment')
                # Not for MKV.
                if extension != '.mkv':
                    # The package record holds the day alone, but the file keeps its own full date.
                    # The full date is kept.
                    self.assertEqual(tags['date'], self.TAGS['date'])
                    # A package that lost a tag it did not set would still be stopped.
                    # A copy with the date changed to 1999 is reported as losing the release date.
                    self.assertIn('release date', worker.recording_details.lost(
                        source, self.make(f'undated-{extension[1:]}{extension}', '-i', packaged, '-c', 'copy',
                                          '-metadata', 'date=1999'), packaged=(chosen, resolution)))
                # A file already tagged by a library package is copied like any other.
                # Each target container.
                for second in extensions:
                    # Output path.
                    output = self.folder / f'tagged-{extension[1:]}-copy{second}'
                    # Remux.
                    worker.remux(packaged, output, lambda _: None)
                    # It exists.
                    self.assertTrue(output.is_file())


# Protects creation dates: a date held twice in MP4 or MOV becomes one date in MKV and comes back.
class CreationDateTests(GeneratedFileTests):
    """A creation date held twice by MP4 or MOV must become one date in MKV, and come back."""
    # The expected date text.
    WHEN = '2019-03-04T05:06:07.000000Z'

    # Makes a file with the given creation time.
    def dated(self, name, value='2019-03-04T05:06:07Z', *flags):
        # Make the file.
        return self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', f'creation_time={value}',
                         *flags)

    # Lower-cased format tags of a file.
    def tags(self, path):
        # Return them.
        return {key.lower(): value for key, value in worker.probe(path)['format'].get('tags', {}).items()}

    # Scenario: seven remuxes in a chain. Failure means the file or track dates are lost or change.
    def test_round_trips_keep_the_date_of_the_file_and_its_tracks(self):
        # Make the source.
        source = self.dated('dated.mkv')
        # Each step with its container.
        for position, extension in enumerate(('.mp4', '.mkv', '.mp4', '.mov', '.mkv', '.mov', '.mkv')):
            # Output path.
            output = self.folder / f'step{position}{extension}'
            # Remux.
            worker.remux(source, output, lambda _: None)
            # The date, as moments in time, equals the original.
            self.assertEqual(worker.recording_details.moments(self.tags(output)['creation_time']),
                             worker.recording_details.moments(self.WHEN), output.name)
            # Each track.
            for stream in worker.probe(output)['streams']:
                # The track's tags.
                tags = worker.user_tags(stream)
                # After the first step...
                if position:
                    # MKV uses source_creation_time, MP4 and MOV creation_time.
                    key = 'source_creation_time' if extension == '.mkv' else 'creation_time'
                    # The track keeps the date.
                    self.assertEqual(tags.get(key), self.WHEN, (output.name, stream['index']))
            # The next step starts from this file.
            source = output

    # Scenario: one track has its own date, which survives an MKV and MP4 round trip. Failure means track dates are overwritten.
    def test_a_track_keeps_its_own_date(self):
        # Make an MP4.
        source = self.dated('draft.mp4')
        # Open it.
        with source.open('rb') as file:
            # Read the movie index.
            _, _, movie = worker.library.mp4_movie_index(file)
        # Track numbers.
        numbers = [worker.library.mp4_track_header(list(worker.library.atoms(value)))[0]
                   for kind, value in movie if kind == b'trak']
        # A different date.
        own = '2001-02-03T04:05:06.000000Z'
        # Give the second track that date.
        worker.library.write_mp4_track_dates(source, {numbers[1]: worker.library.mp4_time(own)})
        # MKV then MP4.
        for position, extension in enumerate(('.mkv', '.mp4')):
            # Output path.
            output = self.folder / f'own{position}{extension}'
            # Remux.
            worker.remux(source, output, lambda _: None)
            # Use it as the next source.
            source = output
        # Each track's date.
        self.assertEqual([worker.user_tags(stream)['creation_time'] for stream in worker.probe(output)['streams']],
                         [self.WHEN, own])

    # Scenario: a second movie date or one with a time zone is kept as its own tag in MKV. Failure means a second date is lost.
    def test_a_second_date_or_a_time_zone_is_kept(self):
        # A date with a time zone and a different date.
        for value in ('2019-03-04T06:06:07+0100', '2020-01-02T03:04:05Z'):
            # Label the case.
            with self.subTest(value=value):
                # Make an MP4 with keyed metadata.
                draft = self.dated(f'keyed-{value[:4]}.mp4', value, '-movflags', 'use_metadata_tags')
                # Read its bytes.
                data = bytearray(draft.read_bytes())
                # Give the movie header the first moment, leaving the keyed date as written.
                # Find the date field after the 'mvhd' name.
                at = data.index(b'mvhd') + 8
                # Write the first date as a 4-byte number.
                data[at:at + 4] = struct.pack('>I', worker.library.mp4_time(self.WHEN))
                # Save.
                draft.write_bytes(data)
                # MKV output.
                output = self.folder / f'{draft.stem}.mkv'
                # Remux.
                worker.remux(draft, output, lambda _: None)
                # The creation time is the first date.
                self.assertEqual(self.tags(output)['creation_time'], self.WHEN)
                # The other date is kept as the QuickTime tag.
                self.assertEqual(self.tags(output)['quicktime_creation_time'], value)

    # Scenario: losing a date is detected by verification. Failure means date loss goes unnoticed.
    def test_losing_a_date_is_still_caught(self):
        # Builds a fake probe result with tags.
        def movie(**tags):
            # Return it.
            return {'format': {'format_name': 'matroska,webm', 'tags': tags}, 'streams': []}

        # Two different dates.
        both = movie(creation_time=f'{self.WHEN};2020-01-02T03:04:05Z')
        # Results that lack, keep one of, or change the dates.
        for after in (movie(), movie(creation_time=self.WHEN),
                      movie(creation_time='2021-01-01T00:00:00.000000Z')):
            # Each must raise.
            with self.assertRaisesRegex(RuntimeError, 'creation_time'):
                # Verify.
                worker.verify_metadata(both, after)
        # Two equal dates collapse into one without error.
        worker.verify_metadata(movie(creation_time=f'{self.WHEN};{self.WHEN}'), movie(creation_time=self.WHEN))
        # A date and a zoned date.
        zoned = movie(creation_time=f'{self.WHEN};2019-03-04T06:06:07+0100')
        # Losing the zoned one must raise.
        with self.assertRaisesRegex(RuntimeError, 'creation_time'):
            # Verify.
            worker.verify_metadata(zoned, movie(creation_time=self.WHEN))

    # Scenario: one moment written two ways (with and without fractions) is still one date. Failure means a join loses its date.
    def test_one_moment_written_two_ways_still_dates_a_join(self):
        # The same moment twice.
        value = f'{self.WHEN};2019-03-04T05:06:07Z'
        # The recorded date is read as one value.
        self.assertEqual(worker.recorded_date({'format': {'tags': {'creation_time': value}}}),
                         '2019-03-04T05:06:07Z')


# Run every test class in this file when it is executed directly (the guard is last, so no class is skipped).
if __name__ == '__main__':
    # Run every test in this module.
    unittest.main()
