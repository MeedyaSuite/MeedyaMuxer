# Check that MP4 and MOV clips with text subtitles (mov_text) can be joined (run plan P16, #48, D-079).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Joining carries MP4 text subtitles as plain text: MKV cannot hold them as they are. These tests generate small
MP4 and MOV clips with two cues each (one with italic text), join them whole and trimmed into MKV, MP4 and MOV,
and read the cues back with FFmpeg. Everything is generated in a temporary folder; nothing is played."""
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker


@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'),
                     'FFmpeg with x264 and MKVToolNix are needed')
class MovTextJoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {}
        for extension in ('mp4', 'mov'):
            clips = []
            for number in range(2):
                base = media.make_clip(cls.folder / f'base-{extension}-{number}.{extension}', media.H264, number)
                cues = cls.folder / f'cues-{extension}-{number}.srt'
                cues.write_text(f'1\n00:00:00,200 --> 00:00:00,900\nhello {number} <i>one</i>\n\n'
                                f'2\n00:00:01,100 --> 00:00:01,700\nsecond {number}\n\n', encoding='utf-8')
                clip = cls.folder / f'clip-{extension}-{number}.{extension}'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-i', cues, '-map', '0', '-map',
                          '1', '-c', 'copy', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', clip)
                clips.append(clip)
            cls.clips[extension] = clips

    def job(self, extension, destination, trims=None, accept=True):
        output = self.folder / f'joined-{extension}-{trims is not None}.{destination}'
        job = {'sources': list(map(str, self.clips[extension])), 'destination': str(output)}
        if accept:
            job['acceptDetailLoss'] = True
        if trims:
            job['trims'] = trims
        return job, output

    def join(self, extension, destination, trims=None):
        job, output = self.job(extension, destination, trims)
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        return output

    def cues(self, output):
        movie = worker.join_probe(output)
        [text] = [t for t in movie['streams'] if t['codec_type'] == 'subtitle']
        self.assertEqual(text['tags']['language'], 'eng')
        self.assertEqual(text['codec_name'], 'mov_text' if output.suffix != '.mkv' else 'subrip')
        return worker.text_track_cues(output, text['index'])

    def test_whole_clips_join_with_their_text_in_every_output(self):
        for extension in self.clips:
            for destination in ('mkv', 'mp4', 'mov'):
                with self.subTest(source=extension, output=destination):
                    cues = self.cues(self.join(extension, destination))
                    self.assertEqual([words for _, _, words in cues],
                                     ['hello 0 <i>one</i>', 'second 0', 'hello 1 <i>one</i>', 'second 1'])
                    for (start, end, _), wanted in zip(cues, (0.2, 1.1, 4.2, 5.1)):
                        self.assertAlmostEqual(start / 1000, wanted, delta=0.1)
                        self.assertGreater(end, start)

    def test_trimmed_clips_join_with_the_cues_that_remain(self):
        for extension in self.clips:
            for destination in ('mkv', 'mp4', 'mov'):
                with self.subTest(source=extension, output=destination):
                    cues = self.cues(self.join(extension, destination, [{'start': '1', 'end': '3'}] * 2))
                    # Each section is 2 s long and keeps the second cue only, 0.1 s into the section.
                    self.assertEqual([words for _, _, words in cues], ['second 0', 'second 1'])
                    for (start, _, _), wanted in zip(cues, (0.1, 2.1)):
                        self.assertAlmostEqual(start / 1000, wanted, delta=0.1)

    def test_the_styling_that_is_lost_is_named_and_needs_approval(self):
        job, output = self.job('mp4', 'mkv', accept=False)
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                patch.object(worker, 'report_failure') as failed, self.assertRaises(SystemExit):
            worker.run_join_job(job)
        reason = str(failed.call_args.args[1])
        self.assertIn('MP4 text subtitles are joined as plain text', reason)
        self.assertIn('Bold, italic and underline are kept', reason)
        self.assertFalse(output.exists())

    def test_a_clip_without_text_subtitles_gets_no_notice(self):
        base = self.folder / 'base-mp4-0.mp4'
        self.assertFalse(worker.has_mov_text(base))
        self.assertTrue(worker.has_mov_text(self.clips['mp4'][0]))


if __name__ == '__main__':
    unittest.main()
