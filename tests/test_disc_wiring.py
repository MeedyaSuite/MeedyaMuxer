# Disc wiring in the main window (#635, stage 6 task C): the menu item, the drop and Open With routes, the sheet, the queue branches for
# disc jobs and the guide topic, checked from the source text (the app is never launched).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""The File menu item and its shortcut, the one-item drop and Open With routes, the sheet and its guide button, the disc branches in the
queue (claims, edit, tools check, pencil), the rules addDiscJobs follows, and the words the guide's Discs topic may not use."""
# re finds names in the source text; Path builds file locations; unittest is the test framework.
import re
import unittest
from pathlib import Path
from swift_source import app_source

# The repository root and the files read as text.
ROOT = Path(__file__).resolve().parents[1]
APP = app_source()
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# The text from a marker to the next line that starts a member at the same four-space level (or the end).
def member(source, marker):
    start = source.index(marker)
    rest = source[start + len(marker):]
    end = re.search(r'\n    (?:///|// MARK|fileprivate func |private func |func |fileprivate var |private var |var |@Published)', rest)
    return rest[:end.start()] if end else rest


# The guide's Discs topic: from its heading to the next "## " topic.
DISCS = GUIDE.split('\n## Discs\n', 1)[1].split('\n## ', 1)[0]


# Source-level contract of the wiring.
class DiscWiring(unittest.TestCase):
    # Scenario: Shift-Command-O opens the sheet from the File menu, beside Open Files.
    def test_menu_item_and_shortcut(self):
        self.assertIn('Button("Open Disc or Disc Image…") { workflow.openDisc(nil) }', APP)
        self.assertRegex(APP, r'openDisc\(nil\) \}\s*\.keyboardShortcut\("o", modifiers: \[\.command, \.shift\]\)')

    # Scenario: a drop of one disc opens the sheet before any tab routing; Open With does the same; nothing else in them changes route.
    def test_drop_and_open_with(self):
        drop = member(APP, 'func dropFiles(')
        notify = drop[drop.index('group.notify'):]
        self.assertIn('self.openDisc(dropped[0])', notify)
        self.assertLess(notify.index('self.openDisc(dropped[0])'), notify.index('if target == .properties'))
        self.assertIn('dropped.count == 1', notify)
        opened = member(APP, 'fileprivate func openFiles(')
        self.assertIn('openDisc(urls[0])', opened)
        self.assertLess(opened.index('openDisc(urls[0])'), opened.index('intake('))  # the disc check comes before any folder is walked (D-531)
        self.assertIn('urls.count == 1', opened)

    # Scenario: Finder can offer MeedyaMuxer for ISO files, and the Info.plist entry stays small.
    def test_open_with_document_type(self):
        self.assertIn('<key>CFBundleTypeName</key><string>Disc image</string>', BUILD)
        self.assertIn('<array><string>iso</string></array>', BUILD)

    # Scenario: the sheet is shown from the window's own state, with the guide button and the missing-helper fallback.
    def test_sheet_and_guide_button(self):
        self.assertIn('.sheet(item: $workflow.discOpening)', APP)
        self.assertIn('GuideButton(topic: "Discs")', APP)
        self.assertIn('discs cannot be read', APP)
        self.assertIn('host: workflow.discHost', APP)

    # Scenario (F1): the sheet hangs on the main window with the other sheets, not on one tab's content, so Open Disc works on every
    # tab. The sheet must sit after the window's minimum-size line (the window level) and before the per-file options sheet.
    def test_the_sheet_belongs_to_the_main_window_not_to_the_properties_tab(self):
        # Exactly one place attaches it.
        self.assertEqual(APP.count('.sheet(item: $workflow.discOpening)'), 1)
        # The window-level modifiers: the minimum size, then the chapter sheet.
        window = APP.index('.frame(minWidth: 580, minHeight: 600, alignment: .topLeading)')
        sheet = APP.index('.sheet(item: $workflow.discOpening)')
        # After the minimum-size line and the chapter sheet, before the options sheet.
        self.assertGreater(sheet, APP.index('.sheet(item: $workflow.chapterTarget)', window))
        self.assertLess(sheet, APP.index('.sheet(item: $workflow.editor)', window))
        # The Properties content (which only exists while that tab is chosen) no longer holds it.
        properties = APP[APP.index('PropertiesTextView(text: propertiesText'):window]
        self.assertNotIn('discOpening', properties.split('.sheet(item: $blackBarsOpening)')[0])

    # Scenario: the queue branches for a disc job are all present and the disc job has no Edit.
    def test_queue_branches(self):
        self.assertRegex(member(APP, 'private func claimWants('), r'case \.discSave: what = "a disc save"')
        self.assertIn('case .discSave:', member(APP, 'func editPendingJob('))
        self.assertIn('cannot be edited', member(APP, 'func editPendingJob('))
        self.assertIn('job.jobKind != .lookupTag && job.jobKind != .discSave', APP)
        self.assertEqual(APP.count('case .discSave'), 2)
        run = APP[APP.index('private func startRun('):]
        self.assertIn('job.jobKind == .discSave, !(await checkTools(script))', run)
        self.assertLess(run.index('job.jobKind == .discSave, !(await checkTools(script))'), run.index('success = await run('))
        self.assertIn('Stop saving from the disc?', APP)
        self.assertIn('The unfinished file is removed. The disc is not changed.', APP)

    # Scenario: adding follows the queue's rules and never replaces a file or moves anything to the Bin.
    def test_add_disc_jobs_rules(self):
        body = member(APP, 'fileprivate func addDiscJobs(')
        for needed in ('QueueJobRules.clash(', 'claimRefusal(', 'reservedDestinations', 'canChangeWaitingJobs', 'askTimeMachineSoon(',
                       'jobKind: .discSave', 'trashesSourceAfterExport: false', 'replacesOriginal: false'):
            self.assertIn(needed, body, needed)
        self.assertNotIn('trashesSourceAfterExport: true', body)
        self.assertNotIn('replacesOriginal: true', body)
        self.assertIn('is already being saved by a job in the queue.', body)
        # One disc job is stored with the image's own path or the volume name, never a mount path.
        self.assertIn('request.source.queueURL', body)

    # Scenario: the guide's Discs topic says what it must and nothing about getting round protection.
    def test_guide_topic(self):
        for needed in ('Shift-Command-O', 'right to use the disc or image', 'only discs without copy protection',
                       'The picture subtitles of a DVD go into an MP4 as pictures, as text, or both', 'the disc is saved as MKV instead', 'never ejects one',
                       'A disc job has no Edit'):
            self.assertIn(needed, DISCS, needed)
        text = DISCS.replace('It does not remove copy protection', '')
        for banned in ('decrypt', ' rip', 'ripper', 'MakeMKV', 'AnyDVD', 'libdvdcss', 'libaacs', 'HandBrake', 'backup tool',
                       'another program', 'workaround', 'bypass', 'circumvent'):
            self.assertNotIn(banned.lower(), text.lower(), banned)

    # Scenario: the guide no longer says that taking out a protection folder would change the result.
    def test_guide_says_nothing_about_a_protection_folder(self):
        self.assertNotIn('protection folder', DISCS)
        self.assertNotIn('shows as Source missing.', DISCS)
        self.assertIn('stop, save nothing and say what is missing', DISCS)

    # Scenario: a disc dropped on the Properties tab still gets its report; the disc sheet is not opened from there.
    def test_drop_on_properties_is_not_taken(self):
        drop = member(APP, 'func dropFiles(')
        line = [row for row in drop.splitlines() if 'self.openDisc(dropped[0])' in row][0]
        self.assertIn('target != .properties', line)

    # Scenario: opening the sheet while another window is open says so plainly instead of being lost.
    def test_open_disc_waits_for_other_windows(self):
        body = member(APP, 'fileprivate func openDisc(')
        for needed in ('editor == nil', 'trimming == nil', 'trimmingRemux == nil', 'chapterTarget == nil', '!blackBarsShowing',
                       'Close the other window first'):
            self.assertIn(needed, body, needed)
        self.assertIn('workflow.blackBarsShowing', APP)

    # Scenario: a disc in a drive is queued by its name in a token path; the real mount is found only when the job is checked.
    def test_volume_jobs_keep_the_name_not_the_mount(self):
        self.assertIn('request.source.queueURL', member(APP, 'fileprivate func addDiscJobs('))
        self.assertNotIn('request.source.inputURL', member(APP, 'fileprivate func addDiscJobs('))
        model = (ROOT / 'src' / 'apple' / 'DiscModel.swift').read_text(encoding='utf-8')
        store = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertIn('static let volumeToken = "/disc-volume:"', model)
        self.assertIn('static let volumeToken = "/disc-volume:"', store)
        self.assertIn('FileFacts.resolved($0.path)', member(APP, 'private func claimWants('))

    # Scenario: the sheet cannot add twice after it closed, a hung final check is stopped, and the picture folder goes only after the helper.
    def test_sheet_model_guards(self):
        model = (ROOT / 'src' / 'apple' / 'DiscSheetModel.swift').read_text(encoding='utf-8')
        self.assertIn('!closed && phase == .ready', model)
        self.assertIn('!closed && phase == .scenes', model)
        self.assertIn('guard !closed, canAddVersions', model)
        self.assertIn('guard !closed, let folder', model)
        self.assertIn('checkWaitNanoseconds: UInt64 = 20_000_000_000', model)
        self.assertIn('DiscTexts.checkTimedOut', model)
        stop = model.split('func stop() {', 1)[1]
        self.assertLess(stop.index('await waiting?.value'), stop.index('removeItem(at: folder)'))
        self.assertNotIn('parentChildNames: siblings', (ROOT / 'src' / 'apple' / 'DiscModel.swift').read_text(encoding='utf-8'))

    # Scenario: the old guide sentences that stopped being true are gone.
    def test_stale_guide_lines_are_gone(self):
        self.assertNotIn('Blu-ray playlists (MPLS) are not supported.', GUIDE)
        self.assertNotIn('Joining a title needs its IFO files, which is not supported yet.', GUIDE)
        self.assertIn('A disc job has no Edit either', GUIDE)


if __name__ == '__main__':
    unittest.main()
