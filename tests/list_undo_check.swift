// Fixed cases for the Undo rules (src/apple/ListUndo.swift, D-534). Copyright © 2026 MWBM Partners. All rights reserved.
//
// Snapshots are generic, so plain stand-in types play the app's file facts, option records and chapters here.

import Foundation

/// Stand-in for the app's chapter list: only the picture folder it carries matters.
struct StandInChapters: Equatable { var folder: String }
typealias Memory = FileMemory<String, [String: Int], StandInChapters, Int>

@main
struct ListUndoCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        let stamp = FileStamp(size: 10, modified: 100)

        // 1. Snapshot round trip: every field is kept as it was, and a trim keeps its unit with the typed text.
        var memory = Memory(source: URL(fileURLWithPath: "/a/one.mkv"), stamp: stamp)
        memory.facts = "facts"; memory.override = ["x": 1]; memory.customName = "Mine"
        memory.trim = TrimMemory(start: "240", end: "4800", method: "keyframe", unit: "frames")
        memory.chapters = StandInChapters(folder: "/pics/remux-1"); memory.pictureChoice = true
        var stack = ListUndoStack<ListUndoEntry<Memory, String>>()
        check(!stack.canUndo, "empty at first")
        check(stack.push(ListUndoEntry(kind: .clear, files: [memory])).isEmpty, "first push drops nothing")
        let back = stack.pop()
        check(back?.files.first?.trim == TrimMemory(start: "240", end: "4800", method: "keyframe", unit: "frames"), "trim keeps text and unit")
        check(back?.files.first?.override == ["x": 1] && back?.files.first?.customName == "Mine", "options and name kept")
        check(back?.files.first?.chapters == StandInChapters(folder: "/pics/remux-1"), "chapters kept")
        check(!stack.canUndo, "empty after pop")

        // 2. The stack is bounded; the oldest step goes and is handed back so what it held can be released.
        var bounded = ListUndoStack<ListUndoEntry<Memory, String>>()
        var dropped: [ListUndoEntry<Memory, String>] = []
        for number in 0..<(ListUndoStack<ListUndoEntry<Memory, String>>.limit + 2) {
            var m = Memory(source: URL(fileURLWithPath: "/a/\(number).mkv"))
            m.chapters = StandInChapters(folder: "/pics/\(number)")
            dropped += bounded.push(ListUndoEntry(kind: .removeFile, files: [m]))
        }
        check(bounded.entries.count == 10 && dropped.count == 2, "bounded at ten")
        check(dropped.first?.files.first?.chapters?.folder == "/pics/0", "the oldest is dropped first")
        check(bounded.removeAll().count == 10 && !bounded.canUndo, "removeAll hands every step back")

        // 3. A step kept for later (queue busy) stays the newest.
        var held = ListUndoStack<ListUndoEntry<Memory, String>>()
        _ = held.push(ListUndoEntry(kind: .removeJob, job: "job"))
        if let step = held.pop() { held.putBack(step) }
        check(held.newest?.kind == .removeJob && held.newest?.title == "Remove Job", "put back keeps the step")

        // 4. Titles for the Edit menu.
        check(ListUndoEntry<Memory, String>(kind: .clear).title == "Clear Input Files", "clear title")
        check(ListUndoEntry<Memory, String>(kind: .removeFile).title == "Remove File", "remove title")

        // 5. Refusals: a sheet blocks everything; a locked queue blocks only a job.
        check(ListUndoRules.refusal(for: .clear, .init(sheetOpen: true, queueLocked: false)) != nil, "sheet blocks")
        check(ListUndoRules.refusal(for: .removeJob, .init(sheetOpen: false, queueLocked: true)) != nil, "locked queue blocks a job")
        check(ListUndoRules.refusal(for: .clear, .init(sheetOpen: false, queueLocked: true)) == nil, "locked queue does not block the list")
        check(ListUndoRules.refusal(for: .removeJob, .init()) == nil, "nothing in the way")

        // 6. A removed row comes back only when it is the same file and was not added again.
        check(ListUndoRules.judge(name: "a.mkv", then: stamp, now: stamp, alreadyListed: false) == .restore, "same file comes back")
        check(ListUndoRules.judge(name: "a.mkv", then: stamp, now: stamp, alreadyListed: true) == .skip("a.mkv was added again, so the new entry is kept."), "newer entry wins")
        check(ListUndoRules.judge(name: "a.mkv", then: stamp, now: nil, alreadyListed: false) == .skip("a.mkv is no longer there."), "gone file stays out")
        check(ListUndoRules.judge(name: "a.mkv", then: stamp, now: FileStamp(size: 11, modified: 100), alreadyListed: false)
              == .skip("a.mkv has changed since it was removed."), "changed file stays out")

        // 7. A typed name is not given back when another file uses it (capitals ignored).
        check(!ListUndoRules.nameMayReturn("Movie", takenBy: ["other", "MOVIE"]), "name clash")
        check(ListUndoRules.nameMayReturn("Movie", takenBy: ["other"]), "name free")

        // 8. Trim: a section comes back in the unit it was typed in, never read in the other.
        let frames = TrimMemory(start: "240", end: "4800", method: "", unit: "frames")
        check(ListUndoRules.trim(nil, currentUnit: "time", typedSections: 0) == .noSection, "no section")
        check(ListUndoRules.trim(frames, currentUnit: "frames", typedSections: 3) == .putBack, "same unit")
        check(ListUndoRules.trim(frames, currentUnit: "time", typedSections: 0) == .putBackInJobUnit, "other unit, nothing typed")
        check(ListUndoRules.trim(frames, currentUnit: "time", typedSections: 2) == .leaveOut, "other unit, others typed: left out")

        // 9. One line, whatever happened.
        check(ListUndoRules.summary(title: "Clear Input Files", restored: 3, notes: []) == "Undid clear input files: 3 back.", "summary plain")
        let line = ListUndoRules.summary(title: "Clear Input Files", restored: 1, notes: ["a.mkv is no longer there.", "b", "c"])
        check(line == "Undid clear input files: 1 back. a.mkv is no longer there. (and 2 more)" && !line.contains("\n"), "summary one line")
        check(ListUndoRules.summary(title: "x", restored: 0, notes: ["why"]).hasPrefix("Nothing could be brought back."), "nothing back")

        // 10. FileStamp reads a real file and nothing for a missing one.
        let path = NSTemporaryDirectory() + "list-undo-\(UUID().uuidString).txt"
        try? "hello".write(toFile: path, atomically: true, encoding: .utf8)
        let real = FileStamp.read(URL(fileURLWithPath: path))
        check(real?.size == 5, "stamp size")
        try? FileManager.default.removeItem(atPath: path)
        check(FileStamp.read(URL(fileURLWithPath: path)) == nil, "gone file has no stamp")

        print(failures == 0 ? "PASSED" : "\(failures) FAILED")
        exit(failures == 0 ? 0 : 1)
    }
}
