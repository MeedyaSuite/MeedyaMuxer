# Exercise which audio-only outputs a file can have.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: guards src/engine/audio_export.py, the planner behind "save the audio of
# this movie as .m4a / .mp3 / .ogg / .flac". The tests cover which formats are
# offered for which codecs, what gets left out (pictures, subtitles, extra
# tracks), which tags are lost, and the checks that run after the export.
# Fake ffprobe-style dicts are used throughout, so no ffmpeg is needed.

"""Regression tests for audio export planning and verification. No media tools needed."""
# Path locates the repository's src folder regardless of where tests are run from.
from pathlib import Path  # first import after the header
# sys.path is edited below so audio_export can be imported from src/.
import sys
# Standard-library test runner.
import unittest

# Put <repo>/src first on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The module under test; imported after the path edit on purpose.
import audio_export as export


# Build a fake ffprobe result: one audio stream per codec named, plus optional
# main picture (h264 video), cover art (mjpeg with the attached_pic flag) and a
# subtitle track. Returns the dict shape export.plan() reads; no side effects.
def movie(*codecs, picture=False, cover=False, subtitle=False, duration='10.0', tags=None):
    # Streams are collected in file order: picture first, then audio, then cover art, then subtitles.
    streams = []
    # A real video picture (not cover art).
    if picture:
        # A plain h264 video stream stands for the movie picture that an audio-only export has to leave out.
        streams.append({'codec_type': 'video', 'codec_name': 'h264'})
    # One 48 kHz stereo audio stream per codec given.
    streams += [{'codec_type': 'audio', 'codec_name': codec, 'sample_rate': '48000', 'channels': 2} for codec in codecs]
    # Cover art is a video stream flagged attached_pic, which export treats as a picture to copy, not video.
    if cover:
        # attached_pic=1 marks this video stream as cover art rather than moving video.
        streams.append({'codec_type': 'video', 'codec_name': 'mjpeg', 'disposition': {'attached_pic': 1}})
    # A SubRip text subtitle track.
    if subtitle:
        # A subrip subtitle stream, which an audio-only file cannot hold.
        streams.append({'codec_type': 'subtitle', 'codec_name': 'subrip'})
    # Number the streams 0..n-1 the way ffprobe does.
    for index, stream in enumerate(streams):
        # ffprobe numbers streams by position; plan() looks tracks up through this index.
        stream['index'] = index
    # Format-level duration and tags live under 'format'; chapters are not needed here.
    return {'streams': streams, 'format': {'duration': duration, 'tags': tags or {}}, 'chapters': []}


# Return the list of audio-only extensions export.plan() accepts for this
# source, in AUDIO_OUTPUTS order. plan() signals 'not possible' by raising
# RuntimeError, which is treated here as 'not offered'.
def offered(source):
    # Accepted extensions, in order.
    result = []
    # Try every output format the module knows.
    for extension in export.AUDIO_OUTPUTS:
        # Only plan() is called, nothing is written to disk.
        try:
            # Ask the planner about this source and extension; the return value is not needed, only whether it raises.
            export.plan(source, extension)
        # RuntimeError means the format cannot hold this audio: skip it.
        except RuntimeError:
            # Skip this extension: the format cannot hold this audio, so the user is not offered it.
            continue
        # Reached only when plan() succeeded.
        result.append(extension)
    # Return the offered extensions in AUDIO_OUTPUTS order.
    return result


# Protects the menu of audio exports offered to the user: each codec may only
# be offered the formats that can hold it without re-encoding, and anything
# dropped must be named. A failure means a user is offered an impossible
# export, or loses a track or picture without being told.
class OfferTests(unittest.TestCase):
    # Scenario: single-track movies of AAC, MP3, Opus, FLAC and TrueHD, and a
    # picture-only movie. Expect AAC->.m4a, MP3->.mp3, Opus->.ogg, FLAC->.ogg
    # or .flac, and nothing for TrueHD or no audio. A failure means a codec is
    # offered a container that cannot hold it (or a real option disappears).
    def test_formats_follow_the_audio(self):
        # AAC can be copied into .m4a without re-encoding, and nothing else fits.
        self.assertEqual(offered(movie('aac')), ['.m4a'])
        # MP3 is offered only as a bare .mp3 file.
        self.assertEqual(offered(movie('mp3')), ['.mp3'])
        # Opus lives in an Ogg container, so .ogg is the only choice.
        self.assertEqual(offered(movie('opus')), ['.ogg'])
        # FLAC fits both Ogg and native .flac, in that order.
        self.assertEqual(offered(movie('flac')), ['.ogg', '.flac'])
        # TrueHD has no audio-only container here, so no format is offered.
        self.assertEqual(offered(movie('truehd')), [])
        # A movie with a picture and no audio has nothing to export, so the list is empty.
        self.assertEqual(offered(movie(picture=True)), [])

    # Scenario: two MP3 tracks, and MP3 plus AAC. The .mp3 format holds one
    # stream only, so it must not be offered. A failure means an export would
    # silently drop one of the tracks.
    def test_mp3_needs_exactly_one_track(self):
        # Two MP3 tracks cannot share one .mp3 file, so .mp3 must not be offered.
        self.assertNotIn('.mp3', offered(movie('mp3', 'mp3')))
        # MP3 plus AAC has the same problem: .mp3 holds one stream only.
        self.assertNotIn('.mp3', offered(movie('mp3', 'aac')))

    # Scenario: AAC + Opus + a picture + subtitles. .m4a and .ogg are each
    # offered; choosing .m4a keeps only the AAC track (index 1) and names what
    # was left out. A failure means dropped content goes unreported or the
    # wrong track is kept.
    def test_mixed_tracks_offer_each_format_and_name_what_is_left_out(self):
        # AAC and Opus audio plus picture and subtitles: more than any one format can hold.
        source = movie('aac', 'opus', picture=True, subtitle=True)
        # AAC fits .m4a, Opus fits .ogg; nothing else matches.
        self.assertEqual(offered(source), ['.m4a', '.ogg'])
        # plan() returns (kept audio tracks, plain-English list of what is dropped).
        kept, left_out = export.plan(source, '.m4a')
        # Index 1 is the AAC (index 0 is the picture).
        self.assertEqual([track['index'] for track in kept], [1])
        # The wording is user-visible, so it is pinned exactly; track numbers count from 1.
        self.assertEqual(left_out, ['the picture', 'audio track 2 (OPUS)', 'subtitles'])

    # Scenario: AAC with two cover pictures and a font-style attachment. Only
    # the first cover is kept, and the report names the extras and the
    # attachments. A failure means a user is not told what the export dropped.
    def test_extra_pictures_and_attachments_are_named(self):
        # AAC audio plus one cover picture.
        source = movie('aac', cover=True)
        # Add a duplicate of the cover (index 2) and an attachment stream (index 3).
        source['streams'] += [dict(source['streams'][-1], index=2), {'codec_type': 'attachment', 'index': 3}]
        # With a second cover and an attachment, the report must name both extra categories, in this order.
        self.assertEqual(export.plan(source, '.m4a')[1],
                         ['all but the first cover picture', 'attachments and data tracks'])

    # Scenario: source has title and sort_name tags; the .m4a output has only
    # title. lost_tags must name sort_name. A failure means tag loss in an
    # export would pass unnoticed.
    def test_lost_tags_are_listed(self):
        # First argument is the source probe, second the output probe, third the extension.
        lost = export.lost_tags(movie('aac', tags={'title': 'Song', 'sort_name': 'S'}),
                                movie('aac', tags={'title': 'Song'}), '.m4a')
        # Only sort_name was missing from the output, so it is the one lost tag reported.
        self.assertEqual(lost, ['sort_name'])

    # Scenario: build the ffmpeg command for .m4a from E-AC-3 and from AAC.
    # E-AC-3 (Dolby Digital Plus) must use the 'mp4' muxer; AAC uses 'ipod'.
    # A failure means E-AC-3 would be written with a muxer that cannot hold it.
    def test_dolby_digital_plus_uses_the_mp4_writer(self):
        # Extra arguments are program, input path, output path, probe, extension.
        self.assertIn('mp4', export.command('ffmpeg', 'a', 'b', movie('eac3'), '.m4a'))
        # Plain AAC takes the 'ipod' muxer (the Apple-style .m4a writer).
        self.assertIn('ipod', export.command('ffmpeg', 'a', 'b', movie('aac'), '.m4a'))


# Protects the special rule for Apple Positional Audio Codec (APAC, spatial
# audio): it may only be exported to .m4a, and only from sources Apple software
# can read. A failure would produce spatial audio files nothing can play.
class SpatialTests(unittest.TestCase):
    # Scenario: APAC + AAC + picture. From a .mov source to .m4a it works and
    # names the dropped picture; from .mkv, to .ogg or .mp3, or from an unknown
    # source type it must raise an error mentioning APAC. A failure means
    # unplayable or silently degraded spatial audio is exported.
    def test_apac_goes_only_to_m4a_from_apple_readable_sources(self):
        # Fake APAC track, AAC track and a picture.
        source = movie('apple_apac', 'aac', picture=True)
        # Third argument is the source container type (here QuickTime .mov).
        kept, left_out = export.plan(source, '.m4a', '.mov')
        # Both audio tracks kept, only the picture reported as left out.
        self.assertEqual((len(kept), left_out), (2, ['the picture']))
        # Each pair is a combination that must be refused: wrong source (.mkv, unknown) or wrong output.
        for extension, source_type in (('.m4a', '.mkv'), ('.ogg', '.mov'), ('.mp3', '.m4a'), ('.m4a', None)):
            # Each refused combination must raise an error that mentions APAC, so the user learns why.
            with self.assertRaisesRegex(RuntimeError, 'APAC'):
                # Planning is expected to raise before returning anything.
                export.plan(source, extension, source_type)


# Protects the after-export safety checks: the output must carry the same
# compressed audio, the same length and the same tags. A failure means a
# damaged or truncated export could be accepted as good.
class VerifyTests(unittest.TestCase):
    # Scenario: a matching output passes; then outputs with a different audio
    # hash, a 9 s instead of 10 s duration, or a missing title tag are each
    # refused with a specific message. A failure means one of the three checks
    # no longer runs.
    def test_rejects_changed_audio_length_and_tags(self):
        # Source with a title tag.
        source = movie('aac', tags={'title': 'Song'})
        # Happy path: equal hashes ({0: 'x'} both sides) must not raise.
        export.verify(source, movie('aac', tags={'title': 'Song'}), '.m4a', {0: 'x'}, {0: 'x'})
        # Each case: (output probe, output hashes, expected error text).
        for output, hashes, message in (
                (movie('aac', tags={'title': 'Song'}), {0: 'y'}, 'same compressed audio'),
                (movie('aac', tags={'title': 'Song'}, duration='9.0'), {0: 'x'}, 'different length'),
                (movie('aac'), {0: 'x'}, 'lost these tags')):
            # The error text must match the check that failed.
            with self.assertRaisesRegex(RuntimeError, message):
                # Verify must raise for this case, and the message must name the check that failed.
                export.verify(source, output, '.m4a', {0: 'x'}, hashes)


# Allow running this file directly: python3 tests/test_audio_export.py.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
