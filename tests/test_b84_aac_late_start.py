# Test for #522: an AAC copy of a late-starting track must not fail an MP4 job.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""A source whose sound starts 0.5 s after the picture, saved to MP4 with an AAC copy added (no re-encode): the job
succeeds and the new AAC track starts where the source's sound did, for each AAC encoder that is installed."""
from pathlib import Path
from unittest import mock
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import remux_helper as worker

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
# A loud tone for one second, so there is real sound to start late.
TONE = ('-f', 'lavfi', '-i', 'sine=frequency=440:duration=1:sample_rate=48000')
PICTURE = ('-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=25:duration=1')


@unittest.skipUnless(FFMPEG and FFPROBE, 'ffmpeg and ffprobe are needed')
class AacLateStartTests(unittest.TestCase):
    def test_an_aac_copy_of_a_late_track_keeps_its_start(self):
        # Count the encoders that really ran, so a machine with neither does not pass silently.
        ran = []
        with tempfile.TemporaryDirectory(prefix='b84-aac-') as folder:
            root = Path(folder)
            for extension in ('mkv', 'mp4'):
                source = root / f'late.{extension}'
                # Sound starts 0.5 s late (the input offset applies to the sound input only).
                subprocess.run([FFMPEG, '-v', 'error', '-y', *PICTURE, '-itsoffset', '0.5', *TONE, '-map', '0:v',
                                '-map', '1:a', '-c:v', 'mpeg4', '-ac', '2', '-c:a', 'ac3', '-b:a', '384k',
                                str(source)], check=True)
                for encoder in ('aac_at', 'libfdk_aac'):
                    with self.subTest(extension=extension, encoder=encoder):
                        # The output is always MP4, from either source container.
                        output = root / f'out-{encoder}-{extension}.mp4'
                        job = {'source': str(source), 'destination': str(output), 'subtitles': False,
                               'aac': True, 'audio_changes': True, 'titles': []}
                        # Ask for this encoder; skip when this machine cannot use it.
                        with mock.patch.dict('os.environ', {'MEEDYA_AAC_ENCODER': encoder}):
                            worker.available_aac_encoder.cache_clear()
                            try:
                                if worker.selected_aac_encoder()[1] != encoder:
                                    self.skipTest(f'{encoder} is not available here')
                            except RuntimeError as problem:
                                self.skipTest(f'no AAC encoder is available here: {problem}')
                            try:
                                worker.run_native_job(job, batch=True)
                            finally:
                                worker.available_aac_encoder.cache_clear()
                        ran.append(encoder)
                        sound = [s for s in worker.probe(output)['streams'] if s['codec_type'] == 'audio']
                        # The original track and the new AAC companion are both there.
                        self.assertEqual([s['codec_name'] for s in sound], ['ac3', 'aac'])
                        # The companion starts within 2 ms of the source's sound, and really is late.
                        self.assertLess(abs(float(sound[1]['start_time']) - float(sound[0]['start_time'])), 0.002)
                        self.assertGreater(float(sound[1]['start_time']), 0.4)
        self.assertTrue(ran, 'no AAC encoder could be tested')


if __name__ == '__main__':
    unittest.main()
