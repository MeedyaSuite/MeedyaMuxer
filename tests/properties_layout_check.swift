// Hosts the real grouped Properties view in windows that are never shown, and measures what the view itself reports.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_properties_view.py as main.swift with src/PropertiesModel.swift, PropertiesView.swift, FormatBadge.swift,
// PaneSplit.swift, SettingsStore.swift and tests/memory_settings.swift. Argument 1: the folder of stored cases. Settings are
// held in memory. Nothing is ordered front. With a second argument (a folder) a picture of each window is saved there.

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

final class Probe { var measure = PropertiesMeasure() }

@MainActor final class Offscreen {
    let window: NSWindow
    let probe = Probe()
    let host: NSHostingView<AnyView>

    init<Content: View>(_ view: Content, size: CGSize) {
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled, .resizable], backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let probe = probe
        host = NSHostingView(rootView: AnyView(view
            .onPreferenceChange(PropertiesMeasureKey.self) { probe.measure = $0 }
            .frame(width: size.width, height: size.height)
            .background(Color(nsColor: .windowBackgroundColor))))
        window.contentView = host
        window.setContentSize(size)
        for _ in 0..<8 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    func save(_ path: String) {
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

@MainActor func run() throws {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    let folder = URL(fileURLWithPath: CommandLine.arguments[1])
    let pictures = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : nil
    let data = try Data(contentsOf: folder.appendingPathComponent("mkv_hdr10").appendingPathComponent("expected.json"))
    let model = try PropertiesModel.decode(data)
    let rule = PaneLayout.propertiesSidebar
    let windows: [(String, CGSize)] = [("1440x900", CGSize(width: 1440, height: 900)), ("1920x1080", CGSize(width: 1920, height: 1080)),
                                       ("smallest", CGSize(width: 900, height: 560))]
    let shownFacts = model.visible(level: .standard).flatMap(\.groups).flatMap(\.facts)

    for (name, size) in windows {
        let store = MemorySettings()
        let body = PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: true)
            .environment(\.paneStore, store)
        let shown = Offscreen(body, size: size)
        let measured = shown.probe.measure
        let wanted = PaneLayout.shown(rule, total: size.width, in: MemorySettings())
        print("MEASURED \(name) sidebar \(Int(measured.sidebar)) content \(Int(measured.content)) labels \(Int(measured.labelColumn))")
        expect(abs(measured.sidebar - wanted) < 1.5, "\(name): the sidebar is \(measured.sidebar), the rule says \(wanted)")
        expect(abs(measured.content - (size.width - PaneLayout.divider - wanted)) < 1.5,
               "\(name): the facts take every other point: \(measured.content) of \(size.width - PaneLayout.divider - wanted)")
        expect(measured.content >= rule.mainMinimum, "\(name): the content is at least \(rule.mainMinimum) wide")
        expect(wanted >= rule.sideMinimum, "\(name): the sidebar is at least \(rule.sideMinimum) wide")
        expect(store.values.isEmpty || store.values.keys.allSatisfy { !$0.hasPrefix("paneSize") }, "opening saves no divider size: \(store.values)")
        // Every label at Standard fits its column (no truncation), measured with the same font the rows use.
        let font = NSFont.systemFont(ofSize: NSFont.systemFontSize)
        for fact in shownFacts {
            let width = (fact.label as NSString).size(withAttributes: [.font: font]).width
            expect(width <= measured.labelColumn, "\(name): the label \"\(fact.label)\" (\(width)) fits the column (\(measured.labelColumn))")
        }
        // VoiceOver: a window that is never shown builds no accessibility tree, so what each row would say is checked here
        // (the view gives each fact one element labelled with `spoken`; tests/test_properties_view.py checks that in the source).
        let spoken = shownFacts.map(\.spoken)
        expect(spoken.allSatisfy { !$0.isEmpty && $0.contains(", ") }, "\(name): every fact row has a spoken label")
        if let pictures { shown.save("\(pictures)/properties-\(name).png") }
        shown.close()
    }

    // A remembered sidebar width is kept and the content still takes the rest.
    let store = MemorySettings()
    PaneLayout.remember(260, as: rule.name, in: store)
    let remembered = Offscreen(PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, store), size: CGSize(width: 1440, height: 900))
    expect(abs(remembered.probe.measure.sidebar - 260) < 1.5, "a remembered sidebar width is used: \(remembered.probe.measure.sidebar)")
    remembered.close()

    // Hiding the sections list gives the facts the whole width.
    let hidden = Offscreen(PropertiesBody(model: model, level: .standard, search: "", show: .all, showSources: false, sidebarShown: false)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
    expect(hidden.probe.measure.sidebar == 0, "hidden sidebar has no width: \(hidden.probe.measure.sidebar)")
    expect(abs(hidden.probe.measure.content - 1440) < 1.5, "hidden sidebar: the facts take 1440: \(hidden.probe.measure.content)")
    hidden.close()

    // Levels never change the layout rule.
    for level in PropertiesLevel.allCases {
        let leveled = Offscreen(PropertiesBody(model: model, level: level, search: "", show: .all, showSources: true, sidebarShown: true)
            .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
        expect(leveled.probe.measure.sidebar > 0 && leveled.probe.measure.content > 0, "\(level.rawValue) lays out")
        leveled.close()
    }
    // A search with nothing found and a model with nothing in it still lay out.
    let none = Offscreen(PropertiesBody(model: model, level: .standard, search: "zzzz", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 1440, height: 900))
    none.close()
    let empty = try PropertiesModel.decode(Data("{}".utf8))
    let bare = Offscreen(PropertiesBody(model: empty, level: .everything, search: "", show: .all, showSources: false, sidebarShown: true)
        .environment(\.paneStore, MemorySettings()), size: CGSize(width: 900, height: 560))
    bare.close()
}

MainActor.assumeIsolated {
    do { try run() } catch { failures += 1; print("FAIL: \(error)") }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
