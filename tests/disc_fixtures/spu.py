# Test-only writer for one tiny DVD picture subtitle (a sub-picture unit) and the program-stream pack that carries it.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Makes a 16 x 8 pixel subtitle picture in the DVD sub-picture format (run-length coded, 2 bits a pixel) and wraps it in a pack
(private stream 1, sub-stream 0x20) so FFmpeg and our own join see a picture-subtitle track. Layout from the public descriptions
(dvd.sourceforge.net spu). Test only; it is never shipped and holds no protection of any kind."""
# struct packs the numbers.
import struct

# One DVD sector.
SECTOR = 2048


# The sub-picture unit itself: size, command table address, pixel data, two command sets (show, then hide).
# Input: nothing. Output: bytes. No side effects.
def sub_picture_unit():
    """A 16 x 8 solid-colour subtitle shown for about a second."""
    # Four lines for each of the two interlaced fields; each line is "colour 1 to the end of the line" (16 bits: 0x0001).
    field = b"\x00\x01" * 4
    pixels = field + field
    start = 4 + len(pixels)
    second = start + 4 + 1 + 3 + 3 + 7 + 5 + 1
    # First command set: delay 0, next set at `second`; start display, palette, alpha, area, pixel addresses, end.
    show = struct.pack(">HH", 0, second) + bytes([0x01]) + bytes([0x03, 0x01, 0x23]) + bytes([0x04, 0xFF, 0xF0]) \
        + bytes([0x05]) + (0 << 36 | 15 << 24 | 40 << 12 | 47).to_bytes(6, "big") \
        + bytes([0x06]) + struct.pack(">HH", 4, 4 + len(field)) + bytes([0xFF])
    # Second command set: after 100 ticks, stop display; next set is itself.
    hide = struct.pack(">HH", 100, second) + bytes([0x02, 0xFF])
    body = pixels + show + hide
    return struct.pack(">HH", 4 + len(body), start) + body


# One 2048-byte pack carrying the sub-picture unit.
# Input: the clock reference bytes (6, as in a pack header) and the presentation time in 90 kHz ticks. Output: 2048 bytes.
# The pack has a PES packet for private stream 1 with sub-stream id 0x20, then a padding packet to fill the sector.
def subpicture_pack(scr_bytes, pts):
    """The pack."""
    unit = sub_picture_unit()
    stamp = bytes([0x21 | ((pts >> 29) & 0x0E), (pts >> 22) & 0xFF, 0x01 | ((pts >> 14) & 0xFE), (pts >> 7) & 0xFF, 0x01 | ((pts << 1) & 0xFE)])
    pes_body = b"\x81\x80\x05" + stamp + b"\x20" + unit
    pes = b"\x00\x00\x01\xbd" + struct.pack(">H", len(pes_body)) + pes_body
    header = b"\x00\x00\x01\xba" + scr_bytes + b"\x01\x89\xc3" + b"\xf8"
    fill = SECTOR - len(header) - len(pes) - 6
    return header + pes + b"\x00\x00\x01\xbe" + struct.pack(">H", fill) + b"\xff" * fill
