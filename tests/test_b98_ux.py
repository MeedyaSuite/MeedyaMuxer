# Wording and wiring fixes of build 98 (Advanced on each file, Joining menu, Run Log after a failed look-up, Clear and the x button,
# singular and plural words, plain words instead of jargon), checked from the source text because the app is never launched.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Source-level checks: the Swift files are read as text. No window is opened and nothing is played or clicked."""
# re finds patterns in the source text; Path builds file locations; unittest is the test framework.
import re
import unittest
from pathlib import Path
from swift_source import app_source

# The repository root and the Swift files read as text.
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src' / 'apple'
APP = app_source()
RULES = (SRC / 'OptionApplicability.swift').read_text(encoding='utf-8')
LOSS = (SRC / 'LossNotice.swift').read_text(encoding='utf-8')
TRIM = (SRC / 'TrimPlayer.swift').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')


# The text of one function: from its signature up to the next function or section marker at the same indent.
def body(source, marker):
    start = source.index(marker)
    rest = source[start + len(marker):]
    end = re.search(r'\n    (?:///|// MARK|fileprivate func |private func |func |@ViewBuilder|private var |var )', rest)
    return rest[:end.start()] if end else rest


# Part 2: Advanced belongs to each file.
class AdvancedPerFile(unittest.TestCase):
    # Scenario: the toolbar no longer has Advanced; the file row and the right-click menu do, with the agreed tooltip.
    def test_row_and_menu_have_it_and_the_toolbar_does_not(self):
        toolbar = body(APP, 'private var queueToolbar: some View {')
        self.assertNotIn('Button("Advanced', toolbar)
        # Exactly the row button and the menu item.
        self.assertEqual(APP.count('Button("Advanced…") { workflow.advanced(source) }'), 2)
        self.assertEqual(APP.count('.disabled(!workflow.canAdvanced(source))'), 2)
        self.assertEqual(APP.count('.help(AdvancedHelp.tooltip)'), 2)
        self.assertIn('"Goes through every choice for this file only, one question at a time, then starts straight away. '
                      'It does not use the options here and cannot be queued."', APP)
        # The row button comes after Edit Options and before Queue File.
        row = APP.rindex('Button("Advanced…") { workflow.advanced(source) }')
        self.assertLess(APP.rindex('Button("Edit Options…") {'), row)
        self.assertLess(row, APP.index('Button("Queue File")'))

    # Scenario: it is disabled while running or inspecting and for non-video files, and the file-chooser route is gone.
    def test_rules_and_no_file_chooser(self):
        can = body(APP, 'func canAdvanced(_ source: URL) -> Bool {')
        for needed in ('!running', '!inspecting', 'MediaTypes.video'):
            self.assertIn(needed, can)
        run = body(APP, 'func advanced(_ source: URL) {')
        self.assertNotIn('selectMedia', run)
        self.assertNotIn('sources.count == 1', run)

    # Scenario: the guide says where it is now.
    def test_guide(self):
        self.assertIn("**Advanced…** is on each file's row", GUIDE)


# Part 3: faults found by review.
class Faults(unittest.TestCase):
    # F2: the clip's menu in Joining opens the clip's own trim and passes joinTrim to the shared menu.
    def test_joining_menu_uses_the_clips_own_trim(self):
        self.assertIn('fileMenu(clip) {', APP)
        menu = body(APP, 'func fileMenu(_ source: URL, joinTrim: (() -> Void)? = nil) -> some View {')
        # With joinTrim the Remuxing actions (chapters, trim of a remux file, Advanced) are in the other branch.
        self.assertLess(menu.index('if let joinTrim'), menu.index('openTrim(of'))
        self.assertLess(menu.index('} else {'), menu.index('Chapters…'))
        self.assertLess(menu.index('Chapters…'), menu.index('Advanced…'))

    # F3: any failure that points to the Run Log shows it, not only messages starting "Could not".
    def test_failed_lookup_shows_the_log(self):
        # The check moved into a didSet on metadataStatus itself, so every place that sets the status gets it (it opens the Metadata tab's Run Log).
        self.assertIn('metadataStatus.contains("See the Run Log")', APP)
        self.assertIn('openRunLog(forTab: "metadata")', APP)
        self.assertNotIn('metadataStatus.hasPrefix("Could not")', APP)
        self.assertIn('"The metadata operation failed. See the Run Log."', APP)

    # F4: Clear forgets typed names and trims like the x button, and the x button forgets edited chapters like Clear.
    def test_clear_and_x_forget_the_same_things(self):
        clear = body(APP, 'func clear() {')
        for needed in ('customNames.removeAll()', 'remuxRanges.removeAll()', 'editedChapters.removeAll()', 'alacOverrides.removeAll()'):
            self.assertIn(needed, clear)
        remove = body(APP, 'private func removeSources(_ removed: Set<URL>, discarding: Bool = false) {')
        for needed in ('customNames.removeValue', 'remuxRanges.removeValue', 'editedChapters.removeValue',
                       'chapterPictureChoice.removeValue', 'releaseChapterFolder(of: forgotten)'):
            self.assertIn(needed, remove)
        # The chapter forgetting sits behind the discarding flag, which only the x button sets.
        self.assertLess(remove.index('if discarding'), remove.index('editedChapters.removeValue'))
        self.assertIn('removeSources([source], discarding: true)', APP)

    # The queueing route must never forget chapters or release their picture folder: the new job owns it.
    def test_queueing_never_releases_the_chapter_folder(self):
        self.assertIn('removeSources(Set(jobs.map(\\.source)))', APP)
        self.assertNotIn('discarding: true)', APP.split('removeSources(Set(jobs.map(\\.source)))')[1].split('\n')[0])
        prepare = body(APP, 'private func prepareJobs(')
        self.assertNotIn('releaseChapterFolder', prepare)

    # F5: a refused file's reason is kept beside "Queue ready.".
    def test_refusal_is_not_overwritten(self):
        queue = body(APP, 'private func appendToQueue(_ ready: [URL]) {')
        self.assertIn('status.contains(" was not queued")', queue)
        self.assertIn('"Queue ready. \\($0)"', queue)


# Part 4: plain words.
class Wording(unittest.TestCase):
    # Numbers choose the singular or plural word.
    def test_no_job_file_input_with_brackets_in_the_remuxing_area(self):
        for source in (APP, LOSS):
            for word in ('job(s)', 'file(s)', 'input(s)'):
                self.assertNotIn(word, source)
        self.assertNotIn('video track(s)', APP)
        self.assertIn('count == 1 ? "job" : "jobs"', LOSS)
        # The Joining warning too.
        self.assertNotIn('frame(s) later', TRIM)

    # No decision or issue numbers in words the person reads.
    def test_no_decision_numbers_in_visible_text(self):
        for line in RULES.splitlines():
            if 'static let' in line and '"' in line:
                text = line.split('//')[0] if '"' in line.split('//')[0] else line
                self.assertNotRegex(text, r'\((?:D-\d+|#\d+)\)', line)

    # The words that were jargon or wrong.
    def test_replaced_words(self):
        for old in ('See the log.', 'is already in the Remux list.', 'Starting worker', 'FFmpeg media time', 'Muxed data', 'when a remux starts',
                    'The worker is still answering'):
            self.assertNotIn(old, APP + LOSS + (SRC / 'ProgressViews.swift').read_text(encoding='utf-8'), old)
        for new in ('"Starting…"', '"Video time done"', '"Written so far"', 'when a job starts', 'Input Files list',
                    'MOD, TOD) here, or click'):
            self.assertIn(new, APP, new)
        self.assertIn('"Switch between Time and Frame?"', (SRC / 'TrimUnitSwitch.swift').read_text(encoding='utf-8'))
        self.assertIn('The new file will keep frames', TRIM)
        self.assertIn('The job is still running', (SRC / 'ProgressViews.swift').read_text(encoding='utf-8'))

    # The folder line, queue arrows and the Run Log copy button.
    def test_small_tweaks(self):
        self.assertIn('You will be asked when you start.', APP)
        self.assertIn('FreeSpaceLabel(folder: folder)', body(APP, 'private var newJobDestination') if 'private var newJobDestination' in APP else APP)
        self.assertEqual(APP.count('.help("Move up")') + APP.count('.help("Move down")'), 2)
        self.assertIn('NSPasteboard.general.setString(transcript, forType: .string)', APP)

    # Warnings keep the normal text colour; only the icon is orange.
    def test_warning_text_is_not_orange(self):
        self.assertNotIn('Text(message).font(.caption).foregroundStyle(.orange)', TRIM)
        self.assertNotIn('foregroundStyle(.orange)  // small orange text', TRIM)
        self.assertNotIn('Text(note).font(.caption).foregroundStyle(.orange)', APP)


if __name__ == '__main__':
    unittest.main()
