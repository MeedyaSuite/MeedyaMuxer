// Typed trim times: checked at once, and converted (never cleared) when the unit changes between Time and Frame (D-540, #452).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure rules. Nothing here draws a window: the inputs are plain text and a clip's picture table (`ClipTimeline`, built by
// TrimPlayer.swift), the outputs are plain values, so tests/trim_text_check.swift can run every case with no window
// (built by tests/test_trim_text.py).
//
// Two jobs:
//  1. A STRICT Swift port of the worker's `parse_clip_time`, `parse_frame_number` and `join_job_trims` (src/engine/remux_helper.py):
//     the same accepted forms and the same error sentences, so a box can show the worker's own note the moment the person leaves it,
//     instead of the join refusing after Join is pressed. tests/trim_text_cases.json holds the shared vectors; a Python test runs them
//     against the worker's functions and the Swift check runs them against this file, so the two cannot drift apart.
//  2. Converting a typed range between Time and Frame using each clip's EXACT picture table (never the average frame rate).
//     A start time becomes the frame at or before it; an end time becomes the last frame shown before it. The conversion always
//     starts from what was ORIGINALLY typed (with the unit it was typed in), so switching away and back returns exactly the typed text.

import Foundation

/// The two ways a trim can be typed. The raw values are the words the job file carries as `unit`.
enum TrimUnit: String, Equatable {
    /// Seconds, mm:ss or hh:mm:ss.
    case time
    /// Frame numbers, counted from 1.
    case frames

    /// The unit the worker reads from a job's `unit` text: only the word "frames" means frames, anything else is time (as the worker does).
    init(jobText: String?) { self = jobText == "frames" ? .frames : .time }
}

/// Which end of a trim.
enum TrimSide: Equatable {
    case start, end
}

/// One typed value together with the unit it was typed in. A bare string is never stored without its unit.
struct TypedTime: Equatable {
    /// The text exactly as typed (not trimmed), so converting back returns it unchanged.
    let text: String
    /// The unit the person had chosen when typing it.
    let unit: TrimUnit
}

/// A worker-style note: the plain sentence to show beside a box, naming nothing technical.
struct TrimTextError: Error, Equatable {
    /// The sentence, the same words the worker uses where it has them.
    let message: String
}

/// One end of a trim as the worker reads it: a time in seconds or a frame number. nil (outside this type) means "not set".
enum TrimBound: Equatable {
    /// A time in seconds from the first picture.
    case time(Double)
    /// A frame number counted from 1.
    case frame(Int)
}

/// One clip's typed trim as a job carries it (`trims` in the job file): start, end and unit, each possibly empty.
struct TrimEntry: Equatable {
    /// The start text, nil or empty when not typed.
    var start: String?
    /// The end text, nil or empty when not typed.
    var end: String?
    /// The unit word: "frames" for frames, anything else is time.
    var unit: String?
}

/// What the worker reads for one clip: a start and an end, each nil for "the whole way".
struct ParsedTrim: Equatable {
    var start: TrimBound?
    var end: TrimBound?
}

/// Notes to show beside the two boxes of one clip. nil means nothing to say.
struct TrimNotes: Equatable {
    var start: String?
    var end: String?
    /// True when neither box has anything to say.
    var isClear: Bool { start == nil && end == nil }
}

/// What a switch of unit did.
enum TrimSwitch: Equatable {
    /// The same unit was asked for: nothing changed.
    case unchanged
    /// The unit changed and what was typed was converted (or returned exactly as first typed).
    case switched
    /// Something typed could not be converted, so nothing was changed. The notes say why; the person's text is still there.
    case refused(notes: TrimNotes)
}

/// One clip's typed range with the unit it is shown in, and what was originally typed. (Named TypedRange because the app's own `ClipRange` in
/// MacRemuxHelperApp.swift holds the plain start, end and start method; the wiring step stores a TypedRange in it.)
struct TypedRange: Equatable {
    /// The unit the boxes now show.
    private(set) var unit: TrimUnit
    /// The start now shown (its unit is always `unit`), or nil when blank.
    private(set) var start: TypedTime?
    /// The end now shown (its unit is always `unit`), or nil when blank.
    private(set) var end: TypedTime?
    /// The start exactly as last typed, with the unit it was typed in; conversions always begin here.
    private(set) var originalStart: TypedTime?
    /// The end exactly as last typed, with the unit it was typed in.
    private(set) var originalEnd: TypedTime?

    /// An empty range in a unit.
    init(unit: TrimUnit) { self.unit = unit }

    /// The start text for the box.
    var startText: String { start?.text ?? "" }
    /// The end text for the box.
    var endText: String { end?.text ?? "" }

    /// A new edit replaces the original: the text is stored with the unit now shown. Blank (spaces only) clears the side.
    mutating func edit(_ side: TrimSide, text: String) {
        // A blank box means "not set"; anything else is kept exactly as typed, with its unit.
        let value: TypedTime? = text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : TypedTime(text: text, unit: unit)
        // Shown and original are the same for a new edit.
        switch side {
        case .start: start = value; originalStart = value
        case .end: end = value; originalEnd = value
        }
    }

    /// Switches the unit, converting from what was originally typed. Nothing is changed when any typed side cannot be converted.
    /// - Parameters:
    ///   - target: the unit to show.
    ///   - timeline: the clip's picture table; nil when it has not been read (a typed value then cannot be converted).
    mutating func switchUnit(to target: TrimUnit, timeline: ClipTimeline?) -> TrimSwitch {
        // The same unit again: nothing to do.
        if target == unit { return .unchanged }
        // Work out both sides first, so a failure on one leaves the other untouched.
        var notes = TrimNotes()
        var newStart: TypedTime?, newEnd: TypedTime?
        // Convert one side from its original typed value.
        func convert(_ original: TypedTime?, _ side: TrimSide) -> TypedTime? {
            // Blank stays blank.
            guard let original else { return nil }
            // Typed in the unit now wanted: show exactly what was typed.
            if original.unit == target { return original }
            // Otherwise convert with the exact picture table.
            switch TrimText.convert(original, side: side, to: target, timeline: timeline) {
            case .success(let text): return TypedTime(text: text, unit: target)
            case .failure(let error):
                // Remember the note against the side that failed.
                if side == .start { notes.start = error.message } else { notes.end = error.message }
                return nil
            }
        }
        newStart = convert(originalStart, .start)
        newEnd = convert(originalEnd, .end)
        // Any note means nothing changes.
        if !notes.isClear { return .refused(notes: notes) }
        unit = target; start = newStart; end = newEnd
        return .switched
    }
}

extension TypedRange {
    /// The typed range kept for a clip, or a fresh one when what the boxes hold has since been changed from outside (the trim player, an Undo,
    /// a stopped job coming back). The text in the boxes always wins: a stored range whose text no longer matches is dropped, and the new one
    /// takes the text as typed in the unit now shown, so a later switch never converts from stale text.
    /// - Parameters:
    ///   - existing: the range kept earlier for this clip, if any.
    ///   - start: the Start box text now.
    ///   - end: the End box text now.
    ///   - unit: the unit the boxes are shown in now.
    static func synced(existing: TypedRange?, start: String, end: String, unit: TrimUnit) -> TypedRange {
        // Still describing exactly what the boxes hold, in the unit now shown: keep it (it remembers what was first typed).
        if let existing, existing.unit == unit, existing.startText == start, existing.endText == end { return existing }
        // Otherwise start again from the boxes, as if typed now.
        var fresh = TypedRange(unit: unit)
        fresh.edit(.start, text: start)
        fresh.edit(.end, text: end)
        return fresh
    }

    /// Whether switching to the other unit needs the clip's picture table: only when something typed was typed in the other unit.
    /// - Parameter target: the unit wanted.
    func needsPictureTable(for target: TrimUnit) -> Bool {
        // Blank sides and sides typed in the wanted unit come back exactly as typed; only the rest is converted.
        [originalStart, originalEnd].contains { $0 != nil && $0?.unit != target }
    }
}

/// The result of switching every clip of a list between Time and Frame at once.
struct BatchSwitch<Key: Hashable> {
    /// The ranges after the switch; the unchanged ranges when it was refused.
    var ranges: [Key: TypedRange]
    /// The notes of every clip that could not be converted (empty when the switch worked).
    var notes: [Key: TrimNotes]
    /// True when nothing was changed because at least one clip could not be converted.
    var refused: Bool { !notes.isEmpty }
}

extension TrimText {
    /// Switches every clip's typed range to another unit, all or nothing: if any clip cannot be converted, no clip changes and the notes say why.
    /// - Parameters:
    ///   - ranges: each clip's typed range.
    ///   - target: the unit wanted.
    ///   - timelines: each clip's picture table where one was read; a clip with typed text to convert and no table is refused with a plain note.
    static func switchAll<Key: Hashable>(_ ranges: [Key: TypedRange], to target: TrimUnit, timelines: [Key: ClipTimeline]) -> BatchSwitch<Key> {
        var converted = ranges
        var notes: [Key: TrimNotes] = [:]
        for (key, range) in ranges {
            var copy = range
            // A refused clip keeps its note; a converted one is stored in the copy.
            if case .refused(let why) = copy.switchUnit(to: target, timeline: timelines[key]) { notes[key] = why } else { converted[key] = copy }
        }
        // One refusal leaves every clip as it was.
        return notes.isEmpty ? BatchSwitch(ranges: converted, notes: [:]) : BatchSwitch(ranges: ranges, notes: notes)
    }
}

/// The rules, grouped in one caseless enum so no value is made by mistake.
enum TrimText {
    // MARK: The worker's sentences (kept word for word; tests/test_trim_text.py pins each against remux_helper.py)

    /// The worker's sentence for a time it cannot read. Input: the text. Output: the note.
    static func unreadableTime(_ text: String) -> String { "Could not read the time \"\(text)\". Use seconds, mm:ss or hh:mm:ss, such as 1:02:03.5." }
    /// The worker's sentence for a frame number it cannot read. Input: the text. Output: the note.
    static func unreadableFrame(_ text: String) -> String { "Could not read the frame number \"\(text)\". Frames are counted from 1." }
    /// The worker's sentence for trims that do not match the clip list.
    static let listMismatch = "The start and end times do not match the clip list."
    /// The worker's sentence for an end frame before the start frame.
    static let endFrameBeforeStart = "The end frame must not be before the start frame."
    /// The worker's sentence for an end time of zero.
    static let endIsZero = "The end time must be after the start of the clip. Leave End blank to use the whole clip."
    /// The worker's sentence for an end time at or before the start time.
    static let endBeforeStart = "The end time must be after the start time."
    /// The worker's sentence for a start time at or past the clip's end. Input: the clip's length in seconds.
    static func startPastEnd(length: Double) -> String { "The start time is past the end of the clip (\(timeLabel(length)))." }
    /// The worker's sentence for a frame number past the last picture.
    static func framePastEnd(_ number: Int, count: Int) -> String { "Frame \(number) is past the end of the clip, which has \(count) frames." }
    /// The note for a time that cannot be converted because the clip's pictures have not been read yet.
    static let noPictureTable = "The clip's pictures have not been read yet, so this cannot be changed between Time and Frame."

    // MARK: Reading text (a strict port of the worker)

    /// The worker's `clip_time_label`: h:mm:ss.mmm, or nine decimals when the time is not a whole number of milliseconds.
    static func timeLabel(_ seconds: Double) -> String {
        // Whole nanoseconds, to the nearest (ties to even, as Python's round).
        let nanoseconds = Int64((seconds * 1e9).rounded(.toNearestOrEven))
        // Three places for a whole number of milliseconds, nine otherwise.
        let places = nanoseconds % 1_000_000 == 0 ? 3 : 9
        let total = nanoseconds / 1_000_000_000, rest = nanoseconds % 1_000_000_000
        let digits = String(String(format: "%09lld", rest).prefix(places))
        return String(format: "%lld:%02lld:%02lld", total / 3600, total / 60 % 60, total % 60) + "." + digits
    }

    /// The text with every Unicode decimal digit (as Python's `\d` accepts) turned into its ASCII digit. Input: text. Output: the same text in ASCII digits.
    private static func asciiDigits(_ text: String) -> String {
        // Map each character: decimal digits to ASCII, everything else unchanged.
        String(text.unicodeScalars.map { scalar -> Character in
            // Only the "decimal number" category counts, as `\d` does.
            if scalar.properties.generalCategory == .decimalNumber, let value = scalar.properties.numericValue { return Character(String(Int(value))) }
            return Character(scalar)
        })
    }

    /// Whether the text is one or more decimal digits of any script (what Python's `\d` accepts).
    private static func allDigits(_ text: Substring) -> Bool {
        !text.isEmpty && text.unicodeScalars.allSatisfy { $0.properties.generalCategory == .decimalNumber }
    }

    /// The worker's `parse_clip_time`: seconds, mm:ss or hh:mm:ss with optional decimals.
    /// - Parameter value: what was typed, or nil.
    /// - Returns: the seconds, or nil for blank text (not set).
    /// - Throws: `TrimTextError` with the worker's sentence when the text does not match. Minutes are 0 to 59 (one or two digits), seconds 00 to 59.
    static func parseTime(_ value: String?) throws -> Double? {
        // Trim spaces; blank is "not set".
        let text = (value ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return nil }
        // The worker's sentence names the text as stripped but otherwise as typed.
        let failure = TrimTextError(message: unreadableTime(text))
        // Split off the decimals: they belong to the last part only. Parts are split on the ORIGINAL characters so the
        // [0-5] rule below can tell an ASCII digit from another script's digit, as the worker's pattern does.
        let dot = text.split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
        guard dot.count <= 2 else { throw failure }
        // The decimals, if a dot was typed: one or more decimal digits.
        var fraction = 0.0
        if dot.count == 2 {
            guard allDigits(dot[1]), let decimals = Double("0." + asciiDigits(String(dot[1]))) else { throw failure }
            fraction = decimals
        }
        // The colon-separated parts of the whole part, e.g. "1:02:03".
        let parts = dot[0].split(separator: ":", omittingEmptySubsequences: false)
        // Every part is made of decimal digits only.
        guard parts.allSatisfy(allDigits) else { throw failure }
        // Minutes and seconds follow the worker's pattern: minutes [0-5]?\d, seconds [0-5]\d; [0-5] is ASCII only.
        func low(_ part: Substring) -> Bool { part.first.map { $0 >= "0" && $0 <= "5" && $0.isASCII } ?? false }
        func minuteOK(_ part: Substring) -> Bool { part.count == 1 || (part.count == 2 && low(part)) }
        func secondOK(_ part: Substring) -> Bool { part.count == 2 && low(part) }
        switch parts.count {
        case 1: break
        case 2: guard minuteOK(parts[0]), secondOK(parts[1]) else { throw failure }
        case 3: guard minuteOK(parts[1]), secondOK(parts[2]) else { throw failure }
        default: throw failure
        }
        // Base-60 accumulation, as the worker does; a number too large for a Double is not a time.
        var total = 0.0
        for part in parts { guard let number = Double(asciiDigits(String(part))) else { throw failure }; total = total * 60 + number }
        return total + fraction
    }

    /// The worker's `parse_frame_number`: whole digits, one or more, counted from 1.
    /// - Returns: the frame number, or nil for blank text.
    /// - Throws: `TrimTextError` with the worker's sentence for anything else (including 0).
    static func parseFrame(_ value: String?) throws -> Int? {
        let text = (value ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return nil }
        let ascii = asciiDigits(text)
        // Decimal digits only, and not zero (frames are counted from 1).
        guard allDigits(Substring(text)), number(ascii) != 0 else { throw TrimTextError(message: unreadableFrame(text)) }
        return number(ascii)
    }

    /// A string of ASCII digits as an Int; one too large for an Int is Int.max (no clip has that many pictures, so it is "past the end").
    private static func number(_ digits: String) -> Int { Int(digits) ?? Int.max }

    /// The worker's `join_job_trims`: one parsed start and end for each clip, or the worker's first error.
    /// - Parameters:
    ///   - entries: the job's `trims` list; empty means no clip has a trim.
    ///   - count: how many clips there are.
    static func joinTrims(_ entries: [TrimEntry], count: Int) throws -> [ParsedTrim] {
        // One entry per clip, or blank entries when there are none.
        let values = entries.isEmpty ? Array(repeating: TrimEntry(), count: count) : entries
        // Each clip needs its own entry.
        guard values.count == count else { throw TrimTextError(message: listMismatch) }
        var result: [ParsedTrim] = []
        for value in values {
            // Frames are read as frame numbers, anything else as a time.
            let frames = TrimUnit(jobText: value.unit) == .frames
            var start: TrimBound?, end: TrimBound?
            // Start is read first, then end, so the first problem is the start's (as the worker does).
            if frames {
                start = try parseFrame(value.start).map { .frame($0) }
                end = try parseFrame(value.end).map { .frame($0) }
            } else {
                start = try parseTime(value.start).map { .time($0) }
                end = try parseTime(value.end).map { .time($0) }
            }
            // Frame 1 is the very start, so it is no trim at all.
            if case .frame(1)? = start { start = nil }
            // An end frame before the start frame is nonsense (checked only while a start frame is left).
            if case .frame(let from)? = start, case .frame(let to)? = end, to < from { throw TrimTextError(message: endFrameBeforeStart) }
            // An end of zero would make an empty clip.
            if case .time(0)? = end { throw TrimTextError(message: endIsZero) }
            // A start of 0 is also no trim.
            if case .time(0)? = start { start = nil }
            result.append(ParsedTrim(start: start, end: end))
        }
        return result
    }

    // MARK: Checking one clip's boxes at once

    /// The notes to show beside a clip's two boxes, as soon as the person leaves them.
    /// - Parameters:
    ///   - start: the typed start text.
    ///   - end: the typed end text.
    ///   - unit: the unit the boxes are in.
    ///   - lengthSeconds: the clip's length in seconds when known (used for "past the end" of a time).
    ///   - frameCount: how many pictures the clip has when known (used for "past the end" of a frame number).
    static func check(start: String?, end: String?, unit: TrimUnit, lengthSeconds: Double?, frameCount: Int?) -> TrimNotes {
        var notes = TrimNotes()
        // Read each side with the worker's rules; an unreadable side gets its note at once.
        var startBound: TrimBound?, endBound: TrimBound?
        do { startBound = try read(start, unit) } catch let error as TrimTextError { notes.start = error.message } catch {}
        do { endBound = try read(end, unit) } catch let error as TrimTextError { notes.end = error.message } catch {}
        // Past the end of the clip.
        if notes.start == nil, case .time(let seconds)? = startBound, let length = lengthSeconds, seconds > 0, seconds >= length {
            notes.start = startPastEnd(length: length)
        }
        if notes.start == nil, case .frame(let number)? = startBound, let count = frameCount, number > count { notes.start = framePastEnd(number, count: count) }
        if notes.end == nil, case .frame(let number)? = endBound, let count = frameCount, number > count { notes.end = framePastEnd(number, count: count) }
        // The end against the start (only when both read and the start has no note).
        if notes.end == nil, notes.start == nil {
            switch (startBound, endBound) {
            case (.frame(let from)?, .frame(let to)?) where from > 1 && to < from: notes.end = endFrameBeforeStart
            case (_, .time(0)?): notes.end = endIsZero
            case (.time(let from)?, .time(let to)?) where from > 0 && to <= from: notes.end = endBeforeStart
            default: break
            }
        } else if notes.end == nil, case .time(0)? = endBound {
            notes.end = endIsZero
        }
        return notes
    }

    /// Reads one box with the unit's rule. Input: the text and unit. Output: the bound, or nil when blank. Throws the worker's sentence.
    private static func read(_ text: String?, _ unit: TrimUnit) throws -> TrimBound? {
        switch unit {
        case .frames: return try parseFrame(text).map { .frame($0) }
        case .time: return try parseTime(text).map { .time($0) }
        }
    }

    // MARK: Converting between Time and Frame with the exact picture table

    /// The most an end time is pulled back before looking for the frame it ends, in seconds: the frame is INCLUDED, so a time that is
    /// exactly the end of frame N belongs to frame N, not to the frame after it.
    static let endAllowance = 0.001

    /// Converts one typed value to the other unit.
    /// - Parameters:
    ///   - typed: the value as originally typed, with its unit.
    ///   - side: which end it is.
    ///   - target: the unit wanted.
    ///   - timeline: the clip's picture table; nil gives a note instead of a guess from an average rate.
    /// - Returns: the new text, or the note saying why it cannot be converted.
    static func convert(_ typed: TypedTime, side: TrimSide, to target: TrimUnit, timeline: ClipTimeline?) -> Result<String, TrimTextError> {
        // Same unit: exactly what was typed.
        if typed.unit == target { return .success(typed.text) }
        // The exact picture table is needed; the average rate is never used.
        guard let timeline, timeline.count > 0 else { return .failure(TrimTextError(message: noPictureTable)) }
        do {
            switch target {
            case .frames:
                // A time to a frame number.
                guard let seconds = try parseTime(typed.text) else { return .success("") }
                switch side {
                case .start:
                    // A start at or past the end leaves nothing: say so instead of picking the last frame.
                    if seconds > 0, seconds >= timeline.length { return .failure(TrimTextError(message: startPastEnd(length: timeline.length))) }
                    // The frame at or before the start time (frame 1 is index 0).
                    return .success(String(timeline.frame(atOrBefore: seconds) + 1))
                case .end:
                    // An end of zero (or less) has no frame.
                    if seconds <= 0 { return .failure(TrimTextError(message: endIsZero)) }
                    // The last frame shown before the end time.
                    return .success(String(timeline.frame(atOrBefore: seconds - endAllowance) + 1))
                }
            case .time:
                // A frame number to a time.
                guard let number = try parseFrame(typed.text) else { return .success("") }
                // A frame past the last picture has no time.
                if number > timeline.count { return .failure(TrimTextError(message: framePastEnd(number, count: timeline.count))) }
                // A start is where the frame begins; an end is where it stops (the frame is included).
                return .success(side == .start ? timeline.exactLabel(of: number - 1) : timeline.exactEndLabel(of: number - 1))
            }
        } catch let error as TrimTextError {
            return .failure(error)
        } catch {
            return .failure(TrimTextError(message: unreadableTime(typed.text)))
        }
    }
}
