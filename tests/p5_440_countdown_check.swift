// Check program for tests/test_p5_440_swift_faults.py: a clock set back never gives time back to the countdown.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: compiled with src/apple/CompletionAction.swift and src/apple/SettingsStore.swift; no window is opened. Prints FAIL lines and then DONE.
import Foundation

/// @main marks the struct as the program entry point.
@main
struct CountdownCheck {
    /// Runs the checks; exits with status 1 when any failed.
    static func main() {
        // Whether anything failed.
        var failed = false
        // One check: print FAIL when it is wrong.
        func expect(_ ok: Bool, _ what: String) { if !ok { failed = true; print("FAIL \(what)") } }
        // A countdown started at time 1000.
        var countdown = Countdown(choice: .sleep, now: 1000)
        countdown.tick(now: 1010)
        expect(countdown.state == .counting(50), "ten seconds on leaves fifty")
        // The clock goes back: the wait must stay at 50, not return to 60.
        countdown.tick(now: 900)
        expect(countdown.state == .counting(50), "a clock set back does not extend the wait")
        // Later readings still count from the furthest point seen.
        countdown.tick(now: 1020)
        expect(countdown.state == .counting(40), "later readings go on from the furthest time")
        countdown.tick(now: 1060)
        expect(countdown.state == .due, "due at sixty seconds after the start")
        // Report.
        print("DONE")
        if failed { exit(1) }
    }
}
