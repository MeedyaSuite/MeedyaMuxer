// The Settings window: one fixed size, a sidebar that lists every section, and pages that scroll inside it (D-180).
// Copyright © 2026 MWBM Partners. All rights reserved.
// How it fits: MacRemuxHelperApp.swift builds the Settings scene from `SettingsShell`, gives it one `SettingsPage` per
// `SettingsSection`, and uses `SettingNote` under individual settings. The fixed sizes live in `SettingsLayout` so the window
// is the same whichever section is open (D-180). Views are SwiftUI (https://developer.apple.com/documentation/swiftui/view).

// AppKit gives access to the window's title bar and to the translucent sidebar material, which SwiftUI cannot reach directly.
import AppKit
// SwiftUI provides every view, layout container and property wrapper used here (https://developer.apple.com/documentation/swiftui).
import SwiftUI

/// The sizes of the Settings window. They never depend on the section shown, so switching section never resizes it.
enum SettingsLayout {
    /// The size the window opens at, and keeps for every section.
    // Opening width in points.
    static let width: CGFloat = 780
    // Opening height in points; the page scrolls if a section is taller than this.
    static let height: CGFloat = 560
    /// The smallest the window can be dragged to; the page then scrolls.
    // Smallest allowed width in points.
    static let minimumWidth: CGFloat = 680
    // Smallest allowed height in points.
    static let minimumHeight: CGFloat = 440
    /// The width of the sidebar list, in points.
    static let sidebarWidth: CGFloat = 200 // a fixed 200 points so section names never wrap
    /// The name the size is remembered under (the shared sheet sizing, D-136).
    // Key for the shared sheet-size memory; the window reopens at the size the user last dragged it to.
    static let autosaveName = "settings"
    /// The width a page has: the window less the sidebar and its divider.
    // The page width is the window width minus the sidebar and the 1-point divider.
    static var pageWidth: CGFloat { width - sidebarWidth - 1 }
    /// The width of the text box of a help popover.
    // Popover width in points (the text then wraps inside it).
    static let popoverWidth: CGFloat = 340
}

/// Every section of the Settings window, in the order of the sidebar. The titles are the names the guide uses.
// The cases are the sections in sidebar order; CaseIterable's `allCases` gives that order to the sidebar list.
// Identifiable lets SwiftUI's ForEach and List track each section by its `id`.
/// The sections of the Settings window in sidebar order; the raw text is also the saved name of the chosen section.
enum SettingsSection: String, CaseIterable, Identifiable {
    // The eleven sections in sidebar order.
    case general, remuxing, outputNames, joining, trackTitles, chapters, pictures, subtitles, audio, catalogs, credits

    var id: String { rawValue }  // The stable identity of each section: its name as text.

    /// The name shown in the sidebar and on the page, the same as in the User Guide.
    var title: String {
        // Choose the name by the section.
        switch self {
        // Names for each section follow.
        case .general: return "General"
        case .remuxing: return "Remuxing" // sidebar and page title for the Remuxing section
        case .outputNames: return "Output Names" // sidebar and page title for the Output Names section
        case .joining: return "Trimming and Joining" // sidebar and page title for the Trimming and Joining section
        case .trackTitles: return "Track Titles" // sidebar and page title for the Track Titles section
        case .chapters: return "Chapters" // sidebar and page title for the Chapters section
        case .pictures: return "Pictures" // sidebar and page title for the Pictures section
        case .subtitles: return "Subtitles" // sidebar and page title for the Subtitles section
        case .audio: return "Audio" // sidebar and page title for the Audio section
        case .catalogs: return "Catalogs" // sidebar and page title for the Catalogs section
        case .credits: return "Credits and Licences" // sidebar and page title for the Credits and Licences section
        }
    }

    /// The name of the SF Symbol (Apple's built-in icon set) drawn beside the section in the sidebar.
    var symbol: String {
        // Choose the icon by the section.
        switch self {
        // Icon names for each section follow.
        case .general: return "gearshape"
        case .remuxing: return "arrow.triangle.swap" // SF Symbol arrow.triangle.swap (two arrows swapping)
        case .outputNames: return "character.cursor.ibeam" // SF Symbol character.cursor.ibeam (a text cursor)
        case .joining: return "rectangle.stack" // SF Symbol rectangle.stack (stacked clips)
        case .trackTitles: return "tag" // SF Symbol tag (a label)
        case .chapters: return "list.bullet.indent" // SF Symbol list.bullet.indent (an indented list)
        case .pictures: return "photo" // SF Symbol photo (a picture)
        case .subtitles: return "captions.bubble" // SF Symbol captions.bubble (a caption bubble)
        case .audio: return "waveform" // SF Symbol waveform (a sound wave)
        case .catalogs: return "tv" // SF Symbol tv (a television)
        case .credits: return "info.circle" // SF Symbol info.circle (an information mark)
        }
    }
}

/// The translucent sidebar material (the same look as the Finder sidebar), drawn behind the whole sidebar column.
private struct SidebarMaterial: NSViewRepresentable {
    /// Creates the AppKit view that draws the material.
    func makeNSView(context: Context) -> NSVisualEffectView {
        // A visual effect view blurs and tints what is behind the window.
        let view = NSVisualEffectView()
        // The sidebar material is the one the system uses for sidebars.
        view.material = .sidebar
        // Blend with the window's own background, as a sidebar does.
        view.blendingMode = .behindWindow
        // Follow the window's active state, as a normal sidebar does.
        view.state = .followsWindowActiveState
        return view // hand the configured view to SwiftUI
    }

    /// Nothing changes after creation, so there is nothing to update.
    func updateNSView(_ view: NSVisualEffectView, context: Context) {}
}

/// Makes the title bar of the window this view is in see-through, so the sidebar and the page both reach the top edge and the
/// title bar is not a separate white strip. The traffic-light buttons stay; the window title is hidden because each page shows
/// its own title. It changes appearance only: the size, the resizing rules and the saved size are not touched (D-180, D-136).
private struct TransparentTitleBar: NSViewRepresentable {
    /// The invisible AppKit view that reaches the window.
    final class Reader: NSView {
        /// Called by AppKit when the view is added to or removed from a window; this is where the window is styled.
        override func viewDidMoveToWindow() {
            // Always call the superclass version.
            super.viewDidMoveToWindow()
            // Nothing to do when the view was removed from its window.
            guard let window else { return }
            // The height of the part below the title bar before the change, so the window can keep it.
            let before = window.contentLayoutRect.height
            // Let the content run up underneath the title bar.
            window.styleMask.insert(.fullSizeContentView)
            // The part below the title bar is now shorter by the title bar's height; give the window that height back so the
            // visible part keeps its size (the window grows downwards, its top edge stays where it is).
            let lost = before - window.contentLayoutRect.height
            // Only when the window already has a real size (a window not yet sized reports about 0) and it really lost height.
            if before > 1, lost > 0 {
                // Taller by what was lost, with the top edge kept in place.
                var frame = window.frame
                frame.size.height += lost
                frame.origin.y -= lost
                window.setFrame(frame, display: false)
            }
            // Make the title bar background see-through.
            window.titlebarAppearsTransparent = true
            // Hide the title text (the Window menu still lists the window by its title).
            window.titleVisibility = .hidden
            // Drop the hairline under the title bar, which would otherwise cut across the sidebar.
            window.titlebarSeparatorStyle = .none
            // The window has already laid its content out under the old style, so lay it out again on the next turn of the run loop.
            DispatchQueue.main.async { window.contentView?.needsLayout = true; window.layoutIfNeeded() }
        }
    }

    /// Creates the invisible view.
    func makeNSView(context: Context) -> Reader { Reader() }

    /// Nothing changes after creation, so there is nothing to update.
    func updateNSView(_ view: Reader, context: Context) {}
}

/// The whole Settings window: a sidebar of every section (no overflow menu) and the page of the chosen one. The frame is
/// the same for every section.
// Generic over the page content and the footer content, so each section's own view is built without type erasure.
/// The Settings window: a sidebar of every section and the page of the chosen one in a shared frame.
struct SettingsShell<Page: View, Footer: View>: View {
    // The chosen section, saved by name in UserDefaults so Settings reopens on the same section (https://developer.apple.com/documentation/swiftui/appstorage).
    @AppStorage("settingsSection") private var chosen = SettingsSection.general.rawValue
    // Builds the page for a section.
    let page: (SettingsSection) -> Page
    // A view shown at the bottom of the sidebar (for example a Done or Reset button).
    let footer: Footer

    /// Stores the page builder and builds the footer once. @ViewBuilder lets the caller write views directly in braces.
    ///
    /// - Parameters:
    ///   - page: builds the page view for a section; @escaping because it is stored and called later.
    ///   - footer: builds the sidebar footer once, now.
    init(@ViewBuilder page: @escaping (SettingsSection) -> Page, @ViewBuilder footer: () -> Footer) {
        // Store the page builder.
        self.page = page
        // Run the footer builder once and keep its view.
        self.footer = footer()
    }

    // The chosen section as an enum value; a damaged or unknown saved name falls back to General.
    private var section: SettingsSection { SettingsSection(rawValue: chosen) ?? .general }

    // The window's content.
    /// The window's content: the sidebar on the left, the chosen page on the right.
    var body: some View {
        // Sidebar on the left, page on the right, no gap between.
        HStack(spacing: 0) {
            // The sidebar: the list above and the footer below.
            VStack(spacing: 0) {
                // The section list; selecting a row writes that section's name to the saved choice (the Binding converts both ways).
                List(selection: Binding(get: { section }, set: { chosen = ($0 ?? .general).rawValue })) {
                    // One row per section.
                    ForEach(SettingsSection.allCases) { item in
                        // An icon and a title.
                        Label(item.title, systemImage: item.symbol)
                            // Never wrap a title onto two lines.
                            .lineLimit(1)
                            // The tag links the row to its section so selection works.
                            .tag(item)
                            // VoiceOver reads the title.
                            .accessibilityLabel(item.title)
                    }
                }
                // The sidebar look (translucent, with the system selection style).
                .listStyle(.sidebar)
                // Let the material behind the whole column show through the list instead of the list painting its own colour.
                .scrollContentBackground(.hidden)
                // The footer at the bottom, pushed to the trailing edge by the flexible Spacer.
                HStack { Spacer(minLength: 0); footer }.padding(8)
            }
            // Fixed sidebar width.
            .frame(width: SettingsLayout.sidebarWidth)
            // One translucent sidebar colour behind the whole column, including the footer, reaching up under the title bar.
            .background(SidebarMaterial().ignoresSafeArea())
            // A thin line between sidebar and page.
            Divider().ignoresSafeArea() // the line runs the full height, up through the title bar area
            // The page for the chosen section.
            page(section)
                // Give the page the section as its identity, so switching section replaces the page and a scroll position is not carried over.
                .id(section)
                // Fill the rest of the window, content aligned to the top left.
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        // A see-through title bar so the sidebar and the page both reach the top edge.
        .background(TransparentTitleBar())
        // The shared sheet sizing (D-136): a resizable window, never smaller than the minimum or larger than the screen,
        // opening at the remembered size, and never resized by what a section holds.
        .resizableSheet(minWidth: SettingsLayout.minimumWidth, minHeight: SettingsLayout.minimumHeight,
                        idealWidth: SettingsLayout.width, idealHeight: SettingsLayout.height,
                        autosaveName: SettingsLayout.autosaveName)
        // SwiftUI would otherwise let the window grow without limit; the screen is the limit.
        .frame(maxWidth: SheetSizing.largest(on: SheetSizing.screenSize()).width,
               maxHeight: SheetSizing.largest(on: SheetSizing.screenSize()).height)
    }
}

/// One page of the Settings window: its title, then grouped settings that scroll inside the window and wrap to its width.
///
/// The title and a Form below it. Inputs: `title` and a `content` closure holding the settings rows.
struct SettingsPage<Content: View>: View {
    // The page title.
    let title: String
    // The rows of the page, built by the caller.
    @ViewBuilder let content: () -> Content

    // The page's content.
    /// The page's content: a title and a grouped Form.
    var body: some View {
        // Title on top, the form below, all aligned left.
        VStack(alignment: .leading, spacing: 0) {
            // The page title as text.
            Text(title)
                // Large semibold heading.
                .font(.title2.weight(.semibold))
                // Tell VoiceOver this is a heading.
                .accessibilityAddTraits(.isHeader)
                // Margins left and right.
                .padding(.horizontal, 20)
                // Space above the title.
                .padding(.top, 16)
            // The settings rows, in a Form so macOS lays labels and controls out in the standard way.
            Form { content() }
                // Grouped style: each group is a rounded panel, as in System Settings.
                .formStyle(.grouped)
        }
        // Fill the window, aligned to the top left.
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

/// A short line under a setting. Where there is more to say, an information button opens the rest in a popover, so
/// nothing is lost and the page stays short.
///
/// Inputs: `summary` (the visible short line) and `detail` (optional longer text shown in the popover).
struct SettingNote: View {
    // The always-visible one-line explanation.
    let summary: String
    // The longer text; nil means no information button is shown.
    var detail: String?
    // Whether the popover is open (private to this view).
    @State private var showing = false

    // The note's content.
    /// The note's content: the short line and, when there is detail, an information button with a popover.
    var body: some View {
        // Summary and button on one row, aligned to the text baseline.
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            // The short explanation.
            Text(summary)
                // Smaller text than a setting's own label.
                .font(.callout)
                // Grey, so it reads as a hint.
                .foregroundStyle(.secondary)
                // Allow the text to wrap to as many lines as it needs instead of being cut off.
                .fixedSize(horizontal: false, vertical: true)
                // Use the available width, left aligned.
                .frame(maxWidth: .infinity, alignment: .leading)
            // Only when there is a longer text (optional binding).
            if let detail {
                // The information button flips `showing`; its label is the info icon.
                Button { showing.toggle() } label: { Image(systemName: "info.circle") }
                    // No border, so it looks like a small icon.
                    .buttonStyle(.borderless)
                    // Tooltip.
                    .help("More about this setting")
                    // VoiceOver says what the button is for and which note it belongs to.
                    .accessibilityLabel("More about this setting: \(summary)")
                    // Show the detail in a popover pointing at the button from its trailing side.
                    .popover(isPresented: $showing, arrowEdge: .trailing) {
                        // The popover content scrolls if the text is long.
                        ScrollView {
                            // The detail text.
                            Text(detail)
                                // Same smaller type.
                                .font(.callout)
                                // Wrap rather than truncate.
                                .fixedSize(horizontal: false, vertical: true)
                                // Left aligned.
                                .frame(maxWidth: .infinity, alignment: .leading)
                                // Breathing room inside the popover.
                                .padding(14)
                        }
                        // A fixed width for the popover.
                        .frame(width: SettingsLayout.popoverWidth)
                        // At most 320 points tall; taller text scrolls.
                        .frame(maxHeight: 320)
                    }
            }
        }
    }
}
