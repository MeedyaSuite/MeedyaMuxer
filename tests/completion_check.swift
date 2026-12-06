// Runs the rules and the countdown of src/CompletionAction.swift on a fake clock. Nothing is ever shut down.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/CompletionAction.swift, src/SettingsStore.swift and tests/memory_settings.swift by
// test_completion_action.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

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

        let good = QueueOutcome(completed: 3)
        func decide(_ choice: CompletionChoice, also: Bool = false, _ outcome: QueueOutcome = good, blocker: String? = nil) -> CompletionDecision {
            CompletionRules.decide(choice: choice, alsoIfFailed: also, outcome: outcome, blocker: blocker)
        }
        expect(decide(.nothing) == .skip(""), "nothing chosen")
        for choice in [CompletionChoice.sleep, .restart, .shutDown] {
            expect(decide(choice) == .countdown(choice), "all succeeded: \(choice)")
            expect(decide(choice, QueueOutcome(completed: 2, failures: 1)) != .countdown(choice), "a failure stops it: \(choice)")
            expect(decide(choice, QueueOutcome(completed: 2, reviews: 1)) != .countdown(choice), "a review stops it: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(completed: 2, failures: 1)) == .countdown(choice), "failures allowed: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(completed: 2, failures: 1, stopped: true)) != .countdown(choice), "a stopped queue never: \(choice)")
            expect(decide(choice, also: true, QueueOutcome(completed: 0, failures: 2)) != .countdown(choice), "nothing finished: \(choice)")
            expect(decide(choice, blocker: "unsaved chapters are open") != .countdown(choice), "held work: \(choice)")
            expect(decide(choice, QueueOutcome(completed: 1, stopped: true)) != .countdown(choice), "stopped: \(choice)")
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
