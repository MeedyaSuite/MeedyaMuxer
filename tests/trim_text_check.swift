// Fixed cases for the typed trim text rules (src/apple/TrimText.swift). No window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/TrimText.swift and src/apple/TrimPlayer.swift (and the files that one needs) by tests/test_trim_text.py, which passes
// the path of tests/trim_text_cases.json as the first argument. The same JSON is run by a Python test against the worker's own functions,
// so a case that passes both ways proves the Swift port reads text exactly as the worker does. Prints FAILED lines, then DONE.
import Foundation

@main
struct TrimTextCheck {
    // Count of failed checks.
    static var failures = 0
    /// Records one check.
    static func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }

    /// A timeline built from picture lengths in clock ticks (a time base of 1/den), shown order = stored order, first picture a keyframe.
    static func timeline(den: Int64, ticks: [Int64]) -> ClipTimeline {
        var stored: [(Double, Double, Bool)] = []
        var exact: [(start: Int64, duration: Int64)?] = []
        var at: Int64 = 0
        for (index, length) in ticks.enumerated() {
            // Whole nanoseconds from the integer ticks, as the real reader does.
            let start = ClipTimeline.nanoseconds(ticks: at, num: 1, den: den)!, duration = ClipTimeline.nanoseconds(ticks: length, num: 1, den: den)!
            stored.append((Double(start) / 1e9, Double(duration) / 1e9, index == 0))
            exact.append((start, duration))
            at += length
        }
        return ClipTimeline(stored: stored, fileStart: 0, exact: exact)
    }

    /// A JSON value read as a bound: ["time", seconds] or ["frame", n]; nil for null.
    static func bound(_ value: Any?) -> TrimBound? {
        guard let pair = value as? [Any], pair.count == 2, let kind = pair[0] as? String else { return nil }
        if kind == "frame", let number = pair[1] as? Int { return .frame(number) }
        if kind == "time", let seconds = (pair[1] as? NSNumber)?.doubleValue { return .time(seconds) }
        return nil
    }

    /// Whether two bounds are the same (times within a nanosecond).
    static func same(_ a: TrimBound?, _ b: TrimBound?) -> Bool {
        switch (a, b) {
        case (nil, nil): return true
        case (.frame(let x)?, .frame(let y)?): return x == y
        case (.time(let x)?, .time(let y)?): return abs(x - y) <= 1e-9 * max(1, abs(x))
        default: return false
        }
    }

    static func main() {
        // The shared vectors.
        let path = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : ""
        guard let data = FileManager.default.contents(atPath: path), let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            print("FAILED: cannot read the cases file at \(path)"); exit(1)
        }
        for item in root["parse_time"] as? [[String: Any]] ?? [] {
            let input = item["in"] as? String ?? ""
            do {
                let got = try TrimText.parseTime(input).map { TrimBound.time($0) }
                check(item["error"] == nil && same(got, bound(item["value"])), "parse_time \(input.debugDescription)")
            } catch let error as TrimTextError {
                check(item["error"] as? String == error.message, "parse_time \(input.debugDescription) error: \(error.message)")
            } catch { check(false, "parse_time other error") }
        }
        for item in root["parse_frame"] as? [[String: Any]] ?? [] {
            let input = item["in"] as? String ?? ""
            do {
                let got = try TrimText.parseFrame(input).map { TrimBound.frame($0) }
                check(item["error"] == nil && same(got, bound(item["value"])), "parse_frame \(input.debugDescription)")
            } catch let error as TrimTextError {
                check(item["error"] as? String == error.message, "parse_frame \(input.debugDescription) error: \(error.message)")
            } catch { check(false, "parse_frame other error") }
        }
        for item in root["join_trims"] as? [[String: Any]] ?? [] {
            let count = item["count"] as? Int ?? 0
            let entries = (item["trims"] as? [[String: Any]] ?? []).map {
                TrimEntry(start: $0["start"] as? String, end: $0["end"] as? String, unit: $0["unit"] as? String)
            }
            let label = "join_trims \(item["trims"] ?? "nil") x\(count)"
            do {
                let got = try TrimText.joinTrims(entries, count: count)
                let want = item["result"] as? [[Any]] ?? []
                check(item["error"] == nil && got.count == want.count && zip(got, want).allSatisfy { same($0.start, bound($1[0])) && same($0.end, bound($1[1])) }, label)
            } catch let error as TrimTextError {
                check(item["error"] as? String == error.message, "\(label) error: \(error.message)")
            } catch { check(false, "\(label) other error") }
        }
        for item in root["check"] as? [[String: Any]] ?? [] {
            let notes = TrimText.check(start: item["start"] as? String, end: item["end"] as? String, unit: TrimUnit(jobText: item["unit"] as? String),
                                       lengthSeconds: (item["length"] as? NSNumber)?.doubleValue, frameCount: item["frames"] as? Int)
            check(notes.start == item["startNote"] as? String && notes.end == item["endNote"] as? String, "check \(item["start"] ?? "") / \(item["end"] ?? "") \(item["unit"] ?? "") -> \(notes)")
        }
        check(TrimText.timeLabel(100.5) == "0:01:40.500", "time label in milliseconds")
        check(TrimText.timeLabel(1.0000000006) == "0:00:01.000000001", "time label with nine places")
        check(TrimText.timeLabel(3723.25) == "1:02:03.250", "time label with hours")
        // A frame number too large for an Int is accepted as a huge frame (the worker accepts any size), and then is past the end.
        check((try? TrimText.parseFrame("99999999999999999999")) == Int.max, "a huge frame number")
        check(TrimText.check(start: "99999999999999999999", end: nil, unit: .frames, lengthSeconds: 5, frameCount: 120).start != nil, "a huge frame is past the end")
        // The unit word.
        check(TrimUnit(jobText: "frames") == .frames && TrimUnit(jobText: "time") == .time && TrimUnit(jobText: nil) == .time && TrimUnit(jobText: "x") == .time, "unit words")

        // Frame -> time -> frame identity for every frame, on three exact tables.
        let steady24 = timeline(den: 24000, ticks: Array(repeating: 1001, count: 600))
        let steady60 = timeline(den: 60000, ticks: Array(repeating: 1001, count: 900))
        // Variable rate: pictures of different lengths (a mix of 24, 30, 15, 12 and other frame lengths), time base 1/90000.
        let pattern: [Int64] = [3750, 3000, 6000, 7500, 3003, 4500, 1500, 3600, 9000, 3750]
        let variable = timeline(den: 90000, ticks: (0..<500).map { pattern[$0 % pattern.count] + Int64($0 % 7) })
        for (name, clip) in [("23.976", steady24), ("59.94", steady60), ("variable", variable)] {
            check(clip.hasExactTimes, "\(name) has exact times")
            var bad = 0
            for index in 0..<clip.count {
                let frame = String(index + 1)
                // Frame -> time (start and end) -> frame, and time -> frame -> time.
                for side in [TrimSide.start, .end] {
                    guard case .success(let timeText) = TrimText.convert(TypedTime(text: frame, unit: .frames), side: side, to: .time, timeline: clip),
                          case .success(let back) = TrimText.convert(TypedTime(text: timeText, unit: .time), side: side, to: .frames, timeline: clip),
                          back == frame,
                          case .success(let again) = TrimText.convert(TypedTime(text: back, unit: .frames), side: side, to: .time, timeline: clip),
                          again == timeText else { bad += 1; continue }
                }
                // The labels are the ones the player boxes use.
                if case .success(let startText) = TrimText.convert(TypedTime(text: frame, unit: .frames), side: .start, to: .time, timeline: clip) {
                    if startText != clip.exactLabel(of: index) { bad += 1 }
                } else { bad += 1 }
                if case .success(let endText) = TrimText.convert(TypedTime(text: frame, unit: .frames), side: .end, to: .time, timeline: clip) {
                    if endText != clip.exactEndLabel(of: index) { bad += 1 }
                } else { bad += 1 }
            }
            check(bad == 0, "\(name): frame -> time -> frame identity (\(bad) frames wrong)")
        }
        // Spot values at 23.976: frame 1 starts at 0, frame 25 starts at 24 x 1001/24000 s = 1.001 s; its end is the next start.
        if case .success(let text) = TrimText.convert(TypedTime(text: "25", unit: .frames), side: .start, to: .time, timeline: steady24) { check(text == "0:00:01.001000000", "frame 25 start is \(text)") } else { check(false, "frame 25 start") }
        if case .success(let text) = TrimText.convert(TypedTime(text: "24", unit: .frames), side: .end, to: .time, timeline: steady24) { check(text == "0:00:01.001000000", "frame 24 end is \(text)") } else { check(false, "frame 24 end") }
        // A start time between two frames belongs to the one before; an end time between two frames includes the one it is inside.
        if case .success(let text) = TrimText.convert(TypedTime(text: "1.02", unit: .time), side: .start, to: .frames, timeline: steady24) { check(text == "25", "start 1.02 s is frame \(text)") } else { check(false, "start 1.02") }
        if case .success(let text) = TrimText.convert(TypedTime(text: "1.02", unit: .time), side: .end, to: .frames, timeline: steady24) { check(text == "25", "end 1.02 s is frame \(text)") } else { check(false, "end 1.02") }
        // An end exactly on a frame boundary includes the frame that ends there, not the next.
        if case .success(let text) = TrimText.convert(TypedTime(text: "1.001", unit: .time), side: .end, to: .frames, timeline: steady24) { check(text == "24", "end 1.001 s is frame \(text)") } else { check(false, "end 1.001") }
        // Failures: no table, frame past the end, start past the end, end of zero, unreadable.
        if case .failure(let error) = TrimText.convert(TypedTime(text: "5", unit: .frames), side: .start, to: .time, timeline: nil) { check(error.message == TrimText.noPictureTable, "no table note") } else { check(false, "no table") }
        if case .failure(let error) = TrimText.convert(TypedTime(text: "601", unit: .frames), side: .end, to: .time, timeline: steady24) { check(error.message == "Frame 601 is past the end of the clip, which has 600 frames.", "frame past the end note") } else { check(false, "frame past end") }
        if case .failure(let error) = TrimText.convert(TypedTime(text: "9999", unit: .time), side: .start, to: .frames, timeline: steady24) { check(error.message.hasPrefix("The start time is past the end of the clip"), "start past the end note") } else { check(false, "start past end") }
        if case .failure(let error) = TrimText.convert(TypedTime(text: "0", unit: .time), side: .end, to: .frames, timeline: steady24) { check(error.message == TrimText.endIsZero, "end zero note") } else { check(false, "end zero") }
        if case .failure(let error) = TrimText.convert(TypedTime(text: "abc", unit: .time), side: .start, to: .frames, timeline: steady24) { check(error.message.hasPrefix("Could not read the time"), "unreadable note") } else { check(false, "unreadable") }
        // An end beyond the clip is the last frame.
        if case .success(let text) = TrimText.convert(TypedTime(text: "99999", unit: .time), side: .end, to: .frames, timeline: steady24) { check(text == "600", "end past the clip is the last frame (\(text))") } else { check(false, "end past clip") }
        // Blank converts to blank.
        if case .success(let text) = TrimText.convert(TypedTime(text: "  ", unit: .time), side: .start, to: .frames, timeline: steady24) { check(text == "", "blank stays blank") } else { check(false, "blank") }

        // TypedRange: the original typed text and unit are what every conversion starts from.
        var range = TypedRange(unit: .time)
        range.edit(.start, text: "1.001")
        range.edit(.end, text: " 2:00.5 ")
        check(range.start == TypedTime(text: "1.001", unit: .time) && range.originalStart == range.start, "edit stores the text with its unit")
        check(range.endText == " 2:00.5 ", "the text is kept exactly as typed")
        check(range.switchUnit(to: .time, timeline: steady24) == .unchanged, "same unit is unchanged")
        check(range.switchUnit(to: .frames, timeline: steady24) == .switched && range.unit == .frames, "switch to frames")
        check(range.startText == "25" || range.startText == "24", "start shown as a frame number (\(range.startText))")
        check(range.start?.unit == .frames && range.end?.unit == .frames, "shown values carry the frame unit")
        check(range.switchUnit(to: .time, timeline: steady24) == .switched, "switch back")
        check(range.startText == "1.001" && range.endText == " 2:00.5 ", "switching back returns exactly what was typed (\(range.startText) | \(range.endText))")
        // Typed in frames, switched to time and back: the frame numbers return exactly.
        var framed = TypedRange(unit: .frames)
        framed.edit(.start, text: "100"); framed.edit(.end, text: "250")
        check(framed.switchUnit(to: .time, timeline: steady24) == .switched, "frames to time")
        check(framed.startText == steady24.exactLabel(of: 99) && framed.endText == steady24.exactEndLabel(of: 249), "frames shown as the exact labels")
        check(framed.switchUnit(to: .frames, timeline: steady24) == .switched && framed.startText == "100" && framed.endText == "250", "frames come back exactly")
        // A new edit replaces the original: after typing in time, switching never goes back to the old text.
        framed.switchUnit(to: .time, timeline: steady24).self == .switched ? () : check(false, "switch again")
        framed.edit(.start, text: "0:00:05")
        check(framed.originalStart == TypedTime(text: "0:00:05", unit: .time), "a new edit replaces the original")
        check(framed.switchUnit(to: .frames, timeline: steady24) == .switched && framed.startText == "120" && framed.endText == "250", "mixed originals each convert from their own (\(framed.startText) | \(framed.endText))")
        // Nothing is lost when a conversion is impossible.
        var held = TypedRange(unit: .time)
        held.edit(.start, text: "5"); held.edit(.end, text: "bogus")
        if case .refused(let notes) = held.switchUnit(to: .frames, timeline: steady24) { check(notes.start == nil && notes.end?.hasPrefix("Could not read the time") == true, "refusal names the box") } else { check(false, "unreadable end refuses") }
        check(held.unit == .time && held.startText == "5" && held.endText == "bogus", "a refused switch changes nothing")
        if case .refused(let notes) = held.switchUnit(to: .frames, timeline: nil) { check(notes.start == TrimText.noPictureTable, "no table refuses") } else { check(false, "no table refuses") }
        var blank = TypedRange(unit: .time)
        check(blank.switchUnit(to: .frames, timeline: nil) == .switched && blank.unit == .frames, "a blank range switches with no table")
        blank.edit(.start, text: "   ")
        check(blank.start == nil, "spaces only is blank")

        // The list-wide rules (J5, D-540): synced ranges, needing the picture table, and all-or-nothing switching.
        var kept = TypedRange(unit: .time)
        kept.edit(.start, text: "1.001"); kept.edit(.end, text: "bogus")
        check(TypedRange.synced(existing: kept, start: "1.001", end: "bogus", unit: .time) == kept, "an unchanged range is kept as it was")
        let outside = TypedRange.synced(existing: kept, start: "5", end: "", unit: .time)
        check(outside.startText == "5" && outside.originalStart == TypedTime(text: "5", unit: .time), "text changed from outside replaces the stored range")
        check(TypedRange.synced(existing: kept, start: "1.001", end: "bogus", unit: .frames).unit == .frames, "a range from another unit is rebuilt")
        check(kept.needsPictureTable(for: .frames) && !kept.needsPictureTable(for: .time), "only text typed in the other unit needs the table")
        check(!TypedRange(unit: .time).needsPictureTable(for: .frames), "a blank range needs no table")
        var good = TypedRange(unit: .time); good.edit(.start, text: "5")
        var bad = TypedRange(unit: .time); bad.edit(.start, text: "bogus")
        let both = TrimText.switchAll(["a": good, "b": bad], to: .frames, timelines: ["a": steady24, "b": steady24])
        check(both.refused && both.ranges["a"]?.unit == .time && both.ranges["a"]?.startText == "5" && both.notes["a"] == nil && both.notes["b"]?.start != nil,
              "one clip that cannot convert leaves every clip as it was")
        let fine = TrimText.switchAll(["a": good], to: .frames, timelines: ["a": steady24])
        check(!fine.refused && fine.ranges["a"]?.unit == .frames && fine.ranges["a"]?.startText == "120", "all clips convert together (\(fine.ranges["a"]?.startText ?? "-"))")
        let noTable = TrimText.switchAll(["a": good], to: .frames, timelines: [:])
        check(noTable.refused && noTable.notes["a"]?.start == TrimText.noPictureTable, "a clip with no picture table is refused in plain words")

        // Report.
        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
