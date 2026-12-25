// The file's cover picture in the Metadata tab, with Replace… and Remove (D-544, #705, J17).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the worker's --cover-read PATH answers (MEEDYA_COVER_READ=<run token>:<json>) with a small preview of the
// file's own cover and its facts, read only through the picture safety checks (D-129, D-131). The Metadata tab shows that picture
// at the top of the file-level details. Replace… and Remove are kept in the draft as a CoverChoice and travel to the worker inside
// the same --metadata-edit JSON as every other change, as {"cover": {"action": ..., "path": ...}}; nothing is written until the
// person saves, and every size and safety rule is applied again by the worker. Works for MKV, MP4, M4V and MOV, in the
// original or in a copy, exactly as the buttons beside it do.

// AppKit: the file picker and pictures. SwiftUI: the row. ImageIO: reading a picture's size from its header only.
import AppKit
import ImageIO
import SwiftUI

/// Reads the file's cover with the worker and keeps what the row shows. One per window of the Metadata tab.
@MainActor
final class CoverPictureModel: ObservableObject {
    /// The worker's answer, or nil while it has not come or failed.
    @Published private(set) var reading: CoverReading?
    /// The picture, loaded into memory.
    @Published private(set) var image: NSImage?
    /// A plain sentence when the cover could not be read.
    @Published private(set) var failure: String?
    /// True while the worker is reading.
    @Published private(set) var loading = false
    /// The preview of the picture chosen for Replace…, if any.
    @Published private(set) var chosenImage: NSImage?
    /// A plain sentence when the chosen picture cannot be used.
    @Published var chosenProblem: String?

    // Stop for the read in progress.
    private var stop: SeparateStop?
    // Which read is the current one, so a late answer for an earlier file is ignored.
    private var generation = 0

    /// Starts reading the cover of a file. Any read in progress is stopped first.
    /// - Parameters:
    ///   - script: the worker script (nil when the app has none; the row then says it cannot read).
    ///   - source: the media file.
    func load(script: URL?, source: URL) {
        cancel()
        generation += 1
        let mine = generation
        reading = nil
        image = nil
        failure = nil
        chosenImage = nil
        chosenProblem = nil
        guard let script else { failure = "The cover picture could not be read: the helper is missing."; return }
        loading = true
        let hold = SeparateStop()
        stop = hold
        let token = EngineCall.newToken()
        Task {
            let reply = await EngineCall.run(script: script, arguments: ["--cover-read", source.path], name: "Cover read", token: token,
                                             withCatalogs: false, stop: hold)
            guard mine == generation else { return }
            loading = false
            stop = nil
            if reply.stopped { return }
            guard reply.status == 0, let data = EngineCall.answer("MEEDYA_COVER_READ", token: token, in: reply.lines),
                  let found = try? JSONDecoder().decode(CoverReading.self, from: data) else {
                failure = "The cover picture could not be read. " + (EngineCall.failureReason(in: reply.lines) ?? "See the Run Log.")
                return
            }
            reading = found
            // The picture is loaded into memory, and the worker's temporary folder is deleted at once.
            if let path = found.path { image = NSImage(contentsOfFile: path) }
            if let folder = found.folder { Self.deletePreview(folder: folder) }
        }
    }

    /// Stops a read in progress (the file changed or the tab closed).
    func cancel() {
        stop?.request()
        stop = nil
        loading = false
    }

    /// Deletes a preview folder the worker made, only when it really is one of ours.
    static func deletePreview(folder: String) {
        let url = URL(fileURLWithPath: folder, isDirectory: true)
        guard CoverRules.isOurPreviewFolder(url) else { return }
        try? FileManager.default.removeItem(at: url)
    }

    /// Checks a picture file the person chose, without decoding it: its ending, its first bytes and its size from the header.
    /// - Returns: the plain reason it cannot be the cover, or nil when it looks fine (the worker still checks when saving).
    static func check(file: URL) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: file) else { return "That file could not be opened." }
        defer { try? handle.close() }
        let header = (try? handle.read(upToCount: 16)) ?? Data()
        let bytes = ((try? FileManager.default.attributesOfItem(atPath: file.path))?[.size] as? NSNumber)?.int64Value ?? 0
        // The header-only read of the pixel size: ImageIO does not decode the picture for this.
        var size: (width: Int, height: Int)?
        if let source = CGImageSourceCreateWithURL(file as CFURL, nil),
           let facts = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
           let width = facts[kCGImagePropertyPixelWidth] as? Int, let height = facts[kCGImagePropertyPixelHeight] as? Int {
            size = (width, height)
        }
        return CoverRules.problem(name: file.lastPathComponent, header: header, size: size, byteCount: bytes, limit: PictureSettings.coverSide)
    }

    /// A small picture for a chosen file, made without decoding the whole picture.
    static func thumbnail(of file: URL, side: CGFloat = CoverRules.previewSide * 2) -> NSImage? {
        guard let source = CGImageSourceCreateWithURL(file as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: side,
                                        kCGImageSourceCreateThumbnailWithTransform: true]
        guard let cgImage = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        return NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height))
    }

    /// Asks the person for a picture and records the choice when it passes the checks; otherwise says why in `chosenProblem`.
    /// - Parameter choice: the draft's cover choice, set to `.replace` when the file is fine.
    func choosePicture(into choice: inout CoverChoice) {
        let panel = NSOpenPanel()
        panel.title = "Choose the cover picture"
        panel.message = "Choose a PNG or JPEG picture."
        panel.prompt = "Use as Cover"
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        guard panel.runModal() == .OK, let file = panel.url else { return }
        if let problem = Self.check(file: file) {
            chosenProblem = problem
            return
        }
        chosenProblem = nil
        chosenImage = Self.thumbnail(of: file)
        choice = .replace(path: file.path)
    }

    /// Forgets the chosen picture's preview and problem (Keep, or Remove).
    func clearChosen() {
        chosenImage = nil
        chosenProblem = nil
    }
}

/// The cover row at the top of the file-level details: the picture, what it is, and Replace… / Remove / Keep.
struct CoverPictureRow: View {
    // The model that read the cover.
    @ObservedObject var model: CoverPictureModel
    // The draft's choice.
    @Binding var choice: CoverChoice
    // Whether the editor is open (Replace… and Remove open it).
    let editing: Bool
    // Whether this file may be changed at all (false for a read-only file or while a task works).
    let canChange: Bool
    // Opens the editor, so Replace… and Remove can be used straight away. Returns false when it could not open (the status line says why).
    let beginEditing: () -> Bool

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            picture
            VStack(alignment: .leading, spacing: 6) {
                Text("Cover picture").font(.headline)
                Text(CoverRules.summary(model.reading)).font(.callout).fixedSize(horizontal: false, vertical: true)
                if let failure = model.failure {
                    Text(failure).font(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                }
                if let refused = model.reading?.refused {
                    Text(refused).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                if let problem = model.chosenProblem {
                    Text(problem).font(.caption).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Problem with the chosen picture: \(problem)")
                }
                if let note = CoverRules.pendingNote(choice) {
                    Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                HStack {
                    Button("Replace…") {
                        if !editing && !beginEditing() { return }
                        model.choosePicture(into: &choice)
                    }
                    .help("Choose a PNG or JPEG picture to use as the cover. Nothing changes until you save.")
                    .accessibilityLabel("Replace the cover picture")
                    Button("Remove") {
                        if !editing && !beginEditing() { return }
                        model.clearChosen()
                        choice = .remove
                    }
                    .disabled(model.reading?.present != true && choice == .keep)
                    .help("Take the cover picture out of the file. Nothing changes until you save.")
                    .accessibilityLabel("Remove the cover picture")
                    Button("Keep") {
                        model.clearChosen()
                        choice = .keep
                    }
                    .disabled(!choice.isChange)
                    .help("Leave the cover picture as the file has it.")
                    .accessibilityLabel("Keep the cover picture as it is")
                }
                .disabled(!canChange)
                if !canChange {
                    Text("This file's cover cannot be changed now.").font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.bottom, 4)
        .accessibilityElement(children: .contain)
    }

    /// The picture, the chosen replacement, or a placeholder.
    @ViewBuilder
    private var picture: some View {
        let shown: NSImage? = choice == .remove ? nil : (model.chosenImage ?? model.image)
        Group {
            if let shown {
                Image(nsImage: shown).resizable().scaledToFit()
            } else {
                ZStack {
                    RoundedRectangle(cornerRadius: 6).strokeBorder(.secondary.opacity(0.5), style: StrokeStyle(lineWidth: 1, dash: [4]))
                    if model.loading { ProgressView().controlSize(.small) }
                    else { Image(systemName: "photo").font(.title).foregroundStyle(.secondary) }
                }
            }
        }
        .frame(width: CoverRules.previewSide, height: CoverRules.previewSide)
        .accessibilityLabel(shown == nil ? "No cover picture" : "Cover picture")
    }
}
