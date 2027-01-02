// The per-file options editor sheet of the queue.
// Copyright © 2026 MWBM Partners. All rights reserved.

// Moved out of MacRemuxHelperApp.swift with no change in behaviour (plan step S1); `private` became internal where other files use it.
// AppKit, SwiftUI and UniformTypeIdentifiers: the same frameworks the main app file uses.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// This is the per-file options editor of the queue: it shows the batch defaults for one file and lets the person
/// override them for that file only. Inputs: the file, its inspection, the options being edited, and callbacks to apply
/// the options, preview the planned output name and save a typed name. The batch defaults are never changed from here.
/// Edits one file’s override without changing the batch defaults.
struct QueueFileEditor: View {
    // The file being edited.
    let source: URL
    // What the worker found out about the file; decides which options are allowed.
    let inspection: QueueInspection
    /// True when this file has a Start or End set in the queue: a trimmed file is always a new file, without tags (D-156).
    let trimmed: Bool
    // The options for this file; changes show at once in the controls.
    @Binding var options: QueueOptions
    // Called with the new options (or nil to remove this file's override).
    let apply: (QueueOptions?) -> Void
    /// The name typed for this file so far, what a name and options not yet saved would give, and where to keep it.
    let initialName: String?
    let preview: (QueueOptions, String?) -> PlannedOutput?
    // Called with the typed name (nil to go back to the automatic name).
    let saveName: (String?) -> Void
    /// "Use for Other Files…" (D-532): what this file's changes would be (given the sheet's working copy), the other listed files, and the copy.
    let copyRecord: (QueueOptions) -> FileOverride?
    let otherFiles: [(file: URL, ready: Bool)]
    let copyTo: (FileOverride, [URL]) -> [URL: [String]]
    /// The "Use for Other Files…" sheet, open while it is set.
    @State private var copyOffer: FileOverride?
    // The name typed in the field, if any; only kept when the person types one.
    @State private var typedName: String? = nil
    /// Set when a format change made the Stereoscopic choice not allowed and it went back to Auto; shown under the menu.
    @State private var stereoNote: String? = nil
    // Lets the sheet close itself.
    @Environment(\.dismiss) private var dismiss

    /// The Stereoscopic menu of this file (#447): one pop-up with the six choices, shown only for video. Items the worker
    /// refuses for the chosen output format are greyed out with its exact words as the tooltip; for two-view video the whole
    /// menu is off with the worker's reason. There is no app-wide setting for it.
    @ViewBuilder private var stereoscopicMenu: some View {
        // The worker's 3D answer for this file, or nil for an older worker.
        let info = inspection.stereo?.value
        // Only for a file with moving pictures and a video output.
        if let info = info, StereoChoice.isShown(info: info, hasMotionVideo: inspection.capabilities.contains("motion-video"),
                                                 outputIsAudio: options.isAudio) {
            // Why the whole menu is off (two-view video), or nil.
            let off = StereoChoice.menuDisabledReason(info: info, format: options.format)
            // One group for the choice.
            VStack(alignment: .leading, spacing: 4) {
                // Heading.
                Text("Stereoscopic").font(.headline)
                // Says what the choice does, in plain words.
                Text("Marks a video that holds both eyes in one picture as 3D, or as flat 2D. Auto leaves the file's own 3D as it is.")
                    .font(.caption).foregroundStyle(.secondary)
                // The pop-up menu; a missing choice shows as Auto.
                Picker("3D layout", selection: Binding(
                    // Get: the saved choice, or Auto.
                    get: { options.stereoscopic ?? StereoChoice.auto },
                    // Set: Auto clears this file's choice.
                    set: { options.stereoscopic = $0 == StereoChoice.auto ? nil : $0; stereoNote = nil })) {
                    // The six choices; Off is left out unless the file is frame-packed.
                    ForEach(StereoChoice.all.filter { StereoChoice.isOffered($0, info: info, current: options.stereoscopic ?? StereoChoice.auto) },
                            id: \.self) { choice in
                        // The menu words, greyed out with the worker's text as the tooltip when this output cannot take it.
                        Text(StereoChoice.title(choice))
                            .help(StereoChoice.reason(choice, info: info, format: options.format) ?? "")
                            .tag(choice)
                            .disabled(StereoChoice.reason(choice, info: info, format: options.format) != nil)
                    }
                }
                // Two-view video keeps its 3D as it is, so the menu is off with the worker's reason.
                .disabled(off != nil)
                .help(off ?? "")
                // The reason under the menu, so it is readable without hovering.
                if let off = off { Text(off).font(.caption).foregroundStyle(.secondary) }
                // A choice that went back to Auto after a format change says so.
                // Warning icon in orange; the words keep the normal text colour so they can be read.
                if let note = stereoNote { Label { Text(note) } icon: { Image(systemName: "exclamationmark.triangle").foregroundStyle(.orange) }.font(.caption) }
            }
            // A new output format may refuse the saved choice: it goes back to Auto and says why.
            .onChange(of: options.format) { format in
                // Nothing to check for Auto.
                guard let choice = options.stereoscopic, choice != StereoChoice.auto else { return }
                // Allowed: keep it.
                guard let why = StereoChoice.reason(choice, info: info, format: format) else { return }
                // Not allowed: back to Auto, and say so.
                options.stereoscopic = nil
                stereoNote = "The Stereoscopic choice \"\(StereoChoice.title(choice))\" was set back to Auto for \(format). \(why)"
            }
        }
    }

    /// Output: a function from an option to whether it is on, off or fixed, with a tooltip and caption that say why.
    /// What the option rules say for this file with the choices made so far (OptionRules, #388).
    private var judge: (RemuxOption) -> BatchApplicability {
        // Facts about the file; a trimmed file or an audio output changes which options are allowed.
        fileJudge(options, inspection.optionFacts(trimmed: trimmed && !options.isAudio && !inspection.copiesWhole(options.format)))
    }

    /// DVD picture subtitles in an MP4 (D-547): this file's own choice, or "use setting". The choice is this file's override (D-518).
    private var dvdSubtitleChoice: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Picker(DVDSubtitleChoice.label, selection: Binding(
                    // "setting" means "use the Settings choice"; nil in the options is shown as "setting".
                    get: { options.dvdSubtitlesMP4 ?? "setting" },
                    // Writing "setting" clears this file's override so Settings applies.
                    set: { options.dvdSubtitlesMP4 = $0 == "setting" ? nil : $0 })) {
                    // First entry shows what Settings currently says.
                    Text("Use setting (\(DVDSubtitleChoice.title(DVDSubtitleChoice.setting())))").tag("setting")
                    ForEach(DVDSubtitleChoice.all, id: \.self) { Text(DVDSubtitleChoice.title($0)).tag($0) }
                }
                // The 'i' note with the technical name.
                OptionInfoButton(entry: OptionText.dvdSubtitles)
            }
            // MOV and the MKV fallback, in a line.
            Text(DVDSubtitleChoice.summary).font(.caption).foregroundStyle(.secondary)
        }
    }

    /// Lossless companions: the speaker choice for this file and what each track gets, as the worker planned it.
    /// Swift only words the plan; it does not work out what can be made.
    private var losslessCopies: some View {
        // What the worker planned per track, or nil if it has not (or cannot) plan.
        let outcomes = inspection.companionOutcomes(for: options)
        // Turn the plan into lines of text, one set per track.
        let lines = (outcomes ?? []).flatMap(CompanionRows.detailLines)
        // A vertical group, left aligned, 4 points apart.
        return VStack(alignment: .leading, spacing: 4) {
            // Heading.
            Text("Lossless copies").font(.headline)
            // What to do when ALAC (Apple Lossless) cannot hold the track's speaker layout.
            Picker("When ALAC cannot hold the speakers", selection: Binding(
                // "setting" means "use the Settings default"; nil in the options is shown as "setting".
                get: { options.speakerFallback ?? "setting" },
                // Writing "setting" clears this file's override so the default applies.
                set: { options.speakerFallback = $0 == "setting" ? nil : $0 })) {
                // First entry shows what the default currently is.
                Text("Use setting (\(SpeakerFallback.title(SpeakerFallback.setting())))").tag("setting")
                // Then one entry for each choice.
                ForEach(SpeakerFallback.all, id: \.self) { Text(SpeakerFallback.title($0)).tag($0) }
            }
            // Off when the rules say this option does not apply to this file.
            .disabled(!judge(.speakerFallback).enabled)
            // The rules' explanation when there is one, otherwise a general explanation.
            .help(judge(.speakerFallback).tooltip ?? "Applies to a lossless track whose speakers ALAC cannot hold, such as an ordinary 7.1 mix.")
            // A caption below the picker says why the option is off.
            if let why = judge(.speakerFallback).caption {
                Text(why).font(.caption).foregroundStyle(.secondary)
            }
            // Which versions inside a TrueHD track get copies, for this file (#812). Shown only when the file has some.
            let offered = inspection.truehdVersionsOffered(for: options)
            if !offered.isEmpty {
                Picker(TrueHDVersions.title, selection: Binding(
                    get: { options.truehdVersions == nil ? "setting" : "own" },
                    set: { options.truehdVersions = $0 == "setting" ? nil : TrueHDVersions.stored(options.effectiveTrueHDVersions) })) {
                    Text("Use setting").tag("setting")
                    Text("Choose for this file").tag("own")
                }
                if options.truehdVersions != nil {
                    ForEach(["fullest"] + offered, id: \.self) { name in
                        Toggle(TrueHDVersions.words(name), isOn: Binding(
                            get: { options.effectiveTrueHDVersions.contains(name) },
                            set: { options.truehdVersions = TrueHDVersions.stored(TrueHDVersions.toggled(options.effectiveTrueHDVersions, name, on: $0)) }))
                    }
                }
            }
            // How surround sound is folded into fewer speakers, for this file (#793, D-630).
            Picker("When surround sound is folded into fewer speakers", selection: Binding(
                get: { options.downmixStyle ?? "setting" },
                set: { options.downmixStyle = $0 == "setting" ? nil : $0 })) {
                Text("Use setting (\(DownmixStyle.title(DownmixStyle.setting())))").tag("setting")
                ForEach(DownmixStyle.all, id: \.self) { Text(DownmixStyle.title($0)).tag($0) }
            }
            .help("Applies when a copy has fewer speakers than the original. The surround mix hides the surround so a surround receiver can bring it out again.")
            // What to do with uncompressed sound of 24 bits or more (D-603): stored as ALAC or FLAC by default; this file may keep it as it is.
            Picker("Large uncompressed sound (24-bit and above)", selection: Binding(
                // "setting" means "use the Settings default"; nil in the options is shown as "setting".
                get: { options.deepPCM ?? "setting" },
                // Writing "setting" clears this file's override so the default applies.
                set: { options.deepPCM = $0 == "setting" ? nil : $0 })) {
                // First entry shows what the default currently is.
                Text("Use setting (\(DeepPCMChoice.title(DeepPCMChoice.setting())))").tag("setting")
                // Then one entry for each choice.
                ForEach(DeepPCMChoice.all, id: \.self) { Text(DeepPCMChoice.title($0)).tag($0) }
            }
            // Off when the rules say this option does not apply to this file.
            .disabled(!judge(.deepPCM).enabled)
            // The rules' explanation when there is one, otherwise a general explanation.
            .help(judge(.deepPCM).tooltip ?? "Uncompressed sound of 24 bits or more is stored as ALAC (MP4, MOV) or FLAC (MKV): the same sound in less space. Choose Keep uncompressed to leave it as it is.")
            // A caption below the picker says why the option is off.
            if let why = judge(.deepPCM).caption {
                Text(why).font(.caption).foregroundStyle(.secondary)
            }
            // No plan available.
            if outcomes == nil {
                // If a companion type is already on, the plan is missing; otherwise tell how to turn one on.
                Text(options.addALAC || options.addFLAC ? "The plan for this file is not available." : "Turn on \"\(OptionText.alac.title)\" or \"\(OptionText.flac.title)\" to see what each lossless track gets.")
                    .font(.caption).foregroundStyle(.secondary)
            // A plan exists, but it has nothing to make.
            } else if lines.isEmpty {
                // Say so plainly.
                Text("No lossless copy is needed for this file with these choices.")
                    .font(.caption).foregroundStyle(.secondary)
            // Show what each track gets.
            } else {
                // Array(lines.enumerated()) gives a stable offset id for each line.
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                    // One line in small secondary type.
                    Text(line).font(.caption).foregroundStyle(.secondary)
                        // Let long lines wrap.
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            // A note about extra disk space needed by the companions.
            if let note = CompanionRows.spaceNote(outcomes) {
                // Show it in small secondary type.
                Text(note).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    // The sheet body: file name and folder at the top, then the scrolling list of per-file options, then the buttons.
    var body: some View {
        // The whole sheet is one left-aligned column with 12 points between parts.
        VStack(alignment: .leading, spacing: 12) {
            // Heading block: sheet title, file name and its folder.
            VStack(alignment: .leading, spacing: 4) {
                // Sheet title.
                Text("Options for This File").font(.headline)
                // The file's own name, in semibold.
                Text(source.lastPathComponent)
                    .fontWeight(.semibold)
                    // Allow the name to be selected and copied.
                    .textSelection(.enabled)
                // The folder holding the file; long paths are shortened in the middle so both ends stay visible.
                Text(source.deletingLastPathComponent().path)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    // The tooltip shows the whole path.
                    .help(source.path)
            }
            // A reason the current options cannot be used for this file (for example an impossible combination); shown in red.
            if let blocker = inspection.blocker(for: options) {
                // Red text marks an error, not a note.
                Text(blocker).foregroundStyle(.red)
            }
            // The options can be longer than the sheet, so they scroll.
            ScrollView {
                // The option groups, one under another.
                VStack(alignment: .leading, spacing: 12) {
                    // The planned output for this file with the current options and typed name, or nil if none can be planned.
                    if let output = preview(options, typedName) {
                        // When the output replaces the original file, no name can be chosen; just say so.
                        if output.replaces {
                            // Shows the final name from the plan.
                            Text("Replaces the original: \(output.plan.name)").font(.callout)
                        } else {
                            // Otherwise show the name field, with the default stem and the problems or notes in the plan.
                            OutputNameField(subject: source.lastPathComponent, typed: $typedName,
                                            defaultStem: output.defaultStem, plan: output.plan,
                                            fileExtension: output.fileExtension)
                        }
                    }
                    // Collapsible list of the tracks the worker found.
                    DisclosureGroup("Detected Tracks") {
                        // One track per line.
                        Text(inspection.tracks.joined(separator: "\n")).font(.callout)
                    }
                    // Show the HDR options only for video that is copied (not re-encoded), when the output is not audio-only, and when the file has video (a plain picture gets one line saying it is not HDR).
                    if !options.isAudio && !inspection.copiesWhole(options.format) && !inspection.videoHdr.isEmpty {
                        // One group for the HDR choices.
                        VStack(alignment: .leading, spacing: 6) {
                            // Heading; the brackets say these choices only apply to copied video.
                            Text("Video HDR (copied video, no re-encode)").font(.headline)
                            // One block per video stream, identified by its stream number.
                            ForEach(inspection.videoHdr, id: \.stream) { video in
                                // Heading and the toggles for that stream.
                                VStack(alignment: .leading, spacing: 4) {
                                    // Track number and a summary of its HDR formats.
                                    Text("Track \(video.track): \(video.summary)").font(.callout)
                                    // The toggles for removing or converting HDR layers (Dolby Vision, HDR10+ and so on).
                                    HDRToggles(
                                        // A choice per stream, falling back to the file-wide choice when none was made for this stream.
                                        choices: Binding(
                                            // Get: this stream's choice, otherwise the file-wide HDR choice.
                                            get: { options.resolvedHDR(for: video, among: inspection.videoHdr) },
                                            // Set: store the choice for this stream only.
                                            set: { options.hdrByStream[video.stream] = $0 }),
                                        // Which choices this stream's format allows.
                                        available: { video.facts.can($0) },
                                        // Why a choice is not available, if it is not.
                                        reason: { video.facts.why($0) }, videos: [video],
                                        // Options that cannot apply to this stream are hidden, not greyed (D-549); a track's own tick reaches only itself.
                                        everyTrack: true, measureEveryScene: options.measureEveryScene)
                                        // Indent the toggles under their heading.
                                        .padding(.leading, 16)
                                }
                            }
                            // A note when Dolby Vision will be added to two or more tracks (each extra track adds time).
                            if let many = options.dolbyVisionManyTracksNote(for: inspection) {
                                Text(many).font(.caption).foregroundStyle(.secondary)
                            }
                            // A note when changing 7 to 8.1 is skipped for this file, with the worker's reason.
                            if let note = options.skippedDolbyVision81Note(for: inspection) {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            // A note when Add HDR10+ is skipped for a Dolby Vision 7 film.
                            if let note = options.skippedHDR10PlusNote(for: inspection) {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            // A note when a Dolby Vision conversion is skipped for this file, if any.
                            if let note = options.skippedDolbyVisionNote(for: inspection) {
                                // Small secondary text.
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            // The clash with embedded MKV captions is now one of the rules (.hdr), not a check here (#388).
                            // Check whether any of these four HDR conversions would clash with CEA closed captions, as the rules say.
                            if [OptionRules.addDolbyVisionAction, "dv-to-81", "strip-dv", "strip-hdr10plus"]
                                .contains(where: { judge(.hdr($0)).caption == OptionRules.hdrWithCEA }) {
                                // Show the rules' explanation.
                                Text(OptionRules.hdrWithCEA).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    // Keep (default) or re-encode, for Dolby tracks that can be (#512).
                    if !options.reencodes(for: inspection).tracks.isEmpty {
                        AudioReencodeSection(tracks: options.reencodes(for: inspection).tracks,
                                             choices: $options.reencodeByStream, suggests: AudioReencode.suggests)
                    }
                    // For an audio output, list the tracks the chosen audio format cannot hold, if any.
                    if options.isAudio, let left = inspection.leftOut?[options.format], !left.isEmpty {
                        // Names the format and the tracks left out.
                        Text("Left out of \(options.format): \(left.joined(separator: ", ")).").font(.callout)
                    }
                    // A recording with several television channels (programmes) in one file.
                    if let channels = inspection.programmes, channels.count > 1 {
                        // One group for the channel choice.
                        VStack(alignment: .leading, spacing: 4) {
                            // Heading.
                            Text("Channels").font(.headline)
                            // Explains that each ticked channel becomes its own file.
                            Text("This recording holds \(channels.count) channels. Each one ticked is saved as its own file, with only its own tracks.")
                                .font(.caption).foregroundStyle(.secondary)
                            // One tick box per channel.
                            ForEach(channels) { channel in
                                // Ticked unless the person ticked others only; a missing choice means all channels.
                                Toggle(channel.name, isOn: Binding(
                                    // Get: whether this channel is in the chosen set, with nil meaning all.
                                    get: { options.programmes?.contains(channel.number) ?? true },
                                    // Set: change the chosen set.
                                    set: { on in
                                        // Start from the current set, or from all channels.
                                        var chosen = options.programmes ?? Set(channels.map(\.number))
                                        // Add or remove this channel.
                                        if on { chosen.insert(channel.number) } else { chosen.remove(channel.number) }
                                        // Store the new set.
                                        options.programmes = chosen
                                    }))
                                    // The last channel stays ticked, as a job with none would save nothing.
                                    .disabled((options.programmes ?? Set(channels.map(\.number))) == [channel.number])
                            }
                        }
                    }
                    // A recording whose picture shape (aspect ratio) changes part way.
                    if let shapes = inspection.pictureShapes, shapes.count > 1 {
                        // One group for the shape choice.
                        VStack(alignment: .leading, spacing: 4) {
                            // Heading.
                            Text("Picture shape").font(.headline)
                            // Explains that MP4 and MOV keep every shape, but MKV can state only one.
                            Text("This recording changes shape. MP4 and MOV keep every shape. For MKV, choose the shape the file states.")
                                .font(.caption).foregroundStyle(.secondary)
                            // A pop-up menu for which shape MKV states.
                            Picker("MKV states", selection: Binding(
                                // Get: the saved choice, or "setting" for the Settings default.
                                get: { options.pictureShape ?? "setting" },
                                // Set: "setting" clears this file's override.
                                set: { options.pictureShape = $0 == "setting" ? nil : $0 })) {
                                // First entry shows what the Settings default currently is.
                                Text("Follow the setting (\(PictureShapeChoice.title(PictureShapeChoice.setting())))").tag("setting")
                                // The part that plays longest.
                                Text("Longest-running part").tag("longest")
                                // The first part.
                                Text("First part").tag("first")
                                // Or one specific shape, named with the time it is shown.
                                ForEach(shapes) { shape in
                                    // The tag "choose:" plus the shape number is what the worker is given.
                                    Text("\(shape.name), shown at \(shape.times)").tag("choose:\(shape.number)")
                                }
                            }
                            // Only MKV states one shape; for MP4 and MOV the choice is greyed with the rules' reason (#388).
                            .disabled(!judge(.pictureShape).enabled)
                            .help(judge(.pictureShape).tooltip ?? "")
                        }
                    }
                    // The per-file Stereoscopic menu (video files only).
                    stereoscopicMenu
                    // The ordinary option controls shared with the batch options sheet; the HDR block is not repeated here (showsHDR false) because it is shown above per stream.
                    QueueOptionControls(options: $options, mediaTypes: inspection.capabilities,
                                        // The rule function that says which options are on, off or fixed.
                                        judge: judge,
                                        // Formats this file can be made into.
                                        formats: inspection.formats(for: options),
                                        // Whether the output simply copies the whole file.
                                        copiesWhole: inspection.copiesWhole(options.format),
                                        // A note to show about copying, if any.
                                        copyNote: inspection.copyNote ?? "", showsHDR: false)
                    // DVD picture subtitles in an MP4: only for a file that has them, saved as MP4 (D-547). MOV and MKV have nothing to choose.
                    if !options.isAudio, DVDSubtitleChoice.appliesToFormat(options.format),
                       DVDSubtitleChoice.fileHasDVDPictures(trackLines: inspection.tracks) {
                        dvdSubtitleChoice
                    }
                    // Lossless companion choices apply only to non-audio outputs that do not copy the whole file, and only when the worker lists a companion capability.
                    if !options.isAudio, !inspection.copiesWhole(options.format),
                       inspection.capabilities.contains("companion-alac") || inspection.capabilities.contains("companion-flac") {
                        // The lossless copies group defined above.
                        losslessCopies
                    }
                }
            }
            // Bottom button row.
            HStack {
                // Remove this file's override so it uses the batch defaults again, then close.
                Button("Use Batch Defaults") { apply(nil); dismiss() }
                // Copy this file's own changes to other files the person ticks (D-532); needs another file and a change to copy.
                Button("Use for Other Files…") { copyOffer = copyRecord(options) }
                    .disabled(otherFiles.isEmpty || copyRecord(options) == nil)
                    .help(otherFiles.isEmpty ? "There is no other file in the list."
                          : "Give other files the options you changed for this one. Choices tied to this file's own tracks are not copied.")
                // Space between the left button and the others.
                Spacer()
                // Close without saving; the Escape key does the same.
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                // Save: apply(options) stores this file's own options, saveName keeps the typed output name,
                // and dismiss() closes the sheet. Return (defaultAction) triggers it.
                Button("Save for This File") { apply(options); saveName(typedName); dismiss() }
                    // Makes Return press the Save button (the sheet's default button).
                    .keyboardShortcut(.defaultAction)
            }
        }
        // 20 points of space around the whole sheet so controls do not touch the window edge.
        .padding(20)
        // Copies the stored output name into the editable field each time the sheet opens, so a stale typed name is never shown.
        .onAppear { typedName = initialName }
        // Lets the user resize the sheet; the size is remembered under 'queueFileOptions' (see ResizableSheet.swift).
        .resizableSheet(minWidth: 560, minHeight: 680, autosaveName: "queueFileOptions")
        // The tick list for Use for Other Files… (D-532).
        .sheet(isPresented: Binding(get: { copyOffer != nil }, set: { if !$0 { copyOffer = nil } })) {
            if let record = copyOffer {
                UseForOtherFilesSheet(source: source, record: record, files: otherFiles, copy: copyTo)
            }
        }
    }
}

/// The sheet behind "Use for Other Files…" (D-532): says what will be copied and what will not, and lists the other files with ticks.
struct UseForOtherFilesSheet: View {
    /// The file the options come from.
    let source: URL
    /// The changes being copied.
    let record: FileOverride
    /// The other listed files; a file not read yet cannot be ticked.
    let files: [(file: URL, ready: Bool)]
    /// Does the copy; returns what was left out for each file.
    let copy: (FileOverride, [URL]) -> [URL: [String]]
    /// The files ticked.
    @State private var ticked: Set<URL> = []
    @Environment(\.dismiss) private var dismiss

    /// What is copied, in plain words, in the field table's order, leaving out what is never copied.
    private var copied: [String] {
        OptionResolver.changedNames(record, fields: QueueOptions.fields)
            .filter { !QueueOptions.isTiedToOwnTracks($0, record.values) }.compactMap { QueueOptions.optionLabels[$0] }
    }

    /// What is never copied, said once: the changes this file has that are tied to its own tracks, and the things that are not options.
    static let notCopiedNotice = "Not copied: choices for single tracks (HDR choices for one video track, sound re-encodes, ALAC donor tracks), "
        + "the channels chosen from a recording, a picture shape chosen by number, typed output names, trims and chapters."

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            // Heading naming the file.
            Text("Use for Other Files").font(.headline)
            Text("Give the files you tick the options you changed for \(source.lastPathComponent). Their other options stay as they are.")
                .font(.callout)
            // What will be copied.
            Text("Copied: " + (copied.isEmpty ? "nothing" : copied.joined(separator: ", ")) + ".").font(.callout)
            // What will not.
            Text(Self.notCopiedNotice).font(.caption).foregroundStyle(.secondary)
            // The files with ticks.
            List(files, id: \.file) { entry in
                Toggle(isOn: Binding(get: { ticked.contains(entry.file) },
                                     set: { on in if on { ticked.insert(entry.file) } else { ticked.remove(entry.file) } })) {
                    Text(entry.file.lastPathComponent + (entry.ready ? "" : " (still being read)")).lineLimit(1).truncationMode(.middle)
                }
                .disabled(!entry.ready)
            }
            .frame(minHeight: 140)
            .accessibilityLabel("Other files")
            HStack {
                Button("Tick All") { ticked = Set(files.filter(\.ready).map(\.file)) }
                Spacer()
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                // Copies to the ticked files, in the list's order.
                Button("Copy Options") { _ = copy(record, files.map(\.file).filter(ticked.contains)); dismiss() }
                    .keyboardShortcut(.defaultAction).disabled(ticked.isEmpty || copied.isEmpty)
            }
        }
        .padding(20)
        // The size can be changed and is remembered (the shared rule for sheets).
        .resizableSheet(minWidth: 460, minHeight: 360, autosaveName: "useForOtherFiles")
    }
}
