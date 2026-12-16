# Tests of the subtitle_writer package that need nothing but Python (D-447, D-449).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Run from the folder that contains subtitle_writer/: python3 -m unittest subtitle_writer.tests.test_writers"""
import struct
import tempfile
import unittest
from pathlib import Path

from subtitle_writer import Cue, Document, Position, Run, ass_text, slices, srt_text, ttml_text, tx3g_samples, webvtt_text, write_tx3g_mp4

RED, GREEN, BLUE = (255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)


# Read the boxes of a file. Output: dict name -> list of bodies (nested boxes are searched too).
def boxes(data, found=None):
    """Return every box body by name."""
    found = {} if found is None else found
    pos = 0
    while pos + 8 <= len(data):
        size, name = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + size]
        found.setdefault(name.decode(), []).append(body)
        if name in (b'moov', b'trak', b'mdia', b'minf', b'stbl'):
            boxes(body, found)
        pos += size
    return found


class Models(unittest.TestCase):
    DOC = Document([Cue(1.0, 3.0, [Run('Hi ', RED, bold=True), Run('there', GREEN, changes=((2.0, BLUE),), italic=True, underline=True)],
                        Position(0.5, 0.8))], language='eng')

    # A cue is cut where its colours change.
    def test_slices(self):
        pieces = slices(self.DOC.cues[0])
        self.assertEqual([(a, b) for a, b, _ in pieces], [(1.0, 2.0), (2.0, 3.0)])
        self.assertEqual(pieces[1][2].runs[1].colour, BLUE)

    def test_ass(self):
        text = ass_text(self.DOC)
        self.assertIn('\\c&H0000FF&\\b1\\i0\\u0', text)
        self.assertIn('\\t(1000,1001,\\c&HFF0000&)', text)
        self.assertIn('\\an8\\pos(960,864)', text)
        self.assertNotIn('\\k', text)

    def test_webvtt_srt_ttml(self):
        vtt, srt, ttml = webvtt_text(self.DOC), srt_text(self.DOC), ttml_text(self.DOC)
        self.assertIn('::cue(.cFF0000) { color: #FF0000; }', vtt)
        self.assertEqual(vtt.count('-->'), 2)
        self.assertIn('<font color="#0000FF"><i><u>there</u></i></font>', srt)
        self.assertIn('<b>', srt)
        self.assertEqual(srt.count('-->'), 2)
        self.assertIn('<set begin="1.000s" end="2.000s" tts:color="#0000FF"/>', ttml)
        self.assertIn('tts:fontWeight="bold"', ttml)
        self.assertIn('tts:textDecoration="underline"', ttml)

    def test_special_characters_are_escaped(self):
        doc = Document([Cue(0, 1, [Run('a <b> & {c}\\d', RED)])])
        self.assertIn('&lt;b&gt; &amp;', webvtt_text(doc))
        self.assertIn('(c)', ass_text(doc))
        self.assertIn('&amp;', ttml_text(doc))

    # tx3g: samples per colour state with run records; overlapping cues stack top first; gaps are empty samples.
    def test_tx3g_samples_and_file(self):
        doc = Document([Cue(0.5, 2.0, [Run('LOW', RED)], Position(0.5, 0.8)), Cue(1.0, 3.0, [Run('UP', GREEN, bold=True)], Position(0.5, 0.1))])
        samples = tx3g_samples(doc)
        self.assertEqual([(s['start'], s['end']) for s in samples], [(0.5, 1.0), (1.0, 2.0), (2.0, 3.0)])
        self.assertEqual(samples[1]['text'], 'UP\nLOW')
        self.assertEqual(samples[1]['runs'][0][:3], (0, 2, 1))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.mp4'
            count = __import__('subtitle_writer').write_tx3g_mp4(path, doc)
            self.assertEqual(count, 4)  # a gap sample first, then three
            found = boxes(path.read_bytes())
            self.assertIn(b'sbtl', found['hdlr'][0])
            self.assertEqual(found['stsd'][0][12:16], b'tx3g')
            sizes = struct.unpack('>%dI' % count, found['stsz'][0][12:12 + 4 * count])
            self.assertEqual(sizes[0], 2)
            mdat = found['mdat'][0]
            self.assertEqual(len(mdat), sum(sizes))
            second = mdat[2:2 + sizes[1]]
            length = struct.unpack('>H', second[:2])[0]
            self.assertEqual(second[2:2 + length], b'LOW')
            self.assertIn(b'styl', second)
            self.assertIn(b'tbox', second)
            # The .mov name gives the QuickTime brand.
            mov = Path(folder) / 'a.mov'
            write_tx3g_mp4(mov, doc)
            self.assertEqual(mov.read_bytes()[8:12], b'qt  ')

    # A font size over 255 (or a huge picture) is clamped, never a crash (D-452).
    def test_huge_sizes_are_clamped_not_a_crash(self):
        doc = Document([Cue(0, 1, [Run('Big', RED)], Position(0.5, 0.9), font_size=5000)], width=70000, height=70000, font_size=9000)
        with tempfile.TemporaryDirectory() as folder:
            self.assertGreater(write_tx3g_mp4(Path(folder) / 'a.mp4', doc), 0)

    def test_nothing_to_write_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                write_tx3g_mp4(Path(folder) / 'a.mp4', Document([]))


if __name__ == '__main__':
    unittest.main()
