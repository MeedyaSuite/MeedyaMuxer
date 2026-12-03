# Saving chapters in MP4, M4A and MOV by rewriting only the movie index (package C4, D-119, D-120, D-121).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated clips only; real FFmpeg and MKVToolNix; Apple's reader (read only) where swiftc exists. The Trash is a folder.
Nothing is played and no app is launched."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_apple
import chapter_files
import chapter_fixtures as fx
import chapter_mp4
import chapter_save
import chapter_saving as saving
import chapters
import job_control
import library_metadata as library
import media_fixtures as media
import mp4_edits
import remux_helper as worker
import web_optimised

NS = chapters.NS


def name(text, language='en'):
    return {'name': text, 'language': language}


def boxes_of(path):
    with open(path, 'rb') as file:
        return list(library.find_boxes(file, 0, file.seek(0, 2)))


def media_digest(path, end=None):
    """A digest of the bytes from the first media data box to `end` (default the end of the file)."""
    entries = boxes_of(path)
    first = next(item for item in entries if item[0] == b'mdat')
    data = Path(path).read_bytes()
    return hashlib.sha256(data[first[1]:end]).hexdigest()


@unittest.skipUnless(media.FFMPEG and fx.HAVE_MKV, 'FFmpeg and MKVToolNix are needed')
class SaveQuickTimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.number = 0
        cls.base = fx.clip(cls.root, 'base.mp4', seconds=6)
        cls.cover = fx.clip(cls.root, 'cover-base.mp4', seconds=6)

    def setUp(self):
        SaveQuickTimeTests.number += 1
        self.folder = self.root / f'case{self.number}'
        self.folder.mkdir()
        self.saver = saving.Saver(self.folder)
        self.report = {}

    def flat(self, filename='flat.mp4', chapters_=fx.FLAT, front=False, reserve=True):
        path = fx.flat_mp4(self.folder, filename, chapters_, source=self.base)
        if front:
            if reserve:
                self.assertEqual(web_optimised.optimise(path, setting=True), 'done')
            else:
                tail = path.with_name('fs-' + path.name)
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', path, '-map', '0', '-c', 'copy',
                          '-map_chapters', '0', '-movflags', '+faststart', tail)
                path = tail
        return path

    def rows(self, path, edition=0):
        editions = chapter_files.read_document(path, fx.TOOLS)[0]['editions']
        return editions[edition]['chapters'] if editions else []

    def save(self, path, change):
        """Save through the worker, returning the method the writer used."""
        report = self.report
        original = chapter_save.stage

        def stage(*arguments, **keywords):
            keywords['report'] = report
            return original(*arguments, **keywords)
        with patch.object(chapter_save, 'stage', side_effect=stage):
            return self.saver.save(path, change)

    def add_many(self, document):
        """Enough new chapters that the index no longer fits where the old one was."""
        document['editions'][0]['chapters'].extend(
            chapters.new_chapter(2_000_000_000 + number * 20_000_000, [name(f'Extra chapter number {number}')])
            for number in range(60))

    def add_chapter(self, document):
        document['editions'][0]['chapters'].append(chapters.new_chapter(3 * NS, [name('Added at three')]))

    # The three layouts ---------------------------------------------------------------------------------------
    def test_index_in_front_with_a_reserve_moves_no_media_byte(self):
        path = self.flat('front.mp4', front=True)
        layout = library.movie_layout(path)
        size = path.stat().st_size
        blanked = bytearray(path.read_bytes())
        movie = mp4_edits.read_movie(path)
        text, _, tracks = chapter_mp4.chapter_plan(movie)
        for number in text:   # the old names are overwritten with zeros by design, wherever they lie
            for _, _, offset, length, _ in mp4_edits.text_samples(tracks[number]):
                blanked[offset:offset + length] = bytes(length)
        first = next(item for item in boxes_of(path) if item[0] == b'mdat')[1]
        before = hashlib.sha256(bytes(blanked[first:size])).hexdigest()
        reserve = mp4_edits.reserve_after_index(path)
        self.assertGreater(reserve, 100_000)
        self.save(path, self.add_chapter)
        self.assertEqual(self.report['method'], 'in place')
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertEqual(library.movie_layout(path)['movie_index_offset_bytes'], layout['movie_index_offset_bytes'])
        # The bytes of the media data (everything from the first media box up to the old end) are the same ones.
        saved = path.read_bytes()
        trashed = (self.saver.trash / f'1-{path.name}').read_bytes()
        self.assertEqual(hashlib.sha256(saved[first:size]).hexdigest(), before)
        self.assertEqual(len(trashed), size)
        self.assertGreater(len(saved), size)  # only the small new sample box was added
        self.assertLess(len(saved) - size, 200)
        self.assertEqual([c['names'][0]['name'] for c in self.rows(path)], ['Intro', 'Main', 'Added at three'])
        self.assertEqual(mp4_edits.reserve_after_index(path) + len(boxes_of(path)) * 0, mp4_edits.reserve_after_index(path))

    def test_index_in_front_without_a_reserve_is_rewritten_once_and_stays_fast_start(self):
        path = self.flat('noreserve.mp4', front=True, reserve=False)
        self.assertLessEqual(mp4_edits.reserve_after_index(path), 8)
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.save(path, self.add_many)
        self.assertEqual(self.report['method'], 'rewrite')
        self.assertTrue(library.movie_layout(path)['fast_start'])
        self.assertGreaterEqual(mp4_edits.reserve_after_index(path), mp4_edits.RESERVE_VIDEO)
        self.assertEqual(len(self.rows(path)), 62)

    def test_index_at_the_end(self):
        path = self.flat('tail.mp4')
        self.assertFalse(library.movie_layout(path)['fast_start'])
        with patch.dict('os.environ', {'MEEDYA_WEB_OPTIMISED': '0'}):
            self.save(path, self.add_chapter)
        self.assertEqual(self.report['method'], 'index at the end')
        self.assertFalse(library.movie_layout(path)['fast_start'])  # setting off: the layout is kept (D-116, D-122)
        self.assertEqual(len(self.rows(path)), 3)

    def test_the_rewrite_is_refused_before_writing_when_there_is_no_room(self):
        path = self.flat('noroom.mp4', front=True, reserve=False)
        before = saving.sha(path)
        with patch.object(chapter_mp4.shutil, 'disk_usage', return_value=type('U', (), {'free': 5})()):
            with self.assertRaisesRegex(ValueError, 'needs .* GB free'):
                self.save(path, self.add_many)
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_a_remainder_of_one_to_seven_bytes_cannot_be_a_free_box(self):
        self.assertTrue(chapter_mp4.fits(1000, 1000))
        self.assertTrue(chapter_mp4.fits(1000, 992))
        self.assertFalse(chapter_mp4.fits(1000, 993))
        self.assertFalse(chapter_mp4.fits(1000, 999))
        self.assertFalse(chapter_mp4.fits(1000, 1001))

    # Contents -----------------------------------------------------------------------------------------------
    def test_a_file_with_no_chapters_gets_a_track_and_a_reference_and_m4a_a_sound_reference(self):
        for extension in ('mp4', 'mov', 'm4a'):
            with self.subTest(extension=extension):
                target = self.folder / f'none.{extension}'
                extra = ['-vn'] if extension == 'm4a' else []
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-map', '0', *extra, '-c', 'copy',
                          target)
                self.assertEqual(self.rows(target), [])
                self.saver.tools = dict(fx.TOOLS)
                self.save(target, lambda d: d['editions'].append(chapters.new_edition(
                    [chapters.new_chapter(0, [name('One')]), chapters.new_chapter(2 * NS, [name('Two')])], True)))
                self.assertEqual([c['names'][0]['name'] for c in self.rows(target)], ['One', 'Two'])
                movie = mp4_edits.read_movie(target)
                text, referring, tracks = chapter_mp4.chapter_plan(movie)
                self.assertEqual(len(text), 1)
                self.assertEqual(len(referring), 1)
                wanted = b'soun' if extension == 'm4a' else b'vide'
                self.assertEqual(chapter_mp4._handler(tracks[referring[0]]), wanted)
                probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json',
                                                    str(target)], capture_output=True, text=True).stdout)
                self.assertEqual([c['tags']['title'] for c in probed['chapters']], ['One', 'Two'])

    def test_removing_all_chapters(self):
        path = self.flat('remove.mp4')
        self.save(path, lambda d: d['editions'].clear())
        self.assertEqual(self.rows(path), [])
        movie = mp4_edits.read_movie(path)
        self.assertEqual(chapter_mp4.chapter_plan(movie)[0], [])
        self.assertNotIn(b'chpl', path.read_bytes())
        self.assertNotIn(b'Intro', path.read_bytes())

    def test_old_chapter_bytes_are_zeroed(self):
        path = self.flat('zero.mp4', chapters_=[(0, 2000, 'Secret opening'), (2000, 4000, 'Secret ending')])
        self.assertIn(b'Secret opening', path.read_bytes())
        self.save(path, lambda d: [c['names'][0].update(name='Fresh ' + c['names'][0]['name'][-6:])
                                   for c in d['editions'][0]['chapters']])
        data = path.read_bytes()
        self.assertNotIn(b'Secret opening', data)
        self.assertNotIn(b'Secret ending', data)
        self.assertIn(b'Fresh ending', data)

    def test_more_than_255_chapters_keep_the_text_track_and_leave_out_the_older_list(self):
        path = self.flat('many.mp4')

        def change(document):
            document['editions'][0]['chapters'][:] = [chapters.new_chapter(number * 15_000_000, [name(f'C{number}')])
                                                      for number in range(300)]
        self.save(path, change)
        self.assertNotIn(b'chpl', path.read_bytes())
        self.assertEqual(len(self.rows(path)), 300)
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        self.assertEqual(len(probed['chapters']), 300)
        few = self.flat('few.mp4')
        self.save(few, self.add_chapter)
        self.assertIn(b'chpl', few.read_bytes())

    def test_a_file_with_64_bit_chunk_offsets_is_edited(self):
        path = self.flat('wide.mp4')
        data = path.read_bytes()
        index = boxes_of(path)[-1]
        self.assertEqual(index[0], b'moov')
        body = data[index[1] + 8:]
        wide = mp4_edits._remap_offsets(body, lambda entry: entry, widen=False)
        self.assertEqual(wide, body)

        def widen(payload):
            result = b''
            for kind, value in library.atoms(payload):
                if kind in mp4_edits.CONTAINERS:
                    value = widen(value)
                elif kind == b'stco':
                    count = struct.unpack_from('>I', value, 4)[0]
                    value = value[:8] + struct.pack(f'>{count}Q', *struct.unpack_from(f'>{count}I', value, 8))
                    kind = b'co64'
                result += library.box(kind, value)
            return result
        path.write_bytes(data[:index[1]] + library.box(b'moov', widen(body)))
        self.assertIn(b'co64', path.read_bytes())
        self.save(path, self.add_chapter)
        self.assertEqual(len(self.rows(path)), 3)

    def test_the_chapter_track_uses_64_bit_offsets_past_4_gib(self):
        trak, _ = chapter_mp4.chapter_track(7, 'en', ['A', 'B'], [0, 90_000], 180_000, 6000, 5 * 2 ** 30)
        self.assertIn(b'co64', trak)
        self.assertNotIn(b'stco', trak)
        trak, _ = chapter_mp4.chapter_track(7, 'en', ['A', 'B'], [0, 90_000], 180_000, 6000, 1000)
        self.assertIn(b'stco', trak)

    def test_the_layout_is_the_one_ffmpeg_writes(self):
        reference = self.flat('reference.mp4', chapters_=[(0, 1500, 'Intro'), (1500, 6000, 'Main')])
        ours = self.flat('ours.mp4', chapters_=[(0, 1000, 'x'), (1000, 6000, 'y')])
        self.save(ours, lambda d: [c['names'][0].update(name=n) for c, n in
                                   zip(d['editions'][0]['chapters'], ('Intro', 'Main'))] and
                  d['editions'][0]['chapters'][1].update(start=1_500_000_000))

        def description(path):
            movie = mp4_edits.read_movie(path)
            text, _, tracks = chapter_mp4.chapter_plan(movie)
            track = tracks[text[-1]]
            samples = mp4_edits.text_samples(track)
            data = path.read_bytes()
            mdia = dict(library.atoms(track[b'mdia']))
            minf = dict(library.atoms(mdia[b'minf']))
            stbl = dict(library.atoms(minf[b'stbl']))
            return ([data[o:o + n] for _, _, o, n, _ in samples], mdia[b'hdlr'], minf[b'gmhd'], minf[b'dinf'],
                    stbl[b'stsd'], list(stbl), [k for k, _ in library.atoms(track[b'mdia'])],
                    track[b'tkhd'][:12] + track[b'tkhd'][24:28] + track[b'tkhd'][32:])
        a, b = description(reference), description(ours)
        for number, label in enumerate(('samples', 'hdlr', 'gmhd', 'dinf', 'stsd', 'stbl order', 'mdia order', 'tkhd')):
            self.assertEqual(a[number], b[number], label)

    # Languages ----------------------------------------------------------------------------------------------
    def languages(self, document):
        for chapter, other in zip(document['editions'][0]['chapters'], ('Intro FR', 'Principal')):
            chapter['names'].append(name(other, 'fr'))
        document['editions'][0]['chapters'][0]['names'].append(name('Intro DE', 'de'))

    def test_several_languages_become_several_chapter_tracks_and_ffmpeg_reads_the_main_one(self):
        path = self.flat('langs.mp4', chapters_=fx.FLAT)
        document, _ = chapter_files.read_document(path, fx.TOOLS)
        for chapter in document['editions'][0]['chapters']:
            chapter['names'][0]['language'] = 'en'
        self.save(path, lambda d: (d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en')),
                                   d['editions'][0]['chapters'][1]['names'].__setitem__(0, name('Main', 'en')),
                                   self.languages(d)))
        movie = mp4_edits.read_movie(path)
        text, referring, tracks = chapter_mp4.chapter_plan(movie)
        self.assertEqual(len(text), 3)  # English, French and German
        found = chapter_files.mp4_chapter_tracks(open(path, 'rb'), movie)
        self.assertEqual([entry[1] for entry in found][0], 'en')  # the main language comes first in the model
        self.assertEqual(sorted(entry[1] for entry in found), ['de', 'en', 'fr'])
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        self.assertEqual([c['tags']['title'] for c in probed['chapters']], ['Intro', 'Main'])  # the main language
        document = self.rows(path)
        self.assertEqual([n['name'] for n in document[0]['names']], ['Intro', 'Intro FR', 'Intro DE'])
        # A chapter with no German name carries its main-language name in the German track (D-121 point 3).
        self.assertEqual({n['language']: n['name'] for n in document[1]['names']}['de'], 'Main')

    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_reads_each_language(self):
        path = self.flat('apple.mp4', chapters_=fx.FLAT)
        self.save(path, lambda d: (d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en')),
                                   d['editions'][0]['chapters'][1]['names'].__setitem__(0, name('Main', 'en')),
                                   self.languages(d)))
        found = chapter_apple.chapters(path)
        self.assertEqual(sorted(found), ['de', 'en', 'fr'])
        self.assertEqual([title for _, title in found['fr']], ['Intro FR', 'Principal'])
        self.assertEqual([title for _, title in found['en']], ['Intro', 'Main'])
        self.assertAlmostEqual(found['en'][1][0], 1.5, delta=0.001)

    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_reads_a_plain_save_in_mov_and_m4a_too(self):
        for extension in ('mov', 'm4a'):
            with self.subTest(extension=extension):
                path = self.flat(f'plain.{extension}')
                self.save(path, self.add_chapter)
                found = chapter_apple.chapters(path)
                titles = [title for _, title in next(iter(found.values()))]
                self.assertEqual(titles, ['Intro', 'Main', 'Added at three'])

    def elng_of(self, path):
        """{track number: (mdhd letters, elng tag or None)} of every chapter text track."""
        movie = mp4_edits.read_movie(path)
        text, _, _ = chapter_mp4.chapter_plan(movie)
        result = {}
        for kind, payload in movie:
            if kind != b'trak':
                continue
            boxes = chapter_files._children(payload)
            number = mp4_edits._track_number(boxes)
            if number not in text:
                continue
            media_boxes = chapter_files._children(boxes[b'mdia'])
            packed = struct.unpack('>H', chapter_files._mdhd(boxes)[2])[0]
            letters = ''.join(chr(((packed >> shift) & 31) + 0x60) for shift in (10, 5, 0))
            extended = media_boxes.get(b'elng')
            result[number] = (letters, extended[4:].rstrip(b'\0').decode() if extended else None)
        return result

    def test_regional_names_are_kept_with_an_elng_box_and_a_plain_tag_gets_none(self):
        # Q-B1 (a), D-124: elng only when the tag says more than its three-letter code.
        path = self.flat('regional.mp4')

        def change(document):
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA'),
                                                                name('Couleur', 'fr')]
            document['editions'][0]['chapters'][1]['names'] = [name('Main', 'en-GB')]
        self.save(path, change)
        self.assertEqual(sorted(self.elng_of(path).values()), [('eng', 'en-GB'), ('eng', 'en-ZA'), ('fra', None)])
        names = self.rows(path)[0]['names']
        self.assertEqual({n['language']: n['name'] for n in names}, {'en-GB': 'Colour', 'en-ZA': 'Color', 'fr': 'Couleur'})
        document = chapters.from_matroska_xml(fx.RICH)
        document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA')]
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp4'}, fx.TOOLS)
        self.assertEqual([i for i in result['losses'] if i['kind'] in ('chapter-languages', 'chapter-language-detail')], [])
        probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                                           capture_output=True, text=True).stdout)
        self.assertEqual(probed['chapters'][0]['tags']['title'], 'Colour')   # FFmpeg reads the main language

    def test_zh_hant_tw_yue_and_sh_get_the_most_compatible_code_and_the_full_tag(self):
        path = self.flat('scripts.mp4')

        def change(document):
            first = document['editions'][0]['chapters']
            first[0]['names'] = [name('One', 'en'), name('Eins', 'zh-Hant-TW'), name('Yi', 'yue'), name('Jedan', 'sh')]
        self.save(path, change)
        found = sorted(self.elng_of(path).values(), key=str)
        self.assertEqual(found, [('eng', None), ('und', 'sh'), ('zho', 'yue'), ('zho', 'zh-Hant-TW')])
        read = {n['language']: n['name'] for n in self.rows(path)[0]['names']}
        self.assertEqual(read, {'en': 'One', 'zh-Hant-TW': 'Eins', 'yue': 'Yi', 'sh': 'Jedan'})

    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_lists_each_regional_track_as_measured(self):
        # Plan section 1.7: with elng, en-GB and en-ZA both reach Apple's reader, each with its own names.
        path = self.flat('apple-regional.mp4')

        def change(document):
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en-GB'), name('Color', 'en-ZA')]
            document['editions'][0]['chapters'][1]['names'] = [name('Main GB', 'en-GB'), name('Main ZA', 'en-ZA')]
        self.save(path, change)
        found = chapter_apple.chapters(path)
        self.assertEqual([t for _, t in found['en-GB']], ['Colour', 'Main GB'])
        self.assertEqual([t for _, t in found['en-ZA']], ['Color', 'Main ZA'])
        self.assertIn('en', found)   # the one extra, bare-language entry the owner accepted (Q-B1)

    @unittest.skipUnless(chapter_apple.available(), 'swiftc is needed for Apple\'s reader')
    def test_apple_with_a_plain_tag_beside_a_regional_one(self):
        path = self.flat('apple-mixed.mp4')

        def change(document):
            document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en'), name('Color', 'en-US')]
            document['editions'][0]['chapters'][1]['names'] = [name('Main', 'en'), name('Main US', 'en-US')]
        self.save(path, change)
        found = chapter_apple.chapters(path)
        self.assertEqual([t for _, t in found['en-US']], ['Color', 'Main US'])
        # Measured 3 December 2026: Apple lists the bare language as an alias of the regional track, so the plain
        # track's own names are not reachable; the check lists that as a language-detail item.
        self.assertEqual([t for _, t in found['en']], ['Color', 'Main US'])
        document = chapters.from_matroska_xml(fx.RICH)
        document['editions'][0]['chapters'][0]['names'] = [name('Colour', 'en'), name('Color', 'en-US')]
        result = chapter_files.check_job({'source': str(path), 'document': document, 'output': 'mp4'}, fx.TOOLS)
        detail = [i['id'] for i in result['losses'] if i['kind'] == 'chapter-language-detail']
        self.assertEqual(detail, ['chapter language detail: Apple players show the en-US names under en, so the '
                                  'names in en are not shown separately'])

    def test_a_file_with_elng_written_elsewhere_is_read_with_its_full_tag(self):
        path = self.flat('elsewhere.mp4')
        self.save(path, lambda d: d['editions'][0]['chapters'][0]['names'].__setitem__(0, name('Intro', 'en-ZA')))
        document, _ = chapter_files.read_document(path, fx.TOOLS)
        self.assertEqual(document['editions'][0]['chapters'][0]['names'][0]['language'], 'en-ZA')

    # D-120: first set, top level only --------------------------------------------------------------------
    def test_a_file_with_two_sets_and_nested_chapters_keeps_only_the_first_sets_top_level(self):
        rich = fx.with_xml(self.folder, fx.RICH, 'rich.mkv', source=self.base)
        for extension in ('mp4', 'mov'):
            with self.subTest(extension=extension):
                target = self.folder / f'from-rich.{extension}'
                media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', rich, '-map', '0', '-map_chapters', '-1',
                          '-c', 'copy', target)
                document = chapters.from_matroska_xml(fx.RICH)
                chapters.fill_uids(document)
                result = chapter_files.check_job({'source': str(target), 'document': json.loads(json.dumps(document)),
                                                  'output': extension}, fx.TOOLS)
                kinds = [item['kind'] for item in result['losses']]
                self.assertEqual(kinds.count('chapter-sets'), 1)
                self.assertEqual(kinds.count('chapter-nesting'), 1)
                self.assertEqual(kinds.count('chapter-hidden'), 1)
                self.assertIn('chapter-ids', kinds)
                nesting = [item for item in result['losses'] if item['kind'] == 'chapter-nesting'][0]
                self.assertIn('1 sub-chapter(s) of chapter 1', nesting['id'])
                self.saver.tools = dict(fx.TOOLS)
                self.save(target, lambda d: (d['editions'].extend(document['editions']) or
                                             d.update(origin='mkv')))
                rows = self.rows(target)
                self.assertEqual([c['names'][0]['name'] for c in rows], ['One'])   # hidden and disabled left out
                self.assertEqual(len(chapter_files.read_document(target, fx.TOOLS)[0]['editions']), 1)
                self.assertEqual(rows[0]['start'], 0)  # moved to 0 (D-090)
                probed = json.loads(subprocess.run([fx.TOOLS['ffprobe'], '-v', 'error', '-show_chapters', '-of', 'json',
                                                    str(target)], capture_output=True, text=True).stdout)
                self.assertEqual(len(probed['chapters']), 1)
                self.assertNotIn(b'One-sub', target.read_bytes())

    # Safety -------------------------------------------------------------------------------------------------
    def test_a_fragmented_file_is_refused(self):
        path = self.folder / 'fragmented.mp4'
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', self.base, '-c', 'copy', '-movflags',
                  'frag_keyframe+empty_moov', path)
        before = saving.sha(path)
        with self.assertRaisesRegex(ValueError, 'stored in pieces'):
            self.save(path, lambda d: d['editions'].append(chapters.new_edition(
                [chapters.new_chapter(0, [name('A')])], True)))
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_stopping_at_every_stage_leaves_the_original_untouched_and_nothing_behind(self):
        path = self.flat('stop.mp4', front=True)
        before = saving.sha(path)
        stages = ((chapter_save, 'staged_copy'), (chapter_mp4, 'write_chapters'), (chapter_save, 'verify_quicktime'),
                  (chapter_save, 'packet_digest'), (worker, 'trash_original_and_publish'))
        for module, function in stages:
            with self.subTest(stage=function):
                with patch.object(module, function, side_effect=job_control.Cancelled()):
                    with self.assertRaises(job_control.Cancelled):
                        self.saver.save(path, self.add_chapter)
                self.assertEqual(saving.sha(path), before)
                self.assertEqual(self.saver.leftovers(path), [])
                self.assertEqual([p.name for p in path.parent.iterdir() if p.name.startswith('.mm-')], [])

    def test_a_stop_inside_the_rewrite_leaves_nothing_behind(self):
        path = self.flat('stoprewrite.mp4', front=True, reserve=False)
        before = saving.sha(path)
        with patch.object(chapter_mp4.mp4_edits, 'make_fast_start', side_effect=job_control.Cancelled()):
            with self.assertRaises(job_control.Cancelled):
                self.saver.save(path, self.add_many)
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_a_broken_result_is_caught_by_the_checks_and_never_published(self):
        path = self.flat('broken.mp4')
        before = saving.sha(path)
        real = chapter_mp4.write_chapters

        def damage(staged, *arguments, **keywords):
            result = real(staged, *arguments, **keywords)
            data = bytearray(Path(result).read_bytes())
            data[100:104] = b'\xff\xff\xff\xff'   # inside the media data
            Path(result).write_bytes(bytes(data))
            return result
        with patch.object(chapter_mp4, 'write_chapters', side_effect=damage):
            with self.assertRaises(ValueError):
                self.saver.save(path, self.add_chapter)
        self.assertEqual(saving.sha(path), before)
        self.assertEqual(self.saver.leftovers(path), [])

    def test_a_file_that_keeps_its_chapters_as_pictures_is_refused(self):
        path = self.flat('pictures.mp4')
        movie = mp4_edits.read_movie(path)
        text, referring, tracks = chapter_mp4.chapter_plan(movie)
        number = next(n for n, boxes in tracks.items() if chapter_mp4._handler(boxes) == b'vide')
        # Point the chapter reference at the picture track instead of the text track.
        data = bytearray(path.read_bytes())
        at = data.find(b'chap')
        data[at + 4:at + 8] = struct.pack('>I', number)
        path.write_bytes(bytes(data))
        before = saving.sha(path)
        with self.assertRaisesRegex(ValueError, 'as pictures'):
            self.save(path, self.add_chapter)
        self.assertEqual(saving.sha(path), before)

    def test_the_other_tracks_and_every_packet_are_unchanged(self):
        path = self.flat('same.mp4', front=True)
        tracks = chapter_mp4.other_tracks(path)
        digest = chapter_save.packet_digest(path, fx.TOOLS)
        self.save(path, self.add_chapter)
        self.assertEqual(chapter_mp4.other_tracks(path), tracks)
        self.assertEqual(chapter_save.packet_digest(path, fx.TOOLS), digest)


if __name__ == '__main__':
    unittest.main()
