# Test-time cross-checks of our OWN synthetic test discs with installed third-party disc readers (decision D-479).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Opens the generated test discs with libdvdread (through ctypes), libbluray (its bd_list_titles and bd_info programs) and
mkvmerge -J, and asserts they list what the makers intended. TEST ONLY: these tools are never shipped or used by the app.
They only ever read the harmless discs this suite generates into a temporary folder; the protected-looking copies are never
opened here, and no key or decryption library is touched (the plain discs hold no protection marks, so none is loaded).

Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_crosscheck"""
# ctypes calls libdvdread; json reads mkvmerge's answer; re picks apart bd_list_titles lines.
import ctypes
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

from disc_fixtures import bluray_maker, clips, disc_checker, dvd_maker

# Where Homebrew installs the readers on this Mac.
LIBDVDREAD = "/opt/homebrew/lib/libdvdread.dylib"
BD_LIST_TITLES = "/opt/homebrew/bin/bd_list_titles"
BD_INFO = "/opt/homebrew/bin/bd_info"
MKVMERGE = "/opt/homebrew/bin/mkvmerge"


# Read bytes from a C pointer, or raise if it is null.
# Input: a pointer (int) and a length. Output: bytes. No side effects.
def _mem(pointer, length):
    """Copy `length` bytes at a non-null pointer."""
    assert pointer, "unexpected null pointer from libdvdread"
    return ctypes.string_at(pointer, length)


# Read the n-th pointer field of an ifo_handle_t (the first 15 fields are pointers, 8 bytes each).
# Input: the handle pointer and the field index. Output: the pointer as an int (0 if null).
def _field(handle, index):
    """One pointer in the handle."""
    return struct.unpack("<Q", _mem(handle + 8 * index, 8))[0]


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
@unittest.skipUnless(os.path.exists(LIBDVDREAD), "libdvdread is not installed (brew install libdvdread): cross-check skipped")
class LibdvdreadCrossCheck(unittest.TestCase):
    """libdvdread opens our DVD and reads the same tables our own checker does."""

    @classmethod
    def setUpClass(cls):
        """Build the DVD once, open it with libdvdread and open the manager and title-set information files."""
        cls.folder = tempfile.mkdtemp(prefix="discfix-xdvd-")
        dvd_maker.build_dvd(cls.folder)
        cls.info = disc_checker.read_dvd(cls.folder)
        cls.lib = ctypes.CDLL(LIBDVDREAD)
        cls.lib.DVDOpen.restype = ctypes.c_void_p
        cls.lib.DVDOpen.argtypes = [ctypes.c_char_p]
        cls.lib.DVDClose.argtypes = [ctypes.c_void_p]
        cls.lib.ifoOpen.restype = ctypes.c_void_p
        cls.lib.ifoOpen.argtypes = [ctypes.c_void_p, ctypes.c_int]
        cls.lib.ifoClose.argtypes = [ctypes.c_void_p]
        cls.lib.navRead_DSI.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        cls.dvd = cls.lib.DVDOpen(cls.folder.encode())
        cls.vmg = cls.lib.ifoOpen(cls.dvd, 0)
        cls.vts = cls.lib.ifoOpen(cls.dvd, 1)

    @classmethod
    def tearDownClass(cls):
        """Close everything and remove the disc."""
        for handle in (cls.vmg, cls.vts):
            if handle:
                cls.lib.ifoClose(handle)
        if cls.dvd:
            cls.lib.DVDClose(cls.dvd)
        shutil.rmtree(cls.folder, True)

    def test_both_information_files_open(self):
        """ifoOpen succeeds for title 0 (the manager file) and title 1 (the title set)."""
        self.assertTrue(self.dvd)
        self.assertTrue(self.vmg, "libdvdread refused VIDEO_TS.IFO")
        self.assertTrue(self.vts, "libdvdread refused VTS_01_0.IFO")

    def test_title_table(self):
        """Four titles; angles 3; chapters 4, 4, 2, 3; titles 3 and 4 are the not-one-sequential-chain kind."""
        table = _field(self.vmg, 1)
        count, _zero, _last, titles = struct.unpack("<HHIQ", _mem(table, 16))
        self.assertEqual(count, 4)
        rows = [struct.unpack("<BBHHBBI", _mem(titles + 12 * i, 12)) for i in range(count)]
        # libdvdread keeps the type byte with its bits mirrored in memory on this Mac, so file bit 6 is memory bit 1.
        self.assertEqual([r[1] for r in rows], [3, 3, 3, 3])
        self.assertEqual([r[2] for r in rows], [4, 4, 2, 3])
        self.assertEqual([r[0] & 0x02 != 0 for r in rows], [False, False, True, True])
        self.assertEqual([(r[4], r[5]) for r in rows], [(1, 1), (1, 2), (1, 3), (1, 4)])
        # The title set's start sector: right after the manager set.
        self.assertEqual({r[6] for r in rows}, {dvd_maker.VMG_SECTORS})

    def test_chains_and_chapters(self):
        """Five chains; programs, cells, the next-chain link and the cell sectors match the maker; chapters per title match."""
        pgcit = _field(self.vts, 11)
        count, _zero, _last, srp = struct.unpack("<HHIQ", _mem(pgcit, 16))
        self.assertEqual(count, 5)
        chains = []
        for index in range(count):
            entry_id, _block, _mask, _start, pgc = struct.unpack("<BBHIQ", _mem(srp + 16 * index, 16))
            programs, cells = struct.unpack("<BB", _mem(pgc + 2, 2))
            next_pgc = struct.unpack("<H", _mem(pgc + 156, 2))[0]
            commands, _map, playback, _position = struct.unpack("<QQQQ", _mem(pgc + 236, 32))
            chains.append((entry_id, programs, cells, next_pgc, bool(commands), playback))
        self.assertEqual([c[0] for c in chains], [0x81, 0x82, 0x83, 0x84, 0x04])
        self.assertEqual([c[1] for c in chains], [4, 4, 2, 2, 1])
        self.assertEqual([c[2] for c in chains], [6, 6, 6, 4, 2])
        self.assertEqual([c[3] for c in chains], [0, 0, 0, 5, 0])
        self.assertEqual([c[4] for c in chains], [False, False, True, False, False])
        # Cell playback: category byte and the four sector numbers of every cell of chain 1 equal what the maker wrote.
        for index, cell in enumerate(self.info["chains"][0]["cells"]):
            raw = _mem(chains[0][5] + 24 * index, 24)
            first, ilvu_end, last_start, last_end = struct.unpack("<IIII", raw[8:24])
            self.assertEqual((first, ilvu_end, last_start, last_end),
                             (cell["first"], cell["first_ilvu_end"], cell["last_start"], cell["last_end"]))
        # Chapters per title.
        ptt = _field(self.vts, 10)
        count, _zero, _last, titles = struct.unpack("<HHIQ", _mem(ptt, 16))
        self.assertEqual(count, 4)
        chapters = [struct.unpack("<HQ", _mem(titles + 10 * i, 10))[0] for i in range(count)]
        self.assertEqual(chapters, [4, 4, 2, 3])
        # The cell address table and the VOBU address map were read too.
        self.assertTrue(_field(self.vts, 13))
        self.assertTrue(_field(self.vts, 14))

    def test_navigation_packs_parse_the_same(self):
        """libdvdread's own navigation-pack reader agrees with our fields on the first unit of angle 1 and on a plain unit."""
        with open(os.path.join(self.folder, "VIDEO_TS", "VTS_01_1.VOB"), "rb") as handle:
            vob = handle.read()
        first_angle = self.info["chains"][0]["cells"][1]["first"]
        for sector in (first_angle, self.info["chains"][0]["cells"][0]["first"]):
            raw = vob[sector * 2048:(sector + 1) * 2048]
            out = ctypes.create_string_buffer(2048)
            # The DSI data starts at byte 0x407 of the pack (after the sub-stream number).
            self.lib.navRead_DSI(out, raw[0x407:0x407 + 1017])
            dsi = out.raw
            lbn, vobu_ea = struct.unpack("<II", dsi[4:12])
            self.assertEqual((lbn, vobu_ea), (sector, struct.unpack(">I", raw[0x407 + 8:0x407 + 12])[0]))
            category, ilvu_ea, ilvu_sa, size = struct.unpack("<HIIH", dsi[0x20:0x2C])
            self.assertEqual(category, self.info["nav_category"][sector])
            self.assertEqual(ilvu_ea, self.info["nav_slice_end"][sector])
            if category & 0x4000:
                angle = [struct.unpack("<IH", dsi[0xB4 + 6 * i:0xBA + 6 * i]) for i in range(9)]
                self.assertEqual(angle, self.info["angle_tables"][2])
                self.assertGreater(ilvu_sa, 0)
            next_vobu = struct.unpack("<I", dsi[0x13A:0x13E])[0]
            self.assertEqual(next_vobu, self.info["nav_next"][sector])


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class LibblurayAndMkvmergeCrossCheck(unittest.TestCase):
    """libbluray and mkvmerge read our Blu-ray playlists."""

    @classmethod
    def setUpClass(cls):
        """Build the Blu-ray once."""
        cls.folder = tempfile.mkdtemp(prefix="discfix-xbd-")
        bluray_maker.build_bluray(cls.folder)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    @unittest.skipUnless(os.path.exists(BD_LIST_TITLES), "libbluray's bd_list_titles is not installed: cross-check skipped")
    def test_libbluray_lists_both_versions(self):
        """libbluray lists the theatrical and director's-cut playlists with 3 angles, 4 chapters and 4 play items, 8 seconds."""
        done = subprocess.run([BD_LIST_TITLES, "-a", self.folder], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        rows = re.findall(r"duration: (\d+):(\d+):(\d+) chapters:\s+(\d+) angles:\s+(\d+) clips:\s+(\d+) \(playlist: (\S+)\)",
                          done.stdout)
        self.assertTrue(rows, "no titles listed; output was: " + done.stdout + done.stderr)
        by_name = {r[6]: r for r in rows}
        self.assertIn("00000.mpls", by_name)
        self.assertIn("00001.mpls", by_name)
        for name in ("00000.mpls", "00001.mpls"):
            _h, _m, seconds, chapters, angles, items, _n = by_name[name]
            self.assertEqual((int(seconds), int(chapters), int(angles), int(items)), (8, 4, 3, 4))

    @unittest.skipUnless(os.path.exists(BD_INFO), "libbluray's bd_info is not installed: cross-check skipped")
    def test_libbluray_sees_an_unprotected_disc(self):
        """bd_info calls the plain disc a Blu-ray with no AACS and no BD+ (it is never run on the marked copies)."""
        done = subprocess.run([BD_INFO, self.folder], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        self.assertIn("BluRay detected     : yes", done.stdout)
        self.assertIn("AACS detected       : no", done.stdout)
        self.assertIn("BD+ detected        : no", done.stdout)

    @unittest.skipUnless(os.path.exists(MKVMERGE), "mkvmerge is not installed: cross-check skipped")
    def test_mkvmerge_reads_a_playlist(self):
        """mkvmerge -J accepts the playlist, joins four main-angle clips, 8 seconds, with chapters (it ignores the other angles)."""
        done = subprocess.run([MKVMERGE, "-J", os.path.join(self.folder, "BDMV", "PLAYLIST", "00000.mpls")],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        data = json.loads(done.stdout)
        self.assertEqual(data["errors"], [])
        properties = data["container"]["properties"]
        self.assertEqual(properties["playlist_duration"], 8_000_000_000)
        self.assertEqual([os.path.basename(f) for f in properties["playlist_file"]],
                         ["00001.m2ts", "00002.m2ts", "00005.m2ts", "00006.m2ts"])
        self.assertGreaterEqual(data["chapters"][0]["num_entries"], 3)
        self.assertEqual(sorted(t["type"] for t in data["tracks"]), ["audio", "video"])


if __name__ == "__main__":
    unittest.main()
