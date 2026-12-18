# Picture-shape flags (AFD) for H.264 and HEVC: rules, the SEI writer, whole jobs on generated clips (#618 stage 8, D-467).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`afd` on made-up numbers (always run), and whole remux jobs on clips made at test time with FFmpeg (x264, x265, and the Dolby Vision
clip of the stage 7 fixtures). Skipped when a tool is missing. Generated files only: no real film, no television and no player was used."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import afd
import display_section as ds
import display_signals as dsig
import hdr_metadata as hdr
import make_display_fixtures as fixtures
import remux_helper as worker

FFMPEG, FFPROBE = shutil.which('ffmpeg'), shutil.which('ffprobe')
TOOLS = {'ffmpeg': FFMPEG, 'ffprobe': FFPROBE}
NS = 1_000_000_000
BOX = {'left': 0, 'top': 40, 'right': 0, 'bottom': 40}
STORED = (640, 360)
NEED = unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg and FFprobe are needed')


# One confirmed run from `start` to `end` nanoseconds.
def run(start, end, confirmed=True, source='detected', crop=None):
    """A section run."""
    return {'start': start, 'end': end, 'crop': dict(crop or BOX), 'source': source, 'confirmed': confirmed, 'confidence': 100}


# The units of a sample, as lists of bytes.
def units(sample, size=4):
    return hdr.split_nals(sample, size)


class Writer(unittest.TestCase):
    # Scenario: the SEI bytes are exactly the known-good ones of the research tool, for both codecs.
    def test_sei_bytes(self):
        self.assertEqual(afd.sei_nal('h264', 4), bytes.fromhex('0604' + '09' + 'b50031' + '44544731' + '41f4' + '80'))
        self.assertEqual(afd.sei_nal('hevc', 10), bytes.fromhex('4e01' + '04' + '09' + 'b50031' + '44544731' + '41fa' + '80'))
        for codec in ('h264', 'hevc'):
            reference = fixtures.afd_sei(codec, 9)[4:]
            self.assertEqual(afd.sei_nal(codec, 9), reference)

    # Scenario: a payload that would make 00 00 0x gets emulation-prevention bytes, and removing them gives the payload back.
    def test_emulation_prevention(self):
        unit = afd.sei_wrap('h264', 5, b'\x00\x00\x01\x00\x00\x00\x02')
        self.assertIn(b'\x00\x00\x03\x01', unit)
        self.assertNotIn(b'\x00\x00\x01', unit)
        self.assertEqual(dsig._unescape(unit[1:]), bytes([5, 7]) + b'\x00\x00\x01\x00\x00\x00\x02' + b'\x80')
        for bad in (-1, 16, True, 'x'):
            with self.assertRaises(afd.Refused):
                afd.afd_payload(bad)

    # Scenario: the unit goes just before the first slice: after the delimiter, parameter sets and existing SEI (a buffering-period
    # message stays first), and a second AFD is refused.
    def test_placement(self):
        aud, sps, pps, buffering, timing, slice_ = b'\x09\xf0', b'\x67\x42', b'\x68\xce', b'\x06\x00\x01\x80', b'\x06\x01\x01\x80', b'\x65\x88\x80'
        sample = hdr.join_nals([aud, sps, pps, buffering, timing, slice_], 4)
        new = afd.insert(sample, 4, 'h264', 10)
        got = units(new)
        self.assertEqual(got[:5], [aud, sps, pps, buffering, timing])
        self.assertEqual(got[5], afd.sei_nal('h264', 10))
        self.assertEqual(got[6], slice_)
        afd.verify_sample(sample, new, 4, 'h264', 10)
        with self.assertRaises(afd.Refused):
            afd.insert(new, 4, 'h264', 10)
        with self.assertRaises(afd.Refused):
            afd.insert(hdr.join_nals([aud, sps], 4), 4, 'h264', 10)
        # A wrong code, a moved unit and an extra unit are caught.
        with self.assertRaises(RuntimeError):
            afd.verify_sample(sample, new, 4, 'h264', 9)
        with self.assertRaises(RuntimeError):
            afd.verify_sample(sample, hdr.join_nals([aud, sps, pps, afd.sei_nal('h264', 10), buffering, timing, slice_], 4), 4, 'h264', 10)
        # HEVC: the unit takes the picture's temporal number and sits before the slice, and the RPU after it is untouched.
        vps, sps2, slice2, rpu = b'\x40\x01', b'\x42\x01', b'\x26\x03\xaf', b'\x7c\x01\xff'
        hevc = hdr.join_nals([b'\x46\x01\x50', vps, sps2, slice2, rpu], 4)
        made = units(afd.insert(hevc, 4, 'hevc', 4))
        self.assertEqual(made[3], afd.sei_nal('hevc', 4, 3))
        self.assertEqual(made[4:], [slice2, rpu])
        afd.verify_sample(hevc, afd.insert(hevc, 4, 'hevc', 4), 4, 'hevc', 4)

    # Scenario: the code for a shape; off-centre and window-box shapes have none.
    def test_code_mapping(self):
        crop = lambda l, t, r, b: {'left': l, 'top': t, 'right': r, 'bottom': b}
        self.assertEqual(afd.code_for_run(crop(0, 138, 0, 138), (1920, 1080), None), 4)
        self.assertEqual(afd.code_for_run(crop(240, 0, 240, 0), (1920, 1080), None), 9)
        self.assertEqual(afd.code_for_run(crop(0, 72, 0, 72), (768, 576), None), 10)
        self.assertEqual(afd.code_for_run(crop(0, 36, 0, 36), (768, 576), None), 11)
        # 720x576 with 16:11 pixels: a centred 4:3 picture.
        self.assertEqual(afd.code_for_run(crop(96, 0, 96, 0), (720, 576), Fraction(16, 11)), 9)
        # Off-centre, window-box, a shape without a name, nothing left.
        self.assertIsNone(afd.code_for_run(crop(0, 0, 0, 276), (1920, 1080), None))
        self.assertIsNone(afd.code_for_run(crop(240, 138, 240, 138), (1920, 1080), None))
        self.assertIsNone(afd.code_for_run(crop(0, 10, 0, 10), (1920, 1080), None))
        self.assertIsNone(afd.code_for_run(crop(0, 30, 0, 30), (768, 576), None))
        self.assertIsNone(afd.code_for_run(crop(0, 540, 0, 540), (1920, 1080), None))

    # Scenario: every picture gets a code: the stretch's inside it, 8 elsewhere; B-frame (stored) order is by the picture's own time.
    def test_codes_per_picture(self):
        stored = [0, 120_000_000, 40_000_000, 80_000_000, 200_000_000, 160_000_000]
        codes, skipped = afd.codes_per_picture(stored, [run(0, 100_000_000)], STORED, None)
        self.assertEqual(codes, [4, 8, 4, 4, 8, 8])
        self.assertEqual(skipped, [])
        with self.assertRaises(afd.Refused) as caught:
            afd.codes_per_picture(stored, [run(0, 100_000_000, crop={'left': 0, 'top': 0, 'right': 0, 'bottom': 100})], STORED, None)
        self.assertEqual(str(caught.exception), afd.REASON_NO_SHAPE)
        with self.assertRaises(afd.Refused):
            afd.codes_per_picture(stored, [run(NS, 2 * NS)], STORED, None)

    # Scenario: each rule gives its plain reason before the job runs.
    def test_reason_for_source(self):
        def movie(codec='h264'):
            return {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': codec, 'width': 640, 'height': 360}], 'format': {}}
        good = ds.make(1, STORED, [run(0, NS)])
        self.assertIsNone(afd.reason_for_source(movie(), good))
        self.assertIsNone(afd.reason_for_source(movie('hevc'), good))
        self.assertEqual(afd.reason_for_source(movie('vp9'), good), afd.REASON_CODEC)
        self.assertEqual(afd.reason_for_source(movie('mpeg2video'), good), afd.REASON_MPEG2)
        self.assertEqual(afd.reason_for_source(movie(), None), afd.REASON_NONE)
        self.assertEqual(afd.reason_for_source(movie(), ds.make(1, STORED, [run(0, NS, confirmed=False)])), afd.REASON_NONE)
        own = ds.make(1, STORED, [run(0, NS), run(0, NS, False, 'afd', None) | {'code': 10}])
        self.assertEqual(afd.reason_for_source(movie(), own), afd.REASON_HAS_AFD)
        odd = ds.make(1, STORED, [run(0, NS, crop={'left': 0, 'top': 10, 'right': 0, 'bottom': 40})])
        self.assertEqual(afd.reason_for_source(movie(), odd), afd.REASON_NO_SHAPE)
        self.assertEqual(afd.reason_for_source(movie(), ds.make(1, STORED, [run(0, NS), run(NS // 2, 2 * NS, source='person')])), afd.REASON_OVERLAP)

    # Scenario: off unless the environment says "1"; the job is wired, gated, and the build copies the module.
    def test_switch_and_wiring(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertFalse(afd.enabled())
        with mock.patch.dict('os.environ', {afd.ENVIRONMENT_KEY: '0'}):
            self.assertFalse(afd.enabled())
        with mock.patch.dict('os.environ', {afd.ENVIRONMENT_KEY: '1'}):
            self.assertTrue(afd.enabled())
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('afd_wanted=afd.enabled() and not overwrite', source)
        self.assertIn('if afd.enabled() and not overwrite else None', source)
        self.assertIn("'afd': afd_inspection(path, movie)", source)
        self.assertIn('afd.check_output(partial', source)
        self.assertIn('afd.py', (ROOT / 'BuildApp.command').read_text(encoding='utf-8'))


# Video packets (pts, dts, flags) of a file, in stored order, as ffprobe lists them.
def packets(path):
    done = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts,dts,flags', '-of', 'json', str(path)],
                          capture_output=True, text=True, check=True)
    return [(p.get('pts'), p.get('dts'), p.get('flags')) for p in json.loads(done.stdout)['packets']]


# The size of a file's video as ffmpeg can decode: the number of pictures decoded with no error.
def decodes(path):
    done = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:v:0', '-f', 'null', '-'], capture_output=True, text=True)
    return done.returncode == 0 and not done.stderr.strip()


class Jobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)

    # A clip of the codec; skipped when the encoder is missing.
    def clip(self, codec, suffix='.mp4'):
        base = fixtures.base_clip(self.scratch, 'libx264' if codec == 'h264' else 'libx265')
        if base is None:
            self.skipTest(f'no {codec} encoder')
        if suffix == '.mp4':
            return base
        out = self.scratch / f'{codec}{suffix}'
        if not out.exists():
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(base), '-c', 'copy', str(out)], check=True)
        return out

    # The section for a clip: one confirmed stretch of 0 to 1.88 s.
    def section(self, path, end=1_880_000_000):
        ds.save(path, [run(0, end)], {'detected'}, TOOLS)
        import meedyameta_sidecar
        return ds.existing_record(path, meedyameta_sidecar.identity_of(path, ds._probe(path, TOOLS)))

    # One job with the Setting on or off.
    def job(self, source, suffix, name, section, on=True):
        out = self.scratch / f'{name}{suffix}'
        out.unlink(missing_ok=True)
        lines = []
        with mock.patch.dict('os.environ', {afd.ENVIRONMENT_KEY: '1' if on else '0'}):
            worker.remux(source, out, lines.append, afd_wanted=afd.enabled(), afd_record=section if afd.enabled() else None)
        return out, lines

    # The codes read back from a file.
    def codes(self, path):
        movie = ds._probe(path, TOOLS)
        stream = [s for s in movie['streams'] if s['codec_type'] == 'video'][0]
        return dsig.afd_scan(path, stream, TOOLS)

    # Scenario: for each codec and output container, the Setting off writes nothing, and on gives the code 4 on exactly the pictures shown
    # before 1.88 s and 8 on the rest; picture count and every packet time and flag equal the same job without the Setting; the source is
    # byte-identical.
    @NEED
    def test_whole_jobs(self):
        for codec in ('h264', 'hevc'):
            source = self.clip(codec)
            section = self.section(source)
            held = hashlib.sha256(source.read_bytes()).hexdigest()
            for suffix in ('.mkv', '.mp4'):
                with self.subTest(codec=codec, suffix=suffix):
                    plain, _ = self.job(source, suffix, f'plain-{codec}', section, on=False)
                    self.assertEqual(self.codes(plain)[0], [])
                    out, lines = self.job(source, suffix, f'afd-{codec}', section)
                    entries, pictures, skipped = self.codes(out)
                    times = dsig.picture_times(out, [s for s in ds._probe(out, TOOLS)['streams'] if s['codec_type'] == 'video'][0], TOOLS)
                    want = [4 if t < 1_880_000_000 else 8 for t in times]
                    self.assertEqual((pictures, skipped), (len(want), 0))
                    self.assertEqual(entries, list(enumerate(want)))
                    self.assertIn(4, want)
                    self.assertEqual(packets(out), packets(plain))
                    if suffix == '.mp4':
                        self.assertEqual(packets(out), packets(source))
                    self.assertTrue(decodes(out))
                    self.assertTrue(any('read back' in line for line in lines), lines)
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), held)

    # Scenario: a video with access-unit delimiters of its own (made from a transport stream) is either flagged correctly or left alone
    # with a plain line; it is never half done.
    @NEED
    def test_stream_with_delimiters(self):
        source = self.clip('h264')
        ts = self.scratch / 'with-aud.ts'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(source), '-c', 'copy', '-bsf:v', 'h264_mp4toannexb,h264_metadata=aud=insert', str(ts)], check=True)
        made = self.scratch / 'from-ts.mp4'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(ts), '-c', 'copy', str(made)], check=True)
        section = self.section(made)
        out, lines = self.job(made, '.mp4', 'from-ts-out', section)
        entries, pictures, _ = self.codes(out)
        if entries:
            self.assertEqual(entries[0][1], 4)
            self.assertEqual(len(entries), pictures)
        else:
            self.assertTrue(any('were not added' in line for line in lines), lines)
        self.assertTrue(decodes(out))

    # Scenario: a video that already carries AFD is kept: no flag is added and the reason is in the Run Log.
    @NEED
    def test_existing_afd_is_kept(self):
        source = fixtures.clip_with_afd(self.scratch, 'h264', {3: fixtures.afd_sei('h264', 10)})
        if source is None:
            self.skipTest('no h264 encoder')
        section = self.section(source)
        before = self.codes(source)[0]
        out, lines = self.job(source, '.mp4', 'kept', section)
        self.assertEqual(self.codes(out)[0], before)
        self.assertTrue(any(afd.REASON_HAS_AFD in line for line in lines), lines)

    # Scenario (#620): HDR10 details that sit only inside the video are still written as the file's own when the video is staged just for AFD.
    @NEED
    def test_hdr10_inside_the_video_still_reaches_the_container(self):
        source = self.scratch / 'hdr10-inside.mp4'
        done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=25:duration=3', '-c:v', 'libx265',
                               '-pix_fmt', 'yuv420p10le', '-x265-params',
                               'log-level=error:hdr10=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:'
                               'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1):max-cll=1000,400:'
                               'open-gop=0:keyint=25', '-tag:v', 'hvc1', str(source)], capture_output=True)
        if done.returncode:
            self.skipTest('no x265 encoder')
        section = self.section(source)

        def kinds(path):
            out = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream_side_data', '-of', 'json', str(path)],
                                 capture_output=True, text=True, check=True).stdout
            return sorted(item.get('side_data_type') for item in json.loads(out)['streams'][0].get('side_data_list', []))
        plain, _ = self.job(source, '.mkv', 'hdr-plain', section, on=False)
        flagged, lines = self.job(source, '.mkv', 'hdr-afd', section)
        self.assertTrue(any('Picture-shape flags (AFD) added' in line for line in lines), lines)
        self.assertEqual(kinds(flagged), kinds(plain))

    # Scenario: a read-back that differs saves nothing; the job stops with "Nothing was saved." and no file is left.
    @NEED
    def test_wrong_read_back_saves_nothing(self):
        source = self.clip('h264')
        section = self.section(source)
        out = self.scratch / 'wrong.mp4'
        real = dsig.afd_scan

        def lying(*args, **named):
            entries, pictures, skipped = real(*args, **named)
            return entries[:-1], pictures, skipped
        with mock.patch.dict('os.environ', {afd.ENVIRONMENT_KEY: '1'}), mock.patch.object(dsig, 'afd_scan', side_effect=lying):
            with self.assertRaises(RuntimeError) as caught:
                worker.remux(source, out, lambda line: None, afd_wanted=True, afd_record=section)
        self.assertTrue(str(caught.exception).endswith('Nothing was saved.'), str(caught.exception))
        self.assertFalse(out.exists())

    # Scenario: with no confirmed stretch the job goes on without flags and says why.
    @NEED
    def test_no_confirmed_stretch(self):
        source = self.clip('h264')
        out, lines = self.job(source, '.mp4', 'none', None)
        self.assertEqual(self.codes(out)[0], [])
        self.assertTrue(any(afd.REASON_NONE in line for line in lines), lines)

    # Scenario: an HEVC video that also has Dolby Vision keeps every RPU unit and every other unit; only one SEI unit is added per picture.
    @NEED
    def test_dolby_vision_is_not_disturbed(self):
        clip = fixtures.dolby_vision_clip(self.scratch, 0, 0, None, suffix='.mp4')
        if clip is None:
            self.skipTest('no Dolby Vision clip tools')
        stated = self.scratch / 'afd-dv.mp4'
        if not stated.exists():
            hdr.rewrite_mp4_samples(clip, stated, lambda k, sample: sample, hdr.dovi_record(8, 5, 1, rpu=True, el=False, bl=True))
        section = self.section(stated)
        out, lines = self.job(stated, '.mp4', 'dv-out', section)
        self.assertTrue(any('read back' in line for line in lines), lines)
        before_layout, after_layout = hdr.read_video_track(stated), hdr.read_video_track(out)
        for old, new in zip(hdr.iter_samples(stated, before_layout), hdr.iter_samples(out, after_layout)):
            old_units, new_units = hdr.split_nals(old, before_layout['length_size']), hdr.split_nals(new, after_layout['length_size'])
            self.assertEqual([u for u in new_units if hdr.nal_type(u) == hdr.RPU_NAL], [u for u in old_units if hdr.nal_type(u) == hdr.RPU_NAL])
            self.assertEqual(len(new_units), len(old_units) + 1)
            self.assertEqual([u for u in new_units if not afd.has_afd('hevc', [u])], old_units)
        self.assertEqual(packets(out), packets(stated))

    # Scenario: MP4 and MOV outputs decode every picture in Apple's own decoder, and the picture count equals the source's (an H.264 and
    # an HEVC clip; skipped without swiftc).
    @NEED
    def test_apple_decodes_every_picture(self):
        import apple_check
        if not apple_check.SWIFTC:
            self.skipTest('swiftc is missing')
        for codec in ('h264', 'hevc'):
            source = self.clip(codec)
            section = self.section(source)
            for suffix in ('.mp4', '.mov'):
                with self.subTest(codec=codec, suffix=suffix):
                    out, _ = self.job(source, suffix, f'apple-{codec}', section)
                    self.assertEqual(self.codes(out)[1], 100)
                    got = apple_check.decode(out)[0]
                    self.assertEqual(len(got), len(apple_check.decode(source)[0]))

    # Scenario: with a Dolby Vision change in the same job (Level 5), both are in the file: the planned codes on every picture and the
    # Level 5 areas (read back by the job itself), for MP4 and MKV.
    @NEED
    def test_with_a_dolby_vision_change(self):
        import test_dv_level5 as dv_test
        clip = dv_test.clip_with_record(self.scratch, suffix='.mp4')
        if clip is None:
            self.skipTest('no Dolby Vision clip tools')
        section = self.section(clip)
        ops = {'generate': None, 'strip_dolby_vision': False, 'strip_hdr10plus': False, 'to81': False, 'accept_fel': False,
               'level5': [dv_test.run(0, 1_880_000_000)], 'level5_video': 1}
        for suffix in ('.mp4', '.mkv'):
            with self.subTest(suffix=suffix):
                out = self.scratch / f'both{suffix}'
                out.unlink(missing_ok=True)
                lines = []
                with mock.patch.dict('os.environ', {afd.ENVIRONMENT_KEY: '1'}):
                    worker.remux(clip, out, lines.append, hdr_conversions={0: ops}, afd_wanted=True, afd_record=section)
                entries, pictures, _ = self.codes(out)
                self.assertEqual(pictures, 100)
                self.assertEqual(sum(1 for _, code in entries if code == 4), 47)
                self.assertTrue(any('Level 5) added and read back' in line for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
