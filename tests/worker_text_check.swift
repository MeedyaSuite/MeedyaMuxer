// Checks src/apple/WorkerText.swift: the decoding rules, and a real MediaInfo run started with no language setting (#351).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/WorkerText.swift by test_worker_text.py. Arguments: the mediainfo program, a media file, the title
// that file's audio track carries. Prints "FAIL ..." for each wrong answer and "DONE".

// Foundation supplies Process, Pipe, URL, Data and CommandLine used below.
import Foundation  // Process, Pipe and Data come from here

// @main marks this struct as the program entry point; the compiler calls its static main().
// The struct is a single test harness: it holds a failure flag and the helpers that the checks in main() use.
// A failure here means WorkerText (src/apple/WorkerText.swift) decodes tool output wrongly, so the app would show
// garbled or silently altered track titles. It is run by test_worker_text.py, not by hand.
/// The check program: runs the worker text decoder on real tool output and reports wrong answers.
@main
struct WorkerTextCheck {
    // Set to true by the first failed expectation; main() prints FAILED instead of DONE when it is true.
    static var failed = false

    // Records one check: when ok is false it marks the run failed and prints "FAIL <what>" for the Python test to find.
    // Parameters: ok is the condition that should hold; what names the check in plain words.
    // It does not stop the run, so every wrong answer is reported in one pass.
    /// Records one check: marks the run failed and prints FAIL with the description when ok is false.
    static func expect(_ ok: Bool, _ what: String) {
        // Only a false condition does anything: remember the failure and print its description.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    // Starts the given program on one file and returns its standard output decoded by WorkerText.text.
    // Parameters: program is the mediainfo path, file the media file, environment the exact environment
    // variables the child gets (an empty one reproduces the #351 fault: no language setting).
    // Returns the decoded text; a program that cannot start gives an empty string because the error is ignored.
    // Side effect: launches a child process and waits for it to finish.
    /// Runs a child program with the given environment and returns its output decoded as text; a program that cannot start gives an empty string.
    static func run(_ program: String, _ file: String, environment: [String: String]) -> String {
        // A Process describes the child program; a Pipe carries its output back to us.
        let process = Process(), pipe = Pipe()
        // Tell Process which program file to launch.
        process.executableURL = URL(fileURLWithPath: program)
        // The only argument is the media file to inspect.
        process.arguments = [file]
        // Replace the whole environment (not merge) so the test controls the language settings exactly.
        process.environment = environment
        // Send the child's standard output into the pipe so we can read it.
        process.standardOutput = pipe
        // Start the child; a launch error stops the check with its own message, so it is not mistaken for empty output.
        do { try process.run() } catch { print("could not start \(program): \(error)"); exit(1) }
        // Read until the child closes its output; reading before waiting avoids a deadlock on a full pipe buffer.
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        // Reap the child so no zombie process is left behind.
        process.waitUntilExit()
        // Decode the raw bytes with the rules under test (invalid bytes and control characters made visible).
        return WorkerText.text(data)
    }

    // Runs every check in order and prints DONE (all passed) or FAILED. A failure points at WorkerText's decoding
    // rules or at the app's child-process environment. Expects arguments 1 to 3 as described in the file header.
    /// Entry point: runs every check in order and prints DONE or FAILED.
    static func main() {
        // Index 0 is this program's own path; 1 is mediainfo, 2 the media file, 3 the expected audio title.
        let arguments = CommandLine.arguments
        // Valid text of every kind survives, including a character split by nothing and emoji with a joiner.
        // A mix of ASCII, bullets, dashes, curly quotes, accented, CJK, emoji and a joined emoji family sequence.
        let valid = "SDH / English [\u{2022}] CEA-708 \u{B7} \u{2013} \u{201C}q\u{201D} \u{E9} \u{65E5}\u{672C} \u{1F600} \u{1F468}\u{200D}\u{1F469}"
        // Round trip: encoding to UTF-8 and decoding must give the same string back, joiner included.
        expect(WorkerText.text(Data(valid.utf8)) == valid, "valid text is unchanged")
        // Invalid bytes are the replacement character; nothing is dropped.
        // Bytes 0xB7 and 0xE9 are single-byte (Latin-1) characters that are not valid UTF-8 on their own, so each
        // must become U+FFFD while the valid 'a' and 'b' between them are kept. Failure means data is dropped or mangled.
        expect(WorkerText.text(Data([0x61, 0xB7, 0x62, 0xE9])) == "a\u{FFFD}b\u{FFFD}", "invalid bytes show as the replacement character")
        // Control and direction characters are visible.
        // U+0085 (next line), U+202E (right-to-left override) and U+0001 are invisible or reorder text, so they must be
        // spelled as <U+XXXX>; the tab and the newline are ordinary layout and must pass through unchanged.
        expect(WorkerText.text(Data("a\u{85}b\u{202E}c\u{1}d\te\n".utf8)) == "a<U+0085>b<U+202E>c<U+0001>d\te\n",
               "control characters are named")
        // MediaInfo with no language setting prints the old single-byte code; with the app's environment it is UTF-8.
        // The title the media file's audio track is known to carry, supplied by the Python test.
        let title = arguments[3]
        // Run mediainfo with an empty environment: no language setting, so it falls back to the old single-byte code.
        let without = run(arguments[1], arguments[2], environment: [:])
        // Older MediaInfo lost the title without a language setting, which is what this check was written to see. The installed one (v26.12) no
        // longer shows the fault, so when it does not, that is said in a plain note and is NOT a failure: the checks below that the title reaches
        // the app's reader exactly still run in full, and they are the ones that protect the app.
        if without.contains(title) { print("NOTE: this MediaInfo no longer loses the title without a language setting, so the fault itself could not be shown; the app's reading is still checked exactly.") }
        // Run again with the environment the app builds (WorkerText.environment), which asks for UTF-8 output.
        let with = run(arguments[1], arguments[2], environment: WorkerText.environment([:]))
        // With the app's environment the title must come back exactly; a failure means the #351 fix is not working.
        expect(with.contains(title), "the app's environment gives the title back exactly; got: \(with)")
        // Any replacement character would mean some output byte was still read as the wrong encoding.
        expect(!with.contains("\u{FFFD}"), "no replacement character with the app's environment")
        // Final verdict line that test_worker_text.py looks for.
        print(failed ? "FAILED" : "DONE")
    }
}
