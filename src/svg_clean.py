# SVG pictures made safe: an allowlist, refusal of anything that reaches outside the file, animation removed (D-132).
# Copyright © 2026 MWBM Partners. All rights reserved.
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
import base64
import binascii
from pathlib import Path
import re
from xml.parsers import expat

import image_rules
from image_rules import PictureRefused, refuse_text

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'
XML_NS = 'http://www.w3.org/XML/1998/namespace'
MAX_ELEMENTS = 10_000
MAX_DEPTH = 64
MAX_EMBEDDED_PIXELS = 20_000_000       # each embedded picture
MAX_EMBEDDED_BASE64 = 20_000_000       # all embedded pictures together
MAX_USE_DEPTH = 16
MAX_DRAWN_COPIES = 10_000
MAX_BLUR = 100.0

SHAPES = {'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon'}
ALLOWED = SHAPES | {
    'svg', 'g', 'defs', 'symbol', 'use', 'title', 'desc', 'text', 'tspan', 'textPath', 'linearGradient', 'radialGradient',
    'stop', 'pattern', 'clipPath', 'mask', 'marker', 'filter', 'feBlend', 'feColorMatrix', 'feComponentTransfer', 'feFuncR',
    'feFuncG', 'feFuncB', 'feFuncA', 'feComposite', 'feFlood', 'feGaussianBlur', 'feMerge', 'feMergeNode', 'feOffset',
    'feMorphology', 'feImage', 'image', 'style', 'a'}
DROPPED_QUIETLY = {'metadata'}
ANIMATION = {'animate', 'set', 'animateTransform', 'animateMotion', 'animateColor', 'mpath'}
REFUSED_ELEMENTS = {'script': 'a script', 'foreignObject': 'embedded web content (foreignObject)',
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

CSS_REFUSED = (('expression(', 'a CSS expression'), ('behavior:', 'a CSS behaviour'), ('-moz-binding', 'a CSS binding'))


def refused_script(what):
    return PictureRefused(refuse_text(f'This SVG picture contains {what}, which the app does not accept. Save it as PNG '
                                      'and choose it again.'))


def refused_reference(reference):
    shown = ''.join(c if c.isprintable() and c not in '‮⁦⁧⁨⁩' else '?' for c in str(reference))[:80]
    return PictureRefused(refuse_text(f'This SVG picture uses another file or a web address ({shown}). The app does not '
                                      'open those, because they could reveal files on this Mac or reach the internet. Save '
                                      'the SVG with the picture built in, or as PNG, and choose it again.'))


def refused_embedded(shown):
    shown = ''.join(c if c.isprintable() else '?' for c in str(shown))[:60]
    return PictureRefused(refuse_text(f'This SVG picture has something built into it ({shown}) that is not a PNG or JPEG '
                                      'picture, or is not the kind it says. Only PNG and JPEG pictures may be built into '
                                      'an SVG. Save it as PNG and choose it again.'))


def refused_limit(what):
    return PictureRefused(refuse_text(f'This SVG picture is too complicated for the app: {what}. Save it as PNG and choose '
                                      'it again.'))


# ---------------------------------------------------------------- the tree
class Node:
    __slots__ = ('name', 'attributes', 'children', 'text', 'tail')

    def __init__(self, name, attributes):
        self.name, self.attributes, self.children, self.text, self.tail = name, attributes, [], '', ''


def local(name):
    """('namespace', 'local') of an expat name written as 'namespace local' (or just 'local')."""
    if ' ' in name:
        namespace, _, tail = name.rpartition(' ')
        return namespace, tail
    return '', name


def parse(data):
    """The document as a tree of Node, or PictureRefused. The reader refuses entity declarations, a DOCTYPE with an internal
    subset and processing instructions, and counts elements and depth as it reads."""
    parser = expat.ParserCreate(namespace_separator=' ')
    parser.buffer_text = True
    root, stack, count = [], [], [0]

    def refuse_entity(*_):
        raise refused_script('its own entity declarations')

    def refuse_doctype(name, system, public, subset):
        if subset:
            raise refused_script('its own declarations (entities)')

    def refuse_instruction(target, _data):
        raise refused_script(f'a processing instruction ({target})')

    def start(name, attributes):
        count[0] += 1
        if count[0] > MAX_ELEMENTS:
            raise refused_limit(f'it has more than {MAX_ELEMENTS} elements')
        if len(stack) >= MAX_DEPTH:
            raise refused_limit(f'its elements are nested more than {MAX_DEPTH} deep')
        node = Node(name, dict(attributes))
        (stack[-1].children if stack else root).append(node)
        stack.append(node)

    def end(_name):
        stack.pop()

    def text(content):
        if stack:
            holder = stack[-1]
            if holder.children:
                holder.children[-1].tail += content
            else:
                holder.text += content

    parser.EntityDeclHandler = refuse_entity
    parser.StartDoctypeDeclHandler = refuse_doctype
    parser.ProcessingInstructionHandler = refuse_instruction
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        parser.Parse(data, True)
    except expat.ExpatError:
        raise PictureRefused(image_rules.DAMAGED) from None
    if len(root) != 1:
        raise PictureRefused(image_rules.DAMAGED)
    return root[0]


# ---------------------------------------------------------------- what a value may say
URL = re.compile(r'url\(\s*(?P<quote>[\'"]?)(?P<target>.*?)(?P=quote)\s*\)', re.I | re.S)


def check_references(value, where=''):
    """PictureRefused for any `url(...)` that is not `url(#fragment)`, for `javascript:` and for CSS that loads something."""
    low = value.lower()
    if 'javascript:' in low or 'vbscript:' in low:
        raise refused_script('a javascript: address')
    for needle in ('@import', '@font-face'):
        if needle in low:
            raise refused_reference(needle)
    for needle, what in CSS_REFUSED:
        if needle in low:
            raise refused_script(what)
    for found in URL.finditer(value):
        if not found.group('target').strip().startswith('#'):
            raise refused_reference(found.group('target').strip())
    if len(URL.findall(value)) != len(re.findall(r'url\(', value, re.I)):
        raise refused_reference('url(...)')   # a url( that did not close


def clean_css(text, notes):
    """`text` of a style sheet or a `style` attribute with animation taken out; PictureRefused when it loads anything."""
    if '\\' in text:
        raise refused_script('CSS written with escape characters, which the app cannot check')
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    check_references(text, 'css')
    # @keyframes blocks (with any vendor prefix): removed with their braces.
    while True:
        found = re.search(r'@(?:-\w+-)?keyframes\b', text)
        if not found:
            break
        open_at = text.find('{', found.end())
        if open_at < 0:
            text = text[:found.start()]
            break
        depth, at = 0, open_at
        while at < len(text):
            depth += text[at] == '{'
            depth -= text[at] == '}'
            at += 1
            if depth == 0:
                break
        text = text[:found.start()] + text[at:]
        notes.add('animation')
    cleaned = re.sub(r'(?<![\w-])(?:-\w+-)?(?:animation|transition)[\w-]*\s*:[^;}]*;?', lambda m: (notes.add('animation') or ''),
                     text, flags=re.I)
    return cleaned


def data_picture(value):
    """The size check of an embedded `data:` picture: PictureRefused unless it is a PNG or JPEG of at most 20 million
    pixels. Returns the length of its base64 text. Only the first part is decoded (the header is all that is read)."""
    match = re.fullmatch(r'data:image/(png|jpeg|jpg);base64,(.*)', value.strip(), re.S | re.I)
    if not match:
        if not value.strip().lower().startswith('data:'):
            raise refused_reference(value.strip())
        raise refused_embedded(value.strip()[:40] + ('...' if len(value.strip()) > 40 else ''))
    body = re.sub(r'\s+', '', match.group(2))
    head = body[:1_398_100 // 4 * 4]
    try:
        raw = base64.b64decode(head + '=' * (-len(head) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise PictureRefused(image_rules.DAMAGED) from None
    import chapter_pictures
    try:
        if raw[:8] == chapter_pictures.PNG_SIGNATURE and match.group(1).lower() == 'png':
            size = chapter_pictures.png_info(raw)
        elif raw[:3] == b'\xff\xd8\xff' and match.group(1).lower() in ('jpeg', 'jpg'):
            size = chapter_pictures.jpeg_info(raw)
        else:
            raise refused_embedded(value.strip()[:40])
    except PictureRefused:
        raise
    except ValueError:
        raise PictureRefused(image_rules.DAMAGED) from None
    if size['width'] > image_rules.MAX_SIDE or size['height'] > image_rules.MAX_SIDE or size['width'] * size['height'] > MAX_EMBEDDED_PIXELS:
        raise refused_limit(f'a picture inside it is {size["width"]} by {size["height"]} pixels, and the largest the app '
                            f'reads inside an SVG is {MAX_EMBEDDED_PIXELS // 1_000_000} million pixels')
    return len(body)


def number_list(value):
    return [float(x) for x in re.findall(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?', value)]


# ---------------------------------------------------------------- cleaning
def clean_tree(root):
    """(root Node cleaned in place, notes). PictureRefused as the module text says."""
    notes = set()
    embedded = [0]
    ids = {}

    def walk(node):
        namespace, name = local(node.name)
        if namespace not in ('', SVG_NS) or name in DROPPED_QUIETLY:
            return None   # metadata, editor data and other-namespace parts are not drawn
        if name in REFUSED_ELEMENTS:
            raise refused_script(REFUSED_ELEMENTS[name])
        if name in ANIMATION:
            for key, value in node.attributes.items():
                if local(key)[1] == 'attributeName' and value.strip().lower() in ('href', 'xlink:href'):
                    raise refused_reference('an animation that sets a link address')
            notes.add('animation')
            return None
        if name not in ALLOWED:
            notes.add('removed:' + name)
            return None
        attributes = {}
        for key, value in node.attributes.items():
            space, short = local(key)
            if short.lower().startswith('on') and space in ('', SVG_NS):
                raise refused_script(f'an event handler ({short})')
            if short == 'href' and space in ('', XLINK_NS):
                reference(node, name, value, attributes)
                continue
            if space not in ('', XML_NS):
                continue
            if key == 'style':
                value = clean_css(value, notes)
                check_references(value)
            elif short not in ATTRIBUTES and not (space == XML_NS and short in ('space', 'lang')):
                continue
            else:
                check_references(value)
            if short in ('stdDeviation',) and name == 'feGaussianBlur' and any(abs(n) > MAX_BLUR for n in number_list(value)):
                raise refused_limit(f'it blurs by more than {int(MAX_BLUR)}')
            if short == 'radius' and name == 'feMorphology' and any(abs(n) > MAX_BLUR for n in number_list(value)):
                raise refused_limit(f'it uses a filter radius over {int(MAX_BLUR)}')
            attributes['xml:' + short if space == XML_NS else short] = value
        if name == 'style':
            node.text = clean_css(node.text, notes)
            node.children = []
            if attributes.get('type', 'text/css') not in ('', 'text/css'):
                return None
        node.attributes = attributes
        if 'id' in attributes:
            ids[attributes['id']] = node
        kept = []
        for child in node.children:
            done = walk(child)
            if done is not None:
                kept.append(done)
            elif child.tail:
                if kept:
                    kept[-1].tail += child.tail
                else:
                    node.text += child.tail
        node.children = kept
        return node

    def reference(node, name, value, attributes):
        value = value.strip()
        if 'javascript:' in value.lower() or 'vbscript:' in value.lower():
            raise refused_script('a javascript: address')
        if name == 'a':
            notes.add('links')           # a link draws nothing: its address is removed and listed
            return
        if name == 'image':
            embedded[0] += data_picture(value)
            if embedded[0] > MAX_EMBEDDED_BASE64:
                raise refused_limit('the pictures inside it add up to more than 20 MB')
            attributes['href'] = value
            return
        if value.startswith('#') and len(value) > 1 and name in ('use', 'textPath', 'pattern', 'linearGradient',
                                                                 'radialGradient', 'feImage', 'mpath'):
            attributes['href'] = value
            return
        if 'javascript:' in value.lower():
            raise refused_script('a javascript: address')
        raise refused_reference(value)

    top = walk(root)
    if top is None or local(root.name)[1] != 'svg':
        raise PictureRefused(image_rules.DAMAGED)
    limit_use(top, ids)
    return top, notes


def limit_use(top, ids):
    """Refuse `use` chains deeper than 16, more than 10,000 drawn copies (the "billion laughs" of SVG) and loops. Each part
    is measured once, so a bomb is refused without being expanded."""
    memo, active = {}, set()

    def measure(node):
        key = id(node)
        if key in memo:
            return memo[key]
        if key in active:
            raise refused_limit('a repeated part (use) refers back to itself')
        active.add(key)
        size, depth = 1, 0
        if local(node.name)[1] == 'use':
            target = ids.get(node.attributes.get('href', '')[1:])
            if target is not None:
                target_size, target_depth = measure(target)
                size, depth = size + target_size, 1 + target_depth
        for child in node.children:
            child_size, child_depth = measure(child)
            size, depth = size + child_size, max(depth, child_depth)
        active.discard(key)
        if depth > MAX_USE_DEPTH:
            raise refused_limit('its repeated parts (use) are nested more than 16 deep')
        if size > MAX_DRAWN_COPIES:
            raise refused_limit('its repeated parts (use) would draw more than 10,000 copies')
        memo[key] = (size, depth)
        return memo[key]

    try:
        measure(top)
    except RecursionError:
        raise refused_limit('its repeated parts (use) are nested too deeply') from None


def escape(text, quote=False):
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return text.replace('"', '&quot;') if quote else text


def write(node, out, depth=0):
    name = local(node.name)[1]
    attributes = ''.join(f' {"xlink:href" if key == "href" else key}="{escape(value, True)}"'
                         for key, value in node.attributes.items() if key != 'xmlns')
    if depth == 0:
        attributes = f' xmlns="{SVG_NS}" xmlns:xlink="{XLINK_NS}"' + attributes
    out.append(f'<{name}{attributes}')
    if not node.children and not node.text:
        out.append('/>')
        return
    out.append('>')
    out.append(escape(node.text))
    for child in node.children:
        write(child, out, depth + 1)
        out.append(escape(child.tail))
    out.append(f'</{name}>')


def clean_bytes(data):
    """(cleaned SVG bytes, [plain note lines]) for the bytes of an SVG file. PictureRefused when it must not be drawn."""
    if len(data) > image_rules.MAX_SVG_BYTES:
        raise PictureRefused(image_rules.file_too_big(len(data), image_rules.MAX_SVG_BYTES))
    root = parse(data)
    if local(root.name)[1] != 'svg' or local(root.name)[0] not in ('', SVG_NS):
        raise PictureRefused(image_rules.DAMAGED)
    top, found = clean_tree(root)
    out = ['<?xml version="1.0" encoding="UTF-8"?>\n']
    write(top, out)
    lines = []
    if 'animation' in found:
        lines.append('Animation in this SVG is not kept; the picture shows its starting state.')
    if 'links' in found:
        lines.append('Links in this SVG are not kept (a link draws nothing).')
    removed = sorted(x[len('removed:'):] for x in found if x.startswith('removed:'))
    if removed:
        lines.append('Parts of this SVG that the app does not draw were left out (' + ', '.join(removed[:8]) + ').')
    return ''.join(out).encode('utf-8'), lines


def clean_file(path, folder):
    """Clean the SVG file `path` into `folder/clean.svg` (made empty if it does not exist). Returns {'path', 'notes'}.
    The cleaned copy sits alone in its folder, so a renderer that read files beside it would find nothing."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError('The folder for the cleaned SVG must be empty.')
    try:
        data = Path(path).read_bytes()
    except OSError:
        raise PictureRefused(refuse_text('The picture file could not be read.')) from None
    cleaned, notes = clean_bytes(data)
    target = folder / 'clean.svg'
    target.write_bytes(cleaned)
    return {'path': target, 'notes': notes}
