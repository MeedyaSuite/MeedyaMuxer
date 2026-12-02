# Check the details that a copy used to lose and now writes back (run plan P17: #89, #92, #88).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder:
regional languages (en-GB) across MKV, MP4 and MOV, AAC start skip going from MKV to MP4 and MOV, and the tags
and the "original" mark that an M4A made from an MKV used to leave out. Nothing is played."""
import hashlib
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


def hashes(path, kind):
    movie = worker.probe(path)
    table = worker.read_clip_packets(path)
    index = next(s['index'] for s in movie['streams'] if s['codec_type'] == kind)
    return [packet['hash'] for packet in table[index]]


def decoded(path):
    data = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 's16le', '-ac', '1', '-')
    return len(data) // 2, hashlib.sha256(data).hexdigest()


@unittest.skipUnless(media.FFMPEG and worker.shutil.which('mkvmerge') and worker.shutil.which('mkvpropedit')
                     and media.has_encoder('libx264'), 'FFmpeg with x264 and MKVToolNix are needed')
class WriteBackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        cls.mkv = cls.folder / 'gb.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', '-metadata', 'title=Test Programme', '-metadata', 'artist=Someone',
                  '-metadata', 'date_recorded=2024-05-06', '-metadata', 'original_media_type=Documentary',
                  '-disposition:a:0', 'default+original', cls.mkv)
        subprocess.run(['mkvpropedit', str(cls.mkv), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       capture_output=True)

    def remux(self, source, name):
        output = self.folder / name
        worker.remux(source, output, lambda _: None)
        return output

    def ietf(self, path):
        tracks = json.loads(subprocess.run(['mkvmerge', '-J', str(path)], capture_output=True, text=True,
                                           check=True).stdout)['tracks']
        return [track['properties'].get('language_ietf') for track in tracks if track['type'] == 'audio']

    def elng(self, path):
        found = worker.library.mp4_track_properties(path)
        return [dict(track['language_boxes']).get(b'elng') for track in found.values()]

    def test_a_regional_language_survives_mkv_to_mp4_or_mov_and_back(self):
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.remux(self.mkv, f'regional.{extension}')
                held = [value for value in self.elng(output) if value]
                self.assertEqual([value[4:].rstrip(b'\0') for value in held], [b'en-GB'])
                # Nothing but the language box changed: every packet is the same.
                for kind in ('video', 'audio'):
                    self.assertEqual(hashes(output, kind), hashes(self.mkv, kind))
                back = self.remux(output, f'back-{extension}.mkv')
                self.assertEqual(self.ietf(back), ['en-GB'])

    def test_a_join_keeps_regional_languages_too(self):
        second = self.folder / 'gb2.mkv'
        other = media.make_clip(self.folder / 'base2.mp4', media.H264, 1, seconds=3)
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', other, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', '-disposition:a:0', 'default+original', second)
        subprocess.run(['mkvpropedit', str(second), '--edit', 'track:a1', '--set', 'language=en-GB'], check=True,
                       capture_output=True)
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'joined.{extension}'
                job = {'sources': [str(self.mkv), str(second)], 'destination': str(output), 'acceptDetailLoss': True}
                with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                        patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO), \
                        patch.object(worker, 'report_failure') as failed:
                    try:
                        worker.run_join_job(job)
                    except SystemExit:
                        self.fail(str(failed.call_args))
                if extension == 'mkv':
                    self.assertEqual(self.ietf(output), ['en-GB'])
                else:
                    self.assertEqual([v[4:].rstrip(b'\0') for v in self.elng(output) if v], [b'en-GB'])

    def test_aac_keeps_its_start_skip_and_decodes_the_same_going_into_mp4_or_mov(self):
        wanted = decoded(self.base)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                output = self.remux(self.mkv, f'padding.{extension}')
                skip = worker.declared_skip(next(s for s in worker.probe(output)['streams']
                                                 if s['codec_type'] == 'audio'),
                                            worker.first_packet(output, {'index': 1}))
                self.assertEqual(skip, 1024)
                self.assertEqual(decoded(output), wanted)
                self.assertEqual(hashes(output, 'audio'), hashes(self.base, 'audio'))

    def test_a_start_skip_that_cannot_be_checked_is_said_in_the_run_log(self):
        said = []
        error = ValueError('AAC edit repair requires a staged tail movie index.')
        with patch.object(worker.library, 'write_aac_start_skips', side_effect=error):
            worker.remux(self.mkv, self.folder / 'unchecked.mp4', said.append)
        lines = [line for line in said if 'start-up setting of AAC track' in line]
        self.assertEqual(len(lines), 1, said)
        self.assertIn('could not be checked in the written file, because the file\'s index is at the front', lines[0])
        self.assertIn('the sound is as FFmpeg wrote it', lines[0])

    def test_an_m4a_from_an_mkv_keeps_its_tags_and_original_mark(self):
        output = self.folder / 'rich.m4a'
        worker.export_audio(self.mkv, output, lambda _: None)
        tags = {key.lower(): value for key, value in
                worker.probe(output)['format'].get('tags', {}).items()}
        self.assertEqual(tags.get('title'), 'Test Programme')
        self.assertEqual(tags.get('date'), '2024-05-06')
        self.assertEqual(tags.get('date_recorded'), '2024-05-06')
        self.assertEqual(tags.get('original_media_type'), 'Documentary')
        found = worker.library.mp4_characteristic_ids(output, worker.library.ORIGINAL_TRACK_TAG)
        self.assertEqual(len(found[worker.library.ORIGINAL_TRACK_TAG]), 1)
        self.assertEqual(hashes(output, 'audio'), hashes(self.mkv, 'audio'))


if __name__ == '__main__':
    unittest.main()
