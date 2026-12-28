# Deleting chapters and the "Some chapter details would not be kept" box (build 84, packages P14 and P15, D-346, D-347).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html
"""Source-rule tests (the Swift files are read as text) plus a worker check that a list shaped like the result of a
delete has no gap problem. The Swift behaviour itself is tested in tests/chapter_session_check.swift (modes `delete`
and `losses`, run by tests/test_chapter_editor_session.py). Nothing here opens the app."""
# Path builds file paths.
from pathlib import Path
# sys extends the import path.
import sys
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# unittest is the test framework.
import unittest

# The repository root.
ROOT = Path(__file__).resolve().parents[1]
# The worker source folder is not a package, so add it to the import path first.
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
# The code under test.
import chapters


# Reads one source file as text.
def source(name):
    # UTF-8 text of src/<name>.
    return (ROOT / 'src' / src_folder(name) / name).read_text(encoding='utf-8')


# Protects P14 (D-346): the delete path uses the one pure rule, once, and the worker sees no gap afterwards.
class DeleteRules(unittest.TestCase):
    # Scenario: read the model. A failure means the single delete no longer goes through the gap-closing rule.
    def test_the_document_removal_uses_the_list_rules(self):
        # The model source.
        text = source('ChapterModel.swift')
        # The pure rule exists.
        self.assertIn('enum ChapterListRules', text)
        # Both the several-at-once removal and the single removal use it.
        self.assertIn('ChapterListRules.removing(', text)
        self.assertIn('return removeChapters([path])', text)
        # An ordered set is cut only (the rule is told it is not plain).
        self.assertIn('plain: !ordered', text)

    # Scenario: read the session. A failure means a several-chapter delete may take more than one Undo step.
    def test_the_session_removes_chapters_in_one_change(self):
        # The session source.
        text = source('ChapterEditor.swift')
        # The several-chapter entry exists.
        start = text.index('func remove(chapters paths: [ChapterPath])')
        # Its body is cut at the next function.
        body = text[start:text.index('/// Copy a chapter or a set next to itself.', start)]
        # Exactly one change(...) call, so exactly one Undo step.
        self.assertEqual(body.count('change('), 1)

    # Scenario: a list as the delete leaves it, checked by the worker for MKV and MP4. A failure means the delete result
    # would raise an overlap, same-start or "gap closed" note.
    def test_a_list_after_a_delete_has_no_gap_problem(self):
        # One chapter in the worker's shape.
        def chapter(start, end=None):
            # A plain generated-name chapter.
            return {'uid': 0, 'start': start, 'end': end, 'hidden': False, 'enabled': True,
                    'names': [{'name': 'Chapter 1', 'language': 'en'}], 'children': []}
        # The owner's case: 0.083 s and 1.626 s, the first deleted, so the next one starts at 0.083 s.
        edition = {'uid': 0, 'default': True, 'hidden': False, 'ordered': False, 'names': [], 'readOnly': False,
                   'chapters': [chapter(83_000_000, 5_000_000_000), chapter(5_000_000_000)]}
        # The document in the worker's shape.
        document = {'editions': [edition], 'origin': 'mkv'}
        # The worker's own check for a ten second file.
        codes = [p['code'] for p in chapters.check(document, 'mkv', duration=10 * 10 ** 9)]
        # Nothing about overlap or the same start.
        self.assertNotIn('overlap', codes)
        self.assertNotIn('same-start', codes)
        # MP4 notes: no "gap" line.
        phrases, notes = chapters.losses_for(document, 'mp4')
        self.assertFalse([n for n in notes if 'gap' in n.lower()], notes)


# Protects P15 (D-347): only cosmetic losses skip the box, through the rule that already existed.
class CosmeticBox(unittest.TestCase):
    # Scenario: read the session. A failure means the box shows for cosmetic-only items again, or the test of which items
    # are cosmetic was changed instead of reused.
    def test_the_box_is_skipped_only_through_the_existing_cosmetic_rule(self):
        # The session source.
        text = source('ChapterEditor.swift')
        # The decision is one named function that reuses LossNotice.onlyCosmetic.
        self.assertIn('static func needsLossBox(_ losses: [LossItem]) -> Bool { !losses.isEmpty && !LossNotice.onlyCosmetic(losses) }', text)
        # The box is shown only when it says so.
        self.assertIn('if Self.needsLossBox(reply.losses, purpose: purpose) {', text)
        # The items stay in the checks area: the reply is returned whole.
        self.assertNotIn('reply.losses = []', text)
        # Which items count as cosmetic is untouched.
        notice = source('LossNotice.swift')
        self.assertIn('!items.isEmpty && items.allSatisfy { $0.severity == .cosmetic }', notice)
        # An unknown severity word still becomes playback (so it is asked about).
        self.assertIn('LossSeverity(rawValue: word) ?? .playback', notice)


# Run the tests when the file is started directly.
if __name__ == '__main__':
    # unittest.main discovers and runs the classes above.
    unittest.main()


# Protects D-369: the remux editor fills missing chapter ends once, when the list loads, and an in-place edit never does.
class FilledEndsSource(unittest.TestCase):
    # Scenario: read the editor source. A failure means the fill was moved or now also runs for an in-place edit.
    def test_only_a_new_output_is_filled_and_not_as_an_edit(self):
        # The editor source.
        text = source('ChapterEditor.swift')
        # The fill is chosen by the purpose: only .newOutput.
        self.assertIn('if case .newOutput = purpose { fresh = ChapterListRules.filledEnds(in: reply.document, fileEnd: reply.info.duration) } else { fresh = reply.document }', text)
        # The file's own list is the filled one, so the window is not "changed".
        self.assertIn('fileDocument = fresh', text)
        # The working list starts from it, with chapters chosen earlier winning.
        self.assertIn('document = starting ?? fresh', text)
        # The rule itself is pure and lives in the model.
        self.assertIn('static func fillingEnds(', source('ChapterModel.swift'))


# Protects the review of #555: a stale automatic picture is dropped by the per-file effective value, not the global setting.
class StalePictureUsesPerFileSwitch(unittest.TestCase):
    # Scenario: read the session's move rule. A failure means the message could promise a picture the per-file 'off' will not make.
    def test_setTimes_uses_makesPictures(self):
        text = source('ChapterEditor.swift')
        start = text.index('var droppedAutomatic = false')
        rule = text[start:start + 400]
        self.assertIn('makesPictures', rule)
        self.assertNotIn('ChapterPictureSettings.automatic', rule)
