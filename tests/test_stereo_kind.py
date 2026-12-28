# Tests for the kinds of two-channel sound (src/engine/stereo_kind.py, D-316, D-318, #504) and the places that use it.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""What says a track is matrixed, made for headphones or binaural; that a tag or name is never shown as if the sound
said it; that copies are tagged isHeadphoneProcessed and never isBinaural; and that a join keeps a tag only when every
part has it. Clip tests use generated files and are skipped without FFmpeg (and MKVToolNix for the MKV ones)."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import library_metadata as library
import properties_model
import remux_helper as worker
import stereo_kind

FFMPEG = shutil.which('ffmpeg')
MKVTOOLNIX = shutil.which('mkvpropedit') and shutil.which('mkvextract')


def stereo(codec='aac', index=0, channels=2, **tags):
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
            'tags': dict({'language': 'eng'}, **tags), 'disposition': {}}


class ClassifyTests(unittest.TestCase):
    def test_plain_and_stated_plain(self):
        self.assertEqual(stereo_kind.classify(stereo()), [])
        self.assertEqual(stereo_kind.describe([]), 'Stereo')
        self.assertEqual(stereo_kind.describe(stereo_kind.classify(stereo('ac3'), {'dsurmod': 1})),
                         'Stereo (the sound says plain)')

    def test_dolby_flags_come_from_the_sound(self):
        found = stereo_kind.classify(stereo('ac3'), {'dsurmod': 2, 'dheadphonmod': 2})
        self.assertEqual(dict(found), {'dolby_surround': 'sound', 'dolby_headphone': 'sound'})
        self.assertTrue(stereo_kind.headphone_processed(found))

    def test_dts_lt_rt(self):
        self.assertEqual(stereo_kind.classify(stereo('dts'), {'amode': 4}), [('dts_ltrt', 'sound')])

    def test_tag_is_not_the_sound(self):
        found = stereo_kind.classify(stereo(), file_tags={'ISBINAURAL': 'Y'})
        self.assertEqual(found, [('binaural', 'tag')])
        self.assertEqual(stereo_kind.describe(found),
                         'Binaural (tagged by MeedyaDL); the sound itself does not say so.')
        # Binaural is not "headphone-processed": it must never earn that tag.
        self.assertFalse(stereo_kind.headphone_processed(found))

    def test_file_signs_need_one_sound_track_and_two_channels(self):
        self.assertEqual(stereo_kind.classify(stereo(), file_tags={'isBinaural': 'Y'}, sound_streams=2), [])
        self.assertEqual(stereo_kind.classify(stereo(channels=6), file_tags={'isBinaural': 'Y'}), [])
        self.assertEqual(stereo_kind.classify(stereo(), file_name='01 Song [HE Binaural].m4a'), [('binaural', 'name')])
        self.assertEqual(stereo_kind.classify(stereo(), file_name='01 Song [Downmix].m4a'), [('fold_down', 'name')])

    def test_headphone_name_alone_does_not_tag_a_copy(self):
        found = stereo_kind.classify(stereo(title='Dolby Headphone'))
        self.assertEqual(found, [('dolby_headphone', 'name')])
        self.assertFalse(stereo_kind.headphone_processed(found))

    def test_dts_headphone_mix_with_any_title(self):
        found = stereo_kind.classify(stereo('dts', channels=6), dts={'headphone': 'stream'})
        self.assertEqual(found, [('dts_headphone', 'sound')])

    def test_title_words(self):
        self.assertEqual(stereo_kind.title_with_kinds('AAC', [('dolby_surround', 'sound')]), 'AAC · Dolby Surround')
        self.assertEqual(stereo_kind.title_with_kinds('AAC with Dolby Pro Logic II', [('dolby_surround', 'name')]),
                         'AAC with Dolby Pro Logic II')
        title = stereo_kind.title_with_kinds('AAC', [('dts_headphone', 'sound')])
        self.assertEqual(stereo_kind.classify(stereo(title=title)), [('headphone_processed', 'name')])

    def test_matroska_global_tags(self):
        xml = ('<Tags><Tag><Targets/><Simple><Name>ISBINAURAL</Name><String>Y</String></Simple>'
               '<Simple><Name>TITLE</Name><String>x</String></Simple></Tag></Tags>')
        new = stereo_kind.matroska_global_tags(xml, drop=('isBinaural',), add=('isHeadphoneProcessed',))
        self.assertNotIn('ISBINAURAL', new)
        self.assertIn('TITLE', new)
        self.assertIn('ISHEADPHONEPROCESSED', new)

    # Scenario (#509 item 1): a tag spelt with the MeedyaMeta: prefix, which has_tag accepts, must be dropped too. A failure means a prefixed
    # tag the clips do not share stays in a joined file.
    def test_matroska_global_tags_drops_the_prefixed_spelling(self):
        xml = ('<Tags><Tag><Targets/><Simple><Name>MEEDYAMETA:ISBINAURAL</Name><String>Y</String></Simple>'
               '<Simple><Name>TITLE</Name><String>x</String></Simple></Tag></Tags>')
        new = stereo_kind.matroska_global_tags(xml, drop=('isBinaural',))
        self.assertNotIn('ISBINAURAL', new)
        self.assertIn('TITLE', new)


@unittest.skipUnless(FFMPEG and MKVTOOLNIX and shutil.which('mkvmerge'), 'FFmpeg and MKVToolNix are needed')
class MatroskaTargetedTagTests(unittest.TestCase):
    """Changing a sound tag never loses the tags of chapters, editions, attachments or tracks (all that
    mkvpropedit --tags global: would otherwise replace)."""

    KEPT = {('', 'GLOBAL'), ('TrackUID', 'TRACK'), ('ChapterUID', 'CHAP'), ('EditionUID', 'EDIT'),
            ('AttachmentUID', 'ATT')}

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sound-tags-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_tool(self, *command):
        return subprocess.run(list(map(str, command)), check=True, capture_output=True, text=True).stdout

    def make(self, name, *extra, value='v'):
        note = self.folder / 'note.txt'
        note.write_text('x')
        chapters = self.folder / 'chapters.txt'
        chapters.write_text('CHAPTER01=00:00:00.000\nCHAPTER01NAME=one\n')
        sound = self.folder / 'sound.mka'
        self.run_tool(FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=duration=1', '-c:a', 'aac', sound)
        path = self.folder / name
        self.run_tool('mkvmerge', '-o', path, '--chapters', chapters, '--attachment-mime-type', 'text/plain',
                      '--attach-file', note, sound)
        info = json.loads(self.run_tool('mkvmerge', '-J', path))
        found = self.folder / 'chapters.xml'
        self.run_tool('mkvextract', path, 'chapters', found)
        uids = found.read_text(encoding='utf-8-sig')
        entry = lambda target, name: (f'<Tag><Targets>{target}</Targets><Simple><Name>{name}</Name>'
                                      '<String>v</String></Simple></Tag>')
        target = lambda kind, number: f'<{kind}>{number}</{kind}>'
        tags = self.folder / 'tags.xml'
        tags.write_text('<Tags>' + entry('', 'GLOBAL')
                        + entry(target('TrackUID', info['tracks'][0]['properties']['uid']), 'TRACK')
                        + entry(target('ChapterUID', re.search(r'<ChapterUID>(\d+)', uids).group(1)), 'CHAP')
                        + entry(target('EditionUID', re.search(r'<EditionUID>(\d+)', uids).group(1)), 'EDIT')
                        + entry(target('AttachmentUID', info['attachments'][0]['properties']['uid']), 'ATT')
                        + ''.join(entry('', name).replace('>v<', f'>{value}<') for name in extra) + '</Tags>')
        self.run_tool('mkvpropedit', path, '--tags', f'all:{tags}')
        return path

    def held(self, path):
        tags = library.matroska_tags(path, shutil.which('mkvextract'))
        found = set()
        for tag in tags.findall('Tag'):
            aimed = [child.tag for child in tag.find('Targets') if child.tag.endswith('UID')]
            found |= {(aimed[0] if aimed else '', simple.findtext('Name')) for simple in tag.findall('Simple')}
        return found

    def test_adding_and_removing_a_sound_tag(self):
        path = self.make('a.mkv')
        self.assertLessEqual(self.KEPT, self.held(path))
        worker._write_matroska_sound_tags(path, (), (stereo_kind.TAG_HEADPHONE,))
        self.assertEqual(self.held(path), self.KEPT | {('', 'ISHEADPHONEPROCESSED')})
        worker._write_matroska_sound_tags(path, (stereo_kind.TAG_HEADPHONE,), ())
        self.assertEqual(self.held(path), self.KEPT)

    def test_remux_and_export_path(self):
        # tag_headphone_processed is what the remux, plain copy and audio export call on their written file.
        path = self.make('a.mkv')
        movie = {'format': {}, 'streams': [stereo()]}
        lines = []
        with patch.object(worker, 'stereo_findings', return_value=[('dts_headphone', 'sound')]):
            worker.tag_headphone_processed(movie, movie['streams'], path, lines.append)
        self.assertEqual(self.held(path), self.KEPT | {('', 'ISHEADPHONEPROCESSED')}, lines)

    def test_join_path(self):
        # The joined file holds a binaural tag only the first clip has, which the join takes out again.
        path = self.make('a.mkv', 'ISBINAURAL', value='Y')
        movies = [{'format': {'tags': {'ISBINAURAL': 'Y'}}, 'streams': [stereo()]},
                  {'format': {'tags': {}}, 'streams': [stereo()]}]
        worker.settle_joined_sound_tags(movies, path, lambda line: None)
        self.assertEqual(self.held(path), self.KEPT)


class GroupingTests(unittest.TestCase):
    def test_a_special_kind_is_its_own_source(self):
        movie = {'format': {'tags': {'isBinaural': 'Y'}}, 'streams': [stereo()]}
        self.assertEqual(worker.companion_source_group(movie['streams'][0], None, movie)[2], 0)
        self.assertIsNone(worker.companion_source_group(movie['streams'][0], None, None)[2])

    def test_an_existing_copy_of_the_same_kind_matches(self):
        source = stereo('ac3', title='Dolby Headphone')
        copy = stereo('aac', 1, title='AAC · Dolby Headphone')
        self.assertEqual(worker.companion_match_key(source), worker.companion_match_key(copy))
        self.assertNotEqual(worker.companion_match_key(source), worker.companion_match_key(stereo('aac', 1)))


class PropertiesTests(unittest.TestCase):
    def section(self, stream, tags=None, flags=None):
        ffprobe = {'format': {'filename': '/x/a.m4a', 'tags': tags or {}}, 'streams': [stream]}
        ours = {'streams': {'0': {'_stereo_flags': flags}}} if flags else None
        model = properties_model.build_model(ffprobe=ffprobe, ours=ours)
        audio = next(item for item in model['sections'] if item['kind'] == 'audio')
        facts = {f['id']: f['value'] for g in audio['groups'] for f in g['facts']}
        return facts, {b['text']: b for b in audio['badges']}

    def test_meedyadl_tag(self):
        facts, badges = self.section(stereo(), {'isBinaural': 'Y'})
        self.assertIn('Binaural (tagged by MeedyaDL)', facts['audio.headphones'])
        self.assertIn('comes from a tag', badges['Binaural']['explain'])
        self.assertNotIn('Headphones', badges)

    def test_dolby_headphone_and_headphone_tag(self):
        facts, badges = self.section(stereo('ac3'), flags={'dheadphonmod': 2})
        self.assertIn('Dolby Headphone: the sound says so', facts['audio.headphones'])
        self.assertIn('Headphones', badges)
        facts, badges = self.section(stereo(), {'isHeadphoneProcessed': 'Y'})
        self.assertIn('tagged isHeadphoneProcessed', facts['audio.headphones'])
        self.assertIn('Headphones', badges)

    def test_name_alone_gives_no_badge(self):
        facts, badges = self.section(stereo(title='binaural mix'))
        self.assertIn('the name says so', facts['audio.headphones'])
        self.assertNotIn('Binaural', badges)

    def test_ordinary_stereo(self):
        facts, _ = self.section(stereo())
        self.assertEqual(facts['audio.stereo_kind'], 'Stereo')


@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class WrittenFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix='stereokind-')
        cls.addClassCleanup(cls.folder.cleanup)
        cls.at = Path(cls.folder.name)
        cls.headphone = cls.clip('headphone.mp4', '-c:a', 'ac3', '-ac', '2', '-dsur_mode', 'off', '-dheadphone_mode', 'on')
        cls.plain = cls.clip('plain.mp4', '-c:a', 'aac', '-ac', '2')
        cls.binaural = cls.clip('binaural.mp4', '-c:a', 'aac', '-ac', '2')
        library.write_mp4_tags(cls.binaural, [(b'----', library.freeform('isBinaural', 'Y', domain))
                                              for domain in stereo_kind.TAG_DOMAINS])

    @classmethod
    def clip(cls, name, *options):
        path = cls.at / name
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2', '-f', 'lavfi',
                        '-i', 'sine=d=2:r=48000', '-c:v', 'libx264', '-g', '25', *options, '-shortest', str(path)],
                       check=True)
        return path

    def tags(self, path):
        return worker.probe(path)['format'].get('tags') or {}

    def check(self, path, headphone, binaural):
        held = self.tags(path)
        self.assertEqual(stereo_kind.has_tag(held, 'isHeadphoneProcessed'), headphone, held)
        self.assertEqual(stereo_kind.has_tag(held, 'isBinaural'), binaural, held)

    def remux(self, source, name):
        output = self.at / name
        worker.remux(source, output, lambda *_: None)
        return output

    def test_the_sound_is_read(self):
        movie = worker.probe(self.headphone)
        self.assertIn(('dolby_headphone', 'sound'), worker.stereo_findings(movie, movie['streams'][1]))

    def test_mp4_copy_and_m4a_export(self):
        self.check(self.remux(self.headphone, 'h-copy.mp4'), True, False)
        output = self.at / 'h.m4a'
        worker.export_audio(self.headphone, output, lambda *_: None)
        self.check(output, True, False)
        self.check(self.remux(self.binaural, 'b-copy.mp4'), False, True)
        output = self.at / 'b.m4a'
        worker.export_audio(self.binaural, output, lambda *_: None)
        self.check(output, False, True)
        self.check(self.remux(self.plain, 'p-copy.mp4'), False, False)

    @unittest.skipUnless(MKVTOOLNIX, 'MKVToolNix is needed')
    def test_mkv_copy(self):
        self.check(self.remux(self.headphone, 'h-copy.mkv'), True, False)
        self.check(self.remux(self.binaural, 'b-copy.mkv'), False, True)

    def settle(self, sources, suffix):
        # The joined file takes the first clip's tags; stand in for it with a copy of the first clip.
        output = self.at / f'joined-{sources[0].stem}-{len(set(sources))}{suffix}'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(sources[0]), '-c', 'copy', str(output)], check=True)
        if suffix == '.mp4':
            shutil.copy(sources[0], output)
        said = []
        worker.settle_joined_sound_tags([worker.probe(path) for path in sources], output, said.append)
        return output, said

    def test_join_drops_a_tag_not_every_part_has(self):
        output, said = self.settle([self.binaural, self.plain], '.mp4')
        self.check(output, False, False)
        self.assertIn('isBinaural', ' '.join(said))
        output, _ = self.settle([self.binaural, self.binaural], '.mp4')
        self.check(output, False, True)

    @unittest.skipUnless(MKVTOOLNIX, 'MKVToolNix is needed')
    def test_join_in_mkv(self):
        output, _ = self.settle([self.binaural, self.plain], '.mkv')
        self.check(output, False, False)
        output, _ = self.settle([self.headphone, self.headphone], '.mkv')
        self.check(output, True, False)


class BuildTests(unittest.TestCase):
    def test_the_app_bundle_holds_the_module(self):
        self.assertIn('stereo_kind.py', (ROOT / 'BuildApp.command').read_text())


if __name__ == '__main__':
    unittest.main()
