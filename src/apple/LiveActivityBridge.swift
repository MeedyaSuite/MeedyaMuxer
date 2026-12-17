// The app's side of the Live Activity (D-440, D-441): starts one activity for a queue run, sends it progress, and ends it.
// It never shows an alert and never stops a job: if anything is missing or refused, it writes one line to the log and goes quiet.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits: MacRemuxHelperApp.swift calls `update` from the progress refresh, `finish` when a queue run ends,
// `endLeftovers` at launch and `endAllNow` on quit. The rules (what to say, how often) are in LiveActivityState.swift.
// ActivityKit is linked weakly and every call is behind #available(macOS 27.3, *), so the app still starts on older systems.

// Foundation for dates, defaults and logging.
import Foundation
// The build passes -D MEEDYA_LIVE_ACTIVITY only with an SDK that has ActivityKit for the Mac (D-443); without it the bridge does nothing.
#if MEEDYA_LIVE_ACTIVITY
import ActivityKit
#endif

/// Sends the queue run's progress to the system as a Live Activity.
@MainActor
final class LiveActivityBridge {
    /// The one bridge the app uses.
    static let shared = LiveActivityBridge()

    /// The running activity (an `Activity<MeedyaMuxerActivityAttributes>`), kept untyped so this class loads on older systems.
    private var current: Any?
    /// True once a start was tried in this run, so a refusal is not retried on every progress tick.
    private var triedToStart = false
    /// The send throttle for this run.
    private var throttle = LiveActivityThrottle()
    /// The newest running card of this run, sent or not: a held-back change is sent from here, and the last card takes its
    /// name and percent from here.
    private var latest: LiveActivityProgress?
    /// The timer that sends a change which arrived inside the one-second gap, or nil when nothing is held back.
    private var pending: Task<Void, Never>?

    /// Whether to show an activity at all: the Settings switch is on and the system is new enough.
    private var wanted: Bool {
        // Off unless the owner switched it on; always off below macOS 27.3.
        UserDefaults.standard.bool(forKey: LiveActivityRules.settingKey) && LiveActivityRules.systemSupportsIt
    }

    /// Writes one line to the system log. Nothing is shown to the person.
    private func note(_ text: String) { NSLog("LiveActivity: %@", text) }

    /// Called on every progress refresh while a queue run is under way: starts the activity on the first call, then updates it
    /// when the throttle allows.
    func update(name: String, fraction: Double, waiting: Int) {
        #if MEEDYA_LIVE_ACTIVITY
        // Switch off, or an older system: nothing to do.
        guard wanted else { return }
        if #available(macOS 27.3, *) {
            // The card for this moment.
            let card = LiveActivityRules.progress(name: name, fraction: fraction, waiting: waiting)
            // Remember it, whether or not it can be sent now.
            latest = card
            // Start one activity per run, once.
            if current == nil {
                // A refused start is not tried again in this run.
                if triedToStart { return }
                // Remember the attempt.
                triedToStart = true
                // The user can switch Live Activities off in System Settings; then there is nothing to show.
                guard ActivityAuthorizationInfo().areActivitiesEnabled else { return note("Live Activities are off in System Settings; not shown.") }
                // Try to start the activity.
                do {
                    // Ask the system for the activity with the first card.
                    let made = try Activity<MeedyaMuxerActivityAttributes>.request(
                        attributes: MeedyaMuxerActivityAttributes(runName: "MeedyaMuxer"),
                        content: ActivityContent(state: card, staleDate: nil), pushType: nil)
                    // Keep the activity so later cards can update it.
                    current = made
                    // The first card counts as sent.
                    _ = throttle.decide(card, now: Date())
                // The system refused: log it and carry on.
                } catch {
                    // Only a log line; the job is never touched.
                    note("could not start: \(error.localizedDescription)")
                }
                return
            }
            // Later cards go through the throttle.
            sendLatest()
        }
        #endif
    }

    /// Sends the newest card if it says something new and a second has passed. If it is too soon, one timer is set to look
    /// again at the next allowed moment, so a change is not lost when no further progress arrives for a while (#599).
    private func sendLatest() {
        #if MEEDYA_LIVE_ACTIVITY
        if #available(macOS 27.3, *) {
            // Nothing to send without an activity and a card.
            guard let running = current as? Activity<MeedyaMuxerActivityAttributes>, let card = latest else { return }
            // Ask the pure rules.
            switch throttle.decide(card, now: Date()) {
            // The card on screen already says this.
            case .nothing:
                return
            // Too soon: one timer is enough, because it reads `latest` when it fires.
            case .wait(let seconds):
                if pending != nil { return }
                pending = Task { @MainActor [weak self] in
                    // Sleep out the rest of the gap.
                    try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
                    // The run ended or the app is quitting: nothing more to send.
                    guard let self, !Task.isCancelled else { return }
                    // This timer is used up.
                    self.pending = nil
                    // Look again with the newest card.
                    self.sendLatest()
                }
            // Allowed now.
            case .send:
                // Too big a card would be refused by the system; names are already shortened, so this is a safety net.
                guard LiveActivityRules.encodedSize(card) <= LiveActivityRules.sizeLimit else { return }
                // Send without waiting; a failure is the system's to report.
                Task { await running.update(ActivityContent(state: card, staleDate: nil)) }
            }
        }
        #endif
    }

    /// Called when a queue run ends, with the same counts the app's own summary uses: sends the last card ("Done", "Stopped",
    /// "Failed", ...) and lets the system remove it after a few seconds. A run in which nothing ran is removed at once.
    func finish(succeeded: Int, failures: Int, reviews: Int, stopped: Bool) {
        // The next run starts fresh.
        triedToStart = false
        // The next card counts as the first.
        throttle.reset()
        // A held-back change must not arrive after the last card.
        pending?.cancel()
        pending = nil
        // The newest card gives the last card its name and percent.
        let seen = latest
        latest = nil
        #if MEEDYA_LIVE_ACTIVITY
        if #available(macOS 27.3, *) {
            // Take the activity out of this object first, so it is ended only once.
            let running = current as? Activity<MeedyaMuxerActivityAttributes>
            // Forget the activity held in memory.
            current = nil
            // Nothing was started, so nothing to end.
            guard let running else { return }
            // No job ran: take the activity away without claiming anything.
            guard let last = LiveActivityRules.finalCard(name: seen?.title ?? running.content.state.title,
                                                         lastPercent: seen?.percent ?? running.content.state.percent,
                                                         succeeded: succeeded, failures: failures, reviews: reviews,
                                                         stopped: stopped) else {
                Task { await running.end(nil, dismissalPolicy: .immediate) }
                return
            }
            // Keep the card on screen for five seconds, then the system removes it.
            Task { await running.end(ActivityContent(state: last, staleDate: nil), dismissalPolicy: .after(Date().addingTimeInterval(5))) }
        }
        #endif
    }

    /// Called at launch: ends any activity an earlier run of the app (for example one that crashed) left on screen.
    func endLeftovers() {
        #if MEEDYA_LIVE_ACTIVITY
        // Only systems that have Live Activities; this runs even when the switch is off now, so a leftover never stays.
        guard LiveActivityRules.systemSupportsIt else { return }
        if #available(macOS 27.3, *) {
            // Run the ending away from the main thread.
            Task.detached {
                // Each leftover is ended at once.
                for old in Activity<MeedyaMuxerActivityAttributes>.activities { await old.end(nil, dismissalPolicy: .immediate) }
            }
        }
        #endif
    }

    /// Called when the app quits: ends the activity and waits up to one second, because the app cannot wait longer.
    func endAllNow() {
        #if MEEDYA_LIVE_ACTIVITY
        // Older systems have no Live Activities.
        guard LiveActivityRules.systemSupportsIt else { return }
        if #available(macOS 27.3, *) {
            // A held-back change is no longer wanted.
            pending?.cancel()
            pending = nil
            latest = nil
            // No activity of this app exists (the usual case, and always with the switch off): the quit does not wait at all.
            if current == nil && Activity<MeedyaMuxerActivityAttributes>.activities.isEmpty { return }
            // Forget the activity held in memory.
            current = nil
            // The semaphore lets the quit wait briefly for the system to confirm; it never waits more than a second.
            let done = DispatchSemaphore(value: 0)
            // Run the ending away from the main thread.
            Task.detached {
                // End every activity of this app.
                for old in Activity<MeedyaMuxerActivityAttributes>.activities { await old.end(nil, dismissalPolicy: .immediate) }
                // Tell the waiting quit that the ending is done.
                done.signal()
            }
            // Wait at most one second.
            _ = done.wait(timeout: .now() + 1)
        }
        #endif
    }
}
