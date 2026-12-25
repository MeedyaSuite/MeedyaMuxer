// Fixed cases for the refused-join box (src/apple/JoinRefusal.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinRefusal.swift by tests/test_join_refusal.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinRefusalCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // Space: Choose Folder, no Use MKV unless the worker says so.
        let space = JoinRefusalRules.box(reason: "Not enough free space on the disk.", kind: "space", useMKV: false)
        check(space.title == "Not enough free space", "space title")
        check(space.icon == "externaldrive.badge.exclamationmark", "space icon")
        check(space.buttons == [.chooseFolder, .showDetails, .close], "space buttons: \(space.buttons)")
        check(space.defaultButton == .close, "space default is Close")
        check(space.message == "Not enough free space on the disk.", "space message")
        // Format: Use MKV first and it is the default.
        let format = JoinRefusalRules.box(reason: "These clips cannot be joined in MP4. Choose MKV.", kind: "format", useMKV: true)
        check(format.title == "These clips cannot be joined in this format", "format title")
        check(format.buttons == [.useMKV, .showDetails, .close], "format buttons")
        check(format.defaultButton == .useMKV, "format default is Use MKV")
        // Format but the advice does not name MKV (already MKV): no Use MKV.
        check(JoinRefusalRules.box(reason: "x", kind: "format", useMKV: false).buttons == [.showDetails, .close], "format without MKV")
        // Clips and other.
        let clips = JoinRefusalRules.box(reason: "Clip 2 could not be read.", kind: "clips", useMKV: false)
        check(clips.title == "These clips cannot be joined" && clips.icon == "exclamationmark.triangle" && clips.buttons == [.showDetails, .close], "clips")
        let other = JoinRefusalRules.box(reason: "Something odd.", kind: "other", useMKV: false)
        check(other.title == "The join could not be made" && other.buttons == [.showDetails, .close], "other")
        check(JoinRefusalRules.box(reason: "x", kind: "nonsense", useMKV: false) == JoinRefusalRules.box(reason: "x", kind: "other", useMKV: false), "an unknown kind is other")
        check(JoinRefusalRules.box(reason: "x", kind: "", useMKV: false).title == "The join could not be made", "an empty kind is other")
        // Use MKV is offered with space too when the worker says so, after nothing else.
        check(JoinRefusalRules.box(reason: "x", kind: "space", useMKV: true).buttons == [.useMKV, .chooseFolder, .showDetails, .close], "space with MKV")
        // Close is always last and offered.
        for kind in ["space", "format", "clips", "other"] {
            for mkv in [true, false] {
                check(JoinRefusalRules.box(reason: "r", kind: kind, useMKV: mkv).buttons.last == .close, "close last (\(kind), \(mkv))")
            }
        }
        // Reason tidying.
        check(JoinRefusalRules.box(reason: "", kind: "other", useMKV: false).message == JoinRefusalRules.noReason, "empty reason")
        check(JoinRefusalRules.box(reason: "  \n \n", kind: "other", useMKV: false).message == JoinRefusalRules.noReason, "blank reason")
        check(JoinRefusalRules.box(reason: "Line one.\n  Line two.\n", kind: "other", useMKV: false).message == "Line one. Line two.", "lines joined")
        let long = String(repeating: "a", count: 1000)
        let cut = JoinRefusalRules.box(reason: long, kind: "other", useMKV: false).message
        check(cut.count == JoinRefusalRules.longest + 1 && cut.hasSuffix("…"), "a long reason is cut (\(cut.count))")
        // Labels, hints and the spoken text.
        check(JoinRefusalButton.useMKV.label == "Use MKV" && JoinRefusalButton.showDetails.label == "Show Details"
              && JoinRefusalButton.chooseFolder.label == "Choose Folder…" && JoinRefusalButton.close.label == "Close", "labels")
        check([JoinRefusalButton.useMKV, .showDetails, .chooseFolder, .close].allSatisfy { !$0.hint.isEmpty }, "hints")
        check(space.spoken == "Not enough free space. Not enough free space on the disk.", "spoken")

        // Use MKV is offered only when it would change something (D-523).
        check(JoinRefusalRules.offersMKV(workerSaysMKV: true, format: "mp4"), "MKV offered for MP4")
        check(JoinRefusalRules.offersMKV(workerSaysMKV: true, format: "MOV"), "MKV offered for MOV")
        check(!JoinRefusalRules.offersMKV(workerSaysMKV: true, format: "mkv"), "MKV not offered when already MKV")
        check(!JoinRefusalRules.offersMKV(workerSaysMKV: false, format: "mp4"), "MKV not offered when the worker does not say so")
        // The Check Clips line (D-535).
        check(JoinCheckSummary.line(questions: 0, moreMayFollow: false) == "Ready to join.", "ready")
        check(JoinCheckSummary.line(questions: 1, moreMayFollow: false) == "Ready, with 1 question.", "one question")
        check(JoinCheckSummary.line(questions: 2, moreMayFollow: false) == "Ready, with 2 questions.", "two questions")
        check(JoinCheckSummary.line(questions: 1, moreMayFollow: true) == "Ready, with at least 1 question.", "at least one")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
