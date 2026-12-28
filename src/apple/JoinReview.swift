// The state of the ONE review window a join asks its questions in (D-522, #685).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure state. Nothing here draws a window or runs the worker: the check result goes in as plain values (`JoinReviewCheck`), and what
// the window must show and whether Join is allowed come out. tests/join_review_check.swift runs every case with no window (built by
// tests/test_join_review.py, with LossNotice.swift, JoinAudioChoice.swift and JoinSoundDrift.swift, whose rules this file REUSES and does
// not repeat: which losses must be agreed (`JoinAudioChoice.lossesToAgree`), which of them may never be (`LossItem.canBeAgreed`), which
// drifts need a tick (`JoinSoundDrift.itemsToAgree`) and when Return may approve (`JoinAudioChoice.returnApproves`)).
//
// The window has up to six short sections, each only when it applies: track pairing, speaker layouts, sound formats, details that will be
// lost, sound drift and starts that move to a keyframe. The recommended answers are already chosen. Lost details, drift and moved starts
// each have their own agree tick (D-113: what is shown is exactly what is agreed, so a tick is cleared the moment its list changes).
// The window re-checks as answers change; each request carries a sequence number so a slow, older answer can never overwrite a newer one.

import Foundation

/// The sections of the review window, in the order they are shown.
enum JoinReviewSection: Int, CaseIterable, Equatable {
    /// Which sound and subtitle tracks of the clips are treated as the same track.
    case pairing
    /// Clips with different speaker layouts.
    case speakers
    /// Clips with different sound formats.
    case sound
    /// Details that will not be kept.
    case lostDetails
    /// Sound that may drift against its pictures after an MP4 or MOV join.
    case drift
    /// Clips whose chosen start has to move to an earlier keyframe.
    case starts

    /// The heading of the section.
    var title: String {
        switch self {
        case .pairing: return "Matching tracks"
        case .speakers: return "Speaker layouts"
        case .sound: return "Sound formats"
        case .lostDetails: return "Details that will not be kept"
        case .drift: return "Sound timing"
        case .starts: return "Where clips start"
        }
    }
}

/// The three agree ticks. Pairing, speakers and sound have no tick of their own: the recommended answer is chosen for the person, and what
/// an answer would lose is listed (and ticked) under "Details that will not be kept".
enum JoinReviewTick: Int, CaseIterable, Hashable {
    /// "I agree these details will not be kept."
    case lostDetails
    /// "I agree the sound may be this far out."
    case drift
    /// "I agree these clips start at an earlier keyframe."
    case starts

    /// The words beside the tick.
    var label: String {
        switch self {
        case .lostDetails: return "I agree these details will not be kept"
        case .drift: return "I agree the sound may be this far from its pictures"
        case .starts: return "I agree these clips will start earlier, at a keyframe"
        }
    }

    /// The section the tick belongs to.
    var section: JoinReviewSection {
        switch self {
        case .lostDetails: return .lostDetails
        case .drift: return .drift
        case .starts: return .starts
        }
    }
}

/// One answer a question offers, and the details that choosing it would lose.
struct ReviewOption: Equatable {
    /// The words shown for the answer.
    var label: String
    /// What this answer would lose, as the worker listed it for this answer (empty when nothing).
    var losses: [LossItem] = []
    /// A longer explanation shown under the question while this answer is chosen (empty when there is none).
    var detail = ""
    /// The worker's own number for this answer (the clip's track, or the format to convert to), or nil when it has none.
    var reference: Int? = nil

    /// What makes this answer the same answer in the next check, even when the list is in another order: the worker's number, else the words.
    var key: String { reference.map { "reference \($0)" } ?? "label \(label)" }
}

/// One question of the window (a pairing, a speaker layout or a sound format).
struct ReviewQuestion: Equatable, Identifiable {
    /// A stable name for the question, the same from one check to the next.
    var id: String
    /// What is being asked, in plain words.
    var prompt: String
    /// The answers, in the order shown.
    var options: [ReviewOption]
    /// The position the worker recommends, or nil when it recommends none.
    var recommended: Int?
    /// The position selected when the window opens: the recommendation, or what a Setting chose among the offered answers.
    var preselected: Int
    /// A heading shared by several questions (a pairing row names its output track once for every clip); empty when there is none.
    var group = ""
    /// A plain sentence shown under the question (why some answers are not offered, what upmixing cannot do); empty when there is none.
    var note = ""
    /// For a pairing question: the output track (the card) and the clip it belongs to, both counted from 0. Nil for the other questions.
    var row: Int? = nil
    var clip: Int? = nil
}

/// What one run of the join check says, in plain values (the wiring step builds it from the worker's report).
struct JoinReviewCheck: Equatable {
    /// Track pairing questions.
    var pairing: [ReviewQuestion] = []
    /// The output tracks the pairing questions belong to, one card each (empty without a pairing).
    var rows: [ReviewRow] = []
    /// Speaker layout questions.
    var speakers: [ReviewQuestion] = []
    /// Sound format questions.
    var sound: [ReviewQuestion] = []
    /// Every loss of the join, including those of every offered answer (the worker lists the whole set; see `JoinAudioChoice.lossesToAgree`).
    var allLosses: [LossItem] = []
    /// The choice for drift above the limit: "ask" or "keep" (see `JoinSoundDrift`).
    var driftMode = "ask"
    /// The drifts above the limit, as the worker offered them.
    var drift: [JoinSoundDrift.Item] = []
    /// Plain descriptions of each clip whose start moves to an earlier keyframe ("Clip 2 starts at 1:02:03.5 instead of 1:02:05").
    var keyframeStarts: [String] = []
    /// The worker's reason when the join cannot be made at all, or nil.
    var refusal: String?
    /// True when the output is not MKV and MKV would help (so "Use MKV" is offered beside the drift and a refusal).
    var canUseMKV = false
    /// Notices that a track is left out (or, from an older worker that lists no details, every notice). They are shown and agreed to
    /// with the lost details, but they are not details the worker can verify, so they are never sent as agreed items.
    var leftOut: [String] = []
    /// The sentence naming the other join formats that keep every detail, shown with the lost details (empty when none is known).
    var switchLine = ""

    /// Every question of the three question sections, in the order shown.
    var questions: [ReviewQuestion] { pairing + speakers + sound }
}

/// The review window's state: the latest check, the answers, the ticks and which check request is the latest.
struct JoinReviewState: Equatable {
    /// The latest accepted check.
    private(set) var check: JoinReviewCheck
    /// The chosen position for each question, by the question's id.
    private(set) var answers: [String: Int] = [:]
    /// The questions whose answer the person changed (an answer they never touched follows the new recommendation).
    private(set) var changed: Set<String> = []
    /// The ticks that are on.
    private(set) var ticks: Set<JoinReviewTick> = []
    /// The sequence number of the latest check asked for.
    private(set) var requested: Int
    /// The sequence number of the latest check accepted.
    private(set) var received: Int

    /// Opens the window on the first check (sequence number 1), with each recommended or preselected answer chosen.
    init(first check: JoinReviewCheck) {
        self.check = check
        requested = 1
        received = 1
        answers = Self.reconciled(meant: [:], questions: check.questions)
    }

    /// Whether a newer check has been asked for and has not come back yet.
    var isChecking: Bool { received < requested }

    // MARK: What is shown

    /// The sections to show, in order; empty when there is nothing to ask (the join can start without a window).
    var sections: [JoinReviewSection] {
        JoinReviewSection.allCases.filter { section in
            switch section {
            case .pairing: return !check.pairing.isEmpty
            case .speakers: return !check.speakers.isEmpty
            case .sound: return !check.sound.isEmpty
            case .lostDetails: return !lossesToAgree.isEmpty || !check.leftOut.isEmpty
            case .drift: return !check.drift.isEmpty
            case .starts: return !check.keyframeStarts.isEmpty
            }
        }
    }

    /// Whether any question needs the window.
    var isNeeded: Bool { !sections.isEmpty }

    /// Whether the person has something to answer, tick or read as a block: a question, a tick, or a detail that can never be agreed.
    /// A join that has only a "keep with a warning" drift note has none of these, so it starts without a window (the warning goes to the
    /// join box and the Run Log, as before).
    var needsWindow: Bool { !check.questions.isEmpty || !requiredTicks.isEmpty || !neverAgreeable.isEmpty }

    /// The questions of one question section (empty for the other sections).
    func questions(in section: JoinReviewSection) -> [ReviewQuestion] {
        switch section {
        case .pairing: return check.pairing
        case .speakers: return check.speakers
        case .sound: return check.sound
        default: return []
        }
    }

    /// The position chosen for a question (its preselected answer until the person picks another). Nil for a question that is not there.
    func selected(_ questionID: String) -> Int? { answers[questionID] }

    /// The details that will not be kept given the answers chosen now: the join's own, plus those of only the chosen answers.
    var lossesToAgree: [LossItem] {
        // Every offered answer's losses in one list, in the order the questions and their answers are shown.
        let offered = check.questions.flatMap { $0.options.map(\.losses) }
        // The positions of the chosen answers in that list.
        var chosen = Set<Int>()
        var base = 0
        for question in check.questions {
            if let picked = answers[question.id], question.options.indices.contains(picked) { chosen.insert(base + picked) }
            base += question.options.count
        }
        return JoinAudioChoice.lossesToAgree(all: check.allLosses, answers: offered, chosen: chosen)
    }

    /// The details among them that may never be agreed to (the video itself would change). While any exists, Join stays off.
    var neverAgreeable: [LossItem] { lossesToAgree.filter { !$0.canBeAgreed } }

    /// The drifts that need a tick (all of them for "ask", none for "keep").
    var driftToAgree: [JoinSoundDrift.Item] { JoinSoundDrift.itemsToAgree(mode: check.driftMode, offered: check.drift) }

    /// The warning lines shown for drift when the choice is "keep" (no tick).
    var driftWarnings: [String] { JoinSoundDrift.warningLines(mode: check.driftMode, offered: check.drift) }

    /// Whether the drift section offers "Use MKV" (MKV has no drift). It is offered whenever the output is not MKV and there is drift to talk about.
    var driftOffersUseMKV: Bool { !check.drift.isEmpty && check.canUseMKV }

    // MARK: Ticks

    /// The ticks the person must switch on before Join is allowed, in order.
    var requiredTicks: [JoinReviewTick] {
        var needed: [JoinReviewTick] = []
        // Details that will be lost: a tick, unless one may never be agreed (then Join is off anyway).
        if (!lossesToAgree.isEmpty || !check.leftOut.isEmpty) && neverAgreeable.isEmpty { needed.append(.lostDetails) }
        // Drift the person is asked about.
        if !driftToAgree.isEmpty { needed.append(.drift) }
        // A start that moves to a keyframe.
        if !check.keyframeStarts.isEmpty { needed.append(.starts) }
        return needed
    }

    /// Switches one tick on or off. A tick that is not required stays off.
    mutating func setTick(_ tick: JoinReviewTick, on: Bool) {
        if on && requiredTicks.contains(tick) { ticks.insert(tick) } else { ticks.remove(tick) }
    }

    /// What each tick covers, as sorted ids: when it changes the tick must be cleared (D-113).
    private var covered: [JoinReviewTick: [String]] {
        [.lostDetails: (lossesToAgree.map(\.id) + check.leftOut).sorted(), .drift: driftToAgree.map(\.id).sorted(), .starts: check.keyframeStarts.sorted()]
    }

    /// Clears every tick whose list differs from `before`.
    private mutating func clearChanged(from before: [JoinReviewTick: [String]]) {
        let now = covered
        for tick in JoinReviewTick.allCases where before[tick] != now[tick] { ticks.remove(tick) }
        // A tick that is no longer required cannot stay on.
        ticks.formIntersection(requiredTicks)
    }

    // MARK: Answers and checks

    /// Chooses an answer. The window then asks for a new check.
    /// - Returns: the sequence number of the check to run, or nil when nothing changed (an unknown question, a position that is not there, or the same answer).
    mutating func answer(_ questionID: String, option: Int) -> Int? {
        guard let question = check.questions.first(where: { $0.id == questionID }), question.options.indices.contains(option),
              answers[questionID] != option else { return nil }
        let before = covered
        answers[questionID] = option
        changed.insert(questionID)
        clearChanged(from: before)
        requested += 1
        return requested
    }

    /// Asks for a fresh check without changing an answer (for example after Use MKV). Returns the sequence number to run.
    mutating func recheck() -> Int {
        requested += 1
        return requested
    }

    /// Takes a check result.
    /// - Parameters:
    ///   - result: the check.
    ///   - sequence: the number `answer` or `recheck` gave when the check was asked for.
    /// - Returns: true when the result was taken; false when it was stale (not the latest asked for) and so ignored.
    mutating func receive(_ result: JoinReviewCheck, sequence: Int) -> Bool {
        // Only the latest request counts: a slower, older answer must never overwrite a newer one.
        guard sequence == requested, sequence > received else { return false }
        let before = covered
        received = sequence
        // What each earlier answer meant, so a list in a new order keeps the meaning of the answer, not its position.
        var meant: [String: String] = [:]
        for question in check.questions {
            if let picked = answers[question.id], changed.contains(question.id), question.options.indices.contains(picked) { meant[question.id] = question.options[picked].key }
        }
        check = result
        answers = Self.reconciled(meant: meant, questions: result.questions)
        changed = changed.filter { meant[$0] != nil && answers[$0] != nil }
        clearChanged(from: before)
        return true
    }

    /// Takes a check result like `receive`, and also asks for one more check when the answers moved while the list was re-ordered, because the
    /// drift and the Join button were worked out for the answers that were sent, not for these (a chosen sound answer keeps its meaning, but not its place).
    /// - Parameters:
    ///   - result: the check.
    ///   - sequence: the number `answer` or `recheck` gave when the check was asked for.
    ///   - sent: the answers the check was run for.
    /// - Returns: true when the result was taken.
    mutating func receive(_ result: JoinReviewCheck, sequence: Int, sent: [String: Int]) -> Bool {
        guard receive(result, sequence: sequence) else { return false }
        if answers != sent { _ = recheck() }
        return true
    }

    /// Answers for a new set of questions: where the person chose an answer, the same answer (found by its worker number or words, wherever
    /// it now is in the list) if it is still offered; otherwise the new question's preselected answer.
    /// - Parameters:
    ///   - meant: question id → the key of the answer the person chose.
    ///   - questions: the new questions.
    private static func reconciled(meant: [String: String], questions: [ReviewQuestion]) -> [String: Int] {
        var result: [String: Int] = [:]
        for question in questions {
            if let key = meant[question.id], let place = question.options.firstIndex(where: { $0.key == key }) {
                result[question.id] = place
            } else {
                // A preselected position that is not there falls back to the first answer.
                result[question.id] = question.options.indices.contains(question.preselected) ? question.preselected : 0
            }
        }
        return result
    }

    // MARK: Join

    /// Why Join is off, in plain words, or nil when it is on.
    var joinBlocker: String? {
        if let refusal = check.refusal { return refusal }
        if isChecking { return "Checking the clips…" }
        if !neverAgreeable.isEmpty { return LossNotice.notAgreeable }
        let missing = requiredTicks.filter { !ticks.contains($0) }
        if !missing.isEmpty { return missing.count == 1 ? "Tick the box to turn on Join." : "Tick each box to turn on Join." }
        return nil
    }

    /// Whether the Join button is on.
    var joinEnabled: Bool { joinBlocker == nil }

    /// Whether Return may press Join: only when no tick is needed, Join is on and every question is on the answer the worker recommends (D-497).
    var returnApproves: Bool {
        guard requiredTicks.isEmpty, joinEnabled else { return false }
        let all = check.questions
        return JoinAudioChoice.returnApproves(selected: all.map { answers[$0.id] ?? -1 }, recommended: all.map(\.recommended))
    }

    /// What the job is sent with once Join is pressed: the losses and drifts that were ticked and nothing else. Nil while Join is off.
    var approval: (losses: [LossItem], drift: [JoinSoundDrift.Item])? {
        guard joinEnabled else { return nil }
        return (ticks.contains(.lostDetails) ? lossesToAgree : [], ticks.contains(.drift) ? driftToAgree : [])
    }
}
