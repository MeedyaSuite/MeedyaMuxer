// The shaded "kept part" of a clip on the trim player's position bar, and the ranges "Play the Join" plays (D-541, #702).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rules. Nothing here draws a bar or plays a picture: lengths and kept times go in as plain seconds, and fractions of the bar, words, a
// VoiceOver value and play ranges come out, so tests/kept_part_check.swift can run every case with no window (built by tests/test_kept_part.py).
//
// Colour is never the only sign of the kept part (accessibility): the band always comes with words ("Keeping 0:10 to 1:40 of 2:00") and a
// VoiceOver value spoken in full ("Keeping from 10 seconds to 1 minute 40 seconds, out of 2 minutes").
// A preview is not the finished file (D-541), so every preview range set carries a note saying so.

import Foundation

/// The kept part of one clip as the position bar shows it.
struct KeptBand: Equatable {
    /// Where the shading begins, from 0 (the start of the bar) to 1.
    let startFraction: Double
    /// Where the shading ends, from 0 to 1 (equal to the start when nothing is kept).
    let endFraction: Double
    /// True when the whole clip is kept (no shading is needed).
    let isWhole: Bool
    /// The words shown beside or under the bar.
    let words: String
    /// What VoiceOver speaks as the band's value.
    let voiceOverValue: String
}

/// One stretch of one clip to play, in seconds counted from the clip's first picture.
struct PlayRange: Equatable {
    /// The clip's position in the join, counted from 0.
    let clip: Int
    /// Where playing starts.
    let from: Double
    /// Where playing stops.
    let to: Double
    /// How long it plays.
    var length: Double { to - from }
}

/// The two stretches played around one join point: the end of the clip before it, then the start of the clip after it.
struct JoinPreview: Equatable {
    /// The join point's number, counted from 1 (the join between clip 1 and clip 2 is point 1).
    let point: Int
    /// The last seconds of the earlier clip's kept part, or nil when that clip keeps nothing.
    let before: PlayRange?
    /// The first seconds of the later clip's kept part, or nil when that clip keeps nothing.
    let after: PlayRange?
    /// True when both stretches exist, so there is something to play.
    var isPlayable: Bool { before != nil && after != nil }
}

/// A clip as the preview rules need it: its whole length and the part kept.
struct PreviewClip: Equatable {
    /// The clip's whole length in seconds.
    var length: Double
    /// Where the kept part starts in seconds, or nil for the beginning.
    var keptStart: Double?
    /// Where the kept part ends in seconds, or nil for the end of the clip.
    var keptEnd: Double?
}

/// The rules, grouped in one caseless enum so no value is made by mistake.
enum KeptPart {
    /// How many seconds of each side of a join the preview plays.
    static let previewSeconds = 5.0

    /// The note shown with every preview.
    static let previewNote = "Approximate: this is a preview of the join, not the finished file."

    /// The kept range of a clip clamped to the clip: (start, end) in seconds, with end never before start.
    /// - Parameters:
    ///   - length: the clip's length in seconds.
    ///   - start: the typed start, or nil for the beginning.
    ///   - end: the typed end, or nil for the end.
    static func clamped(length: Double, start: Double?, end: Double?) -> (start: Double, end: Double) {
        // A start below zero is the beginning, and never past the clip's end.
        let from = min(max(start ?? 0, 0), length)
        // An end beyond the clip is the clip's end; one before the start keeps nothing.
        let to = min(max(end ?? length, from), length)
        return (from, to)
    }

    /// The band for a clip.
    /// - Parameters:
    ///   - length: the clip's length in seconds; nil or not above zero gives no band (nothing to scale against).
    ///   - start: the typed start in seconds, or nil.
    ///   - end: the typed end in seconds, or nil.
    static func band(length: Double?, start: Double?, end: Double?) -> KeptBand? {
        guard let length, length.isFinite, length > 0 else { return nil }
        let range = clamped(length: length, start: start, end: end)
        let whole = range.start == 0 && range.end == length
        let full = ClipLengths.clock(length)
        // Nothing kept: the end is at or before the start.
        if range.end <= range.start {
            return KeptBand(startFraction: range.start / length, endFraction: range.start / length, isWhole: false,
                            words: "Nothing kept: the end is not after the start",
                            voiceOverValue: "Nothing kept, out of \(spoken(length)). The end is not after the start.")
        }
        // The whole clip.
        if whole {
            return KeptBand(startFraction: 0, endFraction: 1, isWhole: true, words: "Keeping the whole clip, \(full)",
                            voiceOverValue: "Keeping the whole clip, \(spoken(length))")
        }
        // A part: from the start to the end, or from/to an end of the clip.
        let words: String, voice: String
        if range.start == 0 {
            words = "Keeping the start to \(ClipLengths.clock(range.end)) of \(full)"
            voice = "Keeping from the start to \(spoken(range.end)), out of \(spoken(length))"
        } else if range.end == length {
            words = "Keeping \(ClipLengths.clock(range.start)) to the end of \(full)"
            voice = "Keeping from \(spoken(range.start)) to the end, out of \(spoken(length))"
        } else {
            words = "Keeping \(ClipLengths.clock(range.start)) to \(ClipLengths.clock(range.end)) of \(full)"
            voice = "Keeping from \(spoken(range.start)) to \(spoken(range.end)), out of \(spoken(length))"
        }
        return KeptBand(startFraction: range.start / length, endFraction: range.end / length, isWhole: false, words: words, voiceOverValue: voice)
    }

    /// A time spoken in full words: "1 hour 2 minutes 3 seconds", "10 seconds", "0 seconds". Rounded to whole seconds.
    static func spoken(_ seconds: Double) -> String {
        let whole = seconds.isFinite ? Int(max(seconds, 0).rounded()) : 0
        let hours = whole / 3600, minutes = whole / 60 % 60, rest = whole % 60
        var parts: [String] = []
        if hours > 0 { parts.append(hours == 1 ? "1 hour" : "\(hours) hours") }
        if minutes > 0 { parts.append(minutes == 1 ? "1 minute" : "\(minutes) minutes") }
        // Seconds are said when there are some, or when nothing else is said.
        if rest > 0 || parts.isEmpty { parts.append(rest == 1 ? "1 second" : "\(rest) seconds") }
        return parts.joined(separator: " ")
    }

    /// The ranges "Play the Join" plays: for every join point, the last 5 seconds of the kept part of the clip before it, then the first 5
    /// seconds of the kept part of the clip after it. A kept part shorter than 5 seconds plays whole.
    /// - Parameters:
    ///   - clips: the clips in join order, each with its length and kept part.
    ///   - seconds: how much to play on each side (5 unless changed).
    /// - Returns: one entry per join point (one fewer than the clips); empty for fewer than two clips.
    static func joinPreviews(clips: [PreviewClip], seconds: Double = previewSeconds) -> [JoinPreview] {
        guard clips.count >= 2 else { return [] }
        // The kept part of each clip, or nil when it keeps nothing.
        let kept: [(start: Double, end: Double)?] = clips.map { clip in
            guard clip.length.isFinite, clip.length > 0 else { return nil }
            let range = clamped(length: clip.length, start: clip.keptStart, end: clip.keptEnd)
            return range.end > range.start ? range : nil
        }
        return (1..<clips.count).map { point in
            // The last stretch of the earlier clip.
            let before = kept[point - 1].map { PlayRange(clip: point - 1, from: max($0.start, $0.end - seconds), to: $0.end) }
            // The first stretch of the later clip.
            let after = kept[point].map { PlayRange(clip: point, from: $0.start, to: min($0.end, $0.start + seconds)) }
            return JoinPreview(point: point, before: before, after: after)
        }
    }

    /// The words on the "Play the Join" button for a join point. Input: the point's number and how many there are. Output: text.
    static func previewTitle(point: Int, of count: Int) -> String { count <= 1 ? "Play the Join" : "Play Join \(point) of \(count)" }
}
