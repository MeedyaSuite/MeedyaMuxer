// The parts of reading a chapter helper's output that need no window: cutting bytes into lines, and telling the
// helper's one answer from its progress and its failure line (#294, package S4).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Foundation supplies Data and String decoding; no UI framework is needed, so tests can compile this file alone.
import Foundation

/// Cuts the bytes a helper prints into lines, whatever size the pieces arrive in. A piece may end half way through a
/// line (or half way through a character), so the unfinished end is held until the next piece or `finish()`.
struct ChapterLineSplitter {
    // Bytes of the line that has not ended yet.
    // Starts empty; it is replaced after each complete line is cut off and cleared by finish().
    private var held = Data()
    // Longest line kept whole; a longer one is cut here so that a helper that never prints a line break cannot grow
    // the app's memory without limit.
    // 4,000,000 bytes is far above any real chapter reply (a JSON list of a few thousand chapters).
    static let longest = 4_000_000

    /// Add the next piece and return every line it completed (without the line break).
    /// - Parameter data: the next bytes read from the helper.
    /// - Returns: the finished lines, decoded as UTF-8 (bad bytes become the replacement character).
    mutating func add(_ data: Data) -> [String] {
        // Join the new bytes onto whatever was left over from the last piece, so a line split across pieces is whole again.
        held.append(data)
        // Collects the lines finished by this piece, in the order they were printed.
        var lines: [String] = []
        // 0x0A is the line feed; `firstIndex(of:)` looks from the start of what is held.
        while let end = held.firstIndex(of: 0x0A) {
            // Decode the bytes before the line feed; String(decoding:) never fails, it substitutes bad bytes.
            lines.append(String(decoding: held[held.startIndex..<end], as: UTF8.self))
            // Keep only what follows the line feed; copying into a new Data restarts the indices at zero (a Data slice keeps its old ones).
            held = Data(held[held.index(after: end)...])
        }
        // An over-long unfinished line is handed over now and what follows starts a new one.
        // Safety valve: more than `longest` bytes with no line feed means something is wrong, so stop holding it.
        if held.count > Self.longest {
            // Hand the oversized text over as one line.
            lines.append(String(decoding: held, as: UTF8.self))
            // Start empty so the next bytes begin a fresh line.
            held = Data()
        }
        // Zero, one or many lines, depending on how much the piece completed.
        return lines
    }

    /// The last, unfinished line when the helper ended without a final line break (nil if nothing is held).
    mutating func finish() -> String? {
        // defer runs after the return value is worked out, so the text is read first and the buffer is cleared after.
        defer { held = Data() }
        // Nothing held (the output ended on a line feed) gives nil; otherwise the leftover text is the last line.
        return held.isEmpty ? nil : String(decoding: held, as: UTF8.self)
    }
}

/// Reads a helper's lines as the chapter commands print them: progress and step lines (for the progress bar) and
/// exactly one `MEEDYA_CHAPTERS=` answer, or one failure line that begins `Chapters: `. It keeps only what it needs to
/// decide the outcome, so a long analysis does not fill the app's memory with log lines.
struct ChapterReplyReader {
    /// The one line that carries an answer.
    static let prefix = "MEEDYA_CHAPTERS=" // the same prefix the helper prints; it must match ChapterWorker.prefix in ChapterEditor.swift
    // The last answer line, the last failure line, the last stop line and the last other non-empty line.
    // The latest line starting with the answer prefix (the whole line, prefix included).
    private var answer: String?
    // The latest line starting with "Chapters: ", the helper's own failure sentence.
    private var failure: String?
    // The latest "Stopped at your request" line, printed when the person pressed Stop.
    private var stop: String?
    // The latest ordinary line, used as a last-resort explanation when nothing better was printed.
    private var other: String?

    /// How a run ended.
    enum Outcome: Equatable {
        /// The JSON that followed `MEEDYA_CHAPTERS=`.
        case answer(Data) // the associated Data is the JSON bytes that followed the prefix
        /// A plain sentence for the person.
        case failure(String) // the associated String is the plain sentence to show
    }

    /// Note one line of the helper's output.
    mutating func add(_ line: String) {
        // Each branch overwrites its slot, so a later line wins over an earlier one of the same kind.
        // The answer line: kept whole so outcome() can strip the prefix later.
        if line.hasPrefix(Self.prefix) { answer = line }
        // The helper's own failure sentence.
        else if line.hasPrefix("Chapters: ") { failure = line }
        // The person pressed Stop; remembered so it can be reported instead of a vague message.
        else if line.hasPrefix("Stopped at your request") { stop = line }
        // Blank lines, other MEEDYA_ protocol lines (progress, steps) and indented trace lines are not explanations, so they are ignored (#581).
        else if !line.isEmpty && !line.hasPrefix("MEEDYA_") && !line.hasPrefix(" ") && !line.hasPrefix("\t") { other = line }
    }

    /// Decide how the run ended, with the same preferences as `ChapterWorker.reply`: a clean exit and an answer line is
    /// the answer; otherwise the helper's own failure sentence, then a stop line, then its last plain line.
    /// - Parameter status: the helper's exit status (0 is success).
    func outcome(status: Int32) -> Outcome {
        // Success needs both a zero exit status and an answer line; the prefix is dropped and the rest is the JSON bytes.
        if status == 0, let line = answer { return .answer(Data(line.dropFirst(Self.prefix.count).utf8)) }
        // The helper explained itself: show that sentence without its "Chapters: " tag.
        if let line = failure { return .failure(String(line.dropFirst("Chapters: ".count))) }
        // Stopped by the person: the stop line is already a plain sentence.
        if let line = stop { return .failure(line) }
        // Last resort: the last plain line, or a fixed sentence if the helper printed nothing useful.
        return .failure(other ?? "The chapter helper stopped without an answer.")
    }
}
