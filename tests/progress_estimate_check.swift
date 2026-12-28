// Runs src/apple/ProgressEstimate.swift against a clock the check controls, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/ProgressEstimate.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift by
// test_job_progress.py. Prints "FAIL ..." for each wrong answer and "DONE". Settings are held in memory only.

// Why Swift: ProgressEstimator decides the "time left" text the user watches during a long join or remux, and it runs
// inside the app. Time is passed in as a number (a fake clock), so the check is fast and exact: no real waiting.
import Foundation  // Foundation supplies Date, Double math and exit().

// Program entry point.
@main
/// Protects the time-left estimate: no made-up number too early, a countdown that never rises, honest stall and
/// "cannot measure" messages, per-step speed learning, the queue total and safe text for odd numbers.
struct ProgressEstimateCheck {
    // Set by the first wrong answer; decides the exit status.
    static var failed = false

    /// Counts a failure and prints "FAIL <what>" for test_job_progress.py to find.
    static func expect(_ ok: Bool, _ what: String) {
        // Print the failure only when the condition is false.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Pulls the seconds out of a .remaining answer, or nil for any other answer; lets the tests do arithmetic on it.
    static func remaining(_ left: TimeLeft) -> Double? { if case .remaining(let v) = left { return v }; return nil }

    /// Runs every group of checks.
    static func main() {
        // Steady rate: 0.5% a second. "Estimating" until there is enough, then a countdown that never goes up.
        // New estimator started at fake time 0.
        var steady = ProgressEstimator(now: 0)
        // Before any progress report the answer must be "estimating", never a number.
        expect(steady.timeLeft(now: 0) == .estimating, "nothing measured yet")
        // One report per second at 0.5% a second.
        for second in 1...5 { steady.progress(Double(second) * 0.005, now: Double(second)) }
        // Five seconds of data is not enough to promise a time.
        expect(steady.timeLeft(now: 5) == .estimating, "five seconds is not enough: no made-up number")
        // Largest remaining time seen so far; the countdown may never exceed it.
        var previous = Double.infinity
        // One pass per second from 6 s to 120 s.
        for tick in 6...120 {
            // The fake clock reading for this pass.
            let now = Double(tick)
            // Feed the estimator the progress a steady 0.5% a second would have reached.
            steady.progress(now * 0.005, now: now)
            // Only judge the estimate from second 12, once it has had time to settle.
            guard tick >= 12 else { continue }
            // Take the remaining seconds, or fail and leave the loop when there is no estimate.
            guard let left = remaining(steady.timeLeft(now: now)) else { expect(false, "no estimate at \(tick)"); break }
            // The countdown never goes up (a tiny tolerance for float rounding).
            expect(left < previous + 0.001, "went up at \(tick): \(previous) to \(left)")
            // At 0.5% a second the whole job takes 200 s, so the time left must be about 200 minus the time spent (3 s tolerance).
            expect(abs(left - (200 - now)) < 3, "at \(tick) it says \(left)")
            // Remember this estimate as the ceiling for the next pass.
            previous = left
            // Between reports the clock counts it down.
            // Half a second later with no new report, the displayed time must already be lower.
            expect((remaining(steady.timeLeft(now: now + 0.5)) ?? 0) < left, "counts down between reports")
        }
        // After 120 s at 0.5% the fraction is 0.6.
        expect(steady.fraction == 0.6, "fraction")
        // A report lower than before (say a restarted step) must be ignored...
        steady.progress(0.1, now: 121)
        // ...so the bar never moves backwards.
        expect(steady.fraction == 0.6, "never goes back")

        // A stall is said, and not hidden by a frozen number; once work resumes the estimate returns, unpoisoned.
        // 59 s after the last report is still not called a stall.
        expect(steady.timeLeft(now: 179) != .stalled(59), "not yet")
        // At 200 s (80 s after the last report at 120) it must say "stalled" with the idle time.
        if case .stalled(let seconds) = steady.timeLeft(now: 200) { expect(seconds == 80, "stalled \(seconds)") }
        // Anything but a stall is a failure.
        else { expect(false, "a stall is said") }
        // The elapsed clock keeps counting during a stall.
        expect(steady.elapsed(now: 200) == 200, "elapsed keeps moving")
        // Work resumes much later, with a tiny step.
        steady.progress(0.601, now: 600)
        // The old rate is not reused: the stall must not poison the estimate, so it re-measures.
        expect(steady.timeLeft(now: 600) == .estimating, "after a stall it measures again")
        // Resume at 0.5% a second from 601 s to 640 s.
        for tick in 601...640 { steady.progress(0.601 + Double(tick - 600) * 0.005, now: Double(tick)) }
        // Seconds left at 640 s, or 0 if there is no estimate.
        let back = remaining(steady.timeLeft(now: 640)) ?? 0
        // The recovered estimate matches the new rate: (1 - 0.801) / 0.005 s.
        expect(abs(back - (1 - 0.801) / 0.005) < 4, "recovered \(back)")

        // A step that cannot be measured is named.
        // A step that reports only bytes written but no inner progress cannot be timed.
        var blind = ProgressEstimator(now: 0)
        // Report a write step with no inner progress at fake time 1.
        blind.step(StepReport(step: "Lining up the sound", kind: "write", inner: nil, bytes: 100, left: 100, later: []), now: 1)
        // After 30 s the answer names the step it cannot measure.
        expect(blind.timeLeft(now: 30) == .cannot("Lining up the sound"), "named: \(blind.timeLeft(now: 30))")

        // Later steps are counted from the speeds learned on this Mac, which are kept in the settings given.
        let store = MemorySettings()
        // Estimator that saves and reads speeds from the in-memory store.
        var learning = ProgressEstimator(now: 0, store: store)
        /// Local helper building a step report: 1000 bytes in total, "left" bytes still to do, plus the later steps.
        func report(_ name: String, _ kind: String, _ left: Double, _ later: [StepReport.Later]) -> StepReport {
            // Build one step report: inner progress is the share of the 1000 bytes already done.
            StepReport(step: name, kind: kind, inner: 1 - left / 1000, bytes: 1000, left: left, later: later)
        }
        // The "write" step runs 900 bytes in 9 s: a speed of 100 bytes a second is learned...
        learning.step(report("Appending", "write", 1000, []), now: 0)
        // At 9 s only 100 bytes are left, so 900 bytes took 9 s: the write speed is 100 bytes a second.
        learning.step(report("Appending", "write", 100, []), now: 9)
        // ...then a read step starts with 500 bytes of writing still to come after it.
        learning.step(report("Checking", "read", 1000, [.init(kind: "write", bytes: 500)]), now: 10)
        // Twelve one-second reports while the read step moves 20 bytes a second.
        for tick in 11...22 { learning.step(report("Checking", "read", 1000 - Double(tick - 10) * 20, [.init(kind: "write", bytes: 500)]), now: Double(tick)) }
        // 760 left at 20 a second is 38 s, then 500 bytes of writing at the 100 a second learned: 5 s.
        // 760 bytes left at 20 a second is 38 s, plus 500 bytes of writing at the learned 100 a second is 5 s, about 43 s.
        let learned = remaining(learning.timeLeft(now: 22)) ?? 0
        // The estimate must be within 4 s of the 43 s worked out above.
        expect(abs(learned - 43) < 4, "later step at the learned speed: \(learned)")
        // The learned speeds are saved to settings...
        learning.save(to: store)
        // The saved speed for "write" must be exactly 100.
        expect((store.values[ProgressEstimator.ratesKey] as? [String: Double])?["write"] == 100, "rate kept: \(store.values)")
        // ...and read back by a new estimator.
        expect(ProgressEstimator(now: 0, store: store).rates["write"] == 100, "and read back")
        // Unusable stored speeds (negative, infinite) are ignored.
        store.set(["write": -1.0, "read": Double.infinity], forKey: ProgressEstimator.ratesKey)
        // Both stored speeds are unusable, so the estimator starts with none.
        expect(ProgressEstimator(now: 0, store: store).rates.isEmpty, "unusable rates are ignored")

        // The queue: the waiting jobs at this job's speed; nothing while this job cannot be estimated.
        // Queue estimate: unknown while the running job cannot be estimated.
        expect(ProgressEstimator.queueLeft(current: nil, currentBytes: 10, elapsed: 5, waitingBytes: 10) == nil, "no queue guess")
        // 100 bytes took 40 s so far plus 60 s left = 100 s, so the speed is 1 byte a second; 300 waiting bytes need 300 s: 60 + 300 = 360.
        expect(ProgressEstimator.queueLeft(current: 60, currentBytes: 100, elapsed: 40, waitingBytes: 300) == 360, "queue total")

        // Words.
        // A fixed clock-time formatter so the text does not depend on the time of day.
        let clock: (Date) -> String = { _ in "14:32" }
        // The "estimating" state is written with a Unicode ellipsis.
        expect(ProgressEstimator.words(.estimating, step: nil, now: Date(), clock: clock) == "Estimating…", "estimating")
        // 3725 s is 1:02:05, and the finish time comes from the fixed clock.
        expect(ProgressEstimator.words(.remaining(3725), step: nil, now: Date(), clock: clock) == "1:02:05 left, finishing about 14:32", "left")
        // The stalled text starts with the idle time as minutes and seconds and names the step.
        expect(ProgressEstimator.words(.stalled(90), step: "Checking", now: Date(), clock: clock).hasPrefix("No progress seen for 1:30 in: Checking"), "stalled words")

        // A time that cannot be shown as a clock never crashes it.
        // Infinity, not-a-number, huge and negative values must still give some text and never crash.
        for odd in [Double.infinity, -Double.infinity, Double.nan, 1e300, -5] {
            // Every odd number must still produce some text.
            expect(!ProgressEstimator.duration(odd).isEmpty, "duration of \(odd)")
        }
        // Not-a-number shows as 0:00 and the huge value is clamped to a fixed ceiling (2376 hours).
        expect(ProgressEstimator.duration(Double.nan) == "0:00" && ProgressEstimator.duration(1e300) == "2376:00:00", "clamped: \(ProgressEstimator.duration(1e300))")

        // Printed last so the Python test can tell the program ran to the end.
        print("DONE")
        // Exit status 1 on any failure.
        if failed { exit(1) }
    }
}
