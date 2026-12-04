// The details a copy or join cannot keep: the items, the rules around them and the list a person agrees to.
// Copyright © 2026 MWBM Partners. All rights reserved.

// #217, #218, D-113, design docs/plans/ux-design-217-219.md section 1. The worker (src/loss_items.py) builds the
// items and decides what each one means; this file only reads them, lists them, and sends back exactly the ones the
// person agreed to. The pure rules are in `LossNotice` and are checked by tests/loss_notice_check.swift (built with
// this file by tests/test_loss_notice_p1c.py); the dialog at the end is not run by any test.

import AppKit
import SwiftUI

/// How serious losing one detail is, in the worker's three words.
enum LossSeverity: String, CaseIterable {
    case unrecoverable, playback, cosmetic

    /// An unknown word from a newer worker is treated as a playback loss: never as cosmetic, so it is always asked.
    init(worker word: String) { self = LossSeverity(rawValue: word) ?? .playback }

    /// The words the dialog shows beside the symbol (never a colour alone).
    var word: String {
        switch self {
        case .unrecoverable: return "Cannot be recovered"
        case .playback: return "Affects playback or quality"
        case .cosmetic: return "Cosmetic"
        }
    }

    /// The same words as they read inside a sentence or a count.
    var inSentence: String { word.prefix(1).lowercased() + word.dropFirst() }

    var symbol: String {
        switch self {
        case .unrecoverable: return "exclamationmark.octagon.fill"
        case .playback: return "exclamationmark.triangle.fill"
        case .cosmetic: return "textformat"
        }
    }

    /// 0 is the most serious.
    var rank: Int { LossSeverity.allCases.firstIndex(of: self) ?? 0 }
}

/// One detail that a format would not keep, as the worker words it.
struct LossItem: Codable, Identifiable, Equatable {
    /// The approval key: the only thing the worker matches an agreement on.
    var itemID: String
    /// The clip's name (joins), or the file the app listed it under.
    var file = ""
    var scope = "file"
    var track: Int? = nil
    var trackLabel = "Whole file"
    var kind = "other"
    var detail = ""
    var value = ""
    var effect = ""
    var severity = LossSeverity.playback
    var text = ""
    /// False for a loss the worker will never accept an agreement to (the video's own setup data). Absent means true.
    var approvable = true

    /// The file's full path, set by the app for a file in the Remuxing list (not sent to or from the worker). Two files
    /// can share a name in different folders, so this, not the name, tells their rows apart.
    var path = ""

    /// What groups rows under one file heading: the full path when there is one, otherwise the name.
    var groupKey: String { path.isEmpty ? file : path }

    /// The same id can belong to two clips of a join, so the file is part of what tells rows apart.
    var id: String { groupKey + "\u{1F}" + itemID }

    /// Losses of the video's own messages or setup data stop a job whatever has been agreed.
    var canBeAgreed: Bool { approvable && !["video-units", "video-track-count"].contains(kind) }

    enum CodingKeys: String, CodingKey {
        case itemID = "id", file, scope, track, trackLabel, kind, detail, value, effect, severity, text, approvable
    }

    init(itemID: String, file: String = "", scope: String = "file", track: Int? = nil,
         trackLabel: String = "Whole file", kind: String = "other", detail: String = "", value: String = "",
         effect: String = "", severity: LossSeverity = .playback, text: String = "") {
        self.itemID = itemID
        self.file = file
        self.scope = scope
        self.track = track
        self.trackLabel = trackLabel
        self.kind = kind
        self.detail = detail
        self.value = value
        self.effect = effect
        self.severity = severity
        self.text = text
        if self.text.isEmpty { self.text = LossNotice.textOf(self) }
    }

    /// Reads what is there and gives a safe default for what is not, so a newer worker cannot make a list unreadable.
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        func string(_ key: CodingKeys) -> String { (try? values.decodeIfPresent(String.self, forKey: key)) ?? "" }
        let named = try values.decode(String.self, forKey: .itemID)
        self.init(itemID: named, file: string(.file), scope: string(.scope).isEmpty ? "file" : string(.scope),
                  track: try? values.decodeIfPresent(Int.self, forKey: .track),
                  trackLabel: string(.trackLabel).isEmpty ? "Whole file" : string(.trackLabel),
                  kind: string(.kind).isEmpty ? "other" : string(.kind),
                  detail: string(.detail).isEmpty ? named : string(.detail), value: string(.value),
                  effect: string(.effect), severity: LossSeverity(worker: string(.severity)), text: string(.text))
        approvable = (try? values.decodeIfPresent(Bool.self, forKey: .approvable)) ?? true
    }

    func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(itemID, forKey: .itemID)
        try values.encode(file, forKey: .file)
        try values.encode(scope, forKey: .scope)
        try values.encodeIfPresent(track, forKey: .track)
        try values.encode(trackLabel, forKey: .trackLabel)
        try values.encode(kind, forKey: .kind)
        try values.encode(detail, forKey: .detail)
        try values.encode(value, forKey: .value)
        try values.encode(effect, forKey: .effect)
        try values.encode(severity.rawValue, forKey: .severity)
        try values.encode(text, forKey: .text)
        try values.encode(approvable, forKey: .approvable)
    }
}

/// Decodes a field without letting a change in its shape make the whole message unreadable.
struct Lenient<Value: Decodable>: Decodable {
    let value: Value?
    init(from decoder: Decoder) throws { value = try? Value(from: decoder) }
}

/// What the app reads from an inspection about losses (the same two fields `QueueInspection` holds).
struct LossInspectionFields: Decodable {
    let lossItems: Lenient<[String: [LossItem]]>?
    let detailLoss: [String: [String]]?
}

/// A group of rows under one heading: a track, or the whole file.
struct LossGroup: Identifiable {
    let heading: String
    let items: [LossItem]
    var id: String { heading }
}

/// The rows of one file. The heading is nil when the list holds only one file.
struct LossSection: Identifiable {
    /// The key the rows are grouped by (the file's full path when it has one).
    let file: String
    let heading: String?
    let groups: [LossGroup]
    var id: String { file }
}

/// The rules of the loss notice that need no window.
enum LossNotice {
    /// Settings, Remuxing: "When only cosmetic details would be lost".
    static let choiceKey = "cosmeticLossChoice"
    static let askEveryTime = "ask"
    static let continueAndList = "continue"

    static func cosmeticChoice(_ defaults: SettingsStore = UserDefaults.standard) -> String {
        defaults.object(forKey: choiceKey) as? String == continueAndList ? continueAndList : askEveryTime
    }

    // MARK: Reading the worker's fields

    /// The items a format would not keep. An older worker sends only plain names, which become items that are never
    /// cosmetic, so a person is always asked about them, and whose ids are the names it has always been sent.
    static func items(for format: String, lossItems: [String: [LossItem]]?, detailLoss: [String: [String]]?) -> [LossItem] {
        if let sent = lossItems { return sent[format] ?? [] }
        return (detailLoss?[format] ?? []).map(legacyItem)
    }

    static func legacyItem(_ name: String) -> LossItem {
        LossItem(itemID: name, kind: "legacy", detail: name.prefix(1).uppercased() + name.dropFirst(),
                 effect: "Not kept.", severity: .playback)
    }

    /// The line the worker prints when a copy stopped for a detail that was not on the agreed list.
    /// The run's token, when the app passed one, must follow the name: MEEDYA_UNAGREED_LOSSES=<token>:<json>. Text
    /// that a file's own tags put into the output cannot know the token, so it cannot pass as the worker's line (R9).
    static func parseUnagreed(_ line: String, token: String? = nil) -> [LossItem]? {
        let prefix = "MEEDYA_UNAGREED_LOSSES=" + (token.map { $0 + ":" } ?? "")
        guard line.hasPrefix(prefix),
              let found = try? JSONDecoder().decode([LossItem].self, from: Data(line.dropFirst(prefix.count).utf8))
        else { return nil }
        return found
    }

    /// The details of the FIRST well-formed stopped-job line among these lines. A later line is ignored, so text that
    /// a file's own tags put into the output cannot replace the worker's list (review of P1-C and P2-B).
    static func firstUnagreed(in lines: [String], token: String? = nil) -> [LossItem]? {
        for line in lines { if let found = parseUnagreed(line, token: token) { return found } }
        return nil
    }

    // MARK: Words

    /// Characters that reverse the direction text reads in. They are never shown.
    static func isDirectionControl(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value {
        case 0x061C, 0x200E, 0x200F, 0x202A...0x202E, 0x2066...0x2069: return true
        default: return false
        }
    }

    /// The most a value is shown at in a dialog row. Copy List keeps the whole value.
    static let shownLimit = 500

    /// Text from a file's own tags or names, made fit to show: direction-changing characters removed and a very long
    /// value cut with an ellipsis.
    static func displayed(_ text: String, limit: Int = shownLimit) -> String {
        var scalars = String.UnicodeScalarView()
        scalars.append(contentsOf: text.unicodeScalars.filter { !isDirectionControl($0) })
        let clean = String(scalars)
        return clean.count > limit ? String(clean.prefix(limit)) + "…" : clean
    }

    /// "MOV keeps all of them." or "MOV or MP4 keep all of them." Nil when no format does.
    static func keepsAllLine(_ formats: [String]) -> String? {
        switch formats.count {
        case 0: return nil
        case 1: return "\(formats[0]) keeps all of them."
        default: return "\(formats.joined(separator: " or ")) keep all of them."
        }
    }

    /// The sentence a join dialog adds for the formats the worker said keep every detail, or nil when none does.
    static func joinSwitchLine(keepsAll: [String]?) -> String? {
        guard let formats = keepsAll, let line = keepsAllLine(formats) else { return nil }
        return line + (formats.count == 1 ? " To use it, cancel, choose \(formats[0]) and join again."
                                          : " To use one, cancel, choose it and join again.")
    }

    /// What the dialog says about the original when the job moves it to the Trash or replaces it.
    static func trashSentence(replaces: Bool, several: Bool = false) -> String {
        if several { return " Some of these jobs then move or replace the original, so the Trash would hold the only copy of those details." }
        return replaces
            ? " This job then replaces the original; the old file goes to the Trash, so the Trash would hold the only copy of these details."
            : " This job then moves the original to the Trash, so the Trash would hold the only copy of these details."
    }

    static let notAgreeable = "Some of these cannot be agreed to: the video itself would change."

    /// The words of the stopped-job review.
    static func reviewMessage(name: String, format: String, items: [LossItem], movesOriginal: Bool, replaces: Bool) -> String {
        let agreeable = items.allSatisfy(\.canBeAgreed)
        var message = "\"\(name)\" as \(format) stopped after the copy: the check found \(detailsWord(items.count)) that was "
            + "not shown before. Nothing was saved, and your original file is not changed.\n\n" + summary(items)
        if agreeable {
            if movesOriginal { message += "\nRun Again runs the job again." + trashSentence(replaces: replaces) }
        } else {
            message += "\n" + notAgreeable
            if !["MKV", "WEBM"].contains(format.uppercased()) { message += " Choosing MKV for this file may avoid this." }
        }
        message += "\nThe file is no longer in the list. To save it another way, add it again and choose another format."
        return message
    }

    /// The line the queue reports when it ends. A job stopped for review is not a finished job.
    static func queueResult(count: Int, failures: Int, reviews: Int) -> String {
        let finished = max(0, count - failures - reviews)
        var line = failures > 0 ? "\(failures) of \(count) jobs failed. See the log."
            : finished == 0 && reviews > 0 ? "No job finished." : "Finished \(finished) job(s)."
        if reviews > 0 { line += " \(reviews) stopped for details to review." }
        return line
    }

    /// The heading of one file in the list. The folder is added when another listed file has the same name.
    static func fileHeading(name: String, path: String, format: String, among paths: [String]) -> String {
        func last(_ path: String) -> String { URL(fileURLWithPath: path).lastPathComponent }
        func parent(_ path: String) -> String { URL(fileURLWithPath: path).deletingLastPathComponent().path }
        let same = paths.filter { last($0) == name }
        guard Set(same).count > 1 else { return "\(name) → \(format)" }
        let folders = same.map { URL(fileURLWithPath: parent($0)).lastPathComponent }
        let folder = folders.filter { $0 == URL(fileURLWithPath: parent(path)).lastPathComponent }.count > 1
            ? parent(path) : URL(fileURLWithPath: parent(path)).lastPathComponent
        return "\(name) (in \(folder)) → \(format)"
    }

    static func detailsWord(_ count: Int) -> String { count == 1 ? "1 detail" : "\(count) details" }

    /// "1 cannot be recovered · 1 affects playback or quality · 1 cosmetic", most serious first.
    static func summary(_ items: [LossItem]) -> String {
        LossSeverity.allCases.compactMap { level in
            let count = items.filter { $0.severity == level }.count
            return count == 0 ? nil : "\(count) \(level.inSentence)"
        }.joined(separator: " · ")
    }

    /// The line under a file in the list, such as "MP4 cannot keep 1 detail (affects playback or quality)."
    static func fileWarning(format: String, items: [LossItem]) -> String? {
        guard let worst = items.map(\.severity).min(by: { $0.rank < $1.rank }) else { return nil }
        let levels = Set(items.map(\.severity))
        let how = levels.count == 1 ? worst.inSentence : "most serious: \(worst.inSentence)"
        return "\(format) cannot keep \(detailsWord(items.count)) (\(how))."
    }

    /// Added to a waiting job's summary.
    static func agreedLine(_ count: Int) -> String { "Agreed: \(detailsWord(count)) not kept" }

    /// The whole line of an item, used by Copy List. It reads like the worker's own line in the Run Log.
    static func textOf(_ item: LossItem) -> String {
        let value = item.value.isEmpty ? "" : ": \(item.value)"
        let where_ = item.file.isEmpty ? "" : "\(item.file): "
        return "\(where_)\(item.trackLabel) — \(item.detail)\(value). \(item.effect) [\(item.severity.word)]"
    }

    /// What VoiceOver reads for one row, in this order: track, severity, detail, value, effect.
    static func spoken(_ item: LossItem) -> String {
        let value = item.value.isEmpty ? "" : ", \(item.value)"
        return "\(displayed(item.trackLabel).replacingOccurrences(of: " · ", with: ", ")). \(item.severity.word). "
            + "\(displayed(item.detail + value)). \(displayed(item.effect))"
    }

    static func listLabel(_ items: [LossItem]) -> String {
        "Details that cannot be kept, \(items.count) \(items.count == 1 ? "item" : "items")"
    }

    /// The text Copy List puts on the clipboard.
    static func copyText(title: String, message: String, items: [LossItem]) -> String {
        ([title, message, summary(items), ""] + sorted(items).map { "- " + textOf($0) }).joined(separator: "\n")
    }

    // MARK: Order and grouping

    /// Most serious first; within a level by file, then track; otherwise in the order given.
    static func sorted(_ items: [LossItem]) -> [LossItem] {
        items.enumerated().sorted {
            ($0.element.severity.rank, $0.element.file, $0.element.path, $0.element.track ?? 0, $0.offset)
                < ($1.element.severity.rank, $1.element.file, $1.element.path, $1.element.track ?? 0, $1.offset)
        }.map(\.element)
    }

    /// Rows grouped by file and then by track. A file heading is given only when the list holds two or more files.
    /// Files, and tracks inside a file, are ordered by their most serious row.
    static func sections(_ items: [LossItem], headings: [String: String] = [:]) -> [LossSection] {
        let ordered = sorted(items)
        let files = ordered.map(\.groupKey).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        return files.map { file in
            let mine = ordered.filter { $0.groupKey == file }
            let names = mine.map(\.trackLabel).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
            let groups = names.map { name in LossGroup(heading: name, items: mine.filter { $0.trackLabel == name }) }
            return LossSection(file: file, heading: files.count > 1 ? (headings[file] ?? mine[0].file) : nil, groups: groups)
        }
    }

    // MARK: Remembered choice and agreement

    static func onlyCosmetic(_ items: [LossItem]) -> Bool {
        !items.isEmpty && items.allSatisfy { $0.severity == .cosmetic }
    }

    /// The setting, and the checkbox that sets it, apply only when every row is cosmetic and the job leaves the
    /// original where it is. A job that moves or replaces the original always asks (D-113).
    static func mayRemember(_ items: [LossItem], movesOriginal: Bool) -> Bool {
        onlyCosmetic(items) && !movesOriginal && items.allSatisfy(\.canBeAgreed)
    }

    static func agreedBySetting(_ items: [LossItem], choice: String, movesOriginal: Bool) -> Bool {
        choice == continueAndList && mayRemember(items, movesOriginal: movesOriginal)
    }

    /// The same items with the Run Log line saying the setting agreed to them.
    static func markedAsAgreedBySetting(_ items: [LossItem]) -> [LossItem] {
        items.map { item in
            var marked = item
            marked.text = textOf(item) + " (agreed by your setting)"
            return marked
        }
    }

    /// Each id once, in order: what a job's approval holds.
    static func ids(_ items: [LossItem]) -> [String] {
        items.map(\.itemID).reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
    }

    /// Items as a JSON value for a join's `acceptedLossItems`.
    static func jsonObjects(_ items: [LossItem]) -> [Any] {
        guard let data = try? JSONEncoder().encode(items),
              let objects = try? JSONSerialization.jsonObject(with: data) as? [Any] else { return [] }
        return objects
    }

    /// The items a person may agree to lose: the ones the worker will accept an agreement to.
    static func agreeable(_ items: [LossItem]) -> [LossItem] { items.filter(\.canBeAgreed) }

    /// A saved job's arguments with more details agreed. Nil when the arguments are not a job the app wrote.
    static func jobAdding(_ items: [LossItem], to arguments: [String]) -> [String]? {
        guard let position = arguments.firstIndex(of: "--job"), arguments.indices.contains(position + 1),
              var job = (try? JSONSerialization.jsonObject(with: Data(arguments[position + 1].utf8))) as? [String: Any]
        else { return nil }
        let items = items.filter(\.canBeAgreed)
        let agreed = (job["accept_metadata_loss"] as? [String]) ?? []
        job["accept_metadata_loss"] = agreed + ids(items).filter { !agreed.contains($0) }
        let known = Set(((job["accept_losses"] as? [[String: Any]]) ?? []).compactMap { $0["id"] as? String })
        job["accept_losses"] = ((job["accept_losses"] as? [Any]) ?? [])
            + jsonObjects(items.filter { !known.contains($0.itemID) })
        guard let data = try? JSONSerialization.data(withJSONObject: job, options: [.sortedKeys]),
              let json = String(data: data, encoding: .utf8) else { return nil }
        var changed = arguments
        changed[position + 1] = json
        return changed
    }
}

// MARK: - The list in the dialog

/// The scrolling list of rows, with Copy List and, in the stopped-job review, Open Run Log.
struct LossListView: View {
    let items: [LossItem]
    let sections: [LossSection]
    let copyText: String
    var onOpenLog: (() -> Void)? = nil
    @State private var copied = false

    private func colour(_ level: LossSeverity) -> Color {
        switch level {
        case .unrecoverable: return .red
        case .playback: return .orange
        case .cosmetic: return .secondary
        }
    }

    private func row(_ item: LossItem) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Label(item.severity.word, systemImage: item.severity.symbol)
                    .font(.caption.bold())
                    .foregroundStyle(colour(item.severity))
                    .fixedSize()
                Text(LossNotice.displayed(item.detail + (item.value.isEmpty ? "" : ": \(item.value)")))
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(LossNotice.displayed(item.effect))
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.leading, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        // One element for the whole row, read in the order track, severity, detail, value, effect.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(LossNotice.spoken(item))
    }

    var body: some View {
        VStack(alignment: .trailing, spacing: 8) {
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(sections) { section in
                        if let heading = section.heading {
                            Text(LossNotice.displayed(heading)).font(.headline).padding(.top, 4)
                        }
                        ForEach(section.groups) { group in
                            Text(LossNotice.displayed(group.heading)).font(.subheadline.weight(.semibold))
                            ForEach(group.items) { row($0) }
                        }
                    }
                }
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(height: 250)
            .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
            .accessibilityLabel(LossNotice.listLabel(items))
            HStack {
                if let onOpenLog {
                    Button("Open Run Log", action: onOpenLog)
                        .accessibilityLabel("Open the Run Log folder")
                }
                Spacer()
                Button(copied ? "Copied" : "Copy List") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(copyText, forType: .string)
                    copied = true
                }
                .accessibilityLabel("Copy the list of details to the clipboard")
            }
        }
        .frame(width: 540)
    }
}

// MARK: - The dialog

/// The loss dialog: an alert with the list as its accessory view. No button is the default; Escape cancels.
/// Not run by any test.
@MainActor
enum LossDialog {
    enum Answer { case proceed, switchFormat, cancel }

    private static func alert(title: String, message: String, items: [LossItem], headings: [String: String],
                              onOpenLog: (() -> Void)? = nil) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        guard !items.isEmpty else { return alert }
        let list = LossListView(items: items, sections: LossNotice.sections(items, headings: headings),
                                copyText: LossNotice.copyText(title: title, message: message, items: items),
                                onOpenLog: onOpenLog)
        let host = NSHostingView(rootView: list)
        host.setFrameSize(host.fittingSize)
        alert.accessoryView = host
        return alert
    }

    /// Ask before going on without the details. `rememberOffered` shows the checkbox that sets the remembered
    /// choice; it is turned on only when the person goes on without them.
    static func ask(title: String, message: String, items: [LossItem], headings: [String: String],
                    proceedTitle: String? = "Continue Without Them", switchTitle: String?,
                    rememberOffered: Bool) -> (answer: Answer, remember: Bool) {
        let alert = alert(title: title, message: message, items: items, headings: headings)
        // No button to go on when something in the list can never be agreed to: only a change of format or Cancel.
        var order: [Answer] = []
        if let proceedTitle {
            alert.addButton(withTitle: proceedTitle)
            order.append(.proceed)
        }
        if let switchTitle {
            alert.addButton(withTitle: switchTitle)
            order.append(.switchFormat)
        }
        alert.addButton(withTitle: "Cancel")
        order.append(.cancel)
        for button in alert.buttons { button.keyEquivalent = "" }
        alert.buttons.last?.keyEquivalent = "\u{1b}"
        if rememberOffered {
            alert.showsSuppressionButton = true
            alert.suppressionButton?.title = "Don't ask again when only cosmetic details would be lost"
        }
        let index = alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
        let answer = order.indices.contains(index) ? order[index] : .cancel
        return (answer, rememberOffered && alert.suppressionButton?.state == .on)
    }

    /// Show a list that cannot be changed, from the file row's Review… button.
    static func review(title: String, message: String, items: [LossItem], headings: [String: String]) {
        let alert = alert(title: title, message: message, items: items, headings: headings)
        alert.addButton(withTitle: "OK")
        _ = alert.runModal()
    }

    /// A queued job stopped with details that were not on the agreed list. True means run it again without them.
    static func stoppedJob(message: String, items: [LossItem], canRunAgain: Bool, onOpenLog: @escaping () -> Void) -> Bool {
        let alert = alert(title: "A detail was not on the agreed list", message: message, items: items, headings: [:],
                          onOpenLog: onOpenLog)
        if canRunAgain { alert.addButton(withTitle: "Run Again Without Them") }
        alert.addButton(withTitle: "Close")
        for button in alert.buttons { button.keyEquivalent = "" }
        alert.buttons.last?.keyEquivalent = "\u{1b}"
        let answer = alert.runModal()
        return canRunAgain && answer == .alertFirstButtonReturn
    }
}
