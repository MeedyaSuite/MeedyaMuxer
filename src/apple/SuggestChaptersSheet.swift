// The "Suggest Chapters..." sheet: the job and reply types, the settings, the model and the sheet itself (#294, D-264 to D-272).
// Copyright © 2026 MWBM Partners. All rights reserved.

// What this file is for: the person asks the app to look through the whole file for good places to start chapters (scene
// changes, black pictures, silences, or a regular step) and gets a list to tick, rename and add. Nothing is added until the
// person presses Add, adding is ONE Undo step, Cancel changes nothing, and nothing reaches the file until the chapters are
// saved in the usual way (D-264, D-265).
//
// How it fits the project: the looking is done by the Python worker (`--chapter-analyse` reads the file once and keeps the
// signals; `--chapter-suggest` turns them into a list from the settings, and with `action` "add" puts chosen rows into a
// chapter document, "clear" empties the analysis cache), so the app and the worker cannot disagree. The reading of the
// worker's lines is in ChapterWorkerStream.swift, and the editor opens the sheet from ChapterEditor.swift.
// The app makes no network request here (D-272): everything runs on this Mac.

// SwiftUI draws the sheet and supplies ObservableObject; AppKit gives NSImage for the picture preview.
import SwiftUI

// MARK: - Job and reply types (plain values, no window needed)

/// `--chapter-analyse`: read the file once and keep what was found in the cache folder.
struct SuggestAnalyseJob: Encodable {
    // The media file.
    var source: String
    // The folder that holds stored analyses.
    var cache: String
    // The sound track to listen to (a stream number), or nil for the worker's own choice (left out of the JSON when nil).
    var soundTrack: Int?
    // The settings now in use: the worker only answers from the summary in the .meedyameta file when it covers these (#539).
    var settings: SuggestSettings?
    // Keep a summary of the analysis in the .meedyameta file after a full scan (off unless the person turns it on, #539).
    var keepSummary: Bool
    // Look for a summary in the .meedyameta file first; follows the "Read .meedyameta files beside media" setting (#539).
    var readSummary: Bool
}

/// What the stored analysis holds, as the worker's summary says.
struct SuggestSummary: Decodable, Equatable {
    // How many pictures were read.
    var pictures: Int?
    // Whether the file has pictures and readable sound.
    var hasPictures: Bool?
    var hasSound: Bool?
    // The file's length in nanoseconds.
    var duration: Int64?
    // How far the analysis got (only different from the length for a stopped run).
    var coveredUntilNs: Int64?
    // The sound track used and every sound track the file has (stream numbers).
    var soundTrack: Int?
    var soundTracks: [Int]?
}

/// The reply to `--chapter-analyse`.
struct SuggestAnalyseReply: Decodable, Equatable {
    // Names the stored analysis; `--chapter-suggest` is given it back.
    var key: String
    // True when the analysis was found in the cache and nothing was read.
    var cached: Bool?
    // True when the run was stopped early.
    var partial: Bool?
    // Plain sentences for the person.
    var notes: [String]?
    // What the analysis holds.
    var summary: SuggestSummary
}

/// The settings of one suggestion run. The names are the worker's (`DEFAULTS` in src/engine/chapter_suggest.py) and the defaults
/// below are the same values (D-268); a number that is nil is left out of the job, so the worker uses its own default.
struct SuggestSettings: Codable, Equatable {
    // Which kinds of evidence to use: "scene", "black", "silence" (and "every" for a regular step).
    var sources: [String]
    // How easily a picture change counts as a scene change (0.01 to 1.0; higher finds fewer).
    var sensitivity: Double
    // The least time between two suggestions from pictures, and from sound, in seconds.
    var gapSceneSeconds: Double
    var gapSilenceSeconds: Double
    // How quiet (in dB) and how long (in seconds) a silence must be.
    var silenceDb: Double
    var silenceSeconds: Double
    // How long (in seconds) and how black (per cent) a run of black pictures must be.
    var blackSeconds: Double
    var blackPercent: Int
    // How many seconds before the sound restarts the chapter is placed.
    var leadInSeconds: Double
    // How different two pictures must be for a flash to be set aside (0 to 255).
    var flashDistance: Double
    // Optional: keep only about this many chapters, add one every this many minutes, or split into this many equal parts.
    var aboutCount: Int?
    var everyMinutes: Double?
    var everyParts: Int?
    // Show the weaker suggestions too.
    var showWeak: Bool
    // The name pattern ({n}, {nn} or {nnn} is the chapter number) and the language of the names.
    var pattern: String
    var language: String
    // The part of the file to look at (ns); only set on the copy sent to the worker, for sub-chapters inside a chapter.
    var rangeStartNs: Int64? = nil
    var rangeEndNs: Int64? = nil
    // The shortest the first and the last chapter may be, in seconds (D-345). Optional so settings saved before this one existed
    // still load; nil is left out of the job and the worker uses its own 10 seconds.
    var edgeSeconds: Double? = 10

    /// The safe defaults (D-268), the same as `DEFAULTS` in src/engine/chapter_suggest.py.
    static let defaults = SuggestSettings(
        sources: ["scene", "black", "silence"], sensitivity: 0.40, gapSceneSeconds: 120, gapSilenceSeconds: 30,
        silenceDb: -50, silenceSeconds: 2.0, blackSeconds: 0.3, blackPercent: 98, leadInSeconds: 0.25, flashDistance: 10,
        aboutCount: nil, everyMinutes: nil, everyParts: nil, showWeak: false, pattern: "Chapter {n}", language: "und",
        edgeSeconds: 10)

    /// A source switched on or off, keeping the worker's order.
    /// - Parameters:
    ///   - name: "scene", "black", "silence" or "every".
    ///   - on: whether it should be used.
    mutating func set(source name: String, on: Bool) {
        // Remove it, then put it back in the fixed order when it is wanted.
        let wanted = Set(sources).subtracting([name]).union(on ? [name] : [])
        // The worker's order, so two lists with the same members are equal.
        sources = ["scene", "black", "silence", "every"].filter { wanted.contains($0) }
    }
}

/// Where the person's settings are kept, as one JSON value in the app's settings (a bad value gives the defaults).
enum SuggestSettingsStore {
    // The settings key.
    static let key = "SuggestChaptersSettings"

    /// The saved settings, or the defaults when none are saved or the saved value cannot be read.
    /// - Parameter store: where the settings live (a test passes its own).
    static func load(from store: SettingsStore = UserDefaults.standard) -> SuggestSettings {
        // The stored bytes, if any, decoded; anything else means "defaults".
        guard let data = store.object(forKey: key) as? Data, let saved = try? JSONDecoder().decode(SuggestSettings.self, from: data) else { return .defaults }
        // The saved settings.
        return saved
    }

    /// Remember the settings.
    static func save(_ settings: SuggestSettings, to store: SettingsStore = UserDefaults.standard) {
        // Encoding plain values does not fail; if it did, the old value would stay.
        if let data = try? JSONEncoder().encode(settings) { store.set(data, forKey: key) }
    }

    /// Forget the saved settings, so the defaults apply again (Reset to Defaults).
    static func reset(in store: SettingsStore = UserDefaults.standard) { store.removeObject(forKey: key) }
}

/// The "Add a picture to each new chapter" tick box, remembered between sessions (D-379). It has its OWN setting name,
/// outside the saved Suggest Chapters settings above, so older saved settings stay readable.
enum SuggestPicturesChoice {
    // The settings key, separate from SuggestSettingsStore.key.
    static let key = "SuggestChaptersAddPictures"

    /// The remembered choice; ON when nothing is saved or the saved value is not a yes/no (D-344).
    /// - Parameter store: where the settings live (a test passes its own).
    static func load(from store: SettingsStore = UserDefaults.standard) -> Bool {
        // Only a real yes/no counts; anything else means the default, ON.
        (store.object(forKey: key) as? Bool) ?? true
    }

    /// Remember the choice.
    static func save(_ on: Bool, to store: SettingsStore = UserDefaults.standard) { store.set(on, forKey: key) }
}

/// "Keep a summary of the analysis in the .meedyameta file" (#539, D-348, D-386). OFF unless the person turns it on, because it writes a
/// file beside their media. It has its OWN setting name. Reading a summary follows the existing "Read .meedyameta files beside media"
/// setting (ON when nothing is saved, spec 18.3); turning the keep switch off never removes a summary that is already there.
enum SuggestSummaryChoice {
    // The settings keys: keeping, and the existing switch for reading .meedyameta files beside media.
    static let key = "SuggestChaptersKeepSummary"
    static let readKey = "ReadMeedyametaBesideMedia"

    /// Whether a summary is kept after a full scan; OFF when nothing is saved or the saved value is not a yes/no.
    static func keeps(from store: SettingsStore = UserDefaults.standard) -> Bool { (store.object(forKey: key) as? Bool) ?? false }

    /// Remember the choice.
    static func save(_ on: Bool, to store: SettingsStore = UserDefaults.standard) { store.set(on, forKey: key) }

    /// Whether a summary beside the media may be read; ON when nothing is saved (the setting of spec 18.3).
    static func reads(from store: SettingsStore = UserDefaults.standard) -> Bool { (store.object(forKey: readKey) as? Bool) ?? true }
}

/// `--chapter-suggest`: the list for the stored analysis and these settings.
struct SuggestJob: Encodable {
    // The cache folder and the analysis key.
    var cache: String
    var key: String
    // The settings to use.
    var settings: SuggestSettings
    // Start times (ns) of the chapters the target already has, so the worker can mark "already a chapter".
    var existing: [Int64]
}

/// One suggested chapter.
struct SuggestRow: Decodable, Equatable, Identifiable {
    // The chapter's start time in nanoseconds (an exact picture time, or an exact sample in a sound-only file).
    var ns: Int64
    // The name from the pattern; the sheet lets the person change it.
    var name: String
    // Why it was suggested, in plain words.
    var reasons: [String]
    // "low", "medium" or "high".
    var confidence: String
    // The worker's advice: ticked unless it is already a chapter or weak.
    var ticked: Bool
    // True when a chapter already starts there.
    var alreadyChapter: Bool
    // The picture number (counted from 0, as `--chapter-picture` counts), or nil in a sound-only file.
    var frame: Int?
    // The time is the identity: two suggestions never share one.
    var id: Int64 { ns }
}

/// The totals above the list.
struct SuggestCounts: Decodable, Equatable {
    var total: Int
    var high: Int
    var medium: Int
    var low: Int
    // Weaker suggestions not shown, and flashes set aside.
    var hiddenWeak: Int
    var flashes: Int
    var alreadyChapters: Int
}

/// The reply to `--chapter-suggest`.
struct SuggestReply: Decodable, Equatable {
    var rows: [SuggestRow]
    var counts: SuggestCounts
    // Plain sentences to show under the list (limits reached, a source that was not available, a stopped analysis).
    var notes: [String]
    // True when the analysis was stopped early, so the list covers only part of the file.
    var partial: Bool
}

/// One chosen row sent to the add action.
struct SuggestAddRow: Encodable, Equatable {
    var ns: Int64
    var name: String
}

/// `--chapter-suggest` with `action` "add": put the chosen rows into a document.
struct SuggestAddJob: Encodable {
    // Always "add".
    var action = "add"
    // The checked chapter list.
    var document: ChapterDocument
    // The chapter set the rows go into.
    var edition: Int
    var rows: [SuggestAddRow]
    // "keep" or "replace".
    var mode: String
    // The language of the names.
    var language: String
    // The chapter the rows go inside as sub-chapters (positions from the top), empty for the set itself.
    var parentPath: [Int]
    // Where the last new chapter ends (the file's length).
    var endNs: Int64?
    // The length of one picture, so a sub-chapter is never shorter than one (nil for a sound-only file).
    var frameNs: Int64?
    // True to give each NEW chapter the first frame of its start as a picture (D-344); the file and the folder are then needed.
    var pictures = false
    // The file the frames are taken from (sent only with `pictures`).
    var source: String?
    // The editor tab's own picture folder, where the pictures are stored (sent only with `pictures`).
    var pictureFolder: String?
}

/// `--chapter-suggest` with `action` "pictures": can this file give chapters a picture at all?
struct SuggestPicturesJob: Encodable {
    // Always "pictures".
    var action = "pictures"
    // The file to look at.
    var source: String
}

/// The reply to the pictures check: the plain reason none can be made (Dolby Vision profile 5, HDR that cannot be converted, no pictures), or nil.
struct SuggestPicturesReply: Decodable { var reason: String?; var pictureNote: String? }

/// The reply to the add action.
struct SuggestAddReply: Decodable {
    // The list with the chapters added.
    var document: ChapterDocument
    // How many chapters Replace removed, and how many existing chapter ends were moved to the next new chapter's start.
    var replaced: Int
    var endsMoved: Int?
    // How many chosen rows were left out because a chapter already starts at that time.
    var skipped: Int?
    // How many new chapters got a picture, the chapters (named) whose picture could not be taken, and why none could be made at all.
    var pictures: Int?
    var pictureProblems: [String]?
    var pictureReason: String?
    // The worker's sentence when the new pictures have approximate colours (HDR without the exact filter), or nil (D-368).
    var pictureNote: String?
}

/// `--chapter-suggest` with `action` "clear": empty the analysis cache.
struct SuggestClearJob: Encodable {
    var action = "clear"
    var cache: String
}

/// The reply to the clear action.
struct SuggestClearReply: Decodable { var removed: Int }

// MARK: - Where the chosen chapters go, and the rules about it (no window needed)

/// The place the chosen chapters are added to (D-266).
enum SuggestTarget: Hashable {
    // A plain chapter set, by position (the default is the selected one).
    case set(Int)
    // A new empty set, added at the end of the list.
    case newSet
    // Inside a chapter, as sub-chapters (the path names the chapter).
    case inside(ChapterPath)
}

/// The three steps of "How many chapters" (D-343, S8). Custom is shown when the settings match none of the three.
enum HowMany: String, CaseIterable, Equatable {
    case fewer = "Fewer", normal = "Normal", more = "More", custom = "Custom"

    /// The three values a step sets: scene sensitivity, picture gap and sound gap (seconds).
    var values: (sensitivity: Double, sceneGap: Double, soundGap: Double)? {
        switch self {
        case .fewer: return (0.55, 300, 60)
        case .normal: return (0.40, 120, 30)
        case .more: return (0.30, 60, 15)
        case .custom: return nil
        }
    }
}

/// The rules of the sheet that need no window, so tests can run them.
enum SuggestRules {
    /// Which step of "How many chapters" the settings are on; Custom when the three values match none. Nothing is saved for it.
    /// Sensitivity is compared with a small tolerance (0.001), so stepping 0.05 at a time to 0.55 still reads as Fewer.
    static func howMany(_ settings: SuggestSettings) -> HowMany {
        // The first step whose three values are the settings' three values.
        for step in [HowMany.fewer, .normal, .more] {
            if let v = step.values, abs(v.sensitivity - settings.sensitivity) < 0.001, v.sceneGap == settings.gapSceneSeconds, v.soundGap == settings.gapSilenceSeconds { return step }
        }
        return .custom
    }

    /// Sets the three values of a step; Custom changes nothing.
    static func apply(_ step: HowMany, to settings: inout SuggestSettings) {
        guard let v = step.values else { return }
        settings.sensitivity = v.sensitivity
        settings.gapSceneSeconds = v.sceneGap
        settings.gapSilenceSeconds = v.soundGap
    }

    /// The worker's sentence for an ordered set (`ORDERED_REFUSAL` in src/engine/chapter_suggest.py).
    static let orderedRefusal = "An ordered set plays parts in a set order, so detected points do not fit it. Add them to a plain set, then use Generate Edition from Chapter Filter."
    /// The D-269 sentence for an output that keeps only one chapter list or no nesting.
    static let oneListSentence = "This kind of file keeps only one chapter list, so a new set or sub-chapters would be left out when you save. Add the chapters to the main list instead."
    // File formats that keep one chapter list and no nesting (the worker's MP4 family, and MP3, FLAC and Ogg: #533).
    static let oneListFormats: Set<String> = ["mp4", "m4a", "m4v", "mov", "mp3", "flac", "ogg"]

    /// Why new chapters cannot get a picture, or nil when they can (D-344, S10). Pure: every fact is passed in.
    /// - Parameters:
    ///   - output: the worker's output name (`mkv`, `webm`, `mp4`, `m4a`, `mov`, `mp3`, `flac`, `ogg`).
    ///   - hasVideo: whether the file has pictures to take frames from.
    ///   - fileReason: the worker's reason for this file (Dolby Vision profile 5), or nil.
    ///   - existing: the chapters the target list already has.
    ///   - replaces: whether Replace removes them first.
    ///   - firstFrameSetting: the setting "give chapters without a picture the first frame" (it fills the gaps when saving).
    static func picturesRefusal(output: String, hasVideo: Bool, fileReason: String?, existing: [Chapter], replaces: Bool, firstFrameSetting: Bool) -> String? {
        let name = output.lowercased()
        // These formats cannot show a picture for a chapter at all. (MKV and WebM do not refuse: the frames are taken and shown, and `picturesNote` says they are not kept, D-367.)
        if ["flac", "ogg"].contains(name) { return "This kind of file keeps no chapter pictures." }
        // Sound only: there is no frame to take.
        if !hasVideo { return "This file has no pictures, so there is no frame to use as a chapter picture." }
        // Dolby Vision profile 5 (HDR in general is not refused: its pictures have approximate colours, D-368).
        if let fileReason, !fileReason.isEmpty { return fileReason }
        // MP4, M4V and MOV (the worker's video MP4 family; M4A has no video, so it is refused above) keep pictures for all chapters or none (S10): a new chapter with a picture next to old ones without would not save.
        if ["mp4", "m4v", "mov"].contains(name), !replaces, !firstFrameSetting, existing.contains(where: { $0.picture == nil }) {
            return "In this kind of file every chapter has a picture or none does. Some chapters already there have none, so new pictures would stop the save. Turn on \"Make chapter pictures automatically\" in Settings, or choose Replace."
        }
        return nil
    }

    /// The sentence shown beside the pictures when they are made but not kept, or approximate (D-367, D-368), or nil when neither applies. Not a refusal: the pictures are still taken and shown.
    /// - Parameters:
    ///   - output: the worker's output name.
    ///   - approximateNote: the worker's sentence for HDR with approximate colours, or nil.
    static func picturesNote(output: String, approximateNote: String?) -> String? {
        var parts: [String] = []
        // MKV and WebM have no place for chapter pictures: they are shown here and listed as left out when saving.
        // A WebM file is named as WebM (#553 item 5), not as MKV.
        if ["mkv", "webm"].contains(output.lowercased()) { parts.append("Not kept in \(output.lowercased() == "webm" ? "WebM" : "MKV") files; they are shown in the editor and listed as left out when you save.") }
        // HDR pictures made without the exact filter.
        if let approximateNote, !approximateNote.isEmpty { parts.append(approximateNote) }
        return parts.isEmpty ? nil : parts.joined(separator: " ")
    }

    /// The editor message when some pictures could not be taken: the problems sentence, then the not-kept or approximate note when at least one picture was made (#553 item 7).
    static func problemsMessage(_ sentence: String, added: Int, note: String?) -> String {
        // With no picture made there is nothing for the note to describe.
        guard added > 0, let note, !note.isEmpty else { return sentence }
        return sentence + " " + note
    }

    /// The editor message after Add (D-367): what the pictures are like, or why none were added. Nil when there is nothing to say.
    /// - Parameters:
    ///   - added: how many pictures were added.
    ///   - refusal: why the toggle was greyed (nil when it was available).
    ///   - note: the sentence from `picturesNote` for this file.
    static func addMessage(added: Int, refusal: String?, note: String?) -> String? {
        // The toggle was greyed: say plainly that none were added and why.
        if let refusal { return "No pictures were added: " + refusal }
        // Pictures were added: say whether they are not kept and/or approximate.
        if added > 0, let note { return "The chapters were added with pictures. " + note }
        return nil
    }

    /// The sentence naming the chapters whose picture could not be taken, or nil when there were none (S11).
    static func pictureProblemsSentence(_ problems: [String]) -> String? {
        guard !problems.isEmpty else { return nil }
        return "The chapters were added. No picture could be taken for: " + problems.joined(separator: "; ") + "."
    }

    /// Why a target cannot be used, or nil when it can.
    /// - Parameters:
    ///   - target: where the chapters would go.
    ///   - document: the chapter list.
    ///   - format: the output format name the editor will save as.
    static func refusal(_ target: SuggestTarget, in document: ChapterDocument, format: String) -> String? {
        // The set the target is in, or nil for a new set.
        let number: Int?
        switch target {
        case .set(let index): number = index
        case .inside(let path): number = path.edition
        case .newSet: number = nil
        }
        // A new set or sub-chapters are left out of a one-list output (D-269); a file with no chapter set yet has no main
        // list to point to, so its first set is allowed.
        if oneListFormats.contains(format.lowercased()), number == nil, !document.editions.isEmpty { return oneListSentence }
        if oneListFormats.contains(format.lowercased()), case .inside = target { return oneListSentence }
        // A missing set cannot take them.
        guard let number else { return nil }
        guard document.editions.indices.contains(number) else { return "That chapter set does not exist." }
        // An ordered set (D-234, D-238) and a linked read-only set (D-119) are never targets (D-266).
        if document.editions[number].ordered { return orderedRefusal }
        if document.editions[number].readOnly { return document.editions[number].readOnlyReason ?? "That chapter set is read-only." }
        // Sub-chapters need the chapter to exist.
        if case .inside(let path) = target {
            if document.chapter(at: path) == nil { return "That chapter does not exist." }
            // The nesting limit.
            if path.depth >= ChapterDocument.deepest { return "Chapters cannot be nested any deeper." }
        }
        // Nothing stops it.
        return nil
    }

    /// The chapters the target already has (the list the new ones join).
    static func list(_ target: SuggestTarget, in document: ChapterDocument) -> [Chapter] {
        switch target {
        case .set(let index): return document.editions.indices.contains(index) ? document.editions[index].chapters : []
        case .inside(let path): return document.chapter(at: path)?.children ?? []
        case .newSet: return []
        }
    }

    /// How many existing chapters Replace would remove.
    static func removedByReplace(_ target: SuggestTarget, in document: ChapterDocument) -> Int { list(target, in: document).count }

    /// How many existing chapter ends move to the start of a new chapter when Add keeps the chapters already there: an
    /// existing chapter with an explicit end that would run past the start of the new chapter right after it (the check's
    /// own fix `end-at-next-start`). No other chapter is touched. The worker does the same arithmetic when it adds.
    /// - Parameters:
    ///   - existing: the chapters already in the list.
    ///   - newStarts: the start times (ns) of the chapters to add.
    static func endsThatMove(existing: [Chapter], newStarts: [Int64]) -> Int {
        // Start times of the existing chapters, when known.
        let existingStarts = existing.compactMap { $0.start.knownNanoseconds }
        // Count the existing chapters whose end passes the next new start that comes before the next existing start.
        var moved = 0
        for chapter in existing {
            guard let start = chapter.start.knownNanoseconds, let end = chapter.end?.knownNanoseconds else { continue }
            // The first new chapter that starts after this one starts.
            guard let next = newStarts.filter({ $0 > start }).min() else { continue }
            // The first existing chapter that starts after this one starts (ties go to the existing chapter).
            let following = existingStarts.filter { $0 > start }.min()
            // It moves only when the new chapter comes first and the end runs past it.
            if end > next, following == nil || next < following! { moved += 1 }
        }
        return moved
    }

    /// A typed number read for a box: only a finite number is accepted, and it is pulled into the worker's limits.
    /// - Parameters:
    ///   - text: what was typed.
    ///   - range: the smallest and largest value the worker accepts.
    /// - Returns: the number, or nil (treated as an empty box) for anything else, such as "inf", "nan" or an empty box.
    static func number(from text: String, in range: ClosedRange<Double>) -> Double? {
        // Not a number at all.
        guard let value = Double(text.trimmingCharacters(in: .whitespaces)), value.isFinite else { return nil }
        // Pulled into the limits, so a huge number can never reach a whole-number conversion.
        return min(max(value, range.lowerBound), range.upperBound)
    }

    /// A whole number from a typed one, or nil when it cannot be one.
    static func whole(_ value: Double?) -> Int? { value.flatMap { Int(exactly: $0.rounded()) } }

    /// The sentence the sheet shows before Add when ends will move, or nil when none do.
    static func endsSentence(_ count: Int) -> String? {
        // Nothing to say for zero.
        guard count > 0 else { return nil }
        // The owner's wording: plain and exact.
        return count == 1 ? "1 existing chapter end moves to the start of the next chapter."
                          : "\(count) existing chapter ends move to the start of the next chapter."
    }

    /// The Undo step's name (D-265).
    static func undoName(_ count: Int) -> String { count == 1 ? "Add 1 Suggested Chapter" : "Add \(count) Suggested Chapters" }

    /// The line numbers of the helper's lines, read into the bar and the words (the worker prints `MEEDYA_PROGRESS=0.250` and `MEEDYA_STEP=` followed by a JSON report).
    /// - Returns: the fraction from 0 to 1 (nil when the line is missing or not a number) and the step in plain words (never raw program text).
    static func progress(_ progress: String?, step: String?) -> (fraction: Double?, step: String?) {
        // The number after the equals sign, kept inside 0...1 (a number that is not finite is dropped).
        let fraction = progress.flatMap { Double($0.dropFirst("MEEDYA_PROGRESS=".count)) }.flatMap { $0.isFinite ? min(max($0, 0), 1) : nil }
        // The words after the equals sign, turned into plain words.
        return (fraction, step.flatMap { stepWords(String($0.dropFirst("MEEDYA_STEP=".count))) }?.words)
    }

    /// Turn the text after `MEEDYA_STEP=` into plain words, and keep the decoded report when there is one (D-343).
    /// - Returns: nil for an empty line; the report's step name for good JSON; "Working…" for damaged JSON (text starting with `{` or `[`); an older plain-words line as it is.
    static func stepWords(_ text: String) -> (words: String, report: StepReport?)? {
        // Spaces and line ends around the text mean nothing.
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        // An empty line says nothing.
        guard !trimmed.isEmpty else { return nil }
        // The worker's JSON report: show only its step name.
        if let report = try? JSONDecoder().decode(StepReport.self, from: Data(trimmed.utf8)) {
            // A report with a blank name still says that work is going on.
            let name = report.step.trimmingCharacters(in: .whitespacesAndNewlines)
            return (name.isEmpty ? "Working…" : name, report)
        }
        // Damaged JSON is never shown as it is.
        if trimmed.hasPrefix("{") || trimmed.hasPrefix("[") { return ("Working…", nil) }
        // An older worker sent plain words: show them.
        return (trimmed, nil)
    }

    /// The whole progress line: "Looking at the pictures · 24% · about 2 minutes left"; the percent and the time are left out when unknown.
    /// - Parameters: the two raw helper lines; `estimator`: the time estimate, fed from the same lines; `now`: seconds on the caller's clock; `previous`: the line shown so far, whose step words are kept when a line says nothing.
    static func status(progress progressLine: String?, step stepLine: String?, estimator: inout ProgressEstimator, now: Double, previous: String = "") -> (fraction: Double?, line: String) {
        // The bar's fraction, and the step in words with its report when it decoded.
        let fraction = progress(progressLine, step: nil).fraction
        let step = stepLine.flatMap { stepWords(String($0.dropFirst("MEEDYA_STEP=".count))) }
        // The estimator is fed the same lines, so it can work out the time left.
        if let report = step?.report { estimator.step(report, now: now) }
        if let fraction { estimator.progress(fraction, now: now) }
        // The words for the step: the new ones, or the ones shown before this line.
        let name = step?.words ?? previous.components(separatedBy: " · ").first ?? ""
        // The pieces of the line, joined by a dot with spaces.
        var pieces = name.isEmpty ? [] : [name]
        // The percent, from the fraction the worker sent (or the estimator's last one).
        let shown = fraction ?? estimator.fraction
        if shown > 0 { pieces.append("\(Int((shown * 100).rounded()))%") }
        // The time left, only when it is measured (never made up).
        if case .remaining(let seconds) = estimator.timeLeft(now: now) { pieces.append(left(seconds)) }
        return (fraction, pieces.joined(separator: " · "))
    }

    /// "about 2 minutes left" in plain words, for a number of seconds.
    static func left(_ seconds: Double) -> String {
        // A number that is not finite counts as no time.
        let safe = seconds.isFinite ? max(seconds, 0) : 0
        // Under a minute.
        if safe < 60 { return "less than a minute left" }
        // Whole minutes, rounded.
        let minutes = Int((safe / 60).rounded())
        // From 90 minutes up the hours are shown.
        if minutes >= 90 { return "about \(Int((Double(minutes) / 60).rounded())) hours left" }
        // One minute, or several.
        return minutes == 1 ? "about 1 minute left" : "about \(minutes) minutes left"
    }
}

// MARK: - Adding to the list

/// What adding the suggested chapters does to the list.
extension ChapterSession {
    /// Replace the list by the one the worker built, as ONE undo step (D-265), and optionally select where they went.
    /// - Parameters:
    ///   - edited: the whole list after the add (the worker's answer).
    ///   - count: how many chapters were added, for the Undo menu's wording.
    ///   - select: the row to select afterwards, or nil to leave the selection alone.
    func addSuggestedChapters(_ edited: ChapterDocument, count: Int, select: ChapterPath? = nil) {
        // One call to `change`, so Undo removes every added chapter at once and Redo brings them back.
        if let select {
            change(SuggestRules.undoName(count), select: .some(select)) { $0 = edited }
        } else {
            change(SuggestRules.undoName(count)) { $0 = edited }
        }
    }
}

// MARK: - The model

/// The state of the sheet: the analysis, the settings, the list, the ticks and names, and the logic that asks the worker for a
/// new list a moment after a setting changes. `@MainActor` keeps everything on the main thread, which SwiftUI needs.
/// Side effects: starts the Python helper, holds the Mac awake while it analyses (D-148), stops it on Stop, Cancel or close,
/// and makes a sheet-only folder for the picture preview that is deleted when the sheet closes.
@MainActor
final class SuggestChaptersModel: ObservableObject {
    /// Where the sheet is in its work.
    enum Phase: Equatable {
        // Reading the file.
        case analysing
        // The list can be used.
        case ready
        // Nothing usable: the plain reason.
        case failed(String)
    }

    // The editor tab the chapters will be added to.
    let session: ChapterSession
    // The pause before a changed setting asks for a new list (milliseconds).
    nonisolated static let pause: UInt64 = 300

    // Where the work is, and how far it has got.
    @Published private(set) var phase = Phase.analysing
    @Published private(set) var progress = 0.0
    @Published private(set) var step = ""
    // The time-left estimate for this reading; fresh each time the file is read, and nothing is saved from it.
    private var estimator = ProgressEstimator(now: ProcessInfo.processInfo.systemUptime)
    // What the stored analysis holds, and the latest list.
    @Published private(set) var analysis: SuggestAnalyseReply?
    @Published private(set) var reply: SuggestReply?
    // True while a list is being asked for.
    @Published private(set) var working = false
    // The settings; a change is remembered and asks for a new list.
    @Published var settings: SuggestSettings {
        didSet { if settings != oldValue { SuggestSettingsStore.save(settings); refresh() } }
    }
    // The sound track to listen to (changing it analyses again), when the file has more than one.
    @Published private(set) var soundTrack: Int?
    // Where the chapters go, and whether the chapters already there are replaced (the default keeps them, D-266).
    @Published var target: SuggestTarget { didSet { if target != oldValue { refresh(after: 0) } } }
    @Published var replaces = false
    // The rows that are ticked, and the names the person typed (kept for a row whose time does not change).
    @Published var ticked = Set<Int64>()
    @Published var names: [Int64: String] = [:]
    // The row whose picture is shown, and the picture.
    @Published var selected: Int64? { didSet { if selected != oldValue { loadPreview() } } }
    @Published private(set) var preview: NSImage?
    // A plain message for the person (a failed list or picture).
    @Published private(set) var message = ""
    // "Add a picture to each new chapter" (D-344): the person's wish. It counts only while `picturesRefusal` is nil.
    // Remembered between sessions under its own setting name (D-379); ON until the person turns it off.
    @Published var addPictures = SuggestPicturesChoice.load() { didSet { if addPictures != oldValue { SuggestPicturesChoice.save(addPictures) } } }
    // The worker's reason this file cannot give chapters a picture (Dolby Vision profile 5), found once when the list is ready.
    @Published private(set) var pictureFileReason: String?
    // The worker's sentence when this file's pictures would have approximate colours (HDR), found with the reason.
    @Published private(set) var pictureFileNote: String?
    // While Add is taking pictures: the words and the fraction shown beside the buttons, and whether Add is running at all.
    @Published private(set) var addStatus = ""
    @Published private(set) var addFraction = 0.0
    @Published private(set) var addRunning = false

    // The checked chapter list the sheet works from; it cannot change while the sheet is open.
    private(set) var base: ChapterDocument?
    // The waiting task, the request number, the awake hold and the sheet-only picture folder.
    private var waiting: Task<Void, Never>?
    private var generation = 0
    // Set by stop(): after it nothing more is started, added or shown.
    private var closed = false
    private var awake: AwakeKeeper.Hold?
    // The owner of the list requests only, so a changed setting stops a list being worked out and not the picture preview (#533).
    private let listOwner = NSObject()
    // Counts analyses; an older analysis that finishes late must not touch the state or release the newer one's hold (#533).
    private var analysisRun = 0
    private var previewTask: Task<Void, Never>?
    let previewFolder: URL

    /// Start from the selected row, with the person's remembered settings.
    /// - Parameters:
    ///   - session: the editor tab.
    ///   - selection: the row selected when the sheet was asked for.
    init(session: ChapterSession, selection: ChapterPath?) {
        self.session = session
        // The remembered settings, with the names in the language the editor already uses.
        var remembered = SuggestSettingsStore.load()
        remembered.language = session.mainLanguage
        settings = remembered
        // The set of the selected row, else the default set, else the first.
        let editions = session.document.editions
        // A file with no chapter set yet starts with a new set.
        target = editions.isEmpty ? .newSet : .set(selection.map { min($0.edition, max(editions.count - 1, 0)) } ?? editions.firstIndex(where: { $0.isDefault }) ?? 0)
        // A folder only this sheet uses, deleted on close; the preview never attaches a picture to a chapter.
        previewFolder = FileManager.default.temporaryDirectory.appendingPathComponent("SuggestPreview-\(UUID().uuidString)", isDirectory: true)
    }

    /// The folder analyses are kept in: Caches/MeedyaMuxer/ChapterAnalysis (the system may clear it; it is rebuilt from the file).
    static var cacheFolder: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("MeedyaMuxer/ChapterAnalysis", isDirectory: true)
    }

    // MARK: Analysing

    /// Check the list once, then read the file. Pressing Analyse Again calls this again.
    func start() async {
        // This analysis's number; a newer one makes this one stale.
        analysisRun += 1
        let mine = analysisRun
        // The same first step the other sheets take: a checked list with exact times.
        phase = .analysing
        progress = 0
        step = ""
        estimator = ProgressEstimator(now: ProcessInfo.processInfo.systemUptime)
        message = ""
        guard !closed else { return }
        guard let checked = await session.check() else { if !closed { phase = .failed("The list could not be checked first.") }; return }
        // The sheet was closed while the list was being checked: start nothing.
        guard !closed, !Task.isCancelled else { return }
        base = checked.document
        // Keep the Mac awake while the file is read (D-148); the hold is released when the analysis ends.
        awake = AwakeKeeper.shared.hold("looking for chapter points")
        // Only the newest analysis lets go of the hold.
        defer { if mine == analysisRun { awake = nil } }
        do {
            try? FileManager.default.createDirectory(at: Self.cacheFolder, withIntermediateDirectories: true)
            let job = SuggestAnalyseJob(source: session.source.path, cache: Self.cacheFolder.path, soundTrack: soundTrack, settings: settings,
                                        keepSummary: SuggestSummaryChoice.keeps(), readSummary: SuggestSummaryChoice.reads())
            let text = String(decoding: try JSONEncoder().encode(job), as: UTF8.self)
            // The helper's lines reach `absorb` on the main thread, a few times a second.
            let data = try await ChapterWorker.stream(script: session.script, mode: "--chapter-analyse", argument: text, owner: self) { [weak self] batch in
                // The raw lines are read on the main actor, where the time estimate lives.
                let lines = (progress: batch.progress, step: batch.step)
                Task { @MainActor in self?.absorb(progress: lines.progress, step: lines.step) }
            }
            // Closed while reading, or replaced by a newer analysis: the answer is thrown away.
            guard !closed, !Task.isCancelled, mine == analysisRun else { return }
            let answer = try JSONDecoder().decode(SuggestAnalyseReply.self, from: data)
            analysis = answer
            // A track the file does not have falls back to the worker's choice.
            if soundTrack == nil { soundTrack = answer.summary.soundTrack }
            await checkPictures()
            guard !closed, !Task.isCancelled, mine == analysisRun else { return }
            phase = .ready
            refresh(after: 0)
        } catch {
            // A closed sheet, or an analysis a newer one replaced, shows nothing more.
            guard !closed, mine == analysisRun else { return }
            // A Stop with nothing read, or a failure: the plain reason, and Analyse Again is offered.
            phase = .failed(error.localizedDescription)
        }
    }

    /// Ask the worker once whether this file can give chapters a picture (one probe and one colour check, D-344). A failed
    /// question changes nothing: the save still checks, and a failed grab is reported when Add runs.
    private func checkPictures() async {
        pictureFileReason = nil
        pictureFileNote = nil
        // Only a file with pictures, in a format that can show chapter pictures, is worth asking about (MKV and WebM are asked: their frames are taken and shown, D-367).
        guard session.hasVideo, !["flac", "ogg"].contains(session.output) else { return }
        let job = SuggestPicturesJob(source: session.source.path)
        if let answer = try? await ChapterWorker.call(SuggestPicturesReply.self, script: session.script, mode: "--chapter-suggest", job: job, owner: self) {
            pictureFileReason = answer.reason
            pictureFileNote = answer.pictureNote
        }
    }

    // Show the newest progress and step.
    private func absorb(progress line: String?, step stepLine: String?) {
        // Plain words, percent and time left, worked out from the two raw lines (D-343).
        let read = SuggestRules.status(progress: line, step: stepLine, estimator: &estimator, now: ProcessInfo.processInfo.systemUptime, previous: step)
        if let fraction = read.fraction { progress = fraction }
        if !read.line.isEmpty { step = read.line }
    }

    /// Listen to another sound track: the file is analysed again for it.
    /// - Parameter track: the stream number.
    func chooseSoundTrack(_ track: Int?) {
        // Nothing to do for the track already in use.
        guard track != soundTrack else { return }
        soundTrack = track
        // An analysis still running is ended first, so two never run side by side.
        if phase == .analysing { ChapterWorker.stop(owner: self) }
        // Read again; the first analysis stays in the cache.
        Task { await start() }
    }

    /// Stop reading the file; the worker keeps what it read as a partial list.
    func stopAnalysis() { ChapterWorker.stop(owner: self) }

    // MARK: Asking for the list

    /// The start times of the chapters the target already has.
    private var existing: [Int64] {
        guard let base else { return [] }
        return SuggestRules.list(target, in: base).compactMap { $0.start.knownNanoseconds }
    }

    /// Ask for a new list after the pause; a newer request replaces an older one, and an older answer is dropped.
    func refresh(after milliseconds: UInt64 = SuggestChaptersModel.pause) {
        // Only when there is an analysis to work from.
        guard !closed, phase == .ready, !addRunning, let key = analysis?.key else { return }
        waiting?.cancel()
        // Stop a list still being worked out for the old settings (not the picture preview).
        ChapterWorker.stop(owner: listOwner)
        generation += 1
        let mine = generation
        waiting = Task { [weak self] in
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            await self.ask(key: key, generation: mine)
        }
    }

    private func ask(key: String, generation mine: Int) async {
        working = true
        var sent = settings
        sent.language = session.mainLanguage
        // "Every N minutes" and "N equal parts" only work when the regular-marks source is on (the worker's "every").
        if sent.everyMinutes != nil || sent.everyParts != nil, !sent.sources.contains("every") { sent.sources.append("every") }
        // Sub-chapters are looked for only inside the chosen chapter's own times.
        if case .inside(let path) = target, let parent = base?.chapter(at: path) {
            sent.rangeStartNs = parent.start.knownNanoseconds
            sent.rangeEndNs = parent.end?.knownNanoseconds
        }
        let job = SuggestJob(cache: Self.cacheFolder.path, key: key, settings: sent, existing: existing)
        do {
            let answer = try await ChapterWorker.call(SuggestReply.self, script: session.script, mode: "--chapter-suggest", job: job, owner: listOwner)
            // An answer for settings that have since changed is dropped.
            guard mine == generation else { return }
            adopt(answer)
            message = ""
        } catch {
            guard mine == generation else { return }
            reply = nil
            message = error.localizedDescription
        }
        if mine == generation { working = false }
    }

    /// Take a new list: rows whose time did not change keep their tick and the name the person typed.
    private func adopt(_ answer: SuggestReply) {
        let before = Dictionary((reply?.rows ?? []).map { ($0.ns, $0) }, uniquingKeysWith: { first, _ in first })
        var tick = Set<Int64>()
        var kept: [Int64: String] = [:]
        for row in answer.rows {
            // A row seen before keeps what the person did; a new row follows the worker's advice.
            if before[row.ns] != nil { if ticked.contains(row.ns) { tick.insert(row.ns) } } else if row.ticked { tick.insert(row.ns) }
            if let typed = names[row.ns], before[row.ns] != nil { kept[row.ns] = typed }
        }
        ticked = tick
        names = kept
        reply = answer
        // A selection that is no longer in the list is dropped.
        if let selected, !answer.rows.contains(where: { $0.ns == selected }) { self.selected = nil }
    }

    // MARK: Ticks and names

    /// The name shown for a row: the typed one, else the worker's.
    func name(of row: SuggestRow) -> String { names[row.ns] ?? row.name }

    /// The rows that are ticked, in time order.
    var chosen: [SuggestRow] { (reply?.rows ?? []).filter { ticked.contains($0.ns) } }

    /// Tick every row, or none.
    /// In Replace mode the old chapters are removed first, so a row on an existing chapter is a fresh one and is ticked too (#534).
    func selectAll(_ on: Bool) { ticked = on ? Set((reply?.rows ?? []).filter { replaces || !$0.alreadyChapter }.map { $0.ns }) : [] }

    // MARK: What Add would do

    /// Why the target cannot be used, or nil.
    var refusal: String? {
        guard let base else { return nil }
        return SuggestRules.refusal(target, in: base, format: session.output)
    }

    /// Why new chapters cannot get a picture (shown under the tick box), or nil when they can (D-344, S10).
    var picturesRefusal: String? {
        SuggestRules.picturesRefusal(output: session.output, hasVideo: session.hasVideo, fileReason: pictureFileReason,
                                     existing: base.map { SuggestRules.list(target, in: $0) } ?? [], replaces: replaces,
                                     firstFrameSetting: ChapterPictureSettings.automatic)
    }

    /// What to say beside the tick box when pictures are taken but not kept, or approximate (shown as a caption, D-367), or nil.
    var picturesNote: String? {
        picturesRefusal == nil ? SuggestRules.picturesNote(output: session.output, approximateNote: pictureFileNote) : nil
    }

    /// True when Add will give each new chapter a picture.
    var picturesOn: Bool { addPictures && picturesRefusal == nil }

    /// Stop the whole Add (S9): no chapter is added; pictures already taken stay unused in the tab's picture folder.
    func stopAdd() { if addRunning { ChapterWorker.stop(owner: self) } }

    /// How many chapters Replace would remove (shown when Replace is chosen).
    var removedCount: Int { base.map { SuggestRules.removedByReplace(target, in: $0) } ?? 0 }

    /// How many existing chapter ends would move, for the sentence before Add (none when Replace removes them).
    var endsMoving: Int {
        guard let base, !replaces else { return 0 }
        return SuggestRules.endsThatMove(existing: SuggestRules.list(target, in: base), newStarts: chosen.map { $0.ns })
    }

    /// True when Add can be pressed: a current list, something ticked, a usable target, and no work going on.
    var canAdd: Bool { phase == .ready && !working && !chosen.isEmpty && refusal == nil && base != nil && !session.locked }

    /// Add the ticked rows to the list as one Undo step, then stop the worker. Returns true when it worked.
    func add() async -> Bool {
        guard !closed, canAdd, var document = base else { return false }
        // Where the rows go.
        var edition = 0
        var parent: [Int] = []
        var select: ChapterPath?
        switch target {
        case .set(let index): edition = index
        case .newSet:
            // The app appends an empty plain set to its copy and sends the copy.
            let path = document.addEdition(at: document.editions.count)
            edition = path.edition
            select = path
        case .inside(let path): edition = path.edition; parent = path.chapter
        }
        // Sub-chapters end no later than their parent; every other target ends at the file's end.
        var endNs = session.info?.duration
        if case .inside(let path) = target { endNs = document.chapter(at: path)?.end?.knownNanoseconds }
        let rows = chosen.map { SuggestAddRow(ns: $0.ns, name: name(of: $0)) }
        let withPictures = picturesOn
        // Why the tick box was greyed, so the editor can say none were added and why.
        let refusalAtAdd = picturesRefusal
        let job = SuggestAddJob(document: document, edition: edition, rows: rows, mode: replaces ? "replace" : "keep",
                                language: session.mainLanguage, parentPath: parent, endNs: endNs, frameNs: session.info?.frameNs,
                                pictures: withPictures, source: withPictures ? session.source.path : nil,
                                pictureFolder: withPictures ? session.pictureFolder.path : nil)
        addRunning = true
        addFraction = 0
        addStatus = withPictures ? "Taking the chapter pictures…" : ""
        defer { addRunning = false; addStatus = "" }
        do {
            let done: SuggestAddReply
            if withPictures {
                // One picture at a time is reported, so the person sees the work and can Stop it.
                let text = String(decoding: try JSONEncoder().encode(job), as: UTF8.self)
                let data = try await ChapterWorker.stream(script: session.script, mode: "--chapter-suggest", argument: text, owner: self) { [weak self] batch in
                    let lines = (progress: batch.progress, step: batch.step)
                    Task { @MainActor in self?.absorbAdd(progress: lines.progress, step: lines.step) }
                }
                do { done = try JSONDecoder().decode(SuggestAddReply.self, from: data) } catch { throw ChapterWorker.Failure(message: "The helper's answer could not be read.") }
            } else {
                done = try await ChapterWorker.call(SuggestAddReply.self, script: session.script, mode: "--chapter-suggest", job: job, owner: self)
            }
            // The sheet was closed (Cancel) while the worker was busy: nothing is applied.
            guard !closed, !Task.isCancelled else { return false }
            session.addSuggestedChapters(done.document, count: rows.count - (done.skipped ?? 0), select: select)
            // A chapter whose picture could not be taken, or a file that could give none, is said plainly (S11).
            if let reason = done.pictureReason, !reason.isEmpty {
                session.messageIsError = false
                session.message = "The chapters were added without pictures. " + reason
            } else if let sentence = SuggestRules.pictureProblemsSentence(done.pictureProblems ?? []) {
                session.messageIsError = false
                // The not-kept or approximate-colours note still applies to the pictures that were made, so it follows the problems (#553 item 7).
                session.message = SuggestRules.problemsMessage(sentence, added: done.pictures ?? 0,
                                                               note: SuggestRules.picturesNote(output: session.output, approximateNote: done.pictureNote ?? pictureFileNote))
            } else if let said = SuggestRules.addMessage(added: done.pictures ?? 0, refusal: withPictures ? nil : refusalAtAdd,
                                                         note: SuggestRules.picturesNote(output: session.output, approximateNote: done.pictureNote ?? pictureFileNote)) {
                // The editor always says what happened to the pictures (D-367).
                session.messageIsError = false
                session.message = said
            }
            return true
        } catch {
            guard !closed else { return false }
            message = error.localizedDescription
            return false
        }
    }

    // Show the newest picture step while Add runs.
    private func absorbAdd(progress line: String?, step stepLine: String?) {
        let read = SuggestRules.progress(line, step: stepLine)
        if let fraction = read.fraction { addFraction = fraction }
        if let words = read.step, !words.isEmpty { addStatus = words }
    }

    // MARK: Picture preview

    /// Show the exact picture of the selected row (`--chapter-picture`, stored only in the sheet's own folder).
    private func loadPreview() {
        previewTask?.cancel()
        preview = nil
        guard let selected, session.hasVideo, let row = reply?.rows.first(where: { $0.ns == selected }), let frame = row.frame else { return }
        previewTask = Task { [weak self] in
            guard let self, !self.closed else { return }
            try? FileManager.default.createDirectory(at: self.previewFolder, withIntermediateDirectories: true)
            let job = ChapterPictureJob(path: self.session.source.path, frame: frame, image: nil, pictureFolder: self.previewFolder.path, hasVideo: true)
            let done = try? await ChapterWorker.call(ChapterPictureReply.self, script: self.session.script, mode: "--chapter-picture", job: job, owner: self)
            // Only the newest selection shows its picture.
            guard !Task.isCancelled, !self.closed, let done, self.selected == selected else { return }
            self.preview = NSImage(contentsOf: self.previewFolder.appendingPathComponent("\(done.picture.sha256).jpg"))
        }
    }

    // MARK: Stopping and closing

    /// Stop everything this sheet started and delete its picture folder (Cancel, Escape, Add and closing all end here).
    func stop() {
        closed = true
        waiting?.cancel()
        previewTask?.cancel()
        generation += 1
        ChapterWorker.stop(owner: listOwner)
        ChapterWorker.stop(owner: self)
        try? FileManager.default.removeItem(at: previewFolder)
    }
}

// MARK: - Opening the sheet

/// A request to open the sheet: which row was selected when it was asked for (so the sheet starts from that chapter set).
/// `Identifiable` lets SwiftUI show it as a sheet that is presented for an item.
struct SuggestOpening: Identifiable {
    // A fresh id for each request so SwiftUI treats each as a new sheet.
    let id = UUID()
    // The selected row, if any.
    var selection: ChapterPath?
}

// MARK: - A small box for an optional number

/// A text box for a number that may be left empty (empty means "not set"). What is typed is read as a number whenever it can
/// be, so the list follows after the model's pause.
private struct OptionalNumberField: View {
    // The label, also read by VoiceOver.
    let title: String
    // The number, or nil when the box is empty.
    @Binding var value: Double?
    // The grey hint shown when the box is empty.
    var prompt = "off"
    // The smallest and largest value the worker accepts; anything typed is pulled into it.
    var range: ClosedRange<Double> = 0...100_000

    var body: some View {
        // The number as text without a trailing ".0"; empty when not set. Anything that is not a number counts as empty.
        let text = Binding<String>(
            get: { value.map { Int(exactly: $0).map(String.init) ?? String($0) } ?? "" },
            set: { value = SuggestRules.number(from: $0, in: range) })
        TextField(title, text: text, prompt: Text(prompt)) // a rounded box that shows the prompt when empty
            .textFieldStyle(.roundedBorder)
            .monospacedDigit() // digits are the same width
            .frame(width: 80)
            .accessibilityLabel(title)
    }
}

// MARK: - The sheet

/// The "Suggest Chapters..." sheet: settings on the left, the list on the right, Cancel and Add below. Analysis starts when the
/// sheet opens. The sheet is resizable and remembers its size (D-136). Cancel and Escape stop the analysis and change nothing.
struct SuggestChaptersSheet: View {
    // The editor tab the chapters will be added to.
    @ObservedObject var session: ChapterSession
    // Closes the sheet.
    let close: () -> Void
    // The sheet's own state.
    @StateObject private var model: SuggestChaptersModel
    // True while Add is running its worker call, so it cannot be pressed twice.
    @State private var adding = false

    init(session: ChapterSession, opening: SuggestOpening, close: @escaping () -> Void) {
        self.session = session // keep the tab the chapters will be added to
        self.close = close // keep the closure that dismisses the sheet
        // Create the model once with StateObject(wrappedValue:).
        _model = StateObject(wrappedValue: SuggestChaptersModel(session: session, selection: opening.selection))
    }

    /// Stops the worker and closes without adding anything.
    private func cancel() {
        model.stop() // stop the analysis and any picture, and delete the sheet's picture folder
        close() // dismiss the sheet
    }

    /// Adds the ticked rows as one Undo step, then closes.
    private func add() {
        // The guard also covers the Return key firing while Add is greyed out.
        guard model.canAdd, !adding else { return }
        adding = true
        Task {
            // Close only when the worker's answer was put into the list.
            if await model.add() { model.stop(); close() }
            adding = false
        }
    }

    var body: some View {
        VStack(spacing: 0) { // the two columns, a divider, then the buttons
            HStack(alignment: .top, spacing: 0) {
                // The left column scrolls because there are many settings.
                ScrollView { settings.padding(14) }.frame(minWidth: 300, idealWidth: 340, maxWidth: 420)
                Divider() // a thin line between the columns
                results.padding(14).frame(minWidth: 460, maxWidth: .infinity) // the right column takes the rest
            }
            Divider() // a thin line above the buttons
            HStack(alignment: .firstTextBaseline) {
                footerText // what Add will do, or why it cannot
                Spacer()
                // While Add takes the pictures: the words, a bar, and a Stop that cancels the whole Add (S9).
                if model.addRunning, !model.addStatus.isEmpty {
                    Text(model.addStatus).font(.caption).foregroundStyle(.secondary)
                    ProgressView(value: model.addFraction).frame(width: 120)
                    Button("Stop") { model.stopAdd() }
                        .help("Stop taking pictures. No chapter is added.")
                }
                // Cancel is also bound to Escape.
                Button("Cancel", action: cancel).keyboardShortcut(.cancelAction)
                    .help("Close without adding anything. Nothing in the chapter list changes.")
                // Add is bound to Return and greyed unless something is ticked and the target can take it.
                Button(model.chosen.count == 1 ? "Add 1 Chapter" : "Add \(model.chosen.count) Chapters", action: add)
                    .keyboardShortcut(.defaultAction).disabled(!model.canAdd || adding)
                    .help("Add the ticked chapters to the list as one step you can undo. Nothing is written to the file until you save the chapters.")
            }
            .padding(12)
        }
        // Resizable with a remembered size (D-136); screenShare 0.8 caps it at 80% of the screen.
        .resizableSheet(minWidth: 860, minHeight: 560, idealWidth: 980, idealHeight: 680, autosaveName: "suggestChapters", screenShare: 0.8)
        // Look through the file when the sheet opens.
        .task { await model.start() }
        // Closing the sheet any way at all stops the worker.
        .onDisappear { model.stop() }
    }

    // MARK: Footer

    /// The line beside the buttons: why the target is refused, the ends that will move, or what Replace removes.
    @ViewBuilder private var footerText: some View {
        VStack(alignment: .leading, spacing: 2) {
            // A refused target explains itself in red.
            if let refusal = model.refusal { Text(refusal).foregroundStyle(.red) }
            // Replace says how many chapters go.
            if model.replaces, model.refusal == nil, model.removedCount > 0 {
                Text(model.removedCount == 1 ? "Replace removes 1 chapter." : "Replace removes \(model.removedCount) chapters.")
            }
            // The ends that move, said before Add.
            if let ends = SuggestRules.endsSentence(model.endsMoving) { Text(ends) }
            // A failure of the last list or add.
            if !model.message.isEmpty { Text(model.message).foregroundStyle(.red) }
        }
        .font(.caption).fixedSize(horizontal: false, vertical: true)
    }

    // MARK: Settings column

    /// The track picker, the target, and every setting.
    private var settings: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Suggest Chapters").font(.headline) // the heading
            Text("Looks through the whole file for good places to start chapters. Nothing changes until you press Add, and nothing reaches the file until you save.")
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)

            // A sound track picker only when the file has more than one.
            if let tracks = model.analysis?.summary.soundTracks, tracks.count > 1 {
                Picker("Sound track to listen to", selection: Binding(get: { model.soundTrack }, set: { model.chooseSoundTrack($0) })) {
                    ForEach(tracks, id: \.self) { track in Text("Track \(track)").tag(Optional(track)) }
                }
                .help("Silences are found in this sound track. Choosing another reads the file again.")
            }

            GroupBox("Where the chapters go") {
                VStack(alignment: .leading, spacing: 8) {
                    Picker("Add to", selection: $model.target) {
                        // One entry per chapter set.
                        ForEach(session.document.editions.indices, id: \.self) { number in
                            Text(session.displayName(ChapterPath(edition: number))).tag(SuggestTarget.set(number))
                        }
                        // A new set, always possible.
                        Text("A new chapter set").tag(SuggestTarget.newSet)
                        // Inside the selected chapter, when a chapter is selected.
                        if let chapter = session.selection, !chapter.isEdition {
                            Text("Inside the selected chapter").tag(SuggestTarget.inside(chapter))
                        }
                    }
                    Picker("Chapters already there", selection: $model.replaces) {
                        Text("Keep them").tag(false)
                        Text("Replace them").tag(true)
                    }
                    .pickerStyle(.radioGroup)
                    .help("Keep is the default. Replace removes the chapters of that list first; you can still undo it.")
                    // A picture for each new chapter (D-344): ticked where the file keeps them, greyed with the reason where it cannot.
                    Toggle("Add a picture to each new chapter", isOn: Binding(get: { model.picturesOn }, set: { model.addPictures = $0 }))
                        .disabled(model.picturesRefusal != nil)
                        .help(model.picturesRefusal ?? "Each new chapter gets the first picture of its part of the film. Chapters already there are not changed. The pictures are taken when you press Add.")
                    if let reason = model.picturesRefusal {
                        Text(reason).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    // Pictures that are shown but not kept (MKV, WebM), or approximate (HDR): a visible caption, not only a tooltip (D-367, D-368).
                    if let note = model.picturesNote {
                        Text(note).font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel("Chapter pictures: " + note)
                    }
                }
                .padding(4)
            }

            GroupBox("What to look for") {
                VStack(alignment: .leading, spacing: 6) {
                    sourceToggle("Scene changes", "scene", available: model.analysis?.summary.hasPictures ?? true)
                    sourceToggle("Black pictures", "black", available: model.analysis?.summary.hasPictures ?? true)
                    sourceToggle("Silences", "silence", available: model.analysis?.summary.hasSound ?? true)
                    HStack {
                        Text("A chapter every")
                        OptionalNumberField(title: "Minutes between chapters", value: $model.settings.everyMinutes, range: 0.1...100_000)
                        Text("minutes")
                    }
                    HStack {
                        Text("Or split into")
                        OptionalNumberField(title: "Number of equal parts", value: Binding(
                            get: { model.settings.everyParts.map(Double.init) },
                            set: { model.settings.everyParts = SuggestRules.whole($0) }), range: 1...10_000)
                        Text("equal parts")
                    }
                }
                .padding(4)
            }

            GroupBox("How many chapters") {
                Picker("How many chapters", selection: Binding(get: { SuggestRules.howMany(model.settings) },
                                                               set: { SuggestRules.apply($0, to: &model.settings) })) {
                    Text("Fewer").tag(HowMany.fewer)
                    Text("Normal").tag(HowMany.normal)
                    Text("More").tag(HowMany.more)
                    // Shown only when the exact settings under Advanced match none of the three; choosing it changes nothing.
                    if SuggestRules.howMany(model.settings) == .custom { Text("Custom").tag(HowMany.custom) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .padding(4)
                .help("Fewer, Normal or More chapters. This sets the sensitivity and the two minimum gaps; Advanced has the exact values.")
            }

            DisclosureGroup("Advanced") {
              VStack(alignment: .leading, spacing: 8) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Scene change sensitivity: \(model.settings.sensitivity, specifier: "%.2f")")
                    Slider(value: $model.settings.sensitivity, in: 0.05...1.0).accessibilityLabel("Scene change sensitivity")
                    Stepper("At least \(Int(model.settings.gapSceneSeconds)) seconds between picture chapters",
                            value: $model.settings.gapSceneSeconds, in: 0...3600, step: 10)
                    Stepper("At least \(Int(model.settings.gapSilenceSeconds)) seconds between sound chapters",
                            value: $model.settings.gapSilenceSeconds, in: 0...3600, step: 5)
                    Stepper("Silence is quieter than \(Int(model.settings.silenceDb)) dB", value: $model.settings.silenceDb, in: -100...0, step: 5)
                    Stepper("and lasts \(model.settings.silenceSeconds, specifier: "%.1f") seconds", value: $model.settings.silenceSeconds, in: 0.1...600, step: 0.5)
                    Stepper("Black lasts \(model.settings.blackSeconds, specifier: "%.1f") seconds", value: $model.settings.blackSeconds, in: 0...600, step: 0.1)
                    Stepper("and is \(model.settings.blackPercent) per cent black", value: $model.settings.blackPercent, in: 1...100)
                    Stepper("Start \(model.settings.leadInSeconds, specifier: "%.2f") seconds before the sound returns", value: $model.settings.leadInSeconds, in: 0...60, step: 0.25)
                    Stepper("Shortest first and last chapter: \(Int(model.settings.edgeSeconds ?? 10)) seconds",
                            value: Binding(get: { model.settings.edgeSeconds ?? 10 }, set: { model.settings.edgeSeconds = $0 }), in: 0...600, step: 1)
                        .help("A suggestion that would make the first or the last chapter shorter than this is left out, so a fade-in or fade-out joins its neighbour. 0 turns it off.")
                    Toggle("Show weaker suggestions", isOn: $model.settings.showWeak)
                    HStack {
                        Text("About")
                        OptionalNumberField(title: "About how many chapters", value: Binding(
                            get: { model.settings.aboutCount.map(Double.init) },
                            set: { model.settings.aboutCount = SuggestRules.whole($0) }), range: 1...10_000)
                        Text("chapters")
                    }
                    .help("Keeps only the strongest suggestions, about this many.")
                }
                .padding(4)
                TextField("Name pattern", text: $model.settings.pattern, prompt: Text("Chapter {n}"))
                    .textFieldStyle(.roundedBorder)
                    .help("{n} is the chapter number. {nn} and {nnn} pad it to two or three digits.")
              }
              .padding(.top, 4)
            }

            // Back to the safe defaults (also in Settings).
            Button("Reset to Defaults") {
                SuggestSettingsStore.reset()
                var fresh = SuggestSettings.defaults
                fresh.language = session.mainLanguage
                model.settings = fresh
            }
            .help("Put every Suggest Chapters setting back to its safe starting value.")
        }
    }

    /// One tick box for a kind of evidence; greyed with a reason when the file has none.
    private func sourceToggle(_ title: String, _ name: String, available: Bool) -> some View {
        Toggle(title, isOn: Binding(get: { model.settings.sources.contains(name) }, set: { model.settings.set(source: name, on: $0) }))
            .disabled(!available)
            .help(available ? "Use \(title.lowercased()) to suggest chapters." : "This file has nothing of this kind to look at.")
    }

    // MARK: Results column

    /// The right column: progress while reading, then the counts, the list and the picture.
    private var results: some View {
        VStack(alignment: .leading, spacing: 10) {
            switch model.phase {
            case .analysing:
                // The bar, the step in words, and Stop.
                VStack(alignment: .leading, spacing: 6) {
                    ProgressView(value: model.progress).accessibilityLabel("Looking through the file")
                    HStack {
                        Text(model.step.isEmpty ? "Starting..." : model.step).foregroundStyle(.secondary)
                        Spacer()
                        Button("Stop") { model.stopAnalysis() }
                            .help("Stop reading the file. What was read so far is kept as a partial list.")
                    }
                }
            case .failed(let reason):
                // Nothing usable: say why and offer another go.
                VStack(alignment: .leading, spacing: 6) {
                    Text(reason).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                    Button("Analyse Again") { Task { await model.start() } }
                }
            case .ready:
                EmptyView()
            }
            if let reply = model.reply {
                list(reply)
            } else if model.phase == .ready, model.working {
                ProgressView().controlSize(.small)
            }
            Spacer(minLength: 0)
        }
    }

    /// The header, notes, rows and picture for one reply.
    @ViewBuilder private func list(_ reply: SuggestReply) -> some View {
        HStack {
            Text(summary(reply.counts)).font(.callout).foregroundStyle(.secondary)
            Spacer()
            Button("Select All") { model.selectAll(true) }
            Button("Select None") { model.selectAll(false) }
        }
        // Notes from the worker and from a stopped analysis, in plain words.
        ForEach(Array(((model.analysis?.notes ?? []) + reply.notes).enumerated()), id: \.offset) { _, note in
            Text(note).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        if reply.partial {
            Button("Analyse Again") { Task { await model.start() } }.help("Read the whole file again.")
        }
        // The rows, one per suggestion.
        List(reply.rows) { row in rowView(row) }
            .listStyle(.inset)
            .accessibilityLabel("Suggested chapters")
        // The exact picture of the selected row.
        if let image = model.preview {
            Image(nsImage: image).resizable().scaledToFit().frame(maxHeight: 180)
                .accessibilityLabel("The picture at the selected chapter")
        }
    }

    /// The counts line above the list.
    private func summary(_ counts: SuggestCounts) -> String {
        var parts = ["\(counts.total) suggested (\(counts.high) high, \(counts.medium) medium, \(counts.low) low)"]
        if counts.alreadyChapters > 0 { parts.append("\(counts.alreadyChapters) already chapters") }
        if counts.hiddenWeak > 0 { parts.append("\(counts.hiddenWeak) weaker hidden") }
        return parts.joined(separator: ", ")
    }

    /// One suggested chapter: tick box, time, editable name, reasons and confidence.
    private func rowView(_ row: SuggestRow) -> some View {
        let name = Binding(get: { model.name(of: row) }, set: { model.names[row.ns] = $0 })
        let time = ChapterClock.shown(row.ns)
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Toggle("", isOn: Binding(get: { model.ticked.contains(row.ns) },
                                     set: { if $0 { model.ticked.insert(row.ns) } else { model.ticked.remove(row.ns) } }))
                .labelsHidden()
                .accessibilityLabel("Add the chapter at \(time)")
            Text(time).monospacedDigit().frame(width: 130, alignment: .leading)
            TextField("Name", text: name).textFieldStyle(.roundedBorder).frame(minWidth: 140)
                .accessibilityLabel("Name of the chapter at \(time)")
            VStack(alignment: .leading, spacing: 0) {
                Text(row.reasons.joined(separator: "; ")).font(.caption).foregroundStyle(.secondary)
                Text(row.alreadyChapter ? "Already a chapter, \(row.confidence) confidence" : "\(row.confidence.capitalized) confidence")
                    .font(.caption2).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 2)
        .background(model.selected == row.ns ? Color.accentColor.opacity(0.15) : Color.clear)
        .contentShape(Rectangle()) // the whole row answers a click
        .onTapGesture { model.selected = row.ns } // selecting a row previews its exact picture
    }
}

// MARK: - Settings page group

/// The "Suggest Chapters" group on the Settings Chapters page: the advanced flash distance, Reset to Defaults and Clear Analysis
/// Cache. The remembered settings are the same ones the sheet uses.
struct SuggestChaptersSettingsGroup: View {
    // The remembered settings, read once and written back on every change.
    @State private var settings = SuggestSettingsStore.load()
    // The answer to the last Clear Analysis Cache.
    @State private var cleared = ""
    // Whether a summary is kept in the .meedyameta file after a full scan (off by default).
    @State private var keepSummary = SuggestSummaryChoice.keeps()
    // Whether a summary kept beside the media is read (on unless turned off).
    @State private var readSummary = SuggestSummaryChoice.reads()

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Suggest Chapters").font(.headline).accessibilityAddTraits(.isHeader)
            // The same three-step choice as the sheet.
            Picker("How many chapters", selection: Binding(get: { SuggestRules.howMany(settings) },
                                                           set: { SuggestRules.apply($0, to: &settings); SuggestSettingsStore.save(settings) })) {
                Text("Fewer").tag(HowMany.fewer)
                Text("Normal").tag(HowMany.normal)
                Text("More").tag(HowMany.more)
                if SuggestRules.howMany(settings) == .custom { Text("Custom").tag(HowMany.custom) }
            }
            .pickerStyle(.segmented)
            // Advanced: the exact values, the flash distance and the shortest first and last chapter.
            DisclosureGroup("Advanced") {
                Stepper("Scene change sensitivity: \(settings.sensitivity, specifier: "%.2f")",
                        value: Binding(get: { settings.sensitivity }, set: { settings.sensitivity = $0; SuggestSettingsStore.save(settings) }),
                        in: 0.05...1.0, step: 0.05)
                Stepper("At least \(Int(settings.gapSceneSeconds)) seconds between picture chapters",
                        value: Binding(get: { settings.gapSceneSeconds }, set: { settings.gapSceneSeconds = $0; SuggestSettingsStore.save(settings) }),
                        in: 0...3600, step: 10)
                Stepper("At least \(Int(settings.gapSilenceSeconds)) seconds between sound chapters",
                        value: Binding(get: { settings.gapSilenceSeconds }, set: { settings.gapSilenceSeconds = $0; SuggestSettingsStore.save(settings) }),
                        in: 0...3600, step: 5)
                Stepper("Shortest first and last chapter: \(Int(settings.edgeSeconds ?? 10)) seconds",
                        value: Binding(get: { settings.edgeSeconds ?? 10 }, set: { settings.edgeSeconds = $0; SuggestSettingsStore.save(settings) }),
                        in: 0...600, step: 1)
                    .help("A suggestion that would make the first or the last chapter shorter than this is left out. 0 turns it off.")
                Stepper("A flash is set aside when pictures differ by less than \(Int(settings.flashDistance))",
                        value: Binding(get: { settings.flashDistance }, set: { settings.flashDistance = $0; SuggestSettingsStore.save(settings) }),
                        in: 0...255, step: 1)
                    .help("Brief bright flashes are not scene changes. This is how different two pictures must be (0 to 255) before a change counts.")
            }
            // On unless turned off (spec 18.3): whether a summary kept beside the media is used (#566).
            Toggle("Read .meedyameta files beside media", isOn: Binding(get: { readSummary }, set: { readSummary = $0; UserDefaults.standard.set($0, forKey: SuggestSummaryChoice.readKey) }))
                .help("When on, Suggest Chapters uses a summary kept in the .meedyameta file beside the media instead of looking through the file again. Other sidecar settings come later.")
            // Off unless turned on: it writes a small file beside the media (#539). Turning it off removes nothing already kept.
            Toggle("Keep a summary of the analysis in the .meedyameta file", isOn: Binding(get: { keepSummary }, set: { keepSummary = $0; SuggestSummaryChoice.save($0) }))
                .help("After looking through a whole file, keep a short summary (numbers only, no names) in the .meedyameta file beside it, so the file need not be looked through again. Off by default. Turning it off does not remove a summary already kept.")
            HStack {
                // Back to the safe defaults.
                Button("Reset to Defaults") { SuggestSettingsStore.reset(); settings = .defaults; cleared = "" }
                    .help("Put every Suggest Chapters setting back to its safe starting value.")
                // Empty the stored analyses.
                Button("Clear Analysis Cache") { Task { cleared = await Self.clearCache() } }
                    .help("Remove the stored results of looking through files. They are made again when needed.")
            }
            if !cleared.isEmpty { Text(cleared).font(.caption).foregroundStyle(.secondary) }
        }
    }

    /// Empties the analysis cache through the worker and says what happened.
    private static func clearCache() async -> String {
        // The worker script inside the app.
        guard let script = Bundle.main.url(forResource: "remux_helper", withExtension: "py") else { return "The helper was not found." }
        do {
            let reply = try await ChapterWorker.call(SuggestClearReply.self, script: script, mode: "--chapter-suggest",
                                                     job: SuggestClearJob(cache: SuggestChaptersModel.cacheFolder.path))
            return reply.removed == 1 ? "1 stored analysis removed." : "\(reply.removed) stored analyses removed."
        } catch { return error.localizedDescription }
    }
}
