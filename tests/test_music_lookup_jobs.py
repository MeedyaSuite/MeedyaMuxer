# Checks the music lookup inside the worker (#391, D-243 to D-246): the tick, sure, unsure (ask, hold, skip), a failed
# lookup, a stop request, and the tags written into an exported audio file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network and no dialogs: a fake MusicBrainz client answers from hand-written parsed answers, and the cover step is replaced.
Sound files are made with FFmpeg and tagged by the real writers."""
import contextlib
import copy
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import catalog_lookup as rules
import chapter_sound
import job_control
import library_metadata as library
import media_fixtures as media
import music_catalog
import remux_helper as worker

REC = 'b1a9c0e9-d987-4042-ae91-78d6a3267d69'
REL = '1e477f68-c407-4eae-ad01-518528cedc2c'
REL2 = '2e477f68-c407-4eae-ad01-518528cedc2d'
GRP = 'f44f4f73-a714-31a1-a4b8-bfcaaf311f50'
ART = '83d91898-7763-47d7-b03b-b92132375c47'
RTK = '0f2d1c3a-7e0b-4c0e-9b1a-2f2f4d9d3a11'
ALBUM = 'The Dark Side of the Moon'
COVER = b'\xff\xd8\xff\xe0cover'   # not a readable picture: used where only the bytes matter


def release_ref(identifier=REL):
    return {'id': identifier, 'title': ALBUM, 'date': '1973-03-01', 'country': 'GB', 'status': 'Official',
            'group': {'id': GRP, 'title': ALBUM, 'first_release_date': '1973-03-01', 'genres': []}, 'track_count': 10}


def recording(**more):
    found = {'id': REC, 'title': 'Money', 'artist_credit': 'Pink Floyd', 'artists': [{'id': ART, 'name': 'Pink Floyd'}],
             'length_ms': 6000, 'score': 100, 'isrcs': ['GBAYE7300030'], 'genres': ['rock'], 'video': False,
             'releases': [release_ref()]}
    found.update(more)
    return found


def full_release():
    return {'id': REL, 'title': ALBUM, 'artist_credit': 'Pink Floyd', 'artists': [{'id': ART, 'name': 'Pink Floyd'}],
            'date': '1973-03-01', 'country': 'GB', 'status': 'Official', 'barcode': '077774646421',
            'labels': [{'name': 'Harvest', 'catalog_number': 'SHVL 804'}],
            'group': {'id': GRP, 'title': ALBUM, 'first_release_date': '1973-03-01', 'genres': []}, 'genres': [], 'score': None,
            'media': [{'position': 1, 'format': 'LP', 'track_count': 10,
                       'tracks': [{'id': RTK, 'position': 2, 'number': '2', 'title': 'Money', 'length_ms': 6000,
                                   'recording_id': REC, 'isrcs': [], 'artist_credit': ''}]}], 'track_total': 10}


class FakeClient:
    """Stands in for music_catalog.MusicClient and records what it was asked."""
    def __init__(self, recordings=(), releases=(), error=None):
        self.recordings, self.releases, self.error, self.calls = list(recordings), list(releases), error, []

    def ask(self, name, *args):
        self.calls.append((name, args))
        if self.error:
            raise self.error
        return None

    def search_recordings(self, title, artist, album='', isrc='', limit=10):
        self.ask('search_recordings', title, artist, album)
        return copy.deepcopy(self.recordings)

    def search_releases(self, title, artist, limit=10):
        self.ask('search_releases', title, artist)
        return copy.deepcopy(self.releases)

    def lookup_release(self, mbid):
        self.ask('lookup_release', mbid)
        return full_release()

    def lookup_recording(self, mbid):
        self.ask('lookup_recording', mbid)
        return recording()

    def lookup_isrc(self, isrc):
        self.ask('lookup_isrc', isrc)
        return []


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = (worker.RUN_TOKEN, dict(worker.catalog_settings), worker.catalog_skip_all)
        worker.RUN_TOKEN, worker.catalog_skip_all = 'TOKEN', False
        worker.catalog_settings.update(rules.parse_settings(None))
        self.lines, self.dialogs = [], []
        self.answer = lambda *args: None
        self.client = FakeClient([recording()])
        self.covers = []
        self.patches = [patch.object(worker, 'progress', self.lines.append),
                        patch.object(worker, 'dialog', self.dialog),
                        patch.object(music_catalog, 'MusicClient', lambda *a, **k: self.client),
                        patch.object(music_catalog, 'music_cover', self.cover)]
        for item in self.patches:
            item.start()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.dir = Path(self.directory.name)

    def tearDown(self):
        for item in self.patches:
            item.stop()
        worker.RUN_TOKEN, settings, worker.catalog_skip_all = self.saved
        worker.catalog_settings.clear()
        worker.catalog_settings.update(settings)

    def dialog(self, script, *values):
        self.dialogs.append((script, values))
        return self.answer(script, *values)

    def cover(self, release_id, *args, **kwargs):
        self.covers.append(release_id)
        return getattr(self, 'cover_bytes', COVER), ['Cover: the original picture from the Cover Art Archive was used.']

    def run_quiet(self, function, *args, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = function(*args, **kwargs)
        return result, output.getvalue()

    def record(self, **more):
        record = library.new_music_record()
        record.update(title='Money', artist='Pink Floyd', album=ALBUM)
        record.update(more)
        return record

    def found(self, seconds=6.0):
        return {'format': {'duration': str(seconds)}, 'chapters': []}


class SettingsTests(Base):
    def test_musicbrainz_is_ticked_by_default_and_can_be_unticked(self):
        self.assertTrue(worker.music_ticked())
        self.assertEqual([p.key for p in worker.ticked_providers('track', worker.music_providers('track', {}, client=self.client))],
                         ['musicbrainz'])
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        self.assertFalse(worker.music_ticked())
        self.assertEqual(worker.ticked_providers('track', worker.music_providers('track', {}, client=self.client)), [])

    def test_unticked_means_no_request_at_all(self):
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        result, _ = self.run_quiet(worker.lookup_automatic, self.record(), Path('Money.flac'), None, None, {}, self.found())
        self.assertEqual(result, 'none')
        self.assertEqual(self.client.calls, [])

    def test_the_film_and_episode_ticks_do_not_change_music(self):
        worker.catalog_settings.update(rules.parse_settings({'movie': [], 'episode': []}))
        self.assertTrue(worker.music_ticked())


class LookupTests(Base):
    def lookup(self, record=None, found=None, extras=None, source='Money.flac'):
        extras = {} if extras is None else extras
        result, out = self.run_quiet(worker.lookup_automatic, record or self.record(), Path(source), None, None, extras,
                                     found or self.found())
        return result, out, extras

    def test_a_sure_song_is_applied_with_its_edition_and_cover(self):
        record = self.record()
        result, _, extras = self.lookup(record)
        self.assertEqual(result, 'applied')
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)
        self.assertEqual((record['label'], record['catalog_number'], record['barcode']), ('Harvest', 'SHVL 804', '077774646421'))
        self.assertEqual((record['track'], record['track_total'], record['disc'], record['disc_total']), (2, 10, 1, 1))
        self.assertEqual((record['ids']['musicbrainz_release'], record['ids']['musicbrainz_release_group']), (REL, GRP))
        self.assertEqual(record['isrc'], 'GBAYE7300030')
        self.assertEqual((record['genres'], record['original_date']), (['rock'], '1973-03-01'))
        self.assertEqual(extras['cover'], COVER)
        self.assertEqual(self.covers, [REL])
        self.assertEqual(self.dialogs, [])

    def test_an_uncertain_edition_leaves_out_edition_facts_and_the_cover(self):
        self.client = FakeClient([recording(releases=[release_ref(REL), release_ref(REL2)])])
        record = self.record()
        result, _, extras = self.lookup(record)
        self.assertEqual(result, 'applied')
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)
        for field in ('label', 'catalog_number', 'barcode'):
            self.assertEqual(record[field], '', field)
        self.assertNotIn('musicbrainz_release', record['ids'])
        self.assertNotIn('cover', extras)
        self.assertEqual(self.covers, [])
        self.assertTrue(any('edition' in line for line in extras['notes']), extras)

    def test_a_length_outside_tolerance_is_not_applied(self):
        record = self.record()
        result, _, _ = self.lookup(record, found=self.found(200.0))
        self.assertNotEqual(result, 'applied')
        self.assertEqual(record['ids'], {})

    def test_no_artist_means_no_search(self):
        record = self.record(artist='')
        result, _, _ = self.lookup(record, source='Money.flac')
        self.assertEqual(result, 'none')
        self.assertEqual(self.client.calls, [])

    def test_the_artist_can_come_from_the_file_name(self):
        record = self.record(artist='')
        result, _, _ = self.lookup(record, source='Pink Floyd - Money.flac')
        self.assertEqual(result, 'applied')
        self.assertEqual(record['artist'], 'Pink Floyd')

    def unsure(self):
        # No length known in the file: the song is only possible, so the person must be asked.
        return self.record(), self.found(None)

    def test_unsure_and_ask_pauses_with_a_question(self):
        record, found = self.unsure()
        found['format'] = {}
        result, _, _ = self.lookup(record, found)
        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(result, 'skipped')
        self.assertTrue(any('Money' in str(value) for value in self.dialogs[0][1]), self.dialogs)

    def test_unsure_and_hold_carries_on_and_tells_the_app(self):
        worker.catalog_settings.update(rules.parse_settings({'uncertain': 'hold'}))
        record, found = self.unsure()
        found['format'] = {}
        result, out = self.lookup(record, found)[:2]
        self.assertEqual(result, 'held')
        self.assertEqual(self.dialogs, [])
        self.assertIn('MEEDYA_CATALOG_REVIEW=TOKEN:', out)
        self.assertIn('"kind": "track"', out)

    def test_unsure_and_skip_changes_nothing(self):
        worker.catalog_settings.update(rules.parse_settings({'uncertain': 'skip'}))
        record, found = self.unsure()
        found['format'] = {}
        before = copy.deepcopy(record)
        result, _, _ = self.lookup(record, found)
        self.assertEqual(result, 'skipped')
        self.assertEqual(record, before)
        self.assertEqual(self.dialogs, [])

    def test_a_chosen_entry_is_applied_under_ask(self):
        record, found = self.unsure()
        found['format'] = {}
        self.answer = lambda *args: '1. ' + rules.label('track', worker.catalog_lookup.__dict__['track_candidate'](recording()))
        result, _, _ = self.lookup(record, found)
        self.assertEqual(result, 'applied')
        self.assertEqual(record['ids']['musicbrainz_recording'], REC)

    def test_a_failed_lookup_never_fails_the_job(self):
        self.client = FakeClient(error=music_catalog.MusicLookupError('down', 'failed'))
        record = self.record()
        result, _, _ = self.lookup(record)
        self.assertEqual(result, 'skipped')
        self.assertTrue(any('lookup failed' in line for line in self.lines), self.lines)
        # Through the job entry point too: a surprise error is caught and the job goes on.
        self.client = FakeClient(error=RuntimeError('odd'))
        outcome, _ = self.run_quiet(worker.lookup_for_job_safely, self.record(), Path('Money.flac'), None, None, False)
        self.assertIsNone(outcome)

    def test_a_stop_request_passes_through(self):
        self.client = FakeClient(error=job_control.Cancelled())
        with self.assertRaises(job_control.Cancelled):
            self.run_quiet(worker.lookup_for_job_safely, self.record(), Path('Money.flac'), None, None, False)

    def test_an_album_with_chapters_is_looked_up_as_an_album(self):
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
        self.client = FakeClient(releases=[album])
        self.client.lookup_release = lambda mbid: copy.deepcopy(album)
        record = library.new_music_record()
        record.update(title='Live Set', album='Live Set', artist='Pink Floyd')
        found = {'format': {'duration': '180'}, 'chapters': [{'start_time': '0', 'end_time': '30'}, {'start_time': '30', 'end_time': '90'},
                                                           {'start_time': '90', 'end_time': '180'}]}
        result, _, extras = self.lookup(record, found, source='Pink Floyd - Live Set.mka')
        self.assertEqual(result, 'applied')
        self.assertEqual((record['album'], record['title']), ('Live Set', 'Live Set'))
        self.assertEqual((record['label'], record['barcode']), ('Pink Floyd Records', '5099902988320'))
        self.assertEqual(self.client.calls[0][0], 'search_releases')

    def test_links(self):
        self.assertEqual(worker.music_link('https://musicbrainz.org/recording/' + REC), ('recording', REC))
        self.assertEqual(worker.music_link('https://musicbrainz.org/release/' + REL.upper() + '?x=1'), ('release', REL))
        self.assertEqual(worker.music_link(REC), (None, REC))
        self.assertIsNone(worker.music_link('https://example.org/'))


@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class TagOutputTests(Base):
    def sound(self, name, *extra):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=6', *extra, str(path)], check=True)
        return path

    def real_cover(self):
        path = self.dir / 'cover.jpg'
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=red:s=64x48', '-frames:v', '1', str(path)], check=True)
        return path.read_bytes()

    def tag(self, path, source=None):
        report = []
        worker.tag_audio_output(path, source or Path('Pink Floyd - Money' + path.suffix), self.dir / ('out' + path.suffix),
                                path.suffix, report.append, worker.probe(path))
        return report

    def digests(self, path):
        from audio_export import audio_tracks
        found = worker.probe(path)
        return worker.track_digests(path, audio_tracks(found))

    def check(self, path, with_cover):
        before = self.digests(path)
        self.cover_bytes = self.real_cover()
        report = self.tag(path)
        self.assertTrue(any('Wrote the MusicBrainz tags' in line for line in report), report)
        again = library.music_from_file(path, worker.probe)
        self.assertEqual((again['title'], again['artist'], again['album'], again['label']), ('Money', 'Pink Floyd', ALBUM, 'Harvest'))
        self.assertEqual(again['ids']['musicbrainz_recording'], REC)
        self.assertEqual(self.digests(path), before)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith('tagged')], [])
        if with_cover:
            self.assertIn(self.cover_bytes, path.read_bytes())

    def test_flac(self):
        self.check(self.sound('a.flac'), True)

    def test_mp3(self):
        self.check(self.sound('a.mp3', '-c:a', 'libmp3lame'), True)

    def test_m4a(self):
        self.check(self.sound('a.m4a'), True)

    @unittest.skipUnless(Path(music_catalog.__file__).exists() and (__import__('shutil').which('mkvpropedit') or Path('/opt/homebrew/bin/mkvpropedit').exists()),
                         'MKVToolNix is needed')
    def test_mka_has_tags_but_no_cover(self):
        path = self.sound('a.mka')
        with patch.object(worker, 'matroska_package_tools', lambda: (worker.tool('mkvpropedit'), worker.tool('mkvextract'), None)):
            before = self.digests(path)
            report = self.tag(path)
            self.assertTrue(any('do not hold a cover' in line for line in report), report)
            self.assertEqual(library.music_from_file(path, worker.probe, worker.tool('mkvextract'))['label'], 'Harvest')
            self.assertEqual(self.digests(path), before)

    def test_a_writer_that_fails_leaves_the_checked_file_untouched_and_does_not_fail(self):
        path = self.sound('a.flac')
        original = path.read_bytes()
        with patch.object(chapter_sound, 'write_music_flac', side_effect=ValueError('cannot')):
            report = self.tag(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(any('could not be written' in line for line in report), report)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith('tagged')], [])

    def test_a_changed_sound_is_refused(self):
        path = self.sound('a.flac')
        original = path.read_bytes()
        real = chapter_sound.write_music_flac

        def damaging(source, target, names, cover=None):
            result = real(source, target, names, cover)
            data = bytearray(Path(target).read_bytes())
            data[-100] ^= 0xFF
            Path(target).write_bytes(bytes(data))
            return result
        with patch.object(chapter_sound, 'write_music_flac', damaging):
            report = self.tag(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(any('could not be written' in line for line in report), report)

    def test_nothing_found_means_no_change(self):
        self.client = FakeClient([])
        path = self.sound('a.flac')
        original = path.read_bytes()
        report = self.tag(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(any('no tags were added' in line for line in report), report)

    def test_ogg_says_it_is_not_written_yet(self):
        path = self.sound('a.ogg', '-c:a', 'flac')
        original = path.read_bytes()
        report = self.tag(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(any('OGG' in line and 'not written' in line for line in report), report)
        self.assertEqual(self.client.calls, [])

    def test_unticked_writes_nothing(self):
        worker.catalog_settings.update(rules.parse_settings({'music': []}))
        path = self.sound('a.flac')
        original = path.read_bytes()
        self.tag(path)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.client.calls, [])



@unittest.skipUnless(media.FFMPEG, 'FFmpeg is needed to make the sound files')
class ExportTests(Base):
    """The whole export: the music step runs after the checks and before the file is published."""
    def make(self, name):
        path = self.dir / name
        subprocess.run([media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=6', str(path)], check=True)
        return path

    def test_an_exported_flac_is_tagged_and_published(self):
        source = self.make('Pink Floyd - Money.flac')
        destination = self.dir / 'out.flac'
        report = []
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            worker.export_audio(source, destination, report.append, lookup=True)
        self.assertTrue(destination.exists())
        self.assertEqual(library.music_from_file(destination)['ids']['musicbrainz_recording'], REC)
        self.assertTrue(any('Wrote the MusicBrainz tags' in line for line in report), report)

    def test_no_lookup_switch_means_no_network_call_and_an_untouched_file(self):
        source = self.make('Pink Floyd - Money.flac')
        destination = self.dir / 'out.flac'
        report = []
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None), \
                patch.object(worker, 'tag_audio_output') as tagger:
            worker.export_audio(source, destination, report.append)
        tagger.assert_not_called()
        self.assertEqual(self.client.calls if hasattr(self.client, 'calls') else [], [])
        self.assertTrue(destination.exists())
        self.assertEqual(library.music_from_file(destination)['ids'], {})
        self.assertFalse(any('MusicBrainz' in line for line in report), report)

    def test_a_failed_lookup_still_publishes_the_checked_file(self):
        self.client = FakeClient(error=music_catalog.MusicLookupError('down', 'failed'))
        source = self.make('Pink Floyd - Money.flac')
        destination = self.dir / 'out.flac'
        report = []
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            worker.export_audio(source, destination, report.append, lookup=True)
        self.assertTrue(destination.exists())
        self.assertEqual(library.music_from_file(destination)['ids'], {})
        self.assertTrue(any('no tags were added' in line for line in report), report)

    def test_a_stop_request_during_the_lookup_is_not_swallowed(self):
        self.client = FakeClient(error=job_control.Cancelled())
        source = self.make('Pink Floyd - Money.flac')
        destination = self.dir / 'out.flac'
        with patch.object(worker, 'agree_to_losses', lambda *a, **k: None):
            with self.assertRaises(job_control.Cancelled):
                worker.export_audio(source, destination, lambda line: None, lookup=True)
        self.assertFalse(destination.exists())


if __name__ == '__main__':
    unittest.main()
