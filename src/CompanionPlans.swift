// Lossless companion copies: the setting for speakers ALAC cannot hold, and what the worker says each track gets.
// Copyright © 2026 MWBM Partners. All rights reserved.

// #219, D-109, design docs/plans/ux-design-217-219.md section 2. The worker plans every companion
// (`companionPlans` in the inspection); this file only words those plans. It never works out what can be made.
// Checked by tests/loss_notice_check.swift (built with this file by tests/test_loss_notice_p1c.py).

import Foundation

/// One companion track the worker will add.
struct CompanionAdd: Decodable {
    let codec: String
    let layout: String
    let title: String
    let encoder: String
    /// The most the new track can take, in bytes.
    let upToBytes: Int64
}

/// A companion that will not be made, and why.
struct CompanionSkip: Decodable {
    let codec: String
    let reason: String
}

/// What one lossless source track gets.
struct CompanionOutcome: Decodable, Identifiable {
    let track: Int
    let source: String
    let adds: [CompanionAdd]
    let skipped: [CompanionSkip]
    var id: Int { track }
}

/// The plans for one output format: ALAC under each setting for speakers it cannot hold, and FLAC alone.
struct CompanionContainerPlans: Decodable {
    let alac: [String: [CompanionOutcome]]
    let flac: [CompanionOutcome]
}

/// What the app reads from an inspection about companions (the same field `QueueInspection` holds).
struct CompanionInspectionFields: Decodable {
    let companionPlans: Lenient<[String: CompanionContainerPlans]>?
}

/// Settings, Audio: "When ALAC cannot hold the speakers". The values are the worker's own.
enum SpeakerFallback {
    static let key = "alacSpeakerFallback"
    static let standard = "flac-and-alac-wide"
    static let all = ["flac-and-alac-wide", "flac", "alac-wide", "alac-downmix", "skip"]

    static func title(_ value: String) -> String {
        switch value {
        case "flac-and-alac-wide": return "FLAC with the same speakers, and ALAC 7.1 wide (Recommended)"
        case "flac": return "FLAC only"
        case "alac-wide": return "ALAC 7.1 wide only"
        case "alac-downmix": return "ALAC mixed down to 5.1"
        case "skip": return "Skip the lossless copy"
        default: return value
        }
    }

    /// The stored setting. An unknown or missing value is the standard one.
    static func setting(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        let stored = defaults.object(forKey: key) as? String ?? standard
        return all.contains(stored) ? stored : standard
    }
}

/// The words about companions on the file row and in Edit Options.
enum CompanionRows {
    /// "7.1(wide)" is read as "7.1 wide".
    static func layoutWords(_ layout: String) -> String {
        layout.replacingOccurrences(of: "(", with: " ").replacingOccurrences(of: ")", with: "")
    }

    static func addWords(_ add: CompanionAdd) -> String { "\(add.codec.uppercased()) \(layoutWords(add.layout))" }

    /// Whether a reason only says the track is covered already, so that nothing needs explaining.
    static func isCovered(_ reason: String) -> Bool {
        reason.hasPrefix("The file already has") || reason.hasPrefix("Another track")
    }

    /// The outcomes for the companions wanted, for one output format, merged by track. Nil without plans.
    static func outcomes(_ plans: CompanionContainerPlans?, wantALAC: Bool, wantFLAC: Bool,
                         fallback: String) -> [CompanionOutcome]? {
        guard let plans, wantALAC || wantFLAC else { return nil }
        let lists = (wantALAC ? [plans.alac[fallback] ?? []] : []) + (wantFLAC ? [plans.flac] : [])
        let tracks = lists.flatMap { $0.map(\.track) }.reduce(into: [Int]()) { if !$0.contains($1) { $0.append($1) } }
        return tracks.sorted().compactMap { track in
            let mine = lists.compactMap { $0.first { $0.track == track } }
            guard let first = mine.first else { return nil }
            var adds: [CompanionAdd] = []
            for add in mine.flatMap(\.adds) where !adds.contains(where: { $0.codec == add.codec }) { adds.append(add) }
            adds.sort { $0.codec == "flac" && $1.codec != "flac" }
            var skipped: [CompanionSkip] = []
            for skip in mine.flatMap(\.skipped)
            where !adds.contains(where: { $0.codec == skip.codec }) && !skipped.contains(where: { $0.codec == skip.codec }) {
                skipped.append(skip)
            }
            return CompanionOutcome(track: track, source: first.source, adds: adds, skipped: skipped)
        }
    }

    /// "Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide", or "No lossless copy for track 2 (see Edit Options)". Nil when
    /// there is nothing to say.
    static func rowLine(_ outcomes: [CompanionOutcome]?) -> String? {
        guard let outcomes else { return nil }
        let made = outcomes.filter { !$0.adds.isEmpty }
        let none = outcomes.filter { outcome in
            outcome.adds.isEmpty && outcome.skipped.contains { !isCovered($0.reason) }
        }
        var parts: [String] = []
        if !made.isEmpty {
            parts.append("Lossless: " + made.map { outcome in
                "track \(outcome.track) → " + outcome.adds.map(addWords).joined(separator: " + ")
            }.joined(separator: ", "))
        }
        if !none.isEmpty {
            let numbers = none.map { String($0.track) }.joined(separator: ", ")
            parts.append("No lossless copy for track\(none.count == 1 ? "" : "s") \(numbers) (see Edit Options)")
        }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// "up to 4.1 GB" (decimal units, as the Finder shows them).
    static func sizeWords(_ bytes: Int64) -> String {
        if bytes >= 1_000_000_000 { return String(format: "up to %.1f GB", Double(bytes) / 1e9) }
        return String(format: "up to %.0f MB", max(1, Double(bytes) / 1e6))
    }

    /// The lines Edit Options shows for one track: what is added with its size, then the reason for each skipped copy.
    static func detailLines(_ outcome: CompanionOutcome) -> [String] {
        var lines: [String] = []
        if !outcome.adds.isEmpty {
            lines.append("Track \(outcome.track) (\(outcome.source)) gets " + outcome.adds.map {
                "\(addWords($0)) (\(sizeWords($0.upToBytes)))"
            }.joined(separator: " and ") + ".")
        } else if outcome.skipped.contains(where: { !isCovered($0.reason) }) {
            lines.append("Track \(outcome.track) (\(outcome.source)) gets no lossless copy.")
        }
        for skip in outcome.skipped where !isCovered(skip.reason) {
            lines.append("No \(skip.codec.uppercased()) copy: \(skip.reason)")
        }
        return lines
    }

    /// "Together the copies add up to 8.0 GB." or nil when there are none.
    static func spaceNote(_ outcomes: [CompanionOutcome]?) -> String? {
        let total = (outcomes ?? []).flatMap(\.adds).reduce(Int64(0)) { $0 + $1.upToBytes }
        return total == 0 ? nil : "Together the lossless copies add \(sizeWords(total))."
    }
}
