# Find the stretches of a video that sit inside black bars (a letterboxed intro, a pillarboxed scene) and measure them (#618, D-464).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Stage 4 of build 91 (docs/plans/build91-crop-hints.md): detection only. Nothing here changes a video or writes a note.

How a stretch is found (D-464, applied from D-133 and D-461):
  1. The picture pass (`chapter_signals.py`) keeps, for every picture, the box FFmpeg's cropdetect found at the looked-at size
     (360 pictures high at most). `picture_bars` turns the box into the four black bars.
  2. `find_runs` joins neighbouring pictures with the same bars into runs. A picture qualifies only when the D-133 rule
     (`image_rules.bars_offer`) would offer a crop for it. Nearly black pictures (fades, black gaps) are bridged; a run shorter
     than 2 seconds is dropped, so a flicker or a short title card is never offered.
  3. `refine` looks at three full-size pictures of each run and takes the SMALLEST bar on each side, so no real picture is
     ever cropped away, then applies the D-133 rule again at full size.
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


# Find the stretches of pictures that sit inside the same black bars. Pure arithmetic over the stored numbers.
#   times: picture times (ns), in order; bars: picture_bars() output; black: per cent of black pixels of every picture;
#   look_size: (width, height) the bars were measured at; min_ns: shortest stretch kept; gap_ns: gaps shorter than this
#   between two stretches of the same box are closed.
# Returns a list of {'startNs','endNs','first','last','bars'}: `startNs` is the time of the first picture, `endNs` the time of
# the first picture after the stretch that is neither inside it nor nearly black (or the end of the last picture), `first` and
# `last` the numbers of the first and last picture that matched, `bars` the first picture's bars (looked-at pixels).
def find_runs(times, bars, black, look_size, min_ns=MIN_NS, gap_ns=GAP_NS):
    """The stretches of the video that sit in the same black bars for at least `min_ns` (see the module text)."""
    # The looked-at size.
    width, height = look_size
    # Offers already worked out for a set of bars (many pictures share one).
    memo = {}

    # Whether the D-133 rule would offer a crop for these bars (None never does).
    def qualifies(found_bars):
        # No measurement, no offer.
        if found_bars is None:
            # Never qualifies.
            return False
        # The bars as a hashable key.
        key = tuple(found_bars[side] for side in SIDES)
        # Ask the rule once for each distinct set.
        if key not in memo:
            # image_rules.bars_offer is the D-133 rule, reused so a "black bar" means the same everywhere.
            memo[key] = image_rules.bars_offer(found_bars, width, height) is not None
        # The remembered answer.
        return memo[key]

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
        # Whether it carries bars the rule would offer.
        good = qualifies(found)
        # A run is open and this picture is inside it.
        if current is not None and good and _same(found, current['bars']):
            # Extend the run to this picture.
            current['last'] = number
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
        if good:
            # The run starts at this picture.
            current = {'startNs': moment, 'endNs': None, 'first': number, 'last': number, 'bars': dict(found)}
    # A run still open at the end of the pictures ends one picture length after the last picture.
    if current is not None:
        # The last picture's length, taken from the gap before it (0 when there is only one picture).
        tail = times[-1] - times[-2] if len(times) > 1 else 0
        # The end.
        current['endNs'] = times[-1] + tail
        # Keep it.
        runs.append(current)
    # Join runs of the same box that are close together (a flicker of a picture or two between them).
    joined = []
    # Each run in time order.
    for run in runs:
        # The last joined run.
        before = joined[-1] if joined else None
        # Same box and a short gap: one run.
        if before is not None and _same(run['bars'], before['bars']) and run['startNs'] - before['endNs'] < gap_ns:
            # The joined run reaches the later one's end and last picture.
            before['endNs'], before['last'] = run['endNs'], run['last']
        else:
            # A separate run (copied so the caller's list is not changed).
            joined.append(dict(run))
    # Drop runs shorter than the minimum.
    kept = [run for run in joined if run['endNs'] - run['startNs'] >= min_ns]
    # At most MAX_RUNS: the longest are kept, then put back in time order.
    if len(kept) > MAX_RUNS:
        # Longest first, cut, then by start time.
        kept = sorted(sorted(kept, key=lambda run: run['startNs'] - run['endNs'])[:MAX_RUNS], key=lambda run: run['startNs'])
    # The stretches.
    return kept


# How sure a stretch is: the share (0 to 100) of its pictures, nearly black ones left out, whose looked-at bars agree with the
# stretch's box. `bars` is the per-picture list; `black` (optional) the black per cents. Pure.
def confidence(run, bars, black=None):
    """The share of the run's pictures (0 to 100) whose bars agree with the run's box; 0 when none can be judged."""
    # Pictures judged and pictures that agree.
    judged = agreeing = 0
    # Every picture from the first to the last that matched.
    for number in range(run['first'], min(run['last'], len(bars) - 1) + 1):
        # A nearly black picture says nothing about the bars.
        if black is not None and number < len(black) and black[number] >= BLACK_PICTURE:
            # Not counted.
            continue
        # One more picture judged.
        judged += 1
        # It agrees when it has bars and they are the run's.
        if bars[number] is not None and _same(bars[number], run['bars']):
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
        # Say why, in the reason's own words.
        raise ValueError(source['reason'])
    # The picture times in seconds, the file's own.
    seconds = source['seconds']
    # Which pictures to take: a quarter, half and three quarters of the way through the stretch, in time.
    wanted = []
    # The three shares.
    for share in (1, 2, 3):
        # The time, whole nanoseconds.
        moment = run['startNs'] + (run['endNs'] - run['startNs']) * share // 4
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
    return dict(run, crop=box, bars=inward, text=offer['text'], before=pictures[middle], after=after,
                pictureSize={'width': width, 'height': height})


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
    # The video stream and its stored size and rotation.
    index = chapter_signals.chapter_files.probe_summary(job['source'], tools)['videoIndex']
    stored_w, stored_h, turn = chapter_signals.stream_size(job['source'], tools, index)
    # A turned picture's bars would be in other pixels than the file stores: not offered.
    if turn % 360 != 0:
        # Plain sentence.
        raise ValueError('The pictures of this file are stored turned, so black bars are not looked for.')
    # The bars of every picture, and the stretches of two seconds or more.
    bars = picture_bars(found.crop, look[0], look[1])
    runs = find_runs(found.times, bars, found.black, look)
    # Notes for the person.
    notes = list(answer.get('notes') or [])
    # The file's facts, read once for every stretch, and the start of the file for the time origin.
    source = chapter_pictures.frame_source(job['source'], tools) if runs else None
    origin = file_start_ns(job['source'], tools) if runs else 0
    # The measured stretches.
    measured = []
    # Each stretch is checked at full size.
    for run in runs:
        # A stop between stretches ends the job.
        if chapter_signals.stop_requested.is_set():
            # Nothing half measured is shown.
            raise chapter_signals.Stopped('Stopped at your request.')
        # Measure it; None when it no longer qualifies.
        done = refine(job['source'], index, run, (stored_w, stored_h), tools, folder, source)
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
