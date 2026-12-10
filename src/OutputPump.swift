// Worker output reaches the window in bounded batches, and the log kept in memory is bounded (D-146, #310).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: the app starts the Python worker as a process and reads its output on a background thread. Doing one
// window update per line would freeze the interface when the worker prints thousands of lines, so each line goes to an
// OutputBatcher, and the window asks for a batch on a timer (drain). BoundedLog then keeps only the newest part of the
// log text in memory (the worker also writes the whole log to a file). Lines starting "MEEDYA_" are the worker's
// protocol lines to the app; see CatalogChoices for some of them.
// Foundation: NSLock and String (https://developer.apple.com/documentation/foundation).
import Foundation

/// Takes every line the worker writes, from any thread, and hands the window at most a few batches a second. A line
/// that only says how far the job is (progress, step, statistics, a sign of life) is replaced by the next of its kind,
/// so a flood of them costs one update. Lines the app must act on are always kept, in order; other lines are kept up to
/// a limit for each batch, and the worker's own log file has them all.
///
/// @unchecked Sendable: the class is shared between the reader thread (add, finish) and the main thread (drain);
/// every access to its state takes `lock`, which the compiler cannot check, so the promise is made by hand.
final class OutputBatcher: @unchecked Sendable {
    /// What one drain hands to the window.
    struct Batch {
        // The newest MEEDYA_PROGRESS= line, or nil if none arrived.
        var progress: String?
        // The newest MEEDYA_STEP= line.
        var step: String?
        // The newest MEEDYA_STATISTICS= line.
        var statistics: String?
        // True if at least one MEEDYA_BEAT= sign of life arrived (the beat text itself is not needed).
        var alive = false
        /// Plain log lines and the lines the app acts on, in the order they came.
        var lines: [String] = [] // the lines in arrival order
        /// How many plain log lines were left out of this batch because of the limit.
        var dropped = 0 // a count; the lines themselves are gone
    }

    // The four line kinds that are replaced by newer ones or only flagged; `add(_:)` tests for these same names, so the list and the code cannot drift apart.
    private static let progressPrefix = "MEEDYA_PROGRESS=", stepPrefix = "MEEDYA_STEP=", statisticsPrefix = "MEEDYA_STATISTICS=", beatPrefix = "MEEDYA_BEAT="
    // The same four prefixes as a list.
    static let coalesced = [progressPrefix, stepPrefix, statisticsPrefix, beatPrefix]
    // Guards all the mutable state below.
    private let lock = NSLock()
    // Smallest time (seconds) between two batches.
    private let interval: Double
    // Most plain log lines kept in one batch.
    private let limit: Int
    // The batch being collected.
    private var pending = Batch()
    // Plain log lines taken into the pending batch so far.
    private var plain = 0
    // Time of the last batch handed out; -infinity so the first drain is never "too soon".
    private var last = -Double.infinity
    // Set when the worker has ended.
    private var done = false
    // The error that ended the worker, if any.
    private var failed: Error?

    // Defaults: about 8 batches a second (0.12 s) and 400 plain lines per batch.
    /// Sets the batch interval (default 0.12 s, about 8 batches a second) and the plain-line limit (default 400 per batch).
    init(interval: Double = 0.12, plainLinesPerBatch: Int = 400) {
        // Store the interval.
        self.interval = interval
        // Store the line limit.
        limit = plainLinesPerBatch
    }

    /// Takes one line from the worker. Safe to call from any thread.
    /// Progress, step and statistics lines overwrite the earlier one of the same kind (only the newest matters); a beat
    /// only sets a flag; other MEEDYA_ lines are protocol lines the app acts on, so they are always kept in order; the
    /// rest is plain log text, kept up to the limit per batch and counted as dropped after that.
    func add(_ line: String) {
        // defer unlocks when the function exits by any path.
        lock.lock(); defer { lock.unlock() }
        // Replace any earlier progress line.
        if line.hasPrefix(Self.progressPrefix) { pending.progress = line }
        // Replace any earlier step line.
        else if line.hasPrefix(Self.stepPrefix) { pending.step = line }
        // Replace any earlier statistics line.
        else if line.hasPrefix(Self.statisticsPrefix) { pending.statistics = line }
        // A beat just proves the worker is alive.
        else if line.hasPrefix(Self.beatPrefix) { pending.alive = true }
        // Any other protocol line must never be lost or reordered.
        else if line.hasPrefix("MEEDYA_") { pending.lines.append(line) }
        // Ordinary log text, while room remains.
        else if plain < limit { plain += 1; pending.lines.append(line) }
        // Over the limit: count it so the window can say lines were left out.
        else { pending.dropped += 1 }
    }

    /// Marks the worker as ended, with the error if it failed. Remaining lines can still be drained afterwards.
    func finish(_ error: Error? = nil) {
        // Unlock on exit.
        lock.lock(); defer { lock.unlock() }
        // The worker has stopped.
        done = true
        // Keep the error (nil for a normal end).
        failed = error
    }

    // Thread-safe read of `done`.
    var isFinished: Bool { lock.lock(); defer { lock.unlock() }; return done }
    // Thread-safe read of `failed`.
    var failure: Error? { lock.lock(); defer { lock.unlock() }; return failed }

    /// The next batch, or nil when it is too soon or nothing came. `force` hands over what is left at the end.
    ///
    /// - Parameters:
    ///   - now: The current time in seconds, from any steady clock; passed in so tests control time.
    ///   - force: true to ignore the interval, used once at the end so the last lines are not stuck waiting.
    /// - Returns: The collected batch (and starts a new one), or nil when the interval has not passed or nothing is waiting.
    func drain(now: Double, force: Bool = false) -> Batch? {
        // Unlock on exit.
        lock.lock(); defer { lock.unlock() }
        // A clock that went backwards is not waited for.
        // Too soon means wait; but if the clock moved backwards (now < last) hand over at once rather than wait for ever.
        guard force || now - last >= interval || now < last else { return nil }
        // True when the pending batch holds nothing at all.
        let empty = pending.progress == nil && pending.step == nil && pending.statistics == nil && !pending.alive
            // The second half of the condition: no lines and nothing dropped.
            && pending.lines.isEmpty && pending.dropped == 0
        // Nothing to hand over.
        guard !empty else { return nil }
        // Remember when this batch went out.
        last = now
        // Take the batch...
        let batch = pending
        // ...and start an empty one.
        pending = Batch()
        // The new batch starts with no plain lines counted.
        plain = 0
        // Give the window its batch.
        return batch
    }
}

/// The part of the Run Log kept in memory: the newest lines, within a fixed size. The worker's log file has the rest.
///
/// A value type: the owner stores it in a property and calls append; text is read-only from outside (private(set)).
struct BoundedLog {
    // When the text passes this many UTF-8 bytes it is shortened.
    static let limit = 120_000
    // How many bytes (about) of the newest text survive a shortening, leaving room before the next one.
    static let kept = 80_000
    // The log text held in memory.
    private(set) var text = ""

    /// The newest lines of a long text, starting at a line start so that none is shown half.
    ///
    /// - Parameter text: A long log.
    /// - Returns: A note that earlier lines are in the file, then the last ~80,000 bytes starting at a line start.
    static func shortened(_ text: String) -> String {
        // The last `kept` bytes. The cut may fall inside a multi-byte character; String(decoding:) turns such a broken piece into a replacement character, which the next step removes with the partial line.
        var cut = String(decoding: text.utf8.suffix(kept), as: UTF8.self)
        // Drop everything up to and including the first newline, so no half line is shown. (If the cut happened to fall exactly at a line start, that whole first line is dropped as well.)
        if let newline = cut.firstIndex(of: "\n") { cut = String(cut[cut.index(after: newline)...]) }
        // A job banner (rule, title, rule) must not start half cut, so a cut that begins inside one drops the rest of it.
        cut = JobBanner.withoutPartialBanner(cut)
        // Prefix the note so the person knows the log is not complete.
        return "(Earlier lines are in the Run Log file.)\n" + cut
    }

    /// Adds text and shortens the log if it has grown past the limit.
    /// `mutating` is required because BoundedLog is a struct whose stored text changes.
    mutating func append(_ more: String) {
        // Add the new text.
        text.append(more)
        // utf8.count is the size in bytes, which is the unit of the limits.
        if text.utf8.count > Self.limit { text = Self.shortened(text) }
    }
}

/// The text that separates one job from the next in the Run Log (D-313). Pure text, so a remux, an IAMF copy, a join and a
/// metadata save in the queue all use the same banner, and it can be tested without a window.
struct JobBanner {
    /// How a job ended.
    enum Outcome: String {
        case done = "Done", failed = "Failed", stopped = "Stopped", stoppedForReview = "Stopped for review"
    }
    /// The line above and below the title.
    static let rule = String(repeating: "=", count: 72)
    /// The words every job title starts with; `withoutPartialBanner` looks for them.
    static let titleStart = "Job "

    /// The clock time as HH:MM:SS in the Mac's own time zone.
    static func clock(_ date: Date) -> String {
        let parts = Calendar.current.dateComponents([.hour, .minute, .second], from: date)
        return String(format: "%02d:%02d:%02d", parts.hour ?? 0, parts.minute ?? 0, parts.second ?? 0)
    }

    /// A length of time as mm:ss, or h:mm:ss from one hour. Negative or odd values read as zero.
    static func duration(_ seconds: TimeInterval) -> String {
        let whole = seconds.isFinite ? max(0, Int(seconds.rounded())) : 0
        if whole >= 3600 { return String(format: "%d:%02d:%02d", whole / 3600, (whole % 3600) / 60, whole % 60) }
        return String(format: "%02d:%02d", whole / 60, whole % 60)
    }

    /// The opening banner. Every job after the first is preceded by three blank lines.
    static func start(number: Int, of total: Int, name: String, kind: String, at date: Date) -> String {
        (number > 1 ? "\n\n\n" : "") + rule + "\n"
            + "\(titleStart)\(number) of \(total): \(name)  (\(kind))  started \(clock(date))\n" + rule + "\n"
    }

    /// The closing line, with the length of the job and the worker's own log file when it is known.
    static func finish(number: Int, of total: Int, outcome: Outcome, seconds: TimeInterval, logPath: String?) -> String {
        "Job \(number) of \(total) finished: \(outcome.rawValue)  (took \(duration(seconds)))"
            + (logPath.map { "  Worker log: \($0)" } ?? "") + "\n"
    }

    /// Text that starts at a line start; if it starts inside an opening banner, drops what is left of that banner.
    static func withoutPartialBanner(_ text: String) -> String {
        var lines = text.split(separator: "\n", maxSplits: 3, omittingEmptySubsequences: false).map(String.init)
        guard lines.count >= 2 else { return text }
        if lines[0].hasPrefix(titleStart), lines[1] == rule, !lines[0].contains(" finished: ") {
            // The opening rule was cut off: drop the title and the closing rule.
            lines.removeFirst(2)
        } else if lines[0] == rule, !lines[1].hasPrefix(titleStart) {
            // Only the closing rule is left: drop it.
            lines.removeFirst()
        } else { return text }
        return lines.joined(separator: "\n")
    }
}
