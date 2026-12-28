# Check the input types added in P36 (metadata-and-formats D, E.1 step 13 first half).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Real FFmpeg runs on generated files, each copied to MKV, MP4 and MOV by the plain copy.

The expected table is what was measured on 2 December 2026 (FFmpeg 9.0.2). A refusal is a plain message at planning,
before anything is saved. `.nut` to MP4 is not a refusal: it stops at the check and is the fault F12 (P38).
"""
# Path builds the fixture folder and repo paths.
from pathlib import Path
# shutil.which locates ffmpeg/ffprobe; shutil.copy renames fixtures by copying them under other extensions.
import shutil
# subprocess runs ffmpeg to generate the sample files and ffprobe to count audio bytes.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile makes the throw-away folder that holds every generated file.
import tempfile
# unittest is the test framework.
import unittest

# Put src/ first on the import path so plain_copy and remux_helper load.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path so the broadcast_fixtures helper loads.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that writes small MPEG transport-stream and program-stream sample files.
import broadcast_fixtures as fixtures
# plain_copy holds the table of accepted input extensions (OTHER_INPUTS).
import plain_copy
# remux_helper is the worker; copy_plain is the plain copy these tests drive.
import remux_helper as worker

# Truthy only when both ffmpeg and ffprobe are installed; otherwise the encoder list is skipped.
FFMPEG = shutil.which('ffmpeg') and shutil.which('ffprobe')
# ffmpeg input options: a 3 second 640x360 25 fps test-pattern picture from the lavfi virtual source.
VIDEO = ('-f', 'lavfi', '-i', 'testsrc=s=640x360:r=25:d=3')
# ffmpeg input options: a 3 second 440 Hz sine tone at 48 kHz from the lavfi virtual source.
SOUND = ('-f', 'lavfi', '-i', 'sine=f=440:d=3:r=48000')
# Expected results used in the tables below: the copy works, or is refused with a plain message.
OK, NO = 'ok', 'refused'


# List the encoders this ffmpeg build has, so optional codecs (VP9, AV1) are only used when present.
def encoders():
    # Run 'ffmpeg -encoders' and capture its text; stdout only, errors are ignored.
    text = subprocess.run(('ffmpeg', '-hide_banner', '-encoders'), capture_output=True, text=True).stdout
    # Encoder rows start with a space; the second word is the encoder name. A set comprehension collects the names.
    return {line.split()[1] for line in text.splitlines() if line.startswith(' ') and len(line.split()) > 1}


# Run ffmpeg once to generate a sample file; 'command' holds the input and codec options for it.
def make(command, path):
    # -v error keeps it quiet, -y overwrites, -nostdin stops it reading the keyboard; check=True raises if it fails.
    subprocess.run(('ffmpeg', '-v', 'error', '-y', '-nostdin', *command, str(path)), check=True)


# Tests that every newly accepted input type (transport streams, DVD-style program streams, F4V, DivX, DV, NUT, IVF,
# OBU/AV1, Wave64, RF64, BWF) copies to MKV, MP4 and MOV exactly as measured on 2 December 2026, or is refused plainly.
# They protect the input list (P36) from silently accepting files that then fail late.
class NewInputTests(unittest.TestCase):
    @classmethod
    # Build all the sample media once for the whole class, because generating them costs several seconds each.
    def setUpClass(cls):
        # Every sample is made with FFmpeg; without it say so and skip the class instead of erroring in make().
        if not FFMPEG:
            # SkipTest raised in setUpClass skips every test of the class.
            raise unittest.SkipTest('FFmpeg and FFprobe are needed')
        # A temporary folder object, kept so tearDownClass can delete it.
        cls.holder = tempfile.TemporaryDirectory()
        # The same folder as a Path for building file names.
        cls.folder = Path(cls.holder.name)
        # Names of installed encoders, or an empty set when ffmpeg is missing (so the optional files are simply not made).
        have = encoders() if FFMPEG else set()
        # Make a short MPEG transport stream (a.ts) with the shared fixture helper.
        fixtures.make_transport(cls.folder / 'a.ts')
        # The other extensions that name the same kind of file (AVCHD m2t, tp, trp).
        for name in ('a.m2t', 'a.tp', 'a.trp'):
            # Copy the transport stream under each other extension; only the name differs.
            shutil.copy(cls.folder / 'a.ts', cls.folder / name)
        # Make a short MPEG program stream (p.vob), the DVD style container.
        fixtures.make_program(cls.folder / 'p.vob')
        # The program-stream aliases: HD DVD evob, camcorder mod, and DVD-VR vro.
        for name in ('p.evob', 'p.mod', 'p.vro'):
            # Same bytes under each alias name.
            shutil.copy(cls.folder / 'p.vob', cls.folder / name)
        # JVC camcorder .tod is a transport stream, not a program stream (D-511): same bytes as a.ts.
        shutil.copy(cls.folder / 'a.ts', cls.folder / 'p.tod')
        # F4V (Flash MP4): H.264 video and AAC audio written with the f4v muxer.
        make((*VIDEO, *SOUND, '-c:v', 'libx264', '-c:a', 'aac', '-f', 'f4v'), cls.folder / 'x.f4v')
        # DivX is an AVI with MPEG-4 part 2 video and MP3 audio, so it is written as AVI and named .divx.
        make((*VIDEO, *SOUND, '-c:v', 'mpeg4', '-c:a', 'libmp3lame', '-f', 'avi'), cls.folder / 'x.divx')
        # DV (digital camcorder) video, 720x480 at 29.97 fps, needs its own picture source line.
        make(('-f', 'lavfi', '-i', 'testsrc=s=720x480:r=30000/1001:d=3', *SOUND, '-c:v', 'dvvideo', '-pix_fmt',
              # 4:1:1 pixel layout and 16-bit stereo PCM sound, in the raw dv container.
              'yuv411p', '-c:a', 'pcm_s16le', '-ac', '2', '-f', 'dv'), cls.folder / 'x.dv')
        # NUT container with H.264 and FLAC, the case behind fault F12.
        make((*VIDEO, *SOUND, '-c:v', 'libx264', '-c:a', 'flac', '-f', 'nut'), cls.folder / 'x.nut')
        # Wave-family audio: Wave64, RF64 and BWF (all PCM sound; BWF is plain WAV with another name).
        for ext, fmt in (('w64', 'w64'), ('rf64', 'wav'), ('bwf', 'wav')):
            # Write the PCM sound; RF64 is a WAV forced into its 64-bit-size form with -rf64 always, the others add no flag.
            make((*SOUND, '-c:a', 'pcm_s16le', '-f', fmt, *(('-rf64', 'always') if ext == 'rf64' else ())),
                 cls.folder / f'x.{ext}')
        # VP9 in an IVF file, only when libvpx-vp9 is available.
        if 'libvpx-vp9' in have:
            # 500 kbit/s VP9 so the file is small but valid.
            make((*VIDEO, '-c:v', 'libvpx-vp9', '-b:v', '500k', '-f', 'ivf'), cls.folder / 'vp9.ivf')
        # AV1 samples need the SVT-AV1 encoder.
        if 'libsvtav1' in have:
            # AV1 in IVF.
            make((*VIDEO, '-c:v', 'libsvtav1', '-f', 'ivf'), cls.folder / 'av1.ivf')
            # AV1 as a raw OBU stream (no container).
            make((*VIDEO, '-c:v', 'libsvtav1', '-f', 'obu'), cls.folder / 'x.obu')
            # The same OBU bytes under the .av1 name.
            shutil.copy(cls.folder / 'x.obu', cls.folder / 'x.av1')

    # Delete the generated files when the class is done.
    @classmethod
    def tearDownClass(cls):
        # Removes the temporary folder and everything in it.
        cls.holder.cleanup()

    # Helper: plain-copy one generated file to a new name with the given extension, in a fresh folder.
    def copy(self, name, extension):
        # mkdtemp makes a unique sub-folder so repeated copies never collide; the output keeps the source name plus extension.
        out = Path(tempfile.mkdtemp(dir=self.folder)) / f'{name}{extension}'
        # copy_plain returns the user message; the do-nothing lambda swallows progress lines. Raises RuntimeError on refusal.
        return worker.copy_plain(self.folder / name, out, lambda line: None), out

    # Helper: for each file in the table, copy it to .mkv, .mp4 and .mov and compare with the expected result.
    def check(self, table):
        # Each table row is a file name and a tuple of results in the order MKV, MP4, MOV.
        for name, expected in table.items():
            # A file that could not be generated (missing encoder) is skipped, not failed.
            if not (self.folder / name).exists():
                # Move to the next table row.
                continue
            # Pair each output extension with its expected result.
            for extension, result in zip(('.mkv', '.mp4', '.mov'), expected):
                # subTest reports each name and extension separately so one bad cell does not hide others.
                with self.subTest(name=name, extension=extension):
                    # Expected to copy.
                    if result == OK:
                        # Do the plain copy; a refusal would raise here and fail the test.
                        message, out = self.copy(name, extension)
                        # The output file must exist.
                        self.assertTrue(out.exists())
                        # The worker's success message must say the copy was saved and checked.
                        self.assertIn('Saved and verified', message)
                    # Expected to be refused.
                    else:
                        # The copy must raise RuntimeError.
                        with self.assertRaises(RuntimeError) as caught:
                            # Run the copy that is expected to fail.
                            self.copy(name, extension)
                        # The refusal text must say it cannot be done without re-encoding, which is the plain message shown at planning.
                        self.assertIn('without re-encoding', str(caught.exception))

    # Scenario: transport-stream names (m2t, tp, trp) and program-stream names (evob, mod, vro) plus the .tod transport stream go to all three outputs.
    # A failure means one of those extensions is no longer treated as copyable media.
    def test_names_of_transport_and_program_streams_copy_to_every_output(self):
        # Every listed name must copy to MKV, MP4 and MOV.
        self.check({name: (OK, OK, OK) for name in
                    ('a.m2t', 'a.tp', 'a.trp', 'p.evob', 'p.mod', 'p.tod', 'p.vro')})

    # Test method: F4V and DivX copy to every output.
    def test_f4v_and_divx_copy_to_every_output(self):
        # Scenario: F4V and DivX files copy everywhere. A failure means those formats were wrongly refused or fail the check.
            # Check both file names.
            self.check({'x.f4v': (OK, OK, OK), 'x.divx': (OK, OK, OK)})

    # Test method: DV, VP9 and AV1 go only to outputs that can hold them.
    def test_dv_and_vp9_and_av1_in_the_outputs_that_can_hold_them(self):
        # Scenario: DV only goes to MKV; VP9 and AV1 go to MKV and MP4 but not MOV. A failure means the container limits
        # (what MP4 and MOV can hold without re-encoding) were mis-detected.
        self.check({'x.dv': (OK, NO, NO), 'vp9.ivf': (OK, OK, NO), 'av1.ivf': (OK, OK, NO),
                    'x.obu': (OK, OK, NO), 'x.av1': (OK, OK, NO)})

    # Scenario: Wave64, RF64 and BWF go to MKV and MOV but not MP4, which cannot hold them. A failure means the refusal
    # rule for these sound formats changed.
    def test_wave_family_audio_copies_to_mkv_and_mov_and_is_refused_for_mp4(self):
        # Check each wave-family name.
        self.check({name: (OK, NO, OK) for name in ('x.w64', 'x.rf64', 'x.bwf')})

    # Scenario: the NUT file with FLAC sound copies to MKV and MP4 with no sound lost, and is refused for MOV. A failure
    # means F12 is back: the last piece of sound is dropped and the check fails.
    def test_nut_with_flac_copies_to_mkv_and_mp4_with_every_byte_of_sound(self):
        """F12 (#86): writing MP4 straight from NUT dropped the last piece of sound and failed the check."""
        # Helper: total size in bytes of every audio packet in a file, a measure of how much sound it holds.
        def sound_bytes(path):
            # ffprobe lists the size of each audio packet, one per line, in CSV form without headers.
            text = subprocess.run(('ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'packet=size',
                                   '-of', 'csv=p=0', str(path)), capture_output=True, text=True).stdout
            # Add up the packet sizes; text.split() splits on whitespace so each line is one number.
            return sum(int(line) for line in text.split())

        # Check both outputs that the copy is allowed to make.
        for extension in ('.mkv', '.mp4'):
            # Report each extension separately in test output.
            with self.subTest(extension=extension):
                # Copy NUT to this container.
                message, out = self.copy('x.nut', extension)
                # The copy must be reported as saved and verified.
                self.assertIn('Saved and verified', message)
                # The output must hold exactly the same number of sound bytes as the source: none dropped.
                self.assertEqual(sound_bytes(out), sound_bytes(self.folder / 'x.nut'))
        # MOV cannot hold FLAC, so the copy must raise RuntimeError.
        with self.assertRaises(RuntimeError) as caught:
            # Attempt the copy; the raise is expected.
            self.copy('x.nut', '.mov')
        # The message must name the no-re-encode rule.
        self.assertIn('without re-encoding', str(caught.exception))

    # Scenario: every new extension is in plain_copy's accepted set and is also listed in the app's Swift code and the
    # Info.plist text in BuildApp.command. A failure means the app would not let the user choose that file, or macOS would
    # not offer to open it.
    def test_every_new_name_is_accepted_and_listed_for_the_app(self):
        # The 19 new extensions added by P36.
        added = {'.m2t', '.tp', '.trp', '.evo', '.evob', '.mod', '.tod', '.vro', '.wtv', '.f4v', '.divx', '.dv',
                 '.nut', '.ivf', '.obu', '.av1', '.w64', '.rf64', '.bwf'}
        # The worker's accepted-input set must contain all of them (subset check).
        self.assertLessEqual(added, plain_copy.OTHER_INPUTS)
        # Text of the app's main Swift file, searched for the quoted extension names.
        swift = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text()
        # Text of BuildApp.command, which contains the Info.plist document types.
        plist = (Path(__file__).resolve().parents[1] / 'BuildApp.command').read_text()
        # Check each extension in both places.
        for extension in added:
            # The Swift file lists it without the leading dot, in quotes.
            self.assertIn(f'"{extension[1:]}"', swift, extension)
            # The plist lists it as a <string> entry.
            self.assertIn(f'<string>{extension[1:]}</string>', plist, extension)

    # Scenario: ask the worker what outputs it offers for a transport-stream file. A failure means the app would show
    # no output choices for the new name (an empty result).
    def test_the_app_offers_outputs_for_a_new_name(self):
        # Probe the sample and build the queue inspection the app shows; the result is an empty value when nothing is offered.
        info = worker.queue_inspection(worker.probe(self.folder / 'a.m2t'), str(self.folder / 'a.m2t'))
        # The inspection must not be empty; its content is shown if it fails.
        self.assertTrue(info, info)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
