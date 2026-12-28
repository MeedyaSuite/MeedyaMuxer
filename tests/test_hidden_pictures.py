# Check that files which hide pictures are kept, refused or left alone as they should be.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: an MP4 or MOV file can store pictures that its edit list (the edts/elst boxes)
# tells players not to show, for example the lead-in left by QuickTime Player's Trim. These are "hidden
# pictures". MKV has no such list, so copying such a file to MKV would suddenly show them. MeedyaMuxer
# (src/engine/mp4_edits.py and the worker in src/engine/remux_helper.py) therefore keeps the edit list when writing MP4/MOV
# and refuses MKV or joins that would change what plays. Sound that plays several stretches ("uneven"
# sound) and open-GOP cuts (pictures that nothing can decode) get the same careful treatment. Every file here
# is generated at test time; the tests are slow because they run real FFmpeg, MKVToolNix and Apple's
# AVFoundation (through small Swift helpers).

"""docs/plans/hidden-pictures.md, package P09b (#151, D-067, D-068). All media is generated; nothing is played.

"Shown" pictures are those a decoder presents: FFmpeg's, and AVFoundation's where swiftc is there.
"""
# Standard-library imports: output capture, exact fractions, in-memory text, environment, paths, file copy,
# binary packing, subprocesses, temp folders, unittest and mock.patch.
import contextlib
# Exact fractions for clock arithmetic without rounding.
from fractions import Fraction
# In-memory text buffers to capture printed output.
import io
# os.environ carries the helper path override.
import os
# Object-style file paths.
from pathlib import Path
# File copying and tool lookup.
import shutil
# Packs numbers into MP4 byte layout.
import struct
# Runs the Swift trim program and the compiler.
import subprocess
# sys.path and sys.stdout.
import sys
# Scratch folders deleted afterwards.
import tempfile
# Python's built-in test framework.
import unittest
# patch swaps a function for the length of one with-block.
from unittest.mock import patch

# Make this tests/ folder and the project's src/ folder importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Make the project's src/ folder importable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# apple_check = AVFoundation-based decoder check; library = MP4 box reader/writer; media = FFmpeg test
# media generator; mp4_edits = module under test (edit-list reader); worker = the remux/join pipeline.
import apple_check
# MP4 box reading and writing helpers.
import library_metadata as library
# Builds generated test clips with FFmpeg.
import media_fixtures as media
# The edit-list reader under test.
import mp4_edits
# The remux and join pipeline.
import remux_helper as worker

# A passthrough export of one stretch, which is what QuickTime Player's and Photos' Trim write.
# (A Swift program compiled by the tests. It must stay free of added comments because it is a string.)
TRIM = '''import AVFoundation
@main struct Trim { static func main() async {
    let a = CommandLine.arguments
    let asset = AVURLAsset(url: URL(fileURLWithPath: a[1]))
    guard let session = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetPassthrough) else { exit(1) }
    if a.count > 3 {
        session.timeRange = CMTimeRange(start: CMTime(seconds: Double(a[3])!, preferredTimescale: 600),
                                        end: CMTime(seconds: Double(a[4])!, preferredTimescale: 600))
    }
    do { try await session.export(to: URL(fileURLWithPath: a[2]), as: a[2].hasSuffix("mov") ? .mov : .mp4) }
    catch { exit(1) }
} }
'''


# Helper: calls function(*arguments, **named) with anything it prints thrown away, and returns its result.
def quietly(function, *arguments, **named):
    # redirect_stdout sends print() output to a throw-away in-memory buffer.
    with contextlib.redirect_stdout(io.StringIO()):
        # Run it with its output discarded and give back its result.
        return function(*arguments, **named)


# Helper: returns (number of hidden pictures, number of edit stretches) for the first video track.
def video(path):
    """(hidden, stretches) of the first video track."""
    # hidden_pictures returns one record per track; [0] is the first video track.
    track = mp4_edits.hidden_pictures(path)[0]
    # Count of hidden pictures and of edit stretches.
    return track['hidden'], track['stretches']


# Helper: lists the pictures FFmpeg shows as (time column, last column) pairs from its framemd5 output.
def shown(path):
    """The pictures FFmpeg presents, with their times."""
    # framemd5 prints one line per decoded picture with its timestamp and hash; '-fps_mode passthrough'
    # stops FFmpeg duplicating or dropping pictures to hold a frame rate.
    text = media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:v:0', '-fps_mode', 'passthrough',
                     '-f', 'framemd5', '-').decode()
    # Skip blank lines and '#' header lines; field 2 is the presentation time, the last field the md5.
    return [(line.split(',')[2].strip(), line.split(',')[-1].strip()) for line in text.splitlines()
            if line and not line.startswith('#')]


# Helper: returns the md5 of the first sound track as FFmpeg decodes it.
def heard(path):
    # Decode the first sound track and hash it with md5.
    return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-f', 'md5', '-')


# Protects the main hidden-pictures rules for MP4/MOV: counting what an edit list hides, keeping it hidden
# through remux, copy, replace and tag writes, refusing MKV and joins that would reveal it, and not
# raising false alarms for ordinary files. A regression could make hidden lead-ins appear in output files
# or reject harmless files. Skipped unless FFmpeg with x264/x265, MKVToolNix and swiftc are present.
@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
# Test class: hidden pictures.
class HiddenPictureTests(unittest.TestCase):
    # Generates every fixture once: the Trim program, joined files with hidden lead-ins, trimmed files and
    # a family of ordinary files. This is slow, so it runs once per class.
    @classmethod
    def setUpClass(cls):
        # Temp folder deleted when the class finishes.
        folder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Resolve symlinks so path comparisons are stable (macOS /var is a link to /private/var).
        cls.folder = folder = Path(folder.name).resolve()
        # Write the Swift trim program's source and compile it into a binary named trim.
        source = folder / 'Trim.swift'
        # Write the Swift source.
        source.write_text(TRIM)
        # Path of the compiled trim program.
        cls.trim = folder / 'trim'
        # Compile with swiftc, using a private module cache.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(folder / 'cache'), str(source), '-o', str(cls.trim)), check=True, capture_output=True)
        # A and Ah: the app's own joins with a hidden lead-in in the second and third sections.
        # hiding = files that hide pictures, keyed by a short name; plain = reserved for ordinary files.
        cls.hiding, cls.plain = {}, {}
        # One join for H.264 (MP4) and one for HEVC (MOV).
        for kind, extension, name in ((media.H264, '.mp4', 'A'), (media.HEVC, '.mov', 'Ah')):
            # Three short clips of the codec, made with bursts and no B-frames so picture counts are predictable.
            clips = [media.make_clip(folder / f'{name}-{n}.mp4', kind, n, bursts=True, b_frames=0) for n in range(3)]
            # Frame rate of this kind of clip.
            rate = media.KINDS[kind][0]
            # Start trim time in seconds: just over one second plus 11 frames' worth, as a string for the job.
            start = str(float(Fraction(round(rate) + 11) / rate))
            # Output path of this joined fixture.
            cls.hiding[name] = folder / f'{name}{extension}'
            # Join the clips, trimming the 2nd and 3rd from `start` to 3 s (the first is not trimmed); keep the
            # text the join printed.
            text = cls.join(clips, cls.hiding[name], [{}] + [{'start': start, 'end': '3'}] * 2)[0]
            # Remember the printed text for the message tests.
            cls.said = text
        # Source clips for the other cases: H.264 without and with B-frames, and HEVC with B-frames.
        no_b = media.make_clip(folder / 'nob.mp4', media.H264, 3, bursts=True, b_frames=0)
        # Clip with B-frames.
        with_b = media.make_clip(folder / 'withb.mp4', media.H264, 4, bursts=True)
        # HEVC clip with B-frames.
        hevc_b = media.make_clip(folder / 'hevcb.mov', media.HEVC, 5, bursts=True)
        # The three plain sources.
        cls.ordinary = [no_b, with_b, hevc_b]
        # B: trimmed with FFmpeg. C: trimmed as QuickTime Player does. D: both again from video with B-frames.
        for name, clip in (('B', no_b), ('Db', with_b), ('Dh', hevc_b)):
            # -ss 1.4 before -i starts at 1.4 s without re-encoding (-c copy), so the first picture before the
            # next keyframe is hidden by an edit list.
            cls.hiding[name] = cls.ffmpeg(f'{name}{clip.suffix}', '-ss', '1.4', '-i', clip, '-c', 'copy')
        # Fixtures trimmed by Apple's code.
        for name, clip, extension in (('C', no_b, '.mov'), ('Cm', no_b, '.mp4'), ('Dc', with_b, '.mov'),
                                      ('Dm', hevc_b, '.mp4')):
            # Output path of this joined fixture.
            cls.hiding[name] = folder / f'{name}{extension}'
            # Trim 1.4 s to 3.6 s with the AVFoundation program (what QuickTime Player's Trim does).
            subprocess.run((str(cls.trim), str(clip), str(cls.hiding[name]), '1.4', '3.6'), check=True, timeout=120)
        # Ordinary files whose edit lists hide nothing.
        cls.ordinary_more = cls.make_ordinary(with_b)
        # Compile the app's AppleAudioCopy helper once for the tests of the macOS copy path.
        cls.apple_copy = folder / 'AppleAudioCopy'
        # Compile with swiftc, using a private module cache.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(folder / 'cache'), str(Path(worker.__file__).resolve().parent.parent / 'apple' / 'AppleAudioCopy.swift'),
                        '-o', str(cls.apple_copy)), check=True, capture_output=True)

    # Helper: runs FFmpeg with the given arguments and writes `name` in the class folder; '-fflags +bitexact'
    # keeps output bytes repeatable (no version text). Returns the output path.
    @classmethod
    def ffmpeg(cls, name, *arguments):
        # Output path.
        output = cls.folder / name
        # Run FFmpeg.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *arguments, '-fflags', '+bitexact', output)
        # Give back the path.
        return output

    # Helper: builds files whose edit lists only start or delay their tracks, as ordinary writers leave
    # them (negative composition offsets, other clocks, delayed starts, fragments, 3GP, M4V, sound or video
    # starting late, and plain Apple exports). None of these should count as hiding pictures.
    @classmethod
    def make_ordinary(cls, clip):
        """Files whose edit lists only start or delay their tracks, as ordinary writers leave them."""
        # Each row: output name, arguments before -i, arguments after the input.
        made = [cls.ffmpeg(f'ordinary-{name}', *before, '-i', clip, *after) for name, before, after in (
            ('negative.mp4', (), ('-c', 'copy', '-movflags', 'negative_cts_offsets')),
            ('scale600.mov', (), ('-c', 'copy', '-movie_timescale', '600')),
            ('later.mov', (), ('-c', 'copy', '-output_ts_offset', '2')),
            ('shorter.mp4', (), ('-c', 'copy', '-t', '2.5')),
            ('keyframe.mp4', ('-ss', '1'), ('-c', 'copy')),
            ('fragments.mp4', (), ('-c', 'copy', '-movflags', 'frag_keyframe+empty_moov')),
            ('delayed.mp4', (), ('-c', 'copy', '-movflags', 'frag_keyframe+empty_moov+delay_moov')),
            ('phone.3gp', (), ('-c', 'copy')),
            ('plain.m4v', (), ('-c', 'copy', '-f', 'mp4')))]
        # Two files where one track starts 0.5 s late: sound late, then video late.
        for name, delayed in (('sound-late.mp4', 1), ('video-late.mp4', 0)):
            # Two copies of the input; the delayed one gets -itsoffset (shifts its timestamps by 0.5 s).
            inputs = [('-i', clip), ('-i', clip)]
            # Delay this input by half a second.
            inputs[delayed] = ('-itsoffset', '0.5', '-i', clip)
            # Take video from input 0 and sound from input 1.
            made.append(cls.ffmpeg(f'ordinary-{name}', *inputs[0], *inputs[1], '-map', '0:v', '-map', '1:a',
                                   '-c', 'copy'))
        # Whole-file passthrough exports by Apple's code (no trim times given) of the clip and the last made file.
        for source in (clip, made[-1]):
            # Output path of the plain export.
            whole = cls.folder / f'apple-{source.stem}.mov'
            # Export with Apple's passthrough code.
            subprocess.run((str(cls.trim), str(source), str(whole)), check=True, timeout=120)
            # Add it to the ordinary set.
            made.append(whole)
        # Give back all ordinary files.
        return made

    # Helper: runs a join job like the app does and returns (printed text, failure message or None).
    # fails=True means the join is expected to be refused; otherwise a failure raises AssertionError.
    @classmethod
    def join(cls, clips, output, trims=None, fails=False):
        """Run a join. Returns what was printed and why it failed."""
        # Job description as the app gives it; acceptDetailLoss says the user accepts losing small details.
        job = {'sources': list(map(str, clips)), 'destination': str(output), 'acceptDetailLoss': True}
        # Optional per-clip trims.
        if trims:
            # Per-clip start and end times.
            job['trims'] = trims
        # Replace the run log, log closer and failure reporter, and capture stdout (backslash lines continue the with).
        with patch.object(worker, 'start_run_log', return_value=(cls.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed, \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                # Run the real join job.
                worker.run_join_job(job)
            # The worker ends failed jobs with SystemExit.
            except SystemExit:
                # The worker ends failed jobs with SystemExit; only re-raise if success was expected.
                if not fails:
                    # Unexpected failure: show what was printed.
                    raise AssertionError(printed.getvalue()[-3000:] + str(failed.call_args))
        # The output exists exactly when the join was expected to succeed.
        assert output.exists() != fails, printed.getvalue()[-3000:]
        # Give back the printed text and the failure message.
        return printed.getvalue(), str(failed.call_args.args[1]) if failed.call_args else None

    # Helper: remuxes source into a new file in the class folder (output text discarded); returns its path.
    def remux(self, source, name, **options):
        # Output path.
        output = self.folder / name
        # Run the remux with output discarded.
        quietly(worker.remux, source, output, lambda _: None, **options)
        # Give back the path.
        return output

    # Helper assertion: the conversion must be refused with a RuntimeError naming the source file and the
    # given words, leave no output, and leave no leftover work files (names starting '.meedya-').
    def refused(self, source, name, words, copy=False, **options):
        # The conversion must be refused.
        with self.assertRaises(RuntimeError) as caught:
            # Run the copy or remux.
            quietly(worker.copy_plain if copy else worker.remux, source, self.folder / name, lambda _: None, **options)
        # The message must name the file and contain each expected phrase.
        for word in (source.name, *words):
            # The message must contain this phrase.
            self.assertIn(word, str(caught.exception))
        # No output file, and no temporary work files left behind.
        self.assertFalse((self.folder / name).exists())
        # No temporary work files remain.
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])

    # Helper assertion: the output plays the same pictures and sound as the source to FFmpeg and (if apple)
    # to AVFoundation, with picture hashes equal and times within half a millisecond.
    def same_to_players(self, source, output, apple=True):
        # Same pictures at the same times to FFmpeg.
        self.assertEqual(shown(output), shown(source))
        # Same sound to FFmpeg.
        self.assertEqual(heard(output), heard(source))
        # Also compare with Apple's decoder when asked.
        if apple:
            # decode()[0] is the list of pictures as (time, picture hash) pairs.
            before, after = (apple_check.decode(path)[0] for path in (source, output))
            # Same picture hashes in the same order.
            self.assertEqual([picture[1] for picture in after], [picture[1] for picture in before])
            # Compare the times pair by pair.
            for old, new in zip(before, after):
                # Times agree within half a millisecond.
                self.assertAlmostEqual(old[0], new[0], delta=0.0005)

    # Scenario: count pictures hidden by edit lists in the five trimmed or joined fixtures. Failure means the
    # reader miscounts hidden pictures or stretches, so the safety checks built on it are wrong.
    def test_what_hides_pictures_is_counted(self):
        # Expected (hidden pictures, stretches) for each fixture.
        for name, expected in (('A', (22, 3)), ('Ah', (22, 3)), ('B', (12, 1)), ('C', (12, 1)), ('Cm', (12, 1))):
            # Report each case separately.
            with self.subTest(name):
                # Counts match the expected values.
                self.assertEqual(video(self.hiding[name]), expected)
        # Every fixture must be judged "hiding" by mp4_edits.hides.
        for path in self.hiding.values():
            # Judged as hiding.
            self.assertTrue(any(map(mp4_edits.hides, mp4_edits.hidden_pictures(path))), path.name)

    # Scenario: ordinary files whose edit lists only delay or shift tracks. Failure means harmless files are
    # treated as hiding pictures and wrongly refused.
    def test_ordinary_edit_lists_hide_nothing(self):
        # Every ordinary file, original and generated.
        for path in self.ordinary + self.ordinary_more:
            # Report each file separately.
            with self.subTest(path.name):
                # Read the edit lists.
                tracks = mp4_edits.hidden_pictures(path)
                # Exactly one video track in each.
                self.assertEqual(len(tracks), 1)
                # Not hiding anything.
                self.assertFalse(mp4_edits.hides(tracks[0]), tracks)
        # A Matroska file has no edit lists, so there is nothing to report at all.
        self.assertEqual(mp4_edits.hidden_pictures(media.add_text(self.ordinary[0], self.folder / 'text.mkv')), [])

    # Scenario: a fragmented MP4 that was also trimmed. Failure means its edit list cannot be read reliably
    # and is wrongly accepted instead of treated as hiding (unknown) and refused.
    def test_a_trimmed_fragmented_file_counts_as_hiding(self):
        # Trim a fragmented file at 1.4 s.
        trimmed = self.ffmpeg('trimmed-fragments.mp4', '-ss', '1.4', '-i', self.ordinary[0], '-c', 'copy',
                              '-movflags', 'frag_keyframe+empty_moov+delay_moov')
        # Read its edit list.
        track = mp4_edits.hidden_pictures(trimmed)[0]
        # "unknown" means the number of hidden pictures cannot be told; that must count as hiding.
        self.assertTrue(track['unknown'], 'the count of hidden pictures must be marked unknown')
        # Unknown counts as hiding.
        self.assertTrue(mp4_edits.hides(track), 'an unknown count of hidden pictures must count as hiding')
        # MOV output must be refused with a message about fragments.
        self.refused(trimmed, 'fragments-out.mov', ('fragments',))

    # Helper: copies `source` and rewrites its video edit list to change(entries, movie clock, media clock),
    # patching the moov box in the copy. Returns the new path. Only for files whose index is at the end.
    def edited(self, source, name, change):
        """A copy whose video edit list is replaced by change(its entries, movie clock, media clock)."""
        # Output path.
        output = self.folder / name
        # Work on a copy.
        shutil.copyfile(source, output)
        # r+b: read and write binary, so the index can be rewritten in place.
        with open(output, 'r+b') as file:
            # Where the index (moov) starts, whether it is at the end, and its child boxes.
            offset, at_end, movie = library.mp4_movie_index(file)
            # The index must be at the end of the file.
            self.assertTrue(at_end)
            # Movie clock ticks per second, from the mvhd box.
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            # The video track's position, its child boxes and its media clock.
            position, boxes, media_scale = mp4_edits._video(movie)
            # Let the test supply the replacement entries.
            entries = change(mp4_edits.edit_entries(boxes), scale, media_scale)
            # Rebuild the track: new edts box where the old one was, other boxes unchanged.
            movie[position] = b'trak', b''.join(
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                for kind, value in library.atoms(movie[position][1]))
            # Overwrite the old moov with the new one and cut off any leftover bytes.
            file.seek(offset)
            # Write the new index.
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            # Cut off leftover old bytes.
            file.truncate()
        # Give back the path.
        return output

    # Scenario: the edit list says the video plays at half speed (rate 0x8000 in 16.16 fixed point). Failure
    # means a speed-changed file is converted although MKV and some outputs cannot keep that.
    def test_another_speed_is_noticed_and_refused(self):
        # Replace every entry's rate with 0x8000 while keeping duration and start.
        slow = self.edited(self.ordinary[0], 'slow.mp4',
                           lambda entries, *_: [(duration, start, 0x8000) for duration, start, _ in entries])
        # The speed change is noticed.
        self.assertTrue(mp4_edits.hidden_pictures(slow)[0]['speed_change'])
        # MOV refused.
        self.refused(slow, 'slow-out.mov', ('another speed',))
        # MKV refused.
        self.refused(slow, 'slow-out.mkv', ('another speed',))

    # Scenario: the one edit is split into two that continue exactly where the first ended. Failure means
    # such a file loses pictures or timing when remuxed (FFmpeg's copy would add pictures).
    def test_two_edits_that_carry_straight_on_are_kept_exactly(self):
        # FFmpeg's own copy of such a file adds pictures, so it counts as hiding although every picture is shown.
        # Splits the last edit at 1.5 s of the movie clock; the second part starts where the first stopped
        # (converted to the media clock by the ratio of the clocks).
        def split(entries, scale, media_scale):
            # Take the last entry.
            duration, start, rate = entries[-1]
            # First part length: 1.5 s in movie clock ticks.
            first = round(Fraction(3, 2) * scale)
            # Two entries; the second starts exactly where the first ended in media time.
            return [(first, start, rate), (duration - first, start + first * media_scale // scale, rate)]

        # Build the split file.
        source = self.edited(self.ordinary[1], 'split.mp4', split)
        # No hidden pictures, two stretches.
        self.assertEqual(video(source), (0, 2))
        # Remux it.
        output = self.remux(source, 'split-out.mov')
        # Same pictures and sound to FFmpeg only (the Apple check is skipped for this file).
        self.same_to_players(source, output, apple=False)
        # 120 pictures shown: nothing lost or added.
        self.assertEqual(len(shown(output)), 120)

    # Scenario: remux every hiding fixture to MOV and MP4. Failure means hidden pictures are revealed (or
    # shown pictures dropped) by the conversion.
    def test_mp4_and_mov_keep_hidden_pictures_hidden(self):
        # Every hiding fixture.
        for name, source in self.hiding.items():
            # Both Apple-family containers.
            for extension in ('.mov', '.mp4'):
                # Report each fixture and container separately.
                with self.subTest(source=name, output=extension):
                    # Remux to this container.
                    output = self.remux(source, f'kept-{name}{extension}')
                    # Apple's reader stalls on some decodes where B-frames are hidden (E17 h).
                    self.same_to_players(source, output, apple=not name.startswith('D'))
                    # The same hidden count and stretch count must remain.
                    self.assertEqual(video(output), video(source))

    # Scenario: the Setting "Add picture-shape flags (AFD)" is on but no black-bar stretch was confirmed, so there is nothing to add.
    # A failure means a switched-on Setting alone makes trimmed or joined MP4/MOV files be refused (it counted as a change).
    def test_the_afd_setting_with_nothing_to_add_does_not_stop_a_save(self):
        # Every hiding fixture, to both Apple-family containers.
        for name, source in self.hiding.items():
            # Both containers.
            for extension in ('.mov', '.mp4'):
                # Report each separately.
                with self.subTest(source=name, output=extension):
                    # The Setting is asked for, with no picture-area record at all.
                    output = self.remux(source, f'afd-{name}{extension}', afd_wanted=True, afd_record=None)
                    # Same result as with the Setting off.
                    self.assertEqual(video(output), video(source))

    # Scenario: remux the app's own lead-in join (A) to MOV. Failure means AVFoundation shows a different
    # number of pictures than the 218 it shows for the correct result (a regression seen earlier).
    def test_the_apps_own_lead_in_join_shows_218_pictures_after_a_remux(self):
        # Remux the app's own join.
        output = self.remux(self.hiding['A'], 'regression.mov')
        # Pictures AVFoundation shows.
        self.assertEqual(len(apple_check.decode(output)[0]), 218)

    # Scenario: overwrite the source file with its own remux ("replace the original" mode). Failure means
    # replacing in place changes what plays.
    def test_replacing_the_original_keeps_them_hidden(self):
        # A joined fixture and an Apple-trimmed one.
        for name in ('A', 'C'):
            # Report each case separately.
            with self.subTest(name):
                # Two identical copies: one gets replaced, the other stays as the reference.
                source = self.folder / f'replace-{name}{self.hiding[name].suffix}'
                # Untouched reference copy.
                original = self.folder / f'replace-{name}-original{source.suffix}'
                # Copy to the file that will be replaced.
                shutil.copyfile(self.hiding[name], source)
                # Copy to the reference.
                shutil.copyfile(self.hiding[name], original)
                # output == source, with the revision stamp that proves the file did not change meanwhile.
                quietly(worker.remux, source, source, lambda _: None, replace_revision=worker.file_revision(source))
                # The replaced file plays like the reference.
                self.same_to_players(original, source)

    # Scenario: a trimmed file with a subtitle track and chapters. Failure means subtitles or chapters shift
    # relative to the pictures after the remux.
    def test_subtitles_and_chapters_stay_where_they_were(self):
        # MKV with one subtitle cue (1.5-2 s) and two chapters.
        listed = media.add_text(self.ordinary[0], self.folder / 'listed.mkv', cues=((1500, 2000, 'one'),),
                                chapters=((0, 2000, 'first'), (2000, 4000, 'second')))
        # Convert to MP4 with mov_text subtitles, keeping everything.
        whole = self.ffmpeg('listed.mp4', '-i', listed, '-map', '0', '-c', 'copy', '-c:s', 'mov_text')
        # Trim from 1.4 s, keeping video, audio and subtitles.
        source = self.ffmpeg('listed-trim.mp4', '-ss', '1.4', '-i', whole, '-map', '0:v', '-map', '0:a', '-map', '0:s',
                             '-c', 'copy')
        # Remux to MOV.
        output = self.remux(source, 'listed-out.mov')
        # Plays the same.
        self.same_to_players(source, output)
        # Chapters unchanged.
        self.assertEqual(apple_check.chapters(output), apple_check.chapters(source))
        # Subtitle cues of stream 2 must be identical.
        self.assertEqual(worker.subtitle_cues(output, 2), worker.subtitle_cues(source, 2))

    # Scenario: remux hiding files to MKV. Failure means MKV output is produced and would reveal the hidden
    # pictures.
    def test_matroska_is_refused(self):
        # Three hiding fixtures.
        for name in ('A', 'B', 'C'):
            # Report each case separately.
            with self.subTest(name):
                # MKV output must be refused, advising MP4 or MOV.
                self.refused(self.hiding[name], f'no-{name}.mkv', ('hidden', 'Choose MP4 or MOV'))

    # Scenario (#163): trimmed uncompressed (PCM) sound, with and without B-frames. Failure means exact sound
    # comparison is not done, so trims are wrongly refused, or a different sound could pass.
    def test_trimmed_uncompressed_sound_is_compared_byte_for_byte(self):
        """#163: FFmpeg groups PCM into packets as it likes, so QuickTime Player's trims of it were refused."""
        # Without and with B-frames.
        for b_frames in (0, 3):
            # Clip with uncompressed PCM sound.
            clip = media.make_clip(self.folder / f'pcm{b_frames}.mov', media.H264, 7, codec='pcm', bursts=True,
                                   b_frames=b_frames)
            # Output path of the trimmed file.
            source = self.folder / f'pcm{b_frames}-trim.mov'
            # Trim with Apple's code.
            subprocess.run((str(self.trim), str(clip), str(source), '1.4', '3.6'), check=True, timeout=120)
            # Both Apple-family containers.
            for extension in ('.mov', '.mp4'):
                # Report each B-frame setting and container separately.
                with self.subTest(b_frames=b_frames, output=extension):
                    # Remux to this container.
                    output = self.remux(source, f'pcm{b_frames}-kept{extension}')
                    # Apple's check is skipped when B-frames are present (it stalls there).
                    self.same_to_players(source, output, apple=not b_frames)
                    # Same hidden and stretch counts.
                    self.assertEqual(video(output), video(source))
        # The bytes are really compared: another clip's sound does not pass.
        other = media.make_clip(self.folder / 'pcm-other.mov', media.H264, 9, codec='pcm', b_frames=0)
        # Different sound gives different bytes.
        self.assertNotEqual(mp4_edits._track_bytes(media.FFMPEG, clip, 1),
                            mp4_edits._track_bytes(media.FFMPEG, other, 1))

    # Scenario (#163): a trimmed file with B-frames and AC-3 sound, with a request to convert sound to AAC.
    # Failure means the user is not told how to proceed (the message names the safe action), or plain remux fails.
    def test_a_conversion_that_would_change_the_pictures_says_what_to_do(self):
        """#163: QuickTime Player's trim of video with B-frames, which FFmpeg's own copy does not keep."""
        # Clip with AC-3 sound.
        clip = media.make_clip(self.folder / 'advice.mp4', media.H264, 6, codec='ac3')
        # Output path of the trimmed file.
        source = self.folder / 'advice-trim.mp4'
        # Trim with Apple's code.
        subprocess.run((str(self.trim), str(clip), str(source), '1.4', '3.6'), check=True, timeout=120)
        # aac_actions {1: 'add'} asks to add an AAC version of sound track 1; must be refused with advice.
        self.refused(source, 'advice-out.mp4', ('remux it without adding or converting any track',),
                     aac_actions={1: 'add'})
        # The plain remux (no conversion) must still work.
        self.same_to_players(source, self.remux(source, 'advice-plain.mp4'), apple=False)

    # Scenario (#163): a movie header whose clock (timescale) is zero. Failure means the worker stops with a
    # crash instead of handling it as before (a warning and "no picture edits").
    def test_a_zero_clock_is_handled_as_before(self):
        """#163: it used to stop the worker."""
        # Output path.
        source = self.folder / 'zero-clock.mp4'
        # Start from an ordinary file.
        shutil.copyfile(self.ordinary[0], source)
        # Open for in-place edit.
        with open(source, 'r+b') as file:
            # Locate and read the movie index.
            offset, at_end, movie = library.mp4_movie_index(file)
            # The index must be at the end of the file.
            self.assertTrue(at_end)
            # Position of the mvhd (movie header) box among the moov children.
            index = next(number for number, (kind, _) in enumerate(movie) if kind == b'mvhd')
            # The mvhd payload.
            header = movie[index][1]
            # Bytes 12-15 of mvhd hold the timescale (version 0 layout); set them to zero.
            movie[index] = b'mvhd', header[:12] + bytes(4) + header[16:]
            # Go back to the start of the index.
            file.seek(offset)
            # Write the new index.
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            # Cut off leftover old bytes.
            file.truncate()
        # The low-level reader reports the bad clock as a ValueError.
        with self.assertRaisesRegex(ValueError, 'clock'):
            # The reader must refuse a file too small for the samples its tables claim.
            mp4_edits.hidden_pictures(source)
        # The worker's wrapper logs a warning and returns None instead of raising.
        with self.assertLogs(worker.LOG, 'WARNING'):
            # No edit information, no crash.
            self.assertIsNone(worker.picture_edits(source))

    # Scenario: a trimmed AC-3 file with one normal-speed stretch converted to AAC, and a hiding join that is
    # asked to add lyrics. Failure means safe conversions are refused or unsafe ones allowed.
    def test_conversions_depend_on_what_the_file_plays(self):
        # Clip with AC-3 sound.
        ac3 = media.make_clip(self.folder / 'ac3.mp4', media.H264, 6, codec='ac3')
        # Trim at 1.4 s.
        trimmed = self.ffmpeg('ac3-trim.mp4', '-ss', '1.4', '-i', ac3, '-c', 'copy')
        # One stretch at normal speed: converted as before, with the pictures still hidden.
        output = self.remux(trimmed, 'ac3-aac.mp4', aac_actions={1: 'add'})
        # Same pictures.
        self.assertEqual(shown(output), shown(trimmed))
        # Same hidden count.
        self.assertEqual(video(output), video(trimmed))
        # Adding lyrics (even from a missing file) to a file with several stretches must be refused first.
        self.refused(self.hiding['A'], 'added-no.mp4', ('hidden', 'adding subtitles or lyrics'),
                     lyrics=(self.folder / 'none.lrc', 'eng'))

    # Scenario: simulate a copy step that forgets to carry the edit lists (carry_edits is replaced by a
    # mock that does nothing). Failure means the final safety check does not catch a broken output.
    def test_a_copy_that_lost_its_edit_lists_is_caught(self):
        # Replace the edit-list carrier with a mock that does nothing.
        with patch.object(worker.mp4_edits, 'carry_edits'):
            # A joined fixture and an Apple-trimmed one.
            for name in ('A', 'C'):
                # Report each case separately.
                with self.subTest(name):
                    # The final check must refuse the output.
                    self.refused_by_check(self.hiding[name], f'lost-{name}.mov')

    # Helper assertion: the remux must stop with RuntimeError or ValueError and leave no output file.
    def refused_by_check(self, source, name):
        # The remux must stop.
        with self.assertRaises((RuntimeError, ValueError)) as caught:
            # Run the remux.
            quietly(worker.remux, source, self.folder / name, lambda _: None)
        # No output file.
        self.assertFalse((self.folder / name).exists(), caught.exception)

    # Scenario: run the final check directly against files that do or do not match. Failure means a written
    # file with a different set of shown pictures passes, or an output that would hide pictures passes.
    def test_the_last_check_reads_the_written_index(self):
        # Edit-list records of the source.
        source = mp4_edits.hidden_pictures(self.hiding['A'])
        # What FFmpeg's own copy of a several-stretch file wrote before this package.
        copied = self.ffmpeg('ffmpeg-copy.mov', '-copyts', '-i', self.hiding['A'], '-map', '0', '-c', 'copy',
                             '-avoid_negative_ts', 'disabled')
        # The check must say the pictures differ.
        with self.assertRaisesRegex(RuntimeError, 'would not show the same pictures'):
            # Compare the source with FFmpeg's copy.
            worker.check_hidden_output(source, copied, [0])
        # The source says nothing is hidden but the output hides pictures.
        with self.assertRaisesRegex(RuntimeError, 'would hide pictures'):
            # Check the other file.
            worker.check_hidden_output([], self.hiding['B'], [0])

    # Scenario: joins that include a hiding clip, in first and second position and to several outputs, with
    # and without trims, plus the dry-run check. Failure means such joins start (revealing hidden pictures)
    # or give a message that does not name the clip and the advice.
    def test_joins_are_refused_by_the_check_and_by_the_job(self):
        # An ordinary clip.
        clip = self.ordinary[0]
        # A trim from 1 s to 2 s.
        trim = {'start': '1', 'end': '2'}
        # Every hiding fixture.
        for name in ('A', 'Ah', 'B', 'C'):
            # This fixture.
            hiding = self.hiding[name]
            # position 1 = hiding clip first, 2 = hiding clip second (the message numbers clips from 1).
            for position, clips in enumerate(([hiding, clip], [clip, hiding]), 1):
                # Output container and trims to try.
                for extension, trims in (('.mp4', None), ('.mov', [trim, trim]), ('.mkv', None), ('.mkv', [trim, trim])):
                    # Report each combination separately.
                    with self.subTest(source=name, position=position, output=extension, trimmed=bool(trims)):
                        # Output path (never created).
                        output = self.folder / f'join-no{extension}'
                        # fails=True: the join must be refused; `why` is the failure message.
                        _, why = self.join(clips, output, trims, fails=True)
                        # The message names the clip.
                        self.assertIn(f'Clip {position} ({hiding.name})', why)
                        # The message gives the advice.
                        self.assertIn('Join the original clips instead', why)
            # The same refusal must come from the quick check that runs before the job.
            with self.subTest(source=name, job='check'), \
                    patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                    patch.object(worker, 'close_run_log'), patch.object(worker, 'report_failure') as failed:
                # suppress(SystemExit) ignores the exit the worker uses to report failure.
                with contextlib.suppress(SystemExit):
                    # Run the quick check.
                    quietly(worker.run_join_check, {'sources': [str(clip), str(hiding)]})
                # The check names clip 2.
                self.assertIn(f'Clip 2 ({hiding.name})', str(failed.call_args.args[1]))
        # No work files left behind by any refused attempt.
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])

    # Scenario: the app's own join with hidden lead-ins prints a warning; an ordinary join does not, and its
    # output can be joined and remuxed again. Failure means users are not told about the limits, or normal
    # joins get a false warning.
    def test_a_join_with_hidden_lead_ins_says_so(self):
        # The text printed when the fixtures were joined in setUpClass.
        self.assertIn('This file hides 22 lead-in pictures', self.said)
        # The warning about later use.
        self.assertIn('cannot yet use this file in another join or remux it to MKV', self.said)
        # Output path.
        output = self.folder / 'ordinary-join.mp4'
        # Second clip.
        other = self.folder / 'ordinary-copy.mp4'
        # Copy the ordinary clip.
        shutil.copyfile(self.ordinary[0], other)
        # Join the two.
        text, _ = self.join([self.ordinary[0], other], output)
        # No warning for an ordinary join.
        self.assertNotIn('This file hides', text)
        # The result hides nothing.
        self.assertFalse(mp4_edits.hides(mp4_edits.hidden_pictures(output)[0]))
        # What an ordinary join made can be joined and remuxed again.
        self.join([output, self.ordinary[0]], self.folder / 'again.mp4')
        # MKV is allowed for it.
        self.remux(output, 'ordinary-join.mkv')

    # Scenario: remux every ordinary file (except 3GP) to MP4, MOV and MKV. Failure means the new
    # safety checks wrongly refuse normal files (no assertion beyond "does not raise").
    def test_ordinary_files_still_remux(self):
        # Each ordinary file.
        for path in self.ordinary_more:
            # 3GP is covered by the plain-copy test instead.
            if path.suffix == '.3gp':
                # Skip it.
                continue
            # Each container.
            for extension in ('.mp4', '.mov', '.mkv'):
                # Report each combination separately.
                with self.subTest(source=path.name, output=extension):
                    # Remux; it must not raise.
                    self.remux(path, f'still-{path.stem}-{path.suffix[1:]}{extension}')

    # Scenario: plain copy (no re-wrapping choices) of a trimmed 3GP. Failure means 3GP sources lose hidden
    # pictures, or MKV is allowed, or ordinary 3GP files stop copying.
    def test_other_inputs_copied_as_they_are(self):
        # Trim a 3GP at 1.4 s.
        source = self.ffmpeg('trimmed.3gp', '-ss', '1.4', '-i', self.ordinary[0], '-c', 'copy')
        # 12 pictures are hidden by the trim.
        self.assertEqual(video(source)[0], 12)
        # MKV must be refused (copy=True routes through copy_plain).
        self.refused(source, 'gp.mkv', ('hidden',), copy=True)
        # Both containers.
        for extension in ('.mp4', '.mov'):
            # Report each container separately.
            with self.subTest(extension):
                # Output path.
                output = self.folder / f'gp{extension}'
                # Plain copy.
                quietly(worker.copy_plain, source, output, lambda _: None)
                # Plays the same.
                self.same_to_players(source, output)
                # Same hidden and stretch counts.
                self.assertEqual(video(output), video(source))
        # The unhidden 3GP from the ordinary set must copy to all three containers.
        ordinary = next(path for path in self.ordinary_more if path.suffix == '.3gp')
        # Each container.
        for extension in ('.mp4', '.mov', '.mkv'):
            # Report each container separately.
            with self.subTest(ordinary=extension):
                # Copy the unhidden 3GP; it must not raise.
                quietly(worker.copy_plain, ordinary, self.folder / f'gp-ordinary{extension}', lambda _: None)

    # Scenario: the copy that macOS itself makes (the AppleAudioCopy helper) of an ordinary, a trimmed and a
    # several-stretch file. Failure means a macOS copy that changes pictures is accepted; an ordinary file
    # must succeed, while the others may be refused (RuntimeError) but never silently altered.
    def test_the_copy_made_by_macos_is_checked(self):
        # Three kinds of source.
        for name, source in (('ordinary', self.ordinary[0]), ('trimmed', self.hiding['C']),
                             ('several', self.hiding['A'])):
            # Report each case separately.
            with self.subTest(name):
                # Output path.
                output = self.folder / f'apple-copy-{name}.mp4'
                try:
                    # Point the worker at the compiled helper through its environment variable.
                    with patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(self.apple_copy)}):
                        # Run the macOS copy.
                        quietly(worker.copy_spatial_movie, source, output, lambda _: None)
                # A refusal.
                except RuntimeError as error:
                    # A refusal is fine for the other two, but not for the ordinary file.
                    self.assertNotEqual(name, 'ordinary', error)
                    # And a refusal must leave no output.
                    self.assertFalse(output.exists())
                else:
                    # If it succeeded, the pictures (hashes) must be identical to the source's.
                    self.assertEqual([picture for _, picture in shown(output)],
                                     [picture for _, picture in shown(source)])

    # Scenario: write a title and track dates in place with the library's tag writers. Failure means tag
    # edits disturb the edit list and reveal hidden pictures.
    def test_tag_writes_leave_hidden_pictures_hidden(self):
        # Output path.
        copied = self.folder / 'tagged.mp4'
        # Copy the joined file.
        shutil.copyfile(self.hiding['A'], copied)
        # Write a title tag in place.
        library.write_mp4_title(copied, 'A new title')
        # Track 1 creation/modification date as seconds since 1904 (3,000,000,000 is a test value).
        library.write_mp4_track_dates(copied, {1: 3_000_000_000})
        # Still 22 hidden pictures in 3 stretches.
        self.assertEqual(video(copied), (22, 3))
        # Plays like the original.
        self.same_to_players(self.hiding['A'], copied)


# Protects mp4_edits.sample_times against files whose tables claim absurd counts. A regression would try to
# expand billions of entries and exhaust memory. No media is needed for the first test.
class SampleTableTests(unittest.TestCase):
    """#163: counts are checked before any table is expanded. No media is needed."""

    # Helper: builds the child boxes of a fake track with a time-to-sample table claiming `timed` samples, a
    # sample-size table claiming `listed` samples (uniform size `uniform`, 0 = per-sample sizes), and optionally
    # a composition-offset table claiming `offsets` entries. Only the claims matter; no data follows.
    def track(self, timed, listed, uniform=1, offsets=None):
        # Builds a table payload: 4 bytes version/flags then big-endian 32-bit numbers.
        def table(*numbers):
            # 4 bytes version/flags then the numbers.
            return bytes(4) + struct.pack(f'>{len(numbers)}I', *numbers)

        # stts: one entry (count `timed`, duration 1); stsz: sample size `uniform`, count `listed`.
        boxes = library.box(b'stts', table(1, timed, 1)) + library.box(b'stsz', table(uniform, listed))
        # Optional ctts: one entry with count `offsets`.
        if offsets:
            # Add the composition-offset table.
            boxes += library.box(b'ctts', table(1, offsets, 0))
        # Wrap in mdia > minf > stbl as in a real track.
        return {b'mdia': library.box(b'minf', library.box(b'stbl', boxes))}

    # Scenario: three tables that claim two billion samples (each of the three tables in turn), and one
    # honest small table. Failure means an absurd claim is expanded (memory exhaustion) instead of raising
    # ValueError, or a normal table stops working.
    def test_a_table_claiming_billions_of_samples_is_not_expanded(self):
        # Three impossible claims.
        for track in (self.track(2_000_000_000, 3), self.track(3, 3, offsets=2_000_000_000),
                      self.track(2_000_000_000, 2_000_000_000, uniform=0)):
            # The call inside must raise.
            with self.assertRaises(ValueError):
                # Expansion must be refused.
                mp4_edits.sample_times(track)
        # The honest table gives (start time, duration) for three one-tick samples.
        self.assertEqual(mp4_edits.sample_times(self.track(3, 3)), [(0, 1), (1, 1), (2, 1)])

    # Scenario: a real small MP4 whose index is edited to claim two billion samples. Failure means the reader
    # tries to expand the table instead of noticing the file is far too small to hold them.
    @unittest.skipUnless(media.has_encoder('libx264'), 'FFmpeg with x264 is needed')
    def test_a_file_too_small_for_its_samples_is_refused_at_once(self):
        # Scratch folder.
        with tempfile.TemporaryDirectory() as folder:
            # A one-second clip.
            source = media.make_clip(Path(folder, 'huge.mp4'), b_frames=0, sound=False, seconds=1)
            # Open for in-place edit.
            with open(source, 'r+b') as file:
                # Locate and read the movie index.
                offset, _, movie = library.mp4_movie_index(file)

                # Recursively rewrites boxes: stts and stsz get huge counts, ctts is dropped, container boxes
                # are descended into, everything else is copied unchanged.
                def claim(payload):
                    # Rebuilt boxes.
                    result = b''
                    # Each child box.
                    for kind, value in library.atoms(payload):
                        # Descend into containers.
                        if kind in {b'trak', b'mdia', b'minf', b'stbl'}:
                            # Recurse.
                            value = claim(value)
                        # Time table.
                        elif kind == b'stts':
                            # One entry of two billion samples.
                            value = bytes(4) + struct.pack('>III', 1, 2_000_000_000, 1)
                        # Size table.
                        elif kind == b'stsz':
                            # Sample size 100 and a count of two billion.
                            value = bytes(4) + struct.pack('>II', 100, 2_000_000_000)
                        # Composition table.
                        elif kind == b'ctts':
                            # Skip it.
                            continue
                        # Append the (possibly changed) box.
                        result += library.box(kind, value)
                    # Give back the rebuilt payload.
                    return result

                # Apply claim to the tracks only, then write the new index back over the old one.
                changed = [(kind, claim(value) if kind == b'trak' else value) for kind, value in movie]
                # Go back to the start of the index.
                file.seek(offset)
                # Write the new index.
                file.write(library.box(b'moov', library.encode_boxes(changed)))
                # Cut off leftover old bytes.
                file.truncate()
            # The message says the file cannot hold that many samples.
            with self.assertRaisesRegex(ValueError, 'cannot hold'):
                # The reader must refuse a file too small for the samples its tables claim.
                mp4_edits.hidden_pictures(source)


# Protects the handling of "uneven" sound: a sound track with several edit-list stretches (as produced by
# the app's own join of AAC beside a shorter AC-3 track). A regression would change when sound plays after a
# remux, replace or macOS copy, or give users a wrong reason when a join is refused (#160).
@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class UnevenSoundTests(unittest.TestCase):
    """#160: sound that plays several stretches, as in the app's own join of AAC beside AC-3 (notice J)."""

    # Builds three clips each with AAC and a shorter AC-3 track, joins them to MP4 and MOV once for the class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Resolved folder path.
        cls.folder = folder = Path(folder.name).resolve()
        # Joined test clips.
        cls.clips = []
        # Three clips.
        for number in range(3):
            # The AC-3 track is made shorter than the AAC track on purpose: FFmpeg 9.0.x did it by losing the end of the
            # AC-3 sound, 9.1 does not (#362, group B), and these tests need two tracks of different lengths.
            aac, ac3 = (media.make_clip(folder / f'{codec}{number}.mp4', media.H264, number, codec=codec,
                                        bursts=True, b_frames=0,
                                        sound_seconds=media.SHORT_AC3_SECONDS if codec == 'ac3' else None)
                        for codec in ('aac', 'ac3'))
            # Combine into one clip with two sound tracks.
            cls.clips.append(media.add_sound(aac, ac3, folder / f'two{number}.mp4'))
        # Joined outputs keyed by extension.
        cls.joined = {}
        # Both containers.
        for extension in ('.mp4', '.mov'):
            # Path of this join.
            cls.joined[extension] = folder / f'joined{extension}'
            # Reuse the other class's join helper: __func__ unwraps the classmethod so it can be called with
            # this class as `cls`. Keep the printed text.
            cls.said = HiddenPictureTests.join.__func__(cls, cls.clips, cls.joined[extension])[0]

    # Helper assertion: the output shows the same pictures, both sound tracks decode the same (by FFmpeg for
    # ffmpeg_tracks, always by AVFoundation), and the sound edit lists are identical.
    def same(self, source, output, ffmpeg_tracks=(0, 1)):
        # Same pictures at the same times to FFmpeg.
        self.assertEqual(shown(output), shown(source))
        # Both sound tracks.
        for number in range(2):
            # md5 of this sound track as FFmpeg decodes it, for source then output.
            heard_by = [media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:a:{number}',
                                  '-f', 'md5', '-') for path in (source, output)]
            # Only compare tracks FFmpeg decodes reliably.
            if number in ffmpeg_tracks:
                # Same sound to FFmpeg.
                self.assertEqual(heard_by[1], heard_by[0], f'FFmpeg, sound track {number + 1}')
            # decode()[1] is the sound as AVFoundation reads it at 48 kHz for this track.
            before, after = (apple_check.decode(path, 48000, number)[1] for path in (source, output))
            # The decoded source must not be empty, otherwise the comparison proves nothing.
            self.assertTrue(before)
            # Same sound to AVFoundation.
            self.assertEqual(after, before, f'AVFoundation, sound track {number + 1}')
        # Same edit lists.
        self.assertEqual([track['edits'] for track in mp4_edits.uneven_tracks(output)],
                         [track['edits'] for track in mp4_edits.uneven_tracks(source)])

    # Scenario: inspect the joins. Failure means the join does not have one sound track with three
    # stretches, or its video wrongly counts as hiding, or the printed explanation is missing.
    def test_the_join_has_several_sound_edits_and_one_video_edit_and_says_what_that_means(self):
        # Each join.
        for source in self.joined.values():
            # Tuple-unpacking a one-item list: exactly one uneven track is expected.
            (track,) = mp4_edits.uneven_tracks(source)
            # One sound track with three stretches.
            self.assertEqual((track['track'], track['kind'], track['stretches']), (1, 'sound', 3))
            # The video hides nothing.
            self.assertFalse(mp4_edits.hides(mp4_edits.hidden_pictures(source)[0]))
        # The warning about later use.
        self.assertIn('cannot yet use this file in another join or remux it to MKV', self.said)

    # Scenario: remux each join to MP4 and MOV. Failure means sound timing changes.
    def test_remuxes_play_the_same_sound(self):
        # Each join.
        for kind, source in self.joined.items():
            # Both containers.
            for extension in ('.mp4', '.mov'):
                # Report each join and container separately.
                with self.subTest(source=kind, output=extension):
                    # Output path.
                    output = self.folder / f'from-{kind[1:]}{extension}'
                    # Remux.
                    quietly(worker.remux, source, output, lambda _: None)
                    # Plays the same.
                    self.same(source, output)

    # Scenario: replace each join with its own remux. Failure means in-place replacing changes the sound.
    def test_replacing_the_original_plays_the_same_sound(self):
        # Each join.
        for extension, source in self.joined.items():
            # Report each container separately.
            with self.subTest(extension):
                # Generator unpacked into two names: the file to replace and the untouched reference.
                replaced, original = (self.folder / f'{name}{extension}' for name in ('replaced', 'original'))
                # Copy to the file to replace.
                shutil.copyfile(source, replaced)
                # Copy to the reference.
                shutil.copyfile(source, original)
                # Replace it with its own remux.
                quietly(worker.remux, replaced, replaced, lambda _: None,
                        replace_revision=worker.file_revision(replaced))
                # Plays like the reference.
                self.same(original, replaced)

    # Scenario: the macOS copy helper on the MP4 join. Failure means a copy that changes the sound is
    # accepted. A refusal is acceptable (and must leave no output).
    def test_the_copy_made_by_macos_keeps_the_sound_or_is_refused(self):
        # Compiled helper path.
        binary = self.folder / 'AppleAudioCopy'
        # Compile the helper from the app's own Swift source.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(self.folder / 'cache'), str(Path(worker.__file__).resolve().parent.parent / 'apple' / 'AppleAudioCopy.swift'),
                        '-o', str(binary)), check=True, capture_output=True)
        # Output path.
        output = self.folder / 'apple.mp4'
        try:
            # Point the worker at the helper.
            with patch.dict(os.environ, {'MEEDYA_APPLE_COPY': str(binary)}):
                # Run the macOS copy.
                quietly(worker.copy_spatial_movie, self.joined['.mp4'], output, lambda _: None)
        # A refusal is acceptable.
        except RuntimeError:
            # No output left.
            self.assertFalse(output.exists())
        else:
            # The macOS copy changes how FFmpeg decodes the one-edit AC-3 track of any such file (#163).
            # So only sound track 1 (index 0) is compared through FFmpeg.
            self.same(self.joined['.mp4'], output, ffmpeg_tracks=(0,))

    # Helper assertion: calling `call` must raise RuntimeError containing all `words`, leave no work files,
    # and the message text is returned for further checks.
    def refused(self, call, *words):
        # The conversion must be refused.
        with self.assertRaises(RuntimeError) as caught:
            # Run it.
            quietly(call)
        # Each expected phrase.
        for word in words:
            # The message must contain this phrase.
            self.assertIn(word, str(caught.exception))
        # No temporary work files remain.
        self.assertEqual(list(self.folder.glob('.meedya-*')), [])
        # Give back the message.
        return str(caught.exception)

    # Scenario: remux the join to MKV, and ask for an AAC conversion. Failure means MKV (which cannot keep
    # several sound stretches) is allowed, the message talks about pictures when only sound is the cause,
    # or conversions that would alter timing are allowed.
    def test_matroska_and_conversions_are_refused(self):
        # The MP4 join.
        source = self.joined['.mp4']
        # Output path (never created).
        output = self.folder / 'no.mkv'
        # MKV must be refused.
        text = self.refused(lambda: worker.remux(source, output, lambda _: None), source.name,
                            'plays its sound in several separate stretches', 'Choose MP4 or MOV')
        # The reason is about sound, so the word "picture" must not appear.
        self.assertNotIn('picture', text)
        # No output left.
        self.assertFalse(output.exists())
        # Output path.
        output = self.folder / 'no-aac.mp4'
        # Adding AAC must be refused.
        self.refused(lambda: worker.remux(source, output, lambda _: None, aac_actions={2: 'add'}),
                     'converting or adding sound')
        # No output left.
        self.assertFalse(output.exists())

    # Scenario: join a clip with the already-joined file, to MP4 and MKV. Failure means the refusal message
    # names the wrong reason or loses the advice (join the originals, or remux to MP4 or MOV first).
    def test_joins_give_the_true_reason(self):
        # The MP4 join.
        source = self.joined['.mp4']
        # Two outputs.
        for extension in ('.mp4', '.mkv'):
            # Report each container separately.
            with self.subTest(extension):
                # Output path.
                output = self.folder / f'again{extension}'
                # type(self) is passed as `cls` of the shared join helper.
                _, why = HiddenPictureTests.join.__func__(type(self), [self.clips[0], source], output, fails=True)
                # The message names clip 2 and the sound reason.
                self.assertIn(f'Clip 2 ({source.name}) plays its sound in several separate stretches', why)
                # The message gives the advice.
                self.assertIn('Join the original clips instead', why)
                # The message tells the user the other way forward.
                self.assertIn('remux it to MP4 or MOV', why)
                # The advice must not use the word "skip" (an older wrong wording).
                self.assertNotIn('skip', why)

    # Helper: copies `source` and replaces its first sound track's edit list with
    # change(duration, media time, rate, media ticks per movie tick) applied to the last entry.
    def split_sound(self, source, name, change):
        """A copy whose first sound track's edit list is replaced by change(duration, media time, ticks to media)."""
        # Output path.
        output = self.folder / name
        # Work on a copy.
        shutil.copyfile(source, output)
        # Open the copy for in-place editing of its index.
        with open(output, 'r+b') as file:
            # Locate and read the movie index.
            offset, at_end, movie = library.mp4_movie_index(file)
            # The index must be at the end of the file.
            self.assertTrue(at_end)
            # Movie clock ticks per second.
            scale = mp4_edits._timed(dict(movie)[b'mvhd'])[0]
            # First track whose handler type is 'soun' (sound).
            position, _, boxes = next(entry for entry in mp4_edits._tracks(movie) if entry[1] == b'soun')
            # That track's own (media) clock from its mdhd box.
            media_scale = mp4_edits._timed(mp4_edits._children(boxes[b'mdia'])[b'mdhd'])[0]
            # The last edit entry: duration, media start time, rate.
            duration, start, rate = mp4_edits.edit_entries(boxes)[-1]
            # New entries.
            entries = change(duration, start, rate, Fraction(media_scale, scale))
            # Rebuild the track with the new edit list; other boxes are copied unchanged.
            movie[position] = b'trak', b''.join(
                mp4_edits._full_edit_box(entries) if kind == b'edts' else library.box(kind, value)
                for kind, value in library.atoms(movie[position][1]))
            # Go back to the start of the index.
            file.seek(offset)
            # Write the new index.
            file.write(library.box(b'moov', library.encode_boxes(movie)))
            # Cut off leftover old bytes.
            file.truncate()
        # Give back the path.
        return output

    # Scenario: a 3GP file whose sound edit is split into two continuous halves, copied with copy_plain.
    # Failure means MKV is allowed (it cannot keep the stretches), or MP4 and MOV lose the edit lists.
    def test_a_plain_copy_keeps_them_too(self):
        # Output path.
        clip = self.folder / 'plain.3gp'
        # Run FFmpeg.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.folder / 'aac0.mp4', '-c', 'copy', clip)

        # Splits the edit into two halves; the second begins where the first ended in media time.
        def halves(duration, start, rate, ticks):
            # Half of the duration.
            first = duration // 2
            # Two entries; the second starts exactly where the first ended in media time.
            return [(first, start, rate), (duration - first, start + int(first * ticks), rate)]

        # Build the split file.
        source = self.split_sound(clip, 'split.3gp', halves)
        # MKV must be refused.
        self.refused(lambda: worker.copy_plain(source, self.folder / 'gp.mkv', lambda _: None), 'sound', 'MKV')
        # Both containers.
        for extension in ('.mp4', '.mov'):
            # Report each container separately.
            with self.subTest(extension):
                # Output path.
                output = self.folder / f'split-gp{extension}'
                # Plain copy.
                quietly(worker.copy_plain, source, output, lambda _: None)
                # Sound plays the same, and the edit lists are carried over unchanged.
                self.assertEqual(heard(output), heard(source))
                # Edit lists carried over.
                self.assertEqual(mp4_edits.uneven_tracks(output)[0]['edits'],
                                 mp4_edits.uneven_tracks(source)[0]['edits'])

    # Scenario: sound whose edit list says half speed (rate 0x8000). Failure means MP4/MOV lose the rate, or
    # MKV (which cannot keep it) is allowed.
    def test_sound_at_another_speed_is_carried(self):
        # Sound at half speed.
        source = self.split_sound(self.folder / 'aac1.mp4', 'slow-sound.mp4',
                                  lambda duration, start, rate, ticks: [(duration, start, 0x8000)])
        # The speed change is noticed.
        self.assertTrue(mp4_edits.uneven_tracks(source)[0]['speed_change'])
        # Output path.
        output = self.folder / 'slow-sound-out.mov'
        # Remux.
        quietly(worker.remux, source, output, lambda _: None)
        # Edit lists carried over.
        self.assertEqual(mp4_edits.uneven_tracks(output)[0]['edits'], mp4_edits.uneven_tracks(source)[0]['edits'])
        # MKV must be refused.
        self.refused(lambda: worker.remux(source, self.folder / 'slow-sound.mkv', lambda _: None), 'another speed')


# Protects the open-GOP rules (#162): pictures before the first keyframe of a cut that nothing can decode
# are dropped by players and are NOT hidden pictures, so such cuts may go to MKV; real lead-ins still must not.
# A regression would refuse harmless cuts, or let a true hidden lead-in appear in MKV.
@unittest.skipUnless(media.has_encoder('libx264') and media.has_encoder('libx265') and shutil.which('mkvmerge')
                     and apple_check.SWIFTC, 'FFmpeg with x264 and x265, MKVToolNix and swiftc are needed')
class OpenGopTests(unittest.TestCase):
    """#162: pictures that nothing can decode, left before the first keyframe of a cut, are not hidden pictures."""

    # Builds open-GOP clips (H.264 and HEVC; MKV and MP4) once for the class.
    @classmethod
    def setUpClass(cls):
        # Scratch folder.
        folder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Resolved folder path.
        cls.folder = folder = Path(folder.name).resolve()
        # Nested dict comprehension: whole[kind][extension] = path of a clip made with open GOPs.
        cls.whole = {kind: {extension: media.make_clip(folder / f'{kind}{extension}', kind, 1, open_gop=True)
                            for extension in ('.mkv', '.mp4')} for kind in (media.H264, media.HEVC)}

    # Helper: runs FFmpeg to produce `name` in the class folder (bit-exact) and returns its path.
    def ffmpeg(self, name, *arguments):
        # Output path.
        output = self.folder / name
        # Run FFmpeg.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', *arguments, '-fflags', '+bitexact', output)
        # Give back the path.
        return output

    # Helper assertion: the output shows the same pictures (compared by hash, ignoring times) as the source.
    def same_pictures(self, source, output):
        # The same picture hashes (times are ignored) in the same order.
        self.assertEqual([picture for _, picture in shown(output)], [picture for _, picture in shown(source)])

    # Scenario: MKV cuts (plain, split by mkvmerge, and transport stream) go to MP4 and MOV. Failure means
    # such cuts are refused although they hide nothing, or the output shows different pictures.
    def test_matroska_and_transport_stream_cuts_go_to_mp4_and_mov(self):
        # Cuts to test.
        sources = []
        # Each codec.
        for kind, whole in self.whole.items():
            # Cut at 1.5 s without re-encoding.
            sources.append(self.ffmpeg(f'cut-{kind}.mkv', '-ss', '1.5', '-i', whole['.mkv'], '-c', 'copy'))
        # Without sound: a split file with AAC is refused for its sound's start, before and after this change.
        # mkvmerge splits by duration; the second part is named split-002.mkv.
        subprocess.run((shutil.which('mkvmerge'), '-q', '-o', str(self.folder / 'split.mkv'), '--split',
                        'duration:1500ms', '--no-audio', str(self.whole[media.HEVC]['.mkv'])), check=True,
                       timeout=120)
        # Add this cut.
        sources.append(self.folder / 'split-002.mkv')
        # A transport stream cut (copy_plain handles .ts inputs).
        sources.append(self.ffmpeg('cut.ts', '-ss', '1.5', '-i', self.whole[media.HEVC]['.mkv'], '-c', 'copy'))
        # Each cut.
        for source in sources:
            # Both containers.
            for extension in ('.mp4', '.mov'):
                # Report each cut and container separately.
                with self.subTest(source=source.name, output=extension):
                    # Output path.
                    output = self.folder / f'{source.stem}-{source.suffix[1:]}{extension}'
                    # Transport streams use copy_plain; the rest use remux.
                    copy = worker.copy_plain if source.suffix == '.ts' else worker.remux
                    # Run it.
                    quietly(copy, source, output, lambda _: None)
                    # Same pictures.
                    self.same_pictures(source, output)

    # Scenario: MP4 cuts at keyframe times go to MKV. Failure means undecodable leading pictures are counted as
    # hidden, so valid cuts are refused; the final assertion makes sure the fixtures really had such pictures.
    def test_an_mp4_cut_on_a_keyframe_goes_to_matroska(self):
        # Total undecodable pictures dropped across cases.
        left_out = 0
        # Cut points.
        for kind, at in ((media.H264, '1'), (media.H264, '2'), (media.HEVC, '1.001'), (media.HEVC, '2.002')):
            # Cut at a keyframe time.
            source = self.ffmpeg(f'key-{kind}-{at}.mp4', '-ss', at, '-i', self.whole[kind]['.mp4'], '-c', 'copy')
            # Read its edit list.
            track = mp4_edits.hidden_pictures(source)[0]
            # Report each separately.
            with self.subTest(kind=kind, at=at):
                # The video hides nothing.
                self.assertFalse(mp4_edits.hides(track), track)
                # Stored pictures minus shown pictures = pictures that nothing can decode.
                left_out += track['pictures'] - len(shown(source))
                # Output path.
                output = self.folder / f'{source.stem}.mkv'
                # Remux.
                quietly(worker.remux, source, output, lambda _: None)
                # Same pictures.
                self.same_pictures(source, output)
        # Without pictures that cannot be decoded, this test would prove nothing.
        self.assertGreater(left_out, 0)

    # Scenario: keyframe cuts of MPEG-2 and MPEG-4 part 2 video (older codecs with B-frames). Failure means
    # these codecs wrongly count as hiding pictures.
    def test_keyframe_cuts_of_mpeg_video_go_to_matroska(self):
        # Two older codecs.
        for codec in ('mpeg2video', 'mpeg4'):
            # Encode 4 s of test video: keyframe every 24 pictures (-g), 2 B-frames (-bf), 1 Mbit/s.
            whole = self.ffmpeg(f'{codec}.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=4', '-pix_fmt',
                                'yuv420p', '-c:v', codec, '-g', '24', '-bf', '2', '-b:v', '1M')
            # Cut at 2 s without re-encoding.
            source = self.ffmpeg(f'key-{codec}.mp4', '-ss', '2', '-i', whole, '-c', 'copy')
            # Report each separately.
            with self.subTest(codec):
                # Read its edit list.
                track = mp4_edits.hidden_pictures(source)[0]
                # The video hides nothing.
                self.assertFalse(mp4_edits.hides(track), track)
                # Output path.
                output = self.folder / f'key-{codec}.mkv'
                # Remux.
                quietly(worker.remux, source, output, lambda _: None)
                # Same pictures.
                self.same_pictures(source, output)

    # Scenario: real lead-ins (cuts at 1.5 s with FFmpeg, and Apple's trim) on open-GOP video. Failure means
    # genuinely hidden pictures are mistaken for undecodable ones and let through to MKV, or MOV stops
    # keeping them.
    def test_a_real_lead_in_on_open_gop_video_is_still_hidden(self):
        # Compile the Apple trim program into this test's folder.
        trim = self.folder / 'Trim.swift'
        # Write the Swift source.
        trim.write_text(TRIM)
        # Compiled program path.
        binary = self.folder / 'trim'
        # Compile with swiftc, using a private module cache.
        subprocess.run((apple_check.SWIFTC, '-parse-as-library', '-suppress-warnings', '-module-cache-path',
                        str(self.folder / 'cache'), str(trim), '-o', str(binary)), check=True, capture_output=True)
        # Each codec.
        for kind, whole in self.whole.items():
            # One cut made by FFmpeg, one made by Apple's trim (1.4 s to 3.6 s).
            cut = self.ffmpeg(f'lead-{kind}.mp4', '-ss', '1.5', '-i', whole['.mp4'], '-c', 'copy')
            # Output path.
            trimmed = self.folder / f'apple-{kind}.mp4'
            # Trim with Apple's code.
            subprocess.run((str(binary), str(whole['.mp4']), str(trimmed), '1.4', '3.6'), check=True, timeout=120)
            # Each cut.
            for source in (cut, trimmed):
                # Report each separately.
                with self.subTest(source.name):
                    # At least one picture is truly hidden.
                    self.assertGreater(mp4_edits.hidden_pictures(source)[0]['hidden'], 0)
                    # MKV must be refused with a message about hidden pictures.
                    with self.assertRaisesRegex(RuntimeError, 'hidden'):
                        # MKV must be refused.
                        quietly(worker.remux, source, self.folder / f'{source.stem}.mkv', lambda _: None)
                    # MOV keeps everything as it was.
                    output = self.folder / f'{source.stem}-kept.mov'
                    # Remux.
                    quietly(worker.remux, source, output, lambda _: None)
                    # Same pictures.
                    self.same_pictures(source, output)

    # Scenario: HEVC with RADL pictures (random-access decodable leading pictures: they sit before a keyframe
    # but need nothing earlier). Failure means such pictures are ignored as undecodable, so MKV would show
    # 3 pictures that the MP4 hid.
    def test_leading_pictures_that_can_be_decoded_still_count(self):
        """HEVC may store pictures before a keyframe that need nothing earlier (RADL). A cut that hides them would
        have them shown in MKV."""
        # x265 settings: closed GOP of 24, no scene cuts, 3 B-frames and 3 RADL pictures per keyframe. x265 4.4
        # only writes the RADL pictures when it runs at a set bitrate with a rate buffer (in constant-quality mode
        # it labels the keyframe "with RADL" but writes none), so the bitrate and buffer settings are needed.
        whole = self.ffmpeg('radl.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24000/1001:d=4', '-pix_fmt',
                            'yuv420p', '-c:v', 'libx265', '-tag:v', 'hvc1', '-x265-params',
                            'log-level=none:keyint=24:min-keyint=24:scenecut=0:bframes=3:open-gop=0:radl=3:'
                            'bitrate=500:vbv-bufsize=500:vbv-maxrate=500')
        # Check the clip really holds RADL pictures (HEVC picture types 6 and 7), so a future encoder that stops
        # writing them fails here with a clear reason instead of as "0 hidden pictures".
        trace = subprocess.run(('ffmpeg', '-hide_banner', '-i', str(whole), '-c', 'copy', '-bsf:v', 'trace_headers', '-f',
                                'null', '-'), capture_output=True, text=True).stderr
        # Picture types listed in the trace.
        kinds = {line.rsplit('= ', 1)[-1].strip() for line in trace.splitlines() if 'nal_unit_type ' in line}
        # RADL types present.
        self.assertTrue({'6', '7'} & kinds, 'the test clip contains no RADL pictures: the encoder did not write them')
        # Cut at 1.001 s.
        source = self.ffmpeg('radl-cut.mp4', '-ss', '1.001', '-i', whole, '-c', 'copy')
        # Three pictures hidden.
        self.assertEqual(mp4_edits.hidden_pictures(source)[0]['hidden'], 3)
        # MKV must be refused.
        with self.assertRaisesRegex(RuntimeError, 'keeps 3 pictures hidden'):
            # MKV must be refused.
            quietly(worker.remux, source, self.folder / 'radl.mkv', lambda _: None)


# Allows running this file directly with python3.
if __name__ == '__main__':
    # Run every test in this file.
    unittest.main()
