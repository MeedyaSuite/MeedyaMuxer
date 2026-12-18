# Tests for the shared display section of a .meedyameta entry: checking, merging, writing and carrying (#618, D-463, spec 13.6).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Stage 2 of build 91. Unit tests with no media for checking and merging; writer tests on a hand-made manifest; two tests with a
generated clip (skipped when FFmpeg is missing) for `save` and for carrying a section through a trim-shaped shift."""
# copy: independent copies of records.
import copy
# json: reads and writes the vector and the manifests.
import json
# Path: file names.
from pathlib import Path
# shutil: removes scratch folders.
import shutil
# sys: import path.
import sys
# tempfile: scratch folders.
import tempfile
# unittest: the framework.
import unittest
# mock: forces the verify-failed path.
from unittest import mock

# Repository root, source and tests folders on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import display_section as ds
import meedyameta as reader
import meedyameta_write as writer
import chapter_suggest_fixtures as fx

# The shared valid vector.
VECTOR = ROOT / 'tests' / 'vectors' / 'meedyameta' / 'valid' / 'v11-display-section.meedyameta'
# The stored picture size used by most records here.
SIZE = (1920, 1080)


def good_record():
    """The section of the shared vector, as a fresh dict."""
    # Read it from the vector file.
    document = json.loads(VECTOR.read_text(encoding='utf-8'))
    # The entry's section.
    return copy.deepcopy(document['entries'][0]['extensions'][reader.DISPLAY_EXTENSION])


def run(start=0, end=10, source='detected', crop=(0, 138, 0, 138), **more):
    """One run dict; `crop` is left, top, right, bottom or None for no crop member."""
    # The run.
    item = {'start': start, 'end': end, 'source': source, 'confirmed': True, 'confidence': 90}
    # The crop box.
    if crop is not None:
        # Put it in.
        item['crop'] = dict(zip(ds.SIDES, crop))
    # Extra members.
    item.update(more)
    # Done.
    return item


class Checking(unittest.TestCase):
    """parse and can_replace on the valid vector and on hostile records."""

    # Scenario: the shared vector gives its two runs and no problems.
    def test_the_valid_vector_parses(self):
        runs, problems = ds.parse(good_record(), SIZE)
        self.assertEqual(problems, [])
        self.assertEqual([r['source'] for r in runs], ['detected', 'afd'])
        self.assertEqual(runs[0]['crop'], {'left': 0, 'top': 138, 'right': 0, 'bottom': 138})
        self.assertNotIn('crop', runs[1])
        self.assertTrue(ds.can_replace(good_record()))

    # Scenario: each hostile record gives no runs and a plain problem. Failure means a wrong number could reach a player.
    def test_hostile_records_give_no_runs(self):
        def changed(edit):
            # A copy of the good record with one edit.
            record = good_record()
            edit(record)
            return record
        cases = {
            'crop larger than the picture': lambda r: r['runs'][0]['crop'].update(top=600, bottom=600),
            'less than half left': lambda r: r['runs'][0]['crop'].update(top=400, bottom=400),
            'fraction': lambda r: r['runs'][0]['crop'].update(top=1.5),
            'true as a number': lambda r: r['runs'][0].update(start=True),
            'start not before end': lambda r: r['runs'][0].update(start=5, end=5),
            'negative crop': lambda r: r['runs'][0]['crop'].update(left=-1),
            'time above 2^53': lambda r: r['runs'][0].update(end=2 ** 53),
            'confidence 101': lambda r: r['runs'][0].update(confidence=101),
            'confirmed as a word': lambda r: r['runs'][0].update(confirmed='yes'),
            'code on a detected run': lambda r: r['runs'][0].update(code=3),
            'afd code 16': lambda r: r['runs'][1].update(code=16),
            'detected without a crop': lambda r: r['runs'][0].pop('crop'),
            'unknown version': lambda r: r.update(version=2),
            'no stored size': lambda r: r.pop('stored'),
            'runs not a list': lambda r: r.update(runs={}),
            'runs out of order': lambda r: r['runs'][0].update(start=5, end=6),
            'overlap in one source': lambda r: r['runs'].insert(1, run(50, 200, 'detected')),
        }
        for name, edit in cases.items():
            with self.subTest(name):
                runs, problems = ds.parse(changed(edit), SIZE)
                self.assertEqual(runs, [], name)
                self.assertTrue(problems, name)

    # Scenario: 10,000 runs are fine, 10,001 are not.
    def test_the_run_limit(self):
        def many(count):
            # Runs that follow each other.
            return ds.make(1, SIZE, [run(i, i + 1) for i in range(count)])
        self.assertEqual(len(ds.parse(many(10_000), SIZE)[0]), 10_000)
        with self.assertRaises(ValueError):
            many(10_001)

    # Scenario: a section about another picture size is not used but is still replaceable (it is readable).
    def test_another_stored_size_gives_no_runs(self):
        runs, problems = ds.parse(good_record(), (1280, 720))
        self.assertEqual(runs, [])
        self.assertIn('another picture size', problems[0])
        self.assertTrue(ds.can_replace(good_record()))

    # Scenario: an unknown source word is left out of the runs, named in the problems, and does not make the section unreadable.
    def test_an_unknown_source_is_kept_and_not_used(self):
        record = good_record()
        record['runs'].append(run(0, 10, 'future-tool', crop=(0, 10, 0, 10)))
        runs, problems = ds.parse(record, SIZE)
        self.assertEqual(len(runs), 2)
        self.assertTrue(problems)
        self.assertTrue(ds.can_replace(record))

    # Scenario: a newer version cannot be replaced.
    def test_a_newer_version_is_not_replaceable(self):
        record = good_record()
        record['version'] = 2
        self.assertFalse(ds.can_replace(record))
        self.assertFalse(ds.can_replace('text'))
        self.assertFalse(ds.can_replace(None))


class Merging(unittest.TestCase):
    """merge, make, usable and shift."""

    # Scenario: replacing the read signals keeps detected runs, other sources and unknown members, in order.
    def test_merge_keeps_other_sources_and_unknown_members(self):
        old = good_record()
        old['futureMember'] = {'kept': True}
        old['runs'].append(run(0, 10, 'future-tool', crop=(0, 10, 0, 10)))
        old['runs'][-1]['extra'] = 7
        new = [run(0, 500, 'mkv-pixelcrop', crop=(0, 100, 0, 100), confirmed=False, confidence=100)]
        merged = ds.merge(old, new, {'afd', 'mkv-pixelcrop'}, stored=SIZE)
        sources = [r['source'] for r in merged['runs']]
        # The afd run was replaced (none came), detected and the unknown source stay, the new run is in.
        self.assertCountEqual(sources, ['detected', 'future-tool', 'mkv-pixelcrop'])
        self.assertEqual(merged['futureMember'], {'kept': True})
        self.assertEqual(next(r for r in merged['runs'] if r['source'] == 'future-tool')['extra'], 7)
        self.assertEqual(list(merged)[:4], ['version', 'video', 'stored', 'runs'])
        # The starts are in order.
        starts = [r['start'] for r in merged['runs']]
        self.assertEqual(starts, sorted(starts))

    # Scenario: a new detected run replaces only the older detected runs it overlaps.
    def test_merge_detected_replaces_by_overlap(self):
        old = ds.make(1, SIZE, [run(0, 100), run(200, 300), run(0, 50, 'afd', crop=None, code=4)])
        merged = ds.merge(old, [run(50, 120, crop=(0, 100, 0, 100))], {'detected'}, stored=SIZE)
        detected = [(r['start'], r['end']) for r in merged['runs'] if r['source'] == 'detected']
        self.assertEqual(detected, [(50, 120), (200, 300)])
        self.assertEqual(sum(1 for r in merged['runs'] if r['source'] == 'afd'), 1)

    # Scenario: no old record needs a size; an old record about another size is never mixed in.
    def test_merge_needs_a_size_and_refuses_another(self):
        with self.assertRaises(ValueError):
            ds.merge(None, [run()], {'detected'})
        self.assertEqual(len(ds.merge(None, [run()], {'detected'}, stored=SIZE)['runs']), 1)
        with self.assertRaises(ValueError):
            ds.merge(good_record(), [run()], {'detected'}, stored=(1280, 720))

    # Scenario: make refuses a bad run and sorts a good list.
    def test_make_checks_and_sorts(self):
        record = ds.make(1, SIZE, [run(50, 60), run(0, 10)])
        self.assertEqual([r['start'] for r in record['runs']], [0, 50])
        with self.assertRaises(ValueError):
            ds.make(1, SIZE, [run(0, 10, crop=(0, 600, 0, 600))])

    # Scenario: usable gives confirmed runs first, then read signals with a crop; unconfirmed detections and runs without a crop never.
    def test_usable_order(self):
        record = ds.make(1, SIZE, [
            dict(run(0, 100, 'mkv-pixelcrop', crop=(0, 10, 0, 10)), confirmed=False, confidence=100),
            run(0, 50),
            dict(run(60, 70), confirmed=False),
            dict(run(0, 100, 'afd', crop=None, code=4), confirmed=False, confidence=100),
            run(900, 1000, crop=(0, 20, 0, 20))])
        got = ds.usable(record, SIZE, 500)
        self.assertEqual([r['source'] for r in got], ['detected', 'mkv-pixelcrop'])
        self.assertEqual(ds.usable(record, (1280, 720), 500), [])

    # Scenario: shift moves and clips runs for a trimmed output and drops those outside it.
    def test_shift(self):
        record = ds.make(1, SIZE, [run(0, 100), run(150, 400), run(500, 600)])
        moved = ds.shift(record, 120, 200)
        self.assertEqual([(r['start'], r['end']) for r in moved['runs']], [(30, 200)])
        self.assertIsNone(ds.shift(record, 1000, None))
        self.assertIsNone(ds.shift({'version': 2}, 0, None))
        self.assertEqual(ds.shift(record, 0, None)['runs'], record['runs'])


class ManifestScratch(unittest.TestCase):
    """A scratch folder holding a manifest for a described media file (no media bytes are needed for the writer)."""

    def setUp(self):
        # A fresh folder.
        self.folder = Path(tempfile.mkdtemp(prefix='display-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        # The file's identity.
        self.name = 'Film.mkv'
        self.identity = writer.make_identity(self.name, 'matroska', 1000, 2_000_000_000, 'a' * 64)
        # Another file's entry, an unknown member and another app's extension, plus the analysis block.
        other = writer.make_identity('Other.mkv', 'matroska', 1234, None, 'b' * 64)
        writer.write_entry(self.folder, self.name, other, {'tags': []}, extension={'version': 1})
        writer.write_entry(self.folder, self.name, self.identity, {'tags': []}, extension={'version': 1})
        self.target = self.folder / reader.manifest_name(self.name)
        document = json.loads(self.target.read_text(encoding='utf-8'))
        mine = next(e for e in document['entries'] if e['media']['fileName'] == self.name)
        mine['futureMember'] = {'kept': [1, 2, 3]}
        mine['extensions']['com.example.other'] = {'version': 3, 'note': 'not ours'}
        self.target.write_text(json.dumps(document, indent=2), encoding='utf-8')
        # The analysis block goes in first, so the test can show it is untouched.
        writer.set_analysis_block(self.folder, self.name, self.identity, 'U1RBTkRJTg==')

    def mine(self):
        """This file's entry as read from the manifest now."""
        # Strict read.
        with reader.open_manifest(self.target) as manifest:
            # A copy that outlives the file.
            return copy.deepcopy(next(e for e in manifest.entries if e['media']['fileName'] == self.name))


class TheWriter(ManifestScratch):
    """set_display_section changes only its one key."""

    # Scenario: the section goes in; every other entry is byte for byte the same, and inside this entry nothing else changes.
    def test_only_the_display_key_changes(self):
        with reader.open_manifest(self.target) as before:
            span = next(s for e, s in zip(before.entries, before.entry_spans) if e['media']['fileName'] == 'Other.mkv')
            other_before = self.target.read_bytes()[span[0]:span[1]]
        mine_before = self.mine()
        record = good_record()
        result = writer.set_display_section(self.folder, self.name, self.identity, record)
        self.assertEqual(result.action, 'updated')
        self.assertIn(other_before, self.target.read_bytes())
        mine_after = self.mine()
        added = mine_after['extensions'].pop(reader.DISPLAY_EXTENSION)
        self.assertEqual(added, record)
        self.assertEqual(mine_after, mine_before)
        # The analysis block, the other app's extension and the unknown member are as they were.
        self.assertEqual(mine_after['extensions'][reader.ANALYSIS_EXTENSION], {'version': 1, 'block': 'U1RBTkRJTg=='})
        self.assertEqual(mine_after['extensions']['com.example.other'], {'version': 3, 'note': 'not ours'})
        self.assertEqual(mine_after['futureMember'], {'kept': [1, 2, 3]})
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith('.part')], [])
        # And the analysis writer still leaves the display section alone.
        writer.set_analysis_block(self.folder, self.name, self.identity, 'QkJCQg==', can_replace=lambda existing: True)
        self.assertEqual(self.mine()['extensions'][reader.DISPLAY_EXTENSION], record)

    # Scenario: a read-only manifest, two claiming entries and a missing manifest are refused with the same reasons as the analysis writer.
    def test_refusals(self):
        record = good_record()
        # No manifest.
        empty = Path(tempfile.mkdtemp(prefix='display-empty-'))
        self.addCleanup(shutil.rmtree, empty, True)
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_display_section(empty, self.name, self.identity, record)
        self.assertEqual(caught.exception.reason, 'no-entry')
        # Two entries.
        document = json.loads(self.target.read_text(encoding='utf-8'))
        mine = next(e for e in document['entries'] if e['media']['fileName'] == self.name)
        twin = copy.deepcopy(mine)
        twin['entryId'] = 'c' * 32
        document['entries'].append(twin)
        self.target.write_text(json.dumps(document), encoding='utf-8')
        before = self.target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_display_section(self.folder, self.name, self.identity, record)
        self.assertEqual(caught.exception.reason, 'entries-conflict')
        self.assertEqual(before, self.target.read_bytes())
        # Newer major version.
        document['entries'].pop()
        document['schemaVersion'] = '2.0'
        self.target.write_text(json.dumps(document), encoding='utf-8')
        before = self.target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_display_section(self.folder, self.name, self.identity, record)
        self.assertEqual(caught.exception.reason, 'newer-major')
        self.assertEqual(before, self.target.read_bytes())

    # Scenario: a section this version cannot read is kept with reason display-kept, and the file is not touched.
    def test_an_unreadable_section_is_kept(self):
        document = json.loads(self.target.read_text(encoding='utf-8'))
        mine = next(e for e in document['entries'] if e['media']['fileName'] == self.name)
        mine['extensions'][reader.DISPLAY_EXTENSION] = {'version': 2, 'future': True}
        self.target.write_text(json.dumps(document), encoding='utf-8')
        before = self.target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_display_section(self.folder, self.name, self.identity, good_record(), can_replace=ds.can_replace)
        self.assertEqual(caught.exception.reason, 'display-kept')
        self.assertEqual(before, self.target.read_bytes())
        # With no can_replace given, any existing section is kept too.
        with self.assertRaises(writer.WriteRefused):
            writer.set_display_section(self.folder, self.name, self.identity, good_record())

    # Scenario: a readable section is replaced in place and keeps its place among the extensions.
    def test_a_readable_section_is_replaced(self):
        writer.set_display_section(self.folder, self.name, self.identity, good_record())
        newer = ds.merge(good_record(), [run(300, 400, crop=(0, 50, 0, 50))], {'detected'}, stored=SIZE)
        writer.set_display_section(self.folder, self.name, self.identity, newer, can_replace=ds.can_replace)
        self.assertEqual(self.mine()['extensions'][reader.DISPLAY_EXTENSION], newer)

    # Scenario: if the record read back differs from the one meant, nothing is saved and the old file is unchanged (verify-failed).
    def test_verify_failed_saves_nothing(self):
        before = self.target.read_bytes()
        original = writer._verify_extension
        def lying(temp, entry_id, key, record):
            # Compare against a different record than the one written.
            return original(temp, entry_id, key, dict(record, video=2))
        with mock.patch.object(writer, '_verify_extension', lying):
            with self.assertRaises(writer.WriteRefused) as caught:
                writer.set_display_section(self.folder, self.name, self.identity, good_record())
        self.assertEqual(caught.exception.reason, 'verify-failed')
        self.assertEqual(before, self.target.read_bytes())
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith('.part')], [])


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class WithAClip(unittest.TestCase):
    """save and carried on a generated clip."""

    def setUp(self):
        # A fresh folder holding a copy of a generated clip.
        self.folder = Path(tempfile.mkdtemp(prefix='display-clip-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = self.folder / 'Clip.mkv'
        shutil.copy(fx.shared()['25-mkv'][0], self.path)
        self.tools = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE}
        self.target = self.folder / reader.manifest_name(self.path.name)

    # Scenario: save makes the entry when there is none, writes the runs, keeps other sources on a second save, and the original
    # media file is never changed.
    def test_save_and_merge(self):
        before = self.path.read_bytes()
        size = ds.stored_size(ds._probe(self.path, self.tools))
        self.assertIsNotNone(size)
        first = run(0, 1_000_000_000, crop=(0, 10, 0, 10))
        ds.save(self.path, [first], {'detected'}, self.tools)
        signal = dict(run(0, 2_000_000_000, 'mkv-pixelcrop', crop=(0, 4, 0, 4)), confirmed=False, confidence=100)
        ds.save(self.path, [signal], {'mkv-pixelcrop'}, self.tools)
        import meedyameta_sidecar
        identity = meedyameta_sidecar.identity_of(self.path, ds._probe(self.path, self.tools))
        record = ds.existing_record(self.path, identity)
        self.assertEqual(sorted(r['source'] for r in record['runs']), ['detected', 'mkv-pixelcrop'])
        self.assertEqual(record['stored'], {'width': size[0], 'height': size[1]})
        self.assertEqual(before, self.path.read_bytes())

    # Scenario: a saved section is carried whole for a remux, shifted for a trim, and not for another picture size.
    def test_carried(self):
        ds.save(self.path, [run(0, 1_000_000_000, crop=(0, 10, 0, 10))], {'detected'}, self.tools)
        movie = ds._probe(self.path, self.tools)
        whole = ds.carried(self.path, movie)
        self.assertEqual(len(whole['runs']), 1)
        trimmed = ds.carried(self.path, movie, 400_000_000, 300_000_000)
        self.assertEqual((trimmed['runs'][0]['start'], trimmed['runs'][0]['end']), (0, 300_000_000))
        self.assertIsNone(ds.carried(self.path, movie, 2_000_000_000, None))
        self.assertIsNone(ds.carried(self.path, movie, output_size=(10, 10)))

    # Scenario: a section the writer cannot read stays as it is when a save is asked for.
    def test_save_keeps_an_unreadable_section(self):
        ds.save(self.path, [run(0, 1_000_000_000, crop=(0, 10, 0, 10))], {'detected'}, self.tools)
        document = json.loads(self.target.read_text(encoding='utf-8'))
        document['entries'][0]['extensions'][reader.DISPLAY_EXTENSION]['version'] = 2
        self.target.write_text(json.dumps(document), encoding='utf-8')
        before = self.target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            ds.save(self.path, [run(0, 5, crop=(0, 10, 0, 10))], {'detected'}, self.tools)
        self.assertEqual(caught.exception.reason, 'display-kept')
        self.assertEqual(before, self.target.read_bytes())


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class CarriedIntoTheOutputsEntry(unittest.TestCase):
    """The sidecar plan puts the source's section into the output's entry when the picture matches."""

    def setUp(self):
        # A fresh folder holding a source and its copy standing in for the output.
        self.folder = Path(tempfile.mkdtemp(prefix='display-carry-'))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.source = self.folder / 'Source.mkv'
        shutil.copy(fx.shared()['25-mkv'][0], self.source)
        self.output = self.folder / 'Output.mkv'
        shutil.copy(self.source, self.output)
        self.tools = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE}

    def finish(self, record):
        """Write the output's entry through a plan that carries `record`; returns the plan's sentence."""
        import meedyameta_sidecar
        # A plan the way the remux makes it.
        plan = meedyameta_sidecar.prepare(self.source, '.mkv', None, 'always', self.tools)
        self.addCleanup(plan.close)
        plan.display = record
        # The probe the plan expects.
        return plan.finish(self.output, lambda target: ds._probe(target, self.tools), self.tools)

    # Scenario: the output's entry gets the section when the picture size matches, and does not when it differs.
    def test_carried_when_the_picture_matches(self):
        import meedyameta_sidecar
        size = ds.stored_size(ds._probe(self.output, self.tools))
        record = ds.make(1, size, [run(0, 1_000_000_000, crop=(0, 10, 0, 10))])
        sentence = self.finish(record)
        self.assertIn('black-bar notes', sentence)
        identity = meedyameta_sidecar.identity_of(self.output, ds._probe(self.output, self.tools))
        self.assertEqual(ds.existing_record(self.output, identity), record)
        # Another picture size: nothing is carried.
        other = Path(self.folder / 'Other.mkv')
        shutil.copy(self.source, other)
        self.output = other
        sentence = self.finish(ds.make(1, (size[0] + 2, size[1]), [run(0, 10, crop=(0, 10, 0, 10))]))
        self.assertNotIn('black-bar notes', sentence)
        identity = meedyameta_sidecar.identity_of(other, ds._probe(other, self.tools))
        self.assertIsNone(ds.existing_record(other, identity))

    # Scenario (#620): under mode 'needed' an output that needs nothing else kept still gets a plan when the source has notes to carry,
    # and none when it has no notes; the job passes the flag from the carried record.
    def test_needed_mode_counts_notes_as_a_reason(self):
        import meedyameta_sidecar
        self.assertIsNone(meedyameta_sidecar.prepare(self.source, '.mkv', None, 'needed', self.tools))
        plan = meedyameta_sidecar.prepare(self.source, '.mkv', None, 'needed', self.tools, has_display=True)
        self.assertIsNotNone(plan)
        plan.close()
        self.assertIn('has_display=bool(carried_notes)', (Path(__file__).resolve().parents[1] / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8'))


class ABrokenSectionNeverBreaksTheFile(unittest.TestCase):
    """A display section that breaks its own limits is kept as it is and never makes the rest of the file unreadable (spec 13.1, D-253)."""

    # Scenario: five mutations of the shared vector. Each file still opens, its items are fine, the section is byte-for-value as written,
    # display_section treats it as unusable or partly usable, and a later write of another key succeeds and keeps the section.
    def test_mutated_sections_leave_the_file_readable(self):
        def v2_confidence(r): r.update(version=2); r['runs'][0]['confidence'] = 1000
        def v1_confidence(r): r['runs'][0]['confidence'] = 101
        def long_source(r): r['runs'][0]['source'] = 'x' * 65
        def v2_runs_object(r): r.update(version=2, runs={'a': 1})
        def v2_stored_list(r): r.update(version=2, stored=[1920, 1080])
        for name, edit in (('v2 confidence 1000', v2_confidence), ('v1 confidence 101', v1_confidence), ('65-character source', long_source),
                           ('v2 runs as an object', v2_runs_object), ('v2 stored as a list', v2_stored_list)):
            with self.subTest(name):
                folder = Path(tempfile.mkdtemp(prefix='display-mutate-'))
                self.addCleanup(shutil.rmtree, folder, True)
                document = json.loads(VECTOR.read_text(encoding='utf-8'))
                section = document['entries'][0]['extensions'][reader.DISPLAY_EXTENSION]
                edit(section)
                identity = document['entries'][0]['media']
                target = folder / reader.manifest_name(identity['fileName'])
                target.write_text(json.dumps(document), encoding='utf-8')
                # The file opens and has no bad item.
                with reader.open_manifest(target) as manifest:
                    self.assertIsNone(manifest.read_only)
                    self.assertEqual(manifest.item_report(), [])
                    self.assertEqual(manifest.entries[0]['extensions'][reader.DISPLAY_EXTENSION], section)
                # The section is not used (or its bad run is), and is never replaced by a writer.
                self.assertEqual(ds.parse(section, SIZE)[0] if not ds.can_replace(section) else [], [])
                # Another key can still be written, and the section stays exactly as it was.
                writer.set_analysis_block(folder, identity['fileName'], identity, 'QUJD')
                with reader.open_manifest(target) as after:
                    extensions = after.entries[0]['extensions']
                    self.assertEqual(extensions[reader.DISPLAY_EXTENSION], section)
                    self.assertEqual(extensions[reader.ANALYSIS_EXTENSION]['block'], 'QUJD')
                # A display write is refused only when the section cannot be read, and then changes nothing.
                if not ds.can_replace(section):
                    before = target.read_bytes()
                    with self.assertRaises(writer.WriteRefused) as caught:
                        writer.set_display_section(folder, identity['fileName'], identity, good_record(), can_replace=ds.can_replace)
                    self.assertEqual(caught.exception.reason, 'display-kept')
                    self.assertEqual(before, target.read_bytes())


class TheSharedVector(unittest.TestCase):
    # Scenario: the shared valid vector is read by the strict reader and holds the section under its key.
    def test_the_file_reader_accepts_the_vector(self):
        with reader.open_manifest(VECTOR) as manifest:
            self.assertIsNone(manifest.read_only)
            self.assertEqual(manifest.item_report(), [])
            record = manifest.entries[0]['extensions'][reader.DISPLAY_EXTENSION]
        self.assertEqual(ds.parse(record, SIZE)[1], [])


if __name__ == '__main__':
    unittest.main()
