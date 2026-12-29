// A check program for src/apple/LayoutFix.swift and the layout walk of src/apple/DroppedFiles.swift (Fix Streaming Layout, D-596).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Built by tests/test_layout_fix_app.py with LayoutFix.swift, DroppedFiles.swift and EngineLines.swift only (no window). Argument 1 is the
// folder of walk fixtures; the optional argument 2 is a JSON file holding the worker's REAL lines (made by tests/test_worker_app_contract.py),
// which go through the app's real decoders. Prints FAIL lines, then OK.
import Foundation

@main
struct LayoutFixCheck {
    static func main() {

        // Count of failed expectations.
        var failures = 0
        // Records one expectation.
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAIL: \(what)") }
        }

        // MARK: Words and figures

        check(LayoutFix.sizeWords(41_200_000_000) == "41.2 GB", "a size in GB")
        check(LayoutFix.sizeWords(850_000_000) == "850 MB", "a size in MB")
        check(LayoutFix.sizeWords(0) == "0 bytes", "no bytes")
        check(LayoutFix.checkingWords(done: 30, of: 52) == "Checking 30 of 52…", "the checking words")
        check(LayoutFix.files(1) == "1 file" && LayoutFix.files(3) == "3 files", "file counts")

        var scan = LayoutFix.Scan()
        scan.fine = 40; scan.needsFix = 12; scan.largestNeeded = 41_200_000_000
        scan.free = [LayoutFix.Space(path: "/Volumes/Films", needed: 90_000_000_000, largest: 41_200_000_000, free: 210_000_000_000)]
        let plain = LayoutFix.sheet(scan)
        check(plain.headline == "12 of 52 files need fixing.", "the headline: \(plain.headline)")
        check(plain.promise == "Their pictures, sound and subtitles stay exactly the same; only the order they are stored in changes, so players do not have to jump around the file.", "the promise")
        check(plain.safety == "Each file is written as a new copy, compared with the original, and only then replaces it. If anything does not match, the original stays. Files on a network drive take longer, and the connection must stay up while they are fixed.", "the safety line")
        check(plain.space == "Space needed: 42.3 GB for the largest file. Free: 210.0 GB.", "the space line: \(plain.space ?? "nil")")
        check(plain.spaceWarning == nil && plain.skips.isEmpty && plain.canFix, "no warning and no skip lines when none apply")
        check(plain.spoken.contains("12 of 52 files need fixing.") && plain.spoken.contains("Space needed") && plain.spoken.contains("Free:"), "the spoken sentence carries both figures")

        scan.cloudOnly = LayoutFix.Amount(count: 3, bytes: 5)
        scan.inCloudFolder = LayoutFix.Amount(count: 1, bytes: 5)
        scan.hardLinked = 2
        let skippy = LayoutFix.sheet(scan)
        check(skippy.skips.contains("3 files are only in the cloud, not on this Mac, and will be skipped for now."), "the cloud-only line")
        check(skippy.skips.contains("1 file is in a synced cloud folder and will be skipped for now."), "the cloud-folder line")
        check(skippy.skips.contains("2 files have two names (hard links) and will be skipped."), "the two-names line")
        check(skippy.headline == "12 of 58 files need fixing.", "skipped files count in the total: \(skippy.headline)")

        // The room rule is the worker's: size + 2 percent + 256 MB (web_optimised.needed_space).
        check(LayoutFix.room(for: 41_200_000_000) == 42_292_435_456 && LayoutFix.room(for: 0) == 268_435_456, "the room rule matches the worker")
        // A disk with exactly the bare file size free is still too small, because the worker needs the extra.
        var barelyTight = scan
        barelyTight.free = [LayoutFix.Space(path: "/Volumes/Films", needed: 5, largest: 1_000_000_000, free: 1_000_000_000)]
        check(LayoutFix.sheet(barelyTight).spaceWarning?.contains("needs 1.3 GB and 1.0 GB is free") == true, "the bare size is not enough room: \(LayoutFix.sheet(barelyTight).spaceWarning ?? "nil")")

        var tight = scan
        tight.free = [LayoutFix.Space(path: "/Volumes/Films", needed: 90_000_000_000, largest: 41_200_000_000, free: 10_000_000_000)]
        check(LayoutFix.sheet(tight).spaceWarning?.contains("may not be enough free space") == true, "too little room is warned about before starting")

        var allFine = LayoutFix.Scan()
        allFine.fine = 52
        let fine = LayoutFix.sheet(allFine)
        check(fine.headline == "All 52 files are already fine." && !fine.canFix && fine.space == nil, "nothing to fix: \(fine.headline)")

        // One file reads naturally.
        var one = LayoutFix.Scan(); one.fine = 1
        check(LayoutFix.sheet(one).headline == "The file is already fine.", "one fine file: \(LayoutFix.sheet(one).headline)")
        var oneBad = LayoutFix.Scan(); oneBad.needsFix = 1
        check(LayoutFix.sheet(oneBad).headline == "The file needs fixing.", "one file to fix: \(LayoutFix.sheet(oneBad).headline)")
        var oneStuck = LayoutFix.Scan(); oneStuck.skipped = 1
        check(LayoutFix.sheet(oneStuck).headline == "The file cannot be fixed.", "one file that cannot be fixed: \(LayoutFix.sheet(oneStuck).headline)")
        var oneOfMany = LayoutFix.Scan(); oneOfMany.fine = 4; oneOfMany.needsFix = 1
        check(LayoutFix.sheet(oneOfMany).headline == "1 of 5 files needs fixing.", "one of many: \(LayoutFix.sheet(oneOfMany).headline)")
        var noneFixable = LayoutFix.Scan(); noneFixable.skipped = 3
        check(LayoutFix.sheet(noneFixable).headline == "None of the 3 files can be fixed.", "none can be fixed")
        var oneLink = LayoutFix.Result(); oneLink.skipped = 3
        oneLink.reasons = [LayoutFix.Reason(path: "/a", state: "skipped", reason: "r", code: "link"), LayoutFix.Reason(path: "/b", state: "skipped", reason: "r", code: "link"),
                           LayoutFix.Reason(path: "/c", state: "skipped", reason: "r", code: "other disk")]
        check(LayoutFix.skipWords(oneLink) == "2 links, 1 on a disk of a kind this action does not know", "skip words: \(LayoutFix.skipWords(oneLink))")
        // A file kept in its old order is named in plain words in the closing note and in the sheet (D-609).
        var oldOrder = LayoutFix.Result(); oldOrder.skipped = 2
        oldOrder.reasons = [LayoutFix.Reason(path: "/a", state: "skipped", reason: "r", code: "old order"), LayoutFix.Reason(path: "/b", state: "skipped", reason: "r", code: "old order")]
        check(LayoutFix.skipWords(oldOrder) == "2 left in its old order", "old order words: \(LayoutFix.skipWords(oldOrder))")
        check(LayoutFix.note(oldOrder).contains("2 skipped (2 left in its old order)"), "old order note: \(LayoutFix.note(oldOrder))")
        var keptScan = LayoutFix.Scan(); keptScan.needsFix = 1; keptScan.notSupported = 1
        check(LayoutFix.sheet(keptScan).skips.contains { $0.contains("left in its old order") }, "sheet names the old-order reason")
        // The checks of several batches are one answer.
        var second = LayoutFix.Scan()
        second.fine = 1; second.needsFix = 2; second.largestNeeded = 5
        second.files = [LayoutFix.ScanFile(path: "/x/b.mp4", bytes: 5, state: "spread", words: nil, code: nil)]
        second.free = [LayoutFix.Space(path: "/Volumes/Films", needed: 7, largest: 5, free: 100)]
        let both = LayoutFix.merged([scan, second])
        check(both.needsFix == 14 && both.fine == 41 && both.hardLinked == 2 && both.largestNeeded == 41_200_000_000, "batches add up")
        check(both.free.count == 1 && both.free[0].needed == 90_000_000_007 && both.free[0].free == 100, "the same disk is one entry with the newest free figure")
        check(LayoutFix.filesToFix(both).map(\.path) == ["/x/b.mp4"], "only files that need a fix are taken")

        // The result sentence.
        var result = LayoutFix.Result()
        result.fixed = 12; result.fine = 40; result.failed = 1
        check(LayoutFix.note(result) == "12 fixed, 40 already fine, 1 could not be fixed. See the Run Log.", "result: \(LayoutFix.note(result))")
        result.skipped = 6
        result.reasons = (0..<3).map { _ in LayoutFix.Reason(path: "/a", state: "skipped", reason: "r", code: "cloud only") }
            + (0..<2).map { _ in LayoutFix.Reason(path: "/b", state: "skipped", reason: "r", code: "hard link") }
            + [LayoutFix.Reason(path: "/c", state: "skipped", reason: "r", code: "locked"), LayoutFix.Reason(path: "/d", state: "failed", reason: "r", code: "no room")]
        check(LayoutFix.note(result) == "12 fixed, 40 already fine, 6 skipped (3 only in the cloud, 2 with two names, 1 locked), 1 could not be fixed. See the Run Log.",
              "result with skips: \(LayoutFix.note(result))")
        var stopped = LayoutFix.Result()
        stopped.stopped = true; stopped.fixed = 5
        check(LayoutFix.note(stopped).hasPrefix("Stopped. 5 files were fixed and stay fixed.") && !LayoutFix.note(stopped).contains("Nothing was saved"), "the stopped sentence: \(LayoutFix.note(stopped))")
        check(LayoutFix.note(LayoutFix.Result()) == "Nothing needed fixing.", "an empty result")
        check(LayoutFix.failureNote(nil).hasPrefix("Failed."), "a failure sentence without a result")

        // The request the worker reads.
        let request = LayoutFix.request([URL(fileURLWithPath: "/a/one.mp4"), URL(fileURLWithPath: "/a/two \"q\".mov")])
        check(LayoutFix.files(inRequest: request).map(\.path) == ["/a/one.mp4", "/a/two \"q\".mov"], "the request reads back in order")
        check(LayoutFix.files(inRequest: "nonsense").isEmpty && LayoutFix.files(inRequest: nil).isEmpty, "a bad request gives no files")
        check(LayoutFix.folderName(of: [URL(fileURLWithPath: "/Volumes/Films/Action/a.mp4"), URL(fileURLWithPath: "/Volumes/Films/Drama/b.mp4")]) == "Films", "the shared folder")
        check(LayoutFix.folderName(of: [URL(fileURLWithPath: "/Volumes/Films/a.mp4")]) == "Films", "one file's folder")
        check(LayoutFix.accepts(URL(fileURLWithPath: "/a/x.M4A")) && !LayoutFix.accepts(URL(fileURLWithPath: "/a/x.mkv")), "the types")
        check(LayoutFix.accepts(URL(fileURLWithPath: "/a/.Film.mp4.icloud")) && !LayoutFix.accepts(URL(fileURLWithPath: "/a/.Film.mkv.icloud")), "a stub counts as the file it stands for")

        // A line without this run's token is never believed.
        check(LayoutFix.decodeScan(["MEEDYA_LAYOUT_SCAN=other:{}"], token: "mine") == nil, "a scan line with another token is ignored")
        check(LayoutFix.decodeResult(line: "MEEDYA_LAYOUT_RESULT=other:{}", token: "mine") == nil, "a result line with another token is ignored")

        // MARK: The walk (argument 1; "-" skips it)

        if CommandLine.arguments.count > 1, CommandLine.arguments[1] != "-" {
            let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
            func kept(_ s: DroppedFiles.Scan) -> [String] { s.files.map(\.lastPathComponent) }
            func skippedNames(_ s: DroppedFiles.Scan, _ reason: DroppedFiles.Reason) -> [String] { s.skipped.filter { $0.reason == reason }.map { $0.url.lastPathComponent } }
            let folder = root.appendingPathComponent("films", isDirectory: true)
            let noDisc: (URL) -> Bool = { _ in false }
            // The walk as it always was: a stub is hidden, a folder is entered whatever disk it is on.
            let old = DroppedFiles.scan([folder], accepts: LayoutFix.accepts, isDisc: noDisc)
            check(kept(old).sorted() == ["a.mp4", "b.mov", "deep.mp4", "far.m4v", "z.m4a"], "the old walk keeps everything it always kept: \(kept(old))")
            check(skippedNames(old, .hidden).contains(".Film.mov.icloud"), "the old walk calls a stub hidden")
            // The layout walk keeps the stub as it is, and names the folder on another disk without entering it.
            let walk = DroppedFiles.LayoutWalk(volumeOf: { $0.lastPathComponent == "elsewhere" || $0.path.contains("/elsewhere/") ? "other" : "home" })
            let layout = DroppedFiles.scan([folder], accepts: LayoutFix.accepts, isDisc: noDisc, layout: walk)
            check(kept(layout).contains(".Film.mov.icloud"), "the layout walk keeps a cloud stub under its own name: \(kept(layout))")
            check(!kept(layout).contains("far.m4v"), "the layout walk does not enter a folder on another disk")
            check(skippedNames(layout, .otherVolume) == ["elsewhere"], "the folder on another disk is named")
            check(DroppedFiles.note(layout.skipped)?.contains("on another disk: elsewhere") == true, "the note names it: \(DroppedFiles.note(layout.skipped) ?? "nil")")
            check(!kept(layout).contains(".hidden.mp4") && skippedNames(layout, .hidden).contains(".hidden.mp4"), "other hidden files are still skipped")
            check(!kept(layout).contains("Link.mp4") && !skippedNames(layout, .shortcut).isEmpty, "links are still skipped")
            check(skippedNames(layout, .package).contains("Photos Library.photoslibrary"), "a package such as a Photos library is still skipped")
            // A folder chosen directly is entered whatever disk it is on.
            let direct = DroppedFiles.scan([folder.appendingPathComponent("elsewhere")], accepts: LayoutFix.accepts, isDisc: noDisc, layout: walk)
            check(kept(direct) == ["far.m4v"], "a folder chosen by the person is entered: \(kept(direct))")
        }

        // MARK: The worker's real lines (argument 2)

        if CommandLine.arguments.count > 2,
           let data = FileManager.default.contents(atPath: CommandLine.arguments[2]),
           let fixture = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
           let token = fixture["token"] as? String, let scanLines = fixture["scanLines"] as? [String], let resultLines = fixture["resultLines"] as? [String] {
            let expectScan = fixture["scan"] as! [String: Any]
            let expectResult = fixture["result"] as! [String: Any]
            if let real = LayoutFix.decodeScan(scanLines, token: token) {
                check(real.fine == expectScan["fine"] as? Int && real.needsFix == expectScan["needsFix"] as? Int, "the real scan counts: fine \(real.fine) needsFix \(real.needsFix)")
                check(real.files.count == (expectScan["files"] as? [Any])?.count, "the real scan files")
                check(real.free.count == (expectScan["free"] as? [Any])?.count && (real.free.first?.free ?? 0) > 0, "the real scan free space")
                check(real.cloudOnly.count == 0 && real.inCloudFolder.count == 0, "the real scan cloud counts")
                check(LayoutFix.filesToFix(real).count == real.needsFix, "the files to fix match the count")
                check(LayoutFix.sheet(real).canFix == (real.needsFix > 0), "the real scan makes a sheet")
            } else { check(false, "the app's reader decodes the worker's real scan line") }
            if let line = resultLines.first(where: { $0.hasPrefix("MEEDYA_LAYOUT_RESULT=") }), let real = LayoutFix.decodeResult(line: line, token: token) {
                check(real.fixed == expectResult["fixed"] as? Int && real.fine == expectResult["fine"] as? Int && real.failed == expectResult["failed"] as? Int, "the real result counts")
                check(real.skipped == expectResult["skipped"] as? Int && real.notReached == 0 && !real.stopped, "the real result skipped and stopped")
                check(real.reasons.count == (expectResult["reasons"] as? [Any])?.count, "the real result reasons")
                check(LayoutFix.note(real) == fixture["expectedNote"] as? String, "the real result's sentence: \(LayoutFix.note(real))")
            } else { check(false, "the app's reader decodes the worker's real result line") }
            check(LayoutFix.decodeResult(resultLines, token: token) != nil && LayoutFix.decodeResult(resultLines, token: token + "x") == nil, "the whole-output reader needs the token")
        }

        print(failures == 0 ? "OK" : "FAILED: \(failures)")
        exit(failures == 0 ? 0 : 1)

    }
}
