// Checks the pure option rules (src/apple/OptionApplicability.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/OptionApplicability.swift (plus the files it needs) by tests/test_option_rules.py. Modes:
//
//   rules                          fixed cases for every option row, the batch rule and `effective`
//   facts INSPECTION.json FORMAT [audioChanges=on|off]   reads a worker inspection (the JSON the app decodes) and prints, as JSON on standard
//                                  output, the answer for every option with default choices in that output format

// How it fits the project: the Edit Options sheet greys out options that cannot apply to a file (for example CEA-608
// captions on a file with no subtitles) and says why. Those rules live in src/apple/OptionApplicability.swift as pure
// functions, so they can be tested here without any window. Each rules() case builds a made-up worker inspection
// ("facts", as JSON), picks a choice, and asserts the answer: applies, does not apply (with a reason), or unknown (enabled
// with a note). Output: "FAIL: ..." lines then PASSED or FAILED; exit status 0 only when nothing failed.
import Foundation // JSON decoding, file reading and exit()

/// The check program: one `@main` entry that runs the chosen mode and exits non-zero on any failure.
@main
struct OptionRulesCheck {
    /// How many checks failed.
    static var failures = 0

    /// Records a failure and prints what failed.
    static func expect(_ ok: Bool, _ what: String) {
        if !ok { // only a false check is reported
            failures += 1 // count it
            print("FAIL: \(what)") // say which one
        }
    }

    /// Builds facts from JSON text, exactly as the app would decode a worker inspection.
    static func facts(_ json: String) -> OptionFacts {
        try! JSONDecoder().decode(OptionFacts.self, from: Data(json.utf8)) // a bad fixture is a bug in the check
    }

    /// Shorthand: one option for one file.
    static func judge(_ option: RemuxOption, _ f: OptionFacts, _ c: OptionChoice = OptionChoice()) -> Applicability {
        OptionRules.applicability(of: option, facts: f, choice: c) // the rule under test
    }

    /// Entry point: picks the mode from the first argument.
    static func main() {
        let arguments = CommandLine.arguments // program name, then the mode and its arguments
        switch arguments.count > 1 ? arguments[1] : "" {
        case "rules": rules() // fixed cases
        case "facts": factsMode(arguments[2], arguments[3], arguments) // a real inspection
        default:
            print("FAIL: unknown mode") // nothing else is supported
            failures += 1
        }
        print(failures == 0 ? "PASSED" : "FAILED") // the line the Python test looks for
        exit(failures == 0 ? 0 : 1) // the exit status carries the result too
    }

    /// Prints the answer for every option as JSON: {"option": {"state": "...", "text": "..."}}.
    static func factsMode(_ path: String, _ format: String, _ arguments: [String]) {
        let data = try! Data(contentsOf: URL(fileURLWithPath: path)) // the inspection file
        let f = try! JSONDecoder().decode(OptionFacts.self, from: data) // decoded as the app decodes it
        var choice = OptionChoice() // default choices
        choice.format = format // in the requested output format
        if arguments.count > 4 { choice.audioChanges = arguments[4] == "audioChanges=on" } // optional: the AAC changes choice
        choice.overwrite = true // replacing is off by default (D-519); these cases are for a person who ticked it
        choice.cea608 = true // ask for both caption kinds, as a person who ticked them
        choice.cea708 = true
        // Every option the "facts" mode reports, paired with the name the Python test uses for it.
        let names: [(String, RemuxOption)] = [
            ("renameVideo", .renameVideo), ("renameAudio", .renameAudio), ("renameSubtitles", .renameSubtitles),
            ("keepSubtitles", .keepSubtitles), ("cea608", .cea608), ("cea708", .cea708), ("aac", .aac),
            ("audioChanges", .audioChanges), ("alac", .alac), ("flac", .flac), ("replaceSources", .replaceSources),
            ("trashSource", .trashSource), ("package", .package), ("lookup", .lookup), ("catalogArtwork", .catalogArtwork),
            ("trickplay", .trickplay), ("channels", .channels), ("pictureShape", .pictureShape),
            ("hdr:strip-dv", .hdr("strip-dv")), ("hdr:dv-from-hdr10plus", .hdr("dv-from-hdr10plus")),
        ]
        var out: [String: Any] = [:] // option name to answer
        for (name, option) in names {
            let answer = OptionRules.applicability(of: option, facts: f, choice: choice) // the rule's answer
            let state: String
            switch answer {
            case .applies: state = "applies"
            case .appliesWithNote: state = "applies"
            case .unknown: state = "unknown"
            case .doesNotApply: state = "doesNotApply"
            }
            out[name] = ["state": state, "text": answer.text ?? ""] // JSON-friendly
        }
        let json = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]) // stable key order
        print(String(decoding: json, as: UTF8.self)) // the Python test parses this line
    }

    /// A CEA plan with English subtitle 3 and English CEA-608 stream 6 already present, as the worker would send it.
    // Sample worker plan for the captions tests: one English text subtitle (track 3) that already has an English CEA-608 track, so 608 is covered but 708 is not. (A comment cannot go inside this multi-line string.)
    static let englishCovered608 = """
    {"capabilities":["video","motion-video","audio","subtitle","cea-source"],"container":"MP4",
     "ceaPlans":{"embedded":"absent",
       "608":{"from":[],"skipped":{"3":"already has a CEA-608 track in its language"},"kinds":{"3":"text"},"covered":["English"]},
       "708":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[]}}}
    """

    /// The fixed cases.
    static func rules() {
        // --- Captions on MP4: owner decision A, 608 and 708 judged apart, matched by language. -------------------------
        // Build the facts: an English subtitle with an English CEA-608 track.
        let owner = facts(englishCovered608) // English subtitle with an English CEA-608 track
        // 608 must not apply, with the sentence naming the covered language.
        expect(judge(.cea608, owner) == .doesNotApply("Every subtitle already has a CEA-608 track in its language (English)."),
               "608 is covered by the English 608 track: \(judge(.cea608, owner))")
        // 708 is a different caption kind and is still offered.
        expect(judge(.cea708, owner) == .applies, "708 is still offered for the English subtitle")
        var noKeep = OptionChoice() // Keep Subtitles off
        noKeep.keepSubtitles = false
        // With Keep Subtitles switched off the 708 option is blocked with the "keep off" reason (captions are made from kept subtitles).
        expect(judge(.cea708, owner, noKeep) == .doesNotApply(OptionRules.keepOffForCaptions), "Keep off blocks 708")

        // A different language is not covered: French subtitle made from, English already covered.
        // A French subtitle (5) with no 608 track, while English (3) is covered. The JSON below must stay one string.
        let french = facts("""
        {"capabilities":["video","motion-video","subtitle","cea-source"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[5],"skipped":{"3":"covered"},"kinds":{"3":"text","5":"text"},"covered":["English"]},
         "708":{"from":[3,5],"skipped":{},"kinds":{"3":"text","5":"text"}}}}
        """)
        // 608 must be offered, because the French subtitle has no 608 track in its language.
        expect(judge(.cea608, french) == .applies, "608 offered because the French subtitle has none")

        // No language: the app cannot tell, the option stays enabled with a note.
        // A subtitle whose language is unknown ("unsure": the app cannot tell if a 608 track exists in its language).
        let undetermined = facts("""
        {"capabilities":["video","motion-video","subtitle"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[3]},
         "708":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[3]}}}
        """)
        // The option stays enabled with the "language unknown" note instead of being blocked.
        expect(judge(.cea608, undetermined) == .unknown(OptionRules.languageNote), "no language never blocks")
        // And the answer counts as enabled.
        expect(judge(.cea608, undetermined).isEnabled, "unknown is enabled")

        // Bitmap only: enabled with the recognition note.
        // A bitmap-only subtitle (picture subtitles, not text): it can be recognised into captions, but with a note.
        let bitmap = facts("""
        {"capabilities":["video","motion-video","subtitle"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[4],"skipped":{},"kinds":{"4":"bitmap"},"unsure":[4]},
         "708":{"from":[4],"skipped":{},"kinds":{"4":"bitmap"},"unsure":[4]}}}
        """)
        // The option stays on with the recognition note.
        expect(judge(.cea708, bitmap) == .unknown(OptionRules.bitmapNote), "bitmap only keeps the option on with a note")

        // Captions inside the picture data do not count as an equivalent: enabled with a note.
        // A file whose picture data already contains captions (embedded-cea) but which also has a text subtitle.
        let embedded = facts("""
        {"capabilities":["video","motion-video","subtitle","embedded-cea"],"container":"MP4",
         "ceaPlans":{"embedded":"present","608":{"from":[3],"skipped":{},"kinds":{"3":"text"}},"708":{"from":[3],"skipped":{},"kinds":{"3":"text"}}}}
        """)
        // Enabled with the embedded-captions note: those captions do not count as an equivalent track.
        expect(judge(.cea608, embedded) == .unknown(OptionRules.embeddedNote), "embedded captions: enabled with a note")

        // The reasons, in the plan's order.
        // A file with video and audio but no subtitles at all.
        let none = facts("""
        {"capabilities":["video","motion-video","audio"],"container":"MP4","ceaPlans":{"embedded":"absent","608":{"from":[],"skipped":{}},"708":{"from":[],"skipped":{}}}}
        """)
        // With no subtitles the 608 option does not apply and says so.
        expect(judge(.cea608, none) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "no subtitles at all")
        // That reason wins over "Keep off": the first true reason in the plan's order is shown.
        expect(judge(.cea608, none, noKeep) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "no subtitles beats Keep off")
        // A file with audio and a subtitle but no moving video.
        let audioOnly = facts("""
        {"capabilities":["audio","subtitle"],"container":"MP4","ceaPlans":{"embedded":"absent","608":{"from":[3],"skipped":{}},"708":{"from":[3],"skipped":{}}}}
        """)
        // Without moving video captions cannot be added: the "no video" reason is shown.
        expect(judge(.cea608, audioOnly) == .doesNotApply(OptionRules.noVideoForCaptions), "no moving video")
        // A choice for an output format that has no caption options.
        var webm = OptionChoice() // a format with no caption options
        // Pick WebM.
        webm.format = "WEBM"
        // For WebM the 608 option does not apply, whatever the file.
        expect(judge(.cea608, owner, webm) == .doesNotApply(OptionRules.noCaptionsInFormat), "WebM has no captions")
        // An older worker (no ceaPlans) falls back to the capability word and to `video`.
        // Raw string literal #"..."# lets the JSON keep its quotes unescaped: an old worker's reply without any plan.
        let older = facts(#"{"capabilities":["video","subtitle","cea-source"],"container":"MP4"}"#)
        // It must stay enabled and the video rename still applies, so an old worker never blocks options.
        expect(judge(.cea608, older).isEnabled && judge(.renameVideo, older) == .applies, "older worker stays enabled")

        // --- Captions on MKV --------------------------------------------------------------------------------------------
        // A choice for an MKV output.
        var mkv = OptionChoice()
        // Pick MKV.
        mkv.format = "MKV"
        // An MKV file whose video and subtitles can be a caption source.
        let mkvOK = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source"],"container":"MKV","ceaPlans":{}}"#)
        // For MKV the 608 option applies.
        expect(judge(.cea608, mkvOK, mkv) == .applies, "MKV source eligible")
        // Same, but the worker could not scan for captions.
        let mkvScan = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source","cea-scan-unavailable"],"container":"MKV","ceaPlans":{}}"#)
        // 708 stays enabled with the "scan unavailable" note.
        expect(judge(.cea708, mkvScan, mkv) == .unknown(OptionRules.scanNote), "scan unavailable stays enabled")
        // An MKV file that already has embedded captions.
        let mkvHas = facts(#"{"capabilities":["video","motion-video","subtitle","embedded-cea"],"container":"MKV","ceaPlans":{}}"#)
        // 608 does not apply: the captions are already there.
        expect(judge(.cea608, mkvHas, mkv) == .doesNotApply(OptionRules.mkvEmbeddedPresent), "MKV with embedded CEA")
        // An MKV with video but no subtitle track.
        let mkvNoSub = facts(#"{"capabilities":["video","motion-video"],"container":"MKV","ceaPlans":{}}"#)
        // The "no subtitles" reason comes first.
        expect(judge(.cea608, mkvNoSub, mkv) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "MKV no subtitles says so first")
        // An MKV with subtitles that are not a suitable source.
        let mkvOther = facts(#"{"capabilities":["video","motion-video","subtitle"],"container":"MKV","ceaPlans":{}}"#)
        // The "MKV needs a suitable source" reason is shown.
        expect(judge(.cea608, mkvOther, mkv) == .doesNotApply(OptionRules.mkvNeedsSource), "MKV unsuitable video or subtitles")

        // WP4: no subtitles is said first even when Keep Subtitles is off (that toggle is itself greyed), and trickplay
        // needs the package.
        // The MKV choice with Keep Subtitles off.
        var mkvNoKeep = mkv
        // Switch keep off.
        mkvNoKeep.keepSubtitles = false
        // "No subtitles" is still said first, even when Keep is off (that toggle is itself greyed).
        expect(judge(.cea608, mkvNoSub, mkvNoKeep) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "MKV: no subtitles beats Keep off")
        // With subtitles present and Keep off, the Keep reason is shown.
        expect(judge(.cea608, mkvOK, mkvNoKeep) == .doesNotApply(OptionRules.keepOffForCaptions), "MKV: Keep off with subtitles")
        // A choice with the package option turned off.
        var previewsNoPackage = OptionChoice()
        // Turn it off.
        previewsNoPackage.package = false
        // Trickplay (seek preview images) needs the package, so it does not apply.
        expect(judge(.trickplay, owner, previewsNoPackage) == .doesNotApply(OptionRules.trickplayNeedsPackage), "trickplay needs the package")

        // --- Track names, keep, trickplay (rows 2 to 5, 18) -------------------------------------------------------------
        // Cover art only: the file has "video" (a still picture) but no moving video.
        let coverArt = facts(#"{"capabilities":["video","audio"],"container":"MP4","ceaPlans":{"embedded":"absent"}}"#)
        // Renaming the video track does not apply to cover art.
        expect(judge(.renameVideo, coverArt) == .doesNotApply(OptionRules.noVideoToRename), "cover art is not a video track")
        // Previews cannot be made from cover art.
        expect(judge(.trickplay, coverArt) == .doesNotApply(OptionRules.noVideoForPreviews), "no previews from cover art")
        // Audio renaming applies when there is audio.
        expect(judge(.renameAudio, none) == .applies, "audio present")
        // No audio at all: the rename-audio option says so.
        expect(judge(.renameAudio, mkvNoSub) == .doesNotApply(OptionRules.noAudio), "no audio")
        // Renaming subtitles needs Keep Subtitles on.
        expect(judge(.renameSubtitles, owner, noKeep) == .doesNotApply(OptionRules.keepOffForRename), "rename subtitles needs Keep")
        // Without subtitle tracks there is nothing to rename.
        expect(judge(.renameSubtitles, none) == .doesNotApply(OptionRules.noSubtitleTracks), "no subtitles to rename")
        // Keep applies when there is a subtitle track.
        expect(judge(.keepSubtitles, mkvHas) == .applies, "keep applies with a subtitle track")
        // A file whose only subtitles are captions inside the video.
        let onlyEmbedded = facts(#"{"capabilities":["video","motion-video","embedded-cea"],"container":"MP4","ceaPlans":{}}"#)
        // Keep subtitles does not apply, and the reason adds that those captions stay with the video anyway.
        expect(judge(.keepSubtitles, onlyEmbedded) == .doesNotApply(OptionRules.noSubtitleTracks + " Captions inside the video are kept with it."),
               "keep: captions in the video are kept anyway")

        // --- AAC (rows 9 and 10) ----------------------------------------------------------------------------------------
        // A plan where an AAC copy is needed only if audio changes are allowed (track 3).
        let aacNeeded = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[3],"withoutChanges":[]}}"#)
        // An AAC copy would be made.
        expect(judge(.aac, aacNeeded) == .applies, "an AAC copy would be made")
        // The "changes" option adds a copy.
        expect(judge(.audioChanges, aacNeeded) == .applies, "changes add a copy")
        // A plan where the same track is wanted with or without changes.
        let aacSame = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[3],"withoutChanges":[3]}}"#)
        // The changes option makes no difference, so it does not apply.
        expect(judge(.audioChanges, aacSame) == .doesNotApply(OptionRules.noAACChange), "changes make no difference")
        // A plan where every language already has an AAC track.
        let aacNone = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[]}}"#)
        // The AAC option does not apply for that reason.
        expect(judge(.aac, aacNone) == .doesNotApply(OptionRules.noAACNeeded), "every language has an AAC track")
        // The same, but the worker gives a single note as the reason.
        let aacReason = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[],"notes":["Only commentary."]}}"#)
        // That note is shown verbatim.
        expect(judge(.aac, aacReason) == .doesNotApply("Only commentary."), "the worker's single reason is used")
        // A reply with no AAC plan at all.
        let aacAbsent = facts(#"{"capabilities":["audio"]}"#)
        // Both options are "unknown" (enabled with no note) rather than blocked.
        expect(judge(.aac, aacAbsent) == .unknown("") && judge(.audioChanges, aacAbsent) == .unknown(""), "no plan: unknown, enabled")
        // The review's latent.mkv: FLAC 5.1 96 kHz, AAC 5.1, AC-3 stereo. Changes allowed adds nothing; forbidden adds track 3.
        let latent = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[3],"changing":[],"notes":["Existing AAC track."]}}"#)
        // A choice that allows audio changes.
        var changesOn = OptionChoice()
        // Allow them.
        changesOn.audioChanges = true
        // A choice that forbids audio changes.
        var changesOff = OptionChoice()
        // Forbid them.
        changesOff.audioChanges = false
        // Without changes an AAC copy is made.
        expect(judge(.aac, latent, changesOff) == .applies, "latent: without changes an AAC copy is made")
        // With changes nothing would be added, and the worker's note says why.
        expect(judge(.aac, latent, changesOn) == .doesNotApply("Existing AAC track."), "latent: with changes nothing is added")
        // A plan where the only AAC copy needs a change (track 2 is changing).
        let needsChange = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[2],"withoutChanges":[],"changing":[2],"notes":[]}}"#)
        // Without permission to change audio, no copy is possible and the reason says so.
        expect(judge(.aac, needsChange, changesOff) == .doesNotApply(OptionRules.noAACWithoutChange), "only a changed copy: needs the option")
        // With permission it applies.
        expect(judge(.aac, needsChange, changesOn) == .applies, "only a changed copy: allowed")
        // A choice with AAC turned off.
        var aacOff = OptionChoice()
        // Turn it off.
        aacOff.aac = false
        // Audio changes only make sense with AAC on, so the option is disabled.
        expect(!judge(.audioChanges, aacNeeded, aacOff).isEnabled, "changes need AAC on")
        // No audio at all: AAC does not apply.
        expect(judge(.aac, mkvNoSub) == .doesNotApply(OptionRules.noAudio), "AAC needs audio")

        // --- Lossless (rows 11, 12, 22) ---------------------------------------------------------------------------------
        // A file with ALAC and FLAC companion plans (lossless copies of an audio track). The plans: a different result for each speaker-fallback setting, and FLAC skipped because it exists.
        let lossless = facts("""
        {"capabilities":["audio","companion-alac","companion-flac"],"container":"MKV",
         "companionPlans":{"MP4":{"alac":{"flac-and-alac-wide":[{"track":2,"source":"x","adds":[{"codec":"alac","layout":"7.1(wide)","title":"t","encoder":"e","upToBytes":1}],"skipped":[]}],
                                  "skip":[{"track":2,"source":"x","adds":[],"skipped":[{"codec":"alac","reason":"Skipped by the setting."}]}]},
                           "flac":[{"track":2,"source":"x","adds":[],"skipped":[{"codec":"flac","reason":"The file already has FLAC."}]}]}}}
        """)
        // A choice that asks for an ALAC companion.
        var alacOn = OptionChoice()
        // Ask for it.
        alacOn.addALAC = true
        // ALAC would be added.
        expect(judge(.alac, lossless, alacOn) == .applies, "ALAC would be added")
        // FLAC does not apply, and the plan's single reason is shown.
        expect(judge(.flac, lossless) == .doesNotApply("The file already has FLAC."), "FLAC: the plan's one reason")
        // A MOV output choice.
        var mov = OptionChoice()
        // Pick MOV.
        mov.format = "MOV"
        // MOV cannot hold FLAC.
        expect(judge(.flac, lossless, mov) == .doesNotApply(OptionRules.flacNotInMOV), "MOV cannot hold FLAC")
        // WebM cannot hold FLAC either, with its own reason.
        expect(judge(.flac, lossless, webm) == .doesNotApply(OptionRules.flacNotInFormat), "no FLAC in WebM")
        // The speaker-fallback setting matters because the two plans differ.
        expect(judge(.speakerFallback, lossless, alacOn) == .applies, "the plan differs between settings")
        // It is disabled while ALAC is off.
        expect(!judge(.speakerFallback, lossless).isEnabled, "speaker setting needs ALAC on")
        // A plan where both settings give the same result.
        let sameAlac = facts(#"{"capabilities":["audio","companion-alac"],"companionPlans":{"MP4":{"alac":{"a":[],"b":[]},"flac":[]}}}"#)
        // The setting then does not apply: there is no choice to make.
        expect(judge(.speakerFallback, sameAlac, alacOn) == .doesNotApply(OptionRules.noSpeakerChoice), "no difference between settings")
        // A reply with no companion plan.
        let noPlan = facts(#"{"capabilities":["audio","companion-alac"]}"#)
        // Without a plan both options fall back to "unknown": enabled, no note.
        expect(judge(.alac, noPlan, alacOn) == .unknown("") && judge(.speakerFallback, noPlan, alacOn) == .unknown(""), "no plan: fall back to the capability")
        // D-603: the choice for large uncompressed sound applies only to a file that has such sound and an MKV, MP4, M4V or MOV output.
        let deepFacts = facts(#"{"capabilities":["audio","deep-pcm"],"container":"MOV"}"#)
        let plainFacts = facts(#"{"capabilities":["audio"],"container":"MOV"}"#)
        expect(judge(.deepPCM, deepFacts) == .applies, "a file with 24-bit PCM can store it as ALAC or FLAC")
        expect(judge(.deepPCM, plainFacts) == .doesNotApply(OptionRules.noDeepPCM), "no large PCM: nothing to choose")
        expect(judge(.deepPCM, deepFacts, webm) == .doesNotApply(OptionRules.deepPCMOutput), "WebM never stores it this way")
        expect(judge(.deepPCM, deepFacts, mov) == .applies, "MOV stores it as ALAC")
        // D-517: a copy that only renames the side surrounds is offered, enabled, with the worker's note under the option.
        let sideNote = "Speaker labels: 5.1(side) → 5.1. Every channel is kept."
        // A plan whose ALAC copy carries that note (the same plan for every setting).
        let sideFacts = facts("""
        {"capabilities":["audio","companion-alac"],"container":"MKV",
         "companionPlans":{"MP4":{"alac":{"flac-and-alac-wide":[{"track":2,"source":"x","adds":[{"codec":"alac","layout":"5.1","title":"t","encoder":"e","upToBytes":1,"changes":["Speaker labels: 5.1(side) → 5.1. Every channel is kept."]}],"skipped":[]}]},"flac":[]}}}
        """)
        // Enabled, and the note is the answer's text.
        expect(judge(.alac, sideFacts, alacOn) == .appliesWithNote(sideNote), "ALAC: enabled with the speaker-label note")
        // It is enabled and says the note.
        expect(judge(.alac, sideFacts, alacOn).isEnabled && judge(.alac, sideFacts, alacOn).text == sideNote, "ALAC note is shown and the box is usable")
        // An older worker sends no changes: the plain answer, no note.
        let oldWorker = facts(#"{"capabilities":["audio","companion-alac"],"companionPlans":{"MP4":{"alac":{"flac-and-alac-wide":[{"track":2,"source":"x","adds":[{"codec":"alac","layout":"5.1","title":"t","encoder":"e","upToBytes":1}],"skipped":[]}]},"flac":[]}}}"#)
        // No note, still enabled.
        expect(judge(.alac, oldWorker, alacOn) == .applies, "an older worker (no changes) still applies, no note")
        // Batch: every file with the same note shows it; a file without the note hides it; the option stays enabled.
        expect(OptionRules.batch([("a", .appliesWithNote(sideNote)), ("b", .appliesWithNote(sideNote))]).caption == sideNote, "batch: a shared note is shown")
        // Mixed notes: nothing is shown, but the option is enabled.
        let mixedNote = OptionRules.batch([("a", .appliesWithNote(sideNote)), ("b", .applies)])
        // Enabled and silent.
        expect(mixedNote.enabled && mixedNote.caption == nil, "batch: a note not shared by every file is not shown")
        // The worker's rows: the detail line names the codec and the note.
        let outcomes = CompanionRows.outcomes(try! JSONDecoder().decode(CompanionContainerPlans.self, from: Data(#"{"alac":{"x":[{"track":2,"source":"x","adds":[{"codec":"alac","layout":"5.1","title":"t","encoder":"e","upToBytes":1,"changes":["Speaker labels: 5.1(side) → 5.1. Every channel is kept."]}],"skipped":[]}]},"flac":[]}"#.utf8)), wantALAC: true, wantFLAC: false, fallback: "x")
        // The Edit Options lines carry the note.
        expect((outcomes ?? []).flatMap(CompanionRows.detailLines).contains("ALAC copy: " + sideNote), "Edit Options shows the note")
        // With no lossless track at all, ALAC is disabled.
        expect(!judge(.alac, mkvNoSub, alacOn).isEnabled, "no lossless track at all")

        // --- Replace, trash, package, lookup, artwork (rows 13 to 17) ---------------------------------------------------
        // An MP4 file with video.
        let sameMP4 = facts(#"{"capabilities":["video"],"container":"MP4"}"#)
        // Replacing the source applies when the output has the same format.
        expect(judge(.replaceSources, sameMP4) == .applies, "same format replaces")
        // A different output format cannot replace the original.
        expect(judge(.replaceSources, sameMP4, mkv) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "different format")
        // A copy of the facts...
        var trimmed = sameMP4
        // ...flagged as trimmed (the person cut the file).
        trimmed.trimmed = true
        // A trimmed file cannot replace the original (it would lose footage).
        expect(judge(.replaceSources, trimmed) == .doesNotApply(OptionRules.trimmedReplace), "trim blocks replace")
        // Nor can it trash the source.
        expect(judge(.trashSource, trimmed) == .doesNotApply(OptionRules.trimmedReplace), "trim blocks trash")
        // Nor make a package.
        expect(judge(.package, trimmed) == .doesNotApply(OptionRules.trimmedPackage), "trim blocks package")
        // When replacing, trashing is already implied.
        var replaceOn = OptionChoice() // replacing is off by default (D-519), so this case ticks it
        replaceOn.overwrite = true
        expect(judge(.trashSource, sameMP4, replaceOn) == .doesNotApply(OptionRules.alreadyReplaced), "replacing already trashes")
        // A choice that keeps both files.
        var keepBoth = OptionChoice()
        // Turn overwrite off.
        keepBoth.overwrite = false
        // With a new file, trashing the original applies.
        expect(judge(.trashSource, sameMP4, keepBoth) == .applies, "a new file can trash the original")
        // A different format also writes a new file, so trash applies.
        expect(judge(.trashSource, sameMP4, mkv) == .applies, "different format is a new file")
        // An empty container (the worker sends one for every .m4v) never replaces: the job compares the names exactly.
        // Facts with an empty container name.
        let m4v = facts(#"{"capabilities":["video"],"container":""}"#)
        // Replace does not apply (names differ).
        expect(judge(.replaceSources, m4v) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "m4v with MP4 output: no replace")
        // A new file will be made, so trash applies.
        expect(judge(.trashSource, m4v) == .applies, "m4v with MP4 output: a new file, so trash applies")
        // Lower-case "mp4" is also not equal to "MP4": names are compared exactly.
        expect(judge(.replaceSources, facts(#"{"capabilities":["video"],"container":"mp4"}"#)) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "names compared exactly")
        // A choice with the package off.
        var noPackage = OptionChoice()
        // Turn it off.
        noPackage.package = false
        // Lookup (finding metadata online) needs the package.
        expect(judge(.lookup, sameMP4, noPackage) == .doesNotApply(OptionRules.lookupNeedsPackage), "lookup needs package")
        // Artwork also needs lookup, so without the package it does not apply.
        expect(judge(.catalogArtwork, sameMP4, noPackage) == .doesNotApply(OptionRules.artworkNeedsLookup), "artwork needs lookup")
        // A choice with lookup off.
        var noLookup = OptionChoice()
        // Turn it off.
        noLookup.lookup = false
        // Artwork then does not apply.
        expect(judge(.catalogArtwork, sameMP4, noLookup) == .doesNotApply(OptionRules.artworkNeedsLookup), "artwork needs lookup on")
        // With defaults artwork applies.
        expect(judge(.catalogArtwork, sameMP4) == .applies, "artwork applies")
        // Music lookup: only for an audio output, ticked by default, off when MusicBrainz is unticked in Settings or the format is OGG (#391, D-246).
        // A choice for an audio output.
        var audioChoice = OptionChoice()
        // M4A is an audio format.
        audioChoice.format = "M4A"
        // Music lookup is ticked by default.
        expect(OptionChoice().musicLookup == true, "music lookup starts ticked")
        // A copy for OGG.
        var oggChoice = audioChoice
        // Switch the format.
        oggChoice.format = "OGG"
        // For OGG the music lookup is greyed with its own reason.
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: oggChoice) == .doesNotApply(OptionRules.musicLookupNoOGG),
               "music lookup is greyed for OGG")
        // Facts saying MusicBrainz is unticked in Settings.
        var settingsOff = sameMP4
        // Switch it off.
        settingsOff.musicBrainzOn = false
        // With MusicBrainz off, the music lookup is greyed.
        expect(OptionRules.applicability(of: .musicLookup, facts: settingsOff, choice: audioChoice) == .doesNotApply(OptionRules.musicLookupOff),
               "music lookup is greyed when MusicBrainz is unticked in Settings")
        // And the effective choice sent to the job has it off.
        expect(!OptionRules.effective(audioChoice, facts: settingsOff).musicLookup, "and is not sent")
        // For M4A it applies.
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: audioChoice) == .applies, "music lookup applies to M4A")
        // For a video format (MP4 default) it does not apply (audio only).
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: OptionChoice()) == .doesNotApply(OptionRules.musicLookupAudioOnly),
               "music lookup does not apply to MP4")
        // A ticked copy of the audio choice.
        var ticked = audioChoice
        // Tick it.
        ticked.musicLookup = true
        // The effective choice keeps it on for audio.
        expect(OptionRules.effective(ticked, facts: sameMP4).musicLookup, "a ticked music lookup is sent for audio")
        // Switch the format to a video format.
        ticked.format = "MKV"
        // Now it is switched off in what is sent.
        expect(!OptionRules.effective(ticked, facts: sameMP4).musicLookup, "and switched off for a video format")

        // --- Eclipsa Audio (IAMF) copy (D-309) ---------------------------------------------------------------------------
        // A file FFmpeg can write IAMF for, with an exact plan.
        let iamfExact = facts(#"{"capabilities":["audio","iamf-create","iamf-check","iamf-opus"],"iamfPlan":{"available":true,"track":1,"kind":"exact","statement":"S","layout":"5.1","coding":"24-bit uncompressed audio","estimatedBytes":1000,"refusals":[],"checker":"own read-back"}}"#)
        expect(judge(.iamf, iamfExact) == .applies, "IAMF copy applies when the plan is available")
        expect(!(try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":true,"kind":"exact"}"#.utf8))).needsAgreement, "an exact copy needs no agreement")
        expect((try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":true,"kind":"small loss"}"#.utf8))).needsAgreement, "a small-loss copy needs agreement")
        expect((try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":true,"kind":"approximate"}"#.utf8))).needsAgreement, "an approximate copy needs agreement")
        expect((try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":true}"#.utf8))).needsAgreement, "an unknown kind is treated as a loss")
        expect(!(try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":false,"kind":"small loss"}"#.utf8))).needsAgreement, "no copy means nothing to agree to")
        // A tick on the stored choice is sent only when the copy applies.
        var wantsIAMF = OptionChoice()
        wantsIAMF.iamf = true
        expect(OptionRules.effective(wantsIAMF, facts: iamfExact).iamf, "a ticked IAMF copy is sent when it applies")
        // The worker's refusal is the reason shown, and the tick is not sent.
        let iamfRefused = facts(#"{"capabilities":["audio","iamf-create","iamf-check"],"iamfPlan":{"available":false,"refusals":["track 1 cannot be converted: it is stereo, so an IAMF copy would add nothing."]}}"#)
        expect(judge(.iamf, iamfRefused) == .doesNotApply("track 1 cannot be converted: it is stereo, so an IAMF copy would add nothing."), "the worker's reason is shown")
        expect(!OptionRules.effective(wantsIAMF, facts: iamfRefused).iamf, "a refused IAMF copy is not sent")
        // FFmpeg without the IAMF writer: the capability word is missing.
        let iamfNoWriter = facts(#"{"capabilities":["audio"],"iamfPlan":{"available":true,"kind":"exact"}}"#)
        expect(judge(.iamf, iamfNoWriter) == .doesNotApply(OptionRules.iamfNeedsFFmpeg), "no IAMF writer, no IAMF copy")
        // The reference decoder is missing: the tick box is not offered, in plain words.
        let iamfNoChecker = facts(#"{"capabilities":["audio","iamf-create"],"iamfPlan":{"available":true,"kind":"exact"}}"#)
        expect(judge(.iamf, iamfNoChecker) == .doesNotApply(OptionRules.iamfNeedsChecker), "no checker, no IAMF copy")
        expect(OptionRules.iamfNeedsChecker.contains("The IAMF checker is missing"), "the reason says so plainly")
        // No audio.
        expect(judge(.iamf, facts(#"{"capabilities":["video","iamf-create"]}"#)) == .doesNotApply(OptionRules.noAudio), "no sound, no IAMF copy")
        // An older worker that sent no plan at all: not offered, never guessed.
        expect(judge(.iamf, facts(#"{"capabilities":["audio","iamf-create","iamf-check"]}"#)) == .doesNotApply(OptionRules.iamfNoTrack), "no plan, no IAMF copy")
        // A trimmed file: the copy would be of the whole file, so it is not offered.
        var iamfTrimmed = iamfExact
        iamfTrimmed.trimmed = true
        expect(judge(.iamf, iamfTrimmed) == .doesNotApply(OptionRules.iamfNotTrimmed), "a trimmed file gets no IAMF copy")
        // The IAMF sound inside the movie (#345): MP4 only, with the same conditions as the separate copy, and never sent when it cannot apply.
        expect(judge(.iamfInMovie, iamfExact) == .applies, "IAMF inside the movie applies for an MP4 output")
        for other in ["MKV", "MOV", "WEBM"] {
            var wrongFormat = OptionChoice()
            wrongFormat.format = other
            expect(judge(.iamfInMovie, iamfExact, wrongFormat) == .doesNotApply(OptionRules.iamfInMovieMP4Only), "IAMF inside the movie is greyed for \(other)")
            var wantsInside = wrongFormat
            wantsInside.iamfInMovie = true
            expect(!OptionRules.effective(wantsInside, facts: iamfExact).iamfInMovie, "a ticked IAMF-inside choice is not sent for \(other)")
        }
        expect(OptionRules.iamfInMovieMP4Only.contains("MP4") && OptionRules.iamfInMovieMP4Only.contains("separate IAMF copy"), "the reason names MP4 and the separate copy")
        expect(judge(.iamfInMovie, iamfRefused) == .doesNotApply("track 1 cannot be converted: it is stereo, so an IAMF copy would add nothing."), "the worker's reason is shown for the in-movie sound too")
        expect(judge(.iamfInMovie, iamfNoChecker) == .doesNotApply(OptionRules.iamfNeedsChecker), "no checker, no IAMF sound inside the movie")
        expect(judge(.iamfInMovie, iamfTrimmed) == .doesNotApply(OptionRules.iamfNotTrimmed), "a trimmed file gets no IAMF sound inside the movie")
        // Build 84 review: an MP4 source with the sound inside the movie and replace the original when the format stays the same on (the default) is a NEW file.
        let mp4Source = facts(#"{"container":"MP4","capabilities":["audio","iamf-create","iamf-check","iamf-opus"],"iamfPlan":{"available":true,"track":1,"kind":"exact","statement":"S","layout":"5.1","coding":"24-bit uncompressed audio","estimatedBytes":1000,"refusals":[],"checker":"own read-back"}}"#)
        // D-519: replace the original when the format stays the same is off in a fresh choice, so an MKV source copied to MKV is a new file and the source is untouched.
        let mkvSource = facts(#"{"container":"MKV","capabilities":["audio"]}"#)
        var mkvCopy = OptionChoice()
        mkvCopy.format = "MKV"
        expect(!mkvCopy.overwrite, "replace the original when the format stays the same is off by default (D-519)")
        expect(!OptionRules.replacesInPlace(facts: mkvSource, choice: mkvCopy, isAudio: false, reencodesSound: false), "MKV to MKV with Replace off is a new file, not a replacement")
        mkvCopy.overwrite = true
        expect(OptionRules.replacesInPlace(facts: mkvSource, choice: mkvCopy, isAudio: false, reencodesSound: false), "a file's own Replace tick still replaces")
        expect(!OptionRules.replacesInPlace(facts: mkvSource, choice: mkvCopy, isAudio: true, reencodesSound: false), "an audio output never replaces its original (D-030)")
        var replaceMP4 = OptionChoice()
        replaceMP4.format = "MP4"
        replaceMP4.overwrite = true
        expect(OptionRules.replacesInPlace(facts: mp4Source, choice: replaceMP4, isAudio: false, reencodesSound: false), "an MP4 source with Replace on and no IAMF replaces the original")
        replaceMP4.iamfInMovie = true
        expect(!OptionRules.replacesInPlace(facts: mp4Source, choice: replaceMP4, isAudio: false, reencodesSound: false), "MP4 in, IAMF inside the movie ticked, Replace on: a new file, not a replacement")
        expect(judge(.replaceSources, mp4Source, replaceMP4) == .doesNotApply(OptionRules.iamfInMovieNewFile), "Replace is greyed with the plain reason when the IAMF sound goes inside the movie")
        expect(judge(.trashSource, mp4Source, replaceMP4) == .doesNotApply(OptionRules.iamfInMovieNewFile), "Move to Trash is greyed with the plain reason too")
        let mp4NoIAMF = facts(#"{"container":"MP4","capabilities":["audio"]}"#)
        expect(OptionRules.replacesInPlace(facts: mp4NoIAMF, choice: replaceMP4, isAudio: false, reencodesSound: false), "ticked but impossible IAMF inside the movie does not stop a replacement")
        expect(judge(.replaceSources, mp4NoIAMF, replaceMP4) == .applies, "Replace still applies when the IAMF sound cannot be made")
        var insideChoice = OptionChoice()
        expect(!insideChoice.iamfInMovie && !OptionChoice().iamf, "both IAMF choices are off until ticked")
        insideChoice.iamfInMovie = true
        expect(OptionRules.effective(insideChoice, facts: iamfExact).iamfInMovie, "a ticked IAMF-inside choice is sent for an MP4 when it applies")
        expect(!OptionRules.effective(insideChoice, facts: iamfRefused).iamfInMovie, "a refused IAMF-inside choice is not sent")
        // The two ways are separate choices: ticking one never ticks the other.
        expect(!OptionRules.effective(insideChoice, facts: iamfExact).iamf, "the separate copy stays off when only the inside option is ticked")
        // The output name and the notice words.
        expect(IAMFCopy.stem(forOutput: "Film.mkv") == "Film_IAMF", "the copy is named <name>_IAMF")
        expect(IAMFCopy.stem(forOutput: "Film. Part 2.mp4") == "Film. Part 2_IAMF", "only the extension is replaced")
        expect(IAMFCopy.kindWords("approximate") == "speaker mix only" && IAMFCopy.kindWords(nil) == "small loss", "kind words")
        let loss = try! JSONDecoder().decode(IAMFPlan.self, from: Data(#"{"available":true,"kind":"small loss","layout":"5.1","statement":"Converted to IAMF using Opus compression."}"#.utf8))
        let text = IAMFNotice.message([(name: "Film.mkv", plan: loss)])
        expect(text.contains("Film.mkv") && text.contains("5.1") && text.contains("Opus compression") && text.contains("has not been played on a real IAMF device"),
               "the notice names the file, the loss and that no real device was tried")
        expect(IAMFNotice.message([(name: "A", plan: loss), (name: "B", plan: loss)]).contains("None has been played"), "several files use the plural")

        // --- Channels, picture shape, format -----------------------------------------------------------------------------
        // Two programmes (broadcast channels) means the channel choice applies.
        expect(judge(.channels, facts(#"{"programmes":[{"number":1},{"number":2}]}"#)) == .applies, "two channels")
        // One programme: the "only one channel" reason.
        expect(judge(.channels, sameMP4) == .doesNotApply(OptionRules.oneChannel), "one channel")
        // Picture shape is an MKV only option.
        expect(judge(.pictureShape, sameMP4, mkv) == .applies && !judge(.pictureShape, sameMP4).isEnabled, "picture shape is MKV only")
        // The format row always applies.
        expect(judge(.format, sameMP4) == .applies, "format always applies")

        // --- HDR (rows 8 and 19) ----------------------------------------------------------------------------------------
        // Facts with one Dolby Vision stream that can have DV stripped but not be remade from HDR10+.
        let dv = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-from-hdr10plus":"This video already has Dolby Vision."}}]}"#)
        // Removing DV applies.
        expect(judge(.hdr("strip-dv"), dv) == .applies, "DV can be removed")
        // The worker's own reason is shown for the other.
        expect(judge(.hdr("dv-from-hdr10plus"), dv) == .doesNotApply("This video already has Dolby Vision."), "the worker's reason is shown")
        // With no reason from the worker a general text is used.
        expect(judge(.hdr("strip-hdr10plus"), dv) == .doesNotApply(OptionRules.hdrNotApplicable), "no reason given: general text")
        // With no video at all HDR options do not apply.
        expect(judge(.hdr("strip-dv"), sameMP4) == .doesNotApply(OptionRules.noHDRVideo), "no video at all")
        // A file shaped like the owner's film (build 84 P17): two video tracks. The first (main) has Dolby Vision and HDR10+,
        // so only removals apply; the second is plain HDR10 and could take "add Dolby Vision from HDR10" on its own.
        let twoVideos = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv","strip-hdr10plus"],"reasons":{"dv-from-hdr10plus":"This video already has Dolby Vision.","dv-from-hdr10":"This video already has Dolby Vision."}},{"stream":1,"track":2,"summary":"HDR10","eligible":["dv-from-hdr10"],"reasons":{"dv-from-hdr10plus":"Needs HDR10+ metadata with HDR10 mastering information.","strip-dv":"No Dolby Vision metadata.","strip-hdr10plus":"No HDR10+ metadata."}}]}"#)
        // Add-from-HDR10 is judged on the main video, so it is off, and the reason names the track.
        expect(judge(.hdr("dv-from-hdr10"), twoVideos) == .doesNotApply("Main video (track 1): This video already has Dolby Vision."), "add DV from HDR10 is off when the main video has DV")
        // Add-from-HDR10+ is off with the same plain reason.
        expect(judge(.hdr("dv-from-hdr10plus"), twoVideos) == .doesNotApply("Main video (track 1): This video already has Dolby Vision."), "add DV from HDR10+ says already has DV")
        // Removing HDR10+ is offered because the main video has it, even though track 2 does not.
        expect(judge(.hdr("strip-hdr10plus"), twoVideos) == .applies, "remove HDR10+ is on")
        // Removing Dolby Vision is offered.
        expect(judge(.hdr("strip-dv"), twoVideos) == .applies, "remove DV is on")
        // A film whose main video is plain HDR10 still offers the add.
        let plainFirst = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"HDR10","eligible":["dv-from-hdr10"],"reasons":{}},{"stream":1,"track":2,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-from-hdr10":"This video already has Dolby Vision."}}]}"#)
        expect(judge(.hdr("dv-from-hdr10"), plainFirst) == .applies, "main video plain HDR10 offers the add")
        // --- Where a batch-wide "Add Dolby Vision" reaches (build 84 P19, D-362) ---------------------------------------
        var everyScope = OptionChoice() // the setting "Every video track that can take it"
        everyScope.hdrAddScope = HDRAddScope.every
        expect(OptionChoice().hdrAddScope == HDRAddScope.main, "the scope starts as the main video only")
        // The film shaped like the owner's: under "every" the add applies, because track 2 can take it.
        expect(judge(.hdr("dv-from-hdr10"), twoVideos, everyScope) == .applies, "every: add from HDR10 applies to the track that can take it")
        expect(judge(.hdr("dv-from-hdr10"), twoVideos) == .doesNotApply("Main video (track 1): This video already has Dolby Vision."), "main: add stays greyed with the main-video reason")
        // Under "every" with no track able: the shared reason (no track number), or the general one.
        let bothDV = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-from-hdr10":"This video already has Dolby Vision."}},{"stream":1,"track":2,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-from-hdr10":"This video already has Dolby Vision."}}]}"#)
        expect(judge(.hdr("dv-from-hdr10"), bothDV, everyScope) == .doesNotApply("This video already has Dolby Vision."), "every, none able: the shared reason")
        let mixedReasons = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":[],"reasons":{"dv-from-hdr10":"This video already has Dolby Vision."}},{"stream":1,"track":2,"summary":"SDR","eligible":[],"reasons":{"dv-from-hdr10":"Needs HDR10 mastering information."}}]}"#)
        expect(judge(.hdr("dv-from-hdr10"), mixedReasons, everyScope) == .doesNotApply(OptionRules.hdrNotApplicable), "every, none able, different reasons: the general sentence")
        // A one-track file is judged the same under both.
        for action in ["dv-from-hdr10plus", "dv-from-hdr10", "strip-dv", "strip-hdr10plus"] {
            expect(judge(.hdr(action), dv, everyScope) == judge(.hdr(action), dv), "one-track file is the same under both scopes: \(action)")
        }
        // Removals are the same under both scopes.
        for action in ["strip-dv", "strip-hdr10plus"] {
            expect(judge(.hdr(action), twoVideos, everyScope) == judge(.hdr(action), twoVideos), "removals do not depend on the scope: \(action)")
        }

        // --- Change Dolby Vision 7 to 8.1 (#582, D-429) ---------------------------------------------------------------
        let mel = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv","dv-to-81"],"reasons":{},"dolbyVision":{"profile":7,"el_type":"MEL"}}]}"#)
        let fel = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv","dv-to-81"],"reasons":{},"dolbyVision":{"profile":7,"el_type":"FEL"}}]}"#)
        let unidentified = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv","dv-to-81"],"reasons":{},"dolbyVision":{"profile":7,"el_type":null}}]}"#)
        let p5 = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-to-81":"Profile 5 reason from the worker."},"dolbyVision":{"profile":5}}]}"#)
        expect(mel.videoHdr[0].elType == "MEL" && fel.videoHdr[0].elType == "FEL" && unidentified.videoHdr[0].elType == nil, "el_type is read from the videoHdr JSON")
        expect(dv.videoHdr[0].dolbyVision == nil && dv.videoHdr[0].elType == nil, "an older worker's facts have no Dolby Vision record")
        expect(judge(.hdr("dv-to-81"), mel, mkv) == .applies, "7 to 8.1 applies to a profile 7 file in MKV")
        expect(judge(.hdr("dv-to-81"), p5) == .doesNotApply("Profile 5 reason from the worker."), "the worker's own reason is shown greyed, not reworded")
        var movie = OptionChoice(); movie.format = "MP4"
        expect(judge(.hdr("dv-to-81"), mel, movie) == .unknown(OptionRules.dolbyVision7InMovieHint), "MP4 output of profile 7: a hint only, still enabled")
        expect(judge(.hdr("dv-to-81"), mel, movie).isEnabled, "the hint does not grey or tick anything")
        movie.format = "MOV"
        expect(judge(.hdr("dv-to-81"), mel, movie) == .unknown(OptionRules.dolbyVision7InMovieHint), "MOV output of profile 7: a hint only")
        expect(judge(.hdr("dv-to-81"), p5, movie) == .doesNotApply("Profile 5 reason from the worker."), "no hint when the choice is refused")
        expect(HDRChoices().dolbyVision7To81 == false, "off by default")

        // Exclusive with add and remove Dolby Vision, whichever is turned on last.
        var picks = HDRChoices(); picks.set(\.removeDolbyVision, to: true); picks.set(\.addDolbyVision, to: true)
        picks.set(\.removeHDR10Plus, to: true)
        picks.set(\.dolbyVision7To81, to: true)
        expect(picks.dolbyVision7To81 && !picks.removeDolbyVision && !picks.addDolbyVision, "turning 7 to 8.1 on turns add/remove Dolby Vision off")
        expect(picks.removeHDR10Plus, "removing HDR10+ is not part of the clash")
        picks.set(\.removeDolbyVision, to: true)
        expect(picks.removeDolbyVision && !picks.dolbyVision7To81, "turning remove Dolby Vision on turns 7 to 8.1 off")
        picks.set(\.dolbyVision7To81, to: true); picks.set(\.dolbyVision7To81, to: false)
        expect(!picks.dolbyVision7To81, "turning it off changes nothing else")

        // The plan: scope like removals, and the loss rule (FEL and unidentified are losses; MEL is not).
        var want81 = HDRChoices(); want81.set(\.dolbyVision7To81, to: true)
        let melPlan = OptionRules.hdrPlan(facts: mel.videoHdr[0], choices: want81)
        expect(melPlan.convertTo81 && !melPlan.losesFullLayer && !melPlan.isEmpty, "MEL: converted, nothing lost")
        expect(OptionRules.hdrPlan(facts: fel.videoHdr[0], choices: want81).losesFullLayer, "FEL: the full second layer is lost")
        expect(OptionRules.hdrPlan(facts: unidentified.videoHdr[0], choices: want81).losesFullLayer, "unknown el_type is treated as FEL")
        expect(OptionRules.hdrPlan(facts: p5.videoHdr[0], choices: want81).isEmpty, "a refused track gets no change")
        var wantRemoveDV = HDRChoices(); wantRemoveDV.set(\.removeDolbyVision, to: true)
        expect(OptionRules.hdrPlan(facts: fel.videoHdr[0], choices: wantRemoveDV).losesFullLayer, "removing Dolby Vision from a FEL film is the same loss")
        expect(!OptionRules.hdrPlan(facts: mel.videoHdr[0], choices: wantRemoveDV).losesFullLayer, "removing Dolby Vision from a MEL film loses no second layer worth asking about")
        expect(!OptionRules.hdrPlan(facts: p5.videoHdr[0], choices: wantRemoveDV).losesFullLayer, "removing profile 5 has no second layer")
        expect(!OptionRules.hdrPlan(facts: fel.videoHdr[0], choices: HDRChoices()).losesFullLayer, "no choice, no loss row")
        var everything = want81; everything.removeDolbyVision = true; everything.addDolbyVision = true // a stale per-track mix
        let mixed = OptionRules.hdrPlan(facts: fel.videoHdr[0], choices: everything)
        expect(mixed.convertTo81 && mixed.generate == nil && !mixed.stripDolbyVision, "if a mix ever arrives, the change alone is done")
        // A choice made on the track wins and a batch-wide one reaches every video track (scope like removals).
        let trackWins = OptionRules.resolvedHDR(fileWide: want81, perTrack: HDRChoices(), isMain: false, scope: HDRAddScope.main)
        expect(!trackWins.dolbyVision7To81, "a choice on the track itself wins")
        expect(OptionRules.resolvedHDR(fileWide: want81, perTrack: nil, isMain: false, scope: HDRAddScope.main).dolbyVision7To81, "a later track still gets the batch-wide change under main-video scope")

        // The loss row: never cosmetic, never agreed by the cosmetic setting, one id per track, plain words.
        let row = OptionRules.fullLayerLoss(track: 2, converting: true, identified: true)
        expect(row.severity == .playback && row.kind == OptionRules.fullLayerKind && row.track == 2 && row.canBeAgreed, "the full-layer row is a playback loss that can be agreed")
        expect(row.itemID != OptionRules.fullLayerLoss(track: 3, converting: true, identified: true).itemID, "each track has its own row")
        expect(!LossNotice.agreedBySetting([row], choice: LossNotice.continueAndList, movesOriginal: false), "the only-cosmetic setting never agrees to it")
        expect(!LossNotice.mayRemember([row], movesOriginal: false), "it cannot be remembered")
        expect(row.effect.contains("Changing Dolby Vision 7 to 8.1") && !row.effect.contains("could not tell"), "wording for a changed film that was identified")
        expect(OptionRules.fullLayerLoss(track: 1, converting: false, identified: false).effect.contains("Removing Dolby Vision")
               && OptionRules.fullLayerLoss(track: 1, converting: false, identified: false).effect.contains("treated as full"), "wording for removal and for an unidentified layer")
        // The resolver (the one rule the job, the row note and the per-track display share).
        let wantAdd = HDRChoices(addDolbyVision: true, removeDolbyVision: false, removeHDR10Plus: false)
        let main1 = OptionRules.resolvedHDR(fileWide: wantAdd, perTrack: nil, isMain: true, scope: HDRAddScope.main)
        let second1 = OptionRules.resolvedHDR(fileWide: wantAdd, perTrack: nil, isMain: false, scope: HDRAddScope.main)
        let secondEvery = OptionRules.resolvedHDR(fileWide: wantAdd, perTrack: nil, isMain: false, scope: HDRAddScope.every)
        expect(main1.addDolbyVision, "batch add reaches the main video under main")
        expect(!second1.addDolbyVision, "batch add does not reach track 2 under main (no job for stream 1)")
        expect(secondEvery.addDolbyVision, "batch add reaches track 2 under every")
        expect(OptionRules.resolvedHDR(fileWide: wantAdd, perTrack: nil, isMain: false, scope: "nonsense") == second1, "an unknown scope means the main video only")
        // A tick made on a track wins, whichever the scope.
        let ownAdd = HDRChoices(addDolbyVision: true, removeDolbyVision: false, removeHDR10Plus: false)
        expect(OptionRules.resolvedHDR(fileWide: HDRChoices(), perTrack: ownAdd, isMain: false, scope: HDRAddScope.main) == ownAdd, "a per-track tick wins under main")
        expect(OptionRules.resolvedHDR(fileWide: wantAdd, perTrack: HDRChoices(), isMain: false, scope: HDRAddScope.every) == HDRChoices(), "a per-track untick wins under every")
        // A batch removal reaches every track whatever the scope; the worker's checks keep it to tracks that have the layer.
        let wantRemove = HDRChoices(addDolbyVision: false, removeDolbyVision: true, removeHDR10Plus: true)
        expect(OptionRules.resolvedHDR(fileWide: wantRemove, perTrack: nil, isMain: false, scope: HDRAddScope.main) == wantRemove, "removals reach track 2 under main")
        expect(OptionRules.resolvedHDR(fileWide: wantRemove, perTrack: nil, isMain: false, scope: HDRAddScope.every) == wantRemove, "removals reach track 2 under every")
        // The setting reads a stand-in store: missing and unknown mean the main video only.
        let store = MemorySettings()
        expect(HDRAddScope.setting(store) == HDRAddScope.main, "no saved scope: main")
        store.set("every", forKey: HDRAddScope.key)
        expect(HDRAddScope.setting(store) == HDRAddScope.every, "a saved scope is read")
        store.set("bogus", forKey: HDRAddScope.key)
        expect(HDRAddScope.setting(store) == HDRAddScope.main, "an unknown saved scope: main")
        // The batch panel: judging this film together with a one-track HDR10 film.
        let oneHDR10 = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"HDR10","eligible":["dv-from-hdr10"],"reasons":{}}]}"#)
        let film = BatchFile(name: "film.mkv", usesDefaults: true, facts: twoVideos)
        let hdrPlain = BatchFile(name: "plain.mkv", usesDefaults: true, facts: oneHDR10)
        let underMain = OptionRules.batchApplicability(of: .hdr("dv-from-hdr10"), files: [film, hdrPlain], choice: OptionChoice())
        expect(underMain.enabled && underMain.caption == "Applies to 1 of 2 files.", "batch under main: the add applies to the one-track film only")
        let underEvery = OptionRules.batchApplicability(of: .hdr("dv-from-hdr10"), files: [film, hdrPlain], choice: everyScope)
        expect(underEvery.enabled && underEvery.caption == nil, "batch under every: the add applies to both files")
        // The picker is offered only when a file has two or more video tracks, and greyed when no later track can take either add.
        expect(OptionRules.addScopeOffer(files: [hdrPlain]) == nil, "no picker for one-track files")
        expect(OptionRules.addScopeOffer(files: [film, hdrPlain])?.enabled == true, "the picker is on when track 2 can take the add")
        let bothDVFile = BatchFile(name: "dv.mkv", usesDefaults: true, facts: bothDV)
        let greyed = OptionRules.addScopeOffer(files: [bothDVFile])
        expect(greyed?.enabled == false && greyed?.caption == OptionRules.noSecondVideoForDV, "the picker is greyed with the reason when no later track can take it")
        let ownFile = BatchFile(name: "own.mkv", usesDefaults: false, facts: twoVideos)
        expect(OptionRules.addScopeOffer(files: [ownFile, hdrPlain]) == nil, "a file with its own options does not count for the picker")
        // --- The HDR options each kind of file shows (D-549, D-552): one adaptive Add Dolby Vision, the rest hidden when they cannot apply ---
        /// One video track as the worker sends it: its picture kinds, codec, Dolby Vision record and what it can do.
        func track(_ formats: [String], codec: String = "hevc", dv: String? = nil, eligible: [String] = []) -> HDRFacts {
            let list = formats.map { "\"\($0)\"" }.joined(separator: ",")
            let ok = eligible.map { "\"\($0)\"" }.joined(separator: ",")
            let record = dv.map { ",\"dolbyVision\":\($0)" } ?? ""
            return facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"\#(codec)","formats":[\#(list)],"eligible":[\#(ok)],"reasons":{}\#(record)}]}"#).videoHdr[0]
        }
        /// The options a track shows, as one comparable line.
        func line(_ t: HDRFacts) -> String {
            let shown = HDRShown.of(t)
            var parts: [String] = []
            if !shown.addKinds.isEmpty { parts.append(shown.addLabel) }
            if shown.change7 { parts.append("change7") }
            if !shown.removeBases.isEmpty { parts.append(shown.removeLabel(keepsHDR10Plus: false)) }
            if shown.addHDR10Plus { parts.append("addHDR10+") }
            if shown.removeHDR10Plus { parts.append("removeHDR10+") }
            if shown.notHDR { parts.append("notHDR") }
            if !shown.keptReasons.isEmpty { parts.append("kept") }
            return parts.joined(separator: " | ")
        }
        expect(line(track(["hdr10plus", "hdr10"], eligible: ["dv-from-hdr10plus", "strip-hdr10plus"])) == "Add Dolby Vision 8.1 (from HDR10+) | removeHDR10+", "HDR10+ file: Add DV 8.1 (from HDR10+) and Remove HDR10+")
        expect(line(track(["hdr10"], eligible: ["dv-from-hdr10"])) == "Add Dolby Vision 8.1 (from HDR10) | addHDR10+", "HDR10 file: Add DV 8.1 (from HDR10) and Add HDR10+")
        expect(line(track(["hlg"], eligible: ["dv84-from-hlg"])) == "Add Dolby Vision 8.4 (from HLG)", "HLG file: only Add DV 8.4 (from HLG), no HDR10+")
        expect(line(track(["dolby-vision", "hdr10"], dv: #"{"profile":8,"compatibility":1}"#, eligible: ["strip-dv"])) == "Remove Dolby Vision (Keep HDR10 Base) | addHDR10+", "DV 8.1: remove DV and Add HDR10+")
        expect(line(track(["dolby-vision", "hdr10", "hdr10plus"], dv: #"{"profile":8,"compatibility":1}"#, eligible: ["strip-dv", "strip-hdr10plus"])) == "Remove Dolby Vision (Keep HDR10 Base) | removeHDR10+", "DV 8.1 with HDR10+: remove DV and Remove HDR10+")
        expect(line(track(["dolby-vision", "hdr10"], dv: #"{"profile":7,"compatibility":6}"#, eligible: ["strip-dv", "dv-to-81"])) == "change7 | Remove Dolby Vision (Keep HDR10 Base)", "DV 7: change 7 to 8.1 and remove DV, no HDR10+")
        expect(line(track(["dolby-vision", "hdr10", "hdr10plus"], dv: #"{"profile":7,"compatibility":6}"#, eligible: ["strip-dv", "dv-to-81", "strip-hdr10plus"])).hasSuffix("removeHDR10+"), "DV 7 with HDR10+ also offers Remove HDR10+")
        expect(line(track(["dolby-vision", "hlg"], dv: #"{"profile":8,"compatibility":4}"#, eligible: ["strip-dv"])) == "Remove Dolby Vision (Keep HLG Base)", "DV 8.4: remove DV only, HDR10+ hidden")
        expect(line(track(["dolby-vision", "sdr"], dv: #"{"profile":8,"compatibility":2}"#, eligible: ["strip-dv"])) == "Remove Dolby Vision (Keep SDR Base)", "DV 8.2: remove DV only, HDR10+ hidden")
        expect(line(track(["sdr"])) == "notHDR", "a plain picture shows one line: This video is not HDR")
        for profile in [5, 9, 10, 20] {
            expect(line(track(["dolby-vision"], dv: #"{"profile":\#(profile),"compatibility":0}"#)) == "kept", "Dolby Vision \(profile) is kept as it is")
        }
        expect(line(track(["hdr10"], codec: "av1")) == "kept" && line(track(["hlg"], codec: "vp9")) == "kept", "HDR in AV1 or VP9 is kept as it is")
        expect(line(track(["sdr"], codec: "av1")) == "notHDR", "SDR in AV1 is simply not HDR")
        expect(HDRShown.of(track(["hdr10"], codec: "av1")).keptReasons[0].contains("AV1"), "the reason names the codec")
        // Several files: the union, and the combined wording when the kinds differ.
        let plus = track(["hdr10plus"], eligible: ["dv-from-hdr10plus"]), hlg = track(["hlg"], eligible: ["dv84-from-hlg"])
        expect(HDRShown.of([plus], everyTrack: false).addLabel == "Add Dolby Vision 8.1 (from HDR10+)", "one kind keeps its own wording")
        expect(HDRShown.of([plus, hlg], everyTrack: true).addLabel == "Add Dolby Vision (8.1 or 8.4, to suit each file)", "different kinds read: 8.1 or 8.4, to suit each file")
        expect(HDRShown.of([plus, hlg], everyTrack: false).addLabel == "Add Dolby Vision 8.1 (from HDR10+)", "under main-video scope only the main video decides the kind")
        // The one add choice picks, per file, HDR10+, then HDR10, then HLG; the job key is the worker's word.
        var add = HDRChoices(); add.set(\.addDolbyVision, to: true)
        expect(OptionRules.hdrPlan(facts: plus, choices: add).generate == "hdr10plus", "plan: HDR10+ file uses hdr10plus")
        expect(OptionRules.hdrPlan(facts: track(["hdr10"], eligible: ["dv-from-hdr10"]), choices: add).generate == "hdr10", "plan: HDR10 file uses hdr10")
        expect(OptionRules.hdrPlan(facts: hlg, choices: add).generate == "hlg", "plan: HLG file uses hlg (Dolby Vision 8.4)")
        expect(OptionRules.hdrPlan(facts: track(["hlg"]), choices: add).isEmpty, "plan: a file that cannot take it gets no change")
        // Add HDR10+ is shown but greyed with "not available in this build yet" while the worker does not offer it; allowed when it does.
        let measuredOff = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"hevc","formats":["hdr10"],"eligible":["dv-from-hdr10"],"reasons":{}}]}"#)
        expect(judge(.hdr("add-hdr10plus"), measuredOff) == .doesNotApply(OptionRules.addHDR10PlusNotYet), "Add HDR10+ is greyed with the not-yet reason when the worker lacks it")
        let measuredOn = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"hevc","formats":["hdr10"],"eligible":["dv-from-hdr10","add-hdr10plus"],"reasons":{}}]}"#)
        expect(judge(.hdr("add-hdr10plus"), measuredOn) == .applies, "Add HDR10+ applies when the worker offers it")
        var measured = HDRChoices(); measured.set(\.addHDR10Plus, to: true)
        expect(OptionRules.hdrPlan(facts: measuredOn.videoHdr[0], choices: measured).addHDR10Plus, "plan: Add HDR10+ is carried when eligible")
        expect(!OptionRules.hdrPlan(facts: measuredOff.videoHdr[0], choices: measured).addHDR10Plus, "plan: Add HDR10+ is dropped when the worker lacks it")
        measured.set(\.removeHDR10Plus, to: true)
        expect(!measured.addHDR10Plus, "adding and removing HDR10+ turn each other off")
        // S3 (build 99 review): Remove Dolby Vision and Add HDR10+ exclude each other in the screen, and a batch that combines them drops the add.
        var stripThenAdd = HDRChoices(); stripThenAdd.set(\.removeDolbyVision, to: true); stripThenAdd.set(\.addHDR10Plus, to: true)
        expect(stripThenAdd.addHDR10Plus && !stripThenAdd.removeDolbyVision, "S3: ticking Add HDR10+ turns Remove Dolby Vision off")
        stripThenAdd.set(\.removeDolbyVision, to: true)
        expect(!stripThenAdd.addHDR10Plus && stripThenAdd.removeDolbyVision, "S3: ticking Remove Dolby Vision turns Add HDR10+ off")
        let dv81 = track(["dolby-vision", "hdr10"], dv: #"{"profile":8,"compatibility":1}"#, eligible: ["strip-dv", "add-hdr10plus"])
        let combined = HDRChoices(removeDolbyVision: true, addHDR10Plus: true) // a batch can still hold both
        expect(OptionRules.hdrPlan(facts: dv81, choices: combined).stripDolbyVision && !OptionRules.hdrPlan(facts: dv81, choices: combined).addHDR10Plus, "S3: plan drops the HDR10+ add when Dolby Vision is removed")
        // S2: a profile 7 film in a batch with Add HDR10+ but without the 8.1 change gets no HDR10+ add; with the change it does.
        let film7 = track(["dolby-vision", "hdr10"], dv: #"{"profile":7,"compatibility":6}"#, eligible: ["strip-dv", "dv-to-81", "add-hdr10plus"])
        var plusOnly = HDRChoices(); plusOnly.set(\.addHDR10Plus, to: true)
        expect(!OptionRules.hdrPlan(facts: film7, choices: plusOnly).addHDR10Plus, "S2: profile 7 without the 8.1 change gets no HDR10+ add")
        expect(OptionRules.hdrPlan(facts: film7, choices: plusOnly).hdr10PlusSkippedForProfile7, "S2: the skipped profile 7 film gets a reason note")
        expect(!OptionRules.hdrPlan(facts: track(["hdr10"], eligible: ["add-hdr10plus"]), choices: plusOnly).hdr10PlusSkippedForProfile7, "S2: a plain HDR10 file has no skip note")
        expect(OptionRules.hdrPlan(facts: track(["hdr10"], eligible: ["add-hdr10plus"]), choices: plusOnly).addHDR10Plus, "S2: a plain HDR10 file in the same batch still gets it")
        var plusAnd81 = plusOnly; plusAnd81.set(\.dolbyVision7To81, to: true)
        expect(OptionRules.hdrPlan(facts: film7, choices: plusAnd81).addHDR10Plus && OptionRules.hdrPlan(facts: film7, choices: plusAnd81).convertTo81, "S2: profile 7 with the 8.1 change gets both")
        // The one add switch is judged by the picture's own kind.
        let hlgFile = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"hevc","formats":["hlg"],"eligible":["dv84-from-hlg"],"reasons":{}}]}"#)
        expect(judge(.hdr(OptionRules.addDolbyVisionAction), hlgFile) == .applies, "the one add switch applies to an HLG file through its own action")
        // Measured routes (D-552): no MaxCLL/MaxFALL means the measured route; the setting and a same-job HDR10+ choose it too.
        let noLight = track(["hdr10"], eligible: ["dv-from-measured", "add-hdr10plus"])
        expect(noLight.addAction == "dv-from-measured", "an HDR10 picture with no brightness figures is added to by measuring")
        expect(OptionRules.hdrPlan(facts: noLight, choices: add).generate == "measured", "plan: no MaxCLL means measured")
        let bothRoutes = track(["hdr10"], eligible: ["dv-from-hdr10", "dv-from-measured", "add-hdr10plus"])
        expect(OptionRules.hdrPlan(facts: bothRoutes, choices: add).generate == "hdr10", "plan: the quick route is the default")
        expect(OptionRules.hdrPlan(facts: bothRoutes, choices: add, measureEveryScene: true).generate == "measured", "plan: the setting measures every scene")
        var addBoth = add; addBoth.set(\.addHDR10Plus, to: true)
        expect(OptionRules.hdrPlan(facts: bothRoutes, choices: addBoth).generate == "measured" && OptionRules.hdrPlan(facts: bothRoutes, choices: addBoth).addHDR10Plus, "plan: HDR10+ in the same job makes the measured data free")
        // Two views (3D): no HDR switch at all, one line.
        let twoView = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"hevc","formats":["hdr10","dolby-vision"],"twoView":true,"eligible":["strip-dv"],"reasons":{},"dolbyVision":{"profile":20,"compatibility":0}}]}"#).videoHdr[0]
        let shown3D = HDRShown.of(twoView)
        expect(!shown3D.hasOptions && shown3D.twoViewLine == HDRShown.twoViewText(dolbyVision20: true), "Dolby Vision 20: every switch hidden, the 3D line shown")
        expect(shown3D.twoViewLine?.hasPrefix("Dolby Vision 20 (3D, two views).") == true, "profile 20 wording names Dolby Vision 20")
        let plain3D = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"x","codec":"hevc","formats":["hdr10"],"twoView":true,"eligible":["dv-from-hdr10"],"reasons":{}}]}"#).videoHdr[0]
        expect(!HDRShown.of(plain3D).hasOptions && HDRShown.of(plain3D).twoViewLine?.contains("Dolby Vision") == false, "other 3D video: the same line without the Dolby Vision part")
        // M2 (build 99 review): the app's own decoder (VideoHDRInspection) must keep twoView and lightLevels from the worker's hdr_streams entry,
        // or the 3D line never shows. The sample has the keys the worker writes (remux_helper.py, hdr_streams.append).
        let workerEntry = #"{"stream":0,"track":1,"codec":"hevc","summary":"HDR10","formats":["hdr10"],"dolbyVision":null,"lightLevels":false,"twoView":true,"eligible":["dv-from-measured"],"reasons":{}}"#
        let decoded = try! JSONDecoder().decode(VideoHDRInspection.self, from: Data(workerEntry.utf8))
        expect(decoded.twoView == true && decoded.lightLevels == false, "M2: VideoHDRInspection decodes twoView and lightLevels")
        expect(decoded.facts.twoView == true && decoded.facts.lightLevels == false, "M2: the facts carry twoView and lightLevels on")
        expect(!HDRShown.of(decoded.facts).hasOptions && HDRShown.of(decoded.facts).twoViewLine != nil, "M2: a two-view HDR10 file shows the 3D line, no switches")
        // Removal wording: HDR10+ kept, or the picture that stays.
        var kept = HDRShown(); kept.removeBases = [.hdr10]
        expect(kept.removeLabel(keepsHDR10Plus: true) == "Remove Dolby Vision (Keep HDR10+)", "removal that keeps HDR10+ says so")
        expect(kept.removeLabel(keepsHDR10Plus: false) == "Remove Dolby Vision (Keep HDR10 Base)", "removal wording: HDR10 base")
        // A choice for MKV with 608 captions.
        var clash = OptionChoice()
        // Pick MKV.
        clash.format = "MKV"
        // Ask for 608.
        clash.cea608 = true
        // An MKV with Dolby Vision video and a possible caption source.
        let dvMKV = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source"],"container":"MKV","ceaPlans":{},"videoHdr":[{"eligible":["strip-dv"],"reasons":{}}]}"#)
        // HDR stripping clashes with embedded MKV captions and says so.
        expect(judge(.hdr("strip-dv"), dvMKV, clash) == .doesNotApply(OptionRules.hdrWithCEA), "HDR with embedded MKV CEA")

        // --- The batch rule ----------------------------------------------------------------------------------------------
        // Three sample verdicts for the batch tests: applies...
        let a = Applicability.applies
        // ...does not apply (no audio)...
        let b = Applicability.doesNotApply("No audio.")
        // ...does not apply (other reason).
        let c = Applicability.doesNotApply("Other.")
        // An empty batch is enabled and says nothing.
        expect(OptionRules.batch([]) == BatchApplicability(enabled: true, caption: nil, tooltip: nil), "empty batch is enabled and silent")
        // If every file applies there is no caption or tooltip.
        expect(OptionRules.batch([("1", a), ("2", a)]) == BatchApplicability(enabled: true, caption: nil, tooltip: nil), "all apply: no text")
        // Five files, three apply.
        let some = OptionRules.batch([("one.mkv", a), ("two.mkv", b), ("three.mkv", a), ("four.mkv", c), ("five.mkv", a)])
        // It is enabled with a count caption.
        expect(some.enabled && some.caption == "Applies to 3 of 5 files.", "partial caption: \(String(describing: some.caption))")
        // The tooltip names the files that do not apply and why.
        expect(some.tooltip == "Applies to 3 of 5 files.\ntwo.mkv: No audio.\nfour.mkv: Other.", "partial tooltip: \(String(describing: some.tooltip))")
        // Eight files, one applies: seven not applying.
        let many = OptionRules.batch([("a", a)] + (1...7).map { ("f\($0)", b) })
        // The tooltip lists five files then "and 2 more".
        expect(many.caption == "Applies to 1 of 8 files." && many.tooltip!.hasSuffix("f5: No audio.\nand 2 more"), "tooltip lists five, then a count")
        // None apply and all give the same reason: the option is disabled and that reason is shown.
        expect(OptionRules.batch([("x", b), ("y", b)]) == BatchApplicability(enabled: false, caption: "No audio.", tooltip: "No audio."), "none apply, one reason")
        // None apply with different reasons: a general text is shown.
        expect(OptionRules.batch([("x", b), ("y", c)]) == BatchApplicability(enabled: false, caption: OptionRules.batchNone, tooltip: OptionRules.batchNone), "none apply, different reasons")
        // If one file is unknown the option stays enabled.
        expect(OptionRules.batch([("x", .unknown("")), ("y", b)]).enabled, "unknown keeps it enabled")
        // A note shared by every file is shown.
        expect(OptionRules.batch([("x", .unknown("Note.")), ("y", .unknown("Note."))]).caption == "Note.", "a shared note is shown")

        // Which files count: those using the defaults; with none, all inspected; the uninspected are left out.
        // A file with its own options; 608 does not apply to it.
        let own = BatchFile(name: "own", usesDefaults: false, facts: owner) // 608 does not apply
        // A file using the defaults; 608 applies.
        let plain = BatchFile(name: "plain", usesDefaults: true, facts: french) // 608 applies
        // A file not yet inspected (no facts).
        let waiting = BatchFile(name: "waiting", usesDefaults: true, facts: nil)
        // Only the inspected file that follows the defaults is counted.
        expect(OptionRules.counted([own, plain, waiting]).map(\.name) == ["plain"], "only inspected files that follow the defaults")
        // If no file follows defaults, all inspected files count.
        expect(OptionRules.counted([own, waiting]).map(\.name) == ["own"], "all own options: all inspected files count")
        // Nothing inspected counts nothing.
        expect(OptionRules.counted([waiting]).isEmpty, "nothing inspected")
        // A file with its own options is not counted, so the batch 608 follows only the default-following file.
        // So the batch caption stays empty.
        expect(OptionRules.batchApplicability(of: .cea608, files: [own, plain], choice: OptionChoice()).caption == nil, "own options do not change the batch caption")
        // Two default-following files, one covered and one not.
        let both = OptionRules.batchApplicability(of: .cea608, files: [BatchFile(name: "e", usesDefaults: true, facts: owner), plain], choice: OptionChoice())
        // It says 1 of 2, and the tooltip names the one that does not apply.
        expect(both.enabled && both.caption == "Applies to 1 of 2 files." && both.tooltip!.contains("e: Every subtitle already has a CEA-608"), "judged per file, text for the other")
        // With no files the option is enabled.
        expect(OptionRules.batchApplicability(of: .cea608, files: [], choice: OptionChoice()).enabled, "no files: enabled")

        // effective: a copy, never a change to the stored choice.
        // --- effective: a copy, never a change to the stored choice -------------------------------------------------------
        // A choice that wants many options.
        var wants = OptionChoice()
        // Wants 608.
        wants.cea608 = true
        // Wants 708.
        wants.cea708 = true
        // Wants video renaming.
        wants.renameVideo = true
        // Wants trickplay.
        wants.trickplay = true
        // What would actually be sent for the English-covered file.
        let sent = OptionRules.effective(wants, facts: owner)
        // 608 is dropped, 708 is kept.
        expect(!sent.cea608 && sent.cea708, "608 not sent, 708 sent")
        // The stored choice was not changed.
        expect(wants.cea608 && wants.cea708, "the stored choice is not changed")
        // Applicable choices stay.
        expect(sent.renameVideo && sent.trickplay, "applicable choices stay")
        // What is sent for a cover-art-only file.
        let sentCover = OptionRules.effective(wants, facts: coverArt)
        // Video rename, trickplay and 608 are all dropped.
        expect(!sentCover.renameVideo && !sentCover.trickplay && !sentCover.cea608, "no moving video: those are not sent")
        // What is sent for a trimmed file.
        let sentTrim = OptionRules.effective(wants, facts: trimmed)
        // Replace, package, lookup and artwork are all switched off.
        expect(!sentTrim.overwrite && !sentTrim.package && !sentTrim.lookup && !sentTrim.catalogArtwork, "trim switches off replace and package, and what hangs on it")
        // What is sent for a file with no subtitles.
        let noSubs = OptionRules.effective(wants, facts: none)
        // Keep subtitles, rename subtitles and 708 are dropped.
        expect(!noSubs.keepSubtitles && !noSubs.renameSubtitles && !noSubs.cea708, "no subtitles: keep and captions not sent")
    }
}
