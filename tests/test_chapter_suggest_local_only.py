# Suggest Chapters makes no network connection of any kind, and a test fails if that ever changes (#294, plan section 4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Two checks. (1) The new modules (and the test fixtures, and any new Swift helper) name no network library and no way
of loading one from text. (2) A whole run, in a separate process in which every way of opening a network connection has
been made to fail loudly, still analyses a file and suggests chapters.

HOME and TMPDIR must be scratch folders when this runs. The run needs FFmpeg and FFprobe."""
import ast
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_suggest_fixtures as fx

PYTHON_FILES = ('src/chapter_signals.py', 'src/chapter_suggest.py', 'tests/chapter_suggest_fixtures.py')
SWIFT_FILES = ('src/ChapterWorkerStream.swift',)
NETWORK_MODULES = {'socket', 'socketserver', 'urllib', 'http', 'ssl', 'requests', 'ftplib', 'smtplib', 'poplib',
                   'imaplib', 'nntplib', 'telnetlib', 'xmlrpc', 'asyncio', 'webbrowser', 'aiohttp', 'httpx',
                   'importlib', 'selectors'}
DYNAMIC = {'__import__', 'import_module', 'eval', 'exec', 'compile'}
SWIFT_NETWORK = re.compile(r'\b(URLSession|NWConnection|NWListener|CFNetwork|NSURLConnection|URLRequest|Network|WebKit)\b')


class NoNetworkInTheCode(unittest.TestCase):
    def test_no_new_python_file_names_a_network_library_or_loads_one_from_text(self):
        for name in PYTHON_FILES:
            tree = ast.parse((ROOT / name).read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or '']
                for module in modules:
                    self.assertNotIn(module.split('.')[0], NETWORK_MODULES, f'{name} imports {module}')
                if isinstance(node, ast.Call):
                    target = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
                    self.assertNotIn(target, DYNAMIC, f'{name} calls {target}')

    def test_the_only_programs_started_are_ffmpeg_and_ffprobe(self):
        for name in PYTHON_FILES[:2]:
            text = (ROOT / name).read_text(encoding='utf-8')
            for word in ('curl', 'wget', 'nc ', 'ssh', 'scp', 'osascript', 'shell=True', 'os.system', 'os.popen'):
                self.assertNotIn(word, text, f'{name} mentions {word}')

    def test_no_new_swift_helper_uses_a_network_type(self):
        for name in SWIFT_FILES:
            path = ROOT / name
            if path.exists():
                self.assertIsNone(SWIFT_NETWORK.search(path.read_text(encoding='utf-8')), name)


@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class NoNetworkInARun(unittest.TestCase):
    def test_a_whole_run_works_with_every_connection_made_to_fail(self):
        clips = fx.shared()
        path = clips['sound-flac'][0]
        cache = path.parent / 'cache-offline'
        code = (
            "import sys, socket\n"
            f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
            "import chapter_signals, chapter_suggest\n"
            "def refuse(*a, **k):\n    raise AssertionError('a network call was made')\n"
            "for name in ('socket', 'create_connection', 'getaddrinfo', 'gethostbyname', 'socketpair'):\n"
            "    setattr(socket, name, refuse)\n"
            f"tools = {{'ffmpeg': {fx.FFMPEG!r}, 'ffprobe': {fx.FFPROBE!r}}}\n"
            f"reply = chapter_signals.analyse({{'source': {str(path)!r}, 'cache': {str(cache)!r}}}, tools, progress=False)\n"
            f"job = {{'cache': {str(cache)!r}, 'key': reply['key']}}\n"
            "result = chapter_suggest.suggest_job(job)\n"
            "print(len(result['rows']))\n")
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertGreaterEqual(int(done.stdout.split()[-1]), 2)


if __name__ == '__main__':
    unittest.main()
