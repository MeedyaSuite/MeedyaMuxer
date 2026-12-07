// The Language box with suggestions that appear under it as you type (#367, D-220).
// Copyright © 2026 MWBM Partners. All rights reserved.
// File purpose: the Language text box (used where a track's language tag is typed) with a list of suggestions that drops
// down under it as the person types, and Up, Down, Return, Escape and Tab behave as in a normal combo box.
// How it fits: LanguageSuggestionField is the SwiftUI view other screens use; LanguageTagComposer.Suggestion (defined
// elsewhere in src) is one suggestion (a title and a language tag); SuggestionList is the list logic with no window;
// SuggestionPanel and SuggestionCell draw it. Tests: tests/language_field_check.swift checks SuggestionList on its own.
// AppKit text fields and panels: https://developer.apple.com/documentation/appkit
// NSViewRepresentable: https://developer.apple.com/documentation/swiftui/nsviewrepresentable

// AppKit gives the real text field, table and floating panel. https://developer.apple.com/documentation/appkit
import AppKit
// SwiftUI is needed for @Binding and the NSViewRepresentable bridge. https://developer.apple.com/documentation/swiftui
import SwiftUI

// The app supports macOS 13, where SwiftUI cannot see Up, Down, Return or Escape in a text box (its key handler arrived in macOS 14),
// so the box is an AppKit text field and its list is a small panel under it, the standard AppKit pattern. The rules of
// the list are in `SuggestionList` and `LanguageTagComposer.suggestions`, which need no window and are checked by
// tests/language_field_check.swift. Nothing here decides what a valid tag is: the worker still checks every tag.

/// What is listed and which row is chosen. It has no window, so its rules (wrap-round selection, Escape to close) can be checked on their own.
/// A class (not a struct) because the Coordinator keeps one and mutates it over the life of the field.
final class SuggestionList {
    // The suggestions currently listed. private(set): only this class changes them.
    private(set) var rows: [LanguageTagComposer.Suggestion] = []
    /// The chosen row, or -1 when none is: Return then keeps exactly what was typed.
    private(set) var selected = -1
    // True after Escape until the next keystroke, so the list can be hidden without losing its rows.
    private(set) var dismissed = false

    // The list is showing when it has rows and has not been dismissed.
    var visible: Bool { !rows.isEmpty && !dismissed }

    /// New rows after a keystroke. Nothing is chosen, so typing and pressing Return never changes the typed text.
    /// Also clears an earlier Escape, so the list can reappear.
    func update(_ new: [LanguageTagComposer.Suggestion]) {
        // Replace the rows.
        rows = new
        // Choose nothing.
        selected = -1
        // Show again.
        dismissed = false
    }

    /// Down is +1, Up is -1; both wrap round. False (not used) when the list is not showing.
    /// - Parameter step: +1 or -1.
    /// - Returns: true when the key was used by the list, so the caller can stop the key reaching the text field.
    func move(_ step: Int) -> Bool {
        // Not showing: leave the key to the field.
        guard visible else { return false }
        // With nothing chosen, Down picks the first row and Up picks the last.
        if selected < 0 { selected = step > 0 ? 0 : rows.count - 1 }
        // Otherwise move by step and wrap with modulo; adding rows.count first keeps the sum from going negative when stepping up from row 0.
        else { selected = (selected + step + rows.count) % rows.count }
        // The key was used.
        return true
    }

    /// The chosen row, when the list is showing and a row is chosen; nil otherwise (Return then keeps what was typed).
    func choice() -> LanguageTagComposer.Suggestion? {
        // Both conditions, then the row; `indices.contains` also guards against an out-of-range selection.
        visible && rows.indices.contains(selected) ? rows[selected] : nil
    }

    /// Escape: closes the list. False when it was not showing, so Escape goes on to whatever else it does.
    func dismiss() -> Bool {
        // Not showing: the key is not ours.
        guard visible else { return false }
        // Hide but keep the rows; the next keystroke shows them again.
        dismissed = true
        // The key was used.
        return true
    }

    /// Forget all rows and the selection, as after a row has been picked.
    func clear() {
        // No rows.
        rows = []
        // No selection.
        selected = -1
        // Not dismissed (nothing to dismiss).
        dismissed = false
    }
}

/// A text field whose list of suggestions is shown under it. NSViewRepresentable lets SwiftUI host a real NSTextField,
/// which is needed because macOS 13 SwiftUI cannot see the arrow, Return or Escape keys in a text box.
struct LanguageSuggestionField: NSViewRepresentable {
    // Two-way link to the text the caller keeps. https://developer.apple.com/documentation/swiftui/binding
    @Binding var text: String
    // True greys the field out and hides the list.
    var disabled = false
    // The tooltip shown on the field.
    var help = ""
    /// The rows for what has been typed (the worker's lists, loaded once, are held by the caller).
    var suggest: (String) -> [LanguageTagComposer.Suggestion]
    /// Called with the tag when a row is chosen, so the caller can keep it among the recent ones.
    // Defaults to doing nothing, so callers that do not care need not pass it.
    var picked: (String) -> Void = { _ in }

    /// SwiftUI asks for the helper object (the Coordinator) that receives the text field's events.
    func makeCoordinator() -> Coordinator { Coordinator(self) }

    /// Create the AppKit text field once. The context carries the coordinator.
    func makeNSView(context: Context) -> NSTextField {
        // Start with the caller's text.
        let field = NSTextField(string: text)
        // Hint shown while the field is empty.
        field.placeholderString = "Language"
        // Draw a border like a normal text box.
        field.isBezeled = true
        // Rounded border style.
        field.bezelStyle = .roundedBezel
        // One line only: Return is a key press, not a new line.
        field.usesSingleLineMode = true
        // Cut long text with an ellipsis at the end.
        field.lineBreakMode = .byTruncatingTail
        // The coordinator gets editing events (typing, Return, Escape).
        field.delegate = context.coordinator
        // VoiceOver reads this label.
        field.setAccessibilityLabel("Language tag")
        // Let the coordinator find the field again.
        context.coordinator.field = field
        // Hand the field to SwiftUI.
        return field
    }

    /// Called when SwiftUI's state changes: bring the field in step.
    func updateNSView(_ field: NSTextField, context: Context) {
        // Keep the coordinator's copy of the view current, so it uses the latest closures and binding.
        context.coordinator.parent = self
        // Write the text only when it differs, so the cursor and editing are not disturbed.
        if field.stringValue != text { field.stringValue = text }
        // Enable or disable the field.
        field.isEnabled = !disabled
        // Set the tooltip.
        field.toolTip = help
        // A disabled field must not leave its list on screen.
        if disabled { context.coordinator.hide() }
    }

    /// Called when SwiftUI removes the field: close the floating panel so it does not stay behind.
    static func dismantleNSView(_ field: NSTextField, coordinator: Coordinator) { coordinator.hide() }

    /// The helper that receives the text field's events and owns the list and the panel.
    final class Coordinator: NSObject, NSTextFieldDelegate {
        // The current view value (replaced on every update).
        var parent: LanguageSuggestionField
        // The field, held weakly so it does not keep the field alive.
        weak var field: NSTextField?
        // The list logic for this field.
        let list = SuggestionList()
        // The floating panel, made when first needed.
        private var panel: SuggestionPanel?

        /// Keep the view value it was made from.
        init(_ parent: LanguageSuggestionField) { self.parent = parent }

        /// Called after every change to the text.
        func controlTextDidChange(_ notification: Notification) {
            // Get the field that changed; ignore anything else.
            guard let field = notification.object as? NSTextField else { return }
            // Copy the text to the caller's binding.
            parent.text = field.stringValue
            // Ask the caller for suggestions for the new text and put them in the list.
            list.update(parent.suggest(field.stringValue))
            // Show, move or close the panel to match.
            refresh()
            // When there are suggestions:
            if list.visible {
                // Tell VoiceOver how many there are (with the correct singular and plural) and how to choose one.
                announce("\(list.rows.count) language suggestion\(list.rows.count == 1 ? "" : "s"). Use Down to choose one.")
            }
        }

        /// Editing ended (focus left the field): close the panel.
        func controlTextDidEndEditing(_ notification: Notification) { hide() }

        /// Up, Down, Return, Escape and Tab while the list is showing. True means the key was used here; false lets the field handle it.
        /// - Parameter selector: the AppKit command the key press maps to.
        func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            // Choose by the command the text field would have run.
            switch selector {
            // Down arrow.
            case #selector(NSResponder.moveDown(_:)):
                // Move the choice down.
                return step(1)
            // Up arrow.
            case #selector(NSResponder.moveUp(_:)):
                // Move the choice up.
                return step(-1)
            // Return.
            case #selector(NSResponder.insertNewline(_:)):
                // With a row chosen, take it and stop the key; otherwise Return keeps exactly what was typed.
                if let row = list.choice() { accept(row); return true }
                // Close the list.
                hide()
                // Let the field handle Return (for example to end editing).
                return false
            // Escape.
            case #selector(NSResponder.cancelOperation(_:)):
                // Close the list if it was showing and stop the key.
                if list.dismiss() { refresh(); return true }
                // Not showing: let Escape do what it normally does.
                return false
            // Tab and Shift-Tab.
            case #selector(NSResponder.insertTab(_:)), #selector(NSResponder.insertBacktab(_:)):
                // Close the list so it does not stay when focus moves on.
                hide()
                // Let focus move.
                return false
            // Any other command.
            default:
                // Not ours.
                return false
            }
        }

        /// Move the choice by one row and show it. Returns false when the list is not showing so the arrow key falls through to the field.
        private func step(_ by: Int) -> Bool {
            // Move, or do nothing when the list is not showing.
            guard list.move(by) else { return false }
            // Redraw the panel with the new selected row.
            refresh()
            // Find the chosen row (a conditional expression that gives nil when none is chosen).
            if let row = list.rows.indices.contains(list.selected) ? list.rows[list.selected] : nil {
                // Tell VoiceOver the name and tag of the new row.
                announce("\(row.title), \(row.tag)")
            }
            // The key was used.
            return true
        }

        /// Take a row: put its tag in the field and tell the caller.
        /// Side effects: changes the caller's binding and the text field, places the cursor at the end, calls `picked`, then closes the list.
        func accept(_ row: LanguageTagComposer.Suggestion) {
            // Update the caller's text.
            parent.text = row.tag
            // Update the visible field.
            field?.stringValue = row.tag
            // Put the cursor after the last character: NSString length counts in UTF-16 units, which is what NSRange wants.
            if let editor = field?.currentEditor() { editor.selectedRange = NSRange(location: (row.tag as NSString).length, length: 0) }
            // Tell the caller which tag was chosen.
            parent.picked(row.tag)
            // Forget the rows.
            list.clear()
            // Close the panel.
            hide()
        }

        /// Show, move or close the panel to match the list: it closes when the list is not showing or the field has no window.
        func refresh() {
            // Guard-let: field is the weak field (Swift 5.7 shorthand); without a field, a visible list or a window, hide and stop.
            guard let field, list.visible, field.window != nil else { hide(); return }
            // Make the panel the first time.
            if panel == nil {
                // A new panel.
                let made = SuggestionPanel()
                // When a row is clicked, accept it. [weak self] avoids a retain cycle between the coordinator and the panel.
                made.chosen = { [weak self] row in self?.accept(row) }
                // Keep it.
                panel = made
            }
            // Show the rows with the chosen one highlighted, placed under the field.
            panel?.show(list.rows, selected: list.selected, under: field)
        }

        /// Close the panel and forget it, so the next show builds a fresh one.
        func hide() {
            // Remove and hide the window.
            panel?.close(from: field)
            // Release it.
            panel = nil
        }

        /// Post a spoken announcement for VoiceOver users.
        private func announce(_ text: String) {
            // Without a field there is nothing to announce against.
            guard let field else { return }
            // Announcement at high priority so VoiceOver speaks it at once.
            NSAccessibility.post(element: field, notification: .announcementRequested,
                                 userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        }
    }
}

/// The borderless list under the field. It never takes the keyboard from the field (it cannot become key or main window),
/// so the person keeps typing in the box while the list is open.
/// NSPanel is a window; the two protocols make it supply and handle table rows.
private final class SuggestionPanel: NSPanel, NSTableViewDataSource, NSTableViewDelegate {
    // Called when a row is clicked.
    var chosen: (LanguageTagComposer.Suggestion) -> Void = { _ in }
    // Rows currently shown.
    private var rows: [LanguageTagComposer.Suggestion] = []
    // The table of rows.
    private let table = NSTableView()
    // The scroll container the table sits in.
    private let scroll = NSScrollView()
    // Height of each row in points.
    private static let rowHeight: CGFloat = 24

    // Never become the key window: the text field must keep the keyboard.
    override var canBecomeKey: Bool { false }
    // Never become the main window.
    override var canBecomeMain: Bool { false }

    /// Build the panel once; the content is set up here, rows come later.
    init() {
        // A small starting frame; the real frame is set in show().
        super.init(contentRect: NSRect(x: 0, y: 0, width: 380, height: 100),
                   // No title bar, and clicking it does not activate the app (nonactivatingPanel).
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        // Allow the rounded corners to show through.
        isOpaque = false
        // Transparent window background; the scroll view draws its own.
        backgroundColor = .clear
        // A shadow like a menu.
        hasShadow = true
        // Float above normal windows, at the level of pop-up menus.
        level = .popUpMenu
        // Keep the object alive when closed; it is reused.
        isReleasedWhenClosed = false
        // One table column for the row view.
        let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("suggestion"))
        // Let the column fill the width.
        column.resizingMask = .autoresizingMask
        // Add it to the table.
        table.addTableColumn(column)
        // No column header.
        table.headerView = nil
        // Fixed row height.
        table.rowHeight = Self.rowHeight
        // No gaps between rows.
        table.intercellSpacing = NSSize(width: 0, height: 0)
        // Normal highlighting for the chosen row.
        table.selectionHighlightStyle = .regular
        // Rows can be unselected.
        table.allowsEmptySelection = true
        // Standard control colour.
        table.backgroundColor = .controlBackgroundColor
        // The panel provides the rows.
        table.dataSource = self
        // The panel handles row views.
        table.delegate = self
        // Clicks go to this panel...
        table.target = self
        // ...and call `clicked`.
        table.action = #selector(clicked)
        // VoiceOver label for the list.
        table.setAccessibilityLabel("Language suggestions")
        // Table inside the scroll view.
        scroll.documentView = table
        // No scroll bar: the list is short.
        scroll.hasVerticalScroller = false
        // Draw a background.
        scroll.drawsBackground = true
        // A layer is needed for the rounded border.
        scroll.wantsLayer = true
        // Rounded corners.
        scroll.layer?.cornerRadius = 6
        // Thin border.
        scroll.layer?.borderWidth = 0.5
        // Border in the standard separator colour.
        scroll.layer?.borderColor = NSColor.separatorColor.cgColor
        // Clip the table to the rounded corners.
        scroll.layer?.masksToBounds = true
        // The scroll view is the panel's content.
        contentView = scroll
    }

    /// Fill the panel with the rows, highlight the chosen one and place the panel just below the field.
    /// - Parameters: new rows; selected row (-1 for none); field the panel is placed under.
    /// Side effects: adds the panel as a child window of the field's window, so it moves with it.
    func show(_ new: [LanguageTagComposer.Suggestion], selected: Int, under field: NSTextField) {
        // Without a window there is nowhere to show it.
        guard let window = field.window else { return }
        // Replace the rows.
        rows = new
        // Redraw the table.
        table.reloadData()
        // A valid selected row:
        if rows.indices.contains(selected) {
            // Highlight it.
            table.selectRowIndexes(IndexSet(integer: selected), byExtendingSelection: false)
            // Scroll it into view.
            table.scrollRowToVisible(selected)
        // None chosen:
        } else {
            // Clear the highlight.
            table.deselectAll(nil)
        }
        // Height is the number of rows plus 2 points for the border.
        let height = CGFloat(rows.count) * Self.rowHeight + 2
        // The field's rectangle in screen coordinates: convert to window coordinates, then to the screen.
        let anchor = window.convertToScreen(field.convert(field.bounds, to: nil))
        // At least 380 points wide, or as wide as the field.
        let width = max(anchor.width, 380)
        // Place it directly below the field with a 2 point gap (screen y runs upward, so below is a lower y).
        setFrame(NSRect(x: anchor.minX, y: anchor.minY - height - 2, width: width, height: height), display: true)
        // Attach to the field's window if not attached already.
        if parent !== window {
            // Detach from any other window.
            parent?.removeChildWindow(self)
            // Make it a child of this window, so it stays above and moves with it.
            window.addChildWindow(self, ordered: .above)
        }
        // Show it without making it the key window.
        orderFront(nil)
    }

    /// Remove the panel from its parent window and hide it. The `field` argument is not used.
    func close(from field: NSTextField?) {
        // Detach from the window.
        parent?.removeChildWindow(self)
        // Hide it.
        orderOut(nil)
    }

    /// Called by the table when a row is clicked.
    @objc private func clicked() {
        // The row that was clicked (-1 if none).
        let row = table.clickedRow
        // Report a valid row to the owner.
        if rows.indices.contains(row) { chosen(rows[row]) }
    }

    /// How many rows the table has.
    func numberOfRows(in tableView: NSTableView) -> Int { rows.count }

    /// Make the view for a row: one SuggestionCell showing that suggestion.
    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        // A new cell.
        let cell = SuggestionCell()
        // Fill it.
        cell.set(rows[row])
        // Hand it to the table.
        return cell
    }
}

/// One row: the name on the left, the tag it puts in the box on the right (in a fixed-width font).
private final class SuggestionCell: NSTableCellView {
    // The language's name.
    private let name = NSTextField(labelWithString: "")
    // The tag, such as "en" or "pt-BR".
    private let code = NSTextField(labelWithString: "")

    /// Build the two labels and their layout.
    override init(frame: NSRect) {
        // Set up the base view.
        super.init(frame: frame)
        // Truncate a long name with an ellipsis.
        name.lineBreakMode = .byTruncatingTail
        // The tag in a fixed-width font.
        code.font = .monospacedSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        // Align the tag to the right.
        code.alignment = .right
        // For both labels:
        for label in [name, code] {
            // Let the constraints below place them.
            label.translatesAutoresizingMaskIntoConstraints = false
            // Add them to the cell.
            addSubview(label)
        }
        // Tell NSTableCellView which label is its main text.
        textField = name
        // Activate the layout constraints together (Auto Layout).
        NSLayoutConstraint.activate([
            // Name starts 8 points from the left.
            name.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            // Name centred vertically.
            name.centerYAnchor.constraint(equalTo: centerYAnchor),
            // Tag ends 8 points from the right.
            code.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            // Tag centred vertically.
            code.centerYAnchor.constraint(equalTo: centerYAnchor),
            // Name never overlaps the tag (at least 8 points apart).
            name.trailingAnchor.constraint(lessThanOrEqualTo: code.leadingAnchor, constant: -8),
        ])
        // The tag is never squeezed.
        code.setContentCompressionResistancePriority(.required, for: .horizontal)
        // The name shrinks first.
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    }

    /// Required by NSView for loading from a file; this view is never loaded that way.
    required init?(coder: NSCoder) { fatalError("not used") }

    /// Fill the cell with one suggestion.
    func set(_ row: LanguageTagComposer.Suggestion) {
        // Set the name.
        name.stringValue = row.title
        // Set the tag.
        code.stringValue = row.tag
        // VoiceOver reads the name then the tag.
        setAccessibilityLabel("\(row.title), \(row.tag)")
    }

    /// Called by AppKit when the row's background changes (for example when the row is selected).
    override var backgroundStyle: NSView.BackgroundStyle {
        // On a selected row the tag uses the selected-text colour so it stays readable, otherwise the secondary grey.
        didSet { code.textColor = backgroundStyle == .emphasized ? .alternateSelectedControlTextColor : .secondaryLabelColor }
    }
}
