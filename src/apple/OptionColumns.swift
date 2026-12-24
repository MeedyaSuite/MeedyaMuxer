// The format row and the two-column frame of the option panels (issue #709).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Pure layout, no app types: the Batch Defaults panel and the per-file editor use these, and tests/format_row_layout_check.swift
// hosts them with stand-in text to measure that the row stays tidy while a file is being read and when it is ready.
// Cause of #709: the format picker was `.fixedSize()`, so when no file had been read yet and every format (video and sound-only,
// about ten) was offered, the picker was wider than its column. The two columns share the width, so the right-hand column was
// squeezed to a sliver and its text wrapped one character per line, which made the row tall with blank gaps around the buttons.
import SwiftUI

/// The "Format" label and the segmented picker of output formats, kept on one line and never wider than the room it is given.
struct FormatRow: View {
    /// The formats offered, in order; the chosen one stays visible even when it is not in the list so its reason can be shown.
    let formats: [String]
    /// The chosen format (its stored value is its label).
    @Binding var selection: String
    /// The widest the picker grows to; the segments share what room there is, so many formats never push a neighbour aside.
    static let pickerMaxWidth: CGFloat = 420

    /// The label and the picker on one line, left aligned.
    var body: some View {
        // Label then picker; the spacer on the right keeps them to the left instead of stretching the picker.
        HStack(spacing: 8) {
            // Visible label (the picker's own title is hidden).
            Text("Format").fixedSize()
            // Segmented chooser. The current choice stays visible even when a file cannot have it.
            Picker("Format", selection: $selection) {
                ForEach(formats.contains(selection) ? formats : [selection] + formats, id: \.self) { Text($0).tag($0) }
            }
            .labelsHidden()
            .pickerStyle(.segmented)
            // Flexible up to a limit, never a fixed size: it shrinks with its column.
            .frame(maxWidth: Self.pickerMaxWidth)
            .help("Only formats that can hold these tracks without re-encoding are offered.")
            Spacer(minLength: 0)
        }
    }
}

/// Two option columns side by side, each at least `minimumColumn` wide, so neither is ever squeezed to a sliver.
struct TwoColumnOptions<Left: View, Right: View>: View {
    /// The least width of a column.
    static var minimumColumn: CGFloat { 240 }
    /// The left column's content.
    let left: Left
    /// The right column's content.
    let right: Right

    /// Takes the two columns as builders.
    init(@ViewBuilder left: () -> Left, @ViewBuilder right: () -> Right) {
        self.left = left()
        self.right = right()
    }

    /// The two columns, top aligned, each sharing the width equally above its minimum.
    var body: some View {
        // Top aligned so the format row sits at the top of the left column with no gap above it.
        HStack(alignment: .top, spacing: 24) {
            left.frame(minWidth: Self.minimumColumn, maxWidth: .infinity, alignment: .topLeading)
            right.frame(minWidth: Self.minimumColumn, maxWidth: .infinity, alignment: .topLeading)
        }
    }
}
