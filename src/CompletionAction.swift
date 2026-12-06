// What the Mac does when the whole queue has finished: nothing, unless the person chose sleep, restart or shut down
// (D-149). Pure rules and a countdown, with the system action injected, so that a test never shuts anything down.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

enum CompletionChoice: String, CaseIterable, Identifiable {
    case nothing, sleep, restart, shutDown
    var id: String { rawValue }

    var title: String {
        switch self {
        case .nothing: return "Do nothing"
        case .sleep: return "Sleep"
        case .restart: return "Restart"
        case .shutDown: return "Shut down"
        }
    }

    /// For "The Mac will … in 60 seconds".
    var verb: String {
        switch self {
        case .nothing: return "do nothing"
        case .sleep: return "go to sleep"
        case .restart: return "restart"
        case .shutDown: return "shut down"
        }
    }

    static let key = "completion.action"
    static let alsoIfFailedKey = "completion.alsoIfFailed"

    /// The setting. Anything unknown is "do nothing": an action is never taken from a damaged value.
    static func setting(in store: SettingsStore) -> CompletionChoice {
        (store.object(forKey: key) as? String).flatMap(CompletionChoice.init(rawValue:)) ?? .nothing
    }

    static func alsoIfFailed(in store: SettingsStore) -> Bool { store.object(forKey: alsoIfFailedKey) as? Bool ?? false }
}

/// How a run of the queue ended.
struct QueueOutcome: Equatable {
    var completed = 0
    var failures = 0
    /// Jobs that stopped for details to review (nothing was saved by them).
    var reviews = 0
    var stopped = false
}

/// Whether macOS lets MeedyaMuxer control System Events, which the Mac's sleep, restart and shut down go through. Read
/// without asking the person: asking happens only when they first choose such an action (D-150).
enum AutomationStatus: Equatable {
    /// Not asked yet (or System Events is not running yet): the choices stay available, and the first use asks.
    case notDetermined
    case granted
    case denied

    static let settingsAddress = "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
}

/// Which choices can be made, and why not, given what macOS allows.
enum CompletionAvailability {
    static func isAvailable(_ choice: CompletionChoice, _ status: AutomationStatus) -> Bool {
        choice == .nothing || status != .denied
    }

    /// The reason a choice cannot be made, in plain words, or nil.
    static func reason(_ choice: CompletionChoice, _ status: AutomationStatus) -> String? {
        isAvailable(choice, status) ? nil
            : "macOS has not allowed MeedyaMuxer to control System Events, which is how it asks the Mac to \(choice.verb.replacingOccurrences(of: "go to ", with: ""))."
    }

    /// What to show for a saved choice: its title, marked when it cannot be carried out.
    static func label(_ choice: CompletionChoice, _ status: AutomationStatus) -> String {
        isAvailable(choice, status) ? choice.title : "\(choice.title) (not available)"
    }

    static let help = "Allow it in System Settings, Privacy & Security, Automation: turn on System Events under MeedyaMuxer."
}

enum CompletionDecision: Equatable {
    case skip(String)
    case countdown(CompletionChoice)
}

enum CompletionRules {
    static let seconds = 60

    /// Whether to count down to an action. `blocker` says what still holds work in the app (a running job, unsaved
    /// chapters, an open editor), or is nil.
    static func decide(choice: CompletionChoice, alsoIfFailed: Bool, outcome: QueueOutcome, blocker: String?,
                       permission: AutomationStatus = .notDetermined) -> CompletionDecision {
        guard choice != .nothing else { return .skip("") }
        // A choice that macOS no longer allows is never swapped for another: nothing is done, and the log says why.
        if let reason = CompletionAvailability.reason(choice, permission) {
            return .skip("Nothing was done after the queue, although \(choice.title) was chosen: \(reason) \(CompletionAvailability.help)")
        }
        if outcome.stopped { return .skip("The queue was stopped, so the Mac was left as it is.") }
        if let blocker { return .skip("The Mac was left as it is, because \(blocker).") }
        if outcome.completed == 0 { return .skip("Nothing was finished, so the Mac was left as it is.") }
        if (outcome.failures > 0 || outcome.reviews > 0) && !alsoIfFailed {
            return .skip("Some jobs did not finish, so the Mac was left as it is. (Settings can allow it.)")
        }
        return .countdown(choice)
    }
}

/// A countdown the person can cancel, driven by a clock that is handed in.
struct Countdown: Equatable {
    enum State: Equatable {
        case counting(Int)
        case due
        case cancelled
    }

    let choice: CompletionChoice
    private let started: Double
    private let length: Int
    private(set) var state: State

    init(choice: CompletionChoice, now: Double, seconds: Int = CompletionRules.seconds) {
        self.choice = choice
        started = now
        length = seconds
        state = .counting(seconds)
    }

    /// Time only moves forward: a clock set back does not extend the wait, and one set far ahead does not skip it, because
    /// the wait is counted in whole ticks of at most a few seconds.
    mutating func tick(now: Double) {
        guard case .counting = state else { return }
        let passed = min(max(now - started, 0), Double(length))
        let left = length - Int(passed)
        state = left <= 0 ? .due : .counting(left)
    }

    mutating func cancel() {
        if case .counting = state { state = .cancelled }
    }

    /// "Do It Now": the person chose not to wait.
    mutating func now() {
        if case .counting = state { state = .due }
    }
}

/// What the system said when asked.
enum SystemActionResult: Equatable {
    case done
    /// The person has not allowed MeedyaMuxer to control System Events (Privacy, Automation).
    case notAllowed
    /// macOS declined or something stopped it, in plain words.
    case failed(String)
}

enum CompletionWords {
    static func countdown(_ choice: CompletionChoice, left: Int) -> String {
        "All queued jobs finished. The Mac will \(choice.verb) in \(left) second\(left == 1 ? "" : "s"). Cancel to stop it."
    }

    static func result(_ choice: CompletionChoice, _ result: SystemActionResult) -> String {
        switch result {
        case .done:
            return "Asked macOS to \(choice.verb.replacingOccurrences(of: "go to ", with: "")). macOS asks other apps to save first."
        case .notAllowed:
            return "macOS did not allow MeedyaMuxer to \(choice.verb.replacingOccurrences(of: "go to ", with: "")) the Mac. "
                + "Allow it in System Settings, Privacy & Security, Automation (MeedyaMuxer, System Events), then try again. "
                + "Nothing was done."
        case .failed(let reason):
            return "The Mac did not \(choice.verb.replacingOccurrences(of: "go to ", with: "")): \(reason). Nothing else was changed."
        }
    }
}
