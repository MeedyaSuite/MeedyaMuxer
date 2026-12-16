# Matrix and extension flags of Dolby and DTS sound (src/engine/audio_flags.py, D-155, D-156).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: guards src/engine/audio_flags.py, which reads the matrix and extension
# flags (Dolby Surround, Surround EX, Headphone, DTS-ES, DTS 96/24, DTS-HD)
# from an audio stream and checks they survive a remux into MKV, MP4 and MOV.
# The Dolby cases use real FFmpeg encodes; the DTS and header-bit cases use
# hand-made (SYNTHETIC) data, as the docstring below explains.

"""Dolby Surround, Surround EX and Headphone flags come from FFmpeg's own encoder, so they are real. FFmpeg cannot make a
DTS-ES, DTS 96/24 or DTS-HD frame, so those flags are SYNTHETIC: the extension bits of the core header are set by hand
in a generated DTS stream, and a made-up extension substream follows each frame. They test that the flags are read and
kept; they say nothing about how a real DTS-ES or DTS:X recording looks, which was not measured (no sample exists here).
"""
# Path for locating folders independent of the working directory.
from pathlib import Path
# sys.path is edited below so src/ and the tests folder can be imported from.
import sys
# Scratch folder that deletes itself.
import tempfile
# Standard-library test runner.
import unittest

# Repository src/ first on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The tests folder itself, so the shared media_fixtures helper imports.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Module under test.
import audio_flags
# Shared helpers: FFMPEG path and a run() wrapper for subprocess calls.
import media_fixtures as media

# Path of ffprobe, or None when it is not installed (the FFmpeg tests are then skipped).
FFPROBE = media.shutil.which('ffprobe')


# Encode two seconds of generated noise with FFmpeg into 'path' using the given
# codec, channel layout and extra encoder options (these set the Dolby flags).
# Returns the path. Raises CalledProcessError if FFmpeg fails; the DTS encoder
# is retried because it crashes intermittently (see the note inside).
def encode(path, codec, layout, *options):
    # FFmpeg's experimental DTS encoder crashes (a bus error) about one run in three on this machine, so it is tried
    # again; the stream it writes when it does not crash is complete.
    # Up to 8 tries: the experimental DTS encoder crashes now and then.
    for attempt in range(8):
        # Only an FFmpeg failure is retried.
        try:
            # lavfi anoisesrc makes 2 s of noise at 48 kHz; aformat forces the channel layout; -strict -2 allows experimental encoders (DTS).
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=2', '-af',
                      f'aformat=channel_layouts={layout}', '-c:a', codec, *options, '-strict', '-2', path)
            # Success: hand back the file written.
            return path
        # A crash or encode error.
        except media.subprocess.CalledProcessError:
            # Retry only the DTS ('dca') encoder, and give up on the last attempt (7) by re-raising.
            if codec != 'dca' or attempt == 7:
                # Re-raise the same error so the test fails with FFmpeg's own message.
                raise


# Return a copy of DTS bytes with every core frame's extension flag set and
# its extension kind written by hand. Pure function; no files touched.
def set_core_extension(data, kind):
    """DTS core frames with their extension flag (bit 83) and kind (bits 80 to 82) set by hand: SYNTHETIC."""
    # Mutable copy of the stream and a search position.
    out, at = bytearray(data), 0
    # Walrus operator: find the next core sync word; find() gives -1 when none are left, ending the loop.
    while (at := out.find(audio_flags.DTS_CORE_SYNC, at)) >= 0:
        # Byte 10 of the header holds the extension bits: keep the low 4 bits, put the kind in bits 5-7 and set the flag bit 0x10.
        out[at + 10] = (out[at + 10] & 0x0F) | (kind << 5) | 0x10
        # Step past this sync word so the same frame is not found again.
        at += 4
    # Back to immutable bytes.
    return bytes(out)


# Return DTS bytes with a made-up extension substream appended after each core
# frame. Pure function.
def add_substream(data):
    """A made-up extension substream (its sync word and filler) after each core frame: SYNTHETIC."""
    # Offsets of every core frame start.
    starts = [i for i in range(len(data) - 3) if data[i:i + 4] == audio_flags.DTS_CORE_SYNC]
    # Substream sync word plus 60 filler bytes: enough to look like a substream, with no real audio.
    extra = audio_flags.DTS_HD_SYNC + bytes(60)
    # Each frame spans start to next start (last runs to the end); append the substream after it.
    return b''.join(data[a:b] + extra for a, b in zip(starts, starts[1:] + [len(data)]))


# Protects flag reading and preservation end to end: a flag written by the
# encoder (or hand-set in the DTS case) must be read back identically from the
# raw file and from each container copy. A failure means a remux would silently
# strip or invent Dolby/DTS flags. Needs real ffmpeg and ffprobe.
@unittest.skipUnless(media.FFMPEG and FFPROBE, 'FFmpeg is needed')
class FlagTests(unittest.TestCase):
    # Make one scratch folder for the whole class.
    @classmethod
    def setUpClass(cls):
        # Temporary directory object that owns the files.
        folder = tempfile.TemporaryDirectory()
        # Delete it after the last test, even if a test fails.
        cls.addClassCleanup(folder.cleanup)
        # Keep the path for the tests.
        cls.folder = Path(folder.name)

    # Helper: read the flags of stream 0 and return {readable description: frame count}.
    def flags(self, path, codec):
        # Raw flag-key -> count mapping from the module under test.
        found = audio_flags.stream_flags(media.FFMPEG, path, 0, codec, ffprobe=FFPROBE)
        # Translate each raw key into the human wording the app shows, so tests read clearly.
        return {audio_flags.describe(key): count for key, count in found.items()}

    # Helper: stream-copy (no re-encoding) a file into another container and return the new path.
    def copy_to(self, source, extension):
        # Output is named after the source plus the new extension.
        out = self.folder / f'{source.name}.{extension}'
        # -c copy keeps the compressed audio bit for bit, which is the thing being tested.
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', source, '-c', 'copy', out)
        # Return the path of the new copy.
        return out

    # Scenario: five real Dolby encodes (AC-3 and E-AC-3 with Pro Logic, Surround
    # EX or Headphone set), each read raw and after copying into MKV, MP4, MOV.
    # A failure means a flag is not detected, or is lost or changed by a container.
    def test_dolby_flags_are_read_and_kept_in_every_container(self):
        # Each case: codec, channel layout, encoder options that set the flag, and the wording expected.
        cases = [('ac3', 'stereo', ['-dsur_mode', '2'], 'Dolby Surround (Pro Logic)'),
                 ('ac3', '5.1', ['-dsurex_mode', '2'], 'Dolby Surround EX'),
                 ('ac3', 'stereo', ['-dheadphone_mode', '2'], 'Dolby Headphone'),
                 ('eac3', 'stereo', ['-dsur_mode', '2'], 'Dolby Surround (Pro Logic)'),
                 ('eac3', '5.1', ['-dsurex_mode', '2'], 'Dolby Surround EX')]
        # Number gives each source file a unique name.
        for number, (codec, layout, options, expected) in enumerate(cases):
            # Raw encoded file.
            source = encode(self.folder / f'flag-{number}.{codec}', codec, layout, *options)
            # None means the raw file itself; the others are container copies.
            for extension in (None, 'mkv', 'mp4', 'mov'):
                # subTest reports each combination separately instead of stopping at the first failure.
                with self.subTest(codec=codec, flag=expected, container=extension):
                    # Raw file or its stream-copied version.
                    path = source if extension is None else self.copy_to(source, extension)
                    # Flags found in that file.
                    found = self.flags(path, codec)
                    # Exactly the one expected flag, and nothing else.
                    self.assertEqual(set(found), {expected})

    # Scenario: an ordinary AC-3 stereo encode with no flag options. It must be
    # reported as having no flag at all. A failure means false flags appear on
    # ordinary tracks, which would then be 'preserved' as if real.
    def test_plain_dolby_sound_has_no_flag(self):
        # No flag options passed.
        source = encode(self.folder / 'plain.ac3', 'ac3', 'stereo')
        # Plain AC-3 must report only the 'no flag' wording, nothing else.
        self.assertEqual(set(self.flags(source, 'ac3')), {'no matrix or extension flag'})

    # Scenario: a real DTS 5.1 core stream, altered by hand into three
    # SYNTHETIC variants (XCh/DTS-ES, X96 96/24, DTS-HD substream), read raw and
    # after copy to MKV/MP4/MOV. A failure means the reader misses these
    # markers or a container drops them. It does not prove real DTS-ES files.
    def test_dts_extension_flags_and_substreams_are_read_and_kept(self):
        # Plain DTS bytes made by FFmpeg's encoder at 768 kbit/s.
        base = encode(self.folder / 'core.dts', 'dca', '5.1', '-b:a', '768k').read_bytes()
        # Name -> (modified bytes, expected wording). Kind 0 is XCh, kind 2 is X96 in the header's extension field.
        cases = {'es': (set_core_extension(base, 0), 'DTS extension XCh (DTS-ES discrete 6.1)'),
                 'x96': (set_core_extension(base, 2), 'DTS extension X96 (96/24)'),
                 'hd': (add_substream(base), 'DTS-HD extension substream')}
        # Walk the three modified streams, each tested raw and inside each container.
        for name, (data, expected) in cases.items():
            # Write the modified stream to disk so FFmpeg can read it.
            source = self.folder / f'{name}.dts'
            # Write the modified stream to disk so FFmpeg can read it.
            source.write_bytes(data)
            # Raw plus the three container copies.
            for extension in (None, 'mkv', 'mp4', 'mov'):
                # subTest reports each stream and container pair separately.
                with self.subTest(case=name, container=extension):
                    # The raw file for None, otherwise a stream-copy of it into that container.
                    path = source if extension is None else self.copy_to(source, extension)
                    # The flags read from this file must be exactly the one expected wording.
                    self.assertEqual(set(self.flags(path, 'dts')), {expected})

    # Scenario: compare() on hand-built flag tables. Same table: no problem.
    # Dolby Surround lost: a problem naming it. Substream lost: a problem.
    # No data on either side: no problem; data on one side only: a problem.
    # A failure means lost flags would pass a remux check silently.
    def test_a_dropped_flag_or_substream_is_a_problem_with_a_reason(self):
        # Keys are (field, value) tuples as the module builds them; the number is the frame count. dsurmod 2 = Pro Logic.
        surround = {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 2)): 90}
        # Same stream but with dsurmod 1 (not surround).
        plain = {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 1)): 90}
        # Identical before and after: nothing to report.
        self.assertEqual(audio_flags.compare(surround, surround), [])
        # Surround before, plain after: the flag was lost.
        problems = audio_flags.compare(surround, plain)
        # The problem text must name the lost Dolby Surround flag.
        self.assertTrue(any('Dolby Surround (Pro Logic)' in line for line in problems), problems)
        # DTS-style tables: one with the extension substream, one without.
        with_substream = {(('amode', 9), ('extension', None), ('substream', True)): 5}
        # The same stream with the substream missing.
        without = {(('amode', 9), ('extension', None), ('substream', False)): 5}
        # A lost substream must be reported.
        self.assertTrue(audio_flags.compare(with_substream, without))
        # A codec with no flags here is not compared, and a one-sided result is said, not passed.
        self.assertEqual(audio_flags.compare(None, None), [])
        # A one-sided result (data before, none after) is reported as a problem.
        self.assertTrue(audio_flags.compare(surround, None))

    # Scenario: ask for the flags of a FLAC stream (a codec that has none).
    # It must return None, meaning 'not applicable', not an empty result. A
    # failure means non-Dolby/DTS tracks would be compared and flagged wrongly.
    def test_frames_of_a_codec_without_flags_report_none(self):
        # The file 'x' does not exist: the codec check must return before it is opened.
        self.assertIsNone(audio_flags.stream_flags(media.FFMPEG, self.folder / 'x', 0, 'flac'))


# Protects the AC-3 header bit reader: Surround EX and Headphone flags sit
# after an optional 'stated downmix' block, so a reader that miscounts bits
# would read the wrong flags. The frames are hand-built (SYNTHETIC).
class SyntheticAc3FrameTests(unittest.TestCase):
    """A hand-made AC-3 header (SYNTHETIC; only the information block matters) with a stated downmix before Surround EX."""

    # Build the header bytes of a fake AC-3 frame, with or without the optional downmix block. Returns bytes.
    @staticmethod
    def frame(downmix):
        # (value, bit width) pairs written in order, most significant bit first, as in the AC-3 syntax.
        fields = [(0x0B77, 16), (0, 16), (0, 2), (0, 6), (6, 5), (0, 3), (7, 3), (1, 2), (1, 2), (1, 1), (27, 5),
                  (0, 1), (0, 1), (0, 1), (0, 1), (0, 1)]   # ..., compre, langcode, audprodie, copyrightb, origbs
        # With a stated downmix the extra block is 21 bits; without it a single 0 bit says it is absent.
        if downmix:
            fields += [(1, 1), (1, 2), (3, 3), (4, 3), (5, 3), (6, 3)]   # xbsi1e and its 14 bits
        else:
            # No downmix: a single 0 bit says the extra block is absent.
            fields += [(0, 1)]
        fields += [(1, 1), (2, 2), (1, 2), (0, 1), (0, 8), (0, 1)]       # xbsi2e, dsurexmod 2, dheadphonmod 1, ...
        # Turn each value into a fixed-width binary string and join into one bit string.
        text = ''.join(format(value, f'0{width}b') for value, width in fields)
        # Pad to a whole byte, then 64 zero bits so the reader never runs off the end.
        text += '0' * (-len(text) % 8) + '0' * 64
        # Convert the bit string to big-endian bytes.
        return int(text, 2).to_bytes(len(text) // 8, 'big')

    # Scenario: the same flags (dsurexmod 2, dheadphonmod 1) with and without
    # the downmix block in front. Both must read back the same. A failure means
    # the reader loses its place when a downmix is stated.
    def test_surround_ex_is_read_after_a_stated_downmix(self):
        # Try both shapes of the header.
        for downmix in (False, True):
            # subTest reports each header shape separately.
            with self.subTest(downmix=downmix):
                # Parse the hand-made frame with the AC-3 flag reader.
                flags = audio_flags.ac3_flags(self.frame(downmix))
                # Surround EX mode 2 and headphone mode 1 must be found in both shapes.
                self.assertEqual((flags['dsurexmod'], flags['dheadphonmod']), (2, 1))


# Protects the E-AC-3 header reader for the lower-sample-rate form, where
# fscod is 3 and an extra 2-bit fscod2 field follows, shifting every later bit.
# Frames are hand-built (SYNTHETIC).
class SyntheticEac3FrameTests(unittest.TestCase):
    """A hand-made E-AC-3 header (SYNTHETIC) in the lower-sample-rate form, where fscod is 3 and a 2-bit fscod2 follows."""

    # Build a fake E-AC-3 frame header. 'fscod' is the sample-rate code; 'second' is the 2-bit field after it (fscod2 when fscod is 3, otherwise numblkscod). Returns bytes.
    @staticmethod
    def frame(fscod, second):
        # (value, bit width) pairs in syntax order.
        fields = [(0x0B77, 16), (0, 2), (0, 3), (100, 11), (fscod, 2), (second, 2), (2, 3), (0, 1), (16, 5), (27, 5),
                  (0, 1), (0, 1), (1, 1), (0, 3), (0, 1), (0, 1), (2, 2), (1, 2)]
        # ... compre 0, strmtyp 0 so no chanmap, mixmdate 0, infomdate 1: bsmod, copyrightb, origbs, dsurmod 2, dheadphonmod 1
        # Fixed-width binary strings joined into one bit string.
        text = ''.join(format(value, f'0{width}b') for value, width in fields)
        # Pad to a byte boundary plus 64 spare zero bits.
        text += '0' * (-len(text) % 8) + '0' * 64
        # Big-endian bytes.
        return int(text, 2).to_bytes(len(text) // 8, 'big')

    # Scenario: fscod 3 with fscod2 1. The flags (dsurmod 2, dheadphonmod 1)
    # must still be found. A failure means low-sample-rate E-AC-3 flags are misread.
    def test_the_flags_are_read_after_fscod2_when_fscod_is_3(self):
        # Read the E-AC-3 flags from a frame with fscod 3 and fscod2 1.
        flags = audio_flags.eac3_flags(self.frame(3, 1))
        # Surround mode 2 and headphone mode 1 are expected.
        self.assertEqual((flags['dsurmod'], flags['dheadphonmod']), (2, 1))

    # Scenario: fscod 0 (normal rates) with the same flags. Guards against the
    # fscod2 fix breaking the common case.
    def test_the_normal_form_still_reads_the_same_flags(self):
        # Read the E-AC-3 flags from a normal-rate frame (fscod 0).
        flags = audio_flags.eac3_flags(self.frame(0, 3))
        # The same two values must come out.
        self.assertEqual((flags['dsurmod'], flags['dheadphonmod']), (2, 1))


# Allow running this file directly.
if __name__ == '__main__':
    # unittest.main runs the classes above.
    unittest.main()
