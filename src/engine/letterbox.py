# Find the stretches of a video that sit inside black bars (a letterboxed intro, a pillarboxed scene) and measure them (#618, D-464).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 4 of build 91 (docs/plans/build91-crop-hints.md): detection only. Nothing here changes a video or writes a note.

How a stretch is found (D-464, applied from D-133 and D-461):
  1. The picture pass (`chapter_signals.py`) keeps, for every picture, the box FFmpeg's cropdetect found at the looked-at size
     (360 pictures high at most). `picture_bars` turns the box into the four black bars.
  2. `find_runs` follows above/below and left/right SEPARATELY and puts them together. A picture qualifies when the D-133 rule
     (`image_rules.bars_offer`) would offer a crop for it on that pair of sides. Above and below: a dark picture (50 per cent black or
     more) may read wider bars than the real matte, never narrower, so a steady matte stays one stretch through dark scenes. Left and
     right: every picture must read the same bars, equal on both sides, and a dark picture counts for nothing there (a dark scene's
     side readings drift or sit still and cannot be told from a pillarbox), so dark sides are never offered. Nearly black pictures (fades, black gaps) are bridged; a stretch shorter than 2 seconds is
     dropped, so a flicker or a short title card is never offered; neighbouring stretches with the same final crop are one stretch.
  3. `refine` looks at three full-size pictures of each stretch, the brightest of each third (a dark picture shows more black than the
     real bars), and takes the SMALLEST bar on each side, so no real picture is cropped away. Side bars that are not steady across the
     three pictures are dropped. Then the D-133 rule is applied again at full size.
  4. A person confirms in a before-and-after view (stage 5); nothing is cropped or saved without it (D-133).

Times in the result are whole nanoseconds from the start of the FILE (spec 13.6), like chapter times: the container's own start
(a transport stream that begins at 3001 s, a file whose audio starts before its video) is taken off. Every number that comes from
a file or a tool is range-checked (D-257)."""
# bisect_left finds the picture nearest a time in a sorted list. https://docs.python.org/3/library/bisect.html
from bisect import bisect_left
# os: the folder path check. https://docs.python.org/3/library/os.html
import os
# Path: file paths as objects. https://docs.python.org/3/library/pathlib.html
from pathlib import Path
# tempfile: a scratch folder for the picture files given to the picture helper. https://docs.python.org/3/library/tempfile.html
import tempfile

# Sibling modules: the picture pass and its store, the picture grabber, and the black-bar rule (D-133).
import chapter_pictures
import chapter_signals
import image_rules

# Nanoseconds in a second.
NS = 1_000_000_000
# The shortest stretch kept: 2 seconds (D-464).
MIN_NS = 2 * NS
# Runs of the same box closer together than this are joined: half a second.
GAP_NS = NS // 2
# A picture with at least this per cent of black pixels neither starts nor ends a run (D-464).
BLACK_PICTURE = 98
# A picture with at least this per cent of black pixels is a dark picture: its bar readings may be wider than the real bars (the dark
# part of the picture is read as bar) but never narrower (#618 review). A real matte alone is about a quarter of a film picture.
DARK_PICTURE = 50
# Two sets of bars are "the same" when every side differs by at most this many looked-at pixels.
TOLERANCE = 2
# The most stretches kept for one file.
MAX_RUNS = 1000
# The four sides, in the order used everywhere here.
SIDES = ('top', 'bottom', 'left', 'right')


# The four black bars of every picture, in looked-at pixels, from the stored crop numbers. `crop` is a flat list of four numbers a
# picture (x1, y1, x2, y2 of the picture area). A picture whose numbers are missing (NO_CROP), outside the looked-at size or
# reversed has None. Pure. Raises nothing.
def picture_bars(crop, look_w, look_h):
    """A list with one entry per picture: {'top','bottom','left','right'} in looked-at pixels, or None when unknown."""
    # One entry per four numbers.
    result = []
    # Walk the numbers four at a time.
    for at in range(0, len(crop) - len(crop) % 4, 4):
        # The edges of the picture area: left, top, right and bottom (the last two are the last picture column and row).
        x1, y1, x2, y2 = crop[at:at + 4]
        # Missing, past the looked-at picture, or reversed: no measurement.
        if chapter_signals.NO_CROP in (x1, y1, x2, y2) or x2 >= look_w or y2 >= look_h or x1 > x2 or y1 > y2:
            # Unknown.
            result.append(None)
            # Next picture.
            continue
        # The bars are what lies outside the picture area on each side.
        result.append({'top': y1, 'bottom': look_h - 1 - y2, 'left': x1, 'right': look_w - 1 - x2})
    # One entry per picture.
    return result


# True when two sets of bars are the same box to within TOLERANCE on every side. Pure.
def _same(first, second):
    """Whether two bar sets agree on every side to within TOLERANCE looked-at pixels."""
    # Every side must be close.
    return all(abs(first[side] - second[side]) <= TOLERANCE for side in SIDES)


# The sides of each direction: above and below (a letterbox) and left and right (a pillarbox). They are followed separately, so
# a dark scene that fools the side readings can never cut a steady top and bottom matte into pieces (#618 review).
AXES = (('top', 'bottom'), ('left', 'right'))


# True when this picture is dark enough that its bar readings can only be trusted one way: it may show MORE black than the real
# bars (the dark part of the picture is read as bar), never less. `black` is the per cent of black pixels of every picture. Pure.
def _dark(black, number):
    """Whether picture `number` is a dark picture (DARK_PICTURE per cent black or more)."""
    # A missing number is not dark.
    return number < len(black) and black[number] >= DARK_PICTURE


# Find the stretches of one direction (above/below or left/right) over the pictures. `keys` are the two sides; `lenient` true for
# above and below (a dark picture may read wider bars than the matte and still belong), false for left and right (every picture
# must read the same bars and none may be a dark picture: a real pillarbox is steady, but so can a static dark scene be). Returns runs
# {'startNs','endNs','first','last','low': {side: smallest bar seen}, 'solid': whether a not-dark picture set the numbers},
# joined across gaps shorter than `gap_ns` and at least `min_ns` long. Pure.
def _axis_runs(times, bars, black, look_size, keys, lenient, min_ns, gap_ns):
    """The stretches that sit inside black bars on one pair of sides (see the comment above)."""
    # The looked-at size and the length of this direction.
    width, height = look_size
    # Offers already worked out for a pair of bars (many pictures share one).
    memo = {}

    # Whether the D-133 rule would offer a crop for this picture's bars on this direction alone (None never does). A pillarbox
    # must also be symmetrical to 4 pixels: a real matte is, a dark scene's drifting reading is not.
    def qualifies(found_bars):
        # No measurement, no offer.
        if found_bars is None:
            # Never qualifies.
            return False
        # The two sides as a key.
        key = tuple(found_bars[side] for side in keys)
        # Ask the rule once for each distinct pair.
        if key not in memo:
            # The other direction is zeroed so only this one is judged.
            alone = {side: (found_bars[side] if side in keys else 0) for side in SIDES}
            # A strict direction also needs the two sides equal to 4 pixels.
            memo[key] = (image_rules.bars_offer(alone, width, height) is not None
                         and (lenient or abs(key[0] - key[1]) <= 2 * TOLERANCE))
        # The remembered answer.
        return memo[key]

    # Whether the picture belongs to the open run. A dark picture (above/below only) may read wider bars than the matte, never
    # narrower. Any other picture must read the matte to within TOLERANCE; before a not-dark picture has been seen the run's
    # numbers may still be too wide, so a narrower reading is accepted then.
    def inside(found_bars, run, dark):
        # Every side of this direction.
        for side in keys:
            # The reading and the narrowest bar seen so far.
            value, low = found_bars[side], run['low'][side]
            # A dark picture: not narrower than the matte.
            if dark:
                # Narrower is real picture in the bar.
                if value < low - TOLERANCE:
                    # Does not belong.
                    return False
            # Any other picture: the same bar to within the tolerance, or narrower while the numbers are not yet solid.
            elif abs(value - low) > TOLERANCE and not (value < low and not run['solid']):
                # Does not belong.
                return False
        # Belongs.
        return True

    # Runs found so far, and the one being built (None between runs).
    runs, current = [], None
    # Go through the pictures in order.
    for number, moment in enumerate(times):
        # A nearly black picture neither starts nor ends a run: fades and black gaps are bridged.
        if number < len(black) and black[number] >= BLACK_PICTURE:
            # Skip it.
            continue
        # This picture's bars.
        found = bars[number] if number < len(bars) else None
        # Whether it is a dark picture.
        dark = _dark(black, number)
        # Left and right are never judged from a dark picture: its side readings cannot be told from a real pillarbox (a static
        # dark scene reads steady sides, #618 review), so such a picture counts as no measurement and ends any side run.
        if dark and not lenient:
            # No reading.
            found = None
        # A run is open and this picture is inside it.
        if current is not None and found is not None and inside(found, current, dark):
            # Extend the run to this picture.
            current['last'] = number
            # A not-dark picture makes the narrowest bars solid.
            if not dark:
                # Take the narrower bar on each side.
                current['low'] = {side: min(current['low'][side], found[side]) for side in keys}
                # The numbers now come from a picture that can be trusted.
                current['solid'] = True
            # Next picture.
            continue
        # A run is open and this picture is not inside it: the run ends here.
        if current is not None:
            # The end is the time of this picture.
            current['endNs'] = moment
            # Keep the run.
            runs.append(current)
            # No run is open now.
            current = None
        # A picture with offerable bars starts a new run.
        if qualifies(found):
            # The run starts at this picture.
            current = {'startNs': moment, 'endNs': None, 'first': number, 'last': number,
                       'low': {side: found[side] for side in keys}, 'solid': not dark}
    # A run still open at the end of the pictures ends one picture length after the last picture.
    if current is not None:
        # The last picture's length, taken from the gap before it (0 when there is only one picture).
        tail = times[-1] - times[-2] if len(times) > 1 else 0
        # The end.
        current['endNs'] = times[-1] + tail
        # Keep it.
        runs.append(current)
    # Join runs of the same bars that are close together (a flicker of a picture or two between them).
    joined = []
    # Each run in time order.
    for run in runs:
        # The last joined run.
        before = joined[-1] if joined else None
        # Same bars and a short gap: one run.
        if before is not None and all(abs(run['low'][side] - before['low'][side]) <= TOLERANCE for side in keys) \
                and run['startNs'] - before['endNs'] < gap_ns:
            # The joined run reaches the later one's end and last picture and keeps the narrower bars.
            before['endNs'], before['last'] = run['endNs'], run['last']
            # Narrower on each side.
            before['low'] = {side: min(before['low'][side], run['low'][side]) for side in keys}
        else:
            # A separate run (copied so the caller's list is not changed).
            joined.append(dict(run, low=dict(run['low'])))
    # Drop runs shorter than the minimum.
    return [run for run in joined if run['endNs'] - run['startNs'] >= min_ns]


# The three pictures to measure at full size for a stretch: in each third of the stretch's pictures, the picture with the smallest
# share of black pixels (nearly black ones left out), because a dark picture shows more black than the real bars and a bright one
# shows the bars as they are. Returns the picture numbers in time order. Pure.
def _samples(first, last, black):
    """Up to three picture numbers inside first..last, the brightest of each third."""
    # The pictures in the stretch.
    count = last - first + 1
    # The numbers chosen.
    chosen = []
    # Each third.
    for part in range(3):
        # Its first and last picture.
        low, high = first + count * part // 3, first + count * (part + 1) // 3 - 1
        # A stretch of one or two pictures has empty thirds.
        if high < low:
            # Next third.
            continue
        # The middle of the third, for ties.
        middle = (low + high) / 2
        # Candidates that are not nearly black.
        candidates = [number for number in range(low, high + 1) if number >= len(black) or black[number] < BLACK_PICTURE]
        # Nothing usable in this third.
        if not candidates:
            # Next third.
            continue
        # Least black first; the one nearest the middle on a tie.
        best = min(candidates, key=lambda number: ((black[number] if number < len(black) else 0), abs(number - middle)))
        # Once each.
        if best not in chosen:
            # Keep it.
            chosen.append(best)
    # In time order.
    return sorted(chosen)


# Find the stretches of pictures that sit inside black bars. Pure arithmetic over the stored numbers.
#   times: picture times (ns), in order; bars: picture_bars() output; black: per cent of black pixels of every picture;
#   look_size: (width, height) the bars were measured at; min_ns: shortest stretch kept; gap_ns: gaps shorter than this
#   between two stretches of the same bars are closed.
# Above/below and left/right are followed separately and then put together: a steady top and bottom matte stays ONE stretch
# however the side readings drift in dark scenes, and sides are offered only where every picture reads the same sides.
# Returns a list of {'startNs','endNs','first','last','bars','samples'}: `startNs` is the time of the first picture, `endNs` the
# time of the first picture after the stretch that is neither inside it nor nearly black (or the end of the last picture), `first`
# and `last` the numbers of the first and last picture inside it, `bars` the narrowest bar seen on each side (looked-at pixels;
# 0 where that direction has no bars) and `samples` the picture numbers to measure at full size.
def find_runs(times, bars, black, look_size, min_ns=MIN_NS, gap_ns=GAP_NS):
    """The stretches of the video that sit in the same black bars for at least `min_ns` (see the comment above)."""
    # Each direction on its own: above/below tolerates dark pictures, left/right does not.
    vertical = _axis_runs(times, bars, black, look_size, AXES[0], True, min_ns, gap_ns)
    # The sides.
    horizontal = _axis_runs(times, bars, black, look_size, AXES[1], False, min_ns, gap_ns)
    # Every time one of the runs starts or ends.
    cuts = sorted({edge for run in vertical + horizontal for edge in (run['startNs'], run['endNs'])})
    # The pieces between two cuts, each with the run of each direction that covers it.
    pieces = []
    # Each pair of neighbouring cuts.
    for start, end in zip(cuts, cuts[1:]):
        # The run of each direction that covers the whole piece (runs are separate, so at most one).
        up = next((run for run in vertical if run['startNs'] <= start and end <= run['endNs']), None)
        # The sides.
        side = next((run for run in horizontal if run['startNs'] <= start and end <= run['endNs']), None)
        # Nothing here.
        if up is None and side is None:
            # Next piece.
            continue
        # A piece that has both but is too short to stand alone loses its sides (the matte above and below still holds).
        if up is not None and side is not None and end - start < min_ns:
            # Drop the sides.
            side = None
        # Keep it.
        pieces.append({'startNs': start, 'endNs': end, 'up': up, 'side': side})
    # Put neighbouring pieces together when their final crops are the same (a stretch cut only because the other direction changed).
    stretches = []
    # Each piece in time order.
    for piece in pieces:
        # Its bars: the narrowest seen above and below, and on the sides (0 where there are none).
        found = {'top': 0, 'bottom': 0, 'left': 0, 'right': 0}
        # Above and below.
        if piece['up'] is not None:
            # The narrowest bars.
            found.update(piece['up']['low'])
        # The sides.
        if piece['side'] is not None:
            # The narrowest bars.
            found.update(piece['side']['low'])
        # The last stretch kept.
        before = stretches[-1] if stretches else None
        # Same final crop and touching (or less than the gap apart): one stretch.
        if before is not None and _same(found, before['bars']) and piece['startNs'] - before['endNs'] < gap_ns:
            # It reaches this piece's end and keeps the narrower bars.
            before['endNs'] = piece['endNs']
            # Narrower on each side.
            before['bars'] = {side: min(before['bars'][side], found[side]) for side in SIDES}
        else:
            # A new stretch.
            stretches.append({'startNs': piece['startNs'], 'endNs': piece['endNs'], 'bars': found})
    # Drop stretches shorter than the minimum.
    kept = [run for run in stretches if run['endNs'] - run['startNs'] >= min_ns]
    # The picture numbers of each stretch and its full-size samples.
    for run in kept:
        # First picture at or after the start, last picture before the end.
        run['first'] = bisect_left(times, run['startNs'])
        # The last picture inside.
        run['last'] = max(run['first'], bisect_left(times, run['endNs']) - 1)
        # The pictures to measure at full size.
        run['samples'] = _samples(run['first'], run['last'], black)
        # Their times (ns), which is what the full-size check looks up.
        run['sampleNs'] = [times[number] for number in run['samples']]
    # At most MAX_RUNS: the longest are kept, then put back in time order.
    if len(kept) > MAX_RUNS:
        # Longest first, cut, then by start time.
        kept = sorted(sorted(kept, key=lambda run: run['startNs'] - run['endNs'])[:MAX_RUNS], key=lambda run: run['startNs'])
    # The stretches.
    return kept


# How sure a stretch is: the share (0 to 100) of its pictures, nearly black ones left out, that SHOW the stretch's bars: the
# looked-at bars agree with the stretch's on every side the stretch has (a dark picture that reads wider bars does not agree, so a
# stretch seen mostly in dark scenes is less sure). `bars` is the per-picture list; `black` (optional) the black per cents. Pure.
def confidence(run, bars, black=None):
    """The share of the run's pictures (0 to 100) whose bars agree with the run's box; 0 when none can be judged."""
    # The sides the stretch has bars on (the others say nothing).
    used = [side for side in SIDES if run['bars'][side] > 0]
    # Pictures judged and pictures that agree.
    judged = agreeing = 0
    # Every picture from the first to the last inside.
    for number in range(run['first'], min(run['last'], len(bars) - 1) + 1):
        # A nearly black picture says nothing about the bars.
        if black is not None and number < len(black) and black[number] >= BLACK_PICTURE:
            # Not counted.
            continue
        # One more picture judged.
        judged += 1
        # It agrees when it has bars and each side is the run's.
        if bars[number] is not None and all(abs(bars[number][side] - run['bars'][side]) <= TOLERANCE for side in used):
            # One more agrees.
            agreeing += 1
    # Whole per cent, rounded.
    return round(100 * agreeing / judged) if judged else 0


# Remove the pictures stored for a check, except those named in `keep` (compared by their digest, because two equal pictures are
# stored once). Pictures that cannot be removed are left; nothing is raised.
def _forget(folder, pictures, keep):
    """Remove the stored pictures of `pictures` whose digest is not among those of `keep`."""
    # The digests to keep.
    keeping = {item['sha256'] for item in keep}
    # Each stored picture.
    for item in pictures:
        # Kept ones stay.
        if item['sha256'] in keeping:
            # Skip.
            continue
        # Remove the file; a failure only leaves a file behind.
        try:
            # The path of the stored picture.
            chapter_pictures.store_path(folder, item['sha256']).unlink()
        # Already gone or not removable.
        except OSError:
            # Leave it.
            pass


# The reason no picture can be made for a file (chapter_pictures.frame_source) in words about black bars, because the person asked
# for black bars and not for chapter pictures. Any other reason is passed on as it is. Pure.
def _bars_reason(reason):
    """The sentence to show when no full-size picture can be made for the file at all."""
    # Dolby Vision profile 5: its colours cannot be shown correctly, so the bars cannot be judged.
    if reason == chapter_pictures.AUTOMATIC_DV5:
        # Plain sentence.
        return ('Black bars cannot be looked for in Dolby Vision profile 5 video, because its colours cannot be shown correctly '
                'without its own processing. Nothing was changed.')
    # No picture at all.
    if 'has no pictures' in reason:
        # Plain sentence.
        return 'This file has no pictures, so there are no black bars to find.'
    # Anything else.
    return reason


# A time from the start of the file as h:mm:ss for a note. Pure.
def _clock(ns):
    """Whole seconds of `ns` as h:mm:ss."""
    # Whole seconds.
    seconds = ns // NS
    # Hours, minutes, seconds.
    return f'{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}'


# A failure sentence from the picture grabber without its advice about chapter pictures ("Choose an image file instead."), which
# means nothing for black bars. Pure.
def _plain(text):
    """The sentence without its chapter-picture advice."""
    # The advice sentences the grabber ends with.
    for advice in (' Choose an image file instead.', ' Choose an image file for each chapter instead.', ' Nothing was changed.'):
        # Cut it off.
        text = text.replace(advice, '')
    # Nothing is changed by a black-bar check.
    return text.strip()


# Check a stretch at full size. Grabs three full-size pictures (a quarter, half and three quarters of the way through the
# stretch; exact picture, PNG), measures the bars of each with the picture helper, takes the SMALLEST bar on each side (so no real
# picture is cropped) and applies the D-133 rule at full size. Returns the stretch with 'crop' and 'bars' in STORED pixels, the
# plain 'text', and 'before' and 'after' (the middle picture and its cropped copy, stored in `folder` for the review sheet), or
# None when the stretch no longer qualifies. `stored` is the video's stored (width, height); `source` is the result of
# chapter_pictures.frame_source for the file, reused across stretches (made here when not given). The stretch's times are the
# file's own (container) times, as the picture pass keeps them.
# Raises ValueError (one plain sentence) when no picture can be taken. Side effects: runs FFmpeg and the picture helper; stores
# the middle picture and its cropped copy in `folder` and removes the other two.
def refine(path, stream, run, stored, tools, folder, source=None):
    """The stretch measured at full size, or None when it does not hold up at full size (see the comment above)."""
    # The file's facts, read once for all stretches when the caller has not done so.
    source = source or chapter_pictures.frame_source(path, tools)
    # No picture can be made for this file at all.
    if source['reason']:
        # Say why, in words about black bars.
        raise ValueError(_bars_reason(source['reason']))
    # The picture times in seconds, the file's own.
    seconds = source['seconds']
    # Which pictures to take: the brightest of each third of the stretch (find_runs chose them), else a quarter, half and three
    # quarters of the way through, in time.
    wanted = []
    # The moments to look for.
    moments = run.get('sampleNs') or [run['startNs'] + (run['endNs'] - run['startNs']) * share // 4 for share in (1, 2, 3)]
    # Each moment.
    for moment in moments:
        # The picture at or just after that time (half a millisecond of slack), never past the last.
        number = min(bisect_left(seconds, moment / NS - 0.0005), len(seconds) - 1)
        # Remember it once.
        if number not in wanted:
            # A new picture.
            wanted.append(number)
    # Measurements, one per picture, and the stored pictures.
    measured, pictures = [], []
    # A scratch folder for the files given to the picture helper.
    with tempfile.TemporaryDirectory(prefix='.bars-') as scratch:
        # Each wanted picture.
        for number in wanted:
            # The full-size picture as a PNG, taken at its exact time (squared, turned and tone-mapped as chapter pictures are).
            picture = chapter_pictures._grab_at(source['path'], number, seconds[number], source['start'], source['tone'],
                                                source['info'], folder, tools, 'png', source['approximate'])
            # Remember it so the extra ones can be removed.
            pictures.append(picture)
            # Its bytes, checked against their digest.
            data = chapter_pictures.load(folder, picture)
            # The file the helper reads.
            file = Path(scratch) / f'p{number}.png'
            # Write it.
            file.write_bytes(data)
            # Ask the helper for the bars on this picture.
            try:
                # detect_bars measures with the D-133 row rule.
                found = image_rules.prepare(file, 'chapter', fmt='png', detect_bars=True,
                                            max_bytes=chapter_pictures.MAX_NEW_PNG_BYTES)
            # The helper refused the picture.
            except image_rules.PictureRefused as refused:
                # Pass its sentence on.
                raise ValueError(str(refused)) from None
            # Keep the bars, the size they were measured at, and the file.
            measured.append((found.get('bars') or {}, found['width'], found['height'], file))
        # The size the bars were measured at, taken from the first picture (all come from one stream).
        width, height = measured[0][1], measured[0][2]
        # A picture of another size would make the numbers incomparable.
        if any((item[1], item[2]) != (width, height) for item in measured):
            # Refuse rather than guess.
            raise ValueError('The pictures taken for the check were not all the same size.')
        # The smallest bar on each side across the pictures: never crop real picture.
        smallest = {side: min(int(item[0].get(side) or 0) for item in measured) for side in SIDES}
        # Left and right bars are kept only when every picture shows them about equally (a real pillarbox is steady; a dark picture's
        # side readings drift, #618 review): otherwise they are not offered and only the bars above and below can be.
        # The spread of each side across the pictures, against a hundredth of the width (at least 6 pixels).
        if any(max(int(item[0].get(side) or 0) for item in measured) - smallest[side] > max(6, width // 100) for side in ('left', 'right')):
            # Unsteady: no side bars.
            smallest.update({'left': 0, 'right': 0})
        # The D-133 rule at full size.
        offer = image_rules.bars_offer(smallest, width, height)
        # Nothing to offer any more: the stretch is dropped, and its pictures are not kept.
        if offer is None:
            # Remove all the pictures stored for the check.
            _forget(folder, pictures, [])
            # No stretch.
            return None
        # The middle one of the pictures (the half way picture) is kept for the review sheet.
        middle = len(measured) // 2
        # Its cropped copy, made by the helper with the offered crop.
        try:
            # The crop is in the picture's own pixels.
            cropped = image_rules.prepare(measured[middle][3], 'chapter', fmt='png', crop=offer['crop'],
                                          max_bytes=chapter_pictures.MAX_NEW_PNG_BYTES)
        # The helper refused the crop.
        except image_rules.PictureRefused as refused:
            # Pass its sentence on.
            raise ValueError(str(refused)) from None
        # Store the cropped copy beside the picture.
        after = chapter_pictures.store(folder, cropped['data'], 'frame', '(black bars removed)', 'png')
    # Only the middle picture and its cropped copy stay in the folder.
    _forget(folder, pictures, [pictures[middle], after])
    # The offer's crop gives the bars that were taken off, in the picture's pixels.
    crop = offer['crop']
    # The bars in the picture's pixels, from the crop.
    taken = {'left': crop['x'], 'top': crop['y'], 'right': width - crop['x'] - crop['w'], 'bottom': height - crop['y'] - crop['h']}
    # The stored size, which differs from this picture's when it was squared or shrunk.
    stored_w, stored_h = stored
    # Bars in stored pixels, rounded inward (less is cropped, never more).
    inward = {side: (taken[side] * stored_w // width) if side in ('left', 'right') else (taken[side] * stored_h // height)
              for side in SIDES}
    # The crop box in stored pixels.
    box = {'x': inward['left'], 'y': inward['top'], 'w': stored_w - inward['left'] - inward['right'],
           'h': stored_h - inward['top'] - inward['bottom']}
    # The stretch with its measurements.
    return dict(run, crop=box, bars=inward, text=_stored_text(inward, offer['text']), before=pictures[middle], after=after,
                pictureSize={'width': width, 'height': height})


# The sentence for a stretch in the video's STORED pixels (the number the person is told is the number that is saved). Input: the bars in
# stored pixels (left, top, right, bottom) and the sentence made from the picture that was looked at, which is kept when no side has bars.
# Output: for example "Black bars found above and below (67 pixels each)." No side effects. (#620: on a 4K video the looked-at picture is
# smaller than the stored one, so its own numbers were smaller than the ones saved.)
def _stored_text(bars, fallback):
    # Which pairs of sides have bars.
    vertical, horizontal = bool(bars['top'] or bars['bottom']), bool(bars['left'] or bars['right'])
    # Nothing: keep the sentence as it was.
    if not vertical and not horizontal:
        # Unchanged.
        return fallback
    # Where the bars are.
    where = 'above and below' if vertical and not horizontal else 'on both sides' if horizontal and not vertical else 'all round'
    # The sizes, in the same words the picture sentence uses.
    sizes = []
    # Above and below.
    if vertical:
        # Two sizes or one.
        sizes.append(f'{bars["top"]} pixels above and {bars["bottom"]} below' if bars['top'] != bars['bottom'] else f'{bars["top"]} pixels each')
    # Left and right.
    if horizontal:
        # Two sizes or one.
        sizes.append(f'{bars["left"]} pixels on the left and {bars["right"]} on the right' if bars['left'] != bars['right']
                     else f'{bars["left"]} pixels each')
    # The sentence.
    return f'Black bars found {where} ({"; ".join(sizes)}).'


# The start of the file in whole nanoseconds (what ffmpeg -ss is measured from; 0 when the file states none), so that stretch times
# can be given from the start of the file as chapter times are (spec 13.6). Side effect: runs ffprobe.
def file_start_ns(path, tools):
    """The container's start time in whole nanoseconds, never negative."""
    # chapter_pictures reads format start_time and treats a missing or odd one as 0.
    return max(0, round(chapter_pictures._container_start(path, tools) * NS))


# The worker's `--find-black-bars`. job: {'source', 'cache' (absolute folder), 'pictureFolder' (absolute folder),
# 'startNs'/'endNs' (optional), 'threads', 'stallSeconds', 'tools' (set by the worker)}. Runs the picture pass (a stored result
# that holds crop numbers is reused), finds the stretches, measures each at full size and returns
# {'runs': [{'startNs','endNs','crop','bars','confidence','text','before','after','pictureSize'}], 'size': {'width','height'},
#  'cached': bool, 'notes': [...]}. Times are from the start of the file. Nothing is cropped or saved. Raises
# chapter_signals.Stopped when stopped and ValueError with one plain sentence otherwise. Side effects: runs ffprobe and FFmpeg,
# writes the cache and picture folders.
def find_black_bars_job(job):
    """`--find-black-bars`: the stretches of a video that sit in black bars, measured and ready for a before-and-after view."""
    # The tools are the worker's own.
    tools = job['tools']
    # The folder for the review pictures: absolute and not empty.
    folder = job.get('pictureFolder')
    # Refuse anything else in plain words.
    if not isinstance(folder, str) or not folder or '\x00' in folder or not os.path.isabs(folder):
        # No usable folder.
        raise ValueError('The folder for the pictures to review was not given.')
    # The video stream and its stored size and rotation, asked before the long picture pass so a turned file is refused at once (#620).
    index = chapter_signals.chapter_files.probe_summary(job['source'], tools)['videoIndex']
    stored_w, stored_h, turn = chapter_signals.stream_size(job['source'], tools, index)
    # A turned picture's bars would be in other pixels than the file stores: not offered.
    if turn % 360 != 0:
        # Plain sentence.
        raise ValueError('The pictures of this file are stored turned, so black bars are not looked for.')
    # Read the file once for the pictures only, with crop numbers (a stored result without them is not used).
    answer = chapter_signals.analyse(dict(job, needCrop=True, picturesOnly=True, readSummary=False, keepSummary=False), tools,
                                    progress=job.get('quiet') is not True)
    # A stop ends the job: nothing half measured is shown.
    if answer['partial']:
        # Same as a stop with nothing read.
        raise chapter_signals.Stopped('Stopped at your request.')
    # The stored numbers.
    found = chapter_signals.load(Path(job['cache']), answer['key'])
    # No pictures, or no crop numbers or size (the looked-at size could not be read).
    if not found.times or not found.crop or not found.header.get('lookWidth') or not found.header.get('lookHeight'):
        # Plain sentence.
        raise ValueError('The black bars of this file could not be measured, so none can be found.')
    # The looked-at size.
    look = (found.header['lookWidth'], found.header['lookHeight'])
    # The bars of every picture, and the stretches of two seconds or more.
    bars = picture_bars(found.crop, look[0], look[1])
    runs = find_runs(found.times, bars, found.black, look)
    # Notes for the person.
    notes = list(answer.get('notes') or [])
    # The file's facts, read once for every stretch, and the start of the file for the time origin.
    source = chapter_pictures.frame_source(job['source'], tools) if runs else None
    origin = file_start_ns(job['source'], tools) if runs else 0
    # No picture can be made for this file at all (Dolby Vision profile 5, no pictures): say so in words about black bars.
    if source is not None and source['reason']:
        # Plain sentence.
        raise ValueError(_bars_reason(source['reason']))
    # Stretches that could not be checked at full size, with the plain reason each time.
    skipped = []
    # The measured stretches.
    measured = []
    # Each stretch is checked at full size.
    for run in runs:
        # A stop between stretches ends the job.
        if chapter_signals.stop_requested.is_set():
            # Nothing half measured is shown.
            raise chapter_signals.Stopped('Stopped at your request.')
        # Measure it; None when it no longer qualifies. A stretch whose full-size pictures cannot be taken (a transport stream whose
        # seek lands on the wrong picture, a picture the helper refuses) is skipped and said so; the others are kept.
        try:
            # The full-size check.
            done = refine(job['source'], index, run, (stored_w, stored_h), tools, folder, source)
        # A stop is not a failure of one stretch.
        except chapter_signals.Stopped:
            # It ends the job.
            raise
        # Only this stretch fails.
        except ValueError as failed:
            # Which stretch, in the file's own times, and why, in the reason's own words without its chapter-picture advice.
            skipped.append(f'The stretch from {_clock(max(0, run["startNs"] - origin))} to {_clock(max(0, run["endNs"] - origin))} was '
                           f'skipped: {_plain(str(failed))}')
            # Next stretch.
            continue
        # Dropped at full size.
        if done is None:
            # Next stretch.
            continue
        # The share of pictures that agree with the stretch's box, whole per cent.
        done['confidence'] = confidence(run, bars, found.black)
        # Times from the start of the file.
        done['startNs'], done['endNs'] = max(0, done['startNs'] - origin), max(0, done['endNs'] - origin)
        # Keep the stretch, with only the fields the app needs (the looked-at numbers stay out).
        measured.append({key: done[key] for key in ('startNs', 'endNs', 'crop', 'bars', 'confidence', 'text', 'before', 'after',
                                                    'pictureSize')})
    # Every stretch failed to be checked: nothing can be offered, and the sentence is about black bars.
    if runs and skipped and not measured and len(skipped) == len(runs):
        # The first reason says why.
        raise ValueError('Black bars were found in this video, but no full-size picture could be taken to check them, so none are '
                         f'offered. {skipped[0]} Nothing was changed.')
    # The skipped stretches are told to the person.
    notes.extend(skipped)
    # Tell the person when stretches were found but none held up at full size.
    if runs and not measured:
        # A plain note.
        notes.append('Stretches that looked like black bars were checked at full size and none held up.')
    # The result.
    return {'runs': measured, 'size': {'width': stored_w, 'height': stored_h}, 'cached': answer['cached'], 'notes': notes}


# The worker's `--save-black-bars`: writes the stretches the person ticked into the readable display section of the file's
# .meedyameta entry (D-461, D-463, D-464). job: {'source': media file, 'runs': [{'startNs','endNs','bars': {'left','top','right','bottom'},
# 'confidence'}], 'tools' (set by the worker)}. The runs are those `find_black_bars_job` returned, with the times and bars unchanged.
# Each is saved as confirmed, source `detected`; an older detected run that overlaps is replaced and every other run is kept
# (display_section.merge). Returns {'saved': count, 'file': the .meedyameta file's name}. The media file is never written. Raises
# ValueError (one plain sentence, the refusal's own when the writer refused) when the job is wrong or nothing could be saved. Side effects: runs ffprobe; writes or makes the .meedyameta file beside the media file.
def save_black_bars_job(job):
    """`--save-black-bars`: save the ticked stretches as confirmed notes; returns {'saved': n, 'file': name}."""
    # Imported here, with the writing code, as display_section does.
    import display_section
    # The media file: an absolute path to a file that exists.
    source = job.get('source')
    # Refuse a missing or odd path in plain words.
    if not isinstance(source, str) or not source or '\x00' in source or not os.path.isabs(source) or not os.path.isfile(source):
        # Plain sentence.
        raise ValueError('The video file to save the black bars for was not found.')
    # The ticked stretches.
    ticked = job.get('runs')
    # A list with at least one and not too many.
    if not isinstance(ticked, list) or not ticked or len(ticked) > MAX_RUNS:
        # Plain sentence.
        raise ValueError('No black-bar stretch was ticked to save.')
    # The runs in the display section's own form.
    runs = []
    # Each ticked stretch, checked as untrusted input (D-257).
    for item in ticked:
        # An object.
        if not isinstance(item, dict):
            # Plain sentence.
            raise ValueError('A ticked black-bar stretch was not in the expected form.')
        # The times and the confidence, whole numbers (a bool is not one).
        start, end, sure = item.get('startNs'), item.get('endNs'), item.get('confidence')
        # Check them.
        if not all(isinstance(number, int) and not isinstance(number, bool) for number in (start, end, sure)) or not 0 <= start < end:
            # Plain sentence.
            raise ValueError('A ticked black-bar stretch has times that cannot be saved.')
        # The bars, each side a whole number; display_section checks the size against the picture.
        bars = item.get('bars')
        # All four sides.
        if not isinstance(bars, dict) or any(not isinstance(bars.get(side), int) or isinstance(bars.get(side), bool) for side in SIDES):
            # Plain sentence.
            raise ValueError('A ticked black-bar stretch has bars that cannot be saved.')
        # The run: confirmed by the person, found by the detector.
        runs.append({'start': start, 'end': end, 'crop': {side: bars[side] for side in SIDES}, 'source': 'detected',
                     'confirmed': True, 'confidence': min(max(sure, 0), 100)})
    # Imported here with the writing code.
    import meedyameta_write
    # Save. A refusal carries its own plain sentence, which the worker's failure line passes on (a ValueError is what it prints).
    try:
        # The writer merges with what the entry already holds.
        written = display_section.save(source, runs, {'detected'}, job['tools'])
    # Nothing was saved.
    except meedyameta_write.WriteRefused as refused:
        # The refusal's own words.
        raise ValueError(refused.message) from None
    # What was done.
    return {'saved': len(runs), 'file': Path(written.path).name}
