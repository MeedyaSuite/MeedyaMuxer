# The chapter-analysis summary kept in the .meedyameta file (#539, D-348, D-386, D-388, D-389): the app's side only.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""These tests use a STAND-IN for the bundled helper (tests/stand_in_analysis_block.py, which fakes the helper's command-line
contract); nothing of MeedyaSuite-core is pinned here and the real helper and its key are not used. The stand-in is looked up through
the same tool-list entry the app uses (`tools['analysis_block']`, read by `chapter_summary.helper_path`).

HOME and TMPDIR must be scratch folders when this runs. Most tests need FFmpeg and FFprobe."""
# base64 makes a hand-built block for the 'newer block' test.
import base64
# copy.deepcopy keeps a before-picture of a manifest.
import copy
# json reads and writes manifests in the tests.
import json
# os gives the environment switches of the stand-in.
import os
# Path builds the scratch paths.
from pathlib import Path
# shutil copies clips so the .meedyameta file lands in a scratch folder.
import shutil
# sys edits the import path.
import sys
# tempfile makes the scratch folders.
import tempfile
# unittest is the framework.
import unittest
# unittest.mock patches the helper's calls for the floors test.
from unittest import mock
# zlib makes a stand-in block of a newer version.
import zlib

# Repository root, source and tests folders on the import path.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import chapter_signals as signals
import chapter_suggest as suggest
import chapter_summary as summary
import meedyameta as reader
import meedyameta_write as writer
import chapter_suggest_fixtures as fx

# The stand-in helper, marked clearly: it is a test double and never ships in the app.
STAND_IN = str(ROOT / 'tests' / 'stand_in_analysis_block.py')
# The tool list of the worker, with the stand-in in the helper's place.
TOOLS = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE, 'analysis_block': STAND_IN}
# The same list for a build that has no helper.
NO_HELPER = {'ffmpeg': fx.FFMPEG, 'ffprobe': fx.FFPROBE}


class Scratch(unittest.TestCase):
    """A scratch folder per test, with helpers to copy a clip into it and to analyse it."""

    def setUp(self):
        # A fresh folder, removed afterwards.
        self.folder = Path(tempfile.mkdtemp(prefix='summary-test-'))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def clip(self, name, to=None):
        """A copy of a shared generated clip inside the scratch folder (so the .meedyameta file is written there)."""
        # The shared clip.
        source = fx.shared()[name][0]
        # Where the copy goes.
        target = self.folder / (to or source.name)
        # Make the folder.
        target.parent.mkdir(parents=True, exist_ok=True)
        # The copy.
        shutil.copy(source, target)
        # Its path.
        return target

    def run_analyse(self, path, cache, tools=TOOLS, **job):
        """Analyse a file with a cache folder name inside the scratch folder."""
        # The job.
        return signals.analyse(dict({'source': str(path), 'cache': str(self.folder / cache)}, **job), tools, progress=False)

    def sidecar(self, path):
        """The manifest path beside a media file."""
        # Spec 4.1 name.
        return Path(path).parent / reader.manifest_name(Path(path).name)

    def rows(self, cache, key, settings=None):
        """The suggestions from a stored analysis."""
        # The job the sheet sends.
        return suggest.suggest_job({'cache': str(self.folder / cache), 'key': key, 'settings': dict({'edgeSeconds': 0}, **(settings or {}))})


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class RoundTrip(Scratch):
    # Scenario: for every kind of generated clip, scan it once with the switch on, then answer from the summary in a new cache folder.
    # The suggestions at the default settings must be exactly those of the full store. Failure means the summary lost or changed
    # something the rules use (cuts, flashes, black runs, silences, picture times of 23.976 and 29.97 clips, sound-only files).
    def test_the_suggestions_from_the_summary_equal_those_from_the_full_store(self):
        # Every clip kind: both containers, odd frame rates and sound only.
        for name in ('25-mkv', '25-mp4', '23.976-mkv', '29.97-mp4', 'sound-flac', 'sound-mp3', 'sound-aac'):
            with self.subTest(name):
                # A private copy.
                path = self.clip(name, f'{name}/clip' + Path(fx.shared()[name][0]).suffix)
                # The full scan, keeping a summary.
                first = self.run_analyse(path, f'full-{name}', keepSummary=True)
                # It scanned and kept one.
                self.assertFalse(first['cached'], name)
                self.assertTrue(any(line.startswith('kept a summary (') for line in first['summaryLog']), first['summaryLog'])
                # The second run, another cache folder, reading the summary.
                second = self.run_analyse(path, f'from-summary-{name}', readSummary=True)
                # No scan was needed.
                self.assertTrue(second['cached'], second['summaryLog'])
                self.assertIn(summary.LINE_USED, second['summaryLog'])
                # The same file, the same key.
                self.assertEqual(first['key'], second['key'])
                # The same summary of facts.
                self.assertEqual(first['summary'], second['summary'])
                # The suggestions are identical at the defaults (the whole reply, rows and counts).
                self.assertEqual(self.rows(f'full-{name}', first['key']), self.rows(f'from-summary-{name}', second['key']), name)
                # And at other settings that lie inside the floors.
                inside = {'sensitivity': 0.2, 'silenceDb': -40, 'blackSeconds': 0.2, 'silenceSeconds': 1.0, 'flashDistance': 30}
                self.assertEqual(self.rows(f'full-{name}', first['key'], inside), self.rows(f'from-summary-{name}', second['key'], inside), name)

    # Scenario: the flash in the generated clips (one white picture) is found from the stored flash distance when the picture
    # signatures are missing. Failure means a flash would be suggested as a cut after a rebuild.
    def test_a_flash_is_still_set_aside_from_the_stored_distance(self):
        # Copy and scan.
        path = self.clip('25-mkv')
        first = self.run_analyse(path, 'a', keepSummary=True)
        second = self.run_analyse(path, 'b', readSummary=True)
        # The rebuilt store has no signatures and keeps flash distances.
        found = signals.load(str(self.folder / 'b'), second['key'])
        self.assertEqual(found.signature, b'')
        self.assertTrue(found.header['flash'])
        # Both stores see the same number of flashes.
        full = signals.load(str(self.folder / 'a'), first['key'])
        self.assertEqual(suggest.scene_candidates(full, suggest.settings_from({}))[1], suggest.scene_candidates(found, suggest.settings_from({}))[1])
        self.assertGreaterEqual(suggest.scene_candidates(found, suggest.settings_from({}))[1], 1)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class WhenItIsUsed(Scratch):
    # Scenario: with the switch off nothing is written beside the media, whatever else happens.
    def test_nothing_is_written_when_the_switch_is_off(self):
        # A scan with no keepSummary, and one that says False.
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a')
        self.run_analyse(path, 'b', keepSummary=False, readSummary=True)
        # No .meedyameta file.
        self.assertFalse(self.sidecar(path).exists())

    # Scenario: turning the switch off never removes a block: a scan with the switch off leaves the stored block as it was.
    def test_turning_the_switch_off_does_not_remove_a_block(self):
        # Keep one.
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        before = self.sidecar(path).read_bytes()
        # Scan again with the switch off, in another cache.
        self.run_analyse(path, 'b')
        # The file is byte for byte as it was.
        self.assertEqual(before, self.sidecar(path).read_bytes())

    # Scenario: a copied file (a new folder and a new name, so a new modified time) finds its analysis in the local cache from the
    # new path. Failure means the cache is still keyed by the path (D-348).
    def test_a_copied_file_hits_the_cache_from_a_new_path(self):
        # Scan the original.
        path = self.clip('25-mkv')
        first = self.run_analyse(path, 'shared-cache')
        # A copy elsewhere under another name (shutil.copyfile does not keep the modified time).
        other = self.folder / 'elsewhere' / 'renamed.mkv'
        other.parent.mkdir()
        shutil.copyfile(path, other)
        # The same cache folder answers without reading.
        second = self.run_analyse(other, 'shared-cache')
        self.assertTrue(second['cached'])
        self.assertEqual(first['key'], second['key'])

    # Scenario: an edit that changes the size gives another key. Failure means a changed file would be answered from old results.
    def test_a_changed_file_has_another_key(self):
        # Scan, then append a byte.
        path = self.clip('25-mkv')
        first = self.run_analyse(path, 'a')
        with open(path, 'ab') as out:
            out.write(b'\0')
        second = self.run_analyse(path, 'a')
        self.assertNotEqual(first['key'], second['key'])
        self.assertFalse(second['cached'])

    # Scenario: settings outside the floors (a lower sensitivity than the summary kept) scan again and say why; settings inside the
    # floors do not. Failure means a summary would silently answer something it did not keep.
    def test_settings_outside_the_floors_trigger_a_rescan(self):
        # Keep a summary (floors start at sensitivity 0.15 and silence level -30 dB).
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        # A lower sensitivity: scanned again, with the reason in the log.
        low = self.run_analyse(path, 'b', readSummary=True, settings={'sensitivity': 0.1})
        self.assertFalse(low['cached'])
        self.assertIn('summary does not cover sensitivity below 0.15; scanned again', low['summaryLog'])
        # A louder silence level than the floor.
        loud = self.run_analyse(path, 'c', readSummary=True, settings={'silenceDb': -20})
        self.assertFalse(loud['cached'])
        self.assertTrue(any('silence level above -30 dB' in line for line in loud['summaryLog']), loud['summaryLog'])
        # Inside the floors: no scan.
        fine = self.run_analyse(path, 'd', readSummary=True, settings={'sensitivity': 0.2, 'silenceDb': -35})
        self.assertTrue(fine['cached'])

    # Scenario: a store made from a summary is found again in the local cache, but only when it still covers the settings; a lower
    # sensitivity is not answered from it. Failure means the local cache would hide the floors.
    def test_a_rebuilt_store_in_the_cache_does_not_answer_settings_outside_its_floors(self):
        # Make a rebuilt store in cache b.
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        self.run_analyse(path, 'b', readSummary=True)
        # The same cache, a lower sensitivity, no reading allowed: it is scanned, not answered from the rebuilt store.
        again = self.run_analyse(path, 'b', settings={'sensitivity': 0.1})
        self.assertFalse(again['cached'])

    # Scenario: the suggestion note tells the person when sliders moved outside what a rebuilt store covers.
    def test_the_suggestions_say_when_the_summary_does_not_cover_the_settings(self):
        # A rebuilt store.
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        second = self.run_analyse(path, 'b', readSummary=True)
        # Inside: no note about the summary.
        inside = self.rows('b', second['key'])
        self.assertFalse(any('.meedyameta' in note for note in inside['notes']))
        # Outside: a note that names the floor and what to do.
        outside = self.rows('b', second['key'], {'sensitivity': 0.05})
        self.assertTrue(any('does not cover sensitivity below 0.15' in note and 'Analyse Again' in note for note in outside['notes']), outside['notes'])

    # Scenario: a range request (not the whole file) never uses or writes the summary.
    def test_a_range_request_does_not_use_or_keep_a_summary(self):
        # A range of the file, both switches on.
        path = self.clip('25-mkv')
        reply = self.run_analyse(path, 'a', keepSummary=True, readSummary=True, startNs=1_000_000_000, endNs=5_000_000_000)
        self.assertFalse(reply['cached'])
        self.assertEqual(reply['summaryLog'], [])
        self.assertFalse(self.sidecar(path).exists())

    # Scenario: a block for another version of the file is ignored. The file changes (same name, new bytes); the old entry is stale, so
    # the new scan is a real scan, and the new summary goes in a NEW entry while the stale one stays untouched.
    def test_a_block_for_another_version_of_the_file_is_ignored_and_kept(self):
        # Keep a summary for the first version.
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        with reader.open_manifest(self.sidecar(path)) as manifest:
            old_entry = copy.deepcopy(manifest.entries[0])
        # Change the file (new size and fingerprint).
        with open(path, 'ab') as out:
            out.write(b'\0' * 100)
        # Reading finds a stale entry and uses nothing.
        second = self.run_analyse(path, 'b', readSummary=True)
        self.assertFalse(second['cached'])
        # Keeping adds an entry for the new bytes.
        third = self.run_analyse(path, 'c', keepSummary=True)
        self.assertTrue(any(line.startswith('kept a summary') for line in third['summaryLog']), third['summaryLog'])
        with reader.open_manifest(self.sidecar(path)) as manifest:
            # Two entries; the old one is exactly as it was.
            self.assertEqual(len(manifest.entries), 2)
            self.assertIn(old_entry, manifest.entries)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class TheWriter(Scratch):
    """set_analysis_block changes only the one key."""

    def make_manifest(self):
        """A manifest with two entries (the clip and another file), an unknown member and another app's extension in the clip's entry."""
        # The clip and its identity.
        path = self.clip('25-mkv')
        identity = summary.identity_for(path, path.stat().st_size, None, signals.file_facts(path)[1])
        # Another file's entry, written first.
        other = writer.make_identity('Other.mkv', 'matroska', 1234, None, 'b' * 64)
        writer.write_entry(self.folder, path.name, other, {'tags': []}, extension={'version': 1})
        # This file's entry.
        writer.write_entry(self.folder, path.name, identity, {'tags': []}, extension={'version': 1})
        # Add an unknown member and another app's extension to this file's entry, by editing the text.
        target = self.sidecar(path)
        document = json.loads(target.read_text(encoding='utf-8'))
        mine = next(e for e in document['entries'] if e['media']['fileName'] == path.name)
        mine['futureMember'] = {'kept': [1, 2, 3]}
        mine['extensions']['com.example.other'] = {'version': 3, 'note': 'not ours'}
        target.write_text(json.dumps(document, indent=2), encoding='utf-8')
        # Everything about the file.
        return path, identity

    # Scenario: the block goes in; every other entry is copied byte for byte, and inside this entry every other member and extension is
    # kept in its place. Failure means the writer changed something it does not own (spec 6.4, 13.1).
    def test_the_writer_changes_only_the_block_key(self):
        path, identity = self.make_manifest()
        target = self.sidecar(path)
        # The bytes of the other entry before.
        with reader.open_manifest(target) as before:
            other_span = next(span for entry, span in zip(before.entries, before.entry_spans) if entry['media']['fileName'] == 'Other.mkv')
            other_before = target.read_bytes()[other_span[0]:other_span[1]]
            mine_before = copy.deepcopy(next(e for e in before.entries if e['media']['fileName'] == path.name))
        # Put the block in.
        result = writer.set_analysis_block(self.folder, path.name, identity, 'U1RBTkRJTg==')
        self.assertEqual(result.action, 'updated')
        data = target.read_bytes()
        # The other entry's bytes are in the new file exactly as they were.
        self.assertIn(other_before, data)
        # This entry: the same except for the one new extension key.
        with reader.open_manifest(target) as after:
            mine_after = next(e for e in after.entries if e['media']['fileName'] == path.name)
            self.assertEqual(len(after.entries), 2)
        added = mine_after['extensions'].pop(reader.ANALYSIS_EXTENSION)
        self.assertEqual(added, {'version': 1, 'block': 'U1RBTkRJTg=='})
        self.assertEqual(mine_after, mine_before)
        # The members stay in their order, the other extension is untouched.
        self.assertEqual(list(mine_after), list(mine_before))
        self.assertEqual(mine_after['extensions']['com.example.other'], {'version': 3, 'note': 'not ours'})
        self.assertEqual(mine_after['futureMember'], {'kept': [1, 2, 3]})
        # The reader hands the block back.
        with reader.open_manifest(target) as again:
            self.assertEqual(again.analysis_block(identity), {'state': 'found', 'block': 'U1RBTkRJTg==', 'version': 1})
        # No temporary file stays behind.
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith('.part')], [])

    # Scenario: a read-only manifest (a newer major version) is refused and not touched.
    def test_a_read_only_manifest_is_refused(self):
        path, identity = self.make_manifest()
        target = self.sidecar(path)
        # Make it a newer major version.
        document = json.loads(target.read_text(encoding='utf-8'))
        document['schemaVersion'] = '2.0'
        target.write_text(json.dumps(document), encoding='utf-8')
        before = target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_analysis_block(self.folder, path.name, identity, 'AAAA')
        self.assertEqual(caught.exception.reason, 'newer-major')
        self.assertEqual(before, target.read_bytes())

    # Scenario: two entries that both claim the file: refused, not touched.
    def test_two_entries_for_the_file_are_refused(self):
        path, identity = self.make_manifest()
        target = self.sidecar(path)
        # Duplicate this file's entry under another entry id.
        document = json.loads(target.read_text(encoding='utf-8'))
        mine = next(e for e in document['entries'] if e['media']['fileName'] == path.name)
        twin = copy.deepcopy(mine)
        twin['entryId'] = 'c' * 32
        document['entries'].append(twin)
        target.write_text(json.dumps(document), encoding='utf-8')
        before = target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_analysis_block(self.folder, path.name, identity, 'AAAA')
        self.assertEqual(caught.exception.reason, 'entries-conflict')
        self.assertEqual(before, target.read_bytes())

    # Scenario: a block the caller says must stay (it cannot be read by this version) is never replaced.
    def test_a_block_that_must_stay_is_not_replaced(self):
        path, identity = self.make_manifest()
        writer.set_analysis_block(self.folder, path.name, identity, 'AAAA')
        target = self.sidecar(path)
        before = target.read_bytes()
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_analysis_block(self.folder, path.name, identity, 'BBBB', can_replace=lambda existing: False)
        self.assertEqual(caught.exception.reason, 'block-kept')
        self.assertEqual(before, target.read_bytes())
        # With permission it is replaced in place.
        writer.set_analysis_block(self.folder, path.name, identity, 'BBBB', can_replace=lambda existing: True)
        with reader.open_manifest(target) as after:
            self.assertEqual(after.analysis_block(identity)['block'], 'BBBB')

    # Scenario: with no manifest at all the writer refuses with 'no-entry' (the caller makes the entry the usual way).
    def test_no_manifest_means_no_entry(self):
        path = self.clip('25-mkv')
        identity = summary.identity_for(path, path.stat().st_size, None, signals.file_facts(path)[1])
        with self.assertRaises(writer.WriteRefused) as caught:
            writer.set_analysis_block(self.folder, path.name, identity, 'AAAA')
        self.assertEqual(caught.exception.reason, 'no-entry')


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class BlocksThisVersionCannotRead(Scratch):
    def newer_block(self, version=2, key=1):
        """A stand-in block whose version or key byte this stand-in refuses."""
        # Prefix, version byte, key byte, then compressed JSON.
        return base64.b64encode(b'STANDIN' + bytes([version, key]) + zlib.compress(b'{}')).decode()

    # Scenario: a newer or other-key block already in the entry is left exactly as it is, by a scan with the switch on and by a read.
    def test_a_newer_block_is_left_untouched(self):
        for label, block in (('newer version', self.newer_block(2, 1)), ('other key', self.newer_block(1, 9))):
            with self.subTest(label):
                # A fresh file and entry each time.
                path = self.clip('25-mkv', f'{label.replace(" ", "-")}/clip.mkv')
                self.run_analyse(path, f'a-{label}', keepSummary=True)
                # Put the unreadable block in place of ours.
                target = self.sidecar(path)
                document = json.loads(target.read_text(encoding='utf-8'))
                document['entries'][0]['extensions'][reader.ANALYSIS_EXTENSION] = {'version': 1, 'block': block}
                target.write_text(json.dumps(document, indent=2), encoding='utf-8')
                before = target.read_bytes()
                # A read: not used, said so.
                read = self.run_analyse(path, f'b-{label}', readSummary=True)
                self.assertFalse(read['cached'])
                self.assertIn(summary.LINE_LEFT, read['summaryLog'])
                # A scan with the switch on: not replaced, said so.
                kept = self.run_analyse(path, f'c-{label}', keepSummary=True)
                self.assertIn(summary.LINE_LEFT, kept['summaryLog'])
                # The file is byte for byte as it was.
                self.assertEqual(before, target.read_bytes())

    # Scenario: an extension record of a version this version does not know (a newer minor of the format) is reported unreadable and untouched.
    def test_an_extension_record_of_an_unknown_version_is_left_alone(self):
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        target = self.sidecar(path)
        document = json.loads(target.read_text(encoding='utf-8'))
        document['entries'][0]['extensions'][reader.ANALYSIS_EXTENSION] = {'version': 2, 'block': 'AAAA', 'future': True}
        target.write_text(json.dumps(document), encoding='utf-8')
        before = target.read_bytes()
        scan = self.run_analyse(path, 'b', keepSummary=True, readSummary=True)
        self.assertIn(summary.LINE_LEFT, scan['summaryLog'])
        self.assertEqual(before, target.read_bytes())

    # Scenario: a damaged block (the helper refuses it) is left as it is and the file is scanned.
    def test_a_damaged_block_is_left_as_it_is(self):
        path = self.clip('25-mkv')
        self.run_analyse(path, 'a', keepSummary=True)
        target = self.sidecar(path)
        document = json.loads(target.read_text(encoding='utf-8'))
        document['entries'][0]['extensions'][reader.ANALYSIS_EXTENSION] = {'version': 1, 'block': 'bm90IGEgYmxvY2s='}
        target.write_text(json.dumps(document), encoding='utf-8')
        before = target.read_bytes()
        reply = self.run_analyse(path, 'b', keepSummary=True, readSummary=True)
        self.assertFalse(reply['cached'])
        self.assertIn(summary.LINE_LEFT, reply['summaryLog'])
        self.assertEqual(before, target.read_bytes())


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class TheHelper(Scratch):
    # Scenario: a build without the helper: the feature is off, nothing is read or written, and the Run Log says so plainly.
    def test_without_the_helper_the_feature_is_off_with_a_clear_line(self):
        path = self.clip('25-mkv')
        reply = self.run_analyse(path, 'a', tools=NO_HELPER, keepSummary=True, readSummary=True)
        self.assertEqual(reply['summaryLog'], [summary.LINE_NO_HELPER])
        self.assertFalse(self.sidecar(path).exists())
        # The analysis itself is fine.
        self.assertGreater(reply['summary']['pictures'], 0)
        # With the switches off there is no line at all.
        quiet = self.run_analyse(path, 'b', tools=NO_HELPER)
        self.assertEqual(quiet['summaryLog'], [])

    # Scenario: the lookup: a missing, non-runnable or absent entry is no helper.
    def test_the_lookup_accepts_only_a_runnable_file(self):
        self.assertEqual(summary.helper_path(TOOLS), STAND_IN)
        self.assertIsNone(summary.helper_path(NO_HELPER))
        self.assertIsNone(summary.helper_path({'analysis_block': str(self.folder / 'missing')}))
        plain = self.folder / 'plain'
        plain.write_text('x')
        self.assertIsNone(summary.helper_path({'analysis_block': str(plain)}))
        self.assertIsNone(summary.helper_path(None))

    # Scenario: a helper that breaks (exit code 1) stops the summary quietly; the analysis still works and nothing is written.
    def test_a_broken_helper_keeps_nothing_and_does_not_stop_the_analysis(self):
        path = self.clip('25-mkv')
        with mock.patch.dict(os.environ, {'STAND_IN_FAIL': '1'}):
            reply = self.run_analyse(path, 'a', keepSummary=True, readSummary=True)
        self.assertGreater(reply['summary']['pictures'], 0)
        self.assertFalse(self.sidecar(path).exists())
        self.assertTrue(any(line.startswith('no summary was kept') for line in reply['summaryLog']), reply['summaryLog'])

    # Scenario: when even the highest floors give a block that is too large, no summary is kept and the line says why.
    def test_a_summary_that_never_fits_is_skipped_with_a_line(self):
        path = self.clip('25-mkv')
        with mock.patch.dict(os.environ, {'STAND_IN_LIMIT': '10'}):
            reply = self.run_analyse(path, 'a', keepSummary=True)
        self.assertEqual(reply['summaryLog'], [summary.LINE_TOO_BIG])
        self.assertFalse(self.sidecar(path).exists())

    # Scenario: a block that is too large is retried at the next floors, in order (scene 0.15, 0.25, 0.35; silence -30, -40, -50 dB).
    def test_the_floors_are_raised_step_by_step_until_it_fits(self):
        path = self.clip('25-mkv')
        seen = []
        real = summary.encode

        def fake(helper, payload):
            # Remember the floors; refuse the first two as too large.
            seen.append((payload['floors']['scene'], payload['floors']['silenceDb']))
            return (None, 'too-large') if len(seen) < 3 else real(helper, payload)
        with mock.patch.object(summary, 'encode', fake):
            reply = self.run_analyse(path, 'a', keepSummary=True)
        self.assertEqual(seen, [(15, -30), (25, -40), (35, -50)])
        self.assertTrue(any(line.startswith('kept a summary') for line in reply['summaryLog']))
        # The kept summary says it covers sensitivity from 0.35 only, so a default 0.40 is covered and 0.30 is not.
        again = self.run_analyse(path, 'b', readSummary=True, settings={'sensitivity': 0.3})
        self.assertFalse(again['cached'])
        self.assertTrue(any('sensitivity below 0.35' in line for line in again['summaryLog']), again['summaryLog'])


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class Privacy(Scratch):
    # Scenario: the payload holds numbers only. The one text is the fingerprint (64 hexadecimal digits); no path, file name, folder
    # name, language, tag or tool version text is in it, in the payload or in the block made from it (D-272, spec 20).
    def test_the_payload_holds_no_free_text(self):
        # A clip in a folder with a distinctive name, with a language tag and a title that must not leak.
        path = self.clip('25-mkv', 'Secret Folder Name/Secret File Title.mkv')
        reply = self.run_analyse(path, 'a', keepSummary=True)
        # Open the block that was kept, through the helper.
        with reader.open_manifest(self.sidecar(path)) as manifest:
            found = manifest.analysis_block(summary.identity_for(path, path.stat().st_size, self.duration(path), signals.file_facts(path)[1]))
        self.assertEqual(found['state'], 'found', found)
        payload, reason = summary.decode(STAND_IN, found['block'])
        self.assertIsNone(reason)
        # Every string in the payload.
        strings = []

        def walk(value):
            # Collect strings (keys and values), going into lists and objects.
            if isinstance(value, str):
                strings.append(value)
            elif isinstance(value, dict):
                for key, item in value.items():
                    walk(key)
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
            else:
                # Only whole numbers or none.
                self.assertTrue(value is None or (isinstance(value, int) and not isinstance(value, bool)), repr(value))
        walk(payload)
        # The only value that is text is the fingerprint; every other string is one of the fixed key names.
        values = [text for text in strings if len(text) == 64 and all(c in '0123456789abcdef' for c in text)]
        self.assertEqual(values, [payload['fp']])
        names = {'v', 'analyser', 'ffmpeg', 'bytes', 'fp', 'duration', 'mtime', 'video', 'sound', 'sounds', 'frameNs', 'rate', 'bins',
                 'floors', 'grid', 'scene', 'black', 'quiet', 'scene', 'blackPercent', 'blackMs', 'silenceMs', 'silenceDb', 'n', 't0',
                 'num', 'den', 'exc', 'deltas', 'first', 'levels', 'bin'}
        self.assertEqual({text for text in strings if text not in values} - names, set())
        # The whole payload and the block text name no path, file name, language or tool version.
        text = json.dumps(payload) + found['block']
        for word in ('Secret', 'mkv', str(self.folder), 'eng', 'ffmpeg version', 'Lavf', 'matroska'):
            self.assertNotIn(word, text.replace('"ffmpeg":', ''), word)
        # The manifest's own entry carries the file name (that is the format's job), but the block does not.
        self.assertEqual(reply['summaryLog'][-1].split(' (')[0], 'kept a summary')

    def duration(self, path):
        """The duration in nanoseconds as the analysis states it."""
        import chapter_files
        return chapter_files.probe_summary(str(path), TOOLS)['duration']


class PureParts(unittest.TestCase):
    # Scenario: the picture-time grid describes regular times by a formula and lists the exceptions; an irregular file gets gaps.
    def test_the_grid_round_trips_regular_and_irregular_times(self):
        # 24000/1001 rounded to whole nanoseconds, with a start offset.
        regular = [7 + (2 * i * 1001 * 10 ** 9 + 24000) // 48000 for i in range(2000)]
        grid = summary._grid(regular)
        self.assertEqual(summary._times_from_grid(grid), regular)
        self.assertLess(len(grid['exc']), 40)
        # A few pictures off the grid.
        bumpy = list(regular)
        bumpy[500] += 3
        bumpy[1500] -= 2
        self.assertEqual(summary._times_from_grid(summary._grid(bumpy)), bumpy)
        # Very irregular times fall back to the gaps.
        wild = [0]
        for i in range(1, 300):
            wild.append(wild[-1] + 1000 + (i * i) % 977)
        grid = summary._grid(wild)
        self.assertIn('deltas', grid)
        self.assertEqual(summary._times_from_grid(grid), wild)
        # Empty and single.
        self.assertEqual(summary._times_from_grid(summary._grid([])), [])
        self.assertEqual(summary._times_from_grid(summary._grid([42])), [42])

    # Scenario: a hostile payload (bad numbers, wrong lengths, times that do not rise) is refused, never used (D-257).
    def test_a_hostile_payload_is_refused(self):
        good = {'n': 3, 't0': 0, 'num': 40, 'den': 1, 'exc': []}
        self.assertEqual(summary._times_from_grid(good), [0, 40, 80])
        for bad in ({'n': -1, 't0': 0, 'num': 1, 'den': 1, 'exc': []}, {'n': 3, 't0': 0, 'num': 40, 'den': 0, 'exc': []},
                    {'n': 3, 't0': 0, 'num': 40, 'den': 1, 'exc': [1]}, {'n': 3, 't0': 0, 'num': 40, 'den': 1, 'exc': [1, -50]},
                    {'n': 3, 't0': 0, 'num': 40, 'den': 1, 'exc': [5, 1]}, {'n': 3, 't0': 0, 'num': 40, 'den': 1, 'exc': [2, 1, 1, 1]},
                    {'n': 3, 't0': 'x', 'num': 40, 'den': 1, 'exc': []}, {'n': 10 ** 9, 't0': 0, 'num': 1, 'den': 1, 'exc': []},
                    {'n': 3, 't0': 0, 'deltas': [5]}, {'n': 3, 't0': 0, 'deltas': [5, 0]}, {'n': True, 't0': 0, 'num': 1, 'den': 1, 'exc': []}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                summary._times_from_grid(bad)
        # A rebuild with a scene entry for picture 0, a score out of range or a run outside the pictures.
        base = {'grid': good, 'bins': 4, 'scene': [], 'black': [], 'quiet': [], 'floors': summary._floors(summary.STEPS[0])}
        summary.rebuild(base)
        for patch in ({'scene': [0, 5, -1]}, {'scene': [1, 70000, -1]}, {'scene': [1, 5]}, {'scene': [1, 5, 99999]},
                      {'black': [{'first': 2, 'black': [100, 100], 'bin': 0, 'levels': []}]},
                      {'black': [{'first': 0, 'black': [100], 'bin': 3, 'levels': [1, 2]}]},
                      {'black': [{'first': 0, 'black': [101], 'bin': 0, 'levels': []}]}, {'quiet': [[3, 1, 1]]},
                      {'quiet': [[0, 99999]]}, {'bins': -1}):
            with self.assertRaises((ValueError, KeyError, TypeError), msg=repr(patch)):
                summary.rebuild(dict(base, **patch))

    # Scenario: the coverage rules name what is not covered, and a store from a full scan (no floors) covers everything.
    def test_coverage(self):
        defaults = suggest.settings_from({})
        floors = summary._floors((0.15, -30))
        self.assertIsNone(summary.uncovered(floors, defaults))
        self.assertIsNone(summary.uncovered(None, dict(defaults, sensitivity=0.01)))
        self.assertEqual(summary.uncovered(floors, dict(defaults, sensitivity=0.1)), 'sensitivity below 0.15')
        self.assertIn('silence level above -30 dB', summary.uncovered(floors, dict(defaults, silenceDb=-20)))
        self.assertIn('black share below 90', summary.uncovered(floors, dict(defaults, blackPercent=80)))
        self.assertIn('black shorter than 0.1 seconds', summary.uncovered(floors, dict(defaults, blackSeconds=0.0)))
        self.assertIn('silence shorter than 0.5 seconds', summary.uncovered(floors, dict(defaults, silenceSeconds=0.1)))

    # Scenario: the FFmpeg major number is read from the first version line.
    def test_ffmpeg_major(self):
        self.assertEqual(summary.ffmpeg_major('ffmpeg version 7.1.1 Copyright (c) 2000-2025'), 7)
        self.assertEqual(summary.ffmpeg_major('ffmpeg version n6.0 Copyright'), 6)
        self.assertEqual(summary.ffmpeg_major('ffmpeg version N-117000-gabc Copyright'), 0)
        self.assertEqual(summary.ffmpeg_major(''), 0)

    # Scenario: the reader's analysis_block reports each state without opening the block.
    def test_analysis_block_states(self):
        identity = writer.make_identity('A.mkv', 'matroska', 10, None, 'a' * 64)
        folder = Path(tempfile.mkdtemp(prefix='summary-states-'))
        self.addCleanup(shutil.rmtree, folder, True)
        writer.write_entry(folder, 'A.mkv', identity, {'tags': []}, extension={'version': 1})
        target = folder / 'A.meedyameta'
        with reader.open_manifest(target) as manifest:
            self.assertEqual(manifest.analysis_block(identity)['state'], 'none')
            # An entry for another version of the same name is stale.
            self.assertEqual(manifest.analysis_block(writer.make_identity('A.mkv', 'matroska', 11, None, 'c' * 64))['state'], 'stale')
            # No entry at all.
            self.assertEqual(manifest.analysis_block(writer.make_identity('Z.mkv', 'matroska', 10, None, 'a' * 64))['state'], 'none')


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
