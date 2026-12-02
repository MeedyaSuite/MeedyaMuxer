# Check remux, join and metadata faults that showed up between containers.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regression tests with small generated files. Each is skipped when its media tools are missing."""
from fractions import Fraction
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import apple_check
import media_fixtures as media
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# Named colours, so that MP4 and MOV can record the picture's range.
PICTURE = ('-vf', 'setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709,format=yuv420p',
           '-c:v', 'libx264')
VIDEO = ('-f', 'lavfi', '-i', 'testsrc=s=160x120:r=25:d=1')
SOUND = ('-f', 'lavfi', '-i', 'sine=d=1:r=48000')


def has_encoder(name):
    return bool(FFMPEG) and f' {name} ' in subprocess.run(
        ('ffmpeg', '-hide_banner', '-encoders'), capture_output=True, text=True).stdout


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class GeneratedFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def make(self, name, *arguments):
        target = self.folder / name
        subprocess.run(('ffmpeg', '-v', 'error', '-nostdin', '-y', *map(str, arguments), str(target)),
                       check=True, capture_output=True)
        return target


class RawAv1Tests(GeneratedFileTests):
    @unittest.skipUnless(has_encoder('libsvtav1'), 'No AV1 encoder')
    def test_raw_av1_is_copied_and_verified(self):
        source = self.make('raw.obu', *VIDEO, '-c:v', 'libsvtav1', '-preset', '12', '-f', 'obu')
        for extension in ('.mkv', '.mp4'):
            with self.subTest(extension=extension):
                output = self.folder / f'copy{extension}'
                worker.copy_plain(source, output, lambda _: None)
                self.assertTrue(output.is_file())


class OpusMovTests(unittest.TestCase):
    def test_mov_refuses_opus_before_any_work(self):
        movie = {'format': {'format_name': 'matroska,webm'},
                 'streams': [{'index': 0, 'codec_type': 'audio', 'codec_name': 'opus'}]}
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus'):
            worker.check_mux_compatibility(movie, '.mov')
        for extension in ('.mp4', '.mkv'):
            worker.check_mux_compatibility(movie, extension)


class OpusRemuxTests(GeneratedFileTests):
    @unittest.skipUnless(has_encoder('libopus'), 'No Opus encoder')
    def test_opus_is_refused_for_mov_at_planning(self):
        source = self.make('opus.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'libopus')
        output = self.folder / 'opus.mov'
        with self.assertRaisesRegex(RuntimeError, 'MOV cannot copy Opus with FFmpeg. Use MP4 or MKV.'):
            worker.remux(source, output, lambda _: None)
        self.assertFalse(output.exists())
        worker.remux(source, self.folder / 'opus.mp4', lambda _: None)


class PlainPcmLayoutTests(unittest.TestCase):
    def movie(self, container, layout, channels):
        track = {'index': 0, 'codec_type': 'audio', 'codec_name': 'pcm_s16le', 'channels': channels,
                 'disposition': {}}
        if layout:
            track['channel_layout'] = layout
        return {'format': {'format_name': container}, 'streams': [track]}

    def test_only_plain_mono_and_stereo_may_go_unnamed_in_mkv(self):
        for layout, channels in (('mono', 1), ('stereo', 2)):
            # MP4 records no name for one or two PCM channels either (#165).
            for container in ('matroska,webm', 'mov,mp4'):
                worker.verify_metadata(self.movie('mov,mp4', layout, channels), self.movie(container, None, channels))
        for layout, channels, container in (('downmix', 2, 'matroska,webm'), ('5.1', 6, 'matroska,webm'),
                                            ('downmix', 2, 'mov,mp4')):
            with self.subTest(layout=layout, container=container), \
                    self.assertRaisesRegex(RuntimeError, 'channel layout'):
                worker.verify_metadata(self.movie('mov,mp4', layout, channels),
                                       self.movie(container, None, channels))


class PcmRemuxTests(GeneratedFileTests):
    def test_mono_and_stereo_pcm_mov_become_mkv(self):
        for channels in (1, 2):
            with self.subTest(channels=channels):
                source = self.make(f'pcm{channels}.mov', *VIDEO, *SOUND, *PICTURE, '-c:a', 'pcm_s24le',
                                   '-ac', channels, '-fflags', '+bitexact')
                output = self.folder / f'pcm{channels}.mkv'
                worker.remux(source, output, lambda _: None)
                self.assertTrue(output.is_file())


class HearingImpairedFlagTests(unittest.TestCase):
    def movie(self, container, brand=None, **flags):
        track = {'index': 0, 'codec_type': 'subtitle', 'codec_name': 'mov_text', 'disposition': flags}
        return {'format': {'format_name': container, 'tags': {'major_brand': brand} if brand else {}},
                'streams': [track]}

    def test_captions_counts_as_hearing_impaired_only_where_the_container_says_so(self):
        mkv = self.movie('matroska,webm', hearing_impaired=1, captions=0)
        mp4 = self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)
        mov = self.movie('mov,mp4', 'qt  ', hearing_impaired=1, captions=0)
        for before, after in ((mkv, mp4), (mp4, mkv), (mp4, mov), (mov, mp4)):
            worker.verify_metadata(before, after)

    def test_other_flag_changes_still_fail(self):
        cases = (
            (self.movie('matroska,webm', hearing_impaired=1, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=0, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=0, captions=0),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1)),
            (self.movie('matroska,webm', hearing_impaired=1, captions=0, forced=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1, forced=0)),
            (self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=1),
             self.movie('mov,mp4', 'isom', hearing_impaired=1, captions=0)),
        )
        for before, after in cases:
            with self.assertRaisesRegex(RuntimeError, 'disposition'):
                worker.verify_metadata(before, after)


class HearingImpairedRemuxTests(GeneratedFileTests):
    def test_marked_subtitle_survives_mp4_and_mov(self):
        words = self.folder / 'words.srt'
        words.write_text('1\n00:00:00,200 --> 00:00:00,800\n[door slams]\n', encoding='utf-8')
        source = self.make('marked.mkv', *VIDEO, *SOUND, '-i', words, *PICTURE, '-c:a', 'aac', '-c:s', 'srt',
                           '-disposition:s:0', 'forced+hearing_impaired', '-metadata:s:s:0', 'language=eng')
        first = self.folder / 'first.mp4'
        worker.remux(source, first, lambda _: None)
        for name, origin in (('second.mov', first), ('third.mp4', self.folder / 'second.mov')):
            output = self.folder / name
            worker.remux(origin, output, lambda _: None)
            flags = worker.probe(output)['streams'][2]['disposition']
            self.assertEqual((flags['hearing_impaired'], flags['forced']), (1, 1), name)


class RecordedDateTests(unittest.TestCase):
    def test_reads_one_date_in_utc(self):
        def movie(value):
            return {'format': {'tags': {'creation_time': value}}}

        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07.000000Z')), '2019-03-04T05:06:07Z')
        self.assertEqual(worker.recorded_date(movie('2019-03-04T05:06:07+01:00')),
                         '2019-03-04T04:06:07Z')
        for value in ('', 'yesterday', '2019-03-04T05:06:07Z;2020-01-01T00:00:00Z'):
            self.assertIsNone(worker.recorded_date(movie(value)))


@unittest.skipUnless(shutil.which('mkvmerge'), 'MKVToolNix is not installed')
class JoinDateTests(GeneratedFileTests):
    def join(self, extension, dated, merge=True):
        # An MP4 join of several clips is saved only with AAC sound: drift cannot yet be measured for other sound.
        draft = self.make(f'draft-{extension[1:]}-{dated}-{merge}.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a',
                          'aac' if extension == '.mp4' else 'ac3')
        clips = [draft.with_name(f'{name}-{draft.name}') for name in ('one', 'two')]
        # Clips written by MKVToolNix join with it again, which is the route that dated the file.
        for clip in clips:
            subprocess.run(('mkvmerge', '-q', *(('--date', '2019-03-04T05:06:07Z') if dated else ('--no-date',)),
                            '-o', str(clip), str(draft)), check=True, capture_output=True)
        output = self.folder / f'joined-{dated}-{merge}{extension}'
        finder = worker.find_tool
        with patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'find_tool', side_effect=lambda name, places:
                             None if name == 'mkvmerge' and not merge else finder(name, places)), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            worker.run_join_job({'sources': list(map(str, clips)), 'destination': str(output)})
        self.assertEqual('FFmpeg stream copy' in printed.getvalue(), not merge)
        return worker.probe(output)['format'].get('tags', {}).get('creation_time')

    def test_a_join_adds_no_date(self):
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            with self.subTest(extension=extension, merge=merge):
                self.assertIsNone(self.join(extension, False, merge))

    def test_a_join_keeps_the_first_clips_date(self):
        for extension, merge in (('.mkv', True), ('.mkv', False), ('.mp4', True)):
            with self.subTest(extension=extension, merge=merge):
                self.assertTrue(self.join(extension, True, merge).startswith('2019-03-04T05:06:07'))


class CoverArtTests(GeneratedFileTests):
    def source(self):
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        small = self.make('small.png', '-f', 'lavfi', '-i', 'testsrc2=s=60x60', '-frames:v', '1')
        movie = self.make('covers.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac',
                          '-attach', front, '-metadata:s:t:0', 'mimetype=image/jpeg',
                          '-metadata:s:t:0', 'filename=cover.jpg', '-metadata:s:t:0', 'title=Front cover',
                          '-attach', small, '-metadata:s:t:1', 'mimetype=image/png',
                          '-metadata:s:t:1', 'filename=small_cover.png')
        return movie, [front.read_bytes(), small.read_bytes()]

    def check(self, output, pictures):
        covers = [stream for stream in worker.probe(output)['streams'] if stream['disposition'].get('attached_pic')]
        self.assertEqual([worker.picture_bytes(output, stream['index']) for stream in covers], pictures)
        tags = [worker.user_tags(stream) for stream in covers]
        self.assertEqual([(entry.get('filename'), entry.get('title')) for entry in tags],
                         [('cover.jpg', 'Front cover'), ('small_cover.png', None)])
        self.assertEqual(len(worker.video_track_streams(worker.probe(output))), 1)
        self.assertNotIn(worker.library.COVER_DETAILS_LABEL, worker.probe(output)['format'].get('tags', {}))

    def test_cover_art_and_its_names_survive_every_remux(self):
        source, pictures = self.source()
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                output = self.folder / f'out{extension}'
                worker.remux(source, output, lambda _: None)
                self.check(output, pictures)

    @unittest.skipUnless(shutil.which('qt-faststart'), 'qt-faststart is not installed')
    def test_cover_art_returns_from_mp4(self):
        source, pictures = self.source()
        middle = self.folder / 'middle.mp4'
        worker.remux(source, middle, lambda _: None)
        for extension in ('.mp4', '.mov', '.mkv'):
            output = self.folder / f'again{extension}'
            worker.remux(middle, output, lambda _: None)
            self.check(output, pictures)

    def test_audio_export_keeps_the_name_of_a_single_cover(self):
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        source = self.make('one.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-attach', front,
                           '-metadata:s:t:0', 'mimetype=image/jpeg', '-metadata:s:t:0', 'filename=cover.jpg')
        middle, output = self.folder / 'one.mp4', self.folder / 'one.m4a'
        worker.remux(source, middle, lambda _: None)
        worker.export_audio(middle, output, lambda _: None)
        cover, = [stream for stream in worker.probe(output)['streams'] if stream['codec_type'] == 'video']
        self.assertEqual(worker.user_tags(cover)['filename'], 'cover.jpg')
        self.assertEqual(worker.picture_bytes(output, cover['index']), front.read_bytes())

    def test_a_cover_mp4_cannot_hold_is_refused(self):
        movie = {'format': {'format_name': 'matroska,webm'}, 'streams': [
            {'index': 0, 'codec_type': 'video', 'codec_name': 'webp', 'disposition': {'attached_pic': 1}}]}
        with self.assertRaisesRegex(RuntimeError, 'Use MKV'):
            worker.check_mux_compatibility(movie, '.mp4')
        worker.check_mux_compatibility(movie, '.mkv')


class CoverPackageTests(GeneratedFileTests):
    def source(self, count):
        front = self.make('front.jpg', '-f', 'lavfi', '-i', 'testsrc=s=100x150', '-frames:v', '1')
        small = self.make('small.png', '-f', 'lavfi', '-i', 'testsrc2=s=60x60', '-frames:v', '1')
        attached = ('-attach', front, '-metadata:s:t:0', 'mimetype=image/jpeg',
                    '-metadata:s:t:0', 'filename=cover.jpg', '-metadata:s:t:0', 'title=Front cover')
        if count == 2:
            attached += ('-attach', small, '-metadata:s:t:1', 'mimetype=image/png',
                         '-metadata:s:t:1', 'filename=small_cover.png')
        movie = self.make(f'covers{count}.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', *attached)
        source = self.folder / f'covers{count}.mp4'
        worker.remux(movie, source, lambda _: None)
        return source, [front.read_bytes(), small.read_bytes()][:count]

    # The steps the queue takes for a library package.
    def package(self, source, extension, artwork=None):
        work = source.parent / f'{source.stem}-{extension[1:]}'
        work.mkdir()
        target = work / (source.stem + extension)
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        record = worker.library.from_embedded(source if source.suffix == extension else target, worker.probe,
                                              shutil.which('mkvextract'))
        tools = worker.matroska_package_tools() if extension == '.mkv' else None
        folder = work / 'package'
        artwork = dict(artwork or {})
        worker.library.package(target, folder, record, worker.probe, artwork, matroska_tools=tools,
                               faststart=None if tools else worker.tool('qt-faststart'))
        packaged = folder / target.name
        worker.keep_recording_details(source, packaged, lambda _: None, title=worker.new_title(source, record),
                                      cover=artwork.get('poster.jpg') or artwork.get('poster.png'))
        return packaged

    def covers(self, path):
        streams = [s for s in worker.probe(path)['streams'] if s['disposition'].get('attached_pic')]
        return ([worker.picture_bytes(path, s['index']) for s in streams],
                [worker.user_tags(s).get('filename') for s in streams])

    def check_record_stays_out_of_tags(self, path):
        if path.suffix == '.mkv':
            self.assertNotIn(b'COVER_ATTACHMENTS', path.read_bytes().upper().replace(b' ', b'_'))
        else:
            # Only the movie index counts. A rewritten file may keep an old index as unused space.
            with path.open('rb') as file:
                index = worker.library.encode_boxes(worker.library.mp4_movie_index(file)[2])
            self.assertEqual(index.count(worker.library.COVER_DETAILS_LABEL.encode()), 1)

    def test_a_later_remux_writes_the_cover_record_once(self):
        source, pictures = self.source(2)
        for extension in ('.mp4', '.mov', '.mkv'):
            with self.subTest(extension=extension):
                output = self.folder / f'later{extension}'
                worker.remux(source, output, lambda _: None)
                self.check_record_stays_out_of_tags(output)
                self.assertEqual(self.covers(output)[0], pictures)

    def test_audio_export_writes_the_cover_record_once(self):
        source, _ = self.source(1)
        output = self.folder / 'sound.m4a'
        worker.export_audio(source, output, lambda _: None)
        self.check_record_stays_out_of_tags(output)

    @unittest.skipUnless(shutil.which('qt-faststart'), 'qt-faststart is not installed')
    def test_named_covers_pass_through_a_library_package(self):
        extensions = ['.mp4', '.mov']
        if all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))):
            extensions.append('.mkv')
        for count in (1, 2):
            source, pictures = self.source(count)
            for extension in extensions:
                with self.subTest(count=count, extension=extension):
                    packaged = self.package(source, extension)
                    self.assertEqual(self.covers(packaged),
                                     (pictures, ['cover.jpg', 'small_cover.png'][:count]))
                    self.check_record_stays_out_of_tags(packaged)

    @unittest.skipUnless(shutil.which('qt-faststart'), 'qt-faststart is not installed')
    def test_a_supplied_poster_goes_in_front_and_every_earlier_picture_stays(self):
        source, pictures = self.source(2)
        movie = source.with_suffix('.mkv')
        names = ['cover.jpg', 'small_cover.png']
        for kind, name in (('jpg', 'cover-2.jpg'), ('png', 'cover.png')):
            poster = self.make(f'new.{kind}', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
            for origin in (source, movie):
                for extension in ('.mp4', '.mov'):
                    with self.subTest(kind=kind, origin=origin.suffix, extension=extension):
                        work = self.folder / f'{kind}-{origin.suffix[1:]}-{extension[1:]}'
                        work.mkdir()
                        copy = work / origin.name
                        shutil.copy(origin, copy)
                        packaged = self.package(copy, extension, {f'poster.{kind}': poster})
                        self.assertEqual(self.covers(packaged), ([poster, *pictures], [name, *names]))
                        record = worker.library.mp4_cover_details(packaged)
                        # The old front picture keeps its title. The new one has none.
                        self.assertEqual([entry.get('title') for entry in record], [None, 'Front cover', None])
                        self.check_record_stays_out_of_tags(packaged)
                        # The kept picture also reaches a later MKV copy, with its name and title.
                        later = work / 'later.mkv'
                        worker.remux(packaged, later, lambda _: None)
                        self.assertEqual(self.covers(later), ([poster, *pictures], [name, *names]))
                        titles = [worker.user_tags(s).get('title') for s in worker.probe(later)['streams']
                                  if s['disposition'].get('attached_pic')]
                        self.assertEqual(titles, [None, 'Front cover', None])

    @unittest.skipUnless(all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))),
                         'MKVToolNix is not installed')
    def test_an_mkv_package_leaves_the_pictures_as_they_were(self):
        source, pictures = self.source(2)
        movie = source.with_suffix('.mkv')
        poster = self.make('new.jpg', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
        for origin in (source, movie):
            with self.subTest(origin=origin.suffix):
                work = self.folder / f'mkv-{origin.suffix[1:]}'
                work.mkdir()
                copy = work / origin.name
                shutil.copy(origin, copy)
                packaged = self.package(copy, '.mkv', {'poster.jpg': poster})
                self.assertEqual(self.covers(packaged), (pictures, ['cover.jpg', 'small_cover.png']))
                self.assertEqual((packaged.parent / 'poster.jpg').read_bytes(), poster)

    def test_a_poster_held_further_back_moves_to_the_front_once(self):
        source, pictures = self.source(2)
        items = list(worker.library.atoms(dict(worker.library.inspect_mp4(io.BytesIO(source.read_bytes()))[3])[b'ilst']))
        changed = worker.library.with_front_cover(items, pictures[1])
        held = dict(worker.library.atoms(b''.join(worker.library.box(*item) for item in changed)))
        self.assertEqual([value[8:] for _, value in worker.library.atoms(held[b'covr'])], pictures[::-1])
        output = self.make('moved.mp4', '-i', source, '-map', '0:v:0', '-map', '0:a', '-c', 'copy')
        details = worker.library.mp4_cover_details(source)
        worker.library.write_mp4_covers(output, pictures[::-1], details[::-1])
        worker.library.verify_cover_pictures(source, output, pictures[1])
        self.assertNotIn('cover pictures', worker.recording_details.lost(source, output, cover=pictures[1]))

    def test_losing_an_earlier_picture_or_its_name_is_still_caught(self):
        source, pictures = self.source(2)
        poster = self.make('new.jpg', '-f', 'lavfi', '-i', 'smptebars=s=100x150', '-frames:v', '1').read_bytes()
        details = worker.library.mp4_cover_details(source)
        front = {'filename': 'cover-2.jpg', 'mimetype': 'image/jpeg'}
        for name, written, kept in (
                ('replaced', [poster, pictures[1]], [front, details[1]]),
                ('dropped', [poster, pictures[0]], [front, details[0]]),
                ('renamed', [poster, *pictures], [front, details[0], {'filename': 'other.png'}]),
                ('undescribed', [poster, *pictures], [front, {'filename': 'cover.jpg'}, details[1]])):
            with self.subTest(name=name):
                # A plain copy leaves the movie index at the end, where the pictures can be rewritten.
                output = self.make(f'{name}.mp4', '-i', source, '-map', '0:v:0', '-map', '0:a', '-c', 'copy')
                worker.library.write_mp4_covers(output, written, kept)
                with self.assertRaisesRegex(ValueError, 'cover'):
                    worker.library.verify_cover_pictures(source, output, poster)
                lost = worker.recording_details.lost(source, output, cover=poster)
                self.assertIn('cover picture names', lost)
                self.assertEqual('cover pictures' in lost, name in ('replaced', 'dropped'))

    def test_custom_tags_are_compared_one_by_one_and_named_in_words(self):
        source, _ = self.source(2)
        tagged = self.folder / 'tagged.mp4'
        shutil.copy(source, tagged)
        movie = worker.probe(source)
        record = worker.library.from_embedded(source, lambda _: movie)
        worker.library.write_mp4(tagged, record, worker.library.dimensions(movie))
        details = worker.recording_details
        # Extra tags in the output are not losses, and the cover names are still found beside them.
        self.assertNotIn('cover picture names', details.lost(source, tagged))
        self.assertFalse([name for name in details.lost(source, tagged) if 'custom tag' in name])
        missing = details.lost(tagged, source)
        for label in ('Library Metadata', 'Video Resolution'):
            self.assertIn(f'the custom tag “{label}” (org.meedyasuite.metadata)', missing)
        self.assertNotIn('cover picture names', missing)
        plain = self.make('plain.mp4', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        missing = details.lost(source, plain)
        self.assertEqual([name for name in missing if 'cover' in name], ['cover picture names', 'cover pictures'])
        self.assertNotIn('----', ' '.join(missing))

class RetitleTests(unittest.TestCase):
    def test_earlier_titles_go_and_other_languages_stay(self):
        library = worker.library
        box, boxes = library.box, library.encode_boxes

        def text(*entries):
            return b''.join(struct.pack('>HH', len(value), language) + value for language, value in entries)

        keys = box(b'keys', bytes(4) + struct.pack('>I', 2) + box(b'mdta', b'title') + box(b'mdta', b'other'))
        listed = box(b'ilst', box(struct.pack('>I', 1), library.data('Old'))
                     + box(struct.pack('>I', 2), library.data('Kept')))
        keyed = box(b'hdlr', bytes(8) + b'mdta' + bytes(13)) + keys + listed
        user = boxes([(b'\xa9nam', text((0x15c7, b'Old'), (0x1a41, b'Ancien'))), (b'\xa9mak', text((0, b'Maker')))])
        movie = [(b'meta', keyed), (b'udta', user)]
        changed = library.retitled_movie(movie, 'New')
        self.assertEqual(library.movie_titles(changed), ['Ancien'])
        self.assertNotIn(b'Old', boxes(changed))
        for value in (b'Ancien', b'Maker', b'Kept', b'other'):
            self.assertIn(value, boxes(changed))


class MetadataTitleTests(GeneratedFileTests):
    def test_an_edited_title_replaces_the_old_one(self):
        cases = (('plain.mov', ()), ('keyed.mov', ('-movflags', 'use_metadata_tags')),
                 ('keyed.mp4', ('-movflags', 'use_metadata_tags')))
        for name, flags in cases:
            with self.subTest(name=name):
                source = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=Old title',
                                   *flags)
                movie = worker.probe(source)
                record = worker.library.from_embedded(source, lambda _: movie)
                document = worker.metadata_editor_document(source, movie, record)
                state = worker.track_editor_state(source, movie, document['tracks'])
                folder = self.folder / f'out-{name}'
                folder.mkdir()
                edits = {'revision': document['revision'], 'destination': str(folder),
                         'fields': {'title': 'New title'}, 'tracks': {}}
                with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
                    worker.save_metadata_editor(source, record, document, edits, None, None, state)
                output, = folder.glob(f'*/{name}')
                self.assertEqual(worker.probe(output)['format']['tags']['title'], 'New title')
                self.assertNotIn(b'Old title', output.read_bytes())

    def test_a_looked_up_title_is_not_put_back_or_counted_as_lost(self):
        for flags in ((), ('-movflags', 'use_metadata_tags')):
            with self.subTest(flags=flags):
                name = f'looked{len(flags)}.mov'
                source = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=Old title',
                                   '-metadata', 'com.apple.quicktime.model=Phone', *flags)
                target = self.folder / f'remux-{name}'
                worker.remux(source, target, lambda _: None)
                record = worker.library.from_embedded(source, worker.probe)
                record['title'] = 'New title'
                folder = self.folder / f'package-{name}'
                worker.library.package(target, folder, record, worker.probe, faststart=worker.tool('qt-faststart'))
                packaged = folder / target.name
                worker.keep_recording_details(source, packaged, lambda _: None,
                                              title=worker.new_title(source, record))
                self.assertEqual(worker.probe(packaged)['format']['tags']['title'], 'New title')
                self.assertNotIn(b'Old title', packaged.read_bytes().split(b'Library Metadata')[0])


@unittest.skipUnless(shutil.which('mkvmerge') and shutil.which('mkvextract') and shutil.which('mkvpropedit'),
                     'MKVToolNix is not installed')
class SegmentTitleTests(GeneratedFileTests):
    def source(self, title=True):
        draft = self.make('draft.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        tags = self.folder / 'tags.xml'
        tags.write_text('<Tags><Tag><Targets><TargetTypeValue>70</TargetTypeValue></Targets><Simple>'
                        '<Name>TITLE</Name><String>Tag title</String></Simple></Tag></Tags>', encoding='utf-8')
        movie = self.folder / f'titled-{title}.mkv'
        subprocess.run(('mkvmerge', '-q', *(('--title', 'Segment title') if title else ()), '--global-tags',
                        str(tags), '-o', str(movie), str(draft)), check=True, capture_output=True)
        return movie

    def test_segment_title_and_title_tag_stay_apart(self):
        for title in (True, False):
            with self.subTest(title=title):
                source = self.source(title)
                output = self.folder / f'out-{title}.mkv'
                worker.remux(source, output, lambda _: None)
                self.assertEqual(worker.stereo_video.mkv_segment_title(output), 'Segment title' if title else None)
                root = worker.read_matroska_tags(output, shutil.which('mkvextract'), self.folder / 'check.xml')
                (tag, entries), = worker.global_title_tags(root)
                self.assertEqual((tag.findtext('Targets/TargetTypeValue'), entries[0].findtext('String')),
                                 ('70', 'Tag title'))

    def test_tags_aimed_at_chapters_editions_and_attachments_stay(self):
        draft = self.make('draft.mkv', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        font = self.folder / 'font.ttf'
        font.write_bytes(b'font')
        picture = self.make('cover.jpg', '-f', 'lavfi', '-i', 'testsrc=s=60x60', '-frames:v', '1')
        chapters = self.folder / 'chapters.xml'
        atom = ('<ChapterAtom><ChapterUID>{}</ChapterUID><ChapterTimeStart>00:00:00.{}</ChapterTimeStart>'
                '<ChapterTimeEnd>00:00:{}</ChapterTimeEnd><ChapterDisplay><ChapterString>{}</ChapterString>'
                '</ChapterDisplay></ChapterAtom>')
        chapters.write_text('<?xml version="1.0"?><Chapters><EditionEntry><EditionUID>111</EditionUID>'
                            + atom.format(201, '000', '00.500', 'First') + atom.format(202, '500', '01.000', 'Second')
                            + '</EditionEntry></Chapters>', encoding='utf-8')
        movie = self.folder / 'aimed.mkv'
        subprocess.run(('mkvmerge', '-q', '-o', str(movie), '--title', 'Segment title', '--chapters', str(chapters),
                        '--attachment-mime-type', 'application/x-truetype-font', '--attach-file', str(font),
                        '--attachment-mime-type', 'image/jpeg', '--attach-file', str(picture), str(draft)),
                       check=True, capture_output=True)
        identities = {name: str(identity) for identity, name, _ in worker.stereo_video.mkv_attachments(movie)}
        wanted = [('TargetTypeValue', '70', {'TITLE': 'Tag title'}),
                  ('ChapterUID', '202', {'COMMENT': 'Chapter note', 'TITLE': 'Chapter tag title'}),
                  ('EditionUID', '111', {'COMMENT': 'Edition note'}),
                  ('AttachmentUID', identities[b'font.ttf'], {'COMMENT': 'Font note'}),
                  ('AttachmentUID', identities[b'cover.jpg'], {'COMMENT': 'Cover note'})]
        tags = self.folder / 'tags.xml'
        tags.write_text('<Tags>' + ''.join(
            f'<Tag><Targets><{kind}>{value}</{kind}></Targets>'
            + ''.join(f'<Simple><Name>{name}</Name><String>{text}</String></Simple>' for name, text in entries.items())
            + '</Tag>' for kind, value, entries in wanted) + '</Tags>', encoding='utf-8')
        subprocess.run(('mkvpropedit', '-q', str(movie), '--tags', f'global:{tags}'), check=True, capture_output=True)
        output = self.folder / 'aimed-out.mkv'
        worker.remux(movie, output, lambda _: None)
        copies = {name: str(identity) for identity, name, _ in worker.stereo_video.mkv_attachments(output)}
        expected = worker.Counter()
        for kind, value, entries in wanted[1:]:
            if kind == 'AttachmentUID':
                value = copies[next(name for name, old in identities.items() if old == value)]
            for name, text in entries.items():
                expected[(((kind, value),), (name, text, '', ()))] += 1
        root = worker.read_matroska_tags(output, shutil.which('mkvextract'), self.folder / 'check.xml')
        self.assertEqual(worker.targeted_entries(root), expected)
        self.assertEqual([entry.findtext('String') for _, entries in worker.global_title_tags(root)
                          for entry in entries], ['Tag title'])
        whole = [entry.findtext('Name') for tag in root.findall('Tag') if worker.about_whole_file(tag)
                 for entry in tag.findall('Simple')]
        self.assertNotIn('COMMENT', whole)
        self.assertEqual(worker.stereo_video.mkv_segment_title(output), 'Segment title')

    def test_mp4_keeps_both_titles(self):
        output = self.folder / 'out.mp4'
        worker.remux(self.source(), output, lambda _: None)
        tags = {key.lower(): value for key, value in worker.probe(output)['format']['tags'].items()}
        self.assertEqual((tags['title'], tags['segment_title']), ('Tag title', 'Segment title'))

    def test_without_the_tools_nothing_is_replaced(self):
        source = self.source()
        output = self.folder / 'refused.mkv'
        with patch.object(worker, 'matroska_chapter_tools', return_value=None), \
                self.assertRaisesRegex(RuntimeError, 'MKVToolNix is needed'):
            worker.remux(source, output, lambda _: None)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()


class ChapterGapTests(unittest.TestCase):
    def chapters(self, *times):
        return [{'start_time': str(start), 'end_time': str(end), 'tags': {'title': f'T{number}'}}
                for number, (start, end) in enumerate(times, 1)]

    def test_only_an_end_before_the_next_start_moves(self):
        # A gap, ends that meet, an overlap, a gap within the checks' allowance, and the last chapter.
        chapters = self.chapters((0, 1), (2, 3), (3, 5), (4, '5.999'), (6, 7))
        changed = worker.close_chapter_gaps(chapters)
        self.assertEqual([(c['start_time'], c['end_time']) for c in chapters],
                         [('0', '2'), ('2', '3'), ('3', '5'), ('4', '6'), ('6', '7')])
        self.assertEqual(changed, [(1, 'T1', Fraction(1))])


@unittest.skipUnless(apple_check.SWIFTC, 'swiftc is not installed')
class ChapterGapRemuxTests(GeneratedFileTests):
    """MP4 and MOV end each chapter where the next starts (#81). Anything else that differs still stops the job."""

    CHAPTERS = [(0, 1000, 'a'), (2000, 2500, 'b'), (3000, 4000, 'c')]
    CLOSED = [(0, 2, 'a'), (2, 3, 'b'), (3, 4, 'c')]

    def source(self):
        base = media.make_clip(self.folder / 'base.mp4')
        return media.add_text(base, self.folder / 'gaps.mkv', chapters=self.CHAPTERS)

    def remux(self, source, extension):
        output = self.folder / f'out{extension}'
        output.unlink(missing_ok=True)
        said = []
        with patch('sys.stdout', new_callable=io.StringIO):
            worker.remux(source, output, said.append)
        return output, said

    def test_gaps_are_closed_and_reported_and_apple_reads_the_same(self):
        source = self.source()
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output, said = self.remux(source, extension)
                self.assertIn(f'{extension[1:].upper()} cannot hold a gap between chapters, so 2 chapter(s) now end '
                              'where the next one starts: chapter 1 “a” (a gap of 1.000 s closed); chapter 2 “b” '
                              '(a gap of 0.500 s closed). Chapter names and starts are kept. Choose MKV to keep the '
                              'gaps.', said)
                found = [(float(c['start_time']), float(c['end_time']), c['tags']['title'])
                         for c in worker.probe(output)['chapters']]
                self.assertEqual(found, self.CLOSED)
                self.assertEqual(apple_check.chapters(output), self.CLOSED)
        output, said = self.remux(source, '.mkv')
        self.assertFalse([line for line in said if 'gap' in line])
        self.assertEqual([float(c['end_time']) for c in worker.probe(output)['chapters']], [1, 2.5, 4])

    def test_a_wrong_chapter_in_the_new_file_is_caught(self):
        source = self.source()
        real = worker.run
        faults = {'middle start': [(0, 1000, 'a'), (2500, 2600, 'b'), (3000, 4000, 'c')],
                  'last start': [(0, 1000, 'a'), (2000, 2500, 'b'), (3100, 4000, 'c')],
                  'last end': [(0, 1000, 'a'), (2000, 2500, 'b'), (3000, 3800, 'c')],
                  'name': [(0, 1000, 'a'), (2000, 2500, 'x'), (3000, 4000, 'c')]}
        for fault, chapters in faults.items():
            wrong = self.folder / 'wrong.ffmeta'
            wrong.write_text(';FFMETADATA1\n' + ''.join(
                f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={end}\ntitle={title}\n'
                for start, end, title in chapters), encoding='utf-8')

            # Make the export write these chapters instead of the source's.
            def tampered(*command):
                command = list(command)
                if '-map_chapters' in command and command[-1].endswith('.mp4'):
                    command[command.index('-map_chapters') + 1] = str(command.count('-i'))
                    after = max(at for at, value in enumerate(command) if value == '-i') + 2
                    command[after:after] = ['-f', 'ffmetadata', '-i', str(wrong)]
                return real(*command)

            with self.subTest(fault=fault), patch.object(worker, 'run', side_effect=tampered), \
                    self.assertRaisesRegex(RuntimeError, 'Chapter [123] timing or metadata changed'):
                self.remux(source, '.mp4')
            self.assertFalse((self.folder / 'out.mp4').exists())


class OrdinaryTagTests(GeneratedFileTests):
    """MP4 and MOV tags in an iTunes-style list, which a remux must write back and not report as lost."""
    TAGS = {'title': 'Ordinary title', 'artist': 'An artist', 'comment': 'A comment', 'date': '2020-03-04T05:06:07Z'}

    def tagged(self, name):
        extra = [part for key, value in self.TAGS.items() for part in ('-metadata', f'{key}={value}')]
        return self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', *extra)

    def listed(self, name):
        """A file whose list also holds numbers, a QuickTime-only tag and custom tags under two domains."""
        library = worker.library
        path = self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac')
        data, freeform = library.data, library.freeform
        items = [(b'\xa9nam', data('Listed')), (b'stik', data(bytes([9]), 21)), (b'hdvd', data(bytes([2]), 21)),
                 (b'tves', data(bytes([3]), 21)), (b'\xa9des', data('Described')),
                 (b'trkn', data(struct.pack('>HHHH', 0, 3, 12, 0), 0)),
                 (b'----', freeform('Own Tag', 'first value', b'x.example')),
                 (b'----', freeform('Own Tag', 'second value', b'y.example'))]
        with path.open('r+b') as file:
            offset, _, movie = library.mp4_movie_index(file)
            meta = [(b'hdlr', bytes(8) + b'mdirappl' + bytes(9)), (b'ilst', library.encode_boxes(items))]
            movie = [entry for entry in movie if entry[0] != b'udta']
            movie.append((b'udta', library.box(b'meta', bytes(4) + library.encode_boxes(meta))))
            file.seek(offset)
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            file.truncate()
        return path, items

    def check(self, path):
        tags = {key.lower(): value for key, value in worker.probe(path)['format']['tags'].items()}
        # Each value is held once, so that no player reads it twice.
        self.assertEqual({key: tags.get(key) for key in self.TAGS}, self.TAGS, path.name)

    def test_ordinary_tags_survive_every_remux(self):
        for kind in ('mp4', 'mov'):
            source = self.tagged(f'tagged.{kind}')
            for extension in ('.mp4', '.mov', '.mkv'):
                with self.subTest(kind=kind, extension=extension):
                    output = self.folder / f'{kind}-copy{extension}'
                    worker.remux(source, output, lambda _: None)
                    self.check(output)
                    again = self.folder / f'{kind}-again-{extension[1:]}.mkv'
                    worker.remux(output, again, lambda _: None)
                    self.check(again)

    def test_list_entries_are_written_back_exactly(self):
        source, items = self.listed('list.mp4')
        for extension in ('.mp4', '.mov', '.m4a'):
            with self.subTest(extension=extension):
                output = self.folder / f'copy{extension}'
                (worker.export_audio if extension == '.m4a' else worker.remux)(source, output, lambda _: None)
                with output.open('rb') as file:
                    held = list(worker.library.atoms(dict(worker.library.inspect_mp4(file)[3])[b'ilst']))
                for item in items:
                    self.assertIn(item, held)

    def test_list_entries_reach_mkv_as_tags(self):
        source, _ = self.listed('list.mp4')
        output = self.folder / 'copy.mkv'
        worker.remux(source, output, lambda _: None)
        tags = {key.lower(): value for key, value in worker.probe(output)['format']['tags'].items()}
        values = ';'.join(tags.values())
        for value in ('Listed', 'Described', 'first value', 'second value'):
            self.assertIn(value, values)
        self.assertEqual((tags['media_type'], tags['hd_video'], tags['track'], tags['quicktime_tves']),
                         ('9', '2', '3/12', '3'))
        self.assertEqual(worker.recording_details.lost(source, output), [])

    def test_a_missing_or_changed_tag_is_still_caught(self):
        source = self.tagged('tagged.mp4')
        for extension in ('.mp4', '.mkv'):
            with self.subTest(extension=extension):
                output = self.make(f'poorer{extension}', '-i', source, '-c', 'copy', '-metadata', 'artist=',
                                   '-metadata', 'comment=Another')
                lost = worker.recording_details.lost(source, output)
                self.assertTrue({'artist', 'comment'} <= set(lost), lost)
                self.assertNotIn('title', lost)

    def test_keyed_tags_reach_m4a(self):
        source = self.make('keyed.mp4', *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', 'title=T',
                           '-metadata', 'artist=A', '-movflags', 'use_metadata_tags')
        output = self.folder / 'sound.m4a'
        worker.export_audio(source, output, lambda _: None)
        tags = worker.probe(output)['format']['tags']
        self.assertEqual((tags['title'], tags['artist']), ('T', 'A'))

    def test_a_plain_copy_to_mov_reads_each_value_once(self):
        output = self.folder / 'plain.mov'
        worker.copy_plain(self.tagged('tagged.mp4'), output, lambda _: None)
        self.check(output)

    @unittest.skipUnless(shutil.which('qt-faststart'), 'qt-faststart is not installed')
    def test_a_tagged_file_can_be_packaged_and_copied_again(self):
        source = self.tagged('tagged.mp4')
        record = worker.library.from_embedded(source, worker.probe)
        extensions = ['.mp4', '.mov']
        if all(map(shutil.which, ('mkvmerge', 'mkvextract', 'mkvpropedit'))):
            extensions.append('.mkv')
        for extension in extensions:
            with self.subTest(extension=extension):
                target = self.folder / f'staged-{extension[1:]}{extension}'
                worker.remux(source, target, lambda _: None)
                chosen = dict(record, comment='A looked-up comment')
                tools = worker.matroska_package_tools() if extension == '.mkv' else None
                folder = self.folder / f'package-{extension[1:]}'
                resolution = worker.library.package(
                    target, folder, chosen, worker.probe, matroska_tools=tools,
                    faststart=None if tools else worker.tool('qt-faststart'))
                packaged = folder / target.name
                worker.keep_recording_details(source, packaged, lambda _: None,
                                              title=worker.new_title(source, chosen), packaged=(chosen, resolution))
                tags = {key.lower().removeprefix('movie/'): value
                        for key, value in worker.probe(packaged)['format']['tags'].items()}
                self.assertEqual(tags['comment'], 'A looked-up comment')
                if extension != '.mkv':
                    # The package record holds the day alone, but the file keeps its own full date.
                    self.assertEqual(tags['date'], self.TAGS['date'])
                    # A package that lost a tag it did not set would still be stopped.
                    self.assertIn('release date', worker.recording_details.lost(
                        source, self.make(f'undated-{extension[1:]}{extension}', '-i', packaged, '-c', 'copy',
                                          '-metadata', 'date=1999'), packaged=(chosen, resolution)))
                # A file already tagged by a library package is copied like any other.
                for second in extensions:
                    output = self.folder / f'tagged-{extension[1:]}-copy{second}'
                    worker.remux(packaged, output, lambda _: None)
                    self.assertTrue(output.is_file())


class CreationDateTests(GeneratedFileTests):
    """A creation date held twice by MP4 or MOV must become one date in MKV, and come back."""
    WHEN = '2019-03-04T05:06:07.000000Z'

    def dated(self, name, value='2019-03-04T05:06:07Z', *flags):
        return self.make(name, *VIDEO, *SOUND, *PICTURE, '-c:a', 'aac', '-metadata', f'creation_time={value}',
                         *flags)

    def tags(self, path):
        return {key.lower(): value for key, value in worker.probe(path)['format'].get('tags', {}).items()}

    def test_round_trips_keep_the_date_of_the_file_and_its_tracks(self):
        source = self.dated('dated.mkv')
        for position, extension in enumerate(('.mp4', '.mkv', '.mp4', '.mov', '.mkv', '.mov', '.mkv')):
            output = self.folder / f'step{position}{extension}'
            worker.remux(source, output, lambda _: None)
            self.assertEqual(worker.recording_details.moments(self.tags(output)['creation_time']),
                             worker.recording_details.moments(self.WHEN), output.name)
            for stream in worker.probe(output)['streams']:
                tags = worker.user_tags(stream)
                if position:
                    key = 'source_creation_time' if extension == '.mkv' else 'creation_time'
                    self.assertEqual(tags.get(key), self.WHEN, (output.name, stream['index']))
            source = output

    def test_a_track_keeps_its_own_date(self):
        source = self.dated('draft.mp4')
        with source.open('rb') as file:
            _, _, movie = worker.library.mp4_movie_index(file)
        numbers = [worker.library.mp4_track_header(list(worker.library.atoms(value)))[0]
                   for kind, value in movie if kind == b'trak']
        own = '2001-02-03T04:05:06.000000Z'
        worker.library.write_mp4_track_dates(source, {numbers[1]: worker.library.mp4_time(own)})
        for position, extension in enumerate(('.mkv', '.mp4')):
            output = self.folder / f'own{position}{extension}'
            worker.remux(source, output, lambda _: None)
            source = output
        self.assertEqual([worker.user_tags(stream)['creation_time'] for stream in worker.probe(output)['streams']],
                         [self.WHEN, own])

    def test_a_second_date_or_a_time_zone_is_kept(self):
        for value in ('2019-03-04T06:06:07+0100', '2020-01-02T03:04:05Z'):
            with self.subTest(value=value):
                draft = self.dated(f'keyed-{value[:4]}.mp4', value, '-movflags', 'use_metadata_tags')
                data = bytearray(draft.read_bytes())
                # Give the movie header the first moment, leaving the keyed date as written.
                at = data.index(b'mvhd') + 8
                data[at:at + 4] = struct.pack('>I', worker.library.mp4_time(self.WHEN))
                draft.write_bytes(data)
                output = self.folder / f'{draft.stem}.mkv'
                worker.remux(draft, output, lambda _: None)
                self.assertEqual(self.tags(output)['creation_time'], self.WHEN)
                self.assertEqual(self.tags(output)['quicktime_creation_time'], value)

    def test_losing_a_date_is_still_caught(self):
        def movie(**tags):
            return {'format': {'format_name': 'matroska,webm', 'tags': tags}, 'streams': []}

        both = movie(creation_time=f'{self.WHEN};2020-01-02T03:04:05Z')
        for after in (movie(), movie(creation_time=self.WHEN),
                      movie(creation_time='2021-01-01T00:00:00.000000Z')):
            with self.assertRaisesRegex(RuntimeError, 'creation_time'):
                worker.verify_metadata(both, after)
        worker.verify_metadata(movie(creation_time=f'{self.WHEN};{self.WHEN}'), movie(creation_time=self.WHEN))
        zoned = movie(creation_time=f'{self.WHEN};2019-03-04T06:06:07+0100')
        with self.assertRaisesRegex(RuntimeError, 'creation_time'):
            worker.verify_metadata(zoned, movie(creation_time=self.WHEN))

    def test_one_moment_written_two_ways_still_dates_a_join(self):
        value = f'{self.WHEN};2019-03-04T05:06:07Z'
        self.assertEqual(worker.recorded_date({'format': {'tags': {'creation_time': value}}}),
                         '2019-03-04T05:06:07Z')

