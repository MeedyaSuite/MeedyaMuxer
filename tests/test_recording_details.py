# Exercise keeping a recording's device, place and date details.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: tests for src/engine/recording_details.py, the module that finds the "recording details" in a QuickTime/MP4
# file (camera and lens model, creation date, a camera maker's own entries, channel names of a broadcast) and puts
# back the ones a remux dropped. The files are built by hand, byte by byte, from tiny hand-made boxes, so no media
# tools are needed and the results are exact.

"""Regression tests for recording details. No media tools needed."""
# Path gives object-style file paths.
from pathlib import Path
# struct packs numbers into the big-endian bytes MP4 boxes use.
import struct
# sys is used to extend the import path.
import sys
# tempfile gives throw-away folders for the hand-made files.
import tempfile
# unittest is the standard test framework.
import unittest
# patch temporarily replaces functions that would otherwise run ffprobe.
from unittest.mock import patch

# Put src/ first so the repository's modules import without installing them.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# library_metadata supplies box building and parsing helpers for MP4/MOV atoms.
import library_metadata as library
# The module under test.
import recording_details as details

# Short name for the helper that builds one MP4 box: 4-byte length, 4-byte type, payload (ISO 14496-12).
box = library.box


# Builds the bytes of a minimal QuickTime file with one video track. created is the creation time stored in the
# movie, track and media headers (seconds since 1904, 0 means "none"); chunk is unused here (kept for the call
# shape). extra goes inside the moov box and track_extra inside the trak box. With index_first the moov box comes
# BEFORE the media data (a "fast start" layout), otherwise after it. The single chunk of media data is b'DATA', and
# the chunk offset table is made to point at it, so tests can check offsets stay right after a rewrite.
def movie(created, chunk, extra=b'', track_extra=b'', index_first=False):
    """A minimal file with one video track whose single chunk holds b'DATA'."""
    # Creation time and modification time as two big-endian unsigned 32-bit numbers (version 0 header layout).
    times = struct.pack('>II', created, created)
    # mvhd is the movie header: 4 bytes version and flags, the two times, then 88 zero bytes for the rest of the fields.
    header = box(b'mvhd', bytes(4) + times + bytes(88))

    # Builds one track box whose chunk-offset table (stco) points at the given file offset of the media data.
    def trak(offset):
        # stco holds: version and flags (4 bytes), entry count 1, then that one chunk offset.
        table = box(b'stbl', box(b'stco', bytes(4) + struct.pack('>II', 1, offset)))
        # mdhd is the media header (times, then timescale/duration/language, zeroed); hdlr says this is a 'vide' track.
        media = box(b'mdhd', bytes(4) + times + bytes(12)) + box(b'hdlr', bytes(8) + b'vide' + bytes(13))
        # Track = tkhd (track header, 72 zero bytes of fields) + mdia (media: headers, then minf holding the sample table) + any extras.
        return box(b'trak', box(b'tkhd', bytes(4) + times + bytes(72)) + box(b'mdia', media + box(b'minf', table))
                   + track_extra)

    # ftyp declares the file type: brand 'qt  ' (QuickTime) and a zero minor version.
    start = box(b'ftyp', b'qt  ' + bytes(4))
    # Fast-start layout: the index comes first, so the chunk offset must account for the index's own length.
    if index_first:
        # Index length is measured with a placeholder offset 0; the number's size is fixed so the length does not change.
        length = len(box(b'moov', header + trak(0) + extra))
        # Real index: media data starts after ftyp, the index, and the 8-byte mdat header.
        index = box(b'moov', header + trak(len(start) + length + 8) + extra)
        # File = ftyp + moov + mdat.
        return start + index + box(b'mdat', b'DATA')
    # Normal layout: the media data comes right after ftyp.
    data = box(b'mdat', b'DATA')
    # File = ftyp + mdat + moov; the chunk starts after ftyp and the 8-byte mdat header.
    return start + data + box(b'moov', header + trak(len(start) + 8) + extra)


# Builds a QuickTime "keyed" metadata atom (a meta box holding one key name and its text value), the form Apple
# cameras use for entries such as com.apple.quicktime.model. name and value are bytes. Returns the meta box bytes.
def keyed(name, value):
    # keys atom: version/flags, 1 entry, and the entry itself (a box of kind 'mdta' whose payload is the key name).
    keys = box(b'keys', bytes(4) + struct.pack('>I', 1) + box(b'mdta', name))
    # ilst item: its box type is the 1-based key index (here 1); inside, a data atom with type 1 (UTF-8 text), locale 0, then the value.
    entry = box(struct.pack('>I', 1), box(b'data', struct.pack('>II', 1, 0) + value))
    # meta = a handler atom saying the metadata is of the 'mdta' (keyed) kind, then the keys list, then the item list.
    return box(b'meta', box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', entry))


# Class: protects the find-and-restore behaviour of recording_details. If these fail, a remux could silently drop a
# camera's model, lens or creation date, or restore them in a way that corrupts the file's chunk offsets.
class DetailTests(unittest.TestCase):
    # Helper for the two layout tests: source has a model, a lens and creation time 1000; output has the same
    # structure with creation time 5000 and no details. It checks what is reported lost, restores, then checks
    # nothing is lost and the media chunk offset still points at b'DATA'.
    def check(self, index_first):
        # A scratch folder for the two files.
        with tempfile.TemporaryDirectory() as folder:
            # source is the original; output is the remuxed copy that lost details.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # Source: movie-level device model plus track-level camera lens model.
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone'),
                                     keyed(b'com.apple.quicktime.camera.lens_model', b'Lens')))
            # Output: same shape, different creation time, no details, with the layout under test.
            output.write_bytes(movie(5000, 0, index_first=index_first))
            # The three losses are reported by plain name, in sorted order.
            self.assertEqual(details.lost(source, output),
                             ['camera lens', 'device model', 'file creation date'])
            # Put the details back, rewriting the output in place.
            details.restore(source, output)
            # After restoring, nothing should be reported lost.
            self.assertEqual(details.lost(source, output), [])
            # Read the whole rewritten file for the offset check.
            data = output.read_bytes()
            # Open it again as a file object, which the index finder needs.
            with output.open('rb') as file:
                # Third value is the list of child boxes of moov.
                _, _, index = library.mp4_movie_index(file)
            # Find the first track box among moov's children.
            track = dict(library.atoms(dict(index)[b'trak']))
            # Walk trak > mdia > minf > stbl and index the sample table's children by type.
            table = dict(library.atoms(dict(library.atoms(dict(library.atoms(track[b'mdia']))[b'minf']))[b'stbl']))
            # Read the first chunk offset (after 4 bytes version/flags and 4 bytes count).
            offset = struct.unpack_from('>I', table[b'stco'], 8)[0]
            # The offset must still point at the media bytes, proving the rewrite fixed offsets after growing moov.
            self.assertEqual(data[offset:offset + 4], b'DATA')

    # Scenario: output file with the index (moov) after the media data. A failure means restore breaks the common layout.
    def test_restores_details_with_the_index_after_the_media(self):
        # False means the index is written after the media.
        self.check(False)

    # Scenario: output with the index BEFORE the media. Growing the index moves the media, so chunk offsets must be
    # shifted; a failure means the output would play garbage or fail.
    def test_restores_details_with_the_index_before_the_media(self):
        # True means the index comes first.
        self.check(True)

    # Scenario: two audio tracks that differ only by language, and a written copy whose tracks are in the opposite
    # order. Expects match_tracks to pair them by their content (language), giving [1, 0], and to return [None]
    # when the only written track matches nothing. A failure means details could be written onto the wrong track.
    def test_tracks_are_matched_by_content_not_order(self):
        # Builds a (handler, children) pair like the module's own track listing: an audio track with a language code and a sample count.
        def track(language, count):
            # stsd names the sample format (mp4a); stsz holds the sample count.
            table = box(b'stsd', bytes(12) + b'mp4a') + box(b'stsz', bytes(8) + struct.pack('>I', count))
            # mdhd carries the language code at byte 20; hdlr says 'soun' (sound).
            media = box(b'mdhd', bytes(20) + struct.pack('>H', language) + bytes(2)) + box(b'hdlr', bytes(8) + b'soun')
            # Pair of the handler type and the track's child boxes.
            return (b'soun', {b'mdia': media + box(b'minf', box(b'stbl', table))})

        # Two original tracks with Mac language codes 0 (English) and 1 (French), both with 100 samples.
        english, french = track(0, 100), track(1, 100)
        # Packs a three-letter ISO 639-2 code into the 15-bit MP4 language field (5 bits per letter, letter minus 0x60).
        packed = lambda text: sum((ord(c) - 0x60) << shift for c, shift in zip(text, (10, 5, 0)))
        # The written copy has French first, English second.
        copies = [track(packed('fra'), 100), track(packed('eng'), 100)]
        # Language values 0 and 1 are the old Mac language codes for English and French (MAC_LANGUAGES in the module),
        # so the names english and french are right; the copies use the packed ISO codes 'fra' and 'eng' in swapped order.
        self.assertEqual(details.match_tracks([english, french], copies), [1, 0])
        # A single written track in German matches neither original, so the answer is None.
        self.assertEqual(details.match_tracks([english, french], [track(packed('deu'), 100)]), [None])

    # Scenario: a camera maker's own entries (FIRM, LENS) in the user-data box, plus a 'free' padding box. Expects
    # the two real entries to be reported lost and then restored, and the padding ignored. A failure means vendor
    # data (for example firmware version) is dropped silently.
    def test_camera_makers_own_entries_are_kept(self):
        # udta (user data) with three children: two vendor entries and one padding box.
        vendor = box(b'udta', box(b'FIRM', b'1.0') + box(b'LENS', b'42') + box(b'free', b'pad'))
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Original and copy paths.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # Source holds the vendor data.
            source.write_bytes(movie(1000, 0, vendor))
            # Output has the same creation date but no vendor data.
            output.write_bytes(movie(1000, 0))
            # Only the vendor names are lost; 'free' is padding and not a detail.
            self.assertEqual(details.lost(source, output), ['FIRM', 'LENS'])
            # Restore them.
            details.restore(source, output)
            # Nothing is lost afterwards.
            self.assertEqual(details.lost(source, output), [])

    # Scenario: the output has the right key but written in capitals (a muxer changed its case). Expects the entry
    # to count as lost, restore to swap in the original lower-case key, and only one 'keys' atom to remain. A
    # failure means apps that look up the exact key name no longer find the device model.
    def test_keys_rewritten_in_capitals_are_replaced_by_the_originals(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Original and copy paths.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # Source with the correct lower-case key.
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone')))
            # Output with the key in capitals, same value.
            output.write_bytes(movie(1000, 0, keyed(b'COM.APPLE.QUICKTIME.MODEL', b'Phone')))
            # The wrongly-cased key is not accepted as the original.
            self.assertEqual(details.lost(source, output), ['device model'])
            # Restore fixes it.
            details.restore(source, output)
            # Nothing lost now.
            self.assertEqual(details.lost(source, output), [])
            # Read the final bytes.
            data = output.read_bytes()
            # Exactly one keys atom: the capitals version was replaced, not added beside.
            self.assertEqual(data.count(b'keys'), 1)
            # The capitals spelling is gone from the file.
            self.assertNotIn(b'COM.APPLE', data)

    # Scenario: the output holds an unrelated keyed entry (FIRMWARE) that FFmpeg's tag reader would report as a
    # tag (faked with a patch). Expects the original model key to still come back and the stray key to go. A
    # failure means a reported tag can block restoring the real key.
    def test_user_data_read_as_tags_does_not_stop_the_original_keys_returning(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Original and copy paths.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # Source with the model.
            source.write_bytes(movie(1000, 0, keyed(b'com.apple.quicktime.model', b'Phone')))
            # Output with only a different key.
            output.write_bytes(movie(1000, 0, keyed(b'FIRMWARE', b'1.0')))
            # Pretend ffprobe reports firmware=1.0 as a text tag, so no ffprobe is needed.
            with patch.object(details, 'text_tags', return_value={'firmware': {'1.0'}}):
                # Restore under that faked tag report.
                details.restore(source, output)
            # The original key is back.
            self.assertIn(b'com.apple.quicktime.model', output.read_bytes())
            # The stray firmware key was replaced.
            self.assertNotIn(b'FIRMWARE', output.read_bytes())

    # Scenario: a broadcast stream's channel name (faked with a patch) and FFmpeg command lists. Expects the
    # name to be added as -metadata (with -movflags for MP4) before the output path, not for MKV, and no change
    # when there are no tags. A failure means channel names are lost or the command is built wrongly.
    def test_channel_names_are_written_to_the_new_file(self):
        # Pretend the transport stream has the service name One.
        with patch.object(details, 'program_tags', return_value={'service_name': 'One'}):
            # Build the command for an MP4 output.
            command = details.with_program_tags(['ffmpeg', '-f', 'mp4', 'out.mp4'], 'in.ts', '.mp4')
            # The options go before the output file name, which stays last.
            self.assertEqual(command, ['ffmpeg', '-f', 'mp4', '-metadata', 'service_name=One',
                                       '-movflags', '+use_metadata_tags', 'out.mp4'])
            # For MKV the MP4-only -movflags option must not be added.
            self.assertNotIn('-movflags', details.with_program_tags(['ffmpeg', 'out.mkv'], 'in.ts', '.mkv'))
        # With no program tags the command passes through unchanged.
        with patch.object(details, 'program_tags', return_value={}):
            # Comparing to an equal list proves nothing was inserted.
            self.assertEqual(details.with_program_tags(['ffmpeg', 'out.mp4'], 'in.mkv', '.mp4'), ['ffmpeg', 'out.mp4'])

    # Scenario: a file whose creation time is 0 (not set). Expects no detail names at all. A failure means the user
    # is warned about losing a date the file never had.
    def test_a_file_without_a_creation_date_has_none_to_lose(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # One file.
            source = Path(folder, 'a.mov')
            # Creation time 0 means "not set".
            source.write_bytes(movie(0, 0))
            # No details to name.
            self.assertEqual(details.all_names(source), [])

    # Scenario: timed-data track names. Expects a known Apple key to get its friendly name and an unknown one to
    # be shown in brackets after "timed data". A failure means the user would see a raw or wrong label.
    def test_timed_data_is_named(self):
        # Known key: friendly name.
        self.assertEqual(details._timed_name('com.apple.quicktime.cinematic-audio'), 'Audio Mix data')
        # Unknown key: generic label with the raw name.
        self.assertEqual(details._timed_name('com.apple.quicktime.new-thing'),
                         'timed data (com.apple.quicktime.new-thing)')


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
