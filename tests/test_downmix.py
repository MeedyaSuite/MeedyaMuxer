# Surround folds (issue #793, D-630), measured with real FFmpeg on made-up tones.
import cmath
import math
import shutil
import struct
import subprocess
import unittest

import downmix

FFMPEG = shutil.which('ffmpeg')
RATE = 48000
FRAMES = RATE


def render(old, new, tones):
    """Put `tones` ({speaker: (frequency, amplitude)}) into layout `old`, fold to `new`, return each output channel."""
    speakers = downmix.LAYOUTS[old]
    exprs = '|'.join(f'{tones[s][1]}*sin(2*PI*{tones[s][0]}*t)' if s in tones else '0' for s in speakers)
    source = f"aevalsrc=exprs='{exprs}':c={old}:s={RATE}:d=1"
    raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', source, '-filter:a',
                          downmix.fold_filter(old, new), '-f', 'f64le', '-c:a', 'pcm_f64le', '-'],
                         capture_output=True, check=True).stdout
    values = struct.unpack(f'<{len(raw) // 8}d', raw)
    count = len(downmix.LAYOUTS[new])
    return {name: values[i::count] for i, name in enumerate(downmix.LAYOUTS[new])}


def phasor(samples, frequency):
    """Size and angle of one frequency in the steady middle of the signal."""
    start, length = FRAMES // 4, FRAMES // 2
    total = sum(samples[n] * cmath.exp(-2j * math.pi * frequency * n / RATE) for n in range(start, start + length))
    return 2j * total / length


class PureRules(unittest.TestCase):
    def test_which_pairs_fold(self):
        for old in ('5.1', '5.1(side)', '7.1', 'quad', '3.0(back)', '4.1'):
            self.assertEqual(downmix.fold_kind(old, 'stereo'), 'surround', old)
        for old, new in (('7.1', '5.1(side)'), ('7.1', '5.1'), ('6.1', '5.0'), ('6.1(back)', '5.1')):
            self.assertEqual(downmix.fold_kind(old, new), 'ex', old)
        for old, new in (('3.0', 'stereo'), ('3.1', 'stereo'), ('5.1', 'quad'), ('5.1', 'mono'), ('5.1', '5.1'),
                         ('7.1(wide)', 'stereo'), ('7.1(wide)', '5.1'), ('stereo', 'stereo'), (None, 'stereo')):
            self.assertIsNone(downmix.fold_kind(old, new), (old, new))
        with self.assertRaises(ValueError):
            downmix.fold_filter('5.1', 'mono')


@unittest.skipUnless(FFMPEG, 'needs ffmpeg')
class Folds(unittest.TestCase):
    def test_surround_gains_and_quarter_turn(self):
        scale = 1 / (1 + 0.707107 + 0.866025 + 0.5)
        for frequency in (60, 1000, 10000):
            front = render('5.1(side)', 'stereo', {'FL': (frequency, 1.0)})
            reference = phasor(front['FL'], frequency)
            self.assertAlmostEqual(abs(reference), scale, delta=0.002)
            self.assertAlmostEqual(abs(phasor(front['FR'], frequency)), 0, delta=0.002)
            rear = render('5.1(side)', 'stereo', {'SL': (frequency, 1.0)})
            left, right = phasor(rear['FL'], frequency), phasor(rear['FR'], frequency)
            self.assertAlmostEqual(abs(left), 0.866025 * scale, delta=0.002)
            self.assertAlmostEqual(abs(right), 0.5 * scale, delta=0.002)
            for value in (left, right):
                self.assertAlmostEqual(abs(math.degrees(cmath.phase(value / reference))), 90, delta=1)
            # Left and right totals oppose each other, which is what a surround decoder looks for.
            self.assertAlmostEqual(abs(math.degrees(cmath.phase(left / right))), 180, delta=1)
        lfe = render('5.1(side)', 'stereo', {'LFE': (60, 1.0)})
        self.assertAlmostEqual(max(map(abs, lfe['FL'])), 0, delta=0.001)

    def test_nothing_goes_over_full_scale_and_sides_are_balanced(self):
        for old, new in (('5.1', 'stereo'), ('7.1', 'stereo'), ('7.1', '5.1(side)'), ('6.1', '5.1')):
            out = render(old, new, {s: (997, 1.0) for s in downmix.LAYOUTS[old]})
            for name, samples in out.items():
                self.assertEqual(len(samples), FRAMES, (old, new, name))
                self.assertLessEqual(max(map(abs, samples[2000:])), 1.0005, (old, new, name))
            pair = ('FL', 'FR') if new == 'stereo' else tuple(downmix.LAYOUTS[new][-2:])
            left, right = (abs(phasor(out[name], 997)) for name in pair)
            self.assertLessEqual(abs(20 * math.log10(left / right)), 0.5, (old, new))

    def test_back_surrounds_go_into_the_surround_pair(self):
        out = render('7.1', '5.1(side)', {'BL': (1000, 1.0)})
        self.assertAlmostEqual(abs(phasor(out['SL'], 1000)), 0.368936, delta=0.002)
        self.assertAlmostEqual(abs(phasor(out['SR'], 1000)), 0.207468, delta=0.002)
        out = render('6.1', '5.1', {'BC': (1000, 1.0)})
        self.assertAlmostEqual(abs(phasor(out['BL'], 1000)), 0.414214, delta=0.002)
        self.assertAlmostEqual(abs(phasor(out['BR'], 1000)), 0.414214, delta=0.002)


class Copies(unittest.TestCase):
    """The copies made outside a join (step 5)."""
    TRACK = {'channel_layout': '5.1', 'sample_rate': '48000', 'channels': 6, 'sample_fmt': 's32p', 'bits_per_raw_sample': '24'}

    def test_a_downmixed_copy_hides_the_surround_unless_plain_is_chosen(self):
        import remux_helper as worker
        hidden, _ = worker.companion_parameters(self.TRACK, 'alac', {'stereo'}, downmix_style='surround')
        self.assertIn('aphaseshift=shift=0.5', hidden['filter'])
        plain, _ = worker.companion_parameters(self.TRACK, 'alac', {'stereo'}, downmix_style='plain')
        self.assertNotIn('aphaseshift', plain['filter'])
        self.assertTrue(plain['changes'][0].startswith('Downmix:'))
        seven = dict(self.TRACK, channel_layout='7.1', channels=8)
        ex, _ = worker.companion_parameters(seven, 'alac', {'5.1'}, downmix_style='surround')
        self.assertIn('Surround EX / Pro Logic IIx', ex['changes'][0])

    def test_a_job_word_that_is_not_a_choice_is_refused(self):
        import remux_helper as worker
        self.addCleanup(worker.use_downmix_style, None)
        with self.assertRaises(ValueError):
            worker.use_downmix_style('loud')
        worker.use_downmix_style('plain')
        self.assertEqual(worker.current_downmix_style(), 'plain')

    @unittest.skipUnless(FFMPEG, 'needs ffmpeg')
    def test_the_pro_logic_copy_cannot_go_over_full_scale(self):
        import remux_helper as worker
        speakers = downmix.LAYOUTS['5.1']
        source = f"aevalsrc=exprs='{'|'.join(['sin(2*PI*997*t)'] * len(speakers))}':c=5.1:s={RATE}:d=1"
        raw = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', '-f', 'lavfi', '-i', source, '-af',
                              worker.matrix_copy_filter('5.1'), '-f', 'f64le', '-c:a', 'pcm_f64le', '-'],
                             capture_output=True, check=True).stdout
        self.assertLessEqual(max(map(abs, struct.unpack(f'<{len(raw) // 8}d', raw)[4000:])), 1.0005)


if __name__ == '__main__':
    unittest.main()
