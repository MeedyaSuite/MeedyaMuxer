"""The per-file choice "this video is really 16:9 / 4:3": off unless given, MPEG-2 into MKV, nothing else changed (#791)."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import test_mixed_rate_joins as base
from test_mixed_rate_joins import WORKER, media, packets, pictures, run


@unittest.skipUnless(media.FFMPEG and base.MKVMERGE, 'FFmpeg and mkvmerge are needed')
class DeclaredShape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._folder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls._folder.name)
        (cls.folder / 'home').mkdir()
        cls.environment = dict(base.os.environ, HOME=str(cls.folder / 'home'))
        cls.source = cls.folder / 'square.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=720x576:r=25:d=2', '-f', 'lavfi',
            '-i', 'sine=r=48000:d=2', '-c:v', 'mpeg2video', '-bf', '2', '-g', '12', '-aspect', '4:3', '-c:a', 'ac3', cls.source,
            check=True)

    @classmethod
    def tearDownClass(cls):
        cls._folder.cleanup()

    def remux(self, source, output, **job):
        return run('/usr/bin/python3', '-B', WORKER, '--job',
                   json.dumps({'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False, 'titles': '',
                                'package': False, **job}),
                   env=self.environment, timeout=600)

    def shape(self, path):
        return run(base.FFPROBE, '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream=display_aspect_ratio',
                   '-of', 'csv=p=0', path).stdout.strip()

    def test_off_unless_asked(self):
        output = self.folder / 'plain.mkv'
        done = self.remux(self.source, output)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        self.assertEqual(self.shape(output), '4:3')

    def test_declared_shape_changes_only_the_shape(self):
        original = self.source.read_bytes()
        output = self.folder / 'wide.mkv'
        done = self.remux(self.source, output, declaredShape='16:9')
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])
        self.assertEqual(self.shape(output), '16:9')
        self.assertEqual(pictures(output)[0], pictures(self.source)[0])
        for stream in ('v', 'a'):
            self.assertEqual([(p['pts_time'], p['size']) for p in packets(output, stream)],
                             [(p['pts_time'], p['size']) for p in packets(self.source, stream)])
        self.assertEqual(self.source.read_bytes(), original)

    def details(self, path):
        """What MKVToolNix sees, apart from identifiers that every copy gets afresh and the shape itself."""
        found = json.loads(run(base.MKVMERGE, '-J', path).stdout)
        tracks = [{k: v for k, v in t['properties'].items() if k not in ('codec_private_data', 'codec_private_length',
                                                                          'display_dimensions')} for t in found['tracks']]
        extract = shutil.which('mkvextract')
        return (tracks, found['container']['properties'].get('title'), run(extract, path, 'chapters', '-').stdout,
                run(extract, path, 'tags', '-').stdout)

    def test_every_container_detail_is_kept(self):
        subtitles, chapters, rich = self.folder / 's.srt', self.folder / 'c.xml', self.folder / 'rich.mkv'
        subtitles.write_text('1\n00:00:00,500 --> 00:00:01,000\nHello\n\n', encoding='utf-8')
        chapters.write_text(
            '<?xml version="1.0"?><Chapters><EditionEntry><EditionUID>111</EditionUID><ChapterAtom><ChapterUID>1001</ChapterUID>'
            '<ChapterTimeStart>00:00:00.000</ChapterTimeStart><ChapterDisplay><ChapterString>One</ChapterString>'
            '<ChapterLanguage>eng</ChapterLanguage></ChapterDisplay><ChapterDisplay><ChapterString>Un</ChapterString>'
            '<ChapterLanguage>fre</ChapterLanguage></ChapterDisplay><ChapterAtom><ChapterUID>1002</ChapterUID>'
            '<ChapterTimeStart>00:00:01.000</ChapterTimeStart><ChapterDisplay><ChapterString>Sub</ChapterString>'
            '<ChapterLanguage>eng</ChapterLanguage></ChapterDisplay></ChapterAtom></ChapterAtom></EditionEntry></Chapters>')
        run(base.MKVMERGE, '-q', '-o', rich, '--title', 'My film', '--chapters', chapters, '--language', '1:en-GB',
            self.source, '--language', '0:zh-Hant', '--track-enabled-flag', '0:0', subtitles)
        plain, wide = self.folder / 'rich-plain.mkv', self.folder / 'rich-wide.mkv'
        self.assertEqual(self.remux(rich, plain).returncode, 0)
        done = self.remux(rich, wide, declaredShape='16:9')
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])
        self.assertEqual(self.details(wide), self.details(plain))

    def test_ordinary_sound_and_containers_are_still_saved(self):
        """FFmpeg's copy writes some sound details, the shape's unit and an 'undetermined' tag language its own way."""
        video = ('-map', '0:v:0', '-c:v', 'copy')
        sound = ('-f', 'lavfi', '-i', 'sine=r=48000:d=2', '-map', '1:a')
        for name, codec in (('mp2.mkv', 'mp2'), ('mp3.mkv', 'libmp3lame'), ('aac.mkv', 'aac'), ('eac3.mkv', 'eac3'),
                            ('pcm.mkv', 'pcm_s24le'), ('flac.mkv', 'flac'), ('opus.mkv', 'libopus'), ('moving.mov', 'ac3')):
            with self.subTest(name):
                source, output = self.folder / name, self.folder / f'wide-{name}.mkv'
                made = run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.source, *sound, *video, '-c:a', codec, source)
                if made.returncode:
                    self.skipTest(f'FFmpeg could not make {name}')
                plain = self.remux(source, self.folder / f'plain-{name}.mkv')
                if plain.returncode:
                    self.skipTest(f'{name} is not saved unchanged either')
                done = self.remux(source, output, declaredShape='16:9')
                self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])
                self.assertEqual(self.shape(output), '16:9')

    def test_refused_outside_its_limits(self):
        h264 = self.folder / 'h264.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=25:d=1', '-c:v', 'libx264',
            h264, check=True)
        for name, source, extra in (('codec.mkv', h264, {}), ('container.mp4', self.source, {}),
                                    ('value.mkv', self.source, {'declaredShape': '2:1'}),
                                    ('replace.mkv', self.source, {'overwrite': True})):
            with self.subTest(name):
                output = self.folder / name
                done = self.remux(source, output, **{'declaredShape': '16:9', **extra})
                self.assertNotEqual(done.returncode, 0, done.stdout[-2000:])
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
