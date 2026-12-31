# The rules for looking a film or an episode up in the catalogs on its own: the retry with ": ", what counts as a
# sure match and a possible one, and how the answers of several catalogs are put together (D-213 to D-216).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Pure Python: no dialogs, no network and no file access. The worker gives it adapters that do the searching.

A candidate is a plain dict, the same for every catalog:
    provider  'apple', 'tvdb', 'tmdb', 'imdb' or (music) 'musicbrainz'
    id        the catalog's own identifier (distinct entries have distinct ids)
    names     every name the entry's show or film goes by (name, original name, aliases)
    year      the show's first-air year or the film's release year, '' when the catalog does not say
    season, episode, title   for an episode: its numbers and its own title
    raw       what the adapter needs to apply the entry later (never looked at here)

Music (#391, D-246) adds two kinds. A 'track' candidate is one recording; an 'album' candidate is one release group
(the album as a work) with its editions. Both are built by `track_candidate` and `album_candidates` from the parsed
answers of src/engine/music_catalog.py, and carry:
    id        the recording's or the release group's MusicBrainz ID
    names     [the title]
    artists   [the whole artist credit as printed, the first artist's name]
    year      the first release year, '' when unknown
    length_ms (track) the recording's length, None when MusicBrainz has none
    releases  (track) the releases the recording is on
    editions  (album) the releases of the album; a full lookup lists their tracks
What a file says about itself ('wanted') is: title, artist, album, year, seconds (its length), track_total, barcode,
catalog_number, and for an album also chapters (a list of each chapter's length in seconds).
"""
# re: regular expressions, used for name matching and tidying (https://docs.python.org/3/library/re.html).
import re
# copy.deepcopy takes a snapshot of the record, to tell whether a failed apply had already changed it (https://docs.python.org/3/library/copy.html).
import copy

# The three match levels a candidate can get. The strings are returned to callers and shown in logs, so keep them stable.
SURE, POSSIBLE, NO = 'sure', 'possible', 'no'
# Every catalog name this module knows, in the order of precedence used when answers are merged (Apple's values win).
PROVIDERS = ('apple', 'tvdb', 'tmdb', 'imdb', 'musicbrainz')   # the fixed order of precedence: Apple's values win; music is last
# Names a person sees for each catalog.
PROVIDER_LABELS = {'apple': 'Apple TV', 'tvdb': 'TheTVDB', 'tmdb': 'TMDB', 'imdb': 'IMDb', 'musicbrainz': 'MusicBrainz'}
# The two kinds of music lookup: one recording ('track') or a whole release ('album').
MUSIC_KINDS = ('track', 'album')   # what resolve() is asked to find for music: one song, or a whole album or concert
# What to do when a match is only possible: ask now, hold and ask at the end, or skip.
UNCERTAIN_CHOICES = ('ask', 'hold', 'skip')
# Pattern: a hyphen, en dash or em dash with whitespace on both sides. An unspaced hyphen (Spider-Man) does not match.
DASHES = re.compile(r'\s[-–—]\s')
# Pattern: a '(2021)' or '(US)' at the end of a name (a four-digit year, or a two or three letter country code).
TRAILING = re.compile(r'\s*\((?:\d{4}|[A-Za-z]{2,3})\)\s*$')

# THE THRESHOLDS, ALL IN ONE PLACE (D-214). A candidate that passes the sure test is scored; when several sure
# candidates are different entries, the best is still applied silently only if it leads the next by MARGIN points,
# otherwise the person is asked ("close matches"). Points: the name the entry is called (a name it is known by
# otherwise, an alias, scores a little less), a matching first-air or release year, and a matching episode title.
# Score points (see the block comment above): the candidate's own first name matches.
SCORE_NAME_PRIMARY = 100   # the entry's own name equals the wanted name
SCORE_NAME_ALIAS = 90      # an alias or original name equals it
SCORE_YEAR_EQUAL = 25      # the year the file gave equals the entry's
SCORE_TITLE_EQUAL = 15     # the episode title the file gave equals the entry's
SCORE_FIRST_RESULT = 15    # the catalog listed it first (catalogs list their best match first); alone this is below MARGIN
# Lead in points the best sure candidate must have over the next one to be applied without asking.
MARGIN = 20                # the lead needed over the next distinct sure entry to apply the best one silently

# MUSIC (#391, D-246), beside the numbers above so every threshold is in one place. A length is "within tolerance"
# when it differs from the file's by no more than the larger of a fixed number of seconds and a percentage of the
# file's length (the boundary itself passes). The track rule is MeedyaConverter's; the album and chapter rules are new.
# Length tolerance for one song: the larger of 5 seconds and 3 percent of the file's length.
TRACK_LENGTH_TOLERANCE_SECONDS, TRACK_LENGTH_TOLERANCE_PERCENT = 5, 3        # one song: max(5 s, 3 %)
# Length tolerance for a whole album: the larger of 10 seconds and 1 percent.
ALBUM_LENGTH_TOLERANCE_SECONDS, ALBUM_LENGTH_TOLERANCE_PERCENT = 10, 1       # a whole album or concert: max(10 s, 1 %)
# Length tolerance for each chapter against its track: the larger of 2 seconds and 2 percent.
CHAPTER_LENGTH_TOLERANCE_SECONDS, CHAPTER_LENGTH_TOLERANCE_PERCENT = 2, 2    # each chapter against its track: max(2 s, 2 %)
# Score for a song whose release list includes the album the file names.
SCORE_ALBUM_EQUAL = 25     # a song: the file's album title equals the title of a release the recording is on
SCORE_ARTIST_EQUAL = 15    # a song: the artist matched the whole credit rather than only the first artist
SCORE_LENGTH_CLOSE = 15    # a song: its length is within TRACK_LENGTH_CLOSE_SECONDS of the file's
# The 'nearly exact' length window, in seconds, used for SCORE_LENGTH_CLOSE (separate from the tolerance above).
TRACK_LENGTH_CLOSE_SECONDS = 1


# Reduce a name to a comparison key.
# Input: any value (non-strings give ''). Output: a lower-case string with accents, punctuation, spaces and
# underscores removed and '&' read as 'and'. Pure.
def identity(value):
    """Names compare equal when they differ only in case, accents, punctuation or '&' against 'and'."""
    # Anything that is not text (None, numbers) has no name to compare.
    if not isinstance(value, str):
        # Empty key: it never matches.
        return ''
    # Imported inside the function (reason not recorded); unicodedata gives accent and combining-mark handling.
    import unicodedata
    # casefold is a stronger lower-case for comparison; NFKD splits accented letters into base letter plus combining mark.
    text = unicodedata.normalize('NFKD', value.casefold().replace('&', 'and'))
    # Drop the combining marks (accents), then remove every run of non-word characters and underscores.
    return re.sub(r'[\W_]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


# Split a name into lower-case words for the looser match.
# Input: any value. Output: list of words with accents removed, a leading 'the' dropped (unless it is the only word)
# and a trailing (year) or (country) removed. Pure.
def words(value):
    """The words of a name, for the looser match: leading 'the', a trailing (year) or (country) and punctuation go."""
    # Imported inside the function (reason not recorded).
    import unicodedata
    # Same folding as identity, but '&' becomes ' and ' so it is its own word.
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('&', ' and '))
    # Remove combining marks (the accents).
    text = ''.join(c for c in text if not unicodedata.combining(c))
    # Remove a trailing '(2021)' or '(us)'; the text is already lower-case here, so the letters are lower-case.
    text = re.sub(r'\s*\((?:\d{4}|[a-z]{2,3})\)\s*$', '', text)
    # Words are runs of letters and digits (the class excludes underscores).
    tokens = re.findall(r'[^\W_]+', text)
    # Drop a leading 'the' so 'The Office' compares with 'Office', but keep it when it is the whole name.
    return tokens[1:] if tokens[:1] == ['the'] and len(tokens) > 1 else tokens


# Say whether a wanted name matches any of a candidate's names.
# Inputs: the wanted name, a list of names, and loose (also accept one name containing the other as whole words).
# Output: True or False. Pure.
def name_matches(wanted, names, loose=False):
    """True when the wanted name equals one of the names; with loose, also when one holds the other as whole words."""
    # Comparison key of the wanted name.
    wanted_id = identity(wanted)
    # A wanted name that is empty after tidying matches nothing.
    if not wanted_id:
        # No match possible.
        return False
    # Ignore candidate names that are empty after tidying.
    names = [name for name in names if identity(name)]
    # Exact match after tidying.
    if any(identity(name) == wanted_id for name in names):
        # Exact match found.
        return True
    # Strict mode ends here.
    if not loose:
        # No exact match.
        return False
    # Words of the wanted name for the loose test.
    mine = words(wanted)
    # Try each candidate name.
    for name in names:
        # Words of this candidate name.
        theirs = words(name)
        # Equal word lists, or one list sits inside the other as a run of whole words.
        if mine and theirs and (mine == theirs or _inside(mine, theirs) or _inside(theirs, mine)):
            # Loose match found.
            return True
    # Nothing matched.
    return False


# True when the list `small` appears as a run of consecutive items inside the list `big`. Pure helper for name_matches.
def _inside(small, big):
    # Slide a window the size of `small` along `big` and compare.
    return len(small) <= len(big) and any(big[i:i + len(small)] == small for i in range(len(big) - len(small) + 1))


# ---------------------------------------------------------------- the retry with ": " (D-213)

# Build the list of names to search for: the name, a ': ' version, and a version without a trailing (year). Pure; non-strings give an empty list. See D-213.
def search_name_variants(name):
    """The name, then (only if it has a spaced hyphen, en dash or em dash) the same name with each one made ': '.
    An unspaced hyphen (Spider-Man) is never touched, and ': ' is never turned back into ' - '."""
    # Not text: nothing to search for.
    if not isinstance(name, str):
        # No variants.
        return []
    # The original name is always tried first.
    variants = [name]
    # Only names that contain a spaced dash get a ': ' variant.
    if DASHES.search(name):
        # Replace every spaced dash with ': ' (catalogs usually write 'Title: Subtitle').
        changed = DASHES.sub(': ', name).strip()
        # Only add it when it is not empty and really differs.
        if identity(changed) and changed != name:
            # Second variant.
            variants.append(changed)
    # The other normalisation tried before "not found" (D-213): a trailing "(2021)" or "(US)" the catalog's own
    # name may not carry. At most two retries, and never the reverse of any change.
    # Strip a trailing '(year)' or '(country)' from the latest variant.
    plain = TRAILING.sub('', variants[-1]).strip()
    # Only add it when something was removed and something is left.
    if plain != variants[-1] and identity(plain):
        # Last variant.
        variants.append(plain)
    # At most three names: original, dash form, then the form without the year.
    return variants


# Run a catalog search, retrying with the other name forms. Side effects: calls `search` (an adapter that may use the network) and `note` (a log writer).
def search_with_variants(search, name, usable=None, note=None):
    """Run `search(name)` and, when it gives nothing usable and the name has a spaced dash, `search(variant)` once.
    EVERY catalog search goes through here, so a catalog added later gets the retry by calling this wrapper.

    usable: a function taking the results and returning True when at least one is a real candidate (Apple often
    returns unrelated shows, so 'any result' is not enough); the default is 'any result'.
    Returns (results, name_used). The retries are the ': ' form and the form without a trailing year or country.
    When no variant is usable, the first variant's results are returned unchanged so a
    person asked to choose still sees what the catalog said."""
    # The names to try, in order.
    variants = search_name_variants(name)
    # Results of the first try, kept so they can be returned if nothing usable is found.
    first = None
    # enumerate gives the position so a retry can be told from the first try.
    for index, variant in enumerate(variants):
        # Ask the catalog.
        results = search(variant)
        # Remember only the first answer.
        if first is None:
            # Stored.
            first = results
        # Conditional expression: use the caller's test when given, otherwise any non-empty result counts.
        if usable(results) if usable else bool(results):
            # index is 0 for the first try; only a retry is worth a note.
            if index and note:
                # Tell the log that a variant found the result.
                note(f"Searched '{variants[0]}' then '{variant}'.")
            # Stop at the first usable answer.
            return results, variant
    # Every variant failed; say so when there was more than one.
    if len(variants) > 1 and note:
        # Log all the names tried.
        note('Searched ' + ' then '.join(f"'{v}'" for v in variants) + ': nothing usable in any.')
    # Return the first answer unchanged (or an empty list) with the first name tried.
    return (first if first is not None else []), (variants[0] if variants else name)


# ---------------------------------------------------------------- settings

# Clean the catalog settings sent by the app. Pure.
# What to do with a file's EIDR when a lookup finds it is a different title (D-627). The first is the default.
EIDR_CHANGE_CHOICES = ('replace', 'keep', 'remove', 'ask')


def parse_settings(raw):
    """The Settings → Catalogs choices sent by the app (a dict, or nothing for the standalone launcher).

    mode       'automatic' (default) or 'ask' (the provider question each time)
    uncertain  'ask' (default: pause and ask), 'hold' (carry on, ask at the end) or 'skip'
    episode / movie / music   the providers ticked; None means every configured one. For music (#391, D-243, D-246) that
                       is MusicBrainz, which needs no key, so it is ticked unless the person unticks it."""
    # Anything that is not a dict (None, standalone launcher) counts as no settings.
    raw = raw if isinstance(raw, dict) else {}

    # Read one provider list: None when the key is absent or not a list.
    def chosen(key):
        # The raw value from the app.
        value = raw.get(key)
        # Not a list: None means 'every configured provider'.
        if not isinstance(value, list):
            # Use all.
            return None
        # Keep only known providers, in the fixed order of precedence (ignores unknown names).
        return [name for name in PROVIDERS if name in value]
    # Fall back to 'automatic' for any unknown value.
    mode = raw.get('mode') if raw.get('mode') in ('automatic', 'ask') else 'automatic'
    # Fall back to 'ask' for any unknown value.
    uncertain = raw.get('uncertain') if raw.get('uncertain') in UNCERTAIN_CHOICES else 'ask'
    # The cleaned settings dict handed to the rest of the worker.
    return {'mode': mode, 'uncertain': uncertain, 'episode': chosen('episode'), 'movie': chosen('movie'),
            'music': chosen('music'),
            # Ask Wikidata for a missing EIDR (D-623). Only when the app says so: the app sends its tick, which is on by default.
            'wikidata': raw.get('wikidata') is True,
            'eidr_change': raw.get('eidrChange') if raw.get('eidrChange') in EIDR_CHANGE_CHOICES else 'replace'}


# ---------------------------------------------------------------- what counts as sure and possible (D-214)

# Give every candidate a level (SURE, POSSIBLE or NO) under the D-214 rules, then settle ties between several sure entries. Pure.
def rank_candidates(kind, wanted, candidates):
    """Return [(candidate, SURE | POSSIBLE | NO)] in the order given.

    Episode, sure: the show name equals the wanted one or one of the entry's other names; season and episode equal;
      the episode title equals when the file gave one; the show's first-air year equals when the file gave one; and
      exactly ONE distinct catalog id passes all of that (two shows called 'Ghosts' make both only possible).
    Episode, possible: season and episode equal and the show name matches after loosening ('The', '(year)', '(US)'
      ignored, or one name holds the other as whole words); or several entries are sure; or the entry is in season 0 (specials)
      with the same episode number and a loosely matching show name (D-304).
    Film, sure: the title equals, the year is known and equals the entry's, and exactly one distinct id. A film with
      no known year is never sure.
    Film, possible: an equal title with a year one off or none known, or a loosened title with the same year."""
    # One level per candidate, in the same order.
    levels = []
    # First pass: judge each candidate on its own.
    for candidate in candidates:
        # The names this entry goes by.
        names = candidate.get('names') or []
        # Music has its own rules.
        if kind in MUSIC_KINDS:
            # Delegated to music_level.
            level = music_level(kind, wanted, candidate)
        # Episode rules.
        elif kind == 'episode':
            # Season and episode numbers must both be equal.
            numbers = (candidate.get('season') == wanted.get('season') and candidate.get('episode') == wanted.get('episode'))
            # Strict name match against the show's names.
            same_name = name_matches(wanted.get('show'), names)
            # The episode title only has to match when the file gave one.
            title_ok = not wanted.get('title') or identity(wanted['title']) == identity(candidate.get('title'))
            # Likewise the first-air year (compared as text).
            year_ok = not wanted.get('year') or str(candidate.get('year') or '') == str(wanted['year'])
            # All four tests pass: sure (before the ambiguity check below).
            if numbers and same_name and title_ok and year_ok:
                # Sure.
                level = SURE
            # Right numbers and a loosely matching show name: possible.
            elif numbers and name_matches(wanted.get('show'), names, loose=True):
                # Possible.
                level = POSSIBLE
            # Season 0 holds specials (and sometimes a pilot): the same episode number there, with a matching show name, is only
            # ever possible, never sure, so the person picks it (D-304).
            elif (candidate.get('season') == 0 and wanted.get('season') != 0
                  and candidate.get('episode') == wanted.get('episode')
                  and name_matches(wanted.get('show'), names, loose=True)):
                # Possible.
                level = POSSIBLE
            # Anything else is not a match.
            else:
                # No.
                level = NO
        # Anything else is a film.
        else:
            # The year the file gave and the entry's year, both as text.
            year, theirs = str(wanted.get('year') or ''), str(candidate.get('year') or '')
            # Strict title match.
            same_name = name_matches(wanted.get('title'), names)
            # Equal title and equal known year: sure. A film with no known year is never sure.
            if same_name and year and theirs == year:
                # Sure.
                level = SURE
            # Equal title but the year is missing on one side or one off: possible.
            elif same_name and (not year or not theirs or _one_off(year, theirs)):
                # Possible.
                level = POSSIBLE
            # Same year with only a loose title match: possible.
            elif year and theirs == year and name_matches(wanted.get('title'), names, loose=True):
                # Possible.
                level = POSSIBLE
            # Anything else is not a match.
            else:
                # No.
                level = NO
        # Store this candidate's level.
        levels.append(level)
    # Second pass: the set of distinct catalog ids that were sure (a set, so duplicates of one entry count once).
    sure_ids = {c.get('id') for c, level in zip(candidates, levels) if level == SURE}
    # Several different entries are sure: the ambiguity rule applies.
    if len(sure_ids) > 1:
        # Several different entries pass: one far enough ahead is still sure; otherwise all are only possible.
        # Best score per distinct catalog id.
        best = {}
        # Position of the first sure candidate (the catalog's top sure result gets a small bonus).
        first = next(i for i, level in enumerate(levels) if level == SURE)
        # Score every sure candidate.
        for index, (candidate, level) in enumerate(zip(candidates, levels)):
            # Only sure candidates compete.
            if level == SURE:
                # Keep the highest score if one entry appears more than once.
                best[candidate.get('id')] = max(best.get(candidate.get('id'), 0),
                                                score(kind, wanted, candidate) + (SCORE_FIRST_RESULT if index == first else 0))
        # Sort by score, highest first (negative key).
        ordered = sorted(best.items(), key=lambda item: -item[1])
        # The leader is clear: it leads the runner-up by at least MARGIN points.
        if ordered[0][1] - ordered[1][1] >= MARGIN:
            # The winning catalog id.
            winner = ordered[0][0]
            # Only the winner stays sure; the other sure entries become possible. Non-sure levels are unchanged.
            levels = [(SURE if c.get('id') == winner else POSSIBLE) if level == SURE else level
                      for c, level in zip(candidates, levels)]
        # No clear leader.
        else:
            # Every sure entry drops to possible, so the person is asked.
            levels = [POSSIBLE if level == SURE else level for level in levels]
    # Pair each candidate with its level, in the order given.
    return list(zip(candidates, levels))


# Points for one candidate, used only to separate several sure entries. Pure.
def score(kind, wanted, candidate):
    """Points for one candidate (see the constants above); only compared between candidates that are sure."""
    # Music has its own scoring.
    if kind in MUSIC_KINDS:
        # Delegated.
        return music_score(kind, wanted, candidate)
    # The candidate's names; a blank one if none so index 0 exists.
    names = candidate.get('names') or ['']
    # Episodes are matched on the show name, films on the title.
    wanted_name = wanted.get('show') if kind == 'episode' else wanted.get('title')
    # Full points when the first (own) name equals the wanted one; otherwise the match was through an alias.
    points = SCORE_NAME_PRIMARY if identity(names[0]) == identity(wanted_name) else SCORE_NAME_ALIAS
    # Add points for an equal year.
    if wanted.get('year') and str(candidate.get('year') or '') == str(wanted['year']):
        # Year bonus.
        points += SCORE_YEAR_EQUAL
    # Add points for an equal episode title.
    if kind == 'episode' and wanted.get('title') and identity(wanted['title']) == identity(candidate.get('title')):
        # Title bonus.
        points += SCORE_TITLE_EQUAL
    # The total.
    return points


# True when both years are digits and differ by exactly one (catalogs and files often disagree by a year). Pure helper.
def _one_off(year, theirs):
    # Compare as integers only when both are all digits.
    return year.isdigit() and theirs.isdigit() and abs(int(year) - int(theirs)) == 1


# Turn the ranked candidates of one catalog into an answer: apply one, ask about some, or nothing (D-214). Pure.
def decide(kind, wanted, candidates):
    """One catalog's answer: ('sure', candidate, []), ('ask', None, options best first) or ('none', None, [])."""
    # Level for every candidate.
    ranked = rank_candidates(kind, wanted, candidates)
    # The sure candidates, in the order given.
    sure = [c for c, level in ranked if level == SURE]
    # At least one sure entry.
    if sure:
        # Only episodes get the rival-series check.
        if kind == 'episode':
            # A close entry of a DIFFERENT series whose words equal the wanted name once "(year)" or "(country)" is
            # taken off ("The Office" and "The Office (US)") makes the sure one doubtful: both are shown (D-214).
            # Words of the wanted show name.
            mine = words(wanted.get('show'))
            # Possible entries from a different series whose words (without year/country) equal the wanted name but whose names do not match exactly.
            rivals = [c for c, level in ranked if level == POSSIBLE and _series(c) != _series(sure[0])
                      and not name_matches(wanted.get('show'), c.get('names') or [])
                      and any(words(name) == mine for name in c.get('names') or [])]
            # A rival exists, so the sure answer is doubtful.
            if rivals:
                # Ask, showing the sure entry first and then the rivals.
                return 'ask', None, sure[:1] + rivals
        # Apply the first sure candidate.
        return SURE, sure[0], []
    # Possible entries become the options to ask about.
    options = [c for c, level in ranked if level == POSSIBLE]
    # Ask when there are options; otherwise there is no match.
    return ('ask', None, options) if options else ('none', None, [])


# ---------------------------------------------------------------- music: sure and possible (#391, D-246)

# Check two lengths against a tolerance (the larger of a floor in seconds and a percentage). Pure.
def length_within(wanted_seconds, theirs_seconds, floor, percent):
    """True when the two lengths (seconds) differ by no more than max(floor, percent % of the file's length). The
    boundary passes. An unknown length (None) on either side is not "within": the caller decides what unknown means."""
    # Unknown length on either side is never 'within'.
    if wanted_seconds is None or theirs_seconds is None:
        # Not within.
        return False
    # Compare the difference with the larger of the fixed floor and the percentage of the file's length (percent / 100).
    return abs(wanted_seconds - theirs_seconds) <= max(floor, wanted_seconds * percent / 100)


# Convert milliseconds to seconds, keeping None as None.
def _seconds(milliseconds):
    # Division gives a float.
    return None if milliseconds is None else milliseconds / 1000


# Pick the year out of a MusicBrainz date string. Pure.
def _year_of(date):
    """The four-digit year at the start of a MusicBrainz date ('1979-11-30', '1979'), or ''."""
    # re.match anchors at the start: only dates that begin with four digits give a year.
    return str(date)[:4] if re.match(r'\d{4}', str(date or '')) else ''


# Build a 'track' candidate dict (see the file header) from a parsed recording. Pure.
def track_candidate(recording):
    """Reshape one parsed recording (music_catalog.parse_recording) into a 'track' candidate."""
    # Artist list: the whole credit first...
    artists = [recording.get('artist_credit') or '']
    # ...then the first individual artist, when there is one.
    if recording.get('artists'):
        # The first artist's name.
        artists.append(recording['artists'][0].get('name') or '')
    # Release years of every release the recording is on, earliest first (empty years left out).
    years = sorted(_year_of(r.get('date')) for r in recording.get('releases') or [] if _year_of(r.get('date')))
    # The candidate dict; blank artists are removed and the year is the earliest release year or ''.
    return {'provider': 'musicbrainz', 'id': recording.get('id'), 'names': [recording.get('title') or ''],
            'artists': [a for a in artists if a], 'year': years[0] if years else '',
            'length_ms': recording.get('length_ms'), 'releases': recording.get('releases') or [], 'raw': recording}


# Build 'album' candidate dicts (see the file header), one per release group. Pure.
def album_candidates(releases):
    """Reshape parsed releases (music_catalog.parse_release) into 'album' candidates, one per release group, in the
    order MusicBrainz listed them. The editions of one album are the releases that share its release group; a release
    with no group stands alone."""
    # Release group id -> list of releases (a dict keeps first-seen order).
    grouped = {}
    # Put each release in its group.
    for release in releases:
        # Group id, or the release's own id when it has no group.
        key = (release.get('group') or {}).get('id') or release.get('id')
        # setdefault creates the list on first use.
        grouped.setdefault(key, []).append(release)
    # The album candidates.
    found = []
    # One candidate per group.
    for key, editions in grouped.items():
        # The first listed edition supplies the title and artist.
        first = editions[0]
        # Whole artist credit first...
        artists = [first.get('artist_credit') or '']
        # ...then the first individual artist.
        if first.get('artists'):
            # The first artist's name.
            artists.append(first['artists'][0].get('name') or '')
        # Group details, possibly empty.
        group = first.get('group') or {}
        # The candidate: year is the group's first release date, else this edition's date.
        found.append({'provider': 'musicbrainz', 'id': key, 'names': [first.get('title') or ''],
                      'artists': [a for a in artists if a],
                      'year': _year_of(group.get('first_release_date')) or _year_of(first.get('date')),
                      'editions': editions, 'raw': first})
    # The album candidates, in the order of the groups.
    return found


# Strict artist match for music. Pure.
def _artist_equal(wanted, candidate):
    """The file's artist equals the whole credit or the first artist (no artist in the file never equals)."""
    # Strict name match against the credit and the first artist; an empty wanted artist never matches.
    return name_matches(wanted.get('artist'), candidate.get('artists') or [])


# Level of one music candidate under the music rules of D-246. Pure.
def music_level(kind, wanted, candidate):
    """SURE, POSSIBLE or NO for one music candidate (D-214 applied to music; thresholds at the top of this file).

    Track, sure: the title equals, the artist equals the whole credit or the first artist, and the length is within
      TRACK_LENGTH_TOLERANCE; several recordings that pass are then separated by score and MARGIN like any other.
    Track, possible: the artist equals and the title is only a loose match, or a length is missing on either side.
    Track, no: another artist, no artist in the file (a title alone is too common), or a length outside tolerance.
    Album, sure: title and artist equal and, with chapters, one edition has a medium (or the whole release) with as many
      tracks as the file has chapters, a total within ALBUM_LENGTH_TOLERANCE and every chapter within
      CHAPTER_LENGTH_TOLERANCE of its track. Without chapters a matching length alone is only possible: the person is asked.
    Album, possible: title and artist equal but the chapters or lengths do not fit, or a loose title with the same artist."""
    # Names of the track or album.
    names = candidate.get('names') or []
    # A different artist (or none in the file) always rules a candidate out.
    if not _artist_equal(wanted, candidate):
        # No match.
        return NO
    # Whether the title is an exact match.
    exact = name_matches(wanted.get('title'), names)
    # Neither exact nor loose title match: no.
    if not exact and not name_matches(wanted.get('title'), names, loose=True):
        # No match.
        return NO
    # Song rules.
    if kind == 'track':
        # The recording's length in seconds, or None when MusicBrainz has none.
        theirs = _seconds(candidate.get('length_ms'))
        # Both lengths known: the length decides.
        if wanted.get('seconds') is not None and theirs is not None:
            # Outside the tolerance: no.
            if not length_within(wanted['seconds'], theirs, TRACK_LENGTH_TOLERANCE_SECONDS, TRACK_LENGTH_TOLERANCE_PERCENT):
                # No match.
                return NO
            # Inside the tolerance: sure for an exact title, possible for a loose one.
            return SURE if exact else POSSIBLE
        # A length is missing on one side, so only possible.
        return POSSIBLE
    # Album rules: sure only with an exact title, chapters in the file and one edition that fits them.
    if exact and wanted.get('chapters') and any(edition_fits(wanted, e) for e in candidate.get('editions') or []):
        # Sure.
        return SURE
    # Everything else for an album is possible (the person is asked).
    return POSSIBLE


# Check whether one edition's track list fits the file's chapters and length. Pure.
def edition_fits(wanted, edition):
    """True when the file's chapters and length fit one medium of the edition, or the whole release (see music_level).
    An edition whose tracks are not listed (a search result, not a full lookup) cannot be shown to fit."""
    # Chapter lengths (seconds) from the file.
    chapters = wanted.get('chapters') or []
    # Total length of the file in seconds.
    seconds = wanted.get('seconds')
    # The track list of each disc (medium) of the edition.
    media = [m.get('tracks') or [] for m in edition.get('media') or []]
    # Groups to test: each disc alone, plus all discs together when there is more than one.
    groups = media + ([[t for tracks in media for t in tracks]] if len(media) > 1 else [])
    # Test each group.
    for tracks in groups:
        # Skip groups with no tracks listed or a track with no length (cannot be shown to fit).
        if not tracks or any(t.get('length_ms') is None for t in tracks):
            # Next group.
            continue
        # With chapters, the counts must be equal.
        if chapters and len(chapters) != len(tracks):
            # Next group.
            continue
        # Without chapters, use the file's track total if it has one.
        if not chapters and wanted.get('track_total') and wanted['track_total'] != len(tracks):
            # Next group.
            continue
        # Total length of the group in seconds.
        total = sum(t['length_ms'] for t in tracks) / 1000
        # The whole length must be within the album tolerance.
        if not length_within(seconds, total, ALBUM_LENGTH_TOLERANCE_SECONDS, ALBUM_LENGTH_TOLERANCE_PERCENT):
            # Next group.
            continue
        # Every chapter must be within tolerance of its track. With no chapters the check is empty (all() of nothing is True), so the total length alone decides.
        if all(length_within(chapter, track['length_ms'] / 1000, CHAPTER_LENGTH_TOLERANCE_SECONDS,
                             CHAPTER_LENGTH_TOLERANCE_PERCENT) for chapter, track in zip(chapters, tracks)):
            # This group fits.
            return True
    # No group fits.
    return False


# Points for one music candidate, used only to separate several sure entries. Pure.
def music_score(kind, wanted, candidate):
    """Points for one sure music candidate, compared only with other sure ones (so that two recordings that both pass
    are told apart by the album the file names, the artist credit and a length that is nearly exact)."""
    # Candidate names; a blank one if none so index 0 exists.
    # Title list with a blank so [0] always exists.
    names = candidate.get('names') or ['']
    # Full name points when the title equals the first name, otherwise alias points.
    points = SCORE_NAME_PRIMARY if identity(names[0]) == identity(wanted.get('title')) else SCORE_NAME_ALIAS
    # Add points for an equal year.
    if wanted.get('year') and str(candidate.get('year') or '') == str(wanted['year']):
        # Year bonus.
        points += SCORE_YEAR_EQUAL
    # Artist list (whole credit first).
    # Same for artists.
    artists = candidate.get('artists') or ['']
    # Bonus when the file's artist equals the whole credit, not only the first artist.
    if identity(artists[0]) == identity(wanted.get('artist')):
        # Artist bonus.
        points += SCORE_ARTIST_EQUAL
    # Songs get extra points for album and length.
    if kind == 'track':
        # Bonus when one of the recording's releases has the album title the file names.
        if wanted.get('album') and any(identity(r.get('title')) == identity(wanted['album'])
                                       for r in candidate.get('releases') or []):
            # Album bonus.
            points += SCORE_ALBUM_EQUAL
        # Recording length in seconds.
        theirs = _seconds(candidate.get('length_ms'))
        # Bonus when the lengths are nearly exact.
        if wanted.get('seconds') is not None and theirs is not None and abs(wanted['seconds'] - theirs) <= TRACK_LENGTH_CLOSE_SECONDS:
            # Add the length bonus.
            points += SCORE_LENGTH_CLOSE
    # The total, used only to rank the sure candidates against each other.
    return points


# Pick the one edition (release) that edition-level facts may come from, or none. Pure. Returns (edition or None, note); the note says why no edition was picked, for the Run Log.
def select_edition(kind, wanted, candidate):
    """Which edition (release) of a sure song or album the facts about an edition may come from (D-246, rule 9).

    Returns (edition or None, note). Album-level facts (title, artist, original date, group ID, genres) need only the
    sure match. Edition facts (label, catalogue number, barcode, release ID, country, cover) are written only when
    exactly ONE edition fits: for an album, the editions that pass `edition_fits`; for a song, the releases whose title
    equals the file's album (or every release when the file names no album), narrowed by the file's track total and,
    when still several, by its barcode or catalogue number. Otherwise None and a note for the Run Log."""
    # For an album the pool is the editions that fit the file's chapters and length.
    if kind == 'album':
        # For an album, the editions that fit the file's chapters and length.
        pool = [e for e in candidate.get('editions') or [] if edition_fits(wanted, e)]
    else:
        # For a song the pool is every release the recording is on.
        pool = list(candidate.get('releases') or [])
        # If the file names an album, only releases with that title stay.
        if wanted.get('album'):
            # identity() compares names without regard to case and punctuation.
            pool = [r for r in pool if identity(r.get('title')) == identity(wanted['album'])]
    # Still several: prefer those whose track count equals the file's track total (keep the whole pool if none does).
    if len(pool) > 1 and wanted.get('track_total'):
        # Releases whose track count matches.
        sized = [e for e in pool if (e.get('track_total') or e.get('track_count')) == wanted['track_total']]
        # An empty list is falsy, so the pool is unchanged when none matched.
        pool = sized or pool
    # Still several: narrow by the file's barcode or catalogue number, again keeping the pool if nothing matches (the trailing `or pool`).
    if len(pool) > 1 and (wanted.get('barcode') or wanted.get('catalog_number')):
        # Keep releases with the same barcode, or one of whose labels has the same catalogue number.
        pool = [e for e in pool if (wanted.get('barcode') and e.get('barcode') == str(wanted['barcode']))
                or (wanted.get('catalog_number') and identity(wanted['catalog_number']) in
                    {identity(label.get('catalog_number')) for label in e.get('labels') or []})] or pool
    # Exactly one edition fits: use it, with no note.
    if len(pool) == 1:
        # The single edition, no note.
        return pool[0], ''
    # Zero or several fit: write no edition-level facts, and say how many fit.
    return None, (f'edition not certain: {len(pool)} releases of this album fit' if pool
                  else 'edition not certain: no release of this album fits')


# Build the one-line description of a music candidate for a pick list. Pure.
def music_label(kind, candidate):
    """One line for a list: Title · Artist · Album (year, country, format) · MusicBrainz."""
    # Name list with a blank so [0] exists.
    names = candidate.get('names') or ['']
    # Artist list with a blank so [0] exists.
    artists = candidate.get('artists') or ['']
    # The first listed edition or release, or an empty one.
    first = (candidate.get('editions') or candidate.get('releases') or [{}])[0]
    # That release's title.
    album = first.get('title') or ''
    # Its first disc, for the format (CD, vinyl...).
    medium = (first.get('media') or [{}])[0]
    # Year, country and format, leaving out the ones that are missing.
    detail = ', '.join(part for part in (_year_of(first.get('date')) or candidate.get('year') or '',
                                         first.get('country') or '', medium.get('format') or '') if part)
    # Album with details in brackets, or just one of them.
    shown = f'{album} ({detail})' if album and detail else album or (f'({detail})' if detail else '')
    # Join title, artist, album and the provider name with a middle dot, skipping blanks.
    return ' · '.join(part for part in (names[0], artists[0], shown, PROVIDER_LABELS['musicbrainz']) if part)


# ---------------------------------------------------------------- putting the catalogs together (D-215)

# Which series a candidate belongs to: its series id, else its own id. Used to tell rival shows apart. Returns text.
def _series(candidate):
    # str() so numbers and text compare alike.
    return str(candidate.get('series') or candidate.get('id'))


# One catalog (Apple TV, TheTVDB, TMDB, IMDb, MusicBrainz) as the worker hands it to resolve(): functions to search and to apply a result. A plain holder, no logic.
class Provider:
    """What the worker gives resolve() for one catalog.

    find(name)  searches by name (through search_with_variants) and returns candidates
    find_id(text)  optional: candidates for a catalog link or id the person typed; None when the catalog cannot
    apply(record, candidate)  merges one candidate into the record
    """
    # key: the provider's short name (a key of PROVIDER_LABELS); find, apply, find_id: the functions described above.
    def __init__(self, key, find, apply, find_id=None):
        # Store the parts.
        self.key, self.find, self.apply, self.find_id = key, find, apply, find_id
        # The name shown to people, or the key when it has no label.
        self.name = PROVIDER_LABELS.get(key, key)


# One-line text for any candidate in a pick list or the Run Log. Pure; music is delegated to music_label.
def label(kind, candidate):
    """One line for a list: what it is called, its year and where it came from."""
    # Name list with a blank so [0] exists.
    names = candidate.get('names') or ['']
    # Music has its own layout.
    if kind in MUSIC_KINDS:
        # Delegate.
        return music_label(kind, candidate)
    # Episodes show the show name, year, season and episode numbers (S01E02 style, two digits), the episode title and the catalog.
    if kind == 'episode':
        # The year in brackets, or nothing.
        year = f' ({candidate["year"]})' if candidate.get('year') else ''
        # Season and episode default to 0 when unknown.
        return (f'{names[0]}{year} · S{candidate.get("season") or 0:02}E{candidate.get("episode") or 0:02}'
                f' · {candidate.get("title") or ""} · {PROVIDER_LABELS.get(candidate["provider"])}')
    # Films show the name, the year (or 'no year') and the catalog.
    return f'{names[0]} · {candidate.get("year") or "no year"} · {PROVIDER_LABELS.get(candidate["provider"])}'


# The result of resolve(): what was applied and why a file was held or skipped; the caller reads these fields.
class Outcome:
    """What resolve() did: which candidates it applied, and why a file was held or skipped."""
    # Start with nothing applied, held or skipped.
    def __init__(self):
        self.applied = []      # [(provider key, candidate)]
        self.held = None       # a plain reason when the file waits for review at the end
        self.skipped = None    # a plain reason when the person or the setting skipped the lookup
        self.skip_all = False  # the person chose 'Skip all uncertain files in this run'
        # Spare list for log lines; not written to in this file.
        self.log = []


# Merge one chosen candidate into the file's record through the provider. Returns True when applied; any expected error is reported through `note` and gives False, so a catalog fault cannot fail the job.
def _apply(provider, record, candidate, note):
    """Apply one entry; a failure (a network call to fetch details can fail) is logged and counts as not applied, so
    it never fails the job."""
    # A snapshot of the record before the apply, so a failure part-way can say honestly whether anything was already written (#435).
    before = copy.deepcopy(record)
    # Applying may fetch more details over the network, which can fail.
    try:
        # The provider changes `record` in place.
        provider.apply(record, candidate)
        # Applied.
        return True
    # Network, data-shape and lookup problems are expected here; anything else is a program fault and is allowed to stop the job.
    except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
        # A half-applied entry is undone: put the record back exactly as it was, so a failed entry never leaves a mix of values.
        if record != before and isinstance(record, dict):
            # Empty it and refill it from the snapshot (the same dictionary object, because callers hold it).
            record.clear()
            # Refill.
            record.update(before)
        # Say what happened without detail that could leak; "nothing used" only when the record is exactly as it was.
        if record == before:
            # Nothing was written.
            note(f'{provider.name}: the entry could not be applied ({type(error).__name__}); nothing from it was used.')
        # The record was already changed before the failure.
        else:
            # Say so, so the Run Log does not claim the record is untouched.
            note(f'{provider.name}: the entry could not be fully applied ({type(error).__name__}); some of its values were already in the record.')
        # Not applied.
        return False


# looks_like_id(text): True when typed text is a web link or a bare number, which the catalogs read as an id lookup (the same
# rules as library.tvdb_link_episode_id and library.search_apple: a link starts https:// and a number is all ASCII digits).
# A link pasted twice in a row still counts. Pure function.
def looks_like_id(text):
    # Spaces at the ends do not count.
    text = (text or '').strip()
    # A web link, or a number made only of the digits 0 to 9.
    return text.startswith('https://') or (text.isascii() and text.isdecimal())


# plain_name_default(tried): the text to pre-fill the 'Search for which name?' box with: the first searched name that is a
# plain name, never an earlier typed link or number (#491). Returns '' when there is none. Pure function.
def plain_name_default(tried):
    # The first entry that is a non-empty text and not an id or link.
    return next((name for name in tried if isinstance(name, str) and name.strip() and not looks_like_id(name)), '')


# The control flow of a catalog lookup (D-214, D-215, D-230). Steps: (1) search every provider and decide each one's answer with decide(); (2) if some catalog is unsure between different shows, do not apply a sure episode match from another silently; (3) apply the sure matches, the primary first in rank and applied last so its values win; (4) otherwise, according to `uncertain`, hold, skip, or ask the person up to `searches` times, who may pick, type a new name or id, skip, or skip all. Returns an Outcome. Never raises for catalog errors.
def resolve(kind, wanted, providers, uncertain, ask, note, record, searches=3):
    """Look the wanted episode or film up in every provider, apply the sure matches, and deal with doubt.

    uncertain: 'ask' (pause and call `ask`), 'hold' (record a reason and carry on) or 'skip'.
    ask(options, why, tried, levels) -> {'action': 'pick', 'candidate': c} | {'action': 'name' | 'id', 'text': t}
                               | {'action': 'skip'} | {'action': 'skip_all'}; None counts as skip.
    levels is parallel to options and display-only: 'sure', 'possible' or None (not ranked), never used to choose.
    note(text): one line for the Run Log.
    Every file is decided on its own (D-230): nothing is remembered from one file for another.
    Wrong data in a file is worse than a question, so nothing is applied unless it is sure or the person chose it."""
    # What will be returned.
    outcome = Outcome()
    # One (provider, status, chosen, options) per provider that answered.
    answers = []
    # Search each catalog in turn.
    for provider in providers:
        # A catalog lookup is a network call and may fail.
        try:
            # Episodes are looked up by show name; films and music by title.
            candidates = provider.find(wanted.get('show') if kind == 'episode' else wanted.get('title'))
        # The lookup failed: log it and carry on with the other catalogs.
        except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
            # Log that this catalog could not be searched.
            note(f'{provider.name}: lookup failed ({type(error).__name__}); continuing without it.')
            # Skip to the next catalog.
            continue
        # Sure, ask or none for this catalog (see decide()).
        status, chosen, options = decide(kind, wanted, candidates)
        # Remember it for the steps below.
        answers.append((provider, status, chosen, options))
        # Log the result in words, for the Run Log.
        if status == SURE:
            # Say which entry is sure.
            note(f'{provider.name}: sure match {chosen.get("id")} ({label(kind, chosen)}).')
        # Several close matches.
        elif status == 'ask':
            # Several close matches, which will be offered: log the first three, with a mark when there are more.
            note(f'{provider.name}: {len(options)} close matches: ' +
                 '; '.join(label(kind, option) for option in options[:3]) + (' …' if len(options) > 3 else ''))
        else:
            # No candidate at all from this catalog.
            note(f'{provider.name}: nothing found.')
    # The providers that gave a sure candidate, with that candidate.
    sure = [(p, c) for p, status, c, _ in answers if status == SURE]
    # Another catalog unsure between different shows stops a sure match from another one being applied silently:
    # the sure entry may be the wrong show (D-214).
    # Candidates from catalogs that are unsure between different series (more than one distinct series among their options).
    conflict = [c for _, status, _, opts in answers if status == 'ask' and len({_series(o) for o in opts}) > 1
                for c in opts]
    # A sure episode match is held back when another catalog doubts which show it is, because the sure one might be the wrong show.
    if sure and kind == 'episode' and conflict:
        # Log why.
        note('Another catalog is unsure between different shows, so the sure match is not applied without asking.')
        # Turn each sure answer into an 'ask' with that one candidate, and keep the other 'ask' and 'none' answers.
        answers = [(p, 'ask', None, [c]) for p, c in sure] + [a for a in answers if a[1] != SURE]
        # Nothing is applied silently.
        sure = []
    # There is at least one sure answer: apply.
    if sure:
        # The first provider's answer leads.
        primary = sure[0]
        # The entries that will be applied.
        keep = [primary]
        # Check the other sure answers against the primary one.
        for provider, candidate in sure[1:]:
            # For episodes, a different episode title means the catalogs disagree: leave that one out.
            if kind == 'episode' and identity(candidate.get('title')) != identity(primary[1].get('title')):
                # Log the omission.
                note(f'{provider.name}: its episode title differs from {primary[0].name}\'s, so it was left out.')
                # Go on to the next sure answer.
                continue
            # Agreeing entries are kept.
            keep.append((provider, candidate))
        # Apply in reverse so the primary is applied last and its values overwrite the others'.
        for provider, candidate in reversed(keep):    # the primary last, so its values win
            # A failed apply is logged by _apply; skip recording it.
            if not _apply(provider, record, candidate, note):
                # Skip this one, keep the others.
                continue
            # Record what was applied.
            outcome.applied.append((provider.key, candidate))
        # Every apply failed: say so, so the file is reported as skipped.
        if not outcome.applied:
            # The plain reason.
            outcome.skipped = 'the catalog entry could not be applied'
        # Done: the sure matches that could be applied are in outcome.applied.
        return outcome
    # Nothing sure anywhere: this is the doubtful case.
    # All the close matches from every catalog, to offer the person.
    options = [c for _, status, _, opts in answers if status == 'ask' for c in opts]
    # The reason in words: close matches, nothing found, or no catalog could be searched (every lookup failed).
    reason = (f'{len(options)} close matches and none sure' if options
              else 'nothing found' if answers else 'no catalog could be searched')
    # Log it.
    note(f'Not sure: {reason}.')
    # No catalog answered at all: skip, nothing to ask about.
    if not answers:
        # Record the reason.
        outcome.skipped = reason
        # Nothing to ask the person about.
        return outcome
    # The setting says to hold: record the reason so the file waits for review at the end of the run.
    if uncertain == 'hold':
        # Held, not skipped.
        outcome.held = reason
        # Held for review.
        return outcome
    # The setting says to skip: record the reason and move on.
    if uncertain == 'skip':
        # Skipped by the setting (reason as found above).
        outcome.skipped = reason
        # Skipped by the setting.
        return outcome
    # How well each first-round option fits the wanted name, for the question's badge only (display, never used to choose).
    levels = [level if level in (SURE, POSSIBLE) else None for _, level in rank_candidates(kind, wanted, options)]
    # Names already searched, shown to the person by `ask`.
    tried = [wanted.get('show') if kind == 'episode' else wanted.get('title')]
    # The person may search again up to `searches` times.
    for _ in range(searches):
        # Pause and ask: the answer is a dictionary with an 'action'.
        reply = ask(options, reason, tried, levels)
        # No reply counts as skip.
        action = (reply or {}).get('action', 'skip')
        # The person chose one of the candidates.
        if action == 'pick':
            # The chosen candidate.
            picked = reply['candidate']
            # The provider the candidate came from.
            owner = next(p for p in providers if p.key == picked['provider'])
            # Apply it; a failure ends this file as skipped.
            if not _apply(owner, record, picked, note):
                # The plain reason.
                outcome.skipped = 'the chosen catalog entry could not be applied'
                # The person's choice was applied.
                return outcome
            # Record the choice.
            outcome.applied.append((owner.key, picked))
            # Log who decided.
            note(f'{owner.name}: chosen by the person: {picked.get("id")}.')
            # Skipped by the person for the whole run.
            return outcome
        # The person wants every later uncertain file in this run skipped too.
        if action == 'skip_all':
            # The caller keeps this flag and stops asking.
            outcome.skip_all = True
            # The plain reason.
            outcome.skipped = 'the person chose to skip all uncertain files in this run'
            # Skipped by the person for this file.
            return outcome
        # Anything other than a new name or id (including 'skip') skips this file.
        if action not in ('name', 'id'):
            # The plain reason.
            outcome.skipped = 'the person skipped this file'
            # No entry was chosen: the file is skipped.
            return outcome
        # The name or id the person typed, without spaces.
        text = (reply.get('text') or '').strip()
        # A web link or a bare number typed into the NAME box is an id lookup, not a name search (#491).
        if action == 'name' and looks_like_id(text):
            # Same rules as the id box: the catalog's own id search.
            action = 'id'
        # Start the new list of options.
        options = []
        # A typed id or link has no ranking, so no badge is shown for its results.
        levels = None
        # Search every catalog again with the new text.
        for provider in providers:
            # Again a network call that may fail.
            try:
                # A typed id or link uses the catalog's own id search, where it has one.
                if action == 'id':
                    # Catalogs that cannot look up an id give None.
                    found = provider.find_id(text) if provider.find_id else None
                else:
                    # A typed name goes through the normal name search.
                    found = provider.find(text)
            # A catalog failed: log it and go on.
            except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
                # Log and go on.
                note(f'{provider.name}: lookup failed ({type(error).__name__}).')
                # Next catalog.
                continue
            # Add what was found (None counts as nothing).
            options.extend(found or [])
        # Remember the text, so the next question can list what was tried.
        tried.append(text)
        # For a typed name, rank the results again against that name.
        if action == 'name':
            # Ranked against the name the person typed, not the file's: they know what it is really called.
            # A copy of the wanted facts with the name replaced by the typed text.
            again = dict(wanted, **({'show': text} if kind == 'episode' else {'title': text}))
            # Level of each result against the typed name.
            ranked = rank_candidates(kind, again, options)
            # Sure ones first.
            winners = [c for c, level in ranked if level == SURE]
            # If none is sure, offer every one that is not ruled out.
            options = winners or [c for c, level in ranked if level != NO]
            # The badge of each kept option, in the same order (a sure result when only sure ones were kept).
            levels = [SURE] * len(options) if winners else [level for _, level in ranked if level != NO]
        # Log the search.
        note(f"Searched again with '{text}': {len(options)} entries.")
        # Wording for the next question or the final note.
        reason = 'the entered name or id' if options else 'nothing found for the entered name or id'
    # All searches used without a choice.
    outcome.skipped = 'no entry was chosen'
    # The result of the whole lookup.
    return outcome
