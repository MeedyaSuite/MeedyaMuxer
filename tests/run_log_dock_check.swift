// Fixed cases for the docked Run Log (src/apple/RunLogDock.swift): remembered folding, sizes on every tab at the smallest window, the bar's
// width rule, the folded bar's last line and the time on each line. No window. Built by tests/test_run_log_dock.py; prints FAILED lines, then DONE.
// Copyright © 2026 MWBM Partners. All rights reserved.
import Foundation

@main
struct RunLogDockCheck {
    static func main() {
        var failures = 0
        func check(_ good: Bool, _ what: String) { if !good { failures += 1; print("FAILED: \(what)") } }
        let store = MemorySettings()

        // Folding is remembered for each tab; Properties starts folded because it needs its height, the others open.
        check(RunLogDockRules.folded("properties", in: store) && !RunLogDockRules.folded("joining", in: store)
              && !RunLogDockRules.folded("queue", in: store) && !RunLogDockRules.folded("metadata", in: store), "defaults: only Properties starts folded")
        RunLogDockRules.setFolded(true, tab: "joining", in: store)
        RunLogDockRules.setFolded(false, tab: "properties", in: store)
        check(RunLogDockRules.folded("joining", in: store) && !RunLogDockRules.folded("properties", in: store), "a choice is remembered for its own tab")
        check(!RunLogDockRules.folded("queue", in: store), "another tab is not changed")
        check(RunLogDockRules.foldedKey("queue") == "runLog.folded.queue", "the key")
        check(Set(RunLogDockRules.tabs) == ["joining", "queue", "metadata", "properties"], "the four docked tabs")

        // Sizes at the smallest window: 600 high, about 100 of it taken by the tab picker, the notes line and the version line.
        let room: CGFloat = 500
        for tab in RunLogDockRules.tabs {
            let open = RunLogDockRules.sizes(total: room, tab: tab, folded: false, remembered: nil)
            check(open.dock - PaneLayout.divider == RunLogDockRules.standardHeight, "\(tab): opens at 130 points when nothing was dragged (got \(open.dock))")
            check(open.content >= RunLogDockRules.mainMinimum(tab), "\(tab): the content keeps its minimum (\(open.content))")
            check(open.content + open.dock == room, "\(tab): the two parts fill the room")
            let folded = RunLogDockRules.sizes(total: room, tab: tab, folded: true, remembered: nil)
            check(folded.dock == RunLogDockRules.barHeight + PaneLayout.divider && folded.content == room - folded.dock, "\(tab): folded takes only the bar")
            // A dragged height cannot squeeze the content below its minimum while the room allows both.
            let dragTall = RunLogDockRules.sizes(total: 300, tab: tab, folded: false, remembered: 400)
            check(dragTall.content >= RunLogDockRules.mainMinimum(tab) && dragTall.content + dragTall.dock == 300, "\(tab): a dragged height cannot squeeze the content out")
            // A very short room: the log keeps its own least (80) and the content, which scrolls, takes what is left; nothing goes negative.
            let tiny = RunLogDockRules.sizes(total: 200, tab: tab, folded: false, remembered: 400)
            check(tiny.dock - PaneLayout.divider == RunLogDockRules.minimumHeight && tiny.content >= 0 && tiny.content + tiny.dock == 200, "\(tab): a very short room gives the log its least")
            let none = RunLogDockRules.sizes(total: 0, tab: tab, folded: true, remembered: nil)
            check(none.content == 0 && none.dock == 0, "\(tab): no room, no negative sizes")
        }
        // Properties folded still leaves its 440 points of content when the window is at its smallest.
        check(RunLogDockRules.sizes(total: room, tab: "properties", folded: true, remembered: nil).content >= 440, "Properties keeps 440 points beside the folded bar")
        // One dragged height serves every tab: the name is shared.
        check(RunLogDockRules.rule(for: "joining").name == RunLogDockRules.rule(for: "queue").name, "one remembered height")
        check(RunLogDockRules.rule(for: "joining").sideMinimum == 80 && RunLogDockRules.rule(for: "joining").standard(500) == 130, "80 at least, 130 to start")
        let dragged = RunLogDockRules.sizes(total: room, tab: "queue", folded: false, remembered: 300)
        check(dragged.dock - PaneLayout.divider == 300, "a dragged height is kept")

        // The bar's width rule.
        check(RunLogDockRules.barStyle(width: 580) == .compact && RunLogDockRules.barStyle(width: 640) == .full && RunLogDockRules.barStyle(width: 900) == .full, "bar style by width")

        // The folded bar's line.
        check(RunLogDockRules.lastLine(of: "") == "", "empty log")
        check(RunLogDockRules.lastLine(of: "a\nb\n\n") == "b", "the last line with something in it")
        check(RunLogDockRules.lastLine(of: "one") == "one", "no line break")
        check(RunLogDockRules.lastLine(of: "x\n========================================\n") == "", "a banner rule is not shown")
        check(RunLogDockRules.lastLine(of: "naïve ✓ file\n") == "naïve ✓ file", "non-ASCII text")

        // The time on each line.
        let utc = TimeZone(identifier: "UTC")!
        let moment = Date(timeIntervalSince1970: 1_798_384_841) // 15:20:41 UTC
        check(RunLogDockRules.timed("a\n\nb\n", at: moment, timeZone: utc) == "15:20:41  a\n\n15:20:41  b\n", "time before every non-empty line: \(RunLogDockRules.timed("a\n\nb\n", at: moment, timeZone: utc))")
        check(RunLogDockRules.timesKey == "runLog.showTimes" && RunLogDockRules.windowID == "runLog", "keys")

        print(failures == 0 ? "DONE" : "FAILURES: \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
