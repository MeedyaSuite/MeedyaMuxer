# WP3 of issue #388: the pure rules that say whether a Remuxing option can change anything for a file.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The app is Swift and is not launched here, so no panel was looked at. What is checked is the part that can be:
src/apple/OptionApplicability.swift is built with tests/option_rules_check.swift (no window is opened) and run in its `rules`
mode (fixed cases for every option row, the batch rule and `effective`) and in its `facts` mode (a worker inspection
read the way the app reads it). The source rules at the end check that the file stays pure and is in the build list.

HOME and TMPDIR must be scratch folders when this runs. Skipped without swiftc."""
# json writes inspections to a file for the Swift program and reads its answers.
import json
from srclayout import src_folder  # which src/ folder holds a file name (D-440)
# Path builds file locations.
from pathlib import Path
# re finds the Swift file list in BuildApp.command and checks source text.
import re
# shutil.which finds ffmpeg and swiftc so tests can be skipped without them.
import shutil
# subprocess builds and runs the Swift check program and ffmpeg.
import subprocess
# sys.path is edited below so the worker imports.
import sys
# tempfile provides the scratch folder for the compiled program.
import tempfile
# unittest is the test framework.
import unittest

# Repository root (this file is in tests/).
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))  # the worker is not a package
import remux_helper as worker  # the real inspection, for the tests that must not use hand-written JSON
# Full path of ffmpeg, or None; tests that make real clips are skipped without it.
FFMPEG = shutil.which('ffmpeg')
# Full path of swiftc, or None; the whole program-based class is skipped without it.
SWIFTC = shutil.which('swiftc')
# Text of BuildApp.command, whose compile line lists the app's Swift files.
BUILD = (ROOT / 'BuildApp.command').read_text(encoding='utf-8')
# Text of src/apple/OptionApplicability.swift, searched by the source-rule tests at the end.
RULES = (ROOT / 'src' / 'apple' / 'OptionApplicability.swift').read_text(encoding='utf-8')
# The four Swift files the check program is built from, in addition to its own main file.
FILES = ('LossNotice.swift', 'CompanionPlans.swift', 'SettingsStore.swift', 'OptionApplicability.swift')

# An inspection as the worker is meant to send it for an MP4 with an English subtitle (stream 3) and an English CEA-608 caption track.
INSPECTION = {
    # Which kinds of stream the file has, plus a flag meaning captions can be made from a subtitle.
    'capabilities': ['video', 'motion-video', 'audio', 'subtitle', 'cea-source'],
    # The container the file is in.
    'container': 'MP4',
    # Plans for making CEA-608 and CEA-708 caption tracks from the subtitles.
    'ceaPlans': {
    # No captions are embedded in the video already.
        'embedded': 'absent',
    # 608 plan: no stream is used because stream 3 is skipped (the file already has an English 608 track).
        '608': {'from': [], 'skipped': {'3': 'already has a CEA-608 track in its language'},
                'kinds': {'3': 'text'}, 'covered': ['English']},
    # 708 plan: stream 3 is converted and nothing is skipped.
        '708': {'from': [3], 'skipped': {}, 'kinds': {'3': 'text'}},
    },
    # The AAC plan: stream 1 is copied the same with or without audio changes, and no changes are planned.
    'aacPlan': {'withChanges': [1], 'withoutChanges': [1], 'changing': [], 'notes': []},
    # One video stream whose HDR summary is SDR, so no HDR conversion is eligible.
    'videoHdr': [{'stream': 0, 'track': 1, 'summary': 'SDR', 'eligible': [], 'reasons': {}}],
}


# Build the list of Swift files the app compiles, from BuildApp.command, in compile order.
def app_sources():
    """The Swift files BuildApp.command builds into the app, in its order."""
    # Find the one line that compiles the app (it names the main app file and has an -o output flag).
    line = next(line for line in BUILD.splitlines() if 'MacRemuxHelperApp.swift' in line and '-o' in line)
    # Pull each quoted $apple_src/Name.swift path out of that line with a regular expression.
    return re.findall(r'"\$apple_src/([A-Za-z]+\.swift)"', line)


# Builds the Swift rules program and runs it with fixed cases and with inspections: the real code of the panel rules is run, not copied. They protect the rule that an option is greyed out only when it can change nothing for the file (#388 WP3). Skipped without swiftc.
@unittest.skipUnless(SWIFTC, 'swiftc is needed')
class RulesProgram(unittest.TestCase):
    @classmethod
    # Compile the program once for all tests in the class.
    def setUpClass(cls):
        # A throw-away folder for the build.
        holder = tempfile.TemporaryDirectory()
        # Delete the folder when the class finishes.
        cls.addClassCleanup(holder.cleanup)
        # The folder as an absolute path.
        cls.folder = Path(holder.name).resolve()
        # Where the compiled program goes.
        cls.program = cls.folder / 'option-rules-check'
        # Run swiftc over the four rule files plus the check main file (10 minute cap).
        built = subprocess.run(
            ['/usr/bin/xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', '-suppress-warnings',
             '-module-cache-path', str(cls.folder / 'cache'), *[str(ROOT / 'src' / src_folder(name) / name) for name in FILES],
             str(ROOT / 'tests' / 'memory_settings.swift'), str(ROOT / 'tests' / 'option_rules_check.swift'), '-o', str(cls.program)],
            capture_output=True, text=True, timeout=600)
        # A non-zero exit raises, so every test in the class errors and shows the last 3000 characters of the compiler output.
        if built.returncode:
            # Fail every test in the class with the compiler's own message.
            raise RuntimeError(built.stderr[-3000:])

    # Helper: run the compiled program with the given arguments and return the finished process (2 minute cap).
    def run_check(self, *arguments):
        """Runs the check program and returns the finished process."""
        # Run the compiled check program and give back the finished process.
        return subprocess.run([str(self.program), *arguments], capture_output=True, text=True, timeout=120)

    # Scenario: the program's built-in fixed cases for every option row, the batch rule and effective choices all pass. A failure means a rule changed against its documented case; the program output says which.
    def test_the_fixed_cases_of_every_rule_pass(self):
        # Run the program in rules mode.
        done = self.run_check('rules')
        # It must exit 0; the output tail is shown on failure.
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])
        # Its last word must be PASSED, so a crash that exits 0 cannot pass.
        self.assertTrue(done.stdout.strip().endswith('PASSED'), done.stdout[-1000:])

    # Helper: write an inspection to a file, run the program in facts mode for one output format, and return its answers as a dict.
    def facts(self, inspection, format_name, audio_changes=None):
        """The answers for every option, from an inspection written to a file the way the worker prints it."""
        # Where the inspection JSON is written.
        path = self.folder / 'inspection.json'
        # Write it the way the worker prints it.
        path.write_text(json.dumps(inspection), encoding='utf-8')
        # Optionally pass whether audio changes are allowed (on or off).
        extra = [] if audio_changes is None else ['audioChanges=' + ('on' if audio_changes else 'off')]
        # Run the program in facts mode: file, format, and any extra argument.
        done = self.run_check('facts', str(path), format_name, *extra)
        # It must exit 0.
        self.assertEqual(done.returncode, 0, done.stdout[-3000:])
        # The first output line is a JSON object of answers keyed by option.
        return json.loads(done.stdout.splitlines()[0])

    # Scenario: an English 608 track is already there, so the 608 option does not apply (and says why in words) while 708 still does. A failure means a user could be offered a duplicate caption track, or 708 wrongly greyed.
    def test_an_inspection_with_english_608_already_present_greys_608_but_not_708(self):
        # Ask the rules about the sample inspection for MP4 output.
        answers = self.facts(INSPECTION, 'MP4')
        # 608 does not apply.
        self.assertEqual(answers['cea608']['state'], 'doesNotApply')
        # The message names the reason and the language.
        self.assertIn('already has a CEA-608 track in its language (English)', answers['cea608']['text'])
        # 708 still applies.
        self.assertEqual(answers['cea708']['state'], 'applies')

    # Scenario: the other options read the same inspection correctly. A failure means one option row is greyed or enabled wrongly.
    def test_the_other_options_follow_the_same_inspection(self):
        # Same sample inspection.
        answers = self.facts(INSPECTION, 'MP4')
        # Renaming video applies because the file has video.
        self.assertEqual(answers['renameVideo']['state'], 'applies')
        self.assertEqual(answers['audioChanges']['state'], 'doesNotApply')  # same AAC with or without changes
        # Streams have the same AAC plan with or without changes, so that option does not apply.
        self.assertEqual(answers['aac']['state'], 'applies')
        # AAC copy applies.
        self.assertEqual(answers['replaceSources']['state'], 'applies')  # MP4 to MP4
        # MP4 to MP4 can replace the original.
        self.assertEqual(answers['trashSource']['state'], 'doesNotApply')  # replacing already trashes
        # Moving the source to the Trash does not apply because replacing already does it.
        self.assertEqual(answers['pictureShape']['state'], 'doesNotApply')  # MKV only
        # The picture-shape option is only for MKV.
        self.assertEqual(answers['channels']['state'], 'doesNotApply')  # one channel
        # One channel, so the channel option has nothing to do.
        self.assertEqual(answers['hdr:strip-dv']['state'], 'doesNotApply')
# No Dolby Vision to strip in an SDR video.

    # Test method: an old worker's reply leaves every option it cannot judge enabled.
    def test_an_older_worker_inspection_leaves_everything_enabled_that_it_cannot_judge(self):
        # Scenario: an old worker that omits the newer plan fields. Options it cannot judge must stay enabled, not greyed. A failure means an app with an old worker could grey out useful choices.
        older = {'capabilities': ['video', 'audio', 'subtitle', 'cea-source'], 'container': 'MP4'}
        # An inspection with only capabilities and container.
        answers = self.facts(older, 'MP4')
        # Ask the rules.
        for name in ('renameVideo', 'cea608', 'cea708', 'aac', 'audioChanges', 'trickplay'):
            # Option rows that need the missing plans must not be 'doesNotApply'.
            self.assertNotEqual(answers[name]['state'], 'doesNotApply', name)
# Each named option row.

    # Test method: a reply of the wrong shape is read as absent, not as a failure.
    def test_an_inspection_of_an_unexpected_shape_is_read_as_absent_not_as_a_failure(self):
        # Scenario: an inspection with wrong types (strings and numbers where objects or lists are expected). It must be read as absent, giving unknown, not a crash. A failure means a bad worker reply could break the panel.
        odd = {'capabilities': ['audio'], 'ceaPlans': 'nonsense', 'aacPlan': [1], 'companionPlans': 7, 'programmes': 'x'}
        # Wrong-typed plan fields.
        answers = self.facts(odd, 'MKV')
        # Ask the rules for MKV.
        self.assertEqual(answers['aac']['state'], 'unknown')
# The AAC answer is unknown.

    def real_inspection(self, name, *inputs_and_options):
        # Helper: make a short clip with ffmpeg and return the worker's real inspection of it as plain JSON data.
        """Makes a clip with ffmpeg and returns the worker's own inspection of it, as the app would receive it."""
        # Where the clip is made.
        path = self.folder / name
        # Where the clip is written.
        subprocess.run([FFMPEG, '-v', 'error', '-y', *inputs_and_options, str(path)], check=True)
        # Run ffmpeg with the given inputs and options; check=True raises if it fails.
        return json.loads(json.dumps(worker.queue_inspection(worker.probe(path), str(path))))
# Probe the clip, build the queue inspection, then dump to JSON text and load it back so only JSON types remain, as the app receives it.

    # Helper: tells whether an AAC encoder is available to the worker.
    def encoder_found(self):
        # Helper: true when an AAC encoder exists for the worker.
        try:
            # Ask the worker to pick one.
            worker.selected_aac_encoder()
        # It raises RuntimeError when none is found.
        except RuntimeError:
            # No encoder.
            return False
        # An encoder was found.
        return True
# An encoder was found.

    @unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
    # Scenario: with real clips, the AAC plan decoded by the rules is never silently 'unknown'. S1 of the #388 review. A failure means the plan's real shape (integers and notes) is not understood by the Swift side.
    def test_a_real_worker_aac_plan_is_read_and_never_silently_unknown(self):
        """S1 of the #388 review: the plan must decode as the worker sends it (integers, notes), not become 'cannot tell'."""
        # Skip the test if no AAC encoder is installed.
        if not self.encoder_found():
            # Reported as skipped, not failed.
            self.skipTest('an AAC encoder is needed')
        # A one second 48 kHz tone as the ffmpeg input.
        tone = ['-f', 'lavfi', '-i', 'sine=d=1:r=48000']
        # An AC-3 clip with English audio.
        ac3 = self.real_inspection('ac3.mkv', *tone, '-c:a', 'ac3', '-metadata:s:a:0', 'language=eng')
        # The worker plans a plain copy of stream 0 here.
        self.assertEqual(ac3['aacPlan']['withChanges'], [0])  # the worker really plans a copy here
        # Ask the rules about it for MKV.
        answers = self.facts(ac3, 'MKV')
        # AAC applies.
        self.assertEqual(answers['aac']['state'], 'applies')
        self.assertEqual(answers['audioChanges']['state'], 'doesNotApply')  # same copy with or without changes
        # The audio-changes answer says the plain text shown to the user.
        self.assertEqual(answers['audioChanges']['text'], 'No AAC copy for this file needs a change of rate, precision or speaker labels.')
# A 96 kHz 32-bit FLAC clip: an AAC copy would need a sample-rate change.
        hires = self.real_inspection('hires.mkv', *tone, '-af', 'aformat=sample_fmts=s32:sample_rates=96000',
                                     '-c:a', 'flac', '-metadata:s:a:0', 'language=eng')
# Its plan lists stream 0 as needing changes.
        self.assertEqual(hires['aacPlan']['withChanges'], [0])
        # For that, audio changes apply.
# For that clip audio changes apply.
        self.assertEqual(self.facts(hires, 'MKV')['audioChanges']['state'], 'applies')

    # Scenario: the AAC option follows whether the person allows audio changes. S2 of the review. A failure means companion AAC tracks are planned or hidden wrongly.
    @unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
    def test_aac_companions_follow_the_persons_own_parameter_choice(self):
        # Skip when no AAC encoder is available.
        """S2: the review's latent.mkv (FLAC 5.1 96 kHz, AAC 5.1, AC-3 stereo): withChanges [], withoutChanges [3]."""
        # Skip when no AAC encoder is available.
        if not self.encoder_found():
            # Say the encoder is needed.
            self.skipTest('an AAC encoder is needed')
        # A 96 kHz 5.1 audio source used for the FLAC track.
        five = 'sine=d=1:r=96000,aformat=sample_fmts=s32:channel_layouts=5.1'
# Make a file with FLAC 5.1 96 kHz, AAC 5.1 and AC-3 stereo audio, each English (the review's latent.mkv).
        latent = self.real_inspection(
            'latent.mkv', '-f', 'lavfi', '-i', five, '-f', 'lavfi', '-i', 'sine=d=1:r=48000,aformat=channel_layouts=5.1',
            '-f', 'lavfi', '-i', 'sine=d=1:r=48000', '-map', '0', '-map', '1', '-map', '2', '-c:a:0', 'flac',
            '-c:a:1', 'aac', '-c:a:2', 'ac3', '-metadata:s:a:0', 'language=eng', '-metadata:s:a:1', 'language=eng',
            '-metadata:s:a:2', 'language=eng')
        # With changes there is no plan; without changes the AC-3 track is the one (one entry).
        self.assertEqual((latent['aacPlan']['withChanges'], len(latent['aacPlan']['withoutChanges'])), ([], 1))
        # Ask with audio changes allowed.
        on = self.facts(latent, 'MKV', audio_changes=True)
        # Ask with audio changes not allowed.
        off = self.facts(latent, 'MKV', audio_changes=False)
        # Without changes the job would copy the AC-3 track.
        self.assertEqual(off['aac']['state'], 'applies')  # the job would copy the AC-3 track
        # With changes the existing AAC 5.1 already covers it.
        self.assertEqual(on['aac']['state'], 'doesNotApply')  # with changes allowed the AAC 5.1 already covers it

    # Scenario: an .m4v file that is MP4 by content: the worker names no container, so the job writes a new file and Replace must not apply. S3. A failure means Replace could overwrite a file the job does not replace.
    @unittest.skipUnless(FFMPEG, 'ffmpeg is needed')
    def test_replace_matches_the_job_for_an_m4v_with_mp4_output(self):
        # Where the clip is written.
        """S3: the worker names no container for .m4v, so the job writes a new file and Replace must not apply."""
        # ffmpeg writes a one second H.264 plus AAC clip with an .m4v name in the MP4 container.
        path = self.folder / 'movie.m4v'
        # Make the one-second clip with ffmpeg; check=True raises if it fails.
        subprocess.run([FFMPEG, '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=d=1:s=64x64:r=25', '-f', 'lavfi',
                        '-i', 'sine=d=1:r=48000', '-c:v', 'libx264', '-c:a', 'aac', '-f', 'mp4', str(path)], check=True)
        # The worker's inspection as plain JSON.
        inspection = json.loads(json.dumps(worker.queue_inspection(worker.probe(path), str(path))))
        # Container name is empty for m4v.
        self.assertEqual(inspection.get('container', ''), '')
        # Ask for MP4 output.
        answers = self.facts(inspection, 'MP4')
        # Replace does not apply.
        self.assertEqual(answers['replaceSources']['state'], 'doesNotApply')
        # Moving the source to the Trash does apply, because nothing replaces it.
        self.assertEqual(answers['trashSource']['state'], 'applies')

    # Scenario: an MKV with embedded captions explains the caption options with that fact. A failure means the user is told nothing about captions the copy keeps.
    def test_mkv_with_embedded_captions_says_so(self):
        # A hand-written inspection with embedded-cea.
        mkv = {'capabilities': ['video', 'motion-video', 'subtitle', 'embedded-cea'], 'container': 'MKV', 'ceaPlans': {}}
        # Ask for MKV.
        answers = self.facts(mkv, 'MKV')
        # The caption text says embedded CEA stays with the copied video.
        self.assertEqual(answers['cea608']['text'], 'Embedded CEA was detected and stays with the copied video.')


# Text of the app's main Swift file, read as text for the wiring tests.
APP = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')


# Helper: return the Swift source of one declaration, from the name to the closing brace at column 0.
def body_of(name, source=APP):
    """The text of one declaration in the app file, from its line to the next top-level `}` at column 0."""
    # Start of the text.
    start = source.index(name)
    # The first closing brace alone on a line after it ends the declaration.
    end = source.index('\n}\n', start)
    # Slice that part.
    return source[start:end]


# Source-text tests for WP4: the option panels must ask the rules and not decide for themselves; the window is never opened, so the text is read. They protect the move from per-view checks to one rule set (#388).
class WiringRules(unittest.TestCase):
    """WP4: the panels ask the rules; nothing is decided by a check left in a view. Source-level, as the window is not opened."""

    # Scenario: every option row in the panel uses its rule. A failure means a row went back to its own ad-hoc test.
    def test_every_option_row_in_the_panel_goes_through_the_rules(self):
        # Text of the QueueOptionControls view.
        panel = body_of('private struct QueueOptionControls')
        # The rule names required.
        for rule in ('.renameVideo', '.renameAudio', '.renameSubtitles', '.keepSubtitles', '.cea608', '.cea708', '.aac',
                     '.audioChanges', '.alac', '.flac', '.replaceSources', '.trashSource', '.package', '.lookup',
                     '.catalogArtwork', '.musicLookup', '.trickplay'):
            # Each must appear in the panel text.
            self.assertIn(rule, panel, rule)

    # Scenario: the old per-view checks are gone. A failure means a stale check is back and may disagree with the rules.
    def test_the_view_local_checks_the_rules_replaced_are_gone(self):
        # The panel text.
        panel = body_of('private struct QueueOptionControls')
        # Names of old checks that must not remain.
        for gone in ('ceaUnavailableReason', 'hdrUnavailableReason', 'sameFormat', 'mediaTypes.contains("video")',
                     'mediaTypes.contains("audio")', 'mediaTypes.contains("subtitle")', 'mediaTypes.contains("companion-alac")'):
            # None may appear in the panel.
            self.assertNotIn(gone, panel, gone)
        # An old helper name must not appear anywhere in the app.
        self.assertNotIn('hasSameFormat', APP)
        self.assertNotIn("HDR conversion can't be combined", APP)  # the words live in OptionRules.hdrWithCEA only

    # Test method: a greyed option is unticked but the stored choice is never written.
    def test_a_greyed_option_is_unticked_but_the_stored_choice_is_never_written(self):
        # The panel text.
        panel = body_of('private struct QueueOptionControls')
        self.assertIn('options[keyPath: key] && answer.enabled', panel)  # shown unticked
        # The only writes are the person's own click (the binding setter); nothing assigns false.
# No code in the panel may assign false to a stored option, by either spelling.
        self.assertNotRegex(panel, r'options\.[A-Za-z0-9]+\s*=\s*false')
        # The same must hold for the key-path spelling.
        self.assertNotRegex(panel, r'options\[keyPath: key\]\s*=\s*false')

    # Scenario: a note is shown only when the rules produce text. A failure means an empty or invented caption could appear.
    def test_a_note_is_shown_only_when_the_rules_give_text(self):
        # The panel text.
        panel = body_of('private struct QueueOptionControls')
        # The caption is shown only if the answer has one.
        self.assertIn('if let text = answer.caption', panel)
        # The file-judging function.
        judge = body_of('private func fileJudge')
        # It passes the rule's text on as the caption.
        self.assertIn('caption: answer.text', judge)

    # Scenario: jobs and the row summary use the effective choices, not the stored ones. A failure means a greyed option could still run.
    def test_the_job_and_the_row_summary_use_the_effective_choices(self):
        # The job-preparing function.
        jobs = body_of('private func prepareJobs')
        # Jobs use effective choices, taking the trim into account.
        self.assertIn('selected.effective(for: info, trimmed: trimmed)', jobs)
        # The summary function for a queue row.
        summary = body_of('func queueSummary(for source: URL)')
        # It uses the effective choices too.
        self.assertIn('.effective(for: info', summary)
        # The effective function itself calls the rules.
        self.assertIn('OptionRules.effective(choice()', body_of('func effective(for info: QueueInspection'))

    # Scenario: the effective copy only switches choices off, never on. A failure means a rule could enable an option the person left off.
    def test_the_effective_copy_only_switches_choices_off(self):
        # The text of the function.
        copy = body_of('func effective(for info: QueueInspection')
        # Find every value assigned to a field of the copy.
        for line in re.findall(r'copy\.[A-Za-z0-9]+ = (\w+)', copy):
            # Each must be the word false.
            self.assertEqual(line, 'false')

    # Scenario: batch defaults are judged for the files that use them. A failure means defaults are greyed for files with their own overrides, or not at all.
    def test_batch_defaults_judge_the_files_that_use_them(self):
        # The batch-judging function.
        batch = body_of('fileprivate func batchJudge()')
        # Only files without their own overrides use the defaults.
        self.assertIn('usesDefaults: overrides[source] == nil', batch)
        # It calls the batch rule.
        self.assertIn('OptionRules.batchApplicability', batch)
        # The app passes the batch judge on.
        self.assertIn('judge: workflow.batchJudge()', APP)

    # Scenario: the editing sheet accounts for a trim. A failure means an option that a trim makes pointless is still offered.
    def test_the_edit_options_sheet_knows_about_a_trim(self):
        # The app passes whether a trim range exists.
        self.assertIn('trimmed: workflow.trimRange(selection.source) != nil', APP)
        # The editor reads facts with the trim flag.
        self.assertIn('inspection.optionFacts(trimmed:', body_of('private struct QueueFileEditor'))

    # Scenario: the picture shape and speaker fallback controls are greyed by the rules. A failure means they stay enabled when the rules say no.
    def test_picture_shape_and_speaker_setting_are_greyed_by_the_rules(self):
        # The editor view text.
        editor = body_of('private struct QueueFileEditor')
        # Picture shape is disabled when the rule disables it.
        self.assertIn('.disabled(!judge(.pictureShape).enabled)', editor)
        # So is the speaker setting.
        self.assertIn('.disabled(!judge(.speakerFallback).enabled)', editor)

    # Scenario: the app decodes the worker's inspection a second time into rule facts. A failure means the rules would get no facts.
    def test_the_inspection_is_read_a_second_time_into_the_facts(self):
        # The decode call must be in the app source.
        self.assertIn('result.facts = try? JSONDecoder().decode(OptionFacts.self, from: data)', APP)


# Source rules on OptionApplicability.swift itself: it stays free of windows and settings, never clears a stored choice, has the header and doc comments, and links only to vetted URLs.
class SourceRules(unittest.TestCase):
    # Scenario (build 84 P19, D-362): the job, the row note and the per-track sheet display all use the one resolver. A
    # failure means the three places could disagree again about which track a batch-wide "Add Dolby Vision" reaches.
    def test_job_note_and_sheet_use_the_one_hdr_resolver(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The one function that asks the rule.
        self.assertIn('OptionRules.resolvedHDR(fileWide: hdr, perTrack: hdrByStream[video.stream]', app)
        # Both the job and the skipped-note read the resolved choices, not the raw dictionary.
        for name in ('func hdrJobs(for info: QueueInspection, approvedFullLayer', 'func skippedDolbyVisionNote(for info: QueueInspection)'):
            start = app.index(name)
            body = app[start:start + 2500]
            self.assertIn('resolvedHDR(for: video, among: info.videoHdr)', body, name)
            self.assertNotIn('hdrByStream[video.stream] ?? hdr', body, name)
        # The per-file sheet's per-track switches start from the resolved choice.
        self.assertIn('get: { options.resolvedHDR(for: video, among: inspection.videoHdr) }', app)
        # The setting is saved under hdrAddScope and a file's own options copy it.
        self.assertIn('static let key = "hdrAddScope"', (ROOT / 'src' / 'apple' / 'CompanionPlans.swift').read_text(encoding='utf-8'))
        self.assertIn('var hdrAddScope: String? = nil', app)

    # Scenario (#582, D-429): the Dolby Vision 7 to 8.1 choice is wired end to end. A failure means the job, the row, the loss
    # row, the toggle or the saved-queue key set no longer match.
    def test_dolby_vision_7_to_81_is_wired_through_toggle_job_row_and_loss_row(self):
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        # The job carries both keys the worker reads, always written (an older saved job without them reads as off).
        job = body_of('private struct HDRStreamJob')
        self.assertIn('let convert_dolby_vision_81: Bool', job)
        self.assertIn('let accept_fel_loss: Bool', job)
        # The toggle: fifth choice, greyed with the worker's reason, set through the one exclusivity rule.
        toggles = body_of('private struct HDRToggles')
        self.assertIn('"Change Dolby Vision 7 to 8.1"', toggles)
        self.assertIn('reason("dv-to-81")', toggles)
        self.assertIn('choices.set(key, to: $0)', toggles)
        # The row text.
        self.assertIn('"DV 7 to 8.1" + trackName', app)
        # The job, the row and the loss row all ask the one plan rule.
        self.assertIn('OptionRules.hdrPlan(facts: video.facts', body_of('func hdrJobs(for info: QueueInspection, approvedFullLayer'))
        self.assertIn('OptionRules.hdrPlan(facts: video.facts', body_of('func fullLayerLosses(for info: QueueInspection)'))
        # The loss row is joined to the worker's items, so it is asked about like any other loss and never agreed by the cosmetic setting.
        self.assertIn('selected.fullLayerLosses(for: info)', body_of('private func lossItems(for source: URL)'))
        # accept_fel_loss is true only for a track whose row was shown and agreed to.
        self.assertIn('approvedFullLayer.contains(video.track)', app)
        self.assertIn('$0.kind == OptionRules.fullLayerKind', app)
        # A format switch is not offered for a loss that no format can remove.
        self.assertIn('!everything.contains { $0.kind == OptionRules.fullLayerKind }', app)

    # Scenario (#582, D-400): a job saved by an older build has no key for the new choice. A failure means a restored job
    # would be misread, or the worker would refuse it.
    def test_a_job_saved_before_the_choice_existed_reads_it_as_off(self):
        import hdr_metadata
        old = {'stream': 0, 'generate_dolby_vision': None, 'strip_dolby_vision': True, 'strip_hdr10plus': False}
        ops = hdr_metadata.normalize_ops(old)
        self.assertFalse(ops['to81'])
        self.assertFalse(ops['accept_fel'])
        self.assertTrue(ops['strip_dolby_vision'])
        # The saved queue keeps the job as opaque text (src/apple/QueueStore.swift), so nothing in the store needs to know the new keys.
        store = (ROOT / 'src' / 'apple' / 'QueueStore.swift').read_text(encoding='utf-8')
        self.assertNotIn('convert_dolby_vision_81', store)

    # Scenario: the file is in the build list and uses no window or settings API. A failure means a window or UserDefaults dependency crept into the pure rules.
    def test_the_file_is_in_the_build_list_and_does_not_use_windows_or_settings(self):
        # The build list must contain it.
        self.assertIn('OptionApplicability.swift', app_sources())
        # Imports or classes that mean windows or stored settings.
        for word in ('import SwiftUI', 'import AppKit', 'UserDefaults', 'NSAlert'):
            # None may appear in the rules file.
            self.assertNotIn(word, RULES, word)

    # Scenario: the rules never write to options (the stored choice). A failure means a rule could clear what the person chose.
    def test_the_rules_never_clear_a_stored_choice(self):
        # `effective` returns a copy; no rule may write to `options.` (the stored choice) at all.
        # Remove slash-slash comments, then no text 'options.' may remain.
# Remove slash-slash comments first (the rules file may mention it), then no text 'options.' may remain.
        self.assertNotIn('options.', re.sub(r'//.*', '', RULES))

    # Scenario: the rules file has the copyright line and a /// comment near every function, struct and enum. A failure means the comment standard was broken in this file.
    def test_the_file_has_the_header_and_a_doc_comment_before_every_function(self):
        # The copyright line is the second line of the file.
        self.assertIn('Copyright © 2026 MWBM Partners. All rights reserved.', RULES.splitlines()[1])
        # Split the file into lines.
        lines = RULES.splitlines()
        # Look at every line with its number.
        for number, line in enumerate(lines):
            # Is this line a function, struct or enum declaration?
            if re.match(r'\s*(private |static |fileprivate )*(func|struct|enum) ', line):
                # Take the four lines before it.
                before = [candidate.strip() for candidate in lines[max(0, number - 4):number]]
                # One of them must start with the doc-comment marker (CodingKeys enums are excepted); the message names the line.
                self.assertTrue(any(candidate.startswith('///') or candidate.startswith('/// ') for candidate in before)
                                or line.strip().startswith('enum CodingKeys'), f'no /// before line {number + 1}: {line}')

    # Scenario: every link in the Swift file is in the list of vetted links. A failure means an unchecked URL was added.
    def test_only_vetted_links_are_used(self):
        # Text of the vetted links document.
        links = (ROOT / 'docs' / 'code-reference-links.md').read_text(encoding='utf-8')
        # Find every https link in the Swift file.
        for link in re.findall(r'https://\S+', RULES):
            # It must appear in that document once trailing punctuation is trimmed.
            self.assertIn(link.rstrip('.,)'), links, link)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
