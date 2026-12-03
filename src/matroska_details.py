# Read every element of a Matroska file, so that a copy can be compared with its source element by element.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://www.matroska.org/technical/elements.html

"""A small EBML reader for the Matroska elements a copy must keep (D-058).

FFprobe reports only part of a Matroska file, and MKVToolNix does not report every element either, so the
verification reads the file itself. Elements are returned as (identity, value) pairs. A master element's value
is a list of such pairs. Number, text and float values are converted; everything else stays as bytes.
"""
import bz2
from collections import Counter
import hashlib
import struct
import zlib

SEGMENT, CLUSTER, SEEKHEAD, CUES, VOID, CRC = 0x18538067, 0x1F43B675, 0x114D9B74, 0x1C53BB6B, 0xEC, 0xBF
INFO, TRACKS, CHAPTERS, TAGS, ATTACHMENTS = 0x1549A966, 0x1654AE6B, 0x1043A770, 0x1254C367, 0x1941A469

# identity: (name, kind). Kinds are m(aster), u(nsigned), i(nteger), f(loat), s(tring) and b(inary).
_TABLE = """
1549A966 Info m|1654AE6B Tracks m|1043A770 Chapters m|1254C367 Tags m|1941A469 Attachments m
73A4 SegmentUUID b|7384 SegmentFilename s|3CB923 PrevUUID b|3C83AB PrevFilename s|3EB923 NextUUID b
3E83BB NextFilename s|4444 SegmentFamily b|6924 ChapterTranslate m|69A5 ChapterTranslateID b
69BF ChapterTranslateCodec u|69FC ChapterTranslateEditionUID u|2AD7B1 TimestampScale u|4489 Duration f
4461 DateUTC i|7BA9 Title s|4D80 MuxingApp s|5741 WritingApp s
AE TrackEntry m|D7 TrackNumber u|73C5 TrackUID u|83 TrackType u|B9 FlagEnabled u|88 FlagDefault u
55AA FlagForced u|55AB FlagHearingImpaired u|55AC FlagVisualImpaired u|55AD FlagTextDescriptions u
55AE FlagOriginal u|55AF FlagCommentary u|9C FlagLacing u|6DE7 MinCache u|6DF8 MaxCache u
23E383 DefaultDuration u|234E7A DefaultDecodedFieldDuration u|23314F TrackTimestampScale f
537F TrackOffset i|55EE MaxBlockAdditionID u|41E4 BlockAdditionMapping m|41F0 BlockAddIDValue u
41A4 BlockAddIDName s|41E7 BlockAddIDType u|41ED BlockAddIDExtraData b|536E Name s|22B59C Language s
22B59D LanguageBCP47 s|86 CodecID s|63A2 CodecPrivate b|258688 CodecName s|7446 AttachmentLink u
AA CodecDecodeAll u|6FAB TrackOverlay u|56AA CodecDelay u|56BB SeekPreRoll u|6624 TrackTranslate m
66FC TrackTranslateEditionUID u|66BF TrackTranslateCodec u|66A5 TrackTranslateTrackID b|E0 Video m
E1 Audio m|E2 TrackOperation m|E3 TrackCombinePlanes m|E4 TrackPlane m|E5 TrackPlaneUID u
E6 TrackPlaneType u|E9 TrackJoinBlocks m|ED TrackJoinUID u|6D80 ContentEncodings m|6240 ContentEncoding m
5031 ContentEncodingOrder u|5032 ContentEncodingScope u|5033 ContentEncodingType u
5034 ContentCompression m|4254 ContentCompAlgo u|4255 ContentCompSettings b|5035 ContentEncryption m
47E1 ContentEncAlgo u|47E2 ContentEncKeyID b|47E7 ContentEncAESSettings m|47E8 AESSettingsCipherMode u
47E3 ContentSignature b|47E4 ContentSigKeyID b|47E5 ContentSigAlgo u|47E6 ContentSigHashAlgo u
9A FlagInterlaced u|9D FieldOrder u|53B8 StereoMode u|53B9 OldStereoMode u|53C0 AlphaMode u
B0 PixelWidth u|BA PixelHeight u|54AA PixelCropBottom u|54BB PixelCropTop u|54CC PixelCropLeft u
54DD PixelCropRight u|54B0 DisplayWidth u|54BA DisplayHeight u|54B2 DisplayUnit u|54B3 AspectRatioType u
2EB524 UncompressedFourCC b|2383E3 FrameRate f|55B0 Colour m|55B1 MatrixCoefficients u|55B2 BitsPerChannel u
55B3 ChromaSubsamplingHorz u|55B4 ChromaSubsamplingVert u|55B5 CbSubsamplingHorz u
55B6 CbSubsamplingVert u|55B7 ChromaSitingHorz u|55B8 ChromaSitingVert u|55B9 Range u
55BA TransferCharacteristics u|55BB Primaries u|55BC MaxCLL u|55BD MaxFALL u|55D0 MasteringMetadata m
55D1 PrimaryRChromaticityX f|55D2 PrimaryRChromaticityY f|55D3 PrimaryGChromaticityX f
55D4 PrimaryGChromaticityY f|55D5 PrimaryBChromaticityX f|55D6 PrimaryBChromaticityY f
55D7 WhitePointChromaticityX f|55D8 WhitePointChromaticityY f|55D9 LuminanceMax f|55DA LuminanceMin f
7670 Projection m|7671 ProjectionType u|7672 ProjectionPrivate b|7673 ProjectionPoseYaw f
7674 ProjectionPosePitch f|7675 ProjectionPoseRoll f|B5 SamplingFrequency f|78B5 OutputSamplingFrequency f
9F Channels u|7D7B ChannelPositions b|6264 BitDepth u|52F1 Emphasis u
45B9 EditionEntry m|45BC EditionUID u|45BD EditionFlagHidden u|45DB EditionFlagDefault u
45DD EditionFlagOrdered u|4520 EditionDisplay m|4521 EditionString s|45E4 EditionLanguageIETF s
B6 ChapterAtom m|73C4 ChapterUID u|5654 ChapterStringUID s|91 ChapterTimeStart u|92 ChapterTimeEnd u
98 ChapterFlagHidden u|4598 ChapterFlagEnabled u|6E67 ChapterSegmentUUID b|4588 ChapterSkipType u
6EBC ChapterSegmentEditionUID u|63C3 ChapterPhysicalEquiv u|8F ChapterTrack m|89 ChapterTrackUID u
80 ChapterDisplay m|85 ChapString s|437C ChapLanguage s|437D ChapLanguageBCP47 s|437E ChapCountry s
6944 ChapProcess m|6955 ChapProcessCodecID u|450D ChapProcessPrivate b|6911 ChapProcessCommand m
6922 ChapProcessTime u|6933 ChapProcessData b
7373 Tag m|63C0 Targets m|68CA TargetTypeValue u|63CA TargetType s|63C5 TagTrackUID u|63C9 TagEditionUID u
63C4 TagChapterUID u|63C6 TagAttachmentUID u|67C8 SimpleTag m|45A3 TagName s|447A TagLanguage s
447B TagLanguageBCP47 s|4484 TagDefault u|44B4 TagDefaultBogus u|4487 TagString s|4485 TagBinary b
61A7 AttachedFile m|467E FileDescription s|466E FileName s|4660 FileMediaType s|465C FileData b
46AE FileUID u|4675 FileReferral b|4661 FileUsedStartTime u|4662 FileUsedEndTime u
A0 BlockGroup m|A1 Block b|A3 SimpleBlock b|75A1 BlockAdditions m|A6 BlockMore m|EE BlockAddID u|A5 BlockAdditional b
9B BlockDuration u|FA ReferencePriority u|FB ReferenceBlock i|A4 CodecState b|75A2 DiscardPadding i
8E Slices b
"""
ELEMENTS = {int(identity, 16): (name, kind) for identity, name, kind in
            (entry.split() for line in _TABLE.split('\n') for entry in line.split('|') if entry)}
IDS = {name: identity for identity, (name, _) in ELEMENTS.items()}


def name_of(identity):
    return ELEMENTS.get(identity, (f'0x{identity:X}', 'b'))[0]


def _number(data, at, keep_marker):
    """An EBML variable-width number at data[at:], as (value, width). None means an unknown size."""
    first = data[at]
    if not first:
        raise ValueError('Invalid Matroska element header.')
    width = 9 - first.bit_length()
    value = int.from_bytes(data[at:at + width], 'big')
    if keep_marker:
        return value, width
    value ^= 1 << (7 * width)
    return (None if value == (1 << (7 * width)) - 1 else value), width


def _header(file, end, cut_short=False):
    """The next element's (identity, data size, data start), or None at the end."""
    start = file.tell()
    if start >= end:
        return None
    head = file.read(min(12, end - start))
    try:
        identity, first = _number(head, 0, True)
        size, second = _number(head, first, False)
    except IndexError:
        raise ValueError('Truncated Matroska element header.') from None
    data = start + first + second
    # In a file that stops early, the segment states more than there is.
    if data > end or size is not None and data + size > end and not (cut_short and identity == SEGMENT):
        raise ValueError('A Matroska element extends past its parent.')
    file.seek(data)
    return identity, size, data


def _convert(identity, data):
    kind = ELEMENTS.get(identity, ('', 'b'))[1]
    if kind == 'u':
        return int.from_bytes(data, 'big')
    if kind == 'i':
        return int.from_bytes(data, 'big', signed=True) if data else 0
    if kind == 'f':
        if len(data) in (4, 8):
            return struct.unpack('>f' if len(data) == 4 else '>d', data)[0]
        return 0.0
    if kind == 's':
        return data.split(b'\0', 1)[0].decode('utf-8', 'replace')
    return data


def parse(data):
    """The elements held in a master element's data. Padding and checksums are left out."""
    found, at = [], 0
    while at < len(data):
        try:
            identity, first = _number(data, at, True)
            size, second = _number(data, at + first, False)
        except IndexError:
            raise ValueError('Truncated Matroska element header.') from None
        start = at + first + second
        if size is None or start + size > len(data):
            raise ValueError('A Matroska element extends past its parent.')
        at = start + size
        if identity in (VOID, CRC):
            continue
        payload = data[start:at]
        if ELEMENTS.get(identity, ('', 'b'))[1] == 'm':
            found.append((identity, parse(payload)))
        else:
            found.append((identity, _convert(identity, payload)))
    return found


def _next(file, end, path_length):
    """The next element inside the segment. A final cluster cut short by an incomplete file ends the reading."""
    start = file.tell()
    try:
        return _header(file, end)
    except ValueError:
        file.seek(start)
        if end >= path_length and file.read(4) == CLUSTER.to_bytes(4, 'big'):
            return None
        raise


def _segment(file, length):
    file.seek(0)
    while header := _header(file, length, True):
        identity, size, data = header
        end = length if size is None else min(data + size, length)
        if identity == SEGMENT:
            return data, end
        file.seek(end)
    raise ValueError('This is not a Matroska file.')


def read(path):
    """The segment's information, tracks, chapters, tags and attachments as {identity: [children]}.

    Repeated top-level elements are joined. Attached file data is replaced by its SHA-256.
    """
    wanted = {INFO, TRACKS, CHAPTERS, TAGS, ATTACHMENTS}
    result = {identity: [] for identity in wanted}
    with open(path, 'rb') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if size is None:
                # A live recording leaves clusters unsized. Their elements are then read one by one.
                if identity != CLUSTER:
                    raise ValueError('A Matroska element has no size.')
                continue
            if identity in wanted:
                if identity == ATTACHMENTS:
                    result[identity].extend(_attachments(file, data + size))
                else:
                    result[identity].extend(parse(file.read(size)))
            file.seek(data + size)
    return result


def _attachments(file, end):
    found = []
    while header := _header(file, end):
        identity, size, data = header
        if identity == IDS['AttachedFile']:
            children = []
            while child := _header(file, data + size):
                kind, length, begin = child
                if kind == IDS['FileData']:
                    digest, left = hashlib.sha256(), length
                    while left and (block := file.read(min(left, 1 << 20))):
                        digest.update(block)
                        left -= len(block)
                    children.append((kind, digest.hexdigest().encode()))
                elif kind not in (VOID, CRC):
                    children.append((kind, _convert(kind, file.read(length))))
                file.seek(begin + length)
            found.append((identity, children))
        file.seek(data + size)
    return found


def attachment_data(path):
    """The bytes of every attached file, in order."""
    found = []
    with open(path, 'rb') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if size is None:
                if identity != CLUSTER:
                    raise ValueError('A Matroska element has no size.')
                continue
            if identity == ATTACHMENTS:
                while entry := _header(file, data + size):
                    kind, width, begin = entry
                    if kind == IDS['AttachedFile']:
                        content = b''
                        while child := _header(file, begin + width):
                            inner, count, at = child
                            if inner == IDS['FileData']:
                                content = file.read(count)
                            file.seek(at + count)
                        found.append(content)
                    file.seek(begin + width)
            file.seek(data + size)
    return found


def set_date(path, nanoseconds):
    """Write the file date to the nanosecond, in place. The file must already hold a date.

    MKVToolNix writes whole seconds only. The date keeps its eight bytes, so nothing moves; a checksum of the
    segment information is worked out again.
    """
    found = False
    with open(path, 'r+b') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if size is None:
                if identity != CLUSTER:
                    raise ValueError('A Matroska element has no size.')
                continue
            if identity == INFO:
                content = bytearray(file.read(size))
                file.seek(data)
                date = checksum = None
                while child := _header(file, data + size):
                    kind, width, begin = child
                    if kind == IDS['DateUTC'] and width == 8:
                        date = begin - data
                    elif kind == CRC and width == 4:
                        checksum = begin - data
                    file.seek(begin + width)
                if date is not None:
                    content[date:date + 8] = nanoseconds.to_bytes(8, 'big', signed=True)
                    if checksum is not None:
                        # The checksum comes first and covers everything after it.
                        content[checksum:checksum + 4] = zlib.crc32(content[checksum + 4:]).to_bytes(4, 'little')
                    file.seek(data)
                    file.write(content)
                    found = True
            file.seek(data + size)
    if not found:
        raise RuntimeError('The file date could not be written back.')


# Stored compression that can be undone exactly: zlib, bzlib and removed headers.
ZLIB, BZLIB, HEADER_REMOVAL = 0, 1, 3
# What stored compression applies to: every frame, and the codec setup data.
FRAMES, SETUP = 1, 2


def compression(track):
    """The steps that undo a track's stored compression, as (applies to, method, settings), in order.

    None when the track stores none, or when anything in its content encodings is not such compression
    (encryption, another method, or an element this reader does not know).
    """
    def only(element, *names):
        return all(name_of(identity) in names for identity, _ in element)

    holder = get(track, 'ContentEncodings')
    if not holder or not only(holder, 'ContentEncoding'):
        return None
    steps = []
    for encoding in children(holder, 'ContentEncoding'):
        packing = get(encoding, 'ContentCompression')
        if (packing is None or get(encoding, 'ContentEncodingType', 0)
                or not only(encoding, 'ContentEncodingOrder', 'ContentEncodingScope', 'ContentEncodingType',
                            'ContentCompression')
                or not only(packing, 'ContentCompAlgo', 'ContentCompSettings')):
            return None
        method, scope = get(packing, 'ContentCompAlgo', ZLIB), get(encoding, 'ContentEncodingScope', FRAMES)
        if method not in (ZLIB, BZLIB, HEADER_REMOVAL) or not 0 < scope <= (FRAMES | SETUP):
            return None
        steps.append((get(encoding, 'ContentEncodingOrder', 0), scope, method,
                      get(packing, 'ContentCompSettings', b'')))
    # The encoding applied last is undone first.
    return [step[1:] for step in sorted(steps, reverse=True)]


def uncompressed(data, steps, applies_to):
    """The data with its stored compression undone. Raises ValueError for data that does not unpack whole."""
    for scope, method, settings in steps:
        if not scope & applies_to:
            continue
        if method == HEADER_REMOVAL:
            data = settings + data
            continue
        unpacker = zlib.decompressobj() if method == ZLIB else bz2.BZ2Decompressor()
        try:
            data = unpacker.decompress(data)
        except (zlib.error, OSError):
            raise ValueError('Compressed Matroska data is damaged.') from None
        if not unpacker.eof or unpacker.unused_data:
            raise ValueError('Compressed Matroska data is damaged.')
    return data


def _frames(block):
    """The track number of a block and the frames laced into it."""
    try:
        number, width = _number(block, 0, False)
        flags, at = block[width + 2], width + 3
        lacing = flags & 0x06
        if not lacing:
            return number, [block[at:]]
        count, at = block[at] + 1, at + 1
        sizes = []
        if lacing == 0x02:  # Xiph
            for _ in range(count - 1):
                size = 0
                while block[at] == 255:
                    size, at = size + 255, at + 1
                size, at = size + block[at], at + 1
                sizes.append(size)
        elif lacing == 0x06:  # EBML: the first size, then each difference from the one before
            for position in range(count - 1):
                length = 9 - block[at].bit_length()
                value = int.from_bytes(block[at:at + length], 'big') ^ (1 << (7 * length))
                at += length
                sizes.append(value if not position else sizes[-1] + value - ((1 << (7 * length - 1)) - 1))
        else:  # Fixed size
            if (len(block) - at) % count:
                raise ValueError('Invalid Matroska lacing.')
            sizes = [(len(block) - at) // count] * (count - 1)
        found = []
        for size in sizes:
            if size < 0 or at + size > len(block):
                raise ValueError('Invalid Matroska lacing.')
            found.append(block[at:at + size])
            at += size
        return number, [*found, block[at:]]
    except IndexError:
        raise ValueError('Truncated Matroska block.') from None


def frame_digests(path, wanted):
    """For each wanted track number, the count and a SHA-256 of its frames in order, uncompressed.

    wanted is {track number: the steps that undo its stored compression}.
    """
    found = {number: [0, hashlib.sha256()] for number in wanted}

    def take(begin, width):
        file.seek(begin)
        head = file.read(min(8, width))
        if _number(head, 0, False)[0] not in wanted:
            return
        file.seek(begin)
        number, frames = _frames(file.read(width))
        for frame in frames:
            data = uncompressed(frame, wanted[number], FRAMES)
            found[number][0] += 1
            found[number][1].update(len(data).to_bytes(8, 'big') + data)

    with open(path, 'rb') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if identity == CLUSTER:
                continue
            if size is None:
                raise ValueError('A Matroska element has no size.')
            if identity == IDS['SimpleBlock']:
                take(data, size)
            elif identity == IDS['BlockGroup']:
                while child := _header(file, data + size):
                    kind, width, begin = child
                    if kind == IDS['Block']:
                        take(begin, width)
                    file.seek(begin + width)
            file.seek(data + size)
    return {number: (count, digest.hexdigest()) for number, (count, digest) in found.items()}


def get(element, name, default=None):
    """The first child of this name in a list of (identity, value) pairs."""
    wanted = IDS[name]
    return next((value for identity, value in element if identity == wanted), default)


def children(element, name):
    wanted = IDS[name]
    return [value for identity, value in element if identity == wanted]


def tracks(document):
    return children(document[TRACKS], 'TrackEntry')


def blocks(path):
    """For every track number, what its blocks hold beyond the compressed pictures and sound.

    Returns {track: Counter} counting each BlockAdditional (by identifier and content), each discard padding,
    each codec state, and the blocks that state a duration or reference other blocks.
    """
    found = {}
    group, additions = IDS['BlockGroup'], IDS['BlockAdditions']
    with open(path, 'rb') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if identity == CLUSTER:
                # Descend. An unsized cluster simply continues until the next one.
                continue
            if size is None:
                raise ValueError('A Matroska element has no size.')
            if identity == group:
                parts = {}
                held = []
                while child := _header(file, data + size):
                    kind, width, begin = child
                    if kind == IDS['Block']:
                        head = file.read(min(8, width))
                        parts['track'] = _number(head, 0, False)[0]
                    elif kind == additions:
                        for _, more in parse(file.read(width)):
                            held.append(('addition', get(more, 'BlockAddID', 1),
                                         hashlib.sha256(get(more, 'BlockAdditional', b'')).hexdigest()))
                    elif kind == IDS['DiscardPadding']:
                        held.append(('discard padding', _convert(kind, file.read(width))))
                    elif kind == IDS['CodecState']:
                        held.append(('codec state', hashlib.sha256(file.read(width)).hexdigest()))
                    elif kind == IDS['ReferencePriority']:
                        held.append(('reference priority', _convert(kind, file.read(width))))
                    file.seek(begin + width)
                if held:
                    found.setdefault(parts.get('track'), Counter()).update(held)
            file.seek(data + size)
    return found


def codec_private_place(path, number):
    """(CodecID, where the track's CodecPrivate data begins in the file, its length, whether the track has any
    ContentEncoding) for the track with this TrackNumber, or ValueError when it is not there. Nothing is changed."""
    wanted = {'TrackNumber': IDS['TrackNumber'], 'CodecID': IDS['CodecID'], 'CodecPrivate': IDS['CodecPrivate'],
              'ContentEncodings': IDS['ContentEncodings']}
    with open(path, 'rb') as file:
        length = file.seek(0, 2)
        start, end = _segment(file, length)
        file.seek(start)
        while header := _next(file, end, length):
            identity, size, data = header
            if size is None:
                raise ValueError('A Matroska element has no size.')
            if identity != TRACKS:
                file.seek(data + size)
                continue
            while entry := _header(file, data + size):
                kind, entry_size, entry_data = entry
                if entry_size is None:
                    raise ValueError('A Matroska element has no size.')
                if kind != IDS['TrackEntry']:
                    file.seek(entry_data + entry_size)
                    continue
                found = {}
                while child := _header(file, entry_data + entry_size):
                    name, child_size, child_data = child
                    if child_size is None:
                        raise ValueError('A Matroska element has no size.')
                    if name in wanted.values():
                        found[name] = (child_data, child_size)
                    file.seek(child_data + child_size)
                if IDS['TrackNumber'] in found:
                    at, count = found[IDS['TrackNumber']]
                    file.seek(at)
                    if int.from_bytes(file.read(count), 'big') == number:
                        codec = ''
                        if IDS['CodecID'] in found:
                            file.seek(found[IDS['CodecID']][0])
                            codec = file.read(found[IDS['CodecID']][1]).split(b'\0', 1)[0].decode('ascii', 'replace')
                        place = found.get(IDS['CodecPrivate'], (0, 0))
                        return codec, place[0], place[1], IDS['ContentEncodings'] in found
                file.seek(entry_data + entry_size)
            break
    raise ValueError(f'Track {number} is not in the file.')
