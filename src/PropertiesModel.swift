// The grouped Properties model: decoding what the worker wrote, and the pure rules for levels, search and reports (D-190 to D-195).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No views here, so a window-less check can run all of it (tests/properties_model_check.swift). The worker's JSON
// (schema 1, documented in docs/properties-json.md) decodes leniently: a missing or odd field never stops the rest.

// This file is the Swift side of the grouped Properties view: a plain value model (no views, no windows) that decodes
// the JSON document the Python worker writes (src/properties_model.py builds it; docs/properties-json.md describes
// schema 1) and holds the pure rules for what the view shows.
// How it fits: PropertiesView and its helpers (see tests/test_properties_view.py) read these types; the worker's output
// is decoded here once and then only filtered, searched, copied as text or exported as JSON. Nothing here reads the
// media file again (D-193).
// Decoding is deliberately lenient: every field has a default, so one missing or odd field never hides the rest of the
// document. Only a schema number newer than this build knows is refused (see PropertiesModel.decode).
// Foundation is Apple's base framework (strings, JSON coding, Data):
// https://developer.apple.com/documentation/foundation
import Foundation

/// How much of the model is shown. Changing it only filters; the file is never read again (D-193).
/// The enum has a raw string value so the case names double as the words shown in the picker, and it conforms to
/// Codable (read/write as JSON), CaseIterable (a list of all cases for the picker). See
/// https://docs.swift.org/swift-book/documentation/the-swift-programming-language/enumerations/
enum PropertiesLevel: String, CaseIterable, Codable {
    // Three levels, each with the words shown to the user as its raw value.
    case key = "Key facts", standard = "Standard", everything = "Everything"

    /// The order of the words the worker uses for a fact's level.
    /// Rank as a number so levels can be compared: 0 key, 1 standard, 2 everything.
    var rank: Int { Self.rank(of: wire) }
    /// The word the worker writes into the JSON for this level (not the same as the words shown to the user).
    // Nested conditional expression: key -> "key", standard -> "standard", otherwise "everything".
    var wire: String { self == .key ? "key" : self == .standard ? "standard" : "everything" }

    /// Rank of a level word taken from the JSON. An unknown word counts as "standard" (1) so odd data still shows.
    static func rank(of wire: String) -> Int { wire == "key" ? 0 : wire == "everything" ? 2 : 1 }
    /// The UserDefaults key under which the chosen level is remembered between runs.
    static let storageKey = "properties.level"
}

/// What the search and the Show menu leave in.
/// The cases of the Show menu: a raw value that is the menu text.
enum PropertiesShow: String, CaseIterable {
    // All facts, only facts where the sources disagreed, or only the notices.
    case all = "All", differences = "Only where sources differ", notices = "Only notices"
}

// PropJSON can hold any JSON value, so the raw tool output can be stored in the model and written back unchanged. Each
// case holds one JSON kind; array and object cases hold more PropJSON values (a recursive enum). Equatable lets values
// be compared with ==.
/// Any JSON value, so the raw tool outputs can be kept and written out unchanged.
enum PropJSON: Codable, Equatable {
    // The seven kinds of JSON value. Numbers are stored as Double.
    case null, bool(Bool), number(Double), string(String), array([PropJSON]), object([String: PropJSON])

    /// Decode: try each JSON kind in turn until one fits. `try?` turns a failed attempt into nil so the next kind can
    /// be tried. Throws only if the container itself cannot be opened.
    init(from decoder: Decoder) throws {
        // A single-value container reads whatever one JSON value is next, without knowing its kind in advance.
        let single = try decoder.singleValueContainer()
        // JSON null.
        if single.decodeNil() { self = .null }
        // Bool is tried before Double because JSON true/false should not become numbers.
        else if let value = try? single.decode(Bool.self) { self = .bool(value) }
        // Any number.
        else if let value = try? single.decode(Double.self) { self = .number(value) }
        // Any string.
        else if let value = try? single.decode(String.self) { self = .string(value) }
        // An array of more PropJSON values (recursion).
        else if let value = try? single.decode([PropJSON].self) { self = .array(value) }
        // An object with string keys and PropJSON values.
        else if let value = try? single.decode([String: PropJSON].self) { self = .object(value) }
        // Anything unknown becomes null instead of failing.
        else { self = .null }
    }

    /// Encode: write the stored value back as the same JSON kind. Throws if the encoder refuses a value.
    func encode(to encoder: Encoder) throws {
        // A mutable single-value container to write one value into.
        var single = encoder.singleValueContainer()
        // Choose by case.
        switch self {
        case .null: try single.encodeNil()
        case .bool(let value): try single.encode(value)
        case .number(let value): try single.encode(value)
        case .string(let value): try single.encode(value)
        case .array(let value): try single.encode(value)
        case .object(let value): try single.encode(value)
        }
    }

    /// The string inside a .string value, or nil for every other kind (a one-line if-case pattern).
    var text: String? { if case .string(let value) = self { return value }; return nil }
}

/// Add a helper to every keyed decoding container (the object being decoded).
extension KeyedDecodingContainer {
    /// lenient: decode the value for a key, or return the fallback when the key is absent, null or of the wrong type.
    /// `try?` swallows the error and `??` supplies the fallback. File-private: used only by the decoders below.
    fileprivate func lenient<T: Decodable>(_ key: Key, _ fallback: T) -> T { (try? decodeIfPresent(T.self, forKey: key)) ?? fallback }
}

/// One source's version of a value: the source id (ours, mediainfo, ffprobe, scan) and the text it gave.
struct PropSourceValue: Codable, Equatable { var source: String; var value: String }

/// Present only when sources gave different values for a fact: every source's value, the rule that says why one was
/// chosen and a note.
struct PropDiffers: Codable, Equatable {
    // Every source's value, in the order the worker gave them.
    var values: [PropSourceValue]
    // A plain sentence saying why the chosen value is preferred.
    var rule: String
    // An extra explanatory note, may be empty.
    var note: String
    /// Custom decoder so a missing field gives an empty value instead of an error.
    init(from decoder: Decoder) throws {
        // Open the keyed container using the Keys enum below.
        let c = try decoder.container(keyedBy: Keys.self)
        // Read each field leniently with an empty fallback (three statements on one line).
        values = c.lenient(.values, []); rule = c.lenient(.rule, ""); note = c.lenient(.note, "")
    }
    /// Names of the JSON keys; the raw value is the key text.
    enum Keys: String, CodingKey { case values, rule, note }
}

/// One fact shown as a row: a label and a value plus where it came from. Identifiable (by id) lets SwiftUI lists use
/// it.
struct PropFact: Codable, Equatable, Identifiable {
    // Stable name of the fact, for example file.container.
    var id: String
    // Text shown on the left.
    var label: String
    // Text shown on the right.
    var value: String
    // Exact original text for a measured value (shown at the Everything level), or nil.
    var exact: String?
    // "key", "standard" or "everything": the lowest level at which the fact is shown.
    var level: String
    // The ids of every source that stated this fact.
    var sources: [String]
    // The id of the source whose value is shown.
    var chosen: String
    // Present only when sources disagreed.
    var differs: PropDiffers?
    // A measured number, when the fact is a measurement (the scan checks use it).
    var number: Double?

    /// Memberwise-style initialiser written by hand (a custom decoder removes the automatic one) with defaults, used by
    /// tests and code that builds facts.
    init(id: String, label: String, value: String, exact: String? = nil, level: String = "standard", sources: [String] = [],
         chosen: String = "", differs: PropDiffers? = nil, number: Double? = nil) {
        // Copy each argument into the property of the same name (several statements on a line).
        self.id = id; self.label = label; self.value = value; self.exact = exact; self.level = level
        // Same for the remaining properties.
        self.sources = sources; self.chosen = chosen; self.differs = differs; self.number = number
    }

    /// Custom decoder: reads each key leniently so one bad field never fails the whole fact.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Text fields default to empty; exact defaults to nil.
        id = c.lenient(.id, ""); label = c.lenient(.label, ""); value = c.lenient(.value, ""); exact = c.lenient(.exact, nil)
        // level defaults to "standard", lists and chosen to empty.
        level = c.lenient(.level, "standard"); sources = c.lenient(.sources, []); chosen = c.lenient(.chosen, "")
        // differs and number default to nil.
        differs = c.lenient(.differs, nil); number = c.lenient(.number, nil)
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, label, value, exact, level, sources, chosen, differs, number }

    /// Where this value came from, in words.
    /// Computed property: the source ids as words ("MediaInfo and FFprobe"), using PropertiesModel.names.
    var sourceNames: String { PropertiesModel.names(of: sources) }

    /// What VoiceOver reads for the whole row: "Channels, 6, from MediaInfo and FFprobe, sources differ".
    /// Computed property: the text VoiceOver reads for the row.
    var spoken: String {
        // Start with the label and value.
        var text = "\(label), \(value)"
        // Add where the value came from, when known.
        if !sources.isEmpty { text += ", from \(sourceNames)" }
        // Add a warning when sources disagree.
        if differs != nil { text += ", sources differ" }
        // Return the finished sentence.
        return text
    }
}

/// A titled group of facts inside a section. It may instead (or also) hold a table (columns and rows), such as the
/// chapter list.
struct PropGroup: Codable, Equatable, Identifiable {
    // Stable name of the group.
    var id: String
    // Heading shown above the group.
    var title: String
    // Lowest level of its facts; also decides whether a table is shown.
    var level: String
    // The facts, in display order.
    var facts: [PropFact]
    // Column headings of an optional table.
    var columns: [String]?
    // Table rows; each row is a list of cell texts.
    var rows: [[String]]?
    // The source that gave the table, if stated.
    var source: String?
    // A note under the table.
    var note: String?
    // How many further rows were cut off, shown as "... and N more".
    var more: Int?

    /// Hand-written initialiser with defaults (the decoder below replaces the automatic one).
    init(id: String, title: String, level: String = "standard", facts: [PropFact] = [], columns: [String]? = nil,
         rows: [[String]]? = nil, source: String? = nil, note: String? = nil, more: Int? = nil) {
        // Copy the first group of arguments into the properties.
        self.id = id; self.title = title; self.level = level; self.facts = facts; self.columns = columns; self.rows = rows
        // Copy the rest.
        self.source = source; self.note = note; self.more = more
    }

    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Identity fields and level, with defaults.
        id = c.lenient(.id, ""); title = c.lenient(.title, ""); level = c.lenient(.level, "standard")
        // The facts and the optional table parts.
        facts = c.lenient(.facts, []); columns = c.lenient(.columns, nil); rows = c.lenient(.rows, nil)
        // The remaining optional fields.
        source = c.lenient(.source, nil); note = c.lenient(.note, nil); more = c.lenient(.more, nil)
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, title, level, facts, columns, rows, source, note, more }
}

/// A short labelled badge (such as "HDR10") with a one-sentence explanation.
struct PropBadge: Codable, Equatable, Identifiable {
    // Stable name.
    var id: String
    // Text drawn in the badge.
    var text: String
    // The kind of badge (used for its style), may be empty.
    var kind: String
    // One plain sentence saying what the badge means.
    var explain: String
    // The source ids that support it.
    var sources: [String]
    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Identity, text and kind.
        id = c.lenient(.id, ""); text = c.lenient(.text, ""); kind = c.lenient(.kind, "")
        // Explanation and sources.
        explain = c.lenient(.explain, ""); sources = c.lenient(.sources, [])
    }
    /// Hand-written initialiser with defaults.
    init(id: String, text: String, kind: String = "", explain: String = "", sources: [String] = []) {
        // Copy each argument into its property.
        self.id = id; self.text = text; self.kind = kind; self.explain = explain; self.sources = sources
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, text, kind, explain, sources }
}

/// One block of the Properties window: the file itself, or one stream such as a video or audio track. It holds badges
/// and groups of facts.
struct PropSection: Codable, Equatable, Identifiable {
    // Stable name, for example "file" or "stream:1".
    var id: String
    // Section kind such as video, audio, subtitle, chapters, tags; it selects the icon.
    var kind: String
    // Heading.
    var title: String
    // Index of the stream in FFprobe's numbering, or nil for non-stream sections.
    var streamIndex: Int?
    // The container's track number, if known.
    var trackId: Int?
    // Short badges shown under the heading.
    var badges: [PropBadge]
    // The groups of facts, in display order.
    var groups: [PropGroup]

    /// Hand-written initialiser with defaults.
    init(id: String, kind: String, title: String, streamIndex: Int? = nil, trackId: Int? = nil, badges: [PropBadge] = [],
         groups: [PropGroup] = []) {
        // Copy the arguments into the properties.
        self.id = id; self.kind = kind; self.title = title; self.streamIndex = streamIndex; self.trackId = trackId
        // Copy the remaining properties.
        self.badges = badges; self.groups = groups
    }

    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Identity fields; kind defaults to "data".
        id = c.lenient(.id, ""); kind = c.lenient(.kind, "data"); title = c.lenient(.title, "")
        // Optional stream numbers.
        streamIndex = c.lenient(.streamIndex, nil); trackId = c.lenient(.trackId, nil)
        // Badges and groups default to empty lists.
        badges = c.lenient(.badges, []); groups = c.lenient(.groups, [])
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, kind, title, streamIndex, trackId, badges, groups }

    // Computed property: the SF Symbol (Apple's built-in icon name) for this kind of section. Unknown kinds get a
    // generic stack icon.
    /// The picture in the sidebar and the section heading.
    /// Pick the symbol from the section kind.
    var symbol: String {
        switch kind {
        case "video": return "film"
        case "audio": return "speaker.wave.2"
        case "subtitle": return "captions.bubble"
        case "picture": return "photo"
        case "chapters": return "list.number"
        case "tags": return "tag"
        case "sources": return "wrench.and.screwdriver"
        case "attachment": return "paperclip"
        case "file": return "doc"
        default: return "square.stack.3d.up"
        }
    }
}

/// A message about the file ("worth knowing") rather than a fact: a problem, something to note, or plain information.
struct PropNotice: Codable, Equatable, Identifiable {
    // Stable name.
    var id: String
    // "problem", "worth knowing" or "info".
    var severity: String
    // The message.
    var text: String
    // Which section or stream it concerns, such as "file" or "stream:1".
    var about: String?
    // The sources that raised it.
    var sources: [String]
    /// Hand-written initialiser with defaults.
    init(id: String, severity: String, text: String, about: String? = nil, sources: [String] = []) {
        // Copy each argument.
        self.id = id; self.severity = severity; self.text = text; self.about = about; self.sources = sources
    }
    /// Custom lenient decoder; severity defaults to "info".
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Identity, severity and text.
        id = c.lenient(.id, ""); severity = c.lenient(.severity, "info"); text = c.lenient(.text, "")
        // Optional target and sources.
        about = c.lenient(.about, nil); sources = c.lenient(.sources, [])
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, severity, text, about, sources }

    /// The word shown beside the text, so that meaning never rests on colour (D-190).
    var word: String { severity == "problem" ? "Problem" : severity == "worth knowing" ? "Worth knowing" : "Information" }
    /// The SF Symbol name to draw with the word: octagon for a problem, triangle for worth knowing, info circle
    /// otherwise.
    var symbol: String { severity == "problem" ? "xmark.octagon" : severity == "worth knowing" ? "exclamationmark.triangle" : "info.circle" }
}

/// One source of information (our own checks, MediaInfo, FFprobe or the whole-file scan) and what happened when it ran.
struct PropSource: Codable, Equatable, Identifiable {
    // Source id: ours, mediainfo, ffprobe or scan.
    var id: String
    // Name shown to the user.
    var name: String
    // Tool version text, may be empty.
    var version: String
    // Run state as the worker writes it: done, failed, timedOut, missing, running or notRun.
    var state: String
    // How long it took, if known.
    var seconds: Double?
    // Failure or status message, may be empty.
    var message: String
    /// Hand-written initialiser with defaults.
    init(id: String, name: String, version: String = "", state: String, seconds: Double? = nil, message: String = "") {
        // Copy each argument.
        self.id = id; self.name = name; self.version = version; self.state = state; self.seconds = seconds; self.message = message
    }
    /// Custom lenient decoder; state defaults to notRun.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Identity and version.
        id = c.lenient(.id, ""); name = c.lenient(.name, ""); version = c.lenient(.version, "")
        // State, time and message.
        state = c.lenient(.state, "notRun"); seconds = c.lenient(.seconds, nil); message = c.lenient(.message, "")
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case id, name, version, state, seconds, message }

    // Computed property below turns the worker's state code into words.
    /// "done", "failed", "timed out", "not installed", "not run" or "still running".
    var stateWords: String {
        // Map each state code to its words; anything else reads as not run.
        switch state {
        case "done": return "done"
        case "failed": return "failed"
        case "timedOut": return "timed out"
        case "missing": return "not installed"
        case "running": return "still running"
        default: return "not run"
        }
    }
}

/// The one-line summary of the file plus its badges, shown at the top of the window.
struct PropSummary: Codable, Equatable {
    // One sentence about the file.
    var line: String
    // Summary badges.
    var badges: [PropBadge]
    /// Initialiser with defaults.
    init(line: String = "", badges: [PropBadge] = []) { self.line = line; self.badges = badges }
    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Read both fields leniently.
        line = c.lenient(.line, ""); badges = c.lenient(.badges, [])
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case line, badges }
}

/// One whole-file measurement document from media_analysis.py (a `MEEDYA_ANALYSIS_FACTS=` line).
/// Nested type Section (below) holds the facts for one target. PropScanDocument is a Codable struct that stores one
/// measurement document.
struct PropScanDocument: Codable, Equatable {
    /// One part of a scan document: facts for one stream, or for the whole file.
    struct Section: Codable, Equatable {
        // The target: a stream number (JSON number) or the word "file".
        var streamIndex: PropJSON
        // Title of the group the facts go into.
        var group: String
        // The measured facts.
        var facts: [PropFact]
        /// Custom lenient decoder.
        init(from decoder: Decoder) throws {
            // Open the keyed container.
            let c = try decoder.container(keyedBy: Keys.self)
            // The target defaults to null; the group title defaults to the whole-file group.
            streamIndex = c.lenient(.streamIndex, PropJSON.null); group = c.lenient(.group, "Measured across the whole file")
            // Facts default to none.
            facts = c.lenient(.facts, [])
        }
        /// The JSON key names.
        enum Keys: String, CodingKey { case streamIndex, group, facts }
        /// The stream number as Int, or nil when the target is not a number.
        var target: Int? { if case .number(let value) = streamIndex { return Int(value) }; return nil }
        /// True when the target is the whole file (the word "file").
        var isFile: Bool { streamIndex.text == "file" }
    }
    // Which measuring stage produced this document.
    var stage: String
    // Its parts, one per target.
    var sections: [Section]
    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Read the stage and sections leniently.
        stage = c.lenient(.stage, ""); sections = c.lenient(.sections, [])
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case stage, sections }
}

/// The whole model of one file.
/// The schema number, revision, file facts, sources, summary, notices, sections and raw outputs: the whole properties
/// document.
struct PropertiesModel: Codable, Equatable {
    // Format number of the document; refused when newer than knownSchema.
    var schema: Int
    // 1 after FFprobe and MediaInfo finished, 2 after our own checks finished too.
    var revision: Int
    // Facts about the file itself (name, path, size, dates) as raw JSON values.
    var file: [String: PropJSON]
    // When the file was read, as text.
    var readAt: String?
    // True when the result came from a stored copy.
    var cached: Bool?
    // The sources and how each one fared.
    var sources: [PropSource]
    // The one-line summary and badges.
    var summary: PropSummary
    // Things worth knowing about the file.
    var notices: [PropNotice]
    // The sections in display order.
    var sections: [PropSection]
    // Raw tool outputs kept so they can be viewed or exported unchanged.
    var raw: [String: PropJSON]

    /// The newest schema this build understands.
    static let knownSchema = 1
    /// More than this many facts are not shown; the rest stay in the raw views (the worker applies the same bound).
    static let factLimit = 50_000

    /// Custom lenient decoder.
    init(from decoder: Decoder) throws {
        // Open the keyed container.
        let c = try decoder.container(keyedBy: Keys.self)
        // Header fields with defaults, plus the file facts.
        schema = c.lenient(.schema, 1); revision = c.lenient(.revision, 1); file = c.lenient(.file, [:]); readAt = c.lenient(.readAt, nil)
        // Cached flag, sources and summary.
        cached = c.lenient(.cached, nil); sources = c.lenient(.sources, []); summary = c.lenient(.summary, PropSummary())
        // Notices, sections and raw outputs.
        notices = c.lenient(.notices, []); sections = c.lenient(.sections, []); raw = c.lenient(.raw, [:])
    }
    /// The JSON key names.
    enum Keys: String, CodingKey { case schema, revision, file, readAt, cached, sources, summary, notices, sections, raw }

    /// Decode the worker's JSON bytes into a model. Input: the JSON data. Returns the model. Throws a decoding error
    /// for malformed JSON and a CocoaError (coderReadCorrupt) with a plain message when the schema number is newer than
    /// knownSchema. No side effects.
    static func decode(_ data: Data) throws -> PropertiesModel {
        // Decode with Foundation's JSONDecoder (https://developer.apple.com/documentation/foundation/jsondecoder).
        let model = try JSONDecoder().decode(PropertiesModel.self, from: data)
        // guard exits early with the error unless the schema is known.
        guard model.schema <= knownSchema else {
            // Build an error whose message is shown to the user.
            throw CocoaError(.coderReadCorrupt, userInfo: [NSLocalizedDescriptionKey:
                "This file's properties are in a newer form (schema \(model.schema)) than this app understands."])
        }
        // Return the model.
        return model
    }

    /// Source ids mapped to the words used in text (ours becomes "our checks", scan becomes "our scan").
    static let sourceNames = ["ours": "our checks", "mediainfo": "MediaInfo", "ffprobe": "FFprobe", "scan": "our scan"]

    /// Join source ids into words: "A", "A and B", "A, B and C". Unknown ids are used as they are. Returns an empty
    /// string for none.
    static func names(of sources: [String]) -> String {
        // Replace each id with its words (the id itself when unknown).
        let words = sources.map { sourceNames[$0] ?? $0 }
        // Switch on how many words there are.
        switch words.count {
        // None.
        case 0: return ""
        // One word.
        case 1: return words[0]
        // Two words joined by "and".
        case 2: return "\(words[0]) and \(words[1])"
        // Three or more: commas, then "and" before the last.
        default: return words.dropLast().joined(separator: ", ") + " and " + words[words.count - 1]
        }
    }

    /// The file's name from the file facts, or empty.
    var fileName: String { file["name"]?.text ?? "" }

    /// A text fact about the file, or nil when absent or not text.
    func text(_ key: String) -> String? { file[key]?.text }

    // MARK: Whole-file measurements

    /// The measurements put into each track's own section (or the file's), as groups named "Measured across the whole
    /// file", "Loudness and peaks" or "Picture check". A stage measured again replaces its earlier groups.
    /// Returns a copy of the model with scan measurements added (the model itself is a value and is not changed).
    /// Inputs: the scan documents. A stage measured again replaces its earlier groups, and earlier scan notices are
    /// dropped. No files are touched.
    func applying(scan documents: [PropScanDocument]) -> PropertiesModel {
        // Work on a copy; structs are value types so the original stays unchanged.
        var model = self
        // Titles of groups that the scan produces; only these groups can be replaced.
        let measured: Set<String> = ["Measured across the whole file", "Loudness and peaks", "Picture check", "Dolby settings over time"]
        // Visit every section by index so groups can be edited in place.
        for index in model.sections.indices {
            // Remove earlier scan groups: titled like a scan group, with at least one fact, and every fact from the
            // scan source only. User or tool facts are never removed.
            model.sections[index].groups.removeAll { measured.contains($0.title) && $0.facts.allSatisfy { $0.sources == ["scan"] } && !$0.facts.isEmpty }
        }
        // Remove the earlier scan notices (their ids start with "scan-").
        model.notices.removeAll { $0.id.hasPrefix("scan-") }
        // Counter used to make unique notice ids.
        var added = 0
        // Go through each scan document.
        for document in documents {
            // Take each part that has facts.
            for part in document.sections where !part.facts.isEmpty {
                // Find the section the part belongs to: the whole file, or the stream with the same stream number. If
                // none, skip this part.
                guard let position = model.sections.firstIndex(where: { section in
                    part.isFile ? section.id == "file" : (part.target != nil && section.streamIndex == part.target)
                }) else { continue }
                // Copy the facts so they can be tagged.
                var facts = part.facts
                // Mark every fact as coming from the scan.
                for number in facts.indices { facts[number].sources = ["scan"]; facts[number].chosen = "scan" }
                // Is there already a scan group with this title? If so, add to it.
                if let at = model.sections[position].groups.firstIndex(where: { $0.title == part.group && $0.facts.first?.sources == ["scan"] }) {
                    // Append the facts to that group.
                    model.sections[position].groups[at].facts += facts
                } else {
                    // Otherwise make a group id from the title: lower case, with every run of non-letters turned into a
                    // hyphen.
                    let slug = part.group.lowercased().split { !$0.isLetter && !$0.isNumber }.joined(separator: "-")
                    // Add a new group at the standard level.
                    model.sections[position].groups.append(PropGroup(id: slug, title: part.group, level: "standard", facts: facts))
                }
                // Count the facts so notice ids stay unique.
                added += facts.count
            }
            // Add cross-check notices for this document.
            model.notices += Self.checks(in: document, sections: model.sections, numbering: &added)
        }
        // Return the changed copy.
        return model
    }

    // Compare what the file states with what the scan measured and make notices. Inputs: the scan document, the model's
    // sections and an inout counter used for the notice ids. Returns the new notices. No side effects beyond the
    // counter.
    /// Cross-checks between what a file says and what the scan measured, as plain notices.
    static func checks(in document: PropScanDocument, sections: [PropSection], numbering: inout Int) -> [PropNotice] {
        // The notices found.
        var found: [PropNotice] = []
        /// Local function: make a notice with the next number.
        func add(_ severity: String, _ text: String, _ about: String?) {
            // Increase the counter.
            numbering += 1
            // Add the notice, marked as from the scan.
            found.append(PropNotice(id: "scan-\(numbering)", severity: severity, text: text, about: about, sources: ["scan"]))
        }
        // Check each part of the document.
        for part in document.sections {
            // What the notice is about: the file, or "stream:N".
            let about = part.isFile ? "file" : part.target.map { "stream:\($0)" }
            // The facts the file itself states for that target (empty when not found).
            let stated = sections.first { $0.id == about }?.groups.flatMap(\.facts) ?? []
            // Look at each measured fact.
            for fact in part.facts {
                // Facts without a number cannot be checked.
                guard let value = fact.number else { continue }
                // Choose the check by the fact id.
                switch fact.id {
                // Variable frame rate measured: warn only if the file says constant.
                case "scan.frame_rate_variable" where value == 1:
                    // Look for the stated frame rate mode.
                    if stated.first(where: { $0.id == "video.frame_rate_mode" })?.value.lowercased().hasPrefix("constant") == true {
                        // Say plainly that the stated and measured values disagree.
                        add("worth knowing", "The frame rate is stated as constant but the measured frame spacing varies.", about)
                    }
                // Timing gaps found.
                case "scan.timing_gaps" where value > 0:
                    // Report them with the value.
                    add("worth knowing", "Timing gaps were found (\(fact.value)).", about)
                // Longest gap between keyframes above 10 seconds.
                case "scan.keyframe_spacing_max" where value > 10:
                    // Report it in seconds with one decimal.
                    add("info", String(format: "The longest gap between keyframes is %.1f s, so seeking can be slow.", value), about)
                // True peak at or above 0 dBFS: the sound may clip.
                case "loudness.true_peak" where value >= 0:
                    // Report it with one decimal.
                    add("worth knowing", String(format: "The true peak is %.1f dBFS, at or above 0, so the sound may clip.", value), about)
                // Measured duration: compare with the stated one.
                case "scan.duration":
                    // Find the stated duration fact in the file section.
                    if let file = sections.first(where: { $0.id == "file" })?.groups.flatMap(\.facts).first(where: { $0.id == "file.duration" }),
                       let seconds = Self.seconds(fromClock: file.value), abs(seconds - value) > 1 {
                        // Report a difference of more than one second.
                        add("worth knowing", String(format: "The stated duration and the measured duration differ by %.1f s.", abs(seconds - value)), about)
                    }
                // Any other fact has no check.
                default: break
                }
            }
        }
        // Return the notices.
        return found
    }

    // Convert a clock text such as "0:00:12.021" into seconds. Returns nil unless it has exactly three colon-separated
    // numbers (hours, minutes, seconds).
    /// Seconds from "0:00:12.021".
    static func seconds(fromClock text: String) -> Double? {
        // Split on colons into text parts.
        let parts = text.split(separator: ":").map(String.init)
        // Require three numbers.
        guard parts.count == 3, let h = Double(parts[0]), let m = Double(parts[1]), let s = Double(parts[2]) else { return nil }
        // Convert to seconds.
        return h * 3600 + m * 60 + s
    }

    // MARK: Levels, search and filters

    /// What is shown: the facts at or below the level, those that match the search, and the Show choice. Groups and sections
    /// with nothing left are dropped. Chapter tables and notices follow the level too.
    /// Filter the sections for display. Inputs: the level, a search text and the Show choice. Returns copies of the
    /// sections and groups holding only what matches. Groups and sections left empty are dropped. No side effects.
    func visible(level: PropertiesLevel, search: String = "", show: PropertiesShow = .all) -> [PropSection] {
        // Fold the search text (trim spaces, ignore case and accents) once.
        let needle = Self.fold(search.trimmingCharacters(in: .whitespacesAndNewlines))
        // The sections to return.
        var result: [PropSection] = []
        // Go through each section.
        for section in sections {
            // The groups kept in this section.
            var kept: [PropGroup] = []
            // Go through each group.
            for group in section.groups {
                // Work on a copy of the group.
                var copy = group
                // Keep only the facts that pass all three tests.
                copy.facts = group.facts.filter { fact in
                    // The fact's level is at or below the chosen level.
                    PropertiesLevel.rank(of: fact.level) <= level.rank
                        // In differences mode, only facts where sources differ.
                        && (show != .differences || fact.differs != nil)
                        // With a search text, only facts that match it.
                        && (needle.isEmpty || Self.matches(fact, needle))
                }
                // A table is shown when it has rows, its level passes, differences mode is off and the search matches
                // the group or section.
                let tableShown = copy.rows != nil && PropertiesLevel.rank(of: group.level) <= level.rank
                    && show != .differences && (needle.isEmpty || Self.matches(group, needle) || Self.matches(section, needle))
                // Otherwise remove the table rows from the copy.
                if !tableShown { copy.rows = nil }
                // Keep a group that has facts or a table.
                if !copy.facts.isEmpty || tableShown { kept.append(copy) }
            }
            // In notices mode no sections are shown at all.
            if show == .notices { continue }
            // Keep a section that still has groups.
            if !kept.isEmpty { var copy = section; copy.groups = kept; result.append(copy) }
        }
        // Return the result.
        return result
    }

    /// The number of facts that match, for "12 matches".
    /// Count matches for the search, as shown by "12 matches" (facts plus table rows).
    func matchCount(level: PropertiesLevel, search: String, show: PropertiesShow = .all) -> Int {
        // Count over the visible sections.
        visible(level: level, search: search, show: show).reduce(0) { total, section in
            total + section.groups.reduce(0) { $0 + $1.facts.count + ($1.rows?.count ?? 0) }
        }
    }

    /// The count of facts on which sources differ.
    // Number of facts across all sections where sources differ.
    var differenceCount: Int { sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.filter { $0.differs != nil }.count } } }

    /// Case and accent insensitive text for comparing.
    /// Fold text for comparing: ignore case, accents (diacritics) and full/half width forms.
    static func fold(_ text: String) -> String {
        // Foundation's folding does this in one step.
        text.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
    }

    /// Search test for one fact: its label, value, exact text or any source's differing value.
    private static func matches(_ fact: PropFact, _ needle: String) -> Bool {
        // Check the label and value.
        if fold(fact.label).contains(needle) || fold(fact.value).contains(needle) { return true }
        // Check the exact text.
        if let exact = fact.exact, fold(exact).contains(needle) { return true }
        // Check each differing value.
        return fact.differs?.values.contains { fold($0.value).contains(needle) } ?? false
    }

    /// Search test for a group: its title or any table cell.
    private static func matches(_ group: PropGroup, _ needle: String) -> Bool {
        // Check title, then every cell of every row.
        fold(group.title).contains(needle) || (group.rows ?? []).contains { $0.contains { fold($0).contains(needle) } }
    }

    /// Search test for a section: its title.
    private static func matches(_ section: PropSection, _ needle: String) -> Bool { fold(section.title).contains(needle) }

    // Notices are never hidden by the level (nor by the Show choice here); the parameter exists so callers read the
    // same way as for visible().
    /// Notices that apply at this level of detail: all of them (a notice is never hidden by the level).
    func visibleNotices(show: PropertiesShow = .all) -> [PropNotice] { notices }

    // MARK: Text report

    // The text report. Inputs: level, search, show filter, app version and date text. Returns the whole report as one
    // string with notices near the top (D-194).
    /// The report as grouped text at this level and filter, with the file, date, app version, tool versions and states,
    /// and the notices at the top (D-194). Labels are aligned within each group, like MediaInfo's own text.
    func reportText(level: PropertiesLevel, search: String = "", show: PropertiesShow = .all, appVersion: String = "",
                    date: String = "") -> String {
        // Start with the title and a blank line.
        var out: [String] = ["MeedyaMuxer file properties", ""]
        // The file name, or "(unnamed)".
        let name = fileName.isEmpty ? "(unnamed)" : fileName
        // The file name row, with labels padded to 14 characters.
        out.append(Self.row("File", name, width: 14))
        // The path, when known.
        if let path = text("path") { out.append(Self.row("Path", path, width: 14)) }
        // The date, when given.
        if !date.isEmpty { out.append(Self.row("Report made", date, width: 14)) }
        // The app version, when given.
        if !appVersion.isEmpty { out.append(Self.row("App", appVersion, width: 14)) }
        // The level.
        out.append(Self.row("Level", level.rawValue, width: 14))
        // The Show filter, when not All.
        if show != .all { out.append(Self.row("Showing", show.rawValue, width: 14)) }
        // The search text, when any.
        if !search.isEmpty { out.append(Self.row("Search", search, width: 14)) }
        // One row for each source with its state.
        for source in sources {
            // A space and the version, or nothing.
            let version = source.version.isEmpty ? "" : " \(source.version)"
            // The row: name, state words and version, plus the message after a dash when there is one.
            out.append(Self.row(source.name, "\(source.stateWords)\(version)" + (source.message.isEmpty ? "" : " - \(source.message)"), width: 14))
        }
        // A blank line before the summary.
        out.append("")
        // The summary sentence.
        if !summary.line.isEmpty { out.append(summary.line) }
        // The badges as one comma-separated line.
        if !summary.badges.isEmpty { out.append("Badges: " + summary.badges.map(\.text).joined(separator: ", ")) }
        // A blank line after the summary, if it was written.
        if !summary.line.isEmpty || !summary.badges.isEmpty { out.append("") }
        // The notices, when there are any.
        if !notices.isEmpty {
            // Heading.
            out.append("Notices")
            // One indented line per notice with its severity word.
            for notice in notices { out.append("  \(notice.word): \(notice.text)") }
            // Blank line.
            out.append("")
        }
        // Unless only notices were asked for, add the sections.
        if show != .notices {
            // Take the visible sections.
            for section in visible(level: level, search: search, show: show) {
                // Add the section's lines.
                out += Self.sectionLines(section, level: level)
                // Blank line after each section.
                out.append("")
            }
        }
        // Remove trailing blank lines.
        while out.last == "" { out.removeLast() }
        // Join with newlines and end with one.
        return out.joined(separator: "\n") + "\n"
    }

    // The lines of one section: its heading and each group with its labels aligned. Returns an array of lines; no side
    // effects.
    /// The lines of one section: its heading, then each group with aligned labels.
    static func sectionLines(_ section: PropSection, level: PropertiesLevel) -> [String] {
        // Heading, then a line of "=" as long as the title (at least 4, at most 100).
        var out: [String] = [section.title, String(repeating: "=", count: min(max(section.title.count, 4), 100))]
        // Each group in turn.
        for group in section.groups {
            // Group title.
            out.append(group.title)
            // Label column width: the longest label (at most 40) plus one.
            let width = min(group.facts.map { $0.label.count }.max() ?? 0, 40) + 1
            // Each fact.
            for fact in group.facts {
                // Start with the value.
                var value = fact.value
                // At the Everything level, add the exact text in brackets.
                if let exact = fact.exact, level == .everything { value += " (\(exact))" }
                // The row, indented.
                out.append(Self.row("  " + fact.label, value, width: width + 2))
                // When sources differ, add one more line.
                if let differs = fact.differs {
                    // List "source: value" for each source.
                    let each = differs.values.map { "\(PropertiesModel.sourceNames[$0.source] ?? $0.source): \($0.value)" }.joined(separator: "; ")
                    // Add the sentence and the note.
                    out.append("      sources differ - \(each). \(differs.note)")
                }
            }
            // A table, when the group has one.
            if let rows = group.rows {
                // One line per row, cells joined by two spaces.
                for row in rows { out.append("  " + row.joined(separator: "  ")) }
                // How many rows were cut off, if any.
                if let more = group.more, more > 0 { out.append("  ... and \(more) more (see the raw views)") }
                // The note, when there is one.
                if let note = group.note, !note.isEmpty { out.append("  \(note)") }
            }
        }
        // Return the lines.
        return out
    }

    // One section as text for the Copy Section command.
    /// One section as text, for Copy Section.
    func sectionText(_ section: PropSection, level: PropertiesLevel) -> String {
        // Join the lines and end with a newline.
        Self.sectionLines(section, level: level).joined(separator: "\n") + "\n"
    }

    /// Pad the label with spaces to the width (never cut it), then ": " and the value.
    private static func row(_ label: String, _ value: String, width: Int) -> String {
        // padding(toLength:withPad:startingAt:) pads a string.
        label.padding(toLength: max(width, label.count), withPad: " ", startingAt: 0) + ": " + value
    }

    // MARK: The raw views and the JSON file

    /// The raw MediaInfo text (standard view), or empty.
    var mediaInfoText: String { raw["mediainfoText"]?.text ?? "" }
    /// The raw MediaInfo text (full view), or empty.
    var mediaInfoFullText: String { raw["mediainfoFullText"]?.text ?? "" }

    // FFprobe's output as the worker kept it; older documents fall back to the cleaned JSON.
    /// FFprobe's output exactly as it printed it (kept as text by the worker); documents made before that was kept fall back
    /// to the cleaned copy, pretty-printed. Empty when FFprobe gave none.
    var ffprobeText: String {
        // Prefer the exact text, when present and not empty.
        if let exact = raw["ffprobeText"]?.text, !exact.isEmpty { return exact }
        // Otherwise pretty-print the cleaned JSON.
        return Self.pretty(raw["ffprobeJSON"])
    }

    // The measurement text blocks from the scan, joined by blank lines.
    /// The measurement text blocks the scan printed.
    var scanText: String {
        // When the raw value is an array, take the text of each block and join.
        if case .array(let blocks)? = raw["scanText"] { return blocks.compactMap(\.text).joined(separator: "\n\n") }
        // Empty when there is none.
        return ""
    }

    /// Pretty-print a JSON value, or empty for nil or null or an encoding failure. Keys are sorted.
    static func pretty(_ value: PropJSON?) -> String {
        // Stop with an empty string unless there is a value to print.
        guard let value, value != .null, let data = try? sortedEncoder.encode(value) else { return "" }
        // Turn the bytes back into a string.
        return String(decoding: data, as: UTF8.self)
    }

    /// A JSONEncoder set to pretty, sorted, no-escaped-slashes output. A new encoder on each use.
    static var sortedEncoder: JSONEncoder {
        // Make an encoder.
        let encoder = JSONEncoder()
        // Readable output with sorted keys so files are stable.
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        // Return it.
        return encoder
    }

    // Export the whole model as JSON data. Throws on an encoding failure. The level argument is accepted but not used.
    /// The whole model as a JSON file: every source's value, the schema number, and the raw tool outputs (D-194).
    /// NOTE: the level parameter is not used; the export always holds everything.
    func jsonExport(level: PropertiesLevel? = nil) throws -> Data { try Self.sortedEncoder.encode(self) }

    // MARK: One line for the bottom of the window

    // The status line: each source's name, version and state, then the progress text.
    /// "FFprobe 9.1 - done - MediaInfo 26.10 - done - our checks - 3 of 5". `progress` is the worker's own words while it reads.
    func statusLine(progress: String = "") -> String {
        // The order the sources are shown in.
        let order = ["ffprobe", "mediainfo", "ours"]
        // Find each source by id (those missing are left out) and make one text for each.
        let parts = order.compactMap { id in sources.first { $0.id == id } }.map { source -> String in
            // A space and the version, or nothing.
            let version = source.version.isEmpty ? "" : " \(source.version)"
            // Name, version and state.
            return "\(source.name)\(version) - \(source.stateWords)"
        }
        // Join with dashes.
        var line = parts.joined(separator: " - ")
        // Add the worker's progress words when given.
        if !progress.isEmpty { line += " - \(progress)" }
        // Return the line.
        return line
    }

    // The sections shown in the sidebar: the sections that have anything at this level.
    /// The sections shown in the sidebar: every section that has anything at this level.
    func sidebar(level: PropertiesLevel) -> [PropSection] { visible(level: level) }
}
