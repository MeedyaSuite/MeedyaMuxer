# Put back what a Matroska copy loses, and name whatever could not be kept (D-058, D-046, D-032).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A remux of an MKV into an MKV keeps every Matroska feature.

FFmpeg copies the compressed data but rewrites or drops most of the rest: chapter sets, nested and linked
chapters, tags, attachment identifiers, links between files and many track properties. `restore` writes these
back from the source with MKVToolNix, which changes the headers only. `differences` then reads both files
element by element, without either tool, and names everything the new file does not hold as its source does.
"""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from xml.etree import ElementTree

import matroska_details as mkv
import safe_xml
from video_preservation import normalized_hevc_configuration

# Elements that describe how a file was written, not what it holds.
WRITER = {'MuxingApp', 'WritingApp', 'Duration'}
# Track elements that say where the track sits or how its blocks are packed.
STORAGE = {'TrackNumber', 'FlagLacing'}
# What an element means when a file leaves it out.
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
VIDEO = {'PixelCropLeft': 'pixel-crop-left', 'PixelCropTop': 'pixel-crop-top',
         'PixelCropRight': 'pixel-crop-right', 'PixelCropBottom': 'pixel-crop-bottom',
         'DisplayWidth': 'display-width', 'DisplayHeight': 'display-height', 'DisplayUnit': 'display-unit',
         'AspectRatioType': 'aspect-ratio-type', 'FlagInterlaced': 'interlaced', 'FieldOrder': 'field-order',
         'StereoMode': 'stereo-mode', 'AlphaMode': 'alpha-mode'}
COLOUR = {'MatrixCoefficients': 'color-matrix-coefficients', 'BitsPerChannel': 'color-bits-per-channel',
          'ChromaSubsamplingHorz': 'chroma-subsample-horizontal',
          'ChromaSubsamplingVert': 'chroma-subsample-vertical', 'CbSubsamplingHorz': 'cb-subsample-horizontal',
          'CbSubsamplingVert': 'cb-subsample-vertical', 'ChromaSitingHorz': 'chroma-siting-horizontal',
          'ChromaSitingVert': 'chroma-siting-vertical', 'Range': 'color-range',
          'TransferCharacteristics': 'color-transfer-characteristics', 'Primaries': 'color-primaries',
          'MaxCLL': 'max-content-light', 'MaxFALL': 'max-frame-light'}
MASTERING = {'PrimaryRChromaticityX': 'chromaticity-coordinates-red-x',
             'PrimaryRChromaticityY': 'chromaticity-coordinates-red-y',
             'PrimaryGChromaticityX': 'chromaticity-coordinates-green-x',
             'PrimaryGChromaticityY': 'chromaticity-coordinates-green-y',
             'PrimaryBChromaticityX': 'chromaticity-coordinates-blue-x',
             'PrimaryBChromaticityY': 'chromaticity-coordinates-blue-y',
             'WhitePointChromaticityX': 'white-coordinates-x', 'WhitePointChromaticityY': 'white-coordinates-y',
             'LuminanceMax': 'max-luminance', 'LuminanceMin': 'min-luminance'}
PROJECTION = {'ProjectionType': 'projection-type', 'ProjectionPrivate': 'projection-private',
              'ProjectionPoseYaw': 'projection-pose-yaw', 'ProjectionPosePitch': 'projection-pose-pitch',
              'ProjectionPoseRoll': 'projection-pose-roll'}
AUDIO = {'SamplingFrequency': 'sampling-frequency', 'OutputSamplingFrequency': 'output-sampling-frequency',
         'Channels': 'channels', 'BitDepth': 'bit-depth', 'Emphasis': 'emphasis'}
PROPERTIES = {
    **{(key,): value for key, value in {'CodecName': 'codec-name', 'DefaultDuration': 'default-duration',
                                          'CodecDelay': 'codec-delay'}.items()},
    **{('Video', key): value for key, value in VIDEO.items()},
    **{('Video', 'Colour', key): value for key, value in COLOUR.items()},
    **{('Video', 'Colour', 'MasteringMetadata', key): value for key, value in MASTERING.items()},
    **{('Video', 'Projection', key): value for key, value in PROJECTION.items()},
    **{('Audio', key): value for key, value in AUDIO.items()},
}
INFO_PROPERTIES = {'Title': 'title', 'SegmentUUID': 'segment-uid', 'PrevUUID': 'prev-uid', 'NextUUID': 'next-uid',
                   'SegmentFilename': 'segment-filename', 'PrevFilename': 'prev-filename',
                   'NextFilename': 'next-filename', 'DateUTC': 'date'}
FLAGS = {'default': ('FlagDefault', 'flag-default'), 'forced': ('FlagForced', 'flag-forced'),
         'hearing_impaired': ('FlagHearingImpaired', 'flag-hearing-impaired'),
         'visual_impaired': ('FlagVisualImpaired', 'flag-visual-impaired'),
         'descriptions': ('FlagTextDescriptions', 'flag-text-descriptions'),
         'original': ('FlagOriginal', 'flag-original'), 'comment': ('FlagCommentary', 'flag-commentary')}
COLOUR_PATHS = tuple(path for path in PROPERTIES if path[:2] == ('Video', 'Colour'))
# What a converted or re-encoded track keeps of the track it replaces.
IDENTITY = {'Name', 'Language', 'LanguageBCP47', 'FlagEnabled', *(element for element, _ in FLAGS.values())}
CONVERTED_VIDEO = {('Video', key) for key in VIDEO} | {('Video', 'Projection', key) for key in PROJECTION}
DATE_ORIGIN = datetime(2001, 1, 1, tzinfo=timezone.utc)


class Track:
    """One track of the new file: the source track it comes from, and what the job changed on purpose.

    source is the position of the track in the source file, or None for a track made from nothing.
    kind is 'copy', 'converted' (new compressed data in the same place), 'companion' (a further track made
    from the source one) or 'new'. flags holds {disposition: value} that differ from the source on purpose.
    name is the new name, or None to keep the source's own. edited names elements the user changed.
    """

    def __init__(self, source=None, kind='new', flags=None, name=None, edited=()):
        self.source, self.kind, self.flags, self.name = source, kind, flags or {}, name
        self.edited = set(edited)


def _value(element, path):
    for name in path:
        if element is None:
            return None
        element = mkv.get(element, name)
    return element


def _text(value):
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, float):
        return repr(value)
    return str(value)


# ---------------------------------------------------------------------------------------------------------
# Writing back

def _date(nanoseconds):
    when = DATE_ORIGIN + timedelta(seconds=nanoseconds // 1_000_000_000)
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def header_edits(source, written, tracks):
    """mkvpropedit options that give the new file the source's segment information and track properties."""
    before, after = mkv.read(source), mkv.read(written)
    information = []
    for element, name in INFO_PROPERTIES.items():
        wanted, found = mkv.get(before[mkv.INFO], element), mkv.get(after[mkv.INFO], element)
        if element == 'DateUTC' and wanted == found:
            # mkvpropedit writes whole seconds only, so a date that is already right is left alone.
            continue
        if wanted is not None:
            information += ['--set', f'{name}={_date(wanted) if element == "DateUTC" else _text(wanted)}']
        elif found is not None and element != 'SegmentUUID':
            information += ['--delete', name]
    options = ['--edit', 'info', *information] if information else []
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    if len(copies) != len(tracks):
        raise RuntimeError(f'The new file has {len(copies)} tracks instead of {len(tracks)}.')
    for copy, plan in zip(copies, tracks):
        if plan.source is None:
            continue
        original = originals[plan.source]
        changes = []

        def put(element_value, written_value, name):
            if element_value is not None:
                if element_value != written_value:
                    changes.extend(('--set', f'{name}={_text(element_value)}'))
            elif written_value is not None:
                changes.extend(('--delete', name))

        if plan.kind in ('copy', 'converted'):
            put(mkv.get(original, 'TrackUID'), mkv.get(copy, 'TrackUID'), 'track-uid')
            put(plan.name if plan.name is not None else mkv.get(original, 'Name'), mkv.get(copy, 'Name'), 'name')
            for disposition, (element, name) in FLAGS.items():
                wanted = mkv.get(original, element)
                if disposition in plan.flags:
                    wanted = int(plan.flags[disposition])
                put(wanted, mkv.get(copy, element), name)
            put(mkv.get(original, 'FlagEnabled'), mkv.get(copy, 'FlagEnabled'), 'flag-enabled')
        # Language last, because setting the old code also rewrites the newer one.
        if plan.kind != 'new':
            old, new = mkv.get(original, 'Language'), mkv.get(original, 'LanguageBCP47')
            if (old, new) != (mkv.get(copy, 'Language'), mkv.get(copy, 'LanguageBCP47')):
                changes.extend(('--set', f'language={old}') if old is not None else ('--delete', 'language'))
                if new is not None:
                    changes.extend(('--set', f'language-ietf={new}'))
                else:
                    changes.extend(('--delete', 'language-ietf'))
        paths = PROPERTIES if plan.kind == 'copy' else CONVERTED_VIDEO if plan.kind == 'converted' else ()
        for path in paths:
            if path[0] in ('Video', 'Audio') and mkv.get(original, path[0]) is None:
                continue
            wanted, found = _value(original, path), _value(copy, path)
            # A track cannot be without these; a missing value already means the default.
            if wanted is None and path[-1] in ('Channels', 'SamplingFrequency'):
                continue
            put(wanted, found, PROPERTIES[path])
        if plan.kind == 'converted':
            # A converted picture keeps the colour its source states. What the source leaves unsaid stays as
            # the converted data describes it.
            for path in COLOUR_PATHS:
                if (wanted := _value(original, path)) is not None:
                    put(wanted, _value(copy, path), PROPERTIES[path])
        if changes:
            options += ['--edit', f'track:@{mkv.get(copy, "TrackNumber")}', *changes]
    return options


def track_identifiers(written, tracks, source):
    """The identifier each source track has in the new file, and those of its further copies."""
    originals = mkv.tracks(mkv.read(source))
    primary, others = {}, {}
    for copy, plan in zip(mkv.tracks(mkv.read(written)), tracks):
        if plan.source is None:
            continue
        old = mkv.get(originals[plan.source], 'TrackUID')
        if plan.kind in ('copy', 'converted'):
            primary[old] = mkv.get(copy, 'TrackUID')
        else:
            others.setdefault(old, []).append(mkv.get(copy, 'TrackUID'))
    return primary, others


def retargeted(targets, primary, others, known):
    """Where one tag's track identifiers go in the new file.

    targets are the track identifiers the source tag names. The result is a list of identifier lists, one for
    each copy of the tag to write. A tag about tracks that were all left out is not written.
    """
    if not targets:
        return [[]]
    # An identifier that names no source track (0 means every track) stays as it is.
    first = [primary.get(uid, uid) for uid in targets if uid in primary or uid not in known]
    first += [copy for uid in targets if uid not in primary for copy in others.get(uid, [])[:1]]
    found = [first] if first else []
    if len(targets) == 1:
        for copy in others.get(targets[0], []):
            if [copy] not in found:
                found.append([copy])
    return found


def tag_document(root, identifiers, known, attachments=None, renamed=None):
    """The source's tags as the new file should hold them, aimed at its own tracks."""
    primary, others = identifiers
    result = ElementTree.Element('Tags')
    for tag in root.findall('Tag') if root is not None else ():
        targets = tag.find('Targets')
        named = [] if targets is None else [int(node.text) for node in targets.findall('TrackUID')]
        for chosen in retargeted(named, primary, others, known):
            copy = deepcopy(tag)
            holder = copy.find('Targets')
            if named:
                for node in holder.findall('TrackUID'):
                    holder.remove(node)
                for uid in chosen:
                    ElementTree.SubElement(holder, 'TrackUID').text = str(uid)
            for node in holder.findall('ChapterUID') if holder is not None else ():
                if renamed and int(node.text) in renamed:
                    for entry in copy.findall('Simple'):
                        if entry.findtext('Name', '').upper() == 'TITLE' and entry.find('String') is not None:
                            entry.find('String').text = renamed[int(node.text)]
            result.append(copy)
    return result


def restore(source, written, tracks, tools, scratch, run, renamed=None):
    """Write the source's segment information, track properties, chapters, tags and attachments to the copy.

    tools are mkvextract and mkvpropedit. renamed gives the new name of each renamed chapter, by identifier.
    Only headers change; the compressed data stays as it is.
    """
    extract, edit = tools
    scratch = Path(scratch)
    if options := header_edits(source, written, tracks):
        run(edit, str(written), *options)

    def exported(kind):
        target = scratch / f'source-{kind}.xml'
        target.unlink(missing_ok=True)
        run(extract, str(source), kind, str(target))
        if not target.is_file() or not target.stat().st_size:
            return None
        return safe_xml.parse(target).getroot()

    chapters = exported('chapters')
    chapter_file = ''
    if chapters is not None:
        for atom in chapters.iter('ChapterAtom'):
            uid = int(atom.findtext('ChapterUID') or 0)
            if renamed and uid in renamed:
                for text in atom.findall('ChapterDisplay/ChapterString'):
                    text.text = renamed[uid]
        chapter_file = scratch / 'kept-chapters.xml'
        ElementTree.ElementTree(chapters).write(chapter_file, encoding='utf-8', xml_declaration=True)
    run(edit, str(written), '--chapters', str(chapter_file))

    originals = mkv.tracks(mkv.read(source))
    known = {mkv.get(track, 'TrackUID') for track in originals}
    document = tag_document(exported('tags'), track_identifiers(written, tracks, source), known, renamed=renamed)
    # Further tracks made from nothing keep whatever tags the copy gave them.
    made = {mkv.get(copy, 'TrackUID') for copy, plan in zip(mkv.tracks(mkv.read(written)), tracks)
            if plan.source is None}
    if made:
        target = scratch / 'written-tags.xml'
        target.unlink(missing_ok=True)
        run(extract, str(written), 'tags', str(target))
        if target.is_file() and target.stat().st_size:
            for tag in safe_xml.parse(target).getroot().findall('Tag'):
                named = [int(node.text) for node in tag.findall('Targets/TrackUID')]
                if named and set(named) <= made:
                    document.append(tag)
    tag_file = ''
    if len(document):
        tag_file = scratch / 'kept-tags.xml'
        ElementTree.ElementTree(document).write(tag_file, encoding='utf-8', xml_declaration=True)
    run(edit, str(written), '--tags', f'all:{tag_file}')
    _restore_attachments(source, written, edit, scratch, run)
    # Last, so that no later edit can round it again.
    wanted = mkv.get(mkv.read(source)[mkv.INFO], 'DateUTC')
    if wanted is not None and mkv.get(mkv.read(written)[mkv.INFO], 'DateUTC') != wanted:
        mkv.set_date(written, wanted)


def _attachment_summary(document):
    return [_flat(entry) for _, entry in document[mkv.ATTACHMENTS]]


def _restore_attachments(source, written, edit, scratch, run):
    wanted, found = mkv.read(source)[mkv.ATTACHMENTS], mkv.read(written)[mkv.ATTACHMENTS]
    if [_flat(entry) for _, entry in wanted] == [_flat(entry) for _, entry in found]:
        return
    options = []
    for _, entry in found:
        options += ['--delete-attachment', f'={mkv.get(entry, "FileUID")}']
    if options:
        run(edit, str(written), *options)
    options = []
    for number, (data, (_, entry)) in enumerate(zip(mkv.attachment_data(source), wanted)):
        held = scratch / f'attachment-{number}'
        held.write_bytes(data)
        options += ['--attachment-name', mkv.get(entry, 'FileName', ''),
                    '--attachment-mime-type', mkv.get(entry, 'FileMediaType', '')]
        description = mkv.get(entry, 'FileDescription')
        if description is not None:
            options += ['--attachment-description', description]
        options += ['--attachment-uid', str(mkv.get(entry, 'FileUID')), '--add-attachment', str(held)]
    if options:
        # Names, descriptions and types come from the source file. Given as plain arguments, one starting with '@' is
        # read by MKVToolNix as a file of options (R9), so they go in a JSON options file, where every entry is literal.
        listing = scratch / 'attachment-options.json'
        listing.write_text(json.dumps(options), encoding='utf-8')
        run(edit, str(written), f'@{listing}')


# ---------------------------------------------------------------------------------------------------------
# Comparing

def _normal(name, value):
    if isinstance(value, float):
        return float(f'{value:.6g}')
    return value


def _flat(element, ignored=()):
    """A comparable form of a master element: defaults left out, and order kept only between equal names."""
    parent = element
    found = []
    for identity, value in element:
        name = mkv.name_of(identity)
        if name in ignored:
            continue
        if isinstance(value, list):
            inner = _flat(value, ignored)
            if inner or name not in ('Targets', 'Video', 'Audio', 'Colour', 'Projection'):
                found.append((identity, name, inner))
            continue
        value = _normal(name, value)
        default = DEFAULTS.get(name)
        if name in ('DisplayWidth', 'DisplayHeight') and not mkv.get(parent, 'DisplayUnit', 0):
            wide = name == 'DisplayWidth'
            default = mkv.get(parent, 'PixelWidth' if wide else 'PixelHeight', 0) - sum(
                mkv.get(parent, crop, 0)
                for crop in (('PixelCropLeft', 'PixelCropRight') if wide else ('PixelCropTop', 'PixelCropBottom')))
        if name == 'OutputSamplingFrequency':
            default = _normal(name, mkv.get(parent, 'SamplingFrequency', 8000.0))
        if default is None or value != default:
            found.append((identity, name, value))
    found.sort(key=lambda item: item[0])
    return tuple((name, value) for _, name, value in found)


def _paths(flat, prefix=()):
    """Every value of a comparable element, by the path of names that leads to it."""
    result = {}
    for name, value in flat:
        if isinstance(value, tuple) and value:
            for path, values in _paths(value, prefix + (name,)).items():
                result.setdefault(path, []).extend(values)
        else:
            result.setdefault(prefix + (name,), []).append(value)
    return result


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


def _word(path):
    for name in reversed(path):
        if name in WORDS:
            return WORDS[name]
    name = path[-1]
    return 'the ' + ''.join(' ' + c.lower() if c.isupper() else c for c in name).strip().replace('flag ', '') + (
        ' flag' if name.startswith('Flag') else ' setting')


def _info_losses(before, after, allowed):
    old, new = (_flat(document[mkv.INFO], WRITER | allowed) for document in (before, after))
    old, new = _paths(old), _paths(new)
    # A file without an identifier may be given one.
    if ('SegmentUUID',) not in old:
        new.pop(('SegmentUUID',), None)
    return {_word(path[:1]) for path in old.keys() | new.keys() if old.get(path) != new.get(path)}


def _same_setup(original, copy):
    """Whether the codec setup data of a copy says what the source's says."""
    old, new = mkv.get(original, 'CodecPrivate'), mkv.get(copy, 'CodecPrivate')
    # Setup data added where a track had none loses nothing; the packets are checked separately.
    if old is None or old == new:
        return True
    # FFmpeg rewrites the flags of HEVC setup data that say whether each list is complete.
    return (new is not None and mkv.get(original, 'CodecID') == 'V_MPEGH/ISO/HEVC'
            and normalized_hevc_configuration(old) == normalized_hevc_configuration(new))


def _unpacked(source, written, before, after, tracks):
    """Source tracks whose stored compression the copy dropped with every frame still the same.

    Returns {source position: the steps that undo the compression} and the names of tracks whose frames differ.
    """
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    if len(copies) != len(tracks):
        return {}, set()
    found = {}
    for copy, plan in zip(copies, tracks):
        if plan.kind != 'copy' or mkv.get(copy, 'ContentEncodings') is not None:
            continue
        if steps := mkv.compression(originals[plan.source]):
            found[plan.source] = steps, mkv.get(originals[plan.source], 'TrackNumber'), mkv.get(copy, 'TrackNumber')
    if not found:
        return {}, set()
    try:
        old = mkv.frame_digests(source, {number: steps for steps, number, _ in found.values()})
        new = mkv.frame_digests(written, {number: [] for _, _, number in found.values()})
        kept = {}
        for position, (steps, first, second) in found.items():
            if old[first] == new[second]:
                # Setup data stored compressed is compared unpacked too.
                setup = mkv.get(originals[position], 'CodecPrivate')
                kept[position] = steps, None if setup is None else mkv.uncompressed(setup, steps, mkv.SETUP)
    except ValueError:
        return {}, set()
    return kept, {f'the packet data of track {position + 1}' for position in found if position not in kept}


def _track_losses(before, after, tracks, left_out, additions, unpacked):
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    names = set()
    if len(copies) != len(tracks):
        return {f'the expected number of tracks ({len(tracks)}, not {len(copies)})'}
    carried = {plan.source for plan in tracks if plan.kind in ('copy', 'converted')}
    for position in range(len(originals)):
        if position not in carried and position not in left_out:
            names.add(f'track {position + 1}')
    for copy, plan in zip(copies, tracks):
        if plan.kind not in ('copy', 'converted'):
            continue
        expected = list(originals[plan.source])

        def replace(element, value):
            identity = mkv.IDS[element]
            expected[:] = [item for item in expected if item[0] != identity]
            if value is not None:
                expected.append((identity, value))

        if plan.kind == 'copy' and plan.source in unpacked:
            # Compression removed with the same frames loses nothing.
            replace('ContentEncodings', None)
            replace('CodecPrivate', unpacked[plan.source][1])
        for disposition, value in plan.flags.items():
            if disposition in FLAGS:
                replace(FLAGS[disposition][0], int(value))
        if plan.name is not None:
            replace('Name', plan.name)
        old, new = _paths(_flat(expected, STORAGE)), _paths(_flat(copy, STORAGE))
        if ('LanguageBCP47',) in old:
            # The newer language code decides; the old three-letter one only repeats it.
            old.pop(('Language',), None)
            new.pop(('Language',), None)
        changed = {path for path in old.keys() | new.keys() if old.get(path) != new.get(path)}
        if _same_setup(expected, copy):
            changed.discard(('CodecPrivate',))
        # The highest block addition number says nothing when no block carries an addition.
        if mkv.get(originals[plan.source], 'TrackNumber') not in additions and not mkv.get(copy, 'MaxBlockAdditionID'):
            changed.discard(('MaxBlockAdditionID',))
        if plan.kind == 'converted':
            changed = {path for path in changed
                       if path[0] in IDENTITY | {'TrackUID'} or path in CONVERTED_VIDEO
                       or path in COLOUR_PATHS and path in old}
        names.update(f'{_word(path)} of track {plan.source + 1}'
                     for path in changed
                     if path[0] not in plan.edited and not (len(path) > 1 and path[1] in plan.edited))
    return names


def _chapter_losses(before, after, renamed):
    def editions(document):
        return mkv.children(document[mkv.CHAPTERS], 'EditionEntry')

    def compare(old, new, where, names):
        """Compare one edition or chapter and those inside it."""
        label = {'ChapterAtom', 'EditionEntry'}
        mine, theirs = _paths(_flat(old, label)), _paths(_flat(new, label))
        uid = mkv.get(old, 'ChapterUID')
        if renamed and uid in renamed:
            mine[('ChapterDisplay', 'ChapString')] = [renamed[uid]] * len(
                mine.get(('ChapterDisplay', 'ChapString'), []))
        # An identifier, or the newer form of a language code, may be added where there was none.
        for path in [('ChapterUID',), ('EditionUID',), ('ChapterDisplay', 'ChapLanguageBCP47')]:
            if path not in mine:
                theirs.pop(path, None)
        for path in mine.keys() | theirs.keys():
            if mine.get(path) != theirs.get(path):
                names.add(f'{_word(path)} of {where}')
        inner = [mkv.children(element, 'ChapterAtom') for element in (old, new)]
        if len(inner[0]) != len(inner[1]):
            names.add(f'the chapters inside {where}')
        for number, (first, second) in enumerate(zip(*inner), 1):
            compare(first, second, f'{where.split(" chapter ")[0]} chapter {number}', names)

    old, new = editions(before), editions(after)
    names = set()
    if len(old) != len(new):
        names.add(f'the chapter sets ({len(old)}, not {len(new)})')
    for number, (first, second) in enumerate(zip(old, new), 1):
        compare(first, second, f'chapter set {number}', names)
    return names


def _entry(element):
    return _flat(element)


def _tag_entries(document):
    """Every tag entry with what it is aimed at, as (level, type, targets, entry)."""
    found = []
    for tag in mkv.children(document[mkv.TAGS], 'Tag'):
        targets = mkv.get(tag, 'Targets', [])
        aimed = tuple((kind, value) for kind in ('TagTrackUID', 'TagEditionUID', 'TagChapterUID',
                                                 'TagAttachmentUID')
                      for value in mkv.children(targets, kind))
        level = mkv.get(targets, 'TargetTypeValue', 50)
        word = mkv.get(targets, 'TargetType')
        for entry in mkv.children(tag, 'SimpleTag'):
            found.append((level, word, aimed, entry))
    return found


def _tag_name(level, aimed, entry):
    kinds = {'TagTrackUID': 'a track', 'TagEditionUID': 'a chapter set', 'TagChapterUID': 'a chapter',
             'TagAttachmentUID': 'an attachment'}
    about = ' and '.join(dict.fromkeys(kinds[kind] for kind, _ in aimed)) or f'the file (level {level})'
    return f'the {mkv.get(entry, "TagName", "unnamed")} tag about {about}'


def _tag_losses(before, after, tracks, renamed, managed):
    originals, copies = mkv.tracks(before), mkv.tracks(after)
    primary, others, made = {}, {}, set()
    if len(copies) == len(tracks):
        for copy, plan in zip(copies, tracks):
            if plan.source is None:
                made.add(mkv.get(copy, 'TrackUID'))
                continue
            old = mkv.get(originals[plan.source], 'TrackUID')
            if plan.kind in ('copy', 'converted'):
                primary[old] = mkv.get(copy, 'TrackUID')
            else:
                others.setdefault(old, []).append(mkv.get(copy, 'TrackUID'))
    known = {mkv.get(track, 'TrackUID') for track in originals}
    expected, described = Counter(), {}
    for level, word, aimed, entry in _tag_entries(before):
        if managed and managed(level, aimed, entry):
            continue
        named = [value for kind, value in aimed if kind == 'TagTrackUID']
        for chosen in retargeted(named, primary, others, known):
            targets = tuple(sorted([(kind, value) for kind, value in aimed if kind != 'TagTrackUID']
                                   + [('TagTrackUID', uid) for uid in chosen]))
            held = entry
            title = next((renamed[value] for kind, value in aimed
                          if renamed and kind == 'TagChapterUID' and value in renamed), None)
            if title is not None and mkv.get(entry, 'TagName', '').upper() == 'TITLE':
                held = [(identity, title if identity == mkv.IDS['TagString'] else value)
                        for identity, value in entry]
            key = (level, word, targets, _entry(held))
            expected[key] += 1
            described[key] = _tag_name(level, aimed, entry)
    found = Counter()
    for level, word, aimed, entry in _tag_entries(after):
        named = [value for kind, value in aimed if kind == 'TagTrackUID']
        if named and set(named) <= made:
            continue
        key = (level, word, tuple(sorted(aimed)), _entry(entry))
        found[key] += 1
        described.setdefault(key, _tag_name(level, aimed, entry))
    names = {described[key] for key in expected - found}
    if not managed:
        names.update(f'an unchanged set of tags (found {described[key]} twice or new)' for key in found - expected)
    return names


def _attachment_losses(before, after):
    old, new = (_attachment_summary(document) for document in (before, after))
    if old == new:
        return set()
    names = set()
    for entry in old:
        if entry in new:
            new.remove(entry)
            continue
        names.add(f'attachment “{dict(entry).get("FileName", "unnamed")}” or its details')
    if new and not names:
        names.add('an unchanged set of attachments')
    return names


def differences(source, written, tracks=None, *, left_out=(), renamed=None, info_changes=(), managed=None,
                check_blocks=True):
    """Names of everything the new file does not hold as the source does, in words. Empty means all kept.

    tracks describes the new file's tracks in order; without it each is a plain copy of the same track.
    left_out are positions of source tracks the job removed on purpose. renamed maps chapter identifiers to
    their new names. info_changes names segment elements changed on purpose. managed says which source tag
    entries the job rewrote on purpose, and then further tags are accepted.
    """
    before, after = mkv.read(source), mkv.read(written)
    if tracks is None:
        tracks = [Track(position, 'copy') for position in range(len(mkv.tracks(before)))]
    names = _info_losses(before, after, set(info_changes))
    old_blocks = mkv.blocks(source) if check_blocks else {}
    additions = {number for number, held in old_blocks.items() if any(item[0] == 'addition' for item in held)}
    unpacked, different = _unpacked(source, written, before, after, tracks) if check_blocks else ({}, set())
    names |= different
    names |= _track_losses(before, after, tracks, set(left_out), additions, unpacked)
    names |= _chapter_losses(before, after, renamed)
    names |= _tag_losses(before, after, tracks, renamed, managed)
    names |= _attachment_losses(before, after)
    if check_blocks:
        copies = mkv.tracks(after)
        if len(copies) == len(tracks):
            originals = mkv.tracks(before)
            old, new = old_blocks, mkv.blocks(written)
            for copy, plan in zip(copies, tracks):
                if plan.kind != 'copy':
                    continue
                first = old.get(mkv.get(originals[plan.source], 'TrackNumber'), Counter())
                second = new.get(mkv.get(copy, 'TrackNumber'), Counter())
                for kind in {item[0] for item in (first - second) + (second - first)}:
                    names.add(f'the {kind} data of track {plan.source + 1}')
    return sorted(names)


# Elements neither FFmpeg nor MKVToolNix's header editor can write into a copy.
UNWRITABLE_TRACK = ('ContentEncodings', 'TrackTranslate', 'TrackOperation', 'AttachmentLink', 'MinCache',
                    'MaxCache', 'CodecDecodeAll', 'TrackOverlay', 'DefaultDecodedFieldDuration',
                    'TrackTimestampScale', 'UncompressedFourCC', 'ChannelPositions')


# The identifiers of the Dolby Vision descriptions (dvcC and dvvC), which FFmpeg copies.
DOLBY_VISION_MAPPINGS = (0x64766343, 0x64767643)


def expected_losses(source):
    """What a remux of this MKV into an MKV is known beforehand to be unable to keep, in the same words."""
    document = mkv.read(source)
    names = set()
    info = _paths(_flat(document[mkv.INFO]))
    for element in ('SegmentFamily', 'ChapterTranslate', 'TimestampScale'):
        if any(path[0] == element for path in info):
            names.add(WORDS[element])
    for position, track in enumerate(mkv.tracks(document), 1):
        present = {name for name, _ in _flat(track)} | {
            path[-1] for path in _paths(_flat(track))}
        # A copy stores such compression unpacked, which loses nothing. The finished file's frames are compared.
        if mkv.compression(track):
            present.discard('ContentEncodings')
        names.update(f'{WORDS[element]} of track {position}' for element in UNWRITABLE_TRACK if element in present)
        if mkv.get(track, 'CodecID') == 'V_VP9' and mkv.get(track, 'CodecPrivate'):
            names.add(f'{WORDS["CodecPrivate"]} of track {position}')
        # FFmpeg writes only the Dolby Vision descriptions of extra picture data.
        if any(mkv.get(mapping, 'BlockAddIDType') not in DOLBY_VISION_MAPPINGS
               for mapping in mkv.children(track, 'BlockAdditionMapping')):
            names.add(f'{WORDS["BlockAdditionMapping"]} of track {position}')
    return sorted(names)
