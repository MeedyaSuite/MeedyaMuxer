# Fixes found by the triage of the open fault issues (docs/plans/triage-fixes.md). One test group per issue.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
from fractions import Fraction
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import library_metadata as library
import media_fixtures as media
import mp4_edits
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TriageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=4)

    def test_127_a_first_chapter_a_second_or_more_in_is_moved_to_the_start_and_said(self):
        source = media.add_text(self.base, self.folder / 'late.mkv',
                                chapters=[(1500, 3000, 'One'), (3000, 4000, 'Two')])
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output, log = self.folder / f'late.{extension}', []
                worker.remux(source, output, log.append)
                chapters = worker.probe(output)['chapters']
                self.assertEqual([worker.user_tags(c).get('title') for c in chapters], ['One', 'Two'])
                self.assertEqual(float(chapters[0]['start_time']), 0.0)
                self.assertTrue(any('first chapter' in line and '1.500' in line for line in log), log)

    def split_sound(self, source, name):
        """A copy whose sound plays as two edits that carry straight on (the file #160 describes)."""
        output = self.folder / name
        shutil.copyfile(source, output)
        with open(output, 'r+b') as file:
            offset, at_end, movie = library.mp4_movie_index(file)
            self.assertTrue(at_end)
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            position, _, boxes = next(entry for entry in mp4_edits._tracks(movie) if entry[1] == b'soun')
            media_scale = mp4_edits._timed(mp4_edits._children(boxes[b'mdia'])[b'mdhd'])[0]
            duration, start, rate = mp4_edits.edit_entries(boxes)[-1]
            first = duration // 2
            entries = [(first, start, rate), (duration - first, start + int(first * Fraction(media_scale, scale)), rate)]
            movie[position] = b'trak', b''.join(
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                for kind, value in library.atoms(movie[position][1]))
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            file.truncate()
        return output

    def test_164_audio_export_of_sound_in_several_stretches_gives_a_plain_reason(self):
        source = self.split_sound(self.base, 'stretches.mp4')
        output = self.folder / 'stretches.m4a'
        with self.assertRaises(RuntimeError) as caught:
            worker.export_audio(source, output, lambda _: None)
        self.assertIn('several separate stretches', str(caught.exception))
        self.assertNotIn('ffmpeg exited', str(caught.exception))
        self.assertFalse(output.exists())

    def decoded_sound(self, path):
        return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 's16le', '-')

    def test_118_whole_pcm_clips_whose_sound_stops_a_few_milliseconds_early_join_into_mov_and_mp4(self):
        clips = [media.make_clip(self.folder / f'pcm{n}.mov', media.H264, n, seconds=3, codec='pcm',
                                 sound_seconds=2.996) for n in range(2)]
        for extension in ('mov', 'mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'pcm-joined.{extension}'
                log = sections_joined([(clip, None, None) for clip in clips], output)
                self.assertIn('Joined and verified 2 clip(s)', log)
                # Every sample of both clips is there, in order, with nothing added or lost.
                self.assertEqual(self.decoded_sound(output), b''.join(self.decoded_sound(clip) for clip in clips))

    def test_175_an_mkv_with_track_titles_and_handler_names_remuxes_to_mp4_and_mov(self):
        # An MKV made from an MP4 keeps each track's handler name beside its title.
        source = self.folder / 'titled.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'title=Track Name', '-metadata:s:v:0', 'title=Picture Name', source)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'titled.{extension}'
                worker.remux(source, output, lambda _: None)
                names = [worker.user_tags(s).get('name') or worker.user_tags(s).get('title')
                         for s in worker.probe(output)['streams']]
                self.assertEqual(names, ['Picture Name', 'Track Name'])

    def test_165_trimmed_and_whole_mono_pcm_in_mov_remuxes_to_mp4(self):
        whole = media.make_clip(self.folder / 'pcm.mov', media.H264, 0, seconds=4, codec='pcm')
        trimmed = self.folder / 'pcm-trimmed.mov'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-ss', '1.0', '-i', whole, '-c', 'copy', trimmed)
        for source in (whole, trimmed):
            with self.subTest(source=source.name):
                output = self.folder / f'{source.stem}-out.mp4'
                worker.remux(source, output, lambda _: None)
                self.assertEqual(worker.probe(output)['streams'][1]['channels'], 1)


if __name__ == '__main__':
    unittest.main()
