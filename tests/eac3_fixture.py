#!/usr/bin/env python3
"""A Dolby Digital Plus 7.1 file built the way Blu-ray stores one: each frame is an AC-3 5.1 frame followed by an E-AC-3
dependent frame (#812). FFmpeg cannot encode 7.1 E-AC-3, so a stereo E-AC-3 frame is rewritten as the dependent one.

Copyright (c) 2026-2027 MWBM Partners Ltd. Frame layout: ETSI TS 102 366, annex E
(https://www.etsi.org/deliver/etsi_ts/102300_102399/102366/). The extra speaker pair does not decode cleanly, so tests must
not judge its sound.
"""
import subprocess
from pathlib import Path

import remux_helper as helper


def crc16(data):
    value = 0
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = ((value << 1) ^ 0x8005 if value & 0x8000 else value << 1) & 0xFFFF
    return value


def frames(data):
    """Split a raw AC-3 or E-AC-3 stream into its frames."""
    out, at = [], 0
    while at + 6 <= len(data):
        if data[at + 5] >> 3 <= 10:
            rate, code = data[at + 4] >> 6, data[at + 4] & 0x3F
            bitrate = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 448, 512, 576, 640)[code >> 1]
            assert rate == 0, 'the fixture is made at 48 kHz'
            size = bitrate * 4
        else:
            size = (((data[at + 2] & 7) << 8 | data[at + 3]) + 1) * 2
        out.append(data[at:at + size])
        at += size
    return out


def dependent(frame):
    """The stereo E-AC-3 frame as a dependent frame carrying the two back speakers."""
    bits = ''.join(f'{byte:08b}' for byte in frame)
    # syncword 16, strmtyp 2, substreamid 3, frmsiz 11, fscod 2, numblkscod 2, acmod 3, lfeon 1, bsid 5, dialnorm 5,
    # compre 1 and, when set, compr 8.
    at = 16 + 2 + 3 + 11 + 2 + 2 + 3 + 1 + 5 + 5
    at += 9 if bits[at] == '1' else 1
    # chanmape, then the channel map saying these two are the back speakers.
    inserted = bits[:16] + '01' + bits[18:at] + '1' + f'{0x0200:016b}' + bits[at:]
    # Two words longer; the spare bits go before auxdatae, crcrsv and the CRC.
    body = inserted[:-18] + '0' * 15 + inserted[-18:-16]
    words = (len(body) + 16) // 16
    body = body[:21] + f'{words - 1:011b}' + body[32:]
    packed = int(body, 2).to_bytes(len(body) // 8, 'big')
    return packed + crc16(packed[2:]).to_bytes(2, 'big')


def make(path, seconds=2):
    """Write the 7.1 file to `path` (a .eac3 or .mka). Returns the path of the raw AC-3 5.1 it holds."""
    path = Path(path)
    core, extra, raw = path.with_suffix('.core.ac3'), path.with_suffix('.pair.eac3'), path.with_suffix('.joined.eac3')
    for target, layout, expression, codec, rate in (
            (core, '5.1(side)', '|'.join(f'0.2*sin(2*PI*{f}*t)' for f in (300, 400, 500, 60, 600, 700)), 'ac3', '448k'),
            (extra, 'stereo', '0.2*sin(2*PI*800*t)|0.2*sin(2*PI*900*t)', 'eac3', '192k')):
        subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        f'aevalsrc={expression}:c={layout}:s=48000:d={seconds}', '-c:a', codec, '-b:a', rate,
                        '-f', codec, str(target)], check=True)
    raw.write_bytes(b''.join(first + dependent(second)
                             for first, second in zip(frames(core.read_bytes()), frames(extra.read_bytes()))))
    if path.suffix == '.eac3':
        path.write_bytes(raw.read_bytes())
    else:
        subprocess.run([helper.tool('ffmpeg'), '-v', 'error', '-y', '-f', 'eac3', '-i', str(raw), '-c', 'copy', str(path)],
                       check=True)
    return core
