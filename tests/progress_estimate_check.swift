// Runs src/ProgressEstimate.swift against a clock the check controls, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/ProgressEstimate.swift, src/SettingsStore.swift and tests/memory_settings.swift by
// test_job_progress.py. Prints "FAIL ..." for each wrong answer and "DONE". Settings are held in memory only.

import Foundation

@main
struct ProgressEstimateCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func remaining(_ left: TimeLeft) -> Double? { if case .remaining(let v) = left { return v }; return nil }

    static func main() {
        // Steady rate: 0.5% a second. "Estimating" until there is enough, then a countdown that never goes up.
        var steady = ProgressEstimator(now: 0)
        expect(steady.timeLeft(now: 0) == .estimating, "nothing measured yet")
        for second in 1...5 { steady.progress(Double(second) * 0.005, now: Double(second)) }
        expect(steady.timeLeft(now: 5) == .estimating, "five seconds is not enough: no made-up number")
        var previous = Double.infinity
        for tick in 6...120 {
            let now = Double(tick)
            steady.progress(now * 0.005, now: now)
            guard tick >= 12 else { continue }
            guard let left = remaining(steady.timeLeft(now: now)) else { expect(false, "no estimate at \(tick)"); break }
            expect(left < previous + 0.001, "went up at \(tick): \(previous) to \(left)")
            expect(abs(left - (200 - now)) < 3, "at \(tick) it says \(left)")
            previous = left
            // Between reports the clock counts it down.
            expect((remaining(steady.timeLeft(now: now + 0.5)) ?? 0) < left, "counts down between reports")
        }
        expect(steady.fraction == 0.6, "fraction")
        steady.progress(0.1, now: 121)
        expect(steady.fraction == 0.6, "never goes back")

        // A stall is said, and not hidden by a frozen number; once work resumes the estimate returns, unpoisoned.
        expect(steady.timeLeft(now: 179) != .stalled(59), "not yet")
        if case .stalled(let seconds) = steady.timeLeft(now: 200) { expect(seconds == 80, "stalled \(seconds)") }
        else { expect(false, "a stall is said") }
        expect(steady.elapsed(now: 200) == 200, "elapsed keeps moving")
        steady.progress(0.601, now: 600)
        expect(steady.timeLeft(now: 600) == .estimating, "after a stall it measures again")
        for tick in 601...640 { steady.progress(0.601 + Double(tick - 600) * 0.005, now: Double(tick)) }
        let back = remaining(steady.timeLeft(now: 640)) ?? 0
        expect(abs(back - (1 - 0.801) / 0.005) < 4, "recovered \(back)")

        // A step that cannot be measured is named.
        var blind = ProgressEstimator(now: 0)
        blind.step(StepReport(step: "Lining up the sound", kind: "write", inner: nil, bytes: 100, left: 100, later: []), now: 1)
        expect(blind.timeLeft(now: 30) == .cannot("Lining up the sound"), "named: \(blind.timeLeft(now: 30))")

        // Later steps are counted from the speeds learned on this Mac, which are kept in the settings given.
        let store = MemorySettings()
        var learning = ProgressEstimator(now: 0, store: store)
        func report(_ name: String, _ kind: String, _ left: Double, _ later: [StepReport.Later]) -> StepReport {
            StepReport(step: name, kind: kind, inner: 1 - left / 1000, bytes: 1000, left: left, later: later)
        }
        learning.step(report("Appending", "write", 1000, []), now: 0)
        learning.step(report("Appending", "write", 100, []), now: 9)
        learning.step(report("Checking", "read", 1000, [.init(kind: "write", bytes: 500)]), now: 10)
        for tick in 11...22 { learning.step(report("Checking", "read", 1000 - Double(tick - 10) * 20, [.init(kind: "write", bytes: 500)]), now: Double(tick)) }
        // 760 left at 20 a second is 38 s, then 500 bytes of writing at the 100 a second learned: 5 s.
        let learned = remaining(learning.timeLeft(now: 22)) ?? 0
        expect(abs(learned - 43) < 4, "later step at the learned speed: \(learned)")
        learning.save(to: store)
        expect((store.values[ProgressEstimator.ratesKey] as? [String: Double])?["write"] == 100, "rate kept: \(store.values)")
        expect(ProgressEstimator(now: 0, store: store).rates["write"] == 100, "and read back")
        store.set(["write": -1.0, "read": Double.infinity], forKey: ProgressEstimator.ratesKey)
        expect(ProgressEstimator(now: 0, store: store).rates.isEmpty, "unusable rates are ignored")

        // The queue: the waiting jobs at this job's speed; nothing while this job cannot be estimated.
        expect(ProgressEstimator.queueLeft(current: nil, currentBytes: 10, elapsed: 5, waitingBytes: 10) == nil, "no queue guess")
        expect(ProgressEstimator.queueLeft(current: 60, currentBytes: 100, elapsed: 40, waitingBytes: 300) == 360, "queue total")

        // Words.
        let clock: (Date) -> String = { _ in "14:32" }
        expect(ProgressEstimator.words(.estimating, step: nil, now: Date(), clock: clock) == "Estimating…", "estimating")
        expect(ProgressEstimator.words(.remaining(3725), step: nil, now: Date(), clock: clock) == "1:02:05 left, finishing about 14:32", "left")
        expect(ProgressEstimator.words(.stalled(90), step: "Checking", now: Date(), clock: clock).hasPrefix("No progress seen for 1:30 in: Checking"), "stalled words")

        // A time that cannot be shown as a clock never crashes it.
        for odd in [Double.infinity, -Double.infinity, Double.nan, 1e300, -5] {
            expect(!ProgressEstimator.duration(odd).isEmpty, "duration of \(odd)")
        }
        expect(ProgressEstimator.duration(Double.nan) == "0:00" && ProgressEstimator.duration(1e300) == "2376:00:00", "clamped: \(ProgressEstimator.duration(1e300))")

        print("DONE")
        if failed { exit(1) }
    }
}
