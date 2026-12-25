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

/// The fixed measurements every option panel shares, so every group lines up the same way (owner's report on build 102).
enum OptionLayout {
    /// How far a sub-option sits in from its parent: one fixed step, the same everywhere.
    static let indentStep: CGFloat = 20
    /// How far a grey explanatory line sits in from its tick box, so it lines up with the label text and not the tick.
    static let captionInset: CGFloat = 20
    /// The narrowest a column of options is made; a window that cannot fit two of these shows one column.
    static let minColumnWidth: CGFloat = 300
    /// The widest a column grows, so the 'i' buttons stay near their labels.
    static let maxColumnWidth: CGFloat = 380
}

/// One option row: the tick box (and its label) on the left, the 'i' button in one column at the right edge of the options column.
struct OptionRowLine<Control: View, Info: View>: View {
    /// How many steps in from the column's left edge (0 for a main option, 1 for a sub-option).
    let level: Int
    /// The tick box with its label.
    let control: Control
    /// The 'i' button.
    let info: Info

    /// Takes the two parts as builders.
    init(level: Int = 0, @ViewBuilder control: () -> Control, @ViewBuilder info: () -> Info) {
        self.level = level
        self.control = control()
        self.info = info()
    }

    /// The label side takes all the spare width, which pushes every 'i' to the same x position.
    var body: some View {
        HStack(spacing: 6) {
            control.frame(maxWidth: .infinity, alignment: .leading)
            info
        }
        .padding(.leading, CGFloat(level) * OptionLayout.indentStep)
    }
}

/// A grey explanatory line under an option, lined up with the label text (not the tick box) of the row it belongs to.
struct OptionCaptionLine: View {
    /// The words.
    let text: String
    /// The same level as the row above it.
    var level: Int = 0

    /// Small grey text that wraps instead of being cut off.
    var body: some View {
        Text(text).font(.caption).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, CGFloat(level) * OptionLayout.indentStep + OptionLayout.captionInset)
    }
}

/// The grid of option blocks under one group heading: as many columns as the width allows, never wider than a comfortable column.
/// A block is one parent option with its sub-options and grey lines; it is never split across columns.
struct OptionGrid: Layout {
    /// The gap between columns and between blocks.
    static let spacing: CGFloat = 16

    /// How many columns fit in `width`: 1 when narrow, more when wide (the pure rule, tested on its own).
    static func columnCount(width: CGFloat, minimum: CGFloat = OptionLayout.minColumnWidth, spacing: CGFloat = OptionGrid.spacing) -> Int {
        // A width that is not real (zero, negative, infinite) gives one column.
        guard width.isFinite, width >= minimum else { return 1 }
        return max(1, Int(((width + spacing) / (minimum + spacing)).rounded(.down)))
    }

    /// The width of each column: an equal share, but never wider than the comfortable maximum so each 'i' stays near its label.
    static func columnWidth(width: CGFloat, count: Int, spacing: CGFloat = OptionGrid.spacing) -> CGFloat {
        let share = (width - spacing * CGFloat(count - 1)) / CGFloat(count)
        return min(OptionLayout.maxColumnWidth, max(0, share))
    }

    /// Where each block goes: each block in turn joins the shortest column (first column on a tie), so the order reads left to
    /// right along the top and the columns stay level. Returns the block frames and the total height.
    private func arrange(width: CGFloat, subviews: Subviews) -> (frames: [CGRect], height: CGFloat) {
        let count = Self.columnCount(width: width)
        let colWidth = Self.columnWidth(width: width, count: count)
        var heights = [CGFloat](repeating: 0, count: count)
        var frames: [CGRect] = []
        for view in subviews {
            let column = heights.indices.min { heights[$0] < heights[$1] } ?? 0
            let size = view.sizeThatFits(ProposedViewSize(width: colWidth, height: nil))
            let top = heights[column] == 0 ? 0 : heights[column] + 5
            frames.append(CGRect(x: CGFloat(column) * (colWidth + Self.spacing), y: top, width: colWidth, height: size.height))
            heights[column] = top + size.height
        }
        return (frames, heights.max() ?? 0)
    }

    /// The grid takes all the width it is offered (so the disclosure group cannot centre it) and the height of its tallest column.
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? OptionLayout.minColumnWidth
        return CGSize(width: width, height: arrange(width: width, subviews: subviews).height)
    }

    /// Puts every block at its place, left aligned.
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let result = arrange(width: bounds.width, subviews: subviews)
        for (view, frame) in zip(subviews, result.frames) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: frame.height))
        }
    }
}
