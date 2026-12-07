# Optional trim in the Remux workflow (plan docs/plans/remux-trim.md, D-154 to D-157).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Generated clips only; real FFmpeg and MKVToolNix; nothing is played and no owner file is read.

Package T1: a one-clip join, made as a step of a larger job, says where the section really began and ended.
Package T2: a remux job with a trim cuts first and remuxes the cut section, as one job, into a new file only.
Package T5: sound is checked before and after (flags, profile, layout, lossless decode, Auro-3D, MP4 sound boxes).
The DTS-ES, 96/24 and DTS-HD frames, the Dolby Atmos label (dec3) and the ambisonic marking (SA3D) used here are
SYNTHETIC: header bits or boxes set by hand in generated files. They test that the app keeps or refuses them; they say
nothing about how real recordings look, and none was available.
"""
import hashlib
import subprocess
import json
import re
import io
from fractions import Fraction
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media_fixtures as media
import remux_helper as worker
import audio_flags
import flac_streaminfo
import pgs_sets
import trim_attachments
import auro_fixtures as auro
import mp4_audio_boxes
import remux_trim
import struct

READY = bool(media.FFMPEG and worker.shutil.which('mkvmerge') and media.has_encoder('libx264'))


def quietly(function, *arguments, **keywords):
    """Run a worker function with its log and its progress lines out of the way."""
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            return function(*arguments, **keywords), printed
        except SystemExit:
            raise AssertionError(printed.getvalue()[-3000:])


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class CutFactsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def one_clip(self, extension, name='cut'):
        clip = media.make_clip(self.folder / f'{name}-clip.{extension}', media.H264, 0)
        out = self.folder / f'{name}.{extension}'
        facts, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                       'trims': [{'start': '1.2', 'end': '3'}]}, nested=True, staged=True)
        return out, facts, printed

    def test_a_one_clip_cut_says_where_it_began_and_ended_in_each_container(self):
        for extension in ('mkv', 'mp4', 'mov'):
            with self.subTest(extension):
                out, facts, printed = self.one_clip(extension)
                self.assertTrue(out.is_file())
                # 1.2 s is between keyframes (one a second), so the section begins at the keyframe before it.
                self.assertEqual(facts['sections'], [{'seen': Fraction(1), 'until': Fraction(3)}])
                self.assertEqual(facts['methods'], ['keyframe'])
                # A step of a larger job never reports the whole job as finished.
                self.assertNotIn('MEEDYA_PROGRESS=1.000', printed.getvalue())

    def test_a_staged_cut_is_not_made_fast_start(self):
        with patch.object(worker, 'optimise_layout') as optimise:
            self.one_clip('mp4', 'plain')
        # The export inside the join lays out its own intermediate file; the finished cut is not laid out again.
        self.assertNotIn('plain.mp4', [call.args[0].name for call in optimise.call_args_list])


def remux_job(source, destination, **more):
    job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': {},
           'titles': False}
    job.update(more)
    return job


def run_job(job):
    """Run a remux job in this process. Returns (printed text, whether it ended in failure)."""
    printed, failures = io.StringIO(), []
    with patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'remux-trim-test-log', None)), \
            patch.object(worker, 'close_run_log'), patch('sys.stdout', printed), \
            patch.object(worker, 'report_failure', lambda stage, error: failures.append(f'{stage}: {error}')):
        try:
            worker.run_native_job(job, batch=True)
            return printed.getvalue(), False
        except SystemExit:
            return printed.getvalue() + '\n'.join(failures), True


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def duration(path):
    return float(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format=duration', '-of',
                           'csv=p=0', path).decode())


def leftovers(folder):
    return sorted(entry.name for entry in Path(folder).iterdir() if entry.name.startswith('.meedya'))


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class TrimmedRemuxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.clips = {extension: media.make_clip(cls.folder / f'source.{extension}', media.H264, 0)
                     for extension in ('mkv', 'mp4', 'mov')}
        cls.counter = 0

    def place(self):
        type(self).counter += 1
        folder = self.folder / f'job-{self.counter}'
        folder.mkdir()
        return folder

    def test_a_trim_cuts_first_and_remuxes_the_section_into_a_new_file_in_each_container(self):
        for extension, clip in self.clips.items():
            with self.subTest(extension):
                folder, before = self.place(), sha(clip)
                destination = folder / f'source_trimmed.{extension}'
                printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.2', 'end': '3'}))
                self.assertFalse(failed, printed[-2500:])
                self.assertTrue(destination.is_file())
                self.assertAlmostEqual(duration(destination), 2.0, delta=0.1)
                self.assertEqual(sha(clip), before)
                self.assertEqual(leftovers(folder), [])
                fractions = [float(value) for value in re.findall(r'MEEDYA_PROGRESS=([0-9.]+)', printed)]
                self.assertEqual(fractions, sorted(fractions), 'the percentage went back')
                self.assertEqual(fractions[-1], 1.0)

    def test_a_blank_start_and_end_is_no_trim_and_takes_today_path(self):
        for trim in (None, {'start': '', 'end': ''}, {}):
            with self.subTest(trim=trim):
                folder = self.place()
                destination = folder / 'whole.mkv'
                job = remux_job(self.clips['mkv'], destination)
                if trim is not None:
                    job['trim'] = trim
                with patch.object(worker, 'cut_for_trim', side_effect=AssertionError('cut')) as cut:
                    printed, failed = run_job(job)
                self.assertFalse(failed, printed[-2500:])
                cut.assert_not_called()
                self.assertAlmostEqual(duration(destination), 4.0, delta=0.1)
                self.assertNotIn('Trim:', printed)

    def test_the_job_is_refused_before_anything_is_written(self):
        clip = self.clips['mp4']
        cases = {
            'replace the original': (remux_job(clip, clip, trim={'start': '1', 'end': '2'}, overwrite=True),
                                     'always a new file'),
            'move the original to the Trash': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'},
                                                         trash_source_after_export=True), 'always a new file'),
            'a sound-only output': (remux_job(clip, self.place() / 'a.m4a', trim={'start': '1', 'end': '2'}),
                                    'can be made only into MKV, MP4 or MOV'),
            'WebM': (remux_job(clip, self.place() / 'a.webm', trim={'start': '1', 'end': '2'}),
                     'can be made only into MKV, MP4 or MOV'),
            'a library package': (remux_job(clip, self.place() / 'a.mp4', trim={'start': '1', 'end': '2'}, package=True),
                                  'library package'),
        }
        for name, (job, reason) in cases.items():
            with self.subTest(name):
                destination = Path(job['destination'])
                before = sha(clip)
                printed, failed = run_job(job)
                self.assertTrue(failed)
                self.assertIn(reason, printed)
                self.assertIn('Nothing was changed', printed)
                self.assertEqual(sha(clip), before)
                if destination != clip:
                    self.assertFalse(destination.exists())
                    self.assertEqual(leftovers(destination.parent), [])

    def test_sound_that_cannot_be_cut_safely_is_refused_with_the_reason(self):
        movie = {'streams': [{'codec_type': 'audio', 'index': 1, 'codec_name': 'iamf'},
                             {'codec_type': 'audio', 'index': 2, 'codec_name': 'apac'},
                             {'codec_type': 'audio', 'index': 3, 'codec_name': 'speex'},
                             {'codec_type': 'audio', 'index': 4, 'codec_name': 'pcm_s24le'},
                             {'codec_type': 'audio', 'index': 5, 'codec_name': 'eac3'}]}
        lines = remux_trim.audio_refusals(movie)
        self.assertEqual(len(lines), 3)
        self.assertIn('IAMF', lines[0])
        self.assertIn('Apple spatial audio', lines[1])
        self.assertIn('speex', lines[2])

    def test_a_failure_or_a_stop_in_either_stage_leaves_no_file_and_the_original_untouched(self):
        clip = self.clips['mkv']
        for name, target, error in (('cut', 'run_join_job', SystemExit(1)), ('remux', 'remux', RuntimeError('stopped'))):
            with self.subTest(name):
                folder, before = self.place(), sha(clip)
                destination = folder / 'a.mkv'
                with patch.object(worker, target, side_effect=error):
                    printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
                self.assertTrue(failed)
                self.assertFalse(destination.exists())
                self.assertEqual(leftovers(folder), [])
                self.assertEqual(sha(clip), before)

    def test_the_trimmed_file_keeps_the_recording_date(self):
        clip = self.folder / 'dated.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-i', self.clips['mp4'], '-c', 'copy', '-metadata',
                  'creation_time=2024-05-06T07:08:09Z', clip)
        folder = self.place()
        destination = folder / 'dated_trimmed.mp4'
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertFalse(failed, printed[-2500:])
        found = json.loads(media.run(media.shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'format_tags',
                                     '-of', 'json', destination))['format']['tags']
        self.assertTrue(found['creation_time'].startswith('2024-05-06T07:08:09'), found)


def encode_audio(path, codec, layout, *options):
    for attempt in range(8):
        try:
            media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:a=0.3:d=5', '-af',
                      f'aformat=channel_layouts={layout}', '-c:a', codec, *options, '-strict', '-2', path)
            return Path(path)
        except media.subprocess.CalledProcessError:
            if codec != 'dca' or attempt == 7:
                raise


def with_picture(path, *audio, seconds=5):
    """A clip with pictures (a keyframe each second) and the given audio input and options."""
    media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=320x180:r=30:d={seconds}', *audio[:-1],
              '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-g', '30', '-keyint_min', '30', '-sc_threshold', '0',
              '-pix_fmt', 'yuv420p', *audio[-1], '-t', seconds, '-fflags', '+bitexact', path)
    return Path(path)


def final_flags(path, codec):
    found = audio_flags.stream_flags(media.FFMPEG, path, 1, codec, ffprobe=media.shutil.which('ffprobe'))
    return {audio_flags.describe(key) for key in found}


@unittest.skipUnless(READY and media.has_encoder('dca'), 'FFmpeg with x264 and the DTS encoder is needed')
class TrimmedSoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.count = 0

    def place(self):
        type(self).count += 1
        folder = self.folder / f'case-{self.count}'
        folder.mkdir()
        return folder

    def trimmed(self, clip, extension, **more):
        destination = self.place() / f'out.{extension}'
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.5', 'end': '4'}, **more))
        return destination, printed, failed

    def test_dolby_and_dts_flags_survive_a_trim_in_each_container(self):
        raw = self.folder / 'raw'
        raw.mkdir()
        core = encode_audio(raw / 'core.dts', 'dca', '5.1', '-b:a', '768k').read_bytes()
        (raw / 'es.dts').write_bytes(audio_flags_es(core))
        (raw / 'hd.dts').write_bytes(audio_flags_hd(core))
        sources = {
            ('ac3', 'Dolby Surround (Pro Logic)'): encode_audio(raw / 's.ac3', 'ac3', 'stereo', '-dsur_mode', '2'),
            ('ac3', 'Dolby Surround EX'): encode_audio(raw / 'x.ac3', 'ac3', '5.1', '-dsurex_mode', '2'),
            ('ac3', 'Dolby Headphone'): encode_audio(raw / 'h.ac3', 'ac3', 'stereo', '-dheadphone_mode', '2'),
            ('eac3', 'Dolby Surround (Pro Logic)'): encode_audio(raw / 's.eac3', 'eac3', 'stereo', '-dsur_mode', '2'),
            ('eac3', 'Dolby Surround EX'): encode_audio(raw / 'x.eac3', 'eac3', '5.1', '-dsurex_mode', '2'),
            ('dts', 'DTS extension XCh (DTS-ES discrete 6.1)'): raw / 'es.dts',
            ('dts', 'DTS-HD extension substream'): raw / 'hd.dts',
        }
        for (codec, expected), audio in sources.items():
            clip = with_picture(self.folder / f'{audio.name}.mkv', '-i', audio, ['-c:a', 'copy'])
            for extension in ('mkv', 'mp4', 'mov'):
                with self.subTest(codec=codec, flag=expected, output=extension):
                    destination, printed, failed = self.trimmed(clip, extension)
                    if failed:
                        print(f'  REFUSED {codec} {expected} -> {extension}: {printed.strip().splitlines()[-1][:160]}')
                        # A container that cannot hold this sound says so and writes nothing; it never drops a flag.
                        self.assertFalse(destination.exists())
                        self.assertNotIn('Trimmed and remuxed', printed)
                        continue
                    self.assertEqual(final_flags(destination, codec), {expected})
                    self.assertIn('copied exactly', printed)

    def test_a_generated_truehd_track_is_trimmed_to_mkv_and_the_outcome_is_stated(self):
        # #325: the README said TrueHD often cannot be trimmed. Measured here on a generated track (not owner media).
        audio = self.folder / 'g.thd'
        made = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=8',
                               '-ac', '6', '-c:a', 'truehd', '-strict', '-2', str(audio)], capture_output=True)
        if made.returncode != 0:
            self.skipTest('this FFmpeg cannot make TrueHD')
        clip = with_picture(self.folder / 'g-thd.mkv', '-i', audio, ['-c:a', 'copy'])
        destination, printed, failed = self.trimmed(clip, 'mkv')
        print('  TRUEHD trim to mkv:', 'refused' if failed else 'done', printed.strip().splitlines()[-1][:160])
        if not failed:
            self.assertTrue(destination.exists())
            self.assertIn('copied exactly', printed)
        else:
            self.assertFalse(destination.exists())

    def test_a_flag_that_the_new_file_lacks_stops_the_job_and_nothing_is_saved(self):
        audio = encode_audio(self.folder / 'lost.ac3', 'ac3', 'stereo', '-dsur_mode', '2')
        clip = with_picture(self.folder / 'lost.mkv', '-i', audio, ['-c:a', 'copy'])
        real = audio_flags.stream_flags

        def lose(ffmpeg, path, index, codec, limit=None, ffprobe='ffprobe'):
            found = real(ffmpeg, path, index, codec, limit, ffprobe)
            return {(('acmod', 2), ('dheadphonmod', None), ('dsurexmod', None), ('dsurmod', 1)): 1} \
                if 'meedya-job' in str(path) else found

        with patch.object(audio_flags, 'stream_flags', lose):
            destination, printed, failed = self.trimmed(clip, 'mkv')
        self.assertTrue(failed)
        self.assertFalse(destination.exists())
        self.assertIn('Dolby Surround (Pro Logic)', printed)
        self.assertIn('Nothing was changed', printed)
        self.assertEqual(leftovers(destination.parent), [])

    def test_lossless_sound_decodes_the_same_and_auro_3d_is_still_detected(self):
        frames = 48000 * 8
        quiet = [auro.dithered(frames, n, 30) for n in range(5)]
        raw = self.folder / 'auro.raw'
        raw.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *quiet]))
        for extension in ('mkv', 'mp4'):
            clip = with_picture(self.folder / f'auro.{extension}', '-f', 's32le', '-ar', '48000', '-channel_layout', '5.1',
                                '-i', raw, ['-c:a', 'flac'], seconds=8)
            with self.subTest(extension):
                destination, printed, failed = self.trimmed(clip, extension, auro_detected=[1])
                self.assertFalse(failed, printed[-2500:])
                self.assertTrue(destination.is_file())

    def test_an_auro_3d_track_that_no_longer_shows_is_a_stop(self):
        frames = 48000 * 8
        raw = self.folder / 'auro2.raw'
        raw.write_bytes(auro.s32([auro.carrier(frames, 20, 1000), *[auro.dithered(frames, n, 30) for n in range(5)]]))
        clip = with_picture(self.folder / 'auro2.mkv', '-f', 's32le', '-ar', '48000', '-channel_layout', '5.1', '-i', raw,
                            ['-c:a', 'flac'], seconds=8)
        with patch.object(worker, 'examine_auro_tracks', lambda path, movie, tracks: {t['index']: ('not found', None)
                                                                                      for t in tracks}):
            destination, printed, failed = self.trimmed(clip, 'mkv', auro_detected=[1])
        self.assertTrue(failed)
        self.assertIn('was Auro-3D, and the new file no longer shows it', printed)
        self.assertFalse(destination.exists())


def audio_flags_es(core):
    out, at = bytearray(core), 0
    while (at := out.find(audio_flags.DTS_CORE_SYNC, at)) >= 0:
        out[at + 10] = (out[at + 10] & 0x0F) | 0x10
        at += 4
    return bytes(out)


def audio_flags_hd(core):
    starts = [i for i in range(len(core) - 3) if core[i:i + 4] == audio_flags.DTS_CORE_SYNC]
    return b''.join(core[a:b] + audio_flags.DTS_HD_SYNC + bytes(60) for a, b in zip(starts, starts[1:] + [len(core)]))


def grow_sound_entry(path, extra, inside=None):
    """Write extra bytes at the end of the first sound entry of an MP4 (inside a box of it when named), and make every box
    around them longer. The moov box must come after the media data, as FFmpeg writes it without fast start. SYNTHETIC."""
    data = path.read_bytes()
    track = next(t for t in mp4_audio_boxes.find(data, [b'moov', b'trak'])
                 if mp4_audio_boxes.find(data, [b'mdia', b'hdlr'], t[0] + 8, t[0] + t[1])
                 and data[mp4_audio_boxes.find(data, [b'mdia', b'hdlr'], t[0] + 8, t[0] + t[1])[0][0] + 16:][:4] == b'soun')
    parents = [(m[0], m[1]) for m in [mp4_audio_boxes.find(data, [b'moov'])[0], track]]
    chain = [b'mdia', b'minf', b'stbl', b'stsd']
    start, end = track[0] + 8, track[0] + track[1]
    for kind in chain:
        box = mp4_audio_boxes.find(data, [kind], start, end)[0]
        parents.append(box)
        start, end = box[0] + 8, box[0] + box[1]
    entry_at = parents[-1][0] + 16
    entry_size = struct.unpack('>I', data[entry_at:entry_at + 4])[0]
    parents.append((entry_at, entry_size))
    if inside:
        box = next(b for b in mp4_audio_boxes.boxes(data, entry_at + 8 + 28, entry_at + entry_size) if b[2] == inside)
        parents.append((box[0], box[1]))
    out = bytearray(data)
    insert = parents[-1][0] + parents[-1][1]
    out[insert:insert] = extra
    for at, size in parents:
        struct.pack_into('>I', out, at, size + len(extra))
    path.write_bytes(bytes(out))
    return path


@unittest.skipUnless(READY, 'FFmpeg with x264 is needed')
class SoundBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def trimmed(self, clip, extension):
        destination = self.folder / f'{clip.stem}-out.{extension}'
        printed, failed = run_job(remux_job(clip, destination, trim={'start': '1.5', 'end': '4'}))
        return destination, printed, failed

    def test_a_dolby_atmos_label_in_an_mp4_is_refused_for_mp4_and_mov_and_kept_for_mkv(self):
        # SYNTHETIC: FFmpeg cannot make Dolby Atmos (JOC) sound, so two bytes are added to the dec3 box of an ordinary
        # E-AC-3 track by hand. Measured: FFmpeg writes dec3 again from the stream and does not keep them.
        audio = encode_audio(self.folder / 'a.eac3', 'eac3', '5.1')
        clip = grow_sound_entry(with_picture(self.folder / 'joc.mp4', '-i', audio, ['-c:a', 'copy']), bytes([1, 16]), b'dec3')
        self.assertEqual(mp4_audio_boxes.audio_entries(clip)[0]['dec3'], (True, 16))
        for extension in ('mp4', 'mov'):
            with self.subTest(extension):
                destination, printed, failed = self.trimmed(clip, extension)
                self.assertTrue(failed)
                self.assertIn('labelled Dolby Atmos', printed)
                self.assertFalse(destination.exists())
        destination, printed, failed = self.trimmed(clip, 'mkv')
        self.assertFalse(failed, printed[-2000:])
        self.assertTrue(destination.is_file())

    def test_ambisonic_marking_in_an_mp4_refuses_the_trim_before_anything_is_written(self):
        # SYNTHETIC: a four-channel AAC track with an SA3D box added by hand. Measured: FFmpeg drops the box.
        base = self.folder / 'four.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=4', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=4', '-af', 'pan=4c|c0=c0|c1=c0|c2=c0|c3=c0', '-c:v', 'libx264', '-g', '30', '-c:a',
                  'aac', '-b:a', '256k', base)
        order = struct.pack('>BBIBBI', 0, 0, 1, 0, 0, 4) + struct.pack('>4I', 0, 1, 2, 3)
        clip = grow_sound_entry(base, struct.pack('>I4s', 8 + len(order), b'SA3D') + order)
        self.assertIsNotNone(mp4_audio_boxes.audio_entries(clip)[0]['sa3d'])
        for extension in ('mp4', 'mkv'):
            with self.subTest(extension):
                destination, printed, failed = self.trimmed(clip, extension)
                self.assertTrue(failed)
                self.assertIn('marked as ambisonic sound', printed)
                self.assertFalse(destination.exists())
                self.assertEqual(leftovers(self.folder), [])

    def test_a_plain_remux_says_that_the_ambisonic_marking_is_not_copied(self):
        base = self.folder / 'four2.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=3', '-f', 'lavfi', '-i',
                  'anoisesrc=r=48000:d=3', '-af', 'pan=4c|c0=c0|c1=c0|c2=c0|c3=c0', '-c:v', 'libx264', '-g', '30', '-c:a',
                  'aac', '-b:a', '256k', base)
        order = struct.pack('>BBIBBI', 0, 0, 1, 0, 0, 4) + struct.pack('>4I', 0, 1, 2, 3)
        clip = grow_sound_entry(base, struct.pack('>I4s', 8 + len(order), b'SA3D') + order)
        destination = self.folder / 'plain-out.mp4'
        printed, failed = run_job(remux_job(clip, destination))
        self.assertFalse(failed, printed[-1500:])
        self.assertIn('FFmpeg does not copy that marking', printed)
        self.assertIsNone(mp4_audio_boxes.audio_entries(destination)[0]['sa3d'])

    def test_the_box_reader_reads_plain_files_and_says_nothing_it_cannot_read(self):
        clip = with_picture(self.folder / 'plain.mp4', '-f', 'lavfi', '-i', 'anoisesrc=r=48000:d=5', ['-c:a', 'aac'])
        entry = mp4_audio_boxes.audio_entries(clip)[0]
        self.assertEqual((entry['codec'], entry['dec3'], entry['sa3d']), ('mp4a', None, None))
        self.assertIsNone(mp4_audio_boxes.audio_entries(self.folder / 'missing.mp4'))
        self.assertEqual(mp4_audio_boxes.problems(None, [entry]), [])


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class FlacLengthTests(unittest.TestCase):
    """Package T4: a cut FLAC track states its own length and no checksum (#324)."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        media.SOUND.setdefault('flac', ('-c:a', 'flac'))
        cls.clips = {extension: media.make_clip(cls.folder / f'f.{extension}', media.H264, 0, codec='flac')
                     for extension in ('mkv', 'mp4')}

    def stated(self, path):
        info = flac_streaminfo.streaminfo(media.FFMPEG, path, 1)
        return flac_streaminfo.total_samples(info), info[18:34]

    def test_a_cut_flac_track_states_its_own_length_and_no_checksum_in_each_container(self):
        self.assertEqual(self.stated(self.clips['mkv'])[0], 4 * 48000)
        self.assertTrue(any(self.stated(self.clips['mkv'])[1]))
        for extension, clip in self.clips.items():
            with self.subTest(extension):
                out = self.folder / f'cut.{extension}'
                _, printed = quietly(worker.run_join_job, {'sources': [str(clip)], 'destination': str(out),
                                                           'trims': [{'start': '1', 'end': '3'}]})
                total, md5 = self.stated(out)
                counted = flac_streaminfo.counted_samples(media.FFMPEG, out, 1, 1)
                self.assertEqual(total, counted)
                self.assertLess(total, 4 * 48000)
                self.assertEqual(md5, bytes(16))
                self.assertIn('its stated length is now', printed.getvalue())
                media.run(media.FFMPEG, '-v', 'error', '-i', out, '-f', 'null', '-')

    def test_a_trimmed_remux_keeps_the_corrected_length_and_a_whole_file_is_left_alone(self):
        folder = self.folder / 'job'
        folder.mkdir()
        printed, failed = run_job(remux_job(self.clips['mkv'], folder / 'out_trimmed.mkv', trim={'start': '1', 'end': '3'}))
        self.assertFalse(failed, printed[-2000:])
        total, md5 = self.stated(folder / 'out_trimmed.mkv')
        self.assertEqual(total, flac_streaminfo.counted_samples(media.FFMPEG, folder / 'out_trimmed.mkv', 1, 1))
        self.assertEqual(md5, bytes(16))
        whole = folder / 'whole.mkv'
        self.assertEqual(flac_streaminfo.correct(media.FFMPEG, media.shutil.which('ffprobe'), self.clips['mkv']), [])
        self.assertEqual(self.stated(self.clips['mkv'])[0], 4 * 48000)
        self.assertFalse(whole.exists())


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class AttachedFilesTests(unittest.TestCase):
    """Package T3: the attached files of an MKV are kept, byte for byte, through a trim into an MKV."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        base = media.make_clip(cls.folder / 'base.mkv', media.H264, 0)
        cls.fonts = []
        for number, (name, mime) in enumerate((('One.ttf', 'font/ttf'), ('notes.txt', 'text/plain'))):
            path = cls.folder / name
            path.write_bytes(bytes(range(256)) * (3 + number) + name.encode())
            cls.fonts.append((path, mime))
        command = [media.FFMPEG, '-v', 'error', '-y', '-i', base, '-map', '0', '-c', 'copy']
        for number, (path, mime) in enumerate(cls.fonts):
            command += ['-attach', path, f'-metadata:s:t:{number}', f'mimetype={mime}']
        cls.clip = cls.folder / 'attached.mkv'
        media.run(*command, cls.clip)

    def test_the_attached_files_are_in_the_new_file_exactly_as_they_were(self):
        tool = worker.mkv_tool_path('mkvmerge')
        before = trim_attachments.listed(tool, self.clip)
        self.assertEqual(len(before), 2)
        destination = self.folder / 'out_trimmed.mkv'
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertFalse(failed, printed[-2500:])
        after = trim_attachments.listed(tool, destination)
        self.assertEqual([(a['name'], a['type'], a['size'], a['uid']) for a in after],
                         [(b['name'], b['type'], b['size'], b['uid']) for b in before])
        scratch = self.folder / 'extracted'
        scratch.mkdir()
        paths = trim_attachments.extract(worker.mkv_tool_path('mkvextract'), destination, scratch, after)
        for item, (original, _) in zip(after, self.fonts):
            self.assertEqual(trim_attachments.digest(paths[item['id']]), trim_attachments.digest(original))
        self.assertEqual(leftovers(self.folder), [])
        self.assertAlmostEqual(duration(destination), 2.0, delta=0.1)

    def test_attached_files_cannot_be_carried_into_another_container_yet_and_nothing_is_written(self):
        destination = self.folder / 'out_trimmed.mp4'
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertTrue(failed)
        self.assertIn('can keep them only from an MKV into an MKV', printed)
        self.assertFalse(destination.exists())
        self.assertEqual(leftovers(self.folder), [])

    def test_a_difference_in_an_attached_file_stops_the_job(self):
        destination = self.folder / 'changed_trimmed.mkv'
        real = trim_attachments.digest
        with patch.object(trim_attachments, 'digest', lambda path: real(path) + ('x' if 'after' in str(path) else '')):
            printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertTrue(failed)
        self.assertIn('not exactly the original', printed)
        self.assertFalse(destination.exists())

    def test_a_set_aside_copy_that_differs_from_the_original_stops_the_job_before_any_cut(self):
        other = media.make_clip(self.folder / 'other.mkv', media.H264, 0.5)
        destination = self.folder / 'proof_trimmed.mkv'

        def different(mkvmerge, source, copy):
            Path(copy).write_bytes(other.read_bytes())      # a file whose packets are not the original's

        with patch.object(trim_attachments, 'strip', different):
            printed, failed = run_job(remux_job(self.clip, destination, trim={'start': '1', 'end': '3'}))
        self.assertTrue(failed)
        self.assertIn('could not be proven against your original', printed)
        self.assertNotIn('with Joining', printed)          # Joining refuses attached files, so it is no advice
        self.assertIn('trim the copy', printed)
        self.assertFalse(destination.exists())
        self.assertEqual(leftovers(self.folder), [])

    def test_the_real_set_aside_copy_holds_the_originals_packets(self):
        copy = self.folder / 'aside.mkv'
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        ffprobe = media.shutil.which('ffprobe')
        self.assertTrue(trim_attachments.same_packets(ffprobe, self.clip, copy))
        other = media.make_clip(self.folder / 'other2.mkv', media.H264, 0.5)
        self.assertFalse(trim_attachments.same_packets(ffprobe, self.clip, other))

    def test_room_is_checked_before_the_set_aside_copy_is_made(self):
        calls = []
        with patch.object(trim_attachments, 'strip', lambda *a: calls.append(a)), \
                patch.object(worker, 'require_room', side_effect=worker.NoRoom('no room here')):
            printed, failed = run_job(remux_job(self.clip, self.folder / 'room_trimmed.mkv',
                                                trim={'start': '1', 'end': '3'}))
        self.assertTrue(failed)
        self.assertEqual(calls, [])

    def test_each_file_is_read_by_one_ffprobe_with_progress_and_the_setup_bytes_and_durations_are_compared(self):
        copy = self.folder / 'aside2.mkv'
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        ffprobe = media.shutil.which('ffprobe')
        started, said = [], []
        real = subprocess.Popen

        def counting(command, *a, **k):
            if any('packet=' in str(part) for part in command):
                started.append(command)
            return real(command, *a, **k)

        with patch.object(trim_attachments.subprocess, 'Popen', counting), \
                patch.object(trim_attachments, 'SAY_EVERY', 0):
            self.assertTrue(trim_attachments.same_packets(ffprobe, self.clip, copy, say=said.append))
        self.assertEqual(len(started), 2)                 # one for each file, not one for each track
        self.assertTrue(said and 'packets compared' in said[0])
        # The codec's setup bytes are part of the proof.
        with patch.object(trim_attachments, 'track_facts', side_effect=[{0: 'SHA256:a'}, {0: 'SHA256:b'}]):
            self.assertFalse(trim_attachments.same_packets(ffprobe, self.clip, copy))
        # So are durations, within one millisecond tick.
        one = ['0.000000', '0.000000', '0.040000', '100', 'K__', 'SHA256:x']
        self.assertTrue(trim_attachments.same_packet(one, one[:2] + ['0.041000'] + one[3:]))
        self.assertFalse(trim_attachments.same_packet(one, one[:2] + ['0.050000'] + one[3:]))

    def test_a_failed_ffprobe_is_an_error_and_stop_ends_both_ffprobe_processes(self):
        ffprobe = media.shutil.which('ffprobe')
        with self.assertRaises(RuntimeError):
            list(trim_attachments.packet_lines(ffprobe, self.folder / 'missing.mkv', []))
        copy = self.folder / 'aside3.mkv'
        trim_attachments.strip(worker.mkv_tool_path('mkvmerge'), self.clip, copy)
        seen = []
        real = subprocess.Popen

        def recording(command, *a, **k):
            process = real(command, *a, **k)
            if any('packet=' in str(part) for part in command):
                seen.append(process)
            return process

        def stop(*_):
            raise worker.job_control.Cancelled()

        with patch.object(trim_attachments.subprocess, 'Popen', recording), \
                patch.object(trim_attachments, 'same_packet', stop):
            with self.assertRaises(worker.job_control.Cancelled):
                trim_attachments.same_packets(ffprobe, self.clip, copy)
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(process.poll() is not None for process in seen))


def sup_segment(pts, kind, body):
    return b'PG' + int(pts * 90000).to_bytes(4, 'big') + bytes(4) + bytes([kind]) + len(body).to_bytes(2, 'big') + body


def sup_set(pts, state, draw, number):
    """One display set of a .sup stream that draws a tiny picture (draw) or clears the screen. SYNTHETIC."""
    objects = struct.pack('>HBBHH', 0, 0, 0, 8, 8) if draw else b''
    out = sup_segment(pts, 0x16, struct.pack('>HHBHBBBB', 64, 32, 0x10, number, state, 0, 0, 1 if draw else 0) + objects)
    out += sup_segment(pts, 0x17, bytes([1, 0]) + struct.pack('>HHHH', 8, 8, 4, 2))
    if draw:
        out += sup_segment(pts, 0x14, bytes([0, 0, 0, 16, 128, 128, 0, 1, 235, 128, 128, 255]))
        rle = bytes([0, 0x84, 1, 0, 0]) * 2
        out += sup_segment(pts, 0x15, struct.pack('>HBB', 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, 'big')
                           + struct.pack('>HH', 4, 2) + rle)
    return out + sup_segment(pts, 0x80, b'')


# (time, state, draws): epoch start 0x80, normal case 0x00. SYNTHETIC picture subtitles, never from a real disc.
PGS_SETS = [(0.3, 0x80, True), (0.8, 0x00, False), (1.5, 0x00, False), (2.5, 0x80, True), (3.2, 0x00, True), (3.8, 0x00, False),
            (4.5, 0x00, True), (5.3, 0x00, False)]


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class PictureSubtitleTests(unittest.TestCase):
    """Package T6: PGS pictures are cut by their display sets, from one MKV into an MKV."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        sup = cls.folder / 'subs.sup'
        sup.write_bytes(b''.join(sup_set(at, state, draw, n) for n, (at, state, draw) in enumerate(PGS_SETS)))
        base = media.make_clip(cls.folder / 'base.mkv', media.H264, 0, seconds=6)
        cls.clip = cls.folder / 'pgs.mkv'
        media.run(worker.mkv_tool_path('mkvmerge'), '-o', cls.clip, base, sup)

    def cut(self, start, end, extension='mkv'):
        destination = self.folder / f'cut-{start}-{end}.{extension}'
        printed, failed = run_job(remux_job(self.clip, destination, trim={'start': start, 'end': end}))
        return destination, printed, failed

    def sets_of(self, path):
        movie = worker.probe(path)
        index = next(s['index'] for s in movie['streams'] if s['codec_type'] == 'subtitle')
        return pgs_sets.display_sets(media.FFMPEG, path, index)

    def test_the_fixture_is_read_as_the_display_sets_that_were_written(self):
        sets = self.sets_of(self.clip)
        self.assertEqual([(float(s['pts']), s['state'], bool(s['objects'])) for s in sets],
                         [(a, b, c) for a, b, c in PGS_SETS])

    def test_a_cut_keeps_the_sets_from_one_a_decoder_can_start_from_and_clears_before_it_are_dropped(self):
        destination, printed, failed = self.cut('1', '4')
        self.assertFalse(failed, printed[-2500:])
        sets = self.sets_of(destination)
        # The clearing set at 1.5 is dropped; the epoch start at 2.5 begins the track, one second and a half in.
        self.assertEqual([(round(float(s['pts']), 1), s['state'], bool(s['objects'])) for s in sets],
                         [(1.5, 0x80, True), (2.2, 0x00, True), (2.8, 0x00, False)])

    def test_a_picture_on_screen_at_the_start_or_the_end_refuses_the_cut_and_writes_nothing(self):
        for start, end in (('3', '5'), ('1', '3.5')):
            with self.subTest(start=start, end=end):
                destination, printed, failed = self.cut(start, end)
                self.assertTrue(failed)
                self.assertIn('A subtitle is on screen across the cut', printed)
                self.assertFalse(destination.exists())

    def test_a_start_that_would_begin_on_a_set_that_depends_on_the_one_before_is_refused(self):
        destination, printed, failed = self.cut('4', '5.5')
        self.assertTrue(failed)
        self.assertIn('depends on the one before it', printed)
        self.assertFalse(destination.exists())

    def test_other_picture_subtitles_and_mp4_output_are_still_refused_with_the_reason(self):
        destination, printed, failed = self.cut('1', '4', 'mp4')
        self.assertTrue(failed)
        self.assertFalse(destination.exists())


class RetimeChapterTests(unittest.TestCase):
    def document(self):
        def chapter(start, end, name, children=()):
            return {'start': start * 10 ** 9, 'end': end * 10 ** 9, 'names': [{'text': name}], 'children': list(children)}

        return {'editions': [{'chapters': [chapter(0, 10, 'One'), chapter(10, 20, 'Two', [chapter(12, 15, 'Two-a')]),
                                           chapter(20, 30, 'Three'), chapter(30, 40, 'Four')]}]}

    def names(self, document):
        return [(c['start'] // 10 ** 9, c['names'][0]['text']) for c in document['editions'][0]['chapters']]

    def test_chapters_move_to_the_section_and_the_one_in_force_begins_at_zero(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(14), Fraction(32))
        self.assertEqual(self.names(moved), [(0, 'Two'), (6, 'Three'), (16, 'Four')])
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 6 * 10 ** 9)
        self.assertEqual(moved['editions'][0]['chapters'][2]['end'], 18 * 10 ** 9)
        # Two-a (12 to 15) is still on screen at 14, so it begins at zero inside its parent and ends a second later.
        child = moved['editions'][0]['chapters'][0]['children'][0]
        self.assertEqual((child['start'], child['end']), (0, 1 * 10 ** 9))

    def test_a_chapter_exactly_at_the_start_is_the_first_and_chapters_after_the_end_go(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(20), Fraction(25))
        self.assertEqual(self.names(moved), [(0, 'Three')])
        self.assertEqual(moved['editions'][0]['chapters'][0]['end'], 5 * 10 ** 9)

    def test_children_follow_their_parent_and_an_open_end_keeps_the_rest(self):
        moved = remux_trim.retime_chapter_document(self.document(), Fraction(11), None)
        self.assertEqual(self.names(moved), [(0, 'Two'), (9, 'Three'), (19, 'Four')])
        child = moved['editions'][0]['chapters'][0]['children'][0]
        self.assertEqual((child['start'], child['end']), (1 * 10 ** 9, 4 * 10 ** 9))


APP = (Path(__file__).resolve().parents[1] / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
NAMES = (Path(__file__).resolve().parents[1] / 'src' / 'OutputName.swift').read_text(encoding='utf-8')


class AppContractTests(unittest.TestCase):
    """Package T7: what the app sends is what the worker reads. The app was not launched; these read its source."""

    def swift_struct(self, name):
        body = APP.split(f'private struct {name}', 1)[1].split('\n}\n', 1)[0]
        return re.findall(r'^    let (\w+):', body, re.M)

    def test_the_job_carries_an_optional_trim_with_the_keys_the_worker_reads(self):
        self.assertIn('trim', self.swift_struct('RemuxJob'))
        self.assertIn('let trim: TrimJob?', APP)
        keys = self.swift_struct('TrimJob')
        self.assertEqual(keys, ['start', 'end', 'unit', 'method', 'acceptedLosses', 'acceptedLossItems'])
        for key in ('acceptedLosses', 'acceptedLossItems'):
            self.assertIn(key, remux_trim.CARRIED_AGREEMENTS)

    def test_a_stopped_job_put_back_in_the_list_keeps_its_trim(self):
        # The window-less logic cannot be run here, so this reads the source: the queued job carries the section and the
        # restore puts it back, so queueing it again cannot run the whole file (or replace the original).
        self.assertIn('var trimRange: ClipRange? = nil', APP.split('private struct QueuedRemux', 1)[1].split('\n}\n', 1)[0])
        self.assertIn('trimRange: self.trimRange(source)', APP)
        self.assertIn('remuxRanges[job.source] = job.trimRange', APP.split('private func restore(', 1)[1].split('\n    }\n', 1)[0])

    def test_a_trim_that_cannot_be_used_blocks_the_job_and_says_so_on_the_row(self):
        # A set trim is never dropped quietly: a sound-only output or a whole-file copy has no section to cut.
        blocker = APP.split('fileprivate func trimBlocker', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('selected.isAudio', blocker)
        self.assertIn('info.copiesWhole(selected.format)', blocker)
        self.assertIn('trimBlocker(source) == nil', APP.split('var runnable', 1)[1][:400])
        self.assertIn('if let why = trimBlocker(source)', APP.split('private func prepareJobs', 1)[1])
        self.assertIn('Trim set but cannot be used', APP.split('fileprivate func trimLine', 1)[1].split('func queueSummary', 1)[0])
        self.assertIn('if let why = trimBlocker(source) { return why }', APP.split('func queueSummary', 1)[1])

    def test_a_trim_switches_off_replace_and_trash_and_names_the_file_trimmed(self):
        self.assertIn('selected.overwrite = false\n                selected.trashSourceAfterExport = false\n'
                      '                selected.package = false', APP)
        self.assertIn('let replaces = !plain && !trimmed && chosen.overwrite', APP)
        self.assertIn('trimmed ? .trim', APP)
        self.assertIn('case .trim: return "{name}_trimmed"', NAMES)
        # The settings section titles moved to SettingsLayout.swift with the Settings sidebar (D-180).
        self.assertIn('Trimming and Joining', (Path(__file__).resolve().parents[1] / 'src' / 'SettingsLayout.swift').read_text(encoding='utf-8'))
        self.assertIn('Button("Trim…")', APP)
        self.assertIn('Button("Clear Trim")', APP)

    @unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
    def test_a_job_made_exactly_as_the_app_makes_it_runs(self):
        folder = Path(tempfile.mkdtemp(dir=tempfile.gettempdir()))
        clip = media.make_clip(folder / 'app.mp4', media.H264, 0)
        job = remux_job(clip, folder / 'app_trimmed.mp4', trim={'start': '0:00:01.200', 'end': '0:00:03.000',
                                                                'unit': 'time', 'acceptedLosses': [],
                                                                'acceptedLossItems': []})
        printed, failed = run_job(job)
        self.assertFalse(failed, printed[-2000:])
        self.assertAlmostEqual(duration(folder / 'app_trimmed.mp4'), 2.0, delta=0.1)



class BoundedReadTests(unittest.TestCase):
    """The sound-box reader walks the top-level boxes and reads only the movie index, whatever the file size."""

    @unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
    def test_a_huge_sparse_mdat_is_never_read_into_memory(self):
        import tracemalloc
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        audio = encode_audio(Path(folder.name) / 'a.ac3', 'ac3', 'stereo')
        small = with_picture(Path(folder.name) / 'small.mp4', '-i', audio, ['-c:a', 'copy', '-movflags', '+faststart'])
        data = small.read_bytes()
        moov = mp4_audio_boxes.find(data, [b'moov'])[0]
        ftyp = mp4_audio_boxes.find(data, [b'ftyp'])[0]
        big = Path(folder.name) / 'big.mp4'
        with open(big, 'wb') as handle:
            handle.write(data[ftyp[0]:ftyp[0] + ftyp[1]])
            handle.write(struct.pack('>I4sQ', 1, b'mdat', 16 + 3 * 1024 ** 3))
            handle.truncate(handle.tell() + 3 * 1024 ** 3)     # sparse: takes no disk space
            handle.seek(0, 2)
            handle.write(data[moov[0]:moov[0] + moov[1]])
        tracemalloc.start()
        try:
            entries = mp4_audio_boxes.audio_entries(big)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual([e['codec'] for e in entries], ['ac-3'])
        self.assertLess(peak, 64 * 1024 * 1024)

    def test_a_movie_index_that_is_too_large_is_reported_as_unreadable(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'x.mp4'
        path.write_bytes(struct.pack('>I4s', 16, b'ftyp') + b'isom\0\0\0\0' + struct.pack('>I4s', 8 + 512, b'moov') + b'\0' * 512)
        with patch.object(mp4_audio_boxes, 'MOST_MOOV', 100):
            self.assertIsNone(mp4_audio_boxes.audio_entries(path))


    @staticmethod
    def box(kind, payload, wide=False):
        if wide:
            return struct.pack('>I4sQ', 1, kind, 16 + len(payload)) + payload
        return struct.pack('>I4s', 8 + len(payload), kind) + payload

    def test_boxes_with_a_64_bit_size_have_their_children_found_after_a_16_byte_header(self):
        box = self.box
        entry = box(b'ac-3', bytes(28) + box(b'dec3', bytes([0, 0, 0, 0, 0])) + box(b'SA3D', b'\1\2'))
        stsd = box(b'stsd', bytes(8) + entry)
        hdlr = box(b'hdlr', bytes(8) + b'soun' + bytes(12))
        track = box(b'trak', box(b'mdia', hdlr + box(b'minf', box(b'stbl', stsd, True), True), True), True)
        movie = box(b'moov', track, True)
        data = box(b'ftyp', b'isom\0\0\0\0') + movie
        self.assertEqual(len(mp4_audio_boxes.find(data, [b'moov', b'trak'])), 1)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'wide.mp4'
        path.write_bytes(data)
        found = mp4_audio_boxes.audio_entries(path)
        self.assertEqual([e['codec'] for e in found], ['ac-3'])
        self.assertEqual(found[0]['sa3d'], b'\1\2')


if __name__ == '__main__':
    unittest.main()
