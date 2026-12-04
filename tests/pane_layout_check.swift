// Runs the rules of src/PaneSplit.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/PaneSplit.swift, src/SettingsStore.swift and tests/memory_settings.swift by test_pane_layout.py. Prints
// "FAIL ..." for each wrong answer and "DONE" at the end. Settings are held in memory only.

import AppKit

@main
struct PaneLayoutCheck {
    static var failed = false

    static func expect(_ ok: Bool, _ what: String) {
        if !ok { failed = true; print("FAIL \(what)") }
    }

    static func main() {
        let store = MemorySettings()
        let list = PaneLayout.listColumn, details = PaneLayout.details, checks = PaneLayout.checks

        // Defaults: the left column is 40% of the width, from 480 to 760 points; the player column takes the rest.
        for (total, side) in [(1120.0, 480.0), (1504.0, 601.6), (1968.0, 760.0), (2768.0, 760.0)] {
            let shown = PaneLayout.shown(list, total: total, in: store)
            expect(abs(shown - side) < 0.01, "list column at \(total) is \(shown)")
            expect(PaneLayout.main(total: total, side: shown) >= 480, "player column at \(total)")
        }
        expect(PaneLayout.shown(checks, total: 700, in: store) == 170, "checks start at 170")
        expect(PaneLayout.shown(details, total: 500, in: store) == 260, "details not below 260")
        expect(PaneLayout.shown(details, total: 700, in: store) == 315, "details 45%")
        expect(PaneLayout.shown(details, total: 1400, in: store) == 420, "details not above 420")

        // A remembered size is kept on any window size, and cut only as far as the other pane's minimum needs.
        PaneLayout.remember(600.4, as: list.name, in: store)
        expect(store.values[PaneLayout.key(list.name)] as? Double == 600, "saved rounded under paneSize.<name>")
        for total in [1120.0, 1504.0, 2768.0] {
            expect(PaneLayout.shown(list, total: total, in: store) == 600, "remembered 600 at \(total)")
        }
        PaneLayout.remember(5000, as: list.name, in: store)
        expect(PaneLayout.shown(list, total: 1120, in: store) == 1120 - PaneLayout.divider - 480, "player keeps 480")
        PaneLayout.remember(10, as: list.name, in: store)
        expect(PaneLayout.shown(list, total: 1504, in: store) == 480, "list keeps 480")

        // Unusable stored values are ignored and unusable sizes are not saved.
        let bad: [Any] = [0.0, -5.0, Double.nan, Double.infinity, "700", 30_000.0, [700.0]]
        for value in bad {
            store.set(value, forKey: PaneLayout.key(list.name))
            expect(PaneLayout.remembered(list.name, in: store) == nil, "stored \(value) is ignored")
            expect(PaneLayout.shown(list, total: 1504, in: store) == 601.6, "stored \(value) gives the default")
        }
        store.removeObject(forKey: PaneLayout.key(list.name))
        for value in [CGFloat.nan, -1, 0, 40_000] { PaneLayout.remember(value, as: list.name, in: store) }
        expect(store.values.isEmpty, "bad sizes are not saved: \(store.values)")

        // Shrinking the window: the side pane gives way first, down to its minimum; below both, the side keeps its own.
        PaneLayout.remember(400, as: checks.name, in: store)
        expect(PaneLayout.shown(checks, total: 900, in: store) == 400, "room for the remembered checks")
        let squeezed = PaneLayout.shown(checks, total: 600, in: store)
        expect(squeezed == 600 - PaneLayout.divider - 280, "checks give way first, got \(squeezed)")
        expect(PaneLayout.shown(checks, total: 300, in: store) == 120, "checks keep their minimum")
        expect(PaneLayout.main(total: 300, side: 120) == 300 - PaneLayout.divider - 120, "the player takes what is left")
        expect(PaneLayout.shown(checks, total: 50, in: store) <= 50, "never more than the room")
        // Minimums are never broken while the room allows, whatever is wanted.
        for rule in PaneLayout.all {
            for total in stride(from: rule.sideMinimum + rule.mainMinimum + PaneLayout.divider, to: 3000, by: 37) {
                for wanted in [-100.0, 0, 200, 500, 5000] {
                    let side = PaneLayout.side(total: total, wanted: wanted, sideMinimum: rule.sideMinimum, mainMinimum: rule.mainMinimum)
                    expect(side >= rule.sideMinimum && PaneLayout.main(total: total, side: side) >= rule.mainMinimum,
                           "\(rule.name) total \(total) wanted \(wanted) gives \(side)")
                }
            }
        }

        // Double-click and Reset Layout.
        PaneLayout.remember(700, as: list.name, in: store)
        PaneLayout.forget(list.name, in: store)
        expect(store.values[PaneLayout.key(list.name)] == nil, "double-click clears the key")
        PaneLayout.remember(700, as: list.name, in: store)
        PaneLayout.remember(300, as: details.name, in: store)
        store.set(true, forKey: PaneLayout.checksHiddenKey)
        store.set(1.0, forKey: "something.else")
        expect(PaneLayout.checksHidden(in: store), "hidden checks are remembered")
        PaneLayout.resetAll(in: store)
        expect(store.values.keys.sorted() == ["something.else"], "reset clears only the layout: \(store.values.keys)")
        expect(!PaneLayout.checksHidden(in: store), "checks shown after a reset")

        // Errors bring hidden checks back only when they appear.
        expect(PaneLayout.revealsChecks(hadErrors: false, hasErrors: true), "new errors reveal the checks")
        expect(!PaneLayout.revealsChecks(hadErrors: true, hasErrors: true), "errors already there do not")
        expect(!PaneLayout.revealsChecks(hadErrors: true, hasErrors: false), "errors going do not")

        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
