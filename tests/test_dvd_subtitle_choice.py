# The "DVD subtitles in MP4" choice: Settings, the disc sheet, the per-file override and the job (D-547, D-518, #704, #651).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source pins for the wiring, and a check that every value the app sends is one the engine accepts. The pure rules are run in
option_defaults_check.swift (test_option_defaults) and disc_model_check.swift (test_disc_model). No window is opened."""
# re finds the values in the Swift source.
import re
# sys edits the import search path.
import sys
# unittest: the standard test framework.
import unittest
# Path: object-style file paths.
from pathlib import Path

# Put tests/ on the path for the shared source reader.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The app's Swift source as one string.
from swift_source import app_source
# The engine, to check the values it accepts.
import remux_helper as worker

# The repository's folder.
ROOT = Path(__file__).resolve().parents[1]
# All of the app's Swift source.
APP = app_source()
# One Swift file's text.
def swift(name):
    """Return the text of src/apple/<name>."""
    return (ROOT / 'src' / 'apple' / name).read_text(encoding='utf-8')


# Protects the choice: a failure means the person's pick would not reach the job, or the order override > Settings > default broke.
class DVDSubtitleChoiceWiring(unittest.TestCase):
    # Scenario: every value the app can send is one the engine accepts, and the built-in default is the engine's own.
    def test_app_values_are_the_engines(self):
        defaults = swift('OptionDefaults.swift')
        sent = re.findall(r'static let (?:text|keep|both) = "(\w+)"', defaults)
        self.assertEqual(sorted(sent), sorted(worker.DVD_SUBTITLE_MODES))
        self.assertIn('static let standard = both', defaults)
        self.assertEqual(worker.DVD_SUBTITLE_DEFAULT_MODE, 'both')
        self.assertEqual(worker.dvd_subtitle_mode({'dvdSubtitlesMP4': 'text'}, '.mp4'), 'text')
        self.assertEqual(worker.dvd_subtitle_mode({'dvdSubtitlesMP4': 'keep'}, '.mp4'), 'keep')
        self.assertEqual(worker.dvd_subtitle_mode({}, '.mp4'), 'both')
        # MOV always gets text, whatever the job says.
        self.assertEqual(worker.dvd_subtitle_mode({'dvdSubtitlesMP4': 'both'}, '.mov'), 'text')
        # The key the app writes is the key the engine reads.
        self.assertIn('static let key = "dvdSubtitlesMP4"', defaults)

    # Scenario: the setting, the per-file override and the job are joined up in the order override > Settings > default.
    def test_setting_override_and_job_are_wired(self):
        self.assertIn('@AppStorage(DVDSubtitleChoice.key)', APP)
        self.assertIn('var dvdSubtitlesMP4: String? = nil', swift('QueueOptions.swift'))
        self.assertIn('OptionField("dvdSubtitlesMP4", \\.dvdSubtitlesMP4)', swift('QueueOptions.swift'))
        self.assertIn('"dvdSubtitlesMP4": "DVD subtitles in MP4"', swift('QueueOptions.swift'))
        self.assertIn('DVDSubtitleChoice.resolved(own: dvdSubtitlesMP4)', swift('QueueOptions.swift'))
        self.assertIn('let dvdSubtitlesMP4: String', swift('MacRemuxHelperApp.swift'))
        self.assertIn('dvdSubtitlesMP4: selected.effectiveDVDSubtitles', swift('MacRemuxHelperApp.swift'))
        editor = swift('FileOptionsEditor.swift')
        self.assertIn('options.dvdSubtitlesMP4 = $0 == "setting" ? nil : $0', editor)
        self.assertIn('DVDSubtitleChoice.fileHasDVDPictures(trackLines: inspection.tracks)', editor)
        self.assertIn('DVDSubtitleChoice.appliesToFormat(options.format)', editor)

    # Scenario: the disc sheet shows the choice for MP4 and freezes the resolved value into every disc job.
    def test_disc_sheet_freezes_the_choice(self):
        model = swift('DiscSheetModel.swift')
        self.assertIn('DVDSubtitleChoice.resolved(own: dvdSubtitles)', model)
        self.assertEqual(model.count('dvdSubtitles: effectiveDVDSubtitles'), 2)
        sheet = swift('DiscSheet.swift')
        self.assertIn('model.dvdSubtitles = $0 == "setting" ? nil : $0', sheet)
        self.assertIn('DVDSubtitleChoice.summary', sheet)
        self.assertIn('OptionInfoButton(entry: OptionText.dvdSubtitles)', sheet)

    # Scenario: the Settings page and the saved queue carry it.
    def test_settings_page_and_queue_record(self):
        self.assertIn('Picker(DVDSubtitleChoice.label', swift('MacRemuxHelperApp.swift'))
        self.assertEqual(DVDLABEL, 'DVD subtitles in MP4')
        # The job's arguments are saved as they are, so the saved queue needs no new version for this.
        self.assertIn('var arguments: [String]', swift('QueueStore.swift'))


# The label, read from the source so the test follows it.
DVDLABEL = re.search(r'static let label = "([^"]+)"', swift('OptionDefaults.swift')).group(1)


if __name__ == '__main__':
    unittest.main()
