# A join that re-encodes sound keeps every Dolby setting and every speaker, or refuses (#515, #516, build 84 P3).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Clips are generated here with FFmpeg: a tiny H.264 clip with generated sound. Nothing is played. The settings are
read back with the one full Dolby reader in audio_reencode (D-307)."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# subprocess runs FFmpeg to build the clips.
import subprocess
# sys: edits the import search path.
import sys
# tempfile: scratch folders that delete themselves.
import tempfile
# unittest: the standard test framework.
import unittest
# patch swaps a function for the length of one test.
from unittest.mock import patch

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the path for the shared fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Test fixtures: tool paths and generators of small clips.
import media_fixtures as media
# The one full Dolby reader.
import audio_reencode as reencode
# The main worker module (probe and join).
import remux_helper as worker

# True only when ffmpeg, x264 and the two Dolby encoders are present.
READY = bool(media.FFMPEG) and media.has_encoder('libx264') and media.has_encoder('ac3') and media.has_encoder('eac3')

# The settings an AC-3 5.1 reference states (extended downmix levels, Surround EX, headphone, mixing level and so on).
AC3_OPTIONS = ['-dsurex_mode', '2', '-dheadphone_mode', '2', '-ltrt_cmixlev', '0.595', '-ltrt_surmixlev', '0.5',
               '-loro_cmixlev', '0.707', '-loro_surmixlev', '0.5', '-dmix_mode', '1', '-mixing_level', '100',
               '-room_type', '1', '-dialnorm', '-27', '-ad_conv_type', '1']
# The settings an E-AC-3 5.1 reference states.
EAC3_OPTIONS = ['-ltrt_cmixlev', '0.595', '-ltrt_surmixlev', '0.5', '-loro_cmixlev', '0.707', '-loro_surmixlev', '0.5',
                '-dmix_mode', '1', '-mixing_level', '100', '-room_type', '1', '-dialnorm', '-27', '-ad_conv_type', '1']


# Protects joins that re-encode sound. A failure means a setting was dropped without being said, or a track lost speakers
# and was published anyway. Skipped without the tools.
@unittest.skipUnless(READY, 'FFmpeg with x264, ac3 and eac3 is needed')
class JoinSoundTests(unittest.TestCase):
    # Make the clips once.
    @classmethod
    def setUpClass(cls):
        # Scratch folder object that cleans itself up.
        folder = tempfile.TemporaryDirectory()
        # Register the cleanup for when the class finishes.
        cls.addClassCleanup(folder.cleanup)
        # Path of the scratch folder.
        cls.folder = Path(folder.name)
        # One plain 2 second clip without sound, for the picture.
        cls.picture = media.make_clip(cls.folder / 'picture.mkv', media.H264, 0, seconds=2, sound=False)
        # Reference clips with Dolby sound, and PCM clips with the same speakers.
        cls.ac3 = cls.clip('ac3', ['-c:a', 'ac3', '-b:a', '640k', *AC3_OPTIONS], 6)
        cls.eac3 = cls.clip('eac3', ['-c:a', 'eac3', '-b:a', '768k', *EAC3_OPTIONS], 6)
        # The same settings at a lower bit rate: converting them to the reference changes the format's bit rate and nothing else.
        # (Without the headphone mark, which no Dolby encoder is given, so a clip that states it is refused, not converted.)
        cls.ac3_low = cls.clip('ac3low', ['-c:a', 'ac3', '-b:a', '448k', *AC3_OPTIONS[:2], *AC3_OPTIONS[4:]], 6)
        cls.eac3_low = cls.clip('eac3low', ['-c:a', 'eac3', '-b:a', '448k', *EAC3_OPTIONS], 6)
        cls.pcm51 = cls.clip('pcm51', ['-c:a', 'pcm_s24le'], 6)
        cls.pcm71 = cls.clip('pcm71', ['-c:a', 'pcm_s24le'], 8)

    # Make one clip: the picture plus generated sound of that many channels at 48 kHz, encoded as given.
    @classmethod
    def clip(cls, name, encoder, channels):
        # Where the clip goes.
        path = cls.folder / f'{name}.mkv'
        # The same noise in every channel (pan names every channel).
        pan = f'pan={"7.1" if channels == 8 else "5.1"}|' + '|'.join(f'c{i}=c0' for i in range(channels))
        # Build it; the picture is copied as it is.
        subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(cls.picture), '-f', 'lavfi', '-i',
                        f'anoisesrc=r=48000:a=0.3:seed=3:d=2,{pan}', '-map', '0:v', '-map', '1:a', '-c:v', 'copy',
                        *encoder, str(path)], check=True)
        # Return it.
        return path

    # The first audio track of a probed clip.
    def sound(self, movie):
        # The first track whose type is audio.
        return next(track for track in movie['streams'] if track['codec_type'] == 'audio')

    # The settings the full reader finds in the first frame of a track of a file.
    def settings(self, path, track):
        # Read the first frame; None would mean it cannot be read.
        found = reencode.first_settings(worker.tool('ffmpeg'), worker.tool('ffprobe'), path, track['index'],
                                        track['codec_name'])
        # The reader must be able to read it.
        self.assertIsNotNone(found)
        # Return everything it states.
        return found

    # Convert the PCM clip's sound to the reference's format and return the output path and the probe of it.
    def convert(self, pcm, reference, name, target=None):
        # The two probes.
        movie, other = worker.join_probe(pcm), worker.join_probe(reference)
        # The reference track is the format to match unless the test changes it.
        target = target or self.sound(other)
        # One conversion: the PCM track to the target.
        conversions = [(self.sound(movie), target)]
        # As a real join does first: note whether the converted track may carry a surround mark (D-631).
        worker.join_mark_whole_tracks([pcm], [movie], [conversions], 'keep')
        # Silence the progress lines.
        # (A Dolby clip always loses its night-mode values, which the person agrees to; this test is about the settings, so the
        # agreement is taken as given.)
        with patch.object(worker, 'progress'), patch.object(worker, 'agree_to_losses', lambda *args, **kwargs: None):
            # Convert into its own folder.
            return worker.convert_join_audio(pcm, movie, conversions, reference, self.folder / name)

    # Scenario (a): an AC-3 5.1 reference with Surround EX, the extended downmix and a mixing level, joined with an AC-3 clip
    # that states the same settings (a clip that did not state them is refused: D-486, see the next test). Every setting the re-encode carries must read back from the converted track.
    def test_ac3_settings_all_read_back(self):
        # What the reference states, and what the encoder can be given.
        wanted = reencode.carried(self.settings(self.ac3, self.sound(worker.join_probe(self.ac3))), 'ac3')
        # The test is only meaningful if these settings are really on the reference.
        for name in ('dsurex_mode', 'ltrt_cmixlev', 'loro_cmixlev', 'ltrt_surmixlev', 'loro_surmixlev', 'dmix_mode',
                     'mixing_level', 'room_type', 'dialnorm', 'ad_conv_type'):
            # Present on the reference.
            self.assertIn(name, wanted)
        # Convert.
        output, movie = self.convert(self.ac3_low, self.ac3, 'a')
        # Read the converted track back.
        written = self.settings(output, self.sound(movie))
        # Every carried setting reads back unchanged.
        for name, value in wanted.items():
            # Compared as text, as the re-encode check does.
            self.assertEqual(str(written.get(name)), str(value), name)
        # The speakers are the reference's.
        self.assertEqual(worker.join_track_signature(self.sound(movie))['channel_layout'],
                         worker.join_track_signature(self.sound(worker.join_probe(self.ac3)))['channel_layout'])

    # A clip that does not state the settings the matched file states is refused, in words that say the matched file has them
    # (not that this track would lose them), and nothing is written (D-486, D-491).
    def test_settings_only_the_matched_file_states_are_refused(self):
        # Convert the plain PCM clip to the reference with all the settings.
        with self.assertRaises(ValueError) as caught:
            # One conversion.
            self.convert(self.pcm51, self.ac3, 'a2')
        # The dialogue level is no longer a reason: the clip is given the film's number (D-567); the other settings still refuse.
        self.assertNotIn('states its own dialogue level', str(caught.exception))
        # Not the reversed wording.
        self.assertNotIn('would be lost', str(caught.exception))

    # Scenario (b): an E-AC-3 reference. The downmix levels, which the old reader ignored, are kept.
    def test_eac3_downmix_levels_kept(self):
        # What the reference states, and what the encoder can be given.
        wanted = reencode.carried(self.settings(self.eac3, self.sound(worker.join_probe(self.eac3))), 'eac3')
        # The downmix levels and mode are on the reference.
        for name in ('loro_cmixlev', 'loro_surmixlev', 'dmix_mode', 'dialnorm'):
            # Present on the reference.
            self.assertIn(name, wanted)
        # Convert.
        output, movie = self.convert(self.eac3_low, self.eac3, 'b')
        # Read the converted track back.
        written = self.settings(output, self.sound(movie))
        # Every carried setting reads back unchanged.
        for name, value in wanted.items():
            # Compared as text.
            self.assertEqual(str(written.get(name)), str(value), name)

    # Scenario (c): the target is patched to E-AC-3 7.1, which the encoder would fold down to 5.1 without saying so.
    # The join refuses before encoding and leaves no output file.
    def test_seven_one_target_is_refused_with_no_output(self):
        # A 7.1 E-AC-3 target made from the real one.
        target = dict(self.sound(worker.join_probe(self.eac3)), channels=8, channel_layout='7.1')
        # The conversion is refused.
        with self.assertRaises(ValueError) as caught:
            # Convert the 7.1 PCM clip to it.
            self.convert(self.pcm71, self.eac3, 'c', target)
        # The reason names the speakers.
        self.assertIn('speaker layout', str(caught.exception))
        # Nothing was written.
        self.assertEqual(list((self.folder / 'c').glob('*')), [])

    # A setting the encoder refuses is a loss the person must agree to: refused when not agreed, and written without
    # the setting (and never silently) when agreed.
    def test_refused_setting_needs_agreement(self):
        # The plan for the AC-3 reference, with the encoder pretending to refuse the service type.
        movie = worker.join_probe(self.pcm51)
        # The reference's own track.
        reference = self.sound(worker.join_probe(self.ac3))
        # The clip's track.
        track = self.sound(movie)
        # Pretend the encoder refuses one setting.
        with patch.object(reencode, 'refused_settings', return_value=['dsurex_mode']):
            # The plan.
            settings, lost = worker.join_dolby_plan(self.ac3, reference, track, 'ac3', '5.1(side)', 48000)
        # It is not passed to the encoder.
        self.assertNotIn('dsurex_mode', settings)
        # The others are.
        self.assertIn('dialnorm', settings)
        # It is named as a loss, with a phrase the loss list reads.
        self.assertEqual(len(lost), 1)
        # The phrase is about this audio track.
        self.assertTrue(lost[0].startswith(f'audio track {track["index"] + 1}: Dolby '))
        # Not agreed: refused.
        with patch.dict(worker.detail_approval, {'accepted': set(), 'confirm': None}):
            # The refusal.
            with self.assertRaises(worker.UnagreedLosses):
                # Check the agreement.
                worker.agree_to_losses(lost, lambda text: None, worker.JOIN_SOUND_ADVICE)
        # Agreed by its id (the phrase without the detail in brackets): accepted.
        with patch.dict(worker.detail_approval, {'accepted': {worker.predicted_name(lost[0])}, 'confirm': None}):
            # No error.
            worker.agree_to_losses(lost, lambda text: None, worker.JOIN_SOUND_ADVICE)
        # The same phrase becomes an item a person can read.
        item = worker.loss_items.make_item(lost[0], movie, 'MKV', 'clip.mkv')
        # Its id is what the approval matched.
        self.assertEqual(item['id'], worker.predicted_name(lost[0]))

    # Scenario (d): a clip that has no sound of its own gets a silent track; it must keep the reference's settings.
    def test_silence_fill_keeps_the_settings(self):
        # The reference clip (with sound) and the picture-only clip.
        movies = [worker.join_probe(self.ac3), worker.join_probe(self.picture)]
        # The reference's sound track number.
        index = self.sound(movies[0])['index']
        # One audio row: the first clip's track is used as is; the second clip has none, so it is made.
        rows = [{'type': 'audio', 'template': (0, index), 'cells': [index, None]}]
        # Silence the progress lines.
        with patch.object(worker, 'progress'):
            # Arrange the picture-only clip.
            output, movie = worker.arrange_join_clip(1, [self.ac3, self.picture], [self.ac3, self.picture], movies,
                                                     rows, self.folder / 'd')
        # What the reference states and what is carried.
        wanted = reencode.carried(self.settings(self.ac3, self.sound(movies[0])), 'ac3')
        # Read back from the made silence.
        written = self.settings(output, self.sound(movie))
        # Every carried setting reads back unchanged.
        for name, value in wanted.items():
            # Compared as text.
            self.assertEqual(str(written.get(name)), str(value), name)


# Run the tests when the file is run directly.
if __name__ == '__main__':
    # unittest's own runner.
    unittest.main()
