// The "Generate Edition from Chapter Filter..." sheet: build an ordered chapter set (for example "Songs Only") by rules.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What this file is for: the person writes rules that pick chapters of one chapter set (names that hold a music note,
// a skip type, a depth, a length, ...), chooses how nested matches are treated, may force single chapters in or out,
// and watches a live preview table of what would play. Pressing Add puts the new ordered set into the chapter list as
// one Undo step. Nothing is written to the file until the person saves the chapters in the usual way (D-239, D-240).
//
// How it fits the project: the rules and the preview come from the Python worker (`--generate-edition`, see
// src/edition_filter.py and chapter_files.generate_job), so the app and the worker cannot disagree about which chapters
// match or how long the result plays. The job and reply types are in src/ChapterModel.swift (no window needed, so a test
// can run them). This file holds the window code only: the sheet, its model, the rule builder views and the saved presets.
// The editor opens the sheet from ChapterEditor.swift (the Edit menu and the right-click menu).
//
// Typed values (a depth, a length, a time) are applied when the box loses the keyboard, with the setting and the shared
// rule of D-237 (`TypedValueSetting`); Escape puts the old value back. The sheet is resizable and remembers its size (D-136).

// SwiftUI draws the sheet; AppKit is not needed beyond what SwiftUI brings, but Foundation holds UserDefaults and JSON.
import SwiftUI

// MARK: - Opening the sheet and adding the result

/// A request to open the sheet: which row was selected when it was asked for (so the sheet starts from that chapter set).
/// `Identifiable` lets SwiftUI show it as a sheet that is presented for an item.
struct EditionFilterOpening: Identifiable {
    // A fresh id for each request so SwiftUI treats each as a new sheet.
    let id = UUID()
    // The selected row, if any.
    var selection: ChapterPath?
}

/// What adding the generated set does to the list.
extension ChapterSession {
    /// Put a generated ordered set at the end of the list as ONE undo step, and select it.
    /// - Parameter edition: the set the worker built; its UIDs are already new and never reuse the source's (D-240).
    /// - Note: when the set is to be the default, the other sets lose that flag, because a file has one default set.
    func addGeneratedEdition(_ edition: ChapterEdition) {
        // The position the new set will have.
        let index = document.editions.count
        // One call to `change`, so Undo removes the set in one step and Redo brings it back.
        change("Generate Edition from Chapter Filter", select: .some(ChapterPath(edition: index))) { list in
            // A new default set takes the flag from the others.
            if edition.isDefault { for number in list.editions.indices { list.editions[number].isDefault = false } }
            // Append the set.
            list.editions.append(edition)
        }
    }
}

// MARK: - Saved presets

/// The presets the person saved, kept in the app's settings as JSON (D-239). The built-in "Songs" preset is not stored: it
/// is always there, so it can never be lost or edited by mistake.
enum EditionPresetStore {
    // The settings key the list of saved presets is stored under.
    static let key = "EditionFilterPresets"

    /// The saved presets, oldest first. An unreadable value gives an empty list rather than an error (nothing is lost: the
    /// bytes stay in the settings until the next save).
    /// - Parameter defaults: where the settings live (the app's standard settings unless a test passes its own).
    static func saved(in defaults: SettingsStore = UserDefaults.standard) -> [EditionPreset] {
        // The stored JSON bytes, if any.
        guard let data = defaults.object(forKey: key) as? Data else { return [] }
        // Decode; a failure means "none".
        return (try? JSONDecoder().decode([EditionPreset].self, from: data)) ?? []
    }

    /// Save the list, replacing the stored one.
    /// - Parameters:
    ///   - presets: the whole list to keep.
    ///   - defaults: where the settings live.
    static func store(_ presets: [EditionPreset], in defaults: SettingsStore = UserDefaults.standard) {
        // Encoding a list of plain values does not fail; a failure would simply keep the old list.
        guard let data = try? JSONEncoder().encode(presets) else { return }
        defaults.set(data, forKey: key)
    }
}

// MARK: - The model

/// The choice the person made for one chapter that the rules would otherwise decide.
enum EditionOverrideChoice: String, CaseIterable, Identifiable {
    // Let the rules decide.
    case follow
    // Always play it, whatever the rules say.
    case include
    // Never play it, nor anything inside it.
    case exclude
    // The raw text is the id.
    var id: String { rawValue }
    /// The words shown in the menu.
    var title: String {
        switch self {
        case .follow: return "Follow the rules"
        case .include: return "Always include"
        case .exclude: return "Always leave out"
        }
    }
}

/// One source chapter shown in the "choose chapters myself" list.
struct EditionSourceRow: Identifiable {
    // Where it is in the source set.
    let path: [Int]
    // Its unique id, used for the override.
    let uid: UInt64
    // Its name.
    let name: String
    // Its depth (1 is a top-level chapter), used to indent the row.
    let depth: Int
    // Path text as the row's identity.
    var id: String { "\(path)" }
}

/// The state of the sheet: the rules, the settings, the worker's latest answer, and the logic that asks for a new preview
/// a moment after the person stops changing things. `@MainActor` keeps everything on the main thread, which SwiftUI needs.
/// Side effects: starts the Python helper for each preview, and stops it when a newer request replaces it or it takes
/// longer than five seconds (the guard against a pattern that never finishes).
@MainActor
final class EditionFilterModel: ObservableObject {
    // How long a preview may take before it is stopped (the plan for #392, section 4.3).
    static let giveUpAfter: UInt64 = 5

    // The editor tab the set will be added to.
    let session: ChapterSession
    // The list as the worker will see it, with exact times (filled in by `prepare`).
    @Published private(set) var base: ChapterDocument?
    // Position of the chapter set the chapters are taken from.
    @Published var sourceIndex: Int
    // The rule tree being built.
    @Published var rule: EditionRule
    // "outermost" or "innermost".
    @Published var strategy = "outermost"
    // Cut unmatched inner parts out of a kept chapter.
    @Published var cutInner = false
    // The chapters the person chose by hand, by UID.
    @Published var overrides: [UInt64: EditionOverrideChoice] = [:]
    // The person agreed to worked-out ends.
    @Published var workedOutEnds = false
    // The play order the person dragged to, as source chapter UIDs (empty keeps time order).
    @Published var order: [UInt64] = []
    // The new set's name.
    @Published var nameText = "Songs Only"
    // The new set's name language.
    @Published var nameLanguage: String
    // Play the new set by default (off).
    @Published var makeDefault = false
    // The worker's latest answer for the current request.
    @Published private(set) var reply: EditionFilterReply?
    // True while a preview is being asked for.
    @Published private(set) var busy = false
    // True when `reply` answers the request as it is now (false while the person is still typing or the answer is on its way).
    @Published private(set) var current = false
    // A plain message when the preview could not be made (shown instead of the table).
    @Published private(set) var message = ""
    // The presets the person saved.
    @Published var saved: [EditionPreset] = EditionPresetStore.saved()

    // The waiting task that will ask for a preview, so a newer change can cancel it.
    private var waiting: Task<Void, Never>?
    // Counts requests; an answer for an older number is ignored.
    private var generation = 0
    // True when the five-second guard stopped the current request.
    private var timedOut = false

    /// Start from the selected row's chapter set, or the default set.
    /// - Parameters:
    ///   - session: the editor tab.
    ///   - selection: the row selected when the sheet was asked for.
    init(session: ChapterSession, selection: ChapterPath?) {
        self.session = session
        // The set to take chapters from: the selected one, else the default, else the first.
        let editions = session.document.editions
        sourceIndex = selection.map { min($0.edition, max(editions.count - 1, 0)) }
            ?? editions.firstIndex(where: { $0.isDefault }) ?? 0
        // The built-in preset is the starting point, as the plan says.
        rule = EditionPreset.songs().rules
        // Names are written in the language the editor already uses for new names.
        nameLanguage = session.mainLanguage
    }

    /// The request for the worker, made from what the person has chosen so far.
    var request: EditionFilterRequest {
        var made = EditionFilterRequest(rules: rule)
        made.source = sourceIndex
        made.strategy = strategy
        // Cutting only applies to "outermost" (the worker ignores it otherwise).
        made.cutInner = cutInner && strategy == "outermost"
        // Only the chapters the person chose; UIDs become text because JSON keys are text.
        made.overrides = Dictionary(uniqueKeysWithValues: overrides.compactMap { key, value in
            value == .follow ? nil : (String(key), value.rawValue)
        })
        made.workedOutEnds = workedOutEnds
        made.order = order.isEmpty ? nil : order
        made.names = nameText.isEmpty ? [] : [ChapterName(name: nameText, language: nameLanguage)]
        made.makeDefault = makeDefault
        return made
    }

    /// Check the list once so the worker gets exact times, then ask for the first preview.
    func prepare() async {
        // The same first step every bulk change takes (see `ChapterSession.runBulk`).
        guard let checked = await session.check() else {
            message = "The list could not be checked first."
            return
        }
        // Keep the checked list: it cannot change while this sheet is open.
        base = checked.document
        // Ask at once; nothing is being typed yet.
        refresh(after: 0)
    }

    /// Ask for a new preview after a short pause, replacing any request still waiting or running.
    /// - Parameter milliseconds: how long to wait for the person to stop changing things (400 like the checks); 0 asks now.
    func refresh(after milliseconds: UInt64 = 400) {
        // A newer change replaces the waiting request and stops a running one.
        waiting?.cancel()
        ChapterWorker.stop(owner: self)
        generation += 1
        let mine = generation
        // The answer on screen no longer matches what is chosen.
        current = false
        waiting = Task { [weak self] in
            // Wait; a cancelled sleep throws and `try?` ignores that.
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            // A newer request has taken over.
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            await self.ask(generation: mine)
        }
    }

    /// Run the worker once and keep its answer, unless a newer request has replaced this one.
    /// - Parameter generation: the request number; a stale one is dropped.
    private func ask(generation mine: Int) async {
        // Needs the checked list.
        guard let base else { return }
        busy = true
        timedOut = false
        message = ""
        // The job: the list, the request, and the file so the worker reads its exact length (F5 of #392).
        let job = EditionFilterJob(document: base, request: request, source: session.source.path, duration: session.info?.duration)
        // The five-second guard: a pattern that takes longer is stopped, and the person is told why.
        let guardTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: EditionFilterModel.giveUpAfter * 1_000_000_000)
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            self.timedOut = true
            ChapterWorker.stop(owner: self)
        }
        do {
            // Ask the worker; `owner: self` lets this model stop its own runs without touching the editor's other work.
            let answer = try await ChapterWorker.call(EditionFilterReply.self, script: session.script,
                                                      mode: "--generate-edition", job: job, owner: self)
            // A newer request has taken over: this answer is for something no longer chosen.
            if mine == generation { reply = answer; current = true }
        } catch {
            // Only the newest request may report.
            if mine == generation {
                reply = nil
                message = timedOut ? "This pattern took too long (over \(Self.giveUpAfter) seconds), so the preview was stopped. Try a shorter or simpler pattern."
                                   : error.localizedDescription
            }
        }
        guardTask.cancel()
        if mine == generation { busy = false }
    }

    /// Stop any waiting or running request (the sheet is closing).
    func stop() {
        waiting?.cancel()
        // A bumped number makes every late answer stale.
        generation += 1
        ChapterWorker.stop(owner: self)
    }

    // MARK: Source chapters

    /// The chapters of the source set, flattened with their depths, for the "choose chapters myself" list.
    var sourceRows: [EditionSourceRow] {
        // Needs the checked list and a real set.
        guard let base, base.editions.indices.contains(sourceIndex) else { return [] }
        var rows: [EditionSourceRow] = []
        // Parents come before their children, as in the editor's tree.
        func visit(_ list: [Chapter], _ path: [Int]) {
            for (position, chapter) in list.enumerated() {
                let here = path + [position]
                rows.append(EditionSourceRow(path: here, uid: chapter.uid, name: chapter.firstName.isEmpty ? "(no name)" : chapter.firstName, depth: here.count))
                visit(chapter.children, here)
            }
        }
        visit(base.editions[sourceIndex].chapters, [])
        return rows
    }

    /// The UID of the source chapter at a path.
    /// - Parameter path: positions at each level of the source set.
    func uid(ofSourceAt path: [Int]) -> UInt64? {
        sourceRows.first { $0.path == path }?.uid
    }

    /// What the preview says about a source chapter, in plain words.
    /// - Parameter path: positions in the source set.
    func status(ofSourceAt path: [Int]) -> String {
        guard let reply else { return "" }
        if reply.preview.rows.contains(where: { $0.path == path }) { return "plays" }
        if reply.preview.notAdded.contains(where: { $0.path == path }) { return "matched, not added" }
        return "left out"
    }

    // MARK: Presets

    /// Load a preset's rules and strategy into the sheet. The person's hand-chosen chapters and names are kept.
    /// - Parameter preset: the preset to load.
    func load(_ preset: EditionPreset) {
        rule = preset.rules
        strategy = preset.strategy
        cutInner = preset.cutInner
    }

    /// Save the current rules and strategy as a preset under a name.
    /// - Parameter title: the name; an empty name is ignored. A preset with the same name is replaced.
    func savePreset(named title: String) {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        saved.removeAll { $0.title == trimmed }
        saved.append(EditionPreset(title: trimmed, rules: rule, strategy: strategy, cutInner: cutInner))
        EditionPresetStore.store(saved)
    }

    /// Forget a saved preset.
    /// - Parameter preset: the preset to delete.
    func delete(_ preset: EditionPreset) {
        saved.removeAll { $0.title == preset.title }
        EditionPresetStore.store(saved)
    }

    // MARK: Order

    /// Move rows of the preview, which sets the play order (the person's drag, or the Move buttons).
    /// - Parameters:
    ///   - from: the rows to move.
    ///   - to: the position to move them to, as `onMove` gives it.
    func moveRows(from: IndexSet, to: Int) {
        // Needs the current rows.
        guard let rows = reply?.preview.rows else { return }
        // The source chapter UIDs in the order now shown.
        var uids = rows.compactMap { uid(ofSourceAt: $0.path) }
        // The two lists have the same length unless a row's chapter vanished; then do nothing.
        guard uids.count == rows.count else { return }
        // SwiftUI's own array move.
        uids.move(fromOffsets: from, toOffset: to)
        order = uids
    }

    /// Put the play order back to time order.
    func resetOrder() { order = [] }
}

// MARK: - A typed value that applies when the box loses the keyboard

/// A small text box for a value that must be checked before it is kept (a depth, a length, a time). It applies what was
/// typed on Return, and, with the setting on (the default), when the box loses the keyboard (D-237); Escape puts the old
/// value back. A refused value keeps what was typed and shows why.
private struct EditionTypedField: View {
    // The box's label, also read by VoiceOver.
    let title: String
    // The stored value as text.
    let text: String
    // The grey hint shown when the box is empty.
    var prompt = ""
    // The sentence shown after a refused value.
    var invalid = "That is not a valid value."
    // Called with the typed text; returns false when it is refused.
    let commit: (String) -> Bool

    // What the person is typing; separate from `text` so half-typed values are never stored.
    @State private var draft = ""
    // True after a refused entry.
    @State private var bad = false
    // Whether the box has the keyboard.
    @FocusState private var focused: Bool
    // The shared setting of D-237.
    @AppStorage(TypedValueSetting.applyOnFocusLossKey) private var applyOnFocusLoss = TypedValueSetting.applyOnFocusLossDefault

    // The one way a value is applied, for Return and for losing the keyboard alike.
    private func submit() { bad = !commit(draft) }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            TextField(title, text: $draft, prompt: Text(prompt))
                .textFieldStyle(.roundedBorder)
                .monospacedDigit()
                .focused($focused)
                // Return applies the value.
                .onSubmit { submit() }
                // Escape drops the edit and shows the stored value again.
                .onExitCommand { draft = text; bad = false }
                .accessibilityLabel(title)
            // A refused entry says so, in plain words, in red.
            if bad { Label(invalid, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(.red) }
        }
        // Show the stored value when the view appears.
        .onAppear { draft = text }
        // When the stored value changes, show it unless the person is typing.
        .onChange(of: text) { new in if !focused { draft = new }; bad = false }
        // When the box loses the keyboard, apply or drop what was typed, as the setting says.
        .onChange(of: focused) { now in
            guard !now else { return }
            switch TypedValueSetting.onFocusLoss(typed: draft, stored: text, setting: applyOnFocusLoss) {
            case .apply: submit()
            case .revert: draft = text; bad = false
            case .nothing: break
            }
        }
        // Leaving while the box still has the keyboard applies the edit, so it is not lost.
        .onDisappear { if focused, applyOnFocusLoss, draft != text { submit() } }
    }
}

// MARK: - The rule builder

/// A group of rules (all of, any of, none of), with its items and the buttons to add more. Groups nest.
private struct EditionRuleGroupView: View {
    // The group being edited; the binding changes the model's rule tree in place.
    @Binding var rule: EditionRule
    // Called to remove this group from its parent; nil for the top group, which cannot be removed.
    var remove: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                // How the items are joined, in plain words.
                Picker("Chapter must match", selection: Binding(get: { rule.combine ?? .all }, set: { rule.combine = $0 })) {
                    Text("all of these").tag(EditionRule.Combine.all)
                    Text("any of these").tag(EditionRule.Combine.any)
                    Text("none of these").tag(EditionRule.Combine.not)
                }
                .help("All of these: a chapter is chosen only when every rule below is true (and). Any of these: one true rule is enough (or). None of these: a chapter is chosen only when no rule below is true (not).")
                .accessibilityLabel("How the rules in this group are combined")
                Spacer()
                if let remove {
                    Button { remove() } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.borderless)
                        .help("Remove this group and the rules in it.")
                        .accessibilityLabel("Remove this group")
                }
            }
            // Each item is a condition row or a nested group.
            ForEach($rule.items) { $item in
                if item.combine != nil {
                    EditionRuleGroupView(rule: $item) { rule.items.removeAll { $0.id == item.id } }
                        .padding(.leading, 12)
                } else {
                    EditionConditionRow(rule: $item) { rule.items.removeAll { $0.id == item.id } }
                        .padding(.leading, 12)
                }
            }
            HStack {
                Button("Add Rule") { rule.items.append(EditionRule(kind: .name)) }
                    .help("Add one test of a chapter, such as its name or its length.")
                Button("Add Group") { rule.items.append(EditionRule(group: .any)) }
                    .help("Add a group that joins its own rules with all of, any of or none of. Use it to combine rules in more than one way.")
            }
            .padding(.leading, 12)
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.08)))
    }
}

/// One condition: what to look at, how to compare, and with what.
private struct EditionConditionRow: View {
    // The condition being edited.
    @Binding var rule: EditionRule
    // Called to remove this condition.
    let remove: () -> Void

    /// The start range's limits as text ("" for no limit).
    private func limit(_ value: Int64?) -> String { value.map { ChapterClock.shown($0) } ?? "" }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .top) {
                // What the condition looks at. Changing it picks a test that kind offers, so the row is never one the worker refuses.
                Picker("Look at", selection: Binding(get: { rule.kind }, set: { kind in
                    var changed = EditionRule(kind: kind)
                    changed.id = rule.id
                    // Keep the typed text when moving between name tests; other kinds start fresh.
                    if kind == .name { changed.text = rule.text }
                    rule = changed
                })) {
                    Text("Name").tag(EditionRule.Kind.name)
                    Text("Skip type").tag(EditionRule.Kind.skipType)
                    Text("Depth").tag(EditionRule.Kind.depth)
                    Text("Length").tag(EditionRule.Kind.length)
                    Text("Hidden").tag(EditionRule.Kind.hidden)
                    Text("Enabled").tag(EditionRule.Kind.enabled)
                    Text("Starts between").tag(EditionRule.Kind.start)
                }
                .labelsHidden()
                .fixedSize()
                .help("What to test. Name: the chapter's title. Skip type: the label that tells players what a chapter is (opening credits, recap...). Depth: 1 is a top-level chapter, 2 is a sub-chapter of one, and so on. Length: how long the chapter lasts. Hidden and Enabled: the chapter's two flags. Starts between: where in the file the chapter begins.")
                .accessibilityLabel("What the rule looks at")
                // The comparison, for the kinds that have a choice.
                let operations = EditionRule.operations(for: rule.kind)
                if !operations.isEmpty {
                    Picker("Test", selection: $rule.op) {
                        ForEach(operations, id: \.op) { Text($0.title).tag($0.op) }
                    }
                    .labelsHidden()
                    .fixedSize()
                    .help("How to compare. \"Matches the pattern\" reads the text as a regular expression: a short code for text shapes, such as ^Song [0-9]+ for \"Song 1\", \"Song 22\". A pattern can be up to 200 characters.")
                    .accessibilityLabel("How the rule compares")
                }
                value
                Spacer(minLength: 0)
                Button { remove() } label: { Image(systemName: "minus.circle") }
                    .buttonStyle(.borderless)
                    .help("Remove this rule.")
                    .accessibilityLabel("Remove this rule")
            }
            // Extras of a name rule: capitals and languages.
            if rule.kind == .name {
                HStack {
                    Toggle("Match capitals", isOn: $rule.caseSensitive)
                        .help("Off: \"song\" also matches \"Song\". On: capital and small letters must match exactly.")
                    TextField("Languages (optional)", text: Binding(get: { rule.languages.joined(separator: ", ") },
                                                                   set: { rule.languages = $0.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty } }),
                              prompt: Text("any language"))
                        .textFieldStyle(.roundedBorder)
                        .help("Only look at names written in these languages, as tags such as en or fr, separated by commas. Empty means every name of the chapter, in any language.")
                        .accessibilityLabel("Languages the name rule looks at")
                }
                .font(.callout)
                .padding(.leading, 4)
            }
        }
    }

    /// The value part of the row, which depends on the kind.
    @ViewBuilder private var value: some View {
        switch rule.kind {
        case .name:
            TextField("Text", text: $rule.text, prompt: Text(rule.op == "regex" ? "pattern" : "text"))
                .textFieldStyle(.roundedBorder)
                .frame(minWidth: 120)
                .help(rule.op == "regex" ? "The pattern to look for (Python regular expression, up to 200 characters)." : "The text to look for in the chapter's name. Accents and letter forms are compared after Unicode NFC normalisation, so the same letter typed two ways still matches.")
                .accessibilityLabel("Text the name is tested against")
        case .skipType:
            Picker("Skip type", selection: $rule.number) {
                ForEach(EditionRule.skipTypes, id: \.number) { Text($0.title).tag($0.number) }
            }
            .labelsHidden()
            .fixedSize()
            .help("The label a chapter can carry so players can offer to skip it (Matroska's ChapterSkipType).")
            .accessibilityLabel("Skip type")
        case .depth:
            EditionTypedField(title: "Depth", text: String(rule.number), prompt: "1", invalid: "Use a whole number, 1 or more.") { typed in
                guard let number = Int64(typed.trimmingCharacters(in: .whitespaces)), number >= 1 else { return false }
                rule.number = number
                return true
            }
            .frame(width: 70)
            .help("1 is a top-level chapter, 2 a sub-chapter inside one, and so on.")
        case .length:
            EditionTypedField(title: "Length", text: ChapterClock.shown(rule.number), prompt: "0:01:00.000000000",
                              invalid: "Use hours:minutes:seconds, with up to nine decimal places, such as 0:01:00.5.") { typed in
                guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                rule.number = nanoseconds
                return true
            }
            .frame(width: 160)
            .help("How long the chapter lasts, as hours:minutes:seconds with up to nine decimal places. A chapter with no end has no known length and never matches.")
        case .hidden, .enabled:
            Picker("Value", selection: $rule.flag) {
                Text(rule.kind == .hidden ? "is hidden" : "is enabled").tag(true)
                Text(rule.kind == .hidden ? "is not hidden" : "is not enabled").tag(false)
            }
            .labelsHidden()
            .fixedSize()
            .help(rule.kind == .hidden ? "A hidden chapter does not show in a player's chapter menu." : "A disabled chapter is switched off in the chapter list (some players still play it).")
            .accessibilityLabel("Wanted value")
        case .start:
            HStack {
                EditionTypedField(title: "From", text: limit(rule.from), prompt: "from start", invalid: "Use hours:minutes:seconds, with up to nine decimal places, or leave empty.") { typed in
                    if typed.trimmingCharacters(in: .whitespaces).isEmpty { rule.from = nil; return true }
                    guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                    rule.from = nanoseconds
                    return true
                }
                .frame(width: 150)
                Text("to")
                EditionTypedField(title: "Up to", text: limit(rule.to), prompt: "to end", invalid: "Use hours:minutes:seconds, with up to nine decimal places, or leave empty.") { typed in
                    if typed.trimmingCharacters(in: .whitespaces).isEmpty { rule.to = nil; return true }
                    guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                    rule.to = nanoseconds
                    return true
                }
                .frame(width: 150)
            }
            .help("The chapter's start must be at or after the first time and before the second. Leave one empty for no limit on that side.")
        }
    }
}

// MARK: - The sheet

/// The sheet itself: settings on the left, the live preview on the right, Cancel and Add at the bottom.
struct EditionFilterSheet: View {
    // The editor tab the set will be added to.
    @ObservedObject var session: ChapterSession
    // Closes the sheet.
    let close: () -> Void
    // The sheet's state and worker calls.
    @StateObject private var model: EditionFilterModel
    // The name box for a saved preset, shown when the person chooses "Save Rules as Preset...".
    @State private var presetName = ""
    // True while the preset-name box is open.
    @State private var namingPreset = false
    // The row picked in the preview, for the Move buttons.
    @State private var picked: Int?

    /// - Parameters:
    ///   - session: the editor tab.
    ///   - opening: the request that opened the sheet (its selection picks the starting set).
    ///   - close: called to close the sheet.
    init(session: ChapterSession, opening: EditionFilterOpening, close: @escaping () -> Void) {
        self.session = session
        self.close = close
        _model = StateObject(wrappedValue: EditionFilterModel(session: session, selection: opening.selection))
    }

    // True when Add can be pressed: an answer for what is chosen now, with a set and no error.
    private var canAdd: Bool {
        guard model.current, let reply = model.reply, reply.edition != nil, !reply.preview.rows.isEmpty else { return false }
        return !reply.problems.contains { $0.isError }
    }

    private func add() {
        // The set exactly as the preview showed it.
        guard canAdd, let edition = model.reply?.edition else { return }
        session.addGeneratedEdition(edition)
        model.stop()
        close()
    }

    private func cancel() {
        model.stop()
        close()
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top, spacing: 0) {
                ScrollView { settings.padding(14) }
                    .frame(minWidth: 400, idealWidth: 460, maxWidth: 560)
                Divider()
                previewPane.padding(14).frame(minWidth: 480, maxWidth: .infinity)
            }
            Divider()
            HStack {
                if model.busy { ProgressView().controlSize(.small) }
                Text(model.busy ? "Working out the preview..." : (model.current ? "" : "Waiting for you to stop typing..."))
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Cancel", action: cancel).keyboardShortcut(.cancelAction)
                    .help("Close without adding anything.")
                Button("Add Edition", action: add).keyboardShortcut(.defaultAction).disabled(!canAdd)
                    .help("Add the new ordered chapter set to the list as one step you can undo. Nothing is written to the file until you save the chapters.")
            }
            .padding(12)
        }
        .resizableSheet(minWidth: 960, minHeight: 640, idealWidth: 1100, idealHeight: 740, autosaveName: "editionFilter", screenShare: 0.8)
        // Check the list once, then show the first preview.
        .task { await model.prepare() }
        // Ask for a new preview a moment after anything the worker needs to know about changes.
        .onChange(of: model.request) { _ in model.refresh() }
        // The sheet going away stops a running request.
        .onDisappear { model.stop() }
        .alert("Save These Rules as a Preset", isPresented: $namingPreset) {
            TextField("Preset name", text: $presetName)
            Button("Save") { model.savePreset(named: presetName); presetName = "" }
            Button("Cancel", role: .cancel) { presetName = "" }
        } message: {
            Text("The rules and the way nested chapters are treated are kept in the app's settings, so you can load them again for any file.")
        }
    }

    // MARK: Settings column

    private var settings: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Generate Edition from Chapter Filter").font(.headline)
            Text("Makes a new ordered chapter set that plays only the chapters your rules choose, such as the songs of a concert. The original chapters are not changed.")
                .font(.callout).foregroundStyle(.secondary)
                .help("An edition is Matroska's word for a chapter set. An ordered edition plays its chapters one after another in the order listed, so a player can skip everything else.")

            // Which chapter set to take chapters from.
            if let base = model.base, base.editions.count > 1 {
                Picker("Take chapters from", selection: $model.sourceIndex) {
                    ForEach(base.editions.indices, id: \.self) { number in
                        Text(session.displayName(ChapterPath(edition: number))).tag(number)
                    }
                }
                .help("The chapter set whose chapters are tested by the rules.")
            }

            // Presets.
            HStack {
                Menu("Preset") {
                    Button("Songs \u{266B}") { model.load(EditionPreset.songs()) }
                        .help("Chapters whose name contains the music note \u{266B}, in any language. A chapter inside a matched chapter is not played twice.")
                    Button("Songs \u{266B} \u{266A} \u{1F3B5} (all three note symbols)") { model.load(EditionPreset.songs(extraSymbols: true)) }
                    if !model.saved.isEmpty { Divider() }
                    ForEach(model.saved, id: \.title) { preset in
                        Button(preset.title) { model.load(preset) }
                    }
                    Divider()
                    Button("Save Rules as Preset...") { namingPreset = true }
                    if !model.saved.isEmpty {
                        Menu("Delete a Preset") {
                            ForEach(model.saved, id: \.title) { preset in Button(preset.title) { model.delete(preset) } }
                        }
                    }
                }
                .help("Load a ready-made set of rules, or one you saved.")
                .accessibilityLabel("Presets")
                Spacer()
            }

            // The rule builder.
            Text("Rules").font(.subheadline.bold())
            EditionRuleGroupView(rule: $model.rule)

            // The hierarchy strategy.
            Text("When a chosen chapter is inside another chosen chapter").font(.subheadline.bold())
            Picker("Strategy", selection: $model.strategy) {
                Text("Play the outer one once").tag("outermost")
                Text("Play only the inner ones").tag("innermost")
            }
            .pickerStyle(.radioGroup)
            .labelsHidden()
            .help("Outer one once (the safe default): a chosen chapter plays its whole range once, and chosen chapters inside it are not played again. Only the inner ones: a chosen chapter that has chosen chapters inside it is replaced by those, so the rest of the outer chapter is left out.")
            .accessibilityLabel("How nested chapters are treated")
            Toggle("Leave out the parts inside that do not match", isOn: $model.cutInner)
                .disabled(model.strategy != "outermost")
                .help("Only with \"Play the outer one once\": cut the inner sub-chapters that do not match (and hold nothing that does) out of the kept chapter. The chapter may then become several ranges, named \"Name (part 1)\", \"Name (part 2)\".")

            // Hand-chosen chapters.
            DisclosureGroup("Choose chapters myself (\(model.overrides.values.filter { $0 != .follow }.count))") {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(model.sourceRows) { row in
                        HStack {
                            Text(row.name).lineLimit(1).padding(.leading, CGFloat(row.depth - 1) * 12)
                            Spacer()
                            Text(model.status(ofSourceAt: row.path)).font(.caption).foregroundStyle(.secondary)
                            Picker("Choice for \(row.name)", selection: Binding(get: { model.overrides[row.uid] ?? .follow },
                                                                              set: { model.overrides[row.uid] = $0 })) {
                                ForEach(EditionOverrideChoice.allCases) { Text($0.title).tag($0) }
                            }
                            .labelsHidden().fixedSize()
                            .help("Follow the rules: the rules decide. Always include: play it whatever the rules say. Always leave out: never play it, nor anything inside it.")
                        }
                    }
                }
                .padding(.top, 4)
            }

            // Missing ends.
            Toggle("Work out missing end times", isOn: $model.workedOutEnds)
                .help("A chapter with no end time cannot be played as a range. Off (the safe default): such a chapter stops the preview and is named. On: its end is taken from the next chapter at the same level, else the end of the chapter it is inside, else the end of the file. Each worked-out end is marked in the preview.")

            // The new set's name and options.
            Text("The new edition").font(.subheadline.bold())
            TextField("Name", text: $model.nameText)
                .textFieldStyle(.roundedBorder)
                .help("The title of the new chapter set, as players show it in their chapter-set menu.")
                .accessibilityLabel("Name of the new edition")
            HStack {
                Text("Language of the name")
                LanguageTagField(language: $model.nameLanguage)
            }
            Toggle("Play this edition by default", isOn: $model.makeDefault)
                .help("Off (the safe default): the file plays as before, and a player offers the new set in its menu. On: the new set becomes the one players use unless the viewer picks another.")
        }
    }

    // MARK: Preview column

    private var previewPane: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Preview").font(.headline)
            if !model.message.isEmpty {
                Label(model.message, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout)
            }
            if let reply = model.reply {
                // The totals line.
                let totals = reply.preview.totals
                Text("\(totals.count) chapters, plays \(ChapterClock.shown(totals.length)) of \(ChapterClock.shown(totals.sourceLength)); \(ChapterClock.shown(totals.difference)) left out.")
                    .font(.callout)
                    .help("The new set plays this many chapters for this long (exact to the nanosecond in the file). The second time is the length of the chapter set it was taken from.")
                    .accessibilityLabel("Totals: \(totals.count) chapters, \(ChapterClock.shown(totals.length)) of \(ChapterClock.shown(totals.sourceLength))")
                // The problems the worker found.
                ForEach(reply.problems) { problem in
                    Label(problem.message, systemImage: problem.isError ? "xmark.octagon.fill" : "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(problem.isError ? .red : .orange)
                }
                // The table.
                HStack(spacing: 0) {
                    Text("#").frame(width: 28, alignment: .leading)
                    Text("Name").frame(maxWidth: .infinity, alignment: .leading)
                    Text("From").frame(width: 148, alignment: .leading)
                    Text("To").frame(width: 148, alignment: .leading)
                    Text("Length").frame(width: 148, alignment: .leading)
                    Text("Plays at").frame(width: 148, alignment: .leading)
                }
                .font(.caption.bold()).foregroundStyle(.secondary)
                .padding(.horizontal, 10)
                .help("From and To: where the part is in the original file. Length: how long it lasts. Plays at: where it starts on the new set's own clock, which counts only the parts that play.")
                .accessibilityHidden(true)
                List(selection: $picked) {
                    ForEach(reply.preview.rows) { row in
                        HStack(spacing: 0) {
                            Text("\(row.order)").frame(width: 28, alignment: .leading)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(row.name).lineLimit(1)
                                Text(row.reasons.joined(separator: "; ")).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Text(ChapterClock.shown(row.sourceStart)).frame(width: 148, alignment: .leading)
                            Text(ChapterClock.shown(row.sourceEnd)).frame(width: 148, alignment: .leading)
                            Text(ChapterClock.shown(row.length)).frame(width: 148, alignment: .leading)
                            Text(ChapterClock.shown(row.virtualStart)).frame(width: 148, alignment: .leading)
                        }
                        .font(.callout.monospacedDigit())
                        .tag(row.order)
                        .help(row.reasons.joined(separator: "; "))
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("Number \(row.order), \(row.name), from \(ChapterClock.shown(row.sourceStart)) to \(ChapterClock.shown(row.sourceEnd)), \(ChapterClock.shown(row.length)) long, plays at \(ChapterClock.shown(row.virtualStart)). \(row.reasons.joined(separator: ". "))")
                    }
                    .onMove { from, to in model.moveRows(from: from, to: to) }
                }
                .frame(minHeight: 160)
                .accessibilityLabel("Chapters that would play, in play order")
                // Move buttons, for people who do not drag.
                HStack {
                    Button("Move Up") { if let current = picked { model.moveRows(from: IndexSet(integer: current - 1), to: current - 2); picked = current - 1 } }
                        .disabled((picked ?? 1) <= 1)
                        .help("Play the picked row earlier. The order you set stays when you change the rules.")
                    Button("Move Down") { if let current = picked { model.moveRows(from: IndexSet(integer: current - 1), to: current + 1); picked = current + 1 } }
                        .disabled(picked == nil || picked! >= reply.preview.rows.count)
                        .help("Play the picked row later.")
                    Button("Back to Time Order") { model.resetOrder() }
                        .disabled(model.order.isEmpty)
                        .help("Forget the order you set and play the chapters in the order they appear in the file.")
                }
                // What was merged, matched but not added, and left out.
                if !reply.preview.merged.isEmpty {
                    DisclosureGroup("Merged ranges (\(reply.preview.merged.count))") {
                        VStack(alignment: .leading) { ForEach(reply.preview.merged, id: \.self) { Text($0).font(.caption) } }
                    }
                    .help("Chosen chapters whose ranges overlap are joined into one range, so no part of the file plays twice by accident.")
                }
                if !reply.preview.notAdded.isEmpty {
                    DisclosureGroup("Matched but not added (\(reply.preview.notAdded.count))") {
                        VStack(alignment: .leading) { ForEach(reply.preview.notAdded) { Text("\($0.name): \($0.reason)").font(.caption) } }
                    }
                    .help("Chapters the rules chose that are not in the new set, with the reason.")
                }
                if !reply.preview.leftOut.isEmpty {
                    DisclosureGroup("Left out (\(reply.preview.leftOut.count))") {
                        VStack(alignment: .leading) { ForEach(reply.preview.leftOut) { Text($0.name).font(.caption) } }
                    }
                    .help("Chapters the rules did not choose.")
                }
            } else if model.message.isEmpty {
                Spacer()
                Text("The preview appears here.").foregroundStyle(.secondary)
                Spacer()
            } else {
                Spacer()
            }
        }
    }
}
