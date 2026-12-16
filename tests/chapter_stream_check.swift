// Checks the window-free parts of streaming a chapter helper's output: lines cut from pieces of any size, progress lines
// batched by the real OutputBatcher, and the one answer (or failure) still read correctly (#294, package S4).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: how the app reads a chapter helper's output stream (#294, package S4). Output arrives in arbitrary byte
// pieces, may be enormous (progress lines in the hundreds of thousands) and must never lose the one answer line or hide the
// helper's own failure sentence. A failure here would show as a garbled progress bar, a hang or memory growth in the chapter
// editor, or a generic error message in place of the helper's reason.
// Built with src/apple/ChapterWorkerStream.swift and src/apple/OutputPump.swift by test_chapter_stream.py. Prints "FAIL ..." for
// each wrong answer and "DONE".

import Foundation

/// @main marks the struct as the program entry point.
@main
struct ChapterStreamCheck {
    // Set to true by the first failed check; main then exits with status 1.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false, and remembers that something failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Only failures print; passing checks are silent.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Runs every check in order, prints DONE or FAILED and exits with status 0 or 1.
    static func main() {
        // Lines arrive in pieces that split lines and even a two-byte character.
        // Lines arrive in pieces that split lines and even a two-byte character.
        // The splitter under test; var because add() changes its held bytes.
        var splitter = ChapterLineSplitter()
        // Three lines, the second containing 'a' with umlaut (two bytes in UTF-8), so one-byte pieces split a character in two.
        let text = "MEEDYA_PROGRESS=0.100\nMEEDYA_STEP={\"step\": \"Zählen\"}\nMEEDYA_CHAPTERS={\"a\": 1}\n"
        // The text as raw UTF-8 bytes.
        let bytes = Array(text.utf8)
        // Will collect every finished line.
        var lines: [String] = []
        // Feed one byte at a time, the worst case for splitting, and keep what comes out.
        for byte in bytes { lines += splitter.add(Data([byte])) }
        // The three lines must come out whole and in order, with the umlaut intact and no line break characters.
        expect(lines == ["MEEDYA_PROGRESS=0.100", "MEEDYA_STEP={\"step\": \"Zählen\"}", "MEEDYA_CHAPTERS={\"a\": 1}"],
               "one byte at a time gives the same lines: \(lines)")
        // Nothing may be left over after the final line break.
        expect(splitter.finish() == nil, "nothing is left over")
        // A second splitter for the unfinished-line case.
        var tail = ChapterLineSplitter()
        // A piece with no line break must be held back, not returned.
        expect(tail.add(Data("no break".utf8)).isEmpty, "an unfinished line is held")
        // finish() must then hand over the held text, for a helper that ended without a final line break.
        expect(tail.finish() == "no break", "and handed over at the end")
        // A third splitter for the over-long case.
        var huge = ChapterLineSplitter()
        // Feed one more byte than the longest allowed line, all the letter 'a' (0x61) and no line break.
        let big = huge.add(Data(repeating: 0x61, count: ChapterLineSplitter.longest + 5))
        // The oversize line must be handed over as one line, so memory cannot grow without limit.
        expect(big.count == 1, "an endless line is cut, not grown without limit")

        // A flood of progress lines is batched, and the answer survives.
        // A flood of progress lines is batched, and the answer survives.
        // The real output batcher (src/apple/OutputPump.swift) that groups progress lines for the window.
        let batcher = OutputBatcher()
        // The reader that picks out the answer or the failure sentence.
        var reader = ChapterReplyReader()
        // How many batches the batcher hands out.
        var delivered = 0
        // 100,000 lines: half progress, half step; swift allows _ in number literals.
        for number in 0..<100_000 {
            // Even numbers give a progress line with a fraction, odd numbers a step line.
            let line = number % 2 == 0 ? "MEEDYA_PROGRESS=\(Double(number) / 100_000)" : "MEEDYA_STEP={\"step\": \"x\"}"
            // Offer the line to the batcher.
            batcher.add(line)
            // And to the reader, as the app does with every line.
            reader.add(line)
            // Every 5,000 lines force a batch out; the clock (now) is the line number, so the test does not depend on real time.
            if number % 5_000 == 0, let batch = batcher.drain(now: Double(number), force: true) {
                // Count each batch delivered.
                delivered += 1
                // Progress and step lines must not be kept as log lines (they would flood the log).
                expect(batch.lines.isEmpty, "progress and step lines are not kept as log lines")
            }
        }
        // 100,000 / 5,000 gives about 20 forced batches; the check allows 11 to 25 to stay stable if the batcher adds an extra batch.
        expect(delivered > 10 && delivered <= 25, "progress comes in a few batches: \(delivered)")
        // The helper finally prints its one answer line.
        reader.add("MEEDYA_CHAPTERS={\"key\": \"abc\"}")
        // After a clean exit (status 0) the answer's JSON bytes must be returned despite the flood before it.
        expect(reader.outcome(status: 0) == .answer(Data("{\"key\": \"abc\"}".utf8)), "the answer is read after a flood")
        // The same lines with a non-zero exit status must be a failure with the generic sentence, never the answer.
        expect(reader.outcome(status: 1) == .failure("The chapter helper stopped without an answer."),
               "a failed run does not return the answer")

        // The helper's own failure sentence wins.
        // The helper's own failure sentence wins.
        // A new reader for the failure scenario.
        var failing = ChapterReplyReader()
        // A progress line, which must be ignored.
        failing.add("MEEDYA_PROGRESS=0.5")
        // A line starting 'Chapters: ' is the helper's failure sentence.
        failing.add("Chapters: The pictures of this file could not be read.")
        // The result must be that sentence without the 'Chapters: ' prefix.
        expect(failing.outcome(status: 1) == .failure("The pictures of this file could not be read."), "failure line")
        // A reader for the stop scenario.
        var stopped = ChapterReplyReader()
        // A line the helper prints when the person stopped it.
        stopped.add("Stopped at your request.")
        // Exit status 130 (the shell's code for an interrupt) must give the stop sentence as the failure.
        expect(stopped.outcome(status: 130) == .failure("Stopped at your request."), "stop line")
        // A reader for the plain-output scenario.
        var plain = ChapterReplyReader()
        // An ordinary line of output.
        plain.add("some noise")
        // An empty line, which must not replace the earlier plain line.
        plain.add("")
        // With exit status 2 and no better line, the last non-empty plain line is the failure message.
        expect(plain.outcome(status: 2) == .failure("some noise"), "last plain line")
        // A reader that has seen nothing.
        let empty = ChapterReplyReader()
        // No output at all gives the generic 'stopped without an answer' sentence.
        expect(empty.outcome(status: 0) == .failure("The chapter helper stopped without an answer."), "nothing printed")

        // Print DONE or FAILED; the calling test looks for FAIL lines and for DONE.
        print(failed ? "FAILED" : "DONE")
        // Exit status 1 when anything failed.
        exit(failed ? 1 : 0)
    }
}
