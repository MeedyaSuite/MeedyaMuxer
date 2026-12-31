# Round trips of the MeedyaMeta fields through the Metadata editor's own save, on real MP4, MOV and MKV files (D-317).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Small generated files are inspected and saved as the app does it (package export). Needs ffmpeg and MKVToolNix."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))

import library_metadata as library  # noqa: E402
import meedyameta_fields as fields  # noqa: E402
import remux_helper as worker  # noqa: E402

TOOLS = all(shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'mkvmerge', 'mkvpropedit', 'mkvextract'))


def make(path, audio=1, codec=('-c:a', 'aac'), channels=2):
    """A one-second file with a picture and `audio` sound tracks."""
    command = ['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=128x96:rate=10:duration=1']
    for number in range(audio):
        command += ['-f', 'lavfi', '-i', f'sine=frequency={400 + 100 * number}:sample_rate=48000:duration=1']
    command += ['-map', '0:v']
    for number in range(audio):
        command += ['-map', f'{number + 1}:a']
    command += ['-c:v', 'mpeg4', *codec, '-ac', str(channels), str(path)]
    subprocess.run(command, check=True, capture_output=True)


def inspect(path):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        worker.run_metadata_job(str(path), '--metadata-inspect')
    line = next(line for line in output.getvalue().splitlines() if line.startswith('MEEDYA_METADATA='))
    return json.loads(line.partition('=')[2])


def rows(document):
    return {row['id']: row for section in document['meedyaMeta']['sections'] for row in section['fields']}


@unittest.skipUnless(TOOLS, 'ffmpeg and MKVToolNix are needed')
class RoundTrips(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='meedyameta-editor-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        # Run logs and settings go to a scratch home, never the person's own.
        home = patch.dict(os.environ, {'HOME': str(self.folder)})
        home.start()
        self.addCleanup(home.stop)

    def save(self, source, document=None, file=None, tracks=None, expect=None, titles=None, **more):
        """Export a package with these MeedyaMeta edits and return the new media file."""
        document = document or inspect(source)
        destination = Path(tempfile.mkdtemp(dir=self.folder))
        edits = dict(revision=document['revision'], destination=str(destination), fields={}, tracks=titles or {},
                     trackProperties={}, replaceOriginal=False,
                     meedyaMeta={'file': file or {}, 'tracks': tracks or {}})
        edits.update(more)
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                worker.run_metadata_job(str(source), '--metadata-edit', edits, batch=True)
            except SystemExit:
                if expect is None:
                    self.fail(output.getvalue()[-3000:])
        if expect is not None:
            self.assertIn(expect, output.getvalue())
            return None
        return destination / f'{source.stem} - library package' / source.name

    def foreign(self, path):
        """Add a tag the editor does not show."""
        if path.suffix == '.mkv':
            xml = self.folder / 'foreign.xml'
            xml.write_text('<Tags><Tag><Targets/><Simple><Name>SOMETHING_ELSE</Name><String>keep</String></Simple>'
                           '</Tag></Tags>')
            subprocess.run(['mkvpropedit', str(path), '--tags', f'global:{xml}'], check=True, capture_output=True)
        else:
            library.write_mp4_tags(path, [(b'----', library.freeform('SomethingElse', 'keep', b'org.example')),
                                          (b'----', library.freeform('Unknown', 'keep', b'MeedyaMeta'))])

    def has_foreign(self, path):
        probe = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(path)],
                                          check=True, capture_output=True).stdout)
        return 'keep' in probe['format'].get('tags', {}).values()

    def round_trip(self, name, audio):
        source = self.folder / name
        make(source, audio)
        self.foreign(source)
        document = inspect(source)
        marks = [track for track in document['tracks'] if 'mark' in track]
        self.assertEqual(len(marks), audio)
        first = marks[0]['id']
        saved = self.save(source, document, tracks={first: 'binaural'}, file={
            'IsAI': '1', 'AIEnhanceDetail': 'tool x', 'PlaybackStartMs': '0:00:00.200', 'IMDbId': 'tt1234567',
            'EIDRId': '10.5240/7791-8534-2c23-9030-8610-5'})
        again = inspect(saved)
        self.assertEqual(rows(again)['IsAI']['value'], '1')
        self.assertEqual(rows(again)['AIEnhanceDetail']['value'], 'tool x')
        self.assertEqual(rows(again)['PlaybackStartMs']['value'], '00:00:00.200')
        self.assertEqual(rows(again)['PlaybackStart']['value'], '00:00:00.200')
        self.assertEqual(rows(again)['IMDbId']['value'], 'tt1234567')
        self.assertEqual(rows(again)['EIDRId']['value'], '10.5240/7791-8534-2C23-9030-8610-5')
        found = {track['id']: track['mark']['value'] for track in again['tracks'] if 'mark' in track}
        self.assertEqual(found[first], 'binaural')
        self.assertEqual([value for key, value in found.items() if key != first], ['none'] * (audio - 1))
        self.assertTrue(self.has_foreign(saved))
        # The shared stereo reader sees the mark on that track only.
        movie = worker.probe(saved)
        kinds = [('binaural', 'tag') in worker.stereo_findings(movie, stream)
                 for stream in movie['streams'] if stream['codec_type'] == 'audio']
        self.assertEqual(kinds, [True] + [False] * (audio - 1))
        # Empty means removed; the mark changes to another one.
        cleared = self.save(saved, again, tracks={first: 'headphone'},
                            file={'IsAI': '', 'PlaybackStartMs': '', 'IMDbId': '', 'EIDRId': ''})
        last = inspect(cleared)
        for key in ('IsAI', 'PlaybackStartMs', 'IMDbId', 'EIDRId'):
            self.assertEqual(rows(last)[key]['value'], '', key)
        self.assertNotIn('PlaybackStart', rows(last))
        self.assertEqual(rows(last)['AIEnhanceDetail']['value'], 'tool x')
        self.assertEqual({t['id']: t['mark']['value'] for t in last['tracks'] if 'mark' in t}[first], 'headphone')
        self.assertTrue(self.has_foreign(cleared))
        held = worker.read_meedyameta(cleared, worker.probe(cleared),
                                      worker.matroska_package_tools() if cleared.suffix == '.mkv' else None)
        for key in ('isai', 'is_ai', 'imdbid', 'eidrid', 'eidr', 'playbackstartms', 'playbackstart'):
            self.assertNotIn(key, held['file'])
        none = self.save(cleared, last, tracks={first: 'none'})
        self.assertEqual([t['mark']['value'] for t in inspect(none)['tracks'] if 'mark' in t], ['none'] * audio)

    def mark_with_title(self, name, audio):
        """The app changes the track name in the same save as the mark (MetadataMarks.title)."""
        source = self.folder / name
        make(source, audio)
        document = inspect(source)
        track = next(track for track in document['tracks'] if 'mark' in track)
        first = track['id']
        plain, named = 'Main sound', 'Main sound (Binaural)'
        saved = self.save(source, document, tracks={first: 'binaural'}, titles={first: named})
        again = inspect(saved)
        held = next(track for track in again['tracks'] if track['id'] == first)
        self.assertEqual((held['title'], held['mark']['value']), (named, 'binaural'))
        unmarked = self.save(saved, again, tracks={first: 'none'}, titles={first: plain})
        last = next(track for track in inspect(unmarked)['tracks'] if track['id'] == first)
        self.assertEqual((last['title'], last['mark']['value']), (plain, 'none'))

    def test_mark_with_title_mp4_one_track(self):
        self.mark_with_title('one.mp4', 1)

    def test_mark_with_title_mp4_several_tracks(self):
        self.mark_with_title('two.mp4', 2)

    def test_mark_with_title_mov_one_track(self):
        self.mark_with_title('one.mov', 1)

    def test_mark_with_title_mov_several_tracks(self):
        self.mark_with_title('two.mov', 2)

    def test_mark_with_title_mkv_one_track(self):
        self.mark_with_title('one.mkv', 1)

    def test_mark_with_title_mkv_several_tracks(self):
        self.mark_with_title('two.mkv', 2)

    def test_mkv_tags_that_were_not_edited_are_kept(self):
        """A season's or series' own tag, and a language or nested entry beside the plain one, stay."""
        source = self.folder / 'kept.mkv'
        make(source)
        entry = lambda name, value, more='': f'<Simple><Name>{name}</Name><String>{value}</String>{more}</Simple>'
        level = lambda number, body: f'<Tag><Targets><TargetTypeValue>{number}</TargetTypeValue></Targets>{body}</Tag>'
        nested = entry('Inner', 'x')
        xml = self.folder / 'tags.xml'
        xml.write_text('<Tags>'
                       + level(70, entry('IMDB', 'tt7000000')) + level(60, entry('IMDB', 'tt6000000'))
                       + level(50, entry('IMDB', 'tt5000000')
                               + entry('IMDB', 'tt5000001', '<TagLanguage>fre</TagLanguage>')
                               + entry('IMDB', 'tt5000002', nested))
                       + level(30, entry('MeedyaMeta:AIEnhanceDetail', 'song'))
                       + '</Tags>')
        subprocess.run(['mkvpropedit', str(source), '--tags', f'global:{xml}'], check=True, capture_output=True)
        document = inspect(source)
        self.assertEqual(rows(document)['IMDbId']['value'], 'tt5000000')
        saved = self.save(source, document, file={'IMDbId': 'tt1234567', 'AIEnhanceDetail': 'new'})
        tags = library.matroska_tags(saved, shutil.which('mkvextract'))
        held = [(library.matroska_tag_level(tag), simple.findtext('Name'), simple.findtext('String'))
                for tag in tags.findall('Tag') for simple in tag.findall('Simple')]
        for kept in (('70', 'IMDB', 'tt7000000'), ('60', 'IMDB', 'tt6000000'), ('50', 'IMDB', 'tt5000001'),
                     ('50', 'IMDB', 'tt5000002'), ('30', 'MeedyaMeta:AIEnhanceDetail', 'new')):
            self.assertIn(kept, held)
        self.assertNotIn('tt5000000', [value for _, _, value in held])
        again = inspect(saved)
        self.assertEqual(rows(again)['IMDbId']['value'], 'tt1234567')

    def test_mp4_one_track(self):
        self.round_trip('one.mp4', 1)

    def test_mp4_several_tracks(self):
        self.round_trip('two.mp4', 2)

    def test_mov(self):
        self.round_trip('one.mov', 1)

    def test_mkv_one_track(self):
        self.round_trip('one.mkv', 1)

    def test_mkv_several_tracks(self):
        self.round_trip('two.mkv', 2)

    def test_odd_values_are_kept_until_changed(self):
        source = self.folder / 'odd.mp4'
        make(source)
        library.write_mp4_tags(source, [(b'----', library.freeform('IsAI', 'maybe', b'MeedyaMeta')),
                                        (b'----', library.freeform('isBinaural', 'perhaps', b'MeedyaMeta'))])
        saved = self.save(source, file={'AIUsed': '1'})
        held = fields.read_mp4_file_tags(saved)
        self.assertEqual([value for _, value in held['isai']], ['maybe'])
        self.assertEqual([value for _, value in held['isbinaural']], ['perhaps'])

    def test_a_changed_file_fails_safely(self):
        source = self.folder / 'stale.mp4'
        make(source)
        document = inspect(source)
        library.write_mp4_tags(source, [(b'----', library.freeform('Unknown', 'x', b'MeedyaMeta'))])
        before = source.read_bytes()
        self.save(source, document, file={'IsAI': '1'}, expect='source changed', replaceOriginal=True)
        self.assertEqual(source.read_bytes(), before)

    def test_a_dolby_headphone_track_cannot_be_marked_binaural(self):
        source = self.folder / 'headphone.mp4'
        make(source, codec=('-c:a', 'ac3', '-b:a', '192k', '-dheadphone_mode', '2'))
        document = inspect(source)
        mark = next(track['mark'] for track in document['tracks'] if 'mark' in track)
        self.assertEqual([choice['id'] for choice in mark['choices']], ['none', 'headphone'])
        self.save(source, document, tracks={'1': 'binaural'}, expect='cannot be given that mark')


if __name__ == '__main__':
    unittest.main()
