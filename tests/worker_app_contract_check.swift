// The app's readers fed with the worker's REAL output lines (a fixture file written by tests/test_worker_app_contract.py from a real run).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with JoinChecking.swift, JoinRefusal.swift, RunLogText.swift and their helpers by tests/test_worker_app_contract.py, and run with the
// fixture's path as its only argument. Every expected value in the fixture comes from the worker itself, so a name or format that differs
// between the two fails here. Prints FAILED lines, then DONE.
import Foundation

/// The same shape as the app's entry in TrimPlayer.swift (that file needs the whole window code, so the check declares its own).
struct JoinClip: Identifiable, Hashable {
    let id = UUID()
    let url: URL
}

@main
struct WorkerAppContractCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        guard CommandLine.arguments.count > 1, let data = FileManager.default.contents(atPath: CommandLine.arguments[1]),
              let fixture = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { print("FAILED: no fixture"); exit(1) }
        let token = fixture["token"] as! String

        // (a) The failure line, both forms.
        let expected = fixture["expectedBlockers"] as! [[String: Any]]
        let wantReason = fixture["expectedReason"] as! String
        let wantUseMKV = fixture["expectedUseMKV"] as! Bool
        func sameBlockers(_ got: [JoinBlocker], _ what: String) {
            check(got.count == expected.count, "\(what): \(got.count) blockers, worker sent \(expected.count)")
            for (one, want) in zip(got, expected) {
                check(one.reason == want["reason"] as? String, "\(what): reason")
                check(one.kind == want["kind"] as? String, "\(what): kind")
                check(one.clip == want["clip"] as? Int, "\(what): clip")
                check(one.track == want["track"] as? Int, "\(what): track")
                check(one.fixes.map(\.rawValue) == want["fixes"] as? [String], "\(what): fixes \(one.fixes) vs \(String(describing: want["fixes"]))")
            }
        }
        if case .refused(let refusal) = JoinCheckLines.parse([fixture["checkRefusedLine"] as! String], succeeded: false) {
            check(refusal.reason == wantReason && refusal.useMKV == wantUseMKV, "check refusal: reason and useMKV")
            sameBlockers(refusal.blockers, "check refusal")
            let box = refusal.box(format: "mov")
            check(box.items.count == (expected.count >= 2 ? expected.count : 0), "check refusal: one numbered line for each of several blockers")
            if expected.count >= 2 { check(box.items.allSatisfy { $0.buttons.contains(.useMKV) }, "every hole offers Use MKV") }
            check(refusal.box(format: "mkv").items.allSatisfy { !$0.buttons.contains(.useMKV) }, "no Use MKV when Output is MKV already")
        } else { check(false, "the check's own refusal line is read") }
        if let refusal = JoinRefusalLine.parse(fixture["jobRefusedLine"] as! String, token: token) {
            check(refusal.reason == wantReason && refusal.useMKV == wantUseMKV, "job refusal: reason and useMKV")
            sameBlockers(refusal.blockers, "job refusal")
        } else { check(false, "the job's refusal line (with its token) is read") }
        check(JoinRefusalLine.parse(fixture["jobRefusedLine"] as! String, token: "another") == nil, "another run's token is not accepted")

        // (b) The per-row headings and (c) the sound-hole facts, from a real comparison line.
        let line = fixture["checkLine"] as! String
        if case .check(let found) = JoinCheckLines.parse([line], succeeded: true) {
            let rows = fixture["expectedRows"] as! [[String: Any]]
            check((found.pairing?.rows.count ?? -1) == rows.count && !rows.isEmpty, "pairing rows")
            for (row, want) in zip(found.pairing?.rows ?? [], rows) {
                check(row.outputNumber == want["outputNumber"] as? Int && row.outputCount == want["outputCount"] as? Int, "row numbers")
                check(row.sourceClip == want["sourceClip"] as? Int && row.sourceTrack == want["sourceTrack"] as? Int, "row source")
                check(row.kind == want["kind"] as? String && row.language == want["language"] as? String
                      && row.languageName == want["languageName"] as? String, "row kind and language")
                check(row.isDefault == want["isDefault"] as? Bool && row.isForced == want["isForced"] as? Bool, "row marks")
                check(row.title == want["title"] as? String, "row title")
                check(row.subtitleCount == want["subtitleCount"] as? Int, "row subtitle count")
                check(row.check == want["check"] as? String, "row check sentence")
                check(row.roles == want["roles"] as? [String], "row roles")
                check(zip(row.cells, (want["cells"] as? [[String: Any]]) ?? []).allSatisfy { cell, sent in
                    zip(cell.choices, (sent["choices"] as? [[String: Any]]) ?? []).allSatisfy { $0.roles == $1["roles"] as? [String] } }, "choice roles")
            }
            var answers = JoinAnswers(options: [:])
            answers.rememberSoundHoles(found)
            let sent = answers.options["soundHoleFacts"]
            let want = fixture["expectedSoundHoleFacts"]
            check(sent != nil && want != nil && (sent! as AnyObject).isEqual(want!), "sound-hole facts come back to the worker exactly as it sent them")
        } else { check(false, "the real comparison line is read") }

        // (c) The run summary.
        if let done = RunSummaryLine.parse(fixture["summaryOk"] as! String, token: token) {
            check(done.result == "ok" && done.kind == "join" && done.files.first?.bytes == (fixture["summaryBytes"] as? NSNumber)?.int64Value, "summary: ok line")
        } else { check(false, "the ok summary is read") }
        if let failed = RunSummaryLine.parse(fixture["summaryFailed"] as! String, token: token) {
            check(failed.result == "failed" && failed.reason == fixture["summaryReason"] as? String, "summary: failed line and reason")
        } else { check(false, "the failed summary is read") }
        check(RunSummaryLine.parse(fixture["summaryOk"] as! String, token: "other") == nil, "a summary with another token is not taken")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
