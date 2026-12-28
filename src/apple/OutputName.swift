// The name of an output file: the rules it must keep, the default patterns and the next free name.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: every job (join, remux, format change, audio export, trimmed remux) asks this file for the name
// of the file it will write. OutputNameRules holds the rules a name must keep on macOS and on FAT or exFAT drives
// (length in bytes, forbidden characters, reserved names); OutputWorkflow holds the per-job default pattern that the
// Settings, Output names pane edits; OutputNamer turns a pattern or a typed name into an OutputNamePlan (the name,
// errors, warnings, a note and the next free name). The worker has the same rules in output_names.py, and
// tests/output_name_cases.json is the one table that both implementations are tested against. A name is never
// replaced silently: a taken name is numbered (default names) or reported as an error (typed names).

// Darwin is the C library layer of macOS; it supplies statfs(), used by isFAT() to read a drive's file-system type.
import Darwin
// Foundation supplies NSString bridging, CharacterSet, FileManager and URL.
import Foundation

/// The same rules as the worker's `output_names.py`; `tests/output_name_cases.json` is one table both are run against.
enum OutputNameRules {
    /// macOS limits: a name on APFS and a whole path, in UTF-8 bytes.
    /// The longest file name APFS accepts, counted in UTF-8 bytes (not characters): an accented letter or emoji takes 2 to 4 bytes.
    static let nameBytes = 255
    /// The longest whole path macOS accepts (PATH_MAX), in UTF-8 bytes; checked together with the folder.
    static let pathBytes = 1024
    // Characters FAT and exFAT drives refuse in a name (the slash and colon are refused everywhere and checked separately). The backslash is doubled because this is a Swift string.
    private static let fatCharacters = "\\*?\"<>|"
    // Device names Windows reserves, which FAT and exFAT volumes also refuse as the first part of a name: CON, PRN, AUX, NUL, COM1-9 and LPT1-9. flatMap builds COM1...COM9 and LPT1...LPT9.
    private static let fatReserved: Set<String> = Set(["CON", "PRN", "AUX", "NUL"]
        + (1...9).flatMap { ["COM\($0)", "LPT\($0)"] })
    /// What can be written beside an output under a name made from it: added to the whole name, or to the stem.
    // For each kind of extra file saved beside an output, what its name adds: `file` suffixes go after the WHOLE name (name.mkv.vsmeta), `stem` suffixes after the name without its extension (name - data.m2ts). The longest of these decides whether the name can fit (see problems).
    private static let derivedSuffixes: [String: (file: [String], stem: [String])] = [
        // Original subtitle files beside the video (D-554): the longest ordinary name is a language with a region, a second track, the crop-adjusted marker and the ending. The plain library files (poster.jpg, manifest.json) no longer take the video's name (D-553).
        "subtitles": ([], [".pt-BR.2.crop-adjusted.sup"]),
        "data": ([], [" - data.m2ts"]),
        "package": ([".vsmeta"], [".nfo", ".pt-BR.2.crop-adjusted.sup"]),
    ]

    /// Two names with the same key are the same file on a drive that ignores capitals and Unicode normalisation.
    /// Builds a comparison key: Unicode canonical composition (so e plus a combining accent equals the single accented letter) and case folding, composed again after folding because folding can decompose characters. Used by taken(in:) to treat names that a case- and normalisation-insensitive drive would merge as the same file.
    /// - Parameter name: a file name.
    /// - Returns: the key; two names with equal keys would collide on such a drive.
    static func key(_ name: String) -> String {
        name.precomposedStringWithCanonicalMapping.folding(options: .caseInsensitive, locale: nil)
            .precomposedStringWithCanonicalMapping
    }

    /// The name without its extension, and the extension with its dot. A dot that begins a name starts no extension.
    /// Splits at the LAST dot. The guard returns (name, "") when there is no dot, or when everything before the dot is only dots (a name like ".hidden" has no extension). Works on Unicode scalars so the split point is exact for any text.
    /// - Returns: (stem, suffix), where suffix keeps its dot.
    static func split(_ name: String) -> (stem: String, suffix: String) {
        // The name as Unicode scalars, to test single characters by value.
        let scalars = name.unicodeScalars
        guard let dot = scalars.lastIndex(of: "."), scalars[..<dot].contains(where: { $0 != "." }) else {
            // No extension: the whole name is the stem.
            return (name, "")
        }
        // The stem is everything before the last dot; the suffix is the dot and what follows.
        return (String(scalars[..<dot]), String(scalars[dot...]))
    }

    /// The name plus the names of the extra files saved beside it for each kind in `derived` (see derivedSuffixes), so the longest can be checked against the length limits.
    /// - Parameter name: the whole file name; `derived`: kinds such as "subtitles", "data" or "package" (an unknown kind adds nothing).
    /// - Returns: the name first, then each derived name.
    static func derivedNames(_ name: String, derived: [String]) -> [String] {
        // The name without its extension, for the suffixes that attach to the stem.
        let stem = split(name).stem
        // For each kind, look up its suffixes (an unknown kind gives an empty list) and build the names: file suffixes after the whole name, stem suffixes after the stem.
        return [name] + derived.flatMap { kind -> [String] in
            // Look up the suffixes for this kind; an unknown kind gives no extra names.
            guard let suffixes = derivedSuffixes[kind] else { return [] }
            // The whole-name suffixes appended to the name, then the stem suffixes appended to the stem.
            return suffixes.file.map { name + $0 } + suffixes.stem.map { stem + $0 }
        }
    }

    /// Errors and warnings for a whole file name, extension included, to be written in `folder`.
    /// - Parameter name: the whole name including extension; `folder`: where it will be written (counted in the path length); `derived`: kinds of extra files saved beside it; `fat`: true on a FAT or exFAT drive, which adds stricter rules.
    /// - Returns: `errors` (the name cannot be used and the person must change it) and `warnings` (usable, but worth saying).
    static func problems(_ name: String, folder: String = "/", derived: [String] = [],
                         fat: Bool = false) -> (errors: [String], warnings: [String]) {
        // Messages that stop the name being used.
        var errors: [String] = []
        // Messages that only inform.
        var warnings: [String] = []
        // The part before the extension; the extension itself is not needed here.
        let (stem, _) = split(name)
        // The whole name as Unicode scalars.
        let scalars = name.unicodeScalars
        // An empty or blank stem, or the special names . and .., is no usable name.
        if stem.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || name == "." || name == ".." {
            // No usable name.
            errors.append("Type a file name.")
        }
        // A slash would make a path, a colon is shown as a slash by Finder, and NUL ends a C string: refused on every drive.
        if scalars.contains(where: { $0 == "/" || $0 == ":" || $0.value == 0 }) {
            // Slash, colon or NUL.
            errors.append("A file name cannot contain \"/\", \":\" or a null character.")
        }
        // Control characters 1-31 and 127 (DEL) are refused: they are invisible and break scripts and listings.
        if scalars.contains(where: { $0.value > 0 && $0.value < 32 || $0.value == 127 }) {
            // Control characters.
            errors.append("A file name cannot contain control characters such as a tab or a line break.")
        }
        // The longest of the name and its derived names, by UTF-8 bytes: if that one fits, they all do.
        let longest = derivedNames(name, derived: derived).max { $0.utf8.count < $1.utf8.count } ?? name
        // Too long for one name: say how long, and when the culprit is a file saved beside it, show that file's extra ending.
        if longest.utf8.count > nameBytes {
            // Empty when the name itself is the longest.
            let more = longest == name ? ""
                : " (counting the file saved beside it, \"…\(longest.dropFirst(stem.count))\")"
            // Report the length in bytes (and the extra file when it is the longest), then the limit.
            errors.append("The name is too long: \(longest.utf8.count) bytes\(more), and a file name holds at most "
                          + "\(nameBytes). Shorten it.")
        // Otherwise check the whole path: the folder plus the longest name against the path limit (appendingPathComponent adds the slash).
        } else if (folder as NSString).appendingPathComponent(longest).utf8.count > pathBytes {
            // Report that the path as a whole is too long.
            errors.append("The folder and name together are longer than \(pathBytes) bytes. Shorten the name or "
                          + "choose a folder higher up.")
        }
        // Extra rules for FAT and exFAT drives (memory sticks, some cards and cameras).
        if fat {
            // The forbidden characters this name contains, each once and in a stable order, for the message.
            let found = Set(name.filter { fatCharacters.contains($0) }).map(String.init).sorted()
            // Some forbidden character was found.
            if !found.isEmpty {
                // List the characters found.
                errors.append("This drive (FAT or exFAT) cannot keep \(found.joined(separator: " ")) in a file name.")
            }
            // FAT drops a trailing dot or space; checking the stem too catches a name like "name .mkv".
            if name.hasSuffix(".") || name.hasSuffix(" ") || stem.hasSuffix(".") || stem.hasSuffix(" ") {
                // A trailing dot or space is not kept on these drives.
                errors.append("This drive (FAT or exFAT) cannot keep a name that ends in a dot or a space.")
            }
            // The part before the first dot: Windows treats CON.mkv as the device CON.
            let first = String(name.prefix { $0 != "." })
            // Compare in capitals after removing spaces, because the match ignores case and surrounding spaces.
            if fatReserved.contains(first.trimmingCharacters(in: CharacterSet(charactersIn: " ")).uppercased()) {
                // Reserved device name.
                errors.append("\"\(first)\" is a reserved name on this drive (FAT or exFAT).")
            }
        }
        // A leading dot is allowed but hides the file in Finder; warn only when nothing worse was found.
        if name.hasPrefix("."), errors.isEmpty { warnings.append("A name that starts with a dot is hidden in Finder.") }
        // The errors and warnings found.
        return (errors, warnings)
    }

    /// Whether the drive holding `folder` is FAT or exFAT.
    /// - Returns: true when statfs() reports file system type "msdos" (FAT) or "exfat"; false on any other type and also when statfs fails (the folder may not exist yet), so an unknown drive gets the normal rules.
    static func isFAT(_ folder: String) -> Bool {
        // An empty statfs record (a C struct) for the system call to fill.
        var found = statfs()
        // statfs returns 0 on success; on failure give up with false.
        guard statfs(folder, &found) == 0 else { return false }
        // f_fstypename is a fixed C array of characters; read its bytes, stop at the first 0 (the C string end) and decode as UTF-8.
        let type = withUnsafeBytes(of: &found.f_fstypename) { bytes in
            // Decode the bytes up to the first 0 as UTF-8 text.
            String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        }
        // FAT is reported as "msdos", exFAT as "exfat".
        return type == "msdos" || type == "exfat"
    }
}

/// What a job writes, for the pattern of its default name (Settings, Output names).
enum OutputWorkflow: String, CaseIterable, Identifiable {
    // The job kinds. CaseIterable lets the pane list them; Identifiable lets SwiftUI tell the rows apart by `id`.
    case join, remux, convert, audio, trim
    // The raw text of the case is the stable identity.
    var id: String { rawValue }

    /// The words shown for this kind in the Output names pane.
    var title: String {
        switch self {
        // Pane title for a joined output.
        case .join: return "Joined clips"
        // Pane title for a remux.
        case .remux: return "Remux or copy in the same format"
        // Pane title for a format change.
        case .convert: return "Change of format"
        // Pane title for an audio export.
        case .audio: return "Audio export in another format"
        // Pane title for a trimmed remux.
        case .trim: return "Trimmed remux (a section cut out)"
        }
    }

    /// The pattern used when the person has set none; {name} stands for the source's name. Joined, remuxed and trimmed results are marked so they do not collide with the source; a format change or audio export changes the extension, so it needs no mark.
    var defaultPattern: String {
        switch self {
        // Joined clips get _joined added.
        case .join: return "{name}_joined"
        // Remuxes get _remux added.
        case .remux: return "{name}_remux"
        // Trimmed remuxes get _trimmed added.
        case .trim: return "{name}_trimmed"
        // A format change or audio export keeps the source's name; the extension differs, so nothing is overwritten.
        case .convert, .audio: return "{name}"
        }
    }

    /// The settings (UserDefaults) key under which this kind's pattern is saved, for example "outputName.join".
    var settingsKey: String { "outputName." + rawValue }

    /// Why a typed pattern cannot be used, or nil.
    /// - Parameter pattern: the pattern the person typed.
    /// - Returns: a plain-English reason, or nil when it is usable. It must contain {name}; it is then tried with a short name put in place of {name} plus .mkv, and the first error of the full rules is returned.
    static func patternProblem(_ pattern: String) -> String? {
        // Without {name} every output would get the same name, so refuse.
        guard pattern.contains("{name}") else { return "Keep {name} in the pattern: it stands for the source's name." }
        // Test with a one-letter stand-in name, so only the pattern's own problems are reported.
        return OutputNameRules.problems(pattern.replacingOccurrences(of: "{name}", with: "a") + ".mkv").errors.first
    }

    /// The pattern in use. One that cannot be used is replaced by the safe default.
    /// - Parameter store: the app's settings store.
    /// - Returns: the saved pattern when it is text and passes patternProblem, else defaultPattern, so a bad or hand-edited setting never breaks a job.
    func pattern(in store: SettingsStore) -> String {
        // guard-let takes the saved value only if it is a String and is valid; otherwise the default is used.
        guard let saved = store.object(forKey: settingsKey) as? String, Self.patternProblem(saved) == nil else {
            // The saved value is missing or unusable: use the built-in pattern.
            return defaultPattern
        }
        // The saved pattern is valid.
        return saved
    }
}

/// The name a job will be given, and what stands in its way.
struct OutputNamePlan: Equatable {
    /// The whole file name, extension included.
    var name: String
    /// Reasons the name cannot be used; empty when it can.
    var errors: [String] = []
    /// Things worth knowing that do not stop the job.
    var warnings: [String] = []
    /// Said where a default name was taken or too long, so another is used.
    // A message for the person when the default had to be changed.
    var note: String?
    /// For a typed name that is taken: the next free name, without its extension.
    var suggestion: String?
    /// True when there is no error.
    var canUse: Bool { errors.isEmpty }
}

/// Builds the plan for an output name: a default one from a pattern (defaultPlan) or one the person typed (typedPlan), with the next free name. Pure functions: the test "is this name taken" is passed in as a closure, so tests need no files.
enum OutputNamer {
    /// What the person typed, without space at the ends and without the extension the format adds anyway.
    /// - Parameter text: what is in the name field; `ext`: the extension the format adds (for example "mkv").
    /// - Returns: the text trimmed, with a trailing ".mkv" (any capitals) removed so typing the extension does not double it. The count test keeps a name that is only the extension.
    static func typedStem(_ text: String, extension ext: String) -> String {
        // Remove spaces and line breaks at both ends.
        var stem = text.trimmingCharacters(in: .whitespacesAndNewlines)
        // The extension with its dot, in lower case for the comparison.
        let suffix = "." + ext.lowercased()
        // Drop the extension if the person typed it (compared ignoring capitals).
        if stem.count > suffix.count, stem.lowercased().hasSuffix(suffix) { stem.removeLast(suffix.count) }
        // The cleaned name without extension.
        return stem
    }

    /// `stem`, or `stem 2`, `stem 3` and so on: the first that is not taken.
    // How many numbers nextFree tries before it gives up ("stem 2" up to "stem 10000"), so a full folder cannot loop for ever. 10_000 is Swift's readable way of writing 10000.
    static let attempts = 10_000

    /// Nil when every number up to the limit is taken: a taken name is never given back as if it were free.
    /// - Parameter taken: asks whether a whole file name is already used.
    /// - Returns: stem, or "stem 2", "stem 3" and so on, or nil if every number up to `attempts` is taken.
    static func nextFree(_ stem: String, extension ext: String, taken: (String) -> Bool) -> String? {
        // The plain name is free: use it.
        if !taken("\(stem).\(ext)") { return stem }
        // Try numbered names in order; the where clause skips taken ones and the loop returns the first free one.
        for number in 2...attempts where !taken("\(stem) \(number).\(ext)") { return "\(stem) \(number)" }
        // Every candidate was taken.
        return nil
    }

    /// A default name made from a pattern. A source name too long for it is shortened, and a taken name is numbered.
    /// - Parameter pattern: the saved pattern containing {name}; `source`: the source file's name without extension; `ext`: the output's extension; `folder`: the output folder; `derived`: extra files saved beside it; `fat`: a FAT or exFAT drive; `taken`: the is-it-used test.
    /// - Returns: a plan with the name, any errors or warnings, and a note when the name was shortened or numbered.
    /// `tag` is kept at the end of the source's part, for example ".3D.HSBS" (#451): when the name is too long it is the source's own name that is shortened, never the tag.
    static func defaultPlan(pattern: String, source: String, extension ext: String, folder: String,
                            derived: [String] = [], fat: Bool = false, tag: String = "",
                            taken: (String) -> Bool) -> OutputNamePlan {
        // The source name that is put into {name}; shortened below if the result would be too long.
        var part = source
        // A message for the person when the default had to be changed.
        var note: String?
        /// Local helper: the pattern with {name} replaced by `part`.
        func stem(_ part: String) -> String { pattern.replacingOccurrences(of: "{name}", with: part + tag) }
        // Room for " 9999" is kept, so that a numbered name still fits.
        /// Local helper: does the name, with room for a number suffix, break a length rule? Only errors that mention "bytes" count (the length messages), not other problems.
        func tooLong(_ part: String) -> Bool {
            // Run the length rules on the name with a long number suffix, and take the errors (the length ones are the ones that mention bytes).
            OutputNameRules.problems("\(stem(part)) 9999.\(ext)", folder: folder, derived: derived).errors
                .contains { $0.contains("bytes") }
        }
        // Cut one character at a time from the end of the source name until the result fits, keeping at least one. It removes Swift Characters, so a letter with its accents is never split.
        while part.count > 1, tooLong(part) {
            // Remove the last character.
            part.removeLast()
            // Say so, so the person is told why the name is not simply the pattern.
            note = "The source's name is too long for this pattern, so it is shortened."
        }
        // The name before numbering.
        let wanted = stem(part)
        // Find the first free name; if all are taken, return a plan with an error (nothing is ever overwritten).
        guard let free = nextFree(wanted, extension: ext, taken: taken) else {
            // No free name: return a plan with an error and the name that would have been tried.
            return OutputNamePlan(name: "\(wanted).\(ext)", errors: ["Every numbered name from \(wanted) 2 to \(wanted) \(OutputNamer.attempts) is already taken. Choose another name."])
        }
        // A number was added: tell the person which name will be used.
        if free != wanted { note = "\(wanted).\(ext) is already taken, so \(free).\(ext) will be used." }
        // The whole file name with its extension.
        let name = "\(free).\(ext)"
        // Run the full rules on the final name (including the FAT rules when relevant).
        let found = OutputNameRules.problems(name, folder: folder, derived: derived, fat: fat)
        // Package the result.
        return OutputNamePlan(name: name, errors: found.errors, warnings: found.warnings, note: note)
    }

    /// A name the person typed. It is never changed for them: a taken name is an error, with the next free one offered.
    /// - Returns: a plan whose name is exactly what the person typed plus the extension; when it is taken that becomes an error, with `suggestion` set to the next free stem.
    static func typedPlan(_ text: String, extension ext: String, folder: String, derived: [String] = [],
                          fat: Bool = false, taken: (String) -> Bool) -> OutputNamePlan {
        // The typed text without extra spaces and without a doubled extension.
        let stem = typedStem(text, extension: ext)
        // The whole file name.
        let name = "\(stem).\(ext)"
        // An empty stem is passed as an empty name so the rules say "Type a file name" rather than judging ".mkv".
        let found = OutputNameRules.problems(stem.isEmpty ? "" : name, folder: folder, derived: derived, fat: fat)
        // Start from the rule results.
        var plan = OutputNamePlan(name: name, errors: found.errors, warnings: found.warnings)
        // Check whether the name is used only when it is otherwise valid, so one problem is shown at a time.
        if plan.errors.isEmpty, taken(name) {
            // A typed name is never changed or replaced: say so, and offer the next free one.
            plan.errors = ["\(name) is already taken. Nothing is ever replaced."]
            // Offer the next free name for the person to accept.
            plan.suggestion = nextFree(stem, extension: ext, taken: taken)
        }
        // The finished plan.
        return plan
    }

    /// Whether `name` is taken in `folder`, on the drive or by a queued job, ignoring capitals and normalisation.
    /// `listing` reads the whole folder, for a drive that tells capitals apart; without it the drive itself is asked.
    /// - Parameter folder: where the output will go; `reserved`: keys of names already promised to queued jobs (see reservationKey); `listing`: read the whole folder once, needed on a drive that tells capitals apart so that "A.mkv" is seen as taken by "a.mkv".
    /// - Returns: a closure that answers whether a name is taken.
    static func taken(in folder: URL, reserved: Set<String>, listing: Bool) -> (String) -> Bool {
        // The folder's real path, with links followed and . and .. removed, so two spellings of one folder match.
        let folderKey = folder.resolvingSymlinksInPath().standardizedFileURL.path
        // With `listing`, the case- and normalisation-folded names already in the folder; otherwise empty.
        let present = listing
            ? Set((try? FileManager.default.contentsOfDirectory(atPath: folder.path))?.map(OutputNameRules.key) ?? [])
            // Without listing: no names are preloaded; each is asked of the file system.
            : []
        // The returned test: a name is taken if a queued job reserved it, the listing holds it, or the file exists.
        return { name in
            // The comparison key for this name.
            let key = OutputNameRules.key(name)
            // Taken if a queued job reserved it, or the listing has it (case-folded).
            return reserved.contains(folderKey + "/" + key) || present.contains(key)
                // Or if a file of that name exists in the folder.
                || FileManager.default.fileExists(atPath: folder.appendingPathComponent(name).path)
        }
    }

    /// The key under which a queued job's output is remembered in `reserved`: the folder's real path, a slash and the name's comparison key. It must match what taken(in:) builds.
    static func reservationKey(folder: URL, name: String) -> String {
        // Real folder path plus slash plus the comparison key.
        folder.resolvingSymlinksInPath().standardizedFileURL.path + "/" + OutputNameRules.key(name)
    }
}
