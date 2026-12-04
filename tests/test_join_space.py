# A join's staging space: intermediate files are released once checked (#188, D-141), and the need is estimated stage
# by stage (#308, D-142).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg and MKVToolNix on generated clips. Nothing here reads a recording of the owner's.
HOME and TMPDIR must be scratch folders when this runs."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact_sections
import join_space
import media_fixtures as media
import remux_helper as worker
from test_exact_sections import READY, make, run, sections_joined


class Guard(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name).resolve()
        self.staging = self.folder / '.meedya-join-x'
        (self.staging / 'cut-0').mkdir(parents=True)
        self.source = self.folder / 'source.mkv'
        self.source.write_bytes(b'the only good copy')

    def test_a_staging_file_is_released(self):
        part = self.staging / 'cut-0' / 'part.mkv'
        part.write_bytes(b'part')
        self.assertTrue(join_space.release_staged(part, self.staging, [self.source]))
        self.assertFalse(part.exists())

    def test_a_source_is_never_removed(self):
        # A whole clip used from its start is staged as the source itself.
        self.assertFalse(join_space.release_staged(self.source, self.staging, [self.source]))
        self.assertFalse(join_space.release_staged(self.source, self.staging))
        # Not through a link, another name for it inside the staging folder, or a path that climbs out.
        link = self.staging / 'link.mkv'
        link.symlink_to(self.source)
        hard = self.staging / 'hard.mkv'
        os.link(self.source, hard)
        climbing = self.staging / 'cut-0' / '..' / '..' / 'source.mkv'
        for path in (link, hard, climbing):
            self.assertFalse(join_space.release_staged(path, self.staging, [self.source]), path)
        # A source that happens to lie inside the staging folder is kept as well.
        inside = self.staging / 'inside.mkv'
        inside.write_bytes(b'kept')
        self.assertFalse(join_space.release_staged(inside, self.staging, [inside]))
        self.assertEqual(self.source.read_bytes(), b'the only good copy')
        self.assertTrue(hard.exists() and link.is_symlink() and inside.exists())

    def test_nothing_but_a_file_is_removed(self):
        self.assertFalse(join_space.release_staged(self.staging / 'cut-0', self.staging))
        self.assertFalse(join_space.release_staged(self.staging / 'missing', self.staging))
        self.assertTrue((self.staging / 'cut-0').is_dir())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def with_chapters(clip, path):
    listing = path.with_suffix('.ffmeta')
    listing.write_text(';FFMETADATA1\n' + ''.join(
        f'[CHAPTER]\nTIMEBASE=1/1000\nSTART={start}\nEND={start + 2000}\ntitle={name}\n'
        for start, name in ((0, 'First'), (2000, 'Second'))), encoding='utf-8')
    run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', clip, '-f', 'ffmetadata', '-i', listing, '-map', '0',
        '-map_chapters', '1', '-c', 'copy', '-fflags', '+bitexact', path)
    return path


@unittest.skipUnless(READY, 'needs FFmpeg with x265, and MKVToolNix')
class Releases(unittest.TestCase):
    def test_intermediates_go_once_checked_and_sources_stay(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            first, second = (with_chapters(make(folder / f'{n}.mp4', n), folder / f'{n}.mkv') for n in (0, 1))
            before = {path: digest(path) for path in (first, second)}
            seen = []
            real_run, real_verify = worker.run, exact_sections.verify_section

            def noted(*args):
                last = Path(str(args[-1]))
                if any(str(a).endswith('parts/video.mkv') for a in args[:-1]) and last.parent.name.startswith('cut-'):
                    parts = last.parent / 'parts'
                    seen.append(('writing', (parts / 'tail.mkv').exists(), (parts / 'tail-setup' / 'tail.mkv').exists()))
                if str(args[-1]).endswith('with-chapters.mkv'):
                    seen.append(('rewrite', Path(str(args[-1])).parent.name))
                if '-f' in args and 'concat' in args:
                    seen.append(('concat',))
                return real_run(*args)

            def verified(host, source, movie, packets, planned, made):
                parts = made['parts']
                seen.append(('check', (parts / 'video.mkv').exists(), (parts / 'tail.mkv').exists(),
                             (parts / 'tail-setup' / 'tail.mkv').exists()))
                return real_verify(host, source, movie, packets, planned, made)

            appended = []
            real_append = worker.append_join_clips

            def appending(sources, output, *args, **kwargs):
                attempt = Path(output).parent
                appended.append(sorted(str(p.relative_to(attempt)) for p in attempt.glob('cut-*/*.mkv')))
                return real_append(sources, output, *args, **kwargs)

            with patch.object(worker, 'run', noted), patch.object(exact_sections, 'verify_section', verified), \
                    patch.object(worker, 'append_join_clips', appending):
                text = sections_joined([(first, None, None), (second, 33, None), (first, 1, 60)],
                                       folder / 'joined.mkv')
            self.assertIn('re-compressed pictures match', text)
            # The section was written with neither tail beside it, and checked without the joined video.
            self.assertIn(('writing', False, False), seen)
            self.assertIn(('check', False, False, False), seen)
            # No section was written a second time to give it its chapters.
            self.assertEqual([entry for entry in seen if entry[0] == 'rewrite' and entry[1].startswith('cut-')], [])
            # A cut section that was copied for MKVToolNix was gone before the append; the re-compressed one is there.
            self.assertEqual(appended[0], ['cut-1/1.mkv'])
            names = [chapter['tags']['title'] for chapter in worker.probe(folder / 'joined.mkv')['chapters']]
            self.assertEqual(names, ['First', 'Second'] * 3)
            self.assertEqual({path: digest(path) for path in before}, before)
            self.assertEqual(sorted(p.name for p in folder.glob('.meedya-*')), [])

    def test_ffmpeg_append_releases_its_own_copies_and_the_setup_copies(self):
        with tempfile.TemporaryDirectory() as held:
            folder = Path(held).resolve()
            first, second = (make(folder / f'{n}.mp4', n) for n in (0, 1))
            before = {path: digest(path) for path in (first, second)}
            real_append, real_verify = worker.append_join_clips, worker.verify_join_output
            held_files = []

            def append(sources, output, mkvmerge, *args, **kwargs):
                if mkvmerge:
                    raise RuntimeError('forced')
                return real_append(sources, output, mkvmerge, *args, **kwargs)

            def verify(sources, output, *args, **kwargs):
                attempt = Path(output).parent
                held_files.append(sorted(str(p.relative_to(attempt)) for p in attempt.rglob('*.mkv')))
                return real_verify(sources, output, *args, **kwargs)

            with patch.object(worker, 'append_join_clips', append), patch.object(worker, 'verify_join_output', verify):
                sections_joined([(first, None, None), (second, 26, None)], folder / 'joined.mkv')
            # Verification compares the joined file with the sections; no other copy is left beside them.
            self.assertEqual(held_files[0], ['cut-1/1.mkv', 'joined.mkv'])
            self.assertEqual({path: digest(path) for path in before}, before)


if __name__ == '__main__':
    unittest.main()
