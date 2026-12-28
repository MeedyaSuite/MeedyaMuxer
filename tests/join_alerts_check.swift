// Fixed cases for the join alerts (src/apple/JoinAlerts.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinAlerts.swift by tests/test_join_alerts.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinAlertsCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // The rule: only when the app is not in front, never after a cancel.
        check(JoinAlerts.shouldAlert(appIsActive: false, cancelled: false), "alert when behind")
        check(!JoinAlerts.shouldAlert(appIsActive: true, cancelled: false), "no alert when in front")
        check(!JoinAlerts.shouldAlert(appIsActive: false, cancelled: true), "no alert after a cancel")
        check(!JoinAlerts.shouldAlert(appIsActive: true, cancelled: true), "no alert in front and cancelled")
        for kind in [JoinAlertKind.needsAnswer, .couldNotBeJoined, .finished] {
            check(JoinAlerts.alert(kind: kind, appIsActive: true, cancelled: false) == nil, "\(kind) silent in front")
            check(JoinAlerts.alert(kind: kind, appIsActive: false, cancelled: true) == nil, "\(kind) silent after a cancel")
            check(JoinAlerts.alert(kind: kind, appIsActive: false, cancelled: false, alreadySent: [kind]) == nil, "\(kind) only once")
            check(JoinAlerts.alert(kind: kind, appIsActive: false, cancelled: false) != nil, "\(kind) posts when behind")
        }
        // A different kind already sent does not stop this one.
        check(JoinAlerts.alert(kind: .finished, appIsActive: false, cancelled: false, alreadySent: [.needsAnswer]) != nil, "other kinds do not block")
        // Needs an answer.
        let ask = JoinAlerts.alert(kind: .needsAnswer, name: "Holiday", appIsActive: false, cancelled: false)
        check(ask?.title == "Your join needs an answer", "ask title")
        check(ask?.body == "Joining “Holiday” is waiting for you in MeedyaMuxer.", "ask body")
        check(ask?.bounce == .untilAttended && ask?.revealPath == nil, "ask bounces until attended")
        check(JoinAlerts.alert(kind: .needsAnswer, appIsActive: false, cancelled: false)?.body == "A join is waiting for you in MeedyaMuxer.", "ask body without a name")
        check(JoinAlerts.alert(kind: .needsAnswer, name: "", appIsActive: false, cancelled: false)?.body == "A join is waiting for you in MeedyaMuxer.", "ask body with an empty name")
        // Could not be joined.
        let failed = JoinAlerts.alert(kind: .couldNotBeJoined, name: "Holiday", reason: "Not enough free space. Free up 3 GB and try again.", appIsActive: false, cancelled: false)
        check(failed?.title == "“Holiday” could not be joined", "failed title")
        check(failed?.body == "Not enough free space.", "failed body is the first sentence")
        check(failed?.bounce == .once, "failed bounces once")
        let bare = JoinAlerts.alert(kind: .couldNotBeJoined, appIsActive: false, cancelled: false)
        check(bare?.title == "Your join could not be joined" && bare?.body == "Open MeedyaMuxer to see why.", "failed without name or reason")
        check(JoinAlerts.shortReason(nil) == nil && JoinAlerts.shortReason("  \n ") == nil, "no reason")
        check(JoinAlerts.shortReason("One\nTwo") == "One Two", "lines joined")
        let cut = JoinAlerts.shortReason(String(repeating: "b", count: 500)) ?? ""
        check(cut.count == JoinAlerts.longest + 1 && cut.hasSuffix("…"), "long reason cut (\(cut.count))")
        // Finished: the saved path is in the notice and can be revealed.
        let done = JoinAlerts.alert(kind: .finished, name: "Holiday.mkv", savedPath: "/Users/me/Movies/Holiday.mkv", appIsActive: false, cancelled: false)
        check(done?.title == "Join finished: “Holiday.mkv”", "finished title")
        check(done?.body == "Saved to /Users/me/Movies/Holiday.mkv", "finished body has the path")
        check(done?.revealPath == "/Users/me/Movies/Holiday.mkv" && done?.bounce == JoinDockBounce.none, "finished can be revealed, no bounce")
        // Finished but the file has gone.
        let gone = JoinAlerts.alert(kind: .finished, savedPath: "/Users/me/Movies/Holiday.mkv", fileExists: false, appIsActive: false, cancelled: false)
        check(gone?.body == "The joined file has gone from /Users/me/Movies/Holiday.mkv. It may have been moved or deleted.", "gone wording")
        check(gone?.revealPath == nil, "nothing to reveal when gone")
        check(JoinAlerts.alert(kind: .finished, appIsActive: false, cancelled: false)?.body == "The joined file was saved.", "finished with no path")
        // Show in Finder.
        check(JoinAlerts.finderAction(fileExists: true, folderExists: true) == .revealFile, "reveal")
        check(JoinAlerts.finderAction(fileExists: false, folderExists: true) == .openFolder, "open folder")
        check(JoinAlerts.finderAction(fileExists: false, folderExists: false) == .nothingToShow, "nothing")
        check(JoinAlerts.goneMessage(path: "/a/b.mkv", folderExists: true) == "The joined file has gone from /a/b.mkv, so its folder is shown instead.", "gone message")
        check(JoinAlerts.goneMessage(path: "/a/b.mkv", folderExists: false) == "The joined file and its folder have gone from /a/b.mkv.", "gone message without folder")
        check(JoinAlerts.showInFinderTitle == "Show in Finder", "button title")

        // Permission: ask lazily, never block, silent when refused.
        check(JoinAlerts.permissionStep(authorized: true, undecided: false) == .post, "allowed posts")
        check(JoinAlerts.permissionStep(authorized: false, undecided: true) == .askThenPost, "first time asks")
        check(JoinAlerts.permissionStep(authorized: false, undecided: false) == .silent, "refused is silent")
        check(JoinAlerts.pathKey == "joinSavedPath" && !JoinAlerts.finishedCategory.isEmpty && !JoinAlerts.showActionID.isEmpty, "keys")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
