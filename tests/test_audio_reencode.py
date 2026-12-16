# Tests for the optional re-encode of oversized sound tracks (#512, D-323, D-327).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Rules and tables, the Dolby header reader against what FFmpeg was told to write, and real remuxes of one-second
clips: settings kept, sync kept, losses listed, and the source track kept when a check fails."""
from pathlib import Path
import array
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import audio_reencode as reencode
import remux_helper as worker

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
# Silence for half a second, then a loud tone, so a shift in time shows.
TONE = ('-f', 'lavfi', '-i', 'aevalsrc=if(gte(t\\,0.5)\\,0.8*sin(2*PI*440*t)\\,0):d=1:s=48000')
PICTURE = ('-f', 'lavfi', '-i', 'testsrc=size=64x64:rate=25:duration=1')
# 5.1(side) from one tone, so every channel has sound.
SIX = ('-af', 'pan=5.1(side)|c0=c0|c1=c0|c2=c0|c3=c0|c4=c0|c5=c0')


def stream(**changes):
    """A probed Dolby Digital stereo track with the given differences."""
    return dict({'index': 1, 'codec_type': 'audio', 'codec_name': 'ac3', 'channels': 2, 'channel_layout': 'stereo',
                 'sample_rate': '48000', 'bit_rate': '640000'}, **changes)


class RuleTests(unittest.TestCase):
    def test_refused_tracks(self):
        fine = {'acmod': 2, 'bit_rate': 640000}
        self.assertIsNone(reencode.ineligible(stream(), fine))
        for track, settings, spatial in (
                (stream(codec_name='truehd'), fine, False),
                (stream(codec_name='aac'), fine, False), (stream(codec_name='mp3'), fine, False),
                (stream(channels=8, channel_layout='7.1'), fine, False),
                (stream(codec_name='eac3', profile='Dolby Digital Plus + Dolby Atmos'), fine, False),
                (stream(), fine, True), (stream(), None, False), (stream(), {'acmod': 0}, False),
                (stream(), {'acmod': 7, 'dependent': True}, False), (stream(sample_rate='24000'), fine, False)):
            self.assertIsNotNone(reencode.ineligible(track, settings, spatial), (track, settings, spatial))

    def test_worker_calls_atmos_spatial(self):
        self.assertTrue(worker.reencode_spatial(stream(profile='Dolby Digital Plus + Dolby Atmos'), set()))
        self.assertFalse(worker.reencode_spatial(stream(), set()))

    def test_only_plain_dts_is_offered(self):
        def dts(**changes):
            return stream(codec_name='dts', bit_rate='1536000', **dict({'profile': 'DTS'}, **changes))
        for profile in ('DTS', 'DTS-ES'):
            self.assertTrue(worker.reencode_plain_dts({'streams': []}, dts(profile=profile)), profile)
        for profile in ('DTS-HD MA', 'DTS-HD HRA', 'DTS-HD MA + DTS:X', 'DTS-HD MA + DTS:X IMAX', 'DTS Express',
                        'DTS 96/24', '', 'something new'):
            self.assertFalse(worker.reencode_plain_dts({'streams': []}, dts(profile=profile)), profile)
        self.assertFalse(worker.reencode_plain_dts({'streams': []}, dts(tags={'title': 'DTS Headphone:X'})))
        self.assertIsNotNone(reencode.ineligible(dts(), {'acmod': 7}, False, False))
        self.assertIsNotNone(reencode.ineligible(dts(channels=7, channel_layout='6.1'), {'acmod': 7}))
        for channels, rate, expected in ((6, 1509, True), (6, 755, True), (6, 640, False), (2, 384, True),
                                         (2, 320, False), (5, 448, False)):
            self.assertEqual(reencode.oversized(dts(channels=channels), rate), expected, (channels, rate))

    def test_dts_losses(self):
        settings = {'acmod': 7, 'dialnorm': -27, 'es_matrix': True, 'lt_rt': False}
        for codec in ('ac3', 'aac'):
            headings = [item['heading'] for item in reencode.losses(settings, codec)]
            self.assertIn('DTS-ES matrix mark', headings)
            self.assertNotIn('Other Dolby details', headings)
        self.assertIn('Dialogue level', headings)
        self.assertIn('Not recommended', reencode.not_recommended('aac', 6, 384, settings))
        self.assertEqual(reencode.carried(settings, 'ac3'), {'dialnorm': -27})

    def test_rates(self):
        self.assertEqual(reencode.rate_choices('ac3', 2, 640), (192, [96, 112, 128, 160, 192, 224, 256, 320, 384, 448]))
        for codec in reencode.TABLE:
            for channels in (1, 2, 6):
                for source in (64, 128, 200, 384, 448, 640, 1536):
                    default, rates = reencode.rate_choices(codec, channels, source)
                    self.assertTrue(all(rate < source for rate in rates))
                    self.assertTrue(default in rates if rates else default is None)
        self.assertTrue(all(r in reencode.AC3_RATES for row in reencode.TABLE['ac3'].values() for r in row[1]))
        self.assertEqual(reencode.rate_choices('ac3', 8, 1536), (None, []))
        self.assertNotIn('dts', reencode.TARGET_NAMES)

    def test_oversized_hint(self):
        cases = ((1, 'ac3', 224, True), (1, 'ac3', 192, False), (2, 'ac3', 384, True), (2, 'ac3', 320, False),
                 (5, 'ac3', 640, True), (6, 'ac3', 640, False), (6, 'eac3', 1536, True), (6, 'eac3', 1024, False))
        for channels, codec, rate, expected in cases:
            self.assertEqual(reencode.oversized(stream(channels=channels, codec_name=codec), rate), expected,
                             (channels, codec, rate))

    def test_aac_lists_its_losses_and_is_marked(self):
        settings = {'acmod': 2, 'dialnorm': -27, 'dsur_mode': 2, 'dmix_mode': 1, 'audio_service_type': 2}
        headings = [item['heading'] for item in reencode.losses(settings, 'aac')]
        for heading in ('Re-encoded', 'Dynamic range compression values', 'Dialogue level', 'Dolby Surround flag',
                        'Downmix preference', 'Service type'):
            self.assertIn(heading, headings)
        self.assertIn('4 dB louder', str(reencode.losses(settings, 'aac')))
        self.assertIn('Not recommended', reencode.not_recommended('aac', 2, 192, settings))
        self.assertEqual([item['heading'] for item in reencode.losses(settings, 'ac3')],
                         ['Re-encoded', 'Dynamic range compression values'])

    def test_job_validation(self):
        self.assertEqual(worker.reencode_request({}), {})
        self.assertEqual(worker.reencode_request({'audio_reencode': [{'stream': 1, 'codec': 'ac3', 'bit_rate': 192}]}),
                         {1: {'codec': 'ac3', 'bit_rate': 192}})
        good = {'stream': 1, 'codec': 'ac3', 'bit_rate': 192}
        for bad in ('x', [1], [dict(good, codec='dts')], [dict(good, stream=True)], [dict(good, bit_rate='192')],
                    [good, good]):
            with self.assertRaises(ValueError):
                worker.reencode_request({'audio_reencode': bad})

    def test_app_and_worker_wiring(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        for text in ('audio_reencode', 'suggest_audio_reencode', 'audioReencode'):
            self.assertIn(text, app)
        build = (ROOT / 'BuildApp.command').read_text()
        self.assertIn('audio_reencode.py', build)
        self.assertIn('AudioReencodeViews.swift', build)


@unittest.skipUnless(FFMPEG and FFPROBE, 'ffmpeg and ffprobe are needed')
class RealClipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix='reencode-')
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)

    def make(self, name, sound, *before):
        """A clip with one video track and the given sound options."""
        path = self.root / name
        if not path.exists():
            subprocess.run([FFMPEG, '-v', 'error', '-y', *PICTURE, *before, *TONE, '-map', '0:v', '-map', '1:a',
                            '-c:v', 'mpeg4', *sound, str(path)], check=True)
        return path

    def run_remux(self, source, name, codec, rate):
        """Remux with one chosen re-encode; returns (output, Run Log lines, FFmpeg commands)."""
        output, lines, commands = self.root / name, [], []
        output.unlink(missing_ok=True)
        real = subprocess.Popen

        def watch(command, *args, **kwargs):
            commands.append([str(part) for part in command])
            return real(command, *args, **kwargs)

        with mock.patch.object(subprocess, 'Popen', watch):
            worker.remux(source, output, lines.append, audio_reencode={1: {'codec': codec, 'bit_rate': rate}})
        return output, lines, commands

    def sound(self, path):
        return [s for s in worker.probe(path)['streams'] if s['codec_type'] == 'audio']

    def settings(self, path):
        track = self.sound(path)[0]
        return reencode.first_settings(FFMPEG, FFPROBE, path, track['index'], track['codec_name'])

    def onset(self, path):
        """The first loud sample, counted in samples from the start of the file's clock."""
        track = self.sound(path)[0]
        data = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', f'0:{track["index"]}', '-ac', '1',
                               '-af', 'aresample=async=1:first_pts=0', '-f', 's16le', '-'],
                              check=True, capture_output=True).stdout
        return next(i for i, value in enumerate(array.array('h', data)) if abs(value) > 8000)

    def test_reader_matches_what_the_encoder_was_told(self):
        told = {'dialnorm': -27, 'dmix_mode': 1, 'ltrt_cmixlev': '0.707106', 'ltrt_surmixlev': '0.594603',
                'loro_cmixlev': '0.840896', 'loro_surmixlev': '0.500000', 'dsurex_mode': 2, 'mixing_level': 105,
                'room_type': 2, 'copyright': 1, 'original': 0, 'audio_service_type': 2}
        options = [part for name, value in told.items() for part in (f'-{name}', str(value))]
        for codec in ('ac3', 'eac3'):
            clip = self.make(f'reader-{codec}.mkv', (*SIX, '-c:a', codec, *options))
            found = self.settings(clip)
            for name, value in told.items():
                self.assertEqual(str(found.get(name)), str(value), (codec, name))
            stereo = self.make(f'reader2-{codec}.mkv', ('-ac', '2', '-c:a', codec, '-dsur_mode', '2',
                                                        '-dheadphone_mode', '2', '-dialnorm', '-24'))
            found = self.settings(stereo)
            self.assertEqual((found['dsur_mode'], found['dheadphone_mode'], found['dialnorm']), (2, 2, -24), codec)

    def test_dolby_digital_stereo_keeps_surround_and_dialogue_level(self):
        source = self.make('surround.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k', '-dsur_mode', '2',
                                            '-dialnorm', '-27', '-metadata:s:a:0', 'language=eng'))
        for extension in ('mkv', 'mp4'):
            with self.subTest(extension):
                output, lines, commands = self.run_remux(source, f'surround-out.{extension}', 'ac3', 192)
                track = self.sound(output)[0]
                self.assertEqual((track['codec_name'], track['channels'], track['bit_rate']), ('ac3', 2, '192000'))
                found = self.settings(output)
                self.assertEqual((found['dsur_mode'], found['dialnorm']), (2, -27))
                # Within 5 samples (a tenth of a millisecond); the encoder's own delay would be 256.
                self.assertLess(abs(self.onset(output) - self.onset(source)), 5)
                encode = next(c for c in commands if '-c:1' in c)
                self.assertEqual(encode[encode.index('-drc_scale:1') + 1], '0')
                self.assertLess(encode.index('-drc_scale:1'), encode.index('-i'))
                self.assertTrue(any('re-encoded to Dolby Digital 192 kb/s as chosen' in line
                                    and 'Dolby Surround' in line and 'smaller' in line for line in lines), lines)
                self.assertTrue(source.exists())

    def test_dolby_digital_plus_keeps_downmix_settings(self):
        source = self.make('plus.mkv', (*SIX, '-c:a', 'eac3', '-b:a', '1536k', '-dmix_mode', '1', '-ltrt_cmixlev',
                                        '0.707106', '-loro_surmixlev', '0.500000', '-dialnorm', '-25'))
        output, lines, _ = self.run_remux(source, 'plus-out.mkv', 'eac3', 640)
        self.assertEqual(self.sound(output)[0]['channels'], 6, lines)
        found = self.settings(output)
        self.assertEqual((found['dmix_mode'], found['ltrt_cmixlev'], found['loro_surmixlev'], found['dialnorm']),
                         (1, '0.707106', '0.500000', -25))

    def test_aac_replaces_the_track(self):
        source = self.make('foraac.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k', '-dialnorm', '-27'))
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension):
                output, lines, _ = self.run_remux(source, f'aac-out.{extension}', 'aac', 192)
                self.assertEqual([t['codec_name'] for t in self.sound(output)], ['aac'], lines)
                self.assertTrue(any('Dialogue level' in line for line in lines), lines)

    def dts_clip(self, name, sound, version=None, level=0, es=False):
        """A clip with FFmpeg's experimental DTS encoder (fixtures only). The header's encoder version, dialogue
        level and ES bit are then set by hand, since the encoder has no options for them."""
        raw = self.root / f'{name}.dts'
        subprocess.run([FFMPEG, '-v', 'error', '-y', *TONE, *sound, '-c:a', 'dca', '-strict', '-2', str(raw)],
                       check=True)
        data = bytearray(raw.read_bytes())
        if version is not None:
            at, starts = data.find(b'\x7f\xfe\x80\x01'), 0
            while at >= 0:
                head = int.from_bytes(data[at:at + 16], 'big')
                # Bit positions from the start of a frame without a header CRC (ETSI TS 102 114, Table 5-1).
                for first, width, value in ((89, 4, version), (95, 3, int(es)), (100, 4, level)):
                    shift = 128 - first - width
                    head = head & ~(((1 << width) - 1) << shift) | value << shift
                data[at:at + 16] = head.to_bytes(16, 'big')
                starts += 1
                at = data.find(b'\x7f\xfe\x80\x01', at + 96)
            self.assertGreater(starts, 10)
            raw.write_bytes(bytes(data))
        path = self.root / f'{name}.mkv'
        subprocess.run([FFMPEG, '-v', 'error', '-y', *PICTURE, '-i', str(raw), '-map', '0:v', '-map', '1:a', '-c:v',
                        'mpeg4', '-c:a', 'copy', str(path)], check=True)
        return path

    def test_plain_dts_is_offered_and_its_level_carried(self):
        source = self.dts_clip('level', (*SIX, '-b:a', '1536k'), version=7, level=4, es=True)
        found = self.settings(source)
        self.assertEqual((found['dialnorm'], found['es_matrix'], found['dependent']), (-27, True, False))
        listed = worker.reencode_inspection(worker.probe(source), source)
        self.assertEqual([(t['oversized'], t['label'].startswith('DTS 5.1')) for t in listed], [(True, True)])
        self.assertIn('DTS-ES matrix mark', str(listed[0]['formats'][0]['losses']))
        for codec, rate in (('ac3', 448), ('eac3', 640), ('aac', 384)):
            for extension in ('mkv', 'mp4'):
                with self.subTest(codec=codec, extension=extension):
                    output, lines, commands = self.run_remux(source, f'dts-{codec}.{extension}', codec, rate)
                    self.assertEqual(self.sound(output)[0]['codec_name'], codec, lines)
                    self.assertNotIn('-drc_scale:1', [part for command in commands for part in command])
                    self.assertTrue(any('re-encoded to' in line and 'DTS-ES matrix mark' in line for line in lines))
                    if codec != 'aac':
                        self.assertEqual(self.settings(output)['dialnorm'], -27)

    def test_dts_stereo(self):
        source = self.dts_clip('stereo', ('-ac', '2', '-b:a', '768k'))
        output, lines, _ = self.run_remux(source, 'dts-stereo-out.mkv', 'ac3', 192)
        self.assertEqual((self.sound(output)[0]['codec_name'], self.sound(output)[0]['bit_rate']), ('ac3', '192000'),
                         lines)
        self.assertLess(abs(self.onset(output) - self.onset(source)), 100)

    def test_a_delayed_track_stays_delayed(self):
        for extension in ('mkv', 'mp4'):
            source = self.root / f'delayed.{extension}'
            subprocess.run([FFMPEG, '-v', 'error', '-y', *PICTURE, '-itsoffset', '0.5', *TONE, '-map', '0:v', '-map',
                            '1:a', '-c:v', 'mpeg4', '-ac', '2', '-c:a', 'ac3', '-b:a', '640k', str(source)],
                           check=True)
            for codec in ('ac3', 'aac'):
                with self.subTest(extension=extension, codec=codec):
                    output, lines, _ = self.run_remux(source, f'delayed-{codec}-out.{extension}', codec, 192)
                    self.assertEqual(self.sound(output)[0]['codec_name'], codec, lines)
                    self.assertLess(abs(self.onset(output) - self.onset(source)), 100)

    def job(self, source, destination, **changes):
        return dict({'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False,
                     'titles': '', 'package': False, 'overwrite': False, 'audio_changes': True, 'lookup': False,
                     'trickplay': False, 'catalog_artwork': False, 'cea_formats': [], 'hdr_streams': [],
                     'audio_reencode': [{'stream': 1, 'codec': 'ac3', 'bit_rate': 192}]}, **changes)

    def test_the_original_is_never_replaced_or_trashed(self):
        source = self.make('mine.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k'))
        before = source.read_bytes()
        for changes in ({'overwrite': True}, {'trash_source_after_export': True}):
            with self.subTest(changes=changes):
                with mock.patch.object(worker, 'report_failure') as said:
                    try:
                        worker.run_native_job(self.job(source, self.root / 'mine-out.mkv', **changes), batch=True)
                    except (Exception, SystemExit):
                        pass
                self.assertIn('never replaced or moved', str(said.call_args_list))
                self.assertEqual(source.read_bytes(), before)
                self.assertFalse((self.root / 'mine-out.mkv').exists())

    def test_the_app_never_sends_replace_or_trash_with_a_re_encode(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        self.assertGreaterEqual(app.count('reencodesSound(for: info)'), 5)
        self.assertIn('selected.overwrite = false\n                selected.trashSourceAfterExport = false', app)

    def test_a_marker_inside_the_sound_is_not_taken_for_dts_hd(self):
        clip = self.dts_clip('marker', ('-ac', '2', '-b:a', '768k'))
        frame = bytearray(reencode.packets(FFMPEG, FFPROBE, clip, 1, 'dts', count=1)[0])
        frame[200:204] = b'\x64\x58\x20\x25'
        self.assertFalse(reencode.read_frame(bytes(frame), 'dts')['dependent'])
        self.assertTrue(reencode.read_frame(bytes(frame) + b'\x64\x58\x20\x25' + bytes(60), 'dts')['dependent'])

    def test_a_job_time_dts_finding_keeps_the_track(self):
        source = self.dts_clip('late', ('-ac', '2', '-b:a', '768k'))
        real = reencode.packets

        def longer(*args, **named):
            found = real(*args, **named)
            return found if named.get('count') else [*found[:-1], found[-1] + b'\x64\x58\x20\x25' + bytes(8)]

        with mock.patch.object(reencode, 'packets', longer):
            output, lines, _ = self.run_remux(source, 'late-out.mkv', 'ac3', 192)
        self.assertEqual(self.sound(output)[0]['codec_name'], 'dts')
        self.assertTrue(any('kept as it is' in line and 'not plain DTS' in line for line in lines), lines)

    def test_settings_that_change_partway_keep_the_track(self):
        for name, first, second in (('level', ('-dialnorm', '-27'), ('-dialnorm', '-24')),
                                    ('matrix', ('-dsur_mode', '1'), ('-dsur_mode', '2'))):
            with self.subTest(name):
                parts = []
                for number, options in enumerate((first, second)):
                    part = self.root / f'{name}{number}.ac3'
                    subprocess.run([FFMPEG, '-v', 'error', '-y', *TONE, '-ac', '2', '-c:a', 'ac3', '-b:a', '640k',
                                    *options, str(part)], check=True)
                    parts.append(part.read_bytes())
                raw = self.root / f'{name}.ac3'
                raw.write_bytes(b''.join(parts))
                source = self.root / f'{name}.mkv'
                subprocess.run([FFMPEG, '-v', 'error', '-y', *PICTURE, '-i', str(raw), '-map', '0:v', '-map', '1:a',
                                '-c:v', 'mpeg4', '-c:a', 'copy', str(source)], check=True)
                output, lines, commands = self.run_remux(source, f'{name}-out.mkv', 'ac3', 192)
                self.assertEqual(self.sound(output)[0]['bit_rate'], '640000')
                self.assertTrue(any('changes partway through' in line for line in lines), lines)
                self.assertFalse(any('-b:1' in command for command in commands))

    def test_old_statistics_are_not_put_back(self):
        if not worker.matroska_chapter_tools():
            self.skipTest('MKVToolNix is needed')
        made = self.make('plain-stats.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k'))
        source = self.root / 'stats.mkv'
        mkvmerge = worker.mkv_tool_path('mkvmerge')
        subprocess.run([mkvmerge, '-q', '-o', str(source), str(made)], check=True)
        old = self.sound(source)[0].get('tags', {})
        self.assertTrue(any(key.startswith('NUMBER_OF_BYTES') for key in old), old)
        output, lines, _ = self.run_remux(source, 'stats-out.mkv', 'ac3', 192)
        self.assertEqual(self.sound(output)[0]['codec_name'], 'ac3')
        tags = self.sound(output)[0].get('tags', {})
        for key, value in tags.items():
            if key.startswith(('BPS', 'NUMBER_OF_')):
                self.assertNotEqual(value, old.get(key), key)
        # The picture was copied, so its statistics stay.
        self.assertTrue(any(key.startswith('NUMBER_OF_BYTES') for key in worker.probe(output)['streams'][0]['tags']))

    def test_names(self):
        for text, codec, expected in (
                ('Dolby Digital 5.1', 'aac', 'AAC 5.1'), ('English AC3 640 kbps', 'eac3', 'English Dolby Digital Plus'),
                ('DTS 5.1 @ 1509k', 'ac3', 'Dolby Digital 5.1'), ('DD+ 7.1', 'ac3', 'Dolby Digital 7.1'),
                ('Commentary (AC-3)', 'aac', 'Commentary (AAC)'), ('Director\'s added commentary', 'aac', None),
                ('4K Surround 5.1', 'aac', None), ('', 'aac', None), (None, 'aac', None)):
            self.assertEqual(reencode.renamed_title(text, codec), expected or text, text)
        for extension in ('mkv', 'mp4'):
            with self.subTest(extension):
                unnamed = self.make(f'unnamed.{extension}', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k'))
                output, _, _ = self.run_remux(unnamed, f'unnamed-out.{extension}', 'ac3', 192)
                self.assertIsNone(self.sound(output)[0].get('tags', {}).get('title'))
                named = self.make(f'named.{extension}', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k', '-metadata:s:a:0',
                                                         'title=Dolby Digital 2.0 640 kb/s', '-metadata:s:a:0',
                                                         'handler_name=Dolby Digital 2.0 640 kb/s'))
                output, _, _ = self.run_remux(named, f'named-out.{extension}', 'aac', 192)
                tags = self.sound(output)[0].get('tags', {})
                self.assertNotIn('Dolby Digital', str(tags))
                self.assertNotIn('640', str(tags))

    def test_a_fault_while_listing_does_not_break_inspection(self):
        source = self.make('broken.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k'))
        with mock.patch.object(worker, 'reencode_formats', side_effect=KeyError('boom')):
            self.assertEqual(worker.reencode_inspection(worker.probe(source), source), [])

    def test_a_failed_check_keeps_the_source_track(self):
        source = self.make('keep.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k'))
        with mock.patch.object(reencode, 'check', return_value=(['made to fail'], 0)):
            output, lines, _ = self.run_remux(source, 'keep-out.mkv', 'ac3', 192)
        self.assertEqual(self.sound(output)[0]['bit_rate'], '640000')
        self.assertTrue(any('was not re-encoded' in line and 'made to fail' in line for line in lines), lines)

    def test_remux_refuses_what_the_options_would_not_offer(self):
        source = self.make('low.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '192k'))
        with self.assertRaisesRegex(ValueError, 'choose again'):
            self.run_remux(source, 'low-out.mkv', 'ac3', 192)
        self.assertFalse((self.root / 'low-out.mkv').exists())

    def test_inspection_lists_only_eligible_tracks(self):
        source = self.make('list.mkv', ('-ac', '2', '-c:a', 'ac3', '-b:a', '640k', '-metadata:s:a:0', 'language=eng'))
        found = worker.reencode_inspection(worker.probe(source), source)
        self.assertEqual([(t['stream'], t['oversized']) for t in found], [(1, True)])
        self.assertIn('Dolby Digital 2.0, 640 kb/s', found[0]['label'])
        self.assertEqual([f['codec'] for f in found[0]['formats']][:2], ['ac3', 'eac3'])
        lossless = self.make('flac.mkv', ('-ac', '2', '-c:a', 'flac'))
        self.assertEqual(worker.reencode_inspection(worker.probe(lossless), lossless), [])


if __name__ == '__main__':
    unittest.main()
