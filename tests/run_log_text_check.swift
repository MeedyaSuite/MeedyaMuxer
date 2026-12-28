// Fixed cases for the words the app writes in the Run Log (src/apple/RunLogText.swift): header, summary, "~", lines shown once, Copy for Support.
// Copyright © 2026 MWBM Partners. All rights reserved.
// Built with RunLogText.swift and OutputPump.swift by tests/test_run_log_text.py. Prints FAILED lines, then DONE; no window.
import Foundation

@main
struct RunLogTextCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        let utc = TimeZone(identifier: "UTC")!
        let moment = Date(timeIntervalSince1970: 1_798_384_841) // 27 Dec 2026 15:20:41 UTC
        var facts = RunLogText.Facts(version: "v0.38.0 · build 109 (built 20261226-090805)", isPlus: false, macOS: "27.3", chip: "Apple M3 Pro", date: moment)

        // Header: version and build, the date, macOS and the chip; Plus only when it is the Plus copy; nothing about the computer or user.
        let normal = RunLogText.header(facts, timeZone: utc)
        check(normal.hasPrefix("MeedyaMuxer v0.38.0 · build 109 (built 20261226-090805)\n"), "first line names the app, version and build: \(normal)")
        check(!normal.contains("Plus"), "the normal app is not called Plus")
        check(normal.contains("27 Dec 2026, 15:20:41 · macOS 27.3 · Apple M3 Pro\n"), "second line has the date, macOS and the chip: \(normal)")
        check(normal.hasSuffix("\n\n"), "a blank line ends the header")
        facts.isPlus = true
        check(RunLogText.header(facts, timeZone: utc).hasPrefix("MeedyaMuxer v0.38.0 · build 109 (built 20261226-090805) · Plus copy\n"), "the Plus copy says so")
        facts.chip = ""
        check(!RunLogText.header(facts, timeZone: utc).contains("· \n") && !RunLogText.header(facts, timeZone: utc).hasSuffix(" · \n\n"), "no empty chip word")
        check(RunLogText.isWorkerVersionLine("MeedyaMuxer v0.38.0 · build 109") && RunLogText.isWorkerVersionLine("MeedyaMuxer (version unknown)"), "the worker's version line is known")
        check(!RunLogText.isWorkerVersionLine("MeedyaMuxer could not read it"), "another line starting with the name stays")

        // The home folder becomes "~", but only as a whole folder name.
        let home = "/Users/lance"
        check(RunLogText.tilde("Run log: /Users/lance/Library/Logs/x.log", home: home) == "Run log: ~/Library/Logs/x.log", "home before a slash")
        check(RunLogText.tilde("in /Users/lancelot/x and /Users/lance", home: home) == "in /Users/lancelot/x and ~", "another user's folder is kept; the end of text counts")
        check(RunLogText.tilde("nothing here", home: home) == "nothing here", "no home, no change")
        check(RunLogText.tilde("/Volumes/Backup/Users/lance/x.mkv", home: home) == "/Volumes/Backup/Users/lance/x.mkv", "a folder that only ends in the home path is kept")
        check(RunLogText.tilde("/Users/lance.manasse/x.mkv", home: home) == "/Users/lance.manasse/x.mkv", "a name that continues after a dot is kept")
        check(RunLogText.tilde("saved to /Users/lance. Done", home: home) == "saved to ~. Done" && RunLogText.tilde("\"/Users/lance/x\"", home: home) == "\"~/x\"", "a sentence dot and a quote still count")
        check(RunLogText.tilde("/Users/lance/a /Users/lance/b", home: home) == "~/a ~/b", "every place")
        check(RunLogText.tilde("anything", home: "/") == "anything" && RunLogText.tilde("anything", home: "") == "anything", "a bare root is never replaced")

        // What is kept when text is added: the header before the first text, "~" in what is added, the earlier text left alone.
        let hdr = "MeedyaMuxer v1\nstamp\n\n"
        check(RunLogText.tidied(old: "", new: "hello\n", header: hdr, home: home) == hdr + "hello\n", "an empty log gets the header first")
        check(RunLogText.tidied(old: hdr + "a\n", new: hdr + "a\nb /Users/lance/x\n", header: hdr, home: home) == hdr + "a\nb ~/x\n", "added text is tidied")
        check(RunLogText.tidied(old: hdr + "a\n", new: hdr + "a\nb\n", header: hdr, home: home) == nil, "nothing to change gives nil")
        check(RunLogText.tidied(old: "abc", new: "", header: hdr, home: home) == nil, "a clear is left as it is")
        check(RunLogText.tidied(old: "", new: hdr + "x\n", header: hdr, home: home) == nil, "a header already there is not doubled")

        // Lines shown once in one join attempt.
        var repeats = RunLogText.Repeats()
        repeats.startAttempt()
        repeats.startRun()
        check(repeats.shows("1. TB1_t02.mkv"), "first run shows the clip list")
        check(repeats.shows("1. TB1_t02.mkv"), "a repeat inside one run is real and stays")
        check(repeats.shows("") && repeats.shows("   "), "blank lines stay")
        repeats.startRun()
        check(!repeats.shows("1. TB1_t02.mkv"), "the second run does not show it again")
        check(repeats.shows("2. UB2_t04.mkv"), "a new line shows")
        check(repeats.shows("    File \"x.py\", line 3") && repeats.shows("    File \"x.py\", line 3"), "the trace is never dropped")
        check(repeats.shows("Joining failed: gap") , "a failure line first time")
        repeats.startRun()
        check(repeats.shows("Joining failed: gap"), "a failure line is shown every time")
        repeats.startRun()
        check(!repeats.shows("2. UB2_t04.mkv"), "a line of the second run is earlier by the fourth")
        repeats.startAttempt()
        repeats.startRun()
        check(repeats.shows("1. TB1_t02.mkv"), "a new attempt (a real second job) keeps the same line")

        // Time and size words.
        check(RunLogText.words(forSeconds: 6) == "6 seconds" && RunLogText.words(forSeconds: 1) == "1 second", "seconds")
        check(RunLogText.words(forSeconds: 124) == "2 minutes 4 seconds" && RunLogText.words(forSeconds: 120) == "2 minutes", "minutes")
        check(RunLogText.words(forSeconds: 3720) == "1 hour 2 minutes", "hours")
        check(RunLogText.words(forSeconds: -3) == "0 seconds" && RunLogText.words(forSeconds: .nan) == "0 seconds", "odd times")
        check(RunLogText.words(forBytes: 1_234_000_000) == "1.2 GB" && RunLogText.words(forBytes: 5_000_000) == "5.0 MB", "sizes")

        // The summary of a failed join: result, why, next, warnings, support.
        let failed = RunLogText.summary(.init(outcome: .failed, seconds: 6, reason: "UB2_t103.mkv, track 2 (English DTS) has a gap of 0.038 seconds at 11:08.",
                                              next: RunLogText.nextUseMKV, warnings: ["picture shape of TB1_t02.mkv"]))
        check(failed.contains("Result:    Failed after 6 seconds.\n"), "failed result: \(failed)")
        check(failed.contains("Why:       UB2_t103.mkv, track 2"), "the reason")
        check(failed.contains("Next:      Choose MKV and join again."), "the next step")
        check(failed.contains("Warnings:  1 (picture shape of TB1_t02.mkv)"), "warnings counted")
        check(failed.contains("Support:   Copy for Support puts this job's log on the clipboard."), "support line on a failure")
        check(failed.hasPrefix("\n"), "a blank line stands the summary apart")
        let done = RunLogText.summary(.init(outcome: .done, seconds: 124, savedName: "Film.mkv", savedBytes: 1_234_000_000))
        check(done.contains("Result:  Done in 2 minutes 4 seconds.\n") && done.contains("Saved:   Film.mkv (1.2 GB)\n"), "done result and saved file: \(done)")
        check(!done.contains("Support:") && !done.contains("Why:"), "no support or reason on a success")
        let held = RunLogText.summary(.init(outcome: .stoppedForReview, seconds: 3))
        check(held.contains("Nothing was saved."), "stopped for review says nothing was saved")

        // Copy for Support: the header and the newest job only, with "~".
        let rule = JobBanner.rule
        let log = hdr + "\(rule)\nJob 1 of 2: a.mkv  (Remux)  started 09:00:00\n\(rule)\nold line\n\n\n\n\(rule)\nJob 2 of 2: b.mkv  (Join)  started 09:05:00\n\(rule)\nRun log: /Users/lance/Library/Logs/x.log\nFailed\n"
        let support = RunLogText.supportText(transcript: log, home: home, bannerRule: rule, titleStart: JobBanner.titleStart)
        check(support.hasPrefix("MeedyaMuxer v1\nstamp\n\n"), "support text keeps the header")
        check(support.contains("Job 2 of 2: b.mkv") && !support.contains("old line") && !support.contains("a.mkv"), "only the newest job")
        check(support.contains("Run log: ~/Library/Logs/x.log") && !support.contains("/Users/lance"), "the home folder is hidden")
        let noBanner = RunLogText.supportText(transcript: hdr + "Checked\n", home: home, bannerRule: rule, titleStart: JobBanner.titleStart)
        check(noBanner == hdr + "Checked\n", "a log with no banner is copied whole")
        check(RunLogText.supportText(transcript: "", home: home, bannerRule: rule, titleStart: JobBanner.titleStart) == "", "an empty log copies nothing")

        // #733: with times shown, the newest job is still found; a trimmed log still gets its header.
        let t1 = "09:00:00  ", t2 = "09:05:00  "
        let timedLog = hdr + t1 + rule + "\n" + t1 + "Job 1 of 2: a.mkv\n" + t1 + rule + "\n" + t1 + "old line\n" + t2 + rule + "\n" + t2 + "Job 2 of 2: b.mkv\n" + t2 + rule + "\n" + t2 + "Failed\n"
        let timedSupport = RunLogText.supportText(transcript: timedLog, home: home, bannerRule: rule, titleStart: JobBanner.titleStart)
        check(timedSupport.contains("Job 2 of 2: b.mkv") && !timedSupport.contains("old line") && !timedSupport.contains("a.mkv"), "timed log: only the newest job")
        check(timedSupport.hasPrefix("MeedyaMuxer v1\nstamp\n\n" + t2 + rule), "timed log: header, then the newest job from its rule")
        let trimmed = t2 + rule + "\n" + t2 + "Job 2 of 2: b.mkv\n" + t2 + rule + "\nlate\n"
        let kept = RunLogText.supportText(transcript: trimmed, home: home, bannerRule: rule, titleStart: JobBanner.titleStart, header: hdr)
        check(kept.hasPrefix(hdr + t2 + rule) && kept.contains("late"), "a trimmed log gets the kept header")
        check(RunLogText.supportText(transcript: "", home: home, bannerRule: rule, titleStart: JobBanner.titleStart, header: hdr) == "", "empty log with a kept header copies nothing")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
