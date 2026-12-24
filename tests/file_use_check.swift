// Fixed cases for the rules that keep Trim and Chapters off files a job uses (src/apple/QueueJobs.swift, FileUseRules; D-528). No window; nothing is written.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

@main
struct FileUseCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        func file(_ name: String) -> URL { URL(fileURLWithPath: "/tmp/file-use-check/\(name)") }
        let a = file("a.mkv"), b = file("b.mkv"), c = file("c.mkv")
        let readsA = QueueFiles(inputs: [a])
        let trashesB = QueueFiles(inputs: [b], removes: [b])
        let joinsAB = QueueFiles(inputs: [a, b])

        // Opening: only a file the running job is not using.
        check(FileUseRules.openRefusal(file: a, running: readsA, waiting: [], replacing: false) != nil, "the running job's input is refused")
        check(FileUseRules.openRefusal(file: c, running: readsA, waiting: [], replacing: false) == nil, "a file nobody uses is allowed")
        check(FileUseRules.openRefusal(file: b, running: joinsAB, waiting: [], replacing: false) != nil, "a clip of the running join is refused")
        check(FileUseRules.openRefusal(file: file("A.MKV"), running: readsA, waiting: [], replacing: false) != nil, "capital letters are ignored")
        // A waiting job that would trash or replace the file blocks it, running or not.
        check(FileUseRules.openRefusal(file: b, running: readsA, waiting: [trashesB], replacing: false) != nil, "a waiting trash job blocks")
        check(FileUseRules.openRefusal(file: b, running: nil, waiting: [trashesB], replacing: false) != nil, "a waiting trash job blocks with nothing running")
        // A waiting job that only reads the file is fine for Trim, but not for an in-place editor.
        check(FileUseRules.openRefusal(file: a, running: nil, waiting: [readsA], replacing: false) == nil, "a waiting reader allows Trim")
        check(FileUseRules.openRefusal(file: a, running: nil, waiting: [readsA], replacing: true) != nil, "a waiting reader blocks an in-place editor")
        check(FileUseRules.openRefusal(file: c, running: readsA, waiting: [trashesB], replacing: true) == nil, "unrelated files stay free")

        // Saving: refused when a job now claims the file, or the file is gone; the words keep the edits.
        let saved = FileUseRules.saveRefusal(file: a, jobs: [readsA], exists: true, replacing: true)
        check(saved?.contains("edits are kept") == true, "save refused while a job reads the file")
        check(FileUseRules.saveRefusal(file: a, jobs: [readsA], exists: true, replacing: false) == nil, "a kept-for-remux save is fine beside a reader")
        check(FileUseRules.saveRefusal(file: b, jobs: [trashesB], exists: true, replacing: false) != nil, "save refused when a job trashes the file")
        check(FileUseRules.saveRefusal(file: c, jobs: [readsA], exists: true, replacing: true) == nil, "save allowed for a free file")
        check(FileUseRules.saveRefusal(file: c, jobs: [], exists: false, replacing: true)?.contains("no longer") == true, "save refused when the file is gone")

        // Starting: a job that would trash a file open in an editor waits.
        check(FileUseRules.startBlocked(job: trashesB, openFiles: [b], replacing: false), "a trash job waits for the editor on its file")
        check(!FileUseRules.startBlocked(job: readsA, openFiles: [a], replacing: false), "a reader does not wait for a remux-mode editor")
        check(FileUseRules.startBlocked(job: readsA, openFiles: [a], replacing: true), "a reader waits for an in-place editor")
        check(!FileUseRules.startBlocked(job: trashesB, openFiles: [c], replacing: true), "a job does not wait for an editor on another file")

        if failures > 0 { exit(1) }
        print("OK")
    }
}
