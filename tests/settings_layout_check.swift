// Hosts the Settings window shell in windows that are never shown, and measures it (D-180).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_settings_layout.py with src/apple/SettingsLayout.swift. Nothing is ordered front. Optional first
// argument: a folder to save a picture of each section's page there.

// Why Swift: the Settings window (a sidebar of sections and a page for each) is SwiftUI code in src/apple/SettingsLayout.swift
// (D-180). Its size rules (opening size, smallest size, scrolling of tall pages, no content wider than the page) can only
// be measured by laying it out. This program hosts the real shell in unshown windows with made-up pages that hold the
// hardest content the real pages have. test_settings_layout.py compiles and runs it and reads "FAIL:" and "MEASURED" lines.
// A failure means a Settings page would grow the window, be cut off, or the window could not be resized sensibly.
import AppKit  // AppKit supplies NSWindow and NSApplication.
// SwiftUI supplies the views being hosted.
import SwiftUI

// Unbuffered output so lines printed before a crash reach the Python test.
setvbuf(stdout, nil, _IONBF, 0)

// Number of failed checks; @MainActor keeps it with the UI code on the main thread.
@MainActor var failures = 0
/// Counts and prints "FAIL: <what>" when ok is false.
@MainActor func expect(_ ok: Bool, _ what: String) {
    // Print the failure only when the condition is false.
    if !ok { failures += 1; print("FAIL: \(what)") }
}

/// Runs the main run loop in 50 ms slices so SwiftUI layout and window resize callbacks can complete.
@MainActor func spin(_ seconds: Double) {
    // The moment to stop spinning.
    let end = Date().addingTimeInterval(seconds)
    // Run the loop in 50 ms slices until the time is up.
    while Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

/// A page with the hardest things the real pages hold: long toggle and picker labels, a very long note with its detail,
/// a text field and a stepper. `rows` makes some sections far taller than the window, so they must scroll.
/// Stand-in page: long labels and notes, a text field and a stepper repeated "rows" times, so tall pages must scroll inside a window of fixed size.
struct SamplePage: View {
    // The section whose page this stands in for.
    let section: SettingsSection
    // How many repeats of the control group to show.
    let rows: Int
    // @State properties give the controls somewhere to keep their values; their contents do not matter to the test.
    @State private var on = true
    // The picker's chosen value.
    @State private var choice = "automatic"
    // The text field's value.
    @State private var text = "{name}_trimmed"
    // The stepper's value.
    @State private var number = 5000

    /// The page content: repeated controls with the longest labels the real pages have.
    var body: some View {
        // The shell's page container, titled like the real section.
        SettingsPage(title: section.title) {
            // Repeat the group "rows" times to make the page short or very tall.
            ForEach(0..<rows, id: \.self) { row in
                // A switch with a very long label.
                Toggle("Give chapters without a picture the first frame of the chapter, number \(row)", isOn: $on)
                // A picker with a very long label.
                Picker("When a recording changes picture shape (MKV), number \(row)", selection: $choice) {
                    // One option with a long name.
                    Text("Automatic (Recommended)").tag("automatic")
                    // A second option with a very long name.
                    Text("Always start at a keyframe and never anywhere else").tag("keyframe")
                }
                // A text field.
                TextField("A remux in the same format", text: $text)
                // A stepper whose label holds a changing number.
                Stepper(value: $number, in: 100...5000, step: 100) { Text("Largest cover picture: \(number) pixels") }
                // A note with a very long visible line and a very long hidden detail (behind the information button): both must wrap, never widen the page.
                SettingNote(summary: String(repeating: "A very long line that must wrap inside the page and never be cut off. ", count: 4),
                            detail: String(repeating: "The rest of the explanation is kept behind the information button. ", count: 30))
            }
        }
    }
}

/// A window that is never ordered front, holding the Settings shell for one section.
@MainActor final class Offscreen {
    // The offscreen window.
    let window: NSWindow
    // The hosting view.
    let host: NSHostingView<AnyView>

    /// Builds a titled window (resizable comes from the shell itself, which is part of what is tested) and hosts the real SettingsShell with the sample page.
    init(section: SettingsSection, rows: Int, size: CGSize) {
        // Make the window at the opening size, deferred until needed (only a title bar; the shell sets its own resize behaviour).
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled],
                          backing: .buffered, defer: true)
        // Stops AppKit freeing the window on close, which would crash under ARC.
        window.isReleasedWhenClosed = false
        // The shell is given a scale of 2 (Retina) and the normal window background.
        host = NSHostingView(rootView: AnyView(
            // The footer is an information-button stand-in image.
            SettingsShell(page: { _ in SamplePage(section: section, rows: rows) }, footer: { Image(systemName: "questionmark.circle") })
                .environment(\.displayScale, 2)
                .background(Color(nsColor: .windowBackgroundColor))))
        // Put the hosting view in the window.
        window.contentView = host
        // The Settings content runs up under the title bar, so a content size here means the visible part plus the title bar's strip.
        let strip = { [unowned window] in window.contentRect(forFrameRect: window.frame).height - window.contentLayoutRect.height }
        // Set the content size so layout starts from exactly this size.
        window.setContentSize(CGSize(width: size.width, height: size.height + strip()))
        // Six layout passes with short waits so sizes settle.
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
        // A window that is resized by hand lets the sizing rules act (they run on every resize); do the same once.
        window.setContentSize(CGSize(width: size.width + 1, height: size.height + strip()))
        // Let the run loop run so the resize is seen.
        spin(0.2)
        // Return to the opening size.
        window.setContentSize(CGSize(width: size.width, height: size.height + strip()))
        // Another six layout passes.
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    /// Writes a PNG of the window for a person to look at; failures are ignored because the picture is optional.
    func save(_ path: String) {
        // Ask the view for a bitmap to draw into; stop silently if it cannot.
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        // Draw the view's contents into the bitmap.
        host.cacheDisplay(in: host.bounds, to: picture)
        // Encode as PNG and write; try? ignores a failure because the picture is optional.
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    /// Detaches the view, closes the window and lets the run loop clear up.
    func close() { window.contentView = nil; window.close(); spin(0.1) }
}

/// Formats a size as "WIDTHxHEIGHT"; absurdly large (unbounded) sizes print as "unbounded".
@MainActor func words(_ size: CGSize) -> String {
    // Absurdly large sizes mean "no limit" and print as "unbounded".
    guard size.width < 100_000, size.height < 100_000 else { return "unbounded" }
    // Otherwise print WIDTHxHEIGHT in whole points.
    return "\(Int(size.width))x\(Int(size.height))"
}

/// Checks the settings shell for every section and for short and tall pages.
@MainActor func run() {
    // Create the shared application object AppKit needs before windows can be made.
    _ = NSApplication.shared
    // Prohibited: no Dock icon and nothing comes to the front.
    NSApp.setActivationPolicy(.prohibited)
    // Optional argument 1: folder for screenshots.
    let pictures = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : nil
    // The size the window should open at (from SettingsLayout).
    let opening = CGSize(width: SettingsLayout.width, height: SettingsLayout.height)
    // Pins the number of sections; adding or removing one means updating this test on purpose.
    expect(SettingsSection.allCases.count == 11, "every section is in the sidebar: \(SettingsSection.allCases.count)")
    // Every section title must be different.
    expect(Set(SettingsSection.allCases.map(\.title)).count == SettingsSection.allCases.count, "titles are different")
    // The smallest allowed size must not exceed the opening size.
    expect(SettingsLayout.minimumWidth <= SettingsLayout.width && SettingsLayout.minimumHeight <= SettingsLayout.height,
           "the smallest size is not above the opening size")

    // Collects the window size asked for by each section, to prove they are all the same.
    var shellSizes = Set<String>()
    // One pass per settings section.
    for section in SettingsSection.allCases {
        // A short page and a page far taller than the window: the window is the same size for both.
        for rows in [1, 14] {
            // Open the real shell at the opening size with a sample page.
            let page = Offscreen(section: section, rows: rows, size: opening)
            // The size the shell asks for (fittingSize); must equal the opening size whether the page is short or very tall.
            let ideal = page.host.fittingSize
            // The Settings content runs up under the title bar, so the hosting view is that strip taller than the part below it.
            let cover = page.window.contentRect(forFrameRect: page.window.frame).height - page.window.contentLayoutRect.height
            // Remember the size this section asked for.
            shellSizes.insert(words(ideal))
            // Print the measurement for the Python test.
            print("MEASURED \(section.title) rows \(rows) window \(words(page.window.contentLayoutRect.size)) ideal \(words(ideal))")
            // The size asked for must equal the opening size, for a short page and a tall one.
            expect(words(ideal) == words(CGSize(width: opening.width, height: opening.height + cover)),
                   "\(section.title) with \(rows) rows asks for \(words(ideal)), not \(words(opening)) plus the title bar strip \(Int(cover))")
            // The window must not have changed size.
            expect(words(page.window.contentLayoutRect.size) == words(opening), "\(section.title): the window changed size")
            // The person must be able to resize the window.
            expect(page.window.styleMask.contains(.resizable), "\(section.title): the window cannot be resized by the person")
            // The window's minimum content size must not be below the layout's smallest size.
            expect(page.window.contentMinSize.width >= SettingsLayout.minimumWidth
                   && page.window.contentMinSize.height - cover >= SettingsLayout.minimumHeight,
                   "\(section.title): the smallest size is \(words(page.window.contentMinSize))")
            // The largest size any sheet may have on this screen.
            let screen = SheetSizing.largest(on: SheetSizing.screenSize())
            // The largest size is bounded by the screen, not unlimited.
            expect(page.window.contentMaxSize.width <= screen.width && page.window.contentMaxSize.height - cover <= screen.height,
                   "\(section.title): the largest size is not bounded: \(words(page.window.contentMaxSize))")
            // Save a screenshot for the first row count of every section and for both row counts of General.
            if let pictures, rows == 1 || section == .general {
                // Name the file by section and row count.
                page.save("\(pictures)/\(section.rawValue)-\(rows).png")
            }
            // Close the window.
            page.close()
        }
        // Content never needs more width than the page has, at the opening size and at the smallest.
        // Two widths: the page's opening width and its smallest (smallest window width less the sidebar and one point).
        for width in [SettingsLayout.pageWidth, SettingsLayout.minimumWidth - SettingsLayout.sidebarWidth - 1] {
            // A hosting controller with a three-row sample page.
            let controller = NSHostingController(rootView: SamplePage(section: section, rows: 3))
            // The width the content needs when offered unlimited height.
            let needed = controller.sizeThatFits(in: CGSize(width: width, height: 100_000))
            // Print the measurement for the Python test.
            print("MEASURED \(section.title) page width \(Int(width)) needs \(Int(needed.width))")
            // The content must need no more width than the page gives (half a point of slack).
            expect(needed.width <= width + 0.5, "\(section.title): content needs \(Int(needed.width)) points, the page has \(Int(width))")
        }
    }
    // All sections and page heights gave one identical shell size.
    expect(shellSizes.count == 1, "the window size differs between sections: \(shellSizes)")
    // Final line for the Python test.
    print(failures == 0 ? "PASSED" : "FAILED")
    // Exit status 0 only when nothing failed.
    exit(failures == 0 ? 0 : 1)
}
// Top-level code is not formally on the main actor, so assert it and run the check.
MainActor.assumeIsolated { run() }
