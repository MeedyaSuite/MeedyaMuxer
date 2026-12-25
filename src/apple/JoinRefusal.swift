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

    /// The words on the button.
    var label: String {
        switch self {
        case .useMKV: return "Use MKV"
        case .showDetails: return "Show Details"
        case .chooseFolder: return "Choose Folder…"
        case .close: return "Close"
        }
    }

    /// The sentence VoiceOver adds to the button, saying what it will do.
    var hint: String {
        switch self {
        case .useMKV: return "Changes the output to MKV and checks the clips again."
        case .showDetails: return "Opens the Run Log."
        case .chooseFolder: return "Lets you choose another folder to save the joined file in."
        case .close: return "Closes this message."
        }
    }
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

    /// The button Return presses: Use MKV when it is offered (it fixes the problem), otherwise Close. Escape always closes.
    var defaultButton: JoinRefusalButton { buttons.contains(.useMKV) ? .useMKV : .close }

    /// What VoiceOver reads for the whole box: the heading, then the reason.
    var spoken: String { "\(title). \(message)" }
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
    static func box(reason: String, kind: String, useMKV: Bool) -> JoinRefusalBox {
        // The reason, with stray spaces and line breaks tidied and cut short when very long.
        let tidy = reason.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }.joined(separator: " ")
        let message = tidy.isEmpty ? noReason : (tidy.count > longest ? String(tidy.prefix(longest)).trimmingCharacters(in: .whitespaces) + "…" : tidy)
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
