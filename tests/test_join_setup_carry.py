# Joins of clips whose video setup data changes inside the video (D-642): every picture of the joined file is decoded
# and compared with each clip decoded on its own, because the join's packet check decodes nothing.
# Copyright © 2026 MWBM Partners. All rights reserved.

import contextlib
import io
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import media_fixtures as media
import remux_helper as worker
from test_join_passes import FFMPEG, READY, decoded, ffmpeg_route

# For each codec: the encoder and its options, the annex B filter, how a unit's type is read, the parameter set types,
# the picture set type, the types of a keyframe picture and of other pictures, and a filler unit's first byte.
CODECS = {
    'hevc': dict(encoder=['libx265', '-preset', 'ultrafast', '-x265-params'],
                 options='keyint=25:min-keyint=25:scenecut=0:bframes=0:log-level=error', other=':cbqpoffs=6:crqpoffs=6',
                 bsf='hevc_mp4toannexb', raw='hevc', kind=lambda byte: (byte >> 1) & 0x3f, sets=(32, 33, 34), pps=34,
                 key=(19, 20, 21), inter=(0, 1), filler=38 << 1),
    'h264': dict(encoder=['libx264', '-preset', 'ultrafast', '-x264-params'],
                 options='keyint=25:min-keyint=25:scenecut=0:bframes=0:log-level=error', other=':chroma-qp-offset=6',
                 bsf='h264_mp4toannexb', raw='h264', kind=lambda byte: byte & 0x1f, sets=(7, 8), pps=8,
                 key=(5,), inter=(1,), filler=12),
}


def encode(path, codec, number, extra='', sound=False):
    known = CODECS[codec]
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s=320x180:r=25:d=3,hue=h={number * 67 % 360}']
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={number + 3}:d=3', '-c:a', 'ac3', '-b:a', '96k']
    media.run(*command, '-c:v', *known['encoder'], known['options'] + extra, '-pix_fmt', 'yuv420p', path)
    return path


def units_of(path, codec):
    raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v:0', '-c', 'copy', '-bsf:v',
                          CODECS[codec]['bsf'], '-f', CODECS[codec]['raw'], 'pipe:1'], check=True,
                         capture_output=True).stdout
    return [unit for unit in re.split(b'\0\0\0?\x01', raw) if unit]


# A copy of a clip with a parameter set of the other kind stated inside the video: 'mid' before a picture that is not a
# keyframe in the last group, 'key' before the last keyframe, 'early' before a picture in the first group (later keyframes
# then rely on it), 'same' with no change, each keyframe only repeating the clip's own picture set, and 'none' with no change and no
# units inside the video (the plain clips are made the same way as the others, so that their headers agree).
def changed(clip, codec, folder, place, sound=False):
    known, kind = CODECS[codec], CODECS[codec]['kind']
    folder.mkdir()
    units = units_of(clip, codec)
    own = {unit for unit in units if kind(unit[0]) in known['sets']}
    if place not in ('same', 'none'):
        other = next(unit for unit in units_of(encode(folder / 'other.mkv', codec, 0, known['other']), codec)
                     if kind(unit[0]) == known['pps'])
        keys = [at for at, unit in enumerate(units) if kind(unit[0]) in known['key']]
        inter = [at for at, unit in enumerate(units) if kind(unit[0]) in known['inter']]
        at = {'key': keys[-1], 'mid': next(a for a in inter if a > keys[-1] + 3), 'early': inter[5]}[place]
        units.insert(at, other)
    stream = folder / f'changed.{known["raw"]}'
    stream.write_bytes(b''.join(b'\0\0\0\x01' + unit for unit in units))
    out = folder / clip.name
    extra = ['-i', str(clip), '-map', '0:v:0', '-map', '1:a'] if sound else []
    media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-i', stream, *extra, '-c', 'copy', '-bsf:v',
              'setts=ts=N/25/TB', out)
    # The keyframes' own units become filler, in the pictures only, so the added one is the only setup inside the video.
    # For 'same' the picture set stays, so each keyframe repeats only that.
    data = out.read_bytes()
    for unit in own:
        if place == 'same' and kind(unit[0]) == known['pps']:
            continue
        length = len(unit).to_bytes(4, 'big')
        head = bytes([known['filler']]) + (unit[1:2] if codec == 'hevc' else b'')
        data = data.replace(length + unit, length + head + unit[len(head):])
    out.write_bytes(data)
    return out


class Carry(unittest.TestCase):
    CODEC = 'hevc'

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.holder.cleanup)
        cls.folder = Path(cls.holder.name).resolve()
        cls.plain = changed(encode(cls.folder / 'plain-base.mkv', cls.CODEC, 1), cls.CODEC, cls.folder / 'plain', 'none')
        cls.clips = {place: changed(encode(cls.folder / f'{place}-base.mkv', cls.CODEC, 2), cls.CODEC,
                                    cls.folder / place, place) for place in ('mid', 'key', 'early', 'same')}
        cls.clips['plain'] = cls.plain

    def join(self, names, extension, ffmpeg=False, clips=None):
        clips = clips or [self.clips[name] for name in names]
        out = self.folder / f'{"-".join(names)}{"-f" if ffmpeg else ""}{extension}'
        printed = io.StringIO()
        with ffmpeg_route() if ffmpeg else contextlib.nullcontext():
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                try:
                    worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out)})
                except SystemExit:
                    pass
        self.assertTrue(out.exists(), printed.getvalue()[-2500:])
        wanted = [picture for clip in clips for picture in decoded(clip)]
        got = decoded(out)
        self.assertEqual((len(got), sum(a != b for a, b in zip(got, wanted))), (len(wanted), 0),
                         printed.getvalue()[-2500:])
        out.unlink()
        return printed.getvalue()

    def test_the_made_up_change_does_break_pictures_without_the_fix(self):
        # The tests' own proof that the change matters: with the protection switched off, the join decodes wrongly.
        with patch.object(worker, 'parts_at_risk', lambda parts, movies: []), self.assertRaises(AssertionError):
            self.join(('key', 'plain'), '.mkv', True)

    def test_part_way_change_then_plain(self):
        for extension, ffmpeg in (('.mkv', False), ('.mkv', True), ('.mp4', False), ('.mp4', True), ('.mov', False)):
            with self.subTest(extension=extension, ffmpeg=ffmpeg):
                self.join(('mid', 'plain'), extension, ffmpeg)

    def test_keyframe_change_then_plain(self):
        for extension, ffmpeg in (('.mkv', False), ('.mkv', True), ('.mp4', False), ('.mov', False)):
            with self.subTest(extension=extension, ffmpeg=ffmpeg):
                self.join(('key', 'plain'), extension, ffmpeg)

    def test_plain_then_part_way_change(self):
        for names in (('plain', 'mid'), ('plain', 'mid', 'plain')):
            for extension, ffmpeg in (('.mkv', False), ('.mp4', False), ('.mp4', True), ('.mov', False)):
                with self.subTest(names=names, extension=extension, ffmpeg=ffmpeg):
                    self.join(names, extension, ffmpeg)

    def test_a_clip_whose_later_keyframes_rely_on_its_change(self):
        for names in (('early', 'plain'), ('plain', 'early')):
            for extension, ffmpeg in (('.mkv', False), ('.mp4', False)):
                with self.subTest(names=names, extension=extension, ffmpeg=ffmpeg):
                    self.join(names, extension, ffmpeg)

    def test_a_clip_that_only_repeats_its_own_picture_set_still_joins(self):
        # With sound FFmpeg wrote, which MKVToolNix refuses, so the join ends on FFmpeg's append.
        clips = [changed(encode(self.folder / f's{n}.mkv', self.CODEC, n, sound=True), self.CODEC,
                         self.folder / f's{n}', 'same', sound=True) for n in (0,)]
        clips.append(changed(encode(self.folder / 'with-sound.mkv', self.CODEC, 1, sound=True), self.CODEC,
                             self.folder / 'n1', 'none', sound=True))
        pass
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                self.join(('same', 'sound'), extension, clips=clips)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class HevcCarry(Carry):
    CODEC = 'hevc'


@unittest.skipUnless(READY, 'needs FFmpeg with x264 and MKVToolNix')
class H264Carry(Carry):
    CODEC = 'h264'


del Carry

if __name__ == '__main__':
    unittest.main()
