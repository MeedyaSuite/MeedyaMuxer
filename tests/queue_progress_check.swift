// Checks the pure queue progress rules (src/apple/QueueProgress.swift) with no window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/QueueProgress.swift by tests/test_queue_progress.py; prints FAIL lines and exits non-zero on any failure.

// Protects the overall progress bar of the job queue: how finished, running and waiting jobs are weighted, how a bad
// running fraction is cleaned, and the "3 of 7" and state wording. A failure means the queue bar or its label would be wrong.
import Foundation // exit()

/// The check program: one @main entry that runs every case.
@main
struct QueueProgressCheck {
    /// How many checks failed.
    // Count of failed checks; the program exits non-zero when it is above zero.
    static var failures = 0

    /// Records a failure and prints what failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Count the failure and print what failed, only when the condition is false.
        if !ok { failures += 1; print("FAIL: \(what)") }
    }

    /// True when two numbers are the same to a small tolerance.
    static func near(_ a: Double, _ b: Double) -> Bool { abs(a - b) < 1e-9 }

    /// Runs every case: weighted fractions (equal and size-based), clamping of a bad running value, the "N of M" label and the state words.
    static func main() {
        // Short name for the maths type under test.
        typealias M = QueueProgressMath
        // Nothing in the queue means no progress.
        expect(M.fraction(finished: [], running: nil, runningFraction: 0, waiting: []) == 0, "no jobs gives 0")
        // Equal weights: no sizes known (zeros), 1 finished + running at half + 2 waiting = 1.5 / 4.
        expect(near(M.fraction(finished: [0], running: 0, runningFraction: 0.5, waiting: [0, 0]), 0.375), "equal weights")
        // One unknown size makes every job count the same.
        expect(near(M.fraction(finished: [100], running: 100, runningFraction: 0, waiting: [0]), 1.0 / 3), "a missing size means equal weights")
        // Sizes: finished 100, running 300 at 50%, waiting 100 gives (100 + 150) / 500.
        expect(near(M.fraction(finished: [100], running: 300, runningFraction: 0.5, waiting: [100]), 0.5), "weighted by size")
        // The running fraction is clamped and a bad one counts as zero.
        expect(near(M.fraction(finished: [], running: 10, runningFraction: 7, waiting: []), 1), "clamped above")
        // A running fraction below zero is clamped to zero.
        expect(near(M.fraction(finished: [], running: 10, runningFraction: -1, waiting: [10]), 0), "clamped below")
        // Not-a-number counts as zero.
        expect(near(M.fraction(finished: [], running: 10, runningFraction: .nan, waiting: []), 0), "nan counts as zero")
        // All finished, none running or waiting: complete.
        expect(near(M.fraction(finished: [5, 5], running: nil, runningFraction: 0, waiting: []), 1), "all finished is 1")
        // Waiting only: nothing done yet.
        expect(near(M.fraction(finished: [], running: nil, runningFraction: 0.9, waiting: [5, 5]), 0), "waiting only is 0")
        // position gives the "N of M" label: finished + running + waiting jobs in total.
        expect(M.position(finished: 0, waiting: 0) == "1 of 1", "single job")
        // Two finished, one running and four waiting: the running job is the third of seven.
        expect(M.position(finished: 2, waiting: 4) == "3 of 7", "third of seven")
        // The state names shown to the user, in display order.
        expect(QueueJobState.allCases.map(\.label) == ["Waiting", "Processing…", "Done", "Failed", "Stopped"], "state words")
        // The failure sentence: the error-type word goes, the plain reason stays.
        expect(FailureReason.sentence(fromLine: "Remux failed: OSError: No space left on device")
               == "Failed. No space left on device.", "type word removed and full stop added")
        // A dotted type name such as subprocess.CalledProcessError is removed too.
        expect(FailureReason.sentence(fromLine: "Join failed: subprocess.CalledProcessError: the tool stopped")
               == "Failed. The tool stopped.", "dotted type word removed, capital added")
        // No line, or no reason, gives the old text.
        expect(FailureReason.sentence(fromLine: nil) == FailureReason.fallback, "no line gives the old text")
        expect(FailureReason.sentence(fromLine: "Remux failed: ValueError: ") == FailureReason.fallback, "empty reason gives the old text")
        expect(FailureReason.sentence(fromLine: "nothing useful here") == FailureReason.fallback, "a line without the marker gives the old text")
        // A reason without a type word is kept whole, and a closing pointer to the log is dropped.
        expect(FailureReason.sentence(fromLine: "Catalog lookup failed: the server did not answer. See the saved run log.")
               == "Failed. The server did not answer.", "closing log pointer dropped")
        // A very long reason is cut.
        expect(FailureReason.sentence(fromLine: "Remux failed: " + String(repeating: "x", count: 500)).count <= 200 + 11,
               "a long reason is cut")
        // Only the worker's final failure line counts (#560 item 6): a catalog warning and a side check are not the reason.
        expect(FailureReason.isFinalFailureLine("Remux failed: OSError: No space left on device"), "the final line counts")
        expect(!FailureReason.isFinalFailureLine("TMDB catalog lookup failed: HTTPError HTTP 404. See the saved run log."), "a catalog warning does not count")
        expect(!FailureReason.isFinalFailureLine("Our cover check failed: the picture was small"), "a side check without an error type does not count")
        expect(!FailureReason.isFinalFailureLine("Catalog lookup failed: ConnectionError: offline"), "a catalog lookup line is never the reason")
        expect(!FailureReason.isFinalFailureLine("Saving the tags"), "an ordinary line does not count")
        // The technical trace after the plain line is indented and never the reason (D-416).
        expect(!FailureReason.isFinalFailureLine("    RuntimeError: Join failed: ValueError: inner detail"), "an indented trace line does not count")
        expect(!FailureReason.isFinalFailureLine("\tFile \"x.py\", line 3, in f"), "a tab-indented trace line does not count")
        // Error-type words always give a plain sentence (#560 item 7).
        expect(FailureReason.sentence(fromLine: "Remux failed: PictureRefused: the cover is too large")
               == "Failed. The cover is too large.", "an unusual type word is removed")
        expect(FailureReason.sentence(fromLine: "Remux failed: PictureRefused:") == "Failed. Picture refused.", "a bare type word becomes words")
        expect(FailureReason.sentence(fromLine: "Remux failed: KeyError: 'streams'")
               == "Failed. The helper hit an unexpected problem. See the Run Log.", "a KeyError is not shown as a quote")
        expect(FailureReason.sentence(fromLine: "Remux failed: Note: the disk is full") == "Failed. Note: the disk is full.", "an ordinary word before a colon stays")
        expect(FailureReason.sentence(fromLine: "The job failed: The helper program was ended before it finished.")
               == "Failed. The helper program was ended before it finished.", "the killed-job sentence is plain")
        // The shelf keeps a failed job for its row, gives it back unchanged, and lets it go.
        var shelf = FailedJobShelf<[String]>()
        let row = UUID()
        let job = ["--answer", "agreed"]
        expect(!shelf.canPutBack(row: row), "nothing kept at first")
        shelf.keep(job, forRow: row)
        expect(shelf.canPutBack(row: row) && shelf.job(forRow: row) == job, "the failed job comes back as it was")
        expect(!shelf.canPutBack(row: UUID()), "another row has no job")
        shelf.release(row: row)
        expect(!shelf.canPutBack(row: row), "released after put back")
        shelf.keep(job, forRow: row)
        shelf.releaseAll()
        expect(!shelf.canPutBack(row: row), "Clear Finished lets every job go")

        // D-632: two of four jobs failed; putting one back leaves the other listed and able to go back.
        let doneRow = FinishedJob(name: "1.mkv", state: .done, note: "Saved.")
        let firstFailed = FinishedJob(name: "2.mkv", state: .failed, note: "Failed.")
        let stoppedRow = FinishedJob(name: "3.mkv", state: .stopped, note: "Stopped.")
        let secondFailed = FinishedJob(name: "4.mkv", state: .failed, note: "Failed.")
        var rows = [doneRow, firstFailed, stoppedRow, secondFailed]
        var two = FailedJobShelf<String>()
        two.keep("job 2", forRow: firstFailed.id)
        two.keep("job 4", forRow: secondFailed.id)
        expect(FinishedRows.failed(rows) == [firstFailed, secondFailed], "failed jobs are listed together, in order")
        expect(FinishedRows.others(rows) == [doneRow, stoppedRow], "the rest keep their order")
        two.release(row: firstFailed.id)
        rows = FinishedRows.without(firstFailed.id, in: rows)
        expect(FinishedRows.failed(rows) == [secondFailed] && two.canPutBack(row: secondFailed.id), "the other failed job stays and can go back")
        expect(FinishedRows.others(rows) == [doneRow, stoppedRow], "no other row changes")
        expect(FinishedRows.without(UUID(), in: rows) == rows, "an unknown row changes nothing")
        expect(FinishedRows.putBackWords(name: "2.mkv", failedLeft: 0) == "2.mkv is back in the queue.", "none left")
        expect(FinishedRows.putBackWords(name: "2.mkv", failedLeft: 1).hasSuffix("1 failed job is still listed."), "one left")
        expect(FinishedRows.putBackWords(name: "2.mkv", failedLeft: 2).hasSuffix("2 failed jobs are still listed."), "two left")
        // D-527: a finished row offers Show in Finder, a failed row Show Log; an older row with neither offers nothing.
        let saved = FinishedJob(name: "a.mkv", state: .done, note: "Saved as a.mkv", savedPath: "/Out/a.mkv", logPath: "/Logs/a.log")
        expect(saved.canShowInFinder && !saved.canShowLog, "a finished job shows in Finder, not its log")
        let broken = FinishedJob(name: "b.mkv", state: .failed, note: "Failed.", logPath: "/Logs/b.log")
        expect(broken.canShowLog && !broken.canShowInFinder, "a failed job shows its log, not Finder")
        let older = FinishedJob(name: "c.mkv", state: .done, note: "Saved as c.mkv")
        expect(!older.canShowInFinder && !older.canShowLog && older.revealTarget(exists: { _ in true }) == nil, "a row without paths offers nothing")
        expect(saved.revealTarget(exists: { _ in true }) == "/Out/a.mkv", "the saved file is revealed when it is there")
        expect(saved.revealTarget(exists: { $0 == "/Out" }) == "/Out", "its folder is revealed when the file has moved")
        expect(saved.revealTarget(exists: { _ in false }) == nil, "nothing is revealed when both are gone")
        let stopped = FinishedJob(name: "d.mkv", state: .stopped, note: "Stopped.", savedPath: "/Out/d.mkv", logPath: "/Logs/d.log")
        expect(!stopped.canShowInFinder && !stopped.canShowLog, "a stopped job offers neither")
        // b110 A1: the status line of a failed job on its own gives the plain reason, not only "See the Run Log".
        let gap = FailureReason.sentence(fromLine: "The join failed: ValueError: UB2_t103.mkv, track 2 (English DTS) has a gap of 0.038 seconds at 11:08. Choose MKV output.")
        expect(FailureReason.statusLine(what: "Joining", sentence: gap).hasPrefix("Joining failed. UB2_t103.mkv, track 2"), "the join status says the reason")
        expect(!FailureReason.statusLine(what: "Joining", sentence: gap).hasSuffix("See the Run Log."), "no empty pointer after a real reason")
        expect(FailureReason.statusLine(what: "Joining", sentence: FailureReason.fallback) == "Joining failed. See the Run Log.", "no reason: the older words")
        expect(FailureReason.statusLine(what: "Remux", sentence: FailureReason.sentence(fromLine: "Remux failed: OSError: No space left on device")) == "Remux failed. No space left on device.", "a remux says its reason too")
        expect(FailureReason.statusLine(what: "Joining", sentence: FailureReason.sentence(fromLine: "x failed: KeyError: 'streams'")).contains("unexpected problem"), "a helper fault is said plainly")
        // Put Back as MKV is offered only when the reason says MKV would work.
        expect(FailureReason.suggestsMKV(gap), "a hole in the sound offers MKV")
        expect(FailureReason.suggestsMKV("Failed. These clips cannot be joined in MP4."), "a format refusal offers MKV")
        expect(!FailureReason.suggestsMKV("Failed. No space left on device."), "a full drive does not offer MKV")
        expect(!FailureReason.suggestsMKV("Failed. Use one or more clips that have MKV."), "the worker's own exception is kept")
        // Metadata read during a queue says the reason itself.
        expect(FailureReason.metadataReadWords(lines: []) == "Could not read metadata. The tags could not be read.", "no lines: no pointer to an empty log")
        expect(FailureReason.metadataReadWords(lines: ["MEEDYA_X=1", "The file is not a media file"]).hasSuffix("The file is not a media file."), "the last plain line is the reason")
        expect(!FailureReason.metadataReadWords(lines: ["bad"]).contains("Run Log"), "never points at the Run Log")
        // Print OK or the number of failures.
        print(failures == 0 ? "OK" : "\(failures) failure(s)")
        // Exit status 0 only when nothing failed.
        exit(failures == 0 ? 0 : 1)
    }
}
