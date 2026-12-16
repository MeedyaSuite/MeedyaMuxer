# Checks the music lookup inside the worker (#391, D-243 to D-246): the tick, sure, unsure (ask, hold, skip), a failed
# lookup, a stop request, and the tags written into an exported audio file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network and no dialogs: a fake MusicBrainz client answers from hand-written parsed answers, and the cover step is replaced.
Sound files are made with FFmpeg and tagged by the real writers."""
# contextlib.redirect_stdout captures what the worker prints (it talks to the app through printed lines).
import contextlib
# copy.deepcopy gives each call its own copy of the fake answers, as a fresh parse would.
import copy
# io.StringIO is the in-memory text file that captures the printed output.
import io
# subprocess runs FFmpeg to make real sound files.
import subprocess
# sys.path is edited below so the project's own modules can be imported.
import sys
# tempfile gives each test its own throwaway folder.
import tempfile
# unittest is the test framework.
import unittest
# Path is used for the repository root and the generated files.
from pathlib import Path
# patch swaps functions and settings for one test and restores them afterwards.
from unittest.mock import patch

# The repository root: this file is tests/<name>.py, so parents[1] is the folder above tests.
ROOT = Path(__file__).resolve().parents[1]
# Put src on the import path so the real worker modules are found.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put tests on the path for the shared media_fixtures helper.
sys.path.insert(0, str(ROOT / 'tests'))
# catalog_lookup holds the matching rules and the settings parser.
import catalog_lookup as rules
# chapter_sound writes the tags into FLAC, MP3, M4A and MKA files; it is patched in two tests.
import chapter_sound
# job_control supplies Cancelled, the error that means 'the user pressed Stop'.
import job_control
# library_metadata builds and reads the music record.
import library_metadata as library
# media_fixtures finds FFmpeg (media.FFMPEG is None when it is missing).
import media_fixtures as media
# music_catalog is the MusicBrainz client module; the client and cover step are replaced in these tests.
import music_catalog
# remux_helper is the worker program under test (imported as 'worker').
import remux_helper as worker

# A made-up MusicBrainz recording ID (one song).
REC = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69'
# A made-up release ID (one edition of the album).
REL = '1e477f68-c407-4eae-ad01-518528cedc2c'
# A second, different release ID, for the 'two editions' case.
REL2 = '2e477f68-c407-4eae-ad01-518528cedc2d'
# A made-up release-group ID (the album across editions).
GRP = 'f44f4f73-a714-31a1-a4b8-bfcaaf311f50'
# A made-up artist ID.
ART = '83d91898-7763-47d7-b03b-b92132375c47'
# A made-up track ID (one position on a release).
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'
# The album name used throughout.
ALBUM = 'The Dark Side of the Moon'
COVER = b'\xff\xd8\xff\xe0cover'   # not a readable picture: used where only the bytes matter


# A short reference to a release as it appears inside a recording search answer.
# Takes the release ID; the rest is the same fixed album details.
def release_ref(identifier=REL):
    # The release: ID, title, date, country, status.
    return {'id': identifier, 'title': ALBUM, 'date': '1973-03-01', 'country': 'GB', 'status': 'Official',
            # The release group and the track count.
            'group': {'id': GRP, 'title': ALBUM, 'first_release_date': '1973-03-01', 'genres': []}, 'track_count': 10}


# Build a recording as the parsed search answer would give it. Keyword arguments replace fields.
def recording(**more):
    # Song 'Money' by Pink Floyd with its artist entry.
    found = {'id': REC, 'title': 'Money', 'artist_credit': 'Pink Floyd', 'artists': [{'id': ART, 'name': 'Pink Floyd'}],
             # A 6 second length (matches the 6 second test files), full score, an ISRC code, a genre, not a video.
             'length_ms': 6000, 'score': 100, 'isrcs': ['GBAYE7300030'], 'genres': ['rock'], 'video': False,
             # It appears on one release.
             'releases': [release_ref()]}
    # Apply the caller's overrides.
    found.update(more)
    # Return the recording.
    return found


# A full release lookup answer for the one release: label, barcode, one listed track (position 2 of 10).
def full_release():
    # Release ID, title, artist credit and artist list.
    return {'id': REL, 'title': ALBUM, 'artist_credit': 'Pink Floyd', 'artists': [{'id': ART, 'name': 'Pink Floyd'}],
            # Date, country, status and barcode.
            'date': '1973-03-01', 'country': 'GB', 'status': 'Official', 'barcode': '077774646421',
            # The label and its catalogue number.
            'labels': [{'name': 'Harvest', 'catalog_number': 'SHVL 804'}],
            # Group, genres and score.
            'group': {'id': GRP, 'title': ALBUM, 'first_release_date': '1973-03-01', 'genres': []}, 'genres': [], 'score': None,
            # One disc (an LP) with ten tracks.
            'media': [{'position': 1, 'format': 'LP', 'track_count': 10,
                       # Only track 2, the song 'Money', is listed.
                       'tracks': [{'id': RTK, 'position': 2, 'number': '2', 'title': 'Money', 'length_ms': 6000,
                                   # Its recording ID and the total track count.
                                   'recording_id': REC, 'isrcs': [], 'artist_credit': ''}]}], 'track_total': 10}


# Stands in for the MusicBrainz client: it answers from lists given at construction and records every call so tests can see what was asked.
class FakeClient:
    """Stands in for music_catalog.MusicClient and records what it was asked."""
    # Lists of recordings and releases to answer with, and an optional error to raise on any call.
    def __init__(self, recordings=(), releases=(), error=None):
        # Store the three values and start an empty call log.
        self.recordings, self.releases, self.error, self.calls = list(recordings), list(releases), error, []

    # Records the call, and raises the configured error if there is one.
    def ask(self, name, *args):
        # Remember the call name and its arguments.
        self.calls.append((name, args))
        # If an error was configured, simulate the failure.
        if self.error:
            # Raise it.
            raise self.error
        # Otherwise do nothing.
        return None

    # Same signature as the real client's song search.
    def search_recordings(self, title, artist, album='', isrc='', limit=10):
        # Log the call (only the title, artist and album).
        self.ask('search_recordings', title, artist, album)
        # Return a copy so the worker cannot change the stored answers.
        return copy.deepcopy(self.recordings)

    # Same signature as the real client's album search.
    def search_releases(self, title, artist, limit=10):
        # Log the call.
        self.ask('search_releases', title, artist)
        # Return a copy of the releases.
        return copy.deepcopy(self.releases)

    # Same as the real release lookup.
    def lookup_release(self, mbid):
        # Log the call with the ID.
        self.ask('lookup_release', mbid)
        # Return the full release.
        return full_release()

    # Same as the real recording lookup.
    def lookup_recording(self, mbid):
        # Log the call with the ID.
        self.ask('lookup_recording', mbid)
        # Return the standard recording.
        return recording()

    # Same as the real ISRC lookup.
    def lookup_isrc(self, isrc):
        # Log the call with the code.
        self.ask('lookup_isrc', isrc)
        # No recordings found.
        return []


# Common setup for the worker tests: replaces the worker's printing, dialog, MusicBrainz client and cover step with fakes, and restores the worker's global settings afterwards.
# Without it a test could reach the network or change the settings other tests see.
class Base(unittest.TestCase):
    # Runs before each test.
    def setUp(self):
        # Save the worker's current globals (run token, settings, skip-all flag) to restore later.
        self.saved = (worker.RUN_TOKEN, dict(worker.catalog_settings), worker.catalog_skip_all)
        # Set a known run token and clear the 'skip all' flag.
        worker.RUN_TOKEN, worker.catalog_skip_all = 'TOKEN', False
        # Load the default catalog settings.
        worker.catalog_settings.update(rules.parse_settings(None))
        # Lists to collect what the worker prints and which dialogs it asks.
        self.lines, self.dialogs = [], []
        # The answer to any dialog, changeable per test; the default is no answer.
        self.answer = lambda *args: None
        # The fake client starts with the one standard recording.
        self.client = FakeClient([recording()])
        # The release IDs the cover step was asked for.
        self.covers = []
        # Replace: the progress printer, the dialog function, the client class and the cover download.
        self.patches = [patch.object(worker, 'progress', self.lines.append),
                        patch.object(worker, 'dialog', self.dialog),
                        patch.object(music_catalog, 'MusicClient', lambda *a, **k: self.client),
                        patch.object(music_catalog, 'music_cover', self.cover)]
        # Start all the patches.
        for item in self.patches:
            # Start one patch.
            item.start()
        # A throwaway folder.
        self.directory = tempfile.TemporaryDirectory()
        # Delete it after the test.
        self.addCleanup(self.directory.cleanup)
        # Keep its path.
        self.dir = Path(self.directory.name)

    # Runs after each test.
    def tearDown(self):
        # Stop every patch.
        for item in self.patches:
            # Stop one patch.
            item.stop()
        # Put back the saved run token, settings and flag.
        worker.RUN_TOKEN, settings, worker.catalog_skip_all = self.saved
        # Empty the worker's settings.
        worker.catalog_settings.clear()
        # Refill them from the saved copy.
        worker.catalog_settings.update(settings)

    # The fake dialog: records what the worker asked.
    def dialog(self, script, *values):
        # Remember the script and values.
        self.dialogs.append((script, values))
        # Reply with whatever this test set as the answer.
        return self.answer(script, *values)

    # The fake cover download.
    def cover(self, release_id, *args, **kwargs):
        # Remember which release it was asked for.
        self.covers.append(release_id)
        # Return the test's own cover bytes if set, else a short fake JPEG, plus a report line.
        return getattr(self, 'cover_bytes', COVER), ['Cover: the original picture from the Cover Art Archive was used.']

    # Run a worker function and capture what it prints.
    def run_quiet(self, function, *args, **kwargs):
        # A text buffer for the output.
        output = io.StringIO()
        # Send standard output into the buffer while the function runs.
        with contextlib.redirect_stdout(output):
            # Run the function.
            result = function(*args, **kwargs)
        # Return its result and the printed text.
        return result, output.getvalue()

    # Build a music record for the song 'Money'. Keyword arguments replace fields.
    def record(self, **more):
        # Start from a new empty music record.
        record = library.new_music_record()
        # Fill in the title, artist and album.
        record.update(title='Money', artist='Pink Floyd', album=ALBUM)
        # Apply overrides.
        record.update(more)
        # Return the record.
        return record

    # A minimal probe result for a file with a duration in seconds and no chapters.
    def found(self, seconds=6.0):
        # FFprobe-style data: format duration as text, an empty chapter list.
        return {'format': {'duration': str(seconds)}, 'chapters': []}


# Protects the Settings: MusicBrainz is on by default, can be switched off, and that switching off films and episodes does not affect music.
class SettingsTests(Base):
    # Scenario: default is ticked; clearing the music list turns it off. A failure means music lookups run when the user turned them off, or never run.
    def test_musicbrainz_is_ticked_by_default_and_can_be_unticked(self):
        # Ticked by default.
        self.assertTrue(worker.music_ticked())
        # The ticked provider list for a song is just MusicBrainz.
        self.assertEqual([p.key for p in worker.ticked_providers('track', worker.music_providers('track', {}, client=self.client))],
                         ['musicbrainz'])
        # Settings with music emptied.
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        # Now it is off.
        self.assertFalse(worker.music_ticked())
        # And no provider is ticked.
        self.assertEqual(worker.ticked_providers('track', worker.music_providers('track', {}, client=self.client)), [])

    # Scenario: unticked. The lookup must not make any request. A failure means the app contacts MusicBrainz against the user's choice.
    def test_unticked_means_no_request_at_all(self):
        # Turn music off.
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        # Run the automatic lookup.
        result, _ = self.run_quiet(worker.lookup_automatic, self.record(), Path('Money.flac'), None, None, {}, self.found())
        # Result 'none': nothing was done.
        self.assertEqual(result, 'none')
        # The client was never called.
        self.assertEqual(self.client.calls, [])

    # Scenario: turn off movies and episodes only. Music stays on.
    def test_the_film_and_episode_ticks_do_not_change_music(self):
        # Empty the movie and episode lists.
        worker.catalog_settings.update(rules.parse_settings({'movie': [], 'episode': []}))
        # Music is still ticked.
        self.assertTrue(worker.music_ticked())


# Protects the lookup step of the worker: applying a sure match, leaving out uncertain edition facts, the three ways of handling doubt, and keeping a failure from failing the job.
class LookupTests(Base):
    # Helper: run the automatic lookup and return the result, the printed output and the extras table.
    def lookup(self, record=None, found=None, extras=None, source='Money.flac'):
        # A fresh extras table unless one was given.
        extras = {} if extras is None else extras
        # Run it with the record, source file name, no tools, the extras and the probe result.
        result, out = self.run_quiet(worker.lookup_automatic, record or self.record(), Path(source), None, None, extras,
                                     found or self.found())
        # Hand back everything.
        return result, out, extras

    # Scenario: one sure recording on one edition. Everything including the cover must be applied. A failure means a correct match is not written.
    def test_a_sure_song_is_applied_with_its_edition_and_cover(self):
        # A new record.
        record = self.record()
        # Run the lookup.
        result, _, extras = self.lookup(record)
        # Applied.
        self.assertEqual(result, 'applied')
        # The recording ID is set.
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)
        # Label, catalogue number and barcode from the release.
        self.assertEqual((record['label'], record['catalog_number'], record['barcode']), ('Harvest', 'SHVL 804', '077774646421'))
        # Track 2 of 10 and disc 1 of 1 from the release's track list.
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (2, 10, 1, 1))
        # Release and release-group IDs.
        self.assertEqual((record['ids']['musicbrainz_release'], record['ids']['musicbrainz_release_group']), (REL, GRP))
        # The ISRC.
        self.assertEqual(record['isrc'], 'GBAYE7300030')
        # Genre and original date.
        self.assertEqual((record['genres'], record['original_date']), (['rock'], '1973-03-01'))
        # The cover bytes are put in extras.
        self.assertEqual(extras['cover'], COVER)
        # The cover was asked for once, for this release.
        self.assertEqual(self.covers, [REL])
        # No dialog was shown.
        self.assertEqual(self.dialogs, [])

    # Scenario: the song is on two editions. Song facts are applied but edition facts and the cover are left out. A failure means a guessed edition's barcode or cover is written.
    def test_an_uncertain_edition_leaves_out_edition_facts_and_the_cover(self):
        # A client whose recording lists two releases.
        self.client = FakeClient([recording(releases=[release_ref(REL), release_ref(REL2)])])
        # A new record.
        record = self.record()
        # Run the lookup.
        result, _, extras = self.lookup(record)
        # It is applied.
        self.assertEqual(result, 'applied')
        # The song ID is set.
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)
        # These edition facts must stay empty.
        for field in ('label', 'catalog_number', 'barcode'):
            # Each is empty (the field name is shown on failure).
            self.assertEqual(record[field], '', field)
        # The release ID is not set.
        self.assertNotIn('musicbrainz_release', record['ids'])
        # No cover.
        self.assertNotIn('cover', extras)
        # No cover was downloaded.
        self.assertEqual(self.covers, [])
        # A note about the edition was recorded.
        self.assertTrue(any('edition' in line for line in extras['notes']), extras)

    # Scenario: the file is 200 s but the song is 6 s. It must not be applied. A failure means a wrong song's tags are written.
    def test_a_length_outside_tolerance_is_not_applied(self):
        # A new record.
        record = self.record()
        # Run with a 200 second file.
        result, _, _ = self.lookup(record, found=self.found(200.0))
        # Not applied.
        self.assertNotEqual(result, 'applied')
        # No IDs were set.
        self.assertEqual(record['ids'], {})

    # Scenario: no artist anywhere. No search is made. A failure means a title-only search is sent.
    def test_no_artist_means_no_search(self):
        # A record with an empty artist.
        record = self.record(artist='')
        # Run with a source name that has no artist.
        result, _, _ = self.lookup(record, source='Money.flac')
        # Nothing was done.
        self.assertEqual(result, 'none')
        # The client was not called.
        self.assertEqual(self.client.calls, [])

    # Scenario: the artist is missing from the tags but present in the file name. A failure means the file-name guess is not used.
    def test_the_artist_can_come_from_the_file_name(self):
        # Empty artist.
        record = self.record(artist='')
        # Source name 'Pink Floyd - Money.flac'.
        result, _, _ = self.lookup(record, source='Pink Floyd - Money.flac')
        # Applied.
        self.assertEqual(result, 'applied')
        # The artist came from the file name.
        self.assertEqual(record['artist'], 'Pink Floyd')

    # Helper: a case where the song is only possible.
    def unsure(self):
        # No length known in the file: the song is only possible, so the person must be asked.
        # A record and a probe result whose duration is the text 'None'.
        return self.record(), self.found(None)

    # Scenario: an unsure song under the default 'ask' setting. One question is asked and, with no answer, the file is skipped. A failure means the person is not asked, or a guess is written.
    def test_unsure_and_ask_pauses_with_a_question(self):
        # An unsure record and probe result.
        record, found = self.unsure()
        # Remove the format so no duration is known.
        found['format'] = {}
        # Run the lookup.
        result, _, _ = self.lookup(record, found)
        # One dialog was shown.
        self.assertEqual(len(self.dialogs), 1)
        # No answer means skipped.
        self.assertEqual(result, 'skipped')
        # The question mentions the song.
        self.assertTrue(any('Money' in str(value) for value in self.dialogs[0][1]), self.dialogs)

    # Scenario: setting 'hold'. The job carries on and the app is told through a printed review line. A failure means the job stops or the app is not told.
    def test_unsure_and_hold_carries_on_and_tells_the_app(self):
        # Set uncertain to 'hold'.
        worker.catalog_settings.update(rules.parse_settings({'uncertain': 'hold'}))
        # An unsure record and probe result.
        record, found = self.unsure()
        # No duration known (duration entry removed).
        found['format'] = {}
        # Run; keep just the result and the output.
        result, out = self.lookup(record, found)[:2]
        # Result 'held'.
        self.assertEqual(result, 'held')
        # No dialog.
        self.assertEqual(self.dialogs, [])
        # The worker printed the review marker with the run token.
        self.assertIn('MEEDYA_CATALOG_REVIEW=TOKEN:', out)
        # The review is for a track.
        self.assertIn('"kind": "track"', out)

    # Scenario: setting 'skip'. Nothing changes. A failure means the record is touched.
    def test_unsure_and_skip_changes_nothing(self):
        # Set uncertain to 'skip'.
        worker.catalog_settings.update(rules.parse_settings({'uncertain': 'skip'}))
        # An unsure record and probe result.
        record, found = self.unsure()
        # No duration known.
        found['format'] = {}
        # Keep a copy to compare.
        before = copy.deepcopy(record)
        # Run the lookup.
        result, _, _ = self.lookup(record, found)
        # Skipped.
        self.assertEqual(result, 'skipped')
        # The record is unchanged.
        self.assertEqual(record, before)
        # No dialog.
        self.assertEqual(self.dialogs, [])

    # Scenario: the person picks the offered entry in the question. A failure means a chosen entry is not applied.
    def test_a_chosen_entry_is_applied_under_ask(self):
        # An unsure record and probe result.
        record, found = self.unsure()
        # No duration known.
        found['format'] = {}
        # Answer the dialog with the first entry's label, numbered '1. '.
        self.answer = lambda *args: '1. ' + rules.label('track', worker.catalog_lookup.__dict__['track_candidate'](recording()))
        # Run the lookup.
        result, _, _ = self.lookup(record, found)
        # Applied.
        self.assertEqual(result, 'applied')
        # The recording ID is set.
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)

    # Scenario: the client fails. The lookup is skipped, not raised. A failure means a MusicBrainz outage would fail an export.
    def test_a_failed_lookup_never_fails_the_job(self):
        # A client that raises a 'failed' lookup error.
        self.client = FakeClient(error=music_catalog.MusicLookupError('down', 'failed'))
        # A new record.
        record = self.record()
        # Run the lookup.
        result, _, _ = self.lookup(record)
        # Skipped.
        self.assertEqual(result, 'skipped')
        # A line mentioning the failure was printed.
        self.assertTrue(any('lookup failed' in line for line in self.lines), self.lines)
        # Through the job entry point too: a surprise error is caught and the job goes on.
        # A client that raises an unexpected error.
        self.client = FakeClient(error=RuntimeError('odd'))
        # The safe entry point catches it and returns.
        outcome, _ = self.run_quiet(worker.lookup_for_job_safely, self.record(), Path('Money.flac'), None, None, False)
        # The outcome is None.
        self.assertIsNone(outcome)

    # Scenario: the user presses Stop during the lookup. A failure means Stop is swallowed.
    def test_a_stop_request_passes_through(self):
        # A client that raises Cancelled.
        self.client = FakeClient(error=job_control.Cancelled())
        # It must propagate.
        with self.assertRaises(job_control.Cancelled):
            # Run the safe entry point.
            self.run_quiet(worker.lookup_for_job_safely, self.record(), Path('Money.flac'), None, None, False)

    # Scenario: a file with three chapters and a release with three tracks is looked up as an album. A failure means chaptered albums are searched as songs.
    def test_an_album_with_chapters_is_looked_up_as_an_album(self):
        # A full album release with three tracks of 30, 60 and 90 seconds.
        album = {'id': REL, 'title': 'Live Set', 'artist_credit': 'Pink Floyd', 'artists': [{'id': ART, 'name': 'Pink Floyd'}],
                 'date': '2011-03-07', 'country': 'XE', 'status': 'Official', 'barcode': '5099902988320',
                 'labels': [{'name': 'Pink Floyd Records', 'catalog_number': 'PFRD 25'}],
                 'group': {'id': GRP, 'title': 'Live Set', 'first_release_date': '2011-03-07', 'genres': ['rock']},
                 'genres': [], 'score': 100,
                 'media': [{'position': 1, 'format': 'CD', 'track_count': 3, 'tracks': [
                     {'id': 't1', 'position': 1, 'number': '1', 'title': 'a', 'length_ms': 30000, 'recording_id': 'r1'},
                     {'id': 't2', 'position': 2, 'number': '2', 'title': 'b', 'length_ms': 60000, 'recording_id': 'r2'},
                     {'id': 't3', 'position': 3, 'number': '3', 'title': 'c', 'length_ms': 90000, 'recording_id': 'r3'}]}],
                 'track_total': 3}
        # A client that only knows the release.
        self.client = FakeClient(releases=[album])
        # Release lookups return that album.
        self.client.lookup_release = lambda mbid: copy.deepcopy(album)
        # A new record.
        record = library.new_music_record()
        # Fill in title, album and artist.
        record.update(title='Live Set', album='Live Set', artist='Pink Floyd')
        # A 180 second file with three chapters (0-30, 30-90, 90-180).
        found = {'format': {'duration': '180'}, 'chapters': [{'start_time': '0', 'end_time': '30'}, {'start_time': '30', 'end_time': '90'},
                                                           {'start_time': '90', 'end_time': '180'}]}
        # Run it with a source name that has the artist.
        result, _, extras = self.lookup(record, found, source='Pink Floyd - Live Set.mka')
        # Applied.
        self.assertEqual(result, 'applied')
        # Album and title are set.
        self.assertEqual((record['album'], record['title']), ('Live Set', 'Live Set'))
        # Label and barcode are taken over.
        self.assertEqual((record['label'], record['barcode']), ('Pink Floyd Records', '5099902988320'))
        # The first call was an album search.
        self.assertEqual(self.client.calls[0][0], 'search_releases')

    # Scenario: links as the user may paste them. A failure means a MusicBrainz web address is not read.
    def test_links(self):
        # A recording link gives kind and ID.
        self.assertEqual(worker.music_link('https://musicbrainz.org/recording/' + REC), ('recording', REC))
        # A release link in upper case with a query string gives the lower-case ID.
        self.assertEqual(worker.music_link('https://musicbrainz.org/release/' + REL.upper() + '?x=1'), ('release', REL))
        # A bare ID has no kind.
        self.assertEqual(worker.music_link(REC), (None, REC))
        # Another website gives nothing.
        self.assertIsNone(worker.music_link('https://example.org/'))


# Protects writing the found tags into the exported file: FLAC, MP3 and M4A tags and covers, MKA tags, and that a failed or damaging write leaves the original file alone.
# Skip if FFmpeg is not installed, because real sound files are needed.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class TagOutputTests(Base):
    # Make a 6 second sine tone with the extension of name; extra FFmpeg options may follow.
    def sound(self, name, *extra):
        # Where it goes.
        path = self.dir / name
        # Run FFmpeg quietly (check=True raises on failure).
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=6', *extra, str(path)], check=True)
        # Return the path.
        return path

    # Make a real JPEG cover.
    def real_cover(self):
        # Where the cover goes.
        path = self.dir / 'cover.jpg'
        # One red frame, 64 by 48.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48', '-frames:v', '1', str(path)], check=True)
        # Return the JPEG bytes.
        return path.read_bytes()

    # Helper: run the worker's tagging step on a file and return what it reported.
    def tag(self, path, source=None):
        # Collect the report lines.
        report = []
        # Call the real tag step.
        worker.tag_audio_output(path, source or Path('Pink Floyd - Money' + path.suffix), self.dir / ('out' + path.suffix),
                                path.suffix, report.append, worker.probe(path))
        # Return the report.
        return report

    # Helper: hash the audio of the file.
    def digests(self, path):
        # Imported here, inside the helper.
        from audio_export import audio_tracks
        # Probe the file.
        found = worker.probe(path)
        # Hash each audio track; the hashes prove the sound itself was not changed.
        return worker.track_digests(path, audio_tracks(found))

    # Helper: tag the file and check everything that must hold.
    def check(self, path, with_cover):
        # Hash the audio before.
        before = self.digests(path)
        # Use a real cover picture.
        self.cover_bytes = self.real_cover()
        # Tag the file.
        report = self.tag(path)
        # The report says the tags were written.
        self.assertTrue(any('Wrote the MusicBrainz tags' in line for line in report), report)
        # Read the tags back from the file.
        again = library.music_from_file(path, worker.probe)
        # Title, artist, album and label are right.
        self.assertEqual((again['title'], again['artist'], again['album'], again['label']), ('Money', 'Pink Floyd', ALBUM, 'Harvest'))
        # The recording ID is stored.
        self.assertEqual(again['ids']['musicbrainz_recording'], REC)
        # The audio hashes are unchanged.
        self.assertEqual(self.digests(path), before)
        # No leftover temporary 'tagged' file remains.
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith('tagged')], [])
        # Covers apply to some formats only.
        if with_cover:
            # The cover bytes are inside the file.
            self.assertIn(self.cover_bytes, path.read_bytes())

    # Scenario: a FLAC file.
    def test_flac(self):
        # Tag it and expect a cover too.
        self.check(self.sound('a.flac'), True)

    # Scenario: an MP3 file.
    def test_mp3(self):
        # Tag it (using the MP3 encoder) and expect a cover.
        self.check(self.sound('a.mp3', '-c:a', 'libmp3lame'), True)

    # Scenario: an M4A file.
    def test_m4a(self):
        # Tag it and expect a cover.
        self.check(self.sound('a.m4a'), True)

    # Skip unless mkvpropedit is installed. NOTE: the first half of this condition (that music_catalog.py exists) is always true, so only the mkvpropedit check matters.
    @unittest.skipUnless(Path(music_catalog.__file__).exists() and (__import__('shutil').which('mkvpropedit') or Path('/opt/homebrew/bin/mkvpropedit').exists()),
                         'MKVToolNix is needed')
    # Scenario: an MKA file takes tags but no cover. A failure means a cover is added or tags lost.
    def test_mka_has_tags_but_no_cover(self):
        # Make the MKA.
        path = self.sound('a.mka')
        # Tell the worker where the Matroska tools are.
        with patch.object(worker, 'matroska_package_tools', lambda: (worker.tool('mkvpropedit'), worker.tool('mkvextract'), None)):
            # Hash the audio.
            before = self.digests(path)
            # Tag it.
            report = self.tag(path)
            # The report says covers are not held.
            self.assertTrue(any('do not hold a cover' in line for line in report), report)
            # The label is read back.
            self.assertEqual(library.music_from_file(path, worker.probe, worker.tool('mkvextract'))['label'], 'Harvest')
            # The audio hashes are unchanged.
            self.assertEqual(self.digests(path), before)

    # Scenario: the FLAC writer raises. The file must stay as it was and the job must not fail. A failure means a damaged file or a crash.
    def test_a_writer_that_fails_leaves_the_checked_file_untouched_and_does_not_fail(self):
        # Make a FLAC.
        path = self.sound('a.flac')
        # Keep its bytes.
        original = path.read_bytes()
        # Make the writer fail.
        with patch.object(chapter_sound, 'write_music_flac', side_effect=ValueError('cannot')):
            # Tag it.
            report = self.tag(path)
        # The file is unchanged.
        self.assertEqual(path.read_bytes(), original)
        # The report says it could not be written.
        self.assertTrue(any('could not be written' in line for line in report), report)
        # No temporary file is left.
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith('tagged')], [])

    # Scenario: the writer damages the sound. The check must refuse the result. A failure means a damaged file replaces the good one.
    def test_a_changed_sound_is_refused(self):
        # Make a FLAC.
        path = self.sound('a.flac')
        # Keep its bytes.
        original = path.read_bytes()
        # The real writer.
        real = chapter_sound.write_music_flac

        # A writer that works, then flips one byte near the end.
        def damaging(source, target, names, cover=None):
            # Run the real writer.
            result = real(source, target, names, cover)
            # Read the output.
            data = bytearray(Path(target).read_bytes())
            # Flip all bits of one byte (XOR with 255).
            data[-100] ^= 0xFF
            # Write it back.
            Path(target).write_bytes(bytes(data))
            # Return the writer's result.
            return result
        # Use the damaging writer.
        with patch.object(chapter_sound, 'write_music_flac', damaging):
            # Tag it.
            report = self.tag(path)
        # The original is untouched.
        self.assertEqual(path.read_bytes(), original)
        # The report says it could not be written.
        self.assertTrue(any('could not be written' in line for line in report), report)

    # Scenario: no recordings found. No change and a clear note.
    def test_nothing_found_means_no_change(self):
        # A client with nothing.
        self.client = FakeClient([])
        # Make a FLAC.
        path = self.sound('a.flac')
        # Keep its bytes.
        original = path.read_bytes()
        # Tag it.
        report = self.tag(path)
        # Unchanged.
        self.assertEqual(path.read_bytes(), original)
        # The report says no tags were added.
        self.assertTrue(any('no tags were added' in line for line in report), report)

    # Scenario: OGG is not written yet and the user is told. A failure means silent success or a lookup that is thrown away.
    def test_ogg_says_it_is_not_written_yet(self):
        # An OGG file holding FLAC audio.
        path = self.sound('a.ogg', '-c:a', 'flac')
        # Keep its bytes.
        original = path.read_bytes()
        # Tag it.
        report = self.tag(path)
        # Unchanged.
        self.assertEqual(path.read_bytes(), original)
        # The report says OGG is not written.
        self.assertTrue(any('OGG' in line and 'not written' in line for line in report), report)
        # No lookup was made.
        self.assertEqual(self.client.calls, [])

    # Scenario: music unticked. Nothing is changed. A failure means the user's choice is ignored.
    def test_unticked_writes_nothing(self):
        # Turn music off.
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        # Make a FLAC.
        path = self.sound('a.flac')
        # Keep its bytes.
        original = path.read_bytes()
        # Tag it.
        self.tag(path)
        # Unchanged.
        self.assertEqual(path.read_bytes(), original)
        # No lookup was made.
        self.assertEqual(self.client.calls, [])



# Protects the whole export: the music step runs after the checks and before the file is published, only when asked, and never loses the file.
# Skip if FFmpeg is not installed.
@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class ExportTests(Base):
    """The whole export: the music step runs after the checks and before the file is published."""
    # Make a 6 second sine tone file.
    def make(self, name):
        # Where it goes.
        path = self.dir / name
        # Run FFmpeg quietly.
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=6', str(path)], check=True)
        # Return the path.
        return path

    # Scenario: export with lookup on. The published file has the tags. A failure means the step is not run, or the tags are lost.
    def test_an_exported_flac_is_tagged_and_published(self):
        # A source named 'Pink Floyd - Money.flac'.
        source = self.make('Pink Floyd - Money.flac')
        # The destination.
        destination = self.dir / 'out.flac'
        # Collect the report.
        report = []
        # Skip the lossy-conversion agreement.
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            # Export with lookup.
            worker.export_audio(source, destination, report.append, lookup=True)
        # The file was published.
        self.assertTrue(destination.exists())
        # It has the recording ID.
        self.assertEqual(library.music_from_file(destination)['ids']['musicbrainz_recording'], REC)
        # The report says tags were written.
        self.assertTrue(any('Wrote the MusicBrainz tags' in line for line in report), report)

    # Scenario: lookup switch off. No tag step, no request, a plain copy. A failure means the app contacts MusicBrainz without being asked.
    def test_no_lookup_switch_means_no_network_call_and_an_untouched_file(self):
        # A source.
        source = self.make('Pink Floyd - Money.flac')
        # The destination.
        destination = self.dir / 'out.flac'
        # Collect the report.
        report = []
        # Skip the agreement and watch the tag step.
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None), \
                patch.object(worker, 'tag_audio_output') as tagger:
            # Export without the lookup switch.
            worker.export_audio(source, destination, report.append)
        # The tag step was never called.
        tagger.assert_not_called()
        # No client calls. NOTE: the 'hasattr' test is always true (FakeClient has a calls list), so the conditional adds nothing.
        self.assertEqual(self.client.calls if hasattr(self.client, 'calls') else [], [])
        # The file was published.
        self.assertTrue(destination.exists())
        # No IDs in it.
        self.assertEqual(library.music_from_file(destination)['ids'], {})
        # The report never mentions MusicBrainz.
        self.assertFalse(any('MusicBrainz' in line for line in report), report)

    # Scenario: the lookup fails. The checked file is still published. A failure means a MusicBrainz outage loses the export.
    def test_a_failed_lookup_still_publishes_the_checked_file(self):
        # A failing client.
        self.client = FakeClient(error=music_catalog.MusicLookupError('down', 'failed'))
        # A source.
        source = self.make('Pink Floyd - Money.flac')
        # The destination.
        destination = self.dir / 'out.flac'
        # Collect the report.
        report = []
        # Skip the agreement.
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            # Export with lookup.
            worker.export_audio(source, destination, report.append, lookup=True)
        # The file was published.
        self.assertTrue(destination.exists())
        # No IDs.
        self.assertEqual(library.music_from_file(destination)['ids'], {})
        # The report says no tags were added.
        self.assertTrue(any('no tags were added' in line for line in report), report)

    # Scenario: Stop during the lookup. It must be raised and nothing published. A failure means Stop is swallowed or a half-finished file appears.
    def test_a_stop_request_during_the_lookup_is_not_swallowed(self):
        # A client that raises Cancelled.
        self.client = FakeClient(error=job_control.Cancelled())
        # A source.
        source = self.make('Pink Floyd - Money.flac')
        # The destination.
        destination = self.dir / 'out.flac'
        # Skip the agreement.
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            # It must raise Cancelled.
            with self.assertRaises(job_control.Cancelled):
                # Export with lookup.
                worker.export_audio(source, destination, lambda line: None, lookup=True)
        # Nothing was published.
        self.assertFalse(destination.exists())


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
