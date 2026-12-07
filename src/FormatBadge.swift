// A small neutral text badge for a format or a quality (HDR10, Dolby Vision, Atmos, Lossless, 4K, ...), drawn by the app.
// Copyright © 2026 MWBM Partners. All rights reserved.

// No third-party logos or marks (#344): the words are plain descriptive text, as the reports already print them. The text is
// always present, so meaning never rests on colour or shape. Other tabs can use it later.

import SwiftUI

struct FormatBadge: View {
    let text: String
    /// One plain sentence saying what the badge means; shown as help and read by VoiceOver.
    var explain: String = ""

    var body: some View {
        Text(verbatim: text)
            .font(.caption.weight(.semibold))
            .lineLimit(1)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: 4).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color(nsColor: .separatorColor), lineWidth: 1))
            .help(explain.isEmpty ? text : explain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(text)
            .accessibilityHint(explain)
    }
}
