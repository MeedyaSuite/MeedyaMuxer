// Hosts the Remuxing tab's three-part column in windows that are never shown, and measures it (D-185).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_main_window_layout.py with src/MainWindowLayout.swift, PaneSplit.swift and the settings store.
// Stand-in views have the size of the real ones: a row of a file name, a status line and a name box is 96 points.
// Nothing is ordered front, dragged or clicked; a person's drag is stood in for by a remembered size in memory.

import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)

@MainActor var failures = 0
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

@MainActor func spin(_ seconds: Double) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

let rowHeight: CGFloat = 96
let headerHeight: CGFloat = 30
let controlsHeight: CGFloat = 92
let batchContentHeight: CGFloat = 400

struct SampleRow: View {
    let index: Int
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("File number \(index).mkv").fontWeight(.medium)
            Text("Video, two sound tracks, two subtitles").font(.caption)
            Text("Saved as File number \(index).mp4").font(.caption)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .frame(height: rowHeight)
        .background(Color.gray.opacity(0.2))
        .measured(\.firstRow, if: index == 0)
    }
}

@MainActor final class Probe {
    var frames = MainFrames()
}

@MainActor final class Offscreen {
    let window: NSWindow
    let host: NSHostingView<AnyView>
    let probe = Probe()

    init(files: Int, size: CGSize, store: MemorySettings) {
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled],
                          backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let probe = self.probe
        host = NSHostingView(rootView: AnyView(
            ThreePartColumn(report: { probe.frames = $0 },
                            header: { Text("Input Files · \(files)").font(.headline).frame(height: headerHeight) },
                            rows: { ForEach(0..<files, id: \.self) { SampleRow(index: $0) } },
                            batch: { Color.blue.opacity(0.1).frame(height: batchContentHeight) },
                            controls: { Color.green.opacity(0.1).frame(height: controlsHeight) },
                            log: { Color.orange.opacity(0.1) })
            .frame(width: size.width, height: size.height)
            .environment(\.paneStore, store)
            .environment(\.displayScale, 2)
            .background(Color(nsColor: .windowBackgroundColor))))
        window.contentView = host
        window.setContentSize(size)
        for _ in 0..<10 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

@MainActor func r(_ value: CGFloat) -> String { String(Int(value.rounded())) }

@MainActor func check(files: Int, height: CGFloat, store: MemorySettings, label: String,
                      expectInput: CGFloat? = nil, expectBottom: CGFloat? = nil) -> MainFrames {
    let page = Offscreen(files: files, size: CGSize(width: 760, height: height), store: store)
    defer { page.close() }
    let f = page.probe.frames
    let divider = PaneLayout.divider
    let tag = "\(label), \(files) files, \(Int(height)) high"
    print("MEASURED \(tag): input \(r(f.input.minY))-\(r(f.input.maxY)), batch \(r(f.batch.minY))-\(r(f.batch.maxY)), "
          + "bottom \(r(f.bottom.minY))-\(r(f.bottom.maxY)), first row \(r(f.heights.firstRow)), list \(r(f.heights.list))")
    expect(abs(f.heights.firstRow - rowHeight) < 1, "\(tag): a row measured \(r(f.heights.firstRow)), not \(r(rowHeight))")
    expect(abs(f.heights.list - (CGFloat(files) * rowHeight + CGFloat(files - 1) * 6 + MainLayout.listPadding)) < 1.5,
           "\(tag): the rows measured \(r(f.heights.list))")
    expect(abs(f.heights.controls - controlsHeight) < 1, "\(tag): controls measured \(r(f.heights.controls))")
    // Three parts, in order, inside the column, never overlapping.
    expect(f.input.minY >= -0.5, "\(tag): input starts above the column")
    expect(f.input.maxY <= f.batch.minY + 0.5, "\(tag): input overlaps batch")
    expect(f.batch.maxY <= f.bottom.minY + 0.5, "\(tag): batch overlaps the bottom block")
    expect(f.bottom.maxY <= height + 0.5, "\(tag): the bottom block runs out of the column (\(r(f.bottom.maxY)))")
    expect(f.bottom.maxY >= height - 0.5, "\(tag): the bottom block does not reach the bottom")
    // A whole row is visible: the list is at least its heading and one row tall.
    expect(f.input.height >= headerHeight + rowHeight + MainLayout.listPadding - 0.5,
           "\(tag): input is \(r(f.input.height)) tall, which cuts the first row")
    // Batch Defaults takes all the rest, and keeps its minimum.
    let rest = height - f.input.height - f.bottom.height - 2 * divider
    expect(abs(f.batch.height - rest) < 1.5, "\(tag): batch is \(r(f.batch.height)), the remaining room is \(r(rest))")
    expect(f.batch.height >= MainLayout.batchMinimum - 0.5, "\(tag): batch is only \(r(f.batch.height)) tall")
    // The bottom block keeps its controls and a Run Log of at least its minimum.
    expect(f.bottom.height >= controlsHeight + 1 + MainLayout.logMinimum - 0.5, "\(tag): bottom is \(r(f.bottom.height)) tall")
    if let expectInput { expect(abs(f.input.height - expectInput) < 1.5, "\(tag): input is \(r(f.input.height)), expected \(r(expectInput))") }
    if let expectBottom { expect(abs(f.bottom.height - expectBottom) < 1.5, "\(tag): bottom is \(r(f.bottom.height)), expected \(r(expectBottom))") }
    return f
}

@MainActor func run() {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    let natural = { (files: Int) in headerHeight + CGFloat(files) * rowHeight + CGFloat(files - 1) * 6 + MainLayout.listPadding }
    // 450 is the smallest column the sample's parts fit: 134 + 8 + 120 + 8 + 173 = 443.
    for height in [520, 450] as [CGFloat] {
        for files in [1, 5, 50] {
            let f = check(files: files, height: height, store: MemorySettings(), label: "standard")
            if files == 1 {
                expect(abs(f.input.height - natural(1)) < 1.5, "one file: the list follows its row (\(r(f.input.height)) vs \(r(natural(1))))")
            }
            if files == 50 {
                expect(f.input.height <= height * MainLayout.inputShare + 1.5, "50 files: the list is \(r(f.input.height)), above its share")
                expect(f.heights.list > f.input.height, "50 files: the rows must scroll")
            }
        }
    }
    // A remembered size (what a drag leaves behind) is kept while there is room; one that is too big, or too small, is
    // brought back inside what the other parts need. The column is 700 high so that a drag has room to show.
    let store = MemorySettings()
    PaneLayout.remember(210, as: MainLayout.inputName, in: store)
    _ = check(files: 50, height: 700, store: store, label: "dragged input", expectInput: 210)
    PaneLayout.remember(9000, as: MainLayout.inputName, in: store)
    let big = check(files: 50, height: 700, store: store, label: "dragged input far too big")
    expect(big.batch.height >= MainLayout.batchMinimum - 0.5, "a huge list leaves Batch Defaults \(r(big.batch.height))")
    PaneLayout.remember(5, as: MainLayout.inputName, in: store)
    _ = check(files: 5, height: 700, store: store, label: "dragged input far too small")
    PaneLayout.forget(MainLayout.inputName, in: store)
    PaneLayout.remember(260, as: MainLayout.bottomName, in: store)
    // The list is on its automatic size, so it leaves the dragged Run Log its room.
    _ = check(files: 5, height: 700, store: store, label: "dragged Run Log", expectBottom: 260)
    PaneLayout.remember(3000, as: MainLayout.bottomName, in: store)
    let tall = check(files: 5, height: 700, store: store, label: "dragged Run Log far too big")
    expect(tall.batch.height >= MainLayout.batchMinimum - 0.5, "a huge Run Log leaves Batch Defaults \(r(tall.batch.height))")
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
MainActor.assumeIsolated { run() }
