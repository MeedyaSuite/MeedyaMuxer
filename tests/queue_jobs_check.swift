// Fixed cases for the queue job rules (src/apple/QueueJobs.swift). No window; nothing is written.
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
        // While a queue runs the list starts with the running job, which stays first (D-315 point 7).
        check(!QueueJobRules.canMove([join, readA, trashC], from: 1, by: -1, running: true), "a waiting job cannot pass the running one")
        check(QueueJobRules.canMove([join, readA, trashC], from: 1, by: -1), "the same move is fine when nothing runs")
        check(!QueueJobRules.canMove([join, readA, trashC], from: 0, by: 1, running: true), "the running job cannot be moved down")
        check(QueueJobRules.canMove([join, readA, trashC], from: 2, by: -1, running: true), "waiting jobs still change places")
        check(!QueueJobRules.canMove([join, readA, trashC], from: 2, by: 1, running: true), "the last cannot go down")
        // The running job's own files still count: a running remover cannot be put ahead of a waiting reader by a move.
        check(!QueueJobRules.canMove([trashA, trashC, readA], from: 2, by: -1, running: true), "a reader cannot pass a waiting remover of its file")
        // Removing a waiting job frees its files and its name: the clash it caused is gone.
        check(QueueJobRules.clash(new: trashA, existing: [join]) == a, "a waiting join blocks a remover")
        check(QueueJobRules.clash(new: trashA, existing: []) == nil, "after the join is removed the remover is accepted")
        check(QueueJobRules.moved([1, 2, 3], from: 0, by: 1) == [2, 1, 3], "move down")
        check(QueueJobRules.moved([1, 2, 3], from: 2, by: -1) == [1, 3, 2], "move up")

        // Row titles.
        check(QueueJobKind.remux.rowTitle(source: "a.mkv", clips: 0, output: "a.mp4") == "a.mkv → a.mp4", "remux row")
        check(QueueJobKind.join.rowTitle(source: "a.mkv", clips: 3, output: "j.mkv") == "Join · 3 clips → j.mkv", "join row")

        check(QueueJobKind.metadataSave.rowTitle(source: "a.mkv", clips: 0, output: "a.mkv") == "Metadata · a.mkv → a.mkv",
              "metadata row")

        // Words.
        check(QueueJobKind.allCases.map(\.bannerWord) == ["Remux", "IAMF copy", "Join", "Metadata", "Look up & tag", "Disc", "Streaming layout"], "banner words")
        check(QueueJobRules.clashMessage(a).contains("a.mkv"), "the message names the file")
        check(QueueJobRules.waitingWords(1).hasPrefix("1 job is"), "one job")
        check(QueueJobRules.waitingWords(3).hasPrefix("3 jobs are"), "three jobs")
        // D-400: a queue that is not being kept is not promised as kept.
        check(QueueJobRules.waitingWords(1, kept: true).contains("is kept"), "a kept queue says it is kept")
        check(!QueueJobRules.waitingWords(2, kept: false).contains("are kept") && QueueJobRules.waitingWords(2, kept: false).contains("lost"),
              "a queue that is not kept says it will be lost")

        // Put Back in Queue (D-378): the same clash check, and the output name must be free.
        check(PutBack.decide(files: trashA, destinationKey: "out-a", existing: [trashC], reservedKeys: ["out-c"]) == .allowed,
              "a failed job with no clash goes back")
        check(PutBack.decide(files: trashA, destinationKey: "out-a", existing: [join], reservedKeys: []) == .clash(a),
              "a failed job is refused while a queued job needs its file")
        check(PutBack.decide(files: readA, destinationKey: "out-a", existing: [trashA], reservedKeys: []) == .clash(a),
              "a failed reader is refused while a queued job would remove its file")
        check(PutBack.decide(files: readA, destinationKey: "out-a", existing: [readA], reservedKeys: ["out-a"]) == .nameTaken,
              "a failed job is refused when another job saves to the same name")
        check(PutBack.decide(files: readA, destinationKey: "out-a", existing: [], reservedKeys: []) == .allowed,
              "an empty queue always takes it back")

        // D-401: the queued Look Up & Tag.
        check(QueueJobKind.lookupTag.rawValue == "lookupTag", "the saved word for the kind")
        check(QueueJobKind.lookupTag.rowTitle(source: "Film.mkv", clips: 0, output: "Film - library package")
              == "Look up & tag · Film.mkv → Film - library package", "lookup row")
        check(QueueJobKind.lookupTag.runningWords == "Looking up and tagging", "lookup running words")
        // D-469: the queued disc save (the last case, so the saved words of the others never move).
        check(QueueJobKind.discSave.rawValue == "discSave" && QueueJobKind.allCases.last == .layoutFix, "the saved word for the disc kind; the layout kind comes after it")
        check(QueueJobKind.discSave.rowTitle(source: "Film.iso", clips: 0, output: "Film (Version 1, angle 1).mkv")
              == "Disc · Film.iso → Film (Version 1, angle 1).mkv", "disc row")
        check(QueueJobKind.discSave.runningWords == "Saving from the disc", "disc running words")
        // Fix Streaming Layout (D-596): its words, and that its files are both read and replaced, so the clash rules protect them.
        check(QueueJobKind.layoutFix.rawValue == "layoutFix", "the saved word for the layout kind")
        check(QueueJobKind.layoutFix.bannerWord == "Streaming layout", "layout banner word")
        check(QueueJobKind.layoutFix.rowTitle(source: "a.mp4", clips: 12, output: "Films") == "Streaming layout · 12 files in Films", "layout row")
        check(QueueJobKind.layoutFix.rowTitle(source: "a.mp4", clips: 1, output: "Films") == "Streaming layout · 1 file in Films", "layout row, one file")
        check(QueueJobKind.layoutFix.runningWords == "Fixing the streaming layout of", "layout running words")
        let layoutJob = QueueFiles(inputs: [a, b], removes: [a, b])
        check(QueueJobRules.clash(new: readA, existing: [layoutJob]) == a, "a reader is refused while a layout fix replaces its file")
        check(QueueJobRules.clash(new: trashC, existing: [layoutJob]) == nil, "an unrelated job is accepted beside a layout fix")
        check(QueueJobRules.clash(new: layoutJob, existing: [join]) != nil, "a layout fix is refused while a join reads one of its files")
        let folder = URL(fileURLWithPath: "/tmp/queue-jobs-check/out", isDirectory: true)
        func refusal(_ name: String, chosen: [URL] = [], has: Set<String> = [], reserved: Set<String> = [],
                     existing: [QueueFiles] = []) -> String? {
            LookupQueueRules.refusal(file: file(name), alreadyChosen: chosen, folder: folder, folderHas: { has.contains($0) },
                                     isReserved: { reserved.contains($0) }, existing: existing)
        }
        check(LookupQueueRules.packageName(file("Film.mkv")) == "Film - library package", "package name")
        check(refusal("Film.mkv") == nil, "a plain MKV is accepted")
        check(refusal("Film.MOV") == nil, "capitals in the type are fine")
        check(refusal("Show.ts")?.contains("television recording") == true, "a television recording is refused")
        check(refusal("Song.mp3")?.contains("not an MKV") == true, "another type is refused")
        check(refusal("Film.mkv", chosen: [file("FILM.mkv")])?.contains("chosen twice") == true, "the same file twice")
        check(refusal("Film.mkv", has: ["Film - library package"])?.contains("already in that folder") == true, "folder already there")
        check(refusal("Film.mkv", reserved: ["Film - library package"])?.contains("already saves") == true, "name kept by a queued job")
        check(refusal("a.mkv", existing: [trashA]) == QueueJobRules.clashMessage(a), "clash with a waiting job")
        check(refusal("a.mkv", existing: [readA]) == nil, "a reader does not block a lookup")

        // D-527: a drag goes by legal single steps, as far as it can, and never past a job that still needs the file.
        let freeA = QueueFiles(inputs: [file("p.mkv")])
        let freeB = QueueFiles(inputs: [file("q.mkv")])
        let freeC = QueueFiles(inputs: [file("r.mkv")])
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 0, to: 2) == 2, "a free job can be dragged to the end")
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 2, to: 0) == -2, "a free job can be dragged to the top")
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 1, to: 1) == 0, "the same place is no move")
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 0, to: 5) == 0, "a place outside the list is no move")
        // The remover may not pass its copy: dragging it to the top stops where the rule stops it.
        check(QueueJobRules.reachable([readA, freeB, trashA], from: 2, to: 0) == -1, "a remover stops in front of the job that reads its file")
        check(QueueJobRules.reachable([readA, trashA], from: 1, to: 0) == 0, "a remover next to its reader cannot move at all")
        // The running job stays first: nothing goes in front of it.
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 2, to: 0, running: true) == -1, "nothing passes the running job")
        check(QueueJobRules.reachable([freeA, freeB, freeC], from: 0, to: 2, running: true) == 0, "the running job itself cannot be dragged")
        // The result agrees with the one-step rule: every step it took was legal.
        var walked = [readA, freeB, trashA]
        let travelled = QueueJobRules.reachable(walked, from: 2, to: 0)
        walked = QueueJobRules.moved(walked, from: 2, by: travelled) ?? walked
        check(QueueJobRules.orderProblem(walked) == nil, "a dragged order never breaks the file order")

        // D-529: the start button's name, tooltip and grey reasons.
        check(RemuxAllNow.label(listed: 1, ready: 1, waiting: 0) == "Remux Now", "one file, nothing waiting: Remux Now")
        check(RemuxAllNow.label(listed: 0, ready: 0, waiting: 0) == "Remux Now", "no file: Remux Now")
        check(RemuxAllNow.label(listed: 3, ready: 3, waiting: 0) == "Remux All Now (3)", "three ready files: Remux All Now (3)")
        check(RemuxAllNow.label(listed: 4, ready: 2, waiting: 0) == "Remux All Now (2)", "the number is the ready files")
        check(RemuxAllNow.label(listed: 1, ready: 1, waiting: 2) == "Remux All Now (1)", "one file with jobs waiting queues and starts")
        check(RemuxAllNow.runsAlone(listed: 1, waiting: 0) && !RemuxAllNow.runsAlone(listed: 1, waiting: 1) && !RemuxAllNow.runsAlone(listed: 2, waiting: 0),
              "only one file with an empty queue runs alone")
        check(RemuxAllNow.disabledReason(running: true, inspecting: false, listed: 2, ready: 2)?.contains("already running") == true, "grey while running")
        check(RemuxAllNow.disabledReason(running: false, inspecting: true, listed: 2, ready: 2)?.contains("still being read") == true, "grey while reading")
        check(RemuxAllNow.disabledReason(running: false, inspecting: false, listed: 0, ready: 0)?.contains("Add a file") == true, "grey with no file")
        check(RemuxAllNow.disabledReason(running: false, inspecting: false, listed: 2, ready: 0)?.contains("No file is ready") == true, "grey with none ready")
        check(RemuxAllNow.disabledReason(running: false, inspecting: false, listed: 2, ready: 1) == nil, "one ready file is enough")
        check(RemuxAllNow.help(running: false, inspecting: false, listed: 3, ready: 3, waiting: 2).contains("2 jobs already waiting in the queue run too"),
              "the tooltip says waiting jobs run too")
        check(!RemuxAllNow.help(running: false, inspecting: false, listed: 3, ready: 3, waiting: 0).contains("already waiting"), "no mention when none wait")
        check(RemuxAllNow.help(running: true, inspecting: false, listed: 3, ready: 3, waiting: 0) == RemuxAllNow.disabledReason(running: true, inspecting: false, listed: 3, ready: 3),
              "a grey button's tooltip is the reason")
        check(RemuxAllNow.notQueuedLine(name: "a.mkv", reason: "A question was cancelled.") == "a.mkv was not queued: A question was cancelled. It is still in the list.",
              "the line for a file that was not queued")

        if failures > 0 { exit(1) }
        print("OK")
    }
}
