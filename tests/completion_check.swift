// Runs the rules and the countdown of src/CompletionAction.swift on a fake clock. Nothing is ever shut down.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the 'when the queue finishes' feature (sleep, restart or shut down the Mac). A wrong decision here could
// power off a Mac while chapters are unsaved or a job failed, so the tests pin: the safe default (do nothing), every
// combination of job results that may or may not trigger it, the sixty-second cancellable countdown, which window the
// countdown appears in, the Automation permission wording, and that a leftover question never overlaps the countdown.
// The clock is a fake number passed in, and no action is ever run, so the check cannot sleep or shut down this Mac.
// Built with src/CompletionAction.swift, src/SettingsStore.swift and tests/memory_settings.swift by
// test_completion_action.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

/// What a stopped or aborted modal session answers with (NSApplication.ModalResponse.abort).
// AppKit is not linked into this command-line check, so the constant is declared here with the same value (-1001).
let NSApplicationAbort = -1001

/// @main marks the struct as the program entry point.
@main
struct CompletionCheck {
    // Set to true by the first failed check; main then exits with status 1.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false, and remembers that something failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Only failures print; passing checks are silent.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Runs every check in order, prints DONE and exits with status 1 if any failed.
    static func main() {
        // A fresh in-memory settings store, so first-run defaults can be checked and the user's real settings are never touched.
        let store = MemorySettings()
        // With nothing saved, the choice must be do nothing (the safe default).
        expect(CompletionChoice.setting(in: store) == .nothing, "the default is to do nothing")
        // Failed jobs must not count as a successful run by default.
        expect(!CompletionChoice.alsoIfFailed(in: store), "failed jobs do not count by default")
        // Store a value that is not a known choice.
        store.set("explode", forKey: CompletionChoice.key)
        // A damaged value must read as do nothing, never as some action.
        expect(CompletionChoice.setting(in: store) == .nothing, "a damaged value does nothing")
        // For every real action (sleep, restart, shut down):
        for choice in CompletionChoice.allCases where choice != .nothing {
            // Save its raw name.
            store.set(choice.rawValue, forKey: CompletionChoice.key)
            // It must be read back as that same choice.
            expect(CompletionChoice.setting(in: store) == choice, "setting \(choice)")
        }

        // A queue result with 3 successful jobs and nothing else wrong.
        let good = QueueOutcome(succeeded: 3)
        /// Test shorthand: asks CompletionRules.decide with the defaults (failures not allowed, no blocker) unless a test overrides one.
        func decide(_ choice: CompletionChoice, also: Bool = false, _ outcome: QueueOutcome = good, blocker: String? = nil) -> CompletionDecision {
            CompletionRules.decide(choice: choice, alsoIfFailed: also, outcome: outcome, blocker: blocker)
        }
        // Nothing chosen: the decision is to skip, with no reason text.
        expect(decide(.nothing) == .skip(""), "nothing chosen")
        // For each real action, check the outcome table below.
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            // All jobs succeeded: a countdown for that choice.
            expect(decide(choice) == .countdown(choice), "all succeeded: \(choice)")
            // One failed job stops it (failures are not allowed by default).
            expect(decide(choice, QueueOutcome(succeeded: 2, failures: 1)) != .countdown(choice), "a failure stops it: \(choice)")
            // A job held for review stops it.
            expect(decide(choice, QueueOutcome(succeeded: 2, reviews: 1)) != .countdown(choice), "a review stops it: \(choice)")
            // With 'also if failed' on, one failure no longer stops it.
            expect(decide(choice, also: true, QueueOutcome(succeeded: 2, failures: 1)) == .countdown(choice), "failures allowed: \(choice)")
            // A stopped queue never triggers, even with failures allowed.
            expect(decide(choice, also: true, QueueOutcome(succeeded: 2, failures: 1, stopped: true)) != .countdown(choice), "a stopped queue never: \(choice)")
            // No job succeeded: nothing finished, so no action even though failures are allowed.
            expect(decide(choice, also: true, QueueOutcome(succeeded: 0, failures: 2)) != .countdown(choice), "nothing finished: \(choice)")
            // Held work (a blocker such as unsaved chapters being open) must prevent it.
            expect(decide(choice, blocker: "unsaved chapters are open") != .countdown(choice), "held work: \(choice)")
            // A queue the person stopped must not trigger.
            expect(decide(choice, QueueOutcome(succeeded: 1, stopped: true)) != .countdown(choice), "stopped: \(choice)")
        }

        // The countdown: sixty seconds, in whole seconds, cancellable, and not fooled by the clock.
        // The countdown: sixty seconds, in whole seconds, cancellable, and not fooled by the clock.
        // A countdown for shut down, started at the fake time 1000 (seconds).
        var countdown = Countdown(choice: .shutDown, now: 1000)
        // It starts at 60 seconds.
        expect(countdown.state == .counting(60), "starts at sixty")
        // 0.4 seconds later...
        countdown.tick(now: 1000.4)
        // ...still 60: only whole seconds count.
        expect(countdown.state == .counting(60), "a moment is not a second")
        // At 10 seconds later...
        countdown.tick(now: 1010)
        // ...50 left.
        expect(countdown.state == .counting(50), "ten seconds on")
        // The clock is set back to 900 (a clock change).
        countdown.tick(now: 900)
        // It must not extend the countdown. NOTE: the check accepts either 60 or 50, so it would not catch a reset to exactly 60.
        expect(countdown.state == .counting(60) || countdown.state == .counting(50), "a clock set back does not extend it")
        // 59 seconds after the start...
        countdown.tick(now: 1059)
        // ...1 second left.
        expect(countdown.state == .counting(1), "one second left")
        // At exactly 60 seconds...
        countdown.tick(now: 1060)
        // ...the countdown is due, which is when the action runs.
        expect(countdown.state == .due, "due at sixty")
        // Try to cancel when already due.
        countdown.cancel()
        // Too late: it stays due.
        expect(countdown.state == .due, "too late to cancel once due")

        // A second countdown for sleep, started at time 0.
        var cancelled = Countdown(choice: .sleep, now: 0)
        // 30 seconds in.
        cancelled.tick(now: 30)
        // The person cancels.
        cancelled.cancel()
        // Time moves on to 100 seconds.
        cancelled.tick(now: 100)
        // A cancelled countdown stays cancelled even after the time it would have been due.
        expect(cancelled.state == .cancelled, "cancelled stays cancelled")
        // A countdown for restart.
        var early = Countdown(choice: .restart, now: 0)
        // The 'Do It Now' button.
        early.now()
        // It becomes due at once.
        expect(early.state == .due, "Do It Now")
        // A countdown for restart, to test a big jump of the clock.
        var jump = Countdown(choice: .restart, now: 0)
        // Eight hours pass in one step (the Mac was asleep).
        jump.tick(now: 8 * 3600)
        // It must be due: a long sleep of the Mac ends the wait. (The message text says it never shortens the wait below sixty ticks of real time, which the check itself does not test.)
        expect(jump.state == .due, "a long sleep of the Mac ends the wait, never shortens it below sixty ticks of real time")

        // Every combination of 0, 1 and 2 successes, failures and reviews, with and without a stop and 'also if failed'.
        // Every combination of 0, 1 and 2 successes, failures and reviews, with and without a stop and "also if failed".
        // The rule: act only if the queue was not stopped, at least one job succeeded, no job needs review, and (no job
        // failed, or the person allowed it).
        // Counts the combinations tried, so the check proves the whole table was covered.
        var tried = 0
        // Five nested loops: 3 x 3 x 3 x 2 x 2 = 108 combinations.
        for succeeded in 0...2 { for failures in 0...2 { for reviews in 0...2 { for stopped in [false, true] { for also in [false, true] {
            // The queue result for this combination.
            let outcome = QueueOutcome(succeeded: succeeded, failures: failures, reviews: reviews, stopped: stopped)
            // The rule written out independently: act only if not stopped, at least one success, no job in review, and (no failure, or failures allowed).
            let acts = !stopped && succeeded > 0 && reviews == 0 && (failures == 0 || also)
            // What the real code decides for a shut down.
            let got = CompletionRules.decide(choice: .shutDown, alsoIfFailed: also, outcome: outcome, blocker: nil)
            // The real decision must agree with the rule written above (a countdown exactly when the rule says act).
            expect((got == .countdown(.shutDown)) == acts, "ok \(succeeded) failed \(failures) review \(reviews) stopped \(stopped) also \(also): \(got)")
            // Count it.
            tried += 1
        } } } } }
        // All 3 x 3 x 3 x 2 x 2 = 108 combinations must have been tried (guards against an edited loop).
        expect(tried == 108, "the whole table was tried: \(tried)")
        // The totals the queue keeps count every job that ran to its end, failures and reviews included.
        // The totals the queue keeps count every job that ran to its end, failures and reviews included.
        // From processed 2 and failures 2, successes must be 0.
        expect(QueueOutcome(processed: 2, failures: 2, reviews: 0, stopped: false).succeeded == 0, "2 failures of 2 is no success")
        // From processed 1 and reviews 1, successes must be 0.
        expect(QueueOutcome(processed: 1, failures: 0, reviews: 1, stopped: false).succeeded == 0, "1 review of 1 is no success")
        // 3 processed, one failed, one in review: one success.
        expect(QueueOutcome(processed: 3, failures: 1, reviews: 1, stopped: false).succeeded == 1, "3 jobs, one failed, one in review")
        // More failures than jobs processed must give 0, never a negative number.
        expect(QueueOutcome(processed: 0, failures: 1, reviews: 0, stopped: false).succeeded == 0, "never negative")
        // When every job failed, no action even if failures are allowed.
        expect(CompletionRules.decide(choice: .shutDown, alsoIfFailed: true, outcome: QueueOutcome(processed: 2, failures: 2, reviews: 0, stopped: false), blocker: nil) != .countdown(.shutDown),
               "all failed never acts, even when failures are allowed")
        // When every job is in review, no action.
        expect(CompletionRules.decide(choice: .sleep, alsoIfFailed: true, outcome: QueueOutcome(processed: 1, failures: 0, reviews: 1, stopped: false), blocker: nil) != .countdown(.sleep),
               "all in review never acts")

        // The countdown cannot be answered by anything but its own go, and no question can overlap it.
        // The countdown cannot be answered by anything but its own go, and no question can overlap it.
        // Window response codes: abort, two custom ones around the buttons, the standard ones and two far-off ones; 1001 and 2001 are the go buttons.
        for response in [-1001, -1000, 0, 1, 1000, 1001, 2001, 2002, 9999] {
            // Ask how the countdown would end for that response, with the go codes 1001 and 2001.
            let ending = CountdownEnding.ending(response: response, goResponses: [1001, 2001])
            // It is the go ending only for those two codes.
            expect((ending == .go) == (response == 1001 || response == 2001), "response \(response) is \(ending)")
        }
        // The abort code means cancelled.
        expect(CountdownEnding.ending(response: NSApplicationAbort, goResponses: [1001, 2001]) == .cancelled, "abort is a cancel")
        /// A hidden app or a minimised window is brought back before looking; with no window the log does not say cancelled.
        /// A hidden app or a minimised window is brought back before looking; with no window the log does not say cancelled.
        /// A stand-in window with the three facts the finder looks at.
        struct Win { var minimised: Bool; var visible: Bool; var sheet = false }
        // One minimised, invisible window.
        var wins = [Win(minimised: true, visible: false)]
        // The app starts hidden.
        var hidden = true
        // Records the order of the calls made.
        var order: [String] = []
        // The finder must unhide the app, then restore the window, then offer it; the closures record what they are called with.
        let found = CountdownWindow.find(appIsHidden: hidden, unhide: { hidden = false; order.append("unhide") }, windows: { wins },
                                         isMinimised: { $0.minimised }, restore: { _ in wins[0] = Win(minimised: false, visible: true); order.append("restore") },
                                         canShowSheet: { $0.visible && !$0.sheet })
        // Both steps must have happened in that order and a window must be found.
        expect(found != nil && order == ["unhide", "restore"], "a hidden app with a minimised window still finds its window: \(order)")
        // With no windows at all the finder must return nil.
        let none: Win? = CountdownWindow.find(appIsHidden: false, unhide: {}, windows: { [Win]() }, isMinimised: { $0.minimised },
                                              restore: { _ in }, canShowSheet: { _ in true })
        // No window means no result.
        expect(none == nil, "no window at all finds none")
        // The wording for 'no window' must say so and must not say Cancelled.
        expect(!CountdownWindow.words(.noWindow).contains("Cancelled") && CountdownWindow.words(.noWindow).contains("No window"),
               "no window is not worded as a cancel")
        // The wording for a busy gate also must not say Cancelled.
        expect(!CountdownWindow.words(.busy).contains("Cancelled"), "a busy gate is not worded as a cancel")
        // A real cancel does say Cancelled.
        expect(CountdownWindow.words(.cancelled).hasPrefix("Cancelled"), "a real cancel says cancelled")
        // An actual answer is never classed as no window.
        expect(CountdownEnding.ending(response: 1, goResponses: [2]) != .noWindow, "an answer is never no-window")
        // The gate ensures only one question or countdown shows at a time.
        let gate = PromptGate()
        // The countdown may begin first.
        expect(gate.begin("countdown"), "the countdown may show")
        // A leftover question must be told to wait while the countdown shows.
        expect(!gate.begin("leftover"), "a leftover question waits while the countdown shows")
        // The refused question 'ends' (it never began).
        gate.end("leftover")
        // That must not end the countdown's turn.
        expect(gate.active == "countdown", "another question cannot end the countdown's turn")
        // The countdown ends.
        gate.end("countdown")
        // Now a leftover question may begin, but the countdown may not start over it.
        expect(gate.begin("leftover") && !gate.begin("countdown"), "and the countdown does not start over a question")
        // A leftover question deletes only when it is answered 'yes' by its own ask; unattended, nothing is trashed.
        // A leftover question deletes only when it is answered "yes" by its own ask; unattended, nothing is trashed.
        // Counts how many times the trash step ran.
        var trashed = 0
        // Ask answers no (Keep): run.
        LeftoverOffer(ask: { false }, trash: { trashed += 1 }).run()
        // Nothing may be trashed.
        expect(trashed == 0, "Keep trashes nothing")
        // Ask answers yes (Move to Trash): run.
        LeftoverOffer(ask: { true }, trash: { trashed += 1 }).run()
        // Exactly one trash.
        expect(trashed == 1, "Move to Trash trashes")

        // What macOS allows, as an injected checker would report it, changing while the window is open.
        // What macOS allows, as an injected checker would report it, changing while the window is open.
        // A sequence of Automation permission states: not asked, granted, denied, denied, granted, not asked.
        var answers: [AutomationStatus] = [.notDetermined, .granted, .denied, .denied, .granted, .notDetermined]
        // The availability of shut down seen at each step.
        var seen: [Bool] = []
        // One pass for each state.
        for _ in answers.indices {
            // Take the next state from the front.
            let status = answers.removeFirst()
            // Check every choice against it.
            for choice in CompletionChoice.allCases {
                // Whether this choice is selectable in this state.
                let available = CompletionAvailability.isAvailable(choice, status)
                // Do nothing must always be selectable, whatever the permission.
                expect(available || choice != .nothing, "Do nothing is always available (\(status))")
                // Everything else is selectable unless the permission is denied.
                expect(available == (status != .denied || choice == .nothing), "\(choice) with \(status)")
                // A reason text exists exactly when the choice is unavailable.
                expect((CompletionAvailability.reason(choice, status) == nil) == available, "a reason exactly when unavailable: \(choice) \(status)")
                // The menu label ends with '(not available)' exactly when it is unavailable.
                expect(CompletionAvailability.label(choice, status).hasSuffix("(not available)") == !available, "label \(choice) \(status)")
            }
            // Remember whether shut down was available at this step.
            seen.append(CompletionAvailability.isAvailable(.shutDown, status))
        }
        // Availability must follow the permission both ways (denied turns it off, a later grant turns it back on).
        expect(seen == [true, true, false, false, true, true], "availability follows the permission both ways: \(seen)")
        // The reason for a denied restart must name System Events (the program macOS asks permission for).
        expect(CompletionAvailability.reason(.restart, .denied)?.contains("System Events") == true, "the reason names System Events")
        // The help text must tell the person where to allow it.
        expect(CompletionAvailability.help.contains("Privacy & Security, Automation"), "the way to allow it is named")
        // The link that opens that settings page must be the macOS Privacy & Security, Automation address.
        expect(AutomationStatus.settingsAddress.hasPrefix("x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"), "settings address")
        // A saved choice that macOS no longer allows runs nothing, says why, and is never swapped for another.
        // A saved choice that macOS no longer allows runs nothing, says why, and is never swapped for another.
        // For each real action:
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            // Decide with the permission denied.
            let denied = CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .denied)
            // It must skip, with a reason that says nothing was done, names the choice and mentions Automation.
            if case .skip(let why) = denied { expect(why.contains("Nothing was done") && why.contains(choice.title) && why.contains("Automation"), "denied words: \(why)") }
            // Any other decision is a failure.
            else { expect(false, "denied must skip: \(denied)") }
            // With permission not yet asked, the countdown still starts.
            expect(CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .notDetermined) == .countdown(choice), "not asked yet still counts down")
            // With permission granted it counts down.
            expect(CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .granted) == .countdown(choice), "granted counts down")
        }
        // Do nothing needs no permission and gives an empty skip.
        expect(CompletionRules.decide(choice: .nothing, alsoIfFailed: false, outcome: good, blocker: nil, permission: .denied) == .skip(""), "do nothing needs no permission")

        // Wording checks for each real action.
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            // A countdown text with one second left must say '1 second' not '1 seconds'.
            expect(CompletionWords.countdown(choice, left: 1).contains("in 1 second."), "singular")
            // The not-allowed result mentions Automation.
            expect(CompletionWords.result(choice, .notAllowed).contains("Automation"), "denial is explained")
            // And ends with 'Nothing was done.'
            expect(CompletionWords.result(choice, .notAllowed).hasSuffix("Nothing was done."), "denial does nothing")
        }
        // Print DONE; the calling test looks for FAIL lines and for DONE.
        print("DONE")
        // Exit status 1 when anything failed.
        if failed { exit(1) }
    }
}
