// The one Look Up & Tag window: episode or film, catalogues, search words, the match, IDs, pictures, save folder (D-537, #493, J16c).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: this replaces the chain of pop-up questions of the older Look Up & Tag with one window. The window is thin: every
// rule is in LookUpModel.swift and every worker run is in LookUpSession.swift. It opens as its own window (not a sheet), one per
// file; opening the same file again brings the window forward. Escape closes it, and closing it (or finishing a save) deletes the
// preview folders the worker made.

// AppKit: the window itself. SwiftUI: the view.
import AppKit
import SwiftUI

/// Opens and keeps track of the Look Up & Tag windows, one per file.
@MainActor
enum LookUpWindows {
    // The open windows by file path, with the delegate that cleans up when each closes.
    private static var open: [String: (window: NSWindow, delegate: LookUpWindowDelegate)] = [:]

    /// True while any Look Up & Tag window is writing its tagged copy (quit and the after-queue actions wait for it).
    static var isSaving: Bool { open.values.contains { $0.delegate.isSaving } }

    /// Presses Stop in every window that is saving.
    static func stopAll() { for item in open.values where item.delegate.isSaving { item.delegate.stopSaving() } }

    /// Opens the window for a file, or brings the one already open for it forward.
    /// - Parameters:
    ///   - source: the video file to look up.
    ///   - script: the worker script inside the app.
    static func show(source: URL, script: URL) {
        let key = source.standardizedFileURL.path
        if let existing = open[key] {
            existing.window.makeKeyAndOrderFront(nil)
            return
        }
        let session = LookUpSession(source: source, script: script)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 720),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = LookUpRules.windowTitle(file: source.lastPathComponent)
        window.minSize = NSSize(width: 560, height: 460)
        // The window is kept by this table, not by AppKit's own release on close.
        window.isReleasedWhenClosed = false
        let delegate = LookUpWindowDelegate(session: session) { open[key] = nil }
        window.delegate = delegate
        window.contentView = NSHostingView(rootView: LookUpView(session: session, close: { [weak window] in window?.performClose(nil) }))
        window.center()
        open[key] = (window, delegate)
        window.makeKeyAndOrderFront(nil)
        session.search()
    }
}

/// Watches one window: asks before closing a save in progress, and cleans up when the window has closed.
@MainActor
final class LookUpWindowDelegate: NSObject, NSWindowDelegate {
    // The session the window shows.
    private let session: LookUpSession
    // Called after the window has closed, to forget it.
    private let finished: () -> Void

    /// Makes the delegate for one window.
    init(session: LookUpSession, finished: @escaping () -> Void) {
        self.session = session
        self.finished = finished
    }

    /// True while this window's save is running.
    var isSaving: Bool { session.phase == .saving }

    /// Presses Stop on this window's save.
    func stopSaving() { session.stop() }

    /// A save in progress is not dropped without asking; closing then stops it and removes the unfinished copy.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard session.phase == .saving else { return true }
        let alert = NSAlert()
        alert.messageText = "Stop saving?"
        alert.informativeText = "The tagged copy is still being written. Closing the window stops it; the unfinished copy is removed and your file is not changed."
        alert.addButton(withTitle: "Keep Saving")
        alert.addButton(withTitle: "Stop and Close")
        return alert.runModal() == .alertSecondButtonReturn
    }

    /// The window has closed: stop the work and delete the preview folders.
    func windowWillClose(_ notification: Notification) {
        session.windowClosed()
        finished()
    }
}

/// The window's contents.
struct LookUpView: View {
    // The work and the choices.
    @ObservedObject var session: LookUpSession
    // Closes the window (the Close button and Escape).
    let close: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    header
                    if let reply = session.reply {
                        filenameQuestion(reply)
                        cataloguesSection(reply)
                        resultsSection(reply)
                        idsSection(reply)
                        picturesSection(reply)
                        extrasSection(reply)
                        saveSection(reply)
                    } else if session.phase == .searching {
                        HStack { ProgressView().controlSize(.small); Text("Reading the file and searching the catalogues…") }
                    }
                    messageArea
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            buttons.padding(12)
        }
    }

    // MARK: Parts

    /// The file name, and the film or episode choice.
    private var header: some View {
        HStack {
            Text(session.source.lastPathComponent).font(.headline).lineLimit(2).textSelection(.enabled)
            Spacer()
            Picker("Kind", selection: Binding(get: { session.choices.kind ?? "movie" }, set: { session.switchKind(to: $0) })) {
                Text("Film").tag("movie")
                Text("Episode").tag("episode")
            }
            .pickerStyle(.segmented).frame(width: 180).labelsHidden()
            .disabled(session.busy)
            .accessibilityLabel("This file is a film or an episode")
        }
    }

    /// The question "does the file name say this is an episode?", asked in place.
    @ViewBuilder
    private func filenameQuestion(_ reply: LookUpSearchReply) -> some View {
        if let named = reply.filenameEpisode, session.choices.useFilenameEpisode == nil {
            HStack {
                Image(systemName: "questionmark.circle").foregroundStyle(.secondary)
                Text("The file name looks like an episode of \(named.show ?? "a show"). Look it up as an episode?")
                Spacer()
                Button("Use Episode") { session.answerFilenameEpisode(true) }.disabled(session.busy)
                Button("Keep as Film") { session.answerFilenameEpisode(false) }.disabled(session.busy)
            }
            .padding(8).background(.quaternary, in: RoundedRectangle(cornerRadius: 6))
            .accessibilityElement(children: .combine)
        }
    }

    /// The catalogues, each with its tick, its words and a note; a failing one only marks its own row.
    private func cataloguesSection(_ reply: LookUpSearchReply) -> some View {
        GroupBox("Catalogues") {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(reply.providers) { row in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Toggle(row.label, isOn: Binding(
                                get: { session.choices.ticked?.contains(row.key) ?? row.searched },
                                set: { on in
                                    var ticked = session.choices.ticked ?? LookUpRules.tickedAfterSearch(reply: reply)
                                    if on { ticked.insert(row.key) } else { ticked.remove(row.key) }
                                    session.choices.ticked = ticked
                                }))
                            .disabled(!row.available || session.busy)
                            .frame(width: 170, alignment: .leading)
                            TextField("Search words", text: Binding(
                                get: { session.choices.phrases[row.key] ?? row.phrase ?? row.defaultPhrase },
                                set: { session.choices.phrases[row.key] = $0 }))
                            .disabled(!row.available || session.busy)
                            .onSubmit { session.search() }
                            .accessibilityLabel("Search words for \(row.label)")
                        }
                        if let note = LookUpRules.rowNote(row) {
                            Text(note).font(.caption).foregroundStyle(row.error != nil || !row.available ? .orange : .secondary)
                                .padding(.leading, 4)
                        }
                    }
                }
                HStack {
                    Button("Search Again") { session.search() }.disabled(session.busy)
                    Text("Catalogues switched off in Settings, Catalogs are not offered here.").font(.caption).foregroundStyle(.secondary)
                }
            }
            .padding(6)
        }
    }

    /// The entries found, one choice per catalogue.
    private func resultsSection(_ reply: LookUpSearchReply) -> some View {
        GroupBox("Which entry is this file?") {
            VStack(alignment: .leading, spacing: 10) {
                let groups = reply.providers.filter { row in reply.candidates.contains { $0.provider == row.key } }
                if groups.isEmpty {
                    Text("Nothing was found. Change the search words or tick another catalogue, or type an ID below.")
                        .foregroundStyle(.secondary)
                }
                ForEach(groups) { row in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(row.label).font(.subheadline.bold())
                        ForEach(reply.candidates.filter { $0.provider == row.key }) { candidate in
                            candidateRow(candidate)
                        }
                        Button("Use none from \(row.label)") { session.choose(nil, from: row.key) }
                            .buttonStyle(.link).font(.caption)
                            .disabled(session.choices.picks[row.key] == nil)
                    }
                }
                chosenDetail(reply)
            }
            .padding(6)
        }
    }

    /// One entry: a choice that reads as selected for VoiceOver.
    private func candidateRow(_ candidate: LookUpCandidate) -> some View {
        let selected = session.choices.picks[candidate.provider] == candidate.id
        return Button { session.choose(candidate, from: candidate.provider) } label: {
            HStack(alignment: .top) {
                Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                VStack(alignment: .leading, spacing: 1) {
                    Text(candidate.label).multilineTextAlignment(.leading)
                    if let level = LookUpRules.levelWord(candidate.level) { Text(level).font(.caption).foregroundStyle(.secondary) }
                }
                Spacer()
                if let poster = session.posters[candidate.id] {
                    Image(nsImage: poster).resizable().scaledToFit().frame(height: 60).accessibilityHidden(true)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(candidate.catalog): \(candidate.label)" + (LookUpRules.levelWord(candidate.level).map { ", \($0)" } ?? ""))
        .accessibilityAddTraits(selected ? [.isSelected, .isButton] : .isButton)
    }

    /// A few facts about the chosen entries, and the TMDB ratings choice.
    @ViewBuilder
    private func chosenDetail(_ reply: LookUpSearchReply) -> some View {
        let picked = LookUpRules.pickedCandidates(reply: reply, choices: session.choices)
        ForEach(picked) { candidate in
            if let detail = session.details[candidate.id] {
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(candidate.catalog) would add:").font(.caption.bold())
                    let facts = detail.fields.keys.sorted().prefix(8).map { "\($0): \(detail.fields[$0] ?? "")".prefix(120) }
                    ForEach(Array(facts.enumerated()), id: \.offset) { _, line in Text(String(line)).font(.caption).foregroundStyle(.secondary) }
                    if !detail.ratings.isEmpty && session.choices.kind != "episode" {
                        Toggle("Add the TMDB age ratings (\(detail.ratings.prefix(6).joined(separator: ", ")))", isOn: $session.choices.addRatings)
                            .font(.caption)
                    }
                }
            } else if session.loadingDetails.contains(candidate.id) {
                HStack { ProgressView().controlSize(.mini); Text("Reading \(candidate.catalog)'s details…").font(.caption) }
            }
        }
        if reply.tvdbCredit {
            Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!).font(.caption)
        }
    }

    /// IDs that may be typed.
    @ViewBuilder
    private func idsSection(_ reply: LookUpSearchReply) -> some View {
        if !reply.typedIDs.isEmpty {
            GroupBox("Or type an ID") {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(reply.typedIDs) { item in
                        let text = Binding(get: { session.choices.typedIDs[item.provider] ?? item.current },
                                           set: { session.choices.typedIDs[item.provider] = $0 })
                        VStack(alignment: .leading, spacing: 2) {
                            TextField("\(item.provider.uppercased()) ID", text: text)
                                .accessibilityLabel("\(item.provider.uppercased()) ID")
                            if let problem = LookUpRules.typedIDProblem(text.wrappedValue, pattern: item.pattern, label: item.provider.uppercased()) {
                                Text(problem).font(.caption).foregroundStyle(.red)
                            }
                        }
                    }
                    // Only for a file that already has an EIDR (D-627).
                    if reply.typedIDs.contains(where: { $0.provider == "eidr" && !$0.current.isEmpty }) {
                        Picker("If the title is different, the old EIDR", selection: $session.choices.eidrChange) {
                            Text("Use the Settings choice").tag(String?.none)
                            ForEach(EIDRChangeChoice.allCases) { Text($0.label).tag(String?.some($0.rawValue)) }
                        }
                    }
                }
                .padding(6)
            }
        }
    }

    /// Catalogue pictures and pictures chosen from files.
    private func picturesSection(_ reply: LookUpSearchReply) -> some View {
        GroupBox("Pictures") {
            VStack(alignment: .leading, spacing: 6) {
                let offered = Set(LookUpRules.pickedCandidates(reply: reply, choices: session.choices).flatMap { session.details[$0.id]?.artwork.keys.map { $0 } ?? [] })
                Toggle("Download the catalogue's pictures" + (offered.isEmpty ? "" : " (\(offered.sorted().joined(separator: ", ")))"),
                       isOn: $session.choices.downloadArtwork)
                if !reply.localArtwork.isEmpty {
                    Text("Already beside the file: \(reply.localArtwork.joined(separator: ", ")). These are kept.").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(reply.artworkRoles) { role in
                    HStack {
                        Text(role.role).frame(width: 150, alignment: .leading)
                        if let path = session.choices.localArtwork[role.role] {
                            Text((path as NSString).lastPathComponent).lineLimit(1).truncationMode(.middle)
                            Button("Remove") { session.clearPicture(for: role.role) }
                        } else {
                            Button("Choose File…") { session.choosePicture(for: role) }.disabled(session.busy)
                            Text(role.formats).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel("Picture for \(role.role)")
                }
            }
            .padding(6)
        }
    }

    /// The FLAC removal and the seek previews.
    @ViewBuilder
    private func extrasSection(_ reply: LookUpSearchReply) -> some View {
        if reply.flac != nil || reply.previewsOffered {
            GroupBox("Extras") {
                VStack(alignment: .leading, spacing: 6) {
                    if let flac = reply.flac {
                        Toggle("Remove the FLAC copy of the sound (track \(flac.track)) and keep the ALAC one", isOn: $session.choices.removeFLAC)
                            .disabled(!flac.offered || !flac.toolsReady || session.busy)
                        if !flac.offered, let why = flac.reason { Text(why).font(.caption).foregroundStyle(.secondary) }
                        else if !flac.toolsReady { Text("Removing it needs Apple's Command Line Tools. Install them, or keep both tracks.").font(.caption).foregroundStyle(.orange) }
                    }
                    if reply.previewsOffered {
                        Toggle("Make seek previews (small pictures for scrubbing)", isOn: $session.choices.previews).disabled(session.busy)
                    }
                }
                .padding(6)
            }
        }
    }

    /// Where it is saved, and "always use these catalogues".
    private func saveSection(_ reply: LookUpSearchReply) -> some View {
        GroupBox("Save") {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text(session.choices.destination).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                        .accessibilityLabel("Save folder: \(session.choices.destination)")
                    Spacer()
                    Button("Choose Folder…") { session.chooseFolder() }.disabled(session.busy)
                }
                Text("A new folder named “\(reply.packageName)” is made there, holding the tagged copy and its extra files. Your file is not changed.")
                    .font(.caption).foregroundStyle(.secondary)
                Toggle("Always use these catalogues from now on", isOn: $session.choices.rememberCatalogues)
                    .disabled(session.busy)
                    .help("Saves the catalogues you chose here as the ones Look Up uses automatically (Settings, Catalogs).")
            }
            .padding(6)
        }
    }

    /// The last message, and the worker's lines after a failure.
    @ViewBuilder
    private var messageArea: some View {
        if let message = session.message {
            Text(message).foregroundStyle(session.detailLines.isEmpty ? Color.secondary : Color.red).fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(message)
        }
        if !session.detailLines.isEmpty {
            DisclosureGroup("Show Details") {
                Text(session.detailLines.joined(separator: "\n")).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        if session.reply == nil && session.phase == .idle {
            Button("Try Again") { session.search() }
        }
        if case .saved(let path) = session.phase {
            Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
        }
    }

    /// Close (Escape), Stop while working, and Save.
    private var buttons: some View {
        HStack {
            Button("Close", action: close).keyboardShortcut(.cancelAction)
            if let words = session.saveCheck.reason, session.reply != nil, session.phase == .ready {
                Text(words).font(.caption).foregroundStyle(.secondary).lineLimit(2)
            }
            Spacer()
            if session.busy { ProgressView().controlSize(.small) }
            Button("Stop") { session.stop() }.disabled(!session.busy)
                .help("Ends the search or the save. A save removes its unfinished copy.")
            Button("Save Tagged Copy") { session.save() }
                .keyboardShortcut(.defaultAction)
                .disabled(session.phase != .ready || session.saveCheck != .ready)
        }
    }
}
