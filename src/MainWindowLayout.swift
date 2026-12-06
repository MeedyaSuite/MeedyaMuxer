// The Remuxing tab's three-part column: Input Files, Batch Defaults, and the bottom block with the Run Log (D-185).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The Input Files list used to be cut off at the bottom: its height was a guess of 64 points a row, and a row with a
// file name, a status line and a name box is taller. Here the heights are measured. The list follows its rows up to a
// share of the window and never below one whole row; the bottom block follows its controls plus a Run Log; Batch
// Defaults takes every other point and scrolls when its content is taller. Two dividers (PaneSplit, D-139) let the
// person change the list and the Run Log, and the sizes are remembered.

import SwiftUI

/// The sizes of the three parts, kept apart from the views so that a test can run them without a window.
enum MainLayout {
    /// What the Input Files list may take of the column without being dragged, as a share of its height.
    static let inputShare: CGFloat = 0.45
    /// The room the middle part keeps at least, so that Batch Defaults is never reduced to a sliver.
    static let batchMinimum: CGFloat = 120
    /// The Run Log's smallest height, and the one it has when nothing was dragged.
    static let logMinimum: CGFloat = 80
    static let logStandard: CGFloat = 130
    /// Space above and below the list's rows, inside its scroll area.
    static let listPadding: CGFloat = 8
    static let inputName = "mainWindow.input"
    static let bottomName = "mainWindow.bottom"

    /// The bottom block: its controls, a line, and the Run Log.
    static func bottomMinimum(controls: CGFloat) -> CGFloat { controls + 1 + logMinimum }

    /// The Input Files part. `chrome` is the heading above the rows, `row` the first whole row, `list` all rows.
    ///
    /// `bottomWanted` is the bottom block's remembered size, if the person dragged it: an automatic list size leaves it that room.
    static func inputRule(chrome: CGFloat, row: CGFloat, list: CGFloat, controls: CGFloat, bottomWanted: CGFloat? = nil) -> PaneRule {
        // `list` already includes the padding above and below the rows.
        let natural = chrome + list
        let minimum = min(natural, chrome + row + listPadding)
        return PaneRule(name: inputName, sideMinimum: minimum,
                        mainMinimum: batchMinimum + PaneLayout.divider + bottomMinimum(controls: controls),
                        standard: { total in
                            let kept = max(bottomMinimum(controls: controls), bottomWanted ?? 0)
                            let room = total - PaneLayout.divider - batchMinimum - PaneLayout.divider - kept
                            return min(natural, max(minimum, min(total * inputShare, room)))
                        })
    }

    /// The bottom block, the side pane of the lower split: its controls at their own height plus the Run Log.
    static func bottomRule(controls: CGFloat) -> PaneRule {
        PaneRule(name: bottomName, sideMinimum: bottomMinimum(controls: controls), mainMinimum: batchMinimum,
                 standard: { _ in controls + 1 + logStandard })
    }
}

/// The heights the parts report about themselves.
struct MainHeights: Equatable {
    var chrome: CGFloat = 0
    var list: CGFloat = 0
    var firstRow: CGFloat = 0
    var controls: CGFloat = 0
}

struct MainHeightsKey: PreferenceKey {
    static let defaultValue = MainHeights()
    static func reduce(value: inout MainHeights, nextValue: () -> MainHeights) {
        let next = nextValue()
        value = MainHeights(chrome: max(value.chrome, next.chrome), list: max(value.list, next.list),
                            firstRow: max(value.firstRow, next.firstRow), controls: max(value.controls, next.controls))
    }
}

/// Where the three parts ended up, in the column's own coordinates. Only a test reads it.
struct MainFrames: Equatable {
    var input = CGRect.zero
    var batch = CGRect.zero
    var bottom = CGRect.zero
    var heights = MainHeights()
}

extension View {
    /// Reports this view's height under one of the fields of `MainHeights`.
    func measured(_ field: WritableKeyPath<MainHeights, CGFloat>, if condition: Bool = true) -> some View {
        background {
            if condition {
                GeometryReader { box in
                    Color.clear.preference(key: MainHeightsKey.self, value: {
                        var heights = MainHeights()
                        heights[keyPath: field] = box.size.height
                        return heights
                    }())
                }
            }
        }
    }
}

private struct FrameKey: PreferenceKey {
    static let defaultValue: [String: CGRect] = [:]
    static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        value.merge(nextValue()) { $1 }
    }
}

private extension View {
    func reportFrame(_ name: String) -> some View {
        background {
            GeometryReader { box in
                Color.clear.preference(key: FrameKey.self, value: [name: box.frame(in: .named("mainColumn"))])
            }
        }
    }
}

/// Input Files on top, Batch Defaults in the middle, the destination, buttons and Run Log at the bottom.
struct ThreePartColumn<Header: View, Rows: View, Batch: View, Controls: View, Log: View>: View {
    let header: Header
    let rows: Rows
    let batch: Batch
    let controls: Controls
    let log: Log
    /// Changed when the remembered sizes were changed from outside, so that they are read again.
    let generation: Int
    let report: ((MainFrames) -> Void)?

    @Environment(\.paneStore) private var store
    @State private var heights = MainHeights()
    @State private var frames = MainFrames()

    init(generation: Int = 0, report: ((MainFrames) -> Void)? = nil, @ViewBuilder header: () -> Header,
         @ViewBuilder rows: () -> Rows, @ViewBuilder batch: () -> Batch, @ViewBuilder controls: () -> Controls,
         @ViewBuilder log: () -> Log) {
        self.generation = generation
        self.report = report
        self.header = header()
        self.rows = rows()
        self.batch = batch()
        self.controls = controls()
        self.log = log()
    }

    var body: some View {
        PaneSplit(.stacked, rule: MainLayout.inputRule(chrome: heights.chrome, row: heights.firstRow, list: heights.list,
                                                       controls: heights.controls,
                                                       bottomWanted: PaneLayout.remembered(MainLayout.bottomName, in: store)),
                  sideFirst: true, label: "Input Files height", generation: generation,
                  main: {
            PaneSplit(.stacked, rule: MainLayout.bottomRule(controls: heights.controls), sideFirst: false,
                      label: "Run Log height", generation: generation,
                      main: {
                ScrollView { batch.frame(maxWidth: .infinity, alignment: .topLeading) }
                    .accessibilityLabel("Batch Defaults and waiting jobs")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .reportFrame("batch")
            }, side: {
                VStack(spacing: 0) {
                    controls.fixedSize(horizontal: false, vertical: true).measured(\.controls)
                    Divider()
                    log.frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                .reportFrame("bottom")
            })
        }, side: {
            VStack(alignment: .leading, spacing: 0) {
                header.fixedSize(horizontal: false, vertical: true).measured(\.chrome)
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) { rows }
                        .padding(.vertical, MainLayout.listPadding / 2)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .measured(\.list)
                }
                .accessibilityLabel("Files to add")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .reportFrame("input")
        })
        .coordinateSpace(name: "mainColumn")
        .onPreferenceChange(MainHeightsKey.self) { heights = $0 }
        .onPreferenceChange(FrameKey.self) { found in
            guard let report else { return }
            report(MainFrames(input: found["input"] ?? .zero, batch: found["batch"] ?? .zero,
                              bottom: found["bottom"] ?? .zero, heights: heights))
        }
    }
}

/// Wraps a tab that has a flexible part (a list, a report). The tab is at least `minimumHeight` tall: when the window is
/// shorter, the whole tab scrolls, so that the flexible part is never squeezed to nothing and no button is cut off.
struct ScrollsWhenCramped<Content: View>: View {
    let minimumHeight: CGFloat
    let content: Content
    init(minimumHeight: CGFloat, @ViewBuilder content: () -> Content) {
        self.minimumHeight = minimumHeight
        self.content = content()
    }

    var body: some View {
        GeometryReader { box in
            ScrollView(.vertical) {
                content.frame(width: box.size.width, height: max(box.size.height, minimumHeight), alignment: .topLeading)
            }
        }
    }
}
