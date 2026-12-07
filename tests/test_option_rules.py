# WP3 of issue #388: the pure rules that say whether a Remuxing option can change anything for a file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so no panel was looked at. What is checked is the part that can be:
src/OptionApplicability.swift is built with tests/option_rules_check.swift (no window is opened) and run in its `rules`
mode (fixed cases for every option row, the batch rule and `effective`) and in its `facts` mode (a worker inspection
read the way the app reads it). The source rules at the end check that the file stays pure and is in the build list.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SWIFTC = shutil.which('swiftc')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
RULES = (ROOT / 'src' / 'OptionApplicability.swift').read_text(encoding='utf-8')
# The files the check program needs besides its own: Lenient (LossNotice), companion plans and their settings protocol.
FILES = ('LossNotice.swift', 'CompanionPlans.swift', 'SettingsStore.swift', 'OptionApplicability.swift')

# An inspection as the new worker is meant to send it: an English subtitle (stream 3) and an English CEA-608 track.
INSPECTION = {
    'capabilities': ['video', 'motion-video', 'audio', 'subtitle', 'cea-source'],
    'container': 'MP4',
    'ceaPlans': {
        'embedded': 'absent',
        '608': {'from': [], 'skipped': {'3': 'already has a CEA-608 track in its language'},
                'kinds': {'3': 'text'}, 'covered': ['English']},
        '708': {'from': [3], 'skipped': {}, 'kinds': {'3': 'text'}},
    },
    'aacPlan': {'withChanges': ['eng 2.0'], 'withoutChanges': ['eng 2.0']},
    'videoHdr': [{'stream': 0, 'track': 1, 'summary': 'SDR', 'eligible': [], 'reasons': {}}],
}


def app_sources():
    """The Swift files BuildApp.command builds into the app, in its order."""
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    return re.findall(r'"\$sources/([A-Za-z]+\.swift)"', line)


@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RulesProgram(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name).resolve()
        cls.program = cls.folder / 'option-rules-check'
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-module-cache-path', str(cls.folder / 'cache'), *[str(ROOT / 'src' / name) for name in FILES],
             str(ROOT / 'tests' / 'option_rules_check.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=600)
        if built.returncode:
            raise RuntimeError(built.stderr[-3000:])

    def run_check(self, *arguments):
        """Runs the check program and returns the finished process."""
        return subprocess.run([str(self.program), *arguments], capture_output=True, text=True, timeout=120)

    def test_the_fixed_cases_of_every_rule_pass(self):
        done = self.run_check('rules')
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])
        self.assertTrue(done.stdout.strip().endswith('PASSED'), done.stdout[-1000:])

    def facts(self, inspection, format_name):
        """The answers for every option, from an inspection written to a file the way the worker prints it."""
        path = self.folder / 'inspection.json'
        path.write_text(json.dumps(inspection), encoding='utf-8')
        done = self.run_check('facts', str(path), format_name)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        return json.loads(done.stdout.splitlines()[0])

    def test_an_inspection_with_english_608_already_present_greys_608_but_not_708(self):
        answers = self.facts(INSPECTION, 'MP4')
        self.assertEqual(answers['cea608']['state'], 'doesNotApply')
        self.assertIn('already has a CEA-608 track in its language (English)', answers['cea608']['text'])
        self.assertEqual(answers['cea708']['state'], 'applies')

    def test_the_other_options_follow_the_same_inspection(self):
        answers = self.facts(INSPECTION, 'MP4')
        self.assertEqual(answers['renameVideo']['state'], 'applies')
        self.assertEqual(answers['audioChanges']['state'], 'doesNotApply')  # same AAC with or without changes
        self.assertEqual(answers['aac']['state'], 'applies')
        self.assertEqual(answers['replaceSources']['state'], 'applies')  # MP4 to MP4
        self.assertEqual(answers['trashSource']['state'], 'doesNotApply')  # replacing already trashes
        self.assertEqual(answers['pictureShape']['state'], 'doesNotApply')  # MKV only
        self.assertEqual(answers['channels']['state'], 'doesNotApply')  # one channel
        self.assertEqual(answers['hdr:strip-dv']['state'], 'doesNotApply')

    def test_an_older_worker_inspection_leaves_everything_enabled_that_it_cannot_judge(self):
        older = {'capabilities': ['video', 'audio', 'subtitle', 'cea-source'], 'container': 'MP4'}
        answers = self.facts(older, 'MP4')
        for name in ('renameVideo', 'cea608', 'cea708', 'aac', 'audioChanges', 'trickplay'):
            self.assertNotEqual(answers[name]['state'], 'doesNotApply', name)

    def test_an_inspection_of_an_unexpected_shape_is_read_as_absent_not_as_a_failure(self):
        odd = {'capabilities': ['audio'], 'ceaPlans': 'nonsense', 'aacPlan': [1], 'companionPlans': 7, 'programmes': 'x'}
        answers = self.facts(odd, 'MKV')
        self.assertEqual(answers['aac']['state'], 'unknown')

    def test_mkv_with_embedded_captions_says_so(self):
        mkv = {'capabilities': ['video', 'motion-video', 'subtitle', 'embedded-cea'], 'container': 'MKV', 'ceaPlans': {}}
        answers = self.facts(mkv, 'MKV')
        self.assertEqual(answers['cea608']['text'], 'Embedded CEA was detected and stays with the copied video.')


APP = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


def body_of(name, source=APP):
    """The text of one declaration in the app file, from its line to the next top-level `}` at column 0."""
    start = source.index(name)
    end = source.index('\n}\n', start)
    return source[start:end]


class WiringRules(unittest.TestCase):
    """WP4: the panels ask the rules; nothing is decided by a check left in a view. Source-level, as the window is not opened."""

    def test_every_option_row_in_the_panel_goes_through_the_rules(self):
        panel = body_of('private struct QueueOptionControls')
        for rule in ('.renameVideo', '.renameAudio', '.renameSubtitles', '.keepSubtitles', '.cea608', '.cea708', '.aac',
                     '.audioChanges', '.alac', '.flac', '.replaceSources', '.trashSource', '.package', '.lookup',
                     '.catalogArtwork', '.trickplay'):
            self.assertIn(rule, panel, rule)

    def test_the_view_local_checks_the_rules_replaced_are_gone(self):
        panel = body_of('private struct QueueOptionControls')
        for gone in ('ceaUnavailableReason', 'hdrUnavailableReason', 'sameFormat', 'mediaTypes.contains("video")',
                     'mediaTypes.contains("audio")', 'mediaTypes.contains("subtitle")', 'mediaTypes.contains("companion-alac")'):
            self.assertNotIn(gone, panel, gone)
        self.assertNotIn('hasSameFormat', APP)
        self.assertNotIn("HDR conversion can't be combined", APP)  # the words live in OptionRules.hdrWithCEA only

    def test_a_greyed_option_is_unticked_but_the_stored_choice_is_never_written(self):
        panel = body_of('private struct QueueOptionControls')
        self.assertIn('options[keyPath: key] && answer.enabled', panel)  # shown unticked
        # The only writes are the person's own click (the binding setter); nothing assigns false.
        self.assertNotRegex(panel, r'options\.[A-Za-z0-9]+\s*=\s*false')
        self.assertNotRegex(panel, r'options\[keyPath: key\]\s*=\s*false')

    def test_a_note_is_shown_only_when_the_rules_give_text(self):
        panel = body_of('private struct QueueOptionControls')
        self.assertIn('if let text = answer.caption', panel)
        judge = body_of('private func fileJudge')
        self.assertIn('caption: answer.text', judge)

    def test_the_job_and_the_row_summary_use_the_effective_choices(self):
        jobs = body_of('private func prepareJobs')
        self.assertIn('selected.effective(for: info, trimmed: trimmed)', jobs)
        summary = body_of('func queueSummary(for source: URL)')
        self.assertIn('.effective(for: info', summary)
        self.assertIn('OptionRules.effective(choice()', body_of('func effective(for info: QueueInspection'))

    def test_the_effective_copy_only_switches_choices_off(self):
        copy = body_of('func effective(for info: QueueInspection')
        for line in re.findall(r'copy\.[A-Za-z0-9]+ = (\w+)', copy):
            self.assertEqual(line, 'false')

    def test_batch_defaults_judge_the_files_that_use_them(self):
        batch = body_of('fileprivate func batchJudge()')
        self.assertIn('usesDefaults: overrides[source] == nil', batch)
        self.assertIn('OptionRules.batchApplicability', batch)
        self.assertIn('judge: workflow.batchJudge()', APP)

    def test_the_edit_options_sheet_knows_about_a_trim(self):
        self.assertIn('trimmed: workflow.trimRange(selection.source) != nil', APP)
        self.assertIn('inspection.optionFacts(trimmed:', body_of('private struct QueueFileEditor'))

    def test_picture_shape_and_speaker_setting_are_greyed_by_the_rules(self):
        editor = body_of('private struct QueueFileEditor')
        self.assertIn('.disabled(!judge(.pictureShape).enabled)', editor)
        self.assertIn('.disabled(!judge(.speakerFallback).enabled)', editor)

    def test_the_inspection_is_read_a_second_time_into_the_facts(self):
        self.assertIn('result.facts = try? JSONDecoder().decode(OptionFacts.self, from: data)', APP)


class SourceRules(unittest.TestCase):
    def test_the_file_is_in_the_build_list_and_does_not_use_windows_or_settings(self):
        self.assertIn('OptionApplicability.swift', app_sources())
        for word in ('import SwiftUI', 'import AppKit', 'UserDefaults', 'NSAlert'):
            self.assertNotIn(word, RULES, word)

    def test_the_rules_never_clear_a_stored_choice(self):
        # `effective` returns a copy; no rule may write to `options.` (the stored choice) at all.
        self.assertNotIn('options.', re.sub(r'//.*', '', RULES))

    def test_the_file_has_the_header_and_a_doc_comment_before_every_function(self):
        self.assertIn('Copyright © 2026 MWBM Partners. All rights reserved.', RULES.splitlines()[1])
        lines = RULES.splitlines()
        for number, line in enumerate(lines):
            if re.match(r'\s*(private |static |fileprivate )*(func|struct|enum) ', line):
                before = [candidate.strip() for candidate in lines[max(0, number - 4):number]]
                self.assertTrue(any(candidate.startswith('///') or candidate.startswith('/// ') for candidate in before)
                                or line.strip().startswith('enum CodingKeys'), f'no /// before line {number + 1}: {line}')

    def test_only_vetted_links_are_used(self):
        links = (ROOT / 'docs' / 'code-reference-links.md').read_text(encoding='utf-8')
        for link in re.findall(r'https://\S+', RULES):
            self.assertIn(link.rstrip('.,)'), links, link)


if __name__ == '__main__':
    unittest.main()
