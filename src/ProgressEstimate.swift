// The time left for a running job: estimated only from what has been measured, smoothed, and never made up.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// The step the worker is in, as MEEDYA_STEP sends it (D-146).
struct StepReport: Decodable, Equatable {
    struct Later: Decodable, Equatable {
        let kind: String
        let bytes: Double
    }
    let step: String
    let kind: String?
    /// How far the step is, or nil where it cannot be told.
    let inner: Double?
    let bytes: Double?
    let left: Double?
    let later: [Later]?
}

/// What can be said about the time left.
enum TimeLeft: Equatable {
    /// Not enough measured yet.
    case estimating
    /// The step in words that cannot be estimated.
    case cannot(String)
    case remaining(Double)
    /// Nothing has advanced for this many seconds. The job is not stopped.
    case stalled(Double)
}

/// Estimates the time left from the progress of the last minute and from the speeds measured on this Mac for steps
/// not yet started. Every call is given the time, so that a test can use its own clock.
struct ProgressEstimator {
    static let window = 60.0
    static let stallAfter = 60.0
    /// Where the learned speeds (bytes a second, by kind of step) are kept in the app's settings.
    static let ratesKey = "progress.rates"

    /// The most measurements kept, however fast they arrive.
    static let capacity = 240

    private(set) var started: Double
    /// Time only goes forward here: a clock that is set back (or a Mac that slept) is read as no time passing.
    private var latest: Double
    private(set) var beat: Double?
    var sampleCount: Int { samples.count + stepSamples.count }
    private(set) var fraction = 0.0
    private(set) var report: StepReport?
    private(set) var rates: [String: Double]
    private var samples: [(time: Double, fraction: Double)]
    private var advanced: Double
    private var stepStarted: Double
    private var stepSamples: [(time: Double, left: Double)] = []
    private var shown: (value: Double, time: Double)?

    init(now: Double, store: SettingsStore? = nil) {
        started = now
        latest = now
        advanced = now
        stepStarted = now
        samples = [(now, 0)]
        rates = (store?.object(forKey: Self.ratesKey) as? [String: Double] ?? [:]).filter { $0.value.isFinite && $0.value > 0 }
    }

    func save(to store: SettingsStore) { store.set(rates, forKey: Self.ratesKey) }

    func elapsed(now: Double) -> Double { max(0, max(now, latest) - started) }

    /// The whole job's fraction. It never goes back.
    /// The worker said it is alive.
    mutating func alive(now: Double) { beat = max(now, latest) }

    /// Seconds since the worker last said it was alive, or nil when it never has.
    func beatAge(now: Double) -> Double? { beat.map { max(0, max(now, latest) - $0) } }

    mutating func progress(_ value: Double, now rawNow: Double) {
        let now = max(rawNow, latest)
        latest = now
        guard value.isFinite else { return }
        let value = min(max(value, fraction), 1)
        guard value > fraction + 0.0001 else { return }
        resumeAfterStall(now: now)
        fraction = value
        advanced = now
        samples.append((now, value))
        trim(&samples, now: now) { $0.time }
        reconsider(now: now)
    }

    mutating func step(_ next: StepReport, now rawNow: Double) {
        let now = max(rawNow, latest)
        latest = now
        if let old = report, old.step != next.step {
            // The speed of the finished step teaches what its kind does on this Mac.
            let seconds = now - stepStarted
            if seconds >= 2, let kind = old.kind, let bytes = old.bytes, bytes > 0 {
                let rate = bytes / seconds
                rates[kind] = rates[kind].map { $0 * 0.5 + rate * 0.5 } ?? rate
            }
            stepStarted = now
            stepSamples = []
            advanced = now
            // The last number was about the last step. It is measured afresh rather than carried over.
            shown = nil
        } else if report == nil {
            stepStarted = now
        }
        if let left = next.left, next.inner != nil {
            if let last = stepSamples.last, left < last.left { resumeAfterStall(now: now); advanced = now }
            stepSamples.append((now, left))
            trim(&stepSamples, now: now) { $0.time }
        }
        report = next
        reconsider(now: now)
    }

    /// Keep the last minute, and always the last two measurements.
    private func trim<Sample>(_ list: inout [Sample], now: Double, time: (Sample) -> Double) {
        while list.count > 2 && (time(list[0]) < now - Self.window || list.count > Self.capacity) { list.removeFirst() }
    }

    /// A long silence must not be counted into the speed once work moves again.
    private mutating func resumeAfterStall(now: Double) {
        guard now - advanced > Self.stallAfter else { return }
        samples = [(now, fraction)]
        stepSamples = []
        shown = nil
    }

    /// The unsmoothed estimate, or nil where there is nothing measured to go on.
    private func measured(now: Double) -> Double? {
        if !fraction.isFinite { return nil }
        if let report, let left = report.left {
            // This step at its own recent speed (or the learned one), and each later step at its kind's speed.
            var current: Double?
            if let first = stepSamples.first, let last = stepSamples.last, last.time - first.time >= 8, first.left > last.left {
                current = left / ((first.left - last.left) / (last.time - first.time))
            } else if let kind = report.kind, let rate = rates[kind] {
                current = left / rate
            }
            let later = report.later ?? []
            if let current, later.allSatisfy({ rates[$0.kind] != nil }) {
                return later.reduce(current) { $0 + $1.bytes / rates[$1.kind]! }
            }
        }
        // Otherwise the whole job's own recent speed.
        guard let first = samples.first, let last = samples.last, last.time - first.time >= 10,
              last.fraction - first.fraction >= 0.01 else { return nil }
        return (1 - fraction) / ((last.fraction - first.fraction) / (last.time - first.time))
    }

    /// Smooth the estimate: between measurements it counts down with the clock, and a new measurement pulls it only a
    /// part of the way, so it does not jump wildly.
    private mutating func reconsider(now: Double) {
        guard let value = measured(now: now) else { return }
        if let shown {
            let expected = max(0, shown.value - (now - shown.time))
            // Far out (a step of another kind has begun), it closes the gap faster.
            let pull = abs(value - expected) > max(expected, 5) ? 0.5 : 0.2
            self.shown = (expected + (value - expected) * pull, now)
        } else {
            shown = (value, now)
        }
    }

    func timeLeft(now rawNow: Double) -> TimeLeft {
        let now = max(rawNow, latest)
        if now - advanced > Self.stallAfter { return .stalled(now - advanced) }
        if let shown { return .remaining(max(0, shown.value - (now - shown.time))) }
        if let report, report.inner == nil, now - stepStarted > 15 { return .cannot(report.step) }
        return .estimating
    }

    /// The time left for the whole queue: this job's, plus the waiting jobs' sizes at this job's speed. Nil while this
    /// job cannot be estimated.
    static func queueLeft(current: Double?, currentBytes: Double, elapsed: Double, waitingBytes: Double) -> Double? {
        guard let current, currentBytes > 0, elapsed + current > 0 else { return nil }
        return current + waitingBytes * (elapsed + current) / currentBytes
    }

    static func duration(_ seconds: Double) -> String {
        // A number that is not finite, or absurdly large, is shown as a day, never allowed to crash.
        let total = Int(min(max(seconds.isFinite ? seconds : 0, 0), 86_400 * 99).rounded())
        if total >= 3600 { return String(format: "%d:%02d:%02d", total / 3600, total / 60 % 60, total % 60) }
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    /// What the line beside a progress bar says. `clock` words the time of day a job should finish.
    static func words(_ left: TimeLeft, step: String?, now: Date, clock: (Date) -> String) -> String {
        switch left {
        case .estimating:
            return "Estimating…"
        case .cannot(let name):
            return "Time left cannot be estimated during: \(name)"
        case .remaining(let seconds):
            return "\(duration(seconds)) left, finishing about \(clock(now.addingTimeInterval(seconds)))"
        case .stalled(let seconds):
            return "No progress seen for \(duration(seconds))\(step.map { " in: \($0)" } ?? ""). The job is still "
                + "running; large files can take a long time. You can wait or press Stop."
        }
    }
}
