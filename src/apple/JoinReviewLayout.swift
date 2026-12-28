// What the join review window shows for the track pairing, as plain values: numbered cards, "please check" and "looks right", clips side
// by side or stacked, short menu words (D-562, D-563, plan b110 step A4).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Nothing here draws a window. The worker's pairing (one row for each sound or subtitle track of the joined file, one menu for each clip)
// goes in as `ReviewRow` values and the person's answers as a closure; the groups, the words and the layout rule come out, so
// tests/join_review_layout_check.swift can run every case with no window. JoinReviewWindow.swift (step A5) draws what this decides.
//
// The rules (the owner's answers of 26-27 December 2026, D-562 and D-563):
//   * A row is "Please check" (listed first, open) when a clip supplies a different language or role (commentary, hearing impaired, forced...)
//     from the output track, when the person
//     changed the answer, or when the worker recommends nothing. Every other row is "Looks right" and is folded into one line with Show.
//   * A row the person changed stays in "Please check" until the window closes, so it does not jump away under their pointer.
//   * Folding never removes a question or changes an answer (D-522): the folded rows keep their menus and their real track numbers.
//   * Clips sit side by side when each gets at least 200 points, otherwise one under another.

import Foundation

/// One answer a clip's menu offers for an output track: the worker's number for the clip's track (-1 for none) and its words.
struct ReviewChoice: Equatable {
    /// The worker's track number inside the clip, or -1 for "no track" (silence or an empty track).
    var index: Int
    /// The worker's words: "<track number> · <language code> · <format> · <title> · <roles>", or "Silence" / "Empty track".
    var label: String
    /// The track's roles ("comment", "hearing_impaired", ...), or nil when the worker did not say (then only the language is compared).
    var roles: [String]? = nil
}

/// One clip's menu of one output track.
struct ReviewCell: Equatable {
    /// The choice the worker suggests.
    var suggested: Int
    /// The choices offered.
    var choices: [ReviewChoice]
}

/// One output track of the joined file (one card).
struct ReviewRow: Equatable, Identifiable {
    /// The row number from 0, in the worker's order (sound first, then subtitles).
    var id: Int
    /// "audio" or "subtitle".
    var type: String
    /// The track's place in the joined file, counting the video as track 1.
    var outputNumber: Int
    /// How many tracks the joined file has, counting the video.
    var outputCount: Int
    /// The language as the worker gave it (a code such as "heb"), or empty.
    var languageCode: String
    /// The language in full ("Hebrew") when the worker gave it; otherwise made from the code.
    var languageName: String? = nil
    /// The format of the track the row is modelled on ("Dolby Digital 5.1"), or empty.
    var detail: String
    /// The track's own title, or empty.
    var title = ""
    /// The marks the track carries.
    var isDefault = false
    var isForced = false
    /// The clip (from 0) and the track number (from 1, as a player counts) the row is modelled on.
    var sourceClip: Int
    var sourceTrack: Int
    /// How many subtitles the track holds when the file says so.
    var subtitleCount: Int? = nil
    /// The output track's own roles, or nil when the worker did not say.
    var roles: [String]? = nil
    /// The clips' names, for the VoiceOver words.
    var clipNames: [String]
    /// One menu for each clip.
    var cells: [ReviewCell]
}

/// The rules of the pairing part of the window.
enum JoinReviewLayout {
    /// Each clip needs at least this much width to sit beside the others.
    static let sideBySideMinimum: CGFloat = 200

    /// Whether the clips sit side by side in a card of this width.
    /// - Parameters:
    ///   - clips: how many clips there are.
    ///   - width: the width the clips share.
    static func sideBySide(clips: Int, width: CGFloat) -> Bool { clips >= 1 && width / CGFloat(clips) >= sideBySideMinimum }

    // MARK: Words

    /// "Sound" or "Subtitles".
    static func typeWord(_ type: String) -> String { type == "audio" ? "Sound" : "Subtitles" }

    /// The language in words: the name the worker gave, else English's name for the code ("heb" gives "Hebrew"), else the code, else "unknown".
    static func languageWords(code: String, name: String? = nil) -> String {
        if let name, !name.isEmpty { return name }
        let lower = code.lowercased()
        if lower.isEmpty || lower == "und" { return "unknown language" }
        if let found = Locale(identifier: "en").localizedString(forLanguageCode: lower), found.lowercased() != lower { return found }
        return code
    }

    /// The parts of a worker label ("2 · eng · DTS 5.1 · title · roles").
    private static func parts(_ label: String) -> [String] { label.components(separatedBy: " · ") }

    /// The language code of a choice, or empty (for "Silence" and "Empty track").
    static func code(of choice: ReviewChoice) -> String {
        guard choice.index >= 0 else { return "" }
        let found = parts(choice.label)
        return found.count > 1 ? found[1] : ""
    }

    /// A choice in short words for the closed menu: "Track 2 · English · DTS 5.1". The full words are in the open menu and the tooltip.
    static func shortWords(_ choice: ReviewChoice) -> String {
        guard choice.index >= 0 else { return choice.label }
        var found = parts(choice.label)
        guard found.count > 1, Int(found[0]) != nil else { return choice.label }
        found[0] = "Track " + found[0]
        found[1] = languageWords(code: found[1])
        return found.prefix(3).joined(separator: " · ")
    }

    /// A choice with every word and "(Recommended)" where it is the worker's suggestion, for the open menu, the tooltip and VoiceOver.
    static func fullWords(_ choice: ReviewChoice, recommended: Bool) -> String {
        var found = parts(choice.label)
        if choice.index >= 0, found.count > 1, Int(found[0]) != nil {
            found[0] = "Track " + found[0]
            found[1] = languageWords(code: found[1])
        }
        return found.joined(separator: " · ") + (recommended ? " (Recommended)" : "")
    }

    /// The card's first line: "Output track 4 of 10 · Sound · Hebrew", with default, forced, title and the number of subtitles when known.
    static func heading(_ row: ReviewRow) -> String {
        var line = "Output track \(row.outputNumber) of \(row.outputCount) · \(typeWord(row.type)) · \(languageWords(code: row.languageCode, name: row.languageName))"
        if row.isDefault { line += " · default" }
        if row.isForced { line += " · forced" }
        if !row.title.isEmpty { line += " · “\(row.title)”" }
        if let count = row.subtitleCount { line += " · \(count) \(count == 1 ? "subtitle" : "subtitles")" }
        return line
    }

    /// The card's second line: "From clip 3, track 4 · Dolby Digital 5.1".
    static func source(_ row: ReviewRow) -> String {
        "From clip \(row.sourceClip + 1), track \(row.sourceTrack)" + (row.detail.isEmpty ? "" : " · " + row.detail)
    }

    /// What VoiceOver says for one clip's menu: the output track, then the clip, then what is chosen.
    static func spoken(_ row: ReviewRow, clip: Int, chosen: ReviewChoice?, recommended: Bool) -> String {
        let name = row.clipNames.indices.contains(clip) ? row.clipNames[clip] : "clip \(clip + 1)"
        let language = languageWords(code: row.languageCode, name: row.languageName)
        return "Output track \(row.outputNumber) of \(row.outputCount), \(typeWord(row.type).lowercased()), \(language). Clip \(clip + 1), \(name)"
            + (chosen.map { ". " + fullWords($0, recommended: recommended) } ?? "")
    }

    // MARK: What each clip supplies

    /// The choice a clip has now: the one the person picked, else the worker's suggestion.
    /// - Parameter picked: the choice number the person chose for that clip of that row (nil when they did not).
    static func choice(row: ReviewRow, clip: Int, picked: Int?) -> ReviewChoice? {
        guard row.cells.indices.contains(clip) else { return nil }
        let cell = row.cells[clip]
        let wanted = picked ?? cell.suggested
        return cell.choices.first { $0.index == wanted }
    }

    /// The sentence that asks the person to look at a row, or an empty string when every clip supplies the row's own language.
    /// Said in words that name the clips: "Clips 1 and 2 have no Hebrew sound, so their English sound is used."
    /// - Parameters:
    ///   - row: the output track.
    ///   - picked: the choice number the person picked for a clip (nil when they did not choose).
    static func check(row: ReviewRow, picked: (Int) -> Int?) -> String {
        let wanted = row.languageCode.lowercased()
        let language = languageWords(code: row.languageCode, name: row.languageName)
        let thing = row.type == "audio" ? "sound" : "subtitles"
        // A clip whose own tracks hold none in the row's language (so another track must fill in), and a clip that holds one but is set to something else.
        var lacking: [(clip: Int, supplies: String)] = []
        var differing: [(clip: Int, supplies: String)] = []
        var silent: [Int] = []
        // A clip that supplies the right language for another purpose (commentary, hearing impaired...), grouped by what it supplies (D-573).
        var purposes: [(clip: Int, language: String, roles: [String])] = []
        for clip in row.cells.indices {
            guard let chosen = choice(row: row, clip: clip, picked: picked(clip)) else { continue }
            if chosen.index < 0 {
                // Silence in a sound track is worth a look; an empty subtitle track is the ordinary answer for a clip with no subtitles.
                if row.type == "audio" { silent.append(clip) }
                continue
            }
            let supplied = code(of: chosen).lowercased()
            if wanted.isEmpty || wanted == "und" || supplied == wanted {
                // The same language: still worth a look when the role differs and the worker said both.
                if supplied == wanted, let rowRoles = row.roles, let roles = chosen.roles, Set(roles) != Set(rowRoles) {
                    purposes.append((clip, languageWords(code: code(of: chosen)), roles))
                }
                continue
            }
            let hasOwn = row.cells[clip].choices.contains { $0.index >= 0 && code(of: $0).lowercased() == wanted }
            let name = languageWords(code: code(of: chosen))
            if hasOwn { differing.append((clip, name)) } else { lacking.append((clip, name)) }
        }
        var sentences: [String] = []
        if !lacking.isEmpty {
            let names = clipList(lacking.map(\.clip))
            let substitutes = Set(lacking.map(\.supplies))
            let verb = lacking.count == 1 ? "has" : "have"
            let pronoun = lacking.count == 1 ? "its" : "their"
            sentences.append("\(names) \(verb) no \(language) \(thing), so " + (substitutes.count == 1
                ? "\(pronoun) \(substitutes.first ?? "") \(thing) is used."
                : "other tracks are used."))
        }
        if !differing.isEmpty {
            let names = clipList(differing.map(\.clip))
            sentences.append("\(names) \(differing.count == 1 ? "uses" : "use") a different language here, not \(language).")
        }
        // One sentence for each different purpose, in the order of its first clip.
        var seen: [Set<String>] = []
        for found in purposes {
            let key = Set(found.roles)
            guard !seen.contains(key) else { continue }
            seen.append(key)
            let same = purposes.filter { Set($0.roles) == key }
            let words = found.roles.map { $0.replacingOccurrences(of: "_", with: " ") }.joined(separator: ", ")
            sentences.append("\(clipList(same.map(\.clip))) \(same.count == 1 ? "uses" : "use") \(found.language) \(thing) with a different purpose (\(words.isEmpty ? "none marked" : words)).")
        }
        if !silent.isEmpty {
            let names = clipList(silent)
            sentences.append("\(names) \(silent.count == 1 ? "plays" : "play") silence here.")
        }
        return sentences.joined(separator: " ")
    }

    /// "Clip 1", "Clips 1 and 2" or "Clips 1, 2 and 4" (clips counted from 0 here, from 1 in the words).
    static func clipList(_ clips: [Int]) -> String {
        let numbers = clips.sorted().map { String($0 + 1) }
        switch numbers.count {
        case 0: return ""
        case 1: return "Clip \(numbers[0])"
        default: return "Clips " + numbers.dropLast().joined(separator: ", ") + " and " + numbers[numbers.count - 1]
        }
    }

    /// Notes for a row where a clip has only one track of the type and so supplies it to several output tracks:
    /// "Clip 1 has one sound track, so it is used in all 4 sound tracks."
    /// - Parameters:
    ///   - rows: every row.
    ///   - row: the row asked about.
    ///   - picked: the choice number picked for a clip of a row (nil when not chosen).
    static func sharedNotes(rows: [ReviewRow], row: ReviewRow, picked: (_ row: Int, _ clip: Int) -> Int?) -> [String] {
        let same = rows.filter { $0.type == row.type }
        let thing = row.type == "audio" ? "sound" : "subtitle"
        var notes: [String] = []
        for clip in row.cells.indices {
            // The tracks the clip has of this type.
            let tracks = Set(row.cells[clip].choices.filter { $0.index >= 0 }.map(\.index))
            guard tracks.count == 1, let only = tracks.first else { continue }
            let users = same.filter { other in
                other.cells.indices.contains(clip) && (choice(row: other, clip: clip, picked: picked(other.id, clip))?.index == only)
            }
            guard users.count >= 2, users.contains(where: { $0.id == row.id }) else { continue }
            notes.append("Clip \(clip + 1) has one \(thing) track, so it is used in "
                + (users.count == same.count ? "all \(same.count)" : "\(users.count) of the \(same.count)") + " \(thing) tracks.")
        }
        return notes
    }

    // MARK: Groups

    /// The rows in each group.
    struct Groups: Equatable {
        /// The rows to look at, in order.
        var pleaseCheck: [Int]
        /// The rows that need no decision, in order.
        var looksRight: [Int]
    }

    /// Splits the rows into "Please check" and "Looks right" (D-563).
    /// - Parameters:
    ///   - rows: every row.
    ///   - picked: the choice number picked for a clip of a row (nil when not chosen).
    ///   - recommends: whether the worker recommends an answer for a clip of a row (false when it recommends none).
    ///   - touched: the rows the person changed since the window opened; they stay in "Please check".
    static func groups(rows: [ReviewRow], picked: (_ row: Int, _ clip: Int) -> Int?, recommends: (_ row: Int, _ clip: Int) -> Bool,
                       touched: Set<Int>) -> Groups {
        var look: [Int] = [], right: [Int] = []
        for row in rows {
            let needsLook = touched.contains(row.id)
                || !check(row: row, picked: { picked(row.id, $0) }).isEmpty
                || row.cells.indices.contains { !row.cells[$0].choices.isEmpty && !recommends(row.id, $0) }
            if needsLook { look.append(row.id) } else { right.append(row.id) }
        }
        return Groups(pleaseCheck: look, looksRight: right)
    }

    /// The one line for the folded rows: "Sound: 3 tracks · Subtitles: 5 tracks, from clip 3 only".
    /// - Parameters:
    ///   - rows: the folded rows.
    ///   - picked: the choice number picked for a clip of a row (nil when not chosen).
    static func foldedSummary(rows: [ReviewRow], picked: (_ row: Int, _ clip: Int) -> Int?) -> String {
        var pieces: [String] = []
        for type in ["audio", "subtitle"] {
            let these = rows.filter { $0.type == type }
            guard !these.isEmpty else { continue }
            // The clips that really supply something to these rows (not silence or an empty track).
            var supplying = Set<Int>()
            for row in these {
                for clip in row.cells.indices where (choice(row: row, clip: clip, picked: picked(row.id, clip))?.index ?? -1) >= 0 { supplying.insert(clip) }
            }
            var piece = "\(typeWord(type)): \(these.count) \(these.count == 1 ? "track" : "tracks")"
            if supplying.count == 1, let only = supplying.first, (these.first?.cells.count ?? 0) > 1 { piece += ", from clip \(only + 1) only" }
            pieces.append(piece)
        }
        return pieces.joined(separator: " · ")
    }

    // MARK: The footer

    /// The words beside an agree tick in the footer, with a short count: "I agree 12 details will not be kept".
    /// - Parameters:
    ///   - tick: which tick.
    ///   - count: how many details, drifts or starts it covers.
    static func tickWords(_ tick: JoinReviewTick, count: Int) -> String {
        switch tick {
        case .lostDetails: return "I agree \(count) \(count == 1 ? "detail" : "details") will not be kept"
        case .drift: return "I agree the sound may be this far from its pictures (\(count))"
        case .starts: return "I agree \(count == 1 ? "this clip" : "these \(count) clips") will start earlier, at a keyframe"
        }
    }

    /// The line beside the buttons while Join is off because a tick is missing.
    static func whyJoinIsOff(missingTicks: Int) -> String {
        missingTicks == 1 ? "Tick the box to turn on Join." : "Tick each box to turn on Join."
    }
}
