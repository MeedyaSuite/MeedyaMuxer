# Read XML that came out of a media file, without letting the file define its own entities.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""MKVToolNix writes the tags and chapters of a file as XML, so the text is only as trustworthy as the file it came from.
A file can declare entities in its own document type (the "billion laughs" trick) so that a small document expands into
gigabytes. Python's reader does not fetch outside files, and recent copies of the expat library cap the growth, but this
refuses the declaration outright, which is what the defusedxml package does. MKVToolNix's own harmless document type
line (`<!DOCTYPE Tags SYSTEM "matroskatags.dtd">`) is still accepted, because it declares nothing."""
# How this file fits: XML written by MKVToolNix (tags and chapters, read back after mkvextract or before saving) is parsed
# through fromstring()/parse() here instead of ElementTree directly; src/engine/chapter_save.py is a main caller. Python's xml
# package warns that its readers are not safe against hostile documents (https://docs.python.org/3/library/xml.html);
# this file closes the entity-expansion hole with the expat parser (the xml.parsers.expat module; it has no entry in
# docs/code-reference-links.md) and then lets ElementTree
# (https://docs.python.org/3/library/xml.etree.elementtree.html) do the real parsing.
from xml.etree import ElementTree
# expat is the XML parser inside Python; here it is used only for its entity-declaration hook.
from xml.parsers import expat


# Callback given to expat: refuse any entity declaration. expat calls it with several values (name, value and so on),
# which are ignored; the ValueError it raises passes straight out of Parse() because only ExpatError is caught in _check().
def _refuse(*_declaration):
    # Stop at once with a plain message.
    raise ValueError('The XML declares entities, which this app does not accept.')


# First pass over the document with expat, only to reject <!ENTITY ...> declarations. Input: XML text or bytes.
# Output: none; raises ValueError (from _refuse) when the document declares an entity. A document that is merely
# malformed is left for ElementTree to report in its usual way, so the caller sees the usual ParseError.
def _check(data):
    """A first pass with the expat reader that stops at the first entity declaration. A document that is merely
    malformed is left for ElementTree to report in its usual way."""
    # A new expat parser with default settings (it does not fetch external files).
    reader = expat.ParserCreate()
    # Install the hook that runs on every entity declaration.
    reader.EntityDeclHandler = _refuse
    # Parse in a try so a syntax fault is not reported from this first pass.
    try:
        # Parse the whole document at once; True says this is the final (and only) piece.
        reader.Parse(data, True)
    # Malformed XML: ignore here; ElementTree raises a clearer error next.
    except expat.ExpatError:
        # Do nothing for that case.
        pass


# Safe replacement for ElementTree.fromstring. Input: XML text or bytes. Output: the root Element.
# Raises ValueError (entities declared) or xml.etree.ElementTree.ParseError (malformed).
def fromstring(data):
    """Like ElementTree.fromstring, for XML text or bytes that came from a media file."""
    # Run the entity check first.
    _check(data)
    # _check() has already refused entity declarations, which is the part that makes this call unsafe.
    # Parse with ElementTree; safe now because _check() refused entities. noqa and nosec silence the security linters (flake8-bandit and bandit) that warn about this call.
    return ElementTree.fromstring(data)  # noqa: S314  # nosec B314


# Safe replacement for ElementTree.parse. Input: path of an XML file. Output: an ElementTree wrapping the root.
# The whole file is read into memory first so the same checks run on exactly the bytes that are parsed.
def parse(path):
    """Like ElementTree.parse, for an XML file that was written from a media file."""
    # Open the file as bytes; the with-statement closes it afterwards.
    with open(path, 'rb') as file:
        # Parse through fromstring() and wrap the root element in an ElementTree object like ElementTree.parse returns.
        return ElementTree.ElementTree(fromstring(file.read()))
