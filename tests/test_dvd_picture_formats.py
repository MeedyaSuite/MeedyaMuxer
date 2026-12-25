# DVD picture subtitles and the output format (D-547): the "can be held as they are" table, the compatibility check, the job choice and
# the Remuxing steps (MKV to MP4 or MOV) in each mode, run on a real MKV saved from our own test disc.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Run with: PYTHONPATH=src/engine:tests /usr/bin/python3 -m unittest test_dvd_picture_formats

Needs FFmpeg, ffprobe and MKVToolNix (the tests are skipped without them)."""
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


# A stream the way FFprobe describes it, for the compatibility check. Input: index, kind and codec. Output: dict.
def stream(index, kind, codec):
    return {"index": index, "codec_type": kind, "codec_name": codec, "disposition": {}}


class PictureTableTests(unittest.TestCase):
    """The table of what each output holds as it is, and the job choice."""

    def test_only_mp4_holds_dvd_pictures_as_they_are(self):
        self.assertTrue(worker.holds_pictures_as_they_are("dvd_subtitle", ".mp4"))
        self.assertTrue(worker.holds_pictures_as_they_are("dvd_subtitle", ".m4v"))
        self.assertFalse(worker.holds_pictures_as_they_are("dvd_subtitle", ".mov"))
        self.assertFalse(worker.holds_pictures_as_they_are("hdmv_pgs_subtitle", ".mp4"))
        self.assertFalse(worker.holds_pictures_as_they_are("dvb_subtitle", ".mp4"))
        self.assertFalse(worker.holds_pictures_as_they_are("hdmv_pgs_subtitle", ".mov"))

    def test_the_pictures_list_is_still_the_list_of_what_is_a_picture(self):
        self.assertEqual(worker.BITMAP_SUBTITLE_CODECS, {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"})

    def test_the_choice_defaults_to_both_for_mp4_and_text_for_mov(self):
        self.assertEqual(worker.dvd_subtitle_mode({}, ".mp4"), "both")
        self.assertEqual(worker.dvd_subtitle_mode({}, ".mov"), "text")
        self.assertEqual(worker.dvd_subtitle_mode({"dvdSubtitlesMP4": "keep"}, ".mov"), "text")
        for value in ("text", "keep", "both"):
            self.assertEqual(worker.dvd_subtitle_mode({"dvdSubtitlesMP4": value}, ".mp4"), value)
        with self.assertRaises(ValueError):
            worker.dvd_subtitle_mode({"dvdSubtitlesMP4": "pictures"}, ".mp4")

    def test_the_plain_words_for_each_format_and_mode(self):
        self.assertIn("copied in as they are", worker.dvd_subtitle_plan_text(".mp4", "keep"))
        self.assertIn("and text subtitles", worker.dvd_subtitle_plan_text(".mp4", "both"))
        self.assertIn("beside the film", worker.dvd_subtitle_plan_text(".mp4", "text"))
        self.assertIn(".idx and .sub", worker.dvd_subtitle_plan_text(".mov"))
        self.assertIn("kept as they are", worker.dvd_subtitle_plan_text(".mkv"))
        self.assertEqual(worker.dvd_subtitle_plan_text(".mp4"), worker.dvd_subtitle_plan_text(".mp4", "both"))


class CompatibilityTests(unittest.TestCase):
    """check_mux_compatibility lets through only the tracks the job asked to keep as they are, and only where the format can."""

    def movie(self, codec):
        return {"streams": [stream(0, "video", "h264"), stream(1, "audio", "aac"), stream(2, "subtitle", codec)], "format": {"format_name": "matroska,webm"}}

    def test_a_dvd_track_the_job_keeps_goes_into_mp4(self):
        worker.check_mux_compatibility(self.movie("dvd_subtitle"), ".mp4", held_pictures={2})

    def test_without_the_ask_the_refusal_is_as_before(self):
        with self.assertRaises(RuntimeError) as caught:
            worker.check_mux_compatibility(self.movie("dvd_subtitle"), ".mp4")
        self.assertIn("3 (dvd_subtitle)", str(caught.exception))
        self.assertIn("Use MKV", str(caught.exception))

    def test_mov_refuses_even_when_asked(self):
        with self.assertRaises(RuntimeError) as caught:
            worker.check_mux_compatibility(self.movie("dvd_subtitle"), ".mov", held_pictures={2})
        self.assertIn("cannot be kept in MOV", str(caught.exception))

    def test_blu_ray_pictures_are_refused_in_mp4_even_when_asked_and_name_mkv(self):
        with self.assertRaises(RuntimeError) as caught:
            worker.check_mux_compatibility(self.movie("hdmv_pgs_subtitle"), ".mp4", held_pictures={2})
        self.assertIn("Use MKV", str(caught.exception))

    def test_another_track_is_not_let_through_by_the_ask(self):
        movie = self.movie("dvd_subtitle")
        movie["streams"].append(stream(3, "subtitle", "dvd_subtitle"))
        with self.assertRaises(RuntimeError) as caught:
            worker.check_mux_compatibility(movie, ".mp4", held_pictures={2})
        self.assertIn("4 (dvd_subtitle)", str(caught.exception))
        self.assertNotIn("3 (dvd_subtitle)", str(caught.exception))

    def test_a_sidecar_route_still_lets_every_picture_format_through(self):
        for codec in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"):
            for extension in (".mp4", ".mov"):
                worker.check_mux_compatibility(self.movie(codec), extension, pgs_sidecars=True)

    def test_the_join_still_refuses_a_non_pgs_picture_track_it_cannot_hold(self):
        """Join and cut keep their own limit: no sidecars and no ask means a plain refusal naming MKV."""
        with self.assertRaises(RuntimeError) as caught:
            worker.check_mux_compatibility(self.movie("dvb_subtitle"), ".mp4")
        self.assertIn("MKV", str(caught.exception))


class VobsubFilesTests(unittest.TestCase):
    """Writing the .idx and .sub files, and what happens when the tool is missing."""

    def test_a_track_that_is_not_a_dvd_picture_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            entry = {"file": "01.en.sup", "codec": "hdmv_pgs_subtitle", "source_stream_index": 0}
            self.assertFalse(worker.write_vobsub_sidecar(__import__("pathlib").Path(folder), entry, lambda text: None))
            self.assertNotIn("vobsub_idx", entry)

    def test_a_missing_tool_keeps_the_matroska_copy_and_says_so(self):
        said = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(worker, "mkv_tool_path", return_value=None):
            entry = {"file": "03.fr.mks", "codec": "dvd_subtitle", "source_stream_index": 2}
            self.assertFalse(worker.write_vobsub_sidecar(__import__("pathlib").Path(folder), entry, said.append))
        self.assertIn("MKVToolNix is missing", said[0])
        self.assertNotIn("vobsub_idx", entry)

    def test_a_failed_extraction_leaves_no_half_written_file(self):
        said = []
        with tempfile.TemporaryDirectory() as folder:
            folder = __import__("pathlib").Path(folder)
            (folder / "03.fr.mks").write_bytes(b"not a matroska file")
            entry = {"file": "03.fr.mks", "codec": "dvd_subtitle", "source_stream_index": 2}
            self.assertFalse(worker.write_vobsub_sidecar(folder, entry, said.append))
            self.assertEqual(sorted(os.listdir(folder)), ["03.fr.mks"])
        self.assertIn("could not be saved as .idx and .sub files", said[0])


@unittest.skipUnless(TOOLS, "FFmpeg and MKVToolNix are needed")
class RemuxingTabTests(unittest.TestCase):
    """The Remuxing tab's MKV to MP4 or MOV, run on an MKV saved from our own test disc, in every mode."""

    @classmethod
    def setUpClass(cls):
        """Save the realistic test disc as an MKV once; it holds one French DVD subtitle track of three cues."""
        import test_disc_save_media as media
        cls.base = tempfile.mkdtemp(prefix="dvdpictures-")
        dvd = dvd_maker.build_dvd(os.path.join(cls.base, "Disc"), 1, rich=True, realistic=True)
        cls.source = os.path.join(cls.base, "film.mkv")
        job = {"source": {"type": "folder", "path": dvd}, "kind": "disc", "version": "title01", "angle": 1, "destination": cls.source}
        with mock.patch.object(worker, "start_run_log", return_value=(os.path.join(cls.base, "log"), None)), \
                mock.patch.object(worker, "close_run_log"), mock.patch("sys.stdout", io.StringIO()):
            worker.run_disc_save_job(job)
        cls.media = media

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, True)

    def remux(self, name, **more):
        """Run the Remuxing job on the MKV; (printed text, destination)."""
        out = tempfile.mkdtemp(prefix="dvdpictures-out-")
        self.addCleanup(shutil.rmtree, out, True)
        copy = os.path.join(out, "in.mkv")
        shutil.copy(self.source, copy)
        destination = os.path.join(out, name)
        job = dict({"source": copy, "destination": destination, "subtitles": True, "aac": False, "titles": "", "package": False,
                    "overwrite": False, "audio_changes": True, "lookup": False, "trickplay": False, "catalog_artwork": False,
                    "cea_formats": [], "hdr_streams": []}, **more)
        printed = io.StringIO()
        with mock.patch("sys.stdout", printed), mock.patch.object(worker, "start_run_log", return_value=(os.path.join(out, "log"), None)), \
                mock.patch.object(worker, "close_run_log"):
            worker.run_native_job(job, batch=True)
        return printed.getvalue(), destination

    def codecs(self, path):
        return [(s["codec_name"], s.get("codec_tag_string")) for s in self.media.info(path)["streams"]]

    def test_mp4_both_is_the_default(self):
        _printed, mp4 = self.remux("a.mp4")
        self.assertIn(("dvd_subtitle", "mp4s"), self.codecs(mp4))
        # The pictures are saved beside the film as "<name>.<language>.<ending>" (D-554): no folder, no track number.
        self.assertFalse(os.path.exists(mp4 + ".subtitles"))
        self.assertTrue(os.path.isfile(os.path.splitext(mp4)[0] + ".fr.idx"))
        self.assertTrue(os.path.isfile(os.path.splitext(mp4)[0] + ".fr.sub"))

    def test_mp4_keep_has_no_sidecar_folder_and_no_text_reading(self):
        with mock.patch.object(worker, "draft_pgs_subtitles", side_effect=AssertionError("no text is read for 'keep'")):
            _printed, mp4 = self.remux("k.mp4", dvdSubtitlesMP4="keep")
        self.assertIn(("dvd_subtitle", "mp4s"), self.codecs(mp4))
        self.assertFalse(os.path.exists(mp4 + ".subtitles"))
        self.assertEqual(worker.PICTURE_TEXT_RESULT.get("texts"), 0)
        self.assertNotIn("reader_failed", worker.PICTURE_TEXT_RESULT)

    def test_mp4_text_has_no_picture_track_and_the_files_beside_it(self):
        _printed, mp4 = self.remux("t.mp4", dvdSubtitlesMP4="text")
        self.assertNotIn("dvd_subtitle", [codec for codec, _tag in self.codecs(mp4)])
        self.assertFalse(os.path.exists(mp4 + ".subtitles"))
        self.assertTrue(os.path.isfile(os.path.splitext(mp4)[0] + ".fr.sub"))
        # The text-recognition drafts and review files are working files and are not saved (D-554).
        self.assertEqual([name for name in os.listdir(os.path.dirname(mp4)) if "ocr" in name or name == "manifest.json"], [])

    def test_mov_has_no_picture_track_and_the_files_beside_it(self):
        _printed, mov = self.remux("m.mov")
        self.assertNotIn("dvd_subtitle", [codec for codec, _tag in self.codecs(mov)])
        stem = os.path.splitext(mov)[0]
        self.assertFalse(os.path.exists(mov + ".subtitles"))
        # The VobSub pair has one stem, and the Matroska copy it was made from is kept too.
        for ending in (".fr.idx", ".fr.sub", ".fr.mks"):
            self.assertTrue(os.path.isfile(stem + ending), ending)

    def test_the_cues_and_their_times_are_the_same_in_the_mp4(self):
        _printed, mp4 = self.remux("c.mp4", dvdSubtitlesMP4="keep")

        def cues(path):
            raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s:0", "-show_entries", "packet=pts_time,size", "-of",
                                  "csv=p=0", path], stdout=subprocess.PIPE, check=True).stdout.decode().split()
            return raw
        self.assertEqual(cues(mp4), cues(self.source))
        self.assertEqual(len(cues(mp4)), 3)

    def test_a_bad_choice_stops_the_job_with_a_plain_sentence(self):
        with mock.patch.object(worker, "report_failure") as report:
            with self.assertRaises(SystemExit):
                self.remux("b.mp4", dvdSubtitlesMP4="all")
        self.assertIn("text, keep or both", str(report.call_args.args[1]))
