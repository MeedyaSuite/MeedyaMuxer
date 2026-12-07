# Generated broadcast and disc files for the transport and program stream tests (P28 onward).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: shared fixtures for the MPEG transport stream (.ts, .m2ts), DVD program stream (.vob) and Blu-ray style
# tests (for example tests/test_broadcast_guide.py, tests/test_container_faults.py). FFmpeg writes the clean files; the damage,
# the shifted sound times and the broadcast guide tables (EIT, SDT, TDT, TOT) are written byte by byte here because FFmpeg
# cannot make them. Reference: MPEG transport stream packets are 188 bytes starting with 0x47; a PID (13-bit packet label)
# says which stream a packet belongs to; PID 0 carries the programme list (PAT).

"""Small files made with FFmpeg, and by hand where FFmpeg's own writer cannot make the fault under test.

Nothing here is a real broadcast or disc recording. The damage and the shifted sound times imitate the faults
measured in the metadata-and-formats plan (C.2 and C.4).
"""
# pathlib.Path for file paths.
from pathlib import Path
# struct packs numbers into bytes (used for big-endian 16-bit lengths).
import struct
# subprocess runs FFmpeg.
import subprocess

# Size in bytes of one MPEG transport stream packet.
PACKET = 188


# Runs ffmpeg quietly (errors only, overwrite, no keyboard input) with the given arguments. Raises CalledProcessError if it
# fails. Uses the 'ffmpeg' found on the PATH.
def ffmpeg(*arguments):
    # check=True turns a failed FFmpeg run into an exception, so a broken fixture fails the test loudly.
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *arguments), check=True)


# Arguments for an FFmpeg test-pattern picture input: 720x576 (PAL size), 25 pictures a second, for the given seconds.
def picture(seconds=4):
    # Return the input as a tuple of arguments.
    return ('-f', 'lavfi', '-i', f'testsrc=s=720x576:r=25:d={seconds}')


# Arguments for a sine-tone sound input of the given frequency in Hz, 48 kHz, for the given seconds.
def tone(frequency, seconds=4):
    # Return the input as a tuple of arguments.
    return ('-f', 'lavfi', '-i', f'sine=f={frequency}:d={seconds}:r=48000')


# Makes a transport stream with MPEG-2 video and two AC-3 sound tracks (440 Hz and 880 Hz). Input: output path and length.
def make_transport(path, seconds=4):
    """MPEG-2 video with two AC-3 sound tracks in a transport stream."""
    # Three inputs (picture, tone, tone), all mapped, with MPEG-2 video at 2 Mbit/s and AC-3 sound, written as MPEG-TS.
    ffmpeg(*picture(seconds), *tone(440, seconds), *tone(880, seconds), '-map', '0', '-map', '1', '-map', '2',
           '-c:v', 'mpeg2video', '-b:v', '2M', '-c:a', 'ac3', '-f', 'mpegts', str(path))


# Makes one recording for tests of picture shape. Inputs: path, seconds, shape ('4:3' or '16:9'), video codec, an optional
# first PID (to give the stream non-default packet labels), number of sound tracks and the first tone frequency.
# For MPEG-2 the shape is set with -aspect; for H.264 it is set with a sample aspect ratio (16/15 for 4:3, 64/45 for 16:9 on 720x576).
def make_recording(path, seconds=4, aspect='4:3', codec='mpeg2video', start_pid=None, sounds=2, frequency=440):
    """One recording: video of one shape and AC-3 sound tracks, in a transport stream."""
    # Video options: MPEG-2 at 2 Mbit/s with the display aspect given, or libx264 with a sample aspect ratio filter.
    video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', aspect) if codec == 'mpeg2video' else (
        '-c:v', 'libx264', '-vf', 'setsar=' + ('16/15' if aspect == '4:3' else '64/45'))
    # With start_pid, set the first stream PID and put the programme map table (PMT) 16 below it; otherwise use FFmpeg's defaults.
    pids = ('-mpegts_start_pid', str(start_pid), '-mpegts_pmt_start_pid', str(start_pid - 16)) if start_pid else ()
    # Inputs: the picture, then one tone per sound track, each tone 440 Hz higher than the one before.
    ffmpeg(*picture(seconds), *(arg for number in range(sounds) for arg in tone(frequency + 440 * number, seconds)),
           # Map every input in order (the picture and each tone).
           *(arg for number in range(sounds + 1) for arg in ('-map', str(number))), *video, '-c:a', 'ac3',
           *pids, '-f', 'mpegts', str(path))


# Makes one stream whose picture shape changes part way, as a broadcast does with no splice. Each stretch is encoded alone,
# the raw video data is joined end to end, then wrapped with one continuous tone. Inputs: path, seconds per stretch, codec
# (mpeg2video, h264 or hevc) and the shapes in order. Side effects: temporary files next to the output, deleted at the end.
def make_continuous(path, seconds=2, codec='mpeg2video', shapes=('4:3', '16:9', '4:3')):
    """One stream whose picture shape changes inside it, as a broadcast does with no splice: each stretch is encoded
    on its own and the video data is put end to end before it is wrapped with its sound."""
    # Temporary files go beside the output.
    folder = Path(path).parent
    # Name of the raw video format FFmpeg reads for each codec ('mpegvideo' for MPEG-2).
    form = {'mpeg2video': 'mpegvideo', 'h264': 'h264', 'hevc': 'hevc'}[codec]
    # Name of the writer for the raw format; only MPEG-2 differs.
    writer = {'mpegvideo': 'mpeg2video'}.get(form, form)
    # The joined raw video data.
    joined = bytearray()
    # One encode per shape.
    for number, shape in enumerate(shapes):
        # Temporary file for this stretch.
        part = folder / f'{Path(path).stem}-{number}.{form}'
        # Video options: MPEG-2 with this display aspect, or an H.264 or HEVC encode whose sample aspect ratio gives the shape.
        video = ('-c:v', 'mpeg2video', '-b:v', '2M', '-aspect', shape) if codec == 'mpeg2video' else (
            '-c:v', 'libx264' if codec == 'h264' else 'libx265', '-vf', 'setsar=' + ('16/15' if shape == '4:3' else '64/45'),
            *(() if codec == 'h264' else ('-x265-params', 'log-level=error')))
        # Encode one stretch as a raw video stream.
        ffmpeg(*picture(seconds), *video, '-f', writer, str(part))
        # Append its bytes to the joined data.
        joined += part.read_bytes()
        # Delete the temporary stretch.
        part.unlink()
    # The joined raw video file.
    whole = folder / f'{Path(path).stem}-all.{form}'
    # Write it out.
    whole.write_bytes(bytes(joined))
    # Reading options for the joined MPEG-2 stream: generate presentation times (+genpts), 25 pictures a second, raw format.
    source = ('-fflags', '+genpts', '-r', '25', '-f', form, '-i', str(whole))
    # H.264 and HEVC need decode times, which a raw stream lacks, so they go through a temporary MP4 first.
    if codec != 'mpeg2video':
        # H.264 and HEVC need their decode times, which an MP4 holds and a raw stream does not.
        # Temporary MP4 path.
        staged = whole.with_suffix('.mp4')
        # Copy the raw video into the MP4 with a 25 pictures a second clock.
        ffmpeg('-r', '25', '-f', form, '-i', str(whole), '-c', 'copy', '-f', 'mp4', str(staged))
        # Use the MP4 as the picture input from now on.
        source = ('-i', str(staged))
    # Wrap the video with a continuous tone as AC-3 in a transport stream; the video is copied, not re-encoded.
    ffmpeg(*source, *tone(440, seconds * len(shapes)), '-map', '0:v', '-map', '1:a',
           '-c', 'copy', '-c:a', 'ac3', '-f', 'mpegts', str(path))
    # Delete the joined raw file.
    whole.unlink()
    # Delete the temporary MP4 if there was one.
    if codec != 'mpeg2video':
        # The staged file.
        staged.unlink()


# Makes a transport stream with two programmes: One (video and one sound) and Two (video and two sounds). Input: path and length.
# FFmpeg's -program option groups the output streams by their numbers (0 to 4) into programmes.
def make_programmes(path, seconds=2):
    """A transport stream with two programmes: One (video, sound) and Two (video, two sound tracks)."""
    # Five inputs: picture, tone 440, picture, tone 660, tone 880.
    ffmpeg(*picture(seconds), *tone(440, seconds), *picture(seconds), *tone(660, seconds), *tone(880, seconds),
           # Map all five, MPEG-2 video and AC-3 sound.
           '-map', '0', '-map', '1', '-map', '2', '-map', '3', '-map', '4', '-c:v', 'mpeg2video', '-c:a', 'ac3',
           # Programme 1 holds streams 0 and 1; programme 2 holds streams 2, 3 and 4.
           '-program', 'title=One:program_num=1:st=0:st=1', '-program', 'title=Two:program_num=2:st=2:st=3:st=4',
           # Write as MPEG-TS.
           '-f', 'mpegts', str(path))


# Joins two files end to end, as a recorder or the 'cat' command would. Inputs: the two source paths and the output path.
# Reads both completely into memory (fine for test files).
def join_files(first, second, path):
    """Two recordings end to end, as a recorder or `cat` would write them."""
    # Write the bytes of the first followed by the bytes of the second.
    Path(path).write_bytes(Path(first).read_bytes() + Path(second).read_bytes())


# Makes a recording whose picture subtitles appear rarely, so the subtitle packets have long gaps (#178 S3). Inputs: path, seconds.
def make_recording_with_subtitles(path, seconds=8):
    """One recording with picture subtitles that appear rarely (#178 S3): private-data packets with long gaps."""
    # Imported here, not at the top, so tests that do not need it do not load it.
    import matroska_fixtures
    # A temporary .sup file (the Blu-ray PGS subtitle format) beside the output.
    sup = Path(path).with_suffix('.sup')
    # Write a PGS stream with subtitles at 0.0-0.1 s and 6.5-7.2 s.
    matroska_fixtures.pgs_stream(sup, shown_at=((0.0, 0.1), (6.5, 7.2)))
    # Inputs: picture, tone, subtitle file; map all three.
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), '-map', '0', '-map', '1', '-map', '2',
           # Copy the subtitle data as it is (-c:s copy) into the transport stream.
           '-c:v', 'mpeg2video', '-b:v', '2M', '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', str(path))
    # Delete the temporary file.
    sup.unlink()


# Makes a damaged copy of a transport stream: removes three video packets and corrupts the bytes of two more. Inputs: clean
# file, output path, and 'later' to move the damage later in the file. Output: a new file. Needs more than 400 video packets
# after 'later', or an IndexError results.
def make_damaged(clean, path, later=0):
    """Remove three video packets and corrupt the bytes of two more, then write the result. `later` moves the damage
    that many video packets further into the file."""
    # The whole clean file.
    data = Path(clean).read_bytes()
    # Split into 188-byte packets (the range stops before a partial last packet).
    packets = [data[at:at + PACKET] for at in range(0, len(data) - PACKET + 1, PACKET)]
    # Numbers of the packets on PID 256 (0x100), FFmpeg's default for the video stream; PID = low 5 bits of byte 1 shifted up 8, plus byte 2.
    video = [number for number, packet in enumerate(packets) if ((packet[1] & 0x1F) << 8 | packet[2]) == 256]
    # Three video packets to remove (100th, 101st and 300th after 'later').
    removed = {video[later + 100], video[later + 101], video[later + 300]}
    # Two video packets to corrupt (the 200th and 400th).
    corrupted = {video[later + 200], video[later + 400]}
    # Packets that survive.
    kept = []
    # Walk through every packet.
    for number, packet in enumerate(packets):
        # A removed packet is skipped.
        if number in removed:
            # Skip it (continue).
            continue
        # A corrupted packet is changed in place.
        if number in corrupted:
            # Invert (XOR 0xFF) bytes 20 to 59 of the packet, keeping the packet header and its length.
            packet = packet[:20] + bytes(byte ^ 0xFF for byte in packet[20:60]) + packet[60:]
        # Keep it.
        kept.append(packet)
    # Write the damaged file.
    Path(path).write_bytes(b''.join(kept))


# Makes a copy with bytes flipped inside chosen video packets only: no packet is removed, so counts and continuity counters
# are unchanged and the transport stays valid while a decoder meets bad data. 'which' lists the video packet numbers.
def corrupt_video_packets(clean, path, which):
    """Flip bytes inside the chosen video packets (counted among the video PID's own), leaving the packet count and
    continuity alone, so that a decoder meets bad data but the transport does not break."""
    # The whole file, editable.
    data = bytearray(Path(clean).read_bytes())
    # Start offsets of every packet on the video PID 256.
    video = [at for at in range(0, len(data), PACKET) if ((data[at + 1] & 0x1F) << 8 | data[at + 2]) == 256]
    # For each chosen video packet:
    for number in which:
        # Its offset.
        at = video[number]
        # Invert bytes 40 to 99 of that packet (after the header and into the payload).
        data[at + 40:at + 100] = bytes(byte ^ 0xFF for byte in data[at + 40:at + 100])
    # Write the copy.
    Path(path).write_bytes(bytes(data))


# Makes a 192-byte-packet Blu-ray style file (M2TS) with H.264 video, 5.1 Blu-ray PCM (16 or 24 bit) and 5.1 AC-3.
# Inputs: path, seconds and bits (16 or anything else for 24). Six different tones stand in for the six channels.
def make_disc(path, seconds=4, bits=24):
    """A 192-byte-packet Blu-ray style file: H.264, 5.1 Blu-ray PCM of 16 or 24 bits, and 5.1 AC-3."""
    # The channel layout name for FFmpeg.
    layout = '5.1'
    # Six tone inputs of different frequencies (300 to 800 Hz).
    inputs = [arg for number in range(6) for arg in tone(300 + 100 * number, seconds)]
    # Sample format: 16-bit, or 32-bit (which the Blu-ray PCM encoder stores as 24).
    fmt = 's16' if bits == 16 else 's32'
    # The picture, six tones, then a filter: merge the six tones into one 5.1 stream, set the sample format and layout, and split it into two copies [a] and [b].
    ffmpeg(*picture(seconds), *inputs, '-filter_complex',
           f'[1][2][3][4][5][6]amerge=inputs=6,aformat=sample_fmts={fmt}:channel_layouts={layout},asplit[a][b]',
           # Map the picture and both copies; encode [a] as Blu-ray PCM and [b] as AC-3; H.264 video.
           '-map', '0', '-map', '[a]', '-map', '[b]', '-c:v', 'libx264', '-c:a:0', 'pcm_bluray', '-c:a:1', 'ac3',
           # MPEG-TS with the m2ts option, which adds a 4-byte timestamp to each packet (192 bytes).
           '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))


# Makes a Blu-ray style file with H.264 and Blu-ray PCM in the channel layout asked for (#178 M1). Inputs: path, layout name, seconds.
def make_disc_layout(path, layout, seconds=2):
    """A Blu-ray style file with H.264 and Blu-ray PCM laid out as asked (#178 M1)."""
    # One 300 Hz tone input with a filter that sets 32-bit samples and the layout.
    ffmpeg(*picture(seconds), '-f', 'lavfi', '-i', f'sine=f=300:d={seconds}:r=48000', '-af',
           f'aformat=sample_fmts=s32:channel_layouts={layout}', '-map', '0', '-map', '1', '-c:v', 'libx264',
           '-c:a', 'pcm_bluray', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))


# Makes a DVD style program stream (.vob) with MPEG-2 video and 16-bit DVD PCM sound. Inputs: path and seconds.
def make_dvd_pcm(path, seconds=2):
    """A DVD style program stream with MPEG-2 video and 16-bit DVD PCM."""
    # Two-channel DVD PCM with MPEG-2 video written as a VOB (DVD program stream).
    ffmpeg(*picture(seconds), *tone(440, seconds), '-c:v', 'mpeg2video', '-c:a', 'pcm_dvd', '-ac', '2', '-f', 'vob',
           str(path))


# Makes an M2TS file with H.264, AC-3 and a small PGS subtitle track of two pictures. Inputs: path and seconds.
def make_pgs_transport(path, seconds=3):
    """An M2TS file with H.264, AC-3 and a small PGS subtitle track (two pictures)."""
    # Imported here so tests that do not need it do not load it.
    import matroska_fixtures
    # A temporary .sup subtitle file.
    sup = Path(path).with_suffix('.sup')
    # Write the PGS stream (default two pictures).
    matroska_fixtures.pgs_stream(sup)
    # Inputs: picture, tone, subtitles; map all three.
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), '-map', '0', '-map', '1', '-map', '2',
           # Copy the subtitles; m2ts mode gives 192-byte packets.
           '-c:v', 'libx264', '-c:a', 'ac3', '-c:s', 'copy', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(path))
    # Delete the temporary file.
    sup.unlink()


# Rewrites a transport stream so every private-data track (stream type 0x06) becomes stream type 0x90, the type Blu-ray uses for PGS
# subtitles, with the programme map tables' CRC check values recalculated, and writes it in the 192-byte form. Inputs: source, target.
# Reason: FFmpeg writes PGS in the Blu-ray form only when there is one programme, so two-programme test files need this.
def mark_private_as_pgs(path, target):
    """Give every private-data track of a transport stream the stream type that Blu-ray uses for PGS subtitles, with
    the programme tables' check values recomputed. (FFmpeg writes PGS in the Blu-ray form only with one programme.)"""
    # The whole file, editable.
    data = bytearray(Path(path).read_bytes())
    # PIDs of the programme map tables, found from the programme list.
    tables = set()
    # First pass: walk every packet to find them.
    for at in range(0, len(data), PACKET):
        # One packet.
        packet = data[at:at + PACKET]
        # Only a packet on PID 0 (the programme association table) that starts a section (bit 0x40 of byte 1).
        if ((packet[1] & 0x1F) << 8 | packet[2]) == 0 and packet[1] & 0x40:
            # The section starts after the 4-byte header and the 1-byte pointer field, so at 5 + the pointer.
            start = 5 + packet[4]
            # End of the section's data, excluding its 4-byte CRC: start + 3 + section length - 4.
            end = start + 3 + ((packet[start + 1] & 15) << 8 | packet[start + 2]) - 4
            # Each entry after the 8-byte section header is 4 bytes: programme number then PMT PID.
            for place in range(start + 8, end, 4):
                # Skip programme number 0 (that entry points to the network table, not a programme).
                if packet[place] << 8 | packet[place + 1]:
                    # Remember the PMT PID (13 bits).
                    tables.add((packet[place + 2] & 0x1F) << 8 | packet[place + 3])
    # Second pass: rewrite every packet that carries a programme map table.
    for at in range(0, len(data), PACKET):
        # One packet.
        packet = data[at:at + PACKET]
        # Skip packets that are not on a programme map PID or do not start a section.
        if ((packet[1] & 0x1F) << 8 | packet[2]) not in tables or not packet[1] & 0x40:
            # Leave it alone.
            continue
        # Where the section starts, as above.
        start = 5 + packet[4]
        # Where its data ends, as above.
        end = start + 3 + ((packet[start + 1] & 15) << 8 | packet[start + 2]) - 4
        # Length of the programme-level descriptors (program_info_length).
        info = (packet[start + 10] & 15) << 8 | packet[start + 11]
        # The stream entries: stream type (1 byte), PID (2) and descriptor length (2) with descriptors.
        streams = bytearray(packet[start + 12 + info:end])
        # Position within the entries.
        place = 0
        # Walk entry by entry while a whole entry header fits.
        while place + 5 <= len(streams):
            # Type 0x06 is PES private data (what FFmpeg uses for PGS here).
            if streams[place] == 0x06:
                # Change it to 0x90, the Blu-ray PGS type.
                streams[place] = 0x90
            # Step to the next entry: 5 bytes plus the descriptor length.
            place += 5 + ((streams[place + 3] & 15) << 8 | streams[place + 4])
        # The "HDMV" registration is what tells FFmpeg that type 0x90 is a Blu-ray picture subtitle.
        # A new section start: the 10 first bytes of the old section, a programme descriptor of 6 bytes (a registration descriptor 0x05 of length 4), then the entries.
        body = bytearray(packet[start:start + 10]) + bytes([0xF0, 6, 0x05, 4]) + b'HDMV' + streams
        # Section length counts everything after the length field and includes the 4-byte CRC.
        size = len(body) - 3 + 4
        # Write the high 4 bits of the new length into byte 1, keeping the top 4 bits.
        body[1] = (body[1] & 0xF0) | (size >> 8)
        # Write the low 8 bits.
        body[2] = size & 255
        # Append the CRC-32.
        section = bytes(body) + crc32_mpeg(body).to_bytes(4, 'big')
        # Put the new section back into the packet.
        packet[start:start + len(section)] = section
        # Pad the rest of the packet with 0xFF (stuffing).
        for fill in range(start + len(section), PACKET):
            # Fill byte.
            packet[fill] = 0xFF
        # Put the rewritten packet back in the data.
        data[at:at + PACKET] = packet
    # FFmpeg reads the Blu-ray stream type as PGS only in the 192-byte form of a disc.
    # Write every packet with a 4-byte prefix (a placeholder timestamp 0,0,0,1) so each is 192 bytes.
    Path(target).write_bytes(b''.join(b'\0\0\0\1' + bytes(data[at:at + PACKET]) for at in range(0, len(data), PACKET)))


# Makes an M2TS file with two programmes, the first with a PGS subtitle track (#178 S2). Inputs: path and seconds.
def make_programmes_with_pgs(path, seconds=2):
    """Two programmes, the first with a PGS subtitle track (#178 S2)."""
    # Imported here so tests that do not need it do not load it.
    import matroska_fixtures
    # Temporary subtitle file.
    sup = Path(path).with_suffix('.sup')
    # Temporary transport stream before the stream type is changed.
    plain = Path(path).with_suffix('.ts')
    # Write the PGS stream.
    matroska_fixtures.pgs_stream(sup)
    # Inputs: picture, tone, subtitles, picture, tone; map all five.
    ffmpeg(*picture(seconds), *tone(440, seconds), '-i', str(sup), *picture(seconds), *tone(660, seconds),
           # Map each input in order.
           *(arg for number in range(5) for arg in ('-map', str(number))), '-c:v', 'libx264', '-c:a', 'ac3',
           '-c:s', 'copy', '-program', 'title=One:program_num=1:st=0:st=1:st=2',
           '-program', 'title=Two:program_num=2:st=3:st=4', '-f', 'mpegts', str(plain))
    # Delete the temporary subtitle file.
    sup.unlink()
    # Change the private-data track to the Blu-ray subtitle type and write the 192-byte result.
    mark_private_as_pgs(plain, path)
    # Delete the temporary transport stream.
    plain.unlink()


# Builds a 5-byte presentation time stamp as the MPEG-2 program stream stores it: a 4-bit prefix (2 means 'PTS only'), the 33-bit
# time on the 90 kHz clock in pieces of 3, 15 and 15 bits, and a marker bit of 1 after each piece. Input: prefix, time. Output: 5 bytes.
def stamp(prefix, value):
    # Byte 0: prefix, bits 32-30 of the time, marker bit; byte 1: bits 29-22.
    return bytes([(prefix << 4) | (((value >> 30) & 7) << 1) | 1, (value >> 22) & 255,
                  # Byte 2: bits 21-15 and marker; byte 3: bits 14-7; byte 4: bits 6-0 and marker.
                  (((value >> 15) & 127) << 1) | 1, (value >> 7) & 255, ((value & 127) << 1) | 1])


# Builds a 14-byte MPEG-2 program stream pack header (start code 0x000001BA) holding the system clock reference 'clock' (90 kHz units,
# 33 bits) with its markers, a fixed multiplex rate of 25200 (units of 50 bytes a second) and no stuffing.
def pack_header(clock):
    # Keep the low 33 bits of the clock.
    base = clock & ((1 << 33) - 1)
    # Six bytes: '01' marker, the clock split into 3, 15 and 15 bit groups with marker bits, and a zero extension with its marker.
    body = bytes([0x44 | (((base >> 30) & 7) << 3) | ((base >> 28) & 3), (base >> 20) & 255,
                  0x04 | (((base >> 15) & 31) << 3) | ((base >> 13) & 3), (base >> 5) & 255,
                  0x04 | ((base & 31) << 3), 1])
    # Programme multiplex rate in units of 50 bytes per second.
    rate = 25200
    # Start code, the six bytes, the 22-bit rate with two marker bits, then 0xF8 (reserved bits and zero stuffing).
    return b'\x00\x00\x01\xba' + body + bytes([(rate >> 14) & 255, (rate >> 6) & 255, ((rate & 63) << 2) | 3, 0xF8])


# Builds one MPEG-2 PES packet (a packet of elementary-stream data in a program stream). Inputs: stream id (0xE0 video, 0xBD private
# stream 1 for AC-3), the payload bytes and an optional presentation time. Output: bytes: start code, id, 16-bit length, header, payload.
def packet(stream, payload, time=None):
    # Header: flags 0x80 and no extras, or with a time: 0x80, 0x80 (PTS present) and a header length of 5 followed by the 5-byte stamp.
    head = bytes([0x80, 0, 0]) if time is None else bytes([0x80, 0x80, 5]) + stamp(2, time)
    # Header plus payload.
    body = head + payload
    # Start code 00 00 01, the stream id, the length as a big-endian 16-bit number ('>H'), then the body.
    return b'\x00\x00\x01' + bytes([stream]) + struct.pack('>H', len(body)) + body


# Finds where each start code 00 00 01 followed by the byte 'code' occurs in a byte string. Input: data and the code byte.
# Output: list of offsets. Used to find MPEG-2 pictures (code 0x00), sequence headers (0xB3) and group-of-pictures headers (0xB8).
def starts(data, code):
    # The results and the first start code prefix.
    found, at = [], data.find(b'\x00\x00\x01')
    # Keep going while a start code was found with a code byte after it.
    while 0 <= at < len(data) - 3:
        # Is the byte after the three-byte prefix the wanted code?
        if data[at + 3] == code:
            # Record the offset.
            found.append(at)
        # Search for the next prefix after this one.
        at = data.find(b'\x00\x00\x01', at + 3)
    # Return all offsets.
    return found


# Writes an MPEG-2 program stream by hand with two AC-3 sound tracks. Inputs: path, seconds, 'late' (offsets in the sound, counted in
# 1000-byte steps, whose packet is stamped one frame late: two frames then share a time) and kind (unused here). FFmpeg makes the
# picture and the sound as raw files first. Side effects: temporary .m2v and .ac3 files beside the output, deleted afterwards.
def make_program(path, seconds=4, late=(), kind='vob'):
    """An MPEG-2 program stream with two AC-3 sound tracks written by hand, one frame per about 1.3 packets.

    A packet in `late` (counted in 1000-byte steps of the sound) is stamped with the time of the next frame, which
    is the fault measured in C.2: two frames then share a time. FFmpeg's own writer never makes it.
    """
    # Temporary files go beside the output.
    folder = Path(path).parent
    # Temporary raw video file.
    video = folder / f'{Path(path).name}.m2v'
    # Encode the video as a raw MPEG-2 stream with no B-frames and a group of pictures of 12.
    ffmpeg(*picture(seconds), '-c:v', 'mpeg2video', '-b:v', '2M', '-bf', '0', '-g', '12', '-f', 'mpeg2video', str(video))
    # Raw bytes of each sound track.
    sound = []
    # Two tones, 440 and 880 Hz.
    for number, frequency in enumerate((440, 880)):
        # Temporary raw AC-3 file.
        raw = folder / f'{Path(path).name}.{number}.ac3'
        # Encode the tone as raw AC-3 at 192 kbit/s.
        ffmpeg(*tone(frequency, seconds), '-c:a', 'ac3', '-b:a', '192k', '-f', 'ac3', str(raw))
        # Keep its bytes.
        sound.append(raw.read_bytes())
        # Delete the temporary file.
        raw.unlink()
    # The elementary video stream as bytes.
    es = video.read_bytes()
    # Delete the temporary video file.
    video.unlink()
    # frame = bytes in one AC-3 frame at 192 kbit/s (768), ticks = 90 kHz clock units in one frame (2880 = 32 ms), chunk = bytes of sound per packet, lead = starting offset of 45000 (0.5 s).
    frame, ticks, chunk, lead = 768, 2880, 1000, 45000
    # Offsets of every picture start code (0x00).
    pictures = starts(es, 0)
    # Offsets of sequence headers (0xB3) and group of pictures headers (0xB8), in order.
    headers = sorted(starts(es, 0xB3) + starts(es, 0xB8))
    # Where each picture's data is cut from the stream.
    cuts = []
    # For each picture:
    for number, at in enumerate(pictures):
        # Headers lying between the previous picture and this one.
        near = [h for h in headers if (pictures[number - 1] if number else -1) < h < at]
        # A picture's data starts at the first such header (so the header travels with its picture), else at the picture itself (or 0 for the first).
        cuts.append(min(near) if near else (0 if number == 0 else at))
    # The end of the last picture is the end of the data.
    cuts.append(len(es))
    # Packets with their time and order so they can be interleaved.
    events = []
    # For each picture:
    for number in range(len(pictures)):
        # Presentation time: lead plus 3600 ticks per picture (40 ms, 25 pictures a second).
        time = lead + number * 3600
        # A video packet (stream id 0xE0) with that time, order 0 so it sorts before sound at the same time.
        events.append((time, 0, packet(0xE0, es[cuts[number]:cuts[number + 1]], time)))
    # For each sound track:
    for number, raw in enumerate(sound):
        # Cut it into 1000-byte pieces.
        for at in range(0, len(raw), chunk):
            # This piece.
            piece = raw[at:at + chunk]
            # Offset of the first frame that starts at or after this piece's start (ceiling division; -(-a // b) rounds up).
            first = -(-at // frame) * frame
            # If a frame starts inside this piece, the piece gets a time.
            if first < at + len(piece):
                # Time of that frame, one frame later when this piece is listed in 'late': this is the fault being made.
                time = lead + (first // frame) * ticks + (ticks if at in late else 0)
                # How many frame starts fall inside the piece.
                count = (at + len(piece) - first + frame - 1) // frame
                # Private-stream header of four bytes: substream number, frame count, then the 16-bit pointer to the first frame (counted from the last byte of the pointer).
                payload = bytes([0x80 + number, count]) + struct.pack('>H', first - at + 1) + piece
                # Add the packet with its time; order 1 or 2 for the track, so sound sorts after video.
                events.append((time, 1 + number, packet(0xBD, payload, time)))
            # Otherwise no frame starts in this piece:
            else:
                # It gets no time of its own (the time given is only used for ordering): ordered at the time of the frame it continues.
                events.append((lead + at // frame * ticks, 1 + number,
                               packet(0xBD, bytes([0x80 + number, 0, 0, 0]) + piece)))
    # Sort by time, then by order.
    events.sort(key=lambda event: event[:2])
    # The output bytes and the running clock.
    out, clock = bytearray(), 0
    # For each packet in order:
    for time, _, data in events:
        # The clock reference runs 0.4 seconds (36000 ticks) before the time stamp and never goes backwards or below 0.
        clock = max(clock, time - 36000, 0)
        # Write a pack header, then the packet.
        out += pack_header(clock) + data
    # End the stream with the program end code 0x000001B9.
    out += b'\x00\x00\x01\xb9'
    # Write the file.
    Path(path).write_bytes(out)


# CRC-32 as the MPEG-2 systems standard defines it for programme tables and guide sections: polynomial 0x04C11DB7, start value all ones,
# no bit reversal, no final inversion. Input: bytes. Output: an int of 32 bits.
def crc32_mpeg(data):
    """The check value that ends every programme table section."""
    # Start value.
    crc = 0xFFFFFFFF
    # One byte at a time.
    for byte in data:
        # Mix the byte into the top 8 bits.
        crc ^= byte << 24
        # Process its 8 bits.
        for _ in range(8):
            # Shift left; when the top bit was set, also XOR the polynomial; keep 32 bits.
            crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    # Return the check value.
    return crc


# Adds a programme to the programme list (PAT) that was never recorded, as a recorder that keeps the whole multiplex's list does
# (#178 S1). Inputs: source, output, new programme number (default 7) and its PMT PID (default 0x1100). Writes a new file.
def add_empty_programme(source, path, number=7, pmt_pid=0x1100):
    """The same recording whose programme list also names a programme that was never recorded, as a recorder that keeps
    the whole multiplex's list does (#178 S1)."""
    # The whole file, editable.
    data = bytearray(Path(source).read_bytes())
    # Walk every packet.
    for at in range(0, len(data), PACKET):
        # One packet.
        packet = data[at:at + PACKET]
        # Only packets on PID 0 that start a section.
        if ((packet[1] & 0x1F) << 8 | packet[2]) != 0 or not packet[1] & 0x40:
            # Skip all others.
            continue
        # Section start after the 4-byte header and pointer field.
        start = 5 + packet[4]
        # Section length from its 12 bits.
        length = (packet[start + 1] & 15) << 8 | packet[start + 2]
        # The section without its CRC.
        body = bytes(packet[start:start + 3 + length - 4])
        # The new list entry: programme number, then the PMT PID with three reserved bits set (0xE0).
        extra = bytes([number >> 8, number & 255, 0xE0 | pmt_pid >> 8, pmt_pid & 255])
        # The section with the entry added.
        new = bytearray(body + extra)
        # New section length, counting the new CRC.
        size = len(new) - 3 + 4
        # Write the high 4 bits of the length.
        new[1] = (new[1] & 0xF0) | (size >> 8)
        # Write the low 8 bits.
        new[2] = size & 255
        # Append the new CRC-32.
        section = bytes(new) + crc32_mpeg(new).to_bytes(4, 'big')
        # Put it in the packet.
        packet[start:start + len(section)] = section
        # Pad the rest with 0xFF.
        for place in range(start + len(section), PACKET):
            # Fill byte.
            packet[place] = 0xFF
        # Put the packet back.
        data[at:at + PACKET] = packet
    # Write the copy.
    Path(path).write_bytes(bytes(data))


# ---- synthetic service information (P34): sections built by hand, as FFmpeg writes none of the guide ----

# Converts a date and time to the 5 bytes the guide tables use: the Modified Julian Date (16 bits, from the formula in ETSI EN 300 468)
# then hours, minutes and seconds each in BCD (binary coded decimal, two digits of 4 bits each). Input: a datetime. Output: 5 bytes.
def mjd_time(when):
    """A time as the tables state it: modified Julian date, then hours, minutes and seconds in BCD."""
    # Year counted from 1900, month and day.
    year, month, day = when.year - 1900, when.month, when.day
    # The formula treats January and February as months 13 and 14 of the year before.
    carry = 1 if month in (1, 2) else 0
    # The Modified Julian Date formula.
    mjd = 14956 + day + int((year - carry) * 365.25) + int((month + 1 + carry * 12) * 30.6001)
    # Helper: a two-digit number as BCD.
    bcd = lambda value: ((value // 10) << 4) | (value % 10)
    # Two bytes of date, then three bytes of time.
    return bytes([mjd >> 8, mjd & 255, bcd(when.hour), bcd(when.minute), bcd(when.second)])


# Builds one table section: a table id, a 12-bit length and the body; 'extended' adds the 4-byte CRC-32 and the 0xF0 flag bits. Input: table id,
# bytes after the three header bytes and whether it is an extended section. Output: bytes.
def section(table, body, extended=True):
    """One section with its length and check value. `body` follows the three header bytes."""
    # Section length: the body, plus the CRC if there is one.
    size = len(body) + (4 if extended else 0)
    # Header: table id, flag bits plus the high 4 bits of the length, the low 8 bits of the length.
    head = bytes([table, (0xF0 if extended else 0x70) | size >> 8, size & 255])
    # Header and body.
    whole = head + body
    # With a CRC, append it; without one (the time table) return as is.
    return whole + crc32_mpeg(whole).to_bytes(4, 'big') if extended else whole


# Builds a descriptor: tag, length and body.
def descriptor(tag, body):
    # Tag and length bytes, then the body.
    return bytes([tag, len(body)]) + body


# Builds a short event descriptor (tag 0x4D): language, event name and short text. 'prefix' is an optional text-coding prefix; with a prefix the
# text is encoded as UTF-8, otherwise Latin-1.
def short_event(name, text, language=b'eng', prefix=b''):
    # Encode name and text, each with the prefix.
    name, text = prefix + name.encode('latin-1' if not prefix else 'utf-8'), prefix + text.encode('latin-1' if not prefix else 'utf-8')
    # Language, name length and name, text length and text.
    return descriptor(0x4D, language + bytes([len(name)]) + name + bytes([len(text)]) + text)


# Builds an extended event descriptor (tag 0x4E): a descriptor number and the last number in one byte, language, an empty item list and the text.
def extended_event(number, last, text, language=b'eng'):
    # Encode the text.
    encoded = text.encode('latin-1')
    # Number and last number share one byte, then language, a 0 length for the item list, then text length and text.
    return descriptor(0x4E, bytes([number << 4 | last]) + language + b'\x00' + bytes([len(encoded)]) + encoded)


# Builds an event information table section (the programme guide). Inputs: service number, events as (start, minutes, running status,
# descriptors), table id (0x4E is the current and next event of this stream) and section number. Output: bytes with CRC.
def eit_section(service, events, table=0x4E, number=0):
    """events: [(start, minutes, running status, [descriptors])]."""
    # Service id, version byte, section numbers, stream and network ids, last table id.
    body = bytes([service >> 8, service & 255, 0xC1, number, 0, 0, 1, 0, 1, 0, table])
    # For each event, numbered from 1.
    for number_, (start, minutes, running, descriptors) in enumerate(events, 1):
        # All its descriptors joined.
        joined = b''.join(descriptors)
        # Event id, start time, duration as hours and minutes in BCD with 0 seconds, then the running status and descriptor length.
        body += (bytes([0, number_]) + mjd_time(start) + bytes([minutes // 60 // 10 << 4 | minutes // 60 % 10,
                                                                  minutes % 60 // 10 << 4 | minutes % 60 % 10, 0])
                 + bytes([running << 5 | len(joined) >> 8, len(joined) & 255]) + joined)
    # Wrap in a section with its CRC.
    return section(table, body)


# Builds a service description table: names of channels. Table 0x46 is the one for other transport streams. 'others' lists more services
# as (id, provider, name). Output: bytes with CRC.
def sdt_section(service, provider, name, table=0x42, others=()):
    """A service description table. table 0x46 is the one for other transport streams. others is more services as
    (id, provider, name), so that one table can list several channels."""
    # Stream id, version, section numbers, network id and a reserved byte.
    body = bytes([0, 1, 0xC1, 0, 0, 0, 1, 0xFF])
    # The main service followed by the others.
    for number, who, what in ((service, provider, name), *others):
        # A service descriptor (tag 0x48): type 1 (digital television), provider name and service name, each with a length.
        inner = descriptor(0x48, bytes([1, len(who)]) + who.encode() + bytes([len(what)]) + what.encode())
        # Service id, a reserved byte and the running status 'running' with the descriptor length.
        body += bytes([number >> 8, number & 255, 0xFC]) + bytes([0x80 | len(inner) >> 8, len(inner) & 255]) + inner
    # Wrap in a section with its CRC.
    return section(table, body)


# Builds a time and date table (the broadcaster's clock), which has no CRC. Input: a datetime.
def tdt_section(when):
    # Table 0x70 with the five-byte time.
    return section(0x70, mjd_time(when), extended=False)


# Builds a time offset table: the clock plus a local time offset descriptor for country GBR. Inputs: a datetime and the offset in minutes
# (default 60). The next offset is fixed at 1 hour.
def tot_section(when, offset_minutes=60):
    # Split the offset into hours and minutes.
    hours, minutes = divmod(abs(offset_minutes), 60)
    # Helper: BCD.
    bcd = lambda value: ((value // 10) << 4) | (value % 10)
    # Local time offset descriptor (tag 0x58): country, region byte, the offset in BCD, the time of change and the next offset (01:00).
    inner = descriptor(0x58, b'GBR' + bytes([0x02, bcd(hours), bcd(minutes)]) + mjd_time(when) + b'\x01\x00')
    # The clock then the descriptor length and the descriptor.
    body = mjd_time(when) + bytes([0xF0 | len(inner) >> 8, len(inner) & 255]) + inner
    # Table 0x73 with CRC.
    return section(0x73, body)


# Splits a section into 188-byte transport packets on one PID, each with its own continuity counter. Inputs: PID, the section and
# the counter to start from. Output: a list of packets.
def packets_of(pid, data, counter=0):
    """A section split into transport packets, each with its counter."""
    # Start: add a one-byte pointer field (0) in front of the section (the 'if True' always chooses that); 'first' is not used.
    out, first, data = [], True, b'\x00' + data if True else data
    # Split into pieces of 184 bytes (188 minus the 4-byte header).
    for at in range(0, len(data), 184):
        # Pad the last piece with 0xFF.
        chunk = data[at:at + 184].ljust(184, b'\xff')
        # Header: sync byte 0x47, 'starts a section' flag on the first packet only, the PID, and 'payload only' (0x10) with the counter's low 4 bits.
        head = bytes([0x47, (0x40 if at == 0 else 0) | pid >> 8, pid & 255, 0x10 | counter & 15])
        # Add the packet.
        out.append(head + chunk)
        # Next counter.
        counter += 1
    # Return the packets.
    return out


# Puts a programme guide in front of a recording: an event table on PID 0x12, a time and date table and a time offset table on PID 0x14 and,
# optionally, a service description table on PID 0x11. Inputs: source, output, service, time, events, table id and optional services
# (keyword arguments for sdt_section). 'events' must be given: the default None would fail. Writes a new file.
def add_guide(source, path, service=1, when=None, events=None, table=0x4E, services=None):
    """The recording with an event table and a clock put in front of it. `events` as eit_section takes them. table
    0x4F or 0x60 to 0x6F makes the event table for other transport streams. `services` is a service description
    table to put in front too: a dictionary of the keyword arguments of sdt_section."""
    # Imported here so tests that do not use it do not load it.
    from datetime import datetime, timezone
    # Default time: 6 May 2026 20:30 UTC.
    when = when or datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
    # The sections with their PIDs.
    sections = [(0x12, eit_section(service, events, table)), (0x14, tdt_section(when)), (0x14, tot_section(when))]
    # With services...
    if services:
        # ...put the description table first (insert at 0).
        sections.insert(0, (0x11, sdt_section(**services)))
    # Packets, and a continuity counter per PID.
    packets, counters = [], {}
    # For each section:
    for pid, data in sections:
        # Make its packets, starting at that PID's counter.
        made = packets_of(pid, data, counters.get(pid, 0))
        # Advance the counter.
        counters[pid] = counters.get(pid, 0) + len(made)
        # Collect the packets.
        packets += made
    # Write the guide packets followed by the original file.
    Path(path).write_bytes(b''.join(packets) + Path(source).read_bytes())
