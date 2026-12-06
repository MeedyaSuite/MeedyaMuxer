# Join generated clips whose sections start by lossless re-compression, and compare the results with the sources.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Tests for MKV exact starts (docs/plans/exact-starts.md 4.3 and section 5), made with the worker's own join.

Every joined file is compared with its sources: the number of pictures, the hash of every picture, the time of
every picture against its section's start, and every sound packet and its time. Nothing is played. The media
tests need FFmpeg with x265 and MKVToolNix and are skipped without them.
"""
from fractions import Fraction
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_sections
import lossless
import media_fixtures as media
import remux_helper as worker

FFPROBE = shutil.which('ffprobe')
READY = media.has_encoder('libx265') and bool(shutil.which('mkvmerge')) and bool(FFPROBE)
# A decode that takes longer than this has stalled.
LIMIT = 120


def run(*arguments):
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True, timeout=LIMIT).stdout


def make(path, seed=0, pixels='yuv420p', seconds=4, size='320x180', extra='', sound=True, uneven=False):
    """An open-GOP HEVC clip at 25 pictures a second with B-frames, a keyframe every second and noise as sound.

    uneven spaces the pictures irregularly (a variable frame rate).
    """
    command = [media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
               f'testsrc2=s={size}:r=25:d={seconds},hue=h={seed * 67 % 360}']
    if sound:
        command += ['-f', 'lavfi', '-i', f'anoisesrc=r=48000:a=0.3:seed={seed + 3}:d={seconds}']
    timing = ",setpts='(N+0.4*mod(N,3))/25/TB'" if uneven else ''
    command += ['-vf', f'format={pixels}{timing}', *(('-fps_mode', 'vfr', '-enc_time_base:v', '1/1000',
                                                     '-video_track_timescale', '90000') if uneven else ()),
                '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                f'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1{extra}']
    if sound:
        command += ['-c:a', 'aac', '-aac_pns', '0', '-ac', '1']
    run(*command, '-fflags', '+bitexact', path)
    return Path(path)


def copy(source, path, *options, before=()):
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *before, '-i', source, '-map', '0', '-c', 'copy', *options,
        '-fflags', '+bitexact', path)
    return Path(path)


def pictures(path, pixels):
    """[(time, hash)] of every picture FFmpeg decodes, in the order shown."""
    listing = run(media.FFMPEG, '-v', 'error', '-nostdin', '-noautorotate', '-i', path, '-map', '0:V:0',
                  '-fps_mode', 'passthrough', '-pix_fmt', pixels, '-enc_time_base:v', 'demux', '-f', 'framemd5',
                  '-').decode()
    return lossless.picture_hashes(listing)


def decoding_complaints(path):
    """Everything FFmpeg warns about while decoding the file, except one remark that is not about the file: FFmpeg 9.1
    says "Discarding stream metadata 'X' because the stream is being re-encoded" for each tag of the INPUT that the null
    output does not keep (statistics such as DURATION, iTunes tags). It is about this decode command, not the file, and
    9.0.x does not print it (#362, group C). Every other line is still a complaint."""
    text = subprocess.run([media.FFMPEG, '-v', 'warning', '-nostdin', '-i', str(path), '-fps_mode', 'passthrough',
                           '-enc_time_base:v', 'demux', '-f', 'null', '-'],
                          capture_output=True, text=True, timeout=LIMIT, check=True).stderr
    return '\n'.join(line for line in text.splitlines()
                     if "Discarding stream metadata '" not in line or 'because the stream is being re-encoded' not in line
                     ).strip()


def sections_joined(clips, output, job=None, times=False):
    """Run the worker's join. clips are (source, start frame or None, end frame or None). Returns its messages."""
    trims = [{key: str(value) for key, value in (('start', start), ('end', end)) if value} for _, start, end in clips]
    job = {'sources': [str(clip[0]) for clip in clips], 'destination': str(output),
           'trims': [dict(trim, unit='seconds' if times else 'frames') for trim in trims], **(job or {})}
    with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
            patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure',
                                                               lambda stage, error: print(f'{stage}: {error}')), \
            patch('sys.stdout', new_callable=io.StringIO) as printed:
        try:
            worker.run_join_job(job)
        except SystemExit:
            raise AssertionError(printed.getvalue()[-3000:]) from None
    return printed.getvalue()


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class JoinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)

    def clips(self, name, containers=('.mp4', '.mov', '.mkv'), **options):
        """Two different pictures and sounds, the first also copied into each container."""
        base = self.folder / name
        base.mkdir()
        first, second = (make(base / f'{n}.mp4', n, **options) for n in range(2))
        return [clip if extension == '.mp4' else copy(clip, base / f'{clip.stem}{extension}')
                for clip, extension in ((first, containers[0]), (second, containers[1]), (first, containers[2]))]

    def check(self, output, clips, text, pixels='yuv420p', exact=True):
        """Compare the joined file with the chosen part of each source."""
        found = pictures(output, pixels)
        joined = worker.read_clip_packets(output)
        position, sound_position = 0, 0
        # FFmpeg shows the pictures of a file with the file's own start time taken off. The packet times of the sound are
        # raw, so the same start time is taken off them (#362, group G). On FFmpeg 9.0.x the joined file starts at zero,
        # on the FFmpeg route of 9.1 it starts 21 ms later, with the sound and the pictures moved together.
        start_time = Fraction(worker.probe(output)['format'].get('start_time') or 0)
        for number, (source, start, end) in enumerate(clips):
            table = worker.read_clip_packets(source)
            kinds = {track['index']: track['codec_type'] for track in worker.probe(source)['streams']}
            video = next(index for index, kind in kinds.items() if kind == 'video')
            shown = pictures(source, pixels)
            times = sorted(packet['pts'] for packet in table[video])
            first = (start or 1) - 1
            if not exact:
                first = max(i for i, t in enumerate(times) if i <= first
                            and next(p for p in table[video] if p['pts'] == t)['key'])
            last = len(shown)
            if end:
                _, until = worker.frame_range_times(table[video], None, worker.FrameNumber(end))
                kept, _, _ = worker.plan_clip_trim(table, video, None, until)
                last = max(i for i, t in enumerate(times) if t <= max(table[video][n]['pts'] for n in kept[video])) + 1
            wanted = shown[first:last]
            got = found[position:position + len(wanted)]
            self.assertEqual([digest for _, digest in got], [digest for _, digest in wanted],
                             f'pictures of section {number + 1}')
            for (at, _), (source_at, _) in zip(got, wanted):
                self.assertLess(abs((at - got[0][0]) - (source_at - wanted[0][0])), Fraction(3, 1000),
                                f'picture times of section {number + 1}')
            # The packet at the section's first picture places the sound.
            origin = got[0][0]
            for index, kind in kinds.items():
                if kind != 'audio':
                    continue
                track = table[index]
                frame = Fraction(1024, 48000)
                zero = times[first]
                after = times[last] if last < len(times) else None
                # A section from the clip's first picture keeps all the sound before it.
                within = [i for i, p in enumerate(track) if (not first or p['pts'] >= zero)
                          and (after is None or p['pts'] + p['duration'] / 2 < after)]
                if first and within[0]:
                    within.insert(0, within[0] - 1)
                written = joined[1][sound_position:sound_position + len(within)]
                self.assertEqual([p['hash'] for p in written], [track[i]['hash'] for i in within],
                                 f'sound packets of section {number + 1}')
                for packet, i in zip(written, within):
                    self.assertLess(abs((packet['pts'] - start_time - origin) - (track[i]['pts'] - zero)), Fraction(4, 1000),
                                    f'sound timing of section {number + 1}')
                self.assertGreaterEqual(zero + frame, track[within[0]]['pts'])
                sound_position += len(within)
            position += len(wanted)
        self.assertEqual(len(found), position, 'number of pictures')
        if any(track['codec_type'] == 'audio' for track in worker.probe(output)['streams']):
            self.assertEqual(len(joined[1]), sound_position, 'number of sound packets')
        # Nothing is hidden: every stored picture is decoded and shown.
        stored = run(FFPROBE, '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=flags', '-of',
                     'csv=p=0', output).decode().split()
        self.assertEqual(len(stored), len(found))
        self.assertFalse([flags for flags in stored if 'D' in flags])
        self.assertFalse(worker.picture_edits(output))
        self.assertEqual(decoding_complaints(output), '')

    def exact(self, text, count):
        self.assertEqual(text.count('the re-compressed pictures match the original pictures exactly'), count,
                         text[-3000:])
        self.assertNotIn('the exact start was checked and FAILED', text)
        self.assertNotIn('was checked and FAILED', text)

    def test_8_bit_and_10_bit_from_mp4_mov_and_mkv(self):
        for pixels in ('yuv420p', 'yuv420p10le'):
            with self.subTest(pixels=pixels):
                first, second, third = self.clips(pixels, pixels=pixels)
                chosen = [(first, 13, None), (second, 40, 83), (third, 62, 90)]
                output = self.folder / pixels / 'joined.mkv'
                text = sections_joined(chosen, output)
                self.exact(text, 3)
                self.check(output, chosen, text, pixels)

    def test_a_joined_file_can_be_joined_again(self):
        first, second, _ = self.clips('again', containers=('.mkv', '.mp4', '.mkv'))
        output = self.folder / 'again' / 'joined.mkv'
        self.exact(sections_joined([(first, 13, 70), (second, 38, None)], output), 2)
        # The new file's own track description still matches its sources.
        self.assertEqual(worker.join_track_signature(worker.join_probe(output)['streams'][0]),
                         worker.join_track_signature(worker.join_probe(first)['streams'][0]))
        # Whole, with an original; and cut inside the pictures that were re-compressed, and after them.
        again = self.folder / 'again' / 'twice.mkv'
        chosen = [(output, None, None), (first, None, None), (output, 5, 60), (second, 3, None), (output, 20, None)]
        text = sections_joined(chosen, again)
        self.exact(text, 3)
        self.check(again, chosen, text)

    def test_a_variable_frame_rate(self):
        base = self.folder / 'vfr'
        base.mkdir()
        first = make(base / '0.mp4', 0, uneven=True)
        second = copy(make(base / '1.mp4', 1, uneven=True), base / '1.mkv')
        times = [at for at, _ in pictures(first, 'yuv420p')]
        self.assertGreater(len({later - earlier for earlier, later in zip(times, times[1:])}), 1)
        chosen = [(first, 14, 70), (second, 33, None)]
        output = base / 'joined.mkv'
        text = sections_joined(chosen, output)
        self.exact(text, 2)
        self.check(output, chosen, text)

    def test_a_turned_and_mirrored_copy_keeps_its_orientation(self):
        base = self.folder / 'turned'
        base.mkdir()
        upright = make(base / '0.mp4', 0)
        for name, options in (('turned', ('-display_rotation', '90')),
                              ('mirrored', ('-display_rotation', '90', '-display_hflip'))):
            for extension in ('.mp4', '.mkv'):
                with self.subTest(name=name, source=extension):
                    source = copy(upright, base / f'{name}{extension}.mp4', before=options)
                    if extension == '.mkv':
                        source = copy(source, base / f'{name}-from.mkv')
                    wanted = worker.video_orientation(worker.probe(source)['streams'][0])
                    self.assertNotEqual(wanted, 'upright')
                    chosen = [(source, 13, None), (source, 5, 40), (source, 60, None)]
                    output = base / f'{name}{extension}-joined.mkv'
                    # One file may not be next to itself.
                    chosen = [chosen[0], (copy(source, base / f'{name}{extension}-b{source.suffix}'), 5, 40),
                              chosen[2]]
                    text = sections_joined(chosen, output)
                    self.exact(text, 3)
                    self.check(output, chosen, text)
                    self.assertEqual(worker.video_orientation(worker.probe(output)['streams'][0]), wanted)

    def test_keyframes_that_already_carry_their_setup_data(self):
        first, second, _ = self.clips('inband', containers=('.mkv', '.mkv', '.mkv'),
                                      extra=':repeat-headers=1:info=0')
        chosen = [(first, 40, None), (second, 13, 60)]
        output = self.folder / 'inband' / 'joined.mkv'
        text = sections_joined(chosen, output)
        self.exact(text, 2)
        self.check(output, chosen, text)

    def test_without_sound_and_a_single_section(self):
        base = self.folder / 'silent'
        base.mkdir()
        source = make(base / '0.mp4', 0, sound=False)
        chosen = [(source, 40, None)]
        output = base / 'one.mkv'
        text = sections_joined(chosen, output)
        self.exact(text, 1)
        self.check(output, chosen, text)

    def test_chapters_and_subtitles_follow_the_chosen_picture(self):
        base = self.folder / 'text'
        base.mkdir()
        sources = [media.add_text(make(base / f'{n}.mp4', n), base / f'{n}.mkv', cues=((2200, 2600, f'cue {n}'),),
                                  chapters=((0, 2000, f'first {n}'), (2000, 4000, f'second {n}')))
                   for n in range(2)]
        output = base / 'joined.mkv'
        text = sections_joined([(sources[0], 38, None), (sources[1], 13, None)], output)
        self.exact(text, 2)
        movie = worker.probe(output)
        self.assertEqual([track['codec_type'] for track in movie['streams']], ['video', 'audio', 'subtitle'])
        subtitles = worker.read_clip_packets(output)[2]
        # The first section starts at 1.48 s of its clip; the second at 0.48 s, after a first of 2.52 s.
        shown = [packet for packet in subtitles if packet['duration'] > Fraction(1, 10)]
        self.assertEqual(len(shown), 2)
        self.assertLess(abs(shown[0]['pts'] - Fraction('0.72')), Fraction(5, 1000))
        second = pictures(output, 'yuv420p')[63][0]
        self.assertLess(abs(shown[1]['pts'] - (second + Fraction('1.72'))), Fraction(5, 1000))
        titles = [(chapter['tags']['title'], float(chapter['start_time'])) for chapter in movie['chapters']]
        self.assertEqual([title for title, _ in titles], ['first 0', 'second 0', 'first 1', 'second 1'])
        for (_, at), wanted in zip(titles, (0, 0.52, float(second), float(second) + 1.52)):
            self.assertAlmostEqual(at, wanted, delta=0.05)

    def test_converted_sound_never_leaves_a_wrong_picture(self):
        # MKVToolNix does not append every join with converted sound packet for packet. Where it cannot, the join is
        # made again from the keyframes and says so; either way each picture is the source's.
        base = self.folder / 'converted'
        base.mkdir()
        other = make(base / '1.mp4', 1)
        first = base / '0.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', make(base / '0.mp4', 0), '-c:v', 'copy', '-c:a',
            'ac3', first)
        output = base / 'joined.mkv'
        text = sections_joined([(first, 13, None), (other, 13, None)], output, {'convertAudioTo': 0})
        again = 'The join with exact starts was checked and FAILED' in text
        start = 0 if again else 12
        wanted = pictures(first, 'yuv420p')[start:] + pictures(other, 'yuv420p')[start:]
        self.assertEqual([digest for _, digest in pictures(output, 'yuv420p')], [digest for _, digest in wanted])
        self.assertEqual(decoding_complaints(output), '')

    def test_sound_that_cannot_be_appended_starts_at_the_keyframe_at_once(self):
        base = self.folder / 'pcm'
        base.mkdir()
        clips = []
        for number in range(2):
            clips.append(base / f'{number}.mkv')
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', make(base / f'{number}.mp4', number), '-c:v',
                'copy', '-c:a', 'pcm_s16le', clips[-1])
        output = base / 'joined.mkv'
        text = sections_joined([(clips[0], None, None), (clips[1], 13, None)], output)
        self.assertIn('An exact start in MKV is not available because MKVToolNix cannot append the PCM sound in this '
                      'join, so it starts 12 frame(s) early, at keyframe 1.', text)
        self.assertNotIn('re-compressing', text)
        self.assertNotIn('Joining again', text)
        self.assertEqual(len(pictures(output, 'yuv420p')), 200)
        # The same where the join converts to PCM, which is only known once that is chosen.
        other = base / 'ac3.mkv'
        run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base / '1.mp4', '-c:v', 'copy', '-c:a', 'ac3', other)
        output = base / 'converted.mkv'
        text = sections_joined([(base / '0.mp4', None, None), (other, 13, None)], output, {'convertAudioTo': -1})
        self.assertIn('cannot append the PCM sound this join converts to', text)
        self.assertNotIn('re-compressing', text)

    def fallback(self, name, clips, patches=(), reason=None):
        """A join in which the second clip, started at frame 13, must start at its keyframe instead."""
        output = clips[0].parent / f'{name}.mkv'
        chosen = [(clips[0], None, None), (clips[1], 13, None)]
        for each in patches:
            each.start()
        try:
            text = sections_joined(chosen, output)
        finally:
            for each in reversed(patches):
                each.stop()
        self.assertNotIn('match the original pictures exactly', text) if reason is None else None
        self.check(output, chosen, text, exact=False)
        self.assertEqual(list(clips[0].parent.glob('.meedya-join-*')), [])
        return text

    def test_pictures_that_carry_data_keep_it_and_start_exactly(self):
        base = self.folder / 'carried'
        base.mkdir()
        # Timing hints and a picture hash on every picture.
        marked = []
        for number in range(2):
            marked.append(base / f'marked-{number}.mp4')
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
                f'testsrc2=s=320x180:r=25:d=4,hue=h={number * 67}', '-vf', 'format=yuv420p', '-c:v', 'libx265',
                '-x265-params',
                'log-level=none:keyint=25:min-keyint=25:scenecut=0:bframes=3:open-gop=1:hrd=1:vbv-maxrate=2000:'
                'vbv-bufsize=2000:hash=1', '-tag:v', 'hvc1', marked[-1])
        # HDR10: the mastering display and light levels sit on each keyframe.
        hdr = [make(base / f'hdr-{n}.mp4', n, 'yuv420p10le', extra=(
            ':colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:hdr10=1:repeat-headers=1:max-cll=1000,400:'
            'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')) for n in range(2)]
        # The mastering display and light levels are copied onto the new pictures (P12), so the start is exact.
        text = sections_joined([(hdr[0], None, None), (hdr[1], 13, None)], base / 'hdr.mkv')
        self.exact(text, 1)
        self.check(base / 'hdr.mkv', [(hdr[0], None, None), (hdr[1], 13, None)], text, 'yuv420p10le')
        forecast = worker.forecast_start(hdr[1], worker.join_probe(hdr[1]), Fraction('0.48'), None, '.mkv', False)
        self.assertEqual((forecast['method'], forecast['frames']), ('recompress', 13))
        # Timing hints and picture hashes describe only the old compressed pictures, so they do not stand in the way.
        output = base / 'hints.mkv'
        chosen = [(marked[0], None, None), (marked[1], 13, None)]
        self.exact(sections_joined(chosen, output), 1)
        self.check(output, chosen, '')

    def test_a_picture_that_is_not_identical_starts_at_the_keyframe(self):
        clips = self.clips('changed')[:2]
        real = lossless.reference_hashes

        def changed(*arguments):
            return ['0' * 32, *real(*arguments)[1:]]

        text = self.fallback('changed', clips, [patch.object(lossless, 'reference_hashes', changed)])
        self.assertIn('was checked and FAILED (The re-compressed pictures are not identical to the source), so it starts '
                      '12 frame(s) early', text)

    def test_a_section_that_fails_its_check_starts_at_the_keyframe(self):
        clips = self.clips('checked')[:2]
        text = self.fallback('checked', clips, [patch.object(exact_sections, '_check_pictures',
                                                             side_effect=ValueError('injected'))])
        self.assertIn('was checked and FAILED (injected)', text)

    def test_missing_tools_h264_and_an_early_end(self):
        clips = self.clips('tools')[:2]
        text = self.fallback('encoder', clips, [patch.object(worker, 'has_libx265', return_value=False)])
        self.assertIn('needs FFmpeg with the x265 encoder and MKVToolNix', text)
        output = clips[0].parent / 'early.mkv'
        text = sections_joined([(clips[0], None, None), (clips[1], 13, 20)], output)
        self.assertIn('ends before its next keyframe', text)
        h264 = [media.make_clip(clips[0].parent / f'h264-{n}.mp4', media.H264, n) for n in range(2)]
        text = sections_joined([(h264[0], None, None), (h264[1], 13, None)], clips[0].parent / 'h264.mkv')
        self.assertIn('a kind of H.264 that common players decode wrongly', text)
        self.assertNotIn('re-compressing', text)

    def test_a_failure_after_the_cut_makes_the_join_again(self):
        clips = self.clips('again-fails')[:2]
        for name, error in (('append_join_clips', RuntimeError('injected')), ('verify_join_output', OSError('injected')),
                            ('correct_join_timing', subprocess.CalledProcessError(2, 'mkvmerge'))):
            with self.subTest(failing=name):
                real, calls = getattr(worker, name), []

                def failing(*arguments, **named):
                    calls.append(arguments)
                    if len(calls) == 1:
                        raise error
                    return real(*arguments, **named)

                text = self.fallback(name, clips, [patch.object(worker, name, failing)], reason=str(error))
                self.assertIn('The join with exact starts was checked and FAILED', text)
                self.assertIn('Joining again with those sections starting at their keyframes', text)

    def test_misplaced_pictures_are_corrected_in_one_more_append(self):
        first, second, third = self.clips('shifted')
        real, asked = exact_sections.measure_join_offsets, []

        def measured(host, parts, output, movies):
            offsets = real(host, parts, output, movies)
            asked.append(offsets)
            return offsets

        # MKVToolNix is made to place the second clip's pictures a picture late, as it was seen to do.
        real_append, appended = worker.append_join_clips, []

        def append(sources, output, mkvmerge, movies, recorded=None, video_sync=None):
            appended.append(video_sync)
            sync = video_sync if video_sync else [0, 40, 0][:len(sources)]
            if video_sync:
                sync = [value + extra for value, extra in zip(video_sync, [0, 40, 0])]
            return real_append(sources, output, mkvmerge, movies, recorded, sync)

        chosen = [(first, 13, None), (second, 40, None), (third, 62, None)]
        output = self.folder / 'shifted' / 'joined.mkv'
        with patch.object(exact_sections, 'measure_join_offsets', measured), \
                patch.object(worker, 'append_join_clips', append):
            text = sections_joined(chosen, output)
        # A millisecond is Matroska's rounding, and is left alone.
        self.assertEqual([[value > 2 for value in offsets] for offsets in asked], [[False, True, False]])
        self.assertEqual(appended, [None, [0, -asked[0][1], 0]])
        self.assertIn('Correcting where the pictures sit against the sound', text)
        self.exact(text, 3)
        self.check(output, chosen, text)

    def test_other_formats_are_not_joined(self):
        # Transport streams are joined since P37 (they are copied into a temporary MKV first); an AVI is not.
        base = self.folder / 'ts'
        base.mkdir()
        source = copy(make(base / '0.mp4', 0), base / '0.avi')
        with self.assertRaisesRegex(AssertionError, 'Choose one or more MKV, MP4, M4V or MOV clips'):
            sections_joined([(source, 13, None)], base / 'joined.mkv')


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class StopTests(unittest.TestCase):
    """Stop while x265 is encoding: the encoder must end and nothing may be left (4.8)."""

    def test_stop_during_encoding_ends_the_encoder_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            source = folder / 'long.mp4'
            # One group of pictures, so that nearly all of it has to be encoded again.
            run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=25:d=12',
                '-vf', 'format=yuv420p', '-c:v', 'libx265', '-preset', 'ultrafast', '-x265-params',
                'log-level=none:keyint=290:min-keyint=290:scenecut=0', '-tag:v', 'hvc1', source)
            home = folder / 'home'
            out = folder / 'out'
            home.mkdir()
            out.mkdir()
            job = {'sources': [str(source)], 'destination': str(out / 'joined.mkv'),
                   'trims': [{'start': '2', 'unit': 'frames'}]}
            script = Path(worker.__file__)
            printed = folder / 'printed.txt'
            with printed.open('w') as log:
                process = subprocess.Popen([sys.executable, '-B', str(script), '--join', json.dumps(job)],
                                           stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, HOME=str(home)),
                                           start_new_session=True)
            try:
                encoder, deadline = None, time.monotonic() + LIMIT
                while encoder is None and time.monotonic() < deadline and process.poll() is None:
                    found = subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid), '-f', 'c:v libx265'],
                                           capture_output=True, text=True).stdout.split()
                    encoder = int(found[0]) if found else None
                    time.sleep(0.05)
                self.assertIsNotNone(encoder, printed.read_text()[-2000:])
                time.sleep(0.5)
                os.kill(process.pid, signal.SIGTERM)
                status = process.wait(timeout=60)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            self.assertEqual(status, 130, printed.read_text()[-2000:])
            self.assertIn('Stopped at your request. Nothing was saved.', printed.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(encoder, 0)
            self.assertEqual(subprocess.run(['/usr/bin/pgrep', '-g', str(process.pid)],
                                            capture_output=True).stdout, b'')
            self.assertEqual(list(out.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
