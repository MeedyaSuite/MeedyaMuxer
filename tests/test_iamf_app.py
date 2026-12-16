# Pins for the app side of the Eclipsa Audio (IAMF) copy (D-309, D-312): the tick box, the settings, the notice and the job.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""These tests read the Swift source and the guide as text, like their neighbours, because the app's views and queue are
private to the app file and cannot be built into a small program. The rules and the notice words are run for real by
tests/option_rules_check.swift (see test_option_rules.py). Nothing here plays a file on an IAMF player or clicks a window."""
# re finds blocks of source text.
import re
# The test framework.
import unittest
# Path builds file names.
from pathlib import Path

# The repository folder.
ROOT = Path(__file__).resolve().parents[1]
# The app source, the rules file, the dialog file, the worker and the guide.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
RULES = (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')
DIALOG = (ROOT / 'src' / 'apple' / 'LossNotice.swift').read_text(encoding='utf-8')
WORKER = (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8')
GUIDE = (ROOT / 'docs' / 'USER_GUIDE.md').read_text(encoding='utf-8')
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')


# Returns the text of one Swift declaration from its first line to the next line that closes it at the same indent.
def block(text, start_pattern):
    match = re.search(start_pattern, text)
    assert match, start_pattern
    indent = re.match(r'\s*', text[text.rfind('\n', 0, match.start()) + 1:]).group(0)
    end = text.find('\n' + indent + '}', match.end())
    return text[match.start():end]


# Protects the Settings, Audio choices: no AAC choice (D-312), a safe default and the two worker environment names.
class SettingsPins(unittest.TestCase):
    # Scenario: the picker offers exactly follow, lossless and lossy, with follow as the default, and no AAC choice.
    def test_sound_coding_choices_have_no_aac(self):
        # Only the array itself: the text after it holds other settings (such as the AAC quality) that are not choices here.
        choices = block(APP, r'static let iamfCodingChoices').split('\n    // ')[0]
        self.assertEqual(re.findall(r'\("(\w+)", "', choices), ['follow', 'lossless', 'lossy'])
        self.assertNotIn('AAC', choices)
        self.assertIn('@AppStorage(Self.iamfCodingKey) private var iamfCoding = "follow"', APP)
        self.assertIn('Picker("IAMF sound coding"', APP)
        self.assertIn('Follow the source (default)', APP)
        self.assertIn('Always lossless', APP)

    # Scenario: the approximate-speaker-mix setting is off unless the owner switches it on.
    def test_approximate_mixes_are_off_by_default(self):
        self.assertIn('@AppStorage(Self.iamfApproximateKey) private var iamfApproximate = false', APP)
        self.assertIn('as? Bool ?? false // never written means off', APP)
        self.assertIn('Toggle("Allow approximate speaker mixes from Atmos and DTS:X", isOn: $iamfApproximate)', APP)

    # Scenario: the worker gets both choices in the settings pipe (jobs) and in the environment (inspection has no pipe),
    # and the worker reads both. A failure means the plan shown and the job made could disagree with Settings.
    def test_worker_receives_both_choices(self):
        self.assertIn('workerSettings["iamfCoding"] = AudioSettings.iamfCoding', APP)
        self.assertIn('workerSettings["iamfApproximate"]', APP)
        self.assertIn('environment.merge(iamfEnvironment) { _, new in new }', APP)
        self.assertIn('environment.merge(AudioSettings.iamfEnvironment) { _, new in new }', APP)
        for name in ('MEEDYA_IAMF_CODING', 'MEEDYA_IAMF_APPROXIMATE'):
            self.assertIn(name, APP)
            self.assertIn(name, WORKER)
        self.assertIn("settings.get('iamfCoding')", WORKER)
        self.assertIn("'iamfApproximate' in settings", WORKER)


# Protects the option: off by default, switched off by the rules, shown in both panels.
class OptionPins(unittest.TestCase):
    # Scenario: the tick is off by default in the stored options and in the rules' own choice.
    def test_off_by_default(self):
        self.assertRegex(APP, r'var iamf = false\n')
        self.assertIn('var iamf = false // default off', RULES)

    # Scenario: the stored tick goes through the pure rules like its neighbours, and a copy of the options switches it off.
    def test_wired_through_the_rules(self):
        self.assertIn('iamf: iamf,', APP)
        self.assertIn('if !sent.iamf { copy.iamf = false }', APP)
        self.assertIn('gate(.iamf, \\.iamf)', RULES)
        self.assertIn('case .iamf:', RULES)
        # The capability word is the worker's.
        self.assertIn("'iamf-create'", (ROOT / 'src' / 'engine' / 'remux_helper.py').read_text(encoding='utf-8'))
        self.assertIn('static let capability = "iamf-create"', RULES)

    # Scenario: the tick box is in the video panel and the audio-export panel, with the owner's wording.
    def test_row_in_both_panels(self):
        self.assertEqual(APP.count('option("Also make an Eclipsa Audio (IAMF) copy", \\.iamf, .iamf,'), 2)

    # Scenario: the row summary says so when the copy will be made.
    def test_row_summary_mentions_the_copy(self):
        self.assertEqual(APP.count('choices.append("IAMF copy: " + IAMFCopy.kindWords(plan.kind))'), 2)


# Protects the job: its own worker job, the name, the agreement, and the order in the queue.
class JobPins(unittest.TestCase):
    # Scenario: the job carries the `iamf` key the worker dispatches on, and `agreed` only for a copy that needs it.
    def test_job_shape(self):
        job = block(APP, r'private struct IAMFJob: Encodable')
        self.assertIn('let iamf: IAMFJobOptions', job)
        options = block(APP, r'private struct IAMFJobOptions: Encodable')
        for name in ('coding', 'lossy', 'approximate', 'track', 'agreed'):
            self.assertIn(f'let {name}:', options)
        self.assertIn('agreed: plan.needsAgreement ? true : nil', APP)
        self.assertIn('lossy: "opus"', APP)
        # The worker reads exactly these keys.
        self.assertIn("job.get('iamf')", WORKER)
        self.assertIn("'agreed'", WORKER)

    # Scenario: the name is <name>_IAMF.mp4, chosen free of every other file and queued name, never replacing anything.
    def test_name_is_the_main_name_plus_suffix_and_free(self):
        self.assertIn('static let nameSuffix = "_IAMF"', RULES)
        self.assertIn('static let fileExtension = "mp4"', RULES)
        self.assertIn('OutputNamer.nextFree(IAMFCopy.stem(forOutput: main.outputName)', APP)
        self.assertIn('reservedDestinations.insert(key)', block(APP, r'private func iamfJob\('))

    # Scenario: the question comes before anything is queued, Cancel queues nothing, Skip leaves only the lossy copies out.
    def test_notice_before_queueing(self):
        prepare = block(APP, r'private func prepareJobs\(')
        self.assertLess(prepare.index('askIAMFCopies(ready)'), prepare.index('let jobs: [QueuedRemux]'))
        self.assertIn('guard let iamfCopies = askIAMFCopies(ready) else { return [] }', prepare)
        asking = block(APP, r'private func askIAMFCopies\(')
        self.assertIn('case .cancel:\n            return nil', asking)
        self.assertIn('for (source, _) in needing { wanted[source] = nil }', asking)
        # An exact copy is never put behind a question.
        self.assertIn('$0.needsAgreement ?', asking)
        self.assertIn('func askIAMF(title: String, message: String)', DIALOG)
        self.assertIn('Make the IAMF Copy', DIALOG)
        self.assertIn('Skip the IAMF Copy', DIALOG)

    # Scenario: the copy runs BEFORE the normal job, so a job that replaces or trashes the original cannot take its source away.
    def test_copy_runs_before_the_normal_job(self):
        self.assertIn('return [copy, main]', APP)
        self.assertNotIn('return [main, copy]', APP)

    # Scenario: the copy is judged by the same rules as the panel, never for a complete copy or a trimmed file, and it
    # never replaces or trashes anything.
    def test_copy_follows_the_panel_rules(self):
        wanted = block(APP, r'private func iamfPlanWanted\(')
        self.assertIn('!info.copiesWhole(stored.format)', wanted)
        self.assertIn('OptionRules.applicability(of: .iamf', wanted)
        self.assertIn('trashesSourceAfterExport: false', block(APP, r'private func iamfJob\('))

    # Scenario: Remux Now runs ALL of a file's prepared jobs (the IAMF copy, then the normal one), not only the first, and a
    # stop puts the file back in the list from the job that has its facts.
    def test_remux_now_runs_every_prepared_job(self):
        now = block(APP, r'func remuxNow\(\)')
        self.assertNotIn('.first', now)
        self.assertIn('startRun(script, alone: jobs)', now)
        run = APP[APP.index('private func startRun('):]
        self.assertIn('next.removeFirst()', run)
        self.assertIn('for job in next {', run)
        self.assertIn('restore(job)', run)
        self.assertIn('reservedDestinations.remove(job.destinationKey)', run)

    # Scenario: the tick box needs the checker too, with plain words, and the app's own read-back stays an extra step.
    def test_tick_box_needs_the_checker(self):
        self.assertIn('static let checkerCapability = "iamf-check"', RULES)
        self.assertIn('!caps.contains(IAMFCopy.checkerCapability)', RULES)
        self.assertIn('The IAMF checker is missing', RULES)
        self.assertIn("words.add('iamf-check')", WORKER)

    # Scenario: the build refuses an IAMF decoder with no BUILDINFO or one not built with our convex_hull_mw.c.
    def test_build_checks_the_decoder_record(self):
        self.assertIn('iamf_record', BUILD)
        self.assertIn('convex_hull_mw.c sha256: $iamf_hull_sha', BUILD)
        self.assertIn('iamfdec sha256: $iamf_binary_sha', BUILD)
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn('MEEDYA_IAMFDEC_BUILD', readme)
        self.assertIn('tools/build-iamfdec.zsh', readme)

    # Scenario: no new Swift file was added, so the build list is unchanged by this feature.
    def test_no_new_swift_file(self):
        self.assertNotIn('IAMF', BUILD.split('-o "$bundle/Contents/MacOS/MeedyaMuxer"')[0].split('swiftc')[-1])


# Protects the guide: the section exists, in the format the app can show, and says what was and was not tried.
class GuidePins(unittest.TestCase):
    # Scenario: the guide section names the tick box, the settings, the order and the limits of what was tried.
    def test_section(self):
        section = GUIDE.split('### Eclipsa Audio (IAMF) copy\n', 1)[1].split('\n### ', 1)[0]
        for words in ('Also make an Eclipsa Audio (IAMF) copy', '_IAMF', 'IAMF sound coding', 'Follow the source',
                      'Allow approximate speaker mixes from Atmos and DTS:X', 'Make the IAMF Copy', 'Skip the IAMF Copy',
                      'There is no AAC choice', 'just before the file', 'have not been played on a real IAMF device'):
            self.assertIn(words, section)

    # Scenario: the Run Log wording promised in the guide is the worker's own.
    def test_run_log_wording_matches_the_worker(self):
        self.assertIn('playback on a real IAMF device', WORKER)
        self.assertIn('Not checked: playback on a real IAMF device.', GUIDE)


if __name__ == '__main__':
    unittest.main()
