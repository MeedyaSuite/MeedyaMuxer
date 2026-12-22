# Camcorder .MOD, .TOD and .EVOB files are opened as MPEG program streams, never guessed from the name (D-510).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Pure tests of the argument rewriting, plus a check that the wrapper really sits on subprocess.Popen and a fake program
# shows the arguments it was started with. No real FFmpeg is needed.
from pathlib import Path
import os
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import input_format
import remux_helper  # noqa: F401  (importing the worker installs the wrapper, as at run time)
import media_analysis  # noqa: F401


# Test class: the rewriting of FFmpeg and FFprobe commands.
class InputFormatTests(unittest.TestCase):
    # Scenario: each of the three camcorder names gets -f mpeg in front of -i, in any letter case.
    # A failure means FFmpeg could again guess a camcorder file wrongly from its name.
    def test_the_three_names_get_the_option_before_the_input(self):
        # Each name, in lower and upper case.
        for name in ('a.mod', 'A.MOD', 'b.tod', 'c.EVOB', '/x y/clip.Mod'):
            # An ffmpeg command with the input in the middle.
            result = input_format.with_input_format(['ffmpeg', '-nostdin', '-i', name, '-c', 'copy', 'out.mkv'])
            # The option sits directly before -i.
            self.assertEqual(result, ['ffmpeg', '-nostdin', '-f', 'mpeg', '-i', name, '-c', 'copy', 'out.mkv'])

    # Scenario: other names are never touched, and the same list object comes back.
    # A failure means behaviour changed for ordinary files.
    def test_other_names_are_unchanged(self):
        # Names that look close but are not on the list.
        for name in ('a.mkv', 'a.mp4', 'a.vob', 'a.mpg', 'a.modx', 'mod', 'a.mod.mkv', 'a.ts'):
            # The command.
            command = ['ffmpeg', '-i', name, 'out.mkv']
            # Returned as it is.
            self.assertIs(input_format.with_input_format(command), command)

    # Scenario: only FFmpeg and FFprobe commands change; the output name .mod is never an input.
    # A failure means another program, or an output file, was altered.
    def test_only_inputs_of_ffmpeg_and_ffprobe_change(self):
        # Another program with -i is left alone.
        other = ['mkvmerge', '-i', 'a.mod']
        # Unchanged.
        self.assertIs(input_format.with_input_format(other), other)
        # A .mod OUTPUT (no -i before it) is not an input.
        out = ['ffmpeg', '-i', 'in.mkv', 'out.mod']
        # Unchanged.
        self.assertIs(input_format.with_input_format(out), out)
        # A shell string is left alone.
        self.assertEqual(input_format.with_input_format('ffmpeg -i a.mod'), 'ffmpeg -i a.mod')

    # Scenario: FFprobe takes the file as its last argument, or after -i; the private -fdk programs count too.
    # A failure means the probe, which is what failed in the Plus app, is not covered.
    def test_ffprobe_and_the_fdk_programs(self):
        # Last argument form.
        self.assertEqual(input_format.with_input_format(['/a/ffprobe-fdk', '-v', 'error', '-of', 'json', 'p.mod']),
                         ['/a/ffprobe-fdk', '-v', 'error', '-of', 'json', '-f', 'mpeg', 'p.mod'])
        # -i form.
        self.assertEqual(input_format.with_input_format(['ffprobe', '-i', 'p.tod', '-of', 'json']),
                         ['ffprobe', '-f', 'mpeg', '-i', 'p.tod', '-of', 'json'])
        # ffmpeg-fdk.
        self.assertEqual(input_format.with_input_format(['ffmpeg-fdk', '-i', 'p.evob']), ['ffmpeg-fdk', '-f', 'mpeg', '-i', 'p.evob'])

    # Scenario: several inputs each get their own option; a format the caller already named is respected.
    # A failure means a second camcorder input, or an explicit choice, was mishandled.
    def test_several_inputs_and_an_explicit_format(self):
        # Two camcorder inputs and one ordinary.
        self.assertEqual(input_format.with_input_format(['ffmpeg', '-i', 'a.mod', '-i', 'b.mkv', '-i', 'c.tod', 'o.mkv']),
                         ['ffmpeg', '-f', 'mpeg', '-i', 'a.mod', '-i', 'b.mkv', '-f', 'mpeg', '-i', 'c.tod', 'o.mkv'])
        # An explicit -f for this input is kept, with nothing added.
        explicit = ['ffmpeg', '-f', 'mpegts', '-i', 'a.mod', 'o.mkv']
        # Unchanged.
        self.assertIs(input_format.with_input_format(explicit), explicit)

    # Scenario: the wrapper really sits on subprocess, so a command started by any engine code is changed.
    # A failure means the wrapper is not installed when the worker is imported.
    def test_popen_is_wrapped(self):
        # A fake program called ffmpeg that prints the arguments it gets.
        with tempfile.TemporaryDirectory() as folder:
            # Its path.
            fake = Path(folder) / 'ffmpeg'
            # A shell script that prints its arguments one per line.
            fake.write_text('#!/bin/sh\nfor a in "$@"; do echo "$a"; done\n')
            # Make it runnable.
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            # Start it through subprocess.run like the engine does.
            shown = subprocess.run([str(fake), '-i', 'p.mod'], capture_output=True, text=True).stdout.split()
            # The option was added; and an ordinary name was not changed.
            self.assertEqual(shown, ['-f', 'mpeg', '-i', 'p.mod'])
            # An ordinary file.
            plain = subprocess.run([str(fake), '-i', 'p.mkv'], capture_output=True, text=True).stdout.split()
            # Unchanged.
            self.assertEqual(plain, ['-i', 'p.mkv'])


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
