# Test-only: copies of a test disc that LOOK protected, so refusals can be tested. They hold no real protection.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Harmless marker changes only. Nothing is scrambled or encrypted and no key material exists; the app's refusal checks look
only for these marks (a flag bit, a file's existence), exactly as plan section 3 describes."""
# os walks folders; shutil copies a disc folder.
import os
import shutil

# The sector size on a DVD.
SECTOR = 2048
# Text written into the marker files so nobody mistakes them for real protection data.
NOTE = b"TEST MARKER ONLY: no real protection data. MeedyaMuxer test fixture.\n"


# Copy a disc folder to a new place.
# Input: source and destination folders (the destination must not exist). Output: the destination. Side effects: copies files.
def copy_disc(src, dst):
    """Copy a disc folder tree without touching the source."""
    shutil.copytree(src, dst)
    return dst


# Say whether a DVD sector starts a packet that has a flags byte (video, audio or private stream 1) right after the pack header.
# Input: the sector bytes. Output: True or False. Padding (0xBE) and navigation packs (0xBB then 0xBF) have no flags byte
# there and are never marked.
def has_flags_byte(sector):
    """True for a pack whose first packet is video 0xE0-0xEF, audio 0xC0-0xDF or private stream 1 0xBD."""
    if sector[14:17] != b"\x00\x00\x01":
        return False
    stream = sector[17]
    return stream == 0xBD or 0xC0 <= stream <= 0xEF


# Set the "scrambled" mark (the two scrambling bits in the byte at offset 0x14) on some packs of every VOB in a DVD folder.
# Input: a DVD folder and how often to mark (every Nth eligible pack). Output: how many packs were marked.
# Side effects: edits the VOB files in that folder (a copy). The picture and sound bytes are not changed.
def mark_dvd_scrambled(folder, every=5):
    """Set 0x10 in the flags byte of every Nth eligible pack."""
    marked = 0
    video_ts = os.path.join(folder, "VIDEO_TS")
    for name in sorted(os.listdir(video_ts)):
        if not name.upper().endswith(".VOB"):
            continue
        path = os.path.join(video_ts, name)
        with open(path, "rb") as handle:
            data = bytearray(handle.read())
        seen = 0
        for start in range(0, len(data) - SECTOR + 1, SECTOR):
            if has_flags_byte(data[start:start + SECTOR]):
                if seen % every == 0:
                    data[start + 0x14] |= 0x10
                    marked += 1
                seen += 1
        with open(path, "wb") as handle:
            handle.write(data)
    return marked


# Add the AACS marker file (its existence is what a reader checks).
# Input: a Blu-ray folder. Output: nothing. Side effects: writes AACS/Unit_Key_RO.inf beside BDMV.
def add_aacs_marker(folder):
    """Write a marker file where an AACS disc keeps its unit key file."""
    os.makedirs(os.path.join(folder, "AACS"), exist_ok=True)
    with open(os.path.join(folder, "AACS", "Unit_Key_RO.inf"), "wb") as handle:
        handle.write(NOTE)


# Add the BD+ marker file.
# Input: a Blu-ray folder. Output: nothing. Side effects: writes BDSVM/00000.svm.
def add_bdplus_marker(folder):
    """Write a marker file where a BD+ disc keeps its first virtual machine file."""
    os.makedirs(os.path.join(folder, "BDSVM"), exist_ok=True)
    with open(os.path.join(folder, "BDSVM", "00000.svm"), "wb") as handle:
        handle.write(NOTE)


# Set a copy-permission bit (the top two bits of each 192-byte packet's first byte hold the field; 0x40 is set) on the first
# packet of every 32-packet unit of every clip.
# Input: a Blu-ray folder and how often to mark. Output: packets marked. Side effects: edits the .m2ts files (a copy).
def mark_bluray_copy_bits(folder, every=32):
    """Set 0x40 (a non-zero copy-permission field) in the extra header's first byte on every Nth packet; 32 packets is one 6144-byte unit, the first packet of which a reader checks."""
    marked = 0
    stream_dir = os.path.join(folder, "BDMV", "STREAM")
    for name in sorted(os.listdir(stream_dir)):
        path = os.path.join(stream_dir, name)
        with open(path, "rb") as handle:
            data = bytearray(handle.read())
        for index, start in enumerate(range(0, len(data) - 191, 192)):
            if index % every == 0:
                data[start] |= 0x40
                marked += 1
        with open(path, "wb") as handle:
            handle.write(data)
    return marked
