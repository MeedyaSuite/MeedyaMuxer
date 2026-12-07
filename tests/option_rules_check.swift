// Checks the pure option rules (src/OptionApplicability.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/OptionApplicability.swift (plus the files it needs) by tests/test_option_rules.py. Modes:
//
//   rules                          fixed cases for every option row, the batch rule and `effective`
//   facts INSPECTION.json FORMAT [audioChanges=on|off]   reads a worker inspection (the JSON the app decodes) and prints, as JSON on standard
//                                  output, the answer for every option with default choices in that output format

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
        choice.cea608 = true // ask for both caption kinds, as a person who ticked them
        choice.cea708 = true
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
            case .unknown: state = "unknown"
            case .doesNotApply: state = "doesNotApply"
            }
            out[name] = ["state": state, "text": answer.text ?? ""] // JSON-friendly
        }
        let json = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]) // stable key order
        print(String(decoding: json, as: UTF8.self)) // the Python test parses this line
    }

    /// A CEA plan with English subtitle 3 and English CEA-608 stream 6 already present, as the worker would send it.
    static let englishCovered608 = """
    {"capabilities":["video","motion-video","audio","subtitle","cea-source"],"container":"MP4",
     "ceaPlans":{"embedded":"absent",
       "608":{"from":[],"skipped":{"3":"already has a CEA-608 track in its language"},"kinds":{"3":"text"},"covered":["English"]},
       "708":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[]}}}
    """

    /// The fixed cases.
    static func rules() {
        // --- Captions on MP4: owner decision A, 608 and 708 judged apart, matched by language. -------------------------
        let owner = facts(englishCovered608) // English subtitle with an English CEA-608 track
        expect(judge(.cea608, owner) == .doesNotApply("Every subtitle already has a CEA-608 track in its language (English)."),
               "608 is covered by the English 608 track: \(judge(.cea608, owner))")
        expect(judge(.cea708, owner) == .applies, "708 is still offered for the English subtitle")
        var noKeep = OptionChoice() // Keep Subtitles off
        noKeep.keepSubtitles = false
        expect(judge(.cea708, owner, noKeep) == .doesNotApply(OptionRules.keepOffForCaptions), "Keep off blocks 708")

        // A different language is not covered: French subtitle made from, English already covered.
        let french = facts("""
        {"capabilities":["video","motion-video","subtitle","cea-source"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[5],"skipped":{"3":"covered"},"kinds":{"3":"text","5":"text"},"covered":["English"]},
         "708":{"from":[3,5],"skipped":{},"kinds":{"3":"text","5":"text"}}}}
        """)
        expect(judge(.cea608, french) == .applies, "608 offered because the French subtitle has none")

        // No language: the app cannot tell, the option stays enabled with a note.
        let undetermined = facts("""
        {"capabilities":["video","motion-video","subtitle"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[3]},
         "708":{"from":[3],"skipped":{},"kinds":{"3":"text"},"unsure":[3]}}}
        """)
        expect(judge(.cea608, undetermined) == .unknown(OptionRules.languageNote), "no language never blocks")
        expect(judge(.cea608, undetermined).isEnabled, "unknown is enabled")

        // Bitmap only: enabled with the recognition note.
        let bitmap = facts("""
        {"capabilities":["video","motion-video","subtitle"],"container":"MP4",
         "ceaPlans":{"embedded":"absent","608":{"from":[4],"skipped":{},"kinds":{"4":"bitmap"},"unsure":[4]},
         "708":{"from":[4],"skipped":{},"kinds":{"4":"bitmap"},"unsure":[4]}}}
        """)
        expect(judge(.cea708, bitmap) == .unknown(OptionRules.bitmapNote), "bitmap only keeps the option on with a note")

        // Captions inside the picture data do not count as an equivalent: enabled with a note.
        let embedded = facts("""
        {"capabilities":["video","motion-video","subtitle","embedded-cea"],"container":"MP4",
         "ceaPlans":{"embedded":"present","608":{"from":[3],"skipped":{},"kinds":{"3":"text"}},"708":{"from":[3],"skipped":{},"kinds":{"3":"text"}}}}
        """)
        expect(judge(.cea608, embedded) == .unknown(OptionRules.embeddedNote), "embedded captions: enabled with a note")

        // The reasons, in the plan's order.
        let none = facts("""
        {"capabilities":["video","motion-video","audio"],"container":"MP4","ceaPlans":{"embedded":"absent","608":{"from":[],"skipped":{}},"708":{"from":[],"skipped":{}}}}
        """)
        expect(judge(.cea608, none) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "no subtitles at all")
        expect(judge(.cea608, none, noKeep) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "no subtitles beats Keep off")
        let audioOnly = facts("""
        {"capabilities":["audio","subtitle"],"container":"MP4","ceaPlans":{"embedded":"absent","608":{"from":[3],"skipped":{}},"708":{"from":[3],"skipped":{}}}}
        """)
        expect(judge(.cea608, audioOnly) == .doesNotApply(OptionRules.noVideoForCaptions), "no moving video")
        var webm = OptionChoice() // a format with no caption options
        webm.format = "WEBM"
        expect(judge(.cea608, owner, webm) == .doesNotApply(OptionRules.noCaptionsInFormat), "WebM has no captions")
        // An older worker (no ceaPlans) falls back to the capability word and to `video`.
        let older = facts(#"{"capabilities":["video","subtitle","cea-source"],"container":"MP4"}"#)
        expect(judge(.cea608, older).isEnabled && judge(.renameVideo, older) == .applies, "older worker stays enabled")

        // --- Captions on MKV --------------------------------------------------------------------------------------------
        var mkv = OptionChoice()
        mkv.format = "MKV"
        let mkvOK = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source"],"container":"MKV","ceaPlans":{}}"#)
        expect(judge(.cea608, mkvOK, mkv) == .applies, "MKV source eligible")
        let mkvScan = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source","cea-scan-unavailable"],"container":"MKV","ceaPlans":{}}"#)
        expect(judge(.cea708, mkvScan, mkv) == .unknown(OptionRules.scanNote), "scan unavailable stays enabled")
        let mkvHas = facts(#"{"capabilities":["video","motion-video","subtitle","embedded-cea"],"container":"MKV","ceaPlans":{}}"#)
        expect(judge(.cea608, mkvHas, mkv) == .doesNotApply(OptionRules.mkvEmbeddedPresent), "MKV with embedded CEA")
        let mkvNoSub = facts(#"{"capabilities":["video","motion-video"],"container":"MKV","ceaPlans":{}}"#)
        expect(judge(.cea608, mkvNoSub, mkv) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "MKV no subtitles says so first")
        let mkvOther = facts(#"{"capabilities":["video","motion-video","subtitle"],"container":"MKV","ceaPlans":{}}"#)
        expect(judge(.cea608, mkvOther, mkv) == .doesNotApply(OptionRules.mkvNeedsSource), "MKV unsuitable video or subtitles")

        // WP4: no subtitles is said first even when Keep Subtitles is off (that toggle is itself greyed), and trickplay
        // needs the package.
        var mkvNoKeep = mkv
        mkvNoKeep.keepSubtitles = false
        expect(judge(.cea608, mkvNoSub, mkvNoKeep) == .doesNotApply(OptionRules.noSubtitlesForCaptions), "MKV: no subtitles beats Keep off")
        expect(judge(.cea608, mkvOK, mkvNoKeep) == .doesNotApply(OptionRules.keepOffForCaptions), "MKV: Keep off with subtitles")
        var previewsNoPackage = OptionChoice()
        previewsNoPackage.package = false
        expect(judge(.trickplay, owner, previewsNoPackage) == .doesNotApply(OptionRules.trickplayNeedsPackage), "trickplay needs the package")

        // --- Track names, keep, trickplay (rows 2 to 5, 18) -------------------------------------------------------------
        let coverArt = facts(#"{"capabilities":["video","audio"],"container":"MP4","ceaPlans":{"embedded":"absent"}}"#)
        expect(judge(.renameVideo, coverArt) == .doesNotApply(OptionRules.noVideoToRename), "cover art is not a video track")
        expect(judge(.trickplay, coverArt) == .doesNotApply(OptionRules.noVideoForPreviews), "no previews from cover art")
        expect(judge(.renameAudio, none) == .applies, "audio present")
        expect(judge(.renameAudio, mkvNoSub) == .doesNotApply(OptionRules.noAudio), "no audio")
        expect(judge(.renameSubtitles, owner, noKeep) == .doesNotApply(OptionRules.keepOffForRename), "rename subtitles needs Keep")
        expect(judge(.renameSubtitles, none) == .doesNotApply(OptionRules.noSubtitleTracks), "no subtitles to rename")
        expect(judge(.keepSubtitles, mkvHas) == .applies, "keep applies with a subtitle track")
        let onlyEmbedded = facts(#"{"capabilities":["video","motion-video","embedded-cea"],"container":"MP4","ceaPlans":{}}"#)
        expect(judge(.keepSubtitles, onlyEmbedded) == .doesNotApply(OptionRules.noSubtitleTracks + " Captions inside the video are kept with it."),
               "keep: captions in the video are kept anyway")

        // --- AAC (rows 9 and 10) ----------------------------------------------------------------------------------------
        let aacNeeded = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[3],"withoutChanges":[]}}"#)
        expect(judge(.aac, aacNeeded) == .applies, "an AAC copy would be made")
        expect(judge(.audioChanges, aacNeeded) == .applies, "changes add a copy")
        let aacSame = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[3],"withoutChanges":[3]}}"#)
        expect(judge(.audioChanges, aacSame) == .doesNotApply(OptionRules.noAACChange), "changes make no difference")
        let aacNone = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[]}}"#)
        expect(judge(.aac, aacNone) == .doesNotApply(OptionRules.noAACNeeded), "every language has an AAC track")
        let aacReason = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[],"notes":["Only commentary."]}}"#)
        expect(judge(.aac, aacReason) == .doesNotApply("Only commentary."), "the worker's single reason is used")
        let aacAbsent = facts(#"{"capabilities":["audio"]}"#)
        expect(judge(.aac, aacAbsent) == .unknown("") && judge(.audioChanges, aacAbsent) == .unknown(""), "no plan: unknown, enabled")
        // The review's latent.mkv: FLAC 5.1 96 kHz, AAC 5.1, AC-3 stereo. Changes allowed adds nothing; forbidden adds track 3.
        let latent = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[],"withoutChanges":[3],"changing":[],"notes":["Existing AAC track."]}}"#)
        var changesOn = OptionChoice()
        changesOn.audioChanges = true
        var changesOff = OptionChoice()
        changesOff.audioChanges = false
        expect(judge(.aac, latent, changesOff) == .applies, "latent: without changes an AAC copy is made")
        expect(judge(.aac, latent, changesOn) == .doesNotApply("Existing AAC track."), "latent: with changes nothing is added")
        let needsChange = facts(#"{"capabilities":["audio"],"aacPlan":{"withChanges":[2],"withoutChanges":[],"changing":[2],"notes":[]}}"#)
        expect(judge(.aac, needsChange, changesOff) == .doesNotApply(OptionRules.noAACWithoutChange), "only a changed copy: needs the option")
        expect(judge(.aac, needsChange, changesOn) == .applies, "only a changed copy: allowed")
        var aacOff = OptionChoice()
        aacOff.aac = false
        expect(!judge(.audioChanges, aacNeeded, aacOff).isEnabled, "changes need AAC on")
        expect(judge(.aac, mkvNoSub) == .doesNotApply(OptionRules.noAudio), "AAC needs audio")

        // --- Lossless (rows 11, 12, 22) ---------------------------------------------------------------------------------
        let lossless = facts("""
        {"capabilities":["audio","companion-alac","companion-flac"],"container":"MKV",
         "companionPlans":{"MP4":{"alac":{"flac-and-alac-wide":[{"track":2,"source":"x","adds":[{"codec":"alac","layout":"7.1(wide)","title":"t","encoder":"e","upToBytes":1}],"skipped":[]}],
                                  "skip":[{"track":2,"source":"x","adds":[],"skipped":[{"codec":"alac","reason":"Skipped by the setting."}]}]},
                           "flac":[{"track":2,"source":"x","adds":[],"skipped":[{"codec":"flac","reason":"The file already has FLAC."}]}]}}}
        """)
        var alacOn = OptionChoice()
        alacOn.addALAC = true
        expect(judge(.alac, lossless, alacOn) == .applies, "ALAC would be added")
        expect(judge(.flac, lossless) == .doesNotApply("The file already has FLAC."), "FLAC: the plan's one reason")
        var mov = OptionChoice()
        mov.format = "MOV"
        expect(judge(.flac, lossless, mov) == .doesNotApply(OptionRules.flacNotInMOV), "MOV cannot hold FLAC")
        expect(judge(.flac, lossless, webm) == .doesNotApply(OptionRules.flacNotInFormat), "no FLAC in WebM")
        expect(judge(.speakerFallback, lossless, alacOn) == .applies, "the plan differs between settings")
        expect(!judge(.speakerFallback, lossless).isEnabled, "speaker setting needs ALAC on")
        let sameAlac = facts(#"{"capabilities":["audio","companion-alac"],"companionPlans":{"MP4":{"alac":{"a":[],"b":[]},"flac":[]}}}"#)
        expect(judge(.speakerFallback, sameAlac, alacOn) == .doesNotApply(OptionRules.noSpeakerChoice), "no difference between settings")
        let noPlan = facts(#"{"capabilities":["audio","companion-alac"]}"#)
        expect(judge(.alac, noPlan, alacOn) == .unknown("") && judge(.speakerFallback, noPlan, alacOn) == .unknown(""), "no plan: fall back to the capability")
        expect(!judge(.alac, mkvNoSub, alacOn).isEnabled, "no lossless track at all")

        // --- Replace, trash, package, lookup, artwork (rows 13 to 17) ---------------------------------------------------
        let sameMP4 = facts(#"{"capabilities":["video"],"container":"MP4"}"#)
        expect(judge(.replaceSources, sameMP4) == .applies, "same format replaces")
        expect(judge(.replaceSources, sameMP4, mkv) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "different format")
        var trimmed = sameMP4
        trimmed.trimmed = true
        expect(judge(.replaceSources, trimmed) == .doesNotApply(OptionRules.trimmedReplace), "trim blocks replace")
        expect(judge(.trashSource, trimmed) == .doesNotApply(OptionRules.trimmedReplace), "trim blocks trash")
        expect(judge(.package, trimmed) == .doesNotApply(OptionRules.trimmedPackage), "trim blocks package")
        expect(judge(.trashSource, sameMP4) == .doesNotApply(OptionRules.alreadyReplaced), "replacing already trashes")
        var keepBoth = OptionChoice()
        keepBoth.overwrite = false
        expect(judge(.trashSource, sameMP4, keepBoth) == .applies, "a new file can trash the original")
        expect(judge(.trashSource, sameMP4, mkv) == .applies, "different format is a new file")
        // An empty container (the worker sends one for every .m4v) never replaces: the job compares the names exactly.
        let m4v = facts(#"{"capabilities":["video"],"container":""}"#)
        expect(judge(.replaceSources, m4v) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "m4v with MP4 output: no replace")
        expect(judge(.trashSource, m4v) == .applies, "m4v with MP4 output: a new file, so trash applies")
        expect(judge(.replaceSources, facts(#"{"capabilities":["video"],"container":"mp4"}"#)) == .doesNotApply(OptionRules.replaceNeedsSameFormat), "names compared exactly")
        var noPackage = OptionChoice()
        noPackage.package = false
        expect(judge(.lookup, sameMP4, noPackage) == .doesNotApply(OptionRules.lookupNeedsPackage), "lookup needs package")
        expect(judge(.catalogArtwork, sameMP4, noPackage) == .doesNotApply(OptionRules.artworkNeedsLookup), "artwork needs lookup")
        var noLookup = OptionChoice()
        noLookup.lookup = false
        expect(judge(.catalogArtwork, sameMP4, noLookup) == .doesNotApply(OptionRules.artworkNeedsLookup), "artwork needs lookup on")
        expect(judge(.catalogArtwork, sameMP4) == .applies, "artwork applies")
        // Music lookup: only for an audio output, ticked by default, off when MusicBrainz is unticked in Settings or the format is OGG (#391, D-246).
        var audioChoice = OptionChoice()
        audioChoice.format = "M4A"
        expect(OptionChoice().musicLookup == true, "music lookup starts ticked")
        var oggChoice = audioChoice
        oggChoice.format = "OGG"
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: oggChoice) == .doesNotApply(OptionRules.musicLookupNoOGG),
               "music lookup is greyed for OGG")
        var settingsOff = sameMP4
        settingsOff.musicBrainzOn = false
        expect(OptionRules.applicability(of: .musicLookup, facts: settingsOff, choice: audioChoice) == .doesNotApply(OptionRules.musicLookupOff),
               "music lookup is greyed when MusicBrainz is unticked in Settings")
        expect(!OptionRules.effective(audioChoice, facts: settingsOff).musicLookup, "and is not sent")
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: audioChoice) == .applies, "music lookup applies to M4A")
        expect(OptionRules.applicability(of: .musicLookup, facts: sameMP4, choice: OptionChoice()) == .doesNotApply(OptionRules.musicLookupAudioOnly),
               "music lookup does not apply to MP4")
        var ticked = audioChoice
        ticked.musicLookup = true
        expect(OptionRules.effective(ticked, facts: sameMP4).musicLookup, "a ticked music lookup is sent for audio")
        ticked.format = "MKV"
        expect(!OptionRules.effective(ticked, facts: sameMP4).musicLookup, "and switched off for a video format")

        // --- Channels, picture shape, format -----------------------------------------------------------------------------
        expect(judge(.channels, facts(#"{"programmes":[{"number":1},{"number":2}]}"#)) == .applies, "two channels")
        expect(judge(.channels, sameMP4) == .doesNotApply(OptionRules.oneChannel), "one channel")
        expect(judge(.pictureShape, sameMP4, mkv) == .applies && !judge(.pictureShape, sameMP4).isEnabled, "picture shape is MKV only")
        expect(judge(.format, sameMP4) == .applies, "format always applies")

        // --- HDR (rows 8 and 19) ----------------------------------------------------------------------------------------
        let dv = facts(#"{"videoHdr":[{"stream":0,"track":1,"summary":"DV","eligible":["strip-dv"],"reasons":{"dv-from-hdr10plus":"Already Dolby Vision."}}]}"#)
        expect(judge(.hdr("strip-dv"), dv) == .applies, "DV can be removed")
        expect(judge(.hdr("dv-from-hdr10plus"), dv) == .doesNotApply("Already Dolby Vision."), "the worker's reason is shown")
        expect(judge(.hdr("strip-hdr10plus"), dv) == .doesNotApply(OptionRules.hdrNotApplicable), "no reason given: general text")
        expect(judge(.hdr("strip-dv"), sameMP4) == .doesNotApply(OptionRules.noHDRVideo), "no video at all")
        var clash = OptionChoice()
        clash.format = "MKV"
        clash.cea608 = true
        let dvMKV = facts(#"{"capabilities":["video","motion-video","subtitle","mkv-cea-source"],"container":"MKV","ceaPlans":{},"videoHdr":[{"eligible":["strip-dv"],"reasons":{}}]}"#)
        expect(judge(.hdr("strip-dv"), dvMKV, clash) == .doesNotApply(OptionRules.hdrWithCEA), "HDR with embedded MKV CEA")

        // --- The batch rule ----------------------------------------------------------------------------------------------
        let a = Applicability.applies
        let b = Applicability.doesNotApply("No audio.")
        let c = Applicability.doesNotApply("Other.")
        expect(OptionRules.batch([]) == BatchApplicability(enabled: true, caption: nil, tooltip: nil), "empty batch is enabled and silent")
        expect(OptionRules.batch([("1", a), ("2", a)]) == BatchApplicability(enabled: true, caption: nil, tooltip: nil), "all apply: no text")
        let some = OptionRules.batch([("one.mkv", a), ("two.mkv", b), ("three.mkv", a), ("four.mkv", c), ("five.mkv", a)])
        expect(some.enabled && some.caption == "Applies to 3 of 5 files.", "partial caption: \(String(describing: some.caption))")
        expect(some.tooltip == "Applies to 3 of 5 files.\ntwo.mkv: No audio.\nfour.mkv: Other.", "partial tooltip: \(String(describing: some.tooltip))")
        let many = OptionRules.batch([("a", a)] + (1...7).map { ("f\($0)", b) })
        expect(many.caption == "Applies to 1 of 8 files." && many.tooltip!.hasSuffix("f5: No audio.\nand 2 more"), "tooltip lists five, then a count")
        expect(OptionRules.batch([("x", b), ("y", b)]) == BatchApplicability(enabled: false, caption: "No audio.", tooltip: "No audio."), "none apply, one reason")
        expect(OptionRules.batch([("x", b), ("y", c)]) == BatchApplicability(enabled: false, caption: OptionRules.batchNone, tooltip: OptionRules.batchNone), "none apply, different reasons")
        expect(OptionRules.batch([("x", .unknown("")), ("y", b)]).enabled, "unknown keeps it enabled")
        expect(OptionRules.batch([("x", .unknown("Note.")), ("y", .unknown("Note."))]).caption == "Note.", "a shared note is shown")

        // Which files count: those using the defaults; with none, all inspected; the uninspected are left out.
        let own = BatchFile(name: "own", usesDefaults: false, facts: owner) // 608 does not apply
        let plain = BatchFile(name: "plain", usesDefaults: true, facts: french) // 608 applies
        let waiting = BatchFile(name: "waiting", usesDefaults: true, facts: nil)
        expect(OptionRules.counted([own, plain, waiting]).map(\.name) == ["plain"], "only inspected files that follow the defaults")
        expect(OptionRules.counted([own, waiting]).map(\.name) == ["own"], "all own options: all inspected files count")
        expect(OptionRules.counted([waiting]).isEmpty, "nothing inspected")
        // A file with its own options is not counted, so the batch 608 follows only the default-following file.
        expect(OptionRules.batchApplicability(of: .cea608, files: [own, plain], choice: OptionChoice()).caption == nil, "own options do not change the batch caption")
        let both = OptionRules.batchApplicability(of: .cea608, files: [BatchFile(name: "e", usesDefaults: true, facts: owner), plain], choice: OptionChoice())
        expect(both.enabled && both.caption == "Applies to 1 of 2 files." && both.tooltip!.contains("e: Every subtitle already has a CEA-608"), "judged per file, text for the other")
        expect(OptionRules.batchApplicability(of: .cea608, files: [], choice: OptionChoice()).enabled, "no files: enabled")

        // --- effective: a copy, never a change to the stored choice -------------------------------------------------------
        var wants = OptionChoice()
        wants.cea608 = true
        wants.cea708 = true
        wants.renameVideo = true
        wants.trickplay = true
        let sent = OptionRules.effective(wants, facts: owner)
        expect(!sent.cea608 && sent.cea708, "608 not sent, 708 sent")
        expect(wants.cea608 && wants.cea708, "the stored choice is not changed")
        expect(sent.renameVideo && sent.trickplay, "applicable choices stay")
        let sentCover = OptionRules.effective(wants, facts: coverArt)
        expect(!sentCover.renameVideo && !sentCover.trickplay && !sentCover.cea608, "no moving video: those are not sent")
        let sentTrim = OptionRules.effective(wants, facts: trimmed)
        expect(!sentTrim.overwrite && !sentTrim.package && !sentTrim.lookup && !sentTrim.catalogArtwork, "trim switches off replace and package, and what hangs on it")
        let noSubs = OptionRules.effective(wants, facts: none)
        expect(!noSubs.keepSubtitles && !noSubs.renameSubtitles && !noSubs.cea708, "no subtitles: keep and captions not sent")
    }
}
