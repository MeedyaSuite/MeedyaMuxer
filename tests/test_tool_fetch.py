# Tests for the pinned tool fetch (tools/fetch_tools.zsh, tools/tool_pins.py) and for chapter pictures using the bundled FFmpeg's
# zscale (D-403, D-422, D-423, D-426, issue 583). Run with: PYTHONPATH=src:tests /usr/bin/python3 -m unittest tests.test_tool_fetch
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The fetch is tested against a local folder served through file:// (nothing is downloaded from the internet) and small
stand-in programs. The real MeedyaSuite-tools release assets were not fetched: their pins are placeholders (see the pin file)."""
# hashlib gives the checksums; json writes pin files; os, subprocess, sys, tarfile, tempfile build and run fixtures.
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

# The repository root and the source folders.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'tools'))
import chapter_pictures as pictures  # noqa: E402
import tool_pins  # noqa: E402

# The fetch script.
SCRIPT = ROOT / 'tools' / 'fetch_tools.zsh'


def make_release(base, content, notices=True, extra=None):
    """Write a fake release asset tool.tar.gz under `base` (file:// layout) and return its SHA-256."""
    # The folder a release download URL maps to.
    folder = Path(base, 'Org', 'Repo', 'releases', 'download', 'v1')
    folder.mkdir(parents=True)
    # The package: one program and a notices folder.
    stage = Path(base, 'stage')
    stage.mkdir()
    (stage / 'dovi_tool').write_bytes(content)
    if notices:
        (stage / 'notices').mkdir()
        (stage / 'notices' / 'LICENSE').write_text('MIT')
    asset = folder / 'tool.tar.gz'
    with tarfile.open(asset, 'w:gz') as archive:
        archive.add(stage / 'dovi_tool', arcname='dovi_tool')
        if notices:
            archive.add(stage / 'notices', arcname='notices')
        # Extra files by archive name (for the notices-folder cases).
        for arcname, data in (extra or {}).items():
            member = tarfile.TarInfo(arcname)
            member.size = len(data)
            import io
            archive.addfile(member, io.BytesIO(data))
    return hashlib.sha256(asset.read_bytes()).hexdigest()


def pin_file(path, sha, product='public', name='dovi_tool', binary='dovi_tool', repo='Org/Repo', **more):
    """Write a one-tool pin file and return its path; `more` replaces fields of the entry."""
    entry = {'name': name, 'product': product, 'version': '1', 'repo': repo, 'tag': 'v1', 'asset': 'tool.tar.gz',
             'sha256': sha, 'binary': binary, 'install': 'Contents/MacOS/' + binary, 'notices_folder': 'HDR Tool Notices', **more}
    Path(path).write_text(json.dumps({'schema': 1, 'tools': [entry]}))
    return str(path)


def fetch(product, dest, pins, base):
    """Run the fetch script against a file:// base; returns the finished process."""
    return subprocess.run(['/bin/zsh', str(SCRIPT), product, str(dest), '--pins', str(pins)], capture_output=True, text=True,
                          env={**os.environ, 'MEEDYA_TOOLS_BASE_URL': 'file://' + str(base)})


# Protects the build from fetching a tool it cannot trust: a placeholder, a wrong checksum or an FDK program must fail.
class FetchTests(unittest.TestCase):
    # Scenario: the real pin file is all placeholders today, so both products refuse (fails closed).
    def test_real_pins_are_placeholders_and_refuse(self):
        for product in ('public', 'plus'):
            with self.assertRaises(tool_pins.PinError):
                tool_pins.for_product(product)
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(['/bin/zsh', str(SCRIPT), 'public', folder + '/out'], capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertFalse(Path(folder, 'out').exists())

    # Scenario: a matching checksum installs the program and its notices.
    def test_good_download_is_installed(self):
        with tempfile.TemporaryDirectory() as folder:
            sha = make_release(folder, b'#!/bin/sh\necho ok\n')
            pins = pin_file(Path(folder, 'pins.json'), sha)
            done = fetch('public', Path(folder, 'out'), pins, folder)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(Path(folder, 'out', 'Contents', 'MacOS', 'dovi_tool').is_file())
            self.assertTrue(Path(folder, 'out', 'Contents', 'Resources', 'HDR Tool Notices', 'LICENSE').is_file())

    # Scenario: one wrong digit in the pin refuses the download and installs nothing.
    def test_checksum_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            sha = make_release(folder, b'#!/bin/sh\necho ok\n')
            wrong = ('0' if sha[0] != '0' else '1') + sha[1:]
            pins = pin_file(Path(folder, 'pins.json'), wrong)
            done = fetch('public', Path(folder, 'out'), pins, folder)
            self.assertEqual(done.returncode, 1)
            self.assertIn('REFUSED', done.stderr)
            self.assertFalse(Path(folder, 'out', 'Contents', 'MacOS', 'dovi_tool').exists())

    # Scenario: the public build refuses a program that contains FDK AAC code even when its checksum is right and its name is innocent.
    def test_public_refuses_fdk_content(self):
        with tempfile.TemporaryDirectory() as folder:
            sha = make_release(folder, b'#!/bin/sh\n# configuration: --enable-libfdk-aac\n')
            pins = pin_file(Path(folder, 'pins.json'), sha)
            done = fetch('public', Path(folder, 'out'), pins, folder)
            self.assertEqual(done.returncode, 1)
            self.assertIn('FDK', done.stderr)
            self.assertFalse(Path(folder, 'out', 'Contents', 'MacOS', 'dovi_tool').exists())

    # Scenario: the public pin list may not name an FDK or xHE-AAC program, nor take anything from the private repository.
    def test_public_pin_naming_fdk_is_refused(self):
        sha = 'a' * 64
        with tempfile.TemporaryDirectory() as folder:
            for kwargs in ({'name': 'ffmpeg-fdk', 'binary': 'ffmpeg-fdk'}, {'binary': 'xhe-aac-encoder'},
                           {'repo': 'MeedyaSuite/MeedyaSuite-tools-private'}):
                pins = pin_file(Path(folder, 'p.json'), sha, **kwargs)
                with self.assertRaises(tool_pins.PinError, msg=kwargs):
                    tool_pins.for_product('public', pins)

    # Scenario: the Plus product may carry FDK (it is never published, D-333); the scan only guards the public product.
    def test_plus_pin_with_fdk_is_allowed_and_scan_only_guards_public(self):
        with tempfile.TemporaryDirectory() as folder:
            pins = pin_file(Path(folder, 'p.json'), 'b' * 64, product='plus', name='ffmpeg-fdk', binary='ffmpeg-fdk',
                            repo='MeedyaSuite/MeedyaSuite-tools-private')
            self.assertEqual(len(tool_pins.for_product('plus', pins)), 1)
            program = Path(folder, 'ffmpeg-fdk')
            program.write_bytes(b'xx libfdk_aac xx')
            self.assertTrue(tool_pins.has_fdk(program))
            self.assertEqual(tool_pins.main(['scan', 'plus', str(program)]), 0)
            self.assertEqual(tool_pins.main(['scan', 'public', str(program)]), 1)

    # Scenario: a mark split across two read blocks is still found.
    def test_mark_across_block_boundary_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder, 'x')
            program.write_bytes(b'a' * ((1 << 20) - 4) + b'libfdk_aac' + b'b' * 10)
            self.assertTrue(tool_pins.has_fdk(program))


# Protects the public app from FDK code hidden in a notices folder, from odd pin fields, and from a half-finished fetch.
class HardeningTests(unittest.TestCase):
    # Scenario: FDK content in a notices file is refused, wherever the notices folder sits, and nothing is installed.
    def test_fdk_in_notices_is_refused_and_nothing_installed(self):
        cases = ({'notices': True, 'extra': {'notices/ffmpeg-fdk': b'libfdk_aac'}},
                 {'notices': False, 'extra': {'other/notices/evil': b'xx FDK Tools xx'}})
        for case in cases:
            with tempfile.TemporaryDirectory() as folder:
                sha = make_release(folder, b'#!/bin/sh\necho ok\n', **case)
                done = fetch('public', Path(folder, 'out'), pin_file(Path(folder, 'pins.json'), sha), folder)
                self.assertEqual(done.returncode, 1, (case, done.stderr))
                self.assertFalse(Path(folder, 'out').exists(), case)

    # Scenario: the library's own labels are caught even without FFmpeg's wrapper text.
    def test_library_labels_are_marks(self):
        with tempfile.TemporaryDirectory() as folder:
            for text in (b'FDK Tools', b'AAC Decoder Lib', b'aacDecoder_Open', b'aacEncOpen'):
                program = Path(folder, 'x')
                program.write_bytes(b'zz' + text + b'zz')
                self.assertTrue(tool_pins.has_fdk(program), text)

    # Scenario: a symbolic link in a scanned folder is refused, and a folder is walked.
    def test_folder_scan_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            notices = Path(folder, 'notices')
            notices.mkdir()
            (notices / 'a.txt').write_text('MIT')
            self.assertFalse(tool_pins.has_fdk_anywhere(notices))
            (notices / 'b.txt').write_bytes(b'aacEncOpen')
            self.assertTrue(tool_pins.has_fdk_anywhere(notices))
            (notices / 'b.txt').unlink()
            (notices / 'link').symlink_to('/etc/hosts')
            self.assertTrue(tool_pins.has_fdk_anywhere(notices))

    # Scenario: name, asset and tag may not carry a slash, '..', a leading dash, a tab or a line break; a sha with a trailing line break is no sha.
    def test_odd_pin_fields_are_refused(self):
        sha = 'a' * 64
        with tempfile.TemporaryDirectory() as folder:
            for field in ('name', 'asset', 'tag'):
                for bad in ('a/b', '..', 'x..y', '-x', 'a\tb', 'a\nb'):
                    pins = pin_file(Path(folder, 'p.json'), sha, **{field: bad})
                    with self.assertRaises(tool_pins.PinError, msg=(field, bad)):
                        tool_pins.for_product('public', pins)
            for bad in (sha + '\n', sha.upper()):
                with self.assertRaises(tool_pins.PinError, msg=bad):
                    tool_pins.for_product('public', pin_file(Path(folder, 'p.json'), bad))
            with self.assertRaises(tool_pins.PinError):
                tool_pins.for_product('public', pin_file(Path(folder, 'p.json'), sha, repo='Org/PRIVATE-tools'))

    # Scenario: the second of two tools fails its checksum; the first is not left installed.
    def test_failure_on_the_second_tool_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            sha = make_release(folder, b'#!/bin/sh\necho ok\n')
            first = {'name': 'dovi_tool', 'product': 'public', 'version': '1', 'repo': 'Org/Repo', 'tag': 'v1',
                     'asset': 'tool.tar.gz', 'sha256': sha, 'binary': 'dovi_tool', 'install': 'Contents/MacOS/dovi_tool',
                     'notices_folder': 'HDR Tool Notices'}
            second = {**first, 'name': 'other', 'sha256': ('0' if sha[0] != '0' else '1') + sha[1:], 'install': 'Contents/MacOS/other'}
            pins = Path(folder, 'pins.json')
            pins.write_text(json.dumps({'schema': 1, 'tools': [first, second]}))
            done = fetch('public', Path(folder, 'out'), pins, folder)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertFalse(Path(folder, 'out').exists())


def stand_in_ffmpeg(folder, name, filters):
    """A program that prints a filter list like `ffmpeg -filters` does."""
    path = Path(folder, name)
    path.write_text('#!/bin/sh\necho "%s"\n' % filters)
    path.chmod(0o755)
    return str(path)


# Protects exact HDR colours: the bundled FFmpeg's zscale is used when the installed one lacks it, and the approximate
# chain remains the last resort (D-368, issue 583).
class BundledZscaleTests(unittest.TestCase):
    # Facts of an HDR10 film with no Dolby Vision profile.
    FACTS = {'transfer': 'smpte2084', 'profiles': [], 'matrix': 'bt2020nc', 'range': 'tv', 'primaries': 'bt2020', 'peak': 1000.0}

    # Scenario: installed lacks zscale, bundled has it: exact chain, run with the bundled program.
    def test_bundled_is_used_when_installed_lacks_zscale(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = {'ffmpeg': stand_in_ffmpeg(folder, 'installed', ' T.. scale  V->V'),
                     'ffmpeg_bundled': stand_in_ffmpeg(folder, 'bundled', ' T.. zscale  V->V')}
            chain, approximate, refusal = pictures.tone_plan(self.FACTS, tools)
            self.assertEqual((chain, approximate, refusal), (pictures.TONE_CHAIN, False, None))
            self.assertEqual(pictures.ffmpeg_for(tools, chain), tools['ffmpeg_bundled'])

    # Scenario: installed already has it: the installed program is kept.
    def test_installed_is_preferred_when_it_has_zscale(self):
        with tempfile.TemporaryDirectory() as folder:
            tools = {'ffmpeg': stand_in_ffmpeg(folder, 'installed', ' T.. zscale  V->V'),
                     'ffmpeg_bundled': stand_in_ffmpeg(folder, 'bundled', ' T.. zscale  V->V')}
            self.assertEqual(pictures.ffmpeg_for(tools, pictures.TONE_CHAIN), tools['ffmpeg'])

    # Scenario: FFmpeg's filter list is asked for once per unchanged program, so the choice cannot flip between pictures.
    def test_filter_list_is_asked_once(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder:
            tools = {'ffmpeg': stand_in_ffmpeg(folder, 'installed', ' T.. zscale  V->V')}
            with mock.patch.object(pictures, '_run', wraps=pictures._run) as run:
                for _ in range(3):
                    self.assertTrue(pictures.tonemapping_available(tools))
                self.assertEqual(run.call_count, 1)

    # Scenario: neither has it (or there is no bundled one): the approximate chain and the installed program.
    def test_approximate_fallback_remains(self):
        with tempfile.TemporaryDirectory() as folder:
            for bundled in (None, stand_in_ffmpeg(folder, 'bundled', ' T.. scale  V->V')):
                tools = {'ffmpeg': stand_in_ffmpeg(folder, 'installed', ' T.. scale  V->V'), 'ffmpeg_bundled': bundled}
                chain, approximate, _ = pictures.tone_plan(self.FACTS, tools)
                self.assertTrue(approximate)
                self.assertNotIn('zscale', chain)
                self.assertEqual(pictures.ffmpeg_for(tools, chain), tools['ffmpeg'])


# Protects the FFmpeg source offer on the Credits and Licences page (D-421): shown only for an app with our own FFmpeg, built
# from a published text plus the written offer. The Swift code was type-checked; the screen was not opened.
class SourceOfferTests(unittest.TestCase):
    # Scenario: the page code reads the published offer file, depends on the FFmpeg file, and adds the written offer.
    def test_offer_is_wired_on_the_page(self):
        swift = (ROOT / 'src' / 'CatalogSettings.swift').read_text(encoding='utf-8')
        self.assertIn('static let ffmpegOfferFile = "Contents/Resources/FFmpeg Notices/SOURCE-OFFER.txt"', swift)
        self.assertIn('BundledTool.ffmpegSourceOffer()', swift)
        self.assertIn('On request to MWBM Partners we will give you a copy of the source code', swift)
        self.assertIn('appendingPathComponent(ownFFmpegFile)', swift)


if __name__ == '__main__':
    unittest.main()
