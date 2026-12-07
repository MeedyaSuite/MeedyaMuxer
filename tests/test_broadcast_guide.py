# Check the broadcast guide read as tags (P34, D-046).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: guards src/broadcast_guide.py, which reads the electronic
# programme guide (EIT event tables, service table SDT, clock tables TDT/TOT)
# that digital TV recordings (MPEG transport streams, .ts) carry, and turns it
# into file tags such as title, description, genre and date. The fake guide
# sections are built by tests/broadcast_fixtures.py. Fits the project as the
# check that recordings gain correct tags on remux (P34, D-046).

"""Unit tests on sections built by hand, and real FFmpeg runs on a generated recording with those sections added."""
# datetime/timezone build the UTC times that guide clocks are compared with.
from datetime import datetime, timezone  # builds the UTC times the guide clock is compared with
# json parses ffprobe's tag output.
import json
# Path for file locations.
from pathlib import Path
# shutil.which finds ffmpeg/ffprobe on PATH.
import shutil
# subprocess runs ffprobe to read tags back from output files.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# Scratch folders for generated recordings.
import tempfile
# Standard-library test runner.
import unittest
# unittest.mock.patch.object replaces a function for the length of a with-block.
import unittest.mock

# Repository src/ on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The tests folder, for the shared broadcast_fixtures helper.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Builders for fake DVB guide sections and test recordings.
import broadcast_fixtures as fixtures
# Module under test: the guide reader.
import broadcast_guide as guide
# Module that turns guide data into tags for a file.
import recording_details
# The worker; copy_plain is used to run a real remux.
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed; the file-level tests are skipped otherwise.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# A fixed broadcast start time (2026-05-06 20:30 UTC) used as the 'clock' in the tests.
START = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)


# Build one programme entry in the tuple shape fixtures.eit_section expects:
# (start time, minutes, running status, descriptors). 'long' is a sequence of
# extended-event text parts; 'genre' is the DVB content nibble byte (0x20 =
# News / Current affairs), 0 for none. Pure function. A running status of 4
# means 'running' in DVB.
def event(start=START, minutes=60, running=4, name='The Evening News', text='Headlines', long=(), genre=0x20):
    # First descriptor: the short event (title and one-line text).
    parts = [fixtures.short_event(name, text)]
    # Extended event descriptors carry the long description in numbered parts; the last-part number is len(long)-1.
    parts += [fixtures.extended_event(number, len(long) - 1, part) for number, part in enumerate(long)]
    # Tag 0x54 is the DVB content descriptor (genre).
    if genre:
        # Add the genre descriptor: the first byte is the genre code, the second a user nibble set to 0.
        parts.append(fixtures.descriptor(0x54, bytes([genre, 0])))
    # Tuple handed to the section builder.
    return start, minutes, running, parts


# Protects the pure parsing layer with no media tools: time decoding, text
# decoding, service names, event choice and packet reassembly. A failure
# means recordings would be tagged with a wrong time, a garbled title, the
# wrong programme, or no guide at all.
class SectionTests(unittest.TestCase):
    # Helper: copy (pid, data) pairs into a list. NOTE: unused by any test in this file.
    def sections(self, *items):
        # Return the pairs unchanged as a new list.
        return [(pid, data) for pid, data in items]

    # Scenario: encode times the DVB way (Modified Julian Date for the day plus
    # a BCD clock for hh:mm:ss) and read them back, including a year-end-ish
    # date and a leap-sensitive Feb 28; all-0xFF bytes mean 'no time' (None).
    # A failure means programme dates would be wrong by days or hours.
    def test_a_time_is_read_from_its_date_and_bcd_clock(self):
        # Round trip of the standard start time.
        self.assertEqual(guide.utc_time(fixtures.mjd_time(START)), START)
        # 23:59:58 on 31 Jan tests BCD digits and month ends.
        later = datetime(2027, 1, 31, 23, 59, 58, tzinfo=timezone.utc)
        # Round trip of the month-end time gives the same value back.
        self.assertEqual(guide.utc_time(fixtures.mjd_time(later)), later)
        # Midnight on 28 Feb tests the day boundary of the date arithmetic.
        self.assertEqual(guide.utc_time(fixtures.mjd_time(datetime(2026, 2, 28, 0, 0, 0, tzinfo=timezone.utc))),
                         datetime(2026, 2, 28, tzinfo=timezone.utc))
        # 0xFF fill is the DVB 'undefined time' marker, so None is expected, not a date.
        self.assertIsNone(guide.utc_time(b'\xff' * 5))

    # Scenario: DVB text starts with an optional code-table byte. No prefix means
    # the default Latin table; 0x15 means UTF-8; 0x05 means ISO 8859-9; the
    # control codes 0x86/0x87 (emphasis on/off) are dropped and 0x8A is a line
    # break. A failure means accents come out garbled or control bytes leak into tags.
    def test_texts_use_their_code_table_and_drop_control_codes(self):
        # No prefix: default table, where byte 0xE9 is the accented e.
        self.assertEqual(guide.decode_text(b'Caf\xe9'), 'Café')
        # 0x15 prefix: the rest is UTF-8.
        self.assertEqual(guide.decode_text(b'\x15' + 'Ünï'.encode()), 'Ünï')
        # 0x05 prefix: ISO 8859-9 (Turkish) table.
        self.assertEqual(guide.decode_text(b'\x05' + 'Ünï'.encode('iso8859-9')), 'Ünï')
        # Emphasis codes removed, 0x8A turned into a newline.
        self.assertEqual(guide.decode_text(b'\x86News\x87\x8aNext'), 'News\nNext')
        # Empty input must give an empty string, not an error.
        self.assertEqual(guide.decode_text(b''), '')

    # Scenario: one service table (SDT, PID 0x11) entry for service 5. Expect
    # {service: (provider, channel name)}. A failure means channel names would
    # be missing from tags.
    def test_the_channel_and_provider_come_from_the_service_table(self):
        # (PID, section bytes) pairs, the shape the reader takes.
        found = [(0x11, fixtures.sdt_section(5, 'Provider', 'Channel Five'))]
        # The service table must give provider and channel name for service 5.
        self.assertEqual(guide.read_services(found), {5: ('Provider', 'Channel Five')})

    # Scenario: a guide with an earlier programme (19:30, one hour) and the
    # current one (20:15, one hour), plus a clock table saying it is 20:30.
    # Expect both events read, the 20:15 one chosen, with its genre text and
    # its two-part long description reassembled in order, and the clock's
    # local-time offset of 60 minutes. A failure means the wrong programme's
    # details would be tagged onto the recording.
    def test_the_event_on_at_the_clock_time_is_chosen_and_its_details_read(self):
        # An event that ended before the clock time (19:30, 60 min, running status 0 = undefined).
        before = event(START.replace(hour=19), 60, 0, 'Earlier', 'x')
        # The event covering the clock time, with a two-part extended description.
        now = event(START.replace(minute=15), 60, 4, 'The Evening News', 'Headlines', long=('First part. ', 'Second.'))
        # PID 0x12 is the EIT, 0x14 the TDT/TOT; table 0x50 is the 'schedule, actual stream' table for service 1.
        found = [(0x12, fixtures.eit_section(1, [before, now], table=0x50)),
                 (0x14, fixtures.tdt_section(START)), (0x14, fixtures.tot_section(START))]
        # All events found for all services.
        events = guide.read_events(found)
        # Both programmes are read, in order.
        self.assertEqual([item['name'] for item in events], ['Earlier', 'The Evening News'])
        # Pick the event for service 1 at the clock time (read_clock returns (time, offset minutes)).
        chosen = guide.choose_event(events, 1, guide.read_clock(found)[0])
        # The programme that covers 20:30.
        self.assertEqual(chosen['name'], 'The Evening News')
        # Content nibble 0x20 decodes to this wording.
        self.assertEqual(chosen['genre'], 'News / Current affairs')
        # Long text parts are kept by part number so they can be joined in order.
        self.assertEqual(chosen['long'], {0: 'First part. ', 1: 'Second.'})
        # The TOT's local time offset (minutes).
        self.assertEqual(guide.read_clock(found)[1], 60)

    # Scenario: no clock table (None). The event with running status 4 is used,
    # and an event belonging to service 2 is ignored when asking for service 1.
    # A failure means recordings without a clock get the wrong or no programme.
    def test_without_a_clock_the_running_event_is_used_and_another_service_is_ignored(self):
        # Service 2 holds a decoy; service 1 holds a 05:30 'Later' event (running status 2, 'starts soon') and the running 'Now'.
        found = [(0x12, fixtures.eit_section(2, [event(name='Other service')])),
                 (0x12, fixtures.eit_section(1, [event(START.replace(hour=5), 60, 2, 'Later'), event(name='Now')]))]
        # None = no clock available.
        chosen = guide.choose_event(guide.read_events(found), 1, None)
        # The running event of service 1 wins.
        self.assertEqual(chosen['name'], 'Now')

    # Scenario: a section too big for one 188-byte transport packet (184-byte
    # payload) is cut across packets; sections() must join it back byte for
    # byte. A failure means long guides (big descriptions) are lost or corrupt.
    def test_a_section_split_over_several_packets_is_put_together(self):
        # Three long text parts, each repeated five times, to force a large section.
        long = tuple('Part %d of the description. ' % number * 5 for number in range(3))
        # The section as one piece of bytes.
        data = fixtures.eit_section(1, [event(long=long)])
        # Sanity: larger than one packet's payload, or the test would prove nothing.
        self.assertGreater(len(data), 184)
        # Cut into 188-byte transport packets for PID 0x12 and glue them into one stream.
        packets = b''.join(fixtures.packets_of(0x12, data))
        # Arguments: stream bytes, packet size, offset of the first packet.
        found = guide.sections(packets, 188, 0)
        # One section, same PID, identical bytes.
        self.assertEqual(found, [(0x12, data)])

    # Scenario: an empty stream. tags_of must return an empty dict, not raise.
    # A failure means plain recordings could crash tag building.
    def test_no_guide_gives_no_tags(self):
        # An empty stream has no packets, so the answer is an empty dict, not an error.
        self.assertEqual(guide.tags_of(b'', 188, 0), {})


# Protects the whole path on a real generated recording: guide in, tags out of
# MKV, MP4 and MOV remuxes, and the rules that existing tags are never
# overwritten or repeated. Needs ffmpeg and ffprobe. A failure means users
# would get missing, wrong or duplicated tags on real recordings.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class RecordingTests(unittest.TestCase):
    # Build the shared fixtures once: a plain 2 s recording and a copy with a guide added.
    @classmethod
    def setUpClass(cls):
        # Owner object for the scratch folder.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # Recording without a guide.
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)
        # Same recording with an EIT section holding one event with a two-part description.
        fixtures.add_guide(cls.folder / 'plain.ts', cls.folder / 'guide.ts',
                           events=[event(long=('A long description. ', 'It goes on.'))])

    # Remove the scratch folder after the last test.
    @classmethod
    def tearDownClass(cls):
        # Remove the scratch folder and everything the tests made in it.
        cls.holder.cleanup()

    # Helper: remux a fixture into a new file of the given extension (using a fresh sub-folder) and return (path, log lines).
    def copy(self, name, extension):
        # New unique folder avoids name clashes between tests.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'result{extension}'
        # Collects the worker's progress messages (list.append is the log callback).
        lines = []
        # Run the real remux of the fixture into the new file; messages go into the lines list.
        worker.copy_plain(self.folder / name, out, lines.append)
        # Give the caller the output path and the log lines.
        return out, lines

    # Helper: read the container-level tags of a file with ffprobe, with keys lower-cased (containers differ in case).
    def tags(self, path):
        # ffprobe prints format_tags as JSON; capture_output/text=True give a str.
        data = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json',
                                          str(path)], capture_output=True, text=True).stdout)
        # Return all tags with lower-case keys, or an empty dict when the file has no tags.
        return {key.lower(): value for key, value in data['format'].get('tags', {}).items()}

    # Scenario: read the guide file directly. Title must come out; this shows
    # the guide-bearing recording is still parseable. A failure means
    # add_guide or read_file broke.
    def test_the_source_still_plays_with_a_guide_in_front(self):
        # The guide title is read straight from the recording with the guide in front.
        self.assertEqual(guide.read_file(self.folder / 'guide.ts')['title'], 'The Evening News')

    # Scenario: remux the guide recording to MKV, MP4 and MOV and read the tags
    # back: title, joined description, genre, date, channel name, and a log
    # line saying tags were added. A failure means a container would lose
    # some guide tag.
    def test_the_tags_are_written_to_every_output(self):
        # Each output container is checked on its own.
        for extension in ('.mkv', '.mp4', '.mov'):
            # subTest reports each container separately.
            with self.subTest(extension=extension):
                # Output file and the worker's log.
                out, lines = self.copy('guide.ts', extension)
                # Tags as ffprobe sees them.
                tags = self.tags(out)
                # The title comes from the guide event's short-event descriptor.
                self.assertEqual(tags['title'], 'The Evening News')
                # The two long-description parts are joined without a gap.
                self.assertEqual(tags['description'], 'A long description. It goes on.')
                # The genre code in the content descriptor is shown as its text.
                self.assertEqual(tags['genre'], 'News / Current affairs')
                # The programme date comes from the event start (2026-05-06).
                self.assertTrue(tags['date'].startswith('2026-05-06'), tags)
                # 'Service01' is the channel name the generated recording carries.
                self.assertEqual(tags['service_name'], 'Service01')
                # The user is told the tags came from the guide.
                self.assertTrue(any('Added from the broadcast guide' in line for line in lines))

    # Scenario: remux the plain recording. It must get no title tag and no log
    # line mentioning the broadcast guide. A failure means tags or messages
    # are invented where there is no guide.
    def test_a_recording_with_no_guide_gets_no_guide_tags(self):
        # Remux the plain recording to MKV.
        out, lines = self.copy('plain.ts', '.mkv')
        # A recording with no guide must not gain a title.
        self.assertNotIn('title', self.tags(out))
        # And no log line may claim the tags came from a broadcast guide.
        self.assertFalse([line for line in lines if 'broadcast guide' in line])

    # Scenario: pretend the file already states a title and ask for guide tags.
    # The title must not be offered, other tags (genre) still are. A failure
    # means a title set by the file or user would be overwritten by the guide.
    def test_a_title_the_file_already_states_is_never_overwritten(self):
        # A transport stream cannot hold a file title of its own, so what the file states is faked here.
        with unittest.mock.patch.object(recording_details, 'text_tags', return_value={'title': {'My own title'}}):
            # Ask for guide tags while text_tags is faked to say the title already exists.
            added = recording_details.guide_tags(self.folder / 'guide.ts')
        # No title offered, because one exists.
        self.assertNotIn('title', added)
        # Other tags are unaffected.
        self.assertEqual(added['genre'], 'News / Current affairs')

    # Scenario: the caller already supplies service_name. guide_tags must not
    # return it again. A failure means duplicate or conflicting channel tags.
    def test_what_the_channel_names_already_give_is_not_repeated(self):
        # Pass in service_name as already known; guide_tags must leave it out.
        added = recording_details.guide_tags(self.folder / 'guide.ts', {'service_name': 'Service01'})
        # service_name is not returned a second time.
        self.assertNotIn('service_name', added)


# Protects the less common guide layouts (#195 item 14, #218 item 8): event
# tables describing OTHER transport streams, and a service table that lists
# several channels. A failure means recordings from multi-channel multiplexes
# get no guide tags or tags from the wrong channel. Needs ffmpeg and ffprobe.
@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class OtherTablesAndSeveralChannelsTests(unittest.TestCase):
    """#195 item 14: tables for other transport streams, and a service table that lists several channels."""

    # One plain 2 s recording shared by all tests here.
    @classmethod
    def setUpClass(cls):
        # Owner of the scratch folder.
        cls.holder = tempfile.TemporaryDirectory()
        # Its path.
        cls.folder = Path(cls.holder.name)
        # Recording without a guide, copied and extended per test.
        fixtures.make_recording(cls.folder / 'plain.ts', seconds=2)

    # Delete the scratch folder.
    @classmethod
    def tearDownClass(cls):
        # Remove the scratch folder.
        cls.holder.cleanup()

    # Helper: same as RecordingTests.tags (container tags via ffprobe, lower-cased keys).
    def tags(self, path):
        # Run ffprobe quietly (-v error) and parse its JSON of format-level tags.
        data = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json',
                                          str(path)], capture_output=True, text=True).stdout)
        # Lower-case the keys; a file without tags gives an empty dict.
        return {key.lower(): value for key, value in data['format'].get('tags', {}).items()}

    # Scenario: guide events stored in EIT table ids 0x4F (present/following,
    # other stream) and 0x60/0x6F (schedule, other stream), with the channel
    # described in an 'other stream' service table (0x46). Service 7 must be
    # found with its title and channel name. A failure means guides from other
    # multiplex streams are ignored.
    def test_event_tables_for_other_streams_and_their_service_table_are_read(self):
        # One run per EIT table id.
        for table in (0x4F, 0x60, 0x6F):
            # subTest reports each table id separately.
            with self.subTest(table=table):
                # Output file named after the table.
                name = f'other-{table}.ts'
                # Build a recording with events in this table and a service table for another stream (table 0x46).
                fixtures.add_guide(self.folder / 'plain.ts', self.folder / name, service=7, events=[event()], table=table,
                                   services=dict(service=7, provider='Other Provider', name='Other Channel', table=0x46))
                # Second argument 7 is the programme (service) number being asked for.
                found = guide.read_file(self.folder / name, 7)
                # The event title is found whichever table carried it.
                self.assertEqual(found['title'], 'The Evening News')
                # The channel name comes from the other-stream service table.
                self.assertEqual(found['service_name'], 'Other Channel')

    # Scenario: a recording of one programme whose service table lists two
    # channels. read_file without a service number finds nothing ({}), but a
    # real remux still tags the title. A failure means such recordings lose
    # their guide tags in the remux path.
    def test_a_one_programme_recording_whose_service_table_lists_several_channels_gets_its_guide(self):
        # 'others' adds a second channel (service 2, 'Second') to the table.
        fixtures.add_guide(self.folder / 'plain.ts', self.folder / 'several.ts', events=[event()],
                           services=dict(service=1, provider='P', name='First', others=((2, 'P', 'Second'),)))
        # Ambiguous channel: the direct reader declines to guess.
        self.assertEqual(guide.read_file(self.folder / 'several.ts'), {})
        # Fresh output file.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / 'result.mkv'
        # Real remux; the lambda discards log lines.
        worker.copy_plain(self.folder / 'several.ts', out, lambda line: None)
        # The worker still found the guide title.
        self.assertEqual(self.tags(out).get('title'), 'The Evening News')

    # Scenario in the body: a numbered programme with no entry in a one-channel service table uses that channel (#218 item 8).
    def test_a_numbered_programme_with_no_entry_uses_the_only_listed_channel(self):  # #218 item 8
        # Scenario: the file asks for programme 3 but the service table lists only
        # one channel (service 7). That single channel is used. With two channels
        # listed and no entry for 3, nothing is returned. A failure means the
        # fallback is lost or applied when it is ambiguous.
        fixtures.add_guide(self.folder / 'plain.ts', self.folder / 'only.ts', service=7, events=[event()],
                           services=dict(service=7, provider='P', name='Only'))
        # The generated recording lists a channel of its own as well; here the table lists one channel only.
        with unittest.mock.patch.object(guide, 'read_services', return_value={7: ('P', 'Only')}):
            # With a one-channel table the single channel is used for programme 3.
            found = guide.read_file(self.folder / 'only.ts', 3)
            # Both title and channel name must come out.
            self.assertEqual((found.get('title'), found.get('service_name')), ('The Evening News', 'Only'))
        # Now a two-channel table with no entry for 3: the choice would be a guess.
        with unittest.mock.patch.object(guide, 'read_services', return_value={7: ('P', 'Only'), 8: ('P', 'Two')}):
            # The reader declines and returns an empty dict.
            self.assertEqual(guide.read_file(self.folder / 'only.ts', 3), {})


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
