// The playing time shown on each Joining clip row and the total under the list (D-536, #699).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure arithmetic. Nothing here draws a window or reads a file: the inputs are plain numbers (the clip facts the engine's
// `--clip-facts` reports and the kept range the person typed) and the outputs are plain text, so tests/clip_lengths_check.swift can run
// every case with no window (built by tests/test_clip_lengths.py).
//
// The lengths are for DISPLAY only. A frame number is turned into time with the clip's AVERAGE frame rate, which is close enough for
// a label such as "42:10, using 41:55" but is never used to cut anything (the cut itself uses each clip's exact picture table, see TrimText.swift).

import Foundation

/// What the engine's `--clip-facts` says about one clip: its playing time and average frame rate, either of which may be unknown.
struct ClipFacts: Equatable {
    /// The clip's full length in seconds, from its header, or nil when the file did not say.
    var durationSeconds: Double?
    /// The average pictures per second (23.976 for 24000/1001), or nil when the clip has no picture or the rate is unknown.
    var frameRate: Double?
}

/// The rules, grouped in one caseless enum so no value is ever made by mistake.
enum ClipLengths {
    /// A length as clock text, rounded to the nearest whole second: "42:10", or "1:02:03" from one hour up. Negative or not-a-number gives "0:00".
    /// - Parameter seconds: the length in seconds.
    static func clock(_ seconds: Double) -> String {
        // A length that is not a sensible number shows as nothing rather than crashing the conversion below.
        let whole = seconds.isFinite ? Int(max(seconds, 0).rounded()) : 0
        // Split into hours, minutes and seconds.
        let hours = whole / 3600, minutes = whole / 60 % 60, rest = whole % 60
        // Under one hour the hours are left off.
        return hours > 0 ? String(format: "%d:%02d:%02d", hours, minutes, rest) : String(format: "%d:%02d", minutes, rest)
    }

    /// The seconds kept of a clip when the range is typed as times (the engine's rule: no start is the beginning, no end is the end).
    /// - Parameters:
    ///   - facts: the clip's facts.
    ///   - start: the typed start in seconds, or nil for the beginning.
    ///   - end: the typed end in seconds, or nil for the end of the clip.
    /// - Returns: the kept seconds, or nil when the clip's length is unknown and an end is not typed. A range that keeps nothing gives 0.
    static func keptSeconds(facts: ClipFacts, start: Double?, end: Double?) -> Double? {
        // The beginning when no start is typed; a negative start counts as the beginning.
        let from = max(start ?? 0, 0)
        // The end typed, or else the clip's own length.
        guard let to = end ?? facts.durationSeconds else { return nil }
        // The end is never taken past the clip's own length when that is known.
        let limit = facts.durationSeconds.map { min(to, $0) } ?? to
        // A range with the end before the start keeps nothing.
        return max(limit - from, 0)
    }

    /// The seconds kept of a clip when the range is typed as frame numbers (counted from 1; the end frame is included).
    /// - Parameters:
    ///   - facts: the clip's facts; the average frame rate turns frames into time, for display only.
    ///   - startFrame: the first frame kept, or nil for frame 1.
    ///   - endFrame: the last frame kept, or nil for the end of the clip.
    /// - Returns: the kept seconds, or nil when the frame rate is unknown (a frame number cannot be turned into time without it).
    static func keptSeconds(facts: ClipFacts, startFrame: Int?, endFrame: Int?) -> Double? {
        // Without a frame rate a frame number means nothing in seconds.
        guard let rate = facts.frameRate, rate > 0 else { return nil }
        // Frames before the first kept one: frame 1 is the very start.
        let before = Double(max((startFrame ?? 1) - 1, 0)) / rate
        // The end: the end of the typed frame, or the clip's own length.
        guard let to = endFrame.map({ Double(max($0, 0)) / rate }) ?? facts.durationSeconds else { return nil }
        // The end is never taken past the clip's own length when that is known.
        let limit = facts.durationSeconds.map { min(to, $0) } ?? to
        // A range with the end before the start keeps nothing.
        return max(limit - before, 0)
    }

    /// The words on a clip row. "42:10" for a whole clip; "42:10, using 41:55" when a trim keeps a different amount.
    /// - Parameters:
    ///   - facts: the clip's facts.
    ///   - kept: the seconds the trim keeps (from `keptSeconds`), or nil when no trim is typed or it cannot be worked out.
    static func rowText(facts: ClipFacts, kept: Double?) -> String {
        // The full length, when known.
        guard let full = facts.durationSeconds else {
            // Unknown length: say so, and still show what a trim keeps when that is known.
            return kept.map { "length unknown, using \(clock($0))" } ?? "length unknown"
        }
        // No trim, or one that keeps exactly the whole displayed length: the length alone.
        guard let kept, clock(kept) != clock(full) else { return clock(full) }
        // The length and what is used.
        return "\(clock(full)), using \(clock(kept))"
    }

    /// The seconds a clip contributes to the joined file: the kept part when a trim is typed, otherwise the whole clip; nil when unknown.
    static func contribution(facts: ClipFacts, kept: Double?) -> Double? { kept ?? facts.durationSeconds }

    /// The line under the list: the total playing time of the joined file. A clip whose length is unknown makes the total "at least".
    /// - Parameter contributions: for each clip (in order) the seconds it contributes (see `contribution`), or nil when unknown.
    /// - Returns: "Total: 1:23:45" for no clips known-less, "Total: at least 1:23:45 (a length is unknown)" when some are missing, or nil for an empty list.
    static func totalText(contributions: [Double?]) -> String? {
        // An empty list has no total to show.
        guard !contributions.isEmpty else { return nil }
        // The sum of what is known (a sum of exact seconds, not of rounded labels, so the total cannot drift by rounding).
        let known = contributions.compactMap { $0 }.reduce(0, +)
        // Every clip known: the plain total.
        if contributions.allSatisfy({ $0 != nil }) { return "Total: \(clock(known))" }
        // Nothing known at all.
        if contributions.allSatisfy({ $0 == nil }) { return "Total: unknown" }
        // Some known: at least that much.
        return "Total: at least \(clock(known)) (a length is unknown)"
    }
}
