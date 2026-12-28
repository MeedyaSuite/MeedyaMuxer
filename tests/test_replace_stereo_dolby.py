# Tests for "Replace stereo Dolby Digital with AAC automatically" (#434, D-276): the status split and the decision rules.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
#
# Purpose: protects the worker rules that decide whether a stereo Dolby Digital (AC-3) or Dolby Digital Plus (E-AC-3)
# track may be dropped in favour of an AAC copy automatically. Wrongly replacing a track that carries surround or
# matrix information would lose sound the user cannot get back, so the "never" cases are tested as carefully as the
# "replace" cases. The setting is off by default and the wiring tests prove the app and worker both know it.

"""Generated Dolby Digital and Dolby Digital Plus clips with ffmpeg: plain stereo, stereo with a dialogue level, matrix
(Dolby Surround) stereo and 5.1. Checks audio_preservation_status with and without the split, and automatic_replace_reason.
Also checks, in the source text, that the queue and the remux read the setting and that the Swift app sends it."""
from pathlib import Path  # Builds file paths.
import shutil  # Finds programs on PATH.
import subprocess  # Runs ffmpeg.
import sys  # Adds the source folder to the import path.
import tempfile  # Makes a scratch folder.
import unittest  # The test framework.

# The repository folder, and the worker's source folder (not a package, so it goes on the import path).
ROOT = Path(__file__).resolve().parents[1]
# Put src/ first on the import path so the worker imports from the repository.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
import remux_helper as worker  # The worker.

# The program that makes the test clips; None when missing, which skips the clip tests.
FFMPEG = shutil.which('ffmpeg')


# The AAC plan the worker would make for a stereo track with no change needed.
def plain_target():
    # Only the keys the rule reads.
    return {'changes': [], 'channels': 2, 'layout': 'stereo'}


# Class: real clips (the rules read the encoded frames, so generated Dolby Digital files are used). It protects the
# status answers ('plain', 'hints', 'matrix', 'metadata') and the decision of when a track is replaced. Skipped when
# ffmpeg is missing.
@unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
class StatusAndRuleTests(unittest.TestCase):
    # Makes one clip with the given encoder options and returns its path.
    @classmethod
    def make(cls, name, *options):
        # The path inside the scratch folder.
        path = Path(cls.folder.name) / name
        # One second of tone, encoded as asked; check=True raises if ffmpeg fails.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=d=1:r=48000', *options, str(path)],
                       check=True)
        # Where it is.
        return path

    # Builds every clip once.
    @classmethod
    def setUpClass(cls):
        # A scratch folder removed afterwards.
        cls.folder = tempfile.TemporaryDirectory(prefix='replacedolby-')
        # Remove it when the class is done.
        cls.addClassCleanup(cls.folder.cleanup)
        # Plain stereo, default dialogue level (31).
        cls.plain = cls.make('plain.ac3', '-c:a', 'ac3', '-ac', '2', '-dsur_mode', 'off')
        # Stereo with a dialogue level other than 31.
        cls.level = cls.make('level.ac3', '-c:a', 'ac3', '-ac', '2', '-dsur_mode', 'off', '-dialnorm', '-24')
        # Stereo marked as Dolby Surround (matrix) encoded.
        cls.matrix = cls.make('matrix.ac3', '-c:a', 'ac3', '-ac', '2', '-dsur_mode', 'on')
        # Stereo marked as Dolby Headphone (alternate syntax, D-316): the header read alone calls it plain.
        cls.headphone = cls.make('hp.ac3', '-c:a', 'ac3', '-ac', '2', '-dsur_mode', 'off', '-dheadphone_mode', 'on')
        # 5.1 surround.
        cls.surround = cls.make('surround.ac3', '-c:a', 'ac3', '-ac', '6')
        # Dolby Digital Plus: plain and with a dialogue level.
        cls.eplain = cls.make('plain.eac3', '-c:a', 'eac3', '-ac', '2', '-dsur_mode', 'off')
        # The E-AC-3 clip with a dialogue level other than 31.
        cls.elevel = cls.make('level.eac3', '-c:a', 'eac3', '-ac', '2', '-dsur_mode', 'off', '-dialnorm', '-24')

    # The first audio stream of a clip, as the worker sees it.
    def stream(self, path):
        # The worker's own probe; the list comprehension keeps audio streams and [0] takes the first.
        return [s for s in worker.probe(path)['streams'] if s['codec_type'] == 'audio'][0]

    # The old answer is unchanged: a dialogue level is still 'metadata' without the split. A failure means callers
    # that do not ask for the split now get a different answer.
    def test_without_the_split_nothing_changes(self):
        # Plain stays plain, a dialogue level stays metadata.
        self.assertEqual(worker.audio_preservation_status(self.plain, self.stream(self.plain)), 'plain')
        # The same call for the dialogue-level clip.
        self.assertEqual(worker.audio_preservation_status(self.level, self.stream(self.level)), 'metadata')

    # With the split, a dialogue level alone is 'hints'; plain and matrix keep their answers. A failure means matrix
    # stereo could be mistaken for harmless hints and replaced.
    def test_the_split_names_hints_only(self):
        # AC-3 and E-AC-3 with a dialogue level; the third argument True turns the split on.
        self.assertEqual(worker.audio_preservation_status(self.level, self.stream(self.level), True), 'hints')
        # The E-AC-3 case.
        self.assertEqual(worker.audio_preservation_status(self.elevel, self.stream(self.elevel), True), 'hints')
        # Plain is still plain.
        self.assertEqual(worker.audio_preservation_status(self.plain, self.stream(self.plain), True), 'plain')
        # The E-AC-3 plain case.
        self.assertEqual(worker.audio_preservation_status(self.eplain, self.stream(self.eplain), True), 'plain')
        # Matrix stereo is never reported as hints.
        self.assertEqual(worker.audio_preservation_status(self.matrix, self.stream(self.matrix), True), 'matrix')

    # The rule replaces plain and hint-only stereo, with the reason for the Run Log. A failure means a safe
    # replacement is not made, or its reason text changed from the wording the owner asked for.
    def test_plain_and_hint_only_stereo_are_replaced(self):
        # Hint-only AC-3: the wording the owner asked for.
        why = worker.automatic_replace_reason(self.level, self.stream(self.level), plain_target())
        # The exact sentence for the Run Log.
        self.assertEqual(why, 'Dolby Digital stereo track 1 replaced by AAC: only dialogue-level and compression hints, '
                              'no surround or matrix encoding')
        # Plain AC-3 and E-AC-3 are replaced too.
        self.assertIn('replaced by AAC', worker.automatic_replace_reason(self.plain, self.stream(self.plain), plain_target()))
        # The Plus case uses its own product name in the text.
        self.assertIn('Dolby Digital Plus stereo track 1',
                      worker.automatic_replace_reason(self.elevel, self.stream(self.elevel), plain_target()))

    # A Dolby Headphone track is never plain, so it is never replaced (D-316).
    def test_dolby_headphone_is_never_replaced(self):
        stream = self.stream(self.headphone)
        self.assertEqual(worker.audio_preservation_status(self.headphone, stream), 'matrix')
        self.assertEqual(worker.audio_preservation_status(self.headphone, stream, True), 'matrix')
        self.assertIsNone(worker.automatic_replace_reason(self.headphone, stream, plain_target()))

    # Matrix, surround and a changed AAC target are never replaced (the answer is None). A failure means information
    # that an AAC copy would lose could be thrown away.
    def test_the_never_cases_are_kept(self):
        # Matrix-encoded stereo.
        self.assertIsNone(worker.automatic_replace_reason(self.matrix, self.stream(self.matrix), plain_target()))
        # 5.1 surround.
        self.assertIsNone(worker.automatic_replace_reason(self.surround, self.stream(self.surround), plain_target()))
        # An AAC target that needs a change: a copy of the plan with a non-empty changes list.
        changed = dict(plain_target(), changes=['Sample rate: 44100 to 48000 Hz'])
        # The rule must refuse because the AAC would not be a straight copy.
        self.assertIsNone(worker.automatic_replace_reason(self.plain, self.stream(self.plain), changed))

    # Streams that are not Dolby Digital stereo are kept without any scan (pure, no ffmpeg). A failure means lossless,
    # other-codec or Atmos tracks could be replaced.
    def test_other_streams_are_kept_without_a_scan(self):
        # Lossless, a different codec and Atmos-labelled streams, each as an ffprobe-style dict.
        base = {'index': 0, 'channels': 2, 'channel_layout': 'stereo'}
        # Four stand-ins: FLAC (lossless), MP3, E-AC-3 labelled Atmos, and TrueHD (lossless).
        for extra in ({'codec_name': 'flac'}, {'codec_name': 'mp3'}, {'codec_name': 'eac3', 'profile': 'Dolby Atmos'},
                      {'codec_name': 'truehd'}):
            # No file is needed because the rule answers before reading it.
            self.assertIsNone(worker.automatic_replace_reason(Path('/nonexistent'), {**base, **extra}, plain_target()))


# Class: the wiring is checked in the source text, because a whole queue job needs a full app run. It protects that
# the setting really travels from the Swift app to the worker; without it the user's choice would have no effect.
class WiringTests(unittest.TestCase):
    # The queue reads only a true value of the job field and passes it to the remux.
    def test_worker_reads_the_setting(self):
        # The worker source.
        text = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        # Both the plan and the remux use the field.
        self.assertIn("job.get('replace_stereo_dolby') is True", text)
        # The remux passes the value on under a different name.
        self.assertIn('replace_stereo_hints=job.get', text)
        # Without the setting the replace check is the old one.
        self.assertIn("(('plain', 'hints') if replace_stereo_hints else ('plain',))", text)

    # The app has the setting off by default and sends it in the job.
    def test_app_sends_the_setting(self):
        # The app source.
        text = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # Off by default, in Settings, and in the job.
        self.assertIn('private var replaceStereoDolby = false', text)
        # The label the user sees in Settings.
        self.assertIn('Replace stereo Dolby Digital with AAC automatically', text)
        # The field in the job sent to the worker.
        self.assertIn('replace_stereo_dolby: AudioSettings.replacesStereoDolby', text)


# Standard idiom: running this file directly runs its tests.
if __name__ == '__main__':
    # Start the unittest runner.
    unittest.main()
