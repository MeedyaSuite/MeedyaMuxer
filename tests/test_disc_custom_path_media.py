# Saving a person's own chosen scenes of a disc as one file, plus the two scene commands: real FFmpeg and MKVToolNix on our own tiny
# test discs (stage 5, D-475, D-483).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_custom_path_media

The discs are made at test time by tests/disc_fixtures (needs FFmpeg, ffprobe and mkvmerge; skipped without them). No real disc,
no decryption. The output folder is always a different folder from the disc."""
# hashlib proves nothing in the source changed; io captures what the worker prints; json reads ffprobe and the worker's lines.
import hashlib
import io
import json
import os
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from collections import namedtuple
from unittest import mock

import disc_common
import disc_custom_path
import disc_save
import remux_helper as worker
from disc_fixtures import bluray_maker, clips, dvd_maker, protected_looking

TOOLS = clips.ffmpeg_available() and shutil.which("mkvmerge") and shutil.which("ffprobe") and shutil.which("ffmpeg")
Result = namedtuple("Result", "printed failed destination")


# Streams, chapters and format of a finished file.
# Input: the file. Output: ffprobe's JSON as a dict.
def info(path):
    """ffprobe JSON with streams, chapters and format."""
    text = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_chapters", "-show_format", "-of", "json", str(path)],
                          stdout=subprocess.PIPE, check=True).stdout
    return json.loads(text)


# The length of the picture alone, counted from its frames at 25 a second.
# Input: the file. Output: seconds.
def picture_seconds(path):
    """Video frames divided by 25."""
    text = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames",
                           "-of", "json", str(path)], stdout=subprocess.PIPE, check=True).stdout
    return int(json.loads(text)["streams"][0]["nb_read_frames"]) / 25.0


# A tree fingerprint: path -> (size, mtime, sha256).
# Input: a folder. Output: the dict.
def tree(folder):
    """Everything under a folder, fingerprinted."""
    out = {}
    for base, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, folder)] = (os.path.getsize(path), os.path.getmtime(path), hashlib.sha256(handle.read()).hexdigest())
    return out


# The images hdiutil still has attached.
# Input: nothing. Output: the real paths of attached images.
def attached():
    """Real paths of attached images."""
    raw = subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], stdout=subprocess.PIPE).stdout
    return [os.path.realpath(i.get("image-path", "")) for i in plistlib.loads(raw).get("images", [])]


# The value of the first printed line that starts with a name and an equals sign.
# Input: the printed text and the name. Output: the parsed JSON, or None.
def printed_json(text, name):
    """The MEEDYA_... line."""
    for line in text.splitlines():
        if line.startswith(name + "="):
            return json.loads(line[len(name) + 1:])
    return None


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class DiscCustomPathMediaTests(unittest.TestCase):
    """The whole custom-path job and the two scene commands on our own discs."""

    @classmethod
    def setUpClass(cls):
        """Build the discs once, in folders apart from every output folder."""
        cls.base = tempfile.mkdtemp(prefix="discsave-media-")
        cls.bd = bluray_maker.build_bluray(os.path.join(cls.base, "Film BD"), 2)
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Film DVD"), 1, rich=True)
        cls.iso = dvd_maker.make_iso(cls.dvd, os.path.join(cls.base, "Film DVD.iso"))
        cls.marked_dvd = protected_looking.copy_disc(cls.dvd, os.path.join(cls.base, "Marked DVD"))
        protected_looking.mark_dvd_scrambled(cls.marked_dvd)

    @classmethod
    def tearDownClass(cls):
        """Detach our own test image if a failing test left it attached (only this class's image, never anyone else's), then remove the discs."""
        raw = subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], stdout=subprocess.PIPE).stdout
        for image in plistlib.loads(raw).get("images", []):
            if os.path.realpath(image.get("image-path", "")) == os.path.realpath(cls.iso):
                for entity in image.get("system-entities", []):
                    if entity.get("dev-entry"):
                        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", entity["dev-entry"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        break
        shutil.rmtree(cls.base, True)

    def setUp(self):
        """A fresh output folder for each test."""
        self.out = tempfile.mkdtemp(prefix="discsave-out-")
        self.addCleanup(shutil.rmtree, self.out, True)

    # The picks for some (scene id, angle) pairs, with the stale-check tokens the listing gives them.
    # Input: the source spec and the pairs. Output: the list of {id, angle, expect}.
    def picks(self, spec, pairs):
        """Ask the real listing for the tokens."""
        pool = disc_save.list_disc(spec, extra=disc_custom_path.scene_pool)["scenePool"]
        scenes = {s["id"]: s for g in pool["groups"] for s in g["scenes"]}
        return [{"id": name, "angle": angle, "expect": scenes[name]["expect"]} for name, angle in pairs]

    # Run the job through the real entry point with the run log and failure report stubbed, capturing what it prints.
    # Input: the source spec, the version, the picks (None leaves "scenes" out) and extra job fields. Output: a Result.
    def save(self, spec, version, scenes, name="out.mkv", **extra):
        """Result(printed, failed text or None, destination)."""
        destination = os.path.join(self.out, name)
        job = {"source": spec, "kind": "disc", "version": version, "destination": destination}
        job["angle"] = 1
        if scenes is not None:
            job["scenes"] = scenes
        job.update(extra)
        printed, failed = io.StringIO(), None
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(self.out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", printed), \
                mock.patch.object(worker, "report_failure") as report:
            try:
                worker.run_disc_save_job(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else "failed"
        return Result(printed.getvalue(), failed, destination)

    # Run one of the two scene commands, capturing standard output and error and the exit status.
    # Input: the function and its JSON text. Output: (printed, error text, exit status).
    def command(self, function, text):
        """(stdout, stderr, status)."""
        printed, errors, status = io.StringIO(), io.StringIO(), 0
        with mock.patch("sys.stdout", printed), mock.patch("sys.stderr", errors):
            try:
                function(text)
            except SystemExit as stop:
                status = stop.code
        return printed.getvalue(), errors.getvalue(), status

    def no_leftovers(self):
        """No working folder of any kind remains in the output folder."""
        self.assertEqual([n for n in os.listdir(self.out) if n.startswith((".meedya", ".chap-"))], [])

    # ---------------- saving ----------------

    def test_dvd_branch_angle_and_chapters_with_languages(self):
        """Cells 1, block angle 2, 5, 7 (the director's cut ending): 4 s, chapters at 0/1/2/3, English and French, the palette."""
        spec = {"type": "folder", "path": self.dvd}
        before = tree(self.dvd)
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1), ("vts01-vob1-cell2", 2), ("vts01-vob1-cell5", 1), ("vts01-vob1-cell7", 1)])
        result = self.save(spec, "title03", scenes)
        self.assertIsNone(result.failed, result.failed)
        data = info(result.destination)
        self.assertAlmostEqual(picture_seconds(result.destination), 4.0, delta=0.15)
        self.assertEqual([round(float(c["start_time"]), 1) for c in data["chapters"]], [0.0, 1.0, 2.0, 3.0])
        tracks = json.loads(subprocess.run(["mkvmerge", "-J", result.destination], stdout=subprocess.PIPE, check=True).stdout)["tracks"]
        self.assertEqual([t["properties"]["language"] for t in tracks if t["type"] in ("audio", "subtitles")], ["eng", "fre"])
        subtitle = [t for t in tracks if t["type"] == "subtitles"][0]
        self.assertIn(b"palette: ", bytes.fromhex(subtitle["properties"]["codec_private_data"]))
        report = printed_json(result.printed, "MEEDYA_DISC_SAVED")
        self.assertEqual(report["scenes"], 4)
        self.assertIn(disc_custom_path.CUSTOM_TEXT % 4, result.printed)
        self.assertIn(disc_save.CHOOSE_TEXT, result.printed)
        self.assertIn("Scene 2: angle 2 of 3.", result.printed)
        self.assertIn("Saved your own path of 4 scenes from the disc:", result.printed)
        self.assertNotIn("/Volumes/", result.printed.replace(self.out, ""))
        self.no_leftovers()
        self.assertEqual(tree(self.dvd), before)

    def test_dvd_scene_removed_between_pieces_names_the_made_join(self):
        """Cells 1 and 5 only (the angle block left out): the Run Log names the join at 0:00:01 and the chapters follow the scenes."""
        spec = {"type": "folder", "path": self.dvd}
        result = self.save(spec, "title01", self.picks(spec, [("vts01-vob1-cell1", 1), ("vts01-vob1-cell5", 1)]))
        self.assertIsNone(result.failed, result.failed)
        self.assertIn(disc_custom_path.MADE_JOIN_TEXT % "0:00:01", result.printed)
        self.assertAlmostEqual(picture_seconds(result.destination), 2.0, delta=0.15)
        self.assertEqual([round(float(c["start_time"]), 1) for c in info(result.destination)["chapters"]], [0.0, 1.0])

    def test_dvd_reorder_repeat_and_every_scene_chapters(self):
        """Cell 5, cell 1, cell 5 again: saved in that order, each join is made, and 'every-scene' puts a chapter at each scene."""
        spec = {"type": "folder", "path": self.dvd}
        scenes = self.picks(spec, [("vts01-vob1-cell5", 1), ("vts01-vob1-cell1", 1), ("vts01-vob1-cell5", 1)])
        result = self.save(spec, "title01", scenes, chapters="every-scene")
        self.assertIsNone(result.failed, result.failed)
        self.assertAlmostEqual(picture_seconds(result.destination), 3.0, delta=0.15)
        self.assertEqual(result.printed.count(disc_custom_path.MADE_JOIN_TEXT % "0:00:01"), 1)
        self.assertEqual([round(float(c["start_time"]), 1) for c in info(result.destination)["chapters"]], [0.0, 1.0, 2.0])

    def test_bluray_two_scenes_to_mp4(self):
        """00000/1 and 00000/3 into an MP4: 4 s, 2 chapters, and the made join is named."""
        spec = {"type": "folder", "path": self.bd}
        before = tree(self.bd)
        result = self.save(spec, "00000", self.picks(spec, [("00000/1", 1), ("00000/3", 1)]), "film.mp4")
        self.assertIsNone(result.failed, result.failed)
        data = info(result.destination)
        self.assertAlmostEqual(float(data["format"]["duration"]), 4.0, delta=0.15)
        self.assertEqual(len(data["chapters"]), 2)
        self.assertIn(disc_custom_path.MADE_JOIN_TEXT % "0:00:02", result.printed)
        self.assertEqual(tree(self.bd), before)

    def test_iso_custom_path_is_saved_and_the_image_detached(self):
        """A path from a disc image is saved; the image is detached afterwards and the image file is unchanged."""
        spec = {"type": "iso", "path": self.iso}
        before = tree(self.base)
        result = self.save(spec, "title01", self.picks(spec, [("vts01-vob1-cell1", 1), ("vts01-vob1-cell5", 1)]))
        self.assertIsNone(result.failed, result.failed)
        self.assertNotIn(os.path.realpath(self.iso), attached())
        # Only this run's own image counts: another run's (or an earlier killed run's) image with a similar folder name is not ours.
        self.assertEqual([p for p in attached() if p.startswith(os.path.realpath(self.base) + os.sep)], [])
        self.assertEqual(tree(self.base), before)

    def test_a_job_without_scenes_is_unchanged(self):
        """A listed version saves as in stage 4: no 'scenes' in the report and no custom-path line."""
        result = self.save({"type": "folder", "path": self.dvd}, "title01", None)
        self.assertIsNone(result.failed, result.failed)
        self.assertNotIn("scenes", printed_json(result.printed, "MEEDYA_DISC_SAVED"))
        self.assertNotIn("This file follows the scenes you chose", result.printed)
        self.assertIn("Saved version title01, angle 1 of the disc:", result.printed)

    # ---------------- refusals ----------------

    def test_stale_list_is_refused_and_nothing_is_written(self):
        """List a disc, make it again with other lengths, save the old list: refused with the stale words, nothing written."""
        folder = dvd_maker.build_dvd(os.path.join(self.base, "Changing DVD"), 1, rich=True)
        spec = {"type": "folder", "path": folder}
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1)])
        shutil.rmtree(folder)
        dvd_maker.build_dvd(folder, 2, rich=True)
        result = self.save(spec, "title01", scenes)
        self.assertIn(disc_custom_path.STALE_TEXT, result.failed)
        self.assertEqual(os.listdir(self.out), [])

    def test_empty_selection_is_refused(self):
        """No scenes ticked: the words say to tick one, and nothing is written."""
        result = self.save({"type": "folder", "path": self.dvd}, "title01", [])
        self.assertIn(disc_custom_path.EMPTY_TEXT, result.failed)
        self.assertEqual(os.listdir(self.out), [])

    def test_angle_for_the_whole_path_is_refused(self):
        """A top-level angle other than 1 on a custom path is refused."""
        spec = {"type": "folder", "path": self.dvd}
        result = self.save(spec, "title01", self.picks(spec, [("vts01-vob1-cell1", 1)]), angle=2)
        self.assertIn("Give the angle for each scene, not for the whole path.", result.failed)

    def test_protected_looking_disc_is_refused_and_nothing_is_written(self):
        """A marked disc is refused with the protection words on the custom route too, and nothing is made."""
        pool_spec = {"type": "folder", "path": self.dvd}
        scenes = self.picks(pool_spec, [("vts01-vob1-cell1", 1)])
        result = self.save({"type": "folder", "path": self.marked_dvd}, "title01", scenes)
        self.assertIn(disc_common.PROTECTED_TEXT, result.failed)
        self.assertEqual(os.listdir(self.out), [])

    # ---------------- --check-disc-path ----------------

    def test_check_disc_path_ok_and_not_ok_and_gone(self):
        """The ok answer has the length, chapters and the '(chosen scenes)' name; a bad list gives two problems; a gone disc exits 1."""
        spec = {"type": "folder", "path": self.dvd}
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1), ("vts01-vob1-cell5", 1)])
        printed, errors, status = self.command(worker.run_disc_path_check, json.dumps({"source": spec, "version": "title01", "scenes": scenes}))
        answer = printed_json(printed, "MEEDYA_DISC_PATH")
        self.assertEqual(status, 0)
        self.assertTrue(answer["ok"])
        self.assertAlmostEqual(answer["durationSeconds"], 2.0, delta=0.1)
        self.assertEqual((answer["chapterCount"], answer["scenes"]), (2, 2))
        self.assertTrue(answer["suggestedName"].endswith("(Version 1, chosen scenes).mkv") or answer["suggestedName"].endswith("(chosen scenes).mkv"))
        self.assertIn(disc_custom_path.MADE_JOIN_TEXT % "0:00:01", answer["notes"])
        bad = [dict(scenes[0], angle=2), dict(scenes[1], expect="vts01-vob1-cell5@1-2")]
        printed, errors, status = self.command(worker.run_disc_path_check, json.dumps({"source": spec, "version": "title01", "scenes": bad}))
        answer = printed_json(printed, "MEEDYA_DISC_PATH")
        self.assertEqual(status, 0)
        self.assertFalse(answer["ok"])
        self.assertEqual(len(answer["problems"]), 2)
        gone = {"type": "folder", "path": os.path.join(self.base, "no such disc")}
        printed, errors, status = self.command(worker.run_disc_path_check, json.dumps({"source": gone, "version": "title01", "scenes": scenes}))
        self.assertEqual(status, 1)
        self.assertTrue(errors.startswith("Disc: "))

    def test_check_disc_path_for_an_iso_shows_no_mount_path(self):
        """Checking a path on an image leaves it detached and prints no /Volumes path."""
        spec = {"type": "iso", "path": self.iso}
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1)])
        printed, _errors, _status = self.command(worker.run_disc_path_check, json.dumps({"source": spec, "version": "title01", "scenes": scenes}))
        self.assertNotIn("/Volumes/", printed)
        self.assertNotIn(os.path.realpath(self.iso), attached())

    def test_listing_of_an_iso_has_no_volumes_path(self):
        """The listing, with its scene pool, of an image never names the mount point."""
        listing = json.dumps(disc_save.list_disc({"type": "iso", "path": self.iso}, extra=disc_custom_path.scene_pool))
        self.assertNotIn("/Volumes/", listing)
        self.assertIn("scenePool", listing)

    # ---------------- --disc-scene-pictures ----------------

    def test_scene_pictures_one_per_pick_and_nothing_else_left(self):
        """A picture for each pick, and only the pictures remain in the folder; the disc is untouched."""
        spec = {"type": "folder", "path": self.dvd}
        before = tree(self.dvd)
        folder = tempfile.mkdtemp(prefix="discsave-pics-")
        self.addCleanup(shutil.rmtree, folder, True)
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1), ("vts01-vob1-cell2", 3)])
        printed, errors, status = self.command(worker.run_disc_scene_pictures, json.dumps({"source": spec, "scenes": scenes, "folder": folder}))
        self.assertEqual((status, errors), (0, ""))
        lines = [json.loads(line.split("=", 1)[1]) for line in printed.splitlines() if line.startswith("MEEDYA_DISC_PICTURE=")]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn("path", line, line)
            self.assertTrue(os.path.getsize(line["path"]) > 0)
        self.assertEqual(sorted(os.listdir(folder)), sorted(os.path.basename(line["path"]) for line in lines))
        self.assertTrue(all(name.endswith(".jpg") for name in os.listdir(folder)))
        self.assertEqual(tree(self.dvd), before)

    def test_scene_pictures_folder_inside_the_disc_is_refused(self):
        """A pictures folder on the disc is refused with a Disc: line and nothing is written there."""
        spec = {"type": "folder", "path": self.dvd}
        before = tree(self.dvd)
        scenes = self.picks(spec, [("vts01-vob1-cell1", 1)])
        inside = os.path.join(self.dvd, "VIDEO_TS")
        printed, errors, status = self.command(worker.run_disc_scene_pictures, json.dumps({"source": spec, "scenes": scenes, "folder": inside}))
        self.assertEqual(status, 1)
        self.assertTrue(errors.startswith("Disc: "))
        self.assertEqual(printed, "")
        self.assertEqual(tree(self.dvd), before)

    def test_scene_pictures_stale_pick_is_its_own_error(self):
        """A stale pick gets an error line; the others still get pictures."""
        spec = {"type": "folder", "path": self.bd}
        folder = tempfile.mkdtemp(prefix="discsave-pics-")
        self.addCleanup(shutil.rmtree, folder, True)
        scenes = self.picks(spec, [("00000/1", 1), ("00000/2", 1)])
        scenes[0] = dict(scenes[0], expect="old-token")
        printed, _errors, status = self.command(worker.run_disc_scene_pictures, json.dumps({"source": spec, "scenes": scenes, "folder": folder}))
        self.assertEqual(status, 0)
        lines = [json.loads(line.split("=", 1)[1]) for line in printed.splitlines() if line.startswith("MEEDYA_DISC_PICTURE=")]
        self.assertEqual(lines[0]["error"], disc_custom_path.STALE_TEXT)
        self.assertIn("path", lines[1])
        self.assertEqual(len(os.listdir(folder)), 1)


if __name__ == "__main__":
    unittest.main()
