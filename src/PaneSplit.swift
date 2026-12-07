// Two panes with a divider that can be dragged, whose side pane keeps a size in points (D-139).
// Copyright © 2026 MWBM Partners. All rights reserved.

// SwiftUI's HSplitView and VSplitView divide a window evenly and can neither be given sizes nor saved, which left the
// chapter editor's player with a quarter of the window. Here one pane (the "side") keeps the size the person gave it,
// and the other (the "main" pane) takes every other point, so all growth of the window goes to it.
//
// How it fits: `PaneLayout` holds the pure sizing rules and the saved sizes (so tests need no window), `PaneRule`
// describes one divider, `PaneDivider` is the draggable line, and `PaneSplit` is the view the chapter editor uses
// to lay out two panes either side by side or stacked. Sizes are saved in the app settings under `paneSize.<name>`.
// SwiftUI overview: https://developer.apple.com/documentation/swiftui (HSplitView, the system control this
// replaces: https://developer.apple.com/documentation/swiftui/hsplitview).

// AppKit is needed for NSCursor, the mouse pointer shape shown over the divider.
import AppKit
// SwiftUI provides the views, layout and gestures.
import SwiftUI

/// What one divider keeps and allows.
struct PaneRule {
    /// The name the side pane's size is remembered under (`paneSize.<name>`).
    let name: String // the settings key suffix; the stored key is "paneSize." plus this
    /// The smallest the side pane may be, in points.
    let sideMinimum: CGFloat // a floor in points so the side pane can never be dragged to nothing
    /// The smallest the main pane may be, in points; the side pane gives way to protect it.
    let mainMinimum: CGFloat // a floor in points so the main pane is never squeezed out by the side pane
    /// The side pane's size when none is remembered, worked out from the whole length of the two panes.
    let standard: (CGFloat) -> CGFloat // a function from the total length to the default side size; it takes the length so the default can be a share of it
}

/// The sizing rules, kept apart from the views so that a test can run them without a window.
enum PaneLayout {
    /// A 1-point line inside this much room that can be grabbed.
    static let divider: CGFloat = 8 // 8 points: wide enough to grab with a mouse, while only 1 point is drawn
    /// What VoiceOver's increment and decrement move a divider by, in points.
    static let adjustStep: CGFloat = 40 // 40 points per VoiceOver increment or decrement

    /// The chapter list and details, beside the player and the checks.
    /// Standard size: 40 percent of the width, but never under 480 or over 760 points.
    // The list column: side minimum 480, main minimum 480.
    static let listColumn = PaneRule(name: "chapterEditor.list", sideMinimum: 480, mainMinimum: 480,
                                     standard: { max(480, min($0 * 0.4, 760)) })
    /// The details, under the chapter list.
    /// Standard size: 45 percent of the height, but never under 260 or over 420 points.
    // Details: side minimum 200, main minimum 160.
    static let details = PaneRule(name: "chapterEditor.details", sideMinimum: 200, mainMinimum: 160,
                                  standard: { max(260, min($0 * 0.45, 420)) })
    /// The checks, under the player.
    /// Standard size: a fixed 170 points whatever the height (the closure ignores its argument).
    // Checks: side minimum 120, main minimum 280.
    static let checks = PaneRule(name: "chapterEditor.checks", sideMinimum: 120, mainMinimum: 280,
                                 standard: { _ in 170 })
    /// Every rule, so that Reset Layout can forget all saved sizes in one pass.
    static let all = [listColumn, details, checks] // array literal of the three rules, in the order the editor uses them
    /// The settings key that remembers whether the person hid the checks pane.
    static let checksHiddenKey = "chapterEditor.checksHidden" // the settings key; renaming it would forget every person's choice

    /// The side pane's size: the one wanted, but leaving the main pane its minimum, and never below its own. When the
    /// room cannot hold both minimums, the side keeps its minimum and the main pane takes what is left.
    /// - Parameters:
    ///   - total: the whole length of both panes and the divider, in points.
    ///   - wanted: the size the person (or the standard) asks for.
    ///   - sideMinimum: the least the side pane may have.
    ///   - mainMinimum: the least the main pane may have.
    /// - Returns: the side pane's size in points, never more than the room.
    static func side(total: CGFloat, wanted: CGFloat, sideMinimum: CGFloat, mainMinimum: CGFloat) -> CGFloat {
        // Room for the two panes once the divider's own width is taken out; never negative.
        let room = max(total - divider, 0)
        // Clamp: the wanted size is capped so the main pane keeps its minimum, raised to the side minimum, and
        // finally capped at the room so the side can never be bigger than the space there is.
        return min(max(sideMinimum, min(wanted, room - mainMinimum)), room)
    }

    /// The main pane's size: whatever the divider and the side pane leave.
    /// - Parameters:
    ///   - total: the whole length in points.
    ///   - side: the side pane's size.
    static func main(total: CGFloat, side: CGFloat) -> CGFloat { max(total - divider - side, 0) }

    /// The settings key a pane's size is saved under.
    static func key(_ name: String) -> String { "paneSize.\(name)" }

    /// The remembered size, or nil when none was saved or what was saved is not a usable size.
    static func remembered(_ name: String, in store: SettingsStore) -> CGFloat? {
        // Accept only a finite Double between 1 and 20,000 points; a damaged or absurd value is ignored so a bad
        // setting cannot make a pane vanish or fill the window.
        guard let value = store.object(forKey: key(name)) as? Double, value.isFinite, value >= 1, value <= 20_000 else { return nil }
        // Convert the saved Double to the CGFloat layout uses.
        return CGFloat(value)
    }

    /// Saves a side pane size, rounded to a whole point. A value that is not finite or is out of range is not saved.
    static func remember(_ size: CGFloat, as name: String, in store: SettingsStore) {
        // Same limits as `remembered`, so nothing is saved that would be refused on reading.
        guard size.isFinite, size >= 1, size <= 20_000 else { return }
        // Store a Double (what the settings store holds) rounded to a whole point.
        store.set(Double(size.rounded()), forKey: key(name))
    }

    /// Forgets a saved size, so the pane goes back to its standard size.
    static func forget(_ name: String, in store: SettingsStore) { store.removeObject(forKey: key(name)) }

    /// The size the side pane shows: the remembered one, else the standard one, kept within the room there is.
    static func shown(_ rule: PaneRule, total: CGFloat, in store: SettingsStore) -> CGFloat {
        // `??` falls back to the rule's standard size when nothing usable was remembered; `side` then clamps it.
        side(total: total, wanted: remembered(rule.name, in: store) ?? rule.standard(total),
             sideMinimum: rule.sideMinimum, mainMinimum: rule.mainMinimum)
    }

    /// Chapter menu, Reset Layout: every divider goes back to its standard place and the checks are shown.
    static func resetAll(in store: SettingsStore) {
        // `$0` is each rule in turn; forget its saved size.
        all.forEach { forget($0.name, in: store) }
        // Remove the "hidden" flag so the checks pane is shown again.
        store.removeObject(forKey: checksHiddenKey)
    }

    /// Whether the person hid the checks pane (false, shown, when nothing is saved).
    static func checksHidden(in store: SettingsStore) -> Bool { store.object(forKey: checksHiddenKey) as? Bool ?? false }

    /// Hidden checks are shown again when errors appear where there were none, because an error stops Save.
    static func revealsChecks(hadErrors: Bool, hasErrors: Bool) -> Bool { hasErrors && !hadErrors }
}

/// The environment key that carries the settings store used to remember divider sizes.
private struct PaneStoreKey: EnvironmentKey {
    /// The app's real settings (UserDefaults) unless a test or preview provides another store.
    static var defaultValue: SettingsStore { UserDefaults.standard } // a computed property: it returns the real settings each time it is asked
}

/// Adds `paneStore` to the SwiftUI environment (https://developer.apple.com/documentation/swiftui/view).
extension EnvironmentValues {
    /// Where dividers are remembered: the app's settings. A test hosting these views gives a store in memory.
    var paneStore: SettingsStore {
        // Read and write through the key above; this is the standard pattern for a custom environment value.
        get { self[PaneStoreKey.self] }
        set { self[PaneStoreKey.self] = newValue } // store the new value under the key; this is the standard pattern for a custom environment value
    }
}

/// How the side pane is shown.
enum PaneSideState: Equatable {
    /// At its remembered or standard size, with a divider that can be dragged.
    case shown // normal case: side pane at its remembered or standard size
    /// At the size its content asks for (a heading, say), with a plain line instead of a divider.
    case collapsed // side pane takes the size its content asks for
    /// Not there at all; the main pane takes the room.
    case hidden // side pane absent
}

/// The line between two panes: drag to move it, double-click to put it back, and VoiceOver can read and adjust it.
private struct PaneDivider: View {
    /// True when the panes are side by side, so that the line is upright.
    let upright: Bool // true for side-by-side panes (the divider is a vertical line)
    /// What VoiceOver reads for this divider.
    let label: String // the accessibility name, such as "Divider between the chapter list and the player"
    /// The side pane's size now.
    let size: CGFloat // the current side pane size in points
    /// True when the side pane is the first one, so that dragging forward makes it bigger.
    let sideFirst: Bool // decides whether a forward drag grows or shrinks the side pane
    /// Called with the size wanted while dragging or adjusting; the owner clamps and saves it.
    let move: (CGFloat) -> Void // callback to the owner, which clamps and saves the size
    /// Called to put the divider back to its standard place.
    let reset: () -> Void // callback that forgets the saved size

    /// The side pane's size when the current drag began; nil when no drag is under way.
    @State private var dragStart: CGFloat? // size when the drag began; the drag's travel is added to it
    /// Whether this view has pushed the resize cursor, so it is popped exactly once.
    @State private var pointer = false // true after cursor.push(), so one pop follows each push

    /// The pointer shape: left-right arrows for an upright divider, up-down arrows for a horizontal one.
    private var cursor: NSCursor { upright ? .resizeLeftRight : .resizeUpDown } // resizeLeftRight and resizeUpDown are AppKit's standard resize pointers

    /// The 1-point line inside an 8-point grab area, with drag, double-click and accessibility actions.
    var body: some View {
        ZStack { // a ZStack overlays its children; here it holds the drawn line
            // The visible line, drawn in the system separator colour so it matches light and dark mode; 1 point
            // thick on the cross axis and as long as the grab area on the other.
            Rectangle().fill(Color(nsColor: .separatorColor))
                .frame(width: upright ? 1 : nil, height: upright ? nil : 1) // 1 point thick across the travel axis, and nil (as long as offered) the other way
        }
        // The grab area: PaneLayout.divider points across, and the full length of the split along.
        .frame(width: upright ? PaneLayout.divider : nil, height: upright ? nil : PaneLayout.divider)
        // Let it stretch along the divider's length (nil on the cross axis keeps the grab width).
        .frame(maxWidth: upright ? nil : .infinity, maxHeight: upright ? .infinity : nil)
        // Make the whole grab area respond to the mouse, not only the thin drawn line.
        .contentShape(Rectangle())
        // Show the resize cursor while the pointer is over the divider. `pointer` makes push/pop balanced,
        // because NSCursor push and pop work as a stack and an unbalanced pop would change another view's cursor.
        .onHover { inside in
            // Push the cursor once when the pointer enters and pop it once when it leaves; the guards keep push and pop balanced.
            if inside, !pointer { cursor.push(); pointer = true } else if !inside, pointer { NSCursor.pop(); pointer = false }
        }
        // If the view goes away while the pointer is over it, give the cursor back.
        .onDisappear { if pointer { NSCursor.pop(); pointer = false } }
        // The screen's coordinates: the divider moves as it is dragged, so its own would move with it.
        .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { drag in
                // Remember the size at the start of the drag; later changes are measured from it.
                let start = dragStart ?? size
                // Store it (only changes on the first event).
                dragStart = start
                // How far the pointer has moved along the divider's travel axis.
                let moved = upright ? drag.translation.width : drag.translation.height
                // Dragging toward the main pane grows a first-placed side pane and shrinks a last-placed one.
                move(start + (sideFirst ? moved : -moved))
            }
            // The drag finished: forget its starting size so the next drag starts fresh.
            .onEnded { _ in dragStart = nil })
        // Double-click puts the divider back to its standard place.
        .onTapGesture(count: 2, perform: reset)
        // Tooltip that teaches both mouse actions.
        .help("Drag to resize. Double-click to put it back.")
        // Make the divider a single accessibility element instead of exposing its inner pieces.
        .accessibilityElement()
        // The name VoiceOver reads.
        .accessibilityLabel(label)
        // The current size, read as the divider's value.
        .accessibilityValue("\(Int(size.rounded())) points")
        // Lets VoiceOver users change the size with the increment and decrement commands.
        .accessibilityAdjustableAction { direction in
            switch direction { // direction is VoiceOver's increment or decrement request
            // Grow by one step.
            case .increment: move(size + PaneLayout.adjustStep)
            // Shrink by one step.
            case .decrement: move(size - PaneLayout.adjustStep)
            // Required for future enum cases; ignore them.
            @unknown default: break
            }
        }
        // A named action in the VoiceOver actions list for the reset.
        .accessibilityAction(named: "Put the divider back", reset)
    }
}

/// Two panes and the divider between them. The side pane keeps its size; the main pane takes the rest.
struct PaneSplit<Main: View, Side: View>: View {
    /// Whether the panes sit left and right, or one above the other.
    enum Direction { case sideBySide, stacked }

    /// Side by side or stacked.
    let direction: Direction // side by side or stacked
    /// The sizing rule and the name the side pane's size is saved under.
    let rule: PaneRule // sizing rule and saved name
    /// True when the side pane is on the left or on top.
    let sideFirst: Bool // true when the side pane is the left or top one
    /// Whether the side pane is shown, collapsed or hidden.
    let state: PaneSideState // shown, collapsed or hidden
    /// What VoiceOver calls the divider.
    let label: String // the divider's VoiceOver name
    /// Changed by the parent when the remembered sizes were changed from outside (Reset Layout), so they are read again.
    let generation: Int // a counter used only to trigger a re-read of the saved size
    /// The main pane's content, built once.
    let main: Main // the main pane's view, built once in the initialiser
    /// The side pane's content, built once.
    let side: Side // the side pane's view, built once in the initialiser

    /// The settings store from the environment, so tests can supply one in memory.
    @Environment(\.paneStore) private var store // reads the paneStore environment value declared above
    /// Bumped each time the divider changes a saved size, so the view reads the new size and redraws.
    @State private var changes = 0 // a counter used only to make SwiftUI redraw

    /// Creates a split. `@ViewBuilder` closures let callers write the two panes as ordinary SwiftUI content.
    /// - Parameters:
    ///   - direction: side by side or stacked.
    ///   - rule: sizing rule and saved name.
    ///   - sideFirst: whether the side pane is first.
    ///   - state: shown, collapsed or hidden (default shown).
    ///   - label: the VoiceOver name of the divider.
    ///   - generation: a counter the parent changes after Reset Layout.
    ///   - main: builds the main pane.
    ///   - side: builds the side pane.
    init(_ direction: Direction, rule: PaneRule, sideFirst: Bool, state: PaneSideState = .shown, label: String,
         generation: Int = 0, @ViewBuilder main: () -> Main, @ViewBuilder side: () -> Side) {
        // Store each plain argument.
        self.direction = direction
        self.rule = rule // keep the sizing rule
        self.sideFirst = sideFirst // keep which pane is first
        self.state = state // keep the display state
        self.label = label // keep the VoiceOver label
        self.generation = generation // keep the reset counter
        // Run the builders once and keep the resulting views.
        self.main = main()
        self.side = side() // and the side pane's view
    }

    /// True when the panes are side by side.
    private var upright: Bool { direction == .sideBySide } // computed: side by side means the divider is a vertical line

    /// Measures the space available, works out the side pane size, and lays out the panes and divider.
    var body: some View {
        // GeometryReader gives the size this view was offered.
        GeometryReader { box in
            // The length along the split direction: width when side by side, height when stacked.
            let total = upright ? box.size.width : box.size.height
            // `changes` and `generation` are read so that a new remembered size is shown.
            let size = changes >= 0 && generation >= 0 ? PaneLayout.shown(rule, total: total, in: store) : 0
            // AnyLayout switches between a horizontal and a vertical stack with no gap between the parts.
            let stack = upright ? AnyLayout(HStackLayout(spacing: 0)) : AnyLayout(VStackLayout(spacing: 0))
            // Each of the three places is filled on its own, so that hiding one pane never rebuilds the others.
            stack {
                // First place: the side pane, or else the main pane.
                if sideFirst { sidePane(size) } else { mainPane(total, size) }
                // Middle: the divider or a plain line.
                line(total, size)
                // Last place: whichever pane was not first.
                if sideFirst { mainPane(total, size) } else { sidePane(size) }
            }
            // Fill the whole offered area, anchored to the top left.
            .frame(width: box.size.width, height: box.size.height, alignment: .topLeading)
        }
    }

    /// The side pane, in the state asked for.
    /// - Parameter size: the side pane's size in points when shown.
    @ViewBuilder private func sidePane(_ size: CGFloat) -> some View {
        // One view per state.
        switch state {
        case .shown: // normal: a fixed-size side pane
            // Fixed size along the split direction; `clipped` stops content drawing outside the pane.
            side.frame(width: upright ? size : nil, height: upright ? nil : size, alignment: .topLeading).clipped()
        case .collapsed: // collapsed: sized by its content
            // fixedSize makes the pane take the size its content wants along the split direction.
            side.fixedSize(horizontal: upright, vertical: !upright)
        case .hidden: // hidden: nothing drawn
            // Nothing is drawn.
            EmptyView()
        }
    }

    /// The main pane: fixed to what the side leaves when both are shown, otherwise it fills everything.
    /// - Parameters:
    ///   - total: the whole length in points.
    ///   - size: the side pane's size.
    @ViewBuilder private func mainPane(_ total: CGFloat, _ size: CGFloat) -> some View {
        // With a full side pane the main pane's size is exact, so the divider drags predictably.
        if state == .shown {
            // What is left after the divider and the side pane.
            let rest = PaneLayout.main(total: total, side: size)
            // Fix the main pane to exactly what is left, so the divider moves it predictably; clipped stops content drawing outside the pane.
            main.frame(width: upright ? rest : nil, height: upright ? nil : rest, alignment: .topLeading).clipped()
        } else {
            // Collapsed or hidden: take all the remaining room.
            main.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    /// The divider (when the side pane is shown), a plain line (collapsed) or nothing (hidden).
    /// - Parameters:
    ///   - total: the whole length in points.
    ///   - size: the side pane's size.
    @ViewBuilder private func line(_ total: CGFloat, _ size: CGFloat) -> some View {
        // One view per state.
        switch state {
        case .shown: // draggable divider
            // The draggable divider. `move` clamps the wanted size to what the room allows and saves it;
            // `reset` forgets the saved size. Both bump `changes` so the view redraws with the new size.
            PaneDivider(upright: upright, label: label, size: size, sideFirst: sideFirst,
                        move: { wanted in
                            PaneLayout.remember(PaneLayout.side(total: total, wanted: wanted, sideMinimum: rule.sideMinimum,
                                                                mainMinimum: rule.mainMinimum), as: rule.name, in: store)
                            changes += 1
                        },
                        reset: { PaneLayout.forget(rule.name, in: store); changes += 1 })
        case .collapsed: // collapsed: a plain line
            // A plain thin line, padded to the same overall width as the divider so nothing shifts.
            Divider().padding(upright ? .horizontal : .vertical, (PaneLayout.divider - 1) / 2)
        case .hidden: // hidden: no line at all
            // No line when the side pane is not there.
            EmptyView()
        }
    }
}
