// The "Suggest Chapters..." sheet: the job and reply types, the settings, the model and the sheet itself (#294, D-264 to D-272).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What this file is for: the person asks the app to look through the whole file for good places to start chapters (scene
// changes, black pictures, silences, or a regular step) and gets a list to tick, rename and add. Nothing is added until the
// person presses Add, adding is ONE Undo step, Cancel changes nothing, and nothing reaches the file until the chapters are
// saved in the usual way (D-264, D-265).
//
// How it fits the project: the looking is done by the Python worker (`--chapter-analyse` reads the file once and keeps the
// signals; `--chapter-suggest` turns them into a list from the settings, and with `action` "add" puts chosen rows into a
// chapter document, "clear" empties the analysis cache), so the app and the worker cannot disagree. The reading of the
// worker's lines is in ChapterWorkerStream.swift, and the editor opens the sheet from ChapterEditor.swift.
// The app makes no network request here (D-272): everything runs on this Mac.

// SwiftUI draws the sheet and supplies ObservableObject; AppKit gives NSImage for the picture preview.
import SwiftUI

// MARK: - Job and reply types (plain values, no window needed)

/// `--chapter-analyse`: read the file once and keep what was found in the cache folder.
struct SuggestAnalyseJob: Encodable {
    // The media file.
    var source: String
    // The folder that holds stored analyses.
    var cache: String
    // The sound track to listen to (a stream number), or nil for the worker's own choice (left out of the JSON when nil).
    var soundTrack: Int?
}

/// What the stored analysis holds, as the worker's summary says.
struct SuggestSummary: Decodable, Equatable {
    // How many pictures were read.
    var pictures: Int?
    // Whether the file has pictures and readable sound.
    var hasPictures: Bool?
    var hasSound: Bool?
    // The file's length in nanoseconds.
    var duration: Int64?
    // How far the analysis got (only different from the length for a stopped run).
    var coveredUntilNs: Int64?
    // The sound track used and every sound track the file has (stream numbers).
    var soundTrack: Int?
    var soundTracks: [Int]?
}

/// The reply to `--chapter-analyse`.
struct SuggestAnalyseReply: Decodable, Equatable {
    // Names the stored analysis; `--chapter-suggest` is given it back.
    var key: String
    // True when the analysis was found in the cache and nothing was read.
    var cached: Bool?
    // True when the run was stopped early.
    var partial: Bool?
    // Plain sentences for the person.
    var notes: [String]?
    // What the analysis holds.
    var summary: SuggestSummary
}

/// The settings of one suggestion run. The names are the worker's (`DEFAULTS` in src/chapter_suggest.py) and the defaults
/// below are the same values (D-268); a number that is nil is left out of the job, so the worker uses its own default.
struct SuggestSettings: Codable, Equatable {
    // Which kinds of evidence to use: "scene", "black", "silence" (and "every" for a regular step).
    var sources: [String]
    // How easily a picture change counts as a scene change (0.01 to 1.0; higher finds fewer).
    var sensitivity: Double
    // The least time between two suggestions from pictures, and from sound, in seconds.
    var gapSceneSeconds: Double
    var gapSilenceSeconds: Double
    // How quiet (in dB) and how long (in seconds) a silence must be.
    var silenceDb: Double
    var silenceSeconds: Double
    // How long (in seconds) and how black (per cent) a run of black pictures must be.
    var blackSeconds: Double
    var blackPercent: Int
    // How many seconds before the sound restarts the chapter is placed.
    var leadInSeconds: Double
    // How different two pictures must be for a flash to be set aside (0 to 255).
    var flashDistance: Double
    // Optional: keep only about this many chapters, add one every this many minutes, or split into this many equal parts.
    var aboutCount: Int?
    var everyMinutes: Double?
    var everyParts: Int?
    // Show the weaker suggestions too.
    var showWeak: Bool
    // The name pattern ({n}, {nn} or {nnn} is the chapter number) and the language of the names.
    var pattern: String
    var language: String

    /// The safe defaults (D-268), the same as `DEFAULTS` in src/chapter_suggest.py.
    static let defaults = SuggestSettings(
        sources: ["scene", "black", "silence"], sensitivity: 0.40, gapSceneSeconds: 120, gapSilenceSeconds: 30,
        silenceDb: -50, silenceSeconds: 2.0, blackSeconds: 0.3, blackPercent: 98, leadInSeconds: 0.25, flashDistance: 10,
        aboutCount: nil, everyMinutes: nil, everyParts: nil, showWeak: false, pattern: "Chapter {n}", language: "und")

    /// A source switched on or off, keeping the worker's order.
    /// - Parameters:
    ///   - name: "scene", "black", "silence" or "every".
    ///   - on: whether it should be used.
    mutating func set(source name: String, on: Bool) {
        // Remove it, then put it back in the fixed order when it is wanted.
        let wanted = Set(sources).subtracting([name]).union(on ? [name] : [])
        // The worker's order, so two lists with the same members are equal.
        sources = ["scene", "black", "silence", "every"].filter { wanted.contains($0) }
    }
}

/// Where the person's settings are kept, as one JSON value in the app's settings (a bad value gives the defaults).
enum SuggestSettingsStore {
    // The settings key.
    static let key = "SuggestChaptersSettings"

    /// The saved settings, or the defaults when none are saved or the saved value cannot be read.
    /// - Parameter store: where the settings live (a test passes its own).
    static func load(from store: SettingsStore = UserDefaults.standard) -> SuggestSettings {
        // The stored bytes, if any, decoded; anything else means "defaults".
        guard let data = store.object(forKey: key) as? Data, let saved = try? JSONDecoder().decode(SuggestSettings.self, from: data) else { return .defaults }
        // The saved settings.
        return saved
    }

    /// Remember the settings.
    static func save(_ settings: SuggestSettings, to store: SettingsStore = UserDefaults.standard) {
        // Encoding plain values does not fail; if it did, the old value would stay.
        if let data = try? JSONEncoder().encode(settings) { store.set(data, forKey: key) }
    }

    /// Forget the saved settings, so the defaults apply again (Reset to Defaults).
    static func reset(in store: SettingsStore = UserDefaults.standard) { store.removeObject(forKey: key) }
}

/// `--chapter-suggest`: the list for the stored analysis and these settings.
struct SuggestJob: Encodable {
    // The cache folder and the analysis key.
    var cache: String
    var key: String
    // The settings to use.
    var settings: SuggestSettings
    // Start times (ns) of the chapters the target already has, so the worker can mark "already a chapter".
    var existing: [Int64]
}

/// One suggested chapter.
struct SuggestRow: Decodable, Equatable, Identifiable {
    // The chapter's start time in nanoseconds (an exact picture time, or an exact sample in a sound-only file).
    var ns: Int64
    // The name from the pattern; the sheet lets the person change it.
    var name: String
    // Why it was suggested, in plain words.
    var reasons: [String]
    // "low", "medium" or "high".
    var confidence: String
    // The worker's advice: ticked unless it is already a chapter or weak.
    var ticked: Bool
    // True when a chapter already starts there.
    var alreadyChapter: Bool
    // The picture number (counted from 0, as `--chapter-picture` counts), or nil in a sound-only file.
    var frame: Int?
    // The time is the identity: two suggestions never share one.
    var id: Int64 { ns }
}

/// The totals above the list.
struct SuggestCounts: Decodable, Equatable {
    var total: Int
    var high: Int
    var medium: Int
    var low: Int
    // Weaker suggestions not shown, and flashes set aside.
    var hiddenWeak: Int
    var flashes: Int
    var alreadyChapters: Int
}

/// The reply to `--chapter-suggest`.
struct SuggestReply: Decodable, Equatable {
    var rows: [SuggestRow]
    var counts: SuggestCounts
    // Plain sentences to show under the list (limits reached, a source that was not available, a stopped analysis).
    var notes: [String]
    // True when the analysis was stopped early, so the list covers only part of the file.
    var partial: Bool
}

/// One chosen row sent to the add action.
struct SuggestAddRow: Encodable, Equatable {
    var ns: Int64
    var name: String
}

/// `--chapter-suggest` with `action` "add": put the chosen rows into a document.
struct SuggestAddJob: Encodable {
    // Always "add".
    var action = "add"
    // The checked chapter list.
    var document: ChapterDocument
    // The chapter set the rows go into.
    var edition: Int
    var rows: [SuggestAddRow]
    // "keep" or "replace".
    var mode: String
    // The language of the names.
    var language: String
    // The chapter the rows go inside as sub-chapters (positions from the top), empty for the set itself.
    var parentPath: [Int]
    // Where the last new chapter ends (the file's length).
    var endNs: Int64?
}

/// The reply to the add action.
struct SuggestAddReply: Decodable {
    // The list with the chapters added.
    var document: ChapterDocument
    // How many chapters Replace removed, and how many existing chapter ends were moved to the next new chapter's start.
    var replaced: Int
    var endsMoved: Int?
}

/// `--chapter-suggest` with `action` "clear": empty the analysis cache.
struct SuggestClearJob: Encodable {
    var action = "clear"
    var cache: String
}

/// The reply to the clear action.
struct SuggestClearReply: Decodable { var removed: Int }

// MARK: - Where the chosen chapters go, and the rules about it (no window needed)

/// The place the chosen chapters are added to (D-266).
enum SuggestTarget: Equatable {
    // A plain chapter set, by position (the default is the selected one).
    case set(Int)
    // A new empty set, added at the end of the list.
    case newSet
    // Inside a chapter, as sub-chapters (the path names the chapter).
    case inside(ChapterPath)
}

/// The rules of the sheet that need no window, so tests can run them.
enum SuggestRules {
    /// The worker's sentence for an ordered set (`ORDERED_REFUSAL` in src/chapter_suggest.py).
    static let orderedRefusal = "An ordered set plays parts in a set order, so detected points do not fit it. Add them to a plain set, then use Generate Edition from Chapter Filter."
    /// The D-269 sentence for an output that keeps only one chapter list or no nesting.
    static let oneListSentence = "This kind of file keeps only one chapter list, so a new set or sub-chapters would be left out when you save. Add the chapters to the main list instead."
    // File formats that keep one chapter list and no nesting (the worker's MP4 family).
    static let oneListFormats: Set<String> = ["mp4", "m4a", "m4v", "mov"]

    /// Why a target cannot be used, or nil when it can.
    /// - Parameters:
    ///   - target: where the chapters would go.
    ///   - document: the chapter list.
    ///   - format: the output format name the editor will save as.
    static func refusal(_ target: SuggestTarget, in document: ChapterDocument, format: String) -> String? {
        // The set the target is in, or nil for a new set.
        let number: Int?
        switch target {
        case .set(let index): number = index
        case .inside(let path): number = path.edition
        case .newSet: number = nil
        }
        // A new set or sub-chapters are left out of a one-list output (D-269).
        if oneListFormats.contains(format.lowercased()), number == nil { return oneListSentence }
        if oneListFormats.contains(format.lowercased()), case .inside = target { return oneListSentence }
        // A missing set cannot take them.
        guard let number else { return nil }
        guard document.editions.indices.contains(number) else { return "That chapter set does not exist." }
        // An ordered set (D-234, D-238) and a linked read-only set (D-119) are never targets (D-266).
        if document.editions[number].ordered { return orderedRefusal }
        if document.editions[number].readOnly { return document.editions[number].readOnlyReason ?? "That chapter set is read-only." }
        // Sub-chapters need the chapter to exist.
        if case .inside(let path) = target {
            if document.chapter(at: path) == nil { return "That chapter does not exist." }
            // The nesting limit.
            if path.depth >= ChapterDocument.deepest { return "Chapters cannot be nested any deeper." }
        }
        // Nothing stops it.
        return nil
    }

    /// The chapters the target already has (the list the new ones join).
    static func list(_ target: SuggestTarget, in document: ChapterDocument) -> [Chapter] {
        switch target {
        case .set(let index): return document.editions.indices.contains(index) ? document.editions[index].chapters : []
        case .inside(let path): return document.chapter(at: path)?.children ?? []
        case .newSet: return []
        }
    }

    /// How many existing chapters Replace would remove.
    static func removedByReplace(_ target: SuggestTarget, in document: ChapterDocument) -> Int { list(target, in: document).count }

    /// How many existing chapter ends move to the start of a new chapter when Add keeps the chapters already there: an
    /// existing chapter with an explicit end that would run past the start of the new chapter right after it (the check's
    /// own fix `end-at-next-start`). No other chapter is touched. The worker does the same arithmetic when it adds.
    /// - Parameters:
    ///   - existing: the chapters already in the list.
    ///   - newStarts: the start times (ns) of the chapters to add.
    static func endsThatMove(existing: [Chapter], newStarts: [Int64]) -> Int {
        // Start times of the existing chapters, when known.
        let existingStarts = existing.compactMap { $0.start.knownNanoseconds }
        // Count the existing chapters whose end passes the next new start that comes before the next existing start.
        var moved = 0
        for chapter in existing {
            guard let start = chapter.start.knownNanoseconds, let end = chapter.end?.knownNanoseconds else { continue }
            // The first new chapter that starts after this one starts.
            guard let next = newStarts.filter({ $0 > start }).min() else { continue }
            // The first existing chapter that starts after this one starts (ties go to the existing chapter).
            let following = existingStarts.filter { $0 > start }.min()
            // It moves only when the new chapter comes first and the end runs past it.
            if end > next, following == nil || next < following! { moved += 1 }
        }
        return moved
    }

    /// The sentence the sheet shows before Add when ends will move, or nil when none do.
    static func endsSentence(_ count: Int) -> String? {
        // Nothing to say for zero.
        guard count > 0 else { return nil }
        // The owner's wording: plain and exact.
        return count == 1 ? "1 existing chapter end moves to the start of the next chapter."
                          : "\(count) existing chapter ends move to the start of the next chapter."
    }

    /// The Undo step's name (D-265).
    static func undoName(_ count: Int) -> String { count == 1 ? "Add 1 Suggested Chapter" : "Add \(count) Suggested Chapters" }

    /// The line numbers of the helper's lines, read into the bar and the words (the worker prints `MEEDYA_PROGRESS=0.250` and `MEEDYA_STEP=text`).
    /// - Returns: the fraction from 0 to 1 (nil when the line is missing or not a number) and the step text.
    static func progress(_ progress: String?, step: String?) -> (fraction: Double?, step: String?) {
        // The number after the equals sign, kept inside 0...1.
        let fraction = progress.flatMap { Double($0.dropFirst("MEEDYA_PROGRESS=".count)) }.map { min(max($0, 0), 1) }
        // The words after the equals sign.
        let words = step.map { String($0.dropFirst("MEEDYA_STEP=".count)) }
        return (fraction, words)
    }
}

// MARK: - Adding to the list

/// What adding the suggested chapters does to the list.
extension ChapterSession {
    /// Replace the list by the one the worker built, as ONE undo step (D-265), and optionally select where they went.
    /// - Parameters:
    ///   - edited: the whole list after the add (the worker's answer).
    ///   - count: how many chapters were added, for the Undo menu's wording.
    ///   - select: the row to select afterwards, or nil to leave the selection alone.
    func addSuggestedChapters(_ edited: ChapterDocument, count: Int, select: ChapterPath? = nil) {
        // One call to `change`, so Undo removes every added chapter at once and Redo brings them back.
        if let select {
            change(SuggestRules.undoName(count), select: .some(select)) { $0 = edited }
        } else {
            change(SuggestRules.undoName(count)) { $0 = edited }
        }
    }
}

// MARK: - The model

/// The state of the sheet: the analysis, the settings, the list, the ticks and names, and the logic that asks the worker for a
/// new list a moment after a setting changes. `@MainActor` keeps everything on the main thread, which SwiftUI needs.
/// Side effects: starts the Python helper, holds the Mac awake while it analyses (D-148), stops it on Stop, Cancel or close,
/// and makes a sheet-only folder for the picture preview that is deleted when the sheet closes.
@MainActor
final class SuggestChaptersModel: ObservableObject {
    /// Where the sheet is in its work.
    enum Phase: Equatable {
        // Reading the file.
        case analysing
        // The list can be used.
        case ready
        // Nothing usable: the plain reason.
        case failed(String)
    }

    // The editor tab the chapters will be added to.
    let session: ChapterSession
    // The pause before a changed setting asks for a new list (milliseconds).
    nonisolated static let pause: UInt64 = 300

    // Where the work is, and how far it has got.
    @Published private(set) var phase = Phase.analysing
    @Published private(set) var progress = 0.0
    @Published private(set) var step = ""
    // What the stored analysis holds, and the latest list.
    @Published private(set) var analysis: SuggestAnalyseReply?
    @Published private(set) var reply: SuggestReply?
    // True while a list is being asked for.
    @Published private(set) var working = false
    // The settings; a change is remembered and asks for a new list.
    @Published var settings: SuggestSettings {
        didSet { if settings != oldValue { SuggestSettingsStore.save(settings); refresh() } }
    }
    // The sound track to listen to (changing it analyses again), when the file has more than one.
    @Published var soundTrack: Int?
    // Where the chapters go, and whether the chapters already there are replaced (the default keeps them, D-266).
    @Published var target: SuggestTarget { didSet { if target != oldValue { refresh(after: 0) } } }
    @Published var replaces = false
    // The rows that are ticked, and the names the person typed (kept for a row whose time does not change).
    @Published var ticked = Set<Int64>()
    @Published var names: [Int64: String] = [:]
    // The row whose picture is shown, and the picture.
    @Published var selected: Int64? { didSet { if selected != oldValue { loadPreview() } } }
    @Published private(set) var preview: NSImage?
    // A plain message for the person (a failed list or picture).
    @Published private(set) var message = ""

    // The checked chapter list the sheet works from; it cannot change while the sheet is open.
    private(set) var base: ChapterDocument?
    // The waiting task, the request number, the awake hold and the sheet-only picture folder.
    private var waiting: Task<Void, Never>?
    private var generation = 0
    private var awake: AwakeKeeper.Hold?
    private var previewTask: Task<Void, Never>?
    let previewFolder: URL

    /// Start from the selected row, with the person's remembered settings.
    /// - Parameters:
    ///   - session: the editor tab.
    ///   - selection: the row selected when the sheet was asked for.
    init(session: ChapterSession, selection: ChapterPath?) {
        self.session = session
        // The remembered settings, with the names in the language the editor already uses.
        var remembered = SuggestSettingsStore.load()
        remembered.language = session.mainLanguage
        settings = remembered
        // The set of the selected row, else the default set, else the first.
        let editions = session.document.editions
        target = .set(selection.map { min($0.edition, max(editions.count - 1, 0)) } ?? editions.firstIndex(where: { $0.isDefault }) ?? 0)
        // A folder only this sheet uses, deleted on close; the preview never attaches a picture to a chapter.
        previewFolder = FileManager.default.temporaryDirectory.appendingPathComponent("SuggestPreview-\(UUID().uuidString)", isDirectory: true)
    }

    /// The folder analyses are kept in: Caches/MeedyaMuxer/ChapterAnalysis (the system may clear it; it is rebuilt from the file).
    static var cacheFolder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("MeedyaMuxer/ChapterAnalysis", isDirectory: true)
    }

    // MARK: Analysing

    /// Check the list once, then read the file. Pressing Analyse Again calls this again.
    func start() async {
        // The same first step the other sheets take: a checked list with exact times.
        phase = .analysing
        progress = 0
        step = ""
        message = ""
        guard let checked = await session.check() else { phase = .failed("The list could not be checked first."); return }
        base = checked.document
        // Keep the Mac awake while the file is read (D-148); the hold is released when the analysis ends.
        awake = AwakeKeeper.shared.hold("looking for chapter points")
        defer { awake = nil }
        do {
            try? FileManager.default.createDirectory(at: Self.cacheFolder, withIntermediateDirectories: true)
            let job = SuggestAnalyseJob(source: session.source.path, cache: Self.cacheFolder.path, soundTrack: soundTrack)
            let text = String(decoding: try JSONEncoder().encode(job), as: UTF8.self)
            // The helper's lines reach `absorb` on the main thread, a few times a second.
            let data = try await ChapterWorker.stream(script: session.script, mode: "--chapter-analyse", argument: text, owner: self) { [weak self] batch in
                let read = SuggestRules.progress(batch.progress, step: batch.step)
                Task { @MainActor in self?.absorb(fraction: read.fraction, step: read.step) }
            }
            let answer = try JSONDecoder().decode(SuggestAnalyseReply.self, from: data)
            analysis = answer
            // A track the file does not have falls back to the worker's choice.
            if soundTrack == nil { soundTrack = answer.summary.soundTrack }
            phase = .ready
            refresh(after: 0)
        } catch {
            // A Stop with nothing read, or a failure: the plain reason, and Analyse Again is offered.
            phase = .failed(error.localizedDescription)
        }
    }

    // Show the newest progress and step.
    private func absorb(fraction: Double?, step words: String?) {
        if let fraction { progress = fraction }
        if let words, !words.isEmpty { step = words }
    }

    /// Stop reading the file; the worker keeps what it read as a partial list.
    func stopAnalysis() { ChapterWorker.stop(owner: self) }

    // MARK: Asking for the list

    /// The start times of the chapters the target already has.
    private var existing: [Int64] {
        guard let base else { return [] }
        return SuggestRules.list(target, in: base).compactMap { $0.start.knownNanoseconds }
    }

    /// Ask for a new list after the pause; a newer request replaces an older one, and an older answer is dropped.
    func refresh(after milliseconds: UInt64 = SuggestChaptersModel.pause) {
        // Only when there is an analysis to work from.
        guard phase == .ready, let key = analysis?.key else { return }
        waiting?.cancel()
        // Stop a list still being worked out for the old settings.
        ChapterWorker.stop(owner: self)
        generation += 1
        let mine = generation
        waiting = Task { [weak self] in
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            await self.ask(key: key, generation: mine)
        }
    }

    private func ask(key: String, generation mine: Int) async {
        working = true
        var sent = settings
        sent.language = session.mainLanguage
        let job = SuggestJob(cache: Self.cacheFolder.path, key: key, settings: sent, existing: existing)
        do {
            let answer = try await ChapterWorker.call(SuggestReply.self, script: session.script, mode: "--chapter-suggest", job: job, owner: self)
            // An answer for settings that have since changed is dropped.
            guard mine == generation else { return }
            adopt(answer)
            message = ""
        } catch {
            guard mine == generation else { return }
            reply = nil
            message = error.localizedDescription
        }
        if mine == generation { working = false }
    }

    /// Take a new list: rows whose time did not change keep their tick and the name the person typed.
    private func adopt(_ answer: SuggestReply) {
        let before = Dictionary(uniqueKeysWithValues: (reply?.rows ?? []).map { ($0.ns, $0) })
        var tick = Set<Int64>()
        var kept: [Int64: String] = [:]
        for row in answer.rows {
            // A row seen before keeps what the person did; a new row follows the worker's advice.
            if before[row.ns] != nil { if ticked.contains(row.ns) { tick.insert(row.ns) } } else if row.ticked { tick.insert(row.ns) }
            if let typed = names[row.ns], before[row.ns] != nil { kept[row.ns] = typed }
        }
        ticked = tick
        names = kept
        reply = answer
        // A selection that is no longer in the list is dropped.
        if let selected, !answer.rows.contains(where: { $0.ns == selected }) { self.selected = nil }
    }

    // MARK: Ticks and names

    /// The name shown for a row: the typed one, else the worker's.
    func name(of row: SuggestRow) -> String { names[row.ns] ?? row.name }

    /// The rows that are ticked, in time order.
    var chosen: [SuggestRow] { (reply?.rows ?? []).filter { ticked.contains($0.ns) } }

    /// Tick every row, or none.
    func selectAll(_ on: Bool) { ticked = on ? Set((reply?.rows ?? []).map { $0.ns }) : [] }

    // MARK: What Add would do

    /// Why the target cannot be used, or nil.
    var refusal: String? {
        guard let base else { return nil }
        return SuggestRules.refusal(target, in: base, format: session.output)
    }

    /// How many chapters Replace would remove (shown when Replace is chosen).
    var removedCount: Int { base.map { SuggestRules.removedByReplace(target, in: $0) } ?? 0 }

    /// How many existing chapter ends would move, for the sentence before Add (none when Replace removes them).
    var endsMoving: Int {
        guard let base, !replaces else { return 0 }
        return SuggestRules.endsThatMove(existing: SuggestRules.list(target, in: base), newStarts: chosen.map { $0.ns })
    }

    /// True when Add can be pressed: a current list, something ticked, a usable target, and no work going on.
    var canAdd: Bool { phase == .ready && !working && !chosen.isEmpty && refusal == nil && base != nil && !session.locked }

    /// Add the ticked rows to the list as one Undo step, then stop the worker. Returns true when it worked.
    func add() async -> Bool {
        guard canAdd, var document = base else { return false }
        // Where the rows go.
        var edition = 0
        var parent: [Int] = []
        var select: ChapterPath?
        switch target {
        case .set(let index): edition = index
        case .newSet:
            // The app appends an empty plain set to its copy and sends the copy.
            let path = document.addEdition(at: document.editions.count)
            edition = path.edition
            select = path
        case .inside(let path): edition = path.edition; parent = path.chapter
        }
        let rows = chosen.map { SuggestAddRow(ns: $0.ns, name: name(of: $0)) }
        let job = SuggestAddJob(document: document, edition: edition, rows: rows, mode: replaces ? "replace" : "keep",
                                language: session.mainLanguage, parentPath: parent, endNs: session.info?.duration)
        do {
            let done = try await ChapterWorker.call(SuggestAddReply.self, script: session.script, mode: "--chapter-suggest", job: job, owner: self)
            session.addSuggestedChapters(done.document, count: rows.count, select: select)
            return true
        } catch {
            message = error.localizedDescription
            return false
        }
    }

    // MARK: Picture preview

    /// Show the exact picture of the selected row (`--chapter-picture`, stored only in the sheet's own folder).
    private func loadPreview() {
        previewTask?.cancel()
        preview = nil
        guard let selected, session.hasVideo, let row = reply?.rows.first(where: { $0.ns == selected }), let frame = row.frame else { return }
        previewTask = Task { [weak self] in
            guard let self else { return }
            try? FileManager.default.createDirectory(at: self.previewFolder, withIntermediateDirectories: true)
            let job = ChapterPictureJob(path: self.session.source.path, frame: frame, image: nil, pictureFolder: self.previewFolder.path, hasVideo: true)
            let done = try? await ChapterWorker.call(ChapterPictureReply.self, script: self.session.script, mode: "--chapter-picture", job: job, owner: self)
            // Only the newest selection shows its picture.
            guard !Task.isCancelled, let done, self.selected == selected else { return }
            self.preview = NSImage(contentsOf: self.previewFolder.appendingPathComponent("\(done.picture.sha256).jpg"))
        }
    }

    // MARK: Stopping and closing

    /// Stop everything this sheet started and delete its picture folder (Cancel, Escape, Add and closing all end here).
    func stop() {
        waiting?.cancel()
        previewTask?.cancel()
        generation += 1
        ChapterWorker.stop(owner: self)
        try? FileManager.default.removeItem(at: previewFolder)
    }
}
