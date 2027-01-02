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
    var from: [Int]? // optional because an older worker may omit it
    /// Stream number (as text, because JSON keys are text) to the reason no caption track is made from it.
    var skipped: [String: String]? // keys are text because JSON object keys are always strings
    /// Stream number to "text" or "bitmap".
    var kinds: [String: String]? // same string keys as skipped
    /// Streams in `from` that are there only because the app cannot tell (no language, or a bitmap track).
    var unsure: [Int]? // a subset of `from`
    /// Languages, as shown to people, that already have a separate caption track of this kind.
    var covered: [String]? // display names (for example "English"), not language codes

    /// How many source subtitle tracks the worker found for this caption kind (made from plus skipped).
    var sourceCount: Int { (from?.count ?? 0) + (skipped?.count ?? 0) } // computed: counts both lists, so 0 means no subtitle track exists to make captions from
}

/// The worker's `ceaPlans`: separate caption tracks for MP4 and MOV, judged for 608 and 708 apart.
struct CEAPlans: Decodable, Equatable {
    /// "present", "absent" or "unknown": captions inside the video's own picture data.
    var embedded: String? // "present", "absent" or "unknown" as text; any other value is treated as not present
    /// The CEA-608 plan.
    var c608: CEAKindPlan? // JSON key "608" (see CodingKeys); nil when the worker sent no 608 plan
    /// The CEA-708 plan.
    var c708: CEAKindPlan? // JSON key "708" (see CodingKeys); nil when the worker sent no 708 plan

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
    var withChanges: [Int]? // optional so an older worker that lacks aacPlan decodes as nil, not as an error
    /// Source stream numbers that get an AAC copy when they are not allowed. Nil means unknown.
    var withoutChanges: [Int]? // a nil here with a non-nil withChanges is treated as "not checked" by the rules
    /// The skip lines the worker wrote while planning with changes allowed (text people can read); may be absent.
    var notes: [String]? // decoded only to build skipReason; the rules never read the lines one by one

    /// The worker's reason why nothing would be added, or nil when it gave none.
    var skipReason: String? {
        guard let lines = notes, !lines.isEmpty else { return nil } // no lines, no reason
        return lines.joined(separator: " ") // one sentence per skipped track, joined
    }
}

/// The worker's `iamfPlan` (D-309): what an Eclipsa Audio (IAMF) copy of this file would be, or why none can be made.
/// Every field is optional so an older or newer worker never stops the panel from drawing.
struct IAMFPlan: Decodable, Equatable {
    /// True when some sound track of the file can be made into an IAMF copy.
    var available = false // false is also the answer for a worker that sent nothing readable
    /// The track the copy would be made from, counted from 0 as the worker counts.
    var track: Int? = nil
    /// "exact", "small loss" or "approximate": how the copy differs from the original sound.
    var kind: String? = nil
    /// The worker's plain-words statement of what the copy is (shown before anything runs).
    var statement: String? = nil
    /// The speaker layout the copy holds, for example "5.1" or "7.1.4".
    var layout: String? = nil
    /// How the sound is stored, for example "24-bit uncompressed audio" or "Opus compression".
    var coding: String? = nil
    /// A rough size of the new file in bytes.
    var estimatedBytes: Int? = nil
    /// One plain sentence per track that cannot be converted, saying why.
    var refusals: [String] = []
    /// "reference decoder" or "own read-back": how the new file will be checked.
    var checker: String? = nil

    /// True when the copy is not an exact one, so the person must agree to it first (D-082 pattern).
    var needsAgreement: Bool { available && (kind ?? "small loss") != "exact" } // an unknown kind is treated as a loss, never as exact

    private enum CodingKeys: String, CodingKey { case available, track, kind, statement, layout, coding, estimatedBytes, refusals, checker }

    init() {}

    /// Reads each field on its own; a field of an unexpected shape is read as absent.
    init(from decoder: Decoder) throws {
        let keys = try decoder.container(keyedBy: CodingKeys.self)
        available = (try? keys.decode(Bool.self, forKey: .available)) ?? false
        track = try? keys.decode(Int.self, forKey: .track)
        kind = try? keys.decode(String.self, forKey: .kind)
        statement = try? keys.decode(String.self, forKey: .statement)
        layout = try? keys.decode(String.self, forKey: .layout)
        coding = try? keys.decode(String.self, forKey: .coding)
        estimatedBytes = try? keys.decode(Int.self, forKey: .estimatedBytes)
        refusals = (try? keys.decode([String].self, forKey: .refusals)) ?? []
        checker = try? keys.decode(String.self, forKey: .checker)
    }
}

/// The names and words of the IAMF copy that the app and the checks share (D-309).
enum IAMFCopy {
    /// The worker's capability word: FFmpeg can write IAMF files.
    static let capability = "iamf-create"
    /// The worker's capability word: the reference IAMF decoder is present and passed its own report, so a copy can be checked.
    static let checkerCapability = "iamf-check"
    /// The ending of the new file's name, before ".mp4".
    static let nameSuffix = "_IAMF"
    /// The extension of the new file: it is always an MP4.
    static let fileExtension = "mp4"

    /// The name (without extension) of the IAMF copy that goes with an output called `outputName`: "Film.mkv" gives "Film_IAMF".
    static func stem(forOutput outputName: String) -> String {
        let base = (outputName as NSString).deletingPathExtension // the name without its extension
        return (base.isEmpty ? outputName : base) + nameSuffix
    }

    /// The short words for a kind in a row summary or a notice.
    static func kindWords(_ kind: String?) -> String {
        switch kind {
        case "exact": return "exact"
        case "approximate": return "speaker mix only"
        default: return "small loss" // anything else, including a missing word, is shown as a loss
        }
    }
}

/// The words of the notice shown before an IAMF copy that is not an exact one is queued. Pure functions: the checks in
/// tests/loss_notice_check.swift call them with made-up plans. The loss is stated first and the copy is made only after the
/// person has agreed (D-082 pattern).
enum IAMFNotice {
    /// The window's title.
    static let title = "Make the Eclipsa Audio (IAMF) copy?"

    /// One block per file: its name, what kind of copy it is and the worker's own statement.
    /// Input: file names with their plans (only plans that need agreement). Output: the whole message.
    static func message(_ files: [(name: String, plan: IAMFPlan)]) -> String {
        var lines: [String] = [] // one block per file
        for file in files {
            let kind = IAMFCopy.kindWords(file.plan.kind) // "small loss" or "speaker mix only"
            let layout = file.plan.layout.map { " (\($0) sound)" } ?? "" // for example " (5.1 sound)"
            lines.append("\"\(file.name)\"\(layout), \(kind): " + (file.plan.statement ?? "This copy is not an exact one."))
        }
        let several = files.count > 1 // "copy" or "copies", for the closing sentence
        lines.append(several
            ? "Each IAMF copy is a separate file beside the normal output, and the originals are not changed. None has been played on a real IAMF device."
            : "The IAMF copy is a separate file beside the normal output, and the original is not changed. It has not been played on a real IAMF device.")
        return lines.joined(separator: "\n\n")
    }

    /// The line a queued IAMF job shows in the queue list.
    static func rowLine(_ plan: IAMFPlan) -> String {
        "Eclipsa Audio (IAMF) copy · " + IAMFCopy.kindWords(plan.kind)
    }
}

/// Carries the worker’s per-video HDR summary, supported actions and blockers.
struct VideoHDRInspection: Decodable {
    // Video stream index.
    let stream: Int
    // Track number as shown to the user.
    let track: Int
    // Human-readable HDR summary of the stream.
    let summary: String
    /// Contains worker-validated operation names, while reasons describes the unavailable ones.
    let eligible: Set<String>
    // For each unavailable operation, why it cannot be done.
    let reasons: [String: String]
    // The worker's Dolby Vision record: profile, and for profile 7 the second layer (el_type). Absent from an older worker.
    let dolbyVision: DolbyVisionFacts?
    /// The picture's HDR kinds ("hdr10plus", "hdr10", "pq", "hlg", "sdr", "dolby-vision"); absent from an older worker.
    let formats: [String]?
    /// The video codec ("hevc", "av1", ...); absent from an older worker.
    let codec: String?
    /// True when the picture carries both MaxCLL and MaxFALL; absent from an older worker.
    let lightLevels: Bool?
    /// True when the video holds two views (3D, including MV-HEVC); absent from an older worker.
    let twoView: Bool?

    /// The same facts in the form the pure rules read (OptionRules.hdrPlan).
    var facts: HDRFacts { HDRFacts(eligible: eligible, reasons: reasons, track: track, dolbyVision: dolbyVision, formats: formats, codec: codec, lightLevels: lightLevels, twoView: twoView) }
}

/// What one video track says about the Dolby Vision and HDR10+ changes it can take (the app's `VideoHDRInspection`).
struct HDRFacts: Decodable, Equatable {
    /// The worker's validated operation names (for example "dv-from-hdr10plus", "strip-dv").
    var eligible: Set<String> = [] // Set (not array): the rules only ask "does it contain this operation"
    /// For each operation the track cannot take, why (for example "This video already has Dolby Vision.").
    var reasons: [String: String] = [:] // dictionary from operation name to reason; an operation missing here has no reason on file
    /// The track number as people count it (the first video is track 1). Nil from an older worker.
    var track: Int?
    /// What the worker found out about the track's Dolby Vision (its profile, and for profile 7 whether the second layer is
    /// minimal or full). Nil for an older worker or a video with no Dolby Vision.
    var dolbyVision: DolbyVisionFacts?
    /// The picture's HDR kinds as the worker names them: "hdr10plus", "hdr10", "pq", "hlg", "sdr", "dolby-vision". Nil from an older worker.
    var formats: [String]?
    /// The video codec as ffprobe names it ("hevc", "av1", "vp9"). Nil from an older worker.
    var codec: String?
    /// True when the picture carries both MaxCLL and MaxFALL. Nil from an older worker.
    var lightLevels: Bool?
    /// True when the video holds two views (3D, including MV-HEVC). Nil from an older worker.
    var twoView: Bool?

    /// The second layer of a Dolby Vision 7 video: "MEL" (minimal), "FEL" (full), or nil when it was not found out.
    var elType: String? { dolbyVision?.elType }

    /// Whether the worker says this track can take the operation; the one-switch names are read as this picture's own kind.
    func can(_ action: String) -> Bool { eligible.contains(OptionRules.operation(action, for: self)) }

    /// Why this track cannot take the operation: the worker's reason, or "not available in this build yet" for measured HDR10+ when
    /// the worker does not know it.
    func why(_ action: String) -> String? {
        reasons[OptionRules.operation(action, for: self)] ?? (action == OptionRules.addHDR10PlusAction ? OptionRules.addHDR10PlusNotYet : nil)
    }

    /// The worker's action that adds Dolby Vision to THIS picture (D-549): HDR10+ first (HDR10 is its base), then HLG, then plain
    /// HDR10 or PQ. A worker that does not send the kinds is read from what it says is possible. Nil when nothing fits.
    var addAction: String? {
        let kinds = formats ?? [] // the kinds the worker found
        if kinds.contains("hdr10plus") { return "dv-from-hdr10plus" } // HDR10+ wins over its HDR10 base
        if kinds.contains("hlg") { return "dv84-from-hlg" } // HLG gives Dolby Vision 8.4
        if kinds.contains("hdr10") || kinds.contains("pq") { // plain HDR10 gives 8.1
            // Without MaxCLL and MaxFALL the quick route is not allowed; the measured route is (D-552).
            return !eligible.contains("dv-from-hdr10") && eligible.contains("dv-from-measured") ? "dv-from-measured" : "dv-from-hdr10"
        }
        // An older worker: the first add it says is possible.
        return ["dv-from-hdr10plus", "dv84-from-hlg", "dv-from-hdr10", "dv-from-measured"].first { eligible.contains($0) }
    }
}

/// The part of the worker's Dolby Vision record that the rules read (#582, D-429).
struct DolbyVisionFacts: Decodable, Equatable {
    /// The profile number (7, 8 and so on), or nil when the worker could not tell.
    var profile: Int?
    /// "MEL" (minimal second layer), "FEL" (full second layer) or nil (not looked at, or could not be told apart).
    var elType: String?
    /// The base-layer id: 1 or 6 an HDR10 base, 2 an SDR base, 4 an HLG base. Nil when not told.
    var compatibility: Int?

    /// The worker's keys: its second-layer word is `el_type`.
    enum CodingKeys: String, CodingKey { case profile, elType = "el_type", compatibility }

    init(profile: Int? = nil, elType: String? = nil, compatibility: Int? = nil) { // used by the checks
        self.profile = profile
        self.elType = elType
        self.compatibility = compatibility
    }

    /// Reads what is there; a wrong type for either field leaves it nil rather than making the whole inspection unreadable.
    init(from decoder: Decoder) throws {
        let keys = try decoder.container(keyedBy: CodingKeys.self)
        profile = try? keys.decodeIfPresent(Int.self, forKey: .profile)
        elType = try? keys.decodeIfPresent(String.self, forKey: .elType)
        compatibility = try? keys.decodeIfPresent(Int.self, forKey: .compatibility)
    }
}

/// Holds editable HDR selections independently from the inspection that validates them.
struct HDRChoices: Equatable {
    /// Add Dolby Vision (D-549): ONE choice. The file decides which kind: 8.1 from HDR10+, 8.1 from HDR10, or 8.4 from HLG.
    var addDolbyVision = false
    /// Strip Dolby Vision.
    var removeDolbyVision = false
    /// Strip HDR10+.
    var removeHDR10Plus = false
    /// Change Dolby Vision 7 to 8.1 (#582, D-429). Off unless the person turns it on.
    var dolbyVision7To81 = false
    /// Add HDR10+ made by measuring the picture, keeping any Dolby Vision (D-552). Off unless the person turns it on.
    var addHDR10Plus = false

    /// Sets one choice the way the screen does. "Change Dolby Vision 7 to 8.1" and the other Dolby Vision choices (add, remove)
    /// cannot be combined, so turning one on turns the others off (D-429). Adding and removing HDR10+ also exclude each other.
    mutating func set(_ key: WritableKeyPath<HDRChoices, Bool>, to value: Bool) {
        self[keyPath: key] = value
        guard value else { return } // turning a choice off never changes another
        if key == \HDRChoices.dolbyVision7To81 { // the change turns the two other Dolby Vision choices off
            addDolbyVision = false
            removeDolbyVision = false
        } else if key == \HDRChoices.addDolbyVision || key == \HDRChoices.removeDolbyVision {
            dolbyVision7To81 = false // one of those two turns the change off
            if key == \HDRChoices.removeDolbyVision { addHDR10Plus = false } // removing Dolby Vision and adding HDR10+ always fail together (S3)
        } else if key == \HDRChoices.addHDR10Plus {
            removeHDR10Plus = false // adding and removing HDR10+ cannot both happen
            removeDolbyVision = false // nor can Dolby Vision be removed in the same job (S3)
        } else if key == \HDRChoices.removeHDR10Plus {
            addHDR10Plus = false
        }
    }
}

/// What the job does to one video track once the choices and the worker's verdicts are put together (#582).
struct HDRPlan: Equatable {
    /// "hdr10plus", "hdr10", "hlg" or "measured" when Dolby Vision is to be made, else nil.
    var generate: String?
    /// Remove Dolby Vision.
    var stripDolbyVision = false
    /// Remove HDR10+.
    var stripHDR10Plus = false
    /// Change Dolby Vision 7 to 8.1.
    var convertTo81 = false
    /// Add HDR10+ made by measuring the picture (D-552).
    var addHDR10Plus = false
    /// True when Add HDR10+ was asked for but is skipped because the film is Dolby Vision 7 and is not also being changed to 8.1.
    var hdr10PlusSkippedForProfile7 = false
    /// The track's full second layer (FEL) would be lost and the person must approve that for this file. A second layer that
    /// could not be identified counts as full.
    var losesFullLayer = false

    /// True when the track needs no change at all.
    var isEmpty: Bool { generate == nil && !stripDolbyVision && !stripHDR10Plus && !convertTo81 && !addHDR10Plus }
}

/// Everything the rules need to know about one inspected file. Decodes straight from a worker inspection.
struct OptionFacts: Decodable {
    /// The worker's capability words (see the file header).
    var capabilities: Set<String> = [] // Set gives O(1) membership tests; empty means an older worker or an uninspected file
    /// The source container as the worker names it (for example "MKV" or "mp4"); empty when unknown.
    var container = "" // empty string is the "unknown" value, so sameContainer never matches it
    /// Separate caption plans. Nil from an older worker.
    var ceaPlans: CEAPlans? // optional: its absence is how the rules tell an older worker from a newer one (hasNewWorkerFields)
    /// AAC plan. Nil from an older worker or when no AAC encoder was found.
    var aacPlan: AACPlan? // optional: nil makes the AAC rules answer .unknown rather than guess
    /// What an Eclipsa Audio (IAMF) copy would be (D-309). Nil from an older worker.
    var iamfPlan: IAMFPlan? // optional: nil means the option is not offered
    /// What each lossless track gets, per output format. Nil from an older worker.
    var companionPlans: [String: CompanionContainerPlans]? // keyed by output format ("MP4", "MKV"); nil for an older worker
    /// Formats macOS writes as a complete copy for this file.
    var appleCopy: [String] = [] // output format names, same spelling as OptionChoice.format
    /// Formats written as a plain copy of the tracks.
    var plainFormats: [String] = [] // output format names, same spelling as OptionChoice.format
    /// One entry per video track.
    var videoHdr: [HDRFacts] = [] // empty when the file has no video or the worker sent no HDR data
    /// How many channels a recording holds (the worker's `programmes` count).
    var programmeCount = 0 // set from the worker's programmes array in init(from:); 0 when absent
    /// True when the file is trimmed in the queue (app state, not worker data).
    var trimmed = false // set by the app after decoding, never read from JSON (it is not in CodingKeys)
    /// True unless MusicBrainz is unticked in Settings, Catalogs (app state, not worker data; D-243).
    var musicBrainzOn = true // defaults to true so a missing app setting does not block music lookup

    /// The names in a worker inspection that this struct reads.
    private enum CodingKeys: String, CodingKey {
        case capabilities, container, ceaPlans, aacPlan, iamfPlan, companionPlans, appleCopy, plainFormats, videoHdr, programmes // only the keys listed here are read from the worker's JSON; others are ignored
    }

    /// An empty fact sheet: everything unknown, no capabilities.
    init() {}

    /// Builds facts from values the caller already holds (the app's adapter in WP4, and the fixed checks).
    init(capabilities: Set<String>, container: String = "", ceaPlans: CEAPlans? = nil, aacPlan: AACPlan? = nil,
         companionPlans: [String: CompanionContainerPlans]? = nil, appleCopy: [String] = [], plainFormats: [String] = [],
         videoHdr: [HDRFacts] = [], programmeCount: Int = 0, trimmed: Bool = false, iamfPlan: IAMFPlan? = nil) {
        self.iamfPlan = iamfPlan // IAMF copy plan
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
        iamfPlan = try? keys.decode(IAMFPlan.self, forKey: .iamfPlan) // IAMF plan, nil if missing or odd
        companionPlans = try? keys.decode([String: CompanionContainerPlans].self, forKey: .companionPlans) // lossless plans
        appleCopy = (try? keys.decode([String].self, forKey: .appleCopy)) ?? [] // complete-copy formats
        plainFormats = (try? keys.decode([String].self, forKey: .plainFormats)) ?? [] // plain-copy formats
        videoHdr = (try? keys.decode([HDRFacts].self, forKey: .videoHdr)) ?? [] // HDR facts per video track
        // The programmes are objects; only how many there are matters here, so each is read as an empty shape.
        programmeCount = (try? keys.decode([IgnoredObject].self, forKey: .programmes))?.count ?? 0
    }

    /// Whether the worker sent the new caption fields, which makes a missing `motion-video` mean "no moving video".
    var hasNewWorkerFields: Bool { ceaPlans != nil } // computed property: nothing is stored, it is recomputed from ceaPlans each time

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
    var format = "MP4" // default format when the person has not chosen one
    /// Keep Subtitles and Captions.
    var keepSubtitles = true // default on: subtitles are kept unless the person turns them off
    /// Add or embed CEA-608.
    var cea608 = false // default off: captions are only added when asked for
    /// Add or embed CEA-708.
    var cea708 = false // default off, same reason as cea608
    /// Rename Video Tracks.
    var renameVideo = false // default off
    /// Rename Audio Tracks.
    var renameAudio = false // default off
    /// Rename Subtitle and Caption Tracks.
    var renameSubtitles = false // default off
    /// AAC copy (OptionText.aac).
    var aac = true // default on: AAC companions are added when needed
    /// small AAC changes (OptionText.audioChanges).
    var audioChanges = true // default on: parameter changes are allowed
    /// ALAC copy (OptionText.alac).
    var addALAC = false // default off
    /// FLAC copy (OptionText.flac).
    var addFLAC = false // default off
    /// separate IAMF copy (OptionText.iamf) (D-309): a separate file, never on unless the person ticks it.
    var iamf = false // default off
    /// IAMF sound inside the MP4 (OptionText.iamfInMovie) (D-309, #345): MP4 only, never on unless ticked.
    var iamfInMovie = false // default off
    /// What to do when ALAC cannot hold the speakers (the effective setting: this file's own, or the global one).
    var speakerFallback = "flac-and-alac-wide" // raw setting value from the app's settings; "flac-and-alac-wide" is the default fallback
    var truehdVersions = ["fullest"] // which versions of a Dolby TrueHD track get lossless copies (#812)
    /// replace the original (OptionText.replaceSources).
    var overwrite = false // default off (D-519): a same-format result gets a new name unless Settings or the file turns replacing on
    /// move the original to the Trash (OptionText.trashSource).
    var trashSource = false // default off: the Trash step is opt-in
    /// tags, artwork and library files (OptionText.package).
    var package = true // default on: tagged media and sidecars are saved
    /// catalog lookup (OptionText.lookup).
    var lookup = true // default on
    /// catalog artwork (OptionText.catalogArtwork).
    var catalogArtwork = true // default on
    /// Look Up Music (MusicBrainz). Ticked by default; the per-file tick is only there to turn it off, and the Settings tick
    /// is the global switch (#391, D-217, D-243, D-246).
    var musicLookup = true // default on; see the doc comment above for who owns the global switch
    /// Jellyfin previews (OptionText.trickplay).
    var trickplay = true // default on; only effective when the package is saved
    /// Where a batch-wide "Add Dolby Vision" reaches (HDRAddScope): "main" or "every" (the effective value for this file).
    var hdrAddScope = HDRAddScope.main // default: the main video only (D-362)
}

// MARK: - The answers

/// What the rules say about one option for one file.
enum Applicability: Equatable {
    /// The option can change something for this file.
    case applies // no payload: nothing needs saying
    /// The app cannot tell; the option stays enabled. The note says why, or is empty when there is nothing worth saying.
    case unknown(String) // the String is the note shown to the person (empty means silent)
    /// The option can change something and the worker has a plain note to show under it (D-517: a copy that only renames
    /// speaker labels, for example "Speaker labels: 5.1(side) → 5.1. Every channel is kept."). Enabled; the note is shown.
    case appliesWithNote(String) // the String is the note shown under the option
    /// The option cannot change anything; the text is the reason shown under it and in its tooltip.
    case doesNotApply(String) // the String is the reason shown under the option and in its tooltip

    /// True for `.applies`, `.appliesWithNote` and `.unknown`: the option stays enabled.
    var isEnabled: Bool {
        if case .doesNotApply = self { return false } // only the third case disables
        return true // applies and unknown both leave the option usable
    }

    /// The reason or note to show, or nil when there is none.
    var text: String? {
        switch self { // exhaustive switch: the compiler forces every case to be handled
        case .applies: return nil // nothing to explain
        case .unknown(let note): return note.isEmpty ? nil : note // an empty note is silent
        case .appliesWithNote(let note): return note.isEmpty ? nil : note // the worker's note about the change
        case .doesNotApply(let reason): return reason // always explained
        }
    }
}

/// Every option row of the inventory (plan section 1), except the output name and the detected-tracks list, which are
/// not options. `hdr` carries the worker's operation name ("dv-from-hdr10plus", "dv-from-hdr10", "strip-dv",
/// "strip-hdr10plus").
enum RemuxOption: Equatable {
    case format, renameVideo, renameAudio, renameSubtitles, keepSubtitles, cea608, cea708, hdr(String) // the first row of options; hdr carries an operation name as its associated value
    case aac, audioChanges, alac, flac, replaceSources, trashSource, package, lookup, catalogArtwork, musicLookup, trickplay // second group of rows (see the plan for the row numbers)
    case iamf // the Eclipsa Audio (IAMF) copy (D-309)
    case iamfInMovie // the IAMF sound as an extra track inside the MP4 movie (D-309, #345)
    case channels, pictureShape, speakerFallback // third group: channels, picture shape and the speaker fallback setting
    case deepPCM // what happens to uncompressed sound of 24 bits or more (D-603)
}

/// What a batch panel shows for one option.
struct BatchApplicability: Equatable {
    /// Whether the option stays enabled.
    var enabled: Bool // false greys the option out
    /// The line under the option, or nil when the ordinary help is enough.
    var caption: String? // nil means "show the ordinary help"
    /// The tooltip, or nil to keep the ordinary help.
    var tooltip: String? // nil means "keep the ordinary tooltip"
}

/// One file as the batch panel sees it.
struct BatchFile {
    /// The name shown in a tooltip.
    var name: String // file name for the tooltip list
    /// True when the file follows the batch defaults (it has no options of its own).
    var usesDefaults: Bool // true when the file has no options of its own
    /// What the worker found; nil while the file is still being inspected.
    var facts: OptionFacts? // nil until the inspection arrives; counted() ignores such files
}

// MARK: - The rules

/// The rules themselves: a namespace of pure functions (an enum with no cases cannot be created by mistake).
enum OptionRules {
    // MARK: Reason texts (one place, so the checks and the screen use the same words)

    /// Shown when a file has no audio track.
    static let noAudio = "This file has no audio track." // one reason string per rule, so the checks and the screen share the exact words
    /// Shown when a file has no subtitle or caption track.
    static let noSubtitleTracks = "This file has no subtitle or caption tracks." // reason text, see the doc comment above
    /// Shown when a file has no moving video and a video option was asked for.
    static let noVideoToRename = "This file has no video track to rename." // reason text, see the doc comment above
    /// Shown for trickplay when there is no moving video.
    static let noVideoForPreviews = "This file has no video to make previews from." // reason text, see the doc comment above
    /// Shown for captions when the file has no subtitles to make them from.
    static let noSubtitlesForCaptions = "This file has no subtitles to make captions from." // reason text, see the doc comment above
    /// Shown for captions when the file has no moving video to carry them.
    static let noVideoForCaptions = "Captions need a video track; this file has none." // reason text, see the doc comment above
    /// Shown for captions when Keep Subtitles and Captions is off.
    static let keepOffForCaptions = "Turn on Keep Subtitles and Captions to add CEA." // tells the person what to switch on, not just that it is off
    /// Shown for subtitle names when Keep Subtitles and Captions is off.
    static let keepOffForRename = "Turn on Keep Subtitles and Captions to rename them." // tells the person what to switch on, not just that it is off
    /// Said when captions are not offered in the chosen format at all.
    static let noCaptionsInFormat = "Captions are not added in this format." // reason text for formats other than MP4, MOV, M4V and MKV
    /// The note when captions already ride inside the video's picture data.
    static let embeddedNote = "This video also carries captions inside the picture data; they are kept as they are." // note text: the option stays enabled, this is information only
    /// The note when the choice rests on a bitmap subtitle that needs text recognition.
    static let bitmapNote = "Made from bitmap subtitles after text recognition; a track that needs review gets none." // note text: the option stays enabled, this is information only
    /// The note when a track has no language, so the app cannot tell whether a caption track covers it.
    static let languageNote = "Some subtitle or caption tracks do not say their language, so the app cannot tell whether captions already exist." // note text: the option stays enabled, this is information only
    /// The note when the short caption scan of an MKV did not finish.
    static let scanNote = "The caption scan did not finish; the full scan when the job runs protects existing captions." // note text: the option stays enabled, this is information only
    /// MKV: captions already inside the video.
    static let mkvEmbeddedPresent = "Embedded CEA was detected and stays with the copied video." // MKV reason: embedded captions already exist, so nothing is added
    /// MKV: the video or subtitles cannot take embedded captions.
    static let mkvNeedsSource = "Embedded CEA needs one compatible H.264 or HEVC video track and text subtitles." // MKV reason: the checks for an embeddable video and text subtitles failed
    /// AAC: nothing to add.
    static let noAACNeeded = "No AAC copy is needed: every language already has a matching AAC track." // AAC reason text
    /// AAC: the only copies need a change that is not allowed.
    static let noAACWithoutChange = "The only AAC copies needed would change rate, precision or speaker labels. Turn on \"\(OptionText.audioChanges.title)\" to make them." // AAC reason text; points at the setting that would unlock the copy
    /// AAC changes: nothing would change.
    static let noAACChange = "No AAC copy for this file needs a change of rate, precision or speaker labels." // AAC reason text
    /// IAMF: this FFmpeg cannot write IAMF files.
    static let iamfNeedsFFmpeg = "This needs an FFmpeg that can write IAMF files (FFmpeg 9.0 or newer)." // IAMF reason text
    /// IAMF: the reference decoder that checks every copy is missing or did not pass its own report.
    static let iamfNeedsChecker = "The IAMF checker is missing, so no IAMF copy can be made safely."
    /// IAMF: a trimmed file.
    static let iamfNotTrimmed = "The IAMF copy is made from the whole file, so it is not offered for a trimmed file." // IAMF reason text
    /// IAMF inside the movie: only an MP4 file can hold it.
    static let iamfInMovieNewFile = "The IAMF sound inside the movie is always saved as a new file, so the original is never replaced or moved." // reason text for the replace and trash options
    /// IAMF inside the movie: only an MP4 file can hold it.
    static let iamfInMovieMP4Only = "The IAMF sound can only go inside an MP4 file: MKV and MOV would lose it without saying so. Choose MP4, or use the separate IAMF copy."
    /// IAMF: no track can be converted and the worker gave no reason.
    static let iamfNoTrack = "No sound track in this file can be made into an IAMF copy." // IAMF reason text
    /// ALAC: nothing to add.
    static let noALACNeeded = "No lossless track here needs an ALAC copy." // lossless reason text
    /// FLAC: nothing to add.
    static let noFLACNeeded = "No lossless track here needs a FLAC copy." // lossless reason text
    /// FLAC in MOV.
    static let flacNotInMOV = "Not available in MOV: MOV cannot hold FLAC." // FLAC reason text
    /// FLAC where no companion is ever made.
    static let flacNotInFormat = "FLAC copies are not made in this format." // FLAC reason text
    /// replace the original (OptionText.replaceSources): different container.
    static let replaceNeedsSameFormat = "Only applies when the new file is the same format as the original (MKV to MKV)." // Replace reason text
    /// Replace/Trash/Package: trimmed file.
    static let trimmedReplace = "A trimmed file is always a new file; the original stays." // Replace reason text; D-156 is the decision that a trim never replaces the original
    /// Package: trimmed file.
    static let trimmedPackage = "A trimmed file is saved without tags and sidecars in this version." // Package reason text
    /// Replace: whole copy.
    static let wholeCopyReplace = "A complete copy is always a new file." // Replace reason text
    /// Trash: the original is already replaced.
    static let alreadyReplaced = "The original is already replaced through the Trash." // Trash reason text
    /// Lookup: package off.
    static let lookupNeedsPackage = "Turn on \"\(OptionText.package.title)\" to look up film and TV details." // Lookup reason text
    /// Artwork: lookup off or package off.
    static let artworkNeedsLookup = "Turn on \"\(OptionText.lookup.title)\" to download artwork." // Artwork reason text
    /// Music lookup: not an audio export.
    static let musicLookupOff = "MusicBrainz is unticked in Settings, Catalogs" // NOTE: the doc comment above says "not an audio export" but the text says the Settings tick is off; the text matches how it is used in applicability(of:)
    /// Music lookup: OGG tagging is not built yet.
    static let musicLookupNoOGG = "Tagging OGG files is not built yet, so they are not looked up." // #395 is the issue for OGG tagging
    static let musicLookupAudioOnly = "Music lookup is for audio exports (M4A, MP3, FLAC). Videos are not searched in MusicBrainz here." // NOTE: this constant has no doc comment of its own; it is the reason used when the output is a video format
    /// The audio output formats a music lookup applies to (the same three as `MediaTypes.audioOutputs` in the app).
    static let musicFormats: Set<String> = ["M4A", "MP3", "FLAC"] // Set literal: M4A, MP3 and FLAC; OGG is excluded earlier by musicLookupNoOGG
    /// Trickplay: package off or trimmed.
    static let trickplayNeedsPackage = "Turn on \"\(OptionText.package.title)\" to make previews." // Trickplay reason text
    /// Picture shape for MP4 and MOV.
    static let shapeMKVOnly = "MP4 and MOV keep every picture shape; this choice is for MKV only." // Picture shape reason text
    /// Speaker setting with no ALAC.
    static let fallbackNeedsALAC = "Turn on \"\(OptionText.alac.title)\" to choose this." // Speaker reason text
    /// Speaker setting with nothing to choose.
    static let noSpeakerChoice = "No lossless track here has speakers ALAC cannot hold." // Speaker reason text
    static let noDeepPCM = "This file has no uncompressed sound of more than 16 bits." // Large uncompressed sound reason text (D-603)
    static let deepPCMOutput = "Only MKV, MP4 and MOV outputs store large uncompressed sound as ALAC or FLAC." // reason text (D-603)
    /// Channels with one channel.
    static let oneChannel = "This file holds one channel." // Channels reason text
    /// HDR: no HDR video.
    static let noHDRVideo = "This file has no video track that can take this change." // HDR reason text
    /// HDR: generic reason.
    static let hdrNotApplicable = "Does not apply to this file." // HDR fallback reason text
    /// HDR conversion cannot be combined with embedded MKV CEA.
    static let hdrWithCEA = "HDR conversion can't be combined with embedded MKV CEA yet." // HDR reason text
    /// Batch: nothing applies and the files disagree on why.
    static let batchNone = "Does not apply to any of these files. Edit Options on a file shows why." // Batch sentence used when the files disagree about why the option is off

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
        // switch on the option row; every row has exactly one rule below
        switch option {
        case .format: // the format picker only offers usable formats, so there is nothing to judge
            return .applies // the format picker already offers only usable formats
        case .renameVideo: // video renaming needs a moving video track
            return facts.hasMotionVideo ? .applies : .doesNotApply(noVideoToRename) // needs a moving video
        case .renameAudio: // audio renaming needs an audio track
            return caps.contains("audio") ? .applies : .doesNotApply(noAudio) // needs an audio track
        case .renameSubtitles: // subtitle renaming needs a subtitle track and Keep Subtitles on
            if !caps.contains("subtitle") { return .doesNotApply(noSubtitleTracks) } // no track to name
            return choice.keepSubtitles ? .applies : .doesNotApply(keepOffForRename) // names need Keep on
        case .keepSubtitles: // Keep Subtitles needs a subtitle track
            if caps.contains("subtitle") { return .applies } // there is something to keep
            // Nothing to keep; say so, and add that captions inside the video are kept with it when that is the case.
            let extra = caps.contains("embedded-cea") ? " Captions inside the video are kept with it." : ""
            // NOTE: extra begins with a space, so the two texts join without a separator needing to be added.
            return .doesNotApply(noSubtitleTracks + extra)
        case .cea608: // judged by captions(kind:facts:choice:)
            return captions(kind: 608, facts: facts, choice: choice) // 608 is judged on its own
        case .cea708: // judged by captions(kind:facts:choice:)
            return captions(kind: 708, facts: facts, choice: choice) // 708 is judged on its own
        case .hdr(let action): // the associated value is the worker's operation name
            return hdr(action, facts: facts, choice: choice) // per operation across the video tracks
        case .aac: // AAC companions
            return aac(facts: facts, choice: choice) // rule 9
        case .audioChanges: // AAC parameter changes
            return audioChanges(facts: facts, choice: choice) // rule 10
        case .alac: // ALAC companions
            return lossless("alac", facts: facts, choice: choice) // rule 11
        case .flac: // FLAC companions
            return lossless("flac", facts: facts, choice: choice) // rule 12
        case .replaceSources: // replace the original (OptionText.replaceSources)
            if facts.trimmed { return .doesNotApply(trimmedReplace) } // a trim never replaces
            if facts.copiesWhole(choice.format) { return .doesNotApply(wholeCopyReplace) } // complete copies are new files
            if inMovieApplies(facts, choice) { return .doesNotApply(iamfInMovieNewFile) } // the IAMF sound inside the movie is a new file (D-309, D-331)
            // The job replaces only when the worker's container name is exactly the output format (plannedOutput in the app).
            return sameContainer(facts, choice) ? .applies : .doesNotApply(replaceNeedsSameFormat) // same format only
        case .trashSource: // move the original to the Trash (OptionText.trashSource)
            if facts.trimmed { return .doesNotApply(trimmedReplace) } // the original stays with a trim
            if inMovieApplies(facts, choice) { return .doesNotApply(iamfInMovieNewFile) } // the original is never moved with the IAMF sound inside the movie
            // A replacement already sends the original to the Trash, so this option adds nothing.
            let replacing = choice.overwrite && !facts.copiesWhole(choice.format) && sameContainer(facts, choice)
            return replacing ? .doesNotApply(alreadyReplaced) : .applies // Replacing already sends the original to the Trash, so the option has nothing left to do
        case .package: // tags, artwork and library files (OptionText.package)
            return facts.trimmed ? .doesNotApply(trimmedPackage) : .applies // MKVToolNix is not inspected: stays enabled
        case .lookup: // catalog lookup (OptionText.lookup)
            if facts.trimmed { return .doesNotApply(trimmedPackage) } // no package, no lookup
            return choice.package ? .applies : .doesNotApply(lookupNeedsPackage) // greyed under package
        case .catalogArtwork: // catalog artwork (OptionText.catalogArtwork)
            if facts.trimmed || !choice.package || !choice.lookup { return .doesNotApply(artworkNeedsLookup) } // chain
            return .applies // Artwork is allowed only when the whole chain above (package, lookup) is on
        case .musicLookup: // Music lookup
            // Only an audio output is looked up as music; a video is never searched in MusicBrainz by accident (D-246).
            if choice.format == "OGG" { return .doesNotApply(musicLookupNoOGG) } // OGG tagging is #395
            if !facts.musicBrainzOn { return .doesNotApply(musicLookupOff) } // the Settings tick is the global switch
            return OptionRules.musicFormats.contains(choice.format) ? .applies : .doesNotApply(musicLookupAudioOnly) // only M4A, MP3 and FLAC outputs are searched as music
        case .trickplay: // Jellyfin trickplay previews
            if !facts.hasMotionVideo { return .doesNotApply(noVideoForPreviews) } // needs a moving video
            // Previews are made only as part of the package (the worker builds them with the tags and sidecars).
            if facts.trimmed || !choice.package { return .doesNotApply(trickplayNeedsPackage) }
            return .applies // all conditions passed
        case .iamf: // Eclipsa Audio (IAMF) copy
            if !caps.contains("audio") { return .doesNotApply(noAudio) } // no sound
            if !caps.contains(IAMFCopy.capability) { return .doesNotApply(iamfNeedsFFmpeg) } // FFmpeg cannot write it
            if !caps.contains(IAMFCopy.checkerCapability) { return .doesNotApply(iamfNeedsChecker) } // no real-decoder check, no copy (D-309)
            if facts.trimmed { return .doesNotApply(iamfNotTrimmed) } // the copy is made from the whole file
            guard let plan = facts.iamfPlan else { return .doesNotApply(iamfNoTrack) } // no plan, no copy: never guessed
            // The first refusal is the most useful reason: it names the track and says why in plain words.
            return plan.available ? .applies : .doesNotApply(plan.refusals.first ?? iamfNoTrack)
        case .iamfInMovie: // the IAMF sound inside the MP4 movie: the same conditions as the separate copy, and an MP4 output
            if choice.format != "MP4" { return .doesNotApply(iamfInMovieMP4Only) } // MKV, MOV, WebM and audio outputs lose or cannot hold it
            return applicability(of: .iamf, facts: facts, choice: choice) // sound, FFmpeg, checker, whole file and a track that can be made
        case .channels: // Channels
            return facts.programmeCount > 1 ? .applies : .doesNotApply(oneChannel) // only recordings with several
        case .pictureShape: // Picture shape
            return choice.format == "MKV" ? .applies : .doesNotApply(shapeMKVOnly) // only MKV states a shape
        case .speakerFallback: // Speaker fallback
            return speakerChoice(facts: facts, choice: choice) // rule 22
        case .deepPCM: // Large uncompressed sound (D-603)
            return deepPCMChoice(facts: facts, choice: choice)
        }
    }

    /// True when "IAMF sound inside the movie" is ticked and really applies to this file (an MP4 output and a track that can be made).
    static func inMovieApplies(_ facts: OptionFacts, _ choice: OptionChoice) -> Bool {
        return choice.iamfInMovie && applicability(of: .iamfInMovie, facts: facts, choice: choice).isEnabled
    }

    /// Whether the job for this file replaces the original in its own folder: the one answer the queue row, the warning and the job
    /// all use. Never for audio, a complete copy, a trim, a re-encoded sound or the IAMF sound inside the movie (a new file only).
    static func replacesInPlace(facts: OptionFacts, choice: OptionChoice, isAudio: Bool, reencodesSound: Bool) -> Bool {
        if isAudio || facts.copiesWhole(choice.format) || facts.trimmed || reencodesSound || inMovieApplies(facts, choice) { return false }
        return choice.overwrite && sameContainer(facts, choice)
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
        // guard-let that also unwraps `plan` (shorthand `let plan`): it fails for an older worker with no plan at all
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
        // from is empty when every source subtitle is already covered or cannot be a source
        if from.isEmpty {
            // Every source is covered (or is a track that cannot be a source).
            if let covered = plan.covered, !covered.isEmpty { return .doesNotApply(Self.covered(kind, covered)) } // named
            return .doesNotApply("No subtitle in this file can be made into CEA-\(kind) captions.") // no language to name
        }
        // Something would be made. Say what is uncertain, but stay enabled.
        let unsure = Set(plan.unsure ?? []) // streams the app cannot be sure about
        // every candidate is a guess when all streams in `from` are also in `unsure`
        if !unsure.isEmpty && from.allSatisfy({ unsure.contains($0) }) {
            // Every candidate is a guess: a bitmap needing recognition, or a missing language.
            let allBitmap = from.allSatisfy { plan.kinds?[String($0)] == "bitmap" } // all of them need recognition
            return .unknown(allBitmap ? bitmapNote : languageNote) // pick the matching note
        }
        // Captions inside the picture data do not count as an equivalent; keep enabled with a note.
        if facts.ceaPlans?.embedded == "present" { return .unknown(embeddedNote) }
        return .applies // all checks passed: a caption track would be made
    }

    /// MKV: captions are written into the video; one scan decides, so there is no per-language matching.
    private static func mkvCaptions(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        let caps = facts.capabilities // capability words
        // No subtitles is said first: Keep Subtitles is itself greyed for such a file, so "turn it on" would be a dead end.
        if !caps.contains("subtitle") { return .doesNotApply(noSubtitlesForCaptions) } // says so first
        if !choice.keepSubtitles { return .doesNotApply(keepOffForCaptions) } // needs Keep on
        if !facts.hasMotionVideo { return .doesNotApply(noVideoForCaptions) } // needs a moving video
        // mkv-cea-source means the worker found one compatible H.264/HEVC video and text subtitles
        if caps.contains("mkv-cea-source") {
            // Eligible. If the short scan failed, the full scan at run time protects existing captions.
            return caps.contains("cea-scan-unavailable") ? .unknown(scanNote) : .applies
        }
        if caps.contains("embedded-cea") { return .doesNotApply(mkvEmbeddedPresent) } // captions already inside
        return .doesNotApply(mkvNeedsSource) // video or subtitles not suitable
    }

    // MARK: HDR (row 8 and 19)

    /// The name the rules use for the one "Add Dolby Vision" switch (D-549): each track decides its own kind (`HDRFacts.addAction`).
    static let addDolbyVisionAction = "dv-add"
    /// The worker's name for adding HDR10+ made by measuring the picture (D-552).
    static let addHDR10PlusAction = "add-hdr10plus"
    /// Shown for "Add HDR10+" while the worker does not offer it.
    static let addHDR10PlusNotYet = "Not available in this build yet."

    /// The worker's operation for this track: the one-switch names are turned into the kind this picture has.
    static func operation(_ action: String, for track: HDRFacts) -> String {
        action == addDolbyVisionAction ? (track.addAction ?? "dv-from-hdr10") : action // "dv-add" means this picture's own kind
    }

    /// One HDR operation across the file's video tracks.
    private static func hdr(_ action: String, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if facts.videoHdr.isEmpty { return .doesNotApply(noHDRVideo) } // nothing to convert
        // Adding Dolby Vision (or HDR10+) is judged on the MAIN video (the first video track, the one the picture comes from), so a
        // file whose main video already has Dolby Vision is never offered "add Dolby Vision" because a second,
        // plainer video track could take it. Removing a layer is judged on every track: a track that has it can lose it.
        let adds = action == addDolbyVisionAction || action == addHDR10PlusAction || action.hasPrefix("dv-from-") || action == "dv84-from-hlg" // the "add" operations
        // Under the setting "every video track" the add is judged on all of them (D-362).
        let judged = adds && choice.hdrAddScope != HDRAddScope.every ? Array(facts.videoHdr.prefix(1)) : facts.videoHdr // the tracks that decide this operation
        // the file qualifies if any one judged track can take the operation
        if judged.contains(where: { $0.eligible.contains(operation(action, for: $0)) }) {
            // Eligible. The existing clash with embedded MKV captions still applies.
            if choice.format == "MKV" && choice.keepSubtitles {
                // wantsCEA: the person ticked a caption option that is actually offered for this file
                let wantsCEA = (choice.cea608 && captions(kind: 608, facts: facts, choice: choice).isEnabled)
                    || (choice.cea708 && captions(kind: 708, facts: facts, choice: choice).isEnabled) // a chosen, offered CEA
                if wantsCEA { return .doesNotApply(hdrWithCEA) } // cannot be combined yet
            }
            // A Dolby Vision 7 film going into MP4 or MOV: a hint only, nothing is ticked for the person (D-429).
            if action == "dv-to-81" && ["MP4", "MOV", "M4V"].contains(choice.format)
                && judged.contains(where: { $0.eligible.contains(action) && $0.dolbyVision?.profile == 7 }) {
                return .unknown(dolbyVision7InMovieHint)
            }
            return .applies // no clash found: the HDR change applies
        }
        // None of the tracks can take it: the common worker reason if they agree, else a general one.
        let reasons = Set(judged.compactMap { $0.reasons[operation(action, for: $0)] }) // the distinct reasons given
        let silent = judged.contains { $0.reasons[operation(action, for: $0)] == nil } // a track gave no reason
        // The worker does not offer "Add HDR10+" yet: say so plainly instead of the general sentence.
        if action == addHDR10PlusAction && reasons.isEmpty { return .doesNotApply(addHDR10PlusNotYet) }
        if reasons.count == 1 && !silent, let only = reasons.first {
            // With several video tracks, say which one the reason is about.
            if adds && judged.count == 1 && facts.videoHdr.count > 1, let number = judged.first?.track {
                return .doesNotApply("Main video (track \(number)): \(only)")
            }
            return .doesNotApply(only) // everyone agrees
        }
        return .doesNotApply(hdrNotApplicable) // no common reason, so the general sentence is used
    }

    // MARK: AAC (rows 9 and 10)

    /// AAC copy (OptionText.aac): some AAC track would be made under the person's own choice of "Allow AAC
    /// Parameter Changes", which is the list the job uses (`queued_aac_companions` with `audio_changes`).
    private static func aac(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if !facts.capabilities.contains("audio") { return .doesNotApply(noAudio) } // no audio, no companion
        // guard-let unwraps the plan and both lists; any of them missing means the worker did not check
        guard let plan = facts.aacPlan, let withChanges = plan.withChanges, let withoutChanges = plan.withoutChanges else {
            return .unknown("") // not checked
        }
        if !(choice.audioChanges ? withChanges : withoutChanges).isEmpty { return .applies } // something to add
        // Empty for this choice. If allowing changes would add a copy, say that instead of "every language is covered".
        if !choice.audioChanges && !withChanges.isEmpty { return .doesNotApply(noAACWithoutChange) }
        return .doesNotApply(plan.skipReason ?? noAACNeeded) // the worker's own reason when it gave one
    }

    /// small AAC changes (OptionText.audioChanges): the plan differs when changes are allowed.
    private static func audioChanges(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        if !facts.capabilities.contains("audio") { return .doesNotApply(noAudio) } // no audio
        if !choice.aac { return .doesNotApply("Turn on \"\(OptionText.aac.title)\" to allow small changes.") } // needs AAC on
        // guard-let unwraps the plan and both lists (named `with` and `without`); any missing means not checked
        guard let plan = facts.aacPlan, let with = plan.withChanges, let without = plan.withoutChanges else {
            return .unknown("") // not checked
        }
        return Set(with) != Set(without) ? .applies : .doesNotApply(noAACChange) // does allowing changes add anything?
    }

    // MARK: Lossless companions (rows 11, 12 and 22)

    /// ALAC or FLAC companions for one file in the chosen format.
    private static func lossless(_ codec: String, facts: OptionFacts, choice: OptionChoice) -> Applicability {
        // only FLAC has format limits; ALAC is offered wherever companions are made
        if codec == "flac" {
            if choice.format == "MOV" { return .doesNotApply(flacNotInMOV) } // MOV cannot hold FLAC
            if choice.format != "MKV" && choice.format != "MP4" { return .doesNotApply(flacNotInFormat) } // no FLAC elsewhere
        }
        let none = codec == "alac" ? noALACNeeded : noFLACNeeded // the reason when nothing is added
        // plans for the chosen output format, or nil for an older worker
        guard let plans = facts.companionPlans?[choice.format] else {
            // No plan for this format (older worker): fall back to the capability word.
            return facts.capabilities.contains("companion-\(codec)") ? .unknown("") : .doesNotApply(none)
        }
        // the plan to read, with the ticked TrueHD versions
        let outcomes = CompanionRows.outcomes(plans, wantALAC: codec == "alac", wantFLAC: codec == "flac",
                                              fallback: choice.speakerFallback, versions: choice.truehdVersions, copies: false) ?? []
        let added = outcomes.flatMap(\.adds).filter { $0.codec == codec } // the copies of this codec that would be made
        if !added.isEmpty {
            // D-517: say in plain words what a copy changes (an older worker sends none): each distinct note once, in order.
            var notes: [String] = []
            for note in added.flatMap({ $0.changes ?? [] }) where !notes.contains(note) { notes.append(note) }
            return notes.isEmpty ? .applies : .appliesWithNote(notes.joined(separator: " ")) // enabled; the note shows
        }
        if outcomes.contains(where: { !$0.adds.isEmpty }) { return .applies } // a copy of another codec in the plan
        // Nothing is added. Use the plan's single reason when every skipped copy gives the same one.
        let reasons = Set(outcomes.flatMap(\.skipped).filter { $0.codec == codec }.map(\.reason)) // distinct reasons
        if reasons.count == 1, let only = reasons.first { return .doesNotApply(only) } // everyone agrees
        return .doesNotApply(none) // no single shared reason, so the generic one is used
    }

    /// Large uncompressed sound (D-603): meaningful when the file has uncompressed sound of more than 16 bits and the output is an MKV, MP4,
    /// M4V or MOV (the outputs that store it as ALAC or FLAC). Audio-only and WebM outputs never take it.
    private static func deepPCMChoice(facts: OptionFacts, choice: OptionChoice) -> Applicability {
        guard ["MKV", "MP4", "M4V", "MOV"].contains(choice.format) else { return .doesNotApply(deepPCMOutput) } // other outputs: nothing stored this way
        if facts.capabilities.isEmpty { return .unknown("") } // no inspection yet: stay enabled
        return facts.capabilities.contains("deep-pcm") ? .applies : .doesNotApply(noDeepPCM) // does the file have such sound?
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
        gate(.iamf, \.iamf) // needs FFmpeg's IAMF writer, a track that can be converted and a whole (untrimmed) file
        gate(.iamfInMovie, \.iamfInMovie) // the same, and an MP4 output
        gate(.replaceSources, \.overwrite) // same format, no trim
        gate(.trashSource, \.trashSource) // a new file, no trim
        gate(.package, \.package) // no trim
        gate(.lookup, \.lookup) // needs the package
        gate(.catalogArtwork, \.catalogArtwork) // needs lookup
        gate(.musicLookup, \.musicLookup) // needs an audio output
        gate(.trickplay, \.trickplay) // needs a moving video
        return sent // the copy with unusable choices switched off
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

    /// The HDR choices one video track really gets (D-362, D-113): the ONE rule used by the job, the row note and the
    /// per-track display. A tick made on the track itself always wins. Otherwise the batch-wide choices apply, except
    /// that "add Dolby Vision" reaches the main video only unless the scope is "every". Removals reach every track.
    /// The worker's own checks still decide whether a track can really take a change.
    static func resolvedHDR(fileWide: HDRChoices, perTrack: HDRChoices?, isMain: Bool, scope: String) -> HDRChoices {
        if let own = perTrack { return own } // a tick made on this track wins
        var choices = fileWide
        if !isMain && scope != HDRAddScope.every { // a later track under "main video only": no add
            choices.addDolbyVision = false
            choices.addHDR10Plus = false
        }
        return choices
    }

    /// Whether the "Add Dolby Vision to" picker is shown in the Batch Defaults panel, and whether it is enabled.
    /// Nil: no counted file has two or more video tracks (nothing to choose). Otherwise enabled when some such file has a
    /// later video track that can take either add, else greyed with the reason.
    static func addScopeOffer(files: [BatchFile]) -> BatchApplicability? {
        let multi = counted(files).compactMap(\.facts).filter { $0.videoHdr.count >= 2 } // files with a second video track
        if multi.isEmpty { return nil } // nothing to choose
        let usable = multi.contains { facts in // a later track that can take an add
            facts.videoHdr.dropFirst().contains { $0.addAction.map($0.eligible.contains) ?? false }
        }
        return usable ? BatchApplicability(enabled: true, caption: nil, tooltip: nil)
            : BatchApplicability(enabled: false, caption: noSecondVideoForDV, tooltip: noSecondVideoForDV)
    }

    /// The one rule that turns the choices and the worker's verdicts into what happens to a track (job, row text and loss row).
    /// Changing 7 to 8.1 is exclusive with adding and removing Dolby Vision: when it is chosen and possible it alone is done.
    /// `measureEveryScene` is the setting that makes plain HDR10 use the measured route; the measured route is also used when the quick
    /// one is not allowed (no MaxCLL or MaxFALL) and when HDR10+ is measured in the same job, which gives the data for free.
    static func hdrPlan(facts: HDRFacts, choices: HDRChoices, measureEveryScene: Bool = false) -> HDRPlan {
        var plan = HDRPlan()
        plan.convertTo81 = choices.dolbyVision7To81 && facts.eligible.contains("dv-to-81")
        if !plan.convertTo81 {
            // The one add switch uses the kind this picture has (D-549): "hdr10plus", "hlg" or "hdr10".
            if choices.addDolbyVision, var action = facts.addAction {
                // Plain HDR10 goes the measured way when asked, or when HDR10+ is measured in the same job (no extra cost).
                let plusToo = choices.addHDR10Plus && !choices.removeHDR10Plus && facts.eligible.contains(addHDR10PlusAction)
                if action == "dv-from-hdr10" && facts.eligible.contains("dv-from-measured") && (measureEveryScene || plusToo) {
                    action = "dv-from-measured"
                }
                if facts.eligible.contains(action) {
                    plan.generate = ["dv-from-hdr10plus": "hdr10plus", "dv84-from-hlg": "hlg", "dv-from-hdr10": "hdr10",
                                     "dv-from-measured": "measured"][action]
                }
            }
            plan.stripDolbyVision = plan.generate == nil && choices.removeDolbyVision && facts.eligible.contains("strip-dv")
        }
        plan.stripHDR10Plus = choices.removeHDR10Plus && facts.eligible.contains("strip-hdr10plus")
        // Measured HDR10+ (D-552). Not with Dolby Vision removal in the same job (the job would fail, S3), and not for a profile 7 film
        // unless it is also being changed to 8.1 (the worker refuses it otherwise, S2).
        plan.addHDR10Plus = choices.addHDR10Plus && !plan.stripHDR10Plus && !plan.stripDolbyVision
            && (facts.dolbyVision?.profile != 7 || plan.convertTo81) && facts.eligible.contains(addHDR10PlusAction)
        // Say why a requested HDR10+ add was left out for a profile 7 film (shown as a small note).
        plan.hdr10PlusSkippedForProfile7 = choices.addHDR10Plus && !plan.stripHDR10Plus && !plan.stripDolbyVision
            && facts.dolbyVision?.profile == 7 && !plan.convertTo81 && facts.eligible.contains(addHDR10PlusAction)
        // Removing Dolby Vision from a profile 7 film drops its second layer; a full (or unidentified) one is a loss.
        let fullLayerKept = plan.convertTo81 || (plan.stripDolbyVision && facts.dolbyVision?.profile == 7)
        plan.losesFullLayer = fullLayerKept && facts.elType != "MEL"
        return plan
    }

    /// The note shown when Add HDR10+ is skipped for a Dolby Vision 7 film.
    static let hdr10PlusSkippedForProfile7Note = "HDR10+ is not added to this Dolby Vision 7 film unless it is also changed to 8.1."

    /// The kind word of the "full second layer" loss row.
    static let fullLayerKind = "dolby-vision-full-layer"

    /// The loss row for one track whose full second layer would be lost. It is never cosmetic, so the setting that agrees to
    /// cosmetic details never agrees to it, and it must be approved for each file (D-113, D-082, D-429).
    static func fullLayerLoss(track: Int, converting: Bool, identified: Bool) -> LossItem {
        let what = converting ? "Changing Dolby Vision 7 to 8.1" : "Removing Dolby Vision"
        let unsure = identified ? "" : " The app could not tell whether the second layer is minimal or full, so it is treated as full."
        return LossItem(itemID: "dolby-vision-full-layer-track-\(track)", scope: "track", track: track,
                        trackLabel: "Video track \(track)", kind: fullLayerKind,
                        detail: "Dolby Vision full second layer (FEL)",
                        effect: what + " removes the full second layer, which holds extra brightness and colour detail only the "
                            + "best Dolby Vision players use. The main picture is not changed. It cannot be put back into the new file; "
                            + "your original file is not changed." + unsure,
                        severity: .playback)
    }

    /// The hint under "Change Dolby Vision 7 to 8.1" when the output is MP4 or MOV and a video track is Dolby Vision 7. Nothing is
    /// ticked for the person.
    static let dolbyVision7InMovieHint = "This film is Dolby Vision 7, which most players cannot play from an MP4 or MOV file. "
        + "Changing it to 8.1 makes a version most players and phones can play."

    /// The picker's reason when no later video track can take Dolby Vision.
    static let noSecondVideoForDV = "No second video track in these files can take Dolby Vision."

    /// Judges an option for the batch panel: every counted file is judged with the batch choice (its format included).
    static func batchApplicability(of option: RemuxOption, files: [BatchFile], choice: OptionChoice) -> BatchApplicability {
        // judged holds (file name, answer) pairs; compactMap drops entries that return nil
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
        // nothing is enabled, so the option will be greyed out
        if enabledFiles.isEmpty {
            // Greyed. A common reason when every file gives the same one.
            let reasons = Set(blocked.compactMap { $0.applicability.text }) // the distinct reasons
            let text = reasons.count == 1 ? reasons.first! : batchNone // one shared reason, or the general one
            return BatchApplicability(enabled: false, caption: text, tooltip: text) // greyed: the caption and the tooltip both carry the reason
        }
        // every counted file is enabled, so no per-file list is needed
        if enabledFiles.count == total {
            // Applies to all. Only a note shared by every file is worth showing.
            let notes = Set(enabledFiles.compactMap { $0.applicability.text }) // distinct notes
            let silent = enabledFiles.contains { $0.applicability.text == nil } // some file has nothing to say
            let note = (notes.count == 1 && !silent) ? notes.first : nil // a shared note, if all agree
            return BatchApplicability(enabled: true, caption: note, tooltip: note) // enabled; the note appears only when every file shares it
        }
        // Applies to some: say how many and list the others with their reasons.
        let shown = blocked.prefix(5).map { "\($0.name): \($0.applicability.text ?? "")" } // up to five lines
        let more = blocked.count > 5 ? ["and \(blocked.count - 5) more"] : [] // the rest as a count
        let caption = "Applies to \(enabledFiles.count) of \(total) files." // the line under the option
        return BatchApplicability(enabled: true, caption: caption, tooltip: ([caption] + shown + more).joined(separator: "\n")) // enabled for some files; the tooltip lists the first line (caption), then the blocked files
    }
}
