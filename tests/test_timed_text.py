# Check cue overlap and placement handling in verified timed-text exports.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Subtitle overlap regression tests. Run with PYTHONPATH=src python3 -m unittest discover -s tests."""
import json
from pathlib import Path
import tempfile
import unittest

import remux_helper as remux


OVERLAP = (
    '1\n00:00:01,000 --> 00:00:04,000\n<font color="#FF0000"><i>Alpha</i></font>\n\n'
    '2\n00:00:03,000 --> 00:00:05,000\nBeta\n\n'
)


# Exercise text, cue timing and supported placement during remux.
class TimedTextTests(unittest.TestCase):
    def test_serialization_keeps_the_active_text_between_boundaries(self):
        expected = (
            '1\n00:00:01,000 --> 00:00:03,000\n<font color="#FF0000"><i>Alpha</i></font>\n\n'
            '2\n00:00:03,000 --> 00:00:04,000\n<font color="#FF0000"><i>Alpha</i></font>\nBeta\n\n'
            '3\n00:00:04,000 --> 00:00:05,000\nBeta\n\n'
        )
        self.assertEqual(remux.serialize_subrip_overlaps(OVERLAP), expected)
        self.assertEqual(remux.serialize_subrip_overlaps(expected), expected)

    def test_export_and_sidecar_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good, positioned, top = root / 'text.srt', root / 'positioned.srt', root / 'top.srt'
            good.write_text(OVERLAP, encoding='utf-8')
            positioned.write_text(OVERLAP.replace('Beta', r'{\an8}Beta'), encoding='utf-8')
            top.write_text('1\n00:00:01,000 --> 00:00:02,000\n' + r'{\an8}Top text' + '\n',
                           encoding='utf-8')
            source = root / 'source.mkv'
            remux.run(remux.tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i',
                      'color=size=320x180:duration=6', '-i', str(good), '-i', str(positioned), '-i', str(top),
                      '-map', '0:v', '-map', '1:s', '-map', '2:s', '-map', '3:s', '-c:v', 'libx264',
                      '-pix_fmt', 'yuv420p', '-color_range', 'tv', '-color_primaries', 'bt709',
                      '-color_trc', 'bt709', '-colorspace', 'bt709', '-disposition:v:0', 'default',
                      '-c:s', 'copy', '-disposition:s:1', 'forced', str(source))
            expected = remux.serialize_subrip_overlaps(remux.subtitle_cues(source, 1))
            for extension in ('mp4', 'mov'):
                with self.subTest(extension=extension):
                    target = root / f'export.{extension}'
                    folder = target.with_name(target.name + '.subtitles')
                    self.assertIsNone(remux.remux(source, target, lambda _: None,
                                                  confirm_text_sidecars=lambda _: False))
                    self.assertFalse(target.exists())
                    self.assertFalse(folder.exists())
                    declined = []
                    self.assertIsNotNone(remux.remux(
                        source, target, lambda _: None,
                        confirm_text_sidecars=lambda entries: len(entries) == 1,
                        confirm_standard_placement=lambda stream: declined.append(stream['index']),
                    ))
                    self.assertEqual(declined, [2])
                    entries = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
                    self.assertEqual([entry['source_stream_index'] for entry in entries], [2])
                    self.assertEqual(entries[0]['disposition']['forced'], 1)
                    self.assertEqual(remux.subtitle_cues(folder / entries[0]['file'], 0),
                                     remux.subtitle_cues(source, 2))
                    self.assertTrue(remux.subtitle_cues_match(expected, remux.subtitle_cues(target, 1)))
                    _, start, end, _, boxes = remux.timed_text_packets(target, 2)[0]
                    self.assertEqual((start, end), (1000, 2000))
                    self.assertIn(b'tbox', dict(boxes))
                    accepted = root / f'standard.{extension}'
                    offers = []

                    def accept(stream):
                        offers.append(stream['index'])
                        return True

                    remux.remux(source, accepted, lambda _: None, confirm_standard_placement=accept,
                                confirm_text_sidecars=lambda _: self.fail('There should be no sidecar-only tracks.'))
                    self.assertEqual(offers, [2])
                    self.assertTrue(remux.subtitle_cues_match(expected, remux.subtitle_cues(accepted, 2)))
                    self.assertTrue(remux.probe(accepted)['streams'][2]['disposition']['forced'])
                    for *_, boxes in remux.timed_text_packets(accepted, 2):
                        self.assertNotIn(b'tbox', dict(boxes))
                    self.assertIn(b'tbox', dict(remux.timed_text_packets(accepted, 3)[0][-1]))
                    manifest = accepted.with_name(accepted.name + '.subtitles') / 'manifest.json'
                    entry, = json.loads(manifest.read_text(encoding='utf-8'))
                    self.assertEqual(entry['embedded_placement'], 'standard')


# Check Advanced defaults and separate selection for both caption standards.
class CaptionDefaultsTests(unittest.TestCase):
    def test_independent_advanced_caption_defaults(self):
        from unittest.mock import patch
        import os
        from remux_helper import choose_cea_formats

        for default, picked, expected in [('608', 'CEA-608', [608]),
                                          ('708', 'CEA-708', [708]),
                                          ('608,708', 'CEA-608,CEA-708', [608, 708]),
                                          ('', '', []), ('', 'CANCEL', None)]:
            with self.subTest(default=default), patch.dict(os.environ, {'MEEDYA_CEA_DEFAULTS': default}):
                with patch('remux_helper.dialog', return_value=picked) as dialog:
                    self.assertEqual(choose_cea_formats(embedded=False), expected)
                    self.assertEqual(dialog.call_args.args[2], ','.join(f'CEA-{code}' for code in default.split(',') if code))
