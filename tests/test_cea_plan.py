# Tests for the CEA plan: which subtitles still need a CEA-608 or CEA-708 caption track (issue #388, D-233).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Made-up track data for every rule, then one real run on a generated clip with an SCC caption file and ffmpeg."""
import json  # Reads the JSON the inspection returns.
from pathlib import Path  # Builds file paths.
import shutil  # Finds programs on PATH.
import subprocess  # Runs ffmpeg and ffprobe.
import sys  # Adds the source folder to the import path.
import tempfile  # Makes a scratch folder.
import unittest  # The test framework.

# The worker's source folder is not a package, so put it on the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import caption_tracks  # The module that holds cea_plan.
import remux_helper as worker  # The worker, for the inspection and the run.

# Programs the real-file tests need; None when missing, which skips those tests.
FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')


# Builds one made-up ffprobe stream.
# Inputs: index, kind (codec_type), codec (codec_name), language (tag or None), and extra fields. Output: a dict.
def stream(index, kind, codec, language=None, tag='', disposition=None, **extra):
    # The tags dict holds the language when given.
    tags = {'language': language} if language else {}
    # Extra tags such as a title are passed in "tags" by the caller.
    tags.update(extra.pop('tags', {}))
    # The stream dict in the shape ffprobe gives.
    return {'index': index, 'codec_type': kind, 'codec_name': codec, 'codec_tag_string': tag,
            'tags': tags, 'disposition': disposition or {}, **extra}


# A moving video track.
VIDEO = stream(0, 'video', 'h264')
# Builds a movie dict from streams.
def movie(*streams):
    # The plan only reads "streams".
    return {'streams': list(streams)}


# Rules on made-up data: no tools needed.
class CeaPlanRules(unittest.TestCase):
    # A shortcut for the sources of one kind.
    def sources(self, plan, kind):
        # The plan keys its kinds as text.
        return plan[str(kind)]

    # English text subtitle with English CEA-608 present: 608 skipped, 708 offered.
    def test_kinds_are_judged_separately(self):
        # The file: video, English subtitle, English CEA-608 track.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'mov_text', 'eng'),
                                             stream(2, 'subtitle', 'eia_608', 'eng', 'c608')))
        # 608 is covered, so nothing is made and the reason says why.
        self.assertEqual(self.sources(plan, 608)['from'], [])
        # The skip reason is stored under the stream index "1" in the skipped map.
        self.assertIn('CEA-608 already present, not added.', self.sources(plan, 608)['skipped']['1'])
        # 708 is not covered, so it is still made from the English subtitle.
        self.assertEqual(self.sources(plan, 708)['from'], [1])

    # CEA-708 present only: the mirror image.
    def test_only_708_present(self):
        # The file has English CEA-708 only.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng'),
                                             stream(2, 'subtitle', 'eia_708', 'eng', 'c708')))
        # 608 is offered, 708 is covered.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # 708 is covered, so nothing is made for it.
        self.assertEqual(self.sources(plan, 708)['from'], [])

    # The language match: French captions do not cover an English subtitle.
    def test_other_language_does_not_cover(self):
        # English subtitle, French CEA-608.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng'),
                                             stream(2, 'subtitle', 'eia_608', 'fra', 'c608')))
        # The English subtitle still needs 608.
        self.assertEqual(self.sources(plan, 608)['from'], [1])

    # Two spellings of one language match (three-letter and two-letter, bibliographic and terminologic).
    def test_language_spellings_match(self):
        # French subtitle tagged "fre", French caption tagged "fra".
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'fre'),
                                             stream(2, 'subtitle', 'eia_608', 'fra', 'c608')))
        # Covered.
        self.assertEqual(self.sources(plan, 608)['from'], [])
        # A two-letter tag matches a three-letter one.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'en'),
                                             stream(2, 'subtitle', 'eia_608', 'eng', 'c608')))
        # Covered.
        self.assertEqual(self.sources(plan, 608)['from'], [])

    # A subtitle with no language never blocks the option.
    def test_subtitle_without_language_is_kept(self):
        # Undetermined subtitle, English CEA-608.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'und'),
                                             stream(2, 'subtitle', 'eia_608', 'eng', 'c608')))
        # Still a source.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # A subtitle with no language tag at all behaves the same.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip'),
                                             stream(2, 'subtitle', 'eia_608', 'eng', 'c608')))
        # Still a source.
        self.assertEqual(self.sources(plan, 608)['from'], [1])

    # A caption track with no language never blocks the option.
    def test_caption_without_language_does_not_cover(self):
        # English subtitle, caption track tagged "und", and one with no tag.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng'),
                                             stream(2, 'subtitle', 'eia_608', 'und', 'c608'),
                                             stream(3, 'subtitle', 'eia_608', None, 'c608')))
        # Nothing is covered.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # And the plan lists no existing language for 608.
        self.assertEqual(plan['existing']['608'], [])

    # Bitmap subtitles are sources, except SDH ones; text and bitmap are told apart.
    def test_bitmap_and_sdh(self):
        # A PGS subtitle, an SDH PGS (by flag) and an SDH PGS (by title), an English text subtitle.
        plan = caption_tracks.cea_plan(movie(
            VIDEO, stream(1, 'subtitle', 'hdmv_pgs_subtitle', 'eng'),
            stream(2, 'subtitle', 'hdmv_pgs_subtitle', 'eng', disposition={'hearing_impaired': 1}),
            stream(3, 'subtitle', 'dvd_subtitle', 'eng', tags={'title': 'English SDH'}),
            stream(4, 'subtitle', 'subrip', 'eng')))
        # The plain PGS and the text one are sources; the SDH bitmaps are not.
        self.assertEqual(self.sources(plan, 608)['from'], [1, 4])
        # The two SDH bitmap tracks (indexes 2 and 3) are the skipped ones.
        self.assertEqual(sorted(self.sources(plan, 608)['skipped']), ['2', '3'])
        # The kinds are recorded.
        self.assertEqual(self.sources(plan, 608)['kinds']['1'], 'bitmap')
        # The English SubRip track is classed as text.
        self.assertEqual(self.sources(plan, 608)['kinds']['4'], 'text')

    # A DVB broadcast subtitle for the deaf and hard of hearing is skipped too, and sdh_picture_track says so (D-457).
    def test_sdh_dvb_subtitle_is_skipped(self):
        # A plain DVB track, one flagged SDH and one with SDH in its title.
        plan = caption_tracks.cea_plan(movie(
            VIDEO, stream(1, 'subtitle', 'dvb_subtitle', 'eng'),
            stream(2, 'subtitle', 'dvb_subtitle', 'eng', disposition={'hearing_impaired': 1}),
            stream(3, 'subtitle', 'dvb_subtitle', 'eng', tags={'title': 'English SDH'})))
        # Only the plain track is a source.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # The two SDH tracks are skipped.
        self.assertEqual(sorted(self.sources(plan, 608)['skipped']), ['2', '3'])
        # The helper agrees, and a text SDH track is not a picture track.
        self.assertFalse(caption_tracks.sdh_picture_track(stream(1, 'subtitle', 'dvb_subtitle', 'eng')))
        self.assertTrue(caption_tracks.sdh_picture_track(stream(2, 'subtitle', 'dvb_subtitle', 'eng', disposition={'hearing_impaired': 1})))
        self.assertFalse(caption_tracks.sdh_picture_track(stream(4, 'subtitle', 'subrip', 'eng', disposition={'hearing_impaired': 1})))

    # An SDH TEXT subtitle is still a source (only bitmap SDH stays a sidecar).
    def test_sdh_text_subtitle_is_a_source(self):
        # An SDH SubRip subtitle.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng',
                                                           disposition={'hearing_impaired': 1})))
        # Source.
        self.assertEqual(self.sources(plan, 708)['from'], [1])

    # Forced-only subtitles are sources, as the worker does today (a separate issue asks whether that is wanted).
    def test_forced_subtitle_is_a_source(self):
        # A forced English subtitle.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng', disposition={'forced': 1})))
        # Source for both kinds.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # The SDH text subtitle is offered for 708.
        self.assertEqual(self.sources(plan, 708)['from'], [1])

    # Audio-only files and files with only cover art make nothing.
    def test_no_moving_video(self):
        # Audio plus a subtitle, no video.
        plan = caption_tracks.cea_plan(movie(stream(0, 'audio', 'aac'), stream(1, 'subtitle', 'subrip', 'eng')))
        # No video, nothing made, with a reason.
        self.assertFalse(plan['motionVideo'])
        # No video, so nothing is made for 608.
        self.assertEqual(self.sources(plan, 608)['from'], [])
        # The skip reason says there is no video.
        self.assertIn('no video', self.sources(plan, 608)['skipped']['1'])
        # Cover art only is not moving video.
        plan = caption_tracks.cea_plan(movie(stream(0, 'video', 'mjpeg', disposition={'attached_pic': 1}),
                                             stream(1, 'audio', 'aac'), stream(2, 'subtitle', 'subrip', 'eng')))
        # Still no moving video.
        self.assertFalse(plan['motionVideo'])
        # Cover art is not video, so nothing is made for 708 either.
        self.assertEqual(self.sources(plan, 708)['from'], [])

    # No subtitles at all: nothing to make, and no source listed.
    def test_no_subtitles(self):
        # Video only.
        plan = caption_tracks.cea_plan(movie(VIDEO))
        # No sources, no skips.
        self.assertEqual(self.sources(plan, 608), {'from': [], 'skipped': {}, 'kinds': {}, 'unsure': [], 'covered': []})

    # Captions inside the video picture data do not count as an existing caption track (MP4 and MOV).
    def test_embedded_captions_do_not_cover(self):
        # An English subtitle and captions found inside the video.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng')), 'present')
        # The option stays available, and the plan carries the fact for the app's note.
        self.assertEqual(self.sources(plan, 608)['from'], [1])
        # The plan carries the embedded-captions fact unchanged.
        self.assertEqual(plan['embedded'], 'present')

    # MKV: separate caption tracks are not part of the MKV rule, so the plan only reports them; the MKV decision
    # (embedded captions block the option) is made from the "embedded" field, which the plan passes through.
    def test_mkv_embedded_flag_is_passed_through(self):
        # Three values pass through unchanged.
        for value in ('present', 'absent', 'unknown'):
            # Each one.
            self.assertEqual(caption_tracks.cea_plan(movie(VIDEO), value)['embedded'], value)

    # Reason lines use the readable name function when given.
    def test_reason_uses_the_name_function(self):
        # A name function that spells out English.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng'),
                                             stream(2, 'subtitle', 'eia_608', 'eng', 'c608')),
                                       name_of={'en': 'English'}.get)
        # The wording the owner asked for.
        self.assertEqual(self.sources(plan, 608)['skipped']['1'], 'English CEA-608 already present, not added.')

    # The "unsure" and "covered" fields the app reads: a bitmap or a no-language subtitle is a guess; covered names the language.
    def test_unsure_and_covered_fields(self):
        # English text covered for 608; a PGS and a no-language text subtitle are guesses; French text is sure.
        plan = caption_tracks.cea_plan(movie(
            VIDEO, stream(1, 'subtitle', 'subrip', 'eng'), stream(2, 'subtitle', 'hdmv_pgs_subtitle', 'fra'),
            stream(3, 'subtitle', 'subrip'), stream(4, 'subtitle', 'subrip', 'deu'),
            stream(5, 'subtitle', 'eia_608', 'eng', 'c608')), name_of={'en': 'English'}.get)
        # 608: English skipped and named, the rest offered; the bitmap and the no-language track are unsure.
        self.assertEqual(self.sources(plan, 608)['from'], [2, 3, 4])
        # Only the bitmap (2) and the no-language track (3) are guesses.
        self.assertEqual(self.sources(plan, 608)['unsure'], [2, 3])
        # The covered list holds the readable language name.
        self.assertEqual(self.sources(plan, 608)['covered'], ['English'])
        # 708: nothing covered.
        self.assertEqual(self.sources(plan, 708)['covered'], [])
        # All four non-caption subtitles are offered for 708.
        self.assertEqual(self.sources(plan, 708)['from'], [1, 2, 3, 4])

    # The plan is JSON-ready (the inspection sends it to the app).
    def test_plan_is_json(self):
        # Dumping must not raise and must round-trip.
        plan = caption_tracks.cea_plan(movie(VIDEO, stream(1, 'subtitle', 'subrip', 'eng')))
        # Round trip.
        self.assertEqual(json.loads(json.dumps(plan)), plan)

    # The run and the screen use the same function: the run calls cea_plan and cea_covered, and no second rule exists.
    def test_run_uses_the_same_functions(self):
        # Read the worker's source.
        text = (Path(worker.__file__)).read_text(encoding='utf-8')
        # The run builds the plan and asks the same coverage function the plan uses.
        self.assertIn('caption_tracks.cea_covered(cea_existing', text)
        # The run also builds the plan through the same function.
        self.assertIn('caption_tracks.cea_plan(', text)
        # The inspection sends the plan.
        self.assertIn("'ceaPlans': cea_plans", text)


# A real clip: an MP4 with an English timed-text track, then an SCC caption file attached as English CEA-608.
@unittest.skipUnless(FFMPEG and FFPROBE, 'ffmpeg and ffprobe are needed')
class CeaPlanOnRealFiles(unittest.TestCase):
    # Builds the clip once for every test below.
    @classmethod
    def setUpClass(cls):
        # A scratch folder removed when the class is done.
        cls.folder = tempfile.TemporaryDirectory(prefix='ceaplan-')
        # Remove it afterwards.
        cls.addClassCleanup(cls.folder.cleanup)
        # Shorthand for the folder path.
        base = Path(cls.folder.name)
        # One SCC caption (CEA-608 pop-on "Hello") that ffmpeg reads as an eia_608 stream.
        scc = base / 'caption.scc'
        # Write the file; the tab separates time code from data.
        scc.write_text('Scenarist_SCC V1.0\n\n00:00:00:00\t9420 9420 94ae 94ae 9452 9452 c8e5 ecec ef80 942f 942f\n\n'
                       '00:00:01:00\t942c 942c\n', encoding='ascii')
        # One English subtitle.
        srt = base / 'english.srt'
        # Write it.
        srt.write_text('1\n00:00:00,000 --> 00:00:01,000\nHello\n\n', encoding='utf-8')
        # A two-second 29.97 fps video with the English timed-text track.
        plain = base / 'plain.mp4'
        # Run ffmpeg; -f lavfi makes a test picture, mov_text is the MP4 text subtitle codec.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=d=2:s=64x64:r=30000/1001',
                        '-i', str(srt), '-c:v', 'libx264', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng',
                        str(plain)], check=True)
        # The same file with the SCC attached as a separate CEA-608 track, the way the app's own caption export does.
        cls.captioned = base / 'captioned.mp4'
        # Attach it with language eng.
        worker.attach_caption_files(plain, cls.captioned, [scc], {str(scc): 'eng'})
        # Keep the plain one too.
        cls.plain = plain
        # And a French-captioned copy to show the language rule on a real file.
        cls.french = base / 'french.mp4'
        # Attach it with language fra.
        worker.attach_caption_files(plain, cls.french, [scc], {str(scc): 'fra'})

    # The inspection of a file with English 608 and an English subtitle: 608 skipped, 708 offered.
    def test_inspection_reports_the_plan(self):
        # Inspect as the app does.
        info = worker.queue_inspection(worker.probe(self.captioned), str(self.captioned))
        # The plan is there, and the capability for a moving video.
        plan = info['ceaPlans']
        # The file has a moving video, so the capability is offered.
        self.assertIn('motion-video', info['capabilities'])
        # 608 covered with the readable name, 708 still offered.
        self.assertEqual(plan['608']['from'], [])
        # The skip reason is the owner-approved wording.
        self.assertEqual(list(plan['608']['skipped'].values()),
                         ['English CEA-608 already present, not added.'])
        # 708 is still offered from the subtitle at index 1.
        self.assertEqual(plan['708']['from'], [1])
        # The scan found no captions inside the video.
        self.assertEqual(plan['embedded'], 'absent')

    # The same subtitle with French captions: both kinds still offered.
    def test_other_language_on_a_real_file(self):
        # Inspect.
        plan = worker.queue_inspection(worker.probe(self.french), str(self.french))['ceaPlans']
        # Nothing is covered.
        self.assertEqual(plan['608']['from'], [1])
        # With French captions, 708 is offered as well.
        self.assertEqual(plan['708']['from'], [1])

    # The run skips the covered kind, says so in the log and writes no second English CEA-608 track.
    @unittest.skipUnless(worker.find_cea_gstreamer((708, 608)), 'GStreamer with the CEA plug-ins is needed')
    def test_run_skips_the_covered_kind(self):
        # A new output name inside the scratch folder.
        output = Path(self.folder.name) / 'run-output.mp4'
        # Lines the run reports.
        log = []
        # Run the remux asking for both kinds.
        worker.remux(self.captioned, output, log.append, cea_companions=(708, 608))
        # The log names the skip in the wording the owner chose.
        self.assertTrue(any('English CEA-608 already present, not added.' in line for line in log), log)
        # Read the result's tracks.
        tracks = json.loads(subprocess.run(
            [FFPROBE, '-v', 'error', '-show_streams', '-of', 'json', str(output)],
            check=True, capture_output=True, text=True).stdout)['streams']
        # Count caption tracks by tag.
        tags = [item.get('codec_tag_string') for item in tracks]
        # Exactly one CEA-608 (the one already there) and one new CEA-708.
        self.assertEqual(tags.count('c608'), 1)
        # And exactly one new CEA-708 track.
        self.assertEqual(tags.count('c708'), 1)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest's command line.
    unittest.main()
