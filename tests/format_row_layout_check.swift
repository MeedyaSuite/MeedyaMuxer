// Hosts the real format row and two-column frame (src/apple/OptionColumns.swift) in windows that are never shown, and measures them (issue #709).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_format_row_layout.py with src/apple/OptionColumns.swift. Stand-in text has the length of the real option text.
// Cases: the READING state (a file is still being inspected, so the four video formats are offered) and the READY state, plus the
// worst case of every format (video and sound-only) at a narrow and a wide panel. The row must be one line tall with no gap above it,
// the picker must not be wider than its column, and the right column must never be squeezed below its minimum width (the #709 fault:
// a fixed-size picker pushed the right column to a sliver, so its text wrapped one character per line).
import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)

// Count of failed expectations.
@MainActor var failures = 0
/// Records one expectation; a failure prints a FAIL line the Python test looks for.
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Lets the main run loop run for a while so SwiftUI can finish layout.
@MainActor func spin(_ seconds: Double) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// The frames the stand-in panel reports: the format row and the right column, in the panel's own coordinates.
struct Frames: Equatable {
    var formatRow = CGRect.zero
    var rightColumn = CGRect.zero
    var panel = CGRect.zero
}

/// Collects the frames from the views that report them.
struct FramesKey: PreferenceKey {
    static var defaultValue = Frames()
    /// Each reporter fills only its own rectangle.
    static func reduce(value: inout Frames, nextValue: () -> Frames) {
        let next = nextValue()
        if next.formatRow != .zero { value.formatRow = next.formatRow }
        if next.rightColumn != .zero { value.rightColumn = next.rightColumn }
        if next.panel != .zero { value.panel = next.panel }
    }
}

extension View {
    /// Reports this view's frame in the "panel" space through `fill`.
    func reporting(_ fill: @escaping (CGRect) -> Frames) -> some View {
        background(GeometryReader { Color.clear.preference(key: FramesKey.self, value: fill($0.frame(in: .named("panel")))) })
    }
}

/// Holds the latest frames.
@MainActor final class Probe { var frames = Frames() }

/// The stand-in panel: the real FormatRow and TwoColumnOptions with option-length text, inside a GroupBox-like padding.
struct Panel: View {
    let formats: [String]
    @State var selection = "MKV"
    let reading: Bool
    var body: some View {
        TwoColumnOptions(left: {
            VStack(alignment: .leading, spacing: 5) {
                FormatRow(formats: formats, selection: $selection).reporting { Frames(formatRow: $0) }
                Toggle("Rename Video Tracks", isOn: .constant(false))
                Text("Copy supported subtitle and caption tracks, convert text for MP4 or MOV and retain bitmap sidecars.").font(.caption)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }, right: {
            VStack(alignment: .leading, spacing: 5) {
                Toggle("Add an AAC copy of the sound for players that need it", isOn: .constant(true))
                Toggle("Replace the original when the format stays the same (original goes to the Trash)", isOn: .constant(false))
                Text(reading ? "" : "Pick one compatible AAC source per language and audio role. Original tracks are kept.").font(.caption)
            }.reporting { Frames(rightColumn: $0) }
        })
        .padding(8)
        .reporting { Frames(panel: $0) }
        .coordinateSpace(name: "panel")
    }
}

/// Builds the panel at a width inside a never-shown window and returns the frames it reported.
@MainActor func measure(formats: [String], width: CGFloat, reading: Bool) -> Frames {
    let probe = Probe()
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: width, height: 400), styleMask: [.titled], backing: .buffered, defer: true)
    window.isReleasedWhenClosed = false
    let host = NSHostingView(rootView: AnyView(
        Panel(formats: formats, reading: reading).frame(width: width, alignment: .topLeading)
            .onPreferenceChange(FramesKey.self) { probe.frames = $0 }))
    window.contentView = host
    window.setContentSize(CGSize(width: width, height: 400))
    for _ in 0..<10 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    window.contentView = nil
    window.close()
    return probe.frames
}

/// Formats as the app offers them while reading (video only) and when ready with sound files too.
let videoFormats = ["MP4", "MKV", "MOV", "WEBM"]
let everyFormat = videoFormats + ["M4A", "MP3", "FLAC", "OGG", "OPUS", "WAV"]

/// Checks one state at one width.
@MainActor func check(_ label: String, formats: [String], width: CGFloat, reading: Bool) {
    let f = measure(formats: formats, width: width, reading: reading)
    print("MEASURED \(label) \(Int(width)): row \(f.formatRow), right \(f.rightColumn), panel \(f.panel)")
    // The row is one line: a segmented control plus its label is well under 40 points tall.
    expect(f.formatRow.height > 10 && f.formatRow.height <= 40, "\(label) \(Int(width)): the format row is \(Int(f.formatRow.height)) tall")
    // No gap above the row: it starts at the panel's padding.
    expect(f.formatRow.minY <= 9, "\(label) \(Int(width)): a gap of \(Int(f.formatRow.minY)) above the format row")
    // The picker row stays inside the panel.
    expect(f.formatRow.maxX <= f.panel.maxX + 0.5, "\(label) \(Int(width)): the format row runs past the panel")
    // The right column is never squeezed to a sliver.
    expect(f.rightColumn.width >= TwoColumnOptions<EmptyView, EmptyView>.minimumColumn - 0.5,
           "\(label) \(Int(width)): the right column is only \(Int(f.rightColumn.width)) wide")
    // The right column stays inside the panel.
    expect(f.rightColumn.maxX <= f.panel.maxX + 0.5, "\(label) \(Int(width)): the right column runs past the panel")
    // The right column text is not stacked one character per line: its height stays modest.
    expect(f.rightColumn.height < 150, "\(label) \(Int(width)): the right column is \(Int(f.rightColumn.height)) tall")
}

/// Runs every case and exits with the result.
@MainActor func run() {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    for width in [560.0, 760.0] {
        check("reading", formats: videoFormats, width: CGFloat(width), reading: true)
        check("ready", formats: videoFormats, width: CGFloat(width), reading: false)
        check("every-format", formats: everyFormat, width: CGFloat(width), reading: false)
    }
    // The column rule of the option grid: 1 column when narrow, more when wide, never fewer than 1.
    expect(OptionGrid.columnCount(width: 0) == 1, "zero width gives one column")
    expect(OptionGrid.columnCount(width: 299) == 1, "narrower than a column gives one column")
    expect(OptionGrid.columnCount(width: 300) == 1, "exactly one column")
    expect(OptionGrid.columnCount(width: 616) == 2, "two columns fit in 616")
    expect(OptionGrid.columnCount(width: 615) == 1, "two columns do not fit in 615")
    expect(OptionGrid.columnCount(width: 932) == 3, "three columns fit in 932")
    expect(OptionGrid.columnCount(width: .infinity) == 1, "an unreal width gives one column")
    expect(OptionGrid.columnWidth(width: 2000, count: 2) == OptionLayout.maxColumnWidth, "a column never grows past the maximum")
    expect(OptionGrid.columnWidth(width: 616, count: 2) == 300, "two columns share the width")
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}

DispatchQueue.main.async { MainActor.assumeIsolated { run() } }
NSApplication.shared.run()
