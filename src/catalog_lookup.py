# The rules for looking a film or an episode up in the catalogs on its own: the retry with ": ", what counts as a
# sure match and a possible one, and how the answers of several catalogs are put together (D-213 to D-216).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Pure Python: no dialogs, no network and no file access. The worker gives it adapters that do the searching.

A candidate is a plain dict, the same for every catalog:
    provider  'apple', 'tvdb', 'tmdb' or 'imdb'
    id        the catalog's own identifier (distinct entries have distinct ids)
    names     every name the entry's show or film goes by (name, original name, aliases)
    year      the show's first-air year or the film's release year, '' when the catalog does not say
    season, episode, title   for an episode: its numbers and its own title
    raw       what the adapter needs to apply the entry later (never looked at here)
"""
import re

SURE, POSSIBLE, NO = 'sure', 'possible', 'no'
PROVIDERS = ('apple', 'tvdb', 'tmdb', 'imdb')   # the fixed order of precedence: Apple's values win
PROVIDER_LABELS = {'apple': 'Apple TV', 'tvdb': 'TheTVDB', 'tmdb': 'TMDB', 'imdb': 'IMDb'}
UNCERTAIN_CHOICES = ('ask', 'hold', 'skip')
DASHES = re.compile(r'\s[-–—]\s')
TRAILING = re.compile(r'\s*\((?:\d{4}|[A-Za-z]{2,3})\)\s*$')

# THE THRESHOLDS, ALL IN ONE PLACE (D-214). A candidate that passes the sure test is scored; when several sure
# candidates are different entries, the best is still applied silently only if it leads the next by MARGIN points,
# otherwise the person is asked ("close matches"). Points: the name the entry is called (a name it is known by
# otherwise, an alias, scores a little less), a matching first-air or release year, and a matching episode title.
SCORE_NAME_PRIMARY = 100   # the entry's own name equals the wanted name
SCORE_NAME_ALIAS = 90      # an alias or original name equals it
SCORE_YEAR_EQUAL = 25      # the year the file gave equals the entry's
SCORE_TITLE_EQUAL = 15     # the episode title the file gave equals the entry's
SCORE_FIRST_RESULT = 15    # the catalog listed it first (catalogs list their best match first); alone this is below MARGIN
MARGIN = 20                # the lead needed over the next distinct sure entry to apply the best one silently


def identity(value):
    """Names compare equal when they differ only in case, accents, punctuation or '&' against 'and'."""
    if not isinstance(value, str):
        return ''
    import unicodedata
    text = unicodedata.normalize('NFKD', value.casefold().replace('&', 'and'))
    return re.sub(r'[\W_]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


def words(value):
    """The words of a name, for the looser match: leading 'the', a trailing (year) or (country) and punctuation go."""
    import unicodedata
    text = unicodedata.normalize('NFKD', str(value or '').casefold().replace('&', ' and '))
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r'\s*\((?:\d{4}|[a-z]{2,3})\)\s*$', '', text)
    tokens = re.findall(r'[^\W_]+', text)
    return tokens[1:] if tokens[:1] == ['the'] and len(tokens) > 1 else tokens


def name_matches(wanted, names, loose=False):
    """True when the wanted name equals one of the names; with loose, also when one holds the other as whole words."""
    wanted_id = identity(wanted)
    if not wanted_id:
        return False
    names = [name for name in names if identity(name)]
    if any(identity(name) == wanted_id for name in names):
        return True
    if not loose:
        return False
    mine = words(wanted)
    for name in names:
        theirs = words(name)
        if mine and theirs and (mine == theirs or _inside(mine, theirs) or _inside(theirs, mine)):
            return True
    return False


def _inside(small, big):
    return len(small) <= len(big) and any(big[i:i + len(small)] == small for i in range(len(big) - len(small) + 1))


# ---------------------------------------------------------------- the retry with ": " (D-213)

def search_name_variants(name):
    """The name, then (only if it has a spaced hyphen, en dash or em dash) the same name with each one made ': '.
    An unspaced hyphen (Spider-Man) is never touched, and ': ' is never turned back into ' - '."""
    if not isinstance(name, str):
        return []
    variants = [name]
    if DASHES.search(name):
        changed = DASHES.sub(': ', name).strip()
        if identity(changed) and changed != name:
            variants.append(changed)
    # The other normalisation tried before "not found" (D-213): a trailing "(2021)" or "(US)" the catalog's own
    # name may not carry. At most two retries, and never the reverse of any change.
    plain = TRAILING.sub('', variants[-1]).strip()
    if plain != variants[-1] and identity(plain):
        variants.append(plain)
    return variants


def search_with_variants(search, name, usable=None, note=None):
    """Run `search(name)` and, when it gives nothing usable and the name has a spaced dash, `search(variant)` once.
    EVERY catalog search goes through here, so a catalog added later gets the retry by calling this wrapper.

    usable: a function taking the results and returning True when at least one is a real candidate (Apple often
    returns unrelated shows, so 'any result' is not enough); the default is 'any result'.
    Returns (results, name_used). The retries are the ': ' form and the form without a trailing year or country.
    When no variant is usable, the first variant's results are returned unchanged so a
    person asked to choose still sees what the catalog said."""
    variants = search_name_variants(name)
    first = None
    for index, variant in enumerate(variants):
        results = search(variant)
        if first is None:
            first = results
        if usable(results) if usable else bool(results):
            if index and note:
                note(f"Searched '{variants[0]}' then '{variant}'.")
            return results, variant
    if len(variants) > 1 and note:
        note('Searched ' + ' then '.join(f"'{v}'" for v in variants) + ': nothing usable in any.')
    return (first if first is not None else []), (variants[0] if variants else name)


# ---------------------------------------------------------------- settings

def parse_settings(raw, configured=None):
    """The Settings → Catalogs choices sent by the app (a dict, or nothing for the standalone launcher).

    mode       'automatic' (default) or 'ask' (the provider question each time)
    uncertain  'ask' (default: pause and ask), 'hold' (carry on, ask at the end) or 'skip'
    episode / movie   the providers ticked; None means every configured one."""
    raw = raw if isinstance(raw, dict) else {}

    def chosen(key):
        value = raw.get(key)
        if not isinstance(value, list):
            return None
        return [name for name in PROVIDERS if name in value]
    mode = raw.get('mode') if raw.get('mode') in ('automatic', 'ask') else 'automatic'
    uncertain = raw.get('uncertain') if raw.get('uncertain') in UNCERTAIN_CHOICES else 'ask'
    return {'mode': mode, 'uncertain': uncertain, 'episode': chosen('episode'), 'movie': chosen('movie')}


# ---------------------------------------------------------------- what counts as sure and possible (D-214)

def rank_candidates(kind, wanted, candidates):
    """Return [(candidate, SURE | POSSIBLE | NO)] in the order given.

    Episode, sure: the show name equals the wanted one or one of the entry's other names; season and episode equal;
      the episode title equals when the file gave one; the show's first-air year equals when the file gave one; and
      exactly ONE distinct catalog id passes all of that (two shows called 'Ghosts' make both only possible).
    Episode, possible: season and episode equal and the show name matches after loosening ('The', '(year)', '(US)'
      ignored, or one name holds the other as whole words); or several entries are sure.
    Film, sure: the title equals, the year is known and equals the entry's, and exactly one distinct id. A film with
      no known year is never sure.
    Film, possible: an equal title with a year one off or none known, or a loosened title with the same year."""
    levels = []
    for candidate in candidates:
        names = candidate.get('names') or []
        if kind == 'episode':
            numbers = (candidate.get('season') == wanted.get('season') and candidate.get('episode') == wanted.get('episode'))
            same_name = name_matches(wanted.get('show'), names)
            title_ok = not wanted.get('title') or identity(wanted['title']) == identity(candidate.get('title'))
            year_ok = not wanted.get('year') or str(candidate.get('year') or '') == str(wanted['year'])
            if numbers and title_ok and candidate.get('remembered'):
                level = SURE      # a show already matched confidently: its other episodes need no new name test
            elif numbers and same_name and title_ok and year_ok:
                level = SURE
            elif numbers and name_matches(wanted.get('show'), names, loose=True):
                level = POSSIBLE
            else:
                level = NO
        else:
            year, theirs = str(wanted.get('year') or ''), str(candidate.get('year') or '')
            same_name = name_matches(wanted.get('title'), names)
            if same_name and year and theirs == year:
                level = SURE
            elif same_name and (not year or not theirs or _one_off(year, theirs)):
                level = POSSIBLE
            elif year and theirs == year and name_matches(wanted.get('title'), names, loose=True):
                level = POSSIBLE
            else:
                level = NO
        levels.append(level)
    sure_ids = {c.get('id') for c, level in zip(candidates, levels) if level == SURE}
    if len(sure_ids) > 1:
        # Several different entries pass: one far enough ahead is still sure; otherwise all are only possible.
        best = {}
        first = next(i for i, level in enumerate(levels) if level == SURE)
        for index, (candidate, level) in enumerate(zip(candidates, levels)):
            if level == SURE:
                best[candidate.get('id')] = max(best.get(candidate.get('id'), 0),
                                                score(kind, wanted, candidate) + (SCORE_FIRST_RESULT if index == first else 0))
        ordered = sorted(best.items(), key=lambda item: -item[1])
        if ordered[0][1] - ordered[1][1] >= MARGIN:
            winner = ordered[0][0]
            levels = [(SURE if c.get('id') == winner else POSSIBLE) if level == SURE else level
                      for c, level in zip(candidates, levels)]
        else:
            levels = [POSSIBLE if level == SURE else level for level in levels]
    return list(zip(candidates, levels))


def score(kind, wanted, candidate):
    """Points for one candidate (see the constants above); only compared between candidates that are sure."""
    names = candidate.get('names') or ['']
    wanted_name = wanted.get('show') if kind == 'episode' else wanted.get('title')
    points = SCORE_NAME_PRIMARY if identity(names[0]) == identity(wanted_name) else SCORE_NAME_ALIAS
    if wanted.get('year') and str(candidate.get('year') or '') == str(wanted['year']):
        points += SCORE_YEAR_EQUAL
    if kind == 'episode' and wanted.get('title') and identity(wanted['title']) == identity(candidate.get('title')):
        points += SCORE_TITLE_EQUAL
    return points


def _one_off(year, theirs):
    return year.isdigit() and theirs.isdigit() and abs(int(year) - int(theirs)) == 1


def decide(kind, wanted, candidates):
    """One catalog's answer: ('sure', candidate, []), ('ask', None, options best first) or ('none', None, [])."""
    ranked = rank_candidates(kind, wanted, candidates)
    sure = [c for c, level in ranked if level == SURE]
    if sure:
        if kind == 'episode' and not sure[0].get('remembered'):
            # A close entry of a DIFFERENT series whose words equal the wanted name once "(year)" or "(country)" is
            # taken off ("The Office" and "The Office (US)") makes the sure one doubtful: both are shown (D-214).
            mine = words(wanted.get('show'))
            rivals = [c for c, level in ranked if level == POSSIBLE and _series(c) != _series(sure[0])
                      and not name_matches(wanted.get('show'), c.get('names') or [])
                      and any(words(name) == mine for name in c.get('names') or [])]
            if rivals:
                return 'ask', None, sure[:1] + rivals
        return SURE, sure[0], []
    options = [c for c, level in ranked if level == POSSIBLE]
    return ('ask', None, options) if options else ('none', None, [])


# ---------------------------------------------------------------- putting the catalogs together (D-215)

def _series(candidate):
    return str(candidate.get('series') or candidate.get('id'))


class Provider:
    """What the worker gives resolve() for one catalog.

    find(name)  searches by name (through search_with_variants) and returns candidates
    find_id(text)  optional: candidates for a catalog link or id the person typed; None when the catalog cannot
    apply(record, candidate)  merges one candidate into the record
    """
    def __init__(self, key, find, apply, find_id=None):
        self.key, self.find, self.apply, self.find_id = key, find, apply, find_id
        self.name = PROVIDER_LABELS.get(key, key)


def label(kind, candidate):
    """One line for a list: what it is called, its year and where it came from."""
    names = candidate.get('names') or ['']
    if kind == 'episode':
        year = f' ({candidate["year"]})' if candidate.get('year') else ''
        return (f'{names[0]}{year} · S{candidate.get("season") or 0:02}E{candidate.get("episode") or 0:02}'
                f' · {candidate.get("title") or ""} · {PROVIDER_LABELS.get(candidate["provider"])}')
    return f'{names[0]} · {candidate.get("year") or "no year"} · {PROVIDER_LABELS.get(candidate["provider"])}'


class Outcome:
    """What resolve() did: which candidates it applied, and why a file was held or skipped."""
    def __init__(self):
        self.applied = []      # [(provider key, candidate)]
        self.held = None       # a plain reason when the file waits for review at the end
        self.skipped = None    # a plain reason when the person or the setting skipped the lookup
        self.skip_all = False  # the person chose 'Skip all uncertain files in this run'
        self.remember = {}     # {provider key: series id} of a confident show match, to reuse for its other episodes
        self.log = []


def _apply(provider, record, candidate, note):
    """Apply one entry; a failure (a network call to fetch details can fail) is logged and counts as not applied, so
    it never fails the job."""
    try:
        provider.apply(record, candidate)
        return True
    except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
        note(f'{provider.name}: the entry could not be applied ({type(error).__name__}); nothing from it was used.')
        return False


def resolve(kind, wanted, providers, uncertain, ask, note, record, searches=3, memory=None):
    """Look the wanted episode or film up in every provider, apply the sure matches, and deal with doubt.

    uncertain: 'ask' (pause and call `ask`), 'hold' (record a reason and carry on) or 'skip'.
    ask(options, why, tried) -> {'action': 'pick', 'candidate': c} | {'action': 'name' | 'id', 'text': t}
                               | {'action': 'skip'} | {'action': 'skip_all'}; None counts as skip.
    note(text): one line for the Run Log.
    memory: {provider key: series id} of a show already matched confidently in this run or session (episodes only);
    that catalog's candidates are limited to the remembered series, so the same show is never asked about twice.
    Wrong data in a file is worse than a question, so nothing is applied unless it is sure or the person chose it."""
    outcome = Outcome()
    answers = []
    for provider in providers:
        try:
            candidates = provider.find(wanted.get('show') if kind == 'episode' else wanted.get('title'))
        except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
            note(f'{provider.name}: lookup failed ({type(error).__name__}); continuing without it.')
            continue
        known = (memory or {}).get(provider.key)
        if kind == 'episode' and known:
            candidates = [dict(c, remembered=True) if c.get('series') and str(c['series']) == str(known) else c
                          for c in candidates if not c.get('series') or str(c['series']) == str(known)]
        status, chosen, options = decide(kind, wanted, candidates)
        answers.append((provider, status, chosen, options))
        if status == SURE:
            note(f'{provider.name}: sure match {chosen.get("id")} ({label(kind, chosen)}).')
        elif status == 'ask':
            note(f'{provider.name}: {len(options)} close matches: ' +
                 '; '.join(label(kind, option) for option in options[:3]) + (' …' if len(options) > 3 else ''))
        else:
            note(f'{provider.name}: nothing found.')
    sure = [(p, c) for p, status, c, _ in answers if status == SURE]
    # Another catalog unsure between different shows stops a sure match from another one being applied silently:
    # the sure entry may be the wrong show (D-214).
    conflict = [c for _, status, _, opts in answers if status == 'ask' and len({_series(o) for o in opts}) > 1
                for c in opts]
    if sure and kind == 'episode' and conflict:
        note('Another catalog is unsure between different shows, so the sure match is not applied without asking.')
        answers = [(p, 'ask', None, [c]) for p, c in sure] + [a for a in answers if a[1] != SURE]
        sure = []
    if sure:
        primary = sure[0]
        keep = [primary]
        for provider, candidate in sure[1:]:
            if kind == 'episode' and identity(candidate.get('title')) != identity(primary[1].get('title')):
                note(f'{provider.name}: its episode title differs from {primary[0].name}\'s, so it was left out.')
                continue
            keep.append((provider, candidate))
        for provider, candidate in reversed(keep):    # the primary last, so its values win
            if not _apply(provider, record, candidate, note):
                continue
            outcome.applied.append((provider.key, candidate))
            if kind == 'episode' and candidate.get('series'):
                outcome.remember[provider.key] = str(candidate['series'])
        if not outcome.applied:
            outcome.skipped = 'the catalog entry could not be applied'
        return outcome
    # Nothing sure anywhere: this is the doubtful case.
    options = [c for _, status, _, opts in answers if status == 'ask' for c in opts]
    reason = (f'{len(options)} close matches and none sure' if options
              else 'nothing found' if answers else 'no catalog could be searched')
    note(f'Not sure: {reason}.')
    if not answers:
        outcome.skipped = reason
        return outcome
    if uncertain == 'hold':
        outcome.held = reason
        return outcome
    if uncertain == 'skip':
        outcome.skipped = reason
        return outcome
    tried = [wanted.get('show') if kind == 'episode' else wanted.get('title')]
    for _ in range(searches):
        reply = ask(options, reason, tried)
        action = (reply or {}).get('action', 'skip')
        if action == 'pick':
            picked = reply['candidate']
            owner = next(p for p in providers if p.key == picked['provider'])
            if not _apply(owner, record, picked, note):
                outcome.skipped = 'the chosen catalog entry could not be applied'
                return outcome
            outcome.applied.append((owner.key, picked))
            if kind == 'episode' and picked.get('series'):
                outcome.remember[owner.key] = str(picked['series'])
            note(f'{owner.name}: chosen by the person: {picked.get("id")}.')
            return outcome
        if action == 'skip_all':
            outcome.skip_all = True
            outcome.skipped = 'the person chose to skip all uncertain files in this run'
            return outcome
        if action not in ('name', 'id'):
            outcome.skipped = 'the person skipped this file'
            return outcome
        text = (reply.get('text') or '').strip()
        options = []
        for provider in providers:
            try:
                if action == 'id':
                    found = provider.find_id(text) if provider.find_id else None
                else:
                    found = provider.find(text)
            except (OSError, ValueError, TypeError, KeyError, LookupError) as error:
                note(f'{provider.name}: lookup failed ({type(error).__name__}).')
                continue
            options.extend(found or [])
        tried.append(text)
        if action == 'name':
            # Ranked against the name the person typed, not the file's: they know what it is really called.
            again = dict(wanted, **({'show': text} if kind == 'episode' else {'title': text}))
            ranked = rank_candidates(kind, again, options)
            winners = [c for c, level in ranked if level == SURE]
            options = winners or [c for c, level in ranked if level != NO]
        note(f"Searched again with '{text}': {len(options)} entries.")
        reason = 'the entered name or id' if options else 'nothing found for the entered name or id'
    outcome.skipped = 'no entry was chosen'
    return outcome
