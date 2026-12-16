// The text views of the Properties tab (MediaInfo, FFprobe, Measurements): long lines wrap with a hanging indent, or scroll.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Only the display wraps. The text that Copy Report and Save write, and the text the Find bar searches, is the tool's own text
// with its own lines (D-196, D-197). Nothing here reads a file or starts a program.
// How it fits: PropertiesView.swift and MacRemuxHelperApp.swift show the report text of the Properties tab through
// `PropertiesTextView`; `PropertiesText` does the line wrapping maths and the scroll-view set-up; `PropertiesLongLines` is the
// saved choice between wrapping and scrolling (Settings and the toolbar row both write it through @AppStorage under
// `PropertiesLongLines.storageKey`). The views are AppKit NSTextView objects wrapped for SwiftUI with NSViewRepresentable
// (https://developer.apple.com/documentation/swiftui/nsviewrepresentable and https://developer.apple.com/documentation/appkit/nstextview),
// because NSTextView gives the standard find bar, selection and large-text performance that SwiftUI's Text does not.

// AppKit supplies NSTextView, NSScrollView, NSFont and NSAttributedString (https://developer.apple.com/documentation/appkit).
import AppKit
// SwiftUI supplies View, Picker and NSViewRepresentable (https://developer.apple.com/documentation/swiftui).
import SwiftUI

/// What the text views do with a line that is longer than the window (D-197).
enum PropertiesLongLines: String, CaseIterable {
    /// Wrap: long lines fold onto the next row. Scroll sideways: they run on and a horizontal scroll bar appears.
    case wrap = "Wrap", scroll = "Scroll sideways"
    /// The UserDefaults key under which the choice is saved (shared by Settings and the Properties toolbar).
    static let storageKey = "properties.longLines"
    /// The default choice when nothing was saved: wrap.
    static var standard: PropertiesLongLines { .wrap }
    /// Turns the saved text into a choice. Parameter `stored` is the raw string from UserDefaults; anything unknown falls back to wrap, so a damaged or older setting can never leave the view unusable.
    static func value(of stored: String) -> PropertiesLongLines { PropertiesLongLines(rawValue: stored) ?? .wrap }
}

/// Adds the long-line setting reader to the Properties settings namespace (defined in PropertiesView.swift).
extension PropertiesSettings {
    /// Reads the saved long-line choice from the settings store. Parameter `store`: the app's settings store (UserDefaults wrapper). Returns the saved choice, or wrap when nothing valid is saved.
    static func longLines(in store: SettingsStore) -> PropertiesLongLines {
        // Read the stored value as a String (nil if absent or another type), turn it into a choice, and default to wrap.
        (store.object(forKey: PropertiesLongLines.storageKey) as? String).flatMap(PropertiesLongLines.init(rawValue:)) ?? .wrap
    }
}

/// Text-layout helpers for the Properties text views. Pure functions plus one view set-up routine; nothing here reads a file or starts a program.
enum PropertiesText {
    /// The columns before the value on a line such as `HDR format            : Dolby Vision...` (the colon, the space after it):
    /// where a continuation line starts. A line with no short label before a colon hangs under its own leading spaces.
    ///
    /// - Parameter line: one line of the tool's report text.
    /// - Returns: a count of character columns (the font is monospaced, so a column is one character wide), at most 56.
    static func hangingColumns(_ line: Substring) -> Int {
        // Count the spaces and tabs at the start of the line (the line's own indentation).
        let leading = line.prefix { $0 == " " || $0 == "\t" }.count
        // A hanging indent wider than 56 columns would leave too little room for the text, so it is capped.
        let limit = 56
        // Columns walked so far.
        var column = 0
        // The character before the current one; starts as a space so the first character is never taken as a value start.
        var previous: Character = " "
        // Look at the first limit + 2 characters only: the label colon, if there is one, must be early in the line.
        for character in line.prefix(limit + 2) {
            // A colon followed by a space after some label text (more columns in than the indentation) marks where the value starts; hang under it, capped at the limit.
            if previous == ":" && character == " " && column - 1 > leading { return min(column + 1, limit) }
            // Remember this character for the next pass.
            previous = character
            // Move one column on.
            column += 1
        }
        // No label colon found: hang under the line's own indentation, capped at the limit.
        return min(leading, limit)
    }

    /// The text as the view shows it: the same characters, with a paragraph style that gives each long line its hanging
    /// indent when lines wrap. In `scroll` mode the style adds nothing.
    ///
    /// - Parameters:
    ///   - text: the report text, exactly as the tool wrote it. The characters are never changed, only styled.
    ///   - font: the monospaced font used for the whole text.
    ///   - wrap: true to add hanging indents; false for scroll mode.
    /// - Returns: an attributed string for the text storage of the view.
    static func styled(_ text: String, font: NSFont, wrap: Bool) -> NSAttributedString {
        // Start with the whole text in the font and the system label colour (adapts to light and dark mode).
        let result = NSMutableAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.labelColor])
        // Scroll mode: no paragraph style is wanted, so stop here.
        guard wrap else { return result }
        // Width of one character, to turn a column count into points.
        let glyph = characterWidth(font)
        // NSString ranges (UTF-16), the units NSAttributedString uses, so that emoji and accents cannot move an indent
        // onto the wrong line.
        // Bridge to NSString so lengths and ranges are in UTF-16 units.
        let whole = text as NSString
        // One paragraph style per distinct column count, because many lines share the same indent.
        var cache: [Int: NSParagraphStyle] = [:]
        // Visit each paragraph (line); `range` is the line, `enclosing` includes its line break. The closure is called once per line.
        whole.enumerateSubstrings(in: NSRange(location: 0, length: whole.length), options: .byParagraphs) { line, range, enclosing, _ in
            // Short lines (24 characters or fewer) never wrap and carry no label worth hanging under; skip them.
            guard let line, range.length > 24 else { return }
            // How many columns this line should hang under.
            let columns = hangingColumns(Substring(line))
            // Nothing to hang under: leave the line alone.
            guard columns > 0 else { return }
            // The style for this line, set by the branches below.
            let style: NSParagraphStyle
            // Reuse a style made earlier for the same column count, else build one.
            if let known = cache[columns] { style = known } else {
                // A new paragraph style.
                let made = NSMutableParagraphStyle()
                // Break lines at word boundaries.
                made.lineBreakMode = .byWordWrapping
                // Continuation lines are indented by the column count times one character's width.
                made.headIndent = CGFloat(columns) * glyph
                // Save it for the next line with the same count.
                cache[columns] = made
                // Use it.
                style = made
            }
            // Apply the style to the whole paragraph, including its line break, so a line break never gets a different style.
            result.addAttribute(.paragraphStyle, value: style, range: enclosing)
        }
        // Hand back the styled text.
        return result
    }

    /// The width of one character in the given font, used as the width of a column. Parameter `font`: a monospaced font. Returns: the width in points of the digit zero.
    static func characterWidth(_ font: NSFont) -> CGFloat {
        // Measure the digit "0"; in a monospaced font every character has this width.
        ("0" as NSString).size(withAttributes: [.font: font]).width
    }

    /// The font of every Properties text view: the system's monospaced font at the standard size, so columns line up.
    static var font: NSFont { .monospacedSystemFont(ofSize: NSFont.systemFontSize, weight: .regular) }

    /// Wrapping lines fill the view's width; scrolling lines do not.
    ///
    /// - Parameters:
    ///   - scroll: the scroll view that holds an NSTextView.
    ///   - wrap: true to track the view's width and wrap; false to let lines run on and scroll sideways.
    /// Must run on the main thread because it changes AppKit views (@MainActor).
    @MainActor static func configure(_ scroll: NSScrollView, wrap: Bool) {
        // Give up quietly if the scroll view does not hold a text view with a container.
        guard let view = scroll.documentView as? NSTextView, let container = view.textContainer else { return }
        // A huge size standing for "no limit".
        let endless = CGFloat.greatestFiniteMagnitude
        // The text may grow taller than the window; the scroll bar handles that.
        view.isVerticallyResizable = true
        // No limit on the view's size in either direction.
        view.maxSize = NSSize(width: endless, height: endless)
        // Always allow vertical scrolling.
        scroll.hasVerticalScroller = true
        // Hide the scroll bars when nothing needs scrolling.
        scroll.autohidesScrollers = true
        // Wrap mode: the text is as wide as the window.
        if wrap {
            // Do not grow sideways.
            view.isHorizontallyResizable = false
            // Follow the scroll view's width when the window is resized.
            view.autoresizingMask = [.width]
            // The text container's width follows the view.
            container.widthTracksTextView = true
            // Start from the visible width (at least 1 point so a collapsed window cannot give zero), with unlimited height.
            container.containerSize = NSSize(width: max(scroll.contentSize.width, 1), height: endless)
            // No sideways scroll bar needed.
            scroll.hasHorizontalScroller = false
            // Fit the view to the visible width now, keeping its current height.
            view.setFrameSize(NSSize(width: scroll.contentSize.width, height: view.frame.height))
        } else {
            // Scroll mode: lines run on without a limit, so the view may grow sideways.
            view.isHorizontallyResizable = true
            // Do not follow the window width.
            view.autoresizingMask = []
            // The text container does not follow the view's width.
            container.widthTracksTextView = false
            // Unlimited width and height.
            container.containerSize = NSSize(width: endless, height: endless)
            // Show the sideways scroll bar when needed.
            scroll.hasHorizontalScroller = true
        }
        // Lay the text out now so the size measured next is correct.
        view.layoutManager?.ensureLayout(for: container)
        // Resize the view to fit its text.
        view.sizeToFit()
    }
}

/// A selectable report with the standard macOS find bar.
///
/// Inputs: `text` (the report), `wrap` (the long-line choice). It is a SwiftUI wrapper around an NSTextView inside an NSScrollView; `makeNSView` builds it once and `updateNSView` refreshes it.
struct PropertiesTextView: NSViewRepresentable {
    // The report text to show.
    let text: String
    // Whether long lines wrap (true) or scroll (false).
    var wrap: Bool = true

    /// The report currently on screen, for the Find command.
    ///
    /// Used by `find` so the Find menu command has a target without a reference being passed around.
    // weak: the reference does not keep a closed window's view alive in memory.
    static weak var current: NSTextView?

    /// Opens the standard find bar on the report on screen, if there is one. Does nothing when no report is showing.
    static func find() {
        // Nothing showing, nothing to search.
        guard let view = current else { return }
        // Make the text view the key view so the find bar acts on it.
        view.window?.makeFirstResponder(view)
        // A menu item is the way to send a text-finder action to a text view (it reads the action from the item's tag).
        let command = NSMenuItem()
        // Ask for the "show find interface" action.
        command.tag = NSTextFinder.Action.showFindInterface.rawValue
        // Send the action to the text view.
        view.performTextFinderAction(command)
    }

    /// Leaves dropped files to the window, which opens them.
    ///
    /// Subclassing NSTextView is the only way to change which drag types it accepts.
    final class Report: NSTextView {
        // No pasteboard types are accepted for dragging into this view.
        override var acceptableDragTypes: [NSPasteboard.PasteboardType] { [] }
        /// Make sure the view never registers for drag types, whatever AppKit would otherwise register.
        override func updateDragTypeRegistration() { unregisterDraggedTypes() }
        /// What the view was last given, so that a change of text or of wrapping is noticed.
        // nil until the first `show`; compared with the requested mode to notice a change.
        var shownWrap: Bool?
    }

    /// Builds the scroll view and text view for a report. Returns: a scroll view holding a read-only, selectable Report with the find bar enabled. It shows no text yet.
    @MainActor static func makeScroll() -> NSScrollView {
        // An empty text view of the custom class.
        let view = Report(frame: .zero)
        // Read-only: users select and copy, not type.
        view.isEditable = false
        // Plain text: no formatting commands or pasted styles.
        view.isRichText = false
        // No opaque background, so the window shows through (it follows light and dark mode).
        view.drawsBackground = false
        // Monospaced font, so the columns of the tool's report line up.
        view.font = PropertiesText.font
        // Standard text colour.
        view.textColor = .labelColor
        // Small margins around the text.
        view.textContainerInset = NSSize(width: 6, height: 8)
        // Let the standard macOS find bar be used.
        view.usesFindBar = true
        // Search as the user types.
        view.isIncrementalSearchingEnabled = true
        // The label VoiceOver reads for this view.
        view.setAccessibilityLabel("Media report")
        // The scroll view that holds the text.
        let scroll = NSScrollView()
        // Transparent, like the text view.
        scroll.drawsBackground = false
        // Put the text view inside.
        scroll.documentView = view
        // Hand the scroll view to SwiftUI.
        return scroll
    }

    /// Puts `text` in the view in the chosen mode. Added measurements keep the reader's place; a different report or a
    /// change of mode starts again (a change of mode keeps the top of the report).
    ///
    /// - Parameters:
    ///   - text: the full report text now wanted.
    ///   - wrap: the long-line choice.
    ///   - scroll: the scroll view made by `makeScroll`.
    @MainActor static func show(_ text: String, wrap: Bool, in scroll: NSScrollView) {
        // The scroll view must hold a Report; otherwise do nothing.
        guard let view = scroll.documentView as? Report else { return }
        // True when wrapping was switched since the last call (shownWrap is nil on the first call, which counts as changed).
        let modeChanged = view.shownWrap != wrap
        // Remember the mode now shown.
        view.shownWrap = wrap
        // Set the scroll view up for this mode.
        PropertiesText.configure(scroll, wrap: wrap)
        // Nothing to do when neither the mode nor the text changed (or there is no text storage).
        guard modeChanged || view.string != text, let storage = view.textStorage else { return }
        // Same mode and the new text only adds to the end (measurements arrive later): append just the new part so the reader's place stays.
        if !modeChanged, !view.string.isEmpty, text.hasPrefix(view.string) {
            // Style and append only the part after the old text.
            storage.append(PropertiesText.styled(String(text.dropFirst(view.string.count)), font: PropertiesText.font, wrap: wrap))
        } else {
            // Otherwise (a different report, or the mode changed) replace the whole text with the styled new text.
            storage.setAttributedString(PropertiesText.styled(text, font: PropertiesText.font, wrap: wrap))
            // Go back to the top of the report.
            view.scroll(.zero)
        }
        // Lay the text out, then resize to fit. (The text container is always present for a Report made by makeScroll, hence the `!`.)
        view.layoutManager?.ensureLayout(for: view.textContainer!)
        // Resize the view to the new text.
        view.sizeToFit()
    }

    /// SwiftUI calls this once to create the AppKit view: build the scroll view, fill it, remember it for Find.
    func makeNSView(context: Context) -> NSScrollView {
        // Build the empty scroll view.
        let scroll = Self.makeScroll()
        // Put the text in with the current mode.
        Self.show(text, wrap: wrap, in: scroll)
        // Remember this view as the one on screen.
        Self.current = scroll.documentView as? NSTextView
        // Hand it to SwiftUI.
        return scroll
    }

    /// SwiftUI calls this whenever `text` or `wrap` change (or the surrounding view redraws): refresh the same view.
    func updateNSView(_ scroll: NSScrollView, context: Context) {
        // This view is the one on screen now.
        Self.current = scroll.documentView as? NSTextView
        // Show the new text or mode; `show` does nothing if neither changed.
        Self.show(text, wrap: wrap, in: scroll)
    }
}

/// The choice, as a short menu for the toolbar row of the Properties tab and for Settings.
///
/// Inputs: `choice`, a binding to the saved PropertiesLongLines value, so a change in the menu is written straight back to the setting (https://developer.apple.com/documentation/swiftui/binding).
struct PropertiesLongLinesPicker: View {
    // Two-way link to the choice held by the parent view.
    @Binding var choice: PropertiesLongLines
    /// The view's content.
    var body: some View {
        // A pop-up menu titled "Long lines" that sets `choice`.
        Picker("Long lines", selection: $choice) {
            // One menu row per choice, labelled with its display name and tagged with the choice so the selection matches.
            ForEach(PropertiesLongLines.allCases, id: \.self) { Text($0.rawValue).tag($0) }
        }
        // Compact pop-up menu style, sized to fit its content.
        .pickerStyle(.menu).fixedSize()
        // Tooltip explaining the choice.
        .help("What the MediaInfo, FFprobe and Measurements views do with a line longer than the window. Copy and Save keep the whole line either way.")
        // Label for VoiceOver.
        .accessibilityLabel("Long lines in the text views")
    }
}
