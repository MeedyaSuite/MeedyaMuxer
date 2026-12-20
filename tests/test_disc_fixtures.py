# Self-tests for the test-only disc makers (tests/disc_fixtures): each generated disc is parsed back by an independent reader.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_fixtures"""
# os and tempfile for throw-away disc folders; unittest runs the checks.
import os
import shutil
import tempfile
import unittest

from disc_fixtures import bluray_maker, clips, disc_checker, dvd_maker, protected_looking


# Build a fresh copy of a disc in a temporary folder that is removed after the test.
# Input: the test case, a build function. Output: the folder path.
def _fresh(case, build):
    """A disc folder removed when the test ends."""
    folder = tempfile.mkdtemp(prefix="discfix-test-")
    case.addCleanup(shutil.rmtree, folder, True)
    build(folder)
    return folder


# Hash every file of a folder (names and bytes) so two builds can be compared.
# Input: folder. Output: a sorted list of (relative path, bytes). No side effects.
def _tree(folder):
    """The folder's files and contents."""
    out = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(root, name)
            with open(path, "rb") as handle:
                out.append((os.path.relpath(path, folder), handle.read()))
    return sorted(out)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class DvdFixtureTests(unittest.TestCase):
    """The tiny DVD: angles, branching, a command title, a chained title."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once and parse it back."""
        cls.folder = tempfile.mkdtemp(prefix="discfix-dvd-")
        dvd_maker.build_dvd(cls.folder)
        cls.info = disc_checker.read_dvd(cls.folder)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    def test_files_and_signatures(self):
        """The set of files, the identifiers and whole sectors."""
        self.assertEqual(self.info["vmg_ident"], b"DVDVIDEO-VMG")
        self.assertEqual(self.info["vts_ident"], b"DVDVIDEO-VTS")
        self.assertTrue(self.info["vob_whole"])
        self.assertNotIn("bad_packs", self.info)
        for name in ("VIDEO_TS.BUP", "VTS_01_0.BUP"):
            self.assertTrue(os.path.exists(os.path.join(self.folder, "VIDEO_TS", name)))

    def test_title_table_marks_non_sequential_titles(self):
        """Titles 3 (commands) and 4 (chained) are not one sequential chain; 1 and 2 are; title 1 has three angles."""
        flags = [t["not_sequential"] for t in self.info["titles"]]
        self.assertEqual(flags, [False, False, True, True])
        self.assertEqual(self.info["titles"][0]["angles"], 3)
        self.assertEqual([t["chapters"] for t in self.info["titles"]], [4, 4, 2, 3])

    def test_chains_share_cells_and_chain_by_link(self):
        """Titles 1 and 2 share cells 1 to 5; chain 4 links to chain 5; commands only on chain 3."""
        chains = self.info["chains"]
        self.assertEqual([c["positions"] for c in chains[:2]], [[1, 2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 7]])
        self.assertEqual([c["next_pgc"] for c in chains], [0, 0, 0, 5, 0])
        self.assertEqual([c["entry"] for c in chains], [True, True, True, True, False])
        self.assertEqual([c["title"] for c in chains], [1, 2, 3, 4, 4])
        self.assertEqual([(c["pre"], c["cell_commands"]) for c in chains], [(0, 0), (0, 0), (2, 1), (0, 0), (0, 0)])
        # Shared cells have identical sector ranges in both chains.
        self.assertEqual(chains[0]["cells"][:5], chains[1]["cells"][:5])
        self.assertNotEqual(chains[0]["cells"][5], chains[1]["cells"][5])

    def test_chapter_map(self):
        """Each title lists its chapters; the chained title lists chapters of both chains."""
        self.assertEqual(self.info["chapters"][3], [(4, 1), (4, 2), (5, 1)])
        self.assertEqual(len(self.info["chapters"][0]), 4)

    def test_cell_flags(self):
        """Angle cells are first, middle, last of an angle block, interleaved and seamless; branch cells are seamless."""
        cats = [c["category"] for c in self.info["chains"][0]["cells"]]
        self.assertEqual(cats, [0x00, 0x5D, 0x9D, 0xDD, 0x00, 0x0E])
        for cat in cats[1:4]:
            self.assertEqual((cat >> 4) & 3, 1)
            self.assertTrue(cat & 0x08 and cat & 0x04 and cat & 1)
        self.assertTrue(cats[5] & 0x08 and cats[5] & 0x04 and cats[5] & 0x02)

    def test_navigation_packs_and_address_map(self):
        """Every cell starts at a navigation pack, and the address map lists exactly the navigation packs."""
        self.assertEqual(self.info["admap"], self.info["navs"])
        for chain in self.info["chains"]:
            for cell in chain["cells"]:
                self.assertIn(cell["first"], self.info["navs"])
                self.assertIn(cell["last_start"], self.info["navs"])
                self.assertLess(cell["last_end"], self.info["vob_sectors"])

    def test_angle_slices_interleave_and_walk_back(self):
        """Following the next-slice pointers from each angle's first slice stays inside that angle, covers every slice of it,
        ends at the cell's last unit, and the three angles never share a sector. Each slice is two units long."""
        walks = self.info["walks"]
        self.assertEqual(sorted(walks), [2, 3, 4, 6, 7])
        cells = {p: c for p, c in zip(self.info["chains"][0]["positions"], self.info["chains"][0]["cells"])}
        used = set()
        for cell in (2, 3, 4):
            walk = walks[cell]
            self.assertEqual(len(walk), dvd_maker.ANGLE_SLICES)
            # The last slice ends where the cell ends.
            self.assertEqual(walk[-1] + self.info["nav_slice_end"][walk[-1]], cells[cell]["last_end"])
            for start in walk:
                end = start + self.info["nav_slice_end"][start]
                inside = [n for n in self.info["navs"] if start <= n <= end]
                self.assertEqual(len(inside), 2)
                self.assertEqual([self.info["cell_of_nav"][n] for n in inside], [cell, cell])
                # First unit 0x6000, last unit 0x5000: libdvdnav follows the angle table only at 0x5000.
                self.assertEqual([self.info["nav_category"][n] & 0xF000 for n in inside], [0x6000, 0x5000])
                used |= set(inside)
        order = [self.info["cell_of_nav"][n] for n in sorted(used)]
        self.assertEqual(order, [2, 2, 3, 3, 4, 4] * dvd_maker.ANGLE_SLICES)
        self.assertEqual(len(used), 6 * dvd_maker.ANGLE_SLICES)

    def test_next_and_previous_unit_words(self):
        """Each unit points to the next unit of the same cell, 0x3FFFFFFF at the cell's last; previous likewise at its first."""
        navs = self.info["navs"]
        for cell in range(1, 8):
            lane = [n for n in navs if self.info["cell_of_nav"][n] == cell]
            for index, nav in enumerate(lane):
                if index + 1 < len(lane):
                    self.assertEqual(self.info["nav_next"][nav], 0x80000000 | (lane[index + 1] - nav))
                else:
                    self.assertEqual(self.info["nav_next"][nav], 0x3FFFFFFF)
                if index:
                    self.assertEqual(self.info["nav_prev"][nav], 0x80000000 | (nav - lane[index - 1]))
                else:
                    self.assertEqual(self.info["nav_prev"][nav], 0x3FFFFFFF)

    def test_angle_table_points_at_each_angle(self):
        """The first slice's angle table says where angles 1 to 3 continue; the other six entries are empty."""
        first = self.info["chains"][0]["cells"][1]["first"]
        table = self.info["angle_tables"][2]
        for angle, cell in enumerate((2, 3, 4)):
            address, size = table[angle]
            self.assertEqual(self.info["cell_of_nav"][first + address], cell)
            self.assertGreater(size, 1)
        self.assertEqual(table[3:], [(0, 0)] * 6)

    def test_branch_scenes_are_interleaved_but_not_angles(self):
        """Cells 6 and 7 alternate slices (seamless branch) and are not marked as an angle block."""
        self.assertEqual(len(self.info["walks"][6]), dvd_maker.BRANCH_SLICES)
        self.assertEqual((self.info["chains"][0]["cells"][5]["category"] >> 4) & 3, 0)

    def test_padding_packs_present_and_not_counted_as_scrambled(self):
        """The disc holds padding packs, and an unmarked disc shows no scrambled packs."""
        self.assertGreater(self.info["padding"], 0)
        self.assertGreater(self.info["flagged"], 10)
        self.assertEqual(self.info["scrambled"], 0)

    def test_building_twice_gives_identical_files(self):
        """Same inputs, same bytes."""
        other = _fresh(self, dvd_maker.build_dvd)
        self.assertEqual(_tree(self.folder), _tree(other))

    def test_scrambling_marks_found_and_only_on_flagged_packs(self):
        """The marked copy shows scrambled packs; padding and navigation packs stay unmarked; the original is untouched."""
        copy = protected_looking.copy_disc(self.folder, self.folder + "-marked")
        self.addCleanup(shutil.rmtree, copy, True)
        marked = protected_looking.mark_dvd_scrambled(copy, every=5)
        info = disc_checker.read_dvd(copy)
        self.assertEqual(info["scrambled"], marked)
        self.assertGreater(marked, 0)
        self.assertEqual(info["padding"], self.info["padding"])
        self.assertEqual(info["navs"], self.info["navs"])
        self.assertEqual(disc_checker.read_dvd(self.folder)["scrambled"], 0)

    def test_iso_wraps_the_folder(self):
        """The ISO is an ISO 9660 image that names VIDEO_TS (its bytes are not repeatable: the system adds file times)."""
        folder = tempfile.mkdtemp(prefix="discfix-iso-")
        self.addCleanup(shutil.rmtree, folder, True)
        iso = dvd_maker.make_iso(self.folder, os.path.join(folder, "t.iso"))
        with open(iso, "rb") as handle:
            data = handle.read()
        self.assertEqual(data[0x8001:0x8006], b"CD001")
        self.assertIn(b"VIDEO_TS", data)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class BlurayFixtureTests(unittest.TestCase):
    """The tiny Blu-ray: multi-angle play items, seamless joins, shared clips."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once."""
        cls.folder = tempfile.mkdtemp(prefix="discfix-bd-")
        bluray_maker.build_bluray(cls.folder)
        cls.bdmv = os.path.join(cls.folder, "BDMV")

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    def playlist(self, number):
        """Parse playlist number N."""
        return disc_checker.read_mpls(os.path.join(self.bdmv, "PLAYLIST", "%05d.mpls" % number))

    def test_signatures_and_streams(self):
        """Every clip has stream, clip info with matching times, and the stream is in 192-byte sync."""
        for number in range(1, 8):
            count, ok = disc_checker.check_m2ts(os.path.join(self.bdmv, "STREAM", "%05d.m2ts" % number))
            self.assertTrue(ok)
            info = disc_checker.read_clpi(os.path.join(self.bdmv, "CLIPINF", "%05d.clpi" % number))
            self.assertEqual(info["signature"], b"HDMV0200")
            self.assertEqual(info["packets"], count)
            self.assertEqual(info["end_time"], 2 * 45000)
            self.assertEqual(info["first_stream"], 0x1011)
        for stub, sig in (("index.bdmv", b"INDX0200"), ("MovieObject.bdmv", b"MOBJ0200")):
            with open(os.path.join(self.bdmv, stub), "rb") as handle:
                self.assertEqual(handle.read(8), sig)

    def test_theatrical_playlist(self):
        """Four items; the second has three angles with seamless angle change; joins 1, 5, 5, 5."""
        mpls = self.playlist(0)
        self.assertEqual(mpls["signature"], b"MPLS0200")
        items = mpls["items"]
        self.assertEqual([i["clip"] for i in items], ["00001", "00002", "00005", "00006"])
        self.assertEqual([i["connection"] for i in items], [1, 5, 5, 5])
        self.assertEqual([i["multi"] for i in items], [False, True, False, False])
        self.assertEqual(items[1]["angles"], ["00003", "00004"])
        self.assertTrue(items[1]["seamless_angle_change"])
        self.assertEqual([m["item"] for m in mpls["marks"]], [0, 1, 2, 3])
        self.assertTrue(all(i["out"] == 90000 and i["in"] == 0 for i in items))

    def test_versions_share_clips_and_differ_in_one_scene(self):
        """The director's cut shares clips 00001, 00002-4 and 00005 and ends with 00007 on a non-seamless join."""
        theatrical, directors = self.playlist(0)["items"], self.playlist(1)["items"]
        self.assertEqual([i["clip"] for i in theatrical[:3]], [i["clip"] for i in directors[:3]])
        self.assertEqual(directors[3]["clip"], "00007")
        self.assertEqual(directors[3]["connection"], 1)

    def test_duplicate_playlist_is_byte_identical(self):
        """Playlist 00002 repeats 00000 exactly, for duplicate folding."""
        paths = [os.path.join(self.bdmv, "PLAYLIST", "%05d.mpls" % n) for n in (0, 2)]
        contents = []
        for path in paths:
            with open(path, "rb") as handle:
                contents.append(handle.read())
        self.assertEqual(contents[0], contents[1])

    def test_building_twice_gives_identical_files(self):
        """Same inputs, same bytes."""
        other = _fresh(self, bluray_maker.build_bluray)
        self.assertEqual(_tree(self.folder), _tree(other))

    def test_markers_only_when_added(self):
        """The plain disc has no AACS, BD+ marker files and no copy bits; the marked copies do."""
        self.assertFalse(os.path.exists(os.path.join(self.folder, "AACS")))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "BDSVM")))

        def copy_bits(folder):
            """Count packets with a copy-permission bit set."""
            total = 0
            stream_dir = os.path.join(folder, "BDMV", "STREAM")
            for name in os.listdir(stream_dir):
                with open(os.path.join(stream_dir, name), "rb") as handle:
                    raw = handle.read()
                total += sum(1 for i in range(0, len(raw), 192) if raw[i] & 0xC0)
            return total
        self.assertEqual(copy_bits(self.folder), 0)
        copy = protected_looking.copy_disc(self.folder, self.folder + "-marked")
        self.addCleanup(shutil.rmtree, copy, True)
        protected_looking.add_aacs_marker(copy)
        protected_looking.add_bdplus_marker(copy)
        marked = protected_looking.mark_bluray_copy_bits(copy)
        self.assertTrue(os.path.isfile(os.path.join(copy, "AACS", "Unit_Key_RO.inf")))
        self.assertTrue(os.path.isfile(os.path.join(copy, "BDSVM", "00000.svm")))
        self.assertEqual(copy_bits(copy), marked)
        self.assertGreater(marked, 0)
        # The marked copy is still a structurally valid disc.
        for number in range(1, 8):
            self.assertTrue(disc_checker.check_m2ts(os.path.join(copy, "BDMV", "STREAM", "%05d.m2ts" % number))[1])


class NotShippedTests(unittest.TestCase):
    """The test makers must stay out of the app."""

    def test_build_script_does_not_copy_disc_fixtures(self):
        """BuildApp.command mentions no disc_fixtures file."""
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "BuildApp.command"), "r", encoding="utf-8") as handle:
            self.assertNotIn("disc_fixtures", handle.read())


if __name__ == "__main__":
    unittest.main()
