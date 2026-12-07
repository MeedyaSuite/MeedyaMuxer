# Check the lesser findings of run plan P19 (#72 items 2, 4, 5, 6; #74 items 1 and 2), one test or more for each.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Dolby Vision in the pairing signature, a blank-named iTunes-style entry, names for camera details, one function for
the HEVC completeness mark, joins that refuse different placement offsets, and wrapper keys left out when source keys
are put back. Real FFmpeg is used for the blank-name file; the rest is built from described clips and small files."""
# Fraction: exact trim times without floating-point error.
from fractions import Fraction
# hashlib: imported but not used below.
import hashlib
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# struct packs the binary fields of MP4 atoms.
import struct
# subprocess: imported but not used below.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the standard test framework.
import unittest
# patch replaces functions with stand-ins for the length of a with-block.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put tests/ on the path for the shared helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Library module: provides the MP4 atom (box) builder.
import library_metadata as library
# Helper that finds FFmpeg and makes small clips.
import media_fixtures as media
# The camera and recording details module (names, losses, restore).
import recording_details as details
# The main worker module.
import remux_helper as worker
# Another test file, borrowed for its helper that builds a small movie file.
import test_recording_details as fixtures
# Video-copy preservation helpers (HEVC configuration handling).
import video_preservation

# Short name for the atom builder: box(type, payload) returns size + type + payload bytes.
box = library.box


# Build an ffprobe-style description of one HEVC video stream for the tests.
# dolby: optional (profile, level, compatibility id) adding Dolby Vision side data; matrix: optional nine numbers
# of a display matrix (rotation and placement). Returns a dictionary shaped like ffprobe's JSON.
def video(dolby=None, matrix=None):
    # Extra per-stream data blocks.
    side = []
    # Dolby Vision settings, if asked for.
    if dolby:
        side.append({'side_data_type': worker.DOVI_SIDE_DATA, 'dv_profile': dolby[0], 'dv_level': dolby[1],
                     'dv_bl_signal_compatibility_id': dolby[2]})
    # A display matrix, if asked for.
    if matrix:
        # Split the nine numbers into three rows of three.
        rows = [matrix[0:3], matrix[3:6], matrix[6:9]]
        # Format like ffprobe does: one text line per row, numbers as 16.16 fixed point (value times 65536).
        text = ''.join(f'\n0000000{n}: ' + ' '.join(str(round(v * 65536)) for v in row) for n, row in enumerate(rows))
        # Add the matrix block.
        side.append({'side_data_type': 'Display Matrix', 'displaymatrix': text})
    # The stream description: HEVC video at 25 pictures a second.
    return {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'side_data_list': side, 'avg_frame_rate': '25/1',
            'disposition': {}}


# Protects the rule that clips must have matching Dolby Vision settings to be joined (#72 item 2). A failure means
# a Dolby Vision clip could be joined to a plain one, giving a file that plays wrongly.
class SignatureTests(unittest.TestCase):
    # Scenario: compare signatures with and without Dolby Vision and with two different compatibility ids. A failure
    # means Dolby Vision is not part of what must match.
    def test_dolby_vision_is_part_of_what_must_match(self):
        # Signatures of a plain stream and a Dolby Vision (profile 8, level 6, compatibility 1) stream.
        plain, dolby = worker.join_track_signature(video()), worker.join_track_signature(video((8, 6, 1)))
        # They must differ.
        self.assertNotEqual(plain, dolby)
        # The same Dolby Vision settings must give the same signature.
        self.assertEqual(dolby, worker.join_track_signature(video((8, 6, 1))))
        # A different compatibility id must give a different signature.
        self.assertNotEqual(dolby, worker.join_track_signature(video((8, 6, 4))))


# Protects the refusal to join clips whose pictures are placed at different offsets inside the display (#72 item 4).
# A failure means such clips are joined and one would appear shifted.
class PlacementTests(unittest.TestCase):
    # Run the placement check over clips with the given display matrices (None means no matrix). Raises ValueError
    # when the clips are placed differently.
    def read(self, *matrices):
        # One probe-style movie per matrix.
        movies = [{'streams': [video(matrix=matrix)], 'format': {}} for matrix in matrices]
        # Made-up file names for the messages.
        sources = [Path(f'clip{n}.mp4') for n in range(len(movies))]
        # The check under test.
        worker.refuse_mixed_placement(sources, movies)

    # The identity matrix: no turn, no shift.
    upright = (1, 0, 0, 0, 1, 0, 0, 0, 1)

    # Scenario: clips placed identically, or one with no matrix. A failure means a safe join is refused.
    def test_clips_placed_alike_are_accepted(self):
        # Two upright clips.
        self.read(self.upright, self.upright)
        # An upright clip and one with no matrix count as alike.
        self.read(self.upright, None)
        # Two clips with the same 30 by 20 shift.
        self.read((1, 0, 0, 0, 1, 0, 30, 20, 1), (1, 0, 0, 0, 1, 0, 30, 20, 1))

    # Scenario: same turn, different shift. A failure means such a join goes ahead, or the message lacks the clip
    # numbers, names and the "nothing was joined" assurance.
    def test_clips_turned_alike_but_placed_differently_are_refused(self):
        # Shifted clip then upright clip: the message must name both clips.
        with self.assertRaisesRegex(ValueError, r'Clip 1 \(clip0.mp4\).*clip 2 \(clip1.mp4\).*nothing was joined'):
            self.read((1, 0, 0, 0, 1, 0, 30, 20, 1), (1, 0, 0, 0, 1, 0, 0, 0, 1))
        # Upright then shifted must also be refused.
        with self.assertRaises(ValueError):
            self.read(self.upright, (1, 0, 0, 0, 1, 0, 30, 0, 1))

    # Scenario: read the shift out of a matrix. A failure means the wrong two numbers are used.
    def test_the_placement_is_read_from_the_seventh_and_eighth_numbers(self):
        # Numbers 7 and 8 (30 and 20) are the horizontal and vertical shift.
        self.assertEqual(worker.video_placement(video(matrix=(1, 0, 0, 0, 1, 0, 30, 20, 1))), (30.0, 20.0))
        # A stream with no matrix has no shift.
        self.assertEqual(worker.video_placement({'codec_type': 'video'}), (0, 0))


# Protects the single function that clears the "completeness" flag of an HEVC configuration (#72 item 5). The flag
# says a parameter-set list is complete; it must be cleared the same way for joining and for copying.
class CompletenessTests(unittest.TestCase):
    # Build a minimal HEVC configuration record: 22 header bytes, a count of one array, an array header whose first
    # byte holds the completeness flag (0x80) plus the type, then one parameter set of the given bytes.
    def data(self, mark, parameter=b'abc'):
        # Header bytes, array count, flagged type byte (| 32 sets the type), one entry, its length and its bytes.
        return bytes([1]) + bytes(21) + bytes([1]) + bytes([mark | 32]) + b'\x00\x01' + len(parameter).to_bytes(2, 'big') + parameter

    # Scenario: clear the flag through both entry points. A failure means the two code paths diverged, or damaged
    # data is mishandled.
    def test_one_function_clears_the_mark_for_joining_and_for_copying(self):
        # The worker's name must be the very same function as the preservation module's.
        self.assertIs(worker.hevc_setup_without_completeness, video_preservation.hevc_configuration_without_completeness)
        # One record with the flag, one without.
        marked, plain = self.data(0x80), self.data(0)
        # The copying form must clear the flag.
        self.assertEqual(video_preservation.normalized_hevc_configuration(marked), plain)
        # So must the joining form.
        self.assertEqual(worker.hevc_setup_without_completeness(marked), plain)
        # Truncated data is rejected by the joining form (None).
        self.assertIsNone(worker.hevc_setup_without_completeness(plain[:-1]))
        # Data that cannot be read is handed back unchanged by the copying form.
        self.assertEqual(video_preservation.normalized_hevc_configuration(plain[:-1]), plain[:-1])


# Protects the readable names of camera and recording details (#74 item 1). A failure means notices show raw
# four-character codes such as (c)mak instead of "device maker".
class DetailNameTests(unittest.TestCase):
    # Scenario: look up three codes. A failure means a known code lost its name or an unknown one is changed.
    def test_known_codes_show_names_and_unknown_ones_keep_their_code(self):
        # The make atom has a friendly name.
        self.assertEqual(details.detail_name('©mak'), 'device maker')
        # So does the copyright atom.
        self.assertEqual(details.detail_name('cprt'), 'copyright')
        # An unknown code is shown as itself.
        self.assertEqual(details.detail_name('FIRM'), 'FIRM')

    # Scenario: join two MOV files whose device-maker values differ. A failure means the loss notice shows the code
    # instead of the friendly name, or the set of names returned is wrong.
    def test_a_join_notice_names_the_details_not_their_codes(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Two input files.
            first, second = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # Build a QuickTime text value: 2-byte length, 2-byte language code 0x15c7 (English), then the text.
            text = lambda value: struct.pack('>HH', len(value), 0x15c7) + value
            # First movie: a user-data atom holding the maker "One" (the (c)mak name is stored as Latin-1 bytes).
            first.write_bytes(fixtures.movie(1000, 0, box(b'udta', box('©mak'.encode('latin1'), text(b'One')))))
            # Second movie: the maker "Two".
            second.write_bytes(fixtures.movie(1000, 0, box(b'udta', box('©mak'.encode('latin1'), text(b'Two')))))
            # Ask what the join would lose.
            notices, names = worker.join_detail_losses({'destination': str(Path(folder, 'out.mov'))}, [first, second])
        # Some notice must say "device maker" and none of those may show the raw code.
        self.assertTrue(any('device maker' in notice and '©mak' not in notice for notice in notices), notices)
        # The set of lost detail names is exactly one.
        self.assertEqual(names, {'device maker'})

    # Scenario: a clip with a recorded place, trimmed to start at 2 seconds. A failure means the user is not told
    # that the kept date and place describe the clip's start, not the chosen start.
    def test_a_trimmed_first_clip_is_told_what_its_kept_date_and_place_mean(self):
        # A user-data atom with a location (the (c)xyz atom holds latitude and longitude text).
        located = box(b'udta', box('©xyz'.encode('latin1'), struct.pack('>HH', 8, 0x15c7) + b'+51.5-0.1'))
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A movie with a location.
            source = Path(folder, 'a.mov')
            # Write it.
            source.write_bytes(fixtures.movie(1000, 0, located))
            # Not trimmed: no note is needed.
            self.assertIsNone(worker.trimmed_detail_note(source, None))
            # Trimmed to start at 2 s: the note says the kept values are not for the chosen start.
            self.assertIn('not the chosen start', worker.trimmed_detail_note(source, Fraction(2)))
            # A movie with no location or date.
            plain = Path(folder, 'b.mov')
            # Write it.
            plain.write_bytes(fixtures.movie(0, 0))
            # Nothing to explain, so no note even when trimmed.
            self.assertIsNone(worker.trimmed_detail_note(plain, Fraction(2)))


# Protects restoring of camera keys into a copy while leaving out keys that only describe the original wrapper
# (#74 item 2). A failure means brand keys are copied into a file of another kind, or camera keys are lost.
class BrandKeyTests(unittest.TestCase):
    # Scenario: a source with three container-brand keys and one camera key. A failure means a wrapper key is put
    # back or the camera key is not.
    def test_wrapping_keys_are_not_put_back_but_camera_keys_are(self):
        # Build a QuickTime "meta" atom holding key/value pairs. pairs: list of (key bytes, value bytes).
        def keyed_pairs(pairs):
            # The keys atom: 4 version/flag bytes, a 4-byte count, then one mdta entry per key.
            keys = box(b'keys', bytes(4) + struct.pack('>I', len(pairs)) + b''.join(box(b'mdta', k) for k, _ in pairs))
            # The item list: each item's type is its 1-based key number; each holds a data atom (type 1 = text).
            items = b''.join(box(struct.pack('>I', n), box(b'data', struct.pack('>II', 1, 0) + v))
                             for n, (_, v) in enumerate(pairs, 1))
            # The meta atom: handler 'mdta', then keys, then the item list.
            return box(b'meta', box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + box(b'ilst', items))

        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # Source and output movie paths.
            source, output = Path(folder, 'a.mov'), Path(folder, 'b.mov')
            # The source carries three brand keys and one camera model key.
            source.write_bytes(fixtures.movie(1000, 0, keyed_pairs([
                (b'major_brand', b'isom'), (b'minor_version', b'512'), (b'compatible_brands', b'isomiso2'),
                (b'com.apple.quicktime.model', b'Phone')])))
            # The output starts with no extra keys.
            output.write_bytes(fixtures.movie(1000, 0))
            # Put the source's details back into the output.
            details.restore(source, output)
            # Read the result.
            data = output.read_bytes()
        # The camera key must be present.
        self.assertIn(b'com.apple.quicktime.model', data)
        # None of the wrapper keys may be.
        for name in (b'major_brand', b'minor_version', b'compatible_brands'):
            # Each is absent from the file bytes.
            self.assertNotIn(name, data)


# Protects iTunes-style tag entries that have no name (#72 item 6): such files must remux without crashing and
# without silent loss. Uses real FFmpeg. Skipped without FFmpeg and x264.
@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
class BlankNameTests(unittest.TestCase):
    # Build three MOV files whose iTunes-style metadata has a blank name, no name at all, or an all-zero type.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # A 2-second H.264 clip.
        base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=2)
        # The same clip as a plain MOV.
        plain = cls.folder / 'plain.mov'
        # Copy the streams into a MOV without re-encoding.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', plain)
        # Split the MOV into its top-level atoms: read bytes, a position, and a list of (type, payload).
        data, position, parts = plain.read_bytes(), 0, []
        # Walk to the end of the file.
        while position < len(data):
            # Each atom starts with a 4-byte big-endian size and a 4-byte type.
            size, kind = struct.unpack('>I4s', data[position:position + 8])
            # Keep the type and the payload after the 8-byte header.
            parts.append((kind, data[position + 8:position + size]))
            # Move to the next atom.
            position += size
        # The three generated files by label.
        cls.sources = {}
        # A data atom holding text (type 1) with the given value.
        item = lambda value: box(b'data', struct.pack('>II', 1, 0) + value)
        # The "mean" part of a free-form iTunes tag: the namespace.
        mean = box(b'mean', bytes(4) + b'com.apple.iTunes')
        # The three entry shapes to try.
        entries = {'blank': box(b'----', mean + box(b'name', bytes(4)) + item(b'hello')),
                   'nameless': box(b'----', item(b'hello')),
                   'zeros': box(bytes(4), item(b'hello'))}
        # Build a file for each entry.
        for label, entry in entries.items():
            # A meta atom holding the entry in an iTunes item list.
            meta = box(b'meta', bytes(4) + box(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)) + box(b'ilst', entry))
            # File name for this variant.
            path = cls.folder / f'{label}.mov'
            # Rewrite the atoms, adding the user-data atom with the entry inside the movie (moov) atom.
            path.write_bytes(b''.join(box(kind, value + box(b'udta', meta) if kind == b'moov' else value)
                                      for kind, value in parts))
            # Remember the file.
            cls.sources[label] = path

    # Scenario: remux each variant to MP4 and MOV. A failure means a crash, or the details-lost check reports a loss.
    def test_an_entry_with_no_name_remuxes_to_mp4_and_mov_with_nothing_lost(self):
        # Each generated file.
        for label, source in self.sources.items():
            # Both output containers.
            for extension in ('mp4', 'mov'):
                # One sub-result per combination.
                with self.subTest(label=label, extension=extension):
                    # Output path.
                    output = self.folder / f'{label}-out.{extension}'
                    # Remux, ignoring progress.
                    worker.remux(source, output, lambda _: None)
                    # No detail may have been lost.
                    self.assertEqual(details.lost(source, output), [])

    # Scenario: remux each variant to MKV. A failure means a crash other than the planned, plain RuntimeError, or the
    # error text is not the documented wording.
    def test_an_mkv_copy_says_plainly_what_it_would_not_keep_and_does_not_crash(self):
        # An entry with a blank name that MKV can hold is simply kept; the others are named plainly (measured).
        for label, source in self.sources.items():
            # One sub-result per file.
            with self.subTest(label=label):
                # Success is fine; only the planned refusal is allowed.
                try:
                    worker.remux(source, self.folder / f'{label}-out.mkv', lambda _: None)
                # The planned refusal.
                except RuntimeError as error:
                    # The text must be the plain "would not keep" wording (either the readable name or a raw NUL).
                    self.assertRegex(str(error), r'would not keep: (the custom tag “\(no name\)”|\\x00)')


# Protects the refusal to join spatial video with two views (#72, P21), which this version cannot join yet. A
# failure means such a clip is joined into a file that loses its second view.
class SecondViewTests(unittest.TestCase):
    """Spatial video with two views cannot be joined yet (P21): the join says so before writing anything."""

    # Read the join inputs for two clips, the first changed by `fields` (extra stream properties). Every probing and
    # checking function is replaced with a stand-in, so only the two-view check runs. Returns the result or raises.
    def read(self, **fields):
        # The first clip's stream: a plain video stream with the extra fields applied (dict() merges them).
        track = dict(video(), **fields)
        # Made-up file names.
        sources = [Path('a.mov'), Path('b.mov')]
        # What the stand-in probe returns for the two clips.
        movies = [{'streams': [dict(track)], 'format': {}}, {'streams': [video()], 'format': {}}]
        # Stand-ins: probe returns the descriptions, the other checks find nothing, and progress is silent.
        with patch.object(worker, 'join_probe', side_effect=movies), patch.object(worker, 'picture_edits', return_value=None), \
                patch.object(worker, 'uneven_edits', return_value=[]), patch.object(worker.library, 'refuse_apac'), \
                patch.object(worker, 'progress'):
            # Run the real function under test.
            return worker.read_join_inputs(sources)

    # Scenario: four different ways a stream can show a second view. A failure means one is not recognised, or the
    # message misses the clip, the reason or the "nothing was joined" assurance.
    def test_clips_with_two_views_are_refused_with_the_reason(self):
        # View ids listed, a multiview codec tag, a multiview profile, and a multilayer disposition.
        for fields in ({'view_ids_available': '0,1'}, {'codec_tag_string': 'mvc1'}, {'profile': 'Multiview Main'},
                       {'disposition': {'multilayer': 1}}):
            # One sub-result per signal; a ValueError with the expected text is required.
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, r'Clip 1 \(a.mov\).*two views.*nothing was joined'):
                # Run the check.
                self.read(**fields)

    # Scenario: Dolby Vision codec tags (dvh1) and ordinary HEVC (hvc1). A failure means ordinary clips are wrongly
    # refused as two-view video.
    def test_dolby_vision_sample_names_are_not_a_second_view(self):
        # Dolby Vision sample name: must not raise.
        self.read(codec_tag_string='dvh1')
        # Plain HEVC sample name: must not raise.
        self.read(codec_tag_string='hvc1')


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
