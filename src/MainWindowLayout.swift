// The Remuxing tab's three-part column: Input Files, Batch Defaults, and the bottom block with the Run Log (D-185).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// Where it fits: the main window's Remuxing tab builds its column with ThreePartColumn (this file), passing in the
// Input Files heading and rows, Batch Defaults, the destination controls and the Run Log. MainLayout holds the
// size rules as plain numbers and functions (a test, tests/ for the main-window layout, runs them without a window);
// PaneSplit.swift draws the draggable dividers and remembers where the person left them; ScrollsWhenCramped makes a
// whole tab scroll when the window is too short, instead of squeezing a list to nothing or cutting off a button.

// The Input Files list used to be cut off at the bottom: its height was a guess of 64 points a row, and a row with a
// file name, a status line and a name box is taller. Here the heights are measured. The list follows its rows up to a
// share of the window and never below one whole row; the bottom block follows its controls plus a Run Log; Batch
// Defaults takes every other point and scrolls when its content is taller. Two dividers (PaneSplit, D-139) let the
// person change the list and the Run Log, and the sizes are remembered.

// SwiftUI supplies the views, GeometryReader, PreferenceKey and CGFloat sizes used below.
import SwiftUI

/// The sizes of the three parts, kept apart from the views so that a test can run them without a window.
/// A caseless enum used only as a namespace for constants and pure functions; it cannot be instantiated. Keeping the arithmetic here, away from the views, is what lets tests check it without a window.
enum MainLayout {
    /// What the Input Files list may take of the column without being dragged, as a share of its height.
    // 0.45 means the list may take up to 45 percent of the column's height before the person drags the divider.
    static let inputShare: CGFloat = 0.45
    /// The room the middle part keeps at least, so that Batch Defaults is never reduced to a sliver.
    // In points (1/72 inch on screen).
    static let batchMinimum: CGFloat = 120
    /// The Run Log's smallest height, and the one it has when nothing was dragged.
    static let logMinimum: CGFloat = 80 // points. NOTE: the doc above says this is also the starting height, but the standard height is logStandard (130)
    /// The Run Log's height when the person has not dragged its divider.
    static let logStandard: CGFloat = 130 // points; the standard Run Log height
    /// Space above and below the list's rows, inside its scroll area.
    static let listPadding: CGFloat = 8 // points of space, split half above and half below the rows
    /// The names under which the two divider positions are remembered in settings (see PaneLayout.remembered).
    static let inputName = "mainWindow.input" // saved under "paneSize." plus this name (see PaneLayout.key)
    // Same idea for the bottom block's divider.
    static let bottomName = "mainWindow.bottom"

    /// The bottom block: its controls, a line, and the Run Log.
    /// - Parameter controls: the measured height of the bottom block's controls.
    /// - Returns: controls plus the 1 point divider line plus the Run Log's minimum.
    static func bottomMinimum(controls: CGFloat) -> CGFloat { controls + 1 + logMinimum }

    /// The Input Files part. `chrome` is the heading above the rows, `row` the first whole row, `list` all rows.
    ///
    /// `bottomWanted` is the bottom block's remembered size, if the person dragged it: an automatic list size leaves it that room.
    /// - Parameter controls: the measured height of the bottom controls; `bottomWanted`: the bottom block's remembered height, nil if never dragged.
    /// - Returns: a PaneRule (PaneSplit.swift) giving the part's smallest size, the room the rest needs, and a function from the column's height to its standard height.
    static func inputRule(chrome: CGFloat, row: CGFloat, list: CGFloat, controls: CGFloat, bottomWanted: CGFloat? = nil) -> PaneRule {
        // `list` already includes the padding above and below the rows.
        // The height that shows the heading and every row, with no scrolling.
        let natural = chrome + list
        // The least the part may be dragged to: the heading plus one whole row and its padding, or less if the whole list is smaller.
        let minimum = min(natural, chrome + row + listPadding)
        // The rule: side minimum is the least height, main minimum is what Batch Defaults, a divider and the bottom block need, and `standard` works out the automatic height.
        return PaneRule(name: inputName, sideMinimum: minimum,
                        mainMinimum: batchMinimum + PaneLayout.divider + bottomMinimum(controls: controls),
                        standard: { total in
                            // Inside the standard-size function: the room kept for the bottom block, the larger of its minimum and what the person dragged it to.
                            let kept = max(bottomMinimum(controls: controls), bottomWanted ?? 0)
                            // What is left for the list after the two dividers, the Batch Defaults minimum and the bottom block.
                            let room = total - PaneLayout.divider - batchMinimum - PaneLayout.divider - kept
                            // Take the smaller of 45 percent of the column and the room left, never below the minimum and never more than the full list needs.
                            return min(natural, max(minimum, min(total * inputShare, room)))
                        })
    }

    /// The bottom block, the side pane of the lower split: its controls at their own height plus the Run Log.
    /// - Parameter controls: the measured height of the controls.
    /// - Returns: a rule whose standard height is the controls, a 1 point line and the standard Run Log; the closure ignores the column height (`_`).
    static func bottomRule(controls: CGFloat) -> PaneRule {
        // The bottom block's rule: its smallest size, the room Batch Defaults needs, and a standard height of controls plus the line plus the standard Run Log.
        PaneRule(name: bottomName, sideMinimum: bottomMinimum(controls: controls), mainMinimum: batchMinimum,
                 standard: { _ in controls + 1 + logStandard })
    }
}

/// The heights the parts report about themselves.
/// Equatable so SwiftUI can tell when a measurement actually changed and avoid needless redraws.
struct MainHeights: Equatable {
    /// The heading above the rows.
    var chrome: CGFloat = 0 // height of the heading above the rows, in points
    /// All rows together, with padding.
    var list: CGFloat = 0 // height of all rows together including padding
    /// One whole row, the least the list may shrink to.
    var firstRow: CGFloat = 0 // height of one whole row
    /// The bottom block's controls (destination and buttons).
    var controls: CGFloat = 0 // height of the destination controls and buttons
}

/// A SwiftUI PreferenceKey: how a child view passes its measured size up to a parent. Several children report; reduce() merges the reports.
struct MainHeightsKey: PreferenceKey {
    // What the parent sees when no child has reported.
    static let defaultValue = MainHeights()
    /// - Parameter value: the merged result so far (changed in place); `nextValue`: the next child's report.
    static func reduce(value: inout MainHeights, nextValue: () -> MainHeights) {
        // Fetch the next child's report.
        let next = nextValue()
        // Each child fills only its own field and leaves the others 0, so taking the larger of each field combines them.
        value = MainHeights(chrome: max(value.chrome, next.chrome), list: max(value.list, next.list),
                            firstRow: max(value.firstRow, next.firstRow), controls: max(value.controls, next.controls))
    }
}

/// Where the three parts ended up, in the column's own coordinates. Only a test reads it.
/// Equatable so tests can compare it; filled by .onPreferenceChange in ThreePartColumn.
struct MainFrames: Equatable {
    /// The Input Files part.
    var input = CGRect.zero // the Input Files rectangle, zero until it is measured
    /// The Batch Defaults part.
    var batch = CGRect.zero // the Batch Defaults rectangle
    /// The bottom block.
    var bottom = CGRect.zero // the bottom block's rectangle
    /// The measurements the sizes were worked out from.
    var heights = MainHeights() // the measured heights those rectangles came from
}

// Adds measured() to every SwiftUI view.
/// Adds `measured(_:if:)`, which reports a view's height up the tree through MainHeightsKey.
extension View {
    /// Reports this view's height under one of the fields of `MainHeights`.
    /// - Parameter field: which MainHeights field to fill, as a key path (for example \.list); `condition`: false to report nothing (for example while the part is hidden).
    /// - Returns: the same view with an invisible background that measures it. The background is the usual way to read a view's size without changing its layout.
    func measured(_ field: WritableKeyPath<MainHeights, CGFloat>, if condition: Bool = true) -> some View {
        // `background { ... }` puts the invisible measuring view behind the content, so it never changes the layout.
        background {
            // Only measure when asked to.
            if condition {
                // GeometryReader gives the size of the space it is placed in; `box` carries it.
                GeometryReader { box in
                    // Send the measured height up the view tree in a MainHeights holding only the chosen field; the immediately-called closure `{ ... }()` builds that value.
                    Color.clear.preference(key: MainHeightsKey.self, value: {
                        // A blank set of heights; only the chosen field is then filled.
                        var heights = MainHeights()
                        // Write the measured height into the chosen field using the key path.
                        heights[keyPath: field] = box.size.height
                        // Hand the filled-in heights back to the preference system.
                        return heights
                    }())
                }
            }
        }
    }
}

/// A PreferenceKey that collects each part's rectangle by name ("input", "batch", "bottom").
private struct FrameKey: PreferenceKey {
    // No rectangles until a part reports.
    static let defaultValue: [String: CGRect] = [:]
    /// Merges the reports of two children; a name that repeats is replaced by the newer one.
    static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        // Add the next child's rectangles; if a name repeats, the newer one wins ($1 is the second closure argument).
        value.merge(nextValue()) { $1 }
    }
}

// File-private helper, visible only in this file.
/// A file-private helper extension; only this file can call reportFrame.
private extension View {
    /// - Parameter name: the key under which this view's rectangle is reported.
    /// - Returns: the view with an invisible background that reports its frame in the column's own coordinates (the named space "mainColumn", set in ThreePartColumn.body).
    func reportFrame(_ name: String) -> some View {
        // The invisible background carries the measuring view, so the layout is not affected.
        background {
            // Measure this view's frame in the named column space and report it up the tree under `name`.
            GeometryReader { box in
                // Report this view's rectangle in the "mainColumn" coordinate space, as a one-entry dictionary keyed by the part's name.
                Color.clear.preference(key: FrameKey.self, value: [name: box.frame(in: .named("mainColumn"))])
            }
        }
    }
}

/// Input Files on top, Batch Defaults in the middle, the destination, buttons and Run Log at the bottom.
/// A generic view: each of the five parts is a type parameter (Header, Rows, ...), so SwiftUI keeps their exact types and no AnyView wrapping is needed.
struct ThreePartColumn<Header: View, Rows: View, Batch: View, Controls: View, Log: View>: View {
    /// The heading above the Input Files rows.
    let header: Header // the heading view
    /// The Input Files rows.
    let rows: Rows // the Input Files rows view
    /// The Batch Defaults and waiting jobs.
    let batch: Batch // the Batch Defaults view
    /// The destination and buttons at the bottom.
    let controls: Controls // the destination and buttons view
    /// The Run Log.
    let log: Log // the Run Log view
    /// Changed when the remembered sizes were changed from outside, so that they are read again.
    let generation: Int // a counter used only to make the dividers re-read the remembered sizes
    /// Called with the parts' frames after each layout, so a test can read them; nil in the app.
    let report: ((MainFrames) -> Void)? // optional closure; only a test passes one

    // The remembered divider sizes, taken from the SwiftUI environment.
    @Environment(\.paneStore) private var store
    // The latest measured heights; changing it makes SwiftUI recompute the layout.
    @State private var heights = MainHeights()
    // Declared for the reported frames but never read or written in this file (the report closure gets them directly); reason not recorded.
    @State private var frames = MainFrames()

    // - Parameter generation: change it to make the dividers re-read the remembered sizes; `report`: the test hook; the others are @ViewBuilder closures that build each part. @ViewBuilder lets callers write several views in a closure; each closure is run once here and the result stored.
    /// Creates the column from five @ViewBuilder closures (header, rows, batch, controls, log) plus the test hook and the reset counter.
    init(generation: Int = 0, report: ((MainFrames) -> Void)? = nil, @ViewBuilder header: () -> Header,
         @ViewBuilder rows: () -> Rows, @ViewBuilder batch: () -> Batch, @ViewBuilder controls: () -> Controls,
         @ViewBuilder log: () -> Log) {
        // Store the plain values first, then the views built by the closures.
        self.generation = generation
        // Store the test hook.
        self.report = report
        // Run the header closure once and keep its view.
        self.header = header()
        // Same for the rows.
        self.rows = rows()
        // Same for Batch Defaults.
        self.batch = batch()
        // Same for the bottom controls.
        self.controls = controls()
        // Same for the Run Log.
        self.log = log()
    }

    // The layout is two nested splits. The outer one puts Input Files (side, first) above everything else; its main part is a second split with Batch Defaults (main) above the bottom block (side, last). Each split's rule comes from MainLayout. In the closures below: Batch Defaults scrolls; the bottom block is the controls at their natural height, a divider line and the Run Log; the list is the heading plus a scrolling list of rows. .measured() reports each part's height, .reportFrame() each part's rectangle, and .accessibilityLabel names the scroll areas for VoiceOver.
    /// The layout: two nested PaneSplits (see the comment above) with each part reporting its height or frame.
    var body: some View {
        // The outer split: Input Files on top (the side pane), everything else below (the main pane).
        PaneSplit(.stacked, rule: MainLayout.inputRule(chrome: heights.chrome, row: heights.firstRow, list: heights.list,
                                                       controls: heights.controls,
                                                       bottomWanted: PaneLayout.remembered(MainLayout.bottomName, in: store)),
                  sideFirst: true, label: "Input Files height", generation: generation,
                  main: {
            PaneSplit(.stacked, rule: MainLayout.bottomRule(controls: heights.controls), sideFirst: false,
                      label: "Run Log height", generation: generation,
                      main: {
                // Batch Defaults, scrolling when taller than its share.
                ScrollView { batch.frame(maxWidth: .infinity, alignment: .topLeading) }
                    .accessibilityLabel("Batch Defaults and waiting jobs")
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .reportFrame("batch")
            }, side: {
                // The bottom block: controls, a divider line (1 point, matched in bottomMinimum) and the Run Log below.
                VStack(spacing: 0) {
                    // The bottom controls at their natural height (fixedSize on the vertical axis), reporting that height as `controls`.
                    controls.fixedSize(horizontal: false, vertical: true).measured(\.controls)
                    // A thin line between the controls and the Run Log; it is the 1 point counted in bottomMinimum.
                    Divider()
                    // The Run Log takes all the remaining space.
                    log.frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                .reportFrame("bottom")
            })
        }, side: {
            // The Input Files part: heading on top (fixed height, measured) and the rows in a scroll area.
            VStack(alignment: .leading, spacing: 0) {
                // The heading at its natural height, reporting that height as `chrome`.
                header.fixedSize(horizontal: false, vertical: true).measured(\.chrome)
                // The scrolling rows; the padding is half of listPadding on each side, so the two add up to listPadding as inputRule assumes.
                ScrollView {
                    // The rows, one under another with 6 points between them; reported as `list` once the padding is added by the modifiers below.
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
        // Name the column's coordinate space, which reportFrame uses. Next, store each part's measured heights and pass the reported frames to the test hook.
        .coordinateSpace(name: "mainColumn")
        .onPreferenceChange(MainHeightsKey.self) { heights = $0 } // store each child's measured heights; the preference system calls this when they change
        // Receive the frames the three parts reported.
        .onPreferenceChange(FrameKey.self) { found in
            // No hook (the normal app case): nothing to report.
            guard let report else { return }
            // Pass the three parts' rectangles, found by name, and the heights to the hook; a part that has not reported gives .zero.
            report(MainFrames(input: found["input"] ?? .zero, batch: found["batch"] ?? .zero,
                              bottom: found["bottom"] ?? .zero, heights: heights))
        }
    }
}

/// Wraps a tab that has a flexible part (a list, a report). The tab is at least `minimumHeight` tall: when the window is
/// shorter, the whole tab scrolls, so that the flexible part is never squeezed to nothing and no button is cut off.
/// A generic wrapper so any tab's content can be placed inside without changing its type.
struct ScrollsWhenCramped<Content: View>: View {
    /// The height below which the tab scrolls instead of shrinking.
    let minimumHeight: CGFloat // a number of points; the tab never gets less height than this
    /// The tab's content.
    let content: Content // the tab's own views
    // - Parameter minimumHeight: the least height the tab is given; `content`: the tab's views.
    /// Stores the minimum height and builds the content once.
    init(minimumHeight: CGFloat, @ViewBuilder content: () -> Content) {
        // Store the height and run the content closure once.
        self.minimumHeight = minimumHeight
        // Run the content closure once and keep its view.
        self.content = content()
    }

    // The wrapper's layout: see the comments in the body.
    /// The wrapper's layout: a vertical ScrollView whose content is at least minimumHeight tall.
    var body: some View {
        // The space this wrapper is given, read as `box`: the content gets the larger of that height and minimumHeight, so a short window scrolls and a tall one fills.
        GeometryReader { box in
            // A vertical scroll area, which only has anything to scroll when the content is taller than the space.
            ScrollView(.vertical) {
                // The content fills the width and at least minimumHeight in height (more when the window is taller), pinned to the top left.
                content.frame(width: box.size.width, height: max(box.size.height, minimumHeight), alignment: .topLeading)
            }
        }
    }
}
