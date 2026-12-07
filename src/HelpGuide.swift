// The in-app guide: docs/USER_GUIDE.md, copied into the app by the build and shown one topic at a time.
// How it fits: the build copies docs/USER_GUIDE.md into the app bundle as a resource, so the guide the person reads
// is the same text as the repository's guide and cannot drift from it. This file parses that Markdown into topics
// (one per "## " heading), shows them in a searchable two-pane window (GuideView), adds the Help-menu command
// (GuideCommand) and the question-mark button that other windows place beside a tab (GuideButton). The shared
// GuideSelection object lets a button choose which topic the guide window opens at. Only headings, paragraphs and
// "-" or "1." lists are understood; other Markdown shows as plain text with bold and similar marks applied.
// Copyright © 2026 MWBM Partners. All rights reserved.

// SwiftUI: the framework for the window, lists and text (https://developer.apple.com/documentation/swiftui).
import SwiftUI

/// One "## " section of the guide. The guide uses only headings, paragraphs and "-" or "1." lists.
struct GuideTopic: Identifiable {
    // The heading text after "## ", shown in the topic list and as the page title.
    let title: String
    // The non-empty lines under the heading, in order (blank lines are dropped when loading).
    let lines: [String]
    // Identifiable needs a stable id; titles are unique in the guide, so the title serves.
    var id: String { title }

    /// Reads the guide resource and splits it into topics at each "## " heading.
    ///
    /// - Returns: The topics in file order; an empty array when the resource is missing or unreadable
    ///   (the view then shows "The guide is missing from this copy of the app."). Text before the first "## "
    ///   heading (the guide's title and introduction) is ignored.
    static func load() -> [GuideTopic] {
        // guard-let exits early with no topics when the bundled copy is absent or is not valid UTF-8.
        guard let url = Bundle.main.url(forResource: "USER_GUIDE", withExtension: "md"),
              // The second condition of the guard: the file must also be readable as UTF-8 text.
              let text = try? String(contentsOf: url, encoding: .utf8) else { return [] }
        // Finished topics so far.
        var topics: [GuideTopic] = []
        // Heading of the topic being collected; nil until the first "## " line is met.
        var title: String?
        // Body lines of the topic being collected.
        var lines: [String] = []
        // .newlines splits on any line ending (LF, CRLF), so the guide's line endings do not matter.
        for line in text.components(separatedBy: .newlines) {
            // A "## " line starts a new topic; "###" sub-headings do not match because the third character is "#".
            if line.hasPrefix("## ") {
                // Close the previous topic first (shorthand for "if let title = title").
                if let title { topics.append(GuideTopic(title: title, lines: lines)) }
                // Drop the three characters "## " to get the heading text.
                title = String(line.dropFirst(3))
                // Start an empty body for the new topic.
                lines = []
            // A non-empty line belongs to the current topic once a heading has been seen; lines before the first heading are skipped.
            } else if title != nil, !line.isEmpty {
                // Inside a topic: keep every non-empty line (sub-headings, bullets, paragraphs).
                lines.append(line)
            }
        }
        // The last topic has no following heading to close it, so add it here.
        if let title { topics.append(GuideTopic(title: title, lines: lines)) }
        // Return the finished list of topics.
        return topics
    }

    /// Whether this topic should stay in the list for the search box.
    ///
    /// - Parameter search: What the person typed; empty matches everything.
    /// - Returns: true when the title or any line contains the text, ignoring case and accents. The "**" bold
    ///   marks are removed first so a search for "Join files" still finds "**Join** files".
    func matches(_ search: String) -> Bool {
        // Short-circuits: an empty search is always a match; otherwise test the title plus every line.
        search.isEmpty || ([title] + lines).contains {
            // Drop the bold markers "**" and ignore case, so the search matches what the person reads.
            $0.replacingOccurrences(of: "**", with: "").localizedCaseInsensitiveContains(search)
        }
    }
}

/// Which topic the guide window shows, so the main window can open it at the tab in view.
final class GuideSelection: ObservableObject {
    // One shared instance, so the buttons and the guide window talk about the same selection.
    static let shared = GuideSelection()
    // The window id used by the App's WindowGroup and by openWindow(id:).
    static let window = "guide"
    // The title of the topic to show; @Published makes SwiftUI redraw GuideView when it changes. nil = first topic.
    @Published var topic: String?
}

/// The guide window's content.
///
/// Left pane: a search box and the list of matching topics. Right pane: the chosen topic, drawn line by line.
/// SwiftUI documentation: https://developer.apple.com/documentation/swiftui/view
struct GuideView: View {
    // Watches the shared selection so a GuideButton press changes the topic shown here.
    // See https://developer.apple.com/documentation/swiftui/observedobject
    @ObservedObject private var selection = GuideSelection.shared
    // All topics, read from the bundle once when the view is created (@State keeps them across redraws).
    @State private var topics = GuideTopic.load()
    // Current text in the search box.
    @State private var search = ""

    // The topics that pass the search; recomputed on each redraw (cheap: the guide is short).
    private var found: [GuideTopic] { topics.filter { $0.matches(search) } }
    // The topic to display: the selected one if it survived the search, otherwise the first match, otherwise nil.
    private var shown: GuideTopic? { found.first { $0.title == selection.topic } ?? found.first }

    /// The guide's layout: a search box and topic list on the left, the chosen topic on the right.
    var body: some View {
        // HSplitView: two side-by-side panes the person can resize
        // (https://developer.apple.com/documentation/swiftui/hsplitview).
        HSplitView {
            // Left pane stacked vertically with no gap between search box and list.
            VStack(spacing: 0) {
                // The search box; $search is a two-way binding to the @State text.
                TextField("Search the guide", text: $search)
                    .textFieldStyle(.roundedBorder) // bordered search box
                    .padding(8) // space around the box
                // The topic list. The custom Binding reads the shown topic's title and, when the person clicks a
                // row, stores the new title in the shared selection.
                List(found, selection: Binding(get: { shown?.title }, set: { selection.topic = $0 })) { topic in
                    // .tag gives each row the value that the selection binding compares against.
                    Text(topic.title).tag(topic.title)
                }
            }
            // Keeps the list a sensible width while still letting the person drag the divider.
            .frame(minWidth: 180, idealWidth: 220, maxWidth: 300)
            // Right pane scrolls because a topic can be longer than the window.
            ScrollView {
                // Show the chosen topic, or the explanatory message in the else branch below.
                if let topic = shown {
                    VStack(alignment: .leading, spacing: 8) { // a column holding the topic heading and its lines
                        // The topic's heading.
                        Text(topic.title).font(.title)
                        // enumerated() gives each line a numeric offset used as its id, because lines can repeat
                        // and so cannot serve as ids themselves.
                        ForEach(Array(topic.lines.enumerated()), id: \.offset) { _, line in
                            // Draw one line as a heading, bullet, numbered item or paragraph.
                            row(line)
                        }
                    }
                    // Lets the person select and copy text from the guide.
                    .textSelection(.enabled)
                    // Limits the line length (about 640 points) so paragraphs stay readable on wide windows.
                    .frame(maxWidth: 640, alignment: .leading)
                    .padding(20) // space around the topic text
                    // Re-expands to the pane width and left-aligns the capped column.
                    .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    // Two different empty states: no guide at all, or no topic matches the search.
                    Text(topics.isEmpty ? "The guide is missing from this copy of the app."
                                        : "Nothing in the guide matches your search.")
                        // Grey text marks it as a status message rather than guide content.
                        .foregroundStyle(.secondary)
                        .padding(20) // space around the message
                }
            }
            // A new topic starts at its top.
            // Giving the scroll view a new identity per topic makes SwiftUI rebuild it, which resets the scroll.
            .id(shown?.title)
            // The reading pane takes all remaining space.
            .frame(minWidth: 380, maxWidth: .infinity, maxHeight: .infinity)
        }
        // Smallest window size at which both panes remain usable.
        .frame(minWidth: 580, minHeight: 420)
    }

    /// Bold and other marks inside one line.
    ///
    /// - Parameter text: One line of guide Markdown (without any leading "- " or "1. ").
    /// - Returns: A Text with inline Markdown (bold, italic, code, links) applied. If the Markdown cannot be
    ///   parsed, the plain string is shown so that no text is ever lost.
    private func styled(_ text: String) -> Text {
        // try? turns a parse error into nil, and ?? then falls back to the unstyled text.
        Text((try? AttributedString(markdown: text)) ?? AttributedString(text))
    }

    /// Draws one guide line according to its leading marker.
    ///
    /// - Parameter line: A non-empty line from the topic.
    /// - Returns: A heading for "### ", a bullet for "- ", a numbered item for "1. " style lines, otherwise a paragraph.
    @ViewBuilder
    private func row(_ line: String) -> some View {
        // Sub-heading: drop the four characters "### " and show in headline style.
        if line.hasPrefix("### ") {
            // Draw the heading text without the "### " marker.
            Text(line.dropFirst(4)).font(.headline).padding(.top, 8)
        } else if line.hasPrefix("- ") { // a bullet line
            // Bullet item: the bullet character is the mark, the text after "- " is the body.
            marked("•", String(line.dropFirst(2)))
        // A numbered line such as "3. text" (digits, a point and a space).
        } else if let dot = line.range(of: #"^\d+\. "#, options: .regularExpression) {
            // Numbered item: the raw string #"..."# keeps the backslashes; the pattern is digits, a dot, a space
            // at the start of the line. The matched "12. " becomes the mark (trimmed) and the rest is the body.
            marked(line[dot].trimmingCharacters(in: .whitespaces), String(line[dot.upperBound...]))
        } else {
            // Paragraph: fixedSize with vertical false lets the text wrap to the width but grow in height
            // instead of being cut off.
            styled(line).fixedSize(horizontal: false, vertical: true)
        }
    }

    /// One list item: a fixed-width right-aligned mark followed by wrapping text, so wrapped lines line up.
    ///
    /// - Parameters:
    ///   - mark: The bullet or the number such as "3.".
    ///   - text: The item's text, which may contain inline Markdown.
    private func marked(_ mark: String, _ text: String) -> some View {
        // Align the mark with the first line of text, not the middle of a multi-line item.
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            // monospacedDigit keeps numbers the same width; the fixed 20-point column right-aligns "9." and "10.".
            Text(mark).monospacedDigit().frame(width: 20, alignment: .trailing)
            // The item text, wrapping within the remaining width.
            styled(text).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The Help menu entry.
///
/// Used inside the App's commands so the menu item "MeedyaMuxer Guide" (shortcut "?" with Command) opens the guide
/// window without choosing a topic, which keeps whatever topic was shown last.
struct GuideCommand: View {
    // The environment's window-opening action.
    @Environment(\.openWindow) private var openWindow

    /// The button's content: a borderless question-mark button that opens the guide window.
    var body: some View {
        // The button's action opens the window whose id matches the WindowGroup declared in the App.
        Button("MeedyaMuxer Guide") { openWindow(id: GuideSelection.window) }
            // Command-? is the macOS standard Help shortcut.
            .keyboardShortcut("?")
    }
}

/// The question-mark button in the main window, which opens the guide at the tab in view.
///
/// - Parameter topic: The guide topic title to open; it must equal a "## " heading in docs/USER_GUIDE.md, otherwise
///   the guide falls back to its first topic.
struct GuideButton: View {
    // The "## " heading to open at.
    let topic: String
    // Action that opens a window by id.
    @Environment(\.openWindow) private var openWindow

    /// The button's content: a button that opens the guide window at the stored topic.
    var body: some View {
        // One button; its action records the topic and opens the window, and its label is the icon.
        Button {
            // Record the wanted topic first so the window shows it on arrival (or switches if already open).
            GuideSelection.shared.topic = topic
            // Open (or bring forward) the guide window.
            openWindow(id: GuideSelection.window)
            // The label is the standard question-mark symbol from SF Symbols.
        } label: { Image(systemName: "questionmark.circle") }
        // No button chrome: it sits as a small icon beside a tab.
        .buttonStyle(.borderless)
        // Tooltip on hover.
        .help("Guide to \(topic)")
        // Spoken label for VoiceOver; an icon alone would be read as an unlabelled button.
        .accessibilityLabel("Guide to \(topic)")
    }
}
