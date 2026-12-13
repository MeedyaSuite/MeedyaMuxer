# Very short chapters in which every picture is blank are found by the worker (D-394).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Generated clips only (FFmpeg lavfi sources). The clip is 1.6 s of black, 5 s of colour bars, 5 s of black, then 5 s of bars."""
# Path builds file paths.
from pathlib import Path
# subprocess runs FFmpeg to make the clip.
import subprocess
# sys extends the import path.
import sys
# tempfile makes scratch folders.
import tempfile
# unittest is the test framework.
import unittest

# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# The tests folder holds the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Tool paths (ffmpeg, ffprobe).
import chapter_fixtures as fx
# The code under test.
import chapter_pictures as pictures
# The editor's worker job.
import chapter_files
# Shared media fixtures (FFMPEG path).
import media_fixtures as media

# The tool paths the picture code needs.
TOOLS = fx.TOOLS
# True only when both programs exist.
HAVE = bool(media.FFMPEG and TOOLS.get('ffprobe'))
# One second in nanoseconds.
S = 1_000_000_000


# A chapter dict with an id, a start and an end in seconds.
def chapter(uid, start, end):
    # Times are nanoseconds in the worker's chapters.
    return {'uid': uid, 'start': int(start * S), 'end': int(end * S), 'names': [{'name': f'Chapter {uid}', 'language': 'und'}],
            'children': [], 'hidden': False, 'enabled': True}


@unittest.skipUnless(HAVE, 'FFmpeg is needed')
class BlankChapters(unittest.TestCase):
    # Makes the clip once: 1.6 s black, 5 s bars, 5 s black, 5 s bars.
    @classmethod
    def setUpClass(cls):
        # The scratch folder.
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        # The clip's path.
        cls.clip = Path(holder.name) / 'blank.mp4'
        # The four parts, all 640 by 360 at 25 a second.
        parts = ['color=c=black:s=640x360:r=25:d=1.6', 'smptebars=s=640x360:r=25:d=5', 'color=c=black:s=640x360:r=25:d=5',
                 'smptebars=s=640x360:r=25:d=5']
        # One input for each part.
        inputs = [item for part in parts for item in ('-f', 'lavfi', '-i', part)]
        # Join them.
        graph = ''.join(f'[{n}:v]format=yuv420p,setsar=1[v{n}];' for n in range(4)) + '[v0][v1][v2][v3]concat=n=4:v=1[v]'
        # Run FFmpeg.
        done = subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', *inputs, '-filter_complex', graph, '-map', '[v]',
                               '-c:v', 'libx264', '-g', '25', '-pix_fmt', 'yuv420p', str(cls.clip)], capture_output=True)
        # A failure shows FFmpeg's message.
        if done.returncode:
            raise RuntimeError(done.stderr.decode(errors='replace'))
        # The chapters: short black, bars, long black, bars.
        cls.chapters = [chapter(1, 0, 1.6), chapter(2, 1.6, 6.6), chapter(3, 6.6, 11.6), chapter(4, 11.6, 16.6)]

    # The short black chapter is found; the long black one (over the limit) and the ones with pictures are not.
    def test_the_short_black_chapter_is_reported_and_the_long_one_is_not(self):
        # Limit 3 seconds: only the 1.6 s chapter is short enough.
        self.assertEqual(pictures.blank_chapter_ids(self.chapters, self.clip, TOOLS, 3), [1])
        # Limit 5 seconds: the 5 s black chapter is also within the limit, and the bars are never blank.
        self.assertEqual(pictures.blank_chapter_ids(self.chapters, self.clip, TOOLS, 5), [1, 3])
        # Limit 0 is off.
        self.assertEqual(pictures.blank_chapter_ids(self.chapters, self.clip, TOOLS, 0), [])

    # A chapter with some pictures that are not black is not reported, even when it starts in black.
    def test_a_chapter_with_some_non_black_picture_is_kept(self):
        # From 1.0 s (black until 1.6 s, then bars) to 3.0 s.
        mixed = [chapter(5, 1.0, 3.0), chapter(6, 3.0, 16.6)]
        self.assertEqual(pictures.blank_chapter_ids(mixed, self.clip, TOOLS, 5), [])

    # A chapter with sub-chapters, or with no id, is never reported.
    def test_chapters_that_cannot_be_judged_are_not_reported(self):
        # With sub-chapters.
        parent = chapter(1, 0, 1.6)
        parent['children'] = [chapter(9, 0, 1.0)]
        self.assertEqual(pictures.blank_chapter_ids([parent, chapter(2, 1.6, 6.6)], self.clip, TOOLS, 5), [])
        # With no id.
        self.assertEqual(pictures.blank_chapter_ids([chapter(0, 0, 1.6)], self.clip, TOOLS, 5), [])

    # The worker action returns the ids, changes nothing, and the limit comes from the job.
    def test_the_blank_chapters_action_returns_ids_and_leaves_the_document_alone(self):
        # The editor's document shape: one set with the four chapters.
        document = {'origin': 'mkv', 'editions': [{'uid': 1, 'chapters': [dict(item) for item in self.chapters]}]}
        # The job: file, tools, and the limit.
        job = {'document': document, 'action': 'blank-chapters', 'edition': 0, 'path': [], 'source': str(self.clip),
               'blankLimit': 3, 'tools': {'ffmpeg': TOOLS['ffmpeg'], 'ffprobe': TOOLS['ffprobe']}}
        # Run it.
        reply = chapter_files.modify_job(job)
        # The ids.
        self.assertEqual(reply['blankIds'], [1])
        # The chapters are as they were sent.
        self.assertEqual([c['uid'] for c in reply['document']['editions'][0]['chapters']], [1, 2, 3, 4])
        # Limit 0 finds nothing.
        job['blankLimit'] = 0
        self.assertEqual(chapter_files.modify_job(job)['blankIds'], [])


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the class above.
    unittest.main()
