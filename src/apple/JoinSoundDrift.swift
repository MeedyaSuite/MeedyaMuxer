// The Settings for how far the sound of an MP4 or MOV join may be from its pictures (D-496), and what to do when it would be further (D-497).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Decisions D-496 and D-497. Plan: docs/plans/join-audio-match.md, section 20. The worker does the work: it forecasts the drift, leaves whole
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
    /// The most early sound (before its picture) any join may have, in milliseconds, whatever the limit or any agreement; people notice early sound sooner than late sound (D-497). Mirrors `EARLY_CAP_MS` in the engine.
    static let earlyCap = 60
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

    /// The text a person is typing, kept exactly as typed while they type (nothing is replaced on a keystroke, so an emptied field stays empty,
    /// typing 5 gives 5, and "12.5" or "-5" are never quietly turned into other numbers). Input: the text. Output: the same text, at most 8 characters.
    static func typing(_ text: String) -> String { String(text.prefix(8)) }

    /// Whether a number is saved while it is still being typed. It is not: a whole number is saved only on Return, on leaving the field and when
    /// Settings closes, so "12" is never saved on the way to a "12.5" that is then refused.
    static let savesWhileTyping = false

    /// What a typed text is worth as a limit.
    enum Entry: Equatable {
        /// Nothing typed (or only spaces).
        case empty
        /// A whole number, already lowered to `hardCap` when above it.
        case value(Int)
        /// Anything else: a fraction, a minus sign, letters. Not a whole number of milliseconds.
        case notWhole
    }

    /// Reads what was typed. Input: the text. Output: `Entry`.
    static func entry(_ text: String) -> Entry {
        // Nothing but spaces.
        if text.trimmingCharacters(in: .whitespaces).isEmpty { return .empty }
        // Digits only: a whole number (too large for Int counts as above the cap).
        if let found = digits(text) { return .value(min(Int(found) ?? hardCap, hardCap)) }
        // Not a whole number of milliseconds.
        return .notWhole
    }

    /// The words under the field while what is typed is not a whole number.
    static let wholeOnlyNote = "Whole milliseconds only, 0 to \(hardCap)"

    /// What is saved and shown when the person finishes typing (presses Return, leaves the field, or closes Settings). Input: the text as typed and
    /// the limit saved so far. Output: the limit (a whole number as typed, lowered to the cap; empty reads as the default; anything that is not a
    /// whole number keeps the saved limit), the text to show for it, and whether the text was refused as not a whole number.
    static func commit(_ text: String, previous: Int = defaultLimit) -> (limit: Int, shown: String, notWhole: Bool) {
        switch entry(text) {
        // A whole number.
        case .value(let value): return (value, String(value), false)
        // Nothing typed: the default.
        case .empty: return (defaultLimit, String(defaultLimit), false)
        // Not a whole number: nothing changes.
        case .notWhole: return (previous, String(previous), true)
        }
    }

    /// True when what was typed is a whole number above the cap and so is lowered to it. Input: the text.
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
    static let note = "How far a sound track may be from its pictures after an MP4 or MOV join, in milliseconds (0 to 100; 20 is recommended). People usually notice sound arriving from about 45 ms early, so values above that are likely to be noticeable. Early sound (before its picture) is also capped at 60 ms, whatever you set. MKV is always exact."
    /// The longer explanation, with every term defined.
    static let noteDetail = "An MP4 or MOV file keeps each sound track as one unbroken stream. When the sound tracks of the joined clips do not end at "
        + "exactly the same moment as their pictures (for example a DTS, MP3 or PCM track beside Dolby Digital, or a clip that starts part way in), "
        + "the sound can drift a little against the pictures at each join. The app forecasts the drift before making anything, leaves out whole sound "
        + "packets at the end of a clip (never writing gaps) so the error never adds up, and measures the finished file. "
        + "A join that would drift further than this limit is refused and nothing is saved. Type 0 to keep the earlier rule: a join whose sound cannot "
        + "line up exactly is refused. The highest limit is 100 ms, and sound that is late (after its picture) by more than 100 ms is always refused; sound that is early (before its picture) by more than 60 ms is always refused too, because people notice early sound sooner. Joining to MKV is not affected."

    // MARK: What to do above the limit (D-497)

    /// The settings key holding the choice for a join that would drift more than the limit.
    static let overKey = "join.mp4OverLimit"
    /// The choices, in the order the Picker shows them; these are the words the worker reads (`mp4OverLimit`).
    static let overChoices = ["refuse", "ask", "keep"]
    /// The choice used when nothing usable is stored: ask each time.
    static let defaultOverLimit = "ask"

    /// A stored choice made usable. Input: what was stored (nil when nothing). Output: one of `overChoices`; the default for anything else.
    static func overLimit(stored: String?) -> String {
        // Only the three known words are kept.
        guard let stored, overChoices.contains(stored) else { return defaultOverLimit }
        // A known word.
        return stored
    }

    /// The choice now in force, read from the saved settings. It goes into every join job as `mp4OverLimit`.
    static var overLimit: String { overLimit(stored: UserDefaults.standard.string(forKey: overKey)) }

    /// The words the Picker shows for a choice. Input: a choice. Output: text.
    static func overTitle(_ choice: String) -> String {
        // One title for each choice.
        switch choice {
        case "refuse": return "Refuse"
        case "keep": return "Keep with a warning"
        default: return "Ask each time (Recommended)"
        }
    }

    /// The short plain note under the choice.
    static let overNote = "What to do when an MP4 or MOV join would put the sound further from its pictures than the limit above. Whatever you choose, a join with sound more than 60 ms early or more than 100 ms late is always refused."
    /// The longer explanation, with every term defined.
    static let overNoteDetail = "Refuse: the join is not made and nothing is saved. Ask each time: before anything is made, the app shows how far each sound "
        + "track may be early or late, and the join goes ahead only if you choose Join anyway (pressing Return does not choose it). Keep with a warning: "
        + "the join is made without asking, and the Run Log and the join box say how far the sound may be off. With Ask each time or Keep with a warning the "
        + "finished file is still measured: it is refused if the sound is further out than forecast. With the limit set to 0, any drift at all counts as "
        + "above the limit, so Ask each time asks about every drift. Sound more than 60 ms early or more than 100 ms late is always refused, whatever you choose."

    /// One drift above the limit, as the worker offers it (D-497). `id` is what is sent back as agreed.
    struct Item: Codable, Equatable {
        // The id the worker recognises, for example "sound drift: track 3 (German, Dolby Digital): 11 ms in clip 2".
        let id: String
        // The sentence shown, for example "The German, Dolby Digital sound of clip 2 may be up to 11 ms early after the join (your limit is 5 ms)".
        let text: String
        // The figure in whole milliseconds, rounded up.
        let ms: Int
    }

    /// The drifts above the limit of a ready join, with the choice and limit the worker used. Absent unless there are some.
    struct Offer: Decodable {
        // "ask" or "keep".
        let mode: String
        // The limit the person set, in milliseconds.
        let limit: Int
        // The drifts.
        let items: [Item]
    }

    /// The worker's report that a join stopped only because sound drift above the limit was not agreed to, with the real figures (D-497).
    /// The line is `MEEDYA_DRIFT_AGREEMENT=<run token>:<json>`; the token is what stops a file's own text posing as the worker's line.
    /// Input: one output line and this run's token. Output: the drifts, or nil when the line is not the worker's or cannot be read.
    static func parseAgreement(_ line: String, token: String) -> [Item]? {
        // The text the line must start with.
        let prefix = "MEEDYA_DRIFT_AGREEMENT=" + token + ":"
        // Not the worker's: nil.
        guard !token.isEmpty, line.hasPrefix(prefix),
              let found = try? JSONDecoder().decode([Item].self, from: Data(line.dropFirst(prefix.count).utf8)), !found.isEmpty else { return nil }
        // The figures.
        return found
    }

    /// The drifts the person must agree to before the join is made. Input: the choice and the drifts offered. Output: all of them for "ask", none otherwise.
    static func itemsToAgree(mode: String, offered: [Item]) -> [Item] { mode == "ask" ? offered : [] }

    /// The warning lines for the join box and the Run Log. Input: the choice and the drifts offered. Output: one line each for "keep", none otherwise.
    static func warningLines(mode: String, offered: [Item]) -> [String] {
        // Only "keep" warns instead of asking.
        mode == "keep" ? offered.map { "Warning: \($0.text). The join will be kept." } : []
    }

    /// The text of the agreement box. Input: the drifts to agree to. Output: text.
    static func agreementText(_ items: [Item]) -> String {
        // The figures, one per line, then what each button does.
        items.map { "• \($0.text)" }.joined(separator: "\n")
            + "\n\nJoin anyway makes the file and agrees to exactly these figures. Choose MKV keeps the sound exact; nothing is saved here."
    }

    /// Whether a join that stopped for drift above the limit is held for review instead of asking now (D-498). Input: whether the join runs as
    /// part of the queue (not one the person started and watches), and the drifts the worker named. Output: true for a queued join with drifts, so it
    /// never stops the queue at the question; false for a watched join, which shows the box at once.
    static func holdsForReview(queued: Bool, offered: [Item]) -> Bool { queued && !offered.isEmpty }

    /// The words on the finished row and in the Run Log for a queued join held for review (D-498).
    static let heldNote = "Stopped for review: the sound would be off by more than your limit. Nothing was saved. Open Stopped for review in the Queue tab to join anyway, choose MKV or cancel."

    /// The ids sent back to the worker as agreed. Input: the drifts agreed to. Output: their ids.
    static func agreedIds(_ items: [Item]) -> [String] { items.map(\.id) }
}
