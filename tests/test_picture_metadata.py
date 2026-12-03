# Check that re-compressed pictures keep the data their source pictures carry (docs/plans/exact-starts.md 4.3.3, P12).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Package P12 of docs/plans/run-plan.md, made with the worker's own join on generated clips.

The clips are made here: x265 pictures with B-frames, then messages put in by this file's own small writer
(captions, time codes, HDR details, orientation, a second layer and so on) or by `hdr10plus_tool` and `dovi_tool`,
which are also the independent readers where they exist. Nothing is played. There are no real HDR10+ or Dolby
Vision recordings among them. The media tests need FFmpeg with x265 and MKVToolNix and are skipped without them.
"""
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lossless
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import READY, pictures, run, sections_joined, decoding_complaints

HDR10PLUS, DOVI = shutil.which('hdr10plus_tool'), shutil.which('dovi_tool')
KEYFRAME_EVERY, PICTURES = 25, 100


def escaped(body):
    out, zeros = bytearray(), 0
    for byte in body:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def sei(kind, *messages):
    """An SEI unit (prefix 39, suffix 40) of [(message type, payload)]."""
    body = b''.join(bytes([m]) + bytes([len(p)]) + p for m, p in messages)
    return bytes([kind << 1, 1]) + escaped(body + b'\x80')


def split(data):
    return [u for u in (part.rstrip(b'\x00') for part in re.split(rb'\x00\x00\x01', data)[1:]) if u]


def group(units):
    """Units by picture, in the order stored (own reader: types below 32 are slices)."""
    pictures_, seen = [], False
    for unit in units:
        kind = (unit[0] >> 1) & 0x3f
        opens = kind in (32, 33, 34, 35, 39) or 41 <= kind <= 44 or 48 <= kind <= 55
        if not pictures_ or (seen and (opens or kind < 32 and unit[2] & 0x80)):
            pictures_.append([])
            seen = False
        pictures_[-1].append(unit)
        seen = seen or kind < 32
    return pictures_


def annex_b(path, extra=()):
    return split(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-c', 'copy', '-bsf:v',
                     'hevc_mp4toannexb', *extra, '-f', 'hevc', '-'))


def write(path, units):
    Path(path).write_bytes(b''.join(b'\x00\x00\x00\x01' + unit for unit in units))


def decorated(units, make_extra):
    """Put messages into each picture of an Annex B stream. make_extra(number, key) returns (prefix units, suffix
    units, slice rewriter or None) for the picture."""
    out = []
    for number, picture in enumerate(group(units)):
        slices = [u for u in picture if (u[0] >> 1) & 0x3f < 32]
        key = 16 <= (slices[0][0] >> 1) & 0x3f <= 21
        before, after = make_extra(number, key)
        first = picture.index(slices[0])
        last = len(picture) - 1 - picture[::-1].index(slices[-1])
        out += picture[:first] + before + picture[first:last + 1] + after + picture[last + 1:]
    return out


def caption(number):
    return sei(39, (4, b'\xb5\x00\x31GA94\x03' + number.to_bytes(2, 'big') + bytes([0, 0, 1])))


def timecode(number):
    return sei(39, (136, bytes([0x40 | (number // 25 % 60), 0x80 | (number % 25), 0, 0])))


def mastering():
    return (137, bytes(range(20, 44)))


def lightlevels():
    return (144, bytes([3, 232, 1, 144]))


def orientation():
    return (47, bytes([0x08, 0x00, 0x00]))


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class MetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.count = 0

    def plain(self, seed, pixels='yuv420p', extra=''):
        """The Annex B units of an open-GOP HEVC clip: PICTURES pictures, a keyframe every KEYFRAME_EVERY."""
        path = self.folder / f'plain-{seed}-{pixels}.hevc'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
            f'testsrc2=s=320x180:r=25:d=4,hue=h={seed * 67 % 360}', '-vf', f'format={pixels}', '-c:v', 'libx265',
            '-x265-params', 'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1:repeat-headers=1'
            + extra, '-f', 'hevc', path)
        return split(path.read_bytes())

    def clip(self, name, units, sound=True, container='.mkv'):
        """A file from Annex B units, made by MKVToolNix so that its picture times are right, with AAC beside."""
        self.__class__.count += 1
        base = self.folder / f'clip-{self.count}-{name}'
        raw = base.with_suffix('.hevc')
        write(raw, units)
        video = base.with_name(base.name + '-video.mkv')
        run('mkvmerge', '-q', '-o', video, '--default-duration', '0:25fps', raw)
        output = base.with_suffix(container)
        command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', video]
        if sound:
            command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={self.count}:d=4', '-map', '0:v', '-map',
                        '1:a', '-c:a', 'aac', '-aac_pns', '0', '-ac', '1']
        else:
            command += ['-map', '0:v']
        run(*command, '-c:v', 'copy', *(('-tag:v', 'hvc1') if container != '.mkv' else ()), '-fflags', '+bitexact',
            output)
        return output

    def join(self, clips, output, **job):
        chosen = [(clips[0], None, None), (clips[1], 13, None)]
        return chosen, sections_joined(chosen, self.folder / output, job or None)

    def messages(self, path):
        """[[(place, type, payload)]] of the non-timing messages of each picture, in the order shown. The packets are
        read from the file itself, since a converter to Annex B adds the setup data's own messages."""
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-show_packets', '-show_data', '-show_entries', 'packet=pts_time,data', '-of', 'json',
                                 path))['packets']
        shown = []
        for packet in listing:
            data = bytes.fromhex(''.join(re.findall(r'^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)', packet['data'], re.M))
                                 .replace(' ', ''))
            found, position = [], 0
            while position < len(data):
                size = int.from_bytes(data[position:position + 4], 'big')
                unit = data[position + 4:position + 4 + size]
                position += 4 + size
                kind = (unit[0] >> 1) & 0x3f
                if kind in (39, 40):
                    for message, payload in lossless.sei_messages(unit):
                        if message not in lossless.SKIPPED_SEI:
                            found.append((kind, message, payload.hex()))
                elif kind == 62:
                    found.append((kind, 62, unit.hex()))
            shown.append((Fraction(packet['pts_time']), sorted(found)))
        return [found for _, found in sorted(shown, key=lambda item: item[0])]

    def check_pictures(self, output, chosen):
        found = pictures(output, 'yuv420p')
        wanted = []
        for source, start, _ in chosen:
            every = pictures(source, 'yuv420p')
            wanted += every[(start or 1) - 1:]
        self.assertEqual([h for _, h in found], [h for _, h in wanted])
        self.assertEqual(decoding_complaints(output), '')

    def check_messages(self, output, chosen):
        """The messages of every output picture equal the source picture's (the section's first holds the keyframe's
        lasting messages on top, so those are added to the expectation)."""
        found = self.messages(output)
        wanted, lasting = [], {}
        for number, (source, start, _) in enumerate(chosen):
            every = self.messages(source)
            first = (start or 1) - 1
            section = [list(item) for item in every[first:]]
            if first % KEYFRAME_EVERY:
                key = every[first - first % KEYFRAME_EVERY]
                own = {kind for _, kind, _ in section[0]}
                section[0] += [item for item in key if item[1] in lossless.LASTING_SEI and item[1] not in own]
            wanted += [sorted(item) for item in section]
        self.assertEqual(len(found), len(wanted))
        self.assertEqual(found, wanted)

    def exact(self, text, count):
        self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), count,
                         text[-3000:])
        self.assertNotIn('could not be checked', text)

    def test_captions_time_codes_and_hdr_details_are_copied(self):
        def extra(number, key):
            before = [caption(number), timecode(number)]
            after = [sei(40, (4, b'\xb5\x00\x31GA94\x04' + number.to_bytes(2, 'big')))]
            if key:
                before.insert(0, sei(39, mastering(), lightlevels(), orientation()))
            return before, after
        clips = [self.clip(f'details-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        # The source really has them, and the check reads them.
        self.assertTrue(all(any(item[1] in (4, 136, 137, 144, 47) for item in picture)
                            for picture in self.messages(clips[0])[:3]))
        chosen, text = self.join(clips, 'details.mkv')
        self.exact(text, 1)
        output = self.folder / 'details.mkv'
        self.check_pictures(output, chosen)
        self.check_messages(output, chosen)
        # The first new picture holds the lasting messages the keyframe set.
        first = self.messages(output)[PICTURES]
        self.assertTrue({137, 144, 47} <= {kind for _, kind, _ in first})
        # Timing hints written by the encoder are not copied.
        self.assertFalse({1, 0, 132} & {kind for picture in self.messages(output) for _, kind, _ in picture})

    def test_mp4_and_mov_outputs_keep_the_data_too(self):
        def extra(number, key):
            return ([sei(39, mastering(), lightlevels())] if key else []) + [caption(number)], []
        clips = [self.clip(f'mp4-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        for extension in ('mp4', 'mov'):
            with self.subTest(output=extension):
                chosen, text = self.join(clips, f'out.{extension}')
                self.exact(text, 1)
                output = self.folder / f'out.{extension}'
                self.check_pictures(output, chosen)
                self.check_messages(output, chosen)

    def test_a_message_the_first_picture_has_itself_is_not_doubled(self):
        def extra(number, key):
            before = [sei(39, lightlevels())] if key else []
            # Picture 12 (the section's first) carries its own, different, light levels.
            if number == 12 or number == 13:
                before.append(sei(39, (144, bytes([1, 2, 3, 4]))))
            return before, []
        clips = [self.clip(f'own-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        chosen, text = self.join(clips, 'own.mkv')
        self.exact(text, 1)
        self.check_messages(self.folder / 'own.mkv', chosen)

    def test_hdr10_mastering_and_light_levels_on_every_keyframe(self):
        extra = (':colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:max-cll=1000,400:'
                 'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')
        clips = [self.clip(f'hdr-{n}', self.plain(n, 'yuv420p10le', extra)) for n in range(2)]
        chosen, text = self.join(clips, 'hdr.mkv')
        self.exact(text, 1)
        output = self.folder / 'hdr.mkv'
        found = pictures(output, 'yuv420p10le')
        wanted = pictures(clips[0], 'yuv420p10le') + pictures(clips[1], 'yuv420p10le')[12:]
        self.assertEqual([h for _, h in found], [h for _, h in wanted])
        self.check_messages(output, chosen)
        # An independent reader: FFmpeg's decoder reports the same details on the first re-compressed picture.
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-read_intervals', f'{PICTURES / 25}%+#1', '-show_frames', '-show_entries',
                                 'frame=side_data_list', '-of', 'json', output))
        names = [entry.get('side_data_type') for entry in listing['frames'][0].get('side_data_list', [])]
        self.assertIn('Mastering display metadata', names)
        self.assertIn('Content light level metadata', names)

    @unittest.skipUnless(HDR10PLUS, 'hdr10plus_tool is not installed')
    def test_hdr10_plus_is_equal_per_picture_as_hdr10plus_tool_reads_it(self):
        def scene(i, seed):
            return {'BezierCurveData': {'Anchors': [100, 200, 300, 400, 500, 600, 700, 800, 900], 'KneePointX': 0,
                                        'KneePointY': 0},
                    'LuminanceParameters': {'AverageRGB': 1000 + i + seed * 5000, 'LuminanceDistributions': {
                        'DistributionIndex': [1, 5, 10, 25, 50, 75, 90, 95, 99],
                        'DistributionValues': [100, 200, 300, 400, 500, 600, 700, 800, 900 + i % 50]},
                        'MaxScl': [1000, 1000, 1000]},
                    'NumberOfWindows': 1, 'TargetedSystemDisplayMaximumLuminance': 400, 'SceneFrameIndex': i,
                    'SceneId': i, 'SequenceFrameIndex': 0}
        clips = []
        for seed in range(2):
            plain = self.folder / f'hp-{seed}.hevc'
            write(plain, self.plain(seed, 'yuv420p10le', ':colorprim=bt2020:transfer=smpte2084:'
                                    'colormatrix=bt2020nc:hdr10=1'))
            description = self.folder / f'hp-{seed}.json'
            description.write_text(json.dumps({
                'JSONInfo': {'HDR10plusProfile': 'B', 'Version': '1.0'},
                'SceneInfo': [scene(i, seed) for i in range(PICTURES)],
                'SceneInfoSummary': {'SceneFirstFrameIndex': list(range(PICTURES)),
                                     'SceneFrameNumbers': [1] * PICTURES},
                'ToolInfo': {'Tool': 'test', 'Version': '1'}}))
            injected = self.folder / f'hp-{seed}-injected.hevc'
            run(HDR10PLUS, 'inject', '-i', plain, '-j', description, '-o', injected)
            clips.append(self.clip(f'hdr10plus-{seed}', split(injected.read_bytes())))
        chosen, text = self.join(clips, 'hdr10plus.mkv')
        self.exact(text, 1)
        output = self.folder / 'hdr10plus.mkv'
        raw = self.folder / 'hdr10plus-out.hevc'
        raw.write_bytes(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', output, '-map', '0:v:0', '-c', 'copy',
                            '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'))
        extracted = self.folder / 'hdr10plus-out.json'
        run(HDR10PLUS, 'extract', '-i', raw, '-o', extracted)
        values = [item['LuminanceParameters']['AverageRGB'] for item in json.loads(extracted.read_text())['SceneInfo']]
        self.assertEqual(values, [1000 + i for i in range(PICTURES)] + [6000 + i for i in range(12, PICTURES)])
        self.check_pictures(output, chosen)

    def test_data_that_cannot_be_copied_starts_at_the_keyframe_and_says_why(self):
        cases = {
            # (A second video layer cannot be put in a file here: MKVToolNix drops it. carried_data is tested alone.)
            'unit type 48': lambda n, key: ([bytes([48 << 1, 1, 0x80])] if n == 14 else [], []),
            'Dolby Vision': lambda n, key: ([], [bytes([63 << 1, 1, 0x80])] if n == 14 else []),
            'changes partway': lambda n, key: ([sei(39, orientation())] if n == 11 else [], []),
        }
        for name, extra in cases.items():
            with self.subTest(name=name):
                clips = [self.clip(f'refused-{n}', decorated(self.plain(n), extra)) for n in range(2)]
                chosen, text = self.join(clips, f'refused-{name[:6]}.mkv')
                self.assertIn('Dolby Vision' if name.startswith('Dolby') else 'cannot be copied', text)
                self.assertIn(name, text)
                self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
                self.check_pictures(self.folder / f'refused-{name[:6]}.mkv', [(clips[0], None, None),
                                                                              (clips[1], 1, None)])

    def test_a_lasting_message_that_is_not_carried_starts_at_the_keyframe_and_says_so(self):
        # Colour remapping (142) and 360-degree projection (150) on every keyframe would be silently lost (#171).
        def extra(number, key):
            return ([sei(39, (142, b'\x01\x02'), (150, b'\x03'))] if key else [], [])
        clips = [self.clip(f'unknown-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        chosen, text = self.join(clips, 'unknown.mkv')
        self.assertIn('cannot be copied', text)
        self.assertIn('message type 142', text)
        self.assertIn('message type 150', text)
        self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
        self.check_pictures(self.folder / 'unknown.mkv', [(clips[0], None, None), (clips[1], 1, None)])

    def test_a_copy_that_differs_from_the_source_is_caught_and_starts_at_the_keyframe(self):
        def extra(number, key):
            return [caption(number)], []
        clips = [self.clip(f'caught-{n}', decorated(self.plain(n), extra)) for n in range(2)]
        real = lossless.copied_units

        def dropped(units):
            # The copy is made from this, and read back as made, but the section check reads the source itself.
            return real(units)[:0] if getattr(dropped, 'on', False) else real(units)

        real_copy = lossless.copy_picture_metadata

        def damaged(path, found):
            dropped.on = True
            try:
                return real_copy(path, found)
            finally:
                dropped.on = False
        with patch.object(lossless, 'copied_units', dropped), patch.object(lossless, 'copy_picture_metadata', damaged):
            chosen, text = self.join(clips, 'caught.mkv')
        self.assertIn('is not the source', text)
        self.assertIn('so it starts 12 frame(s) early, at keyframe 1.', text)
        self.check_pictures(self.folder / 'caught.mkv', [(clips[0], None, None), (clips[1], 1, None)])

    @unittest.skipUnless(DOVI and HDR10PLUS, 'dovi_tool is not installed')
    def dolby_clips(self, name, profile, shots=True):
        """Two MKV clips of generated HDR10 pictures with a Dolby Vision RPU on every picture (a different one for each
        shot, if shots), and the same two as MP4 with their configuration record kept."""
        clips = []
        for seed in range(2):
            plain = self.folder / f'{name}-{seed}.hevc'
            write(plain, self.plain(seed, 'yuv420p10le', ':colorprim=bt2020:transfer=smpte2084:'
                                    'colormatrix=bt2020nc:hdr10=1'))
            config = {'cm_version': 'V29', 'length': PICTURES, 'level6': {
                'max_display_mastering_luminance': 1000, 'min_display_mastering_luminance': 1,
                'max_content_light_level': 1000 + seed, 'max_frame_average_light_level': 400}, 'profile': profile}
            if shots:
                config['shots'] = [{'start': n * 10, 'duration': 10, 'metadata_blocks': [{'Level1': {
                    'min_pq': n * 5, 'max_pq': 2000 + n * 100 + seed, 'avg_pq': 800 + n}}]} for n in range(10)]
            generated = self.folder / f'{name}-{seed}.json'
            generated.write_text(json.dumps(config))
            rpu = self.folder / f'{name}-{seed}.bin'
            run(DOVI, 'generate', '-j', generated, '-o', rpu)
            injected = self.folder / f'{name}-{seed}-injected.hevc'
            run(DOVI, 'inject-rpu', '-i', plain, '--rpu-in', rpu, '-o', injected)
            clips.append(self.clip(f'{name}-{seed}', split(injected.read_bytes())))
        quicktime = []
        for number, clip in enumerate(clips):
            made = clip.with_suffix('.mp4')
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', '-tag:v', 'hvc1', '-strict',
                'unofficial', made)
            quicktime.append(made)
        return clips, quicktime

    def record(self, path):
        listing = json.loads(run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-select_streams', 'v:0',
                                 '-show_entries', 'stream_side_data', '-of', 'json', path))
        return [item for item in listing['streams'][0].get('side_data_list', [])
                if item.get('side_data_type') == 'DOVI configuration record']

    def check_dolby(self, clips, output, expect_profile):
        chosen, text = self.join(clips, output)
        self.exact(text, 1)
        found = self.folder / output
        self.check_pictures(found, chosen)
        self.check_messages(found, chosen)
        rpus = [[item for item in picture if item[1] == 62] for picture in self.messages(found)]
        self.assertEqual(len(rpus), PICTURES * 2 - 12)
        self.assertTrue(all(len(item) == 1 for item in rpus))
        # The configuration record survives, and the independent reader finds the data in the finished file.
        records = self.record(found)
        self.assertEqual([item['dv_profile'] for item in records], [expect_profile])
        raw = self.folder / f'{output}.hevc'
        raw.write_bytes(run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', found, '-map', '0:v:0', '-c', 'copy',
                            '-bsf:v', 'hevc_mp4toannexb', '-f', 'hevc', '-'))
        extracted = self.folder / f'{output}.bin'
        run(DOVI, 'extract-rpu', '-i', raw, '-o', extracted)
        self.assertGreater(extracted.stat().st_size, 0)

    def test_dolby_vision_is_refused_with_the_copy_switched_off_and_not_by_default(self):
        self.assertTrue(lossless.DOLBY_COPY)
        clips, _ = self.dolby_clips('dv-off', '8.1')
        with patch.object(lossless, 'DOLBY_COPY', False):
            _, text = self.join(clips, 'dv-off.mkv')
        self.assertNotIn('the re-compressed pictures match', text)
        self.assertIn('Dolby Vision', text)

    def test_dolby_vision_8_with_a_different_rpu_for_each_shot_starts_exactly_in_every_output(self):
        clips, quicktime = self.dolby_clips('dv8', '8.1')
        self.check_dolby(clips, 'dv8.mkv', 8)
        self.check_dolby(quicktime, 'dv8.mp4', 8)
        self.check_dolby(quicktime, 'dv8.mov', 8)
        self.check_dolby(clips, 'dv8-from-mkv.mov', 8)

    def test_dolby_vision_5_starts_exactly(self):
        clips, quicktime = self.dolby_clips('dv5', '5', shots=False)
        self.check_dolby(clips, 'dv5.mkv', 5)
        self.check_dolby(quicktime, 'dv5.mov', 5)

    def test_a_whole_join_keeps_the_dolby_vision_record_in_mov(self):
        _, quicktime = self.dolby_clips('dvw', '8.1')
        sections_joined([(quicktime[0], None, None), (quicktime[1], None, None)], self.folder / 'dvw.mov')
        self.assertEqual([item['dv_profile'] for item in self.record(self.folder / 'dvw.mov')], [8])


class UnitTests(unittest.TestCase):
    def test_messages_survive_being_taken_apart_and_rebuilt(self):
        # A payload with a run of zeros that needs emulation prevention, and a long one that needs a two-part size.
        payload = bytes([0, 0, 1, 0, 0, 3, 0, 0, 0, 9])
        built = lossless.sei_unit(39, [(4, payload), (137, b'\xff' * 300)])
        self.assertEqual(lossless.sei_messages(built), [(4, payload), (137, b'\xff' * 300)])
        self.assertNotIn(b'\x00\x00\x01', built)
        self.assertIsNone(lossless.sei_unit(39, []))

    def test_unreadable_messages_are_refused(self):
        for broken in (bytes([39 << 1, 1, 4, 9, 1, 0x80]), bytes([39 << 1, 1, 4, 1, 1, 0x00])):
            with self.assertRaises(ValueError):
                lossless.sei_messages(broken)

    def test_only_messages_about_the_old_data_are_left_out(self):
        timing = sei(39, (1, b'\x01'))
        both = sei(39, (1, b'\x01'), (4, b'\xb5\x01'))
        kept = lossless.copied_units([timing, both, sei(40, (132, b'\x01\x02')), bytes([62 << 1, 1, 7])])
        self.assertEqual([place for place, _ in kept], ['before', 'after'])
        self.assertEqual(lossless.sei_messages(kept[0][1]), [(4, b'\xb5\x01')])
        self.assertEqual(lossless.signature([both]), [('before', 4, 'b501')])

    def test_unknown_kinds_and_skipped_kinds(self):
        self.assertEqual(lossless.unknown_data([sei(39, (142, b'\x01'), (4, b'\x01'), (137, b'\x01'), (139, b'\x01'))]),
                         {'a video message (message type 142)'})
        for kind in (128, 131, 134, 139, 145, 146):
            self.assertEqual(lossless.copied_units([sei(39, (kind, b'\x01'))]), [])

    def test_a_copied_unit_takes_the_first_temporal_layer(self):
        copied = lossless.copied_units([bytes([39 << 1, 3]) + sei(39, (4, b'\xb5\x01'))[2:], bytes([62 << 1, 4, 7])])
        self.assertEqual([unit[1] for _, unit in copied], [1, 1])


if __name__ == '__main__':
    unittest.main()
