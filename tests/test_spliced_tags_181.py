# Channel name on recordings of two picture shapes put end to end (#181 point 5).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# json decodes ffprobe's JSON output.
import json
# shutil.which finds ffmpeg and ffprobe on the search path.
import shutil
# subprocess runs ffprobe.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixtures that make television-style transport stream recordings.
import broadcast_fixtures as fixtures
# The main worker module (copy_plain).
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


# Protects the channel name (service name and provider) of a recording made by joining two parts of different picture
# shape: a plain copy must keep the original's name, not the "FFmpeg" placeholder FFmpeg writes when it rewraps
# (#181 point 5). A failure means a person's recordings lose the channel they were taken from. Skipped without FFmpeg.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SplicedChannelTests(unittest.TestCase):
    # Scenario: two 3 second parts (4:3 and 16:9) carrying service_name "My Channel", joined and copied to MKV.
    # Failure: the output's tags show FFmpeg's placeholder instead of My Channel / My Provider.
    def test_the_channel_name_is_the_originals_not_ffmpegs_placeholder(self):
        # Scratch folder, removed at the end.
        with tempfile.TemporaryDirectory() as holder:
            # The scratch folder as a Path.
            folder = Path(holder)
            # The two part files.
            parts = []
            # One part per shape.
            for aspect in ('4:3', '16:9'):
                # Name the part by the first character of the aspect ("4" or "1").
                part = folder / f'{aspect[0:1]}.ts'
                # Make an MPEG-2 plus AC-3 transport stream with channel name and provider metadata.
                fixtures.ffmpeg(*fixtures.picture(3), *fixtures.tone(440, 3), '-map', '0', '-map', '1', '-c:v',
                                'mpeg2video', '-aspect', aspect, '-c:a', 'ac3', '-metadata', 'service_name=My Channel',
                                '-metadata', 'service_provider=My Provider', '-f', 'mpegts', str(part))
                # Keep it.
                parts.append(part)
            # Path of the glued recording.
            source = folder / 'spliced.ts'
            # Put the two parts end to end.
            fixtures.join_files(parts[0], parts[1], source)
            # Path of the copy.
            out = folder / 'result.mkv'
            # Plain copy to MKV, ignoring progress messages.
            worker.copy_plain(source, out, lambda line: None)
            # Ask ffprobe for the file-level and programme-level tags as JSON.
            shown = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags:program_tags', '-of', 'json',
                                    str(out)], capture_output=True, text=True).stdout
            # Merge the tags of the format and of every programme into one dictionary with lower-case keys.
            tags = {key.lower(): value for item in [json.loads(shown)['format']] + json.loads(shown).get('programs', [])
                    for key, value in item.get('tags', {}).items()}
            # The channel name must be the original; the tags are shown if not.
            self.assertEqual(tags.get('service_name'), 'My Channel', tags)
            # The provider must not be FFmpeg's default placeholder value "FFmpeg".
            self.assertNotEqual(tags.get('service_provider'), 'FFmpeg')


# Run the tests when this file is started directly.
if __name__ == '__main__':
    # Hand over to unittest's runner.
    unittest.main()
