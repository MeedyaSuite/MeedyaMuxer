# Channel name on recordings of two picture shapes put end to end (#181 point 5).
# Copyright © 2026 MWBM Partners. All rights reserved.
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SplicedChannelTests(unittest.TestCase):
    def test_the_channel_name_is_the_originals_not_ffmpegs_placeholder(self):
        with tempfile.TemporaryDirectory() as holder:
            folder = Path(holder)
            parts = []
            for aspect in ('4:3', '16:9'):
                part = folder / f'{aspect[0:1]}.ts'
                fixtures.ffmpeg(*fixtures.picture(3), *fixtures.tone(440, 3), '-map', '0', '-map', '1', '-c:v',
                                'mpeg2video', '-aspect', aspect, '-c:a', 'ac3', '-metadata', 'service_name=My Channel',
                                '-metadata', 'service_provider=My Provider', '-f', 'mpegts', str(part))
                parts.append(part)
            source = folder / 'spliced.ts'
            fixtures.join_files(parts[0], parts[1], source)
            out = folder / 'result.mkv'
            worker.copy_plain(source, out, lambda line: None)
            shown = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags:program_tags', '-of', 'json',
                                    str(out)], capture_output=True, text=True).stdout
            tags = {key.lower(): value for item in [json.loads(shown)['format']] + json.loads(shown).get('programs', [])
                    for key, value in item.get('tags', {}).items()}
            self.assertEqual(tags.get('service_name'), 'My Channel', tags)
            self.assertNotEqual(tags.get('service_provider'), 'FFmpeg')


if __name__ == '__main__':
    unittest.main()
