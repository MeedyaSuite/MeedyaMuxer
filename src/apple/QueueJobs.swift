// The pure rules for the jobs of the queue: their kinds, which files they touch and which may wait together (D-313, D-315).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window is used here, so tests/queue_jobs_check.swift can check every rule on its own. The only look at the disk is
// following a link, so that two names of one file are seen as one file.

import Foundation // URL

/// What a job in the queue does. One queue holds every kind and runs one job at a time, in list order.
enum QueueJobKind: String, CaseIterable {
    case remux
    case iamfCopy
    case join
    case metadataSave
    /// Look up the catalogs and save a tagged copy, for one file (D-401).
    case lookupTag
    /// Save one version and angle (or one chosen path of scenes) of a disc as an ordinary file; made by the Disc sheet and never edited (D-469).
    case discSave
    /// Repair the streaming layout of many MP4, M4V, M4A and MOV files in place; made by Fix Streaming Layout and never edited (D-596).
    case layoutFix

    /// The words the Run Log banner uses for the job.
    var bannerWord: String {
        switch self {
        case .remux: return "Remux"
        case .iamfCopy: return "IAMF copy"
        case .join: return "Join"
        case .metadataSave: return "Metadata"
        case .lookupTag: return "Look up & tag"
        case .discSave: return "Disc"
        case .layoutFix: return "Streaming layout"
        }
    }

    /// The first line of a job's row in the queue.
    func rowTitle(source: String, clips: Int, output: String) -> String {
        switch self {
        case .remux: return "\(source) → \(output)"
        case .iamfCopy: return "IAMF copy · \(source) → \(output)"
        case .join: return "Join · \(clips == 1 ? "1 clip" : "\(clips) clips") → \(output)"
        case .metadataSave: return "Metadata · \(source) → \(output)"
        case .lookupTag: return "Look up & tag · \(source) → \(output)"
        case .discSave: return "Disc · \(source) → \(output)"
        // `clips` is the number of files and `output` the folder they share ("Streaming layout · 12 files in Films").
        case .layoutFix: return "Streaming layout · \(clips == 1 ? "1 file" : "\(clips) files") in \(output.isEmpty ? "this Mac" : output)"
        }
    }

    /// The words before the name on the status line while a job runs alone.
    var runningWords: String {
        switch self {
        case .remux: return "Remuxing"
        case .iamfCopy: return "Making the IAMF copy of"
        case .join: return "Joining"
        case .metadataSave: return "Saving the tags of"
        case .lookupTag: return "Looking up and tagging"
        case .discSave: return "Saving from the disc"
        case .layoutFix: return "Fixing the streaming layout of"
        }
    }
}

/// The files one job touches.
struct QueueFiles: Equatable {
    /// Every file the job reads.
    var inputs: [URL]
    /// The files it moves to the Trash or replaces; none for a job that only reads.
    var removes: [URL] = []
}

enum QueueJobRules {
    /// One name per file. Links are followed, and capital letters are ignored, because the usual Mac disk ignores them;
    /// on a disk that does not, this only refuses a little more than it must.
    static func key(_ url: URL) -> String { url.resolvingSymlinksInPath().standardizedFileURL.path.lowercased() }

    /// The first file that `first` moves or replaces and `second` reads, or nil.
    private static func taken(from second: QueueFiles, by first: QueueFiles) -> URL? {
        let gone = Set(first.removes.map(key))
        return second.inputs.first { gone.contains(key($0)) }
    }

    /// The file that stops `new` from joining the queue, or nil. It is refused both ways: the new job may not move or
    /// replace a file that a waiting or running job reads, and may not read a file one of them moves or replaces.
    static func clash(new: QueueFiles, existing: [QueueFiles]) -> URL? {
        for other in existing {
            if let file = taken(from: other, by: new) ?? taken(from: new, by: other) { return file }
        }
        return nil
    }

    /// The first file that a job moves or replaces before a later job has read it, or nil when the order is safe. An IAMF
    /// copy before its file's own job is safe; the other way round is not.
    static func orderProblem(_ jobs: [QueueFiles]) -> URL? {
        for (index, job) in jobs.enumerated() where !job.removes.isEmpty {
            for later in jobs.dropFirst(index + 1) {
                if let file = taken(from: later, by: job) { return file }
            }
        }
        return nil
    }

    /// The new order after moving the item at `index` by `offset` places, or nil when it would leave the list.
    static func moved<Item>(_ items: [Item], from index: Int, by offset: Int) -> [Item]? {
        guard items.indices.contains(index), items.indices.contains(index + offset), offset != 0 else { return nil }
        var changed = items
        changed.insert(changed.remove(at: index), at: index + offset)
        return changed
    }

    /// Whether the item may be moved: it stays in the list, and no file is taken away before a job that still needs it.
    /// `running` is true while a queue works and `jobs` starts with the job that is running (D-315 point 7): that job is
    /// fixed in first place, so it cannot be moved, and nothing can be moved past it.
    static func canMove(_ jobs: [QueueFiles], from index: Int, by offset: Int, running: Bool = false) -> Bool {
        if running && (index < 1 || index + offset < 1) { return false }
        guard let changed = moved(jobs, from: index, by: offset) else { return false }
        return orderProblem(changed) == nil
    }

    /// How far the item at `from` can travel toward `to` (a positive number is down), taken one legal `canMove` step at a time, so a drag
    /// never does what the Up and Down buttons would refuse (D-527). It stops at the first step that is not allowed; 0 means it cannot move.
    /// `to` is the place the item should end up at, in the same numbering as `from`.
    static func reachable(_ jobs: [QueueFiles], from index: Int, to target: Int, running: Bool = false) -> Int {
        // Nothing to do for the same place or a place outside the list.
        guard index != target, jobs.indices.contains(index), jobs.indices.contains(target) else { return 0 }
        // One step at a time toward the target.
        let step = target > index ? 1 : -1
        var list = jobs
        var at = index
        while at != target, canMove(list, from: at, by: step, running: running), let next = moved(list, from: at, by: step) {
            list = next
            at += step
        }
        return at - index
    }

    /// The sentence for a refused job. `file` is the shared file.
    static func clashMessage(_ file: URL) -> String {
        "A job in the queue needs \(file.lastPathComponent), and one of the two would move it to the Trash or replace it. "
            + "Remove that job first, or run the queue and add this one afterwards."
    }

    /// The sentence the quit question uses for waiting jobs.
    /// `kept` is false when this copy is not keeping a saved queue (it is not the first open copy, the saved file is blocked, or the
    /// last write failed): the sentence then says the waiting jobs will be lost, rather than promising they are kept (D-400).
    static func waitingWords(_ count: Int, kept: Bool = true) -> String {
        // The jobs are not being kept: say so plainly.
        if !kept {
            return count == 1 ? "1 job is waiting in the queue. This copy of MeedyaMuxer is not keeping a saved queue, so it will be lost if you quit."
                : "\(count) jobs are waiting in the queue. This copy of MeedyaMuxer is not keeping a saved queue, so they will be lost if you quit."
        }
        return count == 1 ? "1 job is waiting in the queue. It is kept and will be waiting when you open MeedyaMuxer again; nothing starts by itself."
            : "\(count) jobs are waiting in the queue. They are kept and will be waiting when you open MeedyaMuxer again; nothing starts by itself."
    }
}

/// The words and rules of the start button on the Remuxing tab (D-529). Window-free, so tests/queue_jobs_check.swift can test it.
enum RemuxAllNow {
    /// True when the button runs the one listed file straight away, ahead of the queue (nothing else is waiting). Otherwise it adds the
    /// ready files to the queue and starts the queue, so jobs already waiting run too.
    static func runsAlone(listed: Int, waiting: Int) -> Bool { listed <= 1 && waiting == 0 }

    /// The button's name: "Remux Now" for one file with nothing waiting, otherwise "Remux All Now (3)" with the number of ready files.
    static func label(listed: Int, ready: Int, waiting: Int) -> String {
        runsAlone(listed: listed, waiting: waiting) ? "Remux Now" : "Remux All Now (\(ready))"
    }

    /// One plain sentence saying why the button is grey, or nil when it can be pressed.
    static func disabledReason(running: Bool, inspecting: Bool, listed: Int, ready: Int) -> String? {
        if running { return "A job is already running. Wait for it to finish, or press Stop." }
        if inspecting { return "The files are still being read." }
        if listed == 0 { return "Add a file first." }
        if ready == 0 { return "No file is ready yet. The note under each file says what it needs." }
        return nil
    }

    /// The tooltip: why the button is grey, or what pressing it does, including that jobs already waiting run too.
    static func help(running: Bool, inspecting: Bool, listed: Int, ready: Int, waiting: Int) -> String {
        if let why = disabledReason(running: running, inspecting: inspecting, listed: listed, ready: ready) { return why }
        if runsAlone(listed: listed, waiting: waiting) { return "Remux this file now. The queue is empty, so nothing else runs." }
        let files = ready == 1 ? "1 ready file" : "\(ready) ready files"
        let jobs = waiting == 0 ? "" : " The \(waiting == 1 ? "1 job" : "\(waiting) jobs") already waiting in the queue run too."
        return "Add the \(files) to the queue and start the queue now." + jobs
    }

    /// The Run Log line for a file that was not queued, with the reason. The file stays in the list.
    static func notQueuedLine(name: String, reason: String) -> String {
        "\(name) was not queued: \(reason) It is still in the list."
    }
}

/// The rules for one file chosen for a queued Look Up & Tag (D-401). Window-free, so tests/queue_jobs_check.swift can test it.
enum LookupQueueRules {
    /// The file types the lookup takes (the Metadata tab's: MKV, MP4, M4V and MOV).
    static let acceptedTypes: Set<String> = ["mkv", "mp4", "m4v", "mov"]
    /// The television recording types, which are shown as they are and never tagged.
    static let televisionTypes: Set<String> = ["ts", "m2ts", "mts"]

    /// The name of the folder a file's package goes in.
    static func packageName(_ file: URL) -> String { file.deletingPathExtension().lastPathComponent + " - library package" }

    /// One plain sentence saying why `file` cannot be added, or nil when it can.
    /// - Parameters:
    ///   - file: the chosen file.
    ///   - alreadyChosen: the files chosen before it in this same choice.
    ///   - folder: the folder the packages are saved in.
    ///   - folderHas: whether a name already exists in that folder.
    ///   - isReserved: whether a job already in the queue keeps that package name in the folder.
    ///   - existing: the files of the jobs already in the queue.
    static func refusal(file: URL, alreadyChosen: [URL], folder: URL, folderHas: (String) -> Bool,
                        isReserved: (String) -> Bool, existing: [QueueFiles]) -> String? {
        let kind = file.pathExtension.lowercased()
        if televisionTypes.contains(kind) {
            return "\(file.lastPathComponent) is a television recording. It is shown as it is and cannot be tagged."
        }
        if !acceptedTypes.contains(kind) {
            return "\(file.lastPathComponent) is not an MKV, MP4, M4V or MOV file."
        }
        if alreadyChosen.contains(where: { QueueJobRules.key($0) == QueueJobRules.key(file) }) {
            return "\(file.lastPathComponent) was chosen twice, so it was added once."
        }
        let name = packageName(file)
        if folderHas(name) { return "\(name) is already in that folder." }
        if isReserved(name) {
            return "A job in the queue already saves \(name) there."
        }
        if let taken = QueueJobRules.clash(new: QueueFiles(inputs: [file]), existing: existing) {
            return QueueJobRules.clashMessage(taken)
        }
        return nil
    }
}

/// Whether a failed job may go back in the queue (D-378).
enum PutBack {
    /// The answer to "may it go back".
    enum Decision: Equatable {
        /// It may, and nothing runs until the person presses Run Queue.
        case allowed
        /// Another waiting or running job reads or replaces this file.
        case clash(URL)
        /// Another waiting job already saves under the same output name.
        case nameTaken
    }

    /// The same clash check a new job gets, plus a check that its output name is still free.
    /// - Parameters:
    ///   - files: what the failed job reads and replaces.
    ///   - destinationKey: the key of the output name it reserved.
    ///   - existing: the files of the waiting jobs and of the running one.
    ///   - reservedKeys: the output names kept by the waiting jobs and the running one.
    static func decide(files: QueueFiles, destinationKey: String, existing: [QueueFiles], reservedKeys: Set<String>) -> Decision {
        // The existing rule that stops two queued jobs from fighting over one file.
        if let file = QueueJobRules.clash(new: files, existing: existing) { return .clash(file) }
        // Two jobs may not save to one output name.
        if reservedKeys.contains(destinationKey) { return .nameTaken }
        return .allowed
    }
}

/// Whether Trim and Chapters may be used on a file while a queue runs, and whether an editor's save may go ahead (D-528).
/// The other copies of the app are kept out by FileClaims; these rules cover the jobs of this copy.
enum FileUseRules {
    /// The sentence for a file the running job reads or writes.
    static func runningWords(_ file: URL) -> String {
        "The running job is using \(file.lastPathComponent). Wait for it to finish, or choose a file it is not using."
    }

    /// The sentence for a file a job would move to the Trash or replace.
    static func goneWords(_ file: URL) -> String {
        "A job in the queue would move \(file.lastPathComponent) to the Trash or replace it, so it cannot be edited now."
    }

    /// The sentence for a save that the queue now forbids; the edits stay in the editor.
    static func saveWords(_ file: URL) -> String {
        "Not saved: a job in the queue now uses \(file.lastPathComponent). Your edits are kept; save again when the queue is done."
    }

    /// The sentence for a save whose file has gone.
    static func missingWords(_ file: URL) -> String {
        "Not saved: \(file.lastPathComponent) is no longer where it was. Your edits are kept."
    }

    /// True when the job touches the file in any way (reads it, moves it or replaces it).
    private static func uses(_ job: QueueFiles, _ file: URL) -> Bool {
        let name = QueueJobRules.key(file)
        return (job.inputs + job.removes).contains { QueueJobRules.key($0) == name }
    }

    /// True when the job moves the file to the Trash or replaces it.
    private static func removes(_ job: QueueFiles, _ file: URL) -> Bool {
        let name = QueueJobRules.key(file)
        return job.removes.contains { QueueJobRules.key($0) == name }
    }

    /// Why a file may not be opened for Trim or Chapters now, or nil.
    /// - Parameters: `running` the job running now (nil when none); `waiting` the jobs that wait or stopped for review;
    ///   `replacing` true when the editor would rewrite the file itself (Chapters in place), so any job reading it also blocks.
    static func openRefusal(file: URL, running: QueueFiles?, waiting: [QueueFiles], replacing: Bool) -> String? {
        if let running, uses(running, file) { return runningWords(file) }
        for job in waiting + (running.map { [$0] } ?? []) where removes(job, file) { return goneWords(file) }
        if replacing, waiting.contains(where: { uses($0, file) }) { return goneWords(file) }
        return nil
    }

    /// Why an editor's save must be refused now, or nil. Checked again at save time, because a job may have claimed the file
    /// since the editor opened. `exists` is whether the file is still on the disk.
    static func saveRefusal(file: URL, jobs: [QueueFiles], exists: Bool, replacing: Bool) -> String? {
        if !exists { return missingWords(file) }
        if jobs.contains(where: { removes($0, file) || (replacing && uses($0, file)) }) { return saveWords(file) }
        return nil
    }

    /// True when `job` would start while an editor is open on a file it moves, replaces, or (for an in-place editor) reads;
    /// the job then waits until the editor is closed.
    static func startBlocked(job: QueueFiles, openFiles: [URL], replacing: Bool) -> Bool {
        openFiles.contains { removes(job, $0) || (replacing && uses(job, $0)) }
    }
}
