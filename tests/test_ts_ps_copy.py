# Check the plain copy of transport streams and program streams (P28, E.1 step 7 first half).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files. No real broadcast or disc recording is used."""
from fractions import Fraction
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import broadcast_fixtures as fixtures
import library_metadata as library
import plain_copy
import ts_segments
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')


class MessageTests(unittest.TestCase):
    def test_damage_messages_are_read_and_others_stop(self):
        text = ('[in#0/mpegts @ 0x1] [warning] Packet corrupt (stream = 0, dts = 126000).\n'
                '[in#0/mpegts @ 0x1] [warning] corrupt input packet in stream 0\n'
                '[mov @ 0x2] [warning] track 1: codec frame size is not set\n'
                '[out#0/mp4 @ 0x3] [error] Error muxing a packet\n')
        damaged, stopping = plain_copy.read_messages(text)
        self.assertEqual(damaged, [(0, Fraction(7, 5))])
        self.assertEqual(len(stopping), 1)
        self.assertIn('Error muxing', stopping[0])

    def test_damage_is_named_in_seconds(self):
        sentence = plain_copy.say_damage([(0, Fraction(7, 5)), (1, Fraction(7, 5)), (0, Fraction(9, 5))])
        self.assertIn('1.40 s, 1.80 s', sentence)
        self.assertIn('nothing was removed or repaired', sentence)
        self.assertEqual(plain_copy.say_damage([]), '')

    def test_timing_repair_prediction(self):
        steady = [(45000 + number * 2880, 2880) for number in range(6)]
        self.assertIsNone(plain_copy.timing_repair(steady))
        slipped = steady[:3] + [(steady[4][0], 2880)] + steady[4:]
        new, changed = plain_copy.timing_repair(slipped)
        self.assertEqual(changed, [3])
        self.assertEqual(new, [time for time, _ in steady[:5]] + [steady[5][0]])

    def test_timing_repair_refuses_what_it_cannot_prove(self):
        # The first frame shares a time: nothing is known before it.
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(100, 2880), (100, 2880), (2980, 2880)])
        # The repaired time would not sit on the grid between the neighbours.
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(0, 2880), (2880, 2880), (2880 + 1000, 2880), (2880 + 1000, 2880)])
        with self.assertRaises(ValueError):
            plain_copy.timing_repair([(0, None), (None, None)])


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class GeneratedCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_transport(cls.folder / 'a43.ts')
        fixtures.make_damaged(cls.folder / 'a43.ts', cls.folder / 'damaged.ts')
        fixtures.make_program(cls.folder / 'prog.vob', late=(30000,))
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'prog.mpg')
        shutil.copy(cls.folder / 'prog.vob', cls.folder / 'clip.evo')
        fixtures.make_program(cls.folder / 'clean.vob')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def copy(self, name, extension):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        lines = []
        message = worker.copy_plain(self.folder / name, out, lines.append)
        self.assertTrue(out.exists())
        return out, lines, message

    def sound_steps(self, path, stream):
        text = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(stream), '-show_entries',
                               'packet=pts_time', '-of', 'csv=p=0', str(path)], capture_output=True, text=True).stdout
        times = [Fraction(line) for line in text.split()]
        return {round(float(b - a), 4) for a, b in zip(times, times[1:])}

    def test_the_damaged_file_failed_with_stop_on_error(self):
        # The parent behaviour, kept as the proof that the fixture reproduces the fault.
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-i', str(self.folder / 'damaged.ts'),
                                 '-map', '0', '-c', 'copy', '-f', 'null', '-'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('corrupt input packet', result.stderr)

    def test_damaged_recording_is_copied_to_every_output_and_the_times_are_named(self):
        source = worker.packet_hashes(self.folder / 'damaged.ts')
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, lines, message = self.copy('damaged.ts', extension)
                self.assertTrue(any('damaged at 1.40 s, 1.80 s' in line for line in lines), lines)
                self.assertIn('Saved and verified 3 track', message)
                self.assertEqual(len(worker.packet_hashes(out)), len(source))

    def test_a_clean_transport_stream_reports_no_damage(self):
        _, lines, _ = self.copy('a43.ts', '.mp4')
        self.assertFalse([line for line in lines if 'damaged' in line])

    def test_another_error_still_stops_a_transport_copy(self):
        command = [worker.tool('ffmpeg'), '-v', 'level+warning', '-nostdin', '-i', str(self.folder / 'a43.ts'),
                   '-map', '0', '-c', 'copy', '-f', 'mp4', '-n', str(self.folder / 'no-such-folder' / 'x.mp4')]
        with self.assertRaises(RuntimeError):
            worker.copy_damaged(command, lambda line: None)

    def test_program_stream_fault_is_reproduced_without_the_repair(self):
        result = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-fflags', '+genpts', '-i',
                                 str(self.folder / 'prog.vob'), '-map', '0', '-c', 'copy', '-f', 'mp4',
                                 str(self.folder / 'plain.mp4'), '-y'], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Non-monotonic DTS', result.stderr)

    def test_program_streams_copy_to_every_output_with_even_sound_times(self):
        for name in ('prog.mpg', 'prog.vob', 'clip.evo'):
            for extension in ('.mp4', '.mov', '.mkv'):
                with self.subTest(name=name, extension=extension):
                    out, lines, _ = self.copy(name, extension)
                    self.assertTrue(any('corrected to the frame grid' in line for line in lines), lines)
                    for stream in (1, 2):
                        steps = self.sound_steps(out, stream)
                        # MKV keeps millisecond times, so a frame of 32 ms may be 31 or 33.
                        limit = {0.032, 0.031, 0.033} if extension == '.mkv' else {0.032}
                        self.assertLessEqual(steps, limit, steps)

    def test_repair_changes_only_times_and_leaves_clean_files_alone(self):
        out, lines, _ = self.copy('clean.vob', '.mp4')
        self.assertFalse([line for line in lines if 'frame grid' in line])
        source = worker.track_digests(self.folder / 'prog.vob', plain_copy.media_tracks(worker.probe(self.folder / 'prog.vob')))
        out, _, _ = self.copy('prog.vob', '.mp4')
        written = worker.track_digests(out, plain_copy.media_tracks(worker.probe(out)))
        self.assertEqual(list(source.values()), list(written.values()))


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class DiscSoundTests(unittest.TestCase):
    """P29: Blu-ray and DVD PCM is reformatted, and the decoded samples are compared."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_disc(cls.folder / 'disc.m2ts')
        fixtures.make_disc(cls.folder / 'disc16.m2ts', bits=16)
        fixtures.make_dvd_pcm(cls.folder / 'dvd.vob')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def samples(self, path, stream):
        return subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path), '-map', f'0:{stream}', '-c:a',
                               'pcm_s32le', '-f', 'hash', '-hash', 'sha256', '-'], capture_output=True,
                              text=True).stdout.strip()

    def copy(self, name, extension, lines=None):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        message = worker.copy_plain(self.folder / name, out, (lines if lines is not None else []).append)
        return out, message

    def test_every_output_holds_the_same_decoded_samples(self):
        for name, codec in (('disc.m2ts', 'pcm_s24le'), ('disc16.m2ts', 'pcm_s16le'), ('dvd.vob', 'pcm_s16le')):
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(name=name, extension=extension):
                    lines = []
                    out, message = self.copy(name, extension, lines)
                    self.assertIn('Saved and verified', message)
                    self.assertTrue(any('plain ' + codec in line for line in lines), lines)
                    written = worker.probe(out)
                    audio = [stream for stream in written['streams'] if stream['codec_type'] == 'audio']
                    self.assertEqual(audio[0]['codec_name'], codec)
                    # The sound is also compared here, apart from the app's own check.
                    self.assertEqual(self.samples(self.folder / name, 1), self.samples(out, audio[0]['index']))

    def test_the_other_sound_of_a_disc_file_is_still_copied_byte_for_byte(self):
        out, _ = self.copy('disc.m2ts', '.mp4')
        tracks = [stream for stream in worker.probe(out)['streams'] if stream['codec_type'] == 'audio']
        self.assertEqual([stream['codec_name'] for stream in tracks], ['pcm_s24le', 'ac3'])
        source = worker.probe(self.folder / 'disc.m2ts')['streams'][2]
        self.assertEqual(worker.track_digest(self.folder / 'disc.m2ts', source), worker.track_digest(out, tracks[1]))

    def test_changed_samples_are_caught(self):
        original = worker.decoded_digest

        def tampered(path, stream):
            digest = original(path, stream)
            return digest if str(path).endswith('.m2ts') else 'changed' + digest

        with unittest.mock.patch.object(worker, 'decoded_digest', tampered):
            with self.assertRaises(RuntimeError) as caught:
                self.copy('disc.m2ts', '.mp4')
        self.assertIn('decoded samples', str(caught.exception))

    def test_webm_still_refuses_disc_pcm(self):
        with self.assertRaises(RuntimeError):
            plain_copy.plan(worker.probe(self.folder / 'disc.m2ts'), '.webm')

    def test_apple_decodes_the_reformatted_sound_in_mp4_and_mov(self):
        import apple_check
        if not apple_check.SWIFTC:
            self.skipTest('swiftc is not installed')
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, _ = self.copy('disc.m2ts', extension)
                _, sound = apple_check.decode(out, rate=48000, track=0)
                # Four seconds at 48000, plus what Apple's reader pads.
                self.assertGreater(len(sound), 4 * 48000 * 0.9)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class PictureSubtitleTests(unittest.TestCase):
    """P29: a transport stream with PGS pictures goes through the full workflow."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_pgs_transport(cls.folder / 'pgs.m2ts')
        fixtures.make_transport(cls.folder / 'plain.ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def run_job(self, name, extension, **options):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        job = {'source': str(self.folder / name), 'destination': str(out), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **options}
        # The run log goes to a temporary home, not the real one.
        with unittest.mock.patch('sys.stdout', new_callable=io.StringIO) as printed, \
                unittest.mock.patch.dict('os.environ', {'HOME': tempfile.mkdtemp(dir=self.folder)}), \
                unittest.mock.patch.object(worker, 'check_dependencies', return_value=True):
            worker.run_native_job(job, batch=True)
        return out, printed.getvalue()

    def test_inspection_offers_the_full_options_only_for_a_transport_stream_with_pgs(self):
        pgs = worker.queue_inspection(worker.probe(self.folder / 'pgs.m2ts'), self.folder / 'pgs.m2ts')
        plain = worker.queue_inspection(worker.probe(self.folder / 'plain.ts'), self.folder / 'plain.ts')
        self.assertFalse(pgs.get('plainFormats'))
        self.assertTrue(plain.get('plainFormats'))

    def test_mkv_keeps_the_pgs_track_and_the_source_is_untouched(self):
        before = (self.folder / 'pgs.m2ts').read_bytes()
        out, printed = self.run_job('pgs.m2ts', '.mkv')
        codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
        self.assertEqual(codecs, ['h264', 'ac3', 'hdmv_pgs_subtitle'])
        self.assertIn('goes through the full workflow', printed)
        self.assertEqual((self.folder / 'pgs.m2ts').read_bytes(), before)
        self.assertFalse([path for path in out.parent.iterdir() if path != out], list(out.parent.iterdir()))

    def test_mp4_and_mov_get_the_picture_subtitles_as_sidecars(self):
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, _ = self.run_job('pgs.m2ts', extension)
                codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
                self.assertNotIn('hdmv_pgs_subtitle', codecs)
                sidecars = out.with_name(out.name + '.subtitles')
                self.assertTrue(sidecars.is_dir(), list(out.parent.iterdir()))
                self.assertTrue(list(sidecars.glob('*.sup')), list(sidecars.iterdir()))

    def test_disc_sound_with_picture_subtitles_is_saved_in_every_format(self):
        # #181 point 4: a Blu-ray style file with 5.1 (side) PCM and PGS used to be refused in every format.
        fixtures.make_disc_layout(self.folder / 'disc51.m2ts', '5.1(side)', seconds=3)
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-i', str(self.folder / 'disc51.m2ts'), '-i',
                        str(self.folder / 'pgs.m2ts'), '-map', '0', '-map', '1:2', '-c', 'copy', '-f', 'mpegts',
                        '-mpegts_m2ts_mode', '1', '-streamid', '0:4113', '-streamid', '1:4352', '-streamid', '2:4608',
                        str(self.folder / 'both.m2ts')], check=True)
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                out, printed = self.run_job('both.m2ts', extension)
                codecs = [stream['codec_name'] for stream in worker.probe(out)['streams']]
                self.assertEqual(codecs[:2], ['h264', 'pcm_s24le'])
                self.assertIn('the name differs', printed)

    def test_a_plain_transport_stream_still_takes_the_plain_copy(self):
        out, printed = self.run_job('plain.ts', '.mp4')
        self.assertIn('This is a plain copy', printed)
        self.assertTrue(out.exists())


def packet_lists(path):
    """Each stream's packet hashes, in order, as ffprobe reads them."""
    text = subprocess.run(['ffprobe', '-v', 'error', '-show_packets', '-show_entries', 'packet=stream_index,data_hash',
                           '-show_data_hash', 'sha256', '-of', 'compact=p=0', str(path)],
                          capture_output=True, text=True).stdout
    found = {}
    for line in text.splitlines():
        fields = dict(piece.split('=', 1) for piece in line.split('|') if '=' in piece)
        found.setdefault(int(fields['stream_index']), []).append(fields['data_hash'])
    return found


def seconds(path):
    return float(worker.probe(path)['format']['duration'])


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class SpliceTests(unittest.TestCase):
    """P30: a transport stream that holds several recordings is cut, each part copied, and the parts joined."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        make = fixtures.make_recording
        make(cls.folder / 'a.ts')
        make(cls.folder / 'b.ts', frequency=330)
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'b.ts', cls.folder / 'splice.ts')
        make(cls.folder / 'pa.ts', start_pid=512)
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'pa.ts', cls.folder / 'pmtsame.ts')
        make(cls.folder / 'wide.ts', aspect='16:9')
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'wide.ts', cls.folder / 'shape.ts')
        make(cls.folder / 'fewer.ts', sounds=1, start_pid=512)
        fixtures.join_files(cls.folder / 'a.ts', cls.folder / 'fewer.ts', cls.folder / 'pmtchange.ts')
        make(cls.folder / 'h1.ts', codec='h264')
        make(cls.folder / 'h2.ts', codec='h264', frequency=330)
        make(cls.folder / 'hwide.ts', codec='h264', aspect='16:9', frequency=330)
        fixtures.join_files(cls.folder / 'h1.ts', cls.folder / 'hwide.ts', cls.folder / 'hshape.ts')
        fixtures.join_files(cls.folder / 'h1.ts', cls.folder / 'h2.ts', cls.folder / 'hsplice.ts')
        fixtures.make_damaged(cls.folder / 'a.ts', cls.folder / 'damaged.ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def cuts(self, name):
        found = ts_segments.find_cuts(self.folder / name)
        return found[2] if found else None

    def test_the_cut_is_at_the_exact_packet_and_the_parts_equal_the_recordings(self):
        found = ts_segments.find_cuts(self.folder / 'splice.ts')
        self.assertEqual([cut for cut, _ in found[2]], [(self.folder / 'a.ts').stat().st_size // 188])
        parts = ts_segments.write_parts(self.folder / 'splice.ts', self.folder, found)
        self.assertEqual(parts[0].read_bytes(), (self.folder / 'a.ts').read_bytes())
        self.assertEqual(parts[1].read_bytes(), (self.folder / 'b.ts').read_bytes())
        for part in parts:
            part.unlink()

    def test_m2ts_packets_are_cut_with_their_four_byte_prefix(self):
        data = (self.folder / 'splice.ts').read_bytes()
        prefixed = b''.join(b'\0\0\0\1' + data[at:at + 188] for at in range(0, len(data), 188))
        path = self.folder / 'splice.m2ts'
        path.write_bytes(prefixed)
        found = ts_segments.find_cuts(path)
        self.assertEqual(found[0], 192)
        self.assertEqual([cut for cut, _ in found[2]], [(self.folder / 'a.ts').stat().st_size // 188])

    def test_damage_a_clean_file_and_other_formats_are_not_cut(self):
        self.assertEqual(self.cuts('damaged.ts'), [])
        self.assertEqual(self.cuts('a.ts'), [])
        (self.folder / 'text.bin').write_bytes(b'not a transport stream' * 100)
        self.assertIsNone(ts_segments.find_cuts(self.folder / 'text.bin'))

    def test_a_programme_table_change_is_a_cut(self):
        self.assertEqual([reason for _, reason in self.cuts('pmtsame.ts')], ['its programme table changes'])
        self.assertEqual([reason for _, reason in self.cuts('splice.ts')], ['its timestamps start again'])

    def join(self, name, extension):
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{Path(name).stem}{extension}'
        home = tempfile.mkdtemp(dir=self.folder)
        with unittest.mock.patch.dict('os.environ', {'HOME': home}), \
                unittest.mock.patch('sys.stdout', new_callable=io.StringIO), \
                unittest.mock.patch('sys.stderr', new_callable=io.StringIO):
            message = worker.copy_plain(self.folder / name, out, lambda line: None)
        return out, message

    def test_recordings_are_joined_with_every_packet_once_and_the_durations_add_up(self):
        for name, first, second in (('splice.ts', 'a.ts', 'b.ts'), ('pmtsame.ts', 'a.ts', 'pa.ts')):
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(name=name, extension=extension):
                    out, message = self.join(name, extension)
                    self.assertIn('2 joined recordings', message)
                    wanted, got = packet_lists(self.folder / first), packet_lists(out)
                    other = packet_lists(self.folder / second)
                    for stream in wanted:
                        self.assertEqual(wanted[stream] + other[stream], got[stream], f'stream {stream}')
                    self.assertAlmostEqual(seconds(out), seconds(self.folder / first) + seconds(self.folder / second),
                                           delta=0.15)
                    self.assertFalse([path for path in out.parent.iterdir() if path != out])

    def test_a_change_of_tracks_the_join_cannot_hold_stops_before_anything_is_saved(self):
        with self.assertRaises(RuntimeError) as caught:
            self.join('pmtchange.ts', '.mp4')
        self.assertIn('tracks differ', str(caught.exception))
        self.assertIn('nothing was saved', str(caught.exception))
        self.assertEqual(list(self.folder.glob('**/.meedya-splice-*')), [])

    def test_recordings_of_different_picture_shapes_are_joined_and_each_shape_is_kept(self):
        for name, first, second in (('shape.ts', 'a.ts', 'wide.ts'), ('hshape.ts', 'h1.ts', 'hwide.ts')):
            for extension in ('.mkv', '.mp4', '.mov'):
                with self.subTest(name=name, extension=extension):
                    out, message = self.join(name, extension)
                    self.assertIn('2 recordings joined', message)
                    self.assertFalse([path for path in out.parent.iterdir() if path != out])
                    wanted, other, got = (packet_lists(self.folder / first), packet_lists(self.folder / second),
                                          packet_lists(out))
                    # Every packet of both recordings is there once, track for track.
                    self.assertEqual([len(wanted[stream]) + len(other[stream]) for stream in sorted(wanted)],
                                     [len(got[stream]) for stream in sorted(got)])
                    if name == 'shape.ts':
                        for stream in wanted:
                            self.assertEqual(wanted[stream] + other[stream], got[stream], f'stream {stream}')
                    self.assertAlmostEqual(seconds(out), seconds(self.folder / first) + seconds(self.folder / second),
                                           delta=0.15)
                    if extension != '.mkv':
                        import picture_shapes
                        with open(out, 'rb') as file:
                            _, _, movie = library.mp4_movie_index(file)
                        _, track = picture_shapes._track_of(movie, 0)
                        offsets, sizes, described, entries = picture_shapes.sample_table(picture_shapes._tables(track)[1])
                        self.assertEqual(len(entries), 2)
                        self.assertEqual(sorted(set(described)), [1, 2])

    def test_sound_stays_in_step_with_its_pictures_in_each_part(self):
        out, _ = self.join('shape.ts', '.mp4')
        starts = []
        for stream in (0, 1):
            starts.append(float(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', str(stream), '-show_entries',
                                                'packet=pts_time', '-of', 'csv=p=0', '-read_intervals', '%+#1',
                                                str(out)], capture_output=True, text=True).stdout.split()[0].strip(',')))
        self.assertLess(abs(starts[0] - starts[1]), 0.2)
        # The second part starts together: its first sound is within a frame of the second recording's start.
        pictures = [float(line.split(',')[0]) for line in subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', '0', '-show_entries', 'packet=pts_time,flags', '-of',
             'csv=p=0', str(out)], capture_output=True, text=True).stdout.splitlines() if 'K' in line]
        sound = [float(line.split(',')[0]) for line in subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', '1', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0',
             str(out)], capture_output=True, text=True).stdout.splitlines()]
        second_start = min(time for time in pictures if time > starts[0] + 3.5)
        self.assertLess(min(abs(time - second_start) for time in sound), 0.05)


@unittest.skipUnless(FFMPEG, 'FFmpeg is not installed')
class ProgrammeTests(unittest.TestCase):
    """P31: a transport stream with several programmes is saved as one file per programme."""

    @classmethod
    def setUpClass(cls):
        cls.holder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.holder.name)
        fixtures.make_programmes(cls.folder / 'multi.ts')

    @classmethod
    def tearDownClass(cls):
        cls.holder.cleanup()

    def names(self, path):
        movie = worker.probe(path)
        tags = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format_tags:program_tags', '-of', 'json',
                               str(path)], capture_output=True, text=True).stdout
        return [(stream['codec_type'], stream['codec_name']) for stream in plain_copy.media_tracks(movie)], tags

    def run_copy(self, extension, **options):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        lines = []
        worker.copy_plain(self.folder / 'multi.ts', folder / f'multi{extension}', lines.append, **options)
        return folder, lines

    def test_every_programme_gets_its_own_file_with_its_own_tracks_and_name(self):
        for extension in ('.mkv', '.mp4', '.mov'):
            with self.subTest(extension=extension):
                folder, lines = self.run_copy(extension)
                files = sorted(path.name for path in folder.iterdir())
                self.assertEqual(files, [f'multi - Two{extension}', f'multi{extension}'])
                first, tags = self.names(folder / f'multi{extension}')
                second, other = self.names(folder / f'multi - Two{extension}')
                self.assertEqual(first, [('video', 'mpeg2video'), ('audio', 'ac3')])
                self.assertEqual(second, [('video', 'mpeg2video'), ('audio', 'ac3'), ('audio', 'ac3')])
                self.assertIn('One', tags)
                self.assertIn('Two', other)
                self.assertNotIn('Two', tags)
                self.assertTrue(any('2 programmes' in line for line in lines))

    def test_the_user_may_pick_only_some(self):
        folder, _ = self.run_copy('.mkv', programmes=[2])
        self.assertEqual([path.name for path in folder.iterdir()], ['multi.mkv'])
        tracks, tags = self.names(folder / 'multi.mkv')
        self.assertEqual(len(tracks), 3)
        self.assertIn('Two', tags)

    def test_a_name_that_is_taken_stops_before_anything_is_written(self):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        (folder / 'multi - Two.mkv').write_bytes(b'x')
        with self.assertRaises(RuntimeError):
            worker.copy_plain(self.folder / 'multi.ts', folder / 'multi.mkv', lambda line: None)
        self.assertEqual([path.name for path in folder.iterdir()], ['multi - Two.mkv'])

    def test_the_inspection_lists_the_channels_for_the_chooser(self):
        listed = worker.inspection_programmes(worker.probe(self.folder / 'multi.ts'), self.folder / 'multi.ts')
        self.assertEqual([item['name'] for item in listed], ['One', 'Two'])
        self.assertEqual(set(listed[0]), {'number', 'name'})
        inspection = worker.queue_inspection(worker.probe(self.folder / 'multi.ts'), self.folder / 'multi.ts')
        self.assertEqual(inspection['programmes'], listed)

    def test_the_swift_chooser_sends_the_key_the_worker_reads(self):
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text()
        self.assertIn('let programmes: [Int]?', swift)
        self.assertIn('let programmes: [ProgrammeChoice]?', swift)
        self.assertIn("job.get('programmes')", (Path(worker.__file__)).read_text())

    def test_a_choice_that_matches_nothing_is_refused(self):
        with self.assertRaises(RuntimeError):
            self.run_copy('.mkv', programmes=[99])


if __name__ == '__main__':
    unittest.main()
