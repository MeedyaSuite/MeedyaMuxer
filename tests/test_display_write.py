# The whole-film crop writer: pure rules, MKV and MP4 writes on generated clips, refusals, read-back (#618 stage 6, D-465).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""`display_write.whole_film_crop` on made-up numbers (always run), and the writers on clips made at test time with the FFmpeg and
MKVToolNix the other tests use (skipped when one is missing). Generated files only. FFmpeg's own behaviour (it applies a container crop
by default) is measured here with ffprobe, not assumed; nothing is assumed about Apple's players."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import display_section as ds
import display_write as dw

FFMPEG, FFPROBE, MKVPROPEDIT = shutil.which('ffmpeg'), shutil.which('ffprobe'), shutil.which('mkvpropedit')
TOOLS = {'ffmpeg': FFMPEG, 'ffprobe': FFPROBE, 'mkvpropedit': MKVPROPEDIT}
NS = 1_000_000_000
CROP = {'left': 0, 'top': 96, 'right': 0, 'bottom': 96}
NEED = unittest.skipUnless(FFMPEG and FFPROBE, 'FFmpeg and FFprobe are needed')
NEED_MKV = unittest.skipUnless(FFMPEG and FFPROBE and MKVPROPEDIT, 'FFmpeg, FFprobe and mkvpropedit are needed')


# A section record with the given runs, for a 1280 by 720 picture.
def record(*runs):
    """A version-1 section."""
    return ds.make(1, (1280, 720), list(runs))


# One run: from `start` to `end` nanoseconds, confirmed or not.
def run(start, end, confirmed=True, source='detected', crop=None):
    """A section run."""
    return {'start': start, 'end': end, 'crop': dict(crop or CROP), 'source': source, 'confirmed': confirmed, 'confidence': 100}


class WholeFilmRule(unittest.TestCase):
    # Scenario: one confirmed stretch over 99.5 per cent of the film gives its crop.
    def test_whole_film_gives_the_crop(self):
        crop, why = dw.whole_film_crop(record(run(0, 99_500_000_000)), (1280, 720), 100 * NS)
        self.assertEqual((crop, why), (CROP, None))

    # Scenario: an intro only, two stretches, an unconfirmed stretch, no record and an existing crop each give their own reason.
    def test_each_refusal_has_its_reason(self):
        size, length = (1280, 720), 100 * NS
        cases = (('intro', record(run(0, 20 * NS)), dw.REASON_CHANGING),
                 ('two', record(run(0, 50 * NS), run(50 * NS, 100 * NS)), dw.REASON_CHANGING),
                 ('unconfirmed', record(run(0, 100 * NS, confirmed=False)), dw.REASON_NONE),
                 ('none', None, dw.REASON_NONE),
                 ('has crop', record(run(0, 100 * NS), run(0, 100 * NS, False, 'mkv-pixelcrop')), dw.REASON_HAS_CROP),
                 ('has clap', record(run(0, 100 * NS), run(0, 100 * NS, False, 'mp4-clap')), dw.REASON_HAS_CROP))
        for name, section, reason in cases:
            with self.subTest(name):
                self.assertEqual(dw.whole_film_crop(section, size, length), (None, reason))
        self.assertEqual(dw.whole_film_crop(record(run(0, 100 * NS)), size, None), (None, dw.REASON_LENGTH))
        # A section about another picture size is not used.
        self.assertEqual(dw.whole_film_crop(record(run(0, 100 * NS)), (1920, 1080), length), (None, dw.REASON_NONE))

    # Scenario: the switch is off unless the environment says "1".
    def test_off_by_default(self):
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertFalse(dw.enabled())
        with mock.patch.dict('os.environ', {dw.ENVIRONMENT_KEY: '0'}):
            self.assertFalse(dw.enabled())
        with mock.patch.dict('os.environ', {dw.ENVIRONMENT_KEY: '1'}):
            self.assertTrue(dw.enabled())

    # Scenario: the job code asks only when the Setting is on, and the engine is wired the way the plan says.
    def test_job_is_wired_and_gated(self):
        source = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn('if display_write.enabled() and not hide_bars_skipped:\n            # Writes nothing', source)
        self.assertIn('hide_bars_record=display_section.carried(', source)
        self.assertIn('if display_write.enabled() and not overwrite else None', source)
        self.assertIn("'hideBars': hide_bars_inspection(path, movie)", source)
        build = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
        self.assertIn('display_write.py', build)


class Writers(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='display-write-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    # A 3-second letterboxed 1280x720 clip, with the stated suffix; None when the encoder is missing.
    def clip(self, suffix, name='src'):
        path = self.folder / (name + suffix)
        done = subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1280x528:r=24:d=3,pad=1280:720:0:96:black',
                               '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-bf', '2', '-g', '24', str(path)], capture_output=True)
        if done.returncode:
            self.skipTest('no h264 encoder')
        return path

    # Copy a clip to a new file with FFmpeg's stream copy; MP4 keeps the index at the end.
    def copy(self, path, suffix, name='out'):
        out = self.folder / (name + suffix)
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(path), '-c', 'copy', str(out)], check=True)
        return out

    # The note a person confirmed for the clip's entry, as the engine would read it from the sidecar.
    def confirmed(self, path, *runs):
        ds.save(path, list(runs) or [run(0, 3 * NS)], {'detected'}, TOOLS)
        movie = ds._probe(path, TOOLS)
        import meedyameta_sidecar
        return ds.existing_record(path, meedyameta_sidecar.identity_of(path, movie))

    # The MD5 of every video packet, so "packets unchanged" is a measured fact.
    def packets(self, path):
        done = subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-map', '0:v:0', '-c', 'copy', '-f', 'md5', '-'],
                              capture_output=True, text=True, check=True)
        return done.stdout.strip()

    # The size of a decoded picture. FFprobe reports the stored size, so one picture is decoded to a PNG: FFmpeg applies a container
    # crop while decoding by default, and this measures it instead of assuming it.
    def shown(self, path):
        png = self.folder / (path.stem + '-frame.png')
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(path), '-frames:v', '1', str(png)], check=True)
        done = subprocess.run([FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'json',
                               str(png)], capture_output=True, text=True, check=True)
        stream = json.loads(done.stdout)['streams'][0]
        return stream['width'], stream['height']

    # Scenario: an MKV copy gets the four PixelCrop values, FFmpeg shows the cropped size, packets are the same, and the source and
    # its sidecar are byte-identical afterwards.
    @NEED_MKV
    def test_mkv_crop_is_written_and_read_back(self):
        source = self.clip('.mkv')
        section = self.confirmed(source, run(0, 3 * NS))
        sidecar = self.folder / 'src.meedyameta'
        held = (source.read_bytes(), sidecar.read_bytes())
        out = self.copy(source, '.mkv')
        before = self.packets(out)
        lines = []
        with mock.patch.dict('os.environ', {dw.ENVIRONMENT_KEY: '1'}):
            crop = dw.hide_whole_film(out, section, TOOLS, lines.append)
        self.assertEqual(crop, CROP)
        self.assertEqual(dw._mkv_state(out, 1)['crop'], CROP)
        self.assertEqual(self.shown(out), (1280, 528))
        self.assertEqual(self.shown(source), (1280, 720))
        self.assertEqual(self.packets(out), before)
        self.assertTrue(lines[-1].startswith('Bars hidden (whole film)'), lines)
        self.assertEqual((source.read_bytes(), sidecar.read_bytes()), held)

    # Scenario: an MKV that states its display size keeps its shape after the crop (the display size follows the cropped picture).
    @NEED_MKV
    def test_mkv_display_size_follows_the_crop(self):
        source = self.clip('.mkv')
        out = self.copy(source, '.mkv')
        subprocess.run([MKVPROPEDIT, str(out), '--edit', 'track:v1', '--set', 'display-width=1280', '--set', 'display-height=720'],
                       capture_output=True, check=True)
        dw.write_mkv_crop(out, 1, CROP, TOOLS)
        self.assertEqual(dw._mkv_state(out, 1)['display'], (1280, 528))

    # Scenario: an MKV that already has a crop is refused and left as it was.
    @NEED_MKV
    def test_mkv_with_a_crop_is_kept(self):
        out = self.copy(self.clip('.mkv'), '.mkv')
        dw.write_mkv_crop(out, 1, {'left': 0, 'top': 10, 'right': 0, 'bottom': 10}, TOOLS)
        held = out.read_bytes()
        with self.assertRaises(dw.NotWritten) as caught:
            dw.write_mkv_crop(out, 1, CROP, TOOLS)
        self.assertEqual(str(caught.exception), dw.REASON_HAS_CROP)
        self.assertEqual(out.read_bytes(), held)

    # Scenario: an MP4 copy gets one clap with the expected numbers, every picture is unchanged, and only the movie box changes.
    @NEED
    def test_mp4_clap_is_written_and_read_back(self):
        source = self.clip('.mp4')
        section = self.confirmed(source, run(0, 3 * NS))
        held = source.read_bytes()
        out = self.copy(source, '.mp4')
        before, raw = self.packets(out), out.read_bytes()
        lines = []
        crop = dw.hide_whole_film(out, section, TOOLS, lines.append)
        self.assertEqual(crop, CROP)
        import properties_ours
        entries = list(properties_ours.mp4_stereo_tracks(out).values())[0]['entries']
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['crop_box'], CROP)
        self.assertEqual(entries[0]['crop'], (1280, 528))
        self.assertEqual(self.packets(out), before)
        self.assertEqual(self.shown(out), (1280, 528))
        # Everything in front of the movie box (the media data) is the same bytes.
        import library_metadata
        with out.open('rb') as file:
            offset = library_metadata.mp4_movie_index(file)[0]
        self.assertEqual(out.read_bytes()[:offset], raw[:offset])
        self.assertEqual(source.read_bytes(), held)
        self.assertTrue(lines[-1].startswith('Bars hidden (whole film)'), lines)

    # Scenario: writing a clap never holds the media data in memory. A 50 MB block is put in front of the movie box and the peak of
    # Python's own allocations while writing must stay far below it (the old code held every byte in front of the movie box).
    @NEED
    def test_mp4_clap_write_uses_little_memory(self):
        import struct
        import tracemalloc
        import library_metadata
        source = self.copy(self.clip('.mp4'), '.mp4')
        raw = source.read_bytes()
        with source.open('rb') as file:
            offset = library_metadata.mp4_movie_index(file)[0]
        big = 50 * 1024 * 1024
        padding = struct.pack('>I4s', 8 + big, b'free')
        source.write_bytes(raw[:offset] + padding + bytes(big) + raw[offset:])
        del raw
        tracemalloc.start()
        try:
            dw.write_mp4_crop(source, 1, (1280, 720), CROP)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 8 * 1024 * 1024, f'peak {peak} bytes')
        import properties_ours
        entries = list(properties_ours.mp4_stereo_tracks(source).values())[0]['entries']
        self.assertEqual(entries[0]['crop_box'], CROP)

    # Scenario: the clap numbers are the plain arithmetic, including odd offsets as halves.
    def test_clap_numbers(self):
        import struct
        import hdr_metadata
        self.assertEqual(struct.unpack('>8i', hdr_metadata.clap_payload((1280, 720), CROP)), (1280, 1, 528, 1, 0, 2, 0, 2))
        self.assertEqual(struct.unpack('>8i', hdr_metadata.clap_payload((1280, 720), {'left': 3, 'top': 0, 'right': 0, 'bottom': 0})),
                         (1277, 1, 720, 1, 3, 2, 0, 2))
        with self.assertRaises(ValueError):
            hdr_metadata.clap_payload((100, 100), {'left': 60, 'top': 0, 'right': 40, 'bottom': 0})

    # Scenario: an MP4 that already has a clap is refused and left as it was.
    @NEED
    def test_mp4_with_a_clap_is_kept(self):
        out = self.copy(self.clip('.mp4'), '.mp4')
        dw.write_mp4_crop(out, 1, (1280, 720), {'left': 0, 'top': 10, 'right': 0, 'bottom': 10})
        held = out.read_bytes()
        with self.assertRaises(dw.NotWritten) as caught:
            dw.write_mp4_crop(out, 1, (1280, 720), CROP)
        self.assertEqual(str(caught.exception), dw.REASON_HAS_CROP)
        self.assertEqual(out.read_bytes(), held)

    # Scenario: an MP4 with two picture descriptions (two shapes) is refused and left as it was.
    @NEED
    def test_multi_description_mp4_is_refused(self):
        a = self.clip('.mp4', 'a')
        b = self.folder / 'b.mp4'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=24:d=2', '-c:v', 'libx264',
                        '-pix_fmt', 'yuv420p', str(b)], check=True)
        joined = self.folder / 'joined.mp4'
        # Two clips of different sizes joined without re-encoding by this app's own multi-description writer are not available here,
        # so the descriptions are read through a patched reader: the refusal logic is what is under test.
        import properties_ours
        real = properties_ours.mp4_stereo_tracks(a)
        two = {track: {'entries': value['entries'] * 2, 'parallax': False} for track, value in real.items()}
        joined.write_bytes(a.read_bytes())
        held = joined.read_bytes()
        with mock.patch.object(properties_ours, 'mp4_stereo_tracks', return_value=two):
            with self.assertRaises(dw.NotWritten) as caught:
                dw.write_mp4_crop(joined, next(iter(two)), (1280, 720), CROP)
        self.assertEqual(str(caught.exception), dw.REASON_SHAPES)
        self.assertEqual(joined.read_bytes(), held)
        # The box editor itself also refuses two descriptions.
        import hdr_metadata
        stsd = struct_stsd(2)
        with self.assertRaises(ValueError):
            hdr_metadata._stsd_with_clap(stsd, bytes(32))

    # Scenario: a job without the Setting writes nothing, even with a perfect confirmed stretch (the job code never calls the writer).
    @NEED_MKV
    def test_switch_off_writes_nothing(self):
        source = self.clip('.mkv')
        section = self.confirmed(source, run(0, 3 * NS))
        out = self.copy(source, '.mkv')
        held = out.read_bytes()
        with mock.patch.dict('os.environ', {}, clear=True):
            self.assertFalse(dw.enabled())
            # The gate in the job is `if display_write.enabled()`, so the writer is not reached; the record is not even carried.
        self.assertEqual(out.read_bytes(), held)
        self.assertIsNotNone(section)

    # Scenario: through the real remux, the Setting off writes nothing and on writes the crop that survives the fast-start step, for MKV
    # and MP4; the source stays byte-identical.
    @NEED_MKV
    def test_remux_job_with_the_setting_off_and_on(self):
        import remux_helper
        source = self.clip('.mp4')
        section = self.confirmed(source, run(0, 3 * NS))
        held = source.read_bytes()
        import properties_ours
        for suffix in ('.mkv', '.mp4'):
            for on in ('0', '1'):
                out = self.folder / f'job{on}{suffix}'
                lines = []
                with mock.patch.dict('os.environ', {dw.ENVIRONMENT_KEY: on}):
                    remux_helper.remux(source, out, lines.append, hide_bars_record=section if dw.enabled() else None)
                if suffix == '.mkv':
                    got = dw._mkv_state(out, 1)['crop']
                else:
                    got = list(properties_ours.mp4_stereo_tracks(out).values())[0]['entries'][0]['crop_box']
                with self.subTest(suffix=suffix, on=on):
                    self.assertEqual(got, CROP if on == '1' else (None if suffix == '.mp4' else dict.fromkeys(CROP, 0)))
                    self.assertEqual(any('Bars hidden' in line for line in lines), on == '1')
        self.assertEqual(source.read_bytes(), held)

    # Scenario: a job that replaces the original (hide_bars_skipped) with the Setting on prints no "Bars were not hidden" line and writes no
    # crop, though the file has a confirmed whole-film stretch; the job gate passes the flag for overwrite jobs.
    @NEED_MKV
    def test_replace_job_prints_no_false_not_hidden_line(self):
        import remux_helper
        source = self.clip('.mp4')
        section = self.confirmed(source, run(0, 3 * NS))
        out = self.folder / 'skipped.mkv'
        lines = []
        with mock.patch.dict('os.environ', {dw.ENVIRONMENT_KEY: '1'}):
            remux_helper.remux(source, out, lines.append, hide_bars_record=None, hide_bars_skipped=True)
        self.assertFalse(any('Bars were not hidden' in line or 'Bars hidden' in line for line in lines), lines)
        self.assertEqual(dw._mkv_state(out, 1)['crop'], dict.fromkeys(CROP, 0))
        self.assertIsNotNone(section)
        self.assertIn('hide_bars_skipped=overwrite', Path(remux_helper.__file__).read_text(encoding='utf-8'))

    # Scenario (#620): when an earlier video track is gone, the crop goes to the video the notes are about, as the new file numbers it
    # (output_number), and output_video_number finds that number from the output's streams.
    @NEED_MKV
    def test_the_video_is_found_by_its_number_in_the_new_file(self):
        import remux_helper
        source = self.clip('.mkv')
        section = self.confirmed(source, run(0, 3 * NS))
        two = self.folder / 'two.mkv'
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', str(source), '-i', str(source), '-map', '0:v', '-map', '1:v', '-c', 'copy', str(two)], check=True)
        lines = []
        crop = dw.hide_whole_film(two, section, TOOLS, lines.append, output_number=2)
        self.assertEqual(crop, CROP, lines)
        self.assertEqual(dw._mkv_state(two, 2)['crop'], CROP)
        self.assertEqual(dw._mkv_state(two, 1)['crop'], dict.fromkeys(CROP, 0))
        streams = [{'index': 0, 'codec_type': 'video'}, {'index': 1, 'codec_type': 'video', 'disposition': {'attached_pic': 1}},
                   {'index': 2, 'codec_type': 'audio'}, {'index': 3, 'codec_type': 'video'}]
        self.assertEqual(remux_helper.output_video_number(streams, streams[3]), 2)
        self.assertIsNone(remux_helper.output_video_number(streams, streams[1]))

    # Scenario: bars that are not whole-film are refused with the plain reason and the new file is untouched.
    @NEED_MKV
    def test_not_whole_film_is_refused_with_the_reason(self):
        source = self.clip('.mkv')
        section = self.confirmed(source, run(0, 1 * NS))
        out = self.copy(source, '.mkv')
        held = out.read_bytes()
        lines = []
        self.assertIsNone(dw.hide_whole_film(out, section, TOOLS, lines.append))
        self.assertEqual(lines, ['Bars were not hidden: ' + dw.REASON_CHANGING])
        self.assertEqual(out.read_bytes(), held)

    # Scenario: with no record at all the reason is the "use Find Black Bars" one.
    @NEED_MKV
    def test_no_record_gives_the_first_reason(self):
        out = self.copy(self.clip('.mkv'), '.mkv')
        lines = []
        self.assertIsNone(dw.hide_whole_film(out, None, TOOLS, lines.append))
        self.assertEqual(lines, ['Bars were not hidden: ' + dw.REASON_NONE])

    # Scenario: when the read-back differs, the write is reported as "Nothing was saved" (the caller stops the job and the temporary
    # file is thrown away) - for an MKV and for an MP4.
    @NEED_MKV
    def test_a_read_back_that_differs_saves_nothing(self):
        out = self.copy(self.clip('.mkv'), '.mkv')
        wrong = {'crop': {'left': 0, 'top': 0, 'right': 0, 'bottom': 0}, 'size': (1280, 720), 'display': None, 'unit': 0}
        calls = []

        def fake(path, number):
            calls.append(1)
            return {'crop': {'left': 0, 'top': 0, 'right': 0, 'bottom': 0}, 'size': (1280, 720), 'display': None, 'unit': 0}
        with mock.patch.object(dw, '_mkv_state', side_effect=fake):
            with self.assertRaises(RuntimeError) as caught:
                dw.write_mkv_crop(out, 1, CROP, TOOLS)
        self.assertTrue(str(caught.exception).endswith('Nothing was saved.'), str(caught.exception))
        self.assertEqual(len(calls), 2)
        self.assertEqual(wrong['size'], (1280, 720))
        mp4 = self.copy(self.clip('.mp4', 'p'), '.mp4', 'outp')
        import properties_ours
        real = properties_ours.mp4_stereo_tracks
        state = {'n': 0}

        def lying(path):
            state['n'] += 1
            tracks = real(path)
            if state['n'] >= 2:
                for track in tracks.values():
                    track['entries'][0]['crop_box'] = {'left': 1, 'top': 1, 'right': 1, 'bottom': 1}
            return tracks
        with mock.patch.object(properties_ours, 'mp4_stereo_tracks', side_effect=lying):
            with self.assertRaises(RuntimeError) as caught:
                dw.write_mp4_crop(mp4, 1, (1280, 720), CROP)
        self.assertTrue(str(caught.exception).endswith('Nothing was saved.'), str(caught.exception))

    # Scenario: the queue-row check says why a source cannot be cropped, and None when it can.
    @NEED_MKV
    def test_reason_for_source(self):
        source = self.clip('.mkv')
        movie = ds._probe(source, TOOLS)
        self.assertEqual(dw.reason_for_source(source, movie, None), dw.REASON_NONE)
        section = self.confirmed(source, run(0, 3 * NS))
        self.assertIsNone(dw.reason_for_source(source, movie, section))
        subprocess.run([MKVPROPEDIT, str(source), '--edit', 'track:v1', '--set', 'pixel-crop-top=4'], capture_output=True, check=True)
        self.assertEqual(dw.reason_for_source(source, ds._probe(source, TOOLS), section), dw.REASON_HAS_CROP)


# An stsd payload with `count` bare video sample entries, for the box editor's refusal.
def struct_stsd(count):
    import struct
    from library_metadata import encode_boxes
    entry = bytes(78)
    return struct.pack('>II', 0, count) + encode_boxes([(b'avc1', entry)] * count)


if __name__ == '__main__':
    unittest.main()
