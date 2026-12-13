// Checks when the Suggest Chapters sheet may offer "Add a picture to each new chapter", with no window (build 84, package P12, D-344, S10).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built with the app files listed in tests/test_b84_suggest_pictures.py plus tests/memory_settings.swift, copied under the
// name main.swift so swiftc treats it as the program's top-level code. Prints "FAIL ..." for each wrong answer and "DONE".
// No real saved settings are read: the "first frame" setting is passed in as a plain value.

// Foundation supplies the string types.
import Foundation

// Set by the first wrong answer; decides the exit status.
var failed = false

// Counts a failure and prints "FAIL <what>" for the Python test to find.
func expect(_ ok: Bool, _ what: String) {
    // Print only when the condition is false.
    if !ok { failed = true; print("FAIL \(what)") }
}

// A chapter with or without a picture.
func chapter(picture: Bool) -> Chapter {
    // A default chapter.
    var made = Chapter()
    // Give it a picture description when asked.
    if picture { made.picture = ChapterPicture(sha256: String(repeating: "a", count: 64), width: 320, height: 180, bytes: 1000, origin: "kept", label: "", format: "jpeg") }
    // Return it.
    return made
}

// The answer for one case; every other fact is the helpful one unless the case changes it.
func refusal(_ output: String, video: Bool = true, file: String? = nil, existing: [Chapter] = [], replace: Bool = false, firstFrame: Bool = false) -> String? {
    // The rule under test.
    SuggestRules.picturesRefusal(output: output, hasVideo: video, fileReason: file, existing: existing, replaces: replace, firstFrameSetting: firstFrame)
}

// MP4 and MOV with an empty list: offered. MP3 with no video is refused for having no pictures; M4A/M4B likewise.
expect(refusal("mp4") == nil, "mp4 with nothing there is offered")
expect(refusal("mov") == nil, "mov with nothing there is offered")
expect(refusal("mp3", video: false)?.contains("no pictures") == true, "mp3 with no pictures says so")
expect(refusal("m4a", video: false)?.contains("no pictures") == true, "m4a with no pictures says so")
// MP3 never needs the all-or-none rule.
expect(refusal("mp3", existing: [chapter(picture: false)]) == nil, "mp3 keeps pictures per chapter")

// MKV and WebM are no longer refused (D-367): the frames are taken and shown, and the note says they are not kept. FLAC and Ogg keep none.
expect(refusal("mkv") == nil, "mkv is offered, not refused")
expect(refusal("webm") == nil, "webm is offered, not refused")
for name in ["flac", "ogg"] { expect(refusal(name)?.contains("keeps no chapter pictures") == true, "\(name) keeps none") }

// The note beside the pictures: MKV and WebM say "Not kept in MKV files"; HDR says the colours are approximate; MP4 with neither says nothing.
expect(SuggestRules.picturesNote(output: "mkv", approximateNote: nil)?.contains("Not kept in MKV files") == true, "mkv note says not kept")
expect(SuggestRules.picturesNote(output: "webm", approximateNote: nil)?.contains("Not kept in WebM files") == true, "webm note says not kept, naming WebM")
expect(SuggestRules.picturesNote(output: "mp4", approximateNote: nil) == nil, "mp4 with normal colours has no note")
expect(SuggestRules.picturesNote(output: "mp4", approximateNote: "Colours approximate: x")?.contains("Colours approximate") == true, "HDR note is shown")
let both = SuggestRules.picturesNote(output: "mkv", approximateNote: "Colours approximate: x") ?? ""
expect(both.contains("Not kept in MKV files") && both.contains("Colours approximate"), "mkv and HDR say both")
// #553 item 7: the note still follows the problems sentence when some pictures were made, and is left out when none were.
expect(SuggestRules.problemsMessage("Two pictures failed.", added: 3, note: "Colours approximate: x") == "Two pictures failed. Colours approximate: x", "the note follows the problems")
expect(SuggestRules.problemsMessage("Two pictures failed.", added: 0, note: "Colours approximate: x") == "Two pictures failed.", "no pictures made: no note")
expect(SuggestRules.problemsMessage("Two pictures failed.", added: 3, note: nil) == "Two pictures failed.", "no note: only the problems")

// The editor message after Add: a refusal says none were added and why; pictures with a note say it; nothing special says nothing.
expect(SuggestRules.addMessage(added: 0, refusal: "Because.", note: nil) == "No pictures were added: Because.", "a greyed toggle is explained")
expect(SuggestRules.addMessage(added: 2, refusal: nil, note: "Not kept in MKV files; x")?.contains("Not kept in MKV files") == true, "pictures not kept are said")
expect(SuggestRules.addMessage(added: 2, refusal: nil, note: nil) == nil, "plain pictures need no message")

// ChapterPicture carries the approximate flag: written only when true, read back, default false, and spoken.
let plain = ChapterPicture(sha256: String(repeating: "b", count: 64), width: 10, height: 10, bytes: 100, origin: "automatic", label: "")
let plainJSON = String(decoding: (try? JSONEncoder().encode(plain)) ?? Data(), as: UTF8.self)
expect(!plainJSON.contains("approximate"), "a normal picture writes no flag: \(plainJSON)")
var approx = plain
approx.approximate = true
let approxData = (try? JSONEncoder().encode(approx)) ?? Data()
expect(String(decoding: approxData, as: UTF8.self).contains("\"approximate\":true"), "an approximate picture writes the flag")
expect((try? JSONDecoder().decode(ChapterPicture.self, from: approxData))?.approximate == true, "the flag is read back")
expect((try? JSONDecoder().decode(ChapterPicture.self, from: Data(plainJSON.utf8)))?.approximate == false, "no flag reads as false")
expect(approx.spoken.contains("colours approximate") && !plain.spoken.contains("approximate"), "VoiceOver says approximate only when it is")

// Sound only.
expect(refusal("mp4", video: false)?.contains("no pictures") == true, "sound only is refused")

// The file's own reason (Dolby Vision profile 5) is shown as the worker wrote it.
expect(refusal("mp4", file: "Dolby Vision profile 5 reason") == "Dolby Vision profile 5 reason", "the file's reason is passed through")
expect(refusal("mp4", file: "") == nil, "an empty reason is no reason")

// S10: pictures are all or none in MP4 and MOV.
expect(refusal("mp4", existing: [chapter(picture: true), chapter(picture: true)]) == nil, "all old chapters have pictures: offered")
expect(refusal("mp4", existing: [chapter(picture: true), chapter(picture: false)]) != nil, "one old chapter without a picture: refused")
expect(refusal("mov", existing: [chapter(picture: false)]) != nil, "mov with an old chapter without a picture: refused")
expect(refusal("m4v", existing: [chapter(picture: true), chapter(picture: false)]) != nil, "m4v with an old chapter without a picture: refused")
expect(refusal("m4v", existing: [chapter(picture: true)]) == nil, "m4v with all old chapters having pictures: offered")
expect(refusal("mp4", existing: [chapter(picture: false)], replace: true) == nil, "Replace removes the old ones: offered")
expect(refusal("mp4", existing: [chapter(picture: false)], firstFrame: true) == nil, "the first-frame setting fills the gaps: offered")
expect(refusal("mp4", existing: [chapter(picture: false)])?.contains("Make chapter pictures automatically") == true, "the reason names the setting")

// S11's sentence names each chapter and is empty when nothing failed.
expect(SuggestRules.pictureProblemsSentence([]) == nil, "no problems, no sentence")
expect(SuggestRules.pictureProblemsSentence(["Four (no picture)"])?.contains("Four (no picture)") == true, "a failed chapter is named")

// The Add job always carries the new fields, off by default.
let encoded = String(decoding: (try? JSONEncoder().encode(SuggestAddJob(document: ChapterDocument(), edition: 0, rows: [], mode: "keep", language: "en", parentPath: [], endNs: nil, frameNs: nil))) ?? Data(), as: UTF8.self)
expect(encoded.contains("\"pictures\":false"), "pictures are off unless asked: \(encoded)")

// The program's exit status says whether every check passed.
print(failed ? "FAILED" : "DONE")
exit(failed ? 1 : 0)
