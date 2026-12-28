// Fixed cases for the Batch Defaults groups and the remembered choices (src/apple/OptionGroups.swift, D-524, D-525). An in-memory
// settings store stands in for the real preferences, so nothing is written to the Mac.
// Copyright © 2026 MWBM Partners. All rights reserved.

import Foundation

/// A settings store held in a dictionary.
final class GroupStore: SettingsStore {
    var values: [String: Any] = [:]
    func object(forKey key: String) -> Any? { values[key] }
    func set(_ value: Any?, forKey key: String) { values[key] = value }
    func removeObject(forKey key: String) { values[key] = nil }
}

@main
struct OptionGroupsCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) {
            if !good { failures += 1; print("FAILED: \(what)") }
        }
        // 1. Six headings, in the order of the decision, each choice under exactly one of them.
        check(OptionGroup.allCases.map(\.title) == ["Names", "Subtitles", "HDR picture", "Extra sound copies", "Tags and artwork", "Original file"],
              "the six headings of D-524")
        let all = OptionGroup.allCases.flatMap(\.members)
        check(Set(all).count == all.count, "no choice sits under two headings")
        // 2. The closed-heading summary.
        check(OptionGroup.summary(on: 2, changed: 0) == "2 on", "two on")
        check(OptionGroup.summary(on: 0, changed: 0) == "None on", "none on")
        check(OptionGroup.summary(on: 1, changed: 1) == "1 on · 1 differs from Settings", "one differs")
        check(OptionGroup.scopeLine(own: 0, total: 3) == "These apply to every file without its own options.", "scope line, none own")
        check(OptionGroup.scopeLine(own: 1, total: 3) == "These apply to every file without its own options. (1 of 3 files have their own options.)", "scope line, one own")
        check(OptionGroup.summary(on: 3, changed: 2) == "3 on · 2 differ from Settings", "two differ")
        // 3. Open and closed is remembered; the first time only Subtitles is open.
        let store = GroupStore()
        let memory = OptionGroupMemory(store: store)
        check(memory.open() == OptionGroup.openAtFirst, "first time: the first-time headings")
        memory.set(.tags, open: true)
        memory.set(.subtitles, open: false)
        check(memory.open() == [.tags], "open and closed are remembered")
        store.values[OptionGroupMemory.key] = ["tags", "nonsense"]
        check(memory.open() == [.tags], "an unknown name is ignored")
        store.values[OptionGroupMemory.key] = 5
        check(memory.open() == OptionGroup.openAtFirst, "a wrongly typed value counts as never saved")
        // 4. Trash and replace are never written, even when asked.
        let batch = GroupStore()
        let remembering = BatchMemory(store: batch)
        let chosen = BatchChoices(flags: ["trashSourceAfterExport": true, "overwrite": true, "cea608": true, "package": false], format: "MKV")
        remembering.remember(chosen)
        let saved = batch.values[BatchMemory.lastKey] as? [String: Any] ?? [:]
        check(saved["trashSourceAfterExport"] == nil && saved["overwrite"] == nil, "trash is never written")
        check(saved["cea608"] as? Bool == true && saved["package"] as? Bool == false, "other choices are written")
        let back = remembering.remembered()
        check(back?.flags["trashSourceAfterExport"] == nil && back?.flags["overwrite"] == nil, "trash is never read back")
        check(back?.flags["cea608"] == true && back?.format == "MKV", "the choices and format come back")
        // A value planted by hand is ignored on reading too.
        batch.values[BatchMemory.lastKey] = ["trashSourceAfterExport": true, "cea708": true, "aac": "yes"]
        let planted = remembering.remembered()
        check(planted?.flags == ["cea708": true], "planted trash and a wrongly typed value are ignored")
        // 5. My Defaults: saved apart, never with trash; start with last time's, else mine; Reset forgets last time's.
        batch.values[BatchMemory.lastKey] = nil
        check(remembering.startingChoices() == nil, "nothing saved: Settings and built-in values apply")
        remembering.saveAsMine(BatchChoices(flags: ["overwrite": true, "lookup": false], format: "MP4"))
        check(remembering.mine()?.flags == ["lookup": false], "My Defaults leave replacing out")
        check(remembering.startingChoices()?.flags == ["lookup": false], "no last time: start from My Defaults")
        remembering.remember(BatchChoices(flags: ["lookup": true]))
        check(remembering.startingChoices()?.flags == ["lookup": true], "last time beats My Defaults at launch")
        check(remembering.reset()?.flags == ["lookup": false], "Reset returns to My Defaults")
        check(remembering.remembered() == nil, "Reset forgets last time's choices")
        let fresh = BatchMemory(store: GroupStore())
        check(fresh.reset() == nil, "Reset with no My Defaults returns to Settings and built-in values")
        // 5b. Only what the person changed is remembered; untouched values follow Settings (D-518).
        let changes = BatchMemory(store: GroupStore())
        let before = BatchChoices(flags: ["includeSubtitles": false, "cea608": false, "overwrite": false, "trashSourceAfterExport": false])
        // The app's own assignment of trash and replace, and a value that did not change, are not stored.
        let appOnly = BatchChoices(flags: ["includeSubtitles": false, "cea608": false, "overwrite": true, "trashSourceAfterExport": true])
        changes.recordChanges(from: before, to: appOnly)
        check(changes.remembered() == nil, "nothing the person changed: nothing stored")
        // Keep subtitles switched on in Batch Defaults is stored, and only that.
        let persons = BatchChoices(flags: ["includeSubtitles": true, "cea608": false, "overwrite": true, "trashSourceAfterExport": true])
        changes.recordChanges(from: appOnly, to: persons)
        check(changes.remembered()?.flags == ["includeSubtitles": true], "only the changed value is stored")
        // A second change adds to it.
        changes.recordChanges(from: persons, to: BatchChoices(flags: ["includeSubtitles": true, "cea608": true]))
        check(changes.remembered()?.flags == ["includeSubtitles": true, "cea608": true], "changes add up")
        // My Defaults sit under last time's changes.
        let layered = BatchMemory(store: GroupStore())
        layered.saveAsMine(BatchChoices(flags: ["lookup": false, "cea708": true]))
        layered.recordChanges(from: BatchChoices(flags: ["lookup": false]), to: BatchChoices(flags: ["lookup": true]))
        check(layered.startingChoices()?.flags == ["lookup": true, "cea708": true], "last time's change over My Defaults")
        // 6. What differs from Settings.
        let base = BatchChoices(flags: ["aac": true, "cea608": false, "lookup": true])
        let now = BatchChoices(flags: ["aac": true, "cea608": true, "lookup": false, "package": false])
        check(BatchMemory.differing(now, from: base) == ["cea608", "lookup"], "differing names (a missing one counts as off)")
        if failures == 0 { print("OK") } else { print("\(failures) failed"); exit(1) }
    }
}
