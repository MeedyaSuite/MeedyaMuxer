#!/usr/bin/env python3
# Checks that the .meedyameta JSON Schema and the shared test vectors agree with each other.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Check docs/specs/meedyameta.schema.json against tests/vectors/meedyameta/index.json.

Why this exists: the schema and the vectors are the shared ground for every MeedyaSuite reader (D-252). If they
disagree, every reader built against them inherits the disagreement. This check is NOT the reader: it applies the
strict JSON rules of spec section 3 and the schema (a small validator for the JSON Schema keywords the schema uses,
because the worker's Python has no third-party packages), and checks that

  * every case marked schemaValid true passes the schema, and every case marked false fails it;
  * every refuse-file case whose reason is a parsing reason (bom, bad-utf8, duplicate-key, non-finite-number,
    fraction-number, integer-too-large, too-deep, bad-json) is refused by the strict parse for that reason;
  * every valid case parses, and each of its inline assets has a key equal to the SHA-256 of its decoded bytes,
    a `bytes` member equal to their length, and data made only of the base64 alphabet in the raw file.

Python 3.9 standard library only. Usage: /usr/bin/python3 tools/check_meedyameta_vectors.py   (exit 0 when all agree)
"""
# Standard-library imports only (the worker's /usr/bin/python3 has no third-party packages).
# base64 decodes the inline asset data so its length and SHA-256 can be checked
# (https://docs.python.org/3/library/base64.html).
import base64
# hashlib.sha256 computes the digest that must equal an asset's key (https://docs.python.org/3/library/hashlib.html).
import hashlib
# json does the actual parsing; the hooks below make it strict (https://docs.python.org/3/library/json.html).
import json
# re runs the schema's 'pattern' keyword (https://docs.python.org/3/library/re.html).
import re
# sys.exit passes main()'s result to the shell as the exit status.
import sys
# Path gives object-style file paths (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path

# The repository root: this file lives in tools/, so go up two levels from the resolved file path.
ROOT = Path(__file__).resolve().parent.parent
# The JSON Schema that every MeedyaSuite reader is built against (spec section 3 and the schema).
SCHEMA = ROOT / 'docs' / 'specs' / 'meedyameta.schema.json'
# Folder of shared test vectors; index.json inside it lists every case and its expected outcome.
VECTORS = ROOT / 'tests' / 'vectors' / 'meedyameta'
# Largest integer a JSON number may hold: 2^53 - 1, the biggest value a double represents exactly (readers in JavaScript must agree).
MAX_SAFE = 2 ** 53 - 1
# Deepest object/array nesting a file may have before it is refused as 'too-deep'.
MAX_DEPTH = 64
# Refusal reasons that come from the strict PARSE (as opposed to schema or meaning checks); a refuse-file case with one of
# these reasons must be refused here by strict_load, with exactly that reason.
PARSE_REASONS = {'bom', 'bad-utf8', 'duplicate-key', 'non-finite-number', 'fraction-number', 'integer-too-large',
                 'too-deep', 'bad-json'}


# Raised by strict_load when a file breaks a parse rule; carries the spec section 21 reason code so main() can compare it
# with the case's expected reason.
class Refused(Exception):
    """A file refused by the strict parse; `reason` is a spec section 21 reason code."""
    # Keep the reason both as the exception text (shown if uncaught) and as an attribute for callers.
    def __init__(self, reason):
        # Let Exception store the message as usual.
        super().__init__(reason)
        # The machine-readable reason code, for example 'bom' or 'duplicate-key'.
        self.reason = reason


# Walks the text once and tracks nesting depth. A loop (not recursion) is used so a hostile, extremely deep file cannot
# overflow Python's recursion limit before it is refused. Input: decoded JSON text. Output: the maximum depth reached.
def depth_scan(text):
    """The deepest nesting of objects and arrays, counted outside strings in one linear pass (no recursion)."""
    # depth is the current nesting level; deepest remembers the maximum seen.
    depth = deepest = 0
    # State for string scanning: brackets inside a JSON string must not count, and a backslash escapes the next character.
    in_string = escaped = False
    # Examine every character once.
    for char in text:
        # Inside a string: only the closing quote matters (brackets here are plain text).
        if in_string:
            # The previous character was a backslash, so this one is escaped (for example \" ) and cannot end the string.
            if escaped:
                # The escaped character is consumed; return to normal string scanning.
                escaped = False
            # A backslash starts an escape sequence.
            elif char == '\\':
                # Remember that the next character is escaped.
                escaped = True
            # An unescaped quote ends the string.
            elif char == '"':
                # Leave string mode.
                in_string = False
        # An opening quote outside a string starts one.
        elif char == '"':
            # Enter string mode so brackets are ignored.
            in_string = True
        # An opening bracket or brace is one level deeper.
        elif char in '[{':
            # Go one level deeper.
            depth += 1
            # Record the new maximum if this is the deepest point yet.
            deepest = max(deepest, depth)
        # A closing bracket or brace returns one level.
        elif char in ']}':
            # Come back up one level.
            depth -= 1
    # Hand the maximum depth to strict_load, which compares it with MAX_DEPTH.
    return deepest


# Parses the raw bytes of a .meedyameta file by the strict rules of spec section 3. The ordinary json module is too lenient
# (accepts NaN, floats, duplicate keys, huge integers and lone surrogate escapes), so each leniency is closed with a hook.
# Input: file bytes. Output: the parsed document (dict/list). Raises Refused(reason) for the first rule broken.
def strict_load(raw):
    """Parse bytes by the rules of spec section 3, raising Refused with the reason."""
    # A UTF-8 byte-order mark (EF BB BF) is forbidden: the format must start with the JSON text itself.
    if raw.startswith(b'\xef\xbb\xbf'):
        # Report the BOM reason code.
        raise Refused('bom')
    # Decode strictly: any byte sequence that is not valid UTF-8 raises instead of being replaced with U+FFFD.
    try:
        # errors='strict' is the default, spelled out so the intent is visible.
        text = raw.decode('utf-8', errors='strict')
    # Convert Python's decode error into the spec's reason code.
    except UnicodeDecodeError:
        # Raise the refusal with the reason code for invalid UTF-8.
        raise Refused('bad-utf8')
    # Refuse overly nested files before json.loads recurses into them.
    if depth_scan(text) > MAX_DEPTH:
        # Report the nesting reason code.
        raise Refused('too-deep')

    # object_pairs_hook: json.loads calls this with every JSON object's members as (name, value) pairs, in file order.
    def pairs(items):
        # object_pairs_hook sees every member in order, so a repeated name can be caught (json.loads keeps the last).
        # The dict that will represent this object.
        out = {}
        # Visit each member in file order.
        for key, value in items:
            # The name was already seen in this object: duplicate names are ambiguous between readers, so refuse.
            if key in out:
                # Report the duplicate-name reason code.
                raise Refused('duplicate-key')
            # Store the member.
            out[key] = value
        # Give json.loads the finished dict for this object.
        return out

    # parse_constant hook: the argument (the literal text) is not needed.
    def constant(_):
        # parse_constant is called only for NaN, Infinity and -Infinity, which RFC 8259 does not allow.
        # Report the non-finite reason code.
        raise Refused('non-finite-number')

    # parse_float hook: the argument (the number text) is not needed.
    def fraction(_):
        # parse_float is called for any number with a point or an exponent; the format has integers only.
        # Report the fraction reason code.
        raise Refused('fraction-number')

    # parse_int hook: receives the digit text of each whole number and returns the int to store.
    def integer(digits):
        # parse_int gets the digits as text, so the length is checked before int() converts a huge number.
        # More than 16 digits is certainly too large (checked first so int() never converts a gigantic number); otherwise compare with 2^53-1.
        if len(digits.lstrip('-')) > 16 or abs(int(digits)) > MAX_SAFE:
            # Report the too-large reason code.
            raise Refused('integer-too-large')
        # Within range: convert to a Python int.
        return int(digits)

    # Run the real parse with all four strictness hooks installed.
    try:
        # Hooks: pairs rejects duplicate names, constant rejects NaN/Infinity, fraction rejects any non-integer number, integer limits size.
        doc = json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_float=fraction,
                         parse_int=integer)
    # A Refused raised inside a hook is not a ValueError, but it must not be turned into 'bad-json' by the handler below, so pass it on unchanged.
    except Refused:
        # Re-raise the original Refused with its specific reason.
        raise
    # json.JSONDecodeError is a ValueError: any other syntax fault in the text lands here.
    except ValueError:
        # Report the generic syntax-error reason code.
        raise Refused('bad-json')

    # Looks for strings that cannot be encoded to UTF-8 (a lone surrogate escape such as the six characters backslash-u-d-8-0-0).
    def surrogates(value):
        # json.loads accepts a lone \\ud800 escape; encoding every string to UTF-8 finds it (no recursion: a stack).
        # Work list replacing recursion: start with the whole document.
        stack = [value]
        # Continue until every nested value has been looked at.
        while stack:
            # Take the next value to inspect.
            item = stack.pop()
            # A string: this is where a lone surrogate can hide.
            if isinstance(item, str):
                # Encoding raises UnicodeEncodeError for a lone surrogate; the result is discarded.
                item.encode('utf-8')
            # An array: queue its elements.
            elif isinstance(item, list):
                # Push every element so it is inspected later.
                stack.extend(item)
            # An object: names are strings too, so queue names and values.
            elif isinstance(item, dict):
                # Queue the member names (they can hold bad escapes as well).
                stack.extend(item.keys())
                # Queue the member values.
                stack.extend(item.values())
    # Run the UTF-8 check over the whole parsed document.
    try:
        # Encoding every string finds a lone surrogate, which raises UnicodeEncodeError.
        surrogates(doc)
    # A string held a lone surrogate.
    except UnicodeEncodeError:
        # Same reason code as invalid bytes: the text is not valid Unicode.
        raise Refused('bad-utf8')
    # Every strict rule passed: hand back the parsed document.
    return doc


# A small JSON Schema 2020-12 validator that supports only the keywords the schema uses (KNOWN) and refuses to run if
# the schema grows a keyword it cannot check, so a gap is loud rather than silently passing. Build it with the parsed schema;
# call errors(value, schema) to get a list of problems.
class Validator:
    """A validator for the JSON Schema 2020-12 keywords that meedyameta.schema.json uses, and no others."""
    # Every schema keyword this validator knows how to enforce (or safely ignore, such as title and description).
    KNOWN = {'$schema', '$id', 'title', 'description', '$defs', '$ref', 'type', 'const', 'enum', 'pattern',
             'minLength', 'maxLength', 'minimum', 'maximum', 'minItems', 'maxItems', 'items', 'properties',
             'required', 'additionalProperties', 'propertyNames', 'maxProperties', 'anyOf', 'oneOf', 'allOf',
             'not', 'if', 'then'}

    # Keep the whole schema (needed to follow $ref pointers) and refuse unsupported keywords up front.
    def __init__(self, schema):
        # The root document that '#/...' references are resolved against.
        self.root = schema
        # Fail immediately if any keyword anywhere in the schema is unimplemented.
        self.check_keywords(schema)

    # Walks the schema tree. Input: a schema node. Exits the program with a message (SystemExit) on an unknown keyword.
    def check_keywords(self, node):
        """Fail loudly if the schema uses a keyword this validator does not implement."""
        # Only objects carry keywords; booleans or lists need no check.
        if isinstance(node, dict):
            # Look at each keyword of this node.
            for key, value in node.items():
                # A keyword outside KNOWN would be silently ignored by errors(), so stop instead.
                if key not in self.KNOWN:
                    # SystemExit with a text prints it to stderr and exits with status 1.
                    raise SystemExit(f'check_meedyameta_vectors: schema keyword {key!r} is not implemented here')
                # These hold a map of name -> sub-schema.
                if key in ('properties', '$defs'):
                    # Check each named sub-schema.
                    for sub in value.values():
                        # Recurse into the sub-schema.
                        self.check_keywords(sub)
                # These hold a list of sub-schemas.
                elif key in ('anyOf', 'oneOf', 'allOf'):
                    # Check each alternative.
                    for sub in value:
                        # Recurse into the sub-schema.
                        self.check_keywords(sub)
                # These hold a single sub-schema (additionalProperties may be a plain boolean; the isinstance test above skips that).
                elif key in ('items', 'additionalProperties', 'propertyNames', 'not', 'if', 'then'):
                    # Recurse into the one sub-schema.
                    self.check_keywords(value)

    # Follows a local JSON Pointer reference. Input: text like '#/$defs/uid'. Output: that schema node. Raises KeyError if absent.
    def resolve(self, ref):
        """The schema node a local reference such as '#/$defs/uid' points at."""
        # Start at the top of the schema.
        node = self.root
        # Drop the leading '#/' characters and walk each path segment in turn.
        for part in ref.lstrip('#/').split('/'):
            # Step into the named child.
            node = node[part]
        # The node the reference points at.
        return node

    # No instance state is needed, so this is a static method.
    @staticmethod
    # JSON Schema type test. Python's bool is a subclass of int, so booleans must be excluded explicitly for 'integer'.
    # Raises SystemExit for a type name the validator does not implement (for example 'number').
    def type_ok(value, kind):
        """True when `value` is of JSON Schema type `kind`; bool is not an integer here, unlike in Python."""
        # JSON object maps to a Python dict.
        if kind == 'object':
            # True for a dict.
            return isinstance(value, dict)
        # JSON array maps to a Python list.
        if kind == 'array':
            # True for a list.
            return isinstance(value, list)
        # JSON string maps to a Python str.
        if kind == 'string':
            # True for a str.
            return isinstance(value, str)
        # JSON integer maps to int, but not bool.
        if kind == 'integer':
            # True for an int that is not a bool.
            return isinstance(value, int) and not isinstance(value, bool)
        # JSON true/false map to bool.
        if kind == 'boolean':
            # True for a bool.
            return isinstance(value, bool)
        # JSON null maps to None.
        if kind == 'null':
            # True only for None.
            return value is None
        # An unknown type name means the schema outgrew this validator: stop loudly.
        raise SystemExit(f'check_meedyameta_vectors: type {kind!r} is not implemented here')

    # The core check. Inputs: the value, the schema node to test it against, and `where`, a path used in messages ('$' is the root).
    # Output: a list of (path, message) pairs; empty means the value is valid. Does not raise for ordinary invalid data.
    def errors(self, value, schema, where='$'):
        """A list of (place, message) for every way `value` breaks `schema`."""
        # Collected problems.
        out = []
        # A reference: validate against the referenced node as well as any sibling keywords.
        if '$ref' in schema:
            # Follow the pointer and merge its problems.
            out += self.errors(value, self.resolve(schema['$ref']), where)
        # Wrong type: stop here, because later keywords assume the right type and would add noise.
        if 'type' in schema and not self.type_ok(value, schema['type']):
            # Return what we have plus the type problem.
            return out + [(where, f'is not {schema["type"]}')]
        # const: the value must equal one fixed value.
        if 'const' in schema and value != schema['const']:
            # Report the expected constant using repr so strings show quotes.
            out.append((where, f'is not {schema["const"]!r}'))
        # enum: the value must be one of a listed set.
        if 'enum' in schema and value not in schema['enum']:
            # Record the enum failure.
            out.append((where, 'is not one of the allowed values'))
        # String-only keywords follow.
        if isinstance(value, str):
            # pattern: JSON Schema patterns are unanchored searches, so re.search (not re.match) is right.
            if 'pattern' in schema and re.search(schema['pattern'], value) is None:
                # Record the pattern failure.
                out.append((where, 'does not match its pattern'))
            # minLength counts characters (code points), which is what len() does for a str.
            if len(value) < schema.get('minLength', 0):
                # Record the length failure.
                out.append((where, 'is too short'))
            # maxLength: the upper character-count limit.
            if 'maxLength' in schema and len(value) > schema['maxLength']:
                # Record the length failure.
                out.append((where, 'is too long'))
        # Number-only keywords follow; booleans are excluded because True would compare as 1.
        if isinstance(value, int) and not isinstance(value, bool):
            # minimum: the smallest allowed value.
            if 'minimum' in schema and value < schema['minimum']:
                # Record the range failure.
                out.append((where, 'is below its minimum'))
            # maximum: the largest allowed value.
            if 'maximum' in schema and value > schema['maximum']:
                # Record the range failure.
                out.append((where, 'is above its maximum'))
        # Array-only keywords follow.
        if isinstance(value, list):
            # minItems: the smallest allowed element count.
            if len(value) < schema.get('minItems', 0):
                # Record the count failure.
                out.append((where, 'has too few items'))
            # maxItems: the largest allowed element count.
            if 'maxItems' in schema and len(value) > schema['maxItems']:
                # Record the count failure.
                out.append((where, 'has too many items'))
            # items: every element must satisfy one sub-schema.
            if 'items' in schema:
                # enumerate gives the index for the error path.
                for number, item in enumerate(value):
                    # Validate the element; its path looks like $.list[3].
                    out += self.errors(item, schema['items'], f'{where}[{number}]')
        # Object-only keywords follow.
        if isinstance(value, dict):
            # required: these member names must be present.
            for key in schema.get('required', []):
                # A required member is missing.
                if key not in value:
                    # Name the missing member.
                    out.append((where, f'has no {key}'))
            # maxProperties: caps how many members an object may have.
            if 'maxProperties' in schema and len(value) > schema['maxProperties']:
                # Record the size failure.
                out.append((where, 'has too many members'))
            # Named member schemas (empty when the schema lists none).
            properties = schema.get('properties', {})
            # Check every member of the value.
            for key, item in value.items():
                # propertyNames: the member NAMES must satisfy a sub-schema (for example a pattern).
                if 'propertyNames' in schema:
                    # Validate the name itself as a string value.
                    out += self.errors(key, schema['propertyNames'], f'{where} key {key!r}')
                # A listed member: use its own sub-schema.
                if key in properties:
                    # Validate the member; the path appends .name.
                    out += self.errors(item, properties[key], f'{where}.{key}')
                # An unlisted member where additionalProperties is a schema: use that schema for it. (A boolean false is not enforced here.)
                elif 'additionalProperties' in schema and isinstance(schema['additionalProperties'], dict):
                    # Validate the extra member against that schema.
                    out += self.errors(item, schema['additionalProperties'], f'{where}.{key}')
        # anyOf: at least one alternative must have no errors.
        if 'anyOf' in schema and not any(not self.errors(value, sub, where) for sub in schema['anyOf']):
            # Record the failure.
            out.append((where, 'matches none of anyOf'))
        # oneOf: exactly one alternative must have no errors.
        if 'oneOf' in schema and sum(1 for sub in schema['oneOf'] if not self.errors(value, sub, where)) != 1:
            # Record the failure.
            out.append((where, 'does not match exactly one of oneOf'))
        # allOf: every sub-schema must pass.
        for sub in schema.get('allOf', []):
            # Merge each sub-schema's problems.
            out += self.errors(value, sub, where)
        # not: the value must FAIL the sub-schema; no errors from it means the value matched a forbidden form.
        if 'not' in schema and not self.errors(value, schema['not'], where):
            # Record the failure.
            out.append((where, 'matches a form that is not allowed'))
        # if/then: when the value satisfies 'if', it must also satisfy 'then' ('else' is not used by the schema).
        if 'if' in schema and not self.errors(value, schema['if'], where) and 'then' in schema:
            # Apply the conditional requirement.
            out += self.errors(value, schema['then'], where)
        # Empty list means valid.
        return out


# Checks the inline binary assets of a file expected to be valid. Inputs: raw file bytes and the parsed document.
# Output: list of problem texts (empty when all is well). An asset key must be 'sha256:' plus the digest of its bytes (D-252 content addressing).
def check_assets(raw, doc):
    """Problems with the inline assets of a file expected to be valid."""
    # Problems found, as readable lines.
    problems = []
    # `or {}` copes with a missing or null assets member.
    for key, record in (doc.get('assets') or {}).items():
        # Assets without inline data (stored elsewhere) have nothing to verify here.
        if 'data' not in record:
            # Skip to the next asset.
            continue
        # The base64 text as parsed.
        data = record['data']
        # The raw file must contain the same text unescaped: a JSON escape such as \/ would parse to the same string but is forbidden for assets.
        if f'"data": "{data}"'.encode('ascii') not in raw:
            # Report it.
            problems.append(f'{key}: the raw data string is not plain base64 (escapes or other characters)')
            # Further checks are meaningless for this asset.
            continue
        # validate=True raises on characters outside the base64 alphabet instead of skipping them.
        decoded = base64.b64decode(data, validate=True)
        # The key must be the SHA-256 of the decoded bytes so identical content always has the same key.
        if 'sha256:' + hashlib.sha256(decoded).hexdigest() != key:
            # Report the key mismatch.
            problems.append(f'{key}: key is not the SHA-256 of the data')
        # The declared byte length must equal the real decoded length.
        if len(decoded) != record['bytes']:
            # Report the length mismatch with both figures.
            problems.append(f'{key}: bytes is {record["bytes"]}, data holds {len(decoded)}')
    # The (possibly empty) list of problems.
    return problems


# Entry point. Loads the schema and the vector index, applies the strict parse and the schema to every case, and prints one FAIL line
# per disagreement. Returns 0 when everything agrees, 1 otherwise. Reads files only; writes nothing.
def main():
    """Check every stored case and print one line per disagreement; exit 1 if there is any."""
    # Build the validator from the schema file (exits early if the schema uses an unsupported keyword).
    validator = Validator(json.loads(SCHEMA.read_text(encoding='utf-8')))
    # Read the case list: each case names a file, an outcome, a reason and optionally schemaValid.
    index = json.loads((VECTORS / 'index.json').read_text(encoding='utf-8'))
    # Disagreements found.
    failures = []
    # Number of cases examined, for the summary line.
    checked = 0
    # Visit every stored case.
    for case in index['cases']:
        # Read bytes (not text): BOM and UTF-8 faults are only visible in bytes.
        raw = (VECTORS / case['file']).read_bytes()
        # Count it.
        checked += 1
        # Attempt the strict parse.
        try:
            # On success the document is available and no refusal happened.
            doc = strict_load(raw)
            # No refusal.
            refused = None
        # The parse refused the file: remember the reason instead of stopping.
        except Refused as error:
            # No document; keep the reason code for comparison.
            doc, refused = None, error.reason
        # True when this case is expected to be refused by the parse itself (not by a later meaning rule).
        expected_parse = case['outcome'] == 'refuse-file' and case['reason'] in PARSE_REASONS
        # Expected a parse refusal but got none, or a different reason.
        if expected_parse and refused != case['reason']:
            # Record the disagreement.
            failures.append(f'{case["file"]}: expected parse refusal {case["reason"]}, got {refused}')
        # The parse refused a file that was meant to get past it.
        if not expected_parse and refused is not None:
            # Record the disagreement with the expected outcome.
            failures.append(f'{case["file"]}: refused by the parse ({refused}) but expected {case["outcome"]}'
                            f' {case["reason"]}')
        # Only parsed documents with an expected schema verdict are validated.
        if doc is not None and 'schemaValid' in case:
            # Run the schema over the whole document.
            errors = validator.errors(doc, validator.root)
            # Expected valid but the schema found problems.
            if case['schemaValid'] and errors:
                # Record the first three problems only, to keep lines short.
                failures.append(f'{case["file"]}: expected schema-valid, got {errors[:3]}')
            # Expected invalid but the schema accepted it: the schema is too loose.
            if not case['schemaValid'] and not errors:
                # Record the disagreement.
                failures.append(f'{case["file"]}: expected a schema failure, the schema accepted it')
        # Files meant to be accepted get their inline assets verified.
        if doc is not None and case['outcome'] in ('valid', 'read-only'):
            # List comprehension prefixes each asset problem with the file name.
            failures += [f'{case["file"]}: {text}' for text in check_assets(raw, doc)]
    # Summary line, always printed.
    print(f'check_meedyameta_vectors: {checked} stored case(s) checked against the schema and the parse rules')
    # Print each disagreement.
    for failure in failures:
        # One line per failure so output can be grepped.
        print(f'FAIL: {failure}')
    # Exit status for the shell: 1 on any failure.
    return 1 if failures else 0


# Run main() only when executed as a script, not when imported by a test.
if __name__ == '__main__':
    # sys.exit turns main's return value into the process exit code.
    sys.exit(main())
