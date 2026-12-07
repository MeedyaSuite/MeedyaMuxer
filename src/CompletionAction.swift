// What the Mac does when the whole queue has finished: nothing, unless the person chose sleep, restart or shut down
// (D-149). Pure rules and a countdown, with the system action injected, so that a test never shuts anything down.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits: the queue reports how a run ended as a QueueOutcome. CompletionRules.decide turns the saved
// setting, the outcome, any open work and the macOS permission into "skip, with a reason for the log" or "count
// down". The Countdown struct then counts 60 seconds the person can cancel, and CompletionWords supplies the
// plain-English messages. CountdownWindow, PromptGate and LeftoverOffer are small helpers so that the countdown
// sheet, other questions and the delete-leftovers question never fight each other. Nothing here talks to macOS
// directly: the real sleep/restart/shut-down request (through System Events) is injected by the caller, which is
// what makes every rule testable without touching the machine.
// Swift language reference: https://docs.swift.org/swift-book/documentation/the-swift-programming-language/

// Foundation supplies the basic types used here (String replacing, Set, Double).
import Foundation

/// What the person chose to happen to the Mac when the queue is done, saved as a setting.
///
/// The raw string value is what is stored in the settings store, so the case names must not be renamed without
/// a migration. `Identifiable` lets a picker list the cases; `CaseIterable` gives `allCases` for the list.
enum CompletionChoice: String, CaseIterable, Identifiable {
    // The four possible actions; `nothing` is the safe default.
    case nothing, sleep, restart, shutDown
    // The raw string doubles as the identity needed by Identifiable.
    var id: String { rawValue }

    /// The name shown in the settings menu for this choice.
    var title: String {
        // A switch over an enum must cover every case, so adding a case forces this text to be written.
        switch self {
        case .nothing: return "Do nothing"
        case .sleep: return "Sleep"
        case .restart: return "Restart"
        case .shutDown: return "Shut down"
        }
    }

    /// For "The Mac will … in 60 seconds".
    var verb: String {
        // The phrase that completes a sentence about what the Mac will do.
        switch self {
        case .nothing: return "do nothing"
        case .sleep: return "go to sleep"
        case .restart: return "restart"
        case .shutDown: return "shut down"
        }
    }

    /// The settings key that holds the chosen action.
    static let key = "completion.action"
    /// The settings key for "also act if some jobs failed" (a Bool).
    static let alsoIfFailedKey = "completion.alsoIfFailed"

    /// The setting. Anything unknown is "do nothing": an action is never taken from a damaged value.
    /// - Parameter store: the settings store to read from.
    /// - Returns: the saved choice, or `.nothing` when the key is missing or holds an unknown string.
    static func setting(in store: SettingsStore) -> CompletionChoice {
        // Read the stored object, cast it to String, build the enum from the raw text (nil if unknown), and
        // fall back to `.nothing` with `??`.
        (store.object(forKey: key) as? String).flatMap(CompletionChoice.init(rawValue:)) ?? .nothing
    }

    /// Whether the person ticked "Also if some jobs failed".
    /// - Parameter store: the settings store to read from.
    /// - Returns: the saved Bool, or false (the safe default) when it is missing or not a Bool.
    static func alsoIfFailed(in store: SettingsStore) -> Bool { store.object(forKey: alsoIfFailedKey) as? Bool ?? false }
}

/// How a run of the queue ended, in separate counts, so that no one count can be read as another (D-152).
struct QueueOutcome: Equatable {
    /// Jobs that finished and saved their file.
    var succeeded = 0
    /// Jobs that failed.
    var failures = 0
    /// Jobs that stopped for details the person has to look at; they saved nothing.
    var reviews = 0
    /// The queue was stopped by the person.
    var stopped = false

    /// From the totals the queue keeps: `processed` is every job that ran to its end, successful or not.
    /// - Parameters:
    ///   - processed: jobs that ran to their end, whatever the result.
    ///   - failures: how many of those failed.
    ///   - reviews: how many of those stopped for review.
    ///   - stopped: whether the person stopped the queue.
    init(processed: Int, failures: Int, reviews: Int, stopped: Bool) {
        // Successes are what is left after failures and reviews; max(0, ...) stops a bad total going negative.
        self.succeeded = max(0, processed - failures - reviews)
        // Copy the failure count.
        self.failures = failures
        // Copy the review count.
        self.reviews = reviews
        // Copy the stopped flag.
        self.stopped = stopped
    }

    /// Direct form that sets each count as given (all default to zero or false), used mainly by tests.
    init(succeeded: Int = 0, failures: Int = 0, reviews: Int = 0, stopped: Bool = false) {
        // Store each argument as given.
        self.succeeded = succeeded
        self.failures = failures
        self.reviews = reviews
        self.stopped = stopped
    }
}

/// Whether macOS lets MeedyaMuxer control System Events, which the Mac's sleep, restart and shut down go through. Read
/// without asking the person: asking happens only when they first choose such an action (D-151).
enum AutomationStatus: Equatable {
    /// Not asked yet (or System Events is not running yet): the choices stay available, and the first use asks.
    case notDetermined
    /// macOS has allowed it.
    case granted
    /// The person refused it in Privacy & Security, Automation.
    case denied

    /// The System Settings address that opens the Automation privacy page, so the app can link to it.
    static let settingsAddress = "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"
}

/// Which choices can be made, and why not, given what macOS allows.
enum CompletionAvailability {
    /// Whether a choice can be used. "Do nothing" always can; the others only unless macOS has refused.
    /// - Parameters:
    ///   - choice: the action being considered.
    ///   - status: what macOS currently allows.
    static func isAvailable(_ choice: CompletionChoice, _ status: AutomationStatus) -> Bool {
        // Only a refusal blocks a real action; "not determined" still allows it (the first use asks).
        choice == .nothing || status != .denied
    }

    /// The reason a choice cannot be made, in plain words, or nil.
    static func reason(_ choice: CompletionChoice, _ status: AutomationStatus) -> String? {
        // nil when it is available; otherwise a sentence. "go to " is removed from the verb so it reads
        // "asks the Mac to sleep" rather than "to go to sleep".
        isAvailable(choice, status) ? nil
            : "macOS has not allowed MeedyaMuxer to control System Events, which is how it asks the Mac to \(choice.verb.replacingOccurrences(of: "go to ", with: ""))."
    }

    /// What to show for a saved choice: its title, marked when it cannot be carried out.
    static func label(_ choice: CompletionChoice, _ status: AutomationStatus) -> String {
        // Add "(not available)" so a saved choice that macOS now blocks is not silently hidden.
        isAvailable(choice, status) ? choice.title : "\(choice.title) (not available)"
    }

    /// Where to go to fix a refusal, shown beside the reason.
    static let help = "Allow it in System Settings, Privacy & Security, Automation: turn on System Events under MeedyaMuxer."
}

/// The answer to "should the Mac count down to its action?": skip with a log message, or start the countdown.
enum CompletionDecision: Equatable {
    /// Do nothing; the text is the reason for the log (empty when the person chose "do nothing").
    case skip(String)
    /// Start a countdown for this action.
    case countdown(CompletionChoice)
}

/// The rules that decide whether the Mac acts after the queue (D-149, D-152).
enum CompletionRules {
    /// How long the cancellable countdown lasts, in seconds.
    static let seconds = 60

    /// Whether to count down to an action. `blocker` says what still holds work in the app (a running job, unsaved
    /// chapters, an open editor), or is nil.
    /// - Parameters:
    ///   - choice: the saved action.
    ///   - alsoIfFailed: the "Also if some jobs failed" setting.
    ///   - outcome: how the queue ended.
    ///   - blocker: plain-words reason something still holds work, or nil.
    ///   - permission: what macOS allows; defaults to "not asked yet".
    /// - Returns: `.skip` with a log message, or `.countdown`.
    static func decide(choice: CompletionChoice, alsoIfFailed: Bool, outcome: QueueOutcome, blocker: String?,
                       permission: AutomationStatus = .notDetermined) -> CompletionDecision {
        // The person chose nothing: skip quietly, with no message to log.
        guard choice != .nothing else { return .skip("") }
        // A choice that macOS no longer allows is never swapped for another: nothing is done, and the log says why.
        if let reason = CompletionAvailability.reason(choice, permission) {
            return .skip("Nothing was done after the queue, although \(choice.title) was chosen: \(reason) \(CompletionAvailability.help)")
        }
        // A queue the person stopped is never followed by a shut down.
        if outcome.stopped { return .skip("The queue was stopped, so the Mac was left as it is.") }
        // Unsaved work or an open editor would be lost, so leave the Mac alone and say what is holding it.
        if let blocker { return .skip("The Mac was left as it is, because \(blocker).") }
        // The rule (D-152): at least one job succeeded; a job that needs review always holds it back; a failed job holds
        // it back unless "Also if some jobs failed" is ticked.
        if outcome.succeeded == 0 { return .skip("No job succeeded, so the Mac was left as it is.") }
        // A job waiting for the person's review means they should look at it before the Mac goes away.
        if outcome.reviews > 0 { return .skip("A job needs your review, so the Mac was left as it is.") }
        // Failures hold it back unless the setting allows acting anyway.
        if outcome.failures > 0 && !alsoIfFailed {
            return .skip("Some jobs failed, so the Mac was left as it is. (Settings can allow it.)")
        }
        // Every rule passed: count down (the person can still cancel).
        return .countdown(choice)
    }
}

/// A countdown the person can cancel, driven by a clock that is handed in.
struct Countdown: Equatable {
    /// Where the countdown is.
    enum State: Equatable {
        /// Still waiting; the number is whole seconds left.
        case counting(Int)
        /// Time ran out (or "Do It Now"): the action may be carried out.
        case due
        /// The person cancelled.
        case cancelled
    }

    /// The action this countdown will lead to.
    let choice: CompletionChoice
    /// The clock reading (seconds) when it began.
    private let started: Double
    /// The total wait in seconds.
    private let length: Int
    /// Current state; only this type can change it (`private(set)`).
    private(set) var state: State

    /// Starts a countdown.
    /// - Parameters:
    ///   - choice: the action to take at the end.
    ///   - now: the current clock reading in seconds (injected so tests control time).
    ///   - seconds: the length; defaults to 60.
    init(choice: CompletionChoice, now: Double, seconds: Int = CompletionRules.seconds) {
        // Remember the action.
        self.choice = choice
        // Remember when it began.
        started = now
        // Remember how long it lasts.
        length = seconds
        // Begin with the full time left.
        state = .counting(seconds)
    }

    /// Time only moves forward: a clock set back does not extend the wait, and one set far ahead does not skip it, because
    /// the wait is counted in whole ticks of at most a few seconds.
    /// - Parameter now: the current clock reading in seconds.
    mutating func tick(now: Double) {
        // Only a counting countdown changes; due and cancelled are final.
        guard case .counting = state else { return }
        // Seconds elapsed, held between 0 and the full length.
        let passed = min(max(now - started, 0), Double(length))
        // Whole seconds left; Int() drops the fraction, so a part-second still counts as elapsed.
        let left = length - Int(passed)
        // Zero left means due; otherwise keep counting with the new number.
        state = left <= 0 ? .due : .counting(left)
        // NOTE: elapsed time is recomputed from `started` on every tick, so a clock set back after the start does
        // lengthen the wait (the comment above says it does not). A clock set far ahead can end it at once.
    }

    /// Stops the countdown if it is still counting.
    mutating func cancel() {
        // A countdown that is already due cannot be cancelled afterwards.
        if case .counting = state { state = .cancelled }
    }

    /// "Do It Now": the person chose not to wait.
    mutating func now() {
        // Jump straight to due, but only from counting.
        if case .counting = state { state = .due }
    }
}

/// What the system said when asked.
enum SystemActionResult: Equatable {
    /// The request was sent.
    case done
    /// The person has not allowed MeedyaMuxer to control System Events (Privacy, Automation).
    case notAllowed
    /// macOS declined or something stopped it, in plain words.
    case failed(String)
}

/// The plain-English messages for the countdown and for what happened after it.
enum CompletionWords {
    /// The line shown while counting.
    /// - Parameters:
    ///   - choice: the action pending.
    ///   - left: whole seconds remaining.
    static func countdown(_ choice: CompletionChoice, left: Int) -> String {
        // "second" or "seconds" depending on whether exactly one second is left.
        "All queued jobs finished. The Mac will \(choice.verb) in \(left) second\(left == 1 ? "" : "s"). Cancel to stop it."
    }

    /// The log line after the request was made.
    /// - Parameters:
    ///   - choice: the action requested.
    ///   - result: what the system answered.
    static func result(_ choice: CompletionChoice, _ result: SystemActionResult) -> String {
        // One message per outcome; each ends with what state things were left in.
        switch result {
        case .done:
            // "go to " is removed so it reads "Asked macOS to sleep".
            return "Asked macOS to \(choice.verb.replacingOccurrences(of: "go to ", with: "")). macOS asks other apps to save first."
        case .notAllowed:
            // Tells the person exactly where to grant permission and that nothing happened.
            return "macOS did not allow MeedyaMuxer to \(choice.verb.replacingOccurrences(of: "go to ", with: "")) the Mac. "
                + "Allow it in System Settings, Privacy & Security, Automation (MeedyaMuxer, System Events), then try again. "
                + "Nothing was done."
        case .failed(let reason):
            // Includes the system's own reason text.
            return "The Mac did not \(choice.verb.replacingOccurrences(of: "go to ", with: "")): \(reason). Nothing else was changed."
        }
    }
}

/// How a countdown ended. Only an explicit "go" is go: a closed window, a stop, an abort or any other answer is a
/// cancel, so that nothing but the countdown's own button or its own time running out can act (D-152).
enum CountdownEnding: Equatable {
    /// `noWindow` and `busy` are not cancels by the person: the countdown could not be shown, so nothing was asked and
    /// nothing is done, and the log must not say anybody cancelled.
    case go, cancelled, noWindow, busy

    /// Turns the sheet's answer code into an ending.
    /// - Parameters:
    ///   - response: the code the sheet returned.
    ///   - goResponses: the codes that mean "go" (the countdown's own button and its timeout).
    /// - Returns: `.go` only for a listed code; everything else is `.cancelled`.
    static func ending(response: Int, goResponses: Set<Int>) -> CountdownEnding { goResponses.contains(response) ? .go : .cancelled }
}

/// Finds the window the countdown sheet is shown on. A hidden app and a minimised window are brought back first, because
/// a person who started the queue and walked away is exactly who this is for. Only when no window can be found is there
/// none (D-152, the re-check of 6 December 2026).
enum CountdownWindow {
    /// Finds a window that can show the sheet, un-hiding the app and restoring minimised windows first.
    ///
    /// Generic over the window type `W` and takes closures for every window action, so a test can pass plain
    /// values instead of real AppKit windows (https://docs.swift.org/swift-book/documentation/the-swift-programming-language/generics/).
    /// - Parameters:
    ///   - appIsHidden: whether the app is hidden.
    ///   - unhide: shows the app again.
    ///   - windows: lists the app's windows (called again after restoring, to see the new state).
    ///   - isMinimised: whether a window is minimised.
    ///   - restore: brings a minimised window back.
    ///   - canShowSheet: whether a window can host a sheet.
    /// - Returns: the first usable window, or nil when there is none.
    static func find<W>(appIsHidden: Bool, unhide: () -> Void, windows: () -> [W],
                        isMinimised: (W) -> Bool, restore: (W) -> Void, canShowSheet: (W) -> Bool) -> W? {
        // A hidden app has no visible window to attach the sheet to.
        if appIsHidden { unhide() }
        // `for ... where` runs the body only for minimised windows.
        for window in windows() where isMinimised(window) { restore(window) }
        // Ask for the list again because restoring changed it, then take the first window able to show a sheet.
        return windows().first(where: canShowSheet)
    }

    /// The log line for a countdown that did not end in go.
    static func words(_ ending: CountdownEnding) -> String {
        // One message per ending; "go" needs none.
        switch ending {
        case .go: return ""
        case .cancelled: return "Cancelled: the Mac was left as it is."
        case .noWindow: return "No window could be shown for the countdown, so the Mac was left as it is."
        case .busy: return "Another question was open, so the countdown was not shown and the Mac was left as it is."
        }
    }
}

/// One thing at a time may ask the person a question. The countdown holds the gate while it is showing, and a question
/// that arrives meanwhile waits, so no question can be answered by the countdown or the other way round.
final class PromptGate {
    /// The name of whoever is asking now, or nil when nobody is. Readable outside, changeable only here.
    private(set) var active: String?

    /// True when the caller may now ask; false when something else is being asked.
    /// - Parameter name: who is asking (kept so `end` can check the same asker closes it).
    func begin(_ name: String) -> Bool {
        // Someone else already holds the gate.
        guard active == nil else { return false }
        // Take the gate.
        active = name
        // The caller may ask.
        return true
    }

    /// Gives the gate back, but only if `name` is the one holding it.
    /// - Parameter name: the asker that is finished.
    func end(_ name: String) {
        // The name check stops a late call from a different asker releasing someone else's question.
        if active == name { active = nil }
    }
}

/// What a question that deletes anything may be answered by: only a person, through the offer's own answer.
struct LeftoverOffer {
    /// The person's answer. Nothing but an explicit "Move to Trash" returns true.
    let ask: () -> Bool
    /// Moves the leftovers to the Trash (injected, so tests do not touch files).
    let trash: () -> Void

    /// Asks, and trashes only on a clear yes.
    func run() {
        // Anything other than true, including a closed window, leaves the files alone.
        if ask() { trash() }
    }
}
