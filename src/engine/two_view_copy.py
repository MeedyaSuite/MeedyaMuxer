# Keep 3D video with two views (one per eye) whole when macOS copies it: put the original picture descriptions back, then prove it.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
#
# What this file is for: the macOS whole copy (AppleAudioCopy, "Copying with macOS") keeps the pictures, the picture
# description numbers, the timed-metadata ('mebx') samples, their timing and their link to the video. But it rewrites the
# sample-description box ('stsd') of the video track and of the metadata track: in MOV it loses the Apple eye boxes ('vexu'),
# it changes the colour box, and the 'mebx' description comes out in a form this project's box reader cannot parse. This
# module (1) finds the two-view video tracks and the metadata tracks tied to them, (2) writes the source's own 'stsd' box
# back over the copy's, byte for byte, and (3) proves the copy matches the source: descriptions, which description each
# sample uses, sample count and sizes, each sample's time, the 'cdsc' link and the metadata sample bytes. The pictures are
# never touched; the packet hash check of the whole copy proves them.
#
# Tracks are matched by POSITION (the first 'trak' box of the source with the first of the copy), because the macOS copy
# keeps the track order but can renumber the track IDs. D-287 (decision), #444 (work package P1), #457 (the build 74 fault).
"""Put back and check the picture descriptions of two-view (MV-HEVC) video in a whole copy made by macOS."""
# Fraction gives exact times, so no rounding error can hide a shift.
from fractions import Fraction
# Logging records files that could not be read for the maintainer without stopping the job.
import logging
# Path is the object-style file path type.
from pathlib import Path
# struct reads and writes the big-endian numbers inside boxes.
import struct

# The project's box helpers: atoms walks child boxes, encode_boxes builds a list, mp4_movie_index finds the movie index and
# mp4_track_header reads a track's ID.
from library_metadata import atoms, box, encode_boxes, mp4_movie_index, mp4_track_header
# Sample table reading shared with picture-shape writing: _tables finds the media and sample table boxes; sample_table reads offsets, sizes and description numbers.
import picture_shapes
# Whether a file holds a second view, used to fail closed when its tracks cannot be listed.
from video_preservation import has_two_views
# The project's own list of user data entries that are not recording details.
import recording_details

# The module's logger.
LOG = logging.getLogger(__name__)
# Handler type of a video track and of a timed-metadata track, as written in the 'hdlr' box.
VIDEO_HANDLER, META_HANDLER = b'vide', b'meta'


# Read the child boxes of the movie index, and whether it is the last box in the file. Input: path. Output: (offset of the index, is it last, list of (type, payload)). Raises ValueError when the file has no single movie index.
def read_movie(path):
    # Open read-only; the media data is not read here.
    with Path(path).open('rb') as file:
        # Offset, at-end flag and children, as the project's helper returns them.
        return mp4_movie_index(file)


# The tracks of a movie in file order. Input: movie children. Output: list of the child lists of each 'trak' box.
def track_list(movie):
    # Every 'trak' child, parsed once into its own children, in the order the file holds them.
    return [list(atoms(payload)) for kind, payload in movie if kind == b'trak']


# The handler type of a track ('vide', 'soun', 'meta'...). Input: track children. Output: 4 bytes, or b'' when there is none.
def handler_of(children):
    # The media box holds the handler box.
    media = dict(atoms(dict(children).get(b'mdia', b'')))
    # Bytes 8 to 12 of the 'hdlr' payload are the handler type (after version/flags and pre-defined).
    return media.get(b'hdlr', b'')[8:12]


# The raw 'stsd' (sample descriptions) payload of a track. Input: track children. Output: bytes. Raises ValueError when the track has none.
def stsd_of(children):
    # Descend mdia, minf, stbl (picture_shapes does that) and take the description box.
    stbl = dict(picture_shapes._tables(children)[1])
    # A track without descriptions cannot be compared.
    if b'stsd' not in stbl:
        # Plain words for the caller to wrap.
        raise ValueError('a track has no sample descriptions')
    # The payload, version and flags first.
    return stbl[b'stsd']


# True when a video sample entry belongs to two-view video: it holds the second-view configuration box 'lhvC'. Input: the entry payload. The first 78 bytes are the fixed picture fields.
def is_two_view_entry(payload):
    # Too short for the fixed fields: not a picture description.
    if len(payload) < 78:
        # So not two-view.
        return False
    # The second-view configuration box marks the extra layer.
    return any(kind == b'lhvC' for kind, _ in atoms(payload[78:]))


# The track IDs a track's 'tref' box lists under one reference kind. Input: track children, the kind (such as b'cdsc'). Output: list of integers.
def references(children, kind):
    # The track reference box, if any, as a dict by kind.
    data = dict(atoms(dict(children).get(b'tref', b''))).get(kind, b'')
    # The payload is a list of 4-byte track IDs.
    return [struct.unpack_from('>I', data, at)[0] for at in range(0, len(data) - 3, 4)]


# Find the two-view video tracks and the Apple metadata tracks that describe them, by position. Input: path of an MP4 or MOV. Output: (video positions, metadata positions), two sets of numbers counted from 0 among the 'trak' boxes; both empty when the file is not two-view or cannot be read (the reason is logged and the older checks then decide what happens).
def two_view_tracks(path):
    # Reading may fail for damaged or odd files.
    try:
        # The tracks in file order.
        tracks = track_list(read_movie(path)[2])
        # Track ID to position, for turning links into positions.
        place = {mp4_track_header(children)[0]: number for number, children in enumerate(tracks)}
        # Video tracks with at least one two-view description.
        video = {number for number, children in enumerate(tracks) if handler_of(children) == VIDEO_HANDLER
                 and any(is_two_view_entry(payload) for _, payload in atoms(stsd_of(children)[8:]))}
        # Timed-metadata tracks whose description is 'mebx' and whose 'cdsc' link points only at two-view video tracks.
        meta = {number for number, children in enumerate(tracks) if handler_of(children) == META_HANDLER
                and any(kind == b'mebx' for kind, _ in atoms(stsd_of(children)[8:]))
                and references(children, b'cdsc') and {place.get(target) for target in references(children, b'cdsc')} <= video}
    # Anything unreadable means "not two-view" here; the other checks report damaged files.
    except (ValueError, KeyError, struct.error, RuntimeError):
        # Log it with the stack for the maintainer.
        LOG.info('The 3D tracks of %s could not be found.', path, exc_info=True)
        # Nothing is carried and nothing is checked.
        return set(), set()
    # The two sets.
    return video, meta


# The chapter list box ('chpl', the Nero style used by MP4 files such as the Avatar film) held in the user data of a movie index. Every user data box of the movie is looked at, not only the first. Input: the movie's child boxes. Output: the 'chpl' payload, or None when the movie has no such box or its user data cannot be read as a clean list of boxes (then no chapters can be read, and the other checks remain the net).
def chapter_box(movie):
    # Each user data box of the movie, in order.
    for kind, payload in movie:
        # Only the movie's own user data holds the chapter box.
        if kind != b'udta':
            # Next child.
            continue
        # Stray bytes or a bad size make the list unreadable.
        try:
            # The first chapter box inside this user data box, if any.
            found = next((inner for name, inner in atoms(payload) if name == b'chpl'), None)
        # An unreadable user data box holds no chapters that can be read.
        except ValueError:
            # Look at the next user data box.
            continue
        # Stop at the first chapter box found.
        if found is not None:
            # Return its payload.
            return found
    # No readable chapter box anywhere.
    return None


# User data boxes that are not carried or checked here: padding ('free', 'skip'), streaming hints and a player's window and playback state (the project's own list of entries that are not recording details), the chapter list (put back and checked as chapters, #481), and 'meta' (an Apple list or keyed box whose handler field macOS changes; the recording-details code restores and names those, and a real Apple keyed box could not be measured without a real file, #482).
UDTA_SKIP = recording_details.NOT_DETAILS | {b'chpl', b'meta'}
# Boxes macOS converts instead of dropping when a QuickTime movie is written as MP4: the QuickTime title ('(c)nam') becomes the MP4 title box ('titl'); the QuickTime location ('(c)xyz') becomes the MP4 location box ('loci'). Measured on macOS 27 for #482.
CONVERTED = {b'\xa9nam': b'titl', b'\xa9xyz': b'loci'}


# The readable user data boxes of a movie, as a list of (type, payload) in file order. A user data box that cannot be read as a clean list of boxes contributes nothing (nothing in it can be relied on). Input: the movie's child boxes.
def user_data(movie):
    # The collected boxes.
    found = []
    # Each user data box of the movie.
    for kind, payload in movie:
        # Only user data boxes.
        if kind != b'udta':
            # Next child.
            continue
        # Stray bytes or a bad size make a box unreadable.
        try:
            # Read all of its children first, so a half-readable box adds nothing.
            found.extend(list(atoms(payload)))
        # Leave the unreadable box out.
        except ValueError:
            # Next child.
            continue
    # Everything readable.
    return found


# The plain text of a title box, so a QuickTime title and an MP4 title can be compared. Input: the box type and payload. Output: the text bytes, or None when the box is not a title or is too short.
def title_text(kind, payload):
    # QuickTime title: two bytes of length, two of language, then the text.
    if kind == b'\xa9nam' and len(payload) >= 4:
        # The text.
        return payload[4:]
    # MP4 title: version and flags (4), a packed language (2), then the text with a zero byte at its end.
    if kind == b'titl' and len(payload) >= 6:
        # The text without the zero byte.
        return payload[6:].rstrip(b'\x00')
    # Not a title.
    return None


# Whether the copy holds one source user data box faithfully: the very same box (type and bytes), or the form macOS converts it to. Input: the source box and the copy's boxes (a list of (type, payload)). Output: True or False.
def held(box_pair, copy_boxes):
    # The box's type and bytes.
    kind, payload = box_pair
    # The same bytes in the copy.
    if box_pair in copy_boxes:
        # Carried unchanged.
        return True
    # A title is held when the copy's title box says the same words.
    if kind == b'\xa9nam':
        # The words of the source title, compared with each title of the copy.
        return any(title_text(kind, payload) == title_text(other, body) for other, body in copy_boxes if other == b'titl')
    # A location is held when the copy has the converted location box (measured; its fields are not compared).
    if kind == b'\xa9xyz':
        # Any converted location box.
        return any(other == b'loci' for other, _ in copy_boxes)
    # Neither: it is missing.
    return False


# The source's user data boxes that the copy does not hold. Input: the source's movie children and the copy's. Output: list of (type, payload) in the source's order.
def missing_user_data(source_movie, copy_movie):
    # The copy's boxes once.
    have = user_data(copy_movie)
    # Every wanted source box that is not held. The 'held' test uses the copy as it is, so two equal source boxes both need to be there only once.
    return [pair for pair in user_data(source_movie) if pair[0] not in UDTA_SKIP and not held(pair, have)]


# Write boxes into the user data of the copy's movie children, in place in the list, without ever adding a second user data box next to a damaged one (#484). The first readable user data box is used. When there is none but a damaged one exists, the damaged one is replaced where it stands (its bytes cannot be read, so nothing readable is lost). When the copy has none at all, one is added. Input: the copy's movie children (changed), the boxes to add and the box types to replace. Output: True when the list was changed.
def merge_user_data(copy_movie, add, replace=()):
    # Where a readable box is, and where a damaged one is (None when there is none).
    readable = damaged = None
    # Look at each user data box in order.
    for place, (kind, payload) in enumerate(copy_movie):
        # Only user data boxes.
        if kind != b'udta':
            # Next child.
            continue
        # A readable box.
        try:
            # Its children.
            inner = list(atoms(payload))
        # An unreadable box: remember the first one.
        except ValueError:
            # Keep only the first damaged place.
            damaged = place if damaged is None else damaged
            # Next child.
            continue
        # Use the first readable box.
        readable = place
        # Stop looking.
        break
    # Nothing readable: replace the damaged box, else add a new one.
    if readable is None:
        # The new box holds only what is added.
        new = encode_boxes(list(add))
        # Replace the damaged one where it stands.
        if damaged is not None:
            # Same position, so no second user data box appears.
            copy_movie[damaged] = b'udta', new
        else:
            # No user data at all: add one.
            copy_movie.append((b'udta', new))
        # Changed.
        return True
    # Keep what is there except the types being replaced, then add the new boxes.
    keep = [pair for pair in inner if pair[0] not in replace]
    # The new payload.
    new = encode_boxes(keep + list(add))
    # Nothing changes when the bytes are the same.
    if new == copy_movie[readable][1]:
        # Unchanged.
        return False
    # Write it back in place.
    copy_movie[readable] = b'udta', new
    # Changed.
    return True


# Put the source's other user data boxes (title, name, location, camera maker's boxes, ...) into the copy, byte for byte, where the copy lacks them. macOS drops the whole user data when the copy is MOV or the source is MOV, and drops some boxes for MP4 (#482). Boxes held in macOS's converted form are not added a second time. Input: the source's movie children and the copy's (changed). Output: True when the list was changed.
def carry_user_data(source_movie, copy_movie):
    # What is missing.
    wanted = missing_user_data(source_movie, copy_movie)
    # Nothing to put back.
    if not wanted:
        # Unchanged.
        return False
    # Add them to the copy's user data.
    return merge_user_data(copy_movie, wanted)


# The plain names of the source's user data boxes that a copy still does not hold. Used before the job asks the person to agree to losses, and again by the check. Input: source path and copy path. Output: list of short names, in the source's order; empty when nothing is missing or either file cannot be read (the check then refuses on its own).
def user_data_losses(source, copy):
    # Read both movie indexes.
    try:
        # What is missing, from the children of both.
        lost = missing_user_data(read_movie(source)[2], read_movie(copy)[2])
    # Unreadable files are the check's business.
    except (ValueError, KeyError, struct.error):
        # No names.
        return []
    # The names, once each, in order; the type is shown as text (Mac Roman holds the (c) sign).
    names = []
    # Each missing box.
    for kind, _ in lost:
        # How a person would read the type.
        name = f"the '{kind.decode('mac_roman', 'replace')}' box in the user data"
        # Once each.
        if name not in names:
            # Add it.
            names.append(name)
    # The list.
    return names


# Put the source's chapter box into the movie children of the copy, in place in the list. macOS keeps it for MP4 to MP4 but drops the whole user data when it writes MOV or reads a MOV, so the chapters would vanish (#481). A damaged user data box in the copy is replaced, never joined by a second one (#484). Input: the source's movie children and the copy's (a list that is changed). Output: True when the list was changed.
def put_back_chapters(source_movie, copy_movie):
    # What the source holds, and what the copy holds now.
    wanted, have = chapter_box(source_movie), chapter_box(copy_movie)
    # Nothing to put back, or the copy is already exact.
    if wanted is None or wanted == have:
        # Leave the list as it is.
        return False
    # Replace any chapter box and put the new one last, byte for byte.
    return merge_user_data(copy_movie, [(b'chpl', wanted)], replace={b'chpl'})


# Put the source's picture descriptions into the copy's two-view tracks, in place. Input: the source path and the copy path. The copy's movie index must be the last box of the file. Output: the number of tracks changed. Raises ValueError, in plain words, when the copy cannot be matched with the source (index not last, different number of tracks, a different handler type or a different number of descriptions); nothing is written then.
def carry_descriptions(source, copy):
    # The source's two-view video tracks and the metadata tracks tied to them.
    video, meta = two_view_tracks(source)
    # The source's own tracks, whose description boxes are written into the copy.
    wanted = track_list(read_movie(source)[2])
    # The tracks to change, in order.
    chosen = sorted(video | meta)
    # Nothing to do when the source is not two-view.
    if not chosen:
        # No track changed.
        return 0
    # Open the copy for reading and writing without truncating.
    with Path(copy).open('r+b') as file:
        # Where the index starts, whether it is last, and its children.
        offset, at_end, movie = mp4_movie_index(file)
        # Rewriting the index in place is only safe when nothing follows it.
        if not at_end:
            # Refuse in plain words.
            raise ValueError('The copy of the 3D video needs the movie index at the end of the file.')
        # How many tracks the copy has, counted as the source's tracks are.
        found = sum(1 for kind, _ in movie if kind == b'trak')
        # The track order is what the matching relies on.
        if found != len(wanted):
            # Refuse in plain words.
            raise ValueError('The copy of the 3D video does not have the same number of tracks as the original.')
        # Position among the 'trak' boxes, counted as the loop goes.
        position = -1
        # Each child of the movie index, with its place so a changed track can be put back.
        for place, (kind, payload) in enumerate(movie):
            # Only tracks are changed.
            if kind != b'trak':
                # Next child.
                continue
            # This track's position.
            position += 1
            # Tracks that are not two-view or its metadata stay as they are.
            if position not in chosen:
                # Next child.
                continue
            # The copy's track, and the source's description box to put in.
            children, replacement = list(atoms(payload)), stsd_of(wanted[position])
            # The macOS copy must keep the kind of each track.
            if handler_of(children) != handler_of(wanted[position]):
                # Refuse in plain words, counting tracks from 1 as a person would.
                raise ValueError(f'Track {position + 1} of the copy is not the same kind of track as in the original.')
            # The entry count is the four bytes after version and flags; the descriptions themselves are not parsed, because the copy's metadata descriptions are in a form this project cannot read.
            if struct.unpack_from('>I', stsd_of(children), 4)[0] != struct.unpack_from('>I', replacement, 4)[0]:
                # Refuse in plain words.
                raise ValueError(f'Track {position + 1} of the copy has a different number of picture or data descriptions than the original.')
            # Put the track back in the movie with the source's description box.
            movie[place] = kind, encode_boxes(swap_descriptions(children, replacement))
        # The source's movie children, read once.
        source_movie = read_movie(source)[2]
        # Other user data boxes (title, name, location, XTRA...) that macOS drops are put back first (#482).
        carry_user_data(source_movie, movie)
        # Chapters in a 'chpl' box are dropped by some macOS copies; write the source's back (#481).
        put_back_chapters(source_movie, movie)
        # Go back to where the index began.
        file.seek(offset)
        # Write the new index over the old one.
        file.write(box(b'moov', encode_boxes(movie)))
        # The new index may be shorter than the old one; cut off what is left.
        file.truncate()
    # How many tracks were put back.
    return len(chosen)


# Replace the 'stsd' box inside a track's children (mdia, minf, stbl), keeping every other box byte for byte. Input: track children and the new 'stsd' payload. Output: the new list of track children.
def swap_descriptions(children, replacement):
    # The rebuilt children.
    result = []
    # Each child of the track.
    for kind, payload in children:
        # Only the media box leads to the description box.
        if kind == b'mdia':
            # Its children, with the media information box rebuilt.
            media = []
            # Each child of the media box.
            for inner, content in atoms(payload):
                # Only the media information box holds the sample table.
                if inner == b'minf':
                    # Its children, with the sample table rebuilt.
                    info = []
                    # Each child of the media information box.
                    for name, part in atoms(content):
                        # Only the sample table holds the descriptions.
                        if name == b'stbl':
                            # Swap the description box and keep the rest.
                            part = encode_boxes([(key, replacement if key == b'stsd' else value) for key, value in atoms(part)])
                        # Keep the box, changed or not.
                        info.append((name, part))
                    # Re-encode the media information box.
                    content = encode_boxes(info)
                # Keep the box, changed or not.
                media.append((inner, content))
            # Re-encode the media box.
            payload = encode_boxes(media)
        # Keep the child, changed or not.
        result.append((kind, payload))
    # The new children.
    return result


# Read numbers from a header box by version. Inputs: payload, and the offsets and widths for version 0 and version 1. Output: the unsigned number.
def header_number(payload, offset0, offset1, wide0=4, wide1=8):
    # Version 1 headers use 64-bit times and durations; version 0 uses 32-bit.
    offset, wide = (offset0, wide0) if payload[0] == 0 else (offset1, wide1)
    # Read big-endian unsigned of that width.
    return int.from_bytes(payload[offset:offset + wide], 'big')


# The timescale of the movie ('mvhd'): ticks per second. Input: movie children.
def movie_timescale(movie):
    # The movie header: timescale at byte 12 (version 0) or 20 (version 1).
    return header_number(dict(movie)[b'mvhd'], 12, 20, 4, 4)


# The media timescale of a track from its 'mdhd' box: ticks per second. Input: track children.
def media_timescale(children):
    # The media header box.
    mdhd = dict(atoms(dict(children)[b'mdia']))[b'mdhd']
    # Timescale at byte 12 (version 0) or 20 (version 1).
    return header_number(mdhd, 12, 20, 4, 4)


# Where a track starts on the movie's time line, in seconds, from its edit list. Input: track children, movie timescale, media timescale. Output: Fraction; positive when an empty edit leads the track, negative when the start of its media is skipped; 0 without an edit list. Raises ValueError for an edit list that is not understood (a gap after the start, or several stretches of media), so it is refused rather than guessed.
def presentation_offset(children, movie_scale, media_scale):
    # The edit list box, if the track has one.
    elst = dict(atoms(dict(children).get(b'edts', b''))).get(b'elst')
    # Without an edit list the track plays from its first sample at once.
    if elst is None:
        # No shift.
        return Fraction(0)
    # Version 1 uses 64-bit durations and media times.
    version, count = elst[0], struct.unpack_from('>I', elst, 4)[0]
    # Time spent in empty edits, and the media times of real edits.
    lead, real = Fraction(0), []
    # Read each row.
    for number in range(count):
        # Version 0 rows are 12 bytes, version 1 rows are 20.
        duration, media_time = struct.unpack_from('>Ii', elst, 8 + 12 * number) if version == 0 else struct.unpack_from('>Qq', elst, 8 + 20 * number)
        # An empty edit (media time -1) before the first real edit delays the start.
        if media_time == -1:
            # A gap after real media would be a hole, not a delayed start: not understood.
            if real:
                # Refuse in plain words.
                raise ValueError('an edit list with a gap after the start is not understood')
            # Add the gap in seconds.
            lead += Fraction(duration, movie_scale)
        else:
            # A real stretch of media.
            real.append(media_time)
    # More than one real stretch means a cut-up track, which is not understood here.
    if len(real) > 1:
        # Refuse in plain words.
        raise ValueError('an edit list with several stretches of media is not understood')
    # The lead delays the start; the first media time is skipped.
    return lead - Fraction(real[0] if real else 0, media_scale)


# Expand the (count, value) rows of an 'stts' or 'ctts' body into one value per sample. Input: the body and whether values are signed. Output: list of integers.
def expand(body, signed=False):
    # The result.
    values = []
    # Each row.
    for number in range(struct.unpack_from('>I', body, 4)[0]):
        # Count and value.
        count, value = struct.unpack_from('>Ii' if signed else '>II', body, 8 + 8 * number)
        # Repeat the value.
        values += [value] * count
    # One value per sample.
    return values


# Each sample's presentation time, in seconds on the movie's time line. Input: track children, movie timescale. Output: list of Fractions in sample order. Uses the decode times ('stts'), the picture reorder offsets ('ctts') and the edit list. Only for comparing two files, never for writing one.
def sample_times(children, movie_scale):
    # The sample table children by box type.
    stbl = dict(picture_shapes._tables(children)[1])
    # The media timescale.
    scale = media_timescale(children)
    # One decode delta per sample, turned into the time each sample starts.
    decode, now = [], 0
    # Each delta moves the clock on.
    for delta in expand(stbl[b'stts']):
        # This sample starts now.
        decode.append(now)
        # The next starts one delta later.
        now += delta
    # Composition offsets, one per sample; none without a 'ctts' box. They are read as signed numbers whatever the box version says: the macOS copy to MOV writes a version 0 box that holds a negative offset as a huge unsigned number (measured on a real slice: -2000 became 4294965296), and FFmpeg and AVFoundation both read it as negative.
    offsets = expand(stbl[b'ctts'], True) if b'ctts' in stbl else [0] * len(decode)
    # The edit list's shift.
    shift = presentation_offset(children, movie_scale, scale)
    # Seconds for each sample (zip stops at the shorter list, and the sample counts are compared separately).
    return [Fraction(d + o, scale) + shift for d, o in zip(decode, offsets)]


# Read the bytes of every sample of a track from a file. Input: path, offsets, sizes. Output: list of bytes. Used only for the small metadata tracks.
def read_samples(path, offsets, sizes):
    # Open read-only.
    with Path(path).open('rb') as file:
        # Collect the samples in order.
        found = []
        # Each sample.
        for offset, size in zip(offsets, sizes):
            # Go to it.
            file.seek(offset)
            # Read it.
            found.append(file.read(size))
    # All the samples.
    return found


# Prove that a copy kept everything of the two-view video. Inputs: source path, copy path, and the names (from user_data_losses) of user data boxes the person agreed to leave out. Raises RuntimeError in plain words for the first difference found, naming the track (counted from 1) and what differs; returns None when everything matches. Does nothing when the source holds no two-view video. Reads picture sizes but not picture bytes (the whole-copy packet hash check proves those); reads the bytes of the metadata tracks.
def verify_two_view_copy(source, copy, agreed=()):
    # The source's two-view video tracks and the metadata tracks tied to them.
    video, meta = two_view_tracks(source)
    # Not two-view: nothing to prove here, unless the file says it has two views and the tracks could not be found (fail closed).
    if not video:
        # A source with a second-view box whose tracks could not be listed must not pass unchecked.
        if has_two_views(source):
            # Refuse in plain words.
            raise RuntimeError('The 3D video could not be matched with its tracks to check the copy. Nothing was saved.')
        # Return quietly.
        return
    # Read both movie indexes; a file that cannot be read cannot be proved.
    try:
        # The source's and the copy's movie children.
        s_movie, c_movie = read_movie(source)[2], read_movie(copy)[2]
        # Their tracks in file order.
        s_tracks, c_tracks = track_list(s_movie), track_list(c_movie)
        # Their movie timescales.
        s_scale, c_scale = movie_timescale(s_movie), movie_timescale(c_movie)
    # Damage or missing boxes.
    except (ValueError, KeyError, struct.error) as error:
        # Say so in plain words.
        raise RuntimeError(f'The copy of the 3D video could not be read back to check it ({error}). Nothing was saved.') from error
    # The same number of tracks, so positions can be matched.
    if len(s_tracks) != len(c_tracks):
        # Refuse.
        raise RuntimeError('The copy of the 3D video does not have the same number of tracks as the original. Nothing was saved.')
    # The chapter list ('chpl' box) must be the source's, byte for byte, when the source has one (#481).
    if chapter_box(s_movie) is not None and chapter_box(s_movie) != chapter_box(c_movie):
        # Refuse in plain words.
        raise RuntimeError('The chapters of the 3D video are different in the copy. Nothing was saved.')
    # Every other user data box of the source must be in the copy unchanged (or in macOS's converted form), unless the person agreed to leave it out (#482).
    if missing := [name for name in user_data_losses(source, copy) if name not in agreed]:
        # Refuse in plain words.
        raise RuntimeError(f'The copy of the 3D video does not hold {", ".join(missing)}. Nothing was saved.')
    # Track ID to position in the copy, for reading its links.
    c_place = {mp4_track_header(children)[0]: number for number, children in enumerate(c_tracks)}
    # Track ID to position in the source.
    s_place = {mp4_track_header(children)[0]: number for number, children in enumerate(s_tracks)}
    # Each two-view video track and each metadata track, in file order.
    for position in sorted(video | meta):
        # What a person would call it, counting from 1.
        name = f'Track {position + 1} ({"3D video" if position in video else "3D metadata"})'
        # Both tracks' children.
        s_children, c_children = s_tracks[position], c_tracks[position]
        # Read the track in a way that turns any damage into a plain refusal.
        try:
            # The handler type must match.
            if handler_of(s_children) != handler_of(c_children):
                # Refuse.
                raise RuntimeError(f'{name} is not the same kind of track in the copy. Nothing was saved.')
            # The description box bytes must be identical: this is where the Dolby Vision, eye, second-view, colour, clean aperture and metadata key boxes live.
            if stsd_of(s_children) != stsd_of(c_children):
                # Refuse.
                raise RuntimeError(f'{name} has different picture or data descriptions in the copy (the 3D, eye order or Dolby Vision boxes differ). Nothing was saved.')
            # Offsets, sizes and description numbers of every sample; the descriptions are equal now, so they can be parsed.
            s_table = picture_shapes.sample_table(picture_shapes._tables(s_children)[1])
            # The same for the copy.
            c_table = picture_shapes.sample_table(picture_shapes._tables(c_children)[1])
            # The number of samples and their sizes.
            if s_table[1] != c_table[1]:
                # Refuse.
                raise RuntimeError(f'{name} has a different number or size of samples in the copy. Nothing was saved.')
            # Which description each sample uses.
            if s_table[2] != c_table[2]:
                # Refuse.
                raise RuntimeError(f'{name} uses a different description for some of its samples in the copy. Nothing was saved.')
            # Every sample's time, from the decode times, the reorder offsets and the edit list.
            s_times, c_times = sample_times(s_children, s_scale), sample_times(c_children, c_scale)
            # One tick of the track's own time scale, the finest step either file can state.
            tick = Fraction(1, min(media_timescale(s_children), media_timescale(c_children)))
            # Any sample off by more than one tick means the timing changed.
            if len(s_times) != len(c_times) or any(abs(a - b) > tick for a, b in zip(s_times, c_times)):
                # Refuse.
                raise RuntimeError(f'{name} plays its samples at different times in the copy. Nothing was saved.')
        # A table that cannot be read cannot be proved.
        except (ValueError, KeyError, struct.error) as error:
            # Say so in plain words.
            raise RuntimeError(f'{name} could not be read back to check it ({error}). Nothing was saved.') from error
        # Only the metadata tracks have their link and sample bytes compared here.
        if position in meta:
            # The source's link, as positions; a target missing from the file counts as -1 so it cannot match.
            wanted = [s_place.get(target, -1) for target in references(s_children, b'cdsc')]
            # The copy's link, as positions.
            found = [c_place.get(target, -1) for target in references(c_children, b'cdsc')]
            # They must point at the same tracks.
            if wanted != found:
                # Refuse.
                raise RuntimeError(f'{name} is no longer linked to its video in the copy. Nothing was saved.')
            # The bytes of every metadata sample must be identical.
            if read_samples(source, s_table[0], s_table[1]) != read_samples(copy, c_table[0], c_table[1]):
                # Refuse.
                raise RuntimeError(f'{name} holds different data in the copy. Nothing was saved.')


# What a track's name is, as bytes, from the payload of its media handler box ('hdlr'). Input: the payload. Output: the name bytes, without any length byte or zero byte. A QuickTime handler (component type 'mhlr') holds a length byte then the name; an MP4 handler holds the name then a zero byte.
def handler_name(payload):
    # The name starts after version/flags (4), component type (4), handler type (4), manufacturer, flags and mask (12).
    text = payload[24:]
    # A QuickTime media handler stores the name behind a length byte.
    if payload[4:8] == b'mhlr' and text:
        # The length byte says how long the name is; a length that runs past the box is read as "the rest".
        return text[1:1 + text[0]]
    # An MP4 name ends at the first zero byte (or at the end of the box).
    return text.split(b'\x00', 1)[0]


# The media handler box payload for a name, in the form the file already uses. Input: the file's existing payload (its first 24 bytes are kept) and the name bytes. Output: the new payload, or None when the name cannot be written in that form (a QuickTime name is limited to 255 bytes by its length byte).
def handler_payload(payload, name):
    # QuickTime form: length byte then the name.
    if payload[4:8] == b'mhlr':
        # A name over 255 bytes does not fit the length byte; the caller reports it as lost.
        return None if len(name) > 255 else payload[:24] + bytes([len(name)]) + name
    # MP4 form: the name then a zero byte.
    return payload[:24] + name + b'\x00'


# The media handler box payload of a track. Input: track children. Output: bytes, or b'' when the track has none.
def media_handler(children):
    # The media box holds the handler box (the data handler inside 'minf' is a different box and is not looked at).
    return dict(atoms(dict(children).get(b'mdia', b''))).get(b'hdlr', b'')


# Put the source's track names (media handler names) into the copy, in place, for every track whose name differs. The macOS copy renames every track ("Core Media Audio"), which is a silent loss for the person (#456, build 74). Tracks are matched by position. Input: the source and copy paths. Output: the list of track numbers (counted from 1) whose name is still different afterwards because it could not be put back (a QuickTime name over 255 bytes, an unreadable index or a different number of tracks); the caller names those to the person. Nothing is written when no name differs. Never raises for a file it cannot match; the reason is logged.
def carry_handler_names(source, copy):
    # Reading may fail for damaged or odd files.
    try:
        # The source's tracks and their media handler boxes, in file order.
        wanted = [media_handler(children) for children in track_list(read_movie(source)[2])]
        # Open the copy for reading and writing without truncating.
        with Path(copy).open('r+b') as file:
            # Where the index starts, whether it is last, and its children.
            offset, at_end, movie = mp4_movie_index(file)
            # The copy's tracks in file order.
            found = [place for place, (kind, _) in enumerate(movie) if kind == b'trak']
            # A different number of tracks cannot be matched by position.
            if len(found) != len(wanted):
                # Say so in the log; the caller then asks the person about every name that differs.
                LOG.info('The track names of %s could not be matched: %d tracks, %d in the original.', copy, len(found), len(wanted))
                # Every track is left as it is and counted as not put back.
                return list(range(1, len(found) + 1))
            # Tracks whose name could not be put back, counted from 1.
            unwritten = []
            # Whether the index must be written again.
            changed = False
            # Each track of the copy with its number from 0.
            for number, place in enumerate(found):
                # The copy's track children and its handler box.
                children = list(atoms(movie[place][1]))
                have = media_handler(children)
                # A track without a handler box on either side has no name to carry.
                if not have or not wanted[number]:
                    # Next track.
                    continue
                # The name is already right.
                if handler_name(have) == handler_name(wanted[number]):
                    # Leave the box exactly as it is.
                    continue
                # The new box in the copy's own form.
                new = handler_payload(have, handler_name(wanted[number]))
                # A name that does not fit the copy's form is reported, not guessed.
                if new is None:
                    # Count it from 1 as a person would.
                    unwritten.append(number + 1)
                    # Next track.
                    continue
                # Rebuild the track with the new handler box, keeping every other box byte for byte.
                media = [(inner, new if inner == b'hdlr' else content) for inner, content in atoms(dict(children)[b'mdia'])]
                # Put the media box back in the track.
                movie[place] = b'trak', encode_boxes([(kind, encode_boxes(media) if kind == b'mdia' else payload) for kind, payload in children])
                # Remember to write the index.
                changed = True
            # Nothing to write: the file is not touched.
            if not changed:
                # Report only the names that could not be written.
                return unwritten
            # Rewriting the index in place is only safe when nothing follows it.
            if not at_end:
                # Log it; every changed name stays lost, so the caller asks the person.
                LOG.info('The track names of %s could not be put back: the movie index is not at the end.', copy)
                # Every track whose name differs is reported by the caller's comparison; say all were not written.
                return list(range(1, len(found) + 1))
            # Go back to where the index began.
            file.seek(offset)
            # Write the new index over the old one.
            file.write(box(b'moov', encode_boxes(movie)))
            # The new index may be shorter; cut off what is left.
            file.truncate()
            # Report the names that did not fit.
            return unwritten
    # Anything unreadable leaves the names as they are; the comparison afterwards reports each difference.
    except (ValueError, KeyError, struct.error, RuntimeError, OSError):
        # Log it with the stack for the maintainer.
        LOG.info('The track names of %s could not be put back.', copy, exc_info=True)
        # The caller cannot tell which tracks; None means "unknown".
        return None
