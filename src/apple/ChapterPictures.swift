// Chapter pictures in the chapter editor: the picture folder, thumbnails, the details section, and the actions (D-126, D-127).
// Copyright © 2026 MWBM Partners. All rights reserved.

// AppKit: NSImage, NSOpenPanel and the other Mac window-system types (https://developer.apple.com/documentation/appkit/nsimage).
import AppKit
// SwiftUI: the views below (https://developer.apple.com/documentation/swiftui).
import SwiftUI
// UniformTypeIdentifiers: UTType names file kinds such as JPEG (https://developer.apple.com/documentation/uniformtypeidentifiers/uttype-swift.struct).
import UniformTypeIdentifiers

/// The folder of one editor session where the chapter pictures live as `<sha256>.jpg`. The worker describes a picture by
/// its digest and reads the file again before using it; the folder goes away with the session.
/// Role: a namespace (a caseless enum that is never instantiated) for the folder paths and the open-session list.
/// Used by ChapterSession (in ChapterEditor.swift), which calls make, markOpen and sweepOld when a session starts.
enum ChapterPictureFolder {
    /// The parent folder of every session's picture folder: Caches/MeedyaMuxer/ChapterPictures. A computed property, so
    /// it is worked out each time it is read. The Caches location means the system may also clear it, which is safe because
    /// the pictures are rebuilt from the file or the chosen image.
    static var root: URL {
        // The user's Caches folder: urls(for:in:) returns an array and the first entry is the one for this user. The appended path part (MeedyaMuxer/ChapterPictures) is this app's own picture area.
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            // The folder is named "MeedyaMuxer/ChapterPictures" inside this user's Caches folder, and is created when needed.
            .appendingPathComponent("MeedyaMuxer/ChapterPictures", isDirectory: true)
    }

    /// The picture folder of one editor session.
    /// - Parameter id: the session's identifier.
    /// - Returns: the folder's URL, named after the identifier. The URL is only worked out here; the folder is created
    ///   later by whoever first writes a picture into it.
    static func make(for id: UUID) -> URL { root.appendingPathComponent(id.uuidString, isDirectory: true) }

    /// The folders of the sessions that are open now: the sweep never removes one of these, however old (a tab left open
    /// for days still needs its pictures).
    /// Role: a lock-protected set of session-folder names. `@unchecked Sendable` tells the compiler to trust the lock,
    /// because the set is touched from the main thread and from the background sweep.
    private final class OpenFolders: @unchecked Sendable {
        // The lock that guards the set.
        private let lock = NSLock()
        // Names of the folders that belong to open sessions.
        private var names = Set<String>()
        /// Adds a name; the lock is held for the change and released straight after.
        func insert(_ name: String) { lock.lock(); names.insert(name); lock.unlock() }
        /// Removes a name under the lock.
        func remove(_ name: String) { lock.lock(); names.remove(name); lock.unlock() }
        /// Whether a name is in the set; defer releases the lock after the return value is worked out.
        func contains(_ name: String) -> Bool { lock.lock(); defer { lock.unlock() }; return names.contains(name) }
    }
    // The one shared list of open sessions' folder names.
    private static let open = OpenFolders()
    /// Marks a session's folder as in use, so the sweep leaves it.
    /// - Parameter id: the session's identifier.
    static func markOpen(_ id: UUID) { open.insert(id.uuidString) }
    /// Marks a folder by its name (a remux's own picture folder, see `preserve`) as in use, so the sweep leaves it.
    static func markOpen(named name: String) { open.insert(name) }

    // The start of the name of a folder that holds the pictures of chapters chosen for a remux (it outlives the editor session).
    static let remuxPrefix = "remux-"

    /// The pictures folder a chapter list chosen for a remux carries (its "pictureFolder" field), or nil.
    static func folder(of document: ChapterDocument?) -> URL? {
        // The field is written by `preserve` as plain text.
        guard let document, case .string(let path)? = document.rest["pictureFolder"], !path.isEmpty else { return nil }
        return URL(fileURLWithPath: path, isDirectory: true)
    }

    /// Every picture file name stem (the digest) the chapters of a document use.
    static func digests(in document: ChapterDocument) -> Set<String> {
        var found = Set<String>()
        // Walk every chapter and its sub-chapters.
        func visit(_ list: [Chapter]) { for chapter in list { if let picture = chapter.picture { found.insert(picture.sha256) }; visit(chapter.children) } }
        for edition in document.editions { visit(edition.chapters) }
        return found
    }

    /// Copies the pictures of a chapter list into a folder of their own that outlives the editor session, and says where it
    /// is in the list's "pictureFolder" field, which is what the remux worker reads. Without it the session's folder is deleted
    /// when the editor closes and the remux finds no pictures. The folder is marked in use so the sweep keeps it.
    /// - Parameters:
    ///   - document: the chapters chosen for the remux.
    ///   - folder: the session's picture folder.
    /// - Returns: the list with its picture folder set (the list itself when it has no pictures), or nil when a picture could not be copied.
    static func preserve(_ document: ChapterDocument, from folder: URL) -> ChapterDocument? {
        let wanted = digests(in: document)
        // No pictures: nothing to keep, and no stale folder named.
        var result = document
        guard !wanted.isEmpty else { result.rest["pictureFolder"] = nil; return result }
        let manager = FileManager.default
        let name = remuxPrefix + UUID().uuidString
        let target = root.appendingPathComponent(name, isDirectory: true)
        do {
            try manager.createDirectory(at: target, withIntermediateDirectories: true)
            // One file for each picture: the stored name is the digest.
            for digest in wanted {
                try manager.copyItem(at: folder.appendingPathComponent("\(digest).jpg"), to: target.appendingPathComponent("\(digest).jpg"))
            }
        } catch {
            // A picture is missing: remove the part-made folder and say so, so nothing is queued that would fail.
            try? manager.removeItem(at: target)
            return nil
        }
        markOpen(named: name)
        result.rest["pictureFolder"] = .string(target.path)
        return result
    }

    /// Puts the pictures a chosen chapter list carries (in its own folder) into a session's folder, so reopening the chapters
    /// for a remux shows them. Files already there are left alone; a missing source is skipped.
    static func restore(_ document: ChapterDocument?, into folder: URL) {
        guard let document, let from = Self.folder(of: document) else { return }
        let manager = FileManager.default
        try? manager.createDirectory(at: folder, withIntermediateDirectories: true)
        for digest in digests(in: document) {
            let target = folder.appendingPathComponent("\(digest).jpg")
            if !manager.fileExists(atPath: target.path) { try? manager.copyItem(at: from.appendingPathComponent("\(digest).jpg"), to: target) }
        }
    }

    /// Deletes a remux's own picture folder when nothing uses it any more. Only a folder under `root` whose name starts with
    /// `remuxPrefix` is ever removed. The caller has checked that no queued job or edit still refers to it.
    static func release(_ folder: URL?) {
        guard let folder, folder.deletingLastPathComponent().standardizedFileURL == root.standardizedFileURL,
              folder.lastPathComponent.hasPrefix(remuxPrefix) else { return }
        open.remove(folder.lastPathComponent)
        try? FileManager.default.removeItem(at: folder)
    }
    /// Marks a session's folder as no longer in use, so a later sweep may remove it once it is old.
    /// - Parameter id: the session's identifier.
    static func markClosed(_ id: UUID) { open.remove(id.uuidString) }
    // Whether this folder belongs to an open session (compared by its last path part, the identifier).
    /// True when the folder item belongs to a session that is still open; compared by its last path part, the session id.
    private static func isOpen(_ item: URL) -> Bool { open.contains(item.lastPathComponent) }

    /// Whether another copy of the app is open; the app sets it at launch (InstanceSlots).
    static var otherCopyOpen: () -> Bool = { false }

    /// Removes folders a crash left behind (older than a day), except those of open sessions.
    /// Side effects: deletes folders under `root` whose modification time is more than 86,400 seconds (one day) ago.
    static func sweepOld() {
        // This copy only knows its own open editors, so with another copy open nothing is removed (D-326).
        if otherCopyOpen() { return }
        // The shared file manager (the object that lists and removes files).
        let manager = FileManager.default
        // List the session folders with each one's modification date; try? turns an error (no folder yet) into nil and guard-else leaves.
        guard let items = try? manager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.contentModificationDateKey]) else { return }
        // Go through each folder that is not an open session's; `where` skips the rest.
        for item in items where !isOpen(item) {
            // Read the folder's modification date; the optional chain gives nil if it cannot be read.
            let date = (try? item.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
            // if-let unwraps the date; when it is over a day old, remove the folder; try? ignores a failure to remove.
            if let date, Date().timeIntervalSince(date) > 86_400 { try? manager.removeItem(at: item) }
        }
    }
}

/// Small pictures for the tree and the details, read once from the picture folder.
/// Role: shows chapter pictures in the tree and details by loading each file once and keeping it in memory.
enum ChapterThumbnails {
    // NSCache is a memory cache the system may empty when memory is short; the key is the picture's SHA-256 name. The same
    // digest means the same bytes, so one cache serves every session.
    private static let cache = NSCache<NSString, NSImage>()

    /// - Parameter folder: the session's picture folder.
    /// - Parameter picture: the picture, whose `sha256` names its file.
    /// - Returns: the image, or nil when the file is missing or unreadable.
    static func image(folder: URL, picture: ChapterPicture) -> NSImage? {
        // The digest as an NSString, which is what NSCache needs for a key.
        let key = picture.sha256 as NSString
        // Return the cached image straight away if there is one.
        if let found = cache.object(forKey: key) { return found }
        // Load `<sha256>.jpg` from the folder; guard-let exits with nil if the file cannot be read as an image.
        guard let image = NSImage(contentsOf: folder.appendingPathComponent("\(picture.sha256).jpg")) else { return nil }
        // Keep it for next time.
        cache.setObject(image, forKey: key)
        return image // the loaded picture, which is now cached
    }
}

/// Where the setting that adds first-frame pictures at a save is kept (Settings, Chapters).
/// Role: the names under which two chapter-picture preferences are stored in UserDefaults (the app's saved settings).
enum ChapterPictureSettings {
    // Setting: make a picture for each chapter that has none, when the file becomes an MP4, M4V or MOV (on unless the person turns it off, D-370).
    static let automaticKey = "ChapterAutomaticPictures"
    // The default of that setting: on. A stored false was set by the person and stays off.
    static let automaticDefault = true
    // Setting: how many seconds into a chapter the automatic picture looks for a clear picture (D-374).
    static let lookKey = "ChapterPictureLookSeconds"
    // The default of that setting, and the lowest and highest the person may choose.
    static let lookDefault = 5, lookMin = 1, lookMax = 15
    // The look window now in force, in seconds; a missing or hand-edited value is held between the lowest and highest.
    static var look: Int { min(max(UserDefaults.standard.object(forKey: lookKey) as? Int ?? lookDefault, lookMin), lookMax) }
    // Setting: chapters that are entirely blank and shorter than this many seconds are removed automatically (D-394); 0 turns it off.
    static let blankKey = "ChapterRemoveBlankSeconds"
    // The default of that setting, and the lowest and highest the person may choose.
    static let blankDefault = 5, blankMin = 0, blankMax = 30
    // The blank-chapter limit in force, in seconds, read from any store (tests use a memory store); a missing, unreadable or out-of-range value is held to the range, a missing one gives the default.
    static func blankLimit(in defaults: SettingsStore) -> Int { min(max(defaults.object(forKey: blankKey) as? Int ?? blankDefault, blankMin), blankMax) }
    // The blank-chapter limit now in force, in seconds.
    static var blankLimit: Int { blankLimit(in: UserDefaults.standard) }
    // Setting: show the picture column in the chapter tree.
    static let showKey = "ChapterShowPictures"
    // Whether automatic pictures are on; a setting never saved counts as on, so it reads the value as an optional first.
    static var automatic: Bool { automatic(in: UserDefaults.standard) }
    // The sentence for the queue row and the check: how many pictures will be made and about how much space they take, or nil when none will be (D-370).
    static func promise(document: ChapterDocument, output: String, makes: Bool) -> String? {
        // Only for a format that keeps chapter pictures, and with the choice on.
        guard makes, ["mp4", "m4v", "mov"].contains(output.lowercased()) else { return nil }
        // The first set's chapters that have no picture (the worker works on the first set's top level).
        let missing = (document.editions.first?.chapters ?? []).filter { $0.picture == nil }.count
        // None missing: nothing to promise.
        guard missing > 0 else { return nil }
        // About 0.3 MB each.
        let size = String(format: "%.1f", Double(missing) * 0.3)
        return "\(missing) chapter picture\(missing == 1 ? "" : "s") will be made, about \(size) MB"
    }
    // Whether the per-file picture choice is offered: a video file whose output keeps chapter pictures (MP4, M4V or MOV; D-373).
    static func offersChoice(output: String, hasVideo: Bool) -> Bool { hasVideo && ["mp4", "m4v", "mov"].contains(output.lowercased()) }
    // The same read from any store, so tests can use a memory store and never the real preferences.
    static func automatic(in defaults: SettingsStore) -> Bool { defaults.object(forKey: automaticKey) as? Bool ?? automaticDefault }
    // Whether the picture column is shown; a missing setting counts as true (shown), so it reads the value as an optional first.
    static var showColumn: Bool { UserDefaults.standard.object(forKey: showKey) as? Bool ?? true }
}

/// When "Generate Chapter Pictures" is allowed, and the plain reason when it is not (D-370). Pure, so it can be checked without a window.
enum GeneratePicturesRule {
    /// - Parameters:
    ///   - output: the output name ("mp4", "mkv" ...).
    ///   - hasVideo: whether the file has pictures to take.
    ///   - loaded, working, locked: the list is read, a job is running, a save or check holds the list.
    ///   - chapters: the first set's chapters.
    ///   - fileReason: the worker's reason this file can give none (Dolby Vision profile 5), or nil.
    /// - Returns: enabled, and the sentence for the tooltip (nil when enabled, or when it is greyed only because the editor is busy).
    static func state(output: String, hasVideo: Bool, loaded: Bool, working: Bool, locked: Bool, chapters: [Chapter], fileReason: String?) -> (enabled: Bool, reason: String?) {
        // Not ready or busy: greyed with nothing to explain.
        if !loaded || working || locked { return (false, nil) }
        let name = output.lowercased()
        // MKV and WebM cannot keep chapter pictures.
        if ["mkv", "webm"].contains(name) { return (false, "MKV files cannot keep chapter pictures") }
        // Other formats that keep none.
        if ["flac", "ogg", "opus", "oga"].contains(name) { return (false, "This kind of file keeps no chapter pictures.") }
        // Sound only: no frame to take.
        if !hasVideo { return (false, "This file has no pictures") }
        // Dolby Vision profile 5 and the like.
        if let fileReason, !fileReason.isEmpty { return (false, fileReason) }
        // No chapters to give pictures to.
        if chapters.isEmpty { return (false, "There are no chapters to make pictures for") }
        // Nothing to do.
        if chapters.allSatisfy({ $0.picture != nil }) { return (false, "Every chapter already has a picture") }
        // Allowed.
        return (true, nil)
    }
}

/// Settings, Pictures (D-129, D-131, D-133, D-377). The picture sizes start at 5000 (cover art) and 2160 (chapter pictures) and can be
/// raised to 10000 and 4320 or lowered to the floors; the worker clamps whatever it is sent, so a hand-edited preference cannot pass a ceiling.
/// Role: the saved sizes and options of Settings, Pictures, and the text sent to the worker.
enum PictureSettings {
    // Storage key of the longest side of a cover picture.
    static let coverKey = "pictureCoverSide"
    // Storage key of the longest side of a chapter picture.
    static let chapterKey = "pictureChapterSide"
    // Storage key of "offer to remove black bars".
    static let barsKey = "pictureOfferBlackBars"
    // Storage key of "keep the location data in pictures".
    static let locationKey = "pictureKeepLocation"
    // Default, lowest and highest allowed cover side, in pixels (D-377).
    static let coverDefault = 5000, coverCeiling = 10000, coverFloor = 600
    // Default, lowest and highest allowed chapter-picture side, in pixels (D-377).
    static let chapterDefault = 2160, chapterCeiling = 4320, chapterFloor = 640

    /// - Parameter key: the stored setting's name.
    /// - Parameter floor: the smallest accepted value.
    /// - Parameter ceiling: the largest accepted value.
    /// - Parameter fallback: the value used when nothing was stored (the default).
    /// - Returns: the stored number held between floor and ceiling, so a hand-edited preference stays in range.
    private static func side(_ key: String, floor: Int, ceiling: Int, fallback: Int) -> Int {
        // The stored whole number; a missing or non-integer value uses the default.
        let stored = UserDefaults.standard.object(forKey: key) as? Int ?? fallback
        // Clamp: max raises it to the floor at least, min lowers it to the ceiling at most.
        return min(max(stored, floor), ceiling)
    }
    // The cover side now in force, in pixels.
    static var coverSide: Int { side(coverKey, floor: coverFloor, ceiling: coverCeiling, fallback: coverDefault) }
    // The chapter-picture side now in force, in pixels.
    static var chapterSide: Int { side(chapterKey, floor: chapterFloor, ceiling: chapterCeiling, fallback: chapterDefault) }
    // Whether to offer black-bar removal; a missing setting counts as on.
    static var offerBars: Bool { UserDefaults.standard.object(forKey: barsKey) as? Bool ?? true }
    // Whether pictures keep their location data; off unless set.
    static var keepLocation: Bool { UserDefaults.standard.bool(forKey: locationKey) }

    /// What the worker is told, as MEEDYA_COVER_SIDE and the rest.
    /// The four values are the cover side, the chapter side, and the location and bar choices as "1" or "0". The worker
    /// also clamps them (see the type's comment), so this is a request, not a trusted limit.
    static var environment: [String: String] {
        // Dictionary of environment variable names to text values.
        ["MEEDYA_COVER_SIDE": String(coverSide), "MEEDYA_CHAPTER_SIDE": String(chapterSide),
         "MEEDYA_KEEP_LOCATION": keepLocation ? "1" : "0", "MEEDYA_OFFER_BARS": offerBars ? "1" : "0",
         "MEEDYA_CHAPTER_LOOK": String(ChapterPictureSettings.look)]
    }
}

/// "Make MP4 and MOV files web-optimised" (Settings, Remuxing; D-116). On unless switched off. The main worker launch and
/// the chapter helper launch both pass it to the worker as MEEDYA_WEB_OPTIMISED (the worker treats a missing value as on).
enum WebOptimisedSetting {
    // The UserDefaults key.
    static let key = "webOptimisedQuickTime"
    // Whether web optimisation is on; a missing setting counts as on.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
}

/// "Check cloud and network files for a missing second eye" (Settings, Remuxing; D-298). On unless switched off. Every worker
/// launch that can read a file passes it as MEEDYA_CHECK_REMOTE_SECOND_VIEWS ("0" = off; the worker treats a missing value as on).
enum RemoteSecondViewSetting {
    // The UserDefaults key.
    static let key = "checkRemoteSecondViews"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_CHECK_REMOTE_SECOND_VIEWS"
    // Whether the check is on; a missing setting counts as on.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
    // The one-entry environment to merge into a worker's environment.
    static var environment: [String: String] { [environmentKey: isOn ? "1" : "0"] }
}

/// The plain status line shown in the Queue while a file is read, so a long second-eye check does not look frozen
/// (#486 item 5, D-298). Kept apart from the view so a check file can test it.
enum SecondEyeNotice {
    /// Input: the file name, its place in the list and the list's size. Output: one sentence. Only an MKV can need the
    /// second-eye check, so only an MKV gets the note about the wait.
    static func queueStatus(name: String, number: Int, of total: Int) -> String {
        // Which file this is.
        let place = total > 1 ? "Reading \(name) (\(number) of \(total))" : "Reading \(name)"
        // Anything but an MKV is quick.
        guard name.lowercased().hasSuffix(".mkv") else { return place + "…" }
        return place + ". Checking for the second eye can take up to 5 minutes for a cloud or network file…"
    }
}

/// "Clean up music notes and punctuation read from picture subtitles" (Settings, Remuxing; D-300 step 3). On unless switched
/// off. Every worker launch that can make OCR drafts passes it as MEEDYA_OCR_CLEANUP ("0" = off; the worker treats a missing value as on).
enum OcrCleanupSetting {
    // The UserDefaults key.
    static let key = "ocrCleanup"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_OCR_CLEANUP"
    // Whether the cleanup is on; a missing setting counts as on.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
    // The one-entry environment to merge into a worker's environment.
    static var environment: [String: String] { [environmentKey: isOn ? "1" : "0"] }
}

/// "Brighten sing-along colours" (Settings, Remuxing; D-447, D-448, #598). On unless switched off: the disc colours are dim, so the
/// brightness of the three colours is raised, keeping each colour's hue and keeping the three states clearly apart. Off writes the exact disc colours. The exact
/// colours are always recorded in the model file. Passed to the worker as MEEDYA_SINGALONG_BRIGHTEN ("1" on, "0" off).
enum SingAlongBrightenSetting {
    // The UserDefaults key.
    static let key = "singAlongBrighten"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_SINGALONG_BRIGHTEN"
    // Whether brightening is on; a missing setting counts as on (D-448).
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
}

/// "Make sing-along text for MKV files" (Settings, Remuxing; D-447, #598). Off unless switched on, because reading every picture
/// subtitle track takes time. MP4 and MOV always check their picture subtitles for a sing-along track as part of the picture-subtitle
/// step. Passed to the worker as MEEDYA_SINGALONG_TEXT ("1" on, "0" off).
enum SingAlongTextSetting {
    // The UserDefaults key.
    static let key = "singAlongText"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_SINGALONG_TEXT"
    // Whether the MKV step is on; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
}

/// "Also save the pictures Plex and Infuse look for" (Settings, Catalogs; D-616). On unless switched off. Plex and Infuse look for a
/// poster or episode picture named exactly after the video; Kodi, Jellyfin and Emby use other names. Passed to the worker as
/// MEEDYA_VIDEO_NAMED_PICTURE ("1" on, "0" off).
enum VideoNamedPictureSetting {
    // The UserDefaults key.
    static let key = "videoNamedPicture"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_VIDEO_NAMED_PICTURE"
    // Whether the second picture is saved; a missing setting counts as on.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
}

/// "Save an .nfo file beside each video" (Settings, Catalogs; D-622). On unless switched off. Passed to the worker as
/// MEEDYA_SAVE_NFO ("1" on, "0" off).
enum SaveNfoSetting {
    // The UserDefaults key.
    static let key = "saveNfo"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_SAVE_NFO"
    // Whether the file is written; a missing setting counts as on.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }
}

/// "Copy picture-area signals into the .meedyameta file" (Settings, Pictures; D-463, #618). Off unless switched on, because reading AFD
/// and Dolby Vision Level 5 takes two extra passes over the saved video (three with Dolby Vision). Passed to the worker as MEEDYA_KEEP_DISPLAY_SIGNALS ("1" on, "0" off).
enum DisplaySignalsSetting {
    // The UserDefaults key.
    static let key = "copyDisplaySignals"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_KEEP_DISPLAY_SIGNALS"
    // Whether the step is on; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
}

/// "Hide the black bars for the whole film" (Settings, Pictures; D-465, #618). Off unless switched on. Writes one crop into the NEW file
/// only, when one confirmed black-bar stretch covers the whole film. Passed to the worker as MEEDYA_HIDE_BARS_WHOLE_FILM ("1" on, "0" off).
enum HideBarsSetting {
    // The UserDefaults key.
    static let key = "hideBarsWholeFilm"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_HIDE_BARS_WHOLE_FILM"
    // Whether the step is on; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
}

/// "Add Dolby Vision picture-area data (Level 5)" (Settings, Pictures; D-466, #618). Off unless switched on. Only for video that already has
/// Dolby Vision; writes the confirmed black-bar stretches into the NEW file only. Passed to the worker as MEEDYA_DV_LEVEL5 ("1" on, "0" off).
enum DolbyVisionLevel5Setting {
    // The UserDefaults key.
    static let key = "dolbyVisionLevel5"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_DV_LEVEL5"
    // Whether the step is on; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
}

/// "Add picture-shape flags (AFD)" (Settings, Pictures; D-467, #618). Off unless switched on. For H.264 and HEVC video; writes the confirmed
/// black-bar stretches into the NEW file only. Passed to the worker as MEEDYA_AFD ("1" on, "0" off).
enum PictureShapeFlagsSetting {
    // The UserDefaults key.
    static let key = "pictureShapeFlags"
    // The environment variable the worker reads.
    static let environmentKey = "MEEDYA_AFD"
    // Whether the step is on; a missing setting counts as off.
    static var isOn: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? false }
}

// Extension (methods added to an existing type) of the chapter editor's session type, ChapterSession, defined in
// ChapterEditor.swift. This part holds the picture actions: set, remove, take a frame, choose a file, find bars.
/// Picture actions of a chapter session: set, remove, take a frame, choose a file and find black bars.
extension ChapterSession {
    /// MP4, M4A, M4V, MOV and MP3 hold chapter pictures; MKV, WebM, FLAC and Ogg do not (D-126).
    /// Whether the output container can carry chapter pictures: a list-contains test on the lower-case file kind.
    var holdsPictures: Bool { ["mp4", "m4a", "m4v", "mov", "mp3"].contains(output) } // a contains test on the lower-case output kind

    /// Whether an automatic first-frame picture can be taken now: true when the video is open, the session is not locked and
    /// nothing else is running. Which chapters may take one is decided where the pictures are chosen, not here.
    var canTakeFrames: Bool { hasVideo && !locked && !busy } // computed: needs a video, no lock and no running job

    /// - Parameter path: the chapter.
    /// - Returns: text such as "chapter 2.1, Title", counting from 1 (the stored path counts from 0).
    private func chapterLabel(_ path: ChapterPath) -> String {
        // Join the numbers of the path with dots, each plus 1, then add the chapter's display name.
        "chapter \(path.chapter.map { String($0 + 1) }.joined(separator: ".")), \(displayName(path))"
    }

    /// Give a chapter a picture, or take it away. One undo step.
    /// - Parameter picture: the picture, or nil to remove it.
    /// - Parameter path: the chapter.
    /// - Parameter name: the undo step's name shown in the Edit menu.
    func setPicture(_ picture: ChapterPicture?, at path: ChapterPath, name: String) {
        // Do nothing for an edition (a group of chapters, not a chapter) or a chapter that cannot be edited now.
        guard !path.isEdition, isEditable(path) else { return }
        // change(_:) records one undo step; update(path) edits that chapter's picture in the document value.
        change(name) { $0.update(path) { $0.picture = picture } }
    }

    /// - Parameter path: the chapter to take the picture away from.
    func removePicture(at path: ChapterPath) { setPicture(nil, at: path, name: "Remove Chapter Picture") }

    /// Where the chapter a picture was asked for is now. The list can change while the helper works (a chapter added or
    /// removed above it), so the chapter is found again by its UID, never by its old position. Says so, and returns nil,
    /// when it is gone.
    /// - Parameter uid: the chapter's unique number (0 when it has none).
    /// - Parameter path: where the chapter was when the work began.
    /// - Returns: the current path, or nil after setting an error message.
    private func stillThere(_ uid: UInt64, was path: ChapterPath) -> ChapterPath? {
        // With no UID, trust the old path if it still exists; otherwise look the chapter up by UID.
        let found = uid == 0 ? (document.exists(path) ? path : nil) : document.path(ofChapter: uid)
        // Return it if the chapter can still be edited.
        if let found, isEditable(found) { return found }
        // Tell the person why nothing was set.
        message = "The chapter was changed or removed while its picture was being made, so no picture was set."
        // Show the message as an error.
        messageIsError = true
        return nil // nothing is returned, so the caller sees a failure
    }

    /// Take the shown picture of the video as the chapter's picture (the frame is found by its number, D-127).
    /// - Parameter frame: the video frame number.
    /// - Parameter path: the chapter to give the picture to.
    /// Side effects: runs the picture helper through ChapterWorker; sets `picturesWorking`, the message and the picture.
    func grabPicture(frame: Int, for path: ChapterPath) async {
        // Stop if the editor is locked or already working, there is no video, or the target is not an editable chapter.
        guard !locked, !picturesWorking, hasVideo, isEditable(path), !path.isEdition else { return }
        // Show that picture work is running (disables the Picture section).
        picturesWorking = true
        // defer runs on every way out of the function and clears the flag.
        defer { picturesWorking = false }
        // Remember the chapter's UID, so it can be found again if the list changes.
        let uid = document.chapter(at: path)?.uid ?? 0
        // The request sent to the worker: the video path, the frame number, no image file, the picture folder.
        let job = ChapterPictureJob(path: source.path, frame: frame, image: nil, pictureFolder: pictureFolder.path, hasVideo: true)
        // do/catch handles an error from the worker call.
        do {
            // await suspends this function until the worker replies; the reply carries the new picture's description.
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            // Find the chapter again; if it has gone, stillThere has already told the person.
            guard let target = stillThere(uid, was: path) else { return }
            // Set the picture, as one undo step.
            setPicture(reply.picture, at: target, name: "Use Frame as Chapter Picture")
            // Tell the person what happened.
            message = "Picture set for \(chapterLabel(target))."
            messageIsError = false // a success is not an error
        // The worker or the helper failed.
        } catch {
            // Give the reason in the person's words.
            message = "No picture was set: \(error.localizedDescription)"
            // Show it as an error.
            messageIsError = true
        }
    }

    /// Use a picture file the person chose or dropped.
    /// - Parameter file: the picture file.
    /// - Parameter path: the chapter to give it to.
    /// Side effects: as grabPicture, but sends the image file's path instead of a frame number.
    func choosePicture(file: URL, for path: ChapterPath) async {
        // Stop if locked or busy or the target is not an editable chapter. A video is not needed.
        guard !locked, !picturesWorking, isEditable(path), !path.isEdition else { return }
        // Show that picture work is running.
        picturesWorking = true
        // Clear it on every way out.
        defer { picturesWorking = false }
        // Remember the chapter's UID.
        let uid = document.chapter(at: path)?.uid ?? 0
        // The request: no frame, the image path, the picture folder and whether a video is open.
        let job = ChapterPictureJob(path: source.path, frame: nil, image: file.path, pictureFolder: pictureFolder.path, hasVideo: hasVideo)
        // Handle an error from the worker call.
        do {
            // Send the job and wait for the picture description.
            let reply: ChapterPictureReply = try await ChapterWorker.call(ChapterPictureReply.self, script: script,
                                                                         mode: "--chapter-picture", job: job, owner: self)
            // Find the chapter again.
            guard let target = stillThere(uid, was: path) else { return }
            // Set the picture, as one undo step.
            setPicture(reply.picture, at: target, name: "Choose Chapter Picture")
            // The message is the first sentence plus any extra details the worker gave (for example, that a picture was made smaller).
            message = (["Picture set for \(chapterLabel(target))."] + (reply.details ?? [])).joined(separator: " ")
            messageIsError = false // a success is not an error
        // The worker refused or failed.
        } catch {
            // Say why in the person's words.
            message = "No picture was set: \(error.localizedDescription)"
            // Show it as an error.
            messageIsError = true
        }
    }

    /// The picture formats the app accepts (D-130): PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP. AVIF and JPEG XL are listed
    /// only when this macOS knows the type; the worker still checks the file's first bytes and asks the picture helper what
    /// this Mac can read, so a renamed file or a format this Mac cannot read gets a plain refusal.
    /// UTType values for the formats; the two named by identifier text may not exist on every macOS, so they are optional and compactMap drops the missing ones.
    static var acceptedPictureTypes: [UTType] {
        // The list of kinds the open panel allows.
        [.jpeg, .png, .heic, .heif, .webP, .svg, UTType("public.avif"), UTType("public.jpeg-xl")].compactMap { $0 }
    }

    /// The open panel for a chapter picture (PNG, JPEG, SVG, AVIF, HEIC, JPEG XL, WebP).
    /// - Parameter path: the chapter to give the picture to.
    /// Side effects: shows a modal panel, then starts choosePicture in a Task.
    func chooseImage(for path: ChapterPath) {
        // The system open panel.
        let panel = NSOpenPanel()
        // Window title.
        panel.title = "Choose a chapter picture"
        // Help text: the size limit named is the chapter side now in force, which the person may have lowered in Settings, Pictures (#440).
        panel.message = "PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP pictures are accepted. Pictures larger than \(PictureSettings.chapterSide) pixels on the longest side are made smaller."
        // Allow only the accepted picture kinds.
        panel.allowedContentTypes = ChapterSession.acceptedPictureTypes
        // One file only.
        panel.allowsMultipleSelection = false
        // runModal waits for the person; leave if they cancel or no file came back.
        guard panel.runModal() == .OK, let url = panel.url else { return }
        // Start the asynchronous choosePicture from this ordinary function.
        Task { await choosePicture(file: url, for: path) }
    }

    /// "Use Automatic Picture": drop the person's picture, so the first frame is added at the save (setting on).
    /// - Parameter path: the chapter to reset.
    func useAutomatic(at path: ChapterPath) { setPicture(nil, at: path, name: "Use Automatic Picture") }

    /// Removes the pictures of every chapter in one undo step. Editions are skipped. Side effects: changes the document.
    func removeAllPictures() {
        // One undo step that edits the whole document.
        change("Remove All Chapter Pictures") { document in
            // For every path that is a chapter, set its picture to nil; `_ =` ignores the result of update.
            for path in document.allPaths where !path.isEdition { _ = document.update(path) { $0.picture = nil } }
        }
    }

    /// "Add Pictures for the Others": the worker takes the first clear picture without text near the start of each chapter that has no picture.
    /// Side effects: runs the worker's `first-frames` action; changes the document, as one undo step, only for chapters that
    /// still have no picture.
    func firstFramesForOthers() async {
        // Stop if locked, busy or there is no video.
        guard !locked, !picturesWorking, hasVideo else { return }
        // Show that picture work is running.
        picturesWorking = true
        // Clear it on every way out.
        defer { picturesWorking = false }
        // A copy of the document as it is now, so changes while the helper works can be told apart.
        let sent = document
        // The request: the document, the action name, the selected edition (0 if none) and no chapter path.
        var job = ChapterModifyJob(document: sent, action: "first-frames", edition: max(selection?.edition ?? 0, 0), path: [])
        // Tell the worker which file to read.
        job.source = source.path
        // And where to put the pictures.
        job.pictureFolder = pictureFolder.path
        // Handle an error from the worker call.
        do {
            // Send the job and wait for the reply document.
            let reply: ChapterModifyReply = try await ChapterWorker.call(ChapterModifyReply.self, script: script,
                                                                        mode: "--modify-chapters", job: job, owner: self)
            // Only the new pictures are taken from the reply, by chapter UID, and only for chapters that had none when the job
            // was sent and still have none: anything typed while the helper worked is kept as it is.
            // One undo step; the closure receives the current document, which may differ from `sent`.
            addNewPictures(from: reply.document, sent: sent, as: "Add Pictures for the Others")
        // The worker failed.
        } catch {
            // Say why in the person's words.
            message = "No pictures were taken: \(error.localizedDescription)"
            messageIsError = true // shown in the error colour
        }
    }

    /// Takes the new pictures out of a worker reply, by chapter UID, and adds them in ONE undo step (shared by "Add Pictures for
    /// the Others" and "Generate Chapter Pictures"). A chapter that had a picture when the job was sent, or has been given one
    /// since, or has gone, is left exactly as it is.
    /// - Parameters:
    ///   - replied: the document the worker sent back.
    ///   - sent: the document that was sent.
    ///   - name: the undo step's name.
    /// - Returns: how many pictures were added.
    @discardableResult
    func addNewPictures(from replied: ChapterDocument, sent: ChapterDocument, as name: String) -> Int {
        // The new pictures to add: each chapter's UID with its picture.
        var wanted: [(uid: UInt64, picture: ChapterPicture)] = []
        // Go through every chapter in the reply.
        for path in replied.allPaths where !path.isEdition {
            // Take only chapters with a UID and a picture in the reply, that existed in what was sent, and had no picture then.
            guard let theirs = replied.chapter(at: path), theirs.uid != 0, let picture = theirs.picture,
                  // The chapter must exist in what was sent and have had no picture then, so a picture the person set meanwhile is kept.
                  let mine = sent.path(ofChapter: theirs.uid), sent.chapter(at: mine)?.picture == nil else { continue }
            // Remember this one by UID.
            wanted.append((theirs.uid, picture))
        }
        // Nothing new: no undo step.
        guard !wanted.isEmpty else { return 0 }
        // One undo step.
        change(name) { document in
            // Add each remembered picture.
            for item in wanted {
                // Skip a chapter that has gone, or has been given a picture meanwhile.
                guard let target = document.path(ofChapter: item.uid), document.chapter(at: target)?.picture == nil else { continue }
                // Set the picture.
                _ = document.update(target) { $0.picture = item.picture }
            }
        }
        // The count.
        return wanted.count
    }

    /// Removes the blank short chapters the worker found, as ONE undoable step (D-394), and says so in plain words.
    /// Never removes a chapter the person added or changed since the file was read, one with a picture they chose, or one they renamed.
    /// - Parameter ids: the ids the worker reported as entirely blank.
    /// - Returns: the sentence to show, or nil when nothing was removed.
    func removeBlankChapters(ids found: [UInt64]) -> String? {
        // Only for a new output file: an in-place edit writes into the file itself (D-394).
        guard case .newOutput = purpose else { return nil }
        // Chapters whose removal the person undid are never removed again.
        let ids = found.filter { !blankMemory.undone.contains($0) }
        // Only a plain, editable first set, and only when there is something to look at.
        guard !ids.isEmpty, let edition = document.editions.first, !edition.ordered, !edition.readOnly else { return nil }
        // Chapters the person added or changed since the file was read: not the file's own, so never removed.
        let kept = Set(edition.chapters.compactMap { chapter -> UInt64? in
            // A chapter the file did not have, or no longer the same in the parts a person edits.
            guard let original = fileDocument.editions.first?.chapters.first(where: { $0.uid == chapter.uid }), chapter.uid != 0 else { return chapter.uid }
            return original.start == chapter.start && original.end == chapter.end && original.names == chapter.names
                && original.hidden == chapter.hidden && original.enabled == chapter.enabled && original.children == chapter.children ? nil : chapter.uid
        })
        // The result of the removal, filled in by the change below.
        var done: ChapterListRules.BlankRemoval?
        // One undo step.
        change("Remove Blank Chapters") { document in
            // The rule is pure; the file's end gives the last chapter its length.
            let result = ChapterListRules.removingBlank(chapters: document.editions[0].chapters, blankIds: Set(ids),
                                                        limit: Double(ChapterPictureSettings.blankLimit), keeping: kept, fileEnd: info?.duration)
            // Nothing qualified: leave the list as it is.
            guard !result.removed.isEmpty else { return }
            document.editions[0].chapters = result.chapters
            done = result
            // Undo of this step is remembered, so the same chapters are not removed again (D-394); it is part of the same undo step.
            noteBlankRemoved(Set(result.removed.map { $0.uid }))
        }
        // The sentence, or nil.
        return done.map { ChapterListRules.blankSentence($0) }
    }

    /// Registers, inside the undo step of a removal, that Undo means "keep these" (and Redo means "remove them again") (D-394).
    private func noteBlankRemoved(_ uids: Set<UInt64>) {
        // Undo: remember them, and let Redo forget them again.
        undoManager.registerUndo(withTarget: self) { target in
            target.blankMemory.undone.formUnion(uids)
            target.undoManager.registerUndo(withTarget: target) { $0.noteBlankRemoved(uids); $0.blankMemory.undone.subtract(uids) }
        }
    }

    /// When the editor opens a file's own chapters (D-394): asks the worker which short chapters are entirely blank and removes them.
    /// Only for a new output file, never an in-place edit, and only with the setting above 0. A failure is silent: the list is simply kept.
    func removeBlankOnOpen() async {
        // Only for a video file going into a new file, with the setting on, and nothing else running.
        guard case .newOutput = purpose, hasVideo, ChapterPictureSettings.blankLimit > 0, !locked, !picturesWorking, document.editions.first?.chapters.count ?? 0 > 1 else { return }
        // Show that picture work is running, and clear it on every way out.
        picturesWorking = true
        defer { picturesWorking = false }
        // The request: the file and the limit.
        var job = ChapterModifyJob(document: document, action: "blank-chapters", edition: 0, path: [])
        job.source = source.path
        job.blankLimit = ChapterPictureSettings.blankLimit
        // A failure of this check never matters to the person: the chapters are simply kept.
        guard let reply = try? await ChapterWorker.call(ChapterModifyReply.self, script: script, mode: "--modify-chapters", job: job, owner: self),
              let said = removeBlankChapters(ids: reply.blankIds ?? []) else { return }
        // Say it where "Made 12 chapter pictures." is said.
        message = said
        messageIsError = false
    }

    /// Whether "Generate Chapter Pictures" is allowed now, and why not (the button's tooltip), for this file (D-370).
    var generatePictures: (enabled: Bool, reason: String?) {
        GeneratePicturesRule.state(output: output, hasVideo: hasVideo, loaded: loaded, working: busy || picturesWorking, locked: locked,
                                   chapters: document.editions.first?.chapters ?? [], fileReason: pictureFileReason)
    }

    /// "Generate Chapter Pictures": the worker takes the first clear picture without text near the start of every chapter that has no
    /// picture, with a step line
    /// for each, and the pictures are added as ONE undo step. All or none: when a frame cannot be taken, nothing is added and the
    /// person is told why. Stop (the editor's Stop, or closing) discards everything. Works for an in-place edit too: nothing is
    /// written to the file until Save.
    func generateChapterPictures() async {
        // Only when the rule allows it.
        guard generatePictures.enabled else { return }
        // Show that picture work is running, and clear it on every way out.
        picturesWorking = true
        defer { picturesWorking = false; pictureFraction = nil }
        // The document as it is now, so changes while the helper works can be told apart.
        let sent = document
        // The request: the first set, the file and the picture folder.
        var job = ChapterModifyJob(document: sent, action: "generate-pictures", edition: 0, path: [])
        job.source = source.path
        job.pictureFolder = pictureFolder.path
        // Also look for short blank chapters (D-394), only for a new output file; the app removes them afterwards.
        if case .newOutput = purpose { job.blankLimit = ChapterPictureSettings.blankLimit }
        // Handle an error from the worker call.
        do {
            // The job as text, for the streaming call.
            let text = String(decoding: try JSONEncoder().encode(job), as: UTF8.self)
            // Send it and show each step the worker prints.
            let data = try await ChapterWorker.stream(script: script, mode: "--modify-chapters", argument: text, owner: self) { [weak self] batch in
                // What arrived since the last call.
                let lines = (progress: batch.progress, step: batch.step)
                // Show it on the main thread.
                Task { @MainActor in
                    // The words and the fraction.
                    let read = SuggestRules.progress(lines.progress, step: lines.step)
                    if let words = read.step, !words.isEmpty { self?.message = words; self?.messageIsError = false }
                    if let fraction = read.fraction { self?.pictureFraction = fraction }
                }
            }
            // The answer.
            let reply: ChapterModifyReply
            do { reply = try JSONDecoder().decode(ChapterModifyReply.self, from: data) } catch { throw ChapterWorker.Failure(message: "The helper's answer could not be read.") }
            // Add the pictures, in one undo step.
            let added = addNewPictures(from: reply.document, sent: sent, as: "Generate Chapter Pictures")
            // Say what happened, in the person's words.
            let said = (reply.pictureMessages ?? []).joined(separator: " ")
            if added > 0 {
                // The count, and the approximate-colours sentence when the worker gave one.
                message = "Made \(added) chapter picture\(added == 1 ? "" : "s"). " + said
            } else {
                // Nothing was made: the worker's reason.
                message = said.isEmpty ? "No pictures were made." : said
            }
            messageIsError = false
            // Blank short chapters are removed after the pictures are added, as their own undo step, and said in the same line.
            if let removed = removeBlankChapters(ids: reply.blankIds ?? []) { message += (message.isEmpty ? "" : " ") + removed }
        // The worker failed or was stopped.
        } catch {
            // Say why in the person's words; nothing was added.
            message = "No pictures were made: \(error.localizedDescription)"
            messageIsError = true
        }
    }
}

/// A small picture in the tree: 24 points high, a dash when there is none, an "A" for an automatic one, a mark when the
/// output cannot keep it.
/// - Parameter session: the chapter editor session, for the picture folder and the output kind.
/// - Parameter chapter: the chapter to show, or nil for an empty row.
struct ChapterThumbnail: View {
    // The editor session.
    let session: ChapterSession
    // The chapter, or nil.
    let chapter: Chapter?

    // The view's content.
    /// The thumbnail cell: the chapter's picture with an "A" badge when automatic, a warning when the output cannot keep it, or a dash.
    var body: some View {
        // Group lets the frame below apply to whichever branch is chosen.
        Group {
            // A chapter with a picture.
            if let picture = chapter?.picture {
                // Stack the badges over the picture, at its top-right corner.
                // Modifiers after the stack: a bottom-left overlay with an orange warning triangle (and tooltip) when the output cannot keep pictures, and a spoken label for VoiceOver.
                ZStack(alignment: .topTrailing) {
                    // Load the picture from the folder.
                    if let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                        // Scale the image to fit 24 points high.
                        Image(nsImage: image).resizable().scaledToFit().frame(height: 24)
                    // The file could not be loaded.
                    } else {
                        // Show a red warning picture (a photo with an exclamation mark).
                        Image(systemName: "photo.badge.exclamationmark").foregroundStyle(.red)
                    }
                    // An automatic picture gets a small "A".
                    if picture.origin == "automatic" {
                        // A tiny bold A on a translucent capsule.
                        Text("A").font(.system(size: 8, weight: .bold)).padding(1).background(.thinMaterial, in: Capsule())
                    }
                }
                // The overlay draws a warning on top of the stack at the bottom-left.
                .overlay(alignment: .bottomLeading) {
                    // When the output cannot keep chapter pictures.
                    if !session.holdsPictures {
                        // An orange warning triangle.
                        Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 9)).foregroundStyle(.orange)
                            .help("Not kept in \(session.output.uppercased()) files: chapter pictures are listed as left out before saving.") // a tooltip for the warning
                    }
                }
                // A bottom-right "≈" when the colours are an HDR approximation (D-368); the "A" is top-right and the triangle bottom-left, so none collide.
                .overlay(alignment: .bottomTrailing) {
                    // Only for approximate pictures.
                    if picture.approximate {
                        // A tiny bold ≈ on a translucent capsule, with a tooltip saying why.
                        Text("\u{2248}").font(.system(size: 9, weight: .bold)).padding(1).background(.thinMaterial, in: Capsule())
                            .help("Colours approximate: this film is HDR and the FFmpeg in use cannot convert HDR colours exactly.")
                    }
                }
                .accessibilityLabel(picture.spoken) // VoiceOver reads the picture's spoken description
            // A chapter with no picture.
            } else if chapter != nil {
                // An en dash (U+2013), with a spoken label.
                Text("\u{2013}").foregroundStyle(.secondary).accessibilityLabel("No chapter picture")
            } else {
                Color.clear // no chapter selected: an empty cell
            }
        }
        .frame(width: 44, height: 26, alignment: .leading) // the cell is always 44 by 26 points, so rows line up
    }
}

/// The "Picture" part of a chapter's details.
/// - Parameter session: the chapter editor session (observed, so the view updates when it changes).
/// - Parameter path: the chapter shown.
/// - Parameter editable: whether the controls are enabled.
/// - Parameter useShownFrame: action for the player's shown frame, or nil.
struct ChapterPictureSection: View {
    // The session; @ObservedObject makes the view redraw when it publishes a change (https://developer.apple.com/documentation/swiftui/observedobject).
    @ObservedObject var session: ChapterSession
    // The chapter being shown.
    let path: ChapterPath
    // Whether the person may change it.
    let editable: Bool
    /// Takes the picture shown in the player now; nil when the player has none for this file.
    let useShownFrame: (() -> Void)? // nil when the player has no picture for this file
    // True while a file is dragged over the preview (https://developer.apple.com/documentation/swiftui/state).
    @State private var dropping = false

    // The view's content.
    /// The picture part of the details pane: the picture, buttons to set, choose or remove it, and the note about the output format.
    var body: some View {
        // The chapter's picture, if any.
        let picture = session.document.chapter(at: path)?.picture
        // A titled section of a form.
        Section("Picture") {
            // Preview on the left, controls on the right.
            // The .disabled modifier after the row turns every control off while not editable, locked or working.
            HStack(alignment: .top, spacing: 12) {
                // The preview box.
                preview(picture)
                // The controls and texts.
                VStack(alignment: .leading, spacing: 6) {
                    // With a picture.
                    if let picture {
                        // Its size text (for example the pixel size).
                        Text(picture.sizeText).font(.callout)
                        // Where it came from.
                        Text(originText(picture)).font(.caption).foregroundStyle(.secondary)
                        // When the output cannot keep pictures.
                        if !session.holdsPictures {
                            // Say so.
                            Label("Not kept in \(session.output.uppercased()) files.", systemImage: "exclamationmark.triangle")
                                .font(.caption).foregroundStyle(.orange) // small orange text
                        }
                        // HDR pictures made without the exact filter say so, in words (D-368).
                        if picture.approximate {
                            // An orange caption.
                            Label("Colours approximate: this film is HDR and the FFmpeg in use cannot convert HDR colours exactly.", systemImage: "equal.circle")
                                .font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
                        }
                    // Without a picture.
                    } else {
                        // Say so.
                        Text("No picture").foregroundStyle(.secondary)
                    }
                    // Row of buttons.
                    HStack {
                        // Open the file chooser.
                        Button("Choose Image…") { session.chooseImage(for: path) }
                        // Only with a video.
                        if session.hasVideo {
                            // Take the player's shown frame; disabled when there is none.
                            // Its tooltip says to open the player when no frame is available.
                            Button("Use Frame at Marker") { useShownFrame?() }.disabled(useShownFrame == nil)
                                // The help text changes with whether a frame is available.
                                .help(useShownFrame == nil ? "Open the player on this file to use its shown picture." :
                                    "Use the picture shown in the player as this chapter's picture.")
                        }
                    }
                    HStack { // a row for the remove and reset buttons
                        // Remove the picture; disabled when there is none.
                        Button("Remove Picture") { session.removePicture(at: path) }.disabled(picture == nil)
                        // Offer a way back to the automatic picture when it is on, there is a video, and the picture is not already automatic.
                        // Its tooltip says what the button does.
                        if session.makesPictures, session.hasVideo, let picture, picture.origin != "automatic" {
                            // Reset button.
                            Button("Reset to Automatic") { session.useAutomatic(at: path) }
                                .help("Take this picture away, so that the first frame of the chapter is added when the file is saved.") // tooltip
                        }
                    }
                }
            }
            // Everything here is greyed out when the chapter is read-only or a job is running.
            .disabled(!editable || session.locked || session.picturesWorking)
            // A small spinner while the helper works.
            if session.picturesWorking { ProgressView().controlSize(.small) }
        }
    }

    /// - Parameter picture: the picture, or nil.
    /// - Returns: a square-ish box with the picture, or a placeholder photo, that accepts a dropped file.
    @ViewBuilder private func preview(_ picture: ChapterPicture?) -> some View {
        // Layers: a rounded background, then the picture.
        // Modifiers after the stack: width 160 to 300 points, shape 1.6 to 1, one VoiceOver element with the picture's spoken label, and accepting a dropped file (https://developer.apple.com/documentation/swiftui/view/ondrop(of:istargeted:perform:)) which is handed to the session.
        ZStack {
            // The background turns blue-tinted while a file is dragged over it.
            RoundedRectangle(cornerRadius: 6).fill(dropping ? Color.accentColor.opacity(0.25) : Color.secondary.opacity(0.12))
            // Show the picture if there is one and it loads.
            if let picture, let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                // Fit it inside the box.
                Image(nsImage: image).resizable().scaledToFit().padding(2)
            // Otherwise.
            } else {
                // A grey placeholder symbol.
                Image(systemName: "photo").font(.largeTitle).foregroundStyle(.secondary)
            }
        }
        .frame(minWidth: 160, idealWidth: 160, maxWidth: 300) // width 160 to 300 points
        .aspectRatio(1.6, contentMode: .fit) // a 1.6 to 1 shape
        .accessibilityElement(children: .ignore) // VoiceOver sees one element, not the pieces
        .accessibilityLabel(picture?.spoken ?? "No chapter picture") // the picture's spoken text, or "No chapter picture"
        // Accept a dropped file; `dropping` turns on while a drag is over the box.
        .onDrop(of: [.fileURL], isTargeted: $dropping) { providers in
            // Hand the dropped items to the session.
            session.dropPicture(providers, on: path)
        }
    }

    /// - Parameter picture: the picture.
    /// - Returns: a plain sentence for where it came from, using its stored origin and label.
    private func originText(_ picture: ChapterPicture) -> String {
        // Choose by the stored origin text.
        switch picture.origin {
        // From a file: name it if a name is known.
        case "file": return picture.label.isEmpty ? "Chosen from a file" : "Chosen from \(picture.label)"
        // From the video: give the frame label.
        case "frame": return "Taken from the video (\(picture.label))"
        // Made automatically.
        case "automatic": return "Automatic: the first frame of the chapter"
        // Any other origin (for example read from the file).
        default: return "From the file"
        }
    }
}

// Another extension of the same type, for the drag and drop.
/// Drag and drop of picture files onto a chapter row or the preview.
extension ChapterSession {
    /// - Parameter providers: the dragged items.
    /// - Parameter path: the chapter dropped on.
    /// A picture file dropped on a row or on the preview. Returns true when a file was taken.
    // Leave (false) unless the target is an editable chapter, the editor is not locked, and one item is a file.
    /// Takes the first dropped file as the chapter's picture; returns true when a file was taken.
    func dropPicture(_ providers: [NSItemProvider], on path: ChapterPath) -> Bool {
        // Read the first item as a file URL; the work runs on a system thread afterwards.
        guard !path.isEdition, isEditable(path), !locked, let provider = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }) else { return false }
        // Load the dropped item as a file URL on a system thread.
        provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
            // The file's location.
            var url: URL?
            // It may arrive as data...
            if let data = item as? Data { url = URL(dataRepresentation: data, relativeTo: nil) }
            // ...or as a URL.
            else if let direct = item as? URL { url = direct }
            // Nothing usable: stop.
            guard let url else { return }
            // Go back to the main thread (@MainActor) to use the picture.
            Task { @MainActor in await self.choosePicture(file: url, for: path) }
        }
        // Tell the system a file was taken (the work finishes later).
        return true
    }
}


// Extension of the same type for black bars.
/// Black bars: finding them in a chapter's picture and the person's choice to remove them or keep the picture.
extension ChapterSession {
    /// Look for black bars on a chapter's picture. Nothing is changed: when there is something to offer the sheet shows the
    /// picture before and after, and only "Remove Bars" there changes the chapter (D-133).
    func findBlackBars(at path: ChapterPath) async {
        // Stop if locked, busy, or the target is not an editable chapter with a picture.
        guard !locked, !picturesWorking, isEditable(path), !path.isEdition,
              // The second condition of the guard: the chapter needs a picture to look at.
              let chapter = document.chapter(at: path), let picture = chapter.picture else { return }
        // Show that picture work is running.
        picturesWorking = true
        // Clear it on every way out.
        defer { picturesWorking = false }
        // The chapter's UID, so the offer can be matched to it later.
        let uid = chapter.uid
        // Handle an error from the worker call.
        do {
            // Ask the worker (mode --chapter-bars) for a before and after picture.
            let reply: ChapterBarsReply = try await ChapterWorker.call(
                ChapterBarsReply.self, script: script, mode: "--chapter-bars",
                job: ChapterBarsJob(pictureFolder: pictureFolder.path, picture: picture), owner: self)
            // The worker gave no offer, so there is nothing to show.
            guard let offer = reply.offer else {
                // Tell the person.
                message = "No black bars were found above and below, or on both sides of, this chapter's picture."
                // Not an error.
                messageIsError = false
                return // leave without showing the sheet
            }
            // Show the before-and-after sheet; nothing has changed yet.
            barsPreview = BarsPreview(path: path, uid: uid, offer: offer)
        // The worker failed.
        } catch {
            // Say why.
            message = "Black bars could not be looked for: \(error.localizedDescription)"
            // Show it as an error.
            messageIsError = true
        }
    }

    /// "Remove Bars" in the sheet: the cropped picture becomes the chapter's picture (one undo step).
    /// - Parameter preview: the offer that was shown.
    func removeBars(_ preview: BarsPreview) {
        // Close the sheet.
        barsPreview = nil
        // Find the chapter again by UID; leave if it has gone.
        guard let target = stillThere(preview.uid, was: preview.path) else { return }
        // Set the cropped picture, as one undo step.
        setPicture(preview.offer.after, at: target, name: "Remove Black Bars")
        // Tell the person.
        message = "Black bars removed from the picture of \(chapterLabel(target))."
        messageIsError = false // a success is not an error
    }

    /// "Keep as It Is" (the default button): nothing changes.
    // Close the sheet without changing anything.
    /// Closes the sheet without changing anything (the default choice).
    func keepBars() { barsPreview = nil }
}

/// The before-and-after sheet of the black-bar offer. "Keep as It Is" is the default button.
/// - Parameter session: the chapter editor session.
/// - Parameter preview: the offer: before, after and a text.
struct BlackBarsSheet: View {
    // The session.
    @ObservedObject var session: ChapterSession
    // The offer.
    let preview: BarsPreview

    /// - Parameter title: the heading.
    /// - Parameter picture: the picture to show.
    /// - Returns: one titled column with a picture and its size.
    private func panel(_ title: String, _ picture: ChapterPicture) -> some View {
        // Vertical stack of the heading, the picture and its size.
        VStack(spacing: 6) {
            Text(title).font(.headline) // the heading
            // Load the picture.
            if let image = ChapterThumbnails.image(folder: session.pictureFolder, picture: picture) {
                // The picture is drawn inside a clear box of flexible size, so its own size never decides the size of the sheet.
                // The picture is drawn inside a clear box of flexible size, so its own size never decides the size of the sheet.
                // An invisible box.
                // The modifiers give it a flexible width and a height of at least 150 points, and draw the picture over it, scaled to fit with a thin border.
                Color.clear
                    .frame(minWidth: 1, idealWidth: 1, maxWidth: .infinity, minHeight: 150, idealHeight: 150, maxHeight: .infinity) // width and height flexible, at least 150 points high
                    // The picture drawn over the box, fitted and with a thin grey border.
                    .overlay(Image(nsImage: image).resizable().scaledToFit().border(Color.secondary.opacity(0.4)))
            // The picture could not be loaded.
            } else {
                // Say so, centred.
                Text("This picture cannot be shown.").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            // The size in pixels (the sign is a multiplication sign).
            Text("\(picture.width) × \(picture.height) pixels").font(.callout).foregroundStyle(.secondary)
        }
    }

    // The sheet's content.
    /// The sheet's layout: heading, description, before and after panels, a note and the two buttons.
    var body: some View {
        // Vertical stack of the title, text, pictures, note and buttons.
        // Modifiers after the stack: 20 points of padding, and a resizable sheet that remembers its size (D-136).
        VStack(alignment: .leading, spacing: 14) {
            Text("Remove Black Bars").font(.title3.bold()) // the sheet heading
            // The worker's description of the offer.
            Text(preview.offer.text)
            // Before and after side by side.
            HStack(alignment: .top, spacing: 20) {
                panel("Before", preview.offer.before) // the "Before" panel with the original picture
                panel("After", preview.offer.after) // the "After" panel with the cropped picture
            }
            .frame(maxHeight: .infinity) // the pictures take the spare height
            // Why nothing is cropped without a choice.
            Text("Dark pictures can look like bars, so nothing is cropped unless you choose Remove Bars.")
                .font(.callout).foregroundStyle(.secondary) // small grey text
            HStack { // the button row
                Spacer() // pushes the buttons to the right
                // Remove the bars.
                Button("Remove Bars") { session.removeBars(preview) }
                // Keep, the default button (the Return key).
                Button("Keep as It Is") { session.keepBars() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20) // space around the sheet
        // Resizable (D-136): the two pictures take the spare room. The minimum is the old fixed width; the height is what the content needs.
        .resizableSheet(minWidth: 780, minHeight: 560, autosaveName: "blackBars")
    }
}
