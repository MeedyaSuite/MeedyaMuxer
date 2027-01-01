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
    var label: String { self == .running ? "Processing…" : rawValue.capitalized }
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
    /// Where the finished file was saved, for "Show in Finder" (D-527). Nil for a row that saved nothing or came from an older saved queue.
    var savedPath: String? = nil
    /// The run log the worker wrote for the job, for "Show Log" (D-527). Nil when there is none; kept with a failed row that can be put back.
    var logPath: String? = nil
    /// The details the person agreed this job may leave out, for "N details were not kept" and Show (b110 A6). Empty for none; not saved with the row.
    var agreedItems: [LossItem] = []

    /// Whether the row offers "Show in Finder": a finished job that knows where it saved.
    var canShowInFinder: Bool { state == .done && savedPath != nil }
    /// Whether the row offers "Show Log": a failed job that knows its log.
    var canShowLog: Bool { state == .failed && logPath != nil }

    /// What "Show in Finder" selects: the saved file, or, when it has since moved, the folder it was saved in, or nil when neither is there.
    /// `exists` is asked for a path; the app passes the real disk and a test passes a stand-in.
    func revealTarget(exists: (String) -> Bool) -> String? {
        guard let savedPath else { return nil }
        // The file itself when it is still there.
        if exists(savedPath) { return savedPath }
        // Otherwise its folder, so the person can see where it was.
        let folder = (savedPath as NSString).deletingLastPathComponent
        return !folder.isEmpty && exists(folder) ? folder : nil
    }
}

/// How the jobs that have left the queue are listed: the failed ones first, in their own section, then the rest (D-632).
enum FinishedRows {
    /// The failed jobs, oldest first.
    static func failed(_ rows: [FinishedJob]) -> [FinishedJob] { rows.filter { $0.state == .failed } }

    /// Every other job that ended (done or stopped), oldest first.
    static func others(_ rows: [FinishedJob]) -> [FinishedJob] { rows.filter { $0.state != .failed } }

    /// The rows left once a failed job has gone back; every other row stays as it was.
    static func without(_ row: UUID, in rows: [FinishedJob]) -> [FinishedJob] { rows.filter { $0.id != row } }

    /// What VoiceOver says when a job is back in the queue.
    static func putBackWords(name: String, failedLeft: Int) -> String {
        let lead = "\(name) is back in the queue."
        guard failedLeft > 0 else { return lead }
        return lead + " \(failedLeft) failed \(failedLeft == 1 ? "job is" : "jobs are") still listed."
    }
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

/// The one plain sentence a failed job shows in the Finished Jobs list (build 84).
enum FailureReason {
    /// The words shown when the worker gave no reason the app can use.
    static let fallback = "Failed. See the Run Log." // the older text, kept as the safe answer

    /// The longest reason shown, so one odd line cannot fill the row.
    static let longest = 200 // characters

    /// Whether a worker line is the worker's final failure line, "<step> failed: <ErrorType>: <reason>", and not one of the harmless
    /// lines that also contain " failed: " (a catalog-lookup warning, a failed side check). Only the final line says why a job failed.
    /// - Parameter line: one line of the worker's output.
    static func isFinalFailureLine(_ line: String) -> Bool {
        // An indented line is part of the technical trace the worker prints after the plain line (D-416), never the reason.
        if let first = line.first, first == " " || first == "\t" { return false }
        // A catalog lookup that did not answer is a warning the job carries on past, never the reason.
        if line.lowercased().contains("catalog lookup failed") { return false }
        // The final line has an error-type word and a colon straight after " failed: ", for example "KeyError: 'streams'".
        return line.range(of: #" failed: [A-Za-z_][A-Za-z0-9_]*:( |$)"#, options: .regularExpression) != nil
    }

    /// Error-type words that name a fault in the helper itself, whose message ("'streams'") means nothing to a person.
    private static let internalFaults: Set<String> = ["KeyError", "IndexError", "AttributeError", "TypeError", "NameError",
        "AssertionError", "UnboundLocalError", "LookupError", "ZeroDivisionError", "StopIteration", "RecursionError"]

    /// Whether a word before a colon is an error-type name ("KeyError", "PictureRefused", "subprocess.CalledProcessError") and not
    /// an ordinary word that happens to start a reason ("Note:"). It has two or more capital letters, a dot, or a closing
    /// word such as Exception, Failed, Exit or Warning.
    private static func looksLikeTypeName(_ word: String) -> Bool {
        word.contains(".") || word.filter(\.isUppercase).count >= 2
            || ["Error", "Exception", "Failed", "Exit", "Warning"].contains { word.hasSuffix($0) }
    }

    /// The words of an error-type name such as "PictureRefused", in plain lower case: "picture refused".
    private static func words(ofTypeName name: String) -> String {
        var out = ""
        for character in name {
            // A capital letter starts a new word.
            if character.isUppercase, !out.isEmpty { out += " " }
            out += String(character).lowercased()
        }
        return out.replacingOccurrences(of: "_", with: " ")
    }

    /// The sentence for a failed job, taken from the worker's last line of the form "<step> failed: <reason>".
    /// - Parameter line: the worker's last such line, or nil when it printed none.
    /// - Returns: for example "Failed. No space left on device.", or the fallback text when there is no usable reason.
    static func sentence(fromLine line: String?) -> String {
        // No line at all: the old text.
        guard let line, let marker = line.range(of: " failed: ") else { return fallback }
        // Everything after " failed: " is the reason, still with the error-type word in front.
        var reason = String(line[marker.upperBound...]).trimmingCharacters(in: .whitespaces)
        // An error-type word: one token, then a colon, for example "ValueError: " or "subprocess.CalledProcessError: ".
        if let word = reason.range(of: #"^[A-Za-z_][A-Za-z0-9_.]*\s*:(\s+|$)"#, options: .regularExpression),
           looksLikeTypeName(String(reason[word]).trimmingCharacters(in: CharacterSet(charactersIn: ": \t"))) {
            let typeName = String(reason[word]).trimmingCharacters(in: CharacterSet(charactersIn: ": \t"))
            // The plain last part of a dotted name, for example "CalledProcessError".
            let short = typeName.split(separator: ".").last.map(String.init) ?? typeName
            reason.removeSubrange(word) // only the plain part stays
            if internalFaults.contains(short) {
                // The message of a fault in the helper is not for a person: say so plainly and point at the log.
                return "Failed. The helper hit an unexpected problem. See the Run Log."
            }
            // The word was the whole reason ("PictureRefused"): turn it into words.
            if reason.trimmingCharacters(in: .whitespaces).isEmpty {
                // A bare "ValueError" or "OSError" says nothing useful: the old text.
                guard !["Error", "Exception", "Exit"].contains(where: { short.hasSuffix($0) }) else { return fallback }
                let spoken = words(ofTypeName: short)
                reason = spoken
            }
        }
        // Take off a closing "See the Run Log." because the row adds its own pointer when needed.
        for tail in ["See the saved run log.", "See the Run Log."] {
            if reason.hasSuffix(tail) { reason = String(reason.dropLast(tail.count)).trimmingCharacters(in: .whitespaces) }
        }
        // Nothing left after cleaning: the old text.
        guard !reason.isEmpty else { return fallback }
        // Cut a very long reason, with three dots to show it was cut.
        if reason.count > longest { reason = String(reason.prefix(longest)).trimmingCharacters(in: .whitespaces) + "..." }
        // Start with a capital letter.
        reason = reason.prefix(1).uppercased() + reason.dropFirst()
        // End with a full stop (not after a cut, which already ends in dots).
        if let last = reason.last, !".!?".contains(last) { reason += "." }
        return "Failed. " + reason
    }
}

extension FailureReason {
    /// The status line for a job run on its own that failed (b110, A1): "<what> failed. <the plain reason>". A reason the app cannot use
    /// gives the old pointer to the Run Log, so a person always has somewhere to look.
    /// - Parameters:
    ///   - what: the opening words, for example "Joining" or "Remux".
    ///   - sentence: the sentence from `sentence(fromLine:)`, which starts "Failed. ".
    static func statusLine(what: String, sentence: String) -> String {
        // The older text, or a sentence with nothing after "Failed.", names no reason.
        let lead = "Failed. "
        guard sentence != fallback, sentence.hasPrefix(lead) else { return "\(what) failed. See the Run Log." }
        let reason = String(sentence.dropFirst(lead.count)).trimmingCharacters(in: .whitespaces)
        return reason.isEmpty ? "\(what) failed. See the Run Log." : "\(what) failed. \(reason)"
    }

    /// Whether a failure sentence says that saving as MKV would work (the same words the worker's refusal line looks for), so the Queue
    /// row can offer "Put Back as MKV" (D-523).
    static func suggestsMKV(_ sentence: String) -> Bool {
        sentence.range(of: #"(?i)\b(use|choose|switch to)\b(?! one or more)[^.]{0,30}\bMKV\b|cannot be joined in MP4|MKV as the output"#,
                       options: .regularExpression) != nil
    }

    /// The words for tags that could not be read while a queue runs. That read has its own process and writes nothing to the Run Log,
    /// so the status line says the reason itself and never points to an empty log (b110, A1).
    /// - Parameter lines: the lines the reading process printed.
    static func metadataReadWords(lines: [String]) -> String {
        // The last plain line that is not one of the app's own marks is the best reason there is.
        let last = lines.last { !$0.hasPrefix("MEEDYA_") && !$0.trimmingCharacters(in: .whitespaces).isEmpty && $0.first != " " }
        var words = "Could not read metadata. The tags could not be read."
        if let last {
            var detail = last.trimmingCharacters(in: .whitespaces)
            if detail.count > longest { detail = String(detail.prefix(longest)) + "..." }
            if let end = detail.last, !".!?".contains(end) { detail += "." }
            words += " " + detail
        }
        return words
    }
}

/// Keeps the job behind each failed row, so "Put Back in Queue" can bring it back with the answers it was added with
/// (D-350, D-378). The job type is the app's own, so this holds any kind.
struct FailedJobShelf<Job> {
    /// The kept jobs, by the id of the Finished Jobs row they belong to.
    private var kept: [UUID: Job] = [:] // a failed job is kept only for its row

    /// Keep the job for a failed row.
    mutating func keep(_ job: Job, forRow row: UUID) { kept[row] = job }

    /// Whether the row has a job that can be put back.
    func canPutBack(row: UUID) -> Bool { kept[row] != nil }

    /// The job for a row, or nil when none is kept.
    func job(forRow row: UUID) -> Job? { kept[row] }

    /// Let a row's job go, once it is back in the queue.
    mutating func release(row: UUID) { kept[row] = nil }

    /// Every kept job, for the check that a picture folder is still needed.
    var jobs: [Job] { Array(kept.values) }

    /// Let every job go (Clear Finished).
    mutating func releaseAll() { kept = [:] }
}
