// Sorts dropped and chosen items into files to add and items to name as skipped (D-531, D-546).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pure Foundation code with no window or app state, so one test program can run it on real temporary folders and Joining can share it later.
// How it fits the project: every way of getting files in (Add Files, a drop, Open With, Open) hands its items to `scan`, which walks
// folders, keeps the media and records everything else with a reason; `note` turns the reasons into the one quiet line the window shows.
import Foundation

/// The rules for folders and mixed drops: what is kept, what is skipped and how the skipped are worded.
enum DroppedFiles {
    /// A folder or drop holding more than this many media files asks before adding them (D-531).
    static let askAbove = 100
    /// The most names listed in the note before "and N more".
    static let namesShown = 2
    /// The deepest folder level walked; symlinks are never followed, so this only guards against odd file systems.
    static let deepest = 40

    /// Why an item was not added. The raw order is the order the reasons appear in the note.
    enum Reason: Int, Comparable {
        // A file that is not of an accepted type.
        case notMedia
        // A hidden file or folder inside a folder that was walked.
        case hidden
        // An app, bundle or other package: a folder the system treats as one file.
        case package
        // A symbolic link inside a folder that was walked (it could point anywhere, or loop).
        case shortcut
        // A disc folder or disc image found in a drop with other things, or inside a folder.
        case disc
        // A folder that could not be read.
        case unreadable
        // A folder inside a walked folder that lives on another disk (only when the walk stays on one disk, for Fix Streaming Layout).
        case otherVolume

        /// Orders the reasons for the note.
        static func < (a: Reason, b: Reason) -> Bool { a.rawValue < b.rawValue }
    }

    /// One item that was not added, with its reason.
    struct Skipped: Equatable {
        // Where it is.
        let url: URL
        // Why it was left out.
        let reason: Reason
    }

    /// The extra rules of a walk that fixes files in place (Fix Streaming Layout, D-596). Left out (nil), a walk behaves as it always did.
    struct LayoutWalk {
        /// Names the disk an item is on; two items on one disk give the same text. Tests give their own lookup.
        var volumeOf: (URL) -> String? = DroppedFiles.volumeName
    }

    /// The disk an item is on, as text, or nil when the file system does not say.
    static func volumeName(_ url: URL) -> String? {
        // The volume's own identifier is the most exact answer.
        if let id = (try? url.resourceValues(forKeys: [.volumeIdentifierKey]))?.volumeIdentifier { return String(describing: id) }
        return nil
    }

    /// The result of looking at a drop: the media to add, in order, and everything else with its reason.
    struct Scan: Equatable {
        // Media files to add, in the order found (dropped order, folders sorted by name).
        var files: [URL] = []
        // Items not added.
        var skipped: [Skipped] = []
    }

    /// Looks at the dropped or chosen items and sorts them. Reads the disk, so call it off the main thread.
    /// - Parameters: urls the items in order; accepts true when a file's type is wanted; isDisc true when an item is a disc folder or image
    ///   (the disc check, D-484); anyDirectFile true when a file named directly is kept whatever its type (the Properties tab reads any file).
    /// - Returns: the files and the skipped items. A disc, a package, a hidden item or a link is never expanded or added.
    ///   `layout` is given only by Fix Streaming Layout: a cloud stub inside a folder is kept (so it is named as "only in the cloud"
    ///   and never downloaded) and a folder on another disk is named and not entered.
    static func scan(_ urls: [URL], accepts: (URL) -> Bool, isDisc: (URL) -> Bool, anyDirectFile: Bool = false,
                     layout: LayoutWalk? = nil) -> Scan {
        // The result being built.
        var result = Scan()
        // Visit each dropped item in order; each chosen item's own disk is the one its folders must stay on.
        for url in urls {
            visit(url, topLevel: true, depth: 0, accepts: accepts, isDisc: isDisc, anyDirectFile: anyDirectFile, into: &result,
                  layout: layout, disk: layout?.volumeOf(url))
        }
        return result
    }

    /// Looks at one item, and for a plain folder at everything inside it.
    /// - Parameters: url the item; topLevel true for an item the person chose or dropped (hidden and link rules apply only inside folders);
    ///   depth how many folders deep it is; the rest as in `scan`; result where files and skipped items are added.
    private static func visit(_ url: URL, topLevel: Bool, depth: Int, accepts: (URL) -> Bool, isDisc: (URL) -> Bool,
                              anyDirectFile: Bool, into result: inout Scan, layout: LayoutWalk?, disk: String?) {
        // What the file system says about it (a failed read leaves the flags false, so it is judged by its name).
        let keys: Set<URLResourceKey> = [.isDirectoryKey, .isSymbolicLinkKey, .isPackageKey]
        let values = try? url.resourceValues(forKeys: keys)
        // Inside a folder, hidden items and links are left alone and named.
        if !topLevel {
            // A cloud stub (".Film.mp4.icloud") is kept as it is when the walk asks, so the repair names it and never downloads it.
            if layout != nil, let real = stubName(url), accepts(url.deletingLastPathComponent().appendingPathComponent(real)) {
                result.files.append(url); return
            }
            // A name that starts with a dot is hidden.
            if url.lastPathComponent.hasPrefix(".") { result.skipped.append(Skipped(url: url, reason: .hidden)); return }
            // A link is never followed.
            if values?.isSymbolicLink == true { result.skipped.append(Skipped(url: url, reason: .shortcut)); return }
        }
        // The disc check comes before anything else, so a disc is never expanded into its files.
        if isDisc(url) { result.skipped.append(Skipped(url: url, reason: .disc)); return }
        // A package (an app, a library) is one thing, not a folder of media.
        if values?.isPackage == true { result.skipped.append(Skipped(url: url, reason: .package)); return }
        // A plain folder: walk what is inside it, sorted by name the way Finder sorts.
        if values?.isDirectory == true {
            // A folder on another disk is named, not entered, when the walk stays on one disk.
            if !topLevel, let layout, let disk, let there = layout.volumeOf(url), there != disk {
                result.skipped.append(Skipped(url: url, reason: .otherVolume)); return
            }
            // Too deep or unreadable folders are named, not skipped silently.
            guard depth < deepest, let names = try? FileManager.default.contentsOfDirectory(atPath: url.path) else {
                result.skipped.append(Skipped(url: url, reason: .unreadable)); return
            }
            // Natural order, so "Part 2" comes before "Part 10".
            for name in names.sorted(by: { $0.localizedStandardCompare($1) == .orderedAscending }) {
                visit(url.appendingPathComponent(name), topLevel: false, depth: depth + 1, accepts: accepts, isDisc: isDisc,
                      anyDirectFile: anyDirectFile, into: &result, layout: layout, disk: disk)
            }
            return
        }
        // A file: kept when its type is wanted, or when it was named directly and any file is wanted.
        if accepts(url) || (topLevel && anyDirectFile) { result.files.append(url) } else { result.skipped.append(Skipped(url: url, reason: .notMedia)) }
    }

    /// The real name inside a cloud stub's name (".Film.mp4.icloud" gives "Film.mp4"), or nil when the name is not a stub.
    static func stubName(_ url: URL) -> String? {
        let name = url.lastPathComponent
        // A stub starts with a dot and ends with ".icloud", with a name between.
        guard name.hasPrefix("."), name.lowercased().hasSuffix(".icloud"), name.count > ".x.icloud".count - 1 else { return nil }
        return String(name.dropFirst().dropLast(".icloud".count))
    }

    /// True when the person is asked before adding this many files (more than `askAbove`).
    static func needsAsk(_ count: Int) -> Bool { count > askAbove }

    /// The question asked for a big folder, for example "Add all 240 files?".
    static func question(_ count: Int) -> String { "Add all \(count) files?" }

    /// Names up to `namesShown` items, then "and N more": "a.txt, b.jpg and 1 more".
    static func names(_ items: [Skipped]) -> String {
        // The first few names.
        let shown = items.prefix(namesShown).map { $0.url.lastPathComponent }
        // Everything past those.
        let more = items.count - shown.count
        // Join them in plain English.
        let list = shown.joined(separator: ", ")
        return more > 0 ? "\(list) and \(more) more" : list
    }

    /// The one quiet line naming what was skipped and why, or nil when nothing was skipped.
    /// - Parameters: skipped the items; accepted what the tab takes, finishing "that are not …" ("video or sound").
    static func note(_ skipped: [Skipped], accepted: String = "video or sound") -> String? {
        // Nothing to say.
        guard !skipped.isEmpty else { return nil }
        // One sentence per reason, in reason order.
        var sentences: [String] = []
        for reason in Set(skipped.map(\.reason)).sorted() {
            // The items with this reason, in the order met.
            let items = skipped.filter { $0.reason == reason }
            // How many.
            let count = items.count
            // "1 file" or "3 files" and so on.
            func many(_ one: String, _ plural: String) -> String { count == 1 ? "1 \(one)" : "\(count) \(plural)" }
            // The sentence for this reason.
            switch reason {
            case .notMedia: sentences.append("Skipped \(many("file", "files")) that \(count == 1 ? "is" : "are") not \(accepted): \(names(items)).")
            case .hidden: sentences.append("Skipped \(many("hidden file or folder", "hidden files or folders")): \(names(items)).")
            case .package: sentences.append("Skipped \(many("app or package", "apps or packages")): \(names(items)).")
            case .shortcut: sentences.append("Skipped \(many("link", "links")) (links are not followed): \(names(items)).")
            case .disc: sentences.append("Did not open \(many("disc", "discs")) found with other items: \(names(items)). Drop a disc on its own to save from it.")
            case .unreadable: sentences.append("Could not read \(many("folder", "folders")): \(names(items)).")
            case .otherVolume: sentences.append("Did not open \(many("folder", "folders")) on another disk: \(names(items)). Choose \(count == 1 ? "it on its" : "them on their") own to include \(count == 1 ? "it" : "them").")
            }
        }
        return sentences.joined(separator: " ")
    }
}
