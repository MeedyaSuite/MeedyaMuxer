// The shared option controls used by the batch defaults and the per-file editor.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The words of the Advanced… button's tooltip, kept in one place so the row and the right-click menu agree (and tests can read them).
enum AdvancedHelp {
    /// What Advanced does, in plain words.
    static let tooltip = "Goes through every choice for this file only, one question at a time, then starts straight away. It does not use the options here and cannot be queued."
}

/// The per-file judge for the option rules: what the panel shows for one option of one file (#388). A caption and a tooltip
/// are given only when the rules have text for them; a note shows only when `Applicability.text` is non-nil.
func fileJudge(_ options: QueueOptions, _ facts: OptionFacts) -> (RemuxOption) -> BatchApplicability {
    let choice = options.choice() // the stored choices, read once; the rules never change them
    // A closure the panel calls once per option.
    return { option in
        let answer = OptionRules.applicability(of: option, facts: facts, choice: choice) // applies, cannot tell or not
        // The rule's text doubles as caption and tooltip.
        return BatchApplicability(enabled: answer.isEnabled, caption: answer.text, tooltip: answer.text)
    }
}

/// Shares the remux options between batch defaults and the per-file editor.
///
/// Every option asks `judge` (the pure rules in OptionApplicability.swift, #388) whether it can change anything. An option
/// that cannot is DISABLED with its reason as a caption and tooltip, and shown unticked; the stored choice is never
/// changed, so it comes back for a file or format where it applies.
struct QueueOptionControls: View {
    // Options being edited (batch defaults or one file's).
    @Binding var options: QueueOptions
    /// The capability words of the file or files, used only for the missing-tools note.
    let mediaTypes: Set<String>
    /// What the panel shows for one option: enabled or not, the caption, and the tooltip.
    let judge: (RemuxOption) -> BatchApplicability
    /// The formats the file or files in question can have.
    let formats: [String]
    /// The chosen format is a complete copy, so no track options apply.
    var copiesWhole = false
    // Text explaining the whole copy.
    var copyNote = ""
    // Whether to show the HDR section.
    var showsHDR = true
    // Videos for the HDR toggles.
    var hdrVideos: [VideoHDRInspection] = []
    /// The "Add Dolby Vision to" picker of the Batch Defaults panel: nil hides it (no file has two video tracks).
    var addScopeOffer: BatchApplicability? = nil
    /// True in the Batch Defaults panel, where the choices sit under headings that open and close (D-524).
    var grouped = false
    /// The yes/no choices that differ from the Settings values, marked on their heading (D-525).
    var differing: Set<String> = []
    /// The headings opened or closed in this view since it appeared; nil until then, when the remembered state is read.
    @State private var openOverride: Set<OptionGroup>? = nil
    // The Settings choice, read through the saved setting so this view redraws when Settings changes it (#546 item 5).
    @AppStorage(HDRAddScope.key) private var settingScope = HDRAddScope.main

    /// True when a requested Dolby Vision conversion needs dovi_tool (and hdr10plus_tool for the HDR10+ route) and one is not installed; drives the missing-tools note.
    private var hdrToolsMissing: Bool {
        // HDR10+ route: needs both tools.
        (mediaTypes.contains("hdr-dv-from-hdr10plus")
            && !(mediaTypes.contains("tool-dovi_tool") && mediaTypes.contains("tool-hdr10plus_tool")))
            // HLG route (Dolby Vision 8.4): needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv84-from-hlg") && !mediaTypes.contains("tool-dovi_tool"))
            // Measured HDR10+: needs hdr10plus_tool (and dovi_tool when it sits beside Dolby Vision).
            || (mediaTypes.contains("hdr-add-hdr10plus") && !mediaTypes.contains("tool-hdr10plus_tool"))
            // Measured Dolby Vision 8.1: needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-from-measured") && !mediaTypes.contains("tool-dovi_tool"))
            // HDR10 route: needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-from-hdr10") && !mediaTypes.contains("tool-dovi_tool"))
            // Changing 7 to 8.1 needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-to-81") && !mediaTypes.contains("tool-dovi_tool"))
    }

    /// A checkbox bound to one on/off choice, disabled and unticked (but never changed) when the rules say it cannot apply.
    /// The caption under it appears only when the rules have text for it.
    @ViewBuilder private func option(_ entry: OptionTextEntry, _ key: WritableKeyPath<QueueOptions, Bool>, _ rule: RemuxOption,
                                     help: String, indented: Bool = false) -> some View {
        let answer = judge(rule) // what the rules say for this option
        // Toggle plus optional caption.
        VStack(alignment: .leading, spacing: 2) {
            // Read: the stored choice, shown unticked while the option cannot apply. Write: only the person's own click.
            // The tick box and its small 'i' note side by side (D-530).
            HStack(spacing: 6) {
                Toggle(entry.title, isOn: Binding(get: { options[keyPath: key] && answer.enabled },
                                                  set: { options[keyPath: key] = $0 }))
                    // The reason is the tooltip while the option is greyed; otherwise the ordinary help.
                    .help(answer.tooltip ?? help)
                    // Greyed when the rules say nothing can change; the stored choice is not touched.
                    .disabled(!answer.enabled)
                // The 'i' note with the technical name; never greyed, so the reason and the note can always be read.
                OptionInfoButton(entry: entry)
            }
            // A caption appears only when the rules have text for it (a reason, or a note when the app cannot tell).
            if let text = answer.caption {
                Text(text).font(.caption).foregroundStyle(.secondary)
                    // Wrap long reasons instead of cutting them off; line the text up under the checkbox label.
                    .fixedSize(horizontal: false, vertical: true).padding(.leading, 20)
            }
        }
        // The dependent options (AAC changes, artwork, previews) sit slightly in from their parent.
        .padding(.leading, indented ? 16 : 0)
    }

    /// The caption lines for the two CEA checkboxes: one line when both say the same, else one line each, named.
    private var ceaCaptions: [String] {
        let first = judge(.cea608).caption, second = judge(.cea708).caption // what each kind says
        if first == second { return [first].compactMap { $0 } } // the same, or both silent
        // Different texts: name the kind on each line (the two are judged separately, D-233); nil entries are dropped.
        return [first.map { "CEA-608: " + $0 }, second.map { "CEA-708: " + $0 }].compactMap { $0 }
    }

    /// A segmented picker for the output format (FormatRow keeps it to one line that fits its column, #709).
    private var formatPicker: some View {
        // Only formats that can hold the tracks are offered; the current choice stays visible so the reason can be shown.
        FormatRow(formats: MediaTypes.outputs.filter { formats.contains($0) || $0 == options.format }, selection: $options.format)
    }

    /// Chooses the layout: whole-copy note, audio-only list, or the video controls.
    var body: some View {
        // A whole copy: no track options, so only the format picker and an explanation.
        if copiesWhole {
            VStack(alignment: .leading, spacing: 5) {
                // Format chooser.
                formatPicker
                // Explanation that track options do not apply and the original is kept.
                Text(copyNote + " Renaming, subtitle, companion, HDR and sidecar options do not apply. The "
                     + "original file is always kept.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else if options.isAudio {
            // Audio-only output: just the format and the music lookup option.
            VStack(alignment: .leading, spacing: 5) {
                // Format chooser.
                formatPicker
                // Explanation of what an audio export does.
                Text("The audio is copied without re-encoding, with its tags. The picture and tracks this format "
                     + "cannot hold are left out.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                // Music lookup checkbox (#391); only the artist, title and album are sent.
                option(OptionText.musicLookup, \.musicLookup, .musicLookup,
                       help: "Search MusicBrainz for this song or album and add its tags and cover picture. Only the artist, title and album from the file's tags or its name are sent. A song that is not a clear match is left as it is.")
                // A separate IAMF copy of the best surround track, when the file has one (D-309).
                option(OptionText.iamf, \.iamf, .iamf,
                       help: "Also make a separate Eclipsa Audio (IAMF) copy of the best surround track, saved as the same name with _IAMF.mp4. The normal output is made as usual and the original is never changed. A copy that is not exact is shown to you first.")
                // Reassurance line.
                Text("The original file is always kept.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            // Show Toggles as checkboxes (macOS style) rather than switches.
            .toggleStyle(.checkbox)
        } else {
            // Every other case: the full video controls.
            videoControls
        }
    }

    /// The two CEA checkboxes with their shared lines (embedded in MKV, separate tracks in MP4 and MOV).
    @ViewBuilder private var captionControls: some View {
        let mkv = options.format == "MKV" // MKV writes captions into the video; the others make separate tracks
        let first = judge(.cea608), second = judge(.cea708) // each kind is judged on its own
        // The two caption checkboxes side by side, each with its 'i' note.
        HStack(spacing: 12) {
            // CEA-608: shown unticked and greyed when the rules say it cannot add anything for this file.
            HStack(spacing: 6) {
                Toggle(OptionText.cea608.title,
                       isOn: Binding(get: { options.cea608 && first.enabled }, set: { options.cea608 = $0 }))
                    .disabled(!first.enabled)
                    .help(first.tooltip ?? (mkv
                          ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                          : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer."))
                // The 'i' note.
                OptionInfoButton(entry: OptionText.cea608)
            }
            // CEA-708: judged on its own, so a file with English 608 only can still be offered 708.
            HStack(spacing: 6) {
                Toggle(OptionText.cea708.title,
                       isOn: Binding(get: { options.cea708 && second.enabled }, set: { options.cea708 = $0 }))
                    .disabled(!second.enabled)
                    .help(second.tooltip ?? (mkv
                          ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                          : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer."))
                // The 'i' note.
                OptionInfoButton(entry: OptionText.cea708)
            }
        }
        .padding(.leading, 16)
        // The shared reason or note lines, shown only when the rules have text.
        ForEach(ceaCaptions, id: \.self) { text in
            Text(text).font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true).padding(.leading, 16)
        }
        // The MKV limits are worth saying only while at least one of the two can be used.
        if mkv && (first.enabled || second.enabled) {
            // Limits of embedding captions into MKV video.
            Text("Up to 6 CEA-708 services and 2 CEA-608 channels. The full scan protects existing CEA.")
                .font(.caption).foregroundStyle(.secondary).padding(.leading, 16)
        }
    }

    /// The three rename options.
    @ViewBuilder private var namesOptions: some View {
        // Rename video tracks from resolution and HDR format.
        option(OptionText.renameVideo, \.renameVideo, .renameVideo,
               help: "Use resolution and detected HDR formats for video titles.")
        // Rename main audio tracks; keeps contextual secondary titles.
        option(OptionText.renameAudio, \.renameAudio, .renameAudio,
               help: "Name main audio tracks by language, codec and layout. Keep contextual secondary titles.")
        // Rename subtitle and caption tracks from language, codec and role.
        option(OptionText.renameSubtitles, \.renameSubtitles, .renameSubtitles,
               help: "Name subtitles and captions by language, codec and role.")
    }

    /// Keep subtitles and the two caption options.
    @ViewBuilder private var subtitleOptions: some View {
        // Keep subtitle and caption tracks (text is converted for MP4/MOV; bitmap subtitles are kept as sidecars).
        option(OptionText.keepSubtitles, \.includeSubtitles, .keepSubtitles,
               help: "Copy supported subtitle and caption tracks, convert text for MP4 or MOV and retain bitmap sidecars. Captions embedded in copied video stay with the video.")
        // CEA-608 and CEA-708 caption checkboxes.
        captionControls
    }

    /// The HDR options, hidden for callers that do not offer them and while no file has been read yet (#709).
    @ViewBuilder private var hdrOptions: some View {
        // HDR section, hidden for callers that do not offer it and while no file has been read yet (#709).
        if showsHDR && !hdrVideos.isEmpty {
            // Section heading: HDR changes never re-encode the picture.
            Text("Video HDR (copied video, no re-encode)")
                .font(.caption)
                .foregroundStyle(.secondary)
                .padding(.top, 4)
            // The HDR options that fit the files (hidden when they cannot apply, D-549); each is judged by the same rules as the other options.
            HDRToggles(choices: $options.hdr,
                       available: { judge(.hdr($0)).enabled },
                       reason: { judge(.hdr($0)).tooltip }, videos: hdrVideos,
                       everyTrack: options.effectiveHDRAddScope == HDRAddScope.every,
                       measureEveryScene: options.measureEveryScene,
                       caption: { judge(.hdr($0)).caption })
            // Measure every scene (D-552): offered only when a plain HDR10 picture could take either route.
            if hdrVideos.contains(where: { $0.facts.eligible.contains("dv-from-hdr10") && $0.facts.eligible.contains("dv-from-measured") }) {
                Toggle("Measure every scene for Dolby Vision from HDR10", isOn: $options.measureEveryScene)
                    .help("Takes about 20 minutes for a 2-hour 4K film. Measured by MeedyaMuxer, not the film-maker's own data. Starts from the Settings choice.")
            }
            // Where "Add Dolby Vision" reaches; shown only when some file has two or more video tracks (D-362).
            if let offer = addScopeOffer {
                // Empty follows the Settings choice; a file's own options copy what is chosen here.
                Picker("Add Dolby Vision to", selection: Binding(
                    get: { options.hdrAddScope ?? "setting" },
                    set: { options.hdrAddScope = $0 == "setting" ? nil : $0 })) {
                    Text("Use setting (\(HDRAddScope.title(HDRAddScope.all.contains(settingScope) ? settingScope : HDRAddScope.main)))").tag("setting")
                    ForEach(HDRAddScope.all, id: \.self) { Text(HDRAddScope.title($0)).tag($0) }
                }
                .disabled(!offer.enabled)
                .help(offer.tooltip ?? "The main video is the first video track, the one players show. Removals are not affected. Each extra track makes the job longer.")
                // The reason when it is greyed.
                if let why = offer.caption {
                    Text(why).font(.caption).foregroundStyle(.secondary).padding(.leading, 16)
                }
            }
            // Warn when a requested conversion needs a helper program that is not installed.
            if hdrToolsMissing {
                // Says the tools are offered for install on a single job and skipped in queued runs.
                Text("dovi_tool and hdr10plus_tool are offered for install when a job needs them; a queue asks once. A Dolby Vision 7 to 8.1 change whose tool is missing stops and saves nothing; other conversions are skipped.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    /// The extra sound copies (AAC, ALAC, FLAC, IAMF).
    @ViewBuilder private var soundOptions: some View {
        // Add an AAC copy of one compatible source per language and role; originals are kept.
        option(OptionText.aac, \.aac, .aac,
               help: "Pick one compatible AAC source per language and audio role. Prefer more channels, then lossless. Original tracks are kept.")
        // Allow sample-rate reduction, reduced encoder input precision or speaker relabelling for the AAC copy; indented as a child of the AAC option.
        option(OptionText.audioChanges, \.audioChanges, .audioChanges,
               help: "Allow lower sample rate, reduced encoder input precision or speaker relabelling. Use Advanced to approve a downmix.",
               indented: true)
        // Add an ALAC (Apple Lossless) copy of an eligible lossless track.
        option(OptionText.alac, \.addALAC, .alac,
               help: "Add ALAC from eligible lossless audio and keep the original track.")
        // FLAC row appears only for formats that can hold it, plus MOV when the worker advertises FLAC (shown greyed with the reason).
        if options.format == "MKV" || options.format == "MP4" || (options.format == "MOV" && mediaTypes.contains("companion-flac")) {
            // MOV is shown greyed with the rules' reason (it cannot hold FLAC); other formats hide the row.
            option(OptionText.flac, \.addFLAC, .flac,
                   help: "Add FLAC from eligible lossless audio and keep the original track.")
        }
        // A separate Eclipsa Audio (IAMF) copy of the best surround track (D-309); shown greyed with the reason when it cannot be made.
        option(OptionText.iamf, \.iamf, .iamf,
               help: "Also make a separate Eclipsa Audio (IAMF) copy of the best surround track, saved as the same name with _IAMF.mp4. The normal output is made as usual and the original is never changed. A copy that is not exact is shown to you first.")
        // The IAMF sound inside the movie (D-309, #345): off by default, MP4 only, greyed with the reason for MKV and MOV.
        option(OptionText.iamfInMovie, \.iamfInMovie, .iamfInMovie,
               help: "Add the Eclipsa Audio (IAMF) sound to the new MP4 as an extra track, after the normal sound and never the default, so players that cannot use it play the movie as usual. The separate IAMF copy above stays a separate file. The original is never changed, and a new file is always made. A copy that is not exact is shown to you first.")
    }

    /// What happens to the original file: replace it, or move it to the Trash.
    @ViewBuilder private var originalOptions: some View {
        // Replace the original: the output is verified first, then the old file goes to the Trash and the output takes its name.
        option(OptionText.replaceSources, \.overwrite, .replaceSources,
               help: "Verify same-container output before moving the original to Trash and saving under the original name.")
        // Trash the original after the output and sidecars are verified.
        option(OptionText.trashSource, \.trashSourceAfterExport, .trashSource,
               help: "For new copies, move the original to Trash only after the output and any sidecars are verified and saved.")
    }

    /// Tags, library files, catalog lookup, artwork and previews.
    @ViewBuilder private var tagsOptions: some View {
        // Package: native tags plus library sidecar files beside the output (MKV tagging needs MKVToolNix).
        option(OptionText.package, \.package, .package,
               help: "Embed native tags and save library files beside the output. MKV tagging requires MKVToolNix.")
        // Group of options that depend on the package, indented as a block.
        VStack(alignment: .leading, spacing: 5) {
            // Search a provider and review its matches before applying one.
            option(OptionText.lookup, \.lookup, .lookup,
                   help: "Search a provider and review its matches before applying one.")
            // Download artwork from the selected match.
            option(OptionText.catalogArtwork, \.catalogArtwork, .catalogArtwork,
                   help: "Download available artwork from the selected catalog match.")
            // Create JPEG preview images used for seeking in Jellyfin (HDR is tone mapped).
            option(OptionText.trickplay, \.trickplay, .trickplay,
                   help: "Create SDR JPEG previews for seeking in Jellyfin, including tone mapping compatible HDR video.")
        }
        .padding(.leading, 16)
    }

    /// The rule that judges each yes/no choice, by field name. A choice with no entry always applies.
    private static let ruleFor: [String: RemuxOption] = [
        "renameVideo": .renameVideo, "renameAudio": .renameAudio, "renameSubtitles": .renameSubtitles,
        "includeSubtitles": .keepSubtitles, "cea608": .cea608, "cea708": .cea708, "aac": .aac, "audioChanges": .audioChanges,
        "addALAC": .alac, "addFLAC": .flac, "iamf": .iamf, "iamfInMovie": .iamfInMovie, "overwrite": .replaceSources,
        "trashSourceAfterExport": .trashSource, "package": .package, "lookup": .lookup, "catalogArtwork": .catalogArtwork,
        "musicLookup": .musicLookup, "trickplay": .trickplay
    ]

    /// What a closed heading says: how many of its choices are on and apply, and how many differ from Settings (D-524, D-525).
    private func groupSummary(_ group: OptionGroup) -> String {
        var on = 0, changed = 0
        for name in group.members {
            // The writable path of this choice.
            guard let path = QueueOptions.flagPaths.first(where: { $0.name == name })?.path else { continue }
            // A choice the rules grey out does not count as on, as the tick box shows it unticked.
            let applies = Self.ruleFor[name].map { judge($0).enabled } ?? true
            if options[keyPath: path] && applies { on += 1 }
            if differing.contains(name) { changed += 1 }
        }
        // The HDR switches are counted here, because they are not plain yes/no fields.
        if group == .hdr {
            let hdr = options.hdr
            on += [hdr.addDolbyVision, hdr.removeDolbyVision, hdr.removeHDR10Plus, hdr.dolbyVision7To81, hdr.addHDR10Plus].filter { $0 }.count
        }
        return OptionGroup.summary(on: on, changed: changed)
    }

    /// The open or closed state of one heading, remembered between launches.
    private func openBinding(_ group: OptionGroup) -> Binding<Bool> {
        Binding(get: { (openOverride ?? OptionGroupMemory.live.open()).contains(group) },
                set: { OptionGroupMemory.live.set(group, open: $0); openOverride = OptionGroupMemory.live.open() })
    }

    /// One heading that opens and closes. Closed, it still says what is on (D-524).
    private func groupBox<Content: View>(_ group: OptionGroup, @ViewBuilder content: () -> Content) -> some View {
        // Built once here: the disclosure's own closure may outlive this call, so it must not call the non-escaping `content`.
        let body = content()
        return DisclosureGroup(isExpanded: openBinding(group)) {
            // The choices, a little in from the heading.
            VStack(alignment: .leading, spacing: 5) { body }.padding(.top, 4)
        } label: {
            // Heading and summary read as one item for VoiceOver.
            HStack(spacing: 8) {
                Text(group.title).fontWeight(.semibold)
                Text(groupSummary(group)).font(.caption).foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
        }
    }

    /// The Batch Defaults layout: the format, then six headings that open and close (D-524).
    private var groupedControls: some View {
        VStack(alignment: .leading, spacing: 8) {
            formatPicker
            groupBox(.names) { namesOptions }
            groupBox(.subtitles) { subtitleOptions }
            // The HDR heading appears only when a file has HDR video to change.
            if showsHDR && !hdrVideos.isEmpty { groupBox(.hdr) { hdrOptions } }
            groupBox(.soundCopies) { soundOptions }
            groupBox(.tags) { tagsOptions }
            groupBox(.originals) { originalOptions }
        }
        .toggleStyle(.checkbox)
    }

    /// The video layout: format and subtitle choices on the left, audio, HDR and sidecar choices on the right; the Batch
    /// Defaults panel shows the same choices under headings instead.
    @ViewBuilder private var videoControls: some View {
        if grouped {
            groupedControls
        } else {
            TwoColumnOptions(left: {
                // Left column.
                VStack(alignment: .leading, spacing: 5) {
                    formatPicker
                    namesOptions
                    subtitleOptions
                    hdrOptions
                }
            }, right: {
                // Right column.
                VStack(alignment: .leading, spacing: 5) {
                    soundOptions
                    originalOptions
                    tagsOptions
                }
            })
            .toggleStyle(.checkbox)
        }
    }
}

/// The small 'i' button beside an option (D-530): a popover with what the option does and its technical name. Reuses the
/// look of the Settings notes (SettingNote) but shows only the button, so a row stays one line.
struct OptionInfoButton: View {
    /// The words for the option.
    let entry: OptionTextEntry
    /// Whether the popover is open (private to this view).
    @State private var showing = false

    /// The info icon; clicking it opens the note.
    var body: some View {
        // A borderless icon button, like the one in a Settings note.
        Button { showing.toggle() } label: { Image(systemName: "info.circle") }
            .buttonStyle(.borderless)
            // Tooltip.
            .help("More about this option")
            // VoiceOver says which option the note belongs to.
            .accessibilityLabel("More about: \(entry.title)")
            // The note in a popover pointing at the button.
            .popover(isPresented: $showing, arrowEdge: .trailing) {
                // Long text scrolls.
                ScrollView {
                    // The note and the technical name.
                    Text(entry.detail)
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
