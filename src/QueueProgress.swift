// The pure rules for the overall queue progress and the job states shown in the Queue tab (#404, D-247).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window and no files are used here, so tests/queue_progress_check.swift can check every rule on its own.
// The Remuxing and Queue tabs both show the bar built from these rules (ProgressViews.swift), so there is one answer.

import Foundation // only for Double formatting helpers; nothing is read or written

/// Where a job in the queue stands. Each row in the Queue tab carries one of these words.
enum QueueJobState: String, CaseIterable {
    /// In the list, not started.
    case waiting
    /// The worker is making it now.
    case running
    /// Finished and saved.
    case done
    /// Ended with an error; the log has the reason.
    case failed
    /// Cut short by Stop, or stopped for a detail to review; nothing was saved.
    case stopped

    /// The word shown on the row, capitalised for a badge.
    var label: String { rawValue.capitalized }
}

/// One job that has left the queue, kept in the finished list until the person clears it.
struct FinishedJob: Identifiable, Equatable {
    /// A new identity for each entry, so the same file run twice gives two rows.
    let id = UUID()
    /// The input file's name.
    let name: String
    /// How it ended: done, failed or stopped.
    let state: QueueJobState
    /// One plain sentence about the result, for example where to look next.
    let note: String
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
        let all = finished + (running.map { [$0] } ?? []) + waiting // every job in the run, in order
        guard !all.isEmpty else { return 0 } // nothing to measure
        let bySize = all.allSatisfy { $0.isFinite && $0 > 0 } // sizes are used only when all are usable
        func weight(_ size: Double) -> Double { bySize ? size : 1 } // equal weights otherwise
        let total = all.reduce(0) { $0 + weight($1) } // the whole run
        let own = min(1, max(0, runningFraction.isFinite ? runningFraction : 0)) // a bad value counts as no progress
        let done = finished.reduce(0) { $0 + weight($1) } + (running.map { weight($0) * own } ?? 0)
        return min(1, max(0, done / total))
    }

    /// The "N of M" text for the job now running, for example "3 of 7".
    /// - Parameters:
    ///   - finished: how many jobs have finished in this run.
    ///   - waiting: how many are still waiting.
    static func position(finished: Int, waiting: Int) -> String {
        "\(finished + 1) of \(finished + 1 + waiting)"
    }
}
