// The join audio box's pre-selected answer (a Setting) and the rules for which losses a chosen answer asks the person to agree to.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Decisions D-485 (DTS may be made, the matching format is pre-selected), D-492 (the pre-selected format is the single longest clip's), D-486 (night-mode values are an agreed loss), D-487 (the box
// asks each time; a Setting only chooses the pre-selected answer), D-489 and D-491 (labels and default downmix levels are agreed
// losses). Plan: docs/plans/join-audio-match.md, stage 4, issue #661.
//
// Nothing here draws a window. The inputs are plain values (the worker's choices, the Setting's text, loss items), so
// tests/join_audio_choice_check.swift can run it with no window (built by tests/test_join_audio_choice.py). The worker decides what
// each choice is, whether it is offered and what it cannot keep; this file only decides what is pre-selected and which of the
// worker's loss items the person is asked to agree to for the choice they made.
import Foundation // Decodable, String

/// The Setting "When joined audio must be converted, pre-select" (Settings, Trimming and Joining) and the rules that follow from it.
///
/// An enum with no cases is only a namespace. The Setting never skips the box (D-487): it only decides which radio button is on
/// when the box opens, and the person can always pick another.
enum JoinAudioChoice {
    /// The settings key holding the text value ("majority", "flac" or "pcm"). A missing or unknown value reads as "majority". The stored
    /// value "majority" (a name from the earlier rule) now means "match the format of the longest clip" (D-492), so nothing stored needs changing.
    static let key = "join.audioPreselect"
    /// The worker's number for "convert every clip to lossless PCM" (`LOSSLESS_AUDIO` in the worker).
    static let pcmReference = -1
    /// The worker's number for "convert every clip to lossless FLAC" (`LOSSLESS_FLAC` in the worker).
    static let flacReference = -2
    /// Every value the Setting can hold, in the order the menu shows them.
    static let all = ["majority", "flac", "pcm"]

    /// The Setting's stored text checked against the known values. Input: what was stored (nil when nothing). Output: a known value,
    /// "majority" when the stored text is missing or not one of them.
    static func setting(stored: String?) -> String { stored.flatMap { all.contains($0) ? $0 : nil } ?? "majority" }

    /// The words the Setting's menu shows for one value. Input: a value. Output: the menu text.
    static func title(_ value: String) -> String {
        switch value {
        case "flac": return "Lossless FLAC (about half the size of PCM)"
        case "pcm": return "Lossless PCM (uncompressed, the largest)"
        default: return "Match the format of the longest clip (Recommended)"
        }
    }

    /// The plain-English note under the Setting. It says what the Setting does and what it never does.
    static let note = "Chooses which answer is already selected when the box \"Choose how to join the audio\" opens. The box is still shown every time, and you can pick another answer there."
    /// The longer explanation under the Setting, with every term defined.
    static let noteDetail = "When clips have different sound, joining asks you how to make it match. \"Match the format of the longest clip\" "
        + "converts the other clips to the format the single longest clip already has (Dolby Digital, DTS, AAC, ALAC and FLAC can all be made); "
        + "a clip whose sound is already compressed is compressed a second time, so a little quality is lost for good. Lossless FLAC and lossless PCM keep the sound exactly as it is, but FLAC (an MKV-only format) is "
        + "about half the size of PCM (uncompressed sound). Neither lossless choice can hold small labels some tracks carry (for example a dialogue "
        + "level, which says how loud speech is meant to be). If the answer you chose here cannot be offered for this join, the answer the app "
        + "recommends is selected instead and the box says why the other was not offered."

    /// The position of the radio button to switch on when the box opens.
    ///
    /// Input: the worker's number for each choice in the order shown, which one the worker recommends (nil when none), and the
    /// Setting's text. Output: an index into the choices. "flac" and "pcm" select that lossless choice when it is offered; otherwise,
    /// and for "majority", the worker's recommended choice is selected, and the first choice when none is recommended.
    static func preselectedIndex(references: [Int], recommended: Int?, setting stored: String?) -> Int {
        // The worker's own recommendation, or the first choice.
        let fallback = recommended.flatMap { references.indices.contains($0) ? $0 : nil } ?? 0
        // The lossless number the Setting asks for, or nil for "match the format of the longest clip".
        let wanted: Int?
        switch setting(stored: stored) {
        case "flac": wanted = flacReference
        case "pcm": wanted = pcmReference
        default: wanted = nil
        }
        // A wanted choice that is offered wins; otherwise the fallback.
        return wanted.flatMap { references.firstIndex(of: $0) } ?? fallback
    }

    /// The reasons a choice was left out, ready to show. Input: the worker's "differences" lines. Output: each line that starts with
    /// "Not offered: ", with that start removed and without repeats, in order.
    static func notOffered(from differences: [String]) -> [String] {
        // The words that start such a line.
        let start = "Not offered: "
        // Keep the lines that start with them, cut the words off, and drop repeats.
        return differences.filter { $0.hasPrefix(start) }.map { String($0.dropFirst(start.count)) }
            .reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
    }

    /// The losses to show and agree to once the person has chosen an answer.
    ///
    /// The worker's list of losses holds every loss of the join and, added to it, every loss of every offered answer (so the list does
    /// not depend on the choice). Agreeing to a loss of an answer that was not chosen would be wrong, so those are left out.
    /// Input: the worker's whole list, the loss list of each offered answer (in the order the box shows them) and the position of the
    /// chosen answer (nil when no conversion was asked). Output: the losses of the join itself plus the losses of the chosen answer,
    /// in the worker's order. A loss that belongs to the join itself and also to another answer would be left out, and the worker
    /// then says plainly that it was not agreed; nothing is lost silently.
    static func lossesToAgree(all: [LossItem], answers: [[LossItem]], chosen: Int?) -> [LossItem] {
        // What each answer would add, as keys that tell clips apart (file and id).
        let belongingToAnAnswer = Set(answers.flatMap { $0.map(\.id) })
        // What the chosen answer adds.
        let chosenKeys = Set(chosen.flatMap { answers.indices.contains($0) ? answers[$0] : nil }?.map(\.id) ?? [])
        // The join's own losses, and the chosen answer's.
        return all.filter { !belongingToAnAnswer.contains($0.id) || chosenKeys.contains($0.id) }
    }
}
