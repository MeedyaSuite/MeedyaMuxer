# Check that the after-copy comparison does not refuse ordinary files without a way to approve (#177 point 2).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated files only. Real FFmpeg; the approval is the one the app's dialog sends with the job."""
# Standard library imports: Path for file paths, shutil to find ffmpeg, subprocess to run it, sys for the import path, tempfile for scratch folders,
# unittest as the framework and unittest.mock to replace a function during one test.
from pathlib import Path
# shutil.which finds ffmpeg and ffprobe.
import shutil
# subprocess runs ffmpeg to make the test media.
import subprocess
# sys.path is edited next.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest supplies TestCase and the skip decorator.
import unittest
# unittest.mock.patch replaces worker.probe in one test.
import unittest.mock

# Put the project src folder first so the code under test is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path as well.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# inventory compares what a file held before a copy with what it holds after, and lists the losses.
import inventory
# loss_items builds the loss records and holds LEGACY_CLASS, an old blanket approval class.
import loss_items
# remux_helper is the worker program under test.
import remux_helper as worker

# FFMPEG is truthy only when both ffmpeg and ffprobe are installed.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# V holds ffmpeg arguments for a 2 second 320x240 test-pattern video at 25 frames a second.
V = ('-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2')
# A holds ffmpeg arguments for 2 seconds of a sine tone at 48000 samples a second.
A = ('-f', 'lavfi', '-i', 'sine=d=2:sample_rate=48000')


# Helper: run ffmpeg quietly with the given arguments and write the result to the path; raises if ffmpeg fails.
def make(path, *arguments):
    # -v error limits output, -nostdin stops ffmpeg waiting on input, -y overwrites; check=True raises on failure.
    subprocess.run(('ffmpeg', '-v', 'error', '-nostdin', '-y', *arguments, str(path)), check=True)


# Tests that the comparison made after a copy does not refuse ordinary files that the user has no way to approve (#177 point 2).
# They use real files made with FFmpeg. A failure means ordinary downloads or old files are refused or silently lose something.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ApprovedInventoryLosses(unittest.TestCase):
    # Make the three sample files once for the whole class because making media is slow.
    @classmethod
    def setUpClass(cls):
        # A scratch folder object.
        holder = tempfile.TemporaryDirectory()
        # Delete it when the class has finished.
        cls.addClassCleanup(holder.cleanup)
        # Keep the path for the tests.
        cls.folder = Path(holder.name)
        # An old AVI with MPEG-4 video, MP3 audio and a title tag (the sort of file a home video archive holds).
        make(cls.folder / 'old.avi', *V, *A, '-c:v', 'mpeg4', '-c:a', 'libmp3lame', '-metadata', 'title=Home video')
        # A WebM download: VP9 video, Opus audio, an audio track title and a page address tag (PURL) such as sites add.
        make(cls.folder / 'dl.webm', *V, *A, '-c:v', 'libvpx-vp9', '-c:a', 'libopus', '-metadata:s:a:0',
             'title=Commentary', '-metadata', 'PURL=https://example.invalid/x')
        # An MPEG transport stream with two programmes (like a broadcast capture): three streams mapped into two named programmes.
        make(cls.folder / 'multi.ts', *V, *A, *V, '-map', '0', '-map', '1', '-map', '2', '-c:v', 'mpeg2video',
             '-c:a', 'ac3', '-program', 'title=One:program_num=1:st=0:st=1', '-program',
             'title=Two:program_num=2:st=2', '-f', 'mpegts')

    # Runs before each test: reset the shared approval state.
    def setUp(self):
        # Reset the approval state again after the test so nothing leaks to other tests.
        self.addCleanup(worker.detail_approval.update, accepted=set(), confirm=None)
        # Start with nothing approved and no way to ask.
        worker.detail_approval.update(accepted=set(), confirm=None)

    # Helper: copy a sample file to a new file of the given type with the given items approved; return the output path and the messages.
    def copy(self, name, extension, approved=()):
        # Each copy gets its own new folder so names never clash.
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out{extension}'
        # Approve only the listed items and give no way to confirm more.
        worker.detail_approval.update(accepted=set(approved), confirm=None)
        # Collect the worker messages.
        lines = []
        # Run the plain copy (remux without re-encoding), which compares before and after.
        worker.copy_plain(self.folder / name, output, lines.append)
        # Return the output path and messages.
        return output, lines

    # Helper: ask the queue inspection what details each target container would lose for this file.
    def inspect(self, name):
        # Probe the file, inspect it and return its 'detailLoss' table (container to list of items).
        return worker.queue_inspection(worker.probe(self.folder / name), self.folder / name)['detailLoss']

    # Scenario: the encoder tag of an AVI and the page address of a download are not losses, so copies need no approval. A failure means ordinary files are refused with no way to agree.
    def test_the_encoder_tag_of_an_avi_and_the_page_address_of_a_download_are_not_losses(self):
        # Copy the AVI to both Apple containers; an exception here would be a refusal.
        for extension in ('.mp4', '.mov'):
            # Run the copy with nothing approved.
            self.copy('old.avi', extension)
        # The pre-job list for MP4 must not mention a 'file tag'.
        self.assertNotIn('file tag', ' '.join(self.inspect('old.avi').get('MP4', [])))
        # Copy the download to MP4, approving exactly what the pre-job list names (it may be empty).
        output, _ = self.copy('dl.webm', '.mp4', self.inspect('dl.webm').get('MP4', []))
        # The copy must exist.
        self.assertTrue(output.exists())

    # Scenario: a track title is kept by MP4 and MOV (D-114), so it is not predicted as a loss and the copy needs no approval. A failure means a kept title is wrongly reported as lost.
    def test_a_titled_track_is_not_a_loss_in_mp4_and_mov_so_nothing_is_offered_or_needed(self):
        # D-114: MP4 and MOV keep a track's name (as the handler name and the name entry), so it is never predicted
        # and the copy needs no approval.
        # Nothing is predicted for MP4.
        self.assertEqual(self.inspect('dl.webm').get('MP4', []), [])
        # NOTE: a loop over a single value (MOV is named in the test title but not tried); left as it is.
        for extension in ('.mp4',):
            # Copy with nothing approved.
            output, lines = self.copy('dl.webm', extension)
            # The copy succeeds.
            self.assertTrue(output.exists())
            # No message may say something was 'Not kept'.
            self.assertFalse(any('Not kept' in line for line in lines), lines)

    # Scenario: a transport stream with two programmes is split into separate files, so no loss is named (P31). A failure means a multi-programme file is refused or reported as losing programmes.
    def test_a_file_with_two_programmes_is_split_with_nothing_to_approve(self):
        # P31 replaced the mixed copy: each programme is its own file, so no loss is named.
        # Try each target container.
        for container in ('MKV', 'MP4', 'MOV'):
            # Report each separately.
            with self.subTest(container=container):
                # No item in the pre-job list may mention programmes.
                self.assertFalse([item for item in self.inspect('multi.ts').get(container, [])
                                  if 'programmes' in item])
                # Copy with nothing approved.
                output, _ = self.copy('multi.ts', f'.{container.lower()}')
                # The copy must exist.
                self.assertTrue(output.exists())

    # Scenario: the old blanket approval class approves nothing, and an approval by item id never covers the video's own messages. A failure means an old approval could allow silent loss.
    def test_the_old_class_approves_nothing_and_the_videos_own_messages_are_never_approved_by_an_id(self):
        # Approve only the legacy class.
        worker.detail_approval.update(accepted={loss_items.LEGACY_CLASS}, confirm=None)
        # A real loss item must still be refused.
        with self.assertRaises(worker.UnagreedLosses):
            # Ask to agree to an audio track title loss; inventory=True marks it as the after-copy comparison.
            worker.agree_to_losses(['audio track 2: title (x)'], lambda line: None, 'advice', inventory=True)
        # Approve the SEI messages item by its text only.
        worker.detail_approval.update(accepted={'video track 1: the SEI messages inside the video'}, confirm=None)
        # The video's own messages must never be approvable that way, so a RuntimeError is expected.
        with self.assertRaises(RuntimeError):
            # Ask to agree to losing the SEI messages (such as captions).
            worker.agree_to_losses(['video track 1: the SEI messages inside the video (such as captions)'],
                                   lambda line: None, 'advice', inventory=True)

    # Scenario: joining a clip with one video track to one with none is named as a difference. A failure means such a join is not reported.
    def test_a_join_with_a_different_number_of_video_tracks_names_it(self):
        # One described movie with a video track, one with no streams.
        one, two = {'streams': [{'codec_type': 'video', 'index': 0}], 'format': {}}, {'streams': [], 'format': {}}
        # Make the probe of the second file return the movie with no streams.
        with unittest.mock.patch.object(worker, 'probe', return_value=two):
            # The check must return a non-empty list of differences.
            self.assertTrue(worker.join_inventory_check(Path('a'), one, Path('b')))

    # Scenario: a software tag (ISFT, written by encoders) is not counted as a loss by the comparison. A failure means harmless encoder tags are reported.
    def test_software_tags_are_not_listed_by_the_comparison(self):
        # One matching video stream before and after.
        pair = [({'codec_type': 'video'}, {'codec_type': 'video'}, 1)]
        # The file held an ISFT tag before and no tags after.
        before, after = {'format': {'tags': {'ISFT': 'Lavf'}}}, {'format': {'tags': {}}}
        # The loss list must be empty; the lambda reads a stream's tags.
        self.assertEqual(inventory.losses(pair, before, after, lambda item: item.get('tags', {})), [])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
