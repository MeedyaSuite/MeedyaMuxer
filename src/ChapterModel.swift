// The chapter list the editor works on, as plain data that is also the JSON the worker reads and writes.
// Copyright © 2026 MWBM Partners. All rights reserved.

// This file has no windows and runs no program, so tests/chapter_editor_check.swift can build it alone. It mirrors
// the model in src/chapters.py (the contract is the last section of docs/PROJECT_PLAN.md): sets (editions) with
// chapters inside chapters, names in several languages, times in whole nanoseconds, and read-only sets that are
// kept exactly. Anything the app does not name travels in `rest` and is written back, so a newer worker cannot
// lose a detail by passing through the editor.

import Foundation

// MARK: - JSON that the app does not interpret

/// Any JSON value, for the details the editor carries without understanding them.
enum JSONValue: Codable, Equatable {
    case null
    case bool(Bool)
    case int(Int64)
    case uint(UInt64)
    case double(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    init(from decoder: Decoder) throws {
        let single = try decoder.singleValueContainer()
        if single.decodeNil() { self = .null }
        else if let value = try? single.decode(Bool.self) { self = .bool(value) }
        else if let value = try? single.decode(Int64.self) { self = .int(value) }
        else if let value = try? single.decode(UInt64.self) { self = .uint(value) }
        else if let value = try? single.decode(Double.self) { self = .double(value) }
        else if let value = try? single.decode(String.self) { self = .string(value) }
        else if let value = try? single.decode([JSONValue].self) { self = .array(value) }
        else { self = .object(try single.decode([String: JSONValue].self)) }
    }

    func encode(to encoder: Encoder) throws {
        var single = encoder.singleValueContainer()
        switch self {
        case .null: try single.encodeNil()
        case .bool(let value): try single.encode(value)
        case .int(let value): try single.encode(value)
        case .uint(let value): try single.encode(value)
        case .double(let value): try single.encode(value)
        case .string(let value): try single.encode(value)
        case .array(let value): try single.encode(value)
        case .object(let value): try single.encode(value)
        }
    }
}

/// A coding key made from any text, so that fields the app does not name can be kept.
struct AnyKey: CodingKey {
    var stringValue: String
    var intValue: Int? { nil }
    init(_ text: String) { stringValue = text }
    init?(stringValue: String) { self.stringValue = stringValue }
    init?(intValue: Int) { return nil }
}

private extension KeyedDecodingContainer where K == AnyKey {
    /// The value under a key, or a default when it is missing or null (the worker also treats both as unset).
    func value<T: Decodable>(_ key: String, _ fallback: T) throws -> T {
        (try decodeIfPresent(T.self, forKey: AnyKey(key))) ?? fallback
    }

    /// Every field whose key is not one the app names.
    func others(_ known: Set<String>) throws -> [String: JSONValue] {
        var rest: [String: JSONValue] = [:]
        for key in allKeys where !known.contains(key.stringValue) { rest[key.stringValue] = try decode(JSONValue.self, forKey: key) }
        return rest
    }
}

// MARK: - Times

/// A chapter time. The worker always returns whole nanoseconds. The editor may also hold a time as a picture number
/// or as milliseconds, which the worker turns into nanoseconds when it checks or saves (plan section 6.3); those two
/// are what the app sends, so that the exact time comes from the file's own picture times and not from the screen.
enum ChapterTime: Equatable, Codable {
    case nanoseconds(Int64)
    /// Picture number, counted from 0 in the order the pictures are shown.
    case frame(Int)
    case milliseconds(Double)

    init(from decoder: Decoder) throws {
        if let single = try? decoder.singleValueContainer(), let value = try? single.decode(Int64.self) {
            self = .nanoseconds(value)
            return
        }
        let keyed = try decoder.container(keyedBy: AnyKey.self)
        if let frame = try keyed.decodeIfPresent(Int.self, forKey: AnyKey("frame")) {
            self = .frame(frame)
        } else if let ms = try keyed.decodeIfPresent(Double.self, forKey: AnyKey("ms")) {
            self = .milliseconds(ms)
        } else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "A chapter time must be nanoseconds, {\"frame\": N} or {\"ms\": T}."))
        }
    }

    func encode(to encoder: Encoder) throws {
        switch self {
        case .nanoseconds(let value):
            var single = encoder.singleValueContainer()
            try single.encode(value)
        case .frame(let number):
            var keyed = encoder.container(keyedBy: AnyKey.self)
            try keyed.encode(number, forKey: AnyKey("frame"))
        case .milliseconds(let value):
            var keyed = encoder.container(keyedBy: AnyKey.self)
            try keyed.encode(value, forKey: AnyKey("ms"))
        }
    }

    /// Nanoseconds when no picture table is needed to know them.
    var knownNanoseconds: Int64? {
        switch self {
        case .nanoseconds(let value): return value
        case .milliseconds(let value): return Int64((value * 1_000_000).rounded())
        case .frame: return nil
        }
    }
}

/// Showing and reading times the way the worker does: hours:minutes:seconds.milliseconds.
enum ChapterClock {
    static let second: Int64 = 1_000_000_000

    /// "h:mm:ss.mmm", cut and not rounded, as `chapters.format_time` does.
    static func label(_ nanoseconds: Int64) -> String {
        let value = max(nanoseconds, 0)
        let seconds = Int(value / second), rest = Int(value % second)
        return String(format: "%d:%02d:%02d.%03d", seconds / 3600, seconds / 60 % 60, seconds % 60, rest / 1_000_000)
    }

    /// Nanoseconds from "h:mm:ss", "h:mm:ss.mmm" or "mm:ss.mmm" (a comma may stand for the point), as
    /// `chapters.parse_time` does. Nil when the text is not a time.
    static func parse(_ text: String) -> Int64? {
        let trimmed = text.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
        let pieces = trimmed.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        guard (2...3).contains(pieces.count) else { return nil }
        func digits(_ text: String, _ counts: ClosedRange<Int>) -> Int64? {
            guard counts.contains(text.count), text.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
            return Int64(text)
        }
        let secondsText = pieces[pieces.count - 1].split(separator: ".", omittingEmptySubsequences: false).map(String.init)
        guard secondsText.count <= 2, let seconds = digits(secondsText[0], 2...2), seconds <= 59,
              let minutes = digits(pieces[pieces.count - 2], 1...2) else { return nil }
        var fraction: Int64 = 0
        if secondsText.count == 2 {
            guard let value = digits(secondsText[1], 1...9) else { return nil }
            fraction = value
            for _ in secondsText[1].count..<9 { fraction *= 10 }
        }
        var hours: Int64 = 0
        if pieces.count == 3 {
            guard let value = digits(pieces[0], 1...4), minutes <= 59 else { return nil }
            hours = value
        }
        return (hours * 3600 + minutes * 60 + seconds) * second + fraction
    }
}

// MARK: - Names, chapters, sets and the document

/// A chapter or set name in one language. The language is a tag from the app's own list ("und" when none).
struct ChapterName: Codable, Equatable {
    var name: String
    var language: String
    /// Kept as read (a Matroska country code); the editor does not change it.
    var country: String?
    var rest: [String: JSONValue] = [:]

    static let known: Set<String> = ["name", "language", "country"]

    init(name: String, language: String = "und", country: String? = nil) {
        self.name = name
        self.language = language
        self.country = country
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        name = try c.value("name", "")
        language = try c.value("language", "und")
        country = try c.decodeIfPresent(String.self, forKey: AnyKey("country"))
        rest = try c.others(Self.known)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: AnyKey.self)
        try c.encode(name, forKey: AnyKey("name"))
        try c.encode(language, forKey: AnyKey("language"))
        if let country { try c.encode(country, forKey: AnyKey("country")) }
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }
}

/// A chapter's picture (D-126): the worker's description of a JPEG that sits in the session's picture folder as
/// `<sha256>.jpg`. The bytes never travel in the JSON.
struct ChapterPicture: Codable, Equatable {
    var sha256: String
    var width: Int
    var height: Int
    var bytes: Int
    /// "kept" (read from the file), "file" (chosen by the person), "frame" (taken from the player) or "automatic".
    var origin: String
    var label: String
    /// "jpeg" or "png": a picture already in a file is kept in the form it has (a PNG in a MOV stays a PNG).
    var format: String

    init(sha256: String, width: Int, height: Int, bytes: Int, origin: String, label: String, format: String = "jpeg") {
        self.sha256 = sha256; self.width = width; self.height = height; self.bytes = bytes
        self.origin = origin; self.label = label; self.format = format
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        sha256 = try c.value("sha256", "")
        width = try c.value("width", 0)
        height = try c.value("height", 0)
        bytes = try c.value("bytes", 0)
        origin = try c.value("origin", "file")
        label = try c.value("label", "")
        format = try c.value("format", "jpeg")
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: AnyKey.self)
        try c.encode(sha256, forKey: AnyKey("sha256"))
        try c.encode(format, forKey: AnyKey("format"))
        try c.encode(width, forKey: AnyKey("width"))
        try c.encode(height, forKey: AnyKey("height"))
        try c.encode(bytes, forKey: AnyKey("bytes"))
        try c.encode(origin, forKey: AnyKey("origin"))
        try c.encode(label, forKey: AnyKey("label"))
    }

    /// What VoiceOver reads for the picture.
    var spoken: String {
        let from = origin == "file" && !label.isEmpty ? ", chosen from \(label)" : origin == "frame" ? ", taken from the video" : ""
        return "Chapter picture, \(width) by \(height)\(from)"
    }

    /// "1280 by 720, 154 KB" for the details.
    var sizeText: String { "\(width) by \(height), \(max(1, (bytes + 512) / 1024)) KB" }
}

struct Chapter: Codable, Equatable {
    var uid: UInt64 = 0
    var start: ChapterTime = .nanoseconds(0)
    var end: ChapterTime?
    var hidden = false
    var enabled = true
    var names: [ChapterName] = []
    var segmentUid: String?
    var segmentEditionUid: UInt64?
    var extra: [String] = []
    var children: [Chapter] = []
    var picture: ChapterPicture?
    var rest: [String: JSONValue] = [:]

    static let known: Set<String> = ["uid", "start", "end", "hidden", "enabled", "names", "segmentUid",
                                     "segmentEditionUid", "extra", "children", "picture"]

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        uid = try c.value("uid", 0)
        guard c.contains(AnyKey("start")) else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "A chapter has no start time."))
        }
        start = try c.decode(ChapterTime.self, forKey: AnyKey("start"))
        end = try c.decodeIfPresent(ChapterTime.self, forKey: AnyKey("end"))
        hidden = try c.value("hidden", false)
        enabled = try c.value("enabled", true)
        names = try c.value("names", [])
        segmentUid = try c.decodeIfPresent(String.self, forKey: AnyKey("segmentUid"))
        segmentEditionUid = try c.decodeIfPresent(UInt64.self, forKey: AnyKey("segmentEditionUid"))
        extra = try c.value("extra", [])
        children = try c.value("children", [])
        picture = try c.decodeIfPresent(ChapterPicture.self, forKey: AnyKey("picture"))
        rest = try c.others(Self.known)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: AnyKey.self)
        if let picture { try c.encode(picture, forKey: AnyKey("picture")) }
        try c.encode(uid, forKey: AnyKey("uid"))
        try c.encode(start, forKey: AnyKey("start"))
        try c.encode(end, forKey: AnyKey("end"))
        try c.encode(hidden, forKey: AnyKey("hidden"))
        try c.encode(enabled, forKey: AnyKey("enabled"))
        try c.encode(names, forKey: AnyKey("names"))
        try c.encode(segmentUid, forKey: AnyKey("segmentUid"))
        try c.encode(segmentEditionUid, forKey: AnyKey("segmentEditionUid"))
        try c.encode(extra, forKey: AnyKey("extra"))
        try c.encode(children, forKey: AnyKey("children"))
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    /// The first name that has any text.
    var firstName: String { names.first { !$0.name.isEmpty }?.name ?? "" }

    /// This chapter and everything inside it, counted.
    var total: Int { 1 + children.reduce(0) { $0 + $1.total } }
}

struct ChapterEdition: Codable, Equatable {
    var uid: UInt64 = 0
    var isDefault = false
    var hidden = false
    var ordered = false
    var names: [ChapterName] = []
    var chapters: [Chapter] = []
    /// A set that plays parts of the file, or of other files, in a set order: kept exactly, not editable (D-119).
    var readOnly = false
    var readOnlyReason: String?
    /// The set's XML as it was read, written back unchanged when `readOnly` is true. Never shown or edited.
    var raw: String?
    var extra: [String] = []
    var rest: [String: JSONValue] = [:]

    static let known: Set<String> = ["uid", "default", "hidden", "ordered", "names", "chapters", "readOnly",
                                     "readOnlyReason", "raw", "extra"]

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        uid = try c.value("uid", 0)
        isDefault = try c.value("default", false)
        hidden = try c.value("hidden", false)
        ordered = try c.value("ordered", false)
        names = try c.value("names", [])
        chapters = try c.value("chapters", [])
        readOnly = try c.value("readOnly", false)
        readOnlyReason = try c.decodeIfPresent(String.self, forKey: AnyKey("readOnlyReason"))
        raw = try c.decodeIfPresent(String.self, forKey: AnyKey("raw"))
        extra = try c.value("extra", [])
        rest = try c.others(Self.known)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: AnyKey.self)
        try c.encode(uid, forKey: AnyKey("uid"))
        try c.encode(isDefault, forKey: AnyKey("default"))
        try c.encode(hidden, forKey: AnyKey("hidden"))
        try c.encode(ordered, forKey: AnyKey("ordered"))
        try c.encode(names, forKey: AnyKey("names"))
        try c.encode(chapters, forKey: AnyKey("chapters"))
        try c.encode(readOnly, forKey: AnyKey("readOnly"))
        try c.encode(readOnlyReason, forKey: AnyKey("readOnlyReason"))
        try c.encode(raw, forKey: AnyKey("raw"))
        try c.encode(extra, forKey: AnyKey("extra"))
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    var firstName: String { names.first { !$0.name.isEmpty }?.name ?? "" }
}

/// Where a row is: a set (empty `chapter`) or a chapter inside it, by position at each level.
struct ChapterPath: Hashable {
    var edition: Int
    var chapter: [Int] = []

    var isEdition: Bool { chapter.isEmpty }
    /// 0 for a set, 1 for a chapter at the top level of its set, and so on.
    var depth: Int { chapter.count }
    var id: String { "e\(edition)" + chapter.map { "/\($0)" }.joined() }

    /// The set or chapter that holds this one. Nil for a set.
    var parent: ChapterPath? {
        isEdition ? nil : ChapterPath(edition: edition, chapter: Array(chapter.dropLast()))
    }

    func child(_ position: Int) -> ChapterPath { ChapterPath(edition: edition, chapter: chapter + [position]) }

    /// True when `other` is this row or inside it.
    func contains(_ other: ChapterPath) -> Bool {
        other.edition == edition && other.chapter.starts(with: chapter)
    }
}

/// A set or a chapter taken from one list, to be put into another (Copy to Another File).
enum ChapterClip: Equatable {
    case edition(ChapterEdition)
    case chapter(Chapter)
}

struct ChapterDocument: Codable, Equatable {
    var origin = "mkv"
    var editions: [ChapterEdition] = []
    var rest: [String: JSONValue] = [:]

    static let known: Set<String> = ["origin", "editions"]

    /// The interface limit on nesting (the same as the worker's `MAX_DEPTH`).
    static let deepest = 8

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        origin = try c.value("origin", "mkv")
        guard c.contains(AnyKey("editions")) else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "The chapter document has no sets."))
        }
        editions = try c.decode([ChapterEdition].self, forKey: AnyKey("editions"))
        rest = try c.others(Self.known)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: AnyKey.self)
        try c.encode(origin, forKey: AnyKey("origin"))
        try c.encode(editions, forKey: AnyKey("editions"))
        for (key, value) in rest { try c.encode(value, forKey: AnyKey(key)) }
    }

    // MARK: Looking

    func edition(_ path: ChapterPath) -> ChapterEdition? {
        editions.indices.contains(path.edition) ? editions[path.edition] : nil
    }

    func chapter(at path: ChapterPath) -> Chapter? {
        guard let edition = edition(path), !path.isEdition else { return nil }
        var list = edition.chapters
        var found: Chapter?
        for position in path.chapter {
            guard list.indices.contains(position) else { return nil }
            found = list[position]
            list = list[position].children
        }
        return found
    }

    func exists(_ path: ChapterPath) -> Bool { path.isEdition ? edition(path) != nil : chapter(at: path) != nil }

    /// A set is editable unless it plays other parts in a set order (D-119).
    func isEditable(_ path: ChapterPath) -> Bool { !(edition(path)?.readOnly ?? true) }

    /// Every chapter and set path, parents first, in the order the tree shows them.
    var allPaths: [ChapterPath] {
        var found: [ChapterPath] = []
        func visit(_ list: [Chapter], _ base: ChapterPath) {
            for (position, chapter) in list.enumerated() {
                let here = base.child(position)
                found.append(here)
                visit(chapter.children, here)
            }
        }
        for (number, edition) in editions.enumerated() {
            let here = ChapterPath(edition: number)
            found.append(here)
            visit(edition.chapters, here)
        }
        return found
    }

    /// Where the chapter with this UID is now (UIDs, unlike positions, survive adding and sorting).
    func path(ofChapter uid: UInt64) -> ChapterPath? {
        allPaths.first { !$0.isEdition && chapter(at: $0)?.uid == uid }
    }

    /// The same document with every start and end time taken from `other`, which has the same sets and chapters with
    /// their times turned into nanoseconds by the worker. Nil when the two are not shaped the same.
    func takingTimes(from other: ChapterDocument) -> ChapterDocument? {
        guard editions.count == other.editions.count else { return nil }
        func copy(_ mine: [Chapter], _ theirs: [Chapter]) -> [Chapter]? {
            guard mine.count == theirs.count else { return nil }
            var result: [Chapter] = []
            for (a, b) in zip(mine, theirs) {
                var chapter = a
                chapter.start = b.start
                chapter.end = b.end
                guard let children = copy(a.children, b.children) else { return nil }
                chapter.children = children
                result.append(chapter)
            }
            return result
        }
        var result = self
        for number in editions.indices {
            guard let list = copy(editions[number].chapters, other.editions[number].chapters) else { return nil }
            result.editions[number].chapters = list
        }
        return result
    }

    var chapterCount: Int { editions.reduce(0) { $0 + $1.chapters.reduce(0) { $0 + $1.total } } }

    /// Every UID in use, so that a new one never clashes.
    var usedUIDs: Set<UInt64> {
        var used = Set<UInt64>()
        func visit(_ list: [Chapter]) { for chapter in list { if chapter.uid != 0 { used.insert(chapter.uid) }; visit(chapter.children) } }
        for edition in editions { if edition.uid != 0 { used.insert(edition.uid) }; visit(edition.chapters) }
        return used
    }

    /// A random non-zero 64-bit UID that is not in use. `used` gains it.
    static func newUID(avoiding used: inout Set<UInt64>) -> UInt64 {
        while true {
            let value = UInt64.random(in: 1...UInt64.max)
            if used.insert(value).inserted { return value }
        }
    }

    // MARK: Changing (the app's own changes; bulk changes are done by the worker)

    /// Change one chapter in place. False when there is no such chapter or its set cannot be edited.
    @discardableResult
    mutating func update(_ path: ChapterPath, _ change: (inout Chapter) -> Void) -> Bool {
        guard isEditable(path), !path.isEdition else { return false }
        func apply(_ list: inout [Chapter], _ positions: ArraySlice<Int>) -> Bool {
            guard let first = positions.first, list.indices.contains(first) else { return false }
            if positions.count == 1 { change(&list[first]); return true }
            return apply(&list[first].children, positions.dropFirst())
        }
        return apply(&editions[path.edition].chapters, path.chapter[...])
    }

    /// Change one set in place.
    @discardableResult
    mutating func updateEdition(_ number: Int, _ change: (inout ChapterEdition) -> Void) -> Bool {
        guard editions.indices.contains(number), !editions[number].readOnly else { return false }
        change(&editions[number])
        return true
    }

    /// A new, empty set with its own UID. Exactly one set is the default, so the first one made is.
    @discardableResult
    mutating func addEdition(at index: Int) -> ChapterPath {
        var used = usedUIDs
        var edition = ChapterEdition()
        edition.uid = Self.newUID(avoiding: &used)
        edition.isDefault = !editions.contains { $0.isDefault }
        let place = min(max(index, 0), editions.count)
        editions.insert(edition, at: place)
        return ChapterPath(edition: place)
    }

    /// A chapter with one name, a UID of its own and a start time.
    func makeChapter(start: ChapterTime, name: String, language: String = "und") -> Chapter {
        var used = usedUIDs
        var chapter = Chapter()
        chapter.uid = Self.newUID(avoiding: &used)
        chapter.start = start
        chapter.names = [ChapterName(name: name, language: language)]
        return chapter
    }

    /// Put a chapter in the list that `parent` names (a set, or a chapter for a sub-chapter) at `index`.
    /// Returns where it went, or nil when the set cannot be edited or the nesting would be too deep.
    @discardableResult
    mutating func insert(_ chapter: Chapter, into parent: ChapterPath, at index: Int) -> ChapterPath? {
        guard isEditable(parent), parent.depth + 1 <= Self.deepest else { return nil }
        func put(_ list: inout [Chapter]) -> Int {
            let place = min(max(index, 0), list.count)
            list.insert(chapter, at: place)
            return place
        }
        var place = 0
        if parent.isEdition {
            place = put(&editions[parent.edition].chapters)
        } else {
            guard update(parent, { place = put(&$0.children) }) else { return nil }
        }
        return parent.child(place)
    }

    /// Remove a set or chapter. A removed default set hands the flag to the first one left.
    @discardableResult
    mutating func remove(_ path: ChapterPath) -> Bool {
        guard isEditable(path) else { return false }
        if path.isEdition {
            let wasDefault = editions[path.edition].isDefault
            editions.remove(at: path.edition)
            if wasDefault, let first = editions.firstIndex(where: { !$0.readOnly }) { editions[first].isDefault = true }
            return true
        }
        guard let parent = path.parent, let position = path.chapter.last else { return false }
        if parent.isEdition {
            editions[path.edition].chapters.remove(at: position)
            return true
        }
        return update(parent) { $0.children.remove(at: position) }
    }

    /// Move a set up or down among the sets. Returns its new place.
    @discardableResult
    mutating func moveEdition(_ number: Int, by step: Int) -> Int? {
        let target = number + step
        guard editions.indices.contains(number), editions.indices.contains(target) else { return nil }
        editions.swapAt(number, target)
        return target
    }

    /// A deep copy of a set or chapter with new UIDs everywhere. A copy of a set is never the default one.
    func copy(of path: ChapterPath) -> ChapterClip? {
        var used = usedUIDs
        func renew(_ chapter: Chapter) -> Chapter {
            var clone = chapter
            clone.uid = Self.newUID(avoiding: &used)
            // A copy is not the chapter its MP3 frame belongs to: it loses the frame's id (so it never takes the
            // original's picture or link) but keeps the list of parts, so the checks can say it gets none.
            clone.rest.removeValue(forKey: "id3Element")
            clone.children = chapter.children.map(renew)
            return clone
        }
        if path.isEdition {
            guard var clone = edition(path) else { return nil }
            clone.uid = Self.newUID(avoiding: &used)
            clone.isDefault = false
            clone.readOnly = false
            clone.readOnlyReason = nil
            clone.raw = nil
            clone.chapters = clone.chapters.map(renew)
            return .edition(clone)
        }
        return chapter(at: path).map { .chapter(renew($0)) }
    }

    /// Put a copied item in this list. A set goes after the last one; a chapter goes at the top level of the
    /// first editable set (a new set is made when there is none), in time order where the times are known.
    @discardableResult
    mutating func paste(_ clip: ChapterClip) -> ChapterPath? {
        var used = usedUIDs
        func renew(_ chapter: Chapter) -> Chapter {
            var clone = chapter
            clone.uid = clone.uid == 0 || used.contains(clone.uid) ? Self.newUID(avoiding: &used) : clone.uid
            used.insert(clone.uid)
            clone.children = chapter.children.map(renew)
            return clone
        }
        switch clip {
        case .edition(var edition):
            edition.uid = edition.uid == 0 || used.contains(edition.uid) ? Self.newUID(avoiding: &used) : edition.uid
            used.insert(edition.uid)
            edition.chapters = edition.chapters.map(renew)
            edition.isDefault = !editions.contains { $0.isDefault }
            editions.append(edition)
            return ChapterPath(edition: editions.count - 1)
        case .chapter(let chapter):
            var number = editions.firstIndex { !$0.readOnly }
            if number == nil { number = addEdition(at: editions.count).edition }
            guard let target = number else { return nil }
            let fresh = renew(chapter)
            let place = editions[target].chapters.firstIndex {
                guard let before = $0.start.knownNanoseconds, let mine = fresh.start.knownNanoseconds else { return false }
                return before > mine
            } ?? editions[target].chapters.count
            return insert(fresh, into: ChapterPath(edition: target), at: place)
        }
    }

    /// Put every list in time order where the times are known, parents' children too. Chapters whose time is a picture
    /// number keep their place until the worker has turned the number into a time (`nanoseconds` knows it when it can).
    mutating func sortByTime(_ nanoseconds: (ChapterTime) -> Int64?) {
        func sorted(_ list: [Chapter]) -> [Chapter] {
            let ordered = list.map { chapter -> Chapter in var copy = chapter; copy.children = sorted(chapter.children); return copy }
            let keys = ordered.map { nanoseconds($0.start) }
            guard !keys.contains(where: { $0 == nil }) else { return ordered }
            return zip(ordered, keys).enumerated()
                .sorted { ($0.element.1!, $0.offset) < ($1.element.1!, $1.offset) }
                .map { $0.element.0 }
        }
        for number in editions.indices where !editions[number].readOnly {
            editions[number].chapters = sorted(editions[number].chapters)
        }
    }

    /// Give every chapter and set with no UID one, as the worker does at save, so that the editor shows what is written.
    mutating func fillUIDs() {
        var used = usedUIDs
        func fill(_ list: inout [Chapter]) {
            for position in list.indices {
                if list[position].uid == 0 { list[position].uid = Self.newUID(avoiding: &used) }
                fill(&list[position].children)
            }
        }
        for number in editions.indices {
            if editions[number].uid == 0 { editions[number].uid = Self.newUID(avoiding: &used) }
            fill(&editions[number].chapters)
        }
    }
}

// MARK: - What the worker says

/// One thing the checks found (plan section 6.5). Errors stop Save; warnings do not.
struct ChapterProblem: Decodable, Equatable, Identifiable {
    var level: String
    var code: String
    var message: String
    var edition: Int?
    var path: [Int]
    var fix: String?

    var id: String { "\(level)/\(code)/\(edition ?? -1)/\(path)/\(message)" }
    var isError: Bool { level == "error" }

    /// Where the problem is, when it names a place.
    var location: ChapterPath? {
        guard let edition else { return nil }
        return ChapterPath(edition: edition, chapter: path)
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        level = try c.value("level", "warning")
        code = try c.value("code", "")
        message = try c.value("message", "")
        edition = try c.decodeIfPresent(Int.self, forKey: AnyKey("edition"))
        path = try c.value("path", [])
        fix = try c.decodeIfPresent(String.self, forKey: AnyKey("fix"))
    }

    /// The button's words for a fix the editor can apply (plan section 6.5), or nil.
    var fixTitle: String? {
        switch fix {
        case "end-at-next-start": return "End Where the Next Starts"
        case "fit-in-parent": return "Fit Inside Parent"
        case "remove-edition": return "Remove Edition"
        case "name-it": return "Name It \u{201C}Chapter NN\u{201D}"
        case "new-uid": return "New UID"
        case "snap-to-frame": return "Snap to Frame"
        case "remove-picture": return "Remove Picture"
        case "remove-pictures": return "Remove All Pictures"
        case "first-frames": return "Use First Frame for the Others"
        default: return nil
        }
    }
}

/// What the worker knows about the file: its kind, length and pictures, and the revision a save must match.
struct ChapterFileInfo: Decodable, Equatable {
    var format: String
    var duration: Int64?
    var frameRate: String?
    var frameNs: Int64?
    var hasVideo: Bool
    var notes: [String]
    var size: Int64?
    var revision: [Int64]
    var readOnly: Bool

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        format = try c.value("format", "")
        duration = try c.decodeIfPresent(Int64.self, forKey: AnyKey("duration"))
        frameRate = try c.decodeIfPresent(String.self, forKey: AnyKey("frameRate"))
        frameNs = try c.decodeIfPresent(Int64.self, forKey: AnyKey("frameNs"))
        hasVideo = try c.value("hasVideo", false)
        notes = try c.value("notes", [])
        size = try c.decodeIfPresent(Int64.self, forKey: AnyKey("size"))
        revision = try c.value("revision", [])
        readOnly = try c.value("readOnly", false)
    }
}

/// The reply to `--read-chapters`.
struct ChapterReadReply: Decodable {
    var document: ChapterDocument
    var info: ChapterFileInfo
    var problems: [ChapterProblem]
    var losses: [LossItem]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        document = try c.decode(ChapterDocument.self, forKey: AnyKey("document"))
        info = try c.decode(ChapterFileInfo.self, forKey: AnyKey("info"))
        problems = try c.value("problems", [])
        losses = (try c.value("losses", [Lenient<LossItem>]())).compactMap(\.value)
    }
}

/// The reply to `--check-chapters`: the document with every time in nanoseconds, and what to tell the person.
struct ChapterCheckReply: Decodable {
    var document: ChapterDocument
    var problems: [ChapterProblem]
    var losses: [LossItem]
    var notes: [String]
    var hasErrors: Bool
    /// The tag frames (or parts of one) of an MP3 that saving would leave out; the save is sent this list back as the one
    /// the person agreed to, and refuses to leave out anything else.
    var tagLost: [String]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: AnyKey.self)
        document = try c.decode(ChapterDocument.self, forKey: AnyKey("document"))
        tagLost = try c.value("tagLost", [])
        problems = try c.value("problems", [])
        losses = (try c.value("losses", [Lenient<LossItem>]())).compactMap(\.value)
        notes = try c.value("notes", [])
        hasErrors = try c.value("hasErrors", false)
    }
}

// MARK: - The jobs the app sends

/// `--check-chapters`: resolve picture numbers and milliseconds, then check the list against an output.
struct ChapterCheckJob: Encodable {
    var source: String
    var document: ChapterDocument
    var output: String
    var checkFrames: Bool
    /// The session's picture folder, and the setting that adds first-frame pictures at a save (D-127).
    var pictureFolder: String?
    var automaticPictures: Bool?
}

/// `--save-chapters`: replace the file with a copy that has these chapters. Only after the person agrees.
struct ChapterSaveJob: Encodable {
    var source: String
    var document: ChapterDocument
    var revision: [Int64]
    var replaceOriginal: Bool
    var pictureFolder: String?
    var automaticPictures: Bool?
    var agreedTagLoss: [String]?
}

/// `--import-chapters`.
struct ChapterImportJob: Encodable {
    var path: String
    var kind: String?
    var language: String
}

/// `--export-chapters`.
struct ChapterExportJob: Encodable {
    var document: ChapterDocument
    var kind: String
    var path: String
}

/// `--modify-chapters`: one bulk change (shift, stretch, language, renumber, sort, generate). The fields not used by
/// an action are left out.
struct ChapterModifyJob: Encodable {
    var document: ChapterDocument
    var action: String
    var edition: Int
    var path: [Int]
    var offsetMs: Double?
    var factor: String?
    var language: String?
    var pattern: String?
    var stepMs: Double?
    var parts: Int?
    /// For "first-frames": the file to take the frames from and the picture folder.
    var source: String?
    var pictureFolder: String?
}

/// `--chapter-picture`: store a chapter picture from a picture number of the file, or from a picture file.
struct ChapterPictureJob: Encodable {
    var path: String
    var frame: Int?
    var image: String?
    var pictureFolder: String
    var hasVideo: Bool
}

/// `details` are the plain lines that say what was done to a chosen picture (scaled, converted, transparency, location).
struct ChapterPictureReply: Decodable { var picture: ChapterPicture; var details: [String]? }

/// The rules of "which chapter gets the shown frame" and of the picture column, with no window.
extension ChapterDocument {
    /// The chapter that gets a picture taken at `time` (nanoseconds): the selected chapter when the time lies inside it
    /// (its end, or where the next chapter of its list starts, or the end of the file); otherwise the top-level chapter
    /// of the selected set that contains the time. Nil when nothing contains it.
    func pictureTarget(atNanoseconds time: Int64, selected: ChapterPath?, endOfFile: Int64?) -> ChapterPath? {
        func span(_ list: [Chapter], _ position: Int) -> Range<Int64>? {
            guard let start = list[position].start.knownNanoseconds else { return nil }
            var end = list[position].end?.knownNanoseconds
            if end == nil && position + 1 < list.count { end = list[position + 1].start.knownNanoseconds }
            if end == nil { end = endOfFile }
            guard let stop = end, stop > start else { return start..<Int64.max }
            return start..<stop
        }
        func siblings(_ path: ChapterPath) -> [Chapter]? {
            guard let holder = edition(path), !path.chapter.isEmpty else { return nil }
            var list = holder.chapters
            for position in path.chapter.dropLast() {
                guard list.indices.contains(position) else { return nil }
                list = list[position].children
            }
            return list
        }
        if let selected, !selected.isEdition, let list = siblings(selected), let position = selected.chapter.last,
           list.indices.contains(position), let range = span(list, position), range.contains(time) {
            return selected
        }
        let number = selected?.edition ?? 0
        guard let chosen = edition(ChapterPath(edition: number)) else { return nil }
        for position in chosen.chapters.indices where !chosen.chapters[position].hidden && chosen.chapters[position].enabled {
            if let range = span(chosen.chapters, position), range.contains(time) {
                return ChapterPath(edition: number, chapter: [position])
            }
        }
        return nil
    }

    /// How many chapters of the document hold a picture.
    var pictureCount: Int { allPaths.filter { chapter(at: $0)?.picture != nil }.count }
}

/// What each kind of output cannot hold, for the marks in the tree (plan section 6.1). The words of the loss list
/// come from the worker; these marks only say where to look.
enum ChapterOutput {
    /// The names the worker's checks use: mkv, webm, mp4, m4a, mov, mp3, ogg or flac.
    static func workerName(forFormat format: String) -> String {
        switch format.lowercased() {
        case "mkv", "mka": return "mkv"
        case "webm", "weba": return "webm"
        case "m4a", "m4b": return "m4a"
        case "mov", "qt": return "mov"
        case "mp3": return "mp3"
        case "flac": return "flac"
        case "ogg", "oga", "opus": return "ogg"
        default: return "mp4"
        }
    }

    /// True when only the first set's top level is kept (MP4, M4A, MOV, MP3, Ogg, FLAC).
    static func keepsFirstSetTopLevelOnly(_ output: String) -> Bool { !["mkv", "webm"].contains(output) }

    /// The short name used in the marks, such as "MP4 and MOV".
    static func marksName(_ output: String) -> String {
        switch output {
        case "mp4", "m4a", "mov": return "MP4 and MOV"
        case "mp3": return "MP3"
        case "ogg": return "Ogg"
        case "flac": return "FLAC"
        default: return output.uppercased()
        }
    }

    /// What is left out of `output` for one row, in words for a mark, or nil when it is kept.
    static func leftOut(_ document: ChapterDocument, _ path: ChapterPath, output: String) -> String? {
        guard keepsFirstSetTopLevelOnly(output) else { return nil }
        let name = marksName(output)
        if path.isEdition { return path.edition > 0 ? "other chapter set, left out of \(name)" : nil }
        if path.edition > 0 { return "in another chapter set, left out of \(name)" }
        if path.depth > 1 { return "sub-chapter, left out of \(name)" }
        if let chapter = document.chapter(at: path), chapter.hidden || !chapter.enabled {
            return "hidden or disabled, left out of \(name)"
        }
        return nil
    }
}

// MARK: - Language tags (D-123): the picker's data and rules, with no window

/// What `--language-tags` prints: the registry's languages, scripts, regions and variants, once per app run. The app
/// keeps no language rules of its own; every typed tag is checked by the worker.
struct LanguageTagLists: Decodable {
    struct Language: Decodable, Identifiable {
        var subtag: String
        var name: String
        var native: String
        var scripts: [String]?
        var regions: [String]?
        /// The old three-letter codes files store for a two-letter language ("eng", "chi" and "zho" for en and zh).
        var codes: [String]?
        var id: String { subtag }
    }
    /// A full tag the bundled display list names (pt-BR, zh-Hant, sr-Latn-RS), valid by the registry (#367).
    struct FullTag: Decodable, Identifiable {
        var tag: String
        var name: String
        var native: String
        var id: String { tag }
    }
    struct Subtag: Decodable, Identifiable {
        var subtag: String
        var name: String
        var id: String { subtag }
    }
    struct Variant: Decodable, Identifiable {
        var subtag: String
        var name: String
        var prefixes: [String]
        var id: String { subtag }
    }
    var fileDate: String
    /// Absent from a worker that predates the suggestions; the picker then offers languages only.
    var tags: [FullTag]?
    var languages: [Language]
    var scripts: [Subtag]
    var regions: [Subtag]
    var variants: [Variant]
}

/// What `--check-language` prints for one typed tag.
struct LanguageCheck: Decodable, Equatable {
    var valid: Bool
    var reason: String?
    var tag: String?
    var name: String?
    var legacyCode: String?
    var mp4Code: String?
    var script: String?
    var region: String?
    var variants: [String]?
}

/// Pure rules of the language picker: building a tag from its parts, taking one apart, and searching the lists.
enum LanguageTagComposer {
    /// language, then script, region and variant, in the case RFC 5646 recommends (en-ZA, zh-Hant-TW, es-419).
    /// Empty parts are left out.
    static func compose(language: String, script: String = "", region: String = "", variant: String = "") -> String {
        var parts = [language.lowercased()]
        if !script.isEmpty { parts.append(script.prefix(1).uppercased() + script.dropFirst().lowercased()) }
        if !region.isEmpty { parts.append(region.uppercased()) }
        if !variant.isEmpty { parts.append(variant.lowercased()) }
        return parts.joined(separator: "-")
    }

    /// A tag taken apart by the shape of its parts (a four-letter part is a script; two letters or three digits a
    /// region; five to eight characters a variant). Anything that does not fit stays in `rest` and the picker then
    /// treats the tag as custom.
    static func split(_ tag: String) -> (language: String, script: String, region: String, variant: String, rest: [String]) {
        var pieces = tag.split(separator: "-").map(String.init)
        guard !pieces.isEmpty else { return ("", "", "", "", []) }
        let language = pieces.removeFirst().lowercased()
        var script = "", region = "", variant = ""
        if let first = pieces.first, first.count == 4, first.allSatisfy(\.isLetter) {
            script = first.prefix(1).uppercased() + first.dropFirst().lowercased(); pieces.removeFirst()
        }
        if let first = pieces.first, (first.count == 2 && first.allSatisfy(\.isLetter)) || (first.count == 3 && first.allSatisfy(\.isNumber)) {
            region = first.uppercased(); pieces.removeFirst()
        }
        if let first = pieces.first, first.count >= 4, first.count <= 8 {
            variant = first.lowercased(); pieces.removeFirst()
        }
        return (language, script, region, variant, pieces)
    }

    /// True when the picker's three menus can show this tag exactly (no extensions, no private use, one variant).
    static func fitsTheMenus(_ tag: String) -> Bool {
        let parts = split(tag)
        return parts.rest.isEmpty && !parts.language.isEmpty && parts.language != "x" && parts.language.count <= 3
    }

    /// Languages matching a search: an exact code, an exact name or a three-letter code a file stores first (so
    /// "English" comes before the English-based creoles), then names that start with the text, then names or native
    /// names that contain it. Text that looks like a tag ("pt-br") searches for its language ("pt"). Case and accents
    /// do not matter. At most `limit` are returned.
    static func search(_ lists: LanguageTagLists, _ query: String, limit: Int = 80) -> [LanguageTagLists.Language] {
        var needle = query.trimmingCharacters(in: .whitespacesAndNewlines).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        if let dash = needle.firstIndex(of: "-"), dash != needle.startIndex { needle = String(needle[..<dash]) }
        if needle.isEmpty { return Array(lists.languages.prefix(limit)) }
        var exact: [LanguageTagLists.Language] = [], starts: [LanguageTagLists.Language] = [], inside: [LanguageTagLists.Language] = []
        for language in lists.languages {
            let name = language.name.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            let native = language.native.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
            if language.subtag == needle || name == needle || (language.codes ?? []).contains(needle) { exact.append(language) }
            else if name.hasPrefix(needle) || native.hasPrefix(needle) { starts.append(language) }
            else if name.contains(needle) || native.contains(needle) { inside.append(language) }
        }
        return Array((exact + starts + inside).prefix(limit))
    }

    /// One row of the suggestions under the Language box.
    struct Suggestion: Identifiable, Equatable {
        /// The tag the row puts in the box.
        var tag: String
        /// The name in words ("Portuguese (Brazil)").
        var name: String
        /// The language's own name for itself, empty when it is the same as `name`.
        var native: String
        var id: String { tag }
        /// What the row shows on the left.
        var title: String { native.isEmpty ? name : "\(name) · \(native)" }
    }

    private static func fold(_ text: String) -> String {
        text.trimmingCharacters(in: .whitespacesAndNewlines).folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
    }

    /// The rows to suggest under the box for what has been typed (#367, D-220), at most `limit`. Nothing for an empty
    /// box. In order: the exact tag (or a three-letter code a file stores, "eng" for English), a name that is exactly
    /// what was typed, then tags that start
    /// with the text ("pt-" lists pt-BR, pt-PT and so on), then names that start with it, then names that contain it.
    /// Within each group the recently used tags come first, then by name, so "English" is before "English (Ghana)".
    /// A tag the worker has not listed is never invented: typing a custom tag simply shows no rows.
    static func suggestions(_ lists: LanguageTagLists, _ typed: String, recent: [String] = [], limit: Int = 12) -> [Suggestion] {
        let needle = fold(typed)
        if needle.isEmpty { return [] }
        let recentSet = Set(recent.map { $0.lowercased() })
        struct Candidate { var row: Suggestion; var codes: [String] }
        var pool: [Candidate] = [Candidate(row: Suggestion(tag: "und", name: "Undetermined", native: ""), codes: [])]
        for language in lists.languages {
            pool.append(Candidate(row: Suggestion(tag: language.subtag, name: language.name,
                                                  native: language.native == language.name ? "" : language.native),
                                  codes: language.codes ?? []))
        }
        for full in lists.tags ?? [] {
            pool.append(Candidate(row: Suggestion(tag: full.tag, name: full.name, native: full.native == full.name ? "" : full.native), codes: []))
        }
        var groups: [[Suggestion]] = [[], [], [], [], []]
        var seen = Set<String>()
        for item in pool {
            let key = item.row.tag.lowercased()
            if seen.contains(key) { continue }
            let name = fold(item.row.name), native = fold(item.row.native)
            let group: Int
            if key == needle || item.codes.contains(needle) { group = 0 }
            else if name == needle { group = 1 }
            else if key.hasPrefix(needle) { group = 2 }
            else if name.hasPrefix(needle) || native.hasPrefix(needle) { group = 3 }
            else if name.contains(needle) || native.contains(needle) { group = 4 }
            else { continue }
            seen.insert(key)
            groups[group].append(item.row)
        }
        func ordered(_ rows: [Suggestion]) -> [Suggestion] {
            rows.enumerated().sorted { a, b in
                let ra = recentSet.contains(a.element.tag.lowercased()), rb = recentSet.contains(b.element.tag.lowercased())
                if ra != rb { return ra }
                let na = a.element.name.lowercased(), nb = b.element.name.lowercased()
                return na == nb ? a.offset < b.offset : na < nb
            }.map(\.element)
        }
        return Array(groups.flatMap(ordered).prefix(limit))
    }

    /// The registered subtag for a typed language part: "eng" gives "en"; anything else is returned in lower case.
    static func canonicalLanguage(_ lists: LanguageTagLists, _ code: String) -> String {
        let lower = code.lowercased()
        return lists.languages.first { $0.codes?.contains(lower) ?? false }?.subtag ?? lower
    }

    /// The full tags to list under a language in the picker (the common ones the display list names), narrowed by
    /// what was typed when that looks like a tag ("pt-b" keeps pt-BR). At most `limit`, in name order.
    static func tags(_ lists: LanguageTagLists, under language: String, matching query: String = "", limit: Int = 40) -> [LanguageTagLists.FullTag] {
        let needle = fold(query)
        let narrow = needle.contains("-")
        return Array((lists.tags ?? []).filter { full in
            full.tag.lowercased().hasPrefix(language.lowercased() + "-") && (!narrow || full.tag.lowercased().hasPrefix(needle))
        }.prefix(limit))
    }

    /// The scripts to offer for a language: those the app's own list knows for it first, then the rest.
    static func scripts(_ lists: LanguageTagLists, for language: String) -> (first: [LanguageTagLists.Subtag], others: [LanguageTagLists.Subtag]) {
        let known = Set(lists.languages.first { $0.subtag == language }?.scripts ?? [])
        return (lists.scripts.filter { known.contains($0.subtag) }, lists.scripts.filter { !known.contains($0.subtag) })
    }

    /// The regions to offer for a language: those the app's own list knows for it first, then the rest.
    static func regions(_ lists: LanguageTagLists, for language: String) -> (first: [LanguageTagLists.Subtag], others: [LanguageTagLists.Subtag]) {
        let known = Set(lists.languages.first { $0.subtag == language }?.regions ?? [])
        return (lists.regions.filter { known.contains($0.subtag) }, lists.regions.filter { !known.contains($0.subtag) })
    }

    /// The variants whose prefix fits the tag so far (a variant with no prefix fits any).
    static func variants(_ lists: LanguageTagLists, after tag: String) -> [LanguageTagLists.Variant] {
        let lower = tag.lowercased()
        return lists.variants.filter { variant in
            variant.prefixes.isEmpty || variant.prefixes.contains { lower == $0 || lower.hasPrefix($0 + "-") }
        }
    }

    /// The most recent tags first, without repeats (case-insensitive), at most `limit`.
    static func remember(_ tag: String, in recent: [String], limit: Int = 8) -> [String] {
        let trimmed = tag.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty, trimmed.lowercased() != "und" else { return recent }
        return Array(([trimmed] + recent.filter { $0.lowercased() != trimmed.lowercased() }).prefix(limit))
    }
}


/// `--chapter-bars`: look for black bars on a stored picture and make the cropped picture for the sheet (D-133).
struct ChapterBarsJob: Encodable {
    var pictureFolder: String
    var picture: ChapterPicture
}

struct ChapterBarsOffer: Decodable {
    var text: String
    var before: ChapterPicture
    var after: ChapterPicture
}

struct ChapterBarsReply: Decodable { var offer: ChapterBarsOffer? }

/// What the black-bars sheet shows. The chapter is found again by its UID when the person answers.
struct BarsPreview: Identifiable {
    let id = UUID()
    let path: ChapterPath
    let uid: UInt64
    let offer: ChapterBarsOffer
}
