# Damaged and random input for the parsers that read untrusted bytes (#190, docs/plans/issues-187-196.md B1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Each parser is fed mutated copies of small generated files. It must either answer or stop with a ValueError that
says what is damaged; it must not hang, fill memory, raise any other error, or run another program.

Bounded: every target stops after MEEDYA_FUZZ_ITERATIONS inputs (default 60) or MEEDYA_FUZZ_SECONDS (default 3),
whichever comes first. MEEDYA_FUZZ_SEED changes the random sequence. Offline; nothing leaves the temporary folder.
A failure names the target, the seed, the iteration and the input (base64 when under 4 KB, else a file in the
temporary folder), so it can be repeated.
"""
# Standard library: base64 prints failing inputs, random makes the damage, signal and tracemalloc bound time and memory,
# struct builds binary fields, subprocess is patched so no program can run, unittest.mock does that patching.
import base64
# os reads the settings from the environment.
import os
# Path builds file paths.
from pathlib import Path
# random makes the repeatable damage.
import random
# shutil finds tools and removes folders.
import shutil
# signal sets the timeout alarm.
import signal
# struct builds binary fields.
import struct
# subprocess is patched so no program can start.
import subprocess
# sys gives access to the import path.
import sys
# tempfile makes private working folders.
import tempfile
# time gives the time budget clock.
import time
# tracemalloc measures memory use.
import tracemalloc
# unittest is the test framework.
import unittest
# unittest.mock provides patch.
import unittest.mock

# Make src/ and tests/ importable without installing anything (tests/ holds the fixture builders).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path (it ends up first).
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Fixture builders from tests/ that make small valid seed files.
import broadcast_fixtures as broadcast
# Parsers under test (all in src/): broadcast guide, chapter readers and writers, language tags, MP4 and Matroska readers,
# picture shapes, recording details, the worker and the transport stream splitter.
import broadcast_guide
# Chapter file readers.
import chapter_files
# MP4 chapter text helpers.
import chapter_mp4
# MP3 and FLAC chapter writers.
import chapter_sound
# Chapter sample files.
import chapter_fixtures
# Chapter document parsers and writers.
import chapters
# Language tag checks.
import language_tags
# MP4 box and metadata reader.
import library_metadata
# Matroska reader.
import matroska_details
# Matroska sample files.
import matroska_fixtures
# Clip-making helpers.
import media_fixtures
# MP4 editing and reading.
import mp4_edits
# Picture shape (sample table) reader.
import picture_shapes
# Recording details reader.
import recording_details
# The worker, whose transport stream and SEI readers are tested.
import remux_helper
# The transport stream splitter.
import ts_segments

# Settings read from the environment so a run can be made longer or repeated: inputs per target (default 60).
ITERATIONS = int(os.environ.get('MEEDYA_FUZZ_ITERATIONS', '60'))
# Time budget per target in seconds (default 3); whichever of the two limits is reached first ends the target.
SECONDS = float(os.environ.get('MEEDYA_FUZZ_SECONDS', '3'))
# Base random seed (default 190, the issue number); the same seed gives the same damage every run.
SEED = int(os.environ.get('MEEDYA_FUZZ_SEED', '190'))
# One call of a parser may take at most this many seconds before it counts as a hang.
CALL_LIMIT = 2.0
# Memory a call may always use: 64 MiB (64 << 20). Above this, more than 50 bytes per input byte is a finding.
MEMORY_FLOOR = 64 << 20
# Truthy only when ffmpeg, ffprobe and mkvmerge are all installed; the seed files are made with them.
TOOLS = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')
# Four-letter MP4 box names whose size fields the mutator likes to damage.
BOX_NAMES = (b'moov', b'trak', b'stsd', b'stsz', b'stco', b'co64', b'stts', b'ctts', b'stsc', b'elst', b'udta', b'meta',
             b'ilst', b'mvhd', b'tkhd', b'mdhd', b'mdia', b'minf', b'stbl', b'hdlr', b'keys', b'edts', b'avc1', b'mp4a')


# Exception type for a fuzzing finding; it is a kind of AssertionError so unittest reports it as a failure. (Not used by
# the harness below, which fails through self.fail.)
class Finding(AssertionError):
    # Nothing to add: the class only marks a finding type.
    pass


# Builds one MP4 box: a 4 byte big-endian size (payload + 8 header bytes), the 4 letter kind, then the payload.
def box(kind, data):
    # Pack size and kind big-endian, then the payload.
    return struct.pack('>I4s', len(data) + 8, kind) + data


# Returns one damaged copy of `data`. `rng` is a seeded random.Random so the result can be repeated. `kind` selects extra
# structure-aware damage: 'box' (MP4 sizes), 'ebml' (Matroska lengths) or 'ts' (transport stream packets). It is a pure
# function: no files, no programs.
def mutate(rng, data, kind):
    """One damaged copy of data. kind is 'box', 'ebml' or 'ts' and picks the structure-aware changes."""
    # A bytearray can be changed in place; the result is turned back into bytes at the end.
    data = bytearray(data)
    # Apply 1 to 3 damaging steps (one step is twice as likely).
    for _ in range(rng.choice((1, 1, 2, 3))):
        # Empty input cannot be damaged by position, so give it a few random bytes first.
        if not data:
            # Give the empty input 1 to 15 random bytes.
            data += bytes(rng.randrange(256) for _ in range(rng.randrange(1, 16)))
        # Choose one of nine kinds of damage; a kind that does not fit this structure changes nothing.
        way = rng.randrange(9)
        # way 0: flip 1 to 8 single bits at random places.
        if way == 0:
            # Repeat 1 to 8 times.
            for _ in range(rng.randrange(1, 9)):
                # XOR with a single set bit flips that bit.
                data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
        # way 1: overwrite a short run with an extreme byte (0x00, 0xFF, 0x7F, 0x80 or 0x01) to hit edge values.
        elif way == 1:
            # Pick a start place.
            at = rng.randrange(len(data))
            # Pick the extreme byte.
            fill = rng.choice((0x00, 0xFF, 0x7F, 0x80, 0x01))
            # Cover 1 to 4 bytes from there, staying inside the data.
            for place in range(at, min(len(data), at + rng.randrange(1, 5))):
                # Overwrite the byte.
                data[place] = fill
        # way 2 (MP4 only): rewrite the 4 byte size in front of a known box name with a nasty value (0, 1, too small, too big).
        elif way == 2 and kind == 'box':
            # The size field sits 4 bytes before the name.
            places = [at - 4 for name in BOX_NAMES for at in _all(data, name) if at >= 4]
            # Only when the name occurs in the data.
            if places:
                # Pick one size field.
                at = rng.choice(places)
                # Pick a nasty size.
                size = rng.choice((0, 1, 7, 8, len(data), len(data) + 1, 0xFFFFFFFF))
                # Pack it as a 4 byte big-endian number over the old size.
                data[at:at + 4] = struct.pack('>I', size)
        # way 3 (Matroska only): replace one byte with an EBML length marker meaning unknown or enormous size.
        elif way == 3 and kind == 'ebml':
            # Pick a place.
            at = rng.randrange(len(data))
            # Replace the byte with an unknown-size or huge-size marker.
            data[at:at + 1] = rng.choice((b'\xff', b'\x01\xff\xff\xff\xff\xff\xff\xff', b'\x01\x00\x00\x00\x00\x00\x00\x00'))
        # way 4: cut the data off at a random point (truncation).
        elif way == 4:
            # Delete from a random place to the end.
            del data[rng.randrange(len(data)):]
        # way 5: repeat a short piece of the data right after itself.
        elif way == 5:
            # Pick a start place.
            at = rng.randrange(len(data))
            # Take up to 63 bytes from there.
            piece = data[at:at + rng.randrange(1, 64)]
            # Insert them again at the same place, so the piece appears twice.
            data[at:at] = piece
        # way 6: insert 1 to 31 random bytes at a random place.
        elif way == 6:
            # Pick a place (the end is allowed).
            at = rng.randrange(len(data) + 1)
            # Insert the random bytes there.
            data[at:at] = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 32)))
        # way 7 (transport stream only): packet-level damage, in four sub-kinds chosen below.
        elif way == 7 and kind == 'ts':
            # Pick the sub-kind.
            how = rng.randrange(4)
            # how 0: drop 1 to 3 bytes from the start so the 188 byte packets lose their alignment.
            if how == 0:
                # Remove the first 1 to 3 bytes.
                del data[:rng.randrange(1, 4)]
            # how 1: overwrite the first byte of a few packets (it should be the sync byte 0x47).
            elif how == 1:
                # Repeat 1 to 5 times.
                for _ in range(rng.randrange(1, 6)):
                    # Overwrite a packet's first byte; the modulo keeps the index inside the data.
                    data[rng.randrange(len(data) // 188 + 1) * 188 % len(data)] = rng.randrange(256)
            # how 2: switch on the adaptation field flags of one packet and give it a length that may overrun the packet.
            elif how == 2 and len(data) >= 188:
                # Pick a packet start.
                packet = rng.randrange(len(data) // 188) * 188
                # Set the two adaptation field bits (0x30) in the fourth header byte.
                data[packet + 3] |= 0x30
                # Give the adaptation field a length that fits, just fits, or overruns the packet.
                data[packet + 4] = rng.choice((183, 184, 200, 255))
            else:
                # a section length longer than what is left
                # Find the start of a section header (00 00 B0) and give it a random 12-bit length.
                at = data.find(b'\x00\x00\xb0')
                # Only when the header was found and there is room after it.
                if at >= 0 and at + 3 < len(data):
                    # Set the section length bytes: the 0xB0 flag bits with a random high nibble, and a random low byte.
                    data[at + 1:at + 3] = bytes((0xB0 | rng.randrange(16), rng.randrange(256)))
        # way 8: overwrite 4 bytes with a boundary 32-bit value (0, 1, 2, 255, 65535 and the signed/unsigned limits).
        elif way == 8 and len(data) > 4:
            # Pick a place with 4 bytes left.
            at = rng.randrange(len(data) - 3)
            # Write the boundary number over 4 bytes.
            data[at:at + 4] = struct.pack('>I', rng.choice((0, 1, 2, 255, 65535, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF)))
    # Give back immutable bytes.
    return bytes(data)


# Generator that yields every offset where the byte string `name` occurs in `data` (overlapping matches allowed).
def _all(data, name):
    # First occurrence, or -1 when there is none.
    at = data.find(name)
    # Keep going until find() reports -1.
    while at >= 0:
        # Hand back the offset.
        yield at
        # Look for the next occurrence just after this one.
        at = data.find(name, at + 1)


# Unused exception type (the harness raises the built-in TimeoutError instead). NOTE: dead code.
class Timeout(Exception):
    # Nothing to add: the class only names the exception.
    pass


# SIGALRM handler: turns the timer signal into a TimeoutError raised inside whichever parser call is running too long.
def _alarm(_signal, _frame):
    # Raise TimeoutError, which the harness reports as a hang.
    raise TimeoutError('the call did not finish')


# Replacement for subprocess.run, Popen and check_output while a parser runs: any attempt to start a program is a finding.
def refuse_programs(*_arguments, **_keywords):
    # Raise the marker the harness turns into a finding.
    raise AssertionError('runs a program')


# Shared machinery for every fuzz test class (#190): it builds seed inputs once, damages them, calls the target under a
# time and memory limit with program launching blocked, and reports each distinct fault with the seed and input needed to
# repeat it. A failure in a subclass means a parser hangs, uses too much memory, runs a program or raises something other
# than a plain ValueError.
class FuzzBase(unittest.TestCase):
    """Subclasses hold TARGETS: {name: (seed key, structure kind, function(input_bytes, folder))}."""

    # Creates the private working folder and fills self.seeds (name -> list of valid or tiny inputs) once per class.
    @classmethod
    def setUpClass(cls):
        # Private temporary folder for seeds and written inputs.
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-'))
        # Seed sets by name, filled in by make_seeds in each subclass.
        cls.seeds = {}
        # Subclass hook that builds the seeds.
        cls.make_seeds()

    # Removes the working folder after the class; ignore_errors keeps cleanup from hiding the test result.
    @classmethod
    def tearDownClass(cls):
        # Delete the folder.
        shutil.rmtree(cls.folder, ignore_errors=True)

    # Default hook: no seeds. Subclasses override it.
    @classmethod
    def make_seeds(cls):
        # Nothing to do by default.
        pass

    # Runs the bounded fuzz loop for one target. Inputs: a display name, the seed set to use, the structure kind for the
    # mutator, the function to call as function(input_bytes, folder), and extra error types that count as plain refusals.
    # The first inputs are the seeds themselves (undamaged), then damaged copies. It fails once at the end, listing up to
    # five distinct problems, so one bad input does not hide the others.
    def run_target(self, name, seed_key, kind, function, plain=()):
        # Per-target random generator: the seed text includes the name, so targets get different but repeatable damage.
        rng = random.Random(f'{SEED}:{name}')
        # Monotonic clock start, for the per-target time budget.
        started = time.monotonic()
        # The seed list for this target.
        seeds = self.seeds[seed_key]
        # Distinct problems found so far, keyed by the first 80 characters of the problem text.
        self.found = {}
        # At most ITERATIONS inputs.
        for iteration in range(ITERATIONS):
            # Stop early when the time budget is used up.
            if time.monotonic() - started > SECONDS:
                # Out of time: stop the loop.
                break
            # Cycle through the seed list.
            original = seeds[iteration % len(seeds)]
            # The first pass uses each seed unchanged (it must be accepted); later passes damage it.
            data = original if iteration < len(seeds) else mutate(rng, original, kind)
            # collect=True records a problem instead of failing, so the loop continues.
            self.call(name, iteration, data, function, collect=True, plain=plain)
        # Report all recorded problems together.
        if self.found:
            # Fail the test with up to five distinct messages, one per line.
            self.fail('\n'.join(list(self.found.values())[:5]))

    # Calls the target once with one input under the limits. A plain ValueError (and any type in `plain`) is a correct
    # refusal; any other exception, a hang past CALL_LIMIT, a started program or too much memory is a problem. With
    # collect=False the problem fails the test at once; with collect=True it is stored in self.found.
    def call(self, name, iteration, data, function, collect=False, plain=()):
        # Start counting Python memory allocations, and zero the peak so earlier calls do not count.
        tracemalloc.start()
        # Reset the peak after starting, so the peak starts from this call.
        tracemalloc.reset_peak()
        # Install the timeout handler and remember the old one so it can be restored.
        previous = signal.signal(signal.SIGALRM, _alarm)
        # None means no problem so far.
        problem = None
        # One try block covers the patched call and every way it can end.
        try:
            # Block every way of starting a program while the parser runs.
            with unittest.mock.patch.object(subprocess, 'run', refuse_programs), \
                    unittest.mock.patch.object(subprocess, 'Popen', refuse_programs), \
                    unittest.mock.patch.object(subprocess, 'check_output', refuse_programs):
                # Arm a real-time timer that sends SIGALRM after CALL_LIMIT seconds.
                signal.setitimer(signal.ITIMER_REAL, CALL_LIMIT)
                try:
                    # The call under test.
                    function(data, self.folder)
                finally:
                    # Disarm the timer whatever happened, so it cannot fire later in unrelated code.
                    signal.setitimer(signal.ITIMER_REAL, 0)
        # AssertionError: either our own 'runs a program' marker, or a real assertion failing inside the parser.
        except AssertionError as error:
            # Our own marker means a started program.
            if str(error) == 'runs a program':
                # Say so.
                problem = 'it runs another program'
            else:
                # Any other assertion failure is reported with its text.
                problem = f'AssertionError: {error}'
        # The alarm fired: the call hung or was far too slow.
        except TimeoutError:
            # The text names the limit.
            problem = f'it did not finish in {CALL_LIMIT} s'
        # UnicodeError is a kind of ValueError but is not a plain message for a person, so it is a finding.
        # It must be listed before ValueError.
        except UnicodeError as error:
            # The text includes the error.
            problem = f'UnicodeError (not a plain message): {error}'
        # The wanted outcome for damaged input: a ValueError that says what is damaged.
        except ValueError:
            # Nothing to do: the refusal is correct.
            pass
        # Extra error types this particular target may raise as refusals.
        except plain:
            # Nothing to do: the refusal is correct for this target.
            pass
        # Anything else (IndexError, struct.error, KeyError and so on) is an unplanned crash.
        except Exception as error:
            # Name the error type and message.
            problem = f'{type(error).__name__}: {error}'
        # Always read the peak memory, stop tracing and restore the old signal handler.
        finally:
            # Peak memory is the second value of the traced pair.
            peak = tracemalloc.get_traced_memory()[1]
            # Stop tracing.
            tracemalloc.stop()
            # Put the old signal handler back.
            signal.signal(signal.SIGALRM, previous)
        # Memory check: more than the larger of 64 MiB and 50 bytes per input byte is a finding.
        if problem is None and peak > max(MEMORY_FLOOR, 50 * len(data)):
            # The text gives the peak in whole megabytes (shifted right by 20).
            problem = f'it used {peak >> 20} MB for {len(data)} bytes'
        # Build the message with everything needed to repeat the case.
        if problem:
            # Small inputs are printed as base64; larger ones are saved to a file in the temporary folder.
            where = (base64.b64encode(data).decode() if len(data) < 4096 else
                     str(self.save(name, iteration, data)))
            # The message names the target, the problem, the seed, the iteration and the input.
            message = f'{name}: {problem}. seed {SEED}, iteration {iteration}, input {where}'
            # Single-call mode fails at once; loop mode stores the first example of each kind of problem.
            if not collect:
                # Fail at once.
                self.fail(message)
            # Keep only the first example of each kind of problem.
            self.found.setdefault(problem[:80], message)

    # Writes a failing input to a file in the working folder and returns its path.
    def save(self, name, iteration, data):
        # The file name carries the target and iteration.
        path = self.folder / f'finding-{name}-{iteration}.bin'
        # Write the input.
        path.write_bytes(data)
        # Give back the path.
        return path

    # Writes `data` to folder/name and returns the path. NOTE: not called by any test in this file (dead helper).
    def path_of(self, data, folder, name):
        # The file path inside the folder.
        path = folder / name
        # Write the input.
        path.write_bytes(data)
        # Give back the path.
        return path


# Adapter: wraps a function that takes the bytes (plus fixed extra arguments) into the (data, folder) form run_target wants.
def _read(function, *rest):
    # The wrapper ignores the folder.
    def call(data, folder):
        # Call the function with the bytes and the fixed extras.
        function(data, *rest)
    # Give back the adapter.
    return call


# If a parser returns a generator, its work only happens when it is iterated, so run it to the end. Returns the value.
def _drain(value):
    # Generators and other iterators have __next__.
    if hasattr(value, '__next__'):
        # Step through every item so the work is done.
        for _ in value:
            # Nothing to do with each item.
            pass
    # Give the value back unchanged.
    return value


# Adapter: writes the input to folder/name and calls function(path); drains generator results.
def with_path(name, function):
    # Inner function: writes the input and calls the target.
    def call(data, folder):
        # The file path.
        path = folder / name
        # Write the input.
        path.write_bytes(data)
        # Call the target and drain it.
        _drain(function(path))
    # Give back the adapter.
    return call


# Adapter: writes the input to folder/file.bin and calls function(open binary file); drains generator results.
def with_file(function):
    # Inner function: writes the input and calls the target.
    def call(data, folder):
        # The file path.
        path = folder / 'file.bin'
        # Write the input.
        path.write_bytes(data)
        # Open for reading as bytes.
        with open(path, 'rb') as file:
            # Call the target with the open file and drain it.
            _drain(function(file))
    # Give back the adapter.
    return call


# Adapter that turns a KeyError from the test's own walk down to a box into a ValueError, so it is treated as a plain refusal.
def plain(function):
    """The harness's own walk down to a box may meet a missing box; that is the file's damage, not the target's."""
    # Inner function: calls the function and turns KeyError into ValueError.
    def call(data, folder):
        try:
            # Call the target.
            function(data, folder)
        # A missing box is the file's damage...
        except KeyError as error:
            # ...so turn it into the plain refusal, keeping the original as the cause.
            raise ValueError('a box is missing') from error
    # Give back the adapter.
    return call


# Adapter: reads the movie with mp4_edits.read_movie and calls function(track boxes) for every track; KeyError becomes ValueError.
def on_tracks(function):
    """function(track) for every track box dictionary of a movie read by mp4_edits.read_movie."""
    # Inner function: calls the target for every track.
    def call(data, folder):
        # The file path.
        path = folder / 'movie.mp4'
        # Write the input.
        path.write_bytes(data)
        # Read the movie.
        movie = mp4_edits.read_movie(path)
        # read_movie may return None for a file with no movie; `or []` then gives an empty walk.
        for _, _, boxes in mp4_edits._tracks(movie or []):
            # Run the function for each track and drain generators.
            _drain(function(boxes))
    # KeyError is turned into ValueError by the plain adapter.
    return plain(call)


# Target: finds the first track of an MP4 and parses its sample table (stbl) with picture_shapes.sample_table.
def stbl_of(data, folder):
    """picture_shapes.sample_table on the sample table of the first track of a file."""
    # The file path.
    path = folder / 'movie.mp4'
    # Write the input.
    path.write_bytes(data)
    # Open for reading as bytes.
    with open(path, 'rb') as file:
        # The third item is the list of boxes in the movie index.
        movie = library_metadata.mp4_movie_index(file)[2]
    # Walk to the first trak, then down mdia > minf > stbl, and parse the table; return after the first track.
    for kind, track in movie:
        # Only the first track is parsed.
        if kind == b'trak':
            # Walk to the media box (mdia) of the track, as a dictionary of boxes.
            mdia = dict(library_metadata.atoms(dict(library_metadata.atoms(track))[b'mdia']))
            # Then its media information box (minf).
            minf = dict(library_metadata.atoms(mdia[b'minf']))
            # Parse the sample table (stbl) of that track.
            picture_shapes.sample_table(list(library_metadata.atoms(minf[b'stbl'])))
            # Stop after the first track.
            return


# Protects the MP4 and QuickTime box readers against damaged input (#190). Each test feeds mutated copies of small real
# files (and tiny hand-made ones) to one parser. A failure means a parser hangs, uses too much memory, starts a program or
# crashes with something other than a ValueError. The class is skipped when FFmpeg or MKVToolNix is missing, as they make the seeds.
class BoxParserTests(FuzzBase):
    # Builds the box seeds: a small MP4 and MOV with chapters, tags and (MP4 only) a cover picture, plus tiny hand-made files.
    @classmethod
    def make_seeds(cls):
        # Without the tools no seeds can be made; setUp then skips each test.
        if not TOOLS:
            # Nothing more to do without the tools.
            return
        # Collects the bytes of the two generated movies.
        movie = ()
        # One MP4 and one MOV (the MOV adds the avc1 video tag).
        for suffix, extra in (('mp4', ()), ('mov', ('-tag:v', 'avc1'))):
            # Output file for this movie.
            path = cls.folder / f'seed.{suffix}'
            # FFmetadata text with two chapters (0 to 0.5 s and 0.5 to 1 s).
            chapters = cls.folder / 'chapters.txt'
            # Write the two-chapter metadata text.
            chapters.write_text(';FFMETADATA1\ntitle=Seed\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle=One\n'
                                '[CHAPTER]\nTIMEBASE=1/1000\nSTART=500\nEND=1000\ntitle=Two\n')
            # A 16x16 red picture used as the cover (MP4 only).
            cover = cls.folder / 'cover.png'
            # Make the 16x16 red cover picture.
            media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=16x16',
                               '-frames:v', '1', cover)
            # One FFmpeg run makes the movie: a test video, noise as sound, the chapters, tags and, for MP4, the cover as an attached picture.
            media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                               'testsrc2=s=64x48:r=10:d=1', '-f', 'lavfi', '-i', 'anoisesrc=r=44100:d=1',
                               '-i', chapters, *(('-i', cover) if suffix == 'mp4' else ()),
                               '-map', '0', '-map', '1', *(('-map', '3', '-disposition:v:1', 'attached_pic')
                                                          if suffix == 'mp4' else ()),
                               '-map_metadata', '2', '-metadata', 'artist=Seed', '-metadata', 'comment=text',
                               '-c:v', 'libx264', '-c:a', 'aac', *(('-c:v:1', 'png') if suffix == 'mp4' else ()),
                               *extra, path)
            # Keep the file's bytes as a seed.
            movie += (path.read_bytes(),)
        # Tiny hand-made seeds: empty, zeros, a free box, a bare ftyp, and an ftyp plus a moov holding only a header.
        tiny = (b'', b'\x00' * 8, box(b'free', b''), box(b'ftyp', b'isom\0\0\0\0isom'),
                box(b'ftyp', b'isom\0\0\0\0') + box(b'moov', box(b'mvhd', b'\0' * 100)))
        # Whole files plus the tiny ones.
        cls.seeds['box'] = list(movie) + list(tiny)
        # A seed that is only the movie index, for the in-memory readers.
        cls.seeds['index'] = [data[data.find(b'moov') - 4:] if b'moov' in data else data for data in movie]

    # Skips every test of the class when the tools needed to make seeds are absent.
    def setUp(self):
        # Skip every test when the tools are missing.
        if not TOOLS:
            # Skip with a reason.
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    # Scenario: damaged index bytes fed to library_metadata.atoms. A failure means it loops, over-allocates or crashes on a bad box size.
    def test_atoms(self):
        # Seed set 'index' (movie index only) and the box-aware mutator.
        self.run_target('library_metadata.atoms', 'index', 'box', _read(lambda data: list(library_metadata.atoms(data))))

    # Scenario: damaged files fed to find_boxes, which walks top-level boxes of an open file. A failure means a bad size field is not refused.
    def test_find_boxes(self):
        # The file object and the end offset (seek(0, 2) returns the file size) are passed in.
        self.run_target('library_metadata.find_boxes', 'box', 'box',
                        with_file(lambda file: list(library_metadata.find_boxes(file, 0, file.seek(0, 2)))))

    # Scenario: damaged files fed to mp4_movie_index (finds and reads the moov box). A failure means a crash on bad structure.
    def test_mp4_movie_index(self):
        # Damaged files fed to mp4_movie_index.
        self.run_target('library_metadata.mp4_movie_index', 'box', 'box', with_file(library_metadata.mp4_movie_index))

    # Scenario: damaged files fed to mp4_track_properties (language, name and other per-track boxes). A failure means a crash or hang.
    def test_mp4_track_properties(self):
        # Damaged files fed to mp4_track_properties.
        self.run_target('library_metadata.mp4_track_properties', 'box', 'box',
                        with_path('a.mp4', library_metadata.mp4_track_properties))

    # Scenario: damaged files fed to mp4_cover_details (cover picture boxes). A failure means a crash or a huge allocation.
    def test_mp4_cover_details(self):
        # Damaged files fed to mp4_cover_details.
        self.run_target('library_metadata.mp4_cover_details', 'box', 'box',
                        with_path('a.mp4', library_metadata.mp4_cover_details))

    # Scenario: damaged files fed to read_apple_tags (the ilst metadata). A failure means a bad tag size is not refused cleanly.
    def test_read_apple_tags(self):
        # Damaged files fed to read_apple_tags.
        self.run_target('library_metadata.read_apple_tags', 'box', 'box',
                        with_path('a.mp4', library_metadata.read_apple_tags))

    # Scenario: damaged files fed to sample_counts (reads the sample size tables). A failure means a bad count is trusted.
    def test_sample_counts(self):
        # Damaged files fed to sample_counts.
        self.run_target('library_metadata.sample_counts', 'box', 'box',
                        with_path('a.mp4', library_metadata.sample_counts))

    # Scenario: damaged files fed to mp4_edits.read_movie. A failure means the editing reader crashes on damage.
    def test_read_movie(self):
        # Damaged files fed to read_movie.
        self.run_target('mp4_edits.read_movie', 'box', 'box', with_path('a.mp4', mp4_edits.read_movie))

    # Scenario: damaged files fed to uneven_tracks (compares track lengths). A failure means a crash.
    def test_uneven_tracks(self):
        # Damaged files fed to uneven_tracks.
        self.run_target('mp4_edits.uneven_tracks', 'box', 'box', with_path('a.mp4', mp4_edits.uneven_tracks))

    # Scenario: damaged files fed to make_fast_start (the index mover). A failure means a damaged file is mis-rewritten
    # or crashes; the output file is removed after each call.
    def test_make_fast_start(self):
        # Target function: runs make_fast_start with a 4096 byte reserve into a scratch file that is always deleted.
        def attempt(path):
            # Where the rewrite would go.
            target = path.with_name('fast-out.mp4')
            # Remove any earlier output.
            target.unlink(missing_ok=True)
            try:
                # Return whether a file was written.
                return mp4_edits.make_fast_start(path, target, 4096)
            finally:
                # Always remove the scratch output.
                target.unlink(missing_ok=True)
        # Damaged files fed to make_fast_start.
        self.run_target('mp4_edits.make_fast_start', 'box', 'box', with_path('a.mp4', attempt))

    # Scenario: damaged files fed to hidden_pictures (reads edit lists that hide pictures). A failure means a crash.
    def test_hidden_pictures(self):
        # Damaged files fed to hidden_pictures.
        self.run_target('mp4_edits.hidden_pictures', 'box', 'box', with_path('a.mp4', mp4_edits.hidden_pictures))

    # Scenario: sample_times is called for every track of a damaged movie. A failure means bad time tables crash it.
    def test_sample_times(self):
        # Run sample_times on every track.
        self.run_target('mp4_edits.sample_times', 'box', 'box', on_tracks(mp4_edits.sample_times))

    # Scenario: edit_entries (edit list reader) is called for every track of a damaged movie. A failure means a crash.
    def test_edit_entries(self):
        # Run edit_entries on every track.
        self.run_target('mp4_edits.edit_entries', 'box', 'box', on_tracks(mp4_edits.edit_entries))

    # Scenario: damaged files, named .mov, fed to recording_details.inventory. A failure means a crash.
    def test_inventory(self):
        # Damaged files fed to inventory.
        self.run_target('recording_details.inventory', 'box', 'box', with_path('a.mov', recording_details.inventory))

    # Scenario: the first track's sample table of a damaged file is parsed. RuntimeError is also accepted as a plain refusal here.
    def test_sample_table(self):
        # Damaged files fed to sample_table, with RuntimeError accepted as a refusal.
        self.run_target('picture_shapes.sample_table', 'box', 'box', plain(stbl_of), plain=(RuntimeError,))


# Protects the Matroska (EBML) readers against damaged input. A failure means one of them hangs, over-allocates, runs a
# program or raises something other than ValueError on damaged bytes. Skipped when the tools for making seeds are missing.
class MatroskaParserTests(FuzzBase):
    # Builds seeds: a rich file (tags, chapters, attachments), a plain clip, and tiny headers; 'parts' holds only the first 4 KiB.
    @classmethod
    def make_seeds(cls):
        # Without the tools there are no seeds.
        if not TOOLS:
            # Leave the seed sets unset.
            return
        # A feature-rich Matroska made by the fixture module (alpha=False: no alpha channel video).
        rich = cls.folder / 'rich.mkv'
        # Make the rich file (no alpha channel).
        matroska_fixtures.rich_matroska(rich, alpha=False)
        # A plain 1 second clip.
        plain = cls.folder / 'plain.mkv'
        # Make the plain clip.
        media_fixtures.make_clip(plain, seconds=1)
        # Whole files plus empty input, a bare EBML header with an empty body, and a header with a small element.
        cls.seeds['mkv'] = [rich.read_bytes(), plain.read_bytes(), b'', b'\x1a\x45\xdf\xa3\x80',
                            b'\x1a\x45\xdf\xa3\x84\x42\x86\x81\x01']
        # For the in-memory parser: the first 4096 bytes of the two real files, then the tiny ones.
        cls.seeds['parts'] = [data[:4096] for data in cls.seeds['mkv'][:2]] + cls.seeds['mkv'][2:]

    # Skips the tests when the tools are missing.
    def setUp(self):
        # Skip every test when the tools are missing.
        if not TOOLS:
            # Skip with a reason.
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    # Scenario: damaged header bytes fed to matroska_details.parse. A failure means a crash or runaway read.
    def test_parse(self):
        # Damaged bytes fed to parse.
        self.run_target('matroska_details.parse', 'parts', 'ebml', _read(matroska_details.parse))

    # Scenario: damaged files fed to matroska_details.read. A failure means a crash or hang.
    def test_read(self):
        # Damaged files fed to read.
        self.run_target('matroska_details.read', 'mkv', 'ebml', with_path('a.mkv', matroska_details.read))

    # Scenario: damaged files fed to the block reader. A failure means a bad lacing or size is not refused.
    def test_blocks(self):
        # Damaged files fed to blocks.
        self.run_target('matroska_details.blocks', 'mkv', 'ebml', with_path('a.mkv', matroska_details.blocks))

    # Scenario: damaged files fed to frame_digests, asked for tracks 1 and 2. A failure means a crash or hang.
    def test_frame_digests(self):
        # Damaged files fed to frame_digests.
        self.run_target('matroska_details.frame_digests', 'mkv', 'ebml',
                        with_path('a.mkv', lambda path: matroska_details.frame_digests(path, {1: [], 2: []})))

    # Scenario: damaged files fed to attachment_data. A failure means an attachment size is trusted.
    def test_attachment_data(self):
        # Damaged files fed to attachment_data.
        self.run_target('matroska_details.attachment_data', 'mkv', 'ebml',
                        with_path('a.mkv', matroska_details.attachment_data))


# Protects the MPEG transport stream and broadcast guide readers (packets, programme tables, event guide text). A failure
# means one of them hangs, over-allocates, runs a program or raises something other than ValueError on damaged bytes.
class TransportParserTests(FuzzBase):
    # Builds seeds: a recording with a guide (as .ts and as .m2ts with 4 byte time stamps), section bodies, and text with various character set prefixes.
    @classmethod
    def make_seeds(cls):
        # Without the tools there are no seeds.
        if not TOOLS:
            # Leave the seed sets unset.
            return
        # A one-second recording, then a copy with a programme guide event added.
        plain = cls.folder / 'plain.ts'
        # Make a one-second recording.
        broadcast.make_recording(plain, seconds=1)
        # Path of the version with the guide.
        guide = cls.folder / 'guide.ts'
        # Imported here because only this fixture needs it.
        from datetime import datetime, timezone
        # One event: 6 May 2026, 20:30 UTC, 60 seconds long, with a short title and text.
        start = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
        # Add the guide event to a copy.
        broadcast.add_guide(plain, guide, events=[(start, 60, 4, [broadcast.short_event('News', 'Headlines')])])
        # The first 400 packets of 188 bytes (kept small so a run is quick).
        packets = guide.read_bytes()[:188 * 400]
        # The M2TS form puts 4 extra bytes in front of every 188 byte packet.
        m2ts = b''.join(b'\0\0\0\0' + packets[at:at + 188] for at in range(0, len(packets), 188))
        # Seeds: the packets, the M2TS form, empty, eight sync bytes, and five packets that are only a sync byte and zeros.
        cls.seeds['ts'] = [packets, m2ts, b'', b'\x47' * 8, (b'\x47' + b'\0' * 187) * 5]
        # Hand-built tables: an event table, a service table and a time table, then empty, 2 bytes and 64 counting bytes.
        sections = [broadcast.eit_section(1, [(start, 60, 4, [broadcast.short_event('News', 'Headlines')])]),
                    broadcast.sdt_section(1, 'Provider', 'Channel'), broadcast.tdt_section(start)]
        # Seeds for the section parsers.
        cls.seeds['section'] = sections + [b'', b'\0\0', bytes(range(64))]
        # Text strings starting with each DVB character set marker byte (plain, UTF-8, ISO 8859-x selection, UCS-2 and so on).
        cls.seeds['text'] = [b'\x00Plain', b'\x15\xe2\x82\xacUTF-8', b'\x10\x00\x05Latin', b'Pok\xc2\xe9mon' * 3,
                             b'\x11\x00A\x00B', b'\x1f\x01zz', b'']

    # Skips the tests when the tools are missing.
    def setUp(self):
        # Skip every test when the tools are missing.
        if not TOOLS:
            # Skip with a reason.
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    # Scenario: damaged streams fed to packet_layout (detects 188 or 192 byte packets). A failure means a crash.
    def test_packet_layout(self):
        # Damaged streams fed to packet_layout.
        self.run_target('ts_segments.packet_layout', 'ts', 'ts', _read(ts_segments.packet_layout))

    # Scenario: damaged streams fed to scan. A failure means a crash or hang.
    def test_scan(self):
        # Damaged streams fed to scan.
        self.run_target('ts_segments.scan', 'ts', 'ts', _read(lambda data: ts_segments.scan(data)))

    # Scenario: read_stamp (reads a time stamp) is tried at every 7th byte offset of the first 400 bytes. A failure means a short read crashes.
    def test_read_stamp(self):
        # Damaged streams fed to read_stamp at many offsets.
        self.run_target('ts_segments.read_stamp', 'ts', 'ts',
                        _read(lambda data: [ts_segments.read_stamp(data[at:]) for at in range(0, min(len(data), 400), 7)]))

    # Scenario: damaged streams fed to the private _cuts function. A failure means a crash.
    def test_cuts(self):
        # Damaged streams fed to _cuts.
        self.run_target('ts_segments._cuts', 'ts', 'ts', _read(ts_segments._cuts))

    # Scenario: damaged files fed to find_cuts through a file. A failure means a crash.
    def test_find_cuts(self):
        # Damaged files fed to find_cuts.
        self.run_target('ts_segments.find_cuts', 'ts', 'ts', with_path('a.ts', ts_segments.find_cuts))

    # Scenario: damaged text strings fed to decode_text (DVB text decoding). A failure means a UnicodeError leaks out or it crashes.
    def test_decode_text(self):
        # Damaged strings fed to decode_text.
        self.run_target('broadcast_guide.decode_text', 'text', 'ts', _read(broadcast_guide.decode_text))

    # Scenario: damaged streams fed to sections, once their packet layout is known. A failure means a crash.
    def test_sections(self):
        # Target: find the layout first, and only parse the sections when the layout is recognised.
        def call(data):
            # Find the packet layout.
            layout = ts_segments.packet_layout(data)
            # Only parse sections of a recognised layout.
            if layout:
                # Parse the sections.
                broadcast_guide.sections(data, *layout)
        # Run the fuzz loop.
        self.run_target('broadcast_guide.sections', 'ts', 'ts', _read(call))

    # Scenario: damaged streams fed to tags_of (the guide tags). A failure means a crash.
    def test_tags_of(self):
        # Same two-step target as test_sections.
        def call(data):
            # Find the packet layout.
            layout = ts_segments.packet_layout(data)
            # Only continue on a recognised layout.
            if layout:
                # Read the tags.
                broadcast_guide.tags_of(data, *layout)
        # Run the fuzz loop.
        self.run_target('broadcast_guide.tags_of', 'ts', 'ts', _read(call))

    # Scenario: damaged files fed to read_file (whole guide reader). A failure means a crash.
    def test_read_file(self):
        # Damaged files fed to read_file.
        self.run_target('broadcast_guide.read_file', 'ts', 'ts', with_path('a.ts', broadcast_guide.read_file))

    # Scenario: damaged section bodies fed to descriptors. NOTE: the target label says 'descriptors' while the test name says section_bodies.
    def test_section_bodies(self):
        # Helper: parse descriptors.
        def call(data):
            # Parse the descriptors.
            broadcast_guide.descriptors(data)
        # Run the fuzz loop.
        self.run_target('broadcast_guide.descriptors', 'section', 'ts', _read(call))

    # Scenario: damaged files fed to transport_start. A failure means a crash.
    def test_transport_start(self):
        # Damaged files fed to transport_start.
        self.run_target('remux_helper.transport_start', 'ts', 'ts', with_path('a.ts', remux_helper.transport_start))

    # Scenario: damaged files fed to raw_packets (a generator, drained by list). RuntimeError is also accepted as a plain refusal.
    def test_raw_packets(self):
        # Damaged files fed to raw_packets.
        self.run_target('remux_helper.raw_packets', 'ts', 'ts', with_path('a.ts', lambda path: list(remux_helper.raw_packets(path))),
                        plain=(RuntimeError,))

    # Scenario: damaged files fed to pmt_pids (programme map table). RuntimeError is also accepted as a plain refusal.
    def test_pmt_pids(self):
        # Damaged files fed to pmt_pids.
        self.run_target('remux_helper.pmt_pids', 'ts', 'ts', with_path('a.ts', remux_helper.pmt_pids),
                        plain=(RuntimeError,))


# Protects the SEI message reader (SEI units carry extra data such as HDR10 mastering display values) for H.264 and HEVC.
# A failure means damaged units make it crash or read past the end. No tools are needed: the seeds are built by hand.
class SeiParserTests(FuzzBase):
    """The reader of HDR10 messages in H.264 and HEVC SEI units (#193, D-097)."""

    # Builds seeds: a valid HDR10 message body (mastering display 24 bytes, light level 4 bytes), a message with long-form size bytes, and tiny ones.
    @classmethod
    def make_seeds(cls):
        # 24 bytes of mastering display data (values do not matter) and 4 bytes of content light level.
        mastering = bytes(range(24))
        # The 4 byte light level.
        light = bytes((3, 232, 1, 144))
        # Message 137 (mastering display) of 24 bytes, message 144 (light level) of 4 bytes, then the stop bit 0x80.
        body = bytes((137, 24)) + mastering + bytes((144, 4)) + light + b'\x80'
        # H.264 seeds start with NAL header 0x06 (SEI). The second uses 255 bytes in the size field (long form) and an emulation prevention byte sequence (0 0 3).
        cls.seeds['h264'] = [b'\x06' + body, b'\x06' + bytes((255, 255, 1, 3, 0, 0, 3, 1)) + b'\x80', b'\x06', b'']
        # HEVC SEI units have a 2 byte NAL header (0x4E 0x01 is a prefix SEI).
        cls.seeds['hevc'] = [b'\x4e\x01' + body, b'\x4e\x01\x89\x18' + bytes(5), b'\x4e', b'']

    # Scenario: damaged H.264 units fed to sei_hdr_payloads with codec flag 1. A failure means a crash.
    def test_h264_unit(self):
        # Fuzz the H.264 form.
        self.run_target('remux_helper.sei_hdr_payloads/h264', 'h264', 'plain',
                        _read(remux_helper.sei_hdr_payloads, 1))

    # Scenario: damaged HEVC units fed to sei_hdr_payloads with codec flag 2. A failure means a crash.
    def test_hevc_unit(self):
        # Fuzz the HEVC form.
        self.run_target('remux_helper.sei_hdr_payloads/hevc', 'hevc', 'plain',
                        _read(remux_helper.sei_hdr_payloads, 2))


# Protects every chapter reader, importer and writer (package C2, D-092) against damaged text and files. A failure means
# one of them hangs, runs a program, or raises an error other than a plain ValueError.
class ChapterParserTests(FuzzBase):
    """The chapter readers and importers (package C2, D-092): Matroska XML, OGM, CUE, plain lists, Vorbis comments and
    the MP4 chapter tracks. They never run a program and stop with a plain ValueError."""

    # Builds seeds for every chapter format: XML, text lists, language tags, ID3 tags (MP3), FLAC metadata, and (with the tools) MP4 and sound files.
    @classmethod
    def make_seeds(cls):
        # Matroska chapter XML: rich, ordered-edition, an empty Chapters element, empty input, and one with a UTF-8 byte order mark.
        cls.seeds['xml'] = [chapter_fixtures.RICH.encode(), chapter_fixtures.ORDERED.encode(), b'<Chapters/>', b'',
                            b'\xef\xbb\xbf<Chapters><EditionEntry/></Chapters>']
        # Text chapter formats: OGM (CHAPTERnn=), CUE sheet, a plain "time title" list, empty, and one with a BOM and Windows line ends.
        cls.seeds['text'] = [b'CHAPTER01=00:00:00.000\nCHAPTER01NAME=One\nCHAPTER02=00:01:00.500\nCHAPTER02NAME=Two\n',
                             b'FILE "a.wav" WAVE\n  TRACK 01 AUDIO\n    TITLE "One"\n    INDEX 01 00:00:00\n'
                             b'  TRACK 02 AUDIO\n    TITLE "Two"\n    INDEX 01 03:20:37\n',
                             b'0:00 Intro\n1:02:03.5 - Long part\n[2:00:00] End\n', b'', b'\xef\xbb\xbf0:00 x\r\n']
        # Language tags (BCP 47): valid ones of many shapes, deprecated forms, and malformed ones like '-' and 'en--ZA'.
        cls.seeds['tags'] = [b'en', b'en-ZA', b'zh-Hant-TW', b'de-CH-1996', b'zh-cmn-Hans', b'i-klingon', b'x-private',
                             b'en-u-ca-gregory-x-a', b'sr-Latn-RS', b'es-419', b'hbs', b'', b'-', b'en--ZA']
        # Builds one ID3v2 frame: 4 letter id, 4 byte size, 2 flag bytes, body.
        def id3_frame(identifier, body):
            # The frame is the identifier, the size, two zero flag bytes and the body.
            return identifier + len(body).to_bytes(4, 'big') + b'\0\0' + body
        # A CHAP frame (element id "chp0", start 0 ms, end 2000 ms, offsets unused as 0xFFFFFFFF) with an embedded title frame.
        chap = (b'chp0\0' + struct.pack('>IIII', 0, 2000, 0xFFFFFFFF, 0xFFFFFFFF) + id3_frame(b'TIT2', b'\x00One'))
        # A tag body with a title, a rating (POPM), the chapter and a table of contents (CTOC) frame.
        frames = (id3_frame(b'TIT2', b'\x00Title') + id3_frame(b'POPM', b'a\0\xc4\0\0\0\7') + id3_frame(b'CHAP', chap)
                  + id3_frame(b'CTOC', b'toc\0\x03\x01chp0\0'))
        # The tag size field counts frames plus 32 bytes of padding.
        size = len(frames) + 32
        # "ID3" v2.3 header, size as four 7-bit bytes (syncsafe), frames, padding; then a bare "ID3" and empty input.
        cls.seeds['id3'] = [b'ID3\x03\0\0' + bytes([0, 0, size >> 7 & 127, size & 127]) + frames + b'\0' * 32, b'ID3', b'']
        # FLAC: marker, a 34 byte stream info block, a last-block comment header, then a bare marker and empty input.
        cls.seeds['flacmeta'] = [b'fLaC\x00\x00\x00\x22' + b'\0' * 34 + b'\x84\x00\x00\x08' + b'\x00\x00\x00\x00' * 2,
                                 b'fLaC', b'']
        # The next seeds are real files, so they need the tools.
        if TOOLS:
            # Path of the MP4 seed.
            seed = cls.folder / 'seed.mp4'
            # An MP4 with a flat list of chapters, made by the chapter fixtures.
            chapter_fixtures.flat_mp4(cls.folder, 'seed.mp4', source=media_fixtures.make_clip(
                cls.folder / 'src.mp4', seconds=1))
            # Seeds: the whole MP4, empty input and a bare ftyp.
            cls.seeds['mp4'] = [seed.read_bytes(), b'', box(b'ftyp', b'isom\0\0\0\0')]
            # Vorbis comment chapter tags (CHAPTERnnn and CHAPTERnnnNAME) for the sound files.
            comments = []
            # Number each chapter from 1.
            for number, (start, _, title) in enumerate(chapter_fixtures.FLAT, 1):
                # Each chapter gets a time tag and a name tag.
                comments += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                             '-metadata', f'CHAPTER{number:03d}NAME={title}']
            # Collects the sound files.
            sound = []
            # One FLAC and one Opus file carrying those comments.
            for extension, codec in (('flac', 'flac'), ('opus', 'libopus')):
                # Path of this sound file.
                path = cls.folder / f'seed.{extension}'
                # Make a one-second sine tone with those tags.
                media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                                   'sine=d=1', '-c:a', codec, *comments, path)
                # Keep its bytes as a seed.
                sound.append(path.read_bytes())
            # Plus bare format markers: FLAC and Ogg.
            cls.seeds['sound'] = sound + [b'fLaC', b'OggS']

    # Scenario: random text fed to every language tag function (checks, legacy codes, parts, canonical form).
    # A failure means a malformed tag crashes a function that should say it is invalid.
    def test_language_tags(self):
        # Target: decode the bytes (bad bytes become replacement characters) and run each function on the text.
        def call(data):
            # Decode with replacement characters, so any bytes become text.
            text = data.decode('utf-8', 'replace')
            # Check the tag and report a problem if any.
            language_tags.problem(text)
            # Both old three letter code forms (bibliographic and terminologic).
            for form in ('bibliographic', 'terminologic'):
                # Look up the legacy code in this form.
                language_tags.legacy_code(text, form)
            # parts() may legitimately refuse with ValueError; that is not a finding here.
            try:
                # Split into parts.
                language_tags.parts(text)
            # A ValueError from parts is a plain refusal.
            except ValueError:
                # Nothing to do.
                pass
            # Normalise the case.
            chapters.case_tag(text)
            # Check validity.
            chapters.valid_language(text)
            # Make the canonical form.
            language_tags.canonical(text)
        # Run the fuzz loop.
        self.run_target('language_tags.canonical', 'tags', 'plain', _read(call))

    # Scenario: damaged Matroska chapter XML fed to from_matroska_xml. A failure means a crash (such as an XML error that is not a ValueError).
    def test_matroska_xml(self):
        # Run the fuzz loop.
        self.run_target('chapters.from_matroska_xml', 'xml', 'plain', _read(chapters.from_matroska_xml))

    # Scenario: damaged OGM chapter text. A failure means a crash or hang.
    def test_ogm(self):
        # Run the fuzz loop.
        self.run_target('chapters.parse_ogm', 'text', 'plain', _read(chapters.parse_ogm))

    # Scenario: damaged CUE sheet text. A failure means a crash or hang.
    def test_cue(self):
        # Run the fuzz loop.
        self.run_target('chapters.parse_cue', 'text', 'plain', _read(chapters.parse_cue))

    # Scenario: damaged plain chapter lists. A failure means a crash or hang.
    def test_plain_list(self):
        # Run the fuzz loop.
        self.run_target('chapters.parse_plain', 'text', 'plain', _read(chapters.parse_plain))

    # Scenario: guess_kind picks a format and import_text imports with it. A failure means a wrong guess leads to a crash.
    def test_guess_and_import(self):
        # Target: the folder argument is unused here.
        def both(data, folder):
            # Guess the format from the bytes.
            kind = chapters.guess_kind(data)
            # Import with the guessed format.
            chapters.import_text(data, kind)
        # Run the fuzz loop.
        self.run_target('chapters.import_text', 'text', 'plain', both)

    # Scenario: damaged ID3 tags are read and chapter frames are built into them. A failure means a bad tag size crashes the MP3 chapter writer.
    def test_id3_tags_and_the_mp3_chapter_writer(self):
        # Helper: read and write the tag.
        def both(data, folder):
            # Read the (damaged) tag: version, existing frames, and a third value that is not needed.
            version, frames, _ = chapter_sound.read_tag(data)
            # Two chapters in nanoseconds; the second has no end yet.
            rows = [(0, 1_000_000_000, 'One'), (1_500_000_000, None, 'Two')]
            # Fill the missing end with 2 s so the writer receives complete rows.
            rows = [(a, b if b is not None else 2_000_000_000, c) for a, b, c in rows]
            # Use ID3 version 4 when the tag did not say.
            chapter_sound.chapter_frames(rows, frames, version or 4)
        # Run the fuzz loop.
        self.run_target('chapter_sound.chapter_frames', 'id3', 'plain', both)

    # Scenario: damaged FLAC metadata is rewritten with one chapter. struct.error is accepted as a plain refusal. A failure means another crash.
    def test_flac_metadata_blocks_and_the_comment_writer(self):
        # Helper: rewrite the FLAC metadata.
        def both(data, folder):
            # The input file.
            path = folder / 'a.flac'
            # Write the input.
            path.write_bytes(data)
            # The output file.
            target = folder / 'b.flac'
            # Remove any earlier output.
            target.unlink(missing_ok=True)
            # Rewrite the FLAC with one chapter.
            chapter_sound.write_flac(path, target, [(0, None, 'One')])
        # Run the fuzz loop, accepting struct.error as a refusal.
        self.run_target('chapter_sound.write_flac', 'flacmeta', 'plain', both, plain=(struct.error,))

    # Scenario: any chapter document the reader accepts is then written in every output format. A failure means the
    # writers are not as tolerant as the reader (the reader makes a document the writer cannot handle).
    def test_the_chapter_writers_accept_any_document_the_reader_can_make(self):
        # Helper: write the document in every format.
        def write(data, folder):
            # Read the document, give every chapter a unique id, and write Matroska XML.
            document = chapters.from_matroska_xml(data)
            # Give each chapter an id.
            chapters.fill_uids(document)
            # Write the XML text.
            chapters.matroska_xml_text(document)
            # Each output kind flattens the document to rows and a language list.
            for output in ('mp4', 'mp3', 'flac', 'mkv'):
                # Flatten the chapters for this output.
                rows, languages = chapters.plain_list(document, output)
                # Each row has a start, end and names by language.
                for start, end, names in rows:
                    # Make the MP4 text sample for the first language.
                    chapter_mp4.text_sample(names[languages[0]])
                    # Pack the first language code.
                    chapter_mp4.packed_language(languages[0])
            # And the two text exports.
            chapters.export_ogm(document)
            # Write the plain text export.
            chapters.export_plain(document)
        # Run the fuzz loop.
        self.run_target('chapters.writers', 'xml', 'plain', write)

    # Scenario: damaged MP4 files fed to read_mp4 (chapter tracks). Skipped without the tools. A failure means a crash.
    def test_mp4_chapters(self):
        # Skip without the tools.
        if not TOOLS:
            # Skip with a reason.
            self.skipTest('FFmpeg and MKVToolNix are not installed')
        # Run the fuzz loop.
        self.run_target('chapter_files.read_mp4', 'mp4', 'box', with_path('a.mp4', chapter_files.read_mp4))

    # Scenario: damaged FLAC and Ogg files fed to read_vorbis. Skipped without the tools. A failure means a crash.
    def test_vorbis_comments(self):
        # Skip without the tools.
        if not TOOLS:
            # Skip with a reason.
            self.skipTest('FFmpeg and MKVToolNix are not installed')
        # Run the fuzz loop.
        self.run_target('chapter_files.vorbis_comments', 'sound', 'plain', with_path('a.flac', chapter_files.read_vorbis))


# Protects each fault the fuzzing once found: the smallest damaged input that triggered it, and the plain message it must
# now give. A failure means a fixed fault has come back (a struct error or similar escaped again).
class RegressionTests(unittest.TestCase):
    """The minimal damaged input of each fault the fuzzing found, with the plain message it must now give."""

    # Gives each test a private folder, removed afterwards (addCleanup with True means ignore_errors).
    def setUp(self):
        # Make the private folder.
        self.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-reg-'))
        # Remove it after the test.
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Test helper: writes bytes to a file in the private folder and returns its path.
    def write(self, name, data):
        # The file path.
        path = self.folder / name
        # Write the data.
        path.write_bytes(data)
        # Give back the path.
        return path

    # Scenario: three box headers that stop short (3 bytes, a size 16 box with 3 bytes after it, a 64-bit size marker with too few bytes).
    # A failure means a struct.error escapes instead of a ValueError mentioning the box.
    def test_a_box_header_cut_short_is_refused_not_a_struct_error(self):
        # Each cut-short input.
        for data in (b'\x00\x00\x00', b'\x00\x00\x00\x10ftypisom' + b'\x00\x00\x00', b'\x00\x00\x00\x01moov\x00'):
            # Write it as a file.
            path = self.write('a.mp4', data)
            # Open it and expect a ValueError.
            with open(path, 'rb') as file, self.assertRaises(ValueError) as caught:
                # Walk the boxes.
                list(library_metadata.find_boxes(file, 0, len(data)))
            # The message mentions a box.
            self.assertIn('box', str(caught.exception))

    # Scenario: one empty box followed by 3 trailing bytes. Zero bytes are accepted as padding; a non-zero byte is refused.
    # A failure means trailing junk is silently ignored, or padding is refused.
    def test_a_few_stray_bytes_after_the_last_metadata_box_are_refused_unless_zero(self):
        # One empty box.
        good = library_metadata.box(b'free', b'')
        # With three zero bytes after it, the box is accepted.
        self.assertEqual(list(library_metadata.atoms(good + b'\0\0\0')), [(b'free', b'')])
        # With a non-zero byte the parser must refuse.
        with self.assertRaises(ValueError):
            # Walk the boxes.
            list(library_metadata.atoms(good + b'\0\0\1'))

    # Scenario: an ftyp plus a moov that holds an empty trak and no movie header (mvhd). The three readers must say "damaged".
    def test_a_movie_with_no_header_box_is_refused_plainly(self):
        # An ftyp box and a moov box holding one empty trak.
        data = library_metadata.box(b'ftyp', b'isom\0\0\0\0') + library_metadata.box(
            b'moov', library_metadata.box(b'trak', b''))
        # Write it.
        path = self.write('a.mov', data)
        # Each reader of the movie header.
        for function in (recording_details.inventory, mp4_edits.hidden_pictures, library_metadata.sample_counts):
            # Expect a ValueError.
            with self.assertRaises(ValueError) as caught:
                # Call the reader.
                function(path)
            # The message says the file is damaged; the function name is shown in a failure.
            self.assertIn('damaged', str(caught.exception), function.__name__)

    # Scenario: transport packets whose pointer field points beyond the packet. A failure means pmt_pids reads off the end or raises a different error.
    def test_a_programme_table_packet_with_no_table_is_refused_plainly(self):
        # The pointer field says the table starts 183 bytes in, which is past the end of the packet.
        # Header: sync 0x47, payload-unit-start with PID 0, payload only; then the pointer byte 183 and 183 bytes of 0xFF filler.
        packet = bytes([0x47, 0x40, 0x00, 0x10, 183]) + b'\xff' * 183
        # Expect a ValueError.
        with self.assertRaises(ValueError) as caught:
            # Five identical packets.
            remux_helper.pmt_pids(self.write('a.ts', packet * 5))
        # The message says the programme table is missing.
        self.assertIn('programme table', str(caught.exception))

    # Scenario: a video track whose sample table has no size table (stsz). A failure means sample_counts raises KeyError or similar instead of a ValueError naming the sample sizes.
    def test_a_track_with_no_size_table_is_refused_plainly(self):
        # trak > mdia > (hdlr "vide", minf > stbl > stsd only).
        track = library_metadata.box(b'trak', library_metadata.box(b'mdia', library_metadata.box(
            b'hdlr', b'\0' * 8 + b'vide' + b'\0' * 12) + library_metadata.box(b'minf', library_metadata.box(
                b'stbl', library_metadata.box(b'stsd', b'\0' * 8)))))
        # The movie index holds just this track.
        data = library_metadata.box(b'ftyp', b'isom\0\0\0\0') + library_metadata.box(b'moov', track)
        # Expect a ValueError.
        with self.assertRaises(ValueError) as caught:
            # Ask for the sample counts.
            library_metadata.sample_counts(self.write('a.mp4', data))
        # The message names the missing sample sizes.
        self.assertIn('sample sizes', str(caught.exception))


# Protects the fuzz harness itself: if it stopped noticing a kind of fault (error, hang, memory, program, Unicode error),
# every other test in this file would pass without proving anything. A failure means the harness has gone blind to that fault.
class HarnessTests(unittest.TestCase):
    """The harness itself must notice each kind of fault."""

    # Test helper: runs one target function once through FuzzBase.call in single-call mode (collect=False), so a problem fails at once.
    def run_one(self, function, data=b'x'):
        # FuzzBase('run_target') builds a test case object without running a test; it only needs a folder.
        case = FuzzBase('run_target')
        # A private folder.
        case.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-self-'))
        # Remove it afterwards.
        self.addCleanup(shutil.rmtree, case.folder, True)
        # One call in single-call mode.
        case.call('self', 0, data, function)

    # Scenario: a target raising a plain ValueError. A failure means correct refusals are reported as faults.
    def test_a_plain_value_error_is_accepted(self):
        # Target that refuses.
        def refuse(data, folder):
            # A plain refusal.
            raise ValueError('The file is damaged.')
        # Must be accepted.
        self.run_one(refuse)

    # Scenario: a target raising IndexError. A failure means unplanned crashes go unnoticed.
    def test_another_error_is_a_finding(self):
        # Target that crashes.
        def crash(data, folder):
            # Raise an unplanned error.
            raise IndexError('x')
        # Expect a failure.
        with self.assertRaises(AssertionError) as caught:
            # Run the crash.
            self.run_one(crash)
        # The type name is in the message.
        self.assertIn('IndexError', str(caught.exception))

    # Scenario: a target that loops for ever, with the call limit lowered to 0.2 s. A failure means hangs go unnoticed.
    def test_a_hang_is_a_finding(self):
        # Target that hangs.
        def hang(data, folder):
            # Loop for ever.
            while True:
                # Do nothing in each pass.
                pass
        # Patch the module-level CALL_LIMIT (the test module itself is found through sys.modules).
        with unittest.mock.patch.object(sys.modules[__name__], 'CALL_LIMIT', 0.2):
            # Expect a failure.
            with self.assertRaises(AssertionError) as caught:
                # Run it.
                self.run_one(hang)
        # The message says it did not finish.
        self.assertIn('did not finish', str(caught.exception))

    # Scenario: a target that allocates 100 MiB for a 1 byte input. A failure means memory hogs go unnoticed.
    def test_memory_use_is_a_finding(self):
        # Target that allocates much memory.
        def hog(data, folder):
            # Stored on self so the memory stays allocated until after the peak is read.
            self.keep = bytearray(100 << 20)
        # Expect a failure.
        with self.assertRaises(AssertionError) as caught:
            # Run it.
            self.run_one(hog)
        # The message gives megabytes.
        self.assertIn('MB', str(caught.exception))

    # Scenario: a target that tries to run the program "true". A failure means a parser could start programs unnoticed.
    def test_running_a_program_is_a_finding(self):
        # Target that runs a program.
        def run(data, folder):
            # Try to run a program.
            subprocess.run(['true'])
        # Expect a failure.
        with self.assertRaises(AssertionError) as caught:
            # Run it.
            self.run_one(run)
        # The message says it ran another program.
        self.assertIn('another program', str(caught.exception))

    # Scenario: a target that raises UnicodeDecodeError (a subclass of ValueError). A failure means the Unicode exemption leaks back in.
    def test_a_unicode_error_is_a_finding(self):
        # Target that raises a UnicodeDecodeError.
        def decode(data, folder):
            # Decoding 0xFF as UTF-8 raises UnicodeDecodeError.
            b'\xff'.decode('utf-8')
        # Expect a failure.
        with self.assertRaises(AssertionError) as caught:
            # Run it.
            self.run_one(decode)
        # The message says UnicodeError.
        self.assertIn('UnicodeError', str(caught.exception))

    # Scenario: the same random seed used twice. A failure means a finding could not be repeated from its seed.
    def test_the_same_seed_gives_the_same_damage(self):
        # Three damaged copies with seed 5.
        first = [mutate(random.Random(5), b'\x00' * 64 + b'moov' * 8, 'box') for _ in range(3)]
        # The same again with the same seed.
        second = [mutate(random.Random(5), b'\x00' * 64 + b'moov' * 8, 'box') for _ in range(3)]
        # The two lists must be equal.
        self.assertEqual(first, second)


# Run the tests when this file is executed directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the tests of this file.
    unittest.main()
