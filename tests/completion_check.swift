// Runs the rules and the countdown of src/CompletionAction.swift on a fake clock. Nothing is ever shut down.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/CompletionAction.swift, src/SettingsStore.swift and tests/memory_settings.swift by
// test_completion_action.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

/// What a stopped or aborted modal session answers with (NSApplication.ModalResponse.abort).
let NSApplicationAbort = -1001

@main
struct CompletionCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        let store = MemorySettings()
        expect(CompletionChoice.setting(in: store) == .nothing, "the default is to do nothing")
        expect(!CompletionChoice.alsoIfFailed(in: store), "failed jobs do not count by default")
        store.set("explode", forKey: CompletionChoice.key)
        expect(CompletionChoice.setting(in: store) == .nothing, "a damaged value does nothing")
        for choice in CompletionChoice.allCases where choice != .nothing {
            store.set(choice.rawValue, forKey: CompletionChoice.key)
            expect(CompletionChoice.setting(in: store) == choice, "setting \(choice)")
        }

        let good = QueueOutcome(succeeded: 3)
        func decide(_ choice: CompletionChoice, also: Bool = false, _ outcome: QueueOutcome = good, blocker: String? = nil) -> CompletionDecision {
            CompletionRules.decide(choice: choice, alsoIfFailed: also, outcome: outcome, blocker: blocker)
        }
        expect(decide(.nothing) == .skip(""), "nothing chosen")
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            expect(decide(choice) == .countdown(choice), "all succeeded: \(choice)")
            expect(decide(choice, QueueOutcome(succeeded: 2, failures: 1)) != .countdown(choice), "a failure stops it: \(choice)")
            expect(decide(choice, QueueOutcome(succeeded: 2, reviews: 1)) != .countdown(choice), "a review stops it: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(succeeded: 2, failures: 1)) == .countdown(choice), "failures allowed: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(succeeded: 2, failures: 1, stopped: true)) != .countdown(choice), "a stopped queue never: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(succeeded: 0, failures: 2)) != .countdown(choice), "nothing finished: \(choice)")
            expect(decide(choice, blocker: "unsaved chapters are open") != .countdown(choice), "held work: \(choice)")
            expect(decide(choice, QueueOutcome(succeeded: 1, stopped: true)) != .countdown(choice), "stopped: \(choice)")
        }

        // The countdown: sixty seconds, in whole seconds, cancellable, and not fooled by the clock.
        var countdown = Countdown(choice: .shutDown, now: 1000)
        expect(countdown.state == .counting(60), "starts at sixty")
        countdown.tick(now: 1000.4)
        expect(countdown.state == .counting(60), "a moment is not a second")
        countdown.tick(now: 1010)
        expect(countdown.state == .counting(50), "ten seconds on")
        countdown.tick(now: 900)
        expect(countdown.state == .counting(60) || countdown.state == .counting(50), "a clock set back does not extend it")
        countdown.tick(now: 1059)
        expect(countdown.state == .counting(1), "one second left")
        countdown.tick(now: 1060)
        expect(countdown.state == .due, "due at sixty")
        countdown.cancel()
        expect(countdown.state == .due, "too late to cancel once due")

        var cancelled = Countdown(choice: .sleep, now: 0)
        cancelled.tick(now: 30)
        cancelled.cancel()
        cancelled.tick(now: 100)
        expect(cancelled.state == .cancelled, "cancelled stays cancelled")
        var early = Countdown(choice: .restart, now: 0)
        early.now()
        expect(early.state == .due, "Do It Now")
        var jump = Countdown(choice: .restart, now: 0)
        jump.tick(now: 8 * 3600)
        expect(jump.state == .due, "a long sleep of the Mac ends the wait, never shortens it below sixty ticks of real time")

        // Every combination of 0, 1 and 2 successes, failures and reviews, with and without a stop and "also if failed".
        // The rule: act only if the queue was not stopped, at least one job succeeded, no job needs review, and (no job
        // failed, or the person allowed it).
        var tried = 0
        for succeeded in 0...2 { for failures in 0...2 { for reviews in 0...2 { for stopped in [false, true] { for also in [false, true] {
            let outcome = QueueOutcome(succeeded: succeeded, failures: failures, reviews: reviews, stopped: stopped)
            let acts = !stopped && succeeded > 0 && reviews == 0 && (failures == 0 || also)
            let got = CompletionRules.decide(choice: .shutDown, alsoIfFailed: also, outcome: outcome, blocker: nil)
            expect((got == .countdown(.shutDown)) == acts, "ok \(succeeded) failed \(failures) review \(reviews) stopped \(stopped) also \(also): \(got)")
            tried += 1
        } } } } }
        expect(tried == 108, "the whole table was tried: \(tried)")
        // The totals the queue keeps count every job that ran to its end, failures and reviews included.
        expect(QueueOutcome(processed: 2, failures: 2, reviews: 0, stopped: false).succeeded == 0, "2 failures of 2 is no success")
        expect(QueueOutcome(processed: 1, failures: 0, reviews: 1, stopped: false).succeeded == 0, "1 review of 1 is no success")
        expect(QueueOutcome(processed: 3, failures: 1, reviews: 1, stopped: false).succeeded == 1, "3 jobs, one failed, one in review")
        expect(QueueOutcome(processed: 0, failures: 1, reviews: 0, stopped: false).succeeded == 0, "never negative")
        expect(CompletionRules.decide(choice: .shutDown, alsoIfFailed: true, outcome: QueueOutcome(processed: 2, failures: 2, reviews: 0, stopped: false), blocker: nil) != .countdown(.shutDown),
               "all failed never acts, even when failures are allowed")
        expect(CompletionRules.decide(choice: .sleep, alsoIfFailed: true, outcome: QueueOutcome(processed: 1, failures: 0, reviews: 1, stopped: false), blocker: nil) != .countdown(.sleep),
               "all in review never acts")

        // The countdown cannot be answered by anything but its own go, and no question can overlap it.
        for response in [-1001, -1000, 0, 1, 1000, 1001, 2001, 2002, 9999] {
            let ending = CountdownEnding.ending(response: response, goResponses: [1001, 2001])
            expect((ending == .go) == (response == 1001 || response == 2001), "response \(response) is \(ending)")
        }
        expect(CountdownEnding.ending(response: NSApplicationAbort, goResponses: [1001, 2001]) == .cancelled, "abort is a cancel")
        // A hidden app or a minimised window is brought back before looking; with no window the log does not say cancelled.
        struct Win { var minimised: Bool; var visible: Bool; var sheet = false }
        var wins = [Win(minimised: true, visible: false)]
        var hidden = true
        var order: [String] = []
        let found = CountdownWindow.find(appIsHidden: hidden, unhide: { hidden = false; order.append("unhide") }, windows: { wins },
                                         isMinimised: { $0.minimised }, restore: { _ in wins[0] = Win(minimised: false, visible: true); order.append("restore") },
                                         canShowSheet: { $0.visible && !$0.sheet })
        expect(found != nil && order == ["unhide", "restore"], "a hidden app with a minimised window still finds its window: \(order)")
        let none: Win? = CountdownWindow.find(appIsHidden: false, unhide: {}, windows: { [Win]() }, isMinimised: { $0.minimised },
                                              restore: { _ in }, canShowSheet: { _ in true })
        expect(none == nil, "no window at all finds none")
        expect(!CountdownWindow.words(.noWindow).contains("Cancelled") && CountdownWindow.words(.noWindow).contains("No window"),
               "no window is not worded as a cancel")
        expect(!CountdownWindow.words(.busy).contains("Cancelled"), "a busy gate is not worded as a cancel")
        expect(CountdownWindow.words(.cancelled).hasPrefix("Cancelled"), "a real cancel says cancelled")
        expect(CountdownEnding.ending(response: 1, goResponses: [2]) != .noWindow, "an answer is never no-window")
        let gate = PromptGate()
        expect(gate.begin("countdown"), "the countdown may show")
        expect(!gate.begin("leftover"), "a leftover question waits while the countdown shows")
        gate.end("leftover")
        expect(gate.active == "countdown", "another question cannot end the countdown's turn")
        gate.end("countdown")
        expect(gate.begin("leftover") && !gate.begin("countdown"), "and the countdown does not start over a question")
        // A leftover question deletes only when it is answered "yes" by its own ask; unattended, nothing is trashed.
        var trashed = 0
        LeftoverOffer(ask: { false }, trash: { trashed += 1 }).run()
        expect(trashed == 0, "Keep trashes nothing")
        LeftoverOffer(ask: { true }, trash: { trashed += 1 }).run()
        expect(trashed == 1, "Move to Trash trashes")

        // What macOS allows, as an injected checker would report it, changing while the window is open.
        var answers: [AutomationStatus] = [.notDetermined, .granted, .denied, .denied, .granted, .notDetermined]
        var seen: [Bool] = []
        for _ in answers.indices {
            let status = answers.removeFirst()
            for choice in CompletionChoice.allCases {
                let available = CompletionAvailability.isAvailable(choice, status)
                expect(available || choice != .nothing, "Do nothing is always available (\(status))")
                expect(available == (status != .denied || choice == .nothing), "\(choice) with \(status)")
                expect((CompletionAvailability.reason(choice, status) == nil) == available, "a reason exactly when unavailable: \(choice) \(status)")
                expect(CompletionAvailability.label(choice, status).hasSuffix("(not available)") == !available, "label \(choice) \(status)")
            }
            seen.append(CompletionAvailability.isAvailable(.shutDown, status))
        }
        expect(seen == [true, true, false, false, true, true], "availability follows the permission both ways: \(seen)")
        expect(CompletionAvailability.reason(.restart, .denied)?.contains("System Events") == true, "the reason names System Events")
        expect(CompletionAvailability.help.contains("Privacy & Security, Automation"), "the way to allow it is named")
        expect(AutomationStatus.settingsAddress.hasPrefix("x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"), "settings address")
        // A saved choice that macOS no longer allows runs nothing, says why, and is never swapped for another.
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            let denied = CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .denied)
            if case .skip(let why) = denied { expect(why.contains("Nothing was done") && why.contains(choice.title) && why.contains("Automation"), "denied words: \(why)") }
            else { expect(false, "denied must skip: \(denied)") }
            expect(CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .notDetermined) == .countdown(choice), "not asked yet still counts down")
            expect(CompletionRules.decide(choice: choice, alsoIfFailed: false, outcome: good, blocker: nil, permission: .granted) == .countdown(choice), "granted counts down")
        }
        expect(CompletionRules.decide(choice: .nothing, alsoIfFailed: false, outcome: good, blocker: nil, permission: .denied) == .skip(""), "do nothing needs no permission")

        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            expect(CompletionWords.countdown(choice, left: 1).contains("in 1 second."), "singular")
            expect(CompletionWords.result(choice, .notAllowed).contains("Automation"), "denial is explained")
            expect(CompletionWords.result(choice, .notAllowed).hasSuffix("Nothing was done."), "denial does nothing")
        }
        print("DONE")
        if failed { exit(1) }
    }
}
