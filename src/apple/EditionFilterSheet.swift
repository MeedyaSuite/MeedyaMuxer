// The "Generate Edition from Chapter Filter..." sheet: build an ordered chapter set (for example "Songs Only") by rules.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What this file is for: the person writes rules that pick chapters of one chapter set (names that hold a music note,
// a skip type, a depth, a length, ...), chooses how nested matches are treated, may force single chapters in or out,
// and watches a live preview table of what would play. Pressing Add puts the new ordered set into the chapter list as
// one Undo step. Nothing is written to the file until the person saves the chapters in the usual way (D-239, D-240).
//
// How it fits the project: the rules and the preview come from the Python worker (`--generate-edition`, see
// src/engine/edition_filter.py and chapter_files.generate_job), so the app and the worker cannot disagree about which chapters
// match or how long the result plays. The job and reply types are in src/apple/ChapterModel.swift (no window needed, so a test
// can run them). This file holds the window code only: the sheet, its model, the rule builder views and the saved presets.
// The editor opens the sheet from ChapterEditor.swift (the Edit menu and the right-click menu).
//
// Typed values (a depth, a length, a time) are applied when the box loses the keyboard, with the setting and the shared
// rule of D-237 (`TypedValueSetting`); Escape puts the old value back. The sheet is resizable and remembers its size (D-136).

// SwiftUI draws the sheet; AppKit is not needed beyond what SwiftUI brings, but Foundation holds UserDefaults and JSON.
// SwiftUI supplies View, State, Sheet and the other drawing types used below; UserDefaults comes through it from Foundation.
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
        // Write the encoded presets to the settings under the preset key; set(_:forKey:) replaces any earlier value.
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
        // The title of each choice is fixed text, so a switch over self gives one phrase per case.
        switch self {
        case .follow: return "Follow the rules" // menu text for letting the rules decide
        case .include: return "Always include" // menu text for forcing the chapter into the result
        case .exclude: return "Always leave out" // menu text for removing the chapter and everything inside it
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
        self.session = session // keep the tab so the sheet can read its list, play state and worker script later
        // The set to take chapters from: the selected one, else the default, else the first.
        let editions = session.document.editions
        // Start with the selected row's set; min/max keep the index inside the list even if the selection is stale or the list is empty.
        sourceIndex = selection.map { min($0.edition, max(editions.count - 1, 0)) }
            // Otherwise use the default set's index, otherwise the first set (0).
            ?? editions.firstIndex(where: { $0.isDefault }) ?? 0
        // The built-in preset is the starting point, as the plan says.
        rule = EditionPreset.songs().rules
        // Names are written in the language the editor already uses for new names.
        nameLanguage = session.mainLanguage
    }

    /// The request for the worker, made from what the person has chosen so far.
    var request: EditionFilterRequest {
        var made = EditionFilterRequest(rules: rule) // start from the rule tree being built
        made.source = sourceIndex // which chapter set the chapters are taken from
        made.strategy = strategy // "outermost" or "innermost": how nested matches are treated
        // Cutting only applies to "outermost" (the worker ignores it otherwise).
        made.cutInner = cutInner && strategy == "outermost"
        // Only the chapters the person chose; UIDs become text because JSON keys are text.
        made.overrides = Dictionary(uniqueKeysWithValues: overrides.compactMap { key, value in
            value == .follow ? nil : (String(key), value.rawValue)
        })
        made.workedOutEnds = workedOutEnds // only true when the person agreed to ends worked out by the worker
        made.order = order.isEmpty ? nil : order // nil means "keep time order"
        // The new set's names: none when the box is empty, otherwise one name in the chosen language.
        made.names = nameText.isEmpty ? [] : [ChapterName(name: nameText, language: nameLanguage)]
        made.makeDefault = makeDefault // request that the new set plays by default
        return made // the finished request, sent to the worker as JSON
    }

    /// Check the list once so the worker gets exact times, then ask for the first preview.
    func prepare() async {
        // The same first step every bulk change takes (see `ChapterSession.runBulk`).
        guard let checked = await session.check() else {
            message = "The list could not be checked first." // shown in place of the table; the sheet stays open so the person can retry
            return // nothing more to do: no preview can be asked for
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
        ChapterWorker.stop(owner: self) // stop any run this model started, so an old request cannot answer after the newer one
        generation += 1 // bump the request number: any answer carrying an older number is now stale
        let mine = generation // remember this request's number to compare when its answer arrives
        // The answer on screen no longer matches what is chosen.
        current = false
        // Wait the pause, then ask; a Task is Swift's unit of async work and [weak self] stops it keeping a closed sheet alive.
        waiting = Task { [weak self] in
            // Wait; a cancelled sleep throws and `try?` ignores that.
            if milliseconds > 0 { try? await Task.sleep(nanoseconds: milliseconds * 1_000_000) }
            // A newer request has taken over.
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            // Run the request on the main actor; ask() drops the answer if a newer request has replaced this one.
            await self.ask(generation: mine)
        }
    }

    /// Run the worker once and keep its answer, unless a newer request has replaced this one.
    /// - Parameter generation: the request number; a stale one is dropped.
    private func ask(generation mine: Int) async {
        // Needs the checked list.
        guard let base else { return }
        busy = true // show the spinner/progress state
        timedOut = false // forget a timeout from the previous request
        message = "" // clear the old error message
        // The job: the list, the request, and the file so the worker reads its exact length (F5 of #392).
        let job = EditionFilterJob(document: base, request: request, source: session.source.path, duration: session.info?.duration)
        // The five-second guard: a pattern that takes longer is stopped, and the person is told why.
        let guardTask = Task { [weak self] in
            // Sleep for the guard time; a cancelled sleep throws, and try? discards that.
            try? await Task.sleep(nanoseconds: EditionFilterModel.giveUpAfter * 1_000_000_000)
            // Do nothing if the request finished (guardTask was cancelled) or a newer one replaced it.
            guard !Task.isCancelled, let self, mine == self.generation else { return }
            self.timedOut = true // remember that the guard, not the worker, ended the request, so the message can say so
            ChapterWorker.stop(owner: self) // stop the worker process that is taking too long
        }
        do {
            // Ask the worker; `owner: self` lets this model stop its own runs without touching the editor's other work.
            let answer = try await ChapterWorker.call(EditionFilterReply.self, script: session.script,
                                                      mode: "--generate-edition", job: job, owner: self)
            // A newer request has taken over: this answer is for something no longer chosen.
            if mine == generation { reply = answer; current = true }
        // catch clause: any error thrown by the worker call (it failed, was stopped, or its reply was not understood) ends up here.
        } catch {
            // Only the newest request may report.
            if mine == generation {
                reply = nil // no table can be shown for a failed request
                // Use the timeout wording when the guard stopped it; otherwise show the system's own error text (ternary over two lines).
                message = timedOut ? "This pattern took too long (over \(Self.giveUpAfter) seconds), so the preview was stopped. Try a shorter or simpler pattern."
                                   // The false branch of the ternary: the system's own error description.
                                   : error.localizedDescription
            }
        }
        guardTask.cancel() // the request is over, so the guard timer is no longer needed
        if mine == generation { busy = false } // only the newest request clears the busy flag, so an old answer cannot hide a newer spinner
    }

    /// Stop any waiting or running request (the sheet is closing).
    func stop() {
        waiting?.cancel() // cancel the pause if the preview was not asked for yet
        // A bumped number makes every late answer stale.
        generation += 1
        ChapterWorker.stop(owner: self) // stop any running worker process for this sheet
    }

    // MARK: Source chapters

    /// The chapters of the source set, flattened with their depths, for the "choose chapters myself" list.
    var sourceRows: [EditionSourceRow] {
        // Needs the checked list and a real set.
        guard let base, base.editions.indices.contains(sourceIndex) else { return [] }
        var rows: [EditionSourceRow] = [] // rows are collected in order by the nested function below
        // Parents come before their children, as in the editor's tree.
        /// Local recursive function: walks a list of chapters and their children, adding one row each (parents first).
        func visit(_ list: [Chapter], _ path: [Int]) {
            // enumerated() gives each chapter with its position in this list.
            for (position, chapter) in list.enumerated() {
                let here = path + [position] // the full path is the parent's path plus this position
                // Add a row; an empty name is shown as "(no name)" so the row is never blank, and depth is the path length (1 for top level).
                rows.append(EditionSourceRow(path: here, uid: chapter.uid, name: chapter.firstName.isEmpty ? "(no name)" : chapter.firstName, depth: here.count))
                visit(chapter.children, here) // then add this chapter's own children, one level deeper
            }
        }
        visit(base.editions[sourceIndex].chapters, []) // start at the top level of the source set
        return rows // all rows in display order
    }

    /// The UID of the source chapter at a path.
    /// - Parameter path: positions at each level of the source set.
    func uid(ofSourceAt path: [Int]) -> UInt64? {
        // Linear search for the first row with this path; the result is nil if the path is not in the source set.
        sourceRows.first { $0.path == path }?.uid
    }

    /// What the preview says about a source chapter, in plain words.
    /// - Parameter path: positions in the source set.
    func status(ofSourceAt path: [Int]) -> String {
        // guard-else: without an answer there is nothing to say about the chapter, so return an empty status.
        guard let reply else { return "" }
        // If the preview table has a row with this path, the chapter will play.
        if reply.preview.rows.contains(where: { $0.path == path }) { return "plays" }
        // The worker also lists chapters that matched but were not added (for example nested inside an included one).
        if reply.preview.notAdded.contains(where: { $0.path == path }) { return "matched, not added" }
        // Neither list has it: the rules did not pick it.
        return "left out"
    }

    // MARK: Presets

    /// Load a preset's rules and strategy into the sheet. The person's hand-chosen chapters and names are kept.
    /// - Parameter preset: the preset to load.
    func load(_ preset: EditionPreset) {
        rule = preset.rules // take over the preset's rule tree (the old tree is replaced)
        strategy = preset.strategy // and its nesting strategy
        cutInner = preset.cutInner // and its cut-inner setting; names, overrides and order are deliberately left alone
    }

    /// Save the current rules and strategy as a preset under a name.
    /// - Parameter title: the name; an empty name is ignored. A preset with the same name is replaced.
    func savePreset(named title: String) {
        // Remove spaces and line breaks at both ends so " Songs " and "Songs" are the same preset name.
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        // An empty name is ignored: nothing is saved and no message is shown.
        guard !trimmed.isEmpty else { return }
        // Remove any older preset with the same name, so saving again replaces it instead of making a duplicate.
        saved.removeAll { $0.title == trimmed }
        // Add the new preset built from the current rules, strategy and cut-inner setting.
        saved.append(EditionPreset(title: trimmed, rules: rule, strategy: strategy, cutInner: cutInner))
        // Write the whole list to the settings so the preset survives a restart.
        EditionPresetStore.store(saved)
    }

    /// Forget a saved preset.
    /// - Parameter preset: the preset to delete.
    func delete(_ preset: EditionPreset) {
        // Remove every preset with this title (names are the identity of a saved preset).
        saved.removeAll { $0.title == preset.title }
        // Write the shortened list back to the settings.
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
        order = uids // a non-empty order is sent to the worker, which then plays chapters in that order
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
    /// Applies the typed text: commit returns false for a refused value, so `bad` becomes true and the red message shows.
    private func submit() { bad = !commit(draft) }

    /// The view body: SwiftUI calls it whenever the state changes and draws what it returns.
    var body: some View {
        VStack(alignment: .leading, spacing: 2) { // a vertical stack: the text box on top, the refusal message under it
            TextField(title, text: $draft, prompt: Text(prompt)) // the box edits `draft` (not `text`), and the grey prompt shows when it is empty
                .textFieldStyle(.roundedBorder) // draws the box with a rounded border so it looks like an input field
                .monospacedDigit() // digits are the same width, so a typed time does not jitter as it changes
                .focused($focused) // ties the keyboard state to `focused` so losing it can be noticed below
                // Return applies the value.
                .onSubmit { submit() }
                // Escape drops the edit and shows the stored value again.
                .onExitCommand { draft = text; bad = false }
                .accessibilityLabel(title) // gives VoiceOver the box's name
            // A refused entry says so, in plain words, in red.
            if bad { Label(invalid, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(.red) }
        }
        // Show the stored value when the view appears.
        .onAppear { draft = text }
        // When the stored value changes, show it unless the person is typing.
        .onChange(of: text) { new in if !focused { draft = new }; bad = false }
        // When the box loses the keyboard, apply or drop what was typed, as the setting says.
        .onChange(of: focused) { now in
            // Ignore the moment the box gains the keyboard; only losing it (now == false) applies or reverts.
            guard !now else { return }
            // Ask the shared rule of D-237 what to do: apply, revert or nothing, from the typed text, the stored text and the setting.
            switch TypedValueSetting.onFocusLoss(typed: draft, stored: text, setting: applyOnFocusLoss) {
            case .apply: submit() // apply the typed value through the same path as Return
            case .revert: draft = text; bad = false // put the stored value back and clear the refusal
            case .nothing: break // nothing was typed that differs, so do nothing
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

    /// The group's layout: the combine picker and remove button, the items (conditions or nested groups), then the Add buttons.
    var body: some View {
        VStack(alignment: .leading, spacing: 6) { // vertical stack: the combine picker row, the items, then the Add buttons
            HStack { // the first row: the combine picker, a spacer, and the remove button
                // How the items are joined, in plain words.
                Picker("Chapter must match", selection: Binding(get: { rule.combine ?? .all }, set: { rule.combine = $0 })) {
                    Text("all of these").tag(EditionRule.Combine.all) // tag ties each menu entry to the enum value stored when it is picked
                    Text("any of these").tag(EditionRule.Combine.any) // tag ties each menu entry to the enum value stored when it is picked
                    Text("none of these").tag(EditionRule.Combine.not) // "none of" is the logical NOT of the group
                }
                .help("All of these: a chapter is chosen only when every rule below is true (and). Any of these: one true rule is enough (or). None of these: a chapter is chosen only when no rule below is true (not).") // the tooltip explains and, or and not in plain words
                .accessibilityLabel("How the rules in this group are combined") // VoiceOver label
                Spacer() // pushes the remove button to the right edge
                // Only nested groups have a remove closure; the top group has none, so no button is drawn for it.
                if let remove {
                    Button { remove() } label: { Image(systemName: "minus.circle") } // a minus icon button that calls the parent's remove closure
                        .buttonStyle(.borderless) // no button chrome, only the icon
                        .help("Remove this group and the rules in it.") // tooltip
                        .accessibilityLabel("Remove this group") // VoiceOver label
                }
            }
            // Each item is a condition row or a nested group.
            ForEach($rule.items) { $item in
                // A group is stored as a rule with a `combine` value; a condition has none. The check picks which view to draw.
                if item.combine != nil {
                    // A nested group, drawn by this same view (recursion); the closure removes the item with this id from this list.
                    EditionRuleGroupView(rule: $item) { rule.items.removeAll { $0.id == item.id } }
                        .padding(.leading, 12) // indent so nesting is visible
                } else {
                    // A single condition row; the trailing closure removes it from this group.
                    EditionConditionRow(rule: $item) { rule.items.removeAll { $0.id == item.id } }
                        .padding(.leading, 12) // indent as for nested groups
                }
            }
            HStack { // the row of Add buttons
                // Append a new condition (starts as a name test) to this group.
                Button("Add Rule") { rule.items.append(EditionRule(kind: .name)) }
                    .help("Add one test of a chapter, such as its name or its length.") // tooltip
                // Append a new nested group (starts as "any of") to this group.
                Button("Add Group") { rule.items.append(EditionRule(group: .any)) }
                    .help("Add a group that joins its own rules with all of, any of or none of. Use it to combine rules in more than one way.") // tooltip
            }
            .padding(.leading, 12) // indent the buttons to line up with the items
        }
        .padding(8) // inner margin of the group box
        .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.08))) // a faint grey rounded background so each group is visibly boxed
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

    /// The condition's layout: what to look at, how to compare, the value editor and the remove button, plus name-only extras.
    var body: some View {
        VStack(alignment: .leading, spacing: 4) { // vertical stack: the main row, then extras for name tests
            HStack(alignment: .top) { // top-aligned so a tall input beside a short one lines up at the top
                // What the condition looks at. Changing it picks a test that kind offers, so the row is never one the worker refuses.
                Picker("Look at", selection: Binding(get: { rule.kind }, set: { kind in
                    var changed = EditionRule(kind: kind)
                    changed.id = rule.id
                    // Keep the typed text when moving between name tests; other kinds start fresh.
                    if kind == .name { changed.text = rule.text }
                    rule = changed
                })) {
                    Text("Name").tag(EditionRule.Kind.name) // choice: test the chapter's name
                    Text("Skip type").tag(EditionRule.Kind.skipType) // choice: test the skip type label
                    Text("Depth").tag(EditionRule.Kind.depth) // choice: test how deep the chapter is nested
                    Text("Length").tag(EditionRule.Kind.length) // choice: test how long the chapter lasts
                    Text("Hidden").tag(EditionRule.Kind.hidden) // choice: test the hidden flag
                    Text("Enabled").tag(EditionRule.Kind.enabled) // choice: test the enabled flag
                    Text("Starts between").tag(EditionRule.Kind.start) // choice: test where the chapter begins
                }
                .labelsHidden() // the label is in the tooltip and VoiceOver, not drawn
                .fixedSize() // the menu takes its natural size
                .help("What to test. Name: the chapter's title. Skip type: the label that tells players what a chapter is (opening credits, recap...). Depth: 1 is a top-level chapter, 2 is a sub-chapter of one, and so on. Length: how long the chapter lasts. Hidden and Enabled: the chapter's two flags. Starts between: where in the file the chapter begins.") // tooltip that explains each kind of test
                .accessibilityLabel("What the rule looks at") // VoiceOver label
                // The comparison, for the kinds that have a choice.
                let operations = EditionRule.operations(for: rule.kind)
                // Kinds with no choice of comparison (for example the two flags) offer none.
                if !operations.isEmpty {
                    Picker("Test", selection: $rule.op) { // the comparison menu is bound straight into the rule's `op`
                        // One menu entry per comparison this kind offers; `\.op` is the key path that identifies each.
                        ForEach(operations, id: \.op) { Text($0.title).tag($0.op) }
                    }
                    .labelsHidden() // label shown in help only
                    .fixedSize() // natural width
                    .help("How to compare. \"Matches the pattern\" reads the text as a regular expression: a short code for text shapes, such as ^Song [0-9]+ for \"Song 1\", \"Song 22\". A pattern can be up to 200 characters.") // tooltip: explains the regular expression option with an example
                    .accessibilityLabel("How the rule compares") // VoiceOver label
                }
                // The value editor for this kind (text box, number, time, choice); defined as `value` below.
                value
                Spacer(minLength: 0) // Spacer with no minimum width: absorbs spare room so the remove button stays at the right
                Button { remove() } label: { Image(systemName: "minus.circle") } // the remove button for this condition
                    .buttonStyle(.borderless) // no button chrome
                    .help("Remove this rule.") // tooltip
                    .accessibilityLabel("Remove this rule") // VoiceOver label
            }
            // Extras of a name rule: capitals and languages.
            if rule.kind == .name {
                HStack { // a row under the main row, only for name tests
                    Toggle("Match capitals", isOn: $rule.caseSensitive) // when off, "song" also matches "Song" (case insensitive)
                        .help("Off: \"song\" also matches \"Song\". On: capital and small letters must match exactly.") // tooltip
                    // Edit the language list as comma-separated text: the getter joins the array and the setter splits, trims and drops empty parts.
                    TextField("Languages (optional)", text: Binding(get: { rule.languages.joined(separator: ", ") },
                                                                   set: { rule.languages = $0.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty } }),
                              prompt: Text("any language"))
                        .textFieldStyle(.roundedBorder) // bordered text box
                        .help("Only look at names written in these languages, as tags such as en or fr, separated by commas. Empty means every name of the chapter, in any language.") // tooltip
                        .accessibilityLabel("Languages the name rule looks at") // VoiceOver label
                }
                .font(.callout) // smaller text for the extras
                .padding(.leading, 4) // small indent
            }
        }
    }

    /// The value part of the row, which depends on the kind.
    @ViewBuilder private var value: some View {
        // Pick the editor that suits the kind; the switch is exhaustive, so a new kind will not compile until it is handled here.
        switch rule.kind {
        case .name: // a name test is plain text
            TextField("Text", text: $rule.text, prompt: Text(rule.op == "regex" ? "pattern" : "text")) // regular expressions get the grey hint "pattern", other tests "text"
                .textFieldStyle(.roundedBorder) // bordered text box
                .frame(minWidth: 120) // at least 120 points wide so a short word is still easy to click
                .help(rule.op == "regex" ? "The pattern to look for (Python regular expression, up to 200 characters)." : "The text to look for in the chapter's name. Accents and letter forms are compared after Unicode NFC normalisation, so the same letter typed two ways still matches.") // tooltip changes with the test; the NFC note explains why accented letters match however they were typed
                .accessibilityLabel("Text the name is tested against") // VoiceOver label
        case .skipType: // a skip type is chosen from a fixed list
            Picker("Skip type", selection: $rule.number) { // the menu is bound to the rule's number (Matroska's ChapterSkipType value)
                // One entry per known skip type, identified by its number.
                ForEach(EditionRule.skipTypes, id: \.number) { Text($0.title).tag($0.number) }
            }
            .labelsHidden() // label hidden
            .fixedSize() // natural width
            .help("The label a chapter can carry so players can offer to skip it (Matroska's ChapterSkipType).") // tooltip
            .accessibilityLabel("Skip type") // VoiceOver label
        case .depth: // depth is a whole number, 1 or more
            // A typed field that applies on Return or focus loss; the closure below returns false to refuse the text.
            EditionTypedField(title: "Depth", text: String(rule.number), prompt: "1", invalid: "Use a whole number, 1 or more.") { typed in
                // Int64(...) fails for non-numbers; the guard also refuses 0 and negatives because depth 1 is the top level.
                guard let number = Int64(typed.trimmingCharacters(in: .whitespaces)), number >= 1 else { return false }
                rule.number = number // store the accepted depth in the rule
                return true // tell the field the value was accepted
            }
            .frame(width: 70) // narrow box: depths are short numbers
            .help("1 is a top-level chapter, 2 a sub-chapter inside one, and so on.") // tooltip
        case .length: // a length is a time in nanoseconds
            // ChapterClock.shown turns the stored nanoseconds into h:mm:ss.nnnnnnnnn text for the box.
            EditionTypedField(title: "Length", text: ChapterClock.shown(rule.number), prompt: "0:01:00.000000000",
                              invalid: "Use hours:minutes:seconds, with up to nine decimal places, such as 0:01:00.5.") { typed in
                // ChapterClock.parse returns nil for text that is not a time, which refuses the entry.
                guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                rule.number = nanoseconds // store the length in nanoseconds
                return true // tell the field the value was accepted
            }
            .frame(width: 160) // wider box for a time with nine decimals
            .help("How long the chapter lasts, as hours:minutes:seconds with up to nine decimal places. A chapter with no end has no known length and never matches.") // tooltip; says that a chapter without an end never matches a length rule
        case .hidden, .enabled: // the two flags share one editor
            Picker("Value", selection: $rule.flag) { // a menu bound to the rule's boolean `flag`
                // The first menu entry's wording depends on which flag is tested; tag(true) means "the flag is set".
                Text(rule.kind == .hidden ? "is hidden" : "is enabled").tag(true)
                // The second entry; tag(false) means "the flag is not set".
                Text(rule.kind == .hidden ? "is not hidden" : "is not enabled").tag(false)
            }
            .labelsHidden() // label hidden
            .fixedSize() // natural width
            .help(rule.kind == .hidden ? "A hidden chapter does not show in a player's chapter menu." : "A disabled chapter is switched off in the chapter list (some players still play it).") // tooltip: hidden hides from the chapter menu; a disabled chapter is switched off in the list
            .accessibilityLabel("Wanted value") // VoiceOver label
        case .start: // a start range has two optional limits
            HStack { // From box, then the word "to", then Up to box, side by side
                // The lower limit; the field shows "" for no limit (see limit(_:)).
                EditionTypedField(title: "From", text: limit(rule.from), prompt: "from start", invalid: "Use hours:minutes:seconds, with up to nine decimal places, or leave empty.") { typed in
                    // An empty box means no lower limit: store nil and accept it.
                    if typed.trimmingCharacters(in: .whitespaces).isEmpty { rule.from = nil; return true }
                    // Anything else must parse as a time; a failure refuses the entry.
                    guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                    rule.from = nanoseconds // store the lower limit in nanoseconds
                    return true // accepted
                }
                .frame(width: 150) // time boxes are wider than numbers
                Text("to") // the word between the two limits
                // The upper limit, same rules as the lower one.
                EditionTypedField(title: "Up to", text: limit(rule.to), prompt: "to end", invalid: "Use hours:minutes:seconds, with up to nine decimal places, or leave empty.") { typed in
                    // An empty box means no upper limit.
                    if typed.trimmingCharacters(in: .whitespaces).isEmpty { rule.to = nil; return true }
                    // Anything else must parse as a time.
                    guard let nanoseconds = ChapterClock.parse(typed) else { return false }
                    rule.to = nanoseconds // store the upper limit in nanoseconds
                    return true // accepted
                }
                .frame(width: 150) // time boxes are wider than numbers
            }
            .help("The chapter's start must be at or after the first time and before the second. Leave one empty for no limit on that side.") // tooltip: the start must be at or after "from" and before "to"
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
        self.session = session // keep the tab the set will be added to
        self.close = close // keep the closure that dismisses the sheet
        // Create the model once with StateObject(wrappedValue:); the underscore names the property wrapper's storage, which an init may set.
        _model = StateObject(wrappedValue: EditionFilterModel(session: session, selection: opening.selection))
    }

    // True when Add can be pressed: an answer for what is chosen now, with a set and no error.
    /// True when Add may be pressed: the answer on screen matches what is chosen, it holds a set, and nothing is an error.
    private var canAdd: Bool {
        // Needs a current reply, a built set, and at least one row; otherwise Add stays greyed out.
        guard model.current, let reply = model.reply, reply.edition != nil, !reply.preview.rows.isEmpty else { return false }
        // Any problem marked as an error blocks Add; warnings do not.
        return !reply.problems.contains { $0.isError }
    }

    /// Adds the previewed set to the editor's list as one undo step, stops the worker and closes the sheet.
    private func add() {
        // The set exactly as the preview showed it.
        // The set exactly as the preview showed it; the guard also re-checks that Add is allowed (the keyboard shortcut could fire when greyed).
        guard canAdd, let edition = model.reply?.edition else { return }
        session.addGeneratedEdition(edition) // one undo step in the editor
        model.stop() // stop any waiting or running preview before the sheet goes away
        close() // dismiss the sheet
    }

    /// Closes the sheet without adding anything, after stopping any running preview.
    private func cancel() {
        model.stop() // stop the worker so it does not keep running behind a closed sheet
        close() // dismiss the sheet
    }

    /// The sheet's layout: settings on the left, preview on the right, a button row at the bottom.
    var body: some View {
        VStack(spacing: 0) { // outer stack with no gap: the two columns, a divider, then the buttons
            HStack(alignment: .top, spacing: 0) { // the two columns, top aligned
                // The left column scrolls because the rule builder can grow tall.
                ScrollView { settings.padding(14) }
                    .frame(minWidth: 400, idealWidth: 460, maxWidth: 560) // its width may change between 400 and 560 points
                Divider() // a thin line between the columns
                // The right column takes all the remaining width.
                previewPane.padding(14).frame(minWidth: 480, maxWidth: .infinity)
            }
            Divider() // a thin line above the buttons
            HStack { // bottom row: progress text on the left, buttons on the right
                if model.busy { ProgressView().controlSize(.small) } // a small spinner while the worker is asked
                // Status text: "working" while busy, "waiting" while the person is still typing, and nothing when the preview is up to date.
                Text(model.busy ? "Working out the preview..." : (model.current ? "" : "Waiting for you to stop typing..."))
                    .font(.caption).foregroundStyle(.secondary) // small grey text
                Spacer() // pushes the buttons to the right
                // Cancel is also bound to Escape (cancelAction).
                Button("Cancel", action: cancel).keyboardShortcut(.cancelAction)
                    .help("Close without adding anything.") // tooltip
                // Add is bound to Return (defaultAction) and is greyed unless canAdd.
                Button("Add Edition", action: add).keyboardShortcut(.defaultAction).disabled(!canAdd)
                    .help("Add the new ordered chapter set to the list as one step you can undo. Nothing is written to the file until you save the chapters.") // tooltip: nothing is written to the file until the chapters are saved
            }
            .padding(12) // space around the button row
        }
        // Make the sheet resizable with a remembered size (D-136); the sizes are in points and screenShare 0.8 caps it at 80% of the screen.
        .resizableSheet(minWidth: 960, minHeight: 640, idealWidth: 1100, idealHeight: 740, autosaveName: "editionFilter", screenShare: 0.8)
        // Check the list once, then show the first preview.
        .task { await model.prepare() }
        // Ask for a new preview a moment after anything the worker needs to know about changes.
        .onChange(of: model.request) { _ in model.refresh() }
        // The sheet going away stops a running request.
        .onDisappear { model.stop() }
        // The alert asks for a preset name; isPresented ties it to `namingPreset`.
        .alert("Save These Rules as a Preset", isPresented: $namingPreset) {
            TextField("Preset name", text: $presetName) // the name box inside the alert
            // Save the preset under the typed name, then clear the box for next time.
            Button("Save") { model.savePreset(named: presetName); presetName = "" }
            Button("Cancel", role: .cancel) { presetName = "" } // a Cancel button that only clears the box
        // The explanatory message shown under the alert title.
        } message: {
            Text("The rules and the way nested chapters are treated are kept in the app's settings, so you can load them again for any file.") // what the person is told about presets
        }
    }

    // MARK: Settings column

    /// The left column: the rule builder, nesting strategy, hand-chosen chapters and the new set's name and options.
    private var settings: some View {
        VStack(alignment: .leading, spacing: 14) { // a vertical stack with 14 points between sections
            Text("Generate Edition from Chapter Filter").font(.headline) // the heading
            Text("Makes a new ordered chapter set that plays only the chapters your rules choose, such as the songs of a concert. The original chapters are not changed.") // one-sentence explanation of what the sheet makes
                .font(.callout).foregroundStyle(.secondary) // smaller grey text
                .help("An edition is Matroska's word for a chapter set. An ordered edition plays its chapters one after another in the order listed, so a player can skip everything else.") // tooltip: explains "edition" and "ordered edition"

            // Which chapter set to take chapters from.
            if let base = model.base, base.editions.count > 1 {
                Picker("Take chapters from", selection: $model.sourceIndex) { // the menu is bound to the model's source index
                    // One entry per chapter set; `id: \.self` uses the index itself as the identity.
                    ForEach(base.editions.indices, id: \.self) { number in
                        // The set's display name from the editor, tagged with its index.
                        Text(session.displayName(ChapterPath(edition: number))).tag(number)
                    }
                }
                .help("The chapter set whose chapters are tested by the rules.") // tooltip
            }

            // Presets.
            HStack {
                Menu("Preset") { // the preset menu
                    // The built-in Songs preset (music note only); \u{266B} is the beamed eighth notes character.
                    Button("Songs \u{266B}") { model.load(EditionPreset.songs()) }
                        .help("Chapters whose name contains the music note \u{266B}, in any language. A chapter inside a matched chapter is not played twice.") // tooltip
                    // The wider built-in preset that also matches the other two note symbols.
                    Button("Songs \u{266B} \u{266A} \u{1F3B5} (all three note symbols)") { model.load(EditionPreset.songs(extraSymbols: true)) }
                    // A divider only when there are saved presets to list after it.
                    if !model.saved.isEmpty { Divider() }
                    // One menu item per saved preset, identified by its title.
                    ForEach(model.saved, id: \.title) { preset in
                        Button(preset.title) { model.load(preset) } // load the chosen preset into the sheet
                    }
                    Divider() // a separator before the save and delete items
                    // Opens the "name this preset" alert.
                    Button("Save Rules as Preset...") { namingPreset = true }
                    // The delete menu is offered only when something is saved.
                    if !model.saved.isEmpty {
                        Menu("Delete a Preset") { // a submenu listing the saved presets
                            // Each entry deletes that preset when chosen.
                            ForEach(model.saved, id: \.title) { preset in Button(preset.title) { model.delete(preset) } }
                        }
                    }
                }
                .help("Load a ready-made set of rules, or one you saved.") // tooltip
                .accessibilityLabel("Presets") // VoiceOver label
                Spacer() // keeps the menu at the left
            }

            // The rule builder.
            Text("Rules").font(.subheadline.bold())
            // The rule tree editor for the whole top-level group; it has no remove closure, so the top group cannot be removed.
            EditionRuleGroupView(rule: $model.rule)

            // The hierarchy strategy.
            Text("When a chosen chapter is inside another chosen chapter").font(.subheadline.bold())
            Picker("Strategy", selection: $model.strategy) { // two choices, bound to the model's strategy text ("outermost" or "innermost")
                Text("Play the outer one once").tag("outermost") // outer once: the worker's default and the safe choice
                Text("Play only the inner ones").tag("innermost") // only the inner chosen chapters play
            }
            .pickerStyle(.radioGroup) // radio buttons so both choices are visible at once
            .labelsHidden() // the question above works as the label
            .help("Outer one once (the safe default): a chosen chapter plays its whole range once, and chosen chapters inside it are not played again. Only the inner ones: a chosen chapter that has chosen chapters inside it is replaced by those, so the rest of the outer chapter is left out.") // tooltip explains both strategies
            .accessibilityLabel("How nested chapters are treated") // VoiceOver label
            // A switch for cutting unmatched inner parts out of a kept chapter.
            Toggle("Leave out the parts inside that do not match", isOn: $model.cutInner)
                // It only means something with "outermost", so it is greyed otherwise.
                .disabled(model.strategy != "outermost")
                .help("Only with \"Play the outer one once\": cut the inner sub-chapters that do not match (and hold nothing that does) out of the kept chapter. The chapter may then become several ranges, named \"Name (part 1)\", \"Name (part 2)\".") // tooltip

            // Hand-chosen chapters.
            DisclosureGroup("Choose chapters myself (\(model.overrides.values.filter { $0 != .follow }.count))") {
                VStack(alignment: .leading, spacing: 4) { // a list of source chapters, indented by depth
                    // One row per source chapter.
                    ForEach(model.sourceRows) { row in
                        HStack { // name, status and choice side by side
                            // The name, one line only, indented 12 points per level below the top.
                            Text(row.name).lineLimit(1).padding(.leading, CGFloat(row.depth - 1) * 12)
                            Spacer() // pushes the status and menu right
                            // What the preview says about this chapter: plays, matched not added, or left out.
                            Text(model.status(ofSourceAt: row.path)).font(.caption).foregroundStyle(.secondary)
                            // A menu bound to the model's override for this chapter; the default is "follow the rules" when none is stored.
                            Picker("Choice for \(row.name)", selection: Binding(get: { model.overrides[row.uid] ?? .follow },
                                                                              set: { model.overrides[row.uid] = $0 })) {
                                // One entry per choice, tagged with the choice itself.
                                ForEach(EditionOverrideChoice.allCases) { Text($0.title).tag($0) }
                            }
                            .labelsHidden().fixedSize() // hide the label and use the natural width
                            .help("Follow the rules: the rules decide. Always include: play it whatever the rules say. Always leave out: never play it, nor anything inside it.") // tooltip
                        }
                    }
                }
                .padding(.top, 4) // small gap above the list
            }

            // Missing ends.
            Toggle("Work out missing end times", isOn: $model.workedOutEnds)
                .help("A chapter with no end time cannot be played as a range. Off (the safe default): such a chapter stops the preview and is named. On: its end is taken from the next chapter at the same level, else the end of the chapter it is inside, else the end of the file. Each worked-out end is marked in the preview.") // tooltip: explains the safe default and how an end is worked out

            // The new set's name and options.
            Text("The new edition").font(.subheadline.bold())
            TextField("Name", text: $model.nameText) // name box for the new set
                .textFieldStyle(.roundedBorder) // bordered text box
                .help("The title of the new chapter set, as players show it in their chapter-set menu.") // tooltip
                .accessibilityLabel("Name of the new edition") // VoiceOver label
            HStack { // language label and field side by side
                Text("Language of the name") // plain label text
                // The shared language tag box used elsewhere in the app.
                LanguageTagField(language: $model.nameLanguage)
            }
            Toggle("Play this edition by default", isOn: $model.makeDefault) // off by default so a new set never changes how the file plays
                .help("Off (the safe default): the file plays as before, and a player offers the new set in its menu. On: the new set becomes the one players use unless the viewer picks another.") // tooltip
        }
    }

    // MARK: Preview column

    /// The right column: totals, problems, the preview table, the Move buttons and the merged, not-added and left-out lists.
    private var previewPane: some View {
        VStack(alignment: .leading, spacing: 8) { // vertical stack for the whole preview column
            Text("Preview").font(.headline) // the heading
            // Show the failure message instead of a table when a preview could not be made.
            if !model.message.isEmpty {
                Label(model.message, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.red).font(.callout) // red warning triangle with the message
            }
            // Only draw the table when the worker has answered.
            if let reply = model.reply {
                // The totals line.
                let totals = reply.preview.totals
                // One summary line: count, played length, source length and how much is left out, all as exact times.
                Text("\(totals.count) chapters, plays \(ChapterClock.shown(totals.length)) of \(ChapterClock.shown(totals.sourceLength)); \(ChapterClock.shown(totals.difference)) left out.")
                    .font(.callout) // normal body size
                    .help("The new set plays this many chapters for this long (exact to the nanosecond in the file). The second time is the length of the chapter set it was taken from.") // tooltip
                    .accessibilityLabel("Totals: \(totals.count) chapters, \(ChapterClock.shown(totals.length)) of \(ChapterClock.shown(totals.sourceLength))") // VoiceOver reads the totals in words
                // The problems the worker found.
                // One line per problem the worker reported.
                ForEach(reply.problems) { problem in
                    // Errors get an octagon icon, warnings a triangle.
                    Label(problem.message, systemImage: problem.isError ? "xmark.octagon.fill" : "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(problem.isError ? .red : .orange) // red for errors, orange for warnings
                }
                // The table.
                HStack(spacing: 0) {
                    Text("#").frame(width: 28, alignment: .leading) // column heading, 28 points wide for the number
                    Text("Name").frame(maxWidth: .infinity, alignment: .leading) // the name column takes the spare width
                    Text("From").frame(width: 148, alignment: .leading) // fixed 148-point column for the source start
                    Text("To").frame(width: 148, alignment: .leading) // fixed column for the source end
                    Text("Length").frame(width: 148, alignment: .leading) // fixed column for the length
                    Text("Plays at").frame(width: 148, alignment: .leading) // fixed column for the start on the new set's own clock
                }
                .font(.caption.bold()).foregroundStyle(.secondary) // bold small grey headings
                .padding(.horizontal, 10) // same side padding as the rows
                .help("From and To: where the part is in the original file. Length: how long it lasts. Plays at: where it starts on the new set's own clock, which counts only the parts that play.") // tooltip explains the four time columns
                .accessibilityHidden(true) // VoiceOver skips the headings because each row reads itself
                // The table is a List so rows can be picked and dragged; the selection is the row's order number.
                List(selection: $picked) {
                    // One row per chapter the new set would play.
                    ForEach(reply.preview.rows) { row in
                        HStack(spacing: 0) { // one table row
                            Text("\(row.order)").frame(width: 28, alignment: .leading) // the play-order number
                            VStack(alignment: .leading, spacing: 0) { // name above, reasons below
                                Text(row.name).lineLimit(1) // the chapter's name on one line
                                // The reasons the chapter was chosen (for example which rule matched), small and grey.
                                Text(row.reasons.joined(separator: "; ")).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading) // the name block takes the spare width
                            Text(ChapterClock.shown(row.sourceStart)).frame(width: 148, alignment: .leading) // where the part starts in the original file
                            Text(ChapterClock.shown(row.sourceEnd)).frame(width: 148, alignment: .leading) // where it ends in the original file
                            Text(ChapterClock.shown(row.length)).frame(width: 148, alignment: .leading) // how long it lasts
                            Text(ChapterClock.shown(row.virtualStart)).frame(width: 148, alignment: .leading) // where it starts on the new set's own clock
                        }
                        .font(.callout.monospacedDigit()) // digits are the same width so the columns line up
                        .tag(row.order) // the order number identifies the row for selection
                        .help(row.reasons.joined(separator: "; ")) // tooltip lists the reasons
                        .accessibilityElement(children: .ignore) // VoiceOver reads the label below instead of the separate cells
                        .accessibilityLabel("Number \(row.order), \(row.name), from \(ChapterClock.shown(row.sourceStart)) to \(ChapterClock.shown(row.sourceEnd)), \(ChapterClock.shown(row.length)) long, plays at \(ChapterClock.shown(row.virtualStart)). \(row.reasons.joined(separator: ". "))") // a full sentence for VoiceOver with the number, name, times and reasons
                    }
                    // Dragging a row calls the model, which changes the play order.
                    .onMove { from, to in model.moveRows(from: from, to: to) }
                }
                .frame(minHeight: 160) // never smaller than 160 points tall
                .accessibilityLabel("Chapters that would play, in play order") // VoiceOver label
                // Move buttons, for people who do not drag.
                HStack {
                    // Move Up: rows are 1-based and `moveRows` is 0-based, so the picked row is current - 1 and the target current - 2.
                    Button("Move Up") { if let current = picked { model.moveRows(from: IndexSet(integer: current - 1), to: current - 2); picked = current - 1 } }
                        .disabled((picked ?? 1) <= 1) // greyed when nothing is picked or the first row is picked
                        .help("Play the picked row earlier. The order you set stays when you change the rules.") // tooltip
                    // Move Down: SwiftUI's move offset is the position BEFORE which the row is inserted, hence current + 1 for one step down.
                    Button("Move Down") { if let current = picked { model.moveRows(from: IndexSet(integer: current - 1), to: current + 1); picked = current + 1 } }
                        .disabled(picked == nil || picked! >= reply.preview.rows.count) // greyed when nothing is picked or the last row is picked
                        .help("Play the picked row later.") // tooltip
                    // Clear the hand-set order so the worker returns to time order.
                    Button("Back to Time Order") { model.resetOrder() }
                        .disabled(model.order.isEmpty) // greyed when there is no hand-set order
                        .help("Forget the order you set and play the chapters in the order they appear in the file.") // tooltip
                }
                // What was merged, matched but not added, and left out.
                if !reply.preview.merged.isEmpty {
                    DisclosureGroup("Merged ranges (\(reply.preview.merged.count))") { // a collapsible section for ranges the worker merged
                        // One text line per merged range.
                        VStack(alignment: .leading) { ForEach(reply.preview.merged, id: \.self) { Text($0).font(.caption) } }
                    }
                    .help("Chosen chapters whose ranges overlap are joined into one range, so no part of the file plays twice by accident.") // tooltip
                }
                // Show matched-but-not-added chapters when there are any.
                if !reply.preview.notAdded.isEmpty {
                    DisclosureGroup("Matched but not added (\(reply.preview.notAdded.count))") { // a collapsible section
                        // One line each: the chapter name and why it was not added.
                        VStack(alignment: .leading) { ForEach(reply.preview.notAdded) { Text("\($0.name): \($0.reason)").font(.caption) } }
                    }
                    .help("Chapters the rules chose that are not in the new set, with the reason.") // tooltip
                }
                // Show the left-out chapters (chosen by no rule) when there are any.
                if !reply.preview.leftOut.isEmpty {
                    DisclosureGroup("Left out (\(reply.preview.leftOut.count))") { // a collapsible section
                        // One line each, showing only the chapter name.
                        VStack(alignment: .leading) { ForEach(reply.preview.leftOut) { Text($0.name).font(.caption) } }
                    }
                    .help("Chapters the rules did not choose.") // tooltip
                }
            // No answer yet: show a placeholder, unless an error message is already on screen above.
            } else if model.message.isEmpty {
                Spacer() // top spacer centres the placeholder vertically
                Text("The preview appears here.").foregroundStyle(.secondary) // placeholder text
                Spacer() // bottom spacer, same reason
            } else {
                Spacer() // error case: a spacer keeps the column from collapsing
            }
        }
    }
}
