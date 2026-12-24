// Hosts the Remuxing input row's folding layout (FoldingRow) in windows that are never shown, at narrow and wide widths (D-533).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_input_rows.py with src/apple/InputRowParts.swift only. Stand-in content has the size of the real parts: a name column
// that can be very long, six buttons about 450 points wide in all, and a "..." menu button. Nothing is ordered front, clicked or typed.
// Prints "FAIL: ..." lines and a final PASSED or FAILED; exit status 0 only when every expectation held.
import AppKit
import SwiftUI

// Unbuffered output so the calling test sees it even if the process crashes.
setvbuf(stdout, nil, _IONBF, 0)

// Count of failed expectations.
@MainActor var failures = 0
/// Records one expectation.
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Lets the main run loop run so SwiftUI can finish its layout passes.
@MainActor func spin(_ seconds: Double) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Which layout the row chose, set by the stand-in parts when they appear.
@MainActor final class Choice {
    // "full" when the buttons are shown, "folded" when only the menu is; empty before layout.
    var shown = ""
}

/// Hosts one folding row at the given width, in a window that is never shown, and returns which layout it chose.
@MainActor func choose(width: CGFloat, longName: Bool) -> String {
    // What the row chose.
    let choice = Choice()
    // The window, never ordered front.
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: width, height: 120), styleMask: [.titled], backing: .buffered, defer: true)
    window.isReleasedWhenClosed = false
    // The name column: a name that can be hundreds of points long, cut to one line like the real one.
    let name = longName ? String(repeating: "A very long file name ", count: 20) + ".mkv" : "Film.mkv"
    // The row with stand-in parts.
    let host = NSHostingView(rootView: AnyView(
        FoldingRow(left: { Text(name).lineLimit(1).truncationMode(.middle) },
                   full: { HStack(spacing: 8) {
                       // Six buttons of about 70 points, then the menu button.
                       ForEach(0..<6, id: \.self) { _ in Text("Button").frame(width: 70) }
                       Image(systemName: "ellipsis.circle")
                   }.onAppear { choice.shown = "full" } },
                   folded: { Image(systemName: "ellipsis.circle").onAppear { choice.shown = "folded" } })
        .padding(6)
        .frame(width: width)))
    window.contentView = host
    window.setContentSize(CGSize(width: width, height: 120))
    // Several layout passes before reading the answer.
    for _ in 0..<10 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    // The row's own size must never be wider than the window (nothing runs off the right edge).
    expect(host.fittingSize.width <= width + 0.5, "at \(Int(width)) wide the row asks for \(Int(host.fittingSize.width))")
    window.contentView = nil
    window.close()
    return choice.shown
}

/// Runs every scenario and exits.
@MainActor func run() {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    // Wide: room for the name column (240) and the buttons (about 450): the buttons show.
    expect(choose(width: 900, longName: false) == "full", "a 900 wide row shows its buttons")
    // A very long name does not push the buttons into the menu when there is room.
    expect(choose(width: 900, longName: true) == "full", "a very long name does not fold a 900 wide row")
    // The smallest window the app allows (580) is narrow for a row: the buttons fold into the menu.
    expect(choose(width: 580, longName: false) == "folded", "a 580 wide row folds its buttons into the menu")
    // Narrow with a long name: folded too, and the name is cut rather than the menu.
    expect(choose(width: 450, longName: true) == "folded", "a 450 wide row folds its buttons into the menu")
    // Very narrow: still folded and still inside the width.
    expect(choose(width: 300, longName: false) == "folded", "a 300 wide row folds its buttons into the menu")
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
// Top-level call: run() is main-actor code, and assumeIsolated asserts we are already on the main thread.
MainActor.assumeIsolated { run() }
