// Checks the chapter editor's sessions with no window: one undo list per tab, no undo step left for a closed tab,
// and no change to a list while it is being saved. Nothing is launched, played or read from disk.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the chapter editor's per-tab state in src/ChapterSession.swift and src/ChapterEditorModel.swift (written
// there as ChapterSession and ChapterEditorModel). Undo must never cross from one tab to another or touch a closed tab (that
// would change or crash on freed memory); a tab locked for a save must not change; a hung helper must be stoppable; and the
// folders of extracted chapter pictures must be cleaned up without ever removing one a tab is using.
// Built by tests/test_chapter_editor_session.py with the app's chapter files (not MacRemuxHelperApp.swift) and this file
// as main.swift. It is run with `undo`, `locked`, `stop`, `sweep` or `generate`.

// Foundation: URL, Date, Process, FileManager and RunLoop.
import Foundation

// Turn off output buffering so lines printed before a crash still reach the calling test.
setvbuf(stdout, nil, _IONBF, 0)

/// Records one check: counts a failure and prints FAIL with the description when ok is false. @MainActor because the
/// editor classes are main-thread only, and everything here runs on the main thread.
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}
/// Number of failed checks; the run ends with exit status 1 when it is not zero.
@MainActor var failures = 0

/// Makes a chapter session for a file that does not exist (nothing is read from disk).
/// - Parameter name: part of the made-up file name, so sessions can be told apart.
/// - Returns: a session whose undo manager groups only when told to (groupsByEvent false), so each test controls its undo steps.
@MainActor func make(_ name: String) -> ChapterSession {
    // A session in 'replace the file' mode, with made-up paths for the source and for the Python helper; the helper is never run in these checks.
    let session = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/\(name).mkv"), purpose: .replaceFile,
                                 script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    // By default the undo manager groups changes by run-loop event; with no run loop turning, that must be switched off so beginUndoGrouping and endUndoGrouping decide the steps.
    session.undoManager.groupsByEvent = false
    // Hand the session back.
    return session
}

/// Makes one undoable change to a session: adds an empty edition (a set of chapters) inside its own undo group.
/// - Parameter session: the tab to change.
@MainActor func edit(_ session: ChapterSession) {
    // Open an undo step.
    session.undoManager.beginUndoGrouping()
    // Add an edition at the end (before: false), not relative to any other edition.
    session.addEdition(before: false, relativeTo: nil)
    // Close the undo step so undo takes the edition away in one go.
    session.undoManager.endUndoGrouping()
}

/// Checks that each tab has its own undo list, that closing a tab clears its steps and frees it, and that closing the
/// editor clears the rest.
@MainActor func undoRules() {
    // A target is what the editor was asked to open: a made-up file, replace mode, a made-up helper and no existing chapters.
    let target = ChapterTarget(source: URL(fileURLWithPath: "/nonexistent/a.mkv"), purpose: .replaceFile,
                               script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"), existing: nil)
    // The editor model that owns the tabs; it starts with one tab for the target.
    let model = ChapterEditorModel(target: target)
    // The first tab.
    let first = model.sessions[0]
    // Group undo steps by hand, as in make().
    first.undoManager.groupsByEvent = false
    // Open a second tab on another made-up file.
    model.openSession(at: URL(fileURLWithPath: "/nonexistent/b.mkv"))
    // An optional variable so the test can drop the last strong reference to the tab later.
    var second: ChapterSession? = model.sessions[1]
    // Group undo steps by hand in the second tab too.
    second!.undoManager.groupsByEvent = false

    // One change in each tab.
    edit(first)
    // And in the second.
    edit(second!)
    // Both tabs now have exactly one edition.
    expect(first.document.editions.count == 1 && second!.document.editions.count == 1, "both tabs were edited")
    // Undo in the first tab must leave the second tab's change alone.
    // Undo the first tab only.
    first.undoManager.undo()
    // Its edition must go away.
    expect(first.document.editions.isEmpty, "undo in the first tab undid its change")
    // The second tab must be untouched (this is the check that undo lists are separate per tab).
    expect(second!.document.editions.count == 1, "undo in the first tab changed the second tab")
    // Redo, to put the first tab back as it was.
    first.undoManager.redo()

    // Closing a tab removes its undo steps; undo afterwards must not touch freed memory.
    // Keep the second tab's undo manager alive on purpose, so the test can still call it after the tab is gone.
    let kept = second!.undoManager
    // A weak reference: it becomes nil when the session is freed, which proves nothing else still holds it.
    weak var watch = second
    // Before closing, the second tab has a step to undo.
    expect(kept.canUndo, "the second tab has a step to undo before it closes")
    // Close it without asking about unsaved work (askFirst: false).
    model.close(second!, askFirst: false)
    // Drop the test's own strong reference.
    second = nil
    // The session must be freed now.
    expect(watch == nil, "the closed session is freed")
    // Its undo steps must have been cleared.
    expect(!kept.canUndo, "the closed tab's undo steps are gone")
    // Calling undo on the kept manager must do nothing harmful; the check is that the program does not crash.
    kept.undo()
    // The first tab must still undo normally...
    first.undoManager.undo()
    // ...which removes its edition.
    expect(first.document.editions.isEmpty, "the first tab still undoes after the other closed")
    // Redo to restore.
    first.undoManager.redo()

    // Closing the editor clears every tab's steps.
    // shutdown closes every tab.
    model.shutdown()
    // The remaining tab has no undo steps left.
    expect(!first.undoManager.canUndo, "the editor closing cleared the remaining undo steps")
}

/// Adding a generated edition (#392) is one undo step, selects the new set, and a new default set takes the flag.
/// Scenario: one existing edition, then a generated one made default.
@MainActor func generateRules() {
    // A session with no real file.
    let session = make("generate")
    // First undo step: the existing edition.
    session.undoManager.beginUndoGrouping()
    session.addEdition(before: false, relativeTo: nil)
    session.undoManager.endUndoGrouping()
    // Build the generated edition by hand: a set called 'Songs Only', ordered, flagged default, with a made-up id (777).
    var made = ChapterEdition()
    made.uid = 777
    made.ordered = true
    made.isDefault = true
    made.names = [ChapterName(name: "Songs Only", language: "en")]
    // Second undo step: add it.
    session.undoManager.beginUndoGrouping()
    session.addGeneratedEdition(made)
    session.undoManager.endUndoGrouping()
    // It must be added after the first, and keep its id.
    expect(session.document.editions.count == 2 && session.document.editions[1].uid == 777, "the generated set is added at the end")
    // The new set must be selected (ChapterPath(edition: 1) means the second edition).
    expect(session.selection == ChapterPath(edition: 1), "the new set is selected")
    // Only one edition may be the default, and it must be the new one: a new default set takes the flag from the old one.
    expect(session.document.editions.filter { $0.isDefault }.count == 1 && session.document.editions[1].isDefault, "a new default set takes the flag")
    // Undo once.
    session.undoManager.undo()
    // Only the generated edition goes away.
    expect(session.document.editions.count == 1, "one undo removes the generated set")
    // The earlier step is still there to undo.
    expect(session.undoManager.canUndo, "the earlier step is still there")
    // Redo.
    session.undoManager.redo()
    // The generated edition is back, with its ordered flag kept.
    expect(session.document.editions.count == 2 && session.document.editions[1].ordered, "redo brings the set back")
}

/// Adding suggested chapters (#294) is ONE undo step named for the count, and one Undo removes every added chapter.
/// Scenario: one existing set, then a list with three chapters added at once.
@MainActor func suggestRules() {
    // A session with no real file.
    let session = make("suggest")
    // An existing set to add into.
    session.undoManager.beginUndoGrouping()
    session.addEdition(before: false, relativeTo: nil)
    session.undoManager.endUndoGrouping()
    // The list as the worker would hand it back: the same set with three chapters in it.
    var edited = session.document
    for second in [10, 20, 30] {
        // One chapter at each time, named for its position.
        var chapter = Chapter()
        chapter.uid = UInt64(900 + second)
        chapter.start = .nanoseconds(Int64(second) * 1_000_000_000)
        chapter.names = [ChapterName(name: "Chapter \(second)", language: "en")]
        edited.editions[0].chapters.append(chapter)
    }
    // Add them in one call.
    session.undoManager.beginUndoGrouping()
    session.addSuggestedChapters(edited, count: 3)
    session.undoManager.endUndoGrouping()
    // All three arrived.
    expect(session.document.editions[0].chapters.count == 3, "all three suggested chapters were added")
    // The Undo menu names the step by the count.
    expect(session.undoManager.undoActionName == "Add 3 Suggested Chapters", "the undo step is named for the count")
    // One Undo removes all three.
    session.undoManager.undo()
    expect(session.document.editions[0].chapters.isEmpty, "one undo removes every added chapter")
    // One Redo brings them all back.
    session.undoManager.redo()
    expect(session.document.editions[0].chapters.count == 3, "redo brings them all back")
    // The rules that need no window. An existing chapter 0 to 20 s: a new chapter at 10 s moves its end, one at 25 s does not.
    var held = Chapter()
    held.start = .nanoseconds(0)
    held.end = .nanoseconds(20_000_000_000)
    expect(SuggestRules.endsThatMove(existing: [held], newStarts: [10_000_000_000]) == 1, "an end that runs past a new chapter moves")
    expect(SuggestRules.endsThatMove(existing: [held], newStarts: [25_000_000_000]) == 0, "an end before the new chapter does not move")
    // An existing chapter starting at 5 s comes first, so the 0 to 20 s chapter is not the one the new 10 s chapter follows.
    var between = Chapter()
    between.start = .nanoseconds(5_000_000_000)
    expect(SuggestRules.endsThatMove(existing: [held, between], newStarts: [10_000_000_000]) == 0, "another existing chapter in between leaves the end alone")
    // A new chapter at exactly the start of an existing one moves no end (the worker skips that row).
    var second = Chapter()
    second.start = .nanoseconds(20_000_000_000)
    second.end = .nanoseconds(40_000_000_000)
    var first = Chapter()
    first.start = .nanoseconds(0)
    first.end = .nanoseconds(20_000_000_000)
    expect(SuggestRules.endsThatMove(existing: [first, second], newStarts: [20_000_000_000]) == 0, "a tie with an existing start moves nothing")
    // Typed numbers: only finite numbers, pulled into the limits; inf, nan and huge values never reach a whole-number conversion.
    expect(SuggestRules.number(from: "inf", in: 1...10_000) == nil, "inf is treated as empty")
    expect(SuggestRules.number(from: "nan", in: 1...10_000) == nil, "nan is treated as empty")
    expect(SuggestRules.number(from: "abc", in: 1...10_000) == nil, "text is treated as empty")
    expect(SuggestRules.number(from: "1e19", in: 1...10_000) == 10_000, "a huge number is pulled to the limit")
    expect(SuggestRules.number(from: "-5", in: 1...10_000) == 1, "a small number is pulled to the limit")
    expect(SuggestRules.whole(SuggestRules.number(from: "1e19", in: 1...10_000)) == 10_000, "a whole number is made safely")
    expect(SuggestRules.whole(Double.infinity) == nil, "infinity is never made whole")
    expect(SuggestRules.endsSentence(2) == "2 existing chapter ends move to the start of the next chapter.", "the sentence says how many ends move")
    // "How many chapters" (D-343, S8): the defaults are Normal, each step sets its three values, anything else is Custom, and Reset gives Normal.
    var many = SuggestSettings.defaults
    expect(SuggestRules.howMany(many) == .normal, "the defaults are Normal")
    SuggestRules.apply(.fewer, to: &many)
    expect(many.sensitivity == 0.55 && many.gapSceneSeconds == 300 && many.gapSilenceSeconds == 60 && SuggestRules.howMany(many) == .fewer, "Fewer sets 0.55, 300 s and 60 s")
    SuggestRules.apply(.more, to: &many)
    expect(many.sensitivity == 0.30 && many.gapSceneSeconds == 60 && many.gapSilenceSeconds == 15 && SuggestRules.howMany(many) == .more, "More sets 0.30, 60 s and 15 s")
    // Stepping 0.05 at a time (as the slider does) reaches 0.55 with a tiny rounding error: still Fewer.
    many.sensitivity = 0.0; many.gapSceneSeconds = 300; many.gapSilenceSeconds = 60
    for _ in 0..<11 { many.sensitivity += 0.05 }
    expect(SuggestRules.howMany(many) == .fewer, "0.05 steps up to 0.55 show Fewer, not Custom (sensitivity \(many.sensitivity))")
    many.sensitivity = 0.56
    expect(SuggestRules.howMany(many) == .custom, "0.56 is a different value: Custom")
    SuggestRules.apply(.more, to: &many)
    many.gapSilenceSeconds = 20
    expect(SuggestRules.howMany(many) == .custom, "a value that matches no step shows Custom")
    SuggestRules.apply(.custom, to: &many)
    expect(many.gapSilenceSeconds == 20, "choosing Custom changes nothing")
    many = SuggestSettings.defaults
    expect(SuggestRules.howMany(many) == .normal && many.edgeSeconds == 10, "Reset to Defaults gives Normal and a 10 s edge")
    // An ordered set and a one-list output are refused with the fixed sentences; a plain set is not.
    var list = ChapterDocument()
    list.editions = [ChapterEdition(), ChapterEdition()]
    list.editions[1].ordered = true
    expect(SuggestRules.refusal(.set(0), in: list, format: "mkv") == nil, "a plain set can take suggestions")
    expect(SuggestRules.refusal(.set(1), in: list, format: "mkv") == SuggestRules.orderedRefusal, "an ordered set is refused")
    expect(SuggestRules.refusal(.newSet, in: list, format: "mp4") == SuggestRules.oneListSentence, "a new set in an MP4 is refused")
    for kind in ["mp3", "flac", "ogg"] { expect(SuggestRules.refusal(.newSet, in: list, format: kind) == SuggestRules.oneListSentence, "a new set in \(kind) is refused (#533)") }
    expect(SuggestRules.refusal(.set(0), in: list, format: "mp4") == nil, "the main list of an MP4 is fine")
    // The default settings round-trip through JSON and Reset to Defaults brings them back.
    let store = MemorySettings()
    var changed = SuggestSettings.defaults
    changed.sensitivity = 0.7
    SuggestSettingsStore.save(changed, to: store)
    expect(SuggestSettingsStore.load(from: store).sensitivity == 0.7, "settings are remembered")
    SuggestSettingsStore.reset(in: store)
    expect(SuggestSettingsStore.load(from: store) == SuggestSettings.defaults, "reset brings the defaults back")
    // The picture tick box (D-379): ON when nothing is saved, remembered either way, kept apart from the saved settings.
    let ticks = MemorySettings()
    expect(SuggestPicturesChoice.load(from: ticks), "the picture tick box is ON when nothing is saved")
    SuggestPicturesChoice.save(false, to: ticks)
    expect(!SuggestPicturesChoice.load(from: ticks), "an OFF choice is remembered")
    SuggestPicturesChoice.save(true, to: ticks)
    expect(SuggestPicturesChoice.load(from: ticks), "an ON choice is remembered")
    ticks.set("not a yes or no", forKey: SuggestPicturesChoice.key)
    expect(SuggestPicturesChoice.load(from: ticks), "an unreadable value gives ON")
    expect(SuggestPicturesChoice.key != SuggestSettingsStore.key, "the tick box has its own setting name")
    SuggestPicturesChoice.save(false, to: ticks)
    SuggestSettingsStore.save(.defaults, to: ticks)
    expect(!SuggestPicturesChoice.load(from: ticks), "saving the other settings leaves the tick box alone")
    SuggestSettingsStore.reset(in: ticks)
    expect(!SuggestPicturesChoice.load(from: ticks), "Reset to Defaults leaves the tick box alone")
    // The summary in the .meedyameta file (#539): keeping is OFF when nothing is saved, reading follows the existing setting (ON when nothing is saved).
    let summary = MemorySettings()
    expect(!SuggestSummaryChoice.keeps(from: summary), "keeping a summary is OFF when nothing is saved")
    expect(SuggestSummaryChoice.reads(from: summary), "reading a summary is ON when nothing is saved")
    SuggestSummaryChoice.save(true, to: summary)
    expect(SuggestSummaryChoice.keeps(from: summary), "an ON choice is remembered")
    summary.set("not a yes or no", forKey: SuggestSummaryChoice.key)
    expect(!SuggestSummaryChoice.keeps(from: summary), "an unreadable value gives OFF")
    summary.set(false, forKey: SuggestSummaryChoice.readKey)
    expect(!SuggestSummaryChoice.reads(from: summary), "reading follows the existing switch when it is off")
    SuggestSettingsStore.reset(in: summary)
    expect(!SuggestSummaryChoice.reads(from: summary), "Reset to Defaults leaves the reading switch alone")
    expect(SuggestSummaryChoice.key != SuggestSettingsStore.key, "the summary switch has its own setting name")
}

/// Checks that a locked session (one being saved) ignores changes, and how it adopts a re-read file.
@MainActor func lockedRules() {
    // A session with no real file.
    let session = make("c")
    // One edit first, so the document differs from empty.
    edit(session)
    // A copy of the document before locking (value type, so it cannot change).
    let before = session.document
    // Lock: the app does this while a save is running.
    session.lock()
    // The lock flag is set.
    expect(session.locked, "lock sets locked")
    // An undoable edit while locked...
    edit(session)
    // ...and another kind of change (adding a chapter at the start).
    session.addAtStart()
    // The document must equal the copy: both changes were refused.
    expect(session.document == before, "a change while locked altered the list")
    // Unlock.
    session.unlock()
    // The lock flag is cleared.
    expect(!session.locked, "unlock clears locked")
    // An edit after unlock...
    edit(session)
    // ...must change the document, so the failure message says the change was NOT applied.
    expect(session.document != before, "a change after unlock was not applied")

    // What a save does when the file is read again: with edits to keep, the window's list stays.
    // A raw string (#"..."#) of the JSON a helper would send: an empty document, format mkv, no problems.
    let json = #"{"document":{"editions":[]},"info":{"format":"mkv"},"problems":[]}"#
    // Decode it as the app does; try! is fine because the text is fixed.
    let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: Data(json.utf8))
    // The user's list now.
    let mine = session.document
    // Adopt the re-read file but keep the user's edits.
    session.adopt(reply, keepingEdits: true)
    // The user's list must be unchanged.
    expect(session.document == mine, "adopting the reread file with keepingEdits replaced the user's list")
    // But the file's own record of itself (what is on disk) must be updated to the re-read one.
    expect(session.fileDocument == reply.document, "the file's own list was not renewed")
    // Kept edits are still unsaved, so the session is dirty.
    expect(session.dirty, "the kept edits are still unsaved")
    // Now adopt a plain reload (not keeping edits).
    session.adopt(reply, keepingEdits: false)
    // The list must become the file's, and the session is clean.
    expect(session.document == reply.document && !session.dirty, "a plain reload did not take the file's list")
}

/// Runs the main run loop for up to the given seconds, or until the condition is true. Needed because the helper's answers are
/// delivered through the run loop, which a plain loop would starve.
/// - Parameters: seconds is the longest wait; done is polled every 50 ms and ends the wait early.
@MainActor func spin(_ seconds: Double, until done: () -> Bool = { false }) {
    // The time to give up.
    let end = Date().addingTimeInterval(seconds)
    // Run the main loop in 50 ms slices until time is up or done() says so.
    while Date() < end && !done() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Number of processes whose command line holds `word` (the fake helper below is named with a unique word).
func running(_ word: String) -> Int {
    // Run pgrep (look up processes by pattern) as a child process.
    let pgrep = Process()
    // A pipe to read its output.
    let out = Pipe()
    // pgrep lives at /usr/bin/pgrep on macOS.
    pgrep.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
    // -f matches against the whole command line, not just the program name.
    pgrep.arguments = ["-f", word]
    // Send its output to the pipe.
    pgrep.standardOutput = out
    // Run it; try? ignores a failure to start (the count is then 0).
    try? pgrep.run()
    // Read everything it printed, one process id per line.
    let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    // Wait for it to finish.
    pgrep.waitUntilExit()
    // One line per match, so the number of lines is the number of matching processes.
    return text.split(separator: "\n").count
}

/// A helper that never answers (a hung read), so closing and quitting can be tried with nothing real running.
@MainActor func stopRules() {
    // A unique word (the program's own process id) so this run's fake helpers can be counted without catching other runs.
    let word = "hungchapterhelper\(getpid())"
    // A temporary Python script named with that word.
    let script = FileManager.default.temporaryDirectory.appendingPathComponent("\(word).py")
    // The script sleeps for 120 seconds: a read that hangs. try! is fine for writing a temporary file in a check.
    try! "import time\ntime.sleep(120)\n".write(to: script, atomically: true, encoding: .utf8)
    // Remove the script at the end of the function, however it ends.
    defer { try? FileManager.default.removeItem(at: script) }
    // A target that uses the hanging script as its helper.
    let target = ChapterTarget(source: URL(fileURLWithPath: "/nonexistent/a.mkv"), purpose: .replaceFile, script: script, existing: nil)
    // The editor model.
    let model = ChapterEditorModel(target: target)
    // Open a second tab; both tabs now read through the hanging helper.
    model.openSession(at: URL(fileURLWithPath: "/nonexistent/b.mkv"))
    // The two sessions.
    let first = model.sessions[0], second = model.sessions[1]
    // Start the first tab's read as a task on the main actor; the checks below expect both tabs to be busy (reading).
    Task { @MainActor in await first.load() }
    // Wait up to 10 seconds until two helper processes exist and both tabs are busy.
    spin(10) { running(word) >= 2 && first.busy && second.busy }
    // Both tabs must be reading.
    expect(first.busy && second.busy, "both tabs are reading")
    // At least two hanging helper processes must exist.
    expect(running(word) >= 2, "the hung helpers are running")
    // A read is not a save: nothing blocks closing.
    expect(!model.anyLocked && model.lockedWhat == nil, "a read is not a save: nothing blocks closing")
    // A read alone does not stop the app quitting.
    expect(ChapterEditorModel.unsavedWork.saving == nil, "a read alone does not stop the app quitting")

    // Close This File works while only a read is running, and ends that read.
    // Close the second tab without asking.
    model.close(second, askFirst: false)
    // One tab remains.
    expect(model.sessions.count == 1, "the tab closed while it was reading")
    // Wait up to 10 seconds for its helper to disappear.
    spin(10) { running(word) <= 1 }
    // Exactly one helper must remain: the first tab's.
    expect(running(word) == 1, "closing the tab ended its helper and left the other tab's alone: \(running(word)) left")

    // A save (or the check before using the list) is what blocks, and says what it is.
    // Lock the first tab with a reason text, as a save does.
    first.lock("saving the chapters of a.mkv")
    // The editor reports something is locked.
    expect(model.anyLocked, "a save blocks closing the editor")
    // And says what it is, in words the question to the person can use.
    expect(model.lockedWhat == "saving the chapters of a.mkv", "the question says what is running: \(model.lockedWhat ?? "nil")")
    // The quit question is told the same.
    expect(ChapterEditorModel.unsavedWork.saving == "saving the chapters of a.mkv", "quitting is told what is running")
    // stopReading must leave a locked tab alone: a save must not be killed by a stop of the read.
    first.stopReading()
    // Give it a second to act, if it wrongly would.
    spin(1)
    // The helper must still be running.
    expect(running(word) == 1, "stopReading leaves a locked tab (a save) alone")
    // Unlock.
    first.unlock()
    // The reason text clears and nothing is locked.
    expect(first.lockReason == "" && !model.anyLocked, "the reason clears when the lock ends")

    // Quit Anyway: every helper is stopped, with a time limit.
    // The time before stopping.
    let before = Date()
    // Stop every helper (the Quit Anyway path).
    ChapterEditorModel.stopWorkers()
    // It must return within 5 seconds.
    expect(Date().timeIntervalSince(before) < 5, "stopping waited no longer than its limit")
    // Wait up to 10 seconds for the read to end.
    spin(10) { !first.busy }
    // No tab is busy and no hanging helper is left.
    expect(!first.busy && running(word) == 0, "the hung read ended on Quit Anyway")
    // The tab's message must say the read was stopped at the person's request.
    expect(first.message.contains("Stopped at your request"), "the stopped read says so: \(first.message)")
    // Close everything.
    model.shutdown()
}

/// One chapter for the delete checks: a start in seconds, an optional end in seconds and one name.
@MainActor func marker(_ start: Double, _ end: Double? = nil, _ name: String) -> Chapter {
    var chapter = Chapter()
    chapter.start = .nanoseconds(Int64((start * 1_000_000_000).rounded()))
    if let end { chapter.end = .nanoseconds(Int64((end * 1_000_000_000).rounded())) }
    chapter.names = [ChapterName(name: name, language: "en")]
    return chapter
}

/// A session whose first set holds `list` (one set-up step, made before the check starts).
@MainActor func session(with list: [Chapter], ordered: Bool = false, name: String) -> ChapterSession {
    let session = make(name)
    session.undoManager.beginUndoGrouping()
    session.change("Set Up") { document in
        var edition = ChapterEdition()
        edition.ordered = ordered
        edition.chapters = list
        document.editions = [edition]
    }
    session.undoManager.endUndoGrouping()
    return session
}

/// The starts, ends and first names (in nanoseconds and text) of the first set's top-level chapters, as one line.
@MainActor func shape(_ session: ChapterSession) -> String {
    session.document.editions[0].chapters.map { "\($0.start.knownNanoseconds ?? -1)|\($0.end?.knownNanoseconds.map(String.init) ?? "-")|\($0.names.first?.name ?? "")" }.joined(separator: ",")
}

/// Runs one change inside its own undo step.
@MainActor func act(_ session: ChapterSession, _ body: () -> Void) {
    session.undoManager.beginUndoGrouping()
    body()
    session.undoManager.endUndoGrouping()
}

/// Deleting chapters in a plain list closes the gap and keeps generated names in order; one Undo step (D-346, P14).
@MainActor func deleteRules() {
    let path = { (n: Int) in ChapterPath(edition: 0, chapter: [n]) }
    // The owner's case: the first chapter is at 0.083 s, the second at 1.626 s. Deleting the first moves the second back to 0.083 s.
    var s = session(with: [marker(0.083, nil, "Chapter 1"), marker(1.626, nil, "Chapter 2"), marker(5, nil, "Chapter 3")], name: "d1")
    s.undoManager.beginUndoGrouping(); s.remove(path(0)); s.undoManager.endUndoGrouping()
    expect(shape(s) == "83000000|-|Chapter 1,5000000000|-|Chapter 2", "first deleted: the next one starts at 0.083 s and the names count again: \(shape(s))")
    expect(s.undoManager.undoActionName == "Remove Chapter", "the step is named Remove Chapter")
    // One Undo restores starts and names, one Redo repeats the removal.
    s.undoManager.undo()
    expect(shape(s) == "83000000|-|Chapter 1,1626000000|-|Chapter 2,5000000000|-|Chapter 3", "undo restores starts and names: \(shape(s))")
    expect(s.undoManager.undoActionName == "Set Up", "one Undo undid only the removal")
    s.undoManager.redo()
    expect(shape(s) == "83000000|-|Chapter 1,5000000000|-|Chapter 2", "redo repeats the removal")
    // Middle: the explicit end of the one before stays and meets the moved start.
    s = session(with: [marker(0, 10, "Chapter 1"), marker(10, 20, "Chapter 2"), marker(20, 30, "Chapter 3")], name: "d2")
    act(s) { s.remove(path(1)) }
    expect(shape(s) == "0|10000000000|Chapter 1,10000000000|30000000000|Chapter 2", "middle deleted: no gap, own end kept: \(shape(s))")
    // Last: the one before runs to the end (its end is cleared).
    s = session(with: [marker(0, 10, "Chapter 1"), marker(10, 20, "Chapter 2"), marker(20, 30, "Chapter 3")], name: "d3")
    act(s) { s.remove(path(2)) }
    expect(shape(s) == "0|10000000000|Chapter 1,10000000000|-|Chapter 2", "last deleted: the previous one runs to the end: \(shape(s))")
    // Several at once (one step): the first and third of four, then two neighbours.
    s = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2"), marker(20, nil, "Chapter 3"), marker(30, nil, "Chapter 4")], name: "d4")
    s.undoManager.beginUndoGrouping(); s.remove(chapters: [path(0), path(2)]); s.undoManager.endUndoGrouping()
    expect(shape(s) == "0|-|Chapter 1,20000000000|-|Chapter 2", "first and third deleted: \(shape(s))")
    expect(s.undoManager.undoActionName == "Remove 2 Chapters", "several are one named step")
    s.undoManager.undo()
    expect(s.document.editions[0].chapters.count == 4 && s.undoManager.undoActionName == "Set Up", "one Undo brings all four back")
    act(s) { s.remove(chapters: [path(1), path(2)]) }
    expect(shape(s) == "0|-|Chapter 1,10000000000|-|Chapter 2", "two neighbours deleted: the next takes the first one's start: \(shape(s))")
    // Zero-padded generated names stay padded when they are counted again (#542 item 4).
    s = session(with: [marker(0, nil, "Chapter 01"), marker(10, nil, "Chapter 02"), marker(20, nil, "Chapter 03")], name: "d4pad")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "0|-|Chapter 01,20000000000|-|Chapter 02", "padding is kept: \(shape(s))")
    expect(ChapterListRules.renumberedName("Chapter 007", to: 8) == "Chapter 008" && ChapterListRules.renumberedName("Intro", to: 2) == "Intro", "the pure renumbering keeps width and leaves other names")
    // The default name for a new chapter follows the style of its list: plain numbers stay plain, padded or empty lists get two digits.
    // Adding a chapter counts generated names again, but leaves a list alone when one name was written by the person.
    let addedAll = ChapterListRules.renumbered([marker(0, nil, "Chapter 1"), marker(5, nil, "Chapter 2"), marker(10, nil, "Chapter 2"), marker(20, nil, "Chapter 3")], plain: true)
    expect(addedAll.map { $0.firstName } == ["Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"], "add: generated names count again")
    expect(ChapterListRules.renumbered([marker(0, nil, "Intro"), marker(5, nil, "Chapter 1"), marker(9, nil, "Chapter 1")], plain: true).map { $0.firstName } == ["Intro", "Chapter 1", "Chapter 1"], "add: a written name leaves the list alone")
    expect(ChapterListRules.defaultName(number: 2, among: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2")]) == "Chapter 2", "plain list gets a plain name")
    expect(ChapterListRules.defaultName(number: 2, among: [marker(0, nil, "Chapter 01")]) == "Chapter 02" && ChapterListRules.defaultName(number: 3, among: []) == "Chapter 03" && ChapterListRules.defaultName(number: 2, among: [marker(0, nil, "Intro")]) == "Chapter 02", "padded, empty and unnumbered lists get two digits")
    // Custom names are not touched.
    s = session(with: [marker(0, nil, "Intro"), marker(10, nil, "Verse"), marker(20, nil, "Outro")], name: "d5")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "0|-|Verse,20000000000|-|Outro", "custom names stay: \(shape(s))")
    // Mixed names (one custom) are not touched either, and neither is a name like "Chapter 2b".
    s = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Intro"), marker(20, nil, "Chapter 3")], name: "d6")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "0|-|Intro,20000000000|-|Chapter 3", "mixed names stay: \(shape(s))")
    s = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2b")], name: "d7")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "0|-|Chapter 2b", "a name that is not exactly Chapter N is custom: \(shape(s))")
    // An ordered set is only cut: times and names stay as they were.
    s = session(with: [marker(0, 10, "Chapter 1"), marker(10, 20, "Chapter 2"), marker(20, 30, "Chapter 3")], ordered: true, name: "d8")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "10000000000|20000000000|Chapter 2,20000000000|30000000000|Chapter 3", "ordered set untouched: \(shape(s))")
    // A linked chapter in the list keeps the list as it is too.
    var linked = marker(10, nil, "Chapter 2")
    linked.segmentUid = "aabbccdd"
    s = session(with: [marker(0, nil, "Chapter 1"), linked], name: "d9")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "10000000000|-|Chapter 2", "linked list untouched: \(shape(s))")
    // Sub-chapters: a list inside a chapter follows the same rules and does not touch the top level.
    var parent = marker(0, nil, "Chapter 1")
    parent.children = [marker(1, nil, "Chapter 1"), marker(2, nil, "Chapter 2")]
    s = session(with: [parent, marker(10, nil, "Chapter 2")], name: "d10")
    act(s) { s.remove(ChapterPath(edition: 0, chapter: [0, 0])) }
    expect(s.document.editions[0].chapters[0].children.map { $0.start.knownNanoseconds ?? -1 } == [1_000_000_000] && shape(s) == "0|-|Chapter 1,10000000000|-|Chapter 2", "sub-list closes its own gap only")
    // A deleted chapter's own sub-chapters go with it.
    s = session(with: [parent, marker(10, nil, "Chapter 2")], name: "d11")
    act(s) { s.remove(path(0)) }
    expect(shape(s) == "0|-|Chapter 1" && s.document.editions[0].chapters[0].children.isEmpty, "children go with the deleted chapter: \(shape(s))")
    // A path that does not exist changes nothing and makes no step.
    s = session(with: [marker(0, nil, "Chapter 1")], name: "d12")
    act(s) { s.remove(path(7)) }
    expect(shape(s) == "0|-|Chapter 1" && s.undoManager.undoActionName != "Remove Chapter", "a missing path changes nothing: \(shape(s)) \(s.undoManager.undoActionName)")
}

/// "Use These Chapters" shows the "Some chapter details would not be kept" box unless every lost item is cosmetic (D-347, P15).
@MainActor func lossRules() {
    // The item the worker lists for chapters read from Matroska: cosmetic.
    let ids = LossItem(itemID: "chapter-ids", kind: "chapter-ids", detail: "Chapter IDs", severity: .cosmetic)
    // A picture loss rated as more than cosmetic (the worker rates chapter pictures cosmetic today; this stands in for a picture loss that is not).
    let picture = LossItem(itemID: "chapter-pictures", kind: "chapter-pictures", detail: "Chapter picture", severity: .playback)
    // A loss with a severity word this app does not know: counted as playback, so it must ask.
    let unknown = LossItem(itemID: "chapter-new", kind: "chapter-new", detail: "New kind", severity: LossSeverity(worker: "mystery"))
    expect(!ChapterSession.needsLossBox([ids]), "only Chapter IDs not kept: no box")
    expect(ChapterSession.needsLossBox([ids, picture]), "cosmetic plus a picture loss: the box shows")
    expect(!ChapterSession.needsLossBox([]), "nothing lost: no box")
    expect(ChapterSession.needsLossBox([unknown]), "unknown severity: the box shows")
    expect(ChapterSession.needsLossBox([ids, unknown]), "cosmetic plus unknown severity: the box shows")
    expect(!ChapterSession.needsLossBox([ids, ids]), "several cosmetic items: no box")
    expect(!ChapterSession.needsLossBox([ids], purpose: .newOutput("MP4")), "use chapters: only cosmetic items, no box")
    expect(ChapterSession.needsLossBox([ids], purpose: .replaceFile), "save in place (replacing the file): even cosmetic items show the box")
    expect(ChapterSession.needsLossBox([ids, ids], purpose: .replaceFile), "save in place: several cosmetic items show the box")
    expect(!ChapterSession.needsLossBox([], purpose: .replaceFile), "save in place: nothing lost, no box")
    expect(ChapterSession.needsLossBox([picture], purpose: .newOutput("MP4")), "use chapters: a real loss still shows the box")
}

/// The sweep of old picture folders never removes the folder of a tab that is still open, however old it is.
@MainActor func sweepRules() {
    // The file manager.
    let manager = FileManager.default
    // An open session (optional, so it can be dropped later).
    var session: ChapterSession? = make("open")
    // Its folder for extracted chapter pictures.
    let folder = session!.pictureFolder
    // Create that folder on disk.
    try? manager.createDirectory(at: folder, withIntermediateDirectories: true)
    // Another picture folder for an id no tab has open (a stray left by an earlier run).
    let stray = ChapterPictureFolder.make(for: UUID())
    // Create it on disk.
    try? manager.createDirectory(at: stray, withIntermediateDirectories: true)
    // Three days ago.
    let old = Date().addingTimeInterval(-3 * 86_400)
    // Set both folders' modification dates to three days ago, so both look old.
    for url in [folder, stray] { try? manager.setAttributes([.modificationDate: old], ofItemAtPath: url.path) }
    // Run the sweep that removes old picture folders.
    ChapterPictureFolder.sweepOld()
    // The open tab's folder must survive.
    expect(manager.fileExists(atPath: folder.path), "the folder of an open tab survives the sweep")
    // The stray one must be removed.
    expect(!manager.fileExists(atPath: stray.path), "a folder nobody has open is swept once it is a day old")
    // Close the tab (drop the only reference).
    session = nil
    // Freeing the session must remove its folder.
    expect(!manager.fileExists(atPath: folder.path), "closing the tab removes its folder")
}

/// Renaming a chapter from the list: only the main name changes, one Undo step, locked and read-only refuse (build 84, P16).
@MainActor func renameRules() {
    let path = ChapterPath(edition: 0, chapter: [0])
    var s = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2")], name: "r1")
    // Two names in two languages: the main one changes, the French one does not.
    act(s) { s.change("Add French") { $0.update(path) { $0.names.append(ChapterName(name: "Chapitre 1", language: "fr")) } } }
    act(s) { s.rename(path, to: "Opening") }
    var names = s.document.editions[0].chapters[0].names
    expect(names.map { $0.name } == ["Opening", "Chapitre 1"] && names.map { $0.language } == ["en", "fr"], "only the main name changed: \(names)")
    expect(s.document.editions[0].chapters[1].names.first?.name == "Chapter 2", "the other chapter is untouched")
    expect(s.undoManager.undoActionName == "Rename", "the step is named Rename")
    // One Undo and one Redo.
    s.undoManager.undo()
    expect(s.document.editions[0].chapters[0].names.map { $0.name } == ["Chapter 1", "Chapitre 1"], "one Undo puts the old name back")
    s.undoManager.redo()
    expect(s.document.editions[0].chapters[0].names.first?.name == "Opening", "one Redo renames again")
    // Build 84 review (P16): an open name box is closed whenever the list changes, so a late commit cannot rename another chapter.
    s.beginRename(path)
    expect(s.renaming == path, "the name box opens")
    act(s) { s.change("Add French again") { $0.update(path) { $0.names.append(ChapterName(name: "Autre", language: "de")) } } }
    expect(s.renaming == nil, "a change to the list closes the name box")
    s.beginRename(path)
    s.undoManager.undo()
    expect(s.renaming == nil, "Undo closes the name box")
    s.beginRename(path)
    s.undoManager.redo()
    expect(s.renaming == nil, "Redo closes the name box")
    let gone = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2")], name: "r0")
    gone.beginRename(path)
    act(gone) { gone.remove(chapters: [path]) }
    expect(gone.renaming == nil, "deleting closes the name box")
    // The same name makes no Undo step.
    act(s) { s.rename(path, to: "Opening") }
    // (checked on a fresh list: renaming to the name it already has leaves the document and the Undo history as they were)
    let same = session(with: [marker(0, nil, "Chapter 1")], name: "r1b")
    let before = same.document
    let steps = same.undoManager.undoActionName
    same.rename(path, to: "Chapter 1") // no undo group around it: a step would be recorded outside any group and fail
    expect(same.document == before && same.undoManager.undoActionName == steps, "an unchanged name changes nothing and makes no step")
    // An empty name is kept as typed (the name boxes allow it); whitespace is kept as typed too.
    s = session(with: [marker(0, nil, "Chapter 1")], name: "r2")
    act(s) { s.rename(path, to: "") }
    expect(s.document.editions[0].chapters[0].names.first?.name == "", "an empty name is allowed, as in the name boxes")
    act(s) { s.rename(path, to: "  Intro ") }
    expect(s.document.editions[0].chapters[0].names.first?.name == "  Intro ", "text is kept as typed, as in the name boxes")
    // A chapter with no names gets one; a set can be renamed too.
    var bare = Chapter(); bare.start = .nanoseconds(0)
    s = session(with: [bare], name: "r3")
    act(s) { s.rename(path, to: "First") }
    names = s.document.editions[0].chapters[0].names
    expect(names.count == 1 && names[0].name == "First", "a chapter with no names gets one: \(names)")
    act(s) { s.rename(ChapterPath(edition: 0), to: "Main cut") }
    expect(s.document.editions[0].names.first?.name == "Main cut", "a set is renamed")
    // Pure rule: with an empty first name the first non-empty one is the main name.
    let rule = ChapterListRules.renamed([ChapterName(name: "", language: "en"), ChapterName(name: "Kapitel", language: "de")], to: "X")
    expect(rule.map { $0.name } == ["", "X"], "the shown (first non-empty) name is the one renamed: \(rule)")
    // A "Chapter N" list that is renamed stops being all generated names, so a later delete does not count again (D-346).
    s = session(with: [marker(0, nil, "Chapter 1"), marker(10, nil, "Chapter 2"), marker(20, nil, "Chapter 3")], name: "r4")
    act(s) { s.rename(ChapterPath(edition: 0, chapter: [1]), to: "Middle") }
    act(s) { s.remove(ChapterPath(edition: 0, chapter: [0])) }
    expect(shape(s) == "0|-|Middle,20000000000|-|Chapter 3", "after a rename the names are no longer counted again: \(shape(s))")
    // Locked list: refused. Read-only (linked) set: refused.
    s = session(with: [marker(0, nil, "Chapter 1")], name: "r5")
    s.lock("saving")
    act(s) { s.rename(path, to: "Nope") }
    expect(s.document.editions[0].chapters[0].names.first?.name == "Chapter 1", "a locked list refuses a rename")
    s.unlock()
    act(s) { s.rename(ChapterPath(edition: 0, chapter: [5]), to: "Ghost") }
    expect(shape(s) == "0|-|Chapter 1", "a row that does not exist changes nothing")
    s.beginRename(path)
    expect(s.renaming == path, "beginRename starts the in-place edit on an editable row")
}

/// D-369: the missing ends of a remux editor's list are filled from the next start; an in-place edit's are not.
@MainActor func endsRules() {
    // One text of a list: start|end per chapter, "-" for no end, children in brackets.
    func text(_ list: [Chapter]) -> String {
        list.map { "\($0.start.knownNanoseconds ?? -1)|\($0.end?.knownNanoseconds.map(String.init) ?? "-")" + ($0.children.isEmpty ? "" : "[" + text($0.children) + "]") }.joined(separator: ",")
    }
    // Starts without ends: each takes the next start, the last stays open.
    expect(text(ChapterListRules.fillingEnds([marker(0, nil, "a"), marker(10, nil, "b"), marker(20, nil, "c")])) == "0|10000000000,10000000000|20000000000,20000000000|-", "plain starts")
    // Mixed: an end kept (gap), an end kept (overlap), one filled.
    expect(text(ChapterListRules.fillingEnds([marker(0, 5, "a"), marker(10, 30, "b"), marker(20, nil, "c"), marker(40, nil, "d")])) == "0|5000000000,10000000000|30000000000,20000000000|40000000000,40000000000|-", "mixed")
    // A same-time or earlier next start is not used.
    expect(text(ChapterListRules.fillingEnds([marker(10, nil, "a"), marker(10, nil, "b")])) == "10000000000|-,10000000000|-", "equal starts")
    // Sub-chapters are matched among themselves; the last sub-chapter stays open even though the parent has a next sibling.
    var parent = marker(0, nil, "p"); parent.children = [marker(0, nil, "x"), marker(4, nil, "y")]
    expect(text(ChapterListRules.fillingEnds([parent, marker(10, nil, "q")])) == "0|10000000000[0|4000000000,4000000000|-],10000000000|-", "sub-chapters")
    // D-382: with the file's end given, the last chapter runs to the end of the file (and only when that is later than its start).
    expect(text(ChapterListRules.fillingEnds([marker(0, nil, "a"), marker(10, nil, "b")], lastEnd: 30_000_000_000)) == "0|10000000000,10000000000|30000000000", "last chapter ends at the file end")
    expect(text(ChapterListRules.fillingEnds([marker(0, nil, "a"), marker(10, 20, "b")], lastEnd: 30_000_000_000)) == "0|10000000000,10000000000|20000000000", "an end the last chapter has is kept")
    expect(text(ChapterListRules.fillingEnds([marker(0, nil, "a"), marker(40, nil, "b")], lastEnd: 30_000_000_000)) == "0|40000000000,40000000000|-", "a start after the file end is not given an earlier end")
    // The last sub-chapter ends where its parent ends.
    var endParent = marker(0, nil, "p"); endParent.children = [marker(0, nil, "x"), marker(4, nil, "y")]
    expect(text(ChapterListRules.fillingEnds([endParent, marker(10, nil, "q")], lastEnd: 30_000_000_000)) == "0|10000000000[0|4000000000,4000000000|10000000000],10000000000|30000000000", "sub-chapters end at the parent end")
    // An ordered set is untouched by the document rule.
    var document = ChapterDocument()
    var ordered = ChapterEdition(); ordered.ordered = true; ordered.chapters = [marker(0, nil, "a"), marker(10, nil, "b")]
    var plain = ChapterEdition(); plain.chapters = [marker(0, nil, "a"), marker(10, nil, "b")]
    document.editions = [ordered, plain]
    let filled = ChapterListRules.filledEnds(in: document)
    expect(text(filled.editions[0].chapters) == "0|-,10000000000|-", "an ordered set was changed")
    expect(text(filled.editions[1].chapters) == "0|10000000000,10000000000|-", "a plain set was not filled")
    // Through the session. The file's reply holds starts only.
    let data = try! JSONEncoder().encode(document)
    let json = "{\"document\":" + String(decoding: data, as: UTF8.self) + ",\"info\":{\"format\":\"mkv\"},\"problems\":[]}"
    let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: Data(json.utf8))
    // In place: nothing filled.
    let inPlace = make("ends-in-place")
    inPlace.adopt(reply)
    expect(text(inPlace.document.editions[1].chapters) == "0|-,10000000000|-", "an in-place edit was filled")
    // New output: filled, not dirty, and Undo has nothing to remove.
    let output = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/ends-out.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    output.undoManager.groupsByEvent = false
    output.adopt(reply)
    expect(text(output.document.editions[1].chapters) == "0|10000000000,10000000000|-", "a new output was not filled")
    expect(!output.dirty, "the filled list counts as changed")
    expect(!output.undoManager.canUndo, "the filled ends are an undo step")
    // Chapters chosen earlier are shown as they were chosen, not refilled.
    let earlier = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/ends-earlier.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"), starting: document)
    earlier.adopt(reply)
    expect(text(earlier.document.editions[1].chapters) == "0|-,10000000000|-", "earlier chosen chapters were refilled")
}

/// D-394: very short chapters in which every picture is blank are removed, and nothing else is.
@MainActor func blankRules() {
    // A chapter with a uid (the worker's ids), a start, an end and a name.
    func numbered(_ uid: UInt64, _ start: Double, _ end: Double?, _ name: String) -> Chapter {
        var chapter = marker(start, end, name)
        chapter.uid = uid
        return chapter
    }
    // One text of a list: start|end|name per chapter (milliseconds).
    func text(_ list: [Chapter]) -> String {
        list.map { "\(($0.start.knownNanoseconds ?? -1) / 1_000_000)|\($0.end?.knownNanoseconds.map { String($0 / 1_000_000) } ?? "-")|\($0.firstName)" }.joined(separator: ",")
    }
    // The first chapter: the next one starts at 0.
    var list = [numbered(1, 0, 1.6, "Chapter 1"), numbered(2, 1.6, 20, "Chapter 2"), numbered(3, 20, nil, "Chapter 3")]
    var result = ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5)
    expect(text(result.chapters) == "0|20000|Chapter 1,20000|-|Chapter 2", "first chapter removed: next starts at 0 and names count again, got \(text(result.chapters))")
    expect(result.removed.count == 1 && result.removedEnds == [1_600_000_000], "the removed chapter and its end are reported")
    expect(ChapterListRules.blankSentence(result) == "Removed 1 blank chapter, 0:00 to 0:01.6, because every picture in it was blank. Undo puts it back.", "the plain sentence, got \(ChapterListRules.blankSentence(result))")
    // A middle chapter: the one before it is lengthened to the removed end.
    list = [numbered(1, 0, 10, "Chapter 1"), numbered(2, 10, 12, "Chapter 2"), numbered(3, 12, 30, "Chapter 3")]
    result = ChapterListRules.removingBlank(chapters: list, blankIds: [2], limit: 5)
    expect(text(result.chapters) == "0|12000|Chapter 1,12000|30000|Chapter 2", "middle chapter removed: the previous one is lengthened, got \(text(result.chapters))")
    // The last chapter, with no end: the one before runs to the end of the file.
    list = [numbered(1, 0, 10, "Chapter 1"), numbered(2, 10, nil, "Chapter 2")]
    result = ChapterListRules.removingBlank(chapters: list, blankIds: [2], limit: 5, fileEnd: 13_000_000_000)
    expect(text(result.chapters) == "0|13000|Chapter 1", "last chapter removed: the previous one runs to the file end, got \(text(result.chapters))")
    // Too long for the limit: kept. Exactly at the limit: removed. Limit 0: off. Not reported: kept.
    list = [numbered(1, 0, 6, "Chapter 1"), numbered(2, 6, 30, "Chapter 2")]
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5).removed.isEmpty, "a chapter longer than the limit is kept")
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 6).removed.count == 1, "a chapter exactly at the limit may go")
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 0).removed.isEmpty, "limit 0 is off")
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [9], limit: 30).removed.isEmpty, "an unreported chapter is kept")
    // Renamed, picture chosen by the person, edited by hand, with sub-chapters, hidden, linked: all kept.
    list = [numbered(1, 0, 2, "Opening"), numbered(2, 2, 30, "Chapter 2")]
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5).removed.isEmpty, "a renamed chapter is kept")
    list = [numbered(1, 0, 2, "Chapter 1"), numbered(2, 2, 30, "Chapter 2")]
    list[0].picture = ChapterPicture(sha256: "x", width: 1, height: 1, bytes: 1, origin: "file", label: "")
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5).removed.isEmpty, "a chapter with a picture the person chose is kept")
    list[0].picture = ChapterPicture(sha256: "x", width: 1, height: 1, bytes: 1, origin: "automatic", label: "")
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5).removed.count == 1, "a chapter with only an automatic picture may go")
    list[0].picture = nil
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5, keeping: [1]).removed.isEmpty, "a chapter made or edited by hand is kept")
    var parent = list
    parent[0].children = [numbered(5, 0, 1, "Chapter 1")]
    expect(ChapterListRules.removingBlank(chapters: parent, blankIds: [1, 5], limit: 5).removed.isEmpty, "a chapter with sub-chapters, and its sub-chapters, are left")
    var hidden = list
    hidden[0].hidden = true
    expect(ChapterListRules.removingBlank(chapters: hidden, blankIds: [1], limit: 5).removed.isEmpty, "a hidden chapter is kept")
    var linked = list
    linked[1].segmentUid = "ab"
    expect(ChapterListRules.removingBlank(chapters: linked, blankIds: [1], limit: 5).removed.isEmpty, "a linked list is left alone")
    // The list never ends up empty.
    list = [numbered(1, 0, 2, "Chapter 1"), numbered(2, 2, 4, "Chapter 2")]
    expect(ChapterListRules.removingBlank(chapters: list, blankIds: [1, 2], limit: 5).removed.isEmpty, "a list is never emptied")
    // Two blank chapters in a row at the front: the next starts at 0, with no gap.
    list = [numbered(1, 0, 1, "Chapter 1"), numbered(2, 1, 2, "Chapter 2"), numbered(3, 2, 20, "Chapter 3")]
    result = ChapterListRules.removingBlank(chapters: list, blankIds: [1, 2], limit: 5)
    expect(text(result.chapters) == "0|20000|Chapter 1", "two blank chapters at the front, got \(text(result.chapters))")
    // The owner's real shape: chapter 1 is 0 to 1.626 and blank, then 11 more; afterwards 11 chapters starting at 0.
    list = [numbered(1, 0, 1.626, "Chapter 01")]
    for number in 2...12 { list.append(numbered(UInt64(number), 1.626 + Double(number - 2) * 60, nil, String(format: "Chapter %02d", number))) }
    result = ChapterListRules.removingBlank(chapters: list, blankIds: [1], limit: 5, fileEnd: 700_000_000_000)
    expect(result.chapters.count == 11, "owner's case: 11 chapters are left, got \(result.chapters.count)")
    expect(result.chapters.first?.start.knownNanoseconds == 0, "owner's case: the list starts at 0")
    expect(result.chapters.first?.firstName == "Chapter 01" && result.chapters.last?.firstName == "Chapter 11", "owner's case: names count again keeping two digits")
    // The setting: 5 when nothing is saved, held to 0 to 30, an unreadable value gives 5.
    let store = MemorySettings()
    expect(ChapterPictureSettings.blankLimit(in: store) == 5, "the blank-chapter limit is 5 when nothing is saved")
    store.set(0, forKey: ChapterPictureSettings.blankKey)
    expect(ChapterPictureSettings.blankLimit(in: store) == 0, "0 is remembered (off)")
    store.set(99, forKey: ChapterPictureSettings.blankKey)
    expect(ChapterPictureSettings.blankLimit(in: store) == 30, "a value above 30 is held at 30")
    store.set(-4, forKey: ChapterPictureSettings.blankKey)
    expect(ChapterPictureSettings.blankLimit(in: store) == 0, "a value below 0 is held at 0")
    store.set("many", forKey: ChapterPictureSettings.blankKey)
    expect(ChapterPictureSettings.blankLimit(in: store) == 5, "an unreadable value gives 5")
    // Through a session opened on a file's own chapters: ONE undo step, and a chapter the person changed is kept.
    var document = ChapterDocument()
    var edition = ChapterEdition()
    edition.chapters = [numbered(1, 0, 1.6, "Chapter 1"), numbered(2, 1.6, 20, "Chapter 2"), numbered(3, 20, 40, "Chapter 3")]
    document.editions = [edition]
    let json = "{\"document\":" + String(decoding: try! JSONEncoder().encode(document), as: UTF8.self) + ",\"info\":{\"format\":\"mkv\"},\"problems\":[]}"
    let reply = try! JSONDecoder().decode(ChapterReadReply.self, from: Data(json.utf8))
    let output = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/blank-out.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    output.undoManager.groupsByEvent = false
    output.adopt(reply)
    var said: String?
    act(output) { said = output.removeBlankChapters(ids: [1]) }
    expect(said?.hasPrefix("Removed 1 blank chapter") == true, "the session says what it removed, got \(said ?? "nothing")")
    expect(output.document.editions[0].chapters.count == 2 && output.document.editions[0].chapters[0].start.knownNanoseconds == 0, "the session removed the first chapter and the next starts at 0")
    output.undoManager.undo()
    expect(output.document.editions[0].chapters.count == 3, "one Undo puts the chapter back")
    // After Undo the same chapter is not removed again: not by a second Generate, and not when the editor is reopened.
    var again: String?
    act(output) { again = output.removeBlankChapters(ids: [1]) }
    expect(again == nil && output.document.editions[0].chapters.count == 3, "after Undo a second Generate leaves the chapter")
    let reopened = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/blank-out.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"), blankMemory: output.blankMemory)
    reopened.undoManager.groupsByEvent = false
    reopened.adopt(reply)
    var reopenedSaid: String?
    act(reopened) { reopenedSaid = reopened.removeBlankChapters(ids: [1]) }
    expect(reopenedSaid == nil && reopened.document.editions[0].chapters.count == 3, "after Undo a reopened editor leaves the chapter")
    // Redo forgets the memory (the person wanted it removed), so it is also true that the memory is only the undone ids.
    expect(output.blankMemory.undone == [1], "the undone id is remembered")
    // A session that never had the removal undone (its own memory) still removes it.
    let fresh = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/blank-fresh.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    fresh.undoManager.groupsByEvent = false
    fresh.adopt(reply)
    var freshSaid: String?
    act(fresh) { freshSaid = fresh.removeBlankChapters(ids: [1]) }
    expect(freshSaid != nil, "another file's memory is separate")
    // In-place edits are never touched.
    let inPlace = make("blank-in-place")
    inPlace.adopt(reply)
    var inPlaceSaid: String?
    act(inPlace) { inPlaceSaid = inPlace.removeBlankChapters(ids: [1]) }
    expect(inPlaceSaid == nil && inPlace.document.editions[0].chapters.count == 3, "an in-place edit is never changed")
    // Undo then Redo: the removal is back and the memory forgets the id.
    fresh.undoManager.undo()
    expect(fresh.blankMemory.undone == [1], "Undo remembers the chapter")
    fresh.undoManager.redo()
    expect(fresh.document.editions[0].chapters.count == 2 && fresh.blankMemory.undone.isEmpty, "Redo removes it again and forgets the memory")
    // A chapter the person changed since the file was read is never removed.
    let edited = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/blank-edited.mkv"), purpose: .newOutput("MKV"), script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    edited.undoManager.groupsByEvent = false
    edited.adopt(reply)
    act(edited) { edited.change("Shorten") { $0.editions[0].chapters[0].end = .nanoseconds(1_500_000_000) } }
    var editedSaid: String?
    act(edited) { editedSaid = edited.removeBlankChapters(ids: [1]) }
    expect(editedSaid == nil, "a chapter the person changed is kept")
}

/// The remux picture folder: `preserve` copies the pictures a chapter list uses and names the folder, `restore` puts them back into an
/// editor folder without overwriting, and `release` removes only a remux-* folder under the pictures root (#553 item 3).
@MainActor func folderRules() {
    let manager = FileManager.default
    // An editor session's folder with two pictures in it (one used by the chapters, one not).
    let editor = ChapterPictureFolder.make(for: UUID())
    try? manager.createDirectory(at: editor, withIntermediateDirectories: true)
    try? Data("used".utf8).write(to: editor.appendingPathComponent("aaa.jpg"))
    try? Data("spare".utf8).write(to: editor.appendingPathComponent("bbb.jpg"))
    // A chapter that uses only the first picture.
    var chapter = marker(0, nil, "One")
    chapter.picture = ChapterPicture(sha256: "aaa", width: 10, height: 10, bytes: 4, origin: "file", label: "x")
    var document = ChapterDocument()
    var edition = ChapterEdition()
    edition.chapters = [chapter]
    document.editions = [edition]
    // Preserve: a new remux-* folder holds the used picture only, and the list names it.
    guard let kept = ChapterPictureFolder.preserve(document, from: editor), let folder = ChapterPictureFolder.folder(of: kept) else {
        expect(false, "preserve gave no folder"); try? manager.removeItem(at: editor); return
    }
    expect(folder.lastPathComponent.hasPrefix(ChapterPictureFolder.remuxPrefix), "the kept folder is a remux-* folder")
    expect(manager.fileExists(atPath: folder.appendingPathComponent("aaa.jpg").path), "the used picture was copied")
    expect(!manager.fileExists(atPath: folder.appendingPathComponent("bbb.jpg").path), "a picture no chapter uses was not copied")
    // A missing picture makes preserve refuse and leave no part-made folder behind.
    try? manager.removeItem(at: editor.appendingPathComponent("aaa.jpg"))
    expect(ChapterPictureFolder.preserve(document, from: editor) == nil, "preserve refuses when a picture is missing")
    // Restore: the picture comes back into an empty editor folder, and a file already there is left alone.
    let other = ChapterPictureFolder.make(for: UUID())
    ChapterPictureFolder.restore(kept, into: other)
    expect(manager.fileExists(atPath: other.appendingPathComponent("aaa.jpg").path), "restore puts the picture back")
    try? Data("changed".utf8).write(to: other.appendingPathComponent("aaa.jpg"))
    ChapterPictureFolder.restore(kept, into: other)
    expect((try? String(contentsOf: other.appendingPathComponent("aaa.jpg"))) == "changed", "restore leaves a file that is already there")
    // Release: the remux folder goes; an editor folder (no remux- prefix) and a folder elsewhere are never removed.
    ChapterPictureFolder.release(other)
    expect(manager.fileExists(atPath: other.path), "release never removes a folder without the remux- name")
    let outside = manager.temporaryDirectory.appendingPathComponent(ChapterPictureFolder.remuxPrefix + UUID().uuidString, isDirectory: true)
    try? manager.createDirectory(at: outside, withIntermediateDirectories: true)
    ChapterPictureFolder.release(outside)
    expect(manager.fileExists(atPath: outside.path), "release never removes a remux-* folder outside the pictures root")
    ChapterPictureFolder.release(folder)
    expect(!manager.fileExists(atPath: folder.path), "release removes the remux folder")
    // Tidy the test's own folders.
    for url in [editor, other, outside] { try? manager.removeItem(at: url) }
}

/// Entry point: runs the scenario named by the first command-line word (undo, generate, locked, stop or sweep), prints PASSED or
/// FAILED, and exits with status 0 or 1.
@MainActor func run() {
    // No word means empty text, which falls to the default case below.
    switch CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "" {
    case "undo": undoRules()
    case "generate": generateRules()
    case "suggest": suggestRules()
    case "locked": lockedRules()
    case "stop": stopRules()
    case "sweep": sweepRules()
    case "delete": deleteRules()
    case "rename": renameRules()
    case "losses": lossRules()
    case "ends": endsRules()
    case "blank": blankRules()
    case "folders": folderRules()
    // An unknown word is itself a failure.
    default: expect(false, "unknown mode")
    }
    // Print the verdict the calling test looks for.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit with status 1 on any failure.
    exit(failures == 0 ? 0 : 1)
}
// Start run() on the main actor without an await (top-level code in main.swift is already on the main thread).
MainActor.assumeIsolated { run() }
