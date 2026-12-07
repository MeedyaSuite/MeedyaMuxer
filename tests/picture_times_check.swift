// Checks the exact picture times of the chapter editor's and the join player's timeline, with no window (#390, D-235, D-236).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/TrimPlayer.swift, src/ChapterPlayer.swift and src/ChapterModel.swift by tests/test_picture_times.py.
// Nothing is launched and nothing is played. Each mode prints one JSON value that the Python test compares with the
// worker's own arithmetic (chapters.seconds_to_ns on the same whole-number times).
//
//   table FILE.txt          the exact start and duration of every packet in an FFprobe packet table, in stored order
//   lookup FILE.txt T...    for each time (whole nanoseconds on the file's clock): the frame at or before it, and whether
//                           it is exactly on that frame, as [number, exact] (or null without exact times)
//   read CLIP               ClipTimeline.read on a real clip: the exact start of every picture in shown order
//   labels                  fixed checks of the nine-place labels the Join boxes take

// Why Swift: ClipTimeline (src/TrimPlayer.swift) is Swift code. The Python test compares this program's JSON with the
// worker's own arithmetic, so the two sides must agree to the nanosecond; "exact" times are whole nanoseconds on the file's clock.
import Foundation

// Program entry point.
@main
// Exposes ClipTimeline for the Python test (modes above) and runs fixed label and rounding checks. Protects the exact
// picture times shown in the chapter editor and join player; a failure means a Start or End box could show a time that
// is off by a tick compared with what the worker writes into the file.
struct PictureTimesCheck {
    // Set when any fixed check fails.
    static var failures = 0

    // Prints a failure and counts it.
    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failures += 1; print("FAIL: \(what)") }
    }

    // Prints a JSON value built from plain numbers, nulls and arrays.
    // The Python test parses this line, so the keys are sorted to make the output stable.
    static func show(_ value: Any) {
        // .sortedKeys gives a stable byte-for-byte output; try! is fine in a test (a crash is a failure).
        let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
        print(String(decoding: data, as: UTF8.self))
    }

    // The timeline built from a packet table text, the way `ClipTimeline.read` builds it.
    // Used by the "lookup" mode.
    static func timeline(_ path: String) -> ClipTimeline {
        let text = try! String(contentsOfFile: path, encoding: .utf8)
        // parsePackets reads the FFprobe packet table text into stored pictures, hidden ones and exact times.
        let packets = ClipTimeline.parsePackets(text)
        // fileStart 0 because the table text carries no file start offset.
        return ClipTimeline(stored: packets.stored, fileStart: 0, hidden: packets.hidden, exact: packets.exact)
    }

    static func main() {
        let arguments = CommandLine.arguments
        // Pick the mode from argument 1; no argument gives an empty string and reaches the default case.
        switch arguments.count > 1 ? arguments[1] : "" {
        // Mode "table": print [start, duration] in nanoseconds per packet, or null where the table had no exact times.
        case "table":
            let packets = ClipTimeline.parsePackets(try! String(contentsOfFile: arguments[2], encoding: .utf8))
            show(packets.exact.map { entry -> Any in entry.map { [$0.start, $0.duration] as [Int64] } ?? NSNull() })
        // Mode "lookup": for each given time, the picture at or before it and whether the time hits it exactly (1) or not (0), or null when there are no exact times.
        case "lookup":
            let line = timeline(arguments[2])
            // dropFirst(3) skips the program name, the mode and the table path, leaving only the times.
            show(arguments.dropFirst(3).map { text -> Any in
                let time = Int64(text)!
                guard let number = line.frame(atOrBeforeExact: time) else { return NSNull() }
                return [Int64(number), line.pictures[number].exactNs == time ? 1 : 0] as [Int64]
            })
        // Mode "read": run the real reader on a real clip (needs the worker tools) and print each picture's exact start in shown order.
        case "read":
            let line = try! ClipTimeline.read(URL(fileURLWithPath: arguments[2]), in: HelperGroup())
            show(line.pictures.map { $0.exactNs.map { $0 as Any } ?? NSNull() })
        // Mode "labels": fixed checks, no input files.
        case "labels":
            // Default is nine decimal places, so no digit of the exact time is lost.
            expect(ClipTimeline.label(nanoseconds: 41_708_041_666) == "0:00:41.708041666", "nine places")
            // Hours are shown (1:02:03).
            expect(ClipTimeline.label(nanoseconds: 3_723_456_789_012) == "1:02:03.456789012", "hours")
            expect(ClipTimeline.label(nanoseconds: 1_500_000_000, places: 3) == "0:00:01.500", "three places")
            // Extra digits are cut, not rounded, so a label never shows a time later than the picture really is.
            expect(ClipTimeline.label(nanoseconds: 1_999_999_999, places: 3) == "0:00:01.999", "cut, not rounded")
            // A negative time is clamped to zero.
            expect(ClipTimeline.label(nanoseconds: -5) == "0:00:00.000000000", "never negative")
            // Two timelines, one with the whole numbers and one without.
            // A two-picture timeline that has whole-number times (start 1 s, each 41708333 ns long).
            let exact = ClipTimeline(stored: [(0, 0.0417, true), (0.0417, 0.0417, false)], fileStart: 0,
                                     exact: [(start: 1_000_000_000, duration: 41_708_333), (start: 1_041_708_333, duration: 41_708_333)])
            expect(exact.exactLabel(of: 1) == "0:00:00.041708333", "Start box text of the second picture: \(exact.exactLabel(of: 1))")
            // End of the last picture = start + duration.
            expect(exact.exactEndLabel(of: 1) == "0:00:00.083416666", "End box text of the last picture: \(exact.exactEndLabel(of: 1))")
            // A timeline without exact times: only floating-point seconds.
            let plain = ClipTimeline(stored: [(0, 0.04, true), (0.04, 0.04, false)], fileStart: 0)
            expect(!plain.hasExactTimes && plain.frame(atOrBeforeExact: 1) == nil, "no exact times without whole numbers")
            // Without exact times the label falls back to the seconds value.
            expect(plain.exactLabel(of: 1) == "0:00:00.040000000", "fallback text: \(plain.exactLabel(of: 1))")
            // A tie goes to the even number, like Python's round: one tick of 1/1024 s is 976562.5 ns.
            // Converting ticks of a 1/1024 s clock: 1 tick = 976562.5 ns, and ties round to the even number like Python's round(), so both sides agree.
            expect(ClipTimeline.nanoseconds(ticks: 1, num: 1, den: 1024) == 976_562, "tie goes to the even number")
            expect(ClipTimeline.nanoseconds(ticks: 3, num: 1, den: 1024) == 2_929_688, "tie 2929687.5 goes to the even number")
            expect(ClipTimeline.nanoseconds(ticks: -1, num: 1, den: 1024) == -976_562, "negative ticks")
            // A zero denominator means no time base, so there is no answer (nil), not a crash.
            expect(ClipTimeline.nanoseconds(ticks: 1, num: 1, den: 0) == nil, "no time base")
        default:
            print("FAIL: unknown mode")
            failures += 1
        }
        print(failures == 0 ? "PASSED" : "FAILED")
        exit(failures == 0 ? 0 : 1)
    }
}
