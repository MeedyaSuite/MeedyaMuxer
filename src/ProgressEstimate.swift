// The time left for a running job: estimated only from what has been measured, smoothed, and never made up.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the worker (job_progress.py) prints MEEDYA_PROGRESS, MEEDYA_STEP and MEEDYA_BEAT lines (D-146).
// The app decodes them into a StepReport and feeds them, with the current time, to a ProgressEstimator, which works
// out a TimeLeft and ProgressEstimator.words() turns that into the sentence under the progress bar (shown by
// ProgressViews.swift and QueueProgress.swift). It estimates only from measured speeds: the job's own recent speed,
// the speed of the current step, and the speeds learned for each kind of step on earlier jobs on this Mac. Where
// nothing can be measured it says so ("Estimating", "cannot be estimated") rather than inventing a number. Time is
// always passed in by the caller so a test can use its own clock.

// Foundation supplies Date, String(format:) and the settings store types.
import Foundation

/// The step the worker is in, as MEEDYA_STEP sends it (D-146).
/// Mirrors the JSON object job_progress.py prints after MEEDYA_STEP= (one Decodable struct, so JSONDecoder can fill it directly). Equatable lets tests compare reports.
struct StepReport: Decodable, Equatable {
    /// A step that has not started yet: its kind ('read' or 'write') and the bytes it is expected to move; used to price the rest of the job at the speed learned for that kind.
    struct Later: Decodable, Equatable {
        // 'read' or 'write', the kind of work, so that a speed learned for one kind is used only for steps of that kind.
        let kind: String
        // The step's expected size in bytes (JSON numbers decode as Double).
        let bytes: Double
    }
    /// The step in plain words, as shown to the person (for example "Checking the result"); also the identity used to notice that a new step has begun.
    let step: String // a plain sentence; a change of step text is how a new step is noticed
    /// 'read' or 'write'; optional because older workers may not send it.
    let kind: String? // "read" or "write"; nil from an older worker
    /// How far the step is, or nil where it cannot be told.
    let inner: Double? // nil when the step cannot say how far it is
    /// The step's expected bytes; nil if not sent.
    let bytes: Double? // nil if the worker did not send it
    /// The bytes of the step still to go, as the worker counts them; nil if not sent.
    let left: Double? // nil if the worker did not send it
    /// The steps still waiting after this one, nil if not sent.
    let later: [Later]? // nil if the worker did not send it
}

/// What can be said about the time left.
/// The answer the progress line shows, one case per honest thing that can be said. Equatable so tests and SwiftUI can compare it.
enum TimeLeft: Equatable {
    /// Not enough measured yet.
    case estimating // too little measured to say anything
    /// The step in words that cannot be estimated.
    case cannot(String) // the String is the step name
    /// A measured estimate, in seconds.
    case remaining(Double) // the Double is seconds
    /// Nothing has advanced for this many seconds. The job is not stopped.
    case stalled(Double) // the Double is seconds without progress
}

/// Estimates the time left from the progress of the last minute and from the speeds measured on this Mac for steps
/// not yet started. Every call is given the time, so that a test can use its own clock.
/// A value type (struct) so a test can copy it; its mutating methods take the current time as an argument instead of reading the clock. Fed by MEEDYA_PROGRESS (progress), MEEDYA_STEP (step) and MEEDYA_BEAT (alive) lines, read by timeLeft(now:). The speeds learned for each kind are saved in settings so the next job can estimate earlier.
struct ProgressEstimator {
    /// Seconds of recent measurements kept for working out the speed.
    static let window = 60.0 // 60 seconds of samples
    /// Seconds without any advance after which the job is reported as stalled (not stopped: it may be a long silent step).
    static let stallAfter = 60.0 // 60 seconds without advance
    /// Where the learned speeds (bytes a second, by kind of step) are kept in the app's settings.
    static let ratesKey = "progress.rates" // the settings key; learned speeds survive between runs

    /// The most measurements kept, however fast they arrive.
    // Upper limit on stored measurements, so a chatty worker cannot grow the arrays without end.
    static let capacity = 240

    // The time the job began (seconds on the caller's clock); readable outside, changeable only inside.
    private(set) var started: Double
    /// Time only goes forward here: a clock that is set back (or a Mac that slept) is read as no time passing.
    private var latest: Double // the latest clock reading seen; only moves forward
    // The time of the last MEEDYA_BEAT line, nil until one arrives.
    private(set) var beat: Double?
    // How many measurements are held, whole-job and step together; tests use it to check that the arrays stay bounded.
    var sampleCount: Int { samples.count + stepSamples.count }
    // The whole job's fraction so far, 0 to 1.
    private(set) var fraction = 0.0
    // The latest step report, nil before the first MEEDYA_STEP line.
    private(set) var report: StepReport?
    // Learned speed in bytes a second for each kind of step, loaded from and saved to settings.
    private(set) var rates: [String: Double]
    // Recent (time, whole-job fraction) points: the basis for the fallback estimate.
    private var samples: [(time: Double, fraction: Double)]
    // The last time any progress was seen, for the stall test.
    private var advanced: Double
    // When the current step began, used for its measured speed and for the "cannot estimate" delay.
    private var stepStarted: Double
    // Recent (time, bytes left in the step) points for the current step's own speed.
    private var stepSamples: [(time: Double, left: Double)] = []
    // The smoothed estimate that is shown, with the time it was set; counts down with the clock between measurements.
    private var shown: (value: Double, time: Double)?

    // - Parameter now: the time the job began; `store`: where earlier learned speeds are kept (nil in tests).
    // The speeds are read as a dictionary of Doubles, and any that is zero, negative, infinite or not a number is dropped so a damaged setting cannot give a nonsense estimate.
    /// Starts the model at time `now`; earlier learned speeds are read from `store` (nil in tests).
    init(now: Double, store: SettingsStore? = nil) {
        // The job begins at the time given.
        started = now
        // No later time has been seen yet.
        latest = now
        // The job counts as having advanced at its start, so the stall test begins from here.
        advanced = now
        // The first step is taken to begin with the job.
        stepStarted = now
        // The whole-job history starts with one point: zero progress at the start time.
        samples = [(now, 0)]
        // Restore the learned speeds from settings (empty when there is no store or no saved value) and keep only usable ones.
        rates = (store?.object(forKey: Self.ratesKey) as? [String: Double] ?? [:]).filter { $0.value.isFinite && $0.value > 0 }
    }

    /// Saves the learned speeds so the next job starts with them. Called by the queue when a job ends.
    func save(to store: SettingsStore) { store.set(rates, forKey: Self.ratesKey) }

    /// Seconds since the job began; `max(now, latest)` ignores a clock set back, and the outer max keeps it at least 0.
    func elapsed(now: Double) -> Double { max(0, max(now, latest) - started) }

    /// The whole job's fraction. It never goes back.
    /// The worker said it is alive.
    /// Records the time of a heartbeat; used by beatAge to tell a worker that is quiet but alive from one that has died.
    mutating func alive(now: Double) { beat = max(now, latest) }

    /// Seconds since the worker last said it was alive, or nil when it never has.
    /// `beat.map` runs only when a heartbeat exists, so the result is nil otherwise.
    func beatAge(now: Double) -> Double? { beat.map { max(0, max(now, latest) - $0) } }

    /// The worker reported the whole job's fraction.
    /// - Parameter value: 0 to 1; a value that is not finite is ignored, and one lower than before is raised to the old value, so it never goes back. `rawNow`: the time on the caller's clock.
    // NOTE: the doc line "The whole job's fraction. It never goes back." above alive() is a leftover that belongs to this function; reason not recorded.
    /// Records the whole job's fraction at time `rawNow`; it never goes back (a lower value is raised to the old one).
    mutating func progress(_ value: Double, now rawNow: Double) {
        // Time only moves forward: a clock set back, or a Mac that slept, counts as no time passing.
        let now = max(rawNow, latest)
        // Remember the newest time seen.
        latest = now
        // NaN or infinity (a damaged line) is dropped silently.
        guard value.isFinite else { return }
        // Clamp into [fraction, 1]: never backwards, never above 1. The new constant shadows the parameter.
        let value = min(max(value, fraction), 1)
        // Ignore a change of less than 0.01 percent, which is noise and would only fill the arrays.
        guard value > fraction + 0.0001 else { return }
        // If the job has been silent for a long time, forget the old points before adding this one, so the pause is not counted into the speed.
        resumeAfterStall(now: now)
        // Accept the new fraction.
        fraction = value
        // Record that the job advanced just now (the stall clock restarts).
        advanced = now
        // Add the point; a tuple (time, fraction).
        samples.append((now, value))
        // Drop points older than the window (&samples passes the array by reference).
        trim(&samples, now: now) { $0.time }
        // Update the smoothed estimate from the new measurement.
        reconsider(now: now)
    }

    /// The worker reported a new or updated step. When the step's words change, the speed of the step that finished is learned.
    /// - Parameter next: the decoded MEEDYA_STEP report; `rawNow`: the time on the caller's clock.
    mutating func step(_ next: StepReport, now rawNow: Double) {
        // Time only moves forward, as in progress().
        let now = max(rawNow, latest)
        // Remember the newest time seen.
        latest = now
        // A different step has begun (the old report is nil on the very first line, so nothing is learned then).
        if let old = report, old.step != next.step {
            // The speed of the finished step teaches what its kind does on this Mac.
            // How long the finished step took.
            let seconds = now - stepStarted
            // Learn only from a step that ran at least 2 seconds and had a kind and a size; shorter ones give a wild speed.
            if seconds >= 2, let kind = old.kind, let bytes = old.bytes, bytes > 0 {
                // Bytes a second this step managed (its expected size over the time it took).
                let rate = bytes / seconds
                // Average with the earlier rate for the kind (half each), or take the new one when there is none: smooths it without remembering every job.
                rates[kind] = rates[kind].map { $0 * 0.5 + rate * 0.5 } ?? rate
            }
            // The new step starts now.
            stepStarted = now
            // Its measurements start empty.
            stepSamples = []
            // A new step counts as movement, so the job is not called stalled.
            advanced = now
            // The last number was about the last step. It is measured afresh rather than carried over.
            // Drop the old smoothed value.
            shown = nil
        // The first report (there is no report yet): the step is taken to have begun about now.
        } else if report == nil {
            // The very first report: the step began about now.
            stepStarted = now
        }
        // Record the bytes left only for a step that can tell how far it is (inner is not nil); other steps are timed from their kind's learned speed.
        if let left = next.left, next.inner != nil {
            // If the bytes left have fallen, work is moving again: forget any long stall first, then mark the advance.
            if let last = stepSamples.last, left < last.left { resumeAfterStall(now: now); advanced = now }
            // Add the (time, bytes left) point.
            stepSamples.append((now, left))
            // Keep the recent ones only.
            trim(&stepSamples, now: now) { $0.time }
        }
        // Keep this report as the current one (its later steps and kind are used by measured()).
        report = next
        // Update the smoothed estimate from the new report.
        reconsider(now: now)
    }

    /// Keep the last minute, and always the last two measurements.
    /// - Parameter list: an array of any measurement type (a generic Sample); `time`: how to read a measurement's time. Removes from the front while there are more than two and the oldest is outside the window or the list is over capacity.
    private func trim<Sample>(_ list: inout [Sample], now: Double, time: (Sample) -> Double) {
        // Always keep at least two points, or no speed could be worked out.
        while list.count > 2 && (time(list[0]) < now - Self.window || list.count > Self.capacity) { list.removeFirst() }
    }

    /// A long silence must not be counted into the speed once work moves again.
    /// If the silence lasted longer than stallAfter, start the speed measurements afresh from now.
    private mutating func resumeAfterStall(now: Double) {
        // Not a stall: leave the history alone.
        guard now - advanced > Self.stallAfter else { return }
        // Start the whole-job history again from this point.
        samples = [(now, fraction)]
        // And the step's history.
        stepSamples = []
        // And the smoothed value: it was based on the old speed.
        shown = nil
    }

    /// The unsmoothed estimate, or nil where there is nothing measured to go on.
    /// Order of preference: (1) the current step's own recent speed (or the learned one for its kind) plus each later step priced at its kind's learned speed; (2) the whole job's recent speed. Returns seconds. Note: the `now` parameter is not used in the body.
    private func measured(now: Double) -> Double? {
        // Defensive: a bad fraction gives no estimate.
        if !fraction.isFinite { return nil }
        // Approach (1) needs a step report that says how many bytes are left.
        if let report, let left = report.left {
            // This step at its own recent speed (or the learned one), and each later step at its kind's speed.
            // Seconds the current step still needs.
            var current: Double?
            // Use the step's own speed when at least 8 seconds of measurements show the bytes falling: seconds = bytes left / (bytes a second).
            if let first = stepSamples.first, let last = stepSamples.last, last.time - first.time >= 8, first.left > last.left {
                // Seconds left = bytes left / (bytes a second the step has managed in the measured window).
                current = left / ((first.left - last.left) / (last.time - first.time))
            // Otherwise use the speed learned for this kind of step on earlier steps or jobs.
            } else if let kind = report.kind, let rate = rates[kind] {
                // Seconds left = bytes left / the learned bytes a second for this kind.
                current = left / rate
            }
            // The steps after this one (an empty list when none were sent).
            let later = report.later ?? []
            // Only when every later step's kind has a learned speed; otherwise any total would be a guess. `$0` and `$1` are Swift's names for the closure's arguments; `!` is safe here because allSatisfy just proved each rate exists.
            if let current, later.allSatisfy({ rates[$0.kind] != nil }) {
                // Add each later step's bytes at its kind's learned speed to the current step's seconds.
                return later.reduce(current) { $0 + $1.bytes / rates[$1.kind]! }
            }
        }
        // Otherwise the whole job's own recent speed.
        // Approach (2): the whole job's progress needs at least 10 seconds of points that moved by at least 1 percent. The estimate is the fraction left divided by the fraction per second.
        guard let first = samples.first, let last = samples.last, last.time - first.time >= 10,
              // The second condition: the fraction must have grown by at least 0.01 (one percent) over those samples, otherwise there is no usable speed.
              last.fraction - first.fraction >= 0.01 else { return nil }
        // Seconds left = (1 - fraction) / (fraction per second).
        return (1 - fraction) / ((last.fraction - first.fraction) / (last.time - first.time))
    }

    /// Smooth the estimate: between measurements it counts down with the clock, and a new measurement pulls it only a
    /// part of the way, so it does not jump wildly.
    /// - Parameter now: the time of this measurement. Does nothing when nothing is measured yet.
    private mutating func reconsider(now: Double) {
        // A new raw estimate, or leave the shown one as it is.
        guard let value = measured(now: now) else { return }
        // A value is already shown: first count it down by the time passed, then move it part of the way to the new estimate.
        if let shown {
            // What the shown value would be now, if no new measurement had come.
            let expected = max(0, shown.value - (now - shown.time))
            // Far out (a step of another kind has begun), it closes the gap faster.
            // If the new estimate is far from it (more than the larger of itself and 5 seconds), pull half way; otherwise a fifth, so small changes are smoothed.
            let pull = abs(value - expected) > max(expected, 5) ? 0.5 : 0.2
            // Move toward the new estimate by `pull` and stamp the time; `self.` is needed because `shown` is shadowed by the if-let.
            self.shown = (expected + (value - expected) * pull, now)
        } else {
            // First estimate: show it as it is.
            shown = (value, now)
        }
    }

    /// What to show now. Order of tests: stalled, a smoothed estimate, a step that cannot be timed, otherwise still estimating.
    /// - Parameter rawNow: the time on the caller's clock.
    func timeLeft(now rawNow: Double) -> TimeLeft {
        // Time never goes back, as elsewhere.
        let now = max(rawNow, latest)
        // Nothing has advanced for over a minute: say so, with how long. The job may still be running.
        if now - advanced > Self.stallAfter { return .stalled(now - advanced) }
        // The smoothed value counted down by the time since it was set, never below 0.
        if let shown { return .remaining(max(0, shown.value - (now - shown.time))) }
        // A step that reports no position for over 15 seconds cannot be timed; say which step.
        if let report, report.inner == nil, now - stepStarted > 15 { return .cannot(report.step) }
        // Not enough measured yet.
        return .estimating
    }

    /// The time left for the whole queue: this job's, plus the waiting jobs' sizes at this job's speed. Nil while this
    /// job cannot be estimated.
    /// - Parameter current: the seconds left for this job, nil if unknown; `currentBytes`: its total size; `elapsed`: seconds so far; `waitingBytes`: the sizes of the queued jobs added together.
    /// - Returns: nil if this job cannot be estimated; otherwise this job's time plus the waiting jobs' bytes at this job's speed (its whole expected duration, elapsed + current, divided by its bytes).
    static func queueLeft(current: Double?, currentBytes: Double, elapsed: Double, waitingBytes: Double) -> Double? {
        // Without an estimate, a size or any duration the rate would be undefined (division by zero).
        guard let current, currentBytes > 0, elapsed + current > 0 else { return nil }
        // Seconds for the rest of this job plus the waiting bytes at this job's average speed.
        return current + waitingBytes * (elapsed + current) / currentBytes
    }

    /// Words a number of seconds as m:ss, or h:mm:ss from one hour.
    /// - Parameter seconds: the time; a number that is not finite is treated as 0.
    /// - Returns: the text; bad numbers are made safe first.
    static func duration(_ seconds: Double) -> String {
        // A number that is not finite, or absurdly large, is shown as a day, never allowed to crash.
        // NOTE: the clamp below is 99 days (86_400 * 99 seconds), not one day as the comment above says.
        // NaN or infinity counts as 0; the value is clamped to 0...99 days and rounded, because Int(...) of a huge or NaN Double would crash.
        let total = Int(min(max(seconds.isFinite ? seconds : 0, 0), 86_400 * 99).rounded())
        // An hour or more: h:mm:ss (%d is a number, %02d a number padded to two digits).
        if total >= 3600 { return String(format: "%d:%02d:%02d", total / 3600, total / 60 % 60, total % 60) }
        // Under an hour: m:ss.
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    /// What the line beside a progress bar says. `clock` words the time of day a job should finish.
    /// - Parameter left: what timeLeft returned; `step`: the current step's words, shown when stalled; `now`: the current time; `clock`: turns a Date into a time-of-day text (passed in so tests need not depend on the time zone).
    /// - Returns: the sentence for the line under the bar.
    static func words(_ left: TimeLeft, step: String?, now: Date, clock: (Date) -> String) -> String {
        // One sentence for each kind of answer.
        switch left {
        case .estimating: // the model has too little data
            // Not enough measured yet.
            return "Estimating…"
        case .cannot(let name): // the step cannot be timed
            // The step cannot be timed; say which.
            return "Time left cannot be estimated during: \(name)"
        case .remaining(let seconds): // a measured estimate
            // The countdown and the time of day when it should finish.
            return "\(duration(seconds)) left, finishing about \(clock(now.addingTimeInterval(seconds)))"
        case .stalled(let seconds): // no movement for a long time
            // Stalled: reassure that the job is not stopped and say how to stop it.
            return "No progress seen for \(duration(seconds))\(step.map { " in: \($0)" } ?? ""). The job is still "
                // The second half of the sentence, joined with `+` so the line stays readable.
                + "running; large files can take a long time. You can wait or press Stop."
        }
    }
}
