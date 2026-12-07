// Checks the window-free parts of streaming a chapter helper's output: lines cut from pieces of any size, progress lines
// batched by the real OutputBatcher, and the one answer (or failure) still read correctly (#294, package S4).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/ChapterWorkerStream.swift and src/OutputPump.swift by test_chapter_stream.py. Prints "FAIL ..." for
// each wrong answer and "DONE".

import Foundation

@main
struct ChapterStreamCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        // Lines arrive in pieces that split lines and even a two-byte character.
        var splitter = ChapterLineSplitter()
        let text = "MEEDYA_PROGRESS=0.100\nMEEDYA_STEP={\"step\": \"Zählen\"}\nMEEDYA_CHAPTERS={\"a\": 1}\n"
        let bytes = Array(text.utf8)
        var lines: [String] = []
        for byte in bytes { lines += splitter.add(Data([byte])) }
        expect(lines == ["MEEDYA_PROGRESS=0.100", "MEEDYA_STEP={\"step\": \"Zählen\"}", "MEEDYA_CHAPTERS={\"a\": 1}"],
               "one byte at a time gives the same lines: \(lines)")
        expect(splitter.finish() == nil, "nothing is left over")
        var tail = ChapterLineSplitter()
        expect(tail.add(Data("no break".utf8)).isEmpty, "an unfinished line is held")
        expect(tail.finish() == "no break", "and handed over at the end")
        var huge = ChapterLineSplitter()
        let big = huge.add(Data(repeating: 0x61, count: ChapterLineSplitter.longest + 5))
        expect(big.count == 1, "an endless line is cut, not grown without limit")

        // A flood of progress lines is batched, and the answer survives.
        let batcher = OutputBatcher()
        var reader = ChapterReplyReader()
        var delivered = 0
        for number in 0..<100_000 {
            let line = number % 2 == 0 ? "MEEDYA_PROGRESS=\(Double(number) / 100_000)" : "MEEDYA_STEP={\"step\": \"x\"}"
            batcher.add(line)
            reader.add(line)
            if number % 5_000 == 0, let batch = batcher.drain(now: Double(number), force: true) {
                delivered += 1
                expect(batch.lines.isEmpty, "progress and step lines are not kept as log lines")
            }
        }
        expect(delivered > 10 && delivered <= 25, "progress comes in a few batches: \(delivered)")
        reader.add("MEEDYA_CHAPTERS={\"key\": \"abc\"}")
        expect(reader.outcome(status: 0) == .answer(Data("{\"key\": \"abc\"}".utf8)), "the answer is read after a flood")
        expect(reader.outcome(status: 1) == .failure("The chapter helper stopped without an answer."),
               "a failed run does not return the answer")

        // The helper's own failure sentence wins.
        var failing = ChapterReplyReader()
        failing.add("MEEDYA_PROGRESS=0.5")
        failing.add("Chapters: The pictures of this file could not be read.")
        expect(failing.outcome(status: 1) == .failure("The pictures of this file could not be read."), "failure line")
        var stopped = ChapterReplyReader()
        stopped.add("Stopped at your request.")
        expect(stopped.outcome(status: 130) == .failure("Stopped at your request."), "stop line")
        var plain = ChapterReplyReader()
        plain.add("some noise")
        plain.add("")
        expect(plain.outcome(status: 2) == .failure("some noise"), "last plain line")
        let empty = ChapterReplyReader()
        expect(empty.outcome(status: 0) == .failure("The chapter helper stopped without an answer."), "nothing printed")

        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
