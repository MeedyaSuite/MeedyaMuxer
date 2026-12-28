// Fixed cases for the Joining clip row text (src/apple/JoinClipRows.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/JoinClipRows.swift, ClipLengths.swift and TrimText.swift by tests/test_join_clip_rows.py. Prints FAILED lines, then DONE.
import Foundation

@main
struct JoinClipRowsCheck {
    /// Runs every case and exits non-zero when one failed.
    static func main() {
        // Count of failed checks.
        var failures = 0
        /// Records one check.
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

        // The engine's answer: a read file, a file with no rate, and an unreadable one; a stray warning line is ignored.
        let output = Data("warning: something\n[{\"path\": \"/a.mkv\", \"durationSeconds\": 2530.0, \"frameRate\": 23.976, \"frameRateText\": \"24000/1001\"}, {\"path\": \"/b.m4a\", \"durationSeconds\": 60.5, \"frameRate\": null, \"frameRateText\": null}, {\"path\": \"/c.bin\", \"error\": \"no media\"}]\n".utf8)
        let states = JoinClipRows.decode(output)
        check(states.count == 3, "three entries")
        check(states["/a.mkv"] == .known(ClipFacts(durationSeconds: 2530, frameRate: 23.976)), "a read file")
        check(states["/b.m4a"] == .known(ClipFacts(durationSeconds: 60.5, frameRate: nil)), "no picture, no rate")
        check(states["/c.bin"] == .unreadable("no media"), "an unreadable file")
        check(JoinClipRows.decode(Data("not json".utf8)).isEmpty, "garbage gives nothing")
        check(JoinClipRows.decode(Data()).isEmpty, "empty gives nothing")

        // Row text.
        let whole = ClipFactsState.known(ClipFacts(durationSeconds: 2530, frameRate: 25))
        check(JoinClipRows.rowText(state: whole, start: "", end: "", unit: .time) == "42:10", "whole clip")
        check(JoinClipRows.rowText(state: whole, start: "0:15", end: "", unit: .time) == "42:10, using 41:55", "start trim in time")
        check(JoinClipRows.rowText(state: whole, start: "1:00", end: "2:00", unit: .time) == "42:10, using 1:00", "start and end")
        check(JoinClipRows.rowText(state: whole, start: "", end: "10", unit: .time) == "42:10, using 0:10", "end only")
        check(JoinClipRows.rowText(state: whole, start: "26", end: "", unit: .frames) == "42:10, using 42:09", "start frame 26 drops one second at 25 fps")
        check(JoinClipRows.rowText(state: whole, start: "abc", end: "", unit: .time) == "42:10", "an unreadable box shows the whole length")
        check(JoinClipRows.rowText(state: .reading, start: "", end: "", unit: .time) == "reading the length…", "reading")
        check(JoinClipRows.rowText(state: .unreadable("x"), start: "", end: "", unit: .time) == "length unknown", "unreadable")
        let noRate = ClipFactsState.known(ClipFacts(durationSeconds: 60, frameRate: nil))
        check(JoinClipRows.rowText(state: noRate, start: "5", end: "", unit: .frames) == "1:00", "frames without a rate show the whole length")

        // Total line.
        let rows: [(state: ClipFactsState, start: String, end: String)] = [(whole, "", ""), (noRate, "0:30", "")]
        check(JoinClipRows.totalLine(rows: rows, unit: .time) == "Total: 42:40", "total of two (2530 + 30)")
        check(JoinClipRows.totalLine(rows: rows + [(.unreadable("x"), "", "")], unit: .time) == "Total: at least 42:40 (a length is unknown)", "an unreadable clip")
        check(JoinClipRows.totalLine(rows: rows + [(.reading, "", "")], unit: .time) == nil, "no total while reading")
        check(JoinClipRows.totalLine(rows: [], unit: .time) == nil, "empty list")

        // The unreadable line.
        check(JoinClipRows.unreadableLine(count: 0) == nil, "none unreadable")
        check(JoinClipRows.unreadableLine(count: 1)?.hasPrefix("The length of 1 clip could not be read") == true, "one")
        check(JoinClipRows.unreadableLine(count: 3)?.hasPrefix("The length of 3 clips could not be read") == true, "three")
        check(JoinClipRows.unreadableCount([.reading, .unreadable("a"), whole, .unreadable("b")]) == 2, "count")

        print("DONE")
        exit(failures == 0 ? 0 : 1)
    }
}
