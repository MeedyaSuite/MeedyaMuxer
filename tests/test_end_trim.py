# A remux into MP4 or MOV keeps the end trim of a sound track, or says that it could not (#365, D-201).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg's MP4 writer drops the end trim (end padding) of AC-3 sound in a stream copy, on FFmpeg 9.0.2 and 9.1 alike.
FFmpeg 9.1's own AC-3 encoder now marks one at the end of every track, so this became common. The remux writes the
source's edit list for such a track back into the copy and checks it, or says in the Run Log that it could not."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import media_fixtures as media
import remux_helper as worker


def played_samples(path, number=0):
    text = media.run(media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-count_frames', '-select_streams',
                     f'a:{number}', '-show_entries', 'frame=nb_samples', '-of', 'csv', path).decode()
    return sum(int(line.split(',')[1]) for line in text.splitlines() if line.startswith('frame,'))


AC3 = {'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3', 'sample_rate': '48000'}
PLANNED = [({'index': 0, 'codec_type': 'video'}, None, None), (AC3, None, None)]


class DecisionTests(unittest.TestCase):
    """restore_end_trim with made-up paddings: no media tools."""

    def run_it(self, source, before, after, carried=None):
        said = []
        paddings = {'source': before, 'copy': after}
        with patch.object(worker, 'last_end_padding', lambda path, index: ('ac3', paddings[Path(path).stem])), \
                patch.object(worker, 'carry_hidden_pictures', side_effect=carried) as carry, \
                patch.object(worker, 'verify_hidden_pictures') as verify, \
                patch.object(worker, 'track_ids_of', lambda path, mapping: {1: 1}):
            worker.restore_end_trims(Path(f'{source}'), Path('copy.mp4'), PLANNED, said.append)
        return said, carry, verify

    def test_nothing_lost_is_nothing_said_or_changed(self):
        said, carry, verify = self.run_it('source.mp4', 1280, 1280)
        self.assertEqual(said, [])
        carry.assert_not_called()

    def test_a_track_of_another_codec_in_the_copy_is_left_alone(self):
        said = []
        with patch.object(worker, 'last_end_padding',
                          lambda path, index: (('ac3', 1280) if Path(path).stem == 'source' else ('aac', 0))), \
                patch.object(worker, 'carry_hidden_pictures') as carry:
            worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, said.append)
        self.assertEqual(said, [])
        carry.assert_not_called()

    def test_a_file_that_cannot_be_looked_at_does_not_stop_the_remux(self):
        said = []
        with patch.object(worker, 'last_end_padding', side_effect=RuntimeError('ffprobe exited')):
            worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, said.append)
        self.assertEqual(said, [])

    def test_a_lost_end_trim_of_an_mp4_source_is_written_back_and_checked(self):
        said, carry, verify = self.run_it('source.mp4', 1280, 0)
        carry.assert_called_once()
        self.assertEqual(carry.call_args.args[2], {1: 1})
        verify.assert_called_once()
        self.assertIn('1280 samples, about 27 ms', said[0])
        self.assertIn('written back and checked', said[0])

    def test_a_source_that_is_not_mp4_is_not_examined_at_all(self):
        said, carry, verify = self.run_it('source.mkv', 1280, 0)
        self.assertEqual(said, [])
        carry.assert_not_called()

    def test_an_edit_list_that_cannot_be_carried_is_reported_not_refused(self):
        def refuse(*arguments):
            raise worker.NotCarried('nope')
        said, _, verify = self.run_it('source.mp4', 1280, 0, refuse)
        self.assertIn('could not be written back', said[0])
        verify.assert_not_called()

    def test_a_failed_check_of_the_written_edit_list_stops_the_job(self):
        with patch.object(worker, 'last_end_padding', lambda path, index: ('ac3', 1280 if Path(path).stem == 'source' else 0)), \
                patch.object(worker, 'carry_hidden_pictures'), patch.object(worker, 'track_ids_of', lambda *a: {1: 1}), \
                patch.object(worker, 'verify_hidden_pictures', side_effect=RuntimeError('does not match')):
            with self.assertRaisesRegex(RuntimeError, 'does not match'):
                worker.restore_end_trims(Path('source.mp4'), Path('copy.mp4'), PLANNED, lambda text: None)


@unittest.skipUnless(media.FFMPEG and media.has_encoder('libx264'), 'needs FFmpeg with x264')
class RemuxTests(unittest.TestCase):
    def test_a_remuxed_ac3_track_plays_exactly_what_the_source_plays(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            for seconds in (4, 3.99, 2.5):
                with self.subTest(seconds=seconds):
                    source = media.make_clip(folder / f'ac3-{seconds}.mp4', media.H264, 3, seconds=4, codec='ac3',
                                             sound_seconds=seconds)
                    for extension in ('.mp4', '.mov'):
                        output = folder / f'out-{seconds}{extension}'
                        said = io.StringIO()
                        with contextlib.redirect_stdout(said):
                            worker.remux(source, output, lambda text: print(text))
                        self.assertEqual(played_samples(output), played_samples(source), said.getvalue())
                        if media.ffmpeg_version() and media.ffmpeg_version() >= (9, 1):
                            # 9.1's AC-3 encoder marks an end trim, which FFmpeg's copy drops: it must have been said.
                            self.assertIn('written back and checked', said.getvalue())
                        self.assertEqual(
                            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', output, '-map', '0:a', '-f', 'md5', '-'),
                            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', source, '-map', '0:a', '-f', 'md5', '-'))


if __name__ == '__main__':
    unittest.main()
