# The faster whole-file measurement: hardware picture check with a software repeat, stages side by side, Stop and
# progress (#525, D-334).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Hardware and software must report the same; anything doubtful from the hardware must be repeated in software."""
# json reads the state and facts lines.
import json
# os checks whether a stand-in tool is still running.
import os
# Path builds file names.
from pathlib import Path
# random damages the test clips repeatably.
import random
# re removes memory addresses, which differ between two runs, from decoder messages.
import re
# shutil.which finds ffmpeg and ffprobe.
import shutil
# signal sends the Stop signal.
import signal
# subprocess makes clips and runs the worker.
import subprocess
# sys edits the import path and names this Python.
import sys
# tempfile gives a throw-away folder.
import tempfile
# time waits for the stand-in tools to start.
import time
# unittest is the test framework.
import unittest
# patch.object swaps a function for the length of a test.
from unittest import mock

# The project folder and its sources.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
sys.path.insert(0, str(SRC / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
# The module under test.
import media_analysis as analysis
# Runs a compiled Swift check and sees that it leaves no preference file.
import preference_guard

# Which parts of this file can run here.
TOOLS = shutil.which('ffmpeg') and shutil.which('ffprobe')
# The Swift compiler comes with the developer tools.
SWIFTC = Path('/usr/bin/xcrun').exists()


def stand_in(folder, name, body):
    """Write a stand-in tool: a small Python program called like the real one."""
    # The file takes the tool's own name so that a folder of them can stand in for FFmpeg.
    path = Path(folder, name)
    # The first line makes it a program run by this same Python.
    path.write_text(f'#!{sys.executable}\nimport os, sys, time\n{body}', encoding='utf-8')
    # Make it runnable.
    path.chmod(0o755)
    return str(path)


def frame_line(number, held='videotoolbox_vld', field='P', kind='P'):
    """A line as FFmpeg's showinfo writes it for one picture."""
    # Only the parts the app reads need to be exact.
    return (f'[Parsed_showinfo_1 @ 0x1] [info] n:{number:4d} pts: {number * 33} pts_time:{number * 0.033:.3f}   '
            f'duration:     33 duration_time:0.033   fmt:{held} cl:left sar:1/1 s:320x180 i:{field} iskey:0 type:{kind} ')


class Fallback(unittest.TestCase):
    """The hardware result is used only when nothing at all is doubtful. Stand-in tools: no media tools needed."""

    # Runs hardware_frames with a stand-in log, packet count and exit status.
    def hardware(self, lines, packets='3', status=0):
        # The stand-ins live only for this call.
        with tempfile.TemporaryDirectory() as folder:
            # The log the stand-in FFmpeg writes.
            text = ''.join(f'{line}\n' for line in lines)
            # FFmpeg writes the log; FFprobe prints the packet count.
            tools = {'ffmpeg': stand_in(folder, 'ffmpeg', f'sys.stderr.write({text!r})\nsys.exit({status})\n'),
                     'ffprobe': stand_in(folder, 'ffprobe', f'print({packets!r})\n')}
            # find() returns the stand-ins.
            with mock.patch.object(analysis, 'find', tools.__getitem__):
                # None means the run was refused.
                found = analysis.hardware_frames('x', {'index': 0, 'codec_name': 'hevc'}, lambda seconds: None)
            # Whatever the outcome, no tool is left behind.
            self.assertEqual(analysis.children, [])
            # Handed to the test to judge.
            return found

    # Three pictures, one of each interlace mark.
    good = (frame_line(0, kind='I'), frame_line(1, field='T'), frame_line(2, field='B', kind='B'))

    # Types and interlace marks are read as FFprobe would report them.
    def test_a_clean_run_is_used(self):
        # A refused run would be None and fail here.
        types, scans, status, problems = self.hardware(self.good)
        # One picture of each type.
        self.assertEqual(dict(types), {'I': 1, 'P': 1, 'B': 1})
        # The same words the software check uses.
        self.assertEqual(dict(scans), {'progressive': 1, 'interlaced, top field first': 1,
                                       'interlaced, bottom field first': 1})
        # An accepted run has no messages by definition.
        self.assertEqual((status, problems), (0, []))

    # A subtitle header warning must not cost the speed.
    def test_a_warning_from_elsewhere_in_the_file_is_not_a_hardware_failure(self):
        # A warning from the container reader, not from a decoder.
        warning = '[matroska,webm @ 0x1] [warning] Could not find codec parameters for stream 4 (Subtitle)'
        # So the hardware figures are kept.
        self.assertIsNotNone(self.hardware((warning, *self.good)))

    # One line each of the kinds of trouble.
    def test_every_doubt_is_refused(self):
        # Each is added to an otherwise clean log.
        for line in ('[hevc @ 0x1] [error] Failed setup for format videotoolbox_vld: hwaccel initialisation failed.',
                     '[h264 @ 0x1] [error] hardware accelerator failed to decode picture',
                     '[hevc @ 0x1] [warning] Skipping a unit.',
                     '[vist#0:0/hevc @ 0x1] [dec:hevc @ 0x2] [warning] corrupt decoded frame',
                     '[AVHWFramesContext @ 0x1] [warning] hwaccel is short of surfaces',
                     '[null @ 0x1] [fatal] something'):
            # Names the failing line if one is accepted.
            with self.subTest(line):
                self.assertIsNone(self.hardware((*self.good, line)))

    # A clean log does not excuse a failed tool.
    def test_a_failed_exit_is_refused(self):
        self.assertIsNone(self.hardware(self.good, status=1))

    # FFmpeg falls back to software by itself; that is refused.
    def test_a_picture_not_from_the_hardware_is_refused(self):
        self.assertIsNone(self.hardware((self.good[0], frame_line(1, held='yuv420p'), self.good[2])))

    # Too many, too few, or no count at all.
    def test_a_count_that_differs_from_the_video_packets_is_refused(self):
        for packets in ('4', '2', '', 'N/A'):
            # Names the failing count.
            with self.subTest(packets):
                self.assertIsNone(self.hardware(self.good, packets=packets))

    # Nothing decoded is never a clean result.
    def test_no_pictures_is_refused(self):
        self.assertIsNone(self.hardware((), packets='0'))

    # The report then comes wholly from the software figures.
    def test_a_refused_run_is_repeated_whole_in_software(self):
        from collections import Counter
        # Figures that could only have come from software.
        software = mock.Mock(return_value=(Counter(I=7), Counter(progressive=7), 0, ['a message']))
        # The stage labels announced.
        said = []
        # Records each label and whether it is a repeat.
        status = lambda label, again=False: said.append((label, again)) or (lambda seconds: None)
        # One video track, not HDR.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'}], 'format': {}}
        # Facts from other tests are dropped.
        analysis.RECORD.reset()
        with mock.patch.object(analysis, 'hardware_frames', return_value=None), \
                mock.patch.object(analysis, 'software_frames', software):
            text = analysis.picture('x', movie, None, status)
        analysis.RECORD.reset()
        # Repeated once, whole.
        software.assert_called_once()
        # The software figure.
        self.assertIn('Frames decoded               : 7', text)
        # The software messages.
        self.assertIn('Software decoding messages   : 1', text)
        # First the hardware run, then the repeat.
        self.assertEqual([again for _, again in said], [False, True])
        # The person is told what is happening.
        self.assertIn('again in software', said[1][0])


@unittest.skipUnless(TOOLS, 'FFmpeg and FFprobe are needed')
class SameFindings(unittest.TestCase):
    """The report from the normal path (hardware where it is accepted) against the software-only report."""

    @classmethod
    # The clips are made once for the whole class.
    def setUpClass(cls):
        # Removed when the class is done.
        cls.folder = tempfile.TemporaryDirectory()
        # FFmpeg's moving test picture.
        source = ('-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30000/1001:d=6')
        # HDR10 colour marks, so that the brightness pass runs too.
        hdr = ('-c:v', 'libx265', '-pix_fmt', 'yuv420p10le', '-x265-params',
               'log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc', '-color_trc', 'smpte2084',
               '-color_primaries', 'bt2020', '-colorspace', 'bt2020nc')
        # Progressive, interlaced and HDR.
        recipes = {'progressive.mkv': ('-c:v', 'libx265', '-x265-params', 'log-level=error', '-pix_fmt', 'yuv420p10le'),
                   'progressive.ts': ('-c:v', 'libx264', '-pix_fmt', 'yuv420p'),
                   'interlaced.mkv': ('-vf', 'interlace', '-c:v', 'libx264', '-flags', '+ildct+ilme',
                                      '-x264-params', 'tff=1'),
                   'hdr.mkv': hdr}
        # Filled with the clips that could be made.
        cls.clips = []
        # One FFmpeg run for each recipe.
        for name, options in recipes.items():
            # The extension chooses the container.
            path = Path(cls.folder.name, name)
            # Not check=True: a missing encoder is allowed.
            made = subprocess.run((shutil.which('ffmpeg'), '-v', 'error', *source, *options, str(path)),
                                  capture_output=True, timeout=300)
            # A build of FFmpeg without one of these encoders leaves that clip out.
            if not made.returncode:
                cls.clips.append(path)
        # Damaged copies: overwritten stretches and single flipped bits.
        for path in list(cls.clips):
            # The undamaged bytes.
            data = path.read_bytes()
            # Heavy damage and a single flipped bit.
            for kind in ('patches', 'bit'):
                # A fixed seed, so every run damages the same places.
                copy, rnd = bytearray(data), random.Random(5)
                # Six patches, or one flipped bit.
                for _ in range(6 if kind == 'patches' else 1):
                    # Past the headers, so the file still opens.
                    at = rnd.randrange(len(copy) // 10, len(copy) - 2000)
                    if kind == 'patches':
                        copy[at:at + 1500] = bytes(rnd.randrange(256) for _ in range(1500))
                    else:
                        copy[at] ^= 4
                # Same container as the original.
                target = path.with_name(f'{path.stem}_{kind}{path.suffix}')
                target.write_bytes(copy)
                # Compared like the others.
                cls.clips.append(target)

    @classmethod
    # Removes every clip.
    def tearDownClass(cls):
        # Deletes the scratch folder.
        cls.folder.cleanup()

    # The picture report and its facts, as comparable values.
    def report(self, path, movie):
        analysis.RECORD.reset()
        # The same call for both runs.
        text = analysis.picture(str(path), movie, lambda seconds: None)
        # The figures the Properties view receives.
        facts = analysis.RECORD.document('picture')
        analysis.RECORD.reset()
        # Memory addresses differ between runs, and threaded decoding can print the same messages in another order,
        # so the messages themselves are left out; their number is compared.
        return [line for line in text.splitlines() if not re.match(r'    \[', line)], facts

    # The central promise of D-334.
    def test_the_findings_are_the_same(self):
        # At least one clip must have been made.
        self.assertTrue(self.clips)
        for path in self.clips:
            # Names the clip that differs.
            with self.subTest(path.name):
                # Both runs get the same description of the file.
                movie = analysis.probe(str(path))
                # Hardware where it is accepted.
                with mock.patch.object(analysis, 'hardware_frames', wraps=analysis.hardware_frames) as hardware:
                    normal = self.report(path, movie)
                # Only HEVC is ever handed to the hardware.
                self.assertEqual(hardware.called, movie['streams'][0]['codec_name'] == 'hevc')
                # Refusing every hardware run gives the software report.
                with mock.patch.object(analysis, 'hardware_frames', return_value=None):
                    software = self.report(path, movie)
                # Figure for figure and word for word.
                self.assertEqual(normal, software)

    # A folded message ('Last message repeated N times') would make the message count depend on thread timing.
    def test_software_decoding_asks_for_every_message(self):
        with mock.patch.object(analysis, 'start', side_effect=OSError('not run')) as started:
            with self.assertRaises(OSError):
                analysis.software_frames('any.ts', {'index': 0}, lambda seconds: None)
        command = started.call_args[0][0]
        self.assertEqual(command[command.index('-v') + 1], 'repeat+error')

    # Runs all three stages on a real clip.
    def test_a_clean_hevc_clip_really_uses_the_hardware(self):
        path = next(clip for clip in self.clips if clip.name == 'progressive.mkv')
        movie, found = analysis.probe(str(path)), []
        real = analysis.hardware_frames

        def watched(*arguments):
            found.append(real(*arguments))
            return found[-1]

        # The software decode must not run at all: the report is made from the hardware figures.
        with mock.patch.object(analysis, 'hardware_frames', watched), \
                mock.patch.object(analysis, 'software_frames', side_effect=AssertionError('software was used')):
            self.report(path, movie)
        self.assertEqual(len(found), 1)
        self.assertIsNotNone(found[0])
        self.assertEqual(sum(found[0][0].values()), 180)

    def test_damaged_prores_and_av1_are_checked_in_software(self):
        for name, options in (('prores.mov', ('-c:v', 'prores_ks')), ('av1.mkv', ('-c:v', 'libsvtav1'))):
            with self.subTest(name):
                path = Path(self.folder.name, name)
                made = subprocess.run((shutil.which('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                                       'testsrc2=s=640x360:r=25:d=4', *options, str(path)),
                                      capture_output=True, timeout=300)
                if made.returncode:
                    self.skipTest(f'this FFmpeg cannot make {name}')
                data, rnd = bytearray(path.read_bytes()), random.Random(5)
                for _ in range(8):
                    at = rnd.randrange(len(data) // 10, len(data) * 8 // 10)
                    data[at:at + 600] = bytes(rnd.randrange(256) for _ in range(600))
                path.write_bytes(data)
                movie = analysis.probe(str(path))
                with mock.patch.object(analysis, 'hardware_frames') as hardware, \
                        mock.patch.object(analysis, 'software_frames', wraps=analysis.software_frames) as software:
                    self.report(path, movie)
                hardware.assert_not_called()
                software.assert_called_once()

    def test_the_stages_report_states_and_results_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            # Picture and sound, so that every stage has work.
            clip = Path(folder, 'clip.mkv')
            subprocess.run((shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:d=4', '-c:v', 'mpeg4', '-c:a', 'ac3', str(clip)),
                           check=True, timeout=120)
            # Everything the worker would print.
            lines = []
            self.assertTrue(analysis.analyse(str(clip), {'scan', 'loudness', 'picture'}, emit=lines.append))
        # The state lines, decoded.
        states = [json.loads(line.split('=', 1)[1]) for line in lines if line.startswith('MEEDYA_ANALYSIS_STATE=')]
        # Every stage is announced before work begins.
        self.assertEqual([(s['stage'], s['state']) for s in states[:1]], [('scan', 'waiting')])
        # The scan reads the file twice when there is a Dolby track.
        for stage, passes in (('scan', 2), ('loudness', 1), ('picture', 1)):
            # This stage's states in order.
            mine = [s for s in states if s['stage'] == stage]
            self.assertEqual((mine[0]['state'], mine[-1]['state'], mine[-1]['passes']), ('waiting', 'done', passes))
            # A position is a share of the whole or unknown.
            self.assertTrue(all(s['fraction'] is None or 0 <= s['fraction'] <= 1 for s in mine))
        # Results come in the fixed order whichever stage finishes first.
        facts = [json.loads(line.split('=', 1)[1]) for line in lines if line.startswith('MEEDYA_ANALYSIS_FACTS=')]
        self.assertEqual([document['stage'] for document in facts], ['scan', 'loudness', 'picture'])
        # Nothing left running.
        self.assertEqual(analysis.children, [])

    # Asking FFmpeg for progress must not alter a figure.
    def test_loudness_progress_does_not_change_the_figures(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder, 'tone.mka')
            subprocess.run((shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:d=30',
                            '-c:a', 'ac3', str(clip)), check=True, timeout=120)
            # Collects the positions reported.
            movie, seconds = analysis.probe(str(clip)), []
            # Without progress, as before.
            plain = analysis.loudness(str(clip), movie, [])
            # With progress.
            watched = analysis.loudness(str(clip), movie, [], lambda label: seconds.append)
        analysis.RECORD.reset()
        # The same report.
        self.assertEqual(plain, watched)
        self.assertTrue(seconds)
        # The last position is near the end of the sound.
        self.assertAlmostEqual(seconds[-1], 30, delta=1)


class Stop(unittest.TestCase):
    """Stop ends the tools of every stage. The stand-in tools never finish by themselves."""

    # Stop is sent while every stage has a tool running.
    def test_stop_ends_all_three_stages(self):
        with tempfile.TemporaryDirectory() as folder:
            # Each stand-in leaves a file named after its process number.
            pids = Path(folder, 'pids')
            # Empty until a tool starts.
            pids.mkdir()
            # What the stand-in FFprobe says about the file.
            movie = {'format': {'duration': '60'}, 'streams': [
                {'index': 0, 'codec_type': 'video', 'codec_name': 'hevc'},
                {'index': 1, 'codec_type': 'audio', 'codec_name': 'aac'}]}
            # Note the process number, then wait far longer than the test.
            forever = f'open(os.path.join({str(pids)!r}, str(os.getpid())), "w").close()\ntime.sleep(120)\n'
            # Describes the file when asked, and otherwise hangs.
            stand_in(folder, 'ffprobe', f'if "-show_format" in sys.argv:\n    print({json.dumps(movie)!r})\n'
                                        f'    sys.exit()\n{forever}')
            # Every FFmpeg run hangs.
            stand_in(folder, 'ffmpeg', forever)
            # The stand-ins are chosen as a person would choose another FFmpeg.
            environment = dict(os.environ, MEEDYA_FFMPEG_DIR=folder, HOME=folder, PYTHONDONTWRITEBYTECODE='1')
            # The worker as the app starts it.
            process = subprocess.Popen((sys.executable, '-B', str(SRC / 'engine' / 'media_analysis.py'), 'x',
                                        'scan,loudness,picture'), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, env=environment)
            # The worker is killed if anything here fails.
            try:
                # The scan's packet listing, the loudness run, the hardware run and its packet count: all at once.
                deadline = time.monotonic() + 60
                # Poll rather than guess how long starting takes.
                while len(list(pids.iterdir())) < 4 and time.monotonic() < deadline:
                    time.sleep(0.1)
                # The process numbers.
                started = [int(path.name) for path in pids.iterdir()]
                # All stages really were running together.
                self.assertEqual(len(started), 4)
                # What the app's Stop button sends.
                process.send_signal(signal.SIGTERM)
                # Ends when the worker and its tools have closed the pipe.
                output = process.communicate(timeout=30)[0]
            finally:
                if process.poll() is None:
                    process.kill()
            # 130 is the worker's status for stopped.
            self.assertEqual(process.returncode, 130, output)
            # No report is printed for a stopped stage.
            self.assertNotIn('MEEDYA_ANALYSIS=', output)
            # No software repeat was started by the stopped hardware run, and no tool is left.
            self.assertEqual(len(list(pids.iterdir())), 4)
            # Signal 0 only asks whether the process still exists.
            for pid in started:
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class Display(unittest.TestCase):
    """The stage rows and the time left, with a clock the check controls."""

    # Compiles the check and runs it.
    def test_the_stage_rows_and_time_left(self):
        with tempfile.TemporaryDirectory() as folder:
            # Where the compiled check goes.
            program = Path(folder, 'analysis-progress-check')
            # The new file with only what it needs.
            built = subprocess.run(
                ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
                 '-target', f'{os.uname().machine}-apple-macos13.0', '-module-cache-path', str(Path(folder, 'cache')),
                 str(SRC / 'apple' / 'AnalysisProgress.swift'), str(SRC / 'apple' / 'ProgressEstimate.swift'),
                 str(SRC / 'apple' / 'SettingsStore.swift'), str(ROOT / 'tests' / 'analysis_progress_check.swift'),
                 '-o', str(program)], capture_output=True, text=True, timeout=900)
            # Show the end of the compiler's output if it fails.
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            # Also checks that no preference file is left.
            ran = preference_guard.run(self, [program], timeout=120)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn('DONE', ran.stdout)


if __name__ == '__main__':
    unittest.main()
