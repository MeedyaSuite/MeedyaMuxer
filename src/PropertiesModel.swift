// The grouped Properties model: decoding what the worker wrote, and the pure rules for levels, search and reports (D-190 to D-195).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No views here, so a window-less check can run all of it (tests/properties_model_check.swift). The worker's JSON
// (schema 1, documented in docs/properties-json.md) decodes leniently: a missing or odd field never stops the rest.

import Foundation

/// How much of the model is shown. Changing it only filters; the file is never read again (D-193).
enum PropertiesLevel: String, CaseIterable, Codable {
    case key = "Key facts", standard = "Standard", everything = "Everything"

    /// The order of the words the worker uses for a fact's level.
    var rank: Int { Self.rank(of: wire) }
    var wire: String { self == .key ? "key" : self == .standard ? "standard" : "everything" }

    static func rank(of wire: String) -> Int { wire == "key" ? 0 : wire == "everything" ? 2 : 1 }
    static let storageKey = "properties.level"
}

/// What the search and the Show menu leave in.
enum PropertiesShow: String, CaseIterable {
    case all = "All", differences = "Only where sources differ", notices = "Only notices"
}

/// Any JSON value, so the raw tool outputs can be kept and written out unchanged.
enum PropJSON: Codable, Equatable {
    case null, bool(Bool), number(Double), string(String), array([PropJSON]), object([String: PropJSON])

    init(from decoder: Decoder) throws {
        let single = try decoder.singleValueContainer()
        if single.decodeNil() { self = .null }
        else if let value = try? single.decode(Bool.self) { self = .bool(value) }
        else if let value = try? single.decode(Double.self) { self = .number(value) }
        else if let value = try? single.decode(String.self) { self = .string(value) }
        else if let value = try? single.decode([PropJSON].self) { self = .array(value) }
        else if let value = try? single.decode([String: PropJSON].self) { self = .object(value) }
        else { self = .null }
    }

    func encode(to encoder: Encoder) throws {
        var single = encoder.singleValueContainer()
        switch self {
        case .null: try single.encodeNil()
        case .bool(let value): try single.encode(value)
        case .number(let value): try single.encode(value)
        case .string(let value): try single.encode(value)
        case .array(let value): try single.encode(value)
        case .object(let value): try single.encode(value)
        }
    }

    var text: String? { if case .string(let value) = self { return value }; return nil }
}

extension KeyedDecodingContainer {
    fileprivate func lenient<T: Decodable>(_ key: Key, _ fallback: T) -> T { (try? decodeIfPresent(T.self, forKey: key)) ?? fallback }
}

struct PropSourceValue: Codable, Equatable { var source: String; var value: String }

struct PropDiffers: Codable, Equatable {
    var values: [PropSourceValue]
    var rule: String
    var note: String
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        values = c.lenient(.values, []); rule = c.lenient(.rule, ""); note = c.lenient(.note, "")
    }
    enum Keys: String, CodingKey { case values, rule, note }
}

struct PropFact: Codable, Equatable, Identifiable {
    var id: String
    var label: String
    var value: String
    var exact: String?
    var level: String
    var sources: [String]
    var chosen: String
    var differs: PropDiffers?
    var number: Double?

    init(id: String, label: String, value: String, exact: String? = nil, level: String = "standard", sources: [String] = [],
         chosen: String = "", differs: PropDiffers? = nil, number: Double? = nil) {
        self.id = id; self.label = label; self.value = value; self.exact = exact; self.level = level
        self.sources = sources; self.chosen = chosen; self.differs = differs; self.number = number
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); label = c.lenient(.label, ""); value = c.lenient(.value, ""); exact = c.lenient(.exact, nil)
        level = c.lenient(.level, "standard"); sources = c.lenient(.sources, []); chosen = c.lenient(.chosen, "")
        differs = c.lenient(.differs, nil); number = c.lenient(.number, nil)
    }
    enum Keys: String, CodingKey { case id, label, value, exact, level, sources, chosen, differs, number }

    /// Where this value came from, in words.
    var sourceNames: String { PropertiesModel.names(of: sources) }

    /// What VoiceOver reads for the whole row: "Channels, 6, from MediaInfo and FFprobe, sources differ".
    var spoken: String {
        var text = "\(label), \(value)"
        if !sources.isEmpty { text += ", from \(sourceNames)" }
        if differs != nil { text += ", sources differ" }
        return text
    }
}

struct PropGroup: Codable, Equatable, Identifiable {
    var id: String
    var title: String
    var level: String
    var facts: [PropFact]
    var columns: [String]?
    var rows: [[String]]?
    var source: String?
    var note: String?
    var more: Int?

    init(id: String, title: String, level: String = "standard", facts: [PropFact] = [], columns: [String]? = nil,
         rows: [[String]]? = nil, source: String? = nil, note: String? = nil, more: Int? = nil) {
        self.id = id; self.title = title; self.level = level; self.facts = facts; self.columns = columns; self.rows = rows
        self.source = source; self.note = note; self.more = more
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); title = c.lenient(.title, ""); level = c.lenient(.level, "standard")
        facts = c.lenient(.facts, []); columns = c.lenient(.columns, nil); rows = c.lenient(.rows, nil)
        source = c.lenient(.source, nil); note = c.lenient(.note, nil); more = c.lenient(.more, nil)
    }
    enum Keys: String, CodingKey { case id, title, level, facts, columns, rows, source, note, more }
}

struct PropBadge: Codable, Equatable, Identifiable {
    var id: String
    var text: String
    var kind: String
    var explain: String
    var sources: [String]
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); text = c.lenient(.text, ""); kind = c.lenient(.kind, "")
        explain = c.lenient(.explain, ""); sources = c.lenient(.sources, [])
    }
    init(id: String, text: String, kind: String = "", explain: String = "", sources: [String] = []) {
        self.id = id; self.text = text; self.kind = kind; self.explain = explain; self.sources = sources
    }
    enum Keys: String, CodingKey { case id, text, kind, explain, sources }
}

struct PropSection: Codable, Equatable, Identifiable {
    var id: String
    var kind: String
    var title: String
    var streamIndex: Int?
    var trackId: Int?
    var badges: [PropBadge]
    var groups: [PropGroup]

    init(id: String, kind: String, title: String, streamIndex: Int? = nil, trackId: Int? = nil, badges: [PropBadge] = [],
         groups: [PropGroup] = []) {
        self.id = id; self.kind = kind; self.title = title; self.streamIndex = streamIndex; self.trackId = trackId
        self.badges = badges; self.groups = groups
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); kind = c.lenient(.kind, "data"); title = c.lenient(.title, "")
        streamIndex = c.lenient(.streamIndex, nil); trackId = c.lenient(.trackId, nil)
        badges = c.lenient(.badges, []); groups = c.lenient(.groups, [])
    }
    enum Keys: String, CodingKey { case id, kind, title, streamIndex, trackId, badges, groups }

    /// The picture in the sidebar and the section heading.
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

struct PropNotice: Codable, Equatable, Identifiable {
    var id: String
    var severity: String
    var text: String
    var about: String?
    var sources: [String]
    init(id: String, severity: String, text: String, about: String? = nil, sources: [String] = []) {
        self.id = id; self.severity = severity; self.text = text; self.about = about; self.sources = sources
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); severity = c.lenient(.severity, "info"); text = c.lenient(.text, "")
        about = c.lenient(.about, nil); sources = c.lenient(.sources, [])
    }
    enum Keys: String, CodingKey { case id, severity, text, about, sources }

    /// The word shown beside the text, so that meaning never rests on colour (D-190).
    var word: String { severity == "problem" ? "Problem" : severity == "worth knowing" ? "Worth knowing" : "Information" }
    var symbol: String { severity == "problem" ? "xmark.octagon" : severity == "worth knowing" ? "exclamationmark.triangle" : "info.circle" }
}

struct PropSource: Codable, Equatable, Identifiable {
    var id: String
    var name: String
    var version: String
    var state: String
    var seconds: Double?
    var message: String
    init(id: String, name: String, version: String = "", state: String, seconds: Double? = nil, message: String = "") {
        self.id = id; self.name = name; self.version = version; self.state = state; self.seconds = seconds; self.message = message
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        id = c.lenient(.id, ""); name = c.lenient(.name, ""); version = c.lenient(.version, "")
        state = c.lenient(.state, "notRun"); seconds = c.lenient(.seconds, nil); message = c.lenient(.message, "")
    }
    enum Keys: String, CodingKey { case id, name, version, state, seconds, message }

    /// "done", "failed", "timed out", "not installed", "not run" or "still running".
    var stateWords: String {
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

struct PropSummary: Codable, Equatable {
    var line: String
    var badges: [PropBadge]
    init(line: String = "", badges: [PropBadge] = []) { self.line = line; self.badges = badges }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        line = c.lenient(.line, ""); badges = c.lenient(.badges, [])
    }
    enum Keys: String, CodingKey { case line, badges }
}

/// One whole-file measurement document from media_analysis.py (a `MEEDYA_ANALYSIS_FACTS=` line).
struct PropScanDocument: Codable, Equatable {
    struct Section: Codable, Equatable {
        var streamIndex: PropJSON
        var group: String
        var facts: [PropFact]
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            streamIndex = c.lenient(.streamIndex, PropJSON.null); group = c.lenient(.group, "Measured across the whole file")
            facts = c.lenient(.facts, [])
        }
        enum Keys: String, CodingKey { case streamIndex, group, facts }
        var target: Int? { if case .number(let value) = streamIndex { return Int(value) }; return nil }
        var isFile: Bool { streamIndex.text == "file" }
    }
    var stage: String
    var sections: [Section]
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        stage = c.lenient(.stage, ""); sections = c.lenient(.sections, [])
    }
    enum Keys: String, CodingKey { case stage, sections }
}

/// The whole model of one file.
struct PropertiesModel: Codable, Equatable {
    var schema: Int
    var revision: Int
    var file: [String: PropJSON]
    var readAt: String?
    var cached: Bool?
    var sources: [PropSource]
    var summary: PropSummary
    var notices: [PropNotice]
    var sections: [PropSection]
    var raw: [String: PropJSON]

    /// The newest schema this build understands.
    static let knownSchema = 1
    /// More than this many facts are not shown; the rest stay in the raw views (the worker applies the same bound).
    static let factLimit = 50_000

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        schema = c.lenient(.schema, 1); revision = c.lenient(.revision, 1); file = c.lenient(.file, [:]); readAt = c.lenient(.readAt, nil)
        cached = c.lenient(.cached, nil); sources = c.lenient(.sources, []); summary = c.lenient(.summary, PropSummary())
        notices = c.lenient(.notices, []); sections = c.lenient(.sections, []); raw = c.lenient(.raw, [:])
    }
    enum Keys: String, CodingKey { case schema, revision, file, readAt, cached, sources, summary, notices, sections, raw }

    static func decode(_ data: Data) throws -> PropertiesModel {
        let model = try JSONDecoder().decode(PropertiesModel.self, from: data)
        guard model.schema <= knownSchema else {
            throw CocoaError(.coderReadCorrupt, userInfo: [NSLocalizedDescriptionKey:
                "This file's properties are in a newer form (schema \(model.schema)) than this app understands."])
        }
        return model
    }

    static let sourceNames = ["ours": "our checks", "mediainfo": "MediaInfo", "ffprobe": "FFprobe", "scan": "our scan"]

    static func names(of sources: [String]) -> String {
        let words = sources.map { sourceNames[$0] ?? $0 }
        switch words.count {
        case 0: return ""
        case 1: return words[0]
        case 2: return "\(words[0]) and \(words[1])"
        default: return words.dropLast().joined(separator: ", ") + " and " + words[words.count - 1]
        }
    }

    var fileName: String { file["name"]?.text ?? "" }

    func text(_ key: String) -> String? { file[key]?.text }

    // MARK: Whole-file measurements

    /// The measurements put into each track's own section (or the file's), as groups named "Measured across the whole
    /// file", "Loudness and peaks" or "Picture check". A stage measured again replaces its earlier groups.
    func applying(scan documents: [PropScanDocument]) -> PropertiesModel {
        var model = self
        let measured: Set<String> = ["Measured across the whole file", "Loudness and peaks", "Picture check", "Dolby settings over time"]
        for index in model.sections.indices {
            model.sections[index].groups.removeAll { measured.contains($0.title) && $0.facts.allSatisfy { $0.sources == ["scan"] } && !$0.facts.isEmpty }
        }
        model.notices.removeAll { $0.id.hasPrefix("scan-") }
        var added = 0
        for document in documents {
            for part in document.sections where !part.facts.isEmpty {
                guard let position = model.sections.firstIndex(where: { section in
                    part.isFile ? section.id == "file" : (part.target != nil && section.streamIndex == part.target)
                }) else { continue }
                var facts = part.facts
                for number in facts.indices { facts[number].sources = ["scan"]; facts[number].chosen = "scan" }
                if let at = model.sections[position].groups.firstIndex(where: { $0.title == part.group && $0.facts.first?.sources == ["scan"] }) {
                    model.sections[position].groups[at].facts += facts
                } else {
                    let slug = part.group.lowercased().split { !$0.isLetter && !$0.isNumber }.joined(separator: "-")
                    model.sections[position].groups.append(PropGroup(id: slug, title: part.group, level: "standard", facts: facts))
                }
                added += facts.count
            }
            model.notices += Self.checks(in: document, sections: model.sections, numbering: &added)
        }
        return model
    }

    /// Cross-checks between what a file says and what the scan measured, as plain notices.
    static func checks(in document: PropScanDocument, sections: [PropSection], numbering: inout Int) -> [PropNotice] {
        var found: [PropNotice] = []
        func add(_ severity: String, _ text: String, _ about: String?) {
            numbering += 1
            found.append(PropNotice(id: "scan-\(numbering)", severity: severity, text: text, about: about, sources: ["scan"]))
        }
        for part in document.sections {
            let about = part.isFile ? "file" : part.target.map { "stream:\($0)" }
            let stated = sections.first { $0.id == about }?.groups.flatMap(\.facts) ?? []
            for fact in part.facts {
                guard let value = fact.number else { continue }
                switch fact.id {
                case "scan.frame_rate_variable" where value == 1:
                    if stated.first(where: { $0.id == "video.frame_rate_mode" })?.value.lowercased().hasPrefix("constant") == true {
                        add("worth knowing", "The frame rate is stated as constant but the measured frame spacing varies.", about)
                    }
                case "scan.timing_gaps" where value > 0:
                    add("worth knowing", "Timing gaps were found (\(fact.value)).", about)
                case "scan.keyframe_spacing_max" where value > 10:
                    add("info", String(format: "The longest gap between keyframes is %.1f s, so seeking can be slow.", value), about)
                case "loudness.true_peak" where value >= 0:
                    add("worth knowing", String(format: "The true peak is %.1f dBFS, at or above 0, so the sound may clip.", value), about)
                case "scan.duration":
                    if let file = sections.first(where: { $0.id == "file" })?.groups.flatMap(\.facts).first(where: { $0.id == "file.duration" }),
                       let seconds = Self.seconds(fromClock: file.value), abs(seconds - value) > 1 {
                        add("worth knowing", String(format: "The stated duration and the measured duration differ by %.1f s.", abs(seconds - value)), about)
                    }
                default: break
                }
            }
        }
        return found
    }

    /// Seconds from "0:00:12.021".
    static func seconds(fromClock text: String) -> Double? {
        let parts = text.split(separator: ":").map(String.init)
        guard parts.count == 3, let h = Double(parts[0]), let m = Double(parts[1]), let s = Double(parts[2]) else { return nil }
        return h * 3600 + m * 60 + s
    }

    // MARK: Levels, search and filters

    /// What is shown: the facts at or below the level, those that match the search, and the Show choice. Groups and sections
    /// with nothing left are dropped. Chapter tables and notices follow the level too.
    func visible(level: PropertiesLevel, search: String = "", show: PropertiesShow = .all) -> [PropSection] {
        let needle = Self.fold(search.trimmingCharacters(in: .whitespacesAndNewlines))
        var result: [PropSection] = []
        for section in sections {
            var kept: [PropGroup] = []
            for group in section.groups {
                var copy = group
                copy.facts = group.facts.filter { fact in
                    PropertiesLevel.rank(of: fact.level) <= level.rank
                        && (show != .differences || fact.differs != nil)
                        && (needle.isEmpty || Self.matches(fact, needle))
                }
                let tableShown = copy.rows != nil && PropertiesLevel.rank(of: group.level) <= level.rank
                    && show != .differences && (needle.isEmpty || Self.matches(group, needle) || Self.matches(section, needle))
                if !tableShown { copy.rows = nil }
                if !copy.facts.isEmpty || tableShown { kept.append(copy) }
            }
            if show == .notices { continue }
            if !kept.isEmpty { var copy = section; copy.groups = kept; result.append(copy) }
        }
        return result
    }

    /// The number of facts that match, for "12 matches".
    func matchCount(level: PropertiesLevel, search: String, show: PropertiesShow = .all) -> Int {
        visible(level: level, search: search, show: show).reduce(0) { total, section in
            total + section.groups.reduce(0) { $0 + $1.facts.count + ($1.rows?.count ?? 0) }
        }
    }

    /// The count of facts on which sources differ.
    var differenceCount: Int { sections.reduce(0) { $0 + $1.groups.reduce(0) { $0 + $1.facts.filter { $0.differs != nil }.count } } }

    /// Case and accent insensitive text for comparing.
    static func fold(_ text: String) -> String {
        text.folding(options: [.caseInsensitive, .diacriticInsensitive, .widthInsensitive], locale: nil)
    }

    private static func matches(_ fact: PropFact, _ needle: String) -> Bool {
        if fold(fact.label).contains(needle) || fold(fact.value).contains(needle) { return true }
        if let exact = fact.exact, fold(exact).contains(needle) { return true }
        return fact.differs?.values.contains { fold($0.value).contains(needle) } ?? false
    }

    private static func matches(_ group: PropGroup, _ needle: String) -> Bool {
        fold(group.title).contains(needle) || (group.rows ?? []).contains { $0.contains { fold($0).contains(needle) } }
    }

    private static func matches(_ section: PropSection, _ needle: String) -> Bool { fold(section.title).contains(needle) }

    /// Notices that apply at this level of detail: all of them (a notice is never hidden by the level).
    func visibleNotices(show: PropertiesShow = .all) -> [PropNotice] { notices }

    // MARK: Text report

    /// The report as grouped text at this level and filter, with the file, date, app version, tool versions and states,
    /// and the notices at the top (D-194). Labels are aligned within each group, like MediaInfo's own text.
    func reportText(level: PropertiesLevel, search: String = "", show: PropertiesShow = .all, appVersion: String = "",
                    date: String = "") -> String {
        var out: [String] = ["MeedyaMuxer file properties", ""]
        let name = fileName.isEmpty ? "(unnamed)" : fileName
        out.append(Self.row("File", name, width: 14))
        if let path = text("path") { out.append(Self.row("Path", path, width: 14)) }
        if !date.isEmpty { out.append(Self.row("Report made", date, width: 14)) }
        if !appVersion.isEmpty { out.append(Self.row("App", appVersion, width: 14)) }
        out.append(Self.row("Level", level.rawValue, width: 14))
        if show != .all { out.append(Self.row("Showing", show.rawValue, width: 14)) }
        if !search.isEmpty { out.append(Self.row("Search", search, width: 14)) }
        for source in sources {
            let version = source.version.isEmpty ? "" : " \(source.version)"
            out.append(Self.row(source.name, "\(source.stateWords)\(version)" + (source.message.isEmpty ? "" : " - \(source.message)"), width: 14))
        }
        out.append("")
        if !summary.line.isEmpty { out.append(summary.line) }
        if !summary.badges.isEmpty { out.append("Badges: " + summary.badges.map(\.text).joined(separator: ", ")) }
        if !summary.line.isEmpty || !summary.badges.isEmpty { out.append("") }
        if !notices.isEmpty {
            out.append("Notices")
            for notice in notices { out.append("  \(notice.word): \(notice.text)") }
            out.append("")
        }
        if show != .notices {
            for section in visible(level: level, search: search, show: show) {
                out += Self.sectionLines(section, level: level)
                out.append("")
            }
        }
        while out.last == "" { out.removeLast() }
        return out.joined(separator: "\n") + "\n"
    }

    /// The lines of one section: its heading, then each group with aligned labels.
    static func sectionLines(_ section: PropSection, level: PropertiesLevel) -> [String] {
        var out: [String] = [section.title, String(repeating: "=", count: min(max(section.title.count, 4), 100))]
        for group in section.groups {
            out.append(group.title)
            let width = min(group.facts.map { $0.label.count }.max() ?? 0, 40) + 1
            for fact in group.facts {
                var value = fact.value
                if let exact = fact.exact, level == .everything { value += " (\(exact))" }
                out.append(Self.row("  " + fact.label, value, width: width + 2))
                if let differs = fact.differs {
                    let each = differs.values.map { "\(PropertiesModel.sourceNames[$0.source] ?? $0.source): \($0.value)" }.joined(separator: "; ")
                    out.append("      sources differ - \(each). \(differs.note)")
                }
            }
            if let rows = group.rows {
                for row in rows { out.append("  " + row.joined(separator: "  ")) }
                if let more = group.more, more > 0 { out.append("  ... and \(more) more (see the raw views)") }
                if let note = group.note, !note.isEmpty { out.append("  \(note)") }
            }
        }
        return out
    }

    /// One section as text, for Copy Section.
    func sectionText(_ section: PropSection, level: PropertiesLevel) -> String {
        Self.sectionLines(section, level: level).joined(separator: "\n") + "\n"
    }

    private static func row(_ label: String, _ value: String, width: Int) -> String {
        label.padding(toLength: max(width, label.count), withPad: " ", startingAt: 0) + ": " + value
    }

    // MARK: The raw views and the JSON file

    var mediaInfoText: String { raw["mediainfoText"]?.text ?? "" }
    var mediaInfoFullText: String { raw["mediainfoFullText"]?.text ?? "" }

    /// FFprobe's output exactly as it printed it (kept as text by the worker); documents made before that was kept fall back
    /// to the cleaned copy, pretty-printed. Empty when FFprobe gave none.
    var ffprobeText: String {
        if let exact = raw["ffprobeText"]?.text, !exact.isEmpty { return exact }
        return Self.pretty(raw["ffprobeJSON"])
    }

    /// The measurement text blocks the scan printed.
    var scanText: String {
        if case .array(let blocks)? = raw["scanText"] { return blocks.compactMap(\.text).joined(separator: "\n\n") }
        return ""
    }

    static func pretty(_ value: PropJSON?) -> String {
        guard let value, value != .null, let data = try? sortedEncoder.encode(value) else { return "" }
        return String(decoding: data, as: UTF8.self)
    }

    static var sortedEncoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return encoder
    }

    /// The whole model as a JSON file: every source's value, the schema number, and the raw tool outputs (D-194).
    func jsonExport(level: PropertiesLevel? = nil) throws -> Data { try Self.sortedEncoder.encode(self) }

    // MARK: One line for the bottom of the window

    /// "FFprobe 9.1 - done - MediaInfo 26.10 - done - our checks - 3 of 5". `progress` is the worker's own words while it reads.
    func statusLine(progress: String = "") -> String {
        let order = ["ffprobe", "mediainfo", "ours"]
        let parts = order.compactMap { id in sources.first { $0.id == id } }.map { source -> String in
            let version = source.version.isEmpty ? "" : " \(source.version)"
            return "\(source.name)\(version) - \(source.stateWords)"
        }
        var line = parts.joined(separator: " - ")
        if !progress.isEmpty { line += " - \(progress)" }
        return line
    }

    /// The sections shown in the sidebar: every section that has anything at this level.
    func sidebar(level: PropertiesLevel) -> [PropSection] { visible(level: level) }
}
