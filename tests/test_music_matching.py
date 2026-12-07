# Checks the music matching rules in src/catalog_lookup.py: the tolerance boundaries, close recordings, editions, chapters.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network, no files. Candidates are built from the hand-written answers in tests/catalog_responses through the same
parsers the worker will use, so the shapes cannot drift apart."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import catalog_lookup as rules
import music_catalog as mb

RESPONSES = ROOT / 'tests' / 'catalog_responses'


# One hand-written answer from disk.
def sample(name):
    return json.loads((RESPONSES / ('musicbrainz_' + name + '.json')).read_text(encoding='utf-8'))


# A track candidate with the fields the rules read.
def track(identifier='r1', title='Comfortably Numb', artist='Pink Floyd', length_ms=382000, releases=()):
    return {'provider': 'musicbrainz', 'id': identifier, 'names': [title], 'artists': [artist], 'year': '1979',
            'length_ms': length_ms, 'releases': list(releases)}


# A release whose tracks (title, length in milliseconds) are listed on one disc.
def release(identifier, title, lengths, group='g1', **more):
    tracks = [{'position': i + 1, 'title': 'T%d' % i, 'length_ms': ms, 'recording_id': 'rec%d' % i}
              for i, ms in enumerate(lengths)]
    made = {'id': identifier, 'title': title, 'artist_credit': 'Pink Floyd', 'artists': [{'id': 'a', 'name': 'Pink Floyd'}],
            'date': '2011-03-07', 'country': 'XE', 'barcode': '', 'labels': [], 'group': {'id': group},
            'media': [{'position': 1, 'format': 'CD', 'track_count': len(tracks), 'tracks': tracks}],
            'track_total': len(tracks)}
    made.update(more)
    return made


class TrackTests(unittest.TestCase):
    wanted = {'title': 'Comfortably Numb', 'artist': 'Pink Floyd', 'album': '', 'seconds': 382.0}

    def level(self, wanted=None, candidate=None):
        return rules.rank_candidates('track', wanted or self.wanted, [candidate or track()])[0][1]

    def test_equal_title_artist_and_length_is_sure(self):
        self.assertEqual(self.level(), rules.SURE)
        # Case, accents and punctuation do not matter (the identity comparison).
        self.assertEqual(self.level(dict(self.wanted, title='COMFORTABLY NUMB!', artist='pink floyd')), rules.SURE)

    def test_artist_may_be_the_whole_credit_or_its_first_artist(self):
        both = track(artist='Roger Waters feat. Van Morrison')
        both['artists'] = ['Roger Waters feat. Van Morrison', 'Roger Waters']
        for name in ('Roger Waters', 'Roger Waters feat. Van Morrison'):
            self.assertEqual(self.level(dict(self.wanted, artist=name), both), rules.SURE)
        self.assertEqual(self.level(dict(self.wanted, artist='Van Morrison'), both), rules.NO)

    def test_no_artist_means_no_match(self):
        self.assertEqual(self.level(dict(self.wanted, artist='')), rules.NO)
        self.assertEqual(self.level(dict(self.wanted, artist=None)), rules.NO)

    def test_different_artist_is_no(self):
        self.assertEqual(self.level(dict(self.wanted, artist='Pink Floyd Tribute')), rules.NO)

    def test_track_length_boundary_is_the_larger_of_five_seconds_and_three_percent(self):
        # 382 s file: 3 % is 11.46 s, so the boundary is 11.46 s.
        for offset, expected in ((11.4, rules.SURE), (-11.4, rules.SURE), (11.5, rules.NO), (-11.5, rules.NO)):
            self.assertEqual(self.level(candidate=track(length_ms=int((382 + offset) * 1000))), expected, offset)
        # A 100 s file: 3 % is 3 s, so the five-second floor is the boundary, and it passes exactly.
        short = dict(self.wanted, seconds=100.0)
        self.assertEqual(self.level(short, track(length_ms=105000)), rules.SURE)
        self.assertEqual(self.level(short, track(length_ms=105100)), rules.NO)
        self.assertEqual(self.level(short, track(length_ms=95000)), rules.SURE)

    def test_the_tolerances_are_the_constants_beside_the_scores(self):
        with patch.object(rules, 'TRACK_LENGTH_TOLERANCE_SECONDS', 20):
            self.assertEqual(self.level(dict(self.wanted, seconds=100.0), track(length_ms=119000)), rules.SURE)
        self.assertTrue(rules.length_within(100, 105, 5, 3))
        self.assertFalse(rules.length_within(100, 105.01, 5, 3))
        self.assertFalse(rules.length_within(None, 105, 5, 3))
        self.assertFalse(rules.length_within(100, None, 5, 3))

    def test_a_missing_length_on_either_side_is_only_possible(self):
        self.assertEqual(self.level(candidate=track(length_ms=None)), rules.POSSIBLE)
        self.assertEqual(self.level(dict(self.wanted, seconds=None)), rules.POSSIBLE)

    def test_loose_title_is_only_possible(self):
        self.assertEqual(self.level(dict(self.wanted, title='Comfortably Numb (Live)')), rules.POSSIBLE)
        self.assertEqual(self.level(dict(self.wanted, title='Money')), rules.NO)

    def test_two_different_recordings_within_the_margin_ask(self):
        remaster = track('r2', length_ms=383000)
        self.assertEqual(rules.decide('track', self.wanted, [track(), remaster])[0], 'ask')
        self.assertEqual(rules.decide('track', self.wanted, [track(), track()])[0], 'sure')   # the same recording twice

    def test_the_album_tag_settles_two_recordings(self):
        wanted = dict(self.wanted, album='The Wall')
        on_wall = track('r1', releases=[{'title': 'The Wall'}])
        other = track('r2', releases=[{'title': 'Greatest Hits'}])
        status, chosen, _ = rules.decide('track', wanted, [on_wall, other])
        self.assertEqual((status, chosen['id']), ('sure', 'r1'))
        # Without the album tag the two are equal and the person is asked.
        self.assertEqual(rules.decide('track', self.wanted, [on_wall, other])[0], 'ask')

    def test_the_lead_needed_is_exactly_margin(self):
        wanted = dict(self.wanted, album='The Wall')
        on_wall = track('r1', releases=[{'title': 'The Wall'}])
        other = track('r2', releases=[])
        # Listing the album match first: its lead is SCORE_ALBUM_EQUAL plus SCORE_FIRST_RESULT.
        self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'sure')
        with patch.object(rules, 'SCORE_ALBUM_EQUAL', rules.MARGIN - rules.SCORE_FIRST_RESULT):
            self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'sure')
        with patch.object(rules, 'SCORE_ALBUM_EQUAL', rules.MARGIN - rules.SCORE_FIRST_RESULT - 1):
            self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'ask')
        # Listed second, the same album match leads by only 25 - 15 = 10, which is below the margin.
        self.assertEqual(rules.decide('track', wanted, [other, on_wall])[0], 'ask')

    def test_candidate_from_a_search_answer(self):
        found = [rules.track_candidate(r) for r in mb.parse_recordings(sample('recording_search_solr9'))]
        self.assertEqual(found[0]['artists'], ['Pink Floyd', 'Pink Floyd'])
        self.assertEqual(found[0]['year'], '1979')
        status, chosen, _ = rules.decide('track', self.wanted, found)
        self.assertEqual((status, chosen['id']), ('sure', found[0]['id']))


class EditionTests(unittest.TestCase):
    def test_same_album_with_three_editions_gives_album_facts_only(self):
        releases = [{'id': 'e%d' % i, 'title': 'The Wall', 'track_count': 13, 'barcode': ''} for i in range(3)]
        candidate = track(releases=releases)
        edition, note = rules.select_edition('track', {'album': 'The Wall'}, candidate)
        self.assertIsNone(edition)
        self.assertEqual(note, 'edition not certain: 3 releases of this album fit')

    def test_one_release_that_fits_gives_the_edition(self):
        candidate = track(releases=[{'id': 'e1', 'title': 'The Wall'}, {'id': 'e2', 'title': 'Greatest Hits'}])
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall'}, candidate)[0]['id'], 'e1')
        # With no album named, two releases are not certain; a single release is.
        self.assertIsNone(rules.select_edition('track', {}, candidate)[0])
        self.assertEqual(rules.select_edition('track', {}, track(releases=[{'id': 'only'}]))[0]['id'], 'only')

    def test_no_release_of_that_album(self):
        edition, note = rules.select_edition('track', {'album': 'Other'}, track(releases=[{'id': 'e1', 'title': 'The Wall'}]))
        self.assertIsNone(edition)
        self.assertEqual(note, 'edition not certain: no release of this album fits')

    def test_a_barcode_or_catalogue_number_picks_between_editions(self):
        releases = [{'id': 'e1', 'title': 'The Wall', 'barcode': '111', 'labels': [{'catalog_number': 'PFRD 25'}]},
                    {'id': 'e2', 'title': 'The Wall', 'barcode': '222', 'labels': [{'catalog_number': 'CDP 7'}]}]
        candidate = track(releases=releases)
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'barcode': '222'}, candidate)[0]['id'], 'e2')
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'catalog_number': 'pfrd25'}, candidate)[0]['id'], 'e1')
        # A barcode that matches nothing leaves the doubt in place.
        self.assertIsNone(rules.select_edition('track', {'album': 'The Wall', 'barcode': '999'}, candidate)[0])

    def test_the_track_total_narrows_editions(self):
        releases = [{'id': 'e1', 'title': 'The Wall', 'track_count': 13}, {'id': 'e2', 'title': 'The Wall', 'track_count': 26}]
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'track_total': 26}, track(releases=releases))[0]['id'], 'e2')


class AlbumTests(unittest.TestCase):
    lengths = [30000, 382000, 410000]

    def wanted(self, **more):
        base = {'title': 'Live Set', 'artist': 'Pink Floyd', 'seconds': 822.0, 'chapters': [30.0, 382.0, 410.0]}
        base.update(more)
        return base

    def candidate(self, *editions):
        return rules.album_candidates(list(editions))[0]

    def level(self, wanted, candidate):
        return rules.rank_candidates('album', wanted, [candidate])[0][1]

    def test_matching_chapters_and_length_are_sure(self):
        self.assertEqual(self.level(self.wanted(), self.candidate(release('a', 'Live Set', self.lengths))), rules.SURE)

    def test_a_chapter_count_that_differs_is_only_possible(self):
        wanted = self.wanted(chapters=[30.0, 382.0])
        self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    def test_without_chapters_a_matching_length_is_not_enough(self):
        wanted = self.wanted(chapters=[])
        self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    def test_total_length_boundary_is_the_larger_of_ten_seconds_and_one_percent(self):
        # 822 s file: 1 % is 8.22 s, so the ten-second floor applies and the boundary passes exactly.
        for extra, expected in ((10000, rules.SURE), (10100, rules.POSSIBLE), (-10000, rules.SURE), (-10100, rules.POSSIBLE)):
            lengths = [30000, 382000, 410000 + extra]
            wanted = self.wanted(chapters=[30.0, 382.0, 410.0 + extra / 1000 if abs(extra) <= 10000 else 410.0])
            if abs(extra) > 10000:
                wanted = self.wanted(chapters=[30.0, 382.0, 410.0])
            # Each chapter must also be within tolerance of its track, so the last chapter follows the track.
            wanted['chapters'][-1] = lengths[-1] / 1000
            wanted['seconds'] = 822.0
            self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', lengths))), expected, extra)

    def test_chapter_length_boundary_is_the_larger_of_two_seconds_and_two_percent(self):
        # The file's chapter 2 is about 390 s: 2 % of it is about 7.8 s. Move seconds from chapter 3 to chapter 2 so the total stays exact.
        for shift, expected in ((7.7, rules.SURE), (7.9, rules.POSSIBLE)):
            wanted = self.wanted(chapters=[30.0, 382.0 + shift, 410.0 - shift])
            self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), expected, shift)
        # Chapter 1 is 30 s: 2 % is 0.6 s, so the two-second floor is the boundary and it passes exactly.
        self.assertEqual(self.level(self.wanted(chapters=[32.0, 380.0, 410.0]), self.candidate(release('a', 'Live Set', self.lengths))), rules.SURE)
        self.assertEqual(self.level(self.wanted(chapters=[32.1, 379.9, 410.0]), self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    def test_one_medium_of_several_may_be_the_file(self):
        two = release('a', 'Live Set', self.lengths)
        two['media'].append({'position': 2, 'format': 'CD', 'track_count': 2, 'tracks': [
            {'position': 1, 'title': 'X', 'length_ms': 200000, 'recording_id': 'x'},
            {'position': 2, 'title': 'Y', 'length_ms': 300000, 'recording_id': 'y'}]})
        wanted = self.wanted(seconds=500.0, chapters=[200.0, 300.0])
        self.assertEqual(self.level(wanted, self.candidate(two)), rules.SURE)
        # The whole release (five tracks) also fits a five-chapter, whole-length file.
        whole = self.wanted(seconds=1322.0, chapters=[30.0, 382.0, 410.0, 200.0, 300.0])
        self.assertEqual(self.level(whole, self.candidate(two)), rules.SURE)

    def test_releases_without_a_track_list_cannot_be_sure(self):
        thin = release('a', 'Live Set', [])
        thin['media'] = [{'position': 1, 'format': 'CD', 'track_count': 3, 'tracks': []}]
        self.assertEqual(self.level(self.wanted(), self.candidate(thin)), rules.POSSIBLE)

    def test_other_artist_or_title_is_no(self):
        candidate = self.candidate(release('a', 'Live Set', self.lengths))
        self.assertEqual(self.level(self.wanted(artist='Someone Else'), candidate), rules.NO)
        self.assertEqual(self.level(self.wanted(artist=''), candidate), rules.NO)
        self.assertEqual(self.level(self.wanted(title='Different'), candidate), rules.NO)

    def test_editions_of_one_group_are_one_entry_and_give_album_level_facts_only(self):
        editions = [release('a%d' % i, 'Live Set', self.lengths, barcode='') for i in range(3)]
        found = rules.album_candidates(editions)
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0]['editions']), 3)
        self.assertEqual(rules.decide('album', self.wanted(), found)[0], 'sure')
        edition, note = rules.select_edition('album', self.wanted(), found[0])
        self.assertIsNone(edition)
        self.assertEqual(note, 'edition not certain: 3 releases of this album fit')

    def test_one_fitting_edition_among_several_is_chosen(self):
        fits = release('a1', 'Live Set', self.lengths)
        other = release('a2', 'Live Set', [30000, 382000, 410000, 99000])
        candidate = self.candidate(fits, other)
        self.assertEqual(rules.select_edition('album', self.wanted(), candidate)[0]['id'], 'a1')

    def test_different_groups_are_different_entries_and_close_ones_ask(self):
        one = release('a1', 'Live Set', self.lengths, group='g1')
        two = release('a2', 'Live Set', self.lengths, group='g2')
        found = rules.album_candidates([one, two])
        self.assertEqual(len(found), 2)
        self.assertEqual(rules.decide('album', self.wanted(), found)[0], 'ask')

    def test_the_recorded_release_lookup_matches_a_three_chapter_file(self):
        found = rules.album_candidates([mb.parse_release(sample('release_lookup'))])
        status, chosen, _ = rules.decide('album', self.wanted(), found)
        self.assertEqual(status, 'sure')
        self.assertEqual(chosen['year'], '2011')
        edition, _ = rules.select_edition('album', self.wanted(), chosen)
        self.assertEqual(edition['barcode'], '5099902988320')


class LabelAndKindTests(unittest.TestCase):
    def test_label_lines(self):
        candidate = rules.album_candidates([release('a', 'Live Set', [1000], date='2011-03-07', country='XE')])[0]
        self.assertEqual(rules.label('album', candidate), 'Live Set · Pink Floyd · Live Set (2011, XE, CD) · MusicBrainz')
        song = track(releases=[{'title': 'The Wall', 'date': '1979-11-30', 'country': 'GB'}])
        self.assertEqual(rules.label('track', song), 'Comfortably Numb · Pink Floyd · The Wall (1979, GB) · MusicBrainz')
        self.assertEqual(rules.label('track', track()), 'Comfortably Numb · Pink Floyd · (1979) · MusicBrainz')

    def test_the_provider_is_known_and_last(self):
        self.assertEqual(rules.PROVIDERS[-1], 'musicbrainz')
        self.assertEqual(rules.PROVIDER_LABELS['musicbrainz'], 'MusicBrainz')
        self.assertEqual(rules.Provider('musicbrainz', None, None).name, 'MusicBrainz')

    def test_film_and_episode_rules_are_untouched(self):
        film = {'provider': 'tmdb', 'id': '1', 'names': ['Heat'], 'year': '1995'}
        self.assertEqual(rules.rank_candidates('movie', {'title': 'Heat', 'year': '1995'}, [film])[0][1], rules.SURE)

    def test_resolve_applies_a_sure_song_and_never_applies_an_unsure_one(self):
        applied, notes = [], []
        provider = rules.Provider('musicbrainz', lambda name: [track()], lambda record, c: applied.append(c['id']))
        wanted = {'title': 'Comfortably Numb', 'artist': 'Pink Floyd', 'seconds': 382.0}
        outcome = rules.resolve('track', wanted, [provider], 'hold', None, notes.append, {})
        self.assertEqual(applied, ['r1'])
        self.assertEqual(outcome.applied[0][0], 'musicbrainz')
        applied.clear()
        unsure = dict(wanted, seconds=500.0)
        outcome = rules.resolve('track', unsure, [provider], 'hold', None, notes.append, {})
        self.assertEqual(applied, [])
        self.assertTrue(outcome.skipped or outcome.held or not outcome.applied)


if __name__ == '__main__':
    unittest.main()
