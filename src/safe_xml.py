# Read XML that came out of a media file, without letting the file define its own entities.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""MKVToolNix writes the tags and chapters of a file as XML, so the text is only as trustworthy as the file it came from.
A file can declare entities in its own document type (the "billion laughs" trick) so that a small document expands into
gigabytes. Python's reader does not fetch outside files, and recent copies of the expat library cap the growth, but this
refuses the declaration outright, which is what the defusedxml package does. MKVToolNix's own harmless document type
line (`<!DOCTYPE Tags SYSTEM "matroskatags.dtd">`) is still accepted, because it declares nothing."""
from xml.etree import ElementTree
from xml.parsers import expat


def _refuse(*_declaration):
    raise ValueError('The XML declares entities, which this app does not accept.')


def _check(data):
    """A first pass with the expat reader that stops at the first entity declaration. A document that is merely
    malformed is left for ElementTree to report in its usual way."""
    reader = expat.ParserCreate()
    reader.EntityDeclHandler = _refuse
    try:
        reader.Parse(data, True)
    except expat.ExpatError:
        pass


def fromstring(data):
    """Like ElementTree.fromstring, for XML text or bytes that came from a media file."""
    _check(data)
    # _check() has already refused entity declarations, which is the part that makes this call unsafe.
    return ElementTree.fromstring(data)  # noqa: S314  # nosec B314


def parse(path):
    """Like ElementTree.parse, for an XML file that was written from a media file."""
    with open(path, 'rb') as file:
        return ElementTree.ElementTree(fromstring(file.read()))
