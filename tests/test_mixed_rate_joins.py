"""Joins of clips with different frame rates (#791): every clip keeps its own timing and its own pictures. Original
synthetic clips (FFmpeg's test picture and a tone), joined through the worker's real --join command."""
from collections import Counter
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media

WORKER = str(Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py')
MKVMERGE = shutil.which('mkvmerge')
FFPROBE = shutil.which('ffprobe')
SIZE = '640x360'


def run(*arguments, **named):
    return subprocess.run([str(a) for a in arguments], capture_output=True, text=True, **named)


def videotoolbox(codec):
    """True when this Mac can encode with the hardware encoder."""
    if not media.FFMPEG:
        return False
    return run(media.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'color=s={SIZE}:d=0.2', '-c:v', codec, '-f', 'null', '-').returncode == 0


HEVC_HARDWARE = videotoolbox('hevc_videotoolbox')
HEVC = ('-c:v', 'hevc_videotoolbox', '-profile:v', 'main10', '-pix_fmt', 'p010le', '-b:v', '4M', '-g', '25', '-tag:v', 'hvc1')
SOUND = ('-c:a', 'aac', '-b:a', '128k')


def clip(path, rate, seconds, video=HEVC, sound=SOUND, extra=()):
    """A test-picture clip with a beeping tone."""
    done = run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s={SIZE}:r={rate}:d={seconds},format=yuv420p10le,setparams=range=tv:color_primaries=bt709:'
               'color_trc=bt709:colorspace=bt709', '-f', 'lavfi', '-i', f'sine=f=440:b=4:r=48000:d={seconds}',
               '-map', '0', '-map', '1', '-ac', '2', *video, *sound, *extra, '-metadata:s:a:0', 'language=eng', path)
    if done.returncode:
        raise unittest.SkipTest(f'FFmpeg could not make {path.name}: {done.stderr[-300:]}')
    return path


def packets(path, stream='V:0'):
    out = run(FFPROBE, '-v', 'error', '-select_streams', stream, '-show_entries',
              'packet=pts_time,dts_time,duration_time,size', '-of', 'json', path).stdout
    return json.loads(out)['packets']


def pictures(path):
    """One checksum per decoded picture, and what the decoder complained about."""
    done = run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:V:0', '-fps_mode', 'passthrough', '-f',
               'framehash', '-hash', 'md5', '-')
    return [line.split(',')[-1].strip() for line in done.stdout.splitlines() if line and line[0] != '#'], done.stderr.strip()


class JoinCase(unittest.TestCase):
    """Clips are made once for the class; joins run the worker as the app does, with a scratch HOME."""
    @classmethod
    def setUpClass(cls):
        cls._folder = tempfile.TemporaryDirectory()
        cls.folder = Path(cls._folder.name)
        (cls.folder / 'home').mkdir()
        cls.environment = dict(os.environ, HOME=str(cls.folder / 'home'), PYTHONDONTWRITEBYTECODE='1')

    @classmethod
    def tearDownClass(cls):
        cls._folder.cleanup()

    def worker(self, command, job):
        return run('/usr/bin/python3', '-B', WORKER, command, json.dumps(job), env=self.environment, timeout=600)

    def join(self, name, sources, **job):
        output = self.folder / name
        output.unlink(missing_ok=True)
        done = self.worker('--join', {'sources': [str(s) for s in sources], 'destination': str(output), **job})
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        self.assertTrue(output.is_file(), done.stdout[-3000:])
        return output, done.stdout + done.stderr

    def assert_exact(self, output, sources):
        """Every picture of every clip, in order; each clip keeps its own picture spacing; decode times rise."""
        got, errors = pictures(output)
        want = [p for s in sources for p in pictures(s)[0]]
        self.assertEqual(errors, '')
        self.assertEqual(got, want)
        joined = packets(output)
        times = sorted(float(p['pts_time']) for p in joined)
        start = 0
        for source in sources:
            own = sorted(float(p['pts_time']) for p in packets(source))
            inside = [round((b - a) * 1000) for a, b in zip(times[start:start + len(own)], times[start + 1:start + len(own)])]
            self.assertEqual(Counter(inside), Counter(round((b - a) * 1000) for a, b in zip(own, own[1:])), source.name)
            start += len(own)
        decode = [float(p['dts_time']) for p in joined if 'dts_time' in p]
        self.assertEqual(decode, sorted(set(decode)))


@unittest.skipUnless(media.FFMPEG and MKVMERGE and HEVC_HARDWARE, "FFmpeg, mkvmerge and Apple's HEVC encoder are needed")
class MixedRateHevc(JoinCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fast = clip(cls.folder / 'fast.mp4', 50, 2)
        cls.slow = clip(cls.folder / 'slow.mp4', 25, 3)
        cls.fast2 = clip(cls.folder / 'fast2.mp4', 50, 1.6)

    def test_both_orders_in_every_container(self):
        for extension in ('mkv', 'mp4', 'mov'):
            for order, sources in (('fs', (self.fast, self.slow)), ('sf', (self.slow, self.fast))):
                with self.subTest(extension=extension, order=order):
                    output, _ = self.join(f'{order}.{extension}', sources)
                    self.assert_exact(output, sources)

    def test_mkvtoolnix_keeps_every_picture_length_at_mixed_rates(self):
        """No second pass with FFmpeg: mkvmerge is given one time for each picture (#791, #520)."""
        reordered = (clip(self.folder / 'fast_b.mp4', 50, 2, (*HEVC, '-bf', '2')),
                     clip(self.folder / 'slow_b.mp4', 25, 3, (*HEVC, '-bf', '2')))
        for name, sources in (('t_fs', (self.fast, self.slow)), ('t_sf', (self.slow, self.fast)), ('t_b', reordered),
                              ('t_three', (self.fast, self.slow, self.fast2))):
            with self.subTest(name):
                output, log = self.join(f'{name}.mkv', sources)
                self.assertNotIn('Trying FFmpeg stream copy', log)
                self.assert_exact(output, sources)

    def test_trimmed_mkv_joins_keep_their_chosen_starts(self):
        for name, sources in (('trim_fs', (self.fast, self.slow)), ('trim_sf', (self.slow, self.fast))):
            with self.subTest(name):
                output, log = self.join(f'{name}.mkv', sources, trims=[{'start': '0.3', 'end': '1.4'}, {'start': '0.5', 'end': '1.5'}])
                self.assertNotIn('could not be verified', log)
                self.assertNotIn('an exact start FAILED', log)
                got, _ = pictures(output)
                first, second = (50, 25) if sources[0] == self.fast else (25, 50)
                self.assertIn(len(got) - round(1.1 * first) - second, range(-1, 3))

    def test_three_clips_with_two_rate_changes(self):
        sources = (self.fast, self.slow, self.fast2)
        for extension in ('mkv', 'mp4'):
            with self.subTest(extension=extension):
                output, _ = self.join(f'three.{extension}', sources)
                self.assert_exact(output, sources)

    def test_sound_keeps_its_place_at_every_clip(self):
        output, _ = self.join('sound.mkv', (self.fast, self.slow))
        video, sound = sorted(float(p['pts_time']) for p in packets(output)), [float(p['pts_time']) for p in packets(output, 'a:0')]
        first = len(packets(self.fast))
        second = len(packets(self.fast, 'a:0'))
        for index, section in ((0, 0), (first, second)):
            source = self.fast if not index else self.slow
            own = float(packets(source, 'a:0')[0]['pts_time']) - min(float(p['pts_time']) for p in packets(source))
            self.assertAlmostEqual(sound[section] - video[index], own, delta=0.002)

    def test_subtitles_and_chapters_move_by_the_real_length(self):
        text = self.folder / 's.srt'
        text.write_text('1\n00:00:00,500 --> 00:00:01,000\nHello\n\n', encoding='utf-8')
        sources = []
        for name, plain in (('fast_s.mkv', self.fast), ('slow_s.mkv', self.slow)):
            out = self.folder / name
            run(MKVMERGE, '-q', '-o', out, plain, '--language', '0:eng', text, check=True)
            sources.append(out)
        output, _ = self.join('subs.mkv', sources)
        starts = [float(p['pts_time']) for p in packets(output, 's:0')]
        self.assertEqual(len(starts), 2)
        video = sorted(float(p['pts_time']) for p in packets(output))
        # One picture is allowed: the last picture of a clip is held a little longer for the sound's start-up (D-060), and
        # that hold does not move the next clip's subtitles. A join of two clips of one rate shows the same.
        self.assertAlmostEqual(starts[1] - 0.5, video[len(packets(self.fast))], delta=0.040)

    def test_a_25_fps_conversion_keeps_the_speed(self):
        output, _ = self.join('cfr.mkv', (self.fast, self.slow))
        converted = self.folder / 'converted.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', output, '-map', '0:V:0', '-vf', 'fps=25', '-c:v', 'libx264',
            '-preset', 'ultrafast', converted, check=True)
        # 2 s and 3 s at 25 fps are 125 pictures; the held last picture of a clip may add one per join and one at the end.
        self.assertIn(len(packets(converted)), range(125, 128))


X265_HERE = bool(media.FFMPEG) and 'libx265' in run(media.FFMPEG, '-v', 'error', '-encoders').stdout
MPEG4 = ('-c:v', 'mpeg4', '-q:v', '5', '-pix_fmt', 'yuv420p')


@unittest.skipUnless(media.FFMPEG and MKVMERGE, 'FFmpeg and mkvmerge are needed')
class RatesAreSaid(JoinCase):
    def check(self, sources, name='check.mkv'):
        done = self.worker('--join-check', {'sources': [str(s) for s in sources], 'destination': str(self.folder / name)})
        line = next(l for l in done.stdout.splitlines() if l.startswith('MEEDYA_JOIN_CHECK='))
        return json.loads(line.split('=', 1)[1])

    @unittest.skipUnless(HEVC_HARDWARE, "Apple's HEVC encoder is needed")
    def test_different_rates_are_said_plainly_in_the_check_and_the_log(self):
        fast, slow = clip(self.folder / 'fast.mp4', 50, 1), clip(self.folder / 'slow.mp4', 25, 1)
        words = 'These clips have different frame rates (50 and 25 frames a second).'
        self.assertTrue(any(words in line for line in self.check((fast, slow)).get('information', [])))
        _, log = self.join('said.mp4', (fast, slow))
        self.assertIn(words, log)

    @unittest.skipUnless(HEVC_HARDWARE, "Apple's HEVC encoder is needed")
    def test_one_rate_says_nothing(self):
        a, b = clip(self.folder / 'a.mp4', 25, 1), clip(self.folder / 'b.mp4', 25, 1)
        self.assertNotIn('different frame rates', json.dumps(self.check((a, b))))

    @unittest.skipUnless(X265_HERE, 'x265 is needed')
    def test_a_setup_data_refusal_names_what_is_stated_differently(self):
        x265 = ('-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-x265-params', 'log-level=error')
        fast, slow = clip(self.folder / 'fx.mp4', 50, 1, x265), clip(self.folder / 'sx.mp4', 25, 1, x265)
        said = json.dumps(self.check((fast, slow)))
        self.assertIn('codec setup data (stated frame rate 50 and 25', said)


X265 = ('-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-x265-params', 'log-level=error:bframes=3', '-tag:v', 'hvc1')


@unittest.skipUnless(media.FFMPEG and MKVMERGE and X265_HERE, 'FFmpeg, mkvmerge and x265 are needed')
class DifferentSetupData(JoinCase):
    """One size, shape and colour, different setup data: MP4 and MOV keep a description for each section (#791, #207)."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fast = clip(cls.folder / 'fast.mp4', 50, 2, X265)
        cls.slow = clip(cls.folder / 'slow.mp4', 25, 2, X265)

    def descriptions(self, path):
        sys.path.insert(0, str(Path(WORKER).parent))
        import picture_shapes, library_metadata as library
        with open(path, 'rb') as file:
            movie = library.mp4_movie_index(file)[2]
        position, track = picture_shapes._track_of(movie, 0)
        return len(picture_shapes.sample_table(picture_shapes._tables(track)[1])[3])

    def test_mp4_and_mov_in_both_orders(self):
        hardware = clip(self.folder / 'hw.mp4', 25, 2) if HEVC_HARDWARE else None
        pairs = [('fs', (self.fast, self.slow)), ('sf', (self.slow, self.fast))]
        if hardware:
            pairs += [('xh', (self.fast, hardware)), ('three', (self.fast, hardware, self.slow))]
        for name, sources in pairs:
            for extension in ('mp4', 'mov'):
                with self.subTest(name, extension=extension):
                    output, log = self.join(f'{name}.{extension}', sources)
                    self.assert_exact(output, sources)
                    self.assertEqual(self.descriptions(output), len(sources))
                    self.assertNotIn('differ in picture shape', log)

    @unittest.skipUnless(HEVC_HARDWARE, "Apple's HEVC encoder is needed")
    def test_pictures_stored_in_order_first_and_reordered_second(self):
        """The joined MKV states the first clip's reordering, so the decode times are rebuilt for MP4 and MOV."""
        hardware = clip(self.folder / 'hw_first.mp4', 25, 2)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension):
                output, _ = self.join(f'hx.{extension}', (hardware, self.fast))
                self.assert_exact(output, (hardware, self.fast))
                # No picture is asked for before it has been decoded.
                self.assertEqual([p for p in packets(output) if float(p['dts_time']) > float(p['pts_time']) + 1e-6], [])
                slow = clip(self.folder / 'hw_fast.mp4', 50, 2)
                # The same two at ONE rate still do not join (the sound and pictures overlap at the join): nothing is written.
                same = self.folder / f'same.{extension}'
                done = self.worker('--join', {'sources': [str(slow), str(self.fast)], 'destination': str(same)})
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(same.exists())

    def test_mkv_still_refuses(self):
        output = self.folder / 'no.mkv'
        done = self.worker('--join', {'sources': [str(self.fast), str(self.slow)], 'destination': str(output)})
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(output.exists())

    def test_different_hdr_details_are_still_refused(self):
        marked = clip(self.folder / 'marked.mp4', 25, 1, (*X265[:-4], '-x265-params',
                      'log-level=error:max-cll=1000,400:master-display=G(13250,34500)B(7500,3000)R(34000,16000)'
                      'WP(15635,16450)L(10000000,1)', '-tag:v', 'hvc1'))
        output = self.folder / 'hdr.mp4'
        done = self.worker('--join', {'sources': [str(self.slow), str(marked)], 'destination': str(output)})
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(output.exists())

    def test_different_colour_is_still_refused(self):
        other = self.folder / 'pq.mp4'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'testsrc2=s={SIZE}:r=25:d=1,format=yuv420p10le,'
            'setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc', '-f', 'lavfi', '-i', 'sine=r=48000:d=1',
            '-ac', '2', *X265, *SOUND, other, check=True)
        output = self.folder / 'no.mp4'
        done = self.worker('--join', {'sources': [str(self.slow), str(other)], 'destination': str(output)})
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(output.exists())


@unittest.skipUnless(media.FFMPEG and MKVMERGE, 'FFmpeg and mkvmerge are needed')
class ProResFromMov(JoinCase):
    """ProRes in MOV carries a whole description block, encoder name included; MKV carries the four-letter type."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        pcm = ('-c:a', 'pcm_s24le')
        standard = ('-c:v', 'prores_ks', '-profile:v', '2', '-pix_fmt', 'yuv422p10le')
        high = ('-c:v', 'prores_ks', '-profile:v', '3', '-pix_fmt', 'yuv422p10le')
        cls.fast = clip(cls.folder / 'fast.mov', 50, 1, standard, pcm)
        cls.slow = clip(cls.folder / 'slow.mov', 25, 1, standard, pcm)
        cls.slow2 = clip(cls.folder / 'slow2.mov', 25, 1, standard, pcm)
        cls.high = clip(cls.folder / 'high.mov', 25, 1, high, pcm)
        cls.high2 = clip(cls.folder / 'high2.mov', 50, 1, high, pcm)

    def test_same_and_mixed_rates_join_into_mkv_and_mov(self):
        for name, sources in (('same', (self.slow, self.slow2)), ('mixed', (self.fast, self.slow)), ('hq', (self.high2, self.high))):
            for extension in ('mkv', 'mov'):
                with self.subTest(name, extension=extension):
                    output, _ = self.join(f'{name}.{extension}', sources, acceptDetailLoss=True)
                    self.assert_exact(output, sources)

    @unittest.skipUnless(videotoolbox('prores_videotoolbox'), "Apple's ProRes encoder is needed")
    def test_two_prores_encoders_join(self):
        apple = clip(self.folder / 'apple.mov', 25, 1, ('-c:v', 'prores_videotoolbox', '-profile:v', 'standard'), ('-c:a', 'pcm_s24le'))
        sources = (self.fast, apple)
        output, _ = self.join('encoders.mkv', sources, acceptDetailLoss=True)
        self.assert_exact(output, sources)

    def test_two_prores_types_are_still_refused(self):
        output = self.folder / 'no.mkv'
        done = self.worker('--join', {'sources': [str(self.slow), str(self.high)], 'destination': str(output),
                                      'acceptDetailLoss': True})
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(output.exists())


X265_PLAIN = ('-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-tag:v', 'hvc1')


def x265(parameters=''):
    return (*X265_PLAIN, '-x265-params', 'log-level=error' + (':' + parameters if parameters else ''))


MASTERING = 'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L({},1)'


@unittest.skipUnless(media.FFMPEG and MKVMERGE and X265_HERE, 'FFmpeg, mkvmerge and x265 are needed')
class ReviewFindings(JoinCase):
    """Round 1 review of #791: each of these published a file before, and must now write nothing."""
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.one = clip(cls.folder / 'one.mp4', 25, 1, x265('bframes=0'))
        cls.two = clip(cls.folder / 'two.mp4', 50, 1, x265('bframes=0'))

    def refused(self, sources, name, words, **job):
        output = self.folder / name
        done = self.worker('--join', {'sources': [str(s) for s in sources], 'destination': str(output), **job})
        said = done.stdout + done.stderr
        self.assertNotEqual(done.returncode, 0, said[-3000:])
        self.assertFalse(output.exists())
        self.assertIn(words, said)

    def test_a_file_with_two_picture_descriptions_is_not_joined_or_trimmed(self):
        made, _ = self.join('made.mp4', (self.one, self.two))
        for extension in ('mkv', 'mp4'):
            self.refused((self.one, made), f'again.{extension}', 'separate picture descriptions')
            self.refused((made,), f'cut.{extension}', 'separate picture descriptions', trims=[{'start': '0.4', 'end': '1.4'}])
            output = self.folder / f'trim.{extension}'
            done = self.worker('--job', {'source': str(made), 'destination': str(output), 'subtitles': True, 'aac': False,
                                         'titles': '', 'package': False, 'trim': {'start': '0.4', 'end': '1.4'}})
            self.assertNotEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertFalse(output.exists())
            self.assertIn('separate picture descriptions', done.stdout + done.stderr)

    def test_a_decoder_helper_that_fails_publishes_nothing(self):
        helper = self.folder / 'helper'
        helper.write_text('#!/bin/sh\necho "Video could not be decoded." >&2\nexit 1\n')
        helper.chmod(0o755)
        before = self.environment.get('MEEDYA_APPLE_DECODE')
        self.environment['MEEDYA_APPLE_DECODE'] = str(helper)
        try:
            self.refused((self.one, self.two), 'unread.mp4', 'could not read')
        finally:
            self.environment.pop('MEEDYA_APPLE_DECODE') if before is None else None

    def test_hdr_details_are_compared_when_shapes_differ_too(self):
        first = clip(self.folder / 'h1.mp4', 25, 1, x265(MASTERING.format(10000000)))
        brighter = clip(self.folder / 'h2.mp4', 25, 1, x265(MASTERING.format(40000000)))
        wide = clip(self.folder / 'h3.mp4', 25, 1, x265(MASTERING.format(10000000)), extra=('-aspect', '2:1'))
        self.refused((first, brighter, wide), 'hdr3.mp4', 'different HDR details')

    def test_interlaced_and_progressive_hevc_are_not_joined(self):
        laced = clip(self.folder / 'i.mp4', 25, 1, (*x265('interlace=tff'), '-vf', 'setfield=tff'))
        for name, sources in (('pi', (self.one, laced)), ('ip', (laced, self.one))):
            self.refused(sources, f'{name}.mp4', 'interlaced')

    def test_prores_field_order_must_agree(self):
        pcm = ('-c:a', 'pcm_s24le')
        standard = ('-c:v', 'prores_ks', '-profile:v', '2', '-pix_fmt', 'yuv422p10le')
        flat = clip(self.folder / 'p.mov', 25, 1, standard, pcm)
        top = clip(self.folder / 't.mov', 25, 1, (*standard, '-flags', '+ildct', '-vf', 'setfield=tff'), pcm)
        bottom = clip(self.folder / 'b.mov', 25, 1, (*standard, '-flags', '+ildct', '-vf', 'setfield=bff'), pcm)
        for name, sources in (('pt', (flat, top)), ('tp', (top, flat)), ('tb', (top, bottom))):
            self.refused(sources, f'{name}.mov', 'interlaced', acceptDetailLoss=True)
        self.join('tt.mov', (top, clip(self.folder / 't2.mov', 25, 1, (*standard, '-flags', '+ildct', '-vf', 'setfield=tff'), pcm)),
                  acceptDetailLoss=True)


class LongFilmsGetTimeForApplesDecoder(unittest.TestCase):
    """The check reads the whole joined film, so its time limit has to grow with the film (#791)."""
    def test_time_limit_grows_with_the_pictures(self):
        sys.path.insert(0, str(Path(WORKER).parent))
        import lead_in_checks
        import remux_helper
        seen = []

        def fake(command, limit=None):
            seen.append(limit)
            return subprocess.CompletedProcess(command, 0, '0.0 x\n', '')

        with mock.patch.object(lead_in_checks, '_run', fake), mock.patch.object(lead_in_checks, 'apple_helper', lambda: 'helper'):
            remux_helper.apple_picture_count('film.mp4', 260_000)
            remux_helper.apple_picture_count('clip.mp4', 100)
        self.assertGreaterEqual(seen[0], 260_000 / 20)
        self.assertGreaterEqual(seen[1], lead_in_checks.apple_limit(101))


if __name__ == '__main__':
    unittest.main()
