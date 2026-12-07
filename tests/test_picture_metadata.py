# Check that re-compressed pictures keep the data their source pictures carry (docs/plans/exact-starts.md 4.3.3, P12).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Package P12 of docs/plans/run-plan.md, made with the worker's own join on generated clips.

The clips are made here: x265 pictures with B-frames, then messages put in by this file's own small writer
(captions, time codes, HDR details, orientation, a second layer and so on) or by `hdr10plus_tool` and `dovi_tool`,
which are also the independent readers where they exist. Nothing is played. There are no real HDR10+ or Dolby
Vision recordings among them. The media tests need FFmpeg with x265 and MKVToolNix and are skipped without them.
"""
# Fraction gives exact picture times so pictures can be sorted without rounding.
from fractions import Fraction
# json reads ffprobe output and writes the HDR10+ and Dolby Vision description files.
import json
# Path builds file locations.
from pathlib import Path
# re splits Annex B streams at start codes and decodes ffprobe's hex dump.
import re
# shutil.which finds the optional hdr10plus_tool and dovi_tool programs.
import shutil
# subprocess is imported but not used here (NOTE: unused import; test_exact_sections.run is used instead).
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile gives the class a throw-away folder.
import tempfile
# unittest is the test framework.
import unittest
# patch temporarily replaces functions and flags inside lossless.
from unittest.mock import patch

# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# Put tests/ on the import path for the shared helpers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# lossless holds the picture metadata copy code under test (sei_messages, copied_units, DOLBY_COPY and so on).
import lossless
# media_fixtures says where FFmpeg is.
import media_fixtures as media
# remux_helper is imported but not used directly in this file (NOTE: unused import).
import remux_helper as worker
# Helpers from test_exact_sections: READY (the tools are present), pictures (hash of each picture), run (run a tool and return its output), sections_joined (the worker's join of chosen sections) and decoding_complaints.
from test_exact_sections import READY, pictures, run, sections_joined, decoding_complaints

# Two optional independent readers: the HDR10+ tool and the Dolby Vision tool (None when not installed).
HDR10PLUS, DOVI = shutil.which('hdr10plus_tool'), shutil.which('dovi_tool')
# The clips have 100 pictures with a keyframe every 25.
KEYFRAME_EVERY, PICTURES = 25, 100


# Helper: add emulation prevention to an SEI body. In H.265, two zero bytes followed by a byte of 3 or less must get an extra 3 so the data never looks like a start code.
def escaped(body):
    # Output buffer and count of zeros just written.
    out, zeros = bytearray(), 0
    # Walk the bytes.
    for byte in body:
        # Two zeros then a 0-3 byte: insert the escape.
        if zeros >= 2 and byte <= 3:
            # Insert the byte 3.
            out.append(3)
            # Reset the zero count.
            zeros = 0
        # Add the byte itself.
        out.append(byte)
        # Count zeros in a row (reset by any other byte).
        zeros = zeros + 1 if byte == 0 else 0
    # Return the escaped bytes.
    return bytes(out)


# Helper: build one SEI NAL unit of the given kind (39 prefix, 40 suffix) from (message type, payload) pairs.
def sei(kind, *messages):
    """An SEI unit (prefix 39, suffix 40) of [(message type, payload)]."""
    # Each message is its type byte, its length byte and its payload (only for payloads under 255 bytes).
    body = b''.join(bytes([m]) + bytes([len(p)]) + p for m, p in messages)
    # NAL header: the type shifted into bits 1-6, then the layer and temporal id byte (1); then the escaped body ended by the 0x80 trailing bit.
    return bytes([kind << 1, 1]) + escaped(body + b'\x80')


# Helper: split an Annex B stream (units separated by 00 00 01 start codes) into units.
def split(data):
    # Cut at each start code, drop the empty part before the first, strip trailing zero bytes (parts of 4-byte start codes), and keep non-empty units.
    return [u for u in (part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]) if u]


# Helper: group units into pictures, in stored order, with this file's own reader (unit types below 32 are picture slices).
def group(units):
    """Units by picture, in the order stored (own reader: types below 32 are slices)."""
    # The list of pictures, and whether this picture already has a slice.
    pictures_, seen = [], False
    # Walk the units.
    for unit in units:
        # NAL unit type: bits 1 to 6 of the first byte.
        kind = (unit[0] >> 1) & 0x3f
        # Types that begin a new picture: parameter sets and AUD (32-35), prefix SEI (39), 41-44 and 48-55.
        opens = kind in (32, 33, 34, 35, 39) or 41 <= kind <= 44 or 48 <= kind <= 55
        # A new picture begins at the first unit, or after a slice when an opening unit or a first-slice-in-picture flag (top bit of byte 2) appears.
        if not pictures_ or (seen and (opens or kind < 32 and unit[2] & 0x80)):
            # Start a new empty picture.
            pictures_.append([])
            # It has no slice yet.
            seen = False
        # Add the unit to the current picture.
        pictures_[-1].append(unit)
        # Remember once a slice has been seen.
        seen = seen or kind < 32
    # Return the pictures, each a list of units.
    return pictures_

# Helper: convert a file's first video track to Annex B with FFmpeg's bitstream filter and split it into units.

# Helper: converts to Annex B and splits into units.
def annex_b(path, extra=()):
    # Run ffmpeg copying the video to a raw HEVC stream on standard output; extra options may be added.
    return split(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-c', 'copy', '-bsf:v',
                     'hevc_mp4toannexb', *extra, '-f', 'hevc', '-'))


# Helper: write units to a raw HEVC file, each with a 4-byte start code.
def write(path, units):
    # Join the units, each with 00 00 00 01 in front.
    Path(path).write_bytes(b''.join(b'\x00\x00\x00\x01' + unit for unit in units))


# Helper: put SEI (and other) units into each picture of an Annex B stream. make_extra chooses what.
def decorated(units, make_extra):
    """Put messages into each picture of an Annex B stream. make_extra(number, key) returns (prefix units, suffix
    units, slice rewriter or None) for the picture."""
    # Output list.
    out = []
    # Each picture with its number.
    for number, picture in enumerate(group(units)):
        # The picture's slice units (types under 32).
        slices = [u for u in picture if (u[0] >> 1) & 0x3f < 32]
        # True when its first slice is a keyframe (types 16 to 21).
        key = 16 <= (slices[0][0] >> 1) & 0x3f <= 21
        # Ask the caller what to put before and after the slices.
        before, after = make_extra(number, key)
        # Position of the first slice.
        first = picture.index(slices[0])
        # Position of the last slice (searching from the end of the list).
        last = len(picture) - 1 - picture[::-1].index(slices[-1])
        # Rebuild the picture: units before the first slice, the new prefix units, the slices, the new suffix units, then what followed.
        out += picture[:first] + before + picture[first:last + 1] + after + picture[last + 1:]
    # Return the new unit list.
    return out


# Helper: an SEI unit holding closed-caption data (message type 4, user data registered by ITU-T T.35, tagged GA94) that carries the picture number.
def caption(number):
    # Prefix SEI, message type 4: country code 0xB5, provider code 0x0031, the 'GA94' identifier and a type byte, then the picture number as two bytes and three more bytes.
    return sei(39, (4, b'\xb5\x00\x31GA94\x03' + number.to_bytes(2, 'big') + bytes([0, 0, 1])))


# Helper: an SEI unit with a time code message (type 136) for this picture at 25 pictures a second: hours, minutes, seconds and frames derived from the number.
def timecode(number):
    # Four payload bytes: seconds (number // 25 mod 60) and frames (number mod 25) in the low bits with flag bits set above them, then two zero bytes.
    return sei(39, (136, bytes([0x40 | (number // 25 % 60), 0x80 | (number % 25), 0, 0])))


# Helper: a mastering display message (type 137, 24 bytes, any fixed values).
def mastering():
    # 24 distinct bytes.
    return (137, bytes(range(20, 44)))


# Helper: a content light level message (type 144): max content light and max average light as two 16-bit numbers.
def lightlevels():
    # 1000 and 400 as big-endian 16-bit numbers.
    return (144, bytes([3, 232, 1, 144]))


# Helper: a display orientation message (type 47).
def orientation():
    # Three bytes of fixed orientation data.
    return (47, bytes([0x08, 0x00, 0x00]))


# HEVC metadata tests: join two clips and check that the SEI messages, HDR details and Dolby Vision data carried by the source pictures reach the re-compressed pictures (P12). They protect a join from silently losing captions, time codes, HDR details or Dolby Vision data. Skipped without FFmpeg with x265 and MKVToolNix.
@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class MetadataTests(unittest.TestCase):
    @classmethod
    # Make a folder shared by the whole class.
    def setUpClass(cls):
        # Delete it when the class ends.
        folder = tempfile.TemporaryDirectory()
        # Remember the folder as a Path.
        cls.addClassCleanup(folder.cleanup)
        # Number clips so each name is unique.
        cls.folder = Path(folder.name)
        # Counter used to give every clip a unique name.
        cls.count = 0

    # Helper: make a 4 second HEVC clip with open GOPs and B-frames, and return its Annex B units.
    def plain(self, seed, pixels='yuv420p', extra=''):
        """The Annex B units of an open-GOP HEVC clip: PICTURES pictures, a keyframe every KEYFRAME_EVERY."""
        # Where it goes.
        path = self.folder / f'plain-{seed}-{pixels}.hevc'
        # ffmpeg draws a test picture whose colour depends on the seed, in the given pixel format.
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
            f'testsrc2=s=320x180:r=25:d=4,hue=h={seed * 67 % 360}', '-vf', f'format={pixels}', '-c:v', 'libx265',
            '-x265-params', 'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1:repeat-headers=1'
            + extra, '-f', 'hevc', path)
        # Return the units of the raw stream.
        return split(path.read_bytes())

    # Helper: make a file (MKV or MP4 or MOV) from units, with AAC sound if asked, and return its path.
    def clip(self, name, units, sound=True, container='.mkv'):
        """A file from Annex B units, made by MKVToolNix so that its picture times are right, with AAC beside."""
        # Count another clip on the class itself, not on the instance.
        self.__class__.count += 1
        # Base name unique to this clip.
        base = self.folder / f'clip-{self.count}-{name}'
        # Raw stream file name.
        raw = base.with_suffix('.hevc')
        # Write the units to it.
        write(raw, units)
        # MKV with only video.
        video = base.with_name(base.name + '-video.mkv')
        # MKVToolNix makes the picture times right (25 fps).
        run('mkvmerge', '-q', '-o', video, '--default-duration', '0:25fps', raw)
        # The final file name with the chosen extension.
        output = base.with_suffix(container)
        # FFmpeg command start.
        command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', video]
        # With sound.
        if sound:
            # Add a noise sound source and map picture and sound; AAC mono.
            command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={self.count}:d=4', '-map', '0:v', '-map',
                        '1:a', '-c:a', 'aac', '-aac_pns', '0', '-ac', '1']
        # Without sound.
        else:
            # Only the picture.
            command += ['-map', '0:v']
        # Copy the picture; MP4 and MOV need the hvc1 tag; bitexact so the file is the same each time.
        run(*command, '-c:v', 'copy', *(('-tag:v', 'hvc1') if container != '.mkv' else ()), '-fflags', '+bitexact',
            output)
        # Return the path.
        return output

    # Helper: join the first clip with the second clip from picture 13 and return what was chosen and the worker's text.
    def join(self, clips, output, **job):
        # First clip whole, second from picture 13.
        chosen = [(clips[0], None, None), (clips[1], 13, None)]
        # Run the worker's join.
        return chosen, sections_joined(chosen, self.folder / output, job or None)

    # Helper: list, for each picture in display order, the SEI messages as (place, type, payload) triples.
    def messages(self, path):
        """[[(place, type, payload)]] of the non-timing messages of each picture, in the order shown. The packets are
        read from the file itself, since a converter to Annex B adds the setup data's own messages."""
        # Probe the packets with ffprobe showing their data bytes (the converter to Annex B would add setup messages).
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-show_packets', '-show_data', '-show_entries', 'packet=pts_time,data', '-of', 'json',
                                 path))['packets']
        # One entry per packet.
        shown = []
        # For each packet.
        for packet in listing:
            # Decode ffprobe's hex dump lines into bytes.
            data = bytes.fromhex(''.join(re.findall(r'^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)', packet['data'], re.M))
                                 .replace(' ', ''))
            # The messages found in this packet, and the read position.
            found, position = [], 0
            # Packet units are length prefixed (4 bytes).
            while position < len(data):
                # The unit size.
                size = int.from_bytes(data[position:position + 4], 'big')
                # The unit itself.
                unit = data[position + 4:position + 4 + size]
                # Move on.
                position += 4 + size
                # NAL type.
                kind = (unit[0] >> 1) & 0x3f
                # Prefix or suffix SEI.
                if kind in (39, 40):
                    # Each message inside it.
                    for message, payload in lossless.sei_messages(unit):
                        # Timing messages the encoder adds are skipped.
                        if message not in lossless.SKIPPED_SEI:
                            # Record kind, message type and payload in hex.
                            found.append((kind, message, payload.hex()))
                # Unit type 62 is a Dolby Vision data unit.
                elif kind == 62:
                    # Record the whole unit.
                    found.append((kind, 62, unit.hex()))
            # Pair the list with the picture's time.
            shown.append((Fraction(packet['pts_time']), sorted(found)))
        # Sort by time to get display order.
        return [found for _, found in sorted(shown, key=lambda item: item[0])]

    # Helper: the output's pictures must decode like the chosen sections of the sources.
    def check_pictures(self, output, chosen):
        # Helper: check the output's pictures decode to the same pictures as the chosen sections of the sources.
        found = pictures(output, 'yuv420p')
        # Output pictures.
        wanted = []
        # What it should hold.
        for source, start, _ in chosen:
            # Each section's source.
            every = pictures(source, 'yuv420p')
            # Add its pictures from the chosen start on.
            wanted += every[(start or 1) - 1:]
        # Compare picture by picture.
        self.assertEqual([h for _, h in found], [h for _, h in wanted])
        # No decoding complaints.
        self.assertEqual(decoding_complaints(output), '')

    def check_messages(self, output, chosen):
        # Helper: check that the messages of every output picture equal the source picture's.
        """The messages of every output picture equal the source picture's (the section's first holds the keyframe's
        lasting messages on top, so those are added to the expectation)."""
        # Output messages.
        found = self.messages(output)
        # Expected messages and the lasting ones.
        wanted, lasting = [], {}
        # Each section.
        for number, (source, start, _) in enumerate(chosen):
            # Source messages.
            every = self.messages(source)
            # Where the section starts.
            first = (start or 1) - 1
            # The section's pictures.
            section = [list(item) for item in every[first:]]
            # If the section does not start on a keyframe.
            if first % KEYFRAME_EVERY:
                # The messages of the keyframe before it.
                key = every[first - first % KEYFRAME_EVERY]
                # Kinds the picture already has.
                own = {kind for _, kind, _ in section[0]}
                # The first picture also holds the keyframe's lasting messages that it lacks.
                section[0] += [item for item in key if item[1] in lossless.LASTING_SEI and item[1] not in own]
            # Add the section's expected list.
            wanted += [sorted(item) for item in section]
        # Same number of pictures.
        self.assertEqual(len(found), len(wanted))
        # Same messages.
        self.assertEqual(found, wanted)

    # Helper: the re-compressed pictures matched exactly the given number of times.
    def exact(self, text, count):
        # Helper: the worker says the re-compressed pictures match exactly the given number of times and nothing was left unchecked.
        self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), count,
                         text[-3000:])
        # Nothing could not be checked.
        self.assertNotIn('could not be checked', text)

    # Test method: captions, time codes and HDR details are copied.
    def test_captions_time_codes_and_hdr_details_are_copied(self):
        # Scenario: captions, time codes, mastering display, light levels and orientation put into the source are copied into the re-compressed pictures, except timing hints. A failure means a join loses captions or HDR details.
        def extra(number, key):
            # What to add to each picture: captions and a time code before, a suffix caption after.
            before = [caption(number), timecode(number)]
            # A suffix caption.
            after = [sei(40, (4, b'\xb5\x00\x31GA94\x04' + number.to_bytes(2, 'big')))]
            # On keyframes also add HDR and orientation messages.
            if key:
                # Insert them first.
                before.insert(0, sei(39, mastering(), lightlevels(), orientation()))
            # Return the two lists.
            return before, after
        # Two clips with these.
        clips = [self.clip(f'details-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # The source really has them, and the check reads them.
        self.assertTrue(all(any(item[1] in (4, 136, 137, 144, 47) for item in picture)
                            for picture in self.messages(clips[0])[:3]))
        # Join them.
        chosen, text = self.join(clips, 'details.mkv')
        # The check says exact once.
        self.exact(text, 1)
        # The output.
        output = self.folder / 'details.mkv'
        # Pictures are equal.
        self.check_pictures(output, chosen)
        # Messages are equal.
        self.check_messages(output, chosen)
        # The first new picture holds the lasting messages the keyframe set.
        # The first re-compressed picture.
        first = self.messages(output)[PICTURES]
        # It holds the keyframe's lasting messages.
        self.assertTrue({137, 144, 47} <= {kind for _, kind, _ in first})
        # Timing hints written by the encoder are not copied.
        # Message types 1, 0 and 132 (timing hints and the picture hash) are not copied anywhere.
        self.assertFalse({1, 0, 132} & {kind for picture in self.messages(output) for _, kind, _ in picture})

    # Test method: MP4 and MOV keep the data too.
    def test_mp4_and_mov_outputs_keep_the_data_too(self):
        # Scenario: MP4 and MOV keep the data too. A failure means the metadata copy only works for MKV.
        def extra(number, key):
            # Mastering and light levels on keyframes, and a caption on every picture.
            return ([sei(39, mastering(), lightlevels())] if key else []) + [caption(number)], []
        # Two clips.
        clips = [self.clip(f'mp4-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # For both formats.
        for extension in ('mp4', 'mov'):
            # Report each separately.
            with self.subTest(output=extension):
                # Join to that format.
                chosen, text = self.join(clips, f'out.{extension}')
                # Match exactly once.
                self.exact(text, 1)
                # The output.
                output = self.folder / f'out.{extension}'
                # Pictures equal.
                self.check_pictures(output, chosen)
                # Messages equal.
                self.check_messages(output, chosen)

    # Test method: a message the first picture already has is not added twice.
    def test_a_message_the_first_picture_has_itself_is_not_doubled(self):
        # Scenario: a message the section's first picture already has is not added twice. A failure means doubled messages in the output.
        def extra(number, key):
            # Light levels on keyframes.
            before = [sei(39, lightlevels())] if key else []
            # Picture 12 (the section's first) carries its own, different, light levels.
            # Pictures 12 and 13 get their own different light levels.
            if number == 12 or number == 13:
                # Add them.
                before.append(sei(39, (144, bytes([1, 2, 3, 4]))))
            # Return before and after lists.
            return before, []
        # Two clips.
        clips = [self.clip(f'own-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # Join.
        chosen, text = self.join(clips, 'own.mkv')
        # Exact once.
        self.exact(text, 1)
        # Messages equal.
        self.check_messages(self.folder / 'own.mkv', chosen)

    # Scenario: 10-bit HDR10 clips with mastering display and light level settings keep them on every keyframe, and FFmpeg reports the same details. A failure means HDR10 data is lost.
    def test_hdr10_mastering_and_light_levels_on_every_keyframe(self):
        # x265 options for HDR10.
        extra = (':colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:max-cll=1000,400:'
                 'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')
        # Two 10-bit clips.
        clips = [self.clip(f'hdr-{n}', self.plain(n, 'yuv420p10le', extra)) for n in range(2)]
        # Join.
        chosen, text = self.join(clips, 'hdr.mkv')
        # Exact once.
        self.exact(text, 1)
        # Output.
        output = self.folder / 'hdr.mkv'
        # Output pictures.
        found = pictures(output, 'yuv420p10le')
        # First clip whole, second from picture 13.
        wanted = pictures(clips[0], 'yuv420p10le') + pictures(clips[1], 'yuv420p10le')[12:]
        # Equal.
        self.assertEqual([h for _, h in found], [h for _, h in wanted])
        # Messages equal.
        self.check_messages(output, chosen)
        # An independent reader: FFmpeg's decoder reports the same details on the first re-compressed picture.
        # Ask ffprobe for the side data of the first re-compressed picture.
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-read_intervals', f'{PICTURES / 25}%+#1', '-show_frames', '-show_entries',
                                 'frame=side_data_list', '-of', 'json', output))
        # The names of the side data on that frame.
        names = [entry.get('side_data_type') for entry in listing['frames'][0].get('side_data_list', [])]
        # Mastering display is there.
        self.assertIn('Mastering display metadata', names)
        # Content light level is there.
        self.assertIn('Content light level metadata', names)

    # Scenario: HDR10+ dynamic data is equal per picture as hdr10plus_tool reads it (skipped when it is not installed). A failure means HDR10+ data is lost or shifted.
    @unittest.skipUnless(HDR10PLUS, 'hdr10plus_tool is not installed')
    # A function that builds one picture's HDR10+ description; i and seed make values unique.
    def test_hdr10_plus_is_equal_per_picture_as_hdr10plus_tool_reads_it(self):
        # Return the description.
        def scene(i, seed):
            # Return the HDR10+ description for picture i.
            return {'BezierCurveData': {'Anchors': [100, 200, 300, 400, 500, 600, 700, 800, 900], 'KneePointX': 0,
                                        'KneePointY': 0},
                    'LuminanceParameters': {'AverageRGB': 1000 + i + seed * 5000, 'LuminanceDistributions': {
                        'DistributionIndex': [1, 5, 10, 25, 50, 75, 90, 95, 99],
                        'DistributionValues': [100, 200, 300, 400, 500, 600, 700, 800, 900 + i % 50]},
                        'MaxScl': [1000, 1000, 1000]},
                    'NumberOfWindows': 1, 'TargetedSystemDisplayMaximumLuminance': 400, 'SceneFrameIndex': i,
                    'SceneId': i, 'SequenceFrameIndex': 0}
        # Two clips.
        clips = []
        # For each seed.
        for seed in range(2):
            # Where the clip without HDR10+ goes.
            plain = self.folder / f'hp-{seed}.hevc'
            # Write 10-bit HDR10 pictures.
            write(plain, self.plain(seed, 'yuv420p10le', ':colorprim=bt2020:transfer=smpte2084:'
                                    'colormatrix=bt2020nc:hdr10=1'))
            # Description file path.
            description = self.folder / f'hp-{seed}.json'
            # Write one HDR10+ scene for every picture.
            description.write_text(json.dumps({
                'JSONInfo': {'HDR10plusProfile': 'B', 'Version': '1.0'},
                'SceneInfo': [scene(i, seed) for i in range(PICTURES)],
                'SceneInfoSummary': {'SceneFirstFrameIndex': list(range(PICTURES)),
                                     'SceneFrameNumbers': [1] * PICTURES},
                'ToolInfo': {'Tool': 'test', 'Version': '1'}}))
            # Injected file path.
            injected = self.folder / f'hp-{seed}-injected.hevc'
            # hdr10plus_tool inject adds the data.
            run(HDR10PLUS, 'inject', '-i', plain, '-j', description, '-o', injected)
            # Make a clip from the result.
            clips.append(self.clip(f'hdr10plus-{seed}', split(injected.read_bytes())))
        # Join.
        chosen, text = self.join(clips, 'hdr10plus.mkv')
        # Exact once.
        self.exact(text, 1)
        # Output.
        output = self.folder / 'hdr10plus.mkv'
        # Raw stream path.
        raw = self.folder / 'hdr10plus-out.hevc'
        # Convert to Annex B.
        raw.write_bytes(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', output, '-map', '0:v:0', '-c', 'copy',
                            '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'))
        # Extracted description path.
        extracted = self.folder / 'hdr10plus-out.json'
        # Extract with hdr10plus_tool.
        run(HDR10PLUS, 'extract', '-i', raw, '-o', extracted)
        # Read the average light value of each picture.
        values = [item['LuminanceParameters']['AverageRGB'] for item in json.loads(extracted.read_text())['SceneInfo']]
        # First clip's 100 pictures, then the second clip from picture 13 (values 6000 plus).
        self.assertEqual(values, [1000 + i for i in range(PICTURES)] + [6000 + i for i in range(12, PICTURES)])
        # Pictures equal.
        self.check_pictures(output, chosen)

    # Scenario: data that cannot be copied (a second video layer, Dolby Vision, a message that changes partway) makes the section start at the keyframe 12 frames early and says why. A failure means unsupported data is silently lost or the output is not exact.
    def test_data_that_cannot_be_copied_starts_at_the_keyframe_and_says_why(self):
        # Each case describes data that cannot be copied.
        cases = {
            # (A second video layer cannot be put in a file here: MKVToolNix drops it. carried_data is tested alone.)
            'unit type 48': lambda n, key: ([bytes([48 << 1, 1, 0x80])] if n == 14 else [], []),
            'Dolby Vision': lambda n, key: ([], [bytes([63 << 1, 1, 0x80])] if n == 14 else []),
            'changes partway': lambda n, key: ([sei(39, orientation())] if n == 11 else [], []),
        }
        # For each case.
        for name, extra in cases.items():
            # Report each.
            with self.subTest(name=name):
                # Two clips with the data.
                clips = [self.clip(f'refused-{n}', decorated(self.plain(n), extra)) for n in range(2)]
                # Join.
                chosen, text = self.join(clips, f'refused-{name[:6]}.mkv')
                # The text names the reason.
                self.assertIn('Dolby Vision' if name.startswith('Dolby') else 'cannot be copied', text)
                # And the case.
                self.assertIn(name, text)
                # And the early start.
                self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
                # Pictures equal the source from the keyframe.
                self.check_pictures(self.folder / f'refused-{name[:6]}.mkv', [(clips[0], None, None),
                                                                              (clips[1], 1, None)])

    # Scenario: lasting message types the copy does not know (142 and 150) make the section start at the keyframe and say so. A failure means unknown data is lost silently (#171).
    def test_a_lasting_message_that_is_not_carried_starts_at_the_keyframe_and_says_so(self):
        # Colour remapping (142) and 360-degree projection (150) on every keyframe would be silently lost (#171).
        # Add them on each keyframe.
        def extra(number, key):
            # Return before and after lists.
            return ([sei(39, (142, b'\x01\x02'), (150, b'\x03'))] if key else [], [])
        # Two clips.
        clips = [self.clip(f'unknown-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # Join.
        chosen, text = self.join(clips, 'unknown.mkv')
        # The text says cannot be copied.
        self.assertIn('cannot be copied', text)
        # It names type 142.
        self.assertIn('message type 142', text)
        # It names type 150.
        self.assertIn('message type 150', text)
        # And the early start.
        self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
        # Pictures equal.
        self.check_pictures(self.folder / 'unknown.mkv', [(clips[0], None, None), (clips[1], 1, None)])

    # Scenario: if the copied data differs from the source, the check catches it and the section starts at the keyframe. A failure means a wrong copy passes as good.
    def test_a_copy_that_differs_from_the_source_is_caught_and_starts_at_the_keyframe(self):
        # Add a caption to every picture.
        def extra(number, key):
            # Return before and after lists.
            return [caption(number)], []
        # Two clips.
        clips = [self.clip(f'caught-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # The real function kept to call.
        real = lossless.copied_units

        # A replacement that returns nothing while a flag is on.
        def dropped(units):
            # The copy is made from this, and read back as made, but the section check reads the source itself.
            # Return empty when switched on, else the real answer.
            return real(units)[:0] if getattr(dropped, 'on', False) else real(units)

        # The real copy function.
        real_copy = lossless.copy_picture_metadata

        # A wrapper that switches the fault on only while the copy runs.
        def damaged(path, found):
            # Switch on.
            dropped.on = True
            # Run the real copy.
            try:
                # Return its result.
                return real_copy(path, found)
            finally:
                # Switch off again.
                dropped.on = False
        # Run the join with both replaced.
        with patch.object(lossless, 'copied_units', dropped), patch.object(lossless, 'copy_picture_metadata', damaged):
            # Join.
            chosen, text = self.join(clips, 'caught.mkv')
        # The text says the copy is not the source.
        self.assertIn('is not the source', text)
        # And the early start.
        self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
        # Pictures equal.
        self.check_pictures(self.folder / 'caught.mkv', [(clips[0], None, None), (clips[1], 1, None)])

    # Helper (not a test): a decorator makes it skip itself when dovi_tool or hdr10plus_tool is missing. NOTE: skipUnless on a helper method, which works only because the tests call it.
    @unittest.skipUnless(DOVI and HDR10PLUS, 'dovi_tool is not installed')
    # Helper definition: two MKV clips with Dolby Vision RPU data (and the same two as MP4).
    def dolby_clips(self, name, profile, shots=True):
        """Two MKV clips of generated HDR10 pictures with a Dolby Vision RPU on every picture (a different one for each
        shot, if shots), and the same two as MP4 with their configuration record kept."""
        # MKV clips.
        clips = []
        # For each seed.
        for seed in range(2):
            # Where the plain stream goes.
            plain = self.folder / f'{name}-{seed}.hevc'
            # Write 10-bit HDR10 pictures.
            write(plain, self.plain(seed, 'yuv420p10le', ':colorprim=bt2020:transfer=smpte2084:'
                                    'colormatrix=bt2020nc:hdr10=1'))
            # Build the HDR10+ configuration for the test pictures.
            config = {'cm_version': 'V29', 'length': PICTURES, 'level6': {
                'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 1,
                'max_content_light_level': 1000 + seed, 'max_frame_average_light_level': 400}, 'profile': profile}
            # With shots.
            if shots:
                # Different level 1 data for each 10-picture shot.
                config['shots'] = [{'start': n * 10, 'duration': 10, 'metadata_blocks': [{'Level1': {
                    'min_pq': n * 5, 'max_pq': 2000 + n * 100 + seed, 'avg_pq': 800 + n}}]} for n in range(10)]
            # JSON path.
            generated = self.folder / f'{name}-{seed}.json'
            # Write settings.
            generated.write_text(json.dumps(config))
            # RPU file path.
            rpu = self.folder / f'{name}-{seed}.bin'
            # Generate the RPU file.
            run(DOVI, 'generate', '-j', generated, '-o', rpu)
            # Injected path.
            injected = self.folder / f'{name}-{seed}-injected.hevc'
            # Add the RPU data to the stream.
            run(DOVI, 'inject-rpu', '-i', plain, '--rpu-in', rpu, '-o', injected)
            # Make a clip.
            clips.append(self.clip(f'{name}-{seed}', split(injected.read_bytes())))
        # MP4 copies.
        quicktime = []
        # For each clip (number is unused; NOTE).
        for number, clip in enumerate(clips):
            # MP4 path.
            made = clip.with_suffix('.mp4')
            # Copy into MP4 keeping the hvc1 tag; -strict unofficial is needed for this copy (reason not recorded).
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', '-tag:v', 'hvc1', '-strict',
                'unofficial', made)
            # Remember it.
            quicktime.append(made)
        # Return MKV and MP4 lists.
        return clips, quicktime

    # Helper: the Dolby Vision configuration record of the first video stream.
    def record(self, path):
        # Ask ffprobe for the stream side data.
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-show_entries', 'stream_side_data', '-of', 'json', path))
        # Keep only configuration records.
        return [item for item in listing['streams'][0].get('side_data_list', [])
                if item.get('side_data_type') == 'DOVI configuration record']

    # Helper: join the clips, check pictures, messages, one RPU per picture, the profile, and that dovi_tool reads RPU data from the output.
    def check_dolby(self, clips, output, expect_profile):
        # Join.
        chosen, text = self.join(clips, output)
        # Exact once.
        self.exact(text, 1)
        # Output file.
        found = self.folder / output
        # Pictures equal.
        self.check_pictures(found, chosen)
        # Messages equal.
        self.check_messages(found, chosen)
        # Type 62 units on each picture.
        rpus = [[item for item in picture if item[1] == 62] for picture in self.messages(found)]
        # 100 + 100 - 12 pictures.
        self.assertEqual(len(rpus), PICTURES * 2 - 12)
        # Exactly one RPU on each.
        self.assertTrue(all(len(item) == 1 for item in rpus))
        # The configuration record survives, and the independent reader finds the data in the finished file.
        # The configuration record.
        records = self.record(found)
        # The profile is the expected one.
        self.assertEqual([item['dv_profile'] for item in records], [expect_profile])
        # Raw stream path.
        raw = self.folder / f'{output}.hevc'
        # Convert to Annex B.
        raw.write_bytes(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', found, '-map', '0:v:0', '-c', 'copy',
                            '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'))
        # RPU file path.
        extracted = self.folder / f'{output}.bin'
        # Extract the RPU data.
        run(DOVI, 'extract-rpu', '-i', raw, '-o', extracted)
        # Non-empty.
        self.assertGreater(extracted.stat().st_size, 0)

    # Scenario: Dolby Vision copy is on by default and, switched off, the section starts early with a Dolby Vision message. A failure means the switch does nothing or the default changed.
    def test_dolby_vision_is_refused_with_the_copy_switched_off_and_not_by_default(self):
        # The default is on.
        self.assertTrue(lossless.DOLBY_COPY)
        # Make clips.
        clips, _ = self.dolby_clips('dv-off', '8.1')
        # Switch the copy off.
        with patch.object(lossless, 'DOLBY_COPY', False):
            # Join.
            _, text = self.join(clips, 'dv-off.mkv')
        # Not exact.
        self.assertNotIn('the re-compressed pictures match', text)
        # The text mentions Dolby Vision.
        self.assertIn('Dolby Vision', text)

    # Scenario: Dolby Vision profile 8.1 with a different RPU per shot starts exactly in MKV, MP4 and MOV outputs. A failure means a profile 8 join is not exact.
    def test_dolby_vision_8_with_a_different_rpu_for_each_shot_starts_exactly_in_every_output(self):
        # Clips.
        clips, quicktime = self.dolby_clips('dv8', '8.1')
        # MKV to MKV.
        self.check_dolby(clips, 'dv8.mkv', 8)
        # MP4 to MP4.
        self.check_dolby(quicktime, 'dv8.mp4', 8)
        # MP4 to MOV.
        self.check_dolby(quicktime, 'dv8.mov', 8)
        # MKV to MOV.
        self.check_dolby(clips, 'dv8-from-mkv.mov', 8)

    # Scenario: Dolby Vision profile 5 starts exactly in MKV and MOV. A failure means a profile 5 join is not exact.
    def test_dolby_vision_5_starts_exactly(self):
        # Clips without shots.
        clips, quicktime = self.dolby_clips('dv5', '5', shots=False)
        # MKV.
        self.check_dolby(clips, 'dv5.mkv', 5)
        # MOV.
        self.check_dolby(quicktime, 'dv5.mov', 5)

    # Scenario: a whole join of two MOV files keeps the Dolby Vision record. A failure means the record is dropped.
    def test_a_whole_join_keeps_the_dolby_vision_record_in_mov(self):
        # MP4 clips.
        _, quicktime = self.dolby_clips('dvw', '8.1')
        # Join whole.
        sections_joined([(quicktime[0], None, None), (quicktime[1], None, None)], self.folder / 'dvw.mov')
        # Profile 8.
        self.assertEqual([item['dv_profile'] for item in self.record(self.folder / 'dvw.mov')], [8])


# Unit tests of the SEI read and write functions in lossless (no media files).
class UnitTests(unittest.TestCase):
    # Scenario: messages built and read back are equal, including escaping and long payloads. A failure means a message is changed by a round trip.
    def test_messages_survive_being_taken_apart_and_rebuilt(self):
        # A payload with a run of zeros that needs emulation prevention, and a long one that needs a two-part size.
        # A payload with a run of zeros.
        payload = bytes([0, 0, 1, 0, 0, 3, 0, 0, 0, 9])
        # Build a unit with it and a 300 byte payload.
        built = lossless.sei_unit(39, [(4, payload), (137, b'\xff' * 300)])
        # Read the messages back; they are equal.
        self.assertEqual(lossless.sei_messages(built), [(4, payload), (137, b'\xff' * 300)])
        # No start code is in the unit.
        self.assertNotIn(b'\x00\x00\x01', built)
        # An empty list gives no unit.
        self.assertIsNone(lossless.sei_unit(39, []))

    # Scenario: broken messages are refused with ValueError. A failure means a damaged unit is read as good.
    def test_unreadable_messages_are_refused(self):
        # A message that is too short and one without its trailing bit.
        for broken in (bytes([39 << 1, 1, 4, 9, 1, 0x80]), bytes([39 << 1, 1, 4, 1, 1, 0x00])):
            # ValueError is expected.
            with self.assertRaises(ValueError):
                # Read the broken unit.
                lossless.sei_messages(broken)

    # Scenario: only messages about the old data (timing) are left out. A failure means timing is copied or real data is dropped.
    def test_only_messages_about_the_old_data_are_left_out(self):
        # A timing-only unit.
        timing = sei(39, (1, b'\x01'))
        # A unit with timing and a caption.
        both = sei(39, (1, b'\x01'), (4, b'\xb5\x01'))
        # Copy a timing-only unit, a mixed unit, a suffix message of type 132 and a unit of type 62.
        kept = lossless.copied_units([timing, both, sei(40, (132, b'\x01\x02')), bytes([62 << 1, 1, 7])])
        # Exactly two units are kept: the first placed before the slices and the second after them.
        self.assertEqual([place for place, _ in kept], ['before', 'after'])
        # The first has only the caption.
        self.assertEqual(lossless.sei_messages(kept[0][1]), [(4, b'\xb5\x01')])
        # The signature lists it.
        self.assertEqual(lossless.signature([both]), [('before', 4, 'b501')])

    # Scenario: unknown message types are reported and some kinds are skipped. A failure means unknown data is missed.
    def test_unknown_kinds_and_skipped_kinds(self):
        # Only type 142 is unknown.
        self.assertEqual(lossless.unknown_data([sei(39, (142, b'\x01'), (4, b'\x01'), (137, b'\x01'), (139, b'\x01'))]),
                         {'a video message (message type 142)'})
        # These kinds are skipped.
        for kind in (128, 131, 134, 139, 145, 146):
            # Each gives nothing.
            self.assertEqual(lossless.copied_units([sei(39, (kind, b'\x01'))]), [])

    # Scenario: a copied unit uses temporal layer 1 (the first). A failure means a layer id is carried wrongly.
    def test_a_copied_unit_takes_the_first_temporal_layer(self):
        # A prefix SEI and a Dolby Vision unit, with layer ids 3 and 4.
        copied = lossless.copied_units([bytes([39 << 1, 3]) + sei(39, (4, b'\xb5\x01'))[2:], bytes([62 << 1, 4, 7])])
        # Both come out with the byte 1.
        self.assertEqual([unit[1] for _, unit in copied], [1, 1])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
