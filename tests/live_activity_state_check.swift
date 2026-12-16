// Checks the pure Live Activity rules (src/apple/LiveActivityState.swift) with no window and no ActivityKit.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built with src/apple/LiveActivityState.swift by tests/test_live_activity.py; prints FAIL lines and exits non-zero on any failure.

// Protects the card's wording, rounding, size limit and send throttle (D-441). A failure means the menu bar card would say
// the wrong thing, be refused for size, or be sent too often.
import Foundation // exit()

/// The check program: one @main entry that runs every case.
@main
struct LiveActivityStateCheck {
    /// How many checks failed.
    static var failures = 0

    /// Records a failure and prints what failed.
    static func expect(_ ok: Bool, _ what: String) {
        // Count the failure and print what failed, only when the condition is false.
        if !ok { failures += 1; print("FAIL: \(what)") }
    }

    /// Runs every case.
    static func main() {
        // Short name for the rules under test.
        typealias R = LiveActivityRules
        // Rounding: halves round up, out-of-range and bad numbers are kept in 0...100.
        expect(R.wholePercent(0) == 0, "0 is 0")
        // One check.
        expect(R.wholePercent(0.426) == 43, "0.426 is 43")
        // One check.
        expect(R.wholePercent(1) == 100, "1 is 100")
        // One check.
        expect(R.wholePercent(1.7) == 100, "above 1 is 100")
        // One check.
        expect(R.wholePercent(-0.5) == 0, "below 0 is 0")
        // One check.
        expect(R.wholePercent(Double.nan) == 0, "NaN is 0")
        // One check.
        expect(R.wholePercent(Double.infinity) == 0, "infinity is 0")
        // Waiting text.
        expect(R.waitingText(0) == nil, "nothing waiting: no text")
        // One check.
        expect(R.waitingText(-3) == nil, "negative: no text")
        // One check.
        expect(R.waitingText(1) == "1 more waiting", "one waiting")
        // One check.
        expect(R.waitingText(12) == "12 more waiting", "twelve waiting")
        // Titles: short kept, long cut with an ellipsis at the limit, blank replaced.
        expect(R.title("Film.mkv") == "Film.mkv", "short title kept")
        // One check.
        expect(R.title("  Film.mkv \n") == "Film.mkv", "title trimmed")
        // One check.
        expect(R.title("   ") == "MeedyaMuxer", "blank title replaced")
        // A name much longer than the limit.
        let long = String(repeating: "x", count: 200)
        // One check.
        expect(R.title(long).count == R.titleLimit, "long title cut to the limit")
        // One check.
        expect(R.title(long).hasSuffix("…"), "long title ends in an ellipsis")
        // One check.
        expect(R.title(String(repeating: "y", count: R.titleLimit)).count == R.titleLimit, "title at the limit kept whole")
        // The card: final reads 100 percent, waiting never negative.
        let card = R.progress(name: "A", fraction: 0.5, waiting: -2)
        // One check.
        expect(card.percent == 50 && card.waiting == 0 && !card.finished, "card values")
        // One check.
        expect(R.progress(name: "A", fraction: 0.2, waiting: 3, finished: true).percent == 100, "final card is 100")
        // Size: the biggest card stays far under 4 KB, even with a long name made of wide characters.
        let big = R.progress(name: String(repeating: "界", count: 500), fraction: 1, waiting: 99999)
        // One check.
        expect(R.encodedSize(big) < R.sizeLimit, "largest card is under 4 KB (\(R.encodedSize(big)) bytes)")
        // Throttle: first always goes; same percent never; change too soon never; change after a second yes; final always.
        var t = LiveActivityThrottle()
        // A fixed starting time.
        let start = Date(timeIntervalSince1970: 1_000_000)
        // One check.
        expect(t.shouldSend(percent: 0, final: false, now: start), "first goes")
        // One check.
        expect(!t.shouldSend(percent: 0, final: false, now: start.addingTimeInterval(5)), "same percent does not go")
        // One check.
        expect(!t.shouldSend(percent: 1, final: false, now: start.addingTimeInterval(0.5)), "change within a second does not go")
        // One check.
        expect(t.shouldSend(percent: 1, final: false, now: start.addingTimeInterval(1.0)), "change after a second goes")
        // One check.
        expect(!t.shouldSend(percent: 2, final: false, now: start.addingTimeInterval(1.5)), "next change too soon does not go")
        // One check.
        expect(t.shouldSend(percent: 2, final: false, now: start.addingTimeInterval(2.0)), "later change goes")
        // One check.
        expect(t.shouldSend(percent: 100, final: true, now: start.addingTimeInterval(2.1)), "final always goes")
        // Start a new run.
        t.reset()
        // One check.
        expect(t.shouldSend(percent: 7, final: false, now: start.addingTimeInterval(2.2)), "after reset the next goes as first")
        // The switch's name and the system test are stable.
        expect(R.settingKey == "showLiveActivity", "setting key")
        // One check.
        expect(R.needsNewerSystemText == "Needs macOS 27.3 or later", "older-system text")
        // Report.
        if failures > 0 { print("\(failures) failure(s)"); exit(1) }
        // The marker the Python test looks for.
        print("OK")
    }
}
