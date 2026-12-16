// Checks the Run Log job banner and the bounded log (src/apple/OutputPump.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Built with src/apple/OutputPump.swift by tests/test_job_banner.py. Prints FAIL lines, then DONE; exit status 0 only when nothing failed.
import Foundation

@main
struct JobBannerCheck {
    /// How many checks failed.
    static var failures = 0
    /// Records a failure and prints what failed.
    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failures += 1; print("FAIL: \(what)") }
    }

    static func main() {
        let at = Calendar.current.date(from: DateComponents(year: 2026, month: 12, day: 10, hour: 9, minute: 5, second: 7))!
        // The first job has no blank lines before it; later ones have three.
        let first = JobBanner.start(number: 1, of: 2, name: "a.mkv", kind: "Remux", at: at)
        let second = JobBanner.start(number: 2, of: 2, name: "b.mkv", kind: "IAMF copy", at: at)
        expect(first.hasPrefix(JobBanner.rule + "\n"), "first banner starts with the rule")
        expect(second.hasPrefix("\n\n\n" + JobBanner.rule + "\n"), "later banner starts with three blank lines")
        expect(first.contains("Job 1 of 2: a.mkv  (Remux)  started 09:05:07\n"), "title line: \(first)")
        expect(second.contains("Job 2 of 2: b.mkv  (IAMF copy)  started 09:05:07\n"), "second title line")
        expect(first.hasSuffix(JobBanner.rule + "\n"), "banner ends with the rule")
        // Durations.
        expect(JobBanner.duration(65) == "01:05", "65 s")
        expect(JobBanner.duration(3725) == "1:02:05", "over an hour")
        expect(JobBanner.duration(-4) == "00:00" && JobBanner.duration(.nan) == "00:00", "odd values")
        // Closing line.
        expect(JobBanner.finish(number: 1, of: 3, outcome: .stoppedForReview, seconds: 9, logPath: "/x/remux-1.log")
               == "Job 1 of 3 finished: Stopped for review  (took 00:09)  Worker log: /x/remux-1.log\n", "finish with log")
        expect(JobBanner.finish(number: 3, of: 3, outcome: .failed, seconds: 0, logPath: nil)
               == "Job 3 of 3 finished: Failed  (took 00:00)\n", "finish without log")
        for (outcome, word) in [(JobBanner.Outcome.done, "Done"), (.stopped, "Stopped")] {
            expect(JobBanner.finish(number: 1, of: 1, outcome: outcome, seconds: 1, logPath: nil).contains(": \(word)  ("),
                   "outcome word \(word)")
        }
        // Bounded log: many jobs, the newest kept, every banner that is shown is whole.
        var log = BoundedLog()
        for number in 1...300 {
            log.append(JobBanner.start(number: number, of: 300, name: "file\(number).mkv", kind: "Remux", at: at))
            for line in 0..<12 { log.append("line \(line) of job \(number) ....................\n") }
            log.append(JobBanner.finish(number: number, of: 300, outcome: .done, seconds: 3, logPath: "/l/\(number).log"))
            // After every job, so that many different cut places are tried.
            let lines = log.text.components(separatedBy: "\n")
            var bad = 0
            for (i, l) in lines.enumerated() where l.hasPrefix("Job ") && l.contains("  started ") {
                if i == 0 || i + 1 >= lines.count || lines[i - 1] != JobBanner.rule || lines[i + 1] != JobBanner.rule { bad += 1 }
            }
            expect(bad == 0, "job \(number): a title lost a rule")
        }
        expect(log.text.hasPrefix("(Earlier lines are in the Run Log file.)\n"), "shortened note present")
        expect(log.text.contains("Job 300 of 300: file300.mkv"), "newest job kept")
        expect(!log.text.contains("Job 1 of 300: "), "oldest job dropped")
        // Direct cut cases.
        let cutTitle = "Job 5 of 9: x  (Remux)  started 01:02:03\n" + JobBanner.rule + "\nbody\n"
        expect(JobBanner.withoutPartialBanner(cutTitle) == "body\n", "opening rule gone: title and rule dropped")
        expect(JobBanner.withoutPartialBanner(JobBanner.rule + "\nbody\nmore\n") == "body\nmore\n", "stray closing rule dropped")
        let whole = JobBanner.start(number: 1, of: 1, name: "n", kind: "Remux", at: at) + "body\n"
        expect(JobBanner.withoutPartialBanner(whole) == whole, "whole banner kept")
        let finishLine = "Job 4 of 9 finished: Done  (took 00:01)\n" + JobBanner.rule + "\n"
        expect(JobBanner.withoutPartialBanner(finishLine) == finishLine, "finish line is not a title")
        print(failures == 0 ? "DONE" : "FAILED")
        exit(failures == 0 ? 0 : 1)
    }
}
