"""Every MP4, M4A and MOV output path puts the index in front, by default, and leaves it alone when the setting is off
(D-116, #225, package F2). Generated clips only; nothing is played and no app is launched."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402
from test_exact_sections import sections_joined  # noqa: E402

library = worker.library
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))


def top(path):
    with open(path, 'rb') as file:
        return [item[0] for item in library.find_boxes(file, 0, file.seek(0, 2))]


def fast(path):
    return library.movie_layout(path)['fast_start']


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class FastStartPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.base = media.make_clip(cls.folder / 'base.mp4', media.H264, 0, seconds=3)
        cls.second = media.make_clip(cls.folder / 'second.mp4', media.H264, 1, seconds=3)
        cls.mkv = cls.folder / 'clip.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy', cls.mkv)
        cls.regional = cls.folder / 'gb.mkv'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-map', '0', '-c', 'copy',
                  '-metadata:s:a:0', 'language=eng', cls.regional)
        import subprocess
        subprocess.run(['mkvpropedit', str(cls.regional), '--edit', 'track:a1', '--set', 'language=en-GB'],
                       check=True, capture_output=True)
        # An MP4 whose index is at the end, as FFmpeg writes it without +faststart.
        cls.tail = cls.folder / 'tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', cls.base, '-c', 'copy', cls.tail)

    def setUp(self):
        self.number = getattr(FastStartPathTests, 'counter', 0) + 1
        FastStartPathTests.counter = self.number

    def out(self, name):
        FastStartPathTests.names = getattr(FastStartPathTests, 'names', 0) + 1
        return self.folder / f'{FastStartPathTests.names}-{name}'

    def setting(self, value):
        return patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': value})

    def assert_front_with_reserve(self, path, reserve=mp4_edits.RESERVE_VIDEO):
        kinds = top(path)
        self.assertLess(kinds.index(b'moov'), kinds.index(b'mdat'), kinds)
        self.assertEqual(kinds[kinds.index(b'moov') + 1], b'free', kinds)
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), reserve)

    def assert_same_samples(self, source, output):
        before, after = worker.packet_hashes(source), worker.packet_hashes(output)
        self.assertEqual(sorted(before.values()), sorted(after.values()))

    # Remux -------------------------------------------------------------------------------------------------------
    def test_remux_to_mp4_and_mov_is_web_optimised_with_a_reserve_by_default(self):
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output = self.out(f'remux{extension}')
                worker.remux(self.mkv, output, lambda _: None)
                self.assert_front_with_reserve(output)

    def test_remux_with_the_setting_off_runs_no_fast_start_step(self):
        with self.setting('0'), patch.object(mp4_edits, 'make_fast_start') as step:
            output = self.out('remux-off.mp4')
            worker.remux(self.mkv, output, lambda _: None)
        step.assert_not_called()
        self.assertFalse(fast(output))

    def test_remux_that_edits_the_index_afterwards_still_ends_web_optimised(self):
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output = self.out(f'regional{extension}')
                worker.remux(self.regional, output, lambda _: None)
                held = [value for track in library.mp4_track_properties(output).values()
                        for key, value in track['language_boxes'] if key == b'elng']
                self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])
                self.assert_front_with_reserve(output)

    def test_the_index_edits_still_work_with_the_setting_off(self):
        with self.setting('0'):
            output = self.out('regional-off.mov')
            worker.remux(self.regional, output, lambda _: None)
        held = [value for track in library.mp4_track_properties(output).values()
                for key, value in track['language_boxes'] if key == b'elng']
        self.assertEqual([v[4:].rstrip(b'\0') for v in held], [b'en-GB'])

    # Plain copy, audio export ------------------------------------------------------------------------------------
    def test_a_plain_copy_is_web_optimised_and_off_means_untouched(self):
        for extension in ('.mp4', '.mov'):
            with self.subTest(extension=extension):
                output = self.out(f'plain{extension}')
                worker.copy_plain(self.mkv, output, lambda _: None)
                self.assert_front_with_reserve(output)
                self.assert_same_samples(self.mkv, output)
        with self.setting('0'):
            output = self.out('plain-off.mp4')
            worker.copy_plain(self.mkv, output, lambda _: None)
        self.assertFalse(fast(output))

    def test_an_m4a_export_gets_the_smaller_reserve(self):
        output = self.out('audio.m4a')
        worker.export_audio(self.base, output, lambda _: None)
        self.assert_front_with_reserve(output, mp4_edits.RESERVE_SOUND)
        self.assertLess(mp4_edits.reserve_after_index(output), mp4_edits.RESERVE_VIDEO + 1)
        with self.setting('0'):
            off = self.out('audio-off.m4a')
            worker.export_audio(self.base, off, lambda _: None)
        self.assertFalse(fast(off))

    # Joins -------------------------------------------------------------------------------------------------------
    def test_mp4_and_mov_joins_are_web_optimised(self):
        for extension, copy_of in (('.mp4', self.base), ('.mov', None)):
            with self.subTest(extension=extension):
                clips = [self.base, self.second]
                if extension == '.mov':
                    clips = []
                    for number, clip in enumerate((self.base, self.second)):
                        target = self.out(f'join-in-{number}.mov')
                        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-c', 'copy', target)
                        clips.append(target)
                output = self.out(f'joined{extension}')
                sections_joined([(clip, None, None) for clip in clips], output)
                self.assert_front_with_reserve(output)

    # Library package and edits of an existing file ---------------------------------------------------------------
    def package(self, source, faststart):
        record = library.from_embedded(source, worker.probe)
        record['title'] = 'New title'
        folder = self.out('package')
        library.package(source, folder, record, worker.probe, faststart=faststart)
        return folder / source.name

    def test_a_library_package_follows_the_setting(self):
        packaged = self.package(self.tail, worker.layout_step())
        self.assert_front_with_reserve(packaged)
        with self.setting('0'):
            packaged = self.package(self.tail, worker.layout_step())
        self.assertFalse(fast(packaged))

    def metadata_save(self, source):
        movie = worker.probe(source)
        record = library.from_embedded(source, lambda _: movie)
        document = worker.metadata_editor_document(source, movie, record)
        state = worker.track_editor_state(source, movie, document['tracks'])
        folder = self.out('saved')
        folder.mkdir()
        edits = {'revision': document['revision'], 'destination': str(folder),
                 'fields': {'title': 'Edited title'}, 'tracks': {}}
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            worker.save_metadata_editor(source, record, document, edits, None, None, state)
        output, = folder.glob(f'*/{source.name}')
        self.assertEqual(worker.probe(output)['format']['tags']['title'], 'Edited title')
        return output

    def test_metadata_save_keeps_a_fast_start_file_fast_start_even_with_the_setting_off(self):
        source = self.out('edit-fast.mp4')
        mp4_edits.make_fast_start(self.tail, source, mp4_edits.RESERVE_VIDEO)
        for value in ('1', '0'):
            with self.subTest(setting=value), self.setting(value):
                self.assert_front_with_reserve(self.metadata_save(source))

    def test_metadata_save_leaves_a_tail_index_file_as_it_is_with_the_setting_off(self):
        # D-122 narrowed D-116: with the setting ON an edit makes the file fast start (tests/test_web_optimised_edits.py).
        source = self.out('edit-tail.mp4')
        shutil.copyfile(self.tail, source)
        self.assertFalse(fast(source))
        with self.setting('0'):
            self.assertFalse(fast(self.metadata_save(source)))

    def test_a_title_edit_with_the_setting_off_never_changes_the_layout(self):
        tail = self.out('title-tail.mp4')
        shutil.copyfile(self.tail, tail)
        with self.setting('0'):
            worker.edit_mp4_titles(tail, worker.probe(tail), worker.file_revision(tail))
        self.assertFalse(fast(tail))
        front = self.out('title-front.mp4')
        mp4_edits.make_fast_start(self.tail, front, mp4_edits.RESERVE_VIDEO)
        before = front.read_bytes()
        try:
            worker.edit_mp4_titles(front, worker.probe(front), worker.file_revision(front))
        except ValueError:
            # No room in the index: the file is untouched and the app does a full remux instead.
            self.assertEqual(front.read_bytes(), before)
        self.assertTrue(fast(front))

    # The step itself ---------------------------------------------------------------------------------------------
    def test_not_enough_room_keeps_the_file_and_says_why(self):
        target = self.out('room.mp4')
        shutil.copyfile(self.tail, target)
        said = []
        result = web_optimised.optimise(target, said.append, free_bytes=1000, setting=True)
        self.assertEqual(result, 'no room')
        self.assertFalse(fast(target))
        self.assertTrue(said and said[0].startswith('Not web-optimised: needs ') and 'free' in said[0], said)
        self.assertEqual(target.read_bytes(), self.tail.read_bytes())

    def test_a_file_that_cannot_be_rewritten_is_kept_and_the_job_does_not_fail(self):
        fragmented = self.out('fragmented.mp4')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c', 'copy',
                  '-movflags', 'frag_keyframe+empty_moov', fragmented)
        said = []
        self.assertEqual(web_optimised.optimise(fragmented, said.append, setting=True), 'kept')
        self.assertTrue(said[0].startswith('Not web-optimised:'), said)

    def test_an_already_web_optimised_file_is_not_rewritten(self):
        target = self.out('already.mp4')
        mp4_edits.make_fast_start(self.tail, target, mp4_edits.RESERVE_VIDEO)
        stamp = target.stat().st_mtime_ns
        self.assertEqual(web_optimised.optimise(target, setting=True), 'already')
        self.assertEqual(target.stat().st_mtime_ns, stamp)

    def test_no_hidden_file_is_left_beside_the_output(self):
        output = self.out('clean.mp4')
        worker.remux(self.mkv, output, lambda _: None)
        self.assertEqual([p.name for p in self.folder.glob('.*web-optimised*')], [])

    # MKV ---------------------------------------------------------------------------------------------------------
    def cues_named_by_the_seek_head(self, path):
        """A seek head lists the Cues (the first may point on to a second one, as after an in-place tag edit), and the
        Cues hold positions for the video track (track 1)."""
        if not shutil.which('mkvinfo'):
            self.skipTest('mkvinfo is not installed')
        text = media.run(shutil.which('mkvinfo'), '-a', path).decode()
        self.assertIn('Seek head', text.split('Segment information')[0])
        self.assertIn('(KaxCues)', text)
        self.assertRegex(text, r'Cue track: 1\b')
        return text

    def test_ffmpeg_written_mkv_has_a_seek_head_naming_the_cues_and_cues_for_the_video(self):
        output = self.out('remux.mkv')
        worker.remux(self.mkv, output, lambda _: None)
        self.cues_named_by_the_seek_head(output)

    def test_a_join_written_by_mkvmerge_has_a_seek_head_naming_the_cues(self):
        output = self.out('joined.mkv')
        other = self.out('other.mkv')
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.second, '-map', '0', '-c', 'copy', other)
        sections_joined([(self.mkv, None, None), (other, None, None)], output)
        self.cues_named_by_the_seek_head(output)

    # Apple copy --------------------------------------------------------------------------------------------------
    def test_the_apple_copy_is_web_optimised(self):
        helper = ROOT / 'build' / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'AppleAudioCopy'
        if not helper.exists():
            self.skipTest('the Swift helper is not built')
        output = self.out('apple.mov')
        with patch.object(worker, 'apple_audio_copy', return_value=str(helper)):
            worker.copy_spatial_movie(self.base, output, lambda _: None)
        self.assert_front_with_reserve(output)


if __name__ == '__main__':
    unittest.main()
