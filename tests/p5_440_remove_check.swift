// Check program for tests/test_p5_440_swift_faults.py: ChapterDocument.remove with a position outside the list.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: compiled with src/apple/ChapterModel.swift only; no window is opened. Prints FAIL lines and then DONE.
import Foundation

/// @main marks the struct as the program entry point.
@main
struct RemoveCheck {
    /// Runs the checks; exits with status 1 when any failed.
    static func main() {
        // Whether anything failed.
        var failed = false
        // One check: print FAIL when it is wrong.
        func expect(_ ok: Bool, _ what: String) { if !ok { failed = true; print("FAIL \(what)") } }
        // A set with two chapters, the first holding one sub-chapter.
        var document = ChapterDocument()
        var edition = ChapterEdition()
        var first = Chapter()
        first.children = [Chapter()]
        edition.chapters = [first, Chapter()]
        document.editions = [edition]
        // Positions past the end are refused, not a crash, and nothing changes.
        expect(!document.remove(ChapterPath(edition: 0, chapter: [5])), "a top-level position past the end is refused")
        expect(!document.remove(ChapterPath(edition: 0, chapter: [0, 3])), "a sub-chapter position past the end is refused")
        expect(!document.remove(ChapterPath(edition: 0, chapter: [-1])), "a negative position is refused")
        expect(document.editions[0].chapters.count == 2 && document.editions[0].chapters[0].children.count == 1, "a refused removal changes nothing")
        // Valid positions still work.
        expect(document.remove(ChapterPath(edition: 0, chapter: [0, 0])), "a sub-chapter is removed")
        expect(document.remove(ChapterPath(edition: 0, chapter: [1])), "a top-level chapter is removed")
        expect(document.editions[0].chapters.count == 1 && document.editions[0].chapters[0].children.isEmpty, "the right ones went")
        // Report.
        print("DONE")
        if failed { exit(1) }
    }
}
