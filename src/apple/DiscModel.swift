// The model of a disc for the Save from a Disc sheet: what the engine's disc commands answer, the rules the sheet applies to
// them, and the arguments of the queued disc jobs (D-469, D-475, D-476, D-483).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the engine (src/engine/remux_helper.py --list-disc, --check-disc-path, --disc-scene-pictures, --save-disc) does
// all the reading of a disc. This file only decodes what it printed and holds the pure rules around it, so that
// tests/disc_model_check.swift can run every rule on its own, on real engine output, with no window. Nothing here reads a disc
// file, mounts anything or runs a program; the app never mounts a disc, the engine does (and releases it before it exits).
// Foundation only; OutputName.swift supplies the file-name rules.

import Foundation // JSON, URL, FileManager

// MARK: - The texts the engine prints that this file repeats

/// Sentences copied word for word from the engine so the sheet can say them before the engine is asked.
/// `tests/test_disc_model.py` compares each one with the engine's own constant.
enum DiscTexts {
    /// The engine's `PROTECTED_TEXT` (disc_common.py).
    static let protected = "This disc is copy-protected. MeedyaMuxer does not remove copy protection, so it cannot read it."
    /// The engine's `INSIDE_TEXT` (disc_save.py).
    static let inside = "The output folder is inside the disc. Choose a folder outside it; nothing on the disc is ever changed."
    /// The engine's `EMPTY_TEXT` (disc_custom_path.py).
    static let empty = "Tick at least one scene to save your own path."
    /// The engine's `TOO_MANY_TEXT`.
    static let tooMany = "A path can have at most 500 scenes."
    /// The engine's `MISSING_TEXT`; the number is the scene's place in the path.
    static func missing(_ position: Int) -> String { "Scene \(position) of your path uses a part of the disc that is missing or unreadable." }
    /// The engine's `ANGLE_TEXT`.
    static func angle(_ position: Int, has: Int, wanted: Int) -> String { "Scene \(position) of your path has \(has) angle(s), so angle \(wanted) does not exist." }
    /// The engine's `REPEAT_TEXT`.
    static func repeated(_ position: Int) -> String { "Scene \(position) is the same as the scene before it. A scene may be used again, but not twice in a row." }
    /// The engine's `OTHER_SET_TEXT`.
    static func otherSet(_ position: Int, set: Int) -> String {
        "Scene \(position) comes from another part of the disc (title set \(set)), whose sound and subtitle tracks are numbered differently, so it cannot be joined into this path."
    }
    /// The engine's `TRACKS_TEXT`.
    static func tracks(_ position: Int) -> String { "Scene \(position) has different picture, sound or subtitle tracks from the first scene, so it cannot be joined exactly into one file." }
    /// Said when the helper's answer cannot be read.
    static let unreadableListing = "The disc listing could not be read."
    /// Said when the final check of a path did not answer in time and was stopped.
    static let checkTimedOut = "The disc did not answer in time, so the check was stopped. Try Add to Queue again, or go back to the list."
    /// Said when nothing more exact is known.
    static let unreadable = "The disc could not be read."
}

// MARK: - What was opened

/// What was opened: an image, a disc folder or a disc in a drive. Encodes to the engine's source spec.
enum DiscSourceSpec: Equatable, Codable {
    /// A disc image (ISO file); the value is the file's own path (never a path inside a mount).
    case iso(String)
    /// A folder that holds VIDEO_TS or BDMV; the value is that folder's path.
    case folder(String)
    /// A disc in a drive; the value is the volume's name (the part after /Volumes/).
    case volume(String)

    // The keys of the engine's spec: {"type":"iso","path":…} / {"type":"folder","path":…} / {"type":"volume","name":…}.
    private enum Keys: String, CodingKey { case type, path, name }

    /// Reads the engine's spec shape; an unknown type is an error.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        switch try box.decode(String.self, forKey: .type) {
        case "iso": self = .iso(try box.decode(String.self, forKey: .path))
        case "folder": self = .folder(try box.decode(String.self, forKey: .path))
        case "volume": self = .volume(try box.decode(String.self, forKey: .name))
        default: throw DecodingError.dataCorruptedError(forKey: .type, in: box, debugDescription: "Unknown source type")
        }
    }

    /// Writes the engine's spec shape.
    func encode(to encoder: Encoder) throws {
        var box = encoder.container(keyedBy: Keys.self)
        switch self {
        case .iso(let path): try box.encode("iso", forKey: .type); try box.encode(path, forKey: .path)
        case .folder(let path): try box.encode("folder", forKey: .type); try box.encode(path, forKey: .path)
        case .volume(let name): try box.encode("volume", forKey: .type); try box.encode(name, forKey: .name)
        }
    }

    /// The ISO path, the folder path, or /Volumes/<name>; used for the saved file entry, file claims and the row title.
    var inputURL: URL {
        switch self {
        case .iso(let path), .folder(let path): return URL(fileURLWithPath: path)
        case .volume(let name): return URL(fileURLWithPath: "/Volumes").appendingPathComponent(name)
        }
    }

    /// The place a queued job keeps for what it reads. An image or folder keeps its own path. A disc in a drive keeps only its
    /// volume NAME inside a token path ("/disc-volume:<name>"), never the mount's own path; the token is turned into the mount
    /// only when the job runs or is checked (see `FileFacts.resolved` in QueueStore.swift, which uses the same prefix).
    var queueURL: URL {
        switch self {
        case .iso, .folder: return inputURL
        case .volume(let name): return URL(fileURLWithPath: DiscRules.volumeToken + name)
        }
    }

    /// What the sheet calls it: the image's file name, the folder's name, or "<name> (disc in a drive)".
    var displayName: String {
        switch self {
        case .iso(let path), .folder(let path): return URL(fileURLWithPath: path).lastPathComponent
        case .volume(let name): return "\(name) (disc in a drive)"
        }
    }
}

// MARK: - What the engine answers

// Reads one value of a key, giving `fallback` when the key is missing or has an unexpected type (the engine adds fields over time).
private extension KeyedDecodingContainer {
    func lenient<T: Decodable>(_ key: Key, _ fallback: T) -> T { ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback }
    func lenientOptional<T: Decodable>(_ key: Key) -> T? { ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) }
}

/// The answer of `--list-disc` (top level, camelCase).
struct DiscListing: Decodable {
    /// The spec the app gave.
    var source: DiscSourceSpec
    /// "dvd" or "bluray".
    var kind: String
    /// The disc's name (a file name made from the volume or the image).
    var discName: String
    /// Where "beside the disc" is; nil for a disc in a drive.
    var defaultFolder: String?
    /// What the disc holds.
    var description: DiscDescription
    /// One entry per distinct version and angle, longest version first.
    var outputs: [DiscOutput]
    /// The scenes the person may pick from.
    var scenePool: DiscScenePool

    private enum Keys: String, CodingKey { case source, kind, discName, defaultFolder, description, outputs, scenePool }

    /// Decodes the answer; the parts the engine may leave out get empty values.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        source = try box.decode(DiscSourceSpec.self, forKey: .source)
        kind = box.lenient(.kind, "")
        discName = box.lenient(.discName, "disc")
        defaultFolder = box.lenientOptional(.defaultFolder)
        description = try box.decode(DiscDescription.self, forKey: .description)
        outputs = box.lenient(.outputs, [])
        scenePool = box.lenient(.scenePool, DiscScenePool.none)
    }

    /// The version with this id, if any (duplicates included).
    func version(_ id: String) -> DiscVersion? { description.versions.first { $0.id == id } }
}

/// The disc's description (snake_case in the engine's answer).
struct DiscDescription: Decodable {
    /// False when the disc could not be read at all.
    var readable: Bool
    /// False when the disc is a kind that cannot be saved.
    var supported: Bool
    /// What the protection check found.
    var protection: DiscProtection
    /// Plain notes about the disc.
    var notes: [String]
    /// Plain warnings about the disc.
    var warnings: [String]
    /// Plain reasons the disc cannot be read.
    var errors: [String]
    /// Plain reasons the disc is not supported.
    var unsupported: [String]
    /// Everything the disc can play from start to end, longest first, duplicates included.
    var versions: [DiscVersion]

    private enum Keys: String, CodingKey { case readable, supported, protection, notes, warnings, errors, unsupported, versions }

    /// Decodes the description; missing parts get empty values.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        readable = box.lenient(.readable, true)
        supported = box.lenient(.supported, true)
        protection = box.lenient(.protection, DiscProtection(protected: false, message: nil, reasons: []))
        notes = box.lenient(.notes, [])
        warnings = box.lenient(.warnings, [])
        errors = box.lenient(.errors, [])
        unsupported = box.lenient(.unsupported, [])
        versions = box.lenient(.versions, [])
    }
}

/// What the protection check found. A protected disc is an ordinary answer, not an error: nothing else is offered for it.
struct DiscProtection: Decodable {
    /// True when the disc shows copy protection.
    var protected: Bool
    /// The engine's plain sentence, when it gave one.
    var message: String?
    /// Short machine words for what was seen (not shown).
    var reasons: [String]

    private enum Keys: String, CodingKey { case protected, message, reasons }

    /// Plain memberwise creation, for the fallback value.
    init(protected: Bool, message: String?, reasons: [String]) { self.protected = protected; self.message = message; self.reasons = reasons }

    /// Decodes the check's result.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        protected = box.lenient(.protected, false)
        message = box.lenientOptional(.message)
        reasons = box.lenient(.reasons, [])
    }
}

/// One chapter of a version.
struct DiscChapter: Decodable, Equatable {
    /// The chapter's number on the disc.
    var number: Int
    /// Where it starts, in seconds from the start of the version.
    var startSeconds: Double
    private enum Keys: String, CodingKey { case number, startSeconds = "start_seconds" }
    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        number = box.lenient(.number, 0)
        startSeconds = box.lenient(.startSeconds, 0)
    }
}

/// One play item of a version; only how many there are matters here (it is sent back as `expect`).
struct DiscItem: Decodable, Equatable {
    /// How long the item plays.
    var durationSeconds: Double
    private enum Keys: String, CodingKey { case durationSeconds = "duration_seconds" }
    /// Decodes with a default.
    init(from decoder: Decoder) throws { durationSeconds = try decoder.container(keyedBy: Keys.self).lenient(.durationSeconds, 0) }
}

/// A place where another version differs from this one.
struct DiscDifference: Decodable, Equatable {
    /// Where it starts, in seconds.
    var startSeconds: Double
    /// How long it lasts, in seconds.
    var seconds: Double
    private enum Keys: String, CodingKey { case startSeconds = "start_seconds", seconds }
    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        startSeconds = box.lenient(.startSeconds, 0)
        seconds = box.lenient(.seconds, 0)
    }
}

/// How much one version shares with another.
struct DiscShare: Decodable, Equatable {
    /// The id of the other version.
    var with: String
    /// How many seconds are the same.
    var sharedSeconds: Double
    /// Where they differ (in this version).
    var differentHere: [DiscDifference]
    private enum Keys: String, CodingKey { case with, sharedSeconds = "shared_seconds", differentHere = "different_here" }
    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        with = box.lenient(.with, "")
        sharedSeconds = box.lenient(.sharedSeconds, 0)
        differentHere = box.lenient(.differentHere, [])
    }
}

/// A sound or subtitle track (only what the sheet needs).
struct DiscTrack: Decodable, Equatable {
    /// The format's name as the engine gives it.
    var codec: String?
    /// The language code, when the disc says one.
    var language: String?
    private enum Keys: String, CodingKey { case codec, language }
    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        codec = box.lenientOptional(.codec)
        language = box.lenientOptional(.language)
    }
}

/// An extra path of a Blu-ray playlist that is left out (menus, slideshow sound and so on).
struct DiscSubPath: Decodable, Equatable {
    /// Its plain name.
    var name: String
    private enum Keys: String, CodingKey { case name }
    /// Decodes with a default.
    init(from decoder: Decoder) throws { name = try decoder.container(keyedBy: Keys.self).lenient(.name, "extra path") }
}

/// One thing the disc can play from start to end: a DVD title or a Blu-ray playlist (snake_case in the engine's answer).
struct DiscVersion: Decodable, Identifiable {
    /// "title01" on a DVD, "00000" on a Blu-ray.
    var id: String
    /// The DVD title number (DVD only).
    var title: Int?
    /// The DVD title set (DVD only).
    var vts: Int?
    /// The engine's name for the playlist.
    var playlist: String
    /// How long it plays.
    var durationSeconds: Double
    /// Its chapters.
    var chapters: [DiscChapter]
    /// Its play items (only their count is used).
    var items: [DiscItem]
    /// How many angles it has.
    var angles: Int
    /// True when it has more than one angle.
    var hasAngles: Bool
    /// True when disc programs may decide what plays.
    var mayChooseScenes: Bool
    /// Why (plain sentences).
    var mayChooseReasons: [String]
    /// The id of an identical version listed earlier, if any.
    var duplicateOf: String?
    /// What it shares with other versions.
    var shares: [DiscShare]
    /// Parts of the disc this version needs that are missing.
    var missingClips: [String]
    /// Things in this version that cannot be saved (plain sentences).
    var notSupported: [String]
    /// Plain warnings about this version.
    var warnings: [String]
    /// Extra paths left out.
    var subPaths: [DiscSubPath]
    /// Its sound tracks.
    var audio: [DiscTrack]
    /// Its subtitle tracks.
    var subtitles: [DiscTrack]

    private enum Keys: String, CodingKey {
        case id, title, vts, playlist, chapters, items, angles, shares, warnings, audio, subtitles
        case durationSeconds = "duration_seconds", hasAngles = "has_angles", mayChooseScenes = "may_choose_scenes"
        case mayChooseReasons = "may_choose_reasons", duplicateOf = "duplicate_of", missingClips = "missing_clips"
        case notSupported = "not_supported", subPaths = "sub_paths"
    }

    /// Decodes a version; every field but `id` has a safe default, so a field the engine adds or changes cannot break the list.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        id = try box.decode(String.self, forKey: .id)
        title = box.lenientOptional(.title)
        vts = box.lenientOptional(.vts)
        playlist = box.lenient(.playlist, "")
        durationSeconds = box.lenient(.durationSeconds, 0)
        chapters = box.lenient(.chapters, [])
        items = box.lenient(.items, [])
        angles = max(1, box.lenient(.angles, 1))
        hasAngles = box.lenient(.hasAngles, false)
        mayChooseScenes = box.lenient(.mayChooseScenes, false)
        mayChooseReasons = box.lenient(.mayChooseReasons, [])
        duplicateOf = box.lenientOptional(.duplicateOf)
        shares = box.lenient(.shares, [])
        missingClips = box.lenient(.missingClips, [])
        notSupported = box.lenient(.notSupported, [])
        warnings = box.lenient(.warnings, [])
        subPaths = box.lenient(.subPaths, [])
        audio = box.lenient(.audio, [])
        subtitles = box.lenient(.subtitles, [])
    }
}

/// One output the engine suggests: one distinct version at one angle.
struct DiscOutput: Decodable, Equatable {
    /// The version's id.
    var versionId: String
    /// The angle (from 1).
    var angle: Int
    /// The file name the engine suggests; it always ends in .mkv (the app swaps the extension).
    var suggestedName: String
}

/// The scenes the person may pick from.
struct DiscScenePool: Decodable {
    /// False when the disc offers none (a protected disc, or too many scenes).
    var offered: Bool
    /// Why not, in a plain sentence.
    var reason: String?
    /// The scenes, grouped (a DVD title set; all of a Blu-ray's playlists).
    var groups: [DiscSceneGroup]
    /// The straight path of each distinct version.
    var versionPaths: [String: [DiscScenePick]]

    private enum Keys: String, CodingKey { case offered, reason, groups, versionPaths }

    /// The value for a disc that offers nothing.
    static let none = DiscScenePool(offered: false, reason: nil, groups: [], versionPaths: [:])

    /// Plain memberwise creation.
    init(offered: Bool, reason: String?, groups: [DiscSceneGroup], versionPaths: [String: [DiscScenePick]]) {
        self.offered = offered; self.reason = reason; self.groups = groups; self.versionPaths = versionPaths
    }

    /// Decodes the pool; a missing part is empty.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        offered = box.lenient(.offered, false)
        reason = box.lenientOptional(.reason)
        groups = box.lenient(.groups, [])
        versionPaths = box.lenient(.versionPaths, [:])
    }
}

/// A set of scenes that can be joined together (a DVD title set, or all of a Blu-ray's playlists).
struct DiscSceneGroup: Decodable, Identifiable {
    /// "vts01" on a DVD, "disc" on a Blu-ray.
    var id: String
    /// "Title set 1" or "All playlists".
    var label: String
    /// The scene ids in the order the disc has them.
    var order: [String]
    /// The disc's own runs of scenes ("Chain 1" and so on).
    var sections: [DiscSceneSection]
    /// Every scene in the group.
    var scenes: [DiscScene]

    private enum Keys: String, CodingKey { case id, label, order, sections, scenes }

    /// Decodes with defaults for the parts that may be missing.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        id = try box.decode(String.self, forKey: .id)
        label = box.lenient(.label, id)
        order = box.lenient(.order, [])
        sections = box.lenient(.sections, [])
        scenes = box.lenient(.scenes, [])
    }
}

/// One run of scenes the disc plays (a DVD chain, or a Blu-ray playlist).
struct DiscSceneSection: Decodable, Identifiable {
    /// The engine's id for it.
    var id: String
    /// The label shown ("Chain 1").
    var label: String
    /// The listed versions that follow exactly this run.
    var versionIds: [String]
    /// True when disc programs may decide what plays here.
    var mayChoose: Bool
    /// The scenes of the run, in order.
    var entries: [DiscSceneEntry]

    private enum Keys: String, CodingKey { case id, label, versionIds, mayChoose, entries }

    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        id = try box.decode(String.self, forKey: .id)
        label = box.lenient(.label, id)
        versionIds = box.lenient(.versionIds, [])
        mayChoose = box.lenient(.mayChoose, false)
        entries = box.lenient(.entries, [])
    }
}

/// One place in a section where a scene plays.
struct DiscSceneEntry: Decodable, Equatable {
    /// The scene's id.
    var scene: String
    /// True when the disc joins the scene seamlessly to the one before it.
    var seamlessFromPrevious: Bool
    /// True when the disc joins the scene seamlessly to the next.
    var seamlessToNext: Bool

    private enum Keys: String, CodingKey { case scene, seamlessFromPrevious, seamlessToNext }

    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        scene = try box.decode(String.self, forKey: .scene)
        seamlessFromPrevious = box.lenient(.seamlessFromPrevious, false)
        seamlessToNext = box.lenient(.seamlessToNext, false)
    }
}

/// The smallest piece of a disc the person can pick (a DVD cell, a Blu-ray play item).
struct DiscScene: Decodable, Identifiable {
    /// The scene's id ("vts01-vob1-cell2", "00000/3").
    var id: String
    /// How long it plays (angle 1).
    var seconds: Double
    /// How many angles it has.
    var angles: Int
    /// How long each angle plays.
    var angleSeconds: [Double]
    /// True when the disc lets angles be switched seamlessly here.
    var seamlessAngleChange: Bool
    /// Where the disc's chapters start inside it.
    var chapterStarts: [Double]
    /// True when part of it is missing or unreadable.
    var missing: Bool
    /// The id of an identical scene, if any.
    var sameAs: String?
    /// Which tracks it holds (text; two scenes with equal text can be joined exactly).
    var streams: String
    /// What the engine expects to find (sent back so a changed disc is noticed).
    var expect: String

    private enum Keys: String, CodingKey { case id, seconds, angles, angleSeconds, seamlessAngleChange, chapterStarts, missing, sameAs, streams, expect }

    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        id = try box.decode(String.self, forKey: .id)
        seconds = box.lenient(.seconds, 0)
        angles = max(1, box.lenient(.angles, 1))
        angleSeconds = box.lenient(.angleSeconds, [])
        seamlessAngleChange = box.lenient(.seamlessAngleChange, false)
        chapterStarts = box.lenient(.chapterStarts, [])
        missing = box.lenient(.missing, false)
        sameAs = box.lenientOptional(.sameAs)
        streams = box.lenient(.streams, "")
        expect = box.lenient(.expect, "")
    }
}

/// One scene in a path: which scene, at which angle, and what the engine expects of it.
struct DiscScenePick: Codable, Equatable {
    /// The scene's id.
    var id: String
    /// The angle (from 1).
    var angle: Int
    /// What the engine expects of the scene; left out in `versionPaths` and filled in from the scenes.
    var expect: String?
}

/// The answer of `--check-disc-path`.
struct DiscPathCheck: Decodable, Equatable {
    /// True when the path can be saved.
    var ok: Bool
    /// Plain sentences saying why not.
    var problems: [String]
    /// Plain sentences about joins the disc does not play one after the other, and similar.
    var notes: [String]
    /// How long the saved file will play.
    var durationSeconds: Double
    /// How many chapters it will have.
    var chapterCount: Int
    /// How many scenes were checked.
    var scenes: Int
    /// The file name the engine suggests (ends in .mkv).
    var suggestedName: String

    private enum Keys: String, CodingKey { case ok, problems, notes, durationSeconds, chapterCount, scenes, suggestedName }

    /// Decodes with defaults.
    init(from decoder: Decoder) throws {
        let box = try decoder.container(keyedBy: Keys.self)
        ok = box.lenient(.ok, false)
        problems = box.lenient(.problems, [])
        notes = box.lenient(.notes, [])
        durationSeconds = box.lenient(.durationSeconds, 0)
        chapterCount = box.lenient(.chapterCount, 0)
        scenes = box.lenient(.scenes, 0)
        suggestedName = box.lenient(.suggestedName, "")
    }
}

/// One line of `--disc-scene-pictures`: a picture's file or why there is none.
struct DiscPictureLine: Decodable, Equatable {
    /// The scene's id.
    var id: String?
    /// The angle.
    var angle: Int?
    /// The picture file, when it was made.
    var path: String?
    /// A plain sentence, when it was not.
    var error: String?
}

/// Why a disc command did not give an answer: one plain sentence for the person.
struct DiscFailure: Error, Equatable, LocalizedError {
    /// The plain sentence.
    var message: String
    /// Lets `error.localizedDescription` show the sentence.
    var errorDescription: String? { message }
}

// MARK: - What the sheet builds

/// One row of the version list, built once from the listing.
struct DiscVersionRow: Identifiable, Equatable {
    /// The version's id.
    var id: String
    /// N of "Version N": the position among the distinct versions, from 1.
    var number: Int
    /// "Title 3" (DVD) or "Playlist 00002" (Blu-ray).
    var discLabel: String
    /// How long it plays.
    var seconds: Double
    /// How many chapters it has.
    var chapterCount: Int
    /// How many angles it has.
    var angles: Int
    /// The disc labels of the identical versions folded into this row ("Title 3", "Title 4").
    var duplicates: [String]
    /// True when this version or any identical one may have its scenes chosen by disc programs.
    var mayChoose: Bool
    /// The reasons, without repeats, in order.
    var mayChooseReasons: [String]
    /// One plain line for each version this one shares scenes with.
    var shares: [String]
    /// The names of the extra paths left out.
    var leftOut: [String]
    /// What stops or limits saving it as listed, in plain sentences.
    var problems: [String]
    /// False when parts are missing or something in it cannot be saved.
    var canSaveAsListed: Bool
    /// True for a DVD that has picture subtitles (used for the MP4 and MOV hint).
    var hasPictureSubtitles: Bool
    /// The DVD title set, for the scene list.
    var vts: Int?
}

/// One job for the queue, made by the sheet and taken by the Workflow.
struct DiscQueueRequest: Equatable {
    /// What was opened.
    var source: DiscSourceSpec
    /// The folder the file is saved in.
    var folder: URL
    /// The whole file name, with its extension.
    var outputName: String
    /// `["--save-disc", <json>]`.
    var arguments: [String]
    /// "Version 2 · angle 1 of 3 · MKV" or "Version 1 · your own path of 7 scenes · MKV".
    var settingsSummary: String
}

/// What the sheet needs from the main window. The Workflow fills it in.
struct DiscQueueHost {
    /// True when waiting jobs may be changed (no job is running from a tab).
    var canAdd: @MainActor () -> Bool
    /// For a folder, a test of whether a file name there is already taken or promised to a queued job.
    var takenNames: @MainActor (URL) -> (String) -> Bool
    /// Adds the jobs in order. nil means all were added; otherwise one plain sentence and nothing was added.
    var add: @MainActor ([DiscQueueRequest]) -> String?
}

/// A request to open the sheet; `url` nil means start at "choose a disc".
struct DiscOpening: Identifiable {
    /// A new identity each time, so the sheet is made again for each opening.
    let id = UUID()
    /// What to open, or nil to start at the chooser.
    var url: URL?
}

/// Anything that is one row of a person's path and knows which scene it uses (the sheet's own row type conforms).
protocol DiscSceneRow {
    /// The id of the scene the row uses.
    var sceneId: String { get }
}

// MARK: - The rules

/// The pure rules of the Disc sheet. No window, no disk reads except where a function says so.
enum DiscRules {
    // MARK: Opening

    /// The start of the token path a queued job keeps for a disc in a drive (the same text as `FileFacts.volumeToken`).
    static let volumeToken = "/disc-volume:"

    /// The name to show for what a queued job reads: a token path shows the disc's volume name, any other path its last part.
    /// - Parameter path: the job's input path.
    /// - Returns: a name for the row and the messages.
    static func shownName(ofInput path: String) -> String {
        path.hasPrefix(volumeToken) ? String(path.dropFirst(volumeToken.count)) : URL(fileURLWithPath: path).lastPathComponent
    }

    /// Decide what a chosen item is, from names only (nothing is read from any file).
    /// - Parameters:
    ///   - path: the item's path.
    ///   - isDirectory: true for a folder.
    ///   - childNames: the names directly inside it (for a folder).
    ///   - parentChildNames: the names beside it (kept for the caller's convenience; not needed for the decision).
    ///   - isVolumeRoot: true when the disc root this item points at is the top of a mounted volume.
    /// - Returns: the engine's source spec, or nil when it is not a disc image or a disc folder.
    static func classify(path: String, isDirectory: Bool, childNames: [String], parentChildNames: [String], isVolumeRoot: Bool) -> DiscSourceSpec? {
        let url = URL(fileURLWithPath: path)
        // A file: only an ISO image qualifies.
        if !isDirectory { return url.pathExtension.lowercased() == "iso" ? .iso(path) : nil }
        // The folder that is the disc's root: VIDEO_TS or BDMV themselves point at their parent.
        let name = url.lastPathComponent.uppercased()
        let root: URL
        if name == "VIDEO_TS" || name == "BDMV" {
            root = url.deletingLastPathComponent()
        } else if childNames.contains(where: { ["VIDEO_TS", "BDMV", "AUDIO_TS"].contains($0.uppercased()) }) {
            root = url
        } else {
            return nil
        }
        // A volume root straight under /Volumes is a disc in a drive; any other folder is a disc folder.
        if isVolumeRoot && root.deletingLastPathComponent().path == "/Volumes" { return .volume(root.lastPathComponent) }
        return .folder(root.path)
    }

    /// The same decision for a real item. Reads only whether it is a folder or a volume and the top-level names of folders.
    /// - Parameter url: the item.
    /// - Returns: the source spec, or nil.
    static func classify(url: URL) -> DiscSourceSpec? {
        let keys: Set<URLResourceKey> = [.isDirectoryKey, .isVolumeKey]
        let isDirectory = (try? url.resourceValues(forKeys: keys))?.isDirectory ?? false
        let names = isDirectory ? ((try? FileManager.default.contentsOfDirectory(atPath: url.path)) ?? []) : []
        // The folder that would be the root decides whether the volume rule applies.
        let upper = url.lastPathComponent.uppercased()
        let rootURL = (isDirectory && (upper == "VIDEO_TS" || upper == "BDMV")) ? url.deletingLastPathComponent() : url
        let isVolume = (try? rootURL.resourceValues(forKeys: [.isVolumeKey]))?.isVolume ?? false
        return classify(path: url.path, isDirectory: isDirectory, childNames: names, parentChildNames: [], isVolumeRoot: isVolume)
    }

    /// The discs that are in drives now: mounted volumes directly under /Volumes whose top level holds VIDEO_TS or BDMV.
    /// - Returns: each disc's volume name and "DVD" or "Blu-ray". Reads only top-level names; asks the system which volumes exist.
    static func mountedDiscs() -> [(name: String, kind: String)] {
        let urls = FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: [.volumeNameKey], options: [.skipHiddenVolumes]) ?? []
        var found: [(name: String, kind: String)] = []
        for url in urls where url.deletingLastPathComponent().path == "/Volumes" {
            let names = ((try? FileManager.default.contentsOfDirectory(atPath: url.path)) ?? []).map { $0.uppercased() }
            if names.contains("VIDEO_TS") { found.append((url.lastPathComponent, "DVD")) }
            else if names.contains("BDMV") { found.append((url.lastPathComponent, "Blu-ray")) }
        }
        return found.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    // MARK: Where files may be saved

    /// The places a file must never be saved in or under.
    /// - Returns: for a folder, its root, VIDEO_TS and BDMV; for a disc in a drive, /Volumes/<name>; for an image, nothing
    ///   (the engine checks the real mount at run time).
    static func sourcePlaces(_ spec: DiscSourceSpec) -> [String] {
        switch spec {
        case .folder(let root): return [root, root + "/VIDEO_TS", root + "/BDMV"]
        case .volume(let name): return ["/Volumes/" + name]
        case .iso: return []
        }
    }

    /// What is wrong with the chosen output folder, as one plain sentence, or nil when it is fine.
    /// - Parameters:
    ///   - folder: the folder, or nil when none is chosen.
    ///   - spec: what was opened.
    ///   - writable: asks whether a path can be written to.
    ///   - exists: asks whether a path is a folder that exists.
    static func folderProblem(folder: URL?, spec: DiscSourceSpec, writable: (String) -> Bool, exists: (String) -> Bool) -> String? {
        guard let folder else { return "Choose a folder to save the files in." }
        let name = folder.lastPathComponent
        if !exists(folder.path) { return "The folder \(name) is no longer there. Choose another folder." }
        // Compare real paths (links followed), each with a trailing slash, so "/a/b" is not "inside" "/a/bc".
        func resolved(_ path: String) -> String {
            let real = URL(fileURLWithPath: path).resolvingSymlinksInPath().standardizedFileURL.path
            return real.hasSuffix("/") ? real : real + "/"
        }
        let target = resolved(folder.path)
        for place in sourcePlaces(spec) {
            let home = resolved(place)
            if target == home || target.hasPrefix(home) { return DiscTexts.inside }
        }
        if !writable(folder.path) { return "MeedyaMuxer cannot save in \(name). Choose another folder." }
        return nil
    }

    /// A suggested name without its ".mkv" (any capitals).
    static func outputStem(suggested: String) -> String {
        suggested.lowercased().hasSuffix(".mkv") ? String(suggested.dropLast(4)) : suggested
    }

    /// The names for several files of one Add: each is made by the ordinary default-name rule, and a name planned earlier in
    /// the same call counts as taken, so two files of one Add never share a name.
    /// - Parameters:
    ///   - stems: the names without extension.
    ///   - ext: the extension without its dot ("mkv", "mp4", "mov").
    ///   - folder: where the files will be saved.
    ///   - fat: true when the drive is FAT or exFAT.
    ///   - taken: asks whether a whole file name is already taken in the folder or promised to a queued job.
    static func plannedNames(stems: [String], ext: String, folder: URL, fat: Bool, taken: (String) -> Bool) -> [OutputNamePlan] {
        var promised = Set<String>()
        var plans: [OutputNamePlan] = []
        for stem in stems {
            let plan = OutputNamer.defaultPlan(pattern: "{name}", source: stem, extension: ext, folder: folder.path, fat: fat,
                                               taken: { taken($0) || promised.contains(OutputNameRules.key($0)) })
            promised.insert(OutputNameRules.key(plan.name))
            plans.append(plan)
        }
        return plans
    }

    // MARK: The version list

    /// h:mm:ss, rounded to whole seconds (halves go to the even second, as the engine's own clock does).
    static func clock(_ seconds: Double) -> String {
        let total = Int(seconds.rounded(.toNearestOrEven))
        return String(format: "%d:%02d:%02d", total / 3600, (total / 60) % 60, total % 60)
    }

    /// "Title 3" on a DVD, "Playlist 00002" on a Blu-ray.
    static func discLabel(_ version: DiscVersion, kind: String) -> String {
        if kind == "dvd" { return "Title \(version.title ?? Int(version.id.drop { !$0.isNumber }) ?? 0)" }
        return "Playlist \(version.id)"
    }

    /// One plain line about what a version shares with another.
    /// - Parameters:
    ///   - share: the engine's entry.
    ///   - numberOf: the "Version N" number of a version id, or nil when that version is not a row of its own.
    ///   - labelOf: the disc label to use when it is not (the id itself by default).
    static func sharesLine(_ share: DiscShare, numberOf: (String) -> Int?, labelOf: (String) -> String = { $0 }) -> String {
        let other = numberOf(share.with).map { "Version \($0)" } ?? labelOf(share.with)
        var line = "Shares \(clock(share.sharedSeconds)) with \(other)"
        if let first = share.differentHere.first {
            line += "; differs at \(clock(first.startSeconds)) for \(clock(first.seconds))"
            let more = share.differentHere.count - 1
            if more > 0 { line += "; and \(more) more place" + (more == 1 ? "" : "s") }
        }
        return line
    }

    /// The version list: one row for each distinct version, in the engine's order (longest first).
    static func versionRows(_ listing: DiscListing) -> [DiscVersionRow] {
        let all = listing.description.versions
        let distinct = all.filter { $0.duplicateOf == nil }
        var numbers: [String: Int] = [:]
        for (index, version) in distinct.enumerated() { numbers[version.id] = index + 1 }
        let labels = Dictionary(all.map { ($0.id, discLabel($0, kind: listing.kind)) }, uniquingKeysWith: { first, _ in first })
        return distinct.enumerated().map { index, version in
            let copies = all.filter { $0.duplicateOf == version.id }
            var reasons: [String] = []
            for reason in version.mayChooseReasons + copies.flatMap(\.mayChooseReasons) where !reasons.contains(reason) { reasons.append(reason) }
            var problems: [String] = []
            if !version.missingClips.isEmpty { problems.append("Some parts of this version are missing or unreadable, so it cannot be saved as listed.") }
            problems += version.notSupported + version.warnings
            return DiscVersionRow(
                id: version.id, number: index + 1, discLabel: labels[version.id] ?? version.id, seconds: version.durationSeconds,
                chapterCount: version.chapters.count, angles: version.angles, duplicates: copies.map { labels[$0.id] ?? $0.id },
                mayChoose: version.mayChooseScenes || copies.contains { $0.mayChooseScenes }, mayChooseReasons: reasons,
                shares: version.shares.map { sharesLine($0, numberOf: { numbers[$0] }, labelOf: { labels[$0] ?? $0 }) },
                leftOut: version.subPaths.map(\.name), problems: problems,
                canSaveAsListed: version.missingClips.isEmpty && version.notSupported.isEmpty,
                hasPictureSubtitles: listing.kind == "dvd" && !version.subtitles.isEmpty, vts: version.vts)
        }
    }

    /// What is ticked when the list first appears: angle 1 of the longest version that can be saved as listed; nothing else.
    /// - Returns: version id to the set of ticked angles (empty dictionary when nothing can be saved).
    static func defaultTicks(_ rows: [DiscVersionRow]) -> [String: Set<Int>] {
        guard let first = rows.first(where: \.canSaveAsListed) else { return [:] }
        return [first.id: [1]]
    }

    /// The sentence to show instead of the version list when the disc cannot be offered, or nil when it can.
    static func refusal(_ listing: DiscListing) -> String? {
        let description = listing.description
        if description.protection.protected {
            let message = description.protection.message ?? ""
            return message.isEmpty ? DiscTexts.protected : message
        }
        if !description.readable || !description.supported {
            let reasons = (description.errors + description.unsupported).joined(separator: " ")
            return reasons.isEmpty ? "This disc cannot be saved." : reasons
        }
        if description.versions.allSatisfy({ $0.duplicateOf != nil }) { return "This disc lists nothing that can be saved." }
        return nil
    }

    // MARK: The queued job's arguments

    // The numbers a job checks the disc against before it copies anything.
    private struct Expect: Encodable {
        var duration_seconds: Double
        var items: Int
    }
    // A listed version and angle, as the engine's `--save-disc` reads it.
    private struct VersionJob: Encodable {
        var source: DiscSourceSpec
        var version: String
        var angle: Int
        var destination: String
        var expect: Expect
        /// What a DVD's picture subtitles become in an MP4 (D-547); absent from the job when nil.
        var dvdSubtitlesMP4: String?
    }
    // The person's own path, as the engine's `--save-disc` reads it (no `angle` key: each scene has its own).
    private struct PathJob: Encodable {
        var source: DiscSourceSpec
        var version: String
        var scenes: [DiscScenePick]
        var chapters: String
        var destination: String
        var expect: Expect
        /// What a DVD's picture subtitles become in an MP4 (D-547); absent from the job when nil.
        var dvdSubtitlesMP4: String?
    }

    // JSON text with sorted keys and slashes left as they are, so the saved queue is readable and comparable.
    private static func json<T: Encodable>(_ value: T) -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return String(decoding: (try? encoder.encode(value)) ?? Data(), as: UTF8.self)
    }

    /// The arguments for saving one listed version at one angle. The source is the image's own path (never a mount path).
    /// - Parameters:
    ///   - listing: the listing the person saw.
    ///   - version: the version.
    ///   - angle: the angle, from 1.
    ///   - destination: the whole output path (the extension picks the format).
    ///   - dvdSubtitles: the DVD picture subtitle choice frozen into the job ("both", "text" or "keep"; D-547), or nil to leave it out.
    /// - Returns: `["--save-disc", <json>]`.
    static func versionJob(listing: DiscListing, version: DiscVersion, angle: Int, destination: URL, dvdSubtitles: String? = nil) -> [String] {
        ["--save-disc", json(VersionJob(source: listing.source, version: version.id, angle: angle, destination: destination.path,
                                        expect: Expect(duration_seconds: version.durationSeconds, items: version.items.count),
                                        dvdSubtitlesMP4: dvdSubtitles))]
    }

    /// The arguments for saving the person's own path of scenes. Never call it with an empty list.
    /// - Parameters:
    ///   - listing: the listing the person saw.
    ///   - version: the version the path started from (it names the title set a DVD path must stay in).
    ///   - picks: the ticked scenes, in order.
    ///   - everyScene: true for "a chapter at every scene".
    ///   - destination: the whole output path.
    ///   - dvdSubtitles: the DVD picture subtitle choice frozen into the job ("both", "text" or "keep"; D-547), or nil to leave it out.
    static func pathJob(listing: DiscListing, version: DiscVersion, picks: [DiscScenePick], everyScene: Bool, destination: URL, dvdSubtitles: String? = nil) -> [String] {
        let seconds = pathSeconds(pool: listing.scenePool, picks: picks)
        return ["--save-disc", json(PathJob(source: listing.source, version: version.id, scenes: picks, chapters: everyScene ? "every-scene" : "disc",
                                            destination: destination.path, expect: Expect(duration_seconds: seconds, items: picks.count),
                                            dvdSubtitlesMP4: dvdSubtitles))]
    }

    // MARK: Scenes

    // Every scene of the pool with the group it is in.
    private static func lookup(_ pool: DiscScenePool) -> [String: (scene: DiscScene, group: DiscSceneGroup)] {
        var found: [String: (scene: DiscScene, group: DiscSceneGroup)] = [:]
        for group in pool.groups { for scene in group.scenes where found[scene.id] == nil { found[scene.id] = (scene, group) } }
        return found
    }

    /// The problems the sheet can see from the listing alone, in the engine's order and words (the engine's own check adds the rest).
    /// - Parameters:
    ///   - pool: the scenes of the disc.
    ///   - version: the version the path started from.
    ///   - kind: "dvd" or "bluray".
    ///   - picks: the ticked scenes, in order.
    static func localProblems(pool: DiscScenePool, version: DiscVersion, kind: String, picks: [DiscScenePick]) -> [String] {
        if picks.isEmpty { return [DiscTexts.empty] }
        if picks.count > 500 { return [DiscTexts.tooMany] }
        let scenes = lookup(pool)
        // A DVD path must stay in the version's own title set; a Blu-ray path must keep one set of tracks.
        let allowed = version.vts.map { String(format: "vts%02d", $0) }
        var firstStreams: String?
        var problems: [String] = []
        for (index, pick) in picks.enumerated() {
            let position = index + 1
            // A scene the pool does not have (or no longer matches) is the engine's to report as "listed again".
            guard let found = scenes[pick.id], pick.expect == nil || found.scene.expect == pick.expect else { continue }
            let scene = found.scene
            if scene.missing { problems.append(DiscTexts.missing(position)) }
            if pick.angle < 1 || pick.angle > scene.angles { problems.append(DiscTexts.angle(position, has: scene.angles, wanted: pick.angle)) }
            if position > 1, picks[index - 1].id == pick.id, picks[index - 1].angle == pick.angle { problems.append(DiscTexts.repeated(position)) }
            if let allowed, found.group.id != allowed {
                let digits = found.group.id.dropFirst(3)
                problems.append(DiscTexts.otherSet(position, set: Int(digits) ?? 0))
            }
            if firstStreams == nil { firstStreams = scene.streams }
            else if allowed == nil, scene.streams != firstStreams { problems.append(DiscTexts.tracks(position)) }
        }
        return problems
    }

    /// The rows sorted into the disc's own order of scenes; rows using the same scene keep their order, and rows whose scene is not in the group go last.
    static func discOrder<Row: DiscSceneRow>(rows: [Row], group: DiscSceneGroup) -> [Row] {
        var place: [String: Int] = [:]
        for (index, id) in group.order.enumerated() where place[id] == nil { place[id] = index }
        return rows.enumerated().sorted { left, right in
            let a = place[left.element.sceneId] ?? Int.max, b = place[right.element.sceneId] ?? Int.max
            return a != b ? a < b : left.offset < right.offset
        }.map(\.element)
    }

    /// The straight path of a version as picks, with what the engine expects filled in from the scenes.
    static func startFrom(pool: DiscScenePool, versionId: String) -> [DiscScenePick] {
        let scenes = lookup(pool)
        return (pool.versionPaths[versionId] ?? []).map { DiscScenePick(id: $0.id, angle: $0.angle, expect: scenes[$0.id]?.scene.expect ?? $0.expect) }
    }

    /// The scene's place in the disc's order, from 1 ("Disc scene 12"); 0 when the group does not have it.
    static func sceneNumber(group: DiscSceneGroup, id: String) -> Int { (group.order.firstIndex(of: id) ?? -1) + 1 }

    /// The numbers of the versions whose straight path holds the scene ("Also in Version 1, 2").
    static func alsoIn(pool: DiscScenePool, sceneId: String, rows: [DiscVersionRow]) -> [Int] {
        rows.filter { row in pool.versionPaths[row.id]?.contains { $0.id == sceneId } ?? false }.map(\.number)
    }

    /// How long a path plays: each scene's length at its chosen angle.
    static func pathSeconds(pool: DiscScenePool, picks: [DiscScenePick]) -> Double {
        let scenes = lookup(pool)
        return picks.reduce(0) { total, pick in
            guard let scene = scenes[pick.id]?.scene else { return total }
            let seconds = (pick.angle >= 1 && pick.angle <= scene.angleSeconds.count) ? scene.angleSeconds[pick.angle - 1] : scene.seconds
            return total + seconds
        }
    }

    // MARK: Reading what a command printed

    /// Decide how a disc command ended.
    /// - Parameters:
    ///   - prefix: the answer line's tag (such as "MEEDYA_DISC=").
    ///   - status: the exit status.
    ///   - lines: every line it printed.
    /// - Returns: the JSON after the last answer line when the exit was clean; otherwise one plain sentence (the engine's own
    ///   "Disc: ..." line, a stop line, the last plain line, or a fixed sentence).
    static func outcome(prefix: String, status: Int32, lines: [String]) -> Result<Data, DiscFailure> {
        if status == 0, let line = lines.last(where: { $0.hasPrefix(prefix) }) { return .success(Data(line.dropFirst(prefix.count).utf8)) }
        if let line = lines.last(where: { $0.hasPrefix("Disc: ") }) { return .failure(DiscFailure(message: String(line.dropFirst("Disc: ".count)))) }
        if let line = lines.last(where: { $0.hasPrefix("Stopped at your request") }) { return .failure(DiscFailure(message: line)) }
        if let line = lines.last(where: { !$0.isEmpty && !$0.hasPrefix("MEEDYA_") && !$0.hasPrefix(" ") && !$0.hasPrefix("\t") }) {
            return .failure(DiscFailure(message: line))
        }
        return .failure(DiscFailure(message: DiscTexts.unreadable))
    }
}
