// The grouped Properties view: a sidebar of sections and one scrolling page of groups of facts (D-190, D-193, #349).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The view takes a decoded PropertiesModel and the person's choices; it reads no file and starts no program. The window around
// it (choosing a file, the whole-file measurement boxes, saving) stays in MacRemuxHelperApp.swift. Values are drawn with
// Text(verbatim:), so a tag's text can never be read as Markdown or become a link.

// Main entry points in this file: PropertiesControls (the toolbar row), PropertiesBody (header, sections list, page and
// sources line), FactRow, DifferencePopover and ChapterTable. The model types they draw (PropertiesModel, PropSection,
// PropGroup, PropFact) live in PropertiesModel.swift; the raw MediaInfo and FFprobe text views live in PropertiesTextView.swift.
// AppKit is imported for NSFont (measuring label widths) and NSPasteboard (copying); SwiftUI draws everything else.
// See https://developer.apple.com/documentation/swiftui and https://developer.apple.com/documentation/appkit .
import AppKit
import SwiftUI

/// Adds the sizing rule for this view's divider to PaneLayout, the shared place where every split view keeps its rules,
/// so a test can check the numbers without opening a window.
extension PaneLayout {
    /// The sections list, beside the facts. The facts take every other point (D-139, D-180).
    /// - Note: sideMinimum and mainMinimum are in points; `standard` receives the whole length of both panes and returns the
    /// sidebar's default size, here 22 percent of the width kept between 200 and 300 points.
    static let propertiesSidebar = PaneRule(name: "properties.sidebar", sideMinimum: 180, mainMinimum: 420,
                                            standard: { max(200, min($0 * 0.22, 300)) })
}

/// What the page shows: the grouped view, or one tool's own report (kept one click away, D-190).
/// Which page the Properties tab shows. The raw value is the label on the segmented control and is also what is stored
/// in settings, so renaming a case would lose a person's saved choice.
enum PropertiesMode: String, CaseIterable {
    // Four cases, each with the words shown on the control as its raw value; CaseIterable lets the Picker list them in order.
    case grouped = "Grouped", mediaInfo = "MediaInfo", ffprobe = "FFprobe", measurements = "Measurements"
    // The settings key the choice is saved under (read by PropertiesSettings.mode).
    static let storageKey = "properties.view"
}

/// The choices that are remembered between launches.
/// Reads and writes the Properties choices that survive a restart. Each function takes a SettingsStore (a wrapper over
/// UserDefaults) so tests can pass a scratch one. A caseless enum is used as a plain namespace: it cannot be instantiated.
enum PropertiesSettings {
    // Key for the set of collapsed groups (a list of "section.group" strings).
    static let collapsedKey = "properties.collapsed"
    // Key for the Show Sources switch.
    static let sourcesKey = "properties.showSources"
    // Key for whether the sections list is hidden.
    static let sidebarHiddenKey = "properties.sidebarHidden"
    // Key for the "Show format badges on the Properties tab" switch in Settings; on unless switched off (D-335).
    static let badgesKey = "properties.showBadges"

    /// Whether the Properties tab draws its badges: yes unless the person switched them off.
    static func showBadges(in store: SettingsStore) -> Bool { store.object(forKey: badgesKey) as? Bool ?? true }
    /// Returns the saved detail level, or .standard when nothing is saved or the stored text is not a known level.
    /// - Parameter store: where the settings are kept.
    /// - Returns: the level to use; never fails.
    static func level(in store: SettingsStore) -> PropertiesLevel {
        // Read the stored value, keep it only if it is a String, turn it into a level with the failable raw-value initialiser
        // (flatMap drops a nil), and fall back to .standard with ??.
        (store.object(forKey: PropertiesLevel.storageKey) as? String).flatMap(PropertiesLevel.init(rawValue:)) ?? .standard
    }
    /// Returns the saved view (grouped or one tool's report), or .grouped when nothing valid is saved.
    /// - Parameter store: where the settings are kept.
    static func mode(in store: SettingsStore) -> PropertiesMode {
        // Same read-convert-fallback pattern as level(in:), with .grouped as the safe default.
        (store.object(forKey: PropertiesMode.storageKey) as? String).flatMap(PropertiesMode.init(rawValue:)) ?? .grouped
    }
    /// Returns the keys of the groups the person has collapsed.
    /// - Parameter store: where the settings are kept.
    /// - Returns: a set of "section.group" keys; empty when none are saved.
    static func collapsed(in store: SettingsStore) -> Set<String> {
        // Read the stored array (an empty one if absent or the wrong type) and make it a Set for fast membership tests.
        Set((store.object(forKey: collapsedKey) as? [String]) ?? [])
    }
    /// Saves the collapsed groups so they stay collapsed next time.
    /// - Parameters:
    ///   - collapsed: the keys to remember.
    ///   - store: where the settings are kept.
    static func remember(collapsed: Set<String>, in store: SettingsStore) {
        // Sort so the saved list is stable, keep at most 2000 keys so the settings file cannot grow without limit, and store them as an array.
        store.set(Array(collapsed.sorted().prefix(2000)), forKey: collapsedKey)
    }
}

/// Names of the in-app messages that connect the menu, the toolbar and the page. Using NotificationCenter lets a menu command
/// reach the view without the view having to be passed to it.
extension Notification.Name {
    /// Command-F in the grouped view puts the cursor in the search field.
    /// Command-F in the grouped view puts the cursor in the search field.
    // Prefixed with the app name so the name cannot clash with a system notification.
    static let propertiesFocusSearch = Notification.Name("MeedyaMuxer.propertiesFocusSearch")
    // Posted by the Expand All command; PropertiesBody clears its collapsed set when it hears it.
    static let propertiesExpandAll = Notification.Name("MeedyaMuxer.propertiesExpandAll")
    // Posted by the Collapse All command; PropertiesBody collapses every group when it hears it.
    static let propertiesCollapseAll = Notification.Name("MeedyaMuxer.propertiesCollapseAll")
}

/// What the layout check reads from the real view: the widths actually drawn, in points. A test compares them with the
/// sizes the layout rules promise (see the layout tests).
/// What the layout check reads from the real view.
/// Equatable lets SwiftUI and the test compare two measurements.
struct PropertiesMeasure: Equatable {
    var sidebar: CGFloat = 0
    // Width of the page of facts.
    var content: CGFloat = 0
    // Width of the label column.
    var labelColumn: CGFloat = 0
}

/// Carries the measured widths from the child views up to the view that reads them, using SwiftUI's preference mechanism.
/// See https://developer.apple.com/documentation/swiftui/preferencekey .
struct PropertiesMeasureKey: PreferenceKey {
    // The value used when no child has reported yet.
    static var defaultValue = PropertiesMeasure()
    /// Combines two reports by keeping the larger width of each field, because different children report different fields
    /// and the others are left at zero.
    static func reduce(value: inout PropertiesMeasure, nextValue: () -> PropertiesMeasure) {
        // Ask the closure for the next child's report once, so it is evaluated a single time.
        let next = nextValue()
        // Keep the widest sidebar width seen.
        value.sidebar = max(value.sidebar, next.sidebar)
        // Keep the widest content width seen.
        value.content = max(value.content, next.content)
        // Keep the widest label-column width seen.
        value.labelColumn = max(value.labelColumn, next.labelColumn)
    }
}

/// Sizes the view uses, kept apart so that a check can read them.
/// Sizes the view uses, kept apart so that a check can read them. A caseless enum used as a namespace.
enum PropertiesLayout {
    // Extra points added to the longest label so the text is not flush against the facts.
    static let labelPadding: CGFloat = 12
    // How many notices show before the "Show all" button appears.
    static let noticeLimit = 3

    /// The width of the label column: the longest label in the model, as drawn, within 120 to 280 points.
    /// - Parameters:
    ///   - model: the decoded file facts.
    ///   - level: the detail level, so only labels that are visible are measured.
    /// - Returns: the column width in points, clamped to 120 through 280.
    static func labelWidth(for model: PropertiesModel, level: PropertiesLevel) -> CGFloat {
        // Collects each distinct label once; a Set drops duplicates.
        var labels = Set<String>()
        // Only the sections visible at this level count, so the column does not grow for hidden facts.
        for section in model.visible(level: level) {
            // Add every fact label of every group (nested for-in loops on one line).
            for group in section.groups { for fact in group.facts { labels.insert(fact.label) } }
        }
        // Hand the labels to the measuring overload below.
        return labelWidth(of: labels)
    }

    /// Measures the longest of a set of labels in the system font and clamps the result. Separate from the model-reading
    /// overload so a test can pass plain strings.
    /// - Parameter labels: the label texts.
    /// - Returns: a width in points between 120 and 280.
    static func labelWidth(of labels: Set<String>) -> CGFloat {
        // The same font the labels are drawn in, so the measure matches the screen.
        let font = NSFont.systemFont(ofSize: NSFont.systemFontSize)
        // Map each label to its drawn width (NSString.size(withAttributes:)) and take the largest; .max() is nil for an empty set, so ?? 0.
        let widest = labels.map { ($0 as NSString).size(withAttributes: [.font: font]).width }.max() ?? 0
        // Round up, add padding, then clamp to 120...280 so a very short or very long label cannot break the layout.
        return min(max(ceil(widest) + labelPadding, 120), 280)
    }
}

/// Lines of views that wrap, for the summary line and the badges. A custom SwiftUI Layout: it puts views left to right and starts a new row
/// when the next one would pass the available width, like text wrapping.
/// See https://developer.apple.com/documentation/swiftui/layout .
/// Lines of views that wrap, for the badges.
struct FlowLayout: Layout {
    // Gap in points between neighbours, both across and down.
    var spacing: CGFloat = 6

    /// Reports the size the badges need. SwiftUI calls this while measuring; the width falls back to 600 when the parent
    /// proposes none.
    /// - Returns: the size of the wrapped block.
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        // Run the shared arrangement and keep only its size.
        arrange(proposal.width ?? 600, subviews).size
    }

    /// Puts each badge where arrange(_:_:) worked out. SwiftUI calls this once the final bounds are known.
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        // Walk the computed points with their index so each point matches its subview.
        let arranged = arrange(bounds.width, subviews)
        for (index, point) in arranged.points.enumerated() {
            // Offset by the bounds' top-left corner; each view gets the size worked out for it.
            subviews[index].place(at: CGPoint(x: bounds.minX + point.x, y: bounds.minY + point.y),
                                  proposal: ProposedViewSize(arranged.sizes[index]))
        }
    }

    /// Works out positions without placing anything, so sizeThatFits and placeSubviews agree. A view wider than the line
    /// (a long summary) is asked to wrap its own text; the views of one row are centred on each other.
    /// - Parameters:
    ///   - width: the line width to wrap at.
    ///   - subviews: the views to arrange.
    /// - Returns: the total size, and each view's top-left point and size.
    private func arrange(_ width: CGFloat, _ subviews: Subviews) -> (size: CGSize, points: [CGPoint], sizes: [CGSize]) {
        // Running state: positions and sizes so far, the cursor, the row's height and first view, and the widest row reached.
        var points: [CGPoint] = [], sizes: [CGSize] = [], x: CGFloat = 0, y: CGFloat = 0, row: CGFloat = 0, widest: CGFloat = 0
        var first = 0
        // Moves each view of the finished row down by half the height it has to spare.
        func centreRow() { for index in first..<points.count { points[index].y += (row - sizes[index].height) / 2 } }
        // Visit the views in order.
        for view in subviews {
            // The natural size; a view wider than the line wraps inside it (never narrower than 200 points).
            var size = view.sizeThatFits(.unspecified)
            if size.width > width { size = view.sizeThatFits(ProposedViewSize(width: max(width, 200), height: nil)) }
            // If something is already on this row and this view would overflow, drop to a new row.
            if x > 0, x + size.width > width { centreRow(); first = points.count; x = 0; y += row + spacing; row = 0 }
            // Record this view's top-left point and size.
            points.append(CGPoint(x: x, y: y))
            sizes.append(size)
            // Move the cursor right by the view's width plus the gap.
            x += size.width + spacing
            // The row is as tall as its tallest view.
            row = max(row, size.height)
            // Track the widest row, without the trailing gap.
            widest = max(widest, x - spacing)
        }
        centreRow()
        // Total height is the last y plus its row.
        return (CGSize(width: widest, height: y + row), points, sizes)
    }
}

// Section: the toolbar row above the page.
// MARK: The controls row

/// The toolbar row of the Properties tab: detail level, which view, then (on the right) search and the Show menu.
/// It owns no state; every choice is a @Binding, so the parent keeps it and can save it.
/// See https://developer.apple.com/documentation/swiftui/binding .
/// Level, view, search and show, in the toolbar row of the Properties tab.
struct PropertiesControls: View {
    // The detail level (Key facts, Standard or Everything); the parent view owns it and saves it, this row only edits it.
    @Binding var level: PropertiesLevel
    // Which page to show (Grouped, MediaInfo, FFprobe or Measurements); owned and saved by the parent.
    @Binding var mode: PropertiesMode
    // The text typed in the search box; the grouped page filters its facts by it.
    @Binding var search: String
    // Which facts to keep (all, only where sources differ, only notices), chosen from the Show menu.
    @Binding var show: PropertiesShow
    // Whether each fact also says which tool it came from (the Show Sources switch in the Show menu).
    @Binding var showSources: Bool
    // Whether the sections list is visible (the Sections List switch in the Show menu).
    @Binding var sidebarShown: Bool
    // How the raw text views treat a line longer than the window; the picker for it appears only outside the grouped view.
    @Binding var longLines: PropertiesLongLines
    // How many facts match the search so the box can say "3 matches"; nil when there is nothing to count.
    let matches: Int?
    // Lets the Command-F message move the keyboard cursor into the search box: @FocusState is a SwiftUI flag that is bound to a field with .focused.
    @FocusState private var searching: Bool

    /// The view's content, rebuilt by SwiftUI whenever a binding changes.
    var body: some View {
        // A wider gap between the controls, and a flexible space before the search box, so that Search and Show sit at the
        // right edge and the search box's focus outline never touches the tabs (D-232, #389).
        // Row of controls with a 16-point gap.
        HStack(spacing: 16) {
            // The detail-level control. A segmented Picker shows all choices at once; its title is hidden on screen below but still read by VoiceOver.
            Picker("Detail", selection: $level) {
                // One segment per level: ForEach over allCases means a new level in the enum appears here without further edits.
                ForEach(PropertiesLevel.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            // Draw the picker as a fixed-width segmented control, so the row does not shift when another segment is chosen.
            .pickerStyle(.segmented).labelsHidden().frame(width: 270)
            // Tooltip. Changing the level never reads the file again because the worker already sent every level of detail.
            .help("Key facts, Standard or Everything. Changing it never reads the file again.")
            // Spoken name for VoiceOver, because the visible title is hidden.
            .accessibilityLabel("Level of detail")
            // The page-choice control: grouped facts, or one tool's own report kept one click away (D-190).
            Picker("View", selection: $mode) {
                // One segment per mode, listed from the enum in its declared order.
                ForEach(PropertiesMode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            // Same segmented style as the level picker, wider because its four words are longer.
            .pickerStyle(.segmented).labelsHidden().frame(width: 330)
            // Tooltip explaining the control.
            .help("The grouped view, or the tool's own report")
            // Spoken name for VoiceOver.
            .accessibilityLabel("View")
            // Takes every spare point, which pushes what follows to the right-hand edge.
            Spacer(minLength: 16)
            // Outside the grouped view, show the control for long lines instead of search.
            if mode != .grouped { PropertiesLongLinesPicker(choice: $longLines) }
            // The search box and Show menu belong to the grouped view only.
            if mode == .grouped {
                // The search box. It edits the bound `search` text directly, so the page filters as the person types.
                TextField("Search", text: $search)
                    // Standard rounded-rectangle border for a macOS text field.
                    .textFieldStyle(.roundedBorder)
                    // Responsive: it shrinks to 120 points in a narrow window and grows to 320 in a wide one.
                    .frame(minWidth: 120, idealWidth: 240, maxWidth: 320)
                    // Room for the focus outline, which is drawn outside the field.
                    .padding(.horizontal, 3)
                    // Connects this field to the `searching` focus flag, so setting the flag puts the cursor here.
                    .focused($searching)
                    // Spoken name for VoiceOver.
                    .accessibilityLabel("Search the properties")
                    // When the Command-F message arrives, set the focus flag so the cursor goes into the field. The closure ignores the notification itself.
                    .onReceive(NotificationCenter.default.publisher(for: .propertiesFocusSearch)) { _ in searching = true }
                // Show the match count only when there is a search and a count; `if let matches` unwraps the optional.
                if let matches, !search.isEmpty {
                    // "1 match" or "N matches"; Text(verbatim:) draws the string exactly as given.
                    Text(verbatim: matches == 1 ? "1 match" : "\(matches) matches").foregroundStyle(.secondary)
                }
                // A pop-up menu holding the view options (what to show, sources, expand or collapse, sections list).
                Menu("Show") {
                    // Radio-style choice of which facts to keep; one entry per case of PropertiesShow.
                    Picker("Show", selection: $show) { ForEach(PropertiesShow.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    // A separator line.
                    Divider()
                    // On/off switch for naming each fact's source tool.
                    Toggle("Show Sources", isOn: $showSources)
                    // Tells the page to open every group. NotificationCenter is a broadcast so the menu need not hold a reference to the page.
                    Button("Expand All") { NotificationCenter.default.post(name: .propertiesExpandAll, object: nil) }
                    // Tells the page to close every group.
                    Button("Collapse All") { NotificationCenter.default.post(name: .propertiesCollapseAll, object: nil) }
                    // A separator line.
                    Divider()
                    // On/off switch that hides or shows the sections list beside the facts.
                    Toggle("Sections List", isOn: $sidebarShown)
                        // Control-Command-S toggles it from the keyboard.
                        .keyboardShortcut("s", modifiers: [.control, .command])
                }
                // Size the menu to its title instead of stretching, so Search and Show stay at the right-hand edge.
                .fixedSize()
                // Tooltip for the Show menu.
                .help("What to show, and how")
            }
        }
    }
}

// Section: the page.
// MARK: The body

/// The page under the toolbar: a header, the sections list beside the facts, and the sources line at the bottom.
/// It keeps its own display state (which groups are collapsed, which section to scroll to) and reads the rest from
/// its inputs; it reads no file.
/// The header, the sections list and the page of facts, and the sources line.
struct PropertiesBody: View {
    // The decoded properties of one file (sections, groups, facts, notices, summary).
    let model: PropertiesModel
    // Which detail level to draw (Key facts, Standard or Everything).
    let level: PropertiesLevel
    // The current search text; facts that do not match are left out.
    let search: String
    // Which facts to keep (all, differences only, notices only).
    let show: PropertiesShow
    // Whether each fact names the tool it came from.
    let showSources: Bool
    // Whether the sections list beside the page is visible.
    let sidebarShown: Bool
    /// What the worker or the measurement is saying now ("our checks 3 of 5").
    var progress: String = ""
    // Whether the header and the section headings draw their badges (the Settings switch).
    var showBadges: Bool = true

    // The pane store from the SwiftUI environment (the app's shared settings holder), used to save collapsed groups.
    @Environment(\.paneStore) private var store
    // Keys ("section.group") of groups the person has closed; @State keeps it across redraws.
    @State private var collapsed: Set<String> = []
    // True once the saved collapsed set has been read, so the read happens only on first appearance.
    @State private var loaded = false
    // A section id the sections list asked to scroll to; the page scrolls and then clears it.
    @State private var target: String?
    // Whether all notices are shown instead of only the first three.
    @State private var allNotices = false

    // The sections left after applying the level, the search text and the Show filter; recomputed on every redraw.
    private var sections: [PropSection] { model.visible(level: level, search: search, show: show) }
    // True when the search has text other than spaces; used to open every group while searching.
    private var searching: Bool { !search.trimmingCharacters(in: .whitespaces).isEmpty }

    /// The page layout.
    var body: some View {
        // Stack top to bottom with no gap, left aligned.
        VStack(alignment: .leading, spacing: 0) {
            // The header block (file name, summary, badges, notices) defined below.
            header
            // A thin separator line between the header and the page.
            Divider()
            // Measure the label column once and hand it to the page.
            let labelWidth = PropertiesLayout.labelWidth(for: model, level: level)
            // Two panes with a movable divider: sections list on the side, facts as the main pane; PaneSplit is the app's shared split view.
            PaneSplit(.sideBySide, rule: PaneLayout.propertiesSidebar, sideFirst: true,
                      // The side pane is hidden when the person has turned the list off; the label is the VoiceOver name of the divider.
                      state: sidebarShown ? .shown : .hidden, label: "Sections divider", main: {
                // The page of facts, with the measured label width.
                content(labelWidth: labelWidth)
                    // A GeometryReader in the background measures the page without changing its size.
                    .background(GeometryReader { box in
                        // Report the page width and label column up the tree through the preference key above.
                        Color.clear.preference(key: PropertiesMeasureKey.self,
                                               value: PropertiesMeasure(sidebar: 0, content: box.size.width, labelColumn: labelWidth))
                    })
            }, side: {
                // The sections list, measured the same way.
                sidebar.background(GeometryReader { box in
                    // Report only the sidebar width.
                    Color.clear.preference(key: PropertiesMeasureKey.self, value: PropertiesMeasure(sidebar: box.size.width))
                })
            })
            // A thin separator line between the page and the sources line.
            Divider()
            // The sources line, built by the model; progress text is added while a read or measurement is running.
            Text(verbatim: model.statusLine(progress: progress))
                // Small grey text that wraps instead of being cut off, and can be selected and copied.
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                // Space around the sources text so it does not touch the window edge.
                .padding(.horizontal, 12).padding(.vertical, 6)
                // Spoken form of the sources line, prefixed with the word Sources for VoiceOver.
                .accessibilityLabel("Sources: \(model.statusLine(progress: progress))")
        }
        // When the view first appears, load the saved collapsed groups, once.
        .onAppear {
            // Guard on loaded so later reappearances do not overwrite changes made in this session.
            if !loaded { collapsed = PropertiesSettings.collapsed(in: store); loaded = true }
        }
        // When Collapse All is requested...
        .onReceive(NotificationCenter.default.publisher(for: .propertiesCollapseAll)) { _ in
            // ...collapse every group of every section (the model's sections, not only the visible ones).
            collapsed = Set(model.sections.flatMap { section in section.groups.map { Self.key(section, $0) } })
            // Save the new collapsed set.
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        }
        // When Expand All is requested...
        .onReceive(NotificationCenter.default.publisher(for: .propertiesExpandAll)) { _ in
            // ...empty the collapsed set.
            collapsed = []
            // Save it.
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        }
    }

    /// The stable key for a group: its section kind and group id joined with a dot. Used to remember which groups are collapsed.
    static func key(_ section: PropSection, _ group: PropGroup) -> String { "\(section.kind).\(group.id)" }

    // Section: the header.
    // MARK: Header

    /// The file name, one summary line, the format badges and the notices.
    private var header: some View {
        // Stack with 8 points between items.
        VStack(alignment: .leading, spacing: 8) {
            // The file name, drawn literally.
            Text(verbatim: model.fileName)
                // Headline font and a single line; if the name is too long the middle is replaced by an ellipsis, so the start and the extension both stay visible.
                .font(.headline).lineLimit(1).truncationMode(.middle)
                // Tooltip shows the whole path if the model has one, else the name.
                .help(model.text("path") ?? model.fileName)
                // Marks the text as a heading for VoiceOver's heading navigation.
                .accessibilityAddTraits(.isHeader)
            // The summary line with the badges after it on the same row, wrapping below when there is no room (D-335).
            let badges = showBadges ? model.summary.badges : []
            if !model.summary.line.isEmpty || !badges.isEmpty {
                FlowLayout {
                    if !model.summary.line.isEmpty {
                        // Selectable text that wraps downwards rather than truncating.
                        Text(verbatim: model.summary.line).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                    // Each badge explains itself in its tooltip.
                    ForEach(badges) { FormatBadge(text: $0.text, explain: $0.explain) }
                }
            }
            // The notices block, defined below.
            notices
        }
        // Space around the whole header block.
        .padding(.horizontal, 12).padding(.vertical, 10)
        // Stretch to the full width and align left so the header lines up with the page below.
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The warning and information notices of the file. Only the first three show until the person asks for all.
    /// @ViewBuilder lets the body contain `if` and loops that produce views.
    @ViewBuilder private var notices: some View {
        // All notices from the model.
        let all = model.notices
        // Either every notice or only the first `noticeLimit`.
        let shown = allNotices ? all : Array(all.prefix(PropertiesLayout.noticeLimit))
        // Nothing is drawn when there are no notices.
        if !all.isEmpty {
            // Stack of notice rows, 4 points apart.
            VStack(alignment: .leading, spacing: 4) {
                // One row per notice (each notice has a stable id).
                ForEach(shown) { notice in
                    // Icon, word and text on one line, aligned on the first text baseline.
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        // The notice's SF Symbol icon (for example a warning triangle), grey so the word carries the meaning.
                        Image(systemName: notice.symbol).foregroundStyle(.secondary)
                        // The notice's severity word, such as Warning, in semibold; the colon separates it from the text.
                        Text(verbatim: notice.word + ":").font(.callout.weight(.semibold))
                        // The notice's explanation: selectable so it can be copied, and wrapping onto several lines rather than being cut off.
                        Text(verbatim: notice.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                    // Present the whole row to VoiceOver as one element rather than three.
                    .accessibilityElement(children: .ignore)
                    // Spoken as "word. text", for example "Warning. The file has no audio."
                    .accessibilityLabel("\(notice.word). \(notice.text)")
                }
                // Offer a toggle button only when more notices exist than the limit.
                if all.count > PropertiesLayout.noticeLimit {
                    // Switches between "Show fewer" and "Show all N" by toggling allNotices.
                    Button(allNotices ? "Show fewer" : "Show all \(all.count)") { allNotices.toggle() }
                        // Link style so the button looks like a text link, not a push button.
                        .buttonStyle(.link)
                }
            }
        }
    }

    // Section: the sections list.
    // MARK: Sidebar

    /// The list of sections; clicking one scrolls the page to it by setting `target`.
    private var sidebar: some View {
        // A List with the sidebar look.
        List {
            // One row per visible section.
            ForEach(sections) { section in
                // Clicking sets the target id that the page watches.
                Button { target = section.id } label: {
                    // Icon, title and a flexible gap on one row.
                    HStack(spacing: 6) {
                        // The section's symbol (an SF Symbol) in a fixed 18-point column so titles line up.
                        Image(systemName: section.symbol).frame(width: 18).foregroundStyle(.secondary)
                        // The section's title on at most two lines.
                        Text(verbatim: section.title).lineLimit(2)
                        // Fills the remaining width so the whole row is clickable.
                        Spacer(minLength: 0)
                    }
                }
                // Plain style so the button looks like a sidebar row instead of a push button.
                .buttonStyle(.plain)
                // Spoken name for VoiceOver.
                .accessibilityLabel(section.title)
                // Spoken hint for VoiceOver telling the person what activating the row does.
                .accessibilityHint("Goes to this section")
            }
        }
        // Sidebar look: translucent background and the system's row highlight.
        .listStyle(.sidebar)
        // Spoken name of the whole list.
        .accessibilityLabel("Sections")
    }

    // Section: the page of facts.
    // MARK: The page

    /// The scrolling page.
    /// - Parameter labelWidth: the width of the label column in points, so every group lines up.
    @ViewBuilder private func content(labelWidth: CGFloat) -> some View {
        // When search or filter leaves nothing, show a message instead of an empty page.
        if sections.isEmpty {
            // Centre the message.
            VStack(spacing: 8) {
                // Pick the message that explains why nothing shows: a search, no facts at this level, or the Show filter.
                Text(searching ? "Nothing matches this search." : show == .all ? "Nothing to show at this level." :
                        show == .notices ? "The notices are listed above." : "No details differ between sources.")
                    // Grey text.
                    .foregroundStyle(.secondary)
            }
            // Fill the whole page so the message is centred in it.
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        // Otherwise draw the sections.
        } else {
            // ScrollViewReader gives a proxy that can scroll to an id.
            ScrollViewReader { proxy in
                // The scrolling area.
                ScrollView {
                    // Lazy stack: sections are built only when scrolled near, which keeps big files quick.
                    LazyVStack(alignment: .leading, spacing: 20) {
                        // One view per section.
                        ForEach(sections) { section in
                            // Each section gets an id so scrollTo can find it.
                            sectionView(section, labelWidth: labelWidth).id(section.id)
                        }
                    }
                    // 14 points of space around the sections.
                    .padding(14)
                    // Fill the width and align left.
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                // When the sidebar sets a target section, scroll to it. The `id in` form is the macOS 13 style of onChange.
                .onChange(of: target) { id in
                    // Ignore when the target is cleared (nil); guard-let exits early then.
                    guard let id else { return }
                    // Scroll with animation so the chosen section ends at the top of the view.
                    withAnimation { proxy.scrollTo(id, anchor: .top) }
                    // Clear the target so clicking the same section a second time scrolls again.
                    target = nil
                }
            }
        }
    }

    /// One section: a title row, then its groups.
    /// - Parameters:
    ///   - section: the section to draw.
    ///   - labelWidth: the label column width in points.
    private func sectionView(_ section: PropSection, labelWidth: CGFloat) -> some View {
        // Stack with 8 points between items.
        VStack(alignment: .leading, spacing: 8) {
            // Title row; the badges wrap below the title when there is no room.
            FlowLayout(spacing: 8) {
                HStack(spacing: 8) {
                    // The section's symbol.
                    Image(systemName: section.symbol).foregroundStyle(.secondary)
                    // The section title, large and semibold, selectable so it can be copied.
                    Text(verbatim: section.title).font(.title3.weight(.semibold)).textSelection(.enabled)
                }
                // The section's badges.
                ForEach(showBadges ? section.badges : []) { FormatBadge(text: $0.text, explain: $0.explain) }
            }
            // Read the whole title row (symbol, title, badges) as one element.
            .accessibilityElement(children: .combine)
            // Marks it as a heading for VoiceOver.
            .accessibilityAddTraits(.isHeader)
            // Right-click menu.
            .contextMenu {
                // Copies the whole section as text, built by the model so the copy matches what is on screen.
                Button("Copy Section") { Self.copy(model.sectionText(section, level: level)) }
            }
            // One disclosure group per group.
            ForEach(section.groups) { group in
                // Draw the group.
                groupView(section, group, labelWidth: labelWidth)
            }
        }
    }

    /// One group of facts as a disclosure group the person can open or close. The open or closed state is saved.
    /// - Parameters:
    ///   - section: the section it belongs to (for its key).
    ///   - group: the group to draw.
    ///   - labelWidth: the label column width in points.
    private func groupView(_ section: PropSection, _ group: PropGroup, labelWidth: CGFloat) -> some View {
        // Key used to remember whether this group is collapsed.
        let key = Self.key(section, group)
        // A two-way binding that reads "open" as: searching, or not in the collapsed set. During a search every group is open so matches are visible.
        let open = Binding<Bool>(get: { searching || !collapsed.contains(key) }, set: { isOpen in
            // On a change, add or remove the key from the collapsed set.
            if isOpen { collapsed.remove(key) } else { collapsed.insert(key) }
            // Save the set.
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        })
        // The group, open or closed by the binding.
        return DisclosureGroup(isExpanded: open) {
            // Facts one under another, 5 points apart.
            VStack(alignment: .leading, spacing: 5) {
                // One row per fact.
                ForEach(group.facts) { fact in
                    // Draw it with its label width and display switches.
                    FactRow(fact: fact, labelWidth: labelWidth, level: level, showSources: showSources)
                }
                // Chapters (if the group has rows) show as a table.
                if let rows = group.rows, !rows.isEmpty { ChapterTable(group: group, rows: rows) }
            }
            // A little space under the group header.
            .padding(.top, 4)
            // Fill the width and align left.
            .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            // The group title as a headline.
            Text(verbatim: group.title).font(.headline)
                // Marks the title as a heading for VoiceOver.
                .accessibilityAddTraits(.isHeader)
        }
        // Right-click menu.
        .contextMenu {
            // Copy only this group.
            Button("Copy Group") {
                // Copy just this group: it is wrapped in a section of one group, so the same text builder can be used.
                Self.copy(model.sectionText(PropSection(id: section.id, kind: section.kind, title: section.title, groups: [group]),
                                           level: level))
            }
            // Expand every group.
            Button("Expand All") { NotificationCenter.default.post(name: .propertiesExpandAll, object: nil) }
            // Collapse every group.
            Button("Collapse All") { NotificationCenter.default.post(name: .propertiesCollapseAll, object: nil) }
        }
    }

    /// Puts text on the system clipboard, replacing what was there.
    /// - Parameter text: the text to copy.
    static func copy(_ text: String) {
        // Empty the clipboard first; macOS requires clearContents before writing new items.
        NSPasteboard.general.clearContents()
        // Write the text to the clipboard as plain string data.
        NSPasteboard.general.setString(text, forType: .string)
    }
}

// Section: one fact.
// MARK: One fact

/// One fact: its label on the left, its value on the right, and (optionally) its exact figure, its source and a
/// "differs" button when sources disagree.
struct FactRow: View {
    // The fact to show.
    let fact: PropFact
    // Label column width.
    let labelWidth: CGFloat
    // Detail level.
    let level: PropertiesLevel
    // Whether to name the source.
    let showSources: Bool
    // Whether the "differs" popover is open; @State keeps it across redraws.
    @State private var comparing = false

    /// One plain sentence explaining the Web-optimised row (the index at the start or the end of the file, read-only), or nil for
    /// every other row. It follows the value the worker reported, so the words stay true.
    private var explanation: String? {
        // Only the Web-optimised row has one.
        guard fact.id == "file.streamable" else { return nil }
        // What each answer means, in the words of the engine's WEB_OPTIMISED_WORDS.
        if fact.value.hasPrefix("Yes") {
            return "The index (the part that says where every picture and sound is) is at the start of the file, so a player can begin playing while the rest is still downloading. Also called fast start or stream friendly."
        }
        // The index is at the end.
        if fact.value.hasPrefix("No (") {
            return "The index is at the end of the file, so a player over a network can start only after the whole file has arrived. It plays normally from a disk. This check changes nothing."
        }
        // A fragmented MP4 plays a piece at a time by design.
        if fact.value.hasPrefix("Not applicable (a fragmented") {
            return "A fragmented MP4 is stored as many small pieces, each with its own index, so it plays progressively by design and the index position does not matter."
        }
        // Another container, such as Matroska, which has its own seek index.
        if fact.value.hasPrefix("Not applicable") {
            return "Matroska (MKV) files have their own seek index and are not laid out like an MP4, so the question does not apply."
        }
        // Could not be read or judged.
        return "The file's layout could not be worked out, so nothing is said about streaming. This check only reads the file; it changes nothing."
    }

    /// Content of the row.
    var body: some View {
        // Label and value side by side, aligned on the first line's baseline.
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            // The label, drawn literally.
            Text(verbatim: fact.label)
                // Grey, single-line label; a long label is cut rather than wrapped so rows stay one line high.
                .foregroundStyle(.secondary).lineLimit(1)
                // Fixed width, right aligned, so every label ends at the same edge and the values line up.
                .frame(width: labelWidth, alignment: .trailing)
            // The value column.
            VStack(alignment: .leading, spacing: 2) {
                // The value, drawn literally (so a tag's text can never be taken as Markdown).
                Text(verbatim: fact.value)
                    // Selectable so it can be copied, and wraps downward when long instead of being cut.
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                // At the Everything level, also show the exact figure if there is one.
                if level == .everything, let exact = fact.exact {
                    // The exact figure (for example full-precision bytes), small, grey and selectable.
                    Text(verbatim: exact).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                }
                // When the person wants sources, name them.
                if showSources, !fact.sources.isEmpty {
                    // "from MediaInfo, FFprobe" style text naming the sources that reported this fact.
                    Text(verbatim: "from " + fact.sourceNames).font(.caption).foregroundStyle(.secondary)
                }
            }
            // If sources disagree, show a button.
            if let differs = fact.differs {
                // Opens the popover.
                Button { comparing = true } label: {
                    // Arrows icon plus the word "differs", as one button label.
                    HStack(spacing: 3) { Image(systemName: "arrow.left.arrow.right"); Text("differs").font(.caption) }
                }
                // Borderless style so the button does not look like a heavy push button inside a row.
                .buttonStyle(.borderless)
                // Tooltip explaining what the button does.
                .help("The sources disagree. Click to see each one's value.")
                // Show the comparison popover (each source's value) when comparing is true.
                .popover(isPresented: $comparing) { DifferencePopover(fact: fact, differs: differs) }
            }
        }
        // Fill the width and align left.
        .frame(maxWidth: .infinity, alignment: .leading)
        // Hover help and VoiceOver hint only for a row that has an explanation (the Web-optimised row); nothing is attached to the others.
        .modifier(ExplanationHelp(text: explanation))
        // Present the row to VoiceOver as one element instead of its separate texts.
        .accessibilityElement(children: .ignore)
        // Spoken text for the row, built by the model.
        .accessibilityLabel(fact.spoken)
        // VoiceOver action that opens the comparison; it does nothing when the sources agree.
        .accessibilityAction(named: "Show every source's value") { if fact.differs != nil { comparing = true } }
        // Right-click menu.
        .contextMenu {
            // Copy the value.
            Button("Copy Value") { PropertiesBody.copy(fact.value) }
            // Copy "label: value"; the menu title shows only the first 60 characters of the value, the copied text has all of it.
            Button("Copy “\(fact.label): \(fact.value.prefix(60))”") { PropertiesBody.copy("\(fact.label): \(fact.value)") }
            // Only when sources differ.
            if let differs = fact.differs {
                // Copy every source's value.
                Button("Copy Every Source’s Value") {
                    // One line per source: the source's friendly name (or its raw id if it has none), a colon and its value.
                    PropertiesBody.copy(differs.values.map { "\(PropertiesModel.sourceNames[$0.source] ?? $0.source): \($0.value)" }
                        // Join the lines with newline characters.
                        .joined(separator: "\n"))
                }
            }
        }
    }
}

/// The comparison shown when a fact's sources disagree: the label, each source's value (with "(shown)" marking the one
/// the view chose), then a note and the rule used to choose. Opened from FactRow's "differs" button.
struct DifferencePopover: View {
    // The fact being explained.
    let fact: PropFact
    // The details of the disagreement: each source's value, a note and the rule used to choose.
    let differs: PropDiffers

    /// Content of the popover.
    var body: some View {
        // Stack with 8 points between items.
        VStack(alignment: .leading, spacing: 8) {
            // Fact label as heading.
            Text(verbatim: fact.label).font(.headline)
            // One row per source; the loop offset is used as the id because two sources can report the same value.
            ForEach(Array(differs.values.enumerated()), id: \.offset) { _, entry in
                // Source and value on one line.
                HStack(alignment: .firstTextBaseline) {
                    // The source's friendly name, capitalised, then a colon.
                    Text(verbatim: (PropertiesModel.sourceNames[entry.source] ?? entry.source).capitalized + ":")
                        // Grey, so the value stands out from its name.
                        .foregroundStyle(.secondary)
                    // The value, selectable.
                    Text(verbatim: entry.value).textSelection(.enabled)
                    // Mark the value the view chose to show.
                    if entry.source == fact.chosen { Text("(shown)").font(.caption).foregroundStyle(.secondary) }
                }
            }
            // A thin separator before the explanation.
            Divider()
            // An explanatory note about why the sources differ, only when there is one.
            if !differs.note.isEmpty { Text(verbatim: differs.note).fixedSize(horizontal: false, vertical: true) }
            // The rule that decided which value is shown, small and grey.
            Text(verbatim: differs.rule).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        // Space around the popover content.
        .padding(14)
        // Fixed 380-point width: macOS popovers cannot be resized, so the popover sizes itself to its text (see test_resizable_sheets).
        .frame(width: 380, alignment: .leading)
    }
}

/// A chapter list: optional note, column headings, then one row per chapter (time, name, and a third column).
/// Shows only the rows the model sent; "and N more" appears when the model cut the list.
/// A chapter list.
/// The group whose note, column headings and "more" count this table shows.
struct ChapterTable: View {
    // The chapter rows; each row is an array of strings for column 0 (time), 1 (name) and 2 (a second time or number).
    let group: PropGroup
    let rows: [[String]]

    /// Content of the table.
    var body: some View {
        // Stack with 2 points between lines.
        VStack(alignment: .leading, spacing: 2) {
            // A note above the table, if there is one.
            if let note = group.note, !note.isEmpty { Text(verbatim: note).font(.caption).foregroundStyle(.secondary) }
            // Column headings, if given.
            if let columns = group.columns {
                // Heading row.
                HStack(spacing: 14) {
                    // First heading: fixed 100 points, matching the time column below.
                    Text(verbatim: columns[0]).frame(width: 100, alignment: .leading)
                    // Second heading (empty text if the group has fewer columns) takes all the spare width, matching the name column.
                    Text(verbatim: columns.count > 1 ? columns[1] : "").frame(maxWidth: .infinity, alignment: .leading)
                    // Third heading (empty if absent): fixed 100 points, matching the third column.
                    Text(verbatim: columns.count > 2 ? columns[2] : "").frame(width: 100, alignment: .leading)
                }
                // Small, bold, grey headings, so they read as labels and not as data.
                .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            // Lazy stack: only the rows scrolled near are built, so very long chapter lists stay quick.
            LazyVStack(alignment: .leading, spacing: 1) {
                // One row per entry; the loop offset is the id because two rows can hold identical text.
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    // Cells side by side.
                    HStack(spacing: 14) {
                        // First cell: the time, in equal-width digits so the times line up in a column.
                        Text(verbatim: row.first ?? "").monospacedDigit().frame(width: 100, alignment: .leading)
                        // Second cell: the chapter name, taking the spare width, selectable for copying.
                        Text(verbatim: row.count > 1 ? row[1] : "").frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
                        // Third cell: a time or number, in equal-width digits.
                        Text(verbatim: row.count > 2 ? row[2] : "").monospacedDigit().frame(width: 100, alignment: .leading)
                    }
                    // Present each row to VoiceOver as one element.
                    .accessibilityElement(children: .ignore)
                    // Spoken as the cells joined with commas, for example "0:00:00, Opening, 0:05:00".
                    .accessibilityLabel(row.joined(separator: ", "))
                }
            }
            // If the model cut the list, tell how many are not shown.
            if let more = group.more, more > 0 {
                // Tell the person how many rows are not shown; the raw views hold them all.
                Text("… and \(more) more. The raw views hold them all.").foregroundStyle(.secondary)
            }
        }
    }
}


/// Adds a tooltip and a VoiceOver hint only when there is text, so rows without an explanation carry neither.
private struct ExplanationHelp: ViewModifier {
    /// The explanation, or nil.
    let text: String?

    /// The row with the help attached when there is some.
    @ViewBuilder func body(content: Content) -> some View {
        // Only a non-empty explanation is attached.
        if let text, !text.isEmpty {
            // Hover help, plus the same words as the VoiceOver hint.
            content.help(text).accessibilityHint(text)
        } else {
            // Nothing attached.
            content
        }
    }
}
