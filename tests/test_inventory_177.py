# Check that the after-copy comparison does not refuse ordinary files without a way to approve (#177 point 2).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only. Real FFmpeg; the approval is the one the app's dialog sends with the job."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
V = ('-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2')
A = ('-f', 'lavfi', '-i', 'sine=d=2:sample_rate=48000')


def make(path, *arguments):
    subprocess.run(('ffmpeg', '-v', 'error', '-nostdin', '-y', *arguments, str(path)), check=True)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ApprovedInventoryLosses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name)
        make(cls.folder / 'old.avi', *V, *A, '-c:v', 'mpeg4', '-c:a', 'libmp3lame', '-metadata', 'title=Home video')
        make(cls.folder / 'dl.webm', *V, *A, '-c:v', 'libvpx-vp9', '-c:a', 'libopus', '-metadata:s:a:0',
             'title=Commentary', '-metadata', 'PURL=https://example.invalid/x')
        make(cls.folder / 'multi.ts', *V, *A, *V, '-map', '0', '-map', '1', '-map', '2', '-c:v', 'mpeg2video',
             '-c:a', 'ac3', '-program', 'title=One:program_num=1:st=0:st=1', '-program',
             'title=Two:program_num=2:st=2', '-f', 'mpegts')

    def setUp(self):
        self.addCleanup(worker.detail_approval.update, accepted=set(), confirm=None)
        worker.detail_approval.update(accepted=set(), confirm=None)

    def copy(self, name, extension, approved=()):
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out{extension}'
        worker.detail_approval.update(accepted=set(approved), confirm=None)
        lines = []
        worker.copy_plain(self.folder / name, output, lines.append)
        return output, lines

    def inspect(self, name):
        return worker.queue_inspection(worker.probe(self.folder / name), self.folder / name)['detailLoss']

    def test_the_encoder_tag_of_an_avi_and_the_page_address_of_a_download_are_not_losses(self):
        for extension in ('.mp4', '.mov'):
            self.copy('old.avi', extension)
        self.assertNotIn('file tag', ' '.join(self.inspect('old.avi').get('MP4', [])))
        output, _ = self.copy('dl.webm', '.mp4', self.inspect('dl.webm')['MP4'])
        self.assertTrue(output.exists())

    def test_a_titled_track_is_predicted_and_the_offered_approval_carries_the_copy(self):
        predicted = self.inspect('dl.webm')['MP4']
        self.assertIn('audio track 2: title', predicted)
        self.assertIn(worker.INVENTORY_CLASS, predicted)
        with self.assertRaises(RuntimeError) as caught:
            self.copy('dl.webm', '.mp4')
        self.assertIn('Nothing was saved', str(caught.exception))
        output, lines = self.copy('dl.webm', '.mp4', predicted)
        self.assertTrue(output.exists())
        self.assertTrue(any('Not kept, as agreed' in line and 'title' in line for line in lines), lines)

    def test_a_file_with_two_programmes_can_be_copied_with_its_approval(self):
        predicted = self.inspect('multi.ts')
        for container in ('MKV', 'MP4', 'MOV'):
            with self.subTest(container=container):
                self.assertTrue(any('programmes' in item for item in predicted[container]), predicted)
                with self.assertRaises(RuntimeError):
                    self.copy('multi.ts', f'.{container.lower()}')
                output, _ = self.copy('multi.ts', f'.{container.lower()}', predicted[container])
                self.assertTrue(output.exists())

    def test_the_class_never_approves_a_loss_of_the_videos_own_messages(self):
        worker.detail_approval.update(accepted={worker.INVENTORY_CLASS}, confirm=None)
        worker.agree_to_losses(['audio track 2: title (x)'], lambda line: None, 'advice', inventory=True)
        with self.assertRaises(RuntimeError):
            worker.agree_to_losses(['video track 1: the SEI messages inside the video (such as captions)'],
                                   lambda line: None, 'advice', inventory=True)

    def test_a_join_with_a_different_number_of_video_tracks_names_it(self):
        one, two = {'streams': [{'codec_type': 'video', 'index': 0}], 'format': {}}, {'streams': [], 'format': {}}
        with unittest.mock.patch.object(worker, 'probe', return_value=two):
            self.assertTrue(worker.join_inventory_check(Path('a'), one, Path('b')))

    def test_software_tags_are_not_listed_by_the_comparison(self):
        pair = [({'codec_type': 'video'}, {'codec_type': 'video'}, 1)]
        before, after = {'format': {'tags': {'ISFT': 'Lavf'}}}, {'format': {'tags': {}}}
        self.assertEqual(inventory.losses(pair, before, after, lambda item: item.get('tags', {})), [])


if __name__ == '__main__':
    unittest.main()
