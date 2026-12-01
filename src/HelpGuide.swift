// The in-app guide: docs/USER_GUIDE.md, copied into the app by the build and shown one topic at a time.
// Copyright © 2026 MWBM Partners. All rights reserved.

import SwiftUI

/// One "## " section of the guide. The guide uses only headings, paragraphs and "-" or "1." lists.
struct GuideTopic: Identifiable {
    let title: String
    let lines: [String]
    var id: String { title }

    static func load() -> [GuideTopic] {
        guard let url = Bundle.main.url(forResource: "USER_GUIDE", withExtension: "md"),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        var topics: [GuideTopic] = []
        var title: String?
        var lines: [String] = []
        for line in text.components(separatedBy: .newlines) {
            if line.hasPrefix("## ") {
                if let title { topics.append(GuideTopic(title: title, lines: lines)) }
                title = String(line.dropFirst(3))
                lines = []
            } else if title != nil, !line.isEmpty {
                lines.append(line)
            }
        }
        if let title { topics.append(GuideTopic(title: title, lines: lines)) }
        return topics
    }

    func matches(_ search: String) -> Bool {
        search.isEmpty || ([title] + lines).contains {
            $0.replacingOccurrences(of: "**", with: "").localizedCaseInsensitiveContains(search)
        }
    }
}

/// Which topic the guide window shows, so the main window can open it at the tab in view.
final class GuideSelection: ObservableObject {
    static let shared = GuideSelection()
    static let window = "guide"
    @Published var topic: String?
}

struct GuideView: View {
    @ObservedObject private var selection = GuideSelection.shared
    @State private var topics = GuideTopic.load()
    @State private var search = ""

    private var found: [GuideTopic] { topics.filter { $0.matches(search) } }
    private var shown: GuideTopic? { found.first { $0.title == selection.topic } ?? found.first }

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                TextField("Search the guide", text: $search)
                    .textFieldStyle(.roundedBorder)
                    .padding(8)
                List(found, selection: Binding(get: { shown?.title }, set: { selection.topic = $0 })) { topic in
                    Text(topic.title).tag(topic.title)
                }
            }
            .frame(minWidth: 180, idealWidth: 220, maxWidth: 300)
            ScrollView {
                if let topic = shown {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(topic.title).font(.title)
                        ForEach(Array(topic.lines.enumerated()), id: \.offset) { _, line in
                            row(line)
                        }
                    }
                    .textSelection(.enabled)
                    .frame(maxWidth: 640, alignment: .leading)
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    Text(topics.isEmpty ? "The guide is missing from this copy of the app."
                                        : "Nothing in the guide matches your search.")
                        .foregroundStyle(.secondary)
                        .padding(20)
                }
            }
            // A new topic starts at its top.
            .id(shown?.title)
            .frame(minWidth: 380, maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(minWidth: 580, minHeight: 420)
    }

    /// Bold and other marks inside one line.
    private func styled(_ text: String) -> Text {
        Text((try? AttributedString(markdown: text)) ?? AttributedString(text))
    }

    @ViewBuilder
    private func row(_ line: String) -> some View {
        if line.hasPrefix("### ") {
            Text(line.dropFirst(4)).font(.headline).padding(.top, 8)
        } else if line.hasPrefix("- ") {
            marked("•", String(line.dropFirst(2)))
        } else if let dot = line.range(of: #"^\d+\. "#, options: .regularExpression) {
            marked(line[dot].trimmingCharacters(in: .whitespaces), String(line[dot.upperBound...]))
        } else {
            styled(line).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func marked(_ mark: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(mark).monospacedDigit().frame(width: 20, alignment: .trailing)
            styled(text).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The Help menu entry.
struct GuideCommand: View {
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button("MeedyaMuxer Guide") { openWindow(id: GuideSelection.window) }
            .keyboardShortcut("?")
    }
}

/// The question-mark button in the main window, which opens the guide at the tab in view.
struct GuideButton: View {
    let topic: String
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Button {
            GuideSelection.shared.topic = topic
            openWindow(id: GuideSelection.window)
        } label: { Image(systemName: "questionmark.circle") }
        .buttonStyle(.borderless)
        .help("Guide to \(topic)")
        .accessibilityLabel("Guide to \(topic)")
    }
}
