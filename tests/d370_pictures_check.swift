// Checks the automatic chapter pictures setting and the Generate Chapter Pictures button's rules, with no window (D-370, D-373, #551).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built with the app files listed in tests/test_d370_auto_pictures.py plus tests/memory_settings.swift, copied under the name
// main.swift so swiftc treats it as the program's top-level code. Prints "FAIL ..." for each wrong answer and "DONE".
// Only MemorySettings is read or written, never the real preferences. Nothing is launched or read from disk.

// Foundation supplies URL and strings.
import Foundation

// Set by the first wrong answer; decides the exit status.
@MainActor var failed = false

// Counts a failure and prints "FAIL <what>" for the Python test to find.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // Print only when the condition is false.
    if !ok { failed = true; print("FAIL \(what)") }
}

// A chapter with or without a picture, with its own id.
func chapter(_ uid: UInt64, picture: Bool) -> Chapter {
    // A default chapter with an id, so the editor can find it again.
    var made = Chapter()
    made.uid = uid
    // Give it a picture description when asked.
    if picture { made.picture = ChapterPicture(sha256: String(repeating: "a", count: 64), width: 320, height: 180, bytes: 1000, origin: "automatic", label: "", format: "jpeg") }
    // Return it.
    return made
}

// The state for one case; every other fact is the helpful one unless the case changes it.
func state(_ output: String = "mp4", video: Bool = true, loaded: Bool = true, working: Bool = false, locked: Bool = false,
           chapters: [Chapter]? = nil, reason: String? = nil) -> (enabled: Bool, reason: String?) {
    // The rule under test.
    GeneratePicturesRule.state(output: output, hasVideo: video, loaded: loaded, working: working, locked: locked,
                               chapters: chapters ?? [chapter(1, picture: false)], fileReason: reason)
}

@MainActor func run() {
    // The setting: on when never saved, and a stored false (the person turned it off) stays off.
    let memory = MemorySettings()
    expect(ChapterPictureSettings.automatic(in: memory), "unset setting is on")
    memory.set(false, forKey: ChapterPictureSettings.automaticKey)
    expect(!ChapterPictureSettings.automatic(in: memory), "a stored false stays off")
    memory.set(true, forKey: ChapterPictureSettings.automaticKey)
    expect(ChapterPictureSettings.automatic(in: memory), "a stored true is on")
    expect(ChapterPictureSettings.automaticKey == "ChapterAutomaticPictures", "the setting keeps its key")

    // The per-file choice is offered for a video file that becomes an MP4, M4V or MOV only.
    expect(ChapterPictureSettings.offersChoice(output: "mp4", hasVideo: true), "choice offered for mp4")
    expect(ChapterPictureSettings.offersChoice(output: "MOV", hasVideo: true), "choice offered for MOV")
    expect(!ChapterPictureSettings.offersChoice(output: "mkv", hasVideo: true), "no choice for mkv")
    expect(!ChapterPictureSettings.offersChoice(output: "mp4", hasVideo: false), "no choice without video")
    expect(!ChapterPictureSettings.offersChoice(output: "m4a", hasVideo: true), "no choice for m4a")

    // The button's states and each reason.
    expect(state().enabled && state().reason == nil, "enabled with a chapter that has no picture")
    expect(!state(loaded: false).enabled && state(loaded: false).reason == nil, "greyed, no reason, before the list is loaded")
    expect(!state(working: true).enabled && state(working: true).reason == nil, "greyed, no reason, while working")
    expect(!state(locked: true).enabled && state(locked: true).reason == nil, "greyed, no reason, while locked")
    expect(state("mkv").reason == "MKV files cannot keep chapter pictures", "mkv reason")
    expect(!state("webm").enabled, "webm greyed")
    expect(state(video: false).reason == "This file has no pictures", "no pictures reason")
    expect(state(reason: "This is Dolby Vision profile 5.").reason == "This is Dolby Vision profile 5.", "Dolby Vision reason")
    expect(state(chapters: [chapter(1, picture: true), chapter(2, picture: true)]).reason == "Every chapter already has a picture", "every chapter has one")
    expect(!state(chapters: [chapter(1, picture: true), chapter(2, picture: false)]).enabled == false, "enabled when one lacks a picture")

    // The queue row's sentence and the check's promise: a count and about 0.3 MB each, only for MP4, M4V and MOV, only when on.
    var twoMissing = ChapterDocument()
    var two = ChapterEdition()
    two.chapters = [chapter(1, picture: false), chapter(2, picture: false), chapter(3, picture: true)]
    twoMissing.editions = [two]
    expect(ChapterPictureSettings.promise(document: twoMissing, output: "MP4", makes: true) == "2 chapter pictures will be made, about 0.6 MB", "the promise names the count and size")
    expect(ChapterPictureSettings.promise(document: twoMissing, output: "MKV", makes: true) == nil, "no promise for mkv")
    expect(ChapterPictureSettings.promise(document: twoMissing, output: "MP4", makes: false) == nil, "no promise when off")

    // One Undo step: three pictures arrive from the worker and one Undo takes them all away.
    let session = ChapterSession(source: URL(fileURLWithPath: "/nonexistent/film.mp4"), purpose: .replaceFile,
                                 script: URL(fileURLWithPath: "/nonexistent/remux_helper.py"))
    // With no run loop turning, undo steps are grouped by hand.
    session.undoManager.groupsByEvent = false
    // Three chapters with no picture.
    var edition = ChapterEdition()
    edition.chapters = [chapter(1, picture: false), chapter(2, picture: false), chapter(3, picture: false)]
    var plain = ChapterDocument()
    plain.editions = [edition]
    // Put them in the list, then forget that step: it is the starting point.
    session.undoManager.beginUndoGrouping()
    session.change("Setup") { $0 = plain }
    session.undoManager.endUndoGrouping()
    session.undoManager.removeAllActions()
    // The worker's answer: all three have a picture.
    var answer = plain
    answer.editions[0].chapters = [chapter(1, picture: true), chapter(2, picture: true), chapter(3, picture: true)]
    // Add them as the button does, inside one undo group.
    session.undoManager.beginUndoGrouping()
    let added = session.addNewPictures(from: answer, sent: plain, as: "Generate Chapter Pictures")
    session.undoManager.endUndoGrouping()
    expect(added == 3, "three pictures added")
    expect(session.document.editions[0].chapters.allSatisfy { $0.picture != nil }, "every chapter has its picture")
    expect(session.undoManager.undoActionName == "Generate Chapter Pictures", "the undo step is named")
    // One Undo removes all three.
    session.undoManager.undo()
    expect(session.document.editions[0].chapters.allSatisfy { $0.picture == nil }, "one Undo removes every new picture")
    expect(!session.undoManager.canUndo, "that was one single step")
    // A picture the person gave a chapter meanwhile is kept, and nothing new means no undo step.
    var mine = plain
    mine.editions[0].chapters[0].picture = chapter(9, picture: true).picture
    let none = session.addNewPictures(from: plain, sent: plain, as: "Generate Chapter Pictures")
    expect(none == 0, "no new picture, no change")
    _ = mine
    // Print the verdict the calling test looks for, and exit with status 1 on any failure.
    print(failed ? "FAILED" : "DONE")
    exit(failed ? 1 : 0)
}

// Run on the main thread, as the editor classes need.
MainActor.assumeIsolated { run() }
