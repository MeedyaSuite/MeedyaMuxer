// The unsure-lookup question, asked in a sheet over the main window (D-305, issue #433).
// How it fits: when an automatic lookup is not sure which catalog entry a file is, the Python worker prints a line
// MEEDYA_CATALOG_QUESTION=<run token>:<json> and waits. This file reads that line (only when it carries the secret
// per-run token, D-216), keeps the open question in a small state value, builds the one-line JSON answers the app writes
// back to the worker, and shows the question as a sheet. The window code lives in MacRemuxHelperApp.swift (Workflow
// holds the state, so closing and reopening the window shows the same question). No timeout: it waits for a person.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Foundation: JSON, Data and the other basic types (https://developer.apple.com/documentation/foundation).
import Foundation
// SwiftUI: the sheet (https://developer.apple.com/documentation/swiftui).
import SwiftUI

/// The text of a value the worker may send as a string or as a whole number (a year, a season, an episode).
struct QuestionText: Decodable, Equatable {
    // The value as text.
    let text: String
    /// Reads a string or a number; anything else (or null) is a decoding error, which the caller turns into "not read".
    init(from decoder: Decoder) throws {
        // One value, not a keyed object.
        let single = try decoder.singleValueContainer()
        // A string first.
        if let string = try? single.decode(String.self) { text = string }
        // Then a whole number.
        else if let number = try? single.decode(Int.self) { text = String(number) }
        // Anything else cannot be shown.
        else { throw DecodingError.dataCorruptedError(in: single, debugDescription: "not text or a number") }
    }
}

/// What the worker asks: which catalog entry is this file? Decoded from the JSON of a MEEDYA_CATALOG_QUESTION line.
struct CatalogQuestion: Decodable, Equatable {
    /// One entry the person may choose.
    struct Option: Decodable, Equatable {
        // One line describing the entry.
        let label: String
        // The catalog it came from, for example "TheTVDB".
        let catalog: String
        // "sure", "possible" or nil.
        let level: String?
    }
    /// What the lookup read from the file; any part may be missing.
    struct Read: Decodable, Equatable {
        // Show name (episodes).
        let show: String?
        // Title (films and music).
        let title: String?
        // Year as text.
        let year: String?
        // Season as text.
        let season: String?
        // Episode as text.
        let episode: String?

        // The five keys.
        private enum Keys: String, CodingKey { case show, title, year, season, episode }
        /// Reads each part as text; a part that is missing, null or not text or a number counts as not read.
        init(from decoder: Decoder) throws {
            // The keyed object.
            let box = try decoder.container(keyedBy: Keys.self)
            // Each part, leniently.
            show = (try? box.decodeIfPresent(QuestionText.self, forKey: .show))??.text
            // Title.
            title = (try? box.decodeIfPresent(QuestionText.self, forKey: .title))??.text
            // Year.
            year = (try? box.decodeIfPresent(QuestionText.self, forKey: .year))??.text
            // Season.
            season = (try? box.decodeIfPresent(QuestionText.self, forKey: .season))??.text
            // Episode.
            episode = (try? box.decodeIfPresent(QuestionText.self, forKey: .episode))??.text
        }
    }

    /// The question's number; answers must carry it.
    let id: Int
    // The file's name.
    let file: String
    // The file's full path (may be empty).
    let path: String
    // "File N of M" as [N, M], or nil.
    let position: [Int]?
    // What was read from the file.
    let read: Read
    // Why the lookup is not sure.
    let why: String
    // The names that were searched.
    let tried: [String]
    // "episode", "film" or "music".
    let kind: String
    // At most 15 entries.
    let options: [Option]
    // True when a TheTVDB entry is offered: the credit must be shown.
    let tvdbCredit: Bool
    // A plain name to pre-fill the text box.
    let nameDefault: String

    // The worker's names for the keys.
    private enum CodingKeys: String, CodingKey {
        case id, file, path, position, read, why, tried, kind, options
        case tvdbCredit = "tvdb_credit", nameDefault = "name_default"
    }

    /// The most entries shown, as the worker sends at most this many.
    static let optionLimit = 15
    /// The question line's name and the end line's name.
    static let questionName = "MEEDYA_CATALOG_QUESTION", endName = "MEEDYA_CATALOG_QUESTION_END"

    /// Reads a question line. Returns nil unless the line starts with `MEEDYA_CATALOG_QUESTION=<token>:` for this run's
    /// token and the JSON is a complete question, so text from a file's own names or tags can never open a question.
    static func parse(line: String, token: String) -> CatalogQuestion? {
        // Token check and prefix removal.
        guard let data = CatalogChoices.body(of: line, name: questionName, token: token),
              // Any decoding error means the line is not a question.
              var question = try? JSONDecoder().decode(CatalogQuestion.self, from: data) else { return nil }
        // A question needs a real number.
        guard question.id >= 1 else { return nil }
        // Never show more entries than the worker is allowed to send.
        if question.options.count > optionLimit { question = question.with(options: Array(question.options.prefix(optionLimit))) }
        // The question to show.
        return question
    }

    /// The number of a question line that carries this run's token but cannot be read as a full question. The app answers
    /// such a question with a skip, so the worker never waits for a question that was never shown (Opus review of build 81).
    /// Returns nil for any other line, so text from a file can never trigger an answer.
    static func unreadableQuestionID(line: String, token: String) -> Int? {
        // Only a question line with this run's token; the end line has its own name.
        guard let data = CatalogChoices.body(of: line, name: questionName, token: token),
              // The body only has to hold a whole-number id.
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              // A whole number (a Bool is not one here), and a real question number.
              let number = object["id"] as? Int, !(object["id"] is Bool), number >= 1 else { return nil }
        // The number to skip.
        return number
    }

    /// Reads the line that says the lookup for a file has ended. Returns the number of the last question, or nil when the
    /// line is not this run's end line.
    static func parseEnd(line: String, token: String) -> Int? {
        // Token check and prefix removal.
        guard let data = CatalogChoices.body(of: line, name: endName, token: token),
              // The body is {"id": n}.
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              // A whole number (a Bool is not one here).
              let number = object["id"] as? Int, !(object["id"] is Bool) else { return nil }
        // The number named.
        return number
    }

    /// A copy with other entries.
    private func with(options: [Option]) -> CatalogQuestion {
        // Memberwise copy is not available because of the custom decoder, so build it by hand.
        CatalogQuestion(id: id, file: file, path: path, position: position, read: read, why: why, tried: tried, kind: kind,
                        options: options, tvdbCredit: tvdbCredit, nameDefault: nameDefault)
    }

    /// Plain init, used by tests and by `with`.
    init(id: Int, file: String, path: String, position: [Int]?, read: Read, why: String, tried: [String], kind: String,
         options: [Option], tvdbCredit: Bool, nameDefault: String) {
        // Store every part.
        self.id = id; self.file = file; self.path = path; self.position = position; self.read = read; self.why = why
        // The rest.
        self.tried = tried; self.kind = kind; self.options = options; self.tvdbCredit = tvdbCredit; self.nameDefault = nameDefault
    }

    // MARK: Words shown in the sheet

    /// "File 2 of 5", or nil when the place is not known.
    var placeText: String? {
        // Two whole numbers, the first within the second.
        guard let position, position.count == 2, position[0] >= 1, position[1] >= position[0] else { return nil }
        // The words.
        return "File \(position[0]) of \(position[1])"
    }

    /// "Read from the file: show X, season 1, episode 2.", or nil when nothing was read.
    var readText: String? {
        // The parts that exist, in a fixed order.
        let parts = [("show", read.show), ("title", read.title), ("year", read.year), ("season", read.season),
                     ("episode", read.episode)].compactMap { label, value -> String? in
            // Blank counts as not read.
            guard let value, !value.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
            // "show Foo".
            return "\(label) \(value)"
        }
        // Nothing read: say nothing.
        return parts.isEmpty ? nil : "Read from the file: " + parts.joined(separator: ", ") + "."
    }

    /// "Not sure: why. Searched for: 'a', 'b'." (the searched part is left out when no name was searched).
    var reasonText: String {
        // The reason, without a doubled full stop.
        var text = "Not sure: " + (why.hasSuffix(".") ? String(why.dropLast()) : why) + "."
        // The names searched, quoted.
        let names = tried.filter { !$0.isEmpty }.map { "\u{201C}\($0)\u{201D}" }
        // Add them when there are any.
        if !names.isEmpty { text += " Searched for: " + names.joined(separator: ", ") + "." }
        // The finished text.
        return text
    }

    /// The label under an entry's name: "Strong match" or "Possible match", or "Found from your link or ID" for every
    /// entry that came back after the person's last answer was a link or ID. nil when there is nothing to say.
    static func badge(level: String?, foundFromLink: Bool) -> String? {
        // A link or ID search says so for every entry.
        if foundFromLink { return "Found from your link or ID" }
        // The two levels the worker knows.
        switch level {
        case "sure": return "Strong match"
        case "possible": return "Possible match"
        default: return nil
        }
    }
}

/// What the person answered. `line` is the one JSON line written to the worker, ending in a newline.
enum CatalogAnswer: Equatable {
    // The most characters of typed text the worker accepts.
    static let textLimit = 500
    // Use the entry at this 0-based place in the list that was sent.
    case pick(Int)
    // Search again with this name.
    case name(String)
    // Look up this catalog link or ID.
    case id(String)
    // Skip this file.
    case skip
    // Skip every unsure file in this run.
    case skipAll

    /// The text trimmed and cut to the limit, or nil when nothing is left (an empty search is not sent).
    static func cleaned(_ text: String) -> String? {
        // Trim, cut, trim again (a cut can leave a space at the end).
        let result = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(textLimit))
            .trimmingCharacters(in: .whitespacesAndNewlines)
        // Nothing left means no answer.
        return result.isEmpty ? nil : result
    }

    /// The JSON line for question `questionID`, with keys in a fixed order, or nil for typed text that is empty.
    func line(questionID: Int) -> String? {
        // The fields, per answer.
        var fields: [String: Any] = ["id": questionID]
        // Fill by case.
        switch self {
        case .pick(let index): fields["action"] = "pick"; fields["index"] = index
        case .name(let text): guard let clean = Self.cleaned(text) else { return nil }; fields["action"] = "name"; fields["text"] = clean
        case .id(let text): guard let clean = Self.cleaned(text) else { return nil }; fields["action"] = "id"; fields["text"] = clean
        case .skip: fields["action"] = "skip"
        case .skipAll: fields["action"] = "skip_all"
        }
        // Sorted keys make the line the same every time.
        guard let data = try? JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys]) else { return nil }
        // One line: JSON never holds a raw newline.
        return String(decoding: data, as: UTF8.self) + "\n"
    }
}

/// The open question and where it stands. A value type with no window code, so a test can drive it.
struct CatalogQuestionState: Equatable {
    /// What the sheet is doing.
    enum Phase: Equatable {
        // Waiting for the person.
        case asking
        // A typed search is running; the text names it.
        case searching(String)
    }
    /// What a new question line did.
    enum Arrival: Equatable {
        // No question was open: it is shown now.
        case opened
        // A question was open and this one replaces it (the answer to a search).
        case replaced
        // Wrong number (an old or repeated question): nothing changed.
        case ignored
    }

    // The run's token; empty while no run has opened the channel.
    private(set) var token = ""
    // The open question, or nil.
    private(set) var question: CatalogQuestion?
    // What the sheet shows.
    private(set) var phase = Phase.asking
    // True when the entries shown came back after the person's last answer was a link or an ID.
    private(set) var foundFromLink = false
    // The highest question number seen this run; a question at or below it is old.
    private var highest = 0
    // True when the last answer sent was a link or ID.
    private var lastWasID = false

    /// Starts a run's channel with its token and forgets everything about earlier runs.
    mutating func begin(token: String) { self = CatalogQuestionState(); self.token = token }

    /// A question line arrived.
    mutating func receive(_ new: CatalogQuestion) -> Arrival {
        // Only newer questions count.
        guard new.id > highest else { return .ignored }
        // Remember it.
        highest = new.id
        // Was one open already?
        let wasOpen = question != nil
        // Show it, asking again.
        question = new; phase = .asking
        // Entries that follow a link or ID answer are marked as such.
        foundFromLink = lastWasID
        // Opened or replaced.
        return wasOpen ? .replaced : .opened
    }

    /// The lookup for the file ended: the question closes, unless it is an older one than the one shown.
    mutating func end(id: Int) {
        // No question, or the end line is for an older one: nothing to do.
        guard let open = question, id >= open.id else { return }
        // Close.
        closeQuestion()
    }

    /// The person answered. Returns the line to write to the worker, or nil when there is nothing to answer (no question
    /// open, a search already running, a row that does not exist, or typed text that is empty).
    mutating func answer(_ answer: CatalogAnswer) -> String? {
        // Only an open question that is waiting can be answered, and only once.
        guard let open = question, phase == .asking else { return nil }
        // A chosen row must be one that was sent.
        if case .pick(let index) = answer, !(0..<open.options.count).contains(index) { return nil }
        // The line for the open question's number.
        guard let line = answer.line(questionID: open.id) else { return nil }
        // Searches keep the sheet up, saying what is searched, until the next question or the end line.
        switch answer {
        case .name(let text): phase = .searching(CatalogAnswer.cleaned(text) ?? ""); lastWasID = false
        case .id(let text): phase = .searching(CatalogAnswer.cleaned(text) ?? ""); lastWasID = true
        // The other answers finish the question at once.
        case .pick, .skip, .skipAll: closeQuestion()
        }
        // Write this.
        return line
    }

    /// The question is being dropped without an answer (stop, quit, the run ended). Returns the skip line the worker must
    /// be sent first so it never waits for nothing, or nil when no question was waiting for one.
    mutating func dropWithoutAnswer() -> String? {
        // Nothing open: nothing to send.
        guard let open = question else { return nil }
        // The skip for that question.
        let line = CatalogAnswer.skip.line(questionID: open.id)
        // Close.
        closeQuestion()
        // The line to send.
        return line
    }

    /// The run is over: forgets the token and the question (the caller sent any skip first).
    mutating func finish() { self = CatalogQuestionState() }

    // Closes the open question; the number is kept so an old line cannot reopen it.
    private mutating func closeQuestion() { question = nil; phase = .asking; foundFromLink = false }
}

/// The one thing the main window's sheet is about; it never changes, so a new question does not close and reopen the sheet.
struct CatalogSheetItem: Identifiable, Equatable {
    // A fixed identity.
    let id = "catalog-question"
}

/// The question sheet. It only shows the question it is given and calls back with what the person chose; it sends nothing.
struct CatalogQuestionSheet: View {
    // The open question.
    let question: CatalogQuestion
    // Waiting or searching.
    let phase: CatalogQuestionState.Phase
    // True when the entries came back after a link or ID.
    let foundFromLink: Bool
    // Whether Stop Job… can be used for this run.
    let canStop: Bool
    // Called with the person's answer.
    let answer: (CatalogAnswer) -> Void
    // Called by Stop Job… (it asks before it stops anything).
    let stop: () -> Void

    // The chosen entry (0-based), nil when none.
    @State private var selection: Int?
    // The text box.
    @State private var text: String
    // Whether the text box has the keyboard.
    @FocusState private var textFocused: Bool

    /// The first entry starts selected (D-212) and the box starts with the worker's plain name.
    init(question: CatalogQuestion, phase: CatalogQuestionState.Phase, foundFromLink: Bool, canStop: Bool,
         answer: @escaping (CatalogAnswer) -> Void, stop: @escaping () -> Void) {
        // Plain values.
        self.question = question; self.phase = phase; self.foundFromLink = foundFromLink; self.canStop = canStop
        // The callbacks.
        self.answer = answer; self.stop = stop
        // First row selected when there is one.
        _selection = State(initialValue: question.options.isEmpty ? nil : 0)
        // The pre-filled name.
        _text = State(initialValue: question.nameDefault)
    }

    // True while a search runs: everything but Stop Job… is off.
    private var searching: Bool { if case .searching = phase { return true } else { return false } }
    // The typed text, trimmed.
    private var typed: String { CatalogAnswer.cleaned(text) ?? "" }

    var body: some View {
        // One column.
        VStack(alignment: .leading, spacing: 10) {
            // Heading.
            Text("Which catalog entry is this file?").font(.headline)
            // The file, bold, with its place in the queue.
            HStack {
                Text(question.file).bold().lineLimit(2).truncationMode(.middle).textSelection(.enabled)
                // Only when known.
                if let place = question.placeText { Text(place).foregroundStyle(.secondary) }
            }
            // The full path, selectable, middle-truncated; the whole text is the tooltip.
            if !question.path.isEmpty {
                Text(question.path).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    .textSelection(.enabled).help(question.path)
            }
            // What was read from the file.
            if let read = question.readText { Text(read).font(.callout) }
            // Why it is not sure and what was searched.
            Text(question.reasonText).font(.callout).fixedSize(horizontal: false, vertical: true)
            // While a search runs, say what is searched; otherwise the list.
            if case .searching(let name) = phase {
                HStack { ProgressView().controlSize(.small); Text("Searching for \u{201C}\(name)\u{201D}…") }
                    .frame(maxWidth: .infinity, minHeight: 120, alignment: .center)
            } else if question.options.isEmpty {
                Text("No entries found").foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 60)
            } else {
                optionList
            }
            // The TheTVDB credit, as a caption with a link.
            if question.tvdbCredit {
                HStack(spacing: 4) {
                    Text("Metadata provided by TheTVDB").font(.caption).foregroundStyle(.secondary)
                    if let site = URL(string: "https://thetvdb.com") { Link("thetvdb.com", destination: site).font(.caption) }
                }
            }
            // One box, two ways to use it.
            TextField("Name, catalog link or ID", text: $text)
                .focused($textFocused).disabled(searching)
                // Return in the box searches by name.
                .onSubmit { if !typed.isEmpty { answer(.name(text)) } }
            // The two search buttons.
            HStack {
                Button("Search Name") { answer(.name(text)) }.disabled(searching || typed.isEmpty)
                Button("Look Up Link or ID") { answer(.id(text)) }.disabled(searching || typed.isEmpty)
            }
            Divider()
            // The main buttons.
            HStack {
                Button("Stop Job…", action: stop).disabled(!canStop)
                Spacer()
                Button("Skip All Unsure Files in This Run") { answer(.skipAll) }.disabled(searching)
                Button("Skip This File") { answer(.skip) }.keyboardShortcut(.cancelAction).disabled(searching)
                Button("Use This Entry") { if let selection { answer(.pick(selection)) } }
                    .keyboardShortcut(.defaultAction).disabled(searching || selection == nil)
            }
        }
        .padding(20).frame(minWidth: 560, idealWidth: 620)
        .resizableSheet(minWidth: 560, minHeight: 360, idealWidth: 620, idealHeight: 520, autosaveName: "catalogQuestion") // resizable with a remembered size, as the other sheets are
        // A question cannot be dismissed by clicking away; only an answer or Stop ends it.
        .interactiveDismissDisabled()
        // With nothing to choose, the person's next move is typing.
        .onAppear { if question.options.isEmpty { textFocused = true } }
    }

    // The entries, first one selected.
    private var optionList: some View {
        List(selection: $selection) {
            ForEach(Array(question.options.enumerated()), id: \.offset) { index, option in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(option.label).lineLimit(2)
                        Text(option.catalog).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if let badge = CatalogQuestion.badge(level: option.level, foundFromLink: foundFromLink) {
                        Text(badge).font(.caption).foregroundStyle(.secondary)
                    }
                }
                .tag(index)
            }
        }
        .frame(minHeight: 120, maxHeight: 230)
    }
}
