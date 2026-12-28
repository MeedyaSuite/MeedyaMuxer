// A check program for src/apple/DroppedFiles.swift: runs the real folder walk on the temporary folders that tests/test_dropped_files.py makes.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built by tests/test_dropped_files.py together with DroppedFiles.swift only (no window). The first argument is the folder holding the
// fixtures (see the Python test for what is in it). Prints FAIL lines, then OK.
import Foundation

// Count of failed expectations.
var failures = 0
// Records one expectation.
func check(_ good: Bool, _ what: String) {
    if !good { failures += 1; print("FAIL: \(what)") }
}

// The fixtures folder.
let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
// The wanted types.
let types: Set<String> = ["mkv", "mp4", "mp3"]
// The type rule used by the app: the extension, lower case.
func accepts(_ url: URL) -> Bool { types.contains(url.pathExtension.lowercased()) }
// The disc rule used here: a folder holding VIDEO_TS or BDMV, or an ISO file.
func isDisc(_ url: URL) -> Bool {
    if url.pathExtension.lowercased() == "iso" { return true }
    let names = (try? FileManager.default.contentsOfDirectory(atPath: url.path)) ?? []
    return names.contains("VIDEO_TS") || names.contains("BDMV")
}
// The names of files kept.
func kept(_ scan: DroppedFiles.Scan) -> [String] { scan.files.map { $0.lastPathComponent } }
// The names skipped for one reason.
func skipped(_ scan: DroppedFiles.Scan, _ reason: DroppedFiles.Reason) -> [String] {
    scan.skipped.filter { $0.reason == reason }.map { $0.url.lastPathComponent }
}

/// The program entry: runs every expectation.
@main enum Check {
    static func main() {
        // A mixed folder: media is kept, and everything else is named with its reason.
        let mixed = DroppedFiles.scan([root.appendingPathComponent("mixed")], accepts: accepts, isDisc: isDisc)
        check(kept(mixed) == ["a.mkv", "b.mp4", "c.mkv", "d.mp3"], "mixed folder keeps media in order, got \(kept(mixed))")
        check(skipped(mixed, .notMedia).sorted() == ["notes.txt", "pic.jpg"], "not media: \(skipped(mixed, .notMedia))")
        check(skipped(mixed, .hidden).sorted() == [".DS_Store", ".hidden.mkv"], "hidden: \(skipped(mixed, .hidden))")
        check(skipped(mixed, .package) == ["Thing.app"], "package: \(skipped(mixed, .package))")
        check(skipped(mixed, .shortcut).sorted() == ["LinkDir", "Link.mkv"].sorted(), "links: \(skipped(mixed, .shortcut))")
        check(skipped(mixed, .disc).sorted() == ["Movie", "image.iso"], "discs named, not expanded: \(skipped(mixed, .disc))")
        check(!kept(mixed).contains("inside-disc.mkv"), "a disc folder's files are never added")
        // Nothing is dropped without a reason: every item is either kept or named.
        check(mixed.files.count + mixed.skipped.count == 4 + 2 + 2 + 1 + 2 + 2, "every item is kept or named, got \(mixed.files.count + mixed.skipped.count)")

        // The note reads in plain words.
        let note = DroppedFiles.note(mixed.skipped) ?? ""
        check(note.contains("Skipped 2 files that are not video or sound: notes.txt, pic.jpg."), "note wording: \(note)")
        check(note.contains("hidden"), "hidden mentioned: \(note)")
        check(note.contains("Drop a disc on its own"), "disc advice: \(note)")
        check(DroppedFiles.note([]) == nil, "no note when nothing is skipped")
        // The exact example wording: three files, two names, and one more.
        let three = ["a.txt", "b.jpg", "c.doc"].map { DroppedFiles.Skipped(url: URL(fileURLWithPath: "/x/\($0)"), reason: .notMedia) }
        check(DroppedFiles.note(three) == "Skipped 3 files that are not video or sound: a.txt, b.jpg and 1 more.", "three-file wording: \(DroppedFiles.note(three) ?? "nil")")
        check(DroppedFiles.note([three[0]], accepted: "video Joining can use") == "Skipped 1 file that is not video Joining can use: a.txt.", "one-file wording")

        // A big folder: all 150 files are found, in natural order, and the question is asked.
        let many = DroppedFiles.scan([root.appendingPathComponent("many")], accepts: accepts, isDisc: isDisc)
        check(many.files.count == 150 && many.skipped.isEmpty, "150 files found, got \(many.files.count)")
        check(many.files.first?.lastPathComponent == "f1.mkv" && many.files.last?.lastPathComponent == "f150.mkv", "natural order: \(kept(many).prefix(3))")
        check(DroppedFiles.needsAsk(many.files.count), "150 files ask")
        check(!DroppedFiles.needsAsk(100) && DroppedFiles.needsAsk(101), "the limit is above 100")
        check(DroppedFiles.question(240) == "Add all 240 files?", "question wording")

        // Files named directly: kept by type, others named; a hidden file named directly is the person's choice and is judged by type.
        let direct = DroppedFiles.scan([root.appendingPathComponent("mixed/a.mkv"), root.appendingPathComponent("mixed/notes.txt")], accepts: accepts, isDisc: isDisc)
        check(kept(direct) == ["a.mkv"] && skipped(direct, .notMedia) == ["notes.txt"], "direct files")
        // Properties reads any file named directly.
        let any = DroppedFiles.scan([root.appendingPathComponent("mixed/notes.txt")], accepts: accepts, isDisc: isDisc, anyDirectFile: true)
        check(kept(any) == ["notes.txt"] && any.skipped.isEmpty, "any direct file")
        // A disc named in a multi-item drop is named, not expanded; a package named directly is skipped.
        let discs = DroppedFiles.scan([root.appendingPathComponent("mixed/Movie"), root.appendingPathComponent("mixed/Thing.app")], accepts: accepts, isDisc: isDisc)
        check(discs.files.isEmpty && skipped(discs, .disc) == ["Movie"] && skipped(discs, .package) == ["Thing.app"], "top-level disc and package")
        // A folder that cannot be listed is named.
        let missing = DroppedFiles.scan([root.appendingPathComponent("does-not-exist")], accepts: accepts, isDisc: isDisc)
        check(missing.files.isEmpty && missing.skipped.count == 1, "a missing item is named")

        print(failures == 0 ? "OK" : "FAILED: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
