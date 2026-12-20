# Tests for the Blu-ray disc reader (src/engine/disc_bluray.py) against the stage 1 synthetic test disc.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_disc_bluray

The disc is made at test time by tests/disc_fixtures (needs FFmpeg; skipped without it). The libbluray cross-check runs only
on our own generated disc and is skipped when bd_list_titles is not installed (decision D-479)."""
# os and shutil handle throw-away folders; re reads bd_list_titles output; struct builds damaged and extra files.
import os
import plistlib
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

import disc_bluray
import disc_common
from disc_fixtures import bluray_maker, clips, protected_looking

# Where Homebrew installs libbluray's lister on this Mac.
BD_LIST_TITLES = "/opt/homebrew/bin/bd_list_titles"


# Build a fresh disc in a temporary folder removed when the test ends.
# Input: the test case. Output: the folder. Side effects: writes the disc.
def _fresh(case):
    """A new synthetic Blu-ray folder."""
    folder = tempfile.mkdtemp(prefix="discbd-test-")
    case.addCleanup(shutil.rmtree, folder, True)
    bluray_maker.build_bluray(folder)
    return folder


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ListingTests(unittest.TestCase):
    """What the reader says about the plain synthetic disc."""

    @classmethod
    def setUpClass(cls):
        """Build the disc once and describe it."""
        cls.folder = tempfile.mkdtemp(prefix="discbd-listing-")
        bluray_maker.build_bluray(cls.folder)
        cls.info = disc_bluray.describe_disc(cls.folder)
        cls.by_id = {v["id"]: v for v in cls.info["versions"]}

    @classmethod
    def tearDownClass(cls):
        """Remove the disc."""
        shutil.rmtree(cls.folder, True)

    def test_plain_disc_is_readable_and_supported(self):
        """No protection, supported, no errors."""
        self.assertFalse(self.info["protection"]["protected"])
        self.assertTrue(self.info["readable"] and self.info["supported"])
        self.assertEqual(self.info["errors"], [])

    def test_three_playlists_each_eight_seconds_with_four_chapters(self):
        """Three playlists; 4 items, 4 chapters, 8 seconds, 3 angles."""
        self.assertEqual(sorted(self.by_id), ["00000", "00001", "00002"])
        for version in self.by_id.values():
            self.assertAlmostEqual(version["duration_seconds"], 8.0)
            self.assertEqual(len(version["chapters"]), 4)
            self.assertEqual([c["start_seconds"] for c in version["chapters"]], [0.0, 2.0, 4.0, 6.0])
            self.assertEqual(len(version["items"]), 4)
            self.assertEqual(version["angles"], 3)
            self.assertTrue(version["has_angles"])

    def test_angle_item_and_seamless_flags(self):
        """Item 2 has clips 2, 3, 4 with a seamless angle change; joins: cut, seamless, seamless, then cut or seamless."""
        theatrical = self.by_id["00000"]["items"]
        self.assertEqual(theatrical[1]["clips"], ["00002", "00003", "00004"])
        self.assertTrue(theatrical[1]["seamless_angle_change"])
        self.assertFalse(theatrical[1]["different_audios"])
        self.assertEqual([i["connection"] for i in theatrical], [1, 5, 5, 5])
        self.assertEqual([i["seamless"] for i in theatrical], [False, True, True, True])
        directors = self.by_id["00001"]["items"]
        self.assertEqual([i["seamless"] for i in directors], [False, True, True, False])
        self.assertEqual(self.by_id["00000"]["seamless_joins"], 3)
        self.assertEqual(self.by_id["00001"]["seamless_joins"], 2)

    def test_streams(self):
        """One H.264 video and one English Dolby Digital sound, no subtitles."""
        version = self.by_id["00000"]
        self.assertEqual([v["codec"] for v in version["video"]], ["H.264"])
        self.assertEqual([(a["codec"], a["language"]) for a in version["audio"]], [("Dolby Digital", "eng")])
        self.assertEqual(version["subtitles"], [])

    def test_duplicate_detection(self):
        """Playlist 2 is an exact copy of playlist 0; the director's cut is not a duplicate."""
        self.assertEqual(self.by_id["00002"]["duplicate_of"], "00000")
        self.assertIsNone(self.by_id["00000"]["duplicate_of"])
        self.assertIsNone(self.by_id["00001"]["duplicate_of"])

    def test_shared_clips_between_versions(self):
        """The two real versions share the intro, the three angles and the outro, but not their last scene."""
        shares = {s["with"]: s for s in self.by_id["00000"]["shares"]}
        self.assertEqual(list(shares), ["00001"])
        self.assertEqual(shares["00001"]["shared_clips"], ["00001", "00002", "00003", "00004", "00005"])
        self.assertEqual(shares["00001"]["same_items"], [(0, 0), (1, 1), (2, 2)])

    def test_longest_first(self):
        """Versions are sorted by length then name."""
        self.assertEqual([v["id"] for v in self.info["versions"]], ["00000", "00001", "00002"])

    def test_stub_index_means_unknown_scene_choice(self):
        """The stub index and movie object files are tolerated: scene choice is unknown, not an error."""
        self.assertIsNone(self.info["programs"]["uses_programs"])
        self.assertFalse(self.info["programs"]["index_complete"])
        self.assertTrue(self.info["notes"])
        self.assertFalse(any(v["may_choose_scenes"] for v in self.info["versions"]))

    def test_root_or_bdmv_folder_both_work(self):
        """Pointing at BDMV itself gives the same listing."""
        again = disc_bluray.describe_disc(os.path.join(self.folder, "BDMV"))
        self.assertEqual([v["id"] for v in again["versions"]], [v["id"] for v in self.info["versions"]])

    def test_nothing_is_written_to_the_disc(self):
        """Describing the disc leaves every file and folder as it was."""
        def snapshot():
            """Names, sizes and modification times of everything."""
            out = []
            for root, dirs, files in os.walk(self.folder):
                for name in sorted(dirs + files):
                    stat = os.stat(os.path.join(root, name))
                    out.append((os.path.join(root, name), stat.st_size, stat.st_mtime_ns))
            return out
        before = snapshot()
        disc_bluray.describe_disc(self.folder)
        self.assertEqual(before, snapshot())


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ProtectionTests(unittest.TestCase):
    """Protected-looking copies are refused with the right reason."""

    def _read_counter(self):
        """Patch the stream reader with one that counts calls and still reads."""
        original = disc_bluray._read_stream_bytes
        calls = []

        def counting(path, offset, length):
            """Count, then read."""
            calls.append(path)
            return original(path, offset, length)
        patcher = mock.patch.object(disc_bluray, "_read_stream_bytes", counting)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_plain_disc_samples_streams_and_passes(self):
        """The plain disc reads sample bytes (so the counter works) and is not refused."""
        calls = self._read_counter()
        verdict = disc_bluray.check_protection(_fresh(self))
        self.assertFalse(verdict["protected"])
        self.assertTrue(calls)

    def test_aacs_marker_refused_without_reading_streams(self):
        """An AACS marker refuses the disc before any stream data is read, and the listing has no playlists."""
        folder = _fresh(self)
        protected_looking.add_aacs_marker(folder)
        calls = self._read_counter()
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(calls, [])
        self.assertTrue(info["protection"]["protected"])
        self.assertEqual(info["protection"]["reasons"], ["aacs"])
        self.assertFalse(info["protection"]["stream_data_read"])
        self.assertEqual(info["versions"], [])
        self.assertIn("copy-protected", info["errors"][0])

    def test_bdplus_marker_refused_without_reading_streams(self):
        """A BD+ marker refuses the disc before any stream data is read."""
        folder = _fresh(self)
        protected_looking.add_bdplus_marker(folder)
        calls = self._read_counter()
        verdict = disc_bluray.check_protection(folder)
        self.assertEqual(calls, [])
        self.assertEqual(verdict["reasons"], ["bdplus"])

    def test_both_markers_report_both_reasons(self):
        """AACS and BD+ together give both reasons."""
        folder = _fresh(self)
        protected_looking.add_aacs_marker(folder)
        protected_looking.add_bdplus_marker(folder)
        self.assertEqual(disc_bluray.check_protection(folder)["reasons"], ["aacs", "bdplus"])

    def test_copy_permission_bits_refused(self):
        """Set copy-permission bits alone refuse the disc (found by sampling the streams)."""
        folder = _fresh(self)
        protected_looking.mark_bluray_copy_bits(folder)
        verdict = disc_bluray.check_protection(folder)
        self.assertTrue(verdict["protected"])
        self.assertEqual(verdict["reasons"], ["copy_bits"])
        self.assertTrue(verdict["stream_data_read"])
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(info["versions"], [])

    def test_stream_read_error_uses_the_copy_protection_wording(self):
        """A read error while sampling gives 'could not be read; this often means copy protection'."""
        folder = _fresh(self)
        with mock.patch.object(disc_bluray, "_read_stream_bytes", side_effect=OSError("input/output error")):
            verdict = disc_bluray.check_protection(folder)
        self.assertTrue(verdict["protected"])
        self.assertEqual(verdict["reasons"], ["read_error"])
        self.assertIn("could not be read; this often means copy protection", verdict["message"])

    def test_not_a_blu_ray_folder(self):
        """A folder with no BDMV gives a plain error, not a crash."""
        empty = tempfile.mkdtemp(prefix="discbd-empty-")
        self.addCleanup(shutil.rmtree, empty, True)
        with self.assertRaises(disc_bluray.DiscFormatError):
            disc_bluray.describe_disc(empty)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class DamagedAndMissingTests(unittest.TestCase):
    """Damaged, truncated and missing files give clear messages and never a crash."""

    def test_truncated_playlist_is_reported_and_skipped(self):
        """A playlist cut short is named in errors; the other playlists are still listed."""
        folder = _fresh(self)
        path = os.path.join(folder, "BDMV", "PLAYLIST", "00001.mpls")
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data[:len(data) // 2])
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(sorted(v["id"] for v in info["versions"]), ["00000", "00002"])
        self.assertTrue(any("00001.mpls" in e and "damaged" in e for e in info["errors"]))

    def test_every_truncation_length_is_a_clear_error(self):
        """parse_mpls on every prefix of a real playlist raises only DiscFormatError (never another error)."""
        data = bluray_maker.build_mpls(bluray_maker.THEATRICAL, 2)
        self.assertEqual(len(disc_bluray.parse_mpls(data)["items"]), 4)
        for size in range(0, len(data)):
            try:
                disc_bluray.parse_mpls(data[:size])
            except disc_bluray.DiscFormatError:
                pass

    def test_garbage_playlist_and_clip_files(self):
        """Wrong signatures are refused with a plain message."""
        with self.assertRaises(disc_bluray.DiscFormatError):
            disc_bluray.parse_mpls(b"NOPE" * 20)
        with self.assertRaises(disc_bluray.DiscFormatError):
            disc_bluray.parse_clpi(b"NOPE" * 20)

    def test_every_truncation_of_a_clip_file_is_clean(self):
        """parse_clpi on every prefix of a clip file raises only DiscFormatError."""
        data = bluray_maker.build_clpi(bytes(192 * 10), 2)
        self.assertEqual(disc_bluray.parse_clpi(data)["packets"], 10)
        for size in range(0, len(data)):
            try:
                disc_bluray.parse_clpi(data[:size])
            except disc_bluray.DiscFormatError:
                pass

    def test_missing_clip_information_is_noted_not_fatal(self):
        """A missing .clpi is named in the notes and flagged on the item; the playlist is still listed."""
        folder = _fresh(self)
        os.remove(os.path.join(folder, "BDMV", "CLIPINF", "00003.clpi"))
        info = disc_bluray.describe_disc(folder)
        version = {v["id"]: v for v in info["versions"]}["00000"]
        self.assertEqual(version["missing_clips"], ["00003"])
        self.assertTrue(version["items"][1]["clip_missing"])
        self.assertTrue(any("00003" in n for n in info["notes"]))

    def test_no_playlists(self):
        """A BDMV with an empty PLAYLIST folder gives a plain error."""
        folder = _fresh(self)
        shutil.rmtree(os.path.join(folder, "BDMV", "PLAYLIST"))
        os.makedirs(os.path.join(folder, "BDMV", "PLAYLIST"))
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(info["versions"], [])
        self.assertTrue(info["errors"])

    def test_clip_information_values(self):
        """Packets, length and streams of a real clip file; the entry point map (stage 4) lists the clip's two pictures that start a decoding point, at 0 s and about 1 s."""
        stream = clips.bluray_clip("red", 2, 520)
        info = disc_bluray.parse_clpi(bluray_maker.build_clpi(stream, 2))
        self.assertEqual(info["packets"], len(stream) // 192)
        self.assertEqual(info["duration_ticks"], 2 * 45000)
        self.assertEqual([s["codec"] for s in info["streams"]], ["H.264", "Dolby Digital"])
        self.assertEqual(info["streams"][1]["language"], "eng")
        self.assertEqual(info["entry_point_count"], 2)
        # The first cut point sits after the stream tables (a few packets in); the second is one second in (45,000 ticks, in
        # steps of 256, so 45,056).
        self.assertEqual(info["entry_points"][0][0], 0)
        self.assertEqual(info["entry_points"][1][0], 45056)


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ExtraPlaylistShapeTests(unittest.TestCase):
    """Other playlist shapes: no angles, joins 6, sub-paths, still marks, index and movie programs."""

    def test_plain_playlist_has_no_angles(self):
        """A playlist with no multi-angle item reports one angle and has_angles False."""
        folder = _fresh(self)
        path = os.path.join(folder, "BDMV", "PLAYLIST", "00003.mpls")
        with open(path, "wb") as handle:
            handle.write(bluray_maker.build_mpls([([1], 1), ([5], 6)], 2))
        info = disc_bluray.describe_disc(folder)
        version = {v["id"]: v for v in info["versions"]}["00003"]
        self.assertFalse(version["has_angles"])
        self.assertEqual(version["angles"], 1)
        self.assertEqual([i["seamless"] for i in version["items"]], [False, True])
        self.assertAlmostEqual(version["duration_seconds"], 4.0)

    def test_sub_paths_are_named_by_kind(self):
        """A playlist with picture-in-picture, text subtitle, slideshow and 3D sub-paths names each, and 3D is not supported."""
        folder = _fresh(self)
        data = bytearray(bluray_maker.build_mpls([([1], 1)], 2))
        list_start, mark_start = struct.unpack_from(">II", data, 8)
        subs = b""
        for kind in (2, 4, 6, 7, 8):
            item = b"00001M2TS" + bytes(23)
            body = bytes([0, kind]) + b"\x00\x00" + bytes([0, 1]) + struct.pack(">H", len(item)) + item
            subs += struct.pack(">I", len(body)) + body
        play_list = bytes(data[list_start:mark_start])
        patched = bytearray(play_list)
        struct.pack_into(">H", patched, 8, 5)
        struct.pack_into(">I", patched, 0, len(play_list) - 4 + len(subs))
        marks = bytes(data[mark_start:])
        new_mark_start = list_start + len(patched) + len(subs)
        out = bytearray(data[:list_start]) + patched + subs + marks
        struct.pack_into(">I", out, 12, new_mark_start)
        with open(os.path.join(folder, "BDMV", "PLAYLIST", "00003.mpls"), "wb") as handle:
            handle.write(bytes(out))
        info = disc_bluray.describe_disc(folder)
        version = {v["id"]: v for v in info["versions"]}["00003"]
        names = [s["name"] for s in version["sub_paths"]]
        self.assertEqual(names, ["browsable slideshow audio", "text subtitles", "picture-in-picture (asynchronous)",
                                 "picture-in-picture (synchronous)", "3D video (second eye, SSIF)"])
        self.assertFalse(info["supported"])
        self.assertTrue(any("3D" in r for r in info["unsupported"]))
        self.assertEqual(len(version["chapters"]), 1)

    def test_ssif_folder_is_named_as_3d(self):
        """A STREAM/SSIF folder with files marks the disc as 3D, not supported."""
        folder = _fresh(self)
        os.makedirs(os.path.join(folder, "BDMV", "STREAM", "SSIF"))
        with open(os.path.join(folder, "BDMV", "STREAM", "SSIF", "00001.ssif"), "wb") as handle:
            handle.write(bytes(192))
        info = disc_bluray.describe_disc(folder)
        self.assertFalse(info["supported"])
        self.assertTrue(any("3D" in r for r in info["unsupported"]))

    def test_java_programs_mark_every_version(self):
        """A complete index with a Java (BD-J) title marks every playlist as one that may choose scenes."""
        folder = _fresh(self)
        entry = struct.pack(">I", 2 << 30) + bytes(8)
        body = entry * 2 + struct.pack(">H", 1) + entry
        with open(os.path.join(folder, "BDMV", "index.bdmv"), "wb") as handle:
            handle.write(b"INDX0200" + struct.pack(">II", 40, 0) + bytes(24) + struct.pack(">I", len(body)) + body)
        info = disc_bluray.describe_disc(folder)
        self.assertTrue(info["programs"]["index_complete"])
        self.assertEqual(info["programs"]["bdj_titles"], 3)
        self.assertTrue(all(v["may_choose_scenes"] for v in info["versions"]))

    def test_movie_object_commands_mark_versions_when_there_are_several_paths(self):
        """Movie object commands plus two distinct playlists: may choose scenes. Index with only movie titles stays HDMV."""
        folder = _fresh(self)
        objects = struct.pack(">HH", 0, 2) + bytes(24)
        body = bytes(4) + struct.pack(">H", 1) + objects
        with open(os.path.join(folder, "BDMV", "MovieObject.bdmv"), "wb") as handle:
            handle.write(b"MOBJ0200" + struct.pack(">I", 0) + bytes(28) + struct.pack(">I", len(body)) + body)
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(info["programs"]["movie_objects"], 2)
        self.assertTrue(all(v["may_choose_scenes"] for v in info["versions"]))

    def test_uhd_is_named_not_supported(self):
        """A version 0300 playlist is called a UHD disc and is not supported."""
        folder = _fresh(self)
        path = os.path.join(folder, "BDMV", "PLAYLIST", "00000.mpls")
        with open(path, "rb") as handle:
            data = bytearray(handle.read())
        data[4:8] = b"0300"
        with open(path, "wb") as handle:
            handle.write(bytes(data))
        info = disc_bluray.describe_disc(folder)
        self.assertFalse(info["supported"])
        self.assertTrue(any("UHD" in r for r in info["unsupported"]))


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
@unittest.skipUnless(os.path.exists(BD_LIST_TITLES), "libbluray's bd_list_titles is not installed: cross-check skipped")
class LibblurayListingCrossCheck(unittest.TestCase):
    """Our listing agrees with libbluray's bd_list_titles on our own generated disc (D-479, test only)."""

    def test_same_titles_chapters_angles_and_items(self):
        """For each playlist libbluray lists, duration, chapters, angles and clip count equal ours."""
        folder = tempfile.mkdtemp(prefix="discbd-xcheck-")
        self.addCleanup(shutil.rmtree, folder, True)
        bluray_maker.build_bluray(folder)
        ours = {v["playlist"]: v for v in disc_bluray.describe_disc(folder)["versions"]}
        done = subprocess.run([BD_LIST_TITLES, "-a", folder], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        rows = re.findall(r"duration: (\d+):(\d+):(\d+) chapters:\s+(\d+) angles:\s+(\d+) clips:\s+(\d+) \(playlist: (\S+)\)",
                          done.stdout)
        self.assertTrue(rows, done.stdout + done.stderr)
        for hours, minutes, seconds, chapters, angles, items, name in rows:
            mine = ours[name]
            self.assertEqual(int(hours) * 3600 + int(minutes) * 60 + int(seconds), round(mine["duration_seconds"]))
            self.assertEqual((int(chapters), int(angles), int(items)), (len(mine["chapters"]), mine["angles"], len(mine["items"])))


@unittest.skipUnless(os.access("/usr/bin/hdiutil", os.X_OK), "hdiutil not available")
@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class MountedImageTests(unittest.TestCase):
    """The image helper mounts read-only and always detaches."""

    def test_mount_list_and_detach(self):
        """Make an ISO of the test disc, list it through mounted_image and check it is detached afterwards."""
        folder = _fresh(self)
        work = tempfile.mkdtemp(prefix="discbd-iso-")
        self.addCleanup(shutil.rmtree, work, True)
        iso = os.path.join(work, "disc.iso")
        made = subprocess.run(["/usr/bin/hdiutil", "makehybrid", "-udf", "-o", iso, folder], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        if made.returncode != 0 or not os.path.exists(iso):
            self.skipTest("could not build an ISO here: " + made.stderr.strip())
        mount = None
        try:
            with disc_bluray.mounted_image(iso) as mount:
                info = disc_bluray.describe_disc(mount)
                self.assertEqual(len(info["versions"]), 3)
        except disc_bluray.DiscFormatError as problem:
            self.skipTest("could not mount the ISO here: %s" % problem)
        self.assertFalse(os.path.exists(os.path.join(mount, "BDMV")))


# Put extra sub-path blocks (each given as its raw bytes after the 4-byte length) into a playlist file.
# Input: playlist bytes and a list of block bodies. Output: new playlist bytes. No side effects.
def _with_sub_paths(data, bodies):
    """The playlist with `bodies` appended as sub-paths and the counts and addresses fixed."""
    list_start, mark_start = struct.unpack_from(">II", data, 8)
    subs = b"".join(struct.pack(">I", len(b)) + b for b in bodies)
    play_list = bytearray(data[list_start:mark_start])
    struct.pack_into(">H", play_list, 8, len(bodies))
    struct.pack_into(">I", play_list, 0, len(play_list) - 4 + len(subs))
    out = bytearray(data[:list_start]) + play_list + subs + data[mark_start:]
    struct.pack_into(">I", out, 12, list_start + len(play_list) + len(subs))
    return bytes(out)


# A fake hdiutil: records every call and answers from a script.
# Input: a function (arguments -> (code, output bytes, error text)). Output: (the patcher, the list of recorded argument lists).
def _fake_hdiutil(answer):
    """Patch disc_bluray._hdiutil."""
    calls = []

    def fake(arguments, timeout=120):
        """Record and answer."""
        calls.append(list(arguments))
        return answer(arguments)
    return mock.patch.object(disc_bluray, "_hdiutil", fake), calls


# The plist hdiutil prints on a good attach.
def _attach_plist(mount=True):
    """A device with, optionally, a volume mounted at /Volumes/FAKE."""
    entities = [{"dev-entry": "/dev/disk9"}, {"dev-entry": "/dev/disk9s1"}]
    if mount:
        entities[1]["mount-point"] = "/Volumes/FAKE"
    return plistlib.dumps({"system-entities": entities})


@unittest.skipUnless(clips.ffmpeg_available(), "FFmpeg not found")
class ReviewFixTests(unittest.TestCase):
    """Fixes from the Opus review of stages 2 and 3."""

    def test_damaged_first_sub_path_is_a_damaged_playlist(self):
        """An empty or cut-short sub-path block gives a plain format error (it used to crash with UnboundLocalError)."""
        data = bluray_maker.build_mpls([([1], 1)], 2)
        for body in (b"", b"\x00", b"\x00\x04\x00\x00\x00\x01", b"\x00\x04\x00\x00\x00\x01\x00\x20" + bytes(3)):
            with self.assertRaises(disc_bluray.DiscFormatError, msg=repr(body)):
                disc_bluray.parse_mpls(_with_sub_paths(data, [body]))
        # A good first sub-path followed by a damaged one does not borrow the first one's kind.
        good = bytes([0, 4]) + b"\x00\x00" + bytes([0, 0])
        with self.assertRaises(disc_bluray.DiscFormatError):
            disc_bluray.parse_mpls(_with_sub_paths(data, [good, b"\x00"]))
        self.assertEqual(disc_bluray.parse_mpls(_with_sub_paths(data, [good]))["sub_paths"][0]["kind"], 4)

    def test_a_50_byte_playlist_does_not_crash_the_listing(self):
        """A tiny damaged playlist is skipped and named; the others are still listed."""
        folder = _fresh(self)
        data = bluray_maker.build_mpls([([1], 1)], 2)
        broken = _with_sub_paths(data, [b""])[:50]
        with open(os.path.join(folder, "BDMV", "PLAYLIST", "00005.mpls"), "wb") as handle:
            handle.write(broken)
        with open(os.path.join(folder, "BDMV", "PLAYLIST", "00006.mpls"), "wb") as handle:
            handle.write(_with_sub_paths(data, [b""]))
        info = disc_bluray.describe_disc(folder)
        self.assertEqual(sorted(v["id"] for v in info["versions"]), ["00000", "00001", "00002"])
        self.assertTrue(any("00005.mpls" in e for e in info["errors"]))
        self.assertTrue(any("00006.mpls" in e for e in info["errors"]))

    def test_mount_without_a_volume_detaches_and_says_so(self):
        """An attach with no mount point is detached and raises a plain error."""
        def answer(arguments):
            """Attach works but has no volume; detach works."""
            return (0, _attach_plist(False), "") if arguments[0] == "attach" else (0, b"", "")
        patcher, calls = _fake_hdiutil(answer)
        with patcher:
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image("/x.iso"):
                    self.fail("should not be mounted")
        self.assertIn("no readable volume", str(raised.exception))
        self.assertIn(["detach", "/dev/disk9"], calls)

    def test_attach_timeout_looks_for_the_image_and_detaches_only_what_is_new(self):
        """A time-out finds the new device of the image in `hdiutil info` and lets it go; a device that was already there stays."""
        before = plistlib.dumps({"images": [{"image-path": "/other.iso", "system-entities": [{"dev-entry": "/dev/disk3"}]}]})
        after = plistlib.dumps({"images": [{"image-path": "/other.iso", "system-entities": [{"dev-entry": "/dev/disk3"}]},
                                           {"image-path": "/x.iso", "system-entities": [{"dev-entry": "/dev/disk7"}]}]})
        state = {"attached": False}

        def answer(arguments):
            """Attach times out; info lists the image only after the attach; detach works."""
            if arguments[0] == "attach":
                state["attached"] = True
                return None, b"", "timed out"
            if arguments[0] == "info":
                return 0, after if state["attached"] else before, ""
            return 0, b"", ""
        patcher, calls = _fake_hdiutil(answer)
        with patcher:
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image("/x.iso"):
                    self.fail("should not be mounted")
        self.assertIn("too long", str(raised.exception))
        self.assertIn(["detach", "/dev/disk7"], calls)
        self.assertNotIn(["detach", "/dev/disk3"], calls)

    def test_a_mount_somebody_else_made_is_borrowed_and_never_detached(self):
        """The image is already attached with a volume: that folder is used, no attach is made, nothing is detached."""
        folder = tempfile.mkdtemp(prefix="discbd-borrow-")
        self.addCleanup(shutil.rmtree, folder, True)
        listing = plistlib.dumps({"images": [{"image-path": "/x.iso", "system-entities": [
            {"dev-entry": "/dev/disk5"}, {"dev-entry": "/dev/disk5s1", "mount-point": folder}]}]})
        patcher, calls = _fake_hdiutil(lambda arguments: (0, listing, "") if arguments[0] == "info" else (0, b"", ""))
        with patcher:
            with disc_bluray.mounted_image("/x.iso") as mount:
                self.assertEqual(mount, folder)
            with self.assertRaises(ValueError):
                with disc_bluray.mounted_image("/x.iso"):
                    raise ValueError("boom")
        self.assertTrue(all(call[0] == "info" for call in calls), calls)

    def test_a_failed_attach_never_detaches_the_persons_own_attach(self):
        """Their image is attached with no volume (so it cannot be borrowed); our attach is refused; theirs is left alone."""
        theirs = plistlib.dumps({"images": [{"image-path": "/x.iso", "system-entities": [{"dev-entry": "/dev/disk5"}]}]})

        def answer(arguments):
            """Info shows their device both times; our attach is refused as busy."""
            if arguments[0] == "attach":
                return 1, b"", "hdiutil: attach failed - Resource busy"
            return (0, theirs, "") if arguments[0] == "info" else (0, b"", "")
        patcher, calls = _fake_hdiutil(answer)
        with patcher:
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image("/x.iso"):
                    pass
        self.assertFalse(any(call[0] == "detach" for call in calls), calls)
        self.assertEqual(str(raised.exception), disc_bluray.OPEN_FAILED_TEXT)
        self.assertNotIn("hdiutil", str(raised.exception))
        self.assertIn("Resource busy", raised.exception.detail)

    def test_failed_detach_is_retried_with_force(self):
        """The first detach fails, the forced one works; the block's value is the mount point."""
        state = {"detaches": 0}

        def answer(arguments):
            """Plain detach fails once."""
            if arguments[0] == "attach":
                return 0, _attach_plist(True), ""
            state["detaches"] += 1
            return (1, b"", "busy") if "-force" not in arguments else (0, b"", "")
        patcher, calls = _fake_hdiutil(answer)
        with patcher:
            with disc_bluray.mounted_image("/x.iso") as mount:
                self.assertEqual(mount, "/Volumes/FAKE")
        self.assertEqual(calls[-2:], [["detach", "/dev/disk9"], ["detach", "-force", "/dev/disk9"]])

    def test_detach_that_never_works_is_reported(self):
        """If even the forced detach fails, the person is told to eject it themselves."""
        def answer(arguments):
            """Attach works, every detach fails."""
            return (0, _attach_plist(True), "") if arguments[0] == "attach" else (1, b"", "busy")
        patcher, _calls = _fake_hdiutil(answer)
        with patcher:
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image("/x.iso"):
                    pass
        self.assertIn("eject it yourself", str(raised.exception))

    def test_error_inside_the_block_still_detaches(self):
        """An exception in the with-block detaches and propagates unchanged."""
        def answer(arguments):
            """Attach and detach work."""
            return (0, _attach_plist(True), "") if arguments[0] == "attach" else (0, b"", "")
        patcher, calls = _fake_hdiutil(answer)
        with patcher:
            with self.assertRaises(ValueError):
                with disc_bluray.mounted_image("/x.iso"):
                    raise ValueError("boom")
        self.assertEqual(calls[-1], ["detach", "/dev/disk9"])

    def test_attach_failure_gives_the_plain_reason(self):
        """A failed attach is one plain sentence; hdiutil's own words are kept only in the error's detail."""
        patcher, _calls = _fake_hdiutil(lambda arguments: (1, b"", "no mountable file systems"))
        with patcher:
            with self.assertRaises(disc_bluray.DiscFormatError) as raised:
                with disc_bluray.mounted_image("/x.iso"):
                    pass
        self.assertEqual(str(raised.exception), disc_bluray.OPEN_FAILED_TEXT)
        self.assertEqual(raised.exception.detail, "no mountable file systems")

    def test_shares_shape_and_new_keys(self):
        """The theatrical cut shares 6 seconds with the director's cut and differs in its last scene; new keys are present."""
        info = disc_bluray.describe_disc(_fresh(self))
        one = {v["id"]: v for v in info["versions"]}["00000"]
        share = one["shares"][0]
        self.assertEqual(sorted(share), ["different_here", "same_items", "shared_clips", "shared_seconds", "with"])
        self.assertEqual(share["shared_seconds"], 6.0)
        self.assertEqual(share["different_here"], [{"clip": "00006", "start_seconds": 6.0, "seconds": 2.0}])
        self.assertEqual(share["same_items"], [(0, 0), (1, 1), (2, 2)])
        self.assertEqual(one["may_choose_reasons"], [])
        self.assertEqual(one["warnings"], [])
        self.assertEqual(info["warnings"], [])
        self.assertIsNone(info["cell_address_shape"])

    def test_every_matching_pair_is_listed(self):
        """When two items of one version equal one item of another, both pairs are in same_items."""
        versions = [{"id": "a", "duration_seconds": 4.0, "duplicate_of": None, "shares": [],
                     "items": [{"clips": ["x"], "duration_seconds": 2.0, "start_seconds": 0.0},
                               {"clips": ["x"], "duration_seconds": 2.0, "start_seconds": 2.0}]},
                    {"id": "b", "duration_seconds": 2.0, "duplicate_of": None, "shares": [],
                     "items": [{"clips": ["x"], "duration_seconds": 2.0, "start_seconds": 0.0}]}]
        keys = {"a": [("x",), ("x",)], "b": [("x",)]}
        disc_common.compare_versions(versions, keys, {"a": 1, "b": 2})
        self.assertEqual(versions[0]["shares"][0]["same_items"], [(0, 0), (1, 0)])
        self.assertEqual(versions[0]["shares"][0]["shared_clips"], ["x"])

    def test_comparison_is_capped_with_a_note(self):
        """More distinct versions than the cap: only the longest are compared and a note says so."""
        versions = [{"id": "v%d" % n, "duration_seconds": float(n), "duplicate_of": None, "shares": [],
                     "items": [{"clips": ["c%d" % n], "duration_seconds": 1.0, "start_seconds": 0.0}]} for n in range(1, 8)]
        keys = {v["id"]: [(v["items"][0]["clips"][0],)] for v in versions}
        note = disc_common.compare_versions(versions, keys, {v["id"]: v["id"] for v in versions}, cap=3)
        self.assertIn("3 longest", note)

    def test_playlist_folder_that_cannot_be_listed_is_a_plain_error(self):
        """A listing error becomes the disc error with the copy-protection wording."""
        folder = _fresh(self)
        real = os.listdir

        def failing(path="."):
            """Fail for the PLAYLIST folder only."""
            if str(path).endswith("PLAYLIST"):
                raise OSError("input/output error")
            return real(path)
        with mock.patch("os.listdir", failing):
            with self.assertRaises(disc_common.DiscError) as raised:
                disc_bluray.describe_disc(folder)
        self.assertIn("could not be read; this often means copy protection", str(raised.exception))

    def test_oversized_playlist_is_refused_plainly(self):
        """A playlist over the size limit is skipped with a plain sentence."""
        folder = _fresh(self)
        with mock.patch.object(disc_common, "MAX_INFO_BYTES", 100):
            info = disc_bluray.describe_disc(folder)
        self.assertTrue(any("far bigger" in e for e in info["errors"]))


if __name__ == "__main__":
    unittest.main()
