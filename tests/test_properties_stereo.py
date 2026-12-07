# Stereoscopic (3D and two-view) video in the Properties view: the facts our check reads and the badge they raise.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small synthetic files only: MP4 files built box by box (no picture data), and Matroska files made with FFmpeg and
mkvmerge when those programs are installed. Real MV-HEVC encoding is not attempted, so the MV-HEVC cases test the box
layout measured on an Apple-style file, not a decoder."""
# os.environ is read to find the tools.
import os
# struct packs the big-endian box fields.
import struct
# subprocess runs FFmpeg and mkvmerge to make the Matroska files.
import subprocess
# sys.path is extended so src/ can be imported.
import sys
# tempfile makes the scratch folder.
import tempfile
# unittest is the test framework.
import unittest
# Path builds file paths; shutil.which finds the tools.
from pathlib import Path
import shutil

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
# The code under test.
import properties_ours as ours
import properties_model as model
# box() builds one MP4 box.
from library_metadata import box


# A full box (version and flags first), as most MP4 boxes are.
def full(kind, data):
    return box(kind, b'\0\0\0\0' + data)


# A video sample entry with the given child boxes: 78 fixed bytes, then the children.
def entry(fourcc, *children):
    return box(fourcc, b'\0' * 78 + b''.join(children))


# A track box. `handler` is vide or meta; `entries` go in the sample description; `tref` is an optional track reference box.
def track(track_id, handler, entries=(), tref=b'', extra=b''):
    # tkhd version 0: 4 bytes version and flags, 8 of times, then the track id; the box must reach past the alternate group.
    tkhd = full(b'tkhd', struct.pack('>IIII', 0, 0, track_id, 0) + b'\0' * 60)
    stsd = full(b'stsd', struct.pack('>I', len(entries)) + b''.join(entries))
    minf = box(b'minf', box(b'stbl', stsd))
    hdlr = full(b'hdlr', b'\0\0\0\0' + handler + b'\0' * 12)
    return box(b'trak', tkhd + tref + box(b'mdia', hdlr + minf) + extra)


# A whole small MP4 file: a file type box and a movie box.
def mp4_file(path, *tracks):
    Path(path).write_bytes(box(b'ftyp', b'isom\0\0\0\0isom') + box(b'moov', b''.join(tracks)))


# Apple's two-eye box: vexu holding must (a list of required boxes) and eyes holding stri.
def vexu(flags):
    return box(b'vexu', box(b'must', b'\0\0\0\0eyes') + box(b'eyes', full(b'stri', bytes([flags]))))


# The Dolby Vision configuration box dvvC for a profile and level (version 1.0, rpu and base layer present).
def dvvc(profile, level):
    word = (profile << 9) | (level << 3) | 0b101
    return box(b'dvvC', bytes([1, 0]) + struct.pack('>H', word) + b'\0' * 20)


# One tool-made scratch folder for the whole class.
class StereoFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.scratch.name)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    # Helper: facts of stream 0 of an MP4 that has one video track (id 1) with these sample entries.
    def mp4_facts(self, *entries, extra_tracks=(), stream=None):
        path = self.dir / 'x.mp4'
        mp4_file(path, track(1, b'vide', entries), *extra_tracks)
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'id': '0x1', **(stream or {})}]}
        return ours.stereo_facts(str(path), movie)['streams'].get('0', {})

    # Scenario: Apple-style MV-HEVC as measured on the 3D example (lhvC, vexu with must and eyes, Dolby Vision profile 20 in dvvC, two descriptions). A failure means the owner's real files would show no 3D row or badge.
    def test_mv_hevc_with_dolby_vision_profile_20(self):
        first = entry(b'dvh1', box(b'hvcC', b'\1' * 23), box(b'lhvC', b'\1' * 10), dvvc(20, 8), vexu(0))
        second = entry(b'dvh1', box(b'hvcC', b'\1' * 23), box(b'lhvC', b'\1' * 10), dvvc(20, 8), vexu(0))
        facts = self.mp4_facts(first, second)
        self.assertEqual(facts['video.spatial'], 'Two views in separate layers (MV-HEVC)')
        self.assertIn('Two views, one for each eye', facts['video.spatial_views'])
        self.assertIn('does not say which eye', facts['video.spatial_views'])
        self.assertEqual(facts['video.dolby_vision_profile'], 'Profile 20 (two views, one for each eye), level 8')
        self.assertIn('lhvC', facts['video.stereo_source'])
        self.assertIn('vexu', facts['video.stereo_source'])
        self.assertNotIn('video.stereo', facts)
        # The two descriptions say the same thing, so the profile is listed once.
        self.assertEqual(facts['video.dolby_vision_profile'].count('Profile'), 1)

    # Scenario: eye flags 3 (both eyes) and 11 (both, swapped), and FFprobe's own view list. A failure means the views line is wrong or the view numbers are dropped.
    def test_eye_flags_and_view_ids(self):
        both = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1'), vexu(3)))
        self.assertIn('the left and right eye', both['video.spatial_views'])
        swapped = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1'), vexu(11)))
        self.assertIn('swapped', swapped['video.spatial_views'])
        ids = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), stream={'view_ids_available': '0,1'})
        self.assertIn('2 views (view numbers 0, 1)', ids['video.spatial_views'])

    # Scenario: MP4 st3d top-bottom, side-by-side and flat (0). A failure means a packed layout is missed or a flat picture is called 3D.
    def test_st3d_modes(self):
        top = self.mp4_facts(entry(b'avc1', full(b'st3d', b'\1')))
        self.assertEqual(top['video.stereo'], 'Top and bottom, left eye on top')
        side = self.mp4_facts(entry(b'avc1', full(b'st3d', b'\2')))
        self.assertEqual(side['video.stereo'], 'Side by side, left eye on the left')
        self.assertNotIn('video.spatial', side)
        self.assertEqual(self.mp4_facts(entry(b'avc1', full(b'st3d', b'\0'))), {})
        self.assertEqual(self.mp4_facts(entry(b'avc1')), {})

    # Scenario: a timed data track holding Apple's parallax-coverage key, linked to the picture by cdsc. A failure means the extra track is not noted, or is attached to a picture it does not describe.
    def test_parallax_coverage_track(self):
        meta = track(2, b'meta', (box(b'mebx', b'\0' * 8 + ours.PARALLAX_KEY),), tref=box(b'tref', box(b'cdsc', struct.pack('>I', 1))))
        facts = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), extra_tracks=(meta,))
        self.assertIn('parallax-coverage', facts['video.parallax'])
        # A link to some other track id: the picture is not described.
        other = track(2, b'meta', (box(b'mebx', b'\0' * 8 + ours.PARALLAX_KEY),), tref=box(b'tref', box(b'cdsc', struct.pack('>I', 9))))
        self.assertNotIn('video.parallax', self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), extra_tracks=(other,)))

    # Scenario: Dolby Vision profile 8 on an ordinary picture. A failure means profile 8 is called two-view, or an ordinary file gets a 3D badge.
    def test_ordinary_dolby_vision_is_not_stereoscopic(self):
        facts = self.mp4_facts(entry(b'dvh1', dvvc(8, 6)))
        self.assertEqual(facts, {'video.dolby_vision_profile': 'Profile 8, level 6'})

    # Scenario: FFprobe's own Stereo 3D side data on a file with no container boxes (for example a transport stream). A failure means those files lose the 3D row.
    def test_ffprobe_side_data_only(self):
        stream = {'side_data_list': [{'side_data_type': 'Stereo 3D', 'type': 'side by side', 'inverted': 1}]}
        facts = ours.stereo_describe(stream)
        self.assertEqual(facts['video.stereo'], 'Side by side, right eye first')
        self.assertEqual(ours.stereo_describe({'side_data_list': [{'side_data_type': 'Stereo 3D', 'type': '2D'}]}), {})

    # Scenario: a damaged MP4. A failure means one bad file stops the whole Properties tab instead of giving no stereoscopic rows.
    def test_damaged_file_gives_nothing(self):
        path = self.dir / 'bad.mp4'
        path.write_bytes(b'\0\0\0\x20moov' + b'junk')
        movie = {'streams': [{'index': 0, 'codec_type': 'video'}]}
        self.assertEqual(ours.stereo_facts(str(path), movie), {'streams': {}})

    # Scenario: every Matroska StereoMode number from 1 to 14 has a name. A failure means a layout shows as nothing.
    def test_every_matroska_mode_is_named(self):
        self.assertEqual(sorted(ours.MKV_STEREO_MODES), list(range(1, 15)))
        self.assertEqual(ours.stereo_describe({}, None, 11)['video.stereo'], 'Side by side, right eye first')
        self.assertEqual(ours.stereo_describe({}, None, 0), {})

    # Scenario: real Matroska files made with FFmpeg and mkvmerge (skipped when they are not installed). A failure means the Matroska reader and the mode names have drifted apart.
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('mkvmerge') and shutil.which('ffprobe'), 'needs ffmpeg, ffprobe and mkvmerge')
    def test_real_matroska_files(self):
        plain = self.dir / 'plain.mp4'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=128x64:rate=10:duration=1', '-c:v', 'libx264',
                        str(plain)], check=True)
        for number, name in ((1, 'Side by side, left eye first'), (3, 'Top and bottom, left eye first')):
            out = self.dir / f'm{number}.mkv'
            subprocess.run(['mkvmerge', '-o', str(out), '--stereo-mode', f'0:{number}', str(plain)], check=True, capture_output=True)
            probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(out)], check=True, capture_output=True)
            import json
            movie = json.loads(probe.stdout)
            facts = ours.stereo_facts(str(out), movie)['streams']['0']
            self.assertEqual(facts['video.stereo'], name)
        # A flat file gives nothing.
        flat = self.dir / 'flat.mkv'
        subprocess.run(['mkvmerge', '-o', str(flat), str(plain)], check=True, capture_output=True)
        movie = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(flat)], check=True, capture_output=True).stdout)
        self.assertEqual(ours.stereo_facts(str(flat), movie), {'streams': {}})


# The merged model: rows and badges.
class StereoModel(unittest.TestCase):
    # Helper: a model for a one-video-stream file where our check supplied these facts.
    def built(self, facts):
        ffprobe = {'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2', 'filename': '/x/a.mp4'},
                   'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'width': 3840, 'height': 2160}]}
        return model.build_model(file={'path': '/x/a.mp4', 'name': 'a.mp4'}, ffprobe=ffprobe, ours={'streams': {'0': facts}})

    # Scenario: two-view facts reach a Stereoscopic group and a Spatial video badge. A failure means the Properties view still hides spatial video.
    def test_spatial_rows_and_badge(self):
        built = self.built({'video.spatial': 'Two views, one for each eye', 'video.spatial_views': 'Two views, one for each eye',
                            'video.dolby_vision_profile': 'Profile 20 (two views, one for each eye), level 8'})
        section = next(s for s in built['sections'] if s['id'] == 'stream:0')
        self.assertIn('Spatial video', [b['text'] for b in section['badges']])
        ids = {f['id'] for g in section['groups'] for f in g['facts']}
        self.assertTrue({'video.spatial', 'video.spatial_views', 'video.dolby_vision_profile'} <= ids)
        self.assertIn('Stereoscopic', [g['title'] for g in section['groups']])

    # Scenario: a packed layout gets the 3D badge, not the Spatial video one; a flat file gets neither. A failure means the badge names the wrong kind of 3D.
    def test_packed_layout_gets_the_3d_badge(self):
        built = self.built({'video.stereo': 'Side by side, left eye first'})
        texts = [b['text'] for b in next(s for s in built['sections'] if s['id'] == 'stream:0')['badges']]
        self.assertIn('3D', texts)
        self.assertNotIn('Spatial video', texts)
        flat = [b['text'] for b in next(s for s in self.built({})['sections'] if s['id'] == 'stream:0')['badges']]
        self.assertFalse({'3D', 'Spatial video'} & set(flat))


if __name__ == '__main__':
    unittest.main()
