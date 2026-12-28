# Chapter pictures through remuxes, the formats that cannot hold them, and the automatic first-frame setting (CP4, D-125, D-126).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips and pictures only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists."""
# hashlib.sha256 fingerprints picture bytes so pictures can be compared; json decodes FFprobe output; subprocess runs
# FFmpeg; tempfile makes scratch folders.
import hashlib  # fingerprints picture bytes
# json: decodes FFprobe's JSON output.
import json
# Path: builds file paths for the scratch folders and the src/ lookup.
from pathlib import Path
# shutil: finds the ffprobe program for the sound-only check.
import shutil
# subprocess: runs FFmpeg and FFprobe.
import subprocess
# sys: used to extend the import path.
import sys
# tempfile: scratch folders that are removed afterwards.
import tempfile
# unittest: the test framework.
import unittest

# src/ holds the product modules under test; tests/ holds the shared fixture helpers.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Also put tests/ on the path for the shared fixture modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Product modules: Apple's chapter reader (read only), file jobs, picture store, saver, library index reader and the remux worker. fx and media are the clip builders.
import chapter_apple
# chapter_files: the file jobs (check, save) and the picture-track reader used by the tests.
import chapter_files
# chapter_fixtures: builds chaptered clips and gives the tool paths.
import chapter_fixtures as fx
# chapter_pictures: stores chapter pictures and says whether HDR tone mapping is available.
import chapter_pictures as pictures
# chapter_saving: the Saver that writes a changed file through the app's save path.
import chapter_saving as saving
# library_metadata: reads the MP4 movie box index.
import library_metadata as library
# media_fixtures: finds FFmpeg and runs it.
import media_fixtures as media
# remux_helper: the worker whose remux and check functions are tested.
import remux_helper as worker

# Three chapters as (start ms, end ms, title) rows for the flat MP4 builder: Intro, Main and End.
THREE = [(0, 1000, 'Intro'), (1000, 2000, 'Main'), (2000, 4000, 'End')]


# Helper: make a one-frame 320x180 JPEG of a solid colour with FFmpeg's lavfi (generated input) and return its bytes.
# FFmpeg errors raise (check=True).
def make_jpeg(folder, filename, colour):
    # Where FFmpeg writes the picture.
    path = Path(folder) / filename
    # -frames:v 1 writes one frame; -q:v 3 sets good JPEG quality; -nostdin stops FFmpeg waiting on input.
    subprocess.run([media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x180',
                    '-frames:v', '1', '-q:v', '3', str(path)], check=True)
    # The raw JPEG bytes, which tests compare with what is read back from files.
    return path.read_bytes()


# ThroughRemuxes protects chapter pictures (a small picture per chapter, kept in a picture track in MP4 and MOV) when a
# file is remuxed: they must be carried to MP4 and MOV, left out of MKV with each loss listed, never mistaken for cover
# art (D-125), and edited chapters must reach the output. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class ThroughRemuxes(unittest.TestCase):
    @classmethod
    # Once per class: scratch folder removed at the end, a per-test counter, one 6-second base clip, and three solid-colour
    # JPEGs (red, green, blue) used as the chapter pictures.
    def setUpClass(cls):
        # Scratch folder object; cleanup is registered on the next line.
        folder = tempfile.TemporaryDirectory()
        # Remove the folder after the last test of the class, even if a test fails.
        cls.addClassCleanup(folder.cleanup)
        # Class attribute: the folder that holds every test's sub-folder.
        cls.root = Path(folder.name)
        # Counter that gives each test its own numbered sub-folder.
        cls.number = 0
        # One 6-second generated clip, shared by all tests as the picture and sound source.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        # Three solid-colour JPEGs in a fixed order, so chapter 1 is red, 2 green, 3 blue.
        cls.jpegs = [make_jpeg(cls.root, f'p{i}.jpg', colour) for i, colour in enumerate(('red', 'green', 'blue'))]

    # setUp runs before each test method and gives it a clean folder and Saver.
    def setUp(self):
        # Per test: a fresh numbered sub-folder and a Saver (the app's save path) working in it.
        ThroughRemuxes.number += 1
        # A new folder per test (case1, case2 ...) so tests cannot see each other's files.
        self.folder = self.root / f'case{self.number}'
        # mkdir raises if the folder already exists, which would reveal a counter mistake.
        self.folder.mkdir()
        # The Saver writes changed files here, and keeps its picture folder inside this folder.
        self.saver = saving.Saver(self.folder)

    # Helper: build a flat MP4 with the three chapters and, when give is true, attach one JPEG per chapter by saving through
    # the Saver. Returns the path.
    def source(self, filename='src.mp4', give=True):
        # The chapter file before pictures are added.
        path = fx.flat_mp4(self.folder, filename, THREE, source=self.base)
        # Only attach pictures when the caller asked for them.
        if give:
            # Change function for the saver: store each chapter's picture in the picture folder and point the chapter at it.
            def change(document):
                # Walk the chapters in order, numbering them from 0 to index the three JPEGs.
                for position, chapter in enumerate(document['editions'][0]['chapters']):
                    # Store the JPEG in the picture folder and record the stored picture on the chapter.
                    chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
            # Save through the Saver, which rewrites the MP4 with a picture track.
            self.saver.save(path, change)
        # The path of the finished source file.
        return path

    # Helper: the list of picture bytes stored in the file's chapter picture track, in chapter order ([] if none).
    def held(self, path):
        # Open the MP4 for binary reading; the with-statement closes it afterwards.
        with open(path, 'rb') as file:
            # Locate the movie box in the MP4 so the picture reader knows where to look.
            _, _, movie = library.mp4_movie_index(file)
            # Read the chapter picture track and return the JPEG bytes in chapter order.
            return chapter_files.mp4_chapter_pictures(file, movie)

    # Scenario: remux a file whose chapters have pictures to MP4 and MOV. The pictures and titles must survive, and where
    # Apple's reader exists the pictures must match by SHA-256. Failure means chapter pictures are lost or the remux is refused.
    def test_a_remux_of_a_file_with_chapter_pictures_works_and_carries_them_to_mp4_and_mov(self):
        # Before D-125 this stopped with "Track 3 changed its disposition" (issue 6: the picture track was taken for a
        # cover picture); the pictures were never lost silently.
        source = self.source()
        # The source really holds the three pictures before the remux.
        self.assertEqual(self.held(source), self.jpegs)
        # Check both containers that can hold chapter pictures.
        for extension in ('.mp4', '.mov'):
            # subTest names the failing container and lets the other run.
            with self.subTest(extension=extension):
                # Output path for this container.
                out = self.folder / f'carried{extension}'
                # Remux with progress messages ignored.
                worker.remux(source, out, lambda *a, **k: None)
                # The three pictures must be byte for byte the ones put in.
                self.assertEqual(self.held(out), self.jpegs)
                # Titles read back through the app's reader must be unchanged.
                titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
                # The chapter titles must be unchanged.
                self.assertEqual(titles, ['Intro', 'Main', 'End'])
                # Apple's reader needs swiftc and macOS; skip that extra check where it is missing.
                if chapter_apple.available():
                    # Ask Apple's reader for the pictures' hashes (read only).
                    art = chapter_apple.artwork(out)
                    # Compare each hash with the SHA-256 of the original JPEG, in order.
                    self.assertEqual([digest for _, (digest, _) in art[next(iter(art))]],
                                     [hashlib.sha256(j).hexdigest() for j in self.jpegs])

    # Scenario: remux to MKV. MKV cannot hold chapter pictures, so the output must have only video and sound streams (no
    # picture track turned into cover art), and the loss prediction must list one phrase per picture, none for MP4. Failure
    # means pictures are dropped silently, turned into cover art, or the user is not warned.
    def test_a_remux_to_mkv_leaves_the_pictures_out_and_the_prediction_lists_each_one(self):
        # A source with three chapter pictures.
        source = self.source()
        # Remux to Matroska.
        out = self.folder / 'out.mkv'
        # Remux to MKV, which cannot hold chapter pictures.
        worker.remux(source, out, lambda *a, **k: None)
        # Ask FFprobe for the output's streams as JSON.
        probe = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(out)],
                                          capture_output=True, text=True).stdout)
        self.assertEqual([s['codec_type'] for s in probe['streams']], ['video', 'audio'])   # no cover art made of them
        # The loss phrases the user would be shown, one per picture.
        phrases = worker.chapter_picture_losses(source)
        # One loss phrase per picture.
        self.assertEqual(len(phrases), 3)
        # Each phrase names the chapter the picture belongs to.
        self.assertTrue(all(p.startswith('chapter picture: the picture of chapter') for p in phrases))
        # The prediction used before the remux: its picture lines must equal those phrases.
        predicted = worker.predicted_inventory_loss(source, {'MKV': []})
        # The prediction's picture lines must equal the phrases above.
        self.assertEqual([p for p in predicted.get('MKV', []) if p.startswith('chapter picture:')], phrases)
        # MP4 holds the pictures, so nothing is predicted lost.
        self.assertEqual(worker.predicted_inventory_loss(source, {'MP4': []}).get('MP4', []), [])

    # Scenario: a file with chapter pictures before a real cover picture (attached_pic). The picture track must be found by
    # its chapter reference (not by being last), cover art must survive in MP4, MOV and MKV, and chapter pictures must stay in
    # MP4 and MOV. Failure means cover art and chapter pictures are confused (review problem 5).
    def test_a_file_with_chapter_pictures_and_cover_art_remuxes_to_mp4_mov_and_mkv(self):
        """The picture track is found by its chapter reference, not by being the last stream (review problem 5)."""
        # A yellow 300x300 image to serve as cover art.
        art = self.folder / 'cover.jpg'
        # FFmpeg writes a one-frame yellow image with the lavfi colour source.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=yellow:s=300x300',
                  '-frames:v', '1', art)
        # A chaptered file without pictures.
        plain = self.source('plain.mp4', give=False)
        # Combined file: video, sound, the cover art as an attached picture, and the chapters copied from the plain file.
        source = self.folder / 'covered.mp4'
        # Copy video and sound from the plain file, add the image as a second video stream marked attached_pic (cover art), and copy the chapters.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', plain, '-i', art, '-map', '0:v', '-map', '0:a',
                  '-map', '1', '-c', 'copy', '-disposition:v:1', 'attached_pic', '-map_chapters', '0', source)

        # Change function for the saver; it attaches a stored picture to each chapter.
        def change(document):
            # Walk the chapters, numbering them from 0.
            for position, chapter in enumerate(document['editions'][0]['chapters']):
                # Store the JPEG and point the chapter at it.
                chapter['picture'] = pictures.store(self.saver.pictures, self.jpegs[position], 'file')
        # Give the chapters their pictures (the picture track is added after the cover art).
        self.saver.save(source, change)
        # Stream list straight from FFprobe, including the picture track.
        raw = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(source)],
                                        capture_output=True, text=True).stdout)['streams']
        # Indexes of streams flagged as chapter picture tracks (timed_thumbnails).
        marked = [s['index'] for s in raw if s['disposition'].get('timed_thumbnails')]
        # The fixture only proves anything if the picture track is not already the last stream.
        self.assertTrue(marked and marked[0] != len(raw) - 1, 'the fixture must hold the picture track before the cover')
        # The worker's own stream list, which must hide the picture track.
        listed = worker.probe(source)['streams']
        # Video, sound, the data stream and the cover art as a second video stream.
        self.assertEqual([s['codec_type'] for s in listed], ['video', 'audio', 'data', 'video'])
        # The last stream is the cover art, not a chapter picture track.
        self.assertTrue(listed[-1]['disposition'].get('attached_pic') and not listed[-1]['disposition'].get('timed_thumbnails'))
        # Cover art and chapter pictures must be handled right in all three containers.
        for extension in ('.mp4', '.mov', '.mkv'):
            # subTest names the failing container.
            with self.subTest(extension=extension):
                # Output path for this container.
                out = self.folder / f'covered-out{extension}'
                # Remux the file with the cover art and the chapter pictures.
                worker.remux(source, out, lambda *a, **k: None)
                # (type, is cover art) of each output stream that is not a chapter picture track.
                kinds = [(s['codec_type'], bool(s['disposition'].get('attached_pic'))) for s in json.loads(subprocess.run(
                    [fx.TOOLS['ffprobe'], '-v', 'error', '-show_streams', '-of', 'json', str(out)],
                    capture_output=True, text=True).stdout)['streams']
                    if not s['disposition'].get('timed_thumbnails')]
                self.assertIn(('video', True), kinds)   # the cover art is still there
                # Only MP4 and MOV can hold chapter pictures, so MKV is not checked for them.
                if extension != '.mkv':
                    # MP4 and MOV keep the chapter pictures byte for byte.
                    self.assertEqual(self.held(out), self.jpegs)
        self.assertEqual(len(worker.chapter_picture_losses(source)), 3)   # MKV: each picture is listed as a loss

    # Scenario: probe a file with chapter pictures and one without. Both must list video, sound and data only, so a picture
    # track never appears as a stream the user must choose. Failure means the picture track shows up as an extra stream.
    def test_the_probe_no_longer_lists_the_picture_track_as_a_stream(self):
        # A file that has chapter pictures.
        source = self.source()
        # Streams of the file that has chapter pictures.
        streams = worker.probe(source)['streams']
        # The picture track is hidden: only video, sound and data are listed.
        self.assertEqual([s['codec_type'] for s in streams], ['video', 'audio', 'data'])
        # A chaptered file without pictures, for comparison.
        plain = self.source('plain.mp4', give=False)
        # The same three streams for the file without pictures.
        self.assertEqual([s['codec_type'] for s in worker.probe(plain)['streams']], ['video', 'audio', 'data'])

    # Scenario: read the chapters of a pictured file, rename one, and remux to MP4 with edited_chapters. Pictures and the new
    # title must be in the output; a check for MKV must list one loss per picture. Failure means edits or pictures are lost
    # between the editor and the remux.
    def test_edited_chapters_with_pictures_reach_the_remux_output(self):
        # A file whose chapters have pictures.
        source = self.source()
        # Read the chapters as the editor would.
        document, _ = self.saver.read(source)
        # Tell the remux where the picture files live.
        # Tell the remux where the stored pictures are.
        document['pictureFolder'] = str(self.saver.pictures)
        # Rename the middle chapter.
        document['editions'][0]['chapters'][1]['names'][0]['name'] = 'Edited'
        # Where the remuxed MP4 with the edited chapters will be written.
        out = self.folder / 'edited.mp4'
        # Remux, handing over the edited chapters.
        worker.remux(source, out, lambda *a, **k: None, edited_chapters=document)
        # The output holds the same three pictures.
        self.assertEqual(self.held(out), self.jpegs)
        # Titles as read back from the output.
        titles = [c['names'][0]['name'] for c in self.saver.read(out)[0]['editions'][0]['chapters']]
        # Only the middle title changed.
        self.assertEqual(titles, ['Intro', 'Edited', 'End'])
        # to MKV the check lists one item for each picture (the editor shows them before the save)
        document, _ = self.saver.read(source)
        # Check a save to MKV, which cannot hold pictures.
        result = chapter_files.check_job({'source': str(source), 'document': document, 'output': 'mkv',
                                          'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        # One loss item per picture.
        self.assertEqual(len([i for i in result['losses'] if i['kind'] == 'chapter-pictures']), 3)


    # Scenario: the app's "Use These Chapters" path (build 84, #548). The editor's own picture folder is deleted when it closes, so the app
    # copies the pictures into a folder of their own and names it in the list ("pictureFolder"). The list then travels as JSON, the editor
    # folder is gone, and the remux must still carry the pictures. Without the named folder the remux has nothing to read: the old bug.
    # A failure means pictures are lost or the job stops with "no picture folder".
    def test_chosen_chapters_keep_their_pictures_after_the_editor_folder_is_gone(self):
        # A file whose chapters have pictures, read as the editor would.
        source = self.source()
        document, _ = self.saver.read(source)
        # The app's durable copy: only the picture files the list uses, in a folder of their own.
        durable = self.folder / 'remux-durable'
        durable.mkdir()
        for chapter in document['editions'][0]['chapters']:
            # Each picture is stored as <sha256>.jpg.
            (durable / (chapter['picture']['sha256'] + '.jpg')).write_bytes(pictures.load(self.saver.pictures, chapter['picture']))
        # The editor's folder goes away when its window closes.
        import shutil
        shutil.rmtree(self.saver.pictures)
        # Without the folder named, the job fails with the old message.
        import json
        bare = json.loads(json.dumps(document))
        bare.pop('pictureFolder', None)
        with self.assertRaisesRegex(ValueError, 'picture folder'):
            worker.remux(source, self.folder / 'bare.mp4', lambda *a, **k: None, edited_chapters=bare)
        # With the durable folder named (as the list reaches the worker, after a JSON trip) the pictures arrive.
        named = json.loads(json.dumps(document))
        named['pictureFolder'] = str(durable)
        worker.remux(source, self.folder / 'named.mp4', lambda *a, **k: None, edited_chapters=named)
        self.assertEqual(self.held(self.folder / 'named.mp4'), self.jpegs)

    # Scenario: the Swift side of the same fix, as source text (the window cannot be clicked here).
    # A failure means "Use These Chapters" no longer keeps the pictures in a folder of its own, or the sweep could delete a queued job's folder.
    def test_the_app_keeps_a_picture_folder_for_chosen_chapters(self):
        # The three app files that carry the fix.
        src = Path(__file__).resolve().parents[1] / 'src'
        editor = (src / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        folders = (src / 'apple' / 'ChapterPictures.swift').read_text(encoding='utf-8')
        app = (src / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The editor copies the pictures before it finishes with the list.
        self.assertIn('ChapterPictureFolder.preserve(reply.document, from: session.pictureFolder)', editor)
        # The folder is named in the list for the worker, marked in use, and only its own kind of folder is ever removed.
        self.assertIn('result.rest["pictureFolder"] = .string(target.path)', folders)
        self.assertIn('markOpen(named: name)', folders)
        self.assertIn('hasPrefix(remuxPrefix)', folders)
        # Releasing a folder first asks whether an edit or a queued or running job still uses it.
        self.assertIn('chapterFolderInUse(folder)', app)
        self.assertIn('pendingJobs.contains { usesJob($0) } || aloneNext.contains { usesJob($0) } || usesJob(activeJob)', app)
        # A restored job marks its folder in use.
        self.assertIn('ChapterPictureFolder.markOpen(named: folder.lastPathComponent)', app)
        # A job read back from the saved queue keeps its folder, marks it in use, and counts as using it (the folder is not in its chapters).
        self.assertIn('ChapterPictureFolder.markOpen(named: restoredPictureFolder!.lastPathComponent)', app)
        self.assertIn('func usesJob(_ job: QueuedRemux?) -> Bool { job?.pictureFolder?.path == folder.path }', app)


# AutomaticPictures protects the automatic first-frame setting (D-126): with it off nothing is added, with it on every
# chapter without a picture gets the video frame at its start, a mixed list is allowed and explained, and HDR video or
# sound-only files get none. Skipped without FFmpeg and MKVToolNix.
@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class AutomaticPictures(unittest.TestCase):
    @classmethod
    # Once per class: scratch folder removed at the end, a per-test counter, and one 6-second base clip.
    def setUpClass(cls):
        # Scratch folder object; its cleanup is registered next.
        folder = tempfile.TemporaryDirectory()
        # Remove the folder after the last test of the class.
        cls.addClassCleanup(folder.cleanup)
        # Class attribute: the folder that holds every test's sub-folder.
        cls.root = Path(folder.name)
        # Counter that gives each test its own numbered sub-folder.
        cls.number = 0
        # One 6-second generated clip used as the source.
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)

    # setUp runs before each test method and gives it a clean folder and Saver.
    def setUp(self):
        # Per test: a fresh numbered sub-folder and a Saver working in it.
        AutomaticPictures.number += 1
        # A new numbered folder for each test.
        self.folder = self.root / f'case{self.number}'
        # mkdir raises if the folder exists, revealing a counter mistake.
        self.folder.mkdir()
        # The Saver writes into this folder.
        self.saver = saving.Saver(self.folder)

    # Helper: picture bytes held in the file's chapter picture track ([] if none), as in the class above.
    def held(self, path):
        # Open the MP4 in binary mode; the with-statement closes it afterwards.
        with open(path, 'rb') as file:
            # library_movie is defined at the end of this file and just calls the library index reader.
            _, _, movie = library_movie(file)
            # Read the chapter picture track from the movie box and return the JPEG bytes.
            return chapter_files.mp4_chapter_pictures(file, movie)

    # Scenario: save an MP4 with the setting off (no pictures expected), then another with it on. Every chapter must get a
    # JPEG (bytes start with FF D8 FF) and record origin 'kept'. Failure means the setting is ignored or pictures are not made.
    def test_the_setting_off_adds_nothing_and_on_gives_every_chapter_the_frame_at_its_start(self):
        # Setting off: rename one chapter to force a real save, and check no pictures appear.
        off = fx.flat_mp4(self.folder, 'off.mp4', THREE, source=self.base)
        # A real save is forced by renaming a chapter (the lambda calls __setitem__ because a lambda cannot assign).
        self.saver.save(off, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, {'name': 'A', 'language': 'en'}))
        # Setting off: no pictures were made.
        self.assertEqual(self.held(off), [])
        # Setting on: save with no edits and automaticPictures=True.
        on = fx.flat_mp4(self.folder, 'on.mp4', THREE, source=self.base)
        # A save with no edits and the automatic setting on must still add pictures.
        self.saver.save(on, lambda d: None, automaticPictures=True)
        # The pictures the save made.
        pictured = self.held(on)
        # One picture per chapter.
        self.assertEqual(len(pictured), 3)
        # Every picture is a real JPEG (starts with the JPEG marker bytes FF D8 FF).
        self.assertTrue(all(data[:3] == b'\xff\xd8\xff' for data in pictured))
        # The three chapters start at different moments, so the three frames must differ (a copy of one frame for every chapter fails).
        self.assertEqual(len({hashlib.sha256(data).hexdigest() for data in pictured}), 3)
        # Read the chapters of the saved file.
        document = self.saver.read(on)[0]
        # Each stored picture is marked as kept, i.e. now part of the file.
        self.assertEqual([c['picture']['origin'] for c in document['editions'][0]['chapters']], ['kept'] * 3)

    # Scenario: only one of three chapters has a picture. With the setting off the check reports 'mixed-pictures'; with it on
    # that problem goes away and a note says 2 pictures will be added; saving then gives all three chapters a picture. Failure
    # means users are blocked or misinformed about a mixed list.
    def test_with_the_setting_on_a_mixed_list_is_not_an_error_and_the_check_says_what_is_added(self):
        # A three-chapter MP4 with no pictures.
        path = fx.flat_mp4(self.folder, 'mixed.mp4', THREE, source=self.base)
        # The chapters as the editor would load them (info is not used).
        document, info = self.saver.read(path)
        # Give only the first chapter a picture.
        document['editions'][0]['chapters'][0]['picture'] = pictures.store(
            self.saver.pictures, make_jpeg(self.folder, 'one.jpg', 'red'), 'file')
        # Check with automatic pictures off; json.loads(json.dumps(...)) makes an independent deep copy of the document.
        plain = chapter_files.check_job({'source': str(path), 'document': json.loads(json.dumps(document)), 'output': 'mp4',
                                         'pictureFolder': str(self.saver.pictures)}, fx.TOOLS)
        # The mixed list is reported.
        self.assertIn('mixed-pictures', [p['code'] for p in plain['problems']])
        # The same check with automatic pictures on.
        automatic = chapter_files.check_job({'source': str(path), 'document': json.loads(json.dumps(document)),
                                             'output': 'mp4', 'pictureFolder': str(self.saver.pictures),
                                             'automaticPictures': True}, fx.TOOLS)
        # No longer a problem.
        self.assertNotIn('mixed-pictures', [p['code'] for p in automatic['problems']])
        # The check says what will be added: the two chapters without a picture.
        self.assertTrue(any('2 chapter picture(s) will be made' in note for note in automatic['notes']))
        # Save with the setting on, re-attaching the first chapter's picture, so the other two are filled in.
        self.saver.save(path, lambda d: d['editions'][0]['chapters'][0].__setitem__(
            'picture', document['editions'][0]['chapters'][0]['picture']), automaticPictures=True)
        # All three chapters now have pictures.
        self.assertEqual(len(self.held(path)), 3)

    # Scenario: HDR video (BT.2020 / PQ colour tags) with the setting on. Without the zscale filter the app's own chain makes
    # approximate pictures (D-368): the check promises them and says the colours are approximate (a warning, not an error), and
    # the save adds them. Skipped where zscale exists. Failure means the check and the save disagree, or HDR is refused again.
    def test_hdr_video_with_the_automatic_setting_on_gets_approximate_pictures_and_the_mp4_save_works(self):
        """The check says approximate; the save adds the pictures (D-368)."""
        # Make a grey 6-second H.264 clip and rewrite its colour tags (primaries 9 = BT.2020, transfer 16 = PQ, matrix 9) so it
        # looks like HDR without needing a real HDR encode.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'color=c=gray:s=320x180:r=25:d=6',
                  '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-bsf:v',
                  'h264_metadata=colour_primaries=9:transfer_characteristics=16:matrix_coefficients=9', self.folder / 'h.mp4')
        # Three-chapter MP4 built from that clip.
        path = fx.flat_mp4(self.folder, 'hdr-flat.mp4', THREE, source=self.folder / 'h.mp4')
        # Starting point: no pictures yet.
        pictured = self.held(path)
        # No pictures yet.
        self.assertEqual(pictured, [])
        # The chapters as the editor would load them.
        document, info = self.saver.read(path)
        # The check job the editor would send, with the setting on.
        job = {'source': str(path), 'document': json.loads(json.dumps(document)), 'output': 'mp4',
               'pictureFolder': str(self.saver.pictures), 'automaticPictures': True}
        # This test only means something when zscale (HDR tone mapping) is missing; otherwise skip.
        if pictures.tonemapping_available(fx.TOOLS):
            # Skipped, not failed, when this FFmpeg could make HDR pictures.
            self.skipTest('this FFmpeg has zscale, so HDR pictures can be made (not tested here)')
        # Run the check.
        result = chapter_files.check_job(job, fx.TOOLS)
        # The pictures are promised, and the note says their colours are approximate.
        self.assertTrue(any('will be made' in note for note in result['notes']))
        self.assertIn(pictures.APPROXIMATE_NOTE, result['notes'])
        # A warning, not an error, so saving is still allowed.
        self.assertIn('pictures-approximate', [p['code'] for p in result['problems']])
        self.assertFalse(result['hasErrors'])
        # A change function that renames chapter 2, forcing a real save.
        renamed = lambda d: d['editions'][0]['chapters'][1]['names'].__setitem__(0, {'name': 'Renamed', 'language': 'en'})
        # Save with the setting on; it must succeed and add nothing.
        self.saver.save(path, renamed, automaticPictures=True)   # saves, adding the approximate pictures
        # One picture for each of the three chapters.
        self.assertEqual(len(self.held(path)), 3)
        # The rename was saved.
        titles = [c['names'][0]['name'] for c in self.saver.read(path)[0]['editions'][0]['chapters']]
        # The rename was kept.
        self.assertEqual(titles, ['Intro', 'Renamed', 'End'])

    # Scenario: save with the setting on to a file named sound.m4a and expect no pictures, because there is no video frame to
    # take. The .m4a name makes the fixture builder drop the video, and the test checks that before saving.
    def test_a_sound_only_file_gets_no_automatic_pictures(self):
        # Three-chapter file named sound.m4a.
        path = fx.flat_mp4(self.folder, 'sound.m4a', THREE, source=self.base)
        # The fixture must really be sound only, or the test would prove nothing: FFprobe lists no video stream in it.
        kinds = subprocess.run([shutil.which('ffprobe'), '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', str(path)],
                               capture_output=True, text=True, check=True).stdout.split()
        # Sound is there and video is not (the chapter text track shows up as data, which is fine).
        self.assertIn('audio', kinds)
        self.assertNotIn('video', kinds)
        # Save with no edits and the setting on.
        self.saver.save(path, lambda d: None, automaticPictures=True)
        # No pictures were added.
        self.assertEqual(self.held(path), [])


# Helper used by AutomaticPictures.held: finds the movie box of an open MP4 (same as library.mp4_movie_index).
def library_movie(file):
    # Delegate to the library function, which locates the movie box.
    return library.mp4_movie_index(file)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run this file's tests through unittest when started directly.
    unittest.main()
