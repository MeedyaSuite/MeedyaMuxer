# Lossless companions of 7.1 sound: FLAC with the same speakers and ALAC marked 7.1 wide (#219, D-109, P2-A).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg on generated 24-bit 7.1 sound with a different tone in every channel. Apple's reader is a small
read-only program (tests/audio_read_check.swift) built once into a temporary folder; nothing is played."""
from array import array
import atexit
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import remux_helper as worker

FFMPEG = shutil.which('ffmpeg')
SWIFTC = shutil.which('swiftc')
READER = Path(__file__).with_name('audio_read_check.swift')
FALLBACKS = worker.SPEAKER_FALLBACKS
# Apple's tag for FLAC and PCM 7.1 (WAVE_7_1) and for ALAC's 7.1 wide (MPEG_7_1_C), read back from the files.
WAVE_7_1, MPEG_7_1_C = 0xBD0008, 0x7F0008
# ALAC's own channel order for 7.1 wide (C Lc Rc L R Ls Rs LFE), as places in FFmpeg's order (FL FR FC LFE BL BR FLC FRC).
ALAC_ORDER = [2, 6, 7, 0, 1, 4, 5, 3]
_reader = []


def run(*arguments):
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True).stdout


def reader():
    """Build Apple's read-only reader once. None when swiftc is missing."""
    if not SWIFTC:
        return None
    if not _reader:
        folder = tempfile.TemporaryDirectory(prefix='audioread-')
        atexit.register(folder.cleanup)
        binary = Path(folder.name, 'AudioReadCheck')
        built = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'cache')),
                                str(READER), '-o', str(binary)), capture_output=True, text=True)
        _reader.append(binary if built.returncode == 0 else None)
    return _reader[0]


def apple_reads(path, track):
    """What Apple's reader says about audio track number track (from 0) and its decoded samples: (text, samples)."""
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder, 'samples.raw')
        said = subprocess.run((str(reader()), str(path), str(out), str(track)), capture_output=True, text=True,
                              timeout=120)
        if said.returncode:
            raise RuntimeError(f'Apple could not read {path}: {said.stdout} {said.stderr}')
        samples = array('i')
        samples.frombytes(out.read_bytes())
    return said.stdout, samples


def layout_tag(text):
    line = next(line for line in text.splitlines() if line.startswith('decoded layout:'))
    return int(line.split('tag=')[1].split()[0])


def decoded(path, index, audio_filter=None):
    """The samples of one stream decoded to 32-bit integers, in the stream's own channel order."""
    filters = ('-af', audio_filter) if audio_filter else ()
    samples = array('i')
    samples.frombytes(run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{index}', *filters,
                          '-c:a', 'pcm_s32le', '-f', 's32le', '-'))
    return samples


def channel(samples, number, count=8):
    return samples[number::count]


def make_wav(path, channels=8, layout='7.1', bits=24, seconds=2):
    """A different steady tone in every channel, so that a channel in the wrong place shows."""
    inputs = []
    for number in range(channels):
        inputs += ['-f', 'lavfi', '-i', f'sine=frequency={300 + number * 170}:sample_rate=48000:duration={seconds}']
    joined = ''.join(f'[{number}:a]' for number in range(channels))
    run(FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex',
        f'{joined}amerge=inputs={channels},channelmap=channel_layout={layout}', '-c:a', f'pcm_s{bits}le', path)


def make_clip(path, wav, codec, title=None, extra=(), second=None, video='libx264'):
    """A short picture with the sound in wav, named by the file's extension. second adds another audio file."""
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
               '-i', wav]
    if second:
        command += ['-i', second]
    command += ['-map', '0:v', '-map', '1:a', *(('-map', '2:a') if second else ()), '-c:v', video,
                '-pix_fmt', 'yuv420p', '-c:a:0', codec, '-metadata:s:a:0', 'language=eng']
    if codec == 'flac':
        command += ['-sample_fmt:a:0', 's32', '-bits_per_raw_sample:a:0', '24']
    if second:
        command += ['-c:a:1', 'ac3', '-b:a:1', '384k', '-metadata:s:a:1', 'language=eng']
    if title:
        command += ['-metadata:s:a:0', f'handler_name={title}', '-metadata:s:a:0', f'title={title}']
    run(*command, *extra, path)


def tracks(path):
    return worker.probe(path)['streams']


@unittest.skipUnless(FFMPEG and shutil.which('ffprobe'), 'FFmpeg is required')
class SevenPointOneCompanionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp(prefix='companions219-'))
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        wav = cls.folder / 'seven-one.wav'
        make_wav(wav)
        wav32 = cls.folder / 'seven-one-32.wav'
        make_wav(wav32, bits=32)
        wav51 = cls.folder / 'five-one.wav'
        make_wav(wav51, channels=6, layout='5.1')
        stereo = cls.folder / 'two.wav'
        make_wav(stereo, channels=2, layout='stereo')
        # PCM 7.1 in MOV stands in for a lossless track whose speakers are known: FFmpeg's TrueHD encoder cannot
        # make 7.1 and Matroska does not keep PCM speaker names. The Atmos name is in the track's handler name.
        cls.plain = cls.folder / 'plain.mov'
        make_clip(cls.plain, wav, 'pcm_s24le')
        cls.atmos = cls.folder / 'atmos.mov'
        make_clip(cls.atmos, wav, 'pcm_s24le', 'Dolby Atmos TrueHD 7.1')
        cls.deep = cls.folder / 'deep.mov'
        make_clip(cls.deep, wav32, 'pcm_s32le')
        cls.five = cls.folder / 'five.mov'
        make_clip(cls.five, wav51, 'pcm_s24le')
        cls.two = cls.folder / 'two.mov'
        make_clip(cls.two, stereo, 'pcm_s24le')
        cls.flac_mkv = cls.folder / 'flac.mkv'
        make_clip(cls.flac_mkv, wav, 'flac')
        cls.flac_mp4 = cls.folder / 'flac.mp4'
        make_clip(cls.flac_mp4, wav, 'flac')
        cls.wav = wav

    def job(self, source, extension, codecs, fallback=None, name=None, **more):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        output = folder / (name or f'out.{extension}')
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': codecs, **more}
        if fallback:
            job['speaker_fallback'] = fallback
        printed = io.StringIO()
        status = 0
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'stage_apple_alac', side_effect=AssertionError('Apple ALAC used')):
            try:
                worker.run_native_job(job, batch=True)
            except SystemExit as stopped:
                status = stopped.code
        return output, printed.getvalue(), status

    def audio(self, path):
        return [track for track in tracks(path) if track['codec_type'] == 'audio']

    # The capability table, and the plan the parameters give.
    def test_a_7_1_source_goes_to_7_1_wide_with_the_map_and_the_plain_change_text(self):
        track = worker.probe(self.plain)['streams'][1]
        layouts = worker.encoder_layouts('alac')
        for fallback in ('flac-and-alac-wide', 'alac-wide'):
            target, reason = worker.companion_parameters(track, 'alac', layouts, fallback)
            self.assertIsNone(reason)
            self.assertEqual((target['layout'], target['channels'], target['depth'], target['apple_encoder']),
                             ('7.1(wide)', 8, 24, None))
            self.assertEqual(target['filter'], 'channelmap=map=FL-FL|FR-FR|FC-FC|LFE-LFE|BL-BL|BR-BR|SL-FLC|SR-FRC:'
                                               'channel_layout=7.1(wide)')
            self.assertEqual(target['changes'], ('Speaker labels: 7.1 → 7.1 wide. Every channel is kept; side '
                                                 'surrounds play from the front on Apple players.',))
        down, _ = worker.companion_parameters(track, 'alac', layouts, 'alac-downmix')
        today, _ = worker.companion_parameters(track, 'alac', layouts)
        self.assertEqual((down['layout'], down['channels']), ('5.1', 6))
        self.assertEqual(down, today)
        exact, _ = worker.companion_parameters(track, 'flac', worker.encoder_layouts('flac'), 'flac-and-alac-wide')
        self.assertEqual((exact['layout'], exact['channels'], exact['changes'], exact['filter']), ('7.1', 8, (), ''))

    def test_eight_channels_never_reach_an_apple_encoder_or_a_bare_alac(self):
        layouts = worker.encoder_layouts('alac')
        for source in (self.plain, self.deep):
            track = worker.probe(source)['streams'][1]
            for fallback in (None, *FALLBACKS):
                target, reason = worker.companion_parameters(track, 'alac', layouts, fallback)
                if reason:
                    continue
                with self.subTest(source=source.name, fallback=fallback):
                    self.assertFalse(target['apple_encoder'] and target['channels'] > 6)
                    # Eight channels are written only through the relabelling, never as they stand.
                    self.assertTrue(target['channels'] < 8 or 'channelmap' in target['filter'])
        # Six channels at 32 bits still use Apple's encoder where this Mac has it (unchanged).
        five = worker.probe(self.five)['streams'][1]
        if worker.has_ffmpeg_decoder('alac_at') and worker.find_tool('afconvert', ('/usr/bin',)):
            wav32 = self.folder / 'five-32.wav'
            make_wav(wav32, channels=6, layout='5.1', bits=32)
            clip = self.folder / 'five-32.mov'
            make_clip(clip, wav32, 'pcm_s32le')
            target, _ = worker.companion_parameters(worker.probe(clip)['streams'][1], 'alac', layouts, 'flac-and-alac-wide')
            self.assertTrue(target['apple_encoder'])
        self.assertEqual(five['channels'], 6)

    def test_five_one_and_stereo_plans_do_not_depend_on_the_setting(self):
        layouts = worker.encoder_layouts('alac')
        for source in (self.five, self.two):
            track = worker.probe(source)['streams'][1]
            before = worker.companion_parameters(track, 'alac', layouts)
            for fallback in FALLBACKS:
                with self.subTest(source=source.name, fallback=fallback):
                    self.assertEqual(worker.companion_parameters(track, 'alac', layouts, fallback), before)
            self.assertEqual(before[0]['changes'], ())
            self.assertNotEqual(before[0]['layout'], '7.1(wide)')

    # Whole jobs on generated files.
    def test_mp4_gets_flac_then_alac_wide_with_the_same_samples_and_apple_reads_both(self):
        output, text, status = self.job(self.atmos, 'mp4', ['alac'])
        self.assertFalse(status, text)
        audio = self.audio(output)
        self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', 'flac', 'alac'])
        self.assertEqual([t.get('channel_layout') for t in audio], ['7.1', '7.1', '7.1(wide)'])
        source = decoded(self.atmos, 1)
        flac, alac = decoded(output, audio[1]['index']), decoded(output, audio[2]['index'])
        self.assertEqual(flac, source)
        # Each channel carries its own tone to the same place, and the side pair is the front-centre pair.
        self.assertEqual(alac, source)
        for number in range(8):
            self.assertEqual(channel(alac, number), channel(source, number))
        self.assertEqual([t['disposition']['default'] for t in audio], [1, 0, 0])
        self.assertEqual(user_title(audio[1]), 'English · FLAC 7.1 · Atmos bed, no Atmos')
        self.assertEqual(user_title(audio[2]), 'English · ALAC 7.1 wide · Atmos bed, no Atmos (side surrounds play '
                                               'from the front on Apple players)')
        self.assertIn('Track 2 → FLAC companion, 7.1, 48 kHz, 24-bit. Encoder: FFmpeg FLAC.', text)
        self.assertIn('Track 2 → ALAC companion, 7.1 wide, 48 kHz, 24-bit. Encoder: FFmpeg ALAC. Decoded samples '
                      'match the source through the same relabelling.', text)
        if not reader():
            self.skipTest('swiftc is missing, so Apple was not asked')
        first = 1
        said, samples = apple_reads(output, first)
        self.assertIn('format=flac', said)
        self.assertEqual((layout_tag(said), len(samples) // 8), (WAVE_7_1, len(source) // 8))
        self.assertEqual(samples, source)
        said, samples = apple_reads(output, 2)
        self.assertIn('format=alac', said)
        self.assertIn('channels=8', said)
        self.assertEqual(layout_tag(said), MPEG_7_1_C)
        # Apple hands the samples back in ALAC's own order of places; each is still the tone sent to that place.
        for place, number in enumerate(ALAC_ORDER):
            self.assertEqual(channel(samples, place), channel(source, number))

    def test_the_two_copies_sit_right_after_their_original_and_never_become_the_default(self):
        plain = self.folder / 'owner-example.mov'
        make_clip(plain, self.wav, 'pcm_s24le', 'TrueHD 7.1', second=self.folder / 'five-one.wav')
        # An E-AC-3 track named Atmos is the default, and an AC-3 track follows. FFmpeg's E-AC-3 encoder stops at
        # 5.1, so it stands in for the E-AC-3 Atmos 7.1 track of the owner's example.
        owner = self.folder / 'owner.mov'
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-f', 'lavfi', '-i',
            f'sine=frequency=500:sample_rate=48000:duration=2,aformat=channel_layouts=5.1(side)', '-map', '0:v',
            '-map', '0:a:0', '-map', '0:a:1', '-map', '1:a', '-c', 'copy', '-c:a:2', 'eac3', '-b:a:2', '448k',
            '-metadata:s:a:2', 'language=eng', '-metadata:s:a:2', 'handler_name=Dolby Digital Plus with Dolby Atmos',
            '-disposition:a:0', '0', '-disposition:a:1', '0', '-disposition:a:2', 'default', owner)
        before = self.job(owner, 'mp4', [])
        self.assertFalse(before[2], before[1])
        after = self.job(owner, 'mp4', ['alac'])
        self.assertFalse(after[2], after[1])
        old, new = self.audio(before[0]), self.audio(after[0])
        names = [t['codec_name'] for t in old]
        self.assertEqual(sorted(names), ['ac3', 'eac3', 'pcm_s24le'])
        # The originals keep their order, and the copies of the 7.1 track follow it directly.
        self.assertEqual([t['codec_name'] for t in new], ['pcm_s24le', 'flac', 'alac', *names[1:]])
        self.assertEqual([t['codec_name'] for t in new if t['disposition']['default']], ['eac3'])
        self.assertEqual([t['codec_name'] for t in old if t['disposition']['default']], ['eac3'])
        for companion in new[1:3]:
            self.assertEqual(companion['disposition']['default'], 0)
            self.assertEqual(companion['disposition'].get('original', 0), 0)
        self.assertEqual([t['disposition']['default'] for t in new if t['codec_name'] not in {'flac', 'alac'}],
                         [t['disposition']['default'] for t in old])

    def test_mov_gets_the_wide_alac_only_and_apple_reads_it(self):
        output, text, status = self.job(self.plain, 'mov', ['alac'])
        self.assertFalse(status, text)
        audio = self.audio(output)
        self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', 'alac'])
        self.assertEqual(audio[1]['channel_layout'], '7.1(wide)')
        source = decoded(self.plain, 1)
        self.assertEqual(decoded(output, audio[1]['index']), source)
        self.assertEqual(user_title(audio[1]), 'English · ALAC 7.1 wide (side surrounds play from the front on Apple '
                                               'players)')
        if reader():
            said, samples = apple_reads(output, 1)
            self.assertEqual(layout_tag(said), MPEG_7_1_C)
            for place, number in enumerate(ALAC_ORDER):
                self.assertEqual(channel(samples, place), channel(source, number))
        # MOV cannot hold FLAC: asking for it is refused, and the setting "FLAC only" gives no copy and says why.
        _, said, status = self.job(self.plain, 'mov', ['flac'])
        self.assertTrue(status)
        output, text, status = self.job(self.plain, 'mov', ['alac'], 'flac')
        self.assertFalse(status, text)
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s24le'])
        self.assertIn('MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting.', text)

    def test_mkv_keeps_every_channel_in_the_wide_alac_and_never_adds_flac_to_a_flac_track(self):
        output, text, status = self.job(self.flac_mkv, 'mkv', ['alac'])
        self.assertFalse(status, text)
        audio = self.audio(output)
        self.assertEqual([t['codec_name'] for t in audio], ['flac', 'alac'])
        self.assertEqual(audio[1]['channel_layout'], '7.1(wide)')
        source = decoded(self.flac_mkv, 1)
        self.assertEqual(decoded(output, audio[1]['index']), source)
        self.assertEqual([t['disposition']['default'] for t in audio], [1, 0])
        # Asking for FLAC as well adds nothing for a FLAC track.
        output, text, status = self.job(self.flac_mkv, 'mkv', ['alac', 'flac'])
        self.assertFalse(status, text)
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['flac', 'alac'])

    def test_mp4_from_a_flac_source_gets_the_wide_alac_and_apple_reads_it(self):
        output, text, status = self.job(self.flac_mp4, 'mp4', ['alac'])
        self.assertFalse(status, text)
        audio = self.audio(output)
        self.assertEqual([t['codec_name'] for t in audio], ['flac', 'alac'])
        if reader():
            said, samples = apple_reads(output, 1)
            self.assertEqual(layout_tag(said), MPEG_7_1_C)
            source = decoded(self.flac_mp4, 1)
            for place, number in enumerate(ALAC_ORDER):
                self.assertEqual(channel(samples, place), channel(source, number))

    def test_nothing_is_mixed_down_unless_the_setting_says_so(self):
        expected = {'flac-and-alac-wide': ['pcm_s24le', 'flac', 'alac'], 'flac': ['pcm_s24le', 'flac'],
                    'alac-wide': ['pcm_s24le', 'alac'], 'alac-downmix': ['pcm_s24le', 'alac'],
                    'skip': ['pcm_s24le']}
        for fallback in FALLBACKS:
            with self.subTest(fallback=fallback):
                output, text, status = self.job(self.plain, 'mp4', ['alac'], fallback)
                self.assertFalse(status, text)
                audio = self.audio(output)
                self.assertEqual([t['codec_name'] for t in audio], expected[fallback])
                self.assertEqual([t['channels'] for t in audio[1:]], [6 if fallback == 'alac-downmix' else 8] * (
                    len(audio) - 1))
                if fallback == 'alac-downmix':
                    self.assertIn('Downmix', user_title(audio[1]))
        # A job from an older app names no setting and gets the default.
        output, text, status = self.job(self.plain, 'mp4', ['alac'])
        self.assertEqual([t['codec_name'] for t in self.audio(output)], expected['flac-and-alac-wide'])
        _, text, status = self.job(self.plain, 'mp4', ['alac'], 'something-else')
        self.assertTrue(status)

    def test_a_32_bit_7_1_source_is_never_sent_to_an_apple_encoder(self):
        track = worker.probe(self.deep)['streams'][1]
        target, _ = worker.companion_parameters(track, 'alac', worker.encoder_layouts('alac'), 'alac-wide')
        self.assertIsNone(target['apple_encoder'])
        output, text, status = self.job(self.deep, 'mp4', ['alac'], 'alac-wide')
        self.assertFalse(status, text)
        # The depth would drop from 32 to 24 bits, which no speaker setting agrees to.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s32le'])
        self.assertIn('Bit depth: 32 → 24 bits', text)

    def test_five_one_and_stereo_jobs_give_what_they_gave_before(self):
        # A FLAC copy of a 5.1 track reads back as 5.1(side) and stops at the check. That was so before (#219 note).
        for source, layout, channels, kinds in ((self.five, '5.1', 6, (['alac'],)),
                                                (self.two, 'stereo', 2, (['alac'], ['flac']))):
            for codecs in kinds:
                with self.subTest(source=source.name, codecs=codecs):
                    output, text, status = self.job(source, 'mp4', codecs)
                    self.assertFalse(status, text)
                    audio = self.audio(output)
                    self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', codecs[0]])
                    self.assertEqual((audio[1]['channel_layout'], audio[1]['channels']), (layout, channels))
                    self.assertEqual(decoded(output, audio[1]['index']), decoded(source, 1))
                    self.assertNotIn('wide', user_title(audio[1]))

    def test_an_auro_protected_7_1_track_gets_the_exact_flac_only(self):
        output, text, status = self.job(self.plain, 'mp4', ['alac'], auro_detected=[1])
        self.assertFalse(status, text)
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s24le', 'flac'])
        self.assertIn('Auro-3D', text)
        self.assertIn('speaker layout', text)
        self.assertEqual(decoded(output, self.audio(output)[1]['index']), decoded(self.plain, 1))
        # The exact copy is allowed, a relabelled one is not.
        track = dict(worker.probe(self.plain)['streams'][1], auro=True)
        wide, _ = worker.companion_parameters(track, 'alac', worker.encoder_layouts('alac'), 'alac-wide')
        exact, _ = worker.companion_parameters(track, 'flac', worker.encoder_layouts('flac'), 'alac-wide')
        self.assertIn('Auro-3D', worker.auro_copy_blocker(track, 'alac', wide))
        self.assertIsNone(worker.auro_copy_blocker(track, 'flac', exact))

    # What the app is told before anything runs.
    def test_inspection_lists_the_companions_for_mkv_mp4_and_mov_sources(self):
        for source in (self.plain, self.flac_mkv, self.flac_mp4):
            with self.subTest(source=source.name):
                plans = worker.queue_inspection(worker.probe(source), str(source))['companionPlans']
                self.assertEqual(set(plans), {'MKV', 'MP4', 'MOV'})
                for container in plans.values():
                    self.assertEqual(set(container['alac']), set(FALLBACKS))
                    self.assertIsInstance(container['flac'], list)
                for outcome in (item for container in plans.values() for item in container['alac']['skip']):
                    self.assertEqual(outcome['adds'], [])
        plans = worker.queue_inspection(worker.probe(self.atmos), str(self.atmos))['companionPlans']
        default = plans['MP4']['alac']['flac-and-alac-wide'][0]
        self.assertEqual((default['track'], default['source']), (2, 'PCM_S24LE 7.1'))
        self.assertEqual([item['codec'] for item in default['adds']], ['flac', 'alac'])
        self.assertEqual([item['layout'] for item in default['adds']], ['7.1', '7.1(wide)'])
        self.assertEqual([item['encoder'] for item in default['adds']], ['FFmpeg FLAC', 'FFmpeg ALAC'])
        self.assertEqual([item['upToBytes'] for item in default['adds']], [2 * 48000 * 8 * 3] * 2)
        self.assertEqual(default['adds'][0]['title'], 'English · FLAC 7.1 · Atmos bed, no Atmos')
        self.assertEqual(default['skipped'], [])
        mov = plans['MOV']['alac']['flac-and-alac-wide'][0]
        self.assertEqual([item['codec'] for item in mov['adds']], ['alac'])
        self.assertEqual(mov['skipped'][0]['reason'], 'MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting.')
        self.assertEqual([item['codec'] for item in plans['MKV']['flac'][0]['adds']], ['flac'])
        self.assertEqual(plans['MOV']['flac'][0]['adds'], [])
        wide = plans['MP4']['alac']['alac-wide'][0]
        self.assertEqual([item['codec'] for item in wide['adds']], ['alac'])
        down = plans['MP4']['alac']['alac-downmix'][0]
        self.assertEqual(down['adds'][0]['layout'], '5.1')
        # The file with no lossless sound to copy has an empty plan.
        self.assertEqual(json.dumps(worker.queue_inspection(worker.probe(self.flac_mkv))['companionPlans']['MKV'][
            'flac']), '[]')

    def test_the_run_is_refused_before_writing_when_the_space_cannot_hold_the_copies(self):
        free = shutil.disk_usage(self.folder)._replace(free=1_000_000)
        with patch('shutil.disk_usage', return_value=free):
            output, text, status = self.job(self.plain, 'mp4', ['alac'])
        self.assertTrue(status)
        self.assertRegex(text, r'Not enough free space beside the destination: about [\d.]+ (GB|MB) is needed \(the copy plus '
                               r'up to [\d.]+ (GB|MB) of lossless sound\); [\d.]+ (GB|MB) is free\.')
        self.assertFalse(output.exists())
        # Files with no lossless copy are not checked at all.
        with patch('shutil.disk_usage', return_value=free):
            _, text, status = self.job(self.plain, 'mp4', [])
        self.assertNotIn('Not enough free space', text)

    def test_flac_goes_before_alac_and_the_sort_keeps_them_with_their_original(self):
        original = {'index': 1, 'codec_type': 'audio', 'codec_name': 'truehd', 'channels': 8, 'channel_layout': '7.1',
                    'tags': {'language': 'eng'}}
        other = {'index': 2, 'codec_type': 'audio', 'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1',
                 'tags': {'language': 'eng'}}
        flac = {'channels': 8}
        planned = [(original, None, False), (other, None, False), (original, 'flac', False), (original, 'alac', False)]
        ordered, targets = worker.sort_planned_audio(planned, {2: flac, 3: flac})
        self.assertEqual([(t['index'], codec) for t, codec, _ in ordered], [(1, None), (1, 'flac'), (1, 'alac'),
                                                                            (2, None)])
        self.assertEqual(set(targets), {1, 2})

    def test_titles_say_the_format_the_speakers_and_the_bed(self):
        plain = worker.probe(self.plain)['streams'][1]
        flac = {'channels': 8, 'layout': '7.1'}
        wide = {'channels': 8, 'layout': '7.1(wide)'}
        self.assertEqual(worker.companion_title(plain, 'flac', flac), 'English · FLAC 7.1')
        self.assertEqual(worker.companion_title(plain, 'alac', wide), 'English · ALAC 7.1 wide (side surrounds play '
                                                                      'from the front on Apple players)')
        dts = dict(plain, codec_name='dts', profile='DTS-HD MA + DTS:X')
        self.assertEqual(worker.companion_title(dts, 'flac', flac), 'English · FLAC 7.1 · DTS:X bed, no DTS:X')
        # Anything but a 7.1 track keeps its ordinary name.
        self.assertIsNone(worker.companion_title(dict(plain, channel_layout='5.1'), 'flac', {'channels': 6,
                                                                                            'layout': '5.1'}))

    def test_the_decision_names_the_setting(self):
        self.assertEqual(worker.DEFAULT_SPEAKER_FALLBACK, 'flac-and-alac-wide')
        self.assertEqual(FALLBACKS, ('flac-and-alac-wide', 'flac', 'alac-wide', 'alac-downmix', 'skip'))


def user_title(stream):
    tags = worker.user_tags(stream)
    return tags.get('title') or tags.get('name') or tags.get('handler_name')


if __name__ == '__main__':
    unittest.main()
