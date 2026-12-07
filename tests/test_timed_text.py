# Check cue overlap and placement handling in verified timed-text exports.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Subtitle overlap regression tests. Run with PYTHONPATH=src python3 -m unittest discover -s tests."""
# json reads the manifest file that lists text tracks saved beside an export.
import json
# Path builds the file names inside the temporary folder.
from pathlib import Path
# tempfile makes the throwaway folder the test files live in.
import tempfile
# The test framework.
import unittest

# The code under test (the remux worker); the test run puts src on the path.
import remux_helper as remux


# Sample SubRip (.srt) subtitle text with two cues that overlap in time: Alpha (red, italic)
# runs 1 s to 4 s and Beta runs 3 s to 5 s. The numbers are cue index, then start --> end as
# hours:minutes:seconds,milliseconds.
OVERLAP = (
    '1\n00:00:01,000 --> 00:00:04,000\n<font color="#FF0000"><i>Alpha</i></font>\n\n'
    '2\n00:00:03,000 --> 00:00:05,000\nBeta\n\n'
)


# Protects: overlapping subtitle cues are split into non-overlapping ones with the right
# text at every moment (MP4 and MOV text tracks cannot overlap), and text tracks that cannot
# be stored faithfully get a sidecar file or an explicit standard-placement choice.
# A failure means subtitles could change, overlap or lose their screen position silently.
# Exercise text, cue timing and supported placement during remux.
class TimedTextTests(unittest.TestCase):
    # Scenario: serialise the overlapping sample. Between 3 s and 4 s both lines must show,
    # stacked, with Alpha's styling kept. A failure means overlapping cues lose or garble text.
    # It also checks that serialising an already-split result changes nothing.
    def test_serialization_keeps_the_active_text_between_boundaries(self):
        # The hand-written correct answer: three cues, split at every start or end time.
        expected = (
            '1\n00:00:01,000 --> 00:00:03,000\n<font color="#FF0000"><i>Alpha</i></font>\n\n'
            '2\n00:00:03,000 --> 00:00:04,000\n<font color="#FF0000"><i>Alpha</i></font>\nBeta\n\n'
            '3\n00:00:04,000 --> 00:00:05,000\nBeta\n\n'
        )
        # Splitting the overlapping input must give exactly the expected three cues.
        self.assertEqual(remux.serialize_subrip_overlaps(OVERLAP), expected)
        # Idempotent: running the splitter on its own output must change nothing.
        self.assertEqual(remux.serialize_subrip_overlaps(expected), expected)

    # Scenario: an MKV with three SubRip tracks (plain overlap, one forced with top
    # placement markup {\an8}, and a top-only one) is exported to MP4 and MOV. Checks what happens
    # when the user declines sidecars, accepts a sidecar-only track, and accepts or declines
    # standard placement. A failure means text is lost, a sidecar is written without consent,
    # or placement/forced flags are dropped. Needs real FFmpeg with x264.
    def test_export_and_sidecar_fallback(self):
        # Everything is written in a temporary folder that is deleted afterwards.
        with tempfile.TemporaryDirectory() as folder:
            # Wrap the folder name as a Path.
            root = Path(folder)
            # Names of the three subtitle source files.
            good, positioned, top = root / 'text.srt', root / 'positioned.srt', root / 'top.srt'
            # Track 1: the plain overlapping sample.
            good.write_text(OVERLAP, encoding='utf-8')
            # Track 2: same cues, but Beta carries {\an8}, the 'top centre' placement code, which MP4 text boxes need extra handling for.
            positioned.write_text(OVERLAP.replace('Beta', r'{\an8}Beta'), encoding='utf-8')
            # Track 3: a single cue (1 s to 2 s) that is top-placed only...
            top.write_text('1\n00:00:01,000 --> 00:00:02,000\n' + r'{\an8}Top text' + '\n',
                           # ...saved as UTF-8 like the others.
                           encoding='utf-8')
            # Path of the MKV the three tracks are muxed into.
            source = root / 'source.mkv'
            # Build the source MKV with FFmpeg: first input is a generated colour video...
            remux.run(remux.tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                      # ...6 s of 320x180, plus the three subtitle files as inputs 1 to 3.
                      'color=size=320x180:duration=6', '-i', str(good), '-i', str(positioned), '-i', str(top),
                      # Map the video and each subtitle input in order so subtitle streams become 1, 2, 3; encode video H.264.
                      '-map', '0:v', '-map', '1:s', '-map', '2:s', '-map', '3:s', '-c:v', 'libx264',
                      # Standard 8-bit 4:2:0 limited-range video with BT.709 colour primaries, so no colour warnings interfere.
                      '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-color_primaries', 'bt709',
                      # Remaining BT.709 colour tags, and mark the video as the default track.
                      '-color_trc', 'bt709', '-colorspace', 'bt709', '-disposition:v:0', 'default',
                      # Copy the subtitles unchanged and flag the second subtitle stream (index 2 overall) as forced, so the test can see the flag survive.
                      '-c:s', 'copy', '-disposition:s:1', 'forced', str(source))
            # The cues an MP4 text track should hold for the first subtitle stream, computed from the source.
            expected = remux.serialize_subrip_overlaps(remux.subtitle_cues(source, 1))
            # Both QuickTime-family targets must behave the same.
            for extension in ('mp4', 'mov'):
                # Report each extension separately.
                with self.subTest(extension=extension):
                    # Output file for the declined/sidecar run.
                    target = root / f'export.{extension}'
                    # Where sidecar subtitle files go: '<output>.subtitles' beside the output. (Re-uses the name 'folder', shadowing the temp folder variable, which is no longer needed.)
                    folder = target.with_name(target.name + '.subtitles')
                    # Declining the sidecar prompt must cancel the whole export: remux returns None...
                    self.assertIsNone(remux.remux(source, target, lambda _: None,
                                                  # ...because the confirm callback answers 'no' to the sidecar question.
                                                  confirm_text_sidecars=lambda _: False))
                    # ...and no output file may be left behind...
                    self.assertFalse(target.exists())
                    # ...nor a sidecar folder.
                    self.assertFalse(folder.exists())
                    # Collects the stream indexes for which standard placement is offered and refused.
                    declined = []
                    # Now accept the sidecar (exactly one entry) but refuse standard placement; the export must complete (not None).
                    self.assertIsNotNone(remux.remux(
                        # Source, destination and a do-nothing progress callback.
                        source, target, lambda _: None,
                        # Accept sidecars only if exactly one track needs one.
                        confirm_text_sidecars=lambda entries: len(entries) == 1,
                        # Record which stream is offered standard placement; append returns None, which counts as 'no'.
                        confirm_standard_placement=lambda stream: declined.append(stream['index']),
                    ))
                    # Only stream 2 (the {\an8} track) must have been offered.
                    self.assertEqual(declined, [2])
                    # Read the sidecar manifest, the JSON list describing each saved text file.
                    entries = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
                    # Exactly one sidecar, for source stream 2.
                    self.assertEqual([entry['source_stream_index'] for entry in entries], [2])
                    # The forced flag must be recorded in the manifest so it can be restored.
                    self.assertEqual(entries[0]['disposition']['forced'], 1)
                    # The sidecar file's cues must equal...
                    self.assertEqual(remux.subtitle_cues(folder / entries[0]['file'], 0),
                                     # ...the source stream's cues, so nothing was altered on the way out.
                                     remux.subtitle_cues(source, 2))
                    # The plain track inside the output must still carry the expected text and timing.
                    self.assertTrue(remux.subtitle_cues_match(expected, remux.subtitle_cues(target, 1)))
                    # Read the first packet of the output's stream 2: its start, end (ms) and MP4 sub-boxes.
                    _, start, end, _, boxes = remux.timed_text_packets(target, 2)[0]
                    # The top-placed cue must still run 1 s to 2 s.
                    self.assertEqual((start, end), (1000, 2000))
                    # 'tbox' is the text-box atom holding the position; refusing standard placement keeps it.
                    self.assertIn(b'tbox', dict(boxes))
                    # Output file for the accept-standard-placement run.
                    accepted = root / f'standard.{extension}'
                    # Records which streams were offered standard placement.
                    offers = []

                    # Callback standing in for the user saying yes to standard placement; remembers the offer.
                    def accept(stream):
                        # Note which stream was offered.
                        offers.append(stream['index'])
                        # Answer yes.
                        return True

                    # Export again, accepting standard placement...
                    remux.remux(source, accepted, lambda _: None, confirm_standard_placement=accept,
                                # ...and fail the test at once if any sidecar question is asked, because no track should need one now.
                                confirm_text_sidecars=lambda _: self.fail('There should be no sidecar-only tracks.'))
                    # Again only stream 2 was offered the choice.
                    self.assertEqual(offers, [2])
                    # The accepted track keeps the expected text and timing.
                    self.assertTrue(remux.subtitle_cues_match(expected, remux.subtitle_cues(accepted, 2)))
                    # The forced flag must survive in the output stream.
                    self.assertTrue(remux.probe(accepted)['streams'][2]['disposition']['forced'])
                    # Look at every packet of the standard-placement track.
                    for *_, boxes in remux.timed_text_packets(accepted, 2):
                        # Standard placement means no custom position box.
                        self.assertNotIn(b'tbox', dict(boxes))
                    # The third track (stream 3) was not changed, so it still has its position box.
                    self.assertIn(b'tbox', dict(remux.timed_text_packets(accepted, 3)[0][-1]))
                    # Path of the sidecar manifest this run should have written.
                    manifest = accepted.with_name(accepted.name + '.subtitles') / 'manifest.json'
                    # Unpack the manifest; the trailing comma asserts there is exactly one entry.
                    entry, = json.loads(manifest.read_text(encoding='utf-8'))
                    # The manifest must say the embedded copy uses standard placement.
                    self.assertEqual(entry['embedded_placement'], 'standard')


# Protects: the Advanced setting MEEDYA_CEA_DEFAULTS pre-selects the CEA-608 and/or CEA-708
# closed-caption formats independently. A failure means the wrong formats are offered
# or kept by default.
# Check Advanced defaults and separate selection for both caption standards.
class CaptionDefaultsTests(unittest.TestCase):
    # Scenario: each default value (608, 708, both, none) is combined with a mocked user pick;
    # the chosen list must match, and the dialog must be shown the defaults. 'CANCEL' must give None.
    def test_independent_advanced_caption_defaults(self):
        # patch temporarily replaces functions or environment values during a test.
        from unittest.mock import patch
        # os.environ is the environment patched with the default setting.
        import os
        # The function under test: asks which caption formats to keep.
        from remux_helper import choose_cea_formats

        # Each row: the default setting, what the user picks in the dialog, and the expected result.
        for default, picked, expected in [('608', 'CEA-608', [608]),
                                          # Only 708 default, 708 picked.
                                          ('708', 'CEA-708', [708]),
                                          # Both default, both picked.
                                          ('608,708', 'CEA-608,CEA-708', [608, 708]),
                                          # No default and nothing picked gives an empty list; cancelling gives None.
                                          ('', '', []), ('', 'CANCEL', None)]:
            # Set the environment default for this row only; patch.dict restores the environment afterwards.
            with self.subTest(default=default), patch.dict(os.environ, {'MEEDYA_CEA_DEFAULTS': default}):
                # Replace the real dialog with a mock that returns the pick, so no window opens.
                with patch('remux_helper.dialog', return_value=picked) as dialog:
                    # The chosen formats must equal the expectation.
                    self.assertEqual(choose_cea_formats(embedded=False), expected)
                    # The third argument shown to the dialog (the pre-selected items) must be the defaults written as 'CEA-608,CEA-708' etc.
                    self.assertEqual(dialog.call_args.args[2], ','.join(f'CEA-{code}' for code in default.split(',') if code))
