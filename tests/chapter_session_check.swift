// Checks the chapter editor's sessions with no window: one undo list per tab, no undo step left for a closed tab,
// and no change to a list while it is being saved. Nothing is launched, played or read from disk.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_chapter_editor_session.py with the app's chapter files (not MacRemuxHelperApp.swift) and this file
// as main.swift. It is run with `undo` or `locked`.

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

@MainActor func run() {
    switch CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "" {
    case "undo": undoRules()
    case "locked": lockedRules()
    default: expect(false, "unknown mode")
    }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
MainActor.assumeIsolated { run() }
