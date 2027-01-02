// Reads the worker's answer about one file (its tracks, blockers and options).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The worker's answer about hiding the black bars for the whole film: `ok`, or the plain reason it cannot be done.
struct HideBarsInfo: Decodable {
    // True when a crop may be written into the new file.
    let ok: Bool
    // The plain-English reason when it cannot (absent when ok).
    let reason: String?
    // The video track the change is about, as people count it (the first video is track 1); absent from an older worker.
    let track: Int?
}

/// Decodes the worker’s safe options and blockers for a source file.
struct QueueInspection: Decodable {
    // Capability words from the worker, such as "companion-flac" or "tool-dovi_tool".
    let capabilities: Set<String>
    // For each output format: a map from "keep"/"omit" subtitles to the reason that format is blocked (absent when it works).
    let formatErrors: [String: [String: String]]
    // Source container name.
    let container: String
    // Plain-English track descriptions.
    let tracks: [String]
    // Groups of lossless tracks eligible as ALAC donors.
    let alacSourceGroups: [ALACSourceGroup]?
    // Per-video HDR inspection.
    let videoHdr: [VideoHDRInspection]
    /// Sound tracks that can be re-encoded (#512). Absent from an older worker.
    let audioReencode: Lenient<[ReencodeTrack]>?
    /// What each audio output would not carry over.
    let leftOut: [String: [String]]?
    /// Formats that macOS writes as a complete copy, for files with Apple spatial audio.
    let appleCopy: [String]?
    /// The "Web optimised" badge for an MP4, M4A, M4V or MOV file (read-only). Nil for other files and for an older worker.
    let webOptimised: Lenient<WebOptimisedBadge>?
    /// What "Hide the black bars for the whole film" would do for this file (D-465): present only while the Setting is on and the
    /// file has video. Absent from an older worker.
    let hideBars: Lenient<HideBarsInfo>?
    /// What "Add Dolby Vision picture-area data (Level 5)" would do for this file (D-466): present only while the Setting is on and the file
    /// has video. Same shape as `hideBars`. Absent from an older worker.
    let dvLevel5: Lenient<HideBarsInfo>?
    /// What "Add picture-shape flags (AFD)" would do for this file (D-467): present only while the Setting is on and the file has video.
    /// Same shape as `hideBars`. Absent from an older worker.
    let afd: Lenient<HideBarsInfo>?

    /// Formats written as a plain copy of the tracks.
    let plainFormats: [String]?
    /// Why a format takes no track options.
    let copyNote: String?
    /// For each format, the recording or Matroska details it would not keep.
    let detailLoss: [String: [String]]?
    /// The same details as items with a value, an effect and a severity (D-113). Absent from an older worker.
    let lossItems: Lenient<[String: [LossItem]]>?
    /// What each lossless track gets as a companion, per output format (D-109). Absent from an older worker.
    let companionPlans: Lenient<[String: CompanionContainerPlans]>?
    /// The channels of a recording that holds several, each saved as its own file. Empty or absent for other files.
    let programmes: [ProgrammeChoice]?
    /// The picture shapes of a recording that changes shape, with where each is shown. Empty or absent otherwise.
    let pictureShapes: [ShapeChoice]?
    /// What the worker says about the file's 3D and about each Stereoscopic choice per format (#447). Absent from an older worker.
    let stereo: Lenient<StereoInfo>?
    /// The same inspection read for the option rules (OptionRules, #388). Not part of the worker's JSON: the app fills it
    /// in right after decoding, so it is nil only for an inspection built some other way.
    var facts: OptionFacts? = nil
    /// The Eclipsa Audio (IAMF) settings the worker was started with for this inspection. They decide what the plan says (exact or
    /// a loss), so a plan made under other settings is not trusted at queue time (#502). Nil for a record made without them.
    var iamfSettings: [String: String]? = nil

    /// What the option rules need to know about this file, with whether the file is trimmed in the queue (app state).
    func optionFacts(trimmed: Bool) -> OptionFacts {
        // When the second decoding failed, fall back to the few fields the app already holds.
        // Use the second decoding if it worked, else a minimal set from fields already held.
        var found = facts ?? OptionFacts(capabilities: capabilities, container: container)
        // Trim state is app state, not worker data.
        found.trimmed = trimmed // the trim is not in the worker's data
        // The MusicBrainz tick is a setting, not worker data.
        found.musicBrainzOn = CatalogChoices.musicBrainzOn(in: UserDefaults.standard) // the Settings tick, not worker data
        // The facts the option rules need.
        return found
    }

    /// The details this file would not keep in a format. An older worker gives plain names, read as items.
    func lossItems(for format: String) -> [LossItem] {
        // Prefer the full items, falling back to the older plain names.
        LossNotice.items(for: format, lossItems: lossItems?.value, detailLoss: detailLoss)
    }

    /// What the lossless companions of this file come to with these options, or nil when the worker gave no plan.
    func companionOutcomes(for options: QueueOptions) -> [CompanionOutcome]? {
        // MOV never gets a FLAC copy, but a file asked for one still shows the plan's reason, not "not available".
        // FLAC wanted if it is ticked and possible, or if MOV was asked for it (MOV shows the plan's reason instead).
        let wantFLAC = options.losslessCodecs(for: capabilities).contains("flac")
            || (options.format == "MOV" && options.addFLAC && capabilities.contains("companion-flac"))
        // ALAC wanted if ticked and the worker allows it.
        let wantALAC = options.losslessCodecs(for: capabilities).contains("alac")
        // Build the rows from the plan for this format.
        return CompanionRows.outcomes(companionPlans?.value?[options.format], wantALAC: wantALAC, wantFLAC: wantFLAC,
                                      fallback: options.effectiveSpeakerFallback, versions: options.effectiveTrueHDVersions)
    }

    /// The TrueHD versions ("5.1", "stereo") the lossless copies switched on could be made from, for the chosen format.
    func truehdVersionsOffered(for options: QueueOptions) -> [String] {
        let outcomes = CompanionRows.outcomes(companionPlans?.value?[options.format],
                                              wantALAC: options.losslessCodecs(for: capabilities).contains("alac"),
                                              wantFLAC: options.losslessCodecs(for: capabilities).contains("flac"),
                                              fallback: options.effectiveSpeakerFallback, versions: TrueHDVersions.names)
        let found = Set((outcomes ?? []).flatMap(\.adds).compactMap(\.version))
        return TrueHDVersions.names.filter(found.contains)
    }

    /// True when this format is written as a complete copy of the tracks (an Apple spatial-audio copy or a plain copy), so no track options apply.
    func copiesWhole(_ format: String) -> Bool {
        // Either list containing the format means a whole copy; a missing list counts as no.
        (appleCopy?.contains(format) ?? false) || (plainFormats?.contains(format) ?? false)
    }

    /// The output formats this file can have with these subtitle choices.
    func formats(for options: QueueOptions) -> [String] {
        // Keep formats the worker listed and that have no blocker with the current subtitle choice.
        MediaTypes.outputs.filter { format in
            // Copy of the options (value type)...
            var choice = options
            // ...tested as if this format were chosen.
            choice.format = format
            // Formats missing from formatErrors are unavailable.
            return formatErrors[format] != nil && blocker(for: choice) == nil
        }
    }

    /// Return the current container blocker, allowing subtitle retention to change eligibility.
    func blocker(for options: QueueOptions) -> String? {
        // Look up the reason by format, then by whether subtitles are kept ("keep") or omitted ("omit"); nil means no blocker.
        formatErrors[options.format]?[options.includeSubtitles ? "keep" : "omit"]
    }
}
