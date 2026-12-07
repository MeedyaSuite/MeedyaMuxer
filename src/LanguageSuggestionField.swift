// The Language box with suggestions that appear under it as you type (#367, D-220).
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import SwiftUI

// The app supports macOS 13, where SwiftUI cannot see Up, Down, Return or Escape in a text box (its key handler arrived in macOS 14),
// so the box is an AppKit text field and its list is a small panel under it, the standard AppKit pattern. The rules of
// the list are in `SuggestionList` and `LanguageTagComposer.suggestions`, which need no window and are checked by
// tests/language_field_check.swift. Nothing here decides what a valid tag is: the worker still checks every tag.

/// What is listed and which row is chosen. No window, so it can be checked on its own.
final class SuggestionList {
    private(set) var rows: [LanguageTagComposer.Suggestion] = []
    /// The chosen row, or -1 when none is: Return then keeps exactly what was typed.
    private(set) var selected = -1
    private(set) var dismissed = false

    var visible: Bool { !rows.isEmpty && !dismissed }

    /// New rows after a keystroke. Nothing is chosen, so typing and pressing Return never changes the typed text.
    func update(_ new: [LanguageTagComposer.Suggestion]) {
        rows = new
        selected = -1
        dismissed = false
    }

    /// Down is +1, Up is -1; both wrap round. False (not used) when the list is not showing.
    func move(_ step: Int) -> Bool {
        guard visible else { return false }
        if selected < 0 { selected = step > 0 ? 0 : rows.count - 1 }
        else { selected = (selected + step + rows.count) % rows.count }
        return true
    }

    /// The chosen row, when the list is showing and a row is chosen.
    func choice() -> LanguageTagComposer.Suggestion? {
        visible && rows.indices.contains(selected) ? rows[selected] : nil
    }

    /// Escape: closes the list. False when it was not showing, so Escape goes on to whatever else it does.
    func dismiss() -> Bool {
        guard visible else { return false }
        dismissed = true
        return true
    }

    func clear() {
        rows = []
        selected = -1
        dismissed = false
    }
}

/// A text field whose list of suggestions is shown under it.
struct LanguageSuggestionField: NSViewRepresentable {
    @Binding var text: String
    var disabled = false
    var help = ""
    /// The rows for what has been typed (the worker's lists, loaded once, are held by the caller).
    var suggest: (String) -> [LanguageTagComposer.Suggestion]
    /// Called with the tag when a row is chosen, so the caller can keep it among the recent ones.
    var picked: (String) -> Void = { _ in }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSTextField {
        let field = NSTextField(string: text)
        field.placeholderString = "Language"
        field.isBezeled = true
        field.bezelStyle = .roundedBezel
        field.usesSingleLineMode = true
        field.lineBreakMode = .byTruncatingTail
        field.delegate = context.coordinator
        field.setAccessibilityLabel("Language tag")
        context.coordinator.field = field
        return field
    }

    func updateNSView(_ field: NSTextField, context: Context) {
        context.coordinator.parent = self
        if field.stringValue != text { field.stringValue = text }
        field.isEnabled = !disabled
        field.toolTip = help
        if disabled { context.coordinator.hide() }
    }

    static func dismantleNSView(_ field: NSTextField, coordinator: Coordinator) { coordinator.hide() }

    final class Coordinator: NSObject, NSTextFieldDelegate {
        var parent: LanguageSuggestionField
        weak var field: NSTextField?
        let list = SuggestionList()
        private var panel: SuggestionPanel?

        init(_ parent: LanguageSuggestionField) { self.parent = parent }

        func controlTextDidChange(_ notification: Notification) {
            guard let field = notification.object as? NSTextField else { return }
            parent.text = field.stringValue
            list.update(parent.suggest(field.stringValue))
            refresh()
            if list.visible {
                announce("\(list.rows.count) language suggestion\(list.rows.count == 1 ? "" : "s"). Use Down to choose one.")
            }
        }

        func controlTextDidEndEditing(_ notification: Notification) { hide() }

        /// Up, Down, Return, Escape and Tab while the list is showing. True means the key was used here.
        func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
            switch selector {
            case #selector(NSResponder.moveDown(_:)):
                return step(1)
            case #selector(NSResponder.moveUp(_:)):
                return step(-1)
            case #selector(NSResponder.insertNewline(_:)):
                if let row = list.choice() { accept(row); return true }
                hide()
                return false
            case #selector(NSResponder.cancelOperation(_:)):
                if list.dismiss() { refresh(); return true }
                return false
            case #selector(NSResponder.insertTab(_:)), #selector(NSResponder.insertBacktab(_:)):
                hide()
                return false
            default:
                return false
            }
        }

        private func step(_ by: Int) -> Bool {
            guard list.move(by) else { return false }
            refresh()
            if let row = list.rows.indices.contains(list.selected) ? list.rows[list.selected] : nil {
                announce("\(row.title), \(row.tag)")
            }
            return true
        }

        func accept(_ row: LanguageTagComposer.Suggestion) {
            parent.text = row.tag
            field?.stringValue = row.tag
            if let editor = field?.currentEditor() { editor.selectedRange = NSRange(location: (row.tag as NSString).length, length: 0) }
            parent.picked(row.tag)
            list.clear()
            hide()
        }

        /// Show, move or close the panel to match the list.
        func refresh() {
            guard let field, list.visible, field.window != nil else { hide(); return }
            if panel == nil {
                let made = SuggestionPanel()
                made.chosen = { [weak self] row in self?.accept(row) }
                panel = made
            }
            panel?.show(list.rows, selected: list.selected, under: field)
        }

        func hide() {
            panel?.close(from: field)
            panel = nil
        }

        private func announce(_ text: String) {
            guard let field else { return }
            NSAccessibility.post(element: field, notification: .announcementRequested,
                                 userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        }
    }
}

/// The borderless list under the field. It never takes the keyboard from the field.
private final class SuggestionPanel: NSPanel, NSTableViewDataSource, NSTableViewDelegate {
    var chosen: (LanguageTagComposer.Suggestion) -> Void = { _ in }
    private var rows: [LanguageTagComposer.Suggestion] = []
    private let table = NSTableView()
    private let scroll = NSScrollView()
    private static let rowHeight: CGFloat = 24

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 380, height: 100),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        level = .popUpMenu
        isReleasedWhenClosed = false
        let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("suggestion"))
        column.resizingMask = .autoresizingMask
        table.addTableColumn(column)
        table.headerView = nil
        table.rowHeight = Self.rowHeight
        table.intercellSpacing = NSSize(width: 0, height: 0)
        table.selectionHighlightStyle = .regular
        table.allowsEmptySelection = true
        table.backgroundColor = .controlBackgroundColor
        table.dataSource = self
        table.delegate = self
        table.target = self
        table.action = #selector(clicked)
        table.setAccessibilityLabel("Language suggestions")
        scroll.documentView = table
        scroll.hasVerticalScroller = false
        scroll.drawsBackground = true
        scroll.wantsLayer = true
        scroll.layer?.cornerRadius = 6
        scroll.layer?.borderWidth = 0.5
        scroll.layer?.borderColor = NSColor.separatorColor.cgColor
        scroll.layer?.masksToBounds = true
        contentView = scroll
    }

    func show(_ new: [LanguageTagComposer.Suggestion], selected: Int, under field: NSTextField) {
        guard let window = field.window else { return }
        rows = new
        table.reloadData()
        if rows.indices.contains(selected) {
            table.selectRowIndexes(IndexSet(integer: selected), byExtendingSelection: false)
            table.scrollRowToVisible(selected)
        } else {
            table.deselectAll(nil)
        }
        let height = CGFloat(rows.count) * Self.rowHeight + 2
        let anchor = window.convertToScreen(field.convert(field.bounds, to: nil))
        let width = max(anchor.width, 380)
        setFrame(NSRect(x: anchor.minX, y: anchor.minY - height - 2, width: width, height: height), display: true)
        if parent !== window {
            parent?.removeChildWindow(self)
            window.addChildWindow(self, ordered: .above)
        }
        orderFront(nil)
    }

    func close(from field: NSTextField?) {
        parent?.removeChildWindow(self)
        orderOut(nil)
    }

    @objc private func clicked() {
        let row = table.clickedRow
        if rows.indices.contains(row) { chosen(rows[row]) }
    }

    func numberOfRows(in tableView: NSTableView) -> Int { rows.count }

    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        let cell = SuggestionCell()
        cell.set(rows[row])
        return cell
    }
}

/// One row: the name on the left, the tag it puts in the box on the right.
private final class SuggestionCell: NSTableCellView {
    private let name = NSTextField(labelWithString: "")
    private let code = NSTextField(labelWithString: "")

    override init(frame: NSRect) {
        super.init(frame: frame)
        name.lineBreakMode = .byTruncatingTail
        code.font = .monospacedSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        code.alignment = .right
        for label in [name, code] {
            label.translatesAutoresizingMaskIntoConstraints = false
            addSubview(label)
        }
        textField = name
        NSLayoutConstraint.activate([
            name.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 8),
            name.centerYAnchor.constraint(equalTo: centerYAnchor),
            code.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -8),
            code.centerYAnchor.constraint(equalTo: centerYAnchor),
            name.trailingAnchor.constraint(lessThanOrEqualTo: code.leadingAnchor, constant: -8),
        ])
        code.setContentCompressionResistancePriority(.required, for: .horizontal)
        name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    func set(_ row: LanguageTagComposer.Suggestion) {
        name.stringValue = row.title
        code.stringValue = row.tag
        setAccessibilityLabel("\(row.title), \(row.tag)")
    }

    override var backgroundStyle: NSView.BackgroundStyle {
        didSet { code.textColor = backgroundStyle == .emphasized ? .alternateSelectedControlTextColor : .secondaryLabelColor }
    }
}
