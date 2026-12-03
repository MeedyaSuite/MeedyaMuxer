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

    private final class Collected: @unchecked Sendable { var data = Data() }

    /// The reply JSON of one command. `argument` is a file path (`--read-chapters`) or a JSON job.
    static func reply(script: URL, mode: String, argument: String) async throws -> Data {
        guard argument.utf8.count < 900_000 else {
            throw Failure(message: "There are too many chapters to send to the helper in one go.")
        }
        return try await Task.detached(priority: .userInitiated) {
            let worker = Process()
            let output = Pipe(), problems = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, mode, argument]
            var environment = ProcessInfo.processInfo.environment
            let info = Bundle.main.infoDictionary ?? [:]
            environment["MEEDYA_APP_VERSION"] = "v" + (info["CFBundleShortVersionString"] as? String ?? "unknown")
            worker.environment = environment
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            worker.standardOutput = output
            worker.standardError = problems
            do { try worker.run() } catch { throw Failure(message: "The chapter helper could not be started.") }
            try? output.fileHandleForWriting.close()
            try? problems.fileHandleForWriting.close()
            let errors = Collected()
            let group = DispatchGroup()
            group.enter()
            DispatchQueue.global().async {
                errors.data = problems.fileHandleForReading.readDataToEndOfFile()
                group.leave()
            }
            let printed = output.fileHandleForReading.readDataToEndOfFile()
            group.wait()
            worker.waitUntilExit()
            let lines = String(decoding: printed, as: UTF8.self).split(separator: "\n")
            if worker.terminationStatus == 0, let line = lines.last(where: { $0.hasPrefix(prefix) }) {
                return Data(line.dropFirst(prefix.count).utf8)
            }
            let complaints = String(decoding: errors.data, as: UTF8.self).split(separator: "\n").map(String.init)
            if let line = complaints.last(where: { $0.hasPrefix("Chapters: ") }) {
                throw Failure(message: String(line.dropFirst("Chapters: ".count)))
            }
            if let line = lines.last(where: { $0.hasPrefix("Stopped at your request") }) { throw Failure(message: String(line)) }
            throw Failure(message: complaints.last { !$0.isEmpty } ?? "The chapter helper stopped without an answer.")
        }.value
    }

    /// Run a command with a JSON job and read the reply as `Reply`.
    static func call<Job: Encodable, Reply: Decodable>(_ type: Reply.Type, script: URL, mode: String, job: Job) async throws -> Reply {
        let data = try JSONEncoder().encode(job)
        let answer = try await reply(script: script, mode: mode, argument: String(decoding: data, as: UTF8.self))
        do { return try JSONDecoder().decode(Reply.self, from: answer) } catch {
            throw Failure(message: "The helper's answer could not be read.")
        }
    }

    /// `--read-chapters PATH`.
    static func read(script: URL, path: String) async throws -> ChapterReadReply {
        let answer = try await reply(script: script, mode: "--read-chapters", argument: path)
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

private struct ChapterModifyReply: Decodable { var document: ChapterDocument }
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

    static func isValid(_ tag: String) -> Bool {
        let lower = tag.lowercased()
        return common.contains { $0.code == lower } || listed.contains(lower)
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
    case saved(URL)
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
    @Published private(set) var busy = false
    @Published private(set) var loaded = false
    @Published var bulk: ChapterBulkRequest?

    var undoManager: UndoManager?
    /// Turns a picture number into nanoseconds from the player's table, when it has one for this file.
    var timeResolver: (ChapterTime) -> Int64? = { $0.knownNanoseconds }

    private var checkTask: Task<Void, Never>?
    private var lastGroup: (key: String, time: Date)?

    init(source: URL, purpose: ChapterPurpose, script: URL, starting: ChapterDocument? = nil) {
        self.source = source
        self.purpose = purpose
        self.script = script
        self.starting = starting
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

    func load() async {
        busy = true
        defer { busy = false }
        do {
            let reply = try await ChapterWorker.read(script: script, path: source.path)
            info = reply.info
            fileDocument = reply.document
            document = starting ?? reply.document
            problems = reply.problems
            losses = reply.losses
            notes = reply.info.notes
            selection = document.editions.isEmpty ? nil : ChapterPath(edition: 0)
            loaded = true
            message = ""
            if starting != nil || purpose != .replaceFile { scheduleCheck(after: 0) }
        } catch {
            loaded = false
            message = error.localizedDescription
            messageIsError = true
        }
    }

    func revert() {
        guard dirty else { return }
        set(fileDocument, name: "Revert to File")
    }

    // MARK: Changing (every change is one undo step)

    /// Make a change. `group` joins quick changes of one field (typing a name) into one undo step.
    func change(_ name: String, group: String? = nil, select: ChapterPath?? = nil, _ body: (inout ChapterDocument) -> Void) {
        var copy = document
        body(&copy)
        guard copy != document else { return }
        set(copy, name: name, group: group)
        if let select { selection = select }
    }

    private func set(_ new: ChapterDocument, name: String, group: String? = nil) {
        let old = document
        let during = undoManager?.isUndoing == true || undoManager?.isRedoing == true
        let joined = !during && group != nil && lastGroup?.key == group && Date().timeIntervalSince(lastGroup!.time) < 2
        document = new
        if during { lastGroup = nil } else { lastGroup = group.map { ($0, Date()) } }
        if !joined {
            undoManager?.registerUndo(withTarget: self) { target in target.set(old, name: name) }
            undoManager?.setActionName(name)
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
            _ = await self?.check()
        }
    }

    /// Ask the worker to check the list now. Turns picture numbers and milliseconds into the exact times the worker will
    /// write, and shows those. Returns the checked list, or nil when the helper could not be reached.
    @discardableResult
    func check() async -> ChapterCheckReply? {
        guard info != nil else { return nil }
        let sent = document
        let job = ChapterCheckJob(source: source.path, document: sent, output: output, checkFrames: hasVideo)
        do {
            let reply: ChapterCheckReply = try await ChapterWorker.call(ChapterCheckReply.self, script: script,
                                                                       mode: "--check-chapters", job: job)
            if sent == document {
                problems = reply.problems
                losses = reply.losses
                notes = reply.notes
                if let exact = document.takingTimes(from: reply.document), exact != document {
                    document = exact
                    if sent == fileDocument || fileDocumentTimesMatch(exact) { fileDocument = exact }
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

    /// True when the file's own list differs from `exact` only in how its times were first written.
    private func fileDocumentTimesMatch(_ exact: ChapterDocument) -> Bool { false }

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
                                                                        mode: "--modify-chapters", job: request)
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
                                                                         mode: "--import-chapters", job: job)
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
            let reply = try await ChapterWorker.read(script: script, path: url.path)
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
                                                                    mode: "--export-chapters", job: job)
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
        return reply
    }

    /// Replace the file with a copy that has these chapters, after the person agrees.
    func save() async -> Bool {
        guard purpose == .replaceFile, let info, let reply = await approve(goOnTitle: "Continue") else { return false }
        let alert = NSAlert()
        alert.messageText = "Replace the original file?"
        alert.informativeText = "The chapters are saved in a copy of \(source.lastPathComponent), which is checked and then takes its place. "
            + "The original moves to the system Trash. The sound and pictures are not changed."
        alert.alertStyle = .warning
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Replace Original").hasDestructiveAction = true
        guard alert.runModal() == .alertSecondButtonReturn else { return false }
        busy = true
        message = "Saving the chapters in a checked copy…"
        messageIsError = false
        defer { busy = false }
        do {
            let job = ChapterSaveJob(source: source.path, document: reply.document, revision: info.revision, replaceOriginal: true)
            let saved: ChapterSaveReply = try await ChapterWorker.call(ChapterSaveReply.self, script: script,
                                                                       mode: "--save-chapters", job: job)
            _ = saved
            undoManager?.removeAllActions(withTarget: self)
            await load()
            message = "Saved. The previous file is in the Trash."
            messageIsError = false
            return true
        } catch {
            message = "Not saved: \(error.localizedDescription) The file is unchanged."
            messageIsError = true
            return false
        }
    }
}
