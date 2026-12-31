// Lossless companion copies: the setting for speakers ALAC cannot hold, and what the worker says each track gets.
// Copyright © 2026 MWBM Partners. All rights reserved.

// #219, D-109, design docs/plans/ux-design-217-219.md section 2. The worker plans every companion
// (`companionPlans` in the inspection); this file only words those plans. It never works out what can be made.
// Checked by tests/loss_notice_check.swift (built with this file by tests/test_loss_notice_p1c.py).
// How it fits: the worker (src/engine/remux_helper.py) decides which lossless companion tracks (an extra FLAC or ALAC copy of a
// lossless sound track) it can add for each output format and reports them in its inspection as `companionPlans`. These
// types decode that report (Decodable, https://developer.apple.com/documentation/foundation/jsondecoder), and `CompanionRows`
// turns it into the plain sentences shown on the file row and in Edit Options. `SpeakerFallback` is the Settings choice that
// picks which ALAC plan applies. Nothing here decides what can be made.

// Foundation supplies the decoding, string and number formatting used below (https://developer.apple.com/documentation/foundation).
import Foundation

/// One companion track the worker will add.
///
/// - Note: decoded from the worker's JSON, so the property names are the worker's field names.
struct CompanionAdd: Decodable {
    // The companion's codec name as the worker states it: "alac" or "flac".
    let codec: String
    // The speaker layout, for example "7.1(wide)".
    let layout: String
    // The title the new track will carry.
    let title: String
    // The encoder that will write it.
    let encoder: String
    /// The most the new track can take, in bytes.
    // Int64 because a lossless copy of a long film can exceed the range of a 32-bit integer.
    let upToBytes: Int64
    /// Plain-English notes on what the copy changes, such as "Speaker labels: 5.1(side) → 5.1. Every channel is kept."
    /// (D-517). Nil when an older worker sends none; empty or absent means the copy changes nothing.
    var changes: [String]? = nil
}

/// A companion that will not be made, and why.
///
/// Decoded from the worker's JSON.
struct CompanionSkip: Decodable {
    // The codec that will not be added.
    let codec: String
    // The worker's plain-English reason, shown to the user unless `isCovered` says it needs no explanation.
    let reason: String
}

/// What one lossless source track gets.
///
/// Identifiable so SwiftUI lists can use it directly.
struct CompanionOutcome: Decodable, Identifiable {
    // The track's number in the file, as the worker counts it.
    let track: Int
    // A short description of the source track (for example its codec and speakers).
    let source: String
    // The companions that will be added to it.
    let adds: [CompanionAdd]
    // The companions that will not be made.
    let skipped: [CompanionSkip]
    // SwiftUI needs a stable identity for each row: the track number.
    var id: Int { track }
}

/// The plans for one output format: ALAC under each setting for speakers it cannot hold, and FLAC alone.
///
/// Keyed by the setting for speakers ALAC cannot hold (see `SpeakerFallback`); FLAC does not depend on it.
struct CompanionContainerPlans: Decodable {
    // The ALAC plans: one list of outcomes per fallback setting value.
    let alac: [String: [CompanionOutcome]]
    // The FLAC plans, the same for every setting.
    let flac: [CompanionOutcome]
}

/// What the app reads from an inspection about companions (the same field `QueueInspection` holds).
///
/// Decoded from the worker's JSON.
struct CompanionInspectionFields: Decodable {
    // Plans per output container, keyed by container name. `Lenient` (LossNotice.swift) makes a changed or missing shape decode to nil instead of failing the whole inspection.
    let companionPlans: Lenient<[String: CompanionContainerPlans]>?
}

/// Settings, Audio: "When ALAC cannot hold the speakers". The values are the worker's own.
///
/// The stored values are the worker's own words, so the setting can be passed to the worker unchanged.
enum SpeakerFallback {
    // The UserDefaults key under which the setting is saved.
    static let key = "alacSpeakerFallback"
    // The default choice: FLAC with the same speakers plus ALAC 7.1 wide.
    static let standard = "flac-and-alac-wide"
    // Every value the worker accepts, in the order shown in Settings.
    static let all = ["flac-and-alac-wide", "flac", "alac-wide", "alac-downmix", "skip"]

    /// The words shown in Settings for a stored value.
    /// - Parameter value: one of `all`.
    /// - Returns: the menu text; an unknown value is returned as it is.
    static func title(_ value: String) -> String {
        // Choose the words by the stored value.
        switch value {
        // Both copies, the recommended default.
        case "flac-and-alac-wide": return "FLAC with the same speakers, and ALAC 7.1 wide (Recommended)"
        // FLAC only.
        case "flac": return "FLAC only"
        // ALAC at 7.1 wide only.
        case "alac-wide": return "ALAC 7.1 wide only"
        // ALAC mixed down to 5.1 only.
        case "alac-downmix": return "ALAC mixed down to 5.1"
        // No lossless copy at all.
        case "skip": return "Skip the lossless copy"
        // Anything else (for example a value from a newer version): show it unchanged.
        default: return value
        }
    }

    /// The stored setting. An unknown or missing value is the standard one.
    ///
    /// - Parameter defaults: where the setting is read from; tests pass a stand-in (UserDefaults by default).
    /// - Returns: a value from `all`, never anything else.
    static func setting(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        // Read the saved text; a missing or non-text value gives the standard.
        let stored = defaults.object(forKey: key) as? String ?? standard
        // Guard against a damaged or outdated value: only a known one is accepted.
        return all.contains(stored) ? stored : standard
    }
}

/// Settings, Audio: "Large uncompressed sound (24-bit and above)" (D-603). What a new file does with uncompressed sound (PCM) of more
/// than 16 bits: store it as ALAC (MP4, MOV) or FLAC (MKV), which hold the same sound in less space, or keep it uncompressed. A file's own
/// choice in Edit Options wins over the setting, and the setting wins over this default (D-518). The stored words are the worker's own.
enum DeepPCMChoice {
    // The UserDefaults key under which the setting is saved.
    static let key = "deepPCMStorage"
    // The default: the owner's rule (store as ALAC or FLAC).
    static let standard = "compress"
    // Every value the worker accepts, in the order shown in Settings.
    static let all = ["compress", "keep"]

    /// The words shown in Settings and Edit Options for a stored value.
    /// - Parameter value: one of `all`.
    /// - Returns: the menu text; an unknown value is returned as it is.
    static func title(_ value: String) -> String {
        // Choose the words by the stored value.
        switch value {
        // The default.
        case "compress": return "Store as ALAC or FLAC (Recommended)"
        // Leave the sound as it is.
        case "keep": return "Keep uncompressed"
        // Anything else (for example a value from a newer version): show it unchanged.
        default: return value
        }
    }

    /// The stored setting. An unknown or missing value is the standard one.
    ///
    /// - Parameter defaults: where the setting is read from; tests pass a stand-in (UserDefaults by default).
    /// - Returns: a value from `all`, never anything else.
    static func setting(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        // Read the saved text; a missing or non-text value gives the standard.
        let stored = defaults.object(forKey: key) as? String ?? standard
        // Guard against a damaged or outdated value: only a known one is accepted.
        return all.contains(stored) ? stored : standard
    }
}

/// Settings, Audio: "When surround sound is folded into fewer speakers" (#793, D-630). Whether a downmix hides the surround in the
/// remaining speakers, so a surround receiver can bring it out again, or is a plain mix. A file's own choice in Edit Options wins over the
/// setting, and the setting wins over this default (D-518). The stored words are the worker's own.
enum DownmixStyle {
    /// The UserDefaults key the setting is saved under.
    static let key = "downmixStyle"
    /// The default: the owner's rule (the surround mix).
    static let standard = "surround"
    /// Every value the worker accepts, in the order shown.
    static let all = ["surround", "plain"]

    /// The words shown for a stored value; an unknown value is returned as it is.
    static func title(_ value: String) -> String {
        switch value {
        case "surround": return "Dolby Surround / Pro Logic mix (Recommended)"
        case "plain": return "Plain mix"
        default: return value
        }
    }

    /// The stored setting. An unknown or missing value is the standard one.
    static func setting(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        let stored = defaults.object(forKey: key) as? String ?? standard
        return all.contains(stored) ? stored : standard
    }
}

/// Settings, Remuxing: "Add Dolby Vision to" (build 84, D-362). Whether a batch-wide "Add Dolby Vision" reaches the main
/// video only (the first video track, the one players show) or every video track that can take it. A tick made on one
/// track in a file's own options always wins. Missing or unknown means the main video only.
enum HDRAddScope {
    /// The UserDefaults key the setting is saved under.
    static let key = "hdrAddScope"
    /// The main video only (the default).
    static let main = "main"
    /// Every video track that can take it.
    static let every = "every"
    /// Every value the setting can have, in the order shown.
    static let all = [main, every]
    /// The words shown for a stored value.
    static func title(_ value: String) -> String {
        value == every ? "Every video track that can take it" : "The main video only (default)"
    }
    /// The stored setting; a missing or unknown value is the main video only.
    static func setting(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        let stored = defaults.object(forKey: key) as? String ?? main // missing: the default
        return all.contains(stored) ? stored : main // damaged or newer value: the default
    }
}

/// The words about companions on the file row and in Edit Options.
///
/// A case-less enum is used as a namespace: only static functions, nothing to create.
enum CompanionRows {
    /// "7.1(wide)" is read as "7.1 wide".
    ///
    /// - Parameter layout: the worker's layout name.
    /// - Returns: the layout with the brackets removed.
    static func layoutWords(_ layout: String) -> String {
        // Replace the opening bracket with a space and drop the closing one.
        layout.replacingOccurrences(of: "(", with: " ").replacingOccurrences(of: ")", with: "")
    }

    /// The words for one added track, for example "FLAC 7.1".
    /// - Parameter add: the companion to describe.
    /// - Returns: the upper-case codec name, a space, then the layout in words.
    static func addWords(_ add: CompanionAdd) -> String { "\(add.codec.uppercased()) \(layoutWords(add.layout))" }

    /// Whether a reason only says the track is covered already, so that nothing needs explaining.
    ///
    /// - Parameter reason: a reason sentence from the worker.
    /// - Returns: true for the two known "already covered" wordings, which the screen leaves out.
    static func isCovered(_ reason: String) -> Bool {
        // Matches the beginnings of the worker's two sentences; if the worker changes those words this test must change too.
        reason.hasPrefix("The file already has") || reason.hasPrefix("Another track")
    }

    /// The outcomes for the companions wanted, for one output format, merged by track. Nil without plans.
    ///
    /// - Parameters:
    ///   - plans: the plans for one output container, or nil if the worker gave none.
    ///   - wantALAC: true when the ALAC companion is switched on.
    ///   - wantFLAC: true when the FLAC companion is switched on.
    ///   - fallback: the stored speaker-fallback setting, which picks the ALAC list.
    /// - Returns: one outcome per source track (sorted by track number), or nil when there are no plans or neither companion is wanted.
    static func outcomes(_ plans: CompanionContainerPlans?, wantALAC: Bool, wantFLAC: Bool,
                         fallback: String) -> [CompanionOutcome]? {
        // No plans, or neither companion switched on: nothing to report.
        guard let plans, wantALAC || wantFLAC else { return nil }
        // The lists to merge: the ALAC list chosen by the fallback (empty if the setting has none) and/or the FLAC list.
        let lists = (wantALAC ? [plans.alac[fallback] ?? []] : []) + (wantFLAC ? [plans.flac] : [])
        // Every track number that appears in any list, once each (reduce builds an array and adds a number only if it is not there yet).
        let tracks = lists.flatMap { $0.map(\.track) }.reduce(into: [Int]()) { if !$0.contains($1) { $0.append($1) } }
        // For each track number in order, build one merged outcome (compactMap drops the tracks for which nil is returned).
        return tracks.sorted().compactMap { track in
            // This track's outcome from each list that has one.
            let mine = lists.compactMap { $0.first { $0.track == track } }
            // A track with no outcome anywhere cannot occur here, but stop safely if it does.
            guard let first = mine.first else { return nil }
            // The merged list of companions to add.
            var adds: [CompanionAdd] = []
            // Keep the first add for each codec, so a codec is not listed twice.
            for add in mine.flatMap(\.adds) where !adds.contains(where: { $0.codec == add.codec }) { adds.append(add) }
            // Put FLAC first, then the rest, so the order on screen is always FLAC then ALAC. (Swift's sort is not documented as stable; with at most two codecs the result is the same.)
            adds.sort { $0.codec == "flac" && $1.codec != "flac" }
            // The merged list of companions that are not made.
            var skipped: [CompanionSkip] = []
            // Keep a skip only if that codec is not being added for this track and is not already listed.
            for skip in mine.flatMap(\.skipped)
            // `where` filters the loop: the skip is kept only when its codec is neither being added nor already listed.
            where !adds.contains(where: { $0.codec == skip.codec }) && !skipped.contains(where: { $0.codec == skip.codec }) {
                // Add the skip to the list.
                skipped.append(skip)
            }
            // The merged outcome; the source description comes from the first list that had this track.
            return CompanionOutcome(track: track, source: first.source, adds: adds, skipped: skipped)
        }
    }

    /// "Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide", or "No lossless copy for track 2 (see Edit Options)". Nil when
    /// there is nothing to say.
    ///
    /// - Parameter outcomes: the merged outcomes from `outcomes`, or nil.
    /// - Returns: the sentence, or nil.
    static func rowLine(_ outcomes: [CompanionOutcome]?) -> String? {
        // No plans: nothing to say.
        guard let outcomes else { return nil }
        // Tracks that get at least one companion.
        let made = outcomes.filter { !$0.adds.isEmpty }
        // Tracks that get none and have a reason worth showing (not merely "already covered").
        let none = outcomes.filter { outcome in
            // The second condition: a skip whose reason is something other than "already covered".
            outcome.adds.isEmpty && outcome.skipped.contains { !isCovered($0.reason) }
        }
        // The pieces of the sentence, joined at the end.
        var parts: [String] = []
        // Some tracks get a companion.
        if !made.isEmpty {
            // "Lossless: " then, for each such track, "track N -> codecs" joined with commas; the codecs are joined with " + ".
            parts.append("Lossless: " + made.map { outcome in
                "track \(outcome.track) → " + outcome.adds.map(addWords).joined(separator: " + ")
            }.joined(separator: ", "))
        }
        // Some tracks get none.
        if !none.isEmpty {
            // The track numbers as text, comma separated.
            let numbers = none.map { String($0.track) }.joined(separator: ", ")
            // Singular or plural "track" to match how many there are.
            parts.append("No lossless copy for track\(none.count == 1 ? "" : "s") \(numbers) (see Edit Options)")
        }
        // The pieces joined with a middle dot, or nil when there are none.
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// "up to 4.1 GB" (decimal units, as the Finder shows them).
    ///
    /// - Parameter bytes: an upper bound in bytes.
    /// - Returns: gigabytes with one decimal from 1,000,000,000 bytes up, otherwise megabytes with no decimal (at least 1 MB).
    static func sizeWords(_ bytes: Int64) -> String {
        // Large: decimal gigabytes, as the Finder shows them.
        if bytes >= 1_000_000_000 { return String(format: "up to %.1f GB", Double(bytes) / 1e9) }
        // Small: decimal megabytes, never shown as 0.
        return String(format: "up to %.0f MB", max(1, Double(bytes) / 1e6))
    }

    /// The lines Edit Options shows for one track: what is added with its size, then the reason for each skipped copy.
    ///
    /// - Parameter outcome: one merged outcome.
    /// - Returns: zero or more sentences.
    static func detailLines(_ outcome: CompanionOutcome) -> [String] {
        // The sentences to return.
        var lines: [String] = []
        // The track gets companions: one sentence naming each with its size.
        if !outcome.adds.isEmpty {
            // "Track N (source) gets X (up to a) and Y (up to b)."
            lines.append("Track \(outcome.track) (\(outcome.source)) gets " + outcome.adds.map {
                "\(addWords($0)) (\(sizeWords($0.upToBytes)))"
            }.joined(separator: " and ") + ".")
            // D-517: what each copy changes, in the worker's own words (an older worker sends none).
            for add in outcome.adds {
                // One line per note, starting with the codec so it is clear which copy it is about.
                for note in add.changes ?? [] { lines.append("\(add.codec.uppercased()) copy: \(note)") }
            }
        // No companion, and at least one reason that is worth explaining.
        } else if outcome.skipped.contains(where: { !isCovered($0.reason) }) {
            // Say the track gets no lossless copy.
            lines.append("Track \(outcome.track) (\(outcome.source)) gets no lossless copy.")
        }
        // Then one line for each skipped copy whose reason is worth showing.
        for skip in outcome.skipped where !isCovered(skip.reason) {
            // The codec name in capitals and the worker's reason.
            lines.append("No \(skip.codec.uppercased()) copy: \(skip.reason)")
        }
        // Hand back the lines.
        return lines
    }

    /// "Together the copies add up to 8.0 GB." or nil when there are none.
    ///
    /// - Parameter outcomes: the merged outcomes, or nil.
    /// - Returns: the sentence, or nil when the total is zero.
    static func spaceNote(_ outcomes: [CompanionOutcome]?) -> String? {
        // Sum every added track's upper bound (the start value is typed as Int64 so the sum is too).
        let total = (outcomes ?? []).flatMap(\.adds).reduce(Int64(0)) { $0 + $1.upToBytes }
        // Nothing added: no sentence. Otherwise the total, worded like one size.
        return total == 0 ? nil : "Together the lossless copies add \(sizeWords(total))."
    }
}
