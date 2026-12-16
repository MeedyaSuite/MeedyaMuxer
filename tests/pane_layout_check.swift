// Runs the rules of src/apple/PaneSplit.swift without opening a window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/PaneSplit.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift by test_pane_layout.py. Prints
// "FAIL ..." for each wrong answer and "DONE" at the end. Settings are held in memory only.

// Why Swift: the pane size rules (minimum widths, remembered sizes, what gives way first) are Swift code in src/apple/PaneSplit.swift.
// AppKit is imported because PaneSplit.swift uses CGFloat and other AppKit types; no window is ever created.
import AppKit  // AppKit is needed because PaneSplit.swift uses CGFloat and other AppKit types; no window is created.

// Program entry point; the compiler calls main() below.
@main
/// Protects the window split rules: defaults, remembered sizes, minimums, shrinking and Reset Layout. A failure means
/// panes could open the wrong size, overlap, or a saved size could break the layout on a small window.
struct PaneLayoutCheck {
    // Set by the first wrong answer; decides the exit status.
    static var failed = false

    /// Records one assertion and prints "FAIL <what>" (the line test_pane_layout.py looks for) when it does not hold.
    static func expect(_ ok: Bool, _ what: String) {
        // Print the failure only when the condition is false; the Python test searches the output for "FAIL".
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// Runs every group of checks against an in-memory settings store.
    static func main() {
        // In-memory settings (tests/memory_settings.swift) so nothing is written to the real preferences.
        let store = MemorySettings()
        // Short names for the three split rules: the left list column, the details pane and the checks pane.
        let list = PaneLayout.listColumn, details = PaneLayout.details, checks = PaneLayout.checks

        // Defaults: the left column is 40% of the width, from 480 to 760 points; the player column takes the rest.
        // Pairs of (total width, expected left column width): 40 percent of the width, kept between 480 and 760 points.
        for (total, side) in [(1120.0, 480.0), (1504.0, 601.6), (1968.0, 760.0), (2768.0, 760.0)] {
            // The width the left column would be given with nothing saved.
            let shown = PaneLayout.shown(list, total: total, in: store)
            // Compare with a tolerance of 0.01 because 40 percent gives fractions of a point.
            expect(abs(shown - side) < 0.01, "list column at \(total) is \(shown)")
            // The player column (the rest) must never fall below its own 480 minimum.
            expect(PaneLayout.main(total: total, side: shown) >= 480, "player column at \(total)")
        }
        // The checks pane starts at 170 points.
        expect(PaneLayout.shown(checks, total: 700, in: store) == 170, "checks start at 170")
        // Details is 45 percent of the width but never below 260...
        expect(PaneLayout.shown(details, total: 500, in: store) == 260, "details not below 260")
        // ...exactly 45 percent in the middle range (700 x 0.45 = 315)...
        expect(PaneLayout.shown(details, total: 700, in: store) == 315, "details 45%")
        // ...and never above 420.
        expect(PaneLayout.shown(details, total: 1400, in: store) == 420, "details not above 420")

        // A remembered size is kept on any window size, and cut only as far as the other pane's minimum needs.
        // Save a size with a fraction; it must be stored rounded to 600 under the key "paneSize.<name>".
        PaneLayout.remember(600.4, as: list.name, in: store)
        // Reads the in-memory store directly to pin the stored value and the key format.
        expect(store.values[PaneLayout.key(list.name)] as? Double == 600, "saved rounded under paneSize.<name>")
        // A remembered size is used at every window width where it fits.
        for total in [1120.0, 1504.0, 2768.0] {
            // Every window width must give exactly the remembered 600.
            expect(PaneLayout.shown(list, total: total, in: store) == 600, "remembered 600 at \(total)")
        }
        // An oversized saved size must be cut so the player column still keeps its 480 minimum.
        PaneLayout.remember(5000, as: list.name, in: store)
        // A saved 5000 is cut so the player column keeps its 480 minimum: 1120 minus the divider minus 480.
        expect(PaneLayout.shown(list, total: 1120, in: store) == 1120 - PaneLayout.divider - 480, "player keeps 480")
        // An undersized saved size must be raised to the list column's 480 minimum.
        PaneLayout.remember(10, as: list.name, in: store)
        // A saved 10 is raised to the list column's 480 minimum.
        expect(PaneLayout.shown(list, total: 1504, in: store) == 480, "list keeps 480")

        // Unusable stored values are ignored and unusable sizes are not saved.
        // Junk a damaged preferences file could hold: zero, negative, not-a-number, infinity, a string, a huge value, an array.
        let bad: [Any] = [0.0, -5.0, Double.nan, Double.infinity, "700", 30_000.0, [700.0]]
        // Each junk value is written straight into the store, then read back through the public API.
        for value in bad {
            // Write the junk value straight into the in-memory store, as a damaged preferences file would.
            store.set(value, forKey: PaneLayout.key(list.name))
            // remembered() must treat the value as unusable (nil)...
            expect(PaneLayout.remembered(list.name, in: store) == nil, "stored \(value) is ignored")
            // ...so the default 40 percent width (601.6 at 1504) is used instead.
            expect(PaneLayout.shown(list, total: 1504, in: store) == 601.6, "stored \(value) gives the default")
        }
        // Clear the junk before the next group.
        store.removeObject(forKey: PaneLayout.key(list.name))
        // Saving an unusable size must be refused, not stored.
        for value in [CGFloat.nan, -1, 0, 40_000] { PaneLayout.remember(value, as: list.name, in: store) }
        // Nothing at all may have been written.
        expect(store.values.isEmpty, "bad sizes are not saved: \(store.values)")

        // Shrinking the window: the side pane gives way first, down to its minimum; below both, the side keeps its own.
        // Shrinking: save a wide checks pane (400), then make the window narrower and narrower.
        PaneLayout.remember(400, as: checks.name, in: store)
        // At 900 wide there is room for the remembered 400.
        expect(PaneLayout.shown(checks, total: 900, in: store) == 400, "room for the remembered checks")
        // At 600 the side pane gives way first, until the player column is down to its minimum (280 for this rule).
        let squeezed = PaneLayout.shown(checks, total: 600, in: store)
        // At 600 wide the checks pane gives way to 600 minus the divider minus the player's 280 minimum.
        expect(squeezed == 600 - PaneLayout.divider - 280, "checks give way first, got \(squeezed)")
        // At 300 the side pane keeps its own minimum of 120.
        expect(PaneLayout.shown(checks, total: 300, in: store) == 120, "checks keep their minimum")
        // The player column then takes whatever remains.
        expect(PaneLayout.main(total: 300, side: 120) == 300 - PaneLayout.divider - 120, "the player takes what is left")
        // In a window too small for anything the side pane is never given more than the room.
        expect(PaneLayout.shown(checks, total: 50, in: store) <= 50, "never more than the room")
        // Minimums are never broken while the room allows, whatever is wanted.
        // Brute-force sweep: for every split rule, every window width from the smallest valid one to 3000 in steps of 37 (an odd step so no width pattern is missed)...
        for rule in PaneLayout.all {
            // Window widths from the smallest valid one up to 3000 in steps of 37 (an odd step so no pattern of widths is skipped).
            for total in stride(from: rule.sideMinimum + rule.mainMinimum + PaneLayout.divider, to: 3000, by: 37) {
                // ...and every wanted size, including negative and huge, neither pane may be below its minimum.
                for wanted in [-100.0, 0, 200, 500, 5000] {
                    // Ask the pure sizing function for the side width given a window width and a wanted size.
                    let side = PaneLayout.side(total: total, wanted: wanted, sideMinimum: rule.sideMinimum, mainMinimum: rule.mainMinimum)
                    // Both panes must respect their minimums at every width and wanted size; the failure message names the case.
                    expect(side >= rule.sideMinimum && PaneLayout.main(total: total, side: side) >= rule.mainMinimum,
                           "\(rule.name) total \(total) wanted \(wanted) gives \(side)")
                }
            }
        }

        // Double-click and Reset Layout.
        // Double-click on a divider: forget() must remove only that pane's saved size.
        PaneLayout.remember(700, as: list.name, in: store)
        // Double-click on a divider forgets that one saved size.
        PaneLayout.forget(list.name, in: store)
        // The key must be gone from the store afterwards.
        expect(store.values[PaneLayout.key(list.name)] == nil, "double-click clears the key")
        // Reset Layout: save two sizes, the hidden-checks flag and one unrelated setting...
        PaneLayout.remember(700, as: list.name, in: store)
        // Save a second pane's size, which Reset Layout must also clear.
        PaneLayout.remember(300, as: details.name, in: store)
        // Mark the checks pane as hidden, which is also layout state.
        store.set(true, forKey: PaneLayout.checksHiddenKey)
        // An unrelated setting, which Reset Layout must leave alone.
        store.set(1.0, forKey: "something.else")
        // The hidden flag is read back as true.
        expect(PaneLayout.checksHidden(in: store), "hidden checks are remembered")
        // ...then resetAll must remove only the layout keys and leave the unrelated one alone.
        PaneLayout.resetAll(in: store)
        // Only the unrelated key may remain after a reset.
        expect(store.values.keys.sorted() == ["something.else"], "reset clears only the layout: \(store.values.keys)")
        // The checks pane is shown again (not hidden) after a reset.
        expect(!PaneLayout.checksHidden(in: store), "checks shown after a reset")

        // Errors bring hidden checks back only when they appear.
        // Hidden checks pane is shown again only when errors newly appear (none before, some now)...
        expect(PaneLayout.revealsChecks(hadErrors: false, hasErrors: true), "new errors reveal the checks")
        // ...not when errors were already showing...
        expect(!PaneLayout.revealsChecks(hadErrors: true, hasErrors: true), "errors already there do not")
        // ...and not when they go away.
        expect(!PaneLayout.revealsChecks(hadErrors: true, hasErrors: false), "errors going do not")

        // Last line the Python test reads (DONE or FAILED).
        print(failed ? "FAILED" : "DONE")
        // Exit status 1 on any failure.
        exit(failed ? 1 : 0)
    }
}
