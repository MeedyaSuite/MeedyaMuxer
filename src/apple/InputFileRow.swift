// The rows of the Remuxing input list: one block per listed file.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1): members of the app's window moved into an extension; `private` became internal where the extension needs it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

extension MacRemuxHelperApp {
    /// One block for every listed file. The first reports its height, so that the list never shows less than a whole row.
    /// A row can be selected (click, arrow keys); Delete removes the selected one and Command-I shows its Properties (D-533).
    @ViewBuilder var inputRows: some View {
        // Planned output file names for every runnable source, computed once per refresh and looked up per row.
        let names = workflow.plannedOutputs(workflow.runnable)
        // One block per input file; id: \.self uses the URL itself as identity.
        ForEach(workflow.sources, id: \.self) { source in
            // The row, selectable by click and keys.
            SelectableRow(isSelected: workflow.selectedSource == source, wantsFocus: workflow.keyboardFocusRow == source,
                          select: { workflow.selectSource(source) }, remove: { workflow.removeSelectedSource() },
                          move: { workflow.moveSelection(by: $0) }) {
                // Stack of the name line, summary line and options.
                VStack(alignment: .leading, spacing: 4) {
                    // The name column on the left; the buttons fold into the "..." menu when the row is narrow (D-533).
                    FoldingRow(left: { inputRowLeft(source, output: names[source]) },
                               // Room for everything: the buttons, and the menu with the less-used actions.
                               full: { HStack(alignment: .top, spacing: 8) { inputRowButtons(source); inputRowMenu(source, folded: false) }
                                   .disabled(workflow.isUnsettled(source)) },
                               // Narrow: the menu alone, holding every action. Locked until this file is read (D-526).
                               folded: { inputRowMenu(source, folded: true).disabled(workflow.isUnsettled(source)) })
                    // The ALAC source menus (own function so the compiler can type-check each part in reasonable time).
                    inputRowALACPickers(source)
                }
                // Inner space around the whole row.
                .padding(6)
                // Faint rounded panel background (.quaternary is a system hierarchy colour) separating one file's block from the next.
                .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
                // A light accent tint on the selected row.
                .background(RoundedRectangle(cornerRadius: 6).fill(Color.accentColor.opacity(workflow.selectedSource == source ? 0.12 : 0)))
                // Makes the entire rectangle respond to right-click, not just its drawn content.
                .contentShape(Rectangle())
                // Right-click shows the per-file menu built by fileMenu.
                .contextMenu { fileMenu(source) }
            }
            // Reports the first row's measured height up to ThreePartColumn (custom modifier), only for the first source, so the list never shrinks below one whole row.
            .measured(\.firstRow, if: source == workflow.sources.first)
        }
    }

    /// The left part of an input row: the name, the readiness badge, the summary, the planned output name and the notes.
    @ViewBuilder func inputRowLeft(_ source: URL, output: PlannedOutput?) -> some View {
        // Name and summary column.
        VStack(alignment: .leading, spacing: 2) {
            // Name plus the Batch Defaults / Custom badge.
            // Name line (its own function so the compiler can type-check each part in reasonable time).
            inputNameLine(source)
            // The Ready / Needs attention badge with the full reason and the fix button (D-520).
            readinessLine(source)
            // One-line summary of the options this file will use, once it is ready (otherwise the reason above says it).
            if workflow.readiness(of: source) == .ready {
                Text(workflow.queueSummary(for: source))
                    // Small caption-size text so the summary stays secondary to the file name.
                    .font(.caption)
                    // Grey (secondary) colour marks it as supporting detail.
                    .foregroundStyle(.secondary)
                    // One line only, so the row height stays constant across the list.
                    .lineLimit(1)
                    // If too long, cut the end off with an ellipsis (the head of the summary matters most).
                    .truncationMode(.tail)
                    // Hover tooltip shows the whole summary that the one-line view had to cut.
                    .help(workflow.queueSummary(for: source))
            }
            // The planned output name (and any clash or rename warning); nil when the file is not runnable yet (inspection pending or failed).
            if let output {
                // Draws the planned output name using the helper below.
                outputName(of: source, output)
            }
            // The notes (own function so the compiler can type-check each part in reasonable time).
            inputRowNotes(source)
        }
    }

    /// The "..." menu of an input row (D-533). With room it holds the actions the buttons do not show; when the row is narrow (`folded`)
    /// it also holds the actions of the buttons that folded into it, so nothing is lost.
    @ViewBuilder func inputRowMenu(_ source: URL, folded: Bool) -> some View {
        Menu {
            // The buttons' actions come first when they are not on show.
            if folded {
                // The same action as the Edit Options… button.
                Button("Edit Options…") { workflow.openEditor(for: source) }
                    .disabled(workflow.inspections[source] == nil)
                // The same action as the Queue File button.
                Button("Queue This File") { workflow.addFileToQueue(source) }
                    .disabled(!workflow.runnable.contains(source))
                Divider()
            }
            // Show Properties, Chapters, Trim, Advanced, View Metadata and Show in Finder: the same menu as a right-click.
            fileMenu(source)
            // Remove is last, away from the others.
            if folded {
                Divider()
                Button("Remove from List") { workflow.removeSource(source) }
            }
        } label: {
            Image(systemName: "ellipsis.circle")
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .help("More actions for this file")
        .accessibilityLabel("More actions for \(source.lastPathComponent)")
    }

    /// The badge of one row: an icon and a word (Reading, Ready, Needs attention or Failed), the full reason wrapped under it, and the
    /// fix button when there is one (D-520). Colour is never the only signal.
    @ViewBuilder func readinessLine(_ source: URL) -> some View {
        let state = workflow.readiness(of: source)
        // The colour that goes with the state (the icon and the word say the same).
        let tint: Color = {
            switch state {
            case .ready: return .green
            case .needsAttention: return .orange
            case .failed: return .red
            case .reading: return .secondary
            }
        }()
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 8) {
                // Icon and word together.
                Label(state.word, systemImage: state.symbol)
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(tint)
                    // VoiceOver reads the word, the file and the whole reason once.
                    .accessibilityLabel(state.spoken(file: source.lastPathComponent))
                // The fix, where one exists. Try Again waits until the other files are read.
                if let fix = state.fix {
                    Button(fix.title) { workflow.applyFix(fix, to: source) }
                        .buttonStyle(.link)
                        .font(.caption)
                        .disabled(fix == .tryAgain && workflow.inspecting)
                        .accessibilityLabel("\(fix.title) for \(source.lastPathComponent)")
                }
            }
            // The reason in full: wrapped, never cut with an ellipsis. VoiceOver already read it with the badge.
            if let reason = state.reason {
                Text(reason)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .accessibilityHidden(true)
            }
        }
    }

    /// The file's name with its Batch Defaults / Custom badge (and the Web optimised badge), as the top line of an input row.
    @ViewBuilder func inputNameLine(_ source: URL) -> some View {
        HStack(spacing: 6) {
            // The file's own name, not the full path.
            Text(source.lastPathComponent)
                // Medium weight to stand out from the summary.
                .fontWeight(.medium)
                // A single line; long names do not push the layout.
                .lineLimit(1)
                // Shorten in the middle so the extension stays visible.
                .truncationMode(.middle)
                // Hover shows the full path.
                .help(source.path)
            // Badge text says whether this file uses batch defaults or its own custom options.
            Text(workflow.overrides[source] == nil ? "Batch Defaults" : "Custom")
                // Very small text for the badge.
                .font(.caption2)
                // Inner space left and right.
                .padding(.horizontal, 5)
                // Inner space above and below.
                .padding(.vertical, 2)
                // Background: grey for defaults, accent colour for custom, in a pill shape.
                .background(
                    workflow.overrides[source] == nil ? Color.secondary.opacity(0.12)
                        : Color.accentColor.opacity(0.2),
                    in: Capsule()
                )
                // Keep the badge at its natural size.
                .fixedSize()
                // Custom says what differs from Batch Defaults (D-532).
                .help(workflow.customTooltip(for: source))
            // The "Web optimised" badge, when the file is an MP4/M4A/M4V/MOV (read-only; nothing is changed).
            if let badge = workflow.inspections[source]?.webOptimised?.value {
                // Same small badge as the Properties tab, with the tooltip and VoiceOver explanation.
                FormatBadge(text: badge.text, explain: badge.explain).fixedSize()
            }
        }
    }

    /// The notes under an input row's summary: protection, trim, edited chapters, HDR and loss notes.
    @ViewBuilder func inputRowNotes(_ source: URL) -> some View {
        // Why Remux All Now left this file out (D-529): it stays in the list until it is tried again.
        if let reason = workflow.notQueuedReasons[source] {
            Text("Not queued: \(reason)").font(.caption).foregroundStyle(.orange)
        }
        // Returns a short note about the audio-protection (AURO / protected tracks) decision for this file, or nil when there is nothing to say; if-let shows the line only when non-nil.
        if let note = workflow.remuxAuroNote(source, protects: protectUnchecked) {
            // Show the note text.
            Text(note)
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
                // Single line.
                .lineLimit(1)
                // The tooltip adds the explanation: protected tracks are copied bit-for-bit and never re-encoded (adjacent string literals are joined with + across lines).
                .help("\(note). A protected track is copied untouched, and no lossy copy is made from it. See Settings, under Audio, for tracks that cannot be checked.")
        }
        // trimLine returns a description of the trim section (for example start and end) when this file has one set, else nil.
        if let line = workflow.trimLine(source) {
            // Row holding the trim description and a link-style Clear Trim button.
            HStack(spacing: 6) {
                // The trim description, small and grey, one line.
                Text(line).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    // Reassures the user that trimming never alters the original: output is always a new file, so Replace Original and Move to Trash are ignored for trimmed files.
                    .help("The part you cut away is never lost: the original is kept, and Replace Original and Move to Trash do not apply.")
                // Clear Trim removes this file's entry from remuxRanges, so the whole file is remuxed again.
                Button("Clear Trim") { workflow.remuxRanges[source] = nil }
                    // Link style (looks like text) with caption font, so it sits next to the description unobtrusively.
                    .buttonStyle(.link).font(.caption)
                    // Spoken label for VoiceOver that names the file, because several rows each have a button called Clear Trim.
                    .accessibilityLabel("Clear the trim of \(source.lastPathComponent)")
            }
        }
        // If the user edited this file's chapters, remember the edit (a chapter list) so the count can be shown.
        if let edited = workflow.editedChapters[source] {
            // Tells the user that the edited chapter list, not the file's own, will be written to the output.
            Text("Edited chapters (\(edited.chapterCount)) will be written")
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
                // Single line.
                .lineLimit(1)
            // The same promise the editor's checks make: how many pictures will be made and about how much space they take.
            if let promise = ChapterPictureSettings.promise(document: edited, output: (workflow.effectiveOptions(for: source)).format,
                                                            makes: workflow.chapterPictureChoice[source] ?? ChapterPictureSettings.automatic) {
                // Caption size, grey, one line.
                Text(promise).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
        }
        // hdrApplicability returns a note when an HDR option in the batch settings does or does not apply to this file (e.g. no HDR video), else nil.
        if let note = workflow.hdrApplicability(for: source) {
            // Show that note.
            Text(note)
                // Caption size.
                .font(.caption)
                // Grey, secondary.
                .foregroundStyle(.secondary)
                // Single line.
                .lineLimit(1)
                // Hover shows the full note.
                .help(note)
        }
        // lossWarning returns a short warning when the chosen output format cannot keep some details of the input (such as a track or tag type), else nil.
        if let warning = workflow.lossWarning(for: source) {
            // Icon, text and review button in one row.
            HStack(spacing: 4) {
                // Warning symbol chosen per file (for example caution versus information).
                Image(systemName: workflow.lossSymbol(for: source))
                    // Hidden from VoiceOver, because the text beside it already says the same thing.
                    .accessibilityHidden(true)
                // The warning text on one line with a tooltip showing it in full.
                Text(warning).lineLimit(1).help(warning)
                // Opens the list of details the output would not keep, so the user can look before running.
                Button("Review…") { workflow.reviewLosses(for: source) }
                    // Link style button.
                    .buttonStyle(.link)
                    // Spoken label naming the file, since this button repeats on every row.
                    .accessibilityLabel("Review the details \(source.lastPathComponent) would not keep")
            }
            // Caption size for the whole warning row.
            .font(.caption)
            // Grey, secondary.
            .foregroundStyle(.secondary)
        }
    }

    /// The buttons at the right of an input row: Trim, Chapters, Edit Options, Advanced, Queue File and Remove.
    @ViewBuilder func inputRowButtons(_ source: URL) -> some View {
        // Opens the trim sheet; RemuxTrimTarget wraps the file as a JoinClip, the same type Joining uses, so one trim player serves both.
        Button("Trim…") { workflow.openTrim(of: source) }
            // Disabled until inspected, while running or inspecting, or when the target format copies the file whole (copiesWhole), because a section cannot be cut from a whole-file copy.
            .disabled(workflow.inspections[source] == nil || !workflow.editsAllowedNow
                      || workflow.inspections[source]?.copiesWhole(workflow.effectiveOptions(for: source).format) == true)
            // Tooltip: the trim always produces a separate file and the sound is copied unchanged (no re-encode).
            .help("Keep only a section of this file. The new file is always a separate one, and the sound is copied exactly.")
            // VoiceOver label naming the file.
            .accessibilityLabel("Trim \(source.lastPathComponent) to a section")
        // Opens the chapter editor for the chapters that will go into the new file (forRemux: true).
        Button("Chapters…") { workflow.showChapters(of: source, forRemux: true) }
            // Needs a finished inspection (chapters come from it) and an idle app or a running queue (D-528).
            .disabled(workflow.inspections[source] == nil || !workflow.editsAllowedNow)
            // VoiceOver label naming the file.
            .accessibilityLabel("Edit the chapters of the new file made from \(source.lastPathComponent)")
        // Opens the per-file options sheet.
        Button("Edit Options…") { workflow.openEditor(for: source) }
        // Needs a finished inspection so the sheet knows the file's tracks.
        .disabled(workflow.inspections[source] == nil)
        // VoiceOver label naming the file.
        .accessibilityLabel("Edit options for \(source.lastPathComponent)")
        // Gives other files the options this file has changed (D-532); needs a change to copy and another file.
        Button("Use Options for Other Files…") { workflow.copyOfferFromMenu = QueueEditorSelection(source: source) }
            .disabled(workflow.overrides[source] == nil || workflow.sources.count < 2)
            .accessibilityLabel("Use the options of \(source.lastPathComponent) for other files")
        // Goes through every choice for this file one question at a time (the interactive worker).
        Button("Advanced…") { workflow.advanced(source) }
            // Not while running or inspecting, and only for video files.
            .disabled(!workflow.canAdvanced(source))
            // What it does and does not do.
            .help(AdvancedHelp.tooltip)
            // VoiceOver label naming the file.
            .accessibilityLabel("Advanced: go through every choice for \(source.lastPathComponent)")
        // Adds this file alone to the job queue, using its current options and destination.
        Button("Queue File") {
            // The Workflow does the queueing.
            workflow.addFileToQueue(source)
        }
        // Only files that are ready to run (inspected, no blocking problem) can be queued.
        .disabled(!workflow.runnable.contains(source))
        // VoiceOver label naming the file.
        .accessibilityLabel("Queue \(source.lastPathComponent)")
        // Tooltip.
        .help("Queue this file only")
        // Button using the label: closure form so the label can be an icon rather than text.
        Button {
            // Removes the file from the input list (it is not deleted from disk).
            workflow.removeSource(source)
        } label: {
            // X icon.
            Image(systemName: "xmark")
        }
        // VoiceOver label, because an icon alone has no spoken name.
        .accessibilityLabel("Remove \(source.lastPathComponent) from Remuxing")
        // Tooltip.
        .help("Remove this file from the list")
    }

    /// The ALAC source pop-up menus under an input row, one per language and role with more than one lossless source.
    @ViewBuilder func inputRowALACPickers(_ source: URL) -> some View {
        // For each group of ALAC-capable audio tracks in this file (alacGroups), offer a choice of which source track feeds the ALAC output; ForEach needs the group to be Identifiable.
        ForEach(workflow.alacGroups(for: source)) { group in
            // Take the group's first choice as the default; if-let skips groups with no choices.
            if let preferred = group.choices.first {
                // Pop-up menu titled with the group label; its selection is a hand-made Binding so reading and writing go to the per-file override dictionary.
                Picker("ALAC source · \(group.label)", selection: Binding(
                    get: {
                        // Getter: the track id the user picked for this group on this file, or nil.
                        let selected = workflow.alacOverrides[source]?[group.id]
                        // Returns the picked id if it is one of the group's choices, else falls back to the preferred (first) choice, so a stale id never leaves the menu blank.
                        return group.choices.first { $0.id == selected }?.id ?? preferred.id
                    },
                    // Setter: stores the pick in alacOverrides[file][group]; 'default: [:]' creates the inner dictionary on first use.
                    set: { workflow.alacOverrides[source, default: [:]][group.id] = $0 }
                )) {
                    // One menu entry per candidate track.
                    ForEach(group.choices) { track in
                        // Entry text is the track label; tag(track.id) is the value stored in the selection.
                        Text(track.label).tag(track.id)
                    }
                }
                // Shown as a drop-down menu.
                .pickerStyle(.menu)
                // Compact size so it fits under the row.
                .controlSize(.small)
            }
        }
    }
}
