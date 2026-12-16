# The sing-along timed-text track as an Apple player reads it: option offered, exact colours per word, swap times, off means nothing (D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

Tx3gWriter.swift writes the timed-text track and tests/singalong_probe.swift reads it back through AVFoundation, the way an
Apple player does. The colours of every word and the time of every colour change must arrive exactly as the model says, the
track must be offered as a subtitle option, and switching it off must deliver nothing. The same track is also copied into an
MP4 and a MOV with ffmpeg `-c copy` and read again. NOT proved here: QuickTime Player, Apple TV and iOS (they were not run).
Needs a Mac with swiftc and ffmpeg; skipped otherwise."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import singalong as sg
import singalong_fixtures as fx
from test_singalong_model import fake_ocr

SWIFTC = '/usr/bin/xcrun'
FFMPEG = shutil.which('ffmpeg')
READY = sys.platform == 'darwin' and Path(SWIFTC).exists() and FFMPEG and shutil.which('clang')


# Compile a Swift file into a program. Input: source, program path, whether it is a library-style file. Output: the program path.
def swift(source, program):
    """Compile one Swift file with swiftc."""
    subprocess.run([SWIFTC, 'swiftc', '-swift-version', '5', '-module-cache-path', str(program.parent / 'cache'), str(source), '-o', str(program)],
                   check=True, capture_output=True)
    return program


# Read a file with the probe. Output: (options, cues on, cue count with the option off); cues are (time, text, {word: colour}).
def probe(program, path, seconds):
    """Return what AVFoundation delivers for the first subtitle option, on and off."""
    out = subprocess.run([str(program), str(path), str(seconds)], check=True, capture_output=True, text=True).stdout
    options, cues, off = [], [], None
    for line in out.splitlines():
        kind, *rest = line.split('\t')
        if kind == 'OPTION':
            options.append(rest)
        elif kind == 'ON':
            cues.append((float(rest[0]), rest[1], rest[2] if len(rest) > 2 else ''))
        elif kind == 'OFF':
            off = int(rest[0])
    return options, cues, off


@unittest.skipUnless(READY, 'needs a Mac with swiftc, clang and ffmpeg')
class Tx3gAsPlayersReadIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        folder = Path(cls.folder.name)
        cls.writer = swift(ROOT / 'src' / 'apple' / 'Tx3gWriter.swift', folder / 'Tx3gWriter')
        cls.probe = swift(ROOT / 'tests' / 'singalong_probe.swift', folder / 'singalong_probe')
        reader = sg.compile_reader(ROOT / 'src' / 'engine' / 'pgs_states.c', folder / 'pgs_states')
        data, _ = fx.sing_along_track([{'start': 0.2, 'widths': [120, 200, 90], 'step': 0.4, 'tail': 0.4}], offset=0.0)
        sup = folder / 'one.sup'
        sup.write_bytes(data)
        states = sg.read_states(reader, sup)
        cls.model = sg.build_model(states, fake_ocr(sg.clean_cues(states)))
        cls.samples = sg.tx3g_samples(cls.model)
        (folder / 'samples.json').write_text(json.dumps(cls.samples))
        cls.mp4 = folder / 'text.mp4'
        subprocess.run([str(cls.writer), str(folder / 'samples.json'), str(cls.mp4), '1920', '1080', '45', 'eng'], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    # The colour of every letter of a sample as the model says it, spaces left out (a space takes the track's default colour).
    def expected_letters(self, sample):
        colours = {}
        for first, last, r, g, b in sample['styles']:
            for n in range(first, last):
                colours[n] = '#%02X%02X%02X' % (r, g, b)
        return [(sample['text'][n], colours[n]) for n in sorted(colours) if sample['text'][n].strip()]

    # The colour of every letter as the player delivered it: runs are 'piece=#RRGGBB' separated by the double bar.
    def delivered_letters(self, runs):
        letters = []
        for run in runs.split('\u2016'):
            piece, colour = run.rsplit('=', 1)
            letters += [(ch, colour) for ch in piece if ch.strip()]
        return letters

    # The file offers one subtitle option of timed-text type, with the language; switching it off delivers nothing.
    def test_option_offered_and_off_delivers_nothing(self):
        options, cues, off = probe(self.probe, self.mp4, 3.5)
        self.assertTrue(options)
        self.assertEqual(options[0][1], '["tx3g"]')
        self.assertEqual(options[0][2], 'en')
        self.assertTrue(cues)
        self.assertEqual(off, 0)

    # Every sample arrives at its time with the exact colour of every word.
    def test_colours_and_swap_times_arrive_exactly(self):
        _, cues, _ = probe(self.probe, self.mp4, 3.5)
        for sample in self.samples:
            near = [c for c in cues if abs(c[0] - sample['start']) < 0.25 and c[1].replace('|', ' ') == sample['text'].replace('\n', ' ')]
            self.assertTrue(near, ('no cue at', sample['start']))
            self.assertEqual(self.delivered_letters(near[0][2]), self.expected_letters(sample), sample['start'])

    # The same track copied into an MP4 and a MOV with ffmpeg -c copy keeps the colours (MOV needs the tag said).
    def test_ffmpeg_copy_into_mp4_and_mov_keeps_the_colours(self):
        folder = Path(self.folder.name)
        video = folder / 'video.mp4'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=4:r=10', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video)],
                       check=True, capture_output=True)
        for extension in ('.mp4', '.mov'):
            out = folder / ('muxed' + extension)
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(video), '-i', str(self.mp4), '-map', '0:v', '-map', '1:s', '-c', 'copy',
                            '-tag:s:0', 'tx3g', str(out)], check=True, capture_output=True)
            options, cues, off = probe(self.probe, out, 3.5)
            self.assertTrue(options, extension)
            self.assertEqual(off, 0, extension)
            first = self.samples[0]
            near = [c for c in cues if abs(c[0] - first['start']) < 0.25]
            self.assertTrue(near, extension)
            self.assertEqual(self.delivered_letters(near[0][2]), self.expected_letters(first), extension)


if __name__ == '__main__':
    unittest.main()
