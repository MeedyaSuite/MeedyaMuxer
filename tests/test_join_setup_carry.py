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


# A setup unit as bytes with its emulation guards taken out, as a string of bits without the closing bits, and back.
def bits_of(data):
    text = ''.join(f'{byte:08b}' for byte in re.sub(b'\0\0\x03', b'\0\0', data))
    return text[:text.rindex('1')]


def bytes_of(text):
    text += '1' + '0' * (-(len(text) + 1) % 8)
    out, zeros = bytearray(), 0
    for at in range(0, len(text), 8):
        byte = int(text[at:at + 8], 2)
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def number_at(text, at):
    zeros = text.index('1', at) - at
    return int(text[at + zeros:at + 2 * zeros + 1], 2) - 1, at + 2 * zeros + 1


def code_of(number):
    code = f'{number + 1:b}'
    return '0' * (len(code) - 1) + code


# A picture set given the id 1.
def as_second_set(unit, head):
    text = bits_of(unit[head:])
    return unit[:head] + bytes_of(code_of(1) + text[number_at(text, 0)[1]:])


# An H.264 slice made to use picture set 1.
def uses_second_set(unit):
    text = bits_of(unit[1:])
    at = number_at(text, number_at(text, 0)[1])[1]
    return unit[:1] + bytes_of(text[:at] + code_of(1) + text[number_at(text, at)[1]:])


def setup_of(clip, codec, folder):
    known, kind = CODECS[codec], CODECS[codec]['kind']
    units = units_of(clip, codec)
    own = []
    for unit in units:
        if kind(unit[0]) in known['sets'] and unit not in own:
            own.append(unit)
    other = next(unit for unit in units_of(encode(folder / 'other.mkv', codec, 0, known['other']), codec)
                 if kind(unit[0]) == known['pps'])
    return units, own, other


def written(units, codec, folder, name):
    known = CODECS[codec]
    stream = folder / f'made.{known["raw"]}'
    stream.write_bytes(b''.join(b'\0\0\0\x01' + unit for unit in units))
    out = folder / f'{name}.mkv'
    media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-r', '25', '-i', stream, '-c', 'copy', '-bsf:v',
              'setts=ts=N/25/TB', out)
    return out


def filler(unit, codec):
    head = bytes([CODECS[codec]['filler']]) + (unit[1:2] if codec == 'hevc' else b'')
    return len(unit).to_bytes(4, 'big') + head + unit[len(head):]


def prefixed(unit):
    return len(unit).to_bytes(4, 'big') + unit


# A clip whose picture set changes inside each group: 'second' states another one with its own id; 'back' changes the
# clip's own and puts it back. Keyframes carry no setup data, or with `repeats` the clip's own picture set.
def changes_and_returns(folder, codec, number, shape, repeats=False):
    known, kind = CODECS[codec], CODECS[codec]['kind']
    folder.mkdir()
    units, own, other = setup_of(encode(folder / 'base.mkv', codec, number), codec, folder)
    mine = next(unit for unit in own if kind(unit[0]) == known['pps'])
    made, at = [], 0
    for unit in units:
        if kind(unit[0]) in known['key']:
            at = 0
        if kind(unit[0]) in known['inter']:
            at += 1
            if shape == 'second' and at == 3:
                made.append(as_second_set(other, 2 if codec == 'hevc' else 1))
            if shape == 'back' and at == 5:
                made.append(other)
            if shape == 'back' and at == 10:
                made.append(mine)
        made.append(unit)
    out = written(made, codec, folder, f'clip{number}')
    data = out.read_bytes()
    run = b''.join(map(prefixed, own))
    data = data.replace(run, b''.join(prefixed(unit) if repeats and unit == mine else filler(unit, codec)
                                      for unit in own))
    out.write_bytes(data)
    return out


# A clip whose header states two picture sets and whose keyframes repeat only the first. With `changes`, the second is
# restated differently near the end.
def two_sets(folder, codec, number, changes):
    known, kind = CODECS[codec], CODECS[codec]['kind']
    head = 2 if codec == 'hevc' else 1
    folder.mkdir()
    extra = ':cabac=0' if codec == 'h264' else ''
    units, own, other = setup_of(encode(folder / 'base.mkv', codec, number, extra), codec, folder)
    mine = next(unit for unit in own if kind(unit[0]) == known['pps'])
    second, changed_second = as_second_set(mine, head), as_second_set(other, head)
    total = sum(kind(unit[0]) in known['inter'] for unit in units)
    made, seen, at, first = [], 0, 0, True
    for unit in units:
        if kind(unit[0]) in known['sets']:
            continue
        if kind(unit[0]) in known['key']:
            at = 0
            made += own + ([second] if first else [])
            first = False
        if kind(unit[0]) in known['inter']:
            at += 1
            seen += 1
            if changes and seen == total - 3:
                made.append(changed_second)
            if codec == 'h264' and at >= 3:
                unit = uses_second_set(unit)
        made.append(unit)
    out = written(made, codec, folder, f'clip{number}')
    data = out.read_bytes()
    # The second set stays in the header and leaves the pictures.
    out.write_bytes(data.replace(prefixed(second), filler(second, codec)))
    return out


# A HEVC unit with one byte of its body changed (the emulation guards are taken out and put back).
def altered(unit, at, change):
    body = bytearray(re.sub(b'\0\0\x03', b'\0\0', unit[2:]))
    body[at] = change(body[at])
    out, zeros = bytearray(unit[:2]), 0
    for byte in body:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


# A HEVC clip whose keyframes carry only the places in `keep` of its own video, sequence and picture sets (0, 1, 2).
# `last` changes the sets stated at the last keyframe ('vps' or 'sps'); `back` restates the clip's own video set near the
# end.
def hevc_clip(folder, number, keep=(), last=None, back=False):
    known, kind = CODECS['hevc'], CODECS['hevc']['kind']
    folder.mkdir()
    units, own, _ = setup_of(encode(folder / 'base.mkv', 'hevc', number), 'hevc', folder)
    changed_run = list(own)
    if last == 'vps':
        changed_run[0] = altered(own[0], 16, lambda byte: byte ^ 1)
    if last == 'sps':
        changed_run[1] = altered(own[1], 12, lambda byte: byte + 30)
    keys = sum(kind(unit[0]) in known['key'] for unit in units)
    total = sum(kind(unit[0]) in known['inter'] for unit in units)
    made, key, seen = [], 0, 0
    for unit in units:
        # The clip's own sets and its other notes leave; the sets are stated afresh before each keyframe.
        if kind(unit[0]) in (*known['sets'], 39, 40):
            continue
        if kind(unit[0]) in known['key']:
            key += 1
            made += changed_run if key == keys else own
        if kind(unit[0]) in known['inter']:
            seen += 1
            if back and seen == total - 3:
                made.append(own[0])
        made.append(unit)
    out = written(made, 'hevc', folder, f'clip{number}')
    data = out.read_bytes()
    run = b''.join(map(prefixed, own))
    stated = b''.join(prefixed(unit) if at in keep else filler(unit, 'hevc') for at, unit in enumerate(own))
    out.write_bytes(data.replace(run, stated))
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
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                self.join(('same', 'sound'), extension, clips=clips)

    def refused(self, clips, extension='.mkv', ffmpeg=False):
        out = self.folder / f'refused{extension}'
        printed = io.StringIO()
        with ffmpeg_route() if ffmpeg else contextlib.nullcontext():
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                try:
                    worker.run_join_job({'sources': [str(path) for path in clips], 'destination': str(out),
                                         'acceptDetailLoss': True})
                except SystemExit:
                    pass
        self.assertFalse(out.exists(), printed.getvalue()[-2500:])
        self.assertIn(f'{Path(clips[-1]).name}: video setup data changes partway through, in this clip or one before it, '
                      'in a way that cannot be joined safely. Nothing was joined, and your files are unchanged.',
                      printed.getvalue())

    def test_a_change_of_picture_set_that_is_not_in_force_at_the_end_still_joins(self):
        for case, shape, repeats in (('second', 'second', False), ('back', 'back', False), ('repeat', 'back', True)):
            clips = [changes_and_returns(self.folder / f'{case}{n}', self.CODEC, n, shape, repeats) for n in (1, 2)]
            for extension, ffmpeg in (('.mkv', False), ('.mkv', True), ('.mp4', False)):
                with self.subTest(case=case, extension=extension, ffmpeg=ffmpeg):
                    self.join((case, 'again'), extension, ffmpeg, clips=clips)

    def test_a_second_picture_set_that_the_next_clip_does_not_restate_is_refused(self):
        clips = [two_sets(self.folder / f'two{n}', self.CODEC, n, n == 1) for n in (1, 2)]
        for extension, ffmpeg in (('.mkv', False), ('.mkv', True), ('.mp4', False)):
            with self.subTest(extension=extension, ffmpeg=ffmpeg):
                self.refused(clips, extension, ffmpeg)

    def test_a_clip_that_cannot_be_given_its_own_is_refused_in_plain_words(self):
        for extension, ffmpeg in (('.mkv', False), ('.mp4', False)):
            with self.subTest(case='last keyframe states only its change', extension=extension):
                self.refused([self.clips['mid'], self.clips['key']], extension, ffmpeg)
        # MP4 clips with text subtitles.
        words = self.folder / 'words.srt'
        words.write_text('1\n00:00:00,500 --> 00:00:01,500\nOne\n')
        clips = []
        for number, place in enumerate(('mid', 'plain'), 1):
            out = self.folder / f'words{number}.mp4'
            media.run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clips[place], '-f', 'lavfi', '-i',
                      f'anoisesrc=r=48000:a=0.3:seed={number}:d=3', '-i', words, '-map', '0:v', '-map', '1:a', '-map',
                      '2:s', '-c:s', 'mov_text', '-c:v', 'copy', *(['-tag:v', 'hev1'] if self.CODEC == 'hevc' else []),
                      '-c:a', 'aac', out)
            clips.append(out)
        with self.subTest(case='subtitles'):
            self.refused(clips)


@unittest.skipUnless(READY, 'needs FFmpeg with x265 and MKVToolNix')
class HevcCarry(Carry):
    CODEC = 'hevc'

    def test_a_changed_video_or_sequence_set_reaches_a_clip_that_restates_only_part(self):
        # The decoder drops the picture sets that hang on a changed video or sequence set, so restating that set alone
        # is not enough: the next clip lost every picture, and the join was reported as good (D-646).
        cases = (('sps', dict(last='sps'), (0, 1)), ('vps', dict(last='vps'), (0,)),
                 ('vps with its picture set', dict(last='vps'), (0, 2)),
                 ('vps put back', dict(last='vps', back=True), (0, 1)))
        for number, (case, change, keep) in enumerate(cases):
            clips = [hevc_clip(self.folder / f'a{number}', 1, **change),
                     hevc_clip(self.folder / f'b{number}', 2, keep)]
            for extension, ffmpeg in (('.mkv', False), ('.mkv', True), ('.mp4', False)):
                with self.subTest(case=case, extension=extension, ffmpeg=ffmpeg):
                    self.join((f'part{number}', 'next'), extension, ffmpeg, clips=clips)


@unittest.skipUnless(READY, 'needs FFmpeg with x264 and MKVToolNix')
class H264Carry(Carry):
    CODEC = 'h264'

    def test_setup_data_that_cannot_be_read_does_not_refuse_the_join(self):
        clips = [changed(encode(self.folder / f'u{n}.mkv', 'h264', n), 'h264', self.folder / f'unread{n}', 'none')
                 for n in (1, 2)]

        def unread(*args):
            raise RuntimeError('made to fail')

        with patch.object(worker, 'clip_setup', unread):
            self.join(('unread', 'again'), '.mkv', clips=clips)


del Carry

if __name__ == '__main__':
    unittest.main()
