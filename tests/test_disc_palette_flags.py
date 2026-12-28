# The disc's subtitle colour step must give every picture subtitle track back with the "default" and "forced" flags it had (S1 of b111).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_disc_palette_flags

Real MKVToolNix runs on a file made from our own tiny test disc (needs FFmpeg, ffprobe, mkvmerge, mkvextract)."""
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import remux_helper as worker
from disc_fixtures import clips, dvd_maker

TOOLS = clips.ffmpeg_available() and shutil.which("mkvmerge") and shutil.which("mkvextract") and shutil.which("ffprobe")
WORDS = [0x108080 + number for number in range(16)]


# The (default, forced) flags of every subtitle track of a file, read with mkvmerge. Input: path. Output: list of (bool, bool).
def subtitle_flags(path):
    tracks = json.loads(subprocess.run(["mkvmerge", "-J", path], stdout=subprocess.PIPE, check=True).stdout)["tracks"]
    return [(bool(t["properties"].get("default_track")), bool(t["properties"].get("forced_track")))
            for t in tracks if t["type"] == "subtitles"]


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class PaletteStepKeepsFlagsTests(unittest.TestCase):
    """put_disc_palette takes the picture subtitles out and puts them back: every flag must be as it was."""

    @classmethod
    def setUpClass(cls):
        """Save the test DVD as one MKV (it holds one picture subtitle track already)."""
        cls.base = tempfile.mkdtemp(prefix="palflags-")
        dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Disc"), 1, rich=True, realistic=True)
        cls.saved = os.path.join(cls.base, "saved.mkv")
        job = {"source": {"type": "folder", "path": dvd}, "kind": "disc", "version": "title01", "angle": 1, "destination": cls.saved}
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(cls.base, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()):
            worker.run_disc_save_job(job)

    @classmethod
    def tearDownClass(cls):
        """Remove the working folder."""
        shutil.rmtree(cls.base, True)

    # A copy of the saved file holding `flags` (one (default, forced) pair per subtitle track, the first track copied as often as needed).
    def prepared(self, flags):
        """Build the file: the saved film without subtitles, plus the saved subtitle (as .idx/.sub) once per wanted flag pair."""
        folder = tempfile.mkdtemp(dir=self.base)
        stem = os.path.join(folder, "s")
        subprocess.run(["mkvextract", "tracks", self.saved, "2:" + stem + ".idx"], check=True, stdout=subprocess.DEVNULL)
        out = os.path.join(folder, "in.mkv")
        command = ["mkvmerge", "-o", out, "--no-subtitles", self.saved]
        for default, forced in flags:
            command += ["--default-track-flag", "0:" + ("yes" if default else "no"),
                        "--forced-display-flag", "0:" + ("yes" if forced else "no"), "--language", "0:fre", stem + ".idx"]
        subprocess.run(command, check=False, stdout=subprocess.DEVNULL)
        self.assertEqual(subtitle_flags(out), list(flags))
        return out, folder

    def run_step(self, flags, languages):
        """Run the step on a prepared file; returns (note, flags after)."""
        path, folder = self.prepared(flags)
        note = worker.put_disc_palette(path, folder, WORDS, languages, lambda _text: None)
        return note, subtitle_flags(path)

    def test_one_subtitle_that_is_not_default_stays_not_default(self):
        """The case seen on a real DVD: default off before, so default off after."""
        note, after = self.run_step([(False, False)], [("fre", "fr")])
        self.assertIsNone(note)
        self.assertEqual(after, [(False, False)])

    def test_default_and_forced_flags_of_several_subtitles_are_kept_exactly(self):
        """Three subtitle tracks with different flags: each keeps its own."""
        flags = [(True, False), (False, True), (False, False)]
        note, after = self.run_step(flags, [("fre", "fr")] * 3)
        self.assertIsNone(note)
        self.assertEqual(after, flags)


if __name__ == "__main__":
    unittest.main()
