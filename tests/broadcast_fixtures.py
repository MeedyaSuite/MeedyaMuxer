# Generated broadcast and disc files for the transport and program stream tests (P28 onward).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small files made with FFmpeg, and by hand where FFmpeg's own writer cannot make the fault under test.

Nothing here is a real broadcast or disc recording. The damage and the shifted sound times imitate the faults
measured in the metadata-and-formats plan (C.2 and C.4).
"""
from pathlib import Path
import struct
import subprocess

PACKET = 188


def ffmpeg(*arguments):
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *arguments), check=True)


def picture(seconds=4):
    return ('-f', 'lavfi', '-i', f'testsrc=s=720x576:r=25:d={seconds}')


def tone(frequency, seconds=4):
    return ('-f', 'lavfi', '-i', f'sine=f={frequency}:d={seconds}:r=48000')


def make_transport(path, seconds=4):
    """MPEG-2 video with two AC-3 sound tracks in a transport stream."""
    ffmpeg(*picture(seconds), *tone(440, seconds), *tone(880, seconds), '-map', '0', '-map', '1', '-map', '2',
           '-c:v', 'mpeg2video', '-b:v', '2M', '-c:a', 'ac3', '-f', 'mpegts', str(path))


def make_recording(path, seconds=4, aspect='4:3', codec='mpeg2video', start_pid=None, sounds=2, frequency=440):
    """One recording: video of one shape and AC-3 sound tracks, in a transport stream."""
    video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', aspect) if codec == 'mpeg2video' else (
        '-c:v', 'libx264', '-vf', 'setsar=' + ('16/15' if aspect == '4:3' else '64/45'))
    pids = ('-mpegts_start_pid', str(start_pid), '-mpegts_pmt_start_pid', str(start_pid - 16)) if start_pid else ()
    ffmpeg(*picture(seconds), *(arg for number in range(sounds) for arg in tone(frequency + 440 * number, seconds)),
           *(arg for number in range(sounds + 1) for arg in ('-map', str(number))), *video, '-c:a', 'ac3',
           *pids, '-f', 'mpegts', str(path))


def make_continuous(path, seconds=2, codec='mpeg2video', shapes=('4:3', '16:9', '4:3')):
    """One stream whose picture shape changes inside it, as a broadcast does with no splice: each stretch is encoded
    on its own and the video data is put end to end before it is wrapped with its sound."""
    folder = Path(path).parent
    form = {'mpeg2video': 'mpegvideo', 'h264': 'h264', 'hevc': 'hevc'}[codec]
    writer = {'mpegvideo': 'mpeg2video'}.get(form, form)
    joined = bytearray()
    for number, shape in enumerate(shapes):
        part = folder / f'{Path(path).stem}-{number}.{form}'
        video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', shape) if codec == 'mpeg2video' else (
            '-c:v', 'libx264' if codec == 'h264' else 'libx265', '-vf', 'setsar=' + ('16/15' if shape == '4:3' else '64/45'),
            *(() if codec == 'h264' else ('-x265-params', 'log-level=error')))
        ffmpeg(*picture(seconds), *video, '-f', writer, str(part))
        joined += part.read_bytes()
        part.unlink()
    whole = folder / f'{Path(path).stem}-all.{form}'
    whole.write_bytes(bytes(joined))
    source = ('-fflags', '+genpts', '-r', '25', '-f', form, '-i', str(whole))
    if codec != 'mpeg2video':
        # H.264 and HEVC need their decode times, which an MP4 holds and a raw stream does not.
        staged = whole.with_suffix('.mp4')
        ffmpeg('-r', '25', '-f', form, '-i', str(whole), '-c', 'copy', '-f', 'mp4', str(staged))
        source = ('-i', str(staged))
    ffmpeg(*source, *tone(440, seconds * len(shapes)), '-map', '0:v', '-map', '1:a',
           '-c', 'copy', '-c:a', 'ac3', '-f', 'mpegts', str(path))
    whole.unlink()
    if codec != 'mpeg2video':
        staged.unlink()


def make_programmes(path, seconds=2):
    """A transport stream with two programmes: One (video, sound) and Two (video, two sound tracks)."""
    ffmpeg(*picture(seconds), *tone(440, seconds), *picture(seconds), *tone(660, seconds), *tone(880, seconds),
           '-map', '0', '-map', '1', '-map', '2', '-map', '3', '-map', '4', '-c:v', 'mpeg2video', '-c:a', 'ac3',
           '-program', 'title=One:program_num=1:st=0:st=1', '-program', 'title=Two:program_num=2:st=2:st=3:st=4',
           '-f', 'mpegts', str(path))


def join_files(first, second, path):
    """Two recordings end to end, as a recorder or `cat` would write them."""
    Path(path).write_bytes(Path(first).read_bytes() + Path(second).read_bytes())


def make_recording_with_subtitles(path, seconds=8):
    """One recording with picture subtitles that appear rarely (#178 S3): private-data packets with long gaps."""
    import matroska_fixtures
    sup = Path(path).with_suffix('.sup')
    matroska_fixtures.pgs_stream(sup, shown_at=((0.0, 0.1), (6.5, 7.2)))
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), '-map', '0', '-map', '1', '-map', '2',
           '-c:v', 'mpeg2video', '-b:v', '2M', '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', str(path))
    sup.unlink()


def make_damaged(clean, path, later=0):
    """Remove three video packets and corrupt the bytes of two more, then write the result. `later` moves the damage
    that many video packets further into the file."""
    data = Path(clean).read_bytes()
    packets = [data[at:at + PACKET] for at in range(0, len(data) - PACKET + 1, PACKET)]
    video = [number for number, packet in enumerate(packets) if ((packet[1] & 0x1F) << 8 | packet[2]) == 256]
    removed = {video[later + 100], video[later + 101], video[later + 300]}
    corrupted = {video[later + 200], video[later + 400]}
    kept = []
    for number, packet in enumerate(packets):
        if number in removed:
            continue
        if number in corrupted:
            packet = packet[:20] + bytes(byte ^ 0xFF for byte in packet[20:60]) + packet[60:]
        kept.append(packet)
    Path(path).write_bytes(b''.join(kept))


def corrupt_video_packets(clean, path, which):
    """Flip bytes inside the chosen video packets (counted among the video PID's own), leaving the packet count and
    continuity alone, so that a decoder meets bad data but the transport does not break."""
    data = bytearray(Path(clean).read_bytes())
    video = [at for at in range(0, len(data), PACKET) if ((data[at + 1] & 0x1F) << 8 | data[at + 2]) == 256]
    for number in which:
        at = video[number]
        data[at + 40:at + 100] = bytes(byte ^ 0xFF for byte in data[at + 40:at + 100])
    Path(path).write_bytes(bytes(data))


def make_disc(path, seconds=4, bits=24):
    """A 192-byte-packet Blu-ray style file: H.264, 5.1 Blu-ray PCM of 16 or 24 bits, and 5.1 AC-3."""
    layout = '5.1'
    inputs = [arg for number in range(6) for arg in tone(300 + 100 * number, seconds)]
    fmt = 's16' if bits == 16 else 's32'
    ffmpeg(*picture(seconds), *inputs, '-filter_complex',
           f'[1][2][3][4][5][6]amerge=inputs=6,aformat=sample_fmts={fmt}:channel_layouts={layout},asplit[a][b]',
           '-map', '0', '-map', '[a]', '-map', '[b]', '-c:v', 'libx264', '-c:a:0', 'pcm_bluray', '-c:a:1', 'ac3',
           '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))


def make_disc_layout(path, layout, seconds=2):
    """A Blu-ray style file with H.264 and Blu-ray PCM laid out as asked (#178 M1)."""
    ffmpeg(*picture(seconds), '-f', 'lavfi', '-i', f'sine=f=300:d={seconds}:r=48000', '-af',
           f'aformat=sample_fmts=s32:channel_layouts={layout}', '-map', '0', '-map', '1', '-c:v', 'libx264',
           '-c:a', 'pcm_bluray', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))


def make_dvd_pcm(path, seconds=2):
    """A DVD style program stream with MPEG-2 video and 16-bit DVD PCM."""
    ffmpeg(*picture(seconds), *tone(440, seconds), '-c:v', 'mpeg2video', '-c:a', 'pcm_dvd', '-ac', '2', '-f', 'vob',
           str(path))


def make_pgs_transport(path, seconds=3):
    """An M2TS file with H.264, AC-3 and a small PGS subtitle track (two pictures)."""
    import matroska_fixtures
    sup = Path(path).with_suffix('.sup')
    matroska_fixtures.pgs_stream(sup)
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), '-map', '0', '-map', '1', '-map', '2',
           '-c:v', 'libx264', '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))
    sup.unlink()


def mark_private_as_pgs(path, target):
    """Give every private-data track of a transport stream the stream type that Blu-ray uses for PGS subtitles, with
    the programme tables' check values recomputed. (FFmpeg writes PGS in the Blu-ray form only with one programme.)"""
    data = bytearray(Path(path).read_bytes())
    tables = set()
    for at in range(0, len(data), PACKET):
        packet = data[at:at + PACKET]
        if ((packet[1] & 0x1F) << 8 | packet[2]) == 0 and packet[1] & 0x40:
            start = 5 + packet[4]
            end = start + 3 + ((packet[start + 1] & 15) << 8 | packet[start + 2]) - 4
            for place in range(start + 8, end, 4):
                if packet[place] << 8 | packet[place + 1]:
                    tables.add((packet[place + 2] & 0x1F) << 8 | packet[place + 3])
    for at in range(0, len(data), PACKET):
        packet = data[at:at + PACKET]
        if ((packet[1] & 0x1F) << 8 | packet[2]) not in tables or not packet[1] & 0x40:
            continue
        start = 5 + packet[4]
        end = start + 3 + ((packet[start + 1] & 15) << 8 | packet[start + 2]) - 4
        info = (packet[start + 10] & 15) << 8 | packet[start + 11]
        streams = bytearray(packet[start + 12 + info:end])
        place = 0
        while place + 5 <= len(streams):
            if streams[place] == 0x06:
                streams[place] = 0x90
            place += 5 + ((streams[place + 3] & 15) << 8 | streams[place + 4])
        # The "HDMV" registration is what tells FFmpeg that type 0x90 is a Blu-ray picture subtitle.
        body = bytearray(packet[start:start + 10]) + bytes([0xF0, 6, 0x05, 4]) + b'HDMV' + streams
        size = len(body) - 3 + 4
        body[1] = (body[1] & 0xF0) | (size >> 8)
        body[2] = size & 255
        section = bytes(body) + crc32_mpeg(body).to_bytes(4, 'big')
        packet[start:start + len(section)] = section
        for fill in range(start + len(section), PACKET):
            packet[fill] = 0xFF
        data[at:at + PACKET] = packet
    # FFmpeg reads the Blu-ray stream type as PGS only in the 192-byte form of a disc.
    Path(target).write_bytes(b''.join(b'\0\0\0\1' + bytes(data[at:at + PACKET]) for at in range(0, len(data), PACKET)))


def make_programmes_with_pgs(path, seconds=2):
    """Two programmes, the first with a PGS subtitle track (#178 S2)."""
    import matroska_fixtures
    sup = Path(path).with_suffix('.sup')
    plain = Path(path).with_suffix('.ts')
    matroska_fixtures.pgs_stream(sup)
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), *picture(seconds), *tone(660, seconds),
           *(arg for number in range(5) for arg in ('-map', str(number))), '-c:v', 'libx264', '-c:a', 'ac3',
           '-c:s', 'copy', '-program', 'title=One:program_num=1:st=0:st=1:st=2',
           '-program', 'title=Two:program_num=2:st=3:st=4', '-f', 'mpegts', str(plain))
    sup.unlink()
    mark_private_as_pgs(plain, path)
    plain.unlink()


def stamp(prefix, value):
    return bytes([(prefix << 4) | (((value >> 30) & 7) << 1) | 1, (value >> 22) & 255,
                  (((value >> 15) & 127) << 1) | 1, (value >> 7) & 255, ((value & 127) << 1) | 1])


def pack_header(clock):
    base = clock & ((1 << 33) - 1)
    body = bytes([0x44 | (((base >> 30) & 7) << 3) | ((base >> 28) & 3), (base >> 20) & 255,
                  0x04 | (((base >> 15) & 31) << 3) | ((base >> 13) & 3), (base >> 5) & 255,
                  0x04 | ((base & 31) << 3), 1])
    rate = 25200
    return b'\x00\x00\x01\xba' + body + bytes([(rate >> 14) & 255, (rate >> 6) & 255, ((rate & 63) << 2) | 3, 0xF8])


def packet(stream, payload, time=None):
    head = bytes([0x80, 0, 0]) if time is None else bytes([0x80, 0x80, 5]) + stamp(2, time)
    body = head + payload
    return b'\x00\x00\x01' + bytes([stream]) + struct.pack('>H', len(body)) + body


def starts(data, code):
    found, at = [], data.find(b'\x00\x00\x01')
    while 0 <= at < len(data) - 3:
        if data[at + 3] == code:
            found.append(at)
        at = data.find(b'\x00\x00\x01', at + 3)
    return found


def make_program(path, seconds=4, late=(), kind='vob'):
    """An MPEG-2 program stream with two AC-3 sound tracks written by hand, one frame per about 1.3 packets.

    A packet in `late` (counted in 1000-byte steps of the sound) is stamped with the time of the next frame, which
    is the fault measured in C.2: two frames then share a time. FFmpeg's own writer never makes it.
    """
    folder = Path(path).parent
    video = folder / f'{Path(path).name}.m2v'
    ffmpeg(*picture(seconds), '-c:v', 'mpeg2video', '-b:v', '2M', '-bf', '0', '-g', '12', '-f', 'mpeg2video', str(video))
    sound = []
    for number, frequency in enumerate((440, 880)):
        raw = folder / f'{Path(path).name}.{number}.ac3'
        ffmpeg(*tone(frequency, seconds), '-c:a', 'ac3', '-b:a', '192k', '-f', 'ac3', str(raw))
        sound.append(raw.read_bytes())
        raw.unlink()
    es = video.read_bytes()
    video.unlink()
    frame, ticks, chunk, lead = 768, 2880, 1000, 45000
    pictures = starts(es, 0)
    headers = sorted(starts(es, 0xB3) + starts(es, 0xB8))
    cuts = []
    for number, at in enumerate(pictures):
        near = [h for h in headers if (pictures[number - 1] if number else -1) < h < at]
        cuts.append(min(near) if near else (0 if number == 0 else at))
    cuts.append(len(es))
    events = []
    for number in range(len(pictures)):
        time = lead + number * 3600
        events.append((time, 0, packet(0xE0, es[cuts[number]:cuts[number + 1]], time)))
    for number, raw in enumerate(sound):
        for at in range(0, len(raw), chunk):
            piece = raw[at:at + chunk]
            first = -(-at // frame) * frame
            if first < at + len(piece):
                time = lead + (first // frame) * ticks + (ticks if at in late else 0)
                count = (at + len(piece) - first + frame - 1) // frame
                payload = bytes([0x80 + number, count]) + struct.pack('>H', first - at + 1) + piece
                events.append((time, 1 + number, packet(0xBD, payload, time)))
            else:
                events.append((lead + at // frame * ticks, 1 + number,
                               packet(0xBD, bytes([0x80 + number, 0, 0, 0]) + piece)))
    events.sort(key=lambda event: event[:2])
    out, clock = bytearray(), 0
    for time, _, data in events:
        clock = max(clock, time - 36000, 0)
        out += pack_header(clock) + data
    out += b'\x00\x00\x01\xb9'
    Path(path).write_bytes(out)


def crc32_mpeg(data):
    """The check value that ends every programme table section."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return crc


def add_empty_programme(source, path, number=7, pmt_pid=0x1100):
    """The same recording whose programme list also names a programme that was never recorded, as a recorder that keeps
    the whole multiplex's list does (#178 S1)."""
    data = bytearray(Path(source).read_bytes())
    for at in range(0, len(data), PACKET):
        packet = data[at:at + PACKET]
        if ((packet[1] & 0x1F) << 8 | packet[2]) != 0 or not packet[1] & 0x40:
            continue
        start = 5 + packet[4]
        length = (packet[start + 1] & 15) << 8 | packet[start + 2]
        body = bytes(packet[start:start + 3 + length - 4])
        extra = bytes([number >> 8, number & 255, 0xE0 | pmt_pid >> 8, pmt_pid & 255])
        new = bytearray(body + extra)
        size = len(new) - 3 + 4
        new[1] = (new[1] & 0xF0) | (size >> 8)
        new[2] = size & 255
        section = bytes(new) + crc32_mpeg(new).to_bytes(4, 'big')
        packet[start:start + len(section)] = section
        for place in range(start + len(section), PACKET):
            packet[place] = 0xFF
        data[at:at + PACKET] = packet
    Path(path).write_bytes(bytes(data))


# ---- synthetic service information (P34): sections built by hand, as FFmpeg writes none of the guide ----

def mjd_time(when):
    """A time as the tables state it: modified Julian date, then hours, minutes and seconds in BCD."""
    year, month, day = when.year - 1900, when.month, when.day
    carry = 1 if month in (1, 2) else 0
    mjd = 14956 + day + int((year - carry) * 365.25) + int((month + 1 + carry * 12) * 30.6001)
    bcd = lambda value: ((value // 10) << 4) | (value % 10)
    return bytes([mjd >> 8, mjd & 255, bcd(when.hour), bcd(when.minute), bcd(when.second)])


def section(table, body, extended=True):
    """One section with its length and check value. `body` follows the three header bytes."""
    size = len(body) + (4 if extended else 0)
    head = bytes([table, (0xF0 if extended else 0x70) | size >> 8, size & 255])
    whole = head + body
    return whole + crc32_mpeg(whole).to_bytes(4, 'big') if extended else whole


def descriptor(tag, body):
    return bytes([tag, len(body)]) + body


def short_event(name, text, language=b'eng', prefix=b''):
    name, text = prefix + name.encode('latin-1' if not prefix else 'utf-8'), prefix + text.encode('latin-1' if not prefix else 'utf-8')
    return descriptor(0x4D, language + bytes([len(name)]) + name + bytes([len(text)]) + text)


def extended_event(number, last, text, language=b'eng'):
    encoded = text.encode('latin-1')
    return descriptor(0x4E, bytes([number << 4 | last]) + language + b'\x00' + bytes([len(encoded)]) + encoded)


def eit_section(service, events, table=0x4E, number=0):
    """events: [(start, minutes, running status, [descriptors])]."""
    body = bytes([service >> 8, service & 255, 0xC1, number, 0, 0, 1, 0, 1, 0, table])
    for number_, (start, minutes, running, descriptors) in enumerate(events, 1):
        joined = b''.join(descriptors)
        body += (bytes([0, number_]) + mjd_time(start) + bytes([minutes // 60 // 10 << 4 | minutes // 60 % 10,
                                                                  minutes % 60 // 10 << 4 | minutes % 60 % 10, 0])
                 + bytes([running << 5 | len(joined) >> 8, len(joined) & 255]) + joined)
    return section(table, body)


def sdt_section(service, provider, name, table=0x42, others=()):
    """A service description table. table 0x46 is the one for other transport streams. others is more services as
    (id, provider, name), so that one table can list several channels."""
    body = bytes([0, 1, 0xC1, 0, 0, 0, 1, 0xFF])
    for number, who, what in ((service, provider, name), *others):
        inner = descriptor(0x48, bytes([1, len(who)]) + who.encode() + bytes([len(what)]) + what.encode())
        body += bytes([number >> 8, number & 255, 0xFC]) + bytes([0x80 | len(inner) >> 8, len(inner) & 255]) + inner
    return section(table, body)


def tdt_section(when):
    return section(0x70, mjd_time(when), extended=False)


def tot_section(when, offset_minutes=60):
    hours, minutes = divmod(abs(offset_minutes), 60)
    bcd = lambda value: ((value // 10) << 4) | (value % 10)
    inner = descriptor(0x58, b'GBR' + bytes([0x02, bcd(hours), bcd(minutes)]) + mjd_time(when) + b'\x01\x00')
    body = mjd_time(when) + bytes([0xF0 | len(inner) >> 8, len(inner) & 255]) + inner
    return section(0x73, body)


def packets_of(pid, data, counter=0):
    """A section split into transport packets, each with its counter."""
    out, first, data = [], True, b'\x00' + data if True else data
    for at in range(0, len(data), 184):
        chunk = data[at:at + 184].ljust(184, b'\xff')
        head = bytes([0x47, (0x40 if at == 0 else 0) | pid >> 8, pid & 255, 0x10 | counter & 15])
        out.append(head + chunk)
        counter += 1
    return out


def add_guide(source, path, service=1, when=None, events=None, table=0x4E, services=None):
    """The recording with an event table and a clock put in front of it. `events` as eit_section takes them. table
    0x4F or 0x60 to 0x6F makes the event table for other transport streams. `services` is a service description
    table to put in front too: a dictionary of the keyword arguments of sdt_section."""
    from datetime import datetime, timezone
    when = when or datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
    sections = [(0x12, eit_section(service, events, table)), (0x14, tdt_section(when)), (0x14, tot_section(when))]
    if services:
        sections.insert(0, (0x11, sdt_section(**services)))
    packets, counters = [], {}
    for pid, data in sections:
        made = packets_of(pid, data, counters.get(pid, 0))
        counters[pid] = counters.get(pid, 0) + len(made)
        packets += made
    Path(path).write_bytes(b''.join(packets) + Path(source).read_bytes())
