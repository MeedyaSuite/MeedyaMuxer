# Read the programme guide a broadcast carries beside the pictures, and turn it into tags (P34, D-046).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A digital broadcast carries tables of service information next to the pictures: the service description table
(SDT, channel and provider), the event information table (EIT, what is on: its name, description, kind and start) and
the time tables (TDT and TOT, the clock). FFmpeg and MKVToolNix keep none of it but the channel name. The formats are
small and fixed (ETSI EN 300 468), so this reads them directly from the first part of the file. A detail the file
already states is never overwritten."""
from datetime import datetime, timedelta, timezone
import re
import unicodedata

import ts_segments

SDT_PID, EIT_PID, TIME_PID = 0x11, 0x12, 0x14
# Only the beginning of a file is read: the tables repeat every few seconds.
READ_LIMIT = 48 * 1024 * 1024
# The kinds of programme the guide names, by the first part of its classification (EN 300 468 table 28).
GENRES = {1: 'Movie / Drama', 2: 'News / Current affairs', 3: 'Show / Game show', 4: 'Sports',
          5: "Children's / Youth", 6: 'Music / Ballet / Dance', 7: 'Arts / Culture', 8: 'Social / Political / Economics',
          9: 'Education / Science / Factual', 10: 'Leisure / Hobbies'}
# The code tables a text may name in its first byte (EN 300 468 annex A): ISO 8859 parts 5 to 11 and 13 to 15.
TABLES = {1: 'iso8859-5', 2: 'iso8859-6', 3: 'iso8859-7', 4: 'iso8859-8', 5: 'iso8859-9', 6: 'iso8859-10',
          7: 'iso8859-11', 9: 'iso8859-13', 10: 'iso8859-14', 11: 'iso8859-15'}


# The longest text kept from the guide. Longer text is cut, so a damaged table cannot fill a tag.
MAX_TEXT = 4000
# The multi-byte tables a text may name (EN 300 468 annex A): ISO 10646 (UCS-2), KS X 1001, GB 2312 and Big 5.
WIDE_TABLES = {0x11: 'utf-16-be', 0x12: 'euc-kr', 0x13: 'gb2312', 0x14: 'big5'}


# ISO 6937, the default table, puts an accent BEFORE its letter as a non-spacing code (EN 300 468 annex A, figure A.1).
ACCENTS_6937 = {0xC1: '\u0300', 0xC2: '\u0301', 0xC3: '\u0302', 0xC4: '\u0303', 0xC5: '\u0304', 0xC6: '\u0306',
                0xC7: '\u0307', 0xC8: '\u0308', 0xCA: '\u030a', 0xCB: '\u0327', 0xCD: '\u030b', 0xCE: '\u0328',
                0xCF: '\u030c'}


def decode_6937(data):
    """ISO 6937 text: each accent code joins the letter after it ("Pok" + acute + "e" is "Pokemon" with its accent);
    every other byte is read as Latin-1, which is the same for the common letters and signs."""
    out, at = [], 0
    while at < len(data):
        byte = data[at]
        if byte in ACCENTS_6937 and at + 1 < len(data):
            letter = chr(data[at + 1])
            out.append(unicodedata.normalize('NFC', letter + ACCENTS_6937[byte]) if letter.isalpha() else letter)
            at += 2
        elif byte in ACCENTS_6937:
            at += 1
        else:
            out.append(chr(byte))
            at += 1
    return ''.join(out)


# Format characters that spell words: the zero-width joiner and non-joiner (Persian, Indic scripts, emoji) and the
# left-to-right and right-to-left marks. Every other format character is removed (#195).
KEPT_FORMAT_CHARACTERS = '\u200c\u200d\u200e\u200f'


def clean_text(text, limit=MAX_TEXT):
    """Only readable text: the guide's new-line code becomes a new line, its other control codes go, and so does every
    control character (a zero byte in an FFmpeg argument stops the copy). The result is cut at limit."""
    # In the two-byte table the codes sit at U+E080 to U+E09F.
    text = re.sub(r'[\x80-\x9f\ue080-\ue09f]', lambda found: '\n' if found.group() in '\x8a\ue08a' else '', text)
    text = ''.join(char for char in text
                   if char == '\n' or char in KEPT_FORMAT_CHARACTERS
                   or (unicodedata.category(char) not in ('Cc', 'Cf', 'Cs', 'Co', 'Cn')))
    return text[:limit]


def decode_text(data, strip=True):
    """A text of the guide, as readable text, or '' when it cannot be read. Without a code table byte it is ISO 6937,
    whose accents are joined to their letters; the few other places it differs from Latin-1 are not handled. A table
    this cannot read (such as the compressed Freesat form, 0x1F) or does not know gives nothing, never a guess."""
    if not data:
        return ''
    first = data[0]
    try:
        if first == 0x15:
            text = data[1:].decode('utf-8', 'replace')
        elif first == 0x10 and len(data) >= 3:
            text = data[3:].decode(f'iso8859-{data[2]}', 'replace') if 1 <= data[2] <= 15 and data[2] != 12 else \
                data[3:].decode('latin-1')
        elif first in TABLES:
            text = data[1:].decode(TABLES[first], 'replace')
        elif first in WIDE_TABLES:
            text = data[1:].decode(WIDE_TABLES[first], 'replace')
        elif first < 0x20:
            return ''
        else:
            text = decode_6937(data)
    except (LookupError, ValueError):
        return ''
    text = clean_text(text)
    return text.strip() if strip else text


def utc_time(five):
    """A time of the tables: a modified Julian date and a time of day in BCD. None for the unset value."""
    if five == b'\xff' * 5:
        return None
    mjd = five[0] << 8 | five[1]
    year = int((mjd - 15078.2) / 365.25)
    month = int((mjd - 14956.1 - int(year * 365.25)) / 30.6001)
    day = mjd - 14956 - int(year * 365.25) - int(month * 30.6001)
    carry = 1 if month in (14, 15) else 0
    try:
        hours, minutes, seconds = (((byte >> 4) * 10) + (byte & 15) for byte in five[2:5])
        return datetime(year + carry + 1900, month - 1 - carry * 12, day, hours, minutes, seconds, tzinfo=timezone.utc)
    except ValueError:
        return None


def bcd_duration(three):
    hours, minutes, seconds = (((byte >> 4) * 10) + (byte & 15) for byte in three)
    return timedelta(hours=hours, minutes=minutes, seconds=seconds)


def sections(data, size, offset):
    """The complete sections on the tables' PIDs, as (pid, bytes), in file order."""
    pending, found = {}, []
    for at in range(offset, len(data) - 187, size):
        if data[at] != ts_segments.SYNC:
            continue
        pid = (data[at + 1] & 0x1F) << 8 | data[at + 2]
        if pid not in (SDT_PID, EIT_PID, TIME_PID) or not data[at + 3] & 0x10:
            continue
        control, start = data[at + 3] >> 4 & 3, bool(data[at + 1] & 0x40)
        payload_at = at + 4
        if control & 2:
            payload_at += 1 + data[at + 4]
        payload = data[payload_at:at + 188]
        if start:
            pointer = payload[0] if payload else 0
            if pid in pending and pointer:
                pending[pid] += bytes(payload[1:1 + pointer])
                _take(pending, pid, found)
            pending[pid] = bytes(payload[1 + pointer:])
        elif pid in pending:
            pending[pid] += bytes(payload)
        _take(pending, pid, found)
    return found


def _take(pending, pid, found):
    """Move every complete section from the buffer of a PID to the list. 0xFF starts the empty rest of a packet."""
    buffer = pending.get(pid, b'')
    while len(buffer) >= 3 and buffer[0] != 0xFF:
        length = 3 + ((buffer[1] & 15) << 8 | buffer[2])
        if len(buffer) < length:
            break
        found.append((pid, buffer[:length]))
        buffer = buffer[length:]
    pending[pid] = b'' if buffer[:1] == b'\xff' else buffer


def descriptors(data):
    place = 0
    while place + 2 <= len(data):
        tag, length = data[place], data[place + 1]
        yield tag, data[place + 2:place + 2 + length]
        place += 2 + length


def read_services(found):
    """{service id: (provider, name)} from the service description sections."""
    services = {}
    for pid, section in found:
        if pid != SDT_PID or section[0] not in (0x42, 0x46) or len(section) < 15:
            continue
        place = 11
        while place + 5 <= len(section) - 4:
            service = section[place] << 8 | section[place + 1]
            length = (section[place + 3] & 15) << 8 | section[place + 4]
            for tag, body in descriptors(section[place + 5:place + 5 + length]):
                if tag == 0x48 and len(body) >= 3:
                    provider_length = body[1]
                    provider = decode_text(body[2:2 + provider_length])
                    name_length = body[2 + provider_length] if len(body) > 2 + provider_length else 0
                    name = decode_text(body[3 + provider_length:3 + provider_length + name_length])
                    services[service] = (provider, name)
            place += 5 + length
    return services


def read_events(found):
    """[{service, table, number, id, start, duration, running, name, text, long, genre}] from the event sections."""
    events = []
    for pid, section in found:
        if pid != EIT_PID or not (section[0] in (0x4E, 0x4F) or 0x50 <= section[0] <= 0x6F) or len(section) < 18:
            continue
        service, number = section[3] << 8 | section[4], section[6]
        place = 14
        while place + 12 <= len(section) - 4:
            length = (section[place + 10] & 15) << 8 | section[place + 11]
            event = {'service': service, 'table': section[0], 'number': number,
                     'id': section[place] << 8 | section[place + 1], 'start': utc_time(section[place + 2:place + 7]),
                     'duration': bcd_duration(section[place + 7:place + 10]), 'running': section[place + 10] >> 5,
                     'name': '', 'text': '', 'long': {}, 'genre': None}
            for tag, body in descriptors(section[place + 12:place + 12 + length]):
                if tag == 0x4D and len(body) >= 5:
                    name_length = body[3]
                    event['name'] = decode_text(body[4:4 + name_length])
                    text_length = body[4 + name_length] if len(body) > 4 + name_length else 0
                    event['text'] = decode_text(body[5 + name_length:5 + name_length + text_length])
                elif tag == 0x4E and len(body) >= 6:
                    items_length = body[4]
                    text_length = body[5 + items_length] if len(body) > 5 + items_length else 0
                    event['long'][body[0] >> 4] = decode_text(
                        body[6 + items_length:6 + items_length + text_length], strip=False)
                elif tag == 0x54 and body:
                    event['genre'] = GENRES.get(body[0] >> 4)
            if event['start'] is not None:
                events.append(event)
            place += 12 + length
    return events


def read_clock(found):
    """The first time the broadcast's clock gave, and the local offset from UTC its offset table stated, if any."""
    moment, offset = None, None
    for pid, section in found:
        if pid != TIME_PID or section[0] not in (0x70, 0x73) or len(section) < 8:
            continue
        moment = moment or utc_time(section[3:8])
        if section[0] == 0x73 and offset is None and len(section) >= 10:
            length = (section[8] & 15) << 8 | section[9]
            for tag, body in descriptors(section[10:10 + length]):
                if tag == 0x58 and len(body) >= 13:
                    minutes = (body[4] >> 4) * 600 + (body[4] & 15) * 60 + (body[5] >> 4) * 10 + (body[5] & 15)
                    offset = -minutes if body[3] & 1 else minutes
    return moment, offset


def choose_event(events, service, moment):
    """The programme on at the start of the recording: the one whose time covers the clock, else the one running,
    else the first 'now' entry of the present and following table."""
    mine = [event for event in events if event['service'] == service]
    if moment is not None:
        for event in mine:
            if event['start'] <= moment < event['start'] + event['duration']:
                return event
    for event in mine:
        if event['running'] == 4:
            return event
    return next((event for event in mine if event['table'] == 0x4E and event['number'] == 0 and event['name']), None)


def tags_of(data, size, offset, service=None):
    """The tags the guide gives for one service (the only one of the file when none is named): title, description,
    genre, date, and channel and provider. Empty when the file carries no guide for it."""
    found = sections(data[:READ_LIMIT], size, offset)
    services = read_services(found)
    if service is None:
        listed = sorted(services)
        service = listed[0] if len(listed) == 1 else None
    elif service not in services and len(services) == 1:
        # The programme number the recording names has no entry, but the table lists one channel only: that is it (#218 item 8).
        service = next(iter(services))
    if service is None:
        return {}
    moment, _ = read_clock(found)
    event = choose_event(read_events(found), service, moment)
    tags = {}
    provider, name = services.get(service, ('', ''))
    if name:
        tags['service_name'] = name
    if provider:
        tags['service_provider'] = provider
    if event:
        if event['name']:
            tags['title'] = event['name']
        # The parts of a long description are pieces of one text, so they are joined as they are.
        description = ''.join(event['long'][number] for number in sorted(event['long'])).strip() or event['text']
        if description:
            tags['description'] = description
        if event['genre']:
            tags['genre'] = event['genre']
        tags['date'] = event['start'].strftime('%Y-%m-%dT%H:%M:%SZ')
    return tags


def read_file(path, service=None):
    """The guide tags of a transport stream file, or {} when it is not one or carries no guide."""
    with open(path, 'rb') as handle:
        data = handle.read(READ_LIMIT)
    layout = ts_segments.packet_layout(data)
    return {} if layout is None else tags_of(data, layout[0], layout[1], service)
