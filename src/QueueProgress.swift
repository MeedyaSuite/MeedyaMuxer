// The pure rules for the overall queue progress and the job states shown in the Queue tab (#404, D-247).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window and no files are used here, so tests/queue_progress_check.swift can check every rule on its own.
// The Remuxing and Queue tabs both show the bar built from these rules (ProgressViews.swift), so there is one answer.

import Foundation // only for Double formatting helpers; nothing is read or written

/// Where a job in the queue stands. Each row in the Queue tab carries one of these words.
enum QueueJobState: String, CaseIterable {
    /// In the list, not started.
    case waiting // raw value "waiting", shown as the badge text "Waiting"
    /// The worker is making it now.
    case running // raw value "running"
    /// Finished and saved.
    case done // raw value "done"
    /// Ended with an error; the log has the reason.
    case failed // raw value "failed"
    /// Cut short by Stop, or stopped for a detail to review; nothing was saved.
    case stopped // raw value "stopped"

    /// The word shown on the row, capitalised for a badge.
    // rawValue is the case name (for example "running"); capitalized turns it into "Running".
    var label: String { rawValue.capitalized }
}

/// One job that has left the queue, kept in the finished list until the person clears it.
struct FinishedJob: Identifiable, Equatable {
    /// A new identity for each entry, so the same file run twice gives two rows.
    // A constant with a default value: SwiftUI's Identifiable needs a stable id, and UUID() is unique per instance.
    // NOTE: because id is random, two FinishedJob values with identical fields are still not Equatable-equal.
    let id = UUID()
    /// The input file's name.
    let name: String // the file name only, not the whole path
    /// How it ended: done, failed or stopped.
    let state: QueueJobState // done, failed or stopped; shown as a badge
    /// One plain sentence about the result, for example where to look next.
    let note: String // a plain sentence for the Queue tab row
}

/// The arithmetic behind the overall bar and the "N of M" line.
enum QueueProgressMath {
    /// The share of the whole run that is finished, 0 to 1.
    ///
    /// Finished jobs count fully and the running job counts by its own progress. Each job is weighted by the size of
    /// its input when every size is known (above zero); if any size is missing every job counts the same, so a
    /// missing size never makes a job weigh nothing.
    /// - Parameters:
    ///   - finished: sizes in bytes of the jobs already finished in this run.
    ///   - running: size in bytes of the running job, or nil when none runs.
    ///   - runningFraction: the running job's own progress, clamped to 0 to 1.
    ///   - waiting: sizes in bytes of the jobs still waiting.
    /// - Returns: 0 when there are no jobs at all.
    static func fraction(finished: [Double], running: Double?, runningFraction: Double, waiting: [Double]) -> Double {
        // Join the three groups into one list so the totals below are taken over the whole run.
        let all = finished + (running.map { [$0] } ?? []) + waiting // every job in the run, in order
        // guard-else exits early: with no jobs the share is defined as 0 (and the division below would be 0/0).
        guard !all.isEmpty else { return 0 } // nothing to measure
        // allSatisfy is true only when every size is a real number above zero; one bad size switches to equal weights.
        let bySize = all.allSatisfy { $0.isFinite && $0 > 0 } // sizes are used only when all are usable
        // Local function: the weight of one job is its byte size, or 1 when sizes cannot be trusted.
        /// Local function: the weight of one job in the overall share, its size in bytes or 1 when sizes cannot be trusted.
        func weight(_ size: Double) -> Double { bySize ? size : 1 } // equal weights otherwise
        // reduce sums the weights of every job; this is the denominator and is above zero because `all` is not empty.
        let total = all.reduce(0) { $0 + weight($1) } // the whole run
        // Clamp to 0...1 with min/max; isFinite also rejects NaN and infinity, which would poison the sum.
        let own = min(1, max(0, runningFraction.isFinite ? runningFraction : 0)) // a bad value counts as no progress
        // Finished jobs count in full; the running job counts its weight times its own progress (0 when nothing runs).
        let done = finished.reduce(0) { $0 + weight($1) } + (running.map { weight($0) * own } ?? 0)
        // Final clamp guards against rounding that could push the share just outside 0...1.
        return min(1, max(0, done / total))
    }

    /// The "N of M" text for the job now running, for example "3 of 7".
    /// - Parameters:
    ///   - finished: how many jobs have finished in this run.
    ///   - waiting: how many are still waiting.
    static func position(finished: Int, waiting: Int) -> String {
        // String interpolation: the running job is the one after those finished; the total adds the waiting ones.
        "\(finished + 1) of \(finished + 1 + waiting)"
    }
}
