# The fixes for the independent review of #185 (#197). One test group per finding.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Real FFmpeg and MKVToolNix on small generated clips, in a temporary folder. Nothing is played."""
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds mkvmerge on PATH.
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# HTTPError is what a refused redirect raises.
import urllib.error
# Request builds the fake web request used in the redirect tests (no network is used).
import urllib.request
# patch swaps real objects for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Module under test: catalogue lookups and the redirect guard.
import library_metadata
# Worker module under test.
import remux_helper as worker
# Shared helper that joins clip sections and returns the worker's message or raises AssertionError.
from test_exact_sections import sections_joined

# True when FFmpeg, x264 and mkvmerge are all present; otherwise the media classes are skipped.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and bool(shutil.which('mkvmerge'))
# Chapter list (start ms, end ms, title) stored with a later chapter first.
OUT_OF_ORDER = [(3000, 4500, 'Two'), (1500, 3000, 'One'), (4500, 6000, 'Three')]
# Move every sound packet from 1 s on 0.1 s later: a hole of 100 ms inside the clip.
# FFmpeg setts expression: from 1 s on, move every sound timestamp 0.1 s later, opening a 100 ms gap.
HOLE = "setts=pts='if(gte(PTS,1/TB),PTS+0.1/TB,PTS)':dts='if(gte(DTS,1/TB),DTS+0.1/TB,DTS)'"
# FFmpeg setts expression: shift the whole sound 0.2 s later; a plain late start, not a hole.
LATE = "setts=pts='PTS+0.2/TB':dts='DTS+0.2/TB'"
# Chapters where 'First' and 'Second' both start at 2000 ms.
SAME_START = [(0, 2000, 'Zero'), (2000, 4000, 'First'), (2000, 6000, 'Second')]


# Protects review #197 chapter findings: joins and remuxes must refuse chapters that are stored out of order or start at
# the same time, rather than silently losing or reordering them, while good chapters still work. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class ChapterTests(unittest.TestCase):
    # Runs once for the class.
    @classmethod
    # Builds two base clips and three MKVs with different chapter layouts.
    def setUpClass(cls):
        # Scratch folder owner.
        folder = tempfile.TemporaryDirectory()
        # Delete afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Folder path.
        cls.folder = Path(folder.name)
        # Two 6-second base clips.
        cls.base = [media.make_clip(cls.folder / f'base{n}.mp4', media.H264, n, seconds=6) for n in range(2)]
        # MKV with chapters out of order.
        cls.unsorted = media.add_text(cls.base[0], cls.folder / 'unsorted.mkv', chapters=OUT_OF_ORDER)
        # MKV with two chapters starting together.
        cls.same = media.add_text(cls.base[0], cls.folder / 'same.mkv', chapters=SAME_START)
        # MKV with two proper chapters A and B.
        cls.good = media.add_text(cls.base[1], cls.folder / 'good.mkv',
                                  chapters=[(0, 3000, 'A'), (3000, 6000, 'B')])

    # Test helper. Joins whole clips to the extension, expects AssertionError, checks no output file, returns the message.
    def join_refused(self, clips, extension):
        # Unique output name.
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        # Refusal expected.
        with self.assertRaises(AssertionError) as caught:
            # Join each clip whole.
            sections_joined([(clip, None, None) for clip in clips], output)
        # No output saved.
        self.assertFalse(output.exists())
        # Hand back the message.
        return str(caught.exception)

    # Scenario: join the unsorted MKV with a good one to MKV, MP4 and MOV. Expectation: refused, naming 'unsorted.mkv' and
    # 'out of order'. A failure means chapters would be silently dropped or scrambled.
    def test_197_a_join_refuses_a_clip_whose_chapters_are_stored_out_of_order(self):
        # All three formats.
        for extension in ('mkv', 'mp4', 'mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Run the refused join.
                message = self.join_refused([self.unsorted, self.good], extension)
                # Names the file.
                self.assertIn('unsorted.mkv', message)
                # Names the problem.
                self.assertIn('out of order', message)

    # Scenario: join the good clip with the same-start clip to MKV and MP4. Expectation: refused, naming 'same.mkv' and
    # saying chapters would 'quietly lose'. A failure means chapters with equal start times are silently merged.
    def test_197_a_join_refuses_a_clip_with_two_chapters_at_the_same_time(self):
        # Two formats.
        for extension in ('mkv', 'mp4'):
            # Report separately.
            with self.subTest(extension=extension):
                # Run the refused join.
                message = self.join_refused([self.good, self.same], extension)
                # Names the file.
                self.assertIn('same.mkv', message)
                # Says why.
                self.assertIn('quietly lose', message)

    # Scenario: two MKVs with ordered chapters are joined to MP4. Expectation: 'Joined and verified 2 clip(s)'. A failure
    # means the new refusals also block good files.
    def test_197_chapters_in_order_still_join(self):
        # A second well-ordered MKV.
        other = media.add_text(self.base[0], self.folder / 'other.mkv', chapters=[(0, 2000, 'X'), (2000, 6000, 'Y')])
        # Output path.
        output = self.folder / 'fine.mp4'
        # Success message.
        self.assertIn('Joined and verified 2 clip(s)',
                      sections_joined([(self.good, None, None), (other, None, None)], output))

    # Scenario: switch off the up-front chapter check so the MKVToolNix route finds the problem. Expectation: still refused,
    # naming unsorted.mkv, without trying the FFmpeg route. A failure means the fallback could save a join whose chapters
    # were lost.
    def test_197_the_ffmpeg_fallback_does_not_publish_a_join_whose_chapters_mkvtoolnix_refused(self):
        # With the up-front check switched off, the MKVToolNix route finds the chapters lost; the FFmpeg route, which
        # would measure against FFmpeg's own short list, must not then save the join.
        # Stand-in for check_joinable_chapters that only reads chapters and never refuses.
        def unchecked(sources, movies=None):
            # Read the chapters of each source with the first available tool.
            return [worker.read_matroska_chapters(s, worker.matroska_chapter_tools()[0]) for s in sources]
        # Output path.
        output = self.folder / 'fallback.mkv'
        # Replace the check, and expect an AssertionError from the join.
        with patch.object(worker, 'check_joinable_chapters', unchecked), self.assertRaises(AssertionError) as caught:
            # Join the unsorted and good clips.
            sections_joined([(self.unsorted, None, None), (self.good, None, None)], output)
        # Nothing saved.
        self.assertFalse(output.exists())
        # Says which file.
        self.assertIn('unsorted.mkv', str(caught.exception))
        # The fallback route was not used.
        self.assertNotIn('Appending with FFmpeg', str(caught.exception))

    # Scenario: remux the same-start MKV to MP4 and MOV. Expectation: ValueError mentioning chapters starting together (or
    # 'stores 3 chapter'), no output and no leftover partial file. A failure means a half-written file or silent chapter loss.
    def test_197_remux_to_mp4_and_mov_refuses_chapters_that_start_together_before_writing(self):
        # Both formats.
        for extension in ('mp4', 'mov'):
            # Report separately.
            with self.subTest(extension=extension):
                # Output path.
                output = self.folder / f'same.{extension}'
                # Progress lines.
                seen = []
                # The remux must refuse with a matching message.
                with self.assertRaisesRegex(ValueError, 'start at the same time|stores 3 chapter'):
                    # Run it.
                    worker.remux(self.same, output, seen.append)
                # No output.
                self.assertFalse(output.exists())
                # No partial file either.
                self.assertFalse(any(self.folder.glob(f'*{output.name}*partial*')))

    # Scenario: make the video-compatibility check raise if reached. Expectation: ValueError 'out of order' arrives first.
    # A failure means the chapter check now runs after writing has started.
    def test_197_remux_checks_the_chapters_before_anything_is_written(self):
        # Every step that goes on to write is after check_native_video_compatibility.
        # Plant a tripwire at the first writing step.
        with patch.object(worker, 'check_native_video_compatibility', side_effect=AssertionError('went on')):
            # The chapter refusal must come first.
            with self.assertRaisesRegex(ValueError, 'out of order'):
                # Run it.
                worker.remux(self.unsorted, self.folder / 'early.mp4', lambda _: None)

    # Scenario: pretend MKVToolNix is missing and remux a chaptered MKV to MP4. Expectation: ValueError naming MKVToolNix and no
    # output. A failure means chapters are dropped without telling the user.
    def test_197_remux_refuses_mp4_when_mkvtoolnix_is_missing_and_the_mkv_has_chapters(self):
        # Make every tool lookup fail.
        with patch.object(worker, 'mkv_tool_path', lambda name: None):
            # Output path.
            output = self.folder / 'missing-tools.mp4'
            # Refusal expected.
            with self.assertRaisesRegex(ValueError, 'MKVToolNix'):
                # Run it.
                worker.remux(self.good, output, lambda _: None)
            # No output.
            self.assertFalse(output.exists())

    # Scenario: MKVToolNix missing, but the MKV has no chapters. Expectation: remux works. A failure means the tool is
    # required when it is not needed.
    def test_197_remux_without_chapters_does_not_need_mkvtoolnix(self):
        # MKV without chapters.
        plain = media.add_text(self.base[1], self.folder / 'plain.mkv')
        # Output path.
        output = self.folder / 'plain.mp4'
        # No tools available.
        with patch.object(worker, 'mkv_tool_path', lambda name: None):
            # Run it.
            worker.remux(plain, output, lambda _: None)
        # Success.
        self.assertTrue(output.exists())


# Protects review #197 S3: a gap inside compressed sound would slide later sound earlier in an MP4 or MOV join. Joins
# must refuse, MKV must not care, ordinary clips must still join. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264 and MKVToolNix are needed')
class SoundHoleTests(unittest.TestCase):
    """A hole inside a clip's compressed sound would slide later sound earlier in an MP4 or MOV join (#197 S3)."""
    # Runs once for the class.
    @classmethod
    # Creates the scratch folder and makes sure an MP2 sound recipe exists.
    def setUpClass(cls):
        # Scratch folder owner.
        folder = tempfile.TemporaryDirectory()
        # Delete afterwards.
        cls.addClassCleanup(folder.cleanup)
        # Folder path.
        cls.folder = Path(folder.name)
        # Register an mp2 encoding recipe if the fixture table lacks one.
        media.SOUND.setdefault('mp2', ('-c:a', 'mp2', '-b:a', '192k'))

    # Test helper. Makes a 3-second clip with the codec's sound, optionally with a timestamp bitstream filter `hole` applied to
    # the sound. Returns the path.
    def clip(self, name, codec, number=0, hole=None, ext='.mkv'):
        # Unbroken clip.
        whole = media.make_clip(self.folder / f'{name}-whole{ext}', media.H264, number, seconds=3, codec=codec)
        # No damage asked for.
        if not hole:
            # Return the unbroken clip.
            return whole
        # Damaged copy path.
        out = self.folder / f'{name}{ext}'
        # Stream-copy while applying the filter to audio.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', whole, '-map', '0', '-c', 'copy',
                  '-bsf:a', hole, out)
        # Return the damaged clip.
        return out

    # Test helper. Joins whole clips (or the given trims) to the extension; returns the output path and the worker message.
    def join(self, clips, extension, trims=None):
        # Unique output name.
        output = self.folder / f'out-{len(list(self.folder.iterdir()))}.{extension}'
        # Run the join.
        return output, sections_joined([(c, *(trims or (None, None))) for c in clips], output)

    # Scenario: for each sound codec the local FFmpeg can encode, join two holed clips to MP4 and MOV. Expectation: refused,
    # naming the file, and saying 'Choose MKV output' (or for MP2 in MP4 that MP4 cannot keep MP2, D-099). A failure means
    # the sound would shift against the picture.
    def test_197_a_hole_inside_a_clip_is_refused_in_mp4_and_mov_for_every_sound_format(self):
        # Each sound codec.
        for codec in ('ac3', 'eac3', 'mp3', 'mp2', 'dts', 'aac'):
            # Skip codecs this FFmpeg cannot encode (maps test name to encoder name).
            if not media.has_encoder({'ac3': 'ac3', 'eac3': 'eac3', 'mp3': 'libmp3lame', 'mp2': 'mp2',
                                      'dts': 'dca', 'aac': 'aac'}[codec]):
                # Record the skip with its reason (the other codecs still run), so the report shows which were not tried.
                with self.subTest(codec=codec):
                    # A skipped sub-test shows in the results with this reason.
                    self.skipTest(f'this FFmpeg has no encoder for {codec}')
                # Go on to the next codec.
                continue
            # Two holed clips.
            clips = [self.clip(f'{codec}{n}', codec, n, hole=HOLE) for n in range(2)]
            # Both formats.
            for extension in ('mp4', 'mov'):
                # Report separately.
                with self.subTest(codec=codec, extension=extension):
                    # Output path.
                    output = self.folder / f'refused-{codec}.{extension}'
                    # Refusal expected.
                    with self.assertRaises(AssertionError) as caught:
                        # Join.
                        sections_joined([(c, None, None) for c in clips], output)
                    # No output.
                    self.assertFalse(output.exists())
                    # MP2 in MP4 is a special case.
                    if codec == 'mp2' and extension == 'mp4':
                        # MP4 cannot hold MP2 at all, which is said first (D-099).
                        # The impossible format is named first.
                        self.assertIn('MP2 sound, which MP4 cannot keep', str(caught.exception))
                    # All other cases.
                    else:
                        # Advice to choose MKV.
                        self.assertIn('Choose MKV output', str(caught.exception))
                    # The file is named.
                    self.assertIn(f'{codec}0.mkv', str(caught.exception))

    # Scenario: the same holed AC-3 clips joined to MKV. Expectation: success message. A failure means MKV is wrongly refused.
    def test_197_a_hole_does_not_stop_an_mkv_join(self):
        # Holed clips.
        clips = [self.clip(f'mkvac3{n}', 'ac3', n, hole=HOLE) for n in range(2)]
        # Run the join.
        output, text = self.join(clips, 'mkv')
        # Success.
        self.assertIn('Joined and verified 2 clip(s)', text)

    # Scenario: phone-style AAC clips, mkvmerge-rewritten copies and clips with sound starting 0.2 s late, joined to MP4 and MOV.
    # Expectation: all join. A failure means the new refusal catches normal files.
    def test_197_ordinary_clips_still_join_to_mp4_and_mov(self):
        # Two AAC MP4 clips.
        phone = [self.clip(f'phone{n}', 'aac', n, ext='.mp4') for n in range(2)]
        # Collects remuxed copies.
        rewritten = []
        # One per phone clip.
        for n, source in enumerate(phone):
            # Output path.
            out = self.folder / f'rewritten{n}.mkv'
            # Rewrite the clip with mkvmerge, which changes how sound timestamps are stored.
            media.run('mkvmerge', '-q', '-o', out, source)
            # Keep it.
            rewritten.append(out)
        # Collects late-sound clips.
        late = []
        # Two clips.
        for n in range(2):
            # Output path.
            out = self.folder / f'late{n}.mkv'
            # Copy, delaying the sound start with the LATE filter.
            media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.clip(f'late{n}', 'aac', n),
                      '-map', '0', '-c', 'copy', '-bsf:a', LATE, out)
            # Keep it.
            late.append(out)
        # Three groups.
        for label, clips in (('phone', phone), ('mkvmerge', rewritten), ('late', late)):
            # Both formats.
            for extension in ('mp4', 'mov'):
                # Report separately.
                with self.subTest(clips=label, extension=extension):
                    # Success.
                    self.assertIn('Joined and verified 2 clip(s)', self.join(clips, extension)[1])


# Protects the catalogue-lookup redirect guard: a web redirect must stay on the same server and port, with no user name,
# so the secret Authorization header is never sent to another host. No network is used.
class CatalogRedirectTests(unittest.TestCase):
    # The address the fake request starts from.
    START = 'https://api.themoviedb.org/3/search'

    # Test helper. Builds a request carrying a fake bearer token and asks the redirect guard to handle a 302 to `target`;
    # returns the new request or raises HTTPError when refused.
    def follow(self, target):
        # Fake request with an Authorization header.
        request = urllib.request.Request(self.START, headers={'Authorization': 'Bearer secret'})  # noqa: S310
        # Ask the guard what to do about the redirect.
        return library_metadata.StayOnServer().redirect_request(request, None, 302, 'Found', {}, target)

    # Scenario: three tricky redirect targets that look like the right host but are not (backslash trick, user:pw@ prefix,
    # host@evil). Expectation: all refused. A failure means the token could be sent to another server.
    def test_197_a_redirect_with_a_user_name_or_a_backslash_before_an_at_sign_is_refused(self):
        # Each tricky target.
        for target in ('https://evil.example\\@api.themoviedb.org/x', 'https://user:pw@api.themoviedb.org/x',
                       'https://api.themoviedb.org@evil.example/x'):
            # Report each, and expect HTTPError.
            with self.subTest(target=target), self.assertRaises(urllib.error.HTTPError):
                # Attempt the redirect.
                self.follow(target)

    # Scenario: redirects to port 8443, a non-number port, the default port 443 and a different path. Expectation: the first
    # two are refused and the last two are followed unchanged. A failure means the guard is too strict or too loose.
    def test_197_a_redirect_to_another_port_is_refused_and_the_same_port_is_followed(self):
        # Refusal expected.
        with self.assertRaises(urllib.error.HTTPError):
            # Other port.
            self.follow('https://api.themoviedb.org:8443/x')
        # Refusal expected.
        with self.assertRaises(urllib.error.HTTPError):
            # Unparseable port.
            self.follow('https://api.themoviedb.org:notaport/x')
        # Explicit default port is followed.
        self.assertEqual(self.follow('https://api.themoviedb.org:443/x').full_url, 'https://api.themoviedb.org:443/x')
        # Same server, other path is followed.
        self.assertEqual(self.follow('https://api.themoviedb.org/other').full_url, 'https://api.themoviedb.org/other')


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
