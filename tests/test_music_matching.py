# Checks the music matching rules in src/catalog_lookup.py: the tolerance boundaries, close recordings, editions, chapters.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No network, no files. Candidates are built from the hand-written answers in tests/catalog_responses through the same
parsers the worker will use, so the shapes cannot drift apart."""
# json reads the hand-written MusicBrainz answers stored in tests/catalog_responses.
import json
# sys.path is edited below so the project's own modules can be imported.
import sys
# unittest is the test framework.
import unittest
# Path locates the repository root and the recorded answers.
from pathlib import Path
# patch temporarily changes a rule constant to prove the code reads the constant, not a copy.
from unittest.mock import patch

# The repository root: this file is tests/<name>.py, so parents[1] is the folder above tests.
ROOT = Path(__file__).resolve().parents[1]
# Put src on the import path so the real modules under test are found.
sys.path.insert(0, str(ROOT / 'src'))
# catalog_lookup holds the matching rules under test (rank, decide, select_edition, resolve).
import catalog_lookup as rules
# music_catalog holds the MusicBrainz parsers used to build candidates from recorded answers.
import music_catalog as mb

# The folder of recorded answers: using the real parsers on them keeps test data and worker code in step.
RESPONSES = ROOT / 'tests' / 'catalog_responses'


# One hand-written answer from disk.
# Takes a short name such as 'release_lookup' and reads tests/catalog_responses/musicbrainz_<name>.json as JSON.
# One hand-written answer from disk.
def sample(name):
    # Build the file name, read it as UTF-8 and parse the JSON.
    return json.loads((RESPONSES / ('musicbrainz_' + name + '.json')).read_text(encoding='utf-8'))


# A track candidate with the fields the rules read.
# Defaults describe Comfortably Numb by Pink Floyd, 382 seconds long, so tests change only what they are about.
# A track candidate with the fields the rules read.
def track(identifier='r1', title='Comfortably Numb', artist='Pink Floyd', length_ms=382000, releases=()):
    # The shape the worker produces: provider, id, title names, artists and year.
    return {'provider': 'musicbrainz', 'id': identifier, 'names': [title], 'artists': [artist], 'year': '1979',
            # Length in milliseconds and the list of releases (editions) the song appears on.
            'length_ms': length_ms, 'releases': list(releases)}


# A release whose tracks (title, length in milliseconds) are listed on one disc.
# The extra keyword arguments replace fields such as date, country or barcode.
# A release whose tracks (title, length in milliseconds) are listed on one disc.
def release(identifier, title, lengths, group='g1', **more):
    # One track entry per length, numbered from 1, with a made-up recording ID.
    tracks = [{'position': i + 1, 'title': 'T%d' % i, 'length_ms': ms, 'recording_id': 'rec%d' % i}
              for i, ms in enumerate(lengths)]
    # The release itself: title, credited artist, date, country and so on, all as MusicBrainz would give them.
    made = {'id': identifier, 'title': title, 'artist_credit': 'Pink Floyd', 'artists': [{'id': 'a', 'name': 'Pink Floyd'}],
            'date': '2011-03-07', 'country': 'XE', 'barcode': '', 'labels': [], 'group': {'id': group},
            'media': [{'position': 1, 'format': 'CD', 'track_count': len(tracks), 'tracks': tracks}],
            'track_total': len(tracks)}
    # Apply the caller's overrides last.
    made.update(more)
    # Hand back the finished release.
    return made


# Protects the song matching rules: what counts as the same song (title, artist, length), how close lengths must be, and when the app asks the person instead of guessing.
# A failure would let a wrong song's tags be applied, or stop correct ones being applied.
class TrackTests(unittest.TestCase):
    # The details of the file being looked up: title, artist, no album, 382 seconds long.
    wanted = {'title': 'Comfortably Numb', 'artist': 'Pink Floyd', 'album': '', 'seconds': 382.0}

    # Rank one candidate against what is wanted and return just its level (SURE, POSSIBLE or NO).
    def level(self, wanted=None, candidate=None):
        # rank_candidates returns (candidate, level) pairs best first; take the first pair's level.
        return rules.rank_candidates('track', wanted or self.wanted, [candidate or track()])[0][1]

    # Scenario: the file and candidate are equal. Expect SURE, and still SURE after harmless changes of case and punctuation. A failure means exact matches are no longer trusted, or small spelling differences stop matches.
    def test_equal_title_artist_and_length_is_sure(self):
        # Unchanged inputs: SURE.
        self.assertEqual(self.level(), rules.SURE)
        # Case, accents and punctuation do not matter (the identity comparison).
        # Upper case, an exclamation mark and a lower-case artist still count as the same.
        self.assertEqual(self.level(dict(self.wanted, title='COMFORTABLY NUMB!', artist='pink floyd')), rules.SURE)

    # Scenario: the credited artist is a combined credit. Either the whole credit or its first artist must match. A failure means collaborations stop matching or the wrong person matches.
    def test_artist_may_be_the_whole_credit_or_its_first_artist(self):
        # A song credited to 'Roger Waters feat. Van Morrison'.
        both = track(artist='Roger Waters feat. Van Morrison')
        # Its artist list holds the whole credit and the first artist.
        both['artists'] = ['Roger Waters feat. Van Morrison', 'Roger Waters']
        # Try the whole credit and the first artist.
        for name in ('Roger Waters', 'Roger Waters feat. Van Morrison'):
            # Each must be SURE.
            self.assertEqual(self.level(dict(self.wanted, artist=name), both), rules.SURE)
        # The featured guest alone must not match: NO.
        self.assertEqual(self.level(dict(self.wanted, artist='Van Morrison'), both), rules.NO)

    # Scenario: the file has no artist (empty or None). Expect NO. A failure means a song with no artist would be matched on title alone.
    def test_no_artist_means_no_match(self):
        # An empty artist gives NO.
        self.assertEqual(self.level(dict(self.wanted, artist='')), rules.NO)
        # A missing artist (None) gives NO.
        self.assertEqual(self.level(dict(self.wanted, artist=None)), rules.NO)

    # Scenario: a different artist whose name merely contains the real one. Expect NO. A failure means look-alike artists would be accepted.
    def test_different_artist_is_no(self):
        # 'Pink Floyd Tribute' is not Pink Floyd.
        self.assertEqual(self.level(dict(self.wanted, artist='Pink Floyd Tribute')), rules.NO)

    # Scenario: lengths just inside and just outside the allowed gap (the larger of 5 seconds or 3 percent). A failure means the boundary moved.
    def test_track_length_boundary_is_the_larger_of_five_seconds_and_three_percent(self):
        # 382 s file: 3 % is 11.46 s, so the boundary is 11.46 s.
        # Offsets just under and just over the 11.46 second limit, both directions, with the level each must give.
        for offset, expected in ((11.4, rules.SURE), (-11.4, rules.SURE), (11.5, rules.NO), (-11.5, rules.NO)):
            # Build a candidate whose length differs by the offset and compare; the offset is the failure message.
            self.assertEqual(self.level(candidate=track(length_ms=int((382 + offset) * 1000))), expected, offset)
        # Second half: a short file.
        # A 100 s file: 3 % is 3 s, so the five-second floor is the boundary, and it passes exactly.
        # A 100 second file wanted.
        short = dict(self.wanted, seconds=100.0)
        # Exactly 5 seconds longer: allowed, SURE.
        self.assertEqual(self.level(short, track(length_ms=105000)), rules.SURE)
        # 5.1 seconds longer: NO.
        self.assertEqual(self.level(short, track(length_ms=105100)), rules.NO)
        # 5 seconds shorter: allowed, SURE.
        self.assertEqual(self.level(short, track(length_ms=95000)), rules.SURE)

    # Scenario: change the tolerance constant and see the rule follow it. A failure means the rule has its own hidden copy of the number.
    def test_the_tolerances_are_the_constants_beside_the_scores(self):
        # Temporarily set the allowed gap to 20 seconds.
        with patch.object(rules, 'TRACK_LENGTH_TOLERANCE_SECONDS', 20):
            # 19 seconds apart is now SURE.
            self.assertEqual(self.level(dict(self.wanted, seconds=100.0), track(length_ms=119000)), rules.SURE)
        # length_within(100, 105, 5, 3): a 5 second gap with a 5 second floor is inside.
        self.assertTrue(rules.length_within(100, 105, 5, 3))
        # A hundredth of a second more is outside.
        self.assertFalse(rules.length_within(100, 105.01, 5, 3))
        # A missing length on the first side is never within.
        self.assertFalse(rules.length_within(None, 105, 5, 3))
        # A missing length on the second side is never within.
        self.assertFalse(rules.length_within(100, None, 5, 3))

    # Scenario: no length known on the candidate, then on the file. Expect POSSIBLE (maybe) rather than SURE or NO. A failure means missing data is treated as proof either way.
    def test_a_missing_length_on_either_side_is_only_possible(self):
        # Candidate without a length gives POSSIBLE.
        self.assertEqual(self.level(candidate=track(length_ms=None)), rules.POSSIBLE)
        # File without a length gives POSSIBLE.
        self.assertEqual(self.level(dict(self.wanted, seconds=None)), rules.POSSIBLE)

    # Scenario: the title differs only by a bracketed '(Live)', then a totally different title. Expect POSSIBLE then NO.
    def test_loose_title_is_only_possible(self):
        # '(Live)' added: a looser match, so only POSSIBLE.
        self.assertEqual(self.level(dict(self.wanted, title='Comfortably Numb (Live)')), rules.POSSIBLE)
        # A different song: NO.
        self.assertEqual(self.level(dict(self.wanted, title='Money')), rules.NO)

    # Scenario: two recordings with almost the same length. The program must ask the person; two copies of the same recording are not a reason to ask. A failure means a coin toss decides, or the person is asked needlessly.
    def test_two_different_recordings_within_the_margin_ask(self):
        # A second recording 1 second longer (for example a remaster).
        remaster = track('r2', length_ms=383000)
        # Two different close recordings: the decision is 'ask'.
        self.assertEqual(rules.decide('track', self.wanted, [track(), remaster])[0], 'ask')
        # The same recording listed twice: the decision is 'sure'.
        self.assertEqual(rules.decide('track', self.wanted, [track(), track()])[0], 'sure')   # the same recording twice

    # Scenario: an album tag in the file separates two otherwise equal recordings. A failure means album information is ignored.
    def test_the_album_tag_settles_two_recordings(self):
        # The file now names the album 'The Wall'.
        wanted = dict(self.wanted, album='The Wall')
        # A recording that appears on The Wall.
        on_wall = track('r1', releases=[{'title': 'The Wall'}])
        # A recording that appears only on Greatest Hits.
        other = track('r2', releases=[{'title': 'Greatest Hits'}])
        # Decide between them: a status, the chosen candidate and a third value this test does not need.
        status, chosen, _ = rules.decide('track', wanted, [on_wall, other])
        # The result is sure and picks the recording on The Wall.
        self.assertEqual((status, chosen['id']), ('sure', 'r1'))
        # Without the album tag the two are equal and the person is asked.
        # Without the album tag the two are equal and the person is asked.
        # Same candidates, no album: 'ask'.
        self.assertEqual(rules.decide('track', self.wanted, [on_wall, other])[0], 'ask')

    # Scenario: tune the album bonus down by exactly one point and watch the decision flip. A failure means the margin is not enforced as stated.
    def test_the_lead_needed_is_exactly_margin(self):
        # The file names the album.
        wanted = dict(self.wanted, album='The Wall')
        # A recording on The Wall.
        on_wall = track('r1', releases=[{'title': 'The Wall'}])
        # A recording on no release.
        other = track('r2', releases=[])
        # Listing the album match first: its lead is SCORE_ALBUM_EQUAL plus SCORE_FIRST_RESULT.
        # With the real scores the album match leads by enough: sure.
        self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'sure')
        # Set the album bonus to the smallest value that still leads by exactly the margin.
        with patch.object(rules, 'SCORE_ALBUM_EQUAL', rules.MARGIN - rules.SCORE_FIRST_RESULT):
            # Exactly the margin is enough: sure.
            self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'sure')
        # One point lower.
        with patch.object(rules, 'SCORE_ALBUM_EQUAL', rules.MARGIN - rules.SCORE_FIRST_RESULT - 1):
            # One point short of the margin: ask.
            self.assertEqual(rules.decide('track', wanted, [on_wall, other])[0], 'ask')
        # Listed second, the same album match leads by only 25 - 15 = 10, which is below the margin.
        # Listed second, the album match loses the first-result bonus, so it is not enough: ask.
        self.assertEqual(rules.decide('track', wanted, [other, on_wall])[0], 'ask')

    # Scenario: build candidates from a recorded MusicBrainz recording search. A failure means the parser and the rules disagree about field names.
    def test_candidate_from_a_search_answer(self):
        # Parse the recorded search answer and turn each recording into a candidate.
        found = [rules.track_candidate(r) for r in mb.parse_recordings(sample('recording_search_solr9'))]
        # The artist list has two entries, as the recorded answer credits the song.
        self.assertEqual(found[0]['artists'], ['Pink Floyd', 'Pink Floyd'])
        # The year is 1979.
        self.assertEqual(found[0]['year'], '1979')
        # Decide with the real candidates.
        status, chosen, _ = rules.decide('track', self.wanted, found)
        # The first result is chosen with 'sure'.
        self.assertEqual((status, chosen['id']), ('sure', found[0]['id']))


# Protects choosing which edition (release) of an album a song belongs to. An edition is only chosen when it is certain; otherwise only album-level facts are used.
# A failure would write an edition's barcode or label that may be wrong.
class EditionTests(unittest.TestCase):
    # Scenario: three editions with the same title and track count. Expect no edition and a note saying three fit.
    def test_same_album_with_three_editions_gives_album_facts_only(self):
        # Three editions that are identical except for the ID.
        releases = [{'id': 'e%d' % i, 'title': 'The Wall', 'track_count': 13, 'barcode': ''} for i in range(3)]
        # A song on those editions.
        candidate = track(releases=releases)
        # Ask for the edition for the album 'The Wall'.
        edition, note = rules.select_edition('track', {'album': 'The Wall'}, candidate)
        # No edition is chosen.
        self.assertIsNone(edition)
        # The note says three releases fit.
        self.assertEqual(note, 'edition not certain: 3 releases of this album fit')

    # Scenario: only one release has the named album. Expect it; with no album named, expect none unless there is only one release.
    def test_one_release_that_fits_gives_the_edition(self):
        # Two releases: The Wall and another album.
        candidate = track(releases=[{'id': 'e1', 'title': 'The Wall'}, {'id': 'e2', 'title': 'Greatest Hits'}])
        # Album 'The Wall' picks e1.
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall'}, candidate)[0]['id'], 'e1')
        # With no album named, two releases are not certain; a single release is.
        # With no album named, two releases are not certain; a single release is.
        # No album, two releases: no edition.
        self.assertIsNone(rules.select_edition('track', {}, candidate)[0])
        # No album, one release: that one.
        self.assertEqual(rules.select_edition('track', {}, track(releases=[{'id': 'only'}]))[0]['id'], 'only')

    # Scenario: the named album is on none of the releases. Expect no edition and a note saying so.
    def test_no_release_of_that_album(self):
        # Ask for album 'Other' among releases that have only The Wall.
        edition, note = rules.select_edition('track', {'album': 'Other'}, track(releases=[{'id': 'e1', 'title': 'The Wall'}]))
        # No edition.
        self.assertIsNone(edition)
        # The note says no release fits.
        self.assertEqual(note, 'edition not certain: no release of this album fits')

    # Scenario: barcode and catalogue number tell editions apart. A failure means certain information is ignored or the number matching is too strict.
    def test_a_barcode_or_catalogue_number_picks_between_editions(self):
        # Two editions of The Wall with different barcodes and catalogue numbers.
        releases = [{'id': 'e1', 'title': 'The Wall', 'barcode': '111', 'labels': [{'catalog_number': 'PFRD 25'}]},
                    {'id': 'e2', 'title': 'The Wall', 'barcode': '222', 'labels': [{'catalog_number': 'CDP 7'}]}]
        # A song on both.
        candidate = track(releases=releases)
        # Barcode 222 picks e2.
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'barcode': '222'}, candidate)[0]['id'], 'e2')
        # Catalogue number 'pfrd25' matches 'PFRD 25' (case and spaces ignored).
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'catalog_number': 'pfrd25'}, candidate)[0]['id'], 'e1')
        # A barcode that matches nothing leaves the doubt in place.
        # A barcode that matches nothing leaves the doubt in place.
        # Barcode 999 matches none: no edition.
        self.assertIsNone(rules.select_edition('track', {'album': 'The Wall', 'barcode': '999'}, candidate)[0])

    # Scenario: the file's track total picks between editions with 13 and 26 tracks.
    def test_the_track_total_narrows_editions(self):
        # Two editions of one album with different track counts.
        releases = [{'id': 'e1', 'title': 'The Wall', 'track_count': 13}, {'id': 'e2', 'title': 'The Wall', 'track_count': 26}]
        # A track total of 26 picks e2.
        self.assertEqual(rules.select_edition('track', {'album': 'The Wall', 'track_total': 26}, track(releases=releases))[0]['id'], 'e2')


# Protects album matching: how the chapters and total length of one file are compared with a release's track list, how editions are grouped, and when the program is sure.
# A failure means a chaptered album file is mismatched or wrongly accepted.
class AlbumTests(unittest.TestCase):
    # Track lengths in milliseconds for a three-track release: 30 s, 382 s and 410 s.
    lengths = [30000, 382000, 410000]

    # The file's details: a three-chapter file 822 seconds long, changeable per test.
    def wanted(self, **more):
        # A file called 'Live Set' with chapters starting at 30, 382 and 410 seconds long.
        base = {'title': 'Live Set', 'artist': 'Pink Floyd', 'seconds': 822.0, 'chapters': [30.0, 382.0, 410.0]}
        # Apply the test's changes.
        base.update(more)
        # Return the details.
        return base

    # Turn some editions into candidates and return the first one.
    def candidate(self, *editions):
        # album_candidates groups editions by album group; the first is used.
        return rules.album_candidates(list(editions))[0]

    # Rank one candidate for an album file and return its level.
    def level(self, wanted, candidate):
        # Rank and take the level of the first result.
        return rules.rank_candidates('album', wanted, [candidate])[0][1]

    # Scenario: chapters and total length both match. Expect SURE.
    def test_matching_chapters_and_length_are_sure(self):
        # The default file against a release with the same track lengths.
        self.assertEqual(self.level(self.wanted(), self.candidate(release('a', 'Live Set', self.lengths))), rules.SURE)

    # Scenario: the file has two chapters but the release has three tracks. Expect only POSSIBLE.
    def test_a_chapter_count_that_differs_is_only_possible(self):
        # Drop the last chapter.
        wanted = self.wanted(chapters=[30.0, 382.0])
        # Level is POSSIBLE, not SURE.
        self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    # Scenario: no chapters, only a matching length. Expect only POSSIBLE; length alone is not proof.
    def test_without_chapters_a_matching_length_is_not_enough(self):
        # A file with no chapters.
        wanted = self.wanted(chapters=[])
        # Level is POSSIBLE.
        self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    # Scenario: change the last track's length by exactly and just over 10 seconds. A failure means the total-length boundary moved.
    def test_total_length_boundary_is_the_larger_of_ten_seconds_and_one_percent(self):
        # 822 s file: 1 % is 8.22 s, so the ten-second floor applies and the boundary passes exactly.
        # 822 s file: 1 % is 8.22 s, so the ten-second floor applies and the boundary passes exactly.
        # Four cases: 10 s more or less is allowed, 10.1 s more or less is not.
        for extra, expected in ((10000, rules.SURE), (10100, rules.POSSIBLE), (-10000, rules.SURE), (-10100, rules.POSSIBLE)):
            # Track lengths with the last one changed.
            lengths = [30000, 382000, 410000 + extra]
            # NOTE: this chapters value is overwritten a few lines below, so the expression is dead code; only the last chapter assignment decides the outcome.
            wanted = self.wanted(chapters=[30.0, 382.0, 410.0 + extra / 1000 if abs(extra) <= 10000 else 410.0])
            # For the two cases beyond 10 s, rebuild the chapters unshifted (also overwritten below for the last chapter).
            if abs(extra) > 10000:
                # Reset to the original chapters.
                wanted = self.wanted(chapters=[30.0, 382.0, 410.0])
            # Each chapter must also be within tolerance of its track, so the last chapter follows the track.
            # Make the last chapter follow the track so only the total length is tested.
            wanted['chapters'][-1] = lengths[-1] / 1000
            # The file's total stays 822 s in every case.
            wanted['seconds'] = 822.0
            # Compare the level with what is expected; extra is the failure message.
            self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', lengths))), expected, extra)

    # Scenario: move a few seconds from one chapter to the next so the total stays the same. A failure means the per-chapter boundary (2 s or 2 %) moved.
    def test_chapter_length_boundary_is_the_larger_of_two_seconds_and_two_percent(self):
        # The file's chapter 2 is about 390 s: 2 % of it is about 7.8 s. Move seconds from chapter 3 to chapter 2 so the total stays exact.
        # The file's chapter 2 is about 390 s: 2 % of it is about 7.8 s. Move seconds from chapter 3 to chapter 2 so the total stays exact.
        # 7.7 s is inside, 7.9 s is outside.
        for shift, expected in ((7.7, rules.SURE), (7.9, rules.POSSIBLE)):
            # Chapter 2 gets longer by the shift, chapter 3 shorter.
            wanted = self.wanted(chapters=[30.0, 382.0 + shift, 410.0 - shift])
            # Level must be as expected; the shift names the failing case.
            self.assertEqual(self.level(wanted, self.candidate(release('a', 'Live Set', self.lengths))), expected, shift)
        # Chapter 1 is 30 s: 2 % is 0.6 s, so the two-second floor is the boundary and it passes exactly.
        # Chapter 1 is 30 s: 2 % is 0.6 s, so the two-second floor is the boundary and it passes exactly.
        # Chapter 1 is 2.0 s off (chapter 2 takes the difference so the total is unchanged): exactly the floor, so SURE.
        self.assertEqual(self.level(self.wanted(chapters=[32.0, 380.0, 410.0]), self.candidate(release('a', 'Live Set', self.lengths))), rules.SURE)
        # 2.1 s off: just over the floor, so POSSIBLE.
        self.assertEqual(self.level(self.wanted(chapters=[32.1, 379.9, 410.0]), self.candidate(release('a', 'Live Set', self.lengths))), rules.POSSIBLE)

    # Scenario: a two-disc release where the file holds one disc, and also the whole release. A failure means multi-disc releases are not matched.
    def test_one_medium_of_several_may_be_the_file(self):
        # A release with the three tracks on disc 1.
        two = release('a', 'Live Set', self.lengths)
        # Add a second disc with two tracks (200 s and 300 s).
        two['media'].append({'position': 2, 'format': 'CD', 'track_count': 2, 'tracks': [
            {'position': 1, 'title': 'X', 'length_ms': 200000, 'recording_id': 'x'},
            {'position': 2, 'title': 'Y', 'length_ms': 300000, 'recording_id': 'y'}]})
        # A file of 500 s with two chapters: the second disc alone.
        wanted = self.wanted(seconds=500.0, chapters=[200.0, 300.0])
        # It matches: SURE.
        self.assertEqual(self.level(wanted, self.candidate(two)), rules.SURE)
        # The whole release (five tracks) also fits a five-chapter, whole-length file.
        # The whole release (five tracks) also fits a five-chapter, whole-length file.
        # A file of 1322 s with five chapters.
        whole = self.wanted(seconds=1322.0, chapters=[30.0, 382.0, 410.0, 200.0, 300.0])
        # That matches too: SURE.
        self.assertEqual(self.level(whole, self.candidate(two)), rules.SURE)

    # Scenario: the release has no track list. Expect POSSIBLE. A failure means an unproven match is called certain.
    def test_releases_without_a_track_list_cannot_be_sure(self):
        # A release with no tracks.
        thin = release('a', 'Live Set', [])
        # It states three tracks but lists none.
        thin['media'] = [{'position': 1, 'format': 'CD', 'track_count': 3, 'tracks': []}]
        # Level is POSSIBLE.
        self.assertEqual(self.level(self.wanted(), self.candidate(thin)), rules.POSSIBLE)

    # Scenario: another artist, an empty artist and another title. Expect NO each time.
    def test_other_artist_or_title_is_no(self):
        # A matching release.
        candidate = self.candidate(release('a', 'Live Set', self.lengths))
        # Different artist: NO.
        self.assertEqual(self.level(self.wanted(artist='Someone Else'), candidate), rules.NO)
        # Empty artist: NO.
        self.assertEqual(self.level(self.wanted(artist=''), candidate), rules.NO)
        # Different title: NO.
        self.assertEqual(self.level(self.wanted(title='Different'), candidate), rules.NO)

    # Scenario: three editions in one group collapse to one entry, and no edition is picked. A failure means duplicates are shown or an edition is guessed.
    def test_editions_of_one_group_are_one_entry_and_give_album_level_facts_only(self):
        # Three editions of the same album and group.
        editions = [release('a%d' % i, 'Live Set', self.lengths, barcode='') for i in range(3)]
        # Group them into candidates.
        found = rules.album_candidates(editions)
        # One entry.
        self.assertEqual(len(found), 1)
        # It holds all three editions.
        self.assertEqual(len(found[0]['editions']), 3)
        # The decision is 'sure'.
        self.assertEqual(rules.decide('album', self.wanted(), found)[0], 'sure')
        # Look for an edition.
        edition, note = rules.select_edition('album', self.wanted(), found[0])
        # None is chosen.
        self.assertIsNone(edition)
        # The note says three fit.
        self.assertEqual(note, 'edition not certain: 3 releases of this album fit')

    # Scenario: only one of two editions has the right track list. Expect that one.
    def test_one_fitting_edition_among_several_is_chosen(self):
        # An edition that matches the file.
        fits = release('a1', 'Live Set', self.lengths)
        # An edition with an extra fourth track.
        other = release('a2', 'Live Set', [30000, 382000, 410000, 99000])
        # Group them.
        candidate = self.candidate(fits, other)
        # The matching edition a1 is chosen.
        self.assertEqual(rules.select_edition('album', self.wanted(), candidate)[0]['id'], 'a1')

    # Scenario: the same album in two groups stays as two entries, and the decision is 'ask'.
    def test_different_groups_are_different_entries_and_close_ones_ask(self):
        # Release in group g1.
        one = release('a1', 'Live Set', self.lengths, group='g1')
        # Release in group g2.
        two = release('a2', 'Live Set', self.lengths, group='g2')
        # Group them.
        found = rules.album_candidates([one, two])
        # Two entries.
        self.assertEqual(len(found), 2)
        # Both are equal so the person is asked.
        self.assertEqual(rules.decide('album', self.wanted(), found)[0], 'ask')

    # Scenario: use the recorded release lookup answer for a real shaped release. A failure means the parser output and the matching disagree.
    def test_the_recorded_release_lookup_matches_a_three_chapter_file(self):
        # Parse the recorded release and make a candidate.
        found = rules.album_candidates([mb.parse_release(sample('release_lookup'))])
        # Decide against the default three-chapter file.
        status, chosen, _ = rules.decide('album', self.wanted(), found)
        # Sure.
        self.assertEqual(status, 'sure')
        # The year is 2011.
        self.assertEqual(chosen['year'], '2011')
        # Find the edition.
        edition, _ = rules.select_edition('album', self.wanted(), chosen)
        # Its barcode is the recorded one.
        self.assertEqual(edition['barcode'], '5099902988320')


# Protects the text shown to the person for each candidate, the provider list, the rules for films, and the apply step.
class LabelAndKindTests(unittest.TestCase):
    # Scenario: the one-line description of an album and of two songs. A failure means the person sees the wrong text in the choice list.
    def test_label_lines(self):
        # A release dated March 2011 in country XE.
        candidate = rules.album_candidates([release('a', 'Live Set', [1000], date='2011-03-07', country='XE')])[0]
        # Title, artist, then album with year, country and format, then the source.
        self.assertEqual(rules.label('album', candidate), 'Live Set · Pink Floyd · Live Set (2011, XE, CD) · MusicBrainz')
        # A song on The Wall (released in the UK in 1979).
        song = track(releases=[{'title': 'The Wall', 'date': '1979-11-30', 'country': 'GB'}])
        # The song line includes the album, year and country.
        self.assertEqual(rules.label('track', song), 'Comfortably Numb · Pink Floyd · The Wall (1979, GB) · MusicBrainz')
        # With no release, only the year is shown.
        self.assertEqual(rules.label('track', track()), 'Comfortably Numb · Pink Floyd · (1979) · MusicBrainz')

    # Scenario: MusicBrainz is a known provider, listed last, with a readable name. A failure means it is missing from the lookup list or shown with the wrong name.
    def test_the_provider_is_known_and_last(self):
        # It is last in the list.
        self.assertEqual(rules.PROVIDERS[-1], 'musicbrainz')
        # Its display name is MusicBrainz.
        self.assertEqual(rules.PROVIDER_LABELS['musicbrainz'], 'MusicBrainz')
        # A provider object carries that name.
        self.assertEqual(rules.Provider('musicbrainz', None, None).name, 'MusicBrainz')

    # Scenario: a film candidate is still ranked by title and year. A failure means the music changes broke the film rules.
    def test_film_and_episode_rules_are_untouched(self):
        # A film candidate from TMDB.
        film = {'provider': 'tmdb', 'id': '1', 'names': ['Heat'], 'year': '1995'}
        # A film with the same title and year is SURE.
        self.assertEqual(rules.rank_candidates('movie', {'title': 'Heat', 'year': '1995'}, [film])[0][1], rules.SURE)

    # Scenario: resolve() applies a certain song, and does not apply when the length is wrong. A failure means wrong tags could be written, or right ones skipped.
    def test_resolve_applies_a_sure_song_and_never_applies_an_unsure_one(self):
        # Lists to record what was applied and the notes given.
        applied, notes = [], []
        # A provider whose search returns one song and whose apply step just records the ID.
        provider = rules.Provider('musicbrainz', lambda name: [track()], lambda record, c: applied.append(c['id']))
        # The file: title, artist and 382 seconds.
        wanted = {'title': 'Comfortably Numb', 'artist': 'Pink Floyd', 'seconds': 382.0}
        # Resolve in 'hold' mode.
        outcome = rules.resolve('track', wanted, [provider], 'hold', None, notes.append, {})
        # The sure song was applied.
        self.assertEqual(applied, ['r1'])
        # The outcome records which provider applied it.
        self.assertEqual(outcome.applied[0][0], 'musicbrainz')
        # Clear the record.
        applied.clear()
        # Now the file is 500 s long, too far from 382 s.
        unsure = dict(wanted, seconds=500.0)
        # Resolve again.
        outcome = rules.resolve('track', unsure, [provider], 'hold', None, notes.append, {})
        # Nothing was applied.
        self.assertEqual(applied, [])
        # NOTE: weak assertion. Because it ends with 'or not outcome.applied' it already passes whenever nothing was applied, so it cannot tell skipped from held.
        self.assertTrue(outcome.skipped or outcome.held or not outcome.applied)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()
