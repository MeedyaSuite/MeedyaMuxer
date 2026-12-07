// The Settings window: one fixed size, a sidebar that lists every section, and pages that scroll inside it (D-180).
// Copyright © 2026 MWBM Partners. All rights reserved.

import SwiftUI

/// The sizes of the Settings window. They never depend on the section shown, so switching section never resizes it.
enum SettingsLayout {
    /// The size the window opens at, and keeps for every section.
    static let width: CGFloat = 780
    static let height: CGFloat = 560
    /// The smallest the window can be dragged to; the page then scrolls.
    static let minimumWidth: CGFloat = 680
    static let minimumHeight: CGFloat = 440
    static let sidebarWidth: CGFloat = 200
    /// The name the size is remembered under (the shared sheet sizing, D-136).
    static let autosaveName = "settings"
    /// The width a page has: the window less the sidebar and its divider.
    static var pageWidth: CGFloat { width - sidebarWidth - 1 }
    /// The width of the text box of a help popover.
    static let popoverWidth: CGFloat = 340
}

/// Every section of the Settings window, in the order of the sidebar. The titles are the names the guide uses.
enum SettingsSection: String, CaseIterable, Identifiable {
    case general, remuxing, outputNames, joining, trackTitles, chapters, pictures, subtitles, audio, catalogs, credits

    var id: String { rawValue }

    var title: String {
        switch self {
        case .general: return "General"
        case .remuxing: return "Remuxing"
        case .outputNames: return "Output Names"
        case .joining: return "Trimming and Joining"
        case .trackTitles: return "Track Titles"
        case .chapters: return "Chapters"
        case .pictures: return "Pictures"
        case .subtitles: return "Subtitles"
        case .audio: return "Audio"
        case .catalogs: return "Catalogs"
        case .credits: return "Credits"
        }
    }

    var symbol: String {
        switch self {
        case .general: return "gearshape"
        case .remuxing: return "arrow.triangle.swap"
        case .outputNames: return "character.cursor.ibeam"
        case .joining: return "rectangle.stack"
        case .trackTitles: return "tag"
        case .chapters: return "list.bullet.indent"
        case .pictures: return "photo"
        case .subtitles: return "captions.bubble"
        case .audio: return "waveform"
        case .catalogs: return "tv"
        case .credits: return "info.circle"
        }
    }
}

/// The whole Settings window: a sidebar of every section (no overflow menu) and the page of the chosen one. The frame is
/// the same for every section.
struct SettingsShell<Page: View, Footer: View>: View {
    @AppStorage("settingsSection") private var chosen = SettingsSection.general.rawValue
    let page: (SettingsSection) -> Page
    let footer: Footer

    init(@ViewBuilder page: @escaping (SettingsSection) -> Page, @ViewBuilder footer: () -> Footer) {
        self.page = page
        self.footer = footer()
    }

    private var section: SettingsSection { SettingsSection(rawValue: chosen) ?? .general }

    var body: some View {
        HStack(spacing: 0) {
            VStack(spacing: 0) {
                List(selection: Binding(get: { section }, set: { chosen = ($0 ?? .general).rawValue })) {
                    ForEach(SettingsSection.allCases) { item in
                        Label(item.title, systemImage: item.symbol)
                            .lineLimit(1)
                            .tag(item)
                            .accessibilityLabel(item.title)
                    }
                }
                .listStyle(.sidebar)
                HStack { Spacer(minLength: 0); footer }.padding(8)
            }
            .frame(width: SettingsLayout.sidebarWidth)
            Divider()
            page(section)
                .id(section)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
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
struct SettingsPage<Content: View>: View {
    let title: String
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title)
                .font(.title2.weight(.semibold))
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, 20)
                .padding(.top, 16)
            Form { content() }
                .formStyle(.grouped)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

/// A short line under a setting. Where there is more to say, an information button opens the rest in a popover, so
/// nothing is lost and the page stays short.
struct SettingNote: View {
    let summary: String
    var detail: String?
    @State private var showing = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(summary)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let detail {
                Button { showing.toggle() } label: { Image(systemName: "info.circle") }
                    .buttonStyle(.borderless)
                    .help("More about this setting")
                    .accessibilityLabel("More about this setting: \(summary)")
                    .popover(isPresented: $showing, arrowEdge: .trailing) {
                        ScrollView {
                            Text(detail)
                                .font(.callout)
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(14)
                        }
                        .frame(width: SettingsLayout.popoverWidth)
                        .frame(maxHeight: 320)
                    }
            }
        }
    }
}
