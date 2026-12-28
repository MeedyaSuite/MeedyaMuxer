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
        // The running card: waiting never negative, never marked finished.
        let card = R.progress(name: "A", fraction: 0.5, waiting: -2)
        expect(card.percent == 50 && card.waiting == 0 && !card.finished && card.endText == nil, "card values")
        // How a run ended (#599): the words for each set of counts.
        expect(R.endText(succeeded: 3, failures: 0, reviews: 0, stopped: false) == "Done", "all saved says Done")
        expect(R.endText(succeeded: 0, failures: 0, reviews: 0, stopped: true) == "Stopped", "stopped says Stopped")
        expect(R.endText(succeeded: 2, failures: 1, reviews: 0, stopped: true) == "Stopped", "a stop wins over an earlier failure")
        expect(R.endText(succeeded: 0, failures: 1, reviews: 0, stopped: false) == "Failed", "one failure alone says Failed")
        expect(R.endText(succeeded: 0, failures: 4, reviews: 1, stopped: false) == "Failed", "nothing saved says Failed")
        expect(R.endText(succeeded: 3, failures: 2, reviews: 0, stopped: false) == "2 failed", "a mixed run gives the count")
        expect(R.endText(succeeded: 1, failures: 0, reviews: 1, stopped: false) == "Needs review", "a held job says Needs review")
        expect(R.endText(succeeded: 0, failures: 0, reviews: 0, stopped: false) == nil, "nothing ran: no words")
        // The last card: only Done reads 100 percent; a stopped or failed run keeps what it had reached.
        func last(_ percent: Int, _ ok: Int, _ bad: Int, _ held: Int, _ stopped: Bool) -> LiveActivityProgress? {
            R.finalCard(name: "A", lastPercent: percent, succeeded: ok, failures: bad, reviews: held, stopped: stopped)
        }
        expect(last(93, 2, 0, 0, false)?.percent == 100, "a Done card is 100")
        expect(last(42, 0, 0, 0, true)?.percent == 42, "a stopped card keeps its percent")
        expect(last(17, 0, 1, 0, false)?.percent == 17, "a failed card keeps its percent")
        expect(last(61, 1, 1, 0, false)?.percent == 61, "a mixed card keeps its percent")
        expect(last(61, 1, 1, 0, false)?.endText == "1 failed", "a mixed card carries the count")
        expect(last(8, 0, 0, 1, false)?.percent == 8, "a review card keeps its percent")
        expect(last(140, 0, 1, 0, false)?.percent == 100 && last(-3, 0, 1, 0, false)?.percent == 0, "the kept percent stays in range")
        expect(last(42, 0, 0, 0, true)?.finished == true && last(42, 0, 0, 0, true)?.waiting == 0, "a last card is finished, nothing waiting")
        expect(last(50, 0, 0, 0, false) == nil, "nothing ran: no last card")
        // Size: the biggest card stays far under 4 KB, even with a long name made of wide characters.
        let big = R.progress(name: String(repeating: "界", count: 500), fraction: 1, waiting: 99999)
        // One check.
        expect(R.encodedSize(big) < R.sizeLimit, "largest card is under 4 KB (\(R.encodedSize(big)) bytes)")
        // Throttle: the first card always goes; an identical card never; any change waits out the second and then goes.
        var th = LiveActivityThrottle()
        // A fixed starting time.
        let start = Date(timeIntervalSince1970: 1_000_000)
        /// A running card with the given name, percent and waiting count.
        func c(_ name: String, _ percent: Int, _ waiting: Int) -> LiveActivityProgress {
            LiveActivityProgress(title: name, percent: percent, waiting: waiting, finished: false)
        }
        /// Asks the throttle about a card at so many seconds after the start.
        func ask(_ card: LiveActivityProgress, _ at: Double) -> LiveActivitySendDecision {
            th.decide(card, now: start.addingTimeInterval(at))
        }
        expect(ask(c("A", 0, 2), 0) == .send, "first goes")
        expect(ask(c("A", 0, 2), 5) == .nothing, "an identical card does not go")
        expect(ask(c("A", 1, 2), 5) == .send, "a percent change after a second goes")
        expect(ask(c("A", 2, 2), 5.25) == .wait(0.75), "a percent change inside the second waits for the rest of it")
        expect(ask(c("A", 2, 2), 6) == .send, "the held-back percent goes at the next allowed moment")
        expect(ask(c("B", 2, 2), 8) == .send, "a new job name alone goes")
        expect(ask(c("B", 2, 3), 10) == .send, "a new waiting count alone goes")
        expect(ask(c("C", 2, 3), 10.5) == .wait(0.5), "a new name inside the second waits")
        expect(ask(c("C", 2, 3), 10.75) == .wait(0.25), "asking again early still waits, and the wait is not restarted")
        expect(ask(c("C", 2, 3), 11) == .send, "the held-back name is not lost")
        expect(ask(c("C", 2, 4), 9) == .wait(1), "a clock set back waits a full second, never longer")
        expect(ask(c("C", 2, 3), 11.5) == .nothing, "a change that went back to what is on screen needs no send")
        // Start a new run.
        th.reset()
        expect(ask(c("C", 2, 3), 11.6) == .send, "after reset the next goes as first")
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
