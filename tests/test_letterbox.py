# Black-bar stretches: the pure rules, and detection on generated clips (#618 stage 4, D-464).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`letterbox.find_runs` on made-up numbers (always run), and the whole detection on clips made at test time with the FFmpeg the
other tests use: a letterboxed intro, a pillarbox in the middle, a dark scene with one bright box (D-133 found cropdetect wrong
there), a flicker shorter than 2 seconds, B-frames, H.264 and HEVC. The full job needs FFmpeg, FFprobe and the picture helper
(ImageMagick is not needed; the Swift compiler is); those tests skip when one is missing. Generated files only; nothing is
written beside anyone's media."""
# shutil removes the scratch folder; subprocess runs FFmpeg; sys edits the import path; tempfile makes scratch folders.
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Put the engine and tests folders on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_signals as signals
import letterbox as lb
import picture_fixtures as pf

# The programs the clips need.
FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
# Tools as the worker hands them to a job.
TOOLS = {'ffmpeg': FFMPEG, 'ffprobe': FFPROBE}
# Nanoseconds in a second.
NS = 1_000_000_000
# What the looked-at size is for the made-up numbers below (a 1280 by 720 picture).
LOOK = (640, 360)
# A skip marker for the tests that need the programs.
HAVE_TOOLS = unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg and FFprobe are needed')
# And the one that also needs the picture helper (the Swift compiler).
HAVE_HELPER = unittest.skipUnless(FFMPEG and FFPROBE and pf.SWIFTC, 'FFmpeg, FFprobe and the Swift compiler are needed')


# The bars of a 2%-or-more letterbox at LOOK size: 48 pixels above and below.
def bars(top=48, bottom=48, left=0, right=0):
    """A bar set."""
    # The four sides.
    return {'top': top, 'bottom': bottom, 'left': left, 'right': right}


# Make a clip of 1280 by 720 pictures from segments given as (seconds, kind). Kinds: full (test pattern), letter (96 black rows above
# and below), pillar (160 black columns each side), darkbox (a near-black scene with one white box in the middle), dark (a dark grey
# noisy scene). B-frames (-bf 2) and a one-second picture group. Returns the path, or None when the encoder is missing.
def make_clip(folder, name, segments, rate=24, codec='libx264', offset=None, suffix='.mp4'):
    """A generated clip, or None without the encoder."""
    # The source of each kind of segment.
    kinds = {'full': 'testsrc2=s=1280x720:r={r}:d={d}',
             'letter': 'testsrc2=s=1280x528:r={r}:d={d},pad=1280:720:0:96:black',
             'pillar': 'testsrc2=s=960x720:r={r}:d={d},pad=1280:720:160:0:black',
             'darkbox': 'color=c=#080808:s=1280x720:r={r}:d={d},drawbox=x=540:y=310:w=200:h=100:color=white:t=fill',
             'dark': 'color=c=#303030:s=1280x720:r={r}:d={d},noise=alls=40:allf=t',
             'darkletter': 'color=c=#303030:s=1280x528:r={r}:d={d},noise=alls=40:allf=t,pad=1280:720:0:96:black'}
    # One lavfi input a segment.
    inputs = []
    # Each segment.
    for seconds, kind in segments:
        # Its source text.
        inputs += ['-f', 'lavfi', '-i', kinds[kind].format(r=rate, d=seconds)]
    # Join them in one picture stream.
    graph = ''.join(f'[{i}:v]' for i in range(len(segments))) + f'concat=n={len(segments)}:v=1:a=0,format=yuv420p[v]'
    # The output file.
    path = Path(folder) / (name + suffix)
    # The encoder options.
    encode = ['-c:v', codec, '-bf', '2', '-g', str(rate)] + (['-x265-params', 'log-level=error'] if codec == 'libx265' else [])
    # An offset moves every time stamp, as a transport stream that begins late does.
    shift = ['-output_ts_offset', str(offset)] if offset else []
    # Run FFmpeg.
    done = subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex', graph, '-map', '[v]', *encode, *shift, str(path)],
                          capture_output=True, text=True, timeout=300)
    # A missing encoder or any failure: no clip.
    return path if not done.returncode else None


# The rule tests: pure arithmetic on made-up arrays.
class Rules(unittest.TestCase):
    # Helper: pictures at `rate` a second for `seconds`, all with the same bars unless `override` gives (first, last, bars or None).
    def series(self, seconds, rate=25, base=None, override=()):
        # Picture times and bars.
        count = int(seconds * rate)
        times = [round(i * NS / rate) for i in range(count)]
        found = [base if base is not None else bars() for _ in range(count)]
        # Each override replaces a span.
        for first, last, value in override:
            # Replace the span.
            found[first:last + 1] = [value] * (last + 1 - first)
        # The black column is all zero here.
        return times, found, [0] * count

    # Scenario: exactly 2.0 seconds is kept and 1.9 seconds is dropped.
    def test_two_seconds_is_kept_and_less_is_dropped(self):
        times, found, black = self.series(2.0 + 1.0, override=[(50, 74, bars(0, 0))])
        # 50 pictures at 25 a second are 2.0 seconds; the full-frame picture after ends the run exactly.
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs']) for r in runs], [(0, 2 * NS)])
        # 47 pictures are 1.88 seconds.
        times, found, black = self.series(3.0, override=[(47, 74, bars(0, 0))])
        self.assertEqual(lb.find_runs(times, found, black, LOOK), [])

    # Scenario: a black fade inside a run is bridged, and black pictures never start or end a run.
    def test_black_pictures_are_bridged(self):
        times, found, black = self.series(5.0, override=[(60, 64, None)])
        for number in range(60, 65):
            black[number] = 100
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs']) for r in runs], [(0, 5 * NS)])
        # Black pictures before the first bars do not start the run.
        times, found, black = self.series(4.0, override=[(0, 9, None)])
        for number in range(10):
            black[number] = 100
        self.assertEqual(lb.find_runs(times, found, black, LOOK)[0]['startNs'], 10 * NS // 25)

    # Scenario: two different boxes give two runs.
    def test_two_boxes_give_two_runs(self):
        times, found, black = self.series(6.0, override=[(75, 149, bars(0, 0, 80, 80))])
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs']) for r in runs], [(0, 3 * NS), (3 * NS, 6 * NS)])
        self.assertEqual(runs[1]['bars'], bars(0, 0, 80, 80))

    # Scenario: noise of one or two pixels is tolerated; three pixels is a different box and ends the run.
    def test_noise_of_two_pixels_is_tolerated_but_three_is_not(self):
        times, found, black = self.series(4.0, override=[(20, 40, bars(49, 47)), (60, 70, bars(50, 46))])
        self.assertEqual(len(lb.find_runs(times, found, black, LOOK)), 1)
        times, found, black = self.series(4.0, override=[(50, 99, bars(51, 51))])
        # 3 pixels away from the first picture's bars: two runs of 2 seconds each.
        self.assertEqual(len(lb.find_runs(times, found, black, LOOK)), 2)

    # Scenario: a pillarbox (bars left and right) and a window box (all four sides) are runs too.
    def test_pillarbox_and_window_box(self):
        times, found, black = self.series(3.0, base=bars(0, 0, 80, 80))
        self.assertEqual(len(lb.find_runs(times, found, black, LOOK)), 1)
        times, found, black = self.series(3.0, base=bars(30, 30, 60, 60))
        self.assertEqual(len(lb.find_runs(times, found, black, LOOK)), 1)
        # One-sided bars are never offered by the D-133 rule, so there is no run.
        times, found, black = self.series(3.0, base=bars(48, 0))
        self.assertEqual(lb.find_runs(times, found, black, LOOK), [])

    # Scenario: one different picture in the middle of a long run is joined (under half a second); a gap of half a second is not.
    def test_a_flicker_inside_a_run_is_joined_but_a_wide_gap_is_not(self):
        times, found, black = self.series(5.0, override=[(60, 60, bars(0, 0))])
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs']) for r in runs], [(0, 5 * NS)])
        # 13 pictures are 0.52 seconds: not joined, so there are two runs (2.4 and 2.08 seconds, both long enough).
        times, found, black = self.series(5.0, override=[(60, 72, bars(0, 0))])
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs']) for r in runs], [(0, round(60 * NS / 25)), (round(73 * NS / 25), 5 * NS)])

    # Scenario: picture_bars gives None for missing, reversed or out-of-size numbers and the bars otherwise; confidence is a share.
    def test_picture_bars_and_confidence(self):
        no = signals.NO_CROP
        found = lb.picture_bars([0, 48, 639, 311, no, no, no, no, 639, 311, 0, 48, 0, 48, 640, 311], 640, 360)
        self.assertEqual(found, [bars(), None, None, None])
        times, series, black = self.series(3.0, override=[(10, 19, bars(0, 0))])
        runs = lb.find_runs(times, series, black, LOOK)
        self.assertEqual(lb.confidence(runs[0], series, black), 87)


    # Scenario (#618 review, the real film): a steady top and bottom matte (48) runs under a dark scene whose side readings drift
    # (13, 11, 8, 6, then 104..108) and whose top reads 48..52. It stays ONE stretch, with no side bars, 0 gaps.
    def test_a_steady_matte_under_a_dark_scene_with_drifting_sides_is_one_stretch(self):
        times, found, black = self.series(12.0)
        # Seconds 4 to 8 are a dark scene: black 60 per cent, sides drifting, top a little wide.
        for number in range(100, 200):
            found[number] = bars(48 + (number % 5), 48, 100 + number % 9, 100 + (number + 3) % 9)
            black[number] = 60
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual(len(runs), 1, runs)
        self.assertEqual((runs[0]['startNs'], runs[0]['bars']), (0, bars(48, 48)))
        self.assertGreaterEqual(runs[0]['endNs'], 12 * NS - NS // 25)
        # The confidence is not a flat 100: the dark pictures that read wider bars do not count as seeing the matte.
        self.assertLess(lb.confidence(runs[0], found, black), 100)

    # Scenario: sides that stay perfectly still in a dark scene are still never offered (a static dark scene looks like a pillarbox).
    def test_dark_sides_never_become_a_side_crop(self):
        times, found, black = self.series(6.0, base=bars(48, 48, 69, 66))
        black = [60] * len(black)
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([run['bars'] for run in runs], [bars(48, 48)])
        # The same sides in pictures that are not dark are a pillarbox (all round, with the matte).
        black = [30] * len(black)
        self.assertEqual([run['bars'] for run in lb.find_runs(times, found, black, LOOK)], [bars(48, 48, 69, 66)])

    # Scenario: sides that differ (69 and 30) are not a pillarbox even when steady and not dark.
    def test_unequal_sides_are_not_offered(self):
        times, found, black = self.series(4.0, base=bars(48, 48, 69, 30))
        self.assertEqual([run['bars'] for run in lb.find_runs(times, found, black, LOOK)], [bars(48, 48)])

    # Scenario: two neighbouring stretches that end up with the same final crop are one stretch, however they were cut.
    def test_neighbouring_stretches_with_the_same_crop_are_one(self):
        # Steady sides 80 for seconds 2 to 4 only: the matte is cut into three pieces by the side run, then put together again
        # only when the crop is the same, so here three stretches (different crops).
        times, found, black = self.series(6.0, override=[(50, 99, bars(48, 48, 80, 80))])
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs'], r['bars']['left']) for r in runs], [(0, 2 * NS, 0), (2 * NS, 4 * NS, 80), (4 * NS, 6 * NS, 0)])
        # A side run too short to stand alone (1 second) is dropped and the matte is one stretch.
        times, found, black = self.series(6.0, override=[(50, 74, bars(48, 48, 80, 80))])
        runs = lb.find_runs(times, found, black, LOOK)
        self.assertEqual([(r['startNs'], r['endNs'], r['bars']) for r in runs], [(0, 6 * NS, bars(48, 48))])
        # Two matte runs with a short flicker in between (under half a second) are joined, with the same crop.
        times, found, black = self.series(6.0, override=[(75, 80, None)])
        self.assertEqual(len(lb.find_runs(times, found, black, LOOK)), 1)


# The size the picture pass looks at must equal what FFmpeg's scale gives.
@HAVE_TOOLS
class LookSize(unittest.TestCase):
    # Scenario: for several sizes the computed looked-at size equals the size of the picture FFmpeg really makes.
    def test_the_looked_at_size_is_what_ffmpeg_makes(self):
        folder = Path(tempfile.mkdtemp(prefix='look-'))
        self.addCleanup(shutil.rmtree, folder, True)
        for width, height in ((1280, 720), (1920, 800), (720, 576), (854, 480), (1001, 500), (640, 360), (320, 180), (1440, 1080)):
            with self.subTest((width, height)):
                clip = folder / f'{width}x{height}.mkv'
                done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c=gray:s={width}x{height}:d=0.1:r=10',
                                       '-c:v', 'ffv1', str(clip)], capture_output=True)
                if done.returncode:
                    self.skipTest('no lossless encoder')
                raw = subprocess.run([FFMPEG, '-v', 'error', '-i', str(clip), '-vf', 'scale=-2:min(360\\,ih)', '-frames:v', '1', '-pix_fmt',
                                      'gray', '-f', 'rawvideo', '-'], capture_output=True).stdout
                got = signals.look_size(clip, TOOLS, 0)
                self.assertEqual(len(raw), got[0] * got[1], (got, len(raw)))


# The whole detection on generated clips.
@HAVE_HELPER
class Detection(unittest.TestCase):
    @classmethod
    # The picture helper is built once for the class.
    def setUpClass(cls):
        pf.helper()

    # Each test has its own scratch folder.
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='letterbox-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        signals.stop_requested.clear()

    # Helper: run the job on a clip; returns its result.
    def find(self, path, pics='pics'):
        return lb.find_black_bars_job({'source': str(path), 'cache': str(self.folder / 'cache'), 'pictureFolder': str(self.folder / pics),
                                       'tools': TOOLS, 'quiet': True})

    # Scenario: a 2-second letterboxed intro then full frame, at 24 and 25 pictures a second, in H.264 and HEVC with B-frames. The run
    # starts at 0 and ends at the first full-frame picture exactly, the refined crop is 96 above and below, and the review pictures
    # (before and after) exist. A failure means the intro would be missed, cut at the wrong picture, or cropped wrongly.
    def test_a_letterboxed_intro_is_found_exactly(self):
        for rate in (24, 25):
            for codec in ('libx264', 'libx265'):
                with self.subTest(rate=rate, codec=codec):
                    path = make_clip(self.folder, f'intro-{rate}-{codec}', [(2, 'letter'), (3, 'full')], rate, codec)
                    if path is None:
                        self.skipTest('no ' + codec)
                    pics = f'pics-{rate}-{codec}'
                    result = self.find(path, pics)
                    self.assertEqual(len(result['runs']), 1, result)
                    run = result['runs'][0]
                    self.assertEqual((run['startNs'], run['endNs']), (0, 2 * NS))
                    self.assertEqual(run['crop'], {'x': 0, 'y': 96, 'w': 1280, 'h': 528})
                    self.assertEqual((run['bars']['top'], run['bars']['bottom']), (96, 96))
                    self.assertIn('above and below', run['text'])
                    self.assertGreaterEqual(run['confidence'], 95)
                    pictures = self.folder / pics
                    self.assertTrue((pictures / (run['before']['sha256'] + '.jpg')).is_file())
                    self.assertTrue((pictures / (run['after']['sha256'] + '.jpg')).is_file())
                    # Only the two review pictures are left in the folder.
                    self.assertEqual(len(list(pictures.iterdir())), 2)

    # Scenario (#620): on a 3840 by 2160 video the sentence names the bars in STORED pixels (the numbers that are saved), not the pixels of
    # the smaller picture that was looked at.
    def test_the_sentence_names_stored_pixels_on_4k(self):
        path = self.folder / 'uhd.mp4'
        graph = ('[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]')
        done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=3840x1608:r=8:d=3,pad=3840:2160:0:276:black',
                               '-f', 'lavfi', '-i', 'testsrc2=s=3840x2160:r=8:d=3', '-filter_complex', graph, '-map', '[v]', '-c:v', 'libx264',
                               '-preset', 'ultrafast', '-g', '8', str(path)], capture_output=True, text=True, timeout=600)
        if done.returncode:
            self.skipTest('no 4K h264 encoder')
        result = self.find(path)
        self.assertEqual(len(result['runs']), 1, result)
        run = result['runs'][0]
        # Whatever size the picture looked at had, the numbers are the stored ones.
        self.assertEqual(run['bars']['top'], run['bars']['bottom'])
        self.assertIn(f'({run["bars"]["top"]} pixels each)', run['text'])
        self.assertGreater(run['bars']['top'], 200)

    # Scenario (#620): a file stored turned is refused before the picture pass starts (no cache is made).
    def test_a_turned_file_is_refused_before_the_pass(self):
        base = make_clip(self.folder, 'flat', [(2, 'letter'), (1, 'full')])
        if base is None:
            self.skipTest('no h264 encoder')
        turned = self.folder / 'turned.mp4'
        done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-display_rotation', '90', '-i', str(base), '-c', 'copy', str(turned)],
                              capture_output=True, text=True)
        if done.returncode:
            self.skipTest('this FFmpeg cannot set a rotation')
        with self.assertRaises(ValueError) as caught:
            self.find(turned)
        self.assertIn('stored turned', str(caught.exception))
        self.assertFalse((self.folder / 'cache').exists())

    # Scenario (#618 review): a letterboxed film with a dark scene in the middle is ONE stretch from start to end, crop 96 above and
    # below and nothing on the sides.
    def test_a_letterboxed_film_with_a_dark_scene_is_one_stretch(self):
        path = make_clip(self.folder, 'darkmid', [(3, 'letter'), (3, 'darkletter'), (3, 'letter')])
        if path is None:
            self.skipTest('no h264 encoder')
        runs = self.find(path)['runs']
        self.assertEqual(len(runs), 1, runs)
        self.assertEqual(runs[0]['startNs'], 0)
        self.assertAlmostEqual(runs[0]['endNs'], 9 * NS, delta=NS // 20)
        self.assertEqual(runs[0]['crop'], {'x': 0, 'y': 96, 'w': 1280, 'h': 528})

    # Scenario: a 4:3 picture with pillarbox bars in the middle three seconds is one run from 1 to 4 seconds.
    def test_a_pillarbox_in_the_middle(self):
        path = make_clip(self.folder, 'pillar', [(1, 'full'), (3, 'pillar'), (2, 'full')])
        if path is None:
            self.skipTest('no h264 encoder')
        runs = self.find(path)['runs']
        self.assertEqual(len(runs), 1, runs)
        self.assertEqual((runs[0]['startNs'], runs[0]['endNs']), (1 * NS, 4 * NS))
        self.assertEqual(runs[0]['crop'], {'x': 160, 'y': 0, 'w': 960, 'h': 720})

    # Scenario: a dark scene with one bright box (D-133 found cropdetect wrong here) gives no run, and neither does a dark noisy scene.
    def test_dark_scenes_give_no_run(self):
        for kind in ('darkbox', 'dark'):
            with self.subTest(kind):
                path = make_clip(self.folder, kind, [(4, kind)])
                if path is None:
                    self.skipTest('no h264 encoder')
                self.assertEqual(self.find(path)['runs'], [])

    # Scenario: bars for 1.5 seconds are dropped (under 2 seconds); a one-picture flicker of bars in a full-frame film is dropped too.
    def test_short_stretches_are_dropped(self):
        path = make_clip(self.folder, 'short', [(1.5, 'letter'), (3, 'full')])
        if path is None:
            self.skipTest('no h264 encoder')
        self.assertEqual(self.find(path)['runs'], [])
        path = make_clip(self.folder, 'flicker', [(2, 'full'), (0.04, 'letter'), (2, 'full')])
        self.assertEqual(self.find(path)['runs'], [])

    # Helper: a letterboxed transport stream of `seconds` seconds, a keyframe every 12 pictures with B-frames, optionally with sound
    # first and a late start. Returns the path or None without the encoder.
    def make_ts(self, name, seconds=12, offset=None, audio=False, rate=24):
        path = self.folder / (name + '.ts')
        sound = ['-f', 'lavfi', '-i', f'sine=d={seconds}', '-c:a', 'aac'] if audio else []
        shift = ['-output_ts_offset', str(offset)] if offset else []
        done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i',
                               f'testsrc2=s=1280x528:r={rate}:d={seconds},pad=1280:720:0:96:black', *sound, '-c:v', 'libx264', '-g', '12',
                               '-bf', '2', *shift, '-f', 'mpegts', str(path)], capture_output=True, text=True, timeout=300)
        return None if done.returncode else path

    # Scenario (#618 review): MPEG transport streams (a keyframe every 12 pictures with B-frames; starting at 0, at 3001 seconds, and
    # with sound first) once failed the whole job because the seek landed after the wanted picture. The job now finds the stretch
    # and measures it (or, at the least, skips it with a note and never fails the whole job).
    def test_transport_streams_do_not_fail_the_job(self):
        for name, options in (('ts-zero', {}), ('ts-late', {'offset': 3001}), ('ts-audio', {'offset': 3001, 'audio': True})):
            with self.subTest(name):
                path = self.make_ts(name, **options)
                if path is None:
                    self.skipTest('no h264 encoder')
                result = self.find(path, 'pics-' + name)
                # Either the stretch is found with the right crop, or it is skipped with a plain note about black bars.
                if result['runs']:
                    self.assertEqual(result['runs'][0]['crop'], {'x': 0, 'y': 96, 'w': 1280, 'h': 528})
                else:
                    self.assertTrue(any('skipped' in note for note in result['notes']), result)
                    self.assertFalse(any('Choose an image' in note for note in result['notes']))
                # With the retry from an earlier keyframe, found is expected.
                self.assertEqual(len(result['runs']), 1, result)

    # Scenario (#618 review): when the full-size picture of ONE stretch cannot be taken the others are kept, the failed one is
    # named in the notes without chapter-picture advice; when every stretch fails the sentence is about black bars.
    def test_a_stretch_that_cannot_be_checked_is_skipped_with_a_note(self):
        import chapter_pictures
        path = make_clip(self.folder, 'two', [(3, 'letter'), (3, 'full'), (3, 'letter')])
        if path is None:
            self.skipTest('no h264 encoder')
        original = chapter_pictures._grab_at

        # A grabber that fails for pictures before 3 seconds in the way the real one does for a transport stream.
        def failing(path_, frame, at, *rest, **more):
            if at < 3:
                raise ValueError('Picture 1 (at 1.000 seconds) could not be taken exactly: FFmpeg gave the picture at 1.5 seconds '
                                 'instead, so none was stored. Choose an image file instead.')
            return original(path_, frame, at, *rest, **more)
        chapter_pictures._grab_at = failing
        self.addCleanup(setattr, chapter_pictures, '_grab_at', original)
        result = self.find(path)
        self.assertEqual(len(result['runs']), 1, result)
        self.assertGreaterEqual(result['runs'][0]['startNs'], 6 * NS - NS // 2)
        self.assertEqual(len(result['notes']), 1, result)
        self.assertIn('0:00:00 to 0:00:03', result['notes'][0])
        self.assertIn('skipped', result['notes'][0])
        self.assertNotIn('Choose an image', result['notes'][0])
        # Every stretch failing: a sentence about black bars.
        chapter_pictures._grab_at = lambda *a, **k: (_ for _ in ()).throw(ValueError('Picture 1 could not be taken.'))
        with self.assertRaises(ValueError) as caught:
            self.find(path, 'pics2')
        self.assertIn('Black bars were found', str(caught.exception))
        self.assertNotIn('chapter', str(caught.exception).lower())

    # Scenario: a file whose time stamps start at 100 seconds (as a recording does) still gives times from the start of the file.
    def test_times_are_from_the_start_of_the_file(self):
        path = make_clip(self.folder, 'late', [(2, 'letter'), (3, 'full')], offset=100, suffix='.mkv')
        if path is None:
            self.skipTest('no h264 encoder')
        run = self.find(path)['runs'][0]
        self.assertEqual((run['startNs'], run['endNs']), (0, 2 * NS))

    # Scenario: asking again uses the stored result (no second picture pass).
    def test_a_second_run_uses_the_stored_numbers(self):
        path = make_clip(self.folder, 'again', [(2, 'letter'), (3, 'full')])
        if path is None:
            self.skipTest('no h264 encoder')
        self.assertFalse(self.find(path)['cached'])
        self.assertTrue(self.find(path)['cached'])


# The save command: validation needs nothing; saving uses a generated clip and the engine's display-section writer.
class Saving(unittest.TestCase):
    # Each test has its own scratch folder.
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='letterbox-save-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    # Helper: a ticked stretch as the find command returns it.
    @staticmethod
    def stretch(start=0, end=2 * NS, top=96):
        return {'startNs': start, 'endNs': end, 'bars': bars(top, top), 'confidence': 97}

    # Scenario: wrong jobs are refused in plain words and nothing is written.
    def test_wrong_jobs_are_refused(self):
        clip = self.folder / 'x.mkv'
        clip.write_bytes(b'x')
        good = {'source': str(clip), 'runs': [self.stretch()], 'tools': TOOLS}
        for name, job in (('no file', dict(good, source=str(self.folder / 'missing.mkv'))), ('relative', dict(good, source='x.mkv')),
                          ('nothing ticked', dict(good, runs=[])), ('not a list', dict(good, runs='all')),
                          ('bad times', dict(good, runs=[self.stretch(5, 5)])),
                          ('bool time', dict(good, runs=[dict(self.stretch(), startNs=True)])),
                          ('bad bars', dict(good, runs=[dict(self.stretch(), bars={'top': 1})]))):
            with self.subTest(name), self.assertRaises(ValueError) as caught:
                lb.save_black_bars_job(job)
            self.assertTrue(str(caught.exception).endswith('.'), str(caught.exception))
        self.assertEqual([item.name for item in self.folder.iterdir()], ['x.mkv'])

    # Scenario: a ticked stretch is saved as a confirmed detected run in the readable section; the video is not changed; saving the
    # same stretch again replaces it instead of doubling it; a stretch that overlaps no old one is added.
    @HAVE_TOOLS
    def test_ticked_stretches_are_saved_and_the_video_is_not_changed(self):
        import json
        path = make_clip(self.folder, 'save', [(2, 'letter'), (3, 'full')])
        if path is None:
            self.skipTest('no h264 encoder')
        before = path.read_bytes()
        answer = lb.save_black_bars_job({'source': str(path), 'runs': [self.stretch()], 'tools': TOOLS})
        self.assertEqual(answer, {'saved': 1, 'file': 'save.meedyameta'})
        lb.save_black_bars_job({'source': str(path), 'runs': [self.stretch(), self.stretch(3 * NS, 5 * NS, 40)], 'tools': TOOLS})
        document = json.loads((self.folder / 'save.meedyameta').read_text(encoding='utf-8'))
        section = [value for key, value in document['entries'][0]['extensions'].items() if key.endswith('display')][0]
        self.assertEqual(len(section['runs']), 2)
        first = section['runs'][0]
        self.assertEqual((first['start'], first['end'], first['source'], first['confirmed']), (0, 2 * NS, 'detected', True))
        self.assertEqual(first['crop'], {'left': 0, 'top': 96, 'right': 0, 'bottom': 96})
        self.assertEqual(path.read_bytes(), before)

    # Scenario: a signal run already in the section (read from the video) is kept when a detected stretch is saved.
    @HAVE_TOOLS
    def test_signal_runs_are_kept(self):
        import json
        import display_section as ds
        path = make_clip(self.folder, 'keep', [(2, 'letter'), (3, 'full')])
        if path is None:
            self.skipTest('no h264 encoder')
        signal = {'start': 0, 'end': 5 * NS, 'crop': {'left': 0, 'top': 4, 'right': 0, 'bottom': 4}, 'source': 'mkv-pixelcrop',
                  'confirmed': False, 'confidence': 100}
        ds.save(path, [signal], {'mkv-pixelcrop'}, TOOLS)
        lb.save_black_bars_job({'source': str(path), 'runs': [self.stretch()], 'tools': TOOLS})
        document = json.loads((self.folder / 'keep.meedyameta').read_text(encoding='utf-8'))
        section = [value for key, value in document['entries'][0]['extensions'].items() if key.endswith('display')][0]
        self.assertEqual(sorted(run['source'] for run in section['runs']), ['detected', 'mkv-pixelcrop'])


if __name__ == '__main__':
    unittest.main()
