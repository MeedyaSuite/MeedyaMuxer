// Checks the plain-words progress line of the Suggest Chapters sheet, with no window (build 84, package P0, D-343).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built with the app files listed in tests/test_b84_suggest_progress.py plus tests/memory_settings.swift, copied under the
// name main.swift so swiftc treats it as the program's top-level code. Prints "FAIL ..." for each wrong answer and "DONE".

// Foundation supplies the string and number types.
import Foundation

// Set by the first wrong answer; decides the exit status.
var failed = false

// Counts a failure and prints "FAIL <what>" for the Python test to find.
func expect(_ ok: Bool, _ what: String) {
    // Print only when the condition is false.
    if !ok { failed = true; print("FAIL \(what)") }
}

// True when the text shows nothing of the program's raw report.
func plain(_ text: String) -> Bool {
    // No braces or brackets, and none of the report's key names.
    !text.contains("{") && !text.contains("[") && !text.contains("\"step\"") && !text.contains("\"inner\"") && !text.contains("\"bytes\"") && !text.contains("\"later\"")
}

// The owner's exact line, as the worker sent it (the "later" list holds one example step).
let ownerLine = "MEEDYA_STEP={\"step\": \"Looking at the pictures\", \"kind\": \"read\", \"inner\": 0.2369, \"bytes\": 12819, \"left\": 9781, \"later\": [{\"kind\": \"read\", \"bytes\": 5000}]}"

// A fresh estimator on a clock the check controls (nothing is saved: the store is nil).
var estimator = ProgressEstimator(now: 0)

// The owner's line: the step name shows, with the percent when a progress line comes with it, and no raw text.
let first = SuggestRules.status(progress: "MEEDYA_PROGRESS=0.240", step: ownerLine, estimator: &estimator, now: 1)
expect(first.line.hasPrefix("Looking at the pictures"), "owner line starts with the step name: \(first.line)")
expect(first.line.contains("24%"), "owner line shows the percent: \(first.line)")
expect(plain(first.line), "owner line shows no raw text: \(first.line)")
expect(first.fraction == 0.24, "the bar gets 0.24")
// The older two-value reader gives the same plain words.
expect(SuggestRules.progress(nil, step: ownerLine).step == "Looking at the pictures", "progress() gives the step name")

// The time left appears, in words, once enough has been measured: a steady climb of 1% every 2 seconds.
var steady = ProgressEstimator(now: 0)
var line = ""
for tick in 1...45 {
    // The worker's two lines for this moment.
    let read = SuggestRules.status(progress: "MEEDYA_PROGRESS=\(Double(tick) / 100)", step: ownerLine, estimator: &steady, now: Double(tick * 2), previous: line)
    line = read.line
}
expect(line.contains(" · 45% · "), "percent shows in the steady line: \(line)")
expect(line.hasSuffix("left") && (line.contains("minute") || line.contains("hours")), "time left is in plain words: \(line)")
expect(plain(line), "the steady line shows no raw text: \(line)")

// The wording of the time left.
expect(SuggestRules.left(120) == "about 2 minutes left", "120 s: \(SuggestRules.left(120))")
expect(SuggestRules.left(45) == "less than a minute left", "45 s")
expect(SuggestRules.left(60) == "about 1 minute left", "60 s")
expect(SuggestRules.left(Double.nan) == "less than a minute left", "not a number is safe")
expect(SuggestRules.left(7200) == "about 2 hours left", "2 hours")

// Damaged JSON, a list, and a cut-off line show "Working…" and never the text.
for damaged in ["MEEDYA_STEP={\"step\": \"Looking at the pic", "MEEDYA_STEP=[1, 2", "MEEDYA_STEP={\"step\": 5}", "MEEDYA_STEP={}"] {
    var fresh = ProgressEstimator(now: 0)
    let read = SuggestRules.status(progress: nil, step: damaged, estimator: &fresh, now: 1)
    expect(read.line == "Working…", "damaged line shows Working…: \(read.line)")
    expect(plain(read.line), "damaged line shows no raw text: \(read.line)")
}

// An empty line says nothing: the earlier words stay.
var quiet = ProgressEstimator(now: 0)
let empty = SuggestRules.status(progress: nil, step: "MEEDYA_STEP=", estimator: &quiet, now: 1, previous: "Reading the sound · 10%")
expect(empty.line == "Reading the sound", "empty line keeps the step words: \(empty.line)")
expect(SuggestRules.progress(nil, step: "MEEDYA_STEP=").step == nil, "empty line gives no step")

// An older worker's plain-words line is shown as it is.
var old = ProgressEstimator(now: 0)
let older = SuggestRules.status(progress: "MEEDYA_PROGRESS=0.5", step: "MEEDYA_STEP=Reading the sound", estimator: &old, now: 1)
expect(older.line.hasPrefix("Reading the sound"), "older plain words stay: \(older.line)")
expect(older.line.contains("50%"), "older line shows its percent: \(older.line)")

// A progress number that is not a number, or not finite, is dropped; one out of range is kept inside 0...1.
expect(SuggestRules.progress("MEEDYA_PROGRESS=abc", step: nil).fraction == nil, "text is not a number")
expect(SuggestRules.progress("MEEDYA_PROGRESS=nan", step: nil).fraction == nil, "nan is dropped")
expect(SuggestRules.progress("MEEDYA_PROGRESS=7", step: nil).fraction == 1, "7 becomes 1")

// The program's exit status says whether every check passed.
print(failed ? "FAILED" : "DONE")
exit(failed ? 1 : 0)
