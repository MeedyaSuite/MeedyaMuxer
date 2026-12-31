// Turns the worker's join check into the review window's questions, and the window's answers back into the job (D-522, #685).
// Copyright © 2026 MWBM Partners. All rights reserved.

// JoinReview.swift holds the window's pure state (what is shown, which ticks are needed, whether Join is on). JoinChecking.swift holds the
// worker's check. This file joins the two with no window and no worker of its own:
//   * `JoinReviewBuilder`  worker findings in, `JoinReviewCheck` out; and the chosen answers in, the options of the job out.
//   * `JoinReviewDriver`   runs the checks the window asks for (the first, and each one after an answer that changes what the worker finds)
//                          through the same `JoinWorkerRunner` the old pop-ups used, and keeps what the final job needs.
// tests/join_review_builder_check.swift runs every case with canned worker lines (built by tests/test_join_review_builder.py).
import Foundation

/// The mapping between the worker's findings and the review window's questions.
enum JoinReviewBuilder {
    /// The id of the speaker-layout question.
    static let speakersID = "speakers"
    /// The id of the question about how to match the sound of a whole join (a single differing track, or an older worker).
    static let soundID = "sound"

    /// The id of one pairing question: the choice of one clip for one output track.
    static func pairingID(row: Int, clip: Int) -> String { "pairing:\(row):\(clip)" }

    /// The id of the question for one differing output track (counted from 1).
    static func trackID(_ output: Int) -> String { "sound:\(output)" }

    /// What the mapping needs to know besides the worker's findings.
    struct Context {
        /// The Setting that chooses which sound answer is selected first (see `JoinAudioChoice`).
        var setting: String?
        /// The clips' file names, in order (for the notes about starts that move).
        var clipNames: [String]
        /// The output format ("mkv", "mp4"...): "Use MKV" is offered only when it is not MKV.
        var format: String
        /// What to do about drift above the limit: "refuse", "ask" or "keep" (the `mp4OverLimit` option).
        var overMode: String
        /// The Setting for how surround sound is folded into fewer speakers (see `DownmixStyle`), read once when the window opens.
        var downmixStyle: String = "surround"
    }

    // MARK: Questions

    /// One question for each clip of each output track: which track of that clip makes up the output track.
    /// - Parameter pairing: the worker's suggested pairing.
    /// - Returns: the questions, row by row, the worker's suggestion chosen and recommended. A cell with no choices asks nothing.
    static func pairingQuestions(_ pairing: JoinCheck.Pairing) -> [ReviewQuestion] {
        var made: [ReviewQuestion] = []
        for (row, track) in pairing.rows.enumerated() {
            // "Audio: English" or "Subtitles: English", the same words the old pairing table used.
            let heading = "\(track.type == "audio" ? "Audio" : "Subtitles"): \(track.label)"
            for (clip, cell) in track.cells.enumerated() where !cell.choices.isEmpty {
                let name = pairing.clips.indices.contains(clip) ? pairing.clips[clip] : "clip \(clip + 1)"
                // The position of the worker's own suggestion among the choices (the first when it is not listed).
                let place = cell.choices.firstIndex { $0.index == cell.selected } ?? 0
                made.append(ReviewQuestion(id: pairingID(row: row, clip: clip), prompt: "Clip \(clip + 1): \(name)",
                                           options: cell.choices.map { ReviewOption(label: $0.label, reference: $0.index) },
                                           recommended: place, preselected: place, group: heading, row: row, clip: clip))
            }
        }
        return made
    }

    /// The cards of the window: one for each output track, with the facts the worker gave and the ones worked out from the rest.
    /// - Parameter pairing: the worker's suggested pairing.
    static func rows(_ pairing: JoinCheck.Pairing) -> [ReviewRow] {
        // The video is output track 1, so the first track in the pairing is number 2 (the worker's own numbers win when it sends them).
        let count = pairing.rows.count + 1
        return pairing.rows.enumerated().map { number, track in
            // "<language> · <format> · <title> · <roles>": the track number was taken off by the worker.
            let words = track.label.components(separatedBy: " · ")
            return ReviewRow(id: number, type: track.type, outputNumber: track.outputNumber ?? number + 2, outputCount: track.outputCount ?? count,
                             languageCode: words.first ?? "", languageName: track.languageName, detail: words.count > 1 ? words[1] : "",
                             title: track.title ?? "", isDefault: track.isDefault ?? false, isForced: track.isForced ?? false,
                             sourceClip: track.template.first ?? 0, sourceTrack: track.sourceTrack ?? ((track.template.count > 1 ? track.template[1] : 0) + 1),
                             subtitleCount: track.subtitleCount, roles: track.roles, clipNames: pairing.clips,
                             cells: track.cells.map { cell in ReviewCell(suggested: cell.selected, choices: cell.choices.map { ReviewChoice(index: $0.index, label: $0.label, roles: $0.roles) }) })
        }
    }

    /// The question about clips with different speaker layouts.
    /// - Parameter matrix: the worker's lines about stereo tracks that hold folded-in surround (empty when none).
    /// - Returns: the question; keeping the speakers is selected and recommended, as the worker assumes it.
    static func speakerQuestion(matrix: [String], folds: Bool = false, style: String = "surround") -> ReviewQuestion {
        let options = speakerWords(folds: folds, style: style).map { word -> ReviewOption in
            switch word {
            case "keep":
                return ReviewOption(label: "Keep speakers",
                                    detail: "A clip with fewer speakers plays from the matching ones and the rest stay silent. Nothing is squeezed into fewer speakers.")
            case "mix" where folds:
                return ReviewOption(label: "Upmix or downmix, with a Dolby Surround / Pro Logic mix",
                                    detail: "Sound is spread across more speakers, or folded into fewer. Folded surround is hidden in the mix, so a surround receiver can bring it out again.")
            case "mix-plain" where folds:
                return ReviewOption(label: "Upmix or downmix, plain mix",
                                    detail: "Sound is spread across more speakers, or folded into fewer, as ordinary sound. A receiver cannot bring the surround out again.")
            default:
                return ReviewOption(label: "Upmix or downmix",
                                    detail: "Sound is spread across more speakers, or folded into fewer, to match the chosen format.")
            }
        }
        return ReviewQuestion(id: speakersID, prompt: "The clips have different speaker layouts. How should one track be shared between them?",
                              options: options, recommended: 0, preselected: 0, note: JoinAudioChoice.matrixNote(matrix) ?? "")
    }

    /// The worker's word for each answer of the speaker question, in the order shown. "Keep speakers" is always first (D-016); when a
    /// downmix could hide the surround, the Setting decides which mix comes next (#793).
    static func speakerWords(folds: Bool, style: String) -> [String] {
        guard folds else { return ["keep", "mix"] }
        return style == "plain" ? ["keep", "mix-plain", "mix"] : ["keep", "mix", "mix-plain"]
    }

    /// One answer of the worker, as a window answer.
    private static func option(_ choice: JoinCheck.Option) -> ReviewOption {
        ReviewOption(label: choice.title, losses: choice.losses?.value ?? [], detail: choice.summary + " " + choice.detail, reference: choice.reference)
    }

    /// The questions about how to make differing sound match: one for each differing track when two or more differ, otherwise one for the
    /// whole join. None when the clips already match.
    /// - Parameters:
    ///   - review: what the worker found.
    ///   - setting: the Setting that chooses the answer selected first.
    static func soundQuestions(_ review: JoinReview, setting: String?) -> [ReviewQuestion] {
        let check = review.check
        guard !check.ready else { return [] }
        /// The selected-first position among some answers.
        func first(_ answers: [JoinCheck.Option]) -> Int {
            JoinAudioChoice.preselectedIndex(references: answers.map(\.reference), recommended: answers.firstIndex { $0.recommended }, setting: setting)
        }
        if !review.menus.isEmpty {
            return review.menus.map { track in
                let reasons = JoinAudioChoice.notOffered(from: track.notOffered ?? [])
                return ReviewQuestion(id: trackID(track.output), prompt: "Convert \(track.label) to:", options: track.options.map(option),
                                      recommended: track.options.firstIndex { $0.recommended }, preselected: first(track.options),
                                      note: reasons.isEmpty ? "" : "Not offered: " + reasons.joined(separator: " "))
            }
        }
        guard !check.options.isEmpty else { return [] }
        let reasons = JoinAudioChoice.notOffered(from: check.differences)
        return [ReviewQuestion(id: soundID, prompt: "The sound formats differ. How should they be made to match?", options: check.options.map(option),
                               recommended: check.options.firstIndex { $0.recommended }, preselected: first(check.options),
                               note: reasons.isEmpty ? "" : "Not offered: " + reasons.joined(separator: " "))]
    }

    /// The position chosen for a question: the answer given, else the one selected first.
    private static func position(_ question: ReviewQuestion, answers: [String: Int]) -> Int {
        if let given = answers[question.id], question.options.indices.contains(given) { return given }
        return question.options.indices.contains(question.preselected) ? question.preselected : 0
    }

    // MARK: The check the window shows

    /// Everything the window shows for one worker comparison.
    /// - Parameters:
    ///   - review: what the worker found.
    ///   - pairing: the pairing table of the first comparison, kept for the whole review (the worker sends it only once), or nil.
    ///   - answers: the positions chosen so far, by question id (missing ones take the answer selected first).
    ///   - context: the Setting, clip names, format and drift choice.
    static func check(review: JoinReview, pairing: JoinCheck.Pairing?, answers: [String: Int], context: Context) -> JoinReviewCheck {
        let found = review.check
        var made = JoinReviewCheck()
        made.pairing = pairing.map(pairingQuestions) ?? []
        made.rows = pairing.map(rows) ?? []
        made.speakers = found.askSpeakers == true ? [speakerQuestion(matrix: found.matrixStereo ?? [], folds: found.foldsSurround == true,
                                                                     style: context.downmixStyle)] : []
        made.sound = soundQuestions(review, setting: context.setting)
        made.allLosses = found.losses?.value ?? []
        made.driftMode = context.overMode
        // The drift of the join as the chosen sound answers leave it (D-497): each answer has its own figures.
        if found.ready {
            made.drift = review.driftOffered(chosenAnswer: nil, chosenReferences: [])
        } else if review.menus.isEmpty {
            made.drift = made.sound.first.map { review.driftOffered(chosenAnswer: position($0, answers: answers), chosenReferences: []) } ?? []
        } else {
            let chosen = zip(review.menus, made.sound).map { track, question in
                (track: track.output, answer: track.options[position(question, answers: answers)].reference)
            }
            made.drift = review.driftOffered(chosenAnswer: nil, chosenReferences: chosen)
        }
        // Each start that moves to a keyframe, with its clip's name.
        made.keyframeStarts = review.movedStarts.map { "\(context.clipNames.indices.contains($0.clip) ? context.clipNames[$0.clip] : "Clip \($0.clip + 1)"): \($0.message)" }
        made.canUseMKV = context.format.lowercased() != "mkv"
        // An older worker lists no details, only notices; a newer one's "is left out" notices are not details of a clip.
        // Only formats the worker checked and found to keep every detail are named; otherwise nothing is said.
        made.switchLine = LossNotice.joinSwitchLine(keepsAll: found.keepsAll) ?? ""
        made.leftOut = found.losses?.value == nil ? (found.notices ?? []) : review.leftOut
        return made
    }

    // MARK: Answers to the worker

    /// The pairing the worker is asked to check, from the answers (the worker's own suggestion where a question was not answered).
    static func layout(pairing: JoinCheck.Pairing, answers: [String: Int]) -> [[String: Any]] {
        pairing.rows.enumerated().map { row, track in
            let cells = track.cells.enumerated().map { clip, cell -> Int in
                if let given = answers[pairingID(row: row, clip: clip)], cell.choices.indices.contains(given) { return cell.choices[given].index }
                return cell.selected
            }
            return ["type": track.type, "template": track.template, "cells": cells]
        }
    }

    /// The worker's word for the speaker answer ("keep", "mix" or "mix-plain"), or nil when the speaker question was not asked.
    static func speakers(answers: [String: Int], words: [String] = ["keep", "mix"]) -> String? {
        answers[speakersID].map { words.indices.contains($0) ? words[$0] : "keep" }
    }

    /// Whether the answers would make the worker find something different. Only the pairing and the speaker answer do; the sound answers
    /// only choose among answers the worker has already listed.
    static func workerKey(pairing: JoinCheck.Pairing?, answers: [String: Int], words: [String] = ["keep", "mix"]) -> String {
        // An unanswered speaker question is the worker's own assumption, "keep".
        var key = speakers(answers: answers, words: words) ?? "keep"
        if let pairing, let data = try? JSONSerialization.data(withJSONObject: layout(pairing: pairing, answers: answers), options: [.sortedKeys]) {
            key += "|" + String(decoding: data, as: UTF8.self)
        }
        return key
    }

    /// The options of the job once Join is pressed.
    /// - Parameters:
    ///   - base: the options of the request with what the checks added (the Auro-3D findings).
    ///   - review: the latest accepted worker findings.
    ///   - pairing: the pairing table of the first comparison, or nil.
    ///   - state: the window's state at the moment Join was pressed.
    /// - Returns: the options and the clips (counted from 0) whose start was agreed to move to a keyframe; nil while Join is off.
    static func finalOptions(base: [String: Any], review: JoinReview, pairing: JoinCheck.Pairing?,
                             state: JoinReviewState, style: String = "surround") -> (options: [String: Any], keyframeClips: [Int])? {
        guard let approval = state.approval else { return nil }
        var options = base
        let found = review.check
        // The pairing and the speaker answer the worker was last asked with are the ones sent.
        if let pairing { options["layout"] = layout(pairing: pairing, answers: state.answers) }
        let words = speakerWords(folds: found.foldsSurround == true, style: style)
        if found.askSpeakers == true, let speakers = speakers(answers: state.answers, words: words) { options["speakers"] = speakers } else { options["speakers"] = nil }
        // Nothing is converted unless the join needs it; then the chosen answers say how.
        options["convertAudioTo"] = nil
        options["convertAudioTracks"] = nil
        if !found.ready {
            if !review.menus.isEmpty {
                let picked = review.menus.map { track -> (output: Int, answer: Int) in
                    let place = state.answers[trackID(track.output)] ?? 0
                    return (track.output, track.options[track.options.indices.contains(place) ? place : 0].reference)
                }
                switch JoinAudioChoice.jobAnswer(tracks: picked, wholeReferences: found.options.map(\.reference)) {
                case .whole(let reference): options["convertAudioTo"] = reference
                case .perTrack(let chosen): options["convertAudioTracks"] = chosen
                }
            } else if !found.options.isEmpty {
                let place = state.answers[soundID] ?? 0
                options["convertAudioTo"] = found.options[found.options.indices.contains(place) ? place : 0].reference
            }
        }
        // Details that will not be kept, agreed with the tick: the same four fields the old list box set.
        if state.ticks.contains(.lostDetails) {
            options["allowPlainChapters"] = true
            options["acceptDetailLoss"] = true
            // An older worker lists no details, so there is nothing to send back by id.
            if found.losses?.value != nil {
                let agreeable = LossNotice.agreeable(approval.losses)
                options["acceptedLosses"] = LossNotice.ids(agreeable)
                options["acceptedLossItems"] = LossNotice.jsonObjects(agreeable)
            }
        }
        // Exactly the drifts that were ticked.
        if !approval.drift.isEmpty { options["agreedDrift"] = JoinSoundDrift.agreedIds(approval.drift) }
        // The starts that move to a keyframe (the tick is required, so Join is on only when they are agreed).
        return (options, review.movedStarts.map(\.clip))
    }
}

// MARK: The checks the window asks for

/// Runs the worker for the review window. One driver is made for each join; it keeps what the final job needs (the options, the pairing
/// table and the latest findings). The windows and the Stop handling are the caller's.
@MainActor
final class JoinReviewDriver {
    /// What the first check found.
    enum Opening {
        /// The join cannot be made (or the check could not be made).
        case refused(JoinRefusal)
        /// The window's first check.
        case opened(JoinReviewCheck)
    }

    /// What a later check found.
    enum Rechecked {
        /// The join can no longer be made with these answers.
        case refused(JoinRefusal)
        /// The window's new check.
        case check(JoinReviewCheck)
    }

    /// The frozen request.
    let request: JoinRequest
    /// The options as they stand: the request's, the Auro-3D findings and the pairing and speaker answers sent to the worker.
    private(set) var answers: JoinAnswers
    /// The way to the worker.
    private let runner: JoinWorkerRunner
    /// The Setting, clip names, format and drift choice.
    let context: JoinReviewBuilder.Context
    /// The pairing table of the first comparison (the worker sends it only once), or nil.
    private(set) var pairing: JoinCheck.Pairing?
    /// The latest accepted findings.
    private(set) var review: JoinReview?
    /// What the worker was last asked with, so an answer that cannot change what it finds does not ask again.
    private var lastKey = ""
    /// How many times the worker has been run for the window.
    private(set) var workerRuns = 0

    /// Prepares the checks of one join.
    init(request: JoinRequest, runner: @escaping JoinWorkerRunner, context: JoinReviewBuilder.Context) {
        self.request = request
        self.runner = runner
        self.context = context
        answers = JoinAnswers(for: request)
    }

    /// Asks the worker once, keeping what the comparison adds to the answers (the Auro-3D findings). Checks never overlap: the window runs
    /// one at a time.
    private func compare() async -> JoinCheckOutcome {
        var local = answers
        let outcome = await runJoinCheck(request, answers: &local, runner: runner)
        answers = local
        return outcome
    }

    /// Runs the first comparison. When the clips need pairing, the worker's own suggestion is taken and the comparison is run once more
    /// with it, so the window opens with everything known; the pairing questions stay in the window for the person to change.
    func begin() async -> Opening {
        workerRuns += 1
        var outcome = await compare()
        if case .review(let found) = outcome, case .pairing(let table)? = found.pending {
            pairing = table
            answers.options["layout"] = JoinReviewBuilder.layout(pairing: table, answers: [:])
            workerRuns += 1
            outcome = await compare()
        }
        switch outcome {
        case .refused(let refusal):
            return .refused(refusal)
        case .ready(let found), .review(let found):
            var accepted = found
            // A comparison that still carries the unasked speaker question is complete (the worker assumed "keep").
            if case .speakers? = found.pending {
                switch settled(found) {
                case .refused(let refusal): return .refused(refusal)
                case .ready(let done), .review(let done): accepted = done
                }
            }
            review = accepted
            lastKey = JoinReviewBuilder.workerKey(pairing: pairing, answers: [:])
            return .opened(JoinReviewBuilder.check(review: accepted, pairing: pairing, answers: [:], context: context))
        }
    }

    /// Runs the check again after an answer. The worker is asked again only when the pairing or the speaker answer changed what it would
    /// find; any other answer only changes which of the listed answers is chosen, so the window is rebuilt from the latest findings.
    /// - Parameter answers: the positions chosen so far, by question id.
    func recheck(answers chosen: [String: Int]) async -> Rechecked {
        guard var current = review else { return .refused(JoinRefusal(reason: JoinRefusal.notCompared, kind: .other, useMKV: false, status: JoinRefusal.notCompared)) }
        let words = JoinReviewBuilder.speakerWords(folds: current.check.foldsSurround == true, style: context.downmixStyle)
        let key = JoinReviewBuilder.workerKey(pairing: pairing, answers: chosen, words: words)
        if key != lastKey {
            if let pairing { answers.options["layout"] = JoinReviewBuilder.layout(pairing: pairing, answers: chosen) }
            if let speakers = JoinReviewBuilder.speakers(answers: chosen, words: words) { answers.options["speakers"] = speakers }
            workerRuns += 1
            switch await compare() {
            case .refused(let refusal): return .refused(refusal)
            case .ready(let found), .review(let found):
                current = found
                // The same rule as begin(): a result still carrying the unasked speaker question is settled, so a join that cannot be made
                // (for example "The drive is too full.") is refused here too and Join is never allowed.
                if case .speakers? = found.pending {
                    switch settled(found) {
                    case .refused(let refusal): return .refused(refusal)
                    case .ready(let done), .review(let done): current = done
                    }
                }
            }
            review = current
            lastKey = key
        }
        return .check(JoinReviewBuilder.check(review: current, pairing: pairing, answers: chosen, context: context))
    }

    /// The frozen answers of the job once Join is pressed: the request's options plus every answer, tick and agreement of the window.
    /// - Returns: nil while Join is off.
    func finish(state: JoinReviewState) -> JoinAnswers? {
        guard let review, let result = JoinReviewBuilder.finalOptions(base: answers.options, review: review, pairing: pairing, state: state,
                                                             style: context.downmixStyle) else { return nil }
        var frozen = answers
        frozen.options = result.options
        frozen.keyframeClips = result.keyframeClips
        return frozen
    }
}
