# Tests for the DVD disc reader (src/engine/disc_dvd.py) against the stage 1 synthetic test DVD.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_dvd

The disc is made at test time by tests/disc_fixtures (needs FFmpeg; skipped without it). The libdvdread cross-check runs only
on our own generated disc and is skipped when libdvdread is not installed (decision D-479). No decryption of any kind."""
# ctypes calls libdvdread (test only); os, random, shutil, struct, tempfile and unittest are the usual helpers.
import ctypes
import os
import random
import shutil
import struct
import tempfile
import unittest
from unittest import mock

import disc_dvd
from disc_fixtures import clips, disc_checker, dvd_maker, protected_looking
import test_disc_crosscheck as crosscheck

# Seconds per clip in the fixture disc.
SECONDS = 1


# Build a fresh disc in a temporary folder removed when the test ends.
# Input: the test case. Output: the folder. Side effects: writes the disc.
def _fresh(case):
    """A new synthetic DVD folder."""
    folder = tempfile.mkdtemp(prefix="discdvd-test-")
    case.addCleanup(shutil.rmtree, folder, True)
    dvd_maker.build_dvd(folder, SECONDS)
    return folder


# The data sectors of a clip (no navigation placeholders, no padding), as the maker laid them out.
# Input: scene name. Output: list of 2048-byte sectors. No side effects.
def _clip_data(name):
    """Expected content of one scene."""
    colour, pitch = dvd_maker.SCENES[name]
    _head, data = dvd_maker._clip_sectors(clips.dvd_clip(colour, SECONDS, pitch))
    return [s for s in data if s[14:18] != b"\x00\x00\x01\xbe"]


# Split joined sector bytes into sectors, dropping navigation and padding packs.
# Input: bytes. Output: list of sectors. No side effects.
def _data_only(blob):
    """Picture and sound sectors only."""
    sectors = [blob[i:i + 2048] for i in range(0, len(blob), 2048)]
    return [s for s in sectors if not disc_dvd.is_nav_pack(s) and s[14:18] != b"\x00\x00\x01\xbe"]


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ListingTests(unittest.TestCase):
    """What the reader says about the plain synthetic disc."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once and describe it."""
        cls.folder = tempfile.mkdtemp(prefix="discdvd-listing-")
        dvd_maker.build_dvd(cls.folder, SECONDS)
        cls.info = disc_dvd.describe_disc(cls.folder)
        cls.by_id = {v["id"]: v for v in cls.info["versions"]}

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    def test_shape_matches_the_bluray_reader(self):
        """The top-level keys are the same as disc_bluray.describe_disc's."""
        import disc_bluray
        expected = {"kind", "protection", "readable", "supported", "unsupported", "notes", "errors", "programs", "versions"}
        self.assertTrue(expected <= set(self.info))
        self.assertEqual(self.info["kind"], "dvd")
        self.assertTrue(self.info["readable"] and self.info["supported"])
        self.assertEqual(self.info["errors"], [])
        self.assertTrue(hasattr(disc_bluray, "describe_disc"))

    def test_four_titles_with_chapters_angles_and_times(self):
        """4 titles, 3 angles, chapters 4/4/2/3, each 4 seconds on the angle 1 path."""
        self.assertEqual(sorted(self.by_id), ["title01", "title02", "title03", "title04"])
        self.assertEqual([len(self.by_id[i]["chapters"]) for i in sorted(self.by_id)], [4, 4, 2, 3])
        for version in self.by_id.values():
            self.assertEqual(version["angles"], 3)
            self.assertTrue(version["has_angles"])
            self.assertEqual(version["duration_seconds"], 4.0)
        self.assertEqual([c["start_seconds"] for c in self.by_id["title01"]["chapters"]], [0.0, 1.0, 2.0, 3.0])
        self.assertEqual([c["start_seconds"] for c in self.by_id["title04"]["chapters"]], [0.0, 1.0, 2.0])

    def test_may_choose_scenes_marks(self):
        """Titles 3 (disc commands) and 4 (not one sequential chain) are marked; 1 and 2 are not."""
        flags = {i: v["may_choose_scenes"] for i, v in self.by_id.items()}
        self.assertEqual(flags, {"title01": False, "title02": False, "title03": True, "title04": True})
        self.assertTrue(any("commands" in r for r in self.by_id["title03"]["may_choose_reasons"]))
        self.assertEqual(self.by_id["title03"]["command_counts"], {"pre": 2, "post": 0, "cell": 1})
        self.assertTrue(self.by_id["title04"]["not_one_sequential_chain"])
        self.assertEqual(self.by_id["title04"]["chains"], [4, 5])

    def test_seamless_interleaved_and_angle_blocks(self):
        """Cell flags and the angle block are reported."""
        one = self.by_id["title01"]
        self.assertTrue(one["has_interleaved"])
        self.assertEqual(one["seamless_joins"], 2)
        self.assertEqual(len(one["angle_blocks"]), 1)
        self.assertEqual(one["angle_blocks"][0]["angle_count"], 3)
        self.assertTrue(one["angle_blocks"][0]["seamless_angle_change"])
        self.assertEqual([i["angle"] for i in one["items"]], [None, 1, None, None])
        self.assertTrue(one["items"][3]["time_stamp_break"])

    def test_streams(self):
        """One AC-3 stereo audio stream, no subtitles, PAL 352x288."""
        one = self.by_id["title01"]
        self.assertEqual([(a["codec"], a["channels"]) for a in one["audio"]], [("Dolby Digital", 2)])
        self.assertEqual(one["subtitles"], [])
        self.assertEqual((one["video"][0]["picture"], one["video"][0]["standard"]), ("352x288", "PAL"))

    def test_shared_scenes_and_duplicates(self):
        """The director's cut shares 3 seconds with the theatrical cut and differs in the last scene; titles 3 and 4 repeat title 1's path."""
        self.assertEqual(self.by_id["title03"]["duplicate_of"], "title01")
        self.assertEqual(self.by_id["title04"]["duplicate_of"], "title01")
        self.assertIsNone(self.by_id["title01"]["duplicate_of"])
        share = next(s for s in self.by_id["title02"]["shares"] if s["with"] == "title01")
        self.assertEqual(share["shared_seconds"], 3.0)
        self.assertEqual(share["shared_clips"], ["vts01-vob1-cell1", "vts01-vob1-cell2", "vts01-vob1-cell3", "vts01-vob1-cell4",
                                           "vts01-vob1-cell5"])
        self.assertEqual([d["clip"] for d in share["different_here"]], ["vts01-vob1-cell7"])
        self.assertEqual(share["different_here"][0]["start_seconds"], 3.0)

    def test_cell_address_shape_is_reported(self):
        """Our fixture has one spanning entry per cell."""
        self.assertEqual(self.info["cell_address_shape"], "one-per-cell")

    def test_agrees_with_the_independent_checker(self):
        """Chain count and cell sectors equal what the independent checker parsed."""
        disc = disc_dvd.DvdDisc(self.folder)
        checked = disc_checker.read_dvd(self.folder)
        vts = disc.vts[1]
        self.assertEqual(len(vts["chains"]), len(checked["chains"]))
        for number, chain in enumerate(checked["chains"], 1):
            mine = vts["chains"][number]
            self.assertEqual([(c["first"], c["last_end"]) for c in mine["cells"]],
                             [(c["first"], c["last_end"]) for c in chain["cells"]])
            self.assertEqual(mine["next_pgc"], chain["next_pgc"])


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class AngleWalkTests(unittest.TestCase):
    """Reading the runs for one angle gives exactly that angle's picture and sound."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once and open it."""
        cls.folder = tempfile.mkdtemp(prefix="discdvd-walk-")
        dvd_maker.build_dvd(cls.folder, SECONDS)
        cls.disc = disc_dvd.DvdDisc(cls.folder)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    # Read every run of a title/angle and return the picture and sound sectors in order.
    def _content(self, title, angle):
        """Data sectors the runs give."""
        out = []
        for segment in self.disc.angle_runs(title, angle):
            out += _data_only(b"".join(self.disc.read_runs(1, segment["runs"])))
        return out

    def test_each_angle_gives_its_own_scene(self):
        """Title 1, angles 1 to 3: intro, that angle, outro, theatrical scene, byte for byte."""
        for angle in (1, 2, 3):
            expected = _clip_data("intro") + _clip_data("angle%d" % angle) + _clip_data("outro") + _clip_data("theatrical")
            self.assertEqual(self._content(1, angle), expected, "angle %d" % angle)

    def test_directors_cut_uses_the_other_branch_scene(self):
        """Title 2 ends with the director's-cut scene, and its slices skip the theatrical slices."""
        expected = _clip_data("intro") + _clip_data("angle1") + _clip_data("outro") + _clip_data("directors")
        self.assertEqual(self._content(2, 1), expected)

    def test_chained_title_follows_both_chains(self):
        """Title 4 (chain 4 then chain 5) plays the same pictures as title 1."""
        self.assertEqual(self._content(4, 2), self._content(1, 2))

    def test_runs_are_slices_not_one_span_for_interleaved_cells(self):
        """An angle cell is several separate runs (it skips the other angles' slices)."""
        segment = self.disc.angle_runs(1, 2)[1]
        self.assertEqual(segment["angle"], 2)
        self.assertEqual(len(segment["runs"]), dvd_maker.ANGLE_SLICES)
        other = self.disc.angle_runs(1, 1)[1]
        for a in segment["runs"]:
            for b in other["runs"]:
                self.assertTrue(a[1] < b[0] or b[1] < a[0])

    def test_angle_beyond_the_block_falls_back_to_angle_one(self):
        """Angle 9 on a 3-angle block plays angle 1, as libdvdnav does (so does angle 0)."""
        self.assertEqual(self._content(1, 9), self._content(1, 1))
        self.assertEqual(self._content(1, 0), self._content(1, 1))
        self.assertNotEqual(self._content(1, 9), self._content(1, 3))

    def test_unknown_title_is_a_clear_error(self):
        """No crash for a title the disc does not have."""
        with self.assertRaises(disc_dvd.DiscError):
            self.disc.angle_runs(99, 1)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class CellAddressShapeTests(unittest.TestCase):
    """The walker works whether the cell address table has one entry per cell or one per contiguous piece."""

    # Rewrite the cell address table of a copy so it lists every contiguous piece of every cell on its own.
    def _split_table(self, folder):
        """Patch VTS_01_0.IFO (and its BUP) with per-piece address entries built from the navigation packs."""
        path = os.path.join(folder, "VIDEO_TS", "VTS_01_0.IFO")
        with open(path, "rb") as handle:
            ifo = bytearray(handle.read())
        with open(os.path.join(folder, "VIDEO_TS", "VTS_01_1.VOB"), "rb") as handle:
            vob = handle.read()
        info = disc_checker.read_dvd(folder)
        pieces = []
        for nav in info["navs"]:
            cell = vob[nav * 2048 + 0x407 + 0x1B]
            unit_end = nav + struct.unpack_from(">I", vob, nav * 2048 + 0x407 + 8)[0]
            if pieces and pieces[-1][0] == cell and pieces[-1][2] + 1 == nav:
                pieces[-1][2] = unit_end
            else:
                pieces.append([cell, nav, unit_end])
        body = b"".join(struct.pack(">HBBII", 1, cell, 0, first, last) for cell, first, last in pieces)
        table = struct.pack(">HHI", 1, 0, 7 + len(body)) + body
        at = struct.unpack_from(">I", ifo, 0xE0)[0] * 2048
        room = (struct.unpack_from(">I", ifo, 0xE4)[0] - struct.unpack_from(">I", ifo, 0xE0)[0]) * 2048
        self.assertLessEqual(len(table), room)
        ifo[at:at + room] = table + b"\x00" * (room - len(table))
        for name in ("VTS_01_0.IFO", "VTS_01_0.BUP"):
            with open(os.path.join(folder, "VIDEO_TS", name), "wb") as handle:
                handle.write(ifo)
        return len(pieces)

    def test_per_piece_table_gives_the_same_runs(self):
        """Same runs and same bytes with a per-piece table; the shape is reported as one-per-piece."""
        folder = _fresh(self)
        plain = disc_dvd.DvdDisc(folder)
        expected = {a: [s["runs"] for s in plain.angle_runs(1, a)] for a in (1, 2, 3)}
        count = self._split_table(folder)
        self.assertGreater(count, 7)
        disc = disc_dvd.DvdDisc(folder)
        self.assertEqual(disc.vts[1]["cell_address_shape"], "one-per-piece")
        self.assertEqual(disc.describe()["cell_address_shape"], "one-per-piece")
        for angle in (1, 2, 3):
            self.assertEqual([s["runs"] for s in disc.angle_runs(1, angle)], expected[angle])


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ProtectionTests(unittest.TestCase):
    """Protected-looking copies are refused before data is extracted; padding packs are not mistaken for protection."""

    def test_plain_disc_with_padding_packs_is_not_refused(self):
        """The fixture holds padding packs (byte 0x14 is 0xFF there) and is read normally."""
        folder = _fresh(self)
        self.assertGreater(disc_checker.read_dvd(folder)["padding"], 0)
        verdict = disc_dvd.check_protection(folder)
        self.assertFalse(verdict["protected"])
        self.assertGreater(verdict["sampled_packs"], 0)
        self.assertTrue(disc_dvd.describe_disc(folder)["readable"])

    def test_scrambled_copy_is_refused_after_a_handful_of_reads(self):
        """Scrambling bits on video, audio and private packs: refused, nothing extracted, no title walked."""
        plain = _fresh(self)
        folder = tempfile.mkdtemp(prefix="discdvd-prot-")
        self.addCleanup(shutil.rmtree, folder, True)
        shutil.rmtree(folder)
        protected_looking.copy_disc(plain, folder)
        self.assertGreater(protected_looking.mark_dvd_scrambled(folder, every=5), 0)
        total = os.path.getsize(os.path.join(folder, "VIDEO_TS", "VTS_01_1.VOB")) // 2048
        reads = []
        real = disc_dvd._read_stream_bytes

        def counting(path, offset, length):
            """Record every read of video data."""
            reads.append(length // 2048)
            return real(path, offset, length)

        with mock.patch.object(disc_dvd, "_read_stream_bytes", counting):
            info = disc_dvd.describe_disc(folder)
        self.assertTrue(info["protection"]["protected"])
        self.assertEqual(info["protection"]["reasons"], ["scrambled"])
        self.assertFalse(info["readable"])
        self.assertEqual(info["versions"], [])
        self.assertIn("copy-protected", info["errors"][0])
        # Only a small sample was looked at: far fewer sectors than the disc holds, and no navigation walk or full read.
        self.assertLess(sum(reads), total // 2)
        self.assertLessEqual(len(reads), 12)

    def test_read_runs_refuses_on_a_protected_disc(self):
        """Even asking for data directly is refused."""
        plain = _fresh(self)
        folder = tempfile.mkdtemp(prefix="discdvd-prot2-")
        self.addCleanup(shutil.rmtree, folder, True)
        shutil.rmtree(folder)
        protected_looking.copy_disc(plain, folder)
        protected_looking.mark_dvd_scrambled(folder, every=3)
        disc = disc_dvd.DvdDisc(folder)
        with self.assertRaises(disc_dvd.DiscProtected):
            list(disc.read_runs(1, [(0, 5)]))

    def test_unreadable_video_is_refused_with_the_plain_wording(self):
        """A read error becomes 'could not be read; this often means copy protection', not a crash."""
        folder = _fresh(self)

        def broken(path, offset, length):
            """Pretend the drive failed."""
            raise OSError("input/output error")

        with mock.patch.object(disc_dvd, "_read_stream_bytes", broken):
            info = disc_dvd.describe_disc(folder)
        self.assertTrue(info["protection"]["protected"])
        self.assertEqual(info["protection"]["reasons"], ["read_error"])
        self.assertIn("could not be read; this often means copy protection", info["errors"][0])


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class DamagedFileTests(unittest.TestCase):
    """Cut-short or damaged information files give a clear error and never a crash."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once and keep the two information files' bytes."""
        cls.folder = tempfile.mkdtemp(prefix="discdvd-damage-")
        dvd_maker.build_dvd(cls.folder, SECONDS)
        with open(os.path.join(cls.folder, "VIDEO_TS", "VIDEO_TS.IFO"), "rb") as handle:
            cls.vmg = handle.read()
        with open(os.path.join(cls.folder, "VIDEO_TS", "VTS_01_0.IFO"), "rb") as handle:
            cls.vts = handle.read()

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    def test_every_truncation_is_a_clear_error(self):
        """Cutting either file anywhere short gives DiscError."""
        for cut in list(range(0, len(self.vmg), 97)) + [len(self.vmg) - 1]:
            with self.assertRaises(disc_dvd.DiscError):
                disc_dvd.parse_vmg(self.vmg[:cut])
        for cut in list(range(0, len(self.vts), 211)) + [len(self.vts) - 1]:
            with self.assertRaises(disc_dvd.DiscError):
                disc_dvd.parse_vts(self.vts[:cut])

    def test_random_damage_never_crashes(self):
        """Flipping bytes at random gives a result or a DiscError, never another kind of exception."""
        rng = random.Random(7)
        for _ in range(400):
            for raw, parser in ((self.vmg, disc_dvd.parse_vmg), (self.vts, disc_dvd.parse_vts)):
                data = bytearray(raw)
                for _flip in range(rng.randint(1, 6)):
                    data[rng.randrange(len(data))] = rng.randrange(256)
                try:
                    parser(bytes(data))
                except disc_dvd.DiscError:
                    pass

    def test_disc_with_cut_short_ifo_reports_an_error(self):
        """A whole disc whose title set file is cut short (and has no backup) is described as unreadable with a reason."""
        folder = _fresh(self)
        for name in ("VTS_01_0.IFO", "VTS_01_0.BUP"):
            with open(os.path.join(folder, "VIDEO_TS", name), "r+b") as handle:
                handle.truncate(3000)
        info = disc_dvd.describe_disc(folder)
        self.assertFalse(info["readable"])
        self.assertEqual(info["versions"], [])
        self.assertIn("cut short", info["errors"][0])

    def test_backup_copy_is_used_when_the_ifo_is_cut_short(self):
        """The BUP backup of a damaged IFO is used."""
        folder = _fresh(self)
        with open(os.path.join(folder, "VIDEO_TS", "VTS_01_0.IFO"), "r+b") as handle:
            handle.truncate(100)
        self.assertEqual(len(disc_dvd.describe_disc(folder)["versions"]), 4)

    def test_short_video_file_is_a_clear_error(self):
        """A video file cut short makes the disc unreadable with a reason, not a crash."""
        folder = _fresh(self)
        with open(os.path.join(folder, "VIDEO_TS", "VTS_01_1.VOB"), "r+b") as handle:
            handle.truncate(20 * 2048)
        info = disc_dvd.describe_disc(folder)
        self.assertFalse(info["readable"])
        self.assertTrue(info["errors"])

    def test_not_a_dvd_folder(self):
        """A folder with no VIDEO_TS raises DiscError."""
        folder = tempfile.mkdtemp(prefix="discdvd-empty-")
        self.addCleanup(shutil.rmtree, folder, True)
        with self.assertRaises(disc_dvd.DiscError):
            disc_dvd.describe_disc(folder)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
@unittest.skipUnless(os.path.exists(crosscheck.LIBDVDREAD), "libdvdread is not installed: cross-check skipped")
class LibdvdreadAgreementTests(unittest.TestCase):
    """Our reader and libdvdread read the same facts from our own generated disc (test only, D-479)."""

    @classmethod
    def setUpClass(cls):
        """Build the disc, open it with our reader and with libdvdread."""
        cls.folder = tempfile.mkdtemp(prefix="discdvd-xcheck-")
        dvd_maker.build_dvd(cls.folder, SECONDS)
        cls.disc = disc_dvd.DvdDisc(cls.folder)
        cls.lib = ctypes.CDLL(crosscheck.LIBDVDREAD)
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

    def test_titles_chapters_angles(self):
        """Title table: angles, chapters, title set, title number and the not-sequential bit."""
        count, _z, _l, titles = struct.unpack("<HHIQ", crosscheck._mem(crosscheck._field(self.vmg, 1), 16))
        rows = [struct.unpack("<BBHHBBI", crosscheck._mem(titles + 12 * i, 12)) for i in range(count)]
        mine = self.disc.vmg["titles"]
        self.assertEqual(count, len(mine))
        for row, title in zip(rows, mine):
            self.assertEqual((row[1], row[2], row[4], row[5]), (title["angles"], title["chapters"], title["vts"], title["vts_title"]))
            # libdvdread keeps the type byte bit-mirrored in memory on this Mac: file bit 6 is memory bit 1.
            self.assertEqual(bool(row[0] & 0x02), title["not_sequential"])

    def test_chains_cells_and_chapters(self):
        """Chains: programs, cells, links, command presence and every cell's four sector numbers; chapters per title."""
        pgcit = crosscheck._field(self.vts, 11)
        count, _z, _l, srp = struct.unpack("<HHIQ", crosscheck._mem(pgcit, 16))
        mine = self.disc.vts[1]
        self.assertEqual(count, len(mine["chains"]))
        for index in range(count):
            _id, _b, _m, _s, pgc = struct.unpack("<BBHIQ", crosscheck._mem(srp + 16 * index, 16))
            chain = mine["chains"][index + 1]
            programs, cells = struct.unpack("<BB", crosscheck._mem(pgc + 2, 2))
            self.assertEqual((programs, cells), (len(chain["program_map"]), len(chain["cells"])))
            self.assertEqual(struct.unpack("<H", crosscheck._mem(pgc + 156, 2))[0], chain["next_pgc"])
            commands, program_map, playback, position = struct.unpack("<QQQQ", crosscheck._mem(pgc + 236, 32))
            self.assertEqual(bool(commands), bool(chain["pre"] or chain["post"] or chain["cell_commands"]))
            self.assertEqual(list(crosscheck._mem(program_map, programs)), chain["program_map"])
            for number, cell in enumerate(chain["cells"]):
                first, ilvu_end, last_start, last_end = struct.unpack("<IIII", crosscheck._mem(playback + 24 * number, 24)[8:24])
                self.assertEqual((first, ilvu_end, last_start, last_end),
                                 (cell["first"], cell["first_ilvu_end"], cell["last_start"], cell["last_end"]))
                self.assertEqual(crosscheck._mem(position + 4 * number, 4)[3], cell["cell_id"])
        ptt = crosscheck._field(self.vts, 10)
        count, _z, _l, titles = struct.unpack("<HHIQ", crosscheck._mem(ptt, 16))
        for index in range(count):
            n, chapters_at = struct.unpack("<HQ", crosscheck._mem(titles + 10 * index, 10))
            pairs = [struct.unpack("<HH", crosscheck._mem(chapters_at + 4 * i, 4)) for i in range(n)]
            self.assertEqual(pairs, mine["ptt"][index])

    def test_cell_address_table(self):
        """libdvdread's cell address entries equal ours."""
        table = crosscheck._field(self.vts, 13)
        count_bytes = struct.unpack("<HHIQ", crosscheck._mem(table, 16))
        entries = count_bytes[3]
        number = (count_bytes[2] + 1 - 8) // 12
        theirs = {}
        for i in range(number):
            vob, cell, _z, first, last = struct.unpack("<HBBII", crosscheck._mem(entries + 12 * i, 12))
            theirs.setdefault((vob, cell), []).append((first, last))
        self.assertEqual(theirs, self.disc.vts[1]["cell_addresses"])

    def test_navigation_packs(self):
        """For every navigation pack, libdvdread's DSI fields equal the ones our walker uses."""
        with open(os.path.join(self.folder, "VIDEO_TS", "VTS_01_1.VOB"), "rb") as handle:
            vob = handle.read()
        checked = 0
        for nav in disc_checker.read_dvd(self.folder)["navs"]:
            raw = vob[nav * 2048:(nav + 1) * 2048]
            out = ctypes.create_string_buffer(2048)
            self.lib.navRead_DSI(out, raw[0x407:0x407 + 1017])
            dsi = out.raw
            mine = disc_dvd.parse_nav(raw)
            category, ilvu_ea, ilvu_sa, size = struct.unpack("<HIIH", dsi[0x20:0x2C])
            self.assertEqual((category, ilvu_ea), (mine["category"], mine["ilvu_end"]))
            self.assertEqual(ilvu_sa & 0xFFFFFFFF, mine["next_ilvu"] & 0xFFFFFFFF)
            self.assertEqual(struct.unpack("<I", dsi[0x13A:0x13E])[0], mine["next_vobu"])
            theirs = [struct.unpack("<IH", dsi[0xB4 + 6 * i:0xBA + 6 * i]) for i in range(9)]
            self.assertEqual([(a & 0xFFFFFFFF, s) for a, s in theirs], [(a & 0xFFFFFFFF, s) for a, s in mine["angles"]])
            checked += 1
        self.assertGreater(checked, 20)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ImageTests(unittest.TestCase):
    """A disc image mounted read-only by the caller is read like a folder."""

    def test_mounted_iso_is_listed_and_detached(self):
        """Make an ISO, mount it read-only at a private mount point, describe it, detach in finally."""
        import subprocess
        folder = _fresh(self)
        work = tempfile.mkdtemp(prefix="discdvd-iso-")
        self.addCleanup(shutil.rmtree, work, True)
        try:
            iso = dvd_maker.make_iso(folder, os.path.join(work, "disc.iso"))
        except Exception as problem:
            self.skipTest("could not make an ISO here: %s" % problem)
        mount = os.path.join(work, "mnt")
        os.makedirs(mount)
        done = subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", mount, iso],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        if done.returncode != 0:
            self.skipTest("could not mount the image here: %s" % done.stderr.strip())
        try:
            info = disc_dvd.describe_disc(mount)
            self.assertTrue(info["readable"])
            self.assertEqual(len(info["versions"]), 4)
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", mount], stdout=subprocess.PIPE, stderr=subprocess.PIPE)


# Patch one byte of the title table in both copies of the manager file (the file and its backup) of a disc folder.
# Input: disc folder, title number (1-based), offset inside that title's 12-byte entry, new byte value. Side effects: edits the copy.
def _patch_title_entry(folder, title, offset, value):
    """Change one byte of one title-table entry."""
    for name in ("VIDEO_TS.IFO", "VIDEO_TS.BUP"):
        path = os.path.join(folder, "VIDEO_TS", name)
        with open(path, "rb") as handle:
            data = bytearray(handle.read())
        data[2048 + 8 + (title - 1) * 12 + offset] = value
        with open(path, "wb") as handle:
            handle.write(bytes(data))


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ReviewFixTests(unittest.TestCase):
    """Fixes from the Opus review of stages 2 and 3."""

    def test_episodes_start_at_their_own_programme(self):
        """One chain, two titles: title 2 starts at its first chapter's cell (5), is not a duplicate, and shares that scene."""
        folder = tempfile.mkdtemp(prefix="discdvd-ep-")
        self.addCleanup(shutil.rmtree, folder, True)
        dvd_maker.build_episodes_dvd(folder, SECONDS)
        info = disc_dvd.describe_disc(folder)
        by_id = {v["id"]: v for v in info["versions"]}
        one, two = by_id["title01"], by_id["title02"]
        self.assertEqual([i["cell_index"] for i in one["items"]], [1, 2, 5])
        self.assertEqual([i["cell_index"] for i in two["items"]], [5])
        self.assertEqual(two["duration_seconds"], 1.0)
        self.assertEqual([c["start_seconds"] for c in two["chapters"]], [0.0])
        self.assertEqual([c["start_seconds"] for c in one["chapters"]], [0.0, 1.0, 2.0])
        self.assertIsNone(two["duplicate_of"])
        share = next(s for s in two["shares"] if s["with"] == "title01")
        self.assertEqual(share["same_items"], [(0, 2)])
        self.assertEqual(share["different_here"], [])
        disc = disc_dvd.DvdDisc(folder)
        self.assertEqual([seg["cell_index"] for seg in disc.angle_runs(2, 1)], [5])
        self.assertEqual([seg["cell_index"] for seg in disc.angle_runs(1, 1)], [1, 2, 5])

    def test_angle_items_list_every_angle_cell(self):
        """The angle block's item names all three cells in clips, angle 1 first; angle_blocks is kept."""
        folder = _fresh(self)
        info = disc_dvd.describe_disc(folder)
        one = {v["id"]: v for v in info["versions"]}["title01"]
        self.assertEqual(one["items"][1]["clips"], ["vts01-vob1-cell2", "vts01-vob1-cell3", "vts01-vob1-cell4"])
        self.assertEqual(one["items"][1]["angles"], 3)
        self.assertEqual(len(one["angle_blocks"]), 1)

    def test_shares_shape_has_the_shared_keys(self):
        """Every shares entry has the keys both readers use."""
        info = disc_dvd.describe_disc(_fresh(self))
        for version in info["versions"]:
            for share in version["shares"]:
                self.assertEqual(sorted(share), ["different_here", "same_items", "shared_clips", "shared_seconds", "with"])
            self.assertIn("may_choose_reasons", version)
            self.assertIn("warnings", version)
        self.assertIn("warnings", info)
        self.assertEqual(info["cell_address_shape"], "one-per-cell")

    def test_title_type_bits_for_buttons_and_jumps_flag_may_choose(self):
        """Type byte bit 3 (buttons) and bit 2 (jump, link or call) each add a reason and mark the title."""
        for bit, words in ((0x08, "buttons"), (0x04, "jump, link or call")):
            folder = _fresh(self)
            _patch_title_entry(folder, 1, 0, bit)
            info = disc_dvd.describe_disc(folder)
            one = {v["id"]: v for v in info["versions"]}["title01"]
            self.assertTrue(one["may_choose_scenes"])
            self.assertTrue(any(words in r for r in one["may_choose_reasons"]), one["may_choose_reasons"])

    def test_title_naming_title_set_zero_or_a_missing_set_is_skipped(self):
        """Title 2 naming set 0 and title 3 naming set 7 are skipped with notes; titles 1 and 4 are still listed."""
        folder = _fresh(self)
        _patch_title_entry(folder, 2, 6, 0)
        _patch_title_entry(folder, 3, 6, 7)
        info = disc_dvd.describe_disc(folder)
        self.assertTrue(info["readable"])
        self.assertEqual(sorted(v["id"] for v in info["versions"]), ["title01", "title04"])
        self.assertTrue(any("Title 2" in n and "skipped" in n for n in info["notes"]))
        self.assertTrue(any("Title 3" in n and "skipped" in n for n in info["notes"]))

    def test_no_flag_byte_pack_gives_a_warning(self):
        """When the protection sample finds no pack with a flags byte, the verdict warns and says so in the listing."""
        folder = _fresh(self)
        with mock.patch.object(disc_dvd, "has_flags_byte", lambda sector: False):
            info = disc_dvd.describe_disc(folder)
        self.assertFalse(info["protection"]["protected"])
        self.assertTrue(any("No readable data was found" in w for w in info["warnings"]))
        self.assertEqual(disc_dvd.describe_disc(folder)["warnings"], [])

    def test_angle_runs_refuses_a_protected_disc_before_reading_navigation_packs(self):
        """A scrambled copy: angle_runs raises DiscProtected and parse_nav is never called."""
        folder = _fresh(self)
        protected_looking.mark_dvd_scrambled(folder)
        disc = disc_dvd.DvdDisc(folder)
        with mock.patch.object(disc_dvd, "parse_nav", side_effect=AssertionError("navigation pack read")):
            with self.assertRaises(disc_dvd.DiscProtected):
                disc.angle_runs(1, 1)
            with self.assertRaises(disc_dvd.DiscProtected):
                disc.walk_cell(1, disc.vts[1]["chains"][1]["cells"][1], 1)

    def test_read_runs_refuses_a_title_set_the_check_never_sampled(self):
        """Reading runs of a title set that was not sampled is refused."""
        disc = disc_dvd.DvdDisc(_fresh(self))
        self.assertFalse(disc.check_protection()["protected"])
        with self.assertRaises(disc_dvd.DiscProtected):
            list(disc.read_runs(9, [(0, 0)]))
        self.assertTrue(list(disc.read_runs(1, [(0, 0)])))

    def test_addresses_are_sign_bit_plus_size(self):
        """Backward addresses use the top bit and the rest as size; 0x7FFFFFFF is none; forward is unchanged."""
        folder = _fresh(self)
        with open(os.path.join(folder, "VIDEO_TS", "VTS_01_1.VOB"), "rb") as handle:
            vob = handle.read()
        sector = next(vob[i:i + 2048] for i in range(0, len(vob), 2048) if disc_dvd.is_nav_pack(vob[i:i + 2048]))
        for raw, wanted in ((0x80000005, -5), (0x7FFFFFFF, 0), (0x00000010, 16), (0xFFFFFFFF, 0), (0x80000000, 0)):
            patched = bytearray(sector)
            struct.pack_into(">I", patched, 0x407 + 0x26, raw)
            struct.pack_into(">I", patched, 0x407 + 0xB4, raw)
            nav = disc_dvd.parse_nav(bytes(patched))
            self.assertEqual(nav["next_ilvu"], wanted, hex(raw))
            self.assertEqual(nav["angles"][0][0], wanted, hex(raw))

    def test_listing_errors_are_plain_disc_errors(self):
        """A folder that cannot be listed gives the disc error with the protection wording, not an OSError."""
        folder = _fresh(self)
        real = os.listdir

        def failing(path="."):
            """Fail for the VIDEO_TS folder only."""
            if str(path).endswith("VIDEO_TS"):
                raise OSError("input/output error")
            return real(path)
        with mock.patch("os.listdir", failing):
            with self.assertRaises(disc_dvd.DiscError) as raised:
                disc_dvd.DvdDisc(folder)
        self.assertIn("could not be read; this often means copy protection", str(raised.exception))

    def test_one_error_class_for_both_readers(self):
        """Both readers raise the one class in disc_common, under their own old names."""
        import disc_bluray
        import disc_common
        self.assertIs(disc_dvd.DiscError, disc_common.DiscError)
        self.assertIs(disc_dvd.DiscFormatError, disc_common.DiscError)
        self.assertTrue(issubclass(disc_bluray.DiscFormatError, disc_common.DiscError))
        self.assertTrue(issubclass(disc_dvd.DiscProtected, disc_common.DiscError))

    def test_oversized_information_file_is_refused_plainly(self):
        """A file over the limit is not read, and the message says so."""
        import disc_common
        folder = _fresh(self)
        with mock.patch.object(disc_common, "MAX_INFO_BYTES", 100):
            with self.assertRaises(disc_dvd.DiscError) as raised:
                disc_dvd.DvdDisc(folder)
        self.assertIn("far bigger", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
