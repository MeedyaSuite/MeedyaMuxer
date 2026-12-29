// The words of the Run Log that the app itself writes: the header, each job's closing summary, the home folder as "~", the
// "shown once" rule for one join attempt, and the text Copy for Support puts on the clipboard (D-561, plan b110 step A2).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Everything here is plain text in, plain text out, so tests/run_log_text_check.swift runs every case with no window and no worker.
// What the pane shows is for a person; the worker's log file keeps everything (nothing is taken out of the file).
// How it fits: MacRemuxHelperApp.swift calls these from the Run Log (`transcript`) and the job loop; RunLogDock.swift (step A3) draws the buttons.

import Foundation

/// The one line that ends a worker job, `MEEDYA_RUN_SUMMARY=<run token>:{json}` (D-561, `run_summary_line` in src/engine/remux_helper.py).
/// The app reads it for the closing summary and never shows it as text: only this run's token counts, so a file's own text cannot pose as it.
struct RunSummaryLine: Equatable, Decodable {
    /// One file the job wrote.
    struct File: Equatable, Decodable {
        let path: String
        /// Absent when the file was not there to measure.
        let bytes: Int64?
    }

    /// The mark in front of the token.
    static let mark = "MEEDYA_RUN_SUMMARY="

    /// "remux", "join" and so on.
    let kind: String
    /// "ok" or "failed".
    let result: String
    /// How long the job took.
    let seconds: Double
    /// The plain reason, for a failure only.
    let reason: String?
    /// The files written.
    let files: [File]

    /// Reads one output line.
    /// - Parameters:
    ///   - line: a line of the worker's output.
    ///   - token: this run's token.
    /// - Returns: the summary, or nil when the line is not this run's own or cannot be read.
    static func parse(_ line: String, token: String) -> RunSummaryLine? {
        let prefix = mark + token + ":"
        guard !token.isEmpty, line.hasPrefix(prefix) else { return nil }
        return try? JSONDecoder().decode(RunSummaryLine.self, from: Data(line.dropFirst(prefix.count).utf8))
    }
}

/// The rules for the text of the Run Log.
enum RunLogText {
    // MARK: The header

    /// What the first lines of the Run Log say about the app and the Mac. No computer name, no user name, no serial number (D-561).
    struct Facts: Equatable {
        /// The app's version and build as the label shows it, for example "v0.38.0 · build 109 (built 20261226-090805)".
        var version: String
        /// True for the private MeedyaMuxer Plus copy.
        var isPlus: Bool
        /// The macOS version, for example "27.3".
        var macOS: String
        /// The Mac's chip, for example "Apple M3 Pro"; empty when it cannot be read.
        var chip: String
        /// When the log was started.
        var date: Date
    }

    /// The header: two lines and a blank line. The first names the app, its version, its build and whether it is the Plus copy; the second
    /// has the date and time, macOS and the chip.
    /// - Parameters:
    ///   - facts: what to say.
    ///   - timeZone: the zone the time is written in (the Mac's own, unless a test says otherwise).
    static func header(_ facts: Facts, timeZone: TimeZone = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX") // the same words on every Mac
        formatter.timeZone = timeZone
        formatter.dateFormat = "d MMM yyyy, HH:mm:ss"
        var first = "MeedyaMuxer " + facts.version
        if facts.isPlus { first += " · Plus copy" }
        var second = formatter.string(from: facts.date) + " · macOS " + facts.macOS
        if !facts.chip.isEmpty { second += " · " + facts.chip }
        return first + "\n" + second + "\n\n"
    }

    /// Whether a line is the worker's own version line ("MeedyaMuxer v0.38.0 · build 109 …"). The app writes the header itself, so this line is
    /// not copied into the pane again; the worker's log file still has it.
    static func isWorkerVersionLine(_ line: String) -> Bool {
        line.hasPrefix("MeedyaMuxer v") || line.hasPrefix("MeedyaMuxer (version unknown)")
    }

    /// Whether text begins with a header this file wrote.
    static func startsWithHeader(_ text: String) -> Bool { text.hasPrefix("MeedyaMuxer v") }

    // MARK: The home folder

    /// The text with the home folder written as "~" (D-561). A match counts only when the next character is not part of a longer name, so
    /// "/Users/lance" does not change "/Users/lancelot". The worker's log file keeps the full paths.
    /// - Parameters:
    ///   - text: any text.
    ///   - home: the home folder, for example "/Users/lance".
    static func tilde(_ text: String, home: String) -> String {
        guard home.count > 1, home != "/", text.contains(home) else { return text }
        var out = ""
        var rest = Substring(text)
        while let found = rest.range(of: home) {
            out += rest[rest.startIndex..<found.lowerBound]
            let after = rest[found.upperBound...]
            let next = after.first
            // A dot followed by a letter or digit continues the name ("/Users/lance.manasse"); a dot ending a sentence does not.
            let dotName = next == "." && (after.dropFirst().first.map { $0.isLetter || $0.isNumber } ?? false)
            // The folder must start a path: a letter, digit, "/" or similar just before it ("/Volumes/Backup/Users/lance/x") means it is not the home folder.
            let before = out.last
            let startsPath = before.map { !($0.isLetter || $0.isNumber || $0 == "/" || $0 == "_" || $0 == "-" || $0 == "." || $0 == "~") } ?? true
            // Part of a longer name, or not the start of a path: keep it as it was.
            if !startsPath || dotName || (next.map { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" } ?? false) {
                out += home
            } else {
                out += "~"
            }
            rest = rest[found.upperBound...]
        }
        out += rest
        return out
    }

    /// The Run Log text after something was added to it: the header goes in front of the first text of a new log, and the home folder is
    /// written as "~" in the part just added. Everything before the added part is left alone.
    /// - Parameters:
    ///   - old: the text before the change.
    ///   - new: the text after the change.
    ///   - header: the header to put in front of a log that was empty.
    ///   - home: the home folder.
    /// - Returns: the text to keep, or nil when `new` is already right as it is.
    static func tidied(old: String, new: String, header: String, home: String) -> String? {
        let oldBytes = old.utf8.count, newBytes = new.utf8.count
        // Nothing was added (a clear, or a replacement): left as it is.
        guard newBytes > oldBytes else { return nil }
        // What was added, taken by its bytes so a long log is not walked character by character.
        let added = String(decoding: new.utf8.dropFirst(oldBytes), as: UTF8.self)
        let tidyAdded = tilde(added, home: home)
        if old.isEmpty { return startsWithHeader(added) ? (tidyAdded == added ? nil : tidyAdded) : header + tidyAdded }
        return tidyAdded == added ? nil : old + tidyAdded
    }

    // MARK: Lines shown once

    /// Keeps a line from showing again within one join attempt (D-561). Each join check is a separate worker run that prints the clip list
    /// and the picture-shape note again, and the join prints them once more. A line is dropped only when an EARLIER run of the same attempt
    /// already showed it; a line repeated inside one run is real and stays, and a new attempt (the log was emptied) starts afresh, so two
    /// real jobs with the same line keep both. Blank lines, indented lines (the technical trace) and lines about a failure are never dropped.
    struct Repeats {
        /// Lines shown in earlier runs of this attempt.
        private var earlier: Set<String> = []
        /// Lines shown in the run now under way.
        private var current: Set<String> = []

        /// A new attempt: forget everything.
        mutating func startAttempt() { earlier = []; current = [] }

        /// A new worker run within the attempt: what the last run showed now counts as earlier.
        mutating func startRun() { earlier.formUnion(current); current = [] }

        /// Whether the line is shown.
        /// - Parameter line: one plain line of the worker's output.
        mutating func shows(_ line: String) -> Bool {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            // Blank lines, the trace and anything about a failure are always shown.
            if trimmed.isEmpty || line.first == " " || line.first == "\t" { return true }
            let lower = line.lowercased()
            if lower.contains("failed") || lower.contains("error") || lower.contains("refused") || lower.contains("stopped") { return true }
            if earlier.contains(line) { return false }
            current.insert(line)
            return true
        }
    }

    // MARK: The closing summary

    /// A length of time in words: "6 seconds", "2 minutes 4 seconds", "1 hour 2 minutes".
    static func words(forSeconds seconds: TimeInterval) -> String {
        let whole = seconds.isFinite ? max(0, Int(seconds.rounded())) : 0
        func unit(_ n: Int, _ name: String) -> String { "\(n) \(name)\(n == 1 ? "" : "s")" }
        if whole >= 3600 {
            let hours = whole / 3600, minutes = (whole % 3600) / 60
            return unit(hours, "hour") + (minutes > 0 ? " " + unit(minutes, "minute") : "")
        }
        if whole >= 60 {
            let minutes = whole / 60, rest = whole % 60
            return unit(minutes, "minute") + (rest > 0 ? " " + unit(rest, "second") : "")
        }
        return unit(whole, "second")
    }

    /// A size in plain words, for example "1.2 GB" (decimal units, as Finder shows them).
    static func words(forBytes bytes: Int64) -> String {
        let value = Double(max(0, bytes))
        if value >= 1e9 { return String(format: "%.1f GB", value / 1e9) }
        if value >= 1e6 { return String(format: "%.1f MB", value / 1e6) }
        if value >= 1e3 { return String(format: "%.0f KB", value / 1e3) }
        return "\(Int(value)) bytes"
    }

    /// How a job ended, for the summary.
    enum Outcome { case done, failed, stopped, stoppedForReview }

    /// What the closing summary of one job says.
    struct Summary: Equatable {
        var outcome: Outcome
        var seconds: TimeInterval
        /// For a finished job: the file's name and its size in bytes (nil when it is not known).
        var savedName: String? = nil
        var savedBytes: Int64? = nil
        /// For a failed job: the plain reason, without the leading "Failed.".
        var reason: String? = nil
        /// What to do next, when there is something to do.
        var next: String? = nil
        /// Lines of the job that were warnings, in the order they came.
        var warnings: [String] = []
    }

    /// The closing summary of a job: Result, then Saved, Why, Next, Warnings and Support as they apply. Each label is padded to the same
    /// width so the words line up. It starts with a blank line so it stands apart from the closing banner line above it.
    static func summary(_ facts: Summary) -> String {
        var rows: [(String, String)] = []
        let took = words(forSeconds: facts.seconds)
        switch facts.outcome {
        case .done: rows.append(("Result:", "Done in \(took)."))
        case .failed: rows.append(("Result:", "Failed after \(took)."))
        case .stopped: rows.append(("Result:", "Stopped after \(took)."))
        case .stoppedForReview: rows.append(("Result:", "Stopped for details to review after \(took). Nothing was saved."))
        }
        if facts.outcome == .done, let name = facts.savedName {
            rows.append(("Saved:", name + (facts.savedBytes.map { " (" + words(forBytes: $0) + ")" } ?? "")))
        }
        if let reason = facts.reason, !reason.isEmpty { rows.append(("Why:", reason)) }
        if let next = facts.next, !next.isEmpty { rows.append(("Next:", next)) }
        if !facts.warnings.isEmpty {
            let shown = facts.warnings.prefix(3).map { $0.count > 80 ? String($0.prefix(80)) + "…" : $0 }.joined(separator: "; ")
            rows.append(("Warnings:", "\(facts.warnings.count) (\(shown))"))
        }
        if facts.outcome == .failed { rows.append(("Support:", "Copy for Support puts this job's log on the clipboard.")) }
        let width = (rows.map { $0.0.count }.max() ?? 0) + 2
        return "\n" + rows.map { $0.0.padding(toLength: width, withPad: " ", startingAt: 0) + $0.1 }.joined(separator: "\n") + "\n"
    }

    /// The "next" line for a failed join whose reason says MKV would work.
    static let nextUseMKV = "Choose MKV and join again. Your clips, trims and answers are kept."

    // MARK: Copy for Support

    /// What Copy for Support puts on the clipboard: the header, then the newest job (from its opening banner to the end, with its technical
    /// part), with the home folder written as "~". File names stay, because they are often the cause. A log with no banner (a check) gives
    /// the whole text after the header.
    /// - Parameters:
    ///   - transcript: the Run Log text.
    ///   - home: the home folder.
    ///   - bannerRule: the line above and below a job's title (`JobBanner.rule`).
    ///   - titleStart: the words a job title starts with (`JobBanner.titleStart`).
    ///   - header: the header kept apart from the log (b110, #733). When the log no longer starts with a header (trimming cut it off), this one goes in front.
    static func supportText(transcript: String, home: String, bannerRule: String, titleStart: String, header: String = "") -> String {
        var head = ""
        var body = transcript
        if startsWithHeader(transcript), let blank = transcript.range(of: "\n\n") {
            head = String(transcript[transcript.startIndex..<blank.upperBound])
            body = String(transcript[blank.upperBound...])
        } else if !transcript.isEmpty { head = header }
        // The newest job: the last place where the rule is followed by a title line, with or without the time written before each line.
        if let start = lastBannerStart(in: body, rule: bannerRule, titleStart: titleStart) { body = String(body[start...]) }
        return tilde(head + body, home: home)
    }

    /// Where the newest job's opening rule line starts. A line may carry "HH:mm:ss  " in front (the Run Log's times setting), on the rule and
    /// on the title alike. Nil when there is no banner.
    static func lastBannerStart(in text: String, rule: String, titleStart: String) -> String.Index? {
        var searchEnd = text.endIndex
        while let hit = text.range(of: titleStart, options: .backwards, range: text.startIndex..<searchEnd) {
            searchEnd = hit.lowerBound
            // The title must begin its line, after at most a time stamp.
            let titleLine = text[..<hit.lowerBound].lastIndex(of: "\n").map { text.index(after: $0) } ?? text.startIndex
            guard titleLine > text.startIndex, isStamp(text[titleLine..<hit.lowerBound]) else { continue }
            // The line above must be the rule, after at most a time stamp.
            let ruleEnd = text.index(before: titleLine)
            let ruleLine = text[..<ruleEnd].lastIndex(of: "\n").map { text.index(after: $0) } ?? text.startIndex
            let line = text[ruleLine..<ruleEnd]
            if line.hasSuffix(rule), isStamp(line.dropLast(rule.count)) { return ruleLine }
        }
        return nil
    }

    /// Whether the text is empty or a time stamp written by the times setting ("HH:mm:ss" and two spaces).
    private static func isStamp(_ text: Substring) -> Bool {
        if text.isEmpty { return true }
        let chars = Array(text)
        guard chars.count == 10, chars[8] == " ", chars[9] == " ", chars[2] == ":", chars[5] == ":" else { return false }
        return [0, 1, 3, 4, 6, 7].allSatisfy { chars[$0].isNumber }
    }
}
