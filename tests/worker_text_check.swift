// Checks src/WorkerText.swift: the decoding rules, and a real MediaInfo run started with no language setting (#351).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/WorkerText.swift by test_worker_text.py. Arguments: the mediainfo program, a media file, the title
// that file's audio track carries. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

@main
struct WorkerTextCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func run(_ program: String, _ file: String, environment: [String: String]) -> String {
        let process = Process(), pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: program)
        process.arguments = [file]
        process.environment = environment
        process.standardOutput = pipe
        try? process.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return WorkerText.text(data)
    }

    static func main() {
        let arguments = CommandLine.arguments
        // Valid text of every kind survives, including a character split by nothing and emoji with a joiner.
        let valid = "SDH / English [\u{2022}] CEA-708 \u{B7} \u{2013} \u{201C}q\u{201D} \u{E9} \u{65E5}\u{672C} \u{1F600} \u{1F468}\u{200D}\u{1F469}"
        expect(WorkerText.text(Data(valid.utf8)) == valid.replacingOccurrences(of: "\u{200D}", with: "\u{200D}"),
               "valid text is unchanged")
        // Invalid bytes are the replacement character; nothing is dropped.
        expect(WorkerText.text(Data([0x61, 0xB7, 0x62, 0xE9])) == "a\u{FFFD}b\u{FFFD}", "invalid bytes show as the replacement character")
        // Control and direction characters are visible.
        expect(WorkerText.text(Data("a\u{85}b\u{202E}c\u{1}d\te\n".utf8)) == "a<U+0085>b<U+202E>c<U+0001>d\te\n",
               "control characters are named")
        // MediaInfo with no language setting prints the old single-byte code; with the app's environment it is UTF-8.
        let title = arguments[3]
        let without = run(arguments[1], arguments[2], environment: [:])
        expect(!without.contains(title), "the fault is real: no language setting loses the title")
        let with = run(arguments[1], arguments[2], environment: WorkerText.environment([:]))
        expect(with.contains(title), "the app's environment gives the title back exactly; got: \(with)")
        expect(!with.contains("\u{FFFD}"), "no replacement character with the app's environment")
        print(failed ? "FAILED" : "DONE")
    }
}
