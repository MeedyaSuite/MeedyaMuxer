# Checks that a track in its container's usual audio format is titled without the format name (D-493).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""No files are made: tracks are hand-written ffprobe-style descriptions."""
# Path: object-style file paths that work from any current folder.
from pathlib import Path
# sys: edits the import search path.
import sys
# unittest: the standard test framework.
import unittest

# Put src/ on the import path so the worker modules load without installing anything.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# The main worker module (titles).
import remux_helper as worker


# Build a minimal audio stream description. Input: codec, layout and channels, optional extra keys. Output: a stream dict.
def track(codec, layout='stereo', channels=2, **extra):
    # The stream with an English language tag and no flags.
    return dict({'codec_type': 'audio', 'codec_name': codec, 'channels': channels, 'channel_layout': layout,
                 'tags': {'language': 'eng'}, 'disposition': {}}, **extra)


# Protects D-493. A failure means native-format tracks are named like others, or a non-native or unknown container loses its
# format name.
class NativeAudioTitleTests(unittest.TestCase):
    # Scenario: every native pair loses the format word, for stereo and 5.1.
    def test_native_pairs_drop_the_format(self):
        # (extension, codec) pairs the owner named.
        pairs = [('.mp4', 'aac'), ('.m4v', 'aac'), ('.m4a', 'aac'), ('.mov', 'aac'), ('.MP4', 'aac'),
                 ('.webm', 'opus'), ('.ogg', 'opus'), ('.ogg', 'vorbis')]
        # Check each pair.
        for extension, codec in pairs:
            # subTest reports each failing pair separately.
            with self.subTest(extension=extension, codec=codec):
                # Stereo is just the language.
                stereo = track(codec)
                self.assertEqual(worker.auto_track_title(stereo, stereo, None, None, extension), 'English')
                # 5.1 keeps its layout words.
                surround = track(codec, '5.1', 6)
                self.assertEqual(worker.auto_track_title(surround, surround, None, None, extension), 'English · 5.1 Surround')

    # Scenario: everything else keeps the format name: MKV and MKA, other codecs in MP4, WebM Vorbis, unknown container, option off.
    def test_other_cases_keep_the_name(self):
        # AAC in MKV and MKA is named.
        aac = track('aac', '5.1', 6)
        for extension in ('.mkv', '.mka'):
            self.assertEqual(worker.auto_track_title(aac, aac, None, None, extension), 'English · AAC 5.1 Surround')
        # AC-3 in MP4 is named.
        ac3 = track('ac3', '5.1', 6)
        self.assertEqual(worker.auto_track_title(ac3, ac3, None, None, '.mp4'), 'English · Dolby Digital 5.1 Surround')
        # Vorbis in WebM is not on the owner's list, so it is named.
        vorbis = track('vorbis')
        self.assertEqual(worker.auto_track_title(vorbis, vorbis, None, None, '.webm'), 'English · VORBIS')
        # No container given: the old wording.
        stereo = track('aac')
        self.assertEqual(worker.auto_track_title(stereo, stereo, None), 'English · AAC')

    # Scenario: extra words stay when the format word goes.
    def test_extra_words_stay(self):
        # A mono track keeps 'Mono'.
        mono = track('aac', 'mono', 1)
        self.assertEqual(worker.auto_track_title(mono, mono, None, None, '.m4a'), 'English · Mono')
        # A commentary role stays (a copy keeps its own name, so use a re-encode to AAC).
        commentary = track('ac3', '5.1', 6, disposition={'comment': 1})
        aac = dict(commentary, codec_name='aac')
        self.assertEqual(worker.auto_track_title(commentary, aac, 'aac', None, '.mp4'),
                         'English · 5.1 Surround · Commentary')
        # The same in MKV names the format.
        self.assertEqual(worker.auto_track_title(commentary, aac, 'aac', None, '.mkv'),
                         'English · AAC 5.1 Surround · Commentary')
        # A downmix re-encoded to AAC says so and nothing else.
        source = track('ac3', '5.1', 6)
        downmix = track('aac')
        self.assertEqual(worker.auto_track_title(source, downmix, 'aac', None, '.mp4'), 'English · Downmix')
        # An Auro-3D name stays.
        auro = track('aac', '5.1', 6, tags={'language': 'eng', 'title': 'Auro-3D'})
        self.assertTrue(worker.auto_track_title(auro, auro, None, None, '.mp4').endswith(' · Auro-3D'))
        # Two-channel kinds are added after the title by the caller and so stay with the bare language.
        from stereo_kind import title_with_kinds
        self.assertEqual(title_with_kinds('English', [('dolby_surround', 'sound')]), 'English · Dolby Surround')

    # Scenario: a Dolby Pro Logic AAC keeps its Pro Logic words in a native container.
    def test_pro_logic_words_stay(self):
        # AAC marked Dolby Pro Logic II in its title.
        pl = track('aac', tags={'language': 'eng', 'title': 'Dolby Pro Logic II'})
        self.assertEqual(worker.auto_track_title(pl, pl, None, None, '.mp4'), 'English · Dolby Pro Logic II')
        self.assertEqual(worker.auto_track_title(pl, pl, None, None, '.mkv'), 'English · AAC with Dolby Pro Logic II')

    # Scenario: the lookup helper itself, including a missing container.
    def test_helper(self):
        self.assertTrue(worker.is_native_audio_format('.mov', 'aac'))
        self.assertFalse(worker.is_native_audio_format(None, 'aac'))
        self.assertFalse(worker.is_native_audio_format('.mkv', 'aac'))
        self.assertFalse(worker.is_native_audio_format('.webm', 'aac'))


if __name__ == '__main__':
    unittest.main()
