# Reproduce and check the review findings of #183 (R13): joins across picture shapes, television recordings, the
# raw-packet sidecar. One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import remux_helper as worker

READY = bool(shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge'))


def ffmpeg(*arguments):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', *map(str, arguments)], check=True)


def clip(path, sar, audio=('-c:a', 'aac'), size='720x576', extra=()):
    ffmpeg('-f', 'lavfi', '-i', f'testsrc=s={size}:r=25:d=2', '-f', 'lavfi', '-i', 'sine=f=440:d=2:r=48000',
           '-c:v', 'libx264', '-bf', '2', '-vf', f'setsar={sar}', *audio, *extra, path)
    return path


@unittest.skipUnless(READY, 'FFmpeg and MKVToolNix are needed')
class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def job(self, sources, name, function=None, **more):
        job = {'sources': [str(s) for s in sources], 'destination': str(self.folder / name), **more}
        out, failed = io.StringIO(), None
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', out), \
                patch.object(worker, 'report_failure') as report:
            try:
                (function or worker.run_join_job)(job)
            except SystemExit:
                failed = str(report.call_args.args[1])
        return out.getvalue(), failed

    def test_s1_sound_a_transport_stream_cannot_hold_is_refused_not_dropped(self):
        for label, extension, audio in (('pcm', '.mov', ('-c:a', 'pcm_s16le')), ('alac', '.mov', ('-c:a', 'alac')),
                                        ('flac', '.mkv', ('-c:a', 'flac'))):
            first = clip(self.folder / f's1-{label}-43{extension}', '16/15', audio)
            second = clip(self.folder / f's1-{label}-169{extension}', '64/45', audio)
            for output in ('.mp4', '.mov'):
                with self.subTest(sound=label, output=output):
                    name = f's1-{label}{output}'
                    text, failed = self.job([first, second], name)
                    self.assertTrue(failed and 'transport stream' in failed, (failed, text))
                    self.assertFalse((self.folder / name).exists())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.meedya')], [])

    def test_s1_sound_a_transport_stream_holds_still_joins(self):
        first, second = (clip(self.folder / f's1-aac-{n}.mp4', sar) for n, sar in ((43, '16/15'), (169, '64/45')))
        text, failed = self.job([first, second], 's1-aac.mp4')
        self.assertIsNone(failed, text)
        streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type',
                                             '-of', 'json', str(self.folder / 's1-aac.mp4')],
                                            capture_output=True, text=True).stdout)['streams']
        self.assertEqual([s['codec_type'] for s in streams], ['video', 'audio'])


if __name__ == '__main__':
    unittest.main()
