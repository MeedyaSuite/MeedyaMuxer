// The Live Activity add-on's drawing code (D-440, D-441): what the progress card looks like in the menu bar, on the lock
// screen and in the Dynamic Island. It only draws values the app sends; it holds no rules of its own.
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// How it fits: built by BuildApp.command into Contents/PlugIns/MeedyaMuxerLiveActivity.appex with LiveActivityState.swift and
// LiveActivityAttributes.swift. It was written against the macOS 27.3 SDK headers and has not been seen on a screen.

// WidgetKit draws activities; SwiftUI builds the views; ActivityKit names the activity's data.
import ActivityKit
import SwiftUI
import WidgetKit

/// The short text for the small places: the percent while the run is under way, and how it ended on the last card.
private func liveActivityShortText(_ card: LiveActivityProgress) -> String {
    // A last card says how the run ended; a percent there could read as still running.
    card.finished ? (card.endText ?? "Done") : "\(card.percent)%"
}

/// The bar and the numbers shared by every presentation.
@available(macOS 27.3, *)
private struct LiveActivityProgressLine: View {
    /// The card to draw.
    let card: LiveActivityProgress

    /// A title, a progress bar and the percent, plus the waiting count when others are queued.
    var body: some View {
        // The three parts stacked, left aligned.
        VStack(alignment: .leading, spacing: 4) {
            // The job's name.
            // One line only, so a long name never grows the card.
            Text(card.title).font(.headline).lineLimit(1)
            // The bar, filled by the whole percent.
            ProgressView(value: Double(card.percent), total: 100)
            // The percent, then the waiting count when there is one.
            HStack {
                // Digits of equal width stop the text jiggling as numbers change.
                Text(liveActivityShortText(card)).monospacedDigit()
                // "N more waiting" only while a run still has jobs behind this one.
                if let more = LiveActivityRules.waitingText(card.waiting), !card.finished {
                    // Push the waiting text to the far side.
                    Spacer()
                    // Quieter than the percent.
                    Text(more).foregroundStyle(.secondary)
                }
            }
            // Small type for the whole row.
            .font(.caption)
        }
    }
}

/// The widget for one queue run: full card, and the four small Dynamic Island shapes.
@available(macOS 27.3, *)
struct MeedyaMuxerActivityWidget: Widget {
    /// Describes the activity: the card for the lock screen and menu bar, and the Dynamic Island parts.
    var body: some WidgetConfiguration {
        // The activity type, its full card and its Dynamic Island parts.
        ActivityConfiguration(for: MeedyaMuxerActivityAttributes.self) { context in
            // The full card.
            LiveActivityProgressLine(card: context.state).padding()
        } dynamicIsland: { context in
            // The four Dynamic Island shapes.
            DynamicIsland {
                // Expanded: the whole card across the bottom, the percent at the trailing side.
                // The job name on the leading side.
                DynamicIslandExpandedRegion(.leading) { Text(context.state.title).lineLimit(1) }
                // The percent on the trailing side.
                DynamicIslandExpandedRegion(.trailing) { Text(liveActivityShortText(context.state)).monospacedDigit() }
                // The whole card along the bottom.
                DynamicIslandExpandedRegion(.bottom) { LiveActivityProgressLine(card: context.state) }
            } compactLeading: {
                // Compact, leading side: a small mark.
                // A film symbol stands for the app.
                Image(systemName: "film")
            } compactTrailing: {
                // Compact, trailing side: the percent.
                // The percent with its sign, or how the run ended.
                Text(liveActivityShortText(context.state)).monospacedDigit()
            } minimal: {
                // Minimal (another app's activity is also showing): the percent only.
                // Just the number, because space is tight; a symbol once the run has ended.
                if context.state.finished {
                    Image(systemName: (context.state.endText ?? "Done") == "Done" ? "checkmark"
                          : context.state.endText == "Stopped" ? "stop.fill" : "exclamationmark")
                } else {
                    Text("\(context.state.percent)").monospacedDigit()
                }
            }
        }
    }
}

/// The add-on's entry point: the one widget above.
@available(macOS 27.3, *)
@main
struct MeedyaMuxerLiveActivityBundle: WidgetBundle {
    /// The widgets this add-on offers.
    // Only one widget, so the body is that one.
    var body: some Widget { MeedyaMuxerActivityWidget() }
}
