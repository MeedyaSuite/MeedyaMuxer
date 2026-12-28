# Read the programme guide a broadcast carries beside the pictures, and turn it into tags (P34, D-046).
# Copyright © 2026 MWBM Partners. All rights reserved.

# File purpose: read the "programme guide" that digital television (DVB) broadcasts carry in the same MPEG transport
# stream as the pictures, and turn it into tags (title, description, genre, date, channel, provider) for a recording.
# How it fits: used by src/engine/recording_details.py when a .ts/.m2ts recording is opened; the tests are
# tests/test_broadcast_guide.py, test_guide_text_181.py and test_fuzz_parsers.py. It is pure Python on bytes, with no
# process started, and it only reads the first READ_LIMIT bytes of the file.
# Format: the tables are defined by ETSI EN 300 468 (DVB Service Information). The standard is not on the verified link
# list (docs/code-reference-links.md), so it is named without a link. Transport stream packets are 188 bytes (or 192
# with a 4-byte timestamp in front); each starts with the sync byte 0x47.
"""A digital broadcast carries tables of service information next to the pictures: the service description table
(SDT, channel and provider), the event information table (EIT, what is on: its name, description, kind and start) and
the time tables (TDT and TOT, the clock). FFmpeg and MKVToolNix keep none of it but the channel name. The formats are
small and fixed (ETSI EN 300 468), so this reads them directly from the first part of the file. A detail the file
already states is never overwritten."""
# datetime, timedelta and timezone build exact UTC times from the broadcast clock.
# https://docs.python.org/3/library/datetime.html
from datetime import datetime, timedelta, timezone
# re is used to strip control codes from text. https://docs.python.org/3/library/re.html
import re
# unicodedata gives each character's category (to drop control characters) and joins letters with accents (NFC).
# https://docs.python.org/3/library/unicodedata.html
import unicodedata

# ts_segments knows the transport-stream packet layout (sync byte, packet size and offset). It is imported as a module, so its names are used as ts_segments.X.
import ts_segments

# The three fixed packet IDs (PIDs) the guide travels on: 0x11 service description (SDT), 0x12 event information (EIT), 0x14 time tables (TDT/TOT).
# Tuple assignment sets all three names at once.
SDT_PID, EIT_PID, TIME_PID = 0x11, 0x12, 0x14
# Only the beginning of a file is read: the tables repeat every few seconds.
# 48 MiB (48 * 1024 * 1024 bytes). The tables repeat every few seconds, so the start of the file is enough and a huge file is not read whole.
READ_LIMIT = 48 * 1024 * 1024
# The kinds of programme the guide names, by the first part of its classification (EN 300 468 table 28).
# Genre names, keyed by the top four bits of the first content byte (the "content nibble 1"). Values are shown to the user as the genre tag.
GENRES = {1: 'Movie / Drama', 2: 'News / Current affairs', 3: 'Show / Game show', 4: 'Sports',
          5: "Children's / Youth", 6: 'Music / Ballet / Dance', 7: 'Arts / Culture', 8: 'Social / Political / Economics',
          9: 'Education / Science / Factual', 10: 'Leisure / Hobbies'}
# The code tables a text may name in its first byte (EN 300 468 annex A): ISO 8859 parts 5 to 11 and 13 to 15.
# Python codec names for the one-byte code tables a text may select with its first byte (0x01 means ISO 8859-5, and so on). Part 12 does not exist, so 8 is missing.
TABLES = {1: 'iso8859-5', 2: 'iso8859-6', 3: 'iso8859-7', 4: 'iso8859-8', 5: 'iso8859-9', 6: 'iso8859-10',
          7: 'iso8859-11', 9: 'iso8859-13', 10: 'iso8859-14', 11: 'iso8859-15'}


# The longest text kept from the guide. Longer text is cut, so a damaged table cannot fill a tag.
MAX_TEXT = 4000
# The multi-byte tables a text may name (EN 300 468 annex A): ISO 10646 (UCS-2), KS X 1001, GB 2312 and Big 5.
# Keys are the first byte that selects a two-byte table; values are Python codec names (UTF-16 big-endian, Korean, simplified Chinese, Big5).
WIDE_TABLES = {0x11: 'utf-16-be', 0x12: 'euc-kr', 0x13: 'gb2312', 0x14: 'big5'}


# ISO 6937, the default table, puts an accent BEFORE its letter as a non-spacing code (EN 300 468 annex A, figure A.1).
# Maps each ISO 6937 accent byte to the Unicode combining character that the accent becomes (grave, acute, circumflex, tilde, macron, breve, dot, diaeresis, ring, cedilla, double acute, ogonek, caron).
ACCENTS_6937 = {0xC1: '\u0300', 0xC2: '\u0301', 0xC3: '\u0302', 0xC4: '\u0303', 0xC5: '\u0304', 0xC6: '\u0306',
                0xC7: '\u0307', 0xC8: '\u0308', 0xCA: '\u030a', 0xCB: '\u0327', 0xCD: '\u030b', 0xCE: '\u0328',
                0xCF: '\u030c'}


def decode_6937(data):
    """ISO 6937 text: each accent code joins the letter after it ("Pok" + acute + "e" is "Pokemon" with its accent);
    every other byte is read as Latin-1, which is the same for the common letters and signs."""
    # out collects the decoded characters; at is the read position in the byte string.
    out, at = [], 0
    # Walk the byte string once.
    while at < len(data):
        # The current byte.
        byte = data[at]
        # An accent byte followed by another byte: it modifies that next byte.
        if byte in ACCENTS_6937 and at + 1 < len(data):
            # The letter is the next byte read as Latin-1 (chr of its value).
            letter = chr(data[at + 1])
            # Join letter and combining accent, then NFC-normalise so that e plus acute becomes the single character e-acute. A non-letter keeps no accent.
            out.append(unicodedata.normalize('NFC', letter + ACCENTS_6937[byte]) if letter.isalpha() else letter)
            # Both bytes are consumed.
            at += 2
        # An accent as the very last byte has nothing to modify.
        elif byte in ACCENTS_6937:
            # Drop it.
            at += 1
        else:
            # Any other byte is taken as Latin-1 (identical to ISO 6937 for the common letters and signs).
            out.append(chr(byte))
            # One byte consumed.
            at += 1
    # Join the characters into one string.
    return ''.join(out)


# Format characters that spell words: the zero-width joiner and non-joiner (Persian, Indic scripts, emoji) and the
# left-to-right and right-to-left marks. Every other format character is removed (#195).
# U+200C zero-width non-joiner, U+200D zero-width joiner, U+200E left-to-right mark, U+200F right-to-left mark.
KEPT_FORMAT_CHARACTERS = '\u200c\u200d\u200e\u200f'


def clean_text(text, limit=MAX_TEXT):
    """Only readable text: the guide's new-line code becomes a new line, its other control codes go, and so does every
    control character (a zero byte in an FFmpeg argument stops the copy). The result is cut at limit."""
    # Control codes 0x80-0x9F (and their two-byte-table copies U+E080-U+E09F): code 0x8A is the guide's line break, so it becomes a newline and the rest are removed.
    # In the two-byte table the codes sit at U+E080 to U+E09F.
    # re.sub with a function: the lambda decides the replacement for each match (a newline or nothing).
    text = re.sub(r'[\x80-\x9f\ue080-\ue09f]', lambda found: '\n' if found.group() in '\x8a\ue08a' else '', text)
    # Keep a character if it is a newline, one of the format characters that spell words, or not in the control, format, surrogate, private-use or unassigned categories.
    text = ''.join(char for char in text
                   # Newlines and the kept format characters always pass.
                   if char == '\n' or char in KEPT_FORMAT_CHARACTERS
                   # unicodedata.category returns a two-letter class; Cc control, Cf format, Cs surrogate, Co private use, Cn unassigned.
                   or (unicodedata.category(char) not in ('Cc', 'Cf', 'Cs', 'Co', 'Cn')))
    # Cut to the limit so a damaged table cannot fill a tag.
    return text[:limit]


def decode_text(data, strip=True):
    """A text of the guide, as readable text, or '' when it cannot be read. Without a code table byte it is ISO 6937,
    whose accents are joined to their letters; the few other places it differs from Latin-1 are not handled. A table
    this cannot read (such as the compressed Freesat form, 0x1F) or does not know gives nothing, never a guess."""
    # Nothing to decode.
    if not data:
        # An empty string means no text.
        return ''
    # The first byte says which character table the text uses (EN 300 468 annex A).
    first = data[0]
    # Decoding can fail on unknown codecs or lengths; those become no text instead of an error.
    try:
        # 0x15 means UTF-8.
        if first == 0x15:
            # 'replace' puts a replacement character in place of bad bytes rather than raising.
            text = data[1:].decode('utf-8', 'replace')
        # 0x10 means ISO 8859 with the part number in the next two bytes (only the last byte is used here).
        elif first == 0x10 and len(data) >= 3:
            # Parts 1 to 15 except 12 are decoded with that part (a conditional expression picks the codec name); any other part number falls back to Latin-1.
            text = data[3:].decode(f'iso8859-{data[2]}', 'replace') if 1 <= data[2] <= 15 and data[2] != 12 else \
                data[3:].decode('latin-1')
        # A single byte 0x01-0x0B selects a one-byte table from TABLES.
        elif first in TABLES:
            # Decode the rest with that table's codec.
            text = data[1:].decode(TABLES[first], 'replace')
        # A byte 0x11-0x14 selects a two-byte table.
        elif first in WIDE_TABLES:
            # Decode the rest with that table's codec.
            text = data[1:].decode(WIDE_TABLES[first], 'replace')
        # Other control values (including 0x1F, the compressed Freesat form) are not understood: give nothing, never a guess.
        elif first < 0x20:
            # No text.
            return ''
        # Anything else: no table byte, so the default ISO 6937.
        else:
            # decode_6937 reads the whole byte string, since there is no table byte to skip.
            text = decode_6937(data)
    # An unknown codec name or bad value is not a failure of the whole read.
    except (LookupError, ValueError):
        # Treat as no text.
        return ''
    # Remove control characters, convert line breaks and cut to the length limit.
    text = clean_text(text)
    # strip trims surrounding blanks, except for the pieces of a long description (strip=False) which are joined later.
    return text.strip() if strip else text


def utc_time(five):
    """A time of the tables: a modified Julian date and a time of day in BCD. None for the unset value."""
    # Five 0xFF bytes mean "no time given" in the tables.
    if five == b'\xff' * 5:
        # None for unset.
        return None
    # The first two bytes are the date as a Modified Julian Date (a day count); shifting and OR-ing makes the big-endian 16-bit number.
    mjd = five[0] << 8 | five[1]
    # Conversion from MJD to year, month and day follows the formula in EN 300 468 annex C (integer parts by int()).
    year = int((mjd - 15078.2) / 365.25)
    # Month number (14 and 15 mean January and February of the next year, handled below).
    month = int((mjd - 14956.1 - int(year * 365.25)) / 30.6001)
    # Day of the month.
    day = mjd - 14956 - int(year * 365.25) - int(month * 30.6001)
    # Carry of 1 when the month is 14 or 15.
    carry = 1 if month in (14, 15) else 0
    # Building the datetime can fail for impossible dates in a damaged table.
    try:
        # The next three bytes are hours, minutes, seconds in BCD (binary-coded decimal): high nibble is tens, low nibble is units.
        hours, minutes, seconds = (((byte >> 4) * 10) + (byte & 15) for byte in five[2:5])
        # Result is timezone-aware UTC. The year offset 1900 and month adjustment come from the annex C formula.
        return datetime(year + carry + 1900, month - 1 - carry * 12, day, hours, minutes, seconds, tzinfo=timezone.utc)
    # A bad date or hour makes datetime raise ValueError.
    except ValueError:
        # Treat as unset.
        return None


# A duration of three BCD bytes (hours, minutes, seconds), returned as a timedelta. Input is a 3-byte slice.
# Unlike utc_time it does not check that the digits are valid, so a damaged table can give an odd but valid duration.
def bcd_duration(three):
    # Decode each of the three BCD bytes to its decimal value (generator expression unpacked into three names).
    hours, minutes, seconds = (((byte >> 4) * 10) + (byte & 15) for byte in three)
    # Combine into a timedelta.
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def sections(data, size, offset):
    """The complete sections on the tables' PIDs, as (pid, bytes), in file order."""
    # pending holds the unfinished section bytes for each PID; found collects finished sections.
    pending, found = {}, []
    # Walk the file one transport packet at a time. The last 187 bytes are left out so a packet is never cut short.
    for at in range(offset, len(data) - 187, size):
        # Not at a sync byte (a damaged or misaligned packet): skip it.
        if data[at] != ts_segments.SYNC:
            # Next packet.
            continue
        # The 13-bit PID is the low 5 bits of byte 1 followed by byte 2.
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        # Ignore other PIDs, and packets whose adaptation-field-control bit 0x10 says there is no payload.
        if pid not in (SDT_PID, EIT_PID, TIME_PID) or not data[at + 3] & 0x10:
            # Next packet.
            continue
        # control: the two adaptation-field-control bits; start: the payload-unit-start flag (0x40 in byte 1), which marks the first packet of a new section.
        control, start = data[at + 3] >> 4 & 3, bool(data[at + 1] & 0x40)
        # The payload normally begins right after the 4-byte header.
        payload_at = at + 4
        # If bit 2 of control is set, an adaptation field comes first; its first byte is its length.
        if control & 2:
            # Skip the length byte and the adaptation field.
            payload_at += 1 + data[at + 4]
        # The payload runs to the end of this 188-byte packet.
        payload = data[payload_at:at + 188]
        # A packet that starts a new section begins with a pointer byte.
        if start:
            # Number of bytes of the old section that still follow before the new one begins.
            pointer = payload[0] if payload else 0
            # If an old section was waiting and the pointer says it continues:
            if pid in pending and pointer:
                # Append the rest of the old section.
                pending[pid] += bytes(payload[1:1 + pointer])
                # Emit any section that is now complete.
                _take(pending, pid, found)
            # The new section starts after the pointer byte and the old section's tail.
            pending[pid] = bytes(payload[1 + pointer:])
        # A continuation packet: only useful if a section is already started.
        elif pid in pending:
            # Append its payload.
            pending[pid] += bytes(payload)
        # Move any complete sections into found.
        _take(pending, pid, found)
    # Return (pid, section bytes) in file order.
    return found


def _take(pending, pid, found):
    """Move every complete section from the buffer of a PID to the list. 0xFF starts the empty rest of a packet."""
    # The bytes collected so far for this PID.
    buffer = pending.get(pid, b'')
    # A section needs its 3-byte header; a first byte of 0xFF means only stuffing is left.
    while len(buffer) >= 3 and buffer[0] != 0xFF:
        # Section length: 12 bits in the low nibble of byte 1 and byte 2, plus the 3 header bytes.
        length = 3 + ((buffer[1] & 15) << 8 | buffer[2])
        # Not all of it has arrived yet.
        if len(buffer) < length:
            # Wait for the next packet.
            break
        # A complete section: store it with its PID.
        found.append((pid, buffer[:length]))
        # Drop it from the buffer and look for another one.
        buffer = buffer[length:]
    # Stuffing (0xFF) means no more sections in this packet, so clear the buffer; otherwise keep the partial section.
    pending[pid] = b'' if buffer[:1] == b'\xff' else buffer


# Generator over a list of descriptors. A descriptor is one tag byte, one length byte and then that many bytes. Yields (tag, body bytes); stops cleanly if the data ends early.
def descriptors(data):
    # place is the read position.
    place = 0
    # Stop when fewer than two bytes remain.
    while place + 2 <= len(data):
        # Tag and length.
        tag, length = data[place], data[place + 1]
        # Hand the tag and body to the caller.
        yield tag, data[place + 2:place + 2 + length]
        # Move past this descriptor.
        place += 2 + length


def read_services(found):
    """{service id: (provider, name)} from the service description sections."""
    # Result dictionary.
    services = {}
    # Look at every section found.
    for pid, section in found:
        # Only SDT sections for the current (0x42) or another (0x46) transport stream, and long enough to hold a service entry.
        if pid != SDT_PID or section[0] not in (0x42, 0x46) or len(section) < 15:
            # Next section.
            continue
        # Service entries start at byte 11 (after the 11-byte SDT header).
        place = 11
        # Each entry needs 5 bytes and the section ends with a 4-byte CRC, which is excluded.
        while place + 5 <= len(section) - 4:
            # The 16-bit service id (the programme number).
            service = section[place] << 8 | section[place + 1]
            # 12-bit length of this service's descriptor loop.
            length = (section[place + 3] & 15) << 8 | section[place + 4]
            # Go through the descriptors of this service.
            for tag, body in descriptors(section[place + 5:place + 5 + length]):
                # Tag 0x48 is the service descriptor, holding provider and service name.
                if tag == 0x48 and len(body) >= 3:
                    # Provider name length byte (byte 0 is the service type).
                    provider_length = body[1]
                    # Decode the provider text.
                    provider = decode_text(body[2:2 + provider_length])
                    # The service name length byte follows the provider text.
                    name_length = body[2 + provider_length] if len(body) > 2 + provider_length else 0
                    # Decode the service name.
                    name = decode_text(body[3 + provider_length:3 + provider_length + name_length])
                    # Record (provider, name) for this service.
                    services[service] = (provider, name)
            # Move to the next service entry.
            place += 5 + length
    # Return the dictionary.
    return services


def read_events(found):
    """[{service, table, number, id, start, duration, running, name, text, long, genre}] from the event sections."""
    # List of event dictionaries.
    events = []
    # Look at every section found.
    for pid, section in found:
        # Only EIT sections (0x4E/0x4F present and following; 0x50-0x6F schedule) that are long enough.
        if pid != EIT_PID or not (section[0] in (0x4E, 0x4F) or 0x50 <= section[0] <= 0x6F) or len(section) < 18:
            # Next section.
            continue
        # Service id (bytes 3-4) and the section number (byte 6).
        service, number = section[3] << 8 | section[4], section[6]
        # Event entries start at byte 14 (after the EIT header).
        place = 14
        # Each event has a 12-byte header; the 4-byte CRC at the end is excluded.
        while place + 12 <= len(section) - 4:
            # 12-bit length of the event's descriptor loop (bytes 10-11, top nibble is flags).
            length = (section[place + 10] & 15) << 8 | section[place + 11]
            # Start a record for this event with defaults for what the descriptors will fill in.
            event = {'service': service, 'table': section[0], 'number': number,
                     # id: event number; start: 5-byte UTC start time (or None when unset).
                     'id': section[place] << 8 | section[place + 1], 'start': utc_time(section[place + 2:place + 7]),
                     # duration in BCD; running status is the top 3 bits of byte 10 (4 means running).
                     'duration': bcd_duration(section[place + 7:place + 10]), 'running': section[place + 10] >> 5,
                     # Empty name, short text, long text pieces by number, and genre.
                     'name': '', 'text': '', 'long': {}, 'genre': None}
            # Go through the event's descriptors.
            for tag, body in descriptors(section[place + 12:place + 12 + length]):
                # 0x4D is the short event descriptor: name and a short description.
                if tag == 0x4D and len(body) >= 5:
                    # Name length at byte 3 (bytes 0-2 are the language code).
                    name_length = body[3]
                    # Decode the event name.
                    event['name'] = decode_text(body[4:4 + name_length])
                    # The short-text length follows the name.
                    text_length = body[4 + name_length] if len(body) > 4 + name_length else 0
                    # Decode the short text.
                    event['text'] = decode_text(body[5 + name_length:5 + name_length + text_length])
                # 0x4E is the extended event descriptor: part of a long description.
                elif tag == 0x4E and len(body) >= 6:
                    # Length of the item list that precedes the text.
                    items_length = body[4]
                    # The text length follows the item list.
                    text_length = body[5 + items_length] if len(body) > 5 + items_length else 0
                    # Keep this piece under its descriptor number (high nibble of byte 0).
                    event['long'][body[0] >> 4] = decode_text(
                        # strip=False so spaces that join pieces stay.
                        body[6 + items_length:6 + items_length + text_length], strip=False)
                # 0x54 is the content descriptor (genre).
                elif tag == 0x54 and body:
                    # The high nibble of the first byte is the genre class.
                    event['genre'] = GENRES.get(body[0] >> 4)
            # An event without a valid start time is useless, so skip it.
            if event['start'] is not None:
                # Keep the event.
                events.append(event)
            # Move to the next event.
            place += 12 + length
    # Return the events.
    return events


def read_clock(found):
    """The first time the broadcast's clock gave, and the local offset from UTC its offset table stated, if any."""
    # moment: first UTC time seen; offset: minutes from UTC to local time.
    moment, offset = None, None
    # Look at every section.
    for pid, section in found:
        # Only time tables: 0x70 (TDT, time) and 0x73 (TOT, time and offset), long enough.
        if pid != TIME_PID or section[0] not in (0x70, 0x73) or len(section) < 8:
            # Next section.
            continue
        # Keep the first time seen: `moment or ...` keeps moment once it is set, and only reads a new one while it is still None.
        moment = moment or utc_time(section[3:8])
        # A TOT (0x73) carries the local offset; take only the first one.
        if section[0] == 0x73 and offset is None and len(section) >= 10:
            # Length of the descriptor loop.
            length = (section[8] & 15) << 8 | section[9]
            # Go through the descriptors.
            for tag, body in descriptors(section[10:10 + length]):
                # 0x58 is the local time offset descriptor.
                if tag == 0x58 and len(body) >= 13:
                    # The offset is three BCD hours-and-minutes bytes turned into minutes.
                    minutes = (body[4] >> 4) * 600 + (body[4] & 15) * 60 + (body[5] >> 4) * 10 + (body[5] & 15)
                    # Bit 0 of the polarity byte means the local time is behind UTC, so the offset is negative.
                    offset = -minutes if body[3] & 1 else minutes
    # Return the time and the offset.
    return moment, offset


def choose_event(events, service, moment):
    """The programme on at the start of the recording: the one whose time covers the clock, else the one running,
    else the first 'now' entry of the present and following table."""
    # Only the events of this service.
    mine = [event for event in events if event['service'] == service]
    # With a known clock time:
    if moment is not None:
        # Look for an event whose time span contains it.
        for event in mine:
            # Start is at or before the moment, and the moment is before the end.
            if event['start'] <= moment < event['start'] + event['duration']:
                # Return that event.
                return event
    # No clock match: use an event that the guide says is running.
    for event in mine:
        # Running status 4 means running.
        if event['running'] == 4:
            # Return it.
            return event
    # Last resort: the first present-event entry (table 0x4E, section 0) that has a name; None if there is none.
    return next((event for event in mine if event['table'] == 0x4E and event['number'] == 0 and event['name']), None)


def tags_of(data, size, offset, service=None):
    """The tags the guide gives for one service (the only one of the file when none is named): title, description,
    genre, date, and channel and provider. Empty when the file carries no guide for it."""
    # Read the guide sections from the start of the data only.
    found = sections(data[:READ_LIMIT], size, offset)
    # Which services are listed.
    services = read_services(found)
    # No service named:
    if service is None:
        # Sorted list of service ids.
        listed = sorted(services)
        # Choose one only when there is exactly one; with several we cannot tell which is meant.
        service = listed[0] if len(listed) == 1 else None
    # A named service that is absent is replaced when the table lists just one channel.
    elif service not in services and len(services) == 1:
        # The programme number the recording names has no entry, but the table lists one channel only: that is it (#218 item 8).
        # Use that single service.
        service = next(iter(services))
    # Still unknown: no tags.
    if service is None:
        # An empty dictionary means no guide information.
        return {}
    # The clock time (the offset is not needed here).
    moment, _ = read_clock(found)
    # Pick the programme that was on.
    event = choose_event(read_events(found), service, moment)
    # The result dictionary.
    tags = {}
    # Provider and channel name (empty strings if the service is not in the table).
    provider, name = services.get(service, ('', ''))
    # Only record what exists.
    if name:
        # Channel name.
        tags['service_name'] = name
    # Provider.
    if provider:
        # Provider name.
        tags['service_provider'] = provider
    # If a programme was found:
    if event:
        # Only a non-empty name.
        if event['name']:
            # Programme title.
            tags['title'] = event['name']
        # The parts of a long description are pieces of one text, so they are joined as they are.
        # Join the long description pieces in order and trim; fall back to the short text when there are none.
        description = ''.join(event['long'][number] for number in sorted(event['long'])).strip() or event['text']
        # Only a non-empty description.
        if description:
            # Description.
            tags['description'] = description
        # Genre if known.
        if event['genre']:
            # Genre.
            tags['genre'] = event['genre']
        # Start time as an ISO 8601 UTC date-time.
        tags['date'] = event['start'].strftime('%Y-%m-%dT%H:%M:%SZ')
    # Return the tags.
    return tags


def read_file(path, service=None):
    """The guide tags of a transport stream file, or {} when it is not one or carries no guide."""
    # with-statement closes the file even if an error is raised. 'rb' reads raw bytes.
    with open(path, 'rb') as handle:
        # Read only the first READ_LIMIT bytes.
        data = handle.read(READ_LIMIT)
    # Detect packet size and sync offset; None when it is not a transport stream.
    layout = ts_segments.packet_layout(data)
    # {} when not a transport stream, otherwise the tags.
    return {} if layout is None else tags_of(data, layout[0], layout[1], service)
