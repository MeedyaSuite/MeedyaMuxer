// Runs src/apple/AnalysisProgress.swift against a clock the check controls, with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/AnalysisProgress.swift, src/apple/ProgressEstimate.swift and src/apple/SettingsStore.swift by
// test_analysis_speed.py. Prints "FAIL ..." for each wrong answer and "DONE". Nothing is saved.
import Foundation

@main
// Checks the rows, the words and when a time left may be shown.
struct AnalysisProgressCheck {
    // Set by the first wrong answer; decides the exit status.
    static var failed = false

    // Prints "FAIL <what>" for each wrong answer.
    static func expect(_ ok: Bool, _ what: String) {
        // Only a false condition is reported.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// A report as media_analysis.py prints it, decoded the way the app does.
    static func report(_ stage: String, _ state: String, _ fraction: Double?, pass: Int = 1, passes: Int = 1,
                       run: Int = 1, label: String = "Checking the picture…") -> AnalysisStageReport {
        // JSON null when the position is unknown.
        let figure = fraction.map { "\($0)" } ?? "null"
        // The same keys the worker writes.
        let line = """
        {"stage":"\(stage)","state":"\(state)","label":"\(label)","fraction":\(figure),"pass":\(pass),\
        "passes":\(passes),"run":\(run)}
        """
        // A line that cannot be decoded is itself a failure, so crashing is right.
        return try! JSONDecoder().decode(AnalysisStageReport.self, from: Data(line.utf8))
    }

    // Runs every check in order.
    static func main() {
        // The model under test.
        var progress = AnalysisProgress()
        // Nothing is listed before the first report.
        expect(progress.isEmpty, "empty at first")
        // Reports arrive out of listing order on purpose.
        progress.apply(report("picture", "waiting", nil, pass: 0, run: 0), now: 0)
        progress.apply(report("scan", "waiting", nil, pass: 0, run: 0), now: 0)
        // The rows are listed scan first.
        expect(progress.rows == ["Bit rates, timing and Dolby settings: waiting", "Picture check: waiting"],
               "rows in stage order: \(progress.rows)")
        // Waiting stages give no figure.
        expect(progress.secondsLeft(now: 0) == nil, "nothing measured, no figure")

        // The scan finishes; the picture check advances at 1% a second.
        progress.apply(report("scan", "done", nil), now: 1)
        // Eight seconds is less than the estimator needs.
        for second in 1...8 { progress.apply(report("picture", "running", Double(second) / 100), now: Double(second)) }
        // So no figure yet.
        expect(progress.secondsLeft(now: 8) == nil, "too little measured, no figure")
        // Thirty seconds at 1% a second leaves about 70.
        for second in 9...30 { progress.apply(report("picture", "running", Double(second) / 100), now: Double(second)) }
        // -1 stands for no figure, which fails the range check.
        let left = progress.secondsLeft(now: 30) ?? -1
        // A range, because the estimate is smoothed.
        expect(left > 50 && left < 90, "about 70 s left, said \(left)")
        // The ellipsis is dropped before the percentage.
        expect(progress.rows[1] == "Picture check: Checking the picture, 30%", "row: \(progress.rows[1])")
        // Minutes and seconds.
        expect(progress.timeLine(now: 30).hasPrefix("About 1:"), "words: \(progress.timeLine(now: 30))")

        // A stage that is still waiting, or has another pass to come, means no figure.
        var other = progress
        // Loudness has just started and has no estimate.
        other.apply(report("loudness", "running", nil), now: 30)
        expect(other.secondsLeft(now: 30) == nil, "a stage without a figure")
        // Another copy.
        other = progress
        // The first of two passes.
        other.apply(report("picture", "running", 0.31, pass: 1, passes: 2), now: 31)
        expect(other.secondsLeft(now: 31) == nil, "a later pass of unknown speed")
        expect(other.rows[1].hasSuffix("(part 1 of 2)"), "part words: \(other.rows[1])")

        // Starting again in software: the earlier speed is dropped.
        progress.apply(report("picture", "running", nil, run: 2), now: 31)
        expect(progress.secondsLeft(now: 31) == nil, "a repeat is measured afresh")

        // No movement for over a minute: no figure rather than a stale one.
        for second in 32...50 { progress.apply(report("picture", "running", Double(second - 31) / 100, run: 2), now: Double(second)) }
        expect(progress.secondsLeft(now: 50) != nil, "measured again")
        // Long after the last movement.
        expect(progress.secondsLeft(now: 500) == nil, "stalled")

        // A stage that ended with a problem.
        progress.apply(report("picture", "failed", nil, run: 2), now: 51)
        expect(progress.rows[1] == "Picture check: finished with a problem; see the report", "failed words")
        // The one-line form lists both stages.
        expect(progress.summary == "Measuring: Bit rates, timing and Dolby settings done, Picture check failed",
               "summary: \(progress.summary)")

        // The Python test looks for this word and a zero status.
        print("DONE")
        exit(failed ? 1 : 0)
    }
}
