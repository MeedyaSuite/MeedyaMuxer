# Check that an MKV made from an MKV keeps every Matroska feature, and says so when it cannot (D-058, #130).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests with small generated files. Each is skipped when the media tools it needs are missing."""
import bz2
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import matroska_details
import matroska_fixtures as fixtures
import matroska_keep
import remux_helper as worker

# What the generated file holds that neither FFmpeg nor MKVToolNix's header editor can write into a copy.
UNWRITABLE = ['the codec setup data of track 2', 'the file family identifier', 'the menu chapter translation']


def packets(path):
    """Every packet's track, times and content, in a form that does not depend on where it sits in the file."""
    text = fixtures.run(fixtures.TOOLS['ffprobe'], '-v', 'error', '-show_packets', '-show_entries',
                        'packet=stream_index,pts,dts,duration,data_hash', '-show_data_hash', 'sha256', '-of',
                        'csv', path)
    return sorted(text.splitlines())


@unittest.skipIf(fixtures.MISSING or not fixtures.has_encoder('libvpx-vp9')
                 or not fixtures.has_encoder('libopus'), 'FFmpeg, MKVToolNix, VP9 or Opus is missing')
class MatroskaKeepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.shared = Path(folder.name)
        cls.source = fixtures.rich_matroska(cls.shared / 'rich.mkv')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.asked = []
        saved = dict(worker.detail_approval)
        self.addCleanup(worker.detail_approval.update, saved)
        worker.detail_approval.update(accepted=set(), confirm=lambda names: self.asked.extend(names) or True)

    def remux(self, name='out.mkv', source=None, **options):
        output = self.folder / name
        worker.remux(source or self.source, output, lambda _: None, **options)
        return output

    def test_the_fixture_holds_the_features(self):
        document = matroska_details.read(self.source)
        editions = matroska_details.children(document[matroska_details.CHAPTERS], 'EditionEntry')
        self.assertEqual(len(editions), 3)
        self.assertEqual(len(matroska_details.tracks(document)), 5)
        self.assertEqual(len(document[matroska_details.ATTACHMENTS]), 3)
        self.assertEqual(matroska_keep.differences(self.source, self.source), [])

    def test_a_plain_remux_keeps_everything_it_can_and_asks_about_the_rest(self):
        output = self.remux()
        self.assertEqual(self.asked, UNWRITABLE)
        self.assertEqual(matroska_keep.differences(self.source, output), UNWRITABLE)
        self.assertEqual(packets(output), packets(self.source))
        before, after = matroska_details.read(self.source), matroska_details.read(output)
        self.assertEqual(matroska_details.blocks(self.source), matroska_details.blocks(output))
        for section in (matroska_details.CHAPTERS, matroska_details.ATTACHMENTS):
            self.assertEqual(matroska_keep._flat(before[section]), matroska_keep._flat(after[section]))
        for element in ('SegmentUUID', 'PrevUUID', 'NextUUID', 'SegmentFilename', 'PrevFilename',
                        'NextFilename', 'Title', 'DateUTC'):
            self.assertEqual(matroska_details.get(after[matroska_details.INFO], element),
                             matroska_details.get(before[matroska_details.INFO], element), element)
        self.assertEqual([matroska_details.get(track, 'TrackUID') for track in matroska_details.tracks(after)],
                         list(fixtures.TRACK_UIDS))

    def test_what_cannot_be_kept_is_known_beforehand(self):
        self.assertLessEqual(set(matroska_keep.expected_losses(self.source)), set(UNWRITABLE))
        self.assertEqual(sorted(matroska_keep.expected_losses(self.source)), UNWRITABLE)
        self.assertEqual(worker.predicted_detail_loss(self.source, {'MKV': {}})['MKV'], UNWRITABLE)

    def test_nothing_is_saved_without_agreement(self):
        worker.detail_approval.update(accepted=set(), confirm=None)
        with self.assertRaisesRegex(RuntimeError, 'would not keep: the codec setup data of track 2'):
            self.remux()
        self.assertFalse((self.folder / 'out.mkv').exists())

    def test_agreed_losses_let_a_queued_job_finish(self):
        worker.detail_approval.update(accepted=set(UNWRITABLE), confirm=None)
        self.assertTrue(self.remux().is_file())

    def test_a_dropped_feature_fails_the_job(self):
        restore = matroska_keep.restore

        def damaged(source, written, *arguments, **options):
            restore(source, written, *arguments, **options)
            fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', written, '--edit', 'info',
                         '--delete', 'next-uid')

        worker.detail_approval.update(accepted=set(UNWRITABLE), confirm=None)
        with patch.object(matroska_keep, 'restore', damaged), \
                self.assertRaisesRegex(RuntimeError, 'would not keep: the link to the next file'):
            self.remux()
        self.assertFalse((self.folder / 'out.mkv').exists())

    def test_each_kind_of_loss_is_named(self):
        for change, name in (
                (('--chapters', ''), 'the chapter sets'),
                (('--tags', 'all:'), 'tag about'),
                (('--delete-attachment', '=7001'), 'font.ttf'),
                (('--edit', 'track:1', '--delete', 'display-width'), 'picture properties|display width'),
                (('--edit', 'track:3', '--set', 'flag-commentary=0'), 'commentary')):
            with self.subTest(change=change):
                damaged = self.folder / 'damaged.mkv'
                shutil.copyfile(self.source, damaged)
                fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', damaged, *change)
                self.assertRegex(' / '.join(matroska_keep.differences(self.source, damaged)), name)

    def test_a_date_with_fractions_of_a_second_is_kept_exactly(self):
        for nanoseconds in (731_221_567_123_456_000, 731_221_567_123_456_789, -86_399_500_000_001):
            with self.subTest(nanoseconds=nanoseconds):
                source = self.folder / 'fraction.mkv'
                shutil.copyfile(self.source, source)
                matroska_details.set_date(source, nanoseconds)
                for name, copy in (('remux', lambda output: worker.remux(source, output, lambda _: None)),
                                   ('plain', lambda output: worker.copy_plain(
                                       source.rename(source.with_suffix('.mk3d')), output, lambda _: None))):
                    output = self.folder / f'{name}-{nanoseconds}.mkv'
                    self.asked.clear()
                    copy(output)
                    self.assertEqual(self.asked, UNWRITABLE)
                    info = matroska_details.read(output)[matroska_details.INFO]
                    self.assertEqual(matroska_details.get(info, 'DateUTC'), nanoseconds)
                    self.assert_checksum_of_information(output)

    def assert_checksum_of_information(self, path):
        data = path.read_bytes()
        with open(path, 'rb') as file:
            length = file.seek(0, 2)
            start, end = matroska_details._segment(file, length)
            file.seek(start)
            while header := matroska_details._next(file, end, length):
                identity, size, begin = header
                if identity == matroska_details.INFO and data[begin:begin + 2] == b'\xbf\x84':
                    self.assertEqual(int.from_bytes(data[begin + 2:begin + 6], 'little'),
                                     zlib.crc32(data[begin + 6:begin + size]))
                file.seek(begin + (size or 0))

    def test_a_changed_date_is_still_a_loss(self):
        damaged = self.folder / 'damaged.mkv'
        shutil.copyfile(self.source, damaged)
        info = matroska_details.read(self.source)[matroska_details.INFO]
        matroska_details.set_date(damaged, matroska_details.get(info, 'DateUTC') + 1)
        self.assertEqual(matroska_keep.differences(self.source, damaged), ['the file date'])

    def test_updating_the_same_file_keeps_everything(self):
        movie = self.folder / 'same.mkv'
        shutil.copyfile(self.source, movie)
        worker.remux(movie, movie, lambda _: None, replace_revision=worker.file_revision(movie))
        self.assertEqual(matroska_keep.differences(self.source, movie), UNWRITABLE)

    def test_tags_about_chapters_stay_there_when_the_file_has_no_title_tag(self):
        # FFmpeg reports such a tag as the whole file's (#101), and added a copy of a nested one (#102).
        source = self.folder / 'untitled.mkv'
        shutil.copyfile(self.source, source)
        tags = self.folder / 'tags.xml'
        tags.write_text(
            '<Tags><Tag><Targets><EditionUID>503</EditionUID></Targets><Simple><Name>TITLE</Name>'
            '<String>Edition title</String></Simple></Tag><Tag><Targets><ChapterUID>111</ChapterUID>'
            '<ChapterUID>112</ChapterUID></Targets><Simple><Name>ARTIST</Name><String>Two</String><Simple>'
            '<Name>SORT_WITH</Name><String>Chapters</String></Simple></Simple></Tag></Tags>', encoding='utf-8')
        fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', source, '--tags', f'all:{tags}')
        output = self.remux(source=source)
        self.assertEqual(matroska_keep.differences(source, output), UNWRITABLE)

    def test_added_subtitles_and_lyrics_leave_the_source_tracks_whole(self):
        # An attached font before an added track used to stop the job (#99).
        lyrics = self.folder / 'words.lrc'
        lyrics.write_text('[00:00.50]Hello\n[00:01.50]There\n', encoding='utf-8')
        output = self.remux(lyrics=(lyrics, 'eng'), mkv_subtitle_codec='ass')
        self.assertEqual(self.asked, UNWRITABLE)
        tracks = matroska_details.tracks(matroska_details.read(output))
        self.assertEqual(len(tracks), 7)
        self.assertEqual(matroska_details.get(tracks[5], 'LanguageBCP47'), 'sr-Latn')

    def test_reordered_and_left_out_tracks_keep_their_tags(self):
        output = self.remux(exclude_subtitles=True)
        self.assertEqual(self.asked, UNWRITABLE)
        document = matroska_details.read(output)
        aimed = [value for _, _, targets, _ in matroska_keep._tag_entries(document)
                 for kind, value in targets if kind == 'TagTrackUID']
        self.assertNotIn(fixtures.TRACK_UIDS[4], aimed)
        self.assertIn(fixtures.TRACK_UIDS[0], aimed)
        ordered = self.remux('ordered.mkv', track_order=[1, 0, 3, 2, 4, 5, 6, 7])
        identifiers = [matroska_details.get(track, 'TrackUID')
                       for track in matroska_details.tracks(matroska_details.read(ordered))]
        self.assertEqual(identifiers, [1002, 1001, 1004, 1003, 1005])

    @unittest.skipUnless(fixtures.has_encoder('aac_at'), 'The Apple AAC encoder is missing')
    def test_an_added_sound_copy_keeps_the_original_and_takes_its_tags(self):
        with patch.dict('os.environ', MEEDYA_AAC_ENCODER='aac_at'):
            worker.available_aac_encoder.cache_clear()
            self.addCleanup(worker.available_aac_encoder.cache_clear)
            source = self.folder / 'plain.mkv'
            # Without compressed subtitles, which a reduced FFmpeg build may not read.
            fixtures.run(fixtures.TOOLS['mkvmerge'], '--quiet', '-o', source, '--compression', '4:none',
                         self.source)
            worker.detail_approval.update(accepted=set(), confirm=lambda names: True)
            output = self.remux(source=source, aac_actions={3: 'add'})
        document = matroska_details.read(output)
        tracks = matroska_details.tracks(document)
        self.assertEqual(len(tracks), 6)
        companion = matroska_details.get(tracks[4], 'TrackUID')
        self.assertEqual(matroska_details.get(tracks[4], 'LanguageBCP47'), 'pt-BR')
        entries = [matroska_details.get(entry, 'TagString')
                   for _, _, targets, entry in matroska_keep._tag_entries(document)
                   if ('TagTrackUID', companion) in targets]
        self.assertIn('About track 4', entries)

    def test_a_plain_copy_of_a_3d_matroska_file_keeps_everything(self):
        source = self.folder / 'rich.mk3d'
        shutil.copyfile(self.source, source)
        output = self.folder / 'plain.mkv'
        worker.copy_plain(source, output, lambda _: None)
        self.assertEqual(self.asked, UNWRITABLE)

    def package(self, fields=(), **changes):
        tools = worker.matroska_package_tools()
        record = worker.library.from_embedded(self.source, worker.probe, tools[1])
        record.update(changes)
        target = self.folder / 'package'
        worker.library.package(self.source, target, record, worker.probe, {}, matroska_tools=tools,
                               edited_fields=set(fields))
        return record, matroska_details.read(target / self.source.name)

    def test_a_library_package_keeps_titles_nobody_changed(self):
        record, document = self.package()
        # FFprobe reports the title of one chapter set as the file's own.
        self.assertEqual(record['title'], 'Tag title')
        self.assertEqual(matroska_details.get(document[matroska_details.INFO], 'Title'), 'Segment title')

    def test_a_new_title_changes_both_titles_and_nothing_else(self):
        _, document = self.package({'title'}, title='New title')
        self.assertEqual(matroska_details.get(document[matroska_details.INFO], 'Title'), 'New title')
        found = [(targets, matroska_details.get(entry, 'TagString'))
                 for _, _, targets, entry in matroska_keep._tag_entries(document)
                 if matroska_details.get(entry, 'TagName') == 'TITLE']
        self.assertIn(((), 'New title'), found)
        self.assertIn(((('TagEditionUID', 503),), 'The reordered edition'), found)

    def test_a_package_that_drops_a_tag_is_not_saved(self):
        write = worker.library.write_matroska

        def damaged(path, *arguments, **options):
            result = write(path, *arguments, **options)
            fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', path, '--tags', 'track:1:')
            return result

        with patch.object(worker.library, 'write_matroska', damaged), \
                self.assertRaisesRegex(ValueError, 'would not keep: the COMMENT tag about a track'):
            self.package()


@unittest.skipIf(fixtures.MISSING, 'FFmpeg or MKVToolNix is missing')
class DefaultSoundTests(unittest.TestCase):
    """An MKV copy marks the best sound track of the default language and role (D-061) and changes no other flag."""

    # Language, channels and mkvmerge flags of each sound track. The third is the best English main track.
    SOUND = (('eng', 2, ('default-track-flag',)), ('eng', 2, ('original-flag',)), ('eng', 6, ()),
             ('eng', 8, ('commentary-flag',)), ('fre', 8, ('default-track-flag',)))
    FLAGS = [element for element, _ in matroska_keep.FLAGS.values()]

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        shared = Path(folder.name)
        # Sound alone would otherwise be timed finer than the usual thousandth of a second.
        command = [fixtures.TOOLS['mkvmerge'], '--quiet', '-o', shared / 'sound.mkv', '--timestamp-scale', '1000000']
        for number, (language, channels, flags) in enumerate(cls.SOUND):
            audio = shared / f'{number}.wav'
            fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=r=48000:d=1',
                         '-ac', str(channels), '-c:a', 'pcm_s16le', audio)
            command += ['--language', f'0:{language}', '--default-track-flag', f'0:{int("default-track-flag" in flags)}']
            for flag in flags:
                if flag != 'default-track-flag':
                    command += [f'--{flag}', '0:1']
            command.append(audio)
        fixtures.run(*command)
        cls.source = shared / 'sound.mkv'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / 'out.mkv'
        saved = dict(worker.detail_approval)
        self.addCleanup(worker.detail_approval.update, saved)
        worker.detail_approval.update(accepted=set(), confirm=None)

    def flags(self, path):
        """Each track's flags by identifier, with the value a missing flag stands for."""
        return {matroska_details.get(track, 'TrackUID'):
                {name: matroska_details.get(track, name, matroska_keep.DEFAULTS[name]) for name in self.FLAGS}
                for track in matroska_details.tracks(matroska_details.read(path))}

    def test_the_best_track_is_marked_and_no_other_flag_changes(self):
        before = self.flags(self.source)
        identifiers = list(before)
        worker.remux(self.source, self.output, lambda _: None)
        after = self.flags(self.output)
        for number, identifier in enumerate(identifiers):
            self.assertEqual(after[identifier], dict(before[identifier], FlagDefault=int(number == 2)), number)
        # The only differences from the source are the default marks changed on purpose.
        self.assertEqual(matroska_keep.differences(self.source, self.output),
                         [f'the default flag of track {number}' for number in (1, 3, 5)])

    def test_any_other_flag_change_stops_the_job(self):
        restore = matroska_keep.restore
        for track, change in ((1, 'flag-default=1'), (3, 'flag-default=0'), (2, 'flag-original=0'),
                              (4, 'flag-commentary=0')):
            with self.subTest(track=track, change=change):
                def damaged(source, written, *arguments, **options):
                    restore(source, written, *arguments, **options)
                    number = next(matroska_details.get(entry, 'TrackNumber') for entry in matroska_details.tracks(
                        matroska_details.read(written)) if matroska_details.get(entry, 'TrackUID') == wanted)
                    fixtures.run(fixtures.TOOLS['mkvpropedit'], '--quiet', written, '--edit', f'track:@{number}',
                                 '--set', change)

                wanted = list(self.flags(self.source))[track - 1]
                with patch.object(matroska_keep, 'restore', damaged), self.assertRaises(RuntimeError):
                    worker.remux(self.source, self.output, lambda _: None)
                self.assertFalse(self.output.exists())


@unittest.skipIf(fixtures.MISSING or not fixtures.has_encoder('dvdsub'), 'FFmpeg or MKVToolNix is missing')
class StoredCompressionTests(unittest.TestCase):
    """Compression stored in the source and dropped by a copy loses nothing, if every frame stays the same."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.source = fixtures.disc_subtitle_matroska(Path(folder.name) / 'disc.mkv')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        saved = dict(worker.detail_approval)
        self.addCleanup(worker.detail_approval.update, saved)
        # Nothing may be asked about or left out.
        worker.detail_approval.update(accepted=set(), confirm=None)

    def test_the_fixture_stores_compressed_tracks(self):
        tracks = matroska_details.tracks(matroska_details.read(self.source))
        self.assertEqual([matroska_details.get(track, 'CodecID') for track in tracks[2:]],
                         ['S_HDMV/PGS', 'S_VOBSUB'])
        for track in tracks[1:]:
            self.assertTrue(matroska_details.compression(track))

    @staticmethod
    def lacing(path):
        found = []
        with patch.object(matroska_details, '_frames',
                          lambda block, read=matroska_details._frames: found.append(block[3]) or read(block)):
            matroska_details.frame_digests(path, {2: matroska_details.compression(
                matroska_details.tracks(matroska_details.read(path))[1])})
        return found

    def test_the_sound_is_laced(self):
        self.assertTrue(any(flags & 0x06 for flags in self.lacing(self.source)))

    def test_nothing_is_asked_before_or_after_a_copy(self):
        self.assertEqual(matroska_keep.expected_losses(self.source), [])
        for name, copy in (('remux', worker.remux), ('plain', None)):
            output = self.folder / f'{name}.mkv'
            if copy:
                copy(self.source, output, lambda _: None)
            else:
                source = self.folder / 'disc.mk3d'
                shutil.copyfile(self.source, source)
                worker.copy_plain(source, output, lambda _: None)
            for track in matroska_details.tracks(matroska_details.read(output)):
                self.assertIsNone(matroska_details.get(track, 'ContentEncodings'))
            self.assertEqual(matroska_keep.differences(self.source, output), [])
            self.assertEqual(packets(output), packets(self.source))

    def test_without_the_frame_check_the_compression_still_counts(self):
        output = self.folder / 'out.mkv'
        worker.remux(self.source, output, lambda _: None)
        self.assertIn('header compression of track 3',
                      matroska_keep.differences(self.source, output, check_blocks=False))

    def damage(self, path):
        """Change one byte of the first PGS picture in an uncompressed copy."""
        data = bytearray(path.read_bytes())
        at = data.find(bytes((0, 0x80 | 60, 1, 0, 0)) * 4)
        self.assertGreater(at, 0)
        data[at + 2] = 2
        path.write_bytes(data)

    def test_a_changed_frame_is_named(self):
        output = self.folder / 'out.mkv'
        worker.remux(self.source, output, lambda _: None)
        self.damage(output)
        lost = matroska_keep.differences(self.source, output)
        self.assertIn('the packet data of track 3', lost)
        self.assertIn('header compression of track 3', lost)
        self.assertNotIn('header compression of track 4', lost)

    def test_a_changed_frame_stops_the_job(self):
        restore = matroska_keep.restore

        def damaged(source, written, *arguments, **options):
            restore(source, written, *arguments, **options)
            self.damage(Path(written))

        output = self.folder / 'out.mkv'
        with patch.object(matroska_keep, 'restore', damaged), self.assertRaises(RuntimeError):
            worker.remux(self.source, output, lambda _: None)
        self.assertFalse(output.exists())


class MatroskaPackingTests(unittest.TestCase):
    def test_every_kind_of_lacing_is_taken_apart(self):
        frames = [b'a' * 300, b'b' * 10, b'c' * 500, b'd' * 7]
        head = b'\x81\x00\x00'
        joined = b''.join(frames)
        xiph = head + b'\x82\x03' + b'\xff\x2d' + b'\x0a' + b'\xff\xf5' + joined
        # 300 as a two byte number, then the differences -290 and 490.
        ebml = (head + b'\x86\x03' + (0x4000 | 300).to_bytes(2, 'big')
                + (0x4000 | -290 + 8191).to_bytes(2, 'big') + (0x4000 | 490 + 8191).to_bytes(2, 'big') + joined)
        for block in (xiph, ebml):
            self.assertEqual(matroska_details._frames(block), (1, frames))
        self.assertEqual(matroska_details._frames(head + b'\x84\x01' + b'xxyy'), (1, [b'xx', b'yy']))
        self.assertEqual(matroska_details._frames(head + b'\x80' + b'xxyy'), (1, [b'xxyy']))
        with self.assertRaises(ValueError):
            matroska_details._frames(head + b'\x84\x01' + b'xxy')

    @staticmethod
    def track(*parts, **compression):
        element = lambda name, value: (matroska_details.IDS[name], value)
        packing = [element(name, value) for name, value in compression.items()]
        encoding = [element('ContentCompression', packing), *(element(*part) for part in parts)]
        return [element('ContentEncodings', [element('ContentEncoding', encoding)])]

    def test_each_method_is_undone_and_anything_else_still_counts(self):
        data = b'subtitle ' * 40
        for track, stored in ((self.track(), zlib.compress(data)),
                              (self.track(ContentCompAlgo=1), bz2.compress(data)),
                              (self.track(ContentCompAlgo=3, ContentCompSettings=data[:5]), data[5:])):
            steps = matroska_details.compression(track)
            self.assertEqual(matroska_details.uncompressed(stored, steps, matroska_details.FRAMES), data)
        for damaged in (zlib.compress(data)[:-3], zlib.compress(data) + b'more', b'not compressed'):
            with self.assertRaises(ValueError):
                matroska_details.uncompressed(damaged, matroska_details.compression(self.track()), 1)
        # Another method, encryption, a scope this reader cannot undo, or no compression at all.
        for track in (self.track(ContentCompAlgo=2), self.track(('ContentEncodingType', 1)),
                      self.track(('ContentEncodingScope', 4)), self.track(('ContentEncryption', [])), []):
            self.assertIsNone(matroska_details.compression(track))


@unittest.skipIf(fixtures.MISSING, 'FFmpeg or MKVToolNix is missing')
class MatroskaReaderTests(unittest.TestCase):
    def test_a_file_cut_short_in_its_last_cluster_is_still_read(self):
        with tempfile.TemporaryDirectory() as folder:
            whole = Path(folder) / 'whole.mkv'
            fixtures.run(fixtures.TOOLS['ffmpeg'], '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=2',
                         '-c:a', 'pcm_s16le', whole)
            short = Path(folder) / 'short.mkv'
            data = whole.read_bytes()
            short.write_bytes(data[:len(data) // 2])
            self.assertEqual(len(matroska_details.tracks(matroska_details.read(short))), 1)
            matroska_details.blocks(short)


if __name__ == '__main__':
    unittest.main()
