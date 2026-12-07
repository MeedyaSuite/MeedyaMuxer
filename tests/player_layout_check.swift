// Hosts the real chapter editor and trim player in windows that are never shown, and measures the picture area.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_player_layout.py with the app's chapter and player files as main.swift. Settings for the dividers
// are held in memory. Nothing is ordered front, nothing is played and no sound is made. Modes:
//   editor CLIP SCRIPT   the chapter editor at the opening size of four screens, then hidden checks, a hidden list,
//                        a remembered divider and the decoding width
//   trim CLIP            the trim player at the opening size of four screens
//   rules CLIP           the decoding width, FFmpeg's arguments and the picture cache's budget
// With a fourth argument (a folder) the editor and trim modes also save a picture of each window there.

// Why this exists: the layout rules (how big the picture area is on a given screen, which pane gives way first, how wide
// pictures are decoded) can only be measured by really laying out the SwiftUI views. This program does that in windows
// that are created but never shown, so it works in an unattended test run. It is compiled with the app's chapter editor
// and trim player sources, with this file as main.swift (top-level code is allowed there), by test_player_layout.py,
// which reads the "FAIL:" and "MEASURED" lines. A failure means the player would be too small on a common screen size.
// AppKit supplies NSWindow and NSApplication; SwiftUI supplies the views being hosted.
import AppKit
import SwiftUI

// Turn off output buffering so lines printed before a crash or timeout still reach the Python test.
setvbuf(stdout, nil, _IONBF, 0)

// Count of failed checks. @MainActor ties it to the main thread, where all UI work must happen.
@MainActor var failures = 0
// Counts and prints a failure ("FAIL: ...") when ok is false.
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

// Lets the main run loop run for up to this many seconds, or until done() returns true. Layout, image decoding and
// Task results arrive through the run loop, so a plain sleep would never let them complete.
@MainActor func spin(_ seconds: Double, until done: () -> Bool = { false }) {
    let end = Date().addingTimeInterval(seconds)
    // Run the loop in 50 ms slices and re-check the condition after each.
    while Date() < end && !done() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

// A box the SwiftUI view writes the measured picture-area size into (through a preference), so the test can read it afterwards.
final class Probe { var pane = CGSize.zero }

// The four screen sizes tested, in points: a small laptop, full HD, 1440p and 4K.
let screens = [CGSize(width: 1440, height: 900), CGSize(width: 1920, height: 1080),
               CGSize(width: 2560, height: 1440), CGSize(width: 3840, height: 2160)]

/// The 16:9 picture that fits an area, in whole points.
func fitted(_ pane: CGSize) -> CGSize {
    // The picture is as wide as the area allows, limited by the height at 16:9; rounded down to whole points.
    let width = min(pane.width, pane.height * 16 / 9)
    return CGSize(width: width.rounded(.down), height: (width * 9 / 16).rounded(.down))
}

// Formats a size as "WIDTHxHEIGHT" for messages.
func words(_ size: CGSize) -> String { "\(Int(size.width))x\(Int(size.height))" }

/// A window that is never ordered front, holding a view at exactly one size.
@MainActor final class Offscreen {
    let window: NSWindow
    let probe = Probe()
    // The hosting view that puts a SwiftUI view into an AppKit window.
    private let host: NSHostingView<AnyView>

    // Builds a titled, resizable window of the given size, deferred so no window-server resources are used until needed, and puts the view in it.
    init<Content: View>(_ view: Content, size: CGSize) {
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled, .resizable],
                          backing: .buffered, defer: true)
        // Stops AppKit freeing the window on close, which would crash under ARC (Swift's automatic reference counting).
        window.isReleasedWhenClosed = false
        // Copy to a local so the closure below does not capture self before init has finished.
        let probe = probe
        // The view is given a scale factor of 2 (a Retina screen), reports its picture-area size through PicturePaneKey, is forced to exactly the window size and has the normal window background.
        host = NSHostingView(rootView: AnyView(view
            .environment(\.displayScale, 2)
            .onPreferenceChange(PicturePaneKey.self) { probe.pane = $0 }
            .frame(width: size.width, height: size.height)
            .background(Color(nsColor: .windowBackgroundColor))))
        window.contentView = host
        window.setContentSize(size)
        // Lay the view out before anyone measures it.
        settle()
    }

    // Forces layout six times with short pauses, because a first layout can change what a second one measures (GeometryReader values flow in later).
    func settle() {
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    // Writes a PNG of the window's contents to path, for a person to look at; a failure to render or write is ignored on purpose (the picture is optional).
    func save(_ path: String) {
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    // Detaches and closes the window and lets the run loop clear up so windows do not pile up across loops.
    func close() {
        window.contentView = nil
        window.close()
        spin(0.1)
    }
}

// The size a sheet opens at on a screen, from the same SheetSizing rule the app uses; an in-memory settings store means no remembered size can interfere, and the minimum is used if no size is returned.
@MainActor func opening(_ minimum: CGSize, _ ideal: CGSize, _ share: CGFloat, _ largest: CGSize, on screen: CGSize) -> CGSize {
    SheetSizing.start(name: "layout-check", minimum: minimum, ideal: ideal, share: share, largest: largest, on: screen,
                      defaults: MemorySettings()) ?? minimum
}

// The chapter editor's opening size on a screen, from its own constants.
@MainActor func editorSize(_ screen: CGSize) -> CGSize {
    opening(ChapterEditorOpening.minimum, ChapterEditorOpening.ideal, ChapterEditorOpening.screenShare,
            ChapterEditorOpening.largest, on: screen)
}

/// The least the picture area and the 16:9 picture in it may measure, for each screen (docs/plans/player-and-suite-folder.md, A.4).
// For each screen in order: (smallest acceptable picture area, smallest acceptable 16:9 picture). The numbers come from the plan, section A.4; lowering them hides a shrinking player.
let editorLeast: [(CGSize, CGSize)] = [(CGSize(width: 620, height: 310), CGSize(width: 550, height: 310)),
                                       (CGSize(width: 880, height: 410), CGSize(width: 730, height: 410)),
                                       (CGSize(width: 1230, height: 720), CGSize(width: 1230, height: 690)),
                                       (CGSize(width: 1980, height: 1270), CGSize(width: 1980, height: 1110))]
// Same table for the trim player.
let trimLeast: [(CGSize, CGSize)] = [(CGSize(width: 950, height: 460), CGSize(width: 815, height: 460)),
                                     (CGSize(width: 1280, height: 495), CGSize(width: 880, height: 495)),
                                     (CGSize(width: 1720, height: 740), CGSize(width: 1310, height: 740)),
                                     (CGSize(width: 2320, height: 1220), CGSize(width: 2160, height: 1220))]

// Prints the measured sizes (MEASURED line, parsed by the Python test) and fails when the picture area or the 16:9 picture is below the table's minimum.
@MainActor func check(_ what: String, _ screen: CGSize, _ window: CGSize, _ pane: CGSize, _ least: (CGSize, CGSize)) {
    let picture = fitted(pane)
    print("MEASURED \(what) screen \(words(screen)) window \(words(window)) pane \(words(pane)) picture \(words(picture))")
    expect(pane.width >= least.0.width && pane.height >= least.0.height, "\(what) on \(words(screen)): pane \(words(pane)) below \(words(least.0))")
    expect(picture.width >= least.1.width && picture.height >= least.1.height,
           "\(what) on \(words(screen)): picture \(words(picture)) below \(words(least.1))")
}

// Width in pixels of an image's first representation, or 0 when there is none; used to see what size the decoder really produced.
@MainActor func pixelsWide(_ image: NSImage?) -> Int { image?.representations.first?.pixelsWide ?? 0 }

// Mode "editor": opens the real chapter editor on a clip and script, measures it at each screen size and in the special states (checks hidden, list hidden, remembered divider, smallest window, new errors, pane minimums). pictures, when given, is a folder for PNG screenshots.
@MainActor func editor(clip: URL, script: URL, pictures: String?) {
    // The same model object the app uses, pointed at the clip and the chapter script.
    let model = ChapterEditorModel(target: ChapterTarget(source: clip, purpose: .replaceFile, script: script, existing: nil))
    // Start loading in a Task (async work) on the main actor; start() reads chapters and the first picture.
    Task { @MainActor in await model.start() }
    // Wait up to 60 seconds for the chapters and a first picture, since they are read by helper programs.
    spin(60) { model.active.loaded && model.player.video.picture != nil }
    let session = model.active
    // Fails if the chapters could not be read; the message says why.
    expect(session.loaded, "the chapters were read: \(session.message)")
    // Fails if the player could not show a picture.
    expect(model.player.video.picture != nil, "the player shows a picture: \(model.player.video.problem)")
    // Stop here: nothing below can be measured without a loaded session.
    guard session.loaded else { return }

    // Builds the editor body in an offscreen window at the editor's opening size for a screen. The store holds divider sizes; listHidden hides the chapter list. Returns the window and its size.
    func host(_ screen: CGSize, store: MemorySettings, listHidden: Bool = false) -> (Offscreen, CGSize) {
        let size = editorSize(screen)
        let view = ChapterEditorBody(model: model, session: session, finish: { _ in }, listHidden: listHidden)
            // Gives the view the in-memory divider store instead of the real preferences.
            .environment(\.paneStore, store)
        return (Offscreen(view, size: size), size)
    }

    // Main loop: one pass per screen size.
    for (number, screen) in screens.enumerated() {
        let store = MemorySettings()
        let (shown, size) = host(screen, store: store)
        check("editor", screen, size, shown.probe.pane, editorLeast[number])
        // Remember the picture-area height with the checks visible, to compare after hiding them.
        let openHeight = shown.probe.pane.height
        expect(shown.probe.pane.width >= 480, "the player column is at least 480 wide")
        // Merely opening the window must not write any divider size to settings.
        expect(store.values.isEmpty, "opening the editor saves nothing: \(store.values)")
        if let pictures { shown.save("\(pictures)/editor-\(words(screen)).png") }
        // A pane wider than 960 pixels is given pictures decoded 1920 or 2560 wide (never wider than the file's).
        // The decode width the app should pick for this pane; the pane is doubled because of the 2x display scale.
        let step = PictureDecoder.width(forPane: Int((shown.probe.pane.width * 2).rounded()))
        // Wait up to 30 s for the player to switch to that width and show a picture at it.
        spin(30) { model.player.video.decodeWidth == step && pixelsWide(model.player.video.picture) == min(step, 1920) }
        expect(model.player.video.decodeWidth == step, "decoding width \(model.player.video.decodeWidth), wanted \(step)")
        // The picture is never wider than the file itself (the test clip is 1920 wide at most).
        expect(pixelsWide(model.player.video.picture) == min(step, 1920),
               "the picture is \(pixelsWide(model.player.video.picture)) pixels wide for a step of \(step)")
        print("DECODED screen \(words(screen)) step \(step) picture \(pixelsWide(model.player.video.picture)) pixels wide")

        // Second pass at the same screen with the checks pane hidden through the saved setting.
        let hidden = MemorySettings()
        hidden.set(true, forKey: PaneLayout.checksHiddenKey)
        // Close the first window so only one is laid out at a time.
        shown.close()
        let (closed, closedSize) = host(screen, store: hidden)
        let gain = closed.probe.pane.height - openHeight
        print("MEASURED editor-checks-hidden screen \(words(screen)) window \(words(closedSize)) pane \(words(closed.probe.pane)) picture \(words(fitted(closed.probe.pane)))")
        // Hiding the checks must give the player at least 110 more points of height; otherwise the toggle does nothing useful.
        expect(gain >= 110, "hiding the checks gives the player at least 110 points more, got \(gain)")
        if let pictures { closed.save("\(pictures)/editor-checks-hidden-\(words(screen)).png") }
        closed.close()
    }

    // The chapter list hidden: the player takes the whole width.
    let (wide, wideSize) = host(screens[0], store: MemorySettings(), listHidden: true)
    print("MEASURED editor-list-hidden screen \(words(screens[0])) window \(words(wideSize)) pane \(words(wide.probe.pane))")
    expect(wide.probe.pane.width >= 1080, "with the list hidden the player is \(wide.probe.pane.width) wide")
    wide.close()

    // A remembered divider is used, and the player gives up exactly that room.
    let kept = MemorySettings()
    PaneLayout.remember(600, as: PaneLayout.listColumn.name, in: kept)
    // Check on full HD and 4K.
    for screen in [screens[1], screens[3]] {
        let (view, size) = host(screen, store: kept)
        // Window width minus 32 points of padding, the 600-point list column and the divider.
        let wanted = size.width - 32 - 600 - PaneLayout.divider
        // Within one point, because of rounding.
        expect(abs(view.probe.pane.width - wanted) <= 1, "remembered 600 on \(words(screen)): player \(view.probe.pane.width), wanted \(wanted)")
        view.close()
    }

    // The smallest window the sheet allows: the player is still there at its least.
    let smallest = Offscreen(ChapterEditorBody(model: model, session: session, finish: { _ in })
        .environment(\.paneStore, MemorySettings()), size: ChapterEditorOpening.minimum)
    print("MEASURED editor-smallest window \(words(ChapterEditorOpening.minimum)) pane \(words(smallest.probe.pane))")
    expect(smallest.probe.pane.width >= 480 && smallest.probe.pane.height >= 150, "smallest window pane \(words(smallest.probe.pane))")
    if let pictures { smallest.save("\(pictures)/editor-smallest.png") }
    smallest.close()

    // Hidden checks come back when an error appears, without changing what is remembered.
    let quiet = MemorySettings()
    quiet.set(true, forKey: PaneLayout.checksHiddenKey)
    let (errors, _) = host(screens[1], store: quiet)
    let before = errors.probe.pane.height
    // Precondition: a fresh chapter list has no errors, so any error later is caused by the edits below.
    expect(!session.hasErrors, "the fresh list has no errors")
    // Adding two chapters at the very start makes two chapters share the same time, which the checks must flag as an error.
    session.addAtStart()
    session.addAtStart()
    spin(30) { session.hasErrors }
    errors.settle()
    if session.hasErrors {
        // The checks pane came back (the picture area lost over 100 points)...
        expect(errors.probe.pane.height < before - 100, "the checks came back: \(before) then \(errors.probe.pane.height)")
        // ...without changing the saved "hidden" choice.
        expect(quiet.values[PaneLayout.checksHiddenKey] as? Bool == true, "the remembered choice is kept")
        print("ERRORS shown again: pane height \(Int(before)) then \(Int(errors.probe.pane.height))")
    } else {
        expect(false, "two chapters at the start should be an error")
    }
    errors.close()

    // The list column, the details and the checks keep their minimums beside each other.
    // Pane minimums: lay out only the four panes with plain grey stand-ins to isolate the split rules from the real content.
    for screen in screens {
        let size = editorSize(screen)
        var sizes: [String: CGSize] = [:]
        // A grey view that records its own size under a name.
        func stand(_ name: String) -> some View {
            GeometryReader { box -> Color in sizes[name] = box.size; return Color.gray }
        }
        let panes = ChapterEditorPanes(listHidden: false, checksHidden: false) { stand("chapters") } details: { stand("details") }
            player: { stand("player") } checks: { stand("checks") }
            .environment(\.paneStore, MemorySettings())
        // Sized like the editor body: the width less 32 points of padding and the height less 200 for the header and buttons.
        let view = Offscreen(panes, size: CGSize(width: size.width - 32, height: size.height - 200))
        expect((sizes["chapters"]?.width ?? 0) >= 480 && (sizes["player"]?.width ?? 0) >= 480, "columns on \(words(screen)): \(sizes)")
        expect((sizes["details"]?.height ?? 0) >= 200 && (sizes["chapters"]?.height ?? 0) >= 160, "left column on \(words(screen)): \(sizes)")
        expect((sizes["checks"]?.height ?? 0) >= 120 && (sizes["player"]?.height ?? 0) >= 280, "right column on \(words(screen)): \(sizes)")
        view.close()
    }
    // Stop the model's helper processes so nothing is left running.
    model.shutdown()
}

// Mode "trim": opens the real trim player on a single clip at each screen size and checks the picture area against trimLeast.
@MainActor func trim(clip: URL, pictures: String?) {
    let entry = JoinClip(url: clip)
    for (number, screen) in screens.enumerated() {
        let size = opening(TrimPlayerOpening.minimum, TrimPlayerOpening.ideal, TrimPlayerOpening.screenShare,
                           TrimPlayerOpening.largest, on: screen)
        // Callbacks are empty because only layout is measured; no trim is applied.
        let view = TrimPlayerView(clips: [entry], selected: entry.id, unit: "time", destinationExtension: "mkv",
                                  values: { _ in ("", "") }, apply: { _, _, _ in }, done: {})
        let shown = Offscreen(view, size: size)
        // The controls appear once the clip's pictures have been listed.
        // Wait until the picture area has stopped changing for 60 passes in a row.
        var last = CGSize.zero, steady = 0
        spin(40) {
            steady = shown.probe.pane == last ? steady + 1 : 0
            last = shown.probe.pane
            return steady > 60
        }
        shown.settle()
        check("trim", screen, size, shown.probe.pane, trimLeast[number])
        if let pictures { shown.save("\(pictures)/trim-\(words(screen)).png") }
        shown.close()
    }
}

// Mode "rules": checks decoder and cache rules that need no window: the width steps, FFmpeg's scale argument, real decoding of a narrow clip and the picture cache budget.
@MainActor func rules(clip: URL) {
    // Pane width in pixels to the decode width: up to 960 gives 960, up to 1920 gives 1920, above gives 2560.
    for (pane, width) in [(0, 960), (500, 960), (960, 960), (961, 1920), (1920, 1920), (1921, 2560), (2560, 2560), (6000, 2560)] {
        expect(PictureDecoder.width(forPane: pane) == width, "a pane of \(pane) pixels decodes \(PictureDecoder.width(forPane: pane)), wanted \(width)")
    }
    // A two-picture timeline made up in memory; no file is needed for the argument check.
    let timeline = ClipTimeline(stored: [(0, 0.04, true), (0.04, 0.04, false)], fileStart: 0)
    for width in PictureDecoder.widths {
        let arguments = PictureDecoder.arguments(clip, timeline: timeline, from: 0, count: 1, width: width)
        // Each argument list must contain the scale filter capped at that width, so FFmpeg never enlarges a small file.
        expect(arguments.contains { $0.contains("scale='min(\(width),iw)':-2") }, "arguments for \(width): \(arguments)")
    }
    // A file narrower than the step keeps its own width; a wider one is brought down to the step.
    // The test clip is 1280 wide: it keeps 960 at a 960 step, and is not enlarged at 1920 or 2560.
    for (width, wanted) in [(960, 960), (1920, 1280), (2560, 1280)] {
        if let read = try? ClipTimeline.read(clip, in: HelperGroup()) {
            let images = PictureDecoder.decode(clip, timeline: read, from: 0, count: 1, width: width, in: HelperGroup())
            let found = pixelsWide(images.first.flatMap(NSImage.init(data:)))
            expect(found == wanted, "a 1280-wide file at step \(width) gives \(found), wanted \(wanted)")
        } else {
            expect(false, "the narrow clip was not read")
        }
    }
    // The cache: made up sizes, never over the budget except for the pictures next to the one shown.
    // Cache test with made-up data: 400 pictures of 100 000 bytes each.
    var cache: [Int: Data] = [:]
    for number in 0..<400 { cache[number] = Data(count: 100_000) }
    // Trim to a 10 MB budget around picture 100.
    let trimmed = PictureCache.trimmed(cache, around: 100, budget: 10_000_000)
    // Exactly 100 pictures fit in 10 MB.
    expect(trimmed.count == 100 && trimmed.values.reduce(0) { $0 + $1.count } <= 10_000_000, "kept \(trimmed.count)")
    // The ones nearest the shown picture survive, far ones are dropped.
    expect(trimmed[100] != nil && trimmed[51] != nil && trimmed[149] != nil && trimmed[300] == nil && trimmed[0] == nil,
           "the pictures nearest the one shown are kept")
    // A budget of 1 byte keeps only the pictures right beside the shown one.
    let tiny = PictureCache.trimmed(cache, around: 100, budget: 1)
    expect(tiny.count == 2 * PictureCache.always + 1, "the pictures beside the one shown always stay: \(tiny.count)")
    expect(PictureCache.trimmed(cache, around: 0, budget: 50_000_000).count == 400, "inside the budget nothing is dropped")
    // Pins the real budget: 160 MiB.
    expect(PictureCache.budget == 160 * 1024 * 1024, "budget")
}

// Program body: starts the AppKit application object (needed for windows) in "prohibited" mode, so there is no Dock icon and nothing comes to the front, then runs the requested mode.
@MainActor func run() {
    let arguments = CommandLine.arguments
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
    // Optional fourth argument: the folder for screenshots.
    let pictures = arguments.count > 4 ? arguments[4] : nil
    switch arguments[1] {
    case "editor": editor(clip: URL(fileURLWithPath: arguments[2]), script: URL(fileURLWithPath: arguments[3]), pictures: pictures)
    case "trim": trim(clip: URL(fileURLWithPath: arguments[2]), pictures: pictures)
    case "rules": rules(clip: URL(fileURLWithPath: arguments[2]))
    default: expect(false, "unknown mode")
    }
    print(failures == 0 ? "PASSED" : "FAILED")
    exit(failures == 0 ? 0 : 1)
}
// Top-level code is not formally on the main actor, so assert it is and call run().
MainActor.assumeIsolated { run() }
