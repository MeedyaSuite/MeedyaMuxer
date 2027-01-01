# Lossless companions of 7.1 sound: FLAC with the same speakers and ALAC marked 7.1 wide (#219, D-109, P2-A).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Purpose: end-to-end guard for the lossless companion tracks made from 7.1
# (eight-channel) sound: a FLAC copy with the same speakers and an ALAC copy
# labelled '7.1 wide', because ALAC has no plain 7.1 layout. It runs real
# FFmpeg jobs through remux_helper.run_native_job on generated files, checks
# the decoded samples are identical channel for channel, and (when swiftc is
# present) asks Apple's own reader how it sees the result. The simpler
# planning rules are covered by test_audio_companions.py.

"""Real FFmpeg on generated 24-bit 7.1 sound with a different tone in every channel. Apple's reader is a small
read-only program (tests/audio_read_check.swift) built once into a temporary folder; nothing is played."""
# array('i') holds decoded samples as signed 32-bit integers so channels can be compared exactly.
# Stand-in free space figures are used here, so this Mac's own forecast of clearable space is left out (D-633).
import os
os.environ["MEEDYA_CLEARABLE_SPACE"] = "0"
from array import array
# atexit removes the temporary build folder when the interpreter exits.
import atexit
# StringIO captures what the worker prints.
import io
# json.dumps is used to compare an empty plan with '[]'.
import json
# Path for file locations.
from pathlib import Path
# shutil.which finds tools; shutil.rmtree/disk_usage are used too.
import shutil
# subprocess runs ffmpeg and the Apple reader.
import subprocess
# sys.path is edited below, and sys.stdout is patched in job().
import sys
# Scratch folders.
import tempfile
# Standard-library test runner.
import unittest
# patch replaces functions or streams for the length of a with-block.
from unittest.mock import patch

# Repository src/ on the import path (parents[1] of tests/x.py is the repo root).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The worker under test.
import remux_helper as worker

# ffmpeg path, or None when not installed (the test class is then skipped).
FFMPEG = shutil.which('ffmpeg')
# Swift compiler path, or None; without it the Apple-reader checks are skipped.
SWIFTC = shutil.which('swiftc')
# Source of the small read-only Apple reader program.
READER = Path(__file__).with_name('audio_read_check.swift')
# The five accepted values of the 'what to do with 7.1' setting.
FALLBACKS = worker.SPEAKER_FALLBACKS
# Apple's tag for FLAC and PCM 7.1 (WAVE_7_1) and for ALAC's 7.1 wide (MPEG_7_1_C), read back from the files.
WAVE_7_1, MPEG_7_1_C = 0xBD0008, 0x7F0008
# ALAC's own channel order for 7.1 wide (C Lc Rc L R Ls Rs LFE), as places in FFmpeg's order (FL FR FC LFE BL BR FLC FRC).
ALAC_ORDER = [2, 6, 7, 0, 1, 4, 5, 3]
# One-slot cache for the built reader program (None inside when the build failed).
_reader = []


# Run a command (arguments are converted to str so Paths work), raising
# CalledProcessError on a non-zero exit. Returns the captured stdout bytes.
def run(*arguments):
    # check=True raises on failure; capture_output keeps ffmpeg's output out of the test log.
    return subprocess.run(list(map(str, arguments)), check=True, capture_output=True).stdout


# Compile tests/audio_read_check.swift once per run and return the program's
# path, or None when swiftc is missing or the build failed. Side effects: a
# temporary folder that is deleted at exit; one swiftc process.
def reader():
    """Build Apple's read-only reader once. None when swiftc is missing."""
    # No compiler: callers skip the Apple checks.
    if not SWIFTC:
        # Without swiftc there is no reader to build, so callers get None and skip the Apple checks.
        return None
    # Build only on the first call.
    if not _reader:
        # prefix makes the folder easy to recognise if it is ever left behind.
        folder = tempfile.TemporaryDirectory(prefix='audioread-')
        # Delete the folder when Python exits (the binary is needed until then).
        atexit.register(folder.cleanup)
        # Where the compiled reader will live.
        binary = Path(folder.name, 'AudioReadCheck')
        # -parse-as-library because the file has no top-level code; -O optimises; a private module cache avoids touching the user's.
        built = subprocess.run((SWIFTC, '-parse-as-library', '-O', '-module-cache-path', str(Path(folder.name, 'cache')),
                                str(READER), '-o', str(binary)), capture_output=True, text=True)
        # Remember the binary, or None if compilation failed, so a failure is not retried.
        _reader.append(binary if built.returncode == 0 else None)
    # The cached result.
    return _reader[0]


# Run Apple's reader on one audio track of a file. Returns (text report, samples
# as an array of signed 32-bit ints). Raises RuntimeError if the reader fails
# (meaning Apple's framework could not open the file or track).
def apple_reads(path, track):
    """What Apple's reader says about audio track number track (from 0) and its decoded samples: (text, samples)."""
    # The raw sample dump is written to a throw-away folder.
    with tempfile.TemporaryDirectory() as folder:
        # Reader writes decoded samples here.
        out = Path(folder, 'samples.raw')
        # 120 s cap so a hung reader cannot stall the test run.
        said = subprocess.run((str(reader()), str(path), str(out), str(track)), capture_output=True, text=True,
                              timeout=120)
        # A non-zero exit means Apple could not read the file: report both streams.
        if said.returncode:
            # Report both streams so the reason Apple refused the file is visible in the test failure.
            raise RuntimeError(f'Apple could not read {path}: {said.stdout} {said.stderr}')
        # 'i' is a signed C int (32 bits on this platform).
        samples = array('i')
        # Load the raw bytes into the array (must happen before the folder is deleted).
        samples.frombytes(out.read_bytes())
    # Return the reader's text report and the decoded samples loaded above.
    return said.stdout, samples


# Pull the numeric Core Audio channel-layout tag out of the reader's report
# (line 'decoded layout: ... tag=<n> ...'). Raises StopIteration if the line is
# missing.
def layout_tag(text):
    # First line starting with the marker.
    line = next(line for line in text.splitlines() if line.startswith('decoded layout:'))
    # Text after 'tag=' up to the next space, read as an integer.
    return int(line.split('tag=')[1].split()[0])


# Decode one stream of a file with FFmpeg to raw 32-bit samples (interleaved
# channels). Returns an array('i'). Used to prove two files hold identical sound.
def decoded(path, index, audio_filter=None):
    """The samples of one stream decoded to 32-bit integers, in the stream's own channel order."""
    # Optional audio filter, as extra ffmpeg arguments.
    filters = ('-af', audio_filter) if audio_filter else ()
    # Destination array of signed 32-bit ints.
    samples = array('i')
    # pcm_s32le in a raw s32le file gives little-endian 32-bit samples on stdout ('-'); 32 bits holds 24-bit sound without loss.
    samples.frombytes(run(FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', f'0:{index}', *filters,
                          '-c:a', 'pcm_s32le', '-f', 's32le', '-'))
    # Return the decoded samples as a 32-bit integer array.
    return samples


# Extract one channel from interleaved samples: every 'count'-th sample
# starting at 'number' (extended slice). Returns an array.
def channel(samples, number, count=8):
    # Extended slice start:stop:step with step=count picks one channel out of interleaved samples (ch0 ch1 ... ch7 ch0 ch1 ...).
    return samples[number::count]


# Generate a WAV file where each channel carries its own sine tone (300 Hz plus
# 170 Hz per channel), so a channel moved to the wrong place changes the data.
# Raises CalledProcessError if ffmpeg fails.
def make_wav(path, channels=8, layout='7.1', bits=24, seconds=2):
    """A different steady tone in every channel, so that a channel in the wrong place shows."""
    # ffmpeg input arguments, one tone source per channel.
    inputs = []
    # One mono sine source per channel.
    for number in range(channels):
        # Each channel gets a different frequency (300 Hz plus 170 Hz per channel), so a swapped channel shows up as different data.
        inputs += ['-f', 'lavfi', '-i', f'sine=frequency={300 + number * 170}:sample_rate=48000:duration={seconds}']
    # Filter-graph labels of every input, e.g. '[0:a][1:a]...'.
    joined = ''.join(f'[{number}:a]' for number in range(channels))
    # amerge combines the mono inputs into one multichannel stream; channelmap names the speakers; pcm_s24le/pcm_s32le sets the bit depth.
    run(FFMPEG, '-v', 'error', '-y', *inputs, '-filter_complex',
        f'{joined}amerge=inputs={channels},channelmap=channel_layout={layout}', '-c:a', f'pcm_s{bits}le', path)


# Make a 2 s test movie: generated picture plus the audio of 'wav' encoded as
# 'codec', with an optional title (stored as the track's handler name and title)
# and an optional second audio file encoded as AC-3. The container follows the
# file extension of 'path'. Raises CalledProcessError if ffmpeg fails.
def make_clip(path, wav, codec, title=None, extra=(), second=None, video='libx264'):
    """A short picture with the sound in wav, named by the file's extension. second adds another audio file."""
    # Input 0 is a generated test picture (testsrc2, 320x180, 24 fps, 2 s); input 1 is the audio file.
    command = [FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2',
               '-i', wav]
    # Optional input 2: a second audio file.
    if second:
        # Add the second audio file as ffmpeg input number 2.
        command += ['-i', second]
    # Map picture and audio(s); yuv420p keeps the video playable everywhere; language is set so titles read 'English'.
    command += ['-map', '0:v', '-map', '1:a', *(('-map', '2:a') if second else ()), '-c:v', video,
                '-pix_fmt', 'yuv420p', '-c:a:0', codec, '-metadata:s:a:0', 'language=eng']
    # FLAC must be told to keep 24 bits (it would otherwise pick 16 or 32 from the input format).
    if codec == 'flac':
        # Keep 24 significant bits in the 32-bit sample format so FLAC stores the true 24-bit depth.
        command += ['-sample_fmt:a:0', 's32', '-bits_per_raw_sample:a:0', '24']
    # Encode the second track as AC-3 384 kbit/s, a typical lossy companion in the same file.
    if second:
        # Second track: AC-3 at 384 kbit/s, labelled English, a lossy neighbour for the companion tests.
        command += ['-c:a:1', 'ac3', '-b:a:1', '384k', '-metadata:s:a:1', 'language=eng']
    # The title appears both as handler name and as the title tag, since containers differ in which one they keep.
    if title:
        # Both the handler name and the title tag are set, since MP4 and MOV keep one and Matroska the other.
        command += ['-metadata:s:a:0', f'handler_name={title}', '-metadata:s:a:0', f'title={title}']
    # Extra arguments (if any) come after the standard ones, then the output path.
    run(*command, *extra, path)


# All streams of a file as the worker's probe reports them (list of dicts).
def tracks(path):
    # Return the list of stream dictionaries from the worker's own ffprobe wrapper.
    return worker.probe(path)['streams']


# Protects the 7.1 lossless companion feature (#219, D-109, P2-A): a 7.1 track
# gets a FLAC copy with exact speakers and an ALAC copy labelled '7.1 wide'
# with every channel kept bit for bit; 5.1 and stereo behave as before; 32-bit
# and Auro-3D sources are handled safely; MOV never gets FLAC; the user is
# told the plan and the disk space needed before anything is written. A
# failure means lossless audio could be mislabelled, lose a channel, or get
# silently downmixed. Needs ffmpeg and ffprobe; Apple checks need swiftc.
@unittest.skipUnless(FFMPEG and shutil.which('ffprobe'), 'FFmpeg is required')
class SevenPointOneCompanionTests(unittest.TestCase):
    # Generate all the source files once for the class (they are slow to make).
    @classmethod
    def setUpClass(cls):
        # Folder for every generated file.
        cls.folder = Path(tempfile.mkdtemp(prefix='companions219-'))
        # Delete it afterwards; True ignores errors.
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        # 24-bit 7.1 tones.
        wav = cls.folder / 'seven-one.wav'
        # Write the 24-bit 7.1 tone file.
        make_wav(wav)
        # 32-bit 7.1 tones.
        wav32 = cls.folder / 'seven-one-32.wav'
        # Write the 32-bit 7.1 tone file (for the deep-source tests).
        make_wav(wav32, bits=32)
        # 24-bit 5.1 tones.
        wav51 = cls.folder / 'five-one.wav'
        # Write the 5.1 tone file (six channels).
        make_wav(wav51, channels=6, layout='5.1')
        # 24-bit stereo tones.
        stereo = cls.folder / 'two.wav'
        # Write the stereo tone file (two channels).
        make_wav(stereo, channels=2, layout='stereo')
        # PCM 7.1 in MOV stands in for a lossless track whose speakers are known: FFmpeg's TrueHD encoder cannot
        # make 7.1 and Matroska does not keep PCM speaker names. The Atmos name is in the track's handler name.
        # Plain 24-bit 7.1 PCM in MOV.
        cls.plain = cls.folder / 'plain.mov'
        # Plain PCM 7.1 clip with no special title.
        make_clip(cls.plain, wav, 'pcm_s24le')
        # Same, but titled as a Dolby Atmos TrueHD 7.1 track.
        cls.atmos = cls.folder / 'atmos.mov'
        # Same sound titled as Dolby Atmos TrueHD, so title logic treats the track as an Atmos bed.
        make_clip(cls.atmos, wav, 'pcm_s24le', 'Dolby Atmos TrueHD 7.1')
        # 32-bit 7.1 PCM (must not go to Apple's 24-bit encoder).
        cls.deep = cls.folder / 'deep.mov'
        # 32-bit PCM clip: Apple's ALAC encoder is 24-bit only, so this must not go to it.
        make_clip(cls.deep, wav32, 'pcm_s32le')
        # 5.1 PCM.
        cls.five = cls.folder / 'five.mov'
        # 5.1 PCM clip.
        make_clip(cls.five, wav51, 'pcm_s24le')
        # Stereo PCM.
        cls.two = cls.folder / 'two.mov'
        # Stereo PCM clip.
        make_clip(cls.two, stereo, 'pcm_s24le')
        # 7.1 FLAC in Matroska.
        cls.flac_mkv = cls.folder / 'flac.mkv'
        # 7.1 FLAC clip in Matroska.
        make_clip(cls.flac_mkv, wav, 'flac')
        # 7.1 FLAC in MP4.
        cls.flac_mp4 = cls.folder / 'flac.mp4'
        # 7.1 FLAC clip in MP4.
        make_clip(cls.flac_mp4, wav, 'flac')
        # Kept for tests that build further clips from the 7.1 sound.
        cls.wav = wav

    # Helper: run one real remux job in-process and return (output path, captured
    # text, exit status). 'codecs' is the lossless companion list (e.g. ['alac']);
    # 'fallback' is the 7.1 setting; extra keyword arguments are added to the job
    # dict. Apple's ALAC encoder is forbidden here: using it raises AssertionError.
    def job(self, source, extension, codecs, fallback=None, name=None, **more):
        # Fresh folder per job so outputs never clash.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Output file; its extension picks the container.
        output = folder / (name or f'out.{extension}')
        # The job dictionary the app would send the worker.
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': codecs,
               # These tests are about the companion copies beside an original PCM track, so the PCM stays as it is (D-603 has its own tests).
               'deep_pcm': 'keep', **more}
        # Only set the setting when given, so 'no setting' (older app) can be tested.
        if fallback:
            # Set the 7.1 setting on the job dictionary, as the app would.
            job['speaker_fallback'] = fallback
        # Both stdout and stderr go into one buffer.
        printed = io.StringIO()
        # 0 = success unless the worker exits.
        status = 0
        # Capture output, skip the tool check, and make any use of Apple's ALAC staging fail the test.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'stage_apple_alac', side_effect=AssertionError('Apple ALAC used')):
            try:
                # Run the real worker in-process; batch=True keeps it non-interactive.
                worker.run_native_job(job, batch=True)
            # The worker reports failure by exiting; keep its code instead of ending the test run.
            except SystemExit as stopped:
                # Keep the exit code the worker asked for, so tests can assert success or refusal.
                status = stopped.code
        # Return the output path, everything the worker printed, and the exit status.
        return output, printed.getvalue(), status

    # Helper: the audio streams of a file, in file order.
    def audio(self, path):
        # Keep only audio streams, in file order.
        return [track for track in tracks(path) if track['codec_type'] == 'audio']

    # The capability table, and the plan the parameters give.
    # Scenario: for a 7.1 PCM track, ALAC (which cannot do plain 7.1) must be
    # planned as '7.1(wide)' with a channelmap that sends side surrounds to the
    # front-centre pair and the exact user-facing change text; 'alac-downmix'
    # and the older default give 5.1; FLAC stays exact 7.1. A failure means the
    # label, the channel map or the explanatory text is wrong.
    def test_a_7_1_source_goes_to_7_1_wide_with_the_map_and_the_plain_change_text(self):
        # Stream 1 is the audio track (stream 0 is the picture).
        track = worker.probe(self.plain)['streams'][1]
        # Layouts ALAC's encoder supports.
        layouts = worker.encoder_layouts('alac')
        # Both settings that produce a wide copy.
        for fallback in ('flac-and-alac-wide', 'alac-wide'):
            # (parameters, reason it cannot be done or None).
            target, reason = worker.companion_parameters(track, 'alac', layouts, fallback)
            # The plan must be possible.
            self.assertIsNone(reason)
            # Wide layout, 8 channels, 24 bits, and FFmpeg's ALAC encoder (None = not Apple's).
            self.assertEqual((target['layout'], target['channels'], target['depth'], target['apple_encoder']),
                             ('7.1(wide)', 8, 24, None))
            # channelmap relabels the side pair (SL, SR) as the front-centre pair (FLC, FRC): same samples, new names.
            self.assertEqual(target['filter'], 'channelmap=map=FL-FL|FR-FR|FC-FC|LFE-LFE|BL-BL|BR-BR|SL-FLC|SR-FRC:'
                                               'channel_layout=7.1(wide)')
            # The text shown to the user; pinned exactly.
            self.assertEqual(target['changes'], ('Speaker labels: 7.1 → 7.1 wide. Every channel is kept; side '
                                                 'surrounds play from the front on Apple players.',))
        # The explicit downmix setting.
        down, _ = worker.companion_parameters(track, 'alac', layouts, 'alac-downmix')
        # No setting at all: the behaviour from before this feature.
        today, _ = worker.companion_parameters(track, 'alac', layouts)
        # Downmix means 5.1 with six channels.
        self.assertEqual((down['layout'], down['channels']), ('5.1', 6))
        # And the unchanged default behaviour is that same downmix.
        self.assertEqual(down, today)
        # FLAC can hold 7.1, so it needs no relabelling.
        exact, _ = worker.companion_parameters(track, 'flac', worker.encoder_layouts('flac'), 'flac-and-alac-wide')
        # FLAC holds 7.1 exactly: eight channels, no changes text and no filter.
        self.assertEqual((exact['layout'], exact['channels'], exact['changes'], exact['filter']), ('7.1', 8, (), ''))

    # Scenario: for 24-bit and 32-bit 7.1 sources and every setting, no plan may
    # use Apple's encoder above six channels, and eight channels may only be
    # written through the relabelling filter. Also checks 6-channel 32-bit still
    # uses Apple's encoder where this Mac has it. A failure means 7.1 could be
    # sent to an encoder that drops channels.
    def test_eight_channels_never_reach_an_apple_encoder_or_a_bare_alac(self):
        # Layouts ALAC's FFmpeg encoder supports; companion_parameters needs them to choose a target.
        layouts = worker.encoder_layouts('alac')
        # 24-bit and 32-bit 7.1 sources.
        for source in (self.plain, self.deep):
            # Stream 1 is the audio track; stream 0 is the picture.
            track = worker.probe(source)['streams'][1]
            # No setting, then every setting.
            for fallback in (None, *FALLBACKS):
                # Plan an ALAC copy for this source and setting; reason is not None when the setting makes no ALAC copy.
                target, reason = worker.companion_parameters(track, 'alac', layouts, fallback)
                # Some settings make no ALAC copy; nothing to check then.
                if reason:
                    # Nothing to check for this combination, so go to the next setting.
                    continue
                # Name the failing source and setting if an assertion below fails.
                with self.subTest(source=source.name, fallback=fallback):
                    # Apple's encoder must never be planned for more than six channels.
                    self.assertFalse(target['apple_encoder'] and target['channels'] > 6)
                    # Eight channels are written only through the relabelling, never as they stand.
                    self.assertTrue(target['channels'] < 8 or 'channelmap' in target['filter'])
        # Six channels at 32 bits still use Apple's encoder where this Mac has it (unchanged).
        # The 5.1 track, used for the final sanity check.
        five = worker.probe(self.five)['streams'][1]
        # Only where Apple's ALAC decoder in FFmpeg and the afconvert tool both exist.
        if worker.has_ffmpeg_decoder('alac_at') and worker.find_tool('afconvert', ('/usr/bin',)):
            # Make a 32-bit 5.1 clip on the spot.
            wav32 = self.folder / 'five-32.wav'
            # Make a 32-bit 5.1 WAV (six channels) to check that six channels at 32 bits still use Apple's encoder.
            make_wav(wav32, channels=6, layout='5.1', bits=32)
            # Where the 32-bit 5.1 clip will be written.
            clip = self.folder / 'five-32.mov'
            # Wrap the WAV in a MOV with 32-bit PCM sound.
            make_clip(clip, wav32, 'pcm_s32le')
            # Plan an ALAC copy of that clip's audio track.
            target, _ = worker.companion_parameters(worker.probe(clip)['streams'][1], 'alac', layouts, 'flac-and-alac-wide')
            # Six channels at 32 bits keep the Apple encoder.
            self.assertTrue(target['apple_encoder'])
        # Confirms the 5.1 fixture really has six channels.
        self.assertEqual(five['channels'], 6)
        # Without Apple's ALAC decoder and afconvert the 32-bit 5.1 check above did not run: say so instead of passing silently.
        if not (worker.has_ffmpeg_decoder('alac_at') and worker.find_tool('afconvert', ('/usr/bin',))):
            # A skip with the reason, reported after every other check of this test has passed.
            self.skipTest('Apple ALAC decoder or afconvert is missing, so the 32-bit 5.1 Apple encoder check did not run')

    # Scenario: for 5.1 and stereo sources, the plan is identical for every 7.1
    # setting, has no 'changes' text and is never '7.1(wide)'. A failure means
    # the 7.1 setting leaks into files it should not touch.
    def test_five_one_and_stereo_plans_do_not_depend_on_the_setting(self):
        # Layouts ALAC's FFmpeg encoder supports.
        layouts = worker.encoder_layouts('alac')
        # One 5.1 and one stereo source.
        for source in (self.five, self.two):
            # Stream 1 is the audio track.
            track = worker.probe(source)['streams'][1]
            # Plan with no setting is the reference.
            before = worker.companion_parameters(track, 'alac', layouts)
            # Every setting must give exactly the same result.
            for fallback in FALLBACKS:
                # Name the failing source and setting if the assertion fails.
                with self.subTest(source=source.name, fallback=fallback):
                    # Every setting must give exactly the plan that no setting gives.
                    self.assertEqual(worker.companion_parameters(track, 'alac', layouts, fallback), before)
            # Nothing is relabelled or changed.
            self.assertEqual(before[0]['changes'], ())
            # A 5.1 or stereo track is never relabelled as 7.1 wide.
            self.assertNotEqual(before[0]['layout'], '7.1(wide)')

    # Whole jobs on generated files.
    # Scenario: remux the Atmos-titled 7.1 MOV to MP4 asking for ALAC. Expect the
    # original plus a FLAC 7.1 and an ALAC 7.1 wide copy, decoded samples equal
    # channel for channel, only the original default, user-facing titles and
    # log lines as pinned, and (if swiftc exists) Apple's reader agreeing on
    # format, channel count, layout tag and the ALAC channel order. A failure
    # means a channel is lost or swapped, or a copy is mislabelled.
    def test_mp4_gets_flac_then_alac_wide_with_the_same_samples_and_apple_reads_both(self):
        # Run the job; status must be 0/None.
        output, text, status = self.job(self.atmos, 'mp4', ['alac'])
        # The job must succeed (status 0 or None); on failure the worker's log is shown.
        self.assertFalse(status, text)
        # Audio streams of the output, in file order.
        audio = self.audio(output)
        # Original first, then FLAC, then ALAC, in that order.
        self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', 'flac', 'alac'])
        # FLAC keeps plain 7.1; ALAC says 7.1(wide).
        self.assertEqual([t.get('channel_layout') for t in audio], ['7.1', '7.1', '7.1(wide)'])
        # The source's samples (stream 1) are the reference.
        source = decoded(self.atmos, 1)
        # Decoded samples of both copies.
        flac, alac = decoded(output, audio[1]['index']), decoded(output, audio[2]['index'])
        # FLAC is lossless: identical samples.
        self.assertEqual(flac, source)
        # Each channel carries its own tone to the same place, and the side pair is the front-centre pair.
        # ALAC is lossless and only relabelled: identical samples too.
        self.assertEqual(alac, source)
        # Redundant per-channel check that gives a clearer failure message than the whole-array one.
        for number in range(8):
            # Compare one channel at a time so a swapped channel is reported by number.
            self.assertEqual(channel(alac, number), channel(source, number))
        # Only the original stays the default track; copies are never default.
        self.assertEqual([t['disposition']['default'] for t in audio], [1, 0, 0])
        # Titles shown in players; pinned exactly. The original was named Atmos TrueHD, which is why the bed wording appears.
        self.assertEqual(user_title(audio[1]), 'English · FLAC 7.1 · Atmos bed, no Atmos')
        # The ALAC copy's title adds the wide wording to the bed wording.
        self.assertEqual(user_title(audio[2]), 'English · ALAC 7.1 wide · Atmos bed, no Atmos (side surrounds play '
                                               'from the front on Apple players)')
        # Log lines the user sees (track numbers count from 1).
        self.assertIn('Track 2 → FLAC companion, 7.1, 48 kHz, 24-bit. Encoder: FFmpeg FLAC.', text)
        # The ALAC log line names the encoder and says the samples matched through the relabelling.
        self.assertIn('Track 2 → ALAC companion, 7.1 wide, 48 kHz, 24-bit. Encoder: FFmpeg ALAC. Decoded samples '
                      'match the source through the same relabelling.', text)
        # Without swiftc the rest cannot run, so the test is reported as skipped, not passed.
        if not reader():
            # Reported as a skip, so a missing swiftc is visible rather than a silent pass.
            self.skipTest('swiftc is missing, so Apple was not asked')
        # Audio track 1 (from 0) is the FLAC copy.
        first = 1
        # Ask Apple's reader what it sees in the FLAC copy and what samples it decodes.
        said, samples = apple_reads(output, first)
        # Apple sees FLAC, with the plain 7.1 layout tag, and the same number of frames.
        self.assertIn('format=flac', said)
        # Compare the layout tag and the number of frames (eight samples per frame) with the source.
        self.assertEqual((layout_tag(said), len(samples) // 8), (WAVE_7_1, len(source) // 8))
        # And decodes it to the source samples.
        self.assertEqual(samples, source)
        # Track 2 is the ALAC copy.
        said, samples = apple_reads(output, 2)
        # Apple sees ALAC with eight channels and the '7.1 wide' layout tag.
        self.assertIn('format=alac', said)
        # Apple must see all eight channels.
        self.assertIn('channels=8', said)
        # ALAC's 7.1 wide layout tag.
        self.assertEqual(layout_tag(said), MPEG_7_1_C)
        # Apple hands the samples back in ALAC's own order of places; each is still the tone sent to that place.
        # place = position in ALAC's order; number = the FFmpeg channel that tone came from.
        for place, number in enumerate(ALAC_ORDER):
            # Each ALAC place must carry the tone that was sent to it.
            self.assertEqual(channel(samples, place), channel(source, number))

    # Scenario: the owner's example file has a 7.1 PCM, an AC-3 and a default
    # E-AC-3 'Atmos' track. After asking for ALAC the FLAC and ALAC copies must
    # sit directly after the 7.1 original, the others keep their order, and no
    # copy becomes default or 'original'. A failure means track order or the
    # default flag changes when companions are added.
    def test_the_two_copies_sit_right_after_their_original_and_never_become_the_default(self):
        # 7.1 PCM (titled TrueHD 7.1) plus a 5.1 AC-3 second track.
        plain = self.folder / 'owner-example.mov'
        # Add a second audio file (a 5.1 WAV) as an AC-3 track after the 7.1 PCM.
        make_clip(plain, self.wav, 'pcm_s24le', 'TrueHD 7.1', second=self.folder / 'five-one.wav')
        # An E-AC-3 track named Atmos is the default, and an AC-3 track follows. FFmpeg's E-AC-3 encoder stops at
        # 5.1, so it stands in for the E-AC-3 Atmos 7.1 track of the owner's example.
        # Final file: video, the two tracks above, and a new E-AC-3 track set as default.
        owner = self.folder / 'owner.mov'
        # Build the owner's example: copy both tracks and add a third, E-AC-3, track made from a 500 Hz test tone.
        run(FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-f', 'lavfi', '-i',
            'sine=frequency=500:sample_rate=48000:duration=2,aformat=channel_layouts=5.1(side)', '-map', '0:v',
            '-map', '0:a:0', '-map', '0:a:1', '-map', '1:a', '-c', 'copy', '-c:a:2', 'eac3', '-b:a:2', '448k',
            '-metadata:s:a:2', 'language=eng', '-metadata:s:a:2', 'handler_name=Dolby Digital Plus with Dolby Atmos',
            '-disposition:a:0', '0', '-disposition:a:1', '0', '-disposition:a:2', 'default', owner)
        # Job without companions, as the baseline.
        before = self.job(owner, 'mp4', [])
        # The baseline job must succeed.
        self.assertFalse(before[2], before[1])
        # Same job with ALAC companions on.
        after = self.job(owner, 'mp4', ['alac'])
        # The job with companions must succeed too.
        self.assertFalse(after[2], after[1])
        # Audio tracks without and with companions.
        old, new = self.audio(before[0]), self.audio(after[0])
        # Codec order of the baseline.
        names = [t['codec_name'] for t in old]
        # Sanity check of the fixture: three tracks as expected.
        self.assertEqual(sorted(names), ['ac3', 'eac3', 'pcm_s24le'])
        # The originals keep their order, and the copies of the 7.1 track follow it directly.
        self.assertEqual([t['codec_name'] for t in new], ['pcm_s24le', 'flac', 'alac', *names[1:]])
        # E-AC-3 is the default both with and without companions.
        self.assertEqual([t['codec_name'] for t in new if t['disposition']['default']], ['eac3'])
        # Without companions the default track is also E-AC-3.
        self.assertEqual([t['codec_name'] for t in old if t['disposition']['default']], ['eac3'])
        # The two copies are positions 1 and 2.
        for companion in new[1:3]:
            # A copy must never be the default track.
            self.assertEqual(companion['disposition']['default'], 0)
            # Copies must not claim to be the original-language track either.
            self.assertEqual(companion['disposition'].get('original', 0), 0)
        # Default flags of the original tracks are exactly as without companions.
        self.assertEqual([t['disposition']['default'] for t in new if t['codec_name'] not in {'flac', 'alac'}],
                         [t['disposition']['default'] for t in old])

    # Scenario: remux the 7.1 PCM to MOV asking for ALAC. MOV gets only the wide
    # ALAC (it cannot hold FLAC), identical samples, the pinned title, and
    # Apple's reader agrees on layout and channel order. Then asking for FLAC
    # only is refused, and the 'flac' setting yields no copy with the reason
    # printed. A failure means MOV output is wrong or silently lacks a copy.
    def test_mov_gets_the_wide_alac_only_and_apple_reads_it(self):
        # Remux the 7.1 PCM into MOV asking for ALAC companions.
        output, text, status = self.job(self.plain, 'mov', ['alac'])
        # The job must succeed; on failure the worker's log is shown.
        self.assertFalse(status, text)
        # Audio streams of the MOV output.
        audio = self.audio(output)
        # Only ALAC is added, because MOV cannot hold FLAC.
        self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', 'alac'])
        # The copy is labelled 7.1 wide.
        self.assertEqual(audio[1]['channel_layout'], '7.1(wide)')
        # The source samples are the reference for the copy.
        source = decoded(self.plain, 1)
        # Identical samples to the source.
        self.assertEqual(decoded(output, audio[1]['index']), source)
        # User-facing title, pinned.
        self.assertEqual(user_title(audio[1]), 'English · ALAC 7.1 wide (side surrounds play from the front on Apple '
                                               'players)')
        # Apple check runs only when swiftc built the reader (no skip here, so the rest still runs).
        if reader():
            # Ask Apple's reader what it sees in the ALAC copy (audio track 1).
            said, samples = apple_reads(output, 1)
            # Apple must report ALAC's 7.1 wide layout tag.
            self.assertEqual(layout_tag(said), MPEG_7_1_C)
            # Walk ALAC's channel order: place is the position in ALAC's order, number is the FFmpeg channel it came from.
            for place, number in enumerate(ALAC_ORDER):
                # The tone at each place must be the tone of the source channel that was sent there.
                self.assertEqual(channel(samples, place), channel(source, number))
        # MOV cannot hold FLAC: asking for it is refused, and the setting "FLAC only" gives no copy and says why.
        # Asking for FLAC into MOV must exit non-zero (only the exit status is asserted here).
        _, _, status = self.job(self.plain, 'mov', ['flac'])
        # A non-zero exit status means the job was refused, as it must be for FLAC into MOV.
        self.assertTrue(status)
        # 'flac' as the 7.1 setting with ALAC requested: job succeeds without a copy.
        output, text, status = self.job(self.plain, 'mov', ['alac'], 'flac')
        # The job must succeed, just without a copy.
        self.assertFalse(status, text)
        # Only the original remains.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s24le'])
        # And the user is told why.
        self.assertIn('MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting.', text)

    # Scenario: a 7.1 FLAC in MKV. ALAC wide is added with all channels intact
    # and the original stays default; adding 'flac' to the request changes
    # nothing, because a FLAC track needs no FLAC copy. A failure means
    # duplicate FLAC tracks or a damaged channel layout.
    def test_mkv_keeps_every_channel_in_the_wide_alac_and_never_adds_flac_to_a_flac_track(self):
        # Remux the 7.1 FLAC Matroska file asking for ALAC companions.
        output, text, status = self.job(self.flac_mkv, 'mkv', ['alac'])
        # The job must succeed; on failure the worker's log is shown.
        self.assertFalse(status, text)
        # Audio streams of the output.
        audio = self.audio(output)
        # The original FLAC plus one ALAC copy.
        self.assertEqual([t['codec_name'] for t in audio], ['flac', 'alac'])
        # The copy is labelled wide.
        self.assertEqual(audio[1]['channel_layout'], '7.1(wide)')
        # Samples identical to the FLAC source.
        source = decoded(self.flac_mkv, 1)
        # The copy's decoded samples must equal the source.
        self.assertEqual(decoded(output, audio[1]['index']), source)
        # Original stays default.
        self.assertEqual([t['disposition']['default'] for t in audio], [1, 0])
        # Asking for FLAC as well adds nothing for a FLAC track.
        output, text, status = self.job(self.flac_mkv, 'mkv', ['alac', 'flac'])
        # Adding FLAC to the request must still succeed.
        self.assertFalse(status, text)
        # A FLAC source gets no FLAC copy, so the track list is unchanged.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['flac', 'alac'])

    # Scenario: a 7.1 FLAC in MP4 gets the wide ALAC; Apple's reader (if
    # available) must see the wide layout tag and the right channel order. A
    # failure means MP4 output from FLAC sources is mislabelled.
    def test_mp4_from_a_flac_source_gets_the_wide_alac_and_apple_reads_it(self):
        # Remux the 7.1 FLAC MP4 file asking for ALAC companions.
        output, text, status = self.job(self.flac_mp4, 'mp4', ['alac'])
        # The job must succeed; on failure the worker's log is shown.
        self.assertFalse(status, text)
        # Audio streams of the output.
        audio = self.audio(output)
        # The original FLAC plus one ALAC copy.
        self.assertEqual([t['codec_name'] for t in audio], ['flac', 'alac'])
        # Only when swiftc built the reader, so the Apple checks are optional here.
        if reader():
            # Ask Apple's reader what it sees in the ALAC copy (audio track 1).
            said, samples = apple_reads(output, 1)
            # Apple must report the 7.1 wide layout tag.
            self.assertEqual(layout_tag(said), MPEG_7_1_C)
            # Samples of the source FLAC are the reference.
            source = decoded(self.flac_mp4, 1)
            # Walk ALAC's channel order (place in ALAC's order, number in FFmpeg's order).
            for place, number in enumerate(ALAC_ORDER):
                # Each place must carry the tone sent to it.
                self.assertEqual(channel(samples, place), channel(source, number))

    # Scenario: run the 7.1 PCM through every setting. Each must produce exactly
    # the tracks listed, with eight channels everywhere except 'alac-downmix'
    # (six, titled 'Downmix'); a job with no setting equals the default, and
    # an unknown setting value is refused. A failure means audio is downmixed
    # without the user choosing it, or a setting does the wrong thing.
    def test_nothing_is_mixed_down_unless_the_setting_says_so(self):
        # Codec order expected per setting.
        expected = {'flac-and-alac-wide': ['pcm_s24le', 'flac', 'alac'], 'flac': ['pcm_s24le', 'flac'],
                    'alac-wide': ['pcm_s24le', 'alac'], 'alac-downmix': ['pcm_s24le', 'alac'],
                    'skip': ['pcm_s24le']}
        # Run the job once per accepted setting value.
        for fallback in FALLBACKS:
            # Name the setting in the report if a case fails.
            with self.subTest(fallback=fallback):
                # Remux the 7.1 PCM into MP4 asking for ALAC, with this setting.
                output, text, status = self.job(self.plain, 'mp4', ['alac'], fallback)
                # The job must succeed; on failure the worker's log is shown.
                self.assertFalse(status, text)
                # Audio streams of the output.
                audio = self.audio(output)
                # The codecs must be exactly the list this setting promises.
                self.assertEqual([t['codec_name'] for t in audio], expected[fallback])
                # Copies have eight channels, except six for 'alac-downmix' (the only setting allowed to mix down).
                self.assertEqual([t['channels'] for t in audio[1:]], [6 if fallback == 'alac-downmix' else 8] * (
                    len(audio) - 1))
                # Only the downmix setting changes the layout.
                if fallback == 'alac-downmix':
                    # The user must be told: the copy's title says Downmix.
                    self.assertIn('Downmix', user_title(audio[1]))
        # A job from an older app names no setting and gets the default.
        output, text, status = self.job(self.plain, 'mp4', ['alac'])
        # With no setting the result equals the default setting's.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], expected['flac-and-alac-wide'])
        # An unrecognised setting must fail rather than guess.
        _, text, status = self.job(self.plain, 'mp4', ['alac'], 'something-else')
        # A non-zero status means the unknown setting was refused.
        self.assertTrue(status)

    # Scenario: 32-bit 7.1 PCM with the 'alac-wide' setting. Apple's encoder
    # (24-bit only) must not be chosen; the job succeeds but adds no copy and
    # says the depth would drop from 32 to 24 bits. A failure means bit depth
    # is reduced silently.
    def test_a_32_bit_7_1_source_is_never_sent_to_an_apple_encoder(self):
        # Probe the 32-bit track.
        track = worker.probe(self.deep)['streams'][1]
        # Plan an ALAC copy with the wide setting.
        target, _ = worker.companion_parameters(track, 'alac', worker.encoder_layouts('alac'), 'alac-wide')
        # None means Apple's encoder is not used.
        self.assertIsNone(target['apple_encoder'])
        # Run the real job with the 'alac-wide' setting.
        output, text, status = self.job(self.deep, 'mp4', ['alac'], 'alac-wide')
        # The job must succeed (it just adds no copy).
        self.assertFalse(status, text)
        # The depth would drop from 32 to 24 bits, which no speaker setting agrees to.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s32le'])
        # The message that explains why no copy was made.
        self.assertIn('Bit depth: 32 → 24 bits', text)

    # Scenario: 5.1 PCM (ALAC) and stereo PCM (ALAC, then FLAC) through real
    # jobs. Each gets one companion with the right layout and identical
    # samples, never labelled 'wide'. A failure means the 7.1 work changed how
    # ordinary files behave.
    def test_five_one_and_stereo_jobs_give_what_they_gave_before(self):
        # A FLAC copy of a 5.1 track reads back as 5.1(side) and stops at the check. That was so before (#219 note).
        # Each row: source file, expected layout, channel count, and the codec lists to try.
        for source, layout, channels, kinds in ((self.five, '5.1', 6, (['alac'],)),
                                                (self.two, 'stereo', 2, (['alac'], ['flac']))):
            # Each codec request for that source.
            for codecs in kinds:
                # Name the source and codec list in the report if a case fails.
                with self.subTest(source=source.name, codecs=codecs):
                    # Run the job for this source and codec list.
                    output, text, status = self.job(source, 'mp4', codecs)
                    # The job must succeed; on failure the worker's log is shown.
                    self.assertFalse(status, text)
                    # Audio streams of the output.
                    audio = self.audio(output)
                    # The original plus the one requested copy.
                    self.assertEqual([t['codec_name'] for t in audio], ['pcm_s24le', codecs[0]])
                    # Same layout and channels as the source.
                    self.assertEqual((audio[1]['channel_layout'], audio[1]['channels']), (layout, channels))
                    # Identical samples.
                    self.assertEqual(decoded(output, audio[1]['index']), decoded(source, 1))
                    # No 'wide' wording appears for non-7.1 sound.
                    self.assertNotIn('wide', user_title(audio[1]))

    # Scenario: the job says track 1 is Auro-3D (a format whose speaker layout
    # must not be relabelled). Only the exact FLAC copy is made, with a log
    # line naming Auro-3D and the speaker layout; the blocker function refuses
    # the relabelled ALAC but allows the exact FLAC. A failure means Auro-3D
    # layouts could be altered.
    def test_an_auro_protected_7_1_track_gets_the_exact_flac_only(self):
        # auro_detected lists the audio track numbers found to be Auro-3D.
        output, text, status = self.job(self.plain, 'mp4', ['alac'], auro_detected=[1])
        # The job must succeed; on failure the worker's log is shown.
        self.assertFalse(status, text)
        # Only the exact FLAC copy is made; the relabelled ALAC copy is withheld.
        self.assertEqual([t['codec_name'] for t in self.audio(output)], ['pcm_s24le', 'flac'])
        # The log must name Auro-3D.
        self.assertIn('Auro-3D', text)
        # The log must mention the speaker layout, which is why the ALAC relabelling was withheld.
        self.assertIn('speaker layout', text)
        # The FLAC copy is lossless, so its samples equal the source.
        self.assertEqual(decoded(output, self.audio(output)[1]['index']), decoded(self.plain, 1))
        # The exact copy is allowed, a relabelled one is not.
        # The probed track marked as Auro-3D.
        track = dict(worker.probe(self.plain)['streams'][1], auro=True)
        # Plan for the relabelled ALAC copy.
        wide, _ = worker.companion_parameters(track, 'alac', worker.encoder_layouts('alac'), 'alac-wide')
        # Plan for the exact FLAC copy.
        exact, _ = worker.companion_parameters(track, 'flac', worker.encoder_layouts('flac'), 'alac-wide')
        # A reason string (naming Auro-3D) is returned for the relabelled copy.
        self.assertIn('Auro-3D', worker.auro_copy_blocker(track, 'alac', wide))
        # None means allowed.
        self.assertIsNone(worker.auro_copy_blocker(track, 'flac', exact))

    # What the app is told before anything runs.
    # Scenario: queue_inspection on MOV/MKV/MP4 sources must offer plans for all
    # three containers and every setting; then the Atmos file is checked in
    # detail (track number, source name, codecs, layouts, encoders, size upper
    # bound, titles, skip reasons for MOV, downmix layout). A failure means the
    # app would show users the wrong preview of what a job will add.
    def test_inspection_lists_the_companions_for_mkv_mp4_and_mov_sources(self):
        # Three kinds of source container.
        for source in (self.plain, self.flac_mkv, self.flac_mp4):
            # Name the source in the report if a case fails.
            with self.subTest(source=source.name):
                # Plans per destination container.
                plans = worker.queue_inspection(worker.probe(source), str(source))['companionPlans']
                # Every destination container is covered.
                self.assertEqual(set(plans), {'MKV', 'MP4', 'MOV'})
                # Check every destination container.
                for container in plans.values():
                    # One ALAC plan per setting.
                    self.assertEqual(set(container['alac']), set(FALLBACKS))
                    # FLAC plans are a list.
                    self.assertIsInstance(container['flac'], list)
                # The 'skip' setting must never add anything.
                for outcome in (item for container in plans.values() for item in container['alac']['skip']):
                    # With the 'skip' setting nothing is added, whatever the container.
                    self.assertEqual(outcome['adds'], [])
        # Detailed look at the Atmos-titled file.
        plans = worker.queue_inspection(worker.probe(self.atmos), str(self.atmos))['companionPlans']
        # First planned track for MP4, default setting.
        default = plans['MP4']['alac']['flac-and-alac-wide'][0]
        # Track numbers count from 1 in what the user sees.
        self.assertEqual((default['track'], default['source']), (2, 'PCM_S24LE 7.1'))
        # FLAC first, then ALAC, in the order the user sees.
        self.assertEqual([item['codec'] for item in default['adds']], ['flac', 'alac'])
        # FLAC keeps plain 7.1; ALAC is 7.1 wide.
        self.assertEqual([item['layout'] for item in default['adds']], ['7.1', '7.1(wide)'])
        # Both copies are made by FFmpeg's own encoders.
        self.assertEqual([item['encoder'] for item in default['adds']], ['FFmpeg FLAC', 'FFmpeg ALAC'])
        # Size ceiling per copy: 2 s x 48000 Hz x 8 channels x 3 bytes (24-bit), for each of the two copies.
        self.assertEqual([item['upToBytes'] for item in default['adds']], [2 * 48000 * 8 * 3] * 2)
        # Titles shown in the preview match the titles written.
        self.assertEqual(default['adds'][0]['title'], 'English · FLAC 7.1 · Atmos bed, no Atmos')
        # Nothing is skipped for MP4.
        self.assertEqual(default['skipped'], [])
        # MOV: only ALAC is added; FLAC is listed as skipped with the reason.
        mov = plans['MOV']['alac']['flac-and-alac-wide'][0]
        # MOV gets only ALAC.
        self.assertEqual([item['codec'] for item in mov['adds']], ['alac'])
        # The skip reason is the same sentence the job prints.
        self.assertEqual(mov['skipped'][0]['reason'], 'MOV cannot hold FLAC. Choose MP4 or MKV, or change the setting.')
        # MKV with the FLAC request adds a FLAC copy.
        self.assertEqual([item['codec'] for item in plans['MKV']['flac'][0]['adds']], ['flac'])
        # MOV with a FLAC-only request adds nothing.
        self.assertEqual(plans['MOV']['flac'][0]['adds'], [])
        # 'alac-wide' adds only ALAC.
        wide = plans['MP4']['alac']['alac-wide'][0]
        # The 'alac-wide' setting adds only the ALAC copy.
        self.assertEqual([item['codec'] for item in wide['adds']], ['alac'])
        # 'alac-downmix' adds a 5.1 ALAC.
        down = plans['MP4']['alac']['alac-downmix'][0]
        # The downmix copy has the 5.1 layout.
        self.assertEqual(down['adds'][0]['layout'], '5.1')
        # The file with no lossless sound to copy has an empty plan.
        # Inspect the FLAC-in-Matroska file: a FLAC track needs no FLAC copy, so the plan list is empty ('[]').
        self.assertEqual(json.dumps(worker.queue_inspection(worker.probe(self.flac_mkv))['companionPlans']['MKV'][
            'flac']), '[]')

    # Scenario: fake disk usage reporting only 1 MB free. A job with ALAC
    # companions must exit non-zero with the exact 'Not enough free space'
    # message and create no output file; a job without companions is not
    # space-checked. A failure means a run could start and fill the disk
    # half way through.
    def test_the_run_is_refused_before_writing_when_the_space_cannot_hold_the_copies(self):
        # Real usage figures with 'free' replaced by 1,000,000 bytes.
        free = shutil.disk_usage(self.folder)._replace(free=1_000_000)
        # Make every disk_usage call report the tiny free space.
        with patch('shutil.disk_usage', return_value=free):
            # Run an ALAC-companion job while the disk reports only 1 MB free.
            output, text, status = self.job(self.plain, 'mp4', ['alac'])
        # Refused.
        self.assertTrue(status)
        # Message wording with the sizes as numbers (GB or MB).
        self.assertRegex(text, r'Not enough free space beside the destination: about [\d.]+ (GB|MB) is needed \(the copy plus '
                               r'up to [\d.]+ (GB|MB) of lossless sound\); [\d.]+ (GB|MB) is free\.')
        # Nothing was written.
        self.assertFalse(output.exists())
        # Files with no lossless copy are not checked at all.
        with patch('shutil.disk_usage', return_value=free):
            # A job with no companions is not space-checked, so it must not print the warning.
            _, text, status = self.job(self.plain, 'mp4', [])
        # The space-check message must be absent.
        self.assertNotIn('Not enough free space', text)

    # Scenario: pure unit test of sort_planned_audio with a 7.1 TrueHD, a 5.1
    # AC-3 and the two planned copies of the TrueHD (listed last). Expect the
    # order original, FLAC, ALAC, then the AC-3. A failure means copies would
    # land at the end of the file instead of beside their source.
    def test_flac_goes_before_alac_and_the_sort_keeps_them_with_their_original(self):
        # Hand-made probe entries (no media files needed).
        original = {'index': 1, 'codec_type': 'audio', 'codec_name': 'truehd', 'channels': 8, 'channel_layout': '7.1',
                    'tags': {'language': 'eng'}}
        # A 5.1 AC-3 track listed second, which must stay behind the copies of the 7.1 track.
        other = {'index': 2, 'codec_type': 'audio', 'codec_name': 'ac3', 'channels': 6, 'channel_layout': '5.1',
                 'tags': {'language': 'eng'}}
        # Minimal stand-in for a copy's parameters.
        flac = {'channels': 8}
        # (source stream, codec to encode or None to copy, flag) in the order planned: ALAC listed after FLAC.
        planned = [(original, None, False), (other, None, False), (original, 'flac', False), (original, 'alac', False)]
        # Parameters are keyed by position in 'planned' (2 and 3 are the copies).
        ordered, targets = worker.sort_planned_audio(planned, {2: flac, 3: flac})
        # Expected order of (source index, codec).
        self.assertEqual([(t['index'], codec) for t, codec, _ in ordered], [(1, None), (1, 'flac'), (1, 'alac'),
                                                                            (2, None)])
        # Parameters follow the sorted positions of the two copies (1 and 2).
        self.assertEqual(set(targets), {1, 2})

    # Scenario: companion_title for FLAC 7.1, ALAC 7.1 wide, a DTS:X source (bed
    # wording) and a 5.1 source (no special title, so None). A failure means
    # copies are named misleadingly, for example hiding that Atmos or DTS:X
    # object audio is not kept.
    def test_titles_say_the_format_the_speakers_and_the_bed(self):
        # Probe the 7.1 PCM track.
        plain = worker.probe(self.plain)['streams'][1]
        # Parameter stand-ins for the exact and the wide copies.
        flac = {'channels': 8, 'layout': '7.1'}
        # Stand-in parameters for the wide copy.
        wide = {'channels': 8, 'layout': '7.1(wide)'}
        # Plain track: 'language · format layout'.
        self.assertEqual(worker.companion_title(plain, 'flac', flac), 'English · FLAC 7.1')
        # The wide copy's title explains the side-surround relabelling.
        self.assertEqual(worker.companion_title(plain, 'alac', wide), 'English · ALAC 7.1 wide (side surrounds play '
                                                                      'from the front on Apple players)')
        # Same track relabelled as DTS-HD MA with DTS:X.
        dts = dict(plain, codec_name='dts', profile='DTS-HD MA + DTS:X')
        # A DTS:X source gets the bed wording.
        self.assertEqual(worker.companion_title(dts, 'flac', flac), 'English · FLAC 7.1 · DTS:X bed, no DTS:X')
        # Anything but a 7.1 track keeps its ordinary name.
        self.assertIsNone(worker.companion_title(dict(plain, channel_layout='5.1'), 'flac', {'channels': 6,
                                                                                            'layout': '5.1'}))

    # Scenario: pins the default setting name and the full list of setting
    # names (D-109). A failure means a setting was renamed or reordered, which
    # would break saved preferences and the app's menu.
    def test_the_decision_names_the_setting(self):
        # The default setting keeps both copies.
        self.assertEqual(worker.DEFAULT_SPEAKER_FALLBACK, 'flac-and-alac-wide')
        # The full list in this exact order (the app menu and saved preferences depend on it).
        self.assertEqual(FALLBACKS, ('flac-and-alac-wide', 'flac', 'alac-wide', 'alac-downmix', 'skip'))


# D-517: a 5.1(side) or 5.0(side) track gets its ALAC copy when the option is ticked, with no Advanced approval, because
# the only change is the speaker label (5.1(side) to 5.1). A bit-depth drop or an unasked downmix is still refused, and
# a sound track that starts a few milliseconds late must still be copied into MP4 and MOV (it used to fail the whole job).
@unittest.skipUnless(FFMPEG and shutil.which('ffprobe'), 'FFmpeg is required')
class SideSurroundLabelTests(unittest.TestCase):
    # Generates the sources once: 24-bit side-surround sound in MOV, and late-starting stereo PCM in MKV.
    @classmethod
    def setUpClass(cls):
        # One folder for everything, removed at the end.
        cls.folder = Path(tempfile.mkdtemp(prefix='companions517-'))
        # Delete it afterwards.
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        # 5.1(side) and 5.0(side) at 24 bits.
        for name, channels, layout, bits in (('side51', 6, '5.1(side)', 24), ('side50', 5, '5.0(side)', 24)):
            # The tone file.
            wav = cls.folder / f'{name}.wav'
            # A different tone in each channel, so any moved channel shows.
            make_wav(wav, channels=channels, layout=layout, bits=bits)
            # The movie holding it as PCM.
            make_clip(cls.folder / f'{name}.mov', wav, f'pcm_s{bits}le')
        # Stereo sound that starts late, at three offsets in seconds: FLAC in MKV (for MP4) and PCM in MOV (for MP4 and MOV).
        for offset in ('0.001', '0.005', '0.021'):
            # itsoffset delays the sound input only; the same arguments make both files.
            for codec, extra, name in (('flac', ('-sample_fmt', 's32', '-bits_per_raw_sample', '24'), 'mkv'),
                                       ('pcm_s24le', (), 'mov')):
                # Make the file.
                run(FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=24:d=2', '-itsoffset',
                    offset, '-f', 'lavfi', '-i', 'sine=frequency=300:sample_rate=48000:duration=2,'
                    'aformat=sample_fmts=s32:channel_layouts=stereo', '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', '-c:a', codec, *extra, cls.folder / f'late{offset}.{name}')
        # 5.1(side) and 5.0(side) as FLAC in MKV, which keeps the side names (MKV cannot hold them for PCM).
        for name in ('side51', 'side50'):
            # Copy the sound of the MOV into FLAC at 24 bits.
            run(FFMPEG, '-v', 'error', '-y', '-i', cls.folder / f'{name}.mov', '-map', '0', '-c:v', 'copy', '-c:a', 'flac',
                '-sample_fmt', 's32', '-bits_per_raw_sample', '24', cls.folder / f'{name}.mkv')

    # Runs one real job (the same way the 7.1 tests do) and returns (output path, worker text, exit status).
    def job(self, source, extension, codecs=('alac',), **more):
        # Fresh folder so outputs never clash.
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        # Output file; its extension picks the container.
        output = folder / f'out.{extension}'
        # The job the app would send.
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': list(codecs),
               # These tests are about the companion copies beside an original PCM track, so the PCM stays as it is (D-603 has its own tests).
               'deep_pcm': 'keep', **more}
        # Everything the worker prints.
        printed = io.StringIO()
        # 0 unless the worker exits with a code.
        status = 0
        # Skip the tool check and forbid Apple's encoder, as the other tests do.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True), \
                patch.object(worker, 'stage_apple_alac', side_effect=AssertionError('Apple ALAC used')):
            # The worker reports failure by exiting.
            try:
                # Run the real worker in-process.
                worker.run_native_job(job, batch=True)
            # Keep the code for the assertions.
            except SystemExit as stopped:
                # The exit code.
                status = stopped.code
        # Output, text, status.
        return output, printed.getvalue(), status

    # Scenario: the plan for a 5.1(side) and a 5.0(side) track allows the ALAC copy with one note and no Advanced text,
    # whatever the speaker setting says; a lowered bit depth or an unasked downmix still blocks it. A failure means the option is greyed again
    # or a depth drop sneaks through.
    def test_a_label_only_rename_is_allowed_and_a_depth_drop_is_not(self):
        # The plan's view of each track.
        layouts = worker.encoder_layouts('alac')
        # 5.1(side) and 5.0(side) at 24 bits.
        for name, plain in (('side51', '5.1'), ('side50', '5.0')):
            # The audio track of the clip.
            track = worker.probe(self.folder / f'{name}.mov')['streams'][1]
            # The settings each give the same answer.
            for fallback in (None, *worker.SPEAKER_FALLBACKS):
                # Name the case on failure.
                with self.subTest(name=name, fallback=fallback):
                    # Plan the copy.
                    targets, skipped, _ = worker.plan_track_companions(
                        track, worker.probe(self.folder / f'{name}.mov'), {'alac'}, '.mp4', fallback,
                        {'alac': layouts, 'flac': worker.encoder_layouts('flac')}, {})
                    # The copy is planned.
                    self.assertIn('alac', targets, skipped)
                    # It is relabelled and says so, in plain words, with no Advanced wording.
                    self.assertEqual(targets['alac']['layout'], plain)
                    # The note.
                    self.assertEqual(targets['alac']['changes'], (f'Speaker labels: {track["channel_layout"]} → {plain}. '
                                                                   'Every channel is kept.',))
        # A rename together with any other change (a lowered bit depth) is never agreed by ticking the option.
        two = {'channels': 6, 'layout': '5.1', 'changes': ('Speaker labels: 5.1(side) → 5.1. Every channel is kept.',
                                                           'Bit depth: 32 → 24 bits.')}
        # Refused, whatever the setting.
        self.assertFalse(worker.authorised_change('alac', two, None, '5.1(side)', 6))
        # A rename that also drops a channel (an unasked downmix) is refused too.
        mix = {'channels': 2, 'layout': 'stereo', 'changes': ('Downmix: 5.1 → stereo.',)}
        # Refused.
        self.assertFalse(worker.authorised_change('alac', mix, None, '5.1(side)', 6))
        # A 7.1 relabelled to 7.1(wide) still needs its own setting, as before (D-109).
        wide = {'channels': 8, 'layout': '7.1(wide)', 'changes': (worker.WIDE_CHANGE,)}
        # No setting: refused; the wide setting: allowed.
        self.assertFalse(worker.authorised_change('alac', wide, None, '7.1', 8))
        # The wide setting allows it.
        self.assertTrue(worker.authorised_change('alac', wide, 'alac-wide', '7.1', 8))

    # Scenario: real jobs into MP4, MOV and MKV. The ALAC copy has the plain label, the same decoded samples channel for
    # channel, and the Run Log carries the note. A failure means a channel moved or the note is missing.
    def test_side_surround_sound_gets_an_identical_alac_copy_in_every_container(self):
        # Both layouts.
        for name, plain in (('side51', '5.1'), ('side50', '5.0')):
            # Each container the copies go into (MKV is made from the MOV source too).
            for extension in ('mp4', 'mov', 'mkv'):
                # Name the case on failure.
                with self.subTest(name=name, extension=extension):
                    # MKV is made from the FLAC-in-MKV file (MOV cannot copy FLAC); the others from the PCM MOV.
                    reference = self.folder / f'{name}.{"mkv" if extension == "mkv" else "mov"}'
                    # Run the job.
                    output, text, status = self.job(reference, extension)
                    # It must succeed.
                    self.assertFalse(status, text)
                    # The audio tracks.
                    audio = [t for t in tracks(output) if t['codec_type'] == 'audio']
                    # Original and copy.
                    self.assertEqual([t['codec_name'] for t in audio][-1], 'alac')
                    # The copy carries the plain label.
                    self.assertEqual(audio[-1]['channel_layout'], plain)
                    # Identical samples.
                    self.assertEqual(decoded(output, audio[-1]['index']), decoded(reference, 1))
                    # The Run Log note.
                    self.assertIn(f'ALAC copy. Speaker labels: {plain}(side) → {plain}. Every channel is kept.', text)

    # Scenario: sound that starts 1, 5 or 21 ms late must still get its ALAC copy in MP4 and MOV (the check once failed
    # the whole job with "ALAC PCM differs": the reader cut the end off the written track). The comparison is not
    # loosened: the copy must have the same decoded samples as the source.
    def test_sound_that_starts_late_still_gets_an_identical_alac_copy_in_mp4_and_mov(self):
        # Three offsets.
        for offset in ('0.001', '0.005', '0.021'):
            # FLAC in MKV into MP4, and PCM in MOV into MP4 and MOV.
            for kind, extension in (('mkv', 'mp4'), ('mov', 'mp4'), ('mov', 'mov')):
                # Name the case on failure.
                with self.subTest(offset=offset, source=kind, extension=extension):
                    # The late source.
                    source = self.folder / f'late{offset}.{kind}'
                    # Run the job.
                    output, text, status = self.job(source, extension)
                    # It must succeed.
                    self.assertFalse(status, text)
                    # The audio tracks.
                    audio = [t for t in tracks(output) if t['codec_type'] == 'audio']
                    # An ALAC copy exists.
                    self.assertEqual(audio[-1]['codec_name'], 'alac')
                    # Every stored sample equals the source's (the edit list is ignored on the written side only).
                    self.assertEqual(
                        worker.decoded_pcm_hash(output, audio[-1]['index'], ignore_editlist=True),
                        worker.decoded_pcm_hash(source, 1))


# The track title a player would show: the user-facing title tag, else name,
# else the handler name (the first that is set). Returns a string or None.
# Defined after the test class; fine because it is only called at test run time.
def user_title(stream):
    # worker.user_tags collects the tags a user can see for the stream.
    tags = worker.user_tags(stream)
    # Return the first tag that is set; 'or' falls through empty values to the next, and None when none is set.
    return tags.get('title') or tags.get('name') or tags.get('handler_name')


# Allow running this file directly.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
