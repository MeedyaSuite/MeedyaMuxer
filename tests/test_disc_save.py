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

    def test_control_words_give_the_stream_numbers(self):
        """Hand-made control words: bit 31 in use; 4:3, wide, letterbox and pan-scan numbers; audio bits 10-8."""
        def word(four, wide, box, pan, used=True):
            return (0x80000000 if used else 0) | (four << 24) | (wide << 16) | (box << 8) | pan
        # 16:9: the wide field is the main number; letterbox and pan-scan add only non-zero numbers; the 4:3 field is ignored.
        self.assertEqual(disc_dvd.subtitle_numbers(word(9, 1, 1, 2)), ([1], [1, 2]))
        # Padding zeros do not make a track claim stream 0 (track sent as stream 2, the other fields padded with 0).
        self.assertEqual(disc_dvd.subtitle_numbers(word(0, 2, 0, 0)), ([2], [2]))
        # Letterbox and pan-scan switched off by the video: their fields are not read.
        self.assertEqual(disc_dvd.subtitle_numbers(word(0, 2, 5, 6), "16:9", False, False), ([2], [2]))
        # 4:3: only the 4:3 field.
        self.assertEqual(disc_dvd.subtitle_numbers(word(3, 7, 7, 7), "4:3"), ([3], [3]))
        # Shape unknown: every non-zero field joins in.
        self.assertEqual(disc_dvd.subtitle_numbers(word(3, 2, 0, 0), None), ([2], [2, 3]))
        self.assertEqual(disc_dvd.subtitle_numbers(word(1, 1, 1, 1, used=False)), ([], []))
        self.assertEqual(disc_dvd.audio_numbers(0x8000 | (3 << 8)), [3])
        self.assertEqual(disc_dvd.audio_numbers(0x0300), [])

    def test_languages_follow_the_chain_controls_not_the_logical_index(self):
        """Logical subtitle 0 (French) is sent as streams 0x20 and 0x21 on a 16:9 disc, logical 1 (German) as 0x22: both
        French streams are French, and 0x22 is German (the old index rule called 0x21 German)."""
        version = {"audio": [{"index": 0, "codec": "DTS", "language": "en", "numbers": [1]},
                             {"index": 1, "codec": "Dolby Digital", "language": "fr", "numbers": [0]}],
                   "subtitles": [{"index": 0, "language": "fr", "numbers": [0, 1], "main_numbers": [0]},
                                 {"index": 1, "language": "de", "numbers": [2], "main_numbers": [2]}]}
        probe = [{"codec_type": "audio", "id": "0x89"}, {"codec_type": "audio", "id": "0x80"},
                 {"codec_type": "subtitle", "id": "0x20"}, {"codec_type": "subtitle", "id": "0x21"},
                 {"codec_type": "subtitle", "id": "0x22"}, {"codec_type": "subtitle", "id": "0x23"}]
        found = disc_save.track_languages(probe, version, "dvd")
        self.assertEqual(found["audio"], ["en", "fr"])
        self.assertEqual(found["subtitle"], ["fr", "fr", "de", None])

    def test_languages_are_not_written_by_order_when_counts_differ(self):
        """write_disc_languages skips a kind whose counts differ and says so."""
        import remux_helper
        streams = [{"codec_type": "audio", "id": "0x1", "index": 0}, {"codec_type": "audio", "id": "0x2", "index": 1}]
        with mock.patch.object(remux_helper, "disc_probe", return_value={"streams": streams}), \
                mock.patch.object(remux_helper, "run") as ran:
            notes = remux_helper.write_disc_languages("/x/out.mkv", ".mkv", {"audio": ["en"], "subtitle": []}, lambda *_: None)
        self.assertEqual(ran.call_count, 0)
        self.assertIn("were not written", notes[0])

    def test_layout_is_the_union_of_the_pieces_tracks(self):
        """A piece with no subtitle gets an empty cell; a piece with an extra track makes the rest empty there; alike pieces do not differ."""
        both = {("video", 0x1E0): 0, ("audio", 0x80): 1, ("subtitle", 0x20): 2}
        plain = {("video", 0x1E0): 0, ("audio", 0x80): 1}
        found = disc_save.layout_from_ids([both, plain, both])
        self.assertTrue(found["differs"])
        self.assertEqual(found["ids"], {"audio": [0x80], "subtitle": [0x20]})
        self.assertEqual(found["rows"], [{"type": "audio", "template": [0, 1], "cells": [1, 1, 1]},
                                         {"type": "subtitle", "template": [0, 2], "cells": [2, None, 2]}])
        self.assertFalse(disc_save.layout_from_ids([both, both])["differs"])
        # Only the second piece has the subtitle: the template comes from it.
        late = disc_save.layout_from_ids([plain, both])
        self.assertEqual(late["rows"][1], {"type": "subtitle", "template": [1, 2], "cells": [None, 2]})

    def test_a_track_the_copies_hold_but_the_saved_file_lacks_is_refused(self):
        """Nothing is ever left out silently."""
        ids = {"audio": [0x80], "subtitle": [0x20]}
        streams = [{"codec_type": "video"}, {"codec_type": "audio"}]
        with self.assertRaises(disc_common.DiscError) as caught:
            disc_save.check_nothing_dropped(ids, streams)
        self.assertIn("subtitle", str(caught.exception))
        disc_save.check_nothing_dropped(ids, streams, expect_subtitles=False)
        disc_save.check_nothing_dropped(ids, streams + [{"codec_type": "subtitle"}])

    def test_stream_ids_are_read_from_pack_headers(self):
        """Video, MPEG sound, Dolby Digital and picture subtitles are told apart; navigation and padding are not streams."""
        def pack(stream, sub=None):
            body = b"\x00\x00\x01" + bytes([stream]) + b"\x00\x10" + b"\x81\x00\x00" + (bytes([sub]) if sub is not None else b"\x00")
            return (b"\x00\x00\x01\xba" + bytes(9) + b"\xf8" + body).ljust(2048, b"\x00")
        self.assertEqual(disc_save.sector_stream_id(pack(0xE0)), 0x1E0)
        self.assertEqual(disc_save.sector_stream_id(pack(0xC1)), 0x1C1)
        self.assertEqual(disc_save.sector_stream_id(pack(0xBD, 0x80)), 0x80)
        self.assertEqual(disc_save.sector_stream_id(pack(0xBD, 0x21)), 0x21)
        self.assertIsNone(disc_save.sector_stream_id(pack(0xBD, 0x00)))
        self.assertIsNone(disc_save.sector_stream_id(pack(0xBF)))
        self.assertIsNone(disc_save.sector_stream_id(pack(0xBE)))
        self.assertEqual([disc_save.stream_kind(i) for i in (0x1E0, 0x80, 0x1C0, 0x20)], ["video", "audio", "audio", "subtitle"])

    def test_listed_but_never_used_tracks_are_named_not_refused(self):
        """A track the disc lists but no piece carries data for is a note, in plain words."""
        version = {"subtitles": [{"index": 0, "language": "fr", "numbers": [0], "in_chain": True},
                                 {"index": 1, "language": "de", "numbers": [1], "in_chain": True}],
                   "audio": [{"index": 0, "language": "en", "numbers": [0], "in_chain": True}]}
        lines = disc_save.listed_but_absent(version, {"audio": [0x80], "subtitle": [0x20]})
        self.assertEqual(len(lines), 1)
        self.assertIn("de", lines[0])

    def test_a_tracks_main_number_wins_over_another_tracks_padded_field(self):
        """Stream 0x21 is number 1. Track A only carries number 1 as a padded extra field; track B's MAIN number is 1: B wins."""
        table = [{"index": 0, "language": "en", "numbers": [1, 2], "main_numbers": [2]},
                 {"index": 1, "language": "fr", "numbers": [1], "main_numbers": [1]}]
        entry, covered = disc_save._dvd_entry(table, "subtitle", 0x21)
        self.assertTrue(covered)
        self.assertEqual(entry["language"], "fr")
        # With nothing claiming it as a main number, a padded field still finds its track.
        entry, _ = disc_save._dvd_entry([table[0]], "subtitle", 0x21)
        self.assertEqual(entry["language"], "en")

    def test_listed_but_absent_looks_at_main_numbers_only(self):
        """A track whose padded extra number carries data is still absent when its own (main) number carries none."""
        version = {"subtitles": [{"index": 0, "language": "fr", "numbers": [0, 3], "main_numbers": [0], "in_chain": True}]}
        lines = disc_save.listed_but_absent(version, {"audio": [], "subtitle": [0x23]})
        self.assertEqual(len(lines), 1)
        self.assertIn("fr", lines[0])
        self.assertEqual(disc_save.listed_but_absent(version, {"audio": [], "subtitle": [0x20]}), [])

    def test_a_track_that_cannot_be_listed_even_alone_stops_the_staging(self):
        """If even a side file of just that stream lists nothing, the piece is refused with plain words."""
        import remux_helper
        folder = _temp(self)
        piece = os.path.join(folder, "p.vob")
        open(piece, "wb").close()
        listing = {"streams": [{"index": 0, "codec_type": "video", "id": "0x1e0"}], "format": {"start_time": "0"}}
        empty = {"streams": [], "format": {}}
        answers = iter([json.dumps(listing), json.dumps(empty)])
        with mock.patch.object(remux_helper, "run", lambda *a: next(answers)), mock.patch.object(remux_helper, "tool", return_value="x"):
            with self.assertRaises(ValueError) as caught:
                remux_helper.stage_disc_piece(piece, {0x1E0: 0, 0x21: 9_000_000}, os.path.join(folder, "p.mkv"))
        self.assertIn("subtitle track", str(caught.exception))
        self.assertEqual(os.listdir(folder), ["p.vob"])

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

    def test_other_spellings_of_the_disc_folder_are_refused(self):
        """A different-capitals spelling, a link in the middle of the path and the macOS /System/Volumes/Data alias all name
        the disc's own folder and are refused by identity, not by text."""
        root = os.path.join(os.path.realpath(_temp(self)), "My Disc")
        os.makedirs(os.path.join(root, "VIDEO_TS"))
        # Different capitals (only where the volume ignores capitals).
        swapped = os.path.join(os.path.dirname(root), "my disc")
        if os.path.isdir(swapped):
            with self.assertRaises(disc_common.DiscError):
                disc_save.refuse_inside_source(os.path.join(swapped, "VIDEO_TS", "out.mkv"), [root])
        else:
            print("NOTE: this volume is case-sensitive, so the capitals spelling was not tried")
        # A link that is a PARENT of the destination's folder.
        outer = _temp(self)
        os.symlink(os.path.dirname(root), os.path.join(outer, "up"))
        with self.assertRaises(disc_common.DiscError):
            disc_save.refuse_inside_source(os.path.join(outer, "up", "My Disc", "out.mkv"), [root])
        # The firmlink spelling of the same place (macOS).
        alias = "/System/Volumes/Data" + root
        if os.path.isdir(alias):
            with self.assertRaises(disc_common.DiscError):
                disc_save.refuse_inside_source(os.path.join(alias, "out.mkv"), [root])
        # A folder beside the disc is still fine.
        os.makedirs(os.path.join(os.path.dirname(root), "Other"))
        disc_save.refuse_inside_source(os.path.join(os.path.dirname(root), "Other", "out.mkv"), [root])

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

    def test_image_on_an_external_drive_keeps_its_own_path(self):
        """An image under /Volumes/External keeps that path in the listing while the real mount path is still removed."""
        import contextlib
        shown = "/Volumes/External/Films/My Film.iso"

        @contextlib.contextmanager
        def fake_source(spec, destination=None):
            yield {"root": "/Volumes/DISCMOUNT", "display": shown, "mount": "/Volumes/DISCMOUNT", "type": "iso"}
        description = {"versions": [], "note": "read /Volumes/DISCMOUNT/VIDEO_TS/VTS_01_0.IFO", "other": "kept /Volumes/Else/x"}
        with mock.patch.object(disc_save, "open_source", fake_source), mock.patch.object(disc_save, "describe", return_value=("dvd", description)):
            result = disc_save.list_disc({"type": "iso", "path": shown})
        text = json.dumps(result)
        self.assertNotIn("DISCMOUNT", text)
        self.assertEqual(result["defaultFolder"], "/Volumes/External/Films")
        self.assertIn(shown + "/VIDEO_TS/VTS_01_0.IFO", result["description"]["note"])
        self.assertEqual(result["description"]["other"], "kept /Volumes/Else/x")
        self.assertEqual(result["source"]["path"], shown)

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


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class DvdPictureShapeLanguageTests(unittest.TestCase):
    """The picture shape of the title set decides which subtitle field names a track, all the way to the language."""

    @classmethod
    def setUpClass(cls):
        """One rich DVD disc."""
        cls.base = tempfile.mkdtemp(prefix="discsave-shape-")
        cls.folder = dvd_maker.build_dvd(os.path.join(cls.base, "dvd"), 1, rich=True)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def languages_for(self, shape):
        """Parse the disc, give the chain two subtitle tracks with crossed 4:3 and wide fields and the title set the given shape,
        build the title's description and map streams 0x21 and 0x23 to languages."""
        disc = disc_dvd.DvdDisc(self.folder)
        vts = disc.vts[1]
        vts["video"]["aspect"], vts["video"]["aspect_code"] = shape, 3 if shape == "16:9" else 0
        vts["subtitles"] = [{"index": 0, "codec": "picture subtitles", "language": "fr"},
                            {"index": 1, "codec": "picture subtitles", "language": "de"}]
        chain = vts["chains"][1]
        # Track 0: 4:3 field 3, wide field 1. Track 1: 4:3 field 1, wide field 3.
        chain["subtitle_control"][0] = 0x80000000 | (3 << 24) | (1 << 16)
        chain["subtitle_control"][1] = 0x80000000 | (1 << 24) | (3 << 16)
        version = disc._build_version(next(t for t in disc.vmg["titles"] if t["number"] == 1))
        probe = [{"codec_type": "subtitle", "id": "0x21"}, {"codec_type": "subtitle", "id": "0x23"}]
        return disc_save.track_languages(probe, version, "dvd")["subtitle"]

    def test_four_three_and_sixteen_nine_titles_read_different_fields(self):
        """Stream 0x21 is French on a 16:9 title (wide field) and German on a 4:3 title (4:3 field)."""
        self.assertEqual(self.languages_for("16:9"), ["fr", "de"])
        self.assertEqual(self.languages_for("4:3"), ["de", "fr"])


# A Blu-ray disc with the three play items that use only part of a clip, as playlist 00005 (see bluray_maker).
PARTIAL = {5: [([2], 1, (1.0, 2.0)), ([2], 1, (0.5, 2.0)), ([3], 1, (0.0, 1.0))]}


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class BlurayCopyTests(unittest.TestCase):
    """The Blu-ray plan and copy."""

    @classmethod
    def setUpClass(cls):
        """One disc with whole-clip and part-clip play items."""
        cls.base = tempfile.mkdtemp(prefix="discsave-bd-")
        cls.disc = bluray_maker.build_bluray(os.path.join(cls.base, "bd"), 2, PARTIAL)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def clip(self, number):
        """The bytes of one clip file."""
        with open(os.path.join(self.disc, "BDMV", "STREAM", "%05d.m2ts" % number), "rb") as handle:
            return handle.read()

    def test_whole_clips_follow_the_angle(self):
        """Angle 1, 2 and 3 take clips 2, 3 and 4 in the angle item; the other items are the same for every angle."""
        for angle, clip in ((1, "00002"), (2, "00003"), (3, "00004")):
            pieces = disc_save.bluray_pieces(self.disc, "00000", angle)
            self.assertEqual([p["clip"] for p in pieces], ["00001", clip, "00005", "00006"])
            self.assertTrue(all(p["whole"] and not p["trim"] and not p["prefix"] for p in pieces))

    def test_copy_is_byte_exact_and_creates_no_name_from_the_disc(self):
        """A whole clip is copied unchanged."""
        folder = _temp(self)
        plan = disc_save.plan_version("bluray", self.disc, {"id": "00000", "chapters": []}, 2)
        files = disc_save.copy_plan(plan, "bluray", None, folder)
        self.assertEqual([os.path.basename(f) for f in files], ["disc-piece-%03d.m2ts" % n for n in range(1, 5)])
        for number, path in zip((1, 3, 5, 6), files):
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), self.clip(number))
        self.assertEqual(plan["bytes"], sum(len(self.clip(n)) for n in (1, 3, 5, 6)))

    def test_angle_that_does_not_exist_is_refused(self):
        """Angle 4 of a three-angle version is refused in plain words."""
        with self.assertRaises(disc_common.DiscError) as caught:
            disc_save.bluray_pieces(self.disc, "00000", 4)
        self.assertIn("3 angles", str(caught.exception))

    def test_part_of_a_clip_starts_on_a_cut_point_without_a_trim(self):
        """An in-time on a cut point (1 s) copies from that packet, adds the stream table in front and trims nothing."""
        piece = disc_save.bluray_pieces(self.disc, "00005", 1)[0]
        self.assertFalse(piece["whole"])
        self.assertEqual(piece["trim"], {})
        self.assertEqual(piece["start_byte"], 150 * 192)
        self.assertEqual(len(piece["prefix"]), 2 * 192)
        folder = _temp(self)
        target = os.path.join(folder, "p.m2ts")
        written = disc_save.copy_bluray_piece(piece, target)
        with open(target, "rb") as handle:
            data = handle.read()
        self.assertEqual(written, len(data))
        self.assertEqual(data, piece["prefix"] + self.clip(2)[150 * 192:])

    def test_part_of_a_clip_between_cut_points_keeps_a_start_trim(self):
        """An in-time of 0.5 s starts at the cut point before it and leaves 0.5 s to trim."""
        piece = disc_save.bluray_pieces(self.disc, "00005", 1)[1]
        self.assertEqual(piece["trim"], {"start": "0.500000"})
        self.assertEqual(piece["start_byte"], 0)
        self.assertEqual(piece["prefix"], b"")

    def test_part_of_a_clip_ending_on_a_cut_point_goes_on_to_the_next_one(self):
        """An out-time of 1 s sits on the cut point at 1 s, so the copy goes on past it (to the next cut point, here the end of
        the clip) and the end is trimmed exactly at 1 s."""
        piece = disc_save.bluray_pieces(self.disc, "00005", 1)[2]
        self.assertEqual(piece["end_byte"], os.path.getsize(piece["path"]) // 192 * 192)
        self.assertEqual(piece["trim"], {"end": "1.000000"})

    def test_a_marked_first_byte_of_the_unit_a_piece_starts_in_is_found(self):
        """A piece that starts 3 packets into a 6144-byte unit still checks that unit's own first byte."""
        folder = _temp(self)
        source = os.path.join(folder, "clip.m2ts")
        data = bytearray(bytes([0x47]) * (192 * 64))
        data[0] = 0x40  # the copy-permission bits of the first unit's first byte
        with open(source, "wb") as handle:
            handle.write(data)
        piece = {"path": source, "prefix": b"", "start_byte": 192 * 3, "end_byte": 192 * 10}
        with self.assertRaises(disc_common.DiscProtected):
            disc_save.copy_bluray_piece(piece, os.path.join(folder, "out.m2ts"))

    def test_odd_stream_table_data_gives_no_packets_not_a_crash(self):
        """Damaged data in the first packets (a table that runs off the end) gives an empty list, not an IndexError."""
        packet = bytearray(192)
        packet[4] = 0x47
        packet[5], packet[6] = 0x40, 0x00
        packet[7] = 0x30  # adaptation field and payload
        packet[8] = 0xFF  # an adaptation field length that runs far past the packet
        self.assertEqual(disc_save._psi_packets(bytes(packet) * 3), [])

    def test_copy_mark_is_refused_and_named(self):
        """A copy-permission mark in a unit stops the copy with the protected wording."""
        copy = protected_looking.copy_disc(self.disc, os.path.join(_temp(self), "marked"))
        protected_looking.mark_bluray_copy_bits(copy)
        piece = disc_save.bluray_pieces(copy, "00000", 1)[0]
        with self.assertRaises(disc_common.DiscProtected) as caught:
            disc_save.copy_bluray_piece(piece, os.path.join(_temp(self), "x.m2ts"))
        self.assertEqual(str(caught.exception), disc_common.PROTECTED_TEXT)

    def test_source_is_unchanged_by_planning_and_copying(self):
        """Nothing in the disc folder changes."""
        before = _tree(self.disc)
        plan = disc_save.plan_version("bluray", self.disc, {"id": "00005", "chapters": []}, 1)
        disc_save.copy_plan(plan, "bluray", None, _temp(self))
        self.assertEqual(_tree(self.disc), before)


@unittest.skipUnless(HAVE_FFMPEG, "FFmpeg not found")
class DvdCopyTests(unittest.TestCase):
    """The DVD plan and copy."""

    @classmethod
    def setUpClass(cls):
        """One DVD disc."""
        cls.base = tempfile.mkdtemp(prefix="discsave-dvd-")
        cls.folder = dvd_maker.build_dvd(os.path.join(cls.base, "dvd"), 1)

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.base, True)

    def test_pieces_split_where_the_clock_restarts(self):
        """The fixture's scenes each restart the clock without the break flag, so every scene is its own piece."""
        disc = disc_dvd.DvdDisc(self.folder)
        for title in (1, 2, 4):
            pieces = disc_save.dvd_pieces(disc, title, 1)
            self.assertEqual(len(pieces), 4, title)
            self.assertTrue(all(len(p["segments"]) == 1 for p in pieces))

    def test_one_piece_when_the_clock_continues(self):
        """Two scenes whose clocks continue stay in one piece (checked with a stand-in disc)."""
        class Fake:
            """A disc whose scenes are 4 sectors each and whose clock only goes up."""
            def angle_runs(self, title, angle):
                return [{"vts": 1, "runs": [(0, 3)], "time_stamp_break": False, "seconds": 1.0},
                        {"vts": 1, "runs": [(4, 7)], "time_stamp_break": False, "seconds": 1.0},
                        {"vts": 1, "runs": [(8, 11)], "time_stamp_break": True, "seconds": 1.0}]

            def read_runs(self, vts, runs):
                for start, end in runs:
                    for sector in range(start, end + 1):
                        yield (b"\x00\x00\x01\xba" + dvd_maker._scr_bytes(sector * 90000) + b"\x01\x89\xc3\xf8" + bytes(2034))
        pieces = disc_save.dvd_pieces(Fake(), 1, 1)
        self.assertEqual([len(p["segments"]) for p in pieces], [2, 1])

    def test_pieces_equal_read_runs_exactly(self):
        """Every sector of a piece is the sector the reader hands out."""
        disc = disc_dvd.DvdDisc(self.folder)
        folder = _temp(self)
        plan = disc_save.plan_version("dvd", self.folder, {"title": 1, "chapters": []}, 2, disc)
        files = disc_save.copy_plan(plan, "dvd", disc, folder)
        self.assertEqual([os.path.basename(f) for f in files], ["disc-piece-%03d.vob" % n for n in range(1, 5)])
        for piece, path in zip(plan["pieces"], files):
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"".join(disc.read_runs(piece["vts"], piece["runs"])))
        self.assertEqual(plan["bytes"], sum(os.path.getsize(f) for f in files))

    def test_angles_give_different_data(self):
        """Angle 1 and angle 2 differ in the angle scene and agree elsewhere."""
        disc = disc_dvd.DvdDisc(self.folder)
        one = disc_save.dvd_pieces(disc, 1, 1)
        two = disc_save.dvd_pieces(disc, 1, 2)
        self.assertEqual(one[0]["runs"], two[0]["runs"])
        self.assertNotEqual(one[1]["runs"], two[1]["runs"])
        self.assertEqual(one[2]["runs"], two[2]["runs"])

    def test_chapter_starts_follow_the_path(self):
        """Title 1 has chapters at 0, 1, 2 and 3 s on every angle; the chained title 4 has three."""
        info = disc_dvd.describe_disc(self.folder)
        by_id = {v["id"]: v for v in info["versions"]}
        disc = disc_dvd.DvdDisc(self.folder)
        for angle in (1, 2, 3):
            segments = disc.angle_runs(1, angle)
            self.assertEqual(disc_save.dvd_chapter_starts(by_id["title01"], segments), [0.0, 1.0, 2.0, 3.0])
        self.assertEqual(disc_save.dvd_chapter_starts(by_id["title04"], disc.angle_runs(4, 1)), [0.0, 1.0, 2.0])

    def test_scrambled_pack_stops_the_copy(self):
        """A pack with the scrambled mark in a piece raises the protected wording (stand-in disc, so the reader's own check is skipped)."""
        sector = bytearray(2048)
        sector[0:4] = b"\x00\x00\x01\xba"
        sector[14:18] = b"\x00\x00\x01\xe0"
        sector[0x14] = 0x10

        class Fake:
            """Hands out one marked sector."""
            def read_runs(self, vts, runs):
                yield bytes(sector)
        with self.assertRaises(disc_common.DiscProtected):
            disc_save.copy_dvd_piece(Fake(), {"vts": 1, "runs": [(0, 0)]}, os.path.join(_temp(self), "p.vob"))

    def test_marked_disc_is_refused_before_any_piece(self):
        """The reader's own check refuses a scrambled-looking copy."""
        copy = protected_looking.copy_disc(self.folder, os.path.join(_temp(self), "marked"))
        protected_looking.mark_dvd_scrambled(copy)
        with self.assertRaises(disc_common.DiscProtected):
            disc_save.dvd_pieces(disc_dvd.DvdDisc(copy), 1, 1)
