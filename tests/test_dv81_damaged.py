# A damaged Dolby Vision 7 file must stop the 7 to 8.1 change in plain words and save nothing (#582, D-429).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""What these tests prove, in plain words.

When dovi_tool fails on the per-picture data (it may even crash), the person is told in plain words that the data may be
damaged and that nothing was saved, and the job stops. The first case uses a stand-in tool and needs nothing installed. The
second uses the real dovi_tool and a clip whose data is cut short halfway (skipped when dovi_tool, FFmpeg or x265 is absent)."""
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hdr_metadata as hdr
import remux_helper as worker
from test_dv81_worker import READY, REAL_DOVI, make_profile_7_clip, ops, unit
from test_hdr_metadata import build_mp4, nal


class StandInTool(unittest.TestCase):
    def test_a_crashing_tool_gives_a_plain_message_that_says_nothing_was_saved(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            fake = folder / 'dovi_tool'
            fake.write_text('#!%s\nimport sys\nsys.stderr.write("thread main panicked at rpu_data_mapping.rs")\nsys.exit(101)\n'
                            % sys.executable)
            fake.chmod(0o755)
            path = folder / 'p7.mp4'
            build_mp4(path, [hdr.join_nals([nal(1, b'\x01'), unit('mel_orig.bin')], 4) for _ in range(5)])
            work = folder / 'work'
            work.mkdir()
            with self.assertRaises(RuntimeError) as caught:
                worker.convert_rpus_to_81(path, hdr.read_video_track(path), 5, ops(), {}, None, str(fake), work, lambda _: None)
        text = str(caught.exception)
        self.assertIn('may be damaged', text)
        self.assertIn('Nothing was saved', text)
        self.assertIn('status 101', text)


@unittest.skipUnless(READY, 'FFmpeg with x265 and the real dovi_tool are needed')
class RealToolDamagedData(unittest.TestCase):
    def test_data_cut_short_halfway_stops_the_job_and_saves_nothing(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            clip = make_profile_7_clip(folder, 'mel_orig.bin')
            layout = hdr.read_video_track(clip)
            size = layout['length_size']
            damaged = folder / 'damaged.mp4'

            def cut(k, sample):
                # From the fourth picture on, the Dolby Vision data unit loses its last bytes.
                if k < 3:
                    return sample
                return hdr.join_nals([n[:-6] if hdr.nal_type(n) == 62 else n for n in hdr.split_nals(sample, size)], size)

            hdr.rewrite_mp4_samples(clip, damaged, cut, hdr.dovi_record(7, 5, 6, rpu=True, el=True, bl=True))
            output = folder / 'out.mp4'
            with unittest.mock.patch.dict(os.environ, {'MEEDYA_DOVI_TOOL': REAL_DOVI}):
                with self.assertRaises(RuntimeError) as caught:
                    worker.remux(damaged, output, lambda _: None, hdr_conversions={0: ops()})
            self.assertIn('Nothing was saved', str(caught.exception))
            self.assertIn('may be damaged', str(caught.exception))
            self.assertFalse(output.exists())
            self.assertEqual([p.name for p in folder.iterdir() if p.name.startswith('.meedya-')], [])


if __name__ == '__main__':
    unittest.main()
