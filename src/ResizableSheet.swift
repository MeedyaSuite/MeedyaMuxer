// Let a sheet be resized, remember its size and keep it on the screen (D-136).
// Copyright © 2026 MWBM Partners. All rights reserved.

import AppKit
import SwiftUI

/// The sizing rules, kept apart from the window code so that a test can run them without a window.
enum SheetSizing {
    /// Space left free around a sheet on a small screen, in points.
    static let screenMargin: CGFloat = 24
    /// Used when no screen can be asked.
    static let fallbackScreen = CGSize(width: 1440, height: 900)

    /// The part of the screen a window may use: the visible area of the screen with the keyboard focus.
    static func screenSize() -> CGSize {
        let size = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame.size ?? fallbackScreen
        return size.width > 0 && size.height > 0 ? size : fallbackScreen
    }

    /// The most a window may measure on this screen.
    static func largest(on screen: CGSize) -> CGSize {
        CGSize(width: max(screen.width - screenMargin, 1), height: max(screen.height - screenMargin, 1))
    }

    /// The smallest size the sheet may be dragged to: the one asked for, but never more than the screen holds.
    static func minimum(_ wanted: CGSize, on screen: CGSize) -> CGSize {
        let room = largest(on: screen)
        return CGSize(width: min(wanted.width, room.width), height: min(wanted.height, room.height))
    }

    /// A size brought inside the allowed range: not below the minimum, not above the screen.
    static func fit(_ size: CGSize, minimum wanted: CGSize, on screen: CGSize) -> CGSize {
        let low = minimum(wanted, on: screen)
        let room = largest(on: screen)
        return CGSize(width: min(max(size.width, low.width), room.width), height: min(max(size.height, low.height), room.height))
    }

    /// The size a sheet that has not been resized yet opens at: a share of the screen, up to a largest size, and not
    /// below the floor (the size the sheet had before it could be resized).
    static func share(_ fraction: CGFloat, of screen: CGSize, largest cap: CGSize, floor: CGSize) -> CGSize {
        CGSize(width: max(min(screen.width * fraction, cap.width), floor.width),
               height: max(min(screen.height * fraction, cap.height), floor.height))
    }

    /// A window frame brought wholly inside the visible area of its screen. The size is cut to the area (less the margin), and
    /// the top-left corner is kept where it is when it can be, because the title area is what the person needs to reach; when
    /// the window would run off the right or the bottom it is moved up and left just enough.
    static func place(_ frame: CGRect, in visible: CGRect) -> CGRect {
        let room = largest(on: visible.size)
        let width = min(frame.width, room.width), height = min(frame.height, room.height)
        var left = frame.minX, top = frame.maxY
        left = min(max(left, visible.minX), visible.maxX - width)
        top = max(min(top, visible.maxY), visible.minY + height)
        return CGRect(x: left, y: top - height, width: width, height: height)
    }

    /// The area a window may use: the visible area of the screen it is on, else its parent's screen, else the main screen.
    static func visibleArea(of window: NSWindow) -> CGRect {
        let screen = window.screen ?? window.sheetParent?.screen ?? NSScreen.main ?? NSScreen.screens.first
        let area = screen?.visibleFrame ?? CGRect(origin: .zero, size: fallbackScreen)
        return area.width > 0 && area.height > 0 ? area : CGRect(origin: .zero, size: fallbackScreen)
    }

    // MARK: Remembered sizes

    static func key(_ name: String) -> String { "sheetSize.\(name)" }

    /// The size remembered for this sheet, or nil when none was saved or what was saved is not a usable size.
    static func remembered(_ name: String, defaults: SettingsStore = UserDefaults.standard) -> CGSize? {
        guard let list = defaults.object(forKey: key(name)) as? [Double], list.count == 2,
              list.allSatisfy({ $0.isFinite && $0 >= 1 && $0 <= 20_000 }) else { return nil }
        return CGSize(width: list[0], height: list[1])
    }

    static func remember(_ size: CGSize, as name: String, defaults: SettingsStore = UserDefaults.standard) {
        guard size.width.isFinite, size.height.isFinite, size.width >= 1, size.height >= 1 else { return }
        defaults.set([Double(size.width.rounded()), Double(size.height.rounded())], forKey: key(name))
    }

    /// The size the sheet opens at: the remembered size, else a share of the screen, else the ideal size; nil leaves it to the content.
    static func start(name: String, minimum wanted: CGSize, ideal: CGSize?, share fraction: CGFloat?, largest cap: CGSize,
                      on screen: CGSize, defaults: SettingsStore = UserDefaults.standard) -> CGSize? {
        if let saved = remembered(name, defaults: defaults) { return fit(saved, minimum: wanted, on: screen) }
        let floor = CGSize(width: max(wanted.width, ideal?.width ?? 0), height: max(wanted.height, ideal?.height ?? 0))
        if let fraction { return fit(share(fraction, of: screen, largest: cap, floor: floor), minimum: wanted, on: screen) }
        if let ideal { return fit(ideal, minimum: wanted, on: screen) }
        return nil
    }
}

/// Makes the sheet's own window resizable and remembers the size it was left at. See `ResizableSheet`.
private struct SheetWindowConfigurator: NSViewRepresentable {
    let name: String
    let minimum: CGSize
    let start: CGSize
    /// Called with the visible size of the screen the sheet is on when that changes, so the sizes are worked out again.
    let screenChanged: (CGSize) -> Void

    final class Reader: NSView {
        var name = ""
        var minimum = CGSize.zero
        var start = CGSize.zero
        var screenChanged: (CGSize) -> Void = { _ in }
        private var observers: [NSObjectProtocol] = []
        private var opened = false
        private var settling = false
        private var lastScreen = CGSize.zero

        deinit { observers.forEach { NotificationCenter.default.removeObserver($0) } }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            observers.forEach { NotificationCenter.default.removeObserver($0) }
            observers = []
            opened = false
            guard let window else { return }
            // A sheet's window has no .resizable flag unless it is asked for; this adds it. It is harmless when SwiftUI has already set it.
            window.styleMask.insert(.resizable)
            apply(to: window)
            let center = NotificationCenter.default
            observers.append(center.addObserver(forName: NSWindow.didEndLiveResizeNotification, object: window, queue: .main) { [weak self] note in
                guard let self, let window = note.object as? NSWindow else { return }
                SheetSizing.remember(window.contentRect(forFrameRect: window.frame).size, as: self.name)
            })
            // The sheet is made to fit again when its size, its screen or the screens change.
            for (name, object) in [(NSWindow.didResizeNotification, window as AnyObject?), (NSWindow.didChangeScreenNotification, window),
                                   (NSApplication.didChangeScreenParametersNotification, nil)] {
                observers.append(center.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in self?.settle() })
            }
            // The window has its first size by the next turn of the run loop; correct it then if it is off the screen or not the start size.
            DispatchQueue.main.async { [weak self] in self?.settle() }
        }

        /// The window may be neither smaller than the minimum nor larger than the screen, whatever the content asks for.
        private func apply(to window: NSWindow) {
            let area = SheetSizing.visibleArea(of: window)
            window.contentMinSize = SheetSizing.minimum(minimum, on: area.size)
            window.contentMaxSize = SheetSizing.largest(on: area.size)
        }

        func settle() {
            guard let window, !settling else { return }
            settling = true
            defer { settling = false }
            let area = SheetSizing.visibleArea(of: window)
            apply(to: window)
            if area.size != lastScreen { lastScreen = area.size; screenChanged(area.size) }
            let current = window.contentRect(forFrameRect: window.frame).size
            // The first time the sheet opens at its start size; after that it keeps the size it has, cut to the screen.
            let wanted = SheetSizing.fit(opened ? current : start, minimum: minimum, on: area.size)
            opened = true
            var frame = window.frame
            if abs(wanted.width - current.width) > 1 || abs(wanted.height - current.height) > 1 {
                frame.size = window.frameRect(forContentRect: CGRect(origin: .zero, size: wanted)).size
                // AppKit keeps the bottom-left corner when the size changes; the top-left corner is kept instead.
                frame.origin.y = window.frame.maxY - frame.height
            }
            let placed = SheetSizing.place(frame, in: area)
            if abs(placed.minX - window.frame.minX) > 1 || abs(placed.minY - window.frame.minY) > 1
                || abs(placed.width - window.frame.width) > 1 || abs(placed.height - window.frame.height) > 1 {
                window.setFrame(placed, display: true)
            }
        }
    }

    func makeNSView(context: Context) -> Reader {
        let view = Reader()
        update(view)
        return view
    }

    func updateNSView(_ view: Reader, context: Context) { update(view) }

    private func update(_ view: Reader) {
        view.name = name
        view.minimum = minimum
        view.start = start
        view.screenChanged = screenChanged
    }
}

/// The sizes of one sheet, worked out from the screen and the saved size. Kept for the life of the sheet so that a redraw of
/// the parent view does not ask the screen or read the saved size again; it is worked out again only when the screen changes.
final class SheetPlan: ObservableObject {
    struct Sizes { let minimum: CGSize; let start: CGSize }
    private var screen: CGSize?
    private var sizes: Sizes?

    func sizes(_ make: (CGSize) -> Sizes) -> Sizes {
        if let sizes { return sizes }
        let screen = screen ?? SheetSizing.screenSize()
        let made = make(screen)
        self.screen = screen
        sizes = made
        return made
    }

    func screenChanged(to size: CGSize) {
        guard size != screen else { return }
        screen = size
        sizes = nil
        objectWillChange.send()
    }
}

/// Lets a sheet be resized: flexible frame, a resizable window, a size that is remembered for next time, an opening size that
/// is never off the screen, and a smallest size that is never more than the screen holds.
///
/// Give it the sheet's old fixed size as the minimum, so that nothing is cramped at the small end. `idealWidth` and
/// `idealHeight` are the size it opens at when none is remembered; `screenShare` instead opens it at that share of the
/// screen, up to `largestDefault`, and never below the ideal size or the minimum. With none of them the sheet opens at its
/// minimum: the content never decides the opening size, so a large picture or a long list cannot make the sheet bigger
/// than the screen. When the screen is smaller than the minimum asked for, the content keeps that minimum and scrolls.
struct ResizableSheet: ViewModifier {
    let name: String
    let wanted: CGSize
    let ideal: CGSize?
    let share: CGFloat?
    let largest: CGSize
    @StateObject private var plan = SheetPlan()

    init(minWidth: CGFloat, minHeight: CGFloat, idealWidth: CGFloat? = nil, idealHeight: CGFloat? = nil, autosaveName: String,
         screenShare: CGFloat? = nil, largestDefault: CGSize = CGSize(width: 2400, height: 1600)) {
        name = autosaveName
        wanted = CGSize(width: minWidth, height: minHeight)
        ideal = (idealWidth != nil || idealHeight != nil)
            ? CGSize(width: idealWidth ?? minWidth, height: idealHeight ?? minHeight) : nil
        share = screenShare
        largest = largestDefault
    }

    func body(content: Content) -> some View {
        let sizes = plan.sizes { screen in
            let minimum = SheetSizing.minimum(wanted, on: screen)
            let start = SheetSizing.start(name: name, minimum: wanted, ideal: ideal, share: share, largest: largest, on: screen) ?? minimum
            return SheetPlan.Sizes(minimum: minimum, start: start)
        }
        let squeezed = sizes.minimum.width < wanted.width || sizes.minimum.height < wanted.height
        return Group {
            if squeezed {
                // A screen smaller than the sheet's own minimum: the content keeps the minimum it was laid out for and scrolls.
                GeometryReader { box in
                    ScrollView([.horizontal, .vertical]) {
                        content.frame(width: max(box.size.width, wanted.width), height: max(box.size.height, wanted.height))
                    }
                }
            } else {
                content
            }
        }
        .frame(minWidth: sizes.minimum.width, idealWidth: sizes.start.width, maxWidth: .infinity,
               minHeight: sizes.minimum.height, idealHeight: sizes.start.height, maxHeight: .infinity)
        .background(SheetWindowConfigurator(name: name, minimum: sizes.minimum, start: sizes.start,
                                            screenChanged: { plan.screenChanged(to: $0) }))
    }
}

extension View {
    /// Makes this sheet resizable and remembers its size under `autosaveName`. See `ResizableSheet`.
    func resizableSheet(minWidth: CGFloat, minHeight: CGFloat, idealWidth: CGFloat? = nil, idealHeight: CGFloat? = nil,
                        autosaveName: String, screenShare: CGFloat? = nil,
                        largestDefault: CGSize = CGSize(width: 2400, height: 1600)) -> some View {
        modifier(ResizableSheet(minWidth: minWidth, minHeight: minHeight, idealWidth: idealWidth, idealHeight: idealHeight,
                                autosaveName: autosaveName, screenShare: screenShare, largestDefault: largestDefault))
    }
}

/// For work that has no measure at all: what it is and how long it has been running (#310).
struct ElapsedNote: View {
    let what: String
    @State private var began = Date()

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let seconds = Int(max(0, context.date.timeIntervalSince(began)))
            Text("\(what) · \(seconds / 60):\(String(format: "%02d", seconds % 60)) elapsed"
                 + (seconds > 60 ? ". Still working; the time left cannot be estimated for this." : ""))
                .font(.caption.monospacedDigit())
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .onAppear { began = Date() }
    }
}
