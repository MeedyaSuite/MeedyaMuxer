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

    // MARK: Remembered sizes

    static func key(_ name: String) -> String { "sheetSize.\(name)" }

    /// The size remembered for this sheet, or nil when none was saved or what was saved is not a usable size.
    static func remembered(_ name: String, defaults: UserDefaults = .standard) -> CGSize? {
        guard let list = defaults.array(forKey: key(name)) as? [Double], list.count == 2,
              list.allSatisfy({ $0.isFinite && $0 >= 1 && $0 <= 20_000 }) else { return nil }
        return CGSize(width: list[0], height: list[1])
    }

    static func remember(_ size: CGSize, as name: String, defaults: UserDefaults = .standard) {
        guard size.width.isFinite, size.height.isFinite, size.width >= 1, size.height >= 1 else { return }
        defaults.set([Double(size.width.rounded()), Double(size.height.rounded())], forKey: key(name))
    }

    /// The size the sheet opens at: the remembered size, else a share of the screen, else the ideal size; nil leaves it to the content.
    static func start(name: String, minimum wanted: CGSize, ideal: CGSize?, share fraction: CGFloat?, largest cap: CGSize,
                      on screen: CGSize, defaults: UserDefaults = .standard) -> CGSize? {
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
    let start: CGSize?

    final class Reader: NSView {
        var name = ""
        var minimum = CGSize.zero
        var start: CGSize?
        private var observer: NSObjectProtocol?

        deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let observer { NotificationCenter.default.removeObserver(observer) }
            observer = nil
            guard let window else { return }
            // A sheet's window has no .resizable flag unless it is asked for; this adds it. It is harmless when SwiftUI has already set it.
            window.styleMask.insert(.resizable)
            window.contentMinSize = minimum
            observer = NotificationCenter.default.addObserver(forName: NSWindow.didEndLiveResizeNotification, object: window,
                                                              queue: .main) { [weak self] note in
                guard let self, let window = note.object as? NSWindow else { return }
                SheetSizing.remember(window.contentRect(forFrameRect: window.frame).size, as: self.name)
            }
            // The window has its first size by the next turn of the run loop; correct it then if it is off the screen or not the start size.
            DispatchQueue.main.async { [weak self] in self?.settle() }
        }

        private func settle() {
            guard let window else { return }
            let screen = window.screen?.visibleFrame.size ?? SheetSizing.screenSize()
            let current = window.contentRect(forFrameRect: window.frame).size
            let wanted = SheetSizing.fit(start ?? current, minimum: minimum, on: screen)
            if abs(wanted.width - current.width) > 1 || abs(wanted.height - current.height) > 1 {
                window.setContentSize(wanted)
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
    }
}

/// Lets a sheet be resized: flexible frame, a resizable window, a size that is remembered for next time, an opening size that
/// is never off the screen, and a smallest size that is never more than the screen holds.
///
/// Give it the sheet's old fixed size as the minimum, so that nothing is cramped at the small end. `idealWidth` and
/// `idealHeight` are the size it opens at when none is remembered; `screenShare` instead opens it at that share of the
/// screen, up to `largestDefault`, and never below the ideal size or the minimum.
struct ResizableSheet: ViewModifier {
    let name: String
    let minimum: CGSize
    let screen: CGSize
    @State private var start: CGSize?

    init(minWidth: CGFloat, minHeight: CGFloat, idealWidth: CGFloat? = nil, idealHeight: CGFloat? = nil, autosaveName: String,
         screenShare: CGFloat? = nil, largestDefault: CGSize = CGSize(width: 2400, height: 1600)) {
        let screen = SheetSizing.screenSize()
        let wanted = CGSize(width: minWidth, height: minHeight)
        let ideal = (idealWidth != nil || idealHeight != nil)
            ? CGSize(width: idealWidth ?? minWidth, height: idealHeight ?? minHeight) : nil
        name = autosaveName
        self.screen = screen
        minimum = SheetSizing.minimum(wanted, on: screen)
        _start = State(initialValue: SheetSizing.start(name: autosaveName, minimum: wanted, ideal: ideal, share: screenShare,
                                                      largest: largestDefault, on: screen))
    }

    func body(content: Content) -> some View {
        content
            .frame(minWidth: minimum.width, idealWidth: start?.width, maxWidth: .infinity,
                   minHeight: minimum.height, idealHeight: start?.height, maxHeight: .infinity)
            .background(SheetWindowConfigurator(name: name, minimum: minimum, start: start))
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
