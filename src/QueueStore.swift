// The waiting queue saved to disk, so it survives a quit or a crash (D-315, D-387, D-378, issue #503).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No window is used here, and the folder the file lives in is a parameter, so tests/queue_store_check.swift can check every
// rule in a scratch folder without touching the real Application Support folder. Nothing here ever starts a job.

import Foundation // JSON, files and folders

/// One file a job reads, with what was true of it when the job was saved, so a changed file is noticed when the job runs.
struct SavedFile: Codable, Equatable {
    /// The full path of the file.
    var path: String
    /// Its size in bytes when saved.
    var size: Int64
    /// Its last-modified time when saved, in seconds since 1970.
    var modified: Double
}

/// One job as it is kept on disk: the answers it was added with (D-350) and the frozen request for the worker.
struct SavedJob: Codable, Equatable {
    /// The kind of job: the raw text of `QueueJobKind` ("remux", "iamfCopy", "join" or "metadataSave").
    var kind: String
    /// Every file the job reads, in order. The first is the job's own file (a join's first clip).
    var inputs: [SavedFile]
    /// The folder the result is saved in.
    var folder: String
    /// The key of the output name the job keeps, so two jobs never claim one name.
    var destinationKey: String
    /// Whether the original file goes to the Trash afterwards.
    var trashesSource: Bool
    /// Whether the job replaces the original (the old file goes to the Trash).
    var replacesOriginal: Bool
    /// The words under the job's name in the queue.
    var settingsSummary: String
    /// The frozen arguments for the worker.
    var arguments: [String]
    /// How many details the person agreed this job may leave out.
    var agreedCount: Int
    /// The name the result is saved as.
    var outputName: String
    /// The name the person typed, if any.
    var typedName: String?
    /// The answer about stopping a running Time Machine backup ("stop" or "leave"), nil until asked.
    var timeMachineAnswer: String?
    /// For a metadata save: the edits as the worker reads them.
    var metadataEdits: String?
    /// The Auro-3D "protect tracks that cannot be checked" setting as it was when the job was added.
    var protectsUnchecked: Bool
}

/// Everything that is kept: the waiting jobs, and the job that was running, so a crash can be told about it.
struct SavedQueue: Codable, Equatable {
    /// The file's format number. A file with a higher number than this program knows is not read.
    var version: Int
    /// The jobs waiting, in order.
    var waiting: [SavedJob]
    /// The job that was running when the file was last written, or nil.
    var running: SavedJob?
}

/// The ways reading the file can end.
enum QueueLoad: Equatable {
    /// There is no saved queue yet.
    case none
    /// The saved queue was read.
    case loaded(SavedQueue)
    /// The file could not be used. `message` says so in plain words; `keptAs` is where the file now lies, renamed.
    case ignored(message: String, keptAs: URL?)
}

/// Reads and writes the saved queue in one folder.
struct QueueStore {
    /// The format number this program writes and reads.
    static let currentVersion = 1
    /// The file's name inside the folder.
    static let fileName = "queue.json"

    /// The folder that holds the file. The app passes its own folder in Application Support; tests pass a scratch one.
    let folder: URL

    /// The saved file.
    var file: URL { folder.appendingPathComponent(Self.fileName) }

    /// Write the queue. The file is replaced in one step, so a crash while writing leaves the old file whole.
    /// An empty queue is written as an empty list; the file is never deleted.
    func save(waiting: [SavedJob], running: SavedJob?) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        // A stable layout makes the file easy to read and compare.
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(SavedQueue(version: Self.currentVersion, waiting: waiting, running: running))
        // .atomic writes to a temporary file and renames it over the old one.
        try data.write(to: file, options: .atomic)
    }

    /// Read the queue back. A file that cannot be read, is damaged or was written by a newer version is renamed beside the
    /// original (never deleted) and reported, and the app starts with an empty queue.
    func load() -> QueueLoad {
        guard FileManager.default.fileExists(atPath: file.path) else { return .none }
        guard let data = try? Data(contentsOf: file) else {
            return ignore("The saved queue could not be read, so it was not used.")
        }
        // The version is read on its own first, so a newer file that has other shapes is still recognised as newer.
        struct VersionOnly: Decodable { var version: Int }
        guard let found = try? JSONDecoder().decode(VersionOnly.self, from: data) else {
            return ignore("The saved queue is damaged, so it was not used.")
        }
        if found.version > Self.currentVersion {
            return ignore("The saved queue was made by a newer MeedyaMuxer, so it was not used.")
        }
        guard let queue = try? JSONDecoder().decode(SavedQueue.self, from: data) else {
            return ignore("The saved queue is damaged, so it was not used.")
        }
        return .loaded(queue)
    }

    /// Rename the unusable file beside itself and describe what happened.
    private func ignore(_ why: String) -> QueueLoad {
        let stamp = Int(Date().timeIntervalSince1970)
        var target = folder.appendingPathComponent("queue.unusable-\(stamp).json")
        var number = 1
        // Never replace a file that is already there.
        while FileManager.default.fileExists(atPath: target.path) {
            target = folder.appendingPathComponent("queue.unusable-\(stamp)-\(number).json")
            number += 1
        }
        do {
            try FileManager.default.moveItem(at: file, to: target)
            return .ignored(message: why + " The file was kept as \(target.lastPathComponent) in the same folder.", keptAs: target)
        } catch {
            // The rename failed: the file stays where it is, and the caller must not save over it (see `keptAs` being nil).
            return .ignored(message: why + " The file could not be renamed, so it is still in place.", keptAs: nil)
        }
    }
}

/// What the disk says about a file.
struct FileFacts {
    /// Whether the file is there.
    var exists: (String) -> Bool
    /// Its size and last-modified time, or nil when it cannot be read.
    var look: (String) -> (size: Int64, modified: Double)?

    /// The real disk.
    static var live: FileFacts {
        FileFacts(exists: { FileManager.default.fileExists(atPath: $0) }, look: { path in
            guard let attributes = try? FileManager.default.attributesOfItem(atPath: path) else { return nil }
            let size = (attributes[.size] as? NSNumber)?.int64Value ?? 0
            let modified = (attributes[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
            return (size, modified)
        })
    }

    /// The file's own facts for a new saved record, or zeros when they cannot be read.
    func saved(_ path: String) -> SavedFile {
        let seen = look(path)
        return SavedFile(path: path, size: seen?.size ?? 0, modified: seen?.modified ?? 0)
    }
}

/// The rules for bringing a saved queue back and for checking a job again when it runs. Nothing here runs a job.
enum QueueRestore {
    /// A job that came back as a failure, with the sentence for its row.
    struct Failure: Equatable {
        /// The job.
        var job: SavedJob
        /// One plain sentence for the Finished Jobs row, starting with "Failed.".
        var sentence: String
        /// Whether the row offers Put Back in Queue.
        var canPutBack: Bool
    }

    /// The first input that is no longer on the disk, or nil.
    private static func missing(_ job: SavedJob, _ facts: FileFacts) -> SavedFile? {
        job.inputs.first { !facts.exists($0.path) }
    }

    /// The sentence for a job whose file is gone.
    static func missingSentence(_ file: SavedFile) -> String {
        "Failed. Source missing: \(URL(fileURLWithPath: file.path).lastPathComponent) is no longer where it was, so the job was not run."
    }

    /// The sentence for a job whose chapter pictures were cleared away.
    static let picturesGoneSentence = "Failed. The chapter pictures for this job were removed, so it cannot run; open the file again to redo the chapters."

    /// The chapter-picture folder a saved job's request names (the "pictureFolder" inside its "chapters"), or nil when it has none.
    static func pictureFolder(of job: SavedJob) -> String? {
        // The request is the text after "--job" in the arguments.
        guard let at = job.arguments.firstIndex(of: "--job"), job.arguments.indices.contains(at + 1),
              let object = try? JSONSerialization.jsonObject(with: Data(job.arguments[at + 1].utf8)) as? [String: Any],
              let chapters = object["chapters"] as? [String: Any],
              let folder = chapters["pictureFolder"] as? String, !folder.isEmpty else { return nil }
        return folder
    }

    /// The files of a saved job for the clash rule.
    static func files(_ job: SavedJob) -> QueueFiles {
        let urls = job.inputs.map { URL(fileURLWithPath: $0.path) }
        return QueueFiles(inputs: urls, removes: job.trashesSource || job.replacesOriginal ? Array(urls.prefix(1)) : [])
    }

    /// Sort a loaded queue into the jobs that wait and those that come back as failures.
    /// - A job whose file is gone is a clear "source missing" failure, never dropped.
    /// - A job that clashes with an earlier one, or saves under the same output name, is a failure with the reason.
    /// - The job that was running at a crash is a failure that offers Put Back in Queue (D-378).
    /// Nothing is started.
    static func settle(_ queue: SavedQueue, facts: FileFacts) -> (waiting: [SavedJob], failed: [Failure]) {
        var waiting: [SavedJob] = []
        var failed: [Failure] = []
        var names: Set<String> = []
        for job in queue.waiting {
            if let gone = missing(job, facts) {
                failed.append(Failure(job: job, sentence: missingSentence(gone), canPutBack: false))
            } else if names.contains(job.destinationKey) {
                failed.append(Failure(job: job, sentence: "Failed. Another waiting job saves under the same name (\(job.outputName)).",
                                      canPutBack: false))
            } else if let folder = pictureFolder(of: job), !facts.exists(folder) {
                // The pictures its chapters carry were cleared away, so it could only fail later; say so now.
                failed.append(Failure(job: job, sentence: picturesGoneSentence, canPutBack: false))
            } else if let file = QueueJobRules.orderProblem((waiting + [job]).map(files)) {
                // The saved order was approved when the jobs were added, so only "a later job reads a file an earlier one
                // removed" is refused here; an IAMF copy saved just before its file's own job is fine.
                failed.append(Failure(job: job, sentence: "Failed. \(file.lastPathComponent) is moved to the Trash or replaced by a job before it, so this job could not read it.",
                                      canPutBack: false))
            } else {
                names.insert(job.destinationKey)
                waiting.append(job)
            }
        }
        if let job = queue.running {
            if let gone = missing(job, facts) {
                failed.insert(Failure(job: job, sentence: missingSentence(gone), canPutBack: false), at: 0)
            } else if let folder = pictureFolder(of: job), !facts.exists(folder) {
                failed.insert(Failure(job: job, sentence: picturesGoneSentence, canPutBack: false), at: 0)
            } else {
                failed.insert(Failure(job: job, sentence: "Failed. MeedyaMuxer closed while this job was running. "
                                      + "Nothing was checked afterwards: look at the output folder, then put it back in the queue to run it again.",
                                      canPutBack: true), at: 0)
            }
        }
        return (waiting, failed)
    }

    /// The reason a restored job must not run now, or nil when it may. Looked at just before it starts.
    /// - The file must be there, with the size and modified time it had when saved.
    /// - The output name must still be free (not for a metadata save, whose name is its own file's).
    static func recheck(_ job: SavedJob, facts: FileFacts) -> String? {
        for file in job.inputs {
            guard facts.exists(file.path), let seen = facts.look(file.path) else { return missingSentence(file) }
            if seen.size != file.size || abs(seen.modified - file.modified) > 0.001 {
                return "Failed. \(URL(fileURLWithPath: file.path).lastPathComponent) has changed since the job was saved, so it was not run. Add it to the queue again."
            }
        }
        if job.kind != QueueJobKind.metadataSave.rawValue, !job.outputName.isEmpty {
            let target = URL(fileURLWithPath: job.folder).appendingPathComponent(job.outputName).path
            // A file that is the job's own input is not "taken".
            if facts.exists(target), !job.inputs.contains(where: { $0.path == target }) {
                return "Failed. A file named \(job.outputName) is already in the output folder, so the job was not run."
            }
        }
        return nil
    }
}
