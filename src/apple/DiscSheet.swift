// The "Save from a Disc" sheet: choose a disc, read it, show its versions and angles, and add the ticked ones to the queue (D-469, D-475, D-476, D-483).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// What this file is for: the person opens a disc, a disc image (ISO) or a disc folder (File ▸ Open Disc or Disc Image…, a drop, or Open With).
// The sheet lists what the disc can play from start to end ("versions") and its camera angles, lets the person tick what to save, and adds
// ordinary jobs to the queue; nothing runs until Run Queue. The scene list (DiscScenePicker.swift) is shown inside this same sheet.
//
// How it fits: DiscSheetModel.swift holds the state, DiscEngine.swift asks the helper, DiscModel.swift holds the rules. The app never
// mounts a disc: the helper does it for each command and lets it go before it exits. No advice about protected discs is given: the
// helper's own sentence is shown, nothing else.

// SwiftUI draws the sheet; AppKit (through SwiftUI) supplies NSImage for the pictures.
import SwiftUI

// MARK: - Small views shared by the sheet and the scene list

/// A small picture of a disc scene, or the words "No picture" while there is none. The picture is hidden from VoiceOver (the row's text says what it is).
struct DiscPicture: View {
    // The picture file, when the helper has made it.
    let url: URL?
    // Why there is none, when the helper said.
    let error: String?
    // The size to draw at.
    let width: CGFloat
    let height: CGFloat
    // The picture, read away from drawing.
    @State private var image: NSImage?

    var body: some View {
        ZStack {
            Rectangle().fill(Color.secondary.opacity(0.15))
            if let image { Image(nsImage: image).resizable().scaledToFit() }
            else { Text("No picture").font(.caption2).foregroundStyle(.secondary) }
        }
        .frame(width: width, height: height)
        .help(error ?? "")
        .accessibilityHidden(true)
        // Reads the small file when the picture arrives; restarts if the file changes.
        .task(id: url) {
            guard let url else { image = nil; return }
            let data = await Task.detached(priority: .utility) { try? Data(contentsOf: url) }.value
            image = data.flatMap { NSImage(data: $0) }
        }
    }
}

/// Free space where the files would be saved, read away from the window so a slow drive cannot stall a redraw.
private struct DiscFreeSpace: View {
    // The folder; nil shows nothing.
    let folder: URL?
    // The latest text, such as "412 GB free".
    @State private var text: String?

    var body: some View {
        Group {
            if let text { Text("· " + text).font(.caption).foregroundStyle(.secondary).fixedSize() }
        }
        // Runs when the folder changes and then every half minute; SwiftUI cancels it when the view goes away.
        .task(id: folder) {
            text = nil
            while !Task.isCancelled {
                let path = folder?.path
                text = await Task.detached(priority: .utility) { Self.read(path) }.value
                try? await Task.sleep(nanoseconds: 30_000_000_000)
            }
        }
    }

    /// The free space of the file system holding `path`, as text; nil on any failure.
    private nonisolated static func read(_ path: String?) -> String? {
        guard let path, let bytes = (try? FileManager.default.attributesOfFileSystem(forPath: path))?[.systemFreeSize] as? NSNumber else { return nil }
        return ByteCountFormatter.string(fromByteCount: bytes.int64Value, countStyle: .file) + " free"
    }
}

// MARK: - The sheet

/// The sheet's shell: the title, the part for the current phase, and the closing rules.
struct DiscSheet: View {
    // The sheet's own state.
    @StateObject private var model: DiscSheetModel
    // Closes the sheet.
    let close: () -> Void

    /// Build the sheet.
    /// - Parameters:
    ///   - opening: what opened it (a URL, or nil to start at the chooser).
    ///   - script: the helper script inside the app.
    ///   - host: the main window's side of the queue.
    ///   - close: called to dismiss the sheet.
    init(opening: DiscOpening, script: URL, host: DiscQueueHost, close: @escaping () -> Void) {
        let made = DiscSheetModel(opening: opening, script: script, host: host)
        made.close = close
        _model = StateObject(wrappedValue: made)
        self.close = close
    }

    /// Stops the helper, deletes the pictures and closes. Nothing is queued.
    private func finish() {
        model.stop()
        close()
    }

    /// The title for the phase.
    private var title: String { (model.phase == .scenes || model.phase == .checking) ? "Choose Scenes" : "Save from a Disc" }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title).font(.title3.bold())
            switch model.phase {
            case .choosing: chooseView
            case .listing: listingView
            case .refused(let sentence): refusedView(sentence)
            case .ready: DiscVersionList(model: model, finish: finish)
            case .scenes, .checking: DiscScenePicker(model: model)
            }
        }
        .padding(20)
        // Escape and a click outside do nothing while the path is being checked.
        .interactiveDismissDisabled(model.phase == .checking)
        // Resizable (D-136); the lists take the spare room.
        .resizableSheet(minWidth: 780, minHeight: 560, autosaveName: "discSheet")
        // Starts reading when the sheet opens; the task ends when the sheet closes.
        .task { await model.start() }
        // Every way of closing lets the disc go and removes the pictures.
        .onDisappear { model.stop() }
    }

    // MARK: Choose

    /// The first screen: discs in drives, and a button for an image or folder.
    private var chooseView: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Choose a disc, a disc image (ISO) or a disc folder (a folder that holds VIDEO_TS or BDMV).")
                .fixedSize(horizontal: false, vertical: true)
            Text("Discs in drives").font(.headline)
            if model.discsInDrives.isEmpty {
                Text("No disc is in a drive.").foregroundStyle(.secondary)
            } else {
                ForEach(model.discsInDrives, id: \.name) { disc in
                    HStack {
                        Text("\(disc.name) (\(disc.kind))")
                        Spacer()
                        Button("Open") { Task { await model.openMounted(name: disc.name) } }
                            .accessibilityLabel("Open \(disc.name)")
                    }
                }
            }
            Button("Choose Disc Image or Folder…") { Task { await model.chooseDiscFromPanel() } }
            if !model.message.isEmpty { Text(model.message).foregroundStyle(.red).textSelection(.enabled) }
            Spacer()
            Divider()
            HStack {
                Spacer()
                Button("Cancel", action: finish).keyboardShortcut(.cancelAction)
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    // MARK: Listing

    /// Shown while the helper reads the disc.
    private var listingView: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                ProgressView().accessibilityLabel("Reading the disc")
                Text("Reading the disc…")
            }
            Text("A disc in a drive can take a while.").font(.callout).foregroundStyle(.secondary)
            Spacer()
            Divider()
            HStack {
                Spacer()
                Button("Cancel", action: finish).keyboardShortcut(.cancelAction).help("Stop reading the disc and close.")
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    // MARK: Refused

    /// The helper's own sentence, and nothing else.
    /// - Parameter sentence: why the disc cannot be offered.
    private func refusedView(_ sentence: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(sentence).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            Spacer()
            Divider()
            HStack {
                Spacer()
                Button("Choose Another Disc…") { model.chooseAnother() }
                Button("Done", action: finish).keyboardShortcut(.defaultAction)
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }
}

// MARK: - The list of versions and angles

/// The ready screen: one row for each distinct version, then format, folder, names and the buttons.
struct DiscVersionList: View {
    // The sheet's state.
    @ObservedObject var model: DiscSheetModel
    // Closes the sheet without queueing anything.
    let finish: () -> Void

    /// The header: the disc's name, its kind and what was opened, then the disc's own notes.
    private var header: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let listing = model.listing {
                Text("\(listing.discName) · \(listing.kind == "dvd" ? "DVD-Video" : "Blu-ray") · \(model.spec?.displayName ?? "")")
                    .lineLimit(1).truncationMode(.middle)
                ForEach(listing.description.notes + listing.description.warnings, id: \.self) { Text($0).font(.callout).foregroundStyle(.secondary) }
            }
        }
    }

    /// One version's row.
    /// - Parameter row: the version.
    private func versionRow(_ row: DiscVersionRow) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Toggle("Save Version \(row.number)", isOn: Binding(get: { model.isTicked(row.id) }, set: { model.setVersionTicked(row.id, $0) }))
                    .toggleStyle(.checkbox)
                    .disabled(!row.canSaveAsListed)
                    .accessibilityLabel("Save Version \(row.number)")
                    .help(row.canSaveAsListed ? "Save this version as one file." : row.problems.joined(separator: " "))
                Text(row.discLabel).foregroundStyle(.secondary)
                Text(DiscRules.clock(row.seconds))
                Text("\(row.chapterCount) chapter\(row.chapterCount == 1 ? "" : "s")").foregroundStyle(.secondary)
                if row.mayChoose {
                    Text("May choose scenes").font(.caption.bold()).padding(.horizontal, 6).padding(.vertical, 2)
                        .background(Capsule().fill(Color.accentColor.opacity(0.2)))
                        .help(row.mayChooseReasons.joined(separator: " ") + " The straight path is listed. Choose Scenes… lets you build your own path.")
                }
                Spacer()
                Button("Choose Scenes…") { model.openScenes(row.id) }
                    .disabled(!(model.listing?.scenePool.offered ?? false))
                    .help((model.listing?.scenePool.offered ?? false) ? "Build your own path of scenes from this disc." : (model.listing?.scenePool.reason ?? "This disc does not offer scenes to choose."))
                    .accessibilityLabel("Choose scenes for Version \(row.number)")
            }
            if row.angles > 1 {
                HStack(spacing: 8) {
                    Text("Angles:").foregroundStyle(.secondary)
                    ForEach(1...row.angles, id: \.self) { angle in
                        Toggle("\(angle)", isOn: Binding(get: { (model.ticks[row.id] ?? []).contains(angle) }, set: { model.setAngleTicked(row.id, angle: angle, $0) }))
                            .toggleStyle(.checkbox)
                            .disabled(!row.canSaveAsListed)
                            .accessibilityLabel("Angle \(angle) of Version \(row.number)")
                    }
                }
                .padding(.leading, 22)
            }
            VStack(alignment: .leading, spacing: 2) {
                if !row.duplicates.isEmpty { Text("Same as \(row.duplicates.joined(separator: ", "))") }
                ForEach(row.shares, id: \.self) { Text($0) }
                if !row.leftOut.isEmpty { Text("Left out: \(row.leftOut.joined(separator: ", "))") }
            }
            .font(.callout).foregroundStyle(.secondary).padding(.leading, 22)
            // Problems are words in red, never colour alone.
            ForEach(row.problems, id: \.self) { Text("Problem: \($0)").font(.callout).foregroundStyle(.red).padding(.leading, 22) }
        }
        .padding(.vertical, 6)
        // One group for VoiceOver, so each control is read with its version.
        .accessibilityElement(children: .contain)
    }

    /// The format, folder and names below the list.
    private var options: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Picker("Format", selection: $model.format) {
                    Text("MKV").tag("mkv")
                    Text("MP4").tag("mp4")
                    Text("MOV").tag("mov")
                }
                .pickerStyle(.segmented).frame(maxWidth: 260)
                .accessibilityLabel("Format of the saved files")
            }
            if model.format != "mkv" && model.tickedHasPictureSubtitles {
                // MP4 can keep the original pictures, so the person chooses (D-547); this choice is the disc job's own (D-518).
                if model.format == "mp4" {
                    HStack {
                        Picker(DVDSubtitleChoice.label, selection: Binding(
                            // nil follows Settings, shown as "setting".
                            get: { model.dvdSubtitles ?? "setting" },
                            set: { model.dvdSubtitles = $0 == "setting" ? nil : $0 })) {
                            Text("Use setting (\(DVDSubtitleChoice.title(DVDSubtitleChoice.setting())))").tag("setting")
                            ForEach(DVDSubtitleChoice.all, id: \.self) { Text(DVDSubtitleChoice.title($0)).tag($0) }
                        }
                        .accessibilityLabel(DVDSubtitleChoice.label)
                        .frame(maxWidth: 420)
                        OptionInfoButton(entry: OptionText.dvdSubtitles)
                    }
                }
                Text(DVDSubtitleChoice.summary)
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            HStack(alignment: .firstTextBaseline) {
                Text("Save to:")
                if model.canSaveBeside {
                    Picker("Save to", selection: $model.saveBeside) {
                        Text(model.spec.map { if case .iso = $0 { return "Beside the disc image" } else { return "Beside the disc folder" } } ?? "Beside the disc").tag(true)
                        Text("In this folder:").tag(false)
                    }
                    .pickerStyle(.radioGroup).labelsHidden()
                    .accessibilityLabel("Where to save the files")
                } else {
                    Text("In this folder:")
                }
                Text(model.folder?.path ?? "No folder chosen").lineLimit(1).truncationMode(.middle).foregroundStyle(.secondary)
                Button("Choose…") { model.chooseFolder() }.accessibilityLabel("Choose the folder to save in")
                DiscFreeSpace(folder: model.folder)
            }
            Text("While a file is made, the drive needs room for up to three times its size. Each job checks this before it copies anything and saves nothing if there is not enough room.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let problem = model.folderProblem { Text("Problem: \(problem)").foregroundStyle(.red).textSelection(.enabled) }
            let names = model.plannedVersionNames
            if !names.isEmpty {
                Text("Will be saved as:").font(.callout.bold())
                ForEach(Array(names.enumerated()), id: \.offset) { _, item in
                    VStack(alignment: .leading, spacing: 0) {
                        Text(item.plan.name).textSelection(.enabled)
                        if let note = item.plan.note { Text(note).font(.caption).foregroundStyle(.secondary) }
                        ForEach(item.plan.errors, id: \.self) { Text("Problem: \($0)").font(.caption).foregroundStyle(.red) }
                    }
                }
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(model.rows) { row in
                        versionRow(row)
                        Divider()
                    }
                }
                .padding(.trailing, 8)
            }
            .frame(maxHeight: .infinity)
            options
            if !model.message.isEmpty { Text(model.message).foregroundStyle(.red).textSelection(.enabled).fixedSize(horizontal: false, vertical: true) }
            Divider()
            HStack {
                if !model.canAddNow { Text("A job is running from a tab. Wait for it to finish.").font(.callout).foregroundStyle(.secondary) }
                Spacer()
                Button("Cancel", action: finish).keyboardShortcut(.cancelAction)
                Button("Add to Queue") { model.addVersions() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!model.canAddVersions)
                    .help(model.canAddNow ? "Add the ticked versions to the queue. Nothing runs until you press Run Queue." : "A job is running from a tab. Wait for it to finish.")
            }
        }
    }
}
