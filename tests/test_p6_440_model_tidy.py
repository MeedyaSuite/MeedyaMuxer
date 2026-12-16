# Issue #440 P6 clean-ups in properties_model: scan groups that share a heading, and codec_text with a list. Copyright © 2026 MWBM Partners. All rights reserved.

"""Two scan groups with unusual names must both survive under the one generic heading, and codec_text must treat a list
like a tuple."""
# json reads the stored FFprobe and MediaInfo fixtures.
import json
# Path builds file paths.
from pathlib import Path
# sys.path is extended so src/ can be imported.
import sys
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# properties_model is the code under test.
import properties_model as model

# The stored HDR10 case.
CASE = ROOT / 'tests' / 'fixtures' / 'properties' / 'mkv_hdr10'


# Tests for the tidy-ups.
class ModelTidy(unittest.TestCase):
    # Two differently named scan groups for stream 0 both end up under 'Measured across the whole file'.
    def test_two_unusual_scan_groups_both_kept(self):
        # One scan document with two sections for stream 0, each with its own odd group name.
        scan = [{'stage': 'scan', 'sections': [
            {'streamIndex': 0, 'group': 'Alpha group', 'facts': [{'id': 'scan.a', 'label': 'Fact A', 'value': '1'}]},
            {'streamIndex': 0, 'group': 'Beta group', 'facts': [{'id': 'scan.b', 'label': 'Fact B', 'value': '2'}]}]}]
        # The stored tool outputs.
        ffprobe = json.loads((CASE / 'ffprobe.json').read_text(encoding='utf-8'))
        # MediaInfo's output.
        mediainfo = json.loads((CASE / 'mediainfo.json').read_text(encoding='utf-8'))
        # Build with the scan results.
        built = model.build_model(ffprobe=ffprobe, mediainfo=mediainfo, scan=scan)
        # Stream 0's section.
        stream = next(s for s in built['sections'] if s['id'] == 'stream:0')
        # The generic group.
        group = next(g for g in stream['groups'] if g['title'] == 'Measured across the whole file')
        # Both labels are there.
        self.assertEqual({'Fact A', 'Fact B'} <= {f['label'] for f in group['facts']}, True)

    # A list is read like a tuple.
    def test_codec_text_list(self):
        # The same pair as a tuple and as a list.
        self.assertEqual(model.codec_text(['TrueHD', 'Dolby TrueHD + Dolby Atmos']), model.codec_text(('TrueHD', 'Dolby TrueHD + Dolby Atmos')))


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
