// The chapter editor: a tree of chapter sets and chapters, a details pane, checks, undo, import and export, and saving.
// Copyright © 2026 MWBM Partners. All rights reserved.

// The worker does everything to the file (src/chapters.py, chapter_files.py, chapter_save.py); this side shows the list,
// makes the person's changes to a copy of it in memory, asks the worker to check it, and only after the person agrees
// asks it to save (docs/plans/chapter-editor-and-release-items.md, section 6; decisions D-119, D-120, D-121).
// Nothing here launches by itself and nothing plays unless a person presses Play in the player.

import AppKit
import SwiftUI

// MARK: - Talking to the worker

/// One run of the worker's chapter commands. They print one `MEEDYA_CHAPTERS=` line, and fail with a plain
/// `Chapters: ...` line on standard error.
enum ChapterWorker {
    struct Failure: LocalizedError {
        let message: String
        var errorDescription: String? { message }
    }

    private static let prefix = "MEEDYA_CHAPTERS="

    /// The helper processes that are running now, so that closing a tab or quitting can stop them. A stop is SIGTERM:
    /// a read, check, import or export only reads the file, and a save finishes its short publish step first (the helper
    /// holds back a stop during it, see job_control.unstoppable) and otherwise removes its staged copy.
    private final class Running {
        let process: Process
        let owner: ObjectIdentifier?
        var stopped = false
        init(_ process: Process, _ owner: ObjectIdentifier?) { self.process = process; self.owner = owner }
    }

    private final class Registry: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [Running] = []
        func add(_ item: Running) { lock.lock(); items.append(item); lock.unlock() }
        func remove(_ item: Running) { lock.lock(); items.removeAll { $0 === item }; lock.unlock() }
        func stop(owner: ObjectIdentifier?) {
            lock.lock(); defer { lock.unlock() }
            for item in items where owner == nil || item.owner == owner {
                item.stopped = true
                if item.process.isRunning { item.process.terminate() }
            }
        }
        var count: Int { lock.lock(); defer { lock.unlock() }; return items.count }
    }

    private static let registry = Registry()

    /// Ask the helper runs of one tab (or all, with nil) to stop. Returns at once.
    static func stop(owner: AnyObject?) { registry.stop(owner: owner.map(ObjectIdentifier.init)) }

    /// Stop every helper run and give them up to `seconds` to finish; a save in its publish step needs a moment.
    static func stopAll(waitingUpTo seconds: Double) {
        registry.stop(owner: nil)
        let deadline = Date().addingTimeInterval(seconds)
        while registry.count > 0 && Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
    }

    /// The reply JSON of one command. `argument` is a file path (`--read-chapters`) or a JSON job.
    static func reply(script: URL, mode: String, argument: String, owner: AnyObject? = nil) async throws -> Data {
        let ownerID = owner.map(ObjectIdentifier.init)
        guard argument.utf8.count < 900_000 else {
            throw Failure(message: "There are too many chapters to send to the helper in one go.")
        }
        return try await Task.detached(priority: .userInitiated) {
            let worker = Process()
            let output = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, mode, argument]
            var environment = ProcessInfo.processInfo.environment
            let info = Bundle.main.infoDictionary ?? [:]
            environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown")
            // The setting "Make MP4 and MOV files web-optimised" governs a chapter save too (D-116, D-122); the worker
            // treats a missing value as on, so it is always passed, exactly as the main worker launch does.
            environment["MEEDYA_WEB_OPTIMISED"] = WebOptimisedSetting.isOn ? "1" : "0"
            // The picture limits and the location setting (Settings, Pictures; D-129, D-131), as the main launch passes them.
            environment.merge(PictureSettings.environment) { _, new in new }
            worker.environment = environment
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            // One stream for both: the worker prints its reply on standard output and one plain failure line on
            // standard error, and a failure line starts with "Chapters: ".
            worker.standardOutput = output
            worker.standardError = output
            let running = Running(worker, ownerID)
            registry.add(running)
            defer { registry.remove(running) }
            do { try worker.run() } catch { throw Failure(message: "The chapter helper could not be started.") }
            try? output.fileHandleForWriting.close()
            let printed = output.fileHandleForReading.readDataToEndOfFile()
            worker.waitUntilExit()
            if running.stopped { throw Failure(message: "Stopped at your request.") }
            let lines = String(decoding: printed, as: UTF8.self).split(separator: "\n").map(String.init)
            if worker.terminationStatus == 0, let line = lines.last(where: { $0.hasPrefix(prefix) }) {
                return Data(line.dropFirst(prefix.count).utf8)
            }
            if let line = lines.last(where: { $0.hasPrefix("Chapters: ") }) {
                throw Failure(message: String(line.dropFirst("Chapters: ".count)))
            }
            if let line = lines.last(where: { $0.hasPrefix("Stopped at your request") }) { throw Failure(message: line) }
            throw Failure(message: lines.last { !$0.isEmpty && !$0.hasPrefix(prefix) } ?? "The chapter helper stopped without an answer.")
        }.value
    }

    /// Run a command with a JSON job and read the reply as `Reply`.
    static func call<Job: Encodable, Reply: Decodable>(_ type: Reply.Type, script: URL, mode: String, job: Job, owner: AnyObject? = nil) async throws -> Reply {
        let data = try JSONEncoder().encode(job)
        let answer = try await reply(script: script, mode: mode, argument: String(decoding: data, as: UTF8.self), owner: owner)
        do { return try JSONDecoder().decode(Reply.self, from: answer) } catch {
            throw Failure(message: "The helper's answer could not be read.")
        }
    }

    /// `--read-chapters PATH`, or with the picture folder `{"path": PATH, "pictureFolder": FOLDER}` so that the file's own
    /// chapter pictures are stored there.
    static func read(script: URL, path: String, pictureFolder: URL? = nil, owner: AnyObject? = nil) async throws -> ChapterReadReply {
        var argument = path
        if let pictureFolder,
           let data = try? JSONSerialization.data(withJSONObject: ["path": path, "pictureFolder": pictureFolder.path]) {
            argument = String(decoding: data, as: UTF8.self)
        }
        let answer = try await reply(script: script, mode: "--read-chapters", argument: argument, owner: owner)
        do { return try JSONDecoder().decode(ChapterReadReply.self, from: answer) } catch {
            throw Failure(message: "The helper's answer could not be read.")
        }
    }
}

/// What `--save-chapters` prints.
struct ChapterSaveReply: Decodable {
    var saved: String
    var revision: [Int64]
}

struct ChapterModifyReply: Decodable { var document: ChapterDocument }
private struct ChapterImportReply: Decodable { var document: ChapterDocument; var kind: String }
private struct ChapterExportReply: Decodable { var path: String }

// MARK: - Languages

/// The languages a chapter name may be in: the app's own list, which the worker checks against too.
enum ChapterLanguages {
    static let common: [(code: String, name: String)] = [
        ("und", "Undetermined"), ("en", "English"), ("fr", "French"), ("de", "German"), ("es", "Spanish"),
        ("it", "Italian"), ("pt", "Portuguese"), ("nl", "Dutch"), ("sv", "Swedish"), ("da", "Danish"),
        ("nb", "Norwegian"), ("fi", "Finnish"), ("pl", "Polish"), ("ru", "Russian"), ("uk", "Ukrainian"),
        ("cs", "Czech"), ("hu", "Hungarian"), ("el", "Greek"), ("tr", "Turkish"), ("he", "Hebrew"), ("ar", "Arabic"),
        ("hi", "Hindi"), ("ja", "Japanese"), ("ko", "Korean"), ("zh", "Chinese")]

    /// Every tag in language-names.txt (inside the app), lower case. Empty where that file is not found.
    static let listed: Set<String> = {
        guard let url = Bundle.main.url(forResource: "language-names", withExtension: "txt"),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        var tags = Set<String>()
        for line in text.components(separatedBy: .newlines) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            guard !trimmed.hasPrefix("#"), let equals = trimmed.firstIndex(of: "=") else { continue }
            for key in trimmed[..<equals].split(separator: ",") {
                let tag = key.trimmingCharacters(in: .whitespaces).lowercased()
                if tag.range(of: "^[a-z]{2,8}(-[a-z0-9]{1,8})*$", options: .regularExpression) != nil { tags.insert(tag) }
            }
        }
        return tags
    }()

    /// True when the worker has said the tag is valid (D-123); until it has answered, the common languages and the
    /// app's own list stand in. The worker checks every tag again when the chapters are checked.
    static func isValid(_ tag: String) -> Bool { LanguageTagService.shared.isValid(tag) }
}

/// The language lists and the check of each typed tag, both asked of the worker once and kept. The app holds no
/// language rules of its own (D-123).
final class LanguageTagService: ObservableObject {
    static let shared = LanguageTagService()

    @Published private(set) var lists: LanguageTagLists?
    @Published private(set) var listsProblem: String?
    /// Worker answers by the typed text in lower case.
    @Published private(set) var checks: [String: LanguageCheck] = [:]
    private var loading = false
    private var asking = Set<String>()
    private let lock = NSLock()

    private var script: URL? { Bundle.main.url(forResource: "remux_helper", withExtension: "py") }

    func loadLists() {
        let start = lock.withLock { () -> Bool in
            guard lists == nil, !loading, script != nil else { return false }
            loading = true
            return true
        }
        guard start, let script else { return }
        Task {
            do {
                let data = try await ChapterWorker.reply(script: script, mode: "--language-tags", argument: "-")
                let decoded = try JSONDecoder().decode(LanguageTagLists.self, from: data)
                await MainActor.run { self.lists = decoded; self.listsProblem = nil }
            } catch {
                let text = (error as? ChapterWorker.Failure)?.message ?? "The language lists could not be read."
                await MainActor.run { self.listsProblem = text }
            }
            lock.withLock { loading = false }
        }
    }

    func cached(_ tag: String) -> LanguageCheck? { checks[tag.lowercased()] }

    /// Ask the worker about a typed tag, unless it has already answered.
    func ask(_ tag: String) {
        let key = tag.lowercased()
        let skip = lock.withLock { () -> Bool in
            let skip = key.isEmpty || checks[key] != nil || asking.contains(key) || script == nil
            if !skip { asking.insert(key) }
            return skip
        }
        guard !skip, let script else { return }
        Task {
            if let data = try? await ChapterWorker.reply(script: script, mode: "--check-language", argument: tag),
               let check = try? JSONDecoder().decode(LanguageCheck.self, from: data) {
                await MainActor.run { self.checks[key] = check }
            }
            lock.withLock { _ = asking.remove(key) }
        }
    }

    func isValid(_ tag: String) -> Bool {
        if let check = cached(tag) { return check.valid }
        let lower = tag.lowercased()
        return ChapterLanguages.common.contains { $0.code == lower } || ChapterLanguages.listed.contains(lower)
    }

    private static let recentKey = "RecentLanguageTags"

    /// The tags used lately (a per-viewer convenience kept in the app's settings).
    var recent: [String] { UserDefaults.standard.stringArray(forKey: Self.recentKey) ?? [] }

    func remember(_ tag: String) {
        UserDefaults.standard.set(LanguageTagComposer.remember(tag, in: recent), forKey: Self.recentKey)
    }
}

// MARK: - What opens the editor

/// Why the editor is open: to change the chapters of the file itself, or to choose the chapters of the file a remux makes.
enum ChapterPurpose: Equatable {
    case replaceFile
    /// The format the new file will have (such as "MP4").
    case newOutput(String)
}

struct ChapterTarget: Identifiable {
    /// Files whose chapters can be saved in place: what the worker's `--save-chapters` takes.
    static let editable: Set<String> = ["mkv", "mka", "mk3d", "webm", "mp4", "m4a", "m4v", "mov", "mp3", "flac", "ogg", "opus", "oga"]
    static func canEdit(_ url: URL) -> Bool { editable.contains(url.pathExtension.lowercased()) }

    let id = UUID()
    let source: URL
    let purpose: ChapterPurpose
    let script: URL
    /// Chapters chosen earlier for this remux, shown again when the editor is reopened.
    var existing: ChapterDocument?
}

enum ChapterOutcome {
    case closed
    /// A file was saved with new chapters (the original is in the Trash).
    case saved([URL])
    /// The chapters a remux should write, or nil for the file's own.
    case use(ChapterDocument?)
}

// MARK: - One file's chapter list

/// A bulk change the person asked for (the sheet that asks for its details is `ChapterBulkSheet`).
enum ChapterBulkKind: String, CaseIterable, Identifiable {
    case shift, stretch, language, rename, sort, generate, renumber
    var id: String { rawValue }

    var title: String {
        switch self {
        case .shift: return "Shift all times"
        case .stretch: return "Stretch or squeeze times"
        case .language: return "Set the language of all names"
        case .rename: return "Rename by pattern"
        case .sort: return "Sort by start time"
        case .generate: return "Generate sub-chapters"
        case .renumber: return "Renumber sub-chapters"
        }
    }
}

struct ChapterBulkRequest: Identifiable {
    let id = UUID()
    var kind: ChapterBulkKind
    var selection: ChapterPath?
}

/// How the window uses the one undo manager it has: a change to a list, with a name for the Edit menu.
@MainActor
final class ChapterSession: ObservableObject, Identifiable {
    let id = UUID()
    let source: URL
    let purpose: ChapterPurpose
    let script: URL
    private let starting: ChapterDocument?

    @Published private(set) var document = ChapterDocument()
    /// The list as the file holds it, to tell what has changed and to go back to.
    @Published private(set) var fileDocument = ChapterDocument()
    @Published private(set) var info: ChapterFileInfo?
    @Published private(set) var problems: [ChapterProblem] = []
    @Published private(set) var losses: [LossItem] = []
    @Published private(set) var notes: [String] = []
    @Published var selection: ChapterPath?
    @Published private(set) var collapsed = Set<UInt64>()
    @Published var message = ""
    @Published var messageIsError = false
    @Published private(set) var busy = false { didSet { refreshAwake() } }
    @Published private(set) var loaded = false
    @Published var bulk: ChapterBulkRequest?
    /// The black-bar offer being looked at (D-133): nothing is cropped until the person chooses "Remove Bars" in its sheet.
    @Published var barsPreview: BarsPreview?
    /// Where this session's chapter pictures are kept (the worker reads them from here), and whether a picture is being made.
    let pictureFolder: URL
    @Published var picturesWorking = false { didSet { refreshAwake() } }
    // Held while a save, a check or a chapter picture is being made, so that the Mac does not sleep in the middle (D-148).
    private var awakeHold: AwakeKeeper.Hold?

    private func refreshAwake() {
        if busy || picturesWorking { awakeHold = awakeHold ?? AwakeKeeper.shared.hold("editing chapters") } else { awakeHold = nil }
    }

    /// This file's own undo list, so that Undo in one tab never changes another tab. It lives and dies with the session, so
    /// it can never hold a step for a session that has gone (an UndoManager does not keep its targets alive).
    let undoManager = UndoManager()
    /// Counts the jobs (a save, a check before using the list) during which the list must not change.
    @Published private(set) var lockCount = 0
    /// True while the list is being checked or saved: nothing can change it, so what is sent is what is kept.
    var locked: Bool { lockCount > 0 }
    /// What the lock is for, in plain words ("saving the chapters of song.mp3"), while it is held.
    private(set) var lockReason = ""
    func lock(_ reason: String = "") {
        lockCount += 1
        if !reason.isEmpty { lockReason = reason }
    }
    func unlock() {
        lockCount = max(0, lockCount - 1)
        if lockCount == 0 { lockReason = "" }
    }
    /// Stop a read, import or check that is running for this tab. A save or use-check holds the lock and is left to the
    /// quit question instead.
    func stopReading() { if !locked { ChapterWorker.stop(owner: self) } }
    /// Turns a picture number into nanoseconds from the player's table, when it has one for this file.
    var timeResolver: (ChapterTime) -> Int64? = { $0.knownNanoseconds }

    private var checkTask: Task<Void, Never>?
    private var lastGroup: (key: String, time: Date)?

    init(source: URL, purpose: ChapterPurpose, script: URL, starting: ChapterDocument? = nil) {
        self.source = source
        self.purpose = purpose
        self.script = script
        self.starting = starting
        self.pictureFolder = ChapterPictureFolder.make(for: id)
        ChapterPictureFolder.markOpen(id)
        ChapterPictureFolder.sweepOld()
    }

    deinit {
        ChapterPictureFolder.markClosed(id)
        try? FileManager.default.removeItem(at: pictureFolder)
    }

    // MARK: Facts

    /// The format whose limits the checks and loss list use.
    var output: String {
        switch purpose {
        case .replaceFile: return ChapterOutput.workerName(forFormat: info?.format ?? source.pathExtension)
        case .newOutput(let format): return ChapterOutput.workerName(forFormat: format)
        }
    }

    var dirty: Bool { document != fileDocument }
    var hasErrors: Bool { problems.contains { $0.isError } }
    var errorCount: Int { problems.filter(\.isError).count }
    var hasVideo: Bool { info?.hasVideo ?? false }
    var name: String { source.lastPathComponent }

    func ns(_ time: ChapterTime) -> Int64 { time.knownNanoseconds ?? timeResolver(time) ?? 0 }
    func knownNs(_ time: ChapterTime) -> Int64? { time.knownNanoseconds ?? timeResolver(time) }

    func timeText(_ time: ChapterTime?) -> String {
        guard let time else { return "" }
        guard let value = knownNs(time) else {
            if case .frame(let number) = time { return "picture \(number + 1)" }
            return ""
        }
        return ChapterClock.label(value)
    }

    // MARK: Loading

    func load(keepingEdits: Bool = false, afterSave: Bool = false) async {
        busy = true
        defer { busy = false }
        do {
            let reply = try await ChapterWorker.read(script: script, path: source.path, pictureFolder: pictureFolder, owner: self)
            adopt(reply, keepingEdits: keepingEdits)
        } catch {
            if afterSave {
                // The save worked; only the second read failed. Do not look as if nothing happened.
                loaded = true
                message = "Saved, but the file could not be read again, so the window may not match it: \(error.localizedDescription)"
            } else {
                loaded = false
                message = error.localizedDescription
            }
            messageIsError = true
        }
    }

    /// Show what a read of the file found. With `keepingEdits` the list the person is editing stays as it is, so that edits
    /// made while a save was running are never thrown away; only the file's own list, and what depends on it, is renewed.
    func adopt(_ reply: ChapterReadReply, keepingEdits: Bool = false) {
        info = reply.info
        fileDocument = reply.document
        if !keepingEdits {
            document = starting ?? reply.document
            problems = reply.problems
            losses = reply.losses
            selection = document.editions.isEmpty ? nil : ChapterPath(edition: 0)
        }
        notes = reply.info.notes
        loaded = true
        message = ""
        if starting != nil || purpose != .replaceFile || keepingEdits { scheduleCheck(after: 0) }
    }

    func revert() {
        guard dirty else { return }
        set(fileDocument, name: "Revert to File")
    }

    // MARK: Changing (every change is one undo step)

    /// Make a change. `group` joins quick changes of one field (typing a name) into one undo step.
    func change(_ name: String, group: String? = nil, select: ChapterPath?? = nil, _ body: (inout ChapterDocument) -> Void) {
        guard !locked else { return }
        var copy = document
        body(&copy)
        guard copy != document else { return }
        set(copy, name: name, group: group)
        if let select { selection = select }
    }

    private func set(_ new: ChapterDocument, name: String, group: String? = nil) {
        guard !locked else { return }
        let old = document
        let during = undoManager.isUndoing || undoManager.isRedoing
        let joined = !during && group != nil && lastGroup?.key == group && Date().timeIntervalSince(lastGroup!.time) < 2
        document = new
        if during { lastGroup = nil } else { lastGroup = group.map { ($0, Date()) } }
        if !joined {
            undoManager.registerUndo(withTarget: self) { target in target.set(old, name: name) }
            undoManager.setActionName(name)
        } else {
            lastGroup = (group!, Date())
        }
        if let selection, !document.exists(selection) { self.selection = document.editions.isEmpty ? nil : ChapterPath(edition: min(selection.edition, document.editions.count - 1)) }
        scheduleCheck()
    }

    /// Check soon, after the person pauses. `after` is in milliseconds.
    func scheduleCheck(after milliseconds: UInt64 = 400) {
        checkTask?.cancel()
        checkTask = Task { [weak self] in
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            guard !Task.isCancelled else { return }
            _ = await self?.check(fromTimer: true)
        }
    }

    /// Ask the worker to check the list now. Turns picture numbers and milliseconds into the exact times the worker will
    /// write, and shows those. Returns the checked list, or nil when the helper could not be reached.
    @discardableResult
    func check(fromTimer: Bool = false) async -> ChapterCheckReply? {
        guard info != nil else { return nil }
        let sent = document
        let job = ChapterCheckJob(source: source.path, document: sent, output: output, checkFrames: hasVideo,
                                  pictureFolder: pictureFolder.path, automaticPictures: ChapterPictureSettings.automatic)
        do {
            let reply: ChapterCheckReply = try await ChapterWorker.call(ChapterCheckReply.self, script: script,
                                                                       mode: "--check-chapters", job: job, owner: self)
            if sent == document {
                problems = reply.problems
                losses = reply.losses
                notes = reply.notes
                // A timer's check never rewrites the list while a save or a check for using it has its own copy.
                if !(fromTimer && locked), let exact = document.takingTimes(from: reply.document), exact != document {
                    document = exact
                }
                if messageIsError, message.hasPrefix("The checks could not") { message = "" }
            }
            return reply
        } catch {
            if sent == document {
                message = "The checks could not run: \(error.localizedDescription)"
                messageIsError = true
            }
            return nil
        }
    }

    // MARK: Collapsing

    func isCollapsed(_ path: ChapterPath) -> Bool {
        guard let uid = uid(of: path), uid != 0 else { return false }
        return collapsed.contains(uid)
    }

    func uid(of path: ChapterPath) -> UInt64? {
        path.isEdition ? document.edition(path)?.uid : document.chapter(at: path)?.uid
    }

    func toggle(_ path: ChapterPath) {
        guard let uid = uid(of: path), uid != 0 else { return }
        if collapsed.contains(uid) { collapsed.remove(uid) } else { collapsed.insert(uid) }
    }

    func expandAll() { collapsed = [] }

    func collapseAll() {
        collapsed = Set(document.allPaths.compactMap { path in
            let hasChildren = path.isEdition ? !(document.edition(path)?.chapters.isEmpty ?? true)
                : !(document.chapter(at: path)?.children.isEmpty ?? true)
            return hasChildren ? uid(of: path) : nil
        })
    }

    /// The rows the tree shows, with their depth, in order.
    struct Row: Identifiable {
        let path: ChapterPath
        let hasChildren: Bool
        let collapsed: Bool
        var id: String { path.id }
    }

    var visibleRows: [Row] {
        var rows: [Row] = []
        func visit(_ list: [Chapter], _ base: ChapterPath) {
            for (position, chapter) in list.enumerated() {
                let here = base.child(position)
                let shut = chapter.uid != 0 && collapsed.contains(chapter.uid)
                rows.append(Row(path: here, hasChildren: !chapter.children.isEmpty, collapsed: shut))
                if !shut { visit(chapter.children, here) }
            }
        }
        for (number, edition) in document.editions.enumerated() {
            let here = ChapterPath(edition: number)
            let shut = edition.uid != 0 && collapsed.contains(edition.uid)
            rows.append(Row(path: here, hasChildren: !edition.chapters.isEmpty, collapsed: shut))
            if !shut { visit(edition.chapters, here) }
        }
        return rows
    }

    // MARK: Adding, removing, copying

    /// The language new names are written in: the one the first chapter's first name has.
    private var mainLanguage: String {
        for path in document.allPaths where !path.isEdition {
            if let name = document.chapter(at: path)?.names.first { return name.language }
        }
        return "und"
    }

    private func list(in parent: ChapterPath) -> [Chapter] {
        parent.isEdition ? (document.edition(parent)?.chapters ?? []) : (document.chapter(at: parent)?.children ?? [])
    }

    /// A start for a chapter put at `index` in the list of `parent`: the player's position when it falls in the right
    /// place, otherwise a sensible one (the start of the parent, the end of the chapter before, or halfway).
    private func newStart(in parent: ChapterPath, at index: Int, player: Int64?) -> Int64 {
        let siblings = list(in: parent)
        let previous = index > 0 ? ns(siblings[index - 1].start) : nil
        let next = index < siblings.count ? ns(siblings[index].start) : nil
        let parentStart = parent.isEdition ? 0 : (document.chapter(at: parent).map { ns($0.start) } ?? 0)
        let parentEnd = parent.isEdition ? info?.duration : (document.chapter(at: parent)?.end.map { ns($0) } ?? info?.duration)
        let lower = previous ?? parentStart
        let upper = next ?? parentEnd ?? lower + 10 * ChapterClock.second
        if let player, (previous == nil ? player >= lower : player > lower), player < upper { return player }
        if previous == nil { return lower }
        if next == nil, let end = siblings[index - 1].end.map({ ns($0) }), end > lower, end < upper { return end }
        return lower + max((upper - lower) / 2, 1)
    }

    private func newChapter(in parent: ChapterPath, at index: Int, player: Int64?, in document: ChapterDocument,
                            time: ChapterTime? = nil) -> Chapter {
        let number = index + 1
        let start = time ?? .nanoseconds(newStart(in: parent, at: index, player: player))
        return document.makeChapter(start: start, name: String(format: "Chapter %02d", number), language: mainLanguage)
    }

    /// The set a new top-level chapter goes in: the selected one, or the one holding the selection, or the first
    /// that can be edited.
    private func targetEdition() -> Int? {
        if let selection, document.isEditable(ChapterPath(edition: selection.edition)) { return selection.edition }
        return document.editions.firstIndex { !$0.readOnly }
    }

    /// Put a chapter in and put the list in time order. Selects the new chapter.
    private func add(_ name: String, in parent: ChapterPath, at index: Int, time: ChapterTime? = nil, player: Int64? = nil) {
        var made: Chapter?
        change(name) { document in
            let chapter = newChapter(in: parent, at: index, player: player, in: document, time: time)
            made = chapter
            document.insert(chapter, into: parent, at: index)
            document.sortByTime { self.knownNs($0) }
        }
        if let uid = made?.uid, let path = document.path(ofChapter: uid) { selection = path }
        if let made, let clash = siblingsClash(made, in: parent) { message = clash; messageIsError = false }
    }

    private func siblingsClash(_ chapter: Chapter, in parent: ChapterPath) -> String? {
        guard let mine = knownNs(chapter.start) else { return nil }
        let others = list(in: parent).filter { $0.uid != chapter.uid }
        return others.contains { knownNs($0.start) == mine }
            ? "The new chapter starts at the same time as another one. Change one of the times." : nil
    }

    func addChapter(before: Bool, relativeTo path: ChapterPath?, player: Int64?) {
        guard let path else {
            if let number = targetEdition() ?? (document.editions.isEmpty ? nil : 0) { add("Add Chapter", in: ChapterPath(edition: number), at: list(in: ChapterPath(edition: number)).count, player: player) }
            else {
                change("Add Chapter") { $0.addEdition(at: 0) }
                add("Add Chapter", in: ChapterPath(edition: 0), at: 0, player: player)
            }
            return
        }
        guard document.isEditable(path) else { return }
        if path.isEdition {
            add("Add Chapter", in: path, at: before ? 0 : list(in: path).count, player: before ? nil : player)
        } else if let parent = path.parent, let position = path.chapter.last {
            add("Add Chapter", in: parent, at: before ? position : position + 1, player: player)
        }
    }

    func addSubChapter(into path: ChapterPath, player: Int64?) {
        guard !path.isEdition, document.isEditable(path) else { return }
        if path.depth >= ChapterDocument.deepest {
            message = "Chapters can be nested up to \(ChapterDocument.deepest) levels. This one is already at the deepest level."
            messageIsError = false
            return
        }
        let count = list(in: path).count
        add("Add Sub-chapter", in: path, at: count, player: player)
        if let uid = uid(of: path), uid != 0 { collapsed.remove(uid) }
    }

    /// Add a chapter that starts at the player's position, next to the selection.
    func addAtPlayer(_ time: ChapterTime?) {
        guard let time else { return }
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        guard let number = targetEdition() else { return }
        var parent = ChapterPath(edition: number)
        if let selection, !selection.isEdition, let up = selection.parent { parent = up }
        let at = list(in: parent).count
        add("Add Chapter at Player Position", in: parent, at: at, time: time)
    }

    func addAtStart() {
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        guard let number = targetEdition() else { return }
        add("Add Chapter at Start", in: ChapterPath(edition: number), at: 0, time: .nanoseconds(0))
    }

    func addAtEnd() {
        guard let duration = info?.duration else { return }
        if document.editions.isEmpty { change("Add Chapter") { $0.addEdition(at: 0) } }
        guard let number = targetEdition() else { return }
        let step = max(info?.frameNs ?? 1_000_000, 1_000_000)
        add("Add Chapter at End", in: ChapterPath(edition: number), at: list(in: ChapterPath(edition: number)).count,
            time: .nanoseconds(max(duration - step, 0)))
    }

    func addEdition(before: Bool, relativeTo path: ChapterPath?) {
        let index = path.map { before ? $0.edition : $0.edition + 1 } ?? document.editions.count
        var made = ChapterPath(edition: index)
        change("Add Chapter Set") { made = $0.addEdition(at: index) }
        selection = made
    }

    func remove(_ path: ChapterPath) {
        guard document.isEditable(path) else { return }
        let word = path.isEdition ? "Remove Chapter Set" : "Remove Chapter"
        change(word) { $0.remove(path) }
        if let up = path.parent, document.exists(up) { selection = up } else if !path.isEdition { selection = ChapterPath(edition: path.edition) }
    }

    func duplicate(_ path: ChapterPath) {
        guard let clip = document.copy(of: path) else { return }
        if path.isEdition, !document.editions[path.edition].readOnly || true {
            guard case .edition(let clone) = clip else { return }
            change("Duplicate Chapter Set") { $0.editions.insert(clone, at: path.edition + 1) }
            selection = ChapterPath(edition: path.edition + 1)
        } else if case .chapter(let clone) = clip, let parent = path.parent, let position = path.chapter.last {
            guard document.isEditable(path) else { return }
            change("Duplicate Chapter") { $0.insert(clone, into: parent, at: position + 1) }
            selection = parent.child(position + 1)
        }
    }

    func moveEdition(_ number: Int, by step: Int) {
        var moved: Int?
        change("Move Chapter Set") { moved = $0.moveEdition(number, by: step) }
        if let moved { selection = ChapterPath(edition: moved) }
    }

    func makeDefault(_ number: Int) {
        change("Set Default Chapter Set") { document in
            for index in document.editions.indices where !document.editions[index].readOnly {
                document.editions[index].isDefault = index == number
            }
        }
    }

    func clip(_ path: ChapterPath) -> ChapterClip? { document.copy(of: path) }

    func receive(_ clip: ChapterClip) {
        var placed: ChapterPath?
        change("Paste Copied Chapters") { placed = $0.paste(clip) }
        selection = placed
        message = "Copied into \(name). Save this file to keep the copy."
        messageIsError = false
    }

    func newUID(_ path: ChapterPath) {
        change("New UID") { document in
            var used = document.usedUIDs
            let value = ChapterDocument.newUID(avoiding: &used)
            if path.isEdition { document.updateEdition(path.edition) { $0.uid = value } } else { document.update(path) { $0.uid = value } }
        }
    }

    // MARK: Fixes

    /// Apply the safe fix a problem offers. Each is one undo step.
    func fix(_ problem: ChapterProblem, player: ChapterPlayerModel?) {
        guard let edition = problem.edition, let fix = problem.fix else { return }
        let path = ChapterPath(edition: edition, chapter: problem.path)
        switch fix {
        case "remove-edition":
            remove(ChapterPath(edition: edition))
        case "remove-picture":
            removePicture(at: path)
        case "remove-pictures":
            removeAllPictures()
        case "first-frames":
            Task { await firstFramesForOthers() }
        case "new-uid":
            newUID(path)
        case "end-at-next-start":
            guard let parent = path.parent, let position = path.chapter.last else { return }
            let siblings = list(in: parent)
            guard siblings.indices.contains(position + 1) else { return }
            let next = siblings[position + 1].start
            change("End Where the Next Starts") { $0.update(path) { $0.end = next } }
        case "name-it":
            guard let position = path.chapter.last else { return }
            let text = String(format: "Chapter %02d", position + 1)
            change("Name Chapter") { document in
                document.update(path) { chapter in
                    if chapter.names.isEmpty { chapter.names = [ChapterName(name: text, language: "und")] } else { chapter.names[0].name = text }
                }
            }
        case "fit-in-parent":
            guard let parentPath = path.parent, !parentPath.isEdition, let parent = document.chapter(at: parentPath) else { return }
            let low = ns(parent.start)
            let high = parent.end.map { ns($0) }
            change("Fit Inside Parent") { document in
                document.update(path) { chapter in
                    var start = min(max(ns(chapter.start), low), (high ?? ns(chapter.start)) - 1)
                    start = max(start, low)
                    chapter.start = .nanoseconds(start)
                    if let end = chapter.end, let high { chapter.end = .nanoseconds(min(ns(end), high)) }
                }
            }
        case "snap-to-frame":
            guard let chapter = document.chapter(at: path), let player, let found = player.frame(atNanoseconds: ns(chapter.start)) else {
                message = "Snapping needs the picture list, which is not available for this file."
                messageIsError = false
                return
            }
            change("Snap to Picture") { $0.update(path) { $0.start = .frame(found.number) } }
        default:
            break
        }
    }

    // MARK: Bulk changes (done by the worker, so that the app and the worker agree)

    func runBulk(_ job: ChapterModifyJob, name: String) async -> String? {
        guard let checked = await check(), !checked.hasErrors || true else { return "The list could not be checked first." }
        var request = job
        request.document = checked.document
        do {
            let reply: ChapterModifyReply = try await ChapterWorker.call(ChapterModifyReply.self, script: script,
                                                                        mode: "--modify-chapters", job: request, owner: self)
            var changed = reply.document
            changed.sortByTime { $0.knownNanoseconds }
            set(changed, name: name)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // MARK: Import and export

    /// Replace the list, or add the imported sets as new ones (not for formats that hold one set).
    func importDocument(_ imported: ChapterDocument, adding: Bool) {
        if adding {
            var added = imported
            added.fillUIDs()
            change("Import Chapters") { document in
                var used = document.usedUIDs
                for var edition in added.editions {
                    edition.isDefault = false
                    if edition.uid == 0 || used.contains(edition.uid) { edition.uid = ChapterDocument.newUID(avoiding: &used) } else { used.insert(edition.uid) }
                    document.editions.append(edition)
                }
                if !document.editions.contains(where: { $0.isDefault }), !document.editions.isEmpty { document.editions[0].isDefault = true }
            }
        } else {
            var replacement = imported
            replacement.fillUIDs()
            set(replacement, name: "Import Chapters")
        }
        selection = document.editions.isEmpty ? nil : ChapterPath(edition: 0)
    }

    func importFile(path: String, kind: String?, adding: Bool) async -> String? {
        busy = true
        defer { busy = false }
        do {
            let job = ChapterImportJob(path: path, kind: kind, language: "und")
            let reply: ChapterImportReply = try await ChapterWorker.call(ChapterImportReply.self, script: script,
                                                                         mode: "--import-chapters", job: job, owner: self)
            importDocument(reply.document, adding: adding)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func importFromOtherFile(_ url: URL, adding: Bool) async -> String? {
        busy = true
        defer { busy = false }
        do {
            let reply = try await ChapterWorker.read(script: script, path: url.path, pictureFolder: pictureFolder, owner: self)
            importDocument(reply.document, adding: adding)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    /// Write the list to a new file in a scratch folder, then move it to `destination`.
    func export(kind: String, to destination: URL) async -> String? {
        guard let checked = await check() else { return "The list could not be checked first." }
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("chapters-\(UUID().uuidString)", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true)
            defer { try? FileManager.default.removeItem(at: scratch) }
            let written = scratch.appendingPathComponent("chapters")
            let job = ChapterExportJob(document: checked.document, kind: kind, path: written.path)
            let _: ChapterExportReply = try await ChapterWorker.call(ChapterExportReply.self, script: script,
                                                                    mode: "--export-chapters", job: job, owner: self)
            if FileManager.default.fileExists(atPath: destination.path) {
                _ = try FileManager.default.replaceItemAt(destination, withItemAt: written)
            } else {
                try FileManager.default.moveItem(at: written, to: destination)
            }
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // MARK: Saving

    /// Check the list for the output, and show what it cannot hold. True when the person goes on.
    func approve(goOnTitle: String) async -> ChapterCheckReply? {
        lock("checking the chapters of \(source.lastPathComponent) before they are used")
        defer { unlock() }
        let before = document
        guard let reply = await check() else {
            message = "The chapters could not be checked, so nothing was saved. \(message)"
            messageIsError = true
            return nil
        }
        if reply.hasErrors {
            message = "Fix the errors in the list of checks before saving."
            messageIsError = true
            return nil
        }
        if !reply.losses.isEmpty {
            let what = purpose == .replaceFile ? "This file's format" : "The new file's format"
            let answer = LossDialog.ask(
                title: "Some chapter details would not be kept",
                message: "\(what) (\(ChapterOutput.marksName(output))) cannot hold everything in this list. The details below are left out. "
                    + (purpose == .replaceFile ? "The old file goes to the Trash, so it would hold the only copy of them." : "Your edited list stays in the editor."),
                items: reply.losses, headings: [:], proceedTitle: goOnTitle, switchTitle: nil, rememberOffered: false)
            guard answer.answer == .proceed else { return nil }
        }
        // Nothing can change the list while it is locked, so the reply is for the list as it stands now.
        guard document.takingTimes(from: reply.document) != nil || document == before else {
            message = "The chapters changed while they were being checked, so nothing was done. Try again."
            messageIsError = true
            return nil
        }
        return reply
    }

    /// Asks the person to agree to replacing the file. A test sets this so that no window opens; nil asks in a window.
    var confirmReplace: (() -> Bool)?

    /// Replace the file with a copy that has these chapters, after the person agrees.
    func save() async -> Bool {
        guard purpose == .replaceFile, let info else { return false }
        // Locked from the first check to the end: the list sent is the list kept, and nothing typed meanwhile is lost.
        lock("saving the chapters of \(source.lastPathComponent)")
        defer { unlock() }
        guard let reply = await approve(goOnTitle: "Continue") else { return false }
        let agreed: Bool
        if let confirmReplace {
            agreed = confirmReplace()
        } else {
            let alert = NSAlert()
            alert.messageText = "Replace the original file?"
            alert.informativeText = "The chapters are saved in a copy of \(source.lastPathComponent), which is checked and then takes its place. "
                + "The original moves to the system Trash. The sound and pictures are not changed."
            alert.alertStyle = .warning
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Replace Original").hasDestructiveAction = true
            agreed = alert.runModal() == .alertSecondButtonReturn
        }
        guard agreed else { return false }
        busy = true
        message = "Saving the chapters in a checked copy…"
        messageIsError = false
        defer { busy = false }
        let atSave = document
        do {
            let job = ChapterSaveJob(source: source.path, document: reply.document, revision: info.revision, replaceOriginal: true,
                                     pictureFolder: pictureFolder.path, automaticPictures: ChapterPictureSettings.automatic,
                                     agreedTagLoss: reply.tagLost)
            let _: ChapterSaveReply = try await ChapterWorker.call(ChapterSaveReply.self, script: script,
                                                                   mode: "--save-chapters", job: job, owner: self)
        } catch {
            message = "Not saved: \(error.localizedDescription) The file is unchanged."
            messageIsError = true
            return false
        }
        // The file is saved. Read it again; if the list in the window is no longer the one that was sent (it should not
        // be possible while locked), keep the window's list rather than replace it.
        let newer = document != atSave
        if !newer { undoManager.removeAllActions(withTarget: self) }
        await load(keepingEdits: newer, afterSave: true)
        if messageIsError { return true }
        message = newer ? "Saved. The changes made while saving are kept in the window and are not saved yet. The previous file is in the Trash."
                        : "Saved. The previous file is in the Trash."
        messageIsError = false
        return true
    }
}

// MARK: - Changes the views make to one chapter

extension ChapterSession {
    /// A binding to one chapter, for the details pane. Every change is an undo step; quick changes of one field join.
    func chapterBinding(_ path: ChapterPath, _ name: String, group: String? = nil) -> Binding<Chapter> {
        Binding(get: { self.document.chapter(at: path) ?? Chapter() },
                set: { new in self.change(name, group: group) { $0.update(path) { $0 = new } } })
    }

    /// A binding to the names of a chapter or a set.
    func namesBinding(_ path: ChapterPath) -> Binding<[ChapterName]> {
        let key = "names:\(path.id)"
        return Binding(
            get: { path.isEdition ? (self.document.edition(path)?.names ?? []) : (self.document.chapter(at: path)?.names ?? []) },
            set: { new in
                self.change("Edit Names", group: key) { document in
                    if path.isEdition { document.updateEdition(path.edition) { $0.names = new } } else { document.update(path) { $0.names = new } }
                }
            })
    }

    func setTimes(_ path: ChapterPath, start: ChapterTime? = nil, end: ChapterTime?? = nil, name: String) {
        let uid = document.chapter(at: path)?.uid
        change(name, group: "time:\(path.id)") { document in
            document.update(path) { chapter in
                if let start { chapter.start = start }
                if let end { chapter.end = end }
            }
            document.sortByTime { self.knownNs($0) }
        }
        if let uid, let moved = document.path(ofChapter: uid) { selection = moved }
    }

    func isEditable(_ path: ChapterPath) -> Bool { document.isEditable(path) }

    /// The words VoiceOver reads for a row: one sentence.
    func spoken(_ path: ChapterPath) -> String {
        if path.isEdition {
            guard let edition = document.edition(path) else { return "" }
            var parts = ["Chapter set \(path.edition + 1) of \(document.editions.count)",
                         edition.firstName.isEmpty ? "no name" : edition.firstName]
            if edition.isDefault { parts.append("default") }
            if edition.hidden { parts.append("hidden") }
            if edition.ordered { parts.append("ordered") }
            if edition.readOnly { parts.append("cannot be edited") }
            parts.append("\(edition.chapters.count) chapters")
            return parts.joined(separator: ", ")
        }
        guard let chapter = document.chapter(at: path), let parent = path.parent else { return "" }
        let count = (parent.isEdition ? document.edition(parent)?.chapters.count : document.chapter(at: parent)?.children.count) ?? 0
        let position = (path.chapter.last ?? 0) + 1
        var parts = ["\(path.depth == 1 ? "Chapter" : "Sub-chapter") \(position) of \(count)",
                     chapter.firstName.isEmpty ? "no name" : chapter.firstName, "starts \(timeText(chapter.start))"]
        if let end = chapter.end { parts.append("ends \(timeText(end))") }
        if chapter.hidden { parts.append("hidden") }
        if !chapter.enabled { parts.append("disabled") }
        if let mark = ChapterOutput.leftOut(document, path, output: output) { parts.append(mark) }
        return parts.joined(separator: ", ")
    }

    func flags(_ path: ChapterPath) -> String {
        if path.isEdition {
            guard let edition = document.edition(path) else { return "" }
            return [edition.isDefault ? "Default" : nil, edition.hidden ? "Hidden" : nil, edition.ordered ? "Ordered" : nil,
                    edition.readOnly ? "Read-only" : nil].compactMap { $0 }.joined(separator: ", ")
        }
        guard let chapter = document.chapter(at: path) else { return "" }
        return [chapter.hidden ? "Hidden" : nil, chapter.enabled ? nil : "Disabled"].compactMap { $0 }.joined(separator: ", ")
    }

    func displayName(_ path: ChapterPath) -> String {
        if path.isEdition {
            let name = document.edition(path)?.firstName ?? ""
            return name.isEmpty ? "Chapter set \(path.edition + 1)" : name
        }
        let name = document.chapter(at: path)?.firstName ?? ""
        return name.isEmpty ? "(no name)" : name
    }
}

// MARK: - The window's model

/// Holds the files open in the editor (one tab each, so a chapter can be copied to another file) and the one player.
@MainActor
final class ChapterEditorModel: ObservableObject {
    let target: ChapterTarget
    let player = ChapterPlayerModel()
    @Published private(set) var sessions: [ChapterSession] = []
    @Published var activeID: UUID?
    /// Every file saved with new chapters in this window, in the order they were saved, each once.
    private(set) var savedFiles: [URL] = []

    /// The editors that are open, so that quitting the app can ask about unsaved chapter changes. Held weakly.
    private static var open: [WeakEditor] = []
    private final class WeakEditor { weak var model: ChapterEditorModel?; init(_ model: ChapterEditorModel) { self.model = model } }

    /// What quitting would lose or interrupt: chapter changes not saved, and what is running that matters (`saving`: a save or
    /// a check before the list is used, said in words, nil when there is none). A read in progress is not work: it only
    /// reads, so quitting stops it.
    static var unsavedWork: (dirty: Bool, saving: String?) {
        open.removeAll { $0.model == nil }
        let models = open.compactMap(\.model)
        return (models.contains { $0.anyDirty }, models.compactMap(\.lockedWhat).first)
    }

    /// Stop everything the helper is doing for any open editor and wait a moment for it to end.
    static func stopWorkers() { ChapterWorker.stopAll(waitingUpTo: 5) }

    init(target: ChapterTarget) {
        self.target = target
        Self.open.append(WeakEditor(self))
        let first = ChapterSession(source: target.source, purpose: target.purpose, script: target.script, starting: target.existing)
        sessions = [first]
        activeID = first.id
        wire(first)
    }

    var active: ChapterSession { sessions.first { $0.id == activeID } ?? sessions[0] }
    var anyDirty: Bool { sessions.contains { $0.dirty } }
    /// True while any file is being saved, or checked for use: the window must not be closed then.
    var anyBusy: Bool { sessions.contains { $0.busy || $0.locked } }
    /// True only while a save, or the check before using the list, is running: the window must not be closed then.
    var anyLocked: Bool { sessions.contains { $0.locked } }
    /// What the save or check is doing, in words, or nil.
    var lockedWhat: String? { sessions.first { $0.locked }.map { $0.lockReason.isEmpty ? "saving chapters" : $0.lockReason } }
    /// Stop the reads and imports that are running (never a save).
    func stopReads() { sessions.forEach { $0.stopReading() } }

    private func wire(_ session: ChapterSession) {
        let source = session.source
        session.timeResolver = { [weak self] time in
            if let known = time.knownNanoseconds { return known }
            if case .frame(let number) = time, let player = self?.player, player.source == source {
                return player.nanoseconds(ofFrame: number)
            }
            return nil
        }
    }

    func start() async {
        await active.load()
        activate(active)
    }

    func activate(_ session: ChapterSession) {
        activeID = session.id
        guard let info = session.info, player.source != session.source else { return }
        player.load(session.source, hasVideo: info.hasVideo, durationNanoseconds: info.duration)
    }

    /// The player's position, when it is showing this session's file.
    func playerPosition(for session: ChapterSession) -> Int64? {
        player.source == session.source ? player.positionNanoseconds : nil
    }

    func openAnother() {
        let panel = NSOpenPanel()
        panel.title = "Choose a file whose chapters you want to edit or copy from"
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        openSession(at: url)
    }

    /// Open `url` in a tab of its own, or go to its tab when it is open already.
    func openSession(at url: URL) {
        if let found = sessions.first(where: { $0.source == url }) { activate(found); return }
        let session = ChapterSession(source: url, purpose: .replaceFile, script: target.script)
        wire(session)
        sessions.append(session)
        Task { [weak self, weak session] in
            guard let session else { return }
            await session.load()
            guard let self, sessions.contains(where: { $0.id == session.id }) else { return }
            if session.loaded { activate(session) } else { activeID = session.id }
        }
    }

    /// Close a tab. Its undo list goes with it. Nothing closes while the file is being saved; a tab that is only reading closes and ends the read. `askFirst` is false only
    /// in tests, which have no window to show the question in.
    func close(_ session: ChapterSession, askFirst: Bool = true) {
        guard sessions.count > 1, session.id != sessions.first?.id, !session.locked else { return }
        if session.dirty && askFirst {
            let alert = NSAlert()
            alert.messageText = "Close \(session.name) without saving?"
            alert.informativeText = "Its chapter changes are lost."
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Close Without Saving").hasDestructiveAction = true
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        session.stopReading()   // a read still running for this tab ends with it
        session.undoManager.removeAllActions(withTarget: session)
        session.undoManager.removeAllActions()
        sessions.removeAll { $0.id == session.id }
        if let first = sessions.first { activate(first) }
    }

    /// The editor is going away: no tab keeps an undo step.
    func shutdown() {
        Self.open.removeAll { $0.model === self || $0.model == nil }
        stopReads()
        for session in sessions {
            session.undoManager.removeAllActions(withTarget: session)
            session.undoManager.removeAllActions()
        }
        player.close()
    }

    func copy(_ path: ChapterPath, from session: ChapterSession, to other: ChapterSession) {
        guard let clip = session.clip(path), !other.locked else { return }
        other.receive(clip)
        activate(other)
    }

    func noteSaved(_ session: ChapterSession) { if !savedFiles.contains(session.source) { savedFiles.append(session.source) } }

    // MARK: Player actions

    func actions(for session: ChapterSession) -> ChapterPlayerActions {
        let selected = session.selection
        let editableChapter = selected.map { !$0.isEdition && session.isEditable($0) } ?? false
        return ChapterPlayerActions(
            setStart: { [weak self, weak session] in
                guard let self, let session, let path = session.selection, !path.isEdition, let time = self.player.startTime() else { return }
                session.setTimes(path, start: time, name: "Set Chapter Start")
            },
            setEnd: { [weak self, weak session] in
                guard let self, let session, let path = session.selection, !path.isEdition, let time = self.player.endTime() else { return }
                session.setTimes(path, end: .some(time), name: "Set Chapter End")
            },
            addHere: { [weak self, weak session] in
                guard let self, let session else { return }
                session.addAtPlayer(self.player.startTime())
            },
            goToStart: { [weak self, weak session] in
                guard let self, let session, let path = session.selection, let chapter = session.document.chapter(at: path) else { return }
                self.player.seek(toNanoseconds: session.ns(chapter.start))
            },
            usePicture: { [weak self, weak session] in
                guard let self, let session else { return }
                self.useShownFrame(session)
            },
            canSet: editableChapter && !session.locked && !session.busy,
            canAdd: session.loaded && !session.locked && !session.busy,
            canGo: selected.map { !$0.isEdition } ?? false,
            canPicture: session.hasVideo && session.loaded && !session.locked && !session.busy && !session.picturesWorking)
    }

    /// Take the picture shown in the player as the picture of the chapter that holds its time (plan section 4.3): the
    /// selected chapter when the time lies inside it, otherwise the top-level chapter that holds it.
    func useShownFrame(_ session: ChapterSession) {
        guard session.hasVideo, !session.picturesWorking, player.source == session.source,
              case .frame(let number)? = player.startTime(),
              let time = player.nanoseconds(ofFrame: number) else { return }
        guard let target = session.document.pictureTarget(atNanoseconds: time, selected: session.selection,
                                                          endOfFile: session.info?.duration) else {
            session.message = "No chapter holds the shown picture, so no picture was set."
            session.messageIsError = true
            return
        }
        Task { await session.grabPicture(frame: number, for: target) }
    }

    /// Marks on the slider: every chapter start of the active file.
    func marks(for session: ChapterSession) -> [Int64] {
        session.document.allPaths.compactMap { path in
            path.isEdition ? nil : session.document.chapter(at: path).flatMap { session.knownNs($0.start) }
        }
    }
}

// MARK: - What the menu bar can reach

struct ChapterActions {
    var canUse = false
    var canAdd = false
    var canSet = false
    var canGo = false
    var canSave = false
    var addAtPlayer: () -> Void = {}
    var addAtStart: () -> Void = {}
    var addAtEnd: () -> Void = {}
    var setStart: () -> Void = {}
    var setEnd: () -> Void = {}
    var goToStart: () -> Void = {}
    var playPause: () -> Void = {}
    var stepBack: () -> Void = {}
    var stepForward: () -> Void = {}
    var bigStepBack: () -> Void = {}
    var bigStepForward: () -> Void = {}
    var expandAll: () -> Void = {}
    var collapseAll: () -> Void = {}
    var importChapters: () -> Void = {}
    var exportChapters: () -> Void = {}
    var revert: () -> Void = {}
    var save: () -> Void = {}
    var canPicture = false
    var canRemovePicture = false
    var choosePicture: () -> Void = {}
    var usePicture: () -> Void = {}
    var removePicture: () -> Void = {}
    /// Undo and Redo of the file shown now (each tab has its own list).
    var canUndo = false
    var canRedo = false
    var undo: () -> Void = {}
    var redo: () -> Void = {}
    /// The layout of the window (D-139): whether the chapter list is hidden, and the two ways to change the layout.
    var listHidden = false
    var toggleList: () -> Void = {}
    var resetLayout: () -> Void = {}
}

private struct ChapterActionsKey: FocusedValueKey { typealias Value = ChapterActions }

extension FocusedValues {
    var chapterActions: ChapterActions? {
        get { self[ChapterActionsKey.self] }
        set { self[ChapterActionsKey.self] = newValue }
    }
}

/// The Chapters menu: every action of the editor, with a shortcut, for people who do not use the mouse. The single
/// letters I, O, N and G work in the player too; these use Option and Command so that they never clash with typing.
struct ChapterCommands: Commands {
    @FocusedValue(\.chapterActions) private var actions
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true

    /// Undo and redo through the responder chain, as the system's own items do.
    private func sendToResponders(_ name: String) { NSApp.sendAction(Selector((name)), to: nil, from: nil) }

    /// True when a text field is being typed in and has something of its own to undo.
    private func textFieldCanUndo(redo: Bool) -> Bool {
        guard let view = NSApp.keyWindow?.firstResponder as? NSTextView, let manager = view.undoManager else { return false }
        return redo ? manager.canRedo : manager.canUndo
    }

    var body: some Commands {
        // One undo list per open file: Command-Z undoes the file in front, never one in a hidden tab. Typing in a field still
        // undoes its own text first, and outside the chapter editor this behaves as the system's Undo and Redo do.
        CommandGroup(replacing: .undoRedo) {
            Button("Undo") {
                if let actions, !textFieldCanUndo(redo: false) { actions.undo() } else { sendToResponders("undo:") }
            }
            .keyboardShortcut("z", modifiers: .command)
            .disabled(actions != nil && !textFieldCanUndo(redo: false) && !(actions?.canUndo ?? false))
            Button("Redo") {
                if let actions, !textFieldCanUndo(redo: true) { actions.redo() } else { sendToResponders("redo:") }
            }
            .keyboardShortcut("z", modifiers: [.command, .shift])
            .disabled(actions != nil && !textFieldCanUndo(redo: true) && !(actions?.canRedo ?? false))
        }
        CommandMenu("Chapters") {
            Button("Add Chapter at Player Position") { actions?.addAtPlayer() }
                .keyboardShortcut("n", modifiers: [.option, .command]).disabled(actions?.canAdd != true)
            Button("Add Chapter at Start") { actions?.addAtStart() }.disabled(actions?.canAdd != true)
            Button("Add Chapter at End") { actions?.addAtEnd() }.disabled(actions?.canAdd != true)
            Divider()
            Button("Set Start from Player") { actions?.setStart() }
                .keyboardShortcut("i", modifiers: [.option, .command]).disabled(actions?.canSet != true)
            Button("Set End from Player") { actions?.setEnd() }
                .keyboardShortcut("o", modifiers: [.option, .command]).disabled(actions?.canSet != true)
            Button("Go to Chapter Start") { actions?.goToStart() }
                .keyboardShortcut("g", modifiers: [.option, .command]).disabled(actions?.canGo != true)
            Divider()
            Button("Choose Chapter Picture…") { actions?.choosePicture() }.disabled(actions?.canPicture != true)
            Button("Use Shown Frame as Chapter Picture") { actions?.usePicture() }
                .disabled(actions?.canPicture != true || !(actions?.canUse ?? false))
            Button("Remove Chapter Picture") { actions?.removePicture() }.disabled(actions?.canRemovePicture != true)
            Toggle("Show Chapter Pictures", isOn: $showPictures)
            Divider()
            Button("Play or Pause") { actions?.playPause() }
                .keyboardShortcut("p", modifiers: [.option, .command]).disabled(actions?.canUse != true)
            Button("Step Back") { actions?.stepBack() }
                .keyboardShortcut(.leftArrow, modifiers: [.option, .command]).disabled(actions?.canUse != true)
            Button("Step Forward") { actions?.stepForward() }
                .keyboardShortcut(.rightArrow, modifiers: [.option, .command]).disabled(actions?.canUse != true)
            Button("Step Back by Ten") { actions?.bigStepBack() }
                .keyboardShortcut(.leftArrow, modifiers: [.option, .command, .shift]).disabled(actions?.canUse != true)
            Button("Step Forward by Ten") { actions?.bigStepForward() }
                .keyboardShortcut(.rightArrow, modifiers: [.option, .command, .shift]).disabled(actions?.canUse != true)
            Divider()
            Button("Expand All") { actions?.expandAll() }.disabled(actions?.canUse != true)
            Button("Collapse All") { actions?.collapseAll() }.disabled(actions?.canUse != true)
            Divider()
            Button(actions?.listHidden == true ? "Show Chapter List" : "Hide Chapter List") { actions?.toggleList() }
                .keyboardShortcut("s", modifiers: [.control, .command]).disabled(actions == nil)
            Button("Reset Layout") { actions?.resetLayout() }.disabled(actions == nil)
            Divider()
            Button("Import Chapters…") { actions?.importChapters() }.disabled(actions?.canUse != true)
            Button("Export Chapters…") { actions?.exportChapters() }.disabled(actions?.canUse != true)
            Button("Revert to File") { actions?.revert() }.disabled(actions?.canUse != true)
            Button("Save Chapters…") { actions?.save() }
                .keyboardShortcut("s", modifiers: [.option, .command]).disabled(actions?.canSave != true)
        }
    }
}

// MARK: - The tree

/// The right-click menu on the tree, and the same actions under the Edit button, so that they can be reached without a
/// mouse. `path` is the row it was opened on (nil for the empty part of the tree).
private struct ChapterMenuContent: View {
    @ObservedObject var session: ChapterSession
    let model: ChapterEditorModel
    let path: ChapterPath?

    private var isChapter: Bool { path.map { !$0.isEdition } ?? false }
    private var editable: Bool { path.map { session.document.isEditable($0) } ?? true }
    private var hasChildren: Bool { path.flatMap { session.document.chapter(at: $0) }.map { !$0.children.isEmpty } ?? false }
    private var player: Int64? { model.playerPosition(for: session) }

    var body: some View {
        Group { items }.disabled(session.locked || session.busy)
    }

    @ViewBuilder private var items: some View {
        Button("Add New Edition Before") { session.addEdition(before: true, relativeTo: path) }.disabled(path == nil)
        Button("Add New Edition After") { session.addEdition(before: false, relativeTo: path) }
        Divider()
        Button("Add New Chapter Before") { session.addChapter(before: true, relativeTo: path, player: player) }
            .disabled(path != nil && !editable)
        Button("Add New Chapter After") { session.addChapter(before: false, relativeTo: path, player: player) }
            .disabled(path != nil && !editable)
        Button("Add New Sub-chapter Inside") { if let path { session.addSubChapter(into: path, player: player) } }
            .disabled(!isChapter || !editable)
        Button("Generate Sub-chapters…") { session.bulk = ChapterBulkRequest(kind: .generate, selection: path) }
            .disabled(!isChapter || !editable)
        Divider()
        Button("Duplicate Selected Edition or Chapter") { if let path { session.duplicate(path) } }
            .disabled(path == nil || !editable)
        Button("Choose Chapter Picture…") { if let path { session.chooseImage(for: path) } }
            .disabled(!isChapter || !editable)
        if PictureSettings.offerBars {
            Button("Remove Black Bars…") { if let path { Task { await session.findBlackBars(at: path) } } }
                .disabled(!isChapter || !editable || session.picturesWorking
                          || path.flatMap { session.document.chapter(at: $0)?.picture } == nil)
        }
        Button("Remove Chapter Picture") { if let path { session.removePicture(at: path) } }
            .disabled(!isChapter || !editable || path.flatMap { session.document.chapter(at: $0)?.picture } == nil)
        Menu("Copy to Another File") {
            ForEach(model.sessions.filter { $0.id != session.id }) { other in
                Button(other.name) { if let path { model.copy(path, from: session, to: other) } }
            }
            Button("Open Another File…") { model.openAnother() }
        }
        .disabled(path == nil)
        Button("Remove Selected Edition or Chapter") { if let path { session.remove(path) } }
            .disabled(path == nil || !editable)
        Button("Renumber Sub-chapters…") { session.bulk = ChapterBulkRequest(kind: .renumber, selection: path) }
            .disabled(!isChapter || !hasChildren || !editable)
        Button("Additional Modifications…") { session.bulk = ChapterBulkRequest(kind: .shift, selection: path) }
        Divider()
        Button("Expand All") { session.expandAll() }
        Button("Collapse All") { session.collapseAll() }
    }
}

private struct ChapterRowView: View {
    @ObservedObject var session: ChapterSession
    let row: ChapterSession.Row
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true

    var body: some View {
        let path = row.path
        let mark = ChapterOutput.leftOut(session.document, path, output: session.output)
        let chapter = session.document.chapter(at: path)
        HStack(spacing: 0) {
            HStack(spacing: 4) {
                Color.clear.frame(width: CGFloat(path.depth) * 14, height: 1)
                if row.hasChildren {
                    Button { session.toggle(path) } label: {
                        Image(systemName: row.collapsed ? "chevron.right" : "chevron.down").frame(width: 12)
                    }
                    .buttonStyle(.plain)
                    .accessibilityHidden(true)
                } else {
                    Color.clear.frame(width: 12, height: 1)
                }
                Image(systemName: path.isEdition ? "rectangle.stack" : (path.depth > 1 ? "bookmark.circle" : "bookmark"))
                    .foregroundStyle(.secondary).accessibilityHidden(true)
                Text(session.displayName(path))
                    .fontWeight(path.isEdition ? .semibold : .regular)
                    .foregroundStyle(session.displayName(path) == "(no name)" ? .secondary : .primary)
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if showPictures { ChapterThumbnail(session: session, chapter: path.isEdition ? nil : chapter) }
            Text(chapter.map { session.timeText($0.start) } ?? "").monospacedDigit().frame(width: 104, alignment: .leading)
            Text(chapter?.end.map { session.timeText($0) } ?? "").monospacedDigit().frame(width: 104, alignment: .leading)
            Text(session.flags(path)).foregroundStyle(.secondary).lineLimit(1).frame(width: 130, alignment: .leading)
            Group {
                if let mark {
                    Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange).help(mark)
                } else {
                    Color.clear
                }
            }
            .frame(width: 22)
        }
        .font(.callout)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(session.spoken(path))
        .accessibilityAction(named: row.collapsed ? "Expand" : "Collapse") { if row.hasChildren { session.toggle(path) } }
        .onDrop(of: [.fileURL], isTargeted: nil) { providers in session.dropPicture(providers, on: path) }
    }
}

private struct ChapterTreeView: View {
    @ObservedObject var session: ChapterSession
    let model: ChapterEditorModel
    @AppStorage(ChapterPictureSettings.showKey) private var showPictures = true

    private var selection: Binding<Set<ChapterPath>> {
        Binding(get: { session.selection.map { [$0] } ?? [] },
                set: { new in session.selection = new.first { $0 != session.selection } ?? new.first })
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                Text("Name").frame(maxWidth: .infinity, alignment: .leading)
                if showPictures { Text("Picture").frame(width: 44, alignment: .leading) }
                Text("Start").frame(width: 104, alignment: .leading)
                Text("End").frame(width: 104, alignment: .leading)
                Text("Flags").frame(width: 130, alignment: .leading)
                Color.clear.frame(width: 22)
            }
            .font(.caption.bold()).foregroundStyle(.secondary)
            // The empty cell above the warning marks would otherwise take half the height from the list.
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 10).padding(.vertical, 4)
            .accessibilityHidden(true)
            Divider()
            List(selection: selection) {
                ForEach(session.visibleRows) { row in
                    ChapterRowView(session: session, row: row).tag(row.path)
                }
            }
            .contextMenu(forSelectionType: ChapterPath.self) { items in
                ChapterMenuContent(session: session, model: model, path: items.first)
            }
            .accessibilityLabel("Chapters")
            if session.document.editions.isEmpty {
                Text("This file has no chapters. Use Add Chapter at Player Position, or the Edit menu, to make some.")
                    .font(.callout).foregroundStyle(.secondary).padding(8)
            }
        }
        .background(.background)
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.secondary.opacity(0.3)))
    }
}

// MARK: - The details pane

/// A time typed as text, with Set from Player. Committed on Return or when the field loses the keyboard.
private struct ChapterTimeField: View {
    let title: String
    let text: String
    var hint: String?
    var readOnly = false
    var allowsNone = false
    let commit: (String) -> Bool
    var setFromPlayer: (() -> Void)?

    @State private var draft = ""
    @State private var bad = false
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                TextField(title, text: $draft, prompt: Text(allowsNone ? "None" : "0:00:00.000"))
                    .textFieldStyle(.roundedBorder)
                    .monospacedDigit()
                    .focused($focused)
                    .disabled(readOnly)
                    .onSubmit { bad = !commit(draft) }
                    .accessibilityLabel(title)
                if let setFromPlayer {
                    Button("Set from Player", action: setFromPlayer).disabled(readOnly)
                        .accessibilityLabel("Set \(title.lowercased()) from the player")
                }
            }
            if bad {
                Label("That is not a time. Use hours:minutes:seconds.milliseconds.", systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(.red)
            } else if let hint {
                Label(hint, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
            }
        }
        .onAppear { draft = text }
        .onChange(of: text) { new in if !focused { draft = new }; bad = false }
        .onChange(of: focused) { now in
            if !now && draft != text {
                if commit(draft) { bad = false } else { draft = text; bad = false }
            }
        }
    }
}

/// A language tag: typed (with suggestions under the box as you type, #367), or chosen with the labelled "Choose…"
/// button (language, then script and region). The worker checks it against the IANA registry; a tag that is not valid
/// shows why.
struct LanguageTagField: View {
    @Binding var language: String
    var disabled = false
    @ObservedObject private var service = LanguageTagService.shared
    @State private var showing = false

    var body: some View {
        HStack(spacing: 4) {
            LanguageSuggestionField(
                text: $language, disabled: disabled,
                help: service.cached(language)?.name ?? "A language tag such as en, en-ZA or zh-Hant-TW. Suggestions appear as you type.",
                suggest: { typed in
                    guard let lists = service.lists else { return [] }
                    return LanguageTagComposer.suggestions(lists, typed, recent: service.recent)
                },
                picked: { service.remember($0) })
                .frame(width: 110, height: 22)
                .onChange(of: language) { service.ask($0) }
            if let check = service.cached(language), !check.valid {
                Image(systemName: "xmark.circle.fill").foregroundStyle(.red).help(check.reason ?? "This is not a valid language tag.")
                    .accessibilityLabel("Not a valid language tag. \(check.reason ?? "")")
            }
            Button("Choose…") { showing = true }
                .buttonStyle(.bordered).controlSize(.small).disabled(disabled)
                .help("Choose a language, script and region")
                .accessibilityLabel("Choose a language, script and region")
                .popover(isPresented: $showing, arrowEdge: .bottom) { LanguageTagPopover(tag: $language, showing: $showing) }
        }
        .onAppear { service.ask(language); service.loadLists() }
    }
}

/// The picker: one search for the language, then optional script, region and variant, and the tag it makes in words.
struct LanguageTagPopover: View {
    @Binding var tag: String
    @Binding var showing: Bool
    @ObservedObject private var service = LanguageTagService.shared
    @State private var query = ""
    @State private var language = ""
    @State private var script = ""
    @State private var region = ""
    @State private var variant = ""
    @State private var custom = false
    @State private var typed = ""

    private var composed: String {
        custom ? typed.trimmingCharacters(in: .whitespaces)
               : LanguageTagComposer.compose(language: language, script: script, region: region, variant: variant)
    }

    private func choose(_ chosen: String) {
        tag = chosen
        service.remember(chosen)
        showing = false
    }

    /// Fill the menus from a tag; a tag the menus cannot show exactly goes to the custom box.
    private func apply(_ current: String) {
        if LanguageTagComposer.fitsTheMenus(current) {
            let parts = LanguageTagComposer.split(current)
            language = service.lists.map { LanguageTagComposer.canonicalLanguage($0, parts.language) } ?? parts.language
            script = parts.script; region = parts.region; variant = parts.variant
        } else {
            custom = true; typed = current
        }
    }

    private func start() {
        let current = tag.trimmingCharacters(in: .whitespaces)
        if current.isEmpty || current.lowercased() == "und" { return }
        apply(current)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if custom {
                TextField("Language tag", text: $typed, prompt: Text("e.g. de-CH-1996 or x-private"))
                    .textFieldStyle(.roundedBorder).accessibilityLabel("Custom language tag")
                    .onChange(of: typed) { service.ask($0) }
                Button("Back to the Pickers") { custom = false }.buttonStyle(.link)
            } else {
                TextField("Search languages", text: $query, prompt: Text("Name or code"))
                    .textFieldStyle(.roundedBorder).accessibilityLabel("Search languages")
                languageList
                if !language.isEmpty { partMenus }
            }
            readout
            HStack {
                Button("Custom Tag…") { typed = composed; custom = true; service.ask(typed) }.disabled(custom)
                Spacer()
                Button("Cancel") { showing = false }.keyboardShortcut(.cancelAction)
                Button("Use Tag") { choose(service.cached(composed)?.tag ?? composed) }
                    .keyboardShortcut(.defaultAction).disabled(!(service.cached(composed)?.valid ?? false))
            }
        }
        .padding(12).frame(width: 380)
        .onAppear { service.loadLists(); start(); service.ask(composed) }
        .onChange(of: composed) { service.ask($0) }
    }

    @ViewBuilder private var languageList: some View {
        if let lists = service.lists {
            let found = LanguageTagComposer.search(lists, query)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if query.isEmpty {
                        row("Undetermined", "und", selected: false) { choose("und") }
                        ForEach(service.recent, id: \.self) { recent in row("Recent", recent, selected: false) { choose(recent) } }
                    }
                    ForEach(Array(found.enumerated()), id: \.element.id) { position, item in
                        row(item.native.isEmpty || item.native == item.name ? item.name : "\(item.name) · \(item.native)",
                            item.subtag, selected: item.subtag == language && script.isEmpty && region.isEmpty && variant.isEmpty) {
                            language = item.subtag; script = ""; region = ""; variant = ""
                        }
                        // The best match shows its full tags (en-GB, pt-BR, zh-Hant) indented under it (#367).
                        if position == 0, !query.isEmpty {
                            ForEach(LanguageTagComposer.tags(lists, under: item.subtag, matching: query)) { full in
                                row(full.native.isEmpty || full.native == full.name ? full.name : "\(full.name) · \(full.native)",
                                    full.tag, selected: full.tag == composed, indent: 16) { apply(full.tag) }
                            }
                        }
                    }
                    if found.isEmpty { Text("No language matches.").foregroundStyle(.secondary).padding(.vertical, 4) }
                }
            }
            .frame(height: 170)
        } else if let problem = service.listsProblem {
            Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout)
        } else {
            ProgressView("Loading the language list…").frame(height: 60)
        }
    }

    @ViewBuilder private var partMenus: some View {
        if let lists = service.lists {
            let scripts = LanguageTagComposer.scripts(lists, for: language)
            let regions = LanguageTagComposer.regions(lists, for: language)
            Picker("Script", selection: $script) {
                Text("None").tag("")
                ForEach(scripts.first) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                Divider()
                ForEach(scripts.others) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
            }
            Picker("Region", selection: $region) {
                Text("None").tag("")
                ForEach(regions.first) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                Divider()
                ForEach(regions.others) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
            }
            let variants = LanguageTagComposer.variants(lists, after: LanguageTagComposer.compose(language: language, script: script, region: region))
            if !variants.isEmpty {
                Picker("Variant", selection: $variant) {
                    Text("None").tag("")
                    ForEach(variants) { Text("\($0.name) (\($0.subtag))").tag($0.subtag) }
                }
            }
        }
    }

    /// The tag the choices make, in words, or why it is not valid.
    @ViewBuilder private var readout: some View {
        if composed.isEmpty {
            Text("Choose a language.").font(.callout).foregroundStyle(.secondary)
        } else if let check = service.cached(composed) {
            if check.valid {
                Label("\(check.tag ?? composed) · \(check.name ?? "")", systemImage: "checkmark.circle.fill")
                    .font(.callout).foregroundStyle(.green).accessibilityLabel("\(check.tag ?? composed), \(check.name ?? "")")
            } else {
                Label(check.reason ?? "This is not a valid language tag.", systemImage: "xmark.circle.fill")
                    .font(.callout).foregroundStyle(.red)
            }
        } else {
            Text(composed).font(.callout.monospaced()).foregroundStyle(.secondary)
        }
    }

    private func row(_ title: String, _ code: String, selected: Bool, indent: CGFloat = 0, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack {
                Text(title).lineLimit(1).padding(.leading, indent)
                Spacer()
                Text(code).foregroundStyle(.secondary).monospaced()
                if selected { Image(systemName: "checkmark").accessibilityLabel("Selected") }
            }
            .padding(.vertical, 3).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

private struct ChapterNamesView: View {
    @Binding var names: [ChapterName]
    var disabled = false

    private func addName() {
        let used = Set(names.map { $0.language.lowercased() })
        let language = ChapterLanguages.common.map(\.code).first { !used.contains($0) } ?? "und"
        names.append(ChapterName(name: "", language: names.first?.language == "und" || names.isEmpty ? language : language))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(names.indices, id: \.self) { index in
                HStack {
                    TextField("Name", text: Binding(get: { names.indices.contains(index) ? names[index].name : "" },
                                                    set: { if names.indices.contains(index) { names[index].name = $0 } }))
                        .textFieldStyle(.roundedBorder).disabled(disabled)
                        .accessibilityLabel("Name \(index + 1)")
                    LanguageTagField(language: Binding(get: { names.indices.contains(index) ? names[index].language : "und" },
                                                    set: { if names.indices.contains(index) { names[index].language = $0 } }),
                                  disabled: disabled)
                    Button { if names.indices.contains(index) { names.remove(at: index) } } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.borderless).disabled(disabled)
                        .accessibilityLabel("Remove name \(index + 1)")
                }
            }
            Button { addName() } label: { Label("Add Name", systemImage: "plus.circle") }
                .buttonStyle(.borderless).disabled(disabled)
                .accessibilityLabel("Add a name in another language")
        }
    }
}

private struct ChapterDetailView: View {
    @ObservedObject var session: ChapterSession
    let model: ChapterEditorModel
    /// Observed so that picture numbers follow the player when its table has been read.
    @ObservedObject var video: TrimModel
    @AppStorage("chapterTimeUnit") private var unit = "time"

    private var player: ChapterPlayerModel { model.player }
    private var usesFrames: Bool { unit == "frames" && session.hasVideo && video.timeline != nil && player.source == session.source }

    private func shown(_ time: ChapterTime?, end: Bool) -> String {
        guard let time else { return "" }
        guard usesFrames else { return session.timeText(time) }
        if case .frame(let number) = time { return String(end ? number : number + 1) }
        guard let value = session.knownNs(time), let found = player.frame(atNanoseconds: end ? max(value - 500_000, 0) : value) else {
            return session.timeText(time)
        }
        return String(found.number + 1)
    }

    private func parsed(_ text: String, end: Bool) -> ChapterTime?? {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty { return end ? .some(nil) : nil }
        if usesFrames {
            guard let number = Int(trimmed), let count = video.timeline?.count, (1...count).contains(number) else { return nil }
            if !end { return .some(.frame(number - 1)) }
            if number < count { return .some(.frame(number)) }
            return .some(player.endTime().flatMap { time -> ChapterTime? in
                if case .frame = time { return .milliseconds(((video.timeline!.pictures[count - 1].time + video.timeline!.pictures[count - 1].duration) * 1000).rounded()) }
                return time
            })
        }
        guard let value = ChapterClock.parse(trimmed) else { return nil }
        return .some(.nanoseconds(value))
    }

    private func hint(_ chapter: Chapter, _ time: ChapterTime?) -> String? {
        guard session.hasVideo, let time, let value = session.knownNs(time), let found = player.frame(atNanoseconds: value),
              player.source == session.source else { return nil }
        return found.exact ? nil : "This time is not on a picture. Use Snap to Picture in the checks to move it."
    }

    var body: some View {
        if let path = session.selection, session.document.exists(path) {
            let editable = session.isEditable(path)
            Form {
                if !editable, let reason = session.document.edition(path)?.readOnlyReason {
                    Section { Label(reason, systemImage: "lock").font(.callout) }
                }
                if path.isEdition { editionSection(path, editable) } else { chapterSections(path, editable) }
            }
            .formStyle(.grouped)
            .id(path.id)
        } else {
            VStack { Spacer(); Text("Choose a chapter set or a chapter to see its details.").foregroundStyle(.secondary); Spacer() }
                .frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder
    private func editionSection(_ path: ChapterPath, _ editable: Bool) -> some View {
        let edition = session.document.edition(path) ?? ChapterEdition()
        Section("Chapter set") {
            Toggle("Default", isOn: Binding(get: { edition.isDefault }, set: { if $0 { session.makeDefault(path.edition) } }))
                .disabled(!editable || edition.isDefault)
            Toggle("Hidden", isOn: Binding(get: { edition.hidden },
                                           set: { value in session.change("Hide Chapter Set") { $0.updateEdition(path.edition) { $0.hidden = value } } }))
                .disabled(!editable)
            LabeledContent("Ordered", value: edition.ordered ? "Yes (cannot be changed here)" : "No")
            uidRow("UID", edition.uid, path, editable)
            HStack {
                Button("Move Up") { session.moveEdition(path.edition, by: -1) }.disabled(!editable || path.edition == 0)
                Button("Move Down") { session.moveEdition(path.edition, by: 1) }
                    .disabled(!editable || path.edition >= session.document.editions.count - 1)
            }
        }
        Section("Names of the set") { ChapterNamesView(names: session.namesBinding(path), disabled: !editable) }
    }

    @ViewBuilder
    private func chapterSections(_ path: ChapterPath, _ editable: Bool) -> some View {
        let chapter = session.document.chapter(at: path) ?? Chapter()
        let live = player.source == session.source && player.isReady
        Section("Start and end") {
            if session.hasVideo && video.timeline != nil {
                Picker("Show as", selection: $unit) {
                    Text("Time").tag("time")
                    Text("Picture number").tag("frames")
                }
                .pickerStyle(.segmented)
            }
            ChapterTimeField(title: usesFrames ? "Start (picture number)" : "Start", text: shown(chapter.start, end: false),
                             hint: hint(chapter, chapter.start), readOnly: !editable,
                             commit: { text in
                                 guard let value = parsed(text, end: false), let time = value else { return false }
                                 session.setTimes(path, start: time, name: "Set Chapter Start")
                                 return true
                             },
                             setFromPlayer: live ? { if let time = player.startTime() { session.setTimes(path, start: time, name: "Set Chapter Start") } } : nil)
            ChapterTimeField(title: usesFrames ? "End (last picture)" : "End", text: shown(chapter.end, end: true),
                             hint: nil, readOnly: !editable, allowsNone: true,
                             commit: { text in
                                 guard let value = parsed(text, end: true) else { return false }
                                 session.setTimes(path, end: .some(value), name: "Set Chapter End")
                                 return true
                             },
                             setFromPlayer: live ? { if let time = player.endTime() { session.setTimes(path, end: .some(time), name: "Set Chapter End") } } : nil)
        }
        ChapterPictureSection(session: session, path: path, editable: editable, useShownFrame: live ? { model.useShownFrame(session) } : nil)
        Section("Flags") {
            Toggle("Enabled", isOn: Binding(get: { chapter.enabled },
                                            set: { value in session.change("Enable Chapter") { $0.update(path) { $0.enabled = value } } }))
                .disabled(!editable)
            Toggle("Hidden", isOn: Binding(get: { chapter.hidden },
                                           set: { value in session.change("Hide Chapter") { $0.update(path) { $0.hidden = value } } }))
                .disabled(!editable)
        }
        Section("Identifiers") {
            uidRow("UID", chapter.uid, path, editable)
            LabeledContent("Segment UID") { Text(chapter.segmentUid ?? "None").textSelection(.enabled).foregroundStyle(.secondary) }
            LabeledContent("Segment edition UID") {
                Text(chapter.segmentEditionUid.map(String.init) ?? "None").textSelection(.enabled).foregroundStyle(.secondary)
            }
        }
        Section("Names") { ChapterNamesView(names: session.namesBinding(path), disabled: !editable) }
    }

    private func uidRow(_ title: String, _ uid: UInt64, _ path: ChapterPath, _ editable: Bool) -> some View {
        LabeledContent(title) {
            HStack {
                Text(uid == 0 ? "None yet" : String(uid)).textSelection(.enabled).foregroundStyle(.secondary).lineLimit(1)
                Button("New UID") { session.newUID(path) }.disabled(!editable)
            }
        }
    }
}

// MARK: - The checks

private struct ChapterChecksView: View {
    @ObservedObject var session: ChapterSession
    let model: ChapterEditorModel
    /// Hidden, only the heading and the summary stay, so that an error is never out of sight (D-139).
    let hidden: Bool
    let toggle: () -> Void

    private var summary: String {
        let errors = session.problems.filter(\.isError).count
        let warnings = session.problems.count - errors
        if errors == 0 && warnings == 0 { return "No problems found." }
        return [errors > 0 ? "\(errors) error\(errors == 1 ? "" : "s") (they stop Save)" : nil,
                warnings > 0 ? "\(warnings) warning\(warnings == 1 ? "" : "s")" : nil].compactMap { $0 }.joined(separator: ", ")
    }

    private var toggleButton: some View {
        Button(hidden ? "Show Checks" : "Hide Checks", action: toggle)
            .controlSize(.small)
            .help(hidden ? "Show the list of problems" : "Give the player the room. The summary stays.")
    }

    var body: some View {
        if hidden {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("Checks").font(.headline)
                Text(summary).font(.caption).foregroundStyle(session.hasErrors ? Color.red : Color.secondary)
                    .lineLimit(2)
                Spacer(minLength: 4)
                toggleButton
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            list
        }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text("Checks").font(.headline)
                Spacer(minLength: 4)
                toggleButton
            }
            Text(summary).font(.caption).foregroundStyle(.secondary)
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(session.problems) { problem in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: problem.isError ? "xmark.octagon.fill" : "exclamationmark.triangle.fill")
                                .foregroundStyle(problem.isError ? .red : .orange).accessibilityHidden(true)
                            Text(problem.message).font(.callout).fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 4)
                            if let title = problem.fixTitle {
                                Button(title) { session.fix(problem, player: model.player) }
                                    .controlSize(.small)
                                    .accessibilityLabel("Fix: \(title). \(problem.message)")
                            }
                        }
                        .contentShape(Rectangle())
                        .onTapGesture { if let place = problem.location, session.document.exists(place) { session.selection = place } }
                        .accessibilityElement(children: .contain)
                        .accessibilityLabel("\(problem.isError ? "Error" : "Warning"): \(problem.message)")
                    }
                    if !session.losses.isEmpty {
                        Text("What \(ChapterOutput.marksName(session.output)) cannot keep").font(.subheadline.bold()).padding(.top, 4)
                        ForEach(session.losses) { item in
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                Image(systemName: item.severity.symbol).foregroundStyle(.secondary).accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 0) {
                                    Text(LossNotice.displayed(item.detail + (item.value.isEmpty ? "" : ": \(item.value)"))).font(.callout)
                                    Text(LossNotice.displayed(item.effect)).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(LossNotice.spoken(item))
                        }
                    }
                    ForEach(Array(session.notes.enumerated()), id: \.offset) { _, note in
                        Label(note, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

// MARK: - The four panes

/// The chapter list above the details on the left; the player above the checks on the right (D-139). The left column,
/// the details and the checks keep the size the person gave them; the player takes every other point.
struct ChapterEditorPanes<Chapters: View, Details: View, Player: View, Checks: View>: View {
    let listHidden: Bool
    let checksHidden: Bool
    /// Changed when the remembered sizes were reset, so that they are read again.
    var generation = 0
    @ViewBuilder let chapters: () -> Chapters
    @ViewBuilder let details: () -> Details
    @ViewBuilder let player: () -> Player
    @ViewBuilder let checks: () -> Checks

    var body: some View {
        PaneSplit(.sideBySide, rule: PaneLayout.listColumn, sideFirst: true, state: listHidden ? .hidden : .shown,
                  label: "Divider between the chapter list and the player", generation: generation) {
            PaneSplit(.stacked, rule: PaneLayout.checks, sideFirst: false, state: checksHidden ? .collapsed : .shown,
                      label: "Divider between the player and the checks", generation: generation) {
                player()
            } side: {
                checks()
            }
        } side: {
            PaneSplit(.stacked, rule: PaneLayout.details, sideFirst: false,
                      label: "Divider between the chapter list and the details", generation: generation) {
                chapters()
            } side: {
                details()
            }
        }
    }
}

// MARK: - Bulk changes

/// The questions for Generate, Renumber and Additional Modifications. The worker does the change.
private struct ChapterBulkSheet: View {
    @ObservedObject var session: ChapterSession
    let request: ChapterBulkRequest
    let close: () -> Void

    @State private var kind: ChapterBulkKind
    @State private var inside = false
    @State private var offset = "0"
    @State private var stretchBy = "factor"
    @State private var factor = "1.001"
    @State private var newLength = ""
    @State private var language = "en"
    @State private var pattern = "Chapter {n}"
    @State private var generateBy = "step"
    @State private var minutes = "5"
    @State private var parts = "4"
    @State private var working = false
    @State private var problem = ""

    init(session: ChapterSession, request: ChapterBulkRequest, close: @escaping () -> Void) {
        self.session = session
        self.request = request
        self.close = close
        _kind = State(initialValue: request.kind)
        _inside = State(initialValue: request.kind == .generate || request.kind == .renumber)
    }

    private var chosenKinds: [ChapterBulkKind] { [.shift, .stretch, .language, .rename, .sort] }
    private var fixedKind: Bool { request.kind == .generate || request.kind == .renumber }
    private var selectedChapter: ChapterPath? { request.selection.flatMap { $0.isEdition ? nil : $0 } }

    private func run() {
        guard let selection = request.selection ?? (session.document.editions.isEmpty ? nil : ChapterPath(edition: 0)) else {
            problem = "There is no chapter set to change."
            return
        }
        let useChapter = (fixedKind || inside) && selectedChapter != nil
        var job = ChapterModifyJob(document: session.document, action: "sort", edition: selection.edition,
                                   path: useChapter ? selection.chapter : [])
        switch kind {
        case .shift:
            guard let seconds = Double(offset.replacingOccurrences(of: ",", with: ".")), seconds.isFinite, abs(seconds) < 1e7 else {
                problem = "Enter the shift in seconds, such as 2.5 or -1."
                return
            }
            job.action = "shift"
            job.offsetMs = seconds * 1000
        case .stretch:
            job.action = "stretch"
            if stretchBy == "factor" {
                guard let value = Double(factor.replacingOccurrences(of: ",", with: ".")), value > 0, value.isFinite else {
                    problem = "Enter a factor above zero, such as 1.001."
                    return
                }
                job.factor = factor.replacingOccurrences(of: ",", with: ".")
            } else {
                guard let wanted = ChapterClock.parse(newLength), wanted > 0, let length = session.info?.duration, length > 0 else {
                    problem = "Enter the new length as hours:minutes:seconds.milliseconds."
                    return
                }
                job.factor = "\(wanted)/\(length)"
            }
        case .language:
            guard ChapterLanguages.isValid(language) else { problem = "That is not a language in the list."; return }
            job.action = "language"
            job.language = language
        case .rename, .renumber:
            job.action = "renumber"
            job.pattern = pattern
        case .sort:
            job.action = "sort"
        case .generate:
            guard selectedChapter != nil else { problem = "Choose the chapter to add sub-chapters to."; return }
            job.action = "generate"
            job.pattern = pattern
            job.language = ChapterLanguages.isValid(language) ? language : "und"
            if generateBy == "step" {
                guard let value = Double(minutes.replacingOccurrences(of: ",", with: ".")), value > 0 else {
                    problem = "Enter the step in minutes, such as 5."
                    return
                }
                job.stepMs = value * 60_000
            } else {
                guard let count = Int(parts), (1...10_000).contains(count) else { problem = "Enter a number of parts from 1 to 10000."; return }
                job.parts = count
            }
        }
        working = true
        problem = ""
        Task {
            let failure = await session.runBulk(job, name: kind.title)
            working = false
            if let failure { problem = failure } else { close() }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(fixedKind ? request.kind.title : "Additional Modifications").font(.headline)
            if !fixedKind {
                Picker("Change", selection: $kind) { ForEach(chosenKinds) { Text($0.title).tag($0) } }
                if selectedChapter != nil {
                    Picker("Apply to", selection: $inside) {
                        Text("The whole chapter set").tag(false)
                        Text("Inside the selected chapter").tag(true)
                    }
                    .pickerStyle(.radioGroup)
                }
            }
            Group {
                switch kind {
                case .shift:
                    TextField("Move every time by (seconds, negative for earlier)", text: $offset)
                case .stretch:
                    Picker("By", selection: $stretchBy) { Text("A factor").tag("factor"); Text("Fit a new length").tag("length") }
                        .pickerStyle(.segmented)
                    if stretchBy == "factor" {
                        TextField("Multiply every time by", text: $factor)
                    } else {
                        TextField("New length of the file (h:mm:ss.mmm)", text: $newLength)
                    }
                case .language:
                    HStack { Text("Language of every name"); LanguageTagField(language: $language) }
                case .rename, .renumber:
                    TextField("Name pattern", text: $pattern)
                    Text("{n} is the position, {nn} with two digits, {nnn} with three. Only the first name of each chapter is renamed.")
                        .font(.caption).foregroundStyle(.secondary)
                case .sort:
                    Text("Puts the chapters of each list in order of their start times.").foregroundStyle(.secondary)
                case .generate:
                    Picker("Make", selection: $generateBy) { Text("One every").tag("step"); Text("Equal parts").tag("parts") }
                        .pickerStyle(.segmented)
                    if generateBy == "step" { TextField("Step in minutes", text: $minutes) } else { TextField("Number of parts", text: $parts) }
                    TextField("Name pattern", text: $pattern)
                    HStack { Text("Language of the names"); LanguageTagField(language: $language) }
                    Text("The chapter needs an end time. Existing sub-chapters stay.").font(.caption).foregroundStyle(.secondary)
                }
            }
            .textFieldStyle(.roundedBorder)
            if !problem.isEmpty { Label(problem, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout) }
            HStack {
                if working { ProgressView().controlSize(.small) }
                Spacer()
                Button("Cancel", action: close).keyboardShortcut(.cancelAction)
                Button("Apply", action: run).keyboardShortcut(.defaultAction).disabled(working)
            }
        }
        .padding(18)
        .resizableSheet(minWidth: 440, minHeight: 320, autosaveName: "chapterBulk")
    }
}

// MARK: - The window

/// The chapter editor sheet. Open it with `ChapterTarget`; `finish` is called once when it closes.
struct ChapterEditorView: View {
    @StateObject private var model: ChapterEditorModel
    let finish: (ChapterOutcome) -> Void

    init(target: ChapterTarget, finish: @escaping (ChapterOutcome) -> Void) {
        _model = StateObject(wrappedValue: ChapterEditorModel(target: target))
        self.finish = finish
    }

    var body: some View {
        ChapterEditorBody(model: model, session: model.active, finish: finish)
            .task { await model.start() }
            .onDisappear { model.shutdown() }
    }
}

/// How big the editor opens, kept here so that the layout test uses the same numbers (D-136, D-139): at least the size
/// the sheet had before it could be resized, about 80% of the visible screen, and at most 2800 × 1700 points.
enum ChapterEditorOpening {
    static let minimum = CGSize(width: 1000, height: 760)
    static let ideal = CGSize(width: 1100, height: 760)
    static let screenShare: CGFloat = 0.8
    static let largest = CGSize(width: 2800, height: 1700)
}

struct ChapterEditorBody: View {
    @ObservedObject var model: ChapterEditorModel
    @ObservedObject var session: ChapterSession
    let finish: (ChapterOutcome) -> Void

    @Environment(\.paneStore) private var store
    /// Not remembered: the editor always opens with the list, because that is where most editing is done.
    @State private var listHidden = false
    /// What this window shows; nil until it is changed here, so that the remembered choice is used.
    @State private var checksChoice: Bool?
    @State private var layoutGeneration = 0

    private var checksHidden: Bool { checksChoice ?? PaneLayout.checksHidden(in: store) }

    init(model: ChapterEditorModel, session: ChapterSession, finish: @escaping (ChapterOutcome) -> Void, listHidden: Bool = false) {
        self.model = model
        self.session = session
        self.finish = finish
        _listHidden = State(initialValue: listHidden)
    }

    private func toggleChecks() {
        let hidden = !checksHidden
        checksChoice = hidden
        store.set(hidden, forKey: PaneLayout.checksHiddenKey)
    }

    /// Hide or show the chapter list and details. A field being typed in is left first, so that it keeps what was typed:
    /// the list takes effect on the next turn, after the field has had its say.
    private func toggleList() {
        if NSApp.keyWindow?.firstResponder is NSTextView { NSApp.keyWindow?.makeFirstResponder(nil) }
        DispatchQueue.main.async { listHidden.toggle() }
    }

    private func resetLayout() {
        PaneLayout.resetAll(in: store)
        checksChoice = nil
        listHidden = false
        layoutGeneration += 1
    }

    private var undoManager: UndoManager { session.undoManager }

    private var player: ChapterPlayerModel { model.player }
    private var isOutput: Bool { if case .newOutput = session.purpose { return true } else { return false } }
    private var outputName: String { if case .newOutput(let format) = session.purpose { return format } else { return "" } }

    // MARK: Actions

    private func close() {
        guard !model.anyLocked else { return }   // only a save, or the check before using the list, blocks closing
        if model.anyDirty {
            let alert = NSAlert()
            alert.messageText = "Close the chapter editor?"
            alert.informativeText = "Your chapter changes have not been saved. They are lost if you close now."
            alert.addButton(withTitle: "Keep Editing")
            alert.addButton(withTitle: "Close Without Saving").hasDestructiveAction = true
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        finish(model.savedFiles.isEmpty ? .closed : .saved(model.savedFiles))
    }

    private func save() {
        Task {
            if await session.save() {
                model.noteSaved(session)
                model.activate(session)
            }
        }
    }

    private func use(own: Bool) {
        Task {
            if own {
                finish(.use(nil))
                return
            }
            guard let reply = await session.approve(goOnTitle: "Use These Chapters") else { return }
            // Chapters equal to the file's own are not sent: the remux then copies them as it always did.
            finish(.use(reply.document == session.fileDocument ? nil : reply.document))
        }
    }

    private func revert() {
        guard session.dirty else { return }
        let alert = NSAlert()
        alert.messageText = "Go back to the chapters in the file?"
        alert.informativeText = "Your changes in this window are undone. You can undo this."
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Revert")
        if alert.runModal() == .alertSecondButtonReturn { session.revert() }
    }

    private func report(_ failure: String?) {
        guard let failure else { return }
        session.message = failure
        session.messageIsError = true
    }

    private func importChapters() {
        let panel = NSOpenPanel()
        panel.title = "Import chapters from a chapter file or another media file"
        panel.message = "Matroska chapter XML, an OGM text file, a CUE sheet, a plain list of times and names, or any media file."
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let ordinary = ["xml", "txt", "cue", "chapters", "ogm", "text"].contains(url.pathExtension.lowercased())
        let alert = NSAlert()
        alert.messageText = "Import these chapters"
        let canAdd = session.output == "mkv" || session.output == "webm"
        alert.informativeText = canAdd
            ? "Replace the chapters in this window, or add them as a new chapter set next to the ones you have?"
            : "This format keeps one chapter set, so the imported chapters replace the ones in this window."
        alert.addButton(withTitle: "Replace")
        if canAdd { alert.addButton(withTitle: "Add as New Set") }
        alert.addButton(withTitle: "Cancel")
        let answer = alert.runModal()
        let adding = canAdd && answer == .alertSecondButtonReturn
        guard answer == .alertFirstButtonReturn || adding else { return }
        Task {
            report(ordinary ? await session.importFile(path: url.path, kind: nil, adding: adding)
                   : await session.importFromOtherFile(url, adding: adding))
        }
    }

    private func exportChapters() {
        let alert = NSAlert()
        alert.messageText = "Export the chapters"
        alert.informativeText = "Matroska XML keeps everything. The OGM text file and the plain list keep the first set's top-level chapters, one name each."
        alert.addButton(withTitle: "Matroska XML")
        alert.addButton(withTitle: "OGM Text")
        alert.addButton(withTitle: "Plain List")
        alert.addButton(withTitle: "Cancel")
        let kinds: [(String, String)] = [("xml", "xml"), ("ogm", "txt"), ("plain", "txt")]
        let index = alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        guard kinds.indices.contains(index) else { return }
        let panel = NSSavePanel()
        panel.title = "Save the chapters"
        panel.nameFieldStringValue = session.source.deletingPathExtension().lastPathComponent + " chapters." + kinds[index].1
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { report(await session.export(kind: kinds[index].0, to: url)) }
    }

    private func menuActions() -> ChapterActions {
        let chosen = model.actions(for: session)
        var actions = ChapterActions()
        actions.canUse = session.loaded && !session.busy && !session.locked
        actions.canAdd = chosen.canAdd && !session.busy && !session.locked
        actions.canSet = chosen.canSet && player.isReady && !session.locked
        actions.canGo = chosen.canGo && player.isReady
        actions.canSave = !isOutput && session.dirty && !session.hasErrors && !session.busy && !session.locked
        actions.canUndo = session.undoManager.canUndo && !session.locked
        actions.canRedo = session.undoManager.canRedo && !session.locked
        actions.undo = { session.undoManager.undo() }
        actions.redo = { session.undoManager.redo() }
        actions.addAtPlayer = { chosen.addHere() }
        actions.addAtStart = { session.addAtStart() }
        actions.addAtEnd = { session.addAtEnd() }
        actions.setStart = { chosen.setStart() }
        actions.setEnd = { chosen.setEnd() }
        actions.goToStart = { chosen.goToStart() }
        actions.playPause = { player.togglePlay() }
        actions.stepBack = { player.step(forward: false, shift: false, option: false) }
        actions.stepForward = { player.step(forward: true, shift: false, option: false) }
        actions.bigStepBack = { player.step(forward: false, shift: true, option: false) }
        actions.bigStepForward = { player.step(forward: true, shift: true, option: false) }
        actions.expandAll = { session.expandAll() }
        actions.collapseAll = { session.collapseAll() }
        actions.importChapters = { importChapters() }
        actions.exportChapters = { exportChapters() }
        actions.revert = { revert() }
        actions.save = { save() }
        let picturePath = session.selection.flatMap { $0.isEdition ? nil : $0 }
        let editableHere = picturePath.map { session.isEditable($0) } ?? false
        actions.canPicture = editableHere && session.loaded && !session.locked && !session.busy
        actions.canRemovePicture = actions.canPicture && picturePath.flatMap { session.document.chapter(at: $0)?.picture } != nil
        actions.choosePicture = { if let picturePath { session.chooseImage(for: picturePath) } }
        actions.usePicture = { chosen.usePicture() }
        actions.removePicture = { if let picturePath { session.removePicture(at: picturePath) } }
        actions.listHidden = listHidden
        actions.toggleList = { toggleList() }
        actions.resetLayout = { resetLayout() }
        return actions
    }

    // MARK: Layout

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(isOutput ? "Chapters for the new \(outputName) file" : "Chapters of \(session.name)").font(.headline)
                Spacer()
                if let info = session.info {
                    Text("\(info.format.uppercased()) · \(session.document.chapterCount) chapters"
                         + (info.duration.map { " · " + ChapterClock.label($0) } ?? ""))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if model.sessions.count > 1 {
                HStack {
                    Picker("File", selection: Binding(get: { model.activeID ?? session.id },
                                                      set: { id in if let next = model.sessions.first(where: { $0.id == id }) { model.activate(next) } })) {
                        ForEach(model.sessions) { Text($0.name + ($0.dirty ? " •" : "")).tag($0.id) }
                    }
                    .pickerStyle(.segmented).labelsHidden()
                    Button("Close This File") { model.close(session) }
                        .disabled(session.id == model.sessions.first?.id || session.busy || session.locked)
                }
            }
            if isOutput {
                Text("These chapters are written into the new file the remux makes. The file you are remuxing is not changed.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Saving puts the new chapters in a checked copy that replaces this file. The pictures and sound are not changed, and the old file goes to the Trash.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    /// The row of buttons above the chapters. When the window is too narrow for the full row, the compact one is used:
    /// the same buttons with only their icons or shorter names, so that none disappears (D-136).
    private var toolbar: some View {
        ViewThatFits(in: .horizontal) {
            toolbarRow(compact: false).labelStyle(.titleAndIcon)
            toolbarRow(compact: true).labelStyle(.iconOnly)
        }
    }

    private func toolbarRow(compact: Bool) -> some View {
        HStack(spacing: 8) {
            Button { undoManager.undo() } label: { Label("Undo", systemImage: "arrow.uturn.backward") }
                .disabled(!undoManager.canUndo || session.locked).help("Undo (Command-Z) in this file")
            Button { undoManager.redo() } label: { Label("Redo", systemImage: "arrow.uturn.forward") }
                .disabled(!undoManager.canRedo || session.locked).help("Redo (Shift-Command-Z) in this file")
            Divider().frame(height: 16)
            Button(compact ? "Add Chapter" : "Add Chapter at Player Position") { menuActions().addAtPlayer() }
                .disabled(!session.loaded || session.locked || session.busy).help("Add Chapter at Player Position: Option-Command-N, or N in the player")
            Menu("Edit") { ChapterMenuContent(session: session, model: model, path: session.selection) }
                .menuStyle(.borderlessButton).fixedSize().disabled(!session.loaded || session.locked || session.busy)
                .accessibilityLabel("Edit the chapter list: add, duplicate, remove and more")
            Spacer(minLength: 0)
            Button { toggleList() } label: {
                Label(listHidden ? "Show Chapter List" : "Hide Chapter List", systemImage: "sidebar.left")
            }
            .controlSize(.small).help("Show or hide the chapter list and details (Control-Command-S)")
            .accessibilityLabel(listHidden ? "Show Chapter List" : "Hide Chapter List")
            Button("Expand All") { session.expandAll() }.controlSize(.small)
            Button("Collapse All") { session.collapseAll() }.controlSize(.small)
        }
    }

    /// The chapter list and details on the left, the player and checks on the right, with dividers that can be dragged;
    /// the player takes the room the others do not keep (D-139).
    private var content: some View {
        VStack(spacing: 10) {
            toolbar
            ChapterEditorPanes(listHidden: listHidden, checksHidden: checksHidden, generation: layoutGeneration) {
                ChapterTreeView(session: session, model: model)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .disabled(session.locked || session.busy)
            } details: {
                ChapterDetailView(session: session, model: model, video: player.video)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .disabled(session.locked || session.busy)
            } player: {
                ChapterPlayerView(player: player, video: player.video, sound: player.sound, marks: model.marks(for: session),
                                  actions: model.actions(for: session))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            } checks: {
                ChapterChecksView(session: session, model: model, hidden: checksHidden, toggle: toggleChecks)
                    .frame(maxWidth: .infinity, alignment: .topLeading)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private var footer: some View {
        HStack {
            Button("Open Another File…") { model.openAnother() }
                .disabled(model.anyBusy)
                .help("Open a second file, to copy chapters between them")
            Button("Import…") { importChapters() }.disabled(!session.loaded || session.locked || session.busy)
            Button("Export…") { exportChapters() }.disabled(!session.loaded || session.locked || session.busy)
            Button("Revert to File") { revert() }.disabled(!session.dirty || session.locked || session.busy)
            if session.busy {
                    ProgressView().controlSize(.small)
                    ElapsedNote(what: "Working")
                }
            Text(session.message).font(.caption).foregroundStyle(session.messageIsError ? Color.red : Color.secondary).lineLimit(2)
                .accessibilityLabel(session.message)
            Spacer()
            Button("Close", action: close).keyboardShortcut(.cancelAction).disabled(model.anyLocked)
            if isOutput {
                Button("Use the File's Own Chapters") { use(own: true) }.disabled(session.locked || session.busy)
                Button("Use These Chapters") { use(own: false) }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!session.loaded || session.hasErrors || session.busy || session.locked)
            } else {
                Button("Save…") { save() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!session.loaded || !session.dirty || session.hasErrors || session.busy || session.locked)
                    .help(session.hasErrors ? "Fix the errors in the checks first" : "Save the chapters in a checked copy that replaces this file")
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if session.loaded {
                content
            } else if session.busy {
                VStack { Spacer(); ProgressView("Reading the chapters…"); ElapsedNote(what: "Reading"); Spacer() }.frame(maxWidth: .infinity, minHeight: 300)
            } else {
                VStack(spacing: 8) {
                    Spacer()
                    Label(session.message.isEmpty ? "The chapters could not be read." : session.message, systemImage: "exclamationmark.triangle")
                    Text("Nothing was changed.").foregroundStyle(.secondary)
                    Spacer()
                }
                .frame(maxWidth: .infinity, minHeight: 300)
            }
            Divider()
            footer
        }
        .padding(16)
        // Resizable (D-136, D-139): at least today's 1000 × 760, opening at about 80% of the screen (up to 2800 × 1700) or at the remembered size.
        .resizableSheet(minWidth: ChapterEditorOpening.minimum.width, minHeight: ChapterEditorOpening.minimum.height,
                        idealWidth: ChapterEditorOpening.ideal.width, idealHeight: ChapterEditorOpening.ideal.height,
                        autosaveName: "chapterEditor", screenShare: ChapterEditorOpening.screenShare,
                        largestDefault: ChapterEditorOpening.largest)
        .onChange(of: session.hasErrors) { [had = session.hasErrors] now in
            // Shown again for this window, without changing what is remembered.
            if PaneLayout.revealsChecks(hadErrors: had, hasErrors: now) { checksChoice = false }
        }
        .focusedSceneValue(\.chapterActions, menuActions())
        .onChange(of: session.selection) { new in
            // Clicking a chapter moves the player to its start (plan section 6.3).
            guard let new, !new.isEdition, let chapter = session.document.chapter(at: new), player.isReady,
                  player.source == session.source, let time = session.knownNs(chapter.start) else { return }
            player.seek(toNanoseconds: time)
        }
        .sheet(item: $session.bulk) { request in
            ChapterBulkSheet(session: session, request: request) { session.bulk = nil }
        }
        .sheet(item: $session.barsPreview) { preview in
            BlackBarsSheet(session: session, preview: preview)
        }
    }
}
