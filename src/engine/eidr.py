# EIDR, the Entertainment Identifier Registry number for films and television (D-623, #788).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: the number is checked here wherever a person types it or a file or database gives it, and lookup() asks Wikidata
# for it from the other catalog numbers a record already holds. The paid EIDR registry is never used. The tag names are
# defined for every MeedyaSuite app in MeedyaSuite-specs, standards/metadata/IDENTIFIER-TAGS.md.
"""Format checks and the free Wikidata lookup for EIDR numbers."""
# re: the shape of a number (https://docs.python.org/3/library/re.html).
import re

# The registry's DOI prefix, five groups of four hexadecimal digits, then one check character. The same expression as
# MeedyaSuite-core's identifier_types.toml. https://www.eidr.org/documents/EIDR_ID_Format_v1.6.pdf
SHAPE = re.compile(r'10\.5240/([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-F]{4})-([0-9A-Z])')
# What a person may type: the number, or a doi.org link to it, in either letter case. The window checks against this too.
TYPED_PATTERN = r'(?i)(https?://(dx\.)?doi\.org/)?10\.5240/([0-9A-F]{4}-){5}[0-9A-Z]'
# The 36 characters a check character can be, in value order.
ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


# The check character for the 20 hexadecimal digits (ISO/IEC 7064, MOD 37,36, https://www.iso.org/standard/31531.html).
def check_character(digits):
    product = 36
    for char in digits:
        total = (product + ALPHABET.index(char)) % 36 or 36
        product = total * 2 % 37
    return ALPHABET[(37 - product) % 36]


# The number in its stored form (upper case, no link), or None when the text is not a valid EIDR.
def normalise(text):
    if not isinstance(text, str):
        return None
    value = re.sub(r'(?i)^https?://(dx\.)?doi\.org/', '', text.strip()).upper()
    found = SHAPE.fullmatch(value)
    if not found or check_character(''.join(found.groups()[:5])) != found[6]:
        return None
    return value
