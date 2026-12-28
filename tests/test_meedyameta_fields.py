# Checks of the MeedyaMeta field table (src/engine/meedyameta_fields.py): names against core's list, values, rules and the save plan.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Pure checks of the MeedyaMeta fields; no media is read."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))

import library_metadata as library  # noqa: E402
import meedyameta_fields as fields  # noqa: E402
import stereo_kind  # noqa: E402


def core_names():
    """(domain, name) pairs core's list writes; generic mirrors are kept under the Apple domain, as MP4 holds them."""
    found = set()
    for line in (ROOT / 'tests' / 'fixtures' / 'core_tag_names.txt').read_text().splitlines():
        match = re.fullmatch(r'\S+ writes (com\.apple\.iTunes|MeedyaMeta|generic):(\S+)', line)
        if match:
            domain = fields.APPLE if match[1] == 'generic' else match[1]
            if match[2] == 'QuickTag{Category}':
                found |= {(domain, f'QuickTag{name}') for name in ('Mood', 'Energy', 'CrowdResponse', 'MixingRole')}
            else:
                found.add((domain, match[2]))
    return found


def tags(file=(), tracks=None, matroska=False):
    """A read() answer built from (domain, name, value) triples."""
    scope = {}
    for domain, name, value in file:
        spelled = name if matroska else (domain, name)
        scope.setdefault(fields._mkv_key(name).casefold(), []).append((spelled, value))
    return {'matroska': matroska, 'file': scope, 'tracks': tracks or {}}


def rows(found, kind='movie'):
    return [row for section in fields.sections(found['file'], {'type': kind}) for row in section['fields']]


def ids(found, kind='movie'):
    return {section['id'] for section in fields.sections(found['file'], {'type': kind})}


class Names(unittest.TestCase):
    def test_every_name_is_in_core_or_declared_missing(self):
        core = core_names()
        self.assertGreater(len(core), 50)
        missing = [entry for entry in fields.known_names() if entry not in core and entry[1] not in fields.NOT_IN_CORE]
        self.assertEqual(missing, [])

    def test_the_sound_marks_use_the_shared_reader_names(self):
        self.assertEqual({tag for _, tag in fields.MARKS.values()}, set(stereo_kind.SOUND_TAGS))
        self.assertLessEqual(set(stereo_kind.SOUND_TAGS), library.TRACK_METADATA_KEYS)


class Values(unittest.TestCase):
    def test_times(self):
        self.assertEqual(fields.parse_time('1:02:05.5'), 3725500)
        self.assertEqual(fields.parse_time('90'), 90000)
        self.assertEqual(fields.format_time(3725123), '01:02:05.123')
        for bad in ('1:75', 'soon', '-3'):
            self.assertRaises(ValueError, fields.parse_time, bad)

    def test_odd_values_are_shown_as_they_are(self):
        found = tags([(fields.MEEDYA, 'IsAI', 'maybe'), (fields.MEEDYA, 'AIUsed', 'Yes'),
                      (fields.MEEDYA, 'QuickTagMood', 'dark,sleepy')])
        by_id = {row['id']: row for row in rows(found, 'music')}
        self.assertEqual(by_id['IsAI']['value'], 'maybe')
        self.assertIn('maybe', [choice['id'] for choice in by_id['IsAI']['choices']])
        self.assertEqual(by_id['AIUsed']['value'], '1')
        self.assertIn('sleepy', [choice['id'] for choice in by_id['QuickTagMood']['choices']])
        # Handing the shown value back changes nothing.
        self.assertEqual(fields.check(rows(found), [], {'file': {'IsAI': 'maybe', 'AIUsed': '1'}}), ({}, {}))

    def test_sections_follow_the_file(self):
        self.assertEqual(ids(tags()), {'ai', 'playback', 'catalogue'})
        self.assertEqual(ids(tags(), 'music'), {'ai', 'playback', 'music', 'genre', 'stem'})
        held = tags([(fields.MEEDYA, 'PlayCount', '4'), (fields.MEEDYA, 'AppleMusicTrackId', '9')])
        self.assertLessEqual({'history', 'downloaded'}, ids(held))

    def test_a_lyrics_language_needs_the_lyrics(self):
        self.assertNotIn('SubtitlesSrtLanguage', [row['id'] for row in rows(tags())])
        found = tags([(fields.APPLE, 'subtitles-srt', '1\n'), (fields.MEEDYA, 'SubtitlesSrtLanguage', 'en')])
        self.assertTrue({row['id']: row for row in rows(found)}['SubtitlesSrtLanguage']['editable'])

    def test_read_only_and_unknown_fields_cannot_be_changed(self):
        found = tags([(fields.MEEDYA, 'PlayCount', '4')])
        for request in ({'PlayCount': '5'}, {'Nonsense': 'x'}):
            self.assertRaisesRegex(ValueError, 'shown in the editor', fields.check, rows(found), [], {'file': request})

    def test_rules_across_fields(self):
        for changed, words in (({'PlaybackStartMs': '5000', 'PlaybackStopMs': '4000'}, 'before the stop'),
                               ({'PlaybackStopMs': '99000'}, 'after the end'),
                               ({'StemIndex': '2'}, 'stem role'),
                               ({'StemRole': 'bass', 'StemIndex': '5', 'StemTotalCount': '4'}, 'number of stems'),
                               ({'GenreStyle': 'Deep'}, 'Enter the genre')):
            self.assertRaisesRegex(ValueError, words, fields.check_together, {}, changed, '10.0')


class Plan(unittest.TestCase):
    def test_a_change_updates_every_spelling_and_emptying_removes_them_all(self):
        found = tags([(fields.APPLE, 'IsAI', '0'), (fields.MEEDYA, 'IsAI', '0'), (fields.APPLE, 'IS_AI', '0')])
        edit = fields.plan(found, {'IsAI': '1'}, {}, 1)
        self.assertEqual({spelled for spelled, _ in edit['file_add']},
                         {(fields.MEEDYA, 'IsAI'), (fields.APPLE, 'IsAI'), (fields.APPLE, 'IS_AI')})
        self.assertIn('isai', edit['file_remove'])
        empty = fields.plan(found, {'IsAI': ''}, {}, 1)
        self.assertEqual(empty['file_add'], [])
        self.assertLessEqual({'isai', 'is_ai'}, empty['file_remove'])

    def test_times_and_genre_rewrite_their_readable_copies(self):
        edit = fields.plan(tags(), {'PlaybackStartMs': '1500', 'GenreRoot': 'House', 'GenreStyle': 'Deep'}, {}, 1)
        added = {name: value for (_, name), value in edit['file_add']}
        self.assertEqual(added['PlaybackStart'], '00:00:01.500')
        self.assertEqual(added['GenreFull'], 'House > Deep')

    def test_marks(self):
        one = fields.plan(tags(), {}, {'1': 'binaural'}, 1)
        self.assertEqual({spelled for spelled, _ in one['file_add']},
                         {(fields.APPLE, 'isBinaural'), (fields.MEEDYA, 'isBinaural')})
        self.assertEqual(one['tracks'][1]['add'], [])
        several = fields.plan(tags(), {}, {'1': 'headphone'}, 2)
        self.assertEqual(several['file_add'], [])
        self.assertNotIn('isheadphoneprocessed', several['file_remove'])
        self.assertEqual(several['tracks'][1]['add'], [('isHeadphoneProcessed', 'Y')])
        mkv = fields.plan(tags(matroska=True), {}, {'1': 'downmix'}, 2)
        self.assertEqual(mkv['tracks'][1]['add'], [('MeedyaMeta:isDownmix', 'Y')])

    def test_picker(self):
        stream = {'index': 1, 'channels': 2}
        mark = fields.track_mark(tags(), stream, 1)
        self.assertEqual((mark['value'], [choice['id'] for choice in mark['choices']]),
                         ('none', ['none', 'binaural', 'headphone', 'downmix']))
        stated = fields.track_mark(tags(), stream, 1, [('dolby_headphone', 'sound')])
        self.assertEqual([choice['id'] for choice in stated['choices']], ['none', 'headphone'])
        self.assertIsNone(fields.track_mark(tags(), dict(stream, channels=6), 1))
        held = tags([(fields.MEEDYA, 'isBinaural', 'Y')])
        self.assertEqual(fields.track_mark(held, stream, 1)['value'], 'binaural')
        self.assertEqual(fields.track_mark(held, stream, 2)['value'], 'none')
        self.assertFalse(fields.track_mark(held, dict(stream, channels=6), 1)['editable'])
        odd = tags([(fields.MEEDYA, 'isBinaural', 'perhaps')])
        self.assertEqual(fields.track_mark(odd, stream, 1)['value'], 'existing')
        track = [{'id': '1', 'editable': True, 'mark': stated}]
        self.assertRaisesRegex(ValueError, 'that mark', fields.check, [], track, {'tracks': {'1': 'binaural'}})

    def test_the_shared_reader_sees_a_track_mark(self):
        for key in ('isBinaural', 'MeedyaMeta:isBinaural', 'MEEDYAMETA:ISBINAURAL'):
            self.assertEqual(stereo_kind.classify({'channels': 2, 'tags': {key: 'Y'}}), [('binaural', 'tag')])


if __name__ == '__main__':
    unittest.main()
