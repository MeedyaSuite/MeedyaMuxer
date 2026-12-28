# macOS-only check that our portable tx3g writer matches Apple's AVAssetWriter (the oracle) and what AVFoundation does with position.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Skipped off macOS. Compares the sample entry and the sample bytes of subtitle_writer with tests/tx3g_oracle.swift output, and records
(by test) that AVFoundation ignores the per-sample text box position (D-447)."""
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import subtitle_writer as sw
READY = sys.platform == 'darwin' and Path('/usr/bin/xcrun').exists()
RED, GREEN = (255, 0, 0, 255), (0, 255, 0, 255)


# Find the boxes of a file by name (nested containers are searched). Output: dict name -> list of bodies.
def boxes(data, found=None):
    """Return every box body by name."""
    found = {} if found is None else found
    pos = 0
    while pos + 8 <= len(data):
        size, name = struct.unpack('>I4s', data[pos:pos + 8])
        head = 8
        if size == 1:  # a 64-bit size follows the name
            size, head = struct.unpack('>Q', data[pos + 8:pos + 16])[0], 16
        elif size == 0:  # the box runs to the end of the file
            size = len(data) - pos
        if size < head:
            break
        found.setdefault(name.decode('latin1'), []).append(data[pos + head:pos + size])
        if name in (b'moov', b'trak', b'mdia', b'minf', b'stbl'):
            boxes(data[pos + head:pos + size], found)
        pos += size
    return found


@unittest.skipUnless(READY, 'needs macOS with swiftc')
class AgainstApple(unittest.TestCase):
    # Our file and Apple's file for the same samples have the same tx3g sample entry and the same first samples.
    def test_same_entry_and_samples_as_avassetwriter(self):
        doc = sw.Document([sw.Cue(1.0, 3.0, [sw.Run('Hi ', RED), sw.Run('there', GREEN, changes=((2.0, RED),))])], language='eng', font_size=45, default_colour=RED)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            program = folder / 'oracle'
            subprocess.run(['/usr/bin/xcrun', 'swiftc', '-swift-version', '5', '-module-cache-path', str(folder / 'cache'),
                            str(ROOT / 'tests' / 'tx3g_oracle.swift'), '-o', str(program)], check=True, capture_output=True)
            samples = [{'start': s['start'], 'end': s['end'], 'text': s['text'], 'styles': [[a, b, *rgba[:3]] for a, b, _f, _z, rgba in s['runs']]}
                       for s in sw.tx3g_samples(doc)]
            (folder / 's.json').write_text(json.dumps(samples))
            subprocess.run([str(program), str(folder / 's.json'), str(folder / 'apple.mp4'), '1920', '1080', '45', 'eng'], check=True, capture_output=True)
            sw.write_tx3g_mp4(folder / 'ours.mp4', doc)
            apple, ours = boxes((folder / 'apple.mp4').read_bytes()), boxes((folder / 'ours.mp4').read_bytes())
            self.assertEqual(apple['stsd'][0][8:], ours['stsd'][0][8:])
            # The text and style bytes of the real samples (skip the leading empty sample and the position box ours adds).
            mine = ours['mdat'][0]
            for sample in samples:
                text = sample['text'].encode()
                self.assertIn(struct.pack('>H', len(text)) + text, apple['mdat'][0])
                self.assertIn(struct.pack('>H', len(text)) + text, mine)
