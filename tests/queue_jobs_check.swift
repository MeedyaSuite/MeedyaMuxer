// Fixed cases for the queue job rules (src/QueueJobs.swift). No window; nothing is written.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

@main
struct QueueJobsCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        func file(_ name: String) -> URL { URL(fileURLWithPath: "/tmp/queue-jobs-check/\(name)") }
        let a = file("a.mkv"), b = file("b.mkv"), c = file("c.mkv")
        let join = QueueFiles(inputs: [a, b])
        let trashA = QueueFiles(inputs: [a], removes: [a])
        let readA = QueueFiles(inputs: [a])
        let trashC = QueueFiles(inputs: [c], removes: [c])

        // Clashes are refused both ways, and across kinds.
        check(QueueJobRules.clash(new: trashA, existing: [join]) == a, "a remover is refused while a join needs the file")
        check(QueueJobRules.clash(new: join, existing: [trashA]) == a, "a join is refused while a job removes a clip")
        check(QueueJobRules.clash(new: trashA, existing: [readA]) == a, "a remover is refused after a reader")
        check(QueueJobRules.clash(new: join, existing: [readA, trashC]) == nil, "readers share a file")
        check(QueueJobRules.clash(new: trashC, existing: [join]) == nil, "an unrelated file")
        // A capital letter does not make another file.
        check(QueueJobRules.clash(new: QueueFiles(inputs: [file("A.MKV")], removes: [file("A.MKV")]), existing: [join]) != nil,
              "capitals are ignored")

        // Order: a copy before its own job is safe; after it, it is not.
        check(QueueJobRules.orderProblem([readA, trashA]) == nil, "copy then remover")
        check(QueueJobRules.orderProblem([trashA, readA]) == a, "remover then copy")
        check(!QueueJobRules.canMove([readA, trashA], from: 1, by: -1), "the remover may not pass its copy")
        check(!QueueJobRules.canMove([readA, trashA], from: 0, by: 1), "the copy may not pass its remover")
        check(QueueJobRules.canMove([join, trashC], from: 1, by: -1), "unrelated jobs change places")
        check(!QueueJobRules.canMove([join, trashC], from: 0, by: -1), "the first cannot go up")
        check(!QueueJobRules.canMove([join, trashC], from: 1, by: 1), "the last cannot go down")
        check(QueueJobRules.moved([1, 2, 3], from: 0, by: 1) == [2, 1, 3], "move down")
        check(QueueJobRules.moved([1, 2, 3], from: 2, by: -1) == [1, 3, 2], "move up")

        // Row titles.
        check(QueueJobKind.remux.rowTitle(source: "a.mkv", clips: 0, output: "a.mp4") == "a.mkv → a.mp4", "remux row")
        check(QueueJobKind.join.rowTitle(source: "a.mkv", clips: 3, output: "j.mkv") == "Join · 3 clips → j.mkv", "join row")

        check(QueueJobKind.metadataSave.rowTitle(source: "a.mkv", clips: 0, output: "a.mkv") == "Metadata · a.mkv → a.mkv",
              "metadata row")

        // Words.
        check(QueueJobKind.allCases.map(\.bannerWord) == ["Remux", "IAMF copy", "Join", "Metadata"], "banner words")
        check(QueueJobRules.clashMessage(a).contains("a.mkv"), "the message names the file")
        check(QueueJobRules.waitingWords(1).hasPrefix("1 job is"), "one job")
        check(QueueJobRules.waitingWords(3).hasPrefix("3 jobs are"), "three jobs")

        if failures > 0 { exit(1) }
        print("OK")
    }
}
