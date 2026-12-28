// Fixed cases for the Ready / Needs attention badge (src/apple/FileReadiness.swift, D-520).
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

@main
struct FileReadinessCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        func judge(failure: String? = nil, reading: Bool = false, blocker: String? = nil, trim: String? = nil,
                   mkv: Bool = false, isMKV: Bool = false) -> FileReadiness {
            FileReadiness.judge(failureReason: failure, isReading: reading, blocker: blocker, trimProblem: trim,
                                mkvWouldWork: mkv, formatIsMKV: isMKV)
        }
        // 1. Each state has a word and an icon; none relies on colour.
        check(judge(reading: true) == .reading && FileReadiness.reading.word == "Reading", "reading")
        check(judge() == .ready && FileReadiness.ready.word == "Ready", "ready")
        let attention = judge(blocker: "MP4 cannot hold this subtitle.", mkv: true)
        check(attention.word == "Needs attention", "needs attention word")
        check(Set([FileReadiness.reading.symbol, FileReadiness.ready.symbol, attention.symbol, FileReadiness.failed(reason: "x").symbol]).count == 4,
              "four different icons")
        // 2. The whole reason is kept and the fix is the MKV one.
        check(attention.reason == "MP4 cannot hold this subtitle.", "the full reason")
        check(attention.fix == .useMKV && attention.fix?.title == "Use MKV for This File", "the MKV fix")
        // 3. No MKV fix when MKV would not help, or the format is already MKV.
        check(judge(blocker: "x", mkv: false).fix == nil, "no fix when MKV would not work")
        check(judge(blocker: "x", mkv: true, isMKV: true).fix == nil, "no fix when already MKV")
        // 4. A bad trim needs attention with no fix.
        check(judge(trim: "The end is before the start.") == .needsAttention(reason: "The end is before the start.", fix: nil), "trim")
        // 5. A failed read is Failed and offers Try Again, whatever else is true; it beats reading.
        let failed = judge(failure: "The worker returned no usable track information.", reading: true, blocker: "y")
        check(failed == .failed(reason: "The worker returned no usable track information."), "failed beats everything")
        check(failed.fix == .tryAgain && failed.fix?.title == "Try Again", "Try Again")
        // 6. Reading beats the blocker (nothing is known yet).
        check(judge(reading: true, blocker: "y") == .reading, "reading before judging")
        // 7. VoiceOver reads the word, the file and the whole reason.
        check(attention.spoken(file: "a.mkv") == "Needs attention: a.mkv. MP4 cannot hold this subtitle.", "spoken needs attention")
        check(FileReadiness.ready.spoken(file: "a.mkv") == "Ready: a.mkv", "spoken ready")
        // 8. The short failure reason.
        check(FileReadiness.failureReason("The worker stopped.", output: "line one\nNo such file\n") == "The worker stopped. No such file", "reason plus last line")
        check(FileReadiness.failureReason("The worker stopped.", output: "") == "The worker stopped.", "reason alone")
        check(FileReadiness.failureReason("The worker stopped. No such file", output: "No such file") == "The worker stopped. No such file", "no repeat")
        if failures == 0 { print("OK") } else { print("\(failures) failed"); exit(1) }
    }
}
