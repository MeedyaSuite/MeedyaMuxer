// Present the macOS workflows and coordinate the separate verification worker.
// Copyright © 2026 MWBM Partners. All rights reserved.

// AppKit: NSWorkspace (opening System Settings) and other macOS-only UI classes used below.
import AppKit
// ApplicationServices: low-level macOS services (the Automation permission check lives here).
import ApplicationServices
// SwiftUI: the declarative view framework every settings page and window below is built with.
import SwiftUI
// UniformTypeIdentifiers: UTType values used to describe which file types open/save panels accept.
import UniformTypeIdentifiers
// UserNotifications: posts the "job finished" notifications.
import UserNotifications

/// Defines the preference keys shared by batch naming controls and the Advanced worker.
private enum TrackTitleDefaults {
    // UserDefaults key: rename video tracks (resolution and HDR format titles).
    static let video = "renameVideoTitles"
    // UserDefaults key: rename main audio tracks (language, codec, channel layout).
    static let audio = "renameAudioTitles"
    // UserDefaults key: rename subtitle and caption tracks (language and role, including SDH).
    static let subtitle = "renameSubtitleTitles"

    /// The ticked roles as a comma-separated list ("video,audio") for the worker's `titles` option; empty when none are ticked.
    static var selected: String {
        // Pair each preference key with the role name the worker understands.
        [(video, "video"), (audio, "audio"), (subtitle, "subtitle")]
            // Keep only the roles whose checkbox is on; bool(forKey:) is false when the key was never written.
            .filter { UserDefaults.standard.bool(forKey: $0.0) }
            // Drop the key and keep just the role name.
            .map { $0.1 }
            // Join into the single string the job carries, e.g. "video,subtitle".
            .joined(separator: ",")
    }
}

/// Stores new-batch subtitle retention and independent caption-generation defaults.
private enum SubtitleDefaults {
    // Key: keep subtitles and captions in new batches.
    static let keep = "keepSubtitlesByDefault"
    // Key: also create CEA-608 closed captions (the older analogue-era caption format) when the output supports them.
    static let cea608 = "createCEA608ByDefault"
    // Key: also create CEA-708 closed captions (the digital successor to CEA-608) when the output supports them.
    static let cea708 = "createCEA708ByDefault"

    /// Whether new batches keep subtitles. Defaults to true when the key was never written (object(forKey:) is nil), unlike bool(forKey:) which would say false.
    static var keepsSubtitles: Bool { UserDefaults.standard.object(forKey: keep) as? Bool ?? true }

    /// The CEA caption formats ticked in Settings, as numbers (608 and/or 708), for the worker's `cea_formats` option.
    static var captionFormats: [Int] {
        // compactMap keeps the number for each ticked key and drops the nils for unticked ones.
        [(cea608, 608), (cea708, 708)].compactMap { UserDefaults.standard.bool(forKey: $0.0) ? $0.1 : nil }
    }
}

/// Lets the user set the starting subtitle and caption choices for new work.
private struct SubtitleSettings: View {
    // @AppStorage binds this property to UserDefaults, so the toggle saves itself and the view redraws on change.
    @AppStorage(SubtitleDefaults.keep) private var keep = true
    // CEA-608 default: off until the user opts in.
    @AppStorage(SubtitleDefaults.cea608) private var cea608 = false
    // CEA-708 default: off until the user opts in.
    @AppStorage(SubtitleDefaults.cea708) private var cea708 = false

    /// The page content: three checkboxes and an explanatory note.
    var body: some View {
        // SettingsPage is this app's shared layout wrapper (title plus scrolling form body).
        SettingsPage(title: SettingsSection.subtitles.title) {
            // Master switch: keep existing subtitles and captions when a new batch is made.
            Toggle("Keep subtitles and captions in new batches", isOn: $keep)
            // Add a CEA-608 caption track where the container supports it.
            Toggle("Create CEA-608 when supported", isOn: $cea608)
            // Add a CEA-708 caption track where the container supports it.
            Toggle("Create CEA-708 when supported", isOn: $cea708)
            // Short note always shown, with a longer detail text that explains per-container behaviour (MP4/MOV separate tracks, MKV embedded in video).
            SettingNote(summary: "These choices apply to new batches. Saved presets and per-file choices take precedence.",
                        detail: "CEA choices apply to new batches and preselect eligible formats in Advanced. MP4 and MOV use separate tracks. MKV embeds captions in compatible video. Saved presets and per-file choices take precedence.")
        }
    }
}

/// Stores the preferred AAC encoder and exposes its adjustable quality mode.
private struct AudioSettings: View {
    // Key: which AAC encoder to prefer ("libfdk_aac" or "aac_at").
    static let encoderKey = "preferredAACEncoder"
    // Key: Fraunhofer FDK AAC variable-bit-rate mode, 1 (lowest quality) to 5 (highest).
    static let vbrKey = "fdkAACVBRMode"
    // Key: protect lossless tracks that could not be checked for Auro-3D height sound.
    static let protectUncheckedKey = "protectUncheckedAuroTracks"
    /// Settings, Audio: "Replace stereo Dolby Digital with AAC automatically" (#434, D-276). Off unless switched on.
    static let replaceStereoDolbyKey = "replaceStereoDolbyWithAAC"
    // Preferred encoder; FDK is the default because it gives better quality at the same size.
    @AppStorage(Self.encoderKey) private var encoder = "libfdk_aac"
    // FDK VBR mode; 3 is the middle, recommended setting.
    @AppStorage(Self.vbrKey) private var vbrMode = 3
    // Protection on by default so an unchecked lossless track is never silently degraded.
    @AppStorage(Self.protectUncheckedKey) private var protectUnchecked = true
    // What to do when a speaker layout does not fit ALAC (Apple Lossless); see SpeakerFallback.
    @AppStorage(SpeakerFallback.key) private var speakerFallback = SpeakerFallback.standard
    // Stereo Dolby Digital replacement: off until switched on (#434, D-276).
    @AppStorage(Self.replaceStereoDolbyKey) private var replaceStereoDolby = false

    /// Off unless the user switched it on. Read when a job is made, and sent to the worker in the job (#434).
    static var replacesStereoDolby: Bool {
        // object(forKey:) returns nil when never written; "?? false" supplies the safe default.
        UserDefaults.standard.object(forKey: replaceStereoDolbyKey) as? Bool ?? false
    }

    /// On unless the user switched it off.
    static var protectsUnchecked: Bool {
        // Never written means protection stays on.
        UserDefaults.standard.object(forKey: protectUncheckedKey) as? Bool ?? true
    }

    var body: some View {
        // Shared settings-page wrapper with the Audio title.
        SettingsPage(title: SettingsSection.audio.title) {
            // Choose between Fraunhofer FDK AAC and Apple's AudioToolbox AAC; the tag is the FFmpeg encoder name stored in UserDefaults.
            Picker("Preferred AAC encoder", selection: $encoder) {
                // Option 1: libfdk_aac, the default.
                Text("Fraunhofer FDK AAC (Default)").tag("libfdk_aac")
                // Option 2: aac_at, Apple's built-in encoder.
                Text("Apple AudioToolbox AAC").tag("aac_at")
            }
            // Tells the user the app falls back to the other encoder when the preferred one is missing.
            SettingNote(summary: "The app uses the other encoder if your preferred encoder is unavailable.")
            // VBR mode picker; only used when FDK AAC is the encoder.
            Picker("FDK AAC VBR mode", selection: $vbrMode) {
                // One entry per VBR mode 1 to 5; id: \.self uses the number itself as the identity.
                ForEach(1...5, id: \.self) { mode in
                    // Mark mode 3 as the default in its label; other modes show just the number.
                    Text(mode == 3 ? "3 (Default)" : "\(mode)").tag(mode)
                }
            }
            // Explains that higher modes mean larger files.
            SettingNote(summary: "Applies when FDK AAC is used. Higher modes generally use more data.")
            // Chooses what happens to a layout (such as ordinary 7.1) that ALAC cannot hold. The Binding guards against a stored value that is no longer offered.
            Picker("When ALAC cannot hold the speakers", selection: Binding(
                // Read: show the stored choice only if it is still a known option, otherwise show the standard one.
                get: { SpeakerFallback.all.contains(speakerFallback) ? speakerFallback : SpeakerFallback.standard },
                // Write: store whatever the user picked.
                set: { speakerFallback = $0 })) {
                // One menu entry per known fallback, titled by SpeakerFallback.title.
                ForEach(SpeakerFallback.all, id: \.self) { Text(SpeakerFallback.title($0)).tag($0) }
            }
            // Explains the ALAC 7.1 limit and the default (FLAC copy plus ALAC copy marked 7.1 wide); MOV cannot hold FLAC.
            SettingNote(summary: "An ordinary 7.1 mix does not fit ALAC. Each file can override this in Edit Options.",
                        detail: "ALAC holds only some speaker layouts. An ordinary 7.1 mix does not fit, so by default the app adds a "
                        + "FLAC copy with exactly the same speakers and an ALAC copy marked 7.1 wide, whose side surrounds "
                        + "play from the front on Apple players. MOV cannot hold FLAC, so it gets the ALAC copy only. Nothing "
                        + "is mixed down unless you choose that. Each file can override this in Edit Options.")
            // Opt-in automatic replacement of plain stereo Dolby Digital by its AAC copy (#434).
            Toggle("Replace stereo Dolby Digital with AAC automatically", isOn: $replaceStereoDolby)
            // Describes exactly which tracks qualify and that the original file is never changed.
            SettingNote(summary: "In the Run Queue, a plain stereo Dolby Digital track is replaced by its AAC copy in the new file.",
                        detail: "Applies to Dolby Digital and Dolby Digital Plus tracks with two channels, when AAC copies are added "
                        + "and the track has no surround or matrix encoding and only the usual broadcast hints (a dialogue level "
                        + "and compression). Surround, lossless, Atmos and other spatial tracks, and any track the app cannot "
                        + "check, are always kept beside the AAC copy. AAC is lossy. The original file is never changed, and the "
                        + "Run Log names each track replaced and why. Off by default.")
            // Auro-3D protection switch (see protectsUnchecked).
            Toggle("Protect tracks that can't be checked", isOn: $protectUnchecked)
            // Explains Auro-3D (height sound hidden inside some lossless tracks) and what turning protection off risks.
            SettingNote(summary: "Keeps a lossless track that could not be checked for Auro-3D height sound from being converted.",
                        detail: "Auro-3D is extra height sound hidden inside some lossless tracks. When on, a lossless track that "
                        + "could not be checked for it is only copied untouched or turned into 24-bit uncompressed sound. "
                        + "When off, it is converted as usual, and any such sound in it can be lost. Applies to work "
                        + "started after you change it, including jobs already in the queue.")
        }
    }
}

/// Where the app is kept: the move into the MeedyaSuite folder in Applications, for someone who first kept it where it
/// was (D-140). The button is shown only where the move can be made; "Don't ask again" does not hide it.
private struct GeneralSettings: View {
    // Where this copy of the app currently lives (Applications, MeedyaSuite folder, development build...). @State makes SwiftUI redraw when it changes.
    @State private var place = InstallPlace.Where.development
    // Keep the Mac awake while jobs run; on by default.
    @AppStorage(AwakeKeeper.key) private var keepAwake = true
    // What the Mac does when the whole queue finishes (stored as the choice's raw string).
    @AppStorage(CompletionChoice.key) private var whenFinished = CompletionChoice.nothing.rawValue
    // Whether the finish action also runs when some jobs failed; off by default.
    @AppStorage(CompletionChoice.alsoIfFailedKey) private var alsoIfFailed = false
    // How long lines are shown in the Properties text views (wrap or scroll sideways).
    @AppStorage(PropertiesLongLines.storageKey) private var longLines = PropertiesLongLines.wrap.rawValue
    // Shared model holding whether macOS let the app control System Events; redraws the page when it changes.
    @ObservedObject private var automation = AutomationModel.shared

    /// Why Sleep, Restart and Shut down are greyed out, with the way to allow them.
    private var automationNotice: some View {
        // Vertical stack: warning label, then the button that opens System Settings.
        VStack(alignment: .leading, spacing: 4) {
            // Warning text with a triangle icon; CompletionAvailability.help says how to allow it.
            Label("Sleep, Restart and Shut down are not available: macOS has not allowed MeedyaMuxer to control System "
                  + "Events. " + CompletionAvailability.help, systemImage: "exclamationmark.triangle")
                .font(.callout)
                // Let the text wrap to as many lines as it needs instead of being cut off.
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel("Sleep, Restart and Shut down are not available. " + CompletionAvailability.help)
            // Opens the Automation pane of Privacy & Security in System Settings.
            Button("Open Automation Settings…") {
                // URL(string:) returns nil for a bad string, so open only when it parsed.
                if let address = URL(string: AutomationStatus.settingsAddress) { NSWorkspace.shared.open(address) }
            }
        }
    }

    /// The page content: keep-awake, finish action, long-line mode and the install-location row.
    var body: some View {
        // Shared settings-page wrapper with the General title.
        SettingsPage(title: SettingsSection.general.title) {
            // Keep-awake switch; changing it tells AwakeKeeper at once so a running job is affected immediately.
            Toggle("Keep the Mac awake while processing", isOn: $keepAwake)
                // Run this when the value changes: ask AwakeKeeper to re-read the setting.
                .onChange(of: keepAwake) { _ in AwakeKeeper.shared.settingChanged() }
                .help("While a job runs the Mac does not go to sleep. The screen may still turn off. On by default.")
            // Explains what staying awake does and cannot prevent (shut down, forced restart, lid close on battery, power cut).
            SettingNote(summary: "While a job runs, the Mac does not go to sleep. The screen may still turn off.",
                        detail: "While a join, remux, export, save or other job is running, the Mac does not go to sleep, so the work "
                        + "finishes. The screen may still turn off and lock. An app cannot stop a shut down, restart or logout "
                        + "you ask for (MeedyaMuxer then stops the job and removes its working files first), a forced shut down, "
                        + "closing the lid of a Mac on battery, or a power cut. Keeping a Mac awake uses battery.")
            // Finish action picker: nothing, sleep, restart or shut down.
            Picker("When all queued jobs finish", selection: $whenFinished) {
                // One menu entry for every choice; Identifiable lets ForEach skip the id: argument.
                ForEach(CompletionChoice.allCases) { choice in
                    // Label may say a choice is unavailable when automation permission is denied; the tag is the stored raw value.
                    Text(CompletionAvailability.label(choice, automation.status)).tag(choice.rawValue)
                        // Grey out an unavailable choice, but never the one already stored, so the user can see what is set.
                        .disabled(!CompletionAvailability.isAvailable(choice, automation.status) && choice.rawValue != whenFinished)
                }
            }
            // VoiceOver hint explaining why choices are unavailable, empty when permission is fine.
            .accessibilityHint(automation.status == .denied ? "Sleep, Restart and Shut down are not available. " + CompletionAvailability.help : "")
            // Tooltip text.
            .help("What the Mac does after the whole queue has finished. Do nothing unless you choose otherwise.")
            // Show the warning block only when macOS refused the Automation permission.
            if automation.status == .denied { automationNotice }
            // Run the finish action even after failures; disabled while the action is "do nothing".
            Toggle("Also if some jobs failed", isOn: $alsoIfFailed).disabled(whenFinished == CompletionChoice.nothing.rawValue)
                .help("Off: the Mac is only put to sleep, restarted or shut down when every job succeeded. Never after Stop.")
            // Describes the countdown with a Cancel button and the cases where it never fires (stopped queue, unsaved edits).
            SettingNote(summary: "Off unless you choose it. You get a \(CompletionRules.seconds) second countdown with a Cancel button first.",
                        detail: "Off unless you choose it. After the whole queue has run, and only if every job succeeded (or the box "
                        + "above is ticked), you get a countdown of \(CompletionRules.seconds) seconds with a Cancel button, "
                        + "and then macOS is asked to sleep, restart or shut down; other apps are asked to save first and can "
                        + "cancel it. Never after a stopped queue, and never while a chapter or metadata change is unsaved. It "
                        + "also happens on battery. The first time, macOS asks whether MeedyaMuxer may control System Events "
                        + "(Privacy & Security, Automation); if you say no, nothing happens and the Run Log says why.")
            // Choose wrap or scroll-sideways for the MediaInfo, FFprobe and Measurements views.
            Picker("Long lines in the Properties text views", selection: $longLines) {
                // One entry per mode; the raw string is both the label and the stored value.
                ForEach(PropertiesLongLines.allCases, id: \.self) { Text($0.rawValue).tag($0.rawValue) }
            }
            .help("The MediaInfo, FFprobe and Measurements views of the Properties tab. Wrap is the default.")
            // Explains both modes and that Copy and Save always keep each line whole.
            SettingNote(summary: "Wrap is the default.", detail: "Wrap breaks a long line at spaces (and at \" / \" in encoder settings) and starts the next part under the "
                    + "value, so nothing is cut off. Scroll sideways keeps every line whole and adds a scroll bar. Copy and Save "
                    + "always keep each line whole. The same choice is in the Properties tab, beside View.")
            // Show a different install row depending on where this copy of the app lives.
            switch place {
            // Running from the top level of Applications: offer to move into the MeedyaSuite folder.
            case .applications:
                // Ask to move the app; the alert does the work, then check() refreshes where we live.
                Button("Move into Applications/MeedyaSuite…") {
                    // asked: true because the user clicked, so the "don't ask again" setting must not block it.
                    InstallAlerts.offerMove(asked: true)
                    // Re-read the app's location so the row updates after the move.
                    check()
                }
                // Explains the move and that the app works the same either way.
                SettingNote(summary: "Moves MeedyaMuxer into the MeedyaSuite folder in Applications and opens it again from there.",
                            detail: "Moves MeedyaMuxer into the MeedyaSuite folder in Applications, where the other MeedyaSuite apps "
                            + "go, and opens it again from there. It works the same either way.")
            // Running from somewhere else (a download or disk image): offer to install into the MeedyaSuite folder.
            case .copyFrom, .moveFrom:
                // Ask to install; works like the move button above.
                Button("Install into Applications/MeedyaSuite…") {
                    // Same call as above: an explicit click always asks.
                    InstallAlerts.offerMove(asked: true)
                    // Refresh the install-location row afterwards.
                    check()
                }
                // Explains the install.
                SettingNote(summary: "Puts MeedyaMuxer in the MeedyaSuite folder in Applications and opens it from there.")
            // Already in the MeedyaSuite folder: nothing to move, but offer a search for stray copies.
            case .suite:
                // Confirms the app is where it should be.
                SettingNote(summary: "MeedyaMuxer is in the MeedyaSuite folder in Applications.")
                // Search for other copies of the app and ask what to do with them.
                Button("Look for Other Copies…") {
                    // ignoringKept: true means a copy the user earlier chose to keep is reported again, because they asked explicitly.
                    InstallFlow.askAboutOtherCopies(here: Bundle.main.bundleURL, applications: InstallPlace.applications,
                                                    ignoringKept: true, store: UserDefaults.standard, system: .live,
                                                    questions: InstallAlerts())
                }
            // A development or unsigned build is never offered an install.
            case .development:
                // Says why no install button is shown.
                SettingNote(summary: "This copy is a development build, or is not a signed and notarised release, so it is not "
                            + "offered an install into Applications.")
            }
        }
        // When the page appears, work out where the app lives and refresh the automation permission status.
        .onAppear {
            // Set the install-location state.
            check()
            // Re-ask macOS whether System Events control is allowed (the user may have changed it in System Settings).
            automation.refresh()
        }
    }

    /// Re-reads where this copy of the app lives (Applications, the MeedyaSuite folder, elsewhere or a development build) into `place`.
    private func check() {
        // Classify the running bundle's location; system: .live uses the real file system.
        place = InstallPlace.place(of: Bundle.main.bundleURL, applications: InstallPlace.applications, system: .live)
    }
}

/// Stores opt-in defaults for source handling after a verified export.
private struct RemuxSettings: View {
    // Key: move the source file to the Trash after a verified export; off by default.
    static let trashSourceKey = "trashSourceAfterExportByDefault"
    /// Keep the data a copy cannot hold (teletext, ad markers, timed ID3) in a file beside it. On unless switched off.
    static let dataSidecarKey = "keepDataSidecar"
    /// Whether to write the "- data" transport stream file; true unless the user switched it off.
    static var keepsDataSidecar: Bool { UserDefaults.standard.object(forKey: dataSidecarKey) as? Bool ?? true }
    /// Put the index of every new MP4, M4A and MOV file in front of its media data (D-116). On unless switched off.
    static let webOptimisedKey = WebOptimisedSetting.key
    /// Whether new MP4, M4A and MOV files get their index moved to the front (D-116).
    static var makesWebOptimised: Bool { WebOptimisedSetting.isOn }
    // Web-optimised default on: the file can start playing over a network at once.
    @AppStorage(Self.webOptimisedKey) private var webOptimised = true
    // Trash-the-source default off so originals are never removed without opt-in.
    @AppStorage(Self.trashSourceKey) private var trashSource = false
    // Which picture shape an MKV declares when a recording switches between 4:3 and 16:9; "longest" is the default.
    @AppStorage(PictureShapeChoice.key) private var pictureShape = "longest"
    // Data sidecar default on: nothing is silently dropped.
    @AppStorage(Self.dataSidecarKey) private var dataSidecar = true
    // Whether a warning about only-cosmetic losses asks every time or just continues and lists them in the Run Log.
    @AppStorage(LossNotice.choiceKey) private var cosmeticChoice = LossNotice.askEveryTime

    var body: some View {
        // Shared settings-page wrapper with the Remuxing title.
        SettingsPage(title: SettingsSection.remuxing.title) {
            // Cosmetic-loss behaviour; the Binding coerces any unknown stored value back to "ask every time".
            Picker("When only cosmetic details would be lost", selection: Binding(
                // Read: only the two known values are shown.
                get: { cosmeticChoice == LossNotice.continueAndList ? LossNotice.continueAndList : LossNotice.askEveryTime },
                // Write: store the user's pick.
                set: { cosmeticChoice = $0 })) {
                // Safe default: the warning dialog appears.
                Text("Ask every time (default)").tag(LossNotice.askEveryTime)
                // Continue without asking; the Run Log records what was not kept.
                Text("Continue and list them in the Run Log").tag(LossNotice.continueAndList)
            }
            // Defines "cosmetic" (name, label or tag only) and says it never applies to playback-affecting losses.
            SettingNote(summary: "Cosmetic means only a name, label or tag changes. The warning is still shown.",
                        detail: "Cosmetic means only a name, label or tag changes. The picture, sound and subtitles stay exactly the "
                        + "same. This never applies to details that affect playback or cannot be recovered, nor to a job "
                        + "that moves or replaces the original. The file still shows the warning, and the Run Log lists "
                        + "what was not kept.")
            // Trash-the-source switch for new batches.
            Toggle("Move Source to Trash After Export", isOn: $trashSource)
            // Says it applies only after a verified export.
            SettingNote(summary: "Applies to new batches. The source goes to the Trash after a verified export.",
                        detail: "Applies to new batches. The app moves the source to Trash after it publishes a verified export. Same-format replacement has its own option.")
            // Web-optimised switch (moov atom before the media data, the "fast start" layout).
            Toggle("Make MP4 and MOV files web-optimised", isOn: $webOptimised)
            // Explains the extra pass, the free space needed and that edits follow the setting.
            SettingNote(summary: "Puts the file's index at the front so a player reading it over a network can start at once.",
                        detail: "Puts the index of every new MP4, M4A and MOV file at the front, so a player reading it over a network "
                        + "can start at once. It takes one extra pass over the file and needs about the file's size in free "
                        + "space; without room, the file is saved as it is and the Run Log says why. Saving an edit of an "
                        + "existing file (chapters, Metadata, track titles) follows this setting too, even if that means "
                        + "rewriting the file once; with it off, edits keep the layout. MKV files need no such step.")
            // Data sidecar switch.
            Toggle("Keep data a copy cannot hold in a file beside it", isOn: $dataSidecar)
            // Explains the "- data" file and that the programme guide becomes tags instead.
            SettingNote(summary: "Teletext, ad markers and other data tracks are saved in a separate file ending in \"- data\".",
                        detail: "Teletext, ad markers and other data tracks of a TV recording cannot go into MKV, MP4 or MOV. They "
                        + "are saved as the recording's own packets, copied unchanged, in a transport stream file named after the "
                        + "copy, ending in \"- data\". The programme guide is not kept this way; its details become tags. "
                        + "Switch this off to leave them out; the Run Log says so.")
            // Picture-shape policy for MKV: longest part, first part, or a part chosen per file.
            Picker("When a recording changes picture shape (MKV)", selection: Binding(
                // Read: validate the stored value against the known options.
                get: { PictureShapeChoice.setting(stored: pictureShape) },
                // Write the user's pick.
                set: { pictureShape = $0 })) {
                // One entry per policy, titled by PictureShapeChoice.title.
                ForEach(PictureShapeChoice.all, id: \.self) { Text(PictureShapeChoice.title($0)).tag($0) }
            }
            // Explains that MP4 and MOV keep every shape but MKV can state only one.
            SettingNote(summary: "MP4 and MOV keep every shape. MKV can state only one.",
                        detail: "A television recording can switch between 4:3 and 16:9. MP4 and MOV keep every shape. MKV can "
                        + "state only one: the part shown longest, the first part, or the one you pick for each file. "
                        + "The Run Log says where the other shape is shown.")
        }
    }
}

/// How sections that start between keyframes are started, for joins (docs/plans/exact-starts.md 4.11, D-050).
private struct JoiningSettings: View {
    // How a join starts a section between keyframes in MP4 and MOV: automatic, hidden lead-in, re-compression or keyframe.
    @AppStorage(StartChoice.mp4Key) private var mp4 = "automatic"
    // The same choice for MKV (only automatic or keyframe).
    @AppStorage(StartChoice.mkvKey) private var mkv = "automatic"
    // Whether a joined file is looked up in the catalogs; off by default.
    @AppStorage(JoinLookup.key) private var lookup = false

    var body: some View {
        // Shared settings-page wrapper with the Joining title.
        SettingsPage(title: SettingsSection.joining.title) {
            // Catalog lookup switch for joined files.
            Toggle("Look up catalog metadata for joined files", isOn: $lookup)
            // Says tags go into the joined file only and a failed lookup never stops the join.
            SettingNote(summary: "A joined file is looked up in the chosen catalogs; the tags go into the joined file only.",
                        detail: "When on, a joined file is looked up in the catalogs chosen under Catalogs and the tags are written into the joined file only (no sidecar files or artwork). A lookup that is not sure follows the Catalogs choice. A lookup that fails never stops the join.")
            // Start method for MP4/MOV; each tag is the string the worker expects.
            Picker("Exact starts in MP4 and MOV", selection: $mp4) {
                // Automatic: re-compress the few frames in between where lossless, otherwise hide a lead-in.
                Text("Automatic (Recommended)").tag("automatic")
                // Hidden lead-in: include frames before the start that players do not show (an edit list hides them).
                Text("Prefer hidden lead-in").tag("lead-in")
                // Re-compress the frames between the keyframe and the chosen start.
                Text("Prefer re-compression").tag("recompress")
                // Never cut between keyframes; the start moves to a keyframe.
                Text("Always start at a keyframe").tag("keyframe")
            }
            // Explains each method and the VLC caveat for hidden lead-in.
            SettingNote(summary: "A section can start on the exact frame you chose, even between keyframes.",
                        detail: "A join can start a section on the exact frame you chose, even between keyframes. Automatic "
                        + "re-compresses the few frames in between without any loss where it can, and otherwise hides a "
                        + "lead-in. A hidden lead-in changes nothing in the pictures and plays exactly in Apple's players "
                        + "and FFmpeg-based players, but VLC may show a frame of the hidden part. Re-compression plays "
                        + "exactly in more players, and is slower and larger. A method that cannot be used for a section "
                        + "gives way to the next, and the Run Log says so.")
            // Start method for MKV.
            Picker("Exact starts in MKV", selection: $mkv) {
                // Automatic: re-compress in between (HEVC video only).
                Text("Automatic (Recommended)").tag("automatic")
                // Keyframe-only start.
                Text("Always start at a keyframe").tag("keyframe")
            }
            // Says the choice applies to later work and can be overridden per section in the player.
            SettingNote(summary: "Applies to joins and trims started after you change it.",
                        detail: "In MKV a section between keyframes can be started exactly by re-compressing the frames in "
                        + "between, for HEVC video. Applies to joins started after you change it. You can also choose a "
                        + "method for one section in the player.")
        }
    }
}

/// Lets the user select which track roles receive generated names by default.
private struct TrackTitleSettings: View {
    // Rename video tracks default off.
    @AppStorage(TrackTitleDefaults.video) private var video = false
    // Rename audio tracks default off.
    @AppStorage(TrackTitleDefaults.audio) private var audio = false
    // Rename subtitle tracks default off.
    @AppStorage(TrackTitleDefaults.subtitle) private var subtitle = false

    var body: some View {
        // Shared settings-page wrapper with the Track Titles title.
        SettingsPage(title: SettingsSection.trackTitles.title) {
            // Video titles from resolution and HDR formats.
            Toggle("Rename video tracks", isOn: $video)
                .help("Use resolution and detected HDR formats for video titles.")
            // Audio titles from language, codec and channel layout.
            Toggle("Rename audio tracks", isOn: $audio)
                .help("Name main audio tracks by language, codec and channel layout. Keep contextual secondary titles.")
            // Subtitle titles from language and role.
            Toggle("Rename subtitle and caption tracks", isOn: $subtitle)
                .help("Name subtitles and captions by language and role, including SDH.")
            // Says saved presets keep their own choices.
            SettingNote(summary: "These defaults apply to new queues and custom advanced remuxes. Saved presets use their own choices.")
        }
    }
}

/// Settings, Chapters: the one setting of the chapter editor so far (D-127).
private struct ChapterSettings: View {
    // Automatically give pictureless chapters the first frame; off by default because it adds data and needs a video pass.
    @AppStorage(ChapterPictureSettings.automaticKey) private var automatic = false
    // Show pictures in the chapter list; on by default.
    @AppStorage(ChapterPictureSettings.showKey) private var show = true
    // Apply a typed time when the box loses the keyboard (D-237, #393).
    // Whether a typed chapter time is applied when the box loses keyboard focus, not only on Return.
    @AppStorage(TypedValueSetting.applyOnFocusLossKey) private var applyOnFocusLoss = TypedValueSetting.applyOnFocusLossDefault

    var body: some View {
        // Shared settings-page wrapper with the Chapters title.
        SettingsPage(title: SettingsSection.chapters.title) {
            // Apply-on-focus-loss switch (D-237, #393).
            Toggle("Apply a typed time when you click or tab away", isOn: $applyOnFocusLoss)
                .help("When on, a time you type in the chapter editor is applied as soon as you move to another box or chapter, as well as when you press Return. Escape always cancels the edit. On by default.")
            // Explains validation and what Escape and an off setting do.
            SettingNote(summary: "A typed time is applied when you leave the box, not only on Return.",
                        detail: "When on, a time typed in the chapter editor is applied when you click or tab to another box, or choose another chapter, as well as when you press Return. A time that is not valid is not applied and shows the same message as Return does. Escape cancels the edit and puts the old time back. When off, only Return applies it and moving away puts the old time back. The Start and End boxes of a join apply what you type as you type, so they do not need this.")
            // Automatic chapter pictures switch.
            Toggle("Give chapters without a picture the first frame of the chapter", isOn: $automatic)
                .help("When you save an MP4, MOV or M4V, each chapter with no picture gets the frame at its start. Off by default: it adds data to the file and needs a pass through the video.")
            // Whether the chapter list shows the thumbnails.
            Toggle("Show chapter pictures in the chapter list", isOn: $show)
            // Lists the formats that can and cannot hold chapter pictures.
            SettingNote(summary: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files.",
                        detail: "Chapter pictures are kept in MP4, M4A, M4B, MOV and MP3 files. MKV, WebM, FLAC and Ogg cannot hold them, and the app lists each picture it leaves out before saving.")
        }
    }
}

/// Settings, Pictures (D-129, D-131, D-133): the picture sizes can only be LOWERED from the owner's numbers (5000 and 2160
/// pixels on the longest side), the offer to remove black bars, and whether the place a picture was taken is kept.
private struct PictureLimitSettings: View {
    // Largest cover picture side in pixels; starts at the ceiling (5000) and can only be lowered.
    @AppStorage(PictureSettings.coverKey) private var cover = PictureSettings.coverCeiling
    // Largest chapter picture side in pixels; starts at 2160.
    @AppStorage(PictureSettings.chapterKey) private var chapter = PictureSettings.chapterCeiling
    // Whether to offer black-bar removal in a chapter's menu; on by default.
    @AppStorage(PictureSettings.barsKey) private var bars = true
    // Whether to keep GPS location in a picture; off by default for privacy.
    @AppStorage(PictureSettings.locationKey) private var location = false

    var body: some View {
        // Shared settings-page wrapper with the Pictures title.
        SettingsPage(title: SettingsSection.pictures.title) {
            // Stepper limited to floor...ceiling in steps of 100 pixels.
            Stepper(value: $cover, in: PictureSettings.coverFloor...PictureSettings.coverCeiling, step: 100) {
                Text("Largest cover picture: \(cover) pixels")
            }
            // Same for chapter pictures in steps of 80 pixels.
            Stepper(value: $chapter, in: PictureSettings.chapterFloor...PictureSettings.chapterCeiling, step: 80) {
                Text("Largest chapter picture: \(chapter) pixels")
            }
            // Explains that the limits only go down and exist to keep memory use bounded.
            SettingNote(summary: "The longest side of a picture the app makes is at most this many pixels. The numbers can only be made smaller.",
                        detail: "The longest side of a picture the app makes is at most this many pixels, and its shape is kept. The numbers "
                        + "start at their largest, \(PictureSettings.coverCeiling) for cover art and \(PictureSettings.chapterCeiling) for "
                        + "chapter pictures, and can only be made smaller: they keep reading a picture from running the Mac short of "
                        + "memory. Pictures that are already inside a file are copied as they are.")
            // Black-bar removal switch.
            Toggle("Offer to remove black bars from chapter pictures", isOn: $bars)
            // Says nothing is cropped unless the user confirms.
            SettingNote(summary: "Adds Remove Black Bars… to a chapter's menu. Nothing is cropped unless you choose Remove Bars.",
                        detail: "Adds Remove Black Bars… to a chapter's menu. It shows the picture before and after, and nothing is cropped "
                        + "unless you choose Remove Bars.")
            // Keep-location switch.
            Toggle("Keep the place a picture was taken", isOn: $location)
            // Says location and camera serial number are removed by default.
            SettingNote(summary: "Off by default. A picture normally loses its location (GPS) and the camera's serial number.",
                        detail: "Off by default. A picture you choose normally loses its location (GPS) and the camera's serial number, and "
                        + "nothing else in it changes. A picture that has to be converted never keeps them.")
        }
    }
}

// The product name shown in window titles, dialogs and the Run Log header.
private let appTitle = "MeedyaMuxer"

/// The bottom-right label (D-224): the version and the build number, as in the release tag and DMG name.
private let appVersion: String = {
    // The app's Info.plist as a dictionary; empty when it cannot be read.
    let info = Bundle.main.infoDictionary ?? [:]
    // The marketing version such as 0.24.0; "unknown" when missing.
    let version = info["CFBundleShortVersionString"] as? String ?? "unknown"
    // The build number (A18: one counter that only goes up); without it show just the version.
    guard let number = info["CFBundleVersion"] as? String else { return "v\(version)" }
    // Final label: version and build number as in the release tag and DMG name.
    return "v\(version) · build \(number)"
}()

/// The build date and time, kept for support: the Run Log header, reports and the label's tooltip (D-224).
private let appBuildTime: String? = Bundle.main.infoDictionary?["MacRemuxBuildID"] as? String

/// The version line for the Run Log header, reports and support: the label text plus the build date and time.
private let appVersionDetail: String = appBuildTime.map { "\(appVersion) (built \($0))" } ?? appVersion

/// Carries the resolved options for one file to the worker.
private struct RemuxJob: Encodable {
    // Path of the input file.
    let source: String
    /// The reserved output path is resolved before the job joins the queue.
    let destination: String
    // Keep subtitles and captions.
    let subtitles: Bool
    /// Stores only the CEA formats compatible with the selected source and output.
    let cea_formats: [Int]
    // Add AAC copies of audio tracks.
    let aac: Bool
    // Lossless codecs the worker may convert, by name.
    let lossless_codecs: [String]
    // ALAC source choices, a map of group id to the chosen source track number (see ALACSourceGroup).
    let alac_sources: [String: Int]
    // True when any audio track is added, converted or removed.
    let audio_changes: Bool
    // Track roles to rename (video, audio, subtitle).
    let titles: [String]
    // Whether the output is a package/export type rather than a plain remux; Reason not recorded here.
    let package: Bool
    // Replace an existing output file instead of choosing a new name.
    let overwrite: Bool
    // Move the source to the Trash after a verified export.
    let trash_source_after_export: Bool
    /// Recording and Matroska details the user agreed this output may leave behind.
    let accept_metadata_loss: [String]
    /// The same details in full, for the Run Log only. A worker without this field ignores it.
    let accept_losses: [LossItem]
    /// What to do for a track whose speakers ALAC cannot hold (D-109). A worker without this field ignores it.
    let speaker_fallback: String
    // Look up catalog metadata for this file.
    let lookup: Bool
    // Create trickplay (seek preview) images; the exact format is defined in the worker.
    let trickplay: Bool
    // Save artwork found by the catalog lookup.
    let catalog_artwork: Bool
    /// The Settings choice "Replace stereo Dolby Digital with AAC automatically" (#434). A worker without it ignores it.
    let replace_stereo_dolby: Bool
    /// Stores one operation record per eligible video stream.
    let hdr_streams: [HDRStreamJob]
    /// What the list showed about the file's tracks when the job was made, which the job must not treat as less
    /// protected than shown: tracks detected as Auro-3D, tracks not checked, and a file that could not be examined.
    let auro_detected: [Int]
    let auro_unchecked: [Int]
    let auro_unexamined: Bool
    /// The channels of a transport stream to save, by number. Nil saves every channel the file holds.
    let programmes: [Int]?
    /// Which picture shape an MKV declares for a recording that changes shape: "longest", "first" or "choose:N".
    let pictureShape: String
    /// Keep data tracks the output cannot hold in a transport stream file beside it.
    let dataSidecar: Bool
    /// The chapters the person edited for this output (docs/PROJECT_PLAN.md, chapter editor). Nil keeps the file's own.
    let chapters: ChapterDocument?
    /// An optional section to cut out first (D-154). Nil, and so absent from the job, keeps the whole file.
    let trim: TrimJob?
}

/// The section of one file a remux job cuts first (D-154). The details the person agreed to leave out travel with it, so
/// that the cut stage is held to exactly what the remux was.
private struct TrimJob: Encodable {
    // Start of the section, as text in the chosen unit.
    let start: String
    // End of the section, as text in the chosen unit.
    let end: String
    // The unit the start and end are written in (for example time or frames).
    let unit: String
    // Optional start method override; nil lets the worker decide.
    let method: String?
    // Short names of the losses the person agreed to.
    let acceptedLosses: [String]
    // The same losses in full, for the Run Log.
    let acceptedLossItems: [LossItem]
}

/// The file whose section is open in the trim player on the Remux tab.
private struct RemuxTrimTarget: Identifiable {
    // The clip the trim player is open on.
    let clip: JoinClip
    // Identifiable conformance: SwiftUI sheets need a stable id, taken from the clip.
    var id: UUID { clip.id }
}

/// Identifies the video stream and the exact HDR operations planned for it.
private struct HDRStreamJob: Encodable {
    // Index of the video stream in the file.
    let stream: Int
    // Which source to build Dolby Vision from ("hdr10plus" or "hdr10", worker names); nil for none.
    let generate_dolby_vision: String?
    // Remove Dolby Vision layers from this stream.
    let strip_dolby_vision: Bool
    // Remove HDR10+ dynamic metadata from this stream.
    let strip_hdr10plus: Bool
}

/// Holds editable HDR selections independently from the inspection that validates them.
private struct HDRChoices: Equatable {
    // Make Dolby Vision from HDR10+ metadata.
    var dolbyVisionFromHDR10Plus = false
    // Make Dolby Vision from plain HDR10.
    var dolbyVisionFromHDR10 = false
    // Strip Dolby Vision.
    var removeDolbyVision = false
    // Strip HDR10+.
    var removeHDR10Plus = false
}

/// Carries the worker’s per-video HDR summary, supported actions and blockers.
private struct VideoHDRInspection: Decodable {
    // Video stream index.
    let stream: Int
    // Track number as shown to the user.
    let track: Int
    // Human-readable HDR summary of the stream.
    let summary: String
    /// Contains worker-validated operation names, while reasons describes the unavailable ones.
    let eligible: Set<String>
    // For each unavailable operation, why it cannot be done.
    let reasons: [String: String]
}

/// Names the retained HDR format when the inspected tracks agree on the result.
private func dolbyVisionRemovalLabel(for videos: [VideoHDRInspection], alsoRemovingHDR10Plus: Bool) -> String {
    // Streams where Dolby Vision removal is allowed.
    let eligible = videos.filter { $0.eligible.contains("strip-dv") }
    // Nothing eligible: plain label.
    guard !eligible.isEmpty else { return "Remove Dolby Vision" }
    // HDR10+ also removed, or no stream could keep it: only the HDR10 base remains.
    if alsoRemovingHDR10Plus || eligible.allSatisfy({ !$0.eligible.contains("strip-hdr10plus") }) {
        // Label naming the retained HDR10 base layer.
        return "Remove Dolby Vision (Keep HDR10 Base)"
    }
    // Every eligible stream can keep HDR10+, so say so.
    if eligible.allSatisfy({ $0.eligible.contains("strip-hdr10plus") }) {
        // Label naming HDR10+ as retained.
        return "Remove Dolby Vision (Keep HDR10+)"
    }
    // Mixed results: generic label.
    return "Remove Dolby Vision"
}

/// File types and output formats.
private enum MediaTypes {
    /// Video files with every workflow: Remuxing with options, Joining and Metadata.
    static let video = ["mkv", "mp4", "m4v", "mov"]
    /// Television recordings (transport streams). Joining, Metadata and the trim player take these as well:
    /// Joining copies each into a temporary MKV first, and Metadata shows what they hold without changing them.
    static let television = ["ts", "m2ts", "mts", "m2t", "tp", "trp"]
    /// What Joining, Metadata and Properties open.
    static let fileTabs = video + television
    /// DVD and camcorder files (program streams). Only Joining takes these: each is copied into a temporary MKV first
    /// (#192). Metadata and Properties keep `fileTabs`.
    static let programStreams = ["vob", "mpg", "mpeg", "evo", "evob", "mod", "tod", "vro"]
    /// What Joining opens.
    static let joinTypes = fileTabs + programStreams
    /// Further video files and raw video streams, which Remuxing copies as they are.
    static let otherVideo = ["mk3d", "webm", "ogv", "mpg", "mpeg", "vob", "ts", "m2ts", "mts", "avi", "wmv", "asf",
                             "flv", "3gp", "3g2", "mxf", "m2t", "tp", "trp", "evo", "evob", "mod", "tod", "vro", "wtv", "f4v",
                             "divx", "dv", "nut", "ivf", "obu", "av1", "h264", "264", "avc", "h265", "265", "hevc", "m2v", "m1v"]
    // Audio-only extensions.
    static let audio = ["m4a", "m4b", "qta", "mka", "weba", "mp3", "mp2", "mpa", "aac", "ac3", "eac3", "ec3", "ac4",
                        "dts", "dtshd", "thd", "truehd", "mlp", "flac", "wav", "aif", "aiff", "caf", "wma", "ogg",
                        "oga", "opus", "vorbis", "tta", "w64", "rf64", "bwf"]
    // Every extension the Remux tab accepts.
    static let all = video + otherVideo + audio
    // Audio-only output formats offered when the source is audio or an audio export is chosen.
    static let audioOutputs = ["M4A", "MP3", "OGG", "FLAC"]
    /// The order formats are listed in, and tried in when one must be chosen.
    static let outputs = ["MP4", "MKV", "MOV", "WEBM"] + audioOutputs
}

/// Holds batch defaults or a file-specific override until a job is prepared.
private struct QueueOptions {
    // Output format name as shown in the picker; MP4 is the default.
    var format = "MP4"
    /// True when the chosen format is one of the audio-only outputs.
    var isAudio: Bool { MediaTypes.audioOutputs.contains(format) }
    // Starts from the Settings default, then can be changed per batch or per file.
    var includeSubtitles = SubtitleDefaults.keepsSubtitles
    // Starts ticked only if the Settings default asks for CEA-608 captions.
    var cea608 = SubtitleDefaults.captionFormats.contains(608)
    // Starts ticked only if the Settings default asks for CEA-708 captions.
    var cea708 = SubtitleDefaults.captionFormats.contains(708)
    // Add AAC copies of audio tracks; on by default.
    var aac = true {
        // Property observer: runs after every assignment to `aac`.
        didSet {
            // Turning AAC on from off also switches audio changes on, because an AAC copy is an audio change.
            if aac && !oldValue { audioChanges = true }
        }
    }
    // Also add an ALAC (Apple Lossless) companion track.
    var addALAC = false
    // Also add a FLAC companion track (not possible in MOV).
    var addFLAC = false
    // Allow audio parameter changes at all; the rules in OptionRules may switch this off for a given file.
    var audioChanges = true
    // Build the full output package (sidecars, tags, artwork) rather than just the media file.
    var package = true
    // Replace an existing same-format output instead of choosing a new name.
    var overwrite = true
    // Starts from the Settings default (off unless the user opted in).
    var trashSourceAfterExport = UserDefaults.standard.bool(forKey: RemuxSettings.trashSourceKey)
    // Look up catalog metadata for the file.
    var lookup = true
    // Create trickplay (seek preview) images when there is moving video.
    var trickplay = true
    // Save artwork found by the catalog lookup.
    var catalogArtwork = true
    /// Look Up Music (MusicBrainz) for an audio export. Ticked by default; the tick is only there to turn it off (#391, D-246).
    var musicLookup = true
    // Rename the video track; starts from the Settings default.
    var renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
    // Rename audio tracks; starts from the Settings default.
    var renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
    // Rename subtitle tracks; starts from the Settings default.
    var renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
    // HDR choices applying to every video track unless a track has its own entry.
    var hdr = HDRChoices()
    // Per-video-stream HDR choices keyed by stream index; take precedence over `hdr`.
    var hdrByStream: [Int: HDRChoices] = [:]
    /// The channels of a recording that holds several, by number. Nil saves them all. Set per file only.
    var programmes: Set<Int>? = nil
    /// What an MKV declares for this file when it changes picture shape: "longest", "first" or "choose:N". Nil
    /// follows the setting. Set per file only.
    var pictureShape: String? = nil
    /// What to do when ALAC cannot hold a track's speakers, for this file. Nil follows the setting. Per file only.
    var speakerFallback: String? = nil

    /// The choice that applies: this file's own, or the setting.
    var effectiveSpeakerFallback: String { speakerFallback ?? SpeakerFallback.setting() }

    /// The choices the pure option rules look at (OptionRules, #388), copied from the stored options. The stored options
    /// are never changed by the rules.
    func choice() -> OptionChoice {
        // Plain-value copy of the stored options: OptionRules is a pure function and never touches this struct.
        OptionChoice(format: format, keepSubtitles: includeSubtitles, cea608: cea608, cea708: cea708,
                     renameVideo: renameVideo, renameAudio: renameAudio, renameSubtitles: renameSubtitles,
                     aac: aac, audioChanges: audioChanges, addALAC: addALAC, addFLAC: addFLAC,
                     speakerFallback: effectiveSpeakerFallback, overwrite: overwrite,
                     trashSource: trashSourceAfterExport, package: package, lookup: lookup,
                     catalogArtwork: catalogArtwork, musicLookup: musicLookup, trickplay: trickplay)
    }

    /// A copy of these options with every on/off choice switched off that the rules say cannot change anything for this
    /// file (OptionRules.effective). This copy is what a job and the row summary are built from; the stored options keep
    /// the person's choice, which comes back into force for a file or format where it applies (#388).
    func effective(for info: QueueInspection, trimmed: Bool = false) -> QueueOptions {
        // Ask the pure rules which choices matter for this file; the trailing comments below say why each one is cleared.
        let sent = OptionRules.effective(choice(), facts: info.optionFacts(trimmed: trimmed)) // what is actually sent
        // Structs are value types, so this is an independent copy; the stored options stay untouched.
        var copy = self // the copy that is returned
        // Only ever switch a choice OFF (never on), so the didSet on `aac` cannot turn Allow AAC Parameter Changes back on.
        // The next lines only ever switch choices off (see the comment above), never on.
        if !sent.keepSubtitles { copy.includeSubtitles = false } // nothing to keep
        if !sent.cea608 { copy.cea608 = false } // no CEA-608 to add
        if !sent.cea708 { copy.cea708 = false } // no CEA-708 to add
        if !sent.renameVideo { copy.renameVideo = false } // no moving video
        if !sent.renameAudio { copy.renameAudio = false } // no audio
        if !sent.renameSubtitles { copy.renameSubtitles = false } // no subtitles, or Keep off
        if !sent.aac { copy.aac = false } // no AAC copy needed
        if !sent.audioChanges { copy.audioChanges = false } // no change to make
        if !sent.addALAC { copy.addALAC = false } // no ALAC copy
        if !sent.addFLAC { copy.addFLAC = false } // no FLAC copy
        if !sent.overwrite { copy.overwrite = false } // not a same-format, untrimmed file
        if !sent.trashSource { copy.trashSourceAfterExport = false } // trimmed, or already replaced
        if !sent.package { copy.package = false } // trimmed
        if !sent.lookup { copy.lookup = false } // needs the package
        if !sent.catalogArtwork { copy.catalogArtwork = false } // needs the lookup
        if !sent.musicLookup { copy.musicLookup = false } // not an audio output
        if !sent.trickplay { copy.trickplay = false } // no moving video, or no package
        // Return the adjusted copy used for the job and the row summary.
        return copy
    }

    /// Intersect requested HDR changes with each track’s verified eligibility.
    func hdrJobs(for info: QueueInspection) -> [HDRStreamJob] {
        // Walk each inspected video stream; compactMap drops the streams that need no HDR change (nil).
        info.videoHdr.compactMap { video in
            // Use this stream's own choices if set, otherwise the file-wide choices.
            let choices = hdrByStream[video.stream] ?? hdr
            // Generate Dolby Vision only if requested AND the worker says this stream is eligible; HDR10+ source wins over plain HDR10.
            let generate: String? = choices.dolbyVisionFromHDR10Plus && video.eligible.contains("dv-from-hdr10plus")
                ? "hdr10plus"
                : (choices.dolbyVisionFromHDR10 && video.eligible.contains("dv-from-hdr10") ? "hdr10" : nil)
            // Strip Dolby Vision only when not generating it (the two contradict) and the stream is eligible.
            let stripDolbyVision = generate == nil && choices.removeDolbyVision && video.eligible.contains("strip-dv")
            // Strip HDR10+ when requested and eligible.
            let stripHDR10Plus = choices.removeHDR10Plus && video.eligible.contains("strip-hdr10plus")
            // Nothing to do for this stream: return nil so compactMap leaves it out.
            guard generate != nil || stripDolbyVision || stripHDR10Plus else { return nil }
            // One operation record for the worker, with the verified choices.
            return HDRStreamJob(stream: video.stream, generate_dolby_vision: generate,
                                strip_dolby_vision: stripDolbyVision, strip_hdr10plus: stripHDR10Plus)
        }
    }

    /// Describe the HDR changes stored for this file, including retained formats.
    func hdrLabels(for info: QueueInspection) -> [String] {
        // Collected labels, without duplicates, in the order the jobs appear.
        var labels: [String] = []
        // One pass per stream that has an HDR operation.
        for job in hdrJobs(for: info) {
            // Labels for this stream.
            var parts: [String] = []
            // Dolby Vision profile 8.1 built from HDR10+ dynamic metadata.
            if job.generate_dolby_vision == "hdr10plus" { parts.append("DV 8.1 from HDR10+") }
            // Dolby Vision profile 8.1 built from plain HDR10.
            if job.generate_dolby_vision == "hdr10" { parts.append("DV 8.1 from HDR10") }
            // Both removed: only the HDR10 base layer remains.
            if job.strip_dolby_vision && job.strip_hdr10plus {
                // Combined label.
                parts.append("Remove Dolby Vision and HDR10+ (Keep HDR10 Base)")
            } else if job.strip_dolby_vision {
                // Only Dolby Vision removed: wording depends on what else the stream holds.
                // Label that names the retained format, judged from this one stream.
                parts.append(dolbyVisionRemovalLabel(for: info.videoHdr.filter { $0.stream == job.stream },
                                                    alsoRemovingHDR10Plus: false))
            } else if job.strip_hdr10plus {
                // Only HDR10+ removed.
                // HDR10+ label.
                parts.append("Remove HDR10+ Metadata")
            }
            // Add each label once even when several streams share it.
            for part in parts where !labels.contains(part) { labels.append(part) }
        }
        // The list shown in the row summary.
        return labels
    }

    /// Explain why a requested Dolby Vision generation will be skipped for this file.
    func skippedDolbyVisionNote(for info: QueueInspection) -> String? {
        // Judged by the rules, so a CEA choice that does not apply to this file no longer clashes with HDR (#388).
        // Use the effective options so a CEA choice that does not apply to this file is not counted.
        let applied = effective(for: info)
        // In MKV, CEA captions are embedded in the video stream, which is why Dolby Vision conversion is skipped when they are wanted.
        let embeddedCEA = format == "MKV" && applied.includeSubtitles && (applied.cea608 || applied.cea708)
        // One reason string per video stream whose requested conversion will not happen.
        let skipped = info.videoHdr.compactMap { video -> String? in
            // This stream's choices, or the file-wide ones.
            let choices = hdrByStream[video.stream] ?? hdr
            // The Dolby Vision conversions asked for, as (is-ticked, worker-name) pairs.
            let requested = [
                (choices.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"),
                (choices.dolbyVisionFromHDR10, "dv-from-hdr10"),
            // Keep ticked pairs and take their names; \.0 and \.1 are key paths to the tuple parts.
            ].filter(\.0).map(\.1)
            // Nothing requested for this stream: no note.
            guard !requested.isEmpty else { return nil }
            // At least one requested conversion is eligible, so it will run unless captions block it.
            if requested.contains(where: video.eligible.contains) {
                // Only the embedded-CEA clash is worth telling the user about.
                return embeddedCEA ? "This MKV job uses embedded CEA captions." : nil
            }
            // The worker's reason for the first requested conversion that is not available.
            let reason = requested.compactMap { video.reasons[$0] }.first
            // Shorten the worker's wording for the common case.
            if reason == "Already Dolby Vision." { return "Dolby Vision already present." }
            // Use the worker's reason, or a generic one when it gave none.
            return reason ?? "The source does not support the selected conversion."
        }
        // No skipped stream: no note at all.
        guard !skipped.isEmpty else { return nil }
        // Distinct reasons.
        let reasons = Set(skipped)
        // One shared reason is quoted; several different ones point to the per-track options.
        let detail = reasons.count == 1 ? skipped[0] : "See the per-track options for details."
        // Name the number of tracks only when there is more than one video track.
        let tracks = info.videoHdr.count > 1 ? " on \(skipped.count) video track(s)" : ""
        // Final one-line note.
        return "Add Dolby Vision skipped\(tracks). \(detail)"
    }

    /// Return the selected companion codecs supported by this container and source.
    func losslessCodecs(for capabilities: Set<String>) -> [String] {
        // MOV cannot hold FLAC; MKV and MP4 can.
        [(addALAC, "alac"), ((format == "MKV" || format == "MP4") && addFLAC, "flac")]
            // Keep a codec only if its box is ticked and the worker advertises a "companion-<codec>" capability.
            .compactMap { enabled, codec in
                enabled && capabilities.contains("companion-" + codec) ? codec : nil
            }
    }
}

/// Lists the eligible lossless donors for one language and audio role.
private struct ALACSourceGroup: Decodable, Identifiable {
    /// One selectable lossless source track.
    struct Track: Decodable, Identifiable {
        // Track number.
        let id: Int
        // Text shown in the menu.
        let label: String
    }

    // Group key: language plus role.
    let id: String
    // Group title.
    let label: String
    // The tracks the user may pick from.
    let choices: [Track]
}


/// Optional start and end times typed for one Joining clip.
private struct TrimTarget: Identifiable {
    // Which clip the trim player is for (Identifiable so a sheet can be driven by it).
    let id: UUID
}

/// A Start and an End typed or chosen for one section: one clip of the Joining list, or one file of the Remux list.
private struct ClipRange: Equatable {
    // Start text; empty means from the beginning.
    var start = ""
    // End text; empty means to the end.
    var end = ""
    /// How this section is asked to start: "" for what Settings say, or "lead-in", "recompress" or "keyframe".
    var method = ""
}

/// One audio track of a Joining clip that can be, or by its name already is, treated as Auro-3D.
private struct AuroTrack: Decodable, Identifiable {
    /// The track number as the worker counts it, from 0.
    let index: Int
    // Description of the track shown in the list.
    let label: String
    /// A lossless track the user may choose.
    let selectable: Bool
    /// Recognised from its name, so protected whatever the user chooses.
    let named: Bool

    // Identifiable: the track number identifies a row.
    var id: Int { index }

    /// Ask the worker for a clip's tracks. Nil means they could not be read.
    static func read(_ source: URL, script: URL) async -> [AuroTrack]? {
        // Run off the main actor so waiting for the worker never freezes the window.
        await Task.detached {
            // Foundation Process launches the Python worker as a child.
            let worker = Process()
            // The worker's standard output comes back through this pipe.
            let pipe = Pipe()
            // The system Python 3 is used so no user install is needed.
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            // -B: do not write .pyc files; -X faulthandler: print a traceback on a crash; then the script and its mode flag.
            worker.arguments = ["-B", "-X", "faulthandler", script.path, "--auro-tracks", source.path]
            // Start from this app's environment...
            var environment = ProcessInfo.processInfo.environment
            // ...and add the version line so the worker can put it in its own logs.
            environment["MEEDYA_APP_VERSION"] = appVersionDetail
            // Apply the environment.
            worker.environment = environment
            // Capture output.
            worker.standardOutput = pipe
            // Discard error output.
            worker.standardError = FileHandle.nullDevice
            do {
                // Start the process.
                try worker.run()
            } catch {
                // Could not start the worker: unknown tracks.
                return nil
            }
            // Close our copy of the write end so reading reaches end-of-file when the worker exits.
            try? pipe.fileHandleForWriting.close()
            // Read everything the worker printed (blocks until it closes its output).
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            // Reap the process so it does not linger.
            worker.waitUntilExit()
            // A non-zero exit means the worker failed: report unknown.
            guard worker.terminationStatus == 0 else { return nil }
            // Decode the JSON array; try? turns any decode error into nil.
            return try? JSONDecoder().decode([AuroTrack].self, from: data)
        }.value
    }
}

/// What examining one track's sound for Auro-3D found: "detected", "not found" or "not checked".
private struct AuroState: Decodable {
    // Track number.
    let index: Int
    // One of the three states in the doc line above.
    let state: String

    /// The worker that examines a file. Ending it also ends the media tool it is using.
    static func worker(_ source: URL, script: URL) -> (Process, Pipe) {
        // The child process (not yet started: the caller starts it so it can also stop it).
        let worker = Process()
        // Output pipe.
        let pipe = Pipe()
        // System Python 3.
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        // -B no .pyc files, -X faulthandler for crash tracebacks, --auro-detect asks for the detection mode.
        worker.arguments = ["-B", "-X", "faulthandler", script.path, "--auro-detect", source.path]
        // Copy the environment...
        var environment = ProcessInfo.processInfo.environment
        // ...and pass the app version to the worker.
        environment["MEEDYA_APP_VERSION"] = appVersionDetail
        // Apply it.
        worker.environment = environment
        // Capture output.
        worker.standardOutput = pipe
        // Discard errors.
        worker.standardError = FileHandle.nullDevice
        // Hand back both so the caller can start, wait for and stop the worker.
        return (worker, pipe)
    }

    /// Wait for a started worker. Nil means the file could not be examined.
    static func results(_ worker: Process, _ pipe: Pipe) async -> [Int: String]? {
        // Off the main actor, so waiting does not block the UI.
        await Task.detached {
            // Read all output.
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            // Wait for exit.
            worker.waitUntilExit()
            // Fail with nil if the worker failed or printed JSON that does not decode.
            guard worker.terminationStatus == 0,
                  let states = try? JSONDecoder().decode([AuroState].self, from: data) else { return nil }
            // Build a track-number to state map; uniquingKeysWith keeps the first if a number repeats, so duplicates cannot crash.
            return Dictionary(states.map { ($0.index, $0.state) }, uniquingKeysWith: { first, _ in first })
        }.value
    }
}

/// The worker's comparison of the Joining clips.
private struct JoinCheck: Decodable {
    /// One way the worker offers to reconcile clips whose audio differs.
    struct Option: Decodable {
        // Index of the clip used as the reference.
        let reference: Int
        // Radio button title.
        let title: String
        // One-line summary.
        let summary: String
        // Label for the action button when this option is selected.
        let button: String
        // Longer explanation.
        let detail: String
        // True for the option the worker recommends.
        let recommended: Bool
    }

    /// The suggested track pairing, sent when clips do not hold one obvious partner for every track.
    struct Pairing: Decodable {
        struct Choice: Decodable {
            let index: Int
            let label: String
        }
        struct Cell: Decodable {
            let selected: Int
            let choices: [Choice]
        }
        struct Row: Decodable {
            let type: String
            let label: String
            let template: [Int]
            let cells: [Cell]
        }

        // Clip names across the top of the pairing table.
        let clips: [String]
        // One row per track type and label.
        let rows: [Row]
    }

    // True when the clips can be joined without asking anything.
    let ready: Bool
    // Plain-English list of what differs.
    let differences: [String]
    // Choices to offer when clips differ.
    let options: [Option]
    // Suggested track pairing, when needed.
    let pairing: Pairing?
    // Whether the app must ask what to do about speaker layouts.
    let askSpeakers: Bool?
    /// What one clip's chosen start will do. The join reads the whole video and has the last word.
    struct Start: Decodable {
        let clip: Int
        let frame: Int?
        let method: String?
        let frames: Int?
        let extraBytes: Int64?
        let message: String
        /// An exact start was expected and cannot be made, so the app asks before joining from the keyframe (D-144).
        let ask: Bool?
    }

    /// The free space the join needs where it will be saved, and the sentence that says so (D-142). Sizes in bytes.
    struct Space: Decodable {
        let needed: Int64
        let free: Int64
        let finished: Int64
        let enough: Bool
        let message: String
    }

    // Free-space check, absent from an older worker.
    let space: Space?
    // Plain-English notices.
    let notices: [String]?
    /// Every detail the joined file would not keep, as items (D-113). Absent from an older worker, which sends only
    /// `notices`.
    let losses: Lenient<[LossItem]>?
    /// The other join formats that keep every detail of these clips. Absent from an older worker: nothing is said.
    let keepsAll: [String]?
    // Extra information lines.
    let information: [String]?
    // Per-clip start plans.
    let starts: [Start]?
    /// For each clip, the tracks the comparison detected as Auro-3D and those it could not check.
    let auroDetected: [[Int]]?
    let auroUnchecked: [[Int]]?
}

/// One radio button per audio choice, with an action button that names the selected one.
@MainActor
private final class ConversionPrompt: NSObject {
    // The AppKit alert window that holds the radios.
    let alert = NSAlert()
    // The options the user chooses between.
    private let choices: [JoinCheck.Option]
    // One radio button per option, in the same order.
    private var radios: [NSButton] = []
    // The alert's action button, retitled to name the selected option.
    private var action = NSButton()

    /// The option whose radio is on; falls back to the first when none is on.
    var selected: JoinCheck.Option { choices[radios.firstIndex { $0.state == .on } ?? 0] }

    init(_ choices: [JoinCheck.Option]) {
        // Keep the options.
        self.choices = choices
        // NSObject must be initialised before `self` can be used.
        super.init()
        // Width of the alert's accessory view in points.
        let width: CGFloat = 460
        // Vertical stack that holds the radios and their details.
        let stack = NSStackView()
        // Stack from top to bottom.
        stack.orientation = .vertical
        // Left-align the rows.
        stack.alignment = .leading
        // Small gap between rows.
        stack.spacing = 4
        // One radio button per option.
        for choice in choices {
            // A radio with the option's title, plus "(Recommended)" when the worker recommends it.
            let radio = NSButton(radioButtonWithTitle: choice.title + (choice.recommended ? "  (Recommended)" : ""),
                                 target: self, action: #selector(choose))
            // Bold title so the option name stands out from its grey detail text below.
            radio.font = .boldSystemFont(ofSize: NSFont.systemFontSize)
            // Allow long titles to wrap onto more lines.
            radio.lineBreakMode = .byWordWrapping
            // The button's cell must also be told to wrap, otherwise the title is clipped.
            radio.cell?.wraps = true
            // Fix the width so Auto Layout wraps the text instead of widening the alert.
            radio.widthAnchor.constraint(equalToConstant: width).isActive = true
            // Remember the radio so `selected` can find which one is on.
            radios.append(radio)
            // A wrapping, non-editable label with the option's summary and detail.
            let text = NSTextField(wrappingLabelWithString: choice.summary + "\n" + choice.detail)
            // Smaller type for the explanation.
            text.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
            // Grey, so the explanation reads as secondary.
            text.textColor = .secondaryLabelColor
            // Wrap width: a little narrower than the radio, to leave room for the indent.
            text.preferredMaxLayoutWidth = width - 22
            // Pin the label to that width.
            text.widthAnchor.constraint(equalToConstant: width - 22).isActive = true
            // Wrap the label in its own stack so it can carry an indent.
            let indented = NSStackView(views: [text])
            // Indent 22 points (under the radio's label, not its circle) and leave 12 points below before the next option.
            indented.edgeInsets = NSEdgeInsets(top: 0, left: 22, bottom: 12, right: 0)
            // Radio buttons act as one group only when they share a superview.
            // Add the radio to the stack.
            stack.addArrangedSubview(radio)
            // Add its explanation under it.
            stack.addArrangedSubview(indented)
        }
        // NSAlert needs an explicit size for an accessory view: use the size the content wants.
        stack.setFrameSize(stack.fittingSize)
        // Pre-select the first option.
        radios.first?.state = .on
        // Alert headline.
        alert.messageText = "Choose how to join the audio"
        // Reassurance: pictures are unchanged and originals are never modified.
        alert.informativeText = "The audio formats differ. Converting them changes no picture, and your original files "
            + "are not changed."
        // Show the radios inside the alert.
        alert.accessoryView = stack
        // Add the first (default) button, with a blank title that choose() fills in.
        action = alert.addButton(withTitle: "")
        // Cancel button; "\u{1b}" is the Escape key, so Escape cancels.
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        // Set the action button's title and Return-key behaviour for the initial selection.
        choose()
    }

    /// Target of every radio button (and called once from init): retitles the action button to name the selected option and gives Return only to the recommended one.
    @objc private func choose() {
        // Name the chosen option on the button, so the user sees what will happen.
        action.title = selected.button
        // Return approves only the least-loss choice.
        // "\r" is Return: only the least-loss option may be approved by Return.
        action.keyEquivalent = selected.recommended ? "\r" : ""
        // Re-lay out the alert, because the button title length may have changed.
        alert.layout()
    }
}

/// One picture shape of a recording that changes shape, counted from 1 in order of first appearance.
private struct ShapeChoice: Decodable, Identifiable {
    // 1-based number of the shape in order of first appearance.
    let number: Int
    // Description such as "16:9".
    let name: String
    // Where in the recording this shape is shown.
    let times: String
    // Identifiable: the number identifies the row.
    var id: Int { number }
}

/// One channel of a transport stream that holds several.
private struct ProgrammeChoice: Decodable, Identifiable {
    // Channel (programme) number in the transport stream.
    let number: Int
    // Channel name from the stream's service information.
    let name: String
    // Identifiable by channel number.
    var id: Int { number }
}

/// Decodes the worker’s safe options and blockers for a source file.
private struct QueueInspection: Decodable {
    // Capability words from the worker, such as "companion-flac" or "tool-dovi_tool".
    let capabilities: Set<String>
    // For each output format: a map from "keep"/"omit" subtitles to the reason that format is blocked (absent when it works).
    let formatErrors: [String: [String: String]]
    // Source container name.
    let container: String
    // Plain-English track descriptions.
    let tracks: [String]
    // Groups of lossless tracks eligible as ALAC donors.
    let alacSourceGroups: [ALACSourceGroup]?
    // Per-video HDR inspection.
    let videoHdr: [VideoHDRInspection]
    /// What each audio output would not carry over.
    let leftOut: [String: [String]]?
    /// Formats that macOS writes as a complete copy, for files with Apple spatial audio.
    let appleCopy: [String]?

    /// Formats written as a plain copy of the tracks.
    let plainFormats: [String]?
    /// Why a format takes no track options.
    let copyNote: String?
    /// For each format, the recording or Matroska details it would not keep.
    let detailLoss: [String: [String]]?
    /// The same details as items with a value, an effect and a severity (D-113). Absent from an older worker.
    let lossItems: Lenient<[String: [LossItem]]>?
    /// What each lossless track gets as a companion, per output format (D-109). Absent from an older worker.
    let companionPlans: Lenient<[String: CompanionContainerPlans]>?
    /// The channels of a recording that holds several, each saved as its own file. Empty or absent for other files.
    let programmes: [ProgrammeChoice]?
    /// The picture shapes of a recording that changes shape, with where each is shown. Empty or absent otherwise.
    let pictureShapes: [ShapeChoice]?
    /// The same inspection read for the option rules (OptionRules, #388). Not part of the worker's JSON: the app fills it
    /// in right after decoding, so it is nil only for an inspection built some other way.
    var facts: OptionFacts? = nil

    /// What the option rules need to know about this file, with whether the file is trimmed in the queue (app state).
    func optionFacts(trimmed: Bool) -> OptionFacts {
        // When the second decoding failed, fall back to the few fields the app already holds.
        // Use the second decoding if it worked, else a minimal set from fields already held.
        var found = facts ?? OptionFacts(capabilities: capabilities, container: container)
        // Trim state is app state, not worker data.
        found.trimmed = trimmed // the trim is not in the worker's data
        // The MusicBrainz tick is a setting, not worker data.
        found.musicBrainzOn = CatalogChoices.musicBrainzOn(in: UserDefaults.standard) // the Settings tick, not worker data
        // The facts the option rules need.
        return found
    }

    /// The details this file would not keep in a format. An older worker gives plain names, read as items.
    func lossItems(for format: String) -> [LossItem] {
        // Prefer the full items, falling back to the older plain names.
        LossNotice.items(for: format, lossItems: lossItems?.value, detailLoss: detailLoss)
    }

    /// What the lossless companions of this file come to with these options, or nil when the worker gave no plan.
    func companionOutcomes(for options: QueueOptions) -> [CompanionOutcome]? {
        // MOV never gets a FLAC copy, but a file asked for one still shows the plan's reason, not "not available".
        // FLAC wanted if it is ticked and possible, or if MOV was asked for it (MOV shows the plan's reason instead).
        let wantFLAC = options.losslessCodecs(for: capabilities).contains("flac")
            || (options.format == "MOV" && options.addFLAC && capabilities.contains("companion-flac"))
        // ALAC wanted if ticked and the worker allows it.
        let wantALAC = options.losslessCodecs(for: capabilities).contains("alac")
        // Build the rows from the plan for this format.
        return CompanionRows.outcomes(companionPlans?.value?[options.format], wantALAC: wantALAC, wantFLAC: wantFLAC,
                                      fallback: options.effectiveSpeakerFallback)
    }

    /// True when this format is written as a complete copy of the tracks (an Apple spatial-audio copy or a plain copy), so no track options apply.
    func copiesWhole(_ format: String) -> Bool {
        // Either list containing the format means a whole copy; a missing list counts as no.
        (appleCopy?.contains(format) ?? false) || (plainFormats?.contains(format) ?? false)
    }

    /// The output formats this file can have with these subtitle choices.
    func formats(for options: QueueOptions) -> [String] {
        // Keep formats the worker listed and that have no blocker with the current subtitle choice.
        MediaTypes.outputs.filter { format in
            // Copy of the options (value type)...
            var choice = options
            // ...tested as if this format were chosen.
            choice.format = format
            // Formats missing from formatErrors are unavailable.
            return formatErrors[format] != nil && blocker(for: choice) == nil
        }
    }

    /// Return the current container blocker, allowing subtitle retention to change eligibility.
    func blocker(for options: QueueOptions) -> String? {
        // Look up the reason by format, then by whether subtitles are kept ("keep") or omitted ("omit"); nil means no blocker.
        formatErrors[options.format]?[options.includeSubtitles ? "keep" : "omit"]
    }
}

/// Shows independent HDR operations and explains disabled choices.
private struct HDRToggles: View {
    // HDR choices owned by the parent view.
    @Binding var choices: HDRChoices
    // Whether an operation (by worker name) is eligible.
    let available: (String) -> Bool
    // Why an operation is unavailable, or nil.
    let reason: (String) -> String?
    // Inspected videos, used for the removal label.
    let videos: [VideoHDRInspection]
    // When true, ticks for unavailable operations are hidden rather than shown.
    var showsApplicableChecksOnly = false
    /// A short line to show under a toggle (the Batch Defaults panel, #388). Nil shows no lines.
    var caption: ((String) -> String?)? = nil

    /// Bind a toggle without carrying an inapplicable selection into the per-track display.
    private func checked(_ key: WritableKeyPath<HDRChoices, Bool>, _ action: String) -> Binding<Bool> {
        // Read: show ticked only when applicable (if that mode is on). Write: store directly.
        Binding(get: { choices[keyPath: key] && (!showsApplicableChecksOnly || available(action)) },
                set: { choices[keyPath: key] = $0 })
    }

    /// The line under one toggle, when the caller gave one for it.
    @ViewBuilder private func line(_ action: String) -> some View {
        // Only draw a line when the caller supplied text.
        if let text = caption?(action) {
            // Small grey text, wrapping, indented under the toggle label.
            Text(text).font(.caption).foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true).padding(.leading, 20)
        }
    }

    /// Four independent toggles: Dolby Vision from HDR10+, from HDR10, remove Dolby Vision, remove HDR10+.
    var body: some View {
        // Stack the toggles and their optional captions.
        VStack(alignment: .leading, spacing: 5) {
            // Build DV profile 8.1 from HDR10+ dynamic metadata, keeping HDR10+; needs the dovi_tool and hdr10plus_tool programs.
            Toggle("Add Dolby Vision 8.1 from HDR10+", isOn: checked(\.dolbyVisionFromHDR10Plus, "dv-from-hdr10plus"))
                .disabled(!available("dv-from-hdr10plus"))
                .help(reason("dv-from-hdr10plus") ?? "Generate Dolby Vision Profile 8.1 metadata from HDR10+ and keep HDR10+. The video is not re-encoded. Needs dovi_tool and hdr10plus_tool.")
            // Optional caption for the toggle above.
            line("dv-from-hdr10plus")
            // Build DV 8.1 from static HDR10 values; needs dovi_tool.
            Toggle("Add Dolby Vision 8.1 from HDR10", isOn: checked(\.dolbyVisionFromHDR10, "dv-from-hdr10"))
                .disabled(!available("dv-from-hdr10"))
                .help(reason("dv-from-hdr10") ?? "Generate Dolby Vision Profile 8.1 metadata from static HDR10 values. The video is not re-encoded. Needs dovi_tool.")
            // Optional caption.
            line("dv-from-hdr10")
            // Remove Dolby Vision; the title tells what stays. Profile 7 enhancement layers are discarded.
            Toggle(dolbyVisionRemovalLabel(for: videos, alsoRemovingHDR10Plus: choices.removeHDR10Plus),
                   isOn: checked(\.removeDolbyVision, "strip-dv"))
                .disabled(!available("strip-dv"))
                .help(reason("strip-dv") ?? "Keeps the HDR10 base and any HDR10+ metadata. To keep only the HDR10 base, also select Remove HDR10+ Metadata. Dolby Vision Profile 7 enhancement layers are discarded.")
            // Optional caption.
            line("strip-dv")
            // Strip HDR10+ dynamic metadata.
            Toggle("Remove HDR10+ Metadata", isOn: checked(\.removeHDR10Plus, "strip-hdr10plus"))
                .disabled(!available("strip-hdr10plus"))
                .help(reason("strip-hdr10plus") ?? "Keeps the HDR10 base and any Dolby Vision metadata unless you also select Remove Dolby Vision.")
            // Optional caption.
            line("strip-hdr10plus")
        }
    }
}

/// The per-file judge for the option rules: what the panel shows for one option of one file (#388). A caption and a tooltip
/// are given only when the rules have text for them; a note shows only when `Applicability.text` is non-nil.
private func fileJudge(_ options: QueueOptions, _ facts: OptionFacts) -> (RemuxOption) -> BatchApplicability {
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
private struct QueueOptionControls: View {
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

    /// True when a requested Dolby Vision conversion needs dovi_tool (and hdr10plus_tool for the HDR10+ route) and one is not installed; drives the missing-tools note.
    private var hdrToolsMissing: Bool {
        // HDR10+ route: needs both tools.
        (mediaTypes.contains("hdr-dv-from-hdr10plus")
            && !(mediaTypes.contains("tool-dovi_tool") && mediaTypes.contains("tool-hdr10plus_tool")))
            // HDR10 route: needs dovi_tool only.
            || (mediaTypes.contains("hdr-dv-from-hdr10") && !mediaTypes.contains("tool-dovi_tool"))
    }

    /// A checkbox bound to one on/off choice, disabled and unticked (but never changed) when the rules say it cannot apply.
    /// The caption under it appears only when the rules have text for it.
    @ViewBuilder private func option(_ title: String, _ key: WritableKeyPath<QueueOptions, Bool>, _ rule: RemuxOption,
                                     help: String, indented: Bool = false) -> some View {
        let answer = judge(rule) // what the rules say for this option
        // Toggle plus optional caption.
        VStack(alignment: .leading, spacing: 2) {
            // Read: the stored choice, shown unticked while the option cannot apply. Write: only the person's own click.
            Toggle(title, isOn: Binding(get: { options[keyPath: key] && answer.enabled },
                                        set: { options[keyPath: key] = $0 }))
                // The reason is the tooltip while the option is greyed; otherwise the ordinary help.
                .help(answer.tooltip ?? help)
                // Greyed when the rules say nothing can change; the stored choice is not touched.
                .disabled(!answer.enabled)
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

    /// A segmented picker for the output format.
    private var formatPicker: some View {
        // Label and picker in a row.
        HStack {
            // Visible label (the picker's own label is hidden below).
            Text("Format")
            // Segmented format chooser bound straight to the options.
            Picker("Format", selection: $options.format) {
                // The current choice stays visible even when a file cannot have it, so the reason can be shown.
                ForEach(MediaTypes.outputs.filter { formats.contains($0) || $0 == options.format }, id: \.self) {
                    // Each segment's label equals its stored value.
                    Text($0).tag($0)
                }
            }
            // Hide the picker's own title (the Text above is used).
            .labelsHidden()
            // Segmented control look.
            .pickerStyle(.segmented)
            // Use the natural width.
            .fixedSize()
            // Tooltip: only formats that can hold the tracks without re-encoding are offered.
            .help("Only formats that can hold these tracks without re-encoding are offered.")
        }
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
                option("Look Up Music (MusicBrainz)", \.musicLookup, .musicLookup,
                       help: "Search MusicBrainz for this song or album and add its tags and cover picture. Only the artist, title and album from the file's tags or its name are sent. A song that is not a clear match is left as it is.")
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
        // The two caption checkboxes side by side.
        HStack(spacing: 12) {
            // CEA-608: shown unticked and greyed when the rules say it cannot add anything for this file.
            Toggle(mkv ? "Embed CEA-608" : "Add CEA-608 Track",
                   isOn: Binding(get: { options.cea608 && first.enabled }, set: { options.cea608 = $0 }))
                .disabled(!first.enabled)
                .help(first.tooltip ?? (mkv
                      ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                      : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer."))
            // CEA-708: judged on its own, so a file with English 608 only can still be offered 708.
            Toggle(mkv ? "Embed CEA-708" : "Add CEA-708 Track",
                   isOn: Binding(get: { options.cea708 && second.enabled }, set: { options.cea708 = $0 }))
                .disabled(!second.enabled)
                .help(second.tooltip ?? (mkv
                      ? "Generate captions from text subtitles and write them into the copied video. Existing captions are protected."
                      : "Create separate MP4 or MOV caption tracks from eligible subtitles. Requires GStreamer."))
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

    /// The video layout: format and subtitle choices on the left, audio, HDR and sidecar choices on the right.
    private var videoControls: some View {
        // Two columns side by side: subtitles/names/HDR on the left, audio companions and packaging on the right.
        HStack(alignment: .top, spacing: 24) {
            // Left column.
            VStack(alignment: .leading, spacing: 5) {
                // Output format chooser at the top of the left column.
                formatPicker
                // Rename video tracks from resolution and HDR format.
                option("Rename Video Tracks", \.renameVideo, .renameVideo,
                       help: "Use resolution and detected HDR formats for video titles.")
                // Rename main audio tracks; keeps contextual secondary titles.
                option("Rename Audio Tracks", \.renameAudio, .renameAudio,
                       help: "Name main audio tracks by language, codec and layout. Keep contextual secondary titles.")
                // Rename subtitle and caption tracks from language, codec and role.
                option("Rename Subtitle and Caption Tracks", \.renameSubtitles, .renameSubtitles,
                       help: "Name subtitles and captions by language, codec and role.")
                // Keep subtitle and caption tracks (text is converted for MP4/MOV; bitmap subtitles are kept as sidecars).
                option("Keep Subtitles and Captions", \.includeSubtitles, .keepSubtitles,
                       help: "Copy supported subtitle and caption tracks, convert text for MP4 or MOV and retain bitmap sidecars. Captions embedded in copied video stay with the video.")
                // CEA-608 and CEA-708 caption checkboxes.
                captionControls
                // HDR section, hidden for callers that do not offer it.
                if showsHDR {
                    // Section heading: HDR changes never re-encode the picture.
                    Text("Video HDR (copied video, no re-encode)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.top, 4)
                    // The four HDR toggles; each is judged by the same rules as the other options.
                    HDRToggles(choices: $options.hdr,
                               available: { judge(.hdr($0)).enabled },
                               reason: { judge(.hdr($0)).tooltip }, videos: hdrVideos,
                               showsApplicableChecksOnly: true,
                               caption: { judge(.hdr($0)).caption })
                    // Warn when a requested conversion needs a helper program that is not installed.
                    if hdrToolsMissing {
                        // Says the tools are offered for install on a single job and skipped in queued runs.
                        Text("dovi_tool and hdr10plus_tool are offered for install when a single job runs. Queued runs skip conversions whose tools are missing.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            // Right column.
            VStack(alignment: .leading, spacing: 5) {
                // Add an AAC copy of one compatible source per language and role; originals are kept.
                option("Add AAC Companions When Needed", \.aac, .aac,
                       help: "Pick one compatible AAC source per language and audio role. Prefer more channels, then lossless. Original tracks are kept.")
                // Allow sample-rate reduction, reduced encoder input precision or speaker relabelling for the AAC copy; indented as a child of the AAC option.
                option("Allow AAC Parameter Changes", \.audioChanges, .audioChanges,
                       help: "Allow lower sample rate, reduced encoder input precision or speaker relabelling. Use Advanced to approve a downmix.",
                       indented: true)
                // Add an ALAC (Apple Lossless) copy of an eligible lossless track.
                option("Add ALAC Companions", \.addALAC, .alac,
                       help: "Add ALAC from eligible lossless audio and keep the original track.")
                // FLAC row appears only for formats that can hold it, plus MOV when the worker advertises FLAC (shown greyed with the reason).
                if options.format == "MKV" || options.format == "MP4" || (options.format == "MOV" && mediaTypes.contains("companion-flac")) {
                    // MOV is shown greyed with the rules' reason (it cannot hold FLAC); other formats hide the row.
                    option("Add FLAC Companions", \.addFLAC, .flac,
                           help: "Add FLAC from eligible lossless audio and keep the original track.")
                }
                // Replace the original: the output is verified first, then the old file goes to the Trash and the output takes its name.
                option("Replace Same-Format Sources (Move Originals to Trash)", \.overwrite, .replaceSources,
                       help: "Verify same-container output before moving the original to Trash and saving under the original name.")
                // Trash the original after the output and sidecars are verified.
                option("Move Source to Trash After Export", \.trashSourceAfterExport, .trashSource,
                       help: "For new copies, move the original to Trash only after the output and any sidecars are verified and saved.")
                // Package: native tags plus library sidecar files beside the output (MKV tagging needs MKVToolNix).
                option("Save Tagged Media and Sidecars", \.package, .package,
                       help: "Embed native tags and save library files beside the output. MKV tagging requires MKVToolNix.")
                // Group of options that depend on the package, indented as a block.
                VStack(alignment: .leading, spacing: 5) {
                    // Search a provider and review its matches before applying one.
                    option("Look Up Catalog Metadata", \.lookup, .lookup,
                           help: "Search a provider and review its matches before applying one.")
                    // Download artwork from the selected match.
                    option("Download Catalog Artwork", \.catalogArtwork, .catalogArtwork,
                           help: "Download available artwork from the selected catalog match.")
                    // Create JPEG preview images used for seeking in Jellyfin (HDR is tone mapped).
                    option("Generate Jellyfin Trickplay", \.trickplay, .trickplay,
                           help: "Create SDR JPEG previews for seeking in Jellyfin, including tone mapping compatible HDR video.")
                }
                .padding(.leading, 16)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .toggleStyle(.checkbox)
    }
}

/// Formats worker failures and keeps longer reports in a diagnostic log.
private enum WorkerDiagnostics {
    // ~/Library/Logs/MacRemuxHelper: where long worker reports are saved.
    static let folder = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/MacRemuxHelper", isDirectory: true)

    /// Distinguish a signal from a nonzero process exit when reporting a worker failure.
    static func termination(_ worker: Process) -> String {
        // The worker was killed by a signal (crash, kill) rather than exiting by itself.
        if worker.terminationReason == .uncaughtSignal {
            // For a signal, the status holds the signal number.
            let number = worker.terminationStatus
            // strsignal gives a C string such as "Segmentation fault"; nil becomes "Unknown signal".
            let name = strsignal(number).map { String(cString: $0) } ?? "Unknown signal"
            // Message naming the signal.
            return "Worker terminated by signal \(number) (\(name))."
        }
        // Normal exit with a non-zero code.
        return "Worker exited with status \(worker.terminationStatus)."
    }

    /// Turn a platform error into a concise reason for the Run Log.
    static func reason(_ error: Error) -> String {
        // Bridge to NSError to read its domain and numeric code.
        let error = error as NSError
        // One line such as "NSCocoaErrorDomain code 4: ...".
        return "\(error.domain) code \(error.code): \(error.localizedDescription)"
    }

    /// Record detailed worker output and return a short reference for the app transcript.
    static func record(_ operation: String, reason: String, output: String = "") -> String {
        // One-line summary reused in the log and the returned text.
        let detail = "\(operation) failed. \(reason)"
        // Append recent output only when there is some; suffix(32_000) bounds the log size.
        let captured = output.isEmpty ? "" : "\n\nRecent worker output:\n\(output.suffix(32_000))"
        // Log text with a timestamp and the app version, encoded as UTF-8 bytes.
        let content = Data("\(Date()) \(appVersionDetail) \(detail)\n\(captured)\n".utf8)
        // File manager used for the folder and file.
        let manager = FileManager.default
        // Unique file name from a UUID so logs never overwrite each other.
        let name = "worker-\(UUID().uuidString).log"
        // Try the Logs folder, then the temporary folder if that fails.
        for directory in [folder, manager.temporaryDirectory] {
            // Any file error moves on to the next folder.
            do {
                // Create the folder if needed; 0o700 (octal permissions) keeps it private to the user.
                try manager.createDirectory(at: directory, withIntermediateDirectories: true,
                                            attributes: [.posixPermissions: 0o700])
                // Full path of the log file.
                let file = directory.appendingPathComponent(name)
                // Write the file with permissions 0o600 (owner read/write only); returns false on failure.
                if manager.createFile(atPath: file.path, contents: content,
                                      attributes: [.posixPermissions: 0o600]) {
                    // Success: tell the user where the log is.
                    return "\(detail)\nDiagnostic log: \(file.path)"
                }
            } catch {
                // Failed in this folder: try the next.
                continue
            }
        }
        // Both folders failed.
        return "\(detail)\nCould not save a diagnostic log."
    }
}

/// What macOS allows for the Mac's sleep, restart and shut down, read without asking and read again whenever the app
/// becomes active, so that allowing it in System Settings takes effect without a restart (D-151).
@MainActor
final class AutomationModel: ObservableObject {
    // One shared instance so every window sees the same status.
    static let shared = AutomationModel()
    /// Replaced by a test with its own answers.
    static var checker: () -> AutomationStatus = AutomationModel.liveStatus
    // The current permission state; @Published makes SwiftUI redraw when it changes, and only this class can set it.
    @Published private(set) var status = AutomationStatus.notDetermined
    // Token for the "app became active" notification, kept so it can be removed.
    private var observer: NSObjectProtocol?

    /// Ask macOS what it would do, with `askUserIfNeeded` false: the person is never prompted from here.
    nonisolated static func liveStatus() -> AutomationStatus {
        // Apple Event address record that will name System Events as the target.
        var address = AEAddressDesc()
        // Bundle identifier of System Events, the app that can sleep, restart and shut down the Mac.
        let identifier = "com.apple.systemevents"
        // Build the address from the bundle id; any failure means the state is unknown.
        guard AECreateDesc(DescType(typeApplicationBundleID), identifier, identifier.utf8.count, &address) == noErr else {
            return .notDetermined
        }
        // defer frees the address record on every exit path.
        defer { AEDisposeDesc(&address) }
        // Ask macOS about the permission; the final false means never show the permission prompt from here.
        let result = AEDeterminePermissionToAutomateTarget(&address, typeWildCard, typeWildCard, false)
        // Map the macOS result to our three states.
        switch result {
        // Permission has been granted.
        case noErr: return .granted
        // The user refused (errAEEventNotPermitted).
        case OSStatus(errAEEventNotPermitted): return .denied
        // Not asked yet, or System Events is not running yet: the choices stay, and the first use asks.
        // Anything else: not asked yet.
        default: return .notDetermined
        }
    }

    /// Re-reads the permission through the injectable `checker` and publishes it.
    func refresh() { status = Self.checker() }

    /// Read again whenever the app becomes active.
    func start() {
        // Already observing: starting twice must not add a second observer.
        guard observer == nil else { return }
        // Read the state straight away.
        refresh()
        // Re-read each time the app becomes active, because the user may have changed the permission in System Settings. [weak self] avoids a retain cycle.
        observer = NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil,
                                                          queue: .main) { [weak self] _ in
            // The notification is delivered on the main queue, so tell the compiler we are on the main actor.
            MainActor.assumeIsolated { self?.refresh() }
        }
    }

    /// Stops observing the app-active notification; safe to call when not started.
    func stop() {
        // Remove the observer if one exists.
        if let observer { NotificationCenter.default.removeObserver(observer) }
        // Forget the token.
        observer = nil
    }
}

/// The countdown window and the call to macOS for what the Mac does when the queue is finished (D-149).
@MainActor
enum CompletionAlerts {
    /// The one place a question is asked, so that the countdown and the leftover-folder question never overlap.
    static let gate = PromptGate()
    /// What a sheet ends with when its own button or its own time ends it: only these mean go.
    static let doNow = NSApplication.ModalResponse.alertSecondButtonReturn.rawValue
    // Return code the timer uses to end the sheet when time runs out (an arbitrary value that no NSAlert button uses).
    static let due = 2001

    /// True to go ahead. The countdown is a sheet on the main window, with a timer that ends only that sheet, so no other
    /// question can answer it and it can answer none. Only its own "now" button, or its own time running out, is go;
    /// Cancel, a closed window, a stop or any other answer is a cancel, and so is having no window to show it in.
    static func countdown(_ choice: CompletionChoice, announce: (String) -> Void) async -> CountdownEnding {
        // Refuse if another prompt is open so two questions never overlap.
        guard gate.begin("countdown") else { return .busy }
        // Release the gate on every exit path.
        defer { gate.end("countdown") }
        // Bring the app back first (hidden with Cmd-H, or its window minimised), then look for a window.
        InstallAlerts.bringToFront()
        // Find a window to attach the sheet to, unhiding the app and restoring a minimised window first; none means no countdown can be shown.
        guard let window = CountdownWindow.find(
            appIsHidden: NSApp.isHidden, unhide: { NSApp.unhide(nil) }, windows: { NSApp.windows },
            isMinimised: { $0.isMiniaturized }, restore: { $0.deminiaturize(nil) },
            canShowSheet: { $0.isVisible && $0.canBecomeMain && $0.attachedSheet == nil }) else {
            // With nowhere to show the question the answer is "do not go".
            return .noWindow
        }
        // Pure countdown model driven by the system uptime clock, which is not changed by the user setting the time.
        var counter = Countdown(choice: choice, now: ProcessInfo.processInfo.systemUptime)
        // The sheet.
        let alert = NSAlert()
        // Headline naming the action.
        alert.messageText = "The Mac will \(choice.verb) unless you cancel"
        // Body text with the seconds left; updated every second.
        alert.informativeText = CompletionWords.countdown(choice, left: CompletionRules.seconds)
        // Cancel is the default button (Return), so a stray key press cancels rather than shuts down.
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\r"
        // Second button: go now.
        alert.addButton(withTitle: "\(choice.title) Now")
        // Tell the caller (the Run Log) the countdown has started.
        announce(CompletionWords.countdown(choice, left: CompletionRules.seconds))
        // Also announce it to VoiceOver.
        speak(CompletionWords.countdown(choice, left: CompletionRules.seconds))
        // Which spoken warnings have been made, so each is spoken once.
        var spoken = Set<Int>()
        // The ticking timer, kept so it can be stopped.
        var timer: Timer?
        // Make sure the timer stops on every exit path.
        defer { timer?.invalidate() }
        // Turn the callback-based sheet into an awaitable value: the continuation is resumed once, when the sheet ends.
        let response: Int = await withCheckedContinuation { continuation in
            // One tick per second; weak captures stop the timer keeping the window and alert alive.
            let ticking = Timer(timeInterval: 1, repeats: true) { [weak window, weak alert] timer in
                // Timer callbacks run on the main run loop, so assert main-actor isolation.
                MainActor.assumeIsolated {
                    // Advance the model from the monotonic clock.
                    counter.tick(now: ProcessInfo.processInfo.systemUptime)
                    // If the window or alert has gone, stop the timer.
                    guard let window, let alert else { timer.invalidate(); return }
                    // Act on the model's state.
                    switch counter.state {
                    // Still counting: update the text.
                    case .counting(let left):
                        // Sentence with the seconds left.
                        let words = CompletionWords.countdown(choice, left: left)
                        // Show it.
                        alert.informativeText = words
                        // Speak at 30 and 10 seconds left, once each (Set.insert tells whether it was new).
                        if [30, 10].contains(left), spoken.insert(left).inserted { speak(words) }
                    // Time ran out: end the sheet with the "due" code.
                    case .due:
                        // Stop ticking.
                        timer.invalidate()
                        // Ends this alert's own sheet, and nothing else.
                        // Ends this alert's own sheet and nothing else.
                        window.endSheet(alert.window, returnCode: NSApplication.ModalResponse(rawValue: due))
                    // Cancelled elsewhere: just stop the timer.
                    case .cancelled:
                        timer.invalidate()
                    }
                }
            }
            // Keep the timer for cleanup.
            timer = ticking
            // Schedule it in common modes so it keeps ticking while the sheet tracks the mouse.
            RunLoop.main.add(ticking, forMode: .common)
            // Show the alert as a sheet and resume the continuation with the button code.
            alert.beginSheetModal(for: window) { continuation.resume(returning: $0.rawValue) }
        }
        // Stop the timer once the sheet ended.
        timer?.invalidate()
        // Only the "now" button or the timer running out mean go; any other answer is cancel.
        return CountdownEnding.ending(response: response, goResponses: [doNow, due])
    }

    /// Posts an accessibility announcement (VoiceOver speaks it) at high priority.
    private static func speak(_ text: String) {
        // The announcement notification carries the text and priority in userInfo.
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [
            .announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }

    /// Ask macOS, through System Events, which asks the other apps to save first. No password is asked for or used, no
    /// command-line shutdown is run, and no other app is forced to quit.
    static func perform(_ choice: CompletionChoice) -> SystemActionResult {
        // The verb System Events understands.
        let word: String
        // Map the choice to the AppleScript verb.
        switch choice {
        // Nothing to do.
        case .nothing: return .done
        // AppleScript: sleep.
        case .sleep: word = "sleep"
        // AppleScript: restart.
        case .restart: word = "restart"
        // AppleScript: shut down.
        case .shutDown: word = "shut down"
        }
        // Receives the AppleScript error, if any.
        var problem: NSDictionary?
        // Run "tell application System Events to <verb>"; the result is not needed, only the error.
        _ = NSAppleScript(source: "tell application \"System Events\" to \(word)")?.executeAndReturnError(&problem)
        // No error: the request was accepted.
        guard let problem else { return .done }
        // The AppleScript error number.
        let number = problem[NSAppleScript.errorNumber] as? Int
        // -1743 and -1744: not allowed to control System Events; -10004: a privilege violation.
        // -1743 and -1744: not allowed to control System Events; -10004: privilege violation. All mean permission refused.
        if number == -1743 || number == -1744 || number == -10004 { return .notAllowed }
        // Any other error, with macOS's own message.
        return .failed((problem[NSAppleScript.errorMessage] as? String) ?? "macOS gave no reason")
    }
}

/// A working folder an interrupted job left, as the worker describes it.
private struct Leftover: Decodable {
    // Full path of the working folder.
    let path: String
    // Folder name.
    let name: String
    // Which job left it.
    let job: String
    // Size in bytes.
    let bytes: Int64
    // Last-modified time as seconds since 1970.
    let modified: Double
    // What the worker thinks it holds, if known.
    let holds: String?

    /// Multi-line text for the cleanup question: name, parent folder, job, size, date and what it may hold.
    var description: String {
        // Human-readable size such as "1.2 GB".
        let size = ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
        // Convert the epoch seconds to a short date and time.
        let date = Date(timeIntervalSince1970: modified).formatted(date: .abbreviated, time: .shortened)
        // Assemble the lines.
        return "\(name)\nIn \(URL(fileURLWithPath: path).deletingLastPathComponent().path)\n\(job) · \(size) · \(date)\n"
            + (holds.map { "It may hold \($0)." } ?? "What it holds is not known.")
    }
}

/// Where and under what name a job would be saved, and what stands in its way.
private struct PlannedOutput {
    // Folder the output goes in.
    let folder: URL
    // Extension for the output.
    let fileExtension: String
    // Name without extension that would be used by default.
    let defaultStem: String
    // The result of the naming rules.
    let plan: OutputNamePlan
    // Whether this output replaces an existing file.
    let replaces: Bool
}

/// Keeps an immutable snapshot of a job’s arguments and destination reservation.
private struct QueuedRemux: Identifiable {
    // Identity for SwiftUI lists.
    let id = UUID()
    // Input file.
    let source: URL
    // Folder of the reserved destination.
    let folder: URL
    // Key of the reserved output path so two jobs never claim the same file.
    let destinationKey: String
    // Whether the source goes to the Trash afterwards.
    let trashesSourceAfterExport: Bool
    // Text summarising the chosen options for the row.
    let settingsSummary: String
    // The frozen worker arguments.
    var arguments: [String]
    /// How many details the person agreed this job may leave out.
    var agreedCount = 0
    /// Whether the job replaces the original (the old file goes to the Trash).
    var replacesOriginal = false
    // What the list held for this file, so a stopped single remux can be put back.
    var inspection: QueueInspection? = nil
    var override: QueueOptions? = nil
    var alacOverride: [String: Int]? = nil
    /// The section chosen for this file (nil when none), so a stopped job comes back with its trim.
    var trimRange: ClipRange? = nil
    /// The name the job was queued with, and the one typed for it, if any.
    var outputName = ""
    var typedName: String? = nil
    // File name shown in the queue.
    var name: String { source.lastPathComponent }
}

/// A job that stopped after its copy because a detail was not on the agreed list. Nothing was saved. The person
/// can look at the details and run it again without them (D-113).
private struct StoppedReview: Identifiable {
    // Identity for SwiftUI.
    let id = UUID()
    // The job that stopped.
    let job: QueuedRemux
    // The details that were not on the agreed list.
    let items: [LossItem]
}

/// Tracks completed jobs and the current fraction across a queue run.
private struct QueueRunProgress {
    /// Includes waiting jobs in the overall fraction only for an explicit queue run.
    let includesWaitingJobs: Bool
    // Number of jobs finished.
    var completed = 0
    // Progress (0 to 1) of the running job.
    var currentFraction = 0.0
    /// The input sizes of the jobs that finished in this run, so the overall bar can weight them (#404).
    var finishedSizes: [Double] = []
}

/// Carries a read-only metadata snapshot and the source revision to validate edits against.
private struct MetadataDocument: Decodable, Identifiable {
    struct Choice: Decodable, Identifiable {
        let id: String
        // Field caption.
        let label: String
    }

    struct Field: Decodable, Identifiable {
        let id: String
        let label: String
        // Current value as text.
        let value: String
        // True when the field is edited in a multi-line box (for example a description).
        let multiline: Bool
        // Fixed choices for a pick-list field; nil for free text.
        let choices: [Choice]?
    }

    /// One editable property of a track, such as a language or a flag.
    struct TrackOption: Decodable, Identifiable {
        let id: String
        let label: String
        // Kind of editor to show for this option.
        let kind: String
        let value: String
    }

    /// One track of the file, with its editable name and options.
    struct Track: Decodable, Identifiable {
        let id: String
        let label: String
        // Track name as stored in the file.
        let title: String
        // Codec description.
        let codec: String
        // "video", "audio", "subtitle" and so on.
        let mediaKind: String
        // False when the container or file does not allow this track to be changed.
        let editable: Bool
        // The track's editable properties.
        let options: [TrackOption]
    }

    // Identifiable: the file revision identifies the document, so a new revision is a new document.
    var id: [UInt64] { revision }
    /// Identifies the inspected source so a stale draft cannot replace a different file.
    let revision: [UInt64]
    /// Reflects the worker’s file eligibility check before the user confirms replacement.
    let replaceAllowed: Bool
    /// Set for a file that is shown but not changed, such as a television recording; says why.
    let readOnlyReason: String?
    /// True when the loaded record holds TheTVDB data, so the credit TheTVDB asks for is shown with its link (D-212).
    let tvdbCredit: Bool?
    // Kind of file, as the worker names it.
    let kind: String
    // The editable tag fields.
    let fields: [Field]
    // The file's tracks.
    let tracks: [Track]
}

/// Sends only the changed metadata and the confirmed publication choice to the worker.
private struct MetadataEdits: Encodable {
    // Revision of the source the edits were made against, so the worker can refuse stale edits.
    let revision: [UInt64]
    // Changed tag fields only, by field id.
    let fields: [String: String]
    // Changed track names by track id.
    let tracks: [String: String]
    // Changed track properties: track id to option id to new value.
    let trackProperties: [String: [String: String]]
    // Where to save a copy, or nil to edit in place.
    let destination: String?
    // True only when the person confirmed replacing the original.
    let replaceOriginal: Bool
}

/// Decodes stage-specific FFmpeg metrics without mixing them with the transcript.
private struct JobStatistics: Decodable {
    /// Labels the current worker phase independently from its progress fraction.
    let phase: String
    // Raw FFmpeg progress key/value pairs such as "speed" or "total_size".
    let fields: [String: String]

    /// Interprets FFmpeg’s speed as a multiple of real-time playback.
    var speed: Double? {
        // FFmpeg writes speed like "2.5x"; anything else (including "N/A") gives nil.
        guard let value = fields["speed"], value.hasSuffix("x") else { return nil }
        // Drop the trailing "x" and parse the number.
        return Double(value.dropLast())
    }
    /// Reads the staged mux byte count when FFmpeg reports it.
    var outputBytes: Int64? { fields["total_size"].flatMap(Int64.init) }
    /// Converts FFmpeg’s reported timestamp from microseconds to seconds.
    var mediaSeconds: Int? {
        // out_time_us is microseconds of output written so far; integer division by 1,000,000 gives whole seconds.
        fields["out_time_us"].flatMap(Int.init).map { $0 / 1_000_000 }
    }
}

/// Which whole-file measurements the Properties tab makes. Remembered between launches.
private struct AnalysisChoices: Equatable {
    // Whole-file scan: on by default.
    var scan = true
    // Loudness measurement: off until chosen because it reads the whole audio.
    var loudness = false
    // Picture measurement: off until chosen.
    var picture = false

    /// The ticked measurements as a comma-separated list for the worker, for example "scan,loudness".
    var stages: String {
        // Pair each flag with its worker name, keep ticked ones, take the names.
        [(scan, "scan"), (loudness, "loudness"), (picture, "picture")].filter { $0.0 }.map { $0.1 }
            // Join into one argument.
            .joined(separator: ",")
    }

    /// Reads the remembered choices from UserDefaults; the scan defaults to on when never written.
    static var saved: AnalysisChoices {
        // The app's preferences.
        let store = UserDefaults.standard
        // object(forKey:) distinguishes "never written" (nil, so true) from an explicit false.
        return AnalysisChoices(scan: store.object(forKey: "propertiesScan") as? Bool ?? true,
                               loudness: store.bool(forKey: "propertiesLoudness"),
                               picture: store.bool(forKey: "propertiesPicture"))
    }

    /// Writes the three choices to UserDefaults so they are remembered between launches.
    func save() {
        // Save the scan choice.
        UserDefaults.standard.set(scan, forKey: "propertiesScan")
        // Save the loudness choice.
        UserDefaults.standard.set(loudness, forKey: "propertiesLoudness")
        // Save the picture choice.
        UserDefaults.standard.set(picture, forKey: "propertiesPicture")
    }
}

/// Identifies the destination for file selection and drag-and-drop.
private enum WorkflowTab: String {
    // One case per tab of the main window; the raw string is stored as the last tab used.
    case remuxing, joining, queue, properties, metadata
}

/// Choices kept between launches.
private enum SavedChoices {
    // Key: the tab shown last.
    static let tab = "lastTab"
    // Key: the chosen output folder.
    static let outputFolder = "outputFolder"
    // Key: save beside the source instead.
    static let useSourceFolder = "useSourceFolder"
    // Key: container chosen for joins.
    static let joinFormat = "joinFormat"
    // Key: folder for joined files.
    static let joinFolder = "joinFolder"
    // Key: whether join start/end are in time or frames.
    static let joinUnit = "joinUnit"

    // The shared preferences store.
    static var store: UserDefaults { .standard }

    /// The tab to open first; falls back to Remuxing when nothing valid is stored.
    static var lastTab: WorkflowTab {
        // string(forKey:) then the failable init of WorkflowTab: an unknown or missing word gives nil, and ?? supplies the default.
        store.string(forKey: tab).flatMap(WorkflowTab.init) ?? .remuxing
    }

    /// A folder that has since been removed or unmounted is not restored.
    static var folder: URL? {
        // No stored path, or the folder no longer exists: nothing to restore.
        guard let path = store.string(forKey: outputFolder), folderExists(path) else { return nil }
        // isDirectory: true avoids a file-system check and marks it as a folder.
        return URL(fileURLWithPath: path, isDirectory: true)
    }

    /// True only for a path that exists and is a folder (not a file).
    static func folderExists(_ path: String) -> Bool {
        // Objective-C boolean that fileExists fills in.
        var isFolder: ObjCBool = false
        // Exists AND is a directory.
        return FileManager.default.fileExists(atPath: path, isDirectory: &isFolder) && isFolder.boolValue
    }

    /// The stored string for `key` if it is one of `allowed`, otherwise the first allowed value.
    static func choice(_ key: String, from allowed: [String]) -> String {
        // Accept only a known value, so a stale or edited preference cannot reach the worker.
        store.string(forKey: key).flatMap { allowed.contains($0) ? $0 : nil } ?? allowed[0]
    }
}

/// Decides from the worker's arguments whether it may look up a catalog.
private enum CatalogNeed {
    /// Looks at the worker's command line and says whether this run may look up a catalog online, which decides whether the catalog password prompt may be needed. `--batch` is skipped first.
    static func applies(to arguments: [String]) -> Bool {
        // Strip a leading --batch so the real mode flag comes first.
        let request = arguments.first == "--batch" ? Array(arguments.dropFirst()) : arguments
        // The first remaining word says what kind of run it is.
        switch request.first {
        // A metadata run always may look up.
        case "--metadata":
            // Yes.
            return true
        // A remux job: needs a lookup only if both packaging and lookup are on.
        case "--job":
            // The job travels as one JSON argument after the flag.
            guard let json = request.dropFirst().first?.data(using: .utf8),
                  // Parse it to a dictionary; any failure means no lookup.
                  let job = try? JSONSerialization.jsonObject(with: json) as? [String: Any] else { return false }
            // Both flags must be exactly true.
            return job["package"] as? Bool == true && job["lookup"] as? Bool == true
        // A join looks up a catalog only when the person switched that on (D-218).
        case "--join":
            // A join looks a catalog up only when the person switched that on for it (D-218).
            // Same JSON argument as above.
            guard let json = request.dropFirst().first?.data(using: .utf8),
                  // Parse it; a failure means no lookup.
                  let job = try? JSONSerialization.jsonObject(with: json) as? [String: Any] else { return false }
            // The lookup flag alone decides.
            return job["lookup"] as? Bool == true
        // Any other first word.
        case let first?:
            // A bare file path opens the Advanced workflow, which offers lookups.
            // A path (not a flag) opens Advanced, which offers lookups.
            return !first.hasPrefix("--")
        // No arguments at all.
        case nil:
            // Nothing to look up.
            return false
        }
    }
}

/// Free space where the joined file would be saved (the join needs its working room there too). It is read away from
/// the window, when the folder changes and then every half minute, so a slow or disconnected network folder cannot
/// stall a redraw (#68).
private struct FreeSpaceLabel: View {
    // Folder whose free space is shown; nil shows nothing.
    let folder: URL?
    // Latest text such as "412 GB free"; nil until the first read.
    @State private var text: String?

    /// Shows the free space text, refreshed in the background.
    var body: some View {
        // Group lets the optional text appear or disappear without a layout container.
        Group {
            // Show small grey text only once a reading exists.
            if let text { Text("· " + text).font(.caption).foregroundStyle(.secondary).fixedSize() }
        }
        // Runs when the view appears and restarts whenever the folder changes; SwiftUI cancels it when the view goes away.
        .task(id: folder) {
            // Hide the old value while the new folder is read.
            text = nil
            // Repeat until cancelled.
            while !Task.isCancelled {
                // Path to read, nil when no folder.
                let path = folder?.path
                // Read on a background thread at low priority so a slow or disconnected network folder cannot freeze the window (#68).
                text = await Task.detached(priority: .utility) { Self.read(path) }.value
                // Wait 30 seconds (the value is in nanoseconds) before the next reading.
                try? await Task.sleep(nanoseconds: 30_000_000_000)
            }
        }
    }

    /// Reads the file system's free byte count for `path` and formats it; nil on any failure. `nonisolated` lets it run off the main actor.
    private nonisolated static func read(_ path: String?) -> String? {
        // Needs a path and a readable file-system report (systemFreeSize), otherwise nil.
        guard let path,
              let bytes = (try? FileManager.default.attributesOfFileSystem(forPath: path))?[.systemFreeSize]
                as? NSNumber else { return nil }
        // Human-readable size followed by "free".
        return ByteCountFormatter.string(fromByteCount: bytes.int64Value, countStyle: .file) + " free"
    }
}

/// Coordinates the native queues, file selection, worker processes and results on the main actor.
@MainActor
final class Workflow: ObservableObject {
    // The single shared coordinator used by every window and by app-level code.
    static let shared = Workflow()

    // The visible tab; starts at the remembered tab.
    @Published fileprivate var tab = SavedChoices.lastTab {
        didSet {
            // Remember the tab for the next launch.
            SavedChoices.store.set(tab.rawValue, forKey: SavedChoices.tab)
            // A file waiting for Properties or Metadata can now be shown.
            showPendingFile()
        }
    }
    // A file added on another tab, waiting for Properties or Metadata to be opened.
    private var pendingProperties: URL?
    private var pendingMetadata: URL?
    // The chapter editor, and the chapters edited for a remux (by source file), written into its new output.
    @Published fileprivate var chapterTarget: ChapterTarget?
    @Published fileprivate var editedChapters: [URL: ChapterDocument] = [:]
    // The file whose metadata is shown on the Metadata tab.
    @Published fileprivate var metadataSource: URL?
    // Status line under the Metadata tab.
    @Published fileprivate var metadataStatus = ""
    // The worker's snapshot of the file's metadata.
    @Published fileprivate var metadataDocument: MetadataDocument?
    // Keep the draft here so switching tabs does not discard unsaved edits.
    fileprivate var metadataDraft = MetadataDraft()
    // The file shown on the Properties tab.
    @Published fileprivate var propertiesSource: URL?
    // The grouped Properties view (#349): the worker's model, the whole-file measurements put into it, and the person's choices.
    @Published fileprivate var propertiesBase: PropertiesModel?
    // The model shown, which is the base with measurements merged in.
    @Published fileprivate var propertiesModel: PropertiesModel?
    // Progress text while the worker reads the file.
    @Published fileprivate var propertiesProgress = ""
    // Documents produced by whole-file scans.
    @Published fileprivate var scanDocuments: [PropScanDocument] = []
    // How much detail the Properties tab shows; the didSet stores each change.
    @Published fileprivate var propertiesLevel = PropertiesSettings.level(in: UserDefaults.standard) {
        // Persist the detail level.
        didSet { UserDefaults.standard.set(propertiesLevel.rawValue, forKey: PropertiesLevel.storageKey) }
    }
    // Display mode of the Properties tab; persisted the same way.
    @Published fileprivate var propertiesMode = PropertiesSettings.mode(in: UserDefaults.standard) {
        // Persist the mode.
        didSet { UserDefaults.standard.set(propertiesMode.rawValue, forKey: PropertiesMode.storageKey) }
    }
    // Text typed in the Properties search box.
    @Published fileprivate var propertiesSearch = ""
    // Which categories are shown (all by default).
    @Published fileprivate var propertiesShow = PropertiesShow.all
    // Whether to show where each value came from; persisted.
    @Published fileprivate var propertiesShowSources = UserDefaults.standard.bool(forKey: PropertiesSettings.sourcesKey) {
        // Persist.
        didSet { UserDefaults.standard.set(propertiesShowSources, forKey: PropertiesSettings.sourcesKey) }
    }
    // Whether the sidebar is visible; stored inverted as "hidden".
    @Published fileprivate var propertiesSidebarShown = !UserDefaults.standard.bool(forKey: PropertiesSettings.sidebarHiddenKey) {
        // Persist the inverted value, so the default (never written) means shown.
        didSet { UserDefaults.standard.set(!propertiesSidebarShown, forKey: PropertiesSettings.sidebarHiddenKey) }
    }
    // Counter that identifies the latest Properties read so a late result from an older read can be ignored.
    private var propertiesRun = 0
    // The running Properties worker.
    private var propertiesProcess: Process?
    // Models of the files shown before, so that switching back is instant while the file is unchanged.
    private var propertiesKept: [URL: (stamp: String, model: PropertiesModel)] = [:]
    // Status text.
    @Published fileprivate var propertiesStatus = ""
    // True while a Properties read runs; the didSet updates the keep-awake hold.
    @Published private(set) fileprivate var readingProperties = false { didSet { refreshAwake() } }
    // Sections of the whole-file measurements already received.
    @Published fileprivate var analysisSections: [String] = []
    // Status text of the measurements.
    @Published fileprivate var analysisStatus = ""
    // The running measurement worker; the didSet updates keep-awake.
    private var analysisProcess: Process? { didSet { refreshAwake() } }
    // Counter used to ignore results of an older measurement.
    private var analysisRun = 0
    // Identifies the last measurement request (file and choices). Reason not recorded in detail; see analyseProperties.
    private var analysisKey = ""
    // Set when a measurement has finished. Reason not recorded in detail; see analyseProperties.
    private var analysisFinished = false
    // The measurement tick boxes; each change is saved and restarts the measurement for the shown file.
    @Published fileprivate var analysisChoices = AnalysisChoices.saved {
        didSet {
            // Remember the choices.
            analysisChoices.save()
            // Re-run the measurements for the file on show.
            if let source = propertiesSource { analyseProperties(source) }
        }
    }
    // Container for joins; only the three allowed values are accepted from stored preferences.
    @Published fileprivate var joinFormat = SavedChoices.choice(SavedChoices.joinFormat, from: ["mkv", "mp4", "mov"]) {
        didSet {
            // Remember the format.
            SavedChoices.store.set(joinFormat, forKey: SavedChoices.joinFormat)
            // The old start notes no longer apply to the new format.
            joinStartNotes = [:]
        }
    }
    // What the last comparison said about where each clip's chosen start falls.
    @Published fileprivate var joinStartNotes: [UUID: String] = [:]
    // The clips to join, in order.
    @Published fileprivate var joinList: [JoinClip] = [] {
        didSet {
            // Any change to the list invalidates the start notes.
            joinStartNotes = [:]
            // An empty list forgets the name the person typed.
            if joinList.isEmpty { joinTypedName = nil }
        }
    }
    // Just the file URLs of the clips.
    fileprivate var joinSources: [URL] { joinList.map(\.url) }
    // The clip highlighted in the list.
    @Published fileprivate var joinSelection: UUID?
    // The clip open in the trim player.
    @Published fileprivate var trimming: TrimTarget?
    // Start and End typed for each clip.
    @Published fileprivate var joinRanges: [UUID: ClipRange] = [:] {
        // Only a real change clears the start notes.
        didSet { if joinRanges != oldValue { joinStartNotes = [:] } }
    }
    // An optional section for each file of the Remux list (D-154), and the file open in the trim player.
    @Published fileprivate var remuxRanges: [URL: ClipRange] = [:]
    @Published fileprivate var trimmingRemux: RemuxTrimTarget?
    // Whether Start and End are in time or frames.
    @Published fileprivate var joinUnit = SavedChoices.choice(SavedChoices.joinUnit, from: ["time", "frames"]) {
        // Persist the unit.
        didSet { SavedChoices.store.set(joinUnit, forKey: SavedChoices.joinUnit) }
    }
    // The tracks the user chose to treat as Auro-3D: for each clip, the track number and what the track was
    // when it was chosen.
    @Published fileprivate var joinAuro: [UUID: [Int: String]] = [:]
    // The tracks of each clip's file that can be listed for Auro-3D, and the files that could not be read.
    @Published fileprivate var joinAuroTracks: [URL: [AuroTrack]] = [:]
    @Published fileprivate var joinAuroUnread: Set<URL> = []
    // What examining each file's sound for Auro-3D found, for both Joining and Remuxing: a state for each track
    // that could carry it. A file in auroUnchecked could not be examined at all.
    @Published fileprivate var auroDetection: [URL: [Int: String]] = [:]
    // Files that could not be examined for Auro-3D at all.
    @Published fileprivate var auroUnchecked: Set<URL> = []
    // Files waiting their turn to be examined.
    @Published fileprivate var auroPending: [URL] = []
    // The file being examined now, and its worker. One file is examined at a time.
    @Published fileprivate var auroExamining: URL?
    // The Auro examination worker, kept so it can be stopped.
    private var auroWorker: Process?
    // Result of the last join.
    @Published fileprivate var joinedFile: URL?
    // The name typed for the joined file, or nil for the default; and the name of the join now running.
    @Published fileprivate var joinTypedName: String? = nil
    @Published fileprivate var joiningName: String? = nil
    // Reserved output path of the running join.
    private var joinReservation: String?
    // The join said that an exact start failed.
    private var joinWarned = false
    // Something to know about the current join that needs no approval.
    @Published fileprivate var joinInformation: [String] = []
    // Where joined files are saved. Nil means beside the first clip.
    // Folder for joined files; restored only if it still exists.
    @Published fileprivate var joinFolder = UserDefaults.standard.string(forKey: SavedChoices.joinFolder)
        .flatMap { SavedChoices.folderExists($0) ? URL(fileURLWithPath: $0, isDirectory: true) : nil } {
        // Persist the path (nil clears it).
        didSet { SavedChoices.store.set(joinFolder?.path, forKey: SavedChoices.joinFolder) }
    }
    // True while a join runs; its didSet updates the keep-awake hold (refreshAwake) and shows any waiting file when it ends.
    @Published fileprivate var joining = false {
        didSet {
            refreshAwake()
            // When the join ends, show any file that was waiting.
            if !joining { showPendingFileSoon() }
        }
    }

    // True while a remux queue runs; its didSet updates the keep-awake hold (refreshAwake) and shows any waiting file when it ends.
    @Published private(set) var running = false {
        didSet {
            refreshAwake()
            // When the queue ends, show any waiting file.
            if !running { showPendingFileSoon() }
        }
    }
    // Held while any work runs, so that the Mac does not sleep in the middle of it (D-148); let go as the work ends.
    private var awakeHold: AwakeKeeper.Hold?
    // A logout, restart or shut down has been asked for by the person (D-148).
    // When it was asked, and for how long that still counts: a logout or restart that another app cancelled must not leave the
    // flag set for ever.
    private var powerOffAsked: Date?
    fileprivate var powerOffRequested: Bool { powerOffAsked.map { Date().timeIntervalSince($0) < 30 } ?? false }
    // Observer of the system's logout/restart/shut down notifications.
    private var powerObserver: NSObjectProtocol?
    // What to do when this run of the queue finishes, instead of the setting; nil follows the setting.
    @Published fileprivate var finishOverride: CompletionChoice?
    // True while a stop is in progress.
    @Published private(set) fileprivate var stopping = false
    // Set when the person pressed Stop.
    private var stopRequested = false
    // The worker that Stop will end.
    private var stoppableWorker: Process?
    // Whether the last stoppable worker ended because it was asked to, not because it finished or failed.
    private var lastRunStopped = false
    // True while files are being inspected; its didSet updates the keep-awake hold (refreshAwake) first.
    @Published private(set) var inspecting = false {
        didSet {
            refreshAwake()
            // Only act when inspecting has just finished.
            guard !inspecting else { return }
            // Show any file that was waiting.
            showPendingFileSoon()
            // Add files that were opened from Finder during the inspection.
            if !openedWhileBusy.isEmpty { Task { addOpenedFiles() } }
        }
    }
    // Files opened from Finder while earlier files were still being inspected.
    private var openedWhileBusy: [URL] = []
    /// Why the app cannot move itself now (D-140), in words that follow "and", or nil. Moving means quitting and opening
    /// again, so nothing may be running, waiting or listed that would be lost.
    fileprivate var installMoveBlocker: String? {
        // A job is running.
        if running || joining { return "a job is running" }
        // Files are still being read.
        if inspecting || loadingDrop || readingProperties || !openedWhileBusy.isEmpty
            || analysisProcess?.isRunning == true || auroWorker?.isRunning == true {
            return "files are still being read"
        }
        // Files are listed or queued.
        if !sources.isEmpty || !joinList.isEmpty || !pendingJobs.isEmpty || activeJob != nil || !stoppedReviews.isEmpty
            || !heldLookups.isEmpty {
            return "files are listed or queued"
        }
        // The chapter editor is open or has unsaved chapters.
        if chapterTarget != nil || !editedChapters.isEmpty || ChapterEditorModel.unsavedWork.dirty
            || ChapterEditorModel.unsavedWork.saving != nil {
            return "the chapter editor is open or has chapters waiting"
        }
        // A file window is open.
        if trimming != nil || editor != nil { return "a window for a file is open" }
        // Metadata edits are unsaved.
        if metadataDraft.editing || metadataDraft.hasEdits { return "metadata changes are not saved" }
        // Nothing blocks the move.
        return nil
    }
    // Files already shown on Properties, newest first, for switching between them.
    @Published private(set) fileprivate var propertiesHistory: [URL] = []
    // True while a drag hovers over the window, so the drop zone can highlight.
    @Published var dropTargeted = false
    // True while dropped files are being read.
    private var loadingDrop = false
    // Set once the helper tools have been checked.
    private var toolsChecked = false
    // Files whose inspection failed.
    @Published private(set) var inspectionFailures: [URL] = []
    // The status line at the bottom of the window.
    @Published private(set) var status = "Add video or audio files to begin."
    // The Run Log in memory is bounded, whoever adds to it; the worker's own log file has every line.
    // The Run Log text (bounded in memory).
    @Published private(set) var transcript = "" {
        // If the log grew past its limit, replace it with the shortened version.
        didSet { if transcript.utf8.count > BoundedLog.limit { transcript = BoundedLog.shortened(transcript) } }
    }

    /// Appends text to the Run Log; the didSet on `transcript` then enforces the size limit.
    fileprivate func appendToTranscript(_ text: String) { transcript.append(text) }
    // Whether the Run Log scrolls to follow new lines.
    @Published var followLog = true
    // Files in the Remux list.
    @Published private(set) var sources: [URL] = []
    // Waiting jobs keep their prepared destinations and settings even when defaults change.
    @Published private(set) fileprivate var pendingJobs: [QueuedRemux] = []
    // The job running now.
    @Published private(set) fileprivate var activeJob: QueuedRemux?
    /// Jobs that stopped for a detail that was not on the agreed list, waiting for a person to look (D-113).
    @Published private(set) fileprivate var stoppedReviews: [StoppedReview] = []
    /// Files whose catalog lookup was held for review, to resolve once the run has finished (D-216).
    @Published private(set) fileprivate var heldLookups: [HeldLookup] = []
    /// The person chose to skip every uncertain file in the run in progress.
    private var catalogSkipAll = false
    /// Files whose cosmetic details the setting agreed to, for the jobs about to be made.
    private var agreedBySetting: Set<URL> = []
    // Latest FFmpeg figures for the running job.
    @Published private(set) fileprivate var jobStatistics: JobStatistics?
    // When the running job started, from a monotonic clock.
    @Published private(set) fileprivate var jobStartedAt: ContinuousClock.Instant?
    // Progress of the running job from 0 to 1.
    @Published private(set) fileprivate var jobFraction = 0.0
    // One-line summary of the last queue run.
    @Published private(set) fileprivate var queueResult = ""
    /// Jobs that have left the queue with their result; kept until the person presses Clear Finished (#404).
    @Published private(set) fileprivate var finishedJobs: [FinishedJob] = []
    /// Input sizes already looked up, so every progress update does not ask the disk again.
    private var sourceSizes: [URL: Double] = [:]
    // Progress of the whole run.
    private var queueProgress: QueueRunProgress?
    // Reservations prevent two prepared jobs from claiming the same output path.
    private var reservedDestinations: Set<String> = []
    // Inspection result for each listed file.
    @Published private(set) fileprivate var inspections: [URL: QueueInspection] = [:]
    // Overall progress from 0 to 1.
    @Published private(set) var progressValue = 0.0
    // Chosen output folder; persisted when changed.
    @Published private(set) var outputFolder = SavedChoices.folder {
        // Persist the path.
        didSet { SavedChoices.store.set(outputFolder?.path, forKey: SavedChoices.outputFolder) }
    }
    // Save beside the source; persisted on change.
    @Published var useSourceFolder = UserDefaults.standard.bool(forKey: SavedChoices.useSourceFolder) {
        // Persist the flag.
        didSet { SavedChoices.store.set(useSourceFolder, forKey: SavedChoices.useSourceFolder) }
    }
    // Output folders used by the last run.
    @Published private(set) var lastOutputFolders: [URL] = []
    // Batch defaults for new files.
    @Published fileprivate var options = QueueOptions()
    // Per-file option overrides.
    @Published fileprivate var overrides: [URL: QueueOptions] = [:]
    // Per-file ALAC donor choices.
    @Published fileprivate var alacOverrides: [URL: [String: Int]] = [:]
    // The install offer could not be put at launch because the app was busy: said in a bar until chosen or dismissed.
    @Published var pendingInstallOffer = false
    // The time left for the work now running, from what the worker reports (D-146).
    @Published fileprivate var estimator: ProgressEstimator?
    // Working folders of interrupted jobs that the worker found and did not clear, waiting to be offered.
    fileprivate var leftovers: [Leftover] = []
    // True while the leftover-folder question is open, so it is not asked twice.
    private var presentingLeftovers = false
    // The names typed for files in the list, without extensions. A file without one gets its default name.
    @Published fileprivate var customNames: [URL: String] = [:]

    // The per-file options editor that is open, if any.
    @Published fileprivate var editor: QueueEditorSelection?
    // Working copy of options being edited in the editor, applied on confirmation.
    @Published fileprivate var draft = QueueOptions()

    var mediaTypes: Set<String> {
        Set(inspections.values.flatMap(\.capabilities))
    }
    /// What the Batch Defaults panel shows for each option (#388): every inspected file that follows the defaults is judged
    /// with the batch choices and format, and the option stays enabled when it applies to at least one of them. A file
    /// with its own options is judged on its own sheet, so it is left out unless every file has its own.
    fileprivate func batchJudge() -> (RemuxOption) -> BatchApplicability {
        // One entry per listed file; a file still being inspected has no facts and is left out of the count by the rules.
        let files = sources.map { source in
            BatchFile(name: source.lastPathComponent, usesDefaults: overrides[source] == nil,
                      facts: inspections[source].map { $0.optionFacts(trimmed: trimRange(source) != nil) })
        }
        let choice = options.choice() // the batch choices, read once
        // Each option is judged when the panel asks for it, with the files and choices captured above.
        return { OptionRules.batchApplicability(of: $0, files: files, choice: choice) }
    }
    /// Formats at least one listed file can have.
    fileprivate var batchFormats: [String] {
        let usable = Set(inspections.values.flatMap { $0.formats(for: options) })
        return inspections.isEmpty ? MediaTypes.outputs : MediaTypes.outputs.filter(usable.contains)
    }

    /// Give newly added files a format they can have. When every file is audio, change the batch.
    private func chooseUsableFormats(for added: [URL]) {
        for url in added {
            let isAudio = MediaTypes.audio.contains(url.pathExtension.lowercased())
            // Video prefers MKV, which holds the most; audio prefers an audio format.
            let preferred = isAudio ? MediaTypes.audioOutputs + ["MKV"] : ["MKV"]
            guard !MediaTypes.video.contains(url.pathExtension.lowercased()),
                  let info = inspections[url], overrides[url] == nil, info.blocker(for: options) != nil,
                  let format = preferred.first(where: info.formats(for: options).contains)
                    ?? info.formats(for: options).first else { continue }
            var choice = options
            choice.format = format
            // The batch changes only when every listed file is audio. Videos are never switched to audio.
            if sources.allSatisfy({ MediaTypes.audio.contains($0.pathExtension.lowercased())
                    && inspections[$0]?.formats(for: choice).contains(format) ?? false }) {
                options.format = format
            } else {
                overrides[url] = choice
            }
        }
    }
    /// The size in bytes of an input file (0 when unknown), read once and remembered.
    private func sourceSize(_ url: URL) -> Double {
        if let known = sourceSizes[url] { return known }
        let size = Double((try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0)
        sourceSizes[url] = size
        return size
    }
    /// The sizes of the running job's source and of those waiting, for the whole queue's time left.
    fileprivate var queueBytes: (current: Double, waiting: Double)? {
        guard let activeJob, !pendingJobs.isEmpty, queueProgress?.includesWaitingJobs == true else { return nil }
        return (sourceSize(activeJob.source), pendingJobs.reduce(0) { $0 + sourceSize($1.source) })
    }

    /// "3 of 7 · file" for the job running in a queue run, or nil when no queue run is going.
    fileprivate var queuePosition: String? {
        guard let progress = queueProgress, progress.includesWaitingJobs, let job = activeJob else { return nil }
        return QueueProgressMath.position(finished: progress.completed, waiting: pendingJobs.count) + " · " + job.name
    }

    /// Forget the finished jobs listed in the Queue tab.
    func clearFinished() { finishedJobs = [] }

    fileprivate func noteLeftovers(_ line: String) {
        guard let found = try? JSONDecoder().decode([Leftover].self,
                                                    from: Data(line.dropFirst("MEEDYA_LEFTOVERS=".count).utf8)) else { return }
        for item in found where !leftovers.contains(where: { $0.path == item.path }) { leftovers.append(item) }
        offerLeftoversSoon()
    }

    /// Ask about them once nothing is running and nothing else is being asked, one at a time, through one presenter, so that
    /// the questions cannot stack. Keeping is the default, and only the person's own click on "Move to Trash" trashes.
    private func offerLeftoversSoon() {
        guard !presentingLeftovers else { return }
        presentingLeftovers = true
        Task { @MainActor in
            defer { presentingLeftovers = false }
            while !leftovers.isEmpty {
                while running || !CompletionAlerts.gate.begin("leftover") { try? await Task.sleep(nanoseconds: 1_000_000_000) }
                let item = leftovers.removeFirst()
                let alert = NSAlert()
                alert.messageText = "A working folder was left by an interrupted job"
                alert.informativeText = item.description + "\n\nIt may be large. Keep it if you are not sure; you can "
                    + "also look at it in the Finder (it is hidden: press Command-Shift-Period)."
                alert.addButton(withTitle: "Keep")
                alert.addButton(withTitle: "Move to Trash").hasDestructiveAction = true
                let moves = alert.runModal() == .alertSecondButtonReturn
                CompletionAlerts.gate.end("leftover")
                guard moves, let script = engine else { continue }
                let said = await Self.quietWorker(script, ["--leftover-trash", item.path])
                transcript.append(said)
            }
        }
    }

    /// Look, as the app starts, for folders it recorded as in progress. Those that held only copies are cleared.
    func findLeftovers() {
        guard let script = engine else { return }
        Task { @MainActor in
            let said = await Self.quietWorker(script, ["--leftovers"])
            for line in said.split(separator: "\n") {
                if line.hasPrefix("MEEDYA_LEFTOVERS=") { noteLeftovers(String(line)) } else { transcript.append(line + "\n") }
            }
        }
    }

    private nonisolated static func quietWorker(_ script: URL, _ arguments: [String]) async -> String {
        await Task.detached(priority: .utility) {
            let worker = Process(), pipe = Pipe()
            worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            worker.arguments = ["-B", script.path] + arguments
            worker.currentDirectoryURL = script.deletingLastPathComponent()
            worker.standardOutput = pipe
            worker.standardError = pipe
            worker.standardInput = FileHandle.nullDevice
            guard (try? worker.run()) != nil else { return "" }
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            worker.waitUntilExit()
            return String(decoding: data, as: UTF8.self)
        }.value
    }

    /// Stop the running remux or join and let the app quit when it has ended, with its working folders removed.
    func stopThenQuit() {
        stopRunningJob()
        Task { @MainActor in
            while running { try? await Task.sleep(nanoseconds: 200_000_000) }
            NSApp.reply(toApplicationShouldTerminate: true)
        }
    }

    var runnable: [URL] {
        sources.filter { source in
            guard let inspection = inspections[source] else { return false }
            return inspection.blocker(for: overrides[source] ?? options) == nil && trimBlocker(source) == nil
        }
    }

    @Published private(set) var progressLabel = "Queue Progress"

    var canRemuxNow: Bool {
        !running && !inspecting && sources.count == 1 && runnable.count == 1
    }

    /// Return alternate ALAC donors only when the current options can use them.
    fileprivate func alacGroups(for source: URL) -> [ALACSourceGroup] {
        let selected = overrides[source] ?? options
        guard selected.addALAC, selected.format != "MKV",
              let inspection = inspections[source], inspection.blocker(for: selected) == nil else { return [] }
        return inspection.alacSourceGroups ?? []
    }

    /// Describe one file’s effective choices and compatibility limits before queueing.
    /// The section chosen for a file, or nil when Start and End are both blank (no trim, D-011).
    fileprivate func trimRange(_ source: URL) -> ClipRange? {
        guard let range = remuxRanges[source] else { return nil }
        let blank = { (text: String) in text.trimmingCharacters(in: .whitespaces).isEmpty }
        return blank(range.start) && blank(range.end) ? nil : range
    }

    /// Why a trim that is set cannot be used with the file's current choices, or nil when it can. A trim is never
    /// dropped quietly: a whole-file copy or a sound-only output has no section to cut, so the file is not queued
    /// until the trim is cleared or the format is changed.
    fileprivate func trimBlocker(_ source: URL) -> String? {
        guard trimRange(source) != nil, let info = inspections[source] else { return nil }
        let selected = overrides[source] ?? options
        if selected.isAudio {
            return "A trim needs a video format as the output. Choose MKV, MP4 or MOV, or clear the trim."
        }
        if info.copiesWhole(selected.format) {
            return "This file is copied whole to \(selected.format) (Apple spatial audio or timed data), which cannot be trimmed here. Clear the trim or choose another format."
        }
        return nil
    }

    /// What the row says about a trim: the section, and that the file is always a new one.
    fileprivate func trimLine(_ source: URL) -> String? {
        guard let range = trimRange(source) else { return nil }
        if let why = trimBlocker(source) { return "Trim set but cannot be used: \(why)" }
        let frames = joinUnit == "frames"
        let start = range.start.isEmpty ? (frames ? "frame 1" : "the start") : (frames ? "frame " : "") + range.start
        let end = range.end.isEmpty ? (frames ? "the last frame" : "the end") : (frames ? "frame " : "") + range.end
        return "Trim: \(start) to \(end) · a new file, sound copied exactly"
    }

    func queueSummary(for source: URL) -> String {
        guard let info = inspections[source] else {
            return inspectionFailures.contains(source) ? "Inspection failed" : "Inspecting…"
        }
        let stored = overrides[source] ?? options
        if let blocker = info.blocker(for: stored) { return blocker }
        if let why = trimBlocker(source) { return why }
        // The summary says what will happen, so a choice that does not apply to this file is left out of it (#388).
        let selected = stored.isAudio || info.copiesWhole(stored.format) ? stored
            : stored.effective(for: info, trimmed: trimRange(source) != nil)
        if info.copiesWhole(selected.format) {
            var choices = [selected.format, "Tracks copied as they are"]
            if let left = info.leftOut?[selected.format], !left.isEmpty {
                choices.append("Leaves out " + left.joined(separator: ", "))
            }
            return (choices + ["Other options do not apply", "Original kept"]).joined(separator: " · ")
        }
        if selected.isAudio {
            var choices = [selected.format, "Audio copied without re-encoding"]
            if let left = info.leftOut?[selected.format], !left.isEmpty {
                choices.append("Leaves out " + left.joined(separator: ", "))
            }
            if selected.musicLookup && CatalogChoices.musicBrainzOn(in: UserDefaults.standard) { choices.append("Music lookup") }
            choices.append("Original kept")
            return choices.joined(separator: " · ")
        }
        var choices = [selected.format]
        if info.capabilities.contains("embedded-cea") { choices.append("Embedded CEA detected") }
        if selected.includeSubtitles && info.capabilities.contains("subtitle") {
            choices.append("Keep subtitles")
            // `selected` already has the captions that do not apply switched off (OptionRules.effective, #388).
            if selected.cea608 { choices.append("CEA-608") }
            if selected.cea708 { choices.append("CEA-708") }
        }
        let hdrSummary = info.videoHdr.map(\.summary).filter { $0 != "SDR" }
        if !hdrSummary.isEmpty { choices.append(hdrSummary.joined(separator: " / ")) }
        if !(selected.format == "MKV" && selected.includeSubtitles && (selected.cea608 || selected.cea708)) {
            choices.append(contentsOf: selected.hdrLabels(for: info))
        }
        if selected.aac && info.capabilities.contains("audio") { choices.append("AAC if needed") }
        if let line = CompanionRows.rowLine(info.companionOutcomes(for: selected)) {
            choices.append(line)
        } else {
            for codec in selected.losslessCodecs(for: info.capabilities) {
                choices.append(codec.uppercased() + " if needed")
            }
        }
        if trimRange(source) != nil {
            choices.append("Trimmed: new file only")
        } else if selected.overwrite && info.container == selected.format {
            choices.append("Replace original via Trash")
        } else if selected.trashSourceAfterExport {
            choices.append("Trash source after export")
        }
        if selected.package {
            choices.append("Tags and sidecars")
            if selected.lookup { choices.append("Catalog lookup") }
            if selected.trickplay { choices.append("Trickplay if supported") }
        }
        return choices.joined(separator: " · ")
    }

    /// Identify an inapplicable per-file HDR generation choice.
    func hdrApplicability(for source: URL) -> String? {
        guard let inspection = inspections[source] else { return nil }
        return (overrides[source] ?? options).skippedDolbyVisionNote(for: inspection)
    }

    /// Open a native picker and remember the last directory containing an accepted file.
    private func selectMedia(multiple: Bool, types: [String] = MediaTypes.fileTabs) -> [URL] {
        let picker = NSOpenPanel()
        picker.title = types == MediaTypes.video ? "Choose MKV, MP4, M4V or MOV files"
            : types == MediaTypes.fileTabs ? "Choose MKV, MP4, M4V, MOV or television recording files"
            : types == MediaTypes.joinTypes ? "Choose MKV, MP4, M4V, MOV, television recording or DVD and camcorder (VOB, MPG, MOD, TOD) files"
            : "Choose video or audio files"
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = multiple
        let defaults = UserDefaults.standard
        let key = "lastMediaDirectory"
        if let path = defaults.string(forKey: key),
           (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            picker.directoryURL = URL(fileURLWithPath: path, isDirectory: true)
        }
        guard picker.runModal() == .OK else { return [] }
        let files = picker.urls.filter { isSupportedMedia($0, types) }
        if let last = files.last {
            defaults.set(last.deletingLastPathComponent().path, forKey: key)
        }
        return files
    }

    /// Stage picker selections for inspection before allowing them into the queue.
    func addFiles() {
        guard !loadingDrop else { return }
        enqueue(selectMedia(multiple: true, types: MediaTypes.all))
    }

    /// Load Finder item providers in order and route the results to the active workflow.
    func dropFiles(_ providers: [NSItemProvider]) -> Bool {
        let target = tab
        guard !loadingDrop else { return false }
        guard target == .properties || (target == .joining ? !joining : !inspecting) else { return false }
        if target == .properties {
            guard !readingProperties else { return false }
            guard providers.count == 1 else {
                propertiesStatus = "Drop one file at a time."
                return false
            }
        }
        if target == .metadata {
            guard !running, !joining, !metadataDraft.editing else { return false }
            guard providers.count == 1 else {
                metadataStatus = "Drop one media file at a time."
                return false
            }
        }
        let fileProviders = providers.filter { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }
        guard !fileProviders.isEmpty else { return false }
        loadingDrop = true
        let group = DispatchGroup()
        var files: [Int: URL] = [:]
        for (index, provider) in fileProviders.enumerated() {
            group.enter()
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                let url = (item as? URL)
                    ?? (item as? Data).flatMap { URL(dataRepresentation: $0, relativeTo: nil) }
                DispatchQueue.main.async {
                    if let url { files[index] = url }
                    group.leave()
                }
            }
        }
        // Apply the loaded URLs in their received order even if the providers finish out of order.
        group.notify(queue: .main) {
            self.loadingDrop = false
            defer { self.showPendingFileSoon() }
            let dropped = files.keys.sorted().compactMap { files[$0] }
            if target == .properties {
                guard let source = dropped.first else {
                    self.propertiesStatus = "Could not read the dropped file."
                    return
                }
                self.pendingProperties = nil
                self.inspectProperties(source)
            } else if target == .metadata {
                guard !self.running, !self.inspecting, !self.joining, !self.metadataDraft.editing else { return }
                guard let source = dropped.first, self.isSupportedMedia(source) else {
                    self.metadataStatus = "Drop a single MKV, MP4, M4V, MOV or television recording (TS, M2TS, MTS) file."
                    return
                }
                self.setMetadataSource(source)
            } else if target == .joining {
                guard !self.joining else { return }
                self.appendJoinClips(dropped)
            } else {
                self.enqueue(dropped, fromDrop: true)
            }
        }
        return true
    }

    /// Add files opened from Finder or dropped on the Dock icon to the tab in view.
    fileprivate func openFiles(_ urls: [URL]) {
        let files = urls.filter { isSupportedMedia($0, MediaTypes.all) }
        guard !files.isEmpty else { return }
        let allVideo = files.allSatisfy { isSupportedMedia($0) }
        if tab == .joining && !joining && files.allSatisfy({ isSupportedMedia($0, MediaTypes.joinTypes) }) {
            appendJoinClips(files)
        } else if tab == .properties && files.count == 1 {
            showProperties(of: files[0])
        } else if tab == .metadata && files.count == 1 && allVideo && !metadataDraft.editing {
            showMetadata(of: files[0])
        } else {
            tab = .remuxing
            openedWhileBusy.append(contentsOf: files)
            addOpenedFiles()
        }
    }

    private func addOpenedFiles() {
        guard !inspecting, !openedWhileBusy.isEmpty else { return }
        let files = openedWhileBusy
        openedWhileBusy = []
        enqueue(files, fromDrop: true)
    }

    /// Command-O chooses files for whichever tab is in view.
    fileprivate func openForCurrentTab() {
        switch tab {
        case .remuxing, .queue: if !inspecting { addFiles() }
        case .joining: addJoinClips()
        case .properties: choosePropertiesSource()
        case .metadata: if !metadataDraft.editing { chooseMetadataSource() }
        }
    }

    /// Reorder join clips by dragging.
    func moveJoinClips(from offsets: IndexSet, to destination: Int) {
        guard !joining else { return }
        joinList.move(fromOffsets: offsets, toOffset: destination)
    }

    /// Files that Properties can switch between.
    fileprivate var knownFiles: [URL] {
        var seen = Set<URL>()
        return (propertiesHistory + sources + joinSources).filter { seen.insert($0.standardizedFileURL).inserted }
    }

    /// The model with the whole-file measurements put in; changed whenever either one changes.
    fileprivate func refreshPropertiesModel() {
        propertiesModel = propertiesBase?.applying(scan: scanDocuments)
    }

    /// True once there is a report to copy, save or search.
    var hasPropertiesReport: Bool { propertiesModel != nil }

    /// What Copy Report and the raw views work on: the grouped report, or the tool's own report on screen.
    var propertiesText: String {
        guard let model = propertiesModel else { return "" }
        switch propertiesMode {
        case .grouped:
            return model.reportText(level: propertiesLevel, search: propertiesSearch, show: propertiesShow, appVersion: appVersionDetail,
                                    date: PropertiesExport.dateText(Date()))
        case .mediaInfo: return propertiesLevel == .everything && !model.mediaInfoFullText.isEmpty ? model.mediaInfoFullText : model.mediaInfoText
        case .ffprobe: return model.ffprobeText
        case .measurements: return analysisSections.joined(separator: "\n\n")
        }
    }

    /// Save the report on screen: grouped text or JSON, or the raw text of the tool being shown.
    func saveReport() {
        guard let source = propertiesSource, let model = propertiesModel else { return }
        var failure: String?
        let name = source.deletingPathExtension().lastPathComponent
        if propertiesMode == .grouped {
            var whole = model
            whole.raw["scanText"] = .array(analysisSections.map { .string($0) })
            failure = PropertiesExport.save(model: whole, level: propertiesLevel, search: propertiesSearch, show: propertiesShow,
                                            appVersion: appVersionDetail, name: name, directory: source.deletingLastPathComponent(),
                                            unfinished: analysing)
        } else {
            let json = propertiesMode == .ffprobe
            failure = PropertiesExport.saveRaw(propertiesText + (analysing ? "\n\nThe whole-file analysis was still running when this report was saved." : ""),
                                               name: name + " " + propertiesMode.rawValue.lowercased(), suffix: json ? "json" : "txt",
                                               directory: source.deletingLastPathComponent())
        }
        if let failure { propertiesStatus = failure }
    }

    /// Accept a regular file of one of these types. Remuxing takes video and audio; other tabs take video.
    private func isSupportedMedia(_ url: URL, _ types: [String] = MediaTypes.fileTabs) -> Bool {
        url.isFileURL && types.contains(url.pathExtension.lowercased()) &&
            (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) != true
    }

    /// Deduplicate source selections and apply saved defaults only when starting an empty batch.
    private func enqueue(_ files: [URL], fromDrop: Bool = false) {
        guard !inspecting else { return }
        let supported = files.filter { isSupportedMedia($0, MediaTypes.all) }
        if supported.count == 1 { offerToFileTabs(supported[0]) }
        var queued = Set(sources.map { $0.standardizedFileURL })
        let added = supported.filter { queued.insert($0.standardizedFileURL).inserted }
        if fromDrop, let last = added.last {
            UserDefaults.standard.set(last.deletingLastPathComponent().path, forKey: "lastMediaDirectory")
        }
        if fromDrop && supported.isEmpty && !running {
            status = "Drop video or audio files to add them."
        }
        guard !added.isEmpty else { return }
        if sources.isEmpty && pendingJobs.isEmpty && activeJob == nil {
            // An audio format chosen for an earlier batch does not carry over to new files.
            if options.isAudio { options.format = QueueOptions().format }
            options.renameVideo = UserDefaults.standard.bool(forKey: TrackTitleDefaults.video)
            options.renameAudio = UserDefaults.standard.bool(forKey: TrackTitleDefaults.audio)
            options.renameSubtitles = UserDefaults.standard.bool(forKey: TrackTitleDefaults.subtitle)
            options.includeSubtitles = SubtitleDefaults.keepsSubtitles
            let captionFormats = SubtitleDefaults.captionFormats
            options.cea608 = captionFormats.contains(608)
            options.cea708 = captionFormats.contains(708)
            options.trashSourceAfterExport = UserDefaults.standard.bool(forKey: RemuxSettings.trashSourceKey)
        }
        sources.append(contentsOf: added)
        inspect(added)
    }

    /// Retry the sources whose initial inspection failed.
    func retryInspection() {
        inspect(inspectionFailures)
    }

    /// Probe source files off the main actor and retain diagnostics for unrecognized files.
    private func inspect(_ files: [URL]) {
        guard let script = engine else {
            inspectionFailures.append(contentsOf: files.filter { !inspectionFailures.contains($0) })
            status = "The app bundle is missing its remux engine."
            transcript.append(WorkerDiagnostics.record("Inspecting files", reason: status) + "\n")
            return
        }
        inspecting = true
        inspectionFailures.removeAll { files.contains($0) }
        Task {
            if !running, !(await checkTools(script)) {
                inspectionFailures.append(contentsOf: files)
                inspecting = false
                status = "Tool setup did not complete. Retry inspection when ready."
                return
            }
            // The person's picture settings reach this worker too, so the cover size it predicts follows a lowered setting.
            let pictureEnvironment = PictureSettings.environment
            let (results, failures) = await Task.detached {
                var found: [URL: QueueInspection] = [:]
                var failures: [(URL, String)] = []
                for url in files {
                    let worker = Process()
                    let pipe = Pipe()
                    worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                    worker.arguments = ["-B", "-X", "faulthandler", script.path, "--queue-inspect", url.path]
                    var environment = ProcessInfo.processInfo.environment
                    environment["MEEDYA_APP_VERSION"] = appVersionDetail
                    environment.merge(pictureEnvironment) { _, new in new }
                    worker.environment = environment
                    worker.standardOutput = pipe
                    worker.standardError = pipe
                    do {
                        try worker.run()
                        try? pipe.fileHandleForWriting.close()
                        let data = pipe.fileHandleForReading.readDataToEndOfFile()
                        worker.waitUntilExit()
                        if worker.terminationStatus == 0,
                           var result = try? JSONDecoder().decode(QueueInspection.self, from: data), !result.capabilities.isEmpty {
                            // The same JSON read again for the option rules (#388); a failure leaves `facts` nil.
                            result.facts = try? JSONDecoder().decode(OptionFacts.self, from: data)
                            found[url] = result
                        } else {
                            let detail = String(decoding: data, as: UTF8.self)
                                .trimmingCharacters(in: .whitespacesAndNewlines)
                            let reason = worker.terminationStatus == 0
                                ? "The worker returned no usable track information."
                                : WorkerDiagnostics.termination(worker)
                            let diagnostic = WorkerDiagnostics.record("Inspecting \(url.lastPathComponent)",
                                                                      reason: reason, output: detail)
                            failures.append((url, detail.isEmpty ? diagnostic : "\(diagnostic)\n\(detail)"))
                        }
                    } catch {
                        let diagnostic = WorkerDiagnostics.record("Launching inspection for \(url.lastPathComponent)",
                                                                  reason: WorkerDiagnostics.reason(error))
                        failures.append((url, diagnostic))
                    }
                }
                return (found, failures)
            }.value
            inspections.merge(results) { _, latest in latest }
            detectAuro(files.filter { hasLosslessAudio($0) && sources.contains($0) })
            chooseUsableFormats(for: files)
            for (url, detail) in failures {
                inspectionFailures.append(url)
                transcript.append("Could not inspect \(url.lastPathComponent):\n\(detail)\n")
            }
            inspecting = false
            if !running {
                status = inspectionFailures.isEmpty ? "Ready to add to queue." : "Could not inspect \(inspectionFailures.count) file(s)."
            }
        }
    }

    /// Clear staged inputs and overrides while keeping jobs already queued.
    func clear() {
        let removed = Set(sources)
        sources.removeAll()
        releaseAuroChecks(removed)
        inspections.removeAll()
        overrides.removeAll()
        alacOverrides.removeAll()
        editedChapters.removeAll()
        inspectionFailures.removeAll()
        if !running {
            status = pendingJobs.isEmpty ? "Add video or audio files to begin." : "Queue ready."
        }
    }

    /// Remove one staged file without discarding options for other files.
    func removeSource(_ source: URL) {
        guard !inspecting else { return }
        removeSources([source])
        if !running {
            if sources.isEmpty {
                status = pendingJobs.isEmpty ? "Add video or audio files to begin." : "Queue ready."
            } else if inspectionFailures.isEmpty {
                status = "Ready to add to queue."
            } else {
                status = "Could not inspect \(inspectionFailures.count) file(s)."
            }
        }
    }

    /// Only a file with lossless sound can hold Auro-3D.
    private func hasLosslessAudio(_ source: URL) -> Bool {
        inspections[source]?.capabilities.contains { $0.hasPrefix("companion-") } ?? false
    }

    /// Discard staging and inspection data belonging to removed inputs.
    private func removeSources(_ removed: Set<URL>) {
        sources.removeAll { removed.contains($0) }
        withdraw(removed)
        inspectionFailures.removeAll { removed.contains($0) }
        for source in removed {
            inspections.removeValue(forKey: source)
            overrides.removeValue(forKey: source)
            alacOverrides.removeValue(forKey: source)
            customNames.removeValue(forKey: source)
            remuxRanges.removeValue(forKey: source)
        }
        releaseAuroChecks(removed)
    }

    /// Remove a waiting job and release the reserved destination path.
    func removePendingJob(_ id: UUID) {
        guard !running else { return }
        guard let index = pendingJobs.firstIndex(where: { $0.id == id }) else { return }
        reservedDestinations.remove(pendingJobs.remove(at: index).destinationKey)
        if pendingJobs.isEmpty && sources.isEmpty { status = "Add video or audio files to begin." }
    }

    /// Look at a job that stopped for a detail that was not on the agreed list. The person can run it again with those
    /// details added to what it may leave out, or close the review. Nothing was saved by the stopped job.
    func review(_ stopped: UUID) {
        guard let review = stoppedReviews.first(where: { $0.id == stopped }) else { return }
        let format = URL(fileURLWithPath: review.job.destinationKey).pathExtension.uppercased()
        let agreeable = review.items.allSatisfy(\.canBeAgreed)
        let message = LossNotice.reviewMessage(
            name: review.job.name, format: format, items: review.items,
            movesOriginal: review.job.trashesSourceAfterExport || review.job.replacesOriginal,
            replaces: review.job.replacesOriginal)
        let runAgain = LossDialog.stoppedJob(message: message, items: review.items, canRunAgain: agreeable,
                                             onOpenLog: openLogs)
        guard runAgain, !running,
              let arguments = LossNotice.jobAdding(review.items, to: review.job.arguments) else { return }
        var job = review.job
        job.arguments = arguments
        job.agreedCount = LossNotice.ids(review.items).count + review.job.agreedCount
        // The job goes back to the front of the queue, and its output name is reserved again.
        reservedDestinations.insert(job.destinationKey)
        pendingJobs.insert(job, at: 0)
        stoppedReviews.removeAll { $0.id == stopped }
        status = "\(job.name) is back at the front of the queue without those details."
    }

    /// Remove a stopped job from the list without running it again.
    func dismissReview(_ stopped: UUID) {
        stoppedReviews.removeAll { $0.id == stopped }
    }

    /// Open a file whose lookup was held in the Metadata tab and start the manual lookup, where a match can be
    /// picked, another name searched or an ID entered.
    func resolveHeld(_ held: HeldLookup) {
        guard !running, !inspecting, !joining, !loadingDrop else { return }
        let url = URL(fileURLWithPath: held.path)
        guard FileManager.default.fileExists(atPath: url.path) else {
            queueResult = "The file \(held.file) is no longer at \(url.path)."
            return
        }
        tab = .metadata
        setMetadataSource(url)
        heldLookups.removeAll { $0.id == held.id }
        Task { @MainActor in
            // Wait for the reading of the file to finish, then start the lookup the person asked for.
            while running { try? await Task.sleep(nanoseconds: 100_000_000) }
            searchAndTag()
        }
    }

    func dismissHeld(_ held: UUID) {
        heldLookups.removeAll { $0.id == held }
    }

    /// Reveal the folder containing worker and diagnostic logs.
    func openLogs() {
        let folder = WorkerDiagnostics.folder
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            NSWorkspace.shared.open(folder)
        } catch {
            status = error.localizedDescription
        }
    }

    /// Reveal the folders where successful output files were published.
    func openOutput() {
        for folder in lastOutputFolders {
            NSWorkspace.shared.open(folder)
        }
    }

    private var engine: URL? {
        Bundle.main.url(forResource: "remux_helper", withExtension: "py")
    }

    /// Open the interactive worker for one selected input.
    func advanced() {
        guard !running, let script = engine else { return }
        let selected = sources.count == 1 ? sources : selectMedia(multiple: false, types: MediaTypes.video)
        guard let source = selected.first else { return }
        guard isSupportedMedia(source, MediaTypes.video) else {
            status = "Advanced works with MKV, MP4 and MOV files."
            return
        }
        running = true
        progressValue = 0
        transcript = ""
        status = source.lastPathComponent
        Task {
            let success = await run(script, arguments: [source.path], name: source.lastPathComponent) { _ in }
            status = success ? "Ready for another file." : "The operation failed. See the log."
            running = false
        }
    }

    /// Let the user select one local file for MediaInfo inspection.
    func choosePropertiesSource() {
        guard !readingProperties, !loadingDrop else { return }
        let picker = NSOpenPanel()
        picker.title = "Choose a file to inspect"
        picker.canChooseDirectories = false
        picker.allowsMultipleSelection = false
        picker.directoryURL = propertiesSource?.deletingLastPathComponent()
        guard picker.runModal() == .OK, let source = picker.url else { return }
        pendingProperties = nil
        inspectProperties(source)
    }

    /// A single file added to Remuxing or Joining is also the file Properties and Metadata show next.
    private func offerToFileTabs(_ source: URL) {
        pendingProperties = source
        if isSupportedMedia(source) { pendingMetadata = source }
    }

    /// Read the waiting file when its tab is open. Waiting until then avoids work nobody looks at.
    private func showPendingFile() {
        if tab == .properties, !readingProperties, let source = pendingProperties {
            pendingProperties = nil
            inspectProperties(source)
        } else if tab == .metadata, let source = pendingMetadata {
            // Unsaved edits are never replaced.
            if metadataDraft.editing {
                pendingMetadata = nil
            } else if source == metadataSource && metadataDocument != nil {
                pendingMetadata = nil
            } else if !running, !inspecting, !joining, !loadingDrop {
                // Keep the Run Log, which may describe the job that just finished.
                setMetadataSource(source, keepingLog: true)
            } else {
                metadataStatus = "\(source.lastPathComponent) will be read when the current task finishes."
            }
        }
    }

    /// Wait until the current change has finished, so a job about to start keeps priority.
    private func showPendingFileSoon() {
        Task { showPendingFile() }
    }

    /// Open a listed file on the Properties tab.
    fileprivate func showProperties(of source: URL) {
        pendingProperties = source
        tab = .properties
    }

    /// Open a listed file on the Metadata tab.
    /// Open the chapter editor on a file: to edit its own chapters (Metadata) or the chapters its remux will write.
    fileprivate func showChapters(of source: URL, forRemux: Bool) {
        guard let script = engine, !running, !inspecting, !joining else { return }
        if forRemux {
            let format = (overrides[source] ?? options).format
            chapterTarget = ChapterTarget(source: source, purpose: .newOutput(format), script: script,
                                          existing: editedChapters[source])
        } else {
            chapterTarget = ChapterTarget(source: source, purpose: .replaceFile, script: script, existing: nil)
        }
    }

    /// What the editor decided. Chapters for a remux are kept with the file; a saved file is read again.
    fileprivate func finishChapters(_ target: ChapterTarget, _ outcome: ChapterOutcome) {
        chapterTarget = nil
        switch outcome {
        case .closed:
            break
        case .saved(let files):
            if let shown = metadataSource, files.contains(shown) { viewMetadata(afterSave: "Chapters saved. The previous file is in Trash.") }
        case .use(let document):
            if case .newOutput = target.purpose { editedChapters[target.source] = document }
        }
    }

    fileprivate func showMetadata(of source: URL) {
        pendingMetadata = source
        tab = .metadata
    }

    /// Measure the whole file in the background, replacing any earlier measurement.
    fileprivate func analyseProperties(_ source: URL, again: Bool = false) {
        let stages = analysisChoices.stages
        // Size and modification date tell a rewritten file from the one already measured.
        let attributes = try? FileManager.default.attributesOfItem(atPath: source.path)
        let modified = (attributes?[.modificationDate] as? Date)?.timeIntervalSinceReferenceDate ?? 0
        let version = "\(attributes?[.size] ?? "") \(modified)"
        let key = [source.path, version, stages].joined(separator: "\n")
        // Switching the report detail must not repeat a measurement already made.
        guard again || key != analysisKey else { return }
        stopAnalysis()
        analysisKey = key
        analysisFinished = false
        analysisSections = []
        scanDocuments = []
        refreshPropertiesModel()
        guard !stages.isEmpty else { return }
        guard let script = engine?.deletingLastPathComponent().appendingPathComponent("media_analysis.py") else {
            analysisStatus = "The app bundle is missing the file analysis."
            return
        }
        analysisRun += 1
        let current = analysisRun
        let process = Process()
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = ["-B", "-u", script.path, source.path, stages]
        process.standardOutput = output
        process.standardError = output
        analysisStatus = "Starting the whole-file analysis…"
        do {
            try process.run()
        } catch {
            analysisStatus = "The analysis could not start: \(error.localizedDescription)"
            return
        }
        try? output.fileHandleForWriting.close()
        analysisProcess = process
        Task {
            var problem = ""
            do {
                for try await line in output.fileHandleForReading.bytes.lines {
                    // Output from a replaced or stopped measurement is ignored.
                    guard current == analysisRun else { return }
                    if line.hasPrefix("MEEDYA_ANALYSIS_STATUS=") {
                        analysisStatus = String(line.dropFirst("MEEDYA_ANALYSIS_STATUS=".count))
                    } else if line.hasPrefix("MEEDYA_ANALYSIS="),
                              let text = try? JSONDecoder().decode(
                                String.self, from: Data(line.dropFirst("MEEDYA_ANALYSIS=".count).utf8)) {
                        analysisSections.append(text)
                    } else if line.hasPrefix("MEEDYA_ANALYSIS_FACTS="),
                              let document = try? JSONDecoder().decode(PropScanDocument.self, from: Data(line.dropFirst("MEEDYA_ANALYSIS_FACTS=".count).utf8)) {
                        // The same figures as the text, put into each track's section of the grouped view.
                        scanDocuments.append(document)
                        refreshPropertiesModel()
                    } else {
                        problem = line
                    }
                }
            } catch {
                problem = error.localizedDescription
            }
            // Waiting off the main actor stops a newer measurement from starting underneath this one.
            await Task.detached { process.waitUntilExit() }.value
            guard current == analysisRun else { return }
            analysisFinished = process.terminationStatus == 0
            switch process.terminationStatus {
            case 0: analysisStatus = ""
            // The report names what failed. Choosing the file again measures it again.
            case 3: analysisStatus = "Some measurements failed. See the report below."
            default: analysisStatus = "The analysis failed. \(problem)"
            }
            analysisProcess = nil
        }
    }

    /// Stop the current measurement and the tool it is running.
    fileprivate func stopAnalysis(by user: Bool = false) {
        analysisRun += 1
        analysisProcess?.terminate()
        analysisProcess = nil
        analysisStatus = user ? "Analysis stopped." : ""
    }

    var analysing: Bool { analysisProcess != nil }

    /// Let the app delegate end a measurement before quitting.
    func stopMeasuring() {
        stopAnalysis()
        propertiesRun += 1
        propertiesProcess?.terminate()
        propertiesProcess = nil
    }

    /// Read the file with the worker's --properties command (FFprobe, MediaInfo and our own checks, D-192) and show each
    /// revision as it arrives. A file already read and unchanged is shown again without reading it.
    fileprivate func inspectProperties(_ source: URL, changingDetail: Bool = false) {
        guard !readingProperties else { return }
        guard source.isFileURL, (try? source.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else {
            propertiesStatus = "Choose a regular media file."
            return
        }
        propertiesSource = source
        propertiesHistory = Array(([source] + propertiesHistory.filter { $0 != source }).prefix(20))
        propertiesStatus = ""
        // Choosing a file again retries a measurement that was stopped or failed.
        analyseProperties(source, again: !changingDetail && !analysisFinished && !analysing)
        let values = try? source.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        let stamp = "\(values?.fileSize ?? -1) \(values?.contentModificationDate?.timeIntervalSinceReferenceDate ?? 0)"
        if let kept = propertiesKept[source], kept.stamp == stamp {
            propertiesBase = kept.model
            refreshPropertiesModel()
            showPendingFile()
            return
        }
        propertiesBase = nil
        refreshPropertiesModel()
        guard let script = engine else {
            propertiesStatus = "The app bundle is missing its worker."
            return
        }
        propertiesProgress = "Starting…"
        readingProperties = true
        propertiesRun += 1
        let current = propertiesRun
        let mediaInfo = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/mediainfo")
        Task {
            var failure = ""
            do {
                let (process, output) = try PropertiesWorker.launch(script: script, source: source, mediaInfo: mediaInfo, build: appVersionDetail)
                propertiesProcess = process
                for try await line in PropertiesWorker.lines(output.fileHandleForReading) {
                    guard current == propertiesRun else { break }
                    switch PropertiesLine.parse(line) {
                    case .file(let path):
                        if let model = await Task.detached(priority: .userInitiated, operation: { PropertiesWorker.load(path) }).value {
                            guard current == propertiesRun else { break }
                            propertiesBase = model
                            refreshPropertiesModel()
                        }
                    case .status(let text): propertiesProgress = text
                    case .error(let text): failure = text
                    case .other(let text): if !text.isEmpty { failure = text }
                    }
                }
                await Task.detached { process.waitUntilExit() }.value
                if failure.isEmpty, process.terminationStatus != 0, propertiesBase == nil { failure = "The file could not be read." }
            } catch {
                failure = error.localizedDescription
            }
            guard current == propertiesRun else { return }
            propertiesProcess = nil
            propertiesProgress = ""
            propertiesStatus = propertiesBase == nil ? failure : ""
            if let model = propertiesBase, model.revision >= 2 {
                propertiesKept[source] = (stamp, model)
                for old in propertiesKept.keys where !propertiesHistory.contains(old) { propertiesKept[old] = nil }
            }
            readingProperties = false
            // A newer file may have been added while this one was being read.
            showPendingFile()
        }
    }

    /// Select one eligible Metadata input through the native picker.
    func chooseMetadataSource() {
        guard !running, !inspecting, !joining, !loadingDrop,
              let source = selectMedia(multiple: false).first else { return }
        setMetadataSource(source)
    }

    /// Set the selected file and immediately start reading its embedded metadata.
    private func setMetadataSource(_ source: URL, keepingLog: Bool = false) {
        pendingMetadata = nil
        metadataSource = source
        viewMetadata(keepingLog: keepingLog)
    }

    /// Read local file and track tags without loading catalog credentials.
    func viewMetadata(afterSave message: String = "", keepingLog: Bool = false) {
        guard !running, !inspecting, !joining, !loadingDrop, let source = metadataSource else { return }
        metadataDocument = nil
        guard let script = engine else {
            metadataStatus = "Could not read metadata. The app bundle is missing its worker."
            return
        }
        running = true
        if message.isEmpty && !keepingLog { transcript = "" }
        metadataStatus = "Reading metadata…"
        Task {
            var document: MetadataDocument?
            let success = await run(script, arguments: ["--metadata-inspect", source.path],
                                    name: source.lastPathComponent, metadata: { document = $0 }) { _ in }
            metadataStatus = success && document != nil ? message : "Could not read metadata. See the Run Log."
            if !message.isEmpty && (!success || document == nil) { metadataStatus = message + " " + metadataStatus }
            metadataDraft = MetadataDraft()
            metadataDocument = success ? document : nil
            running = false
        }
    }

    /// Confirm same-path replacement or choose a package destination before invoking the verified editor.
    fileprivate func saveMetadata(_ document: MetadataDocument, fields: [String: String], tracks: [String: String],
                                  trackProperties: [String: [String: String]], replaceOriginal: Bool) {
        guard !running, !inspecting, !joining, let script = engine, let source = metadataSource else { return }
        let destination: String?
        if replaceOriginal {
            guard document.replaceAllowed else { return }
            let confirmation = NSAlert()
            confirmation.messageText = "Replace the original file?"
            confirmation.informativeText = "Save the verified edits at the current path for \(source.lastPathComponent). The original will move to the system Trash. Existing sidecars will stay as they are."
            confirmation.alertStyle = .warning
            confirmation.addButton(withTitle: "Cancel")
            confirmation.addButton(withTitle: "Replace Original").hasDestructiveAction = true
            guard confirmation.runModal() == .alertSecondButtonReturn else { return }
            destination = nil
        } else {
            let picker = NSOpenPanel()
            picker.title = "Choose where to save the tagged copy"
            picker.message = "The package is saved in a new folder named “\(source.deletingPathExtension().lastPathComponent) - library package”."
            picker.canChooseFiles = false
            picker.canChooseDirectories = true
            picker.canCreateDirectories = true
            picker.directoryURL = source.deletingLastPathComponent()
            guard picker.runModal() == .OK, let folder = picker.url else { return }
            destination = folder.path
        }
        let edits = MetadataEdits(revision: document.revision, fields: fields, tracks: tracks,
                                  trackProperties: trackProperties, destination: destination, replaceOriginal: replaceOriginal)
        guard let data = try? JSONEncoder().encode(edits) else {
            metadataStatus = "Could not prepare the metadata changes."
            return
        }
        running = true
        transcript = ""
        metadataStatus = replaceOriginal ? "Verifying edits before replacing the original…" : "Exporting a verified library package…"
        Task {
            let success = await run(script, arguments: ["--metadata-edit", source.path],
                                    name: source.lastPathComponent, metadataEdits: String(decoding: data, as: UTF8.self)) { _ in }
            running = false
            if success && replaceOriginal {
                viewMetadata(afterSave: "Edits saved at the original path. The previous file is in Trash.")
            } else if success {
                metadataDraft.resetEdits()
                metadataStatus = "Library package exported. The original file is unchanged."
            } else {
                metadataStatus = "Could not save the edits. See the Run Log below."
            }
        }
    }

    /// Run standalone catalog lookup and report whether its package was saved.
    func searchAndTag() {
        guard !running, !inspecting, !joining, !loadingDrop, let script = engine, let source = metadataSource else { return }
        running = true
        transcript = ""
        metadataStatus = "Looking up metadata for \(source.lastPathComponent)…"
        Task {
            let success = await run(script, arguments: ["--metadata", source.path], name: source.lastPathComponent) { _ in }
            metadataStatus = success ? "" : "The metadata operation failed. See the Run Log."
            running = false
        }
    }

    /// A remux or join can be stopped. Tool setup and metadata work cannot.
    var canStop: Bool { running && !stopping && (activeJob != nil || joining) }

    /// Ask, then end the running remux or join. The worker removes what it had not finished.
    func stopJob() {
        guard canStop else { return }
        let job = activeJob?.id
        let alert = NSAlert()
        alert.messageText = joining ? "Stop joining?" : "Stop this remux?"
        alert.informativeText = joining
            ? "The unfinished joined file is removed. Your clips are not changed."
            : "The unfinished output is removed and your source file is not changed. A queued job goes back to "
                + "the front of the queue, and the queue stops."
        alert.addButton(withTitle: "Keep Running")
        alert.addButton(withTitle: "Stop")
        // The job may have ended while the question was open.
        guard alert.runModal() == .alertSecondButtonReturn, canStop else { return }
        guard activeJob?.id == job else {
            // That job ended while the question was open. Ask about the one running now.
            Task { stopJob() }
            return
        }
        stopRunningJob()
    }

    private func stopRunningJob() {
        stopRequested = true
        stopping = true
        status = "Stopping…"
        if let worker = stoppableWorker, worker.isRunning { worker.terminate() }
    }

    /// Put a stopped single remux back in the list, with the options it had.
    private func restore(_ job: QueuedRemux) {
        guard !sources.contains(job.source), let inspection = job.inspection else { return }
        sources.append(job.source)
        inspections[job.source] = inspection
        overrides[job.source] = job.override
        alacOverrides[job.source] = job.alacOverride
        customNames[job.source] = job.typedName
        // The trim comes back too: without it the file would be queued whole, and a replace option could then replace the original.
        remuxRanges[job.source] = job.trimRange
        if hasLosslessAudio(job.source) { detectAuro([job.source]) }
    }

    private func clearStop() {
        stopRequested = false
        stopping = false
    }

    /// Keep the Mac awake while any work runs (a join, a remux, a read of a file, an analysis), when the setting is on.
    /// The hold is let go as soon as nothing is running, and by `AwakeKeeper.releaseAll` as the app quits.
    private func refreshAwake() {
        if running || joining || inspecting || readingProperties || analysisProcess != nil {
            if awakeHold == nil {
                awakeHold = AwakeKeeper.shared.hold("processing files")
                AwakeKeeper.shared.say = { [weak self] line in
                    // After the Run Log is cleared for a new job, not before.
                    DispatchQueue.main.async { self?.appendToTranscript(line + "\n") }
                }
            }
        } else {
            awakeHold = nil
        }
    }

    /// Listen for the person asking for a logout, restart or shut down.
    func watchForPowerOff() {
        guard powerObserver == nil else { return }
        powerObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.willPowerOffNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.powerOffAsked = Date() }
        }
    }

    func stopWatchingPowerOff() {
        if let powerObserver { NSWorkspace.shared.notificationCenter.removeObserver(powerObserver) }
        powerObserver = nil
    }

    /// What still holds work in the app, in words, or nil: nothing may be done to the Mac meanwhile (D-149).
    fileprivate var finishBlocker: String? {
        if running || joining || activeJob != nil { return "a job is still running" }
        if !pendingJobs.isEmpty { return "jobs are still waiting" }
        let chapters = ChapterEditorModel.unsavedWork
        if chapters.dirty || chapters.saving != nil || chapterTarget != nil || !editedChapters.isEmpty {
            return "the chapter editor is open or has chapter changes that are not saved"
        }
        if metadataDraft.editing || metadataDraft.hasEdits { return "metadata changes are not saved" }
        if trimming != nil || editor != nil { return "a window for a file is open" }
        return nil
    }

    /// After the whole queue has run: count down, and then, only if the person chose it, sleep, restart or shut down.
    fileprivate func finishQueue(_ outcome: QueueOutcome) async {
        let choice = finishOverride ?? CompletionChoice.setting(in: UserDefaults.standard)
        finishOverride = nil
        switch CompletionRules.decide(choice: choice, alsoIfFailed: CompletionChoice.alsoIfFailed(in: UserDefaults.standard),
                                      outcome: outcome, blocker: finishBlocker, permission: AutomationModel.checker()) {
        case .skip(let why):
            if !why.isEmpty { appendToTranscript(why + "\n") }
        case .countdown(let chosen):
            appendToTranscript("When the queue finished, the Mac was set to \(chosen.verb) after a countdown of \(CompletionRules.seconds) seconds.\n")
            let ending = await CompletionAlerts.countdown(chosen, announce: { self.announce("Queue finished", $0) })
            guard ending == .go else { appendToTranscript(CountdownWindow.words(ending) + "\n"); return }
            // Looked at again: something may have been started or opened during the countdown.
            if let blocker = finishBlocker {
                appendToTranscript("The Mac was left as it is, because \(blocker).\n")
                return
            }
            let result = CompletionAlerts.perform(chosen)
            appendToTranscript(CompletionWords.result(chosen, result) + "\n")
            if result == .done, chosen != .sleep {
                // macOS asks the other apps to save and the person may cancel there: say so if the Mac is still here.
                try? await Task.sleep(nanoseconds: 90_000_000_000)
                appendToTranscript("The Mac has not \(chosen == .restart ? "restarted" : "shut down"): macOS or an app cancelled it.\n")
            }
        }
    }

    /// Ask for permission while the user is still at the app, before it is needed.
    private func prepareNotifications() {
        guard Bundle.main.bundleIdentifier != nil else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    /// Tell the user a job ended, when they are using another app.
    private func announce(_ title: String, _ detail: String) {
        guard !NSApplication.shared.isActive else { return }
        NSApplication.shared.requestUserAttention(.informationalRequest)
        guard Bundle.main.bundleIdentifier != nil else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = detail
        content.sound = .default
        // Without permission this does nothing, and the Dock icon still bounces.
        UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
    }

    /// Choose a new output folder without creating a queued job.
    func chooseOutputFolder() {
        let picker = NSOpenPanel()
        picker.title = "Choose an output folder"
        picker.canChooseDirectories = true
        picker.canChooseFiles = false
        picker.canCreateDirectories = true
        picker.directoryURL = outputFolder
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        outputFolder = folder
    }

    /// A format of the same kind that keeps every recording detail, if this file can have one.
    private func lossless(for source: URL) -> String? {
        // No other format keeps what an MKV remux of an MKV cannot: they hold far fewer Matroska details.
        guard source.pathExtension.lowercased() != "mkv", let info = inspections[source] else { return nil }
        let selected = overrides[source] ?? options
        let candidates = selected.isAudio ? ["M4A"] : ["MOV", "MP4"]
        return candidates.first { info.formats(for: selected).contains($0) && info.lossItems(for: $0).isEmpty }
    }

    /// The details this file's job would not keep, each marked with the file's name.
    private func lossItems(for source: URL) -> [LossItem] {
        guard let info = inspections[source] else { return [] }
        let selected = overrides[source] ?? options
        return info.lossItems(for: selected.format).map { item in
            var named = item
            named.file = source.lastPathComponent
            named.path = source.path
            return named
        }
    }

    /// Whether the job for this file replaces the original (the old file goes to the Trash), as `prepareJobs` decides.
    private func replacesOriginal(_ source: URL) -> Bool {
        guard let info = inspections[source] else { return false }
        let selected = overrides[source] ?? options
        // An audio file or a complete copy never replaces or trashes its original.
        if selected.isAudio || info.copiesWhole(selected.format) { return false }
        return selected.overwrite && info.container == selected.format
    }

    /// Whether the job for this file moves the original to the Trash or replaces it.
    private func movesOriginal(_ source: URL) -> Bool {
        guard let info = inspections[source] else { return false }
        let selected = overrides[source] ?? options
        if selected.isAudio || info.copiesWhole(selected.format) { return false }
        return replacesOriginal(source) || selected.trashSourceAfterExport
    }

    /// Show the list of details a file would not keep, read-only, from the file row's Review… button.
    func reviewLosses(for source: URL) {
        let items = lossItems(for: source)
        guard !items.isEmpty else { return }
        let format = (overrides[source] ?? options).format
        LossDialog.review(title: "Details \(format) would not keep",
                          message: "\"\(source.lastPathComponent)\" saved as \(format) would not keep \(LossNotice.detailsWord(items.count)). "
                              + "Your original file is not changed.\n\n" + LossNotice.summary(items),
                          items: items, headings: [:])
    }

    /// The warning under a file: what its format would not keep. Nil when nothing is lost.
    func lossWarning(for source: URL) -> String? {
        LossNotice.fileWarning(format: (overrides[source] ?? options).format, items: lossItems(for: source))
    }

    /// The worst severity among a file's details, for the warning's symbol.
    func lossSymbol(for source: URL) -> String {
        (lossItems(for: source).map(\.severity).min { $0.rank < $1.rank } ?? .playback).symbol
    }

    /// Ask before any file loses a detail, such as where it was recorded or part of an MKV's structure. Each detail
    /// is listed with its value, what changes and how serious it is, and only the details shown are agreed to.
    /// Returns false to queue nothing.
    private func approveDetailLoss(_ files: [URL]) -> Bool {
        agreedBySetting = []
        let affected = files.compactMap { source -> (URL, String, [LossItem])? in
            let items = lossItems(for: source)
            return items.isEmpty ? nil : (source, (overrides[source] ?? options).format, items)
        }
        guard !affected.isEmpty else { return true }
        let everything = affected.flatMap { $0.2 }
        let moves = affected.contains { movesOriginal($0.0) }
        // The remembered choice covers cosmetic details only, and never a job that moves or replaces the original.
        if LossNotice.agreedBySetting(everything, choice: LossNotice.cosmeticChoice(), movesOriginal: moves) {
            agreedBySetting = Set(affected.map(\.0))
            return true
        }
        let count = everything.count
        var message = affected.count == 1
            ? "\"\(affected[0].0.lastPathComponent)\" saved as \(affected[0].1) would not keep \(LossNotice.detailsWord(count))."
            : "\(affected.count) files would not keep \(LossNotice.detailsWord(count)) between them."
        if moves {
            message += LossNotice.trashSentence(replaces: affected.count == 1 && replacesOriginal(affected[0].0),
                                                several: affected.count > 1)
        } else {
            message += affected.count == 1 ? " Your original file is not changed." : " Your original files are not changed."
        }
        let others = affected.compactMap { lossless(for: $0.0) }
        let canSwitch = others.count == affected.count
        let formats = Array(Set(others)).sorted()
        let names = formats.joined(separator: " or ")
        // A detail that can never be agreed to leaves no way to go on without it: only a change of format, or Cancel.
        let mayContinue = everything.allSatisfy(\.canBeAgreed)
        message += "\n\n" + LossNotice.summary(everything)
        if !mayContinue { message += "\n" + LossNotice.notAgreeable }
        // Only a format whose own list of lost details is empty is offered, so this is true whenever it is said.
        if canSwitch, let line = LossNotice.keepsAllLine(formats) { message += "\n" + line }
        let paths = affected.map { $0.0.path }
        let headings = Dictionary(affected.map {
            ($0.0.path, LossNotice.fileHeading(name: $0.0.lastPathComponent, path: $0.0.path, format: $0.1, among: paths))
        }, uniquingKeysWith: { first, _ in first })
        let (answer, remember) = LossDialog.ask(
            title: "Some details cannot be kept", message: message, items: everything, headings: headings,
            proceedTitle: mayContinue ? "Continue Without Them" : nil, switchTitle: canSwitch ? "Use \(names) Instead" : nil,
            rememberOffered: LossNotice.mayRemember(everything, movesOriginal: moves))
        switch answer {
        case .cancel:
            return false
        case .switchFormat:
            for (source, _, _) in affected {
                guard let format = lossless(for: source) else { continue }
                var choice = overrides[source] ?? options
                choice.format = format
                overrides[source] = choice
            }
            return true
        case .proceed:
            if remember { UserDefaults.standard.set(LossNotice.continueAndList, forKey: LossNotice.choiceKey) }
            return true
        }
    }

    /// Ask, for each recording that changes picture shape going into an MKV, which shape to declare, when the
    /// setting says to ask and the file has no choice of its own. Nil means the user cancelled.
    private func askPictureShapes(_ files: [URL]) -> [URL: String]? {
        var answers: [URL: String] = [:]
        for source in files {
            guard let info = inspections[source], let shapes = info.pictureShapes, shapes.count > 1 else { continue }
            let selected = overrides[source] ?? options
            guard ["MKV", "WEBM"].contains(selected.format),
                  selected.pictureShape == nil, PictureShapeChoice.setting() == "ask" else { continue }
            let alert = NSAlert()
            alert.messageText = "\(source.lastPathComponent) changes picture shape"
            alert.informativeText = "MKV can state only one shape for the whole file. Which one should it state? "
                + "The other part is kept, and a player will show it in the stated shape. MP4 and MOV keep every shape."
            let menu = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: 360, height: 26))
            for shape in shapes { menu.addItem(withTitle: "\(shape.name), shown at \(shape.times)") }
            alert.accessoryView = menu
            alert.addButton(withTitle: "Use This Shape")
            alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
            guard alert.runModal() == .alertFirstButtonReturn else { return nil }
            answers[source] = "choose:\(menu.indexOfSelectedItem + 1)"
        }
        return answers
    }

    /// The channels to save, or nil for all of them. A choice that names every channel is the same as no choice.
    private static func chosenProgrammes(_ options: QueueOptions, _ info: QueueInspection) -> [Int]? {
        let available = Set((info.programmes ?? []).map(\.number))
        guard available.count > 1, let chosen = options.programmes else { return nil }
        let kept = chosen.intersection(available)
        return kept == available || kept.isEmpty ? nil : kept.sorted()
    }

    /// The folder, name and problems of what a file in the list would be saved as with these options and this typed
    /// name, given the names already spoken for.
    fileprivate func plannedOutput(_ source: URL, options chosen: QueueOptions, typed: String?, reserved: Set<String>,
                                   listing: Bool = false) -> PlannedOutput? {
        guard let info = inspections[source] else { return nil }
        let plain = chosen.isAudio || info.copiesWhole(chosen.format)
        // A trimmed file is always a new file (D-156).
        let trimmed = !plain && trimRange(source) != nil
        let replaces = !plain && !trimmed && chosen.overwrite && info.container == chosen.format
        let sourceFolder = source.deletingLastPathComponent()
        let folder = useSourceFolder || replaces ? sourceFolder : outputFolder ?? sourceFolder
        let ext = chosen.format.lowercased()
        if replaces {
            var plan = OutputNamePlan(name: source.lastPathComponent)
            if reserved.contains(OutputNamer.reservationKey(folder: folder, name: plan.name)) {
                plan.errors = ["Already queued for replacement."]
            }
            return PlannedOutput(folder: folder, fileExtension: ext,
                                 defaultStem: source.deletingPathExtension().lastPathComponent, plan: plan,
                                 replaces: true)
        }
        var derived: [String] = []
        if !plain && chosen.package {
            derived.append("package")
        } else if !plain && chosen.includeSubtitles && ["MP4", "MOV"].contains(chosen.format) {
            derived.append("subtitles")
        }
        if RemuxSettings.keepsDataSidecar && MediaTypes.television.contains(source.pathExtension.lowercased()) {
            derived.append("data")
        }
        let workflow: OutputWorkflow = trimmed ? .trim : source.pathExtension.lowercased() == ext ? .remux
            : chosen.isAudio ? .audio : .convert
        let taken = OutputNamer.taken(in: folder, reserved: reserved, listing: listing)
        let fat = OutputNameRules.isFAT(folder.path)
        let standard = OutputNamer.defaultPlan(
            pattern: workflow.pattern(in: UserDefaults.standard),
            source: source.deletingPathExtension().lastPathComponent, extension: ext, folder: folder.path,
            derived: derived, fat: fat, taken: taken)
        let plan = typed.map {
            OutputNamer.typedPlan($0, extension: ext, folder: folder.path, derived: derived, fat: fat, taken: taken)
        } ?? standard
        return PlannedOutput(folder: folder, fileExtension: ext, defaultStem: OutputNameRules.split(standard.name).stem,
                             plan: plan, replaces: false)
    }

    /// The names the files in the list would get if they were all queued now, each keeping clear of the others.
    /// Typed names are placed first, so that a default never takes a name the person asked for.
    fileprivate func plannedOutputs(_ files: [URL], listing: Bool = false) -> [URL: PlannedOutput] {
        var reserved = reservedDestinations
        if let joinReservation { reserved.insert(joinReservation) }
        var planned: [URL: PlannedOutput] = [:]
        for source in files.filter({ customNames[$0] != nil }) + files.filter({ customNames[$0] == nil }) {
            guard let output = plannedOutput(source, options: overrides[source] ?? options, typed: customNames[source],
                                             reserved: reserved, listing: listing) else { continue }
            if output.plan.canUse {
                reserved.insert(OutputNamer.reservationKey(folder: output.folder, name: output.plan.name))
            }
            planned[source] = output
        }
        return planned
    }

    /// For the options sheet, which shows the name for options not yet saved.
    fileprivate func previewOutput(_ source: URL, options chosen: QueueOptions, typed: String?) -> PlannedOutput? {
        var reserved = reservedDestinations
        if let joinReservation { reserved.insert(joinReservation) }
        return plannedOutput(source, options: chosen, typed: typed, reserved: reserved)
    }

    /// Resolve file overrides, reserve unique destinations and snapshot the verified worker inputs.
    private func prepareJobs(_ ready: [URL]) -> [QueuedRemux] {
        guard !ready.isEmpty, !inspecting else { return [] }
        if !useSourceFolder && !(outputFolder.map { SavedChoices.folderExists($0.path) } ?? false) {
            outputFolder = nil
            chooseOutputFolder()
            guard outputFolder != nil else { return [] }
        }
        guard approveDetailLoss(ready) else { return [] }
        guard let shapeChoices = askPictureShapes(ready) else { return [] }
        // The names the list shows, read again from the drive.
        let names = plannedOutputs(runnable, listing: true)
        let jobs: [QueuedRemux] = ready.compactMap { source in
            guard let info = inspections[source] else { return nil }
            if let why = trimBlocker(source) {
                status = "\(source.lastPathComponent) was not queued. \(why)"
                transcript.append("Could not add \(source.lastPathComponent): \(why)\n")
                return nil
            }
            var selected = overrides[source] ?? options
            if selected.isAudio || info.copiesWhole(selected.format) {
                // Video options have no meaning for an audio file, and nothing may be replaced in place.
                selected.includeSubtitles = false
                selected.aac = false
                selected.addALAC = false
                selected.addFLAC = false
                selected.package = false
                selected.overwrite = false
                selected.renameVideo = false
                selected.renameAudio = false
                selected.renameSubtitles = false
                selected.trashSourceAfterExport = false
            }
            let trimmed = !selected.isAudio && !info.copiesWhole(selected.format) && trimRange(source) != nil
            if trimmed {
                // A trimmed file is always a new file, and the original is never moved (D-156).
                selected.overwrite = false
                selected.trashSourceAfterExport = false
                selected.package = false
            }
            guard let output = names[source], output.plan.canUse else {
                let why = names[source]?.plan.errors.joined(separator: " ") ?? "Its output name could not be worked out."
                status = "\(source.lastPathComponent) was not queued. \(why)"
                transcript.append("Could not add \(source.lastPathComponent): \(why)\n")
                return nil
            }
            // Use one publication path for an original so replacement and post-export Trash are mutually exclusive.
            let replacesOriginal = output.replaces
            let trashesSource = selected.trashSourceAfterExport && !replacesOriginal
            let sourceKey = source.standardizedFileURL
            let overlaps = pendingJobs + (activeJob.map { [$0] } ?? [])
            if overlaps.contains(where: { $0.source.standardizedFileURL == sourceKey &&
                                         ($0.trashesSourceAfterExport || trashesSource) }) {
                transcript.append("Could not add \(source.lastPathComponent): another job still needs this source.\n")
                return nil
            }
            let folder = output.folder
            let types = info.capabilities
            // A choice that does not apply to this file is not applied; the stored choice is untouched (OptionRules, #388).
            selected = selected.effective(for: info, trimmed: trimmed)
            let titles = [(selected.renameVideo, "video"), (selected.renameAudio, "audio"),
                          (selected.renameSubtitles, "subtitle")]
                .compactMap { $0.0 ? $0.1 : nil }
            let cea = selected.includeSubtitles
                ? [(selected.cea608, 608), (selected.cea708, 708)].compactMap { $0.0 ? $0.1 : nil } : []
            let hdr = selected.isAudio || info.copiesWhole(selected.format) || selected.format == "MKV" && !cea.isEmpty ? [] : selected.hdrJobs(for: info)
            // Exactly the details the person was shown and agreed to (or the setting agreed to for them).
            let shown = LossNotice.agreeable(lossItems(for: source))
            let agreed = agreedBySetting.contains(source) ? LossNotice.markedAsAgreedBySetting(shown) : shown
            // The name is fixed now: a later change of the list or of Settings does not rename this job.
            let filename = output.plan.name
            let job = RemuxJob(source: source.path, destination: folder.appendingPathComponent(filename).path,
                               subtitles: selected.includeSubtitles, cea_formats: cea,
                               aac: selected.aac,
                               lossless_codecs: selected.losslessCodecs(for: types),
                               alac_sources: (alacOverrides[source] ?? [:]).filter { item in
                                   info.alacSourceGroups?.contains { group in
                                       group.id == item.key && group.choices.contains { $0.id == item.value }
                                   } ?? false
                               },
                               audio_changes: selected.audioChanges, titles: titles, package: selected.package,
                               overwrite: replacesOriginal, trash_source_after_export: trashesSource,
                               accept_metadata_loss: LossNotice.ids(agreed),
                               accept_losses: agreed,
                               speaker_fallback: selected.effectiveSpeakerFallback,
                               lookup: selected.isAudio ? selected.musicLookup : selected.lookup, trickplay: selected.trickplay, catalog_artwork: selected.catalogArtwork,
                               replace_stereo_dolby: AudioSettings.replacesStereoDolby,
                               hdr_streams: hdr, auro_detected: auroDetected(source).sorted(),
                               auro_unchecked: auroNotChecked(source).sorted(),
                               auro_unexamined: auroUnchecked.contains(source),
                               programmes: Self.chosenProgrammes(selected, info),
                               pictureShape: shapeChoices[source] ?? PictureShapeChoice.forWorker(
                                   selected.pictureShape ?? PictureShapeChoice.setting(),
                                   shapes: info.pictureShapes?.count ?? 0),
                               dataSidecar: RemuxSettings.keepsDataSidecar,
                               chapters: editedChapters[source],
                               trim: trimmed ? trimRange(source).map {
                                   TrimJob(start: $0.start, end: $0.end, unit: joinUnit,
                                           method: $0.method.isEmpty ? nil : $0.method,
                                           acceptedLosses: LossNotice.ids(agreed), acceptedLossItems: agreed)
                               } : nil)
            guard let data = try? JSONEncoder().encode(job), let json = String(data: data, encoding: .utf8) else {
                return nil
            }
            // The job travels as one command-line argument, which macOS limits to about 1 MB for everything. A very long
            // chapter list could not be passed, so it is refused here, in words, instead of failing as the job starts.
            if data.count > 900_000 {
                status = "\(source.lastPathComponent) was not queued: its edited chapter list is too large to pass to the remux (the limit is about 900 KB)."
                transcript.append(status + " Remove some chapters or use fewer, shorter names, then queue it again.\n")
                return nil
            }
            let destinationKey = OutputNamer.reservationKey(folder: folder, name: filename)
            reservedDestinations.insert(destinationKey)
            return QueuedRemux(source: source, folder: folder,
                               destinationKey: destinationKey, trashesSourceAfterExport: trashesSource,
                               settingsSummary: [hdrApplicability(for: source), queueSummary(for: source),
                                                 agreed.isEmpty ? nil : LossNotice.agreedLine(LossNotice.ids(agreed).count)]
                                   .compactMap { $0 }.joined(separator: " · "),
                               arguments: ["--job", json], agreedCount: LossNotice.ids(agreed).count,
                               replacesOriginal: replacesOriginal, inspection: info, override: overrides[source],
                               alacOverride: alacOverrides[source], trimRange: self.trimRange(source), outputName: filename,
                               typedName: customNames[source])
        }
        removeSources(Set(jobs.map(\.source)))
        return jobs
    }

    /// Queue every staged source that passed inspection and compatibility checks.
    func addToQueue() {
        appendToQueue(runnable)
    }

    /// Queue one staged source after confirming it is ready.
    func addFileToQueue(_ source: URL) {
        guard runnable.contains(source) else { return }
        appendToQueue([source])
    }

    /// Append prepared jobs and update progress when a queue is already running.
    private func appendToQueue(_ ready: [URL]) {
        let jobs = prepareJobs(ready)
        guard !jobs.isEmpty else { return }
        pendingJobs.append(contentsOf: jobs)
        if running {
            transcript.append("Added \(jobs.count) job(s) to the queue.\n")
            updateQueueProgress()
        } else {
            progressValue = 0
            status = "Queue ready."
        }
    }

    /// Refresh the visual progress, Dock badge and current job label.
    private func updateQueueProgress() {
        guard let progress = queueProgress else { return }
        let waiting = progress.includesWaitingJobs ? pendingJobs.count : 0
        // One rule for the bar in both tabs: finished jobs fully, the running job by its own progress (#404).
        progressValue = QueueProgressMath.fraction(
            finished: progress.finishedSizes, running: activeJob.map { sourceSize($0.source) },
            runningFraction: progress.currentFraction,
            waiting: progress.includesWaitingJobs ? pendingJobs.map { sourceSize($0.source) } : [])
        NSApplication.shared.dockTile.badgeLabel = progressValue.formatted(.percent.precision(.fractionLength(0)))
        if let job = activeJob, !stopping {
            status = progress.includesWaitingJobs
                ? "\(progress.completed + 1) of \(progress.completed + 1 + waiting) · \(job.name)"
                : "Remuxing \(job.name)"
        }
    }

    /// Locate the bundled worker or report the packaging error.
    private func jobEngine() -> URL? {
        guard let script = engine else {
            status = "The app bundle is missing its remux engine."
            transcript.append(WorkerDiagnostics.record("Starting jobs", reason: status) + "\n")
            return nil
        }
        return script
    }

    /// Reuse a successful dependency check for later jobs in this session.
    private func checkTools(_ script: URL) async -> Bool {
        if toolsChecked { return true }
        let success = await run(script, arguments: ["--setup-tools"], name: "Tool setup") { _ in }
        toolsChecked = success
        return success
    }

    /// Run dependency setup explicitly without beginning a remux.
    func setupTools() {
        guard !running, !inspecting, let script = jobEngine() else { return }
        inspecting = true
        toolsChecked = false
        status = "Checking media tools…"
        Task {
            let success = await checkTools(script)
            inspecting = false
            status = success ? "Media tool check complete." : "Tool setup did not complete. See the Run Log."
        }
    }

    /// Select an ordered group of clips through the native file picker.
    func addJoinClips() {
        guard !joining, !loadingDrop else { return }
        appendJoinClips(selectMedia(multiple: true, types: MediaTypes.joinTypes))
    }

    /// Append supported clips in received order while ignoring duplicates.
    private func appendJoinClips(_ clips: [URL]) {
        // A file may be added more than once, to use several of its sections.
        let added = clips.filter { isSupportedMedia($0, MediaTypes.joinTypes) }.map { JoinClip(url: $0) }
        joinList.append(contentsOf: added)
        if joinSelection == nil { joinSelection = joinList.first?.id }
        readAuroTracks(added.map(\.url))
        detectAuro(added.map(\.url))
        // Several clips give no single file to show.
        if !added.isEmpty && joinList.count == 1 { offerToFileTabs(joinList[0].url) }
    }

    /// Why the list cannot be joined yet: the same file twice in a row.
    var joinOrderProblem: String? {
        for (position, pair) in zip(joinList, joinList.dropFirst()).enumerated()
        where pair.0.url.standardizedFileURL == pair.1.url.standardizedFileURL {
            return "Clips \(position + 1) and \(position + 2) are the same file next to each other. "
                + "Move another clip between them, or remove one."
        }
        return nil
    }

    /// List a clip's file again at the end, with its own start and end still to choose.
    fileprivate func repeatJoinClip(_ id: UUID) {
        guard !joining, let clip = joinList.first(where: { $0.id == id }) else { return }
        let copy = JoinClip(url: clip.url)
        joinList.append(copy)
        joinAuro[copy.id] = joinAuro[id]
        joinSelection = copy.id
    }

    /// Keep the selected clip’s destination index inside the join list.
    func canMoveJoinClip(by offset: Int) -> Bool {
        guard let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return false }
        return joinList.indices.contains(index + offset)
    }

    /// Move the selected clip without changing its identity.
    func moveJoinClip(by offset: Int) {
        guard canMoveJoinClip(by: offset),
              let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return }
        joinList.swapAt(index, index + offset)
    }

    /// Remove the selected clip and update the list selection.
    func removeJoinClip() {
        guard let index = joinList.firstIndex(where: { $0.id == joinSelection }) else { return }
        let removed = joinList.remove(at: index)
        if !joinSources.contains(removed.url) { withdraw([removed.url]) }
        releaseAuroChecks([removed.url])
        joinRanges[removed.id] = nil
        joinAuro[removed.id] = nil
        joinSelection = joinList.isEmpty ? nil : joinList[min(index, joinList.count - 1)].id
    }

    /// Empty the join list. Files already joined are not touched.
    func clearJoinClips() {
        guard !joining else { return }
        let removed = Set(joinSources)
        withdraw(removed)
        joinList = []
        joinRanges = [:]
        joinAuro = [:]
        joinSelection = nil
        releaseAuroChecks(removed)
    }

    /// Read which tracks of these files can be treated as Auro-3D.
    fileprivate func readAuroTracks(_ files: [URL]) {
        guard !files.isEmpty, let script = engine else { return }
        for file in files {
            joinAuroTracks[file] = nil
            joinAuroUnread.remove(file)
        }
        Task {
            for file in files {
                if let tracks = await AuroTrack.read(file, script: script) {
                    joinAuroTracks[file] = tracks
                } else {
                    joinAuroUnread.insert(file)
                }
            }
        }
    }

    /// Choose, or stop choosing, one track of a clip to be treated as Auro-3D.
    fileprivate func setAuro(_ chosen: Bool, track: AuroTrack, clip: UUID) {
        guard !joining else { return }
        var tracks = joinAuro[clip] ?? [:]
        tracks[track.index] = chosen ? track.label : nil
        joinAuro[clip] = tracks.isEmpty ? nil : tracks
    }

    /// Examine the sound of these files for Auro-3D, one at a time, unless already done or waiting.
    fileprivate func detectAuro(_ files: [URL]) {
        for file in files where auroDetection[file] == nil && auroExamining != file && !auroPending.contains(file) {
            auroPending.append(file)
        }
        examineNextForAuro()
    }

    /// Examine these files again, after a check that gave no result.
    fileprivate func detectAuroAgain(_ file: URL) {
        guard auroExamining != file, !auroPending.contains(file) else { return }
        // What is known stays until the new result arrives, so that a job started meanwhile is no less careful.
        auroPending.append(file)
        examineNextForAuro()
    }

    private func examineNextForAuro() {
        guard auroWorker == nil, let script = engine, !auroPending.isEmpty else { return }
        let file = auroPending.removeFirst()
        let (worker, pipe) = AuroState.worker(file, script: script)
        do {
            // Started here, so that a worker which can be asked to end is always running.
            try worker.run()
        } catch {
            if auroDetection[file] == nil { auroUnchecked.insert(file) }
            return examineNextForAuro()
        }
        try? pipe.fileHandleForWriting.close()
        auroWorker = worker
        auroExamining = file
        Task {
            let states = await AuroState.results(worker, pipe)
            // A worker that was ended because its file was removed reports nothing.
            guard auroWorker === worker else { return }
            auroWorker = nil
            auroExamining = nil
            if var states {
                // A track once detected stays detected.
                for track in auroDetected(file) { states[track] = "detected" }
                auroDetection[file] = states
                auroUnchecked.remove(file)
            } else if auroDetection[file] == nil {
                auroUnchecked.insert(file)
            }
            examineNextForAuro()
        }
    }

    /// Stop examining files that are in neither list any more, and forget what was found in them.
    private func releaseAuroChecks(_ removed: Set<URL>) {
        let gone = removed.subtracting(joinSources).subtracting(sources)
        auroPending.removeAll { gone.contains($0) }
        for file in gone {
            auroDetection[file] = nil
            auroUnchecked.remove(file)
        }
        if let file = auroExamining, gone.contains(file) {
            if auroWorker?.isRunning == true { auroWorker?.terminate() }
            auroWorker = nil
            auroExamining = nil
        }
        examineNextForAuro()
    }

    /// End an unfinished Auro-3D check as the app closes.
    fileprivate func stopAuroChecks() {
        auroPending = []
        if auroWorker?.isRunning == true { auroWorker?.terminate() }
    }

    fileprivate func auroDetected(_ file: URL) -> Set<Int> {
        Set((auroDetection[file] ?? [:]).filter { $0.value == "detected" }.keys)
    }

    fileprivate func auroNotChecked(_ file: URL) -> Set<Int> {
        Set((auroDetection[file] ?? [:]).filter { $0.value == "not checked" }.keys)
    }

    /// What is still unknown about a file's sound, or nil when every track that could carry Auro-3D was examined.
    /// protects is the setting for tracks that cannot be checked; protected lists tracks protected anyway.
    fileprivate func auroCheckNote(_ file: URL, protects: Bool, protected: Set<Int> = []) -> String? {
        if auroExamining == file { return "Examining the sound for Auro-3D…" }
        if auroPending.contains(file) { return "Auro-3D not checked yet" }
        let effect = protects ? " (protected)" : " (not protected)"
        if auroUnchecked.contains(file) { return "Auro-3D not checked" + effect }
        let tracks = auroNotChecked(file).subtracting(protected).sorted()
        return tracks.isEmpty ? nil
            : "Auro-3D not checked: " + tracks.map { "track \($0 + 1)" }.joined(separator: ", ") + effect
    }

    /// The line under a Remuxing file about Auro-3D, or nil when there is nothing to say.
    fileprivate func remuxAuroNote(_ source: URL, protects: Bool) -> String? {
        let detected = auroDetected(source).sorted().map { "track \($0 + 1)" }
        let parts = [detected.isEmpty ? nil : "Auro-3D detected: " + detected.joined(separator: ", "),
                     auroCheckNote(source, protects: protects)].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }

    /// The tracks of a clip protected as Auro-3D without the user's choice or because of it.
    private func auroProtected(_ clip: JoinClip) -> (detected: Set<Int>, named: Set<Int>, chosen: Set<Int>) {
        (auroDetected(clip.url), Set((joinAuroTracks[clip.url] ?? []).filter(\.named).map(\.index)),
         Set((joinAuro[clip.id] ?? [:]).keys))
    }

    /// The line under a clip that says which of its tracks are treated as Auro-3D.
    fileprivate func auroNote(_ clip: JoinClip) -> String? {
        let (detected, named, chosen) = auroProtected(clip)
        let parts = detected.union(named).union(chosen).sorted().map {
            "track \($0 + 1) (\(detected.contains($0) ? "detected" : named.contains($0) ? "from its name" : "your choice"))"
        }
        return parts.isEmpty ? nil : "Treated as Auro-3D: " + parts.joined(separator: ", ")
    }

    /// The line under a clip about tracks whose sound has not been examined.
    fileprivate func auroCheckNote(_ clip: JoinClip, protects: Bool) -> String? {
        let (_, named, chosen) = auroProtected(clip)
        return auroCheckNote(clip.url, protects: protects, protected: named.union(chosen))
    }

    /// Check that every chosen track is still the track that was chosen, since a file can change after it is
    /// listed. Returns why the join cannot go on, or nil.
    private func auroChoiceProblem(_ clips: [JoinClip], script: URL) async -> String? {
        for clip in clips {
            guard let chosen = joinAuro[clip.id] else { continue }
            guard let tracks = await AuroTrack.read(clip.url, script: script) else {
                return "The Auro-3D choice for \(clip.url.lastPathComponent) could not be checked, because its "
                    + "tracks could not be read."
            }
            joinAuroTracks[clip.url] = tracks
            if chosen.contains(where: { index, label in !tracks.contains { $0.index == index && $0.label == label } }) {
                joinAuro[clip.id] = nil
                return "The tracks of \(clip.url.lastPathComponent) have changed. Right-click the clip and choose "
                    + "its Auro-3D tracks again."
            }
        }
        return nil
    }

    private func withdraw(_ removed: Set<URL>) {
        if let source = pendingProperties, removed.contains(source) { pendingProperties = nil }
        if let source = pendingMetadata, removed.contains(source) { pendingMetadata = nil }
    }

    /// Stage the verified joined output as a new Remuxing input.
    func useJoinedFile() {
        guard !inspecting, let joinedFile else { return }
        tab = .remuxing
        enqueue([joinedFile])
    }

    /// The folder the save dialog opens in.
    var joinSaveFolder: URL? {
        if let folder = joinFolder, SavedChoices.folderExists(folder.path) { return folder }
        return joinSources.first?.deletingLastPathComponent()
    }

    func chooseJoinFolder() {
        guard !joining else { return }
        let picker = NSOpenPanel()
        picker.title = "Choose where to save joined files"
        picker.canChooseDirectories = true
        picker.canChooseFiles = false
        picker.canCreateDirectories = true
        picker.directoryURL = joinSaveFolder
        guard picker.runModal() == .OK, let folder = picker.url else { return }
        joinFolder = folder
    }

    /// The name the join will be saved under, and what stands in its way. `listing` reads the whole folder, as the
    /// start of a join does, so that a drive that tells capitals apart is covered too.
    fileprivate func plannedJoin(listing: Bool = false) -> PlannedOutput? {
        guard let first = joinSources.first, let folder = joinSaveFolder else { return nil }
        let ext = joinFormat
        let taken = OutputNamer.taken(in: folder, reserved: reservedDestinations, listing: listing)
        let fat = OutputNameRules.isFAT(folder.path)
        let standard = OutputNamer.defaultPlan(
            pattern: OutputWorkflow.join.pattern(in: UserDefaults.standard),
            source: first.deletingPathExtension().lastPathComponent, extension: ext, folder: folder.path, fat: fat,
            taken: taken)
        let plan = joinTypedName.map {
            OutputNamer.typedPlan($0, extension: ext, folder: folder.path, fat: fat, taken: taken)
        } ?? standard
        return PlannedOutput(folder: folder, fileExtension: ext, defaultStem: OutputNameRules.split(standard.name).stem,
                             plan: plan, replaces: false)
    }

    /// Whether the name shown for the join can be used.
    var joinNameUsable: Bool { plannedJoin()?.plan.canUse ?? false }

    /// Run the verified joining worker, saving under the name shown beside Save to.
    func joinClips() {
        guard !running, !inspecting, !joinList.isEmpty, joinOrderProblem == nil, let planned = plannedJoin(listing: true)
        else { return }
        guard planned.plan.canUse else {
            status = "Choose another file name. " + planned.plan.errors.joined(separator: " ")
            return
        }
        guard let script = jobEngine() else { return }
        let format = joinFormat
        let output = planned.folder.appendingPathComponent(planned.plan.name)
        // No queued job can take the name while the join runs.
        joinReservation = OutputNamer.reservationKey(folder: planned.folder, name: planned.plan.name)
        joiningName = planned.plan.name
        let clips = joinList
        let sources = clips.map(\.url)
        let trims = clips.map { clip -> [String: String] in
            let range = joinRanges[clip.id] ?? ClipRange()
            var trim = ["start": range.start, "end": range.end, "unit": joinUnit]
            if !range.method.isEmpty { trim["method"] = range.method }
            return trim
        }
        var options: [String: Any] = ["sources": sources.map(\.path), "destination": output.path, "trims": trims,
                                      "exactStarts": ["mp4": StartChoice.setting(forExtension: "mp4"),
                                                      "mkv": StartChoice.setting(forExtension: "mkv")],
                                      "auro": clips.map { (joinAuro[$0.id] ?? [:]).keys.sorted() },
                                      "auroDetected": clips.map { auroDetected($0.url).sorted() },
                                      "auroUnchecked": clips.map { auroNotChecked($0.url).sorted() },
                                      "auroUnexamined": clips.map { auroUnchecked.contains($0.url) },
                                      "lookup": JoinLookup.isOn(in: UserDefaults.standard)]
        clearStop()
        prepareNotifications()
        running = true
        joining = true
        joinedFile = nil
        joinInformation = []
        joinWarned = false
        progressValue = 0
        status = "Joining clips…"
        transcript = ""
        Task {
            guard await checkTools(script) else {
                return stopJoin("Tool setup did not complete. See the Run Log.")
            }
            if let problem = await auroChoiceProblem(clips, script: script) {
                transcript.append(problem + "\n")
                return stopJoin(problem)
            }
            status = "Comparing clips…"
            let failed = "The clips could not be compared. See the Run Log."
            let cancelled = "Joining cancelled. Nothing was written."
            guard var check = await compareClips(script, options, name: output.lastPathComponent) else {
                return stopJoin(failed)
            }
            // Said before any question is asked: pairing or converting only needs more.
            if let space = check.space, !space.enough { return stopJoinForSpace(space.message) }
            if let pairing = check.pairing {
                guard let layout = choosePairing(pairing) else { return stopJoin(cancelled) }
                options["layout"] = layout
                guard let next = await compareClips(script, options, name: output.lastPathComponent) else {
                    return stopJoin(failed)
                }
                check = next
            }
            if check.askSpeakers == true {
                rememberAuro(check, in: &options)
                guard let speakers = chooseSpeakers() else { return stopJoin(cancelled) }
                options["speakers"] = speakers
                guard let next = await compareClips(script, options, name: output.lastPathComponent) else {
                    return stopJoin(failed)
                }
                check = next
            }
            rememberAuro(check, in: &options)
            // How much room the join needs, on which drive and when, is said before it starts.
            if let space = check.space, !space.enough { return stopJoinForSpace(space.message) }
            joinInformation = (check.information ?? []) + [check.space?.message].compactMap { $0 }
            for line in joinInformation { transcript.append(line + "\n") }
            for start in check.starts ?? [] where clips.indices.contains(start.clip) && !start.message.isEmpty {
                joinStartNotes[clips[start.clip].id] = start.message
                transcript.append("\(clips[start.clip].url.lastPathComponent): \(start.message)\n")
            }
            if !check.ready && check.options.isEmpty {
                transcript.append("These clips cannot be joined:\n" + check.differences.joined(separator: "\n") + "\n")
                return stopJoin("These clips cannot be joined. See the Run Log.")
            }
            if let losses = check.losses?.value {
                // The list is shown before the join starts, and what is shown is exactly what is agreed (D-113).
                // Track notices that are not details of the clips (an unpaired track) are said in the same dialog.
                let others = (check.notices ?? []).filter { $0.hasSuffix(" is left out.") }
                if !losses.isEmpty || !others.isEmpty {
                    guard approveJoinLosses(losses, others: others, format: format, keepsAll: check.keepsAll) else {
                        return stopJoin(cancelled)
                    }
                    options["allowPlainChapters"] = true
                    options["acceptDetailLoss"] = true
                    options["acceptedLosses"] = LossNotice.ids(LossNotice.agreeable(losses))
                    options["acceptedLossItems"] = LossNotice.jsonObjects(LossNotice.agreeable(losses))
                }
            } else if let notices = check.notices, !notices.isEmpty {
                // An older worker sends only the notices, and approves by the one flag.
                guard approveLeftOut(notices) else { return stopJoin(cancelled) }
                options["allowPlainChapters"] = true
                options["acceptDetailLoss"] = true
            }
            let moved = (check.starts ?? []).filter { $0.ask == true && clips.indices.contains($0.clip) }
            if !moved.isEmpty {
                guard approveKeyframeStarts(moved.map { "\(clips[$0.clip].url.lastPathComponent): \($0.message)" }) else {
                    return stopJoin(cancelled)
                }
                // What was approved is what the join does: those sections start at the keyframe, with no other way tried
                // first, and the space it needs is worked out for that plan.
                var chosen = options["trims"] as? [[String: String]] ?? []
                for start in moved where chosen.indices.contains(start.clip) {
                    chosen[start.clip]["method"] = "keyframe"
                    chosen[start.clip]["approvedKeyframe"] = "1"
                }
                options["trims"] = chosen
            }
            if !check.ready {
                guard let reference = chooseAudioConversion(check.options) else { return stopJoin(cancelled) }
                options["convertAudioTo"] = reference
            }
            guard !stopRequested, let json = jsonString(options) else {
                return stopJoin("The join could not be started.")
            }
            status = "Joining clips…"
            let success = await run(script, arguments: ["--join", json], name: output.lastPathComponent,
                                    stoppable: true) { fraction in
                if fraction.isFinite { self.progressValue = min(1, max(self.progressValue, fraction)) }
            }
            status = success ? (joinWarned ? "Joined \(format.uppercased()) is ready, but a start is not exact. See the Run Log."
                                            : "Joined \(format.uppercased()) is ready.")
                : lastRunStopped ? "Joining stopped. Nothing was saved." : "Joining failed. See the Run Log."
            if success { joinedFile = output } else if lastRunStopped { progressValue = 0 }
            if !lastRunStopped { announce(success ? "Join finished" : "Join failed", output.lastPathComponent) }
            clearStop()
            joinReservation = nil
            joiningName = nil
            joining = false
            running = false
        }
    }

    private func stopJoinForSpace(_ message: String) {
        joinInformation = [message]
        transcript.append(message + "\n")
        stopJoin("Not enough free space to join. Nothing was written.")
    }

    /// Stop a join before anything is written and say why.
    private func stopJoin(_ message: String) {
        // Nothing has been written at this point, so a requested stop is simply honoured.
        status = stopRequested ? "Joining stopped. Nothing was saved." : message
        joinReservation = nil
        joiningName = nil
        clearStop()
        joining = false
        running = false
    }

    /// Ask the worker how these clips differ. It writes no output file. Television recordings are copied first, as
    /// temporary files in a staging folder beside the output, and the worker removes them afterwards.
    private func compareClips(_ script: URL, _ options: [String: Any], name: String) async -> JoinCheck? {
        guard let json = jsonString(options) else { return nil }
        var check: JoinCheck?
        let checked = await run(script, arguments: ["--join-check", json], name: name, stoppable: true,
                                joinCheck: { check = $0 }) { _ in }
        return checked ? check : nil
    }

    /// Add what a comparison found to what later comparisons and the join are given, so that none of them treats a
    /// track as less protected.
    private func rememberAuro(_ check: JoinCheck, in options: inout [String: Any]) {
        for (key, found) in [("auroDetected", check.auroDetected), ("auroUnchecked", check.auroUnchecked)] {
            guard let found, let shown = options[key] as? [[Int]], shown.count == found.count else { continue }
            options[key] = zip(shown, found).map { Set($0).union($1).sorted() }
        }
    }

    /// Show which track of each clip makes up each output track, and let the user change it.
    private func choosePairing(_ pairing: JoinCheck.Pairing) -> [[String: Any]]? {
        var rows: [[NSView]] = [[NSTextField(labelWithString: "Output track")]
            + pairing.clips.enumerated().map { NSTextField(labelWithString: "\($0.offset + 1). \($0.element)") }]
        var menus: [[NSPopUpButton]] = []
        for row in pairing.rows {
            let label = NSTextField(labelWithString: "\(row.type == "audio" ? "Audio" : "Subtitles"): \(row.label)")
            let buttons = row.cells.enumerated().map { column, cell in
                let button = NSPopUpButton()
                for choice in cell.choices {
                    let item = NSMenuItem(title: choice.label, action: nil, keyEquivalent: "")
                    item.tag = choice.index
                    button.menu?.addItem(item)
                }
                button.selectItem(withTag: cell.selected)
                button.setAccessibilityLabel("\(row.label) from \(pairing.clips[column])")
                button.widthAnchor.constraint(equalToConstant: 260).isActive = true
                return button
            }
            menus.append(buttons)
            rows.append([label] + buttons)
        }
        let grid = NSGridView(views: rows)
        grid.rowSpacing = 6
        grid.columnSpacing = 12
        grid.setFrameSize(grid.fittingSize)
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: min(grid.fittingSize.width + 16, 1000),
                                                height: min(grid.fittingSize.height + 16, 420)))
        scroll.documentView = grid
        scroll.hasVerticalScroller = true
        scroll.hasHorizontalScroller = true
        scroll.drawsBackground = false
        let alert = NSAlert()
        alert.messageText = "Check how the tracks are paired"
        alert.informativeText = "Each row is one track in the joined file. Choose what each clip contributes. "
            + "A clip without its own audio track repeats one of its other audio tracks unless you choose Silence."
        alert.accessoryView = scroll
        alert.addButton(withTitle: "Use This Pairing")
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        return zip(pairing.rows, menus).map { row, buttons in
            ["type": row.type, "template": row.template, "cells": buttons.map { $0.selectedTag() }]
        }
    }

    /// Ask how clips with different speaker layouts share one track.
    private func chooseSpeakers() -> String? {
        let alert = NSAlert()
        alert.messageText = "The clips have different speaker layouts"
        alert.informativeText = "Keep Speakers: a clip with fewer speakers plays from the matching ones and the rest "
            + "stay silent. Nothing is squeezed into fewer speakers.\n\nUpmix or Downmix: sound is spread across "
            + "more speakers, or folded into fewer, to match the chosen format."
        alert.addButton(withTitle: "Keep Speakers")
        alert.addButton(withTitle: "Upmix or Downmix")
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        switch alert.runModal() {
        case .alertFirstButtonReturn: return "keep"
        case .alertSecondButtonReturn: return "mix"
        default: return nil
        }
    }

    /// Show what the joined file would not keep, before the join starts. Joining never moves or replaces a clip, so
    /// the remembered choice for cosmetic details does not apply here: it always asks.
    private func approveJoinLosses(_ losses: [LossItem], others: [String], format: String, keepsAll: [String]?) -> Bool {
        let name = format.uppercased()
        var message = losses.isEmpty
            ? "The joined \(name) would leave some tracks out. Your clips are not changed."
            : "The joined \(name) would not keep \(LossNotice.detailsWord(losses.count)). Your clips are not changed."
        if !losses.isEmpty { message += "\n\n" + LossNotice.summary(losses) }
        if !others.isEmpty { message += "\n\n" + others.joined(separator: "\n") }
        let mayContinue = losses.allSatisfy(\.canBeAgreed)
        if !mayContinue { message += "\n" + LossNotice.notAgreeable }
        // Only the formats the worker checked and found to keep every detail are named; otherwise nothing is said.
        if let line = LossNotice.joinSwitchLine(keepsAll: keepsAll) { message += "\n" + line }
        return LossDialog.ask(title: "Some details cannot be kept", message: message, items: losses, headings: [:],
                              proceedTitle: mayContinue ? "Continue Without Them" : nil,
                              switchTitle: nil, rememberOffered: false).answer == .proceed
    }

    /// Anything the output would not carry needs approval first (for a worker that does not list the details).
    private func approveLeftOut(_ notices: [String]) -> Bool {
        let alert = NSAlert()
        alert.messageText = "Some source information will be left out"
        alert.informativeText = notices.joined(separator: "\n")
        alert.informativeText += "\n\nTo change the output format instead, cancel, choose another format and join again."
        alert.addButton(withTitle: "Continue").keyEquivalent = ""
        alert.addButton(withTitle: "Cancel and Change Format").keyEquivalent = "\u{1b}"
        return alert.runModal() == .alertFirstButtonReturn
    }

    /// A start the person expected to be exact cannot be: ask before a long join, not after it.
    private func approveKeyframeStarts(_ lines: [String]) -> Bool {
        let alert = NSAlert()
        alert.messageText = lines.count == 1 ? "One start cannot be exact" : "Some starts cannot be exact"
        alert.informativeText = lines.joined(separator: "\n\n")
        alert.addButton(withTitle: "Start at the Keyframe").keyEquivalent = ""
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        return alert.runModal() == .alertFirstButtonReturn
    }

    private func jsonString(_ object: [String: Any]) -> String? {
        guard let data = try? JSONSerialization.data(withJSONObject: object) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    /// Ask how to make the audio match. Nothing is converted without this approval.
    private func chooseAudioConversion(_ choices: [JoinCheck.Option]) -> Int? {
        let prompt = ConversionPrompt(choices)
        guard prompt.alert.runModal() == .alertFirstButtonReturn else { return nil }
        return prompt.selected.reference
    }

    /// Prepare and run the single ready input independently of waiting queue jobs.
    func remuxNow() {
        guard canRemuxNow, let script = jobEngine(),
              let job = prepareJobs(runnable).first else { return }
        startRun(script, first: job)
    }

    /// Start a sequential run of the waiting remux jobs.
    func runQueue() {
        guard !running, !pendingJobs.isEmpty, let script = jobEngine() else { return }
        startRun(script)
    }

    /// Dispatch prepared jobs and reset per-job statistics at each transition.
    private func startRun(_ script: URL, first: QueuedRemux? = nil) {
        let includesWaiting = first == nil
        clearStop()
        prepareNotifications()
        running = true
        activeJob = first
        queueResult = ""
        queueProgress = QueueRunProgress(includesWaitingJobs: includesWaiting)
        progressLabel = includesWaiting ? "Queue Progress" : "Remux Progress"
        lastOutputFolders = []
        transcript = ""
        catalogSkipAll = false
        updateQueueProgress()
        Task {
            var failures = 0
            var reviews = 0
            var stopped = false
            var next = first
            while next != nil || (includesWaiting && !pendingJobs.isEmpty) {
                let job = next ?? pendingJobs.removeFirst()
                next = nil
                activeJob = job
                jobStartedAt = .now
                jobFraction = 0
                jobStatistics = nil
                updateQueueProgress()
                let arguments = includesWaiting ? ["--batch"] + job.arguments : job.arguments
                var unagreedItems: [LossItem] = []
                let success = await run(script, arguments: arguments, name: job.name, stoppable: true, statistics: {
                    self.jobStatistics = $0
                    // The phase is the step, so one that cannot be measured is named instead of hidden.
                    self.estimator?.step(StepReport(step: $0.phase, kind: nil, inner: nil, bytes: nil, left: nil, later: nil),
                                         now: ProcessInfo.processInfo.systemUptime)
                }, unagreed: { unagreedItems = $0 }) { fraction in
                    guard fraction.isFinite, let progress = self.queueProgress else { return }
                    self.queueProgress?.currentFraction = min(1, max(progress.currentFraction, fraction))
                    self.jobFraction = self.queueProgress?.currentFraction ?? 0
                    self.updateQueueProgress()
                }
                if success {
                    if !lastOutputFolders.contains(job.folder) { lastOutputFolders.append(job.folder) }
                    finishedJobs.append(FinishedJob(name: job.name, state: .done, note: "Saved as " + job.outputName))
                } else if lastRunStopped {
                    stopped = true
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped,
                                                    note: "Stopped. Nothing was saved. The job is waiting again."))
                    if includesWaiting { pendingJobs.insert(job, at: 0) } else { restore(job) }
                } else if !unagreedItems.isEmpty {
                    // Not a failure of the app or the file: the person is asked, and the queue goes on to the next job.
                    reviews += 1
                    stoppedReviews.append(StoppedReview(job: job, items: unagreedItems))
                    finishedJobs.append(FinishedJob(name: job.name, state: .stopped,
                                                    note: "Stopped for details to review. Nothing was saved."))
                } else {
                    failures += 1
                    finishedJobs.append(FinishedJob(name: job.name, state: .failed, note: "Failed. See the Run Log."))
                }
                activeJob = nil
                jobStartedAt = nil
                jobStatistics = nil
                if !stopped {
                    queueProgress?.completed += 1
                    queueProgress?.finishedSizes.append(sourceSize(job.source))
                }
                queueProgress?.currentFraction = 0
                updateQueueProgress()
                if stopRequested { break }
            }
            let count = queueProgress?.completed ?? 0
            NSApplication.shared.dockTile.badgeLabel = nil
            if includesWaiting {
                queueResult = LossNotice.queueResult(count: count, failures: failures, reviews: reviews)
                if stopRequested {
                    queueResult = (stopped ? "Queue stopped." : "The last job was not cut short. Queue stopped.")
                        + " \(pendingJobs.count) job(s) waiting."
                        + (failures > 0 ? " \(failures) failed." : "")
                }
                status = queueResult
            } else if stopped {
                status = "Remux stopped. Nothing was saved."
            } else {
                status = reviews > 0 ? "Remux stopped for details to review. Nothing was saved. The file has left the list: "
                    + "use Stopped for review to run it again, or add it again to choose another format."
                    : failures > 0 ? "Remux failed. See the log." : "Remux finished."
            }
            if stopped { progressValue = 0 }
            // The user is at the app when they press Stop.
            if !stopped { announce(includesWaiting ? "Queue finished" : "MeedyaMuxer", status) }
            let finished = QueueOutcome(processed: count, failures: failures, reviews: reviews, stopped: stopped || stopRequested)
            clearStop()
            queueProgress = nil
            reservedDestinations = Set(pendingJobs.map(\.destinationKey))
            running = false
            // Only after the whole queue, never from a single remux or a stopped run.
            if includesWaiting { await finishQueue(finished) }
        }
    }

    /// Start the Python worker, pass credentials through a pipe and parse structured results separately from log output.
    private func run(_ script: URL, arguments: [String], name: String, stoppable: Bool = false,
                     statistics: ((JobStatistics) -> Void)? = nil,
                     metadata: ((MetadataDocument) -> Void)? = nil, metadataEdits: String? = nil,
                     joinCheck: ((JoinCheck) -> Void)? = nil,
                     unagreed: (([LossItem]) -> Void)? = nil,
                     update: (Double) -> Void) async -> Bool {
        let worker = Process()
        let pipe = Pipe()
        worker.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        worker.arguments = ["-B", "-u", "-X", "faulthandler", script.path, "--settings-input"] + arguments
        let settingsPipe = Pipe()
        var environment = ProcessInfo.processInfo.environment
        environment["MEEDYA_AAC_ENCODER"] = UserDefaults.standard.string(forKey: AudioSettings.encoderKey)
            ?? "libfdk_aac"
        let vbrMode = UserDefaults.standard.integer(forKey: AudioSettings.vbrKey)
        environment["MEEDYA_FDK_VBR"] = String((1...5).contains(vbrMode) ? vbrMode : 3)
        environment["MEEDYA_TITLE_DEFAULTS"] = TrackTitleDefaults.selected
        environment["MEEDYA_CEA_DEFAULTS"] = SubtitleDefaults.captionFormats.map(String.init).joined(separator: ",")
        environment["MEEDYA_APP_VERSION"] = appVersionDetail
        environment["MEEDYA_PROTECT_UNCHECKED_AURO"] = AudioSettings.protectsUnchecked ? "1" : "0"
        environment["MEEDYA_WEB_OPTIMISED"] = RemuxSettings.makesWebOptimised ? "1" : "0"
        environment.merge(PictureSettings.environment) { _, new in new }
        worker.environment = environment
        worker.currentDirectoryURL = script.deletingLastPathComponent()
        worker.standardInput = settingsPipe
        worker.standardOutput = pipe
        worker.standardError = pipe
        var sawUnagreed = false
        var heldByThisJob: [HeldLookup] = []
        estimator = ProgressEstimator(now: ProcessInfo.processInfo.systemUptime, store: UserDefaults.standard)
        defer { estimator?.save(to: UserDefaults.standard) }
        // Only a stopped-job line that carries this token is the worker's (R9); a file's own text cannot know it.
        let runToken = UUID().uuidString
        var workerOutput = ""
        var stage = "Launching the worker"
        do {
            var workerSettings = ["key": "", "pin": ""]
            // Catalog keys are read only for work that can look something up, to avoid needless Keychain prompts.
            if CatalogNeed.applies(to: arguments) {
                do {
                    let credentials = try TVDBCredentials.load()
                    workerSettings["key"] = credentials.key
                    workerSettings["pin"] = credentials.pin
                } catch {
                    transcript.append(WorkerDiagnostics.record("Reading TheTVDB settings from Keychain",
                                                                reason: WorkerDiagnostics.reason(error)) + "\n")
                }
                do {
                    workerSettings["tmdb"] = try TVDBCredentials.load(account: "TMDB").key
                } catch {
                    transcript.append(WorkerDiagnostics.record("Reading TMDB settings from Keychain",
                                                                reason: WorkerDiagnostics.reason(error)) + "\n")
                }
                workerSettings["imdbDirectory"] = UserDefaults.standard.string(forKey: "imdbDatasetDirectory") ?? ""
            }
            workerSettings["metadataEdits"] = metadataEdits
            workerSettings["runToken"] = runToken
            // Not secret, so sent with every job: how lookups run, and what to do when unsure (no show is remembered between files, D-230).
            workerSettings["catalogs"] = jsonString(CatalogChoices.workerPayload(in: UserDefaults.standard,
                                                                                  skipAll: catalogSkipAll))
            // The Advanced workflow is opened on a bare file path. Give it what the list showed about that file.
            if arguments.count == 1, !arguments[0].hasPrefix("--") {
                let file = URL(fileURLWithPath: arguments[0])
                if let source = sources.first(where: { $0.path == file.path }) {
                    workerSettings["auroShown"] = jsonString([
                        "detected": auroDetected(source).sorted(), "unchecked": auroNotChecked(source).sorted(),
                        "unexamined": auroUnchecked.contains(source)])
                }
            }
            let settings = try JSONEncoder().encode(workerSettings)
            if stoppable {
                lastRunStopped = stopRequested
                if stopRequested { return false }
            }
            try worker.run()
            if stoppable { stoppableWorker = worker }
            defer { if stoppableWorker === worker { stoppableWorker = nil } }
            stage = "Sending app settings to the worker"
            try? pipe.fileHandleForWriting.close()
            // The app writes settings only. Closing its read end lets worker exit produce a broken pipe if needed.
            try? settingsPipe.fileHandleForReading.close()
            do {
                defer { try? settingsPipe.fileHandleForWriting.close() }
                try settingsPipe.fileHandleForWriting.write(contentsOf: settings)
            }
            stage = "Reading worker output"
            // The worker's lines are read away from the window and handed over a few times a second, so that a flood of
            // them cannot freeze it or grow without limit (#310). Everything the app acts on still arrives, in order.
            let batcher = OutputBatcher()
            let reading = Task.detached(priority: .userInitiated) {
                do {
                    for try await line in pipe.fileHandleForReading.bytes.lines { batcher.add(line) }
                    batcher.finish()
                } catch {
                    batcher.finish(error)
                }
            }
            defer { reading.cancel() }
            func handle(_ line: String) throws {
                if line.hasPrefix("MEEDYA_PROGRESS="), let fraction = Double(line.dropFirst(16)) {
                    estimator?.progress(fraction, now: ProcessInfo.processInfo.systemUptime)
                    update(fraction)
                } else if line.hasPrefix("MEEDYA_STEP=") {
                    if let report = try? JSONDecoder().decode(StepReport.self,
                                                              from: Data(line.dropFirst("MEEDYA_STEP=".count).utf8)) {
                        estimator?.step(report, now: ProcessInfo.processInfo.systemUptime)
                    }
                } else if line.hasPrefix("MEEDYA_STATISTICS=") {
                    if let statistics, let value = try? JSONDecoder().decode(
                        JobStatistics.self, from: Data(line.dropFirst("MEEDYA_STATISTICS=".count).utf8)
                    ) {
                        statistics(value)
                    }
                } else if line.hasPrefix("MEEDYA_UNAGREED_LOSSES=") && !line.hasPrefix("MEEDYA_UNAGREED_LOSSES=\(runToken):") {
                    // No token: this is text from a file's own tags or names, not the worker's list.
                    appendToTranscript("A line that looked like a stopped-job line was ignored.\n")
                } else if line.hasPrefix("MEEDYA_UNAGREED_LOSSES=") {
                    // The worker stopped after the copy, with nothing saved, because of details that were not on the
                    // agreed list. The list is for the review; the worker's own message follows in the log.
                    if sawUnagreed {
                        // Only the first list counts. A later line is text a file's tags put into the output.
                        appendToTranscript("A later stopped-job line was ignored.\n")
                    } else if let found = LossNotice.parseUnagreed(line, token: runToken) {
                        sawUnagreed = true
                        unagreed?(found)
                    } else {
                        appendToTranscript("A detail was not on the agreed list, but the worker's list could not be read.\n")
                    }
                } else if line.hasPrefix("MEEDYA_REMEMBER_CATALOGS=") || line.hasPrefix("MEEDYA_CATALOG_REVIEW=")
                            || line.hasPrefix("MEEDYA_CATALOG_SKIP_ALL=") {
                    // Each of these carries this run's token. Without it the line is text from a file, and is ignored.
                    if CatalogChoices.remember(line: line, token: runToken, in: UserDefaults.standard) {
                        appendToTranscript("Catalog choice saved in Settings: lookups now run automatically.\n")
                    } else if let held = CatalogChoices.held(from: line, token: runToken) {
                        heldByThisJob.append(held)
                    } else if CatalogChoices.skipAll(line: line, token: runToken) {
                        catalogSkipAll = true
                    } else {
                        appendToTranscript("A line that looked like a catalog message was ignored.\n")
                    }
                } else if line.hasPrefix("MEEDYA_LEFTOVERS=") {
                    noteLeftovers(line)
                } else if line.hasPrefix("MEEDYA_JOIN_WARNING=") {
                    joinWarned = true
                } else if line.hasPrefix("MEEDYA_JOIN_CHECK=") {
                    if let joinCheck {
                        joinCheck(try JSONDecoder().decode(
                            JoinCheck.self, from: Data(line.dropFirst("MEEDYA_JOIN_CHECK=".count).utf8)
                        ))
                    }
                } else if line.hasPrefix("MEEDYA_METADATA=") {
                    if let metadata {
                        metadata(try JSONDecoder().decode(
                            MetadataDocument.self, from: Data(line.dropFirst("MEEDYA_METADATA=".count).utf8)
                        ))
                    }
                } else {
                    workerOutput.append(line + "\n")
                    if workerOutput.utf8.count > 60_000 { workerOutput = String(workerOutput.suffix(32_000)) }
                    appendToTranscript(line + "\n")
                    if line.hasPrefix("Metadata warning: "), !NSApplication.shared.isActive {
                        NSApplication.shared.requestUserAttention(.informationalRequest)
                    }
                }
            }
            while true {
                try await Task.sleep(nanoseconds: 120_000_000)
                let finished = batcher.isFinished
                if let batch = batcher.drain(now: ProcessInfo.processInfo.systemUptime, force: finished) {
                    if batch.alive { estimator?.alive(now: ProcessInfo.processInfo.systemUptime) }
                    for line in batch.lines { try handle(line) }
                    if batch.dropped > 0 { appendToTranscript("(\(batch.dropped) lines are in the Run Log file only.)\n") }
                    for line in [batch.step, batch.statistics, batch.progress] { if let line { try handle(line) } }
                }
                if finished { break }
            }
            if let failure = batcher.failure { throw failure }
            worker.waitUntilExit()
            try? pipe.fileHandleForReading.close()
            // Only a job that finished adds to the list of files held for review.
            guard worker.terminationStatus != 0 else { heldLookups.append(contentsOf: heldByThisJob); return true }
            // Status 130 is the worker's own "stopped". Signal 15 means it ended before it could listen.
            if stoppable {
                lastRunStopped = stopRequested && (worker.terminationReason == .exit
                    ? worker.terminationStatus == 130 : worker.terminationStatus == SIGTERM)
                if lastRunStopped {
                    transcript.append("Stopped by you.\n")
                    return false
                }
            }
            transcript.append(WorkerDiagnostics.record("Processing \(name)",
                                                        reason: WorkerDiagnostics.termination(worker),
                                                        output: workerOutput) + "\n")
            return false
        } catch {
            // Reading may have given up while the worker still writes. Read the rest, so that it cannot wait on a
            // full pipe for ever and no other job starts while it is still working.
            if worker.isRunning {
                await Task.detached {
                    while let block = try? pipe.fileHandleForReading.read(upToCount: 65_536), !block.isEmpty {}
                    worker.waitUntilExit()
                }.value
            }
            try? pipe.fileHandleForReading.close()
            if stoppable && lastRunStopped { return false }
            transcript.append(WorkerDiagnostics.record("\(stage) for \(name)",
                                                        reason: WorkerDiagnostics.reason(error),
                                                        output: workerOutput) + "\n")
            return false
        }
    }
}

/// The questions of the move into the MeedyaSuite folder in Applications, as alerts (D-140), and what follows them.
@MainActor
final class InstallAlerts: InstallQuestions {
    /// Run the offer for this running app: at launch (`asked` false) or from Settings. Nothing is moved while the app
    /// holds any work; when the move is made, the moved copy is opened and this one quits.
    static func offerMove(asked: Bool, place known: InstallPlace.Where? = nil) {
        let bundle = Bundle.main.bundleURL, applications = InstallPlace.applications
        let place = known ?? InstallPlace.place(of: bundle, applications: applications, system: .live)
        if let busy = Workflow.shared.installMoveBlocker {
            guard asked else {
                // Said in the window instead of passing silently, and asked again when the person chooses.
                let declined = UserDefaults.standard.bool(forKey: InstallPlace.declinedKey)
                if !declined && [.applications, .copyFrom, .moveFrom].contains(place) {
                    Workflow.shared.pendingInstallOffer = true
                }
                return
            }
            bringToFront()
            let alert = NSAlert()
            alert.messageText = "MeedyaMuxer cannot move itself just now"
            alert.informativeText = "Moving means quitting and opening again, and \(busy). Finish or clear that, or quit and "
                + "open MeedyaMuxer again, then try from Settings. Nothing was changed."
            alert.runModal()
            return
        }
        Workflow.shared.pendingInstallOffer = false
        let eject = place == .copyFrom ? InstallPlace.ejectCandidate(
            bundle: bundle, mountedFrom: InstallPlace.mountedFrom(bundle),
            volumes: URL(fileURLWithPath: "/Volumes", isDirectory: true), isDiskImage: InstallPlace.isDiskImage) : nil
        let outcome = InstallFlow.run(bundle: bundle, applications: applications, asked: asked, store: UserDefaults.standard,
                                      system: .live, questions: InstallAlerts(), eject: eject)
        if let copy = outcome.open { openAndQuit(copy, moved: outcome.moved, environment: outcome.environment) }
    }

    /// At launch: the ordinary offer, or, for a copy that an install has just opened, what is left to do.
    static func atLaunch() {
        switch InstallPlace.arrival(bundle: Bundle.main.bundleURL, environment: ProcessInfo.processInfo.environment) {
        case .none:
            // "Don't ask again" is checked first, and the place (which checks the signature of the whole app) is worked
            // out away from the window.
            guard !UserDefaults.standard.bool(forKey: InstallPlace.declinedKey) else { return }
            Task.detached(priority: .utility) {
                let place = InstallPlace.place(of: Bundle.main.bundleURL, applications: InstallPlace.applications, system: .live)
                await MainActor.run { offerMove(asked: false, place: place) }
            }
        case .installed(let eject):
            InstallFlow.askAboutOtherCopies(here: Bundle.main.bundleURL, applications: InstallPlace.applications,
                                            ignoringKept: false, store: UserDefaults.standard, system: .live,
                                            questions: InstallAlerts())
            if let eject { ejectDisk(eject, after: ProcessInfo.processInfo.environment[InstallPlace.installedByVariable]) }
        case .elsewhere(let installedAt):
            bringToFront()
            let alert = NSAlert()
            alert.messageText = "MeedyaMuxer was installed, but opened from a temporary place"
            alert.informativeText = InstallPlace.elsewhereWords(installedAt: installedAt)
            alert.addButton(withTitle: "OK")
            alert.addButton(withTitle: "Show in Finder")
            if alert.runModal() == .alertSecondButtonReturn {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: installedAt)])
            }
        }
    }

    /// Eject the disk image once the copy that installed us has gone, checking again that it is what it was.
    private static func ejectDisk(_ volume: URL, after installer: String?) {
        Task { @MainActor in
            let process = installer.flatMap { pid_t($0) }
            for _ in 0..<30 {
                guard let process, kill(process, 0) == 0 else { break }
                try? await Task.sleep(nanoseconds: 500_000_000)
            }
            for attempt in 0..<4 {
                guard InstallPlace.ejectCandidate(bundle: Bundle.main.bundleURL,
                                                  mountedFrom: volume.path + "/", volumes: URL(fileURLWithPath: "/Volumes"),
                                                  isDiskImage: InstallPlace.isDiskImage) == volume else { return }
                if (try? NSWorkspace.shared.unmountAndEjectDevice(at: volume)) != nil { return }
                if attempt < 3 { try? await Task.sleep(nanoseconds: 2_000_000_000) }
            }
            bringToFront()
            let alert = NSAlert()
            alert.messageText = "The MeedyaMuxer disk could not be ejected"
            alert.informativeText = "You can eject it in the Finder."
            alert.runModal()
        }
    }

    static func bringToFront() {
        if #available(macOS 14, *) {
            NSApp.activate()
        } else {
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    private static func openAndQuit(_ copy: URL, moved: Bool, environment: [String: String]) {
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.environment = environment
        // The same app is running (this one), so a new instance is asked for.
        configuration.createsNewApplicationInstance = true
        NSWorkspace.shared.openApplication(at: copy, configuration: configuration) { _, error in
            let reason = error?.localizedDescription
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    // This copy quits only once the other one is open.
                    guard let reason else { NSApp.terminate(nil); return }
                    let alert = NSAlert()
                    alert.messageText = moved ? "MeedyaMuxer has moved, but could not be opened again" : "The other copy could not be opened"
                    alert.informativeText = moved
                        ? "It is complete at \(copy.path). This window will quit; open MeedyaMuxer from there in the Finder. (\(reason))"
                        : "Open it in the Finder: \(copy.path). (\(reason))"
                    alert.addButton(withTitle: moved ? "Quit" : "OK")
                    alert.runModal()
                    // A moved app can no longer find its own files where it was started from.
                    if moved { NSApp.terminate(nil) }
                }
            }
        }
    }

    private func ask(_ title: String, _ text: String, _ buttons: [String]) -> Int {
        InstallAlerts.bringToFront()
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        buttons.forEach { alert.addButton(withTitle: $0) }
        return alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
    }

    func mayMoveNow() -> Bool { Workflow.shared.installMoveBlocker == nil }

    func offerInstall(to target: URL, mayStopAsking: Bool, eject: URL?) -> (install: Bool, stopAsking: Bool, eject: Bool) {
        InstallAlerts.bringToFront()
        let alert = NSAlert()
        alert.messageText = "Install MeedyaMuxer?"
        alert.informativeText = "MeedyaMuxer can install itself into the MeedyaSuite folder in Applications, where MeedyaDL "
            + "and the other MeedyaSuite apps go, and open from there.\n\nNew place: \(target.path)"
        alert.addButton(withTitle: "Install")
        alert.addButton(withTitle: "Not Now").keyEquivalent = "\u{1b}"
        let ejecting = NSButton(checkboxWithTitle: "Eject the MeedyaMuxer disk afterwards", target: nil, action: nil)
        if eject != nil {
            ejecting.state = .on
            ejecting.sizeToFit()
            alert.accessoryView = ejecting
        }
        alert.showsSuppressionButton = mayStopAsking
        alert.suppressionButton?.title = "Don't ask again"
        let install = alert.runModal() == .alertFirstButtonReturn
        return (install, mayStopAsking && alert.suppressionButton?.state == .on, eject != nil && ejecting.state == .on)
    }

    func offerMove(to target: URL, mayStopAsking: Bool) -> (move: Bool, stopAsking: Bool) {
        InstallAlerts.bringToFront()
        let alert = NSAlert()
        alert.messageText = "Keep MeedyaMuxer with your other MeedyaSuite apps?"
        alert.informativeText = "MeedyaMuxer can move itself into the MeedyaSuite folder in Applications, where MeedyaDL and the "
            + "other MeedyaSuite apps go. It works the same either way.\n\nNew place: \(target.path)"
        alert.addButton(withTitle: "Move")
        alert.addButton(withTitle: "Keep Here").keyEquivalent = "\u{1b}"
        alert.showsSuppressionButton = mayStopAsking
        alert.suppressionButton?.title = "Don't ask again"
        let move = alert.runModal() == .alertFirstButtonReturn
        return (move, mayStopAsking && alert.suppressionButton?.state == .on)
    }

    func olderCopyThere(_ there: InstallCopy, running: InstallCopy) -> InstallFlow.OlderChoice {
        let answer = ask("A copy is already in the MeedyaSuite folder",
                         "A copy of MeedyaMuxer \(there.versionWords) is already in the MeedyaSuite folder. This copy is "
                         + "\(running.versionWords). If you replace it, the copy there goes to the Trash.",
                         ["Replace the Older Copy", "Open That Copy", "Cancel"])
        return answer == 0 ? .replace : (answer == 1 ? .open : .cancel)
    }

    func newerCopyThere(_ there: InstallCopy) -> Bool {
        ask("A newer copy is already in the MeedyaSuite folder",
            "MeedyaMuxer \(there.versionWords) is already there, and is left as it is. This copy is left where it is too.",
            ["Open the Newer Copy", "Cancel"]) == 0
    }

    func trashOtherCopy(_ copy: InstallCopy) -> Bool {
        ask("Another copy, \"\(copy.name)\", is also in Applications",
            "It is MeedyaMuxer \(copy.versionWords), possibly under an earlier name. Move it to the Trash? You can put it "
            + "back from there.", ["Keep It", "Move to Trash"]) == 1
    }

    func report(_ problem: InstallProblem, bundle: URL) {
        if problem == .noPermission {
            if ask("MeedyaMuxer was not moved", problem.message, ["OK", "Show in Finder"]) == 1 {
                let suite = InstallPlace.folder(in: InstallPlace.applications)
                let place = FileManager.default.fileExists(atPath: suite.path) ? suite : InstallPlace.applications
                NSWorkspace.shared.activateFileViewerSelecting([bundle, place])
            }
            return
        }
        _ = ask("MeedyaMuxer", problem.message, ["OK"])
    }

    func reportOldCopyLeft(at url: URL) {
        if ask("The older copy was not put in the Trash",
               "MeedyaMuxer was installed. The copy it replaced could not be put in the Trash and is still at \(url.path), in a "
               + "temporary folder of macOS; drag it to the Trash in the Finder.", ["OK", "Show in Finder"]) == 1 {
            NSWorkspace.shared.activateFileViewerSelecting([url])
        }
    }
}

/// Handles app termination while work is running.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    /// Offer, once the app is up and before anything is added, to move into the MeedyaSuite folder in Applications
    /// (D-140). It is only offered when the app was opened from directly inside Applications.
    func applicationDidFinishLaunching(_ notification: Notification) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                InstallAlerts.atLaunch()
                Workflow.shared.findLeftovers()
                Workflow.shared.watchForPowerOff()
                AutomationModel.shared.start()
            }
        }
    }

    /// Receive files from Open With and the Dock icon.
    func application(_ application: NSApplication, open urls: [URL]) {
        Workflow.shared.openFiles(urls)
    }

    /// Leave no preview tool running behind the app.
    func applicationWillTerminate(_ notification: Notification) {
        AwakeKeeper.shared.releaseAll()
        Workflow.shared.stopWatchingPowerOff()
        AutomationModel.shared.stop()
        Workflow.shared.stopAuroChecks()
        HelperGroup.quit()
    }

    /// Ask before quitting with a worker operation still running.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let chapters = ChapterEditorModel.unsavedWork
        var quitAnyway = false
        if let what = chapters.saving {
            let alert = NSAlert()
            alert.messageText = "The chapter editor is still \(what)"
            alert.informativeText = "Wait for it to finish, or choose Quit Anyway. Quit Anyway asks the helper to stop and waits a few "
                + "seconds for it. The file is never left half-written: the new chapters are made in a separate copy, and the "
                + "last step that swaps the copy in is allowed to finish, so the file ends up either exactly as it was or fully saved. "
                + "Chapter changes that are not saved yet are lost."
            alert.addButton(withTitle: "Keep Waiting")
            alert.addButton(withTitle: "Quit Anyway").hasDestructiveAction = true
            guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
            quitAnyway = true
        }
        if chapters.dirty && !quitAnyway {
            let alert = NSAlert()
            alert.messageText = "Quit with unsaved chapter changes?"
            alert.informativeText = "The chapter editor has changes that are not saved. They are lost if you quit now."
            alert.addButton(withTitle: "Keep Editing")
            alert.addButton(withTitle: "Quit Without Saving").hasDestructiveAction = true
            if alert.runModal() != .alertSecondButtonReturn { return .terminateCancel }
        }
        if Workflow.shared.canStop && Workflow.shared.powerOffRequested {
            // The Mac is being shut down, restarted or logged out of: the job is stopped as Stop does, its working files
            // are removed, and the app quits, without a question that would hold the shutdown up.
            Workflow.shared.stopMeasuring()
            ChapterEditorModel.stopWorkers()
            Workflow.shared.stopThenQuit()
            return .terminateLater
        }
        if Workflow.shared.canStop {
            // Also what a logout asks: the job can be stopped cleanly, as Stop does, and then the app quits.
            let alert = NSAlert()
            alert.messageText = "A job is still running"
            alert.informativeText = "Stop and Quit ends it as Stop does: the unfinished output and its working files are "
                + "removed and your files are not changed. Keep Running leaves it and does not quit."
            alert.addButton(withTitle: "Keep Running")
            alert.addButton(withTitle: "Stop and Quit")
            guard alert.runModal() == .alertSecondButtonReturn else { return .terminateCancel }
            Workflow.shared.stopMeasuring()
            ChapterEditorModel.stopWorkers()
            Workflow.shared.stopThenQuit()
            return .terminateLater
        }
        guard Workflow.shared.running else {
            Workflow.shared.stopMeasuring()
            ChapterEditorModel.stopWorkers()   // a read still running, or a save the person chose to quit on
            return .terminateNow
        }
        let alert = NSAlert()
        alert.messageText = "A workflow is still open"
        alert.informativeText = "Wait for it to finish, press Stop for a remux or join, or cancel its current prompt before quitting."
        alert.runModal()
        return .terminateCancel
    }
}

/// Keeps uncommitted descriptive and track changes independent of the original snapshot.
private final class MetadataDraft: ObservableObject {
    @Published var editing = false
    @Published var fields: [String: String] = [:]
    @Published var tracks: [String: String] = [:]
    @Published var trackProperties: [String: [String: String]] = [:]
    @Published var selectedTrack: String? = "file"

    /// Return to the original document without changing the selected track.
    func resetEdits() {
        fields = [:]
        tracks = [:]
        trackProperties = [:]
        editing = false
    }

    var hasEdits: Bool { !fields.isEmpty || !tracks.isEmpty || !trackProperties.isEmpty }
}

/// Pairs a language tag with a localized label for the searchable picker.
private struct TrackLanguage: Identifiable {
    var id: String { code }
    let code: String
    let name: String

    /// Combines system language names and bundled regional variants for display and search.
    static let choices: [TrackLanguage] = {
        var codes = Set(Locale.LanguageCode.isoLanguageCodes.map(\.identifier))
        if let resource = Bundle.main.url(forResource: "language-names", withExtension: "txt"),
           let names = try? String(contentsOf: resource, encoding: .utf8) {
            for line in names.split(whereSeparator: \.isNewline) where !line.hasPrefix("#") {
                let aliases = line.prefix(while: { $0 != "=" }).split(separator: ",")
                for alias in aliases {
                    let code = alias.trimmingCharacters(in: .whitespaces)
                    if code.contains("-"),
                       code.range(of: #"^[a-z]{2,3}(?:-[a-z0-9]{1,8})+$"#, options: .regularExpression) != nil {
                        codes.insert(code)
                    }
                }
            }
        }
        codes.remove("und")
        return codes.compactMap { code -> TrackLanguage? in
            let name = displayName(for: code)
            return name == code ? nil : TrackLanguage(code: code, name: name)
        }
        .sorted {
            let order = $0.name.localizedStandardCompare($1.name)
            return order == .orderedSame ? ($0.code.count, $0.code) < ($1.code.count, $1.code) : order == .orderedAscending
        }
    }()

    /// Look up a localized language or region name while preserving unknown custom tags.
    static func displayName(for code: String) -> String {
        if code == "und" || code.isEmpty { return "Undetermined" }
        let locale = Locale.current
        if code.contains("-") {
            return locale.localizedString(forIdentifier: code.replacingOccurrences(of: "-", with: "_")) ?? code
        }
        return locale.localizedString(forLanguageCode: code) ?? code
    }
}

/// The track's language: the shared picker (language, script and region, checked by the worker against the IANA
/// registry), the same one the chapter editor uses (D-123).
private struct TrackLanguagePicker: View {
    @Binding var selection: String

    var body: some View {
        LabeledContent("Language") {
            LanguageTagField(language: $selection)
        }
    }
}

/// Keeps metadata labels aligned while allowing values and controls to expand.
private struct MetadataFieldLayout: LabeledContentStyle {
    /// Give the label its own wrapping column and the value the remaining width.
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .top, spacing: 12) {
            configuration.label
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .frame(width: 132, alignment: .leading)
            configuration.content
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Presents the file snapshot and track settings without changing playback-critical fields.
private struct MetadataEditor: View {
    @ObservedObject var workflow: Workflow
    let document: MetadataDocument
    @ObservedObject var draft: MetadataDraft

    /// Bind displayed values to the draft and drop entries that are restored to their original value.
    private func value(_ key: String, _ original: String, _ changes: Binding<[String: String]>) -> Binding<String> {
        Binding(get: { changes.wrappedValue[key] ?? original }, set: { value in
            changes.wrappedValue[key] = value == original ? nil : value
        })
    }

    /// Resolve or update a track property against the read-only snapshot and current draft.
    private func trackValue(_ track: MetadataDocument.Track, _ key: String) -> String {
        draft.trackProperties[track.id]?[key] ?? track.options.first { $0.id == key }?.value ?? ""
    }

    /// Resolve or update a track property against the read-only snapshot and current draft.
    private func trackValue(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption) -> Binding<String> {
        Binding(get: { trackValue(track, option.id) }, set: { value in
            var changes = draft.trackProperties[track.id] ?? [:]
            changes[option.id] = value == option.value ? nil : value
            draft.trackProperties[track.id] = changes.isEmpty ? nil : changes
        })
    }

    /// Suggests a language only when every original audio track agrees on one known tag.
    private var originalAudioLanguage: String? {
        let languages = document.tracks.filter {
            $0.mediaKind == "audio" && trackValue($0, "original") == "1"
        }.map { trackValue($0, "language").trimmingCharacters(in: .whitespaces).lowercased() }
        let known = Set(languages)
        guard known.count == 1, let language = known.first,
              !["", "und", "mul", "zxx", "mis"].contains(language.split(separator: "-").first.map(String.init) ?? "") else {
            return nil
        }
        return language
    }

    /// Identify a track by its numbered description and current display title.
    private func trackLabel(_ track: MetadataDocument.Track) -> String {
        let title = draft.tracks[track.id] ?? track.title
        return title.isEmpty ? track.label : "\(track.label) — \(title)"
    }

    /// Limit fallback and subtitle choices to other compatible visible tracks.
    private func referenceOptions(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption)
    -> [MetadataDocument.Track] {
        let kind = option.id == "fallback" ? "audio" : "subtitle"
        return document.tracks.filter {
            $0.id != track.id && $0.editable && $0.mediaKind == kind &&
            (kind != "audio" || $0.codec != track.codec || $0.id == trackValue(track, option.id))
        }
    }

    /// Render the appropriate control for each permitted native track property.
    @ViewBuilder
    private func trackField(_ track: MetadataDocument.Track, _ option: MetadataDocument.TrackOption) -> some View {
        let setting = trackValue(track, option)
        if draft.editing {
            switch option.kind {
            case "flag":
                Toggle(option.label, isOn: Binding(get: { setting.wrappedValue == "1" },
                                                    set: { setting.wrappedValue = $0 ? "1" : "0" }))
            case "reference":
                LabeledContent(option.label) {
                    Picker(option.label, selection: setting) {
                        Text("None").tag("")
                        ForEach(referenceOptions(track, option)) { other in Text(trackLabel(other)).tag(other.id) }
                    }
                    .labelsHidden()
                    .frame(maxWidth: .infinity)
                }
                .help(option.id == "fallback" ? "Choose another encoding of the same audio mix." :
                    "Choose the subtitle track associated with this audio.")
            case "text" where option.id == "language":
                TrackLanguagePicker(selection: setting)
                if track.mediaKind == "video",
                   ["", "und"].contains(setting.wrappedValue.lowercased()), let language = originalAudioLanguage {
                    Button("Use Original Audio Language (\(language))") { setting.wrappedValue = language }
                }
            default:
                LabeledContent(option.label) {
                    TextField(option.label, text: setting,
                              prompt: option.id == "track_source" ? Text("e.g. Blu-ray, a service or a release") : nil)
                        .labelsHidden()
                }
                .help(option.id == "track_source" ? "Where this track came from, for example the release or the service. "
                    + "Saved as a track note in MKV; MP4 and MOV cannot hold it." : "")
            }
        } else {
            let value = setting.wrappedValue
            LabeledContent(option.label) {
                switch option.kind {
                case "flag":
                    Text(value == "1" ? "Yes" : "No")
                case "reference":
                    Text(document.tracks.first { $0.id == value }.map(trackLabel) ?? "None")
                case "text" where option.id == "language":
                    Text("\(TrackLanguage.displayName(for: value)) (\(value))")
                default:
                    Text(value.isEmpty ? "—" : value)
                }
            }
        }
    }

    var body: some View {
        ScrollsWhenCramped(minimumHeight: 460) { content }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(workflow.metadataSource?.lastPathComponent ?? "Metadata")
                .font(.headline)
                .textSelection(.enabled)
            HSplitView {
                List(selection: $draft.selectedTrack) {
                    Label("File Metadata", systemImage: "tag").tag("file")
                    Section("Tracks (\(document.tracks.count))") {
                        ForEach(document.tracks) { track in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(track.label).font(.caption)
                                let title = draft.tracks[track.id] ?? track.title
                                if !title.isEmpty { Text(title).lineLimit(2) }
                            }
                            .tag(track.id)
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
                .frame(minWidth: 175, idealWidth: 235)
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if let track = document.tracks.first(where: { $0.id == draft.selectedTrack }) {
                            Text(track.label).font(.headline)
                            LabeledContent("Track title") {
                                if draft.editing && track.editable {
                                    TextField("Track title", text: value(track.id, track.title, $draft.tracks))
                                        .labelsHidden()
                                } else {
                                    Text(track.title.isEmpty ? "—" : track.title).textSelection(.enabled)
                                }
                            }
                            if !track.editable {
                                Text("This track is read-only.").foregroundStyle(.secondary)
                            }
                            ForEach(track.options) { trackField(track, $0) }
                        } else {
                            Text(document.kind == "episode" ? "Episode" : "Movie").font(.headline)
                            ForEach(document.fields) { field in
                                LabeledContent(field.label) {
                                    if draft.editing {
                                        let text = value(field.id, field.value, $draft.fields)
                                        if let choices = field.choices {
                                            Picker(field.label, selection: text) {
                                                ForEach(choices) { choice in Text(choice.label).tag(choice.id) }
                                            }
                                            .labelsHidden()
                                            .frame(maxWidth: .infinity)
                                        } else if field.multiline {
                                            TextEditor(text: text)
                                                .frame(minHeight: field.id == "plot" ? 82 : 48)
                                                .accessibilityLabel(field.label)
                                        } else {
                                            TextField(field.label, text: text).labelsHidden()
                                        }
                                    } else {
                                        let text = field.choices?.first { $0.id == field.value }?.label ?? field.value
                                        Text(text.isEmpty ? "—" : text)
                                            .fixedSize(horizontal: false, vertical: true)
                                            .textSelection(.enabled)
                                    }
                                }
                            }
                            if document.tvdbCredit == true {
                                Link("Metadata provided by TheTVDB", destination: URL(string: "https://thetvdb.com/")!)
                                    .font(.caption)
                            }
                        }
                    }
                    .labeledContentStyle(MetadataFieldLayout())
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                }
                .frame(minWidth: 320, maxWidth: .infinity, maxHeight: .infinity)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .disabled(workflow.running)
            if draft.editing {
                Text("Enter one genre or credit per line. File title is the embedded title.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            if !workflow.metadataStatus.isEmpty {
                if workflow.running && workflow.tab == .metadata {
                    JobProgressView(title: "Metadata progress", fraction: workflow.estimator?.fraction ?? 0,
                                    estimator: workflow.estimator)
                }
                Text(workflow.metadataStatus).font(.caption)
            }
            if workflow.metadataStatus.hasPrefix("Could not") {
                DisclosureGroup("Run Log") {
                    RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                        .frame(height: 120)
                }
            }
            HStack {
                if draft.editing {
                    Button("Cancel", action: draft.resetEdits).keyboardShortcut(.cancelAction)
                    Spacer()
                    Button("Export Library Package…") {
                        workflow.saveMetadata(document, fields: draft.fields, tracks: draft.tracks,
                                              trackProperties: draft.trackProperties, replaceOriginal: false)
                    }
                    .disabled(!draft.hasEdits)
                    Button("Save Changes…") {
                        workflow.saveMetadata(document, fields: draft.fields, tracks: draft.tracks,
                                              trackProperties: draft.trackProperties, replaceOriginal: true)
                    }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!draft.hasEdits || !document.replaceAllowed)
                    .help(document.replaceAllowed ? "Save at the original path and move the old version to Trash."
                          : "This file cannot be replaced. Export a library package instead.")
                } else {
                    Button("Choose File…", action: workflow.chooseMetadataSource)
                    Button("Look Up & Tag…", action: workflow.searchAndTag)
                        .disabled(document.readOnlyReason != nil)
                    Button("Chapters…") { if let source = workflow.metadataSource { workflow.showChapters(of: source, forRemux: false) } }
                        .disabled(workflow.metadataSource.map { !ChapterTarget.canEdit($0) } ?? true)
                        .help("Edit this file's chapters without remuxing. Works for MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC and Ogg files.")
                    Spacer()
                    if let reason = document.readOnlyReason {
                        Text(reason).font(.caption).foregroundStyle(.secondary).lineLimit(3)
                    }
                    Button("Edit") { draft.editing = true }.keyboardShortcut(.defaultAction)
                        .disabled(document.readOnlyReason != nil)
                }
            }
            .disabled(workflow.running)
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// Edits one file’s override without changing the batch defaults.
private struct QueueFileEditor: View {
    let source: URL
    let inspection: QueueInspection
    /// True when this file has a Start or End set in the queue: a trimmed file is always a new file, without tags (D-156).
    let trimmed: Bool
    @Binding var options: QueueOptions
    let apply: (QueueOptions?) -> Void
    /// The name typed for this file so far, what a name and options not yet saved would give, and where to keep it.
    let initialName: String?
    let preview: (QueueOptions, String?) -> PlannedOutput?
    let saveName: (String?) -> Void
    @State private var typedName: String? = nil
    @Environment(\.dismiss) private var dismiss

    /// What the option rules say for this file with the choices made so far (OptionRules, #388).
    private var judge: (RemuxOption) -> BatchApplicability {
        fileJudge(options, inspection.optionFacts(trimmed: trimmed && !options.isAudio && !inspection.copiesWhole(options.format)))
    }

    /// Lossless companions: the speaker choice for this file and what each track gets, as the worker planned it.
    /// Swift only words the plan; it does not work out what can be made.
    private var losslessCopies: some View {
        let outcomes = inspection.companionOutcomes(for: options)
        let lines = (outcomes ?? []).flatMap(CompanionRows.detailLines)
        return VStack(alignment: .leading, spacing: 4) {
            Text("Lossless copies").font(.headline)
            Picker("When ALAC cannot hold the speakers", selection: Binding(
                get: { options.speakerFallback ?? "setting" },
                set: { options.speakerFallback = $0 == "setting" ? nil : $0 })) {
                Text("Use setting (\(SpeakerFallback.title(SpeakerFallback.setting())))").tag("setting")
                ForEach(SpeakerFallback.all, id: \.self) { Text(SpeakerFallback.title($0)).tag($0) }
            }
            .disabled(!judge(.speakerFallback).enabled)
            .help(judge(.speakerFallback).tooltip ?? "Applies to a lossless track whose speakers ALAC cannot hold, such as an ordinary 7.1 mix.")
            if let why = judge(.speakerFallback).caption {
                Text(why).font(.caption).foregroundStyle(.secondary)
            }
            if outcomes == nil {
                Text(options.addALAC || options.addFLAC ? "The plan for this file is not available." : "Turn on Add ALAC Companions or Add FLAC Companions to see what each lossless track gets.")
                    .font(.caption).foregroundStyle(.secondary)
            } else if lines.isEmpty {
                Text("No lossless copy is needed for this file with these choices.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                    Text(line).font(.caption).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if let note = CompanionRows.spaceNote(outcomes) {
                Text(note).font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("Options for This File").font(.headline)
                Text(source.lastPathComponent)
                    .fontWeight(.semibold)
                    .textSelection(.enabled)
                Text(source.deletingLastPathComponent().path)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(source.path)
            }
            if let blocker = inspection.blocker(for: options) {
                Text(blocker).foregroundStyle(.red)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let output = preview(options, typedName) {
                        if output.replaces {
                            Text("Replaces the original: \(output.plan.name)").font(.callout)
                        } else {
                            OutputNameField(subject: source.lastPathComponent, typed: $typedName,
                                            defaultStem: output.defaultStem, plan: output.plan,
                                            fileExtension: output.fileExtension)
                        }
                    }
                    DisclosureGroup("Detected Tracks") {
                        Text(inspection.tracks.joined(separator: "\n")).font(.callout)
                    }
                    if !options.isAudio && !inspection.copiesWhole(options.format) && inspection.videoHdr.contains(where: { $0.summary != "SDR" }) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Video HDR (copied video, no re-encode)").font(.headline)
                            ForEach(inspection.videoHdr, id: \.stream) { video in
                                VStack(alignment: .leading, spacing: 4) {
                                    Text("Track \(video.track): \(video.summary)").font(.callout)
                                    HDRToggles(
                                        choices: Binding(
                                            get: { options.hdrByStream[video.stream] ?? options.hdr },
                                            set: { options.hdrByStream[video.stream] = $0 }),
                                        available: { video.eligible.contains($0) },
                                        reason: { video.reasons[$0] }, videos: [video],
                                        showsApplicableChecksOnly: true)
                                        .padding(.leading, 16)
                                }
                            }
                            if let note = options.skippedDolbyVisionNote(for: inspection) {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                            }
                            // The clash with embedded MKV captions is now one of the rules (.hdr), not a check here (#388).
                            if ["dv-from-hdr10plus", "dv-from-hdr10", "strip-dv", "strip-hdr10plus"]
                                .contains(where: { judge(.hdr($0)).caption == OptionRules.hdrWithCEA }) {
                                Text(OptionRules.hdrWithCEA).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    if options.isAudio, let left = inspection.leftOut?[options.format], !left.isEmpty {
                        Text("Left out of \(options.format): \(left.joined(separator: ", ")).").font(.callout)
                    }
                    if let channels = inspection.programmes, channels.count > 1 {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Channels").font(.headline)
                            Text("This recording holds \(channels.count) channels. Each one ticked is saved as its own file, with only its own tracks.")
                                .font(.caption).foregroundStyle(.secondary)
                            ForEach(channels) { channel in
                                Toggle(channel.name, isOn: Binding(
                                    get: { options.programmes?.contains(channel.number) ?? true },
                                    set: { on in
                                        var chosen = options.programmes ?? Set(channels.map(\.number))
                                        if on { chosen.insert(channel.number) } else { chosen.remove(channel.number) }
                                        options.programmes = chosen
                                    }))
                                    // The last channel stays ticked, as a job with none would save nothing.
                                    .disabled((options.programmes ?? Set(channels.map(\.number))) == [channel.number])
                            }
                        }
                    }
                    if let shapes = inspection.pictureShapes, shapes.count > 1 {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Picture shape").font(.headline)
                            Text("This recording changes shape. MP4 and MOV keep every shape. For MKV, choose the shape the file states.")
                                .font(.caption).foregroundStyle(.secondary)
                            Picker("MKV states", selection: Binding(
                                get: { options.pictureShape ?? "setting" },
                                set: { options.pictureShape = $0 == "setting" ? nil : $0 })) {
                                Text("Follow the setting (\(PictureShapeChoice.title(PictureShapeChoice.setting())))").tag("setting")
                                Text("Longest-running part").tag("longest")
                                Text("First part").tag("first")
                                ForEach(shapes) { shape in
                                    Text("\(shape.name), shown at \(shape.times)").tag("choose:\(shape.number)")
                                }
                            }
                            // Only MKV states one shape; for MP4 and MOV the choice is greyed with the rules' reason (#388).
                            .disabled(!judge(.pictureShape).enabled)
                            .help(judge(.pictureShape).tooltip ?? "")
                        }
                    }
                    QueueOptionControls(options: $options, mediaTypes: inspection.capabilities,
                                        judge: judge,
                                        formats: inspection.formats(for: options),
                                        copiesWhole: inspection.copiesWhole(options.format),
                                        copyNote: inspection.copyNote ?? "", showsHDR: false)
                    if !options.isAudio, !inspection.copiesWhole(options.format),
                       inspection.capabilities.contains("companion-alac") || inspection.capabilities.contains("companion-flac") {
                        losslessCopies
                    }
                }
            }
            HStack {
                Button("Use Batch Defaults") { apply(nil); dismiss() }
                Spacer()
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
    }
}

// ---- QueueEditorSelection ----
// Wraps the URL of the listed file whose options sheet is open. Identifiable (id = the URL itself) so SwiftUI
// can drive a sheet(item:) from it: the sheet shows while a selection exists and closes when it is nil.
// See https://developer.apple.com/documentation/swiftui/view
/// Identifies which file owns the open options sheet.
private struct QueueEditorSelection: Identifiable {
    // The input file being edited; also the key into the per-file override dictionaries on Workflow.
    let source: URL
    // Identity for Identifiable: the same file always gives the same id, so re-selecting it does not recreate the sheet.
    var id: URL { source }
}

// ---- AppCommands ----
// The menu bar: File (open/save report), Edit (find in report), Help, a Go menu to switch tabs and a Jobs menu.
// Every job item is disabled while a per-file sheet is open (see `editing`) or while the Workflow state
// says the action would be unsafe, so a shortcut cannot start a second job or change inputs mid-run.
// Reads Workflow only; it changes nothing itself except through Workflow methods.
// See https://developer.apple.com/documentation/swiftui/scene
/// Menu bar commands for opening files, moving between tabs and running jobs.
private struct AppCommands: Commands {
    // The shared job model; @ObservedObject re-evaluates the menus whenever a @Published value on it changes so enabled states stay current.
    // See https://developer.apple.com/documentation/swiftui/observedobject
    @ObservedObject var workflow: Workflow

    // The per-file options sheet is editing a listed file, so job commands wait for it to close.
    // True while any per-file sheet (options editor, trim, chapter editor) is open. Menu job commands use it to disable themselves.
    private var editing: Bool { workflow.editor != nil || workflow.trimming != nil || workflow.chapterTarget != nil }

    // The menu structure. CommandGroup(replacing:/after:) swaps or extends a standard macOS menu section; CommandMenu adds a new menu.
    var body: some Commands {
        // Replaces the standard File > New group with Open Files and Save Report.
        CommandGroup(replacing: .newItem) {
            // Command-O opens the file chooser for whichever tab is showing; disabled while a sheet is open.
            Button("Open Files…") { workflow.openForCurrentTab() }.keyboardShortcut("o").disabled(editing)
            // Command-S saves the Properties report to a file.
            Button("Save Report…") { workflow.saveReport() }.keyboardShortcut("s")
                // Only meaningful on the Properties tab and when a report has been built.
                .disabled(workflow.tab != .properties || !workflow.hasPropertiesReport)
        }
        // Adds Find in Report after the standard Cut/Copy/Paste group in the Edit menu.
        CommandGroup(after: .pasteboard) {
            // Command-F. The two branches below pick which find to run.
            Button("Find in Report") {
                // The grouped view has its own search field; the raw views use the text find bar.
                // Grouped mode: tell the grouped view (via a notification) to focus its search field.
                if workflow.propertiesMode == .grouped { NotificationCenter.default.post(name: .propertiesFocusSearch, object: nil) }
                // Raw text modes: show the NSTextView find bar instead.
                else { PropertiesTextView.find() }
            }
            // Command-F.
            .keyboardShortcut("f")
            // Disabled unless the Properties tab is showing a report.
            .disabled(workflow.tab != .properties || !workflow.hasPropertiesReport)
        }
        // Replaces the standard Help menu contents with the app's own guide command (see HelpGuide.swift).
        CommandGroup(replacing: .help) { GuideCommand() }
        // The Go menu: Command-1 to Command-5 jump to each tab (keys given in tabButton calls).
        CommandMenu("Go") {
            tabButton("Remuxing", .remuxing, "1")
            tabButton("Joining", .joining, "2")
            tabButton("Queue", .queue, "3")
            tabButton("Properties", .properties, "4")
            tabButton("Metadata", .metadata, "5")
        }
        // The Jobs menu: start, queue, join, stop and housekeeping commands.
        CommandMenu("Jobs") {
            // Run the current files now. Needs `canRemuxNow` (ready files, tools present, nothing running).
            Button("Remux Now") { workflow.remuxNow() }
                .disabled(editing || !workflow.canRemuxNow)
            // Queue every ready input file with its current options. Shift-Command-A avoids clashing with Select All.
            Button("Queue Ready Files") { workflow.addToQueue() }
                // Command+Shift+A.
                .keyboardShortcut("a", modifiers: [.command, .shift])
                // Nothing to queue, or still inspecting, means disabled.
                .disabled(editing || workflow.runnable.isEmpty || workflow.inspecting)
            // Run every pending job in the queue.
            Button("Run Queue") { workflow.runQueue() }
                // Command-R.
                .keyboardShortcut("r")
                // Needs pending jobs and no job already running or inspection in progress.
                .disabled(editing || workflow.pendingJobs.isEmpty || workflow.running || workflow.inspecting)
            // Switches to the Joining tab first so the user sees the join progress, then starts the join.
            Button("Join Clips") { workflow.tab = .joining; workflow.joinClips() }
                // Command-J.
                .keyboardShortcut("j")
                // Needs clips, a valid order (joinOrderProblem == nil) and an idle app.
                .disabled(editing || workflow.running || workflow.inspecting || workflow.joinSources.isEmpty || workflow.joinOrderProblem != nil)
            // Visual separator line between groups of items.
            Divider()
            // Ask to stop the running job (the app confirms and removes the unfinished output).
            Button("Stop Job…") { workflow.stopJob() }
                // Command-period is the long-standing macOS shortcut for cancel.
                .keyboardShortcut(".")
                // canStop is true only while a job is running.
                .disabled(editing || !workflow.canStop)
            Divider()
            // Empty the input file list.
            Button("Clear Input Files") { workflow.clear() }
                // Nothing to clear, or inspecting in progress, disables it.
                .disabled(editing || workflow.sources.isEmpty || workflow.inspecting)
            // Open the tool set-up flow (finding/installing ffmpeg and friends).
            Button("Set Up Tools…") { workflow.setupTools() }
                // Not while a job runs or files are being inspected.
                .disabled(editing || workflow.running || workflow.inspecting)
            // Reveal the log folder; always allowed.
            Button("Open Logs") { workflow.openLogs() }
        }
    }

    /// Builds one Go-menu item that selects a tab.
    /// - Parameters:
    ///   - title: the menu text.
    ///   - tab: the tab to show.
    ///   - key: the Command-key shortcut (a digit).
    private func tabButton(_ title: String, _ tab: WorkflowTab, _ key: KeyEquivalent) -> some View {
        // Setting workflow.tab switches the visible tab; the key becomes Command-<key>.
        Button(title) { workflow.tab = tab }.keyboardShortcut(key)
    }
}

// ---- RemuxLogPane ----
// The Run Log panel shown beside the remux controls: a scrolling monospaced transcript of the worker's output
// plus a Follow Output checkbox. When Follow is on the view scrolls to the newest line as text arrives.
// See https://developer.apple.com/documentation/swiftui/view
private struct RemuxLogPane: View {
    // The full log text so far; empty before a run starts.
    let transcript: String
    // Two-way link to the owner's Follow Output flag; @Binding means this view edits the parent's value.
    // See https://developer.apple.com/documentation/swiftui/binding
    @Binding var follow: Bool

    // Layout: a header row (title and checkbox) above a scrolling text area.
    var body: some View {
        // Vertical stack, left-aligned, 8 points between rows.
        VStack(alignment: .leading, spacing: 8) {
            // Header row.
            HStack {
                // Panel title, styled as a heading.
                Text("Run Log").font(.headline)
                // Pushes the checkbox to the right edge.
                Spacer()
                // Checkbox bound to `follow`.
                Toggle("Follow Output", isOn: $follow).toggleStyle(.checkbox)
            }
            // ScrollViewReader gives a proxy ('reader') that can scroll to an item by id.
            ScrollViewReader { reader in
                // The scrolling area.
                ScrollView {
                    // Zero spacing so the text and the end marker stack tightly.
                    VStack(alignment: .leading, spacing: 0) {
                        // Shows a hint while empty, otherwise the transcript.
                        Text(transcript.isEmpty ? "Output will appear here when a remux starts." : transcript)
                            // Monospaced so columns in tool output line up.
                            .font(.system(.caption, design: .monospaced))
                            // Lets the user select and copy log text.
                            .textSelection(.enabled)
                            // Fill the width and left-align.
                            .frame(maxWidth: .infinity, alignment: .leading)
                        // An invisible 1-point marker at the very end; its id 'log-end' is the scroll target.
                        Color.clear.frame(height: 1).id("log-end")
                    }
                }
                // Every time the transcript grows, scroll down if Follow is on. The underscore ignores the new value.
                .onChange(of: transcript) { _ in
                    // anchor .bottom puts the end marker at the bottom edge of the view.
                    if follow { reader.scrollTo("log-end", anchor: .bottom) }
                }
                // Turning Follow on jumps to the end at once rather than waiting for the next line.
                .onChange(of: follow) { enabled in
                    // Only scroll when it was just switched on, not off.
                    if enabled { reader.scrollTo("log-end", anchor: .bottom) }
                }
                // VoiceOver reads this name for the log area.
                .accessibilityLabel("Run log output")
            }
        }
        // 12 points of padding around the pane.
        .padding(12)
        // Expand to fill the available space, pinning content to the top left.
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

// ---- MacRemuxHelperApp ----
// The program entry point (@main). Declares the main window group, the commands and the Settings scene.
// The type keeps a few app-wide @AppStorage values here so the window re-renders when they change.
// See https://developer.apple.com/documentation/swiftui/app
/// Defines the main workflow window and macOS Settings scene.
// Marks this type as where the program starts (no main.swift needed because the build uses -parse-as-library).
@main
struct MacRemuxHelperApp: App {
    // How long lines in the Properties report are shown (wrap or scroll). Same UserDefaults key as the Settings choice.
    /// Shared with the Settings choice of the same name (D-197).
    // @AppStorage reads and writes UserDefaults and refreshes the view when the value changes.
    // See https://developer.apple.com/documentation/swiftui/appstorage
    @AppStorage(PropertiesLongLines.storageKey) private var longLines = PropertiesLongLines.wrap.rawValue
    // Tracks whether macOS lets the app control System Events (needed for Sleep, Restart, Shut down).
    @ObservedObject private var automation = AutomationModel.shared
    // Connects the AppKit AppDelegate (quit handling, open-file events) to this SwiftUI app.
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    // Owns the one shared Workflow for the app's lifetime; @StateObject creates it once.
    // See https://developer.apple.com/documentation/swiftui/stateobject
    @StateObject private var workflow = Workflow.shared
    // Whether joining looks up catalogue titles online; off by default.
    @AppStorage(JoinLookup.key) private var joinLookup = false
    // Read here so that the Auro-3D lines follow the setting as soon as it changes.
    // Whether unchecked Auro-3D audio is protected (kept untouched); on by default.
    @AppStorage(AudioSettings.protectUncheckedKey) private var protectUnchecked = true

    // Runs once at launch.
    init() {
        // Moves preferences from the old app name's settings into the current ones, so users keep their choices.
        AppIdentity.migratePreferences()
    }

    // The one-line status text under the queue: 'Inspecting files...' while looking at inputs, otherwise the Workflow status.
    private var queueStatus: some View {
        // Inspection text is shown only when no job is running, so a running job's own status is not hidden.
        Text(workflow.inspecting && !workflow.running ? "Inspecting files…" : workflow.status)
    }

    // The Stop button shown only while a job is active.
    private var stopButton: some View {
        // role .destructive gives the red/warning look; the label changes to 'Stopping...' once a stop is under way.
        Button(workflow.stopping ? "Stopping…" : "Stop", role: .destructive, action: workflow.stopJob)
            // Disabled when nothing can be stopped (already stopping or idle).
            .disabled(!workflow.canStop)
            // Tooltip: stopping also deletes the partly written output file.
            .help("Stop the running job and remove its unfinished output")
    }

    // The row of buttons under the file list: retry, open output, stop, run actions and the When-finished choice.
    private var queueActions: some View {
        // Horizontal row.
        HStack {
            // Only offered when some files failed to inspect.
            if !workflow.inspectionFailures.isEmpty {
                // Re-runs inspection of the failed files.
                Button("Retry Inspection", action: workflow.retryInspection)
                    // Not while inspection is already running.
                    .disabled(workflow.inspecting)
            }
            // Opens the folder(s) holding the last job's output; the label is plural when more than one folder was used.
            Button(workflow.lastOutputFolders.count > 1 ? "Open Output Folders" : "Open Output Folder",
                   action: workflow.openOutput)
                // Nothing to open, or a job is still writing, disables it.
                .disabled(workflow.lastOutputFolders.isEmpty || workflow.running)
            // Show the Stop button only while there is an active job.
            if workflow.activeJob != nil { stopButton }
            // Remux Now: primaryWorkflowButton marks which button is the highlighted main action.
            primaryWorkflowButton(Button("Remux Now", action: workflow.remuxNow))
                // Return key triggers Remux Now when it is possible; otherwise nil gives Return to another button.
                .keyboardShortcut(workflow.canRemuxNow ? .defaultAction : nil)
                // Disabled when nothing is ready to remux.
                .disabled(!workflow.canRemuxNow)
            // Queue Ready Files adds the current files to the queue instead of running them.
            Button("Queue Ready Files", action: workflow.addToQueue)
                // Tooltip text.
                .help("Queue all ready input files with their current options and destination.")
                // Nothing runnable or still inspecting disables it.
                .disabled(workflow.runnable.isEmpty || workflow.inspecting)
            // Per-run choice of what the Mac does after the queue: nil means use the Settings choice.
            Picker("When finished", selection: $workflow.finishOverride) {
                // First entry shows the current Settings choice in brackets and has the tag 'nil' (no override).
                Text("Use setting (\(CompletionAvailability.label(CompletionChoice.setting(in: UserDefaults.standard), automation.status)))").tag(CompletionChoice?.none)
                // One entry per completion choice (do nothing, sleep, restart, shut down...).
                ForEach(CompletionChoice.allCases) { choice in
                    // Label may mark choices that macOS has not allowed (see automation.status).
                    Text(CompletionAvailability.label(choice, automation.status)).tag(CompletionChoice?.some(choice))
                        // An unavailable choice is greyed out unless it is already selected, so a saved override stays visible and changeable.
                        .disabled(!CompletionAvailability.isAvailable(choice, automation.status) && workflow.finishOverride != choice)
                }
            }
            // Size the picker to its content instead of stretching.
            .fixedSize()
            // Tooltip: this choice applies to this run only.
            .help("What the Mac does when every queued job has finished, for this run only. Settings, General, sets the usual choice.")
            // For VoiceOver: explains why Sleep/Restart/Shut down are missing when permission was refused.
            .accessibilityHint(automation.status == .denied ? "Sleep, Restart and Shut down are not available. " + CompletionAvailability.help : "")
            // Re-checks the System Events permission each time the row appears, so a change made in System Settings shows up.
            .onAppear { automation.refresh() }
            // Only when macOS has denied control of System Events.
            if automation.status == .denied {
                // Button that jumps to the Automation page of System Settings.
                Button("Allow in System Settings…") {
                    // URL(string:) returns nil for a bad address, so if-let opens it only when valid. NSWorkspace opens it in System Settings.
                    if let address = URL(string: AutomationStatus.settingsAddress) { NSWorkspace.shared.open(address) }
                }
                // Tooltip explaining what is unavailable and why.
                .help("Sleep, Restart and Shut down are not available: macOS has not allowed MeedyaMuxer to control System Events. " + CompletionAvailability.help)
                // Longer spoken label for VoiceOver users.
                .accessibilityLabel("Open Automation settings. Sleep, Restart and Shut down are not available until you allow it.")
            }
            // Run Queue starts all pending jobs.
            primaryWorkflowButton(Button("Run Queue", action: workflow.runQueue))
                // Return key goes to Run Queue only when Remux Now is not possible (the opposite of the Remux Now rule).
                .keyboardShortcut(workflow.canRemuxNow ? nil : .defaultAction)
                // Needs pending jobs and nothing running.
                .disabled(workflow.pendingJobs.isEmpty || workflow.running)
        }
    }

    // The toolbar above the file list: add/clear files on the left, tools and logs on the right.
    private var queueToolbar: some View {
        // Horizontal row.
        HStack {
            // Opens the file chooser.
            Button("Add Files…", action: workflow.addFiles)
                // Not while inspection is running.
                .disabled(workflow.inspecting)
            // Empties the input list; nothing to clear or inspecting disables it.
            Button("Clear Input Files", action: workflow.clear).disabled(workflow.sources.isEmpty || workflow.inspecting)
            // Flexible gap that pushes the following buttons right.
            Spacer()
            // Opens the advanced options.
            Button("Advanced…", action: workflow.advanced)
                // Locked during a run or inspection so settings cannot change under a running job.
                .disabled(workflow.running || workflow.inspecting)
            // Opens tool set-up.
            Button("Set Up Tools…", action: workflow.setupTools)
                // Same lock as Advanced.
                .disabled(workflow.running || workflow.inspecting)
            // Opens the log folder; always available.
            Button("Open Logs", action: workflow.openLogs)
        }
    }

    /// Right-click actions for a listed file.
    /// Builds that file's context menu: properties, chapters, trim, metadata and Show in Finder.
    /// - Parameter source: the listed input file that was right-clicked.
    // @ViewBuilder lets the function body list several views without wrapping them (they become the context menu items).
    // See https://developer.apple.com/documentation/swiftui/view
    @ViewBuilder
    private func fileMenu(_ source: URL) -> some View {
        // Switches to the Properties tab for this file.
        Button("Show Properties") { workflow.showProperties(of: source) }
        // Label gains '(edited)' once the user has changed this file's chapters.
        Button(workflow.editedChapters[source] == nil ? "Chapters…" : "Chapters… (edited)") {
            // forRemux: true edits the chapters that will be used in the remux output, not just viewed.
            workflow.showChapters(of: source, forRemux: true)
        }
        // Needs idle app and a finished inspection of this file (the chapter list comes from it).
        .disabled(workflow.running || workflow.inspecting || workflow.inspections[source] == nil)
        // Offer a way back only if the user has edited the chapters.
        if workflow.editedChapters[source] != nil {
            // Removing the stored edit makes the remux use the file's own chapters again.
            Button("Use the File's Own Chapters Again") { workflow.editedChapters[source] = nil }
        }
        // Label gains '(set)' once a trim range exists for this file.
        Button(workflow.trimRange(source) == nil ? "Trim…" : "Trim… (set)") {
            // Opens the trim sheet for this file (RemuxTrimTarget wraps it as a JoinClip, the same type Joining uses).
            workflow.trimmingRemux = RemuxTrimTarget(clip: JoinClip(url: source))
        }
        // Needs idle app and a finished inspection (duration and frame rate are needed to trim).
        .disabled(workflow.running || workflow.inspecting || workflow.inspections[source] == nil)
        // Offer Clear Trim only when a trim is set.
        if workflow.trimRange(source) != nil {
            // Removes this file's stored trim range so the whole file is remuxed.
            Button("Clear Trim") { workflow.remuxRanges[source] = nil }
        }
        // Opens the file in the Metadata tab (read-only view unless the user edits).
        Button("View Metadata") { workflow.showMetadata(of: source) }
            // Disabled while a metadata draft is being edited, or when the file type has no metadata tab.
            .disabled(workflow.metadataDraft.editing || !MediaTypes.fileTabs.contains(source.pathExtension.lowercased()))
        // Selects the file in a Finder window (no file is opened or changed).
        Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([source]) }
    }

    // Shows the heading row above the input rows (see the doc comment below).
    /// Above the rows: the drop target when there are no files, and the heading with the Trim by choice (D-185).
    // Reads Workflow state only.
    private var inputHeader: some View {
        // Vertical stack of the drop prompt and the heading row.
        VStack(alignment: .leading, spacing: 10) {
            // Show the prompt when the list is empty, or while a drag is hovering over the window (drop feedback).
            if workflow.sources.isEmpty || workflow.dropTargeted {
                // Prompt with a download-arrow icon.
                Label("Drop video or audio files here", systemImage: "arrow.down.to.line")
                    // Smaller text.
                    .font(.callout)
                    // Grey, so it reads as a hint.
                    .foregroundStyle(.secondary)
                    // Full width, centred.
                    .frame(maxWidth: .infinity)
                    // Inner space.
                    .padding(8)
                    // Tinted background while a drag hovers; clear otherwise.
                    .background(workflow.dropTargeted ? Color.accentColor.opacity(0.15) : Color.clear)
                    // Dashed outline drawn on top to show a drop area.
                    .overlay {
                        // Rounded rectangle with 8 point corners.
                        RoundedRectangle(cornerRadius: 8)
                            // Draws the line inside the shape (strokeBorder) so it is not clipped.
                            .strokeBorder(Color.secondary.opacity(0.4),
                                          // 1 point wide dashes 4 points long.
                                          style: StrokeStyle(lineWidth: 1, dash: [4]))
                    }
            }
            // Once there are files, show the count and the Trim by choice.
            if !workflow.sources.isEmpty {
                // Horizontal row.
                HStack {
                    // Heading with file count.
                    Text("Input Files · \(workflow.sources.count)").font(.headline)
                    // Pushes the picker right.
                    Spacer()
                    // Shared with Joining. Changing it clears the typed sections, which mean something else in the other unit.
                    // Time/Frame picker. The Binding wraps the shared joinUnit: its setter clears both the remux and join trim ranges when the unit really changes (a section typed in seconds is meaningless as frame numbers), then stores the new unit.
                    Picker("Trim by", selection: Binding(get: { workflow.joinUnit },
                                                         set: { if $0 != workflow.joinUnit { workflow.remuxRanges = [:]; workflow.joinRanges = [:] }
                                                                workflow.joinUnit = $0 })) {
                        // Choice stored as 'time'.
                        Text("Time").tag("time")
                        // Choice stored as 'frames'.
                        Text("Frame").tag("frames")
                    }
                    // Shown as a segmented control.
                    .pickerStyle(.segmented)
                    // Keeps the control compact.
                    .frame(maxWidth: 200)
                    // Tooltip.
                    .help("Whether a trim's Start and End are times or picture numbers.")
                }
            }
        }
        // Spacing at left and right.
        .padding(.horizontal, 16)
        // Small gap above.
        .padding(.top, 4)
        // More room below when empty, so the drop prompt is not squashed.
        .padding(.bottom, workflow.sources.isEmpty ? 10 : 4)
        // Locked while inspecting so the unit cannot change under a running inspection.
        .disabled(workflow.inspecting)
    }

    /// One block for every listed file. The first reports its height, so that the list never shows less than a whole row.
    @ViewBuilder private var inputRows: some View {
        // Planned output file names for every runnable source, computed once per refresh and looked up per row.
        let names = workflow.plannedOutputs(workflow.runnable)
        // One block per input file; id: \.self uses the URL itself as identity.
        ForEach(workflow.sources, id: \.self) { source in
            // Stack of the name line, summary line and options.
            VStack(alignment: .leading, spacing: 4) {
                // Top aligned so buttons stay level with the name.
                HStack(alignment: .top) {
                    // Name and summary column.
                    VStack(alignment: .leading, spacing: 2) {
                        // Name plus the Batch Defaults / Custom badge.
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
                                    workflow.overrides[source] == nil ? .secondary.opacity(0.12)
                                        : Color.accentColor.opacity(0.2),
                                    in: Capsule()
                                )
                                // Keep the badge at its natural size.
                                .fixedSize()
                        }
                        // One-line summary of the options this file will use.
                        Text(workflow.queueSummary(for: source))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.tail)
                            .help(workflow.queueSummary(for: source))
                        if let output = names[source] {
                            outputName(of: source, output)
                        }
                        if let note = workflow.remuxAuroNote(source, protects: protectUnchecked) {
                            Text(note)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .help(note + ". A protected track is copied untouched, and no "
                                      + "lossy copy is made from it. See Settings, under Audio, "
                                      + "for tracks that cannot be checked.")
                        }
                        if let line = workflow.trimLine(source) {
                            HStack(spacing: 6) {
                                Text(line).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                    .help("The part you cut away is never lost: the original is kept, and Replace Original and Move to Trash do not apply.")
                                Button("Clear Trim") { workflow.remuxRanges[source] = nil }
                                    .buttonStyle(.link).font(.caption)
                                    .accessibilityLabel("Clear the trim of \(source.lastPathComponent)")
                            }
                        }
                        if let edited = workflow.editedChapters[source] {
                            Text("Edited chapters (\(edited.chapterCount)) will be written")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                        }
                        if let note = workflow.hdrApplicability(for: source) {
                            Text(note)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .help(note)
                        }
                        if let warning = workflow.lossWarning(for: source) {
                            HStack(spacing: 4) {
                                Image(systemName: workflow.lossSymbol(for: source))
                                    .accessibilityHidden(true)
                                Text(warning).lineLimit(1).help(warning)
                                Button("Review…") { workflow.reviewLosses(for: source) }
                                    .buttonStyle(.link)
                                    .accessibilityLabel("Review the details \(source.lastPathComponent) would not keep")
                            }
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Button("Trim…") { workflow.trimmingRemux = RemuxTrimTarget(clip: JoinClip(url: source)) }
                        .disabled(workflow.inspections[source] == nil || workflow.running || workflow.inspecting
                                  || workflow.inspections[source]?.copiesWhole(workflow.options.format) == true)
                        .help("Keep only a section of this file. The new file is always a separate one, and the sound is copied exactly.")
                        .accessibilityLabel("Trim \(source.lastPathComponent) to a section")
                    Button("Chapters…") { workflow.showChapters(of: source, forRemux: true) }
                        .disabled(workflow.inspections[source] == nil || workflow.running || workflow.inspecting)
                        .accessibilityLabel("Edit the chapters of the new file made from \(source.lastPathComponent)")
                    Button("Edit Options…") {
                        workflow.draft = workflow.overrides[source] ?? workflow.options
                        workflow.editor = QueueEditorSelection(source: source)
                    }
                    .disabled(workflow.inspections[source] == nil)
                    .accessibilityLabel("Edit options for \(source.lastPathComponent)")
                    Button("Queue File") {
                        workflow.addFileToQueue(source)
                    }
                    .disabled(!workflow.runnable.contains(source))
                    .accessibilityLabel("Queue \(source.lastPathComponent)")
                    .help("Queue this file only")
                    Button {
                        workflow.removeSource(source)
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .accessibilityLabel("Remove \(source.lastPathComponent) from Remuxing")
                    .help("Remove this file from the list")
                }
                ForEach(workflow.alacGroups(for: source)) { group in
                    if let preferred = group.choices.first {
                        Picker("ALAC source · \(group.label)", selection: Binding(
                            get: {
                                let selected = workflow.alacOverrides[source]?[group.id]
                                return group.choices.first { $0.id == selected }?.id ?? preferred.id
                            },
                            set: { workflow.alacOverrides[source, default: [:]][group.id] = $0 }
                        )) {
                            ForEach(group.choices) { track in
                                Text(track.label).tag(track.id)
                            }
                        }
                        .pickerStyle(.menu)
                        .controlSize(.small)
                    }
                }
            }
            .padding(6)
            .background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 6))
            .contentShape(Rectangle())
            .contextMenu { fileMenu(source) }
            .measured(\.firstRow, if: source == workflow.sources.first)
        }
    }

    /// The shared options, and the jobs that stopped or are waiting, in the middle part that takes the remaining room.
    @ViewBuilder private var batchContent: some View {
        if !workflow.sources.isEmpty {
            GroupBox {
                let count = workflow.sources.count - workflow.overrides.count
                VStack(alignment: .leading, spacing: 8) {
                    Text("\(count) of \(workflow.sources.count) input files use these defaults.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    if workflow.options.hdr.dolbyVisionFromHDR10Plus || workflow.options.hdr.dolbyVisionFromHDR10 {
                        Text("Dolby Vision is only added to eligible video tracks.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    QueueOptionControls(options: $workflow.options, mediaTypes: workflow.mediaTypes,
                                        judge: workflow.batchJudge(), formats: workflow.batchFormats,
                                        hdrVideos: workflow.sources.filter { workflow.overrides[$0] == nil }
                                            .flatMap { workflow.inspections[$0]?.videoHdr ?? [] })
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } label: {
                Text("Batch Defaults").font(.headline)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 6)
        }
        if !workflow.stoppedReviews.isEmpty {
            Divider()
            stoppedJobs
        }
        if !workflow.heldLookups.isEmpty {
            Divider()
            heldLookups
        }
        if !workflow.pendingJobs.isEmpty {
            Divider()
            // The middle part already scrolls, so the list takes the height of all its rows (#387, D-231) and the person
            // can drag the dividers to give it more room, instead of a fixed two-row window.
            pendingQueue(expanded: true)
        }
    }

    private var queueColumn: some View {
        ThreePartColumn(header: { inputHeader }, rows: { inputRows.disabled(workflow.inspecting) },
                        batch: { batchContent.disabled(workflow.inspecting) },
                        controls: { destinationAndActions },
                        log: { RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog) })
        .sheet(item: $workflow.trimmingRemux) { target in
            // The same player and start methods as Joining, with one clip; the output's own format decides
            // which exact starts are possible (D-154).
            let source = target.clip.url
            TrimPlayerView(
                clips: [target.clip], selected: target.id, unit: workflow.joinUnit,
                destinationExtension: (workflow.overrides[source] ?? workflow.options).format.lowercased(),
                values: { _ in
                    let range = workflow.remuxRanges[source] ?? ClipRange()
                    return (range.start, range.end)
                },
                apply: { _, start, end in
                    if let start { workflow.remuxRanges[source, default: ClipRange()].start = start }
                    if let end { workflow.remuxRanges[source, default: ClipRange()].end = end }
                },
                method: { _ in workflow.remuxRanges[source]?.method ?? "" },
                chooseMethod: { _, method in workflow.remuxRanges[source, default: ClipRange()].method = method },
                done: { workflow.trimmingRemux = nil })
            .overlay(alignment: .topTrailing) { GuideButton(topic: "Trim player").padding(6) }
        }
    }

    private var destinationAndActions: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text("New Job Destination").font(.caption).foregroundStyle(.secondary)
                Toggle("Save in Same Folder as Source", isOn: $workflow.useSourceFolder)
                Button("Choose Output Folder…", action: workflow.chooseOutputFolder)
                    .disabled(workflow.useSourceFolder)
                if let folder = workflow.outputFolder {
                    Text(folder.path)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .foregroundStyle(.secondary)
                        .help(folder.path)
                }
            }

            ViewThatFits(in: .horizontal) {
                HStack {
                    queueStatus.fixedSize(horizontal: true, vertical: false)
                    Spacer()
                    queueActions
                }
                VStack(alignment: .leading, spacing: 7) {
                    queueStatus
                    queueActions
                }
            }
            if workflow.activeJob != nil || workflow.progressValue > 0 {
                QueueOverallProgressView(label: workflow.progressLabel, fraction: workflow.progressValue)
            }
            if let job = workflow.activeJob {
                JobProgressView(title: "Progress of \(job.name)", fraction: workflow.jobFraction,
                                estimator: workflow.estimator, phase: workflow.jobStatistics?.phase,
                                queue: workflow.queueBytes)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
    }

    /// The jobs that have finished, each with its result, kept until Clear Finished is pressed (#404).
    private var finishedJobsList: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Finished Jobs · \(workflow.finishedJobs.count)").font(.headline)
                Spacer()
                Button("Clear Finished", action: workflow.clearFinished)
                    .accessibilityLabel("Clear the finished jobs list")
            }
            ForEach(workflow.finishedJobs) { finished in
                HStack(alignment: .top) {
                    JobStateBadge(state: finished.state).frame(width: 90, alignment: .leading)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(finished.name).lineLimit(1).truncationMode(.middle)
                        Text(finished.note).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .accessibilityElement(children: .combine)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    /// Jobs that stopped after their copy for a detail that was not on the agreed list. The row offers Review….
    private var stoppedJobs: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Stopped for review · \(workflow.stoppedReviews.count)").font(.headline)
            Text("Nothing was saved and the originals are not changed. Review the details, then run the job again without them if you wish.")
                .font(.caption)
                .foregroundStyle(.secondary)
            ForEach(workflow.stoppedReviews) { stopped in
                HStack {
                    Text(stopped.job.name).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Button("Review…") { workflow.review(stopped.id) }
                        .disabled(workflow.running)
                        .accessibilityLabel("Review the details that stopped \(stopped.job.name)")
                    Button {
                        workflow.dismissReview(stopped.id)
                    } label: {
                        Image(systemName: "xmark.circle")
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel("Remove \(stopped.job.name) from the stopped list")
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    /// Files whose catalog lookup was not sure and was held for review: pick a match, search another name, or skip.
    private var heldLookups: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Needs review · \(workflow.heldLookups.count) \(workflow.heldLookups.count == 1 ? "file" : "files")")
                .font(.headline)
            Text("These files were finished with the tags they already had, because the catalog lookup was not sure. "
                 + "Resolve opens the file in Metadata, where you can pick a match, search another name or enter an ID.")
                .font(.caption)
                .foregroundStyle(.secondary)
            ForEach(workflow.heldLookups) { held in
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(held.file).lineLimit(1).truncationMode(.middle)
                        Text(held.reason).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Resolve…") { workflow.resolveHeld(held) }
                        .disabled(workflow.running)
                        .accessibilityLabel("Resolve the catalog lookup for \(held.file)")
                    Button("Skip") { workflow.dismissHeld(held.id) }
                        .accessibilityLabel("Skip the catalog lookup for \(held.file)")
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    /// The name a file in the list will be saved under, editable unless it replaces its original.
    @ViewBuilder private func outputName(of source: URL, _ output: PlannedOutput) -> some View {
        if output.replaces {
            Text("Replaces the original: \(output.plan.name)")
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.middle)
            ForEach(output.plan.errors, id: \.self) { Label($0, systemImage: "exclamationmark.triangle").font(.caption) }
        } else {
            OutputNameField(subject: source.lastPathComponent,
                            typed: Binding(get: { workflow.customNames[source] },
                                           set: { workflow.customNames[source] = $0 }),
                            defaultStem: output.defaultStem, plan: output.plan, fileExtension: output.fileExtension)
                .disabled(workflow.inspecting)
        }
    }

    /// Show waiting jobs with each job’s saved settings and removal action.
    private func pendingQueue(expanded: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Queued Jobs · \(workflow.pendingJobs.count) waiting")
                .font(.headline)
            Text("Each job keeps the options it had when queued.")
                .font(.caption)
                .foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    ForEach(workflow.pendingJobs) { job in
                        HStack {
                            JobStateBadge(state: .waiting).frame(width: 90, alignment: .leading)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(job.name) → \(job.outputName)").lineLimit(1).truncationMode(.middle)
                                    .accessibilityLabel("\(job.name), saved as \(job.outputName)")
                                Text(job.settingsSummary).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .help(job.source.path + "\nSaved as " + job.outputName + "\n" + job.settingsSummary)
                            Spacer()
                            Button {
                                workflow.removePendingJob(job.id)
                            } label: {
                                Image(systemName: "minus.circle")
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel("Remove \(job.name) from queue")
                            .disabled(workflow.running)
                        }
                    }
                }
            }
            .frame(height: expanded ? nil : workflow.pendingJobs.count == 1 ? 31 : 66)
            .accessibilityLabel("Waiting jobs")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
    }

    /// Apply the shared appearance and sizing to the main workflow action.
    @ViewBuilder
    private func primaryWorkflowButton(_ button: Button<Text>) -> some View {
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
            button.buttonStyle(.glassProminent)
        } else {
            button.buttonStyle(.borderedProminent)
        }
        #else
        button.buttonStyle(.borderedProminent)
        #endif
    }

    private func joinTime(_ clip: UUID, _ field: WritableKeyPath<ClipRange, String>) -> Binding<String> {
        Binding(get: { (workflow.joinRanges[clip] ?? ClipRange())[keyPath: field] },
                set: { workflow.joinRanges[clip, default: ClipRange()][keyPath: field] = $0 })
    }

    /// The right-click list of a clip's lossless audio tracks, to choose which are treated as Auro-3D.
    private func auroMenu(_ entry: JoinClip) -> some View {
        Menu("Treat as Auro-3D") {
            if let tracks = workflow.joinAuroTracks[entry.url] {
                let selectable = tracks.filter(\.selectable)
                if selectable.isEmpty {
                    Text("No TrueHD, DTS-HD MA, FLAC, ALAC or 24-bit PCM track")
                }
                ForEach(selectable) { track in
                    let detected = workflow.auroDetected(entry.url).contains(track.index)
                    let unchecked = workflow.auroUnchecked.contains(entry.url)
                        || workflow.auroNotChecked(entry.url).contains(track.index)
                    let suffix = detected ? " (detected)" : track.named ? " (recognised from its name)"
                        : !unchecked ? "" : protectUnchecked ? " (not checked, protected)" : " (not checked)"
                    Toggle(track.label + suffix, isOn: Binding(
                        get: { detected || track.named || workflow.joinAuro[entry.id]?[track.index] != nil },
                        set: { workflow.setAuro($0, track: track, clip: entry.id) }))
                    .disabled(detected || track.named)
                }
                if workflow.auroUnchecked.contains(entry.url) || !workflow.auroNotChecked(entry.url).isEmpty {
                    Button("Check for Auro-3D Again") { workflow.detectAuroAgain(entry.url) }
                }
            } else if workflow.joinAuroUnread.contains(entry.url) {
                Text("The tracks could not be read")
                Button("Read Tracks Again") { workflow.readAuroTracks([entry.url]) }
            } else {
                Text("Reading tracks…")
            }
        }
    }

    /// Changing between time and frame entry clears typed values, which would otherwise change meaning.
    private var joinUnitChoice: Binding<String> {
        Binding(get: { workflow.joinUnit },
                set: { if $0 != workflow.joinUnit { workflow.joinRanges = [:] }; workflow.joinUnit = $0 })
    }

    /// Scrolls as a whole when the window is shorter than its controls and the list's minimum need (D-185).
    private var joiningPane: some View {
        ScrollsWhenCramped(minimumHeight: 660) { joiningContent }
    }

    private var joiningContent: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Button("Add Clips…", action: workflow.addJoinClips)
                Button { workflow.moveJoinClip(by: -1) } label: { Image(systemName: "arrow.up") }
                    .disabled(!workflow.canMoveJoinClip(by: -1))
                    .help("Move selected clip up")
                    .accessibilityLabel("Move selected clip up")
                Button { workflow.moveJoinClip(by: 1) } label: { Image(systemName: "arrow.down") }
                    .disabled(!workflow.canMoveJoinClip(by: 1))
                    .help("Move selected clip down")
                    .accessibilityLabel("Move selected clip down")
                Button("Remove", action: workflow.removeJoinClip).disabled(workflow.joinSelection == nil)
                Button("Clear Clips", action: workflow.clearJoinClips).disabled(workflow.joinSources.isEmpty)
                Spacer()
                Button("Set Up Tools…", action: workflow.setupTools)
                    .disabled(workflow.running || workflow.inspecting)
            }
            .disabled(workflow.joining)
            List(selection: $workflow.joinSelection) {
                ForEach(Array(workflow.joinList.enumerated()), id: \.element.id) { index, entry in
                    let clip = entry.url
                    HStack {
                        Text("\(index + 1).").monospacedDigit().foregroundStyle(.secondary)
                        VStack(alignment: .leading) {
                            Text(clip.lastPathComponent).lineLimit(1)
                            Text(clip.deletingLastPathComponent().path)
                                .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                .truncationMode(.middle)
                            if let note = workflow.auroNote(entry) {
                                Label(note, systemImage: "lock.shield")
                                    .font(.caption)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .help("These tracks are copied untouched, or converted only to same-rate "
                                          + "24-bit PCM from a lossless source")
                            }
                            if let note = workflow.auroCheckNote(entry, protects: protectUnchecked) {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .help(protectUnchecked
                                          ? "A track that cannot be checked is copied untouched or turned into "
                                            + "24-bit PCM only. To change this, see Settings, under Audio"
                                          : "A track that cannot be checked is protected only if its name says "
                                            + "Auro-3D or you choose it by right-clicking the clip")
                            }
                            if let note = workflow.joinStartNotes[entry.id] {
                                Text(note).font(.caption).foregroundStyle(.secondary)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        Spacer()
                        Button {
                            workflow.joinSelection = entry.id
                            workflow.trimming = TrimTarget(id: entry.id)
                        } label: { Image(systemName: "scissors") }
                        .help("Play this clip and set its start and end")
                        .accessibilityLabel("Preview and trim \(clip.lastPathComponent)")
                        TextField("Start", text: joinTime(entry.id, \.start),
                                  prompt: Text(workflow.joinUnit == "frames" ? "1" : "0:00:00.000000000"))
                            .labelsHidden()
                            .frame(width: 150)
                            .accessibilityLabel("Start for \(clip.lastPathComponent)")
                        Text("to").foregroundStyle(.secondary)
                        TextField("End", text: joinTime(entry.id, \.end),
                                  prompt: Text(workflow.joinUnit == "frames" ? "Last frame" : "End of clip"))
                            .labelsHidden()
                            .frame(width: 150)
                            .accessibilityLabel("End for \(clip.lastPathComponent)")
                    }
                    .disabled(workflow.joining)
                    .contextMenu {
                        Button("Use Again at End of List") { workflow.repeatJoinClip(entry.id) }
                        auroMenu(entry)
                        Divider()
                        fileMenu(clip)
                    }
                    .tag(entry.id)
                }
                .onMove { workflow.moveJoinClips(from: $0, to: $1) }
                .moveDisabled(workflow.joining)
            }
            .frame(minHeight: 120)
            .onDeleteCommand { if !workflow.joining { workflow.removeJoinClip() } }
            .sheet(item: $workflow.trimming) { target in
                TrimPlayerView(
                    clips: workflow.joinList, selected: target.id, unit: workflow.joinUnit,
                    destinationExtension: workflow.joinFormat,
                    values: { clip in
                        let range = workflow.joinRanges[clip] ?? ClipRange()
                        return (range.start, range.end)
                    },
                    apply: { clip, start, end in
                        if let start { workflow.joinRanges[clip, default: ClipRange()].start = start }
                        if let end { workflow.joinRanges[clip, default: ClipRange()].end = end }
                    },
                    method: { workflow.joinRanges[$0]?.method ?? "" },
                    chooseMethod: { clip, method in workflow.joinRanges[clip, default: ClipRange()].method = method },
                    done: { workflow.trimming = nil })
                .overlay(alignment: .topTrailing) { GuideButton(topic: "Trim player").padding(6) }
            }
            .overlay {
                if workflow.joinSources.isEmpty {
                    Text("Drop MKV, MP4, M4V or MOV clips, television recordings (TS, M2TS, MTS) or DVD and camcorder files (VOB, MPG, MOD, TOD), here, or click Add Clips.")
                        .foregroundStyle(.secondary)
                        .allowsHitTesting(false)
                }
            }
            .overlay {
                if workflow.dropTargeted && !workflow.joining {
                    RoundedRectangle(cornerRadius: 6).strokeBorder(Color.accentColor, lineWidth: 2)
                        .allowsHitTesting(false)
                }
            }
            HStack {
                Picker("Start and end by", selection: joinUnitChoice) {
                    Text("Time").tag("time")
                    Text("Frame").tag("frames")
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 260)
                .disabled(workflow.joining)
                Spacer()
                Button("Preview and Trim…") {
                    if let clip = workflow.joinSelection { workflow.trimming = TrimTarget(id: clip) }
                }
                .keyboardShortcut("t")
                .disabled(workflow.joinSelection == nil || workflow.joining)
                .help("Play the selected clip and set its start and end (Command-T)")
                Button("Use Again") {
                    if let clip = workflow.joinSelection { workflow.repeatJoinClip(clip) }
                }
                .disabled(workflow.joinSelection == nil)
                .help("Add the selected clip's file again at the end, to use another section of it")
                .disabled(workflow.joining)
            }
            Text("Blank uses the very start and very end of a clip. "
                 + (workflow.joinUnit == "frames" ? "Frames count from 1, and the end frame is included. "
                                                  : "Enter seconds, mm:ss or hh:mm:ss, to the nanosecond (up to nine decimal places). ")
                 + "Video is copied, with one exception: in MKV, an HEVC start between keyframes can be exact by "
                 + "re-compressing the frames up to the next keyframe without any loss. In MP4 and MOV most starts "
                 + "between keyframes are exact, with the pictures before them hidden. Otherwise a start moves back to "
                 + "a keyframe. An end is exact where the video allows. "
                 + "Drag clips to change their order.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Picker("Output", selection: $workflow.joinFormat) {
                    Text("MKV").tag("mkv")
                    Text("MP4").tag("mp4")
                    Text("MOV").tag("mov")
                }
                .pickerStyle(.segmented)
                .fixedSize()
                .disabled(workflow.joining)
                Toggle("Look Up Catalog Metadata", isOn: $joinLookup)
                    .disabled(workflow.joining)
                    .help("Tag the joined file from the catalogs chosen in Settings, under Catalogs. Tags go into the joined file only.")
                Spacer()
                if workflow.joining { stopButton }
                primaryWorkflowButton(Button("Join Clips", action: workflow.joinClips))
                    .disabled(workflow.running || workflow.inspecting || workflow.joinSources.isEmpty
                              || workflow.joinOrderProblem != nil || !workflow.joinNameUsable)
            }
            HStack {
                Text("Save to").font(.caption).foregroundStyle(.secondary)
                Text(workflow.joinSaveFolder?.path ?? "The first clip's folder")
                    .font(.caption)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(workflow.joinSaveFolder?.path ?? "")
                FreeSpaceLabel(folder: workflow.joinSaveFolder)
                Spacer()
                Button("Choose Folder…", action: workflow.chooseJoinFolder)
                if workflow.joinFolder != nil {
                    Button("Beside First Clip") { workflow.joinFolder = nil }
                }
            }
            .disabled(workflow.joining)
            if workflow.joining {
                JobProgressView(title: "Join progress", fraction: workflow.progressValue, estimator: workflow.estimator)
            } else if workflow.joinedFile != nil {
                HStack {
                    ProgressView(value: workflow.progressValue).accessibilityLabel("Join progress")
                    Text(workflow.progressValue, format: .percent.precision(.fractionLength(0))).font(.callout.monospacedDigit())
                }
            }
            if let running = workflow.joiningName {
                Text("Saving as \(running)").font(.caption).foregroundStyle(.secondary)
                    .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            } else if let output = workflow.plannedJoin() {
                OutputNameField(subject: "the joined file", typed: $workflow.joinTypedName,
                                defaultStem: output.defaultStem, plan: output.plan, fileExtension: output.fileExtension)
            }
            if let problem = workflow.joinOrderProblem {
                Text(problem).font(.caption).foregroundStyle(.red)
            }
            ForEach(workflow.joinInformation, id: \.self) { line in
                Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Text(workflow.status).font(.caption)
                Spacer()
                if let joined = workflow.joinedFile {
                    Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([joined]) }
                    Button("Add Output to Remuxing", action: workflow.useJoinedFile)
                        .disabled(workflow.running || workflow.inspecting)
                        .help("Add the joined file to the existing Remuxing input list")
                }
            }
            Divider()
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                .frame(height: 130)
        }
        .padding(16)
    }

    /// The grouped Properties view, or one tool's own report, for the selected file.
    private var propertiesPane: some View {
        ScrollsWhenCramped(minimumHeight: 440) { propertiesContent }
    }

    private var propertiesContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Button("Choose File…", action: workflow.choosePropertiesSource)
                Menu("Switch File") {
                    ForEach(workflow.knownFiles, id: \.self) { file in
                        Button {
                            workflow.showProperties(of: file)
                        } label: {
                            if file == workflow.propertiesSource {
                                Label(file.lastPathComponent, systemImage: "checkmark")
                            } else {
                                Text(file.lastPathComponent)
                            }
                        }
                        .help(file.path)
                    }
                }
                .fixedSize()
                .disabled(workflow.knownFiles.isEmpty)
                Spacer()
                Button("Find", action: findInReport).disabled(!workflow.hasPropertiesReport)
                Button("Save Report…", action: workflow.saveReport).disabled(!workflow.hasPropertiesReport)
                Button("Copy Report") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(propertiesText, forType: .string)
                }
                .disabled(!workflow.hasPropertiesReport)
            }
            .disabled(workflow.readingProperties && workflow.propertiesModel == nil)
            PropertiesControls(level: $workflow.propertiesLevel, mode: $workflow.propertiesMode, search: $workflow.propertiesSearch,
                               show: $workflow.propertiesShow, showSources: $workflow.propertiesShowSources,
                               sidebarShown: $workflow.propertiesSidebarShown,
                               longLines: Binding(get: { PropertiesLongLines.value(of: longLines) }, set: { longLines = $0.rawValue }),
                               matches: workflow.propertiesModel.map { $0.matchCount(level: workflow.propertiesLevel, search: workflow.propertiesSearch, show: workflow.propertiesShow) })
            HStack {
                Text("Measure whole file:")
                Toggle("Bit rates, timing and Dolby settings", isOn: $workflow.analysisChoices.scan)
                Toggle("Loudness and peaks", isOn: $workflow.analysisChoices.loudness)
                    .help("Decodes the audio, so it takes longer")
                Toggle("Picture check", isOn: $workflow.analysisChoices.picture)
                    .help("Decodes the video, so it takes longer")
                Spacer()
                if workflow.analysing {
                    Button("Stop") { workflow.stopAnalysis(by: true) }
                } else if let source = workflow.propertiesSource, !workflow.analysisChoices.stages.isEmpty {
                    Button("Measure Again") { workflow.analyseProperties(source, again: true) }
                }
            }
            .toggleStyle(.checkbox)
            if workflow.propertiesModel == nil, let source = workflow.propertiesSource {
                Text(source.lastPathComponent)
                    .font(.headline)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .help(source.path)
            }
            if workflow.readingProperties {
                HStack {
                    ProgressView().controlSize(.small)
                    Text(workflow.propertiesProgress.isEmpty ? "Reading file…" : "Reading file… \(workflow.propertiesProgress)")
                        .foregroundStyle(.secondary)
                    ElapsedNote(what: "Reading")
                }
            } else if !workflow.propertiesStatus.isEmpty {
                Text(workflow.propertiesStatus).foregroundStyle(.secondary).textSelection(.enabled)
            } else if workflow.propertiesModel == nil {
                Text("Drop a media file here to see its properties.")
                    .foregroundStyle(.secondary)
            }
            if !workflow.analysisStatus.isEmpty {
                HStack {
                    if workflow.analysing { ProgressView().controlSize(.small) }
                    Text(workflow.analysisStatus).foregroundStyle(.secondary).textSelection(.enabled)
                }
            }
            Group {
                if let model = workflow.propertiesModel, workflow.propertiesMode == .grouped {
                    PropertiesBody(model: model, level: workflow.propertiesLevel, search: workflow.propertiesSearch,
                                   show: workflow.propertiesShow, showSources: workflow.propertiesShowSources,
                                   sidebarShown: workflow.propertiesSidebarShown, progress: workflow.analysing ? workflow.analysisStatus : "")
                        .accessibilityElement(children: .contain)
                        .accessibilityLabel("File properties")
                } else {
                    PropertiesTextView(text: propertiesText, wrap: PropertiesLongLines.value(of: longLines) == .wrap)
                        .accessibilityLabel("Media report")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(workflow.dropTargeted ? Color.accentColor.opacity(0.12) : Color.clear)
        }
        .padding(16)
    }

    /// Command-F: the grouped view's search field, or the text find bar of a raw view.
    private func findInReport() {
        if workflow.propertiesMode == .grouped { NotificationCenter.default.post(name: .propertiesFocusSearch, object: nil) }
        else { PropertiesTextView.find() }
    }

    private var propertiesText: String { workflow.propertiesText }

    @ViewBuilder
    /// Shows the file picker or its loaded viewer inside the assigned tab.
    private var metadataPane: some View {
        if let document = workflow.metadataDocument {
            MetadataEditor(workflow: workflow, document: document, draft: workflow.metadataDraft)
        } else {
            metadataFilePane
        }
    }

    private var metadataFilePane: some View {
        ScrollsWhenCramped(minimumHeight: 380) { metadataFileContent }
    }

    private var metadataFileContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Drop one MKV, MP4, M4V or MOV file, or a television recording (TS, M2TS, MTS), here to view metadata. Only MKV, MP4, M4V and MOV files can be edited.")
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(8)
                .background(workflow.dropTargeted ? Color.accentColor.opacity(0.15) : Color.clear)
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .fixedSize(horizontal: false, vertical: true)
            HStack(alignment: .top, spacing: 12) {
                Button("Choose File…", action: workflow.chooseMetadataSource)
                    .disabled(workflow.running || workflow.inspecting || workflow.joining)
                if let source = workflow.metadataSource {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(source.lastPathComponent).fontWeight(.medium)
                        Text(source.deletingLastPathComponent().path)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .textSelection(.enabled)
                }
                Spacer()
                if workflow.metadataSource != nil && !workflow.running {
                    Button("Retry Metadata") { workflow.viewMetadata() }
                        .disabled(workflow.inspecting || workflow.joining)
                }
            }
            if !workflow.metadataStatus.isEmpty {
                if workflow.running && workflow.tab == .metadata {
                    JobProgressView(title: "Metadata progress", fraction: workflow.estimator?.fraction ?? 0,
                                    estimator: workflow.estimator)
                }
                Text(workflow.metadataStatus).font(.caption)
            }
            Divider()
            RemuxLogPane(transcript: workflow.transcript, follow: $workflow.followLog)
                .frame(minHeight: 130)
        }
        .padding(16)
    }

    /// Align a live metric with its label and keep changing digits stable.
    private func stat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.caption).foregroundStyle(.secondary)
            Text(value).monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Format elapsed or media time consistently for queue statistics.
    private func formatJobTime(_ seconds: Int) -> String {
        Duration.seconds(seconds).formatted(.time(pattern: .hourMinuteSecond))
    }

    /// Keeps waiting jobs above a separate view of the active job’s statistics.
    private var queuePane: some View {
        VSplitView {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Button("Add Files…", action: workflow.addFiles)
                        .disabled(workflow.inspecting)
                    Button("Queue Ready Files", action: workflow.addToQueue)
                        .disabled(workflow.inspecting || workflow.runnable.isEmpty)
                    Spacer()
                    if workflow.activeJob != nil { stopButton }
                    Picker("When finished", selection: $workflow.finishOverride) {
                Text("Use setting (\(CompletionAvailability.label(CompletionChoice.setting(in: UserDefaults.standard), automation.status)))").tag(CompletionChoice?.none)
                ForEach(CompletionChoice.allCases) { choice in
                    Text(CompletionAvailability.label(choice, automation.status)).tag(CompletionChoice?.some(choice))
                        .disabled(!CompletionAvailability.isAvailable(choice, automation.status) && workflow.finishOverride != choice)
                }
            }
            .fixedSize()
            .help("What the Mac does when every queued job has finished, for this run only. Settings, General, sets the usual choice.")
            .accessibilityHint(automation.status == .denied ? "Sleep, Restart and Shut down are not available. " + CompletionAvailability.help : "")
            .onAppear { automation.refresh() }
            if automation.status == .denied {
                Button("Allow in System Settings…") {
                    if let address = URL(string: AutomationStatus.settingsAddress) { NSWorkspace.shared.open(address) }
                }
                .help("Sleep, Restart and Shut down are not available: macOS has not allowed MeedyaMuxer to control System Events. " + CompletionAvailability.help)
                .accessibilityLabel("Open Automation settings. Sleep, Restart and Shut down are not available until you allow it.")
            }
            primaryWorkflowButton(Button("Run Queue", action: workflow.runQueue))
                        .disabled(workflow.pendingJobs.isEmpty || workflow.running || workflow.inspecting)
                }
                .padding(.horizontal, 16)
                .padding(.top, 10)
                if workflow.sources.isEmpty {
                    Text("Drop files here or click Add Files.").foregroundStyle(.secondary)
                        .font(.caption)
                        .padding(.horizontal, 16)
                } else {
                    Text("\(workflow.sources.count) input(s) · \(workflow.runnable.count) ready. Queue uses the settings in Remuxing.")
                        .foregroundStyle(.secondary)
                        .font(.caption)
                        .padding(.horizontal, 16)
                    if workflow.runnable.count != workflow.sources.count && !workflow.inspecting {
                        Button("Review Inputs in Remuxing") { workflow.tab = .remuxing }
                            .buttonStyle(.link)
                            .padding(.horizontal, 16)
                    }
                }
                // The same overall bar as the Remuxing tab, with which job of how many is running (#404).
                if workflow.activeJob != nil || workflow.progressValue > 0 {
                    QueueOverallProgressView(label: workflow.progressLabel, fraction: workflow.progressValue,
                                             position: workflow.queuePosition)
                        .padding(.horizontal, 16)
                }
                if !workflow.pendingJobs.isEmpty {
                    pendingQueue(expanded: true)
                } else {
                    Text("No jobs waiting.").foregroundStyle(.secondary).padding(.horizontal, 16)
                }
                if !workflow.finishedJobs.isEmpty { finishedJobsList }
                if !workflow.stoppedReviews.isEmpty { stoppedJobs }
                if !workflow.heldLookups.isEmpty { heldLookups }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 130, maxHeight: .infinity)
            .background(workflow.dropTargeted ? Color.accentColor.opacity(0.12) : Color.clear)
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Current Job").font(.headline)
                    if let job = workflow.activeJob, let started = workflow.jobStartedAt {
                        HStack {
                            JobStateBadge(state: .running)
                            Text(job.name).fontWeight(.medium).textSelection(.enabled)
                        }
                        Text(workflow.jobStatistics?.phase ?? "Starting worker…")
                            .foregroundStyle(.secondary)
                        JobProgressView(title: "Current job progress", fraction: workflow.jobFraction,
                                        estimator: workflow.estimator, phase: workflow.jobStatistics?.phase,
                                        queue: workflow.queueBytes)
                        let metrics = workflow.jobStatistics
                        TimelineView(.periodic(from: .now, by: 1)) { _ in
                            HStack(alignment: .top, spacing: 12) {
                                stat("Progress", workflow.jobFraction.formatted(.percent.precision(.fractionLength(0))))
                                stat("Elapsed", formatJobTime(Int(started.duration(to: .now).components.seconds)))
                                stat("Processing speed", metrics?.speed.flatMap { speed in
                                    speed.isFinite && speed > 0 ? speed.formatted(.number.precision(.fractionLength(0...2))) + "×" : nil
                                } ?? "—")
                                .help("FFmpeg processing speed relative to playback time")
                                stat("FFmpeg media time", metrics?.mediaSeconds.flatMap { $0 >= 0 ? formatJobTime($0) : nil } ?? "—")
                                stat("Muxed data", metrics?.outputBytes.flatMap {
                                    $0 >= 0 ? ByteCountFormatter.string(fromByteCount: $0, countStyle: .file) : nil
                                } ?? "—")
                            }
                        }
                    } else {
                        Text(workflow.queueResult.isEmpty ? "No remux job is running." : workflow.queueResult)
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(minHeight: 160)
        }
    }

    var body: some Scene {
        Window(appTitle, id: "main") {
            VStack(spacing: 0) {
                if workflow.pendingInstallOffer {
                    HStack(spacing: 10) {
                        Text("MeedyaMuxer can install itself into Applications › MeedyaSuite when you have finished.")
                            .font(.callout)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        Button("Install…") { InstallAlerts.offerMove(asked: true) }
                        Button("Not Now") { workflow.pendingInstallOffer = false }
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 6)
                    .background(Color.secondary.opacity(0.12))
                }
                Picker("Workflow", selection: $workflow.tab) {
                    Text("Remuxing").tag(WorkflowTab.remuxing)
                    Text("Joining").tag(WorkflowTab.joining)
                    // A count of waiting jobs on the tab itself, so the Queue tab shows there is work in it (#387).
                    Text(workflow.pendingJobs.isEmpty ? "Queue" : "Queue (\(workflow.pendingJobs.count))").tag(WorkflowTab.queue)
                    Text("Properties").tag(WorkflowTab.properties)
                    Text("Metadata").tag(WorkflowTab.metadata)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(maxWidth: 560)
                .padding(.vertical, 8)
                .padding(.horizontal, 36)
                .frame(maxWidth: .infinity)
                .overlay(alignment: .trailing) {
                    GuideButton(topic: workflow.tab.rawValue.capitalized).padding(.trailing, 12)
                }
                Divider()
                switch workflow.tab {
                case .joining:
                    joiningPane
                case .metadata:
                    metadataPane
                case .queue:
                    queuePane
                case .properties:
                    propertiesPane
                case .remuxing:
                    queueToolbar
                        .padding(.horizontal, 16)
                        .padding(.vertical, 10)
                    queueColumn
                }
                Divider()
                Text(appVersion)
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .help(appBuildTime.map { "Built \($0) (UTC)" } ?? "Build time not recorded")
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 5)
            }
            .frame(minWidth: 580, minHeight: 600, alignment: .topLeading)
            .onDrop(of: [.fileURL], isTargeted: $workflow.dropTargeted, perform: workflow.dropFiles)
            .sheet(item: $workflow.chapterTarget) { target in
                ChapterEditorView(target: target) { workflow.finishChapters(target, $0) }
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Chapter editor").padding(6) }
            }
            .sheet(item: $workflow.editor) { selection in
                if let inspection = workflow.inspections[selection.source] {
                    QueueFileEditor(source: selection.source, inspection: inspection,
                                    trimmed: workflow.trimRange(selection.source) != nil,
                                    options: $workflow.draft,
                                    apply: { workflow.overrides[selection.source] = $0 },
                                    initialName: workflow.customNames[selection.source],
                                    preview: { workflow.previewOutput(selection.source, options: $0, typed: $1) },
                                    saveName: { workflow.customNames[selection.source] = $0 })
                    .overlay(alignment: .topTrailing) { GuideButton(topic: "Remuxing").padding(6) }
                }
            }
        }
        .defaultSize(width: 760, height: 620)
        .commands {
            AppCommands(workflow: workflow)
            ChapterCommands()
        }
        Window("MeedyaMuxer Guide", id: GuideSelection.window) { GuideView() }
            .defaultSize(width: 820, height: 600)
        Settings {
            // One fixed frame for every section, so changing section never resizes the window (D-180).
            SettingsShell(page: { section in
                switch section {
                case .general: GeneralSettings()
                case .remuxing: RemuxSettings()
                case .outputNames: OutputNameSettings()
                case .joining: JoiningSettings()
                case .trackTitles: TrackTitleSettings()
                case .chapters: ChapterSettings()
                case .pictures: PictureLimitSettings()
                case .subtitles: SubtitleSettings()
                case .audio: AudioSettings()
                case .catalogs: CatalogSettings()
                case .credits: CatalogCredits()
                }
            }, footer: { GuideButton(topic: "Settings") })
        }
        // The window takes its size from the shell's frame, not from the section shown, and the user can resize it.
        .windowResizability(.contentMinSize)
    }
}
