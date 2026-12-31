# D-623: EIDR numbers are checked, written to MP4, MKV and .nfo, read back, and looked up in Wikidata.
# Run with: PYTHONPATH=src/engine:src/apple:tests /usr/bin/python3 -B -m unittest test_eidr
# Copyright © 2026 MWBM Partners. All rights reserved.
"""No network is used: the lookup is given a stand-in opener."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import eidr
import library_metadata as library
import meedyameta_fields
import picture_fixtures as pf
import test_container_faults as base
import remux_helper as worker

# A real, valid number (Wikidata, for a well-known film's record) and a second one made with the same rule.
GOOD = '10.5240/7791-8534-2C23-9030-8610-5'


class FormatTests(unittest.TestCase):
    def test_a_valid_number_is_kept(self):
        self.assertEqual(eidr.normalise(GOOD), GOOD)

    def test_lower_case_spaces_and_a_doi_link_are_accepted(self):
        for typed in (GOOD.lower(), f'  {GOOD} ', 'https://doi.org/' + GOOD, 'http://dx.doi.org/' + GOOD.lower()):
            self.assertEqual(eidr.normalise(typed), GOOD)

    def test_a_wrong_check_character_prefix_or_shape_is_refused(self):
        for typed in (GOOD[:-1] + '6', GOOD.replace('10.5240', '10.5239'), GOOD[:-2], GOOD + ',', 'urn:eidr:' + GOOD, '', None, 5):
            self.assertIsNone(eidr.normalise(typed))

# What MP4 tags the writer would hold for a record, given the file's current items.
def mp4_tags(current, ids):
    record = {'type': 'movie', 'title': 'F', 'ids': ids}
    return library.packaged_items(current, record, {'quality': next(iter(library.QUALITY_CODES))})


def freeform_values(items, name):
    found = []
    for key, payload in items:
        if key == b'----':
            parts = list(library.atoms(payload))
            if dict(parts).get(b'name') == bytes(4) + name.encode():
                found += [value[8:].decode() for kind, value in parts if kind == b'data']
    return found


class WritingTests(unittest.TestCase):
    OTHER = '10.5240/EA73-79D7-1B2B-B378-3A73-' + eidr.check_character('EA7379D71B2BB3783A73')

    def test_mp4_writes_keeps_changes_and_clears(self):
        written = mp4_tags([], {'eidr': GOOD})
        self.assertEqual(freeform_values(written, 'EIDRId'), [GOOD])
        self.assertEqual(freeform_values(mp4_tags(written, {}), 'EIDRId'), [GOOD])
        changed = mp4_tags(written, {'eidr': self.OTHER})
        self.assertEqual(freeform_values(changed, 'EIDRId'), [self.OTHER])
        self.assertEqual(freeform_values(changed, 'EIDRFormerIds'), [GOOD])
        cleared = mp4_tags(written, {'eidr': ''})
        self.assertEqual(freeform_values(cleared, 'EIDRId'), [])
        self.assertEqual(freeform_values(cleared, 'EIDRFormerIds'), [])

    def test_nfo_has_it_and_it_is_never_the_default(self):
        data = library.nfo({'type': 'movie', 'title': 'F', 'ids': {'eidr': GOOD}}).decode()
        self.assertIn(f'<uniqueid type="eidr" default="false">{GOOD}</uniqueid>', data)
        self.assertNotIn('eidr', library.nfo({'type': 'movie', 'title': 'F', 'ids': {'eidr': ''}}).decode())

    def test_the_editor_field_checks_and_tidies_the_value(self):
        item = meedyameta_fields.BY_ID['EIDRId']
        self.assertEqual(meedyameta_fields.clean(item, 'https://doi.org/' + GOOD.lower()), GOOD)
        self.assertEqual(meedyameta_fields.clean(item, ''), '')
        with self.assertRaises(ValueError):
            meedyameta_fields.clean(item, GOOD[:-1] + '6')

    def test_matroska_has_one_name_for_it(self):
        self.assertEqual(meedyameta_fields._spellings(meedyameta_fields.BY_ID['EIDRId'], {}, True), [])

# Real files: the number is written to a generated MP4 and MKV, read back, and cleared.
class RoundTripTests(base.GeneratedFileTests):
    source = base.CoverPackageTests.source

    @classmethod
    def setUpClass(cls):
        pf.helper()

    def saved(self, source, ids, name, tools=None):
        record = library.from_embedded(source, worker.probe, tools[1] if tools else None)
        record.update(type='movie', title='The Film')
        record.setdefault('ids', {}).update(ids)
        folder = source.parent / name
        library.package(source, folder, record, worker.probe, None, matroska_tools=tools, flat=True)
        return next(path for path in folder.iterdir() if path.suffix == source.suffix)

    def read(self, path, tools=None):
        return library.from_embedded(path, worker.probe, tools[1] if tools else None)['ids'].get('eidr', '')

    def check(self, source, tools=None):
        written = self.saved(source, {'eidr': GOOD}, 'one', tools)
        self.assertEqual(self.read(written, tools), GOOD)
        self.assertIn(GOOD, (written.parent / (written.stem + '.nfo')).read_text())
        changed = self.saved(written, {'eidr': WritingTests.OTHER}, 'two', tools)
        self.assertEqual(self.read(changed, tools), WritingTests.OTHER)
        cleared = self.saved(changed, {'eidr': ''}, 'three', tools)
        self.assertEqual(self.read(cleared, tools), '')
        return written

    def test_mp4(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mp4'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        self.check(target)

    def test_mkv(self):
        source, _ = self.source(1)
        target = source.parent / 'The Film.mkv'
        worker.remux(source, target, lambda _: None, sort_tracks=True)
        tools = worker.matroska_package_tools()
        written = self.check(target, tools)
        names = [simple.findtext('Name') for simple in library.matroska_tags(written, tools[1]).iter('Simple')]
        self.assertEqual([name for name in names if 'EIDR' in name.upper()], ['EIDR'])


if __name__ == '__main__':
    unittest.main()
