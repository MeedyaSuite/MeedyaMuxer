// Let a sheet be resized, remember its size and keep it on the screen (D-136).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// A SwiftUI sheet is normally a fixed-size window sized by its content, which was too small for big screens and
// too large for small ones. This file adds a `.resizableSheet(...)` modifier that (1) lets the sheet's own AppKit
// window be dragged larger, (2) remembers the size the person left it at, per sheet name, in the app settings
// under the key `sheetSize.<name>`, and (3) keeps both the opening size and later sizes
// inside the visible part of the screen. `SheetSizing` holds the pure arithmetic (no window needed, so tests can run
// it), `SheetWindowConfigurator` reaches the real NSWindow, `SheetPlan` caches the worked-out sizes,
// `ResizableSheet` is the modifier, and `ElapsedNote` is a small unrelated progress line used by sheets with
// no measurable progress.
// Apple documentation: https://developer.apple.com/documentation/swiftui/nsviewrepresentable and
// https://developer.apple.com/documentation/appkit (NSWindow, NSScreen, NotificationCenter).

// AppKit gives access to NSWindow, NSScreen and NSView, which SwiftUI does not expose for sheets.
import AppKit
// SwiftUI provides the views and the ViewModifier protocol.
import SwiftUI

/// The sizing rules, kept apart from the window code so that a test can run them without a window.
enum SheetSizing {
    /// Space left free around a sheet on a small screen, in points.
    static let screenMargin: CGFloat = 24 // a margin of 24 points so the sheet never touches the screen edge
    /// Used when no screen can be asked.
    static let fallbackScreen = CGSize(width: 1440, height: 900) // 1440 x 900 points, a common laptop screen, used only when macOS cannot report a screen

    /// The part of the screen a window may use: the visible area of the screen with the keyboard focus.
    static func screenSize() -> CGSize {
        // `visibleFrame` excludes the menu bar and Dock. NSScreen.main is the screen with the key window; fall back
        // to the first screen, then to a fixed size when there are no screens (for example in a test).
        let size = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame.size ?? fallbackScreen
        // Guard against a zero-sized answer from a disconnected display.
        return size.width > 0 && size.height > 0 ? size : fallbackScreen
    }

    /// The most a window may measure on this screen.
    /// - Parameter screen: the usable screen size.
    /// - Returns: the screen less the margin, never below one point.
    static func largest(on screen: CGSize) -> CGSize {
        // max(..., 1) keeps the result positive even on a tiny or odd screen.
        CGSize(width: max(screen.width - screenMargin, 1), height: max(screen.height - screenMargin, 1))
    }

    /// The smallest size the sheet may be dragged to: the one asked for, but never more than the screen holds.
    static func minimum(_ wanted: CGSize, on screen: CGSize) -> CGSize {
        // The most the screen allows.
        let room = largest(on: screen)
        // Each side is the smaller of what was asked for and what fits.
        return CGSize(width: min(wanted.width, room.width), height: min(wanted.height, room.height))
    }

    /// A size brought inside the allowed range: not below the minimum, not above the screen.
    static func fit(_ size: CGSize, minimum wanted: CGSize, on screen: CGSize) -> CGSize {
        // Lower bound: the wanted minimum, cut to the screen.
        let low = minimum(wanted, on: screen)
        // Upper bound: the largest the screen allows.
        let room = largest(on: screen)
        // Clamp each side: raise to the lower bound first, then cap at the upper bound (the cap wins if they clash).
        return CGSize(width: min(max(size.width, low.width), room.width), height: min(max(size.height, low.height), room.height))
    }

    /// The size a sheet that has not been resized yet opens at: a share of the screen, up to a largest size, and not
    /// below the floor (the size the sheet had before it could be resized).
    static func share(_ fraction: CGFloat, of screen: CGSize, largest cap: CGSize, floor: CGSize) -> CGSize {
        // Per side: the fraction of the screen, capped, then raised to the floor.
        CGSize(width: max(min(screen.width * fraction, cap.width), floor.width),
               height: max(min(screen.height * fraction, cap.height), floor.height))
    }

    /// A window frame brought wholly inside the visible area of its screen. The size is cut to the area (less the margin), and
    /// the top-left corner is kept where it is when it can be, because the title area is what the person needs to reach; when
    /// the window would run off the right or the bottom it is moved up and left just enough.
    static func place(_ frame: CGRect, in visible: CGRect) -> CGRect {
        // The largest size allowed in this area.
        let room = largest(on: visible.size)
        // Cut the window to that size.
        let width = min(frame.width, room.width), height = min(frame.height, room.height)
        // AppKit's origin is bottom-left, so the top edge is maxY; work with the left and top edges.
        var left = frame.minX, top = frame.maxY
        // Keep the left edge inside the area, and the right edge too.
        left = min(max(left, visible.minX), visible.maxX - width)
        // Keep the top edge inside the area, and the bottom edge too (top must be at least `height` above the area's bottom).
        top = max(min(top, visible.maxY), visible.minY + height)
        // Convert back to a bottom-left origin frame.
        return CGRect(x: left, y: top - height, width: width, height: height)
    }

    /// The area a window may use: the visible area of the screen it is on, else its parent's screen, else the main screen.
    static func visibleArea(of window: NSWindow) -> CGRect {
        // A sheet may not have its own screen yet, so try the window it is attached to before the main screen.
        let screen = window.screen ?? window.sheetParent?.screen ?? NSScreen.main ?? NSScreen.screens.first
        // Use the screen's usable area, or a fixed rectangle when there is no screen.
        let area = screen?.visibleFrame ?? CGRect(origin: .zero, size: fallbackScreen)
        // Reject a zero-sized area.
        return area.width > 0 && area.height > 0 ? area : CGRect(origin: .zero, size: fallbackScreen)
    }

    // MARK: Remembered sizes

    /// The settings key a sheet's size is saved under.
    static func key(_ name: String) -> String { "sheetSize.\(name)" }

    /// The size remembered for this sheet, or nil when none was saved or what was saved is not a usable size.
    static func remembered(_ name: String, defaults: SettingsStore = UserDefaults.standard) -> CGSize? {
        // Expect exactly two numbers [width, height], each finite and between 1 and 20,000 points, so a damaged
        // setting cannot produce a tiny or enormous sheet.
        guard let list = defaults.object(forKey: key(name)) as? [Double], list.count == 2,
              // The second condition: both numbers must be finite and between 1 and 20,000 points, so a damaged saved value is ignored.
              list.allSatisfy({ $0.isFinite && $0 >= 1 && $0 <= 20_000 }) else { return nil }
        // Build the size from the two numbers.
        return CGSize(width: list[0], height: list[1])
    }

    /// Saves a sheet's size as [width, height], rounded to whole points. A non-finite or smaller-than-one value is not saved.
    static func remember(_ size: CGSize, as name: String, defaults: SettingsStore = UserDefaults.standard) {
        // Refuse unusable values so a bad measurement cannot be stored.
        guard size.width.isFinite, size.height.isFinite, size.width >= 1, size.height >= 1 else { return }
        // Doubles in an array are a form the settings store can hold (a property list array).
        defaults.set([Double(size.width.rounded()), Double(size.height.rounded())], forKey: key(name))
    }

    /// The size the sheet opens at: the remembered size, else a share of the screen, else the ideal size; nil leaves it to the content.
    static func start(name: String, minimum wanted: CGSize, ideal: CGSize?, share fraction: CGFloat?, largest cap: CGSize,
                      on screen: CGSize, defaults: SettingsStore = UserDefaults.standard) -> CGSize? {
        // First choice: what the person left it at last time, fitted to this screen.
        if let saved = remembered(name, defaults: defaults) { return fit(saved, minimum: wanted, on: screen) }
        // The share of the screen never goes below the minimum or the ideal size, whichever is bigger.
        let floor = CGSize(width: max(wanted.width, ideal?.width ?? 0), height: max(wanted.height, ideal?.height ?? 0))
        // Second choice: a share of the screen, when the sheet asked for one.
        if let fraction { return fit(share(fraction, of: screen, largest: cap, floor: floor), minimum: wanted, on: screen) }
        // Third choice: the ideal size.
        if let ideal { return fit(ideal, minimum: wanted, on: screen) }
        // Nothing asked for: the caller uses the minimum.
        return nil
    }
}

/// Makes the sheet's own window resizable and remembers the size it was left at. See `ResizableSheet`.
///
/// An NSViewRepresentable (https://developer.apple.com/documentation/swiftui/nsviewrepresentable) places an
/// invisible AppKit view in the sheet; once that view is in a window it can change the window itself.
private struct SheetWindowConfigurator: NSViewRepresentable {
    /// The name the size is saved under.
    let name: String // the saved-size name, for example "chapterEditor"
    /// The smallest content size, already cut to the screen.
    let minimum: CGSize // the smallest content size, cut to the screen
    /// The size to open at, already fitted.
    let start: CGSize // the opening size, fitted to the screen
    /// Called with the visible size of the screen the sheet is on when that changes, so the sizes are worked out again.
    let screenChanged: (CGSize) -> Void // a callback; the owner then recomputes the sizes

    /// The invisible AppKit view that does the window work.
    final class Reader: NSView {
        /// The saved-size name (set by `update`).
        var name = "" // set by update(_:)
        /// The minimum content size.
        var minimum = CGSize.zero // set by update(_:)
        /// The opening size.
        var start = CGSize.zero // set by update(_:)
        /// Callback when the screen's usable size changes.
        var screenChanged: (CGSize) -> Void = { _ in } // the default does nothing; update(_:) sets the real callback
        /// The notification observers to remove again when the view leaves its window.
        private var observers: [NSObjectProtocol] = [] // notification observers, removed when the view leaves its window
        /// False until the sheet has been given its opening size once.
        private var opened = false // false until the opening size has been applied once
        /// True while `settle` is running, so the resizes it causes do not start it again.
        private var settling = false // guards against the resizes `settle` itself causes
        /// The last screen size reported, to notice a change.
        private var lastScreen = CGSize.zero // the last visible screen size, to notice a change

        /// Remove every observer when the view is destroyed, so no callback arrives for a dead view.
        deinit { observers.forEach { NotificationCenter.default.removeObserver($0) } }

        /// Called by AppKit when the view is added to or removed from a window; this is where the window is configured.
        override func viewDidMoveToWindow() {
            // Always call the superclass version.
            super.viewDidMoveToWindow()
            // Drop observers from any earlier window.
            observers.forEach { NotificationCenter.default.removeObserver($0) }
            // Forget them.
            observers = []
            // A new window gets its opening size again.
            opened = false
            // Nothing to do when the view was removed from its window.
            guard let window else { return }
            // A sheet's window has no .resizable flag unless it is asked for; this adds it. It is harmless when SwiftUI has already set it.
            window.styleMask.insert(.resizable)
            // Set the minimum and maximum content sizes now.
            apply(to: window)
            // The default notification centre delivers AppKit's window events.
            let center = NotificationCenter.default
            // When the person finishes dragging the edge, save the content size under this sheet's name.
            // `[weak self]` avoids a retain cycle between the view and the observer closure.
            observers.append(center.addObserver(forName: NSWindow.didEndLiveResizeNotification, object: window, queue: .main) { [weak self] note in
                // Both the view and the window must still exist.
                guard let self, let window = note.object as? NSWindow else { return }
                // Save the content area's size (the frame without title bar and borders).
                SheetSizing.remember(window.contentLayoutRect.size, as: self.name)
            })
            // The sheet is made to fit again when its size, its screen or the screens change.
            // The last pair has a nil object because the screen-parameters notification comes from the app, not the window.
            for (name, object) in [(NSWindow.didResizeNotification, window as AnyObject?), (NSWindow.didChangeScreenNotification, window),
                                   (NSApplication.didChangeScreenParametersNotification, nil)] {
                // Each event runs `settle`, which corrects the size and position.
                observers.append(center.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in self?.settle() })
            }
            // The window has its first size by the next turn of the run loop; correct it then if it is off the screen or not the start size.
            DispatchQueue.main.async { [weak self] in self?.settle() }
        }

        /// How much of the window's content area the title bar covers when the content runs up under it (0 for an ordinary window).
        /// The Settings window does this (see `SettingsLayout.swift`); the sizes in this file always mean the part below the title bar.
        private func titleBarCover(of window: NSWindow) -> CGFloat {
            // An ordinary window keeps its content below the title bar, so nothing is covered.
            guard window.styleMask.contains(.fullSizeContentView) else { return 0 }
            // The height of a title bar is what a titled window adds to an empty content area; this works even before the window has a size.
            return NSWindow.frameRect(forContentRect: .zero, styleMask: window.styleMask.subtracting(.fullSizeContentView)).height
        }

        /// The window may be neither smaller than the minimum nor larger than the screen, whatever the content asks for.
        /// - Parameter window: the sheet's window.
        private func apply(to window: NSWindow) {
            // Usable area of the window's screen.
            let area = SheetSizing.visibleArea(of: window)
            // The strip under the title bar, added so the sizes still mean the visible part.
            let cover = titleBarCover(of: window)
            // The smallest the person can drag it to (plus the title bar strip, if any).
            let least = SheetSizing.minimum(minimum, on: area.size)
            window.contentMinSize = CGSize(width: least.width, height: least.height + cover)
            // The largest it can reach, so it cannot be dragged off the screen.
            let most = SheetSizing.largest(on: area.size)
            window.contentMaxSize = CGSize(width: most.width, height: most.height + cover)
        }

        /// Brings the window to the right size and position: opening size the first time, then the current size cut to
        /// the screen, with the top-left corner kept in place and the whole window kept visible.
        func settle() {
            // Do nothing without a window, or if a call is already in progress.
            guard let window, !settling else { return }
            // Mark busy so resizes made below do not re-enter this function through the notifications.
            settling = true
            // `defer` runs when the function exits by any route and clears the flag.
            defer { settling = false }
            // Usable screen area now.
            let area = SheetSizing.visibleArea(of: window)
            // Refresh the min and max sizes in case the screen changed.
            apply(to: window)
            // Tell the owner when the screen size changed, so it works out the sizes again.
            if area.size != lastScreen { lastScreen = area.size; screenChanged(area.size) }
            // The window's current content size.
            let current = window.contentLayoutRect.size // the part below the title bar
            // The first time the sheet opens at its start size; after that it keeps the size it has, cut to the screen.
            let wanted = SheetSizing.fit(opened ? current : start, minimum: minimum, on: area.size)
            // From now on, keep the person's size.
            opened = true
            // Start from the current frame.
            var frame = window.frame
            // Resize only when the difference is more than one point, which avoids loops caused by rounding.
            if abs(wanted.width - current.width) > 1 || abs(wanted.height - current.height) > 1 {
                // Convert the wanted content size to a full frame size (adds the title bar and borders).
                frame.size = window.frameRect(forContentRect: CGRect(origin: .zero, size: CGSize(width: wanted.width, height: wanted.height + titleBarCover(of: window)))).size
                // AppKit keeps the bottom-left corner when the size changes; the top-left corner is kept instead.
                frame.origin.y = window.frame.maxY - frame.height
            }
            // Move the frame inside the visible area if needed.
            let placed = SheetSizing.place(frame, in: area)
            // Apply it only when it differs by more than a point from where the window is now.
            if abs(placed.minX - window.frame.minX) > 1 || abs(placed.minY - window.frame.minY) > 1
                // The window is moved or resized only if any edge differs by more than one point, which avoids loops caused by rounding.
                || abs(placed.width - window.frame.width) > 1 || abs(placed.height - window.frame.height) > 1 {
                // Set the frame and redraw.
                window.setFrame(placed, display: true)
            }
        }
    }

    /// Creates the invisible view. Required by NSViewRepresentable.
    func makeNSView(context: Context) -> Reader {
        // A new reader.
        let view = Reader()
        // Copy the current values into it.
        update(view)
        return view // return the configured view to SwiftUI
    }

    /// Called by SwiftUI when the values change; copies them into the existing view.
    func updateNSView(_ view: Reader, context: Context) { update(view) }

    /// Copies the SwiftUI values into the AppKit view.
    private func update(_ view: Reader) {
        // Each assignment mirrors one stored property.
        view.name = name
        view.minimum = minimum // store the sheet's saved-size name
        view.start = start // store the minimum content size
        view.screenChanged = screenChanged // store the opening size
    } // store the screen-changed callback
}

/// The sizes of one sheet, worked out from the screen and the saved size. Kept for the life of the sheet so that a redraw of
/// the parent view does not ask the screen or read the saved size again; it is worked out again only when the screen changes.
///
/// An ObservableObject (https://developer.apple.com/documentation/swiftui/stateobject is how it is held)
/// tells SwiftUI to redraw when `objectWillChange` is sent.
final class SheetPlan: ObservableObject {
    /// The two sizes a sheet needs.
    struct Sizes { let minimum: CGSize; let start: CGSize }
    /// The screen size the sizes were worked out for; nil before the first time.
    private var screen: CGSize? // nil before the first calculation
    /// The cached result; nil means it has to be worked out.
    private var sizes: Sizes? // nil when the cache is empty

    /// Returns the sizes, working them out with `make` only when there is no cached answer.
    /// - Parameter make: computes the sizes for a given screen size.
    func sizes(_ make: (CGSize) -> Sizes) -> Sizes {
        // Cached: return it with no screen query.
        if let sizes { return sizes }
        // Use the remembered screen size, or ask the system the first time.
        let screen = screen ?? SheetSizing.screenSize()
        // Work out the sizes.
        let made = make(screen)
        // Remember both so a redraw does not repeat the work.
        self.screen = screen
        sizes = made // keep the worked-out sizes for next time
        return made // return them to the caller
    }

    /// Called when the sheet's screen changed; throws away the cache so the sizes are worked out again.
    /// - Parameter size: the new visible screen size.
    func screenChanged(to size: CGSize) {
        // The same size as before needs no redraw.
        guard size != screen else { return }
        // Store the new screen size.
        screen = size
        // Clear the cache.
        sizes = nil
        // Tell SwiftUI to redraw the sheet, which will call `sizes` again.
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
///
/// A ViewModifier (https://developer.apple.com/documentation/swiftui/view) wraps a view and returns a changed one.
struct ResizableSheet: ViewModifier {
    /// The name the size is saved under.
    let name: String // the saved-size name
    /// The minimum size the sheet was designed for.
    let wanted: CGSize // the minimum size the sheet was designed for, before it is cut to the screen
    /// The size to open at when nothing is saved, if any.
    let ideal: CGSize? // nil when no ideal size was given
    /// The share of the screen to open at, if any.
    let share: CGFloat? // nil when no share of the screen was given
    /// The cap on a share-of-screen opening size.
    let largest: CGSize // the upper limit for a share-of-screen opening size
    /// Holds the worked-out sizes for the life of the sheet; `@StateObject` keeps one instance across redraws.
    @StateObject private var plan = SheetPlan() // one SheetPlan for the sheet's lifetime

    /// Creates the modifier.
    /// - Parameters:
    ///   - minWidth: smallest width the sheet was designed for.
    ///   - minHeight: smallest height.
    ///   - idealWidth: opening width when none is saved (optional).
    ///   - idealHeight: opening height when none is saved (optional).
    ///   - autosaveName: the name the size is remembered under.
    ///   - screenShare: open at this fraction of the screen instead (optional).
    ///   - largestDefault: cap for the screen share; defaults to 2400 by 1600.
    init(minWidth: CGFloat, minHeight: CGFloat, idealWidth: CGFloat? = nil, idealHeight: CGFloat? = nil, autosaveName: String,
         screenShare: CGFloat? = nil, largestDefault: CGSize = CGSize(width: 2400, height: 1600)) {
        // Store the name.
        name = autosaveName
        // The minimum asked for.
        wanted = CGSize(width: minWidth, height: minHeight)
        // An ideal size exists when either side is given; a missing side falls back to the minimum.
        ideal = (idealWidth != nil || idealHeight != nil)
            // The second half of the ternary: when neither ideal size was given, there is no ideal size (nil).
            ? CGSize(width: idealWidth ?? minWidth, height: idealHeight ?? minHeight) : nil
        // Store the share.
        share = screenShare
        // Store the cap.
        largest = largestDefault
    }

    /// Wraps the sheet content with a flexible frame and the window configurator.
    func body(content: Content) -> some View {
        // Work out (or fetch from the cache) the minimum and opening sizes for this screen.
        let sizes = plan.sizes { screen in
            // The minimum, cut to the screen.
            let minimum = SheetSizing.minimum(wanted, on: screen)
            // The opening size; if nothing asks for one, open at the minimum.
            let start = SheetSizing.start(name: name, minimum: wanted, ideal: ideal, share: share, largest: largest, on: screen) ?? minimum
            // Return the pair of minimum and start sizes for this screen.
            return SheetPlan.Sizes(minimum: minimum, start: start)
        }
        // True when the screen is smaller than the sheet's designed minimum.
        let squeezed = sizes.minimum.width < wanted.width || sizes.minimum.height < wanted.height
        // Choose between a scrolling layout (a small screen) and the normal layout.
        return Group {
            if squeezed { // a screen smaller than the designed minimum
                // A screen smaller than the sheet's own minimum: the content keeps the minimum it was laid out for and scrolls.
                GeometryReader { box in
                    // Scroll in both directions so nothing is unreachable.
                    ScrollView([.horizontal, .vertical]) {
                        // At least the designed minimum, or the window size when that is bigger.
                        content.frame(width: max(box.size.width, wanted.width), height: max(box.size.height, wanted.height))
                    }
                }
            } else {
                // Normal case: the content as it is.
                content
            }
        }
        // A flexible frame: the minimum, an ideal (opening) size, and no upper limit (the window caps it).
        .frame(minWidth: sizes.minimum.width, idealWidth: sizes.start.width, maxWidth: .infinity,
               minHeight: sizes.minimum.height, idealHeight: sizes.start.height, maxHeight: .infinity)
        // Add the invisible view that makes the real window resizable; it reports screen changes back to the plan.
        .background(SheetWindowConfigurator(name: name, minimum: sizes.minimum, start: sizes.start,
                                            screenChanged: { plan.screenChanged(to: $0) }))
    }
}

/// Adds the `resizableSheet` shortcut to every SwiftUI view.
extension View {
    /// Makes this sheet resizable and remembers its size under `autosaveName`. See `ResizableSheet`.
    func resizableSheet(minWidth: CGFloat, minHeight: CGFloat, idealWidth: CGFloat? = nil, idealHeight: CGFloat? = nil,
                        autosaveName: String, screenShare: CGFloat? = nil,
                        largestDefault: CGSize = CGSize(width: 2400, height: 1600)) -> some View {
        // Apply the ResizableSheet modifier with the same arguments.
        modifier(ResizableSheet(minWidth: minWidth, minHeight: minHeight, idealWidth: idealWidth, idealHeight: idealHeight,
                                autosaveName: autosaveName, screenShare: screenShare, largestDefault: largestDefault))
    }
}

/// For work that has no measure at all: what it is and how long it has been running (#310).
struct ElapsedNote: View {
    /// A short description of the work, shown before the time.
    let what: String // for example "Working" or "Reading"
    /// When the note appeared; reset on appear so the time starts from when it is visible.
    @State private var began = Date() // the time the note appeared

    /// A caption that updates once a second: the description, the minutes and seconds elapsed, and after a minute
    /// a note that the time left cannot be estimated.
    var body: some View {
        // TimelineView redraws on a schedule; `.periodic` ticks every second from now.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            // Whole seconds since the note began, never negative.
            let seconds = Int(max(0, context.date.timeIntervalSince(began)))
            // Minutes, then seconds padded to two digits ("%02d"); the extra sentence appears after 60 seconds.
            Text("\(what) · \(seconds / 60):\(String(format: "%02d", seconds % 60)) elapsed"
                 + (seconds > 60 ? ". Still working; the time left cannot be estimated for this." : ""))
                // Small text with equal-width digits so the time does not jitter as it changes.
                .font(.caption.monospacedDigit())
                // Secondary colour: this is a quiet status line.
                .foregroundStyle(.secondary)
                // Allow wrapping to extra lines rather than being cut off; the width stays flexible.
                .fixedSize(horizontal: false, vertical: true)
        }
        // Restart the clock each time the view appears.
        .onAppear { began = Date() }
    }
}
