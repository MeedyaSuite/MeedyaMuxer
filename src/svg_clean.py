# SVG pictures made safe: an allowlist, refusal of anything that reaches outside the file, animation removed (D-132).
# Copyright © 2026 MWBM Partners. All rights reserved.
# How this file fits: src/image_rules.py calls `clean_file` (the entry point) when a person picks an SVG as cover art, a chapter picture or an
# image that goes into an output file; the ImagePrepare helper then draws only the cleaned copy this module writes. The rules are
# mostly refusals, not repairs, so that what is drawn is never different from what the person's own SVG says. Main entry points:
# `clean_file` (path in, cleaned file out), `clean_bytes` (bytes in, bytes out), and the budget check `limit_use`.
# Python references (xml.parsers.expat has no entry in docs/code-reference-links.md, so it has no link here): re
# https://docs.python.org/3/library/re.html , base64 https://docs.python.org/3/library/base64.html ,
# threading https://docs.python.org/3/library/threading.html , XML 1.0 https://www.w3.org/TR/xml/ .
"""Package IL3 of docs/plans/image-limits-and-conversion.md (sections 5.2, 6 and IR-12).

An SVG is a text document. It can hold scripts, links to other files and web addresses, entity declarations that grow
without limit, and animation. This module reads it with the expat parser (the way `safe_xml.py` does), and either

  * REFUSES it, naming what it found: a script, an event handler, an entity declaration or processing instruction,
    `javascript:`, a reference to another file or a web address, a `data:` picture that is not a PNG or JPEG or is too big,
    CSS that imports or loads something, too many elements, too deep, or too much repetition through `use`; or
  * writes a CLEANED copy into a fresh, empty folder and lists what was taken out: SMIL and CSS animation (a still picture
    shows the starting state anyway, so it changes nothing that can be seen; measured, plan 1.6 and 6.4), the address of a
    link (a link draws nothing), and elements that are not drawn (metadata, editor data, unknown elements).

Only the cleaned copy is ever drawn, by AppKit's own SVG renderer inside the ImagePrepare helper (own process, 60 s limit);
that renderer was measured to fetch nothing and read no other file. Nothing here opens a network connection or another
file. Scripts are REFUSED, not removed: a picture that relies on one would look different without it.
"""
# base64 decodes the picture embedded in a `data:` address (only its first part, to read the size).
import base64
# binascii.Error is what b64decode raises for text that is not valid base64.
import binascii
# Path is used to read the SVG file and to write the cleaned copy.
from pathlib import Path
# re holds the regular expressions for CSS, numbers and `data:` addresses.
import re
# threading.local gives each cleaning thread its own time limit.
import threading
# time.monotonic is the clock for the time limit (it never goes backwards).
import time
# expat is Python's built-in XML parser; it is event based, so a document can be refused while it is read, before any tree exists.
from xml.parsers import expat

# The picture-limit rules shared with the other image code (maximum sides, messages, the DAMAGED message).
import image_rules
# PictureRefused is the exception this module raises for every refusal; refuse_text prepares a message for the person.
from image_rules import PictureRefused, refuse_text

# The DOCTYPE lines that editors write for SVG 1.0 and 1.1 name a W3C file by its public name. The cleaned copy has no
# DOCTYPE and nothing is ever fetched (parameter entities are off), so only these two whole identifiers are let through
# (a prefix match would also pass `-//W3C//DTD SVG evil`). Issue #288: the standard DOCTYPE is accepted and stripped.
STANDARD_DOCTYPE = ('-//W3C//DTD SVG 1.0//EN', '-//W3C//DTD SVG 1.1//EN')
# XML namespace of SVG elements; expat gives names as 'namespace local' and they are compared with this.
SVG_NS = 'http://www.w3.org/2000/svg'
# XML namespace of xlink, the prefix older SVG uses for `href`.
XLINK_NS = 'http://www.w3.org/1999/xlink'
# XML namespace of the reserved `xml:` prefix (xml:space and xml:lang are the only xml: attributes kept).
XML_NS = 'http://www.w3.org/XML/1998/namespace'
# Largest number of elements one SVG may have; a bigger one is refused as too complicated.
MAX_ELEMENTS = 10_000
# Deepest nesting of elements allowed (this also bounds the recursion in `walk` and `write`).
MAX_DEPTH = 64
MAX_EMBEDDED_PIXELS = 20_000_000       # each embedded picture
MAX_EMBEDDED_BASE64 = 20_000_000       # all embedded pictures together
MAX_EMBEDDED_TOTAL_PIXELS = 48_000_000  # the decoded pixels of all embedded pictures together
MAX_DRAWN_PIXELS = 150_000_000          # pixels of embedded pictures counted once for every time a repeat draws them
# The deepest chain of repeated parts (use, mask, pattern and so on) allowed in `limit_use`.
MAX_USE_DEPTH = 16
# The most copies the renderer may be asked to draw from repeats in `limit_use`.
MAX_DRAWN_COPIES = 10_000
# The largest blur (stdDeviation) or morphology radius allowed, so a filter cannot keep the renderer busy for minutes.
MAX_BLUR = 100.0
MAX_VALUE_CHARS = 2_000_000             # one attribute value or one style sheet
MAX_SIZE_NUMBER = 1e7                   # width and height
# The largest number accepted in a viewBox.
MAX_VIEWBOX_NUMBER = 1e9
# The smallest non-zero width or height allowed in a viewBox.
MIN_VIEWBOX_SIDE = 1e-6
CLEAN_SECONDS = 20.0                    # the cleaner gives up (a plain refusal) after this long

# The basic shapes SVG can draw; they are all allowed.
SHAPES = {'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon'}
# Every element name the cleaner keeps (shapes, grouping, text, gradients, patterns, clip paths, masks, markers, filters, images, style and links). Any other name is dropped and reported, never kept.
ALLOWED = SHAPES | {
    'svg', 'g', 'defs', 'symbol', 'use', 'title', 'desc', 'text', 'tspan', 'textPath', 'linearGradient', 'radialGradient',
    'stop', 'pattern', 'clipPath', 'mask', 'marker', 'filter', 'feBlend', 'feColorMatrix', 'feComponentTransfer', 'feFuncR',
    'feFuncG', 'feFuncB', 'feFuncA', 'feComposite', 'feFlood', 'feGaussianBlur', 'feMerge', 'feMergeNode', 'feOffset',
    'feMorphology', 'feImage', 'image', 'style', 'a'}
# Elements dropped with no note to the person: they draw nothing.
DROPPED_QUIETLY = {'metadata'}
# SMIL animation elements (animate, set and so on). They are removed because a still picture shows its starting state anyway.
ANIMATION = {'animate', 'set', 'animateTransform', 'animateMotion', 'animateColor', 'mpath'}
# Elements that are refused outright, each with the plain-English description shown to the person. A script, embedded web content or anything that loads something from elsewhere cannot be removed safely: a picture that relies on one would look different without it.
REFUSED_ELEMENTS = {'tref': 'a reference to text elsewhere (tref)', 'cursor': 'a cursor picture (cursor)',
                    'font-face-uri': 'a font loaded from elsewhere (font-face-uri)',
                    'color-profile': 'a colour profile loaded from elsewhere (color-profile)',
                    'handler': 'a script handler (handler)', 'listener': 'a script listener (listener)',
                    'script': 'a script', 'foreignObject': 'embedded web content (foreignObject)',
                    'iframe': 'embedded web content (iframe)', 'embed': 'embedded content (embed)',
                    'object': 'embedded content (object)', 'audio': 'sound (audio)', 'video': 'a video',
                    'canvas': 'a canvas'}

# The attributes of SVG 1.1 that describe geometry, painting and text, and nothing that loads anything. Anything else
# (editor data such as inkscape:label, `data-*`, unknown names) is not drawn and is dropped without comment.
ATTRIBUTES = {
    'id', 'class', 'style', 'transform', 'x', 'y', 'width', 'height', 'cx', 'cy', 'r', 'rx', 'ry', 'x1', 'y1', 'x2', 'y2', 'd',
    'points', 'viewBox', 'preserveAspectRatio', 'version', 'xmlns', 'fill', 'fill-opacity', 'fill-rule', 'stroke',
    'stroke-width', 'stroke-opacity', 'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit', 'stroke-dasharray',
    'stroke-dashoffset', 'opacity', 'color', 'display', 'visibility', 'overflow', 'clip', 'clip-path', 'clip-rule', 'mask',
    'filter', 'marker-start', 'marker-mid', 'marker-end', 'marker', 'font-family', 'font-size', 'font-style', 'font-variant',
    'font-weight', 'font-stretch', 'text-anchor', 'text-decoration', 'letter-spacing', 'word-spacing', 'dominant-baseline',
    'alignment-baseline', 'baseline-shift', 'writing-mode', 'direction', 'unicode-bidi', 'dx', 'dy', 'rotate', 'textLength',
    'lengthAdjust', 'startOffset', 'method', 'spacing', 'offset', 'stop-color', 'stop-opacity', 'gradientUnits',
    'gradientTransform', 'spreadMethod', 'fx', 'fy', 'patternUnits', 'patternContentUnits', 'patternTransform',
    'clipPathUnits', 'maskUnits', 'maskContentUnits', 'markerUnits', 'markerWidth', 'markerHeight', 'refX', 'refY', 'orient',
    'filterUnits', 'primitiveUnits', 'in', 'in2', 'result', 'mode', 'type', 'values', 'tableValues', 'slope', 'intercept',
    'amplitude', 'exponent', 'operator', 'k1', 'k2', 'k3', 'k4', 'stdDeviation', 'dx', 'dy', 'radius', 'flood-color',
    'flood-opacity', 'color-interpolation', 'color-interpolation-filters', 'color-rendering', 'shape-rendering',
    'text-rendering', 'image-rendering', 'pointer-events', 'vector-effect', 'paint-order', 'mix-blend-mode', 'isolation',
    'space', 'lang', 'href', 'systemLanguage', 'requiredFeatures', 'zoomAndPan', 'baseProfile', 'xml:space', 'xml:lang',
    'stdDeviation', 'order', 'kernelMatrix', 'divisor', 'bias', 'targetX', 'targetY', 'edgeMode', 'preserveAlpha',
    'surfaceScale', 'diffuseConstant', 'specularConstant', 'specularExponent', 'result', 'stitchTiles', 'baseFrequency',
    'numOctaves', 'seed', 'xChannelSelector', 'yChannelSelector', 'scale', 'crossorigin', 'decoding'}

# CSS text that is refused wherever it appears in a value or style sheet: each pair is (text to look for in lower case, what to call it in the message).
CSS_REFUSED = (('expression(', 'a CSS expression'), ('behavior:', 'a CSS behaviour'), ('-moz-binding', 'a CSS binding'),
               ('image-set(', 'a CSS picture list (image-set)'), ('cross-fade(', 'a CSS picture blend (cross-fade)'),
               ('src(', 'a CSS source address (src)'), ('image(', 'a CSS picture (image)'), ('element(', 'a CSS element picture'),
               ('paint(', 'a CSS paint worklet'))


# Builds the refusal for something that could run code or declare entities. Input: a phrase naming it. Output: a PictureRefused for the caller to raise (it is not raised here).
def refused_script(what):
    # refuse_text prepares the message; the app shows it as the reason, with advice to save the picture as PNG.
    return PictureRefused(refuse_text(f'This SVG picture contains {what}, which the app does not accept. Save it as PNG '
                                      'and choose it again.'))


# Builds the refusal for a link to another file or a web address. Input: the address found. Output: a PictureRefused to raise.
def refused_reference(reference):
    # Show the address with unprintable characters and Unicode direction controls (which can make text read backwards) replaced by '?', cut to 80 characters so a long address cannot flood the message.
    shown = ''.join(c if c.isprintable() and c not in '‮⁦⁧⁨⁩' else '?' for c in str(reference))[:80]
    # The message explains why files and web addresses are not opened: they could reveal files on this Mac or reach the internet.
    return PictureRefused(refuse_text(f'This SVG picture uses another file or a web address ({shown}). The app does not '
                                      'open those, because they could reveal files on this Mac or reach the internet. Save '
                                      'the SVG with the picture built in, or as PNG, and choose it again.'))


# Builds the refusal for a built-in picture that is not a real PNG or JPEG. Input: a short description of it. Output: a PictureRefused.
def refused_embedded(shown):
    # Same cleaning as for an address, cut to 60 characters.
    shown = ''.join(c if c.isprintable() else '?' for c in str(shown))[:60]
    # Only PNG and JPEG may be built in, because those are the formats whose size can be read safely before drawing.
    return PictureRefused(refuse_text(f'This SVG picture has something built into it ({shown}) that is not a PNG or JPEG '
                                      'picture, or is not the kind it says. Only PNG and JPEG pictures may be built into '
                                      'an SVG. Save it as PNG and choose it again.'))


# Builds the refusal for a document that is too big or too complex. Input: what exceeded the limit. Output: a PictureRefused.
def refused_limit(what):
    # The message names the limit and says to save the picture as PNG.
    return PictureRefused(refuse_text(f'This SVG picture is too complicated for the app: {what}. Save it as PNG and choose '
                                      'it again.'))


# The time limit belongs to the thread that is cleaning, so two threads cleaning at once cannot clear or shorten each
# other's limit.
_clock = threading.local()


def tick():
    """A plain refusal once the cleaner has run longer than CLEAN_SECONDS (a time limit that the loops below call)."""
    # The deadline set for this thread by `clean_bytes`; None when no cleaning is running.
    deadline = getattr(_clock, 'deadline', None)
    # Past the deadline: stop.
    if deadline is not None and time.monotonic() > deadline:
        # Raise a plain refusal, so a hostile file cannot keep the app busy for ever.
        raise refused_limit('checking it takes too long')


# ---------------------------------------------------------------- the tree
class Node:
    # Only these five attribute slots exist per node (no per-object dict), which saves memory for a document of up to 10,000 elements.
    __slots__ = ('name', 'attributes', 'children', 'text', 'tail')

    # Builds a node from an expat name and its attribute dict.
    def __init__(self, name, attributes):
        # Store the name, the attributes, an empty child list and empty text and tail. `tail` is text that follows this element inside its parent, needed to rebuild mixed content.
        self.name, self.attributes, self.children, self.text, self.tail = name, attributes, [], '', ''


def local(name):
    """('namespace', 'local') of an expat name written as 'namespace local' (or just 'local')."""
    # A name that expat wrote as 'namespace local'.
    if ' ' in name:
        # rpartition splits at the last space, so the namespace (which holds no spaces) is separated cleanly.
        namespace, _, tail = name.rpartition(' ')
        # Return the pair (namespace, local name).
        return namespace, tail
    # No namespace: the empty string and the whole name.
    return '', name


def parse(data):
    """The document as a tree of Node, or PictureRefused. The reader refuses entity declarations, a DOCTYPE with an internal
    subset and processing instructions, and counts elements and depth as it reads."""
    # One expat parser. namespace_separator=' ' makes expat give names as 'namespace local'.
    parser = expat.ParserCreate(namespace_separator=' ')
    # buffer_text joins runs of text into one event, so the handler is called once per run instead of once per few characters.
    parser.buffer_text = True
    # `root` receives the single top element, `stack` is the chain of open elements, and `count` is a one-item list so the nested functions can change it (a plain int could not be assigned from inside a closure).
    root, stack, count = [], [], [0]

    # Handler for every entity declaration. Entities can grow without limit (the "billion laughs" attack), so any declaration is refused.
    def refuse_entity(*_):
        # Refuse it.
        raise refused_script('its own entity declarations')

    # Handler called at the start of a DOCTYPE with its name, system id, public id and whether it has an internal subset.
    def refuse_doctype(name, system, public, subset):
        # An internal subset can declare entities: refuse.
        if subset:
            # Refuse.
            raise refused_script('its own declarations (entities)')
        # A DOCTYPE that names an outside file is refused, except the two standard SVG ones that editors write (issue #288).
        if (system or public) and (public or '') not in STANDARD_DOCTYPE:
            # Refuse.
            raise refused_reference('a DOCTYPE that names an outside file')

    # Handler for a processing instruction such as <?xml-stylesheet ...?>, which could load a style sheet from elsewhere: refuse.
    def refuse_instruction(target, _data):
        # Refuse, naming it.
        raise refused_script(f'a processing instruction ({target})')

    # Handler for each start tag, with the element name and its attributes.
    def start(name, attributes):
        # Count the element.
        count[0] += 1
        # Every 256 elements, check the time limit.
        if count[0] % 256 == 0:
            # Check it.
            tick()
        # Too many elements: refuse.
        if count[0] > MAX_ELEMENTS:
            # Refuse, with the limit.
            raise refused_limit(f'it has more than {MAX_ELEMENTS} elements')
        # Too deeply nested: refuse.
        if len(stack) >= MAX_DEPTH:
            # Refuse, with the limit.
            raise refused_limit(f'its elements are nested more than {MAX_DEPTH} deep')
        # Make a node with a copy of the attributes.
        node = Node(name, dict(attributes))
        # Add it under the open element, or as the root when nothing is open.
        (stack[-1].children if stack else root).append(node)
        # It is now the open element.
        stack.append(node)

    # Handler for a closing tag: the element is finished.
    def end(_name):
        # Remove the finished element from the open chain.
        stack.pop()

    # Handler for character data inside an element.
    def text(content):
        # Only when an element is open (text outside the root is ignored).
        if stack:
            # The innermost open element.
            holder = stack[-1]
            # It already has a child: this text follows that child, so it becomes that child's tail.
            if holder.children:
                # Add to the tail.
                holder.children[-1].tail += content
            else:
                # No child yet: this text comes before any child, so it is the element's own text.
                holder.text += content

    # Connect the handler that refuses entity declarations.
    parser.EntityDeclHandler = refuse_entity
    # Connect the DOCTYPE handler.
    parser.StartDoctypeDeclHandler = refuse_doctype
    # Connect the processing-instruction handler.
    parser.ProcessingInstructionHandler = refuse_instruction
    # Connect the start-tag handler, which builds the tree and counts elements.
    parser.StartElementHandler = start
    # Connect the end-tag handler.
    parser.EndElementHandler = end
    # Connect the text handler.
    parser.CharacterDataHandler = text
    # Never read parameter entities (they could load other files).
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        # Parse the whole text in one call; the second argument True says there is no more data.
        parser.Parse(data, True)
    # A refusal raised by a handler: pass it on unchanged.
    except PictureRefused:
        # Re-raise it.
        raise
    except Exception:   # expat errors, and ValueError or LookupError for a text encoding it cannot read (UTF-7 and the like)
        # Anything else is a damaged document: expat errors, or ValueError or LookupError when the text encoding cannot be read (UTF-7 and the like). Report the standard "damaged" message; `from None` hides the internal error, which the person cannot use.
        raise PictureRefused(image_rules.DAMAGED) from None
    # A valid XML file has exactly one root element.
    if len(root) != 1:
        # Otherwise it is damaged.
        raise PictureRefused(image_rules.DAMAGED)
    # Return the root node.
    return root[0]


# ---------------------------------------------------------------- what a value may say
ASCII_LOWER = {c: c + 32 for c in range(ord('A'), ord('Z') + 1)}


def url_targets(value):
    """The target of every `url(...)` in `value`, found in one pass from left to right (no regular expression, so a long run
    of `url(` cannot make it slow). ValueError when a `url(` does not close."""
    # Lower-case the ASCII letters only: str.lower() turns U+0130 into two characters, which would move every position
    # after it so that the text read below no longer lines up with the text searched.
    low, at, found = value.translate(ASCII_LOWER), 0, []
    # Scan from left to right, one `url(` at a time, with no regular expression, so a long run of `url(` cannot make it slow.
    while True:
        # Find the next `url(` (searched in the ASCII-lowered copy so positions match `value`).
        at = low.find('url(', at)
        # None left: return what was found.
        if at < 0:
            # Return the targets.
            return found
        # Skip past the four characters of `url(`.
        at += 4
        # Skip spaces after the opening bracket.
        while at < len(value) and value[at].isspace():
            # Next character.
            at += 1
        # A quote starts a quoted target; otherwise the target is bare.
        quote = value[at] if at < len(value) and value[at] in '\'"' else ''
        # A quoted target.
        if quote:
            # Skip the quote.
            at += 1
            # Find the closing quote.
            end = value.find(quote, at)
            # No closing quote: the text is malformed, so signal the caller, which refuses.
            if end < 0:
                # Raise.
                raise ValueError('open quote')
            # The closing bracket must follow, after optional spaces.
            close = end + 1
            # Skip spaces.
            while close < len(value) and value[close].isspace():
                # Next character.
                close += 1
            # Not closed properly.
            if close >= len(value) or value[close] != ')':
                # Raise.
                raise ValueError('not closed')
            # A newline inside a quoted string ends it in CSS, so a renderer would read the rest differently from a naive scan: refuse.
            if any(c in value[at:end] for c in '\n\r\f'):
                raise ValueError('a string broken by a newline')   # CSS ends a string at a newline
            # Record the target between the quotes.
            found.append(value[at:end])
            # Continue after the bracket.
            at = close + 1
        else:
            # A bare target runs to the closing bracket.
            end = value.find(')', at)
            # Missing bracket.
            if end < 0:
                # Raise.
                raise ValueError('not closed')
            # Record it, without surrounding spaces.
            found.append(value[at:end].strip())
            # Continue after the bracket.
            at = end + 1


def broken_string(value):
    """True when a quoted string in the CSS text meets a line break before it closes (CSS ends the string there, so the
    text after it is read differently from how a scanner that looks for the next quote reads it). A backslash before the
    break continues the string, but escapes are refused earlier in style sheets; here they are simply treated as broken."""
    # Tracks the quote character we are inside, or '' when outside any string.
    quote = ''
    # Look at each character once.
    for c in value:
        # Inside a string.
        if quote:
            # The closing quote.
            if c == quote:
                # Leave the string.
                quote = ''
            # A line break before the string closes.
            elif c in '\n\r\f':
                # Broken: report it.
                return True
        # A quote opens a string.
        elif c in '\'"':
            # Remember which quote.
            quote = c
    # No broken string found.
    return False


def check_references(value, where=''):
    """PictureRefused for any `url(...)` that is not `url(#fragment)`, for `javascript:` and for CSS that loads something."""
    # Refuse an over-long value before doing any heavy work.
    if len(value) > MAX_VALUE_CHARS:
        # Refuse it.
        raise refused_limit('one of its values is far too long')
    # Check the time limit.
    tick()
    # Lower-case a copy for case-blind searches (CSS keywords are not case sensitive).
    low = value.lower()
    # Script-like addresses are refused wherever they appear.
    if 'javascript:' in low or 'vbscript:' in low:
        # Refuse.
        raise refused_script('a javascript: address')
    # CSS that imports another style sheet or a font from elsewhere is refused.
    for needle in ('@import', '@font-face'):
        # Found one.
        if needle in low:
            # Refuse.
            raise refused_reference(needle)
    # Other dangerous CSS features (see CSS_REFUSED).
    for needle, what in CSS_REFUSED:
        # Found one.
        if needle in low:
            # Refuse, with its plain-English name.
            raise refused_script(what)
    # A quoted string split by a line break is refused (see `broken_string`).
    if broken_string(value):
        # Refuse.
        raise refused_reference('a quoted string broken by a new line')
    try:
        # Find every url(...) in the value.
        targets = url_targets(value)
    # A url( that did not close.
    except ValueError:
        raise refused_reference('url(...)') from None   # a url( that did not close
    # Check each target.
    for target in targets:
        # Only a link to a part inside the same file (`#name`) is allowed.
        if not target.strip().startswith('#'):
            # Refuse the outside address.
            raise refused_reference(target.strip())


# Finds an @keyframes rule, with or without a vendor prefix such as -webkit-.
KEYFRAMES = re.compile(r'@(?:-\w+-)?keyframes\b')
# Matches one brace, used to find the end of a rule.
BRACES = re.compile(r'[{}]')


def strip_comments(text):
    """`text` without /* ... */ comments, in one pass (an unclosed comment runs to the end, as CSS reads it)."""
    # `parts` collects the text between comments; `at` is the search start.
    parts, at = [], 0
    # Loop over each comment.
    while True:
        # Find the next comment start.
        start = text.find('/*', at)
        # None left.
        if start < 0:
            # Keep the rest of the text.
            parts.append(text[at:])
            # Join and return.
            return ''.join(parts)
        # Keep the text before the comment.
        parts.append(text[at:start])
        # Find its end.
        end = text.find('*/', start + 2)
        # An unclosed comment runs to the end, as CSS reads it.
        if end < 0:
            # Drop the rest and return.
            return ''.join(parts)
        # Continue after the comment.
        at = end + 2


def strip_keyframes(text, notes):
    """`text` with every @keyframes block (any vendor prefix) removed with its braces, in one pass."""
    # `parts` collects text outside keyframes rules; `at` is the search start.
    parts, at = [], 0
    # Loop over each rule.
    while True:
        # Find the next @keyframes.
        found = KEYFRAMES.search(text, at)
        # None left.
        if not found:
            # Keep the rest.
            parts.append(text[at:])
            # Join and return.
            return ''.join(parts)
        # Check the time limit once per rule found.
        tick()
        # Keep the text before the rule.
        parts.append(text[at:found.start()])
        # Record that animation was removed, so the person is told.
        notes.add('animation')
        # The rule's body starts at the next opening brace.
        open_at = text.find('{', found.end())
        # No brace: drop the rest, since a rule that never opens is broken.
        if open_at < 0:
            # Return what was kept.
            return ''.join(parts)
        # `depth` counts open braces; `at` will be the position after the matching close.
        depth, at = 0, open_at
        # Walk through each brace after the opening one.
        for brace in BRACES.finditer(text, open_at):
            # Count up for { and down for }.
            depth += 1 if brace.group() == '{' else -1
            # Back to zero: the rule has ended.
            if depth == 0:
                # Continue after it.
                at = brace.end()
                # Done with this rule.
                break
        else:
            # The braces never balanced: drop the rest.
            return ''.join(parts)


def clean_css(text, notes):
    """`text` of a style sheet or a `style` attribute with animation taken out; PictureRefused when it loads anything.
    The text is checked before and AFTER every removal, because taking a block out can join the pieces on either side of it
    into something new (`u@keyframes k{}rl(...)`); what is left must also hold no @keyframes again."""
    # Refuse a huge style sheet before any work.
    if len(text) > MAX_VALUE_CHARS:
        # Refuse.
        raise refused_limit('a style sheet in it is far too long')
    # Backslash escapes (like u\72l for url) would let a name hide from the checks, so they are refused.
    if '\\' in text:
        # Refuse.
        raise refused_script('CSS written with escape characters, which the app cannot check')
    # Remove comments first, because a comment can split a word the checks look for.
    text = strip_comments(text)
    # First check, on the text with the comments removed.
    check_references(text, 'css')
    # Remove animation rules.
    text = strip_keyframes(text, notes)
    # Second check: removal can join the text on either side of the removed block into something new, so the result is checked again.
    check_references(text, 'css')
    # The joined text must hold no @keyframes any more.
    if KEYFRAMES.search(text):
        # Refuse.
        raise refused_script('CSS that builds its own animation from pieces, which the app cannot check')
    # Remove animation and transition properties (and their vendor-prefixed forms) with a regular expression; the lambda records the removal in `notes` and returns '' to delete the match (`notes.add` returns None, so `or ''` gives the empty string).
    cleaned = re.sub(r'(?<![\w-])(?:-\w+-)?(?:animation|transition)[\w-]*\s*:[^;}]*;?', lambda m: (notes.add('animation') or ''),
                     text, flags=re.I)
    # The cleaned text differs only if something was removed; check it again.
    if cleaned != text:
        # Third check, on the final text.
        check_references(cleaned, 'css')
        # Still no @keyframes.
        if KEYFRAMES.search(cleaned):
            # Refuse.
            raise refused_script('CSS that builds its own animation from pieces, which the app cannot check')
    # Return the cleaned CSS.
    return cleaned


def data_picture(value):
    """The size check of an embedded `data:` picture: PictureRefused unless it is a PNG or JPEG of at most 20 million
    pixels. Returns (the length of its base64 text, its pixels). Only the first part is decoded (the header is all that
    is read)."""
    # Match `data:image/png;base64,...` or jpeg/jpg; re.S lets '.' match newlines inside the data, re.I ignores case.
    match = re.fullmatch(r'data:image/(png|jpeg|jpg);base64,(.*)', value.strip(), re.S | re.I)
    # Not a supported `data:` picture.
    if not match:
        # Not a `data:` address at all: it is a reference to something else.
        if not value.strip().lower().startswith('data:'):
            # Refuse it as an outside reference.
            raise refused_reference(value.strip())
        # A `data:` address that is not a PNG or JPEG: refuse.
        raise refused_embedded(value.strip()[:40] + ('...' if len(value.strip()) > 40 else ''))
    # Remove white space inside the base64 text.
    body = re.sub(r'\s+', '', match.group(2))
    # Only the first part is decoded: 1,398,100 base64 characters is about 1 MiB, rounded down to a multiple of 4. The PNG and JPEG headers are at the start, so the size can be read without decoding a big picture.
    head = body[:1_398_100 // 4 * 4]
    try:
        # Decode strictly: add '=' padding if the cut left the text short (the arithmetic gives the number of missing characters), and validate=True rejects characters outside the base64 alphabet.
        raw = base64.b64decode(head + '=' * (-len(head) % 4), validate=True)
    # Not valid base64: the picture is damaged.
    except (binascii.Error, ValueError):
        # Report the standard message.
        raise PictureRefused(image_rules.DAMAGED) from None
    # Imported here, not at the top, to avoid a circular import between the picture modules.
    import chapter_pictures
    try:
        # A PNG signature and a claimed PNG: read the size from the header.
        if raw[:8] == chapter_pictures.PNG_SIGNATURE and match.group(1).lower() == 'png':
            # Read the size.
            size = chapter_pictures.png_info(raw)
        # A JPEG start and a claimed JPEG: read the size.
        elif raw[:3] == b'\xff\xd8\xff' and match.group(1).lower() in ('jpeg', 'jpg'):
            # Read the size.
            size = chapter_pictures.jpeg_info(raw)
        else:
            # The bytes do not match the type the address claimed: refuse.
            raise refused_embedded(value.strip()[:40])
    # A refusal raised by the readers: pass it on.
    except PictureRefused:
        # Re-raise.
        raise
    # A ValueError from the readers means a broken header.
    except ValueError:
        # Report as damaged.
        raise PictureRefused(image_rules.DAMAGED) from None
    # A side or pixel count over the limits: refuse.
    if size['width'] > image_rules.MAX_SIDE or size['height'] > image_rules.MAX_SIDE or size['width'] * size['height'] > MAX_EMBEDDED_PIXELS:
        # Refuse with the size, so the person knows why.
        raise refused_limit(f'a picture inside it is {size["width"]} by {size["height"]} pixels, and the largest the app '
                            f'reads inside an SVG is {MAX_EMBEDDED_PIXELS // 1_000_000} million pixels')
    # Return the length of the base64 text and the pixel count, so the caller can add them up.
    return len(body), size['width'] * size['height']


# Reads every number in a text (for example the values of an attribute), including signs, decimals and exponents. Output: list of floats.
def number_list(value):
    # Find them with a regular expression and convert each to a float.
    return [float(x) for x in re.findall(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', value)]


# ---------------------------------------------------------------- cleaning
def clean_tree(root):
    """(root Node cleaned in place, notes). PictureRefused as the module text says."""
    # The set of notes about what was left out; the caller turns them into plain lines.
    notes = set()
    embedded = [0, 0]   # base64 characters, decoded pixels (all embedded pictures together)
    # Map of id to the nodes that carry it, for `limit_use`.
    ids = {}
    # Map from a node (by its id()) to its embedded pixel count.
    pixels = {}
    sheets = []         # the url(#...) targets named in style sheets
    # Counter of nodes visited, to check the time limit every 256 nodes.
    seen = [0]

    # Walks one node and its children. Returns the cleaned node, or None when the node is dropped. Refusals are raised as PictureRefused.
    def walk(node):
        # Count the node.
        seen[0] += 1
        # Every 256 nodes, check the time limit.
        if seen[0] % 256 == 0:
            # Check it.
            tick()
        # Split the name into namespace and local name.
        namespace, name = local(node.name)
        # Elements from other namespaces (editor data, for example) and `metadata` are not drawn, so they are dropped.
        if namespace not in ('', SVG_NS) or name in DROPPED_QUIETLY:
            return None   # metadata, editor data and other-namespace parts are not drawn
        # A forbidden element is refused, with its description.
        if name in REFUSED_ELEMENTS:
            # Refuse.
            raise refused_script(REFUSED_ELEMENTS[name])
        # Animation elements are removed.
        if name in ANIMATION:
            # But an animation that sets a link address (attributeName href) is refused, because it could point the picture at a file.
            for key, value in node.attributes.items():
                # Look at each of its attributes.
                if local(key)[1] == 'attributeName' and value.strip().lower() in ('href', 'xlink:href'):
                    # Refuse.
                    raise refused_reference('an animation that sets a link address')
            # Note it and drop the element.
            notes.add('animation')
            # Drop.
            return None
        # Elements outside the allow list are dropped, but first look inside them (a part that is not drawn may still hold something that must be refused, not hidden).
        if name not in ALLOWED:
            refuse_inside(node)   # a part that is not drawn may still hold something that must be refused, not hidden
            # Note which element was removed.
            notes.add('removed:' + name)
            # Drop.
            return None
        # Build the kept attributes here, not in place.
        attributes = {}
        # Look at each attribute.
        for key, value in node.attributes.items():
            # Split its name.
            space, short = local(key)
            # Names starting with "on" are event handlers (onclick, onload): refuse.
            if short.lower().startswith('on') and space in ('', SVG_NS):
                # Refuse.
                raise refused_script(f'an event handler ({short})')
            # `href` is an address: `reference` decides whether to keep it.
            if short == 'href' and space in ('', XLINK_NS):
                # Handle it.
                reference(node, name, value, attributes)
                # Done with this attribute.
                continue
            # Attributes from other namespaces (inkscape: and so on) are dropped without comment.
            if space not in ('', XML_NS):
                # Drop.
                continue
            # xml:id, xml:href, xml:base and the rest are not kept: only xml:space and xml:lang.
            if space == XML_NS and short not in ('space', 'lang'):
                continue   # xml:id, xml:href, xml:base and the rest are not kept: only xml:space and xml:lang
            # `style` is cleaned as CSS and then checked.
            if key == 'style':
                # Clean the CSS.
                value = clean_css(value, notes)
                # Check for outside references.
                check_references(value)
            # Any other name must be on the allow list, else it is dropped.
            elif short not in ATTRIBUTES:
                # Drop.
                continue
            else:
                # The attribute is allowed: check its value for references.
                check_references(value)
            # A blur this large would keep the renderer busy: refuse.
            if short in ('stdDeviation',) and name == 'feGaussianBlur' and any(abs(n) > MAX_BLUR for n in number_list(value)):
                # Refuse.
                raise refused_limit(f'it blurs by more than {int(MAX_BLUR)}')
            # The same for a morphology radius.
            if short == 'radius' and name == 'feMorphology' and any(abs(n) > MAX_BLUR for n in number_list(value)):
                # Refuse.
                raise refused_limit(f'it uses a filter radius over {int(MAX_BLUR)}')
            # Keep the attribute (with the `xml:` prefix restored for xml:space and xml:lang).
            attributes['xml:' + short if space == XML_NS else short] = value
        # The outer svg element: check its size.
        if name == 'svg':
            # Check.
            check_size(attributes)
        # A <style> element: clean its CSS.
        if name == 'style':
            # Clean the text.
            node.text = clean_css(node.text, notes)
            # Remember the targets it names, for the budget check.
            sheets.extend(url_targets(node.text))
            # Its children are not kept: a style element holds only text.
            node.children = []
            # A style element of another type than CSS is dropped.
            if attributes.get('type', 'text/css') not in ('', 'text/css'):
                # Drop.
                return None
        # Store the cleaned attributes.
        node.attributes = attributes
        # Remember elements by id, for the use and reference budget.
        if 'id' in attributes:
            # Add it.
            ids.setdefault(attributes['id'].strip(), []).append(node)
        # Walk the children and keep those that survive.
        kept = []
        # Each child.
        for child in node.children:
            # Clean it.
            done = walk(child)
            # Did the child survive cleaning?
            if done is not None:
                # Yes: keep it.
                kept.append(done)
            # Otherwise the child was dropped; check whether text followed it.
            elif child.tail:
                # It was dropped, but text followed it, which must not be lost. Is there a kept child before it?
                if kept:
                    # Yes: add the text to that child's tail.
                    kept[-1].tail += child.tail
                else:
                    # No kept child before it: add the text to this element's own text.
                    node.text += child.tail
        # Replace the children with the survivors.
        node.children = kept
        # Return this node as kept.
        return node

    # Checks the parts of a dropped element for anything that must be refused. Uses a list instead of recursion, so a deep part cannot overflow the stack.
    def refuse_inside(node):
        # Start with the element's children.
        stack = list(node.children)
        # Check each descendant.
        while stack:
            # Pop one.
            below = stack.pop()
            # Its name.
            namespace, inner = local(below.name)
            # A forbidden element in an SVG-namespace part that is being dropped: refuse instead of hiding it.
            if namespace in ('', SVG_NS) and inner in REFUSED_ELEMENTS:
                # Refuse.
                raise refused_script(REFUSED_ELEMENTS[inner])
            # Look at its children too.
            stack.extend(below.children)

    # Decides what to do with an address in `href` on one element: refuse outside addresses, drop link addresses, keep `data:` pictures and `#id` references.
    def reference(node, name, value, attributes):
        # The address, without surrounding spaces.
        value = value.strip()
        # A script address: refuse.
        if 'javascript:' in value.lower() or 'vbscript:' in value.lower():
            # Refuse.
            raise refused_script('a javascript: address')
        # A link draws nothing, so its address is removed and noted.
        if name == 'a':
            notes.add('links')           # a link draws nothing: its address is removed and listed
            # Do not keep the attribute.
            return
        # An image must be a built-in PNG or JPEG.
        if name == 'image':
            # Check its size and get its sizes.
            length, count = data_picture(value)
            # Add to the totals.
            embedded[0] += length
            # Add the pixels.
            embedded[1] += count
            # Over 20 million base64 characters in total: refuse.
            if embedded[0] > MAX_EMBEDDED_BASE64:
                # Refuse.
                raise refused_limit('the pictures inside it add up to more than 20 MB')
            # Over the total pixel limit: refuse.
            if embedded[1] > MAX_EMBEDDED_TOTAL_PIXELS:
                # Refuse, with the number.
                raise refused_limit('the pictures inside it add up to more than '
                                    f'{MAX_EMBEDDED_TOTAL_PIXELS // 1_000_000} million pixels')
            # Remember the pixels for this node (by id()), used in `limit_use` to count repeated drawing.
            pixels[id(node)] = count
            # Keep the href.
            attributes['href'] = value
            # Done.
            return
        # A same-file reference (#name) on an element that may use one is kept.
        if value.startswith('#') and len(value) > 1 and name in ('use', 'textPath', 'pattern', 'linearGradient',
                                                                 'radialGradient', 'feImage', 'mpath'):
            # Keep the href.
            attributes['href'] = value
            # Done.
            return
        # NOTE: a second test for a script address. It can never fire, because the same test at the top of this function has already raised.
        if 'javascript:' in value.lower():
            # Refuse.
            raise refused_script('a javascript: address')
        # Any other address is refused: a file or a web address.
        raise refused_reference(value)

    # Start the walk from the root.
    top = walk(root)
    # The root must exist and be an svg element.
    if top is None or local(root.name)[1] != 'svg':
        # Otherwise the file is damaged.
        raise PictureRefused(image_rules.DAMAGED)
    # Check the work budget for repeated parts.
    limit_use(top, ids, pixels, sheets)
    # Return the cleaned root and the notes.
    return top, notes


def check_size(attributes):
    """Refuse a width, height or viewBox that is absurdly large or small (the renderer cannot make a picture of it)."""
    # Each of width and height.
    for key in ('width', 'height'):
        # Too large: refuse.
        if any(abs(n) > MAX_SIZE_NUMBER for n in number_list(attributes.get(key, ''))):
            # Refuse.
            raise refused_limit('its size is far too large')
    # The viewBox numbers.
    numbers = number_list(attributes.get('viewBox', ''))
    # A huge number, or NaN (n != n is true only for NaN): refuse.
    if any(abs(n) > MAX_VIEWBOX_NUMBER or n != n for n in numbers):
        # Refuse.
        raise refused_limit('its view box is far too large')
    # A viewBox width or height that is non-zero but tiny would make the scale huge: refuse.
    if len(numbers) == 4 and any(0 < abs(n) < MIN_VIEWBOX_SIDE for n in numbers[2:]):
        # Refuse.
        raise refused_limit('its view box is far too small')


REFERENCE = re.compile(r'url\(\s*[\'"]?\s*#([^\'")]*)', re.I)   # CoreSVG honours URL(#g) too


# Elements a style sheet may not apply to many parts at once.
SHEET_REFUSED = ('mask', 'clipPath', 'filter', 'pattern', 'marker')


def limit_use(top, ids, pixels=None, sheets=()):
    """One work budget for everything that makes the renderer draw a part again: `use`, and references to a mask, pattern,
    clip path, marker, filter, gradient or `feImage` (by `href` or by `url(#...)` in an attribute or a `style`), and the
    pictures inside it. Refuses chains deeper than 16, more than 10,000 drawn parts (the "billion laughs" of SVG, in any of
    those forms and mixed) and more than 150 million embedded pixels drawn, and loops. Each part is measured once, so a bomb
    is refused without being expanded. A style sheet that names `url(#x)` may apply it to every element, so it counts once
    for each."""
    # Missing sizes are treated as empty.
    pixels = pixels or {}
    # `memo` caches the measure of each node; `active` holds the nodes on the current path, to find loops.
    memo, active = {}, set()
    # `count` counts visits for the time check.
    count = [0]

    # Finds the nodes that a node refers to (by href or url(#id)).
    def targets(node):
        # Collect names.
        found = []
        # Each attribute.
        for key, value in node.attributes.items():
            # An href to the same file.
            if key == 'href':
                # Take the id after '#'.
                if value.strip().startswith('#'):
                    # Other attributes: look for url(#...) references, but only when `url` appears at all.
                    found.append(value.strip()[1:].strip())
            elif 'url' in value.lower():   # (REFERENCE is case-blind; this only skips values with no url at all)
                # Extract the ids.
                found.extend(m.strip() for m in REFERENCE.findall(value))
        # Look the ids up; unknown ids give nothing.
        return [n for name in found for n in ids.get(name, ())]

    # Measures one node: (size, depth, drawn pixels). Raises PictureRefused for a loop or a limit.
    def measure(node):
        # The node's identity, used as a dictionary key.
        key = id(node)
        # Already measured.
        if key in memo:
            # Use the answer.
            return memo[key]
        # It is on the current path: a loop, refused.
        if key in active:
            # Refuse.
            raise refused_limit('a repeated part (use, mask, pattern or the like) refers back to itself')
        # Count the visit.
        count[0] += 1
        # Every 256 visits, check the time limit.
        if count[0] % 256 == 0:
            # Check.
            tick()
        # Mark it as on the path.
        active.add(key)
        # Start with its own size 1, depth 0 and its own embedded pixels.
        size, depth, drawn = 1, 0, pixels.get(key, 0)
        # Add what it refers to; the depth grows by one for each reference.
        for target in targets(node):
            # Measure the target.
            target_size, target_depth, target_drawn = measure(target)
            # Combine.
            size, depth, drawn = size + target_size, max(depth, 1 + target_depth), drawn + target_drawn
        # Add its children (depth does not grow for a child).
        for child in node.children:
            # Measure the child.
            child_size, child_depth, child_drawn = measure(child)
            # Combine.
            size, depth, drawn = size + child_size, max(depth, child_depth), drawn + child_drawn
        # Leave the path.
        active.discard(key)
        # Too deep a chain.
        if depth > MAX_USE_DEPTH:
            # Refuse.
            raise refused_limit('its repeated parts (use, mask, pattern and the like) are nested more than 16 deep')
        # Too many copies.
        if size > MAX_DRAWN_COPIES:
            # Refuse.
            raise refused_limit('its repeated parts (use, mask, pattern and the like) would draw more than 10,000 copies')
        # Too many pixels drawn repeatedly.
        if drawn > MAX_DRAWN_PIXELS:
            # Refuse.
            raise refused_limit('its repeated parts would draw its built-in pictures too many times')
        # Remember the result.
        memo[key] = (size, depth, drawn)
        # Return it.
        return memo[key]

    try:
        # Measure the whole picture.
        total = measure(top)
        # The extra work that style sheets might cause.
        everywhere = 0
        # Each `url(#...)` named in a style sheet.
        for name in sheets:
            # A reference to a part inside the file.
            if name.strip().startswith('#'):
                # Each part with that id.
                for target in ids.get(name.strip()[1:].strip(), ()):
                    # Simplest safe choice: a style sheet may not name a mask, clip path, filter, pattern or marker at all
                    # (a class can reach any number of elements, nested, and the sheet cannot be counted per element), so
                    # it is refused. Gradients and the like are still let through and counted once for each.
                    if local(target.name)[1] in SHEET_REFUSED:
                        # Refuse.
                        raise refused_limit('a style sheet in it applies a mask, clip path, filter, pattern or marker; '
                                            'set it on the parts themselves instead')
                    # Add its size once for each element the sheet might reach.
                    everywhere += measure(target)[0]
        # Compare against ten times the normal limit (MAX_DRAWN_COPIES * 100).
        if everywhere and total[0] * (1 + everywhere) > MAX_DRAWN_COPIES * 100:
            # Refuse.
            raise refused_limit('a style sheet in it applies a mask, pattern or the like to too much')
    # Deep recursion is also a refusal, not a crash.
    except RecursionError:
        # Turn it into the standard refusal.
        raise refused_limit('its repeated parts are nested too deeply') from None


# Escapes text for writing into XML: & < > always, and the double quote too when it is in an attribute value (quote=True). Input: text. Output: escaped text.
def escape(text, quote=False):
    # Replace the three characters that mean something in XML text.
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    # In an attribute value, also the double quote.
    return text.replace('"', '&quot;') if quote else text


# Writes one node and its children as XML text onto the list `out`. Input: node, list, depth (0 for the root). Recursion is bounded by MAX_DEPTH. Output: nothing (appends to `out`).
def write(node, out, depth=0):
    # The local name, without the namespace.
    name = local(node.name)[1]
    # Attribute text. `href` is written back as xlink:href (older viewers need it), and a stored xmlns is skipped because it is written once on the root.
    attributes = ''.join(f' {"xlink:href" if key == "href" else key}="{escape(value, True)}"'
                         for key, value in node.attributes.items() if key != 'xmlns')
    # The root gets the SVG and xlink namespace declarations.
    if depth == 0:
        # Add them.
        attributes = f' xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}"' + attributes
    # Start of the tag.
    out.append(f'<{name}{attributes}')
    # No content: a short self-closing tag.
    if not node.children and not node.text:
        # Add it.
        out.append('/>')
        # Done.
        return
    # Close the start tag.
    out.append('>')
    # The element's own text.
    out.append(escape(node.text))
    # Each child.
    for child in node.children:
        # Write it.
        write(child, out, depth + 1)
        # Text after the child.
        out.append(escape(child.tail))
    # The closing tag.
    out.append(f'</{name}>')


def clean_bytes(data):
    """(cleaned SVG bytes, [plain note lines]) for the bytes of an SVG file. PictureRefused when it must not be drawn."""
    # Too big to read at all: refuse before parsing.
    if len(data) > image_rules.MAX_SVG_BYTES:
        # Refuse.
        raise PictureRefused(image_rules.file_too_big(len(data), image_rules.MAX_SVG_BYTES))
    # Start the time limit for this thread.
    _clock.deadline = time.monotonic() + CLEAN_SECONDS
    try:
        # Parse the bytes into a tree.
        root = parse(data)
        # Clean the tree and return the bytes and the note lines.
        return _clean_parsed(root)
    finally:
        # Always clear the limit, even after an error, so it cannot leak into another call.
        _clock.deadline = None


# Cleans a parsed tree and writes it out. Input: the root Node. Output: (cleaned SVG bytes, list of plain note lines). Raises PictureRefused when the document must not be drawn.
def _clean_parsed(root):
    # The root must be an svg element in the SVG namespace (or none).
    if local(root.name)[1] != 'svg' or local(root.name)[0] not in ('', SVG_NS):
        # Otherwise the file is damaged.
        raise PictureRefused(image_rules.DAMAGED)
    # Clean the tree.
    top, found = clean_tree(root)
    # Output starts with the XML declaration.
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n']
    # Write the tree.
    write(top, out)
    # The notes to show.
    lines = []
    # Animation was removed.
    if 'animation' in found:
        # Say so.
        lines.append('Animation in this SVG is not kept; the picture shows its starting state.')
    # Links were removed.
    if 'links' in found:
        # Say so.
        lines.append('Links in this SVG are not kept (a link draws nothing).')
    # The names of elements that were dropped, sorted so the message is stable.
    removed = sorted(x[len('removed:'):] for x in found if x.startswith('removed:'))
    # Were any dropped?
    if removed:
        # Say so, listing at most eight names.
        lines.append('Parts of this SVG that the app does not draw were left out (' + ', '.join(removed[:8]) + ').')
    # Return the bytes and the notes.
    return ''.join(out).encode('utf-8'), lines


def clean_file(path, folder):
    """Clean the SVG file `path` into `folder/clean.svg` (made empty if it does not exist). Returns {'path', 'notes'}.
    The cleaned copy sits alone in its folder, so a renderer that read files beside it would find nothing."""
    # Make sure the object is a Path.
    folder = Path(folder)
    # Make the folder if it does not exist.
    folder.mkdir(parents=True, exist_ok=True)
    # The folder must be empty, so the renderer could never read another file beside the cleaned copy.
    if any(folder.iterdir()):
        # Refuse otherwise (a programming error, not the person's fault).
        raise ValueError('The folder for the cleaned SVG must be empty.')
    try:
        # Read the file.
        data = Path(path).read_bytes()
    # The file cannot be read: refuse with a plain message.
    except OSError:
        # Report that.
        raise PictureRefused(refuse_text('The picture file could not be read.')) from None
    try:
        # Clean the bytes.
        cleaned, notes = clean_bytes(data)
    # A refusal: pass it on.
    except PictureRefused:
        # Re-raise.
        raise
    # Any other failure while cleaning means a damaged picture.
    except (ValueError, LookupError, RecursionError, MemoryError):
        # Report the standard message.
        raise PictureRefused(image_rules.DAMAGED) from None
    # The cleaned copy is always named clean.svg.
    target = folder / 'clean.svg'
    # Write it.
    target.write_bytes(cleaned)
    # Return the path and the notes.
    return {'path': target, 'notes': notes}
