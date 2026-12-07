// Hosts the real Properties text view in windows that are never shown and measures how long lines are laid out.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_properties_view.py as main.swift with src/PropertiesTextView.swift and what it needs. Argument 1: the folder of
// stored cases. Nothing is ordered front.

// Why Swift: the raw MediaInfo/FFprobe text tab (src/PropertiesTextView.swift) wraps long lines so each continuation
// starts under the value column. That is text-layout behaviour of NSTextView and can only be measured by laying the text
// out for real. test_properties_view.py compiles and runs this program and reads the "FAIL:" and "MEASURED" lines. A
// failure means long report lines would be cut off, wrap under the label, or have indents on the wrong line.
import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)

@MainActor var failures = 0
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

// Lets the run loop run so text layout can complete.
@MainActor func spin(_ seconds: Double) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Every line fragment of the paragraph that starts with `prefix`: (used rectangle in the text container).
// Finds the paragraph starting with prefix (the longest one, since "Title" appears many times) and returns the rectangles of each wrapped line of it.
@MainActor func fragments(_ view: NSTextView, startingWith prefix: String) -> [CGRect] {
    guard let layout = view.layoutManager, let container = view.textContainer else { return [] }
    // NSString because NSTextView ranges count UTF-16 units, not Swift Characters.
    let whole = view.string as NSString
    var found = NSRange(location: NSNotFound, length: 0)
    // The longest paragraph with that start (the first "Title" line is short, the long one is the one that must wrap).
    whole.enumerateSubstrings(in: NSRange(location: 0, length: whole.length), options: .byParagraphs) { text, range, _, _ in
        if let text, text.hasPrefix(prefix), range.length > (found.location == NSNotFound ? -1 : found.length) { found = range }
    }
    guard found.location != NSNotFound else { return [] }
    // Force the layout manager to lay out the whole container before asking for line fragments.
    layout.ensureLayout(for: container)
    var rectangles: [CGRect] = []
    let glyphs = layout.glyphRange(forCharacterRange: found, actualCharacterRange: nil)
    layout.enumerateLineFragments(forGlyphRange: glyphs) { _, used, _, _, _ in rectangles.append(used) }
    return rectangles
}

// Builds a long report text, shows it in the real PropertiesTextView in wrapping and scrolling modes, and measures it.
@MainActor func run() throws {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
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
    let font = PropertiesText.font
    // Width of one character: the font is fixed width, so columns multiply by it.
    let glyph = PropertiesText.characterWidth(font)

    // The columns a continuation line starts at.
    // In a MediaInfo line the value starts at column 43, so a wrapped line must be indented 43 columns.
    expect(PropertiesText.hangingColumns("HDR format                               : Dolby Vision, Version 1.0") == 43, "the value column of a MediaInfo line is 43")
    expect(PropertiesText.hangingColumns("    plain words with no colon at all and so on") == 4, "a line without a label hangs under its own indent")
    expect(PropertiesText.hangingColumns("Written: a sentence that begins with a long label ") > 0, "a short label gets an indent")

    // The real scroll view the app builds, placed in an unshown 760 x 520 window.
    let scroll = PropertiesTextView.makeScroll()
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 760, height: 520), styleMask: [.titled, .resizable], backing: .buffered, defer: true)
    window.isReleasedWhenClosed = false
    window.contentView = scroll
    window.setContentSize(CGSize(width: 760, height: 520))
    scroll.frame = CGRect(x: 0, y: 0, width: 760, height: 520)

    // Wrapping: every line fits the width and each continuation line starts under the value.
    PropertiesTextView.show(text, wrap: true, in: scroll)
    spin(0.1)
    guard let view = scroll.documentView as? NSTextView, let layout = view.layoutManager, let container = view.textContainer else {
        failures += 1; print("FAIL: no text view"); return
    }
    expect(view.string == text, "the text shown is the text given, not a wrapped copy")
    expect(!scroll.hasHorizontalScroller, "wrapping has no horizontal scroller")
    expect(view.frame.width <= scroll.contentSize.width + 1, "the text fills no more than the view: \(view.frame.width) of \(scroll.contentSize.width)")
    expect(layout.usedRect(for: container).width <= container.size.width + 0.5, "no line is wider than the view")
    print("MEASURED wrap view \(Int(scroll.contentSize.width)) used \(Int(layout.usedRect(for: container).width))")
    // Four long paragraphs; each must wrap and each continuation must start under the value.
    for prefix in ["HDR format", "Encoding settings", "Title ", "    \"encoder\""] {
        let rows = fragments(view, startingWith: prefix)
        guard !rows.isEmpty else { expect(false, "\(prefix) is in the report"); continue }
        expect(rows.count > 1, "\(prefix.prefix(24)) wraps onto more than one line (\(rows.count))")
        // The indent the app computes for the longest line with that prefix.
        let columns = CGFloat(PropertiesText.hangingColumns(Substring(view.string.components(separatedBy: "\n").filter { $0.hasPrefix(prefix) }.max { $0.count < $1.count } ?? "")))
        for row in rows.dropFirst() {
            expect(abs((row.minX - rows[0].minX) - columns * glyph) < 1.5,
                   "\(prefix.prefix(24)): a continuation starts at the value column (\(row.minX - rows[0].minX) wanted \(columns * glyph))")
        }
        for row in rows { expect(row.maxX <= container.size.width + 0.5, "\(prefix.prefix(24)): a line fits (\(row.maxX) of \(container.size.width))") }
    }

    // A narrower window wraps more and still fits.
    scroll.frame = CGRect(x: 0, y: 0, width: 420, height: 520)
    PropertiesTextView.show(text, wrap: true, in: scroll)
    spin(0.1)
    expect(layout.usedRect(for: container).width <= container.size.width + 0.5, "a narrow view: no line is wider than the view")

    // Scrolling: lines stay whole and there is a horizontal scroller.
    scroll.frame = CGRect(x: 0, y: 0, width: 760, height: 520)
    PropertiesTextView.show(text, wrap: false, in: scroll)
    spin(0.1)
    expect(view.string == text, "scrolling shows the same text")
    expect(scroll.hasHorizontalScroller, "scrolling has a horizontal scroller")
    expect(view.frame.width > scroll.contentSize.width, "scrolling: the content (\(view.frame.width)) is wider than the view (\(scroll.contentSize.width))")
    expect(fragments(view, startingWith: "Encoding settings").count == 1, "scrolling keeps a long line whole")
    print("MEASURED scroll content \(Int(view.frame.width)) view \(Int(scroll.contentSize.width))")

    // And back.
    PropertiesTextView.show(text, wrap: true, in: scroll)
    spin(0.1)
    expect(view.frame.width <= scroll.contentSize.width + 1 && !scroll.hasHorizontalScroller, "back to wrapping fits again")

    // Added measurements keep what is there and style the new part.
    PropertiesTextView.show(text + "\nMeasured                                : " + String(repeating: "word ", count: 80), wrap: true, in: scroll)
    spin(0.1)
    expect(fragments(view, startingWith: "Measured").count > 1, "an appended line wraps too")
    window.contentView = nil
    window.close()
}

MainActor.assumeIsolated {
    do { try run() } catch { failures += 1; print("FAIL: \(error)") }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
