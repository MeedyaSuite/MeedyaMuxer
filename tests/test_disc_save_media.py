# Saving a version and angle of a disc as one file: real FFmpeg and MKVToolNix runs on our own tiny test discs (stage 4, D-480).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_save_media

The discs are made at test time by tests/disc_fixtures (needs FFmpeg, ffprobe and mkvmerge; skipped without them). No real disc,
no decryption. The output folder is always a different folder from the disc."""
# hashlib proves nothing in the source changed; io captures what the worker prints; json reads ffprobe and the worker's lines.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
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
import disc_dvd
import disc_bluray
import disc_save
import job_control
import leftovers
import remux_helper as worker
from disc_fixtures import bluray_maker, clips, dvd_maker, protected_looking

TOOLS = clips.ffmpeg_available() and shutil.which("mkvmerge") and shutil.which("ffprobe") and shutil.which("ffmpeg")
# Colours the fixture clips are made in (FFmpeg's names) as red-green-blue values.
COLOURS = {"red": (255, 0, 0), "green": (0, 128, 0), "yellow": (255, 255, 0), "orange": (255, 165, 0), "purple": (128, 0, 128)}
# Three play items that use only part of a clip: playlist 00005 of the Blu-ray test disc.
PARTIAL = {5: [([2], 1, (1.0, 2.0)), ([2], 1, (0.5, 2.0)), ([3], 1, (0.0, 1.0))]}
Result = namedtuple("Result", "printed failed destination")


# The picture colour of one frame, found by decoding it to a single red-green-blue pixel.
# Input: file and time in seconds. Output: (r, g, b).
def colour_at(path, seconds):
    """The frame's average colour."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(path), "-frames:v", "1", "-vf", "scale=1:1",
                          "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, check=True).stdout
    return tuple(raw[:3])


# Assert a frame is the named colour within a tolerance of 40 on every channel.
def assert_colour(case, path, seconds, name):
    """The colour check used by the angle tests."""
    got = colour_at(path, seconds)
    want = COLOURS[name]
    case.assertTrue(all(abs(g - w) <= 40 for g, w in zip(got, want)), "%s at %ss is %s, wanted %s %s" % (os.path.basename(str(path)), seconds, got, name, want))


# Streams, chapters and format of a finished file.
def info(path):
    """ffprobe JSON with streams, chapters and format."""
    text = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_chapters", "-show_format", "-of", "json", str(path)],
                          stdout=subprocess.PIPE, check=True).stdout
    return json.loads(text)


# The length of the picture alone, counted from its frames at 25 a second (the end of a subtitle or a sound can run a little longer).
def picture_seconds(path):
    """Video frames divided by 25."""
    text = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames",
                           "-of", "json", str(path)], stdout=subprocess.PIPE, check=True).stdout
    return int(json.loads(text)["streams"][0]["nb_read_frames"]) / 25.0


# A tree fingerprint: path -> (size, mtime, sha256).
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
def attached():
    """Real paths of attached images."""
    raw = subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], stdout=subprocess.PIPE).stdout
    return [os.path.realpath(i.get("image-path", "")) for i in plistlib.loads(raw).get("images", [])]


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class DiscSaveMediaTests(unittest.TestCase):
    """The whole job on our own discs."""

    @classmethod
    def setUpClass(cls):
        """Build the discs once, in folders apart from every output folder."""
        cls.base = tempfile.mkdtemp(prefix="discsave-media-")
        cls.bd = bluray_maker.build_bluray(os.path.join(cls.base, "Film BD"), 2, PARTIAL)
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Film DVD"), 1, rich=True)
        cls.iso = dvd_maker.make_iso(cls.dvd, os.path.join(cls.base, "Film DVD.iso"))
        cls.marked_dvd = protected_looking.copy_disc(cls.dvd, os.path.join(cls.base, "Marked DVD"))
        protected_looking.mark_dvd_scrambled(cls.marked_dvd)
        cls.marked_iso = dvd_maker.make_iso(cls.marked_dvd, os.path.join(cls.base, "Marked DVD.iso"))

    @classmethod
    def tearDownClass(cls):
        """Remove the discs."""
        shutil.rmtree(cls.base, True)

    def setUp(self):
        """A fresh output folder for each test."""
        self.out = tempfile.mkdtemp(prefix="discsave-out-")
        self.addCleanup(shutil.rmtree, self.out, True)

    # Run the job through the real entry point with the run log and failure report stubbed, capturing what it prints.
    def save(self, spec, version, angle=1, name="out.mkv", expect=None, **extra):
        """Result(printed, failed text or None, destination)."""
        destination = os.path.join(self.out, name)
        job = {"source": spec, "kind": "disc", "version": version, "angle": angle, "destination": destination}
        if expect is not None:
            job["expect"] = expect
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

    def no_leftovers(self):
        """No working folder of any kind remains in the output folder."""
        self.assertEqual([n for n in os.listdir(self.out) if n.startswith((".meedya", ".chap-"))], [])

    # ---------------- Blu-ray ----------------

    def test_bluray_angles_are_each_a_whole_film(self):
        """Angles 1, 2 and 3 of playlist 00000: 8 s, four chapters, one picture and one sound track, the angle's own colour."""
        for angle, colour in ((1, "red"), (2, "green"), (3, "yellow")):
            result = self.save({"type": "folder", "path": self.bd}, "00000", angle, "film-%d.mkv" % angle)
            self.assertIsNone(result.failed, result.failed)
            data = info(result.destination)
            self.assertAlmostEqual(float(data["format"]["duration"]), 8.0, delta=0.04 + 0.1)
            self.assertEqual([round(float(c["start_time"])) for c in data["chapters"]], [0, 2, 4, 6])
            self.assertEqual([s["codec_type"] for s in data["streams"]], ["video", "audio"])
            self.assertEqual(data["streams"][0]["codec_name"], "h264")
            self.assertEqual(data["streams"][1]["tags"]["language"], "eng")
            assert_colour(self, result.destination, 3, colour)
            assert_colour(self, result.destination, 7, "orange")
            self.assertIn("MEEDYA_DISC_SAVED=", result.printed)
        self.no_leftovers()

    def test_bluray_directors_cut_differs_at_the_end_and_names_its_join(self):
        """Playlist 00001 ends with the purple scene and the Run Log names the join that is not seamless on the disc."""
        result = self.save({"type": "folder", "path": self.bd}, "00001", 1)
        self.assertIsNone(result.failed, result.failed)
        assert_colour(self, result.destination, 7, "purple")
        self.assertIn("The join at 0:00:06 is not seamless on the disc; it was joined the same way.", result.printed)
        self.assertIn(disc_save.MENUS_TEXT, result.printed)

    def test_bluray_part_items_trim_only_where_needed(self):
        """In = 1 s (a cut point) sends no trim to the join; in = 0.5 s sends one; the length is the sum of the parts."""
        seen = []
        real = worker.run_join_job

        def spy(job, *args, **named):
            seen.append(job)
            return real(job, *args, **named)
        with mock.patch.object(worker, "run_join_job", spy):
            result = self.save({"type": "folder", "path": self.bd}, "00005", 1, "part.mp4")
        self.assertIsNone(result.failed, result.failed)
        self.assertEqual([t.get("start") for t in seen[0]["trims"]], [None, "0.500000", None])
        self.assertEqual([t.get("end") for t in seen[0]["trims"]], [None, None, "1.000000"])
        # MP4 can start exactly between keyframes: 1 s + 1.5 s + 1 s, within a frame of each cut.
        self.assertAlmostEqual(float(info(result.destination)["format"]["duration"]), 3.5, delta=0.1)

    def test_bluray_part_item_in_mkv_starts_early_and_says_so(self):
        """MKV cannot start exactly between keyframes (the join's own rule), so the join starts at the keyframe and the Run Log says so."""
        result = self.save({"type": "folder", "path": self.bd}, "00005", 1, "part.mkv")
        self.assertIsNone(result.failed, result.failed)
        self.assertIn("starts 12 frame(s) early", result.printed)

    def test_bluray_mp4_has_languages(self):
        """An MP4 save carries the audio language too."""
        result = self.save({"type": "folder", "path": self.bd}, "00000", 2, "film.mp4")
        self.assertIsNone(result.failed, result.failed)
        audio = [s for s in info(result.destination)["streams"] if s["codec_type"] == "audio"][0]
        self.assertEqual(audio["tags"]["language"], "eng")

    # ---------------- DVD ----------------

    def test_dvd_angles_in_an_iso(self):
        """Title 1, three angles, from the image: 4 s, four chapters at 0/1/2/3, own colour, the shared end scene."""
        for angle, colour in ((1, "red"), (2, "green"), (3, "yellow")):
            result = self.save({"type": "iso", "path": self.iso}, "title01", angle, "dvd-%d.mkv" % angle)
            self.assertIsNone(result.failed, result.failed)
            data = info(result.destination)
            self.assertAlmostEqual(picture_seconds(result.destination), 4.0, delta=0.04)
            self.assertEqual([round(float(c["start_time"]), 1) for c in data["chapters"]], [0.0, 1.0, 2.0, 3.0])
            assert_colour(self, result.destination, 1.5, colour)
            assert_colour(self, result.destination, 3.5, "orange")
        self.assertNotIn(os.path.realpath(self.iso), attached())
        self.no_leftovers()

    def test_dvd_directors_cut_chained_and_command_titles(self):
        """Title 2 ends purple; title 4 (two chains) has three chapters; title 3 says it may choose scenes."""
        two = self.save({"type": "folder", "path": self.dvd}, "title02", 1, "t2.mkv")
        self.assertIsNone(two.failed, two.failed)
        assert_colour(self, two.destination, 3.5, "purple")
        four = self.save({"type": "folder", "path": self.dvd}, "title04", 1, "t4.mkv")
        self.assertIsNone(four.failed, four.failed)
        data = info(four.destination)
        self.assertAlmostEqual(picture_seconds(four.destination), 4.0, delta=0.04)
        self.assertEqual(len(data["chapters"]), 3)
        three = self.save({"type": "folder", "path": self.dvd}, "title03", 1, "t3.mkv")
        self.assertIsNone(three.failed, three.failed)
        self.assertIn(disc_save.CHOOSE_TEXT, three.printed)

    def test_dvd_languages_and_subtitle_colours(self):
        """The audio is English, the picture subtitles French, and the subtitle track holds the disc's palette."""
        result = self.save({"type": "folder", "path": self.dvd}, "title01", 1)
        self.assertIsNone(result.failed, result.failed)
        tracks = json.loads(subprocess.run(["mkvmerge", "-J", result.destination], stdout=subprocess.PIPE, check=True).stdout)["tracks"]
        audio = [t for t in tracks if t["type"] == "audio"][0]
        subtitle = [t for t in tracks if t["type"] == "subtitles"][0]
        self.assertEqual(audio["properties"]["language"], "eng")
        self.assertEqual(subtitle["properties"]["language"], "fre")
        words = next(iter(disc_dvd.describe_disc(self.dvd)["versions"][0]["palette"].values()))
        expected = "palette: " + ", ".join(disc_save.palette_rgb(word) for word in words)
        self.assertIn(expected.encode("ascii"), bytes.fromhex(subtitle["properties"]["codec_private_data"]))
        self.assertIn(b"size: 352x288", bytes.fromhex(subtitle["properties"]["codec_private_data"]))
        self.assertEqual([t["type"] for t in tracks], ["video", "audio", "subtitles"])

    def test_dvd_pieces_given_to_the_join_are_all_in_the_working_folder(self):
        """D-471: every path handed to the join, and every folder made or tidied, lies in the output folder, never the disc."""
        jobs, made, tidied = [], [], []
        real_join, real_staging, real_tidy = worker.run_join_job, job_control.staging, leftovers.tidy

        def join_spy(job, *args, **named):
            jobs.append(job)
            return real_join(job, *args, **named)

        def staging_spy(prefix, folder):
            made.append(os.path.realpath(folder))
            return real_staging(prefix, folder)

        def tidy_spy(folder, report):
            tidied.append(os.path.realpath(str(folder)))
            return real_tidy(folder, report)
        with mock.patch.object(worker, "run_join_job", join_spy), mock.patch.object(job_control, "staging", staging_spy), \
                mock.patch.object(leftovers, "tidy", tidy_spy):
            result = self.save({"type": "iso", "path": self.iso}, "title01", 1)
        self.assertIsNone(result.failed, result.failed)
        out = os.path.realpath(self.out)
        self.assertEqual(len(jobs), 1)
        for path in jobs[0]["sources"] + [jobs[0]["destination"]]:
            self.assertTrue(os.path.realpath(path).startswith(out + os.sep), path)
            self.assertIn("/.meedya-job-", os.path.realpath(path))
            self.assertNotIn(os.path.realpath(self.dvd), os.path.realpath(path))
        self.assertTrue(made and tidied)
        # The disc job's own working folder and tidy are in the output folder itself; the nested join's are inside that working folder.
        self.assertEqual(sorted({made[0], tidied[0]}), [out])
        for folder in made + tidied:
            self.assertTrue(folder == out or folder.startswith(out + os.sep), folder)
            self.assertFalse(folder.startswith(os.path.realpath(self.dvd)) or folder.startswith(os.path.realpath(self.base) + os.sep + "Film"), folder)

    # ---------------- refusals ----------------

    def test_protected_looking_discs_are_refused_and_leave_nothing(self):
        """Marked DVD (folder and image), AACS and BD+ marker files and copy-permission bits: refused with the wording, nothing made."""
        aacs = protected_looking.copy_disc(self.bd, os.path.join(self.base, "AACS BD"))
        protected_looking.add_aacs_marker(aacs)
        bdplus = protected_looking.copy_disc(self.bd, os.path.join(self.base, "BDPLUS BD"))
        protected_looking.add_bdplus_marker(bdplus)
        bits = protected_looking.copy_disc(self.bd, os.path.join(self.base, "BITS BD"))
        protected_looking.mark_bluray_copy_bits(bits)
        cases = [({"type": "folder", "path": self.marked_dvd}, "title01"), ({"type": "iso", "path": self.marked_iso}, "title01"),
                 ({"type": "folder", "path": aacs}, "00000"), ({"type": "folder", "path": bdplus}, "00000"),
                 ({"type": "folder", "path": bits}, "00000")]
        for spec, version in cases:
            before = sorted(os.listdir(self.out))
            result = self.save(spec, version)
            self.assertIsNotNone(result.failed, spec)
            self.assertIn(disc_common.PROTECTED_TEXT, result.failed)
            self.assertEqual(sorted(os.listdir(self.out)), before)
        self.assertNotIn(os.path.realpath(self.marked_iso), attached())

    def test_destination_inside_the_disc_is_refused_before_any_read(self):
        """The disc root, VIDEO_TS and BDMV/STREAM are refused with nothing read."""
        with mock.patch.object(disc_dvd, "_read_stream_bytes", side_effect=AssertionError("read")) as dvd_reads, \
                mock.patch.object(disc_bluray, "_read_stream_bytes", side_effect=AssertionError("read")) as bd_reads:
            for spec, folder in (({"type": "folder", "path": self.dvd}, self.dvd), ({"type": "folder", "path": self.dvd}, os.path.join(self.dvd, "VIDEO_TS")),
                                 ({"type": "folder", "path": self.bd}, os.path.join(self.bd, "BDMV", "STREAM"))):
                before = tree(self.dvd), tree(self.bd)
                destination = os.path.join(folder, "out.mkv")
                job = {"source": spec, "version": "title01", "angle": 1, "destination": destination}
                printed = io.StringIO()
                with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(self.out, "log"), None)), \
                        mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", printed), \
                        mock.patch.object(worker, "report_failure") as report:
                    with self.assertRaises(SystemExit):
                        worker.run_disc_save_job(job)
                self.assertIn("inside the disc", str(report.call_args.args[1]))
                self.assertEqual((tree(self.dvd), tree(self.bd)), before)
            self.assertEqual(dvd_reads.call_count + bd_reads.call_count, 0)

    def test_existing_destination_is_refused_and_unchanged(self):
        """A file already at the destination is never replaced."""
        path = os.path.join(self.out, "taken.mkv")
        with open(path, "wb") as handle:
            handle.write(b"keep me")
        result = self.save({"type": "folder", "path": self.dvd}, "title01", 1, "taken.mkv")
        self.assertIsNotNone(result.failed)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), b"keep me")
        self.assertEqual(os.listdir(self.out), ["taken.mkv"])

    def test_too_little_room_writes_nothing(self):
        """When the drive is nearly full the job says so in words and creates nothing."""
        usage = shutil.disk_usage(self.out)
        with mock.patch.object(shutil, "disk_usage", return_value=shutil._ntuple_diskusage(usage.total, usage.total - 1000, 1000)):
            result = self.save({"type": "folder", "path": self.dvd}, "title01", 1)
        self.assertIn("Not enough free space", result.failed)
        self.assertEqual(os.listdir(self.out), [])

    def test_a_changed_disc_is_refused(self):
        """The listing the person saw (length, number of items) must still match."""
        result = self.save({"type": "folder", "path": self.dvd}, "title01", 1, expect={"duration_seconds": 99.0, "items": 4})
        self.assertIn("changed since it was listed", result.failed)
        self.assertEqual(os.listdir(self.out), [])

    def test_angle_that_does_not_exist_is_refused(self):
        """Angle 5 of a three-angle title is refused in words."""
        result = self.save({"type": "folder", "path": self.dvd}, "title01", 5)
        self.assertIn("angle", result.failed)
        self.assertEqual(os.listdir(self.out), [])

    # ---------------- the source is never touched ----------------

    def test_sources_unchanged_and_image_released_after_success_refusal_and_stop(self):
        """Folder tree and image hash are identical, and the image is detached, after a save, a refusal and a stop."""
        before_dvd, before_bd = tree(self.dvd), tree(self.bd)
        with open(self.iso, "rb") as handle:
            before_iso = hashlib.sha256(handle.read()).hexdigest()
        self.assertIsNone(self.save({"type": "iso", "path": self.iso}, "title01", 1, "a.mkv").failed)
        self.assertNotIn(os.path.realpath(self.iso), attached())
        self.assertIsNotNone(self.save({"type": "iso", "path": self.iso}, "title99", 1, "b.mkv").failed)
        self.assertNotIn(os.path.realpath(self.iso), attached())
        with mock.patch.object(disc_save, "copy_plan", side_effect=job_control.Cancelled()):
            with self.assertRaises(job_control.Cancelled):
                self.save({"type": "iso", "path": self.iso}, "title01", 1, "c.mkv")
        self.assertNotIn(os.path.realpath(self.iso), attached())
        self.assertEqual(sorted(os.listdir(self.out)), ["a.mkv"])
        self.assertEqual((tree(self.dvd), tree(self.bd)), (before_dvd, before_bd))
        with open(self.iso, "rb") as handle:
            self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), before_iso)

    def test_plain_joins_are_unchanged(self):
        """The ordinary join never reads the disc modules: its code path has no disc step (run_join_job is called, not edited)."""
        with open(os.path.join(os.path.dirname(worker.__file__), "remux_helper.py"), encoding="utf-8") as handle:
            text = handle.read()
        start = text.index("def run_join_job(")
        end = text.index("# Saving a version and angle of a disc (docs/plans")
        self.assertNotIn("disc_save", text[start:end])
        self.assertNotIn("disc_dvd", text[start:end])

    # ---------------- a stop never leaves the image attached (review item 1) ----------------

    def test_stop_inside_the_block_releases_the_image(self):
        """A stop that arrives while the image is open still detaches it."""
        with self.assertRaises(job_control.Cancelled):
            with disc_bluray.mounted_image(self.iso):
                self.assertIn(os.path.realpath(self.iso), attached())
                raise job_control.Cancelled()
        self.assertNotIn(os.path.realpath(self.iso), attached())

    def test_stop_right_after_the_attach_releases_the_image(self):
        """A stop landing after hdiutil attached the image but before its answer was read (the old gap)."""
        real = disc_bluray._hdiutil

        def attach_then_stop(arguments, timeout=120):
            answer = real(arguments, timeout)
            if arguments[0] == "attach":
                raise job_control.Cancelled()
            return answer
        with mock.patch.object(disc_bluray, "_hdiutil", attach_then_stop):
            with self.assertRaises(job_control.Cancelled):
                with disc_bluray.mounted_image(self.iso):
                    self.fail("must not be reached")
        self.assertNotIn(os.path.realpath(self.iso), attached())

    def test_stop_in_the_middle_of_the_detach_still_detaches(self):
        """The first detach is cut short by a stop: the image is still let go, and the stop is carried on afterwards."""
        real, state = disc_bluray._detach, {"cut": False}

        def cut_once(target):
            if not state["cut"]:
                state["cut"] = True
                raise job_control.Cancelled()
            return real(target)
        with mock.patch.object(disc_bluray, "_detach", cut_once):
            with self.assertRaises(job_control.Cancelled):
                with disc_bluray.mounted_image(self.iso):
                    pass
        self.assertNotIn(os.path.realpath(self.iso), attached())

    def test_a_disc_image_the_person_opened_is_listed_through_their_mount_and_stays_attached(self):
        """The person has the real test disc image open in Finder: the listing works and their attachment is still there."""
        done = subprocess.run(["/usr/bin/hdiutil", "attach", "-plist", self.iso], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(done.returncode, 0)
        device = [e["dev-entry"] for e in plistlib.loads(done.stdout)["system-entities"] if "dev-entry" in e][0]
        try:
            printed = io.StringIO()
            with mock.patch("sys.stdout", printed):
                worker.run_disc_list(json.dumps({"type": "iso", "path": self.iso}))
            self.assertIn("MEEDYA_DISC=", printed.getvalue())
            self.assertIn(os.path.realpath(self.iso), attached())
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", "-force", device], capture_output=True)
        self.assertNotIn(os.path.realpath(self.iso), attached())

    def test_a_stop_signal_to_the_job_group_cannot_reach_hdiutil(self):
        """hdiutil runs in its own session, so the stop's signals to the job's process group miss it."""
        seen = {}
        real = disc_bluray.subprocess.run

        def spy(*args, **named):
            seen.update(named)
            return real(*args, **named)
        with mock.patch.object(disc_bluray.subprocess, "run", spy):
            disc_bluray._hdiutil(["info"], 30)
        self.assertTrue(seen.get("start_new_session"))

    def test_refusal_with_a_detach_that_fails_keeps_the_refusal(self):
        """A refusal (exit 1) is not replaced by a 'could not be released' error; the person is told on the error output."""
        errors = io.StringIO()
        with mock.patch.object(disc_bluray, "_detach", return_value=False), mock.patch.object(disc_bluray, "_devices_of", return_value=[]), \
                mock.patch("sys.stderr", errors):
            result = self.save({"type": "iso", "path": self.iso}, "title99", 1, "b.mkv")
        self.assertIsNotNone(result.failed)
        self.assertNotIn("could not be released", result.failed)
        self.assertIn("eject it yourself", errors.getvalue())
        # Put the machine back as it was: the fake detach let nothing go.
        for device in disc_bluray._devices_of(self.iso):
            disc_bluray._detach(device)
        self.assertNotIn(os.path.realpath(self.iso), attached())

    # ---------------- listing ----------------

    def test_list_disc_line_for_an_image(self):
        """--list-disc prints one MEEDYA_DISC= line with no /Volumes text and names that follow the rule."""
        printed = io.StringIO()
        with mock.patch("sys.stdout", printed):
            worker.run_disc_list(json.dumps({"type": "iso", "path": self.iso}))
        text = printed.getvalue().strip()
        self.assertTrue(text.startswith("MEEDYA_DISC="))
        self.assertEqual(len(text.splitlines()), 1)
        self.assertNotIn("/Volumes", text)
        data = json.loads(text[len("MEEDYA_DISC="):])
        names = [o["suggestedName"] for o in data["outputs"]]
        self.assertIn("Film DVD (Version 1, angle 1).mkv", names)
        self.assertEqual(os.listdir(self.out), [])
        self.assertNotIn(os.path.realpath(self.iso), attached())


# Play items that start and end exactly on the clip's cut points (1 s and 2 s of a 3 s clip), as playlist 00007.
ON_CUT_POINTS = {7: [([2], 1, (1.0, 2.0))], 8: [([2], 1, (0.0, 1.0)), ([2], 1, (1.0, 3.0))]}


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class BlurayCutPointTests(unittest.TestCase):
    """A part-clip play item that ends exactly on a cut point keeps its last frames and sound (review item 7)."""

    @classmethod
    def setUpClass(cls):
        """A 3-second-per-clip disc whose playlists start and end on cut points."""
        cls.base = tempfile.mkdtemp(prefix="discsave-cut-")
        cls.bd = bluray_maker.build_bluray(os.path.join(cls.base, "Cut BD"), 3, ON_CUT_POINTS, audio_lag=0.6)
        # The same without the sound lag: for the join test (the sound that comes before a cut is a separate matter, issue #642).
        cls.plain = bluray_maker.build_bluray(os.path.join(cls.base, "Plain BD"), 3, ON_CUT_POINTS)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def save(self, version, name, disc=None):
        """Save the version (an MP4 when the name says so) and return the ffprobe data."""
        out = tempfile.mkdtemp(prefix="discsave-cutout-")
        self.addCleanup(shutil.rmtree, out, True)
        destination = os.path.join(out, name)
        job = {"source": {"type": "folder", "path": disc or self.bd}, "kind": "disc", "version": version, "angle": 1,
               "destination": destination}
        failed = None
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()), \
                mock.patch.object(worker, "report_failure") as report:
            try:
                worker.run_disc_save_job(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else "failed"
        self.assertIsNone(failed, failed)
        self.last_path = destination
        return info(destination)

    def ends(self, data):
        """((start, end) of the picture, (start, end) of the sound) in seconds, from the packets of the saved file."""
        found = {}
        for kind in ("video", "audio"):
            raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind[0], "-show_entries", "packet=pts_time,duration_time",
                                  "-of", "json", self.last_path], stdout=subprocess.PIPE, check=True).stdout
            packets = json.loads(raw)["packets"]
            found[kind] = (min(float(p["pts_time"]) for p in packets),
                           max(float(p["pts_time"]) + float(p.get("duration_time") or 0) for p in packets))
        return found["video"], found["audio"]

    def test_item_ending_on_a_cut_point_keeps_its_last_frames_and_sound(self):
        """In = 1 s and out = 2 s, both on cut points: one second of picture, and the sound is as long (within a frame)."""
        data = self.save("00007", "cut.mp4")
        video, audio = self.ends(data)
        self.assertAlmostEqual(video[1] - video[0], 1.0, delta=0.1)
        self.assertGreaterEqual(audio[1], video[1] - 0.05)

    def test_two_items_on_cut_points_join_with_no_gap(self):
        """0-1 s then 1-3 s of the same clip: three seconds, no hole at the join, sound as long as the picture."""
        data = self.save("00008", "two.mkv", self.plain)
        video, audio = self.ends(data)
        self.assertAlmostEqual(video[1] - video[0], 3.0, delta=0.1)
        self.assertGreaterEqual(audio[1], video[1] - 0.05)


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class DvdTrackLayoutTests(unittest.TestCase):
    """A disc whose scenes have different subtitle tracks: one whose first subtitle comes after about 5.3 MB, one with none
    (review items 3 and 4, issue #641). Every track the disc really carries must reach the saved file."""

    @classmethod
    def setUpClass(cls):
        """A realistic DVD: intro has a LATE subtitle, angle 2 / outro / director's cut have none."""
        cls.base = tempfile.mkdtemp(prefix="discsave-layout-")
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Layout DVD"), 1, rich=True, realistic=True)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def save(self, version, angle, name="out.mkv"):
        """Run the job; (failed text or None, destination, printed)."""
        out = tempfile.mkdtemp(prefix="discsave-layout-out-")
        self.addCleanup(shutil.rmtree, out, True)
        destination = os.path.join(out, name)
        job = {"source": {"type": "folder", "path": self.dvd}, "kind": "disc", "version": version, "angle": angle,
               "destination": destination}
        printed, failed = io.StringIO(), None
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", printed), \
                mock.patch.object(worker, "report_failure") as report:
            try:
                worker.run_disc_save_job(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else "failed"
        return failed, destination, printed.getvalue()

    def packets(self, path, kind):
        """How many packets of that kind (s = subtitles, a = audio) the saved file holds."""
        raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-count_packets", "-show_entries",
                              "stream=nb_read_packets", "-of", "csv=p=0", path], stdout=subprocess.PIPE, check=True).stdout.split()
        return [int(n) for n in raw]

    def test_the_realistic_disc_really_has_the_problem(self):
        """Guard for the fixture: FFmpeg's default look-ahead misses the late subtitle of the first piece."""
        disc = disc_dvd.DvdDisc(self.dvd)
        piece = disc_save.dvd_pieces(disc, 1, 1)[0]
        folder = tempfile.mkdtemp(prefix="discsave-layout-piece-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "p.vob")
        disc_save.copy_dvd_piece(disc, piece, path)
        shown = [s["codec_type"] for s in worker.disc_probe(path)["streams"]]
        self.assertNotIn("subtitle", shown)

    def test_late_and_missing_subtitles_all_reach_the_file(self):
        """Title 1, angle 1: the first scene's subtitle comes late, the third scene has none. One French subtitle track with
        packets from the scenes that have them, one sound track, nothing dropped, no pairing question."""
        failed, destination, printed = self.save("title01", 1)
        self.assertIsNone(failed, failed)
        data = info(destination)
        kinds = [s["codec_type"] for s in data["streams"]]
        self.assertEqual(kinds, ["video", "audio", "subtitle"])
        self.assertEqual(data["streams"][2]["tags"]["language"], "fre")
        # The late subtitle (scene 1), an early one (scene 2) and one in scene 4: three subtitles in all.
        self.assertEqual(self.packets(destination, "s"), [3])
        self.assertNotIn("different tracks", printed)

    def test_the_late_subtitle_is_taken_out_by_its_stream_id_with_the_ordinary_look_ahead(self):
        """FFmpeg is never told a wider look-ahead (that costs gigabytes of memory on a film); the late subtitle comes from a side
        file of its own and lands at its own time (0.6 s into the scene), not at the start."""
        seen = []
        real = worker.run

        def spy(*command, **named):
            seen.append([str(part) for part in command])
            return real(*command, **named)
        with mock.patch.object(worker, "run", spy):
            failed, destination, _printed = self.save("title01", 1)
        self.assertIsNone(failed, failed)
        for command in seen:
            self.assertNotIn("-analyzeduration", command)
            self.assertNotIn("-probesize", command)
        self.assertTrue(any("-itsoffset" in command for command in seen))
        raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                              destination], stdout=subprocess.PIPE, check=True).stdout.split()
        video = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-read_intervals",
                                "%+#1", "-of", "csv=p=0", destination], stdout=subprocess.PIPE, check=True).stdout.split()
        self.assertAlmostEqual(float(raw[0]) - float(video[0]), 0.6, delta=0.15)
        # No side file is left behind.
        self.assertEqual([n for n in os.listdir(os.path.dirname(destination)) if "stream-" in n], [])

    def test_a_title_whose_scenes_have_no_subtitle_at_all_still_saves(self):
        """Title 2 angle 2 uses only scenes without subtitles apart from the late first one: it saves, one subtitle."""
        failed, destination, _printed = self.save("title02", 2)
        self.assertIsNone(failed, failed)
        self.assertEqual([s["codec_type"] for s in info(destination)["streams"]], ["video", "audio", "subtitle"])
        self.assertEqual(self.packets(destination, "s"), [1])


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class DvdPictureSubtitleFormatTests(unittest.TestCase):
    """A DVD whose subtitles are pictures, saved as MKV, MP4 and MOV (D-547): MP4 keeps the pictures as they are AND gets text,
    MOV gets text and the pictures as .idx/.sub files beside the film, and a reader that cannot run falls back to MKV."""

    @classmethod
    def setUpClass(cls):
        """The realistic DVD of the layout tests: its first subtitle comes late, one subtitle track, three cues in all."""
        cls.base = tempfile.mkdtemp(prefix="discsave-pictures-")
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Pictures DVD"), 1, rich=True, realistic=True)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def save(self, name, **more):
        """Run the disc job for title 1; (failed text or None, destination, printed text, the output folder)."""
        out = tempfile.mkdtemp(prefix="discsave-pictures-out-")
        self.addCleanup(shutil.rmtree, out, True)
        destination = os.path.join(out, name)
        job = dict({"source": {"type": "folder", "path": self.dvd}, "kind": "disc", "version": "title01", "angle": 1,
                    "destination": destination}, **more)
        printed, failed = io.StringIO(), None
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", printed), \
                mock.patch.object(worker, "report_failure") as report:
            try:
                worker.run_disc_save_job(job)
            except SystemExit:
                failed = str(report.call_args.args[1]) if report.call_args else "failed"
        return failed, destination, printed.getvalue(), out

    def kinds(self, path):
        """The (codec, tag) of every track of a file, in order."""
        return [(s["codec_name"], s.get("codec_tag_string")) for s in info(path)["streams"]]

    def cues(self, path):
        """The pictures of the first subtitle track: [(start time text, size)], read as packets."""
        raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s:0", "-show_entries", "packet=pts_time,size",
                              "-of", "csv=p=0", path], stdout=subprocess.PIPE, check=True).stdout.decode().split()
        return [(row.split(",")[0], int(row.split(",")[1])) for row in raw]

    def palette(self, path, folder):
        """The 16 colours of the first picture subtitle track, as numbers, read through a Matroska copy and mkvextract."""
        copy = os.path.join(folder, "palette-copy.mkv")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-map", "0:s:0", "-c", "copy", copy], check=True)
        subprocess.run(["mkvextract", "tracks", copy, "0:" + os.path.join(folder, "palette-copy.idx")], check=True,
                       stdout=subprocess.DEVNULL)
        with open(os.path.join(folder, "palette-copy.idx"), encoding="utf-8") as file:
            text = file.read()
        line = next(row for row in text.splitlines() if row.lower().startswith("palette:"))
        return [int(word.strip(), 16) for word in line.split(":", 1)[1].split(",")]

    def test_the_default_mp4_holds_the_pictures_and_has_the_originals_beside_it(self):
        """No choice given: MP4 gets 'both' (the owner's default). The three cues are all there, at the same times and sizes as in
        the MKV, with the same colours (within one step), and the originals are saved beside the film."""
        failed, mkv, _printed, mkv_out = self.save("o.mkv")
        self.assertIsNone(failed, failed)
        failed, mp4, _printed, out = self.save("o.mp4")
        self.assertIsNone(failed, failed)
        self.assertEqual(self.kinds(mp4)[2], ("dvd_subtitle", "mp4s"))
        self.assertEqual(self.cues(mp4), self.cues(mkv))
        self.assertEqual(len(self.cues(mp4)), 3, "the last cue is not dropped")
        # The colours come back through a colour-space round trip inside the MP4: each channel may move by a few steps (measured: up to 4 of 255).
        mp4_colours, mkv_colours = self.palette(mp4, out), self.palette(mkv, mkv_out)
        self.assertEqual(len(mp4_colours), 16)
        self.assertTrue(all(abs(((a >> s) & 255) - ((b >> s) & 255)) <= 5
                            for a, b in zip(mp4_colours, mkv_colours) for s in (0, 8, 16)))
        self.assertEqual(info(mp4)["streams"][2]["tags"]["language"], "fre")
        # The originals sit straight beside the film as "<name>.<language>.<ending>" (D-554); no folder, no track number, no working files.
        self.assertTrue(all(os.path.isfile(os.path.join(out, name)) for name in ("o.fr.mks", "o.fr.idx", "o.fr.sub")))
        self.assertFalse(os.path.exists(os.path.join(out, "o.mp4.subtitles")))
        self.assertEqual([name for name in os.listdir(out) if "ocr" in name or name == "manifest.json"], [])
        self.assertEqual([name for name in os.listdir(out) if name.startswith(".meedya-")], [])

    def test_keep_puts_only_the_pictures_in_the_mp4_and_makes_no_extra_files(self):
        """'keep': the pictures are copied in; no text is made and nothing is saved beside the film."""
        failed, mp4, _printed, out = self.save("k.mp4", dvdSubtitlesMP4="keep")
        self.assertIsNone(failed, failed)
        self.assertIn(("dvd_subtitle", "mp4s"), self.kinds(mp4))
        self.assertFalse(os.path.exists(mp4 + ".subtitles"))

    def test_text_leaves_the_pictures_out_of_the_mp4_but_keeps_them_beside_it(self):
        """'text': no picture track in the MP4; the originals are .idx/.sub (and .mks) files beside it."""
        failed, mp4, _printed, _out = self.save("t.mp4", dvdSubtitlesMP4="text")
        self.assertIsNone(failed, failed)
        self.assertNotIn("dvd_subtitle", [codec for codec, _tag in self.kinds(mp4)])
        self.assertTrue(os.path.isfile(os.path.splitext(mp4)[0] + ".fr.idx"))
        self.assertTrue(os.path.isfile(os.path.splitext(mp4)[0] + ".fr.sub"))
        self.assertFalse(os.path.exists(mp4 + ".subtitles"))

    def test_a_mov_gets_no_picture_track_and_has_the_vobsub_files_beside_it(self):
        """MOV cannot hold the pictures: any MP4 choice is ignored; the .idx and .sub files sit beside the film."""
        failed, mov, _printed, _out = self.save("m.mov", dvdSubtitlesMP4="keep")
        self.assertIsNone(failed, failed)
        self.assertNotIn("dvd_subtitle", [codec for codec, _tag in self.kinds(mov)])
        with open(os.path.splitext(mov)[0] + ".fr.idx", encoding="utf-8") as file:
            idx = file.read()
        self.assertIn("palette:", idx)
        self.assertGreater(os.path.getsize(os.path.splitext(mov)[0] + ".fr.sub"), 0)

    def test_a_wrong_choice_is_refused_before_anything_is_read(self):
        """A choice that is not text, keep or both fails at once with a plain sentence and leaves nothing."""
        failed, mp4, _printed, out = self.save("w.mp4", dvdSubtitlesMP4="pictures")
        self.assertIn("text, keep or both", failed or "")
        self.assertFalse(os.path.exists(mp4))

    def test_a_reader_that_cannot_run_saves_an_mkv_and_says_so_in_one_line(self):
        """Text cannot be made at all: the joined MKV is saved under a free name with the reason; with 'keep' no text is needed so the
        MP4 is still made."""
        broken = mock.patch.object(worker, "draft_pgs_subtitles", side_effect=RuntimeError("the reader tool is missing"))
        with broken:
            failed, mp4, printed, out = self.save("r.mp4")
            self.assertIsNone(failed, failed)
            self.assertFalse(os.path.exists(mp4))
            self.assertTrue(os.path.isfile(os.path.join(out, "r.mkv")))
            self.assertIn("saved as MKV", printed)
            self.assertIn("the reader tool is missing", printed)
            self.assertIn('"note"', printed)
            self.assertIn("dvd_subtitle", [codec for codec, _tag in self.kinds(os.path.join(out, "r.mkv"))])
            failed, kept, _printed, _out = self.save("kept.mp4", dvdSubtitlesMP4="keep")
        self.assertIsNone(failed, failed)
        self.assertTrue(os.path.isfile(kept))

    def test_the_mkv_fallback_takes_a_free_name(self):
        """The name r.mkv is already taken: the fallback is 'r (2).mkv', never an overwrite."""
        with mock.patch.object(worker, "draft_pgs_subtitles", side_effect=RuntimeError("no reader")):
            out = tempfile.mkdtemp(prefix="discsave-pictures-taken-")
            self.addCleanup(shutil.rmtree, out, True)
            with open(os.path.join(out, "r.mkv"), "wb") as file:
                file.write(b"mine")
            job = {"source": {"type": "folder", "path": self.dvd}, "kind": "disc", "version": "title01", "angle": 1,
                   "destination": os.path.join(out, "r.mp4")}
            with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                    mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()):
                worker.run_disc_save_job(job)
        with open(os.path.join(out, "r.mkv"), "rb") as file:
            self.assertEqual(file.read(), b"mine")
        self.assertTrue(os.path.isfile(os.path.join(out, "r (2).mkv")))

    def test_an_existing_subtitle_file_stops_the_job_before_the_long_work(self):
        """A subtitle file already called o.fr.idx beside the chosen name (D-554): refused, nothing written."""
        out = tempfile.mkdtemp(prefix="discsave-pictures-folder-")
        self.addCleanup(shutil.rmtree, out, True)
        open(os.path.join(out, "o.fr.idx"), "wb").close()
        job = {"source": {"type": "folder", "path": self.dvd}, "kind": "disc", "version": "title01", "angle": 1,
               "destination": os.path.join(out, "o.mp4")}
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()), \
                mock.patch.object(worker, "report_failure") as report:
            with self.assertRaises(SystemExit):
                worker.run_disc_save_job(job)
        self.assertIn("already exist", str(report.call_args.args[1]))
        self.assertFalse(os.path.exists(os.path.join(out, "o.mp4")))

    def test_a_disc_without_picture_subtitles_still_takes_the_plain_route(self):
        """A Blu-ray test disc (no subtitles) as MP4: no joined MKV step, no subtitle folder."""
        bd = bluray_maker.build_bluray(os.path.join(self.base, "Plain BD"), 2)
        out = tempfile.mkdtemp(prefix="discsave-pictures-plain-")
        self.addCleanup(shutil.rmtree, out, True)
        listing = disc_bluray.describe_disc(bd)
        version = listing["versions"][0]["id"]
        job = {"source": {"type": "folder", "path": bd}, "kind": "disc", "version": version, "angle": 1,
               "destination": os.path.join(out, "b.mp4")}
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()), \
                mock.patch.object(worker, "run_native_job") as nested:
            worker.run_disc_save_job(job)
        nested.assert_not_called()
        self.assertTrue(os.path.isfile(os.path.join(out, "b.mp4")))
        self.assertFalse(os.path.exists(os.path.join(out, "b.mp4.subtitles")))

    def test_blu_ray_pictures_take_the_same_route_as_dvd_pictures(self):
        """A Blu-ray whose subtitles are PGS pictures goes through the joined MKV and the Remuxing steps like a DVD (the join itself
        refuses PGS in MP4); the check is made on a disc with the route forced, because no PGS fixture can be made here."""
        self.assertTrue(worker.disc_has_picture_subtitles("bluray", [{"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle"}]))
        self.assertFalse(worker.disc_has_picture_subtitles("bluray", [{"codec_type": "subtitle", "codec_name": "subrip"}]))
        self.assertTrue(worker.disc_has_picture_subtitles("dvd", [{"codec_type": "subtitle", "id": "0x20"}]))
        self.assertFalse(worker.disc_has_picture_subtitles("dvd", [{"codec_type": "audio"}]))
        bd = bluray_maker.build_bluray(os.path.join(self.base, "Forced BD"), 2)
        out = tempfile.mkdtemp(prefix="discsave-pictures-bd-")
        self.addCleanup(shutil.rmtree, out, True)
        version = disc_bluray.describe_disc(bd)["versions"][0]["id"]
        job = {"source": {"type": "folder", "path": bd}, "kind": "disc", "version": version, "angle": 1,
               "destination": os.path.join(out, "b.mp4")}
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()), \
                mock.patch.object(worker, "disc_has_picture_subtitles", return_value=True), \
                mock.patch.object(worker, "run_native_job", wraps=worker.run_native_job) as nested:
            worker.run_disc_save_job(job)
        nested.assert_called_once()
        self.assertTrue(nested.call_args.kwargs.get("nested"))
        self.assertTrue(os.path.isfile(os.path.join(out, "b.mp4")))
