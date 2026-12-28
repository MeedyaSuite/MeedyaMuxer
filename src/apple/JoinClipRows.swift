// What each Joining clip row says about its playing time, and the lines under the list (D-536, #699).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure part of the clip row wiring. The engine's `--clip-facts` answer goes in as JSON, the typed Start and End boxes go in as
// text, and plain sentences come out. Nothing here starts a program or draws a window: tests/join_clip_rows_check.swift runs every case with
// no window (built by tests/test_join_clip_rows.py). The arithmetic itself is in ClipLengths.swift, the typed-text reading in TrimText.swift.

import Foundation

/// What is known about one clip's length: still being read, read, or not readable.
enum ClipFactsState: Equatable {
    /// The engine has not answered yet.
    case reading
    /// The engine read the file's header.
    case known(ClipFacts)
    /// The engine could not read the file; the string is its reason (kept for the Run Log, not shown on the row).
    case unreadable(String)
}

/// One entry of the engine's `--clip-facts` list: `{path, durationSeconds, frameRate, frameRateText}` or `{path, error}`.
private struct ClipFactsEntry: Decodable {
    /// The file the entry is about, exactly as the app passed it.
    let path: String
    /// The clip's length in seconds, or nil when the file did not say.
    let durationSeconds: Double?
    /// The average pictures per second, or nil.
    let frameRate: Double?
    /// The engine's reason when the file could not be read.
    let error: String?
}

/// The rules for the length text on the Joining rows.
enum JoinClipRows {
    /// Reads the engine's `--clip-facts` output.
    /// - Parameter output: everything the engine printed (one JSON list; other lines are ignored).
    /// - Returns: the state of each file by its path text; empty when the output holds no list.
    static func decode(_ output: Data) -> [String: ClipFactsState] {
        // The engine prints one JSON line; take the first line that begins a list so a stray warning cannot spoil the answer.
        let text = String(decoding: output, as: UTF8.self)
        guard let line = text.split(whereSeparator: \.isNewline).first(where: { $0.hasPrefix("[") }),
              let entries = try? JSONDecoder().decode([ClipFactsEntry].self, from: Data(line.utf8)) else { return [:] }
        // Each entry is either an error or facts; an entry with neither a length nor a rate is still "known" (the length is unknown).
        var states: [String: ClipFactsState] = [:]
        for entry in entries {
            if let error = entry.error { states[entry.path] = .unreadable(error) }
            else { states[entry.path] = .known(ClipFacts(durationSeconds: entry.durationSeconds, frameRate: entry.frameRate)) }
        }
        return states
    }

    /// The seconds a typed Start and End keep of a clip, for display only.
    /// - Parameters:
    ///   - facts: the clip's facts.
    ///   - start: the Start box text.
    ///   - end: the End box text.
    ///   - unit: whether the boxes hold times or frame numbers.
    /// - Returns: the kept seconds, or nil when both boxes are blank, a box cannot be read (the box shows its own sentence), or the
    ///   kept amount cannot be worked out.
    static func kept(facts: ClipFacts, start: String, end: String, unit: TrimUnit) -> Double? {
        // Nothing typed: the whole clip is used, so there is nothing to show beyond the length.
        if start.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && end.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return nil }
        // Each box is read on its own: blank is fine (no start is the beginning), unreadable gives no figure at all.
        do {
            switch unit {
            case .time:
                return ClipLengths.keptSeconds(facts: facts, start: try TrimText.parseTime(start), end: try TrimText.parseTime(end))
            case .frames:
                return ClipLengths.keptSeconds(facts: facts, startFrame: try TrimText.parseFrame(start), endFrame: try TrimText.parseFrame(end))
            }
        } catch {
            return nil
        }
    }

    /// The start and end of a typed range in seconds, for display only (the shaded band and the join preview; never used to cut).
    /// A frame number is turned into time with the clip's AVERAGE frame rate, so a preview built from it is approximate, as the preview says.
    /// - Returns: nil when a box cannot be read, or when frames are typed and the frame rate is unknown; otherwise the start and end, each nil when blank.
    static func keptTimes(facts: ClipFacts, start: String, end: String, unit: TrimUnit) -> (start: Double?, end: Double?)? {
        do {
            switch unit {
            case .time:
                return (try TrimText.parseTime(start), try TrimText.parseTime(end))
            case .frames:
                let first = try TrimText.parseFrame(start), last = try TrimText.parseFrame(end)
                // Nothing typed needs no rate; a typed frame without one cannot be placed in time.
                if first == nil && last == nil { return (nil, nil) }
                guard let rate = facts.frameRate, rate > 0 else { return nil }
                // Frame 1 is the very start; the end frame is included, so it ends at n / rate.
                return (first.map { Double($0 - 1) / rate }, last.map { Double($0) / rate })
            }
        } catch {
            return nil
        }
    }

    /// The shaded band for a clip row, or nil while the length is unknown or a box cannot be read (the box shows its own sentence).
    /// Only a clip with a typed trim gets one: a whole clip needs no shading.
    static func band(state: ClipFactsState, start: String, end: String, unit: TrimUnit) -> KeptBand? {
        guard case .known(let facts) = state, let length = facts.durationSeconds,
              !(start.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && end.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty),
              let times = keptTimes(facts: facts, start: start, end: end, unit: unit),
              let band = KeptPart.band(length: length, start: times.start, end: times.end), !band.isWhole else { return nil }
        return band
    }

    /// A clip as the join preview needs it, or nil when its length is not known.
    static func previewClip(state: ClipFactsState, start: String, end: String, unit: TrimUnit) -> PreviewClip? {
        guard case .known(let facts) = state, let length = facts.durationSeconds, length > 0 else { return nil }
        // An unreadable box means the whole clip is previewed (the join itself would refuse it, and says so).
        let times = keptTimes(facts: facts, start: start, end: end, unit: unit) ?? (nil, nil)
        return PreviewClip(length: length, keptStart: times.start, keptEnd: times.end)
    }

    /// The notes to show under a clip's Start and End boxes once the person has left them (D-540).
    /// The length is used for "past the end of the clip" when the engine gave one; frame numbers are not checked against the end here,
    /// because the exact number of pictures is not known until the clip's picture table is read (the join check still says).
    static func notes(state: ClipFactsState, start: String, end: String, unit: TrimUnit) -> TrimNotes {
        var length: Double?
        if case .known(let facts) = state { length = facts.durationSeconds }
        return TrimText.check(start: start, end: end, unit: unit, lengthSeconds: length, frameCount: nil)
    }

    /// One plain line for a note under a box: "Start: ...", or nil when there is nothing to say.
    static func noteLine(_ note: String?, box: String) -> String? { note.map { "\(box): \($0)" } }

    /// The words under a clip's name for its playing time.
    /// - Returns: "42:10", "42:10, using 41:55", "length unknown", or "reading the length…" while the engine has not answered.
    static func rowText(state: ClipFactsState, start: String, end: String, unit: TrimUnit) -> String {
        switch state {
        case .reading: return "reading the length…"
        case .unreadable: return "length unknown"
        case .known(let facts):
            return ClipLengths.rowText(facts: facts, kept: kept(facts: facts, start: start, end: end, unit: unit))
        }
    }

    /// The line under the list with the total playing time.
    /// - Parameter rows: for each clip in order its state and typed Start and End.
    /// - Returns: the total sentence, or nil for an empty list or while any clip is still being read (a total of half the clips would mislead).
    static func totalLine(rows: [(state: ClipFactsState, start: String, end: String)], unit: TrimUnit) -> String? {
        // Wait until every clip has an answer.
        if rows.contains(where: { $0.state == .reading }) { return nil }
        // Each clip's contribution: the kept part when a trim is typed, otherwise the whole clip; nil when unknown.
        let contributions: [Double?] = rows.map { row in
            guard case .known(let facts) = row.state else { return nil }
            return ClipLengths.contribution(facts: facts, kept: kept(facts: facts, start: row.start, end: row.end, unit: unit))
        }
        return ClipLengths.totalText(contributions: contributions)
    }

    /// The plain line about clips whose length could not be read, or nil when every clip was read.
    /// - Parameter unreadable: how many clips the engine could not read.
    static func unreadableLine(count unreadable: Int) -> String? {
        switch unreadable {
        case 0: return nil
        case 1: return "The length of 1 clip could not be read, so the total leaves it out. The join check will say if it can be joined."
        default: return "The length of \(unreadable) clips could not be read, so the total leaves them out. The join check will say if they can be joined."
        }
    }

    /// How many of the clips could not be read.
    static func unreadableCount(_ states: [ClipFactsState]) -> Int {
        states.filter { if case .unreadable = $0 { return true } else { return false } }.count
    }
}
