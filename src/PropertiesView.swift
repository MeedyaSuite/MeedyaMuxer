// The grouped Properties view: a sidebar of sections and one scrolling page of groups of facts (D-190, D-193, #349).
// Copyright © 2026 MWBM Partners. All rights reserved.

// The view takes a decoded PropertiesModel and the person's choices; it reads no file and starts no program. The window around
// it (choosing a file, the whole-file measurement boxes, saving) stays in MacRemuxHelperApp.swift. Values are drawn with
// Text(verbatim:), so a tag's text can never be read as Markdown or become a link.

import AppKit
import SwiftUI

extension PaneLayout {
    /// The sections list, beside the facts. The facts take every other point (D-139, D-180).
    static let propertiesSidebar = PaneRule(name: "properties.sidebar", sideMinimum: 180, mainMinimum: 420,
                                            standard: { max(200, min($0 * 0.22, 300)) })
}

/// What the page shows: the grouped view, or one tool's own report (kept one click away, D-190).
enum PropertiesMode: String, CaseIterable {
    case grouped = "Grouped", mediaInfo = "MediaInfo", ffprobe = "FFprobe", measurements = "Measurements"
    static let storageKey = "properties.view"
}

/// The choices that are remembered between launches.
enum PropertiesSettings {
    static let collapsedKey = "properties.collapsed"
    static let sourcesKey = "properties.showSources"
    static let sidebarHiddenKey = "properties.sidebarHidden"

    static func level(in store: SettingsStore) -> PropertiesLevel {
        (store.object(forKey: PropertiesLevel.storageKey) as? String).flatMap(PropertiesLevel.init(rawValue:)) ?? .standard
    }
    static func mode(in store: SettingsStore) -> PropertiesMode {
        (store.object(forKey: PropertiesMode.storageKey) as? String).flatMap(PropertiesMode.init(rawValue:)) ?? .grouped
    }
    static func collapsed(in store: SettingsStore) -> Set<String> {
        Set((store.object(forKey: collapsedKey) as? [String]) ?? [])
    }
    static func remember(collapsed: Set<String>, in store: SettingsStore) {
        store.set(Array(collapsed.sorted().prefix(2000)), forKey: collapsedKey)
    }
}

extension Notification.Name {
    /// Command-F in the grouped view puts the cursor in the search field.
    static let propertiesFocusSearch = Notification.Name("MeedyaMuxer.propertiesFocusSearch")
    static let propertiesExpandAll = Notification.Name("MeedyaMuxer.propertiesExpandAll")
    static let propertiesCollapseAll = Notification.Name("MeedyaMuxer.propertiesCollapseAll")
}

/// What the layout check reads from the real view.
struct PropertiesMeasure: Equatable {
    var sidebar: CGFloat = 0
    var content: CGFloat = 0
    var labelColumn: CGFloat = 0
}

struct PropertiesMeasureKey: PreferenceKey {
    static var defaultValue = PropertiesMeasure()
    static func reduce(value: inout PropertiesMeasure, nextValue: () -> PropertiesMeasure) {
        let next = nextValue()
        value.sidebar = max(value.sidebar, next.sidebar)
        value.content = max(value.content, next.content)
        value.labelColumn = max(value.labelColumn, next.labelColumn)
    }
}

/// Sizes the view uses, kept apart so that a check can read them.
enum PropertiesLayout {
    static let labelPadding: CGFloat = 12
    static let valueLimit = 2000   // the model's own cap on a value: nothing is hidden behind a button
    static let noticeLimit = 3

    /// The width of the label column: the longest label in the model, as drawn, within 120 to 280 points.
    static func labelWidth(for model: PropertiesModel, level: PropertiesLevel) -> CGFloat {
        var labels = Set<String>()
        for section in model.visible(level: level) {
            for group in section.groups { for fact in group.facts { labels.insert(fact.label) } }
        }
        return labelWidth(of: labels)
    }

    static func labelWidth(of labels: Set<String>) -> CGFloat {
        let font = NSFont.systemFont(ofSize: NSFont.systemFontSize)
        let widest = labels.map { ($0 as NSString).size(withAttributes: [.font: font]).width }.max() ?? 0
        return min(max(ceil(widest) + labelPadding, 120), 280)
    }
}

/// Lines of views that wrap, for the badges.
struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        arrange(proposal.width ?? 600, subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (index, point) in arrange(bounds.width, subviews).points.enumerated() {
            subviews[index].place(at: CGPoint(x: bounds.minX + point.x, y: bounds.minY + point.y), proposal: .unspecified)
        }
    }

    private func arrange(_ width: CGFloat, _ subviews: Subviews) -> (size: CGSize, points: [CGPoint]) {
        var points: [CGPoint] = [], x: CGFloat = 0, y: CGFloat = 0, row: CGFloat = 0, widest: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x > 0, x + size.width > width { x = 0; y += row + spacing; row = 0 }
            points.append(CGPoint(x: x, y: y))
            x += size.width + spacing
            row = max(row, size.height)
            widest = max(widest, x - spacing)
        }
        return (CGSize(width: widest, height: y + row), points)
    }
}

// MARK: The controls row

/// Level, view, search and show, in the toolbar row of the Properties tab.
struct PropertiesControls: View {
    @Binding var level: PropertiesLevel
    @Binding var mode: PropertiesMode
    @Binding var search: String
    @Binding var show: PropertiesShow
    @Binding var showSources: Bool
    @Binding var sidebarShown: Bool
    @Binding var longLines: PropertiesLongLines
    let matches: Int?
    @FocusState private var searching: Bool

    var body: some View {
        HStack(spacing: 10) {
            Picker("Detail", selection: $level) {
                ForEach(PropertiesLevel.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented).labelsHidden().frame(width: 270)
            .help("Key facts, Standard or Everything. Changing it never reads the file again.")
            .accessibilityLabel("Level of detail")
            Picker("View", selection: $mode) {
                ForEach(PropertiesMode.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented).labelsHidden().frame(width: 330)
            .help("The grouped view, or the tool's own report")
            .accessibilityLabel("View")
            if mode != .grouped { PropertiesLongLinesPicker(choice: $longLines) }
            if mode == .grouped {
                TextField("Search", text: $search)
                    .textFieldStyle(.roundedBorder)
                    .frame(minWidth: 120, maxWidth: 220)
                    .focused($searching)
                    .accessibilityLabel("Search the properties")
                    .onReceive(NotificationCenter.default.publisher(for: .propertiesFocusSearch)) { _ in searching = true }
                if let matches, !search.isEmpty {
                    Text(verbatim: matches == 1 ? "1 match" : "\(matches) matches").foregroundStyle(.secondary)
                }
                Menu("Show") {
                    Picker("Show", selection: $show) { ForEach(PropertiesShow.allCases, id: \.self) { Text($0.rawValue).tag($0) } }
                    Divider()
                    Toggle("Show Sources", isOn: $showSources)
                    Button("Expand All") { NotificationCenter.default.post(name: .propertiesExpandAll, object: nil) }
                    Button("Collapse All") { NotificationCenter.default.post(name: .propertiesCollapseAll, object: nil) }
                    Divider()
                    Toggle("Sections List", isOn: $sidebarShown)
                        .keyboardShortcut("s", modifiers: [.control, .command])
                }
                .fixedSize()
                .help("What to show, and how")
            }
        }
    }
}

// MARK: The body

/// The header, the sections list and the page of facts, and the sources line.
struct PropertiesBody: View {
    let model: PropertiesModel
    let level: PropertiesLevel
    let search: String
    let show: PropertiesShow
    let showSources: Bool
    let sidebarShown: Bool
    /// What the worker or the measurement is saying now ("our checks 3 of 5").
    var progress: String = ""

    @Environment(\.paneStore) private var store
    @State private var collapsed: Set<String> = []
    @State private var loaded = false
    @State private var target: String?
    @State private var allNotices = false

    private var sections: [PropSection] { model.visible(level: level, search: search, show: show) }
    private var searching: Bool { !search.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            let labelWidth = PropertiesLayout.labelWidth(for: model, level: level)
            PaneSplit(.sideBySide, rule: PaneLayout.propertiesSidebar, sideFirst: true,
                      state: sidebarShown ? .shown : .hidden, label: "Sections divider", main: {
                content(labelWidth: labelWidth)
                    .background(GeometryReader { box in
                        Color.clear.preference(key: PropertiesMeasureKey.self,
                                               value: PropertiesMeasure(sidebar: 0, content: box.size.width, labelColumn: labelWidth))
                    })
            }, side: {
                sidebar.background(GeometryReader { box in
                    Color.clear.preference(key: PropertiesMeasureKey.self, value: PropertiesMeasure(sidebar: box.size.width))
                })
            })
            Divider()
            Text(verbatim: model.statusLine(progress: progress))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                .padding(.horizontal, 12).padding(.vertical, 6)
                .accessibilityLabel("Sources: \(model.statusLine(progress: progress))")
        }
        .onAppear {
            if !loaded { collapsed = PropertiesSettings.collapsed(in: store); loaded = true }
        }
        .onReceive(NotificationCenter.default.publisher(for: .propertiesCollapseAll)) { _ in
            collapsed = Set(model.sections.flatMap { section in section.groups.map { Self.key(section, $0) } })
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        }
        .onReceive(NotificationCenter.default.publisher(for: .propertiesExpandAll)) { _ in
            collapsed = []
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        }
    }

    static func key(_ section: PropSection, _ group: PropGroup) -> String { "\(section.kind).\(group.id)" }

    // MARK: Header

    private var header: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: model.fileName)
                .font(.headline).lineLimit(1).truncationMode(.middle)
                .help(model.text("path") ?? model.fileName)
                .accessibilityAddTraits(.isHeader)
            if !model.summary.line.isEmpty {
                Text(verbatim: model.summary.line).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            }
            if !model.summary.badges.isEmpty {
                FlowLayout { ForEach(model.summary.badges) { FormatBadge(text: $0.text, explain: $0.explain) } }
            }
            notices
        }
        .padding(.horizontal, 12).padding(.vertical, 10)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var notices: some View {
        let all = model.notices
        let shown = allNotices ? all : Array(all.prefix(PropertiesLayout.noticeLimit))
        if !all.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(shown) { notice in
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: notice.symbol).foregroundStyle(.secondary)
                        Text(verbatim: notice.word + ":").font(.callout.weight(.semibold))
                        Text(verbatim: notice.text).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel("\(notice.word). \(notice.text)")
                }
                if all.count > PropertiesLayout.noticeLimit {
                    Button(allNotices ? "Show fewer" : "Show all \(all.count)") { allNotices.toggle() }
                        .buttonStyle(.link)
                }
            }
        }
    }

    // MARK: Sidebar

    private var sidebar: some View {
        List {
            ForEach(sections) { section in
                Button { target = section.id } label: {
                    HStack(spacing: 6) {
                        Image(systemName: section.symbol).frame(width: 18).foregroundStyle(.secondary)
                        Text(verbatim: section.title).lineLimit(2)
                        Spacer(minLength: 0)
                    }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(section.title)
                .accessibilityHint("Goes to this section")
            }
        }
        .listStyle(.sidebar)
        .accessibilityLabel("Sections")
    }

    // MARK: The page

    @ViewBuilder private func content(labelWidth: CGFloat) -> some View {
        if sections.isEmpty {
            VStack(spacing: 8) {
                Text(searching ? "Nothing matches this search." : show == .all ? "Nothing to show at this level." :
                        show == .notices ? "The notices are listed above." : "No details differ between sources.")
                    .foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 20) {
                        ForEach(sections) { section in
                            sectionView(section, labelWidth: labelWidth).id(section.id)
                        }
                    }
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: target) { id in
                    guard let id else { return }
                    withAnimation { proxy.scrollTo(id, anchor: .top) }
                    target = nil
                }
            }
        }
    }

    private func sectionView(_ section: PropSection, labelWidth: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: section.symbol).foregroundStyle(.secondary)
                Text(verbatim: section.title).font(.title3.weight(.semibold)).textSelection(.enabled)
                ForEach(section.badges) { FormatBadge(text: $0.text, explain: $0.explain) }
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            .contextMenu {
                Button("Copy Section") { Self.copy(model.sectionText(section, level: level)) }
            }
            ForEach(section.groups) { group in
                groupView(section, group, labelWidth: labelWidth)
            }
        }
    }

    private func groupView(_ section: PropSection, _ group: PropGroup, labelWidth: CGFloat) -> some View {
        let key = Self.key(section, group)
        let open = Binding<Bool>(get: { searching || !collapsed.contains(key) }, set: { isOpen in
            if isOpen { collapsed.remove(key) } else { collapsed.insert(key) }
            PropertiesSettings.remember(collapsed: collapsed, in: store)
        })
        return DisclosureGroup(isExpanded: open) {
            VStack(alignment: .leading, spacing: 5) {
                ForEach(group.facts) { fact in
                    FactRow(fact: fact, labelWidth: labelWidth, level: level, showSources: showSources)
                }
                if let rows = group.rows, !rows.isEmpty { ChapterTable(group: group, rows: rows) }
            }
            .padding(.top, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            Text(verbatim: group.title).font(.headline)
                .accessibilityAddTraits(.isHeader)
        }
        .contextMenu {
            Button("Copy Group") {
                Self.copy(model.sectionText(PropSection(id: section.id, kind: section.kind, title: section.title, groups: [group]),
                                           level: level))
            }
            Button("Expand All") { NotificationCenter.default.post(name: .propertiesExpandAll, object: nil) }
            Button("Collapse All") { NotificationCenter.default.post(name: .propertiesCollapseAll, object: nil) }
        }
    }

    static func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }
}

// MARK: One fact

struct FactRow: View {
    let fact: PropFact
    let labelWidth: CGFloat
    let level: PropertiesLevel
    let showSources: Bool
    @State private var comparing = false
    @State private var everything = false

    private var long: Bool { fact.value.count > PropertiesLayout.valueLimit }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(verbatim: fact.label)
                .foregroundStyle(.secondary).lineLimit(1)
                .frame(width: labelWidth, alignment: .trailing)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: long ? String(fact.value.prefix(PropertiesLayout.valueLimit)) + "…" : fact.value)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                if long {
                    Button("Show all") { everything = true }.buttonStyle(.link)
                        .popover(isPresented: $everything) {
                            ScrollView { Text(verbatim: fact.value).textSelection(.enabled).padding(12).frame(width: 480, alignment: .leading) }
                                .frame(width: 500, height: 280)
                        }
                }
                if level == .everything, let exact = fact.exact {
                    Text(verbatim: exact).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                }
                if showSources, !fact.sources.isEmpty {
                    Text(verbatim: "from " + fact.sourceNames).font(.caption).foregroundStyle(.secondary)
                }
            }
            if let differs = fact.differs {
                Button { comparing = true } label: {
                    HStack(spacing: 3) { Image(systemName: "arrow.left.arrow.right"); Text("differs").font(.caption) }
                }
                .buttonStyle(.borderless)
                .help("The sources disagree. Click to see each one's value.")
                .popover(isPresented: $comparing) { DifferencePopover(fact: fact, differs: differs) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(fact.spoken)
        .accessibilityAction(named: "Show every source's value") { if fact.differs != nil { comparing = true } }
        .contextMenu {
            Button("Copy Value") { PropertiesBody.copy(fact.value) }
            Button("Copy “\(fact.label): \(fact.value.prefix(60))”") { PropertiesBody.copy("\(fact.label): \(fact.value)") }
            if let differs = fact.differs {
                Button("Copy Every Source’s Value") {
                    PropertiesBody.copy(differs.values.map { "\(PropertiesModel.sourceNames[$0.source] ?? $0.source): \($0.value)" }
                        .joined(separator: "\n"))
                }
            }
        }
    }
}

struct DifferencePopover: View {
    let fact: PropFact
    let differs: PropDiffers

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: fact.label).font(.headline)
            ForEach(Array(differs.values.enumerated()), id: \.offset) { _, entry in
                HStack(alignment: .firstTextBaseline) {
                    Text(verbatim: (PropertiesModel.sourceNames[entry.source] ?? entry.source).capitalized + ":")
                        .foregroundStyle(.secondary)
                    Text(verbatim: entry.value).textSelection(.enabled)
                    if entry.source == fact.chosen { Text("(shown)").font(.caption).foregroundStyle(.secondary) }
                }
            }
            Divider()
            if !differs.note.isEmpty { Text(verbatim: differs.note).fixedSize(horizontal: false, vertical: true) }
            Text(verbatim: differs.rule).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .frame(width: 380, alignment: .leading)
    }
}

/// A chapter list.
struct ChapterTable: View {
    let group: PropGroup
    let rows: [[String]]

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let note = group.note, !note.isEmpty { Text(verbatim: note).font(.caption).foregroundStyle(.secondary) }
            if let columns = group.columns {
                HStack(spacing: 14) {
                    Text(verbatim: columns[0]).frame(width: 100, alignment: .leading)
                    Text(verbatim: columns.count > 1 ? columns[1] : "").frame(maxWidth: .infinity, alignment: .leading)
                    Text(verbatim: columns.count > 2 ? columns[2] : "").frame(width: 100, alignment: .leading)
                }
                .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            }
            LazyVStack(alignment: .leading, spacing: 1) {
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    HStack(spacing: 14) {
                        Text(verbatim: row.first ?? "").monospacedDigit().frame(width: 100, alignment: .leading)
                        Text(verbatim: row.count > 1 ? row[1] : "").frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
                        Text(verbatim: row.count > 2 ? row[2] : "").monospacedDigit().frame(width: 100, alignment: .leading)
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(row.joined(separator: ", "))
                }
            }
            if let more = group.more, more > 0 {
                Text("… and \(more) more. The raw views hold them all.").foregroundStyle(.secondary)
            }
        }
    }
}
