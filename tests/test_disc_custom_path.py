# Tests for src/engine/disc_custom_path.py (scene picking, engine part): pool, checks, chapters, Run Log, pieces, head copy. No join.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_custom_path

The pure tests use hand-made scene pools. The disc tests use test discs made by tests/disc_fixtures (they need FFmpeg and are
skipped without it). No real disc, no decryption."""
# hashlib proves the source is unchanged; os, shutil, subprocess, tempfile and unittest are helpers.
import hashlib
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest

import disc_bluray
import disc_common
import disc_custom_path as cp
import disc_dvd
import disc_save
from disc_fixtures import bluray_maker, clips, dvd_maker, protected_looking

HAVE_FFMPEG = clips.ffmpeg_available()


# A fresh temporary folder that is removed when the test ends.
def _temp(case, prefix="custompath-"):
    """A throw-away folder."""
    folder = tempfile.mkdtemp(prefix=prefix)
    case.addCleanup(shutil.rmtree, folder, True)
    return folder


# The sha256 of every file under a folder: the "source is unchanged" fingerprint.
def _tree(folder):
    """{relative path: (size, sha256)}."""
    out = {}
    for base, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, folder)] = (os.path.getsize(path), hashlib.sha256(handle.read()).hexdigest())
    return out


# Image paths hdiutil still has attached (so a test can prove an image was released).
def _attached():
    """Image paths in `hdiutil info -plist`."""
    raw = subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
    return [os.path.realpath(i.get("image-path", "")) for i in plistlib.loads(raw).get("images", [])]


# A hand-made scene for the pure tests.
def _scene(name, seconds=1.0, angles=1, missing=False, streams="s", chapters=None):
    """A pool scene dict with a token made from its name."""
    return {"id": name, "seconds": seconds, "angles": angles, "angleSeconds": [seconds] * angles, "seamlessAngleChange": False,
            "chapterStarts": [0.0] if chapters is None else chapters, "missing": missing, "sameAs": None, "streams": streams,
            "expect": name + "@1"}


# A hand-made section: scene names in order, seamless flags for each entry from the second on (default all seamless).
def _section(name, names, seamless=True, may_choose=False, next_section=None):
    """A pool section dict."""
    entries = [{"scene": n, "seamlessFromPrevious": bool(seamless) and i > 0, "seamlessToNext": False} for i, n in enumerate(names)]
    return {"id": name, "label": name, "versionIds": [], "mayChoose": may_choose, "next": next_section, "entries": entries}


# A hand-made pool with one group.
def _pool(group_id, scenes, sections):
    """A pool dict that is offered."""
    group = {"id": group_id, "label": group_id, "order": [s["id"] for s in scenes], "sections": sections, "scenes": scenes}
    return {"offered": True, "reason": None, "groups": [group], "versionPaths": {}}


# The list of picks a person's job carries for some (scene name, angle) pairs, with each scene's token from the pool.
def _picks(pool, pairs):
    """[{id, angle, expect}]."""
    tokens = {s["id"]: s["expect"] for g in pool["groups"] for s in g["scenes"]}
    return [{"id": name, "angle": angle, "expect": tokens.get(name, "unknown@0")} for name, angle in pairs]


class PureTests(unittest.TestCase):
    """Checks, joins, chapters and the Run Log on hand-made pools (no disc)."""

    def setUp(self):
        """A DVD-like pool: chain 1 = a b c d (seamless), chain 2 = a b e (e not seamless), chain 3 = x y whose chain 4 follows it."""
        scenes = [_scene("a"), _scene("b", angles=3), _scene("c"), _scene("d"), _scene("e"), _scene("m", missing=True),
                  _scene("x"), _scene("y"), _scene("z")]
        sections = [_section("pgc1", ["a", "b", "c", "d"]), _section("pgc2", ["a", "b", "e"], seamless=False, may_choose=True),
                    _section("pgc3", ["x", "y"], next_section="pgc4"), _section("pgc4", ["z"])]
        self.pool = _pool("vts01", scenes, sections)
        self.version = {"vts": 1, "id": "title01"}

    def problems(self, pairs, pool=None, version=None, chapters="disc"):
        """The problems check_path finds for these picks."""
        pool = pool or self.pool
        return cp.check_path(pool, version or self.version, _picks(pool, pairs), chapters)

    def test_each_check_has_its_exact_words(self):
        """One test per row of the table in the brief."""
        # 1: not a list, or an entry not {id, angle, expect}.
        for bad in ("a", [{"id": "a"}], [{"id": "a", "angle": "1", "expect": "a@1"}], [{"id": 1, "angle": 1, "expect": "x"}],
                    [{"id": "a", "angle": True, "expect": "a@1"}], ["a"]):
            self.assertEqual(cp.check_path(self.pool, self.version, bad)["problems"], ["The scene list could not be read. List the disc again."])
        # 2 and 3.
        self.assertEqual(cp.check_path(self.pool, self.version, [])["problems"], ["Tick at least one scene to save your own path."])
        many = [{"id": "a", "angle": 1, "expect": "a@1"}, {"id": "c", "angle": 1, "expect": "c@1"}] * 251
        self.assertEqual(cp.check_path(self.pool, self.version, many)["problems"], ["A path can have at most 500 scenes."])
        # 4.
        self.assertEqual(self.problems([("a", 1)], chapters="sometimes")["problems"], ["The chapter choice could not be read."])
        # 5: unknown id, changed token, pool not offered.
        stale = "The disc has changed since it was listed. List it again."
        self.assertEqual(self.problems([("nope", 1)])["problems"], [stale])
        changed = _picks(self.pool, [("a", 1)])
        changed[0]["expect"] = "a@2"
        self.assertEqual(cp.check_path(self.pool, self.version, changed)["problems"], [stale])
        self.assertEqual(cp.check_path({"offered": False, "reason": "x", "groups": []}, self.version, changed)["problems"], [stale])
        # 6: missing. 7: angle that does not exist. 8: same pick twice in a row.
        self.assertEqual(self.problems([("a", 1), ("m", 1)])["problems"], ["Scene 2 of your path uses a part of the disc that is missing or unreadable."])
        self.assertEqual(self.problems([("b", 4)])["problems"], ["Scene 1 of your path has 3 angle(s), so angle 4 does not exist."])
        self.assertEqual(self.problems([("b", 0)])["problems"], ["Scene 1 of your path has 3 angle(s), so angle 0 does not exist."])
        self.assertEqual(self.problems([("c", 1), ("c", 1)])["problems"],
                         ["Scene 2 is the same as the scene before it. A scene may be used again, but not twice in a row."])

    def test_a_scene_from_another_title_set_is_refused_for_a_dvd(self):
        """Check 9."""
        other = _pool("vts02", [_scene("q")], [_section("pgc1", ["q"])])
        found = cp.check_path(other, self.version, _picks(other, [("q", 1)]))
        self.assertEqual(found["problems"], ["Scene 1 comes from another part of the disc (title set 2), whose sound and subtitle tracks "
                                             "are numbered differently, so it cannot be joined into this path."])
        self.assertFalse(found["ok"])
        self.assertIsNone(found["resolved"])

    def test_different_tracks_are_refused_for_a_bluray(self):
        """Check 10: a scene whose stream table differs from the first pick's."""
        pool = _pool("disc", [_scene("1/1", streams="video:H.264;audio:AC-3:eng"), _scene("1/2", streams="video:H.264;audio:AC-3:fra"),
                              _scene("1/3", streams="video:H.264;audio:AC-3:eng")], [_section("1", ["1/1", "1/2", "1/3"])])
        found = cp.check_path(pool, {"id": "1"}, _picks(pool, [("1/1", 1), ("1/2", 1), ("1/3", 1)]))
        self.assertEqual(found["problems"], ["Scene 2 has different picture, sound or subtitle tracks from the first scene, so it cannot "
                                             "be joined exactly into one file."])

    def test_every_problem_is_collected(self):
        """Not only the first one."""
        found = self.problems([("m", 1), ("b", 9), ("b", 9)])
        self.assertEqual(len(found["problems"]), 4)
        self.assertTrue(found["problems"][0].startswith("Scene 1 of your path uses"))
        self.assertTrue(found["problems"][1].startswith("Scene 2 of your path has 3 angle"))
        self.assertTrue(found["problems"][3].startswith("Scene 3 is the same"))

    def test_repeats_not_in_a_row_are_accepted_and_another_angle_in_a_row_is_a_made_join(self):
        """D-035: the same scene may come again, and the same scene at another angle straight after is not a repeat."""
        again = self.problems([("a", 1), ("b", 1), ("a", 1)])
        self.assertTrue(again["ok"], again["problems"])
        two = self.problems([("b", 1), ("b", 2)])
        self.assertTrue(two["ok"], two["problems"])
        self.assertFalse(two["resolved"][1]["follows"])
        self.assertEqual(cp.path_notes(two["resolved"], self.version, "dvd"), [cp.MADE_JOIN_TEXT % "0:00:01"])

    def test_picks_resolve_with_the_clock_and_the_joins(self):
        """Start times add up the chosen angle's seconds; follows and seamless come from the disc's own sections."""
        found = self.problems([("a", 1), ("b", 2), ("e", 1), ("a", 1)])
        picks = found["resolved"]
        self.assertEqual([p["start"] for p in picks], [0.0, 1.0, 2.0, 3.0])
        self.assertEqual([(p["follows"], p["seamless"]) for p in picks], [(False, False), (True, True), (True, False), (False, False)])
        # "e" is listed only by the chain that may choose scenes.
        self.assertEqual([p["may_choose"] for p in picks], [True, True, True, True])
        self.assertEqual(picks[0]["section"], "pgc1")
        self.assertEqual(picks[2]["section"], "pgc2")

    def test_follows_on_the_disc(self):
        """Within a section, across a next-chain link, never for a repeat and not for a skipped scene."""
        group = self.pool["groups"][0]
        pick = lambda name: {"id": name}  # noqa: E731
        self.assertTrue(cp.follows_on_disc(group, pick("a"), pick("b")))
        self.assertTrue(cp.follows_on_disc(group, pick("b"), pick("e")))
        self.assertFalse(cp.follows_on_disc(group, pick("a"), pick("c")))
        self.assertFalse(cp.follows_on_disc(group, pick("b"), pick("a")))
        self.assertFalse(cp.follows_on_disc(group, pick("a"), pick("a")))
        self.assertTrue(cp.follows_on_disc(group, pick("y"), pick("z")))
        self.assertFalse(cp.follows_on_disc(group, pick("x"), pick("z")))

    def test_chapter_starts(self):
        """Both modes, the half-second merge and rounding."""
        pool = _pool("vts01", [_scene("a", 1.0, chapters=[0.0, 0.3]), _scene("b", 1.0004, chapters=[]), _scene("c", 1.0, chapters=[0.0]),
                               _scene("d", 0.2, chapters=[0.0]), _scene("e", 1.0, chapters=[0.0])],
                     [_section("pgc1", ["a", "b", "c", "d", "e"])])
        picks = cp.check_path(pool, self.version, _picks(pool, [("a", 1), ("b", 1), ("c", 1), ("d", 1), ("e", 1)]))["resolved"]
        # a: 0 and 0.3 (merged into 0); b has none; c at 2.0004 (rounded 2.0); d at 3.0004 and e at 3.2004 (0.2 s apart: one chapter).
        self.assertEqual(cp.path_chapter_starts(picks, "disc"), [0.0, 2.0, 3.0])
        self.assertEqual(cp.path_chapter_starts(picks, "every-scene"), [0.0, 1.0, 2.0, 3.0])
        self.assertEqual(cp.path_chapter_starts(picks), cp.path_chapter_starts(picks, "disc"))

    def test_run_log_lines_in_order(self):
        """Menus, the custom line, the scene-choosing line only when due, join notes, angles, source."""
        picks = self.problems([("a", 1), ("b", 2), ("d", 1)])["resolved"]
        lines = cp.run_log_lines(picks, {"may_choose_scenes": False}, "dvd", "/x/disc")
        self.assertEqual(lines[0], disc_save.MENUS_TEXT)
        self.assertEqual(lines[1], "This file follows the scenes you chose (3 scenes), in the order you set; it is not one of the paths "
                                   "listed on the disc.")
        # "b" is in chain 2, which may choose scenes.
        self.assertEqual(lines[2], disc_save.CHOOSE_TEXT)
        self.assertEqual(lines[3], cp.MADE_JOIN_TEXT % "0:00:02")
        self.assertEqual(lines[4], "Scene 2: angle 2 of 3.")
        self.assertEqual(lines[-1], "Source: /x/disc")
        quiet = self.problems([("x", 1), ("y", 1), ("z", 1)])["resolved"]
        self.assertNotIn(disc_save.CHOOSE_TEXT, cp.run_log_lines(quiet, {"may_choose_scenes": False}, "dvd"))
        self.assertIn(disc_save.CHOOSE_TEXT, cp.run_log_lines(quiet, {"may_choose_scenes": True}, "dvd"))
        # Menus line, the custom line, and the one join the disc plays itself without marking it seamless (y to z, over the link).
        self.assertEqual(cp.run_log_lines(quiet, {}, "dvd")[2:], [cp.NOT_SEAMLESS_TEXT % "0:00:02"])

    def test_join_and_angle_lines_are_capped_at_twenty(self):
        """Twenty lines, then how many more."""
        names = ["s%d" % i for i in range(30)]
        pool = _pool("vts01", [_scene(n, angles=2) for n in names], [_section("pgc1", names, seamless=False)])
        picks = cp.check_path(pool, self.version, _picks(pool, [(n, 2) for n in reversed(names)]))["resolved"]
        notes = cp.path_notes(picks, self.version, "dvd")
        self.assertEqual(len(notes), 21)
        self.assertEqual(notes[-1], "…and 9 more joins like these.")
        lines = cp.run_log_lines(picks, {}, "dvd")
        self.assertEqual(lines.count("Scene 30: angle 2 of 2."), 0)
        self.assertIn("…and 10 more angle choices.", lines)
        self.assertEqual(len([l for l in lines if l.startswith("Scene ")]), 20)

    def test_a_join_the_disc_calls_not_seamless_is_named(self):
        """A join the disc plays itself but does not mark seamless keeps the stage 4 wording."""
        picks = self.problems([("a", 1), ("b", 1), ("e", 1)])["resolved"]
        notes = cp.path_notes(picks, self.version, "dvd")
        # a to b is seamless in chain 1 (found first), b to e is not in chain 2.
        self.assertEqual(notes, ["The join at 0:00:02 is not seamless on the disc; it was joined the same way."])

    def test_different_colours_are_named_for_a_dvd(self):
        """Scenes whose chains have different colour tables."""
        pool = _pool("vts01", [_scene("a"), _scene("b")], [_section("pgc1", ["a"]), _section("pgc2", ["b"])])
        pool["groups"][0]["sections"][0]["palette"] = "aaa"
        pool["groups"][0]["sections"][1]["palette"] = "bbb"
        picks = cp.check_path(pool, self.version, _picks(pool, [("a", 1), ("b", 1)]))["resolved"]
        self.assertIn(cp.PALETTE_TEXT, cp.path_notes(picks, self.version, "dvd"))
        self.assertNotIn(cp.PALETTE_TEXT, cp.path_notes(picks, self.version, "bluray"))

    def test_suggested_name(self):
        """With and without a version number."""
        self.assertEqual(cp.suggested_name("Film", 2, 3), "Film (Version 2, chosen scenes).mkv")
        self.assertEqual(cp.suggested_name("Film", 1, 1, ".mp4"), "Film (chosen scenes).mp4")


# Find a scene of a pool by its name.
def _scene_of(pool, name):
    """The pool scene dict."""
    return next(s for g in pool["groups"] for s in g["scenes"] if s["id"] == name)


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class DvdTests(unittest.TestCase):
    """The pool, the pieces and the head copy on the test DVD."""

    @classmethod
    def setUpClass(cls):
        """One DVD disc and its listing."""
        cls.base = tempfile.mkdtemp(prefix="custompath-dvd-")
        cls.folder = dvd_maker.build_dvd(os.path.join(cls.base, "dvd"), 1)
        cls.listing = disc_save.list_disc({"type": "folder", "path": cls.folder}, extra=cp.scene_pool)
        cls.pool = cls.listing["scenePool"]
        cls.versions = {v["id"]: v for v in cls.listing["description"]["versions"]}

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def resolve(self, version, pairs):
        """Resolve a path of (cell number, angle) pairs and return the resolved picks."""
        picks = [{"id": "vts01-vob1-cell%d" % n, "angle": a, "expect": _scene_of(self.pool, "vts01-vob1-cell%d" % n)["expect"]} for n, a in pairs]
        found = cp.check_path(self.pool, self.versions[version], picks)
        self.assertTrue(found["ok"], found["problems"])
        return found["resolved"]

    def copied(self, resolved):
        """Plan and copy a path; return (plan, the copied files' bytes in order, the disc)."""
        disc = disc_dvd.DvdDisc(self.folder)
        plan = cp.plan_path("dvd", self.folder, resolved, disc)
        files = disc_save.copy_plan(plan, "dvd", disc, _temp(self))
        data = []
        for path in files:
            with open(path, "rb") as handle:
                data.append(handle.read())
        return plan, data, disc

    def cell_bytes(self, disc, cell_number, chain=1, angle=None):
        """The bytes the reader hands out for one cell of one chain."""
        cell = disc.vts[1]["chains"][chain]["cells"][cell_number - 1]
        return b"".join(disc.read_runs(1, disc.walk_cell(1, cell, angle)))

    def test_the_pool(self):
        """One group; five chains; the angle cells are one scene; chapters, links and versions."""
        self.assertTrue(self.pool["offered"])
        self.assertEqual([g["id"] for g in self.pool["groups"]], ["vts01"])
        group = self.pool["groups"][0]
        self.assertEqual([s["id"] for s in group["sections"]], ["pgc1", "pgc2", "pgc3", "pgc4", "pgc5"])
        self.assertEqual(group["order"], ["vts01-vob1-cell%d" % n for n in (1, 2, 5, 6, 7)])
        self.assertEqual(len(group["scenes"]), 5)
        block = _scene_of(self.pool, "vts01-vob1-cell2")
        self.assertEqual((block["angles"], len(block["angleSeconds"]), block["seamlessAngleChange"]), (3, 3, True))
        self.assertEqual([_scene_of(self.pool, "vts01-vob1-cell%d" % n)["chapterStarts"] for n in (1, 2, 5, 6, 7)], [[0.0]] * 5)
        sections = {s["id"]: s for s in group["sections"]}
        self.assertEqual(sections["pgc4"]["next"], "pgc5")
        self.assertTrue(sections["pgc3"]["mayChoose"])
        self.assertFalse(sections["pgc1"]["mayChoose"])
        self.assertEqual(sections["pgc1"]["versionIds"], ["title01"])
        self.assertEqual([p["id"] for p in self.pool["versionPaths"]["title02"]], ["vts01-vob1-cell%d" % n for n in (1, 2, 5, 7)])
        self.assertEqual(sorted(self.pool["versionPaths"]), sorted(v["id"] for v in self.listing["description"]["versions"]
                                                                   if v["duplicate_of"] is None))

    def test_every_token_matches_its_cell(self):
        """The stale-check token carries the cell's own sectors."""
        disc = disc_dvd.DvdDisc(self.folder)
        chain = disc.vts[1]["chains"][1]
        for cell in chain["cells"]:
            name = disc_dvd.DvdDisc.key_text(disc_dvd.DvdDisc.cell_key(1, cell))
            if name in ("vts01-vob1-cell3", "vts01-vob1-cell4"):
                continue
            self.assertTrue(_scene_of(self.pool, name)["expect"].startswith("%s@%d-%d" % (name, cell["first"], cell["last_end"])), name)
        self.assertEqual({s["id"] for s in self.pool["groups"][0]["scenes"]} & {"vts01-vob1-cell3", "vts01-vob1-cell4"}, set())

    def test_a_directors_cut_chosen_by_commands(self):
        """Title 3 (commands) path cells 1, 2, 5, 7: cell 7 follows cell 5 on the disc and the copies equal the reader's bytes."""
        resolved = self.resolve("title03", [(1, 1), (2, 1), (5, 1), (7, 1)])
        self.assertEqual([p["follows"] for p in resolved], [False, True, True, True])
        plan, data, disc = self.copied(resolved)
        # Cell 7 is cell 6 of chain 2 (its index there), the others sit at the same index in chain 1.
        expected = (self.cell_bytes(disc, 1) + self.cell_bytes(disc, 2, angle=1) + self.cell_bytes(disc, 5)
                    + b"".join(disc.read_runs(1, disc.walk_cell(1, disc.vts[1]["chains"][2]["cells"][5], None))))
        self.assertEqual(b"".join(data), expected)
        lines = cp.run_log_lines(resolved, self.versions["title03"], "dvd")
        self.assertIn(cp.CUSTOM_TEXT % 4, lines)
        self.assertIn(disc_save.CHOOSE_TEXT, lines)
        self.assertFalse([l for l in lines if l.startswith("At ")])

    def test_an_angle_block_pick(self):
        """Cells 1, the block at angle 3, then 5: the block's bytes are the angle 3 cell's own."""
        resolved = self.resolve("title01", [(1, 1), (2, 3), (5, 1)])
        plan, data, disc = self.copied(resolved)
        self.assertEqual(len(plan["pieces"]), len(data))
        self.assertIn(self.cell_bytes(disc, 4, angle=3), data)
        self.assertNotIn(self.cell_bytes(disc, 2, angle=1), data)
        self.assertIn("Scene 2: angle 3 of 3.", cp.run_log_lines(resolved, self.versions["title01"], "dvd"))

    def test_an_intro_and_an_outro_only(self):
        """Cells 1 and 5: a made join at 0:00:01, a new piece starts at cell 5's first sector, chapters at 0 and 1."""
        resolved = self.resolve("title01", [(1, 1), (5, 1)])
        plan, _data, _disc = self.copied(resolved)
        self.assertGreaterEqual(len(plan["pieces"]), 2)
        self.assertEqual(plan["pieces"][-1]["runs"][0][0], int(_scene_of(self.pool, "vts01-vob1-cell5")["expect"].split("@")[1].split("-")[0]))
        self.assertEqual(cp.path_notes(resolved, self.versions["title01"], "dvd"), [cp.MADE_JOIN_TEXT % "0:00:01"])
        self.assertEqual(plan["chapter_starts"], [0.0, 1.0])

    def test_a_scene_removed_between_two_seamless_pieces(self):
        """Title 1 without cell 5: the join from the block to cell 6 starts a new piece and is named."""
        resolved = self.resolve("title01", [(1, 1), (2, 1), (6, 1)])
        plan, _data, _disc = self.copied(resolved)
        self.assertFalse(resolved[2]["follows"])
        self.assertTrue(plan["pieces"][-1]["segments"][0]["split_before"])
        self.assertEqual(len(plan["pieces"][-1]["segments"]), 1)
        self.assertEqual(cp.path_notes(resolved, self.versions["title01"], "dvd"), [cp.MADE_JOIN_TEXT % "0:00:02"])

    def test_a_reorder_is_accepted_as_a_made_join(self):
        """Cell 5 then cell 1."""
        resolved = self.resolve("title01", [(5, 1), (1, 1)])
        plan, _data, _disc = self.copied(resolved)
        self.assertGreaterEqual(len(plan["pieces"]), 2)
        self.assertEqual(cp.path_notes(resolved, self.versions["title01"], "dvd"), [cp.MADE_JOIN_TEXT % "0:00:01"])

    def test_a_changed_disc_is_stale(self):
        """The same picks against a disc built again with longer scenes, and against an unknown id."""
        picks = [{"id": "vts01-vob1-cell1", "angle": 1, "expect": _scene_of(self.pool, "vts01-vob1-cell1")["expect"]}]
        again = dvd_maker.build_dvd(os.path.join(_temp(self), "dvd"), 2)
        new_pool = disc_save.list_disc({"type": "folder", "path": again}, extra=cp.scene_pool)["scenePool"]
        found = cp.check_path(new_pool, self.versions["title01"], picks)
        self.assertEqual(found["problems"], [cp.STALE_TEXT])
        self.assertEqual(cp.check_path(self.pool, self.versions["title01"], [dict(picks[0], id="vts01-vob1-cell99")])["problems"], [cp.STALE_TEXT])

    def test_stage_four_pieces_are_unchanged(self):
        """dvd_pieces is the same as the segment function applied to the title's own segments."""
        disc = disc_dvd.DvdDisc(self.folder)
        for title in (1, 2, 3, 4):
            for angle in (1, 2, 3):
                self.assertEqual(disc_save.dvd_pieces(disc, title, angle),
                                 disc_save.dvd_pieces_from_segments(disc, disc.angle_runs(title, angle)), (title, angle))

    def test_the_head_copy(self):
        """The start of the block at angle 2 equals the first bytes of that cell's own runs; the source is untouched."""
        before = _tree(self.folder)
        resolved = self.resolve("title01", [(2, 2)])
        disc = disc_dvd.DvdDisc(self.folder)
        target = os.path.join(_temp(self), "head.vob")
        written = cp.copy_scene_head("dvd", self.folder, resolved[0], target, disc)
        whole = self.cell_bytes(disc, 3, angle=2)
        with open(target, "rb") as handle:
            data = handle.read()
        self.assertEqual(written, len(data))
        self.assertEqual(data, whole[:4 * 1024 * 1024])
        self.assertEqual(_tree(self.folder), before)

    def test_a_marked_disc_is_refused_and_leaves_no_file(self):
        """Protection-looking marks stop the head copy with the protected wording."""
        copy = protected_looking.copy_disc(self.folder, os.path.join(_temp(self), "marked"))
        protected_looking.mark_dvd_scrambled(copy)
        resolved = self.resolve("title01", [(1, 1)])
        target = os.path.join(_temp(self), "head.vob")
        with self.assertRaises(disc_common.DiscProtected) as caught:
            cp.copy_scene_head("dvd", copy, resolved[0], target)
        self.assertIn(disc_common.PROTECTED_TEXT[:20], str(caught.exception))
        self.assertFalse(os.path.exists(target))

    def test_the_listing_carries_the_pool_for_an_image_without_a_mount_path(self):
        """list_disc with extra stores scenePool; an image is detached afterwards and no /Volumes/ text is left."""
        iso = dvd_maker.make_iso(self.folder, os.path.join(_temp(self), "film.iso"))
        listing = disc_save.list_disc({"type": "iso", "path": iso}, extra=cp.scene_pool)
        self.assertTrue(listing["scenePool"]["offered"])
        self.assertEqual(len(listing["scenePool"]["groups"][0]["scenes"]), 5)
        self.assertNotIn("/Volumes/", repr(listing))
        self.assertNotIn(os.path.realpath(iso), _attached())
        self.assertNotIn("scenePool", disc_save.list_disc({"type": "folder", "path": self.folder}))

    def test_a_disc_that_is_marked_offers_no_pool(self):
        """The pool says why it is not offered."""
        copy = protected_looking.copy_disc(self.folder, os.path.join(_temp(self), "marked"))
        protected_looking.mark_dvd_scrambled(copy)
        pool = disc_save.list_disc({"type": "folder", "path": copy}, extra=cp.scene_pool)["scenePool"]
        self.assertFalse(pool["offered"])
        self.assertTrue(pool["reason"])
        self.assertEqual((pool["groups"], pool["versionPaths"]), ([], {}))

    def test_too_many_scenes_are_not_offered(self):
        """More than 2,000 scenes in the pool."""
        old = cp.MAX_POOL
        cp.MAX_POOL = 3
        try:
            pool = disc_save.list_disc({"type": "folder", "path": self.folder}, extra=cp.scene_pool)["scenePool"]
        finally:
            cp.MAX_POOL = old
        self.assertFalse(pool["offered"])
        self.assertIn("too many scenes (5)", pool["reason"])


# A Blu-ray disc with a play item that uses only part of a clip, as playlist 00005 (see bluray_maker).
PARTIAL = {5: [([2], 1, (1.0, 2.0)), ([2], 1, (0.5, 2.0)), ([3], 1, (0.0, 1.0))]}


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class BlurayTests(unittest.TestCase):
    """The pool, the pieces and the head copy on the test Blu-ray."""

    @classmethod
    def setUpClass(cls):
        """One Blu-ray disc and its listing."""
        cls.base = tempfile.mkdtemp(prefix="custompath-bd-")
        cls.folder = bluray_maker.build_bluray(os.path.join(cls.base, "bd"), 2, PARTIAL)
        cls.listing = disc_save.list_disc({"type": "folder", "path": cls.folder}, extra=cp.scene_pool)
        cls.pool = cls.listing["scenePool"]
        cls.versions = {v["id"]: v for v in cls.listing["description"]["versions"]}

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def resolve(self, pairs, version="00000"):
        """Resolve a path of (scene id, angle) pairs."""
        picks = [{"id": i, "angle": a, "expect": _scene_of(self.pool, i)["expect"]} for i, a in pairs]
        found = cp.check_path(self.pool, self.versions[version], picks)
        self.assertTrue(found["ok"], found["problems"])
        return found["resolved"]

    def clip(self, name):
        """The bytes of one clip file."""
        with open(os.path.join(self.folder, "BDMV", "STREAM", name + ".m2ts"), "rb") as handle:
            return handle.read()

    def test_the_pool(self):
        """One group; the duplicate playlist is folded; identical scenes point at the first."""
        group = self.pool["groups"][0]
        self.assertEqual((group["id"], group["label"]), ("disc", "All playlists"))
        ids = [s["id"] for s in group["sections"]]
        self.assertEqual(ids[:2], ["00000", "00001"])
        self.assertNotIn("00002", ids)
        self.assertEqual(_scene_of(self.pool, "00001/1")["sameAs"], "00000/1")
        self.assertIsNone(_scene_of(self.pool, "00001/4")["sameAs"])
        self.assertEqual(_scene_of(self.pool, "00000/2")["angles"], 3)
        self.assertEqual([_scene_of(self.pool, "00000/%d" % n)["chapterStarts"] for n in (1, 2, 3, 4)], [[0.0]] * 4)
        self.assertEqual([p["id"] for p in self.pool["versionPaths"]["00001"]], ["00001/%d" % n for n in (1, 2, 3, 4)])
        self.assertEqual(len(group["order"]), len(set(group["order"])))

    def test_stage_four_pieces_are_unchanged(self):
        """bluray_pieces equals the per-item helper's list, for whole clips and for part-clip play items."""
        for version, angles in (("00000", (1, 2, 3)), ("00005", (1,))):
            playlist = disc_save._bluray_playlist(self.folder, version)
            for angle in angles:
                self.assertEqual(disc_save.bluray_pieces(self.folder, version, angle),
                                 [disc_save.bluray_item_piece(self.folder, playlist, n, angle) for n in range(1, len(playlist["items"]) + 1)])

    def test_a_branch_pick(self):
        """00000/1, 00000/2 at angle 2, 00000/3, then the director's cut ending 00001/4: clips 1, 3, 5, 7, each copy equal to its file."""
        resolved = self.resolve([("00000/1", 1), ("00000/2", 2), ("00000/3", 1), ("00001/4", 1)])
        self.assertEqual([p["follows"] for p in resolved], [False, True, True, False])
        plan = cp.plan_path("bluray", self.folder, resolved)
        self.assertEqual([p["clip"] for p in plan["pieces"]], ["00001", "00003", "00005", "00007"])
        files = disc_save.copy_plan(plan, "bluray", None, _temp(self))
        for path, clip in zip(files, ("00001", "00003", "00005", "00007")):
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), self.clip(clip))
        self.assertEqual(cp.path_notes(resolved, self.versions["00000"], "bluray"), [cp.MADE_JOIN_TEXT % "0:00:06"])
        self.assertEqual(plan["language_source"]["audio"][0]["language"], "eng")
        self.assertIsNone(plan["palette"])

    def test_the_head_copy(self):
        """A Blu-ray head starts with the clip's own bytes and is a whole number of packets."""
        before = _tree(self.folder)
        resolved = self.resolve([("00000/2", 3)])
        target = os.path.join(_temp(self), "head.m2ts")
        written = cp.copy_scene_head("bluray", self.folder, resolved[0], target)
        with open(target, "rb") as handle:
            data = handle.read()
        self.assertEqual(written, len(data))
        self.assertEqual(len(data) % disc_bluray.PACKET, 0)
        self.assertEqual(data, self.clip("00004")[:len(data)])
        self.assertEqual(_tree(self.folder), before)

    def test_marked_packets_are_refused_and_leave_no_file(self):
        """A copy whose packets carry the copy-permission bits stops the head copy."""
        copy = protected_looking.copy_disc(self.folder, os.path.join(_temp(self), "marked"))
        protected_looking.mark_bluray_copy_bits(copy)
        resolved = self.resolve([("00000/1", 1)])
        target = os.path.join(_temp(self), "head.m2ts")
        with self.assertRaises(disc_common.DiscProtected):
            cp.copy_scene_head("bluray", copy, resolved[0], target)
        self.assertFalse(os.path.exists(target))

    def test_a_playlist_with_a_missing_clip_marks_its_scene_missing(self):
        """Removing a clip's information file makes that scene missing and the check refuses it in plain words."""
        copy = protected_looking.copy_disc(self.folder, os.path.join(_temp(self), "gone"))
        os.remove(os.path.join(copy, "BDMV", "CLIPINF", "00006.clpi"))
        pool = disc_save.list_disc({"type": "folder", "path": copy}, extra=cp.scene_pool)["scenePool"]
        self.assertTrue(_scene_of(pool, "00000/4")["missing"])
        found = cp.check_path(pool, {"id": "00000"}, [{"id": "00000/4", "angle": 1, "expect": _scene_of(pool, "00000/4")["expect"]}])
        self.assertEqual(found["problems"], [cp.MISSING_TEXT % 1])


if __name__ == "__main__":
    unittest.main()
