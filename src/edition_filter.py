# Generate Edition from Chapter Filter: picks chapters by rules and builds an ordered chapter set from them.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Build an ordered chapter set (for example "Songs Only") from the chapters of an existing set (#392; D-239, D-240).

The person writes rules (name contains the note symbol, skip type is "opening credits", depth at most 1, ...), picks
how nested matches are treated, and may force single chapters in or out. This module turns that into:

    {'edition': the new ordered edition (or None when something blocks it),
     'preview': {'rows': [...], 'notAdded': [...], 'leftOut': [...], 'totals': {...}, 'merged': [...]},
     'problems': [the problem dictionaries of chapters.check / ordered_editions.ordered_problems]}

It changes nothing: the document passed in is not modified, nothing is written, and the app adds the set only when the
person presses Add. It is pure Python 3.9 and uses exact whole nanoseconds everywhere (no float), so the totals can
be compared with what the saved file plays. The worker job `--generate-edition` (chapter_files.generate_job) calls
`generate`; the shape of a request is described at `generate` and the built-in presets are in `builtin_presets`.

How it decides (all of it is a setting with a safe default, D-239):
    1. Rules: groups "all" (and), "any" (or) and "not" (none of its items), holding conditions.
    2. Overrides: a chapter UID forced "include" (counts as matched) or "exclude" (it and everything inside it is
       left out, whatever the rules say).
    3. Strategy: "outermost" (default; a match with no matching parent plays its whole range once), "innermost"
       (only matches with no match inside them play), and the option cutInner for "outermost" (cut the parts of a kept
       chapter that do not match and hold no match).
    4. Missing ends: refused with the chapter's name, unless the person agrees to worked-out ends (next chapter at the
       same level, else the parent's end, else the exact end of the file).
    5. Merge: ranges of the file that overlap become one range (a stretch of the file never plays twice by accident);
       ranges that only touch stay separate chapters.
    6. A flat set with fresh random UIDs, explicit ends, the ordered flag, not default unless asked (D-240).
"""
# copy makes the new chapters independent of the source chapters.
import copy
# re is Python's regular-expression module; the worker uses it for the "matches a pattern" rule.
import re
# unicodedata normalises text to NFC so that "e" + accent and the single accented letter compare equal.
import unicodedata

# The chapter model (UIDs, names, helpers) and the ordered-edition engine (playback checks and ranges).
import chapters
# ordered_editions finds the ranges of an ordered set and checks that it plays correctly; its checks are reused for the new set.
import ordered_editions

# A regular expression longer than this is refused (the plan for #392, section 4.3).
MAX_PATTERN = 200
# A rule tree with more conditions than this is refused (a guard, not a design limit people reach).
MAX_RULE_NODES = 200
# Groups nested deeper than this are refused.
MAX_RULE_DEPTH = 8
# The note symbols of the built-in preset: U+266B always, and these two when the option is on.
SONG_SYMBOL = '♫'
# The extra note symbols are matched only when the person turns that option on.
EXTRA_SONG_SYMBOLS = ('♪', '\U0001f3b5')
# The strategies a request may name.
STRATEGIES = ('outermost', 'innermost')
# The name the new set gets when the request gives none.
DEFAULT_NAME = [{'name': 'Songs Only', 'language': 'en'}]


def builtin_presets(extra_symbols=False):
    """The built-in preset "Songs" as the request fragment the sheet and the worker both read.

    The rule matches a name containing U+266B in any language. With `extra_symbols` it also matches U+266A and
    U+1F3B5 (off by default, D-239). Strategy "outermost", inner parts kept. Returns a new dictionary each call, so a
    caller may change it freely. Presets are stored in the app's settings as exactly this JSON shape."""
    # One "name contains" condition per symbol, all joined by "any" (or).
    symbols = (SONG_SYMBOL, *(EXTRA_SONG_SYMBOLS if extra_symbols else ()))
    # The rule tree: any of the symbols in any language, not case-sensitive (symbols have no case anyway).
    rules = {'op': 'any', 'items': [{'kind': 'name', 'op': 'contains', 'text': symbol} for symbol in symbols]}
    # The preset: a name for the menu, the rules, and the two strategy settings.
    return {'songs': {'title': 'Songs', 'rules': rules, 'strategy': 'outermost', 'cutInner': False}}


# ---------------------------------------------------------------- reading the rules

# Text normalised to Unicode NFC form. Input: any value (turned into text with str). Output: the NFC text, so that a name typed with a
# combining accent compares equal to the same name stored as one composed character.
def _normal(text):
    # NFC normalisation, so that visually equal text compares equal whatever way it was typed or stored.
    return unicodedata.normalize('NFC', str(text))


# Checks that a rule value is a whole number. Inputs: the value and a short description used in the message. Output: the same value.
# Raises ValueError with a plain sentence (the app shows it) for anything else, including True/False.
def _whole(value, what):
    # A whole number of nanoseconds or a count; bool is an int subclass in Python, so it is refused by name.
    if isinstance(value, bool) or not isinstance(value, int):
        # A plain sentence, because the app shows it.
        raise ValueError(f'{what} must be a whole number.')
    # The same number back.
    return value


def skip_type(chapter):
    """The chapter's ChapterSkipType (0 to 7) read from its kept extra XML, or 0 (no skipping) when it has none."""
    # The model keeps unknown XML elements as text in 'extra' (chapters.KNOWN_ATOM leaves ChapterSkipType out).
    for text in chapter.get('extra', []):
        # The element holds one whole decimal number.
        found = re.search(r'<ChapterSkipType>\s*(\d+)\s*</ChapterSkipType>', str(text))
        # The first one found is the value.
        if found:
            # int() on digits cannot fail.
            return int(found.group(1))
    # No element means "no skipping" (the element list default).
    return 0


# The languages a name rule looks at. Input: the condition dictionary. Output: None (any language) or the list of chosen language tags.
# Raises ValueError when the list is not made of text.
def _languages(condition):
    # The languages a name rule looks at: None means every language; otherwise the chosen BCP 47 tags.
    chosen = condition.get('languages')
    # A missing or empty list means any language.
    if not chosen:
        # None is "no restriction".
        return None
    # Only lists of text are valid.
    if not isinstance(chosen, list) or not all(isinstance(tag, str) for tag in chosen):
        # Refuse anything else in plain words.
        raise ValueError('The languages of a name rule must be a list of language tags.')
    # Keep the tags as lower-case text for comparison.
    return [tag.casefold() for tag in chosen]


# The texts of a chapter's names that a name rule should test. Inputs: the chapter dictionary and the language tags (None for all).
# Output: a list of NFC texts; a language matches by exact tag or by its primary language (for example en matches en-GB).
def _name_texts(chapter, languages):
    # Every name of the chapter, in NFC, that is in one of the chosen languages (all names when none are chosen).
    return [_normal(entry.get('name', '')) for entry in chapter.get('names', [])
            if languages is None or any(str(entry.get('language', 'und')).casefold() == tag
                                        or chapters.primary(entry.get('language', 'und')) == chapters.primary(tag)
                                        for tag in languages)]


def _name_test(condition):
    """A function (chapter) -> bool for a name rule. Refuses an unknown operation or an over-long or bad pattern."""
    # What kind of text test it is.
    operation = condition.get('op')
    # The text to look for, in NFC.
    text = _normal(condition.get('text', ''))
    # Whether capitals matter; the default is that they do not.
    sensitive = bool(condition.get('caseSensitive', False))
    # The languages to look at.
    languages = _languages(condition)
    # A regular expression is compiled once, here, so that a bad pattern is refused before any chapter is tried.
    pattern = None
    # Only the regex operation needs a compiled pattern.
    if operation == 'regex':
        # A long pattern is refused (the plan caps it at 200 characters).
        if len(text) > MAX_PATTERN:
            # Say the limit, so the person can shorten it.
            raise ValueError(f'A pattern can be up to {MAX_PATTERN} characters long.')
        # re.compile raises re.error for a pattern that is not valid; the message is shown as plain text.
        try:
            # IGNORECASE unless the person asked for case to matter.
            pattern = re.compile(text, 0 if sensitive else re.IGNORECASE)
        # The pattern text is not a valid regular expression.
        except re.error as error:
            # Plain words with Python's own reason.
            raise ValueError(f'The pattern is not valid: {error}.') from None
    # The other operations compare plain text; fold case unless case matters.
    fold = (lambda value: value) if sensitive else (lambda value: value.casefold())
    # The text to look for, folded the same way as the names.
    needle = fold(text)
    # Each operation as a test on one name.
    tests = {'contains': lambda name: needle in fold(name),
             'startsWith': lambda name: fold(name).startswith(needle),
             'endsWith': lambda name: fold(name).endswith(needle),
             'equals': lambda name: fold(name) == needle,
             'regex': lambda name: pattern.search(name) is not None if pattern else False}
    # "does not contain" is "no name contains it", so it is built from the "contains" test.
    if operation == 'notContains':
        # True when none of the chapter's names (in the chosen languages) holds the text.
        return lambda chapter, depth: not any(tests['contains'](name) for name in _name_texts(chapter, languages))
    # An operation this module does not know is refused.
    if operation not in tests:
        # Name the operation so the request can be corrected.
        raise ValueError(f'The name rule "{operation}" is not known.')
    # True when any name in the chosen languages passes the test.
    test = tests[operation]
    # The finished predicate; depth is passed to every predicate but a name rule does not use it.
    return lambda chapter, depth: any(test(name) for name in _name_texts(chapter, languages))


# Builds a number comparison for skip type, depth or length rules. Inputs: the condition dictionary, a word for messages and a function that
# reads the number from a chapter. Output: a predicate. Raises ValueError for an operation that is not offered or a value that is not whole.
def _number_test(condition, what, read):
    # A comparison of a number read from the chapter with the rule's value: used for skip type, depth and length.
    value = _whole(condition.get('value'), f'The {what} in a rule')
    # The operation chosen.
    operation = condition.get('op')
    # The supported comparisons.
    compare = {'is': lambda found: found == value, 'isNot': lambda found: found != value,
               'atMost': lambda found: found <= value, 'atLeast': lambda found: found >= value}
    # Refuse an operation that is not offered.
    if operation not in compare:
        # Name it for the person.
        raise ValueError(f'The {what} rule "{operation}" is not known.')
    # The predicate: a chapter whose number is unknown (read gives None, such as a missing end) never matches.
    return lambda chapter, depth: (lambda found: found is not None and compare[operation](found))(read(chapter, depth))


# Turns one condition dictionary into a predicate function (chapter, depth) -> True/False. Input: the condition (its 'kind' picks the builder).
# Raises ValueError for a rule kind this version does not know (or for bad values inside a rule). Pure function: reads nothing outside its arguments.
def _condition(condition):
    # Turn one condition dictionary into a predicate function (chapter, depth) -> bool.
    kind = condition.get('kind')
    # Name tests have their own builder.
    if kind == 'name':
        # Text operations and the regular expression.
        return _name_test(condition)
    # Skip type: 0 to 7 in the Matroska element list.
    if kind == 'skipType':
        # The number comes from the chapter's kept XML.
        return _number_test(condition, 'skip type', lambda chapter, depth: skip_type(chapter))
    # Depth: 1 is a top-level chapter.
    if kind == 'depth':
        # The depth is passed in by the walker.
        return _number_test(condition, 'depth', lambda chapter, depth: depth)
    # Length: end minus start, unknown when the chapter has no end.
    if kind == 'length':
        # Nanoseconds, exact.
        return _number_test(condition, 'length', lambda chapter, depth:
                            None if chapter.get('end') is None else chapter['end'] - chapter['start'])
    # Hidden or enabled flags: compare with the wanted truth value.
    if kind in ('hidden', 'enabled'):
        # The wanted value; default is True ("is hidden", "is enabled").
        wanted = bool(condition.get('value', True))
        # Hidden defaults to False and enabled to True in the model.
        default = kind == 'enabled'
        # The predicate.
        return lambda chapter, depth: bool(chapter.get(kind, default)) == wanted
    # Start inside a time range: from (included) up to (excluded), either may be missing.
    if kind == 'start':
        # Exact nanosecond limits; None means no limit on that side.
        low = None if condition.get('from') is None else _whole(condition['from'], 'The start limit')
        # Same for the upper limit.
        high = None if condition.get('to') is None else _whole(condition['to'], 'The start limit')
        # The predicate: the end is excluded, as in Matroska.
        return lambda chapter, depth: (low is None or chapter['start'] >= low) and (high is None or chapter['start'] < high)
    # Anything else is not a rule this version knows.
    raise ValueError(f'The rule "{kind}" is not known.')


def compile_rules(rules, _counter=None, _depth=1):
    """A predicate `(chapter, depth) -> bool` from a rule tree (the JSON of a request or a preset).

    A group is {'op': 'all' | 'any' | 'not', 'items': [...]}: "all" is and (true when every item is), "any" is or, and
    "not" is true when none of its items is true. Anything else is a condition (see `_condition`; kinds: name,
    skipType, depth, length, hidden, enabled, start). Raises ValueError, in plain words, for a missing tree, an unknown
    kind, a bad pattern, a number that is not whole, more than 200 conditions or groups deeper than 8."""
    # The count of nodes seen so far, shared by the recursive calls.
    counter = _counter if _counter is not None else [0]
    # A rule must be a dictionary.
    if not isinstance(rules, dict):
        # Plain words: this is what the sheet shows when no rule was added.
        raise ValueError('Add at least one rule.')
    # Count this node and refuse a tree that is far too large.
    counter[0] += 1
    # The guard.
    if counter[0] > MAX_RULE_NODES:
        # Say the limit.
        raise ValueError(f'There can be up to {MAX_RULE_NODES} rules.')
    # A node with 'items' and a group operation is a group.
    if rules.get('op') in ('all', 'any', 'not') and 'kind' not in rules:
        # Groups nested too deeply are refused.
        if _depth > MAX_RULE_DEPTH:
            # Say the limit.
            raise ValueError(f'Groups can be nested up to {MAX_RULE_DEPTH} levels deep.')
        # The items must be a list.
        items = rules.get('items', [])
        # Refuse anything else.
        if not isinstance(items, list):
            # Plain words.
            raise ValueError('The items of a rule group must be a list.')
        # Compile every item first, so a bad one is refused even when an earlier one would decide the result.
        parts = [compile_rules(item, counter, _depth + 1) for item in items]
        # "all": every item must be true (an empty group is true, as in logic).
        if rules['op'] == 'all':
            # all() stops at the first false.
            return lambda chapter, depth: all(part(chapter, depth) for part in parts)
        # "any": at least one item must be true (an empty group is false).
        if rules['op'] == 'any':
            # any() stops at the first true.
            return lambda chapter, depth: any(part(chapter, depth) for part in parts)
        # "not": true when none of the items is true (for one item, its plain opposite).
        return lambda chapter, depth: not any(part(chapter, depth) for part in parts)
    # Otherwise it is one condition.
    return _condition(rules)


# ---------------------------------------------------------------- the chapters of the source set

class _Node:
    """One source chapter with what the generator works out about it (not part of the model or the JSON)."""
    # __slots__ keeps a document with many chapters light on memory.
    __slots__ = ('path', 'chapter', 'depth', 'parent', 'siblings', 'children', 'matched', 'forced', 'excluded', 'dead')

    # Creates the node for one chapter. Inputs: its position path, the chapter dictionary, the parent node (None at the top) and the list of
    # sibling chapters. The flags matched, forced, excluded and dead start false and are set later by the filter.
    def __init__(self, path, chapter, parent, siblings):
        # The position path (as chapters.walk gives it) and the chapter dictionary itself.
        self.path, self.chapter = tuple(path), chapter
        # Depth 1 is a top-level chapter.
        self.depth = len(self.path)
        # The node of the parent chapter (None at the top) and the sibling chapters at this level.
        self.parent, self.siblings = parent, siblings
        # The nodes of the nested chapters, filled in while building.
        self.children = []
        # matched: the rules (or an include override) selected it; forced: the include override did;
        # excluded: the exclude override named this chapter; dead: it or an ancestor is excluded.
        self.matched = self.forced = self.excluded = self.dead = False


# Builds the tree of nodes for one level of chapters and, recursively, the levels below. Inputs: the chapter list, the parent node and the
# position path so far. Output: the list of nodes for this level. No side effects on the chapters themselves.
def _build_nodes(chapter_list, parent=None, base=()):
    # Build the nodes of one level and, recursively, the levels below it; returns the nodes of this level.
    level = []
    # Walk this level in stored order; enumerate gives the position that makes up the path.
    for position, chapter in enumerate(chapter_list):
        # A node for the chapter, remembering where it sits.
        node = _Node((*base, position), chapter, parent, chapter_list)
        # Its nested chapters become its child nodes.
        node.children = _build_nodes(chapter.get('children', []), node, node.path)
        # Add it to this level.
        level.append(node)
    # The nodes of this level.
    return level


# Yields every node, parents before children, in stored order (a generator that recurses with yield from). Input: a list of nodes.
def _flatten(nodes):
    # Every node, parents before their children, in stored order.
    for node in nodes:
        # This node first.
        yield node
        # Then everything inside it.
        yield from _flatten(node.children)


# A short name for messages. Input: a node. Output: the chapter's first name, else 'Chapter 2.1' built from its position path.
def _label(node):
    # A short name for messages: the first name the chapter has, or its position when it has none.
    name = next((entry.get('name') for entry in node.chapter.get('names', []) if entry.get('name')), '')
    # "Chapter 4.1" style numbers help when two chapters share a name.
    return name or 'Chapter ' + '.'.join(str(position + 1) for position in node.path)


# True when the node or anything inside it is a match that is not excluded. Input: a node. Recurses through the children.
def _has_match(node):
    # True when this node or anything inside it is matched and not dead (a match that can still play).
    return not node.dead and (node.matched or any(_has_match(child) for child in node.children))


# ---------------------------------------------------------------- choosing the chapters

def _select(nodes, strategy):
    """(selected nodes, not-added list) for a strategy. Dead (excluded) subtrees are skipped altogether.

    "outermost": a matched node is selected and nothing inside it is looked at again; matched nodes inside it are
    listed as not added. "innermost": a matched node with a matched node inside it is skipped and only the innermost
    matches are selected. Nodes are visited in stored order, so the result is in stored order too."""
    # The nodes that will play, and the matches that were found but not added (each with the reason).
    selected, skipped = [], []

    # Handles matches inside a chapter that is already selected: each is recorded as not added. Inputs: the node whose children to look at and
    # the selected chapter that owns them. Appends to `skipped` in the enclosing function.
    def inside(node, owner):
        # Matches inside an already selected chapter: record why each was not added, then do not descend further
        # than needed (every matched descendant is listed once).
        for child in node.children:
            # An excluded subtree is a deliberate leave-out, not a "not added".
            if child.dead:
                # Nothing to say about it.
                continue
            # A matched chapter inside the kept one is not added again (the Brighter Day rule).
            if child.matched:
                # The reason names the chapter that already plays it.
                skipped.append({'path': list(child.path), 'name': _label(child),
                                'reason': f'inside {_label(owner)}, already playing'})
            # Look deeper, because a matched chapter can sit under an unmatched one.
            inside(child, owner)

    # Strategy 'outermost': selects a matching chapter whole and does not select anything inside it; descends into non-matching ones.
    # Input: a list of nodes for one level. Appends to the enclosing `selected` and `skipped` lists.
    def outermost(level):
        # Go through one level: select matches, descend into non-matches.
        for node in level:
            # Excluded chapters and everything inside them are skipped.
            if node.dead:
                # Not selected, and not reported as a "not added".
                continue
            # A match plays whole, and what is inside it is not added again.
            if node.matched:
                # Keep it.
                selected.append(node)
                # Note the matched chapters inside it.
                inside(node, node)
            # No match: a match may still sit inside it, so look at its children.
            else:
                # Recurse into the next level.
                outermost(node.children)

    # Strategy 'innermost': a matching chapter that has a match inside it hands over to the inner one. Input: a list of nodes for one level.
    # Appends to the enclosing `selected` list, and to `skipped` for an outer match that is passed over.
    def innermost(level):
        # Go through one level: a match with a match inside it hands over to the inner one.
        for node in level:
            # Excluded chapters and everything inside them are skipped.
            if node.dead:
                # Nothing from this subtree.
                continue
            # Does a match sit inside this chapter (below it, not counting itself)?
            inner = any(_has_match(child) for child in node.children)
            # A match with nothing matched inside it is an innermost match.
            if node.matched and not inner:
                # Keep it.
                selected.append(node)
            # A chapter with a match inside is passed over; the inner match is chosen in the call below.
            elif node.matched and inner:
                # Say why the outer one is not played whole.
                skipped.append({'path': list(node.path), 'name': _label(node),
                                'reason': 'a chapter inside it matches, and the inner chapter is used instead'})
            # Look at the next level down.
            innermost(node.children)

    # Run the chosen strategy over the top level.
    (innermost if strategy == 'innermost' else outermost)(nodes)
    # Selected chapters and the not-added list.
    return selected, skipped


def _end_for(node, duration, allowed):
    """(end, how) for a selected chapter: its own end, or a worked-out one when `allowed`, or (None, why) when refused.

    Worked-out order (D-239): the start of the next chapter at the same level in file time; else the parent's end;
    else the exact end of the file. The result must be after the start, otherwise it is refused."""
    # The chapter's own end is always used when it has one.
    if node.chapter.get('end') is not None:
        # Exact integer, unchanged.
        return node.chapter['end'], None
    # Without the person's agreement a missing end is refused.
    if not allowed:
        # The caller names the chapter in the message.
        return None, 'has no end time'
    # The start of the chapter, for comparing.
    start = node.chapter['start']
    # Starts of the siblings that begin later: the nearest one is where this chapter stops.
    later = [other['start'] for other in node.siblings if other is not node.chapter and other['start'] > start]
    # 1. the next chapter at the same level.
    if later:
        # min gives the nearest later start.
        return min(later), 'next chapter'
    # 2. the parent's end, when the parent has one.
    if node.parent is not None and node.parent.chapter.get('end') is not None:
        # The parent's end.
        return node.parent.chapter['end'], 'parent end'
    # 3. the exact end of the file, when it is known.
    if duration is not None and duration > start:
        # Exact nanoseconds from mkvmerge -J (F5).
        return duration, 'end of the file'
    # Nothing to work an end out from.
    return None, 'has no end time and none could be worked out'


# Subtracts ranges from a range. Inputs: start and end (the range [start, end)) and a list of cuts (low, high) in any order.
# Output: the list of remaining (start, end) parts, in order, with empty parts left out. Exact integer arithmetic.
def _subtract(start, end, cuts):
    # The parts of [start, end) that remain after removing every [a, b) in cuts (cuts need not be sorted or inside).
    parts, cursor = [], start
    # Walk the cuts in order of their start; merging is implicit because the cursor only moves forward.
    for low, high in sorted(cuts):
        # A cut that ends before the cursor, or starts after the end, changes nothing.
        if high <= cursor or low >= end:
            # Next cut.
            continue
        # The stretch before the cut stays, when there is one.
        if low > cursor:
            # Keep [cursor, low).
            parts.append((cursor, low))
        # Move past the cut.
        cursor = max(cursor, high)
    # The stretch after the last cut stays.
    if cursor < end:
        # Keep [cursor, end).
        parts.append((cursor, end))
    # The pieces that are left, in time order.
    return parts


# Finds the ranges to cut out of a kept chapter. Inputs: the node, the file duration and the allowed set used to find a chapter's end.
# Output: a list of (start, end) ranges: nested chapters that hold no match, and excluded ones.
def _cuts(node, duration, allowed):
    # The ranges to cut out of a kept chapter: nested chapters that do not match and hold no match, and excluded ones.
    found = []
    # Look at each nested chapter.
    for child in node.children:
        # A nested chapter with an end gives a cut range; one without an end cannot be cut.
        end, _how = _end_for(child, duration, allowed)
        # An excluded subtree is cut out whole.
        if child.dead:
            # Only when its range is known.
            if end is not None:
                # Its whole range goes.
                found.append((child.chapter['start'], end))
        # A matched nested chapter stays (it is part of what plays).
        elif child.matched:
            # Nothing to cut here.
            continue
        # No match in it or below: cut it out whole.
        elif not _has_match(child):
            # Only when its range is known.
            if end is not None:
                # Its whole range goes.
                found.append((child.chapter['start'], end))
        # An unmatched chapter that holds a match stays, but its own unmatched parts are cut in turn.
        else:
            # Recurse into it.
            found.extend(_cuts(child, duration, allowed))
    # The ranges to remove.
    return found


# ---------------------------------------------------------------- building the result

# The extra XML lines that keep a chapter's skip type in the new set. Input: a chapter dictionary. Output: a list with one
# <ChapterSkipType> text, or an empty list for type 0 (the default).
def _skip_extra(chapter):
    # The ChapterSkipType element to copy to the new chapter, as the model keeps unknown XML (text); nothing for 0.
    value = skip_type(chapter)
    # Only a real skip type is written (0 is the default and is left out, as MKVToolNix does).
    return [f'<ChapterSkipType>{value}</ChapterSkipType>'] if value else []


# Checks and copies the names for the new set. Input: None or a list of {'name', 'language'} dictionaries. Output: a list (a copy).
# None gives the default name. Raises ValueError for anything that is not such a list.
def _check_names(names):
    # The new set's names: a list of {'name', 'language'}; none given uses the default "Songs Only".
    if names is None:
        # A copy, so the shared default is never changed.
        return copy.deepcopy(DEFAULT_NAME)
    # Must be a list of entries with text names.
    if not isinstance(names, list) or not all(isinstance(entry, dict) and isinstance(entry.get('name', ''), str)
                                              for entry in names):
        # Plain words.
        raise ValueError('The names of the new chapter set are not in the expected form.')
    # Keep only entries with text; the language defaults to "und" (undetermined).
    return [{'name': entry['name'], 'language': entry.get('language') or 'und'} for entry in names if entry['name']]


# Converts the per-chapter overrides sent as JSON into a dictionary keyed by whole-number UIDs. Input: the raw dictionary or None.
# Output: {uid: value}. Raises ValueError for a UID or value that is not valid.
def _overrides(raw):
    # Overrides arrive as JSON, so UID keys are text; turn them into whole numbers and check the two values.
    result = {}
    # None or missing means no overrides.
    for key, value in (raw or {}).items():
        # A UID must be a whole number.
        try:
            # int() accepts the text key of a JSON object, for example '12345'.
            uid = int(key)
        # The key is not a whole number.
        except (TypeError, ValueError):
            # Plain words.
            raise ValueError('An override names a chapter by its whole-number UID.') from None
        # Only these two choices exist.
        if value not in ('include', 'exclude'):
            # Plain words.
            raise ValueError('An override must be "include" or "exclude".')
        # Remember it.
        result[uid] = value
    # UID -> choice.
    return result


# Picks which set of chapters to filter. Inputs: the chapter document and the request. Output: the index of the set: the one the request
# names, else the default set, else the first. Raises ValueError when there are no sets.
def _source_index(document, request):
    # Which set to take chapters from: the one named in the request, else the default set, else the first.
    editions = document['editions']
    # An empty document has nothing to filter.
    if not editions:
        # Plain words.
        raise ValueError('There are no chapters to make a set from.')
    # The request may name a set by its position.
    if request.get('source') is not None:
        # Must be a position that exists.
        number = _whole(request['source'], 'The source chapter set')
        # Refuse a position outside the list.
        if not 0 <= number < len(editions):
            # Plain words.
            raise ValueError('That chapter set does not exist.')
        # The named set.
        return number
    # Otherwise the first set marked default, or the first set.
    return next((position for position, edition in enumerate(editions) if edition.get('default')), 0)


def generate(document, request, duration=None, tag_targets=(), rng=None):
    """Build the ordered edition for a request. Returns {'edition', 'preview', 'problems'}; changes nothing.

    document: the chapter document (not modified). request keys (all optional but 'rules'):
      'rules'        the rule tree (see compile_rules)
      'source'       position of the set to take chapters from (default: the default set, else the first)
      'strategy'     'outermost' (default) or 'innermost'
      'cutInner'     true to cut unmatched inner parts out of a kept chapter ('outermost' only)
      'overrides'    {chapter UID: 'include' | 'exclude'}
      'workedOutEnds' true when the person agreed to ends being worked out
      'order'        a list of source chapter UIDs: those chapters come first, in this order (the preview's drag order)
      'names'        the new set's names, [{'name', 'language'}] (default "Songs Only", en)
      'default'      true to make the new set the default set (off by default)
    duration: the exact length of the file in nanoseconds (None if unknown). tag_targets: UIDs that tags point at,
    which no new UID may take. rng: a random source for the UIDs (tests only).
    Raises ValueError (plain words) for a request that cannot be read. When a chosen chapter has no end and worked-out
    ends were not agreed, 'edition' is None and an error problem names the chapter."""
    # A request is a dictionary.
    if not isinstance(request, dict):
        # Plain words.
        raise ValueError('The request is not in the expected form.')
    # The strategy; refuse a name that is not offered.
    strategy = request.get('strategy', 'outermost')
    # Only the two known strategies.
    if strategy not in STRATEGIES:
        # Plain words.
        raise ValueError('The strategy must be outermost or innermost.')
    # The rules become one predicate; a bad rule is refused here, before any chapter is looked at.
    predicate = compile_rules(request.get('rules'))
    # Overrides as {int UID: choice}.
    overrides = _overrides(request.get('overrides'))
    # The new set's names, checked.
    names = _check_names(request.get('names'))
    # Whether a missing end may be worked out.
    allowed = bool(request.get('workedOutEnds', False))
    # The set to read; the document is never changed.
    source = document['editions'][_source_index(document, request)]
    # The nodes of the source set, and the same nodes in one flat list for loops.
    top = _build_nodes(source['chapters'])
    # Every node, parents first.
    everything = list(_flatten(top))
    # Decide matched / excluded for every node, then mark everything under an excluded chapter as dead.
    for node in everything:
        # The override for this chapter's UID, if any.
        choice = overrides.get(node.chapter.get('uid'))
        # "exclude" removes the chapter and what is inside it.
        node.excluded = choice == 'exclude'
        # "include" counts as matched whatever the rules say.
        node.forced = choice == 'include'
        # Excluded chapters never match; the rules are asked about the others.
        node.matched = node.forced or (not node.excluded and bool(predicate(node.chapter, node.depth)))
        # A node is dead when it, or the node above it, is dead or excluded (parents come first in the list).
        node.dead = node.excluded or (node.parent is not None and node.parent.dead)
    # Choose the chapters by the strategy.
    selected, skipped = _select(top, strategy)
    # Problems found while building (refusals), and the pieces that will play.
    problems, pieces = [], []
    # Turn each selected chapter into one or more ranges of the file.
    for node in selected:
        # The end: its own, or worked out when allowed, or a refusal.
        end, how = _end_for(node, duration, allowed)
        # No usable end: refuse, naming the chapter.
        if end is None:
            # An error blocks the whole result, so nothing is built from a guess.
            problems.append(chapters._problem('error', 'generate-missing-end', f'{_label(node)} {how}. Agree to '
                                              'worked-out ends, or leave it out.', path=node.path))
            # Next chapter.
            continue
        # The start is read once.
        start = node.chapter['start']
        # The reasons shown in the preview for this chapter.
        reasons = ['chosen by a rule' if not node.forced else 'always included']
        # A worked-out end is marked in the preview.
        if how:
            # Say where the end came from.
            reasons.append(f'end worked out from the {how}')
        # Parts of the range: the whole range, or the range with unmatched inner parts cut out.
        parts = [(start, end)]
        # Only "outermost" cuts, and only when asked; excluded inner chapters are cut in that case too.
        if strategy == 'outermost' and request.get('cutInner'):
            # Subtract the cut ranges from the whole range.
            parts = _subtract(start, end, _cuts(node, duration, allowed))
        # Everything cut away: nothing to add, and the person is told.
        if not parts:
            # Listed as not added, with the reason.
            skipped.append({'path': list(node.path), 'name': _label(node), 'reason': 'all of it was cut out'})
            # Next chapter.
            continue
        # One piece per remaining part; several parts are numbered.
        for number, (low, high) in enumerate(parts, 1):
            # The reason text for a cut chapter.
            more = [f'part {number} of {len(parts)} after cutting out inner parts'] if len(parts) > 1 else []
            # Keep the node with its range; names are made when the chapters are built.
            pieces.append({'node': node, 'start': low, 'end': high, 'part': number if len(parts) > 1 else None,
                           'reasons': reasons + more, 'uids': [node.chapter.get('uid')], 'merged': []})
    # Refusals block the whole result.
    if any(problem['level'] == 'error' for problem in problems):
        # No edition: it would be missing chapters the person asked for.
        return {'edition': None, 'preview': _preview([], skipped, [], source, duration), 'problems': problems}
    # Time order first (outer chapter first when two start together), then merge ranges that overlap.
    pieces.sort(key=lambda piece: (piece['start'], -piece['end']))
    # The merged ranges, built one by one.
    merged = []
    # The overlaps that were merged, for the preview.
    notes = []
    # Walk the sorted pieces once.
    for piece in pieces:
        # An overlap: this piece starts before the previous one ends (touching ranges are NOT merged).
        if merged and piece['start'] < merged[-1]['end']:
            # The earlier piece grows to cover the later one.
            base = merged[-1]
            # Extend only when the later piece reaches further.
            base['end'] = max(base['end'], piece['end'])
            # Remember who was merged, for the row and the preview.
            base['merged'].append(_label(piece['node']))
            # Keep the UIDs of everything merged, for the order option.
            base['uids'].extend(piece['uids'])
            # The reason shown on the row.
            base['reasons'].append(f'merged with {_label(piece["node"])} because they overlap')
            # One line for the preview's merge list.
            notes.append(f'{_label(piece["node"])} overlaps {_label(base["node"])}, so they are one range')
        # No overlap: it starts a new range.
        else:
            # Add it.
            merged.append(piece)
    # The person's own order: listed UIDs first, in that order; the rest follow in time order.
    order = request.get('order')
    # Only a list of whole numbers is used.
    if isinstance(order, list) and all(isinstance(uid, int) and not isinstance(uid, bool) for uid in order):
        # Position of a piece = the first listed UID it holds; pieces with none stay after, in time order.
        def rank(piece):
            # The best (smallest) position among the piece's UIDs.
            places = [order.index(uid) for uid in piece['uids'] if uid in order]
            # Unlisted pieces sort after every listed one (the sort is stable, so time order is kept).
            return min(places) if places else len(order)
        # A stable sort keeps time order inside each rank.
        merged.sort(key=rank)
    # UIDs that must not be reused: everything in the document and everything tags point at (F4).
    used = chapters.used_uids(document, tag_targets)
    # Build the flat chapters with fresh UIDs, explicit ends and every name of the source chapter.
    built = []
    # One new chapter per range.
    for piece in merged:
        # The source chapter the range came from.
        source_chapter = piece['node'].chapter
        # Copy every name and language, so no translation is lost (D-240).
        item_names = copy.deepcopy(source_chapter.get('names', []))
        # A cut chapter's parts are numbered in every language.
        if piece['part'] is not None:
            # Append " (part n)" to each name.
            for entry in item_names:
                # The text after the name is the same in each language (it is a number).
                entry['name'] = f'{entry.get("name", "")} (part {piece["part"]})'
        # A fresh chapter: new UID, exact start and end, enabled and not hidden, no segment link, the skip type.
        item = chapters.new_chapter(piece['start'], item_names, uid=chapters.new_uid(used, rng), end=piece['end'])
        # The skip type travels with the chapter (D-240); no other unknown XML is copied (it could repeat a string UID).
        item['extra'] = _skip_extra(source_chapter)
        # Keep it, with the range it came from, for the preview.
        built.append(item)
    # The new edition: ordered, flat, fresh UID, hidden off, default only if asked.
    edition = chapters.new_edition(built, default=bool(request.get('default', False)), uid=chapters.new_uid(used, rng))
    # The ordered flag makes the stored order the play order.
    edition['ordered'] = True
    # Its names.
    edition['names'] = names
    # The ordered checks (no simple-chapter rules), with the edition's future position in the document.
    problems.extend(ordered_editions.ordered_problems(edition, duration, number=len(document['editions'])))
    # The preview, with virtual times worked out from the same exact numbers.
    preview = _preview(merged, skipped, notes, source, duration)
    # The three parts of the result.
    return {'edition': edition, 'preview': preview, 'problems': problems}


# Builds the preview rows shown before the filter is applied. Inputs: the kept ranges, the matches not added, the notes, the source set and
# the file duration. Output: the preview (rows with exact source and virtual times, what was left out, merges and a totals line, D-239).
def _preview(pieces, skipped, notes, source, duration):
    # One row per range, with source and virtual times (exact integers), the not-added matches, what was left out,
    # the merges, and the totals line (D-239).
    rows, running = [], 0
    # Rows in stored (play) order.
    for number, piece in enumerate(pieces, 1):
        # The length of this range, never negative (an end before a start is reported by the ordered checks).
        length = max(piece['end'] - piece['start'], 0)
        # The part suffix of a cut chapter is part of the name shown.
        name = _label(piece['node']) + (f' (part {piece["part"]})' if piece['part'] is not None else '')
        # One row of the table the sheet shows.
        rows.append({'order': number, 'name': name, 'path': list(piece['node'].path),
                     'sourceStart': piece['start'], 'sourceEnd': piece['end'], 'length': length,
                     'virtualStart': running, 'virtualEnd': running + length, 'reasons': list(piece['reasons'])})
        # The next row starts where this one ends on the edition's own clock.
        running += length
    # Paths of everything that plays or was reported, so "left out" lists only what is truly absent.
    reported = {tuple(piece['node'].path) for piece in pieces} | {tuple(item['path']) for item in skipped}
    # Chapters that are neither added nor reported and not inside an added chapter are "left out".
    left_out = []
    # Walk the source set in stored order.
    for node in _flatten(_build_nodes(source['chapters'])):
        # Skip what is already accounted for, and chapters inside a chapter that plays whole.
        if node.path in reported or any(node.path[:len(path)] == path and len(node.path) > len(path)
                                        for path in {tuple(piece['node'].path) for piece in pieces}):
            # Nothing to say about it.
            continue
        # Everything else was not chosen.
        left_out.append({'path': list(node.path), 'name': _label(node)})
    # The span the source set covers: the latest end of any of its chapters (or the file's length when none has one).
    ends = [chapter['end'] for _path, chapter, _siblings in chapters.walk(source['chapters'])
            if chapter.get('end') is not None]
    # The source length; exact integer.
    source_length = max(ends) if ends else (duration or 0)
    # The totals line: count, exact length, the source's length and the difference.
    totals = {'count': len(rows), 'length': running, 'sourceLength': source_length, 'difference': source_length - running}
    # The preview as the sheet and the contract test read it.
    return {'rows': rows, 'notAdded': skipped, 'leftOut': left_out, 'merged': notes, 'totals': totals}
