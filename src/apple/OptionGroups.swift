// The six headings of the Batch Defaults panel, what each shows when closed, and the remembered Batch Defaults (D-524, D-525).
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: pure Foundation code with no app types, so tests/option_groups_check.swift compiles it on its own. The panel
// (OptionControls.swift) asks it for the headings and the closed-heading summary; QueueOptions turns its yes/no choices into the
// BatchChoices value kept here, and the Workflow in MacRemuxHelperApp.swift saves and reloads that value through BatchMemory.
// Foundation: Set, Dictionary and the SettingsStore protocol from SettingsStore.swift (https://developer.apple.com/documentation/foundation).
import Foundation

/// The headings of the Batch Defaults panel (D-524). The raw value is what is saved for "open" and never changes.
enum OptionGroup: String, CaseIterable {
    case names, subtitles, hdr, soundCopies, tags, originals

    /// The heading shown to the person.
    var title: String {
        switch self {
        case .names: return "Names"
        case .subtitles: return "Subtitles"
        case .hdr: return "HDR picture"
        case .soundCopies: return "Extra sound copies"
        case .tags: return "Tags and artwork"
        case .originals: return "Original file"
        }
    }

    /// The yes/no choices under this heading, by QueueOptions field name. HDR's own switches are counted by the panel itself.
    var members: [String] {
        switch self {
        case .names: return ["renameVideo", "renameAudio", "renameSubtitles"]
        case .subtitles: return ["includeSubtitles", "cea608", "cea708"]
        case .hdr: return ["measureEveryScene"]
        case .soundCopies: return ["aac", "audioChanges", "addALAC", "addFLAC", "iamf", "iamfInMovie"]
        case .tags: return ["package", "lookup", "catalogArtwork", "musicLookup", "trickplay"]
        case .originals: return ["overwrite", "trashSourceAfterExport"]
        }
    }

    /// The headings that are open the first time the panel is shown; the rest are closed and say how many choices are on.
    static let openAtFirst: Set<OptionGroup> = [.subtitles]

    /// The line at the top of the Batch Defaults panel: what the defaults do, and (only when some files have their own options) how many.
    /// `own` is the number of files with their own options; `total` is all the input files.
    static func scopeLine(own: Int, total: Int) -> String {
        let base = "These apply to every file without its own options."
        // Nothing more to say while every file follows the defaults.
        guard own > 0 else { return base }
        return base + " (\(own) of \(total) file\(total == 1 ? " has its" : "s have their") own options.)"
    }

    /// What a closed heading says: how many choices are on, and how many of them differ from Settings (D-525).
    /// `on` counts the choices that are ticked and apply; `changed` counts those that differ from the Settings or built-in value.
    static func summary(on: Int, changed: Int) -> String {
        // "None on" reads better than "0 on".
        var text = on == 0 ? "None on" : "\(on) on"
        // A remembered choice that beats a Settings value is marked, so the person can see why it is not what Settings says.
        if changed > 0 { text += " · \(changed) differ\(changed == 1 ? "s" : "") from Settings" }
        return text
    }
}

/// Which headings are open, remembered between launches (D-524).
struct OptionGroupMemory {
    /// The settings key holding the raw values of the open headings.
    static let key = "batchGroupsOpen"
    /// Where the value is kept: the real preferences in the app, a dictionary in a test.
    let store: SettingsStore

    /// The memory in the app's own preferences.
    static var live: OptionGroupMemory { OptionGroupMemory(store: UserDefaults.standard) }

    /// The open headings: the remembered ones, or the first-time ones when nothing was saved.
    func open() -> Set<OptionGroup> {
        // A missing or wrongly typed value counts as "never saved".
        guard let saved = store.object(forKey: Self.key) as? [String] else { return OptionGroup.openAtFirst }
        // Unknown names (from a later version) are ignored.
        return Set(saved.compactMap(OptionGroup.init(rawValue:)))
    }

    /// Opens or closes one heading and remembers it.
    func set(_ group: OptionGroup, open isOpen: Bool) {
        // Start from what is open now.
        var now = open()
        if isOpen { now.insert(group) } else { now.remove(group) }
        // Saved in the order of the panel so the stored value is stable.
        store.set(OptionGroup.allCases.filter(now.contains).map(\.rawValue), forKey: Self.key)
    }
}

/// The yes/no Batch Defaults choices and the output format, as one plain value that can be saved (D-525).
struct BatchChoices: Equatable {
    /// Each yes/no choice by QueueOptions field name.
    var flags: [String: Bool] = [:]
    /// The output format, or nil when none is kept (an audio format is never carried to the next files).
    var format: String? = nil
}

/// The remembered Batch Defaults and "My Defaults" (D-525). A choice that trashes or replaces originals is never saved.
struct BatchMemory {
    /// The choices that are never remembered and never saved as My Defaults: they always return to their Settings value (D-519, D-525).
    static let neverRemembered: Set<String> = ["overwrite", "trashSourceAfterExport"]
    /// Settings key: the choices the person last made.
    static let lastKey = "batchChoicesLast"
    /// Settings key: the choices saved with "Save as My Defaults".
    static let mineKey = "batchChoicesMine"
    /// Settings key (inside each saved value): the output format.
    static let formatKey = "format"

    /// Where the values are kept.
    let store: SettingsStore

    /// The memory in the app's own preferences.
    static var live: BatchMemory { BatchMemory(store: UserDefaults.standard) }

    /// Writes one set of choices under a key, leaving out everything that is never remembered.
    private func write(_ choices: BatchChoices, key: String) {
        // Keep only the yes/no choices that may be remembered.
        var record: [String: Any] = choices.flags.filter { !Self.neverRemembered.contains($0.key) }
        // The format is kept beside them under a name no option uses.
        if let format = choices.format { record[Self.formatKey] = format }
        store.set(record, forKey: key)
    }

    /// Reads one set of choices, or nil when nothing was saved. Anything that is never remembered is ignored even if present.
    private func read(key: String) -> BatchChoices? {
        guard let record = store.object(forKey: key) as? [String: Any] else { return nil }
        var choices = BatchChoices()
        for (name, value) in record {
            if name == Self.formatKey { choices.format = value as? String; continue }
            // Only genuine yes/no values that may be remembered.
            if let flag = value as? Bool, !Self.neverRemembered.contains(name) { choices.flags[name] = flag }
        }
        return choices
    }

    /// Remembers the choices the person has made, so they are there next time the app opens.
    func remember(_ choices: BatchChoices) { write(choices, key: Self.lastKey) }
    /// The choices remembered from last time, or nil.
    func remembered() -> BatchChoices? { read(key: Self.lastKey) }
    /// Stores the choices as the starting point for new batches ("Save as My Defaults").
    func saveAsMine(_ choices: BatchChoices) { write(choices, key: Self.mineKey) }
    /// My Defaults, or nil when none were saved.
    func mine() -> BatchChoices? { read(key: Self.mineKey) }
    /// What the app starts with: only what the person changed. Last time's changes are laid over My Defaults; nil when there are
    /// none (Settings and built-in values then apply, so a later Settings change still reaches every untouched choice, D-518).
    func startingChoices() -> BatchChoices? {
        let last = remembered()
        let saved = mine()
        guard last != nil || saved != nil else { return nil }
        var merged = saved ?? BatchChoices()
        for (name, value) in last?.flags ?? [:] { merged.flags[name] = value }
        if let format = last?.format { merged.format = format }
        return merged
    }

    /// Records only what the person changed between two states of the Batch Defaults, on top of what is already remembered.
    /// Choices that trash or replace originals are never recorded, and a value nobody changed is never stored, so it cannot
    /// win over a later Settings change (D-518, D-525).
    func recordChanges(from old: BatchChoices, to new: BatchChoices) {
        var kept = remembered() ?? BatchChoices()
        var changed = false
        for (name, value) in new.flags where !Self.neverRemembered.contains(name) && old.flags[name] != value {
            kept.flags[name] = value
            changed = true
        }
        if new.format != old.format, let format = new.format { kept.format = format; changed = true }
        if changed { remember(kept) }
    }
    /// What Reset returns to: My Defaults, else nothing (Settings and built-in values then apply). Forgets last time's choices.
    func reset() -> BatchChoices? {
        store.removeObject(forKey: Self.lastKey)
        return mine()
    }

    /// The names of the yes/no choices in `current` whose value differs from `base` (the Settings or built-in values).
    /// The panel marks these, because a remembered choice beats a later Settings change (D-518).
    static func differing(_ current: BatchChoices, from base: BatchChoices) -> Set<String> {
        // A name missing from one side counts as off.
        Set(Set(current.flags.keys).union(base.flags.keys).filter { (current.flags[$0] ?? false) != (base.flags[$0] ?? false) })
    }
}
