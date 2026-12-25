// What the cover picture row decides and says, with no window code (D-544, #705, J17).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: CoverPicture.swift draws the row and talks to the worker; this file holds the choice the draft keeps, the request
// sent with the metadata edits, the answer of --cover-read, and the plain-English sentences and checks, so a test can run them.

// Foundation: Data, URL and JSON. CoreGraphics: CGFloat.
import CoreGraphics
import Foundation

/// What the person wants done to the cover picture when the changes are saved.
enum CoverChoice: Equatable {
    /// Leave the cover as the file has it (the default).
    case keep
    /// Take the cover out of the file.
    case remove
    /// Use this picture file instead.
    case replace(path: String)

    /// True when saving would change the cover, so the save buttons count it as an edit.
    var isChange: Bool { self != .keep }

    /// What the worker is sent, or nil for no change (the key is then left out).
    var request: CoverRequest? {
        switch self {
        case .keep: return nil
        case .remove: return CoverRequest(action: "remove", path: nil)
        case .replace(let path): return CoverRequest(action: "replace", path: path)
        }
    }
}

/// The cover part of the --metadata-edit JSON.
struct CoverRequest: Encodable, Equatable {
    // "remove" or "replace".
    let action: String
    // The picture file for "replace"; absent for "remove".
    let path: String?
}

/// What --cover-read says about the file's own cover. Every part may be missing from an older worker.
struct CoverReading: Decodable, Equatable {
    // True when the file holds a cover picture.
    let present: Bool
    // "front picture" (MP4, MOV) or "attached cover" (MKV); nil when none.
    let kind: String?
    // How many pictures the file holds.
    let count: Int
    // "jpeg" or "png" when known.
    let type: String?
    // Size from the picture's header, when known.
    let width: Int?
    let height: Int?
    // Size of the picture in bytes.
    let bytes: Int
    // A small preview file (inside a temporary folder), or nil.
    let path: String?
    // The temporary folder that holds the preview; the app deletes it once the picture is loaded.
    let folder: String?
    // A plain sentence when the picture is too large or unsafe to show, else nil.
    let refused: String?
}

/// The words and checks of the cover row, with no window code, so a test can run them.
enum CoverRules {
    /// The longest preview side the row draws, in points.
    static let previewSide: CGFloat = 160

    /// A short size in plain words: "240 KB", "1.5 MB".
    static func sizeText(_ bytes: Int) -> String {
        if bytes >= 1_000_000 { return String(format: "%.1f MB", Double(bytes) / 1_000_000) }
        if bytes >= 1_000 { return "\(Int((Double(bytes) / 1_000).rounded())) KB" }
        return "\(bytes) bytes"
    }

    /// What the file's cover is, in one line.
    /// - Parameter reading: the answer of --cover-read, or nil while it has not come.
    static func summary(_ reading: CoverReading?) -> String {
        guard let reading else { return "Reading the cover picture…" }
        guard reading.present else { return "This file has no cover picture." }
        var parts: [String] = []
        parts.append((reading.kind ?? "cover picture").prefix(1).uppercased() + (reading.kind ?? "cover picture").dropFirst())
        if let width = reading.width, let height = reading.height { parts.append("\(width) × \(height)") }
        if let type = reading.type { parts.append(type.uppercased()) }
        if reading.bytes > 0 { parts.append(sizeText(reading.bytes)) }
        var line = parts.joined(separator: ", ")
        if reading.count > 1 { line += ". The file holds \(reading.count) pictures; the first is shown." }
        return line
    }

    /// The few words a queued save lists for the cover, or nil when the cover is kept.
    static func queueNote(_ choice: CoverChoice) -> String? {
        switch choice {
        case .keep: return nil
        case .remove: return "Cover picture removed"
        case .replace(let path): return "Cover picture replaced by “\((path as NSString).lastPathComponent)”"
        }
    }

    /// What will happen to the cover when the changes are saved, or nil for nothing.
    static func pendingNote(_ choice: CoverChoice) -> String? {
        switch choice {
        case .keep: return nil
        case .remove: return "The cover picture will be removed when you save."
        case .replace(let path): return "“\((path as NSString).lastPathComponent)” will become the cover picture when you save."
        }
    }

    /// Why a picture file cannot be the cover, in plain words, or nil when it looks fine. The worker checks again when saving.
    /// - Parameters:
    ///   - name: the file's name (its ending says PNG or JPEG).
    ///   - header: the first bytes of the file (at least 8).
    ///   - size: the picture's width and height from its header, or nil when they could not be read.
    ///   - byteCount: the file's size in bytes.
    ///   - limit: the longest side allowed in pixels (Settings, Pictures).
    static func problem(name: String, header: Data, size: (width: Int, height: Int)?, byteCount: Int64, limit: Int) -> String? {
        let ending = (name as NSString).pathExtension.lowercased()
        // The kinds a cover may be.
        guard ["png", "jpg", "jpeg"].contains(ending) else {
            return "This kind of picture is not supported. Choose a PNG or JPEG file."
        }
        guard byteCount > 0 else { return "That file is empty." }
        // The file must really be what its ending says.
        let isPNG = header.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        let isJPEG = header.starts(with: [0xFF, 0xD8])
        guard isPNG || isJPEG else { return "That file is not a PNG or JPEG picture, or it is damaged." }
        guard let size, size.width > 0, size.height > 0 else { return "That picture could not be read. It may be damaged." }
        if max(size.width, size.height) > limit {
            return "That picture is too large (\(size.width) × \(size.height) pixels). The longest side may be \(limit) pixels; "
                + "you can change the limit in Settings, Pictures."
        }
        return nil
    }

    /// True when a preview folder the worker made is ours to delete: a `meedya-preview-` folder inside the temporary folder.
    static func isOurPreviewFolder(_ folder: URL, temporary: URL = FileManager.default.temporaryDirectory) -> Bool {
        let place = folder.standardizedFileURL.resolvingSymlinksInPath()
        let base = temporary.standardizedFileURL.resolvingSymlinksInPath()
        return place.lastPathComponent.hasPrefix("meedya-preview-") && place.deletingLastPathComponent().path == base.path
    }
}
