// Hosts the real Properties text view in windows that are never shown and measures how long lines are laid out.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_properties_view.py as main.swift with src/apple/PropertiesTextView.swift and what it needs. Argument 1: the folder of
// stored cases. Nothing is ordered front.

// Why Swift: the raw MediaInfo/FFprobe text tab (src/apple/PropertiesTextView.swift) wraps long lines so each continuation
// starts under the value column. That is text-layout behaviour of NSTextView and can only be measured by laying the text
// out for real. test_properties_view.py compiles and runs this program and reads the "FAIL:" and "MEASURED" lines. A
// failure means long report lines would be cut off, wrap under the label, or have indents on the wrong line.
import AppKit  // AppKit supplies NSTextView, NSWindow and NSApplication.
// SwiftUI is imported because PropertiesTextView.swift depends on it.
import SwiftUI

// Turn off output buffering so lines printed before a crash still reach the Python test.
setvbuf(stdout, nil, _IONBF, 0)

// Number of failed checks; @MainActor keeps it with the UI code on the main thread.
@MainActor var failures = 0
/// Counts and prints "FAIL: <what>" when ok is false.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // Print the failure only when the condition is false.
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Lets the run loop run so text layout can complete.
@MainActor func spin(_ seconds: Double) {
    // The moment to stop spinning.
    let end = Date().addingTimeInterval(seconds)
    // Run the loop in 50 ms slices until the time is up.
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Every line fragment of the paragraph that starts with `prefix`: (used rectangle in the text container).
/// Finds the paragraph starting with prefix (the longest one, since "Title" appears many times) and returns the rectangles of each wrapped line of it.
@MainActor func fragments(_ view: NSTextView, startingWith prefix: String) -> [CGRect] {
    // The layout manager and text container hold the line-by-line layout; give up with no rectangles if either is missing.
    guard let layout = view.layoutManager, let container = view.textContainer else { return [] }
    // NSString because NSTextView ranges count UTF-16 units, not Swift Characters.
    let whole = view.string as NSString
    // The paragraph found so far; NSNotFound means none yet.
    var found = NSRange(location: NSNotFound, length: 0)
    // The longest paragraph with that start (the first "Title" line is short, the long one is the one that must wrap).
    whole.enumerateSubstrings(in: NSRange(location: 0, length: whole.length), options: .byParagraphs) { text, range, _, _ in
        // Keep the longest paragraph that starts with the prefix.
        if let text, text.hasPrefix(prefix), range.length > (found.location == NSNotFound ? -1 : found.length) { found = range }
    }
    // No such paragraph means no rectangles.
    guard found.location != NSNotFound else { return [] }
    // Force the layout manager to lay out the whole container before asking for line fragments.
    layout.ensureLayout(for: container)
    // Collects the rectangle of every wrapped line.
    var rectangles: [CGRect] = []
    // Convert the paragraph's characters into the glyph range the layout manager works with.
    let glyphs = layout.glyphRange(forCharacterRange: found, actualCharacterRange: nil)
    // Visit each line fragment of that range and keep the rectangle the text really uses.
    layout.enumerateLineFragments(forGlyphRange: glyphs) { _, used, _, _, _ in rectangles.append(used) }
    // Hand the rectangles back.
    return rectangles
}

/// Builds a long report text, shows it in the real PropertiesTextView in wrapping and scrolling modes, and measures it.
@MainActor func run() throws {
    // Create the shared application object AppKit needs before windows can be made.
    _ = NSApplication.shared
    // Prohibited: no Dock icon and nothing comes to the front.
    NSApp.setActivationPolicy(.prohibited)
    // Argument 1 is the folder of stored cases.
    let folder = URL(fileURLWithPath: CommandLine.arguments[1])
    // A real MediaInfo report for the HDR10 MKV case.
    var text = try String(contentsOf: folder.appendingPathComponent("mkv_hdr10/mediainfo-full.txt"), encoding: .utf8)
    // A very long Title line (6 repeats of a long sentence) that must wrap.
    let title = "Title                                    : " + String(repeating: "A very long film title that goes on and on ", count: 6)
    // Emoji and decomposed accents take two UTF-16 units for one character: two hundred such lines before the long ones must not
    // move any indent onto the wrong line.
    for number in 1...200 { text += "\nTitle                                    : \u{1F3AC}\u{1F3AC}\u{1F3AC}\u{1F3AC}\u{1F3AC}\u{1F3AC} film \(number) cafe\u{301} with some words" }
    // The line from the owner's screenshot of the old Properties tab.
    // A long Dolby Vision line, copied from the owner's screenshot of the old Properties tab, which used to be cut off.
    text += "\nHDR format                               : Dolby Vision, Version 1.0, Profile 8.1, dvhe.08.06, BL+RPU, no metadata compression, HDR10 compatible / SMPTE ST 2086, HDR10 compatible"
    // The long title and a JSON-like line with 400 "x" characters, which has no spaces and so must be broken mid-word.
    text += "\n" + title + "\n" + "    \"encoder\": \"" + String(repeating: "x", count: 400) + "\"\n"
    // The fixed-width font the report uses.
    let font = PropertiesText.font
    // Width of one character: the font is fixed width, so columns multiply by it.
    let glyph = PropertiesText.characterWidth(font)

    // The columns a continuation line starts at.
    // In a MediaInfo line the value starts at column 43, so a wrapped line must be indented 43 columns.
    expect(PropertiesText.hangingColumns("HDR format                               : Dolby Vision, Version 1.0") == 43, "the value column of a MediaInfo line is 43")
    // A line with no label colon hangs under its own four-space indent.
    expect(PropertiesText.hangingColumns("    plain words with no colon at all and so on") == 4, "a line without a label hangs under its own indent")
    // A short label gives a positive indent.
    expect(PropertiesText.hangingColumns("Written: a sentence that begins with a long label ") > 0, "a short label gets an indent")

    // The real scroll view the app builds, placed in an unshown 760 x 520 window.
    let scroll = PropertiesTextView.makeScroll()
    // A hidden 760 x 520 window to host the scroll view.
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 760, height: 520), styleMask: [.titled, .resizable], backing: .buffered, defer: true)
    // Stop AppKit freeing the window on close, which would crash under ARC.
    window.isReleasedWhenClosed = false
    // The scroll view becomes the window's content.
    window.contentView = scroll
    // Set the window's content size.
    window.setContentSize(CGSize(width: 760, height: 520))
    // Set the scroll view's frame to the same size.
    scroll.frame = CGRect(x: 0, y: 0, width: 760, height: 520)

    // Wrapping: every line fits the width and each continuation line starts under the value.
    PropertiesTextView.show(text, wrap: true, in: scroll)
    // Let the run loop finish the layout.
    spin(0.1)
    // The scroll view's document view must be the text view with a layout manager and container; otherwise the check cannot run.
    guard let view = scroll.documentView as? NSTextView, let layout = view.layoutManager, let container = view.textContainer else {
        // Count the failure and leave.
        failures += 1; print("FAIL: no text view"); return
    }
    // The text shown must be exactly the text given.
    expect(view.string == text, "the text shown is the text given, not a wrapped copy")
    // Wrapping mode has no horizontal scroller.
    expect(!scroll.hasHorizontalScroller, "wrapping has no horizontal scroller")
    // The text fills no more than the visible width.
    expect(view.frame.width <= scroll.contentSize.width + 1, "the text fills no more than the view: \(view.frame.width) of \(scroll.contentSize.width)")
    // No line is wider than the container.
    expect(layout.usedRect(for: container).width <= container.size.width + 0.5, "no line is wider than the view")
    // Print the numbers for the Python test.
    print("MEASURED wrap view \(Int(scroll.contentSize.width)) used \(Int(layout.usedRect(for: container).width))")
    // Four long paragraphs; each must wrap and each continuation must start under the value.
    for prefix in ["HDR format", "Encoding settings", "Title ", "    \"encoder\""] {
        // The wrapped lines of the paragraph that starts with this prefix.
        let rows = fragments(view, startingWith: prefix)
        // A missing paragraph is a failure; go to the next prefix.
        guard !rows.isEmpty else { expect(false, "\(prefix) is in the report"); continue }
        // The long paragraph must wrap onto more than one line.
        expect(rows.count > 1, "\(prefix.prefix(24)) wraps onto more than one line (\(rows.count))")
        // The indent the app computes for the longest line with that prefix.
        let columns = CGFloat(PropertiesText.hangingColumns(Substring(view.string.components(separatedBy: "\n").filter { $0.hasPrefix(prefix) }.max { $0.count < $1.count } ?? "")))
        // Look at every continuation line, not the first.
        for row in rows.dropFirst() {
            // A continuation must start columns times one character width to the right of the first line.
            expect(abs((row.minX - rows[0].minX) - columns * glyph) < 1.5,
                   "\(prefix.prefix(24)): a continuation starts at the value column (\(row.minX - rows[0].minX) wanted \(columns * glyph))")
        }
        // No line may be wider than the container.
        for row in rows { expect(row.maxX <= container.size.width + 0.5, "\(prefix.prefix(24)): a line fits (\(row.maxX) of \(container.size.width))") }
    }

    // A narrower window wraps more and still fits.
    scroll.frame = CGRect(x: 0, y: 0, width: 420, height: 520)
    // Show the same text again in the narrower view.
    PropertiesTextView.show(text, wrap: true, in: scroll)
    // Let the layout finish.
    spin(0.1)
    // Even in the narrow view no line is wider than the container.
    expect(layout.usedRect(for: container).width <= container.size.width + 0.5, "a narrow view: no line is wider than the view")

    // Scrolling: lines stay whole and there is a horizontal scroller.
    scroll.frame = CGRect(x: 0, y: 0, width: 760, height: 520)
    // Show the same text with wrapping off.
    PropertiesTextView.show(text, wrap: false, in: scroll)
    // Let the layout finish.
    spin(0.1)
    // The text is unchanged.
    expect(view.string == text, "scrolling shows the same text")
    // Scrolling mode has a horizontal scroller.
    expect(scroll.hasHorizontalScroller, "scrolling has a horizontal scroller")
    // The content must be wider than the view, which is why scrolling is needed.
    expect(view.frame.width > scroll.contentSize.width, "scrolling: the content (\(view.frame.width)) is wider than the view (\(scroll.contentSize.width))")
    // The long line must stay as one line.
    expect(fragments(view, startingWith: "Encoding settings").count == 1, "scrolling keeps a long line whole")
    // Print the numbers for the Python test.
    print("MEASURED scroll content \(Int(view.frame.width)) view \(Int(scroll.contentSize.width))")

    // And back.
    PropertiesTextView.show(text, wrap: true, in: scroll)
    // Let the layout finish.
    spin(0.1)
    // Back in wrapping mode the content fits the width and the horizontal scroller is gone.
    expect(view.frame.width <= scroll.contentSize.width + 1 && !scroll.hasHorizontalScroller, "back to wrapping fits again")

    // Added measurements keep what is there and style the new part.
    PropertiesTextView.show(text + "\nMeasured                                : " + String(repeating: "word ", count: 80), wrap: true, in: scroll)
    // Let the layout finish.
    spin(0.1)
    // The appended long line must wrap too.
    expect(fragments(view, startingWith: "Measured").count > 1, "an appended line wraps too")
    // Detach the scroll view.
    window.contentView = nil
    // Close the window.
    window.close()
}

// Top-level code is not formally on the main actor, so assert it and run the check.
MainActor.assumeIsolated {
    // Run the check; a thrown error counts as a failure.
    do { try run() } catch { failures += 1; print("FAIL: \(error)") }
    // Final line for the Python test.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit status 0 only when nothing failed.
    exit(failures == 0 ? 0 : 1)
}
