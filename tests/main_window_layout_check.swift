// Hosts the Remuxing tab's three-part column in windows that are never shown, and measures it (D-185).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_main_window_layout.py with src/apple/MainWindowLayout.swift, PaneSplit.swift and the settings store.
// Stand-in views have the size of the real ones: a row of a file name, a status line and a name box is 96 points.
// Nothing is ordered front, dragged or clicked; a person's drag is stood in for by a remembered size in memory.

// How it fits the project: the Remuxing tab lays out an input list, Batch Defaults and a bottom block (controls plus
// Run Log) in one column (ThreePartColumn in src/apple/MainWindowLayout.swift). Layout bugs (a row cut off, two parts
// overlapping, a part running past the window) only show up when real SwiftUI views are measured, so this program
// builds the column inside an AppKit window that is never shown, reads back the frames the column reports, and prints
// "FAIL: ..." lines plus a final PASSED or FAILED. Exit status 0 only when every expectation held.
// Import AppKit for NSWindow, NSHostingView and NSApplication (the host window machinery).
import AppKit  // NSWindow and NSHostingView come from here
// Import SwiftUI for the views under test.
import SwiftUI

// Turn off stdout buffering (_IONBF) so output reaches the calling Python test even if the process is killed or crashes.
setvbuf(stdout, nil, _IONBF, 0)

// Count of failed expectations; @MainActor because all the UI work and this counter live on the main thread.
@MainActor var failures = 0
/// Record one expectation: input ok = the condition that should hold, what = the failure message shown if it does not.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // On failure bump the counter and print a "FAIL:" line (the Python test looks for it); on success nothing is printed.
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Let the main run loop run for the given number of seconds so SwiftUI can finish layout passes (layout is not instant).
@MainActor func spin(_ seconds: Double) {
    // Work out the moment to stop waiting.
    let end = Date().addingTimeInterval(seconds)
    // Run the main run loop in 0.05 second slices until that moment; the slices keep the loop responsive without busy-waiting.
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

// Height of one stand-in file row: name line, status line and name box, as in the real list (see header comment).
let rowHeight: CGFloat = 96
// Height of the list's heading line ("Input Files").
let headerHeight: CGFloat = 30
// Height of the stand-in controls block (buttons above the Run Log).
let controlsHeight: CGFloat = 92
// Natural height of the stand-in Batch Defaults content; deliberately tall so the part has to shrink to fit.
let batchContentHeight: CGFloat = 400

/// A stand-in for the app's real file row: same height, no real data, so the layout maths can be checked exactly.
struct SampleRow: View {
    // The row number, shown in the text so each row is distinct.
    let index: Int
    // SwiftUI view body: three text lines stacked vertically.
    /// The three stacked text lines of one row.
    var body: some View {
        // Vertical stack, left aligned, 4 points between lines (the real row's spacing).
        VStack(alignment: .leading, spacing: 4) {
            // First line, medium weight like a file name.
            Text("File number \(index).mkv").fontWeight(.medium)
            // Second line, small caption text like the track summary.
            Text("Video, two sound tracks, two subtitles").font(.caption)
            // Third line, small caption text like the output name.
            Text("Saved as File number \(index).mp4").font(.caption)
        }
        // Stretch to the full width and align to the left edge.
        .frame(maxWidth: .infinity, alignment: .leading)
        // Fix the height to exactly rowHeight so the measured row height can be compared with it.
        .frame(height: rowHeight)
        // A faint grey background so a picture of the window, if ever taken, shows the row's edges.
        .background(Color.gray.opacity(0.2))
        // Report this row's height up the view tree, but only for row 0 (one row is enough to measure; see measured() in MainWindowLayout.swift).
        .measured(\.firstRow, if: index == 0)
    }
}

/// Holds the latest frames the column reported, so the check can read them after layout.
@MainActor final class Probe {
    // The most recent measurement (input, batch and bottom frames plus measured heights); starts empty.
    var frames = MainFrames()
}

/// Builds the three-part column inside a real but never-shown NSWindow and keeps it alive while it is measured.
@MainActor final class Offscreen {
    // The AppKit window; it is never ordered front, so nothing flashes on screen.
    let window: NSWindow
    // The view that hosts the SwiftUI column inside the window.
    let host: NSHostingView<AnyView>
    // Where the column's reported frames end up.
    let probe = Probe()

    // Inputs: files = number of sample rows, size = the column's size, store = in-memory settings standing in for a remembered drag.
    /// Builds the hidden window holding the column with the given number of rows, size and settings store.
    init(files: Int, size: CGSize, store: MemorySettings) {
        // Create the window with the requested content size and a titled style; defer: true delays creating the on-screen window server object.
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled],
                          backing: .buffered, defer: true)
        // Stop AppKit releasing the window itself on close; ARC (Swift's automatic memory management) owns it, and a double release would crash.
        window.isReleasedWhenClosed = false
        // Copy the reference to a local so the escaping closure below captures the Probe and not self before init has finished.
        let probe = self.probe
        // Wrap the whole column in AnyView (type erasure) so the host's generic type is the simple NSHostingView<AnyView>.
        host = NSHostingView(rootView: AnyView(
            // The real ThreePartColumn from the app; report: is called with each new set of measured frames.
            ThreePartColumn(report: { probe.frames = $0 },
                            // The heading part: a headline text with the file count, at the stand-in heading height.
                            header: { Text("Input Files · \(files)").font(.headline).frame(height: headerHeight) },
                            // The rows part: one SampleRow per file; id: \.self uses the integer itself as the identity.
                            rows: { ForEach(0..<files, id: \.self) { SampleRow(index: $0) } },
                            // Batch Defaults stand-in: a tall coloured block (tall so it must be squeezed).
                            batch: { Color.blue.opacity(0.1).frame(height: batchContentHeight) },
                            // The controls stand-in: a block of the controls height.
                            controls: { Color.green.opacity(0.1).frame(height: controlsHeight) },
                            // The Run Log stand-in: a block with no fixed height so it takes whatever is left.
                            log: { Color.orange.opacity(0.1) })
            // Fix the column to the requested size.
            .frame(width: size.width, height: size.height)
            // Give the column the in-memory store so a remembered pane size can be set without touching real preferences.
            .environment(\.paneStore, store)
            // Pretend a Retina display (scale 2) so pixel rounding in the layout matches a real Mac.
            .environment(\.displayScale, 2)
            // Window-coloured background, as the real tab has.
            .background(Color(nsColor: .windowBackgroundColor))))
        // Put the host view in the window.
        window.contentView = host
        // Resize the window to exactly the requested size.
        window.setContentSize(size)
        // Ten rounds of layout then a short wait: SwiftUI needs several passes before the preference values settle.
        for _ in 0..<10 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    /// Tear down: detach the view, close the window and let the run loop clear any pending work.
    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

/// Format a number as a whole-number string for readable failure and MEASURED lines.
@MainActor func r(_ value: CGFloat) -> String { String(Int(value.rounded())) }

/// Builds a column of the given file count and window height, measures it and checks the layout rules. Inputs: files, height, store (remembered sizes), label (text for messages), expectInput / expectBottom (optional exact heights a drag should give). Returns the measured frames so callers can add checks. Failures are recorded through expect().
@MainActor func check(files: Int, height: CGFloat, store: MemorySettings, label: String,
                      expectInput: CGFloat? = nil, expectBottom: CGFloat? = nil) -> MainFrames {
    // Create the offscreen page at a fixed 760 point width and the requested height.
    let page = Offscreen(files: files, size: CGSize(width: 760, height: height), store: store)
    // defer closes the window when this function returns, on every path.
    defer { page.close() }
    // Take the frames the column reported.
    let f = page.probe.frames
    // The gap between the three parts, as defined by the app's layout code.
    let divider = PaneLayout.divider
    // A short description used to prefix every message from this call.
    let tag = "\(label), \(files) files, \(Int(height)) high"
    // Print the raw measurements (MEASURED lines are for humans reading the log when a check fails).
    print("MEASURED \(tag): input \(r(f.input.minY))-\(r(f.input.maxY)), batch \(r(f.batch.minY))-\(r(f.batch.maxY)), "
          + "bottom \(r(f.bottom.minY))-\(r(f.bottom.maxY)), first row \(r(f.heights.firstRow)), list \(r(f.heights.list))")
    // The measured row height must equal the stand-in's 96 points (within 1 point): proves the measurement hook works.
    expect(abs(f.heights.firstRow - rowHeight) < 1, "\(tag): a row measured \(r(f.heights.firstRow)), not \(r(rowHeight))")
    // The measured list height must be rows plus the 6 point gaps between them plus the list's padding, within 1.5 points.
    expect(abs(f.heights.list - (CGFloat(files) * rowHeight + CGFloat(files - 1) * 6 + MainLayout.listPadding)) < 1.5,
           "\(tag): the rows measured \(r(f.heights.list))")
    // The measured controls height must equal the stand-in's height, within a point.
    expect(abs(f.heights.controls - controlsHeight) < 1, "\(tag): controls measured \(r(f.heights.controls))")
    // Three parts, in order, inside the column, never overlapping.
    // The input part must not start above the top of the column.
    expect(f.input.minY >= -0.5, "\(tag): input starts above the column")
    // The input part must end before the batch part starts (no overlap).
    expect(f.input.maxY <= f.batch.minY + 0.5, "\(tag): input overlaps batch")
    // The batch part must end before the bottom block starts.
    expect(f.batch.maxY <= f.bottom.minY + 0.5, "\(tag): batch overlaps the bottom block")
    // The bottom block must not run past the column's end.
    expect(f.bottom.maxY <= height + 0.5, "\(tag): the bottom block runs out of the column (\(r(f.bottom.maxY)))")
    // The bottom block must reach the column's end, so there is no empty gap below it.
    expect(f.bottom.maxY >= height - 0.5, "\(tag): the bottom block does not reach the bottom")
    // A whole row is visible: the list is at least its heading and one row tall.
    // The input part must be at least heading plus one whole row plus padding, so the first row is never cut off.
    expect(f.input.height >= headerHeight + rowHeight + MainLayout.listPadding - 0.5,
           "\(tag): input is \(r(f.input.height)) tall, which cuts the first row")
    // Batch Defaults takes all the rest, and keeps its minimum.
    // What is left for Batch Defaults: the whole height minus the two other parts and the two dividers.
    let rest = height - f.input.height - f.bottom.height - 2 * divider
    // Batch Defaults must take exactly all the rest (within 1.5 points).
    expect(abs(f.batch.height - rest) < 1.5, "\(tag): batch is \(r(f.batch.height)), the remaining room is \(r(rest))")
    // Batch Defaults must keep at least its minimum height.
    expect(f.batch.height >= MainLayout.batchMinimum - 0.5, "\(tag): batch is only \(r(f.batch.height)) tall")
    // The bottom block keeps its controls and a Run Log of at least its minimum.
    // The bottom block must hold the controls, the 1 point rule and at least the Run Log minimum.
    expect(f.bottom.height >= controlsHeight + 1 + MainLayout.logMinimum - 0.5, "\(tag): bottom is \(r(f.bottom.height)) tall")
    // When the caller expects an exact input height (a remembered drag), check it.
    if let expectInput { expect(abs(f.input.height - expectInput) < 1.5, "\(tag): input is \(r(f.input.height)), expected \(r(expectInput))") }
    // Likewise for the bottom block's height.
    if let expectBottom { expect(abs(f.bottom.height - expectBottom) < 1.5, "\(tag): bottom is \(r(f.bottom.height)), expected \(r(expectBottom))") }
    // Hand the frames back to the caller.
    return f
}

/// Runs every scenario, prints PASSED or FAILED and exits with status 0 or 1.
@MainActor func run() {
    // Make sure NSApplication exists; AppKit views need it even when nothing is shown.
    _ = NSApplication.shared
    // .prohibited means no Dock icon and no windows are shown: the program stays invisible.
    NSApp.setActivationPolicy(.prohibited)
    // The natural list height for a file count: heading + rows + 6 point gaps + padding; used for the one-file case.
    let natural = { (files: Int) in headerHeight + CGFloat(files) * rowHeight + CGFloat(files - 1) * 6 + MainLayout.listPadding }
    // 450 is the smallest column the sample's parts fit: 134 + 8 + 120 + 8 + 173 = 443.
    // Two column heights: a comfortable one and the smallest the sample parts fit in.
    for height in [520, 450] as [CGFloat] {
        // For each, three list sizes: one file, a few files and many files (50, so the list must scroll).
        for files in [1, 5, 50] {
            // Measure with fresh in-memory settings, so no remembered size interferes.
            let f = check(files: files, height: height, store: MemorySettings(), label: "standard")
            // With a single file...
            if files == 1 {
                // ...the list must follow its row exactly (no wasted space).
                expect(abs(f.input.height - natural(1)) < 1.5, "one file: the list follows its row (\(r(f.input.height)) vs \(r(natural(1))))")
            }
            // With 50 files...
            if files == 50 {
                // ...the list must not exceed its share of the column.
                expect(f.input.height <= height * MainLayout.inputShare + 1.5, "50 files: the list is \(r(f.input.height)), above its share")
                // ...and the rows must be taller than the list, so they scroll instead of pushing other parts away.
                expect(f.heights.list > f.input.height, "50 files: the rows must scroll")
            }
        }
    }
    // A remembered size (what a drag leaves behind) is kept while there is room; one that is too big, or too small, is
    // brought back inside what the other parts need. The column is 700 high so that a drag has room to show.
    // One shared in-memory store for the drag scenarios that follow.
    let store = MemorySettings()
    // Remember a 210 point input list, as if the person had dragged the divider there.
    PaneLayout.remember(210, as: MainLayout.inputName, in: store)
    // A remembered size that fits must be used exactly.
    _ = check(files: 50, height: 700, store: store, label: "dragged input", expectInput: 210)
    // Now remember an impossible 9000 points.
    PaneLayout.remember(9000, as: MainLayout.inputName, in: store)
    // Measure with the impossible size.
    let big = check(files: 50, height: 700, store: store, label: "dragged input far too big")
    // The oversized memory must be clamped so Batch Defaults still keeps its minimum.
    expect(big.batch.height >= MainLayout.batchMinimum - 0.5, "a huge list leaves Batch Defaults \(r(big.batch.height))")
    // Remember an absurdly small 5 points.
    PaneLayout.remember(5, as: MainLayout.inputName, in: store)
    // It must be brought back to something that shows a whole row (check() enforces this).
    _ = check(files: 5, height: 700, store: store, label: "dragged input far too small")
    // Forget the input size so the list returns to its automatic size.
    PaneLayout.forget(MainLayout.inputName, in: store)
    // Remember a 260 point bottom block.
    PaneLayout.remember(260, as: MainLayout.bottomName, in: store)
    // The list is on its automatic size, so it leaves the dragged Run Log its room.
    // With the list automatic, the dragged Run Log keeps exactly its size.
    _ = check(files: 5, height: 700, store: store, label: "dragged Run Log", expectBottom: 260)
    // Remember an impossible 3000 point bottom block.
    PaneLayout.remember(3000, as: MainLayout.bottomName, in: store)
    // Measure with it.
    let tall = check(files: 5, height: 700, store: store, label: "dragged Run Log far too big")
    // It must be clamped so Batch Defaults still keeps its minimum.
    expect(tall.batch.height >= MainLayout.batchMinimum - 0.5, "a huge Run Log leaves Batch Defaults \(r(tall.batch.height))")
    // Print the verdict line the Python test searches for.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit with 0 on success and 1 on failure.
    exit(failures == 0 ? 0 : 1)
}
// Top-level call: run() is main-actor code, and assumeIsolated asserts we are already on the main thread (true at program start).
MainActor.assumeIsolated { run() }
