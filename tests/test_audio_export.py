# Exercise which audio-only outputs a file can have.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests for audio export planning and verification. No media tools needed."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import audio_export as export


def movie(*codecs, picture=False, cover=False, subtitle=False, duration='10.0', tags=None):
    streams = []
    if picture:
        streams.append({'codec_type': 'video', 'codec_name': 'h264'})
    streams += [{'codec_type': 'audio', 'codec_name': codec, 'sample_rate': '48000', 'channels': 2} for codec in codecs]
    if cover:
        streams.append({'codec_type': 'video', 'codec_name': 'mjpeg', 'disposition': {'attached_pic': 1}})
    if subtitle:
        streams.append({'codec_type': 'subtitle', 'codec_name': 'subrip'})
    for index, stream in enumerate(streams):
        stream['index'] = index
    return {'streams': streams, 'format': {'duration': duration, 'tags': tags or {}}, 'chapters': []}


def offered(source):
    result = []
    for extension in export.AUDIO_OUTPUTS:
        try:
            export.plan(source, extension)
        except RuntimeError:
            continue
        result.append(extension)
    return result


class OfferTests(unittest.TestCase):
    def test_formats_follow_the_audio(self):
        self.assertEqual(offered(movie('aac')), ['.m4a'])
        self.assertEqual(offered(movie('mp3')), ['.mp3'])
        self.assertEqual(offered(movie('opus')), ['.ogg'])
        self.assertEqual(offered(movie('flac')), ['.ogg', '.flac'])
        self.assertEqual(offered(movie('truehd')), [])
        self.assertEqual(offered(movie(picture=True)), [])

    def test_mp3_needs_exactly_one_track(self):
        self.assertNotIn('.mp3', offered(movie('mp3', 'mp3')))
        self.assertNotIn('.mp3', offered(movie('mp3', 'aac')))

    def test_mixed_tracks_offer_each_format_and_name_what_is_left_out(self):
        source = movie('aac', 'opus', picture=True, subtitle=True)
        self.assertEqual(offered(source), ['.m4a', '.ogg'])
        kept, left_out = export.plan(source, '.m4a')
        self.assertEqual([track['index'] for track in kept], [1])
        self.assertEqual(left_out, ['the picture', 'audio track 2 (OPUS)', 'subtitles'])

    def test_extra_pictures_and_attachments_are_named(self):
        source = movie('aac', cover=True)
        source['streams'] += [dict(source['streams'][-1], index=2), {'codec_type': 'attachment', 'index': 3}]
        self.assertEqual(export.plan(source, '.m4a')[1],
                         ['all but the first cover picture', 'attachments and data tracks'])

    def test_lost_tags_are_listed(self):
        lost = export.lost_tags(movie('aac', tags={'title': 'Song', 'sort_name': 'S'}),
                                movie('aac', tags={'title': 'Song'}), '.m4a')
        self.assertEqual(lost, ['sort_name'])

    def test_dolby_digital_plus_uses_the_mp4_writer(self):
        self.assertIn('mp4', export.command('ffmpeg', 'a', 'b', movie('eac3'), '.m4a'))
        self.assertIn('ipod', export.command('ffmpeg', 'a', 'b', movie('aac'), '.m4a'))


class SpatialTests(unittest.TestCase):
    def test_apac_goes_only_to_m4a_from_apple_readable_sources(self):
        source = movie('apple_apac', 'aac', picture=True)
        kept, left_out = export.plan(source, '.m4a', '.mov')
        self.assertEqual((len(kept), left_out), (2, ['the picture']))
        for extension, source_type in (('.m4a', '.mkv'), ('.ogg', '.mov'), ('.mp3', '.m4a'), ('.m4a', None)):
            with self.assertRaisesRegex(RuntimeError, 'APAC'):
                export.plan(source, extension, source_type)


class VerifyTests(unittest.TestCase):
    def test_rejects_changed_audio_length_and_tags(self):
        source = movie('aac', tags={'title': 'Song'})
        export.verify(source, movie('aac', tags={'title': 'Song'}), '.m4a', {0: 'x'}, {0: 'x'})
        for output, hashes, message in (
                (movie('aac', tags={'title': 'Song'}), {0: 'y'}, 'same compressed audio'),
                (movie('aac', tags={'title': 'Song'}, duration='9.0'), {0: 'x'}, 'different length'),
                (movie('aac'), {0: 'x'}, 'lost these tags')):
            with self.assertRaisesRegex(RuntimeError, message):
                export.verify(source, output, '.m4a', {0: 'x'}, hashes)


if __name__ == '__main__':
    unittest.main()
