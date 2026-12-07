# Read every element of a Matroska file, so that a copy can be compared with its source element by element.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Reference: https://www.matroska.org/technical/elements.html

"""A small EBML reader for the Matroska elements a copy must keep (D-058).

FFprobe reports only part of a Matroska file, and MKVToolNix does not report every element either, so the
verification reads the file itself. Elements are returned as (identity, value) pairs. A master element's value
is a list of such pairs. Number, text and float values are converted; everything else stays as bytes.

Main entry points: read() (Info, Tracks, Chapters, Tags and Attachments of a file, with attached file data replaced
by its SHA-256), attachment_data(), frame_digests() (a count and SHA-256 of every wanted track's frames, with stored
compression undone), blocks() (what a block carries beyond its frame), set_date() (rewrite the file date in place) and
codec_private_place(). Callers are the copy-verification code that compares a source file with its copy. Damaged
files raise ValueError, which callers turn into a plain message. Specifications: Matroska (RFC 9559,
https://www.rfc-editor.org/rfc/rfc9559.html) and EBML, its binary format (RFC 8794,
https://www.rfc-editor.org/rfc/rfc8794.html).
"""
# bz2 decompresses bzip2 data, which Matroska stored compression method 1 (BZLIB) uses; see uncompressed().
import bz2
# Counter is a dict that counts how often each item is added; blocks() uses it to tally per-track extras.
from collections import Counter
# hashlib gives SHA-256, used to fingerprint attached files, frames and block extras without keeping their bytes.
import hashlib
# struct.unpack turns raw big-endian bytes into floats (see _convert).
import struct
# zlib decompresses stored compression method 0 and computes the CRC-32 that set_date() must rewrite.
import zlib

# Element identities (as written in the file, length marker included) for the structure the reader walks: Segment is the
# top-level container; Cluster holds the audio and video blocks; SeekHead and Cues are index tables; Void is padding;
# CRC (0xBF) is a CRC-32 checksum of the siblings that follow it. See RFC 8794 (EBML) and RFC 9559 (Matroska):
# https://www.rfc-editor.org/rfc/rfc9559.html
SEGMENT, CLUSTER, SEEKHEAD, CUES, VOID, CRC = 0x18538067, 0x1F43B675, 0x114D9B74, 0x1C53BB6B, 0xEC, 0xBF
# The five Segment children whose contents a copy must keep: Info, Tracks, Chapters, Tags and Attachments.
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
# Build ELEMENTS = {identity number: (name, kind)} from _TABLE: split into lines, split each line on '|' into
# "ID name kind" entries (skipping empty ones), then entry.split() separates the three words and int(x, 16) reads the ID.
ELEMENTS = {int(identity, 16): (name, kind) for identity, name, kind in
            (entry.split() for line in _TABLE.split('\n') for entry in line.split('|') if entry)}
# Reverse map, name -> identity, so code can write IDS['TrackNumber'] instead of a magic number.
IDS = {name: identity for identity, (name, _) in ELEMENTS.items()}


# Name of an element for messages and comparisons. An identity not in the table becomes its hex form with kind 'b'.
def name_of(identity):
    # dict.get with a default tuple; [0] picks the name. f'0x{identity:X}' formats the number as upper-case hex.
    return ELEMENTS.get(identity, (f'0x{identity:X}', 'b'))[0]


def _number(data, at, keep_marker):
    """An EBML variable-width number at data[at:], as (value, width). None means an unknown size."""
    # First byte of the number: its leading zero bits say how many bytes the number occupies (EBML variable-width integer).
    first = data[at]
    # A zero first byte would mean a width over 8 bytes, which EBML (RFC 8794) does not allow, so the data is damaged.
    if not first:
        # ValueError is the module's one error for damaged files; callers turn it into a plain message.
        raise ValueError('Invalid Matroska element header.')
    # bit_length() is 8 for a one-byte number and 1 for a nine-byte one, so 9 - bit_length() is the width in bytes.
    width = 9 - first.bit_length()
    # int.from_bytes(..., 'big') reads the bytes as one big-endian number. A short slice at the end of data gives a short
    # number, which the callers' bounds checks then catch.
    value = int.from_bytes(data[at:at + width], 'big')
    # Element identities keep their length-marker bit (it is part of the identity as written in the file).
    if keep_marker:
        # So return the raw value and its width unchanged.
        return value, width
    # Sizes and values drop the marker bit: XOR with 1 << (7 * width) clears the one bit that marks the width.
    value ^= 1 << (7 * width)
    # A size whose data bits are all ones means 'unknown size' (live recordings); report it as None. Else the number.
    return (None if value == (1 << (7 * width)) - 1 else value), width


def _header(file, end, cut_short=False):
    """The next element's (identity, data size, data start), or None at the end."""
    # Where this element starts, so the size of its header and the end test below can be worked out.
    start = file.tell()
    # Nothing is left in the parent: the caller's loop stops on None.
    if start >= end:
        # Return None at the end of the parent element.
        return None
    # An identity is at most 4 bytes and a size at most 8, so 12 bytes always hold a whole header (fewer near the end).
    head = file.read(min(12, end - start))
    try:
        # Read the identity with its marker bit kept; first is its width in bytes.
        identity, first = _number(head, 0, True)
        # Read the size right after it; second is its width. None means unknown size.
        size, second = _number(head, first, False)
    # Header bytes ran out before a number was complete: data[at] raised IndexError.
    except IndexError:
        # Turn that into the module's ValueError; 'from None' hides the confusing IndexError chain.
        raise ValueError('Truncated Matroska element header.') from None
    # Where the element's data begins: after the identity and size bytes.
    data = start + first + second
    # In a file that stops early, the segment states more than there is.
    # A header that points past its parent is damaged. The one allowed exception (cut_short) is a Segment that claims
    # more bytes than the file holds, as happens with a recording that stopped early.
    if data > end or size is not None and data + size > end and not (cut_short and identity == SEGMENT):
        # Refuse the element rather than read beyond the parent.
        raise ValueError('A Matroska element extends past its parent.')
    # Leave the file position at the start of the data, so the caller can read it or skip it with seek(data + size).
    file.seek(data)
    # The caller gets the identity, the data size (None if unknown) and where the data starts.
    return identity, size, data


# Turn the raw bytes of one element into a Python value by its kind in ELEMENTS: unsigned/signed integer, float, text, or the bytes unchanged. Unknown elements stay as bytes. Never raises.
def _convert(identity, data):
    # Look up the kind of value for this identity; unknown identities are treated as raw bytes ('b').
    kind = ELEMENTS.get(identity, ('', 'b'))[1]
    # Unsigned integer element: big-endian bytes to a number.
    if kind == 'u':
        # An empty value reads as 0.
        return int.from_bytes(data, 'big')
    # Signed integer element (for example DateUTC, in nanoseconds).
    if kind == 'i':
        # An empty value is 0; int.from_bytes with signed=True reads two's complement.
        return int.from_bytes(data, 'big', signed=True) if data else 0
    # Float element: Matroska allows only 4-byte (single) or 8-byte (double) floats.
    if kind == 'f':
        # Pick the right width.
        if len(data) in (4, 8):
            # struct format '>f' is a big-endian 32-bit float, '>d' a big-endian 64-bit float; unpack returns a tuple, so take [0].
            return struct.unpack('>f' if len(data) == 4 else '>d', data)[0]
        # A float of any other length is not valid; use 0.0 instead of failing.
        return 0.0
    # String element (UTF-8 text, or ASCII for CodecID and language).
    if kind == 's':
        # Text may be padded with zero bytes: keep what comes before the first one; undecodable bytes become U+FFFD.
        return data.split(b'\0', 1)[0].decode('utf-8', 'replace')
    # Binary and unknown elements stay as the raw bytes.
    return data


def parse(data):
    """The elements held in a master element's data. Padding and checksums are left out."""
    # found collects (identity, value) pairs; at is the read position inside data.
    found, at = [], 0
    # Walk the whole payload element by element.
    while at < len(data):
        # A header can run off the end of damaged data.
        try:
            # Identity with its marker kept.
            identity, first = _number(data, at, True)
            # Size without the marker; None means unknown.
            size, second = _number(data, at + first, False)
        # Catch the IndexError that _number raises on short data.
        except IndexError:
            # Report it as the module's ValueError.
            raise ValueError('Truncated Matroska element header.') from None
        # Where this element's payload starts.
        start = at + first + second
        # A master element's children must all be sized and lie inside it; an unknown size cannot be walked here.
        if size is None or start + size > len(data):
            # Refuse damaged or unsized data.
            raise ValueError('A Matroska element extends past its parent.')
        # Move on to the byte after this element's payload.
        at = start + size
        # Padding (Void) and CRC-32 elements carry no information to compare, so they are dropped.
        if identity in (VOID, CRC):
            # Skip to the next element.
            continue
        # The payload bytes of this element.
        payload = data[start:at]
        # If the element is a master (a container of other elements)...
        if ELEMENTS.get(identity, ('', 'b'))[1] == 'm':
            # ...parse its payload recursively into a nested list.
            found.append((identity, parse(payload)))
        else:
            # ...otherwise convert the payload to a number, float, text or bytes.
            found.append((identity, _convert(identity, payload)))
    # Return the list in file order.
    return found


# Read the next element of the segment through _header; a last cluster cut short by an incomplete file ends the reading cleanly instead of raising.
def _next(file, end, path_length):
    """The next element inside the segment. A final cluster cut short by an incomplete file ends the reading."""
    # Remember where the element began so the file can be rewound after a failed read.
    start = file.tell()
    # Try to read the next header normally.
    try:
        # Success: the header triple (identity, size, data start).
        return _header(file, end)
    # The header was damaged or ran past its parent.
    except ValueError:
        # Go back to the start of the element to look at its identity bytes.
        file.seek(start)
        # Only when the segment reaches the end of the file (end >= file length) and the bytes are a Cluster identity, treat it as a
        # recording cut short: file.read(4) is the 4-byte Cluster ID. Note the parameter called path_length holds the FILE length.
        if end >= path_length and file.read(4) == CLUSTER.to_bytes(4, 'big'):
            # Stop reading cleanly here: everything before the broken cluster has been seen.
            return None
        # Any other damage is a real error: re-raise the original ValueError.
        raise


# Find the Segment and return (start of its data, end of its data). The EBML header before it is skipped.
def _segment(file, length):
    # Start at the top of the file.
    file.seek(0)
    # Walrus operator (:=) assigns and tests in one step. cut_short=True lets the Segment claim more than the file holds.
    while header := _header(file, length, True):
        # Unpack the header triple.
        identity, size, data = header
        # The segment ends where it says, but never past the end of the file; an unknown size runs to the end of the file.
        end = length if size is None else min(data + size, length)
        # This is the Segment.
        if identity == SEGMENT:
            # Return where its data starts and ends.
            return data, end
        # Another top-level element (for example the EBML header): skip over it.
        file.seek(end)
    # No Segment found: this is not a Matroska file.
    raise ValueError('This is not a Matroska file.')


def read(path):
    """The segment's information, tracks, chapters, tags and attachments as {identity: [children]}.

    Repeated top-level elements are joined. Attached file data is replaced by its SHA-256.
    """
    # The only Segment children that read() collects.
    wanted = {INFO, TRACKS, CHAPTERS, TAGS, ATTACHMENTS}
    # One empty list per wanted identity, so every key exists even when the file lacks that element.
    result = {identity: [] for identity in wanted}
    # 'rb' opens for binary reading; the with-statement closes the file even if an error is raised.
    with open(path, 'rb') as file:
        # seek(0, 2) moves to the end and returns the position, which is the file length.
        length = file.seek(0, 2)
        # Where the Segment's data starts and ends.
        start, end = _segment(file, length)
        # Position at the first child of the Segment.
        file.seek(start)
        # Read the Segment's children one by one; _next ends the loop at the end or at a cut-off cluster.
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # A child with unknown size.
            if size is None:
                # A live recording leaves clusters unsized. Their elements are then read one by one.
                # Only a Cluster may be unsized (live recordings); anything else cannot be walked.
                if identity != CLUSTER:
                    # Report the file as damaged.
                    raise ValueError('A Matroska element has no size.')
                # Descend into the unsized cluster: the file position is already at its data, so the loop reads its children next.
                continue
            # Is this one of the elements to keep?
            if identity in wanted:
                # Attachments are big, so they are hashed in pieces instead of read whole.
                if identity == ATTACHMENTS:
                    # Add the (AttachedFile, children) entries with the file data replaced by its SHA-256.
                    result[identity].extend(_attachments(file, data + size))
                # The other four elements are small enough to parse in one go.
                else:
                    # Read the payload and parse it into (identity, value) pairs; extend joins repeated elements into one list.
                    result[identity].extend(parse(file.read(size)))
            # Move to the end of this element, whether it was read or not (this skips sized clusters entirely).
            file.seek(data + size)
    # Return the dictionary.
    return result


# Read the AttachedFile entries inside an Attachments element, with each FileData replaced by the SHA-256 of its bytes (read in 1 MiB pieces), so large pictures and fonts are compared without being held in memory. Returns [(AttachedFile identity, [children])]; raises ValueError for a damaged element.
def _attachments(file, end):
    # Entries found: one (AttachedFile identity, children) pair per attached file.
    found = []
    # Read the elements inside the Attachments element until its end.
    while header := _header(file, end):
        # Unpack the header triple.
        identity, size, data = header
        # Only AttachedFile entries matter.
        if identity == IDS['AttachedFile']:
            # Children of this one attached file.
            children = []
            # Read the children of the AttachedFile.
            while child := _header(file, data + size):
                # kind is the child's identity, length its data size, begin where its data starts.
                kind, length, begin = child
                # The file's own bytes (FileData) can be huge.
                if kind == IDS['FileData']:
                    # Hash them instead of storing them; left counts the bytes still to read.
                    digest, left = hashlib.sha256(), length
                    # Read in blocks of at most 1 MiB (1 << 20) until none are left or the file ends early.
                    while left and (block := file.read(min(left, 1 << 20))):
                        # Feed the block to the running SHA-256.
                        digest.update(block)
                        # Count the bytes consumed.
                        left -= len(block)
                    # Store the hex digest, as bytes, in place of the data.
                    children.append((kind, digest.hexdigest().encode()))
                # Skip padding and CRC children; everything else is kept.
                elif kind not in (VOID, CRC):
                    # Convert name, media type, UID and so on to text or numbers.
                    children.append((kind, _convert(kind, file.read(length))))
                # Move to the end of this child, whatever was read.
                file.seek(begin + length)
            # Save this attachment.
            found.append((identity, children))
        # Move to the end of this entry before reading the next.
        file.seek(data + size)
    # Return the list.
    return found


def attachment_data(path):
    """The bytes of every attached file, in order."""
    # Collected contents, one bytes object per attached file.
    found = []
    # Open for binary reading.
    with open(path, 'rb') as file:
        # File length.
        length = file.seek(0, 2)
        # Segment data range.
        start, end = _segment(file, length)
        # Start at the Segment's first child.
        file.seek(start)
        # Walk the Segment's children.
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # Unsized element.
            if size is None:
                # Only a Cluster may be unsized.
                if identity != CLUSTER:
                    # Anything else cannot be walked.
                    raise ValueError('A Matroska element has no size.')
                # A cluster is skipped or entered like in read().
                continue
            # Is this the Attachments element?
            if identity == ATTACHMENTS:
                # Read each child of Attachments.
                while entry := _header(file, data + size):
                    # Unpack the header triple.
                    kind, width, begin = entry
                    # AttachedFile is the entry for one file.
                    if kind == IDS['AttachedFile']:
                        # Start with empty content in case the entry has no FileData.
                        content = b''
                        # Read the entry's children.
                        while child := _header(file, begin + width):
                            # Unpack the header triple (inner identity, its size, where it starts).
                            inner, count, at = child
                            # FileData holds the file's bytes.
                            if inner == IDS['FileData']:
                                # Read them whole (no hash here: callers need the bytes, for example to compare or rewrite).
                                content = file.read(count)
                            # Move past the child.
                            file.seek(at + count)
                        # Save the content, in the order the files are stored.
                        found.append(content)
                    # Move past this entry.
                    file.seek(begin + width)
            # Move past the Attachments element.
            file.seek(data + size)
    # Return the list.
    return found


def set_date(path, nanoseconds):
    """Write the file date to the nanosecond, in place. The file must already hold a date.

    MKVToolNix writes whole seconds only. The date keeps its eight bytes, so nothing moves; a checksum of the
    segment information is worked out again.
    """
    # Set once a date was actually written, so a missing date is reported instead of silently ignored.
    found = False
    # 'r+b' opens for reading and writing without truncating, because the date is patched in place.
    with open(path, 'r+b') as file:
        # File length.
        length = file.seek(0, 2)
        # Segment data range.
        start, end = _segment(file, length)
        # Start at the Segment's first child.
        file.seek(start)
        # Walk the Segment's children.
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # Unsized element.
            if size is None:
                # Only a Cluster may be unsized.
                if identity != CLUSTER:
                    # Anything else cannot be walked.
                    raise ValueError('A Matroska element has no size.')
                # Descend into clusters (they hold no Info, so nothing happens there).
                continue
            # The Info element holds the file date (DateUTC) and the checksum that covers it.
            if identity == INFO:
                # Read the Info payload as a bytearray, which can be changed in place.
                content = bytearray(file.read(size))
                # Go back to the start of Info so its children can be walked.
                file.seek(data)
                # Offsets inside the payload of the date and of the checksum; None until they are found.
                date = checksum = None
                # Walk the children of Info.
                while child := _header(file, data + size):
                    # Unpack the header triple.
                    kind, width, begin = child
                    # DateUTC must have exactly 8 data bytes, so the new value fits without moving anything.
                    if kind == IDS['DateUTC'] and width == 8:
                        # Remember its offset inside the Info payload.
                        date = begin - data
                    # A 4-byte CRC-32 element.
                    elif kind == CRC and width == 4:
                        # Remember where its 4 checksum bytes are.
                        checksum = begin - data
                    # Move to the next child.
                    file.seek(begin + width)
                # Write only if the file holds a date.
                if date is not None:
                    # DateUTC is a signed 64-bit count of nanoseconds (from 2001-01-01 UTC, see the Matroska element list); big-endian.
                    content[date:date + 8] = nanoseconds.to_bytes(8, 'big', signed=True)
                    # Only if Info has a checksum.
                    if checksum is not None:
                        # The checksum comes first and covers everything after it.
                        # The CRC-32 is stored little-endian and covers every byte after the CRC element, so it is computed again over those bytes.
                        content[checksum:checksum + 4] = zlib.crc32(content[checksum + 4:]).to_bytes(4, 'little')
                    # Go back to the start of Info in the file.
                    file.seek(data)
                    # Overwrite the payload with the changed bytes. The size is unchanged, so nothing else in the file moves.
                    file.write(content)
                    # Remember that the write happened.
                    found = True
            # Move to the end of this element.
            file.seek(data + size)
    # The date was not found anywhere.
    if not found:
        # Callers expect this error to be turned into a plain message; the file is unchanged in that case.
        raise RuntimeError('The file date could not be written back.')


# Stored compression that can be undone exactly: zlib, bzlib and removed headers.
# Method numbers for ContentCompAlgo that can be undone exactly: 0 zlib, 1 bzlib, 3 header removal (2, lzo1x, is not supported).
ZLIB, BZLIB, HEADER_REMOVAL = 0, 1, 3
# What stored compression applies to: every frame, and the codec setup data.
# ContentEncodingScope bits: 1 applies to the frames, 2 to the codec setup data (CodecPrivate); 4, 'next encoding', is not supported.
FRAMES, SETUP = 1, 2


def compression(track):
    """The steps that undo a track's stored compression, as (applies to, method, settings), in order.

    None when the track stores none, or when anything in its content encodings is not such compression
    (encryption, another method, or an element this reader does not know).
    """
    # Helper: true when every child element of element has a name in names, so unknown or extra children are noticed.
    def only(element, *names):
        # all() over the children; name_of turns an identity into its name.
        return all(name_of(identity) in names for identity, _ in element)

    # The track's ContentEncodings element (a list of children) or None.
    holder = get(track, 'ContentEncodings')
    # No encodings, or something other than ContentEncoding inside: nothing to undo (None) or unsupported.
    if not holder or not only(holder, 'ContentEncoding'):
        # None means 'no stored compression that can be undone'.
        return None
    # One (order, scope, method, settings) tuple per encoding.
    steps = []
    # Each ContentEncoding in the file.
    for encoding in children(holder, 'ContentEncoding'):
        # Its ContentCompression child, or None for encryption.
        packing = get(encoding, 'ContentCompression')
        # Refuse unless it has compression; ContentEncodingType must be 0 (compression), not 1 (encryption).
        if (packing is None or get(encoding, 'ContentEncodingType', 0)
                # Also refuse any child this reader does not know, because it could change the meaning.
                or not only(encoding, 'ContentEncodingOrder', 'ContentEncodingScope', 'ContentEncodingType',
                            'ContentCompression')
                # The compression element may hold only the method and its settings.
                or not only(packing, 'ContentCompAlgo', 'ContentCompSettings')):
            # Anything else is not safely reversible.
            return None
        # Method defaults to zlib (0) and scope to frames (1), the values Matroska gives when the element is missing.
        method, scope = get(packing, 'ContentCompAlgo', ZLIB), get(encoding, 'ContentEncodingScope', FRAMES)
        # Refuse other methods and scopes outside 1 to 3.
        if method not in (ZLIB, BZLIB, HEADER_REMOVAL) or not 0 < scope <= (FRAMES | SETUP):
            # A method this reader cannot undo exactly (for example lzo1x): report 'no undoable compression'.
            return None
        # Save the order, scope, method and settings (the removed header bytes for method 3).
        steps.append((get(encoding, 'ContentEncodingOrder', 0), scope, method,
                      get(packing, 'ContentCompSettings', b'')))
    # The encoding applied last is undone first, so sort by order, highest first.
    # The encoding applied last is undone first.
    # Drop the order from each tuple: callers need (scope, method, settings).
    return [step[1:] for step in sorted(steps, reverse=True)]


def uncompressed(data, steps, applies_to):
    # Undo each step in turn, only those that apply to this kind of data (applies_to is FRAMES or SETUP).
    """The data with its stored compression undone. Raises ValueError for data that does not unpack whole."""
    # Each step is (scope, method, settings).
    for scope, method, settings in steps:
        # Skip steps for the other kind of data (bitwise AND with the scope bits).
        if not scope & applies_to:
            # Next step.
            continue
        # Header removal: the encoder cut a common prefix off every frame and stored it once in settings.
        if method == HEADER_REMOVAL:
            # Undo it by putting the prefix back in front.
            data = settings + data
            # Next step.
            continue
        # Choose the decompressor: zlib.decompressobj() or bz2.BZ2Decompressor(); both accept one chunk and report whether the stream ended.
        unpacker = zlib.decompressobj() if method == ZLIB else bz2.BZ2Decompressor()
        # Decompressors raise on bad input.
        try:
            # One-shot decompress of the whole chunk.
            data = unpacker.decompress(data)
        # zlib raises zlib.error, bz2 raises OSError for invalid data.
        except (zlib.error, OSError):
            # Report damaged data in the module's error; 'from None' hides the library traceback.
            raise ValueError('Compressed Matroska data is damaged.') from None
        # A valid stream must end (eof) with nothing left over; otherwise the data was cut short or has extra bytes.
        if not unpacker.eof or unpacker.unused_data:
            # Treat it as damaged, so a wrong comparison is never made from partly unpacked data.
            raise ValueError('Compressed Matroska data is damaged.')
    # Return the restored bytes.
    return data


# Split one Block or SimpleBlock payload: track number (variable-width integer), 2-byte time offset, 1 flag byte, optional lace header, then the frames. Raises ValueError for a damaged block.
def _frames(block):
    """The track number of a block and the frames laced into it."""
    # A short block raises IndexError, converted below.
    try:
        # Read the track number as a variable-width number; width is its length in bytes.
        number, width = _number(block, 0, False)
        # The flag byte follows the 2-byte time offset; at then points just after it.
        flags, at = block[width + 2], width + 3
        # Bits 0x06 of the flags give the lacing type: 0 none, 2 Xiph, 4 fixed-size, 6 EBML.
        lacing = flags & 0x06
        # No lacing: the rest of the block is one frame.
        if not lacing:
            # Return the track and its one frame.
            return number, [block[at:]]
        # Laced: the first byte after the flags is the frame count minus one.
        count, at = block[at] + 1, at + 1
        # Sizes of all frames except the last (the last one takes what remains).
        sizes = []
        # Xiph lacing: each size is a run of 255s plus a final smaller byte.
        if lacing == 0x02:  # Xiph
            # One size per frame except the last.
            for _ in range(count - 1):
                # Start this size at 0.
                size = 0
                # Each 255 byte adds 255 and means 'more bytes follow'.
                while block[at] == 255:
                    # Add it and step forward.
                    size, at = size + 255, at + 1
                # The first byte below 255 ends the size.
                size, at = size + block[at], at + 1
                # Save the size.
                sizes.append(size)
        # EBML lacing: the first size is a variable-width number, each following size is a signed difference from the one before.
        elif lacing == 0x06:  # EBML: the first size, then each difference from the one before
            # One size per frame except the last.
            for position in range(count - 1):
                # Width of this number from its first byte, as in _number.
                length = 9 - block[at].bit_length()
                # Read it and drop the length marker bit.
                value = int.from_bytes(block[at:at + length], 'big') ^ (1 << (7 * length))
                # Step past it.
                at += length
                # The first value is the size; later ones are signed: subtract the bias 2^(7n-1) - 1 and add to the previous size.
                sizes.append(value if not position else sizes[-1] + value - ((1 << (7 * length - 1)) - 1))
        # Remaining case, 0x04: fixed-size lacing, all frames the same size.
        else:  # Fixed size
            # The remaining bytes must divide evenly into the frame count.
            if (len(block) - at) % count:
                # Otherwise the lacing is invalid.
                raise ValueError('Invalid Matroska lacing.')
            # All frames but the last have that size.
            sizes = [(len(block) - at) // count] * (count - 1)
        # Cut the frames out of the block.
        found = []
        # Each size in turn.
        for size in sizes:
            # A negative size, or one running past the block, is invalid.
            if size < 0 or at + size > len(block):
                # Refuse it.
                raise ValueError('Invalid Matroska lacing.')
            # Take the frame's bytes.
            found.append(block[at:at + size])
            # Move past it.
            at += size
        # The last frame is whatever is left. Return the track number and all frames.
        return number, [*found, block[at:]]
    # The block ended in the middle of a number.
    except IndexError:
        # Report it as the module's ValueError.
        raise ValueError('Truncated Matroska block.') from None


def frame_digests(path, wanted):
    """For each wanted track number, the count and a SHA-256 of its frames in order, uncompressed.

    wanted is {track number: the steps that undo its stored compression}.
    """
    # For each wanted track: [frame count, running SHA-256].
    found = {number: [0, hashlib.sha256()] for number in wanted}

    # Nested function, called for each Block or SimpleBlock; begin is where its data starts, width its size.
    def take(begin, width):
        # Go to the block's data.
        file.seek(begin)
        # Read just enough bytes (at most 8) to see the track number.
        head = file.read(min(8, width))
        # Ignore blocks of tracks not asked for; _number(...)[0] is the track number.
        if _number(head, 0, False)[0] not in wanted:
            # Nothing to do for this block.
            return
        # Go back to the start of the block.
        file.seek(begin)
        # Read the whole block and split it into its frames (laced blocks hold several).
        number, frames = _frames(file.read(width))
        # Handle each frame.
        for frame in frames:
            # Undo the stored compression for frames of this track.
            data = uncompressed(frame, wanted[number], FRAMES)
            # Count the frame.
            found[number][0] += 1
            # Hash the frame length (8 bytes, big-endian) then the frame, so frame boundaries affect the digest.
            found[number][1].update(len(data).to_bytes(8, 'big') + data)

    # Open for binary reading.
    with open(path, 'rb') as file:
        # File length.
        length = file.seek(0, 2)
        # Segment data range.
        start, end = _segment(file, length)
        # Start at the Segment's first child.
        file.seek(start)
        # Walk the Segment's children (and, by descending, the clusters).
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # Descend into a cluster; its children (blocks) are read next. This also copes with unsized clusters.
            if identity == CLUSTER:
                # Keep going.
                continue
            # Any other unsized element cannot be walked.
            if size is None:
                # Report the file as damaged.
                raise ValueError('A Matroska element has no size.')
            # A SimpleBlock is a frame group without extra data.
            if identity == IDS['SimpleBlock']:
                # Hash its frames.
                take(data, size)
            # A BlockGroup wraps a Block with extra data (durations, references, additions).
            elif identity == IDS['BlockGroup']:
                # Walk the group's children.
                while child := _header(file, data + size):
                    # Unpack the header triple.
                    kind, width, begin = child
                    # Only the Block child holds frames.
                    if kind == IDS['Block']:
                        # Hash its frames.
                        take(begin, width)
                    # Move to the next child.
                    file.seek(begin + width)
            # Move to the end of this element.
            file.seek(data + size)
    # Return {track: (frame count, hex digest)}.
    return {number: (count, digest.hexdigest()) for number, (count, digest) in found.items()}


# First child value of this element name, or default when there is none (element is a list of (identity, value) pairs).
def get(element, name, default=None):
    """The first child of this name in a list of (identity, value) pairs."""
    # Look up the identity of the name asked for.
    wanted = IDS[name]
    # next() with a generator returns the first match, or the default when there is none.
    return next((value for identity, value in element if identity == wanted), default)


# Every child value of this name in a list of (identity, value) pairs (a name may repeat, for example TrackEntry), in file order; an empty list when there is none.
def children(element, name):
    # Look up the identity of the name.
    wanted = IDS[name]
    # A list of every child value of that name (repeated elements are allowed).
    return [value for identity, value in element if identity == wanted]


# The TrackEntry children (one per track) of a document returned by read(). Raises KeyError if the document has no Tracks key.
def tracks(document):
    # The TrackEntry children of the Tracks element: one per track.
    return children(document[TRACKS], 'TrackEntry')


def blocks(path):
    """For every track number, what its blocks hold beyond the compressed pictures and sound.

    Returns {track: Counter} counting each BlockAdditional (by identifier and content), each discard padding,
    each codec state, and the blocks that state a duration or reference other blocks.
    """
    # {track number: Counter of extras}, filled in below.
    found = {}
    # group and additions are the identities for BlockGroup and BlockAdditions.
    group, additions = IDS['BlockGroup'], IDS['BlockAdditions']
    # Open for binary reading.
    with open(path, 'rb') as file:
        # File length.
        length = file.seek(0, 2)
        # Segment data range.
        start, end = _segment(file, length)
        # Start at the Segment's first child.
        file.seek(start)
        # Walk the Segment's children.
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # A cluster holds the groups.
            if identity == CLUSTER:
                # Descend. An unsized cluster simply continues until the next one.
                # Continue: the file position is at the start of the cluster's data, so its children are read next.
                continue
            # Any other unsized element cannot be walked.
            if size is None:
                # Report the file as damaged.
                raise ValueError('A Matroska element has no size.')
            # A BlockGroup is where extras live; a SimpleBlock has none.
            if identity == group:
                # Gather the track number.
                parts = {}
                # Gather the extras.
                held = []
                # Walk the group's children.
                while child := _header(file, data + size):
                    # Unpack the header triple.
                    kind, width, begin = child
                    # The Block holds the track number.
                    if kind == IDS['Block']:
                        # Read enough bytes for the track number.
                        head = file.read(min(8, width))
                        # Save the track number.
                        parts['track'] = _number(head, 0, False)[0]
                    # BlockAdditions: extra data attached to the block (HDR10+, Dolby Vision RPU and similar).
                    elif kind == additions:
                        # parse() reads the element's children; each child is a BlockMore.
                        for _, more in parse(file.read(width)):
                            # Record the addition's identifier (default 1, as in the Matroska specification) and a hash of its content.
                            held.append(('addition', get(more, 'BlockAddID', 1),
                                         hashlib.sha256(get(more, 'BlockAdditional', b'')).hexdigest()))
                    # Discard padding: audio samples to drop at the end (used by Opus).
                    elif kind == IDS['DiscardPadding']:
                        # Record its value.
                        held.append(('discard padding', _convert(kind, file.read(width))))
                    # Codec state: data a decoder needs to restart at this block.
                    elif kind == IDS['CodecState']:
                        # Record a hash of it.
                        held.append(('codec state', hashlib.sha256(file.read(width)).hexdigest()))
                    # ReferencePriority.
                    elif kind == IDS['ReferencePriority']:
                        # NOTE: the docstring says blocks that state a duration or reference other blocks are counted, but only ReferencePriority is counted here; BlockDuration and ReferenceBlock are not read.
                        held.append(('reference priority', _convert(kind, file.read(width))))
                    # Move to the next child.
                    file.seek(begin + width)
                # Only record a track if the group held any extras.
                if held:
                    # Add the extras to this track's Counter (Counter.update adds counts for each item).
                    found.setdefault(parts.get('track'), Counter()).update(held)
            # Move to the end of this element.
            file.seek(data + size)
    # Return {track number: Counter}.
    return found


def codec_private_place(path, number):
    """(CodecID, where the track's CodecPrivate data begins in the file, its length, whether the track has any
    ContentEncoding) for the track with this TrackNumber, or ValueError when it is not there. Nothing is changed."""
    # The four children of a TrackEntry that matter, by name.
    wanted = {'TrackNumber': IDS['TrackNumber'], 'CodecID': IDS['CodecID'], 'CodecPrivate': IDS['CodecPrivate'],
              'ContentEncodings': IDS['ContentEncodings']}
    # Open for binary reading.
    with open(path, 'rb') as file:
        # File length.
        length = file.seek(0, 2)
        # Segment data range.
        start, end = _segment(file, length)
        # Start at the Segment's first child.
        file.seek(start)
        # Walk the Segment's children.
        while header := _next(file, end, length):
            # Unpack the header triple.
            identity, size, data = header
            # Any unsized element here, including a cluster that comes before Tracks, raises: Tracks normally precedes the clusters.
            if size is None:
                # Report the file as damaged.
                raise ValueError('A Matroska element has no size.')
            # Skip everything except Tracks.
            if identity != TRACKS:
                # Move to the end of that element.
                file.seek(data + size)
                # Next element.
                continue
            # Walk the TrackEntry elements inside Tracks.
            while entry := _header(file, data + size):
                # Unpack the header triple.
                kind, entry_size, entry_data = entry
                # An unsized track entry cannot be walked.
                if entry_size is None:
                    # Report the file as damaged.
                    raise ValueError('A Matroska element has no size.')
                # Only TrackEntry matters.
                if kind != IDS['TrackEntry']:
                    # Skip other children.
                    file.seek(entry_data + entry_size)
                    # Next one.
                    continue
                # Positions (data start, size) of the wanted children, keyed by identity (the loop variable is called name but holds an identity).
                found = {}
                # Walk the children of this track entry.
                while child := _header(file, entry_data + entry_size):
                    # Unpack the header triple.
                    name, child_size, child_data = child
                    # An unsized child cannot be walked.
                    if child_size is None:
                        # Report the file as damaged.
                        raise ValueError('A Matroska element has no size.')
                    # Is it one of the four wanted children?
                    if name in wanted.values():
                        # Remember where its data is and how long it is.
                        found[name] = (child_data, child_size)
                    # Move to the next child.
                    file.seek(child_data + child_size)
                # Does this entry have a TrackNumber?
                if IDS['TrackNumber'] in found:
                    # Position and length of the number.
                    at, count = found[IDS['TrackNumber']]
                    # Go there.
                    file.seek(at)
                    # Compare with the track asked for (big-endian unsigned).
                    if int.from_bytes(file.read(count), 'big') == number:
                        # Default codec name when the entry has no CodecID.
                        codec = ''
                        # Read the CodecID if there is one.
                        if IDS['CodecID'] in found:
                            # Go to the CodecID text.
                            file.seek(found[IDS['CodecID']][0])
                            # Read it, cut at the first zero byte, decode as ASCII with replacement characters.
                            codec = file.read(found[IDS['CodecID']][1]).split(b'\0', 1)[0].decode('ascii', 'replace')
                        # CodecPrivate position and length, or (0, 0) when the track has none.
                        place = found.get(IDS['CodecPrivate'], (0, 0))
                        # Return the codec, the offset and length of the CodecPrivate data in the file, and whether ContentEncodings exists (data may be compressed).
                        return codec, place[0], place[1], IDS['ContentEncodings'] in found
                # Not this track: move to the end of the entry.
                file.seek(entry_data + entry_size)
            # Only the first Tracks element is read.
            break
    # The track was not found.
    raise ValueError(f'Track {number} is not in the file.')
