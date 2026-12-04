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

    /// The folders of the sessions that are open now: the sweep never removes one of these, however old (a tab left open
    /// for days still needs its pictures).
    private final class OpenFolders: @unchecked Sendable {
        private let lock = NSLock()
        private var names = Set<String>()
        func insert(_ name: String) { lock.lock(); names.insert(name); lock.unlock() }
        func remove(_ name: String) { lock.lock(); names.remove(name); lock.unlock() }
        func contains(_ name: String) -> Bool { lock.lock(); defer { lock.unlock() }; return names.contains(name) }
    }
    private static let open = OpenFolders()
    static func markOpen(_ id: UUID) { open.insert(id.uuidString) }
    static func markClosed(_ id: UUID) { open.remove(id.uuidString) }
    private static func isOpen(_ item: URL) -> Bool { open.contains(item.lastPathComponent) }

    /// Removes folders a crash left behind (older than a day), except those of open sessions.
    static func sweepOld() {
        let manager = FileManager.default
        guard let items = try? manager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.contentModificationDateKey]) else { return }
        for item in items where !isOpen(item) {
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

/// Settings, Pictures (D-129, D-131, D-133). The picture sizes can only be lowered from the owner's numbers; the worker clamps
/// whatever it is sent, so a hand-edited preference cannot raise them.
enum PictureSettings {
    static let coverKey = "pictureCoverSide"
    static let chapterKey = "pictureChapterSide"
    static let barsKey = "pictureOfferBlackBars"
    static let locationKey = "pictureKeepLocation"
    static let coverCeiling = 5000, coverFloor = 600
    static let chapterCeiling = 2160, chapterFloor = 640

    private static func side(_ key: String, floor: Int, ceiling: Int) -> Int {
        let stored = UserDefaults.standard.object(forKey: key) as? Int ?? ceiling
        return min(max(stored, floor), ceiling)
    }
    static var coverSide: Int { side(coverKey, floor: coverFloor, ceiling: coverCeiling) }
    static var chapterSide: Int { side(chapterKey, floor: chapterFloor, ceiling: chapterCeiling) }
    static var offerBars: Bool { UserDefaults.standard.object(forKey: barsKey) as? Bool ?? true }
    static var keepLocation: Bool { UserDefaults.standard.bool(forKey: locationKey) }

    /// What the worker is told, as MEEDYA_COVER_SIDE and the rest.
    static var environment: [String: String] {
        ["MEEDYA_COVER_SIDE": String(coverSide), "MEEDYA_CHAPTER_SIDE": String(chapterSide),
         "MEEDYA_KEEP_LOCATION": keepLocation ? "1" : "0", "MEEDYA_OFFER_BARS": offerBars ? "1" : "0"]
    }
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

    /// Where the chapter a picture was asked for is now. The list can change while the helper works (a chapter added or
    /// removed above it), so the chapter is found again by its UID, never by its old position. Says so, and returns nil,
    /// when it is gone.
    private func stillThere(_ uid: UInt64, was path: ChapterPath) -> ChapterPath? {
        let found = uid == 0 ? (document.exists(path) ? path : nil) : document.path(ofChapter: uid)
        if let found, isEditable(found) { return found }
        message = "The chapter was changed or removed while its picture was being made, so no picture was set."
        messageIsError = true
        return nil
    }

    /// Take the shown picture of the video as the chapter's picture (the frame is found by its number, D-127).
    func grabPicture(frame: Int, for path: ChapterPath) async {
        guard !locked, !picturesWorking, hasVideo, isEditable(path), !path.isEdition else { return }
        picturesWorking = true
        defer { picturesWorking = false }
        let uid = document.chapter(at: path)?.uid ?? 0
        let job = ChapterPictureJob(path: source.path, frame: frame, image: nil, pictureFolder: pictureFolder.path, hasVideo: true)
        do {
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            guard let target = stillThere(uid, was: path) else { return }
            setPicture(reply.picture, at: target, name: "Use Frame as Chapter Picture")
            message = "Picture set for \(chapterLabel(target))."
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
        let uid = document.chapter(at: path)?.uid ?? 0
        let job = ChapterPictureJob(path: source.path, frame: nil, image: file.path, pictureFolder: pictureFolder.path, hasVideo: hasVideo)
        do {
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            guard let target = stillThere(uid, was: path) else { return }
            setPicture(reply.picture, at: target, name: "Choose Chapter Picture")
            message = (["Picture set for \(chapterLabel(target))."] + (reply.details ?? [])).joined(separator: " ")
            messageIsError = false
        } catch {
            message = "No picture was set: \(error.localizedDescription)"
            messageIsError = true
        }
    }

    /// The picture formats the app accepts (D-130): PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP. AVIF and JPEG XL are listed
    /// only when this macOS knows the type; the worker still checks the file's first bytes and asks the picture helper what
    /// this Mac can read, so a renamed file or a format this Mac cannot read gets a plain refusal.
    static var acceptedPictureTypes: [UTType] {
        [.jpeg, .png, .heic, .heif, .webP, .svg, UTType("public.avif"), UTType("public.jpeg-xl")].compactMap { $0 }
    }

    /// The open panel for a chapter picture (PNG, JPEG, SVG, AVIF, HEIC, JPEG XL, WebP).
    func chooseImage(for path: ChapterPath) {
        let panel = NSOpenPanel()
        panel.title = "Choose a chapter picture"
        panel.message = "PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP pictures are accepted. Pictures larger than 2160 pixels on the longest side are made smaller."
        panel.allowedContentTypes = ChapterSession.acceptedPictureTypes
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
        let sent = document
        var job = ChapterModifyJob(document: sent, action: "first-frames", edition: max(selection?.edition ?? 0, 0), path: [])
        job.source = source.path
        job.pictureFolder = pictureFolder.path
        do {
            let reply: ChapterModifyReply = try await ChapterWorker.call(ChapterModifyReply.self, script: script,
                                                                        mode: "--modify-chapters", job: job, owner: self)
            // Only the new pictures are taken from the reply, by chapter UID, and only for chapters that had none when the
            // job was sent and still have none: anything typed while the helper worked is kept as it is.
            var wanted: [(uid: UInt64, picture: ChapterPicture)] = []
            for path in reply.document.allPaths where !path.isEdition {
                guard let theirs = reply.document.chapter(at: path), theirs.uid != 0, let picture = theirs.picture,
                      let mine = sent.path(ofChapter: theirs.uid), sent.chapter(at: mine)?.picture == nil else { continue }
                wanted.append((theirs.uid, picture))
            }
            change("Use First Frame for the Others") { document in
                for item in wanted {
                    guard let target = document.path(ofChapter: item.uid), document.chapter(at: target)?.picture == nil else { continue }
                    _ = document.update(target) { $0.picture = item.picture }
                }
            }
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
        .frame(minWidth: 160, idealWidth: 160, maxWidth: 300)
        .aspectRatio(1.6, contentMode: .fit)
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


extension ChapterSession {
    /// Look for black bars on a chapter's picture. Nothing is changed: when there is something to offer the sheet shows the
    /// picture before and after, and only "Remove Bars" there changes the chapter (D-133).
    func findBlackBars(at path: ChapterPath) async {
        guard !locked, !picturesWorking, isEditable(path), !path.isEdition,
              let chapter = document.chapter(at: path), let picture = chapter.picture else { return }
        picturesWorking = true
        defer { picturesWorking = false }
        let uid = chapter.uid
        do {
            let reply: ChapterBarsReply = try await ChapterWorker.call(
                ChapterBarsReply.self, script: script, mode: "--chapter-bars",
                job: ChapterBarsJob(pictureFolder: pictureFolder.path, picture: picture), owner: self)
            guard let offer = reply.offer else {
                message = "No black bars were found above and below, or on both sides of, this chapter's picture."
                messageIsError = false
                return
            }
            barsPreview = BarsPreview(path: path, uid: uid, offer: offer)
        } catch {
            message = "Black bars could not be looked for: \(error.localizedDescription)"
            messageIsError = true
        }
    }

    /// "Remove Bars" in the sheet: the cropped picture becomes the chapter's picture (one undo step).
    func removeBars(_ preview: BarsPreview) {
        barsPreview = nil
        guard let target = stillThere(preview.uid, was: preview.path) else { return }
        setPicture(preview.offer.after, at: target, name: "Remove Black Bars")
        message = "Black bars removed from the picture of \(chapterLabel(target))."
        messageIsError = false
    }

    /// "Keep as It Is" (the default button): nothing changes.
    func keepBars() { barsPreview = nil }
}

/// The before-and-after sheet of the black-bar offer. "Keep as It Is" is the default button.
struct BlackBarsSheet: View {
    @ObservedObject var session: ChapterSession
    let preview: BarsPreview

    private func panel(_ title: String, _ picture: ChapterPicture) -> some View {
        VStack(spacing: 6) {
            Text(title).font(.headline)
            if let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                // The picture is drawn inside a clear box of flexible size, so its own size never decides the size of the sheet.
                Color.clear
                    .frame(minWidth: 1, idealWidth: 1, maxWidth: .infinity, minHeight: 150, idealHeight: 150, maxHeight: .infinity)
                    .overlay(Image(nsImage: image).resizable().scaledToFit().border(Color.secondary.opacity(0.4)))
            } else {
                Text("This picture cannot be shown.").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Text("\(picture.width) × \(picture.height) pixels").font(.callout).foregroundStyle(.secondary)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Remove Black Bars").font(.title3.bold())
            Text(preview.offer.text)
            HStack(alignment: .top, spacing: 20) {
                panel("Before", preview.offer.before)
                panel("After", preview.offer.after)
            }
            .frame(maxHeight: .infinity)
            Text("Dark pictures can look like bars, so nothing is cropped unless you choose Remove Bars.")
                .font(.callout).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Remove Bars") { session.removeBars(preview) }
                Button("Keep as It Is") { session.keepBars() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        // Resizable (D-136): the two pictures take the spare room. The minimum is the old fixed width; the height is what the content needs.
        .resizableSheet(minWidth: 780, minHeight: 560, autosaveName: "blackBars")
    }
}
