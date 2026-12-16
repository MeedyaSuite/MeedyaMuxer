# Build 84 package P4: wrong sound labels (#498, #499, #508; D-310, D-311, D-318). One case per numbered point of the plan.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Point 1 DTS-UHD names, 2 flagged DTS stays out of the binaural group, 3 fallback kind, 4 'Not known' compression,
5 'headphone mix' and 'headphone x' are headphone-processed, 6 MKV to MP4 keeps a MeedyaMeta: track mark."""
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import library_metadata as library
import properties_model
import remux_helper as worker
import stereo_kind

FFMPEG = shutil.which('ffmpeg')


# A sound stream as FFprobe reports it, limited to what these checks read.
def sound(index=0, codec='dts', channels=2, **more):
    return {'index': index, 'codec_type': 'audio', 'codec_name': codec, 'channels': channels,
            'channel_layout': 'stereo' if channels == 2 else '5.1', 'disposition': {}, 'tags': {}, **more}


class SoundLabelTests(unittest.TestCase):
    # Point 1: FFmpeg 9.1 gives DTS-UHD no codec name, only the tag dtsx; both lists must say DTS, not 'unknown'.
    def test_1_dts_uhd_is_named_in_describe_and_join_labels(self):
        uhd = sound(channels=6, codec_tag_string='dtsx')
        del uhd['codec_name']
        text = worker.describe({'streams': [uhd], 'chapters': []})
        self.assertNotIn('unknown', text)
        self.assertIn('DTS:X Profile 2', text)
        self.assertTrue(worker.join_audio_label(uhd).startswith('DTS:X Profile 2'))
        # A stream with neither a name nor a DTS-UHD tag still reads 'unknown'.
        plain = {'index': 1, 'codec_type': 'audio'}
        self.assertIn('unknown', worker.describe({'streams': [plain], 'chapters': []}))

    # Point 2 (regression only): a DTS stereo track the stream flag marks as a headphone mix, with a plain title, is made
    # for headphones and so is kept as its own source, and is not put in the binaural group.
    def test_2_flagged_dts_with_a_plain_title_is_not_binaural(self):
        track = sound(tags={'title': 'English'})
        findings = [('dts_headphone', 'sound')]
        with patch.object(worker, 'stereo_findings', return_value=findings):
            mix = worker.companion_mix(track, {'streams': [track]})
            group = worker.companion_source_group(track, None, {'streams': [track]})
        self.assertNotIn('binaural', mix)
        self.assertIn('headphone processed', mix)
        self.assertEqual(group[2], 0)

    # Point 3: only DTS-HD Master Audio is the lossless 'dts_hd' kind; High Resolution Audio is lossy and falls back as DTS.
    def test_3_hra_is_plain_dts_for_fallbacks_and_ma_is_dts_hd(self):
        self.assertEqual(worker.audio_fallback_kind(sound(profile='DTS-HD HRA')), 'dts')
        self.assertEqual(worker.audio_fallback_kind(sound(profile='DTS-HD MA')), 'dts_hd')
        self.assertEqual(worker.audio_fallback_kind(sound(profile='DTS-HD MA + DTS:X')), 'dts_hd')
        self.assertEqual(worker.audio_fallback_kind(sound(profile='DTS')), 'dts')

    # Point 4: a DTS stream with no profile might be core or Master Audio, so Properties says 'Not known', not 'Lossy'.
    def test_4_dts_without_a_profile_is_not_known(self):
        self.assertEqual(properties_model.ff_compression({'codec_name': 'dts'}), 'Not known')
        self.assertEqual(properties_model.ff_compression({'codec_name': 'dts', 'profile': 'DTS'}), 'Lossy')
        self.assertEqual(properties_model.ff_compression({'codec_name': 'dts', 'profile': 'DTS-HD MA'}), 'Lossless')
        self.assertEqual(properties_model.ff_compression({'codec_name': 'ac3'}), 'Lossy')

    # Point 5: "headphone mix" and "headphone x" in a title are processed for headphones (D-318), no longer binaural (D-311).
    def test_5_headphone_mix_titles_are_headphone_processed_not_binaural(self):
        for title in ('Headphone mix', 'Headphone X', 'Headphone:X', 'English headphone-mix'):
            track = sound(codec='ac3', tags={'title': title})
            kinds = {kind for kind, _ in stereo_kind.classify(track)}
            self.assertIn('headphone_processed', kinds, title)
            self.assertNotIn('binaural', kinds, title)
        # The word binaural still means binaural.
        self.assertIn('binaural', {k for k, _ in stereo_kind.classify(sound(codec='ac3', tags={'title': 'Binaural'}))})
        # The title pattern of companion_mix on its own (the sound findings are stubbed empty).
        with patch.object(worker, 'stereo_findings', return_value=[]):
            self.assertEqual(worker.companion_mix(sound(codec='ac3', tags={'title': 'Headphone X'}), None),
                             ('headphone processed',))
            self.assertEqual(worker.companion_mix(sound(codec='ac3', tags={'title': 'Binaural'}), None), ('binaural',))

    # Point 6: the track-mark name matches any letter case, with or without the MeedyaMeta: prefix.
    def test_6_track_metadata_key_ignores_prefix_and_case(self):
        for name in ('isBinaural', 'MeedyaMeta:isBinaural', 'meedyameta:ISBINAURAL', 'isbinaural'):
            self.assertEqual(library.track_metadata_key(name), 'isBinaural', name)
        self.assertIsNone(library.track_metadata_key('title'))

    # Point 6 end to end: an MKV whose sound track carries MeedyaMeta:isBinaural keeps the mark in the MP4.
    @unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
    def test_6_mkv_to_mp4_keeps_a_prefixed_track_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / 'in.mkv', Path(folder) / 'out.mp4'
            subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=24:d=1',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                            '-c:a', 'aac', '-ac', '2', '-metadata:s:a:0', 'MeedyaMeta:isBinaural=Y', str(source)], check=True)
            job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
                   'audio_changes': False, 'titles': []}
            printed = io.StringIO()
            with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                    patch.object(worker, 'check_dependencies', return_value=True):
                try:
                    worker.run_native_job(job, batch=True)
                except SystemExit as stopped:
                    self.assertFalse(stopped.code, printed.getvalue())
            tags = worker.probe(output)['streams'][1].get('tags', {})
            self.assertEqual(tags.get('isBinaural'), 'Y', tags)


if __name__ == '__main__':
    unittest.main()
