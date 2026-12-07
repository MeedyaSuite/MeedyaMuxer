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
import base64
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / 'docs' / 'specs' / 'meedyameta.schema.json'
VECTORS = ROOT / 'tests' / 'vectors' / 'meedyameta'
MAX_SAFE = 2 ** 53 - 1
MAX_DEPTH = 64
PARSE_REASONS = {'bom', 'bad-utf8', 'duplicate-key', 'non-finite-number', 'fraction-number', 'integer-too-large',
                 'too-deep', 'bad-json'}


class Refused(Exception):
    """A file refused by the strict parse; `reason` is a spec section 21 reason code."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def depth_scan(text):
    """The deepest nesting of objects and arrays, counted outside strings in one linear pass (no recursion)."""
    depth = deepest = 0
    in_string = escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in '[{':
            depth += 1
            deepest = max(deepest, depth)
        elif char in ']}':
            depth -= 1
    return deepest


def strict_load(raw):
    """Parse bytes by the rules of spec section 3, raising Refused with the reason."""
    if raw.startswith(b'\xef\xbb\xbf'):
        raise Refused('bom')
    try:
        text = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        raise Refused('bad-utf8')
    if depth_scan(text) > MAX_DEPTH:
        raise Refused('too-deep')

    def pairs(items):
        # object_pairs_hook sees every member in order, so a repeated name can be caught (json.loads keeps the last).
        out = {}
        for key, value in items:
            if key in out:
                raise Refused('duplicate-key')
            out[key] = value
        return out

    def constant(_):
        # parse_constant is called only for NaN, Infinity and -Infinity, which RFC 8259 does not allow.
        raise Refused('non-finite-number')

    def fraction(_):
        # parse_float is called for any number with a point or an exponent; the format has integers only.
        raise Refused('fraction-number')

    def integer(digits):
        # parse_int gets the digits as text, so the length is checked before int() converts a huge number.
        if len(digits.lstrip('-')) > 16 or abs(int(digits)) > MAX_SAFE:
            raise Refused('integer-too-large')
        return int(digits)

    try:
        doc = json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_float=fraction,
                         parse_int=integer)
    except Refused:
        raise
    except ValueError:
        raise Refused('bad-json')

    def surrogates(value):
        # json.loads accepts a lone \\ud800 escape; encoding every string to UTF-8 finds it (no recursion: a stack).
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                item.encode('utf-8')
            elif isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                stack.extend(item.keys())
                stack.extend(item.values())
    try:
        surrogates(doc)
    except UnicodeEncodeError:
        raise Refused('bad-utf8')
    return doc


class Validator:
    """A validator for the JSON Schema 2020-12 keywords that meedyameta.schema.json uses, and no others."""
    KNOWN = {'$schema', '$id', 'title', 'description', '$defs', '$ref', 'type', 'const', 'enum', 'pattern',
             'minLength', 'maxLength', 'minimum', 'maximum', 'minItems', 'maxItems', 'items', 'properties',
             'required', 'additionalProperties', 'propertyNames', 'maxProperties', 'anyOf', 'oneOf', 'allOf',
             'not', 'if', 'then'}

    def __init__(self, schema):
        self.root = schema
        self.check_keywords(schema)

    def check_keywords(self, node):
        """Fail loudly if the schema uses a keyword this validator does not implement."""
        if isinstance(node, dict):
            for key, value in node.items():
                if key not in self.KNOWN:
                    raise SystemExit(f'check_meedyameta_vectors: schema keyword {key!r} is not implemented here')
                if key in ('properties', '$defs'):
                    for sub in value.values():
                        self.check_keywords(sub)
                elif key in ('anyOf', 'oneOf', 'allOf'):
                    for sub in value:
                        self.check_keywords(sub)
                elif key in ('items', 'additionalProperties', 'propertyNames', 'not', 'if', 'then'):
                    self.check_keywords(value)

    def resolve(self, ref):
        """The schema node a local reference such as '#/$defs/uid' points at."""
        node = self.root
        for part in ref.lstrip('#/').split('/'):
            node = node[part]
        return node

    @staticmethod
    def type_ok(value, kind):
        """True when `value` is of JSON Schema type `kind`; bool is not an integer here, unlike in Python."""
        if kind == 'object':
            return isinstance(value, dict)
        if kind == 'array':
            return isinstance(value, list)
        if kind == 'string':
            return isinstance(value, str)
        if kind == 'integer':
            return isinstance(value, int) and not isinstance(value, bool)
        if kind == 'boolean':
            return isinstance(value, bool)
        if kind == 'null':
            return value is None
        raise SystemExit(f'check_meedyameta_vectors: type {kind!r} is not implemented here')

    def errors(self, value, schema, where='$'):
        """A list of (place, message) for every way `value` breaks `schema`."""
        out = []
        if '$ref' in schema:
            out += self.errors(value, self.resolve(schema['$ref']), where)
        if 'type' in schema and not self.type_ok(value, schema['type']):
            return out + [(where, f'is not {schema["type"]}')]
        if 'const' in schema and value != schema['const']:
            out.append((where, f'is not {schema["const"]!r}'))
        if 'enum' in schema and value not in schema['enum']:
            out.append((where, 'is not one of the allowed values'))
        if isinstance(value, str):
            if 'pattern' in schema and re.search(schema['pattern'], value) is None:
                out.append((where, 'does not match its pattern'))
            if len(value) < schema.get('minLength', 0):
                out.append((where, 'is too short'))
            if 'maxLength' in schema and len(value) > schema['maxLength']:
                out.append((where, 'is too long'))
        if isinstance(value, int) and not isinstance(value, bool):
            if 'minimum' in schema and value < schema['minimum']:
                out.append((where, 'is below its minimum'))
            if 'maximum' in schema and value > schema['maximum']:
                out.append((where, 'is above its maximum'))
        if isinstance(value, list):
            if len(value) < schema.get('minItems', 0):
                out.append((where, 'has too few items'))
            if 'maxItems' in schema and len(value) > schema['maxItems']:
                out.append((where, 'has too many items'))
            if 'items' in schema:
                for number, item in enumerate(value):
                    out += self.errors(item, schema['items'], f'{where}[{number}]')
        if isinstance(value, dict):
            for key in schema.get('required', []):
                if key not in value:
                    out.append((where, f'has no {key}'))
            if 'maxProperties' in schema and len(value) > schema['maxProperties']:
                out.append((where, 'has too many members'))
            properties = schema.get('properties', {})
            for key, item in value.items():
                if 'propertyNames' in schema:
                    out += self.errors(key, schema['propertyNames'], f'{where} key {key!r}')
                if key in properties:
                    out += self.errors(item, properties[key], f'{where}.{key}')
                elif 'additionalProperties' in schema and isinstance(schema['additionalProperties'], dict):
                    out += self.errors(item, schema['additionalProperties'], f'{where}.{key}')
        if 'anyOf' in schema and not any(not self.errors(value, sub, where) for sub in schema['anyOf']):
            out.append((where, 'matches none of anyOf'))
        if 'oneOf' in schema and sum(1 for sub in schema['oneOf'] if not self.errors(value, sub, where)) != 1:
            out.append((where, 'does not match exactly one of oneOf'))
        for sub in schema.get('allOf', []):
            out += self.errors(value, sub, where)
        if 'not' in schema and not self.errors(value, schema['not'], where):
            out.append((where, 'matches a form that is not allowed'))
        if 'if' in schema and not self.errors(value, schema['if'], where) and 'then' in schema:
            out += self.errors(value, schema['then'], where)
        return out


def check_assets(raw, doc):
    """Problems with the inline assets of a file expected to be valid."""
    problems = []
    for key, record in (doc.get('assets') or {}).items():
        if 'data' not in record:
            continue
        data = record['data']
        if f'"data": "{data}"'.encode('ascii') not in raw:
            problems.append(f'{key}: the raw data string is not plain base64 (escapes or other characters)')
            continue
        decoded = base64.b64decode(data, validate=True)
        if 'sha256:' + hashlib.sha256(decoded).hexdigest() != key:
            problems.append(f'{key}: key is not the SHA-256 of the data')
        if len(decoded) != record['bytes']:
            problems.append(f'{key}: bytes is {record["bytes"]}, data holds {len(decoded)}')
    return problems


def main():
    """Check every stored case and print one line per disagreement; exit 1 if there is any."""
    validator = Validator(json.loads(SCHEMA.read_text(encoding='utf-8')))
    index = json.loads((VECTORS / 'index.json').read_text(encoding='utf-8'))
    failures = []
    checked = 0
    for case in index['cases']:
        raw = (VECTORS / case['file']).read_bytes()
        checked += 1
        try:
            doc = strict_load(raw)
            refused = None
        except Refused as error:
            doc, refused = None, error.reason
        expected_parse = case['outcome'] == 'refuse-file' and case['reason'] in PARSE_REASONS
        if expected_parse and refused != case['reason']:
            failures.append(f'{case["file"]}: expected parse refusal {case["reason"]}, got {refused}')
        if not expected_parse and refused is not None:
            failures.append(f'{case["file"]}: refused by the parse ({refused}) but expected {case["outcome"]}'
                            f' {case["reason"]}')
        if doc is not None and 'schemaValid' in case:
            errors = validator.errors(doc, validator.root)
            if case['schemaValid'] and errors:
                failures.append(f'{case["file"]}: expected schema-valid, got {errors[:3]}')
            if not case['schemaValid'] and not errors:
                failures.append(f'{case["file"]}: expected a schema failure, the schema accepted it')
        if doc is not None and case['outcome'] in ('valid', 'read-only'):
            failures += [f'{case["file"]}: {text}' for text in check_assets(raw, doc)]
    print(f'check_meedyameta_vectors: {checked} stored case(s) checked against the schema and the parse rules')
    for failure in failures:
        print(f'FAIL: {failure}')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
