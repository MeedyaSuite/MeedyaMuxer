# Check that MP4 and MOV clips with chapters can be joined (run plan P15, #43).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""FFmpeg lists the chapters of an MP4 or MOV clip twice: as chapters, and as a text track that holds their names.
Joining used to refuse such a clip because of the second. These tests make small clips with chapters, join them
into MKV, MP4 and MOV, whole and trimmed, and read the chapters back. Everything is generated in a temporary
folder; nothing is played.
"""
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
class QuickTimeChapterJoinTests(unittest.TestCase):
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
                text = media.add_text(base, cls.folder / f'chapters-{extension}-{number}.mkv',
                                      chapters=[(0, 1500, f'a{number}'), (1500, 4000, f'b{number}')])
                clip = cls.folder / f'clip-{extension}-{number}.{extension}'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', text, '-map', '0', '-map_chapters', '0',
                          '-c', 'copy', clip)
                clips.append(clip)
            cls.clips[extension] = clips

    def join(self, extension, destination, trims=None):
        output = self.folder / f'joined-{extension}-{trims is not None}.{destination}'
        job = {'sources': list(map(str, self.clips[extension])), 'destination': str(output),
               'acceptDetailLoss': True}
        if trims:
            job['trims'] = trims
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(printed.getvalue()[-3000:])
        return output

    def test_the_clips_really_have_a_chapter_track(self):
        for extension, clips in self.clips.items():
            movie = worker.probe(clips[0])
            self.assertTrue(any(t['codec_type'] == 'data' for t in movie['streams']), extension)
            joined = worker.join_probe(clips[0])
            self.assertEqual([t['codec_type'] for t in joined['streams']], ['video', 'audio'])
            self.assertEqual(len(joined['chapters']), 2)

    def check(self, output, titles, starts):
        movie = worker.join_probe(output)
        self.assertEqual([t['codec_type'] for t in movie['streams']], ['video', 'audio'])
        self.assertEqual([c['tags']['title'] for c in movie['chapters']], titles)
        for chapter, wanted in zip(movie['chapters'], starts):
            self.assertAlmostEqual(float(chapter['start_time']), wanted, delta=0.06, msg=output.name)

    def test_whole_clips_join_with_their_chapters(self):
        for extension in self.clips:
            for destination in ('mkv', 'mp4', 'mov'):
                with self.subTest(source=extension, output=destination):
                    output = self.join(extension, destination)
                    self.check(output, ['a0', 'b0', 'a1', 'b1'], [0, 1.5, 4.0, 5.5])

    def test_trimmed_clips_join_with_the_chapters_that_remain(self):
        for extension in self.clips:
            for destination in ('mkv', 'mp4', 'mov'):
                with self.subTest(source=extension, output=destination):
                    output = self.join(extension, destination, [{'start': '1', 'end': '3'}] * 2)
                    # Each section is 2 s: its first chapter lasts 0.5 s and its second 1.5 s.
                    self.check(output, ['a0', 'b0', 'a1', 'b1'], [0, 0.5, 2.0, 2.5])


if __name__ == '__main__':
    unittest.main()
