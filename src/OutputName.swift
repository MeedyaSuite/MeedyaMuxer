// The name of an output file: the rules it must keep, the default patterns and the next free name.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Darwin
import Foundation

/// The same rules as the worker's `output_names.py`; `tests/output_name_cases.json` is one table both are run against.
enum OutputNameRules {
    /// macOS limits: a name on APFS and a whole path, in UTF-8 bytes.
    static let nameBytes = 255
    static let pathBytes = 1024
    private static let fatCharacters = "\\*?\"<>|"
    private static let fatReserved: Set<String> = Set(["CON", "PRN", "AUX", "NUL"]
        + (1...9).flatMap { ["COM\($0)", "LPT\($0)"] })
    /// What can be written beside an output under a name made from it: added to the whole name, or to the stem.
    private static let derivedSuffixes: [String: (file: [String], stem: [String])] = [
        "subtitles": ([".subtitles"], []),
        "data": ([], [" - data.m2ts"]),
        "package": ([".subtitles", ".vsmeta"], [".manifest.json", "-fanart.jpg", "-poster.jpg"]),
    ]

    /// Two names with the same key are the same file on a drive that ignores capitals and Unicode normalisation.
    static func key(_ name: String) -> String {
        name.precomposedStringWithCanonicalMapping.folding(options: .caseInsensitive, locale: nil)
            .precomposedStringWithCanonicalMapping
    }

    /// The name without its extension, and the extension with its dot. A dot that begins a name starts no extension.
    static func split(_ name: String) -> (stem: String, suffix: String) {
        let scalars = name.unicodeScalars
        guard let dot = scalars.lastIndex(of: "."), scalars[..<dot].contains(where: { $0 != "." }) else {
            return (name, "")
        }
        return (String(scalars[..<dot]), String(scalars[dot...]))
    }

    static func derivedNames(_ name: String, derived: [String]) -> [String] {
        let stem = split(name).stem
        return [name] + derived.flatMap { kind -> [String] in
            guard let suffixes = derivedSuffixes[kind] else { return [] }
            return suffixes.file.map { name + $0 } + suffixes.stem.map { stem + $0 }
        }
    }

    /// Errors and warnings for a whole file name, extension included, to be written in `folder`.
    static func problems(_ name: String, folder: String = "/", derived: [String] = [],
                         fat: Bool = false) -> (errors: [String], warnings: [String]) {
        var errors: [String] = []
        var warnings: [String] = []
        let (stem, _) = split(name)
        let scalars = name.unicodeScalars
        if stem.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name == "." || name == ".." {
            errors.append("Type a file name.")
        }
        if scalars.contains(where: { $0 == "/" || $0 == ":" || $0.value == 0 }) {
            errors.append("A file name cannot contain \"/\", \":\" or a null character.")
        }
        if scalars.contains(where: { $0.value > 0 && $0.value < 32 || $0.value == 127 }) {
            errors.append("A file name cannot contain control characters such as a tab or a line break.")
        }
        let longest = derivedNames(name, derived: derived).max { $0.utf8.count < $1.utf8.count } ?? name
        if longest.utf8.count > nameBytes {
            let more = longest == name ? ""
                : " (counting the file saved beside it, \"…\(longest.dropFirst(stem.count))\")"
            errors.append("The name is too long: \(longest.utf8.count) bytes\(more), and a file name holds at most "
                          + "\(nameBytes). Shorten it.")
        } else if (folder as NSString).appendingPathComponent(longest).utf8.count > pathBytes {
            errors.append("The folder and name together are longer than \(pathBytes) bytes. Shorten the name or "
                          + "choose a folder higher up.")
        }
        if fat {
            let found = Set(name.filter { fatCharacters.contains($0) }).map(String.init).sorted()
            if !found.isEmpty {
                errors.append("This drive (FAT or exFAT) cannot keep \(found.joined(separator: " ")) in a file name.")
            }
            if name.hasSuffix(".") || name.hasSuffix(" ") || stem.hasSuffix(".") || stem.hasSuffix(" ") {
                errors.append("This drive (FAT or exFAT) cannot keep a name that ends in a dot or a space.")
            }
            let first = String(name.prefix { $0 != "." })
            if fatReserved.contains(first.trimmingCharacters(in: CharacterSet(charactersIn: " ")).uppercased()) {
                errors.append("\"\(first)\" is a reserved name on this drive (FAT or exFAT).")
            }
        }
        if name.hasPrefix("."), errors.isEmpty { warnings.append("A name that starts with a dot is hidden in Finder.") }
        return (errors, warnings)
    }

    /// Whether the drive holding `folder` is FAT or exFAT.
    static func isFAT(_ folder: String) -> Bool {
        var found = statfs()
        guard statfs(folder, &found) == 0 else { return false }
        let type = withUnsafeBytes(of: &found.f_fstypename) { bytes in
            String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        }
        return type == "msdos" || type == "exfat"
    }
}

/// What a job writes, for the pattern of its default name (Settings, Output names).
enum OutputWorkflow: String, CaseIterable, Identifiable {
    case join, remux, convert, audio, trim
    var id: String { rawValue }

    var title: String {
        switch self {
        case .join: return "Joined clips"
        case .remux: return "Remux or copy in the same format"
        case .convert: return "Change of format"
        case .audio: return "Audio export in another format"
        case .trim: return "Trimmed remux (a section cut out)"
        }
    }

    var defaultPattern: String {
        switch self {
        case .join: return "{name}_joined"
        case .remux: return "{name}_remux"
        case .trim: return "{name}_trimmed"
        case .convert, .audio: return "{name}"
        }
    }

    var settingsKey: String { "outputName." + rawValue }

    /// Why a typed pattern cannot be used, or nil.
    static func patternProblem(_ pattern: String) -> String? {
        guard pattern.contains("{name}") else { return "Keep {name} in the pattern: it stands for the source's name." }
        return OutputNameRules.problems(pattern.replacingOccurrences(of: "{name}", with: "a") + ".mkv").errors.first
    }

    /// The pattern in use. One that cannot be used is replaced by the safe default.
    func pattern(in store: SettingsStore) -> String {
        guard let saved = store.object(forKey: settingsKey) as? String, Self.patternProblem(saved) == nil else {
            return defaultPattern
        }
        return saved
    }
}

/// The name a job will be given, and what stands in its way.
struct OutputNamePlan: Equatable {
    /// The whole file name, extension included.
    var name: String
    var errors: [String] = []
    var warnings: [String] = []
    /// Said where a default name was taken or too long, so another is used.
    var note: String?
    /// For a typed name that is taken: the next free name, without its extension.
    var suggestion: String?
    var canUse: Bool { errors.isEmpty }
}

enum OutputNamer {
    /// What the person typed, without space at the ends and without the extension the format adds anyway.
    static func typedStem(_ text: String, extension ext: String) -> String {
        var stem = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let suffix = "." + ext.lowercased()
        if stem.count > suffix.count, stem.lowercased().hasSuffix(suffix) { stem.removeLast(suffix.count) }
        return stem
    }

    /// `stem`, or `stem 2`, `stem 3` and so on: the first that is not taken.
    static let attempts = 10_000

    /// Nil when every number up to the limit is taken: a taken name is never given back as if it were free.
    static func nextFree(_ stem: String, extension ext: String, taken: (String) -> Bool) -> String? {
        if !taken("\(stem).\(ext)") { return stem }
        for number in 2...attempts where !taken("\(stem) \(number).\(ext)") { return "\(stem) \(number)" }
        return nil
    }

    /// A default name made from a pattern. A source name too long for it is shortened, and a taken name is numbered.
    static func defaultPlan(pattern: String, source: String, extension ext: String, folder: String,
                            derived: [String] = [], fat: Bool = false, taken: (String) -> Bool) -> OutputNamePlan {
        var part = source
        var note: String?
        func stem(_ part: String) -> String { pattern.replacingOccurrences(of: "{name}", with: part) }
        // Room for " 9999" is kept, so that a numbered name still fits.
        func tooLong(_ part: String) -> Bool {
            OutputNameRules.problems("\(stem(part)) 9999.\(ext)", folder: folder, derived: derived).errors
                .contains { $0.contains("bytes") }
        }
        while part.count > 1, tooLong(part) {
            part.removeLast()
            note = "The source's name is too long for this pattern, so it is shortened."
        }
        let wanted = stem(part)
        guard let free = nextFree(wanted, extension: ext, taken: taken) else {
            return OutputNamePlan(name: "\(wanted).\(ext)", errors: ["Every numbered name from \(wanted) 2 to \(wanted) \(OutputNamer.attempts) is already taken. Choose another name."])
        }
        if free != wanted { note = "\(wanted).\(ext) is already taken, so \(free).\(ext) will be used." }
        let name = "\(free).\(ext)"
        let found = OutputNameRules.problems(name, folder: folder, derived: derived, fat: fat)
        return OutputNamePlan(name: name, errors: found.errors, warnings: found.warnings, note: note)
    }

    /// A name the person typed. It is never changed for them: a taken name is an error, with the next free one offered.
    static func typedPlan(_ text: String, extension ext: String, folder: String, derived: [String] = [],
                          fat: Bool = false, taken: (String) -> Bool) -> OutputNamePlan {
        let stem = typedStem(text, extension: ext)
        let name = "\(stem).\(ext)"
        let found = OutputNameRules.problems(stem.isEmpty ? "" : name, folder: folder, derived: derived, fat: fat)
        var plan = OutputNamePlan(name: name, errors: found.errors, warnings: found.warnings)
        if plan.errors.isEmpty, taken(name) {
            plan.errors = ["\(name) is already taken. Nothing is ever replaced."]
            plan.suggestion = nextFree(stem, extension: ext, taken: taken)
        }
        return plan
    }

    /// Whether `name` is taken in `folder`, on the drive or by a queued job, ignoring capitals and normalisation.
    /// `listing` reads the whole folder, for a drive that tells capitals apart; without it the drive itself is asked.
    static func taken(in folder: URL, reserved: Set<String>, listing: Bool) -> (String) -> Bool {
        let folderKey = folder.resolvingSymlinksInPath().standardizedFileURL.path
        let present = listing
            ? Set((try? FileManager.default.contentsOfDirectory(atPath: folder.path))?.map(OutputNameRules.key) ?? [])
            : []
        return { name in
            let key = OutputNameRules.key(name)
            return reserved.contains(folderKey + "/" + key) || present.contains(key)
                || FileManager.default.fileExists(atPath: folder.appendingPathComponent(name).path)
        }
    }

    static func reservationKey(folder: URL, name: String) -> String {
        folder.resolvingSymlinksInPath().standardizedFileURL.path + "/" + OutputNameRules.key(name)
    }
}
