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
    /// The worker's number for "convert to lossless ALAC" (`LOSSLESS_ALAC` in the worker; Apple's lossless format). The lossless choices are listed
    /// in the order ALAC, FLAC, PCM (D-494); the worker sorts them, this file never reorders what it is given.
    static let alacReference = -3
    /// Every value the Setting can hold, in the order the menu shows them.
    static let all = ["majority", "flac", "pcm"]

    /// The Setting's stored text checked against the known values. Input: what was stored (nil when nothing). Output: a known value,
    /// "majority" when the stored text is missing or not one of them.
    static func setting(stored: String?) -> String { stored.flatMap { all.contains($0) ? $0 : nil } ?? "majority" }

    /// The words the Setting's menu shows for one value. Input: a value. Output: the menu text.
    static func title(_ value: String) -> String {
        switch value {
        case "flac": return "Lossless FLAC (about half the size of PCM)"
        case "pcm": return "Lossless PCM (stored as ALAC or FLAC when above 16-bit)"
        default: return "Match the format of the longest clip (Recommended)"
        }
    }

    /// The plain-English note under the Setting. It says what the Setting does and what it never does.
    static let note = "Chooses which answer is already selected when the box \"Choose how to join the audio\" opens. The box is still shown every time, and you can pick another answer there."
    /// The longer explanation under the Setting, with every term defined.
    static let noteDetail = "When clips have different sound, joining asks you how to make it match. \"Match the format of the longest clip\" "
        + "converts the other clips to the format the single longest clip already has (Dolby Digital, DTS, AAC, ALAC and FLAC can all be made); "
        + "a clip whose sound is already compressed is compressed a second time, so a little quality is lost for good. Lossless ALAC (Apple's lossless format), lossless FLAC and lossless PCM keep the sound exactly as it is, but ALAC and FLAC are "
        + "about half the size of PCM (uncompressed sound), and FLAC is for MKV only. PCM above 16 bits is stored as ALAC (MP4, MOV) or FLAC (MKV) when the join is finished, unless Settings, Audio says to keep it uncompressed. No lossless choice can hold small labels some tracks carry (for example a dialogue "
        + "level, which says how loud speech is meant to be). If the answer you chose here cannot be offered for this join, the answer the app "
        + "recommends is selected instead and the box says why the other was not offered. When two or more sound tracks differ, the box has one menu "
        + "per track and this Setting chooses the selected answer of each menu in the same way."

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
        // The chosen answer's position as a set (none when no conversion was asked).
        return lossesToAgree(all: all, answers: answers, chosen: chosen.map { Set([$0]) } ?? [])
    }

    /// The losses to show and agree to when SEVERAL answers were chosen (one for each track, D-487 and D-494).
    ///
    /// The same rule as the one-answer form: the join's own losses plus only the losses of the answers that were chosen. Input: the worker's
    /// whole list, the loss list of every offered answer (the whole-join answers and every track's answers, flattened into one list in any
    /// fixed order) and the positions of the chosen answers in that list. Output: the join's own losses plus the chosen answers' losses,
    /// in the worker's order, each detail ONCE (a detail is told apart by its clip file and id), and a chosen answer's detail is the copy
    /// from that answer's own list, so the heading names the format the person chose. A position that is not in the list adds nothing.
    static func lossesToAgree(all: [LossItem], answers: [[LossItem]], chosen: Set<Int>) -> [LossItem] {
        // Every loss that belongs to some offered answer.
        let belongingToAnAnswer = Set(answers.flatMap { $0.map(key) })
        // The losses of the chosen answers only, by key; the first copy from a chosen answer's own list is the one shown.
        var chosenCopies: [String: LossItem] = [:]
        for position in chosen.sorted() where answers.indices.contains(position) {
            for item in answers[position] where chosenCopies[key(item)] == nil { chosenCopies[key(item)] = item }
        }
        // Keys already listed, so each detail appears once.
        var listed = Set<String>()
        var result: [LossItem] = []
        for item in all {
            let name = key(item)
            // Already listed: skip the repeat.
            guard listed.insert(name).inserted else { continue }
            if !belongingToAnAnswer.contains(name) {
                // The join's own detail.
                result.append(item)
            } else if let copy = chosenCopies[name] {
                // A chosen answer's detail, as that answer lists it.
                result.append(copy)
            }
        }
        return result
    }

    /// What tells one lost detail from another: the clip's file and the detail's id (ids repeat from clip to clip). Input: a loss. Output: text.
    private static func key(_ item: LossItem) -> String { item.file + "\u{1F}" + item.itemID }

    /// Whether the box asks one question for each differing sound track. Input: how many differing tracks the worker listed. Output: true
    /// for two or more; a single differing track keeps the whole-join box, and an older worker (nothing listed) always does.
    static func usesPerTrack(trackCount: Int) -> Bool { trackCount >= 2 }

    /// Whether Return may approve the box: only when every menu is on the answer the worker recommends (never an answer a Setting chose).
    /// Input: for each menu, the position selected and the position the worker recommends (nil when none). Output: true when there is at
    /// least one menu and each selected position equals its recommended one.
    static func returnApproves(selected: [Int], recommended: [Int?]) -> Bool {
        // One recommendation for each menu, and at least one menu.
        guard !selected.isEmpty, selected.count == recommended.count else { return false }
        // Each menu on its recommended answer.
        return zip(selected, recommended).allSatisfy { $1 != nil && $0 == $1 }
    }

    /// What the join job says to convert: one answer for the whole join (the older field `convertAudioTo`), or one answer for each output
    /// track (`convertAudioTracks`, the key being the output track number as text because JSON keys are text).
    enum JobAnswer: Equatable {
        /// One answer for every differing track: a clip number (from 0), or a lossless number (-1 PCM, -2 FLAC, -3 ALAC).
        case whole(Int)
        /// One answer for each differing output track, keyed by the track number as text.
        case perTrack([String: Int])
    }

    /// The job field that carries the chosen answers. Input: the answer chosen for each output track (output track number and the worker's
    /// number for the answer) and the numbers of the whole-join answers the worker also offered. Output: one answer for each track
    /// (`convertAudioTracks`) whenever two or more tracks differ, which is the only time this is asked: the whole-join field applies one
    /// answer to every track and is judged by different rules, so a combination that the per-track menus recommend (for example a DTS made
    /// for one track beside a Dolby Digital made for another) was refused when sent as the whole-join answer. The older whole-join field is
    /// used only for a single track.
    static func jobAnswer(tracks: [(output: Int, answer: Int)], wholeReferences: [Int]) -> JobAnswer {
        // A single track that the whole-join box also offered: the older field, which every worker reads.
        if tracks.count == 1, let only = tracks.first, wholeReferences.contains(only.answer) { return .whole(only.answer) }
        // Otherwise one answer per track, with text keys.
        return .perTrack(Dictionary(tracks.map { (String($0.output), $0.answer) }, uniquingKeysWith: { first, _ in first }))
    }

    /// The text that names a track's menu for VoiceOver and the tooltip. Input: the worker's track label (for example "Audio track 2 · English · 5.1").
    /// Output: the words for the menu's label.
    static func menuLabel(for track: String) -> String { "Convert \(track.prefix(1).lowercased() + track.dropFirst()), to" }

    /// The sentence added to the speaker question when matrix-stereo tracks would get more speakers (D-488). Input: the worker's `matrixStereo`
    /// lines (clip, track and kind). Output: the plain-English text, or nil when there are none. The wording is the one decided in D-488: the
    /// label "Approximate surround upmix (not Dolby Pro Logic)", that the surround channels are estimated, and the measured limits.
    static func matrixNote(_ lines: [String]) -> String? {
        // Nothing to say.
        guard !lines.isEmpty else { return nil }
        // The tracks, one to a line.
        let list = lines.map { "• " + $0 }.joined(separator: "\n")
        // The note.
        return "Approximate surround upmix (not Dolby Pro Logic): these stereo tracks hold surround sound folded into two channels:\n\(list)\n"
            + "Upmixing estimates the centre, surround and bass channels; it is not a Dolby Pro Logic decoder, and the Dolby Surround or Lt/Rt mark "
            + "cannot be kept in a track with more speakers (it is listed as a detail to agree to). In tests, speech meant for the centre played "
            + "equally from left, centre and right, and sound meant for the surrounds came out about 10 dB quieter overall, only a little louder "
            + "behind than in front. Keep Speakers plays them from the front speakers and unfolds nothing."
    }
}
