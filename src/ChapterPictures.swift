// Chapter pictures in the chapter editor: the picture folder, thumbnails, the details section, and the actions (D-126, D-127).
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The folder of one editor session where the chapter pictures live as `<sha256>.jpg`. The worker describes a picture by
/// its digest and reads the file again before using it; the folder goes away with the session.
enum ChapterPictureFolder {
    static var root: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("MeedyaMuxer/ChapterPictures", isDirectory: true)
    }

    static func make(for id: UUID) -> URL { root.appendingPathComponent(id.uuidString, isDirectory: true) }

    /// Removes folders a crash left behind (older than a day).
    static func sweepOld() {
        let manager = FileManager.default
        guard let items = try? manager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.contentModificationDateKey]) else { return }
        for item in items {
            let date = (try? item.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
            if let date, Date().timeIntervalSince(date) > 86_400 { try? manager.removeItem(at: item) }
        }
    }
}

/// Small pictures for the tree and the details, read once from the picture folder.
enum ChapterThumbnails {
    private static let cache = NSCache<NSString, NSImage>()

    static func image(folder: URL, picture: ChapterPicture) -> NSImage? {
        let key = picture.sha256 as NSString
        if let found = cache.object(forKey: key) { return found }
        guard let image = NSImage(contentsOf: folder.appendingPathComponent("\(picture.sha256).jpg")) else { return nil }
        cache.setObject(image, forKey: key)
        return image
    }
}

/// Where the setting that adds first-frame pictures at a save is kept (Settings, Chapters).
enum ChapterPictureSettings {
    static let automaticKey = "ChapterAutomaticPictures"
    static let showKey = "ChapterShowPictures"
    static var automatic: Bool { UserDefaults.standard.bool(forKey: automaticKey) }
    static var showColumn: Bool { UserDefaults.standard.object(forKey: showKey) as? Bool ?? true }
}

/// "Make MP4 and MOV files web-optimised" (Settings, Remuxing; D-116). On unless switched off. The main worker launch and
/// the chapter helper launch both pass it to the worker as MEEDYA_WEB_OPTIMISED (the worker treats a missing value as on).
enum WebOptimisedSetting {
    static let key = "webOptimisedQuickTime"
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
}

extension ChapterSession {
    /// MP4, M4A, M4V, MOV and MP3 hold chapter pictures; MKV, WebM, FLAC and Ogg do not (D-126).
    var holdsPictures: Bool { ["mp4", "m4a", "m4v", "mov", "mp3"].contains(output) }

    /// Only the first set's top-level chapters of a file with pictures can take an automatic first-frame picture.
    var canTakeFrames: Bool { hasVideo && !locked && !busy }

    private func chapterLabel(_ path: ChapterPath) -> String {
        "chapter \(path.chapter.map { String($0 + 1) }.joined(separator: ".")), \(displayName(path))"
    }

    /// Give a chapter a picture, or take it away. One undo step.
    func setPicture(_ picture: ChapterPicture?, at path: ChapterPath, name: String) {
        guard !path.isEdition, isEditable(path) else { return }
        change(name) { $0.update(path) { $0.picture = picture } }
    }

    func removePicture(at path: ChapterPath) { setPicture(nil, at: path, name: "Remove Chapter Picture") }

    /// Take the shown picture of the video as the chapter's picture (the frame is found by its number, D-127).
    func grabPicture(frame: Int, for path: ChapterPath) async {
        guard !locked, !picturesWorking, hasVideo, isEditable(path), !path.isEdition else { return }
        picturesWorking = true
        defer { picturesWorking = false }
        let job = ChapterPictureJob(path: source.path, frame: frame, image: nil, pictureFolder: pictureFolder.path, hasVideo: true)
        do {
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            setPicture(reply.picture, at: path, name: "Use Frame as Chapter Picture")
            message = "Picture set for \(chapterLabel(path))."
            messageIsError = false
        } catch {
            message = "No picture was set: \(error.localizedDescription)"
            messageIsError = true
        }
    }

    /// Use a picture file the person chose or dropped.
    func choosePicture(file: URL, for path: ChapterPath) async {
        guard !locked, !picturesWorking, isEditable(path), !path.isEdition else { return }
        picturesWorking = true
        defer { picturesWorking = false }
        let job = ChapterPictureJob(path: source.path, frame: nil, image: file.path, pictureFolder: pictureFolder.path, hasVideo: hasVideo)
        do {
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            setPicture(reply.picture, at: path, name: "Choose Chapter Picture")
            message = "Picture set for \(chapterLabel(path))."
            messageIsError = false
        } catch {
            message = "No picture was set: \(error.localizedDescription)"
            messageIsError = true
        }
    }

    /// The open panel for a chapter picture (JPEG, PNG, HEIC, TIFF, WebP).
    func chooseImage(for path: ChapterPath) {
        let panel = NSOpenPanel()
        panel.title = "Choose a chapter picture"
        panel.allowedContentTypes = [.jpeg, .png, .heic, .tiff, .webP]
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { await choosePicture(file: url, for: path) }
    }

    /// "Use Automatic Picture": drop the person's picture, so the first frame is added at the save (setting on).
    func useAutomatic(at path: ChapterPath) { setPicture(nil, at: path, name: "Use Automatic Picture") }

    func removeAllPictures() {
        change("Remove All Chapter Pictures") { document in
            for path in document.allPaths where !path.isEdition { _ = document.update(path) { $0.picture = nil } }
        }
    }

    /// "Use First Frame for the Others": the worker takes the frame at the start of each chapter that has no picture.
    func firstFramesForOthers() async {
        guard !locked, !picturesWorking, hasVideo else { return }
        picturesWorking = true
        defer { picturesWorking = false }
        var job = ChapterModifyJob(document: document, action: "first-frames", edition: max(selection?.edition ?? 0, 0), path: [])
        job.source = source.path
        job.pictureFolder = pictureFolder.path
        do {
            let reply: ChapterModifyReply = try await ChapterWorker.call(ChapterModifyReply.self, script: script,
                                                                        mode: "--modify-chapters", job: job, owner: self)
            let exact = document.takingTimes(from: reply.document) ?? reply.document
            change("Use First Frame for the Others") { $0 = exact }
        } catch {
            message = "No pictures were taken: \(error.localizedDescription)"
            messageIsError = true
        }
    }
}

/// A small picture in the tree: 24 points high, a dash when there is none, an "A" for an automatic one, a mark when the
/// output cannot keep it.
struct ChapterThumbnail: View {
    let session: ChapterSession
    let chapter: Chapter?

    var body: some View {
        Group {
            if let picture = chapter?.picture {
                ZStack(alignment: .topTrailing) {
                    if let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                        Image(nsImage: image).resizable().scaledToFit().frame(height: 24)
                    } else {
                        Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.red)
                    }
                    if picture.origin == "automatic" {
                        Text("A").font(.system(size: 8, weight: .bold)).padding(1).background(.thinMaterial, in: Capsule())
                    }
                }
                .overlay(alignment: .bottomLeading) {
                    if !session.holdsPictures {
                        Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 9)).foregroundStyle(.orange)
                            .help("Not kept in \(session.output.uppercased()) files: chapter pictures are listed as left out before saving.")
                    }
                }
                .accessibilityLabel(picture.spoken)
            } else if chapter != nil {
                Text("\u{2013}").foregroundStyle(.secondary).accessibilityLabel("No chapter picture")
            } else {
                Color.clear
            }
        }
        .frame(width: 44, height: 26, alignment: .leading)
    }
}

/// The "Picture" part of a chapter's details.
struct ChapterPictureSection: View {
    @ObservedObject var session: ChapterSession
    let path: ChapterPath
    let editable: Bool
    /// Takes the picture shown in the player now; nil when the player has none for this file.
    let useShownFrame: (() -> Void)?
    @State private var dropping = false

    var body: some View {
        let picture = session.document.chapter(at: path)?.picture
        Section("Picture") {
            HStack(alignment: .top, spacing: 12) {
                preview(picture)
                VStack(alignment: .leading, spacing: 6) {
                    if let picture {
                        Text(picture.sizeText).font(.callout)
                        Text(originText(picture)).font(.caption).foregroundStyle(.secondary)
                        if !session.holdsPictures {
                            Label("Not kept in \(session.output.uppercased()) files.", systemImage: "exclamationmark.triangle")
                                .font(.caption).foregroundStyle(.orange)
                        }
                    } else {
                        Text("No picture").foregroundStyle(.secondary)
                    }
                    HStack {
                        Button("Choose Image…") { session.chooseImage(for: path) }
                        if session.hasVideo {
                            Button("Use Frame at Marker") { useShownFrame?() }.disabled(useShownFrame == nil)
                                .help(useShownFrame == nil ? "Open the player on this file to use its shown picture." :
                                    "Use the picture shown in the player as this chapter's picture.")
                        }
                    }
                    HStack {
                        Button("Remove Picture") { session.removePicture(at: path) }.disabled(picture == nil)
                        if ChapterPictureSettings.automatic, session.hasVideo, let picture, picture.origin != "automatic" {
                            Button("Reset to Automatic") { session.useAutomatic(at: path) }
                                .help("Take this picture away, so that the first frame of the chapter is added when the file is saved.")
                        }
                    }
                }
            }
            .disabled(!editable || session.locked || session.picturesWorking)
            if session.picturesWorking { ProgressView().controlSize(.small) }
        }
    }

    @ViewBuilder private func preview(_ picture: ChapterPicture?) -> some View {
        ZStack {
            RoundedRectangle(cornerRadius: 6).fill(dropping ? Color.accentColor.opacity(0.25) : Color.secondary.opacity(0.12))
            if let picture, let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                Image(nsImage: image).resizable().scaledToFit().padding(2)
            } else {
                Image(systemName: "photo").font(.largeTitle).foregroundStyle(.secondary)
            }
        }
        .frame(width: 160, height: 100)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(picture?.spoken ?? "No chapter picture")
        .onDrop(of: [.fileURL], isTargeted: $dropping) { providers in
            session.dropPicture(providers, on: path)
        }
    }

    private func originText(_ picture: ChapterPicture) -> String {
        switch picture.origin {
        case "file": return picture.label.isEmpty ? "Chosen from a file" : "Chosen from \(picture.label)"
        case "frame": return "Taken from the video (\(picture.label))"
        case "automatic": return "Automatic: the first frame of the chapter"
        default: return "From the file"
        }
    }
}

extension ChapterSession {
    /// A picture file dropped on a row or on the preview. Returns true when a file was taken.
    func dropPicture(_ providers: [NSItemProvider], on path: ChapterPath) -> Bool {
        guard !path.isEdition, isEditable(path), !locked, let provider = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }) else { return false }
        provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
            var url: URL?
            if let data = item as? Data { url = URL(dataRepresentation: data, relativeTo: nil) }
            else if let direct = item as? URL { url = direct }
            guard let url else { return }
            Task { @MainActor in await self.choosePicture(file: url, for: path) }
        }
        return true
    }
}
