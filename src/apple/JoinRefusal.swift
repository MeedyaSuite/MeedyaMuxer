// What the box in the Joining tab says and offers when a join is refused (D-539, D-523, #701).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure mapping. The worker's refusal line (`MEEDYA_JOIN_REFUSED=` with `reason`, `kind` and `useMKV`, see `join_refusal_line` in
// src/engine/remux_helper.py) goes in; a title, an icon name, the plain reason and the buttons that fit come out. Nothing here draws
// a window: tests/join_refusal_check.swift runs every case with no window (built by tests/test_join_refusal.py).
//
// What the buttons do is the wiring step's job: "Use MKV" switches Output to MKV and re-checks at once, keeping the clips, trims and name
// (D-523); "Show Details" opens the Run Log; "Choose Folder…" lets the person pick another place to save; "Close" dismisses the box.

import Foundation

/// A button of the refusal box.
enum JoinRefusalButton: Equatable {
    /// Switch Output to MKV and re-check at once (D-523).
    case useMKV
    /// Open the Run Log at the refusal.
    case showDetails
    /// Choose another folder to save into (only for a refusal about free space).
    case chooseFolder
    /// Dismiss the box.
    case close
    /// Stop trimming this clip (counted from 1) and check again (D-566).
    case useWholeClip(clip: Int)
    /// Take this clip (counted from 1) out of the list and check again (D-566).
    case removeClip(clip: Int)

    /// The words on the button.
    var label: String {
        switch self {
        case .useMKV: return "Use MKV"
        case .showDetails: return "Show Details"
        case .chooseFolder: return "Choose Folder…"
        case .close: return "Close"
        case .useWholeClip(let clip): return "Use Whole Clip \(clip)"
        case .removeClip(let clip): return "Remove Clip \(clip)"
        }
    }

    /// The sentence VoiceOver adds to the button, saying what it will do.
    var hint: String {
        switch self {
        case .useMKV: return "Changes the output to MKV and checks the clips again."
        case .showDetails: return "Opens the Run Log."
        case .chooseFolder: return "Lets you choose another folder to save the joined file in."
        case .close: return "Closes this message."
        case .useWholeClip(let clip): return "Stops trimming clip \(clip), so all of it is joined, and checks the clips again."
        case .removeClip(let clip): return "Takes clip \(clip) out of the list and checks the clips again."
        }
    }
}

/// One thing that stops the join, as the box lists it (built from the worker's `blockers`, D-566).
struct JoinRefusalItem: Equatable {
    /// The plain sentence.
    let reason: String
    /// The worker's word for the sort of trouble.
    let kind: String
    /// The fixes this app can apply to it, in the order shown (Use MKV, Use Whole Clip, Remove Clip, Choose Folder…).
    let fixes: [JoinRefusalButton]
}

/// One numbered line of the box when several things stop the join, with its own buttons.
struct JoinRefusalLineItem: Equatable {
    /// Counted from 1.
    let number: Int
    /// The sentence, cut to the length limit.
    let message: String
    /// The buttons that fix this one thing.
    let buttons: [JoinRefusalButton]
    /// What VoiceOver reads for the line.
    var spoken: String { "Problem \(number). \(message)" }
}

/// What the box shows.
struct JoinRefusalBox: Equatable {
    /// The short heading.
    let title: String
    /// The name of an SF Symbol shown beside the heading (https://developer.apple.com/sf-symbols/).
    let icon: String
    /// The plain reason, in a few lines.
    let message: String
    /// The buttons in the order shown, left to right; the last is always Close.
    let buttons: [JoinRefusalButton]
    /// When two or more things stop the join, each of them on a numbered line with its own buttons; empty otherwise.
    var items: [JoinRefusalLineItem] = []

    /// The button Return presses: Use MKV when it is offered (it fixes the problem), otherwise Close. Escape always closes.
    var defaultButton: JoinRefusalButton { buttons.contains(.useMKV) ? .useMKV : .close }

    /// What VoiceOver reads for the whole box: the heading, then the reason (and each numbered problem).
    var spoken: String { ([ "\(title). \(message)" ] + items.map(\.spoken)).joined(separator: " ") }
}

/// The rules, grouped in one caseless enum so no value is made by mistake.
enum JoinRefusalRules {
    /// The longest reason shown, so one odd line cannot fill the tab; the Run Log holds the whole text.
    static let longest = 400

    /// The sentence shown when the worker gave no reason.
    static let noReason = "The clips could not be joined. Choose Show Details to see why."

    /// The box for a refused join.
    /// - Parameters:
    ///   - reason: the worker's plain reason (it may be empty).
    ///   - kind: the worker's word for the sort of refusal: "space", "format", "clips" or anything else (treated as "other").
    ///   - useMKV: true when the output is not MKV and the worker's advice names MKV, so one click can switch.
    ///   - items: everything that stops the join, from the worker's `blockers` (D-566). With two or more, each gets its own numbered line and
    ///     buttons; with one, its fixes join the box's buttons; with none the box is as it always was.
    static func box(reason: String, kind: String, useMKV: Bool, items: [JoinRefusalItem] = []) -> JoinRefusalBox {
        // The reason, with stray spaces and line breaks tidied and cut short when very long.
        func tidied(_ text: String) -> String {
            let tidy = text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }.joined(separator: " ")
            return tidy.isEmpty ? noReason : (tidy.count > longest ? String(tidy.prefix(longest)).trimmingCharacters(in: .whitespaces) + "…" : tidy)
        }
        // Several problems: a numbered line for each, every line with its own buttons. The length limit applies to each line, not the list.
        if items.count >= 2 {
            let lines = items.enumerated().map { JoinRefusalLineItem(number: $0.offset + 1, message: tidied($0.element.reason), buttons: $0.element.fixes) }
            return JoinRefusalBox(title: "\(items.count) things stop this join", icon: "exclamationmark.triangle",
                                  message: "Use the buttons beside each one. The clips are checked again after each fix.",
                                  buttons: [.showDetails, .close], items: lines)
        }
        let message = tidied(reason)
        // Heading and icon by kind.
        let title: String, icon: String
        switch kind {
        case "space": title = "Not enough free space"; icon = "externaldrive.badge.exclamationmark"
        case "format": title = "These clips cannot be joined in this format"; icon = "film.stack"
        case "clips": title = "These clips cannot be joined"; icon = "exclamationmark.triangle"
        default: title = "The join could not be made"; icon = "exclamationmark.octagon"
        }
        // Buttons that fit: Use MKV only when the worker said it helps; Choose Folder only for space.
        var buttons: [JoinRefusalButton] = []
        if useMKV { buttons.append(.useMKV) }
        // A single problem's own fixes (a clip to use whole or to remove), after Use MKV.
        for fix in items.first?.fixes ?? [] where fix != .useMKV && fix != .chooseFolder && !buttons.contains(fix) { buttons.append(fix) }
        if kind == "space" { buttons.append(.chooseFolder) }
        buttons.append(.showDetails)
        buttons.append(.close)
        return JoinRefusalBox(title: title, icon: icon, message: message, buttons: buttons)
    }

    /// Whether the box offers "Use MKV": only when the worker said MKV would help AND the Output is not already MKV (a button that changes nothing is never shown).
    /// - Parameters:
    ///   - workerSaysMKV: the refusal line's `useMKV`.
    ///   - format: the Output format the join was checked with ("mkv", "mp4" or "mov").
    static func offersMKV(workerSaysMKV: Bool, format: String) -> Bool { workerSaysMKV && format.lowercased() != "mkv" }
}

/// The one line "Check Clips" ends in (D-535) when the check finds no refusal; a refusal opens the refusal box instead.
enum JoinCheckSummary {
    /// The line for a check that was made.
    /// - Parameters:
    ///   - questions: how many questions the join would ask (the review's questions, plus one for a pairing or speaker question that is still waiting).
    ///   - moreMayFollow: true when a pairing or speaker question was still waiting, so more questions may follow it; the count is then a minimum.
    static func line(questions: Int, moreMayFollow: Bool) -> String {
        if questions <= 0 { return "Ready to join." }
        let word = questions == 1 ? "question" : "questions"
        return moreMayFollow ? "Ready, with at least \(questions) \(word)." : "Ready, with \(questions) \(word)."
    }
}
