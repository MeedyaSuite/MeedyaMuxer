// The app's rules for Fix Streaming Layout: reading the worker's two answer lines and wording the sheet, the queue row and the result (D-596).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pure Foundation code with no window or app state, so one test program (tests/layout_fix_check.swift) can run it on canned lines and on
// the real lines the worker prints. How it fits: the worker (src/engine/remux_helper.py, --layout-scan and --fix-layout) judges and repairs
// the files; this file only decodes what it printed and turns the figures into plain sentences. The worker's text is never shown without
// its run token being checked first (EngineLines).
import Foundation

/// Reading and wording Fix Streaming Layout.
enum LayoutFix {
    /// The file types the action repairs (the same list the worker holds).
    static let types: Set<String> = ["mp4", "m4v", "m4a", "mov"]
    /// The same types as a list, in the order the pickers name them.
    static let typeList = ["mp4", "m4v", "m4a", "mov"]
    /// How many files one check call sends the worker, so "Checking 30 of 52…" can move and Stop can act between calls.
    static let batch = 25
    // The room a repair needs beyond the file's own size: 2 percent of it and 256 MB. These are the worker's own numbers
    // (web_optimised.EXTRA_FRACTION and EXTRA_BYTES in src/engine/web_optimised.py, used by layout_repair.repair); change them together.
    static let extraFraction = 0.02
    static let extraBytes: Int64 = 256 * 1024 * 1024

    /// The free space the worker needs to repair a file of this size: its size, plus 2 percent, plus 256 MB (web_optimised.needed_space).
    static func room(for size: Int64) -> Int64 {
        Int64(Double(max(0, size)) * (1 + extraFraction)) + extraBytes
    }

    /// True for a file the action may repair, judged by its name (a cloud stub is judged by the name inside it).
    static func accepts(_ url: URL) -> Bool {
        // A stub ".Film.mp4.icloud" counts as the file it stands for.
        let name = DroppedFiles.stubName(url) ?? url.lastPathComponent
        return types.contains((name as NSString).pathExtension.lowercased())
    }

    /// A count of files and their total size, for the cloud lines.
    struct Amount: Equatable, Decodable {
        var count = 0
        var bytes: Int64 = 0
    }

    /// One file as the check judged it.
    struct ScanFile: Equatable, Decodable {
        let path: String
        let bytes: Int64
        /// "fine", "index at end", "spread", "cannot tell", "not supported" or "skipped".
        let state: String
        let words: String?
        let code: String?
    }

    /// The room one disk has for the repairs of the files on it.
    struct Space: Equatable, Decodable {
        let path: String
        let needed: Int64
        let largest: Int64
        let free: Int64
        /// Free space plus what macOS can clear (D-633); absent when the drive gives no figure.
        var usable: Int64? = nil
    }

    /// What the worker said about the files, from `MEEDYA_LAYOUT_SCAN`.
    struct Scan: Equatable, Decodable {
        var fine = 0
        var needsFix = 0
        var cannotTell = 0
        var notSupported = 0
        var skipped = 0
        var hardLinked = 0
        var cloudOnly = Amount()
        var inCloudFolder = Amount()
        var largestNeeded: Int64 = 0
        var files: [ScanFile] = []
        var free: [Space] = []

        /// Every file that was looked at.
        var total: Int { fine + needsFix + cannotTell + notSupported + skipped + hardLinked + cloudOnly.count + inCloudFolder.count }
    }

    /// One file the repair did not fix, with the worker's plain reason and a short code.
    struct Reason: Equatable, Decodable {
        let path: String
        /// "skipped" or "failed".
        let state: String
        let reason: String
        let code: String
    }

    /// What the worker said when the repair ended, from `MEEDYA_LAYOUT_RESULT`.
    struct Result: Equatable, Decodable {
        var fixed = 0
        var fine = 0
        var skipped = 0
        var failed = 0
        var notReached = 0
        var stopped = false
        var reasons: [Reason] = []
    }

    // MARK: The request

    /// The text the worker reads its files from: `{"files":[...]}`, sent in the settings so a long list never meets a command-line limit.
    static func request(_ files: [URL]) -> String {
        let data = (try? JSONSerialization.data(withJSONObject: ["files": files.map(\.path)], options: [.sortedKeys])) ?? Data("{\"files\":[]}".utf8)
        return String(decoding: data, as: UTF8.self)
    }

    /// The files named in a request text, in order; empty when the text cannot be read.
    static func files(inRequest text: String?) -> [URL] {
        guard let text, let object = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any],
              let paths = object["files"] as? [String] else { return [] }
        return paths.map { URL(fileURLWithPath: $0) }
    }

    // MARK: Reading the lines

    /// The check's answer from the lines a run printed; nil when no line carries this run's token or it cannot be read.
    static func decodeScan(_ lines: [String], token: String) -> Scan? {
        guard let body = EngineLines.answer("MEEDYA_LAYOUT_SCAN", token: token, in: lines) else { return nil }
        return try? JSONDecoder().decode(Scan.self, from: body)
    }

    /// The repair's result from one line (the whole line, including its marker); nil unless it carries this run's token.
    static func decodeResult(line: String, token: String) -> Result? {
        guard let body = EngineLines.body(of: line, name: "MEEDYA_LAYOUT_RESULT", token: token) else { return nil }
        return try? JSONDecoder().decode(Result.self, from: body)
    }

    /// The repair's result from the lines a run printed; nil when there is none.
    static func decodeResult(_ lines: [String], token: String) -> Result? {
        guard let body = EngineLines.answer("MEEDYA_LAYOUT_RESULT", token: token, in: lines) else { return nil }
        return try? JSONDecoder().decode(Result.self, from: body)
    }

    /// The answers of several checks (one per batch of files) as one. Disks that appear twice are combined by their folder.
    static func merged(_ parts: [Scan]) -> Scan {
        var all = Scan()
        for part in parts {
            all.fine += part.fine; all.needsFix += part.needsFix; all.cannotTell += part.cannotTell
            all.notSupported += part.notSupported; all.skipped += part.skipped; all.hardLinked += part.hardLinked
            all.cloudOnly.count += part.cloudOnly.count; all.cloudOnly.bytes += part.cloudOnly.bytes
            all.inCloudFolder.count += part.inCloudFolder.count; all.inCloudFolder.bytes += part.inCloudFolder.bytes
            all.largestNeeded = max(all.largestNeeded, part.largestNeeded)
            all.files += part.files
            for space in part.free {
                if let at = all.free.firstIndex(where: { $0.path == space.path }) {
                    let old = all.free[at]
                    // The newest free figure is the truest.
                    all.free[at] = Space(path: old.path, needed: old.needed + space.needed, largest: max(old.largest, space.largest), free: space.free, usable: space.usable)
                } else {
                    all.free.append(space)
                }
            }
        }
        return all
    }

    /// The paths of the files a repair would change, in the order they were checked.
    static func filesToFix(_ scan: Scan) -> [URL] {
        scan.files.filter { $0.state == "index at end" || $0.state == "spread" }.map { URL(fileURLWithPath: $0.path) }
    }

    // MARK: Words

    /// A size in plain units, such as "41.2 GB" or "850 MB" (decimal units, as Finder shows them).
    static func sizeWords(_ bytes: Int64) -> String {
        let value = Double(max(0, bytes))
        if value >= 1e12 { return String(format: "%.1f TB", value / 1e12) }
        if value >= 1e9 { return String(format: "%.1f GB", value / 1e9) }
        if value >= 1e6 { return String(format: "%.0f MB", value / 1e6) }
        if value >= 1e3 { return String(format: "%.0f KB", value / 1e3) }
        return "\(Int(value)) bytes"
    }

    /// "1 file" or "12 files".
    static func files(_ count: Int) -> String { count == 1 ? "1 file" : "\(count) files" }

    /// The wording of "Checking 30 of 52…" while the check runs.
    static func checkingWords(done: Int, of total: Int) -> String { "Checking \(min(done, total)) of \(total)…" }

    /// What the confirmation sheet says: each part is a sentence or nil, so a view only shows what applies.
    struct Sheet: Equatable {
        /// The headline: how many files need fixing, or that all are fine.
        var headline: String
        /// What stays the same and what changes; nil when nothing needs fixing.
        var promise: String?
        /// How the copy is made and checked; nil when nothing needs fixing.
        var safety: String?
        /// The space the largest file needs and what is free; nil when nothing needs fixing.
        var space: String?
        /// A warning when a disk has less room than its largest file needs; nil otherwise.
        var spaceWarning: String?
        /// The lines about files that will be skipped, only those that apply.
        var skips: [String]
        /// True when there is something to fix, so the buttons that start a fix are on offer.
        var canFix: Bool
        /// One sentence for VoiceOver that carries the headline and the two figures.
        var spoken: String
    }

    /// The sheet's wording for a check's answer.
    static func sheet(_ scan: Scan) -> Sheet {
        var skips: [String] = []
        if scan.cloudOnly.count > 0 {
            let n = scan.cloudOnly.count
            skips.append("\(files(n)) \(n == 1 ? "is" : "are") only in the cloud, not on this Mac, and will be skipped for now.")
        }
        if scan.inCloudFolder.count > 0 {
            let n = scan.inCloudFolder.count
            skips.append("\(files(n)) \(n == 1 ? "is" : "are") in a synced cloud folder and will be skipped for now.")
        }
        if scan.hardLinked > 0 {
            let n = scan.hardLinked
            skips.append("\(files(n)) \(n == 1 ? "has" : "have") two names (hard links) and will be skipped.")
        }
        let other = scan.skipped + scan.cannotTell + scan.notSupported
        if other > 0 {
            skips.append("\(files(other)) cannot be fixed (a link, a locked file, a folder that cannot be written to, a file that cannot be read, a disk of a kind this action does not know, or a file whose data cannot be re-ordered and is left in its old order) and will be left alone.")
        }
        guard scan.needsFix > 0 else {
            // One file reads as a sentence about "the file", not "1 files".
            let head: String
            if scan.total == 1 {
                head = scan.fine == 1 ? "The file is already fine." : "The file cannot be fixed."
            } else if scan.total > 0 && scan.fine == scan.total {
                head = "All \(scan.total) files are already fine."
            } else if scan.fine > 0 {
                head = "None of the \(scan.total) files need fixing. \(scan.fine == 1 ? "1 is" : "\(scan.fine) are") already fine."
            } else {
                head = "None of the \(scan.total) files can be fixed."
            }
            return Sheet(headline: head, promise: nil, safety: nil, space: nil, spaceWarning: nil, skips: skips, canFix: false, spoken: head)
        }
        let head = scan.total == 1 ? "The file needs fixing."
            : scan.needsFix == 1 ? "1 of \(scan.total) files needs fixing." : "\(scan.needsFix) of \(scan.total) files need fixing."
        let promise = "Their pictures, sound and subtitles stay exactly the same; only the order they are stored in changes, so players do not have to jump around the file."
        let safety = "Each file is written as a new copy, compared with the original, and only then replaces it. If anything does not match, the original stays. Files on a network drive take longer, and the connection must stay up while they are fixed."
        // The disk that holds the biggest file is the one whose room matters most.
        let disk = scan.free.max { $0.largest < $1.largest }
        // The figure is the room the worker needs (size plus 2 percent plus 256 MB), not the bare file size.
        let needed = sizeWords(room(for: scan.largestNeeded))
        var space = "Space needed: \(needed) for the largest file."
        if let disk { space += " Free: \(sizeWords(disk.free))." }
        // Too little room on any disk for its own largest file.
        let short = scan.free.first { ($0.usable ?? $0.free) < room(for: $0.largest) }
        let warning = short.map { "There may not be enough free space on the disk holding \(URL(fileURLWithPath: $0.path).lastPathComponent): the largest file there needs \(sizeWords(room(for: $0.largest))) and \(sizeWords($0.free)) is free. Files that do not fit will be left unchanged." }
        let spoken = "\(head) Space needed: \(needed) for the largest file." + (disk.map { " Free: \(sizeWords($0.free))." } ?? "")
        return Sheet(headline: head, promise: promise, safety: safety, space: space, spaceWarning: warning, skips: skips, canFix: true, spoken: spoken)
    }

    /// The plain words of a skip code for a group of this many files, so the count and the words read as one phrase
    /// ("1 link", "2 with two names", "3 only in the cloud").
    static func codeWords(_ code: String, count: Int = 2) -> String {
        switch code {
        case "link": return count == 1 ? "link" : "links"
        case "hidden": return "hidden"
        case "type": return "of a type that is not supported"
        case "hard link": return "with two names"
        case "locked": return "locked"
        case "not writable": return "in a folder that cannot be written to"
        case "unreadable": return "that cannot be read"
        case "cloud only": return "only in the cloud"
        case "cloud folder": return "in a synced cloud folder"
        case "other disk": return "on a disk of a kind this action does not know"
        case "missing": return "not found"
        case "in use": return "in use"
        case "cannot tell": return "could not be read"
        case "not supported": return "not supported"
        case "old order": return "left in its old order"
        default: return code
        }
    }

    /// The skipped files grouped by the reason, in plain words: "3 only in the cloud, 2 with two names".
    static func skipWords(_ result: Result) -> String {
        var order: [String] = []
        var counts: [String: Int] = [:]
        for reason in result.reasons where reason.state == "skipped" {
            if counts[reason.code] == nil { order.append(reason.code) }
            counts[reason.code, default: 0] += 1
        }
        return order.map { "\(counts[$0] ?? 0) \(codeWords($0, count: counts[$0] ?? 0))" }.joined(separator: ", ")
    }

    /// The job's closing note, one readable sentence: "12 fixed, 40 already fine, 6 skipped (3 only in the cloud, 2 two names),
    /// 1 could not be fixed. See the Run Log." A stopped run says what stays fixed instead.
    static func note(_ result: Result) -> String {
        if result.stopped {
            let kept = result.fixed == 0 ? "No file had been fixed yet."
                : "\(files(result.fixed)) \(result.fixed == 1 ? "was" : "were") fixed and \(result.fixed == 1 ? "stays" : "stay") fixed."
            return "Stopped. \(kept) The file in progress was not left half done. The job is waiting again; running it again carries on, and files already fixed are skipped."
        }
        var parts: [String] = []
        if result.fixed > 0 { parts.append("\(result.fixed) fixed") }
        if result.fine > 0 { parts.append("\(result.fine) already fine") }
        if result.skipped > 0 {
            let why = skipWords(result)
            parts.append("\(result.skipped) skipped" + (why.isEmpty ? "" : " (\(why))"))
        }
        if result.failed > 0 { parts.append("\(result.failed) could not be fixed") }
        if parts.isEmpty { return "Nothing needed fixing." }
        return parts.joined(separator: ", ") + "." + (result.failed > 0 || result.skipped > 0 ? " See the Run Log." : "")
    }

    /// The note of a stopped run. Without the worker's result (it was ended before it could report) it promises only what Stop always keeps:
    /// files already fixed stay fixed, and the file in progress is not changed.
    static func stoppedNote(_ result: Result?) -> String {
        guard var result else {
            return "Stopped. Files already fixed stay fixed, and the file in progress was not changed. The job is waiting again; running it again carries on."
        }
        result.stopped = true
        return note(result)
    }

    /// The sentence for a run that fixed nothing and failed on at least one file (the worker's exit status 1).
    static func failureNote(_ result: Result?) -> String {
        guard let result else { return "Failed. No file could be fixed. See the Run Log." }
        return "Failed. " + note(result)
    }

    /// The folder name the queue row shows ("in Films"): the folder the files share, or the nearest one they all sit in.
    static func folderName(of files: [URL]) -> String {
        guard let first = files.first else { return "" }
        var common = first.deletingLastPathComponent().pathComponents
        for url in files.dropFirst() {
            let parts = url.deletingLastPathComponent().pathComponents
            var keep = 0
            while keep < common.count, keep < parts.count, common[keep] == parts[keep] { keep += 1 }
            common = Array(common.prefix(keep))
        }
        return common.last.map { $0 == "/" ? "this Mac" : $0 } ?? ""
    }

    /// The job's settings line in the queue row.
    static func settingsSummary(_ count: Int) -> String {
        "Streaming layout · \(files(count)) · each is rewritten as a checked copy that replaces the original; nothing else changes"
    }
}
