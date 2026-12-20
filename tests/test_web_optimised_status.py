# Tests the read-only "Web optimised" check: the engine's answer for generated MP4/MOV files (index first, index last,
# fragmented, MKV, garbage), the Properties row, the badge for the Remuxing and Joining tabs, and the Swift source contracts.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The web-optimised status is read from top-level box headers only and never changes the file."""
# struct packs the box headers.
import struct
# sys extends the import path.
import sys
# Makes the throwaway folder.
import tempfile
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path

# The repository root.
ROOT = Path(__file__).resolve().parent.parent
# Make the engine importable.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Make the shared helpers importable.
sys.path.insert(0, str(ROOT / 'tests'))
# Folder lookup for source files (D-440).
from srclayout import src_folder  # noqa: E402
# The engine module under test.
import properties_ours as ours  # noqa: E402


# One MP4 box: 4-byte size, 4-byte name, then the payload.
def box(name, payload=b''):
    # Size includes the 8-byte header.
    return struct.pack('>I4s', 8 + len(payload), name) + payload


# The file-type box every MP4 or MOV starts with.
FTYP = box(b'ftyp', b'isom\0\0\2\0isomiso2')
# A small index and small media data.
MOOV = box(b'moov', b'\0' * 40)
MDAT = box(b'mdat', b'\1' * 4000)
# A fragment header box.
MOOF = box(b'moof', b'\0' * 24)


class WebOptimisedStatus(unittest.TestCase):
    """Each layout gives its own state, and the file is left as it was."""

    # Makes a scratch folder per test.
    def setUp(self):
        # Removed with the test.
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    # Writes a file of the given bytes and returns its path.
    def make(self, name, data):
        # The path.
        path = Path(self.folder.name) / name
        # Write the bytes.
        path.write_bytes(data)
        return path

    # Index before the media data.
    def test_fast_start_is_yes(self):
        # A faststart MP4.
        path = self.make('a.mp4', FTYP + MOOV + MDAT)
        self.assertEqual(ours.web_optimised_state(path), 'yes')
        self.assertEqual(ours.web_optimised_badge(path)['text'], 'Web optimised')

    # Index after the media data.
    def test_index_at_end_is_no(self):
        # A MOV with the index last (no ftyp is fine for QuickTime).
        path = self.make('a.mov', MDAT + MOOV)
        self.assertEqual(ours.web_optimised_state(path), 'no')
        badge = ours.web_optimised_badge(path)
        self.assertEqual(badge['text'], 'Not web optimised')
        self.assertIn('end of the file', badge['explain'])

    # All the QuickTime-family suffixes are judged.
    def test_family_suffixes(self):
        # M4V, M4A and QT.
        for suffix in ('.m4v', '.m4a', '.qt', '.MP4'):
            self.assertEqual(ours.web_optimised_state(self.make('f' + suffix, FTYP + MOOV + MDAT)), 'yes', suffix)

    # A fragmented MP4 has no badge and the row says not applicable.
    def test_fragmented_is_not_applicable(self):
        # Index, then pieces.
        path = self.make('f.mp4', FTYP + MOOV + MOOF + MDAT + MOOF + MDAT)
        self.assertEqual(ours.web_optimised_state(path), 'fragmented')
        self.assertIsNone(ours.web_optimised_badge(path))
        value = ours.web_optimised_facts(path)['file']['file.streamable']
        self.assertTrue(value.startswith('Not applicable'))

    # MKV is not applicable and mentions its own index.
    def test_mkv_is_not_applicable(self):
        # An EBML header is enough: the suffix decides.
        path = self.make('a.mkv', b'\x1a\x45\xdf\xa3' + b'\0' * 60)
        self.assertEqual(ours.web_optimised_state(path), 'other')
        self.assertIsNone(ours.web_optimised_badge(path))
        self.assertIn('own index', ours.web_optimised_facts(path)['file']['file.streamable'])

    # Garbage with an MP4 name could not be read.
    def test_garbage_could_not_be_read(self):
        # Random bytes.
        path = self.make('g.mp4', b'not a movie at all, just text' * 5)
        self.assertEqual(ours.web_optimised_state(path), 'unreadable')
        self.assertTrue(ours.web_optimised_facts(path)['file']['file.streamable'].startswith('Could not be read'))

    # A missing file could not be read either, and no error escapes.
    def test_missing_file(self):
        self.assertEqual(ours.web_optimised_state(Path(self.folder.name) / 'none.mp4'), 'unreadable')

    # The check never changes the file, and a large file is not read through.
    def test_read_only_and_header_only(self):
        # 20 MB of media data with the index last.
        path = self.make('big.mp4', FTYP + box(b'mdat', b'\2' * 20_000_000) + MOOV)
        before = path.read_bytes()
        reads = []
        real_open = open

        # Counts the bytes asked of every read.
        class Counting:
            # Wrap the real file.
            def __init__(self, handle):
                self.handle = handle

            # Record read sizes.
            def read(self, size=-1):
                reads.append(size)
                return self.handle.read(size)

            # Pass everything else on.
            def __getattr__(self, name):
                return getattr(self.handle, name)

            # Context manager support.
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.handle.close()

        # Replace open inside the module for this call.
        ours.open = lambda p, mode='r': Counting(real_open(p, mode))
        try:
            self.assertEqual(ours.web_optimised_state(path), 'no')
        finally:
            del ours.open
        # Only small header reads were made.
        self.assertTrue(reads and max(reads) <= 16, reads)
        self.assertEqual(path.read_bytes(), before)

    # The Properties check list asks for it for MP4 and MKV, and not for other files.
    def test_check_is_listed(self):
        # The check list for each suffix is built by make_checks; its label is 'web-optimised'.
        source = (ROOT / 'src' / 'engine' / 'properties_ours.py').read_text(encoding='utf-8')
        self.assertIn("if suffix in QUICKTIME_SUFFIXES | MKV_SUFFIXES:", source)
        self.assertIn("('web-optimised', lambda: web_optimised_facts(path), 5)", source)

    # Our reading wins over MediaInfo's for the row, so "No" from MediaInfo cannot hide "fragmented".
    def test_row_prefers_our_reading(self):
        # The row's family.
        import properties_model as model
        text = (ROOT / 'src' / 'engine' / 'properties_model.py').read_text(encoding='utf-8')
        self.assertIn("'Web-optimised', 'Container details', S, 'text', 'streamable'", text)
        self.assertEqual(model.PREFERENCE['streamable'][0][0], 'ours')


class WebOptimisedSwiftContract(unittest.TestCase):
    """The Swift pieces exist and are wired as designed (the window itself was not opened)."""

    # Reads one app source file.
    def swift(self, name):
        return (ROOT / 'src' / src_folder(name) / name).read_text(encoding='utf-8')

    # The badge type and its worker command.
    def test_badge_type_and_command(self):
        text = self.swift('MacRemuxHelperApp.swift')
        self.assertIn('struct WebOptimisedBadge', text)
        self.assertIn('"--web-optimised"', text)
        engine = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
        self.assertIn("sys.argv[1] == '--web-optimised'", engine)
        self.assertIn("'webOptimised': properties_ours.web_optimised_badge(path)", engine)

    # The Remuxing and Joining rows draw the badge from the existing data.
    def test_tabs_show_the_badge(self):
        text = self.swift('MacRemuxHelperApp.swift')
        self.assertIn('let webOptimised: Lenient<WebOptimisedBadge>?', text)
        self.assertIn('workflow.inspections[source]?.webOptimised?.value', text)
        self.assertIn('workflow.joinWebOptimised[clip]', text)
        self.assertIn('FormatBadge(text: badge.text, explain: badge.explain)', text)

    # The Properties row has a tooltip and a VoiceOver hint.
    def test_properties_row_has_help(self):
        text = self.swift('PropertiesView.swift')
        self.assertIn('fact.id == "file.streamable"', text)
        self.assertIn('.help(explanation ?? "")', text)
        self.assertIn('.accessibilityHint(explanation ?? "")', text)

    # The guide mentions it in all three tabs.
    def test_guide_mentions_it(self):
        guide = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
        self.assertIn('**Web-optimised row.**', guide)
        self.assertGreaterEqual(guide.count('Not web optimised'), 2)


if __name__ == '__main__':
    unittest.main()
