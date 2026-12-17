// The pure rules for the Live Activity (progress in the menu bar, D-440, D-441): what the small progress card says and when
// the app may send a new one. No window, no ActivityKit and no settings are used here, so tests/live_activity_state_check.swift
// can run these rules on any Mac.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits: LiveActivityBridge.swift (the app) feeds these rules with the queue's progress and sends what they allow;
// LiveActivityWidget.swift (the add-on) only draws the values. Both files are built with this one, so the app and the add-on
// agree on the data that travels between them.

// Foundation gives Date and JSON coding.
import Foundation

/// What the progress card shows at one moment. It is small on purpose: the system keeps the whole card under 4 KB.
struct LiveActivityProgress: Codable, Hashable {
    /// The running job's name, already shortened by `LiveActivityRules.title(_:)`.
    var title: String
    /// Whole percent of the whole queue run, 0 to 100.
    var percent: Int
    /// How many more jobs are waiting after the running one.
    var waiting: Int
    /// True for the last card, sent when the run is over.
    var finished: Bool
    /// What the last card says instead of the percent: "Done", "Stopped", "Failed", "2 failed" or "Needs review" (#599).
    /// nil while the run is under way.
    var endText: String? = nil
}

/// The rules: text, rounding, size and the send throttle.
enum LiveActivityRules {
    /// Longest title kept, in characters; longer names end in an ellipsis.
    static let titleLimit = 40
    /// The shortest gap between two updates, in seconds.
    static let minimumGap: TimeInterval = 1
    /// The size limit the system sets for the card's data, in bytes.
    static let sizeLimit = 4096
    /// The name of the Settings switch in the app's stored settings; it is off unless the owner turns it on.
    static let settingKey = "showLiveActivity"
    /// The oldest macOS that can show a Live Activity from a Mac app.
    static let minimumSystem = OperatingSystemVersion(majorVersion: 27, minorVersion: 3, patchVersion: 0)
    /// The words Settings shows beside the switch on an older system.
    static let needsNewerSystemText = "Needs macOS 27.3 or later"

    /// True when this Mac runs macOS 27.3 or later, so the switch can be used.
    /// Also false when the app was built without the Live Activity code (no MEEDYA_LIVE_ACTIVITY flag, D-443), so the switch stays off.
    static var systemSupportsIt: Bool {
        #if MEEDYA_LIVE_ACTIVITY
        return ProcessInfo.processInfo.isOperatingSystemAtLeast(minimumSystem)
        #else
        return false
        #endif
    }

    /// Turns the queue's fraction (0 to 1) into a whole percent, kept between 0 and 100; a bad number counts as 0.
    static func wholePercent(_ fraction: Double) -> Int {
        // NaN and infinity cannot be shown as a percent.
        guard fraction.isFinite else { return 0 }
        // Round to the nearest whole percent and keep it in range.
        return min(100, max(0, Int((fraction * 100).rounded())))
    }

    /// Shortens a job name to `titleLimit` characters, ending in an ellipsis when it was cut; trims spaces first.
    static func title(_ name: String) -> String {
        // Names with only spaces say nothing, so a plain word stands in.
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        // An empty name gets a general title.
        if trimmed.isEmpty { return "MeedyaMuxer" }
        // Short names are kept whole.
        if trimmed.count <= titleLimit { return trimmed }
        // Longer names are cut and marked with an ellipsis, so the card never grows without limit.
        return String(trimmed.prefix(titleLimit - 1)) + "…"
    }

    /// "1 more waiting", "3 more waiting", or nil when nothing waits.
    static func waitingText(_ waiting: Int) -> String? {
        // Nothing waiting: no line at all.
        if waiting <= 0 { return nil }
        // The same wording for one or many.
        return "\(waiting) more waiting"
    }

    /// The card for the running job: the shortened name, whole percent and the waiting count (never negative).
    static func progress(name: String, fraction: Double, waiting: Int) -> LiveActivityProgress {
        // A running card is never marked finished; the last card comes from `finalCard`.
        LiveActivityProgress(title: title(name), percent: wholePercent(fraction), waiting: max(0, waiting), finished: false)
    }

    /// What the last card says about how the run ended, from the same counts the app's queue summary and finish action use
    /// (`QueueOutcome`, D-152). A stop comes first, then failures, then jobs held for review. nil means nothing ran at all, so
    /// there is nothing truthful to show.
    static func endText(succeeded: Int, failures: Int, reviews: Int, stopped: Bool) -> String? {
        // The person stopped the run, whatever happened before that.
        if stopped { return "Stopped" }
        // Some jobs failed: give the count only when others succeeded, otherwise the one word says it.
        if failures > 0 { return succeeded > 0 ? "\(failures) failed" : "Failed" }
        // Nothing failed, but a job stopped for details the person has to look at and saved nothing.
        if reviews > 0 { return "Needs review" }
        // Everything that ran was saved.
        if succeeded > 0 { return "Done" }
        // No job ran.
        return nil
    }

    /// The last card of a run, or nil when nothing ran. Only a run that ended "Done" reads 100 percent; a stopped or failed
    /// run keeps the percent it had reached (#599).
    static func finalCard(name: String, lastPercent: Int, succeeded: Int, failures: Int, reviews: Int,
                          stopped: Bool) -> LiveActivityProgress? {
        // What the card says, if anything.
        guard let text = endText(succeeded: succeeded, failures: failures, reviews: reviews, stopped: stopped) else { return nil }
        // Keep the percent in range; only "Done" is shown as complete.
        let percent = text == "Done" ? 100 : min(100, max(0, lastPercent))
        // Nothing waits on a last card.
        return LiveActivityProgress(title: title(name), percent: percent, waiting: 0, finished: true, endText: text)
    }

    /// The size, in bytes, of the card's data once encoded as JSON; the system's limit is `sizeLimit`.
    static func encodedSize(_ card: LiveActivityProgress) -> Int {
        // An encoding failure counts as too big, so a caller never sends it.
        (try? JSONEncoder().encode(card).count) ?? Int.max
    }
}

/// What the throttle says about one card.
enum LiveActivitySendDecision: Equatable {
    /// Send it now.
    case send
    /// It says something new, but it is too soon: ask again after this many seconds.
    case wait(TimeInterval)
    /// It says nothing new.
    case nothing
}

/// Decides when a running card may go out: the first always; later ones when anything on the card changed (the job's name,
/// the whole percent or the waiting count, #599) and at least `minimumGap` seconds have passed since the last send. A change
/// inside that second is answered with `wait`, so the caller can send it at the next allowed moment instead of losing it.
/// The last card of a run does not pass through here: it always goes out.
struct LiveActivityThrottle {
    /// The card last sent, or nil before the first send.
    private(set) var lastSent: LiveActivityProgress?
    /// When the last send happened.
    private(set) var lastTime: Date?

    /// Asks what to do with this card now; when the answer is `send` the send is recorded.
    mutating func decide(_ card: LiveActivityProgress, now: Date) -> LiveActivitySendDecision {
        // The first card always goes out.
        guard let lastSent, let lastTime else { record(card, now); return .send }
        // Nothing on the card changed: nothing to say.
        if card == lastSent { return .nothing }
        // How long ago the last send was; a clock that was set back counts as no time at all.
        let elapsed = max(0, now.timeIntervalSince(lastTime))
        // Too soon after the last send: say how long is left.
        if elapsed < LiveActivityRules.minimumGap { return .wait(LiveActivityRules.minimumGap - elapsed) }
        // A real change after enough time.
        record(card, now)
        // Send it.
        return .send
    }

    /// Forgets the last send, so the next card is treated as the first (a new run).
    mutating func reset() { lastSent = nil; lastTime = nil }

    /// Remembers what was sent and when.
    private mutating func record(_ card: LiveActivityProgress, _ now: Date) { lastSent = card; lastTime = now }
}
