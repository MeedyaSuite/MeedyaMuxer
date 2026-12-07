// A progress bar with its percentage, step, elapsed time and time left.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: these small views are shared by the Remuxing, Queue and other tabs. The numbers (fraction, time left,
// how long ago the worker last said it was alive) come from ProgressEstimator (ProgressEstimate.swift) and from
// QueueProgressMath; this file only draws them and makes them readable by VoiceOver.
// AppKit is needed for NSAccessibility (the spoken announcement below): https://developer.apple.com/documentation/appkit
import AppKit
// SwiftUI draws the views (https://developer.apple.com/documentation/swiftui/view).
import SwiftUI

/// The bar for a job. It is read again every second, so the times keep moving while the worker is quiet.
///
/// Shows a progress bar, the percentage, then one line of "step, elapsed, time left" and, for a queue, a line for the
/// whole queue. It also tells VoiceOver once when progress has stalled.
struct JobProgressView: View {
    /// Used as the spoken label of the bar, for VoiceOver.
    let title: String // spoken label of the bar
    /// How much of the job is done, 0 to 1 (values outside are clamped when drawn).
    let fraction: Double // 0 to 1; clamped when drawn
    /// The timing model for this job; nil before the job has started reporting, in which case only the bar is shown.
    let estimator: ProgressEstimator? // nil until the job reports, then the time-left model is used
    /// The step to name where the worker sends no step of its own.
    var phase: String? = nil // optional fallback step text; nil means none
    /// For a queue: the size of the running job's source and of those waiting.
    var queue: (current: Double, waiting: Double)? = nil // sizes in bytes of the running job and of those waiting; nil outside the queue
    // Remembers that the "no progress" announcement was already made, so it is said once per stall.
    @State private var saidStalled = false

    // Formats a time of day for "finishes at ..." text, in the person's own time style (for example 14:05 or 2:05 PM).
    /// Formats a time of day for "finishes at ..." text in the person's own style.
    private static func clock(_ date: Date) -> String { date.formatted(date: .omitted, time: .shortened) }

    // Body: a TimelineView re-runs its content every second, so the elapsed time and time left keep moving even when no new progress line arrives.
    /// The progress bar with elapsed time, time left and the current step; a one-second timeline keeps the times moving.
    var body: some View {
        // .periodic(from:by:) fires once a second.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            // systemUptime is a steady clock in seconds that does not jump when the person changes the date or time; the estimator uses the same clock.
            let now = ProcessInfo.processInfo.systemUptime
            // The worker's own step name if it sent one, otherwise the fallback phase text (may be nil).
            let step = estimator?.report?.step ?? phase
            // What can be said about the time left (estimating, cannot, remaining, stalled); nil without an estimator.
            let left = estimator?.timeLeft(now: now)
            // The percentage text, rounded to a whole number, in the person's number style.
            let percent = fraction.formatted(.percent.precision(.fractionLength(0)))
            // The bar row on top, then up to three small text lines under it.
            VStack(alignment: .leading, spacing: 2) {
                // Bar and percentage side by side.
                HStack(spacing: 8) {
                    // A determinate bar; min(max(...)) clamps the value into 0...1 so a stray value cannot break the layout.
                    ProgressView(value: min(max(fraction, 0), 1))
                        // Spoken name of the bar.
                        .accessibilityLabel(title)
                        // Spoken value: the percentage, then the step if there is one.
                        .accessibilityValue("\(percent)\(step.map { ", \($0)" } ?? "")")
                    // The percentage, in digits of equal width so it does not jiggle while counting; hidden from VoiceOver because the bar already speaks it.
                    Text(percent).font(.callout.monospacedDigit()).frame(minWidth: 40, alignment: .trailing)
                        .accessibilityHidden(true) // VoiceOver is told once by the bar, so the percentage text is hidden from it
                }
                // Only when there is a timing model and an estimate can be said.
                if let estimator, let left {
                    // One caption line built from up to three parts joined with a middle dot: the step, the elapsed time and the words for the time left.
                    Text([step, "\(ProgressEstimator.duration(estimator.elapsed(now: now))) elapsed",
                          ProgressEstimator.words(left, step: step, now: context.date, clock: Self.clock)]
                        // compactMap drops the nil parts (no step).
                        .compactMap { $0 }.joined(separator: " · "))
                        // Small text with equal-width digits.
                        .font(.caption.monospacedDigit())
                        // Grey, because it is supporting information.
                        .foregroundStyle(.secondary)
                        // Lets the line wrap to as many lines as it needs instead of being cut off.
                        .fixedSize(horizontal: false, vertical: true)
                    // Only for a stall, and only when the worker said it was alive in the last 6 seconds: then the app is not frozen.
                    if case .stalled = left, let age = estimator.beatAge(now: now), age < 6 {
                        // Reassurance for the person.
                        Text("The worker is still answering, so the app is not frozen; this step simply has not moved.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) // small grey text
                    }
                    // For a queue run: also estimate the whole queue.
                    if let queue {
                        // The seconds left for this job, or nil when no estimate (an immediately-called closure so a `case` pattern can be used inside an expression).
                        let current: Double? = { if case .remaining(let value) = left { return value }; return nil }()
                        // This job's time left plus the waiting jobs, scaled by size at this job's speed (see ProgressEstimator.queueLeft).
                        let whole = ProgressEstimator.queueLeft(current: current, currentBytes: queue.current,
                                                                elapsed: estimator.elapsed(now: now),
                                                                waitingBytes: queue.waiting)
                        // The queue line, or "Estimating..." while there is no figure.
                        Text("Whole queue: " + (whole.map {
                            ProgressEstimator.words(.remaining($0), step: nil, now: context.date, clock: Self.clock)
                        } ?? "Estimating…"))
                            .font(.caption.monospacedDigit()) // small text with digits of equal width so the time does not jiggle
                            .foregroundStyle(.secondary) // grey, secondary information
                    }
                }
            }
            // Reacts when "stalled" becomes true or false.
            .onChange(of: isStalled(left)) { stalled in
                // Said once when it begins, not every second.
                // Reset the flag when the stall ends; do nothing if it is not stalled or it was already announced.
                guard stalled, !saidStalled else { if !stalled { saidStalled = false }; return }
                // Remember so it is not repeated every second.
                saidStalled = true
                // Ask VoiceOver to speak a message now (an announcement), because a changing text line is not read out by itself.
                NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [
                    // The words to speak.
                    .announcement: "No progress seen for a while. The job is still running.",
                    // Medium priority: heard after what is being spoken, but not dropped.
                    .priority: NSAccessibilityPriorityLevel.medium.rawValue])
            }
        }
    }

    // True only for the .stalled case of TimeLeft (nil and other cases give false). A helper because `if case` cannot be used inside the onChange expression.
    /// True only for the stalled case of TimeLeft; a helper because `if case` cannot be used inside the onChange expression.
    private func isStalled(_ left: TimeLeft?) -> Bool {
        // Pattern match on the enum case, ignoring its associated number of seconds.
        if case .stalled = left { return true }
        // Anything else.
        return false
    }
}

/// The overall bar for a queue run, with its percentage and the "N of M" line. The Remuxing tab and the Queue tab both
/// show this one view, so the two can never disagree (#404, D-247). The numbers come from QueueProgressMath.
///
/// Used by two tabs so the numbers can never differ.
struct QueueOverallProgressView: View {
    /// The words above the bar, for example "Queue Progress".
    let label: String // heading text
    /// The share of the whole run that is finished, 0 to 1.
    let fraction: Double // 0 to 1 share of the whole run
    /// The "N of M" line with the file name, or nil to leave it out where the status line already says it.
    var position: String? = nil // nil leaves the "N of M" line out

    // A bar with a label and percentage, and optionally a "N of M" line.
    /// The overall bar: the label with its percentage, the bar, and the optional position line.
    var body: some View {
        VStack(alignment: .leading, spacing: 2) { // a vertical stack with the label row, the bar and the position line
            // The bar with its label and percentage, as the Remuxing tab has always shown it.
            // The trailing closures give the bar its label (the first) and its current-value label (the second).
            ProgressView(value: min(max(fraction, 0), 1)) {
                // The label above the bar.
                Text(label)
            // The second closure of ProgressView supplies the label shown at the right of the bar.
            } currentValueLabel: {
                // The percentage as a whole number, in equal-width digits.
                Text(fraction, format: .percent.precision(.fractionLength(0))).monospacedDigit()
            }
            // Which job of how many is running, for the Queue tab.
            if let position {
                // One line, shortened in the middle if it is too long so both the "N of M" and the end of the file name show.
                Text(position).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
            }
        }
    }
}

/// A small word showing where a job stands: waiting, running, done, failed or stopped. Colour is never the only sign.
///
/// Used in the Queue tab rows. Each state has its own symbol and word.
struct JobStateBadge: View {
    /// The state to show.
    let state: QueueJobState // the job's state, which also picks the icon and the word

    /// The symbol that goes with each word, so the meaning does not rest on colour alone.
    private var symbol: String {
        // One symbol per state, from SF Symbols (Apple's built-in icon set).
        switch state {
        // Queued but not started: a clock.
        case .waiting: return "clock"
        // Working now: a play button.
        case .running: return "play.circle"
        // Finished successfully: a tick.
        case .done: return "checkmark.circle"
        // Ended with an error: a cross in an octagon (like a stop sign).
        case .failed: return "xmark.octagon"
        // Stopped by the person: a stop button.
        case .stopped: return "stop.circle"
        }
    }

    /// The badge: the state's symbol and word, red only for a failure.
    var body: some View {
        // Icon plus word. The word comes from QueueJobState.label.
        Label(state.label, systemImage: symbol)
            .font(.caption) // small text
            // Only a failure is red; every other state is plain grey. Colour is never the only cue because the symbol and word differ too.
            .foregroundStyle(state == .failed ? Color.red : Color.secondary)
            // VoiceOver reads the word.
            .accessibilityLabel(state.label)
    }
}
