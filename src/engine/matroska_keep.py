# Put back what a Matroska copy loses, and name whatever could not be kept (D-058, D-046, D-032).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Path: src/engine/matroska_keep.py
#
# What this file is for: when an MKV is remuxed into another MKV, FFmpeg copies the compressed pictures and sound but rewrites
# or drops much of the surrounding Matroska structure (chapters, tags, attachments, links between files, many track
# properties). This module does two jobs. restore() (with header_edits, tag_document and friends) writes the source's structure
# back into the new file using MKVToolNix (mkvextract and mkvpropedit), which edits headers only and never touches the
# compressed data. differences() (with expected_losses) then reads both files element by element with matroska_details, without
# either tool, and names in plain words everything the new file does not hold as its source does, so the app can tell the
# person what could not be kept instead of silently losing it.
# How it fits: library_metadata.py (_matroska_edit_losses) and the remux worker call these functions; matroska_details.py is the
# low-level EBML reader; safe_xml.py parses the XML files MKVToolNix writes.
# Reading list: Matroska specification https://www.rfc-editor.org/rfc/rfc9559.html , EBML https://www.rfc-editor.org/rfc/rfc8794.html ,
# element list https://www.matroska.org/technical/elements.html , tagging https://www.matroska.org/technical/tagging.html ,
# chapters https://www.matroska.org/technical/chapters.html , attachments https://www.matroska.org/technical/attachments.html ,
# mkvpropedit https://mkvtoolnix.download/doc/mkvpropedit.html , mkvextract https://mkvtoolnix.download/doc/mkvextract.html

"""A remux of an MKV into an MKV keeps every Matroska feature.

FFmpeg copies the compressed data but rewrites or drops most of the rest: chapter sets, nested and linked
chapters, tags, attachment identifiers, links between files and many track properties. `restore` writes these
back from the source with MKVToolNix, which changes the headers only. `differences` then reads both files
element by element, without either tool, and names everything the new file does not hold as its source does.
"""
# Counter: a dict that counts items; used to compare tags and blocks as multisets (same items, same counts, order ignored).
import re
from collections import Counter
# deepcopy: a full independent copy of an XML element tree, so editing a copied tag leaves the source tag alone.
from copy import deepcopy
# datetime pieces for turning a Matroska date (nanoseconds since 2001-01-01) into a text date.
from datetime import datetime, timedelta, timezone
# json: writes the MKVToolNix options file in _restore_attachments.
import json
# Path: file and folder names as objects.
from pathlib import Path
# ElementTree: builds and writes the chapter and tag XML files that MKVToolNix reads.
from xml.etree import ElementTree

# matroska_details (imported as mkv) reads a file's Matroska elements into lists of (identity, value) pairs.
import matroska_details as mkv
# safe_xml parses XML with the dangerous features turned off (files from a source MKV are untrusted input).
import safe_xml
# Used to compare HEVC codec setup data ignoring the flags FFmpeg rewrites (see _same_setup).
from video_preservation import normalized_hevc_configuration

# Elements that describe how a file was written, not what it holds.
# They are ignored when comparing, because every remux legitimately changes them.
WRITER = {'MuxingApp', 'WritingApp', 'Duration'}
# Track elements that say where the track sits or how its blocks are packed.
# Ignored when comparing a track: a new file may number tracks and lace blocks differently without losing anything.
STORAGE = {'TrackNumber', 'FlagLacing'}
# What an element means when a file leaves it out.
# Matroska says a missing element has a default value; a file that spells the default out and one that omits it hold the same
# information, so _flat drops values equal to these defaults before comparing. Values follow the Matroska specification.
DEFAULTS = {
    'TimestampScale': 1000000,
    'FlagEnabled': 1, 'FlagDefault': 1, 'FlagForced': 0, 'FlagHearingImpaired': 0, 'FlagVisualImpaired': 0,
    'FlagTextDescriptions': 0, 'FlagOriginal': 0, 'FlagCommentary': 0, 'MaxBlockAdditionID': 0,
    'CodecDelay': 0, 'SeekPreRoll': 0, 'CodecDecodeAll': 1, 'MinCache': 0, 'TrackTimestampScale': 1.0,
    'FlagInterlaced': 0, 'FieldOrder': 2, 'StereoMode': 0, 'AlphaMode': 0, 'PixelCropBottom': 0,
    'PixelCropTop': 0, 'PixelCropLeft': 0, 'PixelCropRight': 0, 'DisplayUnit': 0, 'AspectRatioType': 0,
    'ProjectionType': 0, 'ProjectionPoseYaw': 0.0, 'ProjectionPosePitch': 0.0, 'ProjectionPoseRoll': 0.0,
    'MatrixCoefficients': 2, 'BitsPerChannel': 0, 'Range': 0, 'TransferCharacteristics': 2, 'Primaries': 2,
    'ChromaSitingHorz': 0, 'ChromaSitingVert': 0, 'Channels': 1, 'SamplingFrequency': 8000.0, 'Emphasis': 0,
    'EditionFlagHidden': 0, 'EditionFlagDefault': 0, 'EditionFlagOrdered': 0, 'ChapterFlagHidden': 0,
    'ChapterFlagEnabled': 1, 'ChapLanguage': 'eng', 'TargetTypeValue': 50, 'TagLanguage': 'und',
    'TagLanguageBCP47': 'und', 'TagDefault': 1,
}
# Each track property MKVToolNix can set, as {path of element names: property name}.
# The tables below map a Matroska element name inside the Video element to the mkvpropedit property name that sets it.
VIDEO = {'PixelCropLeft': 'pixel-crop-left', 'PixelCropTop': 'pixel-crop-top',
         'PixelCropRight': 'pixel-crop-right', 'PixelCropBottom': 'pixel-crop-bottom',
         'DisplayWidth': 'display-width', 'DisplayHeight': 'display-height', 'DisplayUnit': 'display-unit',
         'AspectRatioType': 'aspect-ratio-type', 'FlagInterlaced': 'interlaced', 'FieldOrder': 'field-order',
         'StereoMode': 'stereo-mode', 'AlphaMode': 'alpha-mode'}
# Elements inside Video > Colour (colour matrix, range, transfer function, primaries, HDR light levels).
COLOUR = {'MatrixCoefficients': 'color-matrix-coefficients', 'BitsPerChannel': 'color-bits-per-channel',
          'ChromaSubsamplingHorz': 'chroma-subsample-horizontal',
          'ChromaSubsamplingVert': 'chroma-subsample-vertical', 'CbSubsamplingHorz': 'cb-subsample-horizontal',
          'CbSubsamplingVert': 'cb-subsample-vertical', 'ChromaSitingHorz': 'chroma-siting-horizontal',
          'ChromaSitingVert': 'chroma-siting-vertical', 'Range': 'color-range',
          'TransferCharacteristics': 'color-transfer-characteristics', 'Primaries': 'color-primaries',
          'MaxCLL': 'max-content-light', 'MaxFALL': 'max-frame-light'}
# Elements inside Video > Colour > MasteringMetadata (HDR10 mastering display: colour primaries, white point, luminance).
MASTERING = {'PrimaryRChromaticityX': 'chromaticity-coordinates-red-x',
             'PrimaryRChromaticityY': 'chromaticity-coordinates-red-y',
             'PrimaryGChromaticityX': 'chromaticity-coordinates-green-x',
             'PrimaryGChromaticityY': 'chromaticity-coordinates-green-y',
             'PrimaryBChromaticityX': 'chromaticity-coordinates-blue-x',
             'PrimaryBChromaticityY': 'chromaticity-coordinates-blue-y',
             'WhitePointChromaticityX': 'white-coordinates-x', 'WhitePointChromaticityY': 'white-coordinates-y',
             'LuminanceMax': 'max-luminance', 'LuminanceMin': 'min-luminance'}
# Elements inside Video > Projection (360-degree and spherical video).
PROJECTION = {'ProjectionType': 'projection-type', 'ProjectionPrivate': 'projection-private',
              'ProjectionPoseYaw': 'projection-pose-yaw', 'ProjectionPosePitch': 'projection-pose-pitch',
              'ProjectionPoseRoll': 'projection-pose-roll'}
# Elements inside the Audio element (sample rate, channel count, bit depth).
AUDIO = {'SamplingFrequency': 'sampling-frequency', 'OutputSamplingFrequency': 'output-sampling-frequency',
         'Channels': 'channels', 'BitDepth': 'bit-depth', 'Emphasis': 'emphasis'}
# Every settable track property keyed by its path of element names (a tuple), merged from the tables above.
PROPERTIES = {
    # Properties directly on the track entry: a one-name path.
    **{(key,): value for key, value in {'CodecName': 'codec-name', 'DefaultDuration': 'default-duration',
                                          'CodecDelay': 'codec-delay'}.items()},
    # Dict displays with ** merge several dicts into one; the tuple prefix records where the element lives.
    **{('Video', key): value for key, value in VIDEO.items()},
    **{('Video', 'Colour', key): value for key, value in COLOUR.items()},
    **{('Video', 'Colour', 'MasteringMetadata', key): value for key, value in MASTERING.items()},
    **{('Video', 'Projection', key): value for key, value in PROJECTION.items()},
    **{('Audio', key): value for key, value in AUDIO.items()},
}
# Segment-information elements MKVToolNix can set, mapped to mkvpropedit's "--edit info" property names.
INFO_PROPERTIES = {'Title': 'title', 'SegmentUUID': 'segment-uid', 'PrevUUID': 'prev-uid', 'NextUUID': 'next-uid',
                   'SegmentFilename': 'segment-filename', 'PrevFilename': 'prev-filename',
                   'NextFilename': 'next-filename', 'DateUTC': 'date'}
# Track disposition names (as ffprobe calls them) mapped to (Matroska element, mkvpropedit property).
FLAGS = {'default': ('FlagDefault', 'flag-default'), 'forced': ('FlagForced', 'flag-forced'),
         'hearing_impaired': ('FlagHearingImpaired', 'flag-hearing-impaired'),
         'visual_impaired': ('FlagVisualImpaired', 'flag-visual-impaired'),
         'descriptions': ('FlagTextDescriptions', 'flag-text-descriptions'),
         'original': ('FlagOriginal', 'flag-original'), 'comment': ('FlagCommentary', 'flag-commentary')}
# The paths among PROPERTIES that sit under Video > Colour (including mastering metadata), used for converted pictures.
COLOUR_PATHS = tuple(path for path in PROPERTIES if path[:2] == ('Video', 'Colour'))
# What a converted or re-encoded track keeps of the track it replaces.
# Name, language, enabled flag and every disposition flag are set by the person or the source, not by the encoder.
IDENTITY = {'Name', 'Language', 'LanguageBCP47', 'FlagEnabled', *(element for element, _ in FLAGS.values())}
# Video properties that a re-encode does not decide: picture shape settings and projection are carried over from the source.
CONVERTED_VIDEO = {('Video', key) for key in VIDEO} | {('Video', 'Projection', key) for key in PROJECTION}
# The Matroska date origin: dates are stored as nanoseconds since 2001-01-01 00:00:00 UTC (not the Unix 1970 epoch).
DATE_ORIGIN = datetime(2001, 1, 1, tzinfo=timezone.utc)


# Track: the plan for one track of the new file, which says where it came from and what the job changed on purpose.
# Used by header_edits, track_identifiers, _track_losses and differences; plain data holder, no behaviour.
# Tags that count a track's data: MKVToolNix's statistics, with or without a language suffix.
STATISTIC = re.compile(r'(?:bps|duration|number_of_frames|number_of_bytes|_statistics_\w+?)(?:-[a-z]{3})?', re.I)


# Track tags that hold a name, which may name the old format of a re-encoded track.
NAME_TAGS = {'TITLE', 'HANDLER_NAME', 'NAME'}


def _stale_tracks(originals, tracks):
    """The source tracks whose sound was re-encoded, by identifier, each with how its name tags are rewritten (or
    None). Their statistics no longer describe the new file."""
    return {mkv.get(originals[plan.source], 'TrackUID'): plan.retitle for plan in tracks
            if plan.source is not None and 'Statistics' in plan.edited}


class Track:
    """One track of the new file: the source track it comes from, and what the job changed on purpose.

    source is the position of the track in the source file, or None for a track made from nothing.
    kind is 'copy', 'converted' (new compressed data in the same place), 'companion' (a further track made
    from the source one) or 'new'. flags holds {disposition: value} that differ from the source on purpose.
    name is the new name, or None to keep the source's own. edited names elements the user changed.
    """

    # __init__(source, kind, flags, name, edited): store the plan; flags defaults to a new empty dict (a mutable default argument would be shared), edited becomes a set for fast membership tests.
    def __init__(self, source=None, kind='new', flags=None, name=None, edited=(), retitle=None):
        # For a re-encoded track: how a name in its tags is rewritten.
        self.retitle = retitle
        # Tuple assignment stores the four simple fields at once; "flags or {}" gives each Track its own dict.
        self.source, self.kind, self.flags, self.name = source, kind, flags or {}, name
        # A set of element names (such as 'Name' or 'Language') exempt from loss reports because the person changed them.
        self.edited = set(edited)


# _value(element, path): follow a path of child names down a tree of elements, returning the final element or value (None if any step is missing).
# element is a list of (identity, value) pairs from matroska_details; path is a tuple of names such as ('Video', 'Colour', 'Range').
def _value(element, path):
    # Step down one name at a time.
    for name in path:
        # A missing step earlier on means the whole path is missing.
        if element is None:
            # None, which callers treat as "absent".
            return None
        # mkv.get returns the first child with that name (a nested list for a master element, a plain value for a leaf).
        element = mkv.get(element, name)
    # Whatever the last step found.
    return element


# _text(value): turn an element value into the text mkvpropedit expects on its command line.
def _text(value):
    # Binary data (such as a segment UID) is written as hexadecimal text.
    if isinstance(value, bytes):
        # bytes.hex() gives two hex digits per byte.
        return value.hex()
    # repr() of a float gives the shortest text that reads back as the same number, so no precision is lost.
    if isinstance(value, float):
        # For example repr(1.0) is '1.0'.
        return repr(value)
    # Integers and text use their normal text form.
    return str(value)


# ---------------------------------------------------------------------------------------------------------
# Writing back

# _date(nanoseconds): convert a Matroska date to the "YYYY-MM-DDTHH:MM:SSZ" text mkvpropedit accepts.
# Whole seconds only: mkvpropedit cannot write fractions, which is why restore() later sets the exact value with mkv.set_date.
def _date(nanoseconds):
    # Integer division drops the fraction of a second; timedelta adds that many seconds to the 2001 origin.
    when = DATE_ORIGIN + timedelta(seconds=nanoseconds // 1_000_000_000)
    # strftime formats it as an ISO 8601 UTC time ("Z" means UTC).
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


# header_edits(source, written, tracks): build the mkvpropedit options that give the new file the source's segment information and track properties.
# source and written are the MKV paths; tracks is the list of Track plans for the new file in order. Returns a list of command
# line words ('--edit', 'info', '--set', 'title=...', ...). Errors: RuntimeError when the new file has a different number of tracks
# than planned. Side effect: reads both files. mkvpropedit manual: https://mkvtoolnix.download/doc/mkvpropedit.html
def header_edits(source, written, tracks):
    """mkvpropedit options that give the new file the source's segment information and track properties."""
    # Read the structure of both files (segment info, tracks, chapters, tags, attachments).
    before, after = mkv.read(source), mkv.read(written)
    # Command words for the segment-information edit.
    information = []
    # Go through each settable segment element.
    for element, name in INFO_PROPERTIES.items():
        # wanted is the source's value, found the new file's value (None when absent).
        wanted, found = mkv.get(before[mkv.INFO], element), mkv.get(after[mkv.INFO], element)
        # A date already equal needs no edit.
        if element == 'DateUTC' and wanted == found:
            # mkvpropedit writes whole seconds only, so a date that is already right is left alone.
            continue
        # The source has a value: make the new file say the same.
        if wanted is not None:
            # DateUTC needs the text form; every other value uses _text.
            information += ['--set', f'{name}={_date(wanted) if element == "DateUTC" else _text(wanted)}']
        # The source has none but the new file has one: remove it, except the segment UID, which a file must keep.
        elif found is not None and element != 'SegmentUUID':
            # --delete removes the property.
            information += ['--delete', name]
    # Only add the "--edit info" part when there is something to change.
    options = ['--edit', 'info', *information] if information else []
    # Lists of track entries in each file.
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    # The plan and the file must agree on the number of tracks, otherwise positions would be meaningless.
    if len(copies) != len(tracks):
        # RuntimeError: an internal inconsistency, not a user mistake.
        raise RuntimeError(f'The new file has {len(copies)} tracks instead of {len(tracks)}.')
    # Walk the new file's tracks together with their plans.
    for copy, plan in zip(copies, tracks):
        # A track made from nothing has no source track to copy properties from.
        if plan.source is None:
            # Leave it as written.
            continue
        # The source track this one comes from.
        original = originals[plan.source]
        # Command words for this track's edit.
        changes = []

        # put(element_value, written_value, name): add a --set when the values differ, or a --delete when the source has none but the copy does.
        def put(element_value, written_value, name):
            # The source has a value.
            if element_value is not None:
                # Only differing values need an edit.
                if element_value != written_value:
                    # extend adds both words ('--set', 'name=value') to the list.
                    changes.extend(('--set', f'{name}={_text(element_value)}'))
            # The source has none but the copy does: remove it.
            elif written_value is not None:
                # --delete name.
                changes.extend(('--delete', name))

        # Copied or converted tracks keep their identity details from the source.
        if plan.kind in ('copy', 'converted'):
            # The track identifier (UID) must stay the same, because tags and chapters refer to it.
            put(mkv.get(original, 'TrackUID'), mkv.get(copy, 'TrackUID'), 'track-uid')
            # The planned new name if the job gave one, otherwise the source's own name.
            put(plan.name if plan.name is not None else mkv.get(original, 'Name'), mkv.get(copy, 'Name'), 'name')
            # Each disposition flag in turn.
            for disposition, (element, name) in FLAGS.items():
                # Start from the source's value.
                wanted = mkv.get(original, element)
                # A flag the job changed on purpose overrides it.
                if disposition in plan.flags:
                    # Stored as 0 or 1.
                    wanted = int(plan.flags[disposition])
                # Set it when it differs.
                put(wanted, mkv.get(copy, element), name)
            # The enabled flag is not in FLAGS, so it is handled here.
            put(mkv.get(original, 'FlagEnabled'), mkv.get(copy, 'FlagEnabled'), 'flag-enabled')
        # Language last, because setting the old code also rewrites the newer one.
        if plan.kind != 'new':
            # old is the three-letter code (Language), new the BCP 47 tag (LanguageBCP47).
            old, new = mkv.get(original, 'Language'), mkv.get(original, 'LanguageBCP47')
            # Compare both with the copy's pair as one unit.
            if (old, new) != (mkv.get(copy, 'Language'), mkv.get(copy, 'LanguageBCP47')):
                # Set the old code, or delete it when the source had none.
                changes.extend(('--set', f'language={old}') if old is not None else ('--delete', 'language'))
                # The newer code is written after, so it wins.
                if new is not None:
                    # language-ietf is the mkvpropedit name for the BCP 47 tag.
                    changes.extend(('--set', f'language-ietf={new}'))
                # The source has no newer code.
                else:
                    # Remove any the copy gained.
                    changes.extend(('--delete', 'language-ietf'))
        # Copies restore every property; converted tracks restore only the picture shape and projection; other kinds restore none.
        paths = PROPERTIES if plan.kind == 'copy' else CONVERTED_VIDEO if plan.kind == 'converted' else ()
        # Each property path in turn.
        for path in paths:
            # A path under Video or Audio only applies to tracks that have that section in the source.
            if path[0] in ('Video', 'Audio') and mkv.get(original, path[0]) is None:
                # Skip it.
                continue
            # A StereoMode the job set on purpose (the Stereoscopic choice) is not put back from the source.
            if path[-1] == 'StereoMode' and 'StereoMode' in plan.edited:
                # Leave what was written.
                continue
            # Source and copy values for the path.
            wanted, found = _value(original, path), _value(copy, path)
            # A track cannot be without these; a missing value already means the default.
            if wanted is None and path[-1] in ('Channels', 'SamplingFrequency'):
                # Deleting them would make the track invalid, so leave it.
                continue
            # Add a --set or --delete if they differ.
            put(wanted, found, PROPERTIES[path])
        # Converted tracks also keep the colour description.
        if plan.kind == 'converted':
            # A converted picture keeps the colour its source states. What the source leaves unsaid stays as
            # the converted data describes it.
            for path in COLOUR_PATHS:
                # := assigns and tests: only a colour value the source really states is copied.
                if (wanted := _value(original, path)) is not None:
                    # Set it when the converted track differs.
                    put(wanted, _value(copy, path), PROPERTIES[path])
        # Only add an "--edit track" block when this track needs changes.
        if changes:
            # track:@N selects the track by its Matroska track number (the @ means "by number", not by position).
            options += ['--edit', f'track:@{mkv.get(copy, "TrackNumber")}', *changes]
    # The complete mkvpropedit argument list (empty when nothing differs).
    return options


# track_identifiers(written, tracks, source): work out which track identifier (UID) each source track has in the new file.
# Returns (primary, others): primary maps a source UID to the UID of its copy or converted track; others maps a source UID to
# a list of the UIDs of further tracks made from it (companions). Used to aim the source's tags at the right new tracks.
def track_identifiers(written, tracks, source):
    """The identifier each source track has in the new file, and those of its further copies."""
    # Track entries of the source.
    originals = mkv.tracks(mkv.read(source))
    # Two result dictionaries.
    primary, others = {}, {}
    # Pair each new track with its plan.
    for copy, plan in zip(mkv.tracks(mkv.read(written)), tracks):
        # Tracks made from nothing have no source UID.
        if plan.source is None:
            # Skip.
            continue
        # The UID this track had in the source.
        old = mkv.get(originals[plan.source], 'TrackUID')
        # The main descendant of the source track.
        if plan.kind in ('copy', 'converted'):
            # Record the source UID -> new UID pair.
            primary[old] = mkv.get(copy, 'TrackUID')
        # A companion or other further track made from the same source track.
        else:
            # setdefault creates the list on first use; there may be several companions.
            others.setdefault(old, []).append(mkv.get(copy, 'TrackUID'))
    # Both mappings.
    return primary, others


# retargeted(targets, primary, others, known): decide which track identifiers one tag should aim at in the new file.
def retargeted(targets, primary, others, known):
    """Where one tag's track identifiers go in the new file.

    targets are the track identifiers the source tag names. The result is a list of identifier lists, one for
    each copy of the tag to write. A tag about tracks that were all left out is not written.
    """
    # A tag that names no tracks applies to the whole file, so it is written once, unchanged.
    if not targets:
        # One copy of the tag with no track list.
        return [[]]
    # An identifier that names no source track (0 means every track) stays as it is.
    # For known tracks use their new UID; unknown UIDs pass through unchanged.
    first = [primary.get(uid, uid) for uid in targets if uid in primary or uid not in known]
    # A track that was not copied but has a companion uses that companion's first UID instead.
    first += [copy for uid in targets if uid not in primary for copy in others.get(uid, [])[:1]]
    # The main copy of the tag; empty (no copy) when every named track was left out.
    found = [first] if first else []
    # A tag about exactly one track is also duplicated for each further companion of that track.
    if len(targets) == 1:
        # Every companion made from that source track.
        for copy in others.get(targets[0], []):
            # Avoid writing the same copy twice.
            if [copy] not in found:
                # One more copy of the tag, aimed at this companion.
                found.append([copy])
    # List of lists of UIDs: one inner list per tag copy to write.
    return found


# tag_document(root, identifiers, known, renamed=None): build the Tags XML tree the new file should hold.
# root is the parsed XML of the source's tags (or None); identifiers is the (primary, others) result of track_identifiers; known
# is the set of source track UIDs; renamed maps chapter UIDs to new chapter names (so a TITLE tag about a renamed chapter follows
# it). Returns an ElementTree element named Tags. Pure: nothing is written.
def tag_document(root, identifiers, known, renamed=None, stale=None):
    """The source's tags as the new file should hold them, aimed at its own tracks."""
    # Unpack the two UID mappings.
    primary, others = identifiers
    # The new, empty Tags element.
    result = ElementTree.Element('Tags')
    # Each Tag in the source; with no tags (root is None) iterate over an empty tuple.
    for tag in root.findall('Tag') if root is not None else ():
        # The Targets element says what the tag is about (tracks, chapters, editions, attachments or the whole file).
        targets = tag.find('Targets')
        # The track UIDs it names (none when the tag has no Targets).
        named = [] if targets is None else [int(node.text) for node in targets.findall('TrackUID')]
        # A re-encoded track's size and rate statistics describe the old sound, so they are not put back.
        outdated = [uid for uid in named if uid in (stale or {})]
        # One copy of the tag per place it should go.
        for chosen in retargeted(named, primary, others, known):
            # A copy, so the source tree is left alone.
            copy = deepcopy(tag)
            # The copy's Targets element (may be None for a tag with no Targets).
            holder = copy.find('Targets')
            # Replace track UIDs only for tags that named tracks.
            if named:
                # Remove every old TrackUID from the copy.
                for node in holder.findall('TrackUID'):
                    # Element.remove detaches the child.
                    holder.remove(node)
                # Add the new UIDs.
                for uid in chosen:
                    # SubElement appends a new TrackUID child; its text is the number.
                    ElementTree.SubElement(holder, 'TrackUID').text = str(uid)
            # A tag about a chapter that was renamed must show the new name in its TITLE entry.
            for node in holder.findall('ChapterUID') if holder is not None else ():
                # renamed maps chapter UID -> new text.
                if renamed and int(node.text) in renamed:
                    # Each Simple entry of the tag.
                    for entry in copy.findall('Simple'):
                        # Only the TITLE entry carries the chapter title.
                        if entry.findtext('Name', '').upper() == 'TITLE' and entry.find('String') is not None:
                            # Put in the chapter's new name.
                            entry.find('String').text = renamed[int(node.text)]
            if outdated:
                retitle = stale[outdated[0]]
                for entry in copy.findall('Simple'):
                    if STATISTIC.fullmatch(entry.findtext('Name', '')):
                        copy.remove(entry)
                    # A name that says the old format says the new one.
                    elif (retitle and entry.findtext('Name', '').upper() in NAME_TAGS
                          and entry.find('String') is not None):
                        entry.find('String').text = retitle(entry.find('String').text)
                # A tag that held only statistics is not written at all.
                if copy.find('Simple') is None:
                    continue
            # Add the finished copy to the result.
            result.append(copy)
    # The complete Tags tree.
    return result


# restore(source, written, tracks, tools, scratch, run, renamed=None): copy the source's structure into the new file.
def restore(source, written, tracks, tools, scratch, run, renamed=None):
    """Write the source's segment information, track properties, chapters, tags and attachments to the copy.

    tools are mkvextract and mkvpropedit. renamed gives the new name of each renamed chapter, by identifier.
    Only headers change; the compressed data stays as it is.
    """
    # Unpack the two programs' paths.
    extract, edit = tools
    # Make sure scratch is a Path.
    scratch = Path(scratch)
    # Segment information and track properties first (walrus: assign and test together).
    if options := header_edits(source, written, tracks):
        # run is a function supplied by the caller that runs a program and raises on failure.
        run(edit, str(written), *options)

    # exported(kind): extract the source's 'chapters' or 'tags' as XML with mkvextract and return the parsed root, or None if the source has none.
    def exported(kind):
        # Scratch file for the XML.
        target = scratch / f'source-{kind}.xml'
        # Remove an old one so a stale file is never mistaken for new output.
        target.unlink(missing_ok=True)
        # mkvextract <file> chapters|tags <output>
        run(extract, str(source), kind, str(target))
        # mkvextract writes nothing when the source has no chapters or tags.
        if not target.is_file() or not target.stat().st_size:
            # None means "nothing to restore".
            return None
        # safe_xml.parse refuses dangerous XML constructs; getroot() is the top element.
        return safe_xml.parse(target).getroot()

    # Chapters of the source (XML root or None).
    chapters = exported('chapters')
    # Empty text means "remove all chapters" when passed to mkvpropedit.
    chapter_file = ''
    # The source has chapters.
    if chapters is not None:
        # Every chapter, including nested ones (iter walks the whole tree).
        for atom in chapters.iter('ChapterAtom'):
            # The chapter's UID; "or 0" covers a missing element.
            uid = int(atom.findtext('ChapterUID') or 0)
            # A chapter the person renamed gets its new name.
            if renamed and uid in renamed:
                # A chapter can have one display name per language.
                for text in atom.findall('ChapterDisplay/ChapterString'):
                    # Replace the name text.
                    text.text = renamed[uid]
        # File the chapters are written to for mkvpropedit.
        chapter_file = scratch / 'kept-chapters.xml'
        # Write the (possibly edited) tree as UTF-8 with an XML declaration.
        ElementTree.ElementTree(chapters).write(chapter_file, encoding='utf-8', xml_declaration=True)
    # --chapters with an empty name removes the chapters, so a file that had none ends with none.
    run(edit, str(written), '--chapters', str(chapter_file))

    # Track entries of the source.
    originals = mkv.tracks(mkv.read(source))
    # The set of all source track UIDs.
    known = {mkv.get(track, 'TrackUID') for track in originals}
    # Build the tags the new file should have, aimed at its own tracks.
    document = tag_document(exported('tags'), track_identifiers(written, tracks, source), known, renamed=renamed,
                            stale=_stale_tracks(originals, tracks))
    # Further tracks made from nothing keep whatever tags the copy gave them.
    # made is the set of UIDs of those tracks in the new file.
    made = {mkv.get(copy, 'TrackUID') for copy, plan in zip(mkv.tracks(mkv.read(written)), tracks)
            if plan.source is None}
    # Only needed when such tracks exist.
    if made:
        # File for the new file's own tags.
        target = scratch / 'written-tags.xml'
        # Clear any old one.
        target.unlink(missing_ok=True)
        # Extract the new file's tags.
        run(extract, str(written), 'tags', str(target))
        # Only if extraction produced something.
        if target.is_file() and target.stat().st_size:
            # Each tag of the new file.
            for tag in safe_xml.parse(target).getroot().findall('Tag'):
                # The track UIDs it names.
                named = [int(node.text) for node in tag.findall('Targets/TrackUID')]
                # Keep it when it names tracks and all of them are tracks made from nothing (<= on sets means "is a subset of").
                if named and set(named) <= made:
                    # Add to the document being built.
                    document.append(tag)
    # Empty name removes all tags.
    tag_file = ''
    # len(element) is the number of child tags.
    if len(document):
        # Where the tags are written.
        tag_file = scratch / 'kept-tags.xml'
        # Write as UTF-8 XML.
        ElementTree.ElementTree(document).write(tag_file, encoding='utf-8', xml_declaration=True)
    # "all:" selects every global and track tag; the file replaces them.
    run(edit, str(written), '--tags', f'all:{tag_file}')
    # Attachments (cover pictures, fonts) are compared and restored by their own helper.
    _restore_attachments(source, written, edit, scratch, run)
    # Last, so that no later edit can round it again.
    # Read the source's exact file date (nanoseconds).
    wanted = mkv.get(mkv.read(source)[mkv.INFO], 'DateUTC')
    # If the source has a date and the new file's differs (mkvpropedit rounded it), write the exact value.
    if wanted is not None and mkv.get(mkv.read(written)[mkv.INFO], 'DateUTC') != wanted:
        # set_date patches the eight date bytes in place.
        mkv.set_date(written, wanted)


# _attachment_summary(document): a comparable list of every attachment's details (name, type, description, identifier, hash of its data) for one file.
def _attachment_summary(document):
    # List comprehension; _flat makes each entry comparable. The identity part of each pair is not needed.
    return [_flat(entry) for _, entry in document[mkv.ATTACHMENTS]]


# _restore_attachments(source, written, edit, scratch, run): make the new file's attached files match the source's.
# Compares both lists; when they differ, deletes every attachment of the new file and adds the source's, with the same name,
# type, description and identifier (UID). Side effects: writes attachment data files and an options file in scratch, runs mkvpropedit.
def _restore_attachments(source, written, edit, scratch, run):
    # Attachment entries of each file.
    wanted, found = mkv.read(source)[mkv.ATTACHMENTS], mkv.read(written)[mkv.ATTACHMENTS]
    # Already identical: nothing to do.
    if [_flat(entry) for _, entry in wanted] == [_flat(entry) for _, entry in found]:
        # Leave the file alone.
        return
    # Command words for removing the new file's attachments.
    options = []
    # Each existing attachment.
    for _, entry in found:
        # "=UID" selects an attachment by its unique identifier.
        options += ['--delete-attachment', f'={mkv.get(entry, "FileUID")}']
    # Only run the tool if there is something to delete.
    if options:
        # Remove them in one call.
        run(edit, str(written), *options)
    # Start the list for adding the source's attachments.
    options = []
    # Pair each source attachment's bytes with its details; enumerate numbers them for the scratch file names.
    for number, (data, (_, entry)) in enumerate(zip(mkv.attachment_data(source), wanted)):
        # The attachment's data is written to a scratch file, which mkvpropedit then reads.
        held = scratch / f'attachment-{number}'
        # Save the bytes.
        held.write_bytes(data)
        # Name and MIME type (for example 'image/jpeg'); default to empty text when absent.
        options += ['--attachment-name', mkv.get(entry, 'FileName', ''),
                    '--attachment-mime-type', mkv.get(entry, 'FileMediaType', '')]
        # The description is optional.
        description = mkv.get(entry, 'FileDescription')
        # Only added when present.
        if description is not None:
            # Add it to the options.
            options += ['--attachment-description', description]
        # Keep the original UID (other elements may refer to it), then name the file to add.
        options += ['--attachment-uid', str(mkv.get(entry, 'FileUID')), '--add-attachment', str(held)]
    # Add the attachments in one call.
    if options:
        # Names, descriptions and types come from the source file. Given as plain arguments, one starting with '@' is
        # read by MKVToolNix as a file of options (R9), so they go in a JSON options file, where every entry is literal.
        listing = scratch / 'attachment-options.json'
        # json.dumps writes the list of option words as a JSON array.
        listing.write_text(json.dumps(options), encoding='utf-8')
        # "@file" tells MKVToolNix to read its options from that file.
        run(edit, str(written), f'@{listing}')


# ---------------------------------------------------------------------------------------------------------
# Comparing

# _normal(value): make a value comparable. Floats are rounded to 6 significant digits so tiny rewriting differences do not look like changes.
def _normal(value):
    # Only floating-point numbers need rounding.
    if isinstance(value, float):
        # The f-string format ".6g" gives 6 significant digits; float() turns the text back into a number.
        return float(f'{value:.6g}')
    # Other types are compared as they are.
    return value


# _flat(element, ignored=()): reduce a master element (a list of (identity, value) pairs) to a form that can be compared with ==.
def _flat(element, ignored=()):
    """A comparable form of a master element: defaults left out, and order kept only between equal names."""
    # Remember the container: defaults of some elements depend on their siblings (display size depends on pixel size).
    parent = element
    # Collected (identity, name, value) triples.
    found = []
    # Each child pair.
    for identity, value in element:
        # Human-readable element name for the identity number.
        name = mkv.name_of(identity)
        # Elements the caller wants ignored (the writer details, nested chapters).
        if name in ignored:
            # Not compared.
            continue
        # A nested master element holds a list of children.
        if isinstance(value, list):
            # Flatten it the same way.
            inner = _flat(value, ignored)
            # Keep it unless it is an optional wrapper that ended up empty after dropping defaults.
            if inner or name not in ('Targets', 'Video', 'Audio', 'Colour', 'Projection'):
                # Store with the flattened children as its value.
                found.append((identity, name, inner))
            # Done with this child.
            continue
        # Round floats.
        value = _normal(value)
        # The value this element has when it is left out (None if it has no known default).
        default = DEFAULTS.get(name)
        # When no display unit is set (0 = pixels), a missing display size means "the picture size after cropping".
        if name in ('DisplayWidth', 'DisplayHeight') and not mkv.get(parent, 'DisplayUnit', 0):
            # True for width, False for height.
            wide = name == 'DisplayWidth'
            # Default = pixel size minus the crop on both sides.
            default = mkv.get(parent, 'PixelWidth' if wide else 'PixelHeight', 0) - sum(
                # Add up the two crop values of the same direction.
                mkv.get(parent, crop, 0)
                for crop in (('PixelCropLeft', 'PixelCropRight') if wide else ('PixelCropTop', 'PixelCropBottom')))
        # The default output sample rate is the sample rate itself.
        if name == 'OutputSamplingFrequency':
            # Use the sibling SamplingFrequency (default 8000 Hz).
            default = _normal(mkv.get(parent, 'SamplingFrequency', 8000.0))
        # Keep the value if it has no default or differs from it.
        if default is None or value != default:
            # Store the triple.
            found.append((identity, name, value))
    # Sort by identity so order matters only between elements with the same identity.
    found.sort(key=lambda item: item[0])
    # Drop the identity numbers; a tuple of (name, value) pairs is hashable and comparable.
    return tuple((name, value) for _, name, value in found)


# _paths(flat, prefix=()): turn a flattened element into {path of names: [values]}, so two elements can be compared one value at a time.
def _paths(flat, prefix=()):
    """Every value of a comparable element, by the path of names that leads to it."""
    # The result dictionary.
    result = {}
    # Each (name, value) pair.
    for name, value in flat:
        # A non-empty tuple is a nested group: recurse with the longer path.
        if isinstance(value, tuple) and value:
            # Merge the inner paths into the result.
            for path, values in _paths(value, prefix + (name,)).items():
                # setdefault gives an empty list the first time; extend keeps repeated names.
                result.setdefault(path, []).extend(values)
        # A plain value.
        else:
            # Appended under its full path (repeated elements make a list of several values).
            result.setdefault(prefix + (name,), []).append(value)
    # The mapping.
    return result


# WORDS: plain-English phrases for Matroska element names, used in the messages that tell the person what was not kept.
WORDS = {
    'SegmentUUID': 'the file identifier', 'PrevUUID': 'the link to the previous file',
    'NextUUID': 'the link to the next file', 'SegmentFamily': 'the file family identifier',
    'ChapterTranslate': 'the menu chapter translation', 'Title': 'the file title', 'DateUTC': 'the file date',
    'SegmentFilename': 'the file name stored in the file', 'PrevFilename': 'the previous file name',
    'NextFilename': 'the next file name', 'TimestampScale': 'the time precision',
    'ContentEncodings': 'header compression', 'TrackTranslate': 'menu track translation',
    'TrackOperation': 'the combination of video views', 'AttachmentLink': 'the linked attachment',
    'BlockAdditionMapping': 'the description of extra picture data', 'MaxBlockAdditionID': 'extra picture data',
    'MinCache': 'the minimum cache', 'MaxCache': 'the maximum cache', 'CodecDecodeAll': 'a codec setting',
    'TrackOverlay': 'the overlay track', 'DefaultDecodedFieldDuration': 'the field duration',
    'TrackTimestampScale': 'the track time scale', 'UncompressedFourCC': 'the pixel format code',
    'ChannelPositions': 'the channel positions', 'CodecPrivate': 'the codec setup data', 'CodecID': 'the codec',
    'CodecDelay': 'the codec delay', 'SeekPreRoll': 'the seek pre-roll', 'DefaultDuration': 'the frame duration',
    'TrackUID': 'the track identifier', 'Name': 'the name', 'Language': 'the language',
    'LanguageBCP47': 'the language', 'CodecName': 'the codec name', 'Colour': 'colour details',
    'Projection': 'the projection', 'Video': 'picture properties', 'Audio': 'sound properties',
}


# _word(path): the plain-English phrase for an element path, found by looking from the innermost name outward in WORDS.
# When no name is listed, a phrase is made from the element name itself ("FlagLacing" becomes "the lacing flag").
def _word(path):
    # Innermost name first, so 'Colour' details beat the outer 'Video'.
    for name in reversed(path):
        # A listed name gives its prepared phrase.
        if name in WORDS:
            # Return the phrase.
            return WORDS[name]
    # No listed name: build a phrase from the last name.
    name = path[-1]
    # Put a space and a lower-case letter before each capital ("PixelCropTop" -> " pixel crop top"), strip the leading space, drop a "flag " word, and end with "flag" or "setting".
    return 'the ' + ''.join(' ' + c.lower() if c.isupper() else c for c in name).strip().replace('flag ', '') + (
        ' flag' if name.startswith('Flag') else ' setting')


# _info_losses(before, after, allowed): names of segment-information elements that differ between the two files.
# allowed is the set of element names the job changed on purpose (for example 'Title'), which are not reported.
def _info_losses(before, after, allowed):
    # Flatten both segment-information sections, ignoring the writer details and the allowed names.
    old, new = (_flat(document[mkv.INFO], WRITER | allowed) for document in (before, after))
    # Convert to {path: [values]} for value-by-value comparison.
    old, new = _paths(old), _paths(new)
    # A file without an identifier may be given one.
    if ('SegmentUUID',) not in old:
        # Forget the new file's identifier so it is not reported as a difference.
        new.pop(('SegmentUUID',), None)
    # Set comprehension: the phrase for every path present in either file whose values differ. path[:1] is the outermost name.
    return {_word(path[:1]) for path in old.keys() | new.keys() if old.get(path) != new.get(path)}


# _same_setup(original, copy): True when a copy's codec setup data (CodecPrivate) says what the source's does.
def _same_setup(original, copy):
    """Whether the codec setup data of a copy says what the source's says."""
    # The two byte strings (None when absent).
    old, new = mkv.get(original, 'CodecPrivate'), mkv.get(copy, 'CodecPrivate')
    # Setup data added where a track had none loses nothing; the packets are checked separately.
    if old is None or old == new:
        # Same, or nothing to lose.
        return True
    # FFmpeg rewrites the flags of HEVC setup data that say whether each list is complete.
    # Only for HEVC (codec id V_MPEGH/ISO/HEVC): compare after normalising those flags.
    return (new is not None and mkv.get(original, 'CodecID') == 'V_MPEGH/ISO/HEVC'
            and normalized_hevc_configuration(old) == normalized_hevc_configuration(new))


# _unpacked(source, written, before, after, tracks): find source tracks whose stored compression (a header-stripping or zlib encoding) the copy dropped while every frame still decodes to the same bytes.
def _unpacked(source, written, before, after, tracks):
    """Source tracks whose stored compression the copy dropped with every frame still the same.

    Returns {source position: the steps that undo the compression} and the names of tracks whose frames differ.
    """
    # Track entries of both files.
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    # A different number of tracks is reported elsewhere; nothing can be matched here.
    if len(copies) != len(tracks):
        # No unpacked tracks, no differing frames.
        return {}, set()
    # source position -> (steps to undo, source track number, new track number).
    found = {}
    # Pair each new track with its plan.
    for copy, plan in zip(copies, tracks):
        # Only plain copies that no longer carry compression settings are of interest.
        if plan.kind != 'copy' or mkv.get(copy, 'ContentEncodings') is not None:
            # Skip.
            continue
        # compression() returns the steps that undo the source track's compression, or None when it has none (or it is not plain compression).
        if steps := mkv.compression(originals[plan.source]):
            # Remember the steps and both track numbers (the numbers key the frame digests).
            found[plan.source] = steps, mkv.get(originals[plan.source], 'TrackNumber'), mkv.get(copy, 'TrackNumber')
    # Nothing to check.
    if not found:
        # Empty results.
        return {}, set()
    # Reading the frames can raise ValueError for damaged data.
    try:
        # SHA-256 digests of the source's frames, uncompressed using the recorded steps.
        old = mkv.frame_digests(source, {number: steps for steps, number, _ in found.values()})
        # Digests of the new file's frames (no steps: they are stored plain).
        new = mkv.frame_digests(written, {number: [] for _, _, number in found.values()})
        # Source position -> (steps, uncompressed setup data) for tracks whose frames match.
        kept = {}
        # Each candidate track.
        for position, (steps, first, second) in found.items():
            # Same count and same digest of frames means nothing was lost by dropping the compression.
            if old[first] == new[second]:
                # Setup data stored compressed is compared unpacked too.
                setup = mkv.get(originals[position], 'CodecPrivate')
                # Keep the steps and the unpacked setup data (None when there was none).
                kept[position] = steps, None if setup is None else mkv.uncompressed(setup, steps, mkv.SETUP)
    # Data that cannot be unpacked cannot be proven equal.
    except ValueError:
        # Treat as no unpacked tracks; the caller then reports the differences found elsewhere.
        return {}, set()
    # The matching tracks, and plain-words names for the tracks whose frames differ (positions shown to people count from 1).
    return kept, {f'the packet data of track {position + 1}' for position in found if position not in kept}


# _track_losses(before, after, tracks, left_out, additions, unpacked): names of track properties the new file does not hold as the source did.
# left_out is the set of source positions removed on purpose; additions the set of source track numbers whose blocks carry extra
# data; unpacked the result of _unpacked. Returns a set of plain-words names such as "the language of track 2".
def _track_losses(before, after, tracks, left_out, additions, unpacked):
    # Track entries of both files.
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    # Plain-words names of everything lost.
    names = set()
    # If the counts differ, comparing track by track is meaningless; report that alone.
    if len(copies) != len(tracks):
        # A one-item set with a sentence fragment.
        return {f'the expected number of tracks ({len(tracks)}, not {len(copies)})'}
    # Source positions that have a descendant in the new file.
    carried = {plan.source for plan in tracks if plan.kind in ('copy', 'converted')}
    # Every source track must be carried or deliberately left out.
    for position in range(len(originals)):
        # A source track with no descendant that the job did not remove has been lost.
        if position not in carried and position not in left_out:
            # People count tracks from 1.
            names.add(f'track {position + 1}')
    # Compare each new track with its source track.
    for copy, plan in zip(copies, tracks):
        # Companions and new tracks have no source track to compare with.
        if plan.kind not in ('copy', 'converted'):
            # Skip.
            continue
        # The source's elements as a list we can edit to reflect what the job meant to change.
        expected = list(originals[plan.source])

        # replace(element, value): in the expected list, remove the named element and add it back with value (or leave it out when value is None).
        def replace(element, value):
            # Numeric identity of the element name.
            identity = mkv.IDS[element]
            # Slice assignment (expected[:] = ...) changes the list in place, which the enclosing function needs.
            expected[:] = [item for item in expected if item[0] != identity]
            # A value of None means "the element should be absent".
            if value is not None:
                # Add the intended element back.
                expected.append((identity, value))

        # A copy that lost its compression with identical frames is not a loss.
        if plan.kind == 'copy' and plan.source in unpacked:
            # Compression removed with the same frames loses nothing.
            replace('ContentEncodings', None)
            # The setup data is expected in its unpacked form.
            replace('CodecPrivate', unpacked[plan.source][1])
        # Flags the job changed on purpose are expected to have the new value.
        for disposition, value in plan.flags.items():
            # Only the dispositions this module knows how to write.
            if disposition in FLAGS:
                # FLAGS[...][0] is the Matroska element name.
                replace(FLAGS[disposition][0], int(value))
        # A name the job set is expected as given.
        if plan.name is not None:
            # Replace the Name element.
            replace('Name', plan.name)
        # Flatten both (ignoring storage details) and convert to path -> values.
        old, new = _paths(_flat(expected, STORAGE)), _paths(_flat(copy, STORAGE))
        # When the source has the newer language element, ignore the old one.
        if ('LanguageBCP47',) in old:
            # The newer language code decides; the old three-letter one only repeats it.
            old.pop(('Language',), None)
            # Same for the new file.
            new.pop(('Language',), None)
        # Paths whose values differ (| on dict key views gives their union).
        changed = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
        # Setup data FFmpeg legitimately rewrote is not a loss.
        if _same_setup(expected, copy):
            # Forget that difference.
            changed.discard(('CodecPrivate',))
        # The highest block addition number says nothing when no block carries an addition.
        if mkv.get(originals[plan.source], 'TrackNumber') not in additions and not mkv.get(copy, 'MaxBlockAdditionID'):
            # Forget that difference.
            changed.discard(('MaxBlockAdditionID',))
        # FFmpeg 9.1 names each extra-picture-data description ("Dolby Vision configuration") and states the highest extra-data number
        # itself; a source that said neither has lost nothing (MakeMKV rips, #620). What the source states is still compared.
        for added in (('MaxBlockAdditionID',), ('BlockAdditionMapping', 'BlockAddIDName')):
            # Only when the source did not state it.
            if added not in old:
                # Added by the copy, nothing lost.
                changed.discard(added)
        # A converted track has new compressed data, so only identity and the carried-over picture settings are compared.
        if plan.kind == 'converted':
            # Keep a path if it is an identity element or TrackUID, or a carried-over video path, or a colour path the source states (note: "and" binds tighter than "or").
            changed = {path for path in changed
                       if path[0] in IDENTITY | {'TrackUID'} or path in CONVERTED_VIDEO
                       or path in COLOUR_PATHS and path in old}
        # Add a phrase for each remaining difference, except elements the person edited (matched at the first or second name of the path).
        names.update(f'{_word(path)} of track {plan.source + 1}'
                     for path in changed
                     if path[0] not in plan.edited and not (len(path) > 1 and path[1] in plan.edited))
    # The set of lost things.
    return names


# _chapter_losses(before, after, renamed): names of chapter details (editions and chapters) that differ between the two files.
# renamed maps chapter UIDs to new names, so a renamed chapter is expected to have its new name. Returns a set of plain-words names.
def _chapter_losses(before, after, renamed):
    # editions(document): the list of EditionEntry elements (chapter sets) of a file.
    def editions(document):
        # children() lists child elements of a given name.
        return mkv.children(document[mkv.CHAPTERS], 'EditionEntry')

    # compare(old, new, where, names): compare one edition or chapter and, recursively, the chapters inside it; adds phrases to names.
    def compare(old, new, where, names):
        """Compare one edition or chapter and those inside it."""
        # Nested chapters are ignored when flattening, because they are compared separately below.
        label = {'ChapterAtom', 'EditionEntry'}
        # Comparable value maps for the source (mine) and the new file (theirs).
        mine, theirs = _paths(_flat(old, label)), _paths(_flat(new, label))
        # The chapter's identifier (None for an edition).
        uid = mkv.get(old, 'ChapterUID')
        # A renamed chapter is expected to show its new name, in every language entry it has.
        if renamed and uid in renamed:
            # List repetition: one copy of the new name per existing display string.
            mine[('ChapterDisplay', 'ChapString')] = [renamed[uid]] * len(
                mine.get(('ChapterDisplay', 'ChapString'), []))
        # An identifier, or the newer form of a language code, may be added where there was none.
        for path in [('ChapterUID',), ('EditionUID',), ('ChapterDisplay', 'ChapLanguageBCP47')]:
            # Only when the source lacks it.
            if path not in mine:
                # Forget the new file's value so it is not reported.
                theirs.pop(path, None)
        # Every path present in either file.
        for path in mine.keys() | theirs.keys():
            # A different or missing value is a loss.
            if mine.get(path) != theirs.get(path):
                # E.g. "the name of chapter set 1 chapter 2".
                names.add(f'{_word(path)} of {where}')
        # The nested chapters of each side.
        inner = [mkv.children(element, 'ChapterAtom') for element in (old, new)]
        # A different number of nested chapters is reported once.
        if len(inner[0]) != len(inner[1]):
            # Phrase for the container.
            names.add(f'the chapters inside {where}')
        # Pair the nested chapters in order, numbering from 1.
        for number, (first, second) in enumerate(zip(*inner), 1):
            # Recurse; where.split(...)[0] removes any earlier " chapter N" so the label stays short.
            compare(first, second, f'{where.split(" chapter ")[0]} chapter {number}', names)

    # The chapter sets of each file.
    old, new = editions(before), editions(after)
    # Plain-words result.
    names = set()
    # Different number of chapter sets.
    if len(old) != len(new):
        # Report the counts.
        names.add(f'the chapter sets ({len(old)}, not {len(new)})')
    # Compare each pair of sets, numbering from 1.
    for number, (first, second) in enumerate(zip(old, new), 1):
        # Fills names.
        compare(first, second, f'chapter set {number}', names)
    # Everything found.
    return names


# _entry(element): the comparable form of one tag entry (thin wrapper around _flat so tag code reads clearly).
def _entry(element):
    # Same flattening as for any element, without the plain language code newer MKVToolNix adds next to the three-letter one.
    return _flat(_without_derived_language(element))


# _without_derived_language(element): a copy of a tag entry (and its nested entries) without a TagLanguageBCP47 that is only the plain
# two- or three-letter form of the TagLanguage beside it (mkvpropedit v104 writes "en" next to "eng" when it puts tags back). A value
# with a region or script (such as "en-GB") is kept, so a real difference still shows. No side effects.
def _without_derived_language(element):
    # Does this entry state a three-letter language itself?
    has_language = any(mkv.name_of(identity) == 'TagLanguage' for identity, _ in element)
    # The pairs that stay.
    kept = []
    # Each child.
    for identity, value in element:
        # A plain BCP 47 code next to a TagLanguage says nothing more.
        if (has_language and mkv.name_of(identity) == 'TagLanguageBCP47' and isinstance(value, str)
                and value.isalpha() and len(value) in (2, 3)):
            # Dropped.
            continue
        # Nested entries get the same treatment.
        kept.append((identity, _without_derived_language(value) if isinstance(value, list) else value))
    # The copy.
    return kept


# _tag_entries(document): every tag entry of a file with what it is aimed at, as (level, type word, aimed, entry).
def _tag_entries(document):
    """Every tag entry with what it is aimed at, as (level, type, targets, entry)."""
    # The list of entries.
    found = []
    # Each Tag element in the file's Tags section.
    for tag in mkv.children(document[mkv.TAGS], 'Tag'):
        # The Targets element (empty list when absent) says what the tag is about.
        targets = mkv.get(tag, 'Targets', [])
        # A tuple of (kind, uid) pairs for every track, edition, chapter or attachment it names.
        aimed = tuple((kind, value) for kind in ('TagTrackUID', 'TagEditionUID', 'TagChapterUID',
                                                 'TagAttachmentUID')
                      for value in mkv.children(targets, kind))
        # TargetTypeValue is the level (50 = album/movie by default; 30 = track, 70 = collection and so on).
        level = mkv.get(targets, 'TargetTypeValue', 50)
        # The optional text name of the level (for example 'MOVIE').
        word = mkv.get(targets, 'TargetType')
        # A Tag holds several SimpleTag name/value entries.
        for entry in mkv.children(tag, 'SimpleTag'):
            # One record per entry.
            found.append((level, word, aimed, entry))
    # All entries of the file.
    return found


# _tag_name(level, aimed, entry): a plain-words description of one tag entry, such as "the TITLE tag about a track".
def _tag_name(level, aimed, entry):
    # Words for each kind of thing a tag can be about.
    kinds = {'TagTrackUID': 'a track', 'TagEditionUID': 'a chapter set', 'TagChapterUID': 'a chapter',
             'TagAttachmentUID': 'an attachment'}
    # Join the distinct kinds with "and" (dict.fromkeys removes duplicates and keeps order); with none, it is about the whole file.
    about = ' and '.join(dict.fromkeys(kinds[kind] for kind, _ in aimed)) or f'the file (level {level})'
    # Combine with the entry's name ("unnamed" when it has none).
    return f'the {mkv.get(entry, "TagName", "unnamed")} tag about {about}'


# _tag_losses(before, after, tracks, renamed, managed): names of tag entries the new file does not hold as the source did.
# managed(level, aimed, entry) is an optional function that says a source entry was rewritten on purpose and must not be
# checked; when it is given, extra tags in the new file are accepted. Returns a set of plain-words names.
def _tag_losses(before, after, tracks, renamed, managed):
    # Track entries of both files.
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    # primary / others map source track UIDs to new UIDs (as in track_identifiers); made holds UIDs of tracks made from nothing.
    primary, others, made = {}, {}, set()
    # Only map tracks when the counts agree.
    if len(copies) == len(tracks):
        # Pair each new track with its plan.
        for copy, plan in zip(copies, tracks):
            # A track made from nothing.
            if plan.source is None:
                # Remember its UID so its own tags are not expected to match anything in the source.
                made.add(mkv.get(copy, 'TrackUID'))
                # Next track.
                continue
            # The source UID.
            old = mkv.get(originals[plan.source], 'TrackUID')
            # Main descendant.
            if plan.kind in ('copy', 'converted'):
                # Map source UID -> new UID.
                primary[old] = mkv.get(copy, 'TrackUID')
            # Companion track.
            else:
                # Collect all companions of the same source track.
                others.setdefault(old, []).append(mkv.get(copy, 'TrackUID'))
    # All source track UIDs.
    known = {mkv.get(track, 'TrackUID') for track in originals}
    # expected counts the entries the new file should hold; described remembers a phrase for each.
    expected, described = Counter(), {}
    # Every entry of the source.
    for level, word, aimed, entry in _tag_entries(before):
        # Entries the job rewrote on purpose are not checked.
        if managed and managed(level, aimed, entry):
            # Skip.
            continue
        # The source track UIDs this entry names.
        named = [value for kind, value in aimed if kind == 'TagTrackUID']
        # Statistics of a re-encoded track are left out on purpose.
        stale = _stale_tracks(originals, tracks)
        outdated = [uid for uid in named if uid in stale]
        if outdated and STATISTIC.fullmatch(mkv.get(entry, 'TagName', '')):
            continue
        # A re-encoded track's name tag is expected in its new form.
        retitle = stale[outdated[0]] if outdated else None
        if retitle and mkv.get(entry, 'TagName', '').upper() in NAME_TAGS:
            entry = [(identity, retitle(value) if identity == mkv.IDS['TagString'] else value)
                     for identity, value in entry]
        # One expected copy per place the entry should go in the new file.
        for chosen in retargeted(named, primary, others, known):
            # The expected target list: the non-track targets as they were, plus the new track UIDs, sorted for a stable comparison.
            targets = tuple(sorted([(kind, value) for kind, value in aimed if kind != 'TagTrackUID']
                                   + [('TagTrackUID', uid) for uid in chosen]))
            # The entry as it should appear.
            held = entry
            # The new title of a renamed chapter this entry is about (None if not applicable).
            title = next((renamed[value] for kind, value in aimed
                          if renamed and kind == 'TagChapterUID' and value in renamed), None)
            # A TITLE entry about a renamed chapter is expected to carry the new name.
            if title is not None and mkv.get(entry, 'TagName', '').upper() == 'TITLE':
                # Rebuild the entry, swapping the string value (TagString) and keeping the other elements.
                held = [(identity, title if identity == mkv.IDS['TagString'] else value)
                        for identity, value in entry]
            # Identity of this expected entry: level, type word, targets and flattened content.
            key = (level, word, targets, _entry(held))
            # Count it (the same entry may occur twice).
            expected[key] += 1
            # Remember how to describe it.
            described[key] = _tag_name(level, aimed, entry)
    # What the new file actually holds.
    found = Counter()
    # Every entry of the new file.
    for level, word, aimed, entry in _tag_entries(after):
        # Track UIDs this entry names.
        named = [value for kind, value in aimed if kind == 'TagTrackUID']
        # Tags only about tracks made from nothing have no counterpart; ignore them (<= is the subset test).
        if named and set(named) <= made:
            # Skip.
            continue
        # Same kind of key as above, built from the new file.
        key = (level, word, tuple(sorted(aimed)), _entry(entry))
        # Count it.
        found[key] += 1
        # Describe it only if not already described.
        described.setdefault(key, _tag_name(level, aimed, entry))
    # Counter subtraction keeps entries expected more often than found: those were lost.
    names = {described[key] for key in expected - found}
    # When nothing is managed, extra or duplicated entries are a change too.
    if not managed:
        # Entries found more often than expected.
        names.update(f'an unchanged set of tags (found {described[key]} twice or new)' for key in found - expected)
    # Everything reported.
    return names


# _attachment_losses(before, after, replaced=()): names of attached files whose details or data differ between the files.
# replaced names attachments (such as 'cover.jpg') the job swapped on purpose; they are left out of the comparison on both sides.
def _attachment_losses(before, after, replaced=()):
    # Comparable summaries (name, type, description, UID and a hash of the data) of each file's attachments.
    old, new = (_attachment_summary(document) for document in (before, after))
    # An attachment the job replaced on purpose is not a loss, whether it is in the source, the copy or both.
    old, new = ([entry for entry in held if dict(entry).get('FileName') not in replaced] for held in (old, new))
    # Identical lists: nothing lost.
    if old == new:
        # Empty set.
        return set()
    # Plain-words names.
    names = set()
    # Match each source attachment with one in the new file.
    for entry in old:
        # Found: take it out of the new list so a duplicate is not matched twice.
        if entry in new:
            # Remove one occurrence.
            new.remove(entry)
            # Next attachment.
            continue
        # Not found: name it. The curly quotes here are part of the shown text. dict(entry) turns the flattened pairs back into a dict.
        names.add(f'attachment “{dict(entry).get("FileName", "unnamed")}” or its details')
    # Entries left over in the new file with nothing missing means extra or changed attachments.
    if new and not names:
        # General phrase.
        names.add('an unchanged set of attachments')
    # Everything reported.
    return names


# differences(source, written, tracks=None, ...): the main check. Names, in plain words, everything the new file does not hold as the source does.
def differences(source, written, tracks=None, *, left_out=(), renamed=None, info_changes=(), managed=None,
                check_blocks=True, replaced_attachments=()):
    """Names of everything the new file does not hold as the source does, in words. Empty means all kept.

    tracks describes the new file's tracks in order; without it each is a plain copy of the same track.
    left_out are positions of source tracks the job removed on purpose. renamed maps chapter identifiers to
    their new names. info_changes names segment elements changed on purpose. managed says which source tag
    entries the job rewrote on purpose, and then further tags are accepted. replaced_attachments names attached
    files (such as the cover picture) the job swapped on purpose.
    """
    # Read the structure of both files.
    before, after = mkv.read(source), mkv.read(written)
    # Without a plan, assume each source track was plainly copied to the same position.
    if tracks is None:
        # One 'copy' plan per source track.
        tracks = [Track(position, 'copy') for position in range(len(mkv.tracks(before)))]
    # Segment-information differences, ignoring what the job changed on purpose.
    names = _info_losses(before, after, set(info_changes))
    # Per-track block details of the source (empty when block checking is off, as reading every block of a big file is slow).
    old_blocks = mkv.blocks(source) if check_blocks else {}
    # Track numbers whose blocks carry extra data (BlockAdditional), used to judge MaxBlockAdditionID.
    additions = {number for number, held in old_blocks.items() if any(item[0] == 'addition' for item in held)}
    # Tracks whose compression the copy removed, and the tracks whose frames then differ.
    unpacked, different = _unpacked(source, written, before, after, tracks) if check_blocks else ({}, set())
    # |= on sets adds the differing-frame names.
    names |= different
    # Track property losses.
    names |= _track_losses(before, after, tracks, set(left_out), additions, unpacked)
    # Chapter losses.
    names |= _chapter_losses(before, after, renamed)
    # Tag losses.
    names |= _tag_losses(before, after, tracks, renamed, managed)
    # Attachment losses.
    names |= _attachment_losses(before, after, set(replaced_attachments))
    # Compare the contents of the blocks (packets) of copied tracks.
    if check_blocks:
        # New file's tracks.
        copies = mkv.tracks(after)
        # Only possible when the counts agree (otherwise already reported).
        if len(copies) == len(tracks):
            # Source tracks.
            originals = mkv.tracks(before)
            # Block details of both files.
            old, new = old_blocks, mkv.blocks(written)
            # Each new track with its plan.
            for copy, plan in zip(copies, tracks):
                # Converted and new tracks have different data on purpose.
                if plan.kind != 'copy':
                    # Skip.
                    continue
                # Counter of block details for the source track (looked up by track number; empty Counter if none).
                first = old.get(mkv.get(originals[plan.source], 'TrackNumber'), Counter())
                # Same for the new track.
                second = new.get(mkv.get(copy, 'TrackNumber'), Counter())
                # Counter subtraction both ways gives the details missing from each side; item[0] is the kind (addition, discard padding, codec state, ...).
                for kind in {item[0] for item in (first - second) + (second - first)}:
                    # Name the kind of block data that differs.
                    names.add(f'the {kind} data of track {plan.source + 1}')
    # A sorted list gives stable, readable output.
    return sorted(names)


# Elements neither FFmpeg nor MKVToolNix's header editor can write into a copy.
# expected_losses() uses this list to warn before a remux that these cannot be kept.
UNWRITABLE_TRACK = ('ContentEncodings', 'TrackTranslate', 'TrackOperation', 'AttachmentLink',
                    'MaxCache', 'CodecDecodeAll', 'TrackOverlay', 'DefaultDecodedFieldDuration',
                    'TrackTimestampScale', 'UncompressedFourCC', 'ChannelPositions')


# Track settings that need no approval when a copy does not keep them (D-472). The minimum cache is a deprecated playback hint
# that players ignore, whatever its value (MakeMKV writes 1; a large value is ignored just the same). The copy cannot write it
# (neither FFmpeg nor mkvpropedit can), so it is named in the Run Log instead of stopping the job.
COSMETIC_TRACK = ('MinCache',)


# quiet_drops(lost): split a list of loss phrases into (those needing approval, plain sentences for the Run Log).
# The phrase for a cosmetic track setting is "<word for the element> of track N", exactly as _track_losses writes it.
def quiet_drops(lost):
    """(phrases that still need approval, Run Log sentences for the cosmetic ones). Every other phrase is returned unchanged."""
    # Phrases that need approval, and sentences for the cosmetic ones.
    needed, notes = [], []
    # Look at each phrase in turn.
    for name in lost:
        # The track number of a cosmetic setting's phrase, or None when the phrase is anything else.
        number = next((name[len(WORDS[element]) + len(' of track '):] for element in COSMETIC_TRACK
                       if re.fullmatch(re.escape(WORDS[element]) + r' of track \d+', name)), None)
        # A cosmetic one: say so in plain words and do not ask.
        if number is not None:
            # The sentence the Run Log shows.
            notes.append(f"The minimum-cache setting (an old playback hint) of track {number} was not kept.")
        # Anything else is judged as before.
        else:
            # Still needs approval.
            needed.append(name)
    # Both lists, in the order the phrases came.
    return needed, notes


# The identifiers of the Dolby Vision descriptions (dvcC and dvvC), which FFmpeg copies.
# They are the four ASCII letters read as one number: 0x64766343 is "dvcC" and 0x64767643 is "dvvC".
DOLBY_VISION_MAPPINGS = (0x64766343, 0x64767643)


# expected_losses(source): list, before remuxing, what a remux of this MKV into an MKV is known to be unable to keep.
def expected_losses(source):
    """What a remux of this MKV into an MKV is known beforehand to be unable to keep, in the same words."""
    # Read the source's structure.
    document = mkv.read(source)
    # Plain-words result.
    names = set()
    # Comparable values of the segment information.
    info = _paths(_flat(document[mkv.INFO]))
    # Segment elements that cannot be carried over.
    for element in ('SegmentFamily', 'ChapterTranslate', 'TimestampScale'):
        # Present in the source (any path starting with that name).
        if any(path[0] == element for path in info):
            # Add its phrase.
            names.add(WORDS[element])
    # Every track, numbered from 1 for people.
    for position, track in enumerate(mkv.tracks(document), 1):
        # Element names present in the track: its top-level names plus the last name of every nested path.
        present = {name for name, _ in _flat(track)} | {
            path[-1] for path in _paths(_flat(track))}
        # A copy stores such compression unpacked, which loses nothing. The finished file's frames are compared.
        if mkv.compression(track):
            # So it is not announced as a loss in advance.
            present.discard('ContentEncodings')
        # One phrase per unwritable element the track has.
        names.update(f'{WORDS[element]} of track {position}' for element in UNWRITABLE_TRACK if element in present)
        # VP9 setup data is not kept by the copy.
        if mkv.get(track, 'CodecID') == 'V_VP9' and mkv.get(track, 'CodecPrivate'):
            # Add the phrase.
            names.add(f'{WORDS["CodecPrivate"]} of track {position}')
        # FFmpeg writes only the Dolby Vision descriptions of extra picture data.
        if any(mkv.get(mapping, 'BlockAddIDType') not in DOLBY_VISION_MAPPINGS
               for mapping in mkv.children(track, 'BlockAdditionMapping')):
            # Any other kind of extra picture data would be lost.
            names.add(f'{WORDS["BlockAdditionMapping"]} of track {position}')
    # Sorted for stable output.
    return sorted(names)
