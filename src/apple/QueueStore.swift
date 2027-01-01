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
    /// The kind of job: the raw text of `QueueJobKind` ("remux", "iamfCopy", "join", "metadataSave", "lookupTag", "discSave" or "layoutFix").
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
    /// The Opus quality (1 to 5) for IAMF sound as it was when the job was added (D-400). Absent in a queue saved by an
    /// older build: the setting is then read when the job runs, as before.
    var opusLevel: Int? = nil
    /// The AAC encoder ("libfdk_aac" or "aac_at") as it was when the job was added (D-400). Absent: read when the job runs.
    var aacEncoder: String? = nil
    /// The AAC quality (1 to 5) as it was when the job was added (D-400). Absent: read when the job runs.
    var aacLevel: Int? = nil
    /// Every Settings value the worker reads, as it was when the job was added (D-518). Absent in a queue saved by an older build:
    /// the settings are then read when the job runs, as before.
    var frozenEnvironment: [String: String]? = nil
}

/// The sound settings a job keeps from the moment it is added, so changing Settings while it waits does not change it (D-400).
struct FrozenAudio: Equatable {
    /// The Opus quality, 1 to 5.
    var opusLevel: Int
    /// The AAC encoder's name.
    var aacEncoder: String
    /// The AAC quality, 1 to 5.
    var aacLevel: Int

    /// The settings as a worker's environment variables (the same names the app gives a worker that reads them live).
    var environment: [String: String] {
        // A value outside 1 to 5 reads as the middle one, as the live settings do.
        ["MEEDYA_OPUS_LEVEL": String((1...5).contains(opusLevel) ? opusLevel : 3), "MEEDYA_AAC_ENCODER": aacEncoder,
         "MEEDYA_FDK_VBR": String((1...5).contains(aacLevel) ? aacLevel : 3)]
    }

    /// The settings as given.
    init(opusLevel: Int, aacEncoder: String, aacLevel: Int) {
        self.opusLevel = opusLevel
        self.aacEncoder = aacEncoder
        self.aacLevel = aacLevel
    }

    /// The settings a saved job holds, or nil when any part is missing (an older queue file): the job then reads the
    /// settings when it runs, as it always did.
    init?(_ record: SavedJob) {
        guard let opus = record.opusLevel, let encoder = record.aacEncoder, let level = record.aacLevel else { return nil }
        self.init(opusLevel: opus, aacEncoder: encoder, aacLevel: level)
    }
}

/// A job that stopped because a detail was not on the agreed list, kept so it can be looked at after a restart (D-400).
struct SavedReview: Codable, Equatable {
    /// The job that stopped.
    var job: SavedJob
    /// The details that were not on the agreed list, as the app's own JSON text (empty when they could not be written).
    var items: String
    /// The sound drifts above the limit that held a queued join for the person's answer, as JSON text (D-498). Absent in a file from an older build.
    var drift: String? = nil
}

/// A failed job that offers Put Back in Queue, kept with the sentence its row showed (D-400).
struct SavedPutBack: Codable, Equatable {
    /// The failed job.
    var job: SavedJob
    /// The sentence on its Finished Jobs row.
    var note: String
    /// The run log of the failed job, for Show Log (D-527). Absent in a file from an older build: the row then has no Show Log.
    var logPath: String? = nil
}

/// Everything that is kept: the waiting jobs, and the job that was running, so a crash can be told about it.
struct SavedQueue: Codable, Equatable {
    /// The file's format number. A file with a higher number than this program knows is not read.
    var version: Int
    /// The jobs waiting, in order.
    var waiting: [SavedJob]
    /// The job that was running when the file was last written, or nil.
    var running: SavedJob?
    /// Jobs stopped for review (D-400). Absent in a file from an older build: there are none.
    var review: [SavedReview]? = nil
    /// Failed jobs that offer Put Back in Queue (D-400). Absent in a file from an older build: there are none.
    var putBack: [SavedPutBack]? = nil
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
    /// The highest format number this program reads. A file that has any of the D-400 fields (review or put-back rows, or the
    /// sound settings of a job) is written as version 2, so a build that only knows version 1 sets it aside instead of
    /// loading it and losing those fields; a file without them stays version 1, as before. A job that holds its frozen Settings
    /// (D-518) makes it version 3, the same way. Versions 1 and 2 are still read.
    static let currentVersion = 3
    /// The file's name inside the folder.
    static let fileName = "queue.json"

    /// The folder that holds the file. The app passes its own folder in Application Support; tests pass a scratch one.
    let folder: URL

    /// The saved file.
    var file: URL { folder.appendingPathComponent(Self.fileName) }

    /// Write the queue. The file is replaced in one step, so a crash while writing leaves the old file whole.
    /// An empty queue is written as an empty list; the file is never deleted.
    /// `review` and `putBack` are the stopped-for-review jobs and the failed jobs that can be put back (D-400); an empty list is left out.
    func save(waiting: [SavedJob], running: SavedJob?, review: [SavedReview] = [], putBack: [SavedPutBack] = []) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        // A stable layout makes the file easy to read and compare.
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        // Version 2 whenever a field only this build knows is present (D-400).
        // A queued look-up job (D-401) is also a reason: build 85 would otherwise read it as a remux.
        // A queued disc job (D-469) is one too, for the same reason: an older build would otherwise run it as a remux.
        // So is a queued Fix Streaming Layout job (D-596): an older build would otherwise read its file list as one remux.
        let everyJob = waiting + [running].compactMap { $0 } + review.map(\.job) + putBack.map(\.job)
        let usesNew = !review.isEmpty || !putBack.isEmpty
            || everyJob.contains { $0.kind == QueueJobKind.lookupTag.rawValue || $0.kind == QueueJobKind.discSave.rawValue
                || $0.kind == QueueJobKind.layoutFix.rawValue }
            || (waiting + [running].compactMap { $0 }).contains { $0.opusLevel != nil || $0.aacEncoder != nil || $0.aacLevel != nil }
        // Version 3 when any job holds its frozen Settings (D-518).
        let holdsSettings = (waiting + [running].compactMap { $0 }).contains { $0.frozenEnvironment != nil }
        let data = try encoder.encode(SavedQueue(version: holdsSettings ? 3 : usesNew ? 2 : 1, waiting: waiting, running: running,
                                                 review: review.isEmpty ? nil : review, putBack: putBack.isEmpty ? nil : putBack))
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

    /// The start of the token path a queued disc job keeps for a disc in a drive (the same text as `DiscRules.volumeToken`).
    static let volumeToken = "/disc-volume:"

    /// The real place of a saved path: a disc token becomes the disc's mount folder, looked at only now; any other path is as it was.
    static func resolved(_ path: String) -> String {
        path.hasPrefix(volumeToken) ? "/Volumes/" + String(path.dropFirst(volumeToken.count)) : path
    }

    /// The real disk.
    static var live: FileFacts {
        FileFacts(exists: { FileManager.default.fileExists(atPath: resolved($0)) }, look: { raw in
            let path = resolved(raw)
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
        // A layout fix names many files and the worker says what became of each, so one gone file does not fail the whole job (D-596).
        if job.kind == QueueJobKind.layoutFix.rawValue { return nil }
        return job.inputs.first { !facts.exists($0.path) }
    }

    /// The name of a saved input for a message: the file's name, or the volume name of a disc in a drive.
    static func missingName(_ path: String) -> String {
        path.hasPrefix(FileFacts.volumeToken) ? String(path.dropFirst(FileFacts.volumeToken.count)) : URL(fileURLWithPath: path).lastPathComponent
    }

    /// The sentence for a job whose file is gone.
    static func missingSentence(_ file: SavedFile) -> String {
        let shownName = missingName
        return "Failed. Source missing: \(shownName(file.path)) is no longer where it was, so the job was not run."
    }

    /// The sentence for a job whose kind this program does not know (D-401): it is never turned into a remux.
    static let unknownKindSentence = "Failed. This job was saved by a newer MeedyaMuxer and cannot be run by this one."

    /// Whether this program knows the kind of job.
    private static func knowsKind(_ job: SavedJob) -> Bool { QueueJobKind(rawValue: job.kind) != nil }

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
        // A layout fix replaces every one of its files, so the clash rules protect all of them (D-596).
        if job.kind == QueueJobKind.layoutFix.rawValue { return QueueFiles(inputs: urls, removes: urls) }
        return QueueFiles(inputs: urls, removes: job.trashesSource || job.replacesOriginal ? Array(urls.prefix(1)) : [])
    }

    /// Sort a loaded queue into the jobs that wait and those that come back as failures.
    /// - A job whose file is gone is a clear "source missing" failure, never dropped.
    /// - A job that clashes with an earlier one, or saves under the same output name, is a failure with the reason.
    /// - The job that was running at a crash is a failure that offers Put Back in Queue (D-378).
    /// Nothing is started.
    /// `existing` and `reserved` are the files and the output names of jobs added since the app opened, before this read-back
    /// finished (files opened at launch, D-400). A restored job that clashes with one of them is a failed row that offers Put Back.
    static func settle(_ queue: SavedQueue, facts: FileFacts, existing: [QueueFiles] = [],
                       reserved: Set<String> = []) -> (waiting: [SavedJob], failed: [Failure]) {
        var waiting: [SavedJob] = []
        var failed: [Failure] = []
        var names: Set<String> = []
        for job in queue.waiting {
            if !knowsKind(job) {
                failed.append(Failure(job: job, sentence: unknownKindSentence, canPutBack: false))
            } else if let gone = missing(job, facts) {
                failed.append(Failure(job: job, sentence: missingSentence(gone), canPutBack: false))
            } else if let file = QueueJobRules.clash(new: files(job), existing: existing) {
                // A job added since the app opened needs the same file.
                failed.append(Failure(job: job, sentence: "Failed. \(file.lastPathComponent) is needed by a job added since MeedyaMuxer opened, "
                                      + "and one of the two would move it to the Trash or replace it. Remove that job, then put this one back in the queue.",
                                      canPutBack: true))
            } else if reserved.contains(job.destinationKey) {
                // A job added since the app opened already saves under this name.
                failed.append(Failure(job: job, sentence: "Failed. A job added since MeedyaMuxer opened already saves under the name \(job.outputName). "
                                      + "Remove that job, then put this one back in the queue.", canPutBack: true))
            } else if names.contains(job.destinationKey) {
                failed.append(Failure(job: job, sentence: "Failed. Another waiting job saves under the same name (\(job.outputName)).",
                                      canPutBack: false))
            } else if let folder = pictureFolder(of: job), !facts.exists(folder) {
                // The pictures its chapters carry were cleared away, so it could only fail later; say so now.
                failed.append(Failure(job: job, sentence: picturesGoneSentence, canPutBack: false))
            } else if let file = QueueJobRules.orderProblem(existing + (waiting + [job]).map(files)) {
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
            if !knowsKind(job) {
                failed.insert(Failure(job: job, sentence: unknownKindSentence, canPutBack: false), at: 0)
            } else if let gone = missing(job, facts) {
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

    /// A job kept for a review row or a Put Back row that comes back, or its failure row (D-400): its file must be there and its
    /// chapter pictures, if any, must be kept. Nothing is ever dropped. Returns nil when the job comes back as it was.
    static func keptProblem(_ job: SavedJob, facts: FileFacts) -> String? {
        if !knowsKind(job) { return unknownKindSentence }
        if let gone = missing(job, facts) { return missingSentence(gone) }
        if let folder = pictureFolder(of: job), !facts.exists(folder) { return picturesGoneSentence }
        return nil
    }

    /// The reason a restored job must not run now, or nil when it may. Looked at just before it starts.
    /// - A layout fix is never refused here: the worker judges each of its files itself.
    /// - The file must be there, with the size and modified time it had when saved.
    /// - The output name must still be free (not for a metadata save, whose name is its own file's).
    static func recheck(_ job: SavedJob, facts: FileFacts) -> String? {
        // A layout fix judges every file again when it reaches it (a file may have been fixed, moved or changed since), so a change
        // here is no reason to refuse the job (D-596).
        if job.kind == QueueJobKind.layoutFix.rawValue { return nil }
        for file in job.inputs {
            guard facts.exists(file.path), let seen = facts.look(file.path) else { return missingSentence(file) }
            if seen.size != file.size || abs(seen.modified - file.modified) > 0.001 {
                return "Failed. \(missingName(file.path)) has changed since the job was saved, so it was not run. Add it to the queue again."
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

/// Jobs queued by a build from before the surround mix (#793): they keep the plain mix they were queued with.
enum OlderQueue {
    /// The settings a queued job runs with. A job that froze no downmix choice is older than the choice: it gets the plain mix,
    /// and a mark that makes the worker read its saved "mix" speaker answer as the plain mix too.
    /// - Parameters:
    ///   - frozen: the settings the job froze when it was added; nil for the oldest jobs.
    ///   - live: the settings in force now, used when the job froze none.
    static func settings(_ frozen: [String: String]?, live: [String: String]) -> [String: String] {
        var environment = frozen ?? live
        if frozen?["MEEDYA_DOWNMIX_STYLE"] == nil {
            environment["MEEDYA_DOWNMIX_STYLE"] = "plain"
            environment["MEEDYA_DOWNMIX_BEFORE_CHOICE"] = "1"
        }
        return environment
    }
}
