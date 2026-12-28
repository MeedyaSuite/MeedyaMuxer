// When a join tells the person something while another app is in front, and what it says (D-538, #700).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rule and the words. Nothing here posts a notification or bounces the Dock icon: the wiring step (UserNotifications and
// NSApplication.requestUserAttention, in the App file) asks `JoinAlerts.alert` and does what it says. tests/join_alerts_check.swift runs
// every case with no window (built by tests/test_join_alerts.py).

import Foundation

/// The three things a join can need the person's attention for.
enum JoinAlertKind: Equatable, Hashable {
    /// The join is waiting for the person to answer a question (the review window).
    case needsAnswer
    /// The join was refused or failed.
    case couldNotBeJoined
    /// The join finished and the file was saved.
    case finished
}

/// How the Dock icon should bounce.
enum JoinDockBounce: Equatable {
    /// Not at all.
    case none
    /// Bounce until the person comes to the app (a question is waiting).
    case untilAttended
    /// Bounce once (something failed).
    case once
}

/// One notification to post.
struct JoinAlert: Equatable {
    /// Which kind of alert it is.
    let kind: JoinAlertKind
    /// The notification's heading.
    let title: String
    /// The notification's text.
    let body: String
    /// How the Dock icon bounces with it.
    let bounce: JoinDockBounce
    /// The saved file's path for a finished join, so a "Show in Finder" button can reveal it; nil otherwise.
    let revealPath: String?
}

/// What "Show in Finder" does for a finished join.
enum JoinFinderAction: Equatable {
    /// Reveal the saved file in a Finder window.
    case revealFile
    /// The file has gone but its folder is there: open the folder instead.
    case openFolder
    /// Neither is there: say so and open nothing.
    case nothingToShow
}

/// What to do about macOS permission when an alert is due.
enum JoinPermissionStep: Equatable {
    /// Permission is given: post the notification.
    case post
    /// The person has not been asked yet: ask now (the first time an alert would show), then post if they agree.
    case askThenPost
    /// Permission was refused: post nothing; the Dock bounce alone says it.
    case silent
}

/// The rules, grouped in one caseless enum so no value is made by mistake.
enum JoinAlerts {
    /// The longest reason put in a notification, in characters.
    static let longest = 140

    /// Whether to alert at all: only when the app is not in front, and never after the person cancelled.
    /// - Parameters:
    ///   - appIsActive: true when MeedyaMuxer is the app in front.
    ///   - cancelled: true when the person cancelled this join (nothing is said about a join they stopped).
    static func shouldAlert(appIsActive: Bool, cancelled: Bool) -> Bool { !appIsActive && !cancelled }

    /// The alert for an event, or nil when nothing should be said.
    /// - Parameters:
    ///   - kind: what happened.
    ///   - name: the joined file's name (or nil), used in the heading.
    ///   - reason: for a failure, the plain reason (or nil).
    ///   - savedPath: for a finished join, the saved file's full path.
    ///   - fileExists: for a finished join, whether the saved file is still there when the alert is made.
    ///   - appIsActive: true when MeedyaMuxer is the app in front.
    ///   - cancelled: true when the person cancelled this join.
    ///   - alreadySent: the kinds already posted for this join, so each is posted once.
    static func alert(kind: JoinAlertKind, name: String? = nil, reason: String? = nil, savedPath: String? = nil, fileExists: Bool = true,
                      appIsActive: Bool, cancelled: Bool, alreadySent: Set<JoinAlertKind> = []) -> JoinAlert? {
        // Silent in front of the person, after a cancel, and for a kind already said.
        guard shouldAlert(appIsActive: appIsActive, cancelled: cancelled), !alreadySent.contains(kind) else { return nil }
        // The name, when there is one, quoted.
        let quoted = name.flatMap { $0.isEmpty ? nil : "“\($0)”" }
        switch kind {
        case .needsAnswer:
            return JoinAlert(kind: kind, title: "Your join needs an answer",
                             body: quoted.map { "Joining \($0) is waiting for you in MeedyaMuxer." } ?? "A join is waiting for you in MeedyaMuxer.",
                             bounce: .untilAttended, revealPath: nil)
        case .couldNotBeJoined:
            return JoinAlert(kind: kind, title: quoted.map { "\($0) could not be joined" } ?? "Your join could not be joined",
                             body: shortReason(reason) ?? "Open MeedyaMuxer to see why.", bounce: .once, revealPath: nil)
        case .finished:
            // The saved path is part of the notice, so the person knows where the file went even without opening the app.
            let title = quoted.map { "Join finished: \($0)" } ?? "Join finished"
            guard let savedPath, !savedPath.isEmpty else { return JoinAlert(kind: kind, title: title, body: "The joined file was saved.", bounce: .none, revealPath: nil) }
            return fileExists
                ? JoinAlert(kind: kind, title: title, body: "Saved to \(savedPath)", bounce: .none, revealPath: savedPath)
                : JoinAlert(kind: kind, title: title, body: "The joined file has gone from \(savedPath). It may have been moved or deleted.", bounce: .none, revealPath: nil)
        }
    }

    /// The first sentence of a reason, cut to fit a notification; nil when there is no reason.
    static func shortReason(_ reason: String?) -> String? {
        // Tidy the text into one line.
        let line = (reason ?? "").split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }.joined(separator: " ")
        if line.isEmpty { return nil }
        // Up to the end of the first sentence (a full stop followed by a space), when that is short enough.
        let first = line.range(of: ". ").map { String(line[..<$0.lowerBound]) + "." } ?? line
        return first.count > longest ? String(first.prefix(longest)).trimmingCharacters(in: .whitespaces) + "…" : first
    }

    /// What "Show in Finder" does, given what is still there.
    /// - Parameters:
    ///   - fileExists: the saved file is there.
    ///   - folderExists: the folder it was saved in is there.
    static func finderAction(fileExists: Bool, folderExists: Bool) -> JoinFinderAction {
        fileExists ? .revealFile : (folderExists ? .openFolder : .nothingToShow)
    }

    /// The sentence to show when "Show in Finder" is pressed for a file that has gone. Input: the saved path and whether its folder is there.
    static func goneMessage(path: String, folderExists: Bool) -> String {
        folderExists ? "The joined file has gone from \(path), so its folder is shown instead." : "The joined file and its folder have gone from \(path)."
    }

    /// What to do about notification permission, given what macOS says. A job never waits on this: the Dock bounce happens either way.
    /// - Parameters:
    ///   - authorized: macOS has allowed notifications (fully or provisionally).
    ///   - undecided: macOS has not been asked yet.
    static func permissionStep(authorized: Bool, undecided: Bool) -> JoinPermissionStep {
        authorized ? .post : (undecided ? .askThenPost : .silent)
    }

    /// The key under which a finished notice carries the saved file's path, so the Show in Finder button can find it.
    static let pathKey = "joinSavedPath"
    /// The notification category of a finished notice (it carries the Show in Finder button).
    static let finishedCategory = "meedyamuxer.join.finished"
    /// The identifier of the Show in Finder action.
    static let showActionID = "meedyamuxer.join.showInFinder"

    /// The title of the action button on a finished notice.
    static let showInFinderTitle = "Show in Finder"
}
