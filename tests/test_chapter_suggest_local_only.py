# Suggest Chapters makes no network connection of any kind, and a test fails if that ever changes (#294, plan section 4).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Two checks. (1) The new modules (and the test fixtures, and any new Swift helper) name no network library and no way
of loading one from text. (2) A whole run, in a separate process in which every way of opening a network connection has
been made to fail loudly, still analyses a file and suggests chapters.

HOME and TMPDIR must be scratch folders when this runs. The run needs FFmpeg and FFprobe."""
# ast parses Python source into a tree so imports and calls can be inspected without running the code; re for the Swift
# pattern; subprocess and sys to run a separate Python process for the offline run.
import ast  # parses source without running it
# Path gives file paths as objects, used to find the repository root.
from pathlib import Path
# io.StringIO feeds source text to the tokenizer.
import io
# re compiles the Swift network-type pattern below.
import re
# subprocess starts the separate offline Python process.
import subprocess
# sys gives the import path and the interpreter to re-run.
import sys
# tokenize splits Python source into tokens so comments can be left out of the word search.
import tokenize
# unittest supplies TestCase, skipUnless and the runner.
import unittest

# Repository root.
ROOT = Path(__file__).resolve().parents[1]
# src/ for the product modules and tests/ for the shared fixture module.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# Put the tests folder on the import path so the shared fixture module can be imported by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The shared fixtures build the small FFmpeg test clips and say whether FFmpeg is available.
import chapter_suggest_fixtures as fx

# The Python files that make up Suggest Chapters (and the test fixtures); each must stay free of network code.
PYTHON_FILES = ('src/engine/chapter_signals.py', 'src/engine/chapter_suggest.py', 'src/engine/chapter_summary.py', 'tests/chapter_suggest_fixtures.py')
# The Swift helper added for streaming; checked only if it exists.
SWIFT_FILES = ('src/apple/ChapterWorkerStream.swift', 'src/apple/SuggestChaptersSheet.swift')
# Top-level Python module names that can open a network connection or load code from text/elsewhere (importlib and
# selectors/asyncio are included because they can reach sockets or import by name).
NETWORK_MODULES = {'socket', 'socketserver', 'urllib', 'http', 'ssl', 'requests', 'ftplib', 'smtplib', 'poplib',
                   'imaplib', 'nntplib', 'telnetlib', 'xmlrpc', 'asyncio', 'webbrowser', 'aiohttp', 'httpx',
                   'importlib', 'selectors'}
# Built-in calls that run or import code chosen at run time, which could hide a network import from the check above.
DYNAMIC = {'__import__', 'import_module', 'eval', 'exec', 'compile'}
# Swift names of networking types (URLSession, Network.framework, WebKit and so on) that must not appear.
SWIFT_NETWORK = re.compile(r'\b(URLSession|NWConnection|NWListener|CFNetwork|NSURLConnection|URLRequest|Network|WebKit)\b')


# NoNetworkInTheCode protects the promise that Suggest Chapters works entirely on the user's machine and never sends
# media or its analysis anywhere. These are static checks: they read the source and fail if a network library, a
# dynamic import, an outside program or a Swift network type appears.
class NoNetworkInTheCode(unittest.TestCase):
    # Scenario: parse each Python file into a syntax tree and look at every import and every call. Failure means a
    # file imports a network-capable module, or calls __import__/eval/exec/compile that could do so unseen.
    def test_no_new_python_file_names_a_network_library_or_loads_one_from_text(self):
        # Check each listed file in turn.
        for name in PYTHON_FILES:
            # Parse the file text into an abstract syntax tree (no code is run).
            tree = ast.parse((ROOT / name).read_text(encoding='utf-8'))
            # Visit every node of the tree.
            for node in ast.walk(tree):
                # Module names this node imports (empty for other nodes).
                modules = []
                # "import a, b" form: take each name.
                if isinstance(node, ast.Import):
                    # Take the name of every module in the import statement.
                    modules = [alias.name for alias in node.names]
                # "from a import b" form: take the module (None for a bare relative import, so use '').
                elif isinstance(node, ast.ImportFrom):
                    # A bare relative import has no module name, so use an empty string to keep the list valid.
                    modules = [node.module or '']
                # Compare only the first part of a dotted name, so urllib.request is caught as urllib.
                for module in modules:
                    # Fail naming the file and module, so the offender is easy to find.
                    self.assertNotIn(module.split('.')[0], NETWORK_MODULES, f'{name} imports {module}')
                # A function call: find its name, either a plain name or the attribute after a dot.
                if isinstance(node, ast.Call):
                    # Plain calls (eval) have func.id; method calls (importlib.import_module) have func.attr; anything else gives an empty name.
                    target = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
                    # Fail if the call is one of the run-time import or code-running calls.
                    self.assertNotIn(target, DYNAMIC, f'{name} calls {target}')

    # Scenario: scan the two product modules (not the fixtures) for words that would start another program or a shell.
    # Failure means someone added a way to reach the network or run arbitrary commands (curl, ssh, shell=True and so on).
    # The search ignores comments (they are cut out with the tokenizer first) and matches whole words, so a comment that
    # explains why a tool is NOT used, or a word such as 'func' that merely ends in "nc", does not trip it.
    def test_the_only_programs_started_are_ffmpeg_and_ffprobe(self):
        # The first three entries are chapter_signals.py, chapter_suggest.py and chapter_summary.py.
        for name in PYTHON_FILES[:3]:
            # Read the whole product source file as text.
            source = (ROOT / name).read_text(encoding='utf-8')
            # Rebuild the text from every token that is not a comment (strings and code stay).
            text = ' '.join(token.string for token in tokenize.generate_tokens(io.StringIO(source).readline)
                            if token.type != tokenize.COMMENT)
            # Words for download tools, remote shells and ways of running a shell command.
            for word in ('curl', 'wget', 'nc', 'ssh', 'scp', 'osascript', 'shell=True', 'os.system', 'os.popen'):
                # The word as a whole word (a dot or equals sign inside it is matched literally).
                found = re.search(r'(?<![\w.])' + re.escape(word) + r'(?![\w])', text)
                # Fail showing which file holds which forbidden word.
                self.assertIsNone(found, f'{name} mentions {word}')

    # Scenario: search the Swift streaming helper for network type names. Failure means that helper started to use the
    # network, or the file was renamed or removed (it must then be re-listed in SWIFT_FILES, so the check never goes quiet).
    def test_no_new_swift_helper_uses_a_network_type(self):
        # Check each Swift helper in turn.
        for name in SWIFT_FILES:
            # Build the path from the repository root.
            path = ROOT / name
            # The file must exist; a missing file is a failure, not a pass.
            self.assertTrue(path.exists(), f'{name} is missing, so nothing was checked')
            # Search the source for any network type name; search() returns None when there is no match, which is what we require.
            self.assertIsNone(SWIFT_NETWORK.search(path.read_text(encoding='utf-8')), name)


# NoNetworkInARun protects the same promise at run time: the whole analyse-then-suggest path, run in a separate Python
# process where every socket entry point raises, still produces chapters. Skipped when FFmpeg or FFprobe is missing.
@unittest.skipUnless(fx.AVAILABLE, 'FFmpeg and FFprobe are needed')
class NoNetworkInARun(unittest.TestCase):
    # Scenario: take a shared FLAC test clip, then run analyse and suggest_job in a child process whose socket
    # functions are replaced by ones that raise. Failure means the code tried to open a connection (the child exits
    # non-zero), or produced fewer than two suggested rows.
    def test_a_whole_run_works_with_every_connection_made_to_fail(self):
        # The shared set of generated test clips (built once per run); the FLAC sound clip is the input.
        clips = fx.shared()
        # Index 0 of the clip entry is the clip file path.
        path = clips['sound-flac'][0]
        # Analysis cache folder beside the clip, named so it cannot clash with other tests.
        cache = path.parent / 'cache-offline'
        # The child program as text, built from joined string pieces (comments cannot go inside the strings): it blocks
        # the socket functions, analyses the file, suggests chapters and prints how many rows came back.
        code = (
            "import sys, socket\n"
            f"sys.path.insert(0, {str(ROOT / 'src' / 'engine')!r})\n"
            "import chapter_signals, chapter_suggest\n"
            "def refuse(*a, **k):\n    raise AssertionError('a network call was made')\n"
            "for name in ('socket', 'create_connection', 'getaddrinfo', 'gethostbyname', 'socketpair'):\n"
            "    setattr(socket, name, refuse)\n"
            f"tools = {{'ffmpeg': {fx.FFMPEG!r}, 'ffprobe': {fx.FFPROBE!r}}}\n"
            f"reply = chapter_signals.analyse({{'source': {str(path)!r}, 'cache': {str(cache)!r}}}, tools, progress=False)\n"
            f"job = {{'cache': {str(cache)!r}, 'key': reply['key'], 'settings': {{'edgeSeconds': 0}}}}\n"
            "result = chapter_suggest.suggest_job(job)\n"
            "print(len(result['rows']))\n")
        # Run the program with the same Python, -B so no .pyc files are written; wait at most 120 seconds.
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=120)
        # Exit 0 means no socket call was attempted and nothing crashed; the tail of stderr is shown if it failed.
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        # The last printed word is the row count; the suggestion must contain at least two rows.
        self.assertGreaterEqual(int(done.stdout.split()[-1]), 2)

    # Scenario: the same offline run, now with the summary in the .meedyameta file switched on (keep after a scan, read on the next
    # run) and the stand-in helper. A first run scans and keeps the summary; a second run, with another cache folder, answers from the
    # summary. Every socket function raises in the child. Failure means the summary path tried to reach the network.
    def test_a_run_with_the_summary_switched_on_makes_no_connection(self):
        # A scratch folder with its own copy of a picture clip, because the .meedyameta file is written beside the media.
        import shutil, tempfile
        folder = Path(tempfile.mkdtemp(prefix='suggest-offline-summary-'))
        self.addCleanup(shutil.rmtree, folder, True)
        # The copy.
        path = folder / 'clip.mkv'
        shutil.copy(fx.shared()['25-mkv'][0], path)
        # The stand-in helper, run through the same tool list entry the app uses.
        stand_in = ROOT / 'tests' / 'stand_in_analysis_block.py'
        # The child program: sockets blocked, a scan that keeps a summary, then a run from the summary in another cache.
        code = (
            "import sys, socket\n"
            f"sys.path.insert(0, {str(ROOT / 'src' / 'engine')!r})\n"
            "import chapter_signals, chapter_suggest\n"
            "def refuse(*a, **k):\n    raise AssertionError('a network call was made')\n"
            "for name in ('socket', 'create_connection', 'getaddrinfo', 'gethostbyname', 'socketpair'):\n"
            "    setattr(socket, name, refuse)\n"
            f"tools = {{'ffmpeg': {fx.FFMPEG!r}, 'ffprobe': {fx.FFPROBE!r}, 'analysis_block': {str(stand_in)!r}}}\n"
            f"one = chapter_signals.analyse({{'source': {str(path)!r}, 'cache': {str(folder / 'c1')!r}, 'keepSummary': True}}, tools, progress=False)\n"
            f"two = chapter_signals.analyse({{'source': {str(path)!r}, 'cache': {str(folder / 'c2')!r}, 'readSummary': True}}, tools, progress=False)\n"
            "assert one['cached'] is False and two['cached'] is True, (one['cached'], two['cached'], two['summaryLog'])\n"
            f"result = chapter_suggest.suggest_job({{'cache': {str(folder / 'c2')!r}, 'key': two['key']}})\n"
            "print(len(result['rows']))\n")
        # Run it with a time limit.
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=300)
        # No network call, no crash.
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        # Some suggestions came back from the summary.
        self.assertGreaterEqual(int(done.stdout.split()[-1]), 2)


# Lets the file be run directly with python3 as well as through unittest discovery.
if __name__ == '__main__':
    # Run the tests in this file when it is started directly.
    unittest.main()
