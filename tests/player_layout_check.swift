// Hosts the real chapter editor and trim player in windows that are never shown, and measures the picture area.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Built by tests/test_player_layout.py with the app's chapter and player files as main.swift. Settings for the dividers
// are held in memory. Nothing is ordered front, nothing is played and no sound is made. Modes:
//   editor CLIP SCRIPT   the chapter editor at the opening size of four screens, then hidden checks, a hidden list,
//                        a remembered divider and the decoding width
//   trim CLIP            the trim player at the opening size of four screens
//   rules CLIP           the decoding width, FFmpeg's arguments and the picture cache's budget
// With a fourth argument (a folder) the editor and trim modes also save a picture of each window there.

import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)

@MainActor var failures = 0
@MainActor func expect(_ ok: Bool, _ what: String) {
    if !ok { failures += 1; print("FAIL: \(what)") }
}

@MainActor func spin(_ seconds: Double, until done: () -> Bool = { false }) {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end && !done() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }
}

final class Probe { var pane = CGSize.zero }

let screens = [CGSize(width: 1440, height: 900), CGSize(width: 1920, height: 1080),
               CGSize(width: 2560, height: 1440), CGSize(width: 3840, height: 2160)]

/// The 16:9 picture that fits an area, in whole points.
func fitted(_ pane: CGSize) -> CGSize {
    let width = min(pane.width, pane.height * 16 / 9)
    return CGSize(width: width.rounded(.down), height: (width * 9 / 16).rounded(.down))
}

func words(_ size: CGSize) -> String { "\(Int(size.width))x\(Int(size.height))" }

/// A window that is never ordered front, holding a view at exactly one size.
@MainActor final class Offscreen {
    let window: NSWindow
    let probe = Probe()
    private let host: NSHostingView<AnyView>

    init<Content: View>(_ view: Content, size: CGSize) {
        window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled, .resizable],
                          backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        let probe = probe
        host = NSHostingView(rootView: AnyView(view
            .environment(\.displayScale, 2)
            .onPreferenceChange(PicturePaneKey.self) { probe.pane = $0 }
            .frame(width: size.width, height: size.height)
            .background(Color(nsColor: .windowBackgroundColor))))
        window.contentView = host
        window.setContentSize(size)
        settle()
    }

    func settle() {
        for _ in 0..<6 { host.layoutSubtreeIfNeeded(); spin(0.05) }
    }

    func save(_ path: String) {
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }

    func close() {
        window.contentView = nil
        window.close()
        spin(0.1)
    }
}

@MainActor func opening(_ minimum: CGSize, _ ideal: CGSize, _ share: CGFloat, _ largest: CGSize, on screen: CGSize) -> CGSize {
    SheetSizing.start(name: "layout-check", minimum: minimum, ideal: ideal, share: share, largest: largest, on: screen,
                      defaults: MemorySettings()) ?? minimum
}

@MainActor func editorSize(_ screen: CGSize) -> CGSize {
    opening(ChapterEditorOpening.minimum, ChapterEditorOpening.ideal, ChapterEditorOpening.screenShare,
            ChapterEditorOpening.largest, on: screen)
}

/// The least the picture area and the 16:9 picture in it may measure, for each screen (docs/plans/player-and-suite-folder.md, A.4).
let editorLeast: [(CGSize, CGSize)] = [(CGSize(width: 620, height: 310), CGSize(width: 550, height: 310)),
                                       (CGSize(width: 880, height: 410), CGSize(width: 730, height: 410)),
                                       (CGSize(width: 1230, height: 720), CGSize(width: 1230, height: 690)),
                                       (CGSize(width: 1980, height: 1270), CGSize(width: 1980, height: 1110))]
let trimLeast: [(CGSize, CGSize)] = [(CGSize(width: 950, height: 460), CGSize(width: 815, height: 460)),
                                     (CGSize(width: 1280, height: 495), CGSize(width: 880, height: 495)),
                                     (CGSize(width: 1720, height: 740), CGSize(width: 1310, height: 740)),
                                     (CGSize(width: 2320, height: 1220), CGSize(width: 2160, height: 1220))]

@MainActor func check(_ what: String, _ screen: CGSize, _ window: CGSize, _ pane: CGSize, _ least: (CGSize, CGSize)) {
    let picture = fitted(pane)
    print("MEASURED \(what) screen \(words(screen)) window \(words(window)) pane \(words(pane)) picture \(words(picture))")
    expect(pane.width >= least.0.width && pane.height >= least.0.height, "\(what) on \(words(screen)): pane \(words(pane)) below \(words(least.0))")
    expect(picture.width >= least.1.width && picture.height >= least.1.height,
           "\(what) on \(words(screen)): picture \(words(picture)) below \(words(least.1))")
}

@MainActor func pixelsWide(_ image: NSImage?) -> Int { image?.representations.first?.pixelsWide ?? 0 }

@MainActor func editor(clip: URL, script: URL, pictures: String?) {
    let model = ChapterEditorModel(target: ChapterTarget(source: clip, purpose: .replaceFile, script: script, existing: nil))
    Task { @MainActor in await model.start() }
    spin(60) { model.active.loaded && model.player.video.picture != nil }
    let session = model.active
    expect(session.loaded, "the chapters were read: \(session.message)")
    expect(model.player.video.picture != nil, "the player shows a picture: \(model.player.video.problem)")
    guard session.loaded else { return }

    func host(_ screen: CGSize, store: MemorySettings, listHidden: Bool = false) -> (Offscreen, CGSize) {
        let size = editorSize(screen)
        let view = ChapterEditorBody(model: model, session: session, finish: { _ in }, listHidden: listHidden)
            .environment(\.paneStore, store)
        return (Offscreen(view, size: size), size)
    }

    for (number, screen) in screens.enumerated() {
        let store = MemorySettings()
        let (shown, size) = host(screen, store: store)
        check("editor", screen, size, shown.probe.pane, editorLeast[number])
        let openHeight = shown.probe.pane.height
        expect(shown.probe.pane.width >= 480, "the player column is at least 480 wide")
        expect(store.values.isEmpty, "opening the editor saves nothing: \(store.values)")
        if let pictures { shown.save("\(pictures)/editor-\(words(screen)).png") }
        // A pane wider than 960 pixels is given pictures decoded 1920 or 2560 wide (never wider than the file's).
        let step = PictureDecoder.width(forPane: Int((shown.probe.pane.width * 2).rounded()))
        spin(30) { model.player.video.decodeWidth == step && pixelsWide(model.player.video.picture) == min(step, 1920) }
        expect(model.player.video.decodeWidth == step, "decoding width \(model.player.video.decodeWidth), wanted \(step)")
        expect(pixelsWide(model.player.video.picture) == min(step, 1920),
               "the picture is \(pixelsWide(model.player.video.picture)) pixels wide for a step of \(step)")
        print("DECODED screen \(words(screen)) step \(step) picture \(pixelsWide(model.player.video.picture)) pixels wide")

        let hidden = MemorySettings()
        hidden.set(true, forKey: PaneLayout.checksHiddenKey)
        shown.close()
        let (closed, closedSize) = host(screen, store: hidden)
        let gain = closed.probe.pane.height - openHeight
        print("MEASURED editor-checks-hidden screen \(words(screen)) window \(words(closedSize)) pane \(words(closed.probe.pane)) picture \(words(fitted(closed.probe.pane)))")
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
    for screen in [screens[1], screens[3]] {
        let (view, size) = host(screen, store: kept)
        let wanted = size.width - 32 - 600 - PaneLayout.divider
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
    expect(!session.hasErrors, "the fresh list has no errors")
    session.addAtStart()
    session.addAtStart()
    spin(30) { session.hasErrors }
    errors.settle()
    if session.hasErrors {
        expect(errors.probe.pane.height < before - 100, "the checks came back: \(before) then \(errors.probe.pane.height)")
        expect(quiet.values[PaneLayout.checksHiddenKey] as? Bool == true, "the remembered choice is kept")
        print("ERRORS shown again: pane height \(Int(before)) then \(Int(errors.probe.pane.height))")
    } else {
        expect(false, "two chapters at the start should be an error")
    }
    errors.close()

    // The list column, the details and the checks keep their minimums beside each other.
    for screen in screens {
        let size = editorSize(screen)
        var sizes: [String: CGSize] = [:]
        func stand(_ name: String) -> some View {
            GeometryReader { box -> Color in sizes[name] = box.size; return Color.gray }
        }
        let panes = ChapterEditorPanes(listHidden: false, checksHidden: false) { stand("chapters") } details: { stand("details") }
            player: { stand("player") } checks: { stand("checks") }
            .environment(\.paneStore, MemorySettings())
        let view = Offscreen(panes, size: CGSize(width: size.width - 32, height: size.height - 200))
        expect((sizes["chapters"]?.width ?? 0) >= 480 && (sizes["player"]?.width ?? 0) >= 480, "columns on \(words(screen)): \(sizes)")
        expect((sizes["details"]?.height ?? 0) >= 200 && (sizes["chapters"]?.height ?? 0) >= 160, "left column on \(words(screen)): \(sizes)")
        expect((sizes["checks"]?.height ?? 0) >= 120 && (sizes["player"]?.height ?? 0) >= 280, "right column on \(words(screen)): \(sizes)")
        view.close()
    }
    model.shutdown()
}

@MainActor func trim(clip: URL, pictures: String?) {
    let entry = JoinClip(url: clip)
    for (number, screen) in screens.enumerated() {
        let size = opening(TrimPlayerOpening.minimum, TrimPlayerOpening.ideal, TrimPlayerOpening.screenShare,
                           TrimPlayerOpening.largest, on: screen)
        let view = TrimPlayerView(clips: [entry], selected: entry.id, unit: "time", destinationExtension: "mkv",
                                  values: { _ in ("", "") }, apply: { _, _, _ in }, done: {})
        let shown = Offscreen(view, size: size)
        // The controls appear once the clip's pictures have been listed.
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

@MainActor func rules(clip: URL) {
    for (pane, width) in [(0, 960), (500, 960), (960, 960), (961, 1920), (1920, 1920), (1921, 2560), (2560, 2560), (6000, 2560)] {
        expect(PictureDecoder.width(forPane: pane) == width, "a pane of \(pane) pixels decodes \(PictureDecoder.width(forPane: pane)), wanted \(width)")
    }
    let timeline = ClipTimeline(stored: [(0, 0.04, true), (0.04, 0.04, false)], fileStart: 0)
    for width in PictureDecoder.widths {
        let arguments = PictureDecoder.arguments(clip, timeline: timeline, from: 0, count: 1, width: width)
        expect(arguments.contains { $0.contains("scale='min(\(width),iw)':-2") }, "arguments for \(width): \(arguments)")
    }
    // A file narrower than the step keeps its own width; a wider one is brought down to the step.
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
    var cache: [Int: Data] = [:]
    for number in 0..<400 { cache[number] = Data(count: 100_000) }
    let trimmed = PictureCache.trimmed(cache, around: 100, budget: 10_000_000)
    expect(trimmed.count == 100 && trimmed.values.reduce(0) { $0 + $1.count } <= 10_000_000, "kept \(trimmed.count)")
    expect(trimmed[100] != nil && trimmed[51] != nil && trimmed[149] != nil && trimmed[300] == nil && trimmed[0] == nil,
           "the pictures nearest the one shown are kept")
    let tiny = PictureCache.trimmed(cache, around: 100, budget: 1)
    expect(tiny.count == 2 * PictureCache.always + 1, "the pictures beside the one shown always stay: \(tiny.count)")
    expect(PictureCache.trimmed(cache, around: 0, budget: 50_000_000).count == 400, "inside the budget nothing is dropped")
    expect(PictureCache.budget == 160 * 1024 * 1024, "budget")
}

@MainActor func run() {
    let arguments = CommandLine.arguments
    _ = NSApplication.shared
    NSApp.setActivationPolicy(.prohibited)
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
MainActor.assumeIsolated { run() }
