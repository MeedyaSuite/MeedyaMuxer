// The Run Log at the bottom of the tabs: a foldable, resizable log with a bar of buttons, and the Run Log window (D-560, plan b110 step A3).
// Copyright © 2026 MWBM Partners. All rights reserved.

// Where it fits: there is ONE shared log (`Workflow.transcript`). Joining, Queue and Metadata show it at the bottom through `RunLogDock`,
// Properties shows only the folded bar, and Remuxing keeps its present column (D-185) but uses the same pane and bar. `Open in Window`
// opens the same text in its own window (`RunLogDockRules.windowID`). The sizes, the remembered folding and the bar's width rule are plain
// numbers and functions in `RunLogDockRules`, so tests/run_log_dock_check.swift runs them without a window. The views take plain text and
// closures, never the Workflow, so this file is built by the tests with PaneSplit.swift and SettingsStore.swift only.

import AppKit
import SwiftUI

/// The rules for the docked Run Log, kept apart from the views.
enum RunLogDockRules {
    /// The tabs that carry the dock. Remuxing has its own column (D-185).
    static let tabs = ["joining", "queue", "metadata", "properties"]
    /// The height of the bar (the folded dock is only this).
    static let barHeight: CGFloat = 28
    /// The height the open log has when nothing was dragged, and the least it may be dragged to.
    static let standardHeight: CGFloat = 130
    static let minimumHeight: CGFloat = 80
    /// The name the one remembered height is saved under (`paneSize.runLog.dock`); every tab shares it.
    static let paneName = "runLog.dock"
    /// The setting that puts the time at the start of each line; off unless chosen.
    static let timesKey = "runLog.showTimes"
    /// The id of the Run Log window.
    static let windowID = "runLog"
    /// The bar shows every button from this width; narrower, the rarer ones go into a "More" menu.
    static let fullBarWidth: CGFloat = 640

    /// The setting that remembers whether a tab's log is folded.
    static func foldedKey(_ tab: String) -> String { "runLog.folded.\(tab)" }

    /// Folded unless the person opened it. Properties starts folded because it needs its height (one click opens it).
    static func defaultFolded(_ tab: String) -> Bool { tab == "properties" }

    /// Whether a tab's log is folded now.
    static func folded(_ tab: String, in store: SettingsStore) -> Bool { store.object(forKey: foldedKey(tab)) as? Bool ?? defaultFolded(tab) }

    /// Remembers whether a tab's log is folded.
    static func setFolded(_ folded: Bool, tab: String, in store: SettingsStore) { store.set(folded, forKey: foldedKey(tab)) }

    /// The room the part above the log keeps at least. It scrolls when it is shorter than its content, so these are small.
    static func mainMinimum(_ tab: String) -> CGFloat { tab == "properties" ? 120 : 160 }

    /// The rule PaneSplit uses for the open log of a tab.
    static func rule(for tab: String) -> PaneRule {
        PaneRule(name: paneName, sideMinimum: minimumHeight, mainMinimum: mainMinimum(tab), standard: { _ in standardHeight })
    }

    /// How the room above the footer is shared.
    struct Sizes: Equatable {
        /// The height of the tab's own content.
        var content: CGFloat
        /// The height of the dock, divider included.
        var dock: CGFloat
    }

    /// The sizes for a tab.
    /// - Parameters:
    ///   - total: the height of the tab's whole area.
    ///   - tab: the tab's name.
    ///   - folded: whether its log is folded.
    ///   - remembered: the dragged height, nil when none.
    static func sizes(total: CGFloat, tab: String, folded: Bool, remembered: CGFloat?) -> Sizes {
        if folded {
            // The bar and the plain line above it.
            let dock = min(barHeight + PaneLayout.divider, max(total, 0))
            return Sizes(content: max(total - dock, 0), dock: dock)
        }
        let side = PaneLayout.side(total: total, wanted: remembered ?? standardHeight, sideMinimum: minimumHeight, mainMinimum: mainMinimum(tab))
        return Sizes(content: PaneLayout.main(total: total, side: side), dock: side + PaneLayout.divider)
    }

    /// How much of the bar to show.
    enum BarStyle: Equatable { case full, compact }

    /// The bar's style for a width.
    static func barStyle(width: CGFloat) -> BarStyle { width >= fullBarWidth ? .full : .compact }

    /// The last line with something in it, for the folded bar; empty when the log is empty or the last line is only a rule.
    static func lastLine(of text: String) -> String {
        let bytes = text.utf8
        var end = bytes.endIndex
        // Past any trailing line breaks.
        while end > bytes.startIndex, bytes[bytes.index(before: end)] == 10 || bytes[bytes.index(before: end)] == 13 { end = bytes.index(before: end) }
        var start = end
        while start > bytes.startIndex, bytes[bytes.index(before: start)] != 10 { start = bytes.index(before: start) }
        let line = String(Substring(bytes[start..<end])).trimmingCharacters(in: .whitespaces)
        // A line of only equals signs is the edge of a job banner.
        return line.allSatisfy({ $0 == "=" }) ? "" : line
    }

    /// The text with the clock time at the start of every non-empty line (the setting "show the time on every line").
    /// - Parameters:
    ///   - text: one or more lines.
    ///   - date: the time to write.
    ///   - timeZone: the zone the time is written in.
    static func timed(_ text: String, at date: Date, timeZone: TimeZone = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = timeZone
        formatter.dateFormat = "HH:mm:ss"
        let stamp = formatter.string(from: date) + "  "
        return text.split(separator: "\n", omittingEmptySubsequences: false).map { $0.isEmpty ? String($0) : stamp + $0 }.joined(separator: "\n")
    }
}

/// What the bar's buttons do. Closures, so the pane never needs the Workflow.
struct RunLogActions {
    /// Copy the whole log.
    var copy: () -> Void
    /// Copy the header and the newest job, with the home folder as "~".
    var copyForSupport: () -> Void
    /// Open the folder of saved log files.
    var openLogs: () -> Void
}

/// The log text and its bar: Copy, Copy for Support, Follow Output, Open in Window, Open Logs, and a fold button where the log can fold.
struct RunLogPane: View {
    /// The whole log text.
    let transcript: String
    /// Whether the text follows new lines.
    @Binding var follow: Bool
    /// The fold switch (true = folded); nil where the log cannot fold (Remuxing, the window).
    var fold: Binding<Bool>? = nil
    /// True in the Run Log window itself, which has no "Open in Window".
    var inWindow = false
    /// What the buttons do.
    let actions: RunLogActions

    @Environment(\.openWindow) private var openWindow

    private var isFolded: Bool { fold?.wrappedValue ?? false }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            GeometryReader { box in bar(RunLogDockRules.barStyle(width: box.size.width)) }
                .frame(height: RunLogDockRules.barHeight)
            if !isFolded {
                text.padding(.horizontal, 12).padding(.bottom, 8)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: isFolded ? RunLogDockRules.barHeight : .infinity, alignment: .topLeading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Run Log")
    }

    /// The bar.
    private func bar(_ style: RunLogDockRules.BarStyle) -> some View {
        HStack(spacing: 8) {
            if let fold {
                Button { fold.wrappedValue.toggle() } label: {
                    Image(systemName: fold.wrappedValue ? "chevron.right" : "chevron.down").frame(width: 14)
                }
                .buttonStyle(.plain)
                .help(fold.wrappedValue ? "Show the Run Log" : "Fold the Run Log away")
                .accessibilityLabel(fold.wrappedValue ? "Show the Run Log" : "Fold the Run Log away")
                .accessibilityHint("The log keeps filling while it is folded.")
            }
            Text("Run Log").font(.headline).lineLimit(1).fixedSize()
            if isFolded {
                // The newest line, so a folded log still says what is happening.
                Text(RunLogDockRules.lastLine(of: transcript)).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.tail)
                    .accessibilityLabel("Latest line: \(RunLogDockRules.lastLine(of: transcript))")
            }
            Spacer(minLength: 8)
            buttons(style).fixedSize()
        }
        .padding(.horizontal, 12)
        .frame(maxHeight: .infinity)
    }

    /// The buttons: all of them when there is room, otherwise the common ones and a menu.
    @ViewBuilder private func buttons(_ style: RunLogDockRules.BarStyle) -> some View {
        HStack(spacing: 8) {
            Button("Copy", action: actions.copy)
                .disabled(transcript.isEmpty)
                .help("Copy the whole Run Log")
            if style == .full {
                Button("Copy for Support", action: actions.copyForSupport)
                    .disabled(transcript.isEmpty)
                    .help("Copy the header and the newest job, with your home folder written as ~. File names stay, because they are often the cause.")
            }
            if !isFolded { Toggle("Follow Output", isOn: $follow).toggleStyle(.checkbox) }
            if style == .full {
                if !inWindow { Button("Open in Window") { openWindow(id: RunLogDockRules.windowID) }.help("Show the Run Log in its own window, for example on another screen.") }
                Button("Open Logs", action: actions.openLogs).help("Open the folder of saved log files.")
            } else {
                Menu("More") {
                    Button("Copy for Support", action: actions.copyForSupport).disabled(transcript.isEmpty)
                    if !inWindow { Button("Open in Window") { openWindow(id: RunLogDockRules.windowID) } }
                    Button("Open Logs", action: actions.openLogs)
                }
                .menuStyle(.borderlessButton)
                .help("Copy for Support, Open in Window and Open Logs")
            }
        }
    }

    /// The scrolling text, following new lines when Follow Output is on.
    private var text: some View {
        ScrollViewReader { reader in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text(transcript.isEmpty ? "Output will appear here when a job starts." : transcript)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Color.clear.frame(height: 1).id("log-end")
                }
            }
            .onChange(of: transcript) { _ in
                if follow { reader.scrollTo("log-end", anchor: .bottom) }
            }
            .onChange(of: follow) { enabled in
                if enabled { reader.scrollTo("log-end", anchor: .bottom) }
            }
            .accessibilityLabel("Run log output")
        }
    }
}

/// A tab's content with the Run Log docked under it: foldable, with a draggable height shared by every tab (D-560).
struct RunLogDock<Content: View>: View {
    /// The tab's name, one of `RunLogDockRules.tabs`.
    let tab: String
    /// The whole log text.
    let transcript: String
    /// Whether the text follows new lines.
    @Binding var follow: Bool
    /// Changes when something asks for this log to be looked at (a failure); the folding is then read again.
    let attention: Int
    /// What the buttons do.
    let actions: RunLogActions
    /// The tab's own content.
    let content: Content

    @Environment(\.paneStore) private var store
    @State private var folded: Bool

    init(tab: String, transcript: String, follow: Binding<Bool>, attention: Int, actions: RunLogActions, @ViewBuilder content: () -> Content) {
        self.tab = tab
        self.transcript = transcript
        self._follow = follow
        self.attention = attention
        self.actions = actions
        self.content = content()
        self._folded = State(initialValue: RunLogDockRules.folded(tab, in: UserDefaults.standard))
    }

    var body: some View {
        PaneSplit(.stacked, rule: RunLogDockRules.rule(for: tab), sideFirst: false, state: folded ? .collapsed : .shown,
                  label: "Run Log height", main: {
            content
        }, side: {
            RunLogPane(transcript: transcript, follow: $follow,
                       fold: Binding(get: { folded }, set: { folded = $0; RunLogDockRules.setFolded($0, tab: tab, in: store) }),
                       actions: actions)
        })
        // A failure in this tab's work opened the log (the setting was changed by the workflow): read it again.
        .onChange(of: attention) { _ in folded = RunLogDockRules.folded(tab, in: store) }
    }
}
