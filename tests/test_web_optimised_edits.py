"""Edits of an existing MP4 or MOV follow the web-optimised setting (D-122, #265): chapter saves, Metadata Save
Changes and title edits. Generated clips only; nothing is played and no app is launched."""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tests'))
import chapter_fixtures as fx  # noqa: E402
import chapter_saving as saving  # noqa: E402
import chapters  # noqa: E402
import media_fixtures as media  # noqa: E402
import mp4_edits  # noqa: E402
import remux_helper as worker  # noqa: E402
import web_optimised  # noqa: E402

library = worker.library
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and fx.HAVE_MKV
TAGS = 'com.apple.metadata:_kMDItemUserTags'


def fast(path):
    return library.movie_layout(path)['fast_start']


def frames(path):
    """FFmpeg's framemd5 of every stream, copied (packets, not decoded pictures)."""
    result = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:v', '-map', '0:a',
                             '-c', 'copy', '-f', 'framemd5', '-'], capture_output=True, text=True, check=True)
    return [line.rsplit(',', 1)[-1] for line in result.stdout.splitlines() if line and not line.startswith('#')]


def no_room():
    return patch.object(web_optimised.shutil, 'disk_usage', return_value=type('U', (), {'free': 5})())


@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class EditFollowsSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.count = 0
        base = media.make_clip(cls.root / 'base.mp4', media.H264, 0, seconds=3)
        cls.chaptered = fx.flat_mp4(cls.root, 'chaptered-tail.mp4', source=base)   # index at the end
        cls.plain = cls.root / 'plain-tail.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy', cls.plain)
        cls.front = cls.root / 'plain-front.mp4'
        mp4_edits.make_fast_start(cls.plain, cls.front, mp4_edits.RESERVE_VIDEO)
        cls.fragmented = cls.root / 'fragmented.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', base, '-c', 'copy',
                  '-movflags', 'frag_keyframe+empty_moov', cls.fragmented)

    def setUp(self):
        EditFollowsSettingTests.count += 1
        self.folder = self.root / f'case{self.count}'
        self.folder.mkdir()

    def copy(self, source):
        target = self.folder / source.name
        shutil.copyfile(source, target)
        return target

    def setting(self, value):
        return patch.dict(os.environ, {'MEEDYA_WEB_OPTIMISED': value})

    # Chapters ----------------------------------------------------------------------------------------------------
    def save_chapters(self, path):
        log = []
        saver = saving.Saver(self.folder)

        def add(document):
            held = document['editions'][0]['chapters']
            held.append(chapters.new_chapter((2000 + 100 * len(held)) * 1_000_000,
                                             [{'name': 'Added', 'language': 'en'}]))
        with patch.object(worker, 'progress', side_effect=log.append):
            saver.save(path, add)
        return log, saver

    def test_a_chapter_save_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        path = self.copy(self.chaptered)
        before = frames(path)
        self.assertFalse(fast(path))
        with self.setting('1'):
            self.save_chapters(path)
        self.assertTrue(fast(path))
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), mp4_edits.RESERVE_VIDEO)
        self.assertEqual(frames(path), before)
        self.assertEqual(len(saving.Saver(self.folder).read(path)[0]['editions'][0]['chapters']), 3)

    def test_a_chapter_save_keeps_the_tail_layout_when_the_setting_is_off(self):
        path = self.copy(self.chaptered)
        with self.setting('0'):
            self.save_chapters(path)
        self.assertFalse(fast(path))

    def test_a_chapter_save_keeps_a_fast_start_file_fast_start_without_a_second_rewrite(self):
        path = self.copy(self.chaptered)
        with self.setting('1'):
            self.save_chapters(path)
            with patch.object(mp4_edits, 'make_fast_start') as rewrite:
                self.save_chapters(path)
        rewrite.assert_not_called()
        self.assertTrue(fast(path))

    def test_a_chapter_save_with_no_room_keeps_the_layout_and_says_why(self):
        path = self.copy(self.chaptered)
        with self.setting('1'), no_room():
            log, _ = self.save_chapters(path)
        self.assertFalse(fast(path))
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)
        self.assertEqual(len(saving.Saver(self.folder).read(path)[0]['editions'][0]['chapters']), 3)

    def test_a_chapter_save_of_a_fragmented_file_is_still_refused_and_changes_nothing(self):
        path = self.copy(self.fragmented)
        before = path.read_bytes()
        with self.setting('1'), self.assertRaises(Exception):
            self.save_chapters(path)
        self.assertEqual(path.read_bytes(), before)

    def test_a_chapter_save_keeps_the_finder_tags(self):
        path = self.copy(self.chaptered)
        subprocess.run(['xattr', '-w', TAGS, 'bplist-tags', str(path)], check=True)
        with self.setting('1'):
            self.save_chapters(path)
        self.assertTrue(fast(path))
        value = subprocess.run(['xattr', '-p', TAGS, str(path)], capture_output=True, text=True, check=True)
        self.assertEqual(value.stdout.strip(), 'bplist-tags')

    # Metadata Save Changes ---------------------------------------------------------------------------------------
    def metadata_save(self, source):
        movie = worker.probe(source)
        record = library.from_embedded(source, lambda _: movie)
        document = worker.metadata_editor_document(source, movie, record)
        state = worker.track_editor_state(source, movie, document['tracks'])
        folder = self.folder / 'saved'
        folder.mkdir()
        edits = {'revision': document['revision'], 'destination': str(folder),
                 'fields': {'title': 'Edited title'}, 'tracks': {}}
        with patch.object(worker, 'confirm_completion'), patch('sys.stdout', new_callable=io.StringIO):
            worker.save_metadata_editor(source, record, document, edits, None, None, state)
        output, = folder.glob(f'*/{source.name}')
        self.assertEqual(worker.probe(output)['format']['tags']['title'], 'Edited title')
        return output

    def test_metadata_save_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        source = self.copy(self.plain)
        with self.setting('1'):
            output = self.metadata_save(source)
        self.assertTrue(fast(output))
        self.assertEqual(frames(output), frames(source))

    def test_metadata_save_keeps_the_tail_layout_when_the_setting_is_off(self):
        source = self.copy(self.plain)
        with self.setting('0'):
            self.assertFalse(fast(self.metadata_save(source)))

    def test_metadata_save_keeps_a_fast_start_file_fast_start(self):
        for value in ('1', '0'):
            with self.subTest(setting=value), self.setting(value):
                source = self.copy(self.front)
                self.assertTrue(fast(self.metadata_save(source)))
                shutil.rmtree(self.folder / 'saved')

    def test_metadata_save_with_no_room_keeps_the_layout_and_says_why(self):
        source = self.copy(self.plain)
        log = []
        with self.setting('1'), no_room(), patch.object(worker, 'progress', side_effect=log.append):
            output = self.metadata_save(source)
        self.assertFalse(fast(output))
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)

    # Title edits -------------------------------------------------------------------------------------------------
    def titles(self, path):
        return worker.edit_mp4_titles(path, worker.probe(path), worker.file_revision(path))

    def test_a_title_edit_makes_a_tail_index_file_fast_start_when_the_setting_is_on(self):
        path = self.copy(self.plain)
        before = frames(path)
        subprocess.run(['xattr', '-w', TAGS, 'bplist-tags', str(path)], check=True)
        with self.setting('1'):
            self.assertTrue(self.titles(path).startswith('Updated'))
        self.assertTrue(fast(path))
        self.assertEqual(frames(path), before)
        value = subprocess.run(['xattr', '-p', TAGS, str(path)], capture_output=True, text=True, check=True)
        self.assertEqual(value.stdout.strip(), 'bplist-tags')
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith('.')], [])

    def test_a_title_edit_keeps_the_tail_layout_when_the_setting_is_off(self):
        path = self.copy(self.plain)
        with self.setting('0'):
            self.assertTrue(self.titles(path).startswith('Updated'))
        self.assertFalse(fast(path))

    def test_a_title_edit_with_no_room_keeps_the_layout_and_the_original_is_not_damaged(self):
        path = self.copy(self.plain)
        log = []
        with self.setting('1'), no_room(), patch.object(worker, 'progress', side_effect=log.append):
            self.assertTrue(self.titles(path).startswith('Updated'))
        self.assertFalse(fast(path))
        self.assertTrue(any(line.startswith('Not web-optimised: needs ') for line in log), log)

    def test_a_title_edit_of_a_fast_start_file_leaves_it_fast_start(self):
        path = self.copy(self.front)
        with self.setting('1'):
            try:
                self.titles(path)
            except ValueError:
                pass   # no room in the index: the app does a full remux instead, the file is untouched
        self.assertTrue(fast(path))

    def test_the_media_of_a_title_edit_is_never_rewritten_in_the_only_copy(self):
        """The rewrite runs on the staged copy: the original is untouched until the swap."""
        path = self.copy(self.plain)
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        seen = []
        original = web_optimised.optimise

        def spy(target, *arguments, **keywords):
            seen.append((Path(target), hashlib.sha256(path.read_bytes()).hexdigest()))
            return original(target, *arguments, **keywords)
        with self.setting('1'), patch.object(worker.web_optimised, 'optimise', side_effect=spy):
            self.titles(path)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0][0], path)
        self.assertEqual(seen[0][1], before)


if __name__ == '__main__':
    unittest.main()
