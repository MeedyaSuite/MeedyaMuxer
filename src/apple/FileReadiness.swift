// Whether a listed file can run: Reading, Ready, Needs attention (with its reason and a fix) or Failed (D-520).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: pure Foundation code with no app types, so tests/file_readiness_check.swift compiles it on its own. The Workflow
// gathers the facts about one file (is it still being read, did the read fail, what blocks its format) and asks `judge`; the
// input row (InputFileRow.swift) draws the answer as an icon and a word, the full reason wrapped, and the fix button.
// Foundation: String only (https://developer.apple.com/documentation/foundation).
import Foundation

/// The one-click fixes a row can offer (D-520).
enum ReadinessFix: Equatable {
    /// Save this one file as MKV, which can hold what the chosen format cannot.
    case useMKV
    /// Read this one file again.
    case tryAgain

    /// The words on the button.
    var title: String {
        switch self {
        case .useMKV: return "Use MKV for This File"
        case .tryAgain: return "Try Again"
        }
    }
}

/// How ready one file is.
enum FileReadiness: Equatable {
    /// The file is still waiting to be read, or being read.
    case reading
    /// The file can be added to the queue as it is.
    case ready
    /// The file was read but cannot run with its present choices. The reason is the full text; the fix is nil when none exists.
    case needsAttention(reason: String, fix: ReadinessFix?)
    /// The file could not be read. Trying again is always offered.
    case failed(reason: String)

    /// The word shown beside the icon (never colour or an icon alone, D-520).
    var word: String {
        switch self {
        case .reading: return "Reading"
        case .ready: return "Ready"
        case .needsAttention: return "Needs attention"
        case .failed: return "Failed"
        }
    }

    /// The SF Symbol name of the icon.
    var symbol: String {
        switch self {
        case .reading: return "clock"
        case .ready: return "checkmark.circle.fill"
        case .needsAttention: return "exclamationmark.triangle.fill"
        case .failed: return "xmark.octagon.fill"
        }
    }

    /// The full reason, or nil when there is nothing to explain.
    var reason: String? {
        switch self {
        case .needsAttention(let reason, _): return reason
        case .failed(let reason): return reason
        case .reading, .ready: return nil
        }
    }

    /// The fix button the row offers, or nil.
    var fix: ReadinessFix? {
        switch self {
        case .needsAttention(_, let fix): return fix
        case .failed: return .tryAgain
        case .reading, .ready: return nil
        }
    }

    /// What VoiceOver reads for the badge: the word, the file and the whole reason.
    func spoken(file: String) -> String {
        // The reason is read in full, never cut short.
        let why = reason.map { ". " + $0 } ?? ""
        return "\(word): \(file)\(why)"
    }

    /// Judges one file from the facts the app has gathered.
    /// - Parameters:
    ///   - failureReason: why the read failed, or nil when it did not fail.
    ///   - isReading: true while the file waits to be read or is being read.
    ///   - blocker: why the chosen format cannot be made for this file, or nil.
    ///   - trimProblem: why the trim set on this file cannot be used, or nil.
    ///   - mkvWouldWork: true when saving this file as MKV would remove the blocker.
    ///   - formatIsMKV: true when the file's format is already MKV, so offering MKV would change nothing.
    static func judge(failureReason: String?, isReading: Bool, blocker: String?, trimProblem: String?,
                      mkvWouldWork: Bool, formatIsMKV: Bool) -> FileReadiness {
        // A failed read comes first: the file has no facts to judge.
        if let failureReason { return .failed(reason: failureReason) }
        // Waiting or being read: nothing can be said yet.
        if isReading { return .reading }
        // A format that cannot be made: offer MKV when that would help.
        if let blocker { return .needsAttention(reason: blocker, fix: mkvWouldWork && !formatIsMKV ? .useMKV : nil) }
        // An unusable trim has no one-click fix; the person clears or changes the trim.
        if let trimProblem { return .needsAttention(reason: trimProblem, fix: nil) }
        // Nothing stops it.
        return .ready
    }

    /// A short reason for a failed read, from the worker's own words: the reason line, then the last line of what it printed.
    /// The full text stays in the Run Log (D-520).
    static func failureReason(_ reason: String, output: String) -> String {
        // The worker's last non-empty line is usually the useful one.
        let last = output.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }.last { !$0.isEmpty }
        // Without output, or when it only repeats the reason, the reason stands alone.
        guard let last, !reason.contains(last) else { return reason }
        return reason + " " + last
    }
}
