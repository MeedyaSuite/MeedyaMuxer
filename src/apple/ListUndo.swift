// Undo for Clear Input Files, removing one input row and removing a waiting job (D-534, issue #697).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The pure part. Nothing here draws a window or reads the app's own lists: the snapshots are generic over the app's own
// types (the file facts, the per-file option record, the edited chapters and so on), so tests/list_undo_check.swift can run
// every rule with plain stand-ins and no window (built by tests/test_list_undo.py).
//
// Why a stack of its own and not the system's UndoManager: the app already replaces the Edit menu's Undo item (ChapterCommands),
// because the chapter editor keeps its own undo list per file. The replaced item decides who is asked first: the open chapter
// editor (and a text field being typed in) always go first, and only when neither applies does this list answer. An UndoManager
// would not keep a snapshot's picture folders in view for `chapterFolderInUse`; this stack can list them.

import Foundation

/// A trim section as it was typed: the typed text and the unit (Time or Frame) it was typed in. Never a bare string without a unit,
/// because "240" to "4800" means seconds in one unit and frames in the other (TrimUnitSwitch).
struct TrimMemory: Equatable {
    /// Start text as typed; empty means from the beginning.
    var start: String
    /// End text as typed; empty means to the end.
    var end: String
    /// How the section is asked to start ("" for the Settings value, "lead-in", "recompress" or "keyframe").
    var method: String
    /// The unit it was typed in: "time" or "frames".
    var unit: String
}

/// A file's size and last-modified time, used to see whether a file is still the file that was removed.
struct FileStamp: Equatable {
    /// Size in bytes.
    var size: Int64
    /// Last-modified time, in seconds since 1970.
    var modified: Double

    /// Read a file's stamp, or nil when the file is not there. A link is followed, so the stamp is the file's own.
    static func read(_ url: URL) -> FileStamp? {
        // The real file behind any link.
        let real = url.resolvingSymlinksInPath().path
        guard let attributes = try? FileManager.default.attributesOfItem(atPath: real),
              let size = attributes[.size] as? NSNumber, let date = attributes[.modificationDate] as? Date else { return nil }
        return FileStamp(size: size.int64Value, modified: date.timeIntervalSince1970.rounded(.down))
    }
}

/// Everything the window knew about one input row, so that Undo can put it back exactly. The sparse option record is kept as it was
/// (only what the person changed for the file), never a full copy, so later Batch Defaults changes still reach the restored file.
struct FileMemory<Facts, Override, Chapters, Blank> {
    /// The file.
    var source: URL
    /// Its size and date when it was removed, checked again on Undo.
    var stamp: FileStamp?
    /// What reading the file found.
    var facts: Facts?
    /// The options changed for this file only.
    var override: Override?
    /// The format given to the file automatically.
    var automaticFormat: String?
    /// Its ALAC donor choices.
    var alac: [String: Int]?
    /// The output name the person typed, without its extension.
    var customName: String?
    /// The trim section, with its unit.
    var trim: TrimMemory?
    /// The edited chapters (the picture folder they carry is kept while this memory exists).
    var chapters: Chapters?
    /// The per-file "make pictures for chapters without one" choice.
    var pictureChoice: Bool?
    /// The chapters whose automatic blank removal the person undid.
    var blank: Blank?
    /// What the Auro-3D check found, by track.
    var auro: [Int: String]?
    /// True when the file could not be checked for Auro-3D at all.
    var auroUnchecked = false
    /// True when reading the file had failed; the reason is kept so the row's readiness line comes back the same.
    var failed = false
    /// Why reading failed.
    var failureReason: String?
}

/// A waiting job taken out of the queue: the job, where it stood, the name it reserved and the facts taken when it was added.
struct JobMemory<Job, Added> {
    /// The job.
    var job: Job
    /// Its place in the waiting list.
    var index: Int
    /// The key of the output name it reserved.
    var destinationKey: String
    /// The files' size and time taken when it was added (D-400), kept so Undo can tell if an input changed since.
    var added: Added?
    /// Jobs removed together with this one and brought back together with it (the IAMF copy that goes with a remux).
    var companions: [JobMemory<Job, Added>] = []
}

/// What an Undo step undoes.
enum ListUndoKind: Equatable {
    /// Clear Input Files: the whole list.
    case clear
    /// One input row removed with its x, Remove from List or the Delete key.
    case removeFile
    /// One waiting job removed from the queue.
    case removeJob
}

/// One step of Undo.
struct ListUndoEntry<File, Job> {
    /// What it undoes.
    var kind: ListUndoKind
    /// The rows, in the order they were listed (empty for a job).
    var files: [File] = []
    /// The job (nil for a list step).
    var job: Job?
    /// The name in the Edit menu: "Undo Clear Input Files" and so on.
    var title: String {
        switch kind {
        case .clear: return "Clear Input Files"
        case .removeFile: return "Remove File"
        case .removeJob: return "Remove Job"
        }
    }
}

/// The steps that can be undone, newest last. Bounded, so memory and kept picture folders are not held for ever.
struct ListUndoStack<Entry> {
    /// The most steps kept; the oldest goes when a newer one would pass it.
    static var limit: Int { 10 }
    /// The kept steps, newest last.
    private(set) var entries: [Entry] = []

    /// True when there is something to undo.
    var canUndo: Bool { !entries.isEmpty }
    /// The step Undo would undo.
    var newest: Entry? { entries.last }

    /// Keep a step. Returns the steps pushed out (the oldest), so the caller can let go of what they held.
    mutating func push(_ entry: Entry) -> [Entry] {
        entries.append(entry)
        // Over the limit: the oldest go.
        let extra = max(0, entries.count - Self.limit)
        let dropped = Array(entries.prefix(extra))
        entries.removeFirst(extra)
        return dropped
    }

    /// Take the newest step out, to undo it.
    mutating func pop() -> Entry? { entries.popLast() }

    /// Keep a step that could not be undone for now (it stays the newest).
    mutating func putBack(_ entry: Entry) { entries.append(entry) }

    /// Let every step go (quit, or the list can no longer be reached). Returns them so what they held can be released.
    mutating func removeAll() -> [Entry] {
        let all = entries
        entries = []
        return all
    }
}

/// The rules for undoing, as plain functions.
enum ListUndoRules {
    /// What was open or running when Undo was pressed.
    struct Situation {
        /// A sheet or window (options, trim, chapters, black bars, disc, metadata edit) is open over the list.
        var sheetOpen = false
        /// The step is a job and the queue's waiting list cannot be changed right now.
        var queueLocked = false
    }

    /// The one-line reason Undo must wait, or nil when it may go ahead.
    static func refusal(for kind: ListUndoKind, _ situation: Situation) -> String? {
        if situation.sheetOpen { return "Close the open window first, then press Undo again." }
        if kind == .removeJob && situation.queueLocked { return "The queue cannot be changed right now. Press Undo again when it can." }
        return nil
    }

    /// What to do with one removed row.
    enum Verdict: Equatable {
        /// Put it back.
        case restore
        /// Leave it out, for this reason (one short sentence).
        case skip(String)
    }

    /// Decide whether a removed row may come back.
    /// - Parameters:
    ///   - name: the file's name, for the reason.
    ///   - then: its stamp when it was removed.
    ///   - now: its stamp now, nil when the file is gone.
    ///   - alreadyListed: the same file was added again since; the newer entry wins and nothing is overwritten.
    static func judge(name: String, then: FileStamp?, now: FileStamp?, alreadyListed: Bool) -> Verdict {
        if alreadyListed { return .skip("\(name) was added again, so the new entry is kept.") }
        guard let now else { return .skip("\(name) is no longer there.") }
        if let then, then != now { return .skip("\(name) has changed since it was removed.") }
        return .restore
    }

    /// Whether a typed output name may come back: not when another listed file or a waiting job now uses it (compared without
    /// capitals, as the output name rules do).
    static func nameMayReturn(_ name: String, takenBy others: [String]) -> Bool {
        let wanted = name.lowercased()
        return !others.contains { $0.lowercased() == wanted }
    }

    /// What to do with a removed trim section (TrimUnitSwitch decides; a section is never read in a unit it was not typed in).
    /// - Parameters:
    ///   - memory: the section as typed, with its unit; nil when the file had none.
    ///   - currentUnit: the unit in force now.
    ///   - typedSections: how many sections now hold typed text.
    static func trim(_ memory: TrimMemory?, currentUnit: String, typedSections: Int) -> TrimUnitSwitch.Restore {
        TrimUnitSwitch.restore(jobUnit: memory?.unit ?? currentUnit, currentUnit: currentUnit, hasSection: memory != nil,
                               typedSections: typedSections)
    }

    /// The one line said after an Undo.
    /// - Parameters:
    ///   - title: the step's name.
    ///   - restored: how many rows or jobs came back.
    ///   - notes: reasons for anything left out or changed.
    static func summary(title: String, restored: Int, notes: [String]) -> String {
        let head = restored == 0 ? "Nothing could be brought back." : "Undid \(title.lowercased()): \(restored) back."
        // One line: the first reason in full, the rest counted.
        guard let first = notes.first else { return head }
        let more = notes.count > 1 ? " (and \(notes.count - 1) more)" : ""
        return "\(head) \(first)\(more)"
    }
}
