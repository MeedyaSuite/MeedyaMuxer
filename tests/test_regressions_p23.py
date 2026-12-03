# Media regression tests for old fixed faults (run plan P23: #17, #32, #36, #46), and the colour range of #17.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on generated files, in a temporary folder. Each test names the issue it guards. They
were also run against 2eef008, the commit the issues were found at, to see which fail there (said in the run plan).
Nothing is played."""
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

FFMPEG = worker.shutil.which('ffmpeg')
READY = bool(FFMPEG and worker.shutil.which('ffprobe') and worker.shutil.which('mkvmerge'))


def run(*arguments):
    return subprocess.run([str(a) for a in arguments], check=True, capture_output=True).stdout


def encoders(*names):
    listing = run(FFMPEG, '-hide_banner', '-encoders').decode() if FFMPEG else ''
    return all(f' {name} ' in listing for name in names)


@unittest.skipUnless(READY and encoders('libx264', 'ac3'), 'FFmpeg with x264 and AC-3, and MKVToolNix, are needed')
class RegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clip(self, name, seconds=3, audio='ac3', extra=(), size='160x90', tagged=True, sounds=1):
        path = self.folder / name
        command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s={size}:r=25:d={seconds}']
        for number in range(sounds):
            command += ['-f', 'lavfi', '-i', f'sine=frequency={440 + 110 * number}:d={seconds}']
        command += ['-map', '0:v', *[item for number in range(sounds) for item in ('-map', f'{number + 1}:a')],
                    '-c:v', 'libx264', '-g', '25', *(('-color_range', 'tv', '-colorspace', 'bt709',
                                                       '-color_primaries', 'bt709', '-color_trc', 'bt709')
                                                      if tagged else ()), '-c:a', audio, '-ac', '2', *extra, path]
        run(*command)
        return path

    def join(self, sources, destination, **job):
        job = dict({'sources': [str(s) for s in sources], 'destination': str(destination),
                    'acceptDetailLoss': True}, **job)
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as shown, \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')):
            try:
                worker.run_join_job(job)
            except SystemExit:
                self.fail(shown.getvalue()[-1500:])

    def chapters(self, path):
        movie = worker.probe(path)
        return [(round(float(c['start_time']), 3), c.get('tags', {}).get('title')) for c in movie.get('chapters', [])]

    def test_17_untagged_colour_range_remuxes_to_mp4_and_mov_but_full_range_is_still_a_change(self):
        source = self.folder / 'untagged.mkv'
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=size=64x64:rate=5', '-f', 'lavfi', '-i',
            'sine=frequency=440', '-t', '1', '-c:v', 'libx264', '-c:a', 'aac', source)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'untagged.{extension}'
                worker.remux(source, output, lambda _: None)
                self.assertTrue(output.is_file())
        # A full-range source whose output states no range is a real change and still stops the copy.
        before = {'streams': [{'index': 0, 'codec_type': 'video', 'color_range': 'pc'}], 'format': {}}
        after = {'streams': [{'index': 0, 'codec_type': 'video', 'color_range': None}],
                 'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}}
        with self.assertRaisesRegex(RuntimeError, 'changed its color range'):
            worker.verify_metadata(before, after)

    def test_17_two_untagged_clips_join_into_mp4(self):
        sources = [self.clip(f'plain{n}.mkv', audio='aac', tagged=False) for n in range(2)]
        output = self.folder / 'plain-joined.mp4'
        self.join(sources, output)
        self.assertTrue(output.is_file())

    def test_32_chapters_stay_on_time_when_the_first_clip_has_sound_that_starts_early(self):
        first = self.clip('first.mkv')
        second = self.clip('second.mkv')
        listed = self.folder / 'chapters.ffmeta'
        listed.write_text(';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1500\ntitle=One\n'
                          '[CHAPTER]\nTIMEBASE=1/1000\nSTART=1500\nEND=3000\ntitle=Two\n', encoding='utf-8')
        with_chapters = self.folder / 'second-chapters.mkv'
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', second, '-i', listed, '-map', '0', '-map_metadata', '1',
            '-map_chapters', '1', '-c', 'copy', with_chapters)
        output = self.folder / 'chapters-joined.mkv'
        self.join([first, with_chapters], output)
        found = self.chapters(output)
        # The join names the chapterless first clip's stretch "Opening"; the second clip's two follow, 3 s in.
        self.assertEqual([title for _, title in found], ['Opening', 'One', 'Two'])
        # Chapters count from where the joined video starts; the second clip's first picture is the 76th.
        pictures = sorted(float(t) for t in run('ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                'packet=pts_time', '-of', 'csv=p=0', output).decode().split())
        for (start, _), wanted in zip(found, (pictures[0], pictures[75], pictures[75] + 1.5)):
            self.assertAlmostEqual(start, wanted, delta=0.002)

    def test_36_a_long_clip_first_then_a_short_one_with_the_sound_converted(self):
        long = self.clip('long.mkv', seconds=12, audio='eac3' if encoders('eac3') else 'ac3')
        short = self.clip('short.mkv', seconds=3)
        output = self.folder / 'long-short.mkv'
        self.join([long, short], output, convertAudioTo=1)
        self.assertEqual({t['codec_name'] for t in worker.probe(output)['streams'] if t['codec_type'] == 'audio'}, {'ac3'})
        self.assertAlmostEqual(float(worker.probe(output)['format']['duration']), 15.0, delta=0.2)

    def test_46_a_commentary_track_remuxes_from_mkv_to_mov(self):
        source = self.clip('commentary.mkv', audio='aac', sounds=2,
                           extra=('-disposition:a:1', 'comment', '-metadata:s:a:1', 'title=Commentary'))
        output = self.folder / 'commentary.mov'
        worker.remux(source, output, lambda _: None)
        self.assertEqual(sum(t['codec_type'] == 'audio' for t in worker.probe(output)['streams']), 2)


if __name__ == '__main__':
    unittest.main()
