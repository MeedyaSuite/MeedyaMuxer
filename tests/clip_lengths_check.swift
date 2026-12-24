// Fixed cases for the Joining clip lengths (src/apple/ClipLengths.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/ClipLengths.swift by tests/test_clip_lengths.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct ClipLengthsCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // Clock text.
        check(ClipLengths.clock(0) == "0:00", "zero")
        check(ClipLengths.clock(59.4) == "0:59", "rounds down")
        check(ClipLengths.clock(59.6) == "1:00", "rounds up")
        check(ClipLengths.clock(2530) == "42:10", "42:10")
        check(ClipLengths.clock(3600) == "1:00:00", "one hour")
        check(ClipLengths.clock(3723) == "1:02:03", "hours")
        check(ClipLengths.clock(-5) == "0:00", "negative")
        check(ClipLengths.clock(.nan) == "0:00", "nan")
        check(ClipLengths.clock(.infinity) == "0:00", "infinity")

        let facts = ClipFacts(durationSeconds: 2530, frameRate: 25)
        // Typed times.
        check(ClipLengths.keptSeconds(facts: facts, start: nil, end: nil) == 2530, "whole clip")
        check(ClipLengths.keptSeconds(facts: facts, start: 15, end: nil) == 2515, "start only")
        check(ClipLengths.keptSeconds(facts: facts, start: nil, end: 100) == 100, "end only")
        check(ClipLengths.keptSeconds(facts: facts, start: 10, end: 5000) == 2520, "end past the clip is cut to its length")
        check(ClipLengths.keptSeconds(facts: facts, start: 50, end: 10) == 0, "end before start keeps nothing")
        check(ClipLengths.keptSeconds(facts: facts, start: -3, end: 10) == 10, "negative start is the beginning")
        let unknown = ClipFacts(durationSeconds: nil, frameRate: nil)
        check(ClipLengths.keptSeconds(facts: unknown, start: 5, end: nil) == nil, "unknown length, no end")
        check(ClipLengths.keptSeconds(facts: unknown, start: 5, end: 65) == 60, "unknown length, typed end")
        // Typed frames: frame 1 is the start and the end frame is included.
        check(ClipLengths.keptSeconds(facts: facts, startFrame: nil, endFrame: nil) == 2530, "frames: whole clip")
        check(ClipLengths.keptSeconds(facts: facts, startFrame: 1, endFrame: 250) == 10, "frames 1 to 250 at 25 fps is 10 s")
        check(ClipLengths.keptSeconds(facts: facts, startFrame: 26, endFrame: 275) == 10, "frames 26 to 275 is 10 s")
        check(ClipLengths.keptSeconds(facts: facts, startFrame: 26, endFrame: nil) == 2529, "frames: start only")
        check(ClipLengths.keptSeconds(facts: facts, startFrame: 300, endFrame: 10) == 0, "frames: end before start")
        check(ClipLengths.keptSeconds(facts: ClipFacts(durationSeconds: 10, frameRate: nil), startFrame: 2, endFrame: 5) == nil, "frames without a rate")
        check(ClipLengths.keptSeconds(facts: ClipFacts(durationSeconds: 10, frameRate: 0), startFrame: 2, endFrame: 5) == nil, "frames with a zero rate")

        // Row text.
        check(ClipLengths.rowText(facts: facts, kept: nil) == "42:10", "row: whole")
        check(ClipLengths.rowText(facts: facts, kept: 2515) == "42:10, using 41:55", "row: using")
        check(ClipLengths.rowText(facts: facts, kept: 2530) == "42:10", "row: kept equals the whole")
        check(ClipLengths.rowText(facts: facts, kept: 2529.7) == "42:10", "row: same to the second")
        check(ClipLengths.rowText(facts: facts, kept: 0) == "42:10, using 0:00", "row: nothing kept")
        check(ClipLengths.rowText(facts: unknown, kept: nil) == "length unknown", "row: unknown")
        check(ClipLengths.rowText(facts: unknown, kept: 60) == "length unknown, using 1:00", "row: unknown with a trim")

        // Totals.
        check(ClipLengths.totalText(contributions: []) == nil, "no total for an empty list")
        check(ClipLengths.totalText(contributions: [2515, 600]) == "Total: 51:55", "total")
        check(ClipLengths.totalText(contributions: [0.4, 0.4, 0.4, 0.4, 0.4]) == "Total: 0:02", "total sums exact seconds, not rounded labels")
        check(ClipLengths.totalText(contributions: [2515, nil]) == "Total: at least 41:55 (a length is unknown)", "total with one unknown")
        check(ClipLengths.totalText(contributions: [nil]) == "Total: unknown", "total all unknown")
        check(ClipLengths.contribution(facts: facts, kept: nil) == 2530, "contribution: whole")
        check(ClipLengths.contribution(facts: facts, kept: 10) == 10, "contribution: kept")
        check(ClipLengths.contribution(facts: unknown, kept: nil) == nil, "contribution: unknown")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
