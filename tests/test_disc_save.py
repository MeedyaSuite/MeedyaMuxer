# Tests for src/engine/disc_save.py that run no join: names, refusals, listing, chapters, languages, palette, space, copiers.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_save

The test discs are made by tests/disc_fixtures (needs FFmpeg; those tests are skipped without it). No real disc, no decryption."""
# hashlib proves the source is unchanged; json checks the listing; os, plistlib, shutil, subprocess, tempfile and unittest are helpers.
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import disc_bluray
import disc_common
import disc_dvd
import disc_save
from disc_fixtures import bluray_maker, clips, dvd_maker, protected_looking

HAVE_FFMPEG = clips.ffmpeg_available()


# A fresh temporary folder that is removed when the test ends.
def _temp(case, prefix="discsave-"):
    """A throw-away folder."""
    folder = tempfile.mkdtemp(prefix=prefix)
    case.addCleanup(shutil.rmtree, folder, True)
    return folder


# The sha256 of every file under a folder with its size and modification time: the "source is unchanged" fingerprint.
def _tree(folder):
    """{relative path: (size, mtime, sha256)}."""
    out = {}
    for base, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read()).hexdigest()
            out[os.path.relpath(path, folder)] = (os.path.getsize(path), os.path.getmtime(path), digest)
    return out


# Names of the images hdiutil still has attached (so a test can prove an image was released).
def _attached():
    """Image paths in `hdiutil info -plist`."""
    import plistlib
    raw = subprocess.run(["/usr/bin/hdiutil", "info", "-plist"], stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
    return [os.path.realpath(i.get("image-path", "")) for i in plistlib.loads(raw).get("images", [])]


class PureHelperTests(unittest.TestCase):
    """Parts that need no disc at all."""

    def test_palette_black_and_grey(self):
        """0x108080 is the darkest grey the disc palette holds: 101010."""
        self.assertEqual(disc_save.palette_rgb(0x108080), "101010")
        self.assertEqual(disc_save.palette_rgb(0xEB8080), "ebebeb")

    def test_palette_is_clamped(self):
        """A very red or very blue entry never leaves 00..ff."""
        text = disc_save.palette_rgb(0xFFFFFF)
        self.assertEqual(len(text), 6)
        self.assertTrue(all(c in "0123456789abcdef" for c in text))
        self.assertEqual(disc_save.palette_rgb(0x000000)[:2], "00")

    def test_space_is_three_times_plus_cushion(self):
        """The space rule is 3 x the copied bytes + 16 MB."""
        self.assertEqual(disc_save.space_needed(1000), 3000 + 16 * 1000 * 1000)

    def test_names(self):
        """Version and angle parts appear only when they mean something."""
        make = disc_save.suggested_name
        self.assertEqual(make("Film", 2, 1, True, 3), "Film (Version 2, angle 1).mkv")
        self.assertEqual(make("Film", 1, 1, False, 3), "Film (Version 1).mkv")
        self.assertEqual(make("Film", 1, 2, True, 1), "Film (angle 2).mkv")
        self.assertEqual(make("Film", 1, 1, False, 1), "Film.mkv")
        self.assertEqual(make("Film", 1, 1, False, 1, ".mp4"), "Film.mp4")

    def test_names_are_cleaned(self):
        """A slash or colon in the disc name cannot reach the file name."""
        name = disc_save.suggested_name("A/B: C\x01", 1, 1, False, 1)
        self.assertNotIn("/", name)
        self.assertNotIn(":", name)
        self.assertEqual(name, "A-B- C-.mkv")

    def test_chapter_document(self):
        """Chapters are named in order and a start past the end is left out with a note."""
        document, notes = disc_save.chapter_document([0, 2, 4, 6, 9], 8.0)
        rows = document["editions"][0]["chapters"]
        self.assertEqual(len(rows), 4)
        self.assertEqual([r["names"][0]["name"] for r in rows], ["Chapter %d" % n for n in range(1, 5)])
        self.assertEqual(rows[1]["start"], 2 * 10 ** 9)
        self.assertEqual(len(notes), 1)
        self.assertIn("left out", notes[0])

    def test_languages_dvd_by_stream_number(self):
        """DVD ids map to the disc's own index: AC-3 0x80+i, picture subtitles 0x20+i."""
        version = {"audio": [{"index": 0, "language": "en"}, {"index": 1, "language": "fr"}],
                   "subtitles": [{"index": 0, "language": "de"}, {"index": 1, "language": None}]}
        probe = [{"codec_type": "video", "id": "0x1e0"}, {"codec_type": "audio", "id": "0x81"},
                 {"codec_type": "audio", "id": "0x80"}, {"codec_type": "subtitle", "id": "0x20"}]
        found = disc_save.track_languages(probe, version, "dvd")
        self.assertEqual(found["audio"], ["fr", "en"])
        self.assertEqual(found["subtitle"], ["de"])
        self.assertEqual(found["notes"], [])

    def test_languages_by_order_when_ids_missing(self):
        """Without ids the order is used, and the notes say so."""
        version = {"audio": [{"index": 0, "language": "en"}], "subtitles": []}
        found = disc_save.track_languages([{"codec_type": "audio"}], version, "dvd")
        self.assertEqual(found["audio"], ["en"])
        self.assertTrue(found["notes"])

    def test_languages_bluray_by_packet_id(self):
        """Blu-ray ids are the packet ids of the playlist's stream table."""
        version = {"audio": [{"pid": 0x1100, "language": "eng"}, {"pid": 0x1101, "language": "und"}], "subtitles": []}
        found = disc_save.track_languages([{"codec_type": "audio", "id": "0x1101"}, {"codec_type": "audio", "id": "0x1100"}],
                                          version, "bluray")
        self.assertEqual(found["audio"], [None, "eng"])

    def test_inside_source_is_refused(self):
        """A destination in the disc, VIDEO_TS, BDMV or the image's mount is refused; one beside it is fine."""
        root = _temp(self)
        for sub in ("VIDEO_TS", "BDMV/STREAM"):
            os.makedirs(os.path.join(root, sub))
            with self.assertRaises(disc_common.DiscError) as caught:
                disc_save.refuse_inside_source(os.path.join(root, sub, "out.mkv"), [root])
            self.assertIn("inside the disc", str(caught.exception))
        with self.assertRaises(disc_common.DiscError):
            disc_save.refuse_inside_source(os.path.join(root, "out.mkv"), [root])
        disc_save.refuse_inside_source(os.path.join(os.path.dirname(root), "out.mkv"), [root])
        # A link into the disc cannot get past the real-path comparison.
        link = root + "-link"
        os.symlink(root, link)
        self.addCleanup(os.unlink, link)
        with self.assertRaises(disc_common.DiscError):
            disc_save.refuse_inside_source(os.path.join(link, "out.mkv"), [root])
        # The image file itself is not a destination.
        with self.assertRaises(disc_common.DiscError):
            disc_save.refuse_inside_source("/x/disc.iso", ["/x/disc.iso"])

    def test_sacd_and_dvd_audio_refused(self):
        """An SACD image and a folder with only AUDIO_TS get the plain wording."""
        folder = _temp(self)
        iso = os.path.join(folder, "disc.iso")
        with open(iso, "wb") as handle:
            handle.write(bytes(510 * 2048) + b"SACDMTOC" + bytes(2048))
        with mock.patch.object(disc_bluray, "mounted_image", side_effect=AssertionError("must not mount")):
            with self.assertRaises(disc_common.DiscError) as caught:
                with disc_save.open_source({"type": "iso", "path": iso}):
                    pass
        self.assertIn("SACD", str(caught.exception))
        audio = os.path.join(folder, "audio")
        os.makedirs(os.path.join(audio, "AUDIO_TS"))
        with self.assertRaises(disc_common.DiscError) as caught:
            with disc_save.open_source({"type": "folder", "path": audio}):
                pass
        self.assertIn("DVD-Audio", str(caught.exception))

    def test_volume_that_is_gone(self):
        """A disc that was taken out is named."""
        with self.assertRaises(disc_common.DiscError) as caught:
            with disc_save.open_source({"type": "volume", "name": "NoSuchDisc-meedya-test"}):
                pass
        self.assertEqual(str(caught.exception), "The disc NoSuchDisc-meedya-test is no longer inserted.")

    def test_run_log_lines(self):
        """Menus sentence first, source last, angle and left-out lines in between."""
        version = {"may_choose_scenes": True, "has_angles": True, "angles": 3, "sub_paths": [{"name": "text subtitles"}],
                   "other": [{"group": "menu", "pid": 4608}],
                   "items": [{"seamless": False, "start_seconds": 0}, {"seamless": True, "start_seconds": 2},
                             {"seamless": False, "start_seconds": 6}]}
        lines = disc_save.run_log_lines(version, 2, "bluray", "/x/Film.iso")
        self.assertEqual(lines[0], disc_save.MENUS_TEXT)
        self.assertIn(disc_save.CHOOSE_TEXT, lines)
        self.assertIn("The join at 0:00:06 is not seamless on the disc; it was joined the same way.", lines)
        self.assertNotIn("The join at 0:00:02 is not seamless on the disc; it was joined the same way.", lines)
        self.assertIn("Angle 2 of 3.", lines)
        self.assertTrue(any("text subtitles" in line for line in lines))
        self.assertTrue(any("menu stream" in line for line in lines))
        self.assertEqual(lines[-1], "Source: /x/Film.iso")


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class ListingTests(unittest.TestCase):
    """list_disc on a folder and on an image."""

    @classmethod
    def setUpClass(cls):
        """One Blu-ray folder, one DVD folder and an image of the DVD."""
        cls.base = tempfile.mkdtemp(prefix="discsave-list-")
        cls.bd = bluray_maker.build_bluray(os.path.join(cls.base, "My Film BD"))
        cls.dvd = dvd_maker.build_dvd(os.path.join(cls.base, "My Film DVD"), 1)
        cls.iso = dvd_maker.make_iso(cls.dvd, os.path.join(cls.base, "My Film.iso"))

    @classmethod
    def tearDownClass(cls):
        """Remove everything."""
        shutil.rmtree(cls.base, True)

    def test_bluray_folder_listing(self):
        """Duplicates are folded, names follow the rule and the default folder is the folder beside the disc folder."""
        result = disc_save.list_disc({"type": "folder", "path": self.bd})
        self.assertEqual(result["kind"], "bluray")
        self.assertEqual(result["discName"], "My Film BD")
        self.assertEqual(result["defaultFolder"], self.base)
        # 00000 and 00002 are the same playlist: only two distinct versions, each with three angles.
        names = [o["suggestedName"] for o in result["outputs"]]
        self.assertEqual(len(names), 6)
        self.assertIn("My Film BD (Version 1, angle 1).mkv", names)
        self.assertIn("My Film BD (Version 2, angle 3).mkv", names)
        self.assertEqual({o["versionId"] for o in result["outputs"]}, {"00000", "00001"})

    def test_image_listing_has_no_mount_path_and_is_detached(self):
        """An image listing shows the image path, never /Volumes, and the image is released afterwards."""
        result = disc_save.list_disc({"type": "iso", "path": self.iso})
        text = json.dumps(result)
        self.assertNotIn("/Volumes", text)
        self.assertIn(self.iso, text)
        self.assertEqual(result["defaultFolder"], self.base)
        self.assertEqual(result["kind"], "dvd")
        self.assertNotIn(os.path.realpath(self.iso), _attached())

    def test_listing_writes_nothing(self):
        """The disc folder is byte-identical after listing."""
        before = _tree(self.dvd)
        disc_save.list_disc({"type": "folder", "path": self.dvd})
        self.assertEqual(_tree(self.dvd), before)

    def test_destination_inside_mount_is_refused_before_reading(self):
        """A destination inside the mounted image is refused by open_source before any stream data is read."""
        with mock.patch.object(disc_dvd, "_read_stream_bytes", side_effect=AssertionError("read")) as reads:
            with self.assertRaises(disc_common.DiscError):
                with disc_save.open_source({"type": "iso", "path": self.iso}, os.path.join(self.base, "My Film.iso")):
                    pass
            for sub in ("VIDEO_TS", ""):
                with self.assertRaises(disc_common.DiscError):
                    with disc_save.open_source({"type": "folder", "path": self.dvd}, os.path.join(self.dvd, sub, "o.mkv")):
                        pass
            self.assertEqual(reads.call_count, 0)
        self.assertNotIn(os.path.realpath(self.iso), _attached())

    def test_default_run_log_for_bluray(self):
        """The non-seamless join of playlist 00001 is named at 0:00:06 and 00000 names none."""
        info = disc_bluray.describe_disc(self.bd)
        by_id = {v["id"]: v for v in info["versions"]}
        director = disc_save.run_log_lines(by_id["00001"], 1, "bluray")
        theatrical = disc_save.run_log_lines(by_id["00000"], 1, "bluray")
        self.assertIn("The join at 0:00:06 is not seamless on the disc; it was joined the same way.", director)
        self.assertFalse(any("not seamless" in line for line in theatrical))
