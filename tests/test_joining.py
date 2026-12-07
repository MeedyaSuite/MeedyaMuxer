# Exercise clip trimming, audio matching and the other Joining rules.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: these are the regression tests for the Joining feature (appending several clips into one file) in
# remux_helper.py. They cover clip trimming (picking a start and end), matching audio tracks between clips, Auro-3D
# protection, staging and publishing. Most tests use made-up packet tables and need no media tools; the join tests at the
# end generate small clips with FFmpeg and MKVToolNix and skip themselves when those tools are missing.
# How this file fits: these are the regression tests for the Joining feature (appending several clips into one file) in
# remux_helper.py. They cover clip trimming (picking a start and end), matching audio tracks between clips, Auro-3D
# protection, staging and publishing. Most tests use made-up packet tables and need no media tools; the join tests at the
# end generate small clips with FFmpeg and MKVToolNix and skip themselves when those tools are missing.
"""Regression tests for clip sections and audio matching in Joining.
# array holds compact typed number arrays (used when building raw sample data).

# contextlib supplies helpers for with-statements.
Most need no media tools. The join tests at the end use small generated clips and are skipped without
# Counter counts how often each item occurs.
FFmpeg with x265 and MKVToolNix.
# Fraction is exact rational arithmetic, used for times so there is no floating-point rounding.
"""
# io.StringIO stands in for stdout so printed text can be captured.
# array holds compact typed number arrays (used when building raw sample data).
# json decodes the machine-readable lines the worker prints for the app.
from array import array
# math supplies numeric helpers for the signal tests.
# contextlib supplies helpers for with-statements.
# os gives file-system access and environment values.
import contextlib
# Path is the object-style file path.
# Counter counts how often each item occurs.
# shutil finds tools on the PATH and copies or deletes files.
from collections import Counter
# struct packs and unpacks binary numbers when building test data.
# Fraction is exact rational arithmetic, used for times so there is no floating-point rounding.
# subprocess runs the worker as a separate program in one test.
from fractions import Fraction
# sys gives sys.path, sys.executable and the standard streams.
# io.StringIO stands in for stdout so printed text can be captured.
# tempfile makes throw-away folders.
import io
# unittest is the standard test framework.
# json decodes the machine-readable lines the worker prints for the app.
# patch swaps functions or objects for stand-ins for the length of a test.
import json
# math supplies numeric helpers for the signal tests.
# Make the project's src folder importable so the worker can be imported directly.
import math
# Make this tests folder importable so media_fixtures can be imported.
# os gives file-system access and environment values.
# apple_check is the project's checker for what Apple software can play.
import os
# media_fixtures makes small test clips and runs FFmpeg.
# Path is the object-style file path.
# remux_helper is the worker under test, imported as `worker`.
from pathlib import Path
# shutil finds tools on the PATH and copies or deletes files.
import shutil
# Test helper: build one packet-table entry, the dictionary shape the worker uses for a compressed picture or sound chunk.
# `pts` is the presentation time in seconds, `duration` its length, `key` marks a key picture (one that can be decoded alone).
# struct packs and unpacks binary numbers when building test data.
# A packet entry: exact times as Fractions, the key flag, and the time text as a stand-in for a content hash.
import struct
# subprocess runs the worker as a separate program in one test.
import subprocess
# Guard tests for Apple spatial audio (APAC): the worker must never rewrite such a track, because re-encoding it would
# destroy the spatial data. A failure means a join or remux could silently damage spatial audio.
# sys gives sys.path, sys.executable and the standard streams.
# Scenario: a movie whose second stream is audio tagged 'apac' is checked for every container the app can write.
import sys
# A probe-style description: one video stream and one APAC audio stream (codec tag 'apac').
# tempfile makes throw-away folders.
import tempfile
# Try each output container the app can write.
# unittest is the standard test framework.
# The check must refuse, and name track 2 (the audio, counted from 1) in its message.
import unittest
# Ask the compatibility check whether this movie can be written to that container.
# patch swaps functions or objects for stand-ins for the length of a test.
from unittest.mock import patch

# Tests of the low-level QuickTime/MP4 box reader. A box is a length-prefixed block of data (see the ISO 14496-12 box
# format). A failure means files with a harmless trailing zero word, or files with real garbage, are treated wrongly.
# Make the project's src folder importable so the worker can be imported directly.
# Scenario: four zero bytes after the last box (a terminator some writers add) are accepted; other trailing bytes are not.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Build one valid 'colr' box holding the bytes b'abcd'.
# Make this tests folder importable so media_fixtures can be imported.
# With four zero bytes appended, atoms() must still yield exactly the one box.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Any other trailing bytes must make the reader raise.
# apple_check is the project's checker for what Apple software can play.
# Run the generator to the end so the error is raised inside the assertion.
import apple_check
# media_fixtures makes small test clips and runs FFmpeg.
import media_fixtures as media
# Tests of publishing a finished file into its final place. They protect two promises: it works on disks without hard links,
# and a file already at the destination is never overwritten.
# remux_helper is the worker under test, imported as `worker`.
# Scenario: link() is made to fail (as on some network disks); the publisher must still copy, refuse to overwrite, and keep backups.
import remux_helper as worker
# Imports done locally; errno holds the standard error numbers.

# The error a disk without hard links would raise (ENOTSUP, 'operation not supported').

# A temporary folder that is deleted when the block ends.
# Test helper: build one packet-table entry, the dictionary shape the worker uses for a compressed picture or sound chunk.
# The staged (finished but unpublished) file and its final destination.
# `pts` is the presentation time in seconds, `duration` its length, `key` marks a key picture (one that can be decoded alone).
# Put the bytes b'new' in the staged file.
def packet(pts, duration='0.04', key=False):
    # Make os.link fail with the error above for everything inside this block.
    # A packet entry: exact times as Fractions, the key flag, and the time text as a stand-in for a content hash.
    # Publish: with no hard links it must fall back to another way (a copy).
    return {'pts': Fraction(pts), 'duration': Fraction(duration), 'key': key, 'hash': str(pts)}
# The destination now holds the new bytes.

# Stage a different file to try to publish over the existing one.

# Publishing onto an existing destination must raise FileExistsError and not replace it.
# Guard tests for Apple spatial audio (APAC): the worker must never rewrite such a track, because re-encoding it would
# Second publish attempt.
# destroy the spatial data. A failure means a join or remux could silently damage spatial audio.
# Neither file changed: destination keeps b'new' and the staged file keeps b'other'.
class SpatialAudioGuardTests(unittest.TestCase):
    # A path for a backup copy.
    # Scenario: a movie whose second stream is audio tagged 'apac' is checked for every container the app can write.
    # keep_copy makes a copy of the destination at the backup path.
    def test_apac_is_never_rewritten(self):
        # Both the backup and the original hold b'new'.
        # A probe-style description: one video stream and one APAC audio stream (codec tag 'apac').
        movie = {'streams': [{'index': 0, 'codec_type': 'video'},
                             {'index': 1, 'codec_type': 'audio', 'codec_tag_string': 'apac'}]}
        # Tests of two small rules about a list of clips: how much disk space a trimmed section needs, and that the same clip may
        # appear more than once but not twice in a row.
        # Try each output container the app can write.
        # Scenario: estimate the space for the chosen section of a 1000-second, 1000-byte file.
        for extension in ('.mkv', '.mp4', '.mov'):
            # A minimal stand-in for a Path whose stat() reports a size.
            # The check must refuse, and name track 2 (the audio, counted from 1) in its message.
            # stat() returns a tiny object with st_size.
            with self.assertRaisesRegex(RuntimeError, 'Track 2 is Apple spatial audio'):
                # type('S', (), {...}) builds a class on the fly holding st_size = 1000.
                # Ask the compatibility check whether this movie can be written to that container.
                worker.check_mux_compatibility(movie, extension)
# A probe-style movie: a 1000 second duration and no streams.

# No trim: the whole file size is needed (1000 bytes).

# Tests of the low-level QuickTime/MP4 box reader. A box is a length-prefixed block of data (see the ISO 14496-12 box
# Seconds 100 to 180 is 80 s of 1000 (8 percent) plus the extra margins, which the test pins at 90 bytes.
# format). A failure means files with a harmless trailing zero word, or files with real garbage, are treated wrongly.
# An end beyond the file's length is capped, so the answer is the whole file again.
class QuickTimeBoxTests(unittest.TestCase):
    # Scenario: four zero bytes after the last box (a terminator some writers add) are accepted; other trailing bytes are not.
    # Scenario: a clip may appear again later in the list but not directly after itself.
    def test_zero_terminator_after_boxes_is_accepted(self):
        # a, b, a is allowed.
        # Build one valid 'colr' box holding the bytes b'abcd'.
        # b, a, a must be refused, naming clips 2 and 3.
        data = worker.library.box(b'colr', b'abcd')
        # The call that must raise.
        # With four zero bytes appended, atoms() must still yield exactly the one box.
        self.assertEqual(list(worker.library.atoms(data + bytes(4))), [(b'colr', b'abcd')])
        # Any other trailing bytes must make the reader raise.
        # Test helper: packets of an open-GOP layout in decode order (the order they are stored in the file): each later key picture
        # is followed by a picture that is shown before it. Used to test cuts that must not break such pictures.
        with self.assertRaises(Exception):
            # Run the generator to the end so the error is raised inside the assertion.
            # Pairs of (frame number, is key picture) in stored order; frame 2 is stored before frame 1 and so on.
            list(worker.library.atoms(data + b'xyz1'))

# Turn each pair into a packet with the time frame/25 seconds (25 pictures a second).

# Tests of publishing a finished file into its final place. They protect two promises: it works on disks without hard links,
# and a file already at the destination is never overwritten.
# Test helper: build the bytes of a minimal MPEG-2 video sequence header plus sequence extension, with the given bit rate and
# quantiser matrix byte. Used by the tests that compare video settings between clips.
class PublishTests(unittest.TestCase):
    # Scenario: link() is made to fail (as on some network disks); the publisher must still copy, refuse to overwrite, and keep backups.
    # Pack the header fields into one big integer and write it as 8 big-endian bytes.
    def test_publishes_without_hard_links_and_never_overwrites(self):
        # Start code 000001B3 (sequence header), the header, the matrix bytes, then start code 000001B5 and the extension bytes.
        # Imports done locally; errno holds the standard error numbers.
        import errno, os, tempfile
        # The error a disk without hard links would raise (ENOTSUP, 'operation not supported').
        # Test helper: build a probe-style audio stream dictionary for the codec, layout and channel count, with any extra fields
        # (profile, bit depth and so on) merged in through **extra.
        refuse = OSError(errno.ENOTSUP, 'no hard links')
        # Fixed fields: stream index 1, 48 kHz, English, empty disposition flags.
        # A temporary folder that is deleted when the block ends.
        with tempfile.TemporaryDirectory() as folder:
            # The staged (finished but unpublished) file and its final destination.
            staged, destination = Path(folder, 'staged'), Path(folder, 'final')
            # Put the bytes b'new' in the staged file.
            # Test helper: build a probe-style movie with one MPEG-2 video stream (any extra picture fields) and the given sound stream.
            staged.write_bytes(b'new')
            # A movie dictionary with a video stream followed by the sound stream.
            # Make os.link fail with the error above for everything inside this block.
            with patch.object(worker.library.os, 'link', side_effect=refuse):
                # Publish: with no hard links it must fall back to another way (a copy).
                worker.library.publish_file(staged, destination)
                # Tests of choosing which audio tracks are protected as Auro-3D (D-052): a protected track is never converted to a lossy format.
                # The destination now holds the new bytes.
                self.assertEqual(destination.read_bytes(), b'new')
                # Stage a different file to try to publish over the existing one.
                # Test helper: build a movie with a video stream and the given sound streams, numbering the sounds from 1.
                staged.write_bytes(b'other')
                # The video stream at index 0.
                # Publishing onto an existing destination must raise FileExistsError and not replace it.
                # Each sound copied with its index set to its position (starting at 1).
                with self.assertRaises(FileExistsError):
                    # Second publish attempt.
                    # Test helper: run mark_auro_clips for the given choice over the given movies and return, per movie, the stream indexes
                    # that ended up marked 'auro'. `chosen` None means no choice was supplied.
                    worker.library.publish_file(staged, destination)
                # One made-up file name for each movie.
                # Neither file changed: destination keeps b'new' and the staged file keeps b'other'.
                # Silence the worker's printing.
                self.assertEqual((destination.read_bytes(), staged.read_bytes()), (b'new', b'other'))
                # No choice becomes an empty job; otherwise the choice is passed under the 'auro' key.
                # A path for a backup copy.
                # For each movie, the indexes of streams that carry the auro mark.
                backup = Path(folder, 'backup')
                # keep_copy makes a copy of the destination at the backup path.
                # Scenario: only track 2 of the first clip is chosen, and nothing in the second.
                worker.library.keep_copy(destination, backup)
                # Clip 1 has three sounds, clip 2 has one.
                # Both the backup and the original hold b'new'.
                # Only stream 2 of clip 1 is marked.
                self.assertEqual((backup.read_bytes(), destination.read_bytes()), (b'new', b'new'))

# Scenario: a track whose title says Auro-3D is protected even when the choice is missing or says no.

# A track titled 'Auro-3D 11.1'.
# Tests of two small rules about a list of clips: how much disk space a trimmed section needs, and that the same clip may
# The three ways of giving no choice.
# appear more than once but not twice in a row.
# Report each form separately.
class RepeatedClipTests(unittest.TestCase):
    # The titled track (stream 2) is marked either way.
    # Scenario: estimate the space for the chosen section of a 1000-second, 1000-byte file.
    def test_space_follows_the_chosen_section(self):
        # Scenario: the older yes/no list form still marks what it marked before (stream 1 yes, stream 2 no, in the first clip).
        # A minimal stand-in for a Path whose stat() reports a size.
        # First clip: lossless flac, a 5.1 ac3 and a mono aac; second clip: one flac.
        class File:
            # stat() returns a tiny object with st_size.
            # The old form [True, False] protects the first clip's tracks 1 and 2 and nothing in the second.
            def stat(self):
                # type('S', (), {...}) builds a class on the fly holding st_size = 1000.
                # Scenario: choices that cannot be understood raise an error rather than being guessed (failure means a bad choice is taken silently).
                return type('S', (), {'st_size': 1000})
# Each bad choice and a name for it.

        # A probe-style movie: a 1000 second duration and no streams.
        # Try each.
        movie = {'format': {'duration': '1000'}, 'streams': []}
        # Each must raise ValueError mentioning 'Auro-3D choice'.
        # No trim: the whole file size is needed (1000 bytes).
        # Apply the bad choice to a single clip.
        self.assertEqual(worker.section_bytes(File(), movie, (None, None)), 1000)
        # The kept share, two seconds for where the end falls, and a tenth for a busy stretch.
        # Scenario: after the tracks are paired with a different title, the protected track stays protected. A failure means pairing
        # could drop the protection the track earned from its own name.
        # Seconds 100 to 180 is 80 s of 1000 (8 percent) plus the extra margins, which the test pins at 90 bytes.
        self.assertEqual(worker.section_bytes(File(), movie, (Fraction(100), Fraction(180))), 90)
        # First clip's track is titled 'Main'; second clip's track is titled 'Auro-3D 9.1'.
        # An end beyond the file's length is capped, so the answer is the whole file again.
        self.assertEqual(worker.section_bytes(File(), movie, (None, Fraction(2000))), 1000)
# Mark by name (no explicit choice).

    # One audio row pairing track 1 of both clips.
    # Scenario: a clip may appear again later in the list but not directly after itself.
    # Build the planned clip for each movie and check whether its sound track is still marked.
    def test_a_file_may_repeat_but_not_in_a_row(self):
        # a, b, a is allowed.
        worker.check_clip_order([Path('a'), Path('b'), Path('a')])
        # Scenario: the track list shows lossless tracks (which can be protected) and any track titled Auro-3D.
        # b, a, a must be refused, naming clips 2 and 3.
        # Ten audio tracks of assorted codecs; only the lossless ones and the titled one should be listed.
        with self.assertRaisesRegex(ValueError, 'Clips 2 and 3'):
            # The call that must raise.
            worker.check_clip_order([Path('b'), Path('a'), Path('a')])


# Ask the worker for the list.
# Test helper: packets of an open-GOP layout in decode order (the order they are stored in the file): each later key picture
# Each entry: (stream index, can it be chosen, is it named Auro). Lossy aac and ac3, and lossy dts, are not listed.
# is followed by a picture that is shown before it. Used to test cuts that must not break such pictures.
def video():
    """An open-GOP layout in decode order: each later keyframe is followed by an earlier picture."""
    # The label shows the track number, language, codec profile and layout.
    # Pairs of (frame number, is key picture) in stored order; frame 2 is stored before frame 1 and so on.
    order = ((0, True), (2, False), (1, False), (4, True), (3, False), (6, False), (5, False),
             (8, True), (7, False), (9, False))
    # Tests that a track chosen as Auro-3D (a lossless multi-speaker format) stays protected through every join step: listing,
    # cutting, pairing, staging and conversion. They need FFmpeg with x264 and MKVToolNix and are skipped without them. A failure means
    # a protected track could be converted to a lossy format, which cannot be undone.
    # Turn each pair into a packet with the time frame/25 seconds (25 pictures a second).
    return [packet(Fraction(frame, 25), key=key) for frame, key in order]


# Test helper: build the bytes of a minimal MPEG-2 video sequence header plus sequence extension, with the given bit rate and
# Runs once for the class: makes a temporary folder (cleaned up at the end) and two small test clips.
# quantiser matrix byte. Used by the tests that compare video settings between clips.
def setup(bit_rate, matrix=0x10):
    # A temporary folder object.
    """A minimal MPEG-2 sequence header and sequence extension."""
    # Delete it at the end of the class even if set-up fails.
    # Pack the header fields into one big integer and write it as 8 big-endian bytes.
    # Remember its path.
    header = (720 << 52 | 576 << 40 | 2 << 36 | 3 << 32 | bit_rate << 14 | 1 << 13 | 112 << 3 | 1).to_bytes(8, 'big')
    # A clip with two flac (lossless) sound tracks.
    # Start code 000001B3 (sequence header), the header, the matrix bytes, then start code 000001B5 and the extension bytes.
    # A clip with two ac3 (lossy Dolby) sound tracks.
    return b'\x00\x00\x01\xb3' + header + bytes([matrix]) * 4 + b'\x00\x00\x01\xb5\x14\x82\x00\x01\x00\x00'

# Test helper: make a 3 s clip with video and two sine-wave sound tracks (English then French) using the sound options in `sound`.

# Test helper: build a probe-style audio stream dictionary for the codec, layout and channel count, with any extra fields
# Where it is written.
# (profile, bit depth and so on) merged in through **extra.
# Run FFmpeg with three generated inputs mapped to three streams.
def audio(codec, layout='stereo', channels=2, **extra):
    # Fixed fields: stream index 1, 48 kHz, English, empty disposition flags.
    return {'index': 1, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
            'channel_layout': layout, 'sample_rate': '48000', 'disposition': {},
            'tags': {'language': 'eng'}, **extra}


# Test helper: build a probe-style movie with one MPEG-2 video stream (any extra picture fields) and the given sound stream.
# Test helper: positions of streams that carry the auro mark.
def clip(sound, **picture):
    # A list comprehension of the stream positions that are marked.
    # A movie dictionary with a video stream followed by the sound stream.
    return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'width': 720,
                         # Scenario: the mark follows the chosen track through cutting, re-ordering, converting and staging. A failure means a step
                         # loses track of the protected stream, so it could later be converted to lossy.
                         'disposition': {}, **picture}, sound]}
# Probe the lossless clip.

# A folder for the steps' files.

# Create it.
# Tests of choosing which audio tracks are protected as Auro-3D (D-052): a protected track is never converted to a lossy format.
# Silence printing.
class AuroChoiceTests(unittest.TestCase):
    # Mark stream 2 as the protected Auro track.
    """Auro-3D is chosen for each audio track (D-052)."""
# Cut from 1 s to the end; the mark must still be on stream 2.

    # Still stream 2 after cutting.
    # Test helper: build a movie with a video stream and the given sound streams, numbering the sounds from 1.
    def movie(self, *sounds):
        # Rows ordering the audio: stream 2 then stream 1.
        # The video stream at index 0.
        # Arrange the tracks; the protected track has moved to position 1.
        return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'disposition': {}},
                            # The mark is now at position 1.
                            # Each sound copied with its index set to its position (starting at 1).
                            # A target description: the same stream but as 24-bit PCM (lossless conversion).
                            *(dict(sound, index=number) for number, sound in enumerate(sounds, 1))]}

    # One conversion: from the existing stream to the target.
    # Test helper: run mark_auro_clips for the given choice over the given movies and return, per movie, the stream indexes
    # Convert the audio; the protected track must stay marked.
    # that ended up marked 'auro'. `chosen` None means no choice was supplied.
    # Still position 1.
    def marked(self, chosen, *movies):
        # Stage for appending; the marks must survive it.
        # One made-up file name for each movie.
        # The marked position is still 1 in the staged clip.
        names = [Path(f'{number}.mkv') for number in range(len(movies))]
        # Silence the worker's printing.
        # Test helper: join the lossless and Dolby clips with the given auro choice, asking to convert audio to option 1. Returns (output path, failure reason or None).
        with patch('sys.stdout', new_callable=io.StringIO):
            # Where the joined file goes.
            # No choice becomes an empty job; otherwise the choice is passed under the 'auro' key.
            # The job: two sources, the choice, a cut of the first clip from 1 s, and the conversion option.
            worker.mark_auro_clips({} if chosen is None else {'auro': chosen}, names, list(movies))
        # For each movie, the indexes of streams that carry the auro mark.
        # Stub run-log functions, silence stdout, and replace report_failure so the reason can be read back.
        return [[track['index'] for track in movie['streams'] if track.get('auro')] for movie in movies]

    # Scenario: only track 2 of the first clip is chosen, and nothing in the second.
    # The worker reports failure and exits.
    def test_only_the_named_tracks_are_protected(self):
        # Run the job.
        # Clip 1 has three sounds, clip 2 has one.
        # The exit means failure.
        movies = [self.movie(audio('flac'), audio('flac'), audio('truehd')), self.movie(audio('flac'))]
        # Return the reason text passed to report_failure.
        # Only stream 2 of clip 1 is marked.
        # No failure: return the output and None.
        self.assertEqual(self.marked([[2], []], *movies), [[2], []])

    # Scenario: with a choice that protects the lossless track, converting audio to a lossy format must be refused. A failure means protected audio was converted.
    # Scenario: a track whose title says Auro-3D is protected even when the choice is missing or says no.
    # Choose track 2 of clip 1.
    def test_tracks_named_as_auro_are_protected_without_a_choice(self):
        # The reason names the clip and says it has Auro-3D audio.
        # A track titled 'Auro-3D 11.1'.
        # No output file may be left.
        titled = audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 11.1'})
        # The three ways of giving no choice.
        # Scenario: with nothing chosen, the lossy conversion goes ahead as before (regression guard).
        for chosen in (None, [[]], [False]):
            # No choices.
            # Report each form separately.
            # No failure.
            with self.subTest(chosen):
                # All sound tracks are ac3 and the video is h264.
                # The titled track (stream 2) is marked either way.
                self.assertEqual(self.marked(chosen, self.movie(audio('flac'), dict(titled))), [[2]])

    # Scenario: the pre-join check offers only lossless conversion options when a track is protected.
    # Scenario: the older yes/no list form still marks what it marked before (stream 1 yes, stream 2 no, in the first clip).
    # Helper: run the check for an Auro choice and return the offered option references.
    def test_the_older_yes_or_no_still_protects_what_it_did(self):
        # The check job: the two sources and the choice.
        # First clip: lossless flac, a 5.1 ac3 and a mono aac; second clip: one flac.
        # Stub the run log and capture the output.
        movies = [self.movie(audio('flac'), audio('ac3', '5.1', 6), audio('aac', 'mono', 1)),
                  self.movie(audio('flac'))]
        # Run the join check, which prints a MEEDYA_JOIN_CHECK= line of JSON for the app.
        # The old form [True, False] protects the first clip's tracks 1 and 2 and nothing in the second.
        # Find that line.
        self.assertEqual(self.marked([True, False], *movies), [[1, 2], []])
# Parse the JSON after the = sign and list each option's reference.

    # Scenario: choices that cannot be understood raise an error rather than being guessed (failure means a bad choice is taken silently).
    # Without a choice, option 1 (lossy) is offered.
    def test_an_unclear_choice_stops_the_job(self):
        # With track 1 protected, only the lossless option is offered.
        # Each bad choice and a name for it.
        cases = {'no such track': [[5]], 'the video track': [[0]], 'a yes among numbers': [[True]],
                 # Scenario: the app asks the worker (run as a separate program) for a clip's track list.
                 'text': [['1']], 'nothing': [None], 'one clip too many': [[], []], 'not a list': True}
        # Path of the worker script.
        # Try each.
        # Run it with --auro-tracks and the clip path, in the same Python.
        for name, chosen in cases.items():
            # Each must raise ValueError mentioning 'Auro-3D choice'.
            # The printed JSON lists two selectable tracks (both flac).
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'Auro-3D choice'):
                # Apply the bad choice to a single clip.
                self.marked(chosen, self.movie(audio('flac')))

    # Tests of reading clip times typed by the user.
    # Scenario: after the tracks are paired with a different title, the protected track stays protected. A failure means pairing
    # Scenario: plain seconds and h:m:s forms are accepted; blank gives None.
    # could drop the protection the track earned from its own name.
    # 90.5 seconds.
    def test_a_protected_track_stays_protected_under_another_title(self):
        # 1 minute 30.5 seconds is the same.
        # Pairing gives a track the output track's title, which must not remove the protection its own name gave.
        # 1 hour 0 min 1 s is 3601.
        # First clip's track is titled 'Main'; second clip's track is titled 'Auro-3D 9.1'.
        # Blank text means no time.
        movies = [self.movie(audio('flac', tags={'language': 'eng', 'title': 'Main'})),
                  self.movie(audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'}))]
        # Scenario: unreadable forms raise ValueError (failure means a bad time is accepted).
        # Mark by name (no explicit choice).
        # Text, negative, 75 seconds in a minute, empty part, scientific notation.
        self.marked(None, *movies)
        # Each must raise, with the text as the failure message.
        # One audio row pairing track 1 of both clips.
        # Parse it.
        rows = [{'type': 'audio', 'template': (0, 1), 'cells': [1, 1]}]
        # Build the planned clip for each movie and check whether its sound track is still marked.
        # Scenario: the job's trim list must have one entry for each clip.
        self.assertEqual([bool(worker.planned_clip(movies, rows, number)['streams'][1].get('auro'))
                          # A list with one entry for two clips must raise.
                          for number in (0, 1)], [False, True])
# The call.

    # No trims means 'no cut' for each clip.
    # Scenario: the track list shows lossless tracks (which can be protected) and any track titled Auro-3D.
    def test_lists_lossless_tracks_and_those_named_as_auro(self):
        # Ten audio tracks of assorted codecs; only the lossless ones and the titled one should be listed.
        # Tests of planning a trim: which packets are kept for a requested start and end, with cuts moving outward to key pictures.
        movie = self.movie(
            # Test helper: a video track in open-GOP order and a sound track of twenty 20 ms packets.
            audio('truehd'), audio('dts', '5.1', 6, profile='DTS-HD MA'), audio('dts', profile='DTS'),
            # Track 0 video, track 1 sound.
            audio('flac'), audio('alac'), audio('pcm_s24le'), audio('pcm_s16le'),
            audio('pcm_bluray', bits_per_raw_sample='24'), audio('aac'),
            # Scenario: no start or end keeps every packet.
            audio('ac3', tags={'language': 'eng', 'title': 'Auro-3D downmix'}))
        # Plan with no limits.
        # Ask the worker for the list.
        # All 10 video and all 20 sound packets are kept.
        listed = worker.auro_track_list(movie)
        # The start is 0 and the end is 0.4 s (10 pictures at 25/s).
        # Each entry: (stream index, can it be chosen, is it named Auro). Lossy aac and ac3, and lossy dts, are not listed.
        self.assertEqual([(entry['index'], entry['selectable'], entry['named']) for entry in listed],
                         # Scenario: a cut starting inside a picture group moves outward and drops pictures that need removed frames.
                         [(1, True, False), (2, True, False), (4, True, False), (5, True, False), (6, True, False),
                          # Ask for 0.2 s to 0.25 s.
                          (8, True, False), (10, False, True)])
        # The label shows the track number, language, codec profile and layout.
        # Only packets 3, 5 and 6 (stored positions) are kept.
        self.assertEqual(listed[1]['label'], 'Track 3 · eng · DTS-HD MA 5.1')
# The cut start and end moved to the picture boundaries.

# The sound packets inside the section are kept.

# Tests that a track chosen as Auro-3D (a lossless multi-speaker format) stays protected through every join step: listing,
# Scenario: an empty or out-of-range request raises ValueError.
# cutting, pairing, staging and conversion. They need FFmpeg with x264 and MKVToolNix and are skipped without them. A failure means
# Start beyond the end of the clip, and an end before the start.
# a protected track could be converted to a lossy format, which cannot be undone.
# Both must raise.
@unittest.skipUnless(media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     # The call.
                     'FFmpeg with x264, and MKVToolNix, are needed')
class AuroTrackJoinTests(unittest.TestCase):
    # Scenario: the end cut keeps the requested pictures even though a later key picture is stored first.
    """A chosen track stays protected through listing, cutting, pairing, staging and conversion."""

    # Ask for up to 0.3 s.
    # Runs once for the class: makes a temporary folder (cleaned up at the end) and two small test clips.
    # The end time is at least the request.
    @classmethod
    # The key picture at frame 8 (stored position 8) is kept so frame 7 is not lost.
    def setUpClass(cls):
        # A temporary folder object.
        # Scenario: with no reordering, the end is exactly what was asked.
        folder = tempfile.TemporaryDirectory()
        # Fifteen pictures in order, a key picture every 5.
        # Delete it at the end of the class even if set-up fails.
        # Ask for 5/25 s to 8/25 s.
        cls.addClassCleanup(folder.cleanup)
        # Exactly packets 5, 6, 7 with the exact start and end.
        # Remember its path.
        cls.folder = Path(folder.name)
        # Scenario: a subtitle packet that straddles the cut cannot be cut; one that starts at the cut is fine.
        # A clip with two flac (lossless) sound tracks.
        # A copy of the table.
        cls.lossless = cls.make('lossless.mkv', ('-c:a', 'flac', '-sample_fmt', 's32'))
        # A subtitle track with a packet from 0.1 s lasting 0.1 s (crosses the 0.2 s cut).
        # A clip with two ac3 (lossy Dolby) sound tracks.
        # Cutting through it must raise.
        cls.dolby = cls.make('dolby.mkv', ('-c:a', 'ac3', '-b:a', '192k'))
# The call, naming track 2 as a subtitle track.

    # Replace it with one that starts exactly at 0.2 s.
    # Test helper: make a 3 s clip with video and two sine-wave sound tracks (English then French) using the sound options in `sound`.
    # Now the cut is allowed.
    @classmethod
    # That one packet is kept.
    def make(cls, name, sound):
        # Where it is written.
        # Scenario: the silence filled before the cut does not depend on where the clip's own clock starts.
        path = cls.folder / name
        # Try an offset of 0 and of 10 seconds.
        # Run FFmpeg with three generated inputs mapped to three streams.
        # Shift every picture's time by the offset.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y',
                  # Plan the sound fill (silence before the first sound) at 48000 samples a second.
                  '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=25:d=3',
                  # 4800 samples of lead (0.1 s).
                  '-f', 'lavfi', '-i', 'sine=frequency=300:sample_rate=48000:duration=3',
                  # The filter chain pads to a total of 19200 samples.
                  '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000:duration=3',
                  '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-bf', 0, '-g', 25, '-pix_fmt', 'yuv420p',
                  *sound, '-ac', 2, '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=fre', path)
        # Return the path.
        return path

    # Test helper: positions of streams that carry the auro mark.
    def protected(self, movie):
        # A list comprehension of the stream positions that are marked.
        return [position for position, track in enumerate(movie['streams']) if track.get('auro')]

    # Scenario: the mark follows the chosen track through cutting, re-ordering, converting and staging. A failure means a step
    # loses track of the protected stream, so it could later be converted to lossy.
    def test_the_mark_follows_the_track_through_every_new_file(self):
        # Probe the lossless clip.
        movie = worker.join_probe(self.lossless)
        # A folder for the steps' files.
        scratch = self.folder / 'steps'
        # Create it.
        scratch.mkdir()
        # Silence printing.
        with patch('sys.stdout', new_callable=io.StringIO):
            # Mark stream 2 as the protected Auro track.
            worker.mark_auro_clips({'auro': [[2]]}, [self.lossless], [movie])
            # Cut from 1 s to the end; the mark must still be on stream 2.
            staged, movie = worker.trim_join_clip(self.lossless, movie, Fraction(1), None, scratch / 'cut')
            # Still stream 2 after cutting.
            self.assertEqual(self.protected(movie), [2])
            # The pairing puts the French track first.
            # Rows ordering the audio: stream 2 then stream 1.
            rows = [{'type': 'audio', 'template': (0, index), 'cells': [index]} for index in (2, 1)]
            # Arrange the tracks; the protected track has moved to position 1.
            staged, movie = worker.arrange_join_clip(0, [self.lossless], [staged], [movie], rows, scratch / 'tracks')
            # The mark is now at position 1.
            self.assertEqual(self.protected(movie), [1])
            # A target description: the same stream but as 24-bit PCM (lossless conversion).
            target = dict(movie['streams'][2], codec_name='pcm_s24le', profile=None, extradata_hash=None,
                          bits_per_raw_sample=None, bit_rate=None)
            # One conversion: from the existing stream to the target.
            conversions = [(movie['streams'][2], target)]
            # Convert the audio; the protected track must stay marked.
            staged, movie = worker.convert_join_audio(staged, movie, conversions, staged, scratch / 'audio')
            # Still position 1.
            self.assertEqual(self.protected(movie), [1])
            # Stage for appending; the marks must survive it.
            parts, movies = worker.stage_for_append([self.lossless], [staged], [movie], scratch)
        # The marked position is still 1 in the staged clip.
        self.assertEqual(self.protected(movies[0]), [1])

    # Test helper: join the lossless and Dolby clips with the given auro choice, asking to convert audio to option 1. Returns (output path, failure reason or None).
    def join(self, name, auro):
        # Where the joined file goes.
        output = self.folder / name
        # The job: two sources, the choice, a cut of the first clip from 1 s, and the conversion option.
        job = {'sources': [str(self.lossless), str(self.dolby)], 'destination': str(output), 'auro': auro,
               'trims': [{'start': '1'}, {}], 'convertAudioTo': 1}
        # Stub run-log functions, silence stdout, and replace report_failure so the reason can be read back.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed:
            # The worker reports failure and exits.
            try:
                # Run the job.
                worker.run_join_job(job)
            # The exit means failure.
            except SystemExit:
                # Return the reason text passed to report_failure.
                return output, str(failed.call_args.args[1])
        # No failure: return the output and None.
        return output, None

    # Scenario: with a choice that protects the lossless track, converting audio to a lossy format must be refused. A failure means protected audio was converted.
    def test_a_chosen_track_is_refused_a_lossy_conversion(self):
        # Choose track 2 of clip 1.
        output, why = self.join('chosen.mkv', [[2], []])
        # The reason names the clip and says it has Auro-3D audio.
        self.assertIn('lossless.mkv has Auro-3D audio', why)
        # No output file may be left.
        self.assertFalse(output.exists())

    # Scenario: with nothing chosen, the lossy conversion goes ahead as before (regression guard).
    def test_tracks_not_chosen_convert_as_before(self):
        # No choices.
        output, why = self.join('free.mkv', [[], []])
        # No failure.
        self.assertIsNone(why)
        # All sound tracks are ac3 and the video is h264.
        self.assertEqual([track['codec_name'] for track in worker.join_probe(output)['streams']],
                         ['h264', 'ac3', 'ac3'])

    # Scenario: the pre-join check offers only lossless conversion options when a track is protected.
    def test_the_join_check_offers_only_lossless_conversion_for_a_chosen_track(self):
        # Helper: run the check for an Auro choice and return the offered option references.
        def offered(auro):
            # The check job: the two sources and the choice.
            job = {'sources': [str(self.lossless), str(self.dolby)], 'auro': auro}
            # Stub the run log and capture the output.
            with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
                # Run the join check, which prints a MEEDYA_JOIN_CHECK= line of JSON for the app.
                worker.run_join_check(job)
            # Find that line.
            line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
            # Parse the JSON after the = sign and list each option's reference.
            return [option['reference'] for option in json.loads(line.split('=', 1)[1])['options']]

        # Without a choice, option 1 (lossy) is offered.
        self.assertIn(1, offered([[], []]))
        # With track 1 protected, only the lossless option is offered.
        self.assertEqual(offered([[1], []]), [worker.LOSSLESS_AUDIO])

    # Scenario: the app asks the worker (run as a separate program) for a clip's track list.
    def test_the_app_can_ask_for_a_clips_tracks(self):
        # Path of the worker script.
        script = Path(worker.__file__)
        # Run it with --auro-tracks and the clip path, in the same Python.
        result = subprocess.run((sys.executable, '-B', str(script), '--auro-tracks', str(self.lossless)),
                                capture_output=True, text=True, check=True)
        # The printed JSON lists two selectable tracks (both flac).
        self.assertEqual([(entry['index'], entry['selectable']) for entry in json.loads(result.stdout)],
                         [(1, True), (2, True)])


# Tests of reading clip times typed by the user.
class TimeTests(unittest.TestCase):
    # Scenario: plain seconds and h:m:s forms are accepted; blank gives None.
    def test_accepts_seconds_and_clock_forms(self):
        # 90.5 seconds.
        self.assertEqual(worker.parse_clip_time('90.5'), Fraction('90.5'))
        # 1 minute 30.5 seconds is the same.
        self.assertEqual(worker.parse_clip_time('1:30.5'), Fraction('90.5'))
        # 1 hour 0 min 1 s is 3601.
        self.assertEqual(worker.parse_clip_time('1:00:01'), 3601)
        # Blank text means no time.
        self.assertIsNone(worker.parse_clip_time('  '))

    # Scenario: unreadable forms raise ValueError (failure means a bad time is accepted).
    def test_rejects_unreadable_times(self):
        # Text, negative, 75 seconds in a minute, empty part, scientific notation.
        for text in ('abc', '-5', '1:75', '1::2', '1e3'):
            # Each must raise, with the text as the failure message.
            with self.assertRaises(ValueError, msg=text):
                # Parse it.
                worker.parse_clip_time(text)

    # Scenario: the job's trim list must have one entry for each clip.
    def test_job_times_must_match_clip_list(self):
        # A list with one entry for two clips must raise.
        with self.assertRaises(ValueError):
            # The call.
            worker.join_job_trims({'trims': [{}]}, 2)
        # No trims means 'no cut' for each clip.
        self.assertEqual(worker.join_job_trims({}, 2), [(None, None)] * 2)


# Tests of planning a trim: which packets are kept for a requested start and end, with cuts moving outward to key pictures.
class TrimTests(unittest.TestCase):
    # Test helper: a video track in open-GOP order and a sound track of twenty 20 ms packets.
    def packets(self):
        # Track 0 video, track 1 sound.
        return {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}

    # Scenario: no start or end keeps every packet.
    def test_blank_times_keep_everything(self):
        # Plan with no limits.
        kept, start, end = worker.plan_clip_trim(self.packets(), 0, None, None)
        # All 10 video and all 20 sound packets are kept.
        self.assertEqual((kept[0], kept[1]), (list(range(10)), list(range(20))))
        # The start is 0 and the end is 0.4 s (10 pictures at 25/s).
        self.assertEqual((start, end), (0, Fraction(2, 5)))

    # Scenario: a cut starting inside a picture group moves outward and drops pictures that need removed frames.
    def test_cuts_move_outwards_and_drop_orphaned_pictures(self):
        # Ask for 0.2 s to 0.25 s.
        kept, start, end = worker.plan_clip_trim(self.packets(), 0, Fraction('0.2'), Fraction('0.25'))
        # Keyframe at frame 4. Frame 3 follows it in decode order but needs removed frames.
        # Only packets 3, 5 and 6 (stored positions) are kept.
        self.assertEqual(kept[0], [3, 5, 6])
        # The cut start and end moved to the picture boundaries.
        self.assertEqual((start, end), (Fraction(4, 25), Fraction(7, 25)))
        # The sound packets inside the section are kept.
        self.assertEqual(kept[1], list(range(8, 14)))

    # Scenario: an empty or out-of-range request raises ValueError.
    def test_rejects_empty_or_outside_ranges(self):
        # Start beyond the end of the clip, and an end before the start.
        for start, end in ((Fraction(1), None), (Fraction('0.2'), Fraction('0.1'))):
            # Both must raise.
            with self.assertRaises(ValueError):
                # The call.
                worker.plan_clip_trim(self.packets(), 0, start, end)

    # Scenario: the end cut keeps the requested pictures even though a later key picture is stored first.
    def test_end_cut_still_contains_the_requested_pictures(self):
        # Frame 7 is stored after the keyframe at frame 8, so stopping there would lose it.
        # Ask for up to 0.3 s.
        kept, _, end = worker.plan_clip_trim(self.packets(), 0, None, Fraction('0.3'))
        # The end time is at least the request.
        self.assertGreaterEqual(end, Fraction('0.3'))
        # The key picture at frame 8 (stored position 8) is kept so frame 7 is not lost.
        self.assertIn(8, kept[0])

    # Scenario: with no reordering, the end is exactly what was asked.
    def test_end_is_exact_without_reordered_pictures(self):
        # Fifteen pictures in order, a key picture every 5.
        pictures = [packet(Fraction(n, 25), key=n % 5 == 0) for n in range(15)]
        # Ask for 5/25 s to 8/25 s.
        kept, start, end = worker.plan_clip_trim({0: pictures}, 0, Fraction(5, 25), Fraction(8, 25))
        # Exactly packets 5, 6, 7 with the exact start and end.
        self.assertEqual((kept[0], start, end), ([5, 6, 7], Fraction(5, 25), Fraction(8, 25)))

    # Scenario: a subtitle packet that straddles the cut cannot be cut; one that starts at the cut is fine.
    def test_refuses_to_cut_through_a_subtitle(self):
        # A copy of the table.
        packets = dict(self.packets(), **{})
        # A subtitle track with a packet from 0.1 s lasting 0.1 s (crosses the 0.2 s cut).
        packets[2] = [packet('0.1', '0.1')]
        # Cutting through it must raise.
        with self.assertRaises(ValueError):
            # The call, naming track 2 as a subtitle track.
            worker.plan_clip_trim(packets, 0, Fraction('0.2'), None, {2})
        # Replace it with one that starts exactly at 0.2 s.
        packets[2] = [packet('0.2', '0.04')]
        # Now the cut is allowed.
        kept, _, _ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), None, {2})
        # That one packet is kept.
        self.assertEqual(kept[2], [0])

    # Scenario: the silence filled before the cut does not depend on where the clip's own clock starts.
    def test_pcm_fill_ignores_where_the_clip_starts(self):
        # Try an offset of 0 and of 10 seconds.
        for offset in (0, 10):
            # Shift every picture's time by the offset.
            pictures = [dict(p, pts=p['pts'] + offset) for p in video()]
            # Plan the sound fill (silence before the first sound) at 48000 samples a second.
            lead, chain = worker.pcm_fill_plan(pictures, offset + Fraction('0.1'), 48000)
            # 4800 samples of lead (0.1 s).
            self.assertEqual(lead, 4800)
            # The filter chain pads to a total of 19200 samples.
            self.assertIn('apad=whole_len=19200', chain)

    # Scenario: verify_filled_samples accepts sound that is the source with silence added in front and rest, and rejects any other change.
    # A failure means a damaged or altered fill would pass as a valid copy of the source.
    # Scenario: verify_filled_samples accepts sound that is the source with silence added in front and rest, and rejects any other change.
    # A failure means a damaged or altered fill would pass as a valid copy of the source.
    def test_filled_samples_must_be_source_plus_silence(self):
        # Shorthand for the verifier under test.
        # Shorthand for the verifier under test.
        check = worker.verify_filled_samples
        # Valid: two bytes of silence then the source 'abcd' split across two written chunks (the sample size is 2).
        # Valid: two bytes of silence then the source 'abcd' split across two written chunks (the sample size is 2).
        check([b'abcd'], [b'\0\0ab', b'cd\0'], 2)
        # Invalid cases: too short, wrong tail, changed byte in the lead, extra byte, and silence in the wrong place.
        # Invalid cases: too short, wrong tail, changed byte in the lead, extra byte, and silence in the wrong place.
        for written in ([b'\0\0abc'], [b'\0\0abcX\0'], [b'\0Xabcd'], [b'\0\0abcdX'], [b'cd\0\0']):
            # Each must raise ValueError; msg shows which case slipped through.
            # Each must raise ValueError; msg shows which case slipped through.
            with self.assertRaises(ValueError, msg=written):
                # Run the check on the bad data.
                # Run the check on the bad data.
                check([b'abcd'], written, 2)

    # Scenario: the FFmpeg 'select' expression that drops frames not kept. A failure means the wrong frames would be removed.
    # Scenario: the FFmpeg 'select' expression that drops frames not kept. A failure means the wrong frames would be removed.
    def test_drop_expression_names_gaps(self):
        # No dropped packets: the expression is '1' (keep everything).
        # No dropped packets: the expression is '1' (keep everything).
        self.assertEqual(worker.packet_drop_expression([]), '1')
        # Kept 3, 5, 6: drop below 3 and above 6, and the gap at 4 (commas are escaped for FFmpeg).
        # Kept 3, 5, 6: drop below 3 and above 6, and the gap at 4 (commas are escaped for FFmpeg).
        self.assertEqual(worker.packet_drop_expression([3, 5, 6]),
                         'lt(n\\,3)+gt(n\\,6)+eq(n\\,4)')


# Tests of comparing clips before a join: which differences matter, which audio conversions are offered, and that video and sample
# rates are never converted. A failure means the join offers a conversion that damages quality or misses a real mismatch.
# Tests of comparing clips before a join: which differences matter, which audio conversions are offered, and that video and sample
# rates are never converted. A failure means the join offers a conversion that damages quality or misses a real mismatch.
class MatchingTests(unittest.TestCase):
    # Scenario: two MPEG-2 headers differing only in bit rate count as the same setup; a different quantiser matrix does not; junk gives None.
    # Scenario: two MPEG-2 headers differing only in bit rate count as the same setup; a different quantiser matrix does not; junk gives None.
    def test_mpeg2_bit_rate_alone_is_ignored(self):
        # The function that blanks the bit-rate field so it can be compared.
        # The function that blanks the bit-rate field so it can be compared.
        blank = worker.mpeg2_setup_without_bit_rate
        # Different bit rates give equal blanked headers.
        # Different bit rates give equal blanked headers.
        self.assertEqual(blank(setup(15000)), blank(setup(18750)))
        # A different matrix byte must still show as a difference.
        # A different matrix byte must still show as a difference.
        self.assertNotEqual(blank(setup(15000)), blank(setup(15000, matrix=0x11)))
        # Data that is not a sequence header gives None (cannot be compared).
        # Data that is not a sequence header gives None (cannot be compared).
        self.assertIsNone(blank(b'not a header'))

    # Scenario: a stereo track whose layout name is missing is treated as stereo. A failure would raise false mismatches between clips.
    # Scenario: a stereo track whose layout name is missing is treated as stereo. A failure would raise false mismatches between clips.
    def test_unknown_stereo_layout_matches_stereo(self):
        # The signatures of the unknown-layout and stereo tracks must be equal.
        # The signatures of the unknown-layout and stereo tracks must be equal.
        self.assertEqual(worker.join_track_signature(audio('ac3', None)),
                         worker.join_track_signature(audio('ac3')))

    # Test helper: run check_join_clips on two clips with the given sound tracks and durations; returns the check result.
    # Test helper: run check_join_clips on two clips with the given sound tracks and durations; returns the check result.
    def check(self, first, second, lengths=(35, 5000), names=('a.mkv', 'b.mkv')):
        # Names become Paths, clips are built with the helper, lengths become Fractions.
        # Names become Paths, clips are built with the helper, lengths become Fractions.
        return worker.check_join_clips([Path(n) for n in names], [clip(first), clip(second)],
                                       [Fraction(v) for v in lengths])

    # Scenario: a lossless PCM clip (35 s) and a lossy ac3 clip (5000 s). The majority by duration is ac3, so it is the recommended conversion target.
    # Scenario: a lossless PCM clip (35 s) and a lossy ac3 clip (5000 s). The majority by duration is ac3, so it is the recommended conversion target.
    def test_recommends_the_majority_format_for_a_lossless_clip(self):
        # Run the check.
        # Run the check.
        result = self.check(audio('pcm_s16le', None), audio('ac3', bit_rate='224000'))
        # The first option points at clip 1 (the ac3 one) as the format to match.
        # The first option points at clip 1 (the ac3 one) as the format to match.
        self.assertEqual([option['reference'] for option in result['options']][0], 1)
        # Only the first option is marked recommended.
        # Only the first option is marked recommended.
        self.assertEqual([option['recommended'] for option in result['options']], [True, False])
        # The detail text mentions 640 kbit/s (the bit rate of the converted sound; see the worker for how it is chosen).
        # The detail text mentions 640 kbit/s (the bit rate of the converted sound; see the worker for how it is chosen).
        self.assertIn('640 kbit/s', result['options'][0]['detail'])

    # Scenario: two lossy clips (aac and ac3). The recommended choice is lossless; matching the other clip is offered only as 'Convert anyway'.
    # Scenario: two lossy clips (aac and ac3). The recommended choice is lossless; matching the other clip is offered only as 'Convert anyway'.
    def test_lossy_conversion_is_offered_only_as_convert_anyway(self):
        # Run the check.
        # Run the check.
        result = self.check(audio('aac'), audio('ac3'))
        # First option is the lossless conversion.
        # First option is the lossless conversion.
        self.assertEqual(result['options'][0]['reference'], worker.LOSSLESS_AUDIO)
        # And it is the recommended one.
        # And it is the recommended one.
        self.assertTrue(result['options'][0]['recommended'])
        # The lossy option carries the warning label.
        # The lossy option carries the warning label.
        self.assertIn('Convert anyway: match b.mkv', [option['label'] for option in result['options']])

    # Scenario: ac3 vs truehd, where the worker cannot write truehd. Lossless PCM is the default and the other clip is offered.
    # Scenario: ac3 vs truehd, where the worker cannot write truehd. Lossless PCM is the default and the other clip is offered.
    def test_unproducible_majority_defaults_to_pcm_and_offers_the_other_clip(self):
        # Run the check.
        # Run the check.
        result = self.check(audio('ac3'), audio('truehd'))
        # Options: lossless, then match clip 0.
        # Options: lossless, then match clip 0.
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_AUDIO, 0])

    # Scenario: three clips, two PCM and one ac3. The PCM format wins because two clips use it.
    # Scenario: three clips, two PCM and one ac3. The PCM format wins because two clips use it.
    def test_majority_counts_all_clips_in_a_format(self):
        # Three file names.
        # Three file names.
        names = [Path(n) for n in ('a.mkv', 'b.mkv', 'c.mkv')]
        # Two clips with 24-bit PCM, one with ac3.
        # Two clips with 24-bit PCM, one with ac3.
        movies = [clip(audio('pcm_s24le')), clip(audio('ac3')), clip(audio('pcm_s24le'))]
        # Check with durations 60, 100 and 60 s.
        # Check with durations 60, 100 and 60 s.
        result = worker.check_join_clips(names, movies, [Fraction(60), Fraction(100), Fraction(60)])
        # The first option refers to one of the PCM clips (0 or 2).
        # The first option refers to one of the PCM clips (0 or 2).
        self.assertIn(result['options'][0]['reference'], (0, 2))

    # Scenario: a clip with an Auro-3D track (by title, then by the 'auro' mark) may be converted only to lossless 24-bit PCM, never lossy.
    # Scenario: a clip with an Auro-3D track (by title, then by the 'auro' mark) may be converted only to lossless 24-bit PCM, never lossy.
    def test_auro_audio_only_becomes_24_bit_pcm(self):
        # A flac track titled Auro-3D 9.1.
        # A flac track titled Auro-3D 9.1.
        marked = audio('flac', tags={'language': 'eng', 'title': 'Auro-3D 9.1'})
        # Set the tags again explicitly so the title is certainly present.
        # Set the tags again explicitly so the title is certainly present.
        marked['tags'] = {'language': 'eng', 'title': 'Auro-3D 9.1'}
        # Check against an ac3 clip.
        # Check against an ac3 clip.
        result = self.check(marked, audio('ac3'))
        # Only the lossless option is offered.
        # Only the lossless option is offered.
        self.assertEqual([option['reference'] for option in result['options']], [worker.LOSSLESS_AUDIO])
        # A flac track protected by the explicit choice instead.
        # A flac track protected by the explicit choice instead.
        chosen = audio('flac')
        # Mark it protected as the job would.
        # Mark it protected as the job would.
        chosen['auro'] = True
        # The same single lossless option.
        # The same single lossless option.
        self.assertEqual([o['reference'] for o in self.check(chosen, audio('ac3'))['options']],
                         [worker.LOSSLESS_AUDIO])

    # Scenario: plan_lossless_audio converts both clips to 24-bit PCM; a lossy source is decoded into 24 bits so no quality is thrown away.
    # Scenario: plan_lossless_audio converts both clips to 24-bit PCM; a lossy source is decoded into 24 bits so no quality is thrown away.
    def test_lossless_plan_keeps_lossy_decodes_in_24_bits(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # A 16-bit PCM clip and an ac3 clip.
        # A 16-bit PCM clip and an ac3 clip.
        movies = [clip(audio('pcm_s16le', None)), clip(audio('ac3'))]
        # Ask for the plan towards the lossless target.
        # Ask for the plan towards the lossless target.
        plans, blocked = worker.plan_lossless_audio(sources, movies, 1)
        # Nothing is blocked.
        # Nothing is blocked.
        self.assertEqual(blocked, [])
        # Each clip's target codec is pcm_s24le.
        # Each clip's target codec is pcm_s24le.
        self.assertEqual([[target['codec_name'] for _, target in plan] for plan in plans],
                         [['pcm_s24le'], ['pcm_s24le']])

    # Scenario: two ac3 tracks with different bit rates already match, so the join is ready and nothing is converted.
    # Scenario: two ac3 tracks with different bit rates already match, so the join is ready and nothing is converted.
    def test_matching_tracks_are_never_converted(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # Same codec, bit rates 224 and 448 kbit/s.
        # Same codec, bit rates 224 and 448 kbit/s.
        movies = [clip(audio('ac3', bit_rate='224000')), clip(audio('ac3', bit_rate='448000'))]
        # The check says ready.
        # The check says ready.
        self.assertTrue(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['ready'])
        # Even if a conversion were requested, matching tracks are left alone.
        # No differences and no conversions are reported.
        # No differences and no conversions are reported.
        self.assertEqual(worker.compare_join_clip(sources[0], movies[0], movies[1]), ([], []))
        # The lossless plan is empty for both clips.
        # The lossless plan is empty for both clips.
        self.assertEqual(worker.plan_lossless_audio(sources, movies, 1), ([[], []], []))

    # Scenario: clips with different sample rates (44.1 and 48 kHz) are never resampled, so no conversion option is offered.
    # Scenario: clips with different sample rates (44.1 and 48 kHz) are never resampled, so no conversion option is offered.
    def test_never_resamples(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # 44.1 kHz ac3 and 48 kHz PCM.
        # 44.1 kHz ac3 and 48 kHz PCM.
        movies = [clip(audio('ac3', sample_rate='44100')), clip(audio('pcm_s16le'))]
        # No options at all.
        # No options at all.
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    # Scenario: Dolby Atmos (object audio) cannot be converted without losing the objects, so no option is offered.
    # Scenario: Dolby Atmos (object audio) cannot be converted without losing the objects, so no option is offered.
    def test_object_audio_is_never_converted(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # An eac3 Atmos clip and a plain ac3 clip.
        # An eac3 Atmos clip and a plain ac3 clip.
        movies = [clip(audio('eac3', profile='Dolby Digital Plus + Dolby Atmos')), clip(audio('ac3'))]
        # No options.
        # No options.
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    # Scenario: a file name that happens to look like a hint ('My audio clip') changes nothing; the picture size differs, so no audio conversion.
    # Scenario: a file name that happens to look like a hint ('My audio clip') changes nothing; the picture size differs, so no audio conversion.
    def test_file_names_do_not_unlock_a_conversion(self):
        # File names, one with spaces.
        # File names, one with spaces.
        sources = [Path('My audio clip.mkv'), Path('b.mkv')]
        # Different video widths.
        # Different video widths.
        movies = [clip(audio('pcm_s16le'), width=1920), clip(audio('ac3'))]
        # No options.
        # No options.
        self.assertEqual(worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])['options'], [])

    # Scenario: clips whose pictures differ in width are never converted; the differences are reported instead.
    # Scenario: clips whose pictures differ in width are never converted; the differences are reported instead.
    def test_never_offers_a_video_conversion(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # 1920 wide versus the default 720.
        # 1920 wide versus the default 720.
        movies = [clip(audio('ac3'), width=1920), clip(audio('pcm_s16le'))]
        # Run the check.
        # Run the check.
        result = worker.check_join_clips(sources, movies, [Fraction(1), Fraction(2)])
        # No conversion options.
        # No conversion options.
        self.assertEqual(result['options'], [])
        # The mismatch is listed as a difference.
        # The mismatch is listed as a difference.
        self.assertTrue(result['differences'])

    # Scenario: a 5.1 clip with a stereo clip. Speakers are kept (stereo grows to 5.1) unless the user chooses 'mix'.
    # Scenario: a 5.1 clip with a stereo clip. Speakers are kept (stereo grows to 5.1) unless the user chooses 'mix'.
    def test_surround_is_squeezed_only_when_mixing_is_chosen(self):
        # Two file names.
        # Two file names.
        sources = [Path('a.mkv'), Path('b.mkv')]
        # A 5.1 ac3 clip and a stereo ac3 clip.
        # A 5.1 ac3 clip and a stereo ac3 clip.
        movies = [clip(audio('ac3', '5.1', 6)), clip(audio('ac3'))]
        # Their lengths.
        # Their lengths.
        durations = [Fraction(1), Fraction(2)]
        # Default (keep speakers) check.
        # Default (keep speakers) check.
        kept = worker.check_join_clips(sources, movies, durations)
        # Keeping speakers can only enlarge: the stereo clip goes into 5.1, never the reverse.
        # Only clip 0 (the 5.1) is offered as the match.
        # Only clip 0 (the 5.1) is offered as the match.
        self.assertEqual([option['reference'] for option in kept['options'] if option['reference'] >= 0], [0])
        # The app is told to ask the user about speakers.
        # The app is told to ask the user about speakers.
        self.assertTrue(kept['askSpeakers'])
        # Check again with 'mix' chosen.
        # Check again with 'mix' chosen.
        mixed = worker.check_join_clips(sources, movies, durations, 'mix')
        # Now matching clip 1 (the stereo one) is offered.
        # Now matching clip 1 (the stereo one) is offered.
        self.assertIn(1, [option['reference'] for option in mixed['options']])

    # Scenario: the FFmpeg audio filters for changing speaker layout. A failure means wrong channels would be written.
    # Scenario: the FFmpeg audio filters for changing speaker layout. A failure means wrong channels would be written.
    def test_speaker_filters(self):
        # Three sample tracks.
        # Three sample tracks.
        mono, stereo, surround = audio('ac3', 'mono', 1), audio('ac3'), audio('ac3', '5.1', 6)
        # Same layout needs no filter.
        # Same layout needs no filter.
        self.assertIsNone(worker.speaker_filter(stereo, audio('pcm_s16le'), 'keep'))
        # Stereo into 5.1: left and right only, other speakers silent.
        # Stereo into 5.1: left and right only, other speakers silent.
        self.assertEqual(worker.speaker_filter(stereo, surround, 'keep'), 'pan=5.1|FL=FL|FR=FR')
        # Mono into 5.1: the centre speaker only.
        # Mono into 5.1: the centre speaker only.
        self.assertEqual(worker.speaker_filter(mono, surround, 'keep'), 'pan=5.1|FC=c0')
        # Mono into stereo: the same sound in both.
        # Mono into stereo: the same sound in both.
        self.assertEqual(worker.speaker_filter(mono, stereo, 'keep'), 'pan=stereo|FL=c0|FR=c0')
        # Squeezing surround down while keeping speakers is refused.
        # Squeezing surround down while keeping speakers is refused.
        with self.assertRaises(ValueError):
            # The refused call.
            # The refused call.
            worker.speaker_filter(surround, stereo, 'keep')
        # With 'mix' the surround is down-mixed to stereo.
        # With 'mix' the surround is down-mixed to stereo.
        self.assertIn('aresample=ochl=stereo', worker.speaker_filter(surround, stereo, 'mix'))
        # The mixing filter also trims the first 2048 samples; the reason is not recorded in this test.
        # The mixing filter also trims the first 2048 samples; the reason is not recorded in this test.
        self.assertIn('atrim=start_sample=2048', worker.speaker_filter(stereo, surround, 'mix'))

    # Scenario: dolby_settings reads dialnorm and other fixed fields from the start of an AC-3 frame. Failure means wrong loudness settings would be copied.
    # Scenario: dolby_settings reads dialnorm and other fixed fields from the start of an AC-3 frame. Failure means wrong loudness settings would be copied.
    def test_reads_fixed_dolby_settings(self):
        # AC-3, stereo: sync, CRC, rate, bsid 8, bsmod 0, acmod 2, dsurmod 0, lfe 0, dialnorm 27.
        # Bit string of an AC-3 frame header: syncword and fields, ending with dialnorm 27 (5 bits 11011).
        # Bit string of an AC-3 frame header: syncword and fields, ending with dialnorm 27 (5 bits 11011).
        bits = '0000101101110111' + '0' * 16 + '00010100' + '01000' + '000' + '010' + '00' + '0' + '11011'
        # Pad to 64 bits and convert to 8 bytes, big-endian.
        # Pad to 64 bits and convert to 8 bytes, big-endian.
        frame = int(bits.ljust(64, '0'), 2).to_bytes(8, 'big')
        # Dialnorm is reported as -27 dB.
        # Dialnorm is reported as -27 dB.
        self.assertEqual(worker.dolby_settings(frame + bytes(8), 'ac3')['dialnorm'], -27)
        # The same header continued with the optional fields (mixing level, room type, copyright, original).
        # The same header continued with the optional fields (mixing level, room type, copyright, original).
        full = ('0000101101110111' + '0' * 16 + '00010100' + '01000' + '000' + '010' + '00' + '0' + '11011'
                + '0' + '0' + '1' + '11001' + '10' + '0' + '1')
        # Parse the longer 16 byte frame.
        # Parse the longer 16 byte frame.
        found = worker.dolby_settings(int(full.ljust(128, '0'), 2).to_bytes(16, 'big'), 'ac3')
        # All optional fields are decoded.
        # All optional fields are decoded.
        self.assertEqual(found, {'dsur_mode': 0, 'dialnorm': -27, 'mixing_level': 105, 'room_type': 2,
                                 'copyright': 0, 'original': 1})
        # All zeros is not a valid frame, so an empty result.
        # All zeros is not a valid frame, so an empty result.
        self.assertEqual(worker.dolby_settings(b'\x00' * 16, 'ac3'), {})


# Tests of pairing audio and subtitle tracks between clips of different layouts, so a join has the same tracks from every clip.
# A failure means a clip's tracks end up in the wrong place or are lost.
# Tests of pairing audio and subtitle tracks between clips of different layouts, so a join has the same tracks from every clip.
# A failure means a clip's tracks end up in the wrong place or are lost.
class PairingTests(unittest.TestCase):
    # Test helper: build a clip with a video stream and tracks given as (kind, language, roles).
    # Test helper: build a clip with a video stream and tracks given as (kind, language, roles).
    def movie(self, *tracks):
        # The video stream.
        # The video stream.
        streams = [{'index': 0, 'codec_type': 'video', 'codec_name': 'mpeg2video', 'disposition': {}}]
        # Number the tracks from 1.
        # Number the tracks from 1.
        for number, (kind, language, roles) in enumerate(tracks, 1):
            # An ac3 audio stream or a subrip subtitle stream.
            # An ac3 audio stream or a subrip subtitle stream.
            track = audio('ac3') if kind == 'audio' else {'codec_type': 'subtitle', 'codec_name': 'subrip'}
            # Add the track with its number, language and role flags.
            # Add the track with its number, language and role flags.
            streams.append(dict(track, index=number, tags={'language': language},
                                disposition={role: 1 for role in roles}))
        # Return the probe-style movie.
        # Return the probe-style movie.
        return {'streams': streams}

    # Scenario: both clips have English and French audio, in a different order. No pairing step is needed.
    # Scenario: both clips have English and French audio, in a different order. No pairing step is needed.
    def test_matching_clips_need_no_pairing(self):
        # Clip with eng then fre.
        # Clip with eng then fre.
        one = self.movie(('audio', 'eng', ()), ('audio', 'fre', ()))
        # Clip with fre then eng.
        # Clip with fre then eng.
        other = self.movie(('audio', 'fre', ()), ('audio', 'eng', ()))
        # Pairing is not needed.
        # Pairing is not needed.
        self.assertFalse(worker.needs_pairing([one, other]))

    # Scenario: a short clip has one English track, a full clip has 3 audio and a subtitle. Missing sound is generated from a same-language track; subtitles stay empty.
    # Scenario: a short clip has one English track, a full clip has 3 audio and a subtitle. Missing sound is generated from a same-language track; subtitles stay empty.
    def test_missing_tracks_copy_same_language_and_leave_subtitles_empty(self):
        # The short clip: one default English track.
        # The short clip: one default English track.
        short = self.movie(('audio', 'eng', ('default',)))
        # The full clip: two English (one a commentary), a French track and an English subtitle.
        # The full clip: two English (one a commentary), a French track and an English subtitle.
        full = self.movie(('audio', 'eng', ('default',)), ('audio', 'eng', ('comment',)),
                          ('audio', 'fre', ()), ('subtitle', 'eng', ()))
        # Both clips.
        # Both clips.
        movies = [short, full]
        # Pairing is required.
        # Pairing is required.
        self.assertTrue(worker.needs_pairing(movies))
        # Ask for the suggested layout, with the clip lengths.
        # Ask for the suggested layout, with the clip lengths.
        rows = worker.suggest_layout(movies, [Fraction(1), Fraction(9)])
        # Each row lists which track each clip uses; the short clip reuses track 1 until the subtitle row, which is empty (None).
        # Each row lists which track each clip uses; the short clip reuses track 1 until the subtitle row, which is empty (None).
        self.assertEqual([row['cells'] for row in rows], [[1, 1], [1, 2], [1, 3], [None, 4]])
        # The short clip as it will look after pairing.
        # The short clip as it will look after pairing.
        planned = worker.planned_clip(movies, rows, 0)['streams']
        # Languages of the planned tracks.
        # Languages of the planned tracks.
        self.assertEqual([t['tags']['language'] for t in planned[1:]], ['eng', 'eng', 'fre', 'eng'])
        # The commentary role is copied to the matching track.
        # The commentary role is copied to the matching track.
        self.assertTrue(planned[2]['disposition'].get('comment'))
        # The subtitle slot is marked as generated (empty).
        # The subtitle slot is marked as generated (empty).
        self.assertTrue(planned[4]['generated'])
        # No tracks are left unpaired.
        # No tracks are left unpaired.
        self.assertEqual(worker.unpaired_tracks([Path('a'), Path('b')], movies, rows), [])

    # Scenario: the short clip has a German track the full clip lacks. It is kept, not dropped.
    # Scenario: the short clip has a German track the full clip lacks. It is kept, not dropped.
    def test_a_track_only_the_short_clip_has_is_kept(self):
        # Short clip: German.
        # Short clip: German.
        short = self.movie(('audio', 'ger', ()))
        # Full clip: English and French.
        # Full clip: English and French.
        full = self.movie(('audio', 'eng', ('default',)), ('audio', 'fre', ()))
        # Suggest the layout.
        # Suggest the layout.
        rows = worker.suggest_layout([short, full], [Fraction(1), Fraction(9)])
        # Three rows: the German track stays as its own row.
        # Three rows: the German track stays as its own row.
        self.assertEqual([row['cells'] for row in rows], [[1, 1], [1, 2], [1, 1]])

    # Scenario: six-channel PCM with an unknown layout name is treated as 5.1.
    # Scenario: six-channel PCM with an unknown layout name is treated as 5.1.
    def test_unnamed_surround_pcm_counts_as_the_standard_layout(self):
        # Six channels, layout 'unknown'.
        # Six channels, layout 'unknown'.
        surround = audio('pcm_s24le', 'unknown', 6)
        # Stereo into it is a 5.1 filter.
        # Stereo into it is a 5.1 filter.
        self.assertEqual(worker.speaker_filter(audio('pcm_s16le'), surround, 'keep'), 'pan=5.1|FL=FL|FR=FR')
        # Mixing down names 5.1 as the source layout.
        # Mixing down names 5.1 as the source layout.
        self.assertIn('channelmap=channel_layout=5.1', worker.speaker_filter(surround, audio('ac3'), 'mix'))

    # Scenario: the same two tracks have swapped titles in the two clips, so the clips need pairing by title.
    # Scenario: the same two tracks have swapped titles in the two clips, so the clips need pairing by title.
    def test_swapped_titles_ask_for_pairing(self):
        # Helper: a clip with one English track for each title.
        # Helper: a clip with one English track for each title.
        def movie(*titles):
            # Build the base clip.
            # Build the base clip.
            result = self.movie(*[('audio', 'eng', ())] * len(titles))
            # Give each track its title.
            # Give each track its title.
            for track, title in zip(result['streams'][1:], titles):
                # Set the title tag.
                # Set the title tag.
                track['tags']['title'] = title
            # Return the clip.
            # Return the clip.
            return result
        # Titles in opposite order.
        # Titles in opposite order.
        movies = [movie('Main', 'Alternate'), movie('Alternate', 'Main')]
        # Pairing is required.
        # Pairing is required.
        self.assertTrue(worker.needs_pairing(movies))
        # Suggest the layout.
        # Suggest the layout.
        rows = worker.suggest_layout(movies, [Fraction(9), Fraction(1)])
        # Each row matches the same title, so the second clip's tracks are swapped.
        # Each row matches the same title, so the second clip's tracks are swapped.
        self.assertEqual([row['cells'] for row in rows], [[1, 2], [2, 1]])

    # Scenario: each clip has two chapter sets (editions) and a different one is the default. The joined main set takes each clip's own default.
    # Scenario: each clip has two chapter sets (editions) and a different one is the default. The joined main set takes each clip's own default.
    def test_each_clips_main_chapter_set_joins_the_main_set(self):
        # Shorthand for parsing XML text.
        # Shorthand for parsing XML text.
        parse = worker.ElementTree.fromstring
        # Helper: an XML chapter list with editions A and B, where `default` is the default one.
        # Helper: an XML chapter list with editions A and B, where `default` is the default one.
        def tree(default):
            # One edition entry for each name, with a 4 second chapter named after the edition.
            # One edition entry for each name, with a 4 second chapter named after the edition.
            return parse('<Chapters>' + ''.join(
                f'<EditionEntry><EditionFlagDefault>{int(name == default)}</EditionFlagDefault><ChapterAtom>'
                '<ChapterTimeStart>00:00:00</ChapterTimeStart><ChapterTimeEnd>00:00:04</ChapterTimeEnd>'
                f'<ChapterDisplay><ChapterString>{name}</ChapterString></ChapterDisplay></ChapterAtom></EditionEntry>'
                for name in ('A', 'B')) + '</Chapters>')
        # Join the two clips' chapters (clip 2 starts at 4 s).
        # Join the two clips' chapters (clip 2 starts at 4 s).
        document = worker.joined_edition_document(
            [tree('A'), tree('B')], [(Fraction(0), None)] * 2, [Fraction(0), Fraction(4)],
            [(Fraction(0), Fraction(4)), (Fraction(4), Fraction(8))])
        # Reduce the joined chapters to one plain list.
        # Reduce the joined chapters to one plain list.
        main = worker.plain_chapter_document(document)
        # The main list holds A (clip 1's default) then B (clip 2's).
        # The main list holds A (clip 1's default) then B (clip 2's).
        self.assertEqual([node.text for node in main.iter('ChapterString')], ['A', 'B'])

    # Scenario: generated silence never counts as a second lossy conversion, and is written as 24-bit PCM.
    # Scenario: generated silence never counts as a second lossy conversion, and is written as 24-bit PCM.
    def test_silence_is_not_a_second_lossy_round(self):
        # A generated (silent) ac3 track.
        # A generated (silent) ac3 track.
        silent = dict(audio('ac3'), generated=True)
        # Using it adds no second loss.
        # Using it adds no second loss.
        self.assertFalse(worker.adds_second_loss(silent, audio('ac3')))
        # The silence for dts audio is pcm_s24le.
        # The silence for dts audio is pcm_s24le.
        self.assertEqual(worker.silence_format(audio('dts'))['codec_name'], 'pcm_s24le')

    # Scenario: pairings that name a track that does not exist, a negative track, or too few cells are refused.
    # Scenario: pairings that name a track that does not exist, a negative track, or too few cells are refused.
    def test_rejects_a_pairing_that_names_a_missing_track(self):
        # Two clips with one track each.
        # Two clips with one track each.
        movies = [self.movie(('audio', 'eng', ())), self.movie(('audio', 'eng', ()))]
        # Three bad layouts: track 7 missing, negative numbers, too few cells.
        # Three bad layouts: track 7 missing, negative numbers, too few cells.
        for layout in ([{'type': 'audio', 'template': [0, 1], 'cells': [1, 7]}],
                       [{'type': 'audio', 'template': [0, 1], 'cells': [-1, -1]}],
                       [{'type': 'audio', 'template': [0, 1], 'cells': [1]}]):
            # Each must raise ValueError.
            # Each must raise ValueError.
            with self.assertRaises(ValueError):
                # Read the layout.
                # Read the layout.
                worker.read_layout(layout, movies)


# Tests of cutting by frame number instead of seconds. A failure means a cut lands on the wrong picture.
# Tests of cutting by frame number instead of seconds. A failure means a cut lands on the wrong picture.
class FrameTests(unittest.TestCase):
    # Scenario: frame numbers count shown pictures starting at 1, not stored order.
    # Scenario: frame numbers count shown pictures starting at 1, not stored order.
    def test_frame_numbers_count_displayed_pictures_from_one(self):
        # Frames 5 to 7.
        # Frames 5 to 7.
        start, end = worker.frame_range_times(video(), worker.FrameNumber(5), worker.FrameNumber(7))
        # Times of the picture 5 start and the end of picture 7 (4/25 s and 7/25 s).
        # Times of the picture 5 start and the end of picture 7 (4/25 s and 7/25 s).
        self.assertEqual((start, end), (Fraction(4, 25), Fraction(7, 25)))
        # Picture 10 is the last, so no end cut is needed.
        # Picture 10 is the last, so no end cut is needed.
        self.assertEqual(worker.frame_range_times(video(), None, worker.FrameNumber(10)), (None, None))
        # A frame past the last picture is refused.
        # A frame past the last picture is refused.
        with self.assertRaises(ValueError):
            # Picture 11 does not exist.
            # Picture 11 does not exist.
            worker.frame_range_times(video(), None, worker.FrameNumber(11))

    # Scenario: a job with unit 'frames' keeps the frame numbers; frame 0 is invalid.
    # Scenario: a job with unit 'frames' keeps the frame numbers; frame 0 is invalid.
    def test_job_reads_frames_and_rejects_zero(self):
        # Read a job with start frame 1 and end frame 9.
        # Read a job with start frame 1 and end frame 9.
        [(start, end)] = worker.join_job_trims({'trims': [{'unit': 'frames', 'start': '1', 'end': '9'}]}, 1)
        # Start frame 1 is the first picture so means no cut; the end is frame 9.
        # Start frame 1 is the first picture so means no cut; the end is frame 9.
        self.assertEqual((start, end), (None, 9))
        # Frame 0 must raise.
        # Frame 0 must raise.
        with self.assertRaises(ValueError):
            # The call with start 0.
            # The call with start 0.
            worker.join_job_trims({'trims': [{'unit': 'frames', 'start': '0'}]}, 1)


# Tests of how the joined file's chapters and tags are built. A failure means chapters are missing, misplaced or named wrongly.
# Tests of how the joined file's chapters and tags are built. A failure means chapters are missing, misplaced or named wrongly.
class OutputTests(unittest.TestCase):
    # Scenario: clips with no chapters get a generated chapter named by position (Opening, Part 3, Closing); a clip that has one keeps its title.
    # Scenario: clips with no chapters get a generated chapter named by position (Opening, Part 3, Closing); a clip that has one keeps its title.
    def test_clips_without_chapters_are_named_by_position(self):
        # A clip with one chapter titled 'One'.
        # A clip with one chapter titled 'One'.
        chaptered = {'chapters': [{'start_time': '0', 'end_time': '10', 'tags': {'title': 'One'}}]}
        # Four clips, only the second has chapters.
        # Four clips, only the second has chapters.
        movies = [{}, chaptered, {}, {}]
        # Where each clip starts in the joined file.
        # Where each clip starts in the joined file.
        shifts = {0: Fraction(0), 1: Fraction(5), 2: Fraction(15), 3: Fraction(20)}
        # Each clip's start and end time in the joined file.
        # Each clip's start and end time in the joined file.
        bounds = {i: (shifts[i], shifts[i] + size) for i, size in enumerate((5, 10, 5, 5))}
        # Plan the chapters.
        # Plan the chapters.
        plan = worker.join_chapter_plan(movies, shifts, bounds)
        # First clip is Opening, last is Closing, middle ones Part N.
        # First clip is Opening, last is Closing, middle ones Part N.
        self.assertEqual([c['tags']['title'] for c, _ in plan], ['Opening', 'One', 'Part 3', 'Closing'])
        # With no chapters in any clip the plan is empty.
        # With no chapters in any clip the plan is empty.
        self.assertEqual(worker.join_chapter_plan([{}, {}], shifts, bounds), [])

    # Scenario: a negative shift (-21 ms) must not put a chapter before time 0.
    # Scenario: a negative shift (-21 ms) must not put a chapter before time 0.
    def test_no_chapter_is_planned_before_the_file_starts(self):
        # Two clips each with one chapter of 0 to 2 s.
        # Two clips each with one chapter of 0 to 2 s.
        movies = [{'chapters': [{'start_time': '0', 'end_time': '2', 'tags': {'title': 'One'}}]}] * 2
        # The first clip starts 21 ms early, the second at 2 s.
        # The first clip starts 21 ms early, the second at 2 s.
        shifts = {0: Fraction(-21, 1000), 1: Fraction(2)}
        # Plan with no bounds.
        # Plan with no bounds.
        plan = worker.join_chapter_plan(movies, shifts, {})
        # Shifted start and end of each planned chapter.
        # Shifted start and end of each planned chapter.
        self.assertEqual([(Fraction(chapter['start_time']) + shift, Fraction(chapter['end_time']) + shift)
                          for chapter, shift in plan],
                         [(0, Fraction(1979, 1000)), (2, 4)])
        # The clip's own chapter list is not changed.
        # The input data was not changed by planning.
        # The input data was not changed by planning.
        self.assertEqual(movies[0]['chapters'][0]['start_time'], '0')

    # Scenario: the chapter writer adds an IETF language code; that must not be seen as an edit of the user's chapters.
    # Scenario: the chapter writer adds an IETF language code; that must not be seen as an edit of the user's chapters.
    def test_added_language_code_is_not_treated_as_a_change(self):
        # Shorthand for parsing XML.
        # Shorthand for parsing XML.
        parse = worker.ElementTree.fromstring
        # The chapters as intended: language 'eng'.
        # The chapters as intended: language 'eng'.
        intended = parse('<C><ChapterLanguage>eng</ChapterLanguage></C>')
        # The chapters as read back, with an added ChapLanguageIETF 'en'.
        # The chapters as read back, with an added ChapLanguageIETF 'en'.
        written = parse('<C><ChapterLanguage>eng</ChapterLanguage><ChapLanguageIETF>en</ChapLanguageIETF></C>')
        # The added code is ignored: the values equal the intended ones.
        # The added code is ignored: the values equal the intended ones.
        self.assertEqual(worker.chapter_text_values(written, intended),
                         worker.chapter_text_values(intended, intended))
        # A real change: language 'und'.
        # A real change: language 'und'.
        changed = parse('<C><ChapterLanguage>und</ChapterLanguage></C>')
        # A real change must still show.
        # A real change must still show.
        self.assertNotEqual(worker.chapter_text_values(changed, intended),
                            worker.chapter_text_values(intended, intended))

    # Scenario: multiple editions and nested chapters can be joined, but ordered editions and segment links cannot (they refer to one file).
    # Scenario: multiple editions and nested chapters can be joined, but ordered editions and segment links cannot (they refer to one file).
    def test_refuses_only_chapters_tied_to_one_file(self):
        # Shorthand for parsing XML.
        # Shorthand for parsing XML.
        parse = worker.ElementTree.fromstring
        # Joinable cases.
        # Joinable cases.
        for document in (
                '<Chapters><EditionEntry/><EditionEntry/></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterAtom/></ChapterAtom></EditionEntry></Chapters>'):
            # Nothing blocks the join.
            # Nothing blocks the join.
            self.assertEqual(worker.unjoinable_chapters(parse(document)), [])
            # They do carry structure that a plain list would lose...
            # They do carry structure that a plain list would lose...
            self.assertTrue(worker.has_chapter_structure(parse(document)))
            # ...which is therefore reported as left out of the plain list.
            # ...which is therefore reported as left out of the plain list.
            self.assertTrue(worker.left_out_of_plain_list(parse(document)))
        # Unjoinable cases: an ordered edition, and a segment UID link to another file.
        # Unjoinable cases: an ordered edition, and a segment UID link to another file.
        for document in (
                '<Chapters><EditionEntry><EditionFlagOrdered>1</EditionFlagOrdered></EditionEntry></Chapters>',
                '<Chapters><EditionEntry><ChapterAtom><ChapterSegmentUID/></ChapterAtom></EditionEntry></Chapters>'):
            # Each must report a blocking problem.
            # Each must report a blocking problem.
            self.assertTrue(worker.unjoinable_chapters(parse(document)), document)

    # Scenario: three clips, the first with two editions (one with a nested chapter), the second with one, the third with none. Editions combine by position and the main one fills gaps.
    # Scenario: three clips, the first with two editions (one with a nested chapter), the second with one, the third with none. Editions combine by position and the main one fills gaps.
    def test_chapter_sets_combine_by_position_with_the_main_set_as_fallback(self):
        # Helper: XML text of one chapter with an ID, start and end seconds, and optional nested chapters.
        # Helper: XML text of one chapter with an ID, start and end seconds, and optional nested chapters.
        def atom(uid, start, end, inner=''):
            # Build the chapter element text.
            # Build the chapter element text.
            return (f'<ChapterAtom><ChapterUID>{uid}</ChapterUID><ChapterTimeStart>00:00:{start:02}</ChapterTimeStart>'
                    f'<ChapterTimeEnd>00:00:{end:02}</ChapterTimeEnd>{inner}</ChapterAtom>')
        # Shorthand for parsing XML.
        # Shorthand for parsing XML.
        parse = worker.ElementTree.fromstring
        # Clip 1: edition 1 (default, with a nested chapter) and edition 2.
        # Clip 1: edition 1 (default, with a nested chapter) and edition 2.
        two = parse('<Chapters><EditionEntry><EditionUID>1</EditionUID><EditionFlagDefault>1</EditionFlagDefault>'
                    + atom(10, 0, 8, atom(11, 2, 6)) + '</EditionEntry><EditionEntry><EditionUID>2</EditionUID>'
                    + atom(20, 0, 8) + '</EditionEntry></Chapters>')
        # Clip 2: just edition 1.
        # Clip 2: just edition 1.
        one = parse('<Chapters><EditionEntry><EditionUID>1</EditionUID>' + atom(10, 0, 8) + '</EditionEntry></Chapters>')
        # Join them: clip 3 has no chapters; offsets give each clip's start and end.
        # Join them: clip 3 has no chapters; offsets give each clip's start and end.
        document = worker.joined_edition_document(
            [two, one, None], [(Fraction(0), None), (Fraction(4), Fraction(4)), (Fraction(0), None)],
            [Fraction(0), Fraction(8), Fraction(12)],
            [(Fraction(0), Fraction(8)), (Fraction(8), Fraction(12)), (Fraction(12), Fraction(15))])
        # The joined editions.
        # The joined editions.
        editions = document.findall('EditionEntry')
        # Two editions: the maximum of any clip.
        # Two editions: the maximum of any clip.
        self.assertEqual(len(editions), 2)
        # Check each edition.
        # Check each edition.
        for edition in editions:
            # Seconds digits of each chapter's start and end.
            # Seconds digits of each chapter's start and end.
            times = [(a.findtext('ChapterTimeStart')[6:8], a.findtext('ChapterTimeEnd')[6:8])
                     for a in edition.findall('ChapterAtom')]
            # Three chapters per edition: one for each clip, back to back, with the main edition standing in where a clip lacks that one.
            # Three chapters per edition: one for each clip, back to back, with the main edition standing in where a clip lacks that one.
            self.assertEqual(times, [('00', '08'), ('08', '12'), ('12', '15')])
        # The nested chapter of the first edition.
        # The nested chapter of the first edition.
        nested = editions[0].find('ChapterAtom/ChapterAtom')
        # It keeps its start of 2 s.
        # It keeps its start of 2 s.
        self.assertEqual(nested.findtext('ChapterTimeStart')[6:8], '02')
        # All chapter IDs.
        # All chapter IDs.
        identifiers = [node.text for node in document.iter('ChapterUID')]
        # No ID is used twice (they must be unique in a file).
        # No ID is used twice (they must be unique in a file).
        self.assertEqual(len(identifiers), len(set(identifiers)))
        # Flatten to a plain chapter list.
        # Flatten to a plain chapter list.
        plain = worker.plain_chapter_document(document)
        # One edition only.
        # One edition only.
        self.assertEqual(len(plain.findall('EditionEntry')), 1)
        # Nested chapters are flattened away.
        # Nested chapters are flattened away.
        self.assertIsNone(plain.find('EditionEntry/ChapterAtom/ChapterAtom'))

    # Scenario: a chapter shifted by -21 ms is clamped to 0 in the joined set.
    # Scenario: a chapter shifted by -21 ms is clamped to 0 in the joined set.
    def test_a_chapter_set_does_not_start_before_the_file(self):
        # One chapter from 0 to 2 s.
        # One chapter from 0 to 2 s.
        tree = worker.ElementTree.fromstring(
            '<Chapters><EditionEntry><ChapterAtom><ChapterTimeStart>00:00:00</ChapterTimeStart>'
            '<ChapterTimeEnd>00:00:02</ChapterTimeEnd></ChapterAtom></EditionEntry></Chapters>')
        # Join with a -21 ms shift.
        # Join with a -21 ms shift.
        document = worker.joined_edition_document([tree], [(Fraction(0), Fraction(2))], {0: Fraction(-21, 1000)},
                                                  {0: (0, 2)})
        # The resulting chapter.
        # The resulting chapter.
        atom = document.find('EditionEntry/ChapterAtom')
        # Start is 0 (not negative) and the end is 1.979 s.
        # Start is 0 (not negative) and the end is 1.979 s.
        self.assertEqual([worker.chapter_seconds(atom.findtext(tag))
                          for tag in ('ChapterTimeStart', 'ChapterTimeEnd')], [0, Fraction(1979, 1000)])

    # Scenario: MKVToolNix statistic tags (bit rate, duration) are dropped, but a disc source id is kept.
    # Scenario: MKVToolNix statistic tags (bit rate, duration) are dropped, but a disc source id is kept.
    def test_statistics_are_ignored_and_disc_identifier_kept(self):
        # Read the tags of a stream.
        # Read the tags of a stream.
        tags = worker.user_tags({'tags': {'BPS-eng': '1', 'DURATION-eng': '2', 'SOURCE_ID-eng': 'x', 'title': 't'}})
        # Only the title and source id remain, with lower-case names.
        # Only the title and source id remain, with lower-case names.
        self.assertEqual(tags, {'source_id': 'x', 'title': 't'})


# Tests of repairing a delayed start of Dolby audio explained by its lead-in samples (the decoder priming). A failure means an unrelated offset is 'repaired'.
# Tests of repairing a delayed start of Dolby audio explained by its lead-in samples (the decoder priming). A failure means an unrelated offset is 'repaired'.
class DolbyLeadInTests(unittest.TestCase):
    # Test helper: run delayed_dolby_start with a fake ffprobe reply giving the first packet's time and skipped samples.
    # Test helper: run delayed_dolby_start with a fake ffprobe reply giving the first packet's time and skipped samples.
    def found(self, start, pts, skip):
        # The fake reply.
        # The fake reply.
        reply = {'packets': [{'pts_time': pts, 'side_data_list': [{'skip_samples': skip}] if skip else []}]}
        # Pretend a tool path and the command output.
        # Pretend a tool path and the command output.
        with patch.object(worker, 'tool', return_value='ffprobe'), \
                patch.object(worker, 'run', return_value=worker.json.dumps(reply)):
            # Ask whether the start is explained by the lead-in.
            # Ask whether the start is explained by the lead-in.
            return worker.delayed_dolby_start(Path('a.mkv'), {'index': 1, 'start_time': start, 'sample_rate': '48000'})

    # Scenario: only a 5 ms start that matches 256 skipped samples at 48 kHz is repaired; others give None.
    # Scenario: only a 5 ms start that matches 256 skipped samples at 48 kHz is repaired; others give None.
    def test_only_an_offset_explained_by_the_lead_in_is_repaired(self):
        # 5 ms offset and 256 samples (5.33 ms): repaired, returning both numbers.
        # 5 ms offset and 256 samples (5.33 ms): repaired, returning both numbers.
        self.assertEqual(self.found('0.005000', '0.000', 256), (Fraction('0.005'), Fraction(256, 48000)))
        # No offset: nothing to repair.
        # No offset: nothing to repair.
        self.assertIsNone(self.found('0.000000', '0.000', 256))
        # A 0.5 s offset is not explained by the lead-in.
        # A 0.5 s offset is not explained by the lead-in.
        self.assertIsNone(self.found('0.500000', '0.000', 256))
        # No skipped samples: not explained.
        # No skipped samples: not explained.
        self.assertIsNone(self.found('0.005000', '0.000', 0))


# Tests of checking that a converted file's first picture time matches the source, allowing for different time units.
# Tests of checking that a converted file's first picture time matches the source, allowing for different time units.
class StartOffsetTests(unittest.TestCase):
    # Test helper: run verify_video_offset with fake earliest times (source first, output second).
    # Test helper: run verify_video_offset with fake earliest times (source first, output second).
    def check(self, earliest):
        # Source: starts at 0.04 s, time base 1/1000.
        # Source: starts at 0.04 s, time base 1/1000.
        source = {'index': 0, 'codec_type': 'video', 'start_time': '0.040000', 'time_base': '1/1000'}
        # Output: starts at 0 s, time base 1/90000 (the MP4 style).
        # Output: starts at 0 s, time base 1/90000 (the MP4 style).
        output = dict(source, start_time='0.000000', time_base='1/90000')
        # Return the given times in order.
        # Return the given times in order.
        with patch.object(worker, 'earliest_presentation_time', side_effect=earliest):
            # Run the verification.
            # Run the verification.
            worker.verify_video_offset('in.mkv', source, 'out.mp4', output)

    # Scenario: both files show the first picture at 0, so it passes.
    # Scenario: both files show the first picture at 0, so it passes.
    def test_accepts_same_earliest_picture(self):
        # No exception expected.
        # No exception expected.
        self.check(['0.000000', '0.000000'])

    # Scenario: the source's first picture is at 0.04 s but the output's is at 0; that shift is an error.
    # Scenario: the source's first picture is at 0.04 s but the output's is at 0; that shift is an error.
    def test_rejects_a_real_shift(self):
        # It must raise.
        # It must raise.
        with self.assertRaises(RuntimeError):
            # The shifted case.
            # The shifted case.
            self.check(['0.040000', '0.000000'])


# Tests of comparing H.265 (HEVC) setup data while ignoring the 'array completeness' bit.
# Tests of comparing H.265 (HEVC) setup data while ignoring the 'array completeness' bit.
class HevcSetupTests(unittest.TestCase):
    # Test helper: build minimal HEVC decoder setup bytes with a completeness mark and one parameter set.
    # Test helper: build minimal HEVC decoder setup bytes with a completeness mark and one parameter set.
    def setup_data(self, mark, parameter=b'abc'):
        # Fixed header: version 1, 21 bytes of fields, then a length-size byte.
        # Fixed header: version 1, 21 bytes of fields, then a length-size byte.
        header = bytes([1]) + bytes(21) + bytes([1])
        # Array byte (mark bit plus type 32), count 1, length, and the parameter bytes.
        # Array byte (mark bit plus type 32), count 1, length, and the parameter bytes.
        return header + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big') + parameter

    # Scenario: setup data differing only in the completeness bit compares equal; different parameter bytes do not.
    # Scenario: setup data differing only in the completeness bit compares equal; different parameter bytes do not.
    def test_completeness_mark_does_not_count(self):
        # The cleaning function.
        # The cleaning function.
        clean = worker.hevc_setup_without_completeness
        # Mark set or clear gives the same result.
        # Mark set or clear gives the same result.
        self.assertEqual(clean(self.setup_data(0x80)), clean(self.setup_data(0)))
        # A different parameter byte must differ.
        # A different parameter byte must differ.
        self.assertNotEqual(clean(self.setup_data(0)), clean(self.setup_data(0, b'abd')))

    # Scenario: truncated or empty setup data gives None, which makes the caller compare exact bytes.
    # Scenario: truncated or empty setup data gives None, which makes the caller compare exact bytes.
    def test_unreadable_setup_data_is_left_to_the_exact_comparison(self):
        # Cut the last byte.
        # Cut the last byte.
        self.assertIsNone(worker.hevc_setup_without_completeness(self.setup_data(0)[:-1]))
        # Empty data.
        # Empty data.
        self.assertIsNone(worker.hevc_setup_without_completeness(b''))


# Tests of picture rotation (the display matrix). Clips turned differently must not be joined as if alike.
# Tests of picture rotation (the display matrix). Clips turned differently must not be joined as if alike.
class OrientationTests(unittest.TestCase):
    # Test helper: a video stream with a display matrix built from the four numbers a, b, c, d of a 2x2 turn.
    # Test helper: a video stream with a display matrix built from the four numbers a, b, c, d of a 2x2 turn.
    def track(self, *turn):
        # The first two matrix rows, each padded with 0.
        # The first two matrix rows, each padded with 0.
        rows = (turn[:2] + (0,), turn[2:] + (0,))
        # Format as ffprobe prints it: fixed-point (65536 = 1.0) numbers on lines.
        # Format as ffprobe prints it: fixed-point (65536 = 1.0) numbers on lines.
        text = ''.join(f'\n0000000{n}: ' + ' '.join(str(round(v * 65536)) for v in row) for n, row in enumerate(rows))
        # The last row (0 0 1073741824 is 2^30, the 1.0 of 2.30 format).
        # The last row (0 0 1073741824 is 2^30, the 1.0 of 2.30 format).
        text += '\n00000002: 0 0 1073741824\n'
        # The stream dictionary with the matrix as side data.
        # The stream dictionary with the matrix as side data.
        return {'codec_type': 'video', 'side_data_list': [{'side_data_type': 'Display Matrix', 'displaymatrix': text}]}

    # Scenario: a stream turned 90 degrees anticlockwise has a different signature from an upright one.
    # Scenario: a stream turned 90 degrees anticlockwise has a different signature from an upright one.
    def test_turned_clips_do_not_match_upright_ones(self):
        # A video with no matrix: upright.
        # A video with no matrix: upright.
        upright = worker.join_track_signature({'codec_type': 'video'})
        # A 90 degree turn.
        # A 90 degree turn.
        turned = worker.join_track_signature(self.track(0, -1, 1, 0))
        # Upright by name.
        # Upright by name.
        self.assertEqual(upright['orientation'], 'upright')
        # The turn is named.
        # The turn is named.
        self.assertEqual(turned['orientation'], 'turned 90° anticlockwise')
        # The identity matrix is the same as no matrix.
        # The identity matrix is the same as no matrix.
        self.assertEqual(upright, worker.join_track_signature(self.track(1, 0, 0, 1)))
        # Turned and upright differ.
        # Turned and upright differ.
        self.assertNotEqual(upright, turned)

    # Scenario: a 10 degree tilt is not called upright.
    # Scenario: a 10 degree tilt is not called upright.
    def test_a_slight_tilt_is_not_upright(self):
        # The orientation is not 'upright'.
        # The orientation is not 'upright'.
        self.assertNotEqual(worker.video_orientation(self.track(0.98, -0.174, 0.174, 0.98)), 'upright')

    # Scenario: only a Matroska projection block that is a plain turn may be written out to MP4/MOV; other projections (360 video and so on) must not.
    # A failure means a special projection would be dropped silently when the file is converted.
    def test_only_plain_turning_projections_may_leave_matroska(self):
        # Helper: build one tiny EBML-style element: a 2-byte id, a 1-byte length (0x80 marks it) and the value.
        part = lambda kind, value: kind.to_bytes(2, 'big') + bytes([0x80 | len(value)]) + value
        # Helper: an angle as an 8-byte big-endian double (struct '>d').
        angle = lambda degrees: struct.pack('>d', degrees)
        # The function under test: True only when the data holds nothing but a plain turn.
        allowed = worker.stereo_video.only_orientation
        # Projection type 0 (rectangular) plus a 90 degree roll: allowed.
        self.assertTrue(allowed(part(0x7671, b'\x00') + part(0x7675, angle(90))))
        # A 180 degree pose angle alone: allowed.
        self.assertTrue(allowed(part(0x7673, angle(180))))
        # Projection type 1 (not rectangular): not allowed.
        self.assertFalse(allowed(part(0x7671, b'\x01')))
        # A 30 degree turn is not one of the plain turns: not allowed.
        self.assertFalse(allowed(part(0x7673, angle(30))))
        # A different element (the projection's private data): not allowed.
        self.assertFalse(allowed(part(0x7672, b'\x00')))
        # Truncated data cannot be understood, so it is refused.
        self.assertFalse(allowed(b'\x76'))


# Tests of the codec name (tag) written for H.265 so Apple players accept it (hvc1 rather than hev1).
class AppleHevcNameTests(unittest.TestCase):
    # Scenario: pins one line of remux_helper.py as text. A failure means the rule for when to apply the Apple name changed, so check it by hand.
    # This test reads source text, so that line must not be split or have comments placed inside it.
    def test_remux_names_hevc_for_apple_unless_the_source_is_already_quicktime(self):
        # Read the worker's source text.
        source = (Path(__file__).resolve().parents[1] / 'src' / 'remux_helper.py').read_text()
        # The exact condition must still be present.
        self.assertIn("if apple_hevc or 'mp4' not in before['format']['format_name'].split(','):", source)

    # Scenario: hevc video gets 'hvc1'; h264 gets nothing; Dolby Vision profile 5 gets nothing (it needs its own name).
    def test_joined_hevc_gets_the_name_apple_players_need(self):
        # H.265 gets hvc1.
        self.assertEqual(worker.apple_hevc_tag({'codec_type': 'video', 'codec_name': 'hevc'}), 'hvc1')
        # H.264 needs no change.
        self.assertIsNone(worker.apple_hevc_tag({'codec_type': 'video', 'codec_name': 'h264'}))
        # H.265 with a Dolby Vision profile 5 configuration record.
        five = {'codec_type': 'video', 'codec_name': 'hevc',
                'side_data_list': [{'side_data_type': 'DOVI configuration record', 'dv_profile': 5}]}
        # No hvc1 tag for it.
        self.assertIsNone(worker.apple_hevc_tag(five))


# Tests of track flags (visual impaired, default and so on) surviving a plain copy. A failure means accessibility flags are lost silently.
class TrackFlagTests(unittest.TestCase):
    # Test helper: a one-track audio clip with the given disposition flags.
    def movie(self, **flags):
        # The stream with the flags.
        return {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'ac3', 'disposition': flags}]}

    # Scenario: flags set on the source but missing from the output are reported by name; a flag set to 0 does not count.
    def test_flags_that_did_not_arrive_are_named(self):
        # The function that lists lost flags.
        lost = worker.plain_copy.lost_roles
        # Source with two flags set and default off.
        before = self.movie(visual_impaired=1, descriptions=1, default=0)
        # Output kept the flag; descriptions is the same flag in a second spelling, so nothing is lost.
        self.assertEqual(lost(before, self.movie(visual_impaired=1), '.mkv'), [])
        # Output has no flags: the visual impaired flag is reported for track 1.
        self.assertEqual(lost(before, self.movie(), '.mkv'), ['visual impaired flag on track 1'])

    # Scenario: the copy command sets flags for each track explicitly, so FFmpeg does not guess.
    def test_every_track_has_its_flags_stated(self):
        # Build the command.
        command = worker.plain_copy.command('ffmpeg', 'in.ts', 'out.mkv', self.movie(), '.mkv')
        # Track 0's flags are written, here as none ('0').
        self.assertEqual(command[command.index('-disposition:0') + 1], '0')
        # Passthrough timestamps are requested, so times are copied unchanged.
        self.assertIn('passthrough', command)


# Tests of audio priming (samples skipped at the start) and end padding when sections are joined. A failure means a join changes sound timing or hides a change.
class PrimingTests(unittest.TestCase):
    # Scenario: newer and older FFprobe print the same facts under different field names; both must be understood.
    def test_both_names_of_priming_and_end_padding_are_read(self):
        # The newer ffprobe spelling.
        new = ('packet|stream_index=1|pts_time=-0.021333|side_datum/skip_samples:skip_samples=1024|'
               'side_datum/skip_samples:discard_padding=512')
        # The older spelling.
        old = 'stream_index=1|pts_time=-0.021333|skip_samples=1024|discard_padding=512'
        # Check both.
        for line in (new, old):
            # Parse the line into a dictionary.
            fields = worker.packet_fields(line)
            # Both give skip 1024 and padding 512 (as text).
            self.assertEqual((fields['skip_samples'], fields['discard_padding']), ('1024', '512'), line)

    def check(self, written, lined_up=()):
        """Join two sections of one sound track, each of two packets with priming and end padding."""
        # Helper: one packet row as the scanner reports it.
        def row(pts, digest, skip=0, padding=0):
            # The basic fields: time, duration, content hash and the key flag.
            fields = {'pts_time': str(pts), 'duration_time': '0.02', 'data_hash': digest, 'flags': 'K'}
            # Add the skip only if there is one.
            if skip:
                # Store as text, as ffprobe does.
                fields['skip_samples'] = str(skip)
            # Add end padding only if there is some.
            if padding:
                # Store as text.
                fields['discard_padding'] = str(padding)
            # Return the row.
            return fields

        # Sections a and b, each two packets: the first with priming 1024, the second with end padding 512.
        parts = {'a': [row(0, 'a1', 1024), row(0.02, 'a2', padding=512)],
                 'b': [row(0, 'b1', 1024), row(0.02, 'b2', padding=512)]}
        # The joined file as it should be: section a, then section b shifted by 0.04 s.
        joined = [dict(entry, pts_time=str(round(float(entry['pts_time']) + offset, 3)))
                  for name, offset in (('a', 0), ('b', 0.04)) for entry in parts[name]]
        # Apply the test's damage to the chosen joined packets.
        for number, changes in written.items():
            # Overwrite the fields that the test wants changed.
            joined[number].update(changes)
        # A one-track audio probe result.
        movie = {'streams': [{'index': 0, 'codec_type': 'audio'}]}

        # A fake scanner: reports packets from `parts` for the sections and from `joined` for the output.
        def scan(path, consume):
            # Choose the packet list by file name; unknown names get the joined list.
            for entry in parts.get(path.name, joined):
                # Hand each packet to the verifier as track 0.
                consume(0, entry)

        # The verifier fills this with the tracks and packets whose priming was dropped and accepted.
        primed = {}
        # Use a temporary folder and the fake scanner and probe.
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'scan_join_packets', side_effect=scan), \
                patch.object(worker, 'probe', return_value=movie):
            # Run the verifier; it raises ValueError for a priming or padding change it does not accept.
            worker.verify_join_packets([Path('a'), Path('b')], Path('joined'), [movie, movie], Path(folder), primed,
                                       lined_up=lined_up)
        # Return what it accepted.
        return primed

    # Scenario: nothing changed. No exception, and nothing needed accepting.
    def test_unchanged_priming_and_padding_pass(self):
        # Empty result.
        self.assertEqual(self.check({}), {})

    # Scenario: Matroska joins drop the priming of a later section's first packet; that one change is accepted and reported.
    def test_only_a_later_sections_first_packet_may_lose_its_skip(self):
        # Packet 2 (section b first packet) lost 1024: accepted and noted as (section 1, track 0).
        self.assertEqual(self.check({2: {'skip_samples': '0'}}), {(1, 0): 1024})

    # Scenario: any other change to priming or end padding is refused. A failure means a change slips through unseen.
    def test_every_other_change_fails(self):
        # Each case: a name and the damage.
        cases = {'the first section lost its priming': {0: {'skip_samples': '0'}},
                 'a later skip changed to another value': {2: {'skip_samples': '512'}},
                 'a later packet gained a skip': {3: {'skip_samples': '1024'}},
                 'a later first packet gained end padding': {2: {'discard_padding': '1'}},
                 'the first section lost its end padding': {1: {'discard_padding': '0'}},
                 'a later section changed its end padding': {3: {'discard_padding': '100'}},
                 'a later section lost its end padding': {3: {'discard_padding': '0'}}}
        # Run each case.
        for name, written in cases.items():
            # Each must raise with the 'priming or end padding' message.
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'priming or end padding'):
                # Run the damaged case.
                self.check(written)

    # Scenario: in MP4 and MOV joins a lined-up track places its sound from the sources' own facts, so losing priming or padding is allowed there, but other changes are not.
    def test_a_lined_up_track_may_lose_priming_and_padding_on_any_section(self):
        # In MP4 and MOV joins the layout places such tracks from the sources' own facts (4.12).
        # Four losses on a lined-up track are all accepted; two are noted as accepted.
        self.assertEqual(self.check({0: {'skip_samples': '0'}, 1: {'discard_padding': '0'},
                                     2: {'skip_samples': '0'}, 3: {'discard_padding': '0'}}, lined_up={0}),
                         {(0, 0): 1024, (1, 0): 1024})
        # Changes that are still refused.
        cases = {'a skip changed to another value': {0: {'skip_samples': '512'}},
                 'a later packet gained a skip': {3: {'skip_samples': '1024'}},
                 'a section changed its end padding': {3: {'discard_padding': '100'}},
                 'a packet gained end padding': {2: {'discard_padding': '1'}}}
        # Run each case.
        for name, written in cases.items():
            # Each must raise.
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'priming or end padding'):
                # With the track marked lined up.
                self.check(written, lined_up={0})

    # Scenario: how many extra sound packets are kept before a cut for each codec, and which codecs can be lined up.
    def test_mp4_and_mov_joins_keep_more_sound_before_a_cut_for_every_lined_up_codec(self):
        # Two packets for most codecs, three for mp3.
        self.assertEqual([worker.join_priming(codec) for codec in ('aac', 'ac3', 'eac3', 'pcm_s16le', 'mp3')],
                         [2, 2, 2, 2, 3])
        # These codecs can be lined up.
        for codec in ('aac', 'mp3', 'mp2', 'ac3', 'eac3', 'dts', 'pcm_s24le'):
            # Each must return True.
            self.assertTrue(worker.can_line_up(codec), codec)
        # These cannot (and None, for no codec).
        for codec in ('alac', 'flac', 'opus', 'vorbis', 'truehd', None):
            # Each must return False.
            self.assertFalse(worker.can_line_up(codec), codec)

    # Scenario: when a track has priming, the cut keeps one more sound packet before the start than normal.
    def test_an_aac_cut_keeps_one_packet_more(self):
        # Video in open-GOP order and 20 sound packets of 20 ms.
        packets = {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}
        # Plan a cut from 0.2 s to 0.25 s with track 1 primed.
        kept, *_ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), Fraction('0.25'), primed={1})
        # Sound packets 7 to 13: one more than without priming (which starts at 8).
        self.assertEqual(kept[1], list(range(7, 14)))
        # A cut with no start but an end.
        whole, *_ = worker.plan_clip_trim(packets, 0, None, Fraction('0.25'), primed={1})
        # It starts at packet 0.
        self.assertEqual(whole[1][0], 0)
        # No packet is listed twice.
        self.assertEqual(len(whole[1]), len(set(whole[1])))

    # Scenario: exact-start planning also keeps the priming packet before the chosen picture (plans in docs/plans/exact-starts.md).
    def test_exact_starts_keep_it_too(self):
        # Fifteen pictures and thirty 20 ms sound packets.
        packets = {0: [packet(Fraction(i, 25), key=i % 5 == 0) for i in range(15)],
                   1: [packet(Fraction(i, 50), '0.02') for i in range(30)]}
        # Either way the sound starts at the chosen picture, with its priming packet before that.
        # Two ways of starting exactly: with a lead-in or by recompressing.
        for method, first in (('lead-in', 13), ('recompress', 13)):
            # The chosen method and the picture numbers around the wanted start.
            choice = {'method': method, 'wanted': 7, 'first_key': 5, 'next_key': 10}
            # Plan with track 1 primed.
            plan = worker.plan_exact_start(packets, 0, Fraction(7, 25), None, set(), choice, primed={1})
            # The first sound packet kept is 13 in both cases.
            self.assertEqual(plan['kept'][1][0], first, method)

    # Scenario: how many AAC packets are kept before the cut depends on the output type, the section position and the priming needed.
    def test_the_packets_kept_before_an_aac_cut_depend_on_output_and_place(self):
        # Video and 20 sound packets.
        packets = {0: video(), 1: [packet(Fraction(i, 50), '0.02') for i in range(20)]}
        # The section's first picture is the keyframe at 0.16 s, where sound packet 8 starts.
        # Cases: priming packets needed, MP4/MOV output or not, first section or not, and the expected packets kept before.
        for needed, quicktime, first, before in ((1, False, True, 1), (3, False, True, 3), (3, False, False, 1),
                                                 (1, True, False, 2), (1, True, True, 2), (3, True, False, 3),
                                                 (30, True, False, 8)):
            # Plan the cut with these settings.
            kept, *_ = worker.plan_clip_trim(packets, 0, Fraction('0.2'), Fraction('0.25'), primed={1: needed},
                                             aac={1}, quicktime=quicktime, first_section=first)
            # The first kept sound packet is 8 minus the expected number kept before the cut.
            self.assertEqual(kept[1][0], 8 - before, (needed, quicktime, first))

    # Scenario: for MP4/MOV, every AAC packet that starts before the pictures end is kept; elsewhere a packet is kept by its middle.
    def test_mp4_and_mov_keep_every_aac_packet_that_starts_before_the_pictures_end(self):
        # The pictures end at 0.28 s, plus the reordering rule. Packets start 5 ms after each 20 ms step.
        # Video plus two sound tracks whose packets start 5 ms and 15 ms into each 20 ms step.
        packets = {0: video(), 1: [packet(Fraction(4 * i + 1, 200), '0.02') for i in range(20)],
                   2: [packet(Fraction(4 * i + 3, 200), '0.02') for i in range(20)]}
        # Three combinations of output type and AAC marking.
        for quicktime, aac, last in ((False, {1}, '0.265'), (True, {1}, '0.265'), (True, set(), '0.265')):
            # Plan with the end at 0.28 s.
            kept, _, until = worker.plan_clip_trim(packets, 0, None, Fraction('0.28'), aac=aac, quicktime=quicktime)
            # The last kept packet of track 1 starts at 0.265 s.
            self.assertEqual(packets[1][kept[1][-1]]['pts'], Fraction(last), (quicktime, aac))
        # A packet whose middle is after the end is kept only for AAC into MP4 or MOV.
        # Collect the last kept time of track 2 for each combination.
        whole = {}
        # Three combinations.
        for quicktime, aac in ((False, {2}), (True, set()), (True, {2})):
            # Plan again.
            kept, _, until = worker.plan_clip_trim(packets, 0, None, Fraction('0.28'), aac=aac, quicktime=quicktime)
            # Remember the last kept packet's time.
            whole[quicktime, bool(aac)] = packets[2][kept[2][-1]]['pts']
        # The cut end is exactly 0.28 s.
        self.assertEqual(until, Fraction('0.28'))
        # Only AAC into MP4/MOV keeps the packet that starts at 0.275 s; the others stop at 0.255 s.
        self.assertEqual(whole, {(False, True): Fraction('0.255'), (True, False): Fraction('0.255'),
                                 (True, True): Fraction('0.275')})

    def lengthen(self, written, codec='aac'):
        """Two sections of AAC whose last packet is stored short, as FFmpeg writes end padding in Matroska."""
        # Helper: one packet row with a time, hash and duration (default 21 ms, an AAC frame at 48 kHz is about 21.3 ms).
        def row(pts, digest, duration='0.021'):
            # The row dictionary.
            return {'pts_time': str(pts), 'duration_time': duration, 'data_hash': digest, 'flags': 'K'}

        # Two sections; each last packet is stored short (11 ms).
        parts = {'a': [row('0', 'a1'), row('0.021', 'a2', '0.011')], 'b': [row('0', 'b1'), row('0.021', 'b2', '0.011')]}
        # The joined file as expected: the short last packets are stored as full 21 ms frames.
        joined = [row('0', 'a1'), row('0.021', 'a2', '0.021'), row('0.043', 'b1'), row('0.064', 'b2', '0.021')]
        # Apply the test's duration changes.
        for number, duration in written.items():
            # Set the new duration text.
            joined[number]['duration_time'] = duration
        # A one-track probe result for the chosen codec.
        movie = {'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': codec, 'sample_rate': '48000'}]}

        # A fake scanner as in the priming check.
        def scan(path, consume):
            # Pick the packet list by file name.
            for entry in parts.get(path.name, joined):
                # Hand each packet over as track 0.
                consume(0, entry)

        # The verifier records accepted last-packet lengthenings here.
        ended = {}
        # Temporary folder with the fake scanner, probe and a frame length of 1024 samples.
        with tempfile.TemporaryDirectory() as folder, patch.object(worker, 'scan_join_packets', side_effect=scan), \
                patch.object(worker, 'probe', return_value=movie), \
                patch.object(worker, 'sound_frame_length', return_value=1024):
            # Run the verifier with the `ended` dictionary.
            worker.verify_join_packets([Path('a'), Path('b')], Path('joined'), [movie, movie], Path(folder),
                                       ended=ended)
        # Return what it accepted.
        return ended

    # Scenario: a section's last packet stored short may be written as one full frame; the verifier notes by how many samples (1024 - 528).
    def test_a_sections_last_packet_may_become_one_full_frame(self):
        # Both sections are accepted and noted.
        self.assertEqual(self.lengthen({}), {(0, 0): 1024 - 528, (1, 0): 1024 - 528})
        # If the durations are unchanged nothing needs noting.
        self.assertEqual(self.lengthen({1: '0.011', 3: '0.011'}), {})

    # Scenario: any other duration change is refused: wrong amounts, first packets, and any codec but AAC.
    def test_every_other_duration_change_fails(self):
        # Each case is the damage and the codec.
        cases = {'lengthened short of a frame': ({1: '0.016'}, 'aac'),
                 'lengthened past a frame': ({1: '0.032'}, 'aac'), 'shortened': ({1: '0.005'}, 'aac'),
                 'a first packet changed': ({0: '0.030'}, 'aac'), 'a later first packet changed': ({2: '0.011'}, 'aac'),
                 'not AAC': ({}, 'ac3')}
        # Run each case.
        for name, (written, codec) in cases.items():
            # Each must raise a 'packet duration' error.
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'packet duration'):
                # Run the case.
                self.lengthen(written, codec)

    # Scenario: the skip is read from the packet if it has one, otherwise from the track's initial padding, otherwise 0.
    def test_the_declared_skip_comes_from_the_packet_or_the_track(self):
        # The packet's own skip wins.
        self.assertEqual(worker.declared_skip({}, [{'skip': 1024}]), 1024)
        # A zero packet skip falls back to the track's 312.
        self.assertEqual(worker.declared_skip({'initial_padding': 312}, [{'skip': 0}]), 312)
        # No information: 0.
        self.assertEqual(worker.declared_skip({}, []), 0)

    # Scenario: hvcc_units lists the NAL units (parameter sets) stored in HEVC setup data, in order, and refuses truncated data.
    def test_stored_setup_units_are_listed_in_order(self):
        # Helper: one array of setup units of one type.
        def entry(kind, *units):
            # Each unit is a 2-byte length then its bytes.
            body = b''.join(len(unit).to_bytes(2, 'big') + unit for unit in units)
            # The array header: completeness bit with the type, a 2-byte count, then the body.
            return bytes([0x80 | kind]) + len(units).to_bytes(2, 'big') + body

        # Setup data: version, fixed fields, 2 arrays: a VPS (type 32) and an SPS array (type 33) with two units.
        data = bytes([1]) + bytes(21) + bytes([2]) + entry(32, b'vps') + entry(33, b'sps', b'two')
        # Three units come back in order.
        self.assertEqual(worker.hvcc_units(data), [(32, b'vps'), (33, b'sps'), (33, b'two')])
        # Data with no arrays gives an empty list.
        self.assertEqual(worker.hvcc_units(b'\0\0\0\x01'), [])
        # Truncated data must raise.
        with self.assertRaises(ValueError):
            # Drop the last byte.
            worker.hvcc_units(data[:-1])


# Tests that really join generated clips with FFmpeg and MKVToolNix (exact-starts plan 4.10): pictures must be identical and sound must stay in step.
# Skipped without libx264, libx265 and mkvmerge. A failure means a real join changes pictures or moves sound.
@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class GeneratedJoinTests(unittest.TestCase):
    """The checks of docs/plans/exact-starts.md 4.10. Sound position is measured in SoundPositionTests."""

    # Runs once for the class: makes four clips of each kind (H.264 in MP4, HEVC in MOV) and their timed sound.
    @classmethod
    def setUpClass(cls):
        # A scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember its path.
        cls.folder = Path(folder.name)
        # Four clips of each kind: H.264 in MP4 and HEVC in MOV.
        cls.clips = {kind: [media.make_clip(cls.folder / f'{kind}-{n}{extension}', kind, n) for n in range(4)]
                     for kind, extension in ((media.H264, '.mp4'), (media.HEVC, '.mov'))}
        # The timed sound of each clip, used to measure sound position later.
        cls.sound = {kind: [media.timed_sound(clip, media.KINDS[kind][1]) for clip in clips]
                     for kind, clips in cls.clips.items()}

    def refused(self, clips, name, trims=None):
        """A join that must stop with notice I and save nothing. Returns why it stopped."""
        # Where the output would be.
        output = self.folder / name
        # The job dictionary.
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        # Add trims when given.
        if trims:
            # Trims go under their key.
            job['trims'] = trims
        # Stub the run log, silence output, capture the failure report, and expect a SystemExit.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            # Run the job; it must stop.
            worker.run_join_job(job)
        # Nothing was saved.
        self.assertFalse(output.exists())
        # The failure's stage and message.
        stage, error = failed.call_args.args
        # It failed at the line-up step.
        self.assertEqual(stage, 'Lining up the sound at each join point')
        # The message states the sound would be out of step.
        self.assertTrue(str(error).startswith('Joining into MP4 or MOV would put the sound out of step, because '),
                        str(error))
        # The message says to choose MKV and that nothing was saved.
        self.assertIn('Choose MKV, which keeps it in step. Nothing was saved.', str(error))
        # Return the text for further checks.
        return str(error)

    def check_apple(self, output, clips, sections, offsets):
        """AVFoundation decodes every chosen picture, and every section's sound lands within two samples."""
        # The sound sample rate for the H.264 test clips.
        rate = media.KINDS[media.H264][1]
        # Decode the output the way Apple's AVFoundation does: pictures with times, and the sound.
        pictures, sound = apple_check.decode(output, rate)
        # Lists to fill: the expected picture ids, section start times, sound sources, and a running picture count.
        wanted, starts, source, total = [], [], [], 0
        # Each section: clip number, first picture and picture count.
        for number, first, count in sections:
            # Add the source pictures expected from this section.
            wanted += [whole for _, whole, _ in apple_check.decode(clips[number])[0]][first:first + count]
            # This section should start at total/30 seconds (30 pictures a second).
            starts.append(total / 30)
            # The decoded picture at that position is shown at the expected time (to 3 decimal places).
            self.assertAlmostEqual(pictures[total][0], total / 30, places=3)
            # Move the running count on.
            total += count
            # Remember the source sound and the sample where the section starts.
            source.append((self.sound[media.H264][number], round(first / 30 * rate)))
        # Every chosen picture is decoded, in order.
        self.assertEqual([whole for _, whole, _ in pictures], wanted)
        # For each section, the sound lag measured at several offsets.
        for number, row in enumerate(media.sound_lags(source, sound, rate, starts, offsets), 1):
            # Check each measure.
            for offset, lag, _ in row:
                # The lag is at most two samples (lag is in milliseconds).
                self.assertLessEqual(abs(lag) * rate / 1000, 2, f'section {number} at {offset} s: {lag:.3f} ms')

    # Test helper: run a join (like the one in test_join_speed) and keep the edit plan the worker wrote; checks that MKVToolNix did the append.
    def join(self, clips, name, trims=None):
        # Where the output goes.
        output = self.folder / name
        # The job dictionary.
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        # Add trims when given.
        if trims:
            # Trims go under their key.
            job['trims'] = trims
        # Keep the real edit writer.
        real = worker.mp4_edits.write_join_edits

        # A wrapper that stores the plan it returns.
        def written(*arguments):
            # Run the real writer and keep the plan for tests to inspect.
            self.plan = real(*arguments)
            # Return it unchanged.
            return self.plan

        # Stub the run log, install the wrapper and capture the output.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the job.
            try:
                # The real join.
                worker.run_join_job(job)
            # A failure exit.
            except SystemExit:
                # Fail with the end of the output.
                self.fail(printed.getvalue()[-3000:])
        # The whole printed text.
        text = printed.getvalue()
        # MKVToolNix did the append.
        self.assertIn('Appending with MKVToolNix', text)
        # FFmpeg stream copy was not needed.
        self.assertNotIn('FFmpeg stream copy', text)
        # Hand back both.
        return output, text

    def check_mkv(self, kind, output, sections, offsets):
        """sections: for each, its clip number, first picture and number of pictures."""
        # The sound sample rate for this kind of clip.
        rate = media.KINDS[kind][1]
        # The source clips of this kind.
        clips = self.clips[kind]
        # The picture hashes expected: the chosen picture ranges of the chosen clips.
        wanted = [digest for number, first, count in sections
                  for digest in media.picture_hashes(clips[number])[first:first + count]]
        # The output's pictures are exactly those.
        self.assertEqual(media.picture_hashes(output), wanted)
        # All picture times of the output, in display order.
        shown = sorted(packet['pts'] for packet in worker.read_clip_packets(output)[0])
        # Section start times, a running count, and sound sources.
        starts, total, source = [], 0, []
        # Each section.
        for number, first, count in sections:
            # The section starts at the total-th shown picture.
            starts.append(shown[total])
            # Advance the count.
            total += count
            # Remember the source sound and its first sample.
            source.append((self.sound[kind][number], round(first / media.KINDS[kind][0] * rate)))
        # Measure the sound lag at the offsets.
        lags = media.sound_lags(source, media.timed_sound(output, rate), rate, starts, offsets)
        # For each section...
        for number, row in enumerate(lags, 1):
            # ...and each offset...
            for offset, lag, _ in row:
                # The lag is at most 2 ms.
                self.assertLessEqual(abs(lag), 2, f'section {number} at {offset} s: {lag:.2f} ms ({lags})')

    # Scenario: join four whole clips of each kind into MKV, MP4 and MOV. A failure means pictures or sound change, or the notices shown to the user are wrong.
    def test_whole_clips_join_with_mkvtoolnix_into_every_output(self):
        # Each kind of clip.
        for kind, clips in self.clips.items():
            # Each output type.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report each combination separately.
                with self.subTest(kind=kind, extension=extension):
                    # Join all four clips.
                    output, text = self.join(clips, f'whole-{kind}{extension}')
                    # MP4 and MOV outputs get a line-up notice.
                    if extension != '.mkv':
                        # The notice says line-up was done at the start of each of 4 sections.
                        self.assertIn('Sound and pictures are lined up and checked at the start of each of 4', text)
                    # MKV output says priming is kept only at the very start (and the other outputs do not say it).
                    self.assertEqual('MKV keeps sound priming only at the very start' in text, extension == '.mkv')
                    # The setup-data notice appears for HEVC only.
                    self.assertEqual('setup data inside the video' in text, kind == media.HEVC)
                    # For MKV, measure the output.
                    if extension == '.mkv':
                        # The number of pictures in a clip.
                        count = len(media.picture_hashes(clips[0]))
                        # Four whole clips, with the sound lag measured at 0.5, 2.0 and 3.5 s.
                        self.check_mkv(kind, output, [(number, 0, count) for number in range(4)], (0.5, 2.0, 3.5))
                    # For HEVC in MP4 or MOV...
                    elif kind == media.HEVC:
                        # ...check that the packets are the sources' own.
                        self.check_own_packets(output, clips)

    def stored_video(self, path):
        """The hash of every video packet as stored, with no filter and without applying edit lists."""
        # Read every packet as stored (the final True skips edit lists).
        packets = worker.mp4_edits._packets(worker.tool('ffprobe'), path, True)
        # Hashes of the video packets (stream 0) in file order.
        return [packet['data_hash'] for packet in packets if packet['stream_index'] == 0]

    def check_own_packets(self, output, clips):
        """The output holds the sources' own video packets, hashed without any filter, and no added setup data."""
        # How many packets carry VPS, SPS and PPS (setup) units.
        coverage = worker.setup_coverage(output, 0)
        # None carry added setup units and there are no extra SEI messages.
        self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps'], worker.sei_packet_count(output, 0)),
                         (0, 0, 0, 0))
        # The output's video packets are exactly the sources', in order.
        self.assertEqual(self.stored_video(output), [d for clip in clips for d in self.stored_video(clip)])
        # The messages stay in the setup data of the sample description.
        # Helper: the units in a file's setup data.
        units = lambda path: worker.hvcc_units(worker.video_extradata(path, 0))
        # The SEI message unit is in the output's setup data.
        self.assertIn(worker.HEVC_SEI_UNIT, [kind for kind, _ in units(output)])
        # And the setup data equals the first clip's.
        self.assertEqual(units(output), units(clips[0]))

    # Scenario: cut seconds 1-3 from three clips and join them into each output type. A failure means priming is lost at a cut or sound drifts.
    def test_trimmed_sections_keep_their_priming_and_stay_in_step(self):
        # The same 1 to 3 s section for three clips.
        trims = [{'start': '1', 'end': '3'}] * 3
        # Each kind of clip.
        for kind, clips in self.clips.items():
            # The sections as they will appear in the output.
            sections = []
            # Each of the three clips.
            for number, clip in enumerate(clips[:3]):
                # Its packet table.
                table = worker.read_clip_packets(clip)
                # Its picture times in display order.
                shown = sorted(packet['pts'] for packet in table[0])
                # Cut it four ways: MP4/MOV or not, and first section or not, with the expected packets before the cut.
                for quicktime, first, before in ((False, True, 1), (False, False, 1), (True, True, 2),
                                                 (True, False, 2)):
                    # Cut the clip.
                    staged, _ = worker.trim_join_clip(
                        clip, worker.join_probe(clip), Fraction(1), Fraction(3),
                        self.folder / f'section-{kind}-{number}-{quicktime}-{first}', quicktime=quicktime,
                        first_section=first)
                    # Check the sound of the cut.
                    self.check_cut_sound(clip, staged, quicktime, before)
                # Plan the same cut to know its picture range.
                kept, start, _ = worker.plan_clip_trim(table, 0, Fraction(1), Fraction(3))
                # Record the clip, the first kept picture and the count.
                sections.append((number, shown.index(start + shown[0]), len(kept[0])))
            # Each output type.
            for extension in ('.mkv', '.mp4', '.mov'):
                # Report separately.
                with self.subTest(kind=kind, extension=extension):
                    # Join the three trimmed sections.
                    output, text = self.join(clips[:3], f'trim-{kind}{extension}', trims)
                    # MKV: measure pictures and sound lag.
                    if extension == '.mkv':
                        # Measure at 0.2, 1.0 and 1.7 s.
                        self.check_mkv(kind, output, sections, (0.2, 1.0, 1.7))
                    # MP4 and MOV: check the notices.
                    else:
                        # The line-up notice for three sections.
                        self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                        # The notice about how long the last picture of the section before stays on screen.
                        self.assertRegex(text, r'At each join the last picture of the section before stays on screen '
                                               r'for up to \d+ ms')

    # Helper: checks the sound of a cut.
    def check_cut_sound(self, clip, staged, quicktime, before):
        # Packet tables of the source and of the cut section.
        source, part = worker.read_clip_packets(clip), worker.read_clip_packets(staged)
        # Time of the first picture of the cut.
        picture = min(packet['pts'] for packet in part[0])
        # The expected number of sound packets come before the first picture.
        self.assertEqual(sum(packet['pts'] < picture for packet in part[1]), before)
        # The first sound packet carries a skip of 1024 samples (AAC priming).
        self.assertEqual(part[1][0]['skip'], 1024)
        # Source sound hashes, to find where the cut ends.
        hashes = [packet['hash'] for packet in source[1]]
        # The source position of the last kept sound packet.
        last = hashes.index(part[1][-1]['hash'])
        # When the pictures end.
        ends = max(packet['pts'] + packet['duration'] for packet in part[0])
        # How far the cut moved the sound in time.
        shift = source[1][last]['pts'] - part[1][-1]['pts']
        # For MP4/MOV output...
        if quicktime:
            # The last packet starts before the pictures end, and the next one would not.
            # ...the last kept packet starts before the pictures end...
            self.assertLess(part[1][-1]['pts'], ends)
            # ...and the next source packet would not (1 ms tolerance).
            self.assertGreaterEqual(source[1][last + 1]['pts'] - shift, ends - Fraction(1, 1000))

    # Scenario: the Apple AAC encoder writes a longer start skip (2112 samples). Cuts must still keep the right packets and the joined sound must stay in step.
    # Skipped when that encoder is not installed.
    @unittest.skipUnless(media.has_encoder('aac_at'), 'The Apple AAC encoder is not available')
    def test_a_long_start_skip_loses_nothing_at_a_cut_into_mkv(self):
        # Three clips with Apple AAC sound.
        clips = [media.make_clip(self.folder / f'apple-aac-{n}.mp4', media.H264, n, codec='aac_at')
                 for n in range(3)]
        # Cut clip 0 as the first section (3 packets before) and clip 1 as a later one (1).
        for number, first, before in ((0, True, 3), (1, False, 1)):
            # Cut from 1 s to 3 s.
            staged, _ = worker.trim_join_clip(clips[number], worker.join_probe(clips[number]), Fraction(1),
                                              Fraction(3), self.folder / f'long-{number}', first_section=first)
            # Read the cut section.
            part = worker.read_clip_packets(staged)
            # The expected number of sound packets come before the first picture.
            self.assertEqual(sum(p['pts'] < min(v['pts'] for v in part[0]) for p in part[1]), before)
            # The skip is the long Apple value, 2112.
            self.assertEqual(part[1][0]['skip'], 2112)
        # Cut for MP4/MOV output.
        staged, _ = worker.trim_join_clip(clips[1], worker.join_probe(clips[1]), Fraction(1), Fraction(3),
                                          self.folder / 'long-quicktime', quicktime=True)
        # Read it.
        part = worker.read_clip_packets(staged)
        # Three packets precede the first picture.
        self.assertEqual(sum(p['pts'] < min(v['pts'] for v in part[0]) for p in part[1]), 3)
        # Join all three trimmed clips into MKV.
        output, text = self.join(clips, 'long-priming.mkv', [{'start': '1', 'end': '3'}] * 3)
        # No 'missing' (sound missing) message was printed.
        self.assertNotIn('missing', text)
        # Sound sample rate.
        rate = 48000
        # The first clip's sound with times.
        source = media.timed_sound(clips[0], rate)
        # Section 1 starts the file. Its sound is the source's from half a millisecond on.
        # When the output's first picture is shown.
        first = min(v['pts'] for v in worker.read_clip_packets(output)[0])
        # Measure the output's sound against the source at four offsets.
        [row] = media.sound_lags([(source, rate)], media.timed_sound(output, rate), rate, [first],
                                 (0.0005, 0.003, 0.03, 0.5))
        # Check each offset.
        for offset, lag, difference in row:
            # The lag is at most 2 ms.
            self.assertLessEqual(abs(lag), 2, f'at {offset} s: {lag:.3f} ms, difference {difference}')

    # Scenario: join one trimmed section into MP4 and MOV and let Apple's own decoder (AVFoundation) read it. A failure means Apple software would not find the section where the layout put it.
    # Skipped when swiftc (the Swift compiler used to build the checker) is missing.
    @unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
    def test_apple_finds_every_section_of_an_mp4_or_mov_join_in_place(self):
        # The four H.264 clips made for the class.
        clips = self.clips[media.H264]
        # Both Apple container types.
        for extension in ('.mp4', '.mov'):
            # Report each separately.
            with self.subTest(extension=extension):
                # Join a single clip trimmed to 1-3 s.
                output, text = self.join(clips[:1], f'apple-one{extension}', [{'start': '1', 'end': '3'}])
                # The line-up notice names one section.
                self.assertIn('at the start of each of 1 section', text)
                # Apple must see pictures 30 to 89 of clip 0 with sound in step, measured at 0.2, 1.0 and 1.7 s.
                self.check_apple(output, clips, [(0, 30, 60)], (0.2, 1.0, 1.7))

    # Scenario: the final check of the written MP4 is made to fail. With two sections the join is refused; with one section (no join) the export is kept. A failure means a file that failed its check is published, or scratch files are left.
    def test_a_join_that_fails_a_check_publishes_nothing(self):
        # The H.264 clips.
        clips = self.clips[media.H264]
        # Make the edit-list check raise.
        with patch.object(worker.mp4_edits, 'verify_join_edits', side_effect=ValueError('A test failure')):
            # Two sections: must stop and give the reason.
            reason = self.refused(clips[:2], 'two-unchecked.mp4')
            # The reason names the failed check.
            self.assertIn('because the new file could not be written and checked (a test failure).', reason)
            # A single section has no join: its export is kept when its sound is within half a picture.
            # One section: no join, so the export is accepted.
            output, text = self.join(clips[:1], 'one-unchecked.mp4')
            # The log says the sound stays where the export placed it, within 1 ms.
            self.assertIn('The sound is kept where the export placed it (a test failure). It is within 1 ms', text)
            # The pictures are unchanged.
            self.assertEqual(media.picture_hashes(output), media.picture_hashes(clips[0]))
        # No scratch folders are left behind.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def test_each_check_catches_a_bad_written_file(self):
        """4.12 checks 1, 4 and 3, on a real join whose written file is then damaged."""
        # Three clips.
        clips = self.clips[media.H264][:3]
        # Keep the real edit writer.
        real = worker.mp4_edits.write_join_edits

        # Helper: make an edit writer that writes the real file and then damages it with `change`.
        def damaged(change):
            # The replacement writer.
            def write(source, destination, sections):
                # Write the real file and get its plan.
                plan = real(source, destination, sections)
                # Read the file into a changeable byte array.
                data = bytearray(destination.read_bytes())
                # Apply the damage; moov is the movie box that holds the tables.
                change(data, data.index(b'moov'))
                # Write the damaged bytes back.
                destination.write_bytes(data)
                # Return the real plan so the checks run on the damaged file.
                return plan

            # Return the damaging writer.
            return write

        # Damage 1: flip one bit of picture data in the media data box.
        def sample(data, movie):
            # XOR 1 flips the lowest bit of a byte 4000 bytes into mdat.
            data[data.index(b'mdat') + 4000] ^= 1

        # Damage 2: reduce the entry count of the sample-group box (sbgp, 'roll' recovery groups) by one.
        def roll(data, movie):
            # Find the box.
            at = data.index(b'sbgp', movie)
            # Read the 4-byte entry count.
            count = int.from_bytes(data[at + 16:at + 20], 'big')
            # Write one fewer.
            data[at + 16:at + 20] = (count - 1).to_bytes(4, 'big')

        # Damage 3: move the media time of the sound's edit list by 480 media units.
        def sound_edit(data, movie):
            # The second edit list is the sound's: version 1, one entry of duration, media time and rate.
            # Find the second edit list box (elst).
            at = data.index(b'elst', data.index(b'elst', movie) + 4)
            # Read its 8-byte media time.
            media_time = int.from_bytes(data[at + 20:at + 28], 'big')
            # Write it 480 units later.
            data[at + 20:at + 28] = (media_time + 480).to_bytes(8, 'big')

        # Each damage with the message the check must give.
        for change, message in ((sample, 'changed a packet'), (roll, 'roll group does not cover'),
                                (sound_edit, 'would be -10.0 ms out of step')):
            # Report each damage separately; install the damaging writer.
            with self.subTest(change=change.__name__), \
                    patch.object(worker.mp4_edits, 'write_join_edits', damaged(change)):
                # The edit lists are also read back against the plan, which is switched off to reach later checks.
                # Switch off the earlier plan comparison (and, for roll, the unchanged-parts check) so the later check is reached.
                with patch.object(worker.mp4_edits, '_edits_match', return_value=True), \
                        patch.object(worker.mp4_edits, '_unchanged_parts', return_value=[]) if change is roll \
                        else contextlib.nullcontext():
                    # The join must be refused with the expected message.
                    self.assertIn(message, self.refused(clips, f'bad-{change.__name__}.mp4'))
        # No scratch folders are left.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    def test_unequal_decode_delays_stop_a_join_before_it_is_published(self):
        """R2 (4.12, test 6): without the rebuild, the checks refuse the file the export gives."""
        # Helper: stand in for the export's decode-delay tables, built from (shown time, duration) pairs.
        def kept(times, parts):
            # Decode times and a running clock.
            decode, clock = [], 0
            # Each picture in decode order.
            for _, duration in times:
                # It is decoded at the clock.
                decode.append(clock)
                # The clock moves on by its duration.
                clock += duration
            # The export's own tables, with the edits on its own picture times.
            # The tables: merged durations, the shown-minus-decoded offsets, the media times, total duration and no delay.
            return {'stts': worker.mp4_edits._merged((1, duration) for _, duration in times),
                    'offsets': [shown - at for (shown, _), at in zip(times, decode)],
                    'media': [media_time for _, media_time, _ in parts], 'duration': clock, 'delay': None}

        # Three sections of 1-3 s.
        trims = [{'start': '1', 'end': '3'}] * 3
        # Three clips.
        clips = self.clips[media.H264][:3]
        # Use the stand-in tables.
        with patch.object(worker.mp4_edits, 'decode_delay_tables', kept):
            # The join is refused because the delays differ.
            self.assertIn('do not all have the same decode delay', self.refused(clips, 'r2.mp4', trims))
            # Switch that check off to reach the next one.
            with patch.object(worker.mp4_edits, '_check_decode_delay'):
                # The next check says how late FFmpeg-based players would show a section.
                self.assertRegex(self.refused(clips, 'r2-shown.mp4', trims),
                                 r'FFmpeg-based players would show section \d -?\d+\.\d ms from')
        # Without the stand-in the real rebuild works and the join succeeds.
        self.join(clips, 'r2-rebuilt.mp4', trims)

    # Scenario: clip 2 has sound 3.8 s long for a 4 s picture. The join into MP4/MOV is refused by name before the export runs. A failure means the export runs on such clips or the message is wrong.
    def test_a_clip_whose_sound_stops_early_is_refused_by_name_before_the_export(self):
        # A copy of the clip list.
        clips = list(self.clips[media.H264])
        # Replace clip 2 with one whose sound is only 3.8 s.
        clips[1] = media.make_clip(self.folder / 'short-sound.mp4', media.H264, 1, sound_seconds=3.8)
        # Both outputs.
        for extension in ('.mp4', '.mov'):
            # Watch the export function.
            with self.subTest(extension=extension), patch.object(worker, 'remux') as export:
                # The join must be refused.
                reason = self.refused(clips, f'short{extension}')
                # The reason names clip 2 and how early its sound stops, against its last picture's 33 ms.
                self.assertRegex(reason, r'because the sound of clip 2 \(short-sound\.mp4\) stops 1[56]\d ms before '
                                         r'its pictures do, longer than its last picture is shown \(33 ms\)\.')
                # The export was never started.
                export.assert_not_called()
        # No scratch folders are left.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    # Test helper: four clips with AC-3 sound.
    def ac3_clips(self):
        # Make each clip.
        return [media.make_clip(self.folder / f'ac3-{n}.mp4', media.H264, n, codec='ac3') for n in range(4)]

    # Subtitle cues used by the text tests: (start, end) in milliseconds.
    CUES = ((0, 800), (1200, 1900), (2100, 2700), (3300, 4000))

    def check_text(self, output, cues, chapters):
        """Subtitles and chapters, in seconds, and the movie's own chapter list, as the plan wants them."""
        # Ask ffprobe for the chapters and the subtitle packets as JSON.
        found = json.loads(media.run(worker.tool('ffprobe'), '-v', 'error', '-show_chapters', '-select_streams', 's',
                                     '-show_packets', '-show_entries', 'packet=pts_time,duration_time,size', '-of',
                                     'json', output))
        # The subtitle cues as (start, length), skipping empty 2-byte fillers.
        shown = [(float(p['pts_time']), float(p['duration_time'])) for p in found.get('packets', [])
                 if int(p['size']) > 2]
        # The expected number of cues.
        self.assertEqual(len(shown), len(cues), shown)
        # Compare each cue.
        for (start, length), (begin, end) in zip(shown, cues):
            # Start within 1 ms.
            self.assertAlmostEqual(start, begin, delta=0.001, msg=shown)
            # End within 1 ms.
            self.assertAlmostEqual(start + length, end, delta=0.001, msg=shown)
        # The chapters in the file as (title, start, end).
        held = [(c['tags']['title'], float(c['start_time']), float(c['end_time'])) for c in found['chapters']]
        # The titles match.
        self.assertEqual([title for title, _, _ in held], [title for title, _, _ in chapters])
        # Compare chapter times.
        for (_, start, end), (_, begin, finish) in zip(held, chapters):
            # Start within 1 ms.
            self.assertAlmostEqual(start, begin, delta=0.001, msg=held)
            # End within 1 ms.
            self.assertAlmostEqual(end, finish, delta=0.001, msg=held)
        # Open the output to read the MP4 movie box directly.
        with Path(output).open('rb') as file:
            # The movie box's children as a dictionary (box name to data).
            movie = dict(worker.library.mp4_movie_index(file)[2])
        # The 'chpl' box (Nero chapter list) inside the user-data box, if any.
        listed = dict(worker.library.atoms(movie.get(b'udta', b''))).get(b'chpl')
        # An MP4 with chapters must hold a Nero chapter list.
        if chapters and output.suffix == '.mp4':
            # It must exist.
            self.assertIsNotNone(listed)
        # If there is a list, check its times.
        if listed is not None:
            # Nero times are in 100-nanosecond units; convert to seconds.
            starts = [start / 10_000_000 for start, _ in worker.mp4_edits.nero_chapters(listed)[1]]
            # The same number of chapters.
            self.assertEqual(len(starts), len(chapters))
            # Compare each start.
            for start, (_, begin, _) in zip(starts, chapters):
                # Within 1 ms.
                self.assertAlmostEqual(start, begin, delta=0.001)

    # Test helper: make three clips with subtitle cues and, when last_chapter_end is given, three chapters, as MKV files.
    def text_clips(self, name, kind, sound, last_chapter_end):
        # The list of finished clips.
        clips = []
        # Three clips.
        for number in range(3):
            # A plain MP4 base clip.
            base = media.make_clip(self.folder / f'{name}-base-{number}.mp4', kind, number, sound=sound)
            # Three chapters of 0-1.5, 1.5-2.5 and 2.5 s to the given end (milliseconds), or none.
            chapters = [(0, 1500, f'C{number}.0'), (1500, 2500, f'C{number}.1'),
                        (2500, last_chapter_end, f'C{number}.2')] if last_chapter_end else []
            # One text for each cue time.
            cues = [(start, end, f'cue {number}.{i}') for i, (start, end) in enumerate(self.CUES)]
            # Add the text and chapters, writing an MKV.
            clips.append(media.add_text(base, self.folder / f'{name}-{number}.mkv', cues, chapters))
        # Return the three clips.
        return clips

    # Test helper: check the chapters Apple's reader sees (names and times to 1 ms).
    def check_apple_chapters(self, output, chapters):
        # Ask the Apple checker.
        found = apple_check.chapters(output)
        # The names match.
        self.assertEqual([name for _, _, name in found], [name for name, _, _ in chapters])
        # Compare each chapter.
        for (start, end, _), (_, begin, finish) in zip(found, chapters):
            # Start within 1 ms.
            self.assertAlmostEqual(start, begin, delta=0.001)
            # End within 1 ms.
            self.assertAlmostEqual(end, finish, delta=0.001)

    # Scenario: three whole clips with subtitles and chapters are joined into MP4 and MOV. A failure means subtitles or chapters drift from their pictures, or the closed-gap notice is wrong.
    def test_subtitles_and_chapters_follow_their_pictures_in_whole_clips(self):
        # Each clip's sound leaves a gap of about 20 ms between its last chapter and the next clip's first (#81).
        # Three clips, 4 s chapters, with sound.
        clips = self.text_clips('text', media.H264, True, 4000)
        # Each later section starts 32 ms after the pictures before it end, while that sound ends.
        # Where each section starts in the joined file, in seconds.
        starts = (0, 4.032, 8.064)
        # Expected cue times: each section's start plus the cue time.
        cues = [(at + start / 1000, at + end / 1000) for at in starts for start, end in self.CUES]
        # Expected chapters; the last chapter of a section runs on to the next section's start.
        chapters = [(f'C{n}.{i}', starts[n] + start, starts[n + 1] if end == 4 and n < 2 else starts[n] + end)
                    for n in range(3) for i, (start, end) in enumerate(((0, 1.5), (1.5, 2.5), (2.5, 4)))]
        # Both outputs.
        for extension in ('.mp4', '.mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Join the clips.
                output, text = self.join(clips, f'text-whole{extension}')
                # The line-up notice.
                self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                # The closed-gap notice names the two chapters whose 0.021 s gap was closed.
                self.assertIn(f'{extension[1:].upper()} cannot hold a gap between chapters, so 2 chapter(s) now end '
                              'where the next one starts: chapter 3 “C0.2” (a gap of 0.021 s closed); chapter 6 '
                              '“C1.2” (a gap of 0.021 s closed).', text)
                # Check the cues and chapters in the file.
                self.check_text(output, cues, chapters)
                # Check the chapters Apple sees.
                self.check_apple_chapters(output, chapters)

    # Scenario: the same joined with a 1-3 s trim, with and without sound. A failure means text drifts after a cut, or the gap notice appears when it should not.
    def test_subtitles_and_chapters_follow_their_pictures_in_trimmed_clips(self):
        # With sound, a trimmed join needs both #125 (no chapter before its picture) and #81.
        # With and without sound.
        for sound in (True, False):
            # Make the three clips.
            clips = self.text_clips(f'trimmed-{sound}', media.H264, sound, 4000)
            # Both outputs.
            for extension in ('.mp4', '.mov'):
                # Report separately.
                with self.subTest(sound=sound, extension=extension):
                    # Join with the trims.
                    output, text = self.join(clips, f'text-trim-{sound}{extension}',
                                             [{'start': '1', 'end': '3'}] * 3)
                    # The line-up notice.
                    self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
                    # The gap notice appears only when there is sound.
                    self.assertEqual('cannot hold a gap between chapters' in text, sound)
                    # The section starts the worker planned.
                    starts = [float(start) for start in self.plan['starts']]
                    # With sound the sections start 2.048 s apart, without sound exactly 2 s (the test pins both).
                    self.assertEqual(starts, [0, 2.048, 4.096] if sound else [0, 2, 4])
                    # Two cues survive in each 2 s section.
                    cues = [(at + start, at + end) for at in starts for start, end in ((0.2, 0.9), (1.1, 1.7))]
                    # Expected chapters, again running on to the next section's start.
                    chapters = [(f'C{n}.{i}', starts[n] + start,
                                 starts[n + 1] if end == 2 and n < 2 else starts[n] + end)
                                for n in range(3)
                                for i, (start, end) in enumerate(((0, 0.5), (0.5, 1.5), (1.5, 2)))]
                    # Check cues and chapters.
                    self.check_text(output, cues, chapters)
                    # Check Apple's chapters.
                    self.check_apple_chapters(output, chapters)

    # Scenario: the chapter track's timing is made 1 percent wrong. The join must be refused. A failure means wrong chapters could be published.
    def test_a_wrong_time_in_the_chapter_track_stops_the_join(self):
        # Clips with text.
        clips = self.text_clips('wrong-track', media.H264, True, 4000)
        # Rebuild each clip with chapters only.
        for number, clip in enumerate(clips):
            # Without subtitles, the only text track in the export is the chapter track.
            # Chapters 0-1.5 and 1.5-4 s, no subtitles.
            clips[number] = media.add_text(clip.with_name(f'wrong-track-base-{number}.mp4'),
                                           clip.with_name(f'wrong-chapters-{number}.mkv'),
                                           chapters=[(0, 1500, 'a'), (1500, 4000, 'b')])
        # Keep the real retiming function.
        real = worker.mp4_edits.retime_text_track

        # A wrapper that makes two chapter durations wrong.
        def late(*arguments):
            # The real timing.
            timing = real(*arguments)
            # Expand the run-length table to one duration each.
            durations = [each for count, each in timing['runs'] for _ in range(count)]
            # One percent of a second in time units.
            shift = timing['rate'] // 100
            # Make the first duration longer...
            durations[0] += shift
            # ...and the second shorter, so the total stays equal but the boundary moves.
            durations[1] -= shift
            # Return the damaged timing.
            return dict(timing, runs=[(1, each) for each in durations])

        # Install the damaged timing.
        with patch.object(worker.mp4_edits, 'retime_text_track', side_effect=late):
            # The join must be refused.
            reason = self.refused(clips, 'wrong-track.mp4')
        # The reason says the chapters are in the wrong place.
        self.assertIn('the chapters are not where the pictures moved them', reason)

    # Scenario: trimmed HEVC sections keep their subtitle cues at the right times. A failure means cues move or are lost after a cut.
    def test_subtitles_follow_trimmed_hevc_sections_with_sound(self):
        # Three HEVC clips with subtitle cues and no chapters.
        clips = self.text_clips('hevc-text', media.HEVC, True, None)
        # Join the 1-3 s sections into MP4.
        output, text = self.join(clips, 'text-hevc.mp4', [{'start': '1', 'end': '3'}] * 3)
        # The line-up notice.
        self.assertIn('lined up and checked at the start of each of 3 section(s)', text)
        # Section starts.
        starts = [float(start) for start in self.plan['starts']]
        # Packet tables of the sources.
        tables = [worker.read_clip_packets(clip) for clip in clips]
        # Expected cues.
        cues = []
        # Each section.
        for start, table in zip(starts, tables):
            # Where the cut really begins (it moves back to a key picture).
            _, begin, _ = worker.plan_clip_trim(table, 0, Fraction(1), Fraction(3), quicktime=True)
            # Cues that lie inside the kept part, moved to the output time.
            cues += [(start + cue / 1000 - float(begin), start + end / 1000 - float(begin))
                     for cue, end in self.CUES if cue / 1000 >= float(begin) and end / 1000 <= 3]
        # Check the cues; there are no chapters.
        self.check_text(output, cues, [])

    def test_a_cut_places_its_chapters_on_its_pictures(self):
        """#125: sound kept from before the cut comes first, so the first picture is not at 0."""
        # Three clips with chapters.
        clips = self.text_clips('placed', media.H264, True, 4000)
        # Cut for MP4/MOV and for other output.
        for quicktime in (True, False):
            # A temporary folder for this case.
            with self.subTest(quicktime=quicktime), tempfile.TemporaryDirectory(dir=self.folder) as folder:
                # The cut parts and their probes.
                parts, movies = [], []
                # Cut each clip.
                for number, clip in enumerate(clips):
                    # Silence the worker's printing.
                    with patch('sys.stdout', new_callable=io.StringIO):
                        # Cut seconds 1-3.
                        part, movie = worker.trim_join_clip(
                            clip, worker.join_probe(clip), Fraction(1), Fraction(3), Path(folder, str(number)),
                            quicktime=quicktime, first_section=number == 0)
                    # Keep the part.
                    parts.append(part)
                    # Keep its probe.
                    movies.append(movie)
                    # Chapters do not move the part's timeline: its first picture stays at 0.
                    # When the cut part's first picture is shown.
                    first = media.first_picture_time(part)
                    # It is at 0, so chapters need no move.
                    self.assertAlmostEqual(float(first), 0, delta=0.001)
                    # The cut chapters' start times.
                    starts = [Fraction(chapter['start_time']) for chapter in worker.join_probe(part)['chapters']]
                    # Compare with the expected starts.
                    for found, wanted in zip(starts, (0, Fraction(1, 2), Fraction(3, 2))):
                        # Within 1 ms.
                        self.assertAlmostEqual(float(found - first), float(wanted), delta=0.001)
                # Where the joined file goes.
                output = Path(folder, 'joined.mkv')
                # The track signatures the join must keep.
                baseline = [worker.join_track_signature(track) for track in movies[0]['streams']]
                # Silence printing.
                with patch('sys.stdout', new_callable=io.StringIO):
                    # Append the parts.
                    worker.append_join_clips(parts, output, None, movies, None)
                    # Verify the output; the result is the plan of pieces.
                    plan = worker.verify_join_output(parts, output, movies, baseline, Path(folder),
                                                     restore_chapters=2)
                # The test pins nine pieces in the plan (presumably three for each of three sections).
                self.assertEqual(len(plan), 9)
                # The first chapter does not start before time 0.
                self.assertGreaterEqual(Fraction(worker.join_probe(output)['chapters'][0]['start_time']), 0)

    # Scenario: the Nero chapter retiming is made a no-op, so the check fails. The join is refused with a chapter message so the app can use the plain export. A failure means unchecked chapters are published.
    def test_chapters_that_cannot_be_checked_fall_back_to_the_plain_export(self):
        # Three clips with chapters.
        clips = self.text_clips('refused', media.H264, True, 4000)
        # Make the chapter-list retiming return the box unchanged.
        with patch.object(worker.mp4_edits, 'retime_nero', side_effect=lambda box, moved: box):
            # The join must be refused.
            reason = self.refused(clips, 'refused.mp4')
        # The reason says the chapters are not where the pictures moved them.
        self.assertRegex(reason, 'the chapters? (list in the movie is not where the pictures moved it|'
                                 'are not where the pictures moved them)')

    # Scenario: ALAC sound cannot yet be lined up in MP4/MOV, so a join is refused by clip name before the export. A failure means ALAC would be joined out of step.
    def test_other_sound_across_a_join_point_is_still_refused(self):
        # Two clips with ALAC sound.
        clips = [media.make_clip(self.folder / f'alac-{n}.mp4', media.H264, n, codec='alac') for n in range(2)]
        # Watch the export.
        with patch.object(worker, 'remux') as export:
            # The join must be refused.
            reason = self.refused(clips, 'alac.mp4')
        # The export never ran.
        export.assert_not_called()
        # The reason names the clip and says ALAC cannot be lined up.
        self.assertIn('because clip 1 (alac-0.mp4) has ALAC sound, which this app cannot yet line up in MP4 or '
                      'MOV.', reason)

    # Scenario: ac3_frame_length checks every AC-3 packet holds one 1536-sample frame. A failure means a packet that holds two frames or an unreadable reply is accepted.
    def test_ac3_packets_must_each_hold_one_frame(self):
        # One AC-3 clip.
        clip = self.ac3_clips()[0]
        # Its sound stream.
        track = worker.probe(clip)['streams'][1]
        # A real clip gives 1536 samples.
        self.assertEqual(worker.ac3_frame_length(clip, track), 1536)
        # Three fake ffprobe replies: the packet count matches but its length is wrong, a short frame, and nothing.
        for told in ('stream|nb_read_packets=2\nframe|nb_samples=1536\n',
                     'frame|nb_samples=1536\nframe|nb_samples=256\nstream|nb_read_packets=2\n', ''):
            # Report each, and make the worker's run return the fake reply.
            with self.subTest(told=told), patch.object(worker, 'run', return_value=told), \
                    self.assertRaisesRegex(ValueError, 'do not each hold 1536 samples'):
                # The call must raise ValueError saying packets do not each hold 1536 samples.
                worker.ac3_frame_length(clip, track)

    # Scenario: HEVC video that carries SEI messages (extra information units) in each picture keeps them in the join. A failure means messages are dropped or setup data is copied into the packets.
    def test_messages_in_the_videos_own_packets_are_kept(self):
        # The two source files.
        clips = []
        # Make two.
        for number in range(2):
            # Where this one goes.
            path = self.folder / f'messages-{number}.mp4'
            # A decoder buffer model makes x265 write a timing message with every picture.
            # Encode a 2 s HEVC clip with x265 (a decoder buffer model, so each picture has a timing message).
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=320x180:r=30:d=2,hue=h={number * 67}', '-vf',
                      'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
                      '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                      'log-level=none:keyint=30:min-keyint=30:scenecut=0:hrd=1:vbv-maxrate=2000:vbv-bufsize=2000',
                      path)
            # The clip really has SEI messages.
            self.assertGreater(worker.sei_packet_count(path, 0), 0)
            # Keep it.
            clips.append(path)
        # Join them into MP4.
        output, text = self.join(clips, 'messages.mp4')
        # The log says the video has its own messages.
        self.assertIn('also carries messages of its own', text)
        # Count the setup units found inside the packets.
        coverage = worker.setup_coverage(output, 0)
        # No VPS, SPS or PPS were added to the packets.
        self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps']), (0, 0, 0))
        # Apart from SEI, every packet's units are the source's.
        # Helper: the set of packet hashes with setup and SEI units removed.
        def bare(path):
            # Hash each packet through FFmpeg's filter that removes those units.
            return set(worker.packet_framehashes(path, 0, worker.HEVC_SETUP_AND_SEI_REMOVAL))

        # The output holds exactly the sources' packets (set union).
        self.assertEqual(bare(output), bare(clips[0]) | bare(clips[1]))
        # Only keyframes gained anything (the copied setup-data messages): every other packet, with its own
        # messages, is stored exactly as in its source.
        # The number of key pictures in the sources.
        keyframes = sum(worker.setup_coverage(clip, 0)['keyframes'] for clip in clips)
        # The output's packets as stored.
        stored = set(self.stored_video(output))
        # The sources' packets as stored.
        had = [digest for clip in clips for digest in self.stored_video(clip)]
        # At most one source packet for each key picture was changed.
        self.assertLessEqual(sum(digest not in stored for digest in had), keyframes)

    # Scenario: the filter that removes SEI is switched to one that keeps it. The join must be refused. A failure means copied messages could end up in the output.
    def test_an_export_that_keeps_copied_messages_is_refused(self):
        # Two HEVC clips.
        clips = self.clips[media.HEVC][:2]
        # Use the setup-only filter; stub the run log, silence printing, capture the failure and expect SystemExit.
        with patch.object(worker, 'HEVC_SETUP_AND_SEI_REMOVAL', worker.HEVC_SETUP_REMOVAL), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            # Run the job; it must stop.
            worker.run_join_job({'sources': list(map(str, clips)), 'destination': str(self.folder / 'sei.mp4')})
        # The failure says the messages are still there.
        self.assertIn('still carries the messages', str(failed.call_args.args[1]))
        # Nothing was saved.
        self.assertFalse((self.folder / 'sei.mp4').exists())

    # Scenario: HEVC clips without sound are joined into MP4/MOV; the packets stay the sources' own. A failure means added setup data or changed packets.
    def test_hevc_without_sound_keeps_the_sources_own_packets(self):
        # The clips.
        clips = []
        # Make three.
        for number in range(3):
            # Where this one goes.
            path = self.folder / f'quiet-{number}.mov'
            # Encode a 2 s HEVC clip without sound (info=0 leaves out x265's version message).
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                      f'testsrc2=s=320x180:r=30:d=2,hue=h={number * 67}', '-vf',
                      'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
                      '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                      'log-level=none:keyint=30:min-keyint=30:scenecut=0:info=0', path)
            # Keep it.
            clips.append(path)

        # Helper: the stored packet hashes of a file.
        def packets(path):
            # Read each packet's hash without applying edit lists.
            return [p['data_hash'] for p in worker.mp4_edits._packets(worker.tool('ffprobe'), path, True)]

        # Both outputs.
        for extension in ('.mp4', '.mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Join the clips.
                output, text = self.join(clips, f'quiet{extension}')
                # The log mentions setup data inside the video.
                self.assertIn('setup data inside the video', text)
                # Count the setup units in the packets.
                coverage = worker.setup_coverage(output, 0)
                # None were added.
                self.assertEqual((coverage['vps'], coverage['sps'], coverage['pps']), (0, 0, 0))
                # The output's packets are exactly the sources', in order.
                self.assertEqual(packets(output), [digest for clip in clips for digest in packets(clip)])

    # Scenario: after a good Matroska join, the last end-padding value is halved in the file. The verifier must refuse it. A failure means a changed padding is not noticed.
    def test_a_joined_file_with_changed_end_padding_is_refused(self):
        # Two clips.
        clips = self.clips[media.H264][:2]
        # Stage them for appending, with no cut.
        parts, movies = worker.stage_for_append(clips, list(clips), [worker.join_probe(c) for c in clips],
                                                Path(tempfile.mkdtemp(dir=self.folder)))
        # The joined file.
        output = self.folder / 'padding.mkv'
        # Append them with MKVToolNix.
        worker.append_join_clips(parts, output, shutil.which('mkvmerge'), movies)
        # A scratch folder for the verifier.
        check = Path(tempfile.mkdtemp(dir=self.folder))
        # The verifier records accepted priming changes here.
        primed = {}
        # The good file passes.
        worker.verify_join_packets(parts, output, movies, check, primed)
        # The second section arrived without its start skip, which is allowed and reported.
        # Section 1's track 1 lost its 1024 start skip, which is accepted and reported.
        self.assertEqual(primed, {(1, 1): 1024})
        # Read the file for damage.
        data = bytearray(output.read_bytes())
        # Matroska's DiscardPadding element holds the end padding in nanoseconds. Halve the last one.
        # Find the last DiscardPadding element (id 0x75A2).
        at = data.rfind(b'\x75\xa2')
        # Its size: the length byte with the top marker bit removed.
        length = data[at + 2] & 0x7f
        # Its value (big-endian).
        value = int.from_bytes(data[at + 3:at + 3 + length], 'big')
        # There must be padding to change.
        self.assertGreater(value, 0)
        # Halve it, keeping the same length.
        data[at + 3:at + 3 + length] = (value // 2).to_bytes(length, 'big')
        # Where the damaged file goes.
        bad = self.folder / 'padding-changed.mkv'
        # Write it.
        bad.write_bytes(data)
        # The verifier must refuse it.
        with self.assertRaisesRegex(ValueError, 'priming or end padding'):
            # Verify the damaged file.
            worker.verify_join_packets(parts, bad, movies, check)

    # Scenario: setup data added into the packets is checked against the source. Wrong or missing data is refused. A failure means bad setup data is accepted.
    def test_added_setup_data_is_checked_against_the_source(self):
        # One HEVC clip.
        clip = self.clips[media.HEVC][0]
        # The clip as made has no in-band setup data.
        self.assertFalse(worker.setup_is_complete(worker.setup_coverage(clip, 0)))
        # Add it.
        after = worker.add_inband_setup(clip, self.folder / 'inband', 0)
        # Now it is complete.
        self.assertTrue(worker.setup_is_complete(worker.setup_coverage(after, 0)))
        # A copy that gained nothing is refused.
        # A plain copy.
        plain = self.folder / 'plain.mkv'
        # Copy without any change.
        media.run(media.FFMPEG, '-v', 'error', '-i', clip, '-c', 'copy', plain)
        # The check must refuse it.
        with self.assertRaisesRegex(ValueError, 'lack their setup data'):
            # Check the copy.
            worker.verify_inband_setup(clip, plain, 0)
        # So is another clip's video.
        # The second clip with setup data added.
        other = worker.add_inband_setup(self.clips[media.HEVC][1], self.folder / 'other', 0)
        # Another clip's video must be refused.
        with self.assertRaisesRegex(ValueError, 'Adding setup data'):
            # Check against the first clip.
            worker.verify_inband_setup(clip, other, 0)
        # And setup data that is not the one the source holds.
        # The clip's own setup data, changeable.
        stored = bytearray(worker.video_extradata(clip, 0))
        # Its units.
        units = worker.hvcc_units(bytes(stored))
        # The last PPS (type 34) unit.
        last = next(unit for kind, unit in units if kind == 34)
        # Flip one bit in its last byte.
        stored[stored.index(last) + len(last) - 1] ^= 1
        # Pretend the source holds the changed data.
        with patch.object(worker, 'video_extradata', return_value=bytes(stored)), \
                self.assertRaisesRegex(ValueError, 'the source does not hold'):
            # The added data no longer matches: refused.
            worker.verify_inband_setup(clip, after, 0)


# Tests of the fallback levels (docs/plans/exact-starts.md 4.4): when an exact start fails, the join is made again with sections starting at their keyframes. Failures are injected on purpose.
# A failure means a failed join is published, retried the wrong way, or leaves scratch files.
@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge'),
                     'needs FFmpeg with x264 and x265, and MKVToolNix')
class FallbackTests(unittest.TestCase):
    """Fallback levels 1 and 2 (docs/plans/exact-starts.md 4.4), with injected failures. The method is set here, on
    clips of either kind, and for level 2 the cut itself is made at the keyframe. test_exact_sections.py makes real
    re-compressed starts.
    """

    # Runs once: makes two 2 s clips of each kind.
    @classmethod
    def setUpClass(cls):
        # A scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember it.
        cls.folder = Path(folder.name)
        # Two clips of each kind.
        cls.clips = {kind: [media.make_clip(cls.folder / f'{kind}-{n}{extension}', kind, n, seconds=2)
                            for n in range(2)]
                     for kind, extension in ((media.H264, '.mp4'), (media.HEVC, '.mov'))}

    def join(self, clips, name, patches=(), cuts=True, recompress=True, fails=False):
        """Join the clips, the second starting between keyframes. cuts says the re-compressed cut succeeds.
        Returns what was printed and, for each attempt, its folder, its methods and the folders then there.
        """
        # Where the output goes.
        output = self.folder / name
        # The job: two clips, the second starting at 1.2 s (between keyframes).
        job = {'sources': list(map(str, clips)), 'destination': str(output),
               'trims': [{}, {'start': '1.2'}]}
        # The start choice for the second clip: re-compress to start at picture 36.
        choice = {'method': 'recompress', 'wanted': 36, 'first_key': 30, 'frames': 24}
        # Keep the real cut and build functions; collect the attempts.
        real_trim, real_build, attempts = worker.trim_join_clip, worker.build_join, []

        # A wrapper for the cut.
        def trim(*arguments, **named):
            # When cuts says the re-compressed cut succeeds...
            if cuts and named.get('method') == 'recompress':
                # ...the test cuts at the keyframe instead (the test cannot make a real re-compressed start here).
                named['method'] = 'keyframe'
            # Run the real cut.
            return real_trim(*arguments, **named)

        # A wrapper that records each build attempt.
        def build(sources, movies, trims, methods, folder, plan, early):
            # Record the attempt folder, its methods and the folders then present.
            attempts.append((folder.name, list(methods), sorted(path.name for path in folder.parent.iterdir())))
            # Run the real build.
            return real_build(sources, movies, trims, methods, folder, plan, early)

        # All the patches: log stubs, the recording build, the cut wrapper, no failure report, and the caller's patches.
        patches = [patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), patch.object(worker, 'build_join', build),
                   patch.object(worker, 'trim_join_clip', trim), patch.object(worker, 'report_failure'), *patches]
        # When a re-compressed start is wanted...
        if recompress:
            # ...make the start choice recompress for the second clip.
            patches.append(patch.object(worker, 'join_start_choices', return_value=[None, choice]))
        # Start every patch.
        for each in patches:
            # patch.start() turns one patch on until stop().
            each.start()
        # Capture the output.
        with patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the job.
            try:
                # The real join.
                worker.run_join_job(job)
            # The worker exited.
            except SystemExit:
                # An exit is only expected when fails is true.
                if not fails:
                    # Otherwise fail with the end of the output.
                    self.fail(printed.getvalue()[-3000:])
            # No exit happened.
            else:
                # If a failure was expected, saving is wrong.
                self.assertFalse(fails, 'the join was saved')
            # Always stop the patches.
            finally:
                # Stop in reverse order.
                for each in reversed(patches):
                    # Turn the patch off.
                    each.stop()
        # The file exists only if the join was meant to succeed.
        self.assertEqual(output.exists(), not fails)
        # No scratch folders remain.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        # Hand back the text and the attempts.
        return printed.getvalue(), attempts

    def once(self, name, error):
        """A patch that makes the named function fail the first time it is called, and then work as usual."""
        # Keep the real function and a call list.
        real, calls = getattr(worker, name), []

        # The wrapper.
        def failing(*arguments, **named):
            # Count this call.
            calls.append(arguments)
            # On the first call only...
            if len(calls) == 1:
                # ...raise the injected error.
                raise error
            # Later calls work as normal.
            return real(*arguments, **named)

        # Return the patch (not yet started).
        return patch.object(worker, name, failing)

    # Test helper: the exact text the log gives when a section is moved back to its keyframe because of `reason`.
    def notice(self, reason, clip='h264-1.mp4'):
        # The message with the cause, the 6 frames early and the standard note.
        return (f'Clip 2 ({clip}): this section starts 6 frame(s) early, at keyframe 31. The join with exact starts '
                f'was checked and FAILED ({reason}), so every such section starts at its keyframe.'
                + worker.early_frames_note(1, 6) + ' The cause may lie elsewhere in the join.')

    # Test helper: check that the join was made twice, the first attempt's files were gone before the second, and the notice was given twice.
    def check_second_attempt(self, text, attempts, reason, clip='h264-1.mp4'):
        # Two attempts: the second uses keyframes only.
        self.assertEqual([(name, methods) for name, methods, _ in attempts],
                         [('attempt-1', ['keyframe', 'recompress']), ('attempt-2', ['keyframe', 'keyframe'])])
        # The first attempt's files are gone before the second begins.
        # The first attempt's folder was removed before the second began.
        self.assertNotIn('attempt-1', attempts[1][2])
        # The notice is given when it happens and again with the completion message.
        # The notice appears twice: when it happens and with the completion message.
        self.assertEqual(text.count(self.notice(reason, clip)), 2, text[-3000:])
        # The last copy comes after the completion message.
        self.assertLess(text.index('Joined and verified'), text.rindex(self.notice(reason, clip)))

    # Scenario: the first append fails. The join is made again from keyframes and FFmpeg stream copy is not used. A failure means no second attempt, or FFmpeg is used wrongly.
    def test_a_failed_append_makes_the_join_again(self):
        # Fail the first append_join_clips call.
        text, attempts = self.join(self.clips[media.H264], 'append.mkv',
                                   [self.once('append_join_clips', RuntimeError('injected append failure.'))])
        # Check the second attempt and notices.
        self.check_second_attempt(text, attempts, 'injected append failure')
        # FFmpeg stream copy was not used.
        self.assertNotIn('FFmpeg stream copy', text)

    # Scenario: the first output check fails, for MKV and MP4. The join is made again. A failure means a failed check ends the join.
    def test_a_failed_check_makes_the_join_again(self):
        # Both outputs.
        for extension in ('.mkv', '.mp4'):
            # Report separately.
            with self.subTest(extension=extension):
                # Fail the first verify_join_output call.
                text, attempts = self.join(self.clips[media.H264], f'checked{extension}',
                                           [self.once('verify_join_output', ValueError('injected check failure'))])
                # Check the second attempt.
                self.check_second_attempt(text, attempts, 'injected check failure')
                # FFmpeg was not used.
                self.assertNotIn('FFmpeg stream copy', text)

    # Scenario: adding setup data to HEVC fails the first time. The second attempt stages it again in its own folder. A failure means the second attempt reuses a bad staged file.
    def test_failed_setup_data_makes_the_join_again_and_is_staged_again(self):
        # Keep the real function and record folders.
        real, folders = worker.add_inband_setup, []

        # The wrapper.
        def failing(before, folder, video_index):
            # Record the folder.
            folders.append(folder)
            # First call only...
            if len(folders) == 1:
                # ...fails.
                raise ValueError('injected setup failure')
            # Later calls work.
            return real(before, folder, video_index)

        # Join with the failing wrapper.
        text, attempts = self.join(self.clips[media.HEVC], 'setup.mkv', [patch.object(worker, 'add_inband_setup',
                                                                                      failing)])
        # Check the second attempt (the HEVC clip is hevc-1.mov).
        self.check_second_attempt(text, attempts, 'injected setup failure', 'hevc-1.mov')
        # FFmpeg was not used.
        self.assertNotIn('FFmpeg stream copy', text)
        # Setup data was staged once in each attempt's folder.
        self.assertEqual({folder.parent.name for folder in folders}, {'attempt-1', 'attempt-2'})

    # Scenario: the second clip has its streams swapped in order and the forecast of picture reordering is made to say False wrongly. A join with a re-compressed start must still never be given to FFmpeg's append (docs/plans/exact-starts.md 4.3.6). A failure means FFmpeg joins a section it cannot join.
    def test_a_reorder_the_forecast_missed_never_reaches_ffmpeg_with_a_recompressed_start(self):
        # The two clips.
        first, second = self.clips[media.H264]
        # A copy of the second clip with sound first, then video.
        turned = self.folder / 'turned.mp4'
        # Copy without re-encoding, mapping audio before video.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', second, '-map', '0:a', '-map', '0:v', '-c',
                  'copy', '-fflags', '+bitexact', turned)
        # Record which append was used, and keep the real one.
        used, real = [], worker.append_join_clips

        # A wrapper for the append.
        def appended(sources, output, mkvmerge, *others):
            # Record the attempt folder and whether MKVToolNix was used.
            used.append((output.parent.name, bool(mkvmerge)))
            # Run the real append.
            return real(sources, output, mkvmerge, *others)

        # Join with the wrapper and the wrong forecast.
        text, attempts = self.join([first, turned], 'turned.mkv', [patch.object(worker, 'append_join_clips',
                                                                                appended),
                                                                   patch.object(worker, 'forecast_reordered',
                                                                                return_value=False)])
        # Only the second attempt appended, without MKVToolNix, i.e. FFmpeg.
        self.assertEqual(used, [('attempt-2', False)])
        # The first attempt was refused with the 4.3.6 reason.
        self.check_second_attempt(text, attempts, 'A section that starts with re-compressed pictures cannot be '
                                  'joined by FFmpeg (docs/plans/exact-starts.md 4.3.6)', 'turned.mp4')

    # Scenario: only the re-compressed cut of one clip fails. That clip falls back to its keyframe by itself and the join is not repeated. A failure means the whole join is repeated, or the notice is wrong.
    def test_a_cut_that_fails_falls_back_on_its_own(self):
        # Keep the real cut and record folders.
        real, folders = worker.trim_join_clip, []

        # A wrapper that records and runs the real cut.
        def seen(source, movie, start, end, folder, *others, **named):
            # Record the folder and the method.
            folders.append((folder.name, named['method']))
            # Run the real cut.
            return real(source, movie, start, end, folder, *others, **named)

        # A wrapper that fails the re-compressed cut.
        def failing(*arguments, **named):
            # Only for that method.
            if named['method'] == 'recompress':
                # Record the attempt without running it.
                seen_only(*arguments, **named)
                # Then fail.
                raise ValueError('injected cut failure')
            # Other methods run normally.
            return seen(*arguments, **named)

        # Record a call without running the real cut.
        def seen_only(source, movie, start, end, folder, *others, **named):
            # Record the folder and method.
            folders.append((folder.name, named['method']))

        # Install the failing wrapper.
        with patch.object(worker, 'trim_join_clip', failing):
            # Join; cuts=False leaves the re-compressed method in place so it can fail.
            text, attempts = self.join(self.clips[media.H264], 'level-1.mkv', cuts=False)
        # The clip was tried by re-compression, then cut at its keyframe in a separate folder.
        self.assertEqual(folders, [('cut-1', 'recompress'), ('cut-1-keyframe', 'keyframe')])
        # One attempt only.
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1'])
        # Here the clip's own cut failed, so the notice is about that clip.
        # The notice is about that clip and is given twice.
        self.assertEqual(text.count('Clip 2 (h264-1.mp4): the exact start was checked and FAILED (injected cut failure), '
                                    'so it starts 6 frame(s) early, at keyframe 31.' + worker.early_frames_note(1, 6)
                                    + ' The rest of the join was checked as usual.'), 2)

    # Scenario: every output check fails, so both attempts fail. Nothing is published. A failure means a file that failed twice is saved, or more than two attempts are made.
    def test_a_second_failure_publishes_nothing(self):
        # Join with verify_join_output always failing; fails=True means an exit is expected.
        text, attempts = self.join(
            self.clips[media.H264], 'twice.mkv',
            [patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))], fails=True)
        # Exactly two attempts.
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1', 'attempt-2'])
        # The second attempt has no re-compressed start, so FFmpeg's joining is allowed there.
        # FFmpeg's append was used once, in the second attempt.
        self.assertEqual(text.count('Appending with FFmpeg stream copy'), 1)

    # Scenario: no re-compressed start was chosen, so a failure ends the join without a second attempt. A failure means a retry that was not needed.
    def test_without_a_recompressed_start_a_failure_ends_the_join_as_before(self):
        # Join with the check always failing and no re-compressed start.
        text, attempts = self.join(
            self.clips[media.H264], 'plain.mkv',
            [patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))], recompress=False,
            fails=True)
        # One attempt only.
        self.assertEqual([name for name, _, _ in attempts], ['attempt-1'])
        # FFmpeg's stream copy was used for it.
        self.assertEqual(text.count('Appending with FFmpeg stream copy'), 1)
        # Nothing about exact starts is said.
        self.assertNotIn('exact start', text)

    # Scenario: the user stops the job (Cancelled) at each stage. The stop must pass through, no second attempt is made and nothing is saved. A failure means a stop is treated as an ordinary failure and the join starts again.
    def test_stop_is_never_caught(self):
        # Each stage that can be stopped.
        for name in ('trim_join_clip', 'stage_for_append', 'append_join_clips', 'verify_join_output'):
            # Report separately.
            with self.subTest(stopped_in=name):
                # Make that stage raise Cancelled.
                stopped = patch.object(worker, name, side_effect=worker.job_control.Cancelled())
                # Keep the real build and record the attempts.
                real_build, attempts = worker.build_join, []

                # A recording wrapper.
                def build(*arguments):
                    # Record the attempt folder name.
                    attempts.append(arguments[4].name)
                    # Run the real build.
                    return real_build(*arguments)

                # The job: two clips, the second starting at 1.2 s.
                job = {'sources': list(map(str, self.clips[media.H264])),
                       'destination': str(self.folder / f'stop-{name}.mkv'), 'trims': [{}, {'start': '1.2'}]}
                # The start choice for the second clip.
                choice = {'method': 'recompress', 'wanted': 36, 'first_key': 30, 'frames': 24}
                # All the stubs, and expect Cancelled to escape.
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch.object(worker, 'build_join', build), \
                        patch.object(worker, 'join_start_choices', return_value=[None, choice]), stopped, \
                        patch('sys.stdout', new_callable=io.StringIO), \
                        self.assertRaises(worker.job_control.Cancelled):
                    # The cut is real for the later stages, so it is asked for the keyframe.
                    # If the cut itself is stopped, run the job as is.
                    if name == 'trim_join_clip':
                        # The job.
                        worker.run_join_job(job)
                    # Otherwise let the cut work, by keyframe.
                    else:
                        # Keep the real cut.
                        real = worker.trim_join_clip
                        # Force the keyframe method for every cut.
                        with patch.object(worker, 'trim_join_clip',
                                          lambda *a, **k: real(*a, **dict(k, method='keyframe'))):
                            # Run the job until the later stage is stopped.
                            worker.run_join_job(job)
                # Only one attempt was made.
                self.assertEqual(attempts, ['attempt-1'])
                # Nothing was saved.
                self.assertFalse((self.folder / f'stop-{name}.mkv').exists())
                # No scratch folders remain.
                self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])


# Tests of where each section's pictures and sound land in MP4 and MOV joins (docs/plans/exact-starts.md 4.12, test 2), read three ways.
# A failure means sound or pictures are out of step in a joined file. Skipped without the encoders, MKVToolNix, the Apple AAC encoder and swiftc.
@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge')
                     and media.has_encoder('aac_at') and apple_check.SWIFTC,
                     'FFmpeg with x264, x265 and Apple AAC, MKVToolNix and swiftc are needed')
class SoundPositionTests(unittest.TestCase):
    """Where each section's pictures and sound are in MP4 and MOV joins (docs/plans/exact-starts.md 4.12, test 2).

    Three readings: AVFoundation, FFmpeg by timestamps, and FFmpeg's sound decoded as one run. In each, every
    section's first picture must be where the layout planned it, and every burst of sound must sit against that
    picture as it does in the source, read the same way.
    """

    # Runs once: makes a scratch folder and a cache of generated clips.
    @classmethod
    def setUpClass(cls):
        # A scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember it.
        cls.folder = Path(folder.name)
        # The cache of clips made, so each kind is made once.
        cls.made = {}

    # Test helper: three clips with bursts of sound for the given source container, video kind and sound codec, made once and cached. Returns (clips to join, reference clips).
    def clips(self, container, kind, codec):
        # The cache key.
        key = container, kind, codec
        # Only make them the first time.
        if key not in self.made:
            # PCM sound needs a MOV container.
            extension = 'mov' if codec == 'pcm' else 'mp4'
            # Three clips with sound bursts.
            clips = [media.make_clip(self.folder / f'{kind}-{codec}-{n}.{extension}', kind, n, codec=codec,
                                     bursts=True) for n in range(3)]
            # For Matroska sources...
            if container == '.mkv':
                # ...copy each clip into an MKV.
                copies = [clip.with_name(f'{clip.stem}-copy.mkv') for clip in clips]
                # Copy each.
                for clip, copy in zip(clips, copies):
                    # Copy without re-encoding.
                    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', copy)
                # Join the MKV copies; read the MP4 originals as the reference.
                self.made[key] = copies, clips
            # Other containers...
            else:
                # ...join and read the same files.
                self.made[key] = clips, clips
        # Return the cached pair.
        return self.made[key]

    # Test helper: run a join and return (output, the layout plan, the printed text). `trim` is False, a list of trims, or any true value for 1-3 s on every clip.
    def join(self, clips, name, trim):
        # Where the output goes.
        output = self.folder / name
        # The job dictionary.
        job = {'sources': list(map(str, clips)), 'destination': str(output)}
        # Add trims when asked.
        if trim:
            # Use the given list or 1-3 s for each clip.
            job['trims'] = trim if isinstance(trim, list) else [{'start': '1', 'end': '3'}] * len(clips)
        # Keep the real edit writer and an empty plan.
        real, planned = worker.mp4_edits.write_join_edits, {}

        # A wrapper that keeps the plan.
        def written(*arguments):
            # Run the real writer and copy its plan.
            planned.update(real(*arguments))
            # Return the plan.
            return planned

        # Stubs for the log, the wrapper and captured output.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            # Run the job.
            try:
                # The real join.
                worker.run_join_job(job)
            # A failure exit.
            except SystemExit:
                # Fail with the end of the output.
                self.fail(printed.getvalue()[-3000:])
        # The whole output.
        text = printed.getvalue()
        # The line-up notice.
        self.assertIn(f'lined up and checked at the start of each of {len(clips)} section(s)', text)
        # Return all three.
        return output, planned, text

    def readings(self, path, rate, apple):
        """{reading: (picture hashes, picture times, [(time, level)] of the bursts)}."""
        # The three readings.
        result = {}
        # When each picture is shown.
        times = media.picture_times(path)
        # A hash of each picture.
        hashes = media.picture_hashes(path)
        # Reading 1: sound placed by FFmpeg's timestamps.
        result['by time'] = hashes, times, media.burst_places(media.timed_sound(path, rate), rate)
        # Reading 2: all the sound decoded as one run.
        samples, start = media.one_run_sound(path, rate)
        # Where the bursts fall in that run.
        result['one run'] = hashes, times, media.burst_places(samples, rate, start)
        # Reading 3, only when Apple's decoder is wanted...
        if apple:
            # ...decode with AVFoundation.
            pictures, samples = apple_check.decode(path, rate)
            # Pictures, times and bursts as Apple reads them.
            result['Apple'] = ([whole for _, whole, _ in pictures], [time for time, _, _ in pictures],
                               media.burst_places(samples, rate))
        # Return the readings.
        return result

    # Test helper: compare the joined `output` with the references in every reading. Pictures must be the planned ones in order and each sound burst must be where it is in the source. Returns the worst lag found in each reading.
    def check(self, clips, references, output, planned, rate, trim, apple=True, tracks=('Apple', 'by time', 'one run'),
              rounded=False, sections=None, joined=()):
        # sections gives each section's first picture and number of pictures, where they are not those of a cut at
        # 1 to 3 s. joined names the readings whose sound is not checked within 30 ms after a join (see below).
        # rounded: the sources are Matroska, which keeps their times to the millisecond only (E16 g).
        # The output's readings.
        found = self.readings(output, rate, apple)
        # The expected picture hashes for each reading.
        wanted = {reading: [] for reading in found}
        # A running picture count and the worst lag found.
        total, worst = 0, {}
        # The sources' readings and sections.
        sources = []
        # Each section's source.
        for number, (clip, reference) in enumerate(zip(clips, references)):
            # Its packets.
            table = worker.read_clip_packets(clip)
            # The video stream's index.
            video = next(t['index'] for t in worker.join_probe(clip)['streams'] if t['codec_type'] == 'video')
            # Picture times in display order.
            shown = sorted(packet['pts'] for packet in table[video])
            # By default the whole clip.
            first, count = 0, len(shown)
            # If the caller gave the sections...
            if sections:
                # ...use them.
                first, count = sections[number]
            # Otherwise for a trim...
            elif trim:
                # ...plan the 1-3 s cut.
                kept, begin, _ = worker.plan_clip_trim(table, video, Fraction(1), Fraction(3), quicktime=True)
                # The first kept picture and the picture count.
                first, count = shown.index(begin + shown[0]), len(kept[video])
            # Read the reference.
            sources.append((self.readings(reference, rate, apple), first, count))
        # Each section with its planned start.
        for number, ((source, first, count), start) in enumerate(zip(sources, planned['starts']), 1):
            # Each reading.
            for reading, (hashes, times, bursts) in found.items():
                # The same reading of the source.
                original_hashes, original_times, original = source[reading]
                # The expected pictures of this section.
                wanted[reading] += original_hashes[first:first + count]
                # The section's first picture is shown at its planned start, within 1 ms.
                self.assertAlmostEqual(times[total], float(start), delta=0.001,
                                       msg=f'{reading}: section {number} pictures')
                # Skip sound checks for readings not asked for.
                if reading not in tracks:
                    # Go to the next reading.
                    continue
                # The source time range of this section.
                begins, ends = original_times[first], original_times[first] + count * float(
                    (original_times[-1] - original_times[0]) / (len(original_times) - 1))
                # Where each source burst should be in the output, with its level.
                expected = [(float(start) + time - begins, level) for time, level in original
                            if begins <= time < ends - 0.002]
                # There are enough bursts to measure.
                self.assertGreater(len(expected), 5)
                # Each burst.
                for time, level in expected:
                    # Readings listed in `joined` skip the first 30 ms after a join (a known case).
                    if reading in joined and number > 1 and time - float(start) < 0.03:
                        # Skip it.
                        continue
                    # The output burst nearest in time.
                    near = min(bursts, key=lambda burst: abs(burst[0] - time))
                    # How late (or early) it is.
                    lag = near[0] - time
                    # Its level matches the source's (to 1), so the sound is not damaged.
                    self.assertLessEqual(abs(near[1] - level), 1, f'{reading}: section {number} sound damaged')
                    # Allowed lag: two samples for Apple, otherwise 1 ms.
                    limit = 2 / rate + 1e-6 if reading == 'Apple' and not rounded else 0.001
                    # The lag is within the limit.
                    self.assertLessEqual(abs(lag), limit,
                                         f'{reading}: section {number} sound {lag * 1000:.3f} ms at {time:.3f} s')
                    # Remember the worst lag.
                    worst[reading] = max(worst.get(reading, 0), abs(lag))
            # Move on by this section's pictures.
            total += count
        # Check pictures last.
        for reading, (hashes, _, _) in found.items():
            # The output's pictures are exactly the wanted ones.
            self.assertEqual(hashes, wanted[reading], f'{reading}: pictures')
        # Return the worst lags.
        return worst

    # (container of the sources, video, sound, trimmed, outputs)
    # The cases: source container, video kind, sound codec, trimmed or not, and outputs.
    CASES = (('.mp4', media.H264, 'aac', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'aac', True, ('.mp4', '.mov')),
             ('.mp4', media.HEVC, 'aac', False, ('.mov',)),
             ('.mp4', media.HEVC, 'aac', True, ('.mov',)),
             ('.mp4', media.H264, 'aac_at', False, ('.mp4',)),
             ('.mp4', media.H264, 'ac3', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'ac3', True, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'eac3', False, ('.mp4',)),
             ('.mp4', media.H264, 'eac3', True, ('.mp4',)),
             ('.mp4', media.H264, 'pcm', False, ('.mov',)),
             ('.mp4', media.H264, 'pcm', True, ('.mov',)),
             # AVFoundation lists no sound track in these MP3 files, the sources included (E17 i), so MP3 sound is
             # measured in FFmpeg only. Whole clips are #129.
             ('.mp4', media.H264, 'mp3', False, ('.mp4', '.mov')),
             ('.mp4', media.H264, 'mp3', True, ('.mp4', '.mov')),
             ('.mkv', media.H264, 'aac', False, ('.mp4',)),
             ('.mkv', media.H264, 'aac', True, ('.mp4',)))

    # Scenario: join each case into each output and check every section in all three readings. A failure means a codec, container or trim combination puts sound or pictures out of step.
    def test_every_section_is_in_step_in_all_three_readings(self):
        # Each case.
        for container, kind, codec, trim, outputs in self.CASES:
            # Its clips.
            clips, references = self.clips(container, kind, codec)
            # Each output.
            for extension in outputs:
                # Report each combination.
                with self.subTest(source=container, kind=kind, sound=codec, trim=trim, output=extension):
                    # Join.
                    output, planned, text = self.join(clips, f'{container[1:]}-{kind}-{codec}-{trim}{extension}', trim)
                    # No start offset change was reported.
                    self.assertNotIn('start offset changed', text)
                    # No track ran longer than the others.
                    self.assertNotIn('runs longer than the others', text)
                    # MP3 is not measured with Apple's decoder, which does not list its sound.
                    tracks = ('by time', 'one run') if codec == 'mp3' else ('Apple', 'by time', 'one run')
                    # Check every section.
                    worst = self.check(clips, references, output, planned, media.KINDS[kind][1], trim,
                                       rounded=container == '.mkv', tracks=tracks)
                    # Every wanted reading produced a measurement.
                    self.assertEqual(set(worst), set(tracks))

    def test_sound_ending_before_the_last_picture_does_ends_that_picture_early(self):
        """D-064: four seconds of sound beside 4.004 s of pictures, as at 29.97, 23.976 and 59.94 a second."""
        # Three picture rates with codecs and outputs.
        cases = ((Fraction(30000, 1001), 'ac3', ('.mp4', '.mov')), (Fraction(24000, 1001), 'eac3', ('.mp4',)),
                 (Fraction(60000, 1001), 'dts', ('.mp4',)))
        # Each case.
        for rate, codec, outputs in cases:
            # D-064 is about a section whose sound packets end before its pictures do. FFmpeg 9.1 writes 4 s of AC-3 as
            # 126 packets, the last of them mostly end padding, so the sound is made 3.99 s here: 125 whole packets
            # (4.000 s), the same on 9.0.x and 9.1. The 9.1 form is tested apart, below (#362, groups A8 and B).
            # Three clips whose sound is a little shorter than their pictures.
            clips = [media.make_clip(self.folder / f'short-{codec}-{n}.mp4', media.H264, n, codec=codec,
                                     bursts=True, picture_rate=rate,
                                     sound_seconds=media.SHORT_AC3_SECONDS if codec in ('ac3', 'eac3') else None)
                     for n in range(3)]
            # The number of pictures in a clip.
            count = len(media.picture_times(clips[0]))
            # Each output.
            for output_type in outputs:
                # Report each.
                with self.subTest(rate=rate, sound=codec, output=output_type):
                    # Join whole clips.
                    output, planned, text = self.join(clips, f'short-{codec}-end{output_type}', False)
                    # Four seconds of sound end this long before the pictures do.
                    # How much shorter the sound is than the pictures, in seconds.
                    short = count / rate - 4
                    # It is exactly 4 ms.
                    self.assertEqual(short, Fraction(4, 1000))
                    # Each later clip.
                    for number in (1, 2):
                        # The log says the last picture ends early.
                        self.assertIn(f'The last picture of clip {number} (short-{codec}-{number - 1}.mp4) '
                                      f'ends {math.ceil(short * 1000)} ms early', text)
                    # The 'stays on screen' notice does not appear.
                    self.assertNotIn('stays on screen', text)
                    # Each planned hold.
                    for hold in planned['holds']:
                        # It equals minus the shortfall.
                        self.assertAlmostEqual(float(hold), -float(short), delta=2 / planned['scale'])
                    # dts is not read through Apple's decoder.
                    tracks = ('Apple', 'by time', 'one run') if codec != 'dts' else ('by time', 'one run')
                    # Check every section.
                    worst = self.check(clips, clips, output, planned, 48000, False, tracks=tracks,
                                       sections=[(0, count)] * 3)
                    # Every wanted reading produced a measurement.
                    self.assertEqual(set(worst), set(tracks))

    def test_end_padding_that_the_encoder_marks_is_counted_as_sound_and_said(self):
        """#362 group A8, as it is today: a join into MP4 or MOV places a section's sound by its whole packets, so the
        end padding that FFmpeg 9.1 marks on a track's last AC-3 packet (1,280 samples for 4 s) is played at each join
        and the last picture stays on screen that long. Sound and pictures stay in step, and the Run Log says so. Where
        the clips carry no end padding (FFmpeg 9.0.x), D-064's "ends 4 ms early" is said instead. Playing the padding
        is not hidden by this test: the behaviour is the open issue it names, and this pins what is true now."""
        # 29.97 pictures a second.
        rate = Fraction(30000, 1001)
        # Three AC-3 clips.
        clips = [media.make_clip(self.folder / f'padded-{n}.mp4', media.H264, n, codec='ac3', bursts=True,
                                 picture_rate=rate) for n in range(3)]
        # The end padding (in samples) FFmpeg marked on the last AC-3 packet.
        padding = worker.last_end_padding(clips[0], 1)[1]
        # Pictures in a clip.
        count = len(media.picture_times(clips[0]))
        # Join them whole.
        output, planned, text = self.join(clips, 'padded-end.mp4', False)
        # Newer FFmpeg marks big end padding...
        if padding > 1000:
            # ...so the log says the last picture stays on screen while the sound ends...
            self.assertRegex(text, r'stays on screen for up to \d+ ms while its sound ends')
            # ...and not the older wording.
            self.assertNotIn('ends 4 ms early', text)
        # Older FFmpeg has no such padding...
        else:
            # ...so the older wording is used.
            self.assertIn('ends 4 ms early', text)
        # Either way, sound and pictures are in step.
        worst = self.check(clips, clips, output, planned, 48000, False, tracks=('Apple', 'by time', 'one run'),
                           sections=[(0, count)] * 3)
        # All three readings were measured.
        self.assertEqual(set(worst), {'Apple', 'by time', 'one run'})

    def test_a_join_made_by_ffmpeg_is_in_step_too(self):
        """#108 and #117: without MKVToolNix, AAC joins from MKV sources now reach MP4."""
        # Keep the real tool finder.
        real = worker.find_tool
        # MKV sources with AAC sound.
        clips, references = self.clips('.mkv', media.H264, 'aac')
        # Hide mkvmerge so the worker must use FFmpeg.
        with patch.object(worker, 'find_tool',
                          side_effect=lambda name, where: None if name == 'mkvmerge' else real(name, where)):
            # Join into MP4.
            output, planned, text = self.join(clips, 'ffmpeg-path.mp4', False)
        # FFmpeg did the append.
        self.assertIn('Appending with FFmpeg stream copy', text)
        # Sound and pictures are in step (MKV times are rounded to 1 ms).
        self.check(clips, references, output, planned, 48000, False, rounded=True)

    def test_a_longer_aac_track_gets_its_own_edits_beside_ac3(self):
        """4.12, test 3, with the tracks in both orders."""
        # Three AAC clips.
        aac, _ = self.clips('.mp4', media.H264, 'aac')
        # The AC-3 sound is made shorter than the AAC on purpose: FFmpeg 9.0.x did it by losing the end of the sound.
        # Three clips with shorter AC-3 sound.
        ac3 = [media.make_clip(self.folder / f'short-ac3-{n}.mp4', media.H264, n, codec='ac3', bursts=True,
                               sound_seconds=media.SHORT_AC3_SECONDS) for n in range(3)]
        # Both track orders.
        for first, second, name in ((aac, ac3, 'aac'), (ac3, aac, 'ac3')):
            # Add the second clip's sound as a second sound track.
            clips = [media.add_sound(one, other, self.folder / f'two-{name}-{n}.mp4')
                     for n, (one, other) in enumerate(zip(first, second))]
            # Report each order.
            with self.subTest(first=name):
                # Join.
                output, planned, text = self.join(clips, f'two-{name}.mp4', False)
                # The log says the AAC track gets edit lists.
                self.assertIn('In this join the AAC sound track runs longer than the others, so it is lined up with '
                              'edit lists.', text)
                # It warns of drift in players that run sound together.
                self.assertIn('drift up to about 64 ms late by the end', text)
                # #139: the lost first frame is named in the Run Log, as the guide does.
                # The log names the lost first frame.
                self.assertIn('can lose about the first fiftieth of a second of that track after each join', text)
                # Only the AAC track is lined up with edits.
                self.assertEqual([number for number, _ in planned['aligned']], [0 if name == 'aac' else 1])
                # Only the first track is measured. Where that is the AAC one, FFmpeg gets the first frame after each
                # join wrong (E17 e), and a player that runs the sound together hears it drift (notice J).
                # Check the first track in each reading as planned.
                self.check(clips, clips, output, planned, 48000, False, sections=[(0, 120)] * 3,
                           tracks=('Apple', 'by time') if name == 'aac' else ('Apple', 'by time', 'one run'),
                           joined=('by time',) if name == 'aac' else ())

    def lead_in_join(self, clips, name, hidden=11):
        """Sections 2 and 3 start 11 pictures after a keyframe, which a join hides (4.12, test 7)."""
        # The picture rate for this kind of clip.
        rate = media.KINDS[clips[0][1]][0]
        # The start time of the picture `hidden` pictures after the second key picture.
        start = f'{float((round(rate) + hidden) / rate):.6f}'
        # Join with the first section whole and the others starting there.
        return self.join([clip for clip, _ in clips], name, [{}] + [{'start': start, 'end': '3'}] * 2)

    def test_lead_ins_show_exactly_the_chosen_pictures(self):
        """4.12, test 7."""
        # Cases: kind, B-frames (pictures predicted from later ones) and output.
        for kind, b_frames, extension in ((media.HEVC, 0, '.mp4'), (media.HEVC, 3, '.mov'),
                                          (media.H264, 0, '.mp4'), (media.H264, 0, '.mov')):
            # Report each.
            with self.subTest(kind=kind, b_frames=b_frames, output=extension):
                # Three clips.
                clips = [media.make_clip(self.folder / f'lead-{kind}-{b_frames}-{n}.mp4', kind, n, bursts=True,
                                         b_frames=b_frames) for n in range(3)]
                # B-frame video is not hidden automatically (notice K), so those joins choose it here.
                # For B-frame video, make the forecast say there is no reordering, so a hidden lead-in is chosen.
                with patch.object(worker.exact_starts, 'reordered_pictures', return_value=False) if b_frames \
                        else contextlib.nullcontext():
                    # Join with lead-ins.
                    output, planned, _ = self.lead_in_join([(clip, kind) for clip in clips],
                                                           f'lead-{kind}-{b_frames}{extension}')
                # Pictures in a clip.
                total = len(media.picture_times(clips[0]))
                # The first section is whole.
                sections = [(0, total)]
                # The other sections start 11 pictures after a key picture.
                for clip in clips[1:]:
                    # Picture times.
                    shown = sorted(packet['pts'] for packet in worker.read_clip_packets(clip)[0])
                    # Plan the 1-3 s cut.
                    kept, begin, _ = worker.plan_clip_trim(worker.read_clip_packets(clip), 0, Fraction(1),
                                                           Fraction(3))
                    # The first seen picture is 11 after the cut start; 11 fewer pictures are seen.
                    sections.append((shown.index(begin + shown[0]) + 11, len(kept[0]) - 11))
                # Equal picture hashes: no hidden picture is presented, by FFmpeg or by AVFoundation. Apple's reader
                # stalls on some decodes where B-frames are hidden (E17 h), so those are read by FFmpeg only.
                # Apple is used only without B-frames.
                apple = not b_frames
                # Check pictures and sound.
                self.check(clips, clips, output, planned, media.KINDS[kind][1], False, sections=sections,
                           apple=apple, tracks=('Apple', 'by time', 'one run') if apple else ('by time', 'one run'))


# Tests of starting an MP4/MOV section between keyframes by hiding the pictures before it (a lead-in; docs/plans/exact-starts.md 4.5 and 4.12; section 5, test 2). The app's own Apple check is built and used.
# A failure means a section shows pictures it should hide, or fallbacks fail. Skipped without the tools and swiftc.
@unittest.skipUnless(media.has_encoder('libx265') and media.has_encoder('libx264') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class LeadInTests(unittest.TestCase):
    """Starting a section of an MP4 or MOV on a frame between keyframes, by hiding the pictures before it
    (docs/plans/exact-starts.md 4.5 and 4.12; section 5, test 2). The app's own Apple check is built and used.
    """

    # The checks of pictures and sound that SoundPositionTests uses.
    # Reuse the readings helper (class attribute copy).
    readings = SoundPositionTests.readings
    # Reuse the check helper.
    check = SoundPositionTests.check

    # Runs once: makes a scratch folder and compiles the Apple decode checker with swiftc.
    @classmethod
    def setUpClass(cls):
        # A scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # Remember it.
        cls.folder = Path(folder.name)
        # Where the compiled checker goes.
        cls.helper = cls.folder / 'AppleDecodeCheck'
        # Compile apple_decode_check.swift; check=True makes a failure stop the class.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(cls.folder / 'cache'), str(Path(worker.__file__).with_name('apple_decode_check.swift')),
                        '-o', str(cls.helper)), check=True, capture_output=True)

    # Test helper: make `count` clips with sound bursts and the given options.
    def clips(self, name, kind=media.HEVC, count=3, container='.mp4', b_frames=0, **options):
        # Pass the B-frame count on to make_clip.
        options['b_frames'] = b_frames
        # Make the clips.
        return [media.make_clip(self.folder / f'{name}-{n}{container}', kind, n, bursts=True, **options)
                for n in range(count)]

    def join(self, clips, name, trims, patches=(), helper=None, fails=False):
        """Run a join. Returns the output, the layout plan of the last attempt and what was printed."""
        # Where the output goes.
        output = self.folder / name
        # These tests are of hidden lead-ins, which HEVC would otherwise skip for re-compression (P11b).
        # The job, choosing the lead-in method for MP4.
        job = {'sources': list(map(str, clips)), 'destination': str(output), 'trims': trims,
               'exactStarts': {'mp4': 'lead-in'}}
        # Keep the real writer and an empty plan.
        real, planned = worker.mp4_edits.write_join_edits, {}

        # A wrapper keeping the plan of the last attempt.
        def written(*arguments):
            # Forget an earlier attempt's plan.
            planned.clear()
            # Run the real writer and keep its plan.
            planned.update(real(*arguments))
            # Return the plan.
            return planned

        # All the patches, including the Apple helper's path in the environment.
        patches = [patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)),
                   patch.object(worker, 'close_run_log'), patch.object(worker.mp4_edits, 'write_join_edits', written),
                   patch.object(worker, 'report_failure'),
                   patch.dict(os.environ, {'MEEDYA_APPLE_DECODE': str(helper or self.helper)}), *patches]
        # Start every patch.
        for each in patches:
            # Turn the patch on until stop().
            each.start()
        # Run and always stop the patches.
        try:
            # Capture the output.
            with patch('sys.stdout', new_callable=io.StringIO) as printed:
                # Run the job.
                try:
                    # The real join.
                    worker.run_join_job(job)
                # The worker exited.
                except SystemExit:
                    # Only expected when fails is true.
                    if not fails:
                        # Otherwise fail with the end of the output.
                        self.fail(printed.getvalue()[-3000:])
        # Always stop the patches.
        finally:
            # In reverse order.
            for each in reversed(patches):
                # Turn the patch off.
                each.stop()
        # The file exists only if the join was meant to succeed.
        self.assertEqual(output.exists(), not fails, printed.getvalue()[-3000:])
        # No scratch folders remain.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])
        # Return all three.
        return output, planned, printed.getvalue()

    def section(self, clip, start, end=None):
        """(first picture, pictures) a viewer should see of a section asked to start and end at these times."""
        # The clip's packets.
        table = worker.read_clip_packets(clip)
        # Picture times.
        shown = sorted(packet['pts'] for packet in table[0])
        # No start: the whole clip from its first picture.
        if start is None:
            # From the first picture; the planned kept packets.
            first, kept = 0, worker.plan_clip_trim(table, 0, None, end)[0]
        # A start was given.
        else:
            # The last picture shown at or before the start (1 ms tolerance).
            first = max(n for n, time in enumerate(shown) if time <= shown[0] + start + Fraction(1, 1000))
            # The planned kept packets.
            kept = worker.plan_clip_trim(table, 0, start, end, quicktime=True)[0]
        # The first picture and how many kept pictures are shown from there on.
        return first, sum(table[0][i]['pts'] >= shown[first] for i in kept[0])

    def exact(self, clips, name, times, kind=media.HEVC, references=None, **checks):
        """Join sections that start at the given times (None: whole clip) and end at 3 s, and check every shown
        picture and the sound, in AVFoundation and FFmpeg.
        """
        # Trims from the start times, ending at 3 s.
        trims = [{} if start is None else {'start': str(float(start)), 'end': '3'} for start in times]
        # Join.
        output, planned, text = self.join(clips, name, trims)
        # What a viewer should see of each section.
        sections = [self.section(clip, start, None if start is None else Fraction(3))
                    for clip, start in zip(clips, times)]
        # Each section.
        for number, start in enumerate(times, 1):
            # Whole sections have no hidden start.
            if start is not None:
                # The log names the exact start frame, by hiding pictures.
                self.assertIn(f'starting exactly at frame {sections[number - 1][0] + 1} by hiding', text)
        # Both decoders show the planned pictures.
        self.assertIn('FFmpeg and Apple\'s decoder show the planned pictures', text, text[-3000:])
        # The check could be made.
        self.assertNotIn('could not be checked', text)
        # Check pictures and sound.
        self.check(clips, references or clips, output, planned, media.KINDS[kind][1], False, sections=sections,
                   **checks)
        # Return the results.
        return output, planned, text

    def at(self, kind, pictures=11):
        """The time of the picture this many after the second keyframe (they are a second of pictures apart)."""
        # Pictures a second for this kind.
        rate = media.KINDS[kind][0]
        # The time, rounded to microseconds, as an exact Fraction.
        return Fraction(f'{float((round(rate) + pictures) / rate):.6f}')

    # Test helper: the same time as a float.
    def hidden_start(self, kind, pictures=11):
        # Convert.
        return float(self.at(kind, pictures))

    # Scenario: every section, even the first, starts between keyframes (5, 9 and 1 pictures in). A failure means a lead-in is not made or shows wrong pictures.
    def test_a_lead_in_in_every_section_the_first_included(self):
        # Both kinds.
        for kind, extension in ((media.HEVC, '.mov'), (media.H264, '.mp4')):
            # Report each.
            with self.subTest(kind=kind, output=extension):
                # Three clips.
                clips = self.clips(f'every-{kind}', kind)
                # Join and check.
                self.exact(clips, f'every-{kind}{extension}', [self.at(kind, 5), self.at(kind, 9), self.at(kind, 1)],
                           kind)

    # Scenario: one section alone starts exactly at its chosen picture, with each sound codec. A failure means a single section is not cut exactly, or a join notice appears where there is no join.
    def test_one_section_alone_starts_exactly(self):
        # Three sound codecs.
        for codec, extension in (('aac', '.mp4'), ('ac3', '.mov'), ('eac3', '.mp4')):
            # Report each.
            with self.subTest(sound=codec):
                # One clip.
                clips = self.clips(f'alone-{codec}', count=1, codec=codec)
                # Join and check.
                _, _, text = self.exact(clips, f'alone-{codec}{extension}', [self.at(media.HEVC)])
                # No join notices for a single section.
                self.assertNotIn('At each join', text)

    def test_an_open_gop_hevc_lead_in_with_b_frames(self):
        """Not chosen automatically (notice K); the rest of the path is the same when it is. FFmpeg reads the result:
        Apple's reader stalls on some decodes where B-frames are hidden.
        """
        # Three clips with B-frames and open key groups.
        clips = self.clips('open', b_frames=3, open_gop=True)
        # The first clip's video packets.
        table = worker.read_clip_packets(clips[0])[0]
        # The first key picture after the first packet.
        key = next(i for i, packet in enumerate(table) if packet['key'] and i)
        # The fixture really is open: pictures stored after a keyframe are shown before it.
        # Some later-stored picture is shown before that key picture, so the group is open.
        self.assertTrue(any(packet['pts'] < table[key]['pts'] for packet in table[key + 1:]))
        # A start 11 pictures after the key picture.
        start = table[key]['pts'] - min(p['pts'] for p in table) + Fraction(11) / media.KINDS[media.HEVC][0]
        # As text with microseconds.
        start = f'{float(start):.6f}'
        # Join with no Apple helper and the forecast saying 'no reordering'.
        output, planned, text = self.join(
            clips, 'open.mp4', [{}] + [{'start': start, 'end': '3'}] * 2, helper=self.folder / 'no-apple-here',
            patches=[patch.object(worker.exact_starts, 'reordered_pictures', return_value=False)])
        # The check could be made.
        self.assertNotIn('could not be checked', text)
        # What a viewer should see of each section.
        sections = [self.section(clips[0], None)] + [self.section(clip, Fraction(start), Fraction(3))
                                                     for clip in clips[1:]]
        # Check with FFmpeg's two readings.
        self.check(clips, clips, output, planned, media.KINDS[media.HEVC][1], False, sections=sections, apple=False,
                   tracks=('by time', 'one run'))

    # Scenario: clips flagged as rotated 90 degrees and mirrored are joined. The output must keep that orientation. A failure means turned video would come out upright.
    def test_a_rotated_and_mirrored_copy_keeps_its_orientation(self):
        # Three upright clips.
        plain = self.clips('upright')
        # The rotated copies.
        turned = []
        # Each clip.
        for number, clip in enumerate(plain):
            # Its copy.
            copy = self.folder / f'turned-{number}.mp4'
            # Copy and set a 90 degree rotation and a horizontal flip in the display matrix.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-display_rotation', '90', '-display_hflip',
                      '-i', clip, '-c', 'copy', '-fflags', '+bitexact', copy)
            # Keep it.
            turned.append(copy)
        # The orientation of the first copy.
        wanted = worker.video_orientation(worker.probe(turned[0])['streams'][0])
        # It is not upright.
        self.assertNotEqual(wanted, 'upright')
        # Join with lead-in starts.
        output, _, _ = self.exact(turned, 'turned.mp4', [None, self.at(media.HEVC), self.at(media.HEVC)])
        # The output has the same orientation.
        self.assertEqual(worker.video_orientation(worker.probe(output)['streams'][0]), wanted)

    # Scenario: with a lead-in, subtitles and chapters move to match the pictures that are seen. A failure means text appears at the wrong time.
    def test_a_lead_in_moves_subtitles_and_chapters_to_the_pictures_seen(self):
        # The clips with text.
        sources = []
        # Each clip.
        for number, clip in enumerate(self.clips('text', media.H264)):
            # Add one cue and two chapters.
            sources.append(media.add_text(
                clip, self.folder / f'text-{number}.mkv', cues=((2000, 2500, f'cue {number}'),),
                chapters=((0, 1700, f'first {number}'), (1700, 4000, f'second {number}'))))
        # The lead-in start time.
        start = self.at(media.H264)
        # The same trim for all three.
        trims = [{'start': str(float(start)), 'end': '3'}] * 3
        # Join.
        output, planned, text = self.join(sources, 'chosen.mp4', trims)
        # The check could be made.
        self.assertNotIn('could not be checked', text)
        # What a viewer should see.
        sections = [self.section(self.folder / f'text-{n}.mp4', start, Fraction(3)) for n in range(3)]
        # The MP4 originals as references.
        references = [self.folder / f'text-{n}.mp4' for n in range(3)]
        # Check sound and pictures.
        self.check(sources, references, output, planned, 48000, False, sections=sections, rounded=True)
        # The chapters in the output.
        listed = json.loads(media.run(shutil.which('ffprobe'), '-v', 'error', '-show_chapters', '-of', 'json',
                                      output))['chapters']
        # The section starts.
        starts = [float(value) for value in planned['starts']]
        # Each section's first chapter starts where the section is first seen, and the next keeps its own place.
        # The expected chapters: the first at the section start, the second where it was in the source.
        wanted = [(starts[n] + offset, f'{title} {n}') for n in range(3)
                  for offset, title in ((0, 'first'), (1.7 - float(start), 'second'))]
        # The titles match.
        self.assertEqual([chapter['tags']['title'] for chapter in listed], [title for _, title in wanted])
        # Each chapter.
        for chapter, (time, title) in zip(listed, wanted):
            # Start within 2 ms.
            self.assertAlmostEqual(float(chapter['start_time']), time, delta=0.002, msg=title)
        # Apple sees the same names.
        self.assertEqual([name for _, _, name in apple_check.chapters(output)], [title for _, title in wanted])
        # The subtitle packets as (time, size).
        cues = [line.split(',') for line in media.run(
            shutil.which('ffprobe'), '-v', 'error', '-select_streams', 's:0', '-show_entries',
            'packet=pts_time,size', '-of', 'csv=p=0', output).decode().split()]
        # Empty samples, which fill the time between cues, hold two bytes.
        # The times of real cues.
        shown = [float(line[0]) for line in cues if int(line[1]) > 2]
        # Each cue.
        for time, start_of_section in zip(shown, starts):
            # It is 2 s into the source minus the lead-in start.
            self.assertAlmostEqual(time, start_of_section + 2 - float(start), delta=0.002)
        # One cue for each section.
        self.assertEqual(len(shown), 3)

    # Test helper: check the log says the sections were moved back to their keyframes because of `reason`.
    def check_keyframe_start_instead(self, text, reason, clips=('retry-1.mp4', 'retry-2.mp4')):
        # Each section after the first.
        for number, clip in enumerate(clips, 2):
            # The expected notice.
            notice = (f'Clip {number} ({clip}): this section starts 11 frame(s) early, at keyframe 25. The join '
                      f'with exact starts was checked and FAILED ({reason}), so every such section starts at '
                      'its keyframe.' + worker.early_frames_note(number - 1, 11) + ' The cause may lie elsewhere in the '
                      'join.')
            # It appears twice.
            self.assertEqual(text.count(notice), 2, text[-4000:])
        # The retry was announced.
        self.assertIn('Joining again with those sections starting at their keyframes', text)
        # After the retry, no hiding is done.
        self.assertNotIn('by hiding', text.split('Joining again')[1])

    # Test helper: join three clips with a lead-in that is made to fail once, and check the saved file is the keyframe join. Returns the log text.
    def retried(self, name, patches=(), helper=None):
        # Three clips.
        clips = self.clips('retry')
        # The lead-in start.
        start = self.hidden_start(media.HEVC)
        # First section whole; the others start at the lead-in.
        trims = [{}] + [{'start': str(start), 'end': '3'}] * 2
        # Join.
        output, planned, text = self.join(clips, name, trims, patches=patches, helper=helper)
        # What was saved is the keyframe join.
        # Expected: the whole first clip, then 48 pictures from picture 24 of each other clip.
        sections = [(0, 96)] + [(24, 48)] * 2
        # The saved pictures are exactly those.
        self.assertEqual(media.picture_hashes(output),
                         [each for clip, (first, count) in zip(clips, sections)
                          for each in media.picture_hashes(clip)[first:first + count]])
        # Return the log.
        return text

    # Test helper: a patch that makes `module.name` raise `error` for the first `times` calls, then work as normal.
    def once(self, module, name, error, times=1):
        # Keep the real function and a call list.
        real, calls = getattr(module, name), []

        # The wrapper.
        def failing(*arguments, **named):
            # Count this call.
            calls.append(arguments)
            # While within the failing calls...
            if len(calls) <= times:
                # ...raise the error.
                raise error
            # Afterwards work normally.
            return real(*arguments, **named)

        # Return the patch.
        return patch.object(module, name, failing)

    # Scenario: each of four checks fails once. The join is made again from the keyframes and the saved file is valid. A failure means a failed check ends the join, or the notice is wrong.
    def test_a_failed_check_joins_again_from_the_keyframes(self):
        # Four injected failures: the seam check, the shown-pictures check, the output check, and the export.
        cases = ((worker.lead_in_checks, 'check_seams', worker.lead_in_checks.CheckFailed('injected seam failure'),
                  'injected seam failure'),
                 (worker.mp4_edits, '_check_shown', ValueError('Injected: not shown'), None),
                 (worker, 'verify_join_output', ValueError('injected join failure'), 'injected join failure'),
                 (worker, 'remux', RuntimeError('injected export failure'), 'injected export failure'))
        # Each case.
        for module, name, error, reason in cases:
            # Report each.
            with self.subTest(failed=name):
                # A join that MKVToolNix made is tried once more with FFmpeg's joining before it is given up.
                # The output check fails twice, since an MKVToolNix join is first tried again with FFmpeg.
                times = 2 if name == 'verify_join_output' else 1
                # Run the join with the failure.
                text = self.retried(f'retry-{name}.mp4', [self.once(module, name, error, times)])
                # Check the notice.
                self.check_keyframe_start_instead(
                    text, reason or 'the new file could not be written and checked (injected: not shown)')

    # Scenario: a fake Apple checker reports the wrong pictures. The join is made again from the keyframes. A failure means wrong pictures are published.
    def test_apple_showing_other_pictures_joins_again(self):
        # The fake checker's path.
        wrong = self.folder / 'wrong-apple'
        # A shell script that prints a wrong result.
        wrong.write_text('#!/bin/sh\necho "0.000000 0"\n')
        # Make it executable.
        wrong.chmod(0o755)
        # Join using it.
        text = self.retried('retry-wrong.mp4', helper=wrong)
        # Check the notice.
        self.check_keyframe_start_instead(
            text, 'Apple\'s decoder shows other pictures than planned where section 2 starts')

    # Scenario: the time allowed for the Apple check grows with the number of pictures. A failure means long clips would time out too early.
    def test_apple_gets_longer_for_a_longer_run(self):
        # Import the limit function and constants.
        from lead_in_checks import apple_limit, APPLE_LIMIT, APPLE_PICTURES
        # At the base picture count the limit is the base limit.
        self.assertEqual(apple_limit(APPLE_PICTURES), APPLE_LIMIT)
        # 400 more pictures add more than 90 seconds.
        self.assertGreater(apple_limit(APPLE_PICTURES + 400), APPLE_LIMIT + 90)

    # Scenario: however many pictures there are, the time allowed never passes the ceiling.
    def test_apple_time_has_a_ceiling(self):
        # Import the function and constants.
        from lead_in_checks import apple_limit, APPLE_CEILING, APPLE_PICTURES
        # A huge run is capped.
        self.assertEqual(apple_limit(APPLE_PICTURES + 1_000_000), APPLE_CEILING)

    # Scenario: a fake Apple checker sleeps 30 s and the limit is 1 s. The join is made again from the keyframes. A failure means a stalled checker hangs or ends the join.
    def test_apple_stalling_joins_again(self):
        # The fake checker's path.
        stalled = self.folder / 'stalled-apple'
        # A shell script that only sleeps.
        stalled.write_text('#!/bin/sh\nexec /bin/sleep 30\n')
        # Make it executable.
        stalled.chmod(0o755)
        # Join with the limit set to 1 s.
        text = self.retried('retry-stalled.mp4', [patch.object(worker.lead_in_checks, 'APPLE_LIMIT', 1)],
                            helper=stalled)
        # Check the notice.
        self.check_keyframe_start_instead(text, 'Apple\'s decoder did not finish within 1 seconds')

    # Scenario: the Apple helper does not exist. The check is skipped and the log says so. A failure means the skip is silent.
    def test_without_the_apple_helper_the_log_says_it_was_skipped(self):
        # One clip.
        clips = self.clips('skipped', count=1)
        # Join with a missing helper.
        _, _, text = self.join(clips, 'skipped.mp4', [{'start': str(self.hidden_start(media.HEVC))}],
                               helper=self.folder / 'no-such-helper')
        # The log says the check was skipped.
        self.assertIn('The check with Apple\'s decoder was skipped', text)

    # Scenario: planning one clip's exact start fails. That clip starts at its keyframe and the join continues without a second attempt. A failure means a repeat join, or a missing notice.
    def test_a_lead_in_cut_that_fails_starts_that_clip_at_the_keyframe(self):
        # Three clips.
        clips = self.clips('retry')
        # First whole, others with a lead-in.
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        # Fail the first plan_exact_start call.
        _, _, text = self.join(clips, 'retry-cut.mp4', trims,
                               patches=[self.once(worker, 'plan_exact_start', ValueError('injected cut'))])
        # The other clip still starts exactly at frame 36.
        self.assertEqual(text.count('retry-2.mp4: starting exactly at frame 36'), 1)
        # The failed clip's notice appears twice.
        self.assertEqual(text.count('Clip 2 (retry-1.mp4): the exact start was checked and FAILED (injected cut)'), 2)
        # The whole join was not repeated.
        self.assertNotIn('Joining again', text)

    # Scenario: the output check always fails, so the retry fails too. Nothing is published and there is one retry. A failure means the file is saved, or there are more retries.
    def test_a_second_failure_publishes_nothing(self):
        # Three clips.
        clips = self.clips('retry')
        # First whole, others with a lead-in.
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        # Join with the check always failing.
        _, _, text = self.join(clips, 'twice.mp4', trims, fails=True,
                               patches=[patch.object(worker, 'verify_join_output', side_effect=ValueError('always'))])
        # Exactly one retry.
        self.assertEqual(text.count('Joining again'), 1)

    # Scenario: the user stops the job in the seam check. The stop passes through with no retry and nothing saved. A failure means a stop is treated as a failure.
    def test_stop_during_the_checks_is_not_retried(self):
        # Three clips.
        clips = self.clips('retry')
        # First whole, others with a lead-in.
        trims = [{}] + [{'start': str(self.hidden_start(media.HEVC)), 'end': '3'}] * 2
        # The job.
        job = {'sources': list(map(str, clips)), 'destination': str(self.folder / 'stopped.mp4'), 'trims': trims}
        # Stubs, a seam check that raises Cancelled, and an expected Cancelled.
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed, \
                patch.object(worker.lead_in_checks, 'check_seams', side_effect=worker.job_control.Cancelled()), \
                self.assertRaises(worker.job_control.Cancelled):
            # Run the job.
            worker.run_join_job(job)
        # No retry.
        self.assertNotIn('Joining again', printed.getvalue())
        # Nothing saved.
        self.assertFalse((self.folder / 'stopped.mp4').exists())
        # No scratch folders remain.
        self.assertEqual(list(self.folder.glob('.meedya-join-*')), [])

    # Scenario: lead_in_obstacle names what prevents a lead-in (silent sound, conversion, ALAC, PCM in later sections), and join_start_choices uses it. A failure means a lead-in is tried where it cannot work, or the reason is lost.
    def test_what_stops_a_lead_in_is_said(self):
        # A video stream and an AAC audio stream.
        movie = {'streams': [{'codec_type': 'video'}, {'codec_type': 'audio', 'codec_name': 'aac'}]}
        # A pairing row where the second clip has no track (so it would need silence).
        rows = [{'type': 'audio', 'cells': [1, None]}]
        # The first section has no obstacle.
        self.assertIsNone(worker.lead_in_obstacle(movie, 0, rows, False))
        # The second clip would need a silent track.
        self.assertIn('silent sound track', worker.lead_in_obstacle(movie, 1, rows, False))
        # A join that converts sound blocks it.
        self.assertIn('converts sound', worker.lead_in_obstacle(movie, 0, None, True))
        # Change the sound to ALAC.
        movie['streams'][1]['codec_name'] = 'alac'
        # ALAC blocks it.
        self.assertIn('ALAC sound cannot be lined up', worker.lead_in_obstacle(movie, 0, None, False))
        # PCM sound can be placed around hidden pictures in a first section only (#152).
        # Change the sound to PCM.
        movie['streams'][1]['codec_name'] = 'pcm_s16le'
        # PCM is fine in the first section...
        self.assertIsNone(worker.lead_in_obstacle(movie, 0, None, False))
        # ...but not after it.
        self.assertIn('in a section after the first', worker.lead_in_obstacle(movie, 1, None, False))
        # Two PCM clips in MOV.
        pcm = self.clips('pcm-two', count=2, codec='pcm', container='.mov')
        # A lead-in start time.
        start = self.hidden_start(media.HEVC)
        # Ask for the start choices.
        choices = worker.join_start_choices(pcm, [worker.join_probe(clip) for clip in pcm],
                                            [(Fraction(str(start)), None)] * 2, '.mov', False)
        # First clip lead-in, second clip keyframe.
        self.assertEqual([choice['method'] for choice in choices], ['lead-in', 'keyframe'])
        # One ALAC clip.
        clips = self.clips('alac', count=1, codec='alac')
        # Ask for its start choice.
        choice = worker.join_start_choices(clips, [worker.join_probe(clips[0])],
                                           [(self.at(media.HEVC), None)], '.mp4', False)[0]
        # It falls back to the keyframe with notice L.
        self.assertEqual((choice['method'], choice['notice']), ('keyframe', 'L'))


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main() finds and runs every test class above.
    unittest.main()
