// Which Remuxing options can change anything for a file, and why not when they cannot (issue #388).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rules. Nothing here draws a window, reads a setting or touches a file: the inputs are plain values (what the
// worker found in the file, and what the person chose) and the outputs are plain values (applies, cannot tell, or does
// not apply with a reason; and for a batch, whether to enable the option and what to say). The rules are checked by
// tests/option_rules_check.swift, built with this file by tests/test_option_rules.py. The Options panels in
// MacRemuxHelperApp.swift call them (WP4).
//
// Standing rules this file follows (plan docs for #388, section 2 and 3):
//   - When the app cannot tell, the option stays enabled (`.unknown`).
//   - A stored choice is never cleared. `effective` returns a COPY with the choices that do not apply switched off, which
//     is what a job is built from; the stored choice is untouched and comes back into force where it applies.
//   - Batch: enabled when it applies to at least one file that uses the defaults, judged with the batch format.
//   - Owner decision A: CEA-608 and CEA-708 are judged separately and matched by language (no language never blocks).
//   - Owner decision B: the job skips a caption that already exists and says so in the Run Log (worker side is WP1).
//
// The worker's JSON this file reads (everything is OPTIONAL: an older worker that lacks a field means "cannot tell").
// These shapes are the contract between the worker (WP1, WP2), this file (WP3) and the wiring (WP4):
//
//   "capabilities": ["video", "audio", "subtitle", "motion-video", "embedded-cea", "cea-scan-unavailable", "cea-source",
//                    "mkv-cea-source", "companion-alac", "companion-flac", ...]
//       "motion-video" is NEW (WP1): at least one video track that really moves (not cover art). A worker that sends
//       `ceaPlans` MUST also send `motion-video` when it applies; this file treats "ceaPlans present and no motion-video"
//       as "no moving video", and falls back to `video` only when `ceaPlans` is absent (an older worker).
//
//   "ceaPlans": {                       NEW (WP1). Present for every inspected file, even one with no subtitles.
//       "embedded": "present" | "absent" | "unknown",     captions inside the picture data of the video
//       "608": { "from": [3, 5],                           stream numbers a CEA-608 track WOULD be made from
//                "skipped": { "4": "already has a CEA-608 track in its language" },   stream number (a JSON string) -> why not
//                "kinds": { "3": "text", "5": "bitmap" },  stream number -> "text" or "bitmap" (bitmap = after text recognition)
//                "unsure": [5],                            streams in "from" that are only there because the app cannot tell
//                                                          (no language on either side, or a bitmap track)
//                "covered": ["English"] },                 language names (as shown to people) already covered
//       "708": { same shape for CEA-708 } }
//       "from" and "skipped" together list every source subtitle track: both empty means "no subtitles to make captions
//       from". Used for MP4, MOV and M4V (separate caption tracks). MKV uses the capability words instead.
//
//   "aacPlan": {                        NEW (WP2). Absent when no AAC encoder was found or an older worker.
//       "withChanges":    [3, 5],           source stream numbers (JSON integers) that get an AAC copy when parameter changes are allowed
//       "withoutChanges": [3],              the stream numbers that get one when they are not
//       "changing":       [5],              the ones in "withChanges" whose copy changes rate, precision or speaker labels
//       "notes": ["..."] }                  the run's own skip lines (text), from the changes-allowed pass; may be empty
//       The rules compare the two lists as sets and test them for empty. The worker is queue_aac_plan in remux_helper.py.
//
//   "companionPlans", "appleCopy", "plainFormats", "container", "videoHdr", "programmes": exactly as the app already decodes
//   them in `QueueInspection` (see CompanionPlans.swift for the companion shapes).
//
// Links (only from docs/code-reference-links.md):
//   Swift enumerations with associated values: https://docs.swift.org/swift-book/documentation/the-swift-programming-language/enumerations/
//   Swift structures: https://docs.swift.org/swift-book/documentation/the-swift-programming-language/classesandstructures/
//   Swift Codable via init(from:) is the standard Decodable protocol, see the Swift book on protocols:
//   https://docs.swift.org/swift-book/documentation/the-swift-programming-language/protocols/

import Foundation // Foundation gives String helpers and JSON decoding.

// MARK: - What the worker found, decoded

/// The CEA-608 or CEA-708 half of the worker's `ceaPlans`: which subtitles would get a caption track and which would not.
struct CEAKindPlan: Decodable, Equatable {
    /// Stream numbers a caption track would be made from. Nil means the worker did not say.
    var from: [Int]?
    /// Stream number (as text, because JSON keys are text) to the reason no caption track is made from it.
    var skipped: [String: String]?
    /// Stream number to "text" or "bitmap".
    var kinds: [String: String]?
    /// Streams in `from` that are there only because the app cannot tell (no language, or a bitmap track).
    var unsure: [Int]?
    /// Languages, as shown to people, that already have a separate caption track of this kind.
    var covered: [String]?

    /// How many source subtitle tracks the worker found for this caption kind (made from plus skipped).
    var sourceCount: Int { (from?.count ?? 0) + (skipped?.count ?? 0) }
}

/// The worker's `ceaPlans`: separate caption tracks for MP4 and MOV, judged for 608 and 708 apart.
struct CEAPlans: Decodable, Equatable {
    /// "present", "absent" or "unknown": captions inside the video's own picture data.
    var embedded: String?
    /// The CEA-608 plan.
    var c608: CEAKindPlan?
    /// The CEA-708 plan.
    var c708: CEAKindPlan?

    /// The JSON names are numbers ("608"), which cannot be Swift property names, so they are mapped here.
    enum CodingKeys: String, CodingKey {
        case embedded // "embedded" is the same in Swift and JSON
        case c608 = "608" // JSON key "608"
        case c708 = "708" // JSON key "708"
    }
}

/// The worker's `aacPlan`: the AAC copies that would be made with and without parameter changes.
struct AACPlan: Decodable, Equatable {
    /// Source stream numbers that get an AAC copy when parameter changes are allowed. Nil means unknown.
    var withChanges: [Int]?
    /// Source stream numbers that get an AAC copy when they are not allowed. Nil means unknown.
    var withoutChanges: [Int]?
    /// The skip lines the worker wrote while planning with changes allowed (text people can read); may be absent.
    var notes: [String]?

    /// The worker's reason why nothing would be added, or nil when it gave none.
    var skipReason: String? {
        guard let lines = notes, !lines.isEmpty else { return nil } // no lines, no reason
        return lines.joined(separator: " ") // one sentence per skipped track, joined
    }
}

/// What one video track says about the Dolby Vision and HDR10+ changes it can take (the app's `VideoHDRInspection`).
struct HDRFacts: Decodable, Equatable {
    /// The worker's validated operation names (for example "dv-from-hdr10plus", "strip-dv").
    var eligible: Set<String> = []
    /// For each operation the track cannot take, why (for example "Already Dolby Vision.").
    var reasons: [String: String] = [:]
}

/// Everything the rules need to know about one inspected file. Decodes straight from a worker inspection.
struct OptionFacts: Decodable {
    /// The worker's capability words (see the file header).
    var capabilities: Set<String> = []
    /// The source container as the worker names it (for example "MKV" or "mp4"); empty when unknown.
    var container = ""
    /// Separate caption plans. Nil from an older worker.
    var ceaPlans: CEAPlans?
    /// AAC plan. Nil from an older worker or when no AAC encoder was found.
    var aacPlan: AACPlan?
    /// What each lossless track gets, per output format. Nil from an older worker.
    var companionPlans: [String: CompanionContainerPlans]?
    /// Formats macOS writes as a complete copy for this file.
    var appleCopy: [String] = []
    /// Formats written as a plain copy of the tracks.
    var plainFormats: [String] = []
    /// One entry per video track.
    var videoHdr: [HDRFacts] = []
    /// How many channels a recording holds (the worker's `programmes` count).
    var programmeCount = 0
    /// True when the file is trimmed in the queue (app state, not worker data).
    var trimmed = false
    /// True unless MusicBrainz is unticked in Settings, Catalogs (app state, not worker data; D-243).
    var musicBrainzOn = true

    /// The names in a worker inspection that this struct reads.
    private enum CodingKeys: String, CodingKey {
        case capabilities, container, ceaPlans, aacPlan, companionPlans, appleCopy, plainFormats, videoHdr, programmes
    }

    /// An empty fact sheet: everything unknown, no capabilities.
    init() {}

    /// Builds facts from values the caller already holds (the app's adapter in WP4, and the fixed checks).
    init(capabilities: Set<String>, container: String = "", ceaPlans: CEAPlans? = nil, aacPlan: AACPlan? = nil,
         companionPlans: [String: CompanionContainerPlans]? = nil, appleCopy: [String] = [], plainFormats: [String] = [],
         videoHdr: [HDRFacts] = [], programmeCount: Int = 0, trimmed: Bool = false) {
        self.capabilities = capabilities // the worker's capability words
        self.container = container // the source container
        self.ceaPlans = ceaPlans // separate caption plans
        self.aacPlan = aacPlan // AAC plan
        self.companionPlans = companionPlans // lossless plans
        self.appleCopy = appleCopy // complete-copy formats
        self.plainFormats = plainFormats // plain-copy formats
        self.videoHdr = videoHdr // per-video HDR facts
        self.programmeCount = programmeCount // channel count
        self.trimmed = trimmed // trim state
    }

    /// Decodes a worker inspection. Every field is optional, and a field of an unexpected shape is read as absent so
    /// that a newer worker never stops the panel from drawing (the same leniency the app's `Lenient` gives).
    init(from decoder: Decoder) throws {
        let keys = try decoder.container(keyedBy: CodingKeys.self) // the top level of the inspection object
        capabilities = (try? keys.decode(Set<String>.self, forKey: .capabilities)) ?? [] // capability words
        container = (try? keys.decode(String.self, forKey: .container)) ?? "" // source container
        ceaPlans = try? keys.decode(CEAPlans.self, forKey: .ceaPlans) // caption plans, nil if missing or odd
        aacPlan = try? keys.decode(AACPlan.self, forKey: .aacPlan) // AAC plan, nil if missing or odd
        companionPlans = try? keys.decode([String: CompanionContainerPlans].self, forKey: .companionPlans) // lossless plans
        appleCopy = (try? keys.decode([String].self, forKey: .appleCopy)) ?? [] // complete-copy formats
        plainFormats = (try? keys.decode([String].self, forKey: .plainFormats)) ?? [] // plain-copy formats
        videoHdr = (try? keys.decode([HDRFacts].self, forKey: .videoHdr)) ?? [] // HDR facts per video track
        // The programmes are objects; only how many there are matters here, so each is read as an empty shape.
        programmeCount = (try? keys.decode([IgnoredObject].self, forKey: .programmes))?.count ?? 0
    }

    /// Whether the worker sent the new caption fields, which makes a missing `motion-video` mean "no moving video".
    var hasNewWorkerFields: Bool { ceaPlans != nil }

    /// True when the file has a moving video track. An older worker (no `ceaPlans`) falls back to `video`.
    var hasMotionVideo: Bool {
        hasNewWorkerFields ? capabilities.contains("motion-video") : capabilities.contains("video") // new rule, old fallback
    }

    /// True when `format` is written as a complete copy, so no track options apply.
    func copiesWhole(_ format: String) -> Bool { appleCopy.contains(format) || plainFormats.contains(format) }
}

/// A JSON value of any shape that is read and thrown away (used to count the entries of an array of objects).
private struct IgnoredObject: Decodable {
    /// Accepts anything: a single-value container decoding nothing always succeeds for a JSON object or value.
    init(from decoder: Decoder) throws {}
}

// MARK: - What the person chose

/// The choices the rules look at. Plain values, so the checks need no app types.
struct OptionChoice: Equatable {
    /// The output format as the app names it: "MP4", "MKV", "MOV", "WEBM", or an audio format.
    var format = "MP4"
    /// Keep Subtitles and Captions.
    var keepSubtitles = true
    /// Add or embed CEA-608.
    var cea608 = false
    /// Add or embed CEA-708.
    var cea708 = false
    /// Rename Video Tracks.
    var renameVideo = false
    /// Rename Audio Tracks.
    var renameAudio = false
    /// Rename Subtitle and Caption Tracks.
    var renameSubtitles = false
    /// Add AAC Companions When Needed.
    var aac = true
    /// Allow AAC Parameter Changes.
    var audioChanges = true
    /// Add ALAC Companions.
    var addALAC = false
    /// Add FLAC Companions.
    var addFLAC = false
    /// What to do when ALAC cannot hold the speakers (the effective setting: this file's own, or the global one).
    var speakerFallback = "flac-and-alac-wide"
    /// Replace Same-Format Sources.
    var overwrite = true
    /// Move Source to Trash After Export.
    var trashSource = false
    /// Save Tagged Media and Sidecars.
    var package = true
    /// Look Up Catalog Metadata.
    var lookup = true
    /// Download Catalog Artwork.
    var catalogArtwork = true
    /// Look Up Music (MusicBrainz). Ticked by default; the per-file tick is only there to turn it off, and the Settings tick
    /// is the global switch (#391, D-217, D-243, D-246).
    var musicLookup = true
    /// Generate Jellyfin Trickplay.
    var trickplay = true
}

// MARK: - The answers

/// What the rules say about one option for one file.
enum Applicability: Equatable {
    /// The option can change something for this file.
    case applies
    /// The app cannot tell; the option stays enabled. The note says why, or is empty when there is nothing worth saying.
    case unknown(String)
    /// The option cannot change anything; the text is the reason shown under it and in its tooltip.
    case doesNotApply(String)

    /// True for `.applies` and `.unknown`: the option stays enabled.
    var isEnabled: Bool {
        if case .doesNotApply = self { return false } // only the third case disables
        return true // applies and unknown both leave the option usable
    }

    /// The reason or note to show, or nil when there is none.
    var text: String? {
        switch self {
        case .applies: return nil // nothing to explain
        case .unknown(let note): return note.isEmpty ? nil : note // an empty note is silent
        case .doesNotApply(let reason): return reason // always explained
        }
    }
}

/// Every option row of the inventory (plan section 1), except the output name and the detected-tracks list, which are
/// not options. `hdr` carries the worker's operation name ("dv-from-hdr10plus", "dv-from-hdr10", "strip-dv",
/// "strip-hdr10plus").
enum RemuxOption: Equatable {
    case format, renameVideo, renameAudio, renameSubtitles, keepSubtitles, cea608, cea708, hdr(String)
    case aac, audioChanges, alac, flac, replaceSources, trashSource, package, lookup, catalogArtwork, musicLookup, trickplay
    case channels, pictureShape, speakerFallback
}

/// What a batch panel shows for one option.
struct BatchApplicability: Equatable {
    /// Whether the option stays enabled.
    var enabled: Bool
    /// The line under the option, or nil when the ordinary help is enough.
    var caption: String?
    /// The tooltip, or nil to keep the ordinary help.
    var tooltip: String?
}

/// One file as the batch panel sees it.
struct BatchFile {
    /// The name shown in a tooltip.
    var name: String
    /// True when the file follows the batch defaults (it has no options of its own).
    var usesDefaults: Bool
    /// What the worker found; nil while the file is still being inspected.
    var facts: OptionFacts?
}

// MARK: - The rules

/// The rules themselves: a namespace of pure functions (an enum with no cases cannot be created by mistake).
enum OptionRules {
    // MARK: Reason texts (one place, so the checks and the screen use the same words)

    /// Shown when a file has no audio track.
    static let noAudio = "This file has no audio track."
    /// Shown when a file has no subtitle or caption track.
    static let noSubtitleTracks = "This file has no subtitle or caption tracks."
    /// Shown when a file has no moving video and a video option was asked for.
    static let noVideoToRename = "This file has no video track to rename."
    /// Shown for trickplay when there is no moving video.
    static let noVideoForPreviews = "This file has no video to make previews from."
    /// Shown for captions when the file has no subtitles to make them from.
    static let noSubtitlesForCaptions = "This file has no subtitles to make captions from."
    /// Shown for captions when the file has no moving video to carry them.
    static let noVideoForCaptions = "Captions need a video track; this file has none."
    /// Shown for captions when Keep Subtitles and Captions is off.
    static let keepOffForCaptions = "Turn on Keep Subtitles and Captions to add CEA."
    /// Shown for subtitle names when Keep Subtitles and Captions is off.
    static let keepOffForRename = "Turn on Keep Subtitles and Captions to rename them."
    /// Said when captions are not offered in the chosen format at all.
    static let noCaptionsInFormat = "Captions are not added in this format."
    /// The note when captions already ride inside the video's picture data.
    static let embeddedNote = "This video also carries captions inside the picture data; they are kept as they are."
    /// The note when the choice rests on a bitmap subtitle that needs text recognition.
    static let bitmapNote = "Made from bitmap subtitles after text recognition; a track that needs review gets none."
    /// The note when a track has no language, so the app cannot tell whether a caption track covers it.
    static let languageNote = "Some subtitle or caption tracks do not say their language, so the app cannot tell whether captions already exist."
    /// The note when the short caption scan of an MKV did not finish.
    static let scanNote = "The caption scan did not finish; the full scan when the job runs protects existing captions."
    /// MKV: captions already inside the video.
    static let mkvEmbeddedPresent = "Embedded CEA was detected and stays with the copied video."
    /// MKV: the video or subtitles cannot take embedded captions.
    static let mkvNeedsSource = "Embedded CEA needs one compatible H.264 or HEVC video track and text subtitles."
    /// AAC: nothing to add.
    static let noAACNeeded = "No AAC copy is needed: every language already has a matching AAC track."
    /// AAC: the only copies need a change that is not allowed.
    static let noAACWithoutChange = "The only AAC copies needed would change rate, precision or speaker labels. Turn on Allow AAC Parameter Changes to make them."
    /// AAC changes: nothing would change.
    static let noAACChange = "No AAC copy for this file needs a change of rate, precision or speaker labels."
    /// ALAC: nothing to add.
    static let noALACNeeded = "No lossless track here needs an ALAC copy."
    /// FLAC: nothing to add.
    static let noFLACNeeded = "No lossless track here needs a FLAC copy."
    /// FLAC in MOV.
    static let flacNotInMOV = "Not available in MOV: MOV cannot hold FLAC."
    /// FLAC where no companion is ever made.
    static let flacNotInFormat = "FLAC copies are not made in this format."
    /// Replace Same-Format Sources: different container.
    static let replaceNeedsSameFormat = "Only applies when the new file is the same format as the original (MKV to MKV)."
    /// Replace/Trash/Package: trimmed file.
    static let trimmedReplace = "A trimmed file is always a new file; the original stays (D-156)."
    /// Package: trimmed file.
    static let trimmedPackage = "A trimmed file is saved without tags and sidecars in this version."
    /// Replace: whole copy.
    static let wholeCopyReplace = "A complete copy is always a new file."
    /// Trash: the original is already replaced.
    static let alreadyReplaced = "The original is already replaced through the Trash."
    /// Lookup: package off.
    static let lookupNeedsPackage = "Turn on Save Tagged Media and Sidecars to look up catalog metadata."
    /// Artwork: lookup off or package off.
    static let artworkNeedsLookup = "Turn on Look Up Catalog Metadata to download artwork."
    /// Music lookup: not an audio export.
    static let musicLookupOff = "MusicBrainz is unticked in Settings, Catalogs"
    /// Music lookup: OGG tagging is not built yet.
    static let musicLookupNoOGG = "Tagging OGG files is not built yet (#395), so they are not looked up."
    static let musicLookupAudioOnly = "Music lookup is for audio exports (M4A, MP3, FLAC). Videos are not searched in MusicBrainz here."
    /// The audio output formats a music lookup applies to (the same four as `MediaTypes.audioOutputs` in the app).
    static let musicFormats: Set<String> = ["M4A", "MP3", "FLAC"]
    /// Trickplay: package off or trimmed.
    static let trickplayNeedsPackage = "Turn on Save Tagged Media and Sidecars to make previews."
    /// Picture shape for MP4 and MOV.
    static let shapeMKVOnly = "MP4 and MOV keep every picture shape; this choice is for MKV only."
    /// Speaker setting with no ALAC.
    static let fallbackNeedsALAC = "Turn on Add ALAC Companions to choose this."
    /// Speaker setting with nothing to choose.
    static let noSpeakerChoice = "No lossless track here has speakers ALAC cannot hold."
    /// Channels with one channel.
    static let oneChannel = "This file holds one channel."
    /// HDR: no HDR video.
    static let noHDRVideo = "This file has no video track that can take this change."
    /// HDR: generic reason.
    static let hdrNotApplicable = "Does not apply to this file."
    /// HDR conversion cannot be combined with embedded MKV CEA.
    static let hdrWithCEA = "HDR conversion can't be combined with embedded MKV CEA yet."
    /// Batch: nothing applies and the files disagree on why.
    static let batchNone = "Does not apply to any of these files. Edit Options on a file shows why."

    /// "Every subtitle already has a CEA-608 track in its language (English)."
    static func covered(_ kind: Int, _ languages: [String]) -> String {
        let named = languages.isEmpty ? "" : " (\(languages.joined(separator: ", ")))" // the language names, when known
        return "Every subtitle already has a CEA-\(kind) track in its language\(named)." // the whole sentence
    }

    // MARK: One file

    /// Judges one option for one file with one set of choices.
    /// - Parameters:
    ///   - option: the option row.
    ///   - facts: what the worker found in the file (and whether it is trimmed).
    ///   - choice: the output format and the other choices this one can depend on.
    /// - Returns: `.applies`, `.unknown(note)` (stays enabled) or `.doesNotApply(reason)`.
    static func applicability(of option: RemuxOption, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        let caps = facts.capabilities // the worker's capability words, used by most rules
        switch option {
        case .format:
            return .applies // the format picker already offers only usable formats
        case .renameVideo:
            return facts.hasMotionVideo ? .applies : .doesNotApply(noVideoToRename) // needs a moving video
        case .renameAudio:
            return caps.contains("audio") ? .applies : .doesNotApply(noAudio) // needs an audio track
        case .renameSubtitles:
            if !caps.contains("subtitle") { return .doesNotApply(noSubtitleTracks) } // no track to name
            return choice.keepSubtitles ? .applies : .doesNotApply(keepOffForRename) // names need Keep on
        case .keepSubtitles:
            if caps.contains("subtitle") { return .applies } // there is something to keep
            // Nothing to keep; say so, and add that captions inside the video are kept with it when that is the case.
            let extra = caps.contains("embedded-cea") ? " Captions inside the video are kept with it." : ""
            return .doesNotApply(noSubtitleTracks + extra)
        case .cea608:
            return captions(kind: 608, facts: facts, choice: choice) // 608 is judged on its own
        case .cea708:
            return captions(kind: 708, facts: facts, choice: choice) // 708 is judged on its own
        case .hdr(let action):
            return hdr(action, facts: facts, choice: choice) // per operation across the video tracks
        case .aac:
            return aac(facts: facts, choice: choice) // rule 9
        case .audioChanges:
            return audioChanges(facts: facts, choice: choice) // rule 10
        case .alac:
            return lossless("alac", facts: facts, choice: choice) // rule 11
        case .flac:
            return lossless("flac", facts: facts, choice: choice) // rule 12
        case .replaceSources:
            if facts.trimmed { return .doesNotApply(trimmedReplace) } // a trim never replaces
            if facts.copiesWhole(choice.format) { return .doesNotApply(wholeCopyReplace) } // complete copies are new files
            // The job replaces only when the worker's container name is exactly the output format (plannedOutput in the app).
            return sameContainer(facts, choice) ? .applies : .doesNotApply(replaceNeedsSameFormat) // same format only
        case .trashSource:
            if facts.trimmed { return .doesNotApply(trimmedReplace) } // the original stays with a trim
            // A replacement already sends the original to the Trash, so this option adds nothing.
            let replacing = choice.overwrite && !facts.copiesWhole(choice.format) && sameContainer(facts, choice)
            return replacing ? .doesNotApply(alreadyReplaced) : .applies
        case .package:
            return facts.trimmed ? .doesNotApply(trimmedPackage) : .applies // MKVToolNix is not inspected: stays enabled
        case .lookup:
            if facts.trimmed { return .doesNotApply(trimmedPackage) } // no package, no lookup
            return choice.package ? .applies : .doesNotApply(lookupNeedsPackage) // greyed under package
        case .catalogArtwork:
            if facts.trimmed || !choice.package || !choice.lookup { return .doesNotApply(artworkNeedsLookup) } // chain
            return .applies
        case .musicLookup:
            // Only an audio output is looked up as music; a video is never searched in MusicBrainz by accident (D-246).
            if choice.format == "OGG" { return .doesNotApply(musicLookupNoOGG) } // OGG tagging is #395
            if !facts.musicBrainzOn { return .doesNotApply(musicLookupOff) } // the Settings tick is the global switch
            return OptionRules.musicFormats.contains(choice.format) ? .applies : .doesNotApply(musicLookupAudioOnly)
        case .trickplay:
            if !facts.hasMotionVideo { return .doesNotApply(noVideoForPreviews) } // needs a moving video
            // Previews are made only as part of the package (the worker builds them with the tags and sidecars).
            if facts.trimmed || !choice.package { return .doesNotApply(trickplayNeedsPackage) }
            return .applies
        case .channels:
            return facts.programmeCount > 1 ? .applies : .doesNotApply(oneChannel) // only recordings with several
        case .pictureShape:
            return choice.format == "MKV" ? .applies : .doesNotApply(shapeMKVOnly) // only MKV states a shape
        case .speakerFallback:
            return speakerChoice(facts: facts, choice: choice) // rule 22
        }
    }

    /// True when the output format is exactly the source container, which is the job's own test (`plannedOutput`). An
    /// empty container (the worker sends one for every .m4v, for example) is never the same, so nothing is replaced.
    private static func sameContainer(_ facts: OptionFacts, _ choice: OptionChoice) -> Bool {
        return !facts.container.isEmpty && facts.container == choice.format // exact match, as the job decides
    }

    // MARK: Captions (rows 6 and 7)

    /// CEA-608 or CEA-708 for one file: MP4/MOV/M4V make separate caption tracks, MKV embeds them in the video.
    private static func captions(kind: Int, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        let format = choice.format // the output format being judged
        if format == "MKV" { return mkvCaptions(facts: facts, choice: choice) } // embedded rule
        guard format == "MP4" || format == "MOV" || format == "M4V" else { return .doesNotApply(noCaptionsInFormat) } // others
        // Separate caption tracks. The plan for this kind (nil when an older worker sent none).
        let plan = kind == 608 ? facts.ceaPlans?.c608 : facts.ceaPlans?.c708
        guard facts.ceaPlans != nil, let plan else {
            // Older worker: today's rule, a subtitle the worker can make captions from.
            if !facts.capabilities.contains("cea-source") { return .doesNotApply(noSubtitlesForCaptions) } // nothing to use
            return choice.keepSubtitles ? .unknown("") : .doesNotApply(keepOffForCaptions) // cannot tell more
        }
        // Reasons in the plan's order: no subtitles, no video, Keep off, everything covered.
        if plan.sourceCount == 0 { return .doesNotApply(noSubtitlesForCaptions) } // no source subtitle at all
        if !facts.hasMotionVideo { return .doesNotApply(noVideoForCaptions) } // MP4 captions need a moving video
        if !choice.keepSubtitles { return .doesNotApply(keepOffForCaptions) } // captions come from kept subtitles
        let from = plan.from ?? [] // streams that would get a caption track
        if from.isEmpty {
            // Every source is covered (or is a track that cannot be a source).
            if let covered = plan.covered, !covered.isEmpty { return .doesNotApply(Self.covered(kind, covered)) } // named
            return .doesNotApply("No subtitle in this file can be made into CEA-\(kind) captions.") // no language to name
        }
        // Something would be made. Say what is uncertain, but stay enabled.
        let unsure = Set(plan.unsure ?? []) // streams the app cannot be sure about
        if !unsure.isEmpty && from.allSatisfy({ unsure.contains($0) }) {
            // Every candidate is a guess: a bitmap needing recognition, or a missing language.
            let allBitmap = from.allSatisfy { plan.kinds?[String($0)] == "bitmap" } // all of them need recognition
            return .unknown(allBitmap ? bitmapNote : languageNote) // pick the matching note
        }
        // Captions inside the picture data do not count as an equivalent; keep enabled with a note.
        if facts.ceaPlans?.embedded == "present" { return .unknown(embeddedNote) }
        return .applies
    }

    /// MKV: captions are written into the video; one scan decides, so there is no per-language matching.
    private static func mkvCaptions(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        let caps = facts.capabilities // capability words
        // No subtitles is said first: Keep Subtitles is itself greyed for such a file, so "turn it on" would be a dead end.
        if !caps.contains("subtitle") { return .doesNotApply(noSubtitlesForCaptions) } // says so first
        if !choice.keepSubtitles { return .doesNotApply(keepOffForCaptions) } // needs Keep on
        if !facts.hasMotionVideo { return .doesNotApply(noVideoForCaptions) } // needs a moving video
        if caps.contains("mkv-cea-source") {
            // Eligible. If the short scan failed, the full scan at run time protects existing captions.
            return caps.contains("cea-scan-unavailable") ? .unknown(scanNote) : .applies
        }
        if caps.contains("embedded-cea") { return .doesNotApply(mkvEmbeddedPresent) } // captions already inside
        return .doesNotApply(mkvNeedsSource) // video or subtitles not suitable
    }

    // MARK: HDR (row 8 and 19)

    /// One HDR operation across the file's video tracks.
    private static func hdr(_ action: String, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if facts.videoHdr.isEmpty { return .doesNotApply(noHDRVideo) } // nothing to convert
        if facts.videoHdr.contains(where: { $0.eligible.contains(action) }) {
            // Eligible. The existing clash with embedded MKV captions still applies.
            if choice.format == "MKV" && choice.keepSubtitles {
                let wantsCEA = (choice.cea608 && captions(kind: 608, facts: facts, choice: choice).isEnabled)
                    || (choice.cea708 && captions(kind: 708, facts: facts, choice: choice).isEnabled) // a chosen, offered CEA
                if wantsCEA { return .doesNotApply(hdrWithCEA) } // cannot be combined yet
            }
            return .applies
        }
        // None of the tracks can take it: the common worker reason if they agree, else a general one.
        let reasons = Set(facts.videoHdr.compactMap { $0.reasons[action] }) // the distinct reasons given
        let silent = facts.videoHdr.contains { $0.reasons[action] == nil } // a track gave no reason
        if reasons.count == 1 && !silent, let only = reasons.first { return .doesNotApply(only) } // everyone agrees
        return .doesNotApply(hdrNotApplicable)
    }

    // MARK: AAC (rows 9 and 10)

    /// Add AAC Companions When Needed: some AAC track would be made under the person's own choice of "Allow AAC
    /// Parameter Changes", which is the list the job uses (`queued_aac_companions` with `audio_changes`).
    private static func aac(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if !facts.capabilities.contains("audio") { return .doesNotApply(noAudio) } // no audio, no companion
        guard let plan = facts.aacPlan, let withChanges = plan.withChanges, let withoutChanges = plan.withoutChanges else {
            return .unknown("") // not checked
        }
        if !(choice.audioChanges ? withChanges : withoutChanges).isEmpty { return .applies } // something to add
        // Empty for this choice. If allowing changes would add a copy, say that instead of "every language is covered".
        if !choice.audioChanges && !withChanges.isEmpty { return .doesNotApply(noAACWithoutChange) }
        return .doesNotApply(plan.skipReason ?? noAACNeeded) // the worker's own reason when it gave one
    }

    /// Allow AAC Parameter Changes: the plan differs when changes are allowed.
    private static func audioChanges(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if !facts.capabilities.contains("audio") { return .doesNotApply(noAudio) } // no audio
        if !choice.aac { return .doesNotApply("Turn on Add AAC Companions to allow parameter changes.") } // needs AAC on
        guard let plan = facts.aacPlan, let with = plan.withChanges, let without = plan.withoutChanges else {
            return .unknown("") // not checked
        }
        return Set(with) != Set(without) ? .applies : .doesNotApply(noAACChange) // does allowing changes add anything?
    }

    // MARK: Lossless companions (rows 11, 12 and 22)

    /// ALAC or FLAC companions for one file in the chosen format.
    private static func lossless(_ codec: String, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if codec == "flac" {
            if choice.format == "MOV" { return .doesNotApply(flacNotInMOV) } // MOV cannot hold FLAC
            if choice.format != "MKV" && choice.format != "MP4" { return .doesNotApply(flacNotInFormat) } // no FLAC elsewhere
        }
        let none = codec == "alac" ? noALACNeeded : noFLACNeeded // the reason when nothing is added
        guard let plans = facts.companionPlans?[choice.format] else {
            // No plan for this format (older worker): fall back to the capability word.
            return facts.capabilities.contains("companion-\(codec)") ? .unknown("") : .doesNotApply(none)
        }
        let outcomes = codec == "alac" ? (plans.alac[choice.speakerFallback] ?? []) : plans.flac // the plan to read
        if outcomes.contains(where: { !$0.adds.isEmpty }) { return .applies } // a copy would be made
        // Nothing is added. Use the plan's single reason when every skipped copy gives the same one.
        let reasons = Set(outcomes.flatMap(\.skipped).filter { $0.codec == codec }.map(\.reason)) // distinct reasons
        if reasons.count == 1, let only = reasons.first { return .doesNotApply(only) } // everyone agrees
        return .doesNotApply(none)
    }

    /// When ALAC cannot hold the speakers: only meaningful when the plan differs between the settings.
    private static func speakerChoice(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if !choice.addALAC { return .doesNotApply(fallbackNeedsALAC) } // nothing to choose without ALAC
        guard let plans = facts.companionPlans?[choice.format] else { return .unknown("") } // no plan: enabled
        // A short text for what each setting adds, so the settings can be compared.
        let signatures = Set(plans.alac.values.map { outcomes in
            outcomes.map { "\($0.track):" + $0.adds.map { "\($0.codec)/\($0.layout)" }.sorted().joined(separator: ",") }
                .sorted().joined(separator: ";")
        })
        return signatures.count > 1 ? .applies : .doesNotApply(noSpeakerChoice) // do the settings differ?
    }

    // MARK: What is actually sent

    /// The choices a job is built from: a copy of `choice` with every on/off choice that does not apply switched off.
    /// The stored choice is never changed, so it comes back into force for a file (or format) where it applies.
    /// Choices are judged in order, so a choice that depends on another sees that one's effective value.
    /// HDR is not covered: the job builder already sends only operations a track is eligible for.
    static func effective(_ choice: OptionChoice, facts: OptionFacts) -> OptionChoice {
        var sent = choice // the copy that is returned
        /// Switches `value` off when `option` does not apply to this file with the choices settled so far.
        func gate(_ option: RemuxOption, _ value: WritableKeyPath<OptionChoice, Bool>) {
            if !applicability(of: option, facts: facts, choice: sent).isEnabled { sent[keyPath: value] = false } // off
        }
        gate(.renameVideo, \.renameVideo) // needs a moving video
        gate(.renameAudio, \.renameAudio) // needs audio
        gate(.keepSubtitles, \.keepSubtitles) // needs a subtitle track
        gate(.renameSubtitles, \.renameSubtitles) // needs subtitles and Keep on
        gate(.cea608, \.cea608) // judged on its own
        gate(.cea708, \.cea708) // judged on its own
        gate(.aac, \.aac) // needs audio and something to add
        gate(.audioChanges, \.audioChanges) // needs AAC and a change to make
        gate(.alac, \.addALAC) // needs a lossless track that gets a copy
        gate(.flac, \.addFLAC) // as ALAC
        gate(.replaceSources, \.overwrite) // same format, no trim
        gate(.trashSource, \.trashSource) // a new file, no trim
        gate(.package, \.package) // no trim
        gate(.lookup, \.lookup) // needs the package
        gate(.catalogArtwork, \.catalogArtwork) // needs lookup
        gate(.musicLookup, \.musicLookup) // needs an audio output
        gate(.trickplay, \.trickplay) // needs a moving video
        return sent
    }

    // MARK: Batch

    /// The files the batch panel judges: the inspected files that use the defaults. If every inspected file has its own
    /// options, all inspected files count, so the panel still means something for a file reset to the defaults. Files
    /// still being inspected are left out. Empty when nothing is inspected (then everything stays enabled).
    static func counted(_ files: [BatchFile]) -> [BatchFile] {
        let inspected = files.filter { $0.facts != nil } // files whose inspection has arrived
        let following = inspected.filter(\.usesDefaults) // those that follow the batch defaults
        return following.isEmpty ? inspected : following // fall back to all inspected files
    }

    /// Judges an option for the batch panel: every counted file is judged with the batch choice (its format included).
    static func batchApplicability(of option: RemuxOption, files: [BatchFile], choice: OptionChoice) -> BatchApplicability {
        let judged: [(name: String, applicability: Applicability)] = counted(files).compactMap { file in
            guard let facts = file.facts else { return nil } // never happens for counted files; kept for safety
            return (file.name, applicability(of: option, facts: facts, choice: choice)) // judged with the batch format
        }
        return batch(judged) // combine the answers
    }

    /// Combines one answer per file into what the batch panel shows.
    /// - Returns: enabled when at least one file applies or is unknown; "Applies to 2 of 5 files." when only some do,
    ///   with the others and their reasons in the tooltip (at most 5 names, then "and N more"); the common reason when
    ///   none apply and the files agree, else a general sentence. No files means enabled and silent.
    static func batch(_ perFile: [(name: String, applicability: Applicability)]) -> BatchApplicability {
        if perFile.isEmpty { return BatchApplicability(enabled: true, caption: nil, tooltip: nil) } // nothing inspected yet
        let total = perFile.count // how many files are judged
        let enabledFiles = perFile.filter { $0.applicability.isEnabled } // applies or cannot tell
        let blocked = perFile.filter { !$0.applicability.isEnabled } // the files it does not apply to
        if enabledFiles.isEmpty {
            // Greyed. A common reason when every file gives the same one.
            let reasons = Set(blocked.compactMap { $0.applicability.text }) // the distinct reasons
            let text = reasons.count == 1 ? reasons.first! : batchNone // one shared reason, or the general one
            return BatchApplicability(enabled: false, caption: text, tooltip: text)
        }
        if enabledFiles.count == total {
            // Applies to all. Only a note shared by every file is worth showing.
            let notes = Set(enabledFiles.compactMap { $0.applicability.text }) // distinct notes
            let silent = enabledFiles.contains { $0.applicability.text == nil } // some file has nothing to say
            let note = (notes.count == 1 && !silent) ? notes.first : nil // a shared note, if all agree
            return BatchApplicability(enabled: true, caption: note, tooltip: note)
        }
        // Applies to some: say how many and list the others with their reasons.
        let shown = blocked.prefix(5).map { "\($0.name): \($0.applicability.text ?? "")" } // up to five lines
        let more = blocked.count > 5 ? ["and \(blocked.count - 5) more"] : [] // the rest as a count
        let caption = "Applies to \(enabledFiles.count) of \(total) files." // the line under the option
        return BatchApplicability(enabled: true, caption: caption, tooltip: ([caption] + shown + more).joined(separator: "\n"))
    }
}
