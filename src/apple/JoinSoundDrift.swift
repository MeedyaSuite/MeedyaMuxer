// The Setting for how far the sound of an MP4 or MOV join may be from its pictures (D-496).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Decision D-496. Plan: docs/plans/join-audio-match.md, section 20. The worker does the work: it forecasts the drift, leaves whole
// sound packets out at the end of a clip so each sound track stays one unbroken run, and refuses a join whose forecast or finished
// file is further out than this limit. This file only holds the Setting's key, its limits, its words and the reading of what was typed or stored.
import Foundation // String, UserDefaults

/// The Setting "Largest sound drift allowed in an MP4 or MOV join" (Settings, Joining): a whole number of milliseconds the person types.
///
/// An enum with no cases is only a namespace. 0 means "off": a join whose sound cannot line up exactly is refused, as it always was.
enum JoinSoundDrift {
    /// The settings key holding the limit in whole milliseconds. A missing or unreadable value reads as the default.
    static let key = "join.mp4SoundDriftLimitMs"
    /// The limit used when nothing usable is stored or typed (milliseconds).
    static let defaultLimit = 20
    /// The highest limit that can be set (milliseconds); a join that drifts more than this is always refused. Mirrors `JOIN_DRIFT_HARD_CAP` in the worker.
    static let hardCap = 100
    /// From this many milliseconds people usually notice the sound; limits above it are marked "likely to be noticeable".
    static let noticeable = 45

    /// A stored value made usable. Input: what was stored (nil when nothing). Output: 0 to `hardCap`; the default when nothing or a negative number was stored; the cap when above it.
    static func limit(stored: Int?) -> Int {
        // Nothing stored, or a number that cannot be a limit.
        guard let stored, stored >= 0 else { return defaultLimit }
        // Above the cap: the cap.
        return min(stored, hardCap)
    }

    /// The limit now in force, read from the saved settings. It goes into every join job as `mp4SoundDriftLimitMs`.
    static var limit: Int { limit(stored: UserDefaults.standard.object(forKey: key) as? Int) }

    /// Whether text is a whole number (ASCII digits only, nothing else). Input: the text. Output: the trimmed digits, or nil.
    private static func digits(_ text: String) -> String? {
        // Spaces around the number are ignored.
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        // Only digits; empty or anything else is not a number.
        return !trimmed.isEmpty && trimmed.utf8.allSatisfy({ $0 >= 48 && $0 <= 57 }) ? trimmed : nil
    }

    /// What was typed made usable. Input: the text. Output: a whole number from 0 to `hardCap`; the default for empty or non-numeric text; the cap for a number above it.
    static func parse(_ text: String) -> Int {
        // Not a whole number: the default.
        guard let found = digits(text) else { return defaultLimit }
        // A number too large for Int is also above the cap.
        return min(Int(found) ?? hardCap, hardCap)
    }

    /// True when what was typed is above the cap and so was lowered to it. Input: the text.
    static func wasClamped(_ text: String) -> Bool {
        // A whole number whose value is above the cap (too large for Int counts as above).
        digits(text).map { (Int($0) ?? Int.max) > hardCap } ?? false
    }

    /// The line shown under the number field for the value in force. Input: the limit. Output: text.
    static func status(_ value: Int) -> String {
        // Off.
        if value == 0 { return "Off: a join whose sound cannot line up exactly is refused. Highest allowed: \(hardCap) ms." }
        // Above the point where people usually notice.
        if value > noticeable { return "\(value) ms is likely to be noticeable. Highest allowed: \(hardCap) ms." }
        // Ordinary.
        return "\(value) ms. Highest allowed: \(hardCap) ms."
    }

    /// The short plain note under the Setting.
    static let note = "How far a sound track may be from its pictures after an MP4 or MOV join, in milliseconds (0 to 100; 20 is recommended). People usually notice sound arriving from about 45 ms early, so values above that are likely to be noticeable. MKV is always exact."
    /// The longer explanation, with every term defined.
    static let noteDetail = "An MP4 or MOV file keeps each sound track as one unbroken stream. When the sound tracks of the joined clips do not end at "
        + "exactly the same moment as their pictures (for example a DTS, MP3 or PCM track beside Dolby Digital, or a clip that starts part way in), "
        + "the sound can drift a little against the pictures at each join. The app forecasts the drift before making anything, leaves out whole sound "
        + "packets at the end of a clip (never writing gaps) so the error never adds up, and measures the finished file. "
        + "A join that would drift further than this limit is refused and nothing is saved. Type 0 to keep the earlier rule: a join whose sound cannot "
        + "line up exactly is refused. The highest limit is 100 ms; a join that would drift more than that is always refused. Joining to MKV is not affected."
}
