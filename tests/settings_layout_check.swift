// Hosts the Settings window shell in windows that are never shown, and measures it (D-180).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_settings_layout.py with src/SettingsLayout.swift. Nothing is ordered front. Optional first
// argument: a folder to save a picture of each section's page there.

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

/// A page with the hardest things the real pages hold: long toggle and picker labels, a very long note with its detail,
/// a text field and a stepper. `rows` makes some sections far taller than the window, so they must scroll.
struct SamplePage: View {
    let section: SettingsSection
    let rows: Int
    @State private var on = true
    @State private var choice = "automatic"
    @State private var text = "{name}_trimmed"
    @State private var number = 5000

    var body: some View {
        SettingsPage(title: section.title) {
            ForEach(0..<rows, id: \.self) { row in
                Toggle("Give chapters without a picture the first frame of the chapter, number \(row)", isOn: $on)
                Picker("When a recording changes picture shape (MKV), number \(row)", selection: $choice) {
                    Text("Automatic (Recommended)").tag("automatic")
                    Text("Always start at a keyframe and never anywhere else").tag("keyframe")
                }
                TextField("A remux in the same format", text: $text)
                Stepper(value: $number, in: 100...5000, step: 100) { Text("Largest cover picture: \(number) pixels") }
                SettingNote(summary: String(repeating: "A very long line that must wrap inside the page and never be cut off. ", count: 4),
                            detail: String(repeating: "The rest of the explanation is kept behind the information button. ", count: 30))
            }
        }
    }
}

/// A window that is never ordered front, holding the Settings shell for one section.
@MainActor final class Offscreen {
    let window: NSWindow
    let host: NSHostingView<AnyView>

    init(section: SettingsSection, rows: Int, size: CGSize) {
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled],
                          backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        host = NSHostingView(rootView: AnyView(
            SettingsShell(page: { _ in SamplePage(section: section, rows: rows) }, footer: { Image(systemName: "questionmark.circle") })
                .environment(\.displayScale, 2)
                .background(Color(nsColor: .windowBackgroundColor))))
        window.contentView = host
        window.setContentSize(size)
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
        // A window that is resized by hand lets the sizing rules act (they run on every resize); do the same once.
        window.setContentSize(CGSize(width: size.width + 1, height: size.height))
        spin(0.2)
        window.setContentSize(size)
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    func save(_ path: String) {
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

@MainActor func words(_ size: CGSize) -> String {
    guard size.width < 100_000, size.height < 100_000 else { return "unbounded" }
    return "\(Int(size.width))x\(Int(size.height))"
}

@MainActor func run() {
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    let pictures = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : nil
    let opening = CGSize(width: SettingsLayout.width, height: SettingsLayout.height)
    expect(SettingsSection.allCases.count == 11, "every section is in the sidebar: \(SettingsSection.allCases.count)")
    expect(Set(SettingsSection.allCases.map(\.title)).count == SettingsSection.allCases.count, "titles are different")
    expect(SettingsLayout.minimumWidth <= SettingsLayout.width && SettingsLayout.minimumHeight <= SettingsLayout.height,
           "the smallest size is not above the opening size")

    var shellSizes = Set<String>()
    for section in SettingsSection.allCases {
        // A short page and a page far taller than the window: the window is the same size for both.
        for rows in [1, 14] {
            let page = Offscreen(section: section, rows: rows, size: opening)
            let ideal = page.host.fittingSize
            shellSizes.insert(words(ideal))
            print("MEASURED \(section.title) rows \(rows) window \(words(page.window.contentLayoutRect.size)) ideal \(words(ideal))")
            expect(words(ideal) == words(opening), "\(section.title) with \(rows) rows asks for \(words(ideal)), not \(words(opening))")
            expect(words(page.window.contentLayoutRect.size) == words(opening), "\(section.title): the window changed size")
            expect(page.window.styleMask.contains(.resizable), "\(section.title): the window cannot be resized by the person")
            expect(page.window.contentMinSize.width >= SettingsLayout.minimumWidth
                   && page.window.contentMinSize.height >= SettingsLayout.minimumHeight,
                   "\(section.title): the smallest size is \(words(page.window.contentMinSize))")
            let screen = SheetSizing.largest(on: SheetSizing.screenSize())
            expect(page.window.contentMaxSize.width <= screen.width && page.window.contentMaxSize.height <= screen.height,
                   "\(section.title): the largest size is not bounded: \(words(page.window.contentMaxSize))")
            if let pictures, rows == 1 || section == .general {
                page.save("\(pictures)/\(section.rawValue)-\(rows).png")
            }
            page.close()
        }
        // Content never needs more width than the page has, at the opening size and at the smallest.
        for width in [SettingsLayout.pageWidth, SettingsLayout.minimumWidth - SettingsLayout.sidebarWidth - 1] {
            let controller = NSHostingController(rootView: SamplePage(section: section, rows: 3))
            let needed = controller.sizeThatFits(in: CGSize(width: width, height: 100_000))
            print("MEASURED \(section.title) page width \(Int(width)) needs \(Int(needed.width))")
            expect(needed.width <= width + 0.5, "\(section.title): content needs \(Int(needed.width)) points, the page has \(Int(width))")
        }
    }
    expect(shellSizes.count == 1, "the window size differs between sections: \(shellSizes)")
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
MainActor.assumeIsolated { run() }
