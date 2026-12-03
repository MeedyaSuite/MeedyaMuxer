# Reproduce and check the review findings of #173 (run plan, after P18). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import sections_joined

READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(worker.shutil.which('mkvmerge'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class Finding173Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)

    def test_1_m4a_from_an_mkv_with_titled_tracks(self):
        source = self.folder / 'titled.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata', 'title=Whole File', '-metadata', 'date_recorded=2024-05-06',
                  '-metadata:s:a:0', 'title=Track Name', '-metadata:s:v:0', 'title=Picture Name', source)
        output = self.folder / 'titled.m4a'
        worker.export_audio(source, output, lambda _: None)
        tags = {k.lower(): v for k, v in worker.probe(output)['format'].get('tags', {}).items()}
        self.assertEqual(tags.get('title'), 'Whole File')
        self.assertEqual(tags.get('date_recorded'), '2024-05-06')
        # No second title, whatever its capitals.
        shown = subprocess.run((media.FFMPEG.replace('ffmpeg', 'ffprobe'), '-v', 'error', '-show_entries',
                                'format_tags', '-of', 'json', str(output)), capture_output=True, text=True).stdout
        self.assertEqual([k for k in json.loads(shown)['format']['tags'] if k.lower() == 'title'], ['title'])

    def test_2_a_short_subrip_cue_across_a_cut_is_still_refused(self):
        # A cue of two letters ("OK") is a real cue, not an empty gap sample of MP4 text.
        clip = media.add_text(self.base, self.folder / 'ok.mkv', cues=[(1500, 2600, 'OK')])
        other = media.add_text(media.make_clip(self.folder / 'other.mp4', media.H264, 1, seconds=3),
                               self.folder / 'other.mkv', cues=[(100, 600, 'No')])
        output = self.folder / 'ok-joined.mkv'
        with self.assertRaises(AssertionError) as caught:
            sections_joined([(other, None, None), (clip, 2, None)], output, times=True)
        self.assertIn('on screen across the cut', str(caught.exception))
        self.assertFalse(output.exists())

    def test_3_a_regional_language_keeps_the_index_at_the_front(self):
        mkv = self.folder / 'gb.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', mkv)
        subprocess.run(['mkvpropedit', str(mkv), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       capture_output=True)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'gb.{extension}'
                worker.remux(mkv, output, lambda _: None)
                held = [value for track in worker.library.mp4_track_properties(output).values()
                        for key, value in track['language_boxes'] if key == b'elng']
                self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])
                layout = worker.library.movie_layout(output)
                self.assertTrue(layout['fast_start'], layout)
                # The index box really comes before the media box.
                top = [kind for kind, _ in worker.library.atoms(output.read_bytes())]
                self.assertLess(top.index(b'moov'), top.index(b'mdat'), top)

    def make_text_clip(self, name, number, cues):
        base = media.make_clip(self.folder / f'{name}-base.mp4', media.H264, number)
        listing = self.folder / f'{name}.srt'
        listing.write_text(''.join(f'{n}\n00:00:0{a // 1000},{a % 1000:03} --> 00:00:0{b // 1000},{b % 1000:03}\n{w}\n\n'
                                   for n, (a, b, w) in enumerate(cues, 1)), encoding='utf-8')
        clip = self.folder / f'{name}.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-i', listing, '-map', '0', '-map', '1',
                  '-c', 'copy', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', clip)
        return clip

    def test_4_a_section_with_no_cue_still_joins(self):
        first = self.make_text_clip('cue-a', 0, [(200, 900, 'hello'), (1100, 1700, 'second')])
        second = self.make_text_clip('cue-b', 1, [(200, 900, 'only early')])
        for destination in ('mkv', 'mp4', 'mov'):
            with self.subTest(output=destination):
                output = self.folder / f'nocue.{destination}'
                # The second clip's chosen part (from 2 s) holds none of its cues.
                job = {'sources': [str(first), str(second)], 'destination': str(output), 'acceptDetailLoss': True,
                       'trims': [{'start': '0', 'end': '2'}, {'start': '2', 'end': '3'}]}
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as shown:
                    try:
                        worker.run_join_job(job)
                    except SystemExit:
                        self.fail(shown.getvalue()[-1500:])
                movie = worker.join_probe(output)
                [text] = [t for t in movie['streams'] if t['codec_type'] == 'subtitle']
                self.assertEqual([w for _, _, w in worker.text_track_cues(output, text['index'])], ['hello', 'second'])

    def test_unmappable_regional_code_does_not_stop_a_remux(self):
        mkv = self.folder / 'odd.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', '-c', 'copy', mkv)
        with patch.object(worker, 'editor_language', side_effect=ValueError('Use a recognised language code.')):
            copy = self.folder / 'copy.mp4'
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', mkv, '-map', '0', '-c', 'copy', copy)
            worker.put_back_regional_languages(copy, '.mp4', [({'index': 1}, None, None)], {1: 'zz-ZZ'},
                                               lambda _: None)
        self.assertTrue(copy.is_file())


if __name__ == '__main__':
    unittest.main()
