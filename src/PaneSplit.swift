// Two panes with a divider that can be dragged, whose side pane keeps a size in points (D-139).
// Copyright © 2026 MWBM Partners. All rights reserved.

// SwiftUI's HSplitView and VSplitView divide a window evenly and can neither be given sizes nor saved, which left the
// chapter editor's player with a quarter of the window. Here one pane (the "side") keeps the size the person gave it,
// and the other (the "main" pane) takes every other point, so all growth of the window goes to it.

import AppKit
import SwiftUI

/// What one divider keeps and allows.
struct PaneRule {
    /// The name the side pane's size is remembered under (`paneSize.<name>`).
    let name: String
    let sideMinimum: CGFloat
    let mainMinimum: CGFloat
    /// The side pane's size when none is remembered, worked out from the whole length of the two panes.
    let standard: (CGFloat) -> CGFloat
}

/// The sizing rules, kept apart from the views so that a test can run them without a window.
enum PaneLayout {
    /// A 1-point line inside this much room that can be grabbed.
    static let divider: CGFloat = 8
    /// What VoiceOver's increment and decrement move a divider by, in points.
    static let adjustStep: CGFloat = 40

    /// The chapter list and details, beside the player and the checks.
    static let listColumn = PaneRule(name: "chapterEditor.list", sideMinimum: 480, mainMinimum: 480,
                                     standard: { max(480, min($0 * 0.4, 760)) })
    /// The details, under the chapter list.
    static let details = PaneRule(name: "chapterEditor.details", sideMinimum: 200, mainMinimum: 160,
                                  standard: { max(260, min($0 * 0.45, 420)) })
    /// The checks, under the player.
    static let checks = PaneRule(name: "chapterEditor.checks", sideMinimum: 120, mainMinimum: 280,
                                 standard: { _ in 170 })
    static let all = [listColumn, details, checks]
    static let checksHiddenKey = "chapterEditor.checksHidden"

    /// The side pane's size: the one wanted, but leaving the main pane its minimum, and never below its own. When the
    /// room cannot hold both minimums, the side keeps its minimum and the main pane takes what is left.
    static func side(total: CGFloat, wanted: CGFloat, sideMinimum: CGFloat, mainMinimum: CGFloat) -> CGFloat {
        let room = max(total - divider, 0)
        return min(max(sideMinimum, min(wanted, room - mainMinimum)), room)
    }

    static func main(total: CGFloat, side: CGFloat) -> CGFloat { max(total - divider - side, 0) }

    static func key(_ name: String) -> String { "paneSize.\(name)" }

    /// The remembered size, or nil when none was saved or what was saved is not a usable size.
    static func remembered(_ name: String, in store: SettingsStore) -> CGFloat? {
        guard let value = store.object(forKey: key(name)) as? Double, value.isFinite, value >= 1, value <= 20_000 else { return nil }
        return CGFloat(value)
    }

    static func remember(_ size: CGFloat, as name: String, in store: SettingsStore) {
        guard size.isFinite, size >= 1, size <= 20_000 else { return }
        store.set(Double(size.rounded()), forKey: key(name))
    }

    static func forget(_ name: String, in store: SettingsStore) { store.removeObject(forKey: key(name)) }

    /// The size the side pane shows: the remembered one, else the standard one, kept within the room there is.
    static func shown(_ rule: PaneRule, total: CGFloat, in store: SettingsStore) -> CGFloat {
        side(total: total, wanted: remembered(rule.name, in: store) ?? rule.standard(total),
             sideMinimum: rule.sideMinimum, mainMinimum: rule.mainMinimum)
    }

    /// Chapter menu, Reset Layout: every divider goes back to its standard place and the checks are shown.
    static func resetAll(in store: SettingsStore) {
        all.forEach { forget($0.name, in: store) }
        store.removeObject(forKey: checksHiddenKey)
    }

    static func checksHidden(in store: SettingsStore) -> Bool { store.object(forKey: checksHiddenKey) as? Bool ?? false }

    /// Hidden checks are shown again when errors appear where there were none, because an error stops Save.
    static func revealsChecks(hadErrors: Bool, hasErrors: Bool) -> Bool { hasErrors && !hadErrors }
}

private struct PaneStoreKey: EnvironmentKey {
    static var defaultValue: SettingsStore { UserDefaults.standard }
}

extension EnvironmentValues {
    /// Where dividers are remembered: the app's settings. A test hosting these views gives a store in memory.
    var paneStore: SettingsStore {
        get { self[PaneStoreKey.self] }
        set { self[PaneStoreKey.self] = newValue }
    }
}

/// How the side pane is shown.
enum PaneSideState: Equatable {
    /// At its remembered or standard size, with a divider that can be dragged.
    case shown
    /// At the size its content asks for (a heading, say), with a plain line instead of a divider.
    case collapsed
    /// Not there at all; the main pane takes the room.
    case hidden
}

/// The line between two panes: drag to move it, double-click to put it back, and VoiceOver can read and adjust it.
private struct PaneDivider: View {
    /// True when the panes are side by side, so that the line is upright.
    let upright: Bool
    let label: String
    /// The side pane's size now.
    let size: CGFloat
    /// True when the side pane is the first one, so that dragging forward makes it bigger.
    let sideFirst: Bool
    let move: (CGFloat) -> Void
    let reset: () -> Void

    @State private var dragStart: CGFloat?
    @State private var pointer = false

    private var cursor: NSCursor { upright ? .resizeLeftRight : .resizeUpDown }

    var body: some View {
        ZStack {
            Rectangle().fill(Color(nsColor: .separatorColor))
                .frame(width: upright ? 1 : nil, height: upright ? nil : 1)
        }
        .frame(width: upright ? PaneLayout.divider : nil, height: upright ? nil : PaneLayout.divider)
        .frame(maxWidth: upright ? nil : .infinity, maxHeight: upright ? .infinity : nil)
        .contentShape(Rectangle())
        .onHover { inside in
            if inside, !pointer { cursor.push(); pointer = true } else if !inside, pointer { NSCursor.pop(); pointer = false }
        }
        .onDisappear { if pointer { NSCursor.pop(); pointer = false } }
        // The screen's coordinates: the divider moves as it is dragged, so its own would move with it.
        .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { drag in
                let start = dragStart ?? size
                dragStart = start
                let moved = upright ? drag.translation.width : drag.translation.height
                move(start + (sideFirst ? moved : -moved))
            }
            .onEnded { _ in dragStart = nil })
        .onTapGesture(count: 2, perform: reset)
        .help("Drag to resize. Double-click to put it back.")
        .accessibilityElement()
        .accessibilityLabel(label)
        .accessibilityValue("\(Int(size.rounded())) points")
        .accessibilityAdjustableAction { direction in
            switch direction {
            case .increment: move(size + PaneLayout.adjustStep)
            case .decrement: move(size - PaneLayout.adjustStep)
            @unknown default: break
            }
        }
        .accessibilityAction(named: "Put the divider back", reset)
    }
}

/// Two panes and the divider between them. The side pane keeps its size; the main pane takes the rest.
struct PaneSplit<Main: View, Side: View>: View {
    enum Direction { case sideBySide, stacked }

    let direction: Direction
    let rule: PaneRule
    /// True when the side pane is on the left or on top.
    let sideFirst: Bool
    let state: PaneSideState
    /// What VoiceOver calls the divider.
    let label: String
    /// Changed by the parent when the remembered sizes were changed from outside (Reset Layout), so they are read again.
    let generation: Int
    let main: Main
    let side: Side

    @Environment(\.paneStore) private var store
    @State private var changes = 0

    init(_ direction: Direction, rule: PaneRule, sideFirst: Bool, state: PaneSideState = .shown, label: String,
         generation: Int = 0, @ViewBuilder main: () -> Main, @ViewBuilder side: () -> Side) {
        self.direction = direction
        self.rule = rule
        self.sideFirst = sideFirst
        self.state = state
        self.label = label
        self.generation = generation
        self.main = main()
        self.side = side()
    }

    private var upright: Bool { direction == .sideBySide }

    var body: some View {
        GeometryReader { box in
            let total = upright ? box.size.width : box.size.height
            // `changes` and `generation` are read so that a new remembered size is shown.
            let size = changes >= 0 && generation >= 0 ? PaneLayout.shown(rule, total: total, in: store) : 0
            let stack = upright ? AnyLayout(HStackLayout(spacing: 0)) : AnyLayout(VStackLayout(spacing: 0))
            // Each of the three places is filled on its own, so that hiding one pane never rebuilds the others.
            stack {
                if sideFirst { sidePane(size) } else { mainPane(total, size) }
                line(total, size)
                if sideFirst { mainPane(total, size) } else { sidePane(size) }
            }
            .frame(width: box.size.width, height: box.size.height, alignment: .topLeading)
        }
    }

    @ViewBuilder private func sidePane(_ size: CGFloat) -> some View {
        switch state {
        case .shown:
            side.frame(width: upright ? size : nil, height: upright ? nil : size, alignment: .topLeading).clipped()
        case .collapsed:
            side.fixedSize(horizontal: upright, vertical: !upright)
        case .hidden:
            EmptyView()
        }
    }

    @ViewBuilder private func mainPane(_ total: CGFloat, _ size: CGFloat) -> some View {
        if state == .shown {
            let rest = PaneLayout.main(total: total, side: size)
            main.frame(width: upright ? rest : nil, height: upright ? nil : rest, alignment: .topLeading).clipped()
        } else {
            main.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    @ViewBuilder private func line(_ total: CGFloat, _ size: CGFloat) -> some View {
        switch state {
        case .shown:
            PaneDivider(upright: upright, label: label, size: size, sideFirst: sideFirst,
                        move: { wanted in
                            PaneLayout.remember(PaneLayout.side(total: total, wanted: wanted, sideMinimum: rule.sideMinimum,
                                                                mainMinimum: rule.mainMinimum), as: rule.name, in: store)
                            changes += 1
                        },
                        reset: { PaneLayout.forget(rule.name, in: store); changes += 1 })
        case .collapsed:
            Divider().padding(upright ? .horizontal : .vertical, (PaneLayout.divider - 1) / 2)
        case .hidden:
            EmptyView()
        }
    }
}
