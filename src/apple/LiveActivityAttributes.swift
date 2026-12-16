// The data shared by the app and the Live Activity add-on (D-440, D-441): the system's name for the activity's fixed and
// changing parts. Built into both, so they always agree.
// Copyright © 2026 MWBM Partners. All rights reserved.

// ActivityKit is optional: older systems and SDKs do not have it, and then nothing here is built.
#if canImport(ActivityKit)
// The system framework that defines activities.
import ActivityKit

/// The fixed part of one queue run's activity. The changing part is `LiveActivityProgress`.
@available(macOS 27.3, *)
struct MeedyaMuxerActivityAttributes: ActivityAttributes {
    /// The changing part: the title, percent, waiting count and finished flag.
    // The changing part is the card from the pure rules file.
    typealias ContentState = LiveActivityProgress
    /// A short label for the whole run, shown by the system when it needs one.
    // Stored so the system can show a name for the run.
    var runName: String
}
#endif
