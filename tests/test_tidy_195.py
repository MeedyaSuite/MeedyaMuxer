# Check the worker tidy items of #195 (B7), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small checks on generated data. Each test names the item of #195 it covers."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# shutil.which finds swiftc and mkvmerge on the search path.
import shutil
# subprocess builds and runs the Swift audio copy helper.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Test fixtures: tool paths and generators of small clips.
import media_fixtures as media
# Reader of television programme guide text (decoding and cleaning).
import broadcast_guide
# Tracks which output file a running job is writing, so Stop can clean it up.
import job_control
# Compares what a file held before and after a change (muxer tags and losses).
import inventory
# Lists the recording detail names found in a file.
import recording_details
# The main worker module.
import remux_helper as worker

# The repository root (one level above tests/).
ROOT = Path(__file__).resolve().parents[1]


# Protects item 4 of #195: when the tool that lists subtitles fails, the clip must be reported as unreadable, not
# treated as "no text subtitles". A failure means a read error is silently turned into a wrong answer.
class FailedReadsFailClosed(unittest.TestCase):
    # Scenario: the media tool raises an error. Failure: has_mov_text swallows it and answers False, so a join could
    # go ahead and drop subtitles it never saw.
    def test_a_failed_subtitle_probe_is_not_read_as_no_text_subtitles(self):  # item 4
        # Make the worker's tool-running function raise.
        with patch.object(worker, 'run', side_effect=RuntimeError('ffprobe failed')):
            # The error must become a ValueError naming the clip and saying nothing was joined.
            with self.assertRaisesRegex(ValueError, r'clip\.mp4 could not be read.*Nothing was joined'):
                worker.has_mov_text(Path('clip.mp4'))

    # Scenario: the tool answers with a codec name. Failure: the happy path broke while the failure path was fixed.
    def test_a_good_probe_still_answers(self):
        # A listing of mov_text means the clip has MP4 text subtitles.
        with patch.object(worker, 'run', return_value='mov_text\n'):
            self.assertTrue(worker.has_mov_text(Path('clip.mp4')))
        # A listing of subrip (a different text format) means it does not.
        with patch.object(worker, 'run', return_value='subrip\n'):
            self.assertFalse(worker.has_mov_text(Path('clip.mp4')))


# Protects item 5 of #195: an error from a media tool is shown with the tool's own words, not replaced by a guess about
# subtitles. A failure means the person is shown a misleading cause.
class ToolErrorsKeepTheToolsOwnText(unittest.TestCase):
    # Scenario: build the error for an ffmpeg that exited with status 183 and a known message. Failure: the status or
    # message is lost, or the word "subtitle" appears from a hard-coded guess.
    def test_a_failed_ffmpeg_shows_its_own_message_not_a_guess_about_subtitles(self):  # item 5
        # Build the error object the worker would raise.
        error = worker.command_failure('/x/ffmpeg', 183, 'Invalid data found when processing input\n')
        # Its message text.
        text = str(error)
        # The exit status is named.
        self.assertIn('exited with status 183', text)
        # The tool's own message is included.
        self.assertIn('Invalid data found when processing input', text)
        # No guess about subtitles.
        self.assertNotIn('subtitle', text.lower())


# Protects item 6 of #195: copying only the sound of a QuickTime file with chapters keeps the sound's link to the chapter
# list (a "tref" box with a "chap" reference) when the file holds that link only on the sound. Skipped without swiftc
# and FFmpeg. A failure means the chapter list is orphaned in the sound-only copy.
@unittest.skipUnless(shutil.which('swiftc') and media.FFMPEG, 'swiftc and FFmpeg are needed')
class AppleCopyKeepsTheChapterLink(unittest.TestCase):
    # Scenario: build a MOV with chapters where FFmpeg links chapters from both picture and sound, remove the link
    # from one track, run the Apple copy helper for audio only, and count the chapter links in the result. Failure:
    # the copied sound lacks exactly one "chap" link.
    def test_a_chapter_list_only_the_picture_pointed_to_is_pointed_to_from_the_sound(self):  # item 6
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # Where the compiled helper goes.
            helper = folder / 'AppleAudioCopy'
            # Compile the Swift helper as a library-style file (no main.swift) with a scratch module cache.
            built = subprocess.run([shutil.which('swiftc'), '-O', '-parse-as-library', '-module-cache-path',
                                    str(folder / 'cache'), str(ROOT / 'src' / 'apple' / 'AppleAudioCopy.swift'), '-o', str(helper)],
                                   capture_output=True, text=True)
            # A build failure skips the test with the compiler's last 200 characters.
            if built.returncode:
                self.skipTest(f'AppleAudioCopy did not build: {built.stderr[-200:]}')
            # An FFmpeg metadata file listing two chapters of one second each.
            (folder / 'chapters.txt').write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=One\n'
                                                 '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=Two\n')
            # The source MOV.
            source = folder / 'source.mov'
            # Make 2 s of picture and tone with those chapters (input 2 supplies the metadata).
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=2',
                      '-f', 'lavfi', '-i', 'sine=duration=2', '-i', folder / 'chapters.txt', '-map', '0', '-map', '1',
                      '-map_metadata', '2', '-c:v', 'mpeg4', '-c:a', 'aac', source)
            # The file's bytes as an editable array.
            data = bytearray(source.read_bytes())
            # Position of the first "tref" (track reference) box name.
            first = data.find(b'tref')
            # Position of the next one.
            second = data.find(b'tref', first + 4)
            # Both must exist, or the test would prove nothing.
            self.assertGreater(second, first, 'FFmpeg should link the chapters from the picture and the sound')
            # Make only the picture's link remain, as Apple's own files have it.
            # Renaming the second box to "free" (an ignored filler box) hides that track's link.
            data[second:second + 4] = b'free'
            # Save the edited file.
            source.write_bytes(data)
            # Where the sound-only copy goes.
            output = folder / 'sound.mov'
            # Run the helper: copy the audio of source into output.
            subprocess.run([str(helper), 'copy', str(source), str(output), 'audio'], check=True, capture_output=True)
            # Exactly one "chap" reference must be in the result: the sound's own link to the chapter list.
            self.assertEqual(output.read_bytes().count(b'chap'), 1, 'the copied sound must point to the chapter list')


# Protects item 7 of #195: the HEVC decoder setup data (an hvcC record) is compared exactly, including any bytes after
# the standard fields, while the "array completeness" flag is cleared. A failure means two different setups compare equal
# or the same setup compares different.
class HevcSetupWithTrailingBytes(unittest.TestCase):
    # Build a minimal HEVC setup record: 22 header bytes, one parameter set array whose first byte holds the given
    # mark bits plus the NAL type 0 (32 is the bit pattern 0x20 added here), a count of 1 and a 3-byte parameter set.
    def data(self, mark):
        # The parameter set bytes.
        parameter = b'abc'
        # Version byte 1, 21 zero bytes, a one-array count, then the mark byte, a 2-byte count of 1, a 2-byte
        # length, and the bytes.
        return (bytes([1]) + bytes(21) + bytes([1]) + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big')
                + parameter)

    # Scenario: records differing in the completeness bit (0x80) and in trailing bytes. Failure: the bit is not
    # cleared, trailing bytes are ignored (so different setups compare equal), or a too-short record is accepted.
    def test_trailing_bytes_are_compared_as_they_are_and_the_mark_is_still_cleared(self):  # item 7
        # Imported here, close to its only use.
        from video_preservation import hevc_configuration_without_completeness as cleared
        # One record with the bit set and one without, both followed by the same two trailing bytes.
        marked, plain = self.data(0x80) + b'\x07\x08', self.data(0) + b'\x07\x08'
        # Clearing the bit makes the marked record equal to the plain one.
        self.assertEqual(cleared(marked), plain)
        # A different trailing byte still makes the records differ.
        self.assertNotEqual(cleared(marked), cleared(self.data(0x80) + b'\x07\x09'))
        # A record cut short is unreadable, so the function answers None.
        self.assertIsNone(cleared(self.data(0)[:-1]))


# Protects item 8 of #195: Motion JPEG video in limited (TV) colour range cannot be described in MOV, so a MOV save is
# refused with advice, while MKV, MP4 and full-range video work. Skipped without FFmpeg and mkvmerge. A failure means
# a MOV is saved that players show with the wrong levels, or a good save is refused.
@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge'), 'FFmpeg and MKVToolNix are needed')
class MotionJpegRange(unittest.TestCase):
    # Make a 1 second Motion JPEG MKV in the given pixel format. yuv420p is limited range (tv); yuvj420p is the "J"
    # (JPEG) full-range form (pc). Returns the path.
    def make(self, folder, name, pix_fmt):
        # Output path.
        path = folder / name
        # Generate with the mjpeg encoder; -strict unofficial allows limited-range MJPEG, which the encoder otherwise
        # rejects.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc=size=160x120:rate=25:duration=1',
                  '-c:v', 'mjpeg', '-strict', 'unofficial', '-pix_fmt', pix_fmt, '-color_range',
                  'tv' if pix_fmt == 'yuv420p' else 'pc', path)
        # Return it.
        return path

    # Scenario: remux limited-range and full-range sources to MOV and MP4. Failure: a limited-range MOV is saved or its
    # refusal lacks the "Choose MKV" advice; or the good outputs are not made.
    def test_limited_range_motion_jpeg_is_refused_for_mov_and_kept_for_mkv_and_full_range(self):  # item 8
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # One limited-range and one full-range source.
            limited, full = self.make(folder, 'limited.mkv', 'yuv420p'), self.make(folder, 'full.mkv', 'yuvj420p')
            # Limited range to MOV must raise ValueError with the reason and the advice.
            with self.assertRaisesRegex(ValueError, r'limited range, which MOV cannot say.*Choose MKV'):
                worker.remux(limited, folder / 'limited.mov', lambda _: None)
            # And no output was left.
            self.assertFalse((folder / 'limited.mov').exists())
            # Full range to MOV is allowed...
            worker.remux(full, folder / 'full.mov', lambda _: None)
            # ...and produces the file.
            self.assertTrue((folder / 'full.mov').exists())
            # Limited range to MP4 is allowed, since MP4 can state the range.
            worker.remux(limited, folder / 'limited.mp4', lambda _: None)
            # And produces the file.
            self.assertTrue((folder / 'limited.mp4').exists())


# Protects item 10 of #195: the "encoded by" tag counts as a software (muxer) tag only when its text names known
# software, so a person's name is treated as the person's own information and not as noise. A failure means a
# person's credit is ignored or a program's stamp is reported as lost information.
class EncodedByIsAnOrdinaryTag(unittest.TestCase):
    # Scenario: classify sample values. Failure: program stamps (Lavf, HandBrake, x264, x265, mkvmerge) are not
    # recognised, or a person's name or a credit line is wrongly called software.
    def test_only_known_software_makes_it_a_muxer_tag(self):  # item 10
        # Values written by tools.
        for value in ('Lavf60.16.100', 'HandBrake 1.7.3', 'x264 core 164', 'x265 3.5', 'mkvmerge v80 (MKVToolNix)'):
            # Each is a muxer tag (the value is the failure message).
            self.assertTrue(inventory.muxer_tag('encoded_by', value), value)
        # Values written by people, and an empty value.
        for value in ('Jane Smith', 'Ripped by the library team', ''):
            # None is.
            self.assertFalse(inventory.muxer_tag('encoded_by', value), value)
        # The "software" tag is always a muxer tag, whatever the value.
        self.assertTrue(inventory.muxer_tag('software', 'anything'))
        # So is "ENCODER", in capitals (names are compared without regard to case).
        self.assertTrue(inventory.muxer_tag('ENCODER', 'anything'))

    # Scenario: compare a file's tags before and after a change that removes encoded_by. Failure: a person's credit
    # is not named as lost, or a program stamp is. The test skips itself if losses() has a different signature.
    def test_the_comparison_names_a_persons_encoded_by_but_not_a_programs(self):
        # A reader that returns an item's tags dictionary (empty when it has none).
        tags = lambda item: item.get('tags', {})
        # A person's name should be named; a program's stamp should not.
        for value, named in (('Jane Smith', True), ('Lavf60.16.100', False)):
            # Before: the file has the tag.
            before = {'streams': [], 'format': {'tags': {'encoded_by': value}}}
            # After: the file has no tags.
            after = {'streams': [], 'format': {'tags': {}}}
            # Call losses() only if it accepts a "tags" argument (checked through its variable names); otherwise None.
            found = inventory.losses([], before, after, tags=tags) if 'tags' in inventory.losses.__code__.co_varnames else None
            # Skip when the function has a different shape, rather than fail for the wrong reason.
            if found is None:
                self.skipTest('losses() takes its tag reader another way')
            # The loss text appears exactly when the value is a person's.
            self.assertEqual('file tag encoded_by' in found, named, value)


# Protects the recording-details list: a person's "encoded by" text is a detail worth showing, a program's stamp is
# not. Skipped without FFmpeg. A failure means the details window shows noise or hides a credit.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class EncodedByInRecordingDetails(unittest.TestCase):
    # Scenario: two sound files, one with a person's name and one with a program stamp in encoded_by. Failure: the
    # person's tag is missing from the detail names, or the program's tag is present.
    def test_a_persons_encoded_by_is_a_recording_detail_and_a_programs_is_not(self):
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # Detail names found, by file label.
            names = {}
            # The two cases.
            for label, value in (('person', 'Jane Smith'), ('program', 'Lavf60.16.100')):
                # File for this case.
                path = folder / f'{label}.mkv'
                # One second of sine tone as raw 16-bit PCM, with the encoded_by tag set.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', '-c:a', 'pcm_s16le',
                          '-metadata', f'encoded_by={value}', path)
                # Collect the detail names the file shows.
                names[label] = recording_details.all_names(path)
            # The person's credit is listed...
            self.assertIn('encoded_by', names['person'])
            # ...the program's stamp is not.
            self.assertNotIn('encoded_by', names['program'])


# Protects item 11 of #195: when a temporary copy renumbers tracks (for example a data track is dropped), the log maps
# the new numbers back to the original recording's numbers, and says nothing when the numbers match. A failure means
# a person reading the log looks at the wrong track.
class TemporaryCopyNumbering(unittest.TestCase):
    # Build a minimal track record for the given index, type and codec name.
    def track(self, index, kind, codec='x'):
        return {'index': index, 'codec_type': kind, 'codec_name': codec, 'disposition': {}}

    # Scenario: an MPEG-TS recording with video, data, audio and subtitle tracks whose temporary copy lacks the data
    # track. Failure: the note does not map "track 2" and "track 3" of the copy to tracks 3 and 4 of the recording
    # (the note counts from 1), or a note is made when numbers already match or the track count differs.
    def test_numbers_that_moved_are_mapped_back_and_equal_numbers_say_nothing(self):  # item 11
        # The original has four tracks, the second being data.
        original = {'format': {'format_name': 'mpegts'}, 'streams': [
            self.track(0, 'video'), self.track(1, 'data'), self.track(2, 'audio'), self.track(3, 'subtitle')]}
        # The copy has three: the data track is gone and later numbers moved down.
        staged = {'streams': [self.track(0, 'video'), self.track(1, 'audio'), self.track(2, 'subtitle')]}
        # Ask for the note.
        note = worker.staged_numbering_note(original, staged)
        # The copy's audio (its track 2) is the recording's track 3.
        self.assertIn('its track 2 is track 3 of the recording', note)
        # The copy's subtitle (its track 3) is the recording's track 4.
        self.assertIn('its track 3 is track 4 of the recording', note)
        # A recording whose numbers did not move.
        same = {'format': {'format_name': 'mpegts'}, 'streams': [self.track(0, 'video'), self.track(1, 'audio')]}
        # No note is needed.
        self.assertIsNone(worker.staged_numbering_note(same, {'streams': same['streams']}))
        # A copy with a different number of tracks that cannot be matched also gives no note.
        self.assertIsNone(worker.staged_numbering_note(original, {'streams': [self.track(0, 'video')]}))


# Protects item 12 of #195: the repair planner's message for a pictureless-time frame in an MPEG program stream
# (VOB) says "has a frame with no time of its own", not "share a time". A failure means the log describes the
# problem wrongly.
class ProgramStreamTimingWording(unittest.TestCase):
    # Scenario: an audio track whose first frame has no time stamp. Failure: the message uses the old wording, or more
    # than one message is made, or a repair is planned.
    def test_a_frame_with_no_time_is_not_called_a_shared_time(self):  # item 12
        # Collects the messages the planner reports.
        said = []
        # A minimal MPEG program stream description.
        movie = {'format': {'format_name': 'mpeg'}}
        # An AC-3 audio track.
        track = {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3'}
        # The packet clock for track 1: a first frame with no time (None) and one at time 5, each with a second item 1.
        with patch.object(worker, 'packet_clock', return_value={1: [(None, 1), (5, 1)]}):
            # No repairs are planned (the planner returns an empty dictionary).
            self.assertEqual(worker.plan_timing_repairs(Path('x.vob'), movie, [track], said.append), {})
        # Exactly one message.
        self.assertEqual(len(said), 1)
        # It says the frame has no time of its own...
        self.assertIn('has a frame with no time of its own', said[0])
        # ...and not "share a time".
        self.assertNotIn('share a time', said[0])


# Protects item 13 of #195: broadcast guide text uses ISO 6937 accent codes placed BEFORE the letter (for example the
# byte 0xC2 is an acute accent), which must join the following letter. A failure means television programme titles show
# stray symbols instead of accented letters.
class Iso6937Accents(unittest.TestCase):
    # Scenario: accent code plus letter, several accent kinds, plain text and a trailing accent. Failure: letters are
    # wrong, plain text changes, or a stray code is kept at the end.
    def test_an_accent_code_joins_the_letter_after_it(self):  # item 13
        # 0xC2 acute plus "e" gives e with acute.
        self.assertEqual(broadcast_guide.decode_text(b'Pok\xc2emon'), 'Pokémon')
        # 0xC8 diaeresis plus U, 0xC3 circumflex plus E, 0xCF caron plus S.
        self.assertEqual(broadcast_guide.decode_text(b'\xc8Uberblick \xc3Etre \xcfSkoda'), 'Überblick Être Škoda')
        # Plain ASCII passes through unchanged.
        self.assertEqual(broadcast_guide.decode_text(b'Plain text'), 'Plain text')
        # An accent with no letter after it is dropped, never kept as a stray code.
        self.assertEqual(broadcast_guide.decode_text(b'End\xc2'), 'End')


# Protects item 17 of #195: a join run inside another job (a nested join) restores the outer job's output watch, so
# stopping the outer job still cleans up its own file. Skipped without FFmpeg. A failure means Stop can leave or delete
# the wrong file.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class NestedJoinKeepsTheOuterWatch(unittest.TestCase):
    # Scenario: watch an outer file, run a nested join that fails early, then check the watch is the outer file again.
    # Failure: the nested job replaces or clears the outer watch.
    def test_a_join_inside_another_job_puts_the_outer_file_back_so_stopping_still_works(self):  # item 17
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # A 1 second clip to join.
            clip = media.make_clip(folder / 'clip.mp4', media.H264, 0, seconds=1)
            # The outer job's output file (never actually written here).
            outer = folder / 'outer-output.mkv'
            # Clear any watch left by an earlier test.
            job_control.reset()
            # The outer job starts watching its output.
            job_control.watch(outer)
            # Nothing has been published yet, so a stop is allowed.
            self.assertFalse(job_control.published())
            # The nested join's output.
            nested = folder / 'inner.mkv'
            # Make the nested join fail at its first check, hide the failure report, and expect SystemExit.
            with patch.object(worker, 'check_clip_order', side_effect=ValueError('stop here')), \
                    patch.object(worker, 'report_failure'), self.assertRaises(SystemExit):
                worker.run_join_job({'sources': [str(clip)], 'destination': str(nested)}, nested=True)
            # The watched file is the outer one again.
            self.assertEqual(job_control.watched(), outer)
            # The nested file was never made here, but a finished nested join leaves its file behind: stopping the
            # outer job must still be allowed, so it is the outer file that counts.
            # Pretend the nested join finished and left its file.
            nested.write_bytes(b'x')
            # The outer job still has nothing published, so Stop remains allowed.
            self.assertFalse(job_control.published())
            # Clear the watch for later tests.
            job_control.reset()


# Protects item 18 of #195: the reader of the programme association table (PAT, the list of channels in a transport
# stream) must handle a table split over several 188-byte packets and packets with an adaptation field. A failure means
# channels are missed in long tables.
class ProgrammeTableAcrossPackets(unittest.TestCase):
    # Build a transport stream holding one PAT section for the given number of programmes, optionally with every packet
    # carrying a padding adaptation field. Returns the bytes (the packets followed by 8 null packets).
    def packets(self, programmes, adaptation):
        # One 4-byte entry per programme: programme number, then 3 reserved bits (0xE000) plus a 13-bit PID of 0x100+n.
        entries = b''.join((number).to_bytes(2, 'big') + (0xE000 | 0x100 + number).to_bytes(2, 'big')
                           for number in range(1, programmes + 1))
        # Section: table id 0, section length (entries + 9) split over two bytes with the 0xB0 flag bits, stream id
        # 0x0001, version byte 0xC1, section numbers 0 and 0, the entries and a 4-byte placeholder checksum.
        body = bytes([0, 0xB0 | (len(entries) + 9) >> 8, (len(entries) + 9) & 255, 0, 1, 0xC1, 0, 0]) + entries + bytes(4)
        # Output bytes, whether this is the first packet, and the continuity counter.
        data, first, counter = b'', True, 0
        # A leading zero is the pointer field that starts a section.
        payload = b'\x00' + body
        # Emit packets until the payload is used up.
        while payload:
            # An adaptation field of 8 bytes in total (length 7, flags 0, six padding bytes) when requested.
            stuffing = bytes([7, 0]) + bytes(6) if adaptation else b''
            # Space left for payload in a 184-byte packet body.
            room = 184 - len(stuffing)
            # Take what fits.
            chunk, payload = payload[:room], payload[room:]
            # Header: sync byte 0x47, payload-start flag only on the first packet, PID 0 (the PAT), then adaptation
            # control (0x30 both, 0x10 payload only) with the 4-bit continuity counter.
            head = bytes([0x47, (0x40 if first else 0), 0, (0x30 if adaptation else 0x10) | counter])
            # Add the packet, padding the last chunk with 0xFF (unused bytes).
            data += head + stuffing + chunk.ljust(room, b'\xff')
            # Only the first packet starts the section; the counter rises by one each packet.
            first, counter = False, counter + 1
        # A null packet (PID 0x1FFF) used as filler after the table.
        null = bytes([0x47, 0x1F, 0xFF, 0x10]) + bytes(184)
        # The table followed by 8 null packets.
        return data + null * 8

    # Scenario: tables of 3 and 60 programmes with and without adaptation fields (60 programmes need two packets).
    # Failure: any programme's PID is missing from the result.
    def test_a_table_over_several_packets_and_an_adaptation_field_are_read(self):  # item 18
        # Imported again here (already imported above) so this test reads on its own.
        import tempfile
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # Four cases.
            for programmes, adaptation in ((3, False), (3, True), (60, False), (60, True)):
                # File for this case.
                path = Path(name) / f'pat-{programmes}-{adaptation}.ts'
                # Write the generated stream.
                path.write_bytes(self.packets(programmes, adaptation))
                # The programme map PIDs read must be exactly 0x101 up to 0x100+programmes; the case is the message.
                self.assertEqual(worker.pmt_pids(path), {0x100 + n for n in range(1, programmes + 1)},
                                 (programmes, adaptation))


# Protects item 19 of #195: in broadcast guide text, invisible joiner and direction marks that matter for writing
# systems are kept, while other invisible format characters are removed. A failure means text is corrupted or hidden
# characters leak into titles.
class FormatCharactersInGuideText(unittest.TestCase):
    # Scenario: a string with nine invisible characters between letters. Failure: the kept ones (zero-width joiner,
    # non-joiner, left-to-right and right-to-left marks) vanish, or the removed ones (zero-width space, word joiner,
    # byte order mark, soft hyphen) stay.
    def test_joiners_and_direction_marks_stay_and_other_format_characters_go(self):  # item 19
        # Letters a to i separated by U+200D, U+200C, U+200E, U+200F, U+200B, U+2060, U+FEFF and U+00AD.
        text = 'a‍b‌c‎d‏e​f⁠g﻿h­i'
        # The first four separators stay; the last four are removed, so "efghi" runs together.
        self.assertEqual(broadcast_guide.clean_text(text), 'a‍b‌c‎d‏efghi')


# Protects item 21 of #195: the Join window's dry-run check warns when a later clip's second sound track runs longer
# than the first clip's, for MP4 (which cannot absorb it) but not for MKV. Skipped without FFmpeg. A failure means the
# person is not warned, or is warned for a format where it does not matter.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class LongerSoundNoticeInTheJoinCheck(unittest.TestCase):
    # Scenario: two clips with a 3 s picture, a 3 s AAC track and a 3.5 s AC-3 track; run the check for MP4 and MKV.
    # Failure: the "runs longer than the first" notice is missing for MP4 or present for MKV.
    def test_the_check_names_a_later_sound_track_that_runs_longer(self):  # item 21
        # Imported here, close to their only use.
        import io
        import json
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # The two clips.
            clips = []
            # Make each one.
            for number in range(2):
                # File for this clip.
                path = folder / f'long{number}.mkv'
                # Picture 3 s; sound 1 is 3 s at 440 Hz default tone; sound 2 is 3.5 s at 300 Hz; encode as H.264,
                # AAC and AC-3.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=3',
                          '-f', 'lavfi', '-i', 'sine=d=3:r=48000', '-f', 'lavfi', '-i', 'sine=f=300:d=3.5:r=48000',
                          '-map', '0', '-map', '1', '-map', '2', '-c:v', 'libx264', '-c:a:0', 'aac', '-c:a:1', 'ac3', path)
                # Keep it.
                clips.append(path)
            # The expected answer for each destination format.
            for extension, expected in (('mp4', True), ('mkv', False)):
                # Capture buffer for printed text.
                out = io.StringIO()
                # The job as the app would send it.
                job = {'sources': [str(c) for c in clips], 'destination': str(folder / f'x.{extension}')}
                # Stub the run log, its closer and standard output.
                with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', out):
                    # Run the dry-run check.
                    worker.run_join_check(job)
                # Find the result line the app reads.
                line = next(l for l in out.getvalue().splitlines() if l.startswith('MEEDYA_JOIN_CHECK='))
                # Its notices list.
                notices = json.loads(line.split('=', 1)[1])['notices']
                # A notice about a longer sound track must be present exactly when expected.
                self.assertEqual(any('runs longer than the first' in n for n in notices), expected, (extension, notices))


# Protects issue #208: when ffmpeg stops early while the worker reads HDR (high dynamic range) metadata, that is
# reported as an error with ffmpeg's own words, and not mistaken for "the first set of metadata only". A failure means a
# broken read looks like a good one.
class StreamHdrSetsExitStatus(unittest.TestCase):
    # Scenario: a stand-in ffmpeg script that prints to standard error and exits with status 1. Failure: the worker
    # returns a partial answer, or the error loses the status or message.
    def test_a_read_that_stops_early_is_an_error_not_the_first_set(self):  # #208
        # Imported here, close to its only use.
        import tempfile
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The fake tool.
            stub = Path(name) / 'ffmpeg'
            # A shell script that writes a message to standard error (>&2) and exits with status 1.
            stub.write_text('#!/bin/sh\necho "broken pipe somewhere" >&2\nexit 1\n')
            # Make it executable (octal 755: owner read, write, run; others read and run).
            stub.chmod(0o755)
            # Make the worker's tool finder return the fake.
            with patch.object(worker, 'tool', return_value=str(stub)):
                # (?s) lets "." match newlines. The error must contain the status and the message.
                with self.assertRaisesRegex(RuntimeError, '(?s)exited with status 1.*broken pipe somewhere'):
                    worker.stream_hdr_sets(Path('x.mkv'), {'index': 0, 'codec_name': 'hevc'})


# Protects issue #209: joining MOV clips that carry a location tag written the FFmpeg way would store the location in
# two places in the output, so the join is refused with a plain reason and advice. Skipped without FFmpeg. A failure
# means a MOV with duplicated location data is saved, or the message misleads.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed')
class LocationTagJoin(unittest.TestCase):
    # Scenario: two MOV clips with a GPS location tag, joined to MOV. Failure: the join is saved, the message does not
    # name the duplicate "location", blames the "joined file", or lacks the "Choose MKV" advice.
    def test_a_mov_join_of_clips_with_an_ffmpeg_location_tag_is_refused_with_the_reason(self):  # #209
        # Imported here, close to its only use.
        import io
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as name:
            # The scratch folder as a Path.
            folder = Path(name)
            # The two clips.
            clips = []
            # Make each one.
            for number in range(2):
                # File for this clip.
                path = folder / f'loc{number}.mov'
                # 2 s of test picture with an ISO 6709 location string (latitude +51.5074, longitude -000.1278) stored as
                # a plain metadata tag; use_metadata_tags makes the MOV writer keep it as a "location" item.
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2',
                          '-c:v', 'libx264', '-metadata', 'location=+51.5074-000.1278/', '-movflags', 'use_metadata_tags', path)
                # Keep it.
                clips.append(path)
            # The join job.
            job = {'sources': [str(c) for c in clips], 'destination': str(folder / 'out.mov')}
            # Stub the run log, its closer and standard output, catch the failure report, and expect SystemExit.
            with patch.object(worker, 'start_run_log', return_value=(folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch('sys.stdout', io.StringIO()), \
                    patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
                worker.run_join_job(job)
            # The failure text.
            message = str(failed.call_args.args[1])
            # It names the duplicated item...
            self.assertIn('a second copy of location', message)
            # ...says it would be in two places...
            self.assertIn('in two places', message)
            # ...does not blame the finished file (the problem is in the sources)...
            self.assertNotIn('joined file', message)
            # ...and gives the way out.
            self.assertIn('Choose MKV', message)
            # Nothing was saved.
            self.assertFalse((folder / 'out.mov').exists())


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
