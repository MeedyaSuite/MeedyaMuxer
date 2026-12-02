# Check the broadcast guide read as tags (P34, D-046).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Unit tests on sections built by hand, and real FFmpeg runs on a generated recording with those sections added."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import broadcast_guide as guide
import recording_details
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
START = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)


def event(start=START, minutes=60, running=4, name='The Evening News', text='Headlines', long=(), genre=0x20):
    parts = [fixtures.short_event(name, text)]
    parts += [fixtures.extended_event(number, len(long) - 1, part) for number, part in enumerate(long)]
    if genre:
        parts.append(fixtures.descriptor(0x54, bytes([genre, 0])))
    return start, minutes, running, parts


class SectionTests(unittest.TestCase):
    def sections(self, *items):
        return [(pid, data) for pid, data in items]

    def test_a_time_is_read_from_its_date_and_bcd_clock(self):
        self.assertEqual(guide.utc_time(fixtures.mjd_time(START)), START)
        later = datetime(2027, 1, 31, 23, 59, 58, tzinfo=timezone.utc)
        self.assertEqual(guide.utc_time(fixtures.mjd_time(later)), later)
        self.assertEqual(guide.utc_time(fixtures.mjd_time(datetime(2026, 2, 28, 0, 0, 0, tzinfo=timezone.utc))),
                         datetime(2026, 2, 28, tzinfo=timezone.utc))
        self.assertIsNone(guide.utc_time(b'\xff' * 5))

    def test_texts_use_their_code_table_and_drop_control_codes(self):
        self.assertEqual(guide.decode_text(b'Caf\xe9'), 'Café')
        self.assertEqual(guide.decode_text(b'\x15' + 'Ünï'.encode()), 'Ünï')
        self.assertEqual(guide.decode_text(b'\x05' + 'Ünï'.encode('iso8859-9')), 'Ünï')
        self.assertEqual(guide.decode_text(b'\x86News\x87\x8aNext'), 'News\nNext')
        self.assertEqual(guide.decode_text(b''), '')

    def test_the_channel_and_provider_come_from_the_service_table(self):
        found = [(0x11, fixtures.sdt_section(5, 'Provider', 'Channel Five'))]
        self.assertEqual(guide.read_services(found), {5: ('Provider', 'Channel Five')})

    def test_the_event_on_at_the_clock_time_is_chosen_and_its_details_read(self):
        before = event(START.replace(hour=19), 60, 0, 'Earlier', 'x')
        now = event(START.replace(minute=15), 60, 4, 'The Evening News', 'Headlines', long=('First part. ', 'Second.'))
        found = [(0x12, fixtures.eit_section(1, [before, now], table=0x50)),
                 (0x14, fixtures.tdt_section(START)), (0x14, fixtures.tot_section(START))]
        events = guide.read_events(found)
        self.assertEqual([item['name'] for item in events], ['Earlier', 'The Evening News'])
        chosen = guide.choose_event(events, 1, guide.read_clock(found)[0])
        self.assertEqual(chosen['name'], 'The Evening News')
        self.assertEqual(chosen['genre'], 'News / Current affairs')
        self.assertEqual(chosen['long'], {0: 'First part. ', 1: 'Second.'})
        self.assertEqual(guide.read_clock(found)[1], 60)

    def test_without_a_clock_the_running_event_is_used_and_another_service_is_ignored(self):
        found = [(0x12, fixtures.eit_section(2, [event(name='Other service')])),
                 (0x12, fixtures.eit_section(1, [event(START.replace(hour=5), 60, 2, 'Later'), event(name='Now')]))]
        chosen = guide.choose_event(guide.read_events(found), 1, None)
        self.assertEqual(chosen['name'], 'Now')

    def test_a_section_split_over_several_packets_is_put_together(self):
        long = tuple('Part %d of the description. ' % number * 5 for number in range(3))
        data = fixtures.eit_section(1, [event(long=long)])
        self.assertGreater(len(data), 184)
        packets = b''.join(fixtures.packets_of(0x12, data))
        found = guide.sections(packets, 188, 0)
        self.assertEqual(found, [(0x12, data)])

    def test_no_guide_gives_no_tags(self):
        self.assertEqual(guide.tags_of(b'', 188, 0), {})


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class RecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)
        fixtures.add_guide(cls.folder / 'plain.ts', cls.folder / 'guide.ts',
                           events=[event(long=('A long description. ', 'It goes on.'))])

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
        lines = []
        worker.copy_plain(self.folder / name, out, lines.append)
        return out, lines

    def tags(self, path):
        data = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json',
                                          str(path)], capture_output=True, text=True).stdout)
        return {key.lower(): value for key, value in data['format'].get('tags', {}).items()}

    def test_the_source_still_plays_with_a_guide_in_front(self):
        self.assertEqual(guide.read_file(self.folder / 'guide.ts')['title'], 'The Evening News')

    def test_the_tags_are_written_to_every_output(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, lines = self.copy('guide.ts', extension)
                tags = self.tags(out)
                self.assertEqual(tags['title'], 'The Evening News')
                self.assertEqual(tags['description'], 'A long description. It goes on.')
                self.assertEqual(tags['genre'], 'News / Current affairs')
                self.assertTrue(tags['date'].startswith('2026-05-06'), tags)
                self.assertEqual(tags['service_name'], 'Service01')
                self.assertTrue(any('Added from the broadcast guide' in line for line in lines))

    def test_a_recording_with_no_guide_gets_no_guide_tags(self):
        out, lines = self.copy('plain.ts', '.mkv')
        self.assertNotIn('title', self.tags(out))
        self.assertFalse([line for line in lines if 'broadcast guide' in line])

    def test_a_title_the_file_already_states_is_never_overwritten(self):
        # A transport stream cannot hold a file title of its own, so what the file states is faked here.
        with unittest.mock.patch.object(recording_details, 'text_tags', return_value={'title': {'My own title'}}):
            added = recording_details.guide_tags(self.folder / 'guide.ts')
        self.assertNotIn('title', added)
        self.assertEqual(added['genre'], 'News / Current affairs')

    def test_what_the_channel_names_already_give_is_not_repeated(self):
        added = recording_details.guide_tags(self.folder / 'guide.ts', {'service_name': 'Service01'})
        self.assertNotIn('service_name', added)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class OtherTablesAndSeveralChannelsTests(unittest.TestCase):
    """#195 item 14: tables for other transport streams, and a service table that lists several channels."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def tags(self, path):
        data = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json',
                                          str(path)], capture_output=True, text=True).stdout)
        return {key.lower(): value for key, value in data['format'].get('tags', {}).items()}

    def test_event_tables_for_other_streams_and_their_service_table_are_read(self):
        for table in (0x4F, 0x60, 0x6F):
            with self.subTest(table=table):
                name = f'other-{table}.ts'
                fixtures.add_guide(self.folder / 'plain.ts', self.folder / name, service=7, events=[event()], table=table,
                                   services=dict(service=7, provider='Other Provider', name='Other Channel', table=0x46))
                found = guide.read_file(self.folder / name, 7)
                self.assertEqual(found['title'], 'The Evening News')
                self.assertEqual(found['service_name'], 'Other Channel')

    def test_a_one_programme_recording_whose_service_table_lists_several_channels_gets_its_guide(self):
        fixtures.add_guide(self.folder / 'plain.ts', self.folder / 'several.ts', events=[event()],
                           services=dict(service=1, provider='P', name='First', others=((2, 'P', 'Second'),)))
        self.assertEqual(guide.read_file(self.folder / 'several.ts'), {})
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        worker.copy_plain(self.folder / 'several.ts', out, lambda line: None)
        self.assertEqual(self.tags(out).get('title'), 'The Evening News')

    def test_a_numbered_programme_with_no_entry_uses_the_only_listed_channel(self):  # #218 item 8
        fixtures.add_guide(self.folder / 'plain.ts', self.folder / 'only.ts', service=7, events=[event()],
                           services=dict(service=7, provider='P', name='Only'))
        # The generated recording lists a channel of its own as well; here the table lists one channel only.
        with unittest.mock.patch.object(guide, 'read_services', return_value={7: ('P', 'Only')}):
            found = guide.read_file(self.folder / 'only.ts', 3)
            self.assertEqual((found.get('title'), found.get('service_name')), ('The Evening News', 'Only'))
        with unittest.mock.patch.object(guide, 'read_services', return_value={7: ('P', 'Only'), 8: ('P', 'Two')}):
            self.assertEqual(guide.read_file(self.folder / 'only.ts', 3), {})


if __name__ == '__main__':
    unittest.main()
