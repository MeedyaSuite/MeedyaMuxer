// Checks the chapter editor's sessions with no window: one undo list per tab, no undo step left for a closed tab,
// and no change to a list while it is being saved. Nothing is launched, played or read from disk.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_chapter_editor_session.py with the app's chapter files (not MacRemuxHelperApp.swift) and this file
// as main.swift. It is run with `undo`, `locked`, `stop`, `sweep` or `generate`.

import Foundation

setvbuf(stdout, nil, _IONBF, 0)

@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}
@MainActor var failures = 0

@MainActor func make(_ name: String) -> ChapterSession {
    let session = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/\(name).mkv"), purpose: .replaceFile,
                                 script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    session.undoManager.groupsByEvent = false
    return session
}

@MainActor func edit(_ session: ChapterSession) {
    session.undoManager.beginUndoGrouping()
    session.addEdition(before: false, relativeTo: nil)
    session.undoManager.endUndoGrouping()
}

@MainActor func undoRules() {
    let target = ChapterTarget(source: URL(fileURLWithPath: "/nonexistent/a.mkv"), purpose: .replaceFile,
                               script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"), existing: nil)
    let model = ChapterEditorModel(target: target)
    let first = model.sessions[0]
    first.undoManager.groupsByEvent = false
    model.openSession(at: URL(fileURLWithPath: "/nonexistent/b.mkv"))
    var second: ChapterSession? = model.sessions[1]
    second!.undoManager.groupsByEvent = false

    edit(first)
    edit(second!)
    expect(first.document.editions.count == 1 && second!.document.editions.count == 1, "both tabs were edited")
    // Undo in the first tab must leave the second tab's change alone.
    first.undoManager.undo()
    expect(first.document.editions.isEmpty, "undo in the first tab undid its change")
    expect(second!.document.editions.count == 1, "undo in the first tab changed the second tab")
    first.undoManager.redo()

    // Closing a tab removes its undo steps; undo afterwards must not touch freed memory.
    let kept = second!.undoManager
    weak var watch = second
    expect(kept.canUndo, "the second tab has a step to undo before it closes")
    model.close(second!, askFirst: false)
    second = nil
    expect(watch == nil, "the closed session is freed")
    expect(!kept.canUndo, "the closed tab's undo steps are gone")
    kept.undo()
    first.undoManager.undo()
    expect(first.document.editions.isEmpty, "the first tab still undoes after the other closed")
    first.undoManager.redo()

    // Closing the editor clears every tab's steps.
    model.shutdown()
    expect(!first.undoManager.canUndo, "the editor closing cleared the remaining undo steps")
}

// Adding a generated edition (#392) is one undo step, selects the new set, and a new default set takes the flag.
@MainActor func generateRules() {
    let session = make("generate")
    session.undoManager.beginUndoGrouping()
    session.addEdition(before: false, relativeTo: nil)
    session.undoManager.endUndoGrouping()
    var made = ChapterEdition()
    made.uid = 777
    made.ordered = true
    made.isDefault = true
    made.names = [ChapterName(name: "Songs Only", language: "en")]
    session.undoManager.beginUndoGrouping()
    session.addGeneratedEdition(made)
    session.undoManager.endUndoGrouping()
    expect(session.document.editions.count == 2 && session.document.editions[1].uid == 777, "the generated set is added at the end")
    expect(session.selection == ChapterPath(edition: 1), "the new set is selected")
    expect(session.document.editions.filter { $0.isDefault }.count == 1 && session.document.editions[1].isDefault, "a new default set takes the flag")
    session.undoManager.undo()
    expect(session.document.editions.count == 1, "one undo removes the generated set")
    expect(session.undoManager.canUndo, "the earlier step is still there")
    session.undoManager.redo()
    expect(session.document.editions.count == 2 && session.document.editions[1].ordered, "redo brings the set back")
}

@MainActor func lockedRules() {
    let session = make("c")
    edit(session)
    let before = session.document
    session.lock()
    expect(session.locked, "lock sets locked")
    edit(session)
    session.addAtStart()
    expect(session.document == before, "a change while locked altered the list")
    session.unlock()
    expect(!session.locked, "unlock clears locked")
    edit(session)
    expect(session.document != before, "a change after unlock was refused")

    // What a save does when the file is read again: with edits to keep, the window's list stays.
    let json = #"{"document":{"editions":[]},"info":{"format":"mkv"},"problems":[]}"#
    let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: Data(json.utf8))
    let mine = session.document
    session.adopt(reply, keepingEdits: true)
    expect(session.document == mine, "adopting the reread file with keepingEdits replaced the user's list")
    expect(session.fileDocument == reply.document, "the file's own list was not renewed")
    expect(session.dirty, "the kept edits are still unsaved")
    session.adopt(reply, keepingEdits: false)
    expect(session.document == reply.document && !session.dirty, "a plain reload did not take the file's list")
}

@MainActor func spin(_ seconds: Double, until done: () -> Bool = { false }) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end && !done() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Number of processes whose command line holds `word` (the fake helper below is named with a unique word).
func running(_ word: String) -> Int {
    let pgrep = Process()
    let out = Pipe()
    pgrep.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
    pgrep.arguments = ["-f", word]
    pgrep.standardOutput = out
    try? pgrep.run()
    let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    pgrep.waitUntilExit()
    return text.split(separator: "\n").count
}

/// A helper that never answers (a hung read), so closing and quitting can be tried with nothing real running.
@MainActor func stopRules() {
    let word = "hungchapterhelper\(getpid())"
    let script = FileManager.default.temporaryDirectory.appendingPathComponent("\(word).py")
    try! "import time\ntime.sleep(120)\n".write(to: script, atomically: true, encoding: .utf8)
    defer { try? FileManager.default.removeItem(at: script) }
    let target = ChapterTarget(source: URL(fileURLWithPath: "/nonexistent/a.mkv"), purpose: .replaceFile, script: script, existing: nil)
    let model = ChapterEditorModel(target: target)
    model.openSession(at: URL(fileURLWithPath: "/nonexistent/b.mkv"))
    let first = model.sessions[0], second = model.sessions[1]
    Task { @MainActor in await first.load() }
    spin(10) { running(word) >= 2 && first.busy && second.busy }
    expect(first.busy && second.busy, "both tabs are reading")
    expect(running(word) >= 2, "the hung helpers are running")
    expect(!model.anyLocked && model.lockedWhat == nil, "a read is not a save: nothing blocks closing")
    expect(ChapterEditorModel.unsavedWork.saving == nil, "a read alone does not stop the app quitting")

    // Close This File works while only a read is running, and ends that read.
    model.close(second, askFirst: false)
    expect(model.sessions.count == 1, "the tab closed while it was reading")
    spin(10) { running(word) <= 1 }
    expect(running(word) == 1, "closing the tab ended its helper and left the other tab's alone: \(running(word)) left")

    // A save (or the check before using the list) is what blocks, and says what it is.
    first.lock("saving the chapters of a.mkv")
    expect(model.anyLocked, "a save blocks closing the editor")
    expect(model.lockedWhat == "saving the chapters of a.mkv", "the question says what is running: \(model.lockedWhat ?? "nil")")
    expect(ChapterEditorModel.unsavedWork.saving == "saving the chapters of a.mkv", "quitting is told what is running")
    first.stopReading()
    spin(1)
    expect(running(word) == 1, "stopReading leaves a locked tab (a save) alone")
    first.unlock()
    expect(first.lockReason == "" && !model.anyLocked, "the reason clears when the lock ends")

    // Quit Anyway: every helper is stopped, with a time limit.
    let before = Date()
    ChapterEditorModel.stopWorkers()
    expect(Date().timeIntervalSince(before) < 5, "stopping waited no longer than its limit")
    spin(10) { !first.busy }
    expect(!first.busy && running(word) == 0, "the hung read ended on Quit Anyway")
    expect(first.message.contains("Stopped at your request"), "the stopped read says so: \(first.message)")
    model.shutdown()
}

/// The sweep of old picture folders never removes the folder of a tab that is still open, however old it is.
@MainActor func sweepRules() {
    let manager = FileManager.default
    var session: ChapterSession? = make("open")
    let folder = session!.pictureFolder
    try? manager.createDirectory(at: folder, withIntermediateDirectories: true)
    let stray = ChapterPictureFolder.make(for: UUID())
    try? manager.createDirectory(at: stray, withIntermediateDirectories: true)
    let old = Date().addingTimeInterval(-3 * 86_400)
    for url in [folder, stray] { try? manager.setAttributes([.modificationDate: old], ofItemAtPath: url.path) }
    ChapterPictureFolder.sweepOld()
    expect(manager.fileExists(atPath: folder.path), "the folder of an open tab survives the sweep")
    expect(!manager.fileExists(atPath: stray.path), "a folder nobody has open is swept once it is a day old")
    session = nil
    expect(!manager.fileExists(atPath: folder.path), "closing the tab removes its folder")
}

@MainActor func run() {
    switch CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "" {
    case "undo": undoRules()
    case "generate": generateRules()
    case "locked": lockedRules()
    case "stop": stopRules()
    case "sweep": sweepRules()
    default: expect(false, "unknown mode")
    }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
MainActor.assumeIsolated { run() }
