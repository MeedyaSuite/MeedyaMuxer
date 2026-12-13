#!/usr/bin/env python3
# STAND-IN for the bundled helper `meedya-analysis-block`. TESTS ONLY: it must never be copied into the app (D-389).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""A stand-in that fakes the command-line contract of the real helper (built from MeedyaSuite-core) so the app's side of the
chapter-analysis summary can be tested before, and without, the real helper and its key.

It is NOT the real block format: it does no scrambling and holds no key. The text it makes starts with the word STANDIN, a
version byte and a key byte, then the compressed JSON. It only has to behave like the contract:

    encode   reads a JSON payload on standard input, prints the strict base64 block on standard output.
    decode   reads a block on standard input, prints the JSON payload.
    A refusal exits with code 3 and prints only a reason word on standard error: not-a-block, newer-version, unknown-key,
    bad-tag, too-large, bad-compression or bad-payload.

The environment variable STAND_IN_LIMIT lowers the largest block (in characters) so a test can make a block "too large".
STAND_IN_FAIL makes either command exit with code 1 (a broken helper).
"""
# base64: the strict base64 text of the block. https://docs.python.org/3/library/base64.html
import base64
# binascii.Error is what strict base64 decoding raises.
import binascii
# json: the payload on standard input and output.
import json
# os: the two test switches in the environment.
import os
# sys: standard streams and the exit code.
import sys
# zlib: the stand-in's compression.
import zlib

# The text every stand-in block starts with, so a block from anything else is 'not-a-block'.
PREFIX = b'STANDIN'
# The layout version and the key number the stand-in writes and accepts.
VERSION, KEY = 1, 1
# The real limit of the contract: 262,144 bytes.
LIMIT = 262_144


def refuse(word):
    """Print only the reason word on standard error and exit with the refusal code (3)."""
    # The contract: nothing else on standard error.
    sys.stderr.write(word)
    # Exit code 3 means a refusal.
    sys.exit(3)


def main():
    """Run one command: encode or decode."""
    # A helper that is made to break.
    if os.environ.get('STAND_IN_FAIL'):
        # Any other exit code is a failure, not a refusal.
        sys.exit(1)
    # The command word.
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    # The input bytes.
    data = sys.stdin.buffer.read()
    # Make a block from a payload.
    if mode == 'encode':
        # The payload must be a JSON object.
        try:
            # Parse it.
            payload = json.loads(data)
        # Not JSON.
        except ValueError:
            # Refuse.
            refuse('bad-payload')
        # Only an object is a payload.
        if not isinstance(payload, dict):
            # Refuse.
            refuse('bad-payload')
        # The block: prefix, version byte, key byte, then the compressed JSON.
        block = base64.b64encode(PREFIX + bytes([VERSION, KEY]) + zlib.compress(json.dumps(payload, separators=(',', ':')).encode())).decode()
        # The limit, possibly lowered by a test.
        if len(block) > int(os.environ.get('STAND_IN_LIMIT', LIMIT)):
            # Too large for an entry.
            refuse('too-large')
        # The block on standard output.
        sys.stdout.write(block + '\n')
        # Done.
        return
    # Open a block.
    if mode == 'decode':
        # Strict base64.
        try:
            # validate=True refuses any character outside the alphabet.
            raw = base64.b64decode(data.strip(), validate=True)
        # Not base64.
        except (binascii.Error, ValueError):
            # Refuse.
            refuse('not-a-block')
        # The prefix, a version byte and a key byte at least.
        if not raw.startswith(PREFIX) or len(raw) < len(PREFIX) + 2:
            # Refuse.
            refuse('not-a-block')
        # The version byte.
        if raw[len(PREFIX)] > VERSION:
            # A newer block.
            refuse('newer-version')
        # The key byte.
        if raw[len(PREFIX) + 1] != KEY:
            # Another key.
            refuse('unknown-key')
        # The compressed part.
        try:
            # Unpack.
            body = zlib.decompress(raw[len(PREFIX) + 2:])
        # Not compressed data.
        except zlib.error:
            # Refuse.
            refuse('bad-compression')
        # It must be JSON.
        try:
            # Parse to be sure.
            json.loads(body)
        # Not JSON.
        except ValueError:
            # Refuse.
            refuse('bad-payload')
        # The payload on standard output.
        sys.stdout.buffer.write(body)
        # Done.
        return
    # An unknown command.
    sys.exit(2)


# Run when started as a program.
if __name__ == '__main__':
    # One command.
    main()
