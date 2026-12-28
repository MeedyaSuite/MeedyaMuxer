// A small neutral text badge for a format or a quality (HDR10, Dolby Vision, Atmos, Lossless, 4K, ...), drawn by the app.
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: PropertiesView.swift shows one of these for each fact in a file's summary (for example HDR10, Dolby Vision,
// Atmos, Lossless, 4K); the words come from the Properties model, not from this file. Rules: only the app's own plain
// text is drawn (no third-party logos or pictures: #344, enforced by tests/test_properties_view.py), and the text is always
// shown, so the meaning never depends on colour. SwiftUI view: https://developer.apple.com/documentation/swiftui

// No third-party logos or marks (#344): the words are plain descriptive text, as the reports already print them. The text is
// always present, so meaning never rests on colour or shape. Other tabs can use it later.

// SwiftUI: View, Text, shapes, colours and the accessibility modifiers.
import SwiftUI

/// A small rounded label showing `text`, with an optional one-sentence explanation as hover help and for VoiceOver.
struct FormatBadge: View {
    // The label words, shown as they are.
    let text: String
    /// One plain sentence saying what the badge means; shown as help and read by VoiceOver.
    // Empty by default: with no sentence, the hover help falls back to the badge text.
    var explain: String = ""

    /// The badge's drawing: the text, then a padded, outlined rounded box, then the help and accessibility settings.
    var body: some View {
        // Draw the string as given (verbatim: no Markdown or localisation lookup).
        Text(verbatim: text)
            // Small, semi-bold type.
            .font(.caption.weight(.semibold))
            // Never wrap onto a second line.
            .lineLimit(1)
            // Space left and right.
            .padding(.horizontal, 6)
            // Space above and below.
            .padding(.vertical, 2)
            // Fill: the system's control background colour (follows light and dark mode).
            .background(RoundedRectangle(cornerRadius: 4).fill(Color(nsColor: .controlBackgroundColor)))
            // Outline: the system separator colour, 1 point wide.
            .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color(nsColor: .separatorColor), lineWidth: 1))
            // Tooltip on hover: the explanation, or the text itself when there is none.
            .help(explain.isEmpty ? text : explain)
            // Present the badge to VoiceOver as one item and ignore any inner parts.
            .accessibilityElement(children: .ignore)
            // VoiceOver reads the text as the label.
            .accessibilityLabel(text)
            // and the explanation as the hint.
            .accessibilityHint(explain)
    }
}
