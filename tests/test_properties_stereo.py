# Stereoscopic (3D and two-view) video in the Properties view: the facts our check reads and the badge they raise.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Small synthetic files only: MP4 files built box by box (no picture data), and Matroska files made with FFmpeg and
mkvmerge when those programs are installed. Real MV-HEVC encoding is not attempted, so the MV-HEVC cases test the box
layout measured on an Apple-style file, not a decoder."""
# json parses FFprobe's output.
import json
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
# shutil.which looks a program up on PATH; used to decide whether the Matroska test can run.
import shutil

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# Put src/ first on the import path so the modules under test are found without installing them.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The code under test.
import properties_ours as ours
# properties_model builds the merged model (sections, badges, groups) that the second test class checks.
import properties_model as model
# box() builds one MP4 box.
from library_metadata import box


# A full box (version and flags first), as most MP4 boxes are.
def full(kind, data):
    # A full box is a plain box whose payload starts with four zero bytes (version 0, flags 0); then the caller's data follows.
    return box(kind, b'\0\0\0\0' + data)


# A video sample entry with the given child boxes: 78 fixed bytes, then the children.
def entry(fourcc, *children):
    # Sample entries start with 78 fixed bytes (reserved fields, size, depth and so on) before the child boxes, so the readers must skip exactly that much.
    return box(fourcc, b'\0' * 78 + b''.join(children))


# A track box. `handler` is vide or meta; `entries` go in the sample description; `tref` is an optional track reference box.
def track(track_id, handler, entries=(), tref=b'', extra=b''):
    # tkhd version 0: 4 bytes version and flags, 8 of times, then the track id; the box must reach past the alternate group.
    tkhd = full(b'tkhd', struct.pack('>IIII', 0, 0, track_id, 0) + b'\0' * 60)
    # stsd (sample description) holds a 4-byte entry count and then the entries themselves.
    stsd = full(b'stsd', struct.pack('>I', len(entries)) + b''.join(entries))
    # The chain minf > stbl > stsd is the path a reader walks to reach the sample entries.
    minf = box(b'minf', box(b'stbl', stsd))
    # hdlr: version/flags, 4 bytes of pre-defined zeros, then the 4-character handler type (vide or meta), then 12 reserved bytes.
    hdlr = full(b'hdlr', b'\0\0\0\0' + handler + b'\0' * 12)
    # A trak holds tkhd, the optional tref, the media box (mdia) and any extra child boxes, in that order.
    return box(b'trak', tkhd + tref + box(b'mdia', hdlr + minf) + extra)


# A whole small MP4 file: a file type box and a movie box.
def mp4_file(path, *tracks):
    # Write a minimal file: ftyp (brand isom, minor version 0, compatible brand isom) then moov holding every track; no mdat is needed because only the headers are read.
    Path(path).write_bytes(box(b'ftyp', b'isom\0\0\0\0isom') + box(b'moov', b''.join(tracks)))


# Apple's two-eye box: vexu holding must (a list of required boxes) and eyes holding stri.
def vexu(flags):
    # vexu box: must lists the required child (eyes, after 4 bytes of version and flags) and eyes holds a stri (stereo view information) box whose one flag byte says which eyes are present.
    return box(b'vexu', box(b'must', b'\0\0\0\0eyes') + box(b'eyes', full(b'stri', bytes([flags]))))


# The Dolby Vision configuration box dvvC for a profile and level (version 1.0, rpu and base layer present).
def dvvc(profile, level):
    # Bit layout of the dvvC profile/level word: 7 bits profile, 6 bits level, then rpu_present, el_present, bl_present flags; the low 0b101 sets rpu and base layer present, enhancement layer absent.
    word = (profile << 9) | (level << 3) | 0b101
    # dvvC payload: major version 1, minor version 0, the 16-bit word, and 20 reserved bytes, as in the Dolby Vision configuration box.
    return box(b'dvvC', bytes([1, 0]) + struct.pack('>H', word) + b'\0' * 20)


# One tool-made scratch folder for the whole class.
class StereoFacts(unittest.TestCase):
    # Runs once before the tests of this class: creates the shared scratch folder.
    @classmethod
    def setUpClass(cls):
        # TemporaryDirectory deletes itself on cleanup; one folder is shared by every test in the class.
        cls.scratch = tempfile.TemporaryDirectory()
        # Keep the folder as a Path so tests can build file paths with the / operator.
        cls.dir = Path(cls.scratch.name)

    # Runs once after the last test of this class: removes the shared scratch folder.
    @classmethod
    def tearDownClass(cls):
        # cleanup() deletes the folder and everything in it, so no test files are left behind.
        cls.scratch.cleanup()

    # Helper: facts of stream 0 of an MP4 that has one video track (id 1) with these sample entries.
    def mp4_facts(self, *entries, extra_tracks=(), stream=None):
        # The test MP4 is rewritten under the same name each time; each test finishes with it before the next one starts.
        path = self.dir / 'x.mp4'
        # Build the file: one video track with id 1 holding the given sample entries, plus any extra tracks (for example a metadata track).
        mp4_file(path, track(1, b'vide', entries), *extra_tracks)
        # A minimal FFprobe-style movie description: one video stream whose id '0x1' matches track id 1; the stream dictionary can add FFprobe fields such as view_ids_available.
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'id': '0x1', **(stream or {})}]}
        # stereo_facts returns {'streams': {index: facts}}; take stream '0' or an empty dictionary when nothing was found, so a missing row shows up as a failed lookup in the test.
        return ours.stereo_facts(str(path), movie)['streams'].get('0', {})

    # Scenario: Apple-style MV-HEVC as measured on the 3D example (lhvC, vexu with must and eyes, Dolby Vision profile 20 in dvvC, two descriptions). A failure means the owner's real files would show no 3D row or badge.
    def test_mv_hevc_with_dolby_vision_profile_20(self):
        # First sample description: a Dolby Vision (dvh1) HEVC entry with the base layer config hvcC, the second-layer config lhvC (the sign of MV-HEVC), dvvC profile 20 level 8, and a vexu two-eye box with no eye flags.
        first = entry(b'dvh1', box(b'hvcC', b'\1' * 23), box(b'lhvC', b'\1' * 10), dvvc(20, 8), vexu(0))
        # Second description identical to the first, to prove that repeated descriptions do not repeat the profile in the output.
        second = entry(b'dvh1', box(b'hvcC', b'\1' * 23), box(b'lhvC', b'\1' * 10), dvvc(20, 8), vexu(0))
        # Make the file with both descriptions and read back the facts for stream 0.
        facts = self.mp4_facts(first, second)
        # The lhvC box means two views are stored in separate layers, so the file is named as MV-HEVC.
        self.assertEqual(facts['video.spatial'], 'Two views in separate layers (MV-HEVC)')
        # The views line must say there are two views, one for each eye.
        self.assertIn('Two views, one for each eye', facts['video.spatial_views'])
        # With flags 0 the file names no eye, so the text must say it does not say which eye is which.
        self.assertIn('does not say which eye', facts['video.spatial_views'])
        # Profile 20 is Dolby Vision's two-view profile; the profile text must say so and give level 8.
        self.assertEqual(facts['video.dolby_vision_profile'], 'Profile 20 (two views, one for each eye), level 8')
        # The source line must say which box the claim came from: lhvC...
        self.assertIn('lhvC', facts['video.stereo_source'])
        # ...and vexu, so the user can see the evidence.
        self.assertIn('vexu', facts['video.stereo_source'])
        # A two-view file is not a packed (side by side or top and bottom) layout, so no video.stereo row may appear.
        self.assertNotIn('video.stereo', facts)
        # The two descriptions say the same thing, so the profile is listed once.
        # The profile name appears once even though two identical descriptions exist.
        self.assertEqual(facts['video.dolby_vision_profile'].count('Profile'), 1)

    # Scenario: eye flags 3 (both eyes) and 11 (both, swapped), and FFprobe's own view list. A failure means the views line is wrong or the view numbers are dropped.
    def test_eye_flags_and_view_ids(self):
        # vexu flags 3 means the left and right eye bits are both set.
        both = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1'), vexu(3)))
        # Both eyes named: the views line says 'the left and right eye'.
        self.assertIn('the left and right eye', both['video.spatial_views'])
        # Flags 11 are 3 plus the swapped bit.
        swapped = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1'), vexu(11)))
        # The swapped bit must be shown in the views line.
        self.assertIn('swapped', swapped['video.spatial_views'])
        # No vexu box at all, but FFprobe reports view ids 0 and 1 through the stream dictionary.
        ids = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), stream={'view_ids_available': '0,1'})
        # The view numbers are carried through into the text.
        self.assertIn('2 views (view numbers 0, 1)', ids['video.spatial_views'])

    # Scenario: MP4 st3d top-bottom, side-by-side and flat (0). A failure means a packed layout is missed or a flat picture is called 3D.
    def test_st3d_modes(self):
        # st3d (stereoscopic 3D video) mode 1 means top and bottom.
        top = self.mp4_facts(entry(b'avc1', full(b'st3d', b'\1')))
        # Mode 1 reads as top and bottom with the left eye on top.
        self.assertEqual(top['video.stereo'], 'Top and bottom, left eye on top')
        # st3d mode 2 means side by side.
        side = self.mp4_facts(entry(b'avc1', full(b'st3d', b'\2')))
        # Mode 2 reads as side by side with the left eye on the left.
        self.assertEqual(side['video.stereo'], 'Side by side, left eye on the left')
        # A packed layout is not spatial (two-layer) video, so video.spatial must be absent.
        self.assertNotIn('video.spatial', side)
        # st3d mode 0 is monoscopic (flat); it must produce no facts at all.
        self.assertEqual(self.mp4_facts(entry(b'avc1', full(b'st3d', b'\0'))), {})
        # A sample entry with no stereo box also produces no facts.
        self.assertEqual(self.mp4_facts(entry(b'avc1')), {})

    # Scenario: a timed data track holding Apple's parallax-coverage key, linked to the picture by cdsc. A failure means the extra track is not noted, or is attached to a picture it does not describe.
    def test_parallax_coverage_track(self):
        # A second track (id 2) with handler meta whose sample entry is a mebx (timed metadata) box containing Apple's parallax key; tref/cdsc ('content describes') points at track id 1, the picture.
        meta = track(2, b'meta', (box(b'mebx', b'\0' * 8 + ours.PARALLAX_KEY),), tref=box(b'tref', box(b'cdsc', struct.pack('>I', 1))))
        # Build the file with the picture track plus the metadata track and read back the facts.
        facts = self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), extra_tracks=(meta,))
        # The parallax row must mention the parallax-coverage key.
        self.assertIn('parallax-coverage', facts['video.parallax'])
        # A link to some other track id: the picture is not described.
        # The same metadata track, but cdsc points at track id 9, which does not exist.
        other = track(2, b'meta', (box(b'mebx', b'\0' * 8 + ours.PARALLAX_KEY),), tref=box(b'tref', box(b'cdsc', struct.pack('>I', 9))))
        # A link to the wrong track means no parallax row is attached to the picture.
        self.assertNotIn('video.parallax', self.mp4_facts(entry(b'hvc1', box(b'lhvC', b'\1')), extra_tracks=(other,)))

    # Scenario: Dolby Vision profile 8 on an ordinary picture. A failure means profile 8 is called two-view, or an ordinary file gets a 3D badge.
    def test_ordinary_dolby_vision_is_not_stereoscopic(self):
        # Dolby Vision profile 8 (ordinary single-view HDR) in a dvh1 entry with dvvC level 6.
        facts = self.mp4_facts(entry(b'dvh1', dvvc(8, 6)))
        # The only fact is the profile text; no stereo or spatial row may appear.
        # The test's configuration box states compatibility ID 0, so that row appears too (#479 e); nothing stereoscopic does.
        self.assertEqual(set(facts), {'video.dolby_vision_profile', 'video.dolby_vision_compat'})
        # The profile text.
        self.assertEqual(facts['video.dolby_vision_profile'], 'Profile 8, level 6')

    # Scenario: FFprobe's own Stereo 3D side data on a file with no container boxes (for example a transport stream). A failure means those files lose the 3D row.
    def test_ffprobe_side_data_only(self):
        # Stereo 3D side data as FFprobe reports it, with inverted set to 1 (right eye first).
        stream = {'side_data_list': [{'side_data_type': 'Stereo 3D', 'type': 'side by side', 'inverted': 1}]}
        # stereo_describe works from the stream dictionary alone, with no container file.
        facts = ours.stereo_describe(stream)
        # Inverted side by side reads as right eye first.
        self.assertEqual(facts['video.stereo'], 'Side by side, right eye first')
        # The side data type '2D' means not stereoscopic, so nothing is returned.
        self.assertEqual(ours.stereo_describe({'side_data_list': [{'side_data_type': 'Stereo 3D', 'type': '2D'}]}), {})

    # Scenario: a damaged MP4. A failure means one bad file stops the whole Properties tab instead of giving no stereoscopic rows.
    def test_damaged_file_gives_nothing(self):
        # A file name for a deliberately damaged file.
        path = self.dir / 'bad.mp4'
        # A moov box that claims 32 bytes but has only 4 bytes of junk after the header, so the reader runs out of data.
        path.write_bytes(b'\0\0\0\x20moov' + b'junk')
        # A movie description with one video stream, as FFprobe would give.
        movie = {'streams': [{'index': 0, 'codec_type': 'video'}]}
        # The damaged file must give an empty result instead of raising, so one bad file cannot stop the Properties tab.
        self.assertEqual(ours.stereo_facts(str(path), movie), {'streams': {}})

    # Scenario: every Matroska StereoMode number from 1 to 14 has a name. A failure means a layout shows as nothing.
    def test_every_matroska_mode_is_named(self):
        # Matroska StereoMode values 1 to 14 must all have a name.
        self.assertEqual(sorted(ours.MKV_STEREO_MODES), list(range(1, 15)))
        # Mode 11 is side by side with the right eye first.
        self.assertEqual(ours.stereo_describe({}, None, 11)['video.stereo'], 'Side by side, right eye first')
        # Mode 0 means mono, so there is nothing to describe.
        self.assertEqual(ours.stereo_describe({}, None, 0), {})

    # Scenario: real Matroska files made with FFmpeg and mkvmerge (skipped when they are not installed). A failure means the Matroska reader and the mode names have drifted apart.
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('mkvmerge') and shutil.which('ffprobe'), 'needs ffmpeg, ffprobe and mkvmerge')
    def test_real_matroska_files(self):
        # A one-second test picture file; mkvmerge turns it into Matroska files with different stereo modes.
        plain = self.dir / 'plain.mp4'
        # FFmpeg makes a 128x64 10 fps H.264 test pattern one second long (small and quick); -v error keeps the output quiet and -y overwrites a previous file.
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=size=128x64:rate=10:duration=1', '-c:v', 'libx264',
                        str(plain)], check=True)
        # Two cases: StereoMode 1 (side by side, left first) and 3 (top and bottom, left first).
        for number, name in ((1, 'Side by side, left eye first'), (3, 'Top and bottom, left eye first')):
            # Name the Matroska file after the mode so the cases do not overwrite each other.
            out = self.dir / f'm{number}.mkv'
            # mkvmerge --stereo-mode 0:N sets the stereo mode of track 0; check=True raises if mkvmerge fails.
            subprocess.run(['mkvmerge', '-o', str(out), '--stereo-mode', f'0:{number}', str(plain)], check=True, capture_output=True)
            # ffprobe reads the stream description of the new file as JSON, the same input the real Properties code receives.
            probe = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(out)], check=True, capture_output=True)
            # Parse FFprobe's JSON text into a dictionary.
            movie = json.loads(probe.stdout)
            # Ask our check for the facts and take stream 0.
            facts = ours.stereo_facts(str(out), movie)['streams']['0']
            # The facts must carry the expected layout name.
            self.assertEqual(facts['video.stereo'], name)
        # A flat file gives nothing.
        flat = self.dir / 'flat.mkv'
        # Remux the plain file with no stereo mode set.
        subprocess.run(['mkvmerge', '-o', str(flat), str(plain)], check=True, capture_output=True)
        # Probe the flat Matroska file and parse the JSON in one step.
        movie = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(flat)], check=True, capture_output=True).stdout)
        # A flat file must give no streams entries, so no 3D row is invented.
        self.assertEqual(ours.stereo_facts(str(flat), movie), {'streams': {}})


# The merged model: rows and badges.
class StereoModel(unittest.TestCase):
    # Helper: a model for a one-video-stream file where our check supplied these facts.
    def built(self, facts):
        # A minimal FFprobe result for an MP4 containing one 3840x2160 HEVC video stream.
        ffprobe = {'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2', 'filename': '/x/a.mp4'},
                   'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'width': 3840, 'height': 2160}]}
        # Build the merged model, passing our facts for stream 0 in the ours section.
        return model.build_model(file={'path': '/x/a.mp4', 'name': 'a.mp4'}, ffprobe=ffprobe, ours={'streams': {'0': facts}})

    # Scenario: two-view facts reach a Stereoscopic group and a Spatial video badge. A failure means the Properties view still hides spatial video.
    def test_spatial_rows_and_badge(self):
        # Facts that our check would give for a two-view Dolby Vision file.
        built = self.built({'video.spatial': 'Two views, one for each eye', 'video.spatial_views': 'Two views, one for each eye',
                            'video.dolby_vision_profile': 'Profile 20 (two views, one for each eye), level 8'})
        # Find the section for stream 0 among the model's sections.
        section = next(s for s in built['sections'] if s['id'] == 'stream:0')
        # The section must carry a Spatial video badge.
        self.assertIn('Spatial video', [b['text'] for b in section['badges']])
        # Collect the ids of every fact in every group of the section.
        ids = {f['id'] for g in section['groups'] for f in g['facts']}
        # All three spatial facts must be present as rows (<= is the subset test for sets).
        self.assertTrue({'video.spatial', 'video.spatial_views', 'video.dolby_vision_profile'} <= ids)
        # The rows must sit in a group titled Stereoscopic.
        self.assertIn('Stereoscopic', [g['title'] for g in section['groups']])

    # Scenario: a packed layout gets the 3D badge, not the Spatial video one; a flat file gets neither. A failure means the badge names the wrong kind of 3D.
    def test_packed_layout_gets_the_3d_badge(self):
        # Only a packed-layout fact, no two-view facts.
        built = self.built({'video.stereo': 'Side by side, left eye first'})
        # Collect the badge texts of the stream 0 section.
        texts = [b['text'] for b in next(s for s in built['sections'] if s['id'] == 'stream:0')['badges']]
        # A packed layout gets the 3D badge...
        self.assertIn('3D', texts)
        # ...and not the Spatial video badge.
        self.assertNotIn('Spatial video', texts)
        # A model with no facts at all gives the badge texts of a flat file.
        flat = [b['text'] for b in next(s for s in self.built({})['sections'] if s['id'] == 'stream:0')['badges']]
        # No 3D badge of either kind may appear on a flat file (& is the set intersection, which must be empty).
        self.assertFalse({'3D', 'Spatial video'} & set(flat))


# Allow running this file directly as well as through unittest discovery.
if __name__ == '__main__':
    # Run every test in this file.
    unittest.main()
