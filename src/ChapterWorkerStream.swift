// The parts of reading a chapter helper's output that need no window: cutting bytes into lines, and telling the
// helper's one answer from its progress and its failure line (#294, package S4).
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// Cuts the bytes a helper prints into lines, whatever size the pieces arrive in. A piece may end half way through a
/// line (or half way through a character), so the unfinished end is held until the next piece or `finish()`.
struct ChapterLineSplitter {
    // Bytes of the line that has not ended yet.
    private var held = Data()
    // Longest line kept whole; a longer one is cut here so that a helper that never prints a line break cannot grow
    // the app's memory without limit.
    static let longest = 4_000_000

    /// Add the next piece and return every line it completed (without the line break).
    /// - Parameter data: the next bytes read from the helper.
    /// - Returns: the finished lines, decoded as UTF-8 (bad bytes become the replacement character).
    mutating func add(_ data: Data) -> [String] {
        held.append(data)
        var lines: [String] = []
        // 0x0A is the line feed; `firstIndex(of:)` looks from the start of what is held.
        while let end = held.firstIndex(of: 0x0A) {
            lines.append(String(decoding: held[held.startIndex..<end], as: UTF8.self))
            held = Data(held[held.index(after: end)...])
        }
        // An over-long unfinished line is handed over now and what follows starts a new one.
        if held.count > Self.longest {
            lines.append(String(decoding: held, as: UTF8.self))
            held = Data()
        }
        return lines
    }

    /// The last, unfinished line when the helper ended without a final line break (nil if nothing is held).
    mutating func finish() -> String? {
        defer { held = Data() }
        return held.isEmpty ? nil : String(decoding: held, as: UTF8.self)
    }
}

/// Reads a helper's lines as the chapter commands print them: progress and step lines (for the progress bar) and
/// exactly one `MEEDYA_CHAPTERS=` answer, or one failure line that begins `Chapters: `. It keeps only what it needs to
/// decide the outcome, so a long analysis does not fill the app's memory with log lines.
struct ChapterReplyReader {
    /// The one line that carries an answer.
    static let prefix = "MEEDYA_CHAPTERS="
    // The last answer line, the last failure line, the last stop line and the last other non-empty line.
    private var answer: String?
    private var failure: String?
    private var stop: String?
    private var other: String?

    /// How a run ended.
    enum Outcome: Equatable {
        /// The JSON that followed `MEEDYA_CHAPTERS=`.
        case answer(Data)
        /// A plain sentence for the person.
        case failure(String)
    }

    /// Note one line of the helper's output.
    mutating func add(_ line: String) {
        if line.hasPrefix(Self.prefix) { answer = line }
        else if line.hasPrefix("Chapters: ") { failure = line }
        else if line.hasPrefix("Stopped at your request") { stop = line }
        else if !line.isEmpty && !line.hasPrefix("MEEDYA_") { other = line }
    }

    /// Decide how the run ended, with the same preferences as `ChapterWorker.reply`: a clean exit and an answer line is
    /// the answer; otherwise the helper's own failure sentence, then a stop line, then its last plain line.
    /// - Parameter status: the helper's exit status (0 is success).
    func outcome(status: Int32) -> Outcome {
        if status == 0, let line = answer { return .answer(Data(line.dropFirst(Self.prefix.count).utf8)) }
        if let line = failure { return .failure(String(line.dropFirst("Chapters: ".count))) }
        if let line = stop { return .failure(line) }
        return .failure(other ?? "The chapter helper stopped without an answer.")
    }
}
