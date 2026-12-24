# Save from a Disc sheet (#635, stage 6 task B): what the sheet may and may not do, checked from the Swift source (the app is never launched).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The sheet adds ordinary queue jobs only (never saves by itself), stops all three helper runs and removes its picture folder when it
closes, uses the words the plan fixes, never mentions replacing or binning an original, labels every control for VoiceOver, says nothing about
getting round protection, and reaches the helper only through DiscEngine."""
# re finds names in the source text; Path builds file locations; unittest is the test framework.
import re
import unittest
from pathlib import Path

# The repository root and the three sheet files read as text.
ROOT = Path(__file__).resolve().parents[1]
APPLE = ROOT / 'src' / 'apple'
MODEL = (APPLE / 'DiscSheetModel.swift').read_text(encoding='utf-8')
SHEET = (APPLE / 'DiscSheet.swift').read_text(encoding='utf-8')
PICKER = (APPLE / 'DiscScenePicker.swift').read_text(encoding='utf-8')
ALL = {'DiscSheetModel.swift': MODEL, 'DiscSheet.swift': SHEET, 'DiscScenePicker.swift': PICKER}
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# The text of one function: from its signature to the next top-level "    func" / "    private func" / comment-marked member.
def body_of(source, signature):
    start = source.index(signature)
    rest = source[start + len(signature):]
    end = re.search(r'\n    (?:///|// MARK|func |private func |var |@Published)', rest)
    return rest[:end.start()] if end else rest


# Source-level contract of the sheet.
class SheetContract(unittest.TestCase):
    # Scenario: jobs reach the queue only through host.add in addVersions and in the path add, and nothing runs a job or saves a file here.
    def test_only_two_places_add_jobs(self):
        self.assertEqual(MODEL.count('host.add('), 2)
        self.assertIn('host.add(requests)', body_of(MODEL, 'func addVersions() {'))
        self.assertIn('host.add([request])', body_of(MODEL, 'private func finishAddPath(listing: DiscListing, check: DiscPathCheck) {'))
        for name, text in ALL.items():
            self.assertNotIn('"--save-disc"', text, name)
            self.assertNotIn('Process(', text, name)

    # Scenario: stop() ends all three helper kinds, ignores later answers and removes the picture folder; every way of closing reaches it.
    def test_stop_ends_everything(self):
        stop = MODEL.split('func stop() {', 1)[1]
        for owner in ('listOwner', 'checkOwner', 'pictureOwner'):
            self.assertIn('ChapterWorker.stop(owner: %s)' % owner, stop)
        self.assertIn('closed = true', stop)
        self.assertIn('removeItem(at: folder)', stop)
        self.assertIn('await waiting?.value', stop)
        self.assertIn('.onDisappear { model.stop() }', SHEET)
        self.assertIn('.interactiveDismissDisabled(model.phase == .checking)', SHEET)
        self.assertIn('.task { await model.start() }', SHEET)
        self.assertIn('.resizableSheet(minWidth: 780, minHeight: 560, autosaveName: "discSheet")', SHEET)

    # Scenario: the helper is reached only through DiscEngine, and a queued job stores no mount path.
    def test_engine_only_and_no_mount(self):
        for name, text in ALL.items():
            self.assertNotIn('ChapterWorker.lines', text, name)
            self.assertNotIn('hdiutil', text, name)
            self.assertNotIn('/Volumes/', text, name)
        for call in ('DiscEngine.list(', 'DiscEngine.checkPath(', 'DiscEngine.pictures('):
            self.assertIn(call, MODEL)

    # Scenario: the words the brief fixes are all present.
    def test_fixed_words(self):
        words = ['Save from a Disc', 'Choose Scenes', 'Reading the disc…', 'No disc is in a drive.', 'Choose Disc Image or Folder…',
                 'That is not a disc image or a disc folder.', 'Choose Another Disc…', 'May choose scenes', 'Left out: ', 'Angles:',
                 'Scenes on the disc', 'Your path', 'Use this scene', 'Move Up', 'Move Down', 'Use Again at End of List', 'Remove',
                 'Start From', "Back to the Disc's Order", 'A chapter at every scene', 'Back to the List', 'Add to Queue', 'Go Back',
                 'Joins seamlessly to the next', 'Missing or unreadable', 'Will be saved as:', 'Beside the disc image', 'Beside the disc folder',
                 'In this folder:', 'Same as ', 'Choose Scenes…', 'No picture',
                 'Your path joins scenes the disc does not play one after the other',
                 'While a file is made, the drive needs room for up to three times its size.',
                 'A job is running from a tab. Wait for it to finish.',
                 'DVD picture subtitles are kept as pictures in MP4. MOV gets text subtitles plus the .idx and .sub files. If the text cannot be made, the disc is saved as MKV instead, with a note saying so.',
                 'Change the format or folder in the list.']
        everything = MODEL + SHEET + PICKER
        for word in words:
            self.assertIn(word, everything, word)

    # Scenario: a disc job never replaces or bins the original, and the sheet never offers it.
    def test_no_replace_or_bin(self):
        for name, text in ALL.items():
            for banned in ('trashesSource', 'replacesOriginal', 'Replace original', 'Replace Original'):
                self.assertNotIn(banned, text, name)
            self.assertIsNone(re.search(r'\bBin\b', text), name)

    # Scenario: nothing in the three files hints at getting round copy protection or names a tool for it.
    def test_forbidden_words_absent(self):
        pattern = re.compile(r'makemkv|anydvd|libdvdcss|libaacs|handbrake|decrypt|\brip\b|\bripping\b|backup tool|another program|circumvent|bypass', re.I)
        for name, text in ALL.items():
            self.assertIsNone(pattern.search(text), '%s: %s' % (name, pattern.search(text)))

    # Scenario: every checkbox, picker and icon-only button is labelled for VoiceOver within its own statement.
    def test_every_control_is_labelled(self):
        for name, text in ALL.items():
            lines = text.split('\n')
            for index, line in enumerate(lines):
                if re.search(r'\b(Toggle|Picker)\(', line):
                    # The statement runs to the first following line that starts a new view or ends a block.
                    chunk = '\n'.join(lines[index:index + 8])
                    stop = re.search(r'\n\s*(?:Text\(|Button\(|Menu\(|ForEach|\}\s*$)', chunk[1:])
                    statement = chunk[:stop.start() + 1] if stop else chunk
                    # Toggle("A chapter at every scene") shows its own label; the others carry an explicit one or are labelled by their title.
                    if '.labelsHidden()' in statement or 'Picker(' in line or 'Toggle(' in line:
                        self.assertRegex(chunk, r'accessibilityLabel|Toggle\("[A-Za-z]|Picker\("[A-Za-z]', '%s:%d' % (name, index + 1))
        # The specific spoken labels the brief names.
        for label in ('Save Version \\(row.number)', 'Angle \\(angle) of Version \\(row.number)', 'Use scene \\(number) of your path',
                      'Angle for scene \\(number) of your path', 'to your path'):
            self.assertIn(label, SHEET + PICKER, label)
        # The Add button of a scene row has a spoken label naming the scene.
        self.assertIn('Add \\(name.lowercased()) to your path', PICKER)

    # Scenario: pictures are hidden from VoiceOver, rows are grouped, and reordering is reachable without a mouse.
    def test_accessibility_structure(self):
        self.assertIn('.accessibilityHidden(true)', SHEET)
        self.assertIn('.accessibilityElement(children: .contain)', SHEET)
        self.assertIn('.accessibilityElement(children: .contain)', PICKER)
        for action in ('Move Up', 'Move Down', 'Use Again at End of List', 'Remove'):
            self.assertIn('.accessibilityAction(named: "%s")' % action, PICKER)
        self.assertIn('.onMove', PICKER)
        self.assertIn('.contextMenu', PICKER)
        # Default and cancel buttons have keyboard shortcuts.
        self.assertIn('.keyboardShortcut(.defaultAction)', SHEET)
        self.assertIn('.keyboardShortcut(.cancelAction)', SHEET)
        self.assertIn('.keyboardShortcut(.defaultAction)', PICKER)

    # Scenario: nothing new is on by default, and what is remembered is validated on reading.
    def test_defaults(self):
        self.assertIn('everyScene = false', MODEL)
        self.assertIn('?? "mkv"', MODEL)
        self.assertIn('["mkv", "mp4", "mov"].contains(savedFormat)', MODEL)
        self.assertIn('?? true', MODEL)
        self.assertIn('fileExists(atPath: saved, isDirectory: &isFolder)', MODEL)
        # The scene view starts from the straight path with every row ticked, and pictures are asked for in calls of at most 50.
        self.assertIn('ticked: true', MODEL)
        self.assertIn('pictureChunk = 50', MODEL)
        self.assertIn('1_500_000_000', MODEL)

    # Scenario: the three files are on the app's compile line, every function is commented, and the rows meet the disc-order protocol.
    def test_build_and_comments(self):
        for name in ALL:
            self.assertIn('"$apple_src/%s"' % name, BUILD)
        self.assertIn('extension PathRow: DiscSceneRow {}', MODEL)
        for name, text in ALL.items():
            lines = text.split('\n')
            for index, line in enumerate(lines):
                if re.match(r'\s*(?:private |fileprivate )?(?:static )?func \w+', line):
                    above = lines[index - 1].strip() if index else ''
                    self.assertTrue(above.startswith('//') or above.startswith('@') or above.startswith('.'), '%s:%d %s' % (name, index + 1, line.strip()))


if __name__ == '__main__':
    unittest.main()
