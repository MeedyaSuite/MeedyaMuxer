// A progress bar with its percentage, step, elapsed time and time left.
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import SwiftUI

/// The bar for a job. It is read again every second, so the times keep moving while the worker is quiet.
struct JobProgressView: View {
    let title: String
    let fraction: Double
    let estimator: ProgressEstimator?
    /// The step to name where the worker sends no step of its own.
    var phase: String? = nil
    /// For a queue: the size of the running job's source and of those waiting.
    var queue: (current: Double, waiting: Double)? = nil
    @State private var saidStalled = false

    private static func clock(_ date: Date) -> String { date.formatted(date: .omitted, time: .shortened) }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let now = ProcessInfo.processInfo.systemUptime
            let step = estimator?.report?.step ?? phase
            let left = estimator?.timeLeft(now: now)
            let percent = fraction.formatted(.percent.precision(.fractionLength(0)))
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 8) {
                    ProgressView(value: min(max(fraction, 0), 1))
                        .accessibilityLabel(title)
                        .accessibilityValue("\(percent)\(step.map { ", \($0)" } ?? "")")
                    Text(percent).font(.callout.monospacedDigit()).frame(minWidth: 40, alignment: .trailing)
                        .accessibilityHidden(true)
                }
                if let estimator, let left {
                    Text([step, "\(ProgressEstimator.duration(estimator.elapsed(now: now))) elapsed",
                          ProgressEstimator.words(left, step: step, now: context.date, clock: Self.clock)]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    if case .stalled = left, let age = estimator.beatAge(now: now), age < 6 {
                        Text("The worker is still answering, so the app is not frozen; this step simply has not moved.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    if let queue {
                        let current: Double? = { if case .remaining(let value) = left { return value }; return nil }()
                        let whole = ProgressEstimator.queueLeft(current: current, currentBytes: queue.current,
                                                                elapsed: estimator.elapsed(now: now),
                                                                waitingBytes: queue.waiting)
                        Text("Whole queue: " + (whole.map {
                            ProgressEstimator.words(.remaining($0), step: nil, now: context.date, clock: Self.clock)
                        } ?? "Estimating…"))
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .onChange(of: isStalled(left)) { stalled in
                // Said once when it begins, not every second.
                guard stalled, !saidStalled else { if !stalled { saidStalled = false }; return }
                saidStalled = true
                NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [
                    .announcement: "No progress seen for a while. The job is still running.",
                    .priority: NSAccessibilityPriorityLevel.medium.rawValue])
            }
        }
    }

    private func isStalled(_ left: TimeLeft?) -> Bool {
        if case .stalled = left { return true }
        return false
    }
}
