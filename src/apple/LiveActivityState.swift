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
    static func progress(name: String, fraction: Double, waiting: Int, finished: Bool = false) -> LiveActivityProgress {
        // The final card always reads 100 percent.
        LiveActivityProgress(title: title(name), percent: finished ? 100 : wholePercent(fraction),
                             waiting: max(0, waiting), finished: finished)
    }

    /// The size, in bytes, of the card's data once encoded as JSON; the system's limit is `sizeLimit`.
    static func encodedSize(_ card: LiveActivityProgress) -> Int {
        // An encoding failure counts as too big, so a caller never sends it.
        (try? JSONEncoder().encode(card).count) ?? Int.max
    }
}

/// Decides when an update may go out: the first and the final always; others only when the whole percent changed and at
/// least `minimumGap` seconds have passed since the last send.
struct LiveActivityThrottle {
    /// The percent last sent, or nil before the first send.
    private(set) var lastPercent: Int?
    /// When the last send happened.
    private(set) var lastTime: Date?

    /// Asks whether to send this card now; when the answer is yes the send is recorded.
    mutating func shouldSend(percent: Int, final: Bool, now: Date) -> Bool {
        // The final card always goes out.
        if final { record(percent, now); return true }
        // The first card always goes out.
        guard let lastPercent, let lastTime else { record(percent, now); return true }
        // No change in the whole percent: nothing to say.
        if percent == lastPercent { return false }
        // Too soon after the last send: wait for the next change.
        if now.timeIntervalSince(lastTime) < LiveActivityRules.minimumGap { return false }
        // A real change after enough time.
        record(percent, now)
        // Send it.
        return true
    }

    /// Forgets the last send, so the next card is treated as the first (a new run).
    mutating func reset() { lastPercent = nil; lastTime = nil }

    /// Remembers what was sent and when.
    private mutating func record(_ percent: Int, _ now: Date) { lastPercent = percent; lastTime = now }
}
