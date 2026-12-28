# Tests for D-611: the fixes after the review of D-603 (trimmed remuxes, disc saves, joins that run out of room, track names, edit lists).
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits: run_native_job (a trim cuts first, then remuxes), run_disc_save_job, store_joined_deep_pcm and plan_deep_pcm are run on small
# generated clips with the FFmpeg on PATH. A missing encoder FAILS the test: nothing is skipped (D-499).
# Test framework: https://docs.python.org/3/library/unittest.html
"""Deep PCM after the review: trims, disc saves, a join that runs out of room, converted track names, edit lists, the 32-bit copy."""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import plain_copy  # noqa: E402
import remux_helper as worker  # noqa: E402
from test_deep_pcm_storage import make_movie, audio_tracks  # noqa: E402


# Run one remux job through the real runner with the Run Log out of the way. Returns (exit code, printed text).
def run_job(source, destination, **more):
    """The real job runner on `source`; the exit code is 0 for a saved file."""
    job = {'source': str(source), 'destination': str(destination), 'subtitles': True, 'aac': False, 'audio_changes': False, 'titles': [],
           'lossless_codecs': [], **more}
    text, code = io.StringIO(), 0
    with mock.patch.object(worker, 'start_run_log', return_value=(Path(tempfile.gettempdir()) / 'deep611-log', None)), \
            mock.patch.object(worker, 'close_run_log'), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        try:
            worker.run_native_job(job, batch=True)
        except SystemExit as error:
            code = error.code or 0
    return code, text.getvalue()


# The (codec, channels, layout) of each audio track of a file.
def kinds(path):
    """The sound tracks of `path` as (codec, channels, layout)."""
    return [(t['codec_name'], t['channels'], t.get('channel_layout')) for t in audio_tracks(path)]


class TrimmedDeepPcmTests(unittest.TestCase):
    """S1: a trimmed remux of 24-bit, 32-bit or float sound is saved, with either setting."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-trim-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)

    def trim(self, source, extension, setting):
        """Trim 1 s to 4 s of `source` into `extension`, with the setting; returns (code, log, destination)."""
        destination = self.base / f'out-{source.stem}-{setting}{extension}'
        if destination.exists():
            destination.unlink()
        code, log = run_job(source, destination, trim={'start': '1', 'end': '4'}, deep_pcm=setting)
        return code, log, destination

    def check_trim(self, codec, container, outputs, layout='stereo', channels=2, kind='sine'):
        """Every output with both settings is saved; 'compress' stores ALAC or FLAC, 'keep' leaves the PCM."""
        source = make_movie(self.base / f'src-{codec}-{channels}.{container}', codec, layout, channels, seconds=6, kind=kind)
        for extension in outputs:
            for setting in ('compress', 'keep'):
                code, log, destination = self.trim(source, extension, setting)
                self.assertEqual(code, 0, (codec, container, extension, setting, log[-1500:]))
                sound = kinds(destination)[0][0]
                if setting == 'keep':
                    self.assertTrue(sound.startswith('pcm'), (extension, sound))
                elif extension == '.mkv':
                    self.assertEqual(sound, 'flac', (extension, sound, log[-800:]))
                else:
                    # The cut for an MP4 or MOV keeps a hidden lead-in in an edit list, which only sound left as it is can carry (D-603):
                    # the sound stays PCM and the Run Log says why. Never a refusal (that was the fault).
                    self.assertTrue(sound == 'alac' or (sound.startswith('pcm') and 'kept uncompressed' in log), (extension, sound, log[-800:]))

    def test_mkv_24_bit_trims_to_every_output(self):
        self.check_trim('pcm_s24le', 'mkv', ('.mkv', '.mp4', '.mov'))

    def test_mov_24_bit_trims_to_every_output(self):
        self.check_trim('pcm_s24le', 'mov', ('.mp4', '.mov'))

    def test_float_trims(self):
        self.check_trim('pcm_f32le', 'mkv', ('.mkv', '.mp4'))
        self.check_trim('pcm_f32le', 'mov', ('.mp4',))

    def test_seven_one_mov_to_mp4_trims(self):
        self.check_trim('pcm_s24le', 'mov', ('.mp4',), '7.1', 8)

    def test_the_cut_step_leaves_the_sound_alone(self):
        """The nested cut is told to keep the sound, so it can never be compared with a converted track."""
        seen = []
        real = worker.run_join_job

        def spy(job, *a, **k):
            seen.append(job.get('deepPCM'))
            return real(job, *a, **k)
        source = make_movie(self.base / 'spy.mkv', 'pcm_s24le', seconds=6, kind='sine')
        with mock.patch.object(worker, 'run_join_job', spy):
            code, log, _ = self.trim(source, '.mp4', 'compress')
        self.assertEqual(code, 0, log[-1500:])
        self.assertEqual(seen, ['keep'])


class JoinKeepsFinishedPcmTests(unittest.TestCase):
    """M1: whatever goes wrong in the last storing step, the finished PCM join is kept and the Run Log says why."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-join-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.a = make_movie(cls.base / 'a.mov', 'pcm_s24le', seconds=2, kind='sine')
        cls.b = make_movie(cls.base / 'b.mov', 'pcm_s24le', seconds=2, kind='sine')

    def join_with(self, name, patcher):
        """Join the two clips into a MOV with `patcher` active; (exit code, log, destination)."""
        destination = self.base / name
        job = {'sources': [str(self.a), str(self.b)], 'destination': str(destination), 'trims': [{}, {}]}
        text, code = io.StringIO(), 0
        with mock.patch.object(worker, 'start_run_log', return_value=(self.base / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                patcher, contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            try:
                worker.run_join_job(job)
            except SystemExit as error:
                code = error.code or 0
        return code, text.getvalue(), destination

    def check_kept(self, name, patcher):
        code, log, destination = self.join_with(name, patcher)
        self.assertEqual(code, 0, log[-1500:])
        self.assertTrue(destination.exists(), 'the finished join is kept')
        self.assertTrue(kinds(destination)[0][0].startswith('pcm'), kinds(destination))
        self.assertIn('kept uncompressed', log)
        self.assertEqual([p.name for p in self.base.iterdir() if p.name.startswith(('stored-', '.meedya'))], [])

    def test_no_room_keeps_the_join(self):
        real = worker.require_room

        def short(folder, more, doing):
            if 'ALAC or FLAC' in doing:
                raise worker.NoRoom('Not enough free space left (injected).')
            return real(folder, more, doing)
        self.check_kept('noroom.mov', mock.patch.object(worker, 'require_room', short))

    def test_a_full_drive_keeps_the_join(self):
        real = worker.remux

        def full(*a, **k):
            if k.get('deep_pcm') == 'compress':
                raise OSError(28, 'No space left on device')
            return real(*a, **k)
        self.check_kept('full.mov', mock.patch.object(worker, 'remux', full))

    def test_a_failed_tool_keeps_the_join(self):
        real = worker.remux

        def broken(*a, **k):
            if k.get('deep_pcm') == 'compress':
                raise subprocess.CalledProcessError(1, 'ffmpeg')
            return real(*a, **k)
        self.check_kept('tool.mov', mock.patch.object(worker, 'remux', broken))


# The visible names of the sound tracks of a file: the title (or the MP4 name) tags, upper or lower case, as ffprobe shows them.
def visible_names(path):
    """[(codec, title or name tag or None)] for each sound track."""
    return [(t['codec_name'], next((v for k, v in t.get('tags', {}).items() if k.lower() in {'title', 'name'}), None)) for t in audio_tracks(path)]


class ConvertedTrackNameTests(unittest.TestCase):
    """M2: a converted track keeps the source's own name or has none; it never gets the handler name or a made-up label as its name."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-names-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)

    def test_an_untitled_mov_track_has_no_name_after_conversion(self):
        for layout, channels in (('stereo', 2), ('5.1', 6)):
            source = make_movie(self.base / f's{channels}.mov', 'pcm_s24le', layout, channels, seconds=2, kind='sine')
            self.assertEqual(visible_names(source), [('pcm_s24le', None)])
            for extension in ('.mkv', '.mp4', '.mov'):
                destination = self.base / f'o{channels}{extension}'
                code, log = run_job(source, destination, deep_pcm='compress')
                self.assertEqual(code, 0, log[-800:])
                self.assertEqual(visible_names(destination), [('flac' if extension == '.mkv' else 'alac', None)], (layout, extension))

    def test_a_title_the_source_has_is_kept_with_the_format_word_renamed(self):
        source = make_movie(self.base / 'titled.mkv', 'pcm_s24le', seconds=2, kind='sine')
        named = self.base / 'named.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-c', 'copy', '-metadata:s:a:0', 'title=Main LPCM mix', str(named)], check=True)
        destination = self.base / 'titled-out.mkv'
        code, log = run_job(named, destination, deep_pcm='compress')
        self.assertEqual(code, 0, log[-800:])
        self.assertEqual(visible_names(destination), [('flac', 'Main FLAC mix')])

    def test_an_untitled_five_one_mkv_join_has_no_made_up_name(self):
        a = make_movie(self.base / 'ja.mkv', 'pcm_s24le', '5.1', 6, seconds=2, kind='sine')
        b = make_movie(self.base / 'jb.mkv', 'pcm_s24le', '5.1', 6, seconds=2, kind='sine')
        destination = self.base / 'joined.mkv'
        job = {'sources': [str(a), str(b)], 'destination': str(destination), 'trims': [{}, {}]}
        text, code = io.StringIO(), 0
        with mock.patch.object(worker, 'start_run_log', return_value=(self.base / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            try:
                worker.run_join_job(job)
            except SystemExit as error:
                code = error.code or 0
        self.assertEqual(code, 0, text.getvalue()[-800:])
        self.assertEqual(visible_names(destination), [('flac', None)])


# Rewrite the last edit list of a MOV (the sound track's) with `change(bytearray, position of the first entry)`.
def edit_last_list(source, destination, change):
    """Copy `source` to `destination` with the sound's edit list changed."""
    shutil.copy(source, destination)
    data = bytearray(Path(destination).read_bytes())
    change(data, data.rindex(b'elst') + 8)
    Path(destination).write_bytes(bytes(data))
    return Path(destination)


class EditedSoundTests(unittest.TestCase):
    """M3: sound that an editor trimmed (start or end) stays PCM with a reason, and nothing hidden is lost."""

    @classmethod
    def setUpClass(cls):
        import struct
        cls.struct = struct
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-edit-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        cls.whole = make_movie(cls.base / 'whole.mov', 'pcm_s24le', seconds=6, kind='sine')

    def end_trimmed(self):
        pack, unpack = self.struct.pack, self.struct.unpack_from
        return edit_last_list(self.whole, self.base / 'end.mov', lambda d, at: d.__setitem__(slice(at + 4, at + 8), pack('>I', unpack('>I', d, at + 4)[0] // 2)))

    def start_trimmed(self):
        pack, unpack = self.struct.pack, self.struct.unpack_from
        return edit_last_list(self.whole, self.base / 'start.mov', lambda d, at: (
            d.__setitem__(slice(at + 8, at + 12), pack('>I', 24000)), d.__setitem__(slice(at + 4, at + 8), pack('>I', unpack('>I', d, at + 4)[0] - 500))))

    def test_an_untouched_file_is_not_blocked(self):
        track = [t for t in worker.probe(self.whole)['streams'] if t['codec_type'] == 'audio']
        self.assertFalse(worker.deep_pcm_edit_lists_block(self.whole, track))

    def test_a_start_or_end_trim_of_the_sound_alone_is_blocked(self):
        for make in (self.end_trimmed, self.start_trimmed):
            path = make()
            track = [t for t in worker.probe(path)['streams'] if t['codec_type'] == 'audio']
            self.assertTrue(worker.deep_pcm_edit_lists_block(path, track), path.name)

    def test_a_trimmed_file_keeps_its_pcm_and_says_why(self):
        for make in (self.end_trimmed, self.start_trimmed):
            path = make()
            for extension in ('.mp4', '.mov', '.mkv'):
                destination = self.base / f'e-{path.stem}{extension}'
                code, log = run_job(path, destination, deep_pcm='compress')
                self.assertEqual(code, 0, log[-800:])
                self.assertTrue(kinds(destination)[0][0].startswith('pcm'), (path.name, extension, kinds(destination)))
                self.assertIn('edit lists', log)

    def test_replacing_a_start_trimmed_original_keeps_its_pcm(self):
        path = self.start_trimmed()
        work = self.base / 'replace.mov'
        shutil.copy(path, work)
        trash = self.base / 'fake-trash'
        trash.mkdir(exist_ok=True)

        def fake_trash(original, revision):
            # A stand-in for the Trash: the original is moved into a folder of the test.
            moved = trash / f'{len(list(trash.iterdir()))}-{Path(original).name}'
            shutil.move(str(original), str(moved))
            return moved
        with mock.patch.object(worker, 'trash_original', fake_trash):
            code, log = run_job(work, work, deep_pcm='compress', overwrite=True)
        self.assertEqual(code, 0, log[-800:])
        self.assertTrue(kinds(work)[0][0].startswith('pcm'), kinds(work))
        # Nothing hidden is lost: the saved file's stored sound is as long as the original's.
        stored = lambda p: len(subprocess.run(['ffmpeg', '-v', 'error', '-ignore_editlist', '1', '-i', str(p), '-map', '0:a', '-c:a', 'pcm_s24le',
                                               '-f', 's24le', '-'], capture_output=True).stdout)
        self.assertEqual(stored(work), stored(next(trash.iterdir())))


class ThirtyTwoBitCompanionTests(unittest.TestCase):
    """M4: a 32-bit source with an ALAC copy ticked: the main track is the 24-bit one, and the exact 32-bit ALAC copy is still made."""

    def test_the_exact_copy_is_not_skipped_as_already_stored(self):
        base = Path(tempfile.mkdtemp(prefix='deep611-32-'))
        self.addCleanup(shutil.rmtree, base, True)
        source = make_movie(base / 's32.mov', 'pcm_s32le', seconds=2, kind='noise')
        for extension in ('.mp4', '.mov'):
            destination = base / f'o{extension}'
            code, log = run_job(source, destination, deep_pcm='compress', lossless_codecs=['alac'])
            self.assertEqual(code, 0, log[-800:])
            self.assertNotIn('already stored', log)
            self.assertEqual([t['codec_name'] for t in audio_tracks(destination)], ['alac', 'alac'], extension)
            self.assertEqual([t.get('bits_per_raw_sample') for t in audio_tracks(destination)], ['24', '32'], extension)


class DiscSaveDeepPcmTests(unittest.TestCase):
    """S2: a disc save follows the user's choice for 24-bit LPCM, also by way of a joined MKV (picture subtitles)."""

    @classmethod
    def setUpClass(cls):
        from disc_fixtures import bluray_maker
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-disc-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)
        real = subprocess.run

        def lpcm(command, *a, **k):
            # The fixture's disc sound (AC-3 in transport streams) is made as 24-bit Blu-ray LPCM instead.
            if isinstance(command, (list, tuple)) and 'mpegts' in command and 'ac3' in command:
                command = list(command)
                at = command.index('ac3')
                command[at] = 'pcm_bluray'
                if '-b:a' in command:
                    gone = command.index('-b:a')
                    del command[gone:gone + 2]
                command[at + 1:at + 1] = ['-sample_fmt', 's32']
            return real(command, *a, **k)
        with mock.patch('subprocess.run', lpcm):
            cls.disc = bluray_maker.build_bluray(str(cls.base / 'BD'), 1)

    def save(self, extension, pictures, **more):
        """Save the disc's first version as `extension`; (exit code, log, destination). `pictures` forces the joined-MKV route."""
        import disc_bluray
        version = disc_bluray.describe_disc(self.disc)['versions'][0]['id']
        destination = self.base / f'out-{pictures}-{more.get("deepPCM")}{extension}'
        if destination.exists():
            destination.unlink()
        job = {'source': {'type': 'folder', 'path': self.disc}, 'kind': 'disc', 'version': version, 'angle': 1,
               'destination': str(destination), 'acceptDetailLoss': True, **more}
        text, code = io.StringIO(), 0
        with mock.patch.object(worker, 'start_run_log', return_value=(self.base / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                contextlib.redirect_stdout(text), contextlib.redirect_stderr(text), \
                (mock.patch.object(worker, 'disc_has_picture_subtitles', return_value=True) if pictures else contextlib.nullcontext()):
            try:
                worker.run_disc_save_job(job)
            except SystemExit as error:
                code = error.code or 0
        return code, text.getvalue(), destination

    def test_the_job_passes_the_choice_to_each_step(self):
        """What the join step and the last step are told, for each route and setting. (The test disc's sound has a gap, so it is the
        steps' instructions that are checked here; the last step is run for real on a clean joined MKV below.)"""
        for pictures in (False, True):
            for setting, expected in (('compress', 'compress'), ('keep', 'keep'), (None, 'compress')):
                joins, finals = [], []
                real_join, real_finish = worker.run_join_job, worker.finish_disc_save_with_pictures

                def spy_join(job, *a, **k):
                    joins.append(job.get('deepPCM'))
                    return real_join(job, *a, **k)

                def spy_finish(*a, **k):
                    finals.append(k.get('deep_pcm'))
                    return real_finish(*a, **k)
                more = {} if setting is None else {'deepPCM': setting}
                with mock.patch.object(worker, 'run_join_job', spy_join), mock.patch.object(worker, 'finish_disc_save_with_pictures', spy_finish):
                    self.save('.mov', pictures, **more)
                self.assertEqual(joins, ['keep' if pictures else expected], (pictures, setting))
                self.assertEqual(finals, [expected] if pictures else [], (pictures, setting))

    def test_the_other_key_spelling_is_honoured_too(self):
        joins = []
        real_join = worker.run_join_job

        def spy_join(job, *a, **k):
            joins.append(job.get('deepPCM'))
            return real_join(job, *a, **k)
        with mock.patch.object(worker, 'run_join_job', spy_join):
            self.save('.mp4', False, deep_pcm='keep')
        self.assertEqual(joins, ['keep'])

    def test_the_last_step_converts_or_keeps_a_joined_24_bit_mkv_as_chosen(self):
        joined = make_movie(self.base / 'joined.mkv', 'pcm_s24le', seconds=2, kind='sine')
        for extension in ('.mp4', '.mov'):
            for setting, wanted in (('compress', 'alac'), ('keep', 'pcm_s24le')):
                stage = Path(tempfile.mkdtemp(prefix='stage-', dir=self.base))
                destination = self.base / f'final-{setting}{extension}'
                with mock.patch.object(worker, 'start_run_log', return_value=(self.base / 'log', None)), mock.patch.object(worker, 'close_run_log'), \
                        contextlib.redirect_stdout(io.StringIO()):
                    saved, _ = worker.finish_disc_save_with_pictures({}, joined, destination, stage, 'both', True, lambda text: None, deep_pcm=setting)
                self.assertEqual(kinds(saved)[0][0], wanted, (extension, setting))


class SmallerFixesTests(unittest.TestCase):
    """The smaller review points: wording, the rename line, the float peak, the join choice text."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix='deep611-small-'))
        cls.addClassCleanup(shutil.rmtree, cls.base, True)

    def test_quad_in_a_mov_points_to_mp4_not_round_in_a_circle(self):
        track = {'codec_name': 'pcm_s24le', 'channel_layout': 'quad', 'channels': 4, 'sample_rate': '48000', 'index': 1}
        form, reason = plain_copy.deep_pcm_form(track, '.mov', worker.FLAC_MP4_LAYOUTS)
        self.assertIsNone(form)
        self.assertIn('choose MP4', reason)
        self.assertNotIn('choose MKV', reason)

    def test_the_gap_reason_is_in_plain_words(self):
        source = make_movie(self.base / 'gap.mov', 'pcm_s24le', seconds=2, kind='sine')
        movie = worker.probe(source)
        log = []
        with mock.patch.object(worker, 'verify_contiguous_audio', side_effect=ValueError('Apple ALAC staging would change an audio gap or discontinuity.')):
            worker.plan_deep_pcm(source, movie, movie['streams'], '.mkv', 'compress', False, log.append)
        self.assertTrue(any('gap or jump' in line for line in log), log)
        self.assertFalse(any('Apple' in line for line in log), log)

    def test_float_just_above_full_scale_is_kept_as_it_is(self):
        path = self.base / 'hair.mov'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x120:r=25:d=2', '-f', 'lavfi', '-i',
                        "aevalsrc=exprs='if(lt(mod(t,0.01),0.005),1.00001,-0.5)':s=48000:d=2:c=mono", '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-c:a', 'pcm_f32le', str(path)], check=True, capture_output=True)
        movie = worker.probe(path)
        log = []
        forms = worker.plan_deep_pcm(path, movie, movie['streams'], '.mkv', 'compress', False, log.append)
        self.assertEqual(forms, {})
        self.assertTrue(any('above full scale' in line for line in log), log)

    def test_a_rename_and_a_filled_in_layout_are_said_in_the_run_log(self):
        source = make_movie(self.base / 'side.mov', 'pcm_s24le', '5.1(side)', 6, seconds=2, kind='sine')
        movie = worker.probe(source)
        log = []
        forms = worker.plan_deep_pcm(source, movie, movie['streams'], '.mp4', 'compress', False, log.append, protected=lambda track: False)
        self.assertEqual([form['layout'] for form in forms.values()], ['5.1'])
        self.assertTrue(any('5.1(side) → 5.1' in line for line in log), log)

    def test_the_join_choice_names_the_format_each_container_really_gives(self):
        seven = {'codec_name': 'pcm_s24le', 'channel_layout': '7.1', 'channels': 8, 'sample_rate': '48000'}
        stereo = {'codec_name': 'pcm_s24le', 'channel_layout': 'stereo', 'channels': 2, 'sample_rate': '48000'}
        plans = [[(None, seven)]]
        self.assertEqual(worker.join_stored_words(plans, '.mkv'), 'FLAC')
        self.assertEqual(worker.join_stored_words(plans, '.mp4'), 'FLAC')
        self.assertEqual(worker.join_stored_words(plans, '.mov'), 'uncompressed PCM')
        self.assertEqual(worker.join_stored_words([[(None, stereo)]], '.mov'), 'ALAC')
        self.assertEqual(worker.join_stored_words([[(None, stereo), (None, seven)]], '.mov'), 'ALAC or PCM')


if __name__ == '__main__':
    unittest.main()
