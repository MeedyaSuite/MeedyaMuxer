// Worker output reaches the window in bounded batches, and the log kept in memory is bounded (D-146, #310).
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// Takes every line the worker writes, from any thread, and hands the window at most a few batches a second. A line
/// that only says how far the job is (progress, step, statistics, a sign of life) is replaced by the next of its kind,
/// so a flood of them costs one update. Lines the app must act on are always kept, in order; other lines are kept up to
/// a limit for each batch, and the worker's own log file has them all.
final class OutputBatcher: @unchecked Sendable {
    struct Batch {
        var progress: String?
        var step: String?
        var statistics: String?
        var alive = false
        /// Plain log lines and the lines the app acts on, in the order they came.
        var lines: [String] = []
        /// How many plain log lines were left out of this batch because of the limit.
        var dropped = 0
    }

    static let coalesced = ["MEEDYA_PROGRESS=", "MEEDYA_STEP=", "MEEDYA_STATISTICS=", "MEEDYA_BEAT="]
    private let lock = NSLock()
    private let interval: Double
    private let limit: Int
    private var pending = Batch()
    private var plain = 0
    private var last = -Double.infinity
    private var done = false
    private var failed: Error?

    init(interval: Double = 0.12, plainLinesPerBatch: Int = 400) {
        self.interval = interval
        limit = plainLinesPerBatch
    }

    func add(_ line: String) {
        lock.lock(); defer { lock.unlock() }
        if line.hasPrefix("MEEDYA_PROGRESS=") { pending.progress = line }
        else if line.hasPrefix("MEEDYA_STEP=") { pending.step = line }
        else if line.hasPrefix("MEEDYA_STATISTICS=") { pending.statistics = line }
        else if line.hasPrefix("MEEDYA_BEAT=") { pending.alive = true }
        else if line.hasPrefix("MEEDYA_") { pending.lines.append(line) }
        else if plain < limit { plain += 1; pending.lines.append(line) }
        else { pending.dropped += 1 }
    }

    func finish(_ error: Error? = nil) {
        lock.lock(); defer { lock.unlock() }
        done = true
        failed = error
    }

    var isFinished: Bool { lock.lock(); defer { lock.unlock() }; return done }
    var failure: Error? { lock.lock(); defer { lock.unlock() }; return failed }

    /// The next batch, or nil when it is too soon or nothing came. `force` hands over what is left at the end.
    func drain(now: Double, force: Bool = false) -> Batch? {
        lock.lock(); defer { lock.unlock() }
        // A clock that went backwards is not waited for.
        guard force || now - last >= interval || now < last else { return nil }
        let empty = pending.progress == nil && pending.step == nil && pending.statistics == nil && !pending.alive
            && pending.lines.isEmpty && pending.dropped == 0
        guard !empty else { return nil }
        last = now
        let batch = pending
        pending = Batch()
        plain = 0
        return batch
    }
}

/// The part of the Run Log kept in memory: the newest lines, within a fixed size. The worker's log file has the rest.
struct BoundedLog {
    static let limit = 120_000
    static let kept = 80_000
    private(set) var text = ""

    /// The newest lines of a long text, starting at a line start so that none is shown half.
    static func shortened(_ text: String) -> String {
        var cut = String(decoding: text.utf8.suffix(kept), as: UTF8.self)
        if let newline = cut.firstIndex(of: "\n") { cut = String(cut[cut.index(after: newline)...]) }
        return "(Earlier lines are in the Run Log file.)\n" + cut
    }

    mutating func append(_ more: String) {
        text.append(more)
        if text.utf8.count > Self.limit { text = Self.shortened(text) }
    }
}
