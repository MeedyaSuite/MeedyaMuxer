# Damaged and random input for the parsers that read untrusted bytes (#190, docs/plans/issues-187-196.md B1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Each parser is fed mutated copies of small generated files. It must either answer or stop with a ValueError that
says what is damaged; it must not hang, fill memory, raise any other error, or run another program.

Bounded: every target stops after MEEDYA_FUZZ_ITERATIONS inputs (default 60) or MEEDYA_FUZZ_SECONDS (default 3),
whichever comes first. MEEDYA_FUZZ_SEED changes the random sequence. Offline; nothing leaves the temporary folder.
A failure names the target, the seed, the iteration and the input (base64 when under 4 KB, else a file in the
temporary folder), so it can be repeated.
"""
import base64
import os
from pathlib import Path
import random
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as broadcast
import broadcast_guide
import chapter_files
import chapter_mp4
import chapter_sound
import chapter_fixtures
import chapters
import language_tags
import library_metadata
import matroska_details
import matroska_fixtures
import media_fixtures
import mp4_edits
import picture_shapes
import recording_details
import remux_helper
import ts_segments

ITERATIONS = int(os.environ.get('MEEDYA_FUZZ_ITERATIONS', '60'))
SECONDS = float(os.environ.get('MEEDYA_FUZZ_SECONDS', '3'))
SEED = int(os.environ.get('MEEDYA_FUZZ_SEED', '190'))
CALL_LIMIT = 2.0
MEMORY_FLOOR = 64 << 20
TOOLS = shutil.which('ffmpeg') and shutil.which('ffprobe') and shutil.which('mkvmerge')
BOX_NAMES = (b'moov', b'trak', b'stsd', b'stsz', b'stco', b'co64', b'stts', b'ctts', b'stsc', b'elst', b'udta', b'meta',
             b'ilst', b'mvhd', b'tkhd', b'mdhd', b'mdia', b'minf', b'stbl', b'hdlr', b'keys', b'edts', b'avc1', b'mp4a')


class Finding(AssertionError):
    pass


def box(kind, data):
    return struct.pack('>I4s', len(data) + 8, kind) + data


def mutate(rng, data, kind):
    """One damaged copy of data. kind is 'box', 'ebml' or 'ts' and picks the structure-aware changes."""
    data = bytearray(data)
    for _ in range(rng.choice((1, 1, 2, 3))):
        if not data:
            data += bytes(rng.randrange(256) for _ in range(rng.randrange(1, 16)))
        way = rng.randrange(9)
        if way == 0:
            for _ in range(rng.randrange(1, 9)):
                data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
        elif way == 1:
            at = rng.randrange(len(data))
            fill = rng.choice((0x00, 0xFF, 0x7F, 0x80, 0x01))
            for place in range(at, min(len(data), at + rng.randrange(1, 5))):
                data[place] = fill
        elif way == 2 and kind == 'box':
            places = [at - 4 for name in BOX_NAMES for at in _all(data, name) if at >= 4]
            if places:
                at = rng.choice(places)
                size = rng.choice((0, 1, 7, 8, len(data), len(data) + 1, 0xFFFFFFFF))
                data[at:at + 4] = struct.pack('>I', size)
        elif way == 3 and kind == 'ebml':
            at = rng.randrange(len(data))
            data[at:at + 1] = rng.choice((b'\xff', b'\x01\xff\xff\xff\xff\xff\xff\xff', b'\x01\x00\x00\x00\x00\x00\x00\x00'))
        elif way == 4:
            del data[rng.randrange(len(data)):]
        elif way == 5:
            at = rng.randrange(len(data))
            piece = data[at:at + rng.randrange(1, 64)]
            data[at:at] = piece
        elif way == 6:
            at = rng.randrange(len(data) + 1)
            data[at:at] = bytes(rng.randrange(256) for _ in range(rng.randrange(1, 32)))
        elif way == 7 and kind == 'ts':
            how = rng.randrange(4)
            if how == 0:
                del data[:rng.randrange(1, 4)]
            elif how == 1:
                for _ in range(rng.randrange(1, 6)):
                    data[rng.randrange(len(data) // 188 + 1) * 188 % len(data)] = rng.randrange(256)
            elif how == 2 and len(data) >= 188:
                packet = rng.randrange(len(data) // 188) * 188
                data[packet + 3] |= 0x30
                data[packet + 4] = rng.choice((183, 184, 200, 255))
            else:
                # a section length longer than what is left
                at = data.find(b'\x00\x00\xb0')
                if at >= 0 and at + 3 < len(data):
                    data[at + 1:at + 3] = bytes((0xB0 | rng.randrange(16), rng.randrange(256)))
        elif way == 8 and len(data) > 4:
            at = rng.randrange(len(data) - 3)
            data[at:at + 4] = struct.pack('>I', rng.choice((0, 1, 2, 255, 65535, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF)))
    return bytes(data)


def _all(data, name):
    at = data.find(name)
    while at >= 0:
        yield at
        at = data.find(name, at + 1)


class Timeout(Exception):
    pass


def _alarm(_signal, _frame):
    raise TimeoutError('the call did not finish')


def refuse_programs(*_arguments, **_keywords):
    raise AssertionError('runs a program')


class FuzzBase(unittest.TestCase):
    """Subclasses hold TARGETS: {name: (seed key, structure kind, function(input_bytes, folder))}."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-'))
        cls.seeds = {}
        cls.make_seeds()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, ignore_errors=True)

    @classmethod
    def make_seeds(cls):
        pass

    def run_target(self, name, seed_key, kind, function, plain=()):
        rng = random.Random(f'{SEED}:{name}')
        started = time.monotonic()
        seeds = self.seeds[seed_key]
        self.found = {}
        for iteration in range(ITERATIONS):
            if time.monotonic() - started > SECONDS:
                break
            original = seeds[iteration % len(seeds)]
            data = original if iteration < len(seeds) else mutate(rng, original, kind)
            self.call(name, iteration, data, function, collect=True, plain=plain)
        if self.found:
            self.fail('\n'.join(list(self.found.values())[:5]))

    def call(self, name, iteration, data, function, collect=False, plain=()):
        tracemalloc.start()
        tracemalloc.reset_peak()
        previous = signal.signal(signal.SIGALRM, _alarm)
        problem = None
        try:
            with unittest.mock.patch.object(subprocess, 'run', refuse_programs), \
                    unittest.mock.patch.object(subprocess, 'Popen', refuse_programs), \
                    unittest.mock.patch.object(subprocess, 'check_output', refuse_programs):
                signal.setitimer(signal.ITIMER_REAL, CALL_LIMIT)
                try:
                    function(data, self.folder)
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
        except AssertionError as error:
            if str(error) == 'runs a program':
                problem = 'it runs another program'
            else:
                problem = f'AssertionError: {error}'
        except TimeoutError:
            problem = f'it did not finish in {CALL_LIMIT} s'
        except UnicodeError as error:
            problem = f'UnicodeError (not a plain message): {error}'
        except ValueError:
            pass
        except plain:
            pass
        except Exception as error:
            problem = f'{type(error).__name__}: {error}'
        finally:
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            signal.signal(signal.SIGALRM, previous)
        if problem is None and peak > max(MEMORY_FLOOR, 50 * len(data)):
            problem = f'it used {peak >> 20} MB for {len(data)} bytes'
        if problem:
            where = (base64.b64encode(data).decode() if len(data) < 4096 else
                     str(self.save(name, iteration, data)))
            message = f'{name}: {problem}. seed {SEED}, iteration {iteration}, input {where}'
            if not collect:
                self.fail(message)
            self.found.setdefault(problem[:80], message)

    def save(self, name, iteration, data):
        path = self.folder / f'finding-{name}-{iteration}.bin'
        path.write_bytes(data)
        return path

    def path_of(self, data, folder, name):
        path = folder / name
        path.write_bytes(data)
        return path


def _read(function, *rest):
    def call(data, folder):
        function(data, *rest)
    return call


def _drain(value):
    if hasattr(value, '__next__'):
        for _ in value:
            pass
    return value


def with_path(name, function):
    def call(data, folder):
        path = folder / name
        path.write_bytes(data)
        _drain(function(path))
    return call


def with_file(function):
    def call(data, folder):
        path = folder / 'file.bin'
        path.write_bytes(data)
        with open(path, 'rb') as file:
            _drain(function(file))
    return call


def plain(function):
    """The harness's own walk down to a box may meet a missing box; that is the file's damage, not the target's."""
    def call(data, folder):
        try:
            function(data, folder)
        except KeyError as error:
            raise ValueError('a box is missing') from error
    return call


def on_tracks(function):
    """function(track) for every track box dictionary of a movie read by mp4_edits.read_movie."""
    def call(data, folder):
        path = folder / 'movie.mp4'
        path.write_bytes(data)
        movie = mp4_edits.read_movie(path)
        for _, _, boxes in mp4_edits._tracks(movie or []):
            _drain(function(boxes))
    return plain(call)


def stbl_of(data, folder):
    """picture_shapes.sample_table on the sample table of the first track of a file."""
    path = folder / 'movie.mp4'
    path.write_bytes(data)
    with open(path, 'rb') as file:
        movie = library_metadata.mp4_movie_index(file)[2]
    for kind, track in movie:
        if kind == b'trak':
            mdia = dict(library_metadata.atoms(dict(library_metadata.atoms(track))[b'mdia']))
            minf = dict(library_metadata.atoms(mdia[b'minf']))
            picture_shapes.sample_table(list(library_metadata.atoms(minf[b'stbl'])))
            return


class BoxParserTests(FuzzBase):
    @classmethod
    def make_seeds(cls):
        if not TOOLS:
            return
        movie = ()
        for suffix, extra in (('mp4', ()), ('mov', ('-tag:v', 'avc1'))):
            path = cls.folder / f'seed.{suffix}'
            chapters = cls.folder / 'chapters.txt'
            chapters.write_text(';FFMETADATA1\ntitle=Seed\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=500\ntitle=One\n'
                                '[CHAPTER]\nTIMEBASE=1/1000\nSTART=500\nEND=1000\ntitle=Two\n')
            cover = cls.folder / 'cover.png'
            media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=16x16',
                               '-frames:v', '1', cover)
            media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                               'testsrc2=s=64x48:r=10:d=1', '-f', 'lavfi', '-i', 'anoisesrc=r=44100:d=1',
                               '-i', chapters, *(('-i', cover) if suffix == 'mp4' else ()),
                               '-map', '0', '-map', '1', *(('-map', '3', '-disposition:v:1', 'attached_pic')
                                                          if suffix == 'mp4' else ()),
                               '-map_metadata', '2', '-metadata', 'artist=Seed', '-metadata', 'comment=text',
                               '-c:v', 'libx264', '-c:a', 'aac', *(('-c:v:1', 'png') if suffix == 'mp4' else ()),
                               *extra, path)
            movie += (path.read_bytes(),)
        tiny = (b'', b'\x00' * 8, box(b'free', b''), box(b'ftyp', b'isom\0\0\0\0isom'),
                box(b'ftyp', b'isom\0\0\0\0') + box(b'moov', box(b'mvhd', b'\0' * 100)))
        cls.seeds['box'] = list(movie) + list(tiny)
        # A seed that is only the movie index, for the in-memory readers.
        cls.seeds['index'] = [data[data.find(b'moov') - 4:] if b'moov' in data else data for data in movie]

    def setUp(self):
        if not TOOLS:
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    def test_atoms(self):
        self.run_target('library_metadata.atoms', 'index', 'box', _read(lambda data: list(library_metadata.atoms(data))))

    def test_find_boxes(self):
        self.run_target('library_metadata.find_boxes', 'box', 'box',
                        with_file(lambda file: list(library_metadata.find_boxes(file, 0, file.seek(0, 2)))))

    def test_mp4_movie_index(self):
        self.run_target('library_metadata.mp4_movie_index', 'box', 'box', with_file(library_metadata.mp4_movie_index))

    def test_mp4_track_properties(self):
        self.run_target('library_metadata.mp4_track_properties', 'box', 'box',
                        with_path('a.mp4', library_metadata.mp4_track_properties))

    def test_mp4_cover_details(self):
        self.run_target('library_metadata.mp4_cover_details', 'box', 'box',
                        with_path('a.mp4', library_metadata.mp4_cover_details))

    def test_read_apple_tags(self):
        self.run_target('library_metadata.read_apple_tags', 'box', 'box',
                        with_path('a.mp4', library_metadata.read_apple_tags))

    def test_sample_counts(self):
        self.run_target('library_metadata.sample_counts', 'box', 'box',
                        with_path('a.mp4', library_metadata.sample_counts))

    def test_read_movie(self):
        self.run_target('mp4_edits.read_movie', 'box', 'box', with_path('a.mp4', mp4_edits.read_movie))

    def test_uneven_tracks(self):
        self.run_target('mp4_edits.uneven_tracks', 'box', 'box', with_path('a.mp4', mp4_edits.uneven_tracks))

    def test_make_fast_start(self):
        def attempt(path):
            target = path.with_name('fast-out.mp4')
            target.unlink(missing_ok=True)
            try:
                return mp4_edits.make_fast_start(path, target, 4096)
            finally:
                target.unlink(missing_ok=True)
        self.run_target('mp4_edits.make_fast_start', 'box', 'box', with_path('a.mp4', attempt))

    def test_hidden_pictures(self):
        self.run_target('mp4_edits.hidden_pictures', 'box', 'box', with_path('a.mp4', mp4_edits.hidden_pictures))

    def test_sample_times(self):
        self.run_target('mp4_edits.sample_times', 'box', 'box', on_tracks(mp4_edits.sample_times))

    def test_edit_entries(self):
        self.run_target('mp4_edits.edit_entries', 'box', 'box', on_tracks(mp4_edits.edit_entries))

    def test_inventory(self):
        self.run_target('recording_details.inventory', 'box', 'box', with_path('a.mov', recording_details.inventory))

    def test_sample_table(self):
        self.run_target('picture_shapes.sample_table', 'box', 'box', plain(stbl_of), plain=(RuntimeError,))


class MatroskaParserTests(FuzzBase):
    @classmethod
    def make_seeds(cls):
        if not TOOLS:
            return
        rich = cls.folder / 'rich.mkv'
        matroska_fixtures.rich_matroska(rich, alpha=False)
        plain = cls.folder / 'plain.mkv'
        media_fixtures.make_clip(plain, seconds=1)
        cls.seeds['mkv'] = [rich.read_bytes(), plain.read_bytes(), b'', b'\x1a\x45\xdf\xa3\x80',
                            b'\x1a\x45\xdf\xa3\x84\x42\x86\x81\x01']
        cls.seeds['parts'] = [data[:4096] for data in cls.seeds['mkv'][:2]] + cls.seeds['mkv'][2:]

    def setUp(self):
        if not TOOLS:
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    def test_parse(self):
        self.run_target('matroska_details.parse', 'parts', 'ebml', _read(matroska_details.parse))

    def test_read(self):
        self.run_target('matroska_details.read', 'mkv', 'ebml', with_path('a.mkv', matroska_details.read))

    def test_blocks(self):
        self.run_target('matroska_details.blocks', 'mkv', 'ebml', with_path('a.mkv', matroska_details.blocks))

    def test_frame_digests(self):
        self.run_target('matroska_details.frame_digests', 'mkv', 'ebml',
                        with_path('a.mkv', lambda path: matroska_details.frame_digests(path, {1: [], 2: []})))

    def test_attachment_data(self):
        self.run_target('matroska_details.attachment_data', 'mkv', 'ebml',
                        with_path('a.mkv', matroska_details.attachment_data))


class TransportParserTests(FuzzBase):
    @classmethod
    def make_seeds(cls):
        if not TOOLS:
            return
        plain = cls.folder / 'plain.ts'
        broadcast.make_recording(plain, seconds=1)
        guide = cls.folder / 'guide.ts'
        from datetime import datetime, timezone
        start = datetime(2026, 5, 6, 20, 30, 0, tzinfo=timezone.utc)
        broadcast.add_guide(plain, guide, events=[(start, 60, 4, [broadcast.short_event('News', 'Headlines')])])
        packets = guide.read_bytes()[:188 * 400]
        m2ts = b''.join(b'\0\0\0\0' + packets[at:at + 188] for at in range(0, len(packets), 188))
        cls.seeds['ts'] = [packets, m2ts, b'', b'\x47' * 8, (b'\x47' + b'\0' * 187) * 5]
        sections = [broadcast.eit_section(1, [(start, 60, 4, [broadcast.short_event('News', 'Headlines')])]),
                    broadcast.sdt_section(1, 'Provider', 'Channel'), broadcast.tdt_section(start)]
        cls.seeds['section'] = sections + [b'', b'\0\0', bytes(range(64))]
        cls.seeds['text'] = [b'\x00Plain', b'\x15\xe2\x82\xacUTF-8', b'\x10\x00\x05Latin', b'Pok\xc2\xe9mon' * 3,
                             b'\x11\x00A\x00B', b'\x1f\x01zz', b'']

    def setUp(self):
        if not TOOLS:
            self.skipTest('FFmpeg and MKVToolNix are not installed')

    def test_packet_layout(self):
        self.run_target('ts_segments.packet_layout', 'ts', 'ts', _read(ts_segments.packet_layout))

    def test_scan(self):
        self.run_target('ts_segments.scan', 'ts', 'ts', _read(lambda data: ts_segments.scan(data)))

    def test_read_stamp(self):
        self.run_target('ts_segments.read_stamp', 'ts', 'ts',
                        _read(lambda data: [ts_segments.read_stamp(data[at:]) for at in range(0, min(len(data), 400), 7)]))

    def test_cuts(self):
        self.run_target('ts_segments._cuts', 'ts', 'ts', _read(ts_segments._cuts))

    def test_find_cuts(self):
        self.run_target('ts_segments.find_cuts', 'ts', 'ts', with_path('a.ts', ts_segments.find_cuts))

    def test_decode_text(self):
        self.run_target('broadcast_guide.decode_text', 'text', 'ts', _read(broadcast_guide.decode_text))

    def test_sections(self):
        def call(data):
            layout = ts_segments.packet_layout(data)
            if layout:
                broadcast_guide.sections(data, *layout)
        self.run_target('broadcast_guide.sections', 'ts', 'ts', _read(call))

    def test_tags_of(self):
        def call(data):
            layout = ts_segments.packet_layout(data)
            if layout:
                broadcast_guide.tags_of(data, *layout)
        self.run_target('broadcast_guide.tags_of', 'ts', 'ts', _read(call))

    def test_read_file(self):
        self.run_target('broadcast_guide.read_file', 'ts', 'ts', with_path('a.ts', broadcast_guide.read_file))

    def test_section_bodies(self):
        def call(data):
            broadcast_guide.descriptors(data)
        self.run_target('broadcast_guide.descriptors', 'section', 'ts', _read(call))

    def test_transport_start(self):
        self.run_target('remux_helper.transport_start', 'ts', 'ts', with_path('a.ts', remux_helper.transport_start))

    def test_raw_packets(self):
        self.run_target('remux_helper.raw_packets', 'ts', 'ts', with_path('a.ts', lambda path: list(remux_helper.raw_packets(path))),
                        plain=(RuntimeError,))

    def test_pmt_pids(self):
        self.run_target('remux_helper.pmt_pids', 'ts', 'ts', with_path('a.ts', remux_helper.pmt_pids),
                        plain=(RuntimeError,))


class SeiParserTests(FuzzBase):
    """The reader of HDR10 messages in H.264 and HEVC SEI units (#193, D-097)."""

    @classmethod
    def make_seeds(cls):
        mastering = bytes(range(24))
        light = bytes((3, 232, 1, 144))
        body = bytes((137, 24)) + mastering + bytes((144, 4)) + light + b'\x80'
        cls.seeds['h264'] = [b'\x06' + body, b'\x06' + bytes((255, 255, 1, 3, 0, 0, 3, 1)) + b'\x80', b'\x06', b'']
        cls.seeds['hevc'] = [b'\x4e\x01' + body, b'\x4e\x01\x89\x18' + bytes(5), b'\x4e', b'']

    def test_h264_unit(self):
        self.run_target('remux_helper.sei_hdr_payloads/h264', 'h264', 'plain',
                        _read(remux_helper.sei_hdr_payloads, 1))

    def test_hevc_unit(self):
        self.run_target('remux_helper.sei_hdr_payloads/hevc', 'hevc', 'plain',
                        _read(remux_helper.sei_hdr_payloads, 2))


class ChapterParserTests(FuzzBase):
    """The chapter readers and importers (package C2, D-092): Matroska XML, OGM, CUE, plain lists, Vorbis comments and
    the MP4 chapter tracks. They never run a program and stop with a plain ValueError."""

    @classmethod
    def make_seeds(cls):
        cls.seeds['xml'] = [chapter_fixtures.RICH.encode(), chapter_fixtures.ORDERED.encode(), b'<Chapters/>', b'',
                            b'\xef\xbb\xbf<Chapters><EditionEntry/></Chapters>']
        cls.seeds['text'] = [b'CHAPTER01=00:00:00.000\nCHAPTER01NAME=One\nCHAPTER02=00:01:00.500\nCHAPTER02NAME=Two\n',
                             b'FILE "a.wav" WAVE\n  TRACK 01 AUDIO\n    TITLE "One"\n    INDEX 01 00:00:00\n'
                             b'  TRACK 02 AUDIO\n    TITLE "Two"\n    INDEX 01 03:20:37\n',
                             b'0:00 Intro\n1:02:03.5 - Long part\n[2:00:00] End\n', b'', b'\xef\xbb\xbf0:00 x\r\n']
        cls.seeds['tags'] = [b'en', b'en-ZA', b'zh-Hant-TW', b'de-CH-1996', b'zh-cmn-Hans', b'i-klingon', b'x-private',
                             b'en-u-ca-gregory-x-a', b'sr-Latn-RS', b'es-419', b'hbs', b'', b'-', b'en--ZA']
        def id3_frame(identifier, body):
            return identifier + len(body).to_bytes(4, 'big') + b'\0\0' + body
        chap = (b'chp0\0' + struct.pack('>IIII', 0, 2000, 0xFFFFFFFF, 0xFFFFFFFF) + id3_frame(b'TIT2', b'\x00One'))
        frames = (id3_frame(b'TIT2', b'\x00Title') + id3_frame(b'POPM', b'a\0\xc4\0\0\0\7') + id3_frame(b'CHAP', chap)
                  + id3_frame(b'CTOC', b'toc\0\x03\x01chp0\0'))
        size = len(frames) + 32
        cls.seeds['id3'] = [b'ID3\x03\0\0' + bytes([0, 0, size >> 7 & 127, size & 127]) + frames + b'\0' * 32, b'ID3', b'']
        cls.seeds['flacmeta'] = [b'fLaC\x00\x00\x00\x22' + b'\0' * 34 + b'\x84\x00\x00\x08' + b'\x00\x00\x00\x00' * 2,
                                 b'fLaC', b'']
        if TOOLS:
            seed = cls.folder / 'seed.mp4'
            chapter_fixtures.flat_mp4(cls.folder, 'seed.mp4', source=media_fixtures.make_clip(
                cls.folder / 'src.mp4', seconds=1))
            cls.seeds['mp4'] = [seed.read_bytes(), b'', box(b'ftyp', b'isom\0\0\0\0')]
            comments = []
            for number, (start, _, title) in enumerate(chapter_fixtures.FLAT, 1):
                comments += ['-metadata', f'CHAPTER{number:03d}={chapters.format_time(start * 1_000_000)}',
                             '-metadata', f'CHAPTER{number:03d}NAME={title}']
            sound = []
            for extension, codec in (('flac', 'flac'), ('opus', 'libopus')):
                path = cls.folder / f'seed.{extension}'
                media_fixtures.run(media_fixtures.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                                   'sine=d=1', '-c:a', codec, *comments, path)
                sound.append(path.read_bytes())
            cls.seeds['sound'] = sound + [b'fLaC', b'OggS']

    def test_language_tags(self):
        def call(data):
            text = data.decode('utf-8', 'replace')
            language_tags.problem(text)
            for form in ('bibliographic', 'terminologic'):
                language_tags.legacy_code(text, form)
            try:
                language_tags.parts(text)
            except ValueError:
                pass
            chapters.case_tag(text)
            chapters.valid_language(text)
            language_tags.canonical(text)
        self.run_target('language_tags.canonical', 'tags', 'plain', _read(call))

    def test_matroska_xml(self):
        self.run_target('chapters.from_matroska_xml', 'xml', 'plain', _read(chapters.from_matroska_xml))

    def test_ogm(self):
        self.run_target('chapters.parse_ogm', 'text', 'plain', _read(chapters.parse_ogm))

    def test_cue(self):
        self.run_target('chapters.parse_cue', 'text', 'plain', _read(chapters.parse_cue))

    def test_plain_list(self):
        self.run_target('chapters.parse_plain', 'text', 'plain', _read(chapters.parse_plain))

    def test_guess_and_import(self):
        def both(data, folder):
            kind = chapters.guess_kind(data)
            chapters.import_text(data, kind)
        self.run_target('chapters.import_text', 'text', 'plain', both)

    def test_id3_tags_and_the_mp3_chapter_writer(self):
        def both(data, folder):
            version, frames, _ = chapter_sound.read_tag(data)
            rows = [(0, 1_000_000_000, 'One'), (1_500_000_000, None, 'Two')]
            rows = [(a, b if b is not None else 2_000_000_000, c) for a, b, c in rows]
            chapter_sound.chapter_frames(rows, frames, version or 4)
        self.run_target('chapter_sound.chapter_frames', 'id3', 'plain', both)

    def test_flac_metadata_blocks_and_the_comment_writer(self):
        def both(data, folder):
            path = folder / 'a.flac'
            path.write_bytes(data)
            target = folder / 'b.flac'
            target.unlink(missing_ok=True)
            chapter_sound.write_flac(path, target, [(0, None, 'One')])
        self.run_target('chapter_sound.write_flac', 'flacmeta', 'plain', both, plain=(struct.error,))

    def test_the_chapter_writers_accept_any_document_the_reader_can_make(self):
        def write(data, folder):
            document = chapters.from_matroska_xml(data)
            chapters.fill_uids(document)
            chapters.matroska_xml_text(document)
            for output in ('mp4', 'mp3', 'flac', 'mkv'):
                rows, languages = chapters.plain_list(document, output)
                for start, end, names in rows:
                    chapter_mp4.text_sample(names[languages[0]])
                    chapter_mp4.packed_language(languages[0])
            chapters.export_ogm(document)
            chapters.export_plain(document)
        self.run_target('chapters.writers', 'xml', 'plain', write)

    def test_mp4_chapters(self):
        if not TOOLS:
            self.skipTest('FFmpeg and MKVToolNix are not installed')
        self.run_target('chapter_files.read_mp4', 'mp4', 'box', with_path('a.mp4', chapter_files.read_mp4))

    def test_vorbis_comments(self):
        if not TOOLS:
            self.skipTest('FFmpeg and MKVToolNix are not installed')
        self.run_target('chapter_files.vorbis_comments', 'sound', 'plain', with_path('a.flac', chapter_files.read_vorbis))


class RegressionTests(unittest.TestCase):
    """The minimal damaged input of each fault the fuzzing found, with the plain message it must now give."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-reg-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def write(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_a_box_header_cut_short_is_refused_not_a_struct_error(self):
        for data in (b'\x00\x00\x00', b'\x00\x00\x00\x10ftypisom' + b'\x00\x00\x00', b'\x00\x00\x00\x01moov\x00'):
            path = self.write('a.mp4', data)
            with open(path, 'rb') as file, self.assertRaises(ValueError) as caught:
                list(library_metadata.find_boxes(file, 0, len(data)))
            self.assertIn('box', str(caught.exception))

    def test_a_few_stray_bytes_after_the_last_metadata_box_are_refused_unless_zero(self):
        good = library_metadata.box(b'free', b'')
        self.assertEqual(list(library_metadata.atoms(good + b'\0\0\0')), [(b'free', b'')])
        with self.assertRaises(ValueError):
            list(library_metadata.atoms(good + b'\0\0\1'))

    def test_a_movie_with_no_header_box_is_refused_plainly(self):
        data = library_metadata.box(b'ftyp', b'isom\0\0\0\0') + library_metadata.box(
            b'moov', library_metadata.box(b'trak', b''))
        path = self.write('a.mov', data)
        for function in (recording_details.inventory, mp4_edits.hidden_pictures, library_metadata.sample_counts):
            with self.assertRaises(ValueError) as caught:
                function(path)
            self.assertIn('damaged', str(caught.exception), function.__name__)

    def test_a_programme_table_packet_with_no_table_is_refused_plainly(self):
        # The pointer field says the table starts 183 bytes in, which is past the end of the packet.
        packet = bytes([0x47, 0x40, 0x00, 0x10, 183]) + b'\xff' * 183
        with self.assertRaises(ValueError) as caught:
            remux_helper.pmt_pids(self.write('a.ts', packet * 5))
        self.assertIn('programme table', str(caught.exception))

    def test_a_track_with_no_size_table_is_refused_plainly(self):
        track = library_metadata.box(b'trak', library_metadata.box(b'mdia', library_metadata.box(
            b'hdlr', b'\0' * 8 + b'vide' + b'\0' * 12) + library_metadata.box(b'minf', library_metadata.box(
                b'stbl', library_metadata.box(b'stsd', b'\0' * 8)))))
        data = library_metadata.box(b'ftyp', b'isom\0\0\0\0') + library_metadata.box(b'moov', track)
        with self.assertRaises(ValueError) as caught:
            library_metadata.sample_counts(self.write('a.mp4', data))
        self.assertIn('sample sizes', str(caught.exception))


class HarnessTests(unittest.TestCase):
    """The harness itself must notice each kind of fault."""

    def run_one(self, function, data=b'x'):
        case = FuzzBase('run_target')
        case.folder = Path(tempfile.mkdtemp(prefix='meedya-fuzz-self-'))
        self.addCleanup(shutil.rmtree, case.folder, True)
        case.call('self', 0, data, function)

    def test_a_plain_value_error_is_accepted(self):
        def refuse(data, folder):
            raise ValueError('The file is damaged.')
        self.run_one(refuse)

    def test_another_error_is_a_finding(self):
        def crash(data, folder):
            raise IndexError('x')
        with self.assertRaises(AssertionError) as caught:
            self.run_one(crash)
        self.assertIn('IndexError', str(caught.exception))

    def test_a_hang_is_a_finding(self):
        def hang(data, folder):
            while True:
                pass
        with unittest.mock.patch.object(sys.modules[__name__], 'CALL_LIMIT', 0.2):
            with self.assertRaises(AssertionError) as caught:
                self.run_one(hang)
        self.assertIn('did not finish', str(caught.exception))

    def test_memory_use_is_a_finding(self):
        def hog(data, folder):
            self.keep = bytearray(100 << 20)
        with self.assertRaises(AssertionError) as caught:
            self.run_one(hog)
        self.assertIn('MB', str(caught.exception))

    def test_running_a_program_is_a_finding(self):
        def run(data, folder):
            subprocess.run(['true'])
        with self.assertRaises(AssertionError) as caught:
            self.run_one(run)
        self.assertIn('another program', str(caught.exception))

    def test_a_unicode_error_is_a_finding(self):
        def decode(data, folder):
            b'\xff'.decode('utf-8')
        with self.assertRaises(AssertionError) as caught:
            self.run_one(decode)
        self.assertIn('UnicodeError', str(caught.exception))

    def test_the_same_seed_gives_the_same_damage(self):
        first = [mutate(random.Random(5), b'\x00' * 64 + b'moov' * 8, 'box') for _ in range(3)]
        second = [mutate(random.Random(5), b'\x00' * 64 + b'moov' * 8, 'box') for _ in range(3)]
        self.assertEqual(first, second)


if __name__ == '__main__':
    unittest.main()
