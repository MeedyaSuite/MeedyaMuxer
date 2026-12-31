// Runs the Look Up & Tag window: the search, the detail of a chosen entry, the poster preview and the save (D-537, #493, J16b).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: LookUpModel.swift holds the data and the rules; LookUpWindow.swift draws; this file sits between them. Each worker
// command runs through EngineCall in its own process, off the main thread, with a Stop that ends it; only answer lines that carry
// that run's token are believed. A catalogue that fails only marks its own row. The temporary preview folders the worker makes are
// deleted as soon as the picture is loaded, and again when the window closes or the save ends.

// AppKit: the pictures and the file pickers. SwiftUI: ObservableObject.
import AppKit
import SwiftUI

/// Where the window is in its work.
enum LookUpPhase: Equatable {
    /// Nothing started yet.
    case idle
    /// The search is running.
    case searching
    /// Results are shown and choices can be made.
    case ready
    /// The save is running.
    case saving
    /// The package was saved (its path).
    case saved(String)
}

/// One window's worth of Look Up & Tag work, for one file.
@MainActor
final class LookUpSession: ObservableObject {
    /// The file being looked up.
    let source: URL
    // The worker script inside the app.
    private let script: URL

    /// Where the work stands.
    @Published private(set) var phase: LookUpPhase = .idle
    /// The last search answer.
    @Published private(set) var reply: LookUpSearchReply?
    /// What the person has chosen.
    @Published var choices = LookUpChoices()
    /// A plain sentence about the last thing that went wrong or was done, or nil.
    @Published private(set) var message: String?
    /// What each chosen entry would write, by entry (LookUpCandidate.id).
    @Published private(set) var details: [String: LookUpDetail] = [:]
    /// Entries whose detail is being fetched now.
    @Published private(set) var loadingDetails: Set<String> = []
    /// The poster of an entry, by entry.
    @Published private(set) var posters: [String: NSImage] = [:]
    /// The last lines the worker printed in the last failed run, for "Show Details".
    @Published private(set) var detailLines: [String] = []
    /// True once "Always use these catalogues" has changed Settings (only the worker's own tokened line can do that).
    @Published private(set) var remembered = false

    // The stops of every run in progress, so Stop and closing the window can end all of them.
    private var stops: [SeparateStop] = []
    // Preview folders made by the worker that are not yet deleted.
    private var previewFolders: Set<String> = []
    // True once the window has closed, so a late answer is thrown away.
    private var closed = false
    // Which search is the current one.
    private var searchNumber = 0

    // The answer to "use the episode named in the file name?" that the latest search answer was made with. A failed or stopped search
    // puts it back, so a "yes" never stays on a kind the earlier answer did not have.
    private var answerOfReply: Bool?

    /// Makes the session for one file.
    /// - Parameters:
    ///   - source: the video file.
    ///   - script: the worker script inside the app.
    init(source: URL, script: URL) {
        self.source = source
        self.script = script
    }

    /// True while any worker run is going, so Stop can be offered.
    var busy: Bool { phase == .searching || phase == .saving }

    /// Whether the package folder already exists, as the save check asks it.
    private let exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }

    /// Whether Save may be pressed, and why not.
    var saveCheck: LookUpRules.SaveCheck { LookUpRules.canSave(reply: reply, choices: choices, exists: exists) }

    // MARK: Search

    /// Searches the catalogues with the current choices. The first call has no choices and lets the worker read the file.
    func search() {
        guard phase != .searching, phase != .saving else { return }
        phase = .searching
        message = nil
        detailLines = []
        searchNumber += 1
        let mine = searchNumber
        let request = LookUpRules.searchRequest(source: source.path, choices: choices)
        Task {
            let result = await run(["--catalog-search", request], name: "Catalog search", withCatalogs: true)
            guard !closed, mine == searchNumber else { return }
            // A failed or stopped search leaves the earlier answer and the kind it was for in place.
            if let reply { choices.kind = reply.kind }
            guard !result.reply.stopped else { undoUnansweredSearch(); phase = reply == nil ? .idle : .ready; message = "Stopped."; return }
            guard result.reply.status == 0, let data = result.answer("MEEDYA_CATALOG_SEARCH"),
                  let found = try? JSONDecoder().decode(LookUpSearchReply.self, from: data) else {
                undoUnansweredSearch()
                fail(LookUpRules.searchFailure(reason: EngineCall.failureReason(in: result.reply.lines)), lines: result.reply.lines)
                phase = reply == nil ? .idle : .ready
                return
            }
            take(found)
        }
    }

    // After a failed or stopped search: the answer to the file-name question goes back to what the earlier answer was made with, and with
    // no earlier answer the kind goes back to "not yet known", so a "yes" never stays on a kind that was not looked up.
    private func undoUnansweredSearch() {
        choices.useFilenameEpisode = answerOfReply
        if reply == nil { choices.kind = nil }
    }

    // Takes a new search answer: keeps what the person already chose where it is still offered, and starts with the sure entries.
    private func take(_ found: LookUpSearchReply) {
        let first = reply == nil
        reply = found
        choices.kind = found.kind
        answerOfReply = choices.useFilenameEpisode
        if first {
            choices.destination = found.defaultDestination
            choices.previews = false
        }
        choices.ticked = LookUpRules.tickedAfterSearch(reply: found)
        // Entries still on offer stay chosen; the rest are replaced by the sure ones.
        let offered = Set(found.candidates.map(\.id))
        var picks = choices.picks.filter { offered.contains($0.value) }
        // A catalogue the person set to "Use none" stays at none.
        for (provider, id) in LookUpRules.defaultPicks(reply: found) where picks[provider] == nil && !choices.declined.contains(provider) { picks[provider] = id }
        choices.picks = picks
        choices.typedIDs = LookUpRules.typedIDsAfterSearch(choices.typedIDs, reply: found)
        phase = .ready
        message = nil
        for candidate in LookUpRules.pickedCandidates(reply: found, choices: choices) { loadExtras(for: candidate) }
    }

    // MARK: Choosing

    /// Chooses (or clears, with nil) the entry used from one catalogue. The entry's detail and poster are fetched.
    func choose(_ candidate: LookUpCandidate?, from provider: String) {
        choices.picks[provider] = candidate?.id
        if let candidate { choices.declined.remove(provider); loadExtras(for: candidate) } else { choices.declined.insert(provider) }
    }

    /// Answers "use the episode named in the file name?" and searches again, in the same window.
    func answerFilenameEpisode(_ yes: Bool) {
        choices.useFilenameEpisode = yes
        choices.kind = yes ? "episode" : "movie"
        choices.picks = [:]
        choices.declined = []
        search()
    }

    /// Switches between film and episode and searches again.
    func switchKind(to kind: String) {
        guard kind != choices.kind else { return }
        choices.kind = kind
        // A film is never given the file name's episode details, so an earlier "yes" no longer stands.
        if kind == "movie" { choices.useFilenameEpisode = nil }
        choices.picks = [:]
        choices.declined = []
        choices.ticked = nil
        choices.phrases = [:]
        details = [:]
        search()
    }

    // The detail and the poster of an entry, fetched once.
    private func loadExtras(for candidate: LookUpCandidate) {
        if details[candidate.id] == nil && !loadingDetails.contains(candidate.id) {
            loadingDetails.insert(candidate.id)
            let request = LookUpRules.detailRequest(source: source.path, candidate: candidate, choices: choices)
            Task {
                let result = await run(["--catalog-detail", request], name: "Catalog detail", withCatalogs: true)
                loadingDetails.remove(candidate.id)
                guard !closed else { return }
                // A detail that cannot be had only means no extra facts are shown; the entry can still be chosen.
                if result.reply.status == 0, let data = result.answer("MEEDYA_CATALOG_DETAIL"),
                   let found = try? JSONDecoder().decode(LookUpDetail.self, from: data) { details[candidate.id] = found }
            }
        }
        if posters[candidate.id] == nil, let address = candidate.posterURL {
            Task {
                let result = await run(["--catalog-picture", address], name: "Catalog picture", withCatalogs: false)
                guard let data = result.answer("MEEDYA_CATALOG_PICTURE"), let picture = try? JSONDecoder().decode(LookUpPicture.self, from: data) else { return }
                // The folder is recorded first, so it is deleted even if the window has closed meanwhile.
                previewFolders.insert(picture.folder)
                if !closed, result.reply.status == 0 { posters[candidate.id] = NSImage(contentsOfFile: picture.path) }
                deletePreview(picture.folder)
            }
        }
    }

    /// Asks the person for a picture file for one role and records it, or says why it cannot be used.
    func choosePicture(for role: LookUpArtworkRole) {
        let panel = NSOpenPanel()
        panel.title = "Choose the \(role.role) picture"
        panel.message = "Choose a file: \(role.formats)."
        panel.prompt = "Choose"
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let file = panel.url else { return }
        choices.localArtwork[role.role] = file.path
        message = nil
    }

    /// Forgets the picture file chosen for a role.
    func clearPicture(for role: String) { choices.localArtwork[role] = nil }

    /// Asks the person for the folder to save in.
    func chooseFolder() {
        let panel = NSOpenPanel()
        panel.title = "Choose where to save the tagged copy"
        panel.message = "The package is saved in a new folder named “\(reply?.packageName ?? "")”."
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.directoryURL = URL(fileURLWithPath: choices.destination.isEmpty ? source.deletingLastPathComponent().path : choices.destination)
        guard panel.runModal() == .OK, let folder = panel.url else { return }
        choices.destination = folder.path
    }

    // MARK: Save

    /// Saves the tagged package with everything chosen. The original file is never changed.
    func save() {
        guard phase == .ready, let reply, saveCheck == .ready else { return }
        phase = .saving
        message = nil
        detailLines = []
        let job = LookUpRules.saveJob(source: source.path, reply: reply, choices: choices)
        let rememberKeys = choices.rememberCatalogues
        Task {
            let token = EngineCall.newToken()
            let hold = SeparateStop()
            stops.append(hold)
            let result = await EngineCall.run(script: script, arguments: ["--catalog-save", job], name: "Catalog save", token: token,
                                              withCatalogs: true, stop: hold)
            stops.removeAll { $0 === hold }
            // The preview folders end with the save, whatever came of it.
            deleteAllPreviews()
            guard !closed else { return }
            // "Always use these catalogues": only the worker's own line, carrying this run's token, changes Settings.
            if rememberKeys {
                for line in result.lines where CatalogChoices.remember(line: line, token: token, in: UserDefaults.standard) { remembered = true }
            }
            // The worker's MEEDYA_SAVED line, with this run's token, names the folder it wrote.
            // The saved line is looked for first: a Stop pressed just as the package went into place still leaves a finished package.
            if result.stopped && EngineCall.answer("MEEDYA_SAVED", token: token, in: result.lines) == nil {
                phase = .ready
                message = "Stopped. The unfinished copy was removed and your file is not changed."
            } else if (result.status == 0 || result.stopped), let body = EngineCall.answer("MEEDYA_SAVED", token: token, in: result.lines) {
                let path = String(decoding: body, as: UTF8.self)
                phase = .saved(path)
                message = remembered ? "Saved. These catalogues will be used automatically from now on." : "Saved."
                // A kept EIDR that may be another title's is said here, or it would only be in the worker's lines (D-627).
                for line in result.lines {
                    if let range = line.range(of: "Metadata warning: EIDR") { message = (message ?? "") + " " + String(line[range.lowerBound...]) }
                }
            } else {
                phase = .ready
                fail("The tagged copy could not be saved. " + (EngineCall.failureReason(in: result.lines) ?? "Nothing was written."), lines: result.lines)
            }
        }
    }

    // MARK: Stopping and closing

    /// Presses Stop: ends every worker run in progress. A save removes its unfinished copy.
    func stop() {
        for hold in stops { hold.request() }
    }

    /// The window has closed: stop everything and delete what the worker left in the temporary folder.
    func windowClosed() {
        closed = true
        stop()
        deleteAllPreviews()
    }

    // MARK: Helpers

    // Shows a failure sentence and keeps the worker's last plain lines for "Show Details".
    private func fail(_ words: String, lines: [String]) {
        message = words
        detailLines = Array(lines.filter { !$0.hasPrefix("MEEDYA_") }.suffix(60))
    }

    // Deletes one preview folder, only when it is one of ours.
    private func deletePreview(_ folder: String) {
        CoverPictureModel.deletePreview(folder: folder)
        previewFolders.remove(folder)
    }

    // Deletes every preview folder not yet deleted.
    private func deleteAllPreviews() {
        for folder in previewFolders { CoverPictureModel.deletePreview(folder: folder) }
        previewFolders.removeAll()
    }

    // One worker run with its own token and Stop; the answer is read by name with that token.
    private func run(_ arguments: [String], name: String, withCatalogs: Bool) async -> (reply: EngineReply, token: String, answer: (String) -> Data?) {
        let token = EngineCall.newToken()
        let hold = SeparateStop()
        stops.append(hold)
        let reply = await EngineCall.run(script: script, arguments: arguments, name: name, token: token, withCatalogs: withCatalogs, stop: hold)
        stops.removeAll { $0 === hold }
        return (reply, token, { EngineCall.answer($0, token: token, in: reply.lines) })
    }
}
