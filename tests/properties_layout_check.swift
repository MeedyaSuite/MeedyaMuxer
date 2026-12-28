// Hosts the real grouped Properties view in windows that are never shown, and measures what the view itself reports.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_properties_view.py as main.swift with src/apple/PropertiesModel.swift, PropertiesView.swift, FormatBadge.swift,
// PaneSplit.swift, SettingsStore.swift and tests/memory_settings.swift. Argument 1: the folder of stored cases. Settings are
// held in memory. Nothing is ordered front. With a second argument (a folder) a picture of each window is saved there.

// Why Swift: the Properties window (grouped facts about a media file, with a sidebar of sections) is SwiftUI code in
// src/apple/PropertiesView.swift. Its layout can only be measured by really laying it out, so this program hosts it in windows
// that are never shown (same technique as tests/player_layout_check.swift). test_properties_view.py compiles and runs it
// and reads "FAIL:" and "MEASURED" lines. A failure means the sidebar or fact area would be the wrong width, a label
// would be cut off, or a screen reader row would have no spoken text.
import AppKit  // AppKit supplies NSWindow and NSApplication.
// SwiftUI supplies the views being hosted.
import SwiftUI

// Turn off output buffering so lines printed before a crash still reach the Python test.
setvbuf(stdout, nil, _IONBF, 0)

// Number of failed checks; @MainActor keeps it on the main thread with the UI code.
@MainActor var failures = 0
/// Counts and prints "FAIL: <what>" when ok is false.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // Print the failure only when the condition is false.
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Runs the main run loop for the given seconds in 50 ms slices so SwiftUI can finish layout (it happens through the run loop, not synchronously).
@MainActor func spin(_ seconds: Double) {
    // The moment to stop spinning.
    let end = Date().addingTimeInterval(seconds)
    // Run the loop in 50 ms slices until the time is up.
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// Receives the measurements (sidebar width, content width, label column width) that the view reports through a preference.
final class Probe { var measure = PropertiesMeasure() }

/// A window that is never ordered front, holding one SwiftUI view at exactly one size, with a Probe to read what the view measured.
@MainActor final class Offscreen {
    // The offscreen window.
    let window: NSWindow
    // Receives the measurements the view reports.
    let probe = Probe()
    // The hosting view.
    let host: NSHostingView<AnyView>

    /// Builds a titled, resizable, deferred window of the given size and hosts the view in it.
    init<Content: View>(_ view: Content, size: CGSize) {
        // Make the window at the wanted content size, deferred until needed.
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled, .resizable], backing: .buffered, defer: true)
        // Stops AppKit freeing the window on close, which would crash under ARC.
        window.isReleasedWhenClosed = false
        // Local copy so the closure below does not capture self before init finishes.
        let probe = probe
        // The view reports its measurements through PropertiesMeasureKey, is forced to exactly the window size and gets the normal window background.
        host = NSHostingView(rootView: AnyView(view
            .onPreferenceChange(PropertiesMeasureKey.self) { probe.measure = $0 }
            .frame(width: size.width, height: size.height)
            .background(Color(nsColor: .windowBackgroundColor))))
        // Put the hosting view in the window.
        window.contentView = host
        // Set the content size so layout starts from exactly this size.
        window.setContentSize(size)
        // Eight layout passes with short waits: the label column width is measured on one pass and used on the next.
        for _ in 0..<8 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    /// Writes a PNG of the window to path so a person can look at it; failures are ignored on purpose because the picture is optional.
    func save(_ path: String) {
        // Ask the view for a bitmap to draw into; stop silently if it cannot.
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        // Draw the view's contents into the bitmap.
        host.cacheDisplay(in: host.bounds, to: picture)
        // Encode as PNG and write; try? ignores a failure because the picture is optional.
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    /// Detaches the view and closes the window, then lets the run loop clear up.
    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

/// Opens the real Properties body at three window sizes and in several states, and checks the measured widths.
/// Reports the height the view under test takes.
struct HeightKey: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = max(value, nextValue()) }
}

/// The height of a summary line and one badge in the app's FlowLayout at the given width.
@MainActor func flowHeight(_ line: String, width: CGFloat) -> CGFloat {
    var height: CGFloat = 0
    let view = FlowLayout {
        Text(verbatim: line).fixedSize(horizontal: false, vertical: true)
        FormatBadge(text: "HDR10")
    }
    .background(GeometryReader { box in Color.clear.preference(key: HeightKey.self, value: box.size.height) })
    .frame(width: width, alignment: .leading)
    .onPreferenceChange(HeightKey.self) { height = $0 }
    let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: width, height: 400), styleMask: [.titled], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.contentView = NSHostingView(rootView: view)
    window.contentView?.layoutSubtreeIfNeeded()
    spin(0.2)
    window.contentView = nil
    window.close()
    return height
}

@MainActor func run() throws {
    // The badges follow a short summary on its row, go below it when there is no room, and a long summary wraps (D-335).
    let together = flowHeight("Matroska, 1.2 GB", width: 600)
    let below = flowHeight("Matroska, 1.2 GB", width: 130)
    let long = flowHeight(String(repeating: "a long summary of a file ", count: 12), width: 400)
    print("MEASURED badges together \(Int(together)) below \(Int(below)) long \(Int(long))")
    expect(together > 0 && together < 30, "a short summary and its badge share one row: \(together)")
    expect(below > together + 10, "the badge wraps below when there is no room: \(below)")
    expect(long > 50, "a long summary wraps its own text and the badge stays in view: \(long)")
    // Create the shared application object AppKit needs before windows can be made.
    _ = NSApplication.shared
    // "Prohibited" means no Dock icon and nothing is brought to the front.
    NSApp.setActivationPolicy(.prohibited)
    // Argument 1: the folder of stored cases (tests/fixtures/properties).
    let folder = URL(fileURLWithPath: CommandLine.arguments[1])
    // Optional argument 2: a folder to save screenshots in.
    let pictures = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : nil
    // Stored expected-result JSON of an MKV file with HDR10; a real model the app would build from the worker's output.
    let data = try Data(contentsOf: folder.appendingPathComponent("mkv_hdr10").appendingPathComponent("expected.json"))
    // Decode the stored JSON into the real model.
    let model = try PropertiesModel.decode(data)
    // The split rule (minimum widths, default share) for the sidebar.
    let rule = PaneLayout.propertiesSidebar
    // The sizes tried: two common screens and the smallest the window allows.
    let windows: [(String, CGSize)] = [("1440x900", CGSize(width: 1440, height: 900)), ("1920x1080", CGSize(width: 1920, height: 1080)),
                                       ("smallest", CGSize(width: 900, height: 560))]
    // Every fact visible at the Standard level; used to test label widths and spoken text.
    let shownFacts = model.visible(level: .standard).flatMap(\.groups).flatMap(\.facts)

    // One pass per window size.
    for (name, size) in windows {
        // A fresh in-memory divider store.
        let store = MemorySettings()
        // The real body view with search empty, all facts shown and the sidebar visible; the in-memory store stands in for saved divider sizes.
        let body = PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: true)
            // Give the view the in-memory store.
            .environment(\.paneStore, store)
        // Host the view in an offscreen window of that size.
        let shown = Offscreen(body, size: size)
        // What the view measured about itself.
        let measured = shown.probe.measure
        // The sidebar width the split rule gives for this window with nothing remembered.
        let wanted = PaneLayout.shown(rule, total: size.width, in: MemorySettings())
        // Print the numbers in the MEASURED format the Python test collects.
        print("MEASURED \(name) sidebar \(Int(measured.sidebar)) content \(Int(measured.content)) labels \(Int(measured.labelColumn))")
        // The real sidebar width must equal the rule's answer (1.5 points tolerance for rounding).
        expect(abs(measured.sidebar - wanted) < 1.5, "\(name): the sidebar is \(measured.sidebar), the rule says \(wanted)")
        // The facts area must take every remaining point after the sidebar and the divider.
        expect(abs(measured.content - (size.width - PaneLayout.divider - wanted)) < 1.5,
               "\(name): the facts take every other point: \(measured.content) of \(size.width - PaneLayout.divider - wanted)")
        // The facts area must be at least its minimum width.
        expect(measured.content >= rule.mainMinimum, "\(name): the content is at least \(rule.mainMinimum) wide")
        // The sidebar rule's own width must be at least its minimum.
        expect(wanted >= rule.sideMinimum, "\(name): the sidebar is at least \(rule.sideMinimum) wide")
        // Merely opening the window must not save a divider size.
        expect(store.values.isEmpty || store.values.keys.allSatisfy { !$0.hasPrefix("paneSize") }, "opening saves no divider size: \(store.values)")
        // Every label at Standard fits its column (no truncation), measured with the same font the rows use.
        // The same font the fact rows use, so the text width measured here matches what the screen shows.
        let font = NSFont.systemFont(ofSize: NSFont.systemFontSize)
        // Check every visible fact's label.
        for fact in shownFacts {
            // The label's width in points when drawn with the row font.
            let width = (fact.label as NSString).size(withAttributes: [.font: font]).width
            // The label must fit inside the label column the view chose.
            expect(width <= measured.labelColumn, "\(name): the label \"\(fact.label)\" (\(width)) fits the column (\(measured.labelColumn))")
        }
        // VoiceOver: a window that is never shown builds no accessibility tree, so what each row would say is checked here
        // (the view gives each fact one element labelled with `spoken`; tests/test_properties_view.py checks that in the source).
        let spoken = shownFacts.map(\.spoken)
        // Every row must have a spoken label with a comma in it (name, value).
        expect(spoken.allSatisfy { !$0.isEmpty && $0.contains(", ") }, "\(name): every fact row has a spoken label")
        // Save a screenshot when asked.
        if let pictures { shown.save("\(pictures)/properties-\(name).png") }
        // Close the window.
        shown.close()
    }

    // A remembered sidebar width is kept and the content still takes the rest.
    let store = MemorySettings()
    // Save a 260-point sidebar width.
    PaneLayout.remember(260, as: rule.name, in: store)
    // Open the view with that store at 1440 x 900.
    let remembered = Offscreen(PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, store), size: CGSize(width: 1440, height: 900))
    // The measured sidebar must be 260 points (within 1.5).
    expect(abs(remembered.probe.measure.sidebar - 260) < 1.5, "a remembered sidebar width is used: \(remembered.probe.measure.sidebar)")
    // Close the window.
    remembered.close()

    // Hiding the sections list gives the facts the whole width.
    let hidden = Offscreen(PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: false)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
    // A hidden sidebar must measure zero.
    expect(hidden.probe.measure.sidebar == 0, "hidden sidebar has no width: \(hidden.probe.measure.sidebar)")
    // The facts area must take the whole 1440 points.
    expect(abs(hidden.probe.measure.content - 1440) < 1.5, "hidden sidebar: the facts take 1440: \(hidden.probe.measure.content)")
    // Close the window.
    hidden.close()

    // Levels never change the layout rule.
    // Each detail level (Key, Standard, Everything) with source marks shown.
    for level in PropertiesLevel.allCases {
        // Open the view at this detail level with source marks shown.
        let leveled = Offscreen(PropertiesBody(model: model, level: level, search: "", show: .all, showSources: true, sidebarShown: true)
            .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
        // Both the sidebar and the content must have a positive width.
        expect(leveled.probe.measure.sidebar > 0 && leveled.probe.measure.content > 0, "\(level.rawValue) lays out")
        // Close the window.
        leveled.close()
    }
    // A search with nothing found and a model with nothing in it still lay out.
    // No assertion on purpose: this only proves a search with no matches lays out without crashing.
    let none = Offscreen(PropertiesBody(model: model, level: .standard, search: "zzzz", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
    // Close the window.
    none.close()
    // An empty JSON object decodes to an empty model.
    let empty = try PropertiesModel.decode(Data("{}".utf8))
    // Likewise an empty model must lay out without crashing (smallest window, Everything level).
    let bare = Offscreen(PropertiesBody(model: empty, level: .everything, search: "", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 900, height: 560))
    // Close the window.
    bare.close()
}

// Top-level code is not formally on the main actor, so assert it, run the check, count a thrown error as a failure and report the result.
MainActor.assumeIsolated {
    // Run the check; a thrown error counts as a failure.
    do { try run() } catch { failures += 1; print("FAIL: \(error)") }
    // Final line for the Python test.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit status 0 only when nothing failed.
    exit(failures == 0 ? 0 : 1)
}
