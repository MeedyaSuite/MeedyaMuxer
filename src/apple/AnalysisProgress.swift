// The Properties tab's progress display for "Measure whole file": each stage with its state, and the time left (#525).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: media_analysis.py runs the chosen stages at the same time and prints a MEEDYA_ANALYSIS_STATE line
// whenever one starts, advances or ends. MacRemuxHelperApp.swift decodes each line into an AnalysisStageReport and
// gives it to AnalysisProgress, which keeps one ProgressEstimator for each stage's present pass. A time left is shown
// only when every unfinished stage is in its last pass and has a measured estimate; otherwise none is shown, because
// a wrong figure is worse than none. Time is passed in by the caller so a test can use its own clock.

// Foundation supplies Date and the text types.
import Foundation
// SwiftUI draws the rows.
import SwiftUI

/// One MEEDYA_ANALYSIS_STATE line from media_analysis.py.
struct AnalysisStageReport: Decodable, Equatable {
    /// "scan", "loudness" or "picture".
    let stage: String
    /// "waiting", "running", "done" or "failed".
    let state: String
    /// What is being done, in words.
    let label: String
    /// How far the present pass is, 0 to 1, or nil when it cannot be told.
    let fraction: Double?
    /// Which reading of the file this is, from 1.
    let pass: Int
    /// How many readings the stage expects.
    let passes: Int
    /// Goes up whenever a pass starts, so that speeds measured before are dropped.
    let run: Int
}

/// What is known about the stages of the measurement under way.
struct AnalysisProgress {
    /// The stages in the order they are listed.
    static let order = ["scan", "loudness", "picture"]
    /// The stages' names, as on the tick boxes.
    static let names = ["scan": "Bit rates, timing and Dolby settings", "loudness": "Loudness and peaks",
                        "picture": "Picture check"]

    /// The latest report of each stage.
    private(set) var reports: [String: AnalysisStageReport] = [:]
    /// The speed measurements of each stage's present pass.
    private var estimators: [String: ProgressEstimator] = [:]

    /// True until the first report arrives.
    var isEmpty: Bool { reports.isEmpty }

    /// Takes in one report. `now` is in seconds on the caller's clock.
    mutating func apply(_ report: AnalysisStageReport, now: Double) {
        // A new pass is measured afresh.
        if reports[report.stage]?.run != report.run { estimators[report.stage] = ProgressEstimator(now: now) }
        // The newest report replaces the one before.
        reports[report.stage] = report
        // A report without a position adds no measurement.
        if let fraction = report.fraction { estimators[report.stage]?.progress(fraction, now: now) }
    }

    /// The words about one stage, without its name: "waiting", "done", or what it is doing and how far it is.
    private static func words(_ report: AnalysisStageReport) -> String {
        // The worker sends only the four states handled here.
        switch report.state {
        // A running stage says what it is doing.
        case "running":
            // The label ends with an ellipsis, which would read oddly before the figure.
            var text = report.label.hasSuffix("…") ? String(report.label.dropLast()) : report.label
            // Whole per cent, rounded down so that 100% is never shown before the end.
            if let fraction = report.fraction { text += ", \(Int(fraction * 100))%" }
            // Say which pass this is only when there is more than one.
            if report.passes > 1 && report.pass > 0 { text += " (part \(report.pass) of \(report.passes))" }
            // The finished words.
            return text
        // The report text names what failed.
        case "failed": return "finished with a problem; see the report"
        // "waiting" and "done" read as they are.
        default: return report.state
        }
    }

    /// One line for each stage asked for.
    var rows: [String] {
        // compactMap leaves out the stages with no report.
        Self.order.compactMap { stage in
            // Name, then where it is.
            reports[stage].map { "\(Self.names[stage] ?? stage): \(Self.words($0))" }
        }
    }

    /// A short line for the report's status text: each stage's name and where it is.
    var summary: String {
        // One part for each stage asked for.
        let parts: [String] = Self.order.compactMap { stage in
            // No report: the stage was not asked for.
            guard let report = reports[stage] else { return nil }
            // The stage's name in words.
            let name = Self.names[stage] ?? stage
            // A running stage with a position shows it.
            if report.state == "running", let fraction = report.fraction { return "\(name) \(Int(fraction * 100))%" }
            // Otherwise its state.
            return "\(name) \(report.state)"
        }
        // Before the first report there is nothing to list.
        return parts.isEmpty ? "Starting the whole-file analysis…" : "Measuring: " + parts.joined(separator: ", ")
    }

    /// Seconds left for the whole measurement, or nil when that cannot be said honestly: a stage is waiting, has
    /// further passes to come, or has no measured estimate. The stages run side by side, so it is the longest one.
    func secondsLeft(now: Double) -> Double? {
        // The longest estimate among the unfinished stages.
        var longest = 0.0
        // Finished stages have nothing left to do.
        for (stage, report) in reports where report.state != "done" && report.state != "failed" {
            // Any doubt about one stage withholds the whole figure.
            guard report.state == "running", report.pass == report.passes, let estimator = estimators[stage],
                  case .remaining(let seconds) = estimator.timeLeft(now: now) else { return nil }
            // They finish side by side, so the longest decides.
            longest = max(longest, seconds)
        }
        // Under a second means finished or an estimate that has run out; say nothing either way.
        return longest >= 1 ? longest : nil
    }

    /// The line under the stages.
    func timeLine(now: Double) -> String {
        // Words for the figure, or say plainly that there is none.
        secondsLeft(now: now).map { "About \(ProgressEstimator.duration($0)) left" } ?? "Time left: not known yet"
    }
}

/// The stages and the time left, redrawn each second so that the figure counts down.
struct AnalysisProgressRows: View {
    /// What is known now.
    let progress: AnalysisProgress

    // The spinner beside the rows.
    var body: some View {
        // Redraws once a second even when no new line has arrived.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            // Side by side, aligned at the first line.
            HStack(alignment: .top) {
                // A small spinner shows that work is going on.
                ProgressView().controlSize(.small)
                // One line for each stage, then the time left.
                VStack(alignment: .leading, spacing: 2) {
                    // The rows differ in their stage names, so each is its own identity.
                    ForEach(progress.rows, id: \.self) { Text($0) }
                    // The time comes from the timeline, so the figure counts down.
                    Text(progress.timeLine(now: context.date.timeIntervalSinceReferenceDate))
                }
                // Grey, like the other status text.
                .foregroundStyle(.secondary)
                // The text can be selected and copied.
                .textSelection(.enabled)
            }
        }
    }
}
