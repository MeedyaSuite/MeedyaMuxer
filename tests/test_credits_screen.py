# Source-level checks of the Credits and Licences screen (#571, D-403 point 5, D-409).
"""Checks that every notices folder the build makes is listed on the Credits and Licences page, that the About window text
exists and is safe, that the helper and own-FFmpeg entries depend on their files, and that a release build refuses the
analysis helper without its libraries' notices. The screen itself was not opened; these are source and rule checks."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
CREDITS = (ROOT / 'src' / 'apple' / 'CatalogSettings.swift').read_text(encoding='utf-8')
LAYOUT = (ROOT / 'src' / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


def folders_the_build_makes():
    """Names of the 'Notices' and 'Licenses' folders that BuildApp.command puts under Contents/Resources."""
    return set(re.findall(r'Contents/Resources/([^"/$\n]+ (?:Notices|Licenses))', BUILD))


def folders_the_page_names():
    """The notices folder names of the BundledTool entries, plus the FDK folder named in the FDK line."""
    names = set(re.findall(r'notices: "([^"]+)"', CREDITS))
    if 'the FDK Licenses folder' in CREDITS:
        names.add('FDK Licenses')
    return names


# Protects the page against a licence folder that the app contains but the page does not list.
class EveryFolderIsListed(unittest.TestCase):
    # Scenario: the build makes the folders the page must list. A failure names a folder with no entry on the page.
    def test_every_notices_folder_the_build_makes_is_on_the_page(self):
        made = folders_the_build_makes()
        # Sanity: the scan really finds the folders (a broken pattern would pass for the wrong reason).
        self.assertGreaterEqual(len(made), 8, made)
        for folder in sorted(made):
            self.assertIn(folder, folders_the_page_names(), folder + ' is made by BuildApp.command but is not listed on the Credits and Licences page')

    # Scenario: the new entries and the new folders exist in the build.
    def test_the_new_folders_are_made(self):
        for folder in ('OCR Note Glyph Notices', 'Analysis Helper Notices', 'Language Registry Notices'):
            self.assertIn(folder, folders_the_build_makes(), folder)


# Protects the page's wording and structure.
class PageContent(unittest.TestCase):
    # Scenario: the page is renamed and says it is not legal advice.
    def test_title_and_the_not_legal_advice_line(self):
        self.assertIn('return "Credits and Licences"', LAYOUT)
        self.assertIn('It is not legal advice.', CREDITS)
        self.assertIn('Text(BundledTool.notLegalAdvice)', CREDITS)

    # Scenario: the licence entries named in D-409 are present with their licences.
    def test_entries_and_licences(self):
        self.assertIn('Bitstream Vera Fonts licence (DejaVu changes are public domain) and SIL Open Font License 1.1', CREDITS)
        self.assertIn("each library's own (MIT, Apache-2.0 and similar)", CREDITS)
        self.assertIn('CC0 (no conditions)', CREDITS)
        self.assertIn('MeedyaMuxer uses the FFmpeg you installed yourself', CREDITS)
        self.assertIn("Fraunhofer's own licence, which does not allow it to be given to others", CREDITS)
        self.assertIn('Button("Show Licence Files")', CREDITS)
        self.assertIn('activateFileViewerSelecting', CREDITS)
        self.assertIn("Every licence text is in the app's Resources folder.", CREDITS)

    # Scenario: the helper and own-FFmpeg entries show only when their file is in the app, like the FDK line.
    def test_conditional_entries_depend_on_their_files(self):
        self.assertIn('static let analysisHelperFile = "Contents/MacOS/meedya-analysis-block"', CREDITS)
        self.assertIn('static let ownFFmpegFile = "Contents/MacOS/ffmpeg-lgpl"', CREDITS)
        self.assertIn('onlyWithFile: analysisHelperFile', CREDITS)
        self.assertIn('onlyWithFile: ownFFmpegFile', CREDITS)
        self.assertIn('FileManager.default.fileExists(atPath: bundle.appendingPathComponent(file).path)', CREDITS)
        # The page uses the filtered list, not the whole list.
        self.assertIn('ForEach(BundledTool.shown(), id: \\.name)', CREDITS)

    # Scenario: the guide names the page and what it shows.
    def test_the_guide_describes_the_page(self):
        self.assertIn('- **Credits and Licences**:', GUIDE)
        self.assertIn('**Show Licence Files**', GUIDE)
        self.assertIn('not legal advice', GUIDE)


# Protects the text of the standard About window.
class AboutText(unittest.TestCase):
    # Scenario: Credits.html is there, is copied, has the notice and loads nothing.
    def test_credits_html(self):
        html = (ROOT / 'src' / 'apple' / 'Credits.html').read_text(encoding='utf-8')
        self.assertIn('Credits and Licences', html)
        self.assertIn('This product uses the TMDB API but is not endorsed or certified by TMDB.', html)
        self.assertIn('Catalog data from TheTVDB, TMDB, MusicBrainz and IMDb.', html)
        for banned in ('<script', 'http://', 'https://', '<link', '<img', '<iframe', 'src='):
            self.assertNotIn(banned, html.lower(), banned)
        self.assertIn('cp "$apple_src/Credits.html" "$bundle/Contents/Resources/Credits.html"', BUILD)


# Protects the licence of the Rust libraries inside the helper.
class HelperNotices(unittest.TestCase):
    # Scenario: a release build must refuse the helper without its notices; a local build only warns.
    def test_release_refuses_a_helper_without_notices(self):
        block = BUILD.split('MEEDYA_ANALYSIS_HELPER_NOTICES', 1)[1]
        self.assertIn('elif [[ "$release_build" == true ]]; then', block)
        self.assertIn('cannot bundle meedya-analysis-block without the licence notices', block)
        self.assertIn('Analysis Helper Notices', block)
        self.assertIn('Warning: no MEEDYA_ANALYSIS_HELPER_NOTICES', block)

    # Scenario: the notices script exists, is read-only on the clone and is valid shell.
    def test_notices_script(self):
        script = ROOT / 'tools' / 'make_helper_notices.zsh'
        text = script.read_text(encoding='utf-8')
        self.assertTrue(script.stat().st_mode & 0o100, 'not executable')
        self.assertIn('cargo metadata --format-version 1 --offline --locked', text)
        self.assertIn('LIBRARIES.txt', text)
        self.assertIn('No Cargo.lock', text)
        result = subprocess.run(['/bin/zsh', '-n', str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    # Scenario: wrong use of the script is refused with a message and nothing is created.
    def test_notices_script_usage(self):
        script = ROOT / 'tools' / 'make_helper_notices.zsh'
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(['/bin/zsh', str(script), folder, str(Path(folder) / 'out')], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('No Cargo.toml', result.stderr)
            self.assertFalse((Path(folder) / 'out').exists())
        result = subprocess.run(['/bin/zsh', str(script)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


if __name__ == '__main__':
    unittest.main()
