// The text views of the Properties tab (MediaInfo, FFprobe, Measurements): long lines wrap with a hanging indent, or scroll.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Only the display wraps. The text that Copy Report and Save write, and the text the Find bar searches, is the tool's own text
// with its own lines (D-196, D-197). Nothing here reads a file or starts a program.

import AppKit
import SwiftUI

/// What the text views do with a line that is longer than the window (D-197).
enum PropertiesLongLines: String, CaseIterable {
    case wrap = "Wrap", scroll = "Scroll sideways"
    static let storageKey = "properties.longLines"
    static var standard: PropertiesLongLines { .wrap }
    static func value(of stored: String) -> PropertiesLongLines { PropertiesLongLines(rawValue: stored) ?? .wrap }
}

extension PropertiesSettings {
    static func longLines(in store: SettingsStore) -> PropertiesLongLines {
        (store.object(forKey: PropertiesLongLines.storageKey) as? String).flatMap(PropertiesLongLines.init(rawValue:)) ?? .wrap
    }
}

enum PropertiesText {
    /// The columns before the value on a line such as `HDR format            : Dolby Vision...` (the colon, the space after it):
    /// where a continuation line starts. A line with no short label before a colon hangs under its own leading spaces.
    static func hangingColumns(_ line: Substring) -> Int {
        let leading = line.prefix { $0 == " " || $0 == "\t" }.count
        let limit = 56
        var column = 0
        var previous: Character = " "
        for character in line.prefix(limit + 2) {
            if previous == ":" && character == " " && column - 1 > leading { return min(column + 1, limit) }
            previous = character
            column += 1
        }
        return min(leading, limit)
    }

    /// The text as the view shows it: the same characters, with a paragraph style that gives each long line its hanging
    /// indent when lines wrap. In `scroll` mode the style adds nothing.
    static func styled(_ text: String, font: NSFont, wrap: Bool) -> NSAttributedString {
        let result = NSMutableAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.labelColor])
        guard wrap else { return result }
        let glyph = characterWidth(font)
        var position = 0
        var cache: [Int: NSParagraphStyle] = [:]
        text.enumerateSubstrings(in: text.startIndex..<text.endIndex, options: [.byParagraphs, .substringNotRequired]) { _, range, enclosing, _ in
            let length = text.distance(from: range.lowerBound, to: range.upperBound)
            let whole = text.distance(from: enclosing.lowerBound, to: enclosing.upperBound)
            defer { position += whole }
            guard length > 24 else { return }
            let columns = hangingColumns(text[range])
            guard columns > 0 else { return }
            let style: NSParagraphStyle
            if let known = cache[columns] { style = known } else {
                let made = NSMutableParagraphStyle()
                made.lineBreakMode = .byWordWrapping
                made.headIndent = CGFloat(columns) * glyph
                cache[columns] = made
                style = made
            }
            result.addAttribute(.paragraphStyle, value: style, range: NSRange(location: position, length: whole))
        }
        return result
    }

    static func characterWidth(_ font: NSFont) -> CGFloat {
        ("0" as NSString).size(withAttributes: [.font: font]).width
    }

    static var font: NSFont { .monospacedSystemFont(ofSize: NSFont.systemFontSize, weight: .regular) }

    /// Wrapping lines fill the view's width; scrolling lines do not.
    @MainActor static func configure(_ scroll: NSScrollView, wrap: Bool) {
        guard let view = scroll.documentView as? NSTextView, let container = view.textContainer else { return }
        let endless = CGFloat.greatestFiniteMagnitude
        view.isVerticallyResizable = true
        view.maxSize = NSSize(width: endless, height: endless)
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        if wrap {
            view.isHorizontallyResizable = false
            view.autoresizingMask = [.width]
            container.widthTracksTextView = true
            container.containerSize = NSSize(width: max(scroll.contentSize.width, 1), height: endless)
            scroll.hasHorizontalScroller = false
            view.setFrameSize(NSSize(width: scroll.contentSize.width, height: view.frame.height))
        } else {
            view.isHorizontallyResizable = true
            view.autoresizingMask = []
            container.widthTracksTextView = false
            container.containerSize = NSSize(width: endless, height: endless)
            scroll.hasHorizontalScroller = true
        }
        view.layoutManager?.ensureLayout(for: container)
        view.sizeToFit()
    }
}

/// A selectable report with the standard macOS find bar.
struct PropertiesTextView: NSViewRepresentable {
    let text: String
    var wrap: Bool = true

    /// The report currently on screen, for the Find command.
    static weak var current: NSTextView?

    static func find() {
        guard let view = current else { return }
        view.window?.makeFirstResponder(view)
        let command = NSMenuItem()
        command.tag = NSTextFinder.Action.showFindInterface.rawValue
        view.performTextFinderAction(command)
    }

    /// Leaves dropped files to the window, which opens them.
    final class Report: NSTextView {
        override var acceptableDragTypes: [NSPasteboard.PasteboardType] { [] }
        override func updateDragTypeRegistration() { unregisterDraggedTypes() }
        /// What the view was last given, so that a change of text or of wrapping is noticed.
        var shownWrap: Bool?
    }

    @MainActor static func makeScroll() -> NSScrollView {
        let view = Report(frame: .zero)
        view.isEditable = false
        view.isRichText = false
        view.drawsBackground = false
        view.font = PropertiesText.font
        view.textColor = .labelColor
        view.textContainerInset = NSSize(width: 6, height: 8)
        view.usesFindBar = true
        view.isIncrementalSearchingEnabled = true
        view.setAccessibilityLabel("Media report")
        let scroll = NSScrollView()
        scroll.drawsBackground = false
        scroll.documentView = view
        return scroll
    }

    /// Puts `text` in the view in the chosen mode. Added measurements keep the reader's place; a different report or a
    /// change of mode starts again (a change of mode keeps the top of the report).
    @MainActor static func show(_ text: String, wrap: Bool, in scroll: NSScrollView) {
        guard let view = scroll.documentView as? Report else { return }
        let modeChanged = view.shownWrap != wrap
        view.shownWrap = wrap
        PropertiesText.configure(scroll, wrap: wrap)
        guard modeChanged || view.string != text, let storage = view.textStorage else { return }
        if !modeChanged, !view.string.isEmpty, text.hasPrefix(view.string) {
            storage.append(PropertiesText.styled(String(text.dropFirst(view.string.count)), font: PropertiesText.font, wrap: wrap))
        } else {
            storage.setAttributedString(PropertiesText.styled(text, font: PropertiesText.font, wrap: wrap))
            view.scroll(.zero)
        }
        view.layoutManager?.ensureLayout(for: view.textContainer!)
        view.sizeToFit()
    }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = Self.makeScroll()
        Self.show(text, wrap: wrap, in: scroll)
        Self.current = scroll.documentView as? NSTextView
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        Self.current = scroll.documentView as? NSTextView
        Self.show(text, wrap: wrap, in: scroll)
    }
}

/// The choice, as a short menu for the toolbar row of the Properties tab and for Settings.
struct PropertiesLongLinesPicker: View {
    @Binding var choice: PropertiesLongLines
    var body: some View {
        Picker("Long lines", selection: $choice) {
            ForEach(PropertiesLongLines.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }
        .pickerStyle(.menu).fixedSize()
        .help("What the MediaInfo, FFprobe and Measurements views do with a line longer than the window. Copy and Save keep the whole line either way.")
        .accessibilityLabel("Long lines in the text views")
    }
}
