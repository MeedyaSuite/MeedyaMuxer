// Two small views for the Remuxing input rows: a row that folds its buttons into a menu when narrow, and a row that can be selected (D-533).
// Copyright © 2026 MWBM Partners. All rights reserved.

// No app state is used here, so tests/input_row_layout_check.swift can build these views with stand-in content and measure them.
// How it fits the project: InputFileRow.swift puts each listed file's name column, buttons and menu into `FoldingRow`, and wraps the whole
// row in `SelectableRow`, which turns clicks, the arrow keys and the Delete key into the closures the window gives it.
import SwiftUI

/// A row with a left part and an actions part. When the whole row fits at its natural width the full buttons are shown beside a "..." menu;
/// when it does not, only the "..." menu (which then holds every action) is shown.
struct FoldingRow<Left: View, Full: View, Folded: View>: View {
    /// The width the left part asks for when the row is measured; long file names are cut to this, so they do not decide the fold.
    static var leftIdealWidth: CGFloat { 240 }
    /// The left part: the file's name, status and notes.
    let left: Left
    /// The right part when there is room: the buttons and the menu.
    let full: Full
    /// The right part when there is not: the menu alone.
    let folded: Folded

    /// Creates the row from three builders.
    init(@ViewBuilder left: () -> Left, @ViewBuilder full: () -> Full, @ViewBuilder folded: () -> Folded) {
        self.left = left()
        self.full = full()
        self.folded = folded()
    }

    /// The first layout that fits across the available width, else the folded one.
    var body: some View {
        // ViewThatFits picks the first child whose natural width fits; the last one is used when none does.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top) {
                left.frame(minWidth: 0, idealWidth: Self.leftIdealWidth, maxWidth: .infinity, alignment: .leading)
                full.fixedSize()
            }
            HStack(alignment: .top) {
                left.frame(minWidth: 0, idealWidth: Self.leftIdealWidth, maxWidth: .infinity, alignment: .leading)
                folded.fixedSize()
            }
        }
    }
}

/// A row that can be selected: a click selects it, Up and Down move the selection, Delete removes it.
/// Delete reaches the row only when the row itself has the keyboard focus, so it never fires while a text field in the row is being edited
/// (a field being edited has the focus and uses Delete itself).
struct SelectableRow<Content: View>: View {
    /// True when this row is the selected one.
    let isSelected: Bool
    /// True when the keyboard moved the selection here, so the row takes the keyboard focus (and the next arrow key keeps working).
    let wantsFocus: Bool
    /// Called when the row is clicked.
    let select: () -> Void
    /// Called when Delete is pressed on the row.
    let remove: () -> Void
    /// Called with -1 for Up and 1 for Down.
    let move: (Int) -> Void
    /// The row's content.
    let content: Content
    /// True while this row holds the keyboard focus.
    @FocusState private var focused: Bool

    /// Creates the row.
    init(isSelected: Bool, wantsFocus: Bool, select: @escaping () -> Void, remove: @escaping () -> Void,
         move: @escaping (Int) -> Void, @ViewBuilder content: () -> Content) {
        self.isSelected = isSelected
        self.wantsFocus = wantsFocus
        self.select = select
        self.remove = remove
        self.move = move
        self.content = content()
    }

    /// The content with a selection outline, a click that selects, and the keyboard commands (macOS 13: no key-press modifier).
    var body: some View {
        content
            // A clear outline in the accent colour marks the selected row; colour is not the only signal because the outline is also thicker.
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.accentColor, lineWidth: isSelected ? 2 : 0))
            // The row can hold the keyboard focus, which is what lets Delete and the arrow keys reach it.
            .focusable()
            .focused($focused)
            // A click on the row (not on a button or field in it) selects it and takes the focus.
            .onTapGesture { select(); focused = true }
            // Delete removes the selected row; macOS only sends it to the row when the row holds the focus.
            .onDeleteCommand(perform: remove)
            // Up and Down move the selection.
            .onMoveCommand { direction in
                switch direction {
                case .up: move(-1)
                case .down: move(1)
                default: break
                }
            }
            // When the keyboard moves the selection here, take the focus so the next key press arrives here.
            .onChange(of: wantsFocus) { wants in if wants { focused = true } }
            // VoiceOver says which row is selected.
            .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}
