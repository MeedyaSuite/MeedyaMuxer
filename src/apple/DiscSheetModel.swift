// The state of the "Save from a Disc" sheet: what was opened, the versions and angles ticked, the person's own path of scenes,
// the pictures, the folder and format, and the jobs it hands to the queue (D-469, D-475, D-476, D-483).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: DiscSheet.swift and DiscScenePicker.swift draw this state; DiscEngine.swift asks the helper (it mounts an image itself
// and lets it go before it exits, so this model never mounts or holds a disc); DiscModel.swift holds the pure rules and the job
// arguments. Nothing here saves a file: the sheet only adds ordinary queue jobs through `host.add`, and a queued job stores the
// image's own path or the disc's volume name, never the path of a mount.

// SwiftUI supplies ObservableObject; AppKit (through SwiftUI) supplies NSOpenPanel; UniformTypeIdentifiers names the ISO file type.
import SwiftUI
import UniformTypeIdentifiers

// MARK: - A row of the person's own path

/// One row of "Your path": which disc scene, at which angle, and whether it is used.
struct PathRow: Identifiable, Equatable {
    // A fresh identity for each row, so the same scene can be used more than once.
    var id = UUID()
    // The disc scene's id.
    var sceneId: String
    // The angle, from 1.
    var angle: Int
    // False when the row is kept in the list but left out of the saved file.
    var ticked: Bool
}

// Lets the disc-order rule sort path rows.
extension PathRow: DiscSceneRow {}

// MARK: - The model

/// The state of the sheet. `@MainActor` keeps everything on the main thread, which SwiftUI needs.
/// Side effects: runs the helper's disc commands (listing, checking, pictures), makes a sheet-only folder for the pictures that is
/// removed when the sheet closes, remembers the format and folder, and adds jobs to the queue through the host. Never mounts anything.
@MainActor
final class DiscSheetModel: ObservableObject {
    /// Where the sheet is.
    enum Phase: Equatable {
        // Choose a disc, a disc image or a disc folder.
        case choosing
        // The helper is reading the disc.
        case listing
        // The disc cannot be offered: the plain sentence.
        case refused(String)
        // The list of versions and angles.
        case ready
        // The scene list for one version.
        case scenes
        // The helper is checking the person's path before it is queued.
        case checking
    }

    // The keys of the remembered values.
    private enum Keys {
        static let format = "discFormat"
        static let beside = "discSaveBeside"
        static let folder = "discFolder"
    }

    /// The most scenes asked for in one call for pictures.
    private static let pictureChunk = 50
    /// How long the final check of a path may take before it is stopped (20 seconds).
    private static let checkWaitNanoseconds: UInt64 = 20_000_000_000
    /// A flag the waiting timer sets and the check reads (a class, so both can hold it).
    private final class TimeoutFlag { var fired = false }

    // What opened the sheet, the helper script and the main window's side of the queue.
    let opening: DiscOpening
    let script: URL
    let host: DiscQueueHost
    /// Closes the sheet; the sheet sets it.
    var close: () -> Void = {}

    // Where the sheet is, what was opened and what the helper listed.
    @Published private(set) var phase: Phase
    @Published private(set) var spec: DiscSourceSpec?
    @Published private(set) var listing: DiscListing?
    @Published private(set) var rows: [DiscVersionRow] = []
    /// Version id to the angles ticked (an empty or missing entry means the row is not ticked).
    @Published var ticks: [String: Set<Int>] = [:]
    /// "mkv", "mp4" or "mov"; remembered.
    @Published var format: String { didSet { UserDefaults.standard.set(format, forKey: Keys.format) } }
    /// The person's own choice of what DVD picture subtitles become in an MP4 ("both", "text" or "keep"; D-547). Nil follows Settings (D-518).
    /// It belongs to this sheet's jobs only and is not remembered.
    @Published var dvdSubtitles: String? = nil
    /// The choice the next jobs carry: this sheet's own, else Settings, else both (D-518).
    var effectiveDVDSubtitles: String { DVDSubtitleChoice.resolved(own: dvdSubtitles) }
    /// True for "beside the disc image or folder"; remembered.
    @Published var saveBeside: Bool { didSet { UserDefaults.standard.set(saveBeside, forKey: Keys.beside) } }
    /// The folder the person chose; remembered while it still exists.
    @Published var chosenFolder: URL? { didSet { UserDefaults.standard.set(chosenFolder?.path, forKey: Keys.folder) } }
    /// A refusal from the queue or a message from the chooser.
    @Published private(set) var message = ""
    /// The discs that are in drives now.
    @Published private(set) var discsInDrives: [(name: String, kind: String)] = []

    // The scene view.
    /// The person's own path.
    @Published var path: [PathRow] = []
    /// True for "a chapter at every scene"; starts off every time.
    @Published var everyScene = false { didSet { if everyScene != oldValue { scheduleCheck() } } }
    /// What the helper said about the path as it is now.
    @Published private(set) var engineCheck: DiscPathCheck?
    /// A sentence when the helper could not check the path.
    @Published private(set) var checkFailure: String?
    /// Picture files, keyed "<scene id>|<angle>".
    @Published private(set) var pictures: [String: URL] = [:]
    /// Why a picture is missing, keyed the same way.
    @Published private(set) var pictureErrors: [String: String] = [:]
    /// Non-nil while the "joins the disc does not play one after the other" question is shown.
    @Published var pendingNotes: [String]?
    /// The version the scene view is for.
    @Published private(set) var sceneVersionId: String?

    // Three owners, so a stop can end one kind of helper run without the others, and all three when the sheet closes.
    private let listOwner = NSObject()
    private let checkOwner = NSObject()
    private let pictureOwner = NSObject()
    // True once the sheet is closing: every later answer is ignored.
    private var closed = false
    // Counts changes to the path, so an old check's answer is ignored.
    private var generation = 0
    // The waiting check, and the picture work.
    private var checkTask: Task<Void, Never>?
    private var pictureTask: Task<Void, Never>?
    private var pictureQueue: [[DiscScenePick]] = []
    private var pictureRequested = Set<String>()
    // The sheet's own picture folder, made on first use.
    private var pictureFolder: URL?
    // The check that is waiting for the person's answer to the notes question.
    private var pendingCheck: DiscPathCheck?
    // Every scene of the disc by id.
    private var sceneIndex: [String: DiscScene] = [:]

    /// Create the model; nothing runs until `start()`.
    /// - Parameters:
    ///   - opening: what opened the sheet (a URL, or nil to start at the chooser).
    ///   - script: the helper script inside the app.
    ///   - host: the main window's side of the queue.
    init(opening: DiscOpening, script: URL, host: DiscQueueHost) {
        self.opening = opening
        self.script = script
        self.host = host
        phase = opening.url == nil ? .choosing : .listing
        let defaults = UserDefaults.standard
        let savedFormat = defaults.string(forKey: Keys.format) ?? "mkv"
        format = ["mkv", "mp4", "mov"].contains(savedFormat) ? savedFormat : "mkv"
        saveBeside = (defaults.object(forKey: Keys.beside) as? Bool) ?? true
        // A remembered folder is used only while it is still there.
        var isFolder: ObjCBool = false
        if let saved = defaults.string(forKey: Keys.folder), FileManager.default.fileExists(atPath: saved, isDirectory: &isFolder), isFolder.boolValue {
            chosenFolder = URL(fileURLWithPath: saved, isDirectory: true)
        }
    }

    // MARK: Opening a disc

    /// Called when the sheet appears: shows the discs in drives, and starts reading when the sheet was opened with something.
    func start() async {
        refreshDrives()
        if let url = opening.url { await choose(url: url) }
    }

    /// Look at the discs that are in drives now.
    func refreshDrives() { discsInDrives = DiscRules.mountedDiscs() }

    /// Read what the person chose, and list it when it is a disc image or a disc folder.
    /// - Parameter url: the file or folder.
    func choose(url: URL) async {
        guard let found = DiscRules.classify(url: url) else {
            message = "That is not a disc image or a disc folder."
            phase = .choosing
            return
        }
        await load(found)
    }

    /// Read a disc that is in a drive.
    /// - Parameter name: the volume's name.
    func openMounted(name: String) async { await load(.volume(name)) }

    /// Ask the helper to list the disc and move to the list or to the refusal.
    private func load(_ found: DiscSourceSpec) async {
        message = ""
        spec = found
        phase = .listing
        let result: DiscListing
        do { result = try await DiscEngine.list(script: script, spec: found, owner: listOwner) }
        catch {
            // A stop (Cancel or closing) ends here without a word.
            guard !closed else { return }
            phase = .refused((error as? DiscFailure)?.message ?? DiscTexts.unreadable)
            return
        }
        guard !closed else { return }
        if let reason = DiscRules.refusal(result) { phase = .refused(reason); return }
        listing = result
        rows = DiscRules.versionRows(result)
        ticks = DiscRules.defaultTicks(rows)
        sceneIndex = [:]
        for group in result.scenePool.groups { for scene in group.scenes where sceneIndex[scene.id] == nil { sceneIndex[scene.id] = scene } }
        phase = .ready
    }

    /// Show the chooser again (from "Choose Another Disc…").
    func chooseAnother() {
        message = ""
        listing = nil
        rows = []
        ticks = [:]
        spec = nil
        refreshDrives()
        phase = .choosing
    }

    /// Show the open panel for a disc image or a disc folder and read what was chosen.
    func chooseDiscFromPanel() async {
        let panel = NSOpenPanel()
        panel.message = "Choose a disc image (ISO) or a disc folder."
        panel.prompt = "Choose"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        if let iso = UTType(filenameExtension: "iso") { panel.allowedContentTypes = [iso] }
        guard panel.runModal() == .OK, let url = panel.url else { return }
        await choose(url: url)
    }

    // MARK: Where and how files are saved

    /// The folder files would be saved in: beside the disc when asked and possible, otherwise the one the person chose.
    var folder: URL? {
        if saveBeside, let beside = listing?.defaultFolder { return URL(fileURLWithPath: beside, isDirectory: true) }
        return chosenFolder
    }

    /// True when "beside the disc" can be offered (not for a disc in a drive).
    var canSaveBeside: Bool { listing?.defaultFolder != nil }

    /// What is wrong with the folder, or nil.
    var folderProblem: String? {
        guard let spec else { return nil }
        return DiscRules.folderProblem(folder: folder, spec: spec,
                                       writable: { FileManager.default.isWritableFile(atPath: $0) },
                                       exists: { var isFolder: ObjCBool = false; return FileManager.default.fileExists(atPath: $0, isDirectory: &isFolder) && isFolder.boolValue })
    }

    /// Show the open panel for the output folder.
    func chooseFolder() {
        let panel = NSOpenPanel()
        panel.message = "Choose the folder to save the files in."
        panel.prompt = "Choose"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        chosenFolder = url
        saveBeside = false
    }

    /// True when the main window lets jobs be added (no job is running from a tab).
    var canAddNow: Bool { host.canAdd() }

    // MARK: The version list

    /// The ticked versions and angles, in list order.
    var selected: [(row: DiscVersionRow, angle: Int)] {
        rows.flatMap { row in (ticks[row.id] ?? []).sorted().map { (row: row, angle: $0) } }
    }

    /// True when a ticked version has DVD picture subtitles (used for the MP4 and MOV hint).
    var tickedHasPictureSubtitles: Bool { selected.contains { $0.row.hasPictureSubtitles } }

    /// The names the files would get, one for each ticked version and angle, in order. Empty while there is no folder.
    var plannedVersionNames: [(versionId: String, angle: Int, plan: OutputNamePlan)] {
        guard let listing, let folder else { return [] }
        let chosen = selected
        let stems = chosen.map { pair -> String in
            let suggested = listing.outputs.first { $0.versionId == pair.row.id && $0.angle == pair.angle }?.suggestedName ?? listing.discName
            return DiscRules.outputStem(suggested: suggested)
        }
        let plans = DiscRules.plannedNames(stems: stems, ext: format, folder: folder, fat: OutputNameRules.isFAT(folder.path), taken: host.takenNames(folder))
        return zip(chosen, plans).map { (versionId: $0.row.id, angle: $0.angle, plan: $1) }
    }

    /// True when the whole version is ticked (any angle).
    func isTicked(_ id: String) -> Bool { !(ticks[id] ?? []).isEmpty }

    /// Tick or untick a version; ticking it ticks angle 1.
    func setVersionTicked(_ id: String, _ on: Bool) {
        if on { if (ticks[id] ?? []).isEmpty { ticks[id] = [1] } } else { ticks[id] = nil }
    }

    /// Tick or untick one angle of a version. Ticking an angle ticks the version; unticking the last angle unticks it.
    func setAngleTicked(_ id: String, angle: Int, _ on: Bool) {
        var angles = ticks[id] ?? []
        if on { angles.insert(angle) } else { angles.remove(angle) }
        ticks[id] = angles.isEmpty ? nil : angles
    }

    /// True when the Add button on the list may be used.
    var canAddVersions: Bool {
        !closed && phase == .ready && !selected.isEmpty && folderProblem == nil && canAddNow && plannedVersionNames.allSatisfy { $0.plan.canUse }
    }

    /// Make one queue job for each ticked version and angle and hand them to the queue; closes the sheet when they were added.
    func addVersions() {
        // A second click after the jobs were added finds the sheet closed and adds nothing.
        guard !closed, canAddVersions, let listing, let folder else { return }
        var requests: [DiscQueueRequest] = []
        let names = plannedVersionNames
        for (index, pair) in selected.enumerated() {
            guard let version = listing.version(pair.row.id), index < names.count else { return }
            let name = names[index].plan.name
            let angleText = pair.row.angles > 1 ? "angle \(pair.angle) of \(pair.row.angles) · " : ""
            requests.append(DiscQueueRequest(
                source: listing.source, folder: folder, outputName: name,
                arguments: DiscRules.versionJob(listing: listing, version: version, angle: pair.angle, destination: folder.appendingPathComponent(name),
                                              dvdSubtitles: effectiveDVDSubtitles),
                settingsSummary: "Version \(pair.row.number) · \(angleText)\(format.uppercased())"))
        }
        message = ""
        if let refusal = host.add(requests) { message = refusal; return }
        stop()
        close()
    }

    // MARK: The scene view

    /// The row of the version the scene view is for.
    var sceneVersion: DiscVersionRow? { rows.first { $0.id == sceneVersionId } }

    /// The group of scenes the scene view shows: a DVD's own title set, or the Blu-ray's one group.
    var currentGroup: DiscSceneGroup? {
        guard let listing, let version = sceneVersion else { return nil }
        let groups = listing.scenePool.groups
        if listing.kind == "dvd", let vts = version.vts { return groups.first { $0.id == String(format: "vts%02d", vts) } }
        return groups.first
    }

    /// The versions the path can start from: those of the same title set on a DVD, every one on a Blu-ray.
    var startFromRows: [DiscVersionRow] {
        guard let version = sceneVersion, let listing else { return [] }
        return rows.filter { (listing.kind != "dvd" || $0.vts == version.vts) && !(listing.scenePool.versionPaths[$0.id] ?? []).isEmpty }
    }

    /// One scene of the disc by id.
    func scene(_ id: String) -> DiscScene? { sceneIndex[id] }

    /// "Disc scene 12" for a scene of the current group.
    func sceneName(_ id: String) -> String {
        guard let group = currentGroup else { return "Disc scene" }
        return "Disc scene \(DiscRules.sceneNumber(group: group, id: id))"
    }

    /// The numbers of the versions whose straight path holds the scene.
    func alsoIn(_ sceneId: String) -> [Int] {
        guard let listing else { return [] }
        return DiscRules.alsoIn(pool: listing.scenePool, sceneId: sceneId, rows: rows)
    }

    /// Open the scene view for a version, starting from its straight path.
    func openScenes(_ id: String) {
        guard let listing, listing.scenePool.offered else { return }
        sceneVersionId = id
        everyScene = false
        engineCheck = nil
        checkFailure = nil
        message = ""
        path = DiscRules.startFrom(pool: listing.scenePool, versionId: id).map { PathRow(sceneId: $0.id, angle: $0.angle, ticked: true) }
        phase = .scenes
        // Pictures of every scene of the group, at angle 1.
        if let group = currentGroup { requestPictures(group.order.map { DiscScenePick(id: $0, angle: 1, expect: sceneIndex[$0]?.expect) }) }
        requestPictures(path.map { DiscScenePick(id: $0.sceneId, angle: $0.angle, expect: sceneIndex[$0.sceneId]?.expect) })
        scheduleCheck()
    }

    /// Go back to the list of versions; the path is kept only until the scene view is opened again.
    func backToList() {
        checkTask?.cancel()
        generation += 1
        pendingNotes = nil
        message = ""
        phase = .ready
    }

    /// Replace the path with the straight path of a version.
    func startFrom(_ id: String) {
        guard let listing else { return }
        sceneVersionId = id
        path = DiscRules.startFrom(pool: listing.scenePool, versionId: id).map { PathRow(sceneId: $0.id, angle: $0.angle, ticked: true) }
        requestPictures(path.map { DiscScenePick(id: $0.sceneId, angle: $0.angle, expect: sceneIndex[$0.sceneId]?.expect) })
        scheduleCheck()
    }

    /// Put the rows into the order the disc has its scenes.
    func backToDiscOrder() {
        guard let group = currentGroup else { return }
        path = DiscRules.discOrder(rows: path, group: group)
        scheduleCheck()
    }

    /// Add a scene to the end of the path at angle 1, ticked.
    func addScene(_ id: String) {
        path.append(PathRow(sceneId: id, angle: 1, ticked: true))
        scheduleCheck()
    }

    /// Use a row's scene again at the end of the path.
    func useAgain(_ row: UUID) {
        guard let found = path.first(where: { $0.id == row }) else { return }
        path.append(PathRow(sceneId: found.sceneId, angle: found.angle, ticked: true))
        scheduleCheck()
    }

    /// Take a row out of the path.
    func remove(_ row: UUID) {
        path.removeAll { $0.id == row }
        scheduleCheck()
    }

    /// Drag-and-drop reordering.
    func move(from: IndexSet, to: Int) {
        path.move(fromOffsets: from, toOffset: to)
        scheduleCheck()
    }

    /// Move a row up (negative) or down (positive) by that many places; used by the menu and the VoiceOver actions.
    func moveRow(_ row: UUID, by places: Int) {
        guard let index = path.firstIndex(where: { $0.id == row }) else { return }
        let target = min(max(index + places, 0), path.count - 1)
        guard target != index else { return }
        path.insert(path.remove(at: index), at: target)
        scheduleCheck()
    }

    /// Change a row's angle, and ask for its picture when there is none yet.
    func setAngle(_ row: UUID, _ angle: Int) {
        guard let index = path.firstIndex(where: { $0.id == row }), path[index].angle != angle else { return }
        path[index].angle = angle
        requestPictures([DiscScenePick(id: path[index].sceneId, angle: angle, expect: sceneIndex[path[index].sceneId]?.expect)])
        scheduleCheck()
    }

    /// Tick or untick a row.
    func setTicked(_ row: UUID, _ on: Bool) {
        guard let index = path.firstIndex(where: { $0.id == row }) else { return }
        path[index].ticked = on
        scheduleCheck()
    }

    /// The row's place among the ticked rows (from 1), or nil for an unticked row.
    func position(of row: UUID) -> Int? {
        var count = 0
        for item in path where item.ticked {
            count += 1
            if item.id == row { return count }
        }
        return nil
    }

    /// The ticked rows as scenes, in order.
    var tickedPicks: [DiscScenePick] {
        path.filter(\.ticked).map { DiscScenePick(id: $0.sceneId, angle: $0.angle, expect: sceneIndex[$0.sceneId]?.expect) }
    }

    /// The problems the sheet can see from the listing alone.
    var localProblems: [String] {
        guard let listing, let id = sceneVersionId, let version = listing.version(id) else { return [] }
        return DiscRules.localProblems(pool: listing.scenePool, version: version, kind: listing.kind, picks: tickedPicks)
    }

    /// Local problems first, then the helper's, without repeats.
    var allProblems: [String] {
        var all = localProblems
        for problem in (engineCheck?.problems ?? []) + (checkFailure.map { [$0] } ?? []) where !all.contains(problem) { all.append(problem) }
        return all
    }

    /// How long the path plays: the helper's figure when it has answered, otherwise worked out from the scenes.
    var pathSeconds: Double {
        if let check = engineCheck { return check.durationSeconds }
        guard let listing else { return 0 }
        return DiscRules.pathSeconds(pool: listing.scenePool, picks: tickedPicks)
    }

    /// The name the path's file would get, or nil while there is no folder.
    var pathPlan: OutputNamePlan? {
        guard let listing, let folder else { return nil }
        let suggested = engineCheck?.suggestedName ?? ""
        let stem = DiscRules.outputStem(suggested: suggested.isEmpty ? listing.discName : suggested)
        return DiscRules.plannedNames(stems: [stem], ext: format, folder: folder, fat: OutputNameRules.isFAT(folder.path), taken: host.takenNames(folder)).first
    }

    /// True when the scene view's Add button may be used.
    var canAddPath: Bool {
        !closed && phase == .scenes && !path.filter(\.ticked).isEmpty && localProblems.isEmpty && engineCheck?.ok != false
            && folderProblem == nil && canAddNow && (pathPlan?.canUse ?? false)
    }

    // MARK: Checking the path

    /// Wait 1.5 seconds after the last change, then ask the helper to check the path (only when the sheet's own rules pass).
    private func scheduleCheck() {
        generation += 1
        checkTask?.cancel()
        engineCheck = nil
        checkFailure = nil
        guard phase == .scenes, localProblems.isEmpty, !path.filter(\.ticked).isEmpty, let spec, let id = sceneVersionId else { return }
        let wanted = generation
        let picks = tickedPicks
        let every = everyScene
        checkTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 1_500_000_000)
            guard !Task.isCancelled, let self, !self.closed, self.generation == wanted else { return }
            do {
                let answer = try await DiscEngine.checkPath(script: self.script, spec: spec, version: id, picks: picks, everyScene: every, owner: self.checkOwner)
                guard !self.closed, self.generation == wanted else { return }
                self.engineCheck = answer
            } catch {
                guard !self.closed, self.generation == wanted else { return }
                self.checkFailure = (error as? DiscFailure)?.message ?? DiscTexts.unreadable
            }
        }
    }

    /// Check the path now, and queue it when the helper agrees; asks first when the path has joins the disc never plays.
    func addPath() async {
        guard canAddPath, let listing, let spec, let id = sceneVersionId else { return }
        message = ""
        checkTask?.cancel()
        generation += 1
        phase = .checking
        let answer: DiscPathCheck
        // A check that does not answer in time is stopped, so the sheet is never stuck waiting for it (bounded wait).
        let timedOut = TimeoutFlag()
        let timer = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: Self.checkWaitNanoseconds)
            guard !Task.isCancelled, let self, !self.closed else { return }
            timedOut.fired = true
            ChapterWorker.stop(owner: self.checkOwner)
        }
        defer { timer.cancel() }
        do { answer = try await DiscEngine.checkPath(script: script, spec: spec, version: id, picks: tickedPicks, everyScene: everyScene, owner: checkOwner) }
        catch {
            guard !closed else { return }
            checkFailure = timedOut.fired ? DiscTexts.checkTimedOut : ((error as? DiscFailure)?.message ?? DiscTexts.unreadable)
            phase = .scenes
            return
        }
        guard !closed else { return }
        engineCheck = answer
        phase = .scenes
        // Not possible as chosen: the problems are shown in the scene view.
        guard answer.ok else { return }
        if !answer.notes.isEmpty {
            pendingCheck = answer
            pendingNotes = answer.notes
            return
        }
        finishAddPath(listing: listing, check: answer)
    }

    /// The person said Add to Queue to the notes question.
    func confirmNotes() {
        let check = pendingCheck
        pendingNotes = nil
        pendingCheck = nil
        guard let check, let listing else { return }
        finishAddPath(listing: listing, check: check)
    }

    /// Build the one job for the path and hand it to the queue; closes the sheet when it was added.
    private func finishAddPath(listing: DiscListing, check: DiscPathCheck) {
        guard !closed, let folder, let id = sceneVersionId, let version = listing.version(id) else { return }
        let stem = DiscRules.outputStem(suggested: check.suggestedName.isEmpty ? listing.discName : check.suggestedName)
        guard let plan = DiscRules.plannedNames(stems: [stem], ext: format, folder: folder, fat: OutputNameRules.isFAT(folder.path), taken: host.takenNames(folder)).first,
              plan.canUse else { message = "The file name cannot be used. Choose another folder or format."; return }
        let picks = tickedPicks
        let request = DiscQueueRequest(
            source: listing.source, folder: folder, outputName: plan.name,
            arguments: DiscRules.pathJob(listing: listing, version: version, picks: picks, everyScene: everyScene, destination: folder.appendingPathComponent(plan.name),
                                           dvdSubtitles: effectiveDVDSubtitles),
            settingsSummary: "Version \(sceneVersion?.number ?? 1) · your own path of \(picks.count) scene\(picks.count == 1 ? "" : "s") · \(format.uppercased())")
        if let refusal = host.add([request]) { message = refusal; return }
        stop()
        close()
    }

    // MARK: Pictures

    /// Ask for the pictures that are not asked for yet, in calls of at most 50, one call at a time.
    private func requestPictures(_ picks: [DiscScenePick]) {
        let fresh = picks.filter { pictureRequested.insert("\($0.id)|\($0.angle)").inserted }
        guard !fresh.isEmpty, !closed else { return }
        var start = 0
        while start < fresh.count {
            pictureQueue.append(Array(fresh[start..<min(start + Self.pictureChunk, fresh.count)]))
            start += Self.pictureChunk
        }
        guard pictureTask == nil else { return }
        pictureTask = Task { [weak self] in await self?.drainPictures() }
    }

    /// Run the queued picture calls one after another until none is left (or the sheet closes or the helper refuses).
    private func drainPictures() async {
        defer { pictureTask = nil }
        guard let spec, let folder = makePictureFolder() else { return }
        while !closed, !pictureQueue.isEmpty {
            let chunk = pictureQueue.removeFirst()
            do {
                try await DiscEngine.pictures(script: script, spec: spec, picks: chunk, folder: folder, owner: pictureOwner) { [weak self] line in
                    Task { @MainActor in self?.receive(line) }
                }
            } catch {
                // The disc may be held by another copy of the app: show no pictures and say nothing loud.
                return
            }
        }
    }

    /// Make the sheet's own picture folder on first use.
    private func makePictureFolder() -> URL? {
        if let pictureFolder { return pictureFolder }
        let made = FileManager.default.temporaryDirectory.appendingPathComponent("DiscScenes-\(UUID().uuidString)", isDirectory: true)
        guard (try? FileManager.default.createDirectory(at: made, withIntermediateDirectories: true)) != nil else { return nil }
        pictureFolder = made
        return made
    }

    /// Take in one picture line from the helper.
    private func receive(_ line: DiscPictureLine) {
        guard !closed, let id = line.id, let angle = line.angle else { return }
        let key = "\(id)|\(angle)"
        if let file = line.path { pictures[key] = URL(fileURLWithPath: file) }
        else if let error = line.error { pictureErrors[key] = error }
    }

    // MARK: Closing

    /// Stop everything this sheet started and delete its picture folder (every way of closing ends here).
    func stop() {
        closed = true
        checkTask?.cancel()
        pictureTask?.cancel()
        pictureQueue = []
        ChapterWorker.stop(owner: listOwner)
        ChapterWorker.stop(owner: checkOwner)
        ChapterWorker.stop(owner: pictureOwner)
        // The picture folder goes only after the helper that writes into it has ended, so nothing is left behind.
        if let folder = pictureFolder {
            let waiting = pictureTask
            Task.detached { await waiting?.value; try? FileManager.default.removeItem(at: folder) }
        }
        pictureFolder = nil
    }
}
