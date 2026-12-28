// The details a copy or join cannot keep: the items, the rules around them and the list a person agrees to.
// Copyright © 2026 MWBM Partners. All rights reserved.

// #217, #218, D-113, design docs/plans/ux-design-217-219.md section 1. The worker (src/engine/loss_items.py) builds the
// items and decides what each one means; this file only reads them, lists them, and sends back exactly the ones the
// person agreed to. The pure rules are in `LossNotice` and are checked by tests/loss_notice_check.swift (built with
// this file by tests/test_loss_notice_p1c.py); the dialog at the end is not run by any test.

// How it fits: the remux helper (src/engine/remux_helper.py) reports, per output format, the details a copy or join would drop
// (chapters, cover art, extra tracks, tags). Those arrive as JSON, are decoded into the LossItem values below, and are
// shown to the person before anything is thrown away. The person's agreement goes back to the worker by item id, so the
// worker, not this file, decides what may be dropped. Callers: the Remuxing list, the join dialog and the
// queue runner, which use LossNotice for words and rules and LossDialog for the windows.
// AppKit supplies NSAlert (the dialog), NSPasteboard (the clipboard) and NSHostingView (SwiftUI inside an AppKit view).
import AppKit
// SwiftUI draws the list of rows inside the dialog (see https://developer.apple.com/documentation/swiftui).
import SwiftUI

/// How serious losing one detail is, in the worker's three words.
///
/// Raw values are the exact words the worker sends in JSON, so decoding by raw value needs no table. CaseIterable gives
/// `allCases` in declaration order, which is also the order from most to least serious (rank and summary rely on it).
enum LossSeverity: String, CaseIterable {
    // The three levels, most serious first: the detail is gone for good, playback or quality changes, or only labels differ.
    case unrecoverable, playback, cosmetic

    /// An unknown word from a newer worker is treated as a playback loss: never as cosmetic, so it is always asked.
    ///
    /// Input: word, the text the worker sent. Output: the matching level. Never fails: an unknown word becomes `.playback`
    /// (the failable `init?(rawValue:)` returns nil and `??` supplies the default). Why: asking too often is safe, hiding a
    /// loss is not.
    /// Look the word up by raw value; fall back to playback so a newer worker's new level is still shown and asked about.
    init(worker word: String) { self = LossSeverity(rawValue: word) ?? .playback }

    /// The words the dialog shows beside the symbol (never a colour alone).
    ///
    /// Plain words shown beside the symbol so meaning never depends on colour alone (accessibility). Computed property: no
    /// stored value, no side effects.
    var word: String {
        // Pick the wording for this level; the switch must cover every case, so adding a level forces a wording to be added.
        switch self {
        // Nothing in the output or the Trash can bring this detail back.
        case .unrecoverable: return "Cannot be recovered"
        // The result plays or looks different from the original.
        case .playback: return "Affects playback or quality"
        // Only a label or similar changes.
        case .cosmetic: return "Cosmetic"
        }
    }

    /// The same words as they read inside a sentence or a count.
    ///
    /// Lower-cases only the first letter, so "Cannot be recovered" reads "cannot be recovered" mid-sentence while later
    /// capitals (none today) would stay. `prefix(1)` is a Substring, so `.lowercased()` gives a String and `dropFirst()` the rest.
    var inSentence: String { word.prefix(1).lowercased() + word.dropFirst() }

    /// The SF Symbols name for this level, shown by `Label` in the list (https://developer.apple.com/design/human-interface-guidelines/sf-symbols).
    /// Each level has a different shape as well as colour, so the three can be told apart without colour.
    var symbol: String {
        // One symbol name per level; exhaustive like `word`.
        switch self {
        // Stop-sign shape: the strongest warning.
        case .unrecoverable: return "exclamationmark.octagon.fill"
        // Triangle: a warning.
        case .playback: return "exclamationmark.triangle.fill"
        // A text-style glyph: label-only change.
        case .cosmetic: return "textformat"
        }
    }

    /// 0 is the most serious.
    // Position in `allCases`; `?? 0` cannot happen for a real case and keeps the property non-optional.
    var rank: Int { LossSeverity.allCases.firstIndex(of: self) ?? 0 }
}

/// One detail that a format would not keep, as the worker words it.
///
/// Codable: encoded to and decoded from JSON by the custom init(from:) and encode(to:) below. Identifiable: SwiftUI's
/// ForEach needs `id`. Equatable: compared by every field. A LossItem is sent to the worker (agreed items) and read from
/// it (offered items); `path` and the computed properties are app-only.
struct LossItem: Codable, Identifiable, Equatable {
    /// The approval key: the only thing the worker matches an agreement on.
    // Stored as itemID in Swift but "id" in JSON (see CodingKeys).
    var itemID: String
    /// The clip's name (joins), or the file the app listed it under.
    // Name shown as the file heading; empty for the single-file case.
    var file = ""
    // Worker word for what the detail belongs to ("file" or a track); default "file".
    var scope = "file"
    // Track number when the detail belongs to one track; nil for a whole-file detail. Optional, so absent in JSON is fine.
    var track: Int? = nil
    // Heading text the rows are grouped under.
    var trackLabel = "Whole file"
    // Worker word for the sort of detail (for example "chapters"); "video-units" and "video-track-count" are special below.
    var kind = "other"
    // Short name of the detail, for example a tag name.
    var detail = ""
    // The detail's value when it has one (a title, a language), shown after the detail.
    var value = ""
    // Plain sentence saying what happens to the detail.
    var effect = ""
    // How serious losing it is; defaults to the cautious middle level.
    var severity = LossSeverity.playback
    // One-line text form used by Copy List and the Run Log; filled in by init when the worker did not send it.
    var text = ""
    /// False for a loss the worker will never accept an agreement to (the video's own setup data). Absent means true.
    var approvable = true

    /// The file's full path, set by the app for a file in the Remuxing list (not sent to or from the worker). Two files
    /// can share a name in different folders, so this, not the name, tells their rows apart.
    // Not in CodingKeys, so never encoded or decoded: set by the app only.
    var path = ""

    /// What groups rows under one file heading: the full path when there is one, otherwise the name.
    // Computed: the full path when known, else the name. Used to group rows and in `id`.
    var groupKey: String { path.isEmpty ? file : path }

    /// The same id can belong to two clips of a join, so the file is part of what tells rows apart.
    // "\u{1F}" is the ASCII Unit Separator, a character no file name or id contains, so joining cannot collide.
    var id: String { groupKey + "\u{1F}" + itemID }

    /// Losses of the video's own messages or setup data stop a job whatever has been agreed.
    // Both `approvable` and the kind must allow it. `contains` on an array literal checks the two video-only kinds.
    var canBeAgreed: Bool { approvable && !["video-units", "video-track-count"].contains(kind) }

    /// Maps Swift names to the worker's JSON keys. `itemID = "id"` renames; the rest use their own name. The decoding and
    /// encoding below use these keys; `path` is deliberately left out.
    enum CodingKeys: String, CodingKey {
        // One case per JSON key, listed on one line.
        case itemID = "id", file, scope, track, trackLabel, kind, detail, value, effect, severity, text, approvable
    }

    /// Memberwise-style initialiser with defaults, used by tests, `legacyItem` and the decoder. A separate init is needed
    /// because declaring init(from:) in the struct body removes the automatic one. `approvable` and `path` keep defaults.
    init(itemID: String, file: String = "", scope: String = "file", track: Int? = nil,
         trackLabel: String = "Whole file", kind: String = "other", detail: String = "", value: String = "",
         effect: String = "", severity: LossSeverity = .playback, text: String = "") {
        // Copy each argument into its stored property (self. is needed because names match).
        self.itemID = itemID
        // Store the file name.
        self.file = file
        // Store the scope.
        self.scope = scope
        // Store the track number.
        self.track = track
        // Store the track heading.
        self.trackLabel = trackLabel
        // Store the kind.
        self.kind = kind
        // Store the detail name.
        self.detail = detail
        // Store the value text.
        self.value = value
        // Store the effect sentence.
        self.effect = effect
        // Store the severity.
        self.severity = severity
        // Store the line text; it may still be empty here.
        self.text = text
        // Build the line text from the other fields when none was given, so every item can be copied or logged.
        if self.text.isEmpty { self.text = LossNotice.textOf(self) }
    }

    /// Reads what is there and gives a safe default for what is not, so a newer worker cannot make a list unreadable.
    ///
    /// Decoder entry point. Throws only if the "id" key is missing or not text, because an item with no id cannot be matched
    /// for agreement. Every other field falls back to a default.
    init(from decoder: Decoder) throws {
        // Open a keyed view of the JSON object.
        let values = try decoder.container(keyedBy: CodingKeys.self)
        /// Local helper: the string for a key, or "" when it is absent, null or the wrong type (`try?` turns any error into nil).
        func string(_ key: CodingKeys) -> String { (try? values.decodeIfPresent(String.self, forKey: key)) ?? "" }
        // The id is required: `try` lets its error escape and fail this item's decoding.
        let named = try values.decode(String.self, forKey: .itemID)
        // Delegate to the main initialiser, replacing empty text with each field's default (scope "file", label "Whole file",
        // kind "other", detail falls back to the id so the row is never blank).
        self.init(itemID: named, file: string(.file), scope: string(.scope).isEmpty ? "file" : string(.scope),
                  // Track is optional: `try?` gives nil when missing or not a number.
                  track: try? values.decodeIfPresent(Int.self, forKey: .track),
                  trackLabel: string(.trackLabel).isEmpty ? "Whole file" : string(.trackLabel),
                  kind: string(.kind).isEmpty ? "other" : string(.kind),
                  detail: string(.detail).isEmpty ? named : string(.detail), value: string(.value),
                  // The severity text goes through `LossSeverity(worker:)`, so unknown words become playback.
                  effect: string(.effect), severity: LossSeverity(worker: string(.severity)), text: string(.text))
        // `approvable` is set after init because the main initialiser does not take it; missing means true (older workers).
        approvable = (try? values.decodeIfPresent(Bool.self, forKey: .approvable)) ?? true
    }

    /// Writes every worker-visible field back as JSON, using the same keys as decoding. Throws whatever the encoder throws.
    /// `path` is not written (app only). Used when sending agreed items to the worker (`jsonObjects`).
    func encode(to encoder: Encoder) throws {
        // Open a keyed container for the JSON object.
        var values = encoder.container(keyedBy: CodingKeys.self)
        // One line per field, written under its JSON key.
        try values.encode(itemID, forKey: .itemID)
        try values.encode(file, forKey: .file)
        try values.encode(scope, forKey: .scope)
        // `encodeIfPresent` leaves the key out when track is nil, matching how the worker sends it.
        try values.encodeIfPresent(track, forKey: .track)
        try values.encode(trackLabel, forKey: .trackLabel)
        try values.encode(kind, forKey: .kind)
        try values.encode(detail, forKey: .detail)
        try values.encode(value, forKey: .value)
        try values.encode(effect, forKey: .effect)
        // The severity goes out as its worker word, not as a Swift enum.
        try values.encode(severity.rawValue, forKey: .severity)
        try values.encode(text, forKey: .text)
        try values.encode(approvable, forKey: .approvable)
    }
}

/// Decodes a field without letting a change in its shape make the whole message unreadable.
///
/// Wrapper used where a field's shape may change between worker versions: decoding never throws, and `value` is nil if
/// the shape was wrong. Generic over any Decodable type.
struct Lenient<Value: Decodable>: Decodable {
    // nil means "present but unreadable", or absent.
    let value: Value?
    /// `try?` swallows the error and stores nil, so one bad field cannot make the whole inspection message fail to decode.
    init(from decoder: Decoder) throws { value = try? Value(from: decoder) }
}

/// What the app reads from an inspection about losses (the same two fields `QueueInspection` holds).
///
/// Just the two loss fields of an inspection message: `lossItems` (new, per format) and `detailLoss` (old, plain names).
/// Both are optional so either worker generation decodes. `QueueInspection` reads the same two keys.
struct LossInspectionFields: Decodable {
    // New style: format name to the list of items, wrapped so a bad shape reads as nil.
    let lossItems: Lenient<[String: [LossItem]]>?
    // Old style: format name to plain detail names.
    let detailLoss: [String: [String]]?
}

/// A group of rows under one heading: a track, or the whole file.
///
/// One heading (a track label or "Whole file") and the rows under it, for the list view.
struct LossGroup: Identifiable {
    // The heading text, also its id (unique within one file).
    let heading: String
    // The rows under that heading.
    let items: [LossItem]
    // SwiftUI identity: the heading.
    var id: String { heading }
}

/// The rows of one file. The heading is nil when the list holds only one file.
///
/// One file's rows, split into groups. Built by `LossNotice.sections`.
struct LossSection: Identifiable {
    /// The key the rows are grouped by (the file's full path when it has one).
    let file: String
    // nil hides the file heading (used when only one file is listed).
    let heading: String?
    // The track groups in order.
    let groups: [LossGroup]
    // SwiftUI identity: the grouping key.
    var id: String { file }
}

/// The rules of the loss notice that need no window.
///
/// A caseless enum used as a namespace of static functions: it cannot be instantiated by mistake. Everything here is pure
/// (no windows, no files) apart from reading UserDefaults in `cosmeticChoice`, so tests/loss_notice_check.swift can run it.
enum LossNotice {
    /// Settings, Remuxing: "When only cosmetic details would be lost".
    // UserDefaults key of the remembered answer (Settings > Remuxing).
    static let choiceKey = "cosmeticLossChoice"
    // Stored value for "always ask": the safe default.
    static let askEveryTime = "ask"
    // Stored value for "carry on and list the details".
    static let continueAndList = "continue"

    /// Reads the remembered choice. Input: a settings store (tests pass an in-memory one). Output: "continue" only if that
    /// exact text is stored, otherwise "ask", so a missing or damaged value never skips the question.
    static func cosmeticChoice(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        // Reads the stored object, tests it for String and for the "continue" value; anything else gives "ask".
        defaults.object(forKey: choiceKey) as? String == continueAndList ? continueAndList : askEveryTime
    }

    // MARK: Reading the worker's fields

    /// The items a format would not keep. An older worker sends only plain names, which become items that are never
    /// cosmetic, so a person is always asked about them, and whose ids are the names it has always been sent.
    ///
    /// Input: the output format name; the new per-format dictionary (or nil if the worker is old); the old name lists.
    /// Output: the items that format would lose. New data wins even when empty, so an empty list means "nothing lost".
    static func items(for format: String, lossItems: [String: [LossItem]]?, detailLoss: [String: [String]]?) -> [LossItem] {
        // New-style data present: use it, with an empty list for a format it does not mention.
        if let sent = lossItems { return sent[format] ?? [] }
        // Old-style names: optional chaining (`?`) then `?? []`, each name turned into an item by `legacyItem`.
        return (detailLoss?[format] ?? []).map(legacyItem)
    }

    /// Input: a plain detail name from an old worker. Output: an item of kind "legacy" with the name as its id (so the
    /// worker still recognises an agreement), playback severity (so it is always asked about) and a stock effect line.
    static func legacyItem(_ name: String) -> LossItem {
        // Build the item; the display name has its first letter capitalised.
        LossItem(itemID: name, kind: "legacy", detail: name.prefix(1).uppercased() + name.dropFirst(),
                 effect: "Not kept.", severity: .playback)
    }

    /// The line the worker prints when a copy stopped for a detail that was not on the agreed list.
    /// The run's token, when the app passed one, must follow the name: MEEDYA_UNAGREED_LOSSES=<token>:<json>. Text
    /// that a file's own tags put into the output cannot know the token, so it cannot pass as the worker's line (R9).
    ///
    /// Input: one line of worker output, and the per-run token if there is one. Output: the items, or nil if the line is not
    /// the worker's stopped-job line. The token makes a line that a file's own tags put into the output unable to pass for the
    /// worker's (review R9). No side effects.
    static func parseUnagreed(_ line: String, token: String? = nil) -> [LossItem]? {
        // The text the line must start with: the marker, then "<token>:" when a token was given (Optional.map).
        let prefix = "MEEDYA_UNAGREED_LOSSES=" + (token.map { $0 + ":" } ?? "")
        // Exit early with nil unless the line starts with the prefix.
        guard line.hasPrefix(prefix),
              // Decode the rest of the line (after the prefix) as a JSON list of items; a decode error makes `try?` nil.
              let found = try? JSONDecoder().decode([LossItem].self, from: Data(line.dropFirst(prefix.count).utf8))
        // Not the worker's line, or malformed JSON: report nil rather than guess.
        else { return nil }
        // A well-formed line.
        return found
    }

    /// The details of the FIRST well-formed stopped-job line among these lines. A later line is ignored, so text that
    /// a file's own tags put into the output cannot replace the worker's list (review of P1-C and P2-B).
    ///
    /// Input: the worker's output lines. Output: the items from the first line that parses, or nil. Only the first counts,
    /// so a later forged line cannot replace the real one.
    static func firstUnagreed(in lines: [String], token: String? = nil) -> [LossItem]? {
        // Walk the lines in order and stop at the first line that parses.
        for line in lines { if let found = parseUnagreed(line, token: token) { return found } }
        // No line parsed.
        return nil
    }

    // MARK: Words

    /// Characters that reverse the direction text reads in. They are never shown.
    ///
    /// Input: one Unicode scalar. Output: true for the invisible characters that flip text direction (Arabic letter mark,
    /// left-to-right and right-to-left marks, embeddings, overrides and isolates). A file's own tag could use them to make a
    /// row read backwards or to hide text, so they are removed before showing it.
    static func isDirectionControl(_ scalar: Unicode.Scalar) -> Bool {
        // Compare the scalar's numeric code with each listed code point or range.
        switch scalar.value {
        // U+061C, U+200E, U+200F, U+202A to U+202E, and U+2066 to U+2069 (a Swift closed range `a...b`).
        case 0x061C, 0x200E, 0x200F, 0x202A...0x202E, 0x2066...0x2069: return true
        // Every other character is shown as it is.
        default: return false
        }
    }

    /// The most a value is shown at in a dialog row. Copy List keeps the whole value.
    ///
    /// Characters shown per value in the dialog; Copy List is not cut (see `displayed`).
    static let shownLimit = 500

    /// Text from a file's own tags or names, made fit to show: direction-changing characters removed and a very long
    /// value cut with an ellipsis.
    ///
    /// Input: text from a file's tags or names, and a limit. Output: the text with direction controls removed and cut to the
    /// limit with "..." added if it was longer. Pure.
    static func displayed(_ text: String, limit: Int = shownLimit) -> String {
        // Work on the Unicode scalars so single code points can be dropped.
        var scalars = String.UnicodeScalarView()
        // Keep only scalars that are not direction controls (`filter` with a closure).
        scalars.append(contentsOf: text.unicodeScalars.filter { !isDirectionControl($0) })
        // Turn the scalars back into a String.
        let clean = String(scalars)
        // `count` counts characters; the cut is made on character boundaries so no character is split.
        return clean.count > limit ? String(clean.prefix(limit)) + "…" : clean
    }

    /// "MOV keeps all of them." or "MOV or MP4 keep all of them." Nil when no format does.
    ///
    /// Input: the names of formats that keep every detail. Output: a sentence for one or several, or nil for none.
    static func keepsAllLine(_ formats: [String]) -> String? {
        // Branch on how many formats there are.
        switch formats.count {
        // None keeps everything: nothing to say.
        case 0: return nil
        // One format: singular verb "keeps".
        case 1: return "\(formats[0]) keeps all of them."
        // Two or more: join with " or " and use the plural verb "keep".
        default: return "\(formats.joined(separator: " or ")) keep all of them."
        }
    }

    /// The sentence a join dialog adds for the formats the worker said keep every detail, or nil when none does.
    ///
    /// Input: the worker's list of formats that keep all details, or nil. Output: the extra sentence for the join dialog
    /// telling the person how to switch, or nil when no format would help.
    static func joinSwitchLine(keepsAll: [String]?) -> String? {
        // Exit with nil when there is no list or no sentence for it.
        guard let formats = keepsAll, let line = keepsAllLine(formats) else { return nil }
        // One format: name it. Several: say "choose it" because the dialog already named them.
        return line + (formats.count == 1 ? " To use it, cancel, choose \(formats[0]) and join again."
                                          // Plural alternative of the ternary above.
                                          : " To use one, cancel, choose it and join again.")
    }

    /// What the dialog says about the original when the job moves it to the Trash or replaces it.
    ///
    /// Input: whether the job replaces the original, and whether the dialog covers several jobs. Output: a sentence that
    /// explains the original goes to the Trash, so the Trash would hold the only copy of the lost details.
    static func trashSentence(replaces: Bool, several: Bool = false) -> String {
        // Mixed jobs: speak generally.
        if several { return " Some of these jobs then move or replace the original, so the Trash would hold the only copy of those details." }
        // Replace case first, move case after the colon.
        return replaces
            // The job replaces the original with the new file.
            ? " This job then replaces the original; the old file goes to the Trash, so the Trash would hold the only copy of these details."
            // The job moves the original to the Trash.
            : " This job then moves the original to the Trash, so the Trash would hold the only copy of these details."
    }

    /// Shown when any item can never be agreed to (the video itself would change).
    static let notAgreeable = "Some of these cannot be agreed to: the video itself would change."

    /// The words of the stopped-job review.
    ///
    /// Input: the file name, format, items, and whether the job moves or replaces the original. Output: the dialog text for a
    /// queued job that stopped after the copy because the check found details that were not on the agreed list.
    /// Nothing was saved and the original is untouched.
    static func reviewMessage(name: String, format: String, items: [LossItem], movesOriginal: Bool, replaces: Bool) -> String {
        // True when the person could agree to every item (key path `\.canBeAgreed` as a function).
        let agreeable = items.allSatisfy(\.canBeAgreed)
        // Start the message with what happened and how serious.
        var message = "\"\(name)\" as \(format) stopped after the copy: the check found \(detailsWord(items.count)) that was "
            // Continue the sentence; the summary line follows.
            + "not shown before. Nothing was saved, and your original file is not changed.\n\n" + summary(items)
        // Everything can be agreed: offer a re-run, and warn about the Trash when the job moves the original.
        if agreeable {
            // Tell the person what Run Again does and what happens to the original.
            if movesOriginal { message += "\nRun Again runs the job again." + trashSentence(replaces: replaces) }
        // Something can never be agreed to: say so.
        } else {
            // Add the standing explanation.
            message += "\n" + notAgreeable
            // Matroska formats can hold everything, so only suggest MKV for other formats.
            if !["MKV", "WEBM"].contains(format.uppercased()) { message += " Choosing MKV for this file may avoid this." }
        }
        // Always say the job left the list and how to try another format.
        message += "\nThe file is no longer in the list. To save it another way, add it again and choose another format."
        // The finished text.
        return message
    }

    /// The line the queue reports when it ends. A job stopped for review is not a finished job.
    ///
    /// Input: jobs in the queue, how many failed, how many stopped for review. Output: the one-line result. A job stopped
    /// for review counts as not finished.
    static func queueResult(count: Int, failures: Int, reviews: Int) -> String {
        // Clamp at zero so odd counts cannot show a negative number.
        let finished = max(0, count - failures - reviews)
        // Nested conditional expression: failures first, then "no job finished", otherwise the count of finished jobs.
        var line = failures > 0 ? "\(failures) of \(count) \(count == 1 ? "job" : "jobs") failed. See the Run Log."
            // Second and third branches of the expression above.
            : finished == 0 && reviews > 0 ? "No job finished." : "Finished \(finished) \(finished == 1 ? "job" : "jobs")."
        // Add how many stopped for review.
        if reviews > 0 { line += " \(reviews) stopped for details to review." }
        // The finished line.
        return line
    }

    /// The heading of one file in the list. The folder is added when another listed file has the same name.
    ///
    /// Input: the file's name and path, the output format, and all listed paths. Output: "name -> FORMAT", with the folder
    /// added "(in folder)" when another listed file has the same name. If two same-named files also share a parent folder
    /// name, the full parent path is used so rows stay distinguishable.
    static func fileHeading(name: String, path: String, format: String, among paths: [String]) -> String {
        /// Local helper: final path component (the file name).
        func last(_ path: String) -> String { URL(fileURLWithPath: path).lastPathComponent }
        /// Local helper: the folder part of a path.
        func parent(_ path: String) -> String { URL(fileURLWithPath: path).deletingLastPathComponent().path }
        // Listed paths whose file name equals this one.
        let same = paths.filter { last($0) == name }
        // Only one distinct path has this name: no folder needed.
        guard Set(same).count > 1 else { return "\(name) → \(format)" }
        // The immediate folder name of each same-named path.
        let folders = same.map { URL(fileURLWithPath: parent($0)).lastPathComponent }
        // If this file's folder name is itself shared, use the whole parent path, otherwise just the folder name.
        let folder = folders.filter { $0 == URL(fileURLWithPath: parent(path)).lastPathComponent }.count > 1
            // Ternary: the full parent path, or the last folder name.
            ? parent(path) : URL(fileURLWithPath: parent(path)).lastPathComponent
        // The heading with the folder shown.
        return "\(name) (in \(folder)) → \(format)"
    }

    /// Singular or plural noun for a count.
    static func detailsWord(_ count: Int) -> String { count == 1 ? "1 detail" : "\(count) details" }

    /// "1 cannot be recovered · 1 affects playback or quality · 1 cosmetic", most serious first.
    ///
    /// Input: items. Output: "1 cannot be recovered · 1 affects ..." with levels from most to least serious, skipping any
    /// level with no items. Pure.
    static func summary(_ items: [LossItem]) -> String {
        // Visit the levels in order; `compactMap` drops the nil results of levels with no items.
        LossSeverity.allCases.compactMap { level in
            // How many items have this level.
            let count = items.filter { $0.severity == level }.count
            // nil to skip, otherwise the count with the level's sentence form.
            return count == 0 ? nil : "\(count) \(level.inSentence)"
        // Join the pieces with a middle dot.
        }.joined(separator: " · ")
    }

    /// The line under a file in the list, such as "MP4 cannot keep 1 detail (affects playback or quality)."
    ///
    /// Input: the format and its items. Output: a one-line warning for the file row, or nil when there are no items.
    static func fileWarning(format: String, items: [LossItem]) -> String? {
        // The most serious level (lowest rank); nil for an empty list, so no warning.
        guard let worst = items.map(\.severity).min(by: { $0.rank < $1.rank }) else { return nil }
        // The distinct levels present.
        let levels = Set(items.map(\.severity))
        // If all items share one level say it; otherwise say which is worst.
        let how = levels.count == 1 ? worst.inSentence : "most serious: \(worst.inSentence)"
        // The finished warning.
        return "\(format) cannot keep \(detailsWord(items.count)) (\(how))."
    }

    /// Added to a waiting job's summary.
    ///
    /// The text added to a waiting job's summary once details are agreed.
    static func agreedLine(_ count: Int) -> String { "Agreed: \(detailsWord(count)) not kept" }

    /// The whole line of an item, used by Copy List. It reads like the worker's own line in the Run Log.
    ///
    /// Input: one item. Output: one line such as "clip: Track 1 - detail: value. Effect [Severity]" for Copy List and the Run
    /// Log. The value and the file name are omitted when empty. Pure.
    static func textOf(_ item: LossItem) -> String {
        // ": value" or nothing.
        let value = item.value.isEmpty ? "" : ": \(item.value)"
        // "file: " or nothing (underscore because `where` is a keyword).
        let where_ = item.file.isEmpty ? "" : "\(item.file): "
        // Assemble the line with string interpolation.
        return "\(where_)\(item.trackLabel) — \(item.detail)\(value). \(item.effect) [\(item.severity.word)]"
    }

    /// What VoiceOver reads for one row, in this order: track, severity, detail, value, effect.
    ///
    /// Input: one item. Output: text for VoiceOver (macOS screen reader) in the order track, severity, detail, value, effect;
    /// the track label's "·" separators become commas so it reads smoothly. Text passes through `displayed`.
    static func spoken(_ item: LossItem) -> String {
        // ", value" or nothing.
        let value = item.value.isEmpty ? "" : ", \(item.value)"
        // First part: the track label read as a sentence.
        return "\(displayed(item.trackLabel).replacingOccurrences(of: " · ", with: ", ")). \(item.severity.word). "
            // Second part: detail and value, then the effect.
            + "\(displayed(item.detail + value)). \(displayed(item.effect))"
    }

    /// The accessibility label of the whole list: how many items it holds, with "item" or "items".
    static func listLabel(_ items: [LossItem]) -> String {
        "Details that cannot be kept, \(items.count) \(items.count == 1 ? "item" : "items")"
    }

    /// The text Copy List puts on the clipboard.
    ///
    /// Input: dialog title, message and items. Output: text for the clipboard: title, message, summary, a blank line, then one
    /// "- " line per item, most serious first.
    static func copyText(title: String, message: String, items: [LossItem]) -> String {
        // Build the array of header lines and the item lines, then join with newlines.
        ([title, message, summary(items), ""] + sorted(items).map { "- " + textOf($0) }).joined(separator: "\n")
    }

    // MARK: Order and grouping

    /// Most serious first; within a level by file, then track; otherwise in the order given.
    ///
    /// Input: items. Output: items ordered by severity, then file, then path, then track, and finally their original position
    /// so equal items keep the order the worker gave them (`enumerated()` supplies the position, making the sort stable).
    static func sorted(_ items: [LossItem]) -> [LossItem] {
        // Sort (offset, element) pairs by comparing two tuples; Swift compares tuples left to right.
        items.enumerated().sorted {
            // Left tuple: severity rank, file, path, track number (0 if none), position.
            ($0.element.severity.rank, $0.element.file, $0.element.path, $0.element.track ?? 0, $0.offset)
                // Right tuple, same fields; `<` on tuples gives the ordering.
                < ($1.element.severity.rank, $1.element.file, $1.element.path, $1.element.track ?? 0, $1.offset)
        // Drop the positions and keep the items.
        }.map(\.element)
    }

    /// Rows grouped by file and then by track. A file heading is given only when the list holds two or more files.
    /// Files, and tracks inside a file, are ordered by their most serious row.
    ///
    /// Input: items and an optional map from grouping key to a ready heading. Output: sections, one per file, each split into
    /// track groups. Files and tracks appear in order of their most serious row. The file heading is nil unless two or more
    /// files are listed.
    static func sections(_ items: [LossItem], headings: [String: String] = [:]) -> [LossSection] {
        // Sort first, so first appearance equals most serious.
        let ordered = sorted(items)
        // Unique file keys in first-seen order (`reduce(into:)` appends only if not already present).
        let files = ordered.map(\.groupKey).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        // For each file build its section.
        return files.map { file in
            // The rows of this file.
            let mine = ordered.filter { $0.groupKey == file }
            // Unique track labels in first-seen order.
            let names = mine.map(\.trackLabel).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
            // One group per label with that label's rows.
            let groups = names.map { name in LossGroup(heading: name, items: mine.filter { $0.trackLabel == name }) }
            // A heading is used only for several files: the supplied one, else the file's own name.
            return LossSection(file: file, heading: files.count > 1 ? (headings[file] ?? mine[0].file) : nil, groups: groups)
        }
    }

    // MARK: Remembered choice and agreement

    /// True when there is at least one item and every item is cosmetic (an empty list is not "only cosmetic").
    static func onlyCosmetic(_ items: [LossItem]) -> Bool {
        // Both conditions in one expression.
        !items.isEmpty && items.allSatisfy { $0.severity == .cosmetic }
    }

    /// The setting, and the checkbox that sets it, apply only when every row is cosmetic and the job leaves the
    /// original where it is. A job that moves or replaces the original always asks (D-113).
    ///
    /// Input: items and whether the job moves or replaces the original. Output: true when the remembered setting may apply:
    /// every item cosmetic, original left in place, every item agreeable. Implements D-113 (a job that moves or replaces
    /// the original always asks).
    static func mayRemember(_ items: [LossItem], movesOriginal: Bool) -> Bool {
        // All three conditions must hold.
        onlyCosmetic(items) && !movesOriginal && items.allSatisfy(\.canBeAgreed)
    }

    /// True when the person chose "continue" and `mayRemember` allows it, so no dialog is needed.
    static func agreedBySetting(_ items: [LossItem], choice: String, movesOriginal: Bool) -> Bool {
        // The setting must say continue and the rules must allow it.
        choice == continueAndList && mayRemember(items, movesOriginal: movesOriginal)
    }

    /// The same items with the Run Log line saying the setting agreed to them.
    ///
    /// Input: items. Output: copies whose text ends "(agreed by your setting)", so the Run Log shows why nothing was asked.
    static func markedAsAgreedBySetting(_ items: [LossItem]) -> [LossItem] {
        // Map each item to a changed copy.
        items.map { item in
            // LossItem is a struct, so this is an independent copy; the original is not touched.
            var marked = item
            // The normal line plus the note.
            marked.text = textOf(item) + " (agreed by your setting)"
            // Give back the copy.
            return marked
        }
    }

    /// Each id once, in order: what a job's approval holds.
    ///
    /// Input: items. Output: their ids with duplicates removed, in order: what a job's approval list holds.
    static func ids(_ items: [LossItem]) -> [String] {
        // Map to ids, then keep the first of each.
        items.map(\.itemID).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
    }

    /// Items as a JSON value for a join's `acceptedLossItems`.
    ///
    /// Input: items. Output: plain JSON values (array of dictionaries) for a join's acceptedLossItems. Returns [] if encoding
    /// fails, which sends no approval and so can only cause a stop, never a silent loss.
    static func jsonObjects(_ items: [LossItem]) -> [Any] {
        // Encode with the Codable code above, then parse the bytes into generic Foundation objects.
        guard let data = try? JSONEncoder().encode(items),
              // Parse into an array of Any; nil on failure.
              let objects = try? JSONSerialization.jsonObject(with: data) as? [Any] else { return [] }
        // The generic objects.
        return objects
    }

    /// The details a job was agreed to leave out, read back from its command arguments (b110 A6). Empty when the arguments
    /// hold no job the app wrote or no agreed details. Works on a saved queue too, because the arguments are what is saved,
    /// so an older saved queue still opens.
    static func agreedItems(inArguments arguments: [String]) -> [LossItem] {
        guard let position = arguments.firstIndex(where: { $0 == "--job" || $0 == "--join" || $0 == "--save-disc" }),
              arguments.indices.contains(position + 1),
              let job = (try? JSONSerialization.jsonObject(with: Data(arguments[position + 1].utf8))) as? [String: Any]
        else { return [] }
        let key = arguments[position] == "--job" ? "accept_losses" : "acceptedLossItems"
        guard let objects = job[key] as? [Any], !objects.isEmpty,
              let data = try? JSONSerialization.data(withJSONObject: objects),
              let items = try? JSONDecoder().decode([LossItem].self, from: data) else { return [] }
        return items
    }

    /// "12 details were not kept" for a finished or waiting job; "" when none were agreed.
    static func keptLine(_ count: Int) -> String {
        count == 0 ? "" : (count == 1 ? "1 detail was not kept" : "\(count) details were not kept")
    }

    /// The line for a job that has not run yet: what will be left out, never "were not kept" (#729).
    static func waitingLine(_ count: Int) -> String {
        count == 0 ? "" : (count == 1 ? "1 detail will not be kept" : "\(count) details will not be kept")
    }

    /// The items a person may agree to lose: the ones the worker will accept an agreement to.
    ///
    /// Keep only items the worker will accept an agreement to.
    static func agreeable(_ items: [LossItem]) -> [LossItem] { items.filter(\.canBeAgreed) }

    /// A saved job's arguments with more details agreed. Nil when the arguments are not a job the app wrote.
    ///
    /// Input: items to agree and a saved job's command arguments. Output: new arguments with the items agreed, or nil if the
    /// arguments do not hold a job the app wrote (no "--job", "--join" or "--save-disc" followed by a JSON object). Adds ids to `accept_metadata_loss`
    /// and full items to `accept_losses`, skipping ones already there. No file side effects.
    static func jobAdding(_ items: [LossItem], to arguments: [String]) -> [String]? {
        // Find "--job" and its following value, and parse that value as a JSON dictionary; nil otherwise.
        guard let position = arguments.firstIndex(where: { $0 == "--job" || $0 == "--join" || $0 == "--save-disc" }),
              arguments.indices.contains(position + 1),
              // Mutable dictionary of the job.
              var job = (try? JSONSerialization.jsonObject(with: Data(arguments[position + 1].utf8))) as? [String: Any]
        // Not an app-written job.
        else { return nil }
        // Shadows the parameter with only the agreeable items, so a never-agreeable item is never written into a job.
        let items = items.filter(\.canBeAgreed)
        // A join (D-313) names its agreed losses under its own keys.
        // A disc save (D-469) uses the same keys as a join.
        let isJoin = arguments[position] != "--job"
        let idKey = isJoin ? "acceptedLosses" : "accept_metadata_loss"
        let itemKey = isJoin ? "acceptedLossItems" : "accept_losses"
        if isJoin { job["acceptDetailLoss"] = true }
        // Ids already agreed (empty list if none).
        let agreed = (job[idKey] as? [String]) ?? []
        // Old ids plus the new ids not already present.
        job[idKey] = agreed + ids(items).filter { !agreed.contains($0) }
        // Ids of full items already in `accept_losses`.
        let known = Set(((job[itemKey] as? [[String: Any]]) ?? []).compactMap { $0["id"] as? String })
        // Old items followed by new items whose id is not already known.
        job[itemKey] = ((job[itemKey] as? [Any]) ?? [])
            // The new items, as JSON objects.
            + jsonObjects(items.filter { !known.contains($0.itemID) })
        // Turn the job back into JSON text with sorted keys, so output is stable and comparable.
        guard let data = try? JSONSerialization.data(withJSONObject: job, options: [.sortedKeys]),
              // Bytes to a String; nil if not valid UTF-8.
              let json = String(data: data, encoding: .utf8) else { return nil }
        // Copy the argument list.
        var changed = arguments
        // Replace the job JSON in place.
        changed[position + 1] = json
        // The new arguments.
        return changed
    }
}

// MARK: - The list in the dialog

/// The scrolling list of rows, with Copy List and, in the stopped-job review, Open Run Log.
///
/// SwiftUI view of the scrolling list. Inputs: the items (for the accessibility label), the grouped sections, the text for
/// Copy List and an optional action for Open Run Log (only the stopped-job review gives one). Not run by any test.
struct LossListView: View {
    // All items, for the count in the accessibility label.
    let items: [LossItem]
    // The rows grouped for display.
    let sections: [LossSection]
    // What Copy List puts on the clipboard.
    let copyText: String
    // When non-nil a button is shown that calls it.
    var onOpenLog: (() -> Void)? = nil
    // View-local flag that makes the button say "Copied" after a copy (@State: https://developer.apple.com/documentation/swiftui/state).
    @State private var copied = false

    /// Input: a level. Output: its colour (red, orange, grey). Colour supports the word and symbol; it is not the only cue.
    private func colour(_ level: LossSeverity) -> Color {
        // Exhaustive switch over the levels.
        switch level {
        // Strongest level, red.
        case .unrecoverable: return .red
        // Middle level, orange.
        case .playback: return .orange
        // Least level, the quiet system grey.
        case .cosmetic: return .secondary
        }
    }

    /// Input: one item. Output: the view for its row: severity label and detail on the first line, the effect below.
    private func row(_ item: LossItem) -> some View {
        // Vertical stack of the two lines.
        VStack(alignment: .leading, spacing: 2) {
            // Horizontal stack: severity label then detail, aligned on the first text line.
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                // Word plus symbol.
                Label(item.severity.word, systemImage: item.severity.symbol)
                    // Small bold text.
                    .font(.caption.bold())
                    // Tint by severity.
                    .foregroundStyle(colour(item.severity))
                    // Do not shrink or wrap the label.
                    .fixedSize()
                // Detail and value, cleaned of direction controls and cut to the limit.
                Text(LossNotice.displayed(item.detail + (item.value.isEmpty ? "" : ": \(item.value)")))
                    // Allow wrapping over several lines but take the height it needs.
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The effect sentence on its own line.
            Text(LossNotice.displayed(item.effect))
                // Slightly smaller.
                .font(.callout)
                // Quieter colour.
                .foregroundStyle(.secondary)
                // Wrap and take the height needed.
                .fixedSize(horizontal: false, vertical: true)
        }
        // Indent the row under its heading.
        .padding(.leading, 10)
        // Fill the width, left-aligned.
        .frame(maxWidth: .infinity, alignment: .leading)
        // One element for the whole row, read in the order track, severity, detail, value, effect.
        // Make the row one element for VoiceOver instead of several.
        .accessibilityElement(children: .ignore)
        // The text VoiceOver reads for the row.
        .accessibilityLabel(LossNotice.spoken(item))
    }

    /// The view's content, required by the View protocol (https://developer.apple.com/documentation/swiftui/view).
    var body: some View {
        // Stack: the list on top, the buttons below, pushed to the right.
        VStack(alignment: .trailing, spacing: 8) {
            // Scrolls when the rows exceed the fixed height.
            ScrollView {
                // Rows stacked from the left.
                VStack(alignment: .leading, spacing: 8) {
                    // One block per file (Identifiable gives the ids).
                    ForEach(sections) { section in
                        // Show the file heading only when the section has one (several files).
                        if let heading = section.heading {
                            // The file heading.
                            Text(LossNotice.displayed(heading)).font(.headline).padding(.top, 4)
                        }
                        // One block per track group.
                        ForEach(section.groups) { group in
                            // The track heading.
                            Text(LossNotice.displayed(group.heading)).font(.subheadline.weight(.semibold))
                            // The rows of the group.
                            ForEach(group.items) { row($0) }
                        }
                    }
                }
                // Space inside the scroll area.
                .padding(8)
                // Fill the width, left-aligned.
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            // Fixed height so the dialog is a sensible size.
            .frame(height: 250)
            // A faint tinted panel behind the list with rounded corners.
            .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
            // Spoken name of the list and its size.
            .accessibilityLabel(LossNotice.listLabel(items))
            // Button row.
            HStack {
                // `if let` without a name (Swift 5.7 shorthand) runs only when an action was supplied.
                if let onOpenLog {
                    // Opens the Run Log folder via the action.
                    Button("Open Run Log", action: onOpenLog)
                        // Clearer spoken name than the short title.
                        .accessibilityLabel("Open the Run Log folder")
                }
                // Pushes Copy List to the right.
                Spacer()
                // Title changes to "Copied" after a click.
                Button(copied ? "Copied" : "Copy List") {
                    // Empty the system clipboard first; required before writing new content.
                    NSPasteboard.general.clearContents()
                    // Put the list text on the clipboard as plain text.
                    NSPasteboard.general.setString(copyText, forType: .string)
                    // Flip the flag so the button shows "Copied".
                    copied = true
                }
                // Spoken name for the button.
                .accessibilityLabel("Copy the list of details to the clipboard")
            }
        }
        // Fixed width of the whole list view.
        .frame(width: 540)
    }
}

// MARK: - The dialog

/// The loss dialog: an alert with the list as its accessory view. No button is the default; Escape cancels.
/// Not run by any test.
/// Shows the notice as a system alert. All three entry points run a modal alert (the app waits for a click), so they
/// must be called on the main thread: `@MainActor` makes the compiler check that.
@MainActor
enum LossDialog {
    /// What the person chose: go on without the details, change format, or cancel.
    enum Answer { case proceed, switchFormat, cancel }

    /// Builds, but does not show, the alert. Input: title, message, items, headings and an optional Open Run Log action.
    /// Output: the alert, with the list as its accessory view when there are items.
    private static func alert(title: String, message: String, items: [LossItem], headings: [String: String],
                              onOpenLog: (() -> Void)? = nil) -> NSAlert {
        // Create the system alert.
        let alert = NSAlert()
        // The bold title.
        alert.messageText = title
        // The message under it.
        alert.informativeText = message
        // No items: a plain alert with no list.
        guard !items.isEmpty else { return alert }
        // Build the SwiftUI list from the sorted, grouped items, with the Copy List text.
        let list = LossListView(items: items, sections: LossNotice.sections(items, headings: headings),
                                copyText: LossNotice.copyText(title: title, message: message, items: items),
                                // Pass the optional Open Run Log action through.
                                onOpenLog: onOpenLog)
        // Wrap the SwiftUI view so AppKit can show it.
        let host = NSHostingView(rootView: list)
        // Size it to its content.
        host.setFrameSize(host.fittingSize)
        // Place it in the alert.
        alert.accessoryView = host
        // The alert, ready for buttons.
        return alert
    }

    /// Ask before going on without the details. `rememberOffered` shows the checkbox that sets the remembered
    /// choice; it is turned on only when the person goes on without them.
    ///
    /// Input: texts, items, optional button titles (nil proceedTitle removes the "continue" button), and whether to offer the
    /// remember checkbox. Output: the chosen answer and whether the remember box was ticked. Side effect: shows a modal alert.
    static func ask(title: String, message: String, items: [LossItem], headings: [String: String],
                    proceedTitle: String? = "Continue Without Them", switchTitle: String?,
                    rememberOffered: Bool) -> (answer: Answer, remember: Bool) {
        // Build the alert.
        let alert = alert(title: title, message: message, items: items, headings: headings)
        // No button to go on when something in the list can never be agreed to: only a change of format or Cancel.
        // Answers in the order the buttons are added, to map a button position back to an answer.
        var order: [Answer] = []
        // Add "continue" only when allowed.
        if let proceedTitle {
            // First button.
            alert.addButton(withTitle: proceedTitle)
            // Remember its meaning.
            order.append(.proceed)
        }
        // Add a change-format button only when offered.
        if let switchTitle {
            // Next button.
            alert.addButton(withTitle: switchTitle)
            // Remember its meaning.
            order.append(.switchFormat)
        }
        // Cancel is always last.
        alert.addButton(withTitle: "Cancel")
        // Remember its meaning.
        order.append(.cancel)
        // Clear every key equivalent so no button is the default (Return does nothing).
        for button in alert.buttons { button.keyEquivalent = "" }
        // Escape (U+001B) triggers the last button, Cancel.
        alert.buttons.last?.keyEquivalent = "\u{1b}"
        // Only when the setting may apply.
        if rememberOffered {
            // Show the system checkbox at the bottom of the alert.
            alert.showsSuppressionButton = true
            // Words for the checkbox.
            alert.suppressionButton?.title = "Don't ask again when only cosmetic details would be lost"
        }
        // Show the alert and wait; subtract the first button's code to get a 0-based index.
        let index = alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        // Look up the answer, treating anything unexpected as Cancel.
        let answer = order.indices.contains(index) ? order[index] : .cancel
        // The box counts only if it was offered, ticked, and the answer is shown to the caller.
        return (answer, rememberOffered && alert.suppressionButton?.state == .on)
    }

    /// Show a list that cannot be changed, from the file row's Review… button.
    ///
    /// Input: texts and items. Shows the list with only an OK button. Side effect: modal alert.
    static func review(title: String, message: String, items: [LossItem], headings: [String: String]) {
        // Build the alert.
        let alert = alert(title: title, message: message, items: items, headings: headings)
        // The only button.
        alert.addButton(withTitle: "OK")
        // Show it and ignore the response.
        _ = alert.runModal()
    }

    /// A queued job stopped with details that were not on the agreed list. True means run it again without them.
    ///
    /// Input: message, items, whether Run Again is possible, and the Open Run Log action. Output: true when the person chose
    /// Run Again Without Them. Side effect: modal alert.
    static func stoppedJob(message: String, items: [LossItem], canRunAgain: Bool, onOpenLog: @escaping () -> Void) -> Bool {
        // Build the alert with the Open Run Log button.
        let alert = alert(title: "A detail was not on the agreed list", message: message, items: items, headings: [:],
                          // Pass the action.
                          onOpenLog: onOpenLog)
        // First button only when re-running is possible.
        if canRunAgain { alert.addButton(withTitle: "Run Again Without Them") }
        // Always have Close.
        alert.addButton(withTitle: "Close")
        // No default button.
        for button in alert.buttons { button.keyEquivalent = "" }
        // Escape closes.
        alert.buttons.last?.keyEquivalent = "\u{1b}"
        // Show and wait.
        let answer = alert.runModal()
        // True only if Run Again exists and was the first button.
        return canRunAgain && answer == .alertFirstButtonReturn
    }
}

// MARK: - The Eclipsa Audio (IAMF) copy (D-309): the question. Its words are IAMFNotice, in OptionApplicability.swift.

@MainActor
extension LossDialog {
    /// What the person chose about the IAMF copies: make them, leave them out but queue everything else, or cancel it all.
    enum IAMFAnswer { case make, skip, cancel }

    /// Asks before IAMF copies that are not exact are queued. Input: the notice text. Output: the choice. Side effect: shows
    /// a modal alert. No button is the default (Return does nothing) and Escape cancels, as in the other loss questions.
    static func askIAMF(title: String, message: String) -> IAMFAnswer {
        let alert = NSAlert() // the system alert
        alert.messageText = title
        alert.informativeText = message
        alert.addButton(withTitle: "Make the IAMF Copy") // first button
        alert.addButton(withTitle: "Skip the IAMF Copy") // second button: the normal output is still queued
        alert.addButton(withTitle: "Cancel") // third button: nothing is queued
        for button in alert.buttons { button.keyEquivalent = "" } // no default button
        alert.buttons.last?.keyEquivalent = "\u{1b}" // Escape cancels
        switch alert.runModal() {
        case .alertFirstButtonReturn: return .make
        case .alertSecondButtonReturn: return .skip
        default: return .cancel // anything unexpected is a cancel
        }
    }
}


/// "12 details were not kept" with a Show button that opens the list (b110 A6). Used on a finished join and on Queue rows.
struct AgreedDetailsLine: View {
    /// The agreed details.
    let items: [LossItem]
    /// The job's name, for the spoken label.
    let name: String
    /// True for a job still waiting to run, which says what will be left out, not what was.
    var waiting = false
    /// Whether the list is open.
    @State private var showing = false

    var body: some View {
        if !items.isEmpty {
            HStack(spacing: 6) {
                Text(waiting ? LossNotice.waitingLine(LossNotice.ids(items).count) : LossNotice.keptLine(LossNotice.ids(items).count)).font(.caption).foregroundStyle(.secondary)
                Button("Show") { showing.toggle() }
                    .buttonStyle(.link).font(.caption)
                    .help("Show which details were agreed to be left out.")
                    .accessibilityLabel("Show the details not kept for \(name)")
                    .popover(isPresented: $showing) {
                        LossListView(items: items, sections: LossNotice.sections(items),
                                     copyText: LossNotice.copyText(title: "Details not kept", message: LossNotice.summary(items), items: items))
                            .padding(12).frame(minWidth: 420, idealWidth: 520, maxHeight: 420)
                    }
            }
        }
    }
}
